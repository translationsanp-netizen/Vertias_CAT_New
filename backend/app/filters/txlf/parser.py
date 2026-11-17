"""TXLF import — Wordfast bilingual documents to canonical CAT nodes/segments.

Scope (verified against genuine Wordfast/GlobalSight-generated exports and public documentation;
see ``docs/txlf-wordfast-workflow.md`` for the evidence record and the compatibility matrix):

**Modelled (editable).** One CAT node per ``<trans-unit>``. Wordfast Pro has already segmented
the text, so the normal shape is one segment per unit; a unit that also carries
``<seg-source>`` with ``<mrk mtype="seg" mid="…">`` marks is modelled as one segment per mark,
with the ``mid`` recorded so the export can write the matching target mark. Segment identity is
the file key plus the unit id (plus the mark id), never the Wordfast ``gs4tr:uuid`` (a
per-job identifier, not a segment identifier).

**Preserved, not modelled.** The whole ``<header>`` (``<skl><internal-file>`` skeleton,
``<phase-group>``, ``<tool>``), every gs4tr file attribute (``gs4tr:uuid``, ``gs4tr:wordcount``,
``gs4tr:total-segment-count``, ``gs4tr:translated-segment-count``, ``gs4tr:target-eol``,
``gs4tr:target-encoding``, ``gs4tr:md5checksum``, ``gs4tr:simplifier``,
``gs4tr:system-attributes``, ``gs4tr:xliff-module-version``, ``gs4tr:filter-configuration``,
``gs4tr:editor-options``), every unit state attribute (``gs4tr:locked``, ``gs4tr:editStatus``,
``gs4tr:score``/``gs4tr:repscore``, ``gs4tr:seginfo``, ``gs4tr:engine``, ``gs4tr:wordcount``),
the ``gs4tr:ws`` whitespace elements, ``<note>``, ``<alt-trans>``, ``<context-group>`` and
unknown attributes. They are read for reporting and never rewritten.

**Rejected (fail closed).** A root that is not XLIFF 1.2, an XLIFF 1.2 document with no gs4tr
usage (a plain XLIFF renamed ``.txlf``), a sibling vendor dialect (memoQ/Phrase),
units without an ``id``, duplicate unit ids, nested trans-units, missing or duplicated
``<source>``/``<target>``, unsupported or unbalanced inline elements, ``gs4tr`` elements inside
segment content, and an exceeded unit/segment/group-depth limit.

Target carry-over follows the platform's strict interchange policy: a shipped translation is
imported as revision 1 (``origin='import'``) only when the unit is neither locked nor
``translate="no"``, the file's target language matches the project target, the XLIFF ``state``
is an importable translation state, and the content passes structural/placeholder validation
against its own source. Everything else is preserved untouched and reported.
"""

from __future__ import annotations

import re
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
from app.filters.txlf.dialect import (
    GS4TR_UNIT_CHILDREN,
    XLIFF_UNIT_CHILDREN,
    attribute_snapshot,
    file_key,
    find_child,
    group_depth,
    gs_attr,
    iter_files,
    iter_trans_units,
    localname,
    namespace_of,
    nested_trans_unit_parent,
    segment_key,
    txlf_inventory,
    unit_key,
    validate_dialect_root,
)
from app.filters.txlf.inline import TxlfInlineExtractor, extract_inline
from app.filters.txlf.segments import ADAPTATION_STATES, read_unit_state, unit_metadata
from app.filters.txlf.signature import (
    container_signature,
    profiles_match,
    tagged_signature,
)
from app.interchange.xliff import XLIFF_NS
from app.security.archive_guard import (
    safe_xml_fromstring,
    validate_utf8_text_document_safety,
)
from app.segmentation.srx_segmenter import PROFILE_VERSION_DEFAULT


def _unit_children(tu: etree._Element, *, unit_id: str) -> dict[str, Any]:
    """Validate a unit's direct children and return the ones this filter understands."""
    sources: list[etree._Element] = []
    targets: list[etree._Element] = []
    seg_sources: list[etree._Element] = []
    ws_elements: list[etree._Element] = []
    known: list[str] = []
    unknown_xliff: list[str] = []
    foreign: list[str] = []

    for child in tu:
        if not isinstance(child.tag, str):
            continue
        ns = namespace_of(child.tag)
        name = localname(child.tag)
        if ns == XLIFF_NS:
            if name == "source":
                sources.append(child)
            elif name == "target":
                targets.append(child)
            elif name == "seg-source":
                seg_sources.append(child)
            elif name in XLIFF_UNIT_CHILDREN:
                known.append(name)
            else:
                unknown_xliff.append(name)
            continue
        from app.filters.txlf.dialect import TXLF_NS

        if ns == TXLF_NS:
            if name in GS4TR_UNIT_CHILDREN:
                ws_elements.append(child)
                continue
            raise CatDomainError(
                DiagnosticErrorCode.TXLF_UNSUPPORTED_STRUCTURE,
                (
                    f"TXLF trans-unit '{unit_id}' carries gs4tr element <{name}>, which this "
                    "filter does not model. Unknown vendor elements are never guessed at."
                ),
                stage=ProcessingStage.INTERCHANGE_PARSE,
                http_status=400,
                diagnostics={"unit_id": unit_id, "element": name},
            )
        foreign.append(f"{{{ns or '(none)'}}}{name}")

    if unknown_xliff:
        raise CatDomainError(
            DiagnosticErrorCode.TXLF_UNSUPPORTED_STRUCTURE,
            (
                f"TXLF trans-unit '{unit_id}' contains unsupported XLIFF 1.2 element(s) "
                f"{sorted(set(unknown_xliff))}."
            ),
            stage=ProcessingStage.INTERCHANGE_PARSE,
            http_status=400,
            diagnostics={"unit_id": unit_id, "elements": sorted(set(unknown_xliff))},
        )
    if foreign:
        raise CatDomainError(
            DiagnosticErrorCode.TXLF_UNSUPPORTED_STRUCTURE,
            (
                f"TXLF trans-unit '{unit_id}' contains foreign-namespace element(s) {foreign}; "
                "vendor extension content inside a unit cannot be modelled safely."
            ),
            stage=ProcessingStage.INTERCHANGE_PARSE,
            http_status=400,
            diagnostics={"unit_id": unit_id, "elements": foreign[:10]},
        )
    for label, items in (("source", sources), ("target", targets), ("seg-source", seg_sources)):
        if len(items) > 1:
            raise CatDomainError(
                DiagnosticErrorCode.TXLF_UNSUPPORTED_STRUCTURE,
                (
                    f"TXLF trans-unit '{unit_id}' has {len(items)} <{label}> elements; XLIFF "
                    f"1.2 allows at most one, and a duplicated {label} has no safe meaning."
                ),
                stage=ProcessingStage.INTERCHANGE_PARSE,
                http_status=400,
                diagnostics={"unit_id": unit_id, "element": label, "count": len(items)},
            )
    if seg_sources and sources:
        # XLIFF 1.2 keeps <source> beside <seg-source>; the segmented content is authoritative.
        pass
    return {
        "source": sources[0] if sources else None,
        "target": targets[0] if targets else None,
        "seg_source": seg_sources[0] if seg_sources else None,
        "ws": ws_elements,
        "xliff_children": known,
        "unit_attributes": attribute_snapshot(tu),
    }


def _seg_marks(seg_source: etree._Element, *, unit_id: str) -> list[etree._Element]:
    """``<mrk mtype="seg">`` children of a ``<seg-source>``, in document order."""
    marks: list[etree._Element] = []
    for child in seg_source:
        if not isinstance(child.tag, str) or namespace_of(child.tag) != XLIFF_NS:
            raise CatDomainError(
                DiagnosticErrorCode.TXLF_UNSUPPORTED_STRUCTURE,
                (
                    f"TXLF trans-unit '{unit_id}' has non-XLIFF content inside <seg-source>; "
                    "only <mrk mtype=\"seg\"> segmentation marks are modelled."
                ),
                stage=ProcessingStage.INTERCHANGE_PARSE,
                http_status=400,
                diagnostics={"unit_id": unit_id},
            )
        if localname(child.tag) != "mrk" or str(child.get("mtype") or "") != "seg":
            raise CatDomainError(
                DiagnosticErrorCode.TXLF_UNSUPPORTED_STRUCTURE,
                (
                    f"TXLF trans-unit '{unit_id}' has a <{localname(child.tag)}> inside "
                    "<seg-source> that is not a <mrk mtype=\"seg\"> mark."
                ),
                stage=ProcessingStage.INTERCHANGE_PARSE,
                http_status=400,
                diagnostics={"unit_id": unit_id, "element": localname(child.tag)},
            )
        marks.append(child)
    seen: set[str] = set()
    for mark in marks:
        mid = str(mark.get("mid") or "").strip()
        if not mid:
            raise CatDomainError(
                DiagnosticErrorCode.TXLF_MISSING_UNIT_ID,
                (
                    f"TXLF trans-unit '{unit_id}' has a segmentation mark without a mid; "
                    "segment identity cannot be established."
                ),
                stage=ProcessingStage.INTERCHANGE_PARSE,
                http_status=400,
                diagnostics={"unit_id": unit_id, "reason": "missing_mid"},
            )
        if mid in seen:
            raise CatDomainError(
                DiagnosticErrorCode.TXLF_DUPLICATE_UNIT_ID,
                (
                    f"TXLF trans-unit '{unit_id}' repeats mid '{mid}'; duplicate segment "
                    "identity would make the deliverable ambiguous."
                ),
                stage=ProcessingStage.INTERCHANGE_PARSE,
                http_status=400,
                diagnostics={"unit_id": unit_id, "mid": mid, "reason": "duplicate_mid"},
            )
        seen.add(mid)
    return marks


def _target_marks(target: etree._Element) -> dict[str, etree._Element]:
    """``<mrk mtype="seg" mid>`` children of a ``<target>``, keyed by mid."""
    out: dict[str, etree._Element] = {}
    for child in target:
        if (
            isinstance(child.tag, str)
            and namespace_of(child.tag) == XLIFF_NS
            and localname(child.tag) == "mrk"
            and str(child.get("mtype") or "") == "seg"
        ):
            mid = str(child.get("mid") or "").strip()
            if mid:
                out[mid] = child
    return out


def _has_target_text(target: etree._Element | None, *, marks: dict[str, etree._Element] | None = None) -> bool:
    if target is None:
        return False
    if marks:
        return any(
            "".join(mark.itertext()).strip() != "" or len(mark) > 0 for mark in marks.values()
        )
    return "".join(target.itertext()).strip() != "" or len(target) > 0


_CODE_RE = re.compile(r"<(/?)(g\d+|x\d+|ph\d+)\s*/?>")


def _codes_in_tagged(tagged: str) -> list[str]:
    return [m.group(2) for m in _CODE_RE.finditer(tagged) if not m.group(1)]


def _remap_target_codes(
    raw_tagged: str,
    *,
    source_tagged: str,
    source_registry: dict[str, Any],
) -> str | None:
    """Re-express a target's tagged text on the source container's tag codes.

    Wordfast may renumber ``bpt``/``ept`` ids between the source and the target container. The
    code *sequence* is what must match, so the platform compares profiles and then adopts this
    slot's source codes positionally. Returns ``None`` when the two sequences differ in length or
    when one target code would have to stand for two different source codes.
    """
    _ = source_registry
    target_occurrences = _codes_in_tagged(raw_tagged)
    source_occurrences = _codes_in_tagged(source_tagged)
    if len(target_occurrences) != len(source_occurrences):
        return None
    mapping: dict[str, str] = {}
    for target_code, source_code in zip(target_occurrences, source_occurrences, strict=True):
        if target_code in mapping and mapping[target_code] != source_code:
            return None
        mapping[target_code] = source_code
    return _CODE_RE.sub(
        lambda m: (
            f"<{m.group(1)}{mapping.get(m.group(2), m.group(2))}"
            f"{'/>' if m.group(0).endswith('/>') else '>'}"
        ),
        raw_tagged,
    )


def parse_txlf_document(
    file_path: Path,
    filename: str,
    *,
    source_locale: str,
    target_locale: str | None = None,
    segmentation_profile_version: str = PROFILE_VERSION_DEFAULT,
    extraction_options: dict[str, Any] | None = None,
    settings: Settings,
) -> ParsedDocxResult:
    """Parse a Wordfast TXLF document into canonical CAT nodes/segments."""
    _ = extraction_options
    detected = detect_and_validate_document(file_path, filename, settings)
    _text, _bom, raw = validate_utf8_text_document_safety(
        file_path, filename, settings, check_html_dtd=False
    )
    if raw.startswith(b"\xef\xbb\xbf"):
        raw = raw[3:]
    root = safe_xml_fromstring(
        raw,
        filename,
        max_bytes=settings.max_single_xml_bytes,
        max_depth=settings.max_xml_depth,
        # Wordfast stores the original document skeleton as CDATA/escaped XML in
        # <skl><internal-file> and expects it back the same way.
        strip_cdata=False,
    )
    evidence = validate_dialect_root(root, filename)

    warnings: list[dict[str, Any]] = []
    nodes: list[ExtractedNodeData] = []
    node_order = 0
    global_seg_ordinal = 0
    stats_extra: dict[str, Any] = {
        "profile": "txlf",
        "files": 0,
        "trans_units": 0,
        "translatable_units": 0,
        "protected_units": 0,
        "empty_units": 0,
        "segments": 0,
        "seg_source_units": 0,
        "targets_imported": 0,
        "targets_rejected": 0,
        "targets_language_skipped": 0,
        "targets_state_skipped": 0,
        "adaptation_state_targets": 0,
        "unknown_state_units": 0,
        "locked_units": 0,
        "translate_no_units": 0,
        "notes": 0,
        "ws_elements": 0,
        "inline_codes": 0,
        "state_histogram": {},
        "edit_status_histogram": {},
        "files_with_skl": 0,
        "files_with_uuid": 0,
        "detection_evidence": evidence,
        "inventory": {},
    }
    project_tgt = canonicalize_bcp47(target_locale) if target_locale else None

    files = iter_files(root)
    if not files:
        raise CatDomainError(
            DiagnosticErrorCode.TXLF_MALFORMED,
            f"TXLF document '{filename}' contains no <file> elements.",
            stage=ProcessingStage.INTERCHANGE_PARSE,
            http_status=400,
            diagnostics={"filename": filename},
        )
    stats_extra["inventory"] = txlf_inventory(root)

    seen_file_keys: set[str] = set()
    for f_index, file_el in enumerate(files):
        stats_extra["files"] += 1
        part = file_key(file_el, f_index, seen_file_keys)

        depth = group_depth(file_el)
        if depth > settings.max_txlf_group_depth:
            raise CatDomainError(
                DiagnosticErrorCode.TXLF_LIMIT_EXCEEDED,
                (
                    f"TXLF file '{part}' nests <group> elements {depth} deep, above the "
                    f"configured limit of {settings.max_txlf_group_depth}."
                ),
                stage=ProcessingStage.INTERCHANGE_PARSE,
                http_status=400,
                diagnostics={"part_name": part, "group_depth": depth},
            )

        if file_el.get(gs_attr("uuid")):
            stats_extra["files_with_uuid"] += 1
        header = find_child(file_el, "header")
        if header is not None and find_child(header, "skl") is not None:
            stats_extra["files_with_skl"] += 1

        file_src_lang = file_el.get("source-language")
        file_tgt_lang = file_el.get("target-language")
        file_tgt_canonical = canonicalize_bcp47(str(file_tgt_lang)) if file_tgt_lang else None
        if not file_tgt_lang:
            warnings.append(
                {
                    "code": "txlf.target_language_missing",
                    "part_name": part,
                    "message": (
                        "Wordfast file declares no target-language; shipped targets are not "
                        "imported (a bilingual unit without a declared language pair cannot be "
                        "proven to be this project's language)."
                    ),
                }
            )
        elif project_tgt and file_tgt_canonical != project_tgt:
            warnings.append(
                {
                    "code": "txlf.target_language_mismatch",
                    "part_name": part,
                    "message": (
                        f"Wordfast file declares target-language '{file_tgt_lang}' but the "
                        f"project target locale is '{target_locale}'; the project locale is "
                        "authoritative and shipped targets were not imported."
                    ),
                }
            )

        units = iter_trans_units(file_el)
        if len(units) > settings.max_txlf_trans_units:
            raise CatDomainError(
                DiagnosticErrorCode.TXLF_LIMIT_EXCEEDED,
                (
                    f"TXLF file '{part}' has {len(units)} trans-units, above the configured "
                    f"limit of {settings.max_txlf_trans_units}."
                ),
                stage=ProcessingStage.INTERCHANGE_PARSE,
                http_status=400,
                diagnostics={"part_name": part, "trans_units": len(units)},
            )

        unit_ids: set[str] = set()
        for t_index, tu in enumerate(units):
            stats_extra["trans_units"] += 1
            if nested_trans_unit_parent(tu) is not None:
                raise CatDomainError(
                    DiagnosticErrorCode.TXLF_UNSUPPORTED_STRUCTURE,
                    "TXLF document nests a <trans-unit> inside another <trans-unit>.",
                    stage=ProcessingStage.INTERCHANGE_PARSE,
                    http_status=400,
                    diagnostics={"part_name": part},
                )
            unit_id = (tu.get("id") or "").strip()
            if not unit_id:
                raise CatDomainError(
                    DiagnosticErrorCode.TXLF_MISSING_UNIT_ID,
                    (
                        f"TXLF file '{part}' has a <trans-unit> without an id; Wordfast always "
                        "writes one, and without it the unit has no stable identity."
                    ),
                    stage=ProcessingStage.INTERCHANGE_PARSE,
                    http_status=400,
                    diagnostics={"part_name": part, "unit_index": t_index},
                )
            if unit_id in unit_ids:
                raise CatDomainError(
                    DiagnosticErrorCode.TXLF_DUPLICATE_UNIT_ID,
                    (
                        f"TXLF file '{part}' repeats trans-unit id '{unit_id}'. Duplicate "
                        "identities would make the deliverable ambiguous and are refused."
                    ),
                    stage=ProcessingStage.INTERCHANGE_PARSE,
                    http_status=400,
                    diagnostics={"part_name": part, "unit_id": unit_id},
                )
            unit_ids.add(unit_id)

            tu_key = unit_key(part, tu, t_index)
            meta = _unit_children(tu, unit_id=unit_id)
            state = read_unit_state(tu)
            stats_extra["state_histogram"][str(state.state_raw)] = (
                stats_extra["state_histogram"].get(str(state.state_raw), 0) + 1
            )
            if state.edit_status:
                stats_extra["edit_status_histogram"][state.edit_status] = (
                    stats_extra["edit_status_histogram"].get(state.edit_status, 0) + 1
                )
            if state.locked:
                stats_extra["locked_units"] += 1
            if not state.translate_enabled:
                stats_extra["translate_no_units"] += 1
            if not state.state_known:
                stats_extra["unknown_state_units"] += 1

            unit_meta = unit_metadata(tu)
            stats_extra["notes"] += len(unit_meta["notes"])
            stats_extra["ws_elements"] += len(meta["ws"])

            if state.protected:
                stats_extra["protected_units"] += 1
                nodes.append(
                    ExtractedNodeData(
                        order_index=node_order,
                        node_type="txlf_protected_unit",
                        story_kind="txlf_unit",
                        part_name=part,
                        structural_path=tu_key,
                        breadcrumb=f"{part} / trans-unit {unit_id} (protected)",
                        locator_json={
                            "kind": "txlf_unit",
                            "tu_key": tu_key,
                            "unit_id": unit_id,
                            "translate": state.translate_enabled,
                            "locked": state.locked,
                            "reason": "gs4tr_locked" if state.locked else "translate_no",
                            "state": state.inventory(),
                        },
                        translatable=False,
                        segments=[],
                    )
                )
                node_order += 1
                continue

            source_el = meta["source"]
            if source_el is None:
                raise CatDomainError(
                    DiagnosticErrorCode.TXLF_MALFORMED,
                    (
                        f"TXLF trans-unit '{unit_id}' in '{part}' has no <source> element; "
                        "there is no segment text to import."
                    ),
                    stage=ProcessingStage.INTERCHANGE_PARSE,
                    http_status=400,
                    diagnostics={"part_name": part, "unit_id": unit_id},
                )

            seg_source = meta["seg_source"]
            marks = _seg_marks(seg_source, unit_id=unit_id) if seg_source is not None else []
            if marks:
                stats_extra["seg_source_units"] += 1
            target_el = meta["target"]
            target_marks = _target_marks(target_el) if target_el is not None else {}

            # ── slots: (ordinal, mid, source container, container tag registry) ──
            slots: list[tuple[int, str | None, etree._Element, Any]] = []
            if marks:
                for ordinal, mark in enumerate(marks):
                    slots.append((ordinal, str(mark.get("mid")).strip(), mark, None))
            else:
                slots.append((0, None, source_el, None))

            built: list[tuple[int, str | None, Any]] = []
            unit_src_inline = TxlfInlineExtractor(unit_id=unit_id)
            for ordinal, mid, container, _ in slots:
                src_tagged = unit_src_inline.extract(container)
                src_extract = unit_src_inline
                stats_extra["inline_codes"] += len(src_extract.inline_code_ids)
                if not src_tagged.strip():
                    continue

                initial_target = ""
                initial_status = ""
                if mid:
                    has_text = mid in target_marks and _has_target_text(
                        target_marks[mid]
                    )
                else:
                    has_text = _has_target_text(target_el)
                if has_text:
                    if not project_tgt or file_tgt_canonical != project_tgt:
                        stats_extra["targets_language_skipped"] += 1
                    elif not state.importable:
                        stats_extra["targets_state_skipped"] += 1
                        warnings.append(
                            {
                                "code": "txlf.target_state_not_imported",
                                "part_name": part,
                                "message": (
                                    f"Trans-unit '{unit_id}' carries target text but its XLIFF "
                                    f"state is '{state.state_raw or '(absent)'}'"
                                    f"{'' if state.state_known else ' (outside the verified state domain)'}"
                                    "; the text was NOT imported and stays untouched in the "
                                    "source file."
                                ),
                            }
                        )
                    else:
                        target_container: etree._Element | None
                        if mid:
                            target_container = target_marks.get(mid)
                        else:
                            target_container = target_el
                        if target_container is None:
                            target_container = meta["target"]
                        try:
                            raw_target_tagged, _target_extract = extract_inline(
                                target_container, unit_id
                            )
                        except CatDomainError:
                            ok, reason = False, "target_inline_syntax_invalid"
                        else:
                            mapped = _remap_target_codes(
                                raw_target_tagged,
                                source_tagged=src_tagged,
                                source_registry=src_extract.registry,
                            )
                            if mapped is None:
                                ok, reason = False, "target_inline_code_unpairable"
                            else:
                                ok = profiles_match(
                                    container_signature(container),
                                    tagged_signature(mapped, src_extract.registry),
                                )
                                reason = "" if ok else "target_inline_structure_mismatch"
                        if ok:
                            initial_target = mapped
                            initial_status = state.status
                            stats_extra["targets_imported"] += 1
                            if state.state_raw in ADAPTATION_STATES:
                                stats_extra["adaptation_state_targets"] += 1
                        else:
                            stats_extra["targets_rejected"] += 1
                            warnings.append(
                                {
                                    "code": "txlf.target_rejected_structural",
                                    "part_name": part,
                                    "message": (
                                        f"Trans-unit '{unit_id}' target fails structural/"
                                        f"placeholder validation against its source ({reason}); "
                                        "the target was not imported."
                                    ),
                                }
                            )

                segments, glue_plan, global_seg_ordinal = build_segments_for_tagged_block(
                    tagged_block_text=src_tagged,
                    tag_registry=src_extract.registry,
                    part_name=part,
                    structural_path=segment_key(tu_key, ordinal, mid),
                    source_locale=source_locale,
                    segmentation_profile_version=segmentation_profile_version,
                    starting_global_ordinal=global_seg_ordinal,
                    segment_sentences=False,  # Wordfast has already segmented the document
                    ordinal_in_node_override=ordinal,
                )
                if not segments:
                    continue
                segment = segments[0]
                if initial_target:
                    segment = replace(
                        segment,
                        initial_target=initial_target,
                        initial_origin="import",
                        initial_status=initial_status or "translated",
                    )
                built.append((ordinal, mid, (segment, glue_plan, src_extract)))
                if global_seg_ordinal > settings.max_txlf_segments:
                    raise CatDomainError(
                        DiagnosticErrorCode.TXLF_LIMIT_EXCEEDED,
                        (
                            f"TXLF document exceeds the configured segment limit "
                            f"({settings.max_txlf_segments})."
                        ),
                        stage=ProcessingStage.INTERCHANGE_PARSE,
                        http_status=400,
                        diagnostics={"part_name": part, "segments": global_seg_ordinal},
                    )

            if not built:
                stats_extra["empty_units"] += 1
                warnings.append(
                    {
                        "code": "txlf.empty_unit_preserved",
                        "part_name": part,
                        "message": (
                            f"Trans-unit '{unit_id}' has no translatable text; it is preserved "
                            "untouched and not offered for translation."
                        ),
                    }
                )
                continue

            segments_out = [entry[2][0] for entry in built]
            glue_plan = built[0][2][1]
            registry = built[0][2][2].registry
            stats_extra["segments"] += len(segments_out)
            stats_extra["translatable_units"] += 1

            nodes.append(
                ExtractedNodeData(
                    order_index=node_order,
                    node_type="txlf_segment",
                    story_kind="txlf_unit",
                    part_name=part,
                    structural_path=tu_key,
                    breadcrumb=(
                        f"{part} / trans-unit {unit_id}"
                        + (f" ({len(segments_out)} segmentation marks)" if marks else "")
                    ),
                    locator_json={
                        "kind": "txlf_unit",
                        "tu_key": tu_key,
                        "unit_id": unit_id,
                        "translate": True,
                        "locked": False,
                        "unit_index": t_index,
                        "glue_plan": glue_plan,
                        "tag_registry": serialize_tag_registry(registry),
                        "source_language": file_src_lang,
                        "target_language": file_tgt_lang,
                        "state": state.inventory(),
                        "unit_attributes": meta["unit_attributes"],
                        "xliff_children": meta["xliff_children"],
                        "notes": unit_meta["notes"],
                        "context_values": unit_meta["context_values"],
                        "has_seg_source": bool(marks),
                        "segment_mids": {str(o): mid for o, mid, _e in built if mid},
                        "gs4tr_ws_count": len(meta["ws"]),
                    },
                    translatable=True,
                    segments=segments_out,
                )
            )
            node_order += 1

        if file_src_lang and canonicalize_bcp47(str(file_src_lang)) != canonicalize_bcp47(source_locale):
            warnings.append(
                {
                    "code": "txlf.source_language_mismatch",
                    "part_name": part,
                    "message": (
                        f"Wordfast file declares source-language '{file_src_lang}' but the "
                        f"project source locale is '{source_locale}'; the project locale is "
                        "authoritative for QA and segmentation."
                    ),
                }
            )

    if stats_extra["adaptation_state_targets"]:
        warnings.append(
            {
                "code": "txlf.adaptation_state_imported",
                "part_name": filename,
                "message": (
                    f"{stats_extra['adaptation_state_targets']} target(s) were imported from an "
                    "XLIFF `needs-adaptation`/`needs-*-l10n` state: the text is a real "
                    "translation, but the document still marks adaptation/review work as "
                    "outstanding. The original state attribute is preserved untouched in the "
                    "file."
                ),
            }
        )
    if stats_extra["unknown_state_units"]:
        warnings.append(
            {
                "code": "txlf.unknown_state_preserved",
                "part_name": filename,
                "message": (
                    f"{stats_extra['unknown_state_units']} trans-unit(s) declare an XLIFF "
                    "`state` outside the verified domain; their shipped content was not "
                    "imported and the value is preserved untouched."
                ),
            }
        )
    if stats_extra["targets_language_skipped"]:
        warnings.append(
            {
                "code": "txlf.targets_language_skipped",
                "part_name": filename,
                "message": (
                    f"{stats_extra['targets_language_skipped']} shipped target(s) were not "
                    "imported because the file's declared target language does not match the "
                    "project target."
                ),
            }
        )

    result = finalize_parsed_document(detected=detected, nodes=nodes, warnings=warnings)
    result.stats["txlf"] = stats_extra
    return result


__all__ = ["parse_txlf_document"]
