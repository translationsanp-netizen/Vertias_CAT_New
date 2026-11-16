"""MQXLIFF import — memoQ bilingual documents to canonical CAT nodes/segments.

Scope (verified against real memoQ exports and public documentation; see
``docs/mqxliff-memoq-workflow.md`` for the evidence record and the compatibility matrix):

**Modelled (editable).** One CAT node per ``<trans-unit>`` and **one CAT segment per
``<trans-unit>``** — memoQ already segments the document and writes no ``<seg-source>`` and no
``<mrk mtype="seg">``. The segment identity is the unit id plus document order (memoQ's
``mq:segmentguid`` is verified *not* to be stable across re-exports, so it is never used as a
key).

**Preserved, not modelled.** The whole ``<header>`` (tool block, ``mq:export-path``,
``mq:docinformation``, CDATA-embedded ``mq:details`` inside ``mq:versioninfos``,
``mq:tagdefinition``, ``mq:externalpreviewinfo``), every ``mq:*`` state/history element on a
unit (``mq:minorversions``/``mq:historical-unit``, ``mq:insertedmatch``, ``mq:commitinfos``,
``mq:startingws``/``mq:endingws``, ``mq:nosplitjoins``, ``mq:originalsource``,
``mq:warnings*``), ``context-group``/``context``, ``<note>``, ``<alt-trans>`` and unknown
memoQ attributes. They are read for reporting and never rewritten, so they round-trip
untouched.

**Rejected (fail closed).** Non-memoQ dialect (``.mqxliff`` without memoQ namespace usage,
``.mqxlz`` package, Phrase ``.mxliff``), XLIFF versions other than 1.2, units without an id,
duplicate unit ids, nested trans-units, missing/duplicated ``<source>``/``<target>``,
``<seg-source>``/``<mrk mtype="seg">`` structures, unsupported inline elements, unbalanced or
crossed inline code pairs, and unexpected foreign-namespace elements inside a unit.

Target carry-over follows the platform's strict interchange policy: a shipped translation is
imported as revision 1 (``origin='import'``) only when the unit is not locked, the file's
target language matches the project target, memoQ's ``mq:status`` says the content is a real
translation (never ``NotStarted``/an unknown vendor state), and the content passes structural
and placeholder validation against its own source.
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
from app.filters.mqxliff.dialect import (
    MQ_NS,
    attribute_snapshot,
    effective_translate,
    file_key,
    find_child,
    iter_files,
    iter_trans_units,
    local_children,
    localname,
    mq_attr,
    namespace_of,
    nested_trans_unit_parent,
    require_xliff_ns,
    segment_key,
    unit_key,
    validate_dialect_root,
)
from app.filters.mqxliff.inline import extract_inline, remap_target_codes
from app.filters.mqxliff.segments import (
    history_container_count,
    read_unit_state,
    segment_notes,
    structural_context,
    unit_lock_reason,
    unit_metadata,
)
from app.filters.mqxliff.signature import (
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

# Direct children of a trans-unit that this filter understands structurally.
_KNOWN_UNIT_CHILDREN = {"source", "target", "note", "alt-trans", "context-group"}


def _validate_unit_children(
    tu: etree._Element,
    *,
    unit_id: str,
    part: str,
) -> tuple[etree._Element | None, etree._Element | None, dict[str, Any]]:
    """Validate a unit's direct children; return (source, target, metadata)."""
    sources: list[etree._Element] = []
    targets: list[etree._Element] = []
    unknown_xliff: set[str] = set()
    mq_children: list[str] = []
    foreign: set[str] = set()

    for child in tu:
        if not isinstance(child.tag, str):
            continue
        ns = namespace_of(child.tag)
        name = localname(child.tag)
        if ns == MQ_NS:
            mq_children.append(name)
            continue
        if ns != XLIFF_NS:
            foreign.add(f"{{{ns or '(none)'}}}{name}")
            continue
        if name == "seg-source":
            raise CatDomainError(
                DiagnosticErrorCode.MQXLIFF_UNSUPPORTED_STRUCTURE,
                (
                    f"MQXLIFF trans-unit '{unit_id}' in '{part}' contains a <seg-source> "
                    "element. memoQ writes one trans-unit per segment and never a "
                    "<seg-source>/<mrk> segmentation, so this is not an MQXLIFF segment model "
                    "and importing it would invent segment identity."
                ),
                stage=ProcessingStage.INTERCHANGE_PARSE,
                http_status=400,
                recovery_hint=(
                    "This looks like an SDL Trados Studio (SDLXLIFF) or generic XLIFF file: "
                    "import it with the filter it was produced for, or re-export it from memoQ."
                ),
                diagnostics={
                    "part_name": part,
                    "unit_id": unit_id,
                    "reason": "seg_source_present",
                },
            )
        if name == "source":
            require_xliff_ns(child, "source", f"trans-unit '{unit_id}' in '{part}'")
            sources.append(child)
        elif name == "target":
            require_xliff_ns(child, "target", f"trans-unit '{unit_id}' in '{part}'")
            targets.append(child)
        elif name in _KNOWN_UNIT_CHILDREN:
            require_xliff_ns(child, name, f"trans-unit '{unit_id}' in '{part}'")
        else:
            unknown_xliff.add(name)

    if foreign:
        raise CatDomainError(
            DiagnosticErrorCode.MQXLIFF_UNSUPPORTED_STRUCTURE,
            (
                f"MQXLIFF trans-unit '{unit_id}' in '{part}' contains element(s) from an "
                f"unexpected namespace: {', '.join(sorted(foreign))}. Only OASIS XLIFF 1.2 "
                "structure and memoQ extensions are understood."
            ),
            stage=ProcessingStage.INTERCHANGE_PARSE,
            http_status=400,
            recovery_hint=(
                "Re-export the bilingual document from memoQ without third-party extensions."
            ),
            diagnostics={
                "part_name": part,
                "unit_id": unit_id,
                "unexpected_elements": sorted(foreign),
            },
        )
    if len(sources) > 1:
        raise CatDomainError(
            DiagnosticErrorCode.MQXLIFF_MALFORMED,
            (
                f"MQXLIFF trans-unit '{unit_id}' in '{part}' declares "
                f"{len(sources)} <source> children; one unit holds exactly one segment, so "
                "the segment text would be ambiguous."
            ),
            stage=ProcessingStage.INTERCHANGE_PARSE,
            http_status=400,
            diagnostics={
                "part_name": part,
                "unit_id": unit_id,
                "reason": "multiple_source_elements",
            },
        )
    if len(targets) > 1:
        raise CatDomainError(
            DiagnosticErrorCode.MQXLIFF_MALFORMED,
            (
                f"MQXLIFF trans-unit '{unit_id}' in '{part}' declares "
                f"{len(targets)} <target> children; the translation to import would be "
                "ambiguous."
            ),
            stage=ProcessingStage.INTERCHANGE_PARSE,
            http_status=400,
            diagnostics={
                "part_name": part,
                "unit_id": unit_id,
                "reason": "multiple_target_elements",
            },
        )
    metadata = {
        "mq_children": mq_children,
        "unknown_xliff_children": sorted(unknown_xliff),
    }
    return (sources[0] if sources else None), (targets[0] if targets else None), metadata


def parse_mqxliff_document(
    file_path: Path,
    filename: str,
    *,
    source_locale: str,
    target_locale: str | None = None,
    segmentation_profile_version: str = PROFILE_VERSION_DEFAULT,
    extraction_options: dict[str, Any] | None = None,
    settings: Settings,
) -> ParsedDocxResult:
    """Parse a memoQ MQXLIFF document into canonical CAT nodes/segments."""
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
        # memoQ writes its version/history payload as CDATA-embedded XML and expects it back
        # as CDATA; stripping it would re-escape that payload on a rewritten export.
        strip_cdata=False,
    )
    validate_dialect_root(root, filename)

    warnings: list[dict[str, Any]] = []
    nodes: list[ExtractedNodeData] = []
    node_order = 0
    global_seg_ordinal = 0
    stats_extra: dict[str, Any] = {
        "profile": "mqxliff",
        "files": 0,
        "files_with_mq_id": 0,
        "trans_units": 0,
        "translatable_units": 0,
        "protected_units": 0,
        "empty_units": 0,
        "segments": 0,
        "targets_imported": 0,
        "targets_rejected": 0,
        "targets_language_skipped": 0,
        "targets_status_skipped": 0,
        "unknown_status_units": 0,
        "locked_units": 0,
        "translate_no_units": 0,
        "proofread_units": 0,
        "notes": 0,
        "context_values": 0,
        "mq_child_elements": 0,
        "history_containers": 0,
        "inline_codes": 0,
        "ph_with_payload": 0,
        "status_histogram": {},
        "files_with_docinfo": 0,
        "files_with_tagdefinition": 0,
        "files_with_versioninfo": 0,
        "tool_names": [],
        "tool_versions": [],
        "filter_id": detected.filter_id,
        "dialect": "mqxliff-1.x",
        "xliff_version": str(root.get("version") or ""),
        "detection_evidence": list((detected.package_warnings or [{}])[0].get("evidence") or []),
    }

    project_src = canonicalize_bcp47(source_locale)
    project_tgt = canonicalize_bcp47(target_locale) if target_locale else None

    file_elements = iter_files(root)
    if not file_elements:
        raise CatDomainError(
            DiagnosticErrorCode.MQXLIFF_MALFORMED,
            f"MQXLIFF document '{filename}' contains no <file> elements.",
            stage=ProcessingStage.INTERCHANGE_PARSE,
            http_status=400,
            diagnostics={"filename": filename},
        )

    seen_file_keys: set[str] = set()
    for f_index, file_el in enumerate(file_elements):
        stats_extra["files"] += 1
        part = file_key(file_el, f_index, seen_file_keys)
        if file_el.get(mq_attr("id")):
            stats_extra["files_with_mq_id"] += 1

        file_src_lang = file_el.get("source-language")
        if file_src_lang and canonicalize_bcp47(str(file_src_lang)) != project_src:
            warnings.append(
                {
                    "code": "mqxliff.source_language_mismatch",
                    "part_name": part,
                    "message": (
                        f"memoQ file declares source-language '{file_src_lang}' but the "
                        f"project source locale is '{source_locale}'; the project locale is "
                        "authoritative for QA and segmentation."
                    ),
                }
            )
        file_tgt_lang = file_el.get("target-language")
        file_tgt_canonical = (
            canonicalize_bcp47(str(file_tgt_lang)) if file_tgt_lang else None
        )
        if not file_tgt_lang:
            warnings.append(
                {
                    "code": "mqxliff.target_language_missing",
                    "part_name": part,
                    "message": (
                        "memoQ file declares no target-language; shipped targets are never "
                        "imported without a declared language pair."
                    ),
                }
            )
        elif project_tgt and file_tgt_canonical != project_tgt:
            warnings.append(
                {
                    "code": "mqxliff.target_language_mismatch_ignored",
                    "part_name": part,
                    "message": (
                        f"memoQ file declares target-language '{file_tgt_lang}' but the project "
                        f"targets '{target_locale}'; existing <target> segments were NOT "
                        "imported and remain untouched in the source file."
                    ),
                }
            )

        header = find_child(file_el, "header")
        if header is not None:
            for child in header:
                if not isinstance(child.tag, str):
                    continue
                name = localname(child.tag)
                if name == "tool":
                    tool_name = str(child.get("tool-name") or "").strip()
                    tool_version = str(child.get("tool-version") or "").strip()
                    if tool_name and tool_name not in stats_extra["tool_names"]:
                        stats_extra["tool_names"].append(tool_name)
                    if tool_version and tool_version not in stats_extra["tool_versions"]:
                        stats_extra["tool_versions"].append(tool_version)
            # memoQ nests ``mq:versioninfos``/``mq:tagdefinition`` *inside*
            # ``mq:docinformation`` (verified against real exports), so the header payload is
            # inspected as a subtree, not only at its top level.
            header_mq = {
                localname(el.tag)
                for el in header.iter()
                if isinstance(el.tag, str) and namespace_of(el.tag) == MQ_NS
            }
            if "docinformation" in header_mq:
                stats_extra["files_with_docinfo"] += 1
            if "tagdefinition" in header_mq:
                stats_extra["files_with_tagdefinition"] += 1
            if "minorversioninfo" in header_mq:
                stats_extra["files_with_versioninfo"] += 1

        units = iter_trans_units(file_el)
        if len(units) > settings.max_mqxliff_trans_units:
            raise CatDomainError(
                DiagnosticErrorCode.MQXLIFF_LIMIT_EXCEEDED,
                (
                    f"memoQ file '{part}' contains {len(units)} trans-units, exceeding the "
                    f"limit of {settings.max_mqxliff_trans_units}."
                ),
                stage=ProcessingStage.INTERCHANGE_PARSE,
                http_status=400,
                diagnostics={
                    "part_name": part,
                    "trans_units": len(units),
                    "max_mqxliff_trans_units": settings.max_mqxliff_trans_units,
                },
            )

        seen_unit_ids: dict[str, int] = {}
        ignored_unit_children: set[str] = set()
        notes_units = 0

        for t_index, tu in enumerate(units):
            stats_extra["trans_units"] += 1
            if nested_trans_unit_parent(tu) is not None:
                raise CatDomainError(
                    DiagnosticErrorCode.MQXLIFF_UNSUPPORTED_STRUCTURE,
                    (
                        f"memoQ file '{part}' contains a <trans-unit> nested inside another "
                        "<trans-unit>. memoQ writes flat units; a nested unit makes segment "
                        "identity and reconstruction ambiguous."
                    ),
                    stage=ProcessingStage.INTERCHANGE_PARSE,
                    http_status=400,
                    diagnostics={"part_name": part, "unit_index": t_index},
                )
            unit_id = str(tu.get("id") or "").strip()
            if not unit_id:
                raise CatDomainError(
                    DiagnosticErrorCode.MQXLIFF_MISSING_UNIT_ID,
                    (
                        f"MQXLIFF trans-unit #{t_index + 1} in '{part}' has no id attribute; "
                        "memoQ unit ids are required for stable segment identity and "
                        "reconstruction."
                    ),
                    stage=ProcessingStage.INTERCHANGE_PARSE,
                    http_status=400,
                    diagnostics={"part_name": part, "unit_index": t_index},
                )
            if unit_id in seen_unit_ids:
                raise CatDomainError(
                    DiagnosticErrorCode.MQXLIFF_DUPLICATE_UNIT_ID,
                    (
                        f"memoQ file '{part}' declares trans-unit id '{unit_id}' more than "
                        "once; duplicate ids make memoQ reconstruction ambiguous."
                    ),
                    stage=ProcessingStage.INTERCHANGE_PARSE,
                    http_status=400,
                    diagnostics={
                        "part_name": part,
                        "unit_id": unit_id,
                        "first_index": seen_unit_ids[unit_id],
                        "duplicate_index": t_index,
                    },
                )
            seen_unit_ids[unit_id] = t_index
            tu_key = unit_key(part, tu, t_index)

            translated = effective_translate(tu)
            state = read_unit_state(tu, translate_enabled=translated)
            status_histogram = stats_extra["status_histogram"]
            histogram_key = state.status_raw or "(absent)"
            status_histogram[histogram_key] = int(status_histogram.get(histogram_key, 0)) + 1
            if not state.status_known:
                stats_extra["unknown_status_units"] += 1
            if state.locked:
                stats_extra["locked_units"] += 1
            if state.locked_by_translate:
                stats_extra["translate_no_units"] += 1
            if state.proofread:
                stats_extra["proofread_units"] += 1

            source_el, target_el, child_meta = _validate_unit_children(
                tu, unit_id=unit_id, part=part
            )
            ignored_unit_children.update(child_meta["unknown_xliff_children"])
            meta = unit_metadata(tu)
            stats_extra["mq_child_elements"] += len(child_meta["mq_children"])
            stats_extra["history_containers"] += history_container_count(tu)
            stats_extra["notes"] += int(meta["notes"])
            stats_extra["context_values"] += len(meta["context_values"])
            if meta["notes"]:
                notes_units += 1

            # ── protected (locked / translate="no") units ───────────────────
            if not translated or state.locked:
                stats_extra["protected_units"] += 1
                node_order += 1
                nodes.append(
                    ExtractedNodeData(
                        order_index=node_order,
                        node_type="mqxliff_unit",
                        story_kind="mqxliff_protected",
                        part_name=part,
                        structural_path=tu_key,
                        breadcrumb=f"{part} / trans-unit {unit_id} (protected)",
                        locator_json={
                            "kind": "mqxliff_unit",
                            "tu_key": tu_key,
                            "unit_id": unit_id,
                            "translate": translated,
                            "locked": state.locked,
                            "reason": unit_lock_reason(state),
                            "state": state.inventory(),
                        },
                        translatable=False,
                        segments=[],
                    )
                )
                continue

            if source_el is None:
                raise CatDomainError(
                    DiagnosticErrorCode.MQXLIFF_MALFORMED,
                    (
                        f"MQXLIFF trans-unit '{unit_id}' in '{part}' has no <source> element; "
                        "there is no segment text to import."
                    ),
                    stage=ProcessingStage.INTERCHANGE_PARSE,
                    http_status=400,
                    diagnostics={"part_name": part, "unit_id": unit_id},
                )

            src_tagged, src_extract = extract_inline(source_el, unit_id)
            stats_extra["inline_codes"] += len(src_extract.inline_code_ids)
            stats_extra["ph_with_payload"] += src_extract.ph_with_payload

            # ── target carry-over (strict) ──────────────────────────────────
            initial_target = ""
            initial_status = ""
            target_status_note = ""
            has_target_text = (
                target_el is not None
                and "".join(target_el.itertext()).strip() != ""
            ) or (target_el is not None and len(target_el) > 0)
            if has_target_text:
                assert target_el is not None
                if not project_tgt or file_tgt_canonical != project_tgt:
                    stats_extra["targets_language_skipped"] += 1
                elif not state.importable:
                    stats_extra["targets_status_skipped"] += 1
                    if state.status_raw is None or state.status_raw == "NotStarted":
                        target_status_note = (
                            f"memoQ status is '{state.status_raw or '(absent)'}', which means "
                            "the segment is not translated in memoQ"
                        )
                    elif not state.status_known:
                        target_status_note = (
                            f"memoQ status '{state.status_raw}' is outside the verified status "
                            "domain"
                        )
                    else:
                        target_status_note = (
                            f"memoQ status '{state.status_raw}' is not an importable "
                            "translation state"
                        )
                    warnings.append(
                        {
                            "code": "mqxliff.target_state_not_imported",
                            "part_name": part,
                            "message": (
                                f"Trans-unit '{unit_id}' carries target text but "
                                f"{target_status_note}; the text was NOT imported and stays "
                                "untouched in the source file."
                            ),
                        }
                    )
                else:
                    # The shipped target is validated *after* it is re-expressed on the
                    # source's tag codes: memoQ may renumber ids per container, so comparing
                    # raw ids would reject legitimate translations, while comparing shapes
                    # after remapping still refuses a genuinely different structure.
                    tgt_tagged = ""
                    try:
                        raw_target_tagged, target_extract = extract_inline(target_el, unit_id)
                    except CatDomainError:
                        ok, reason = False, "target_inline_syntax_invalid"
                    else:
                        mapped = remap_target_codes(
                            raw_target_tagged,
                            source_registry=src_extract.registry,
                            target_registry=target_extract.registry,
                        )
                        if mapped is None:
                            ok, reason = False, "target_inline_code_unpairable"
                        else:
                            tgt_tagged = mapped
                            ok = profiles_match(
                                container_signature(source_el),
                                tagged_signature(mapped, src_extract.registry),
                            )
                            if not ok:
                                reason = "target_inline_structure_mismatch"
                    if ok:
                        initial_target = tgt_tagged
                        initial_status = state.status
                        stats_extra["targets_imported"] += 1
                    else:
                        stats_extra["targets_rejected"] += 1
                        warnings.append(
                            {
                                "code": "mqxliff.target_rejected_structural",
                                "part_name": part,
                                "message": (
                                    f"Trans-unit '{unit_id}' target fails structural/"
                                    f"placeholder validation against its source ({reason}); "
                                    "target not imported (kept untouched in the source file)."
                                ),
                            }
                        )

            if not src_tagged.strip():
                stats_extra["empty_units"] += 1
                warnings.append(
                    {
                        "code": "mqxliff.empty_unit_preserved",
                        "part_name": part,
                        "message": (
                            f"Trans-unit '{unit_id}' has no translatable text; it is preserved "
                            "untouched and not offered for translation."
                        ),
                    }
                )
                continue

            segments, glue_plan, global_seg_ordinal = build_segments_for_tagged_block(
                tagged_block_text=src_tagged,
                tag_registry=src_extract.registry,
                part_name=part,
                structural_path=segment_key(tu_key, 0),
                source_locale=source_locale,
                segmentation_profile_version=segmentation_profile_version,
                starting_global_ordinal=global_seg_ordinal,
                segment_sentences=False,  # memoQ has already segmented the document
            )
            if not segments:
                stats_extra["empty_units"] += 1
                continue

            segment = replace(segments[0], ordinal_in_node=0)
            if initial_target:
                segment = replace(
                    segment,
                    initial_target=initial_target,
                    initial_origin="import",
                    initial_status=initial_status or "translated",
                )
            stats_extra["segments"] += 1
            stats_extra["translatable_units"] += 1

            node_order += 1
            nodes.append(
                ExtractedNodeData(
                    order_index=node_order,
                    node_type="mqxliff_segment",
                    story_kind="mqxliff_unit",
                    part_name=part,
                    structural_path=tu_key,
                    breadcrumb=f"{part} / trans-unit {unit_id}",
                    locator_json={
                        "kind": "mqxliff_unit",
                        "tu_key": tu_key,
                        "unit_id": unit_id,
                        "translate": True,
                        "locked": False,
                        "unit_index": t_index,
                        "glue_plan": glue_plan,
                        "tag_registry": serialize_tag_registry(src_extract.registry),
                        "source_language": file_src_lang,
                        "target_language": file_tgt_lang,
                        "state": state.inventory(),
                        "unit_attributes": attribute_snapshot(tu),
                        "mq_children": child_meta["mq_children"],
                        "xliff_children": meta["xliff_children"],
                        "notes": segment_notes(tu),
                        "context_values": structural_context(tu),
                    },
                    translatable=True,
                    segments=[segment],
                )
            )

        if ignored_unit_children:
            warnings.append(
                {
                    "code": "mqxliff.ignored_unit_metadata",
                    "part_name": part,
                    "message": (
                        "Unsupported trans-unit metadata element(s) preserved but not "
                        f"modelled: {', '.join(sorted(ignored_unit_children))}."
                    ),
                }
            )
        if notes_units:
            warnings.append(
                {
                    "code": "mqxliff.unit_notes_preserved",
                    "part_name": part,
                    "message": (
                        f"{notes_units} trans-unit(s) carry standard XLIFF <note> elements; "
                        "they are exposed as context and preserved verbatim (never "
                        "translated)."
                    ),
                }
            )

    if int(stats_extra["trans_units"]) == 0:
        # A memoQ bilingual export always contains at least one trans-unit. A document with
        # none is not an empty document — it is a memoQ file whose body structure this filter
        # did not understand, and importing it as "nothing to translate" would silently
        # deliver an empty project.
        raise CatDomainError(
            DiagnosticErrorCode.MQXLIFF_MALFORMED,
            (
                f"memoQ document '{filename}' contains no <trans-unit> elements. A memoQ "
                "bilingual export always carries at least one; the body structure was not "
                "understood, so it was not imported as an empty document."
            ),
            stage=ProcessingStage.INTERCHANGE_PARSE,
            http_status=400,
            recovery_hint=(
                "Re-export the bilingual document from memoQ and check that the body still "
                "contains the <trans-unit> elements."
            ),
            diagnostics={"filename": filename, "files": stats_extra["files"]},
        )

    total_segments = int(stats_extra["segments"])
    if total_segments > settings.max_mqxliff_segments:
        raise CatDomainError(
            DiagnosticErrorCode.MQXLIFF_LIMIT_EXCEEDED,
            (
                f"memoQ document '{filename}' declares {total_segments} segments, exceeding "
                f"the limit of {settings.max_mqxliff_segments}."
            ),
            stage=ProcessingStage.INTERCHANGE_PARSE,
            http_status=400,
            diagnostics={
                "filename": filename,
                "segments": total_segments,
                "max_mqxliff_segments": settings.max_mqxliff_segments,
            },
        )

    if stats_extra["protected_units"]:
        warnings.append(
            {
                "code": "mqxliff.protected_units_preserved",
                "part_name": filename,
                "message": (
                    f"{stats_extra['protected_units']} trans-unit(s) are locked "
                    '(`mq:locked="locked"`) or protected (`translate="no"`); they are '
                    "preserved untouched and are not offered for translation."
                ),
            }
        )
    if stats_extra["unknown_status_units"]:
        warnings.append(
            {
                "code": "mqxliff.unknown_status_preserved",
                "part_name": filename,
                "message": (
                    f"{stats_extra['unknown_status_units']} trans-unit(s) declare an "
                    "`mq:status` value outside the verified memoQ status domain; they were "
                    "imported as untranslated, their shipped content was not imported, and "
                    "the value is preserved untouched. They are refused at export if they "
                    "would have to be rewritten."
                ),
            }
        )
    if stats_extra["targets_language_skipped"]:
        warnings.append(
            {
                "code": "mqxliff.targets_language_skipped",
                "part_name": filename,
                "message": (
                    f"{stats_extra['targets_language_skipped']} shipped target(s) were not "
                    "imported because the file's declared target language does not match the "
                    "project target. They remain untouched in the source file."
                ),
            }
        )
    if stats_extra["files"] and stats_extra["files_with_mq_id"] < stats_extra["files"]:
        warnings.append(
            {
                "code": "mqxliff.file_without_mq_id",
                "part_name": filename,
                "message": (
                    f"{stats_extra['files'] - stats_extra['files_with_mq_id']} memoQ "
                    "`<file>` element(s) declare no `mq:id`. The document is still dialected "
                    "as MQXLIFF from other memoQ usage; the missing ids are preserved as-is."
                ),
            }
        )

    result = finalize_parsed_document(detected=detected, nodes=nodes, warnings=warnings)
    result.stats["mqxliff"] = stats_extra
    return result


__all__ = ["parse_mqxliff_document"]
