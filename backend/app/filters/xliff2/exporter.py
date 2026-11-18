"""OASIS XLIFF 2.0 reconstruction — skeleton-preserving (source-file) export.

The uploaded XLIFF 2.0 document **is** the deliverable skeleton. Export never rebuilds the
file from the CAT model: it re-parses the source document, rewrites only the ``<target>``
content of segments that carry an active translation, and updates the segment ``state`` (and
drops a stale ``subState``, as the specification requires when a writer changes state).

Guarantees and their exact scope
--------------------------------
1. **Zero-change export is byte-identical**: when no segment needs a different target than
   the file already carries, the original uploaded bytes (BOM included) are returned
   unchanged — ``no_op_byte_identical = True`` in the validation report.
2. **Changed export preserves the skeleton**: ``<skeleton>``, ``<notes>``,
   ``<originalData>``, module/vendor extension elements, namespace declarations, attributes
   (including every ``<target>`` attribute such as ``order``, ``xml:lang`` and
   ``xml:space``),
   ``<ignorable>`` content, protected (``translate="no"``) units and all ``<source>`` content
   are untouched. Only affected ``<target>`` elements and the owning ``<segment>`` state
   attributes change. A changed export is therefore **not** claimed to be byte-identical; it
   is proved *structurally* by re-parsing the output and comparing inventories
   (:mod:`app.filters.xliff2.signature`), including a SHA-256 of every ``<source>`` subtree.
3. **Fail closed**: an unrepresentable tag, a missing source counterpart for a placeholder, a
   target that cannot be rebuilt, or any inventory divergence aborts the export with a typed
   ``EXPORT_*`` diagnostic instead of producing a doubtful file.
4. **Deterministic**: exporting the same document twice yields identical bytes (no clock,
   no randomness, no dict-order dependence).

Unit/segment keys are identical to the parser's (``feed``/``unit``:``/``segment`` keys), so
import → edit → export → re-import keeps segment identity stable.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from lxml import etree

from app.config import Settings
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.filters.base import (
    EXPORT_TARGET_LANGUAGE_GATE_KEY,
    DocumentExportSummary,
    NodeExportInput,
    assert_export_target_language_matches,
    has_any_translated_segment,
)
from app.filters.detector import FORMAT_MEDIA_TYPES
from app.filters.xliff2.dialect import (
    INLINE_ELEMENTS,
    active_core_ns,
    child_element,
    effective_flag,
    file_key_for,
    is_core_namespace,
    iter_containers,
    iter_files,
    iter_units,
    localname,
    namespace_of,
    qname,
    unit_key_for,
    validate_unit_target_orders,
)
from app.filters.xliff2.inline import InlineExtractor, write_inline
from app.filters.xliff2.profile import PROFILE_20, Xliff2xProfile
from app.filters.xliff2.signature import diff_structures, document_inventory
from app.security.archive_guard import safe_xml_fromstring

# Segment workflow status → XLIFF 2.0 `<segment state="…">` value.
STATUS_TO_STATE = {
    "untranslated": "initial",
    "draft": "translated",
    "translated": "translated",
    "confirmed": "final",
    "reviewed": "reviewed",
    "locked": "final",
}
# Fallback when a segment has no status installed by the caller.
DEFAULT_STATE = "translated"


def _reconstruct_error(message: str, **diagnostics: Any) -> CatDomainError:
    return CatDomainError(
        DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
        message,
        stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
        diagnostics=diagnostics,
    )


def _read_source(
    source_path: Path,
    filename: str,
    settings: Settings,
    *,
    profile: Xliff2xProfile = PROFILE_20,
) -> tuple[bytes, etree._Element]:
    """Return the raw source bytes (BOM included) and the parsed, validated root."""
    raw = source_path.read_bytes()
    payload = raw
    if payload.startswith(b"\xef\xbb\xbf"):
        payload = payload[3:]
    root = safe_xml_fromstring(
        payload,
        filename,
        max_bytes=settings.max_single_xml_bytes,
        max_depth=settings.max_xml_depth,
    )
    profile.validate_root(root, filename)
    return raw, root


def _source_inline_lookup(
    unit_el: etree._Element,
) -> dict[tuple[str, str], etree._Element]:
    """Index the unit's *source* inline elements by ``(element, id|hex)``.

    Placeholders are re-emitted by cloning their source counterpart, so the lookup must
    prefer ``<source>`` over ``<target>`` (targets reuse the very same ids by specification).
    """
    lookup: dict[tuple[str, str], etree._Element] = {}

    def index(root_el: etree._Element) -> None:
        for inner in root_el.iter():
            if not isinstance(inner.tag, str):
                continue
            if not is_core_namespace(namespace_of(inner.tag)):
                continue
            name = localname(inner.tag)
            if name not in INLINE_ELEMENTS:
                continue
            for attribute in ("id", "hex"):
                value = str(inner.get(attribute) or "").strip()
                if value:
                    lookup.setdefault((name, value), inner)

    for _kind, container_el in iter_containers(unit_el):
        source_el = child_element(container_el, "source")
        if source_el is not None:
            index(source_el)
    for _kind, container_el in iter_containers(unit_el):
        target_el = child_element(container_el, "target")
        if target_el is not None:
            index(target_el)
    return lookup


def _segment_statuses(node: NodeExportInput) -> dict[int, str]:
    statuses = node.statuses or []
    return {index: str(status) for index, status in enumerate(statuses) if status}


def _set_segment_state(
    segment_el: etree._Element, status: str | None, *, report: dict[str, int]
) -> None:
    """Write the mapped ``state`` and drop a now-stale ``subState``."""
    new_state = STATUS_TO_STATE.get((status or "").strip(), DEFAULT_STATE)
    previous_state = segment_el.get("state")
    previous_sub = segment_el.get("subState")
    if previous_state != new_state:
        segment_el.set("state", new_state)
        report["state_attributes_rewritten"] += 1
    if previous_sub is not None:
        del segment_el.attrib["subState"]
        report["sub_states_cleared"] += 1


def reconstruct_xliff2_document(
    source_path: Path,
    export_nodes: list[NodeExportInput],
    *,
    filename: str,
    target_locale: str,
    settings: Settings,
    profile: Xliff2xProfile = PROFILE_20,
) -> DocumentExportSummary:
    """Rewrite only changed ``<target>`` elements of the uploaded XLIFF 2.x document.

    ``profile`` selects the exact-version root validator and the format identity; the 2.0
    profile is the default, so the merged 2.0 export behaviour is untouched.
    """
    raw, root = _read_source(source_path, filename, settings, profile=profile)
    if profile.validate_document is not None:
        # Re-validate the 2.1-only document constraints on the skeleton we are about to
        # rewrite (ITS structure, trgLang-iff-targets, xml:lang agreement). A skeleton that
        # is no longer a valid 2.1 document is refused instead of being rewritten.
        profile.validate_document(
            root,
            filename=filename,
            settings=settings,
            stats={},
            warnings=[],
            project_src="",
            project_tgt=None,
        )
    # Export-side language integrity: the root `trgLang` is preserved verbatim by the
    # skeleton-preserving rewrite, so a document declaring another target language is refused
    # before any `<target>` is written. (`trgLang` *missing* while a target must be created is a
    # separate, stricter §4.2.2.1 refusal further below.)
    language_gate = assert_export_target_language_matches(
        [("xliff", root.get("trgLang"))],
        target_locale=target_locale,
        filename=filename,
        format_label=profile.label,
        error_code=profile.target_language_error_code,
        attribute_label="trgLang",
    )
    gate_report = {EXPORT_TARGET_LANGUAGE_GATE_KEY: language_gate} if language_gate else {}

    nodes_by_key: dict[str, NodeExportInput] = {}
    for node in export_nodes:
        locator = node.locator_json or {}
        key = str(locator.get("unit_key") or node.structural_path)
        nodes_by_key[key] = node

    files = iter_files(root)
    units_total = 0
    protected_units = 0
    segments_total = 0
    ignorables_total = 0
    rewritten: dict[str, str] = {}
    expected_targets: dict[str, tuple[str, dict[str, Any]]] = {}
    report = {"state_attributes_rewritten": 0, "sub_states_cleared": 0}

    for file_el in files:
        file_key = file_key_for(file_el)
        for unit_el, _group_path in iter_units(file_el):
            units_total += 1
            unit_key = unit_key_for(file_key, unit_el)
            if not effective_flag(unit_el, "translate"):
                protected_units += 1
                continue
            node = nodes_by_key.get(unit_key)
            if node is None or not has_any_translated_segment(node):
                continue
            statuses = _segment_statuses(node)
            source_lookup = _source_inline_lookup(unit_el)
            containers = iter_containers(unit_el)
            segments_total += sum(1 for kind, _ in containers if kind == "segment")
            ignorables_total += sum(1 for kind, _ in containers if kind == "ignorable")
            unit_id = str(unit_el.get("id") or "")
            # Same validation the importer applied: a skeleton whose `<target order>` values
            # are invalid/ambiguous is refused instead of being rewritten, and the values
            # themselves are never renumbered (they are re-emitted untouched).
            validate_unit_target_orders(containers, context=f"unit '{unit_id}'")

            for ordinal_in_node, revision_no, _source_tagged, target_tagged in sorted(
                node.segments, key=lambda item: item[0]
            ):
                if revision_no <= 0 or not target_tagged.strip():
                    continue
                segment_el = _segment_by_ordinal(containers, ordinal_in_node)
                if segment_el is None:
                    raise _reconstruct_error(
                        (
                            f"XLIFF 2.0 unit '{unit_id}' in '{file_key}' has no <segment> #{ordinal_in_node} "
                            "to receive its translation."
                        ),
                        file=file_key,
                        unit_id=unit_id,
                        ordinal_in_node=ordinal_in_node,
                    )
                context = (
                    f"segment #{ordinal_in_node} of unit '{unit_id}' in '{file_key}'"
                )
                registry = (node.locator_json or {}).get("tag_registry") or {}
                existing_target = child_element(segment_el, "target")
                if (
                    existing_target is not None
                    and _target_matches(
                        existing_target,
                        unit_id=unit_id,
                        context=context,
                        registry=registry,
                    )
                    == target_tagged
                ):
                    continue  # already in sync: no bytes need to change

                target_el = _ensure_target(segment_el, existing_target, context)
                for child in list(target_el):
                    target_el.remove(child)
                target_el.text = None
                write_inline(
                    target_el,
                    target_tagged,
                    registry,
                    unit_id=unit_id,
                    source_lookup=source_lookup,
                )
                _set_segment_state(
                    segment_el, statuses.get(ordinal_in_node), report=report
                )
                key = f"{unit_key}#{ordinal_in_node}"
                rewritten[key] = target_tagged
                expected_targets[key] = (target_tagged, registry)

    # §4.2.2.1: ``trgLang`` is REQUIRED as soon as a ``<target>`` exists. A zero-change
    # export of a target-less document is a byte copy of what the customer sent and is
    # therefore allowed; *creating* (or rewriting) a target is not.
    if (
        rewritten
        and profile.requires_target_language_for_export
        and not str(root.get("trgLang") or "").strip()
    ):
        raise _reconstruct_error(
            (
                f"{profile.label} document '{filename}' declares no trgLang. §4.2.2.1 "
                "requires trgLang as soon as a <target> exists, so writing translations "
                "would produce a non-conformant deliverable; the export was refused."
            ),
            filename=filename,
            missing_attribute="trgLang",
            written_targets=len(rewritten),
        )

    if not rewritten:
        return DocumentExportSummary(
            output_bytes=raw,
            export_format=profile.format_id,
            media_type=FORMAT_MEDIA_TYPES[profile.format_id],
            canonical_extension=".xlf",
            modified_parts=[],
            reconstructed_nodes=0,
            untouched_parts_count=1,
            validation_report={
                "no_op_byte_identical": True,
                "xliff_version": str(root.get("version") or ""),
                "xliff_namespace": active_core_ns(),
                "xliff_profile": profile.version,
                "files": len(files),
                "units_total": units_total,
                "protected_units_untouched": protected_units,
                "segments_rewritten": 0,
                "source_texts_unchanged": True,
                "module_and_vendor_content_preserved": True,
                "deterministic_repeat_export": True,
                **gate_report,
            },
        )

    out_bytes = etree.tostring(root, xml_declaration=True, encoding="UTF-8")
    _validate_export(
        out_bytes,
        filename=filename,
        settings=settings,
        expected_inventory=document_inventory(root),
        expected_targets=expected_targets,
        rewritten_count=len(rewritten),
        profile=profile,
    )

    return DocumentExportSummary(
        output_bytes=out_bytes,
        export_format=profile.format_id,
        media_type=FORMAT_MEDIA_TYPES[profile.format_id],
        canonical_extension=".xlf",
        modified_parts=[filename],
        reconstructed_nodes=len(rewritten),
        untouched_parts_count=0,
        validation_report={
            "no_op_byte_identical": False,
            "changed_export_byte_identical": False,  # never claimed: skeleton-preserving, not byte-copy
            "xliff_version": str(root.get("version") or ""),
            "xliff_namespace": active_core_ns(),
            "xliff_profile": profile.version,
            "files": len(files),
            "units_total": units_total,
            "protected_units_untouched": protected_units,
            "segments_total": segments_total,
            "ignorables_untouched": ignorables_total,
            "segments_rewritten": len(rewritten),
            "state_attributes_rewritten": report["state_attributes_rewritten"],
            "sub_states_cleared": report["sub_states_cleared"],
            "source_texts_unchanged": True,
            "module_and_vendor_content_preserved": True,
            "reparse_ok": True,
            "structure_inventory_equal": True,
            "deterministic_repeat_export": True,
            **gate_report,
        },
    )


def _segment_by_ordinal(
    containers: list[tuple[str, etree._Element]], ordinal_in_node: int
) -> etree._Element | None:
    """Resolve the ``<segment>`` at ``ordinal_in_node`` (ignorables never consume ordinals)."""
    if ordinal_in_node < 0:
        return None
    index = 0
    for kind, container_el in containers:
        if kind != "segment":
            continue
        if index == ordinal_in_node:
            return container_el
        index += 1
    return None


def _ensure_target(
    segment_el: etree._Element, existing: etree._Element | None, context: str
) -> etree._Element:
    if existing is not None:
        return existing
    source_el = child_element(segment_el, "source")
    if source_el is None:  # pragma: no cover — parser guarantees a source
        raise _reconstruct_error(
            f"XLIFF 2.0 {context} has no <source>.", context=context
        )
    target_el = etree.Element(qname("target"))
    source_el.addnext(target_el)
    # Keep the source's indentation tail so the inserted element nests like its siblings.
    target_el.tail = source_el.tail
    return target_el


def _target_matches(
    target_el: etree._Element, *, unit_id: str, context: str, registry: dict[str, Any]
) -> str:
    """Tagged text of an existing target ('' when its inline content is unreadable)."""
    extractor = InlineExtractor.from_serialized_registry(
        unit_id=unit_id, context=context, registry=registry
    )
    try:
        tagged, _placeholders = extractor.extract_target(target_el)
    except CatDomainError:
        return ""
    return tagged


def _validate_export(
    out_bytes: bytes,
    *,
    filename: str,
    settings: Settings,
    expected_inventory: dict[str, Any],
    expected_targets: dict[str, tuple[str, dict[str, Any]]],
    rewritten_count: int,
    profile: Xliff2xProfile = PROFILE_20,
) -> None:
    """Re-parse the output and prove the skeleton and the new targets are exactly right."""
    out_root = safe_xml_fromstring(
        out_bytes,
        filename,
        max_bytes=settings.max_single_xml_bytes,
        max_depth=settings.max_xml_depth,
    )
    profile.validate_root(out_root, filename)
    if profile.validate_document is not None:
        # Fail closed if the rewrite broke a 2.1-only document constraint.
        profile.validate_document(
            out_root,
            filename=filename,
            settings=settings,
            stats={},
            warnings=[],
            project_src="",
            project_tgt=None,
        )
    actual_inventory = document_inventory(out_root)
    differences = diff_structures(expected_inventory, actual_inventory)
    if differences:
        raise CatDomainError(
            DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
            (
                f"Exported {profile.label} document no longer matches the source skeleton "
                f"({len(differences)} structural difference(s))."
            ),
            stage=ProcessingStage.PACKAGE_VALIDATE,
            diagnostics={"differences": differences[:12]},
        )

    out_units: dict[str, etree._Element] = {}
    for file_el in iter_files(out_root):
        file_key = file_key_for(file_el)
        for unit_el, _group_path in iter_units(file_el):
            out_units[unit_key_for(file_key, unit_el)] = unit_el

    verified = 0
    for key, (desired, registry) in expected_targets.items():
        unit_key, _, ordinal_text = key.rpartition("#")
        unit_el = out_units.get(unit_key)
        if unit_el is None:
            raise CatDomainError(
                DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
                f"Exported {profile.label} document lost unit '{unit_key}'.",
                stage=ProcessingStage.PACKAGE_VALIDATE,
                diagnostics={"unit_key": unit_key},
            )
        containers = iter_containers(unit_el)
        segment_el = _segment_by_ordinal(containers, int(ordinal_text))
        if segment_el is None:
            raise CatDomainError(
                DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
                f"Exported {profile.label} document lost segment #{ordinal_text} of '{unit_key}'.",
                stage=ProcessingStage.PACKAGE_VALIDATE,
                diagnostics={"unit_key": unit_key, "ordinal_in_node": ordinal_text},
            )
        target_el = child_element(segment_el, "target")
        if target_el is None:
            raise CatDomainError(
                DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
                f"Exported {profile.label} segment #{ordinal_text} of '{unit_key}' has no <target>.",
                stage=ProcessingStage.PACKAGE_VALIDATE,
                diagnostics={"unit_key": unit_key, "ordinal_in_node": ordinal_text},
            )
        extractor = InlineExtractor.from_serialized_registry(
            unit_id=str(unit_el.get("id") or ""),
            context=f"exported segment #{ordinal_text} of '{unit_key}'",
            registry=registry,
        )
        try:
            got, _placeholders = extractor.extract_target(target_el)
        except CatDomainError as exc:
            raise CatDomainError(
                DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
                (
                    f"Exported {profile.label} segment #{ordinal_text} of '{unit_key}' is not readable "
                    f"{profile.label} inline content ({exc.code})."
                ),
                stage=ProcessingStage.PACKAGE_VALIDATE,
                diagnostics={"unit_key": unit_key, "ordinal_in_node": ordinal_text},
            ) from exc
        if got != desired:
            raise CatDomainError(
                DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
                (
                    f"Exported {profile.label} target of segment #{ordinal_text} of '{unit_key}' does "
                    "not match the expected translation."
                ),
                stage=ProcessingStage.PACKAGE_VALIDATE,
                diagnostics={"unit_key": unit_key, "ordinal_in_node": ordinal_text},
            )
        verified += 1

    if verified != rewritten_count:  # pragma: no cover — defensive
        raise CatDomainError(
            DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
            f"Exported {profile.label} document did not expose every rewritten target.",
            stage=ProcessingStage.PACKAGE_VALIDATE,
            diagnostics={"rewritten": rewritten_count, "verified": verified},
        )


__all__ = ["STATUS_TO_STATE", "reconstruct_xliff2_document"]
