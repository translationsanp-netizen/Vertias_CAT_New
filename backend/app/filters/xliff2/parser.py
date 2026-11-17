"""OASIS XLIFF 2.0 import — bilingual interchange into canonical CAT nodes/segments.

Only the **core** 2.0 specification is interpreted (see ``docs/xliff2-interchange-workflow.md``
for the exact profile): ``<xliff>``/``<file>``/``<group>``/``<unit>``/``<segment>``/
``<ignorable>``/``<source>``/``<target>``/``<notes>``/``<originalData>`` plus the 2.0 inline
vocabulary. Optional modules and vendor namespaces are preserved verbatim and reported as
unsupported-but-preserved; they are never interpreted and never silently dropped.

Import contract
---------------
* **Detection is structural**: the root QName must be the XLIFF 2.0 core namespace and
  ``version`` must be exactly ``"2.0"`` (this parser re-validates it, it does not trust the
  file extension or the detector alone).
* **One CAT node per ``<unit>``; one segment per ``<segment>``.** ``<ignorable>`` is not a
  segment (it is non-translatable content that must survive export) and ``<group>`` nesting
  is retained in the unit's structural path, so identities are deterministic across imports.
* **Strict target carry-over.** A shipped ``<target>`` becomes revision 1 only when the
  document's ``trgLang`` matches the project target, the segment ``state`` is
  ``translated``/``reviewed``/``final`` (never ``initial``), ``subState`` does not mark it as
  draft/rejected, and its inline structure matches its own ``<source>``. Anything else is
  reported and left untouched in the source file. ``state``/``subState`` are attributes of
  the ``<segment>``/``<ignorable>`` container (XLIFF 2.0 §4.2.2.6), **not** of ``<target>``.
* **Target ordering is validated, preserved — and explicitly not applied.** Each target
  keeps the exact ``<target order="…">`` value it declares (§4.3.1.24, §4.8.2); the values
  are validated (positive integer, 1..N within the unit, unique once the implicit sibling
  order of un-annotated targets is resolved) and reported as *not interpreted* for
  presentation/reordering. Nothing is ever renumbered or normalised.
* **``translate="no"``** (file/group/unit) becomes a non-translatable inventory node.
* RTL text (``ps-AF``, ``fa-AF``, ``ar``…) passes through the shared Unicode-safe pipeline
  unchanged; XLIFF 2.0 carries no presentation direction that could be lost.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

from lxml import etree

from app.config import Settings
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.domain.identifiers import canonicalize_bcp47
from app.filters.base import (
    build_segments_for_tagged_block,
    finalize_parsed_document,
    serialize_tag_registry,
)
from app.filters.detector import detect_and_validate_document
from app.filters.docx.parser import ExtractedNodeData, ParsedDocxResult
from app.filters.xliff2.dialect import (
    CAN_RESEGMENT_VALUES,
    IMPORTABLE_STATES,
    STATE_TO_SEGMENT_STATUS,
    TARGET_ORDER_ATTRIBUTE,
    TRANSLATE_VALUES,
    attribute_snapshot,
    child_element,
    child_elements,
    effective_flag,
    file_key_for,
    foreign_children,
    is_core_namespace,
    iter_containers,
    iter_files,
    iter_units,
    localname,
    namespace_of,
    qname,
    register_identifier,
    require_core_ns,
    require_identifier,
    resolve_unit_target_orders,
    segment_key_for,
    sub_state_is_approved,
    unit_key_for,
    validate_flag_attribute,
    validate_state,
    validate_xml_space,
)
from app.filters.xliff2.inline import InlineExtractor
from app.filters.xliff2.profile import PROFILE_20, Xliff2xProfile
from app.security.archive_guard import (
    safe_xml_fromstring,
    validate_utf8_text_document_safety,
)
from app.segmentation.srx_segmenter import PROFILE_VERSION_DEFAULT

_KNOWN_FILE_CHILDREN = {"skeleton", "notes", "group", "unit"}
_KNOWN_UNIT_CHILDREN = {"notes", "originalData", "segment", "ignorable"}
_KNOWN_CONTAINER_CHILDREN = {"source", "target"}


def _parse_error(
    code: DiagnosticErrorCode,
    message: str,
    *,
    recovery_hint: str = "",
    diagnostics: dict[str, Any] | None = None,
) -> CatDomainError:
    return CatDomainError(
        code,
        message,
        stage=ProcessingStage.INTERCHANGE_PARSE,
        http_status=400,
        recovery_hint=recovery_hint,
        diagnostics=diagnostics or {},
    )


def read_xliff2_root(
    file_path: Path,
    filename: str,
    settings: Settings,
    *,
    profile: Xliff2xProfile = PROFILE_20,
) -> tuple[bytes, etree._Element]:
    """Read + harden + parse an XLIFF 2.x document, returning ``(original_bytes, root)``.

    The returned bytes are the *original* file content (BOM included) so a zero-change export
    can hand back a byte-identical deliverable; parsing uses the BOM-stripped payload.

    ``profile`` selects the exact-version root validator (2.0 by default, so every existing
    caller keeps the 2.0 behaviour byte for byte).
    """
    _text, _bom, original = validate_utf8_text_document_safety(
        file_path, filename, settings, check_html_dtd=False
    )
    payload = original
    if payload.startswith(b"\xef\xbb\xbf"):
        payload = payload[3:]
    root = safe_xml_fromstring(
        payload,
        filename,
        max_bytes=settings.max_single_xml_bytes,
        max_depth=settings.max_xml_depth,
    )
    profile.validate_root(root, filename)
    return original, root


def _validate_structural_child_vocabulary(
    el: etree._Element, known: set[str], *, context: str, element: str
) -> None:
    """Reject unknown *core* children; module/vendor children are preserved (reported)."""
    for child in el:
        if not isinstance(child.tag, str):
            continue
        ns = namespace_of(child.tag)
        if not is_core_namespace(ns):
            continue  # module/vendor extension: preserved verbatim, reported later
        name = localname(child.tag)
        if name not in known:
            raise _parse_error(
                DiagnosticErrorCode.XLIFF2_UNSUPPORTED_STRUCTURE,
                (
                    f"XLIFF 2.0 <{element}> in {context} contains unsupported core element "
                    f"<{name}>. Supported children: {', '.join(sorted(known))}."
                ),
                recovery_hint=(
                    "This filter implements the XLIFF 2.0 core specification only; remove or "
                    "move the unsupported structure before importing."
                ),
                diagnostics={
                    "context": context,
                    "element": element,
                    "unsupported_child": name,
                    "supported_children": sorted(known),
                },
            )


def _validate_groups(
    file_el: etree._Element,
    *,
    file_key: str,
    settings: Settings,
) -> int:
    """Validate every ``<group>`` of a file once (ids, attributes, nesting depth)."""
    seen_group_ids: dict[str, str] = {}
    max_depth = 0

    def walk(parent: etree._Element, depth: int) -> None:
        nonlocal max_depth
        for child in parent:
            if child.tag != qname("group"):
                continue
            if depth + 1 > settings.max_xliff2_group_depth:
                raise _parse_error(
                    DiagnosticErrorCode.XLIFF2_LIMIT_EXCEEDED,
                    (
                        f"XLIFF 2.0 file '{file_key}' nests <group> elements deeper than the "
                        f"configured limit of {settings.max_xliff2_group_depth}."
                    ),
                    diagnostics={
                        "file": file_key,
                        "group_depth": depth + 1,
                        "max_xliff2_group_depth": settings.max_xliff2_group_depth,
                    },
                )
            max_depth = max(max_depth, depth + 1)
            context = f"group #{depth + 1} of file '{file_key}'"
            group_id = require_identifier(child, context)
            register_identifier(
                seen_group_ids,
                group_id,
                context=f"file '{file_key}'",
                scope=f'<file id="{file_key}">',
                element="group",
            )
            validate_flag_attribute(child, "translate", TRANSLATE_VALUES, context)
            validate_flag_attribute(
                child, "canResegment", CAN_RESEGMENT_VALUES, context
            )
            validate_xml_space(child, context)
            _validate_structural_child_vocabulary(
                child, {"group", "unit"}, context=context, element="group"
            )
            walk(child, depth + 1)

    walk(file_el, 0)
    return max_depth


def _container_context(unit_key: str, kind: str, index: int) -> str:
    return f"{kind} #{index + 1} of unit '{unit_key}'"


def _probe_inline_structure(
    extractor: InlineExtractor, container: etree._Element, *, label: str
) -> None:
    """Validate inline content without producing a CAT segment (used for ignorables)."""
    source_el = child_element(container, "source")
    if source_el is None:
        raise _parse_error(
            DiagnosticErrorCode.XLIFF2_MALFORMED,
            f"XLIFF 2.0 {label} has no <source> element; the specification requires one.",
            diagnostics={"context": label, "element": localname(container.tag)},
        )
    extractor.extract_source(source_el)


def parse_xliff2_document(
    file_path: Path,
    filename: str,
    *,
    source_locale: str,
    target_locale: str | None = None,
    segmentation_profile_version: str = PROFILE_VERSION_DEFAULT,
    extraction_options: dict[str, Any] | None = None,
    settings: Settings,
    profile: Xliff2xProfile = PROFILE_20,
) -> ParsedDocxResult:
    """Parse an OASIS XLIFF 2.x document into canonical CAT nodes/segments.

    ``profile`` defaults to the XLIFF 2.0 profile, which is exactly the merged behaviour. The
    XLIFF 2.1 entry point (:func:`app.filters.xliff21.parser.parse_xliff21_document`) passes
    ``PROFILE_21`` instead: same traversal, same inline engine, same identities, plus the
    2.1-only document constraints and ITS/Change Tracking handling.
    """
    _ = extraction_options
    detected = detect_and_validate_document(file_path, filename, settings)
    _original_bytes, root = read_xliff2_root(
        file_path, filename, settings, profile=profile
    )

    warnings: list[dict[str, Any]] = []
    nodes: list[ExtractedNodeData] = []
    node_order = 0
    global_seg_ordinal = 0
    stats: dict[str, Any] = {
        "xliff_version": str(root.get("version") or ""),
        "xliff_profile": profile.version,
        "format": profile.format_id,
        "document_label": profile.label,
        "files": 0,
        "groups": 0,
        "units": 0,
        "segments": 0,
        "ignorables": 0,
        "containers": 0,
        "protected_units": 0,
        "empty_segments": 0,
        "translatable_segments": 0,
        "targets_imported": 0,
        "targets_rejected": 0,
        "targets_language_skipped": 0,
        "state_without_target": 0,
        "target_order_attributes": 0,
        "reordered_units": 0,
        "inline_codes": 0,
        "protected_spans": 0,
        "sub_flow_codes": 0,
        "notes_units": 0,
        "original_data_units": 0,
        "skeleton_files": 0,
        "unsupported_modules": [],
        "vendor_namespaces": [],
        "filter_id": detected.filter_id,
    }
    profile.init_stats(stats)

    project_src = canonicalize_bcp47(source_locale)
    project_tgt = canonicalize_bcp47(target_locale) if target_locale else None

    root_src_lang = str(root.get("srcLang") or "").strip()
    root_trg_lang = str(root.get("trgLang") or "").strip()
    root_trg_canonical = canonicalize_bcp47(root_trg_lang) if root_trg_lang else None
    if root_src_lang and canonicalize_bcp47(root_src_lang) != project_src:
        warnings.append(
            {
                "code": "xliff2.source_language_mismatch",
                "part_name": filename,
                "message": (
                    f"XLIFF 2.0 document declares srcLang '{root_src_lang}' but the project "
                    f"source locale is '{source_locale}'; the project locale stays authoritative "
                    "for QA and segmentation."
                ),
            }
        )
    if not root_trg_lang:
        warnings.append(
            {
                "code": "xliff2.target_language_missing",
                "part_name": filename,
                "message": (
                    "XLIFF 2.0 document declares no trgLang; shipped <target> content is never "
                    "imported without a declared target language."
                ),
            }
        )

    _collect_foreign_namespaces(root, stats, profile)

    # Version-specific document constraints (2.0: none; 2.1: ITS Module, trgLang-iff-targets,
    # xml:lang agreement, language-tag lexical space, Change Tracking structure).
    if profile.validate_document is not None:
        profile.validate_document(
            root,
            filename=filename,
            settings=settings,
            stats=stats,
            warnings=warnings,
            project_src=project_src,
            project_tgt=project_tgt,
        )
    seen_file_ids: dict[str, str] = {}
    files = iter_files(root)
    if not files:
        raise _parse_error(
            DiagnosticErrorCode.XLIFF2_MALFORMED,
            f"XLIFF 2.0 document '{filename}' contains no <file> elements.",
            diagnostics={"filename": filename},
        )

    for file_index, file_el in enumerate(files):
        stats["files"] += 1
        file_id = require_identifier(file_el, f"'{filename}' (file #{file_index + 1})")
        register_identifier(
            seen_file_ids,
            file_id,
            context=f"'{filename}'",
            scope="<xliff>",
            element="file",
        )
        file_key = file_key_for(file_el)
        file_context = f"file '{file_key}'"
        validate_flag_attribute(file_el, "translate", TRANSLATE_VALUES, file_context)
        validate_flag_attribute(
            file_el, "canResegment", CAN_RESEGMENT_VALUES, file_context
        )
        validate_xml_space(file_el, file_context)
        _validate_structural_child_vocabulary(
            file_el, _KNOWN_FILE_CHILDREN, context=file_context, element="file"
        )
        skeleton = child_element(file_el, "skeleton")
        if skeleton is not None:
            stats["skeleton_files"] += 1
            warnings.append(
                {
                    "code": "xliff2.skeleton_preserved",
                    "part_name": file_key,
                    "message": (
                        "The file carries a <skeleton> element; it is preserved verbatim and "
                        "never interpreted (no original-format reconstruction is performed)."
                    ),
                }
            )
        _collect_foreign_namespaces(file_el, stats, profile)
        notes = child_element(file_el, "notes")
        if notes is not None:
            _validate_note_ids(notes, file_context)

        group_depth = _validate_groups(file_el, file_key=file_key, settings=settings)
        stats["groups"] = max(stats["groups"], group_depth)
        file_target_order_attributes = 0
        file_units_with_order = 0
        file_reordered_units = 0
        seen_unit_ids: dict[str, str] = {}
        units = iter_units(file_el)
        if len(units) > settings.max_xliff2_units:
            raise _parse_error(
                DiagnosticErrorCode.XLIFF2_LIMIT_EXCEEDED,
                (
                    f"XLIFF 2.0 file '{file_key}' contains {len(units)} units, exceeding the "
                    f"limit of {settings.max_xliff2_units}."
                ),
                diagnostics={
                    "file": file_key,
                    "units": len(units),
                    "max_xliff2_units": settings.max_xliff2_units,
                },
            )

        for unit_el, group_path in units:
            stats["units"] += 1
            unit_id = require_identifier(unit_el, f"file '{file_key}'")
            register_identifier(
                seen_unit_ids,
                unit_id,
                context=f"file '{file_key}'",
                scope=f'<file id="{file_key}">',
                element="unit",
            )
            unit_key = unit_key_for(file_key, unit_el)
            unit_context = f"unit '{unit_id}' of file '{file_key}'"
            validate_flag_attribute(
                unit_el, "translate", TRANSLATE_VALUES, unit_context
            )
            validate_flag_attribute(
                unit_el, "canResegment", CAN_RESEGMENT_VALUES, unit_context
            )
            validate_xml_space(unit_el, unit_context)
            _validate_structural_child_vocabulary(
                unit_el, _KNOWN_UNIT_CHILDREN, context=unit_context, element="unit"
            )
            _collect_foreign_namespaces(unit_el, stats, profile)

            unit_notes = child_element(unit_el, "notes")
            if unit_notes is not None:
                stats["notes_units"] += 1
                _validate_note_ids(unit_notes, unit_context)
            original_data = child_element(unit_el, "originalData")
            data_ids: set[str] = set()
            if original_data is not None:
                stats["original_data_units"] += 1
                data_ids = _validate_original_data(original_data, unit_context)

            containers = iter_containers(unit_el)
            if not any(kind == "segment" for kind, _ in containers):
                raise _parse_error(
                    DiagnosticErrorCode.XLIFF2_MALFORMED,
                    (
                        f"XLIFF 2.0 {unit_context} contains no <segment>; the specification "
                        "requires at least one segment per unit."
                    ),
                    diagnostics={"file": file_key, "unit_id": unit_id},
                )
            segment_total = sum(1 for kind, _ in containers if kind == "segment")
            ignorable_total = len(containers) - segment_total
            stats["segments"] += segment_total
            stats["ignorables"] += ignorable_total
            stats["containers"] += len(containers)
            if stats["containers"] > settings.max_xliff2_segments:
                raise _parse_error(
                    DiagnosticErrorCode.XLIFF2_LIMIT_EXCEEDED,
                    (
                        f"XLIFF 2.0 document '{filename}' declares more than "
                        f"{settings.max_xliff2_segments} segments/ignorables, exceeding the "
                        "configured limit."
                    ),
                    diagnostics={
                        "filename": filename,
                        "max_xliff2_segments": settings.max_xliff2_segments,
                    },
                )

            unit_translatable = effective_flag(unit_el, "translate")
            if not unit_translatable:
                stats["protected_units"] += 1
                node_order += 1
                nodes.append(
                    ExtractedNodeData(
                        order_index=node_order,
                        node_type="xliff2_unit",
                        story_kind="xliff2_protected",
                        part_name=file_key,
                        structural_path=unit_key,
                        breadcrumb=f'{file_key} / unit {unit_id} (translate="no")',
                        locator_json={
                            "kind": "xliff2_unit",
                            "unit_key": unit_key,
                            "unit_id": unit_id,
                            "file_key": file_key,
                            "group_path": list(group_path),
                            "translate": False,
                            "attributes": attribute_snapshot(unit_el),
                        },
                        translatable=False,
                        segments=[],
                    )
                )
                continue

            # `<target order>` (§4.3.1.24 / §4.8.2): validated exactly as the specification
            # resolves it (declared value, else the sibling position) and never renumbered.
            # A value outside 1..N, a non-integer, or a resolved duplicate is a typed
            # rejection instead of a silent reinterpretation of the target composition order.
            explicit_orders, resolved_orders, unit_reordered = (
                resolve_unit_target_orders(containers, context=unit_context)
            )
            if explicit_orders:
                file_units_with_order += 1
                file_target_order_attributes += len(explicit_orders)
                stats["target_order_attributes"] += len(explicit_orders)
                if unit_reordered:
                    file_reordered_units += 1
                    stats["reordered_units"] += 1

            extractor = InlineExtractor(unit_id=unit_id, context=unit_context)
            segments: list[Any] = []
            segment_map: list[dict[str, Any]] = []
            seg_index = 0
            for container_index, (kind, container_el) in enumerate(containers):
                context = _container_context(unit_key, kind, container_index)
                container_id = _validate_container_header(
                    container_el, kind, context, extractor.seen_ids
                )
                if kind == "ignorable":
                    _probe_inline_structure(extractor, container_el, label=context)
                    continue

                source_el = child_element(container_el, "source")
                if (
                    source_el is None
                ):  # pragma: no cover — guarded by the header validation
                    raise _parse_error(
                        DiagnosticErrorCode.XLIFF2_MALFORMED,
                        f"XLIFF 2.0 {context} has no <source> element.",
                        diagnostics={"context": context},
                    )
                src_tagged = extractor.extract_source(source_el)
                structural_path = segment_key_for(
                    unit_key, kind, container_el, container_index
                )
                target_el = child_element(container_el, "target")
                state, sub_state = validate_state(container_el, context)

                built, _glue, global_seg_ordinal = build_segments_for_tagged_block(
                    tagged_block_text=src_tagged,
                    tag_registry=extractor.registry,
                    part_name=file_key,
                    structural_path=structural_path,
                    source_locale=source_locale,
                    segmentation_profile_version=segmentation_profile_version,
                    starting_global_ordinal=global_seg_ordinal,
                    segment_sentences=False,  # XLIFF 2.0 segments arrive pre-segmented
                    ordinal_in_node_override=seg_index,
                )
                if not built:
                    stats["empty_segments"] += 1
                    segment_map.append(
                        {
                            "ordinal_in_node": seg_index,
                            "segment_id": container_id,
                            "segment_key": structural_path,
                            "state": state,
                            "status": "empty",
                            "translatable": True,
                        }
                    )
                    seg_index += 1
                    continue

                segment = replace(built[0], ordinal_in_node=seg_index)
                initial_target, initial_status, reason = _import_target(
                    extractor=extractor,
                    src_tagged=src_tagged,
                    target_el=target_el,
                    source_element=source_el,
                    state=state,
                    sub_state=sub_state,
                    project_target=project_tgt,
                    document_target=root_trg_canonical,
                    stats=stats,
                    warnings=warnings,
                    part_name=file_key,
                    context=context,
                    unit_id=unit_id,
                    container_id=container_id,
                )
                if initial_target:
                    stats["targets_imported"] += 1
                    segment = replace(
                        segment,
                        initial_target=initial_target,
                        initial_origin="import",
                        initial_status=initial_status,
                    )
                segments.append(segment)
                stats["translatable_segments"] += 1
                segment_map.append(
                    {
                        "ordinal_in_node": seg_index,
                        "segment_id": container_id,
                        "segment_key": structural_path,
                        "state": state,
                        "status": initial_status or state,
                        "translatable": True,
                        "target_imported": bool(initial_target),
                        "import_decision": reason or "imported",
                        # Validated `<target order>` metadata (§4.8.2). Recorded for
                        # transparency only: this platform presents segments in document
                        # order and never reorders content by it, and the value is never
                        # rewritten (export re-emits the original attribute verbatim).
                        "target_order_attribute": (
                            str(target_el.get(TARGET_ORDER_ATTRIBUTE) or "")
                            if target_el is not None
                            else ""
                        ),
                        "resolved_target_order": resolved_orders.get(container_index),
                    }
                )
                seg_index += 1

            _validate_data_references(extractor, data_ids, unit_context)
            stats["inline_codes"] += extractor.inline_code_count
            stats["protected_spans"] += extractor.protected_spans
            stats["sub_flow_codes"] += extractor.sub_flow_codes

            if not segments:
                stats["protected_units"] += 1
                node_order += 1
                nodes.append(
                    ExtractedNodeData(
                        order_index=node_order,
                        node_type="xliff2_unit",
                        story_kind="xliff2_protected",
                        part_name=file_key,
                        structural_path=unit_key,
                        breadcrumb=(
                            f"{file_key} / unit {unit_id} (no translatable segment content)"
                        ),
                        locator_json={
                            "kind": "xliff2_unit",
                            "unit_key": unit_key,
                            "unit_id": unit_id,
                            "file_key": file_key,
                            "group_path": list(group_path),
                            "translate": True,
                            "reason": "all_segments_empty",
                            "segment_map": segment_map,
                        },
                        translatable=False,
                        segments=[],
                    )
                )
                continue

            node_order += 1
            nodes.append(
                ExtractedNodeData(
                    order_index=node_order,
                    node_type="xliff2_unit",
                    story_kind="xliff2_unit",
                    part_name=file_key,
                    structural_path=unit_key,
                    breadcrumb=(
                        f"{file_key} / unit {unit_id} ({len(segments)} segment(s))"
                        + (f" / group {'/'.join(group_path)}" if group_path else "")
                    ),
                    locator_json={
                        "kind": "xliff2_unit",
                        "unit_key": unit_key,
                        "unit_id": unit_id,
                        "file_key": file_key,
                        "group_path": list(group_path),
                        "translate": True,
                        "unit_attributes": attribute_snapshot(unit_el),
                        "source_language": root_src_lang,
                        "target_language": root_trg_lang,
                        "segment_map": segment_map,
                        "tag_registry": serialize_tag_registry(extractor.registry),
                        "can_resegment": str(unit_el.get("canResegment") or ""),
                    },
                    translatable=True,
                    segments=segments,
                )
            )

        if file_target_order_attributes:
            warnings.append(
                {
                    "code": "xliff2.target_order_not_interpreted",
                    "part_name": file_key,
                    "message": (
                        f"{file_target_order_attributes} <target> element(s) in "
                        f"{file_units_with_order} unit(s) declare an explicit "
                        f'"{TARGET_ORDER_ATTRIBUTE}" attribute'
                        + (
                            f", and {file_reordered_units} unit(s) describe a target "
                            "composition order that differs from the document order"
                            if file_reordered_units
                            else ""
                        )
                        + ". The values are validated and preserved verbatim on export, but "
                        "this platform presents and edits segments in document order: it does "
                        "not reorder segments or target content according to "
                        f'<target {TARGET_ORDER_ATTRIBUTE}="…">.'
                    ),
                }
            )

        if stats["protected_units"]:
            warnings.append(
                {
                    "code": "xliff2.protected_units_preserved",
                    "part_name": file_key,
                    "message": (
                        f'{stats["protected_units"]} unit(s) are marked translate="no" and are '
                        "preserved verbatim (never translated, never rewritten)."
                    ),
                }
            )

    if stats["unsupported_modules"]:
        warnings.append(
            {
                "code": "xliff2.unsupported_module_preserved",
                "part_name": filename,
                "message": (
                    "XLIFF 2.0 module content is outside this filter's supported profile and is "
                    "preserved verbatim (never interpreted, never dropped): "
                    f"{', '.join(sorted(stats['unsupported_modules']))}."
                ),
            }
        )
    if stats["vendor_namespaces"]:
        warnings.append(
            {
                "code": "xliff2.vendor_extension_preserved",
                "part_name": filename,
                "message": (
                    "Vendor extension namespace content is preserved verbatim: "
                    f"{', '.join(sorted(stats['vendor_namespaces']))}."
                ),
            }
        )
    if stats["ignorables"]:
        warnings.append(
            {
                "code": "xliff2.ignorables_preserved",
                "part_name": filename,
                "message": (
                    f"{stats['ignorables']} <ignorable> element(s) are non-translatable content; "
                    "they are preserved untouched and are not offered for translation."
                ),
            }
        )
    if stats["sub_flow_codes"]:
        warnings.append(
            {
                "code": "xliff2.sub_flows_not_interpreted",
                "part_name": filename,
                "message": (
                    f"{stats['sub_flow_codes']} inline code(s) declare subFlows/subFlowsStart/"
                    "subFlowsEnd references. They are preserved verbatim but not interpreted: "
                    "the referenced sub-flow content is not modelled as separate segments."
                ),
            }
        )
    if stats["state_without_target"]:
        warnings.append(
            {
                "code": "xliff2.state_without_target",
                "part_name": filename,
                "message": (
                    f"{stats['state_without_target']} segment(s) declare an approved state but "
                    "carry no <target> content; they were imported as untranslated."
                ),
            }
        )

    warnings.extend(profile.extra_warnings(stats, filename=filename))
    if profile.version != PROFILE_20.version:
        # The shared engine's warning codes are namespaced ``xliff2.*``; a 2.1 report must
        # name the workflow that produced it, so every code is mapped through the profile
        # (2.0 keeps its codes untouched, since ``PROFILE_20`` maps identically).
        for warning in warnings:
            warning["code"] = profile.relabel_warning_code(str(warning.get("code") or ""))

    result = finalize_parsed_document(detected=detected, nodes=nodes, warnings=warnings)
    # One statistics block per profile, under the profile's own format key: a 2.0 import is
    # reported as ``stats["xliff2"]`` and a 2.1 import as ``stats["xliff21"]`` (never both, so
    # a 2.1 report can never be mistaken for a 2.0 one).
    result.stats[profile.format_id] = stats
    return result


def _validate_container_header(
    container_el: etree._Element,
    kind: str,
    context: str,
    unit_ids: dict[str, str],
) -> str:
    """Validate one ``<segment>``/``<ignorable>`` header and return its id (may be '')."""
    require_core_ns(container_el, kind, context)
    validate_flag_attribute(container_el, "canResegment", CAN_RESEGMENT_VALUES, context)
    validate_xml_space(container_el, context)
    _validate_structural_child_vocabulary(
        container_el, _KNOWN_CONTAINER_CHILDREN, context=context, element=kind
    )
    raw_id = container_el.get("id")
    if raw_id is not None and str(raw_id).strip():
        container_id = str(raw_id).strip()
        register_identifier(
            unit_ids, container_id, context=context, scope="one <unit>", element=kind
        )
    else:
        container_id = ""
    sources = child_elements(container_el, "source")
    if len(sources) != 1:
        raise _parse_error(
            DiagnosticErrorCode.XLIFF2_MALFORMED,
            (
                f"XLIFF 2.0 {kind} in {context} must contain exactly one <source> element; "
                f"found {len(sources)}."
            ),
            diagnostics={
                "context": context,
                "element": kind,
                "source_count": len(sources),
            },
        )
    targets = child_elements(container_el, "target")
    if len(targets) > 1:
        raise _parse_error(
            DiagnosticErrorCode.XLIFF2_MALFORMED,
            (
                f"XLIFF 2.0 {kind} in {context} contains {len(targets)} <target> elements; the "
                "specification allows at most one."
            ),
            diagnostics={
                "context": context,
                "element": kind,
                "target_count": len(targets),
            },
        )
    source_index = list(container_el).index(sources[0])
    for target_el in targets:
        if list(container_el).index(target_el) < source_index:
            raise _parse_error(
                DiagnosticErrorCode.XLIFF2_MALFORMED,
                (
                    f"XLIFF 2.0 {kind} in {context} declares <target> before <source>; the "
                    "specification requires source first."
                ),
                diagnostics={"context": context, "element": kind},
            )
    return container_id


def _import_target(
    *,
    extractor: InlineExtractor,
    src_tagged: str,
    target_el: etree._Element | None,
    source_element: etree._Element,
    state: str,
    sub_state: str,
    project_target: str | None,
    document_target: str | None,
    stats: dict[str, Any],
    warnings: list[dict[str, Any]],
    part_name: str,
    context: str,
    unit_id: str,
    container_id: str,
) -> tuple[str, str, str]:
    """Apply the strict carry-over policy; return ``(tagged_target, status, reason)``."""
    if target_el is None:
        if state in IMPORTABLE_STATES:
            stats["state_without_target"] += 1
        return "", "", ""
    has_text = "".join(target_el.itertext()).strip() != ""
    if not has_text:
        if state in IMPORTABLE_STATES:
            stats["state_without_target"] += 1
        return "", "", "empty_target"

    if not project_target or document_target != project_target:
        stats["targets_language_skipped"] += 1
        warnings.append(
            {
                "code": "xliff2.target_language_mismatch_ignored",
                "part_name": part_name,
                "message": (
                    f"{context}: the document declares trgLang "
                    f"'{document_target or '(unset)'}' which does not match the project target "
                    f"'{project_target or '(unset)'}'; the shipped <target> was NOT imported and "
                    "stays untouched in the source file."
                ),
            }
        )
        return "", "", "target_language_mismatch"

    if state not in IMPORTABLE_STATES:
        stats["targets_rejected"] += 1
        warnings.append(
            {
                "code": "xliff2.target_state_not_imported",
                "part_name": part_name,
                "message": (
                    f'{context} carries target text with state="{state}", which is not an '
                    "approved translation state (translated/reviewed/final); it was NOT "
                    "imported and stays untouched in the source file."
                ),
            }
        )
        return "", "", "state_not_approved"

    if not sub_state_is_approved(sub_state):
        stats["targets_rejected"] += 1
        warnings.append(
            {
                "code": "xliff2.target_substate_not_approved",
                "part_name": part_name,
                "message": (
                    f'{context} carries target text with subState="{sub_state}", which marks '
                    "it as a draft/rejected translation; it was NOT imported as a completed "
                    "revision and stays untouched in the source file."
                ),
            }
        )
        return "", "", "substate_not_approved"

    try:
        tgt_tagged, target_placeholder_text = extractor.extract_target(target_el)
    except CatDomainError as exc:
        stats["targets_rejected"] += 1
        warnings.append(
            {
                "code": "xliff2.target_rejected_structural",
                "part_name": part_name,
                "message": (
                    f"{context} target fails structural inline validation against its source "
                    f"({exc.code}); the target was NOT imported and stays untouched in the "
                    "source file."
                ),
            }
        )
        return "", "", "target_inline_invalid"

    from app.domain.tags import parse_tagged_text_to_ast, validate_target_tags
    from app.filters.base import build_segment_tag_specs

    ast, issues = parse_tagged_text_to_ast(tgt_tagged)
    source_specs = build_segment_tag_specs(src_tagged, extractor.registry)
    structural_errors = [
        issue
        for issue in validate_target_tags(source_specs, tgt_tagged)
        if issue.severity == "error"
    ]
    expected_placeholders = {
        spec.tag_code: spec.protected_text or ""
        for spec in source_specs
        if spec.kind == "placeholder"
    }
    received_placeholders = dict(target_placeholder_text)
    placeholders_ok = all(
        received_placeholders.get(code) == text
        for code, text in expected_placeholders.items()
    ) and set(received_placeholders) == set(expected_placeholders)
    if ast is None or issues or structural_errors or not placeholders_ok:
        stats["targets_rejected"] += 1
        warnings.append(
            {
                "code": "xliff2.target_rejected_structural",
                "part_name": part_name,
                "message": (
                    f"{context} target is not structurally equivalent to its source "
                    f"(placeholder mismatch={not placeholders_ok}, "
                    f"syntax issues={len(issues)}, structural errors={len(structural_errors)}); "
                    "the target was NOT imported and stays untouched in the source file."
                ),
            }
        )
        return "", "", "target_structure_mismatch"

    return tgt_tagged, STATE_TO_SEGMENT_STATUS[state], ""


def _validate_note_ids(notes: etree._Element, context: str) -> None:
    seen: dict[str, str] = {}
    for note in child_elements(notes, "note"):
        raw_id = note.get("id")
        if raw_id is not None and str(raw_id).strip():
            register_identifier(
                seen,
                str(raw_id).strip(),
                context=context,
                scope="one <notes> element",
                element="note",
            )


def _validate_original_data(original_data: etree._Element, context: str) -> set[str]:
    seen: dict[str, str] = {}
    data_ids: set[str] = set()
    for data in child_elements(original_data, "data"):
        data_id = require_identifier(data, context)
        register_identifier(
            seen,
            data_id,
            context=context,
            scope="one <originalData> element",
            element="data",
        )
        data_ids.add(data_id)
    for child in original_data:
        if not isinstance(child.tag, str):
            continue
        if is_core_namespace(namespace_of(child.tag)) and localname(child.tag) != "data":
            raise _parse_error(
                DiagnosticErrorCode.XLIFF2_UNSUPPORTED_STRUCTURE,
                (
                    f"XLIFF 2.0 <originalData> in {context} contains unsupported core element "
                    f"<{localname(child.tag)}>; only <data> is allowed."
                ),
                diagnostics={"context": context, "element": localname(child.tag)},
            )
    return data_ids


def _validate_data_references(
    extractor: InlineExtractor, data_ids: set[str], context: str
) -> None:
    """Every ``dataRef``/``dataRefStart``/``dataRefEnd`` must name a ``<data id>`` of the unit."""
    for attribute, value in extractor.data_refs:
        if value not in data_ids:
            raise _parse_error(
                DiagnosticErrorCode.XLIFF2_INVALID_REFERENCE,
                (
                    f'XLIFF 2.0 inline code in {context} declares {attribute}="{value}" but '
                    "the unit's <originalData> declares no matching <data id>."
                ),
                recovery_hint=(
                    "Add the referenced <data> entry to <originalData>, or remove the dangling "
                    "dataRef."
                ),
                diagnostics={
                    "context": context,
                    "attribute": attribute,
                    "value": value,
                    "reason": "data_ref_not_found",
                    "data_ids": sorted(data_ids),
                },
            )


def _collect_foreign_namespaces(
    el: etree._Element,
    stats: dict[str, Any],
    profile: Xliff2xProfile = PROFILE_20,
) -> None:
    """Record module/ITS/extension/vendor namespaces found on preserved children.

    The bucket comes from the running profile: the 2.0 profile keeps the historical
    ``unsupported_modules``/``vendor_namespaces`` split, while the 2.1 profile separates the
    ITS Module and the (informative, non-XLIFF-defined) Change Tracking extension so a 2.1
    report never claims that validated ITS structures were merely "unsupported".
    """
    for child in foreign_children(el):
        ns = namespace_of(child.tag)
        bucket, label = profile.classify_foreign(ns)
        label = label or "(none)"
        if label not in stats.setdefault(bucket, []):
            stats[bucket].append(label)


__all__ = ["parse_xliff2_document", "read_xliff2_root"]
