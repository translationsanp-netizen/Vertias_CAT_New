"""MXLIFF import — Phrase/Memsource bilingual documents to canonical CAT nodes/segments.

Scope (verified against public Phrase documentation and genuine public MXLIFF exports; see
``docs/mxliff-phrase-workflow.md`` for the evidence record and the compatibility matrix):

**Modelled (editable).** One CAT node per ``<trans-unit>`` and **one CAT segment per
``<trans-unit>``** — Phrase already segmented the document and writes no ``<seg-source>`` and no
``<mrk mtype="seg">``. Segment identity is the file key plus document order: the public
``trans-unit/@id`` prefix is the per-download task uid, verified to change between two exports of
the same document, so it is never part of the identity (duplicate ids are still rejected).

**Preserved, not modelled.** The whole ``<header>`` (``<note>``, ``<m:metadata-schema>``, the
``<in-ctx-preview-skel>`` XHTML skeleton — written both prefixed and unprefixed — and any unknown
content), ``<m:extra><m:users>``, group/unit ``<context-group>``, ``<m:in-ctx-preview-metadata>``,
``<m:prop>``, ``<m:latest-trans-props>``, ``<m:tunit-metadata>`` /
``<m:tunit-target-metadata>``, ``<m:editing-stats>``, ``<m:annotations>``, ``<m:metadata>``, the
deprecated ``<m:comment>``, ``<alt-trans>`` and every unknown ``m:*`` element or attribute. They are
read for reporting and never rewritten, so they round-trip untouched.

**Rejected (fail closed).** Non-Phrase dialect (``.mxliff`` without Phrase namespace usage, a
memoQ file renamed to ``.mxliff``, a zipped/binary payload), XLIFF versions other than 1.2, units
without an id, duplicate unit ids, nested trans-units, missing/duplicated ``<source>``/``<target>``,
XLIFF inline elements inside a segment (Phrase encodes marks as text tokens instead),
``<seg-source>``/``<mrk mtype="seg">`` structures, malformed/crossed/unpaired mark tokens and
foreign-namespace elements inside a unit.

Target carry-over follows the platform's strict interchange policy: a shipped translation is
imported as revision 1 (``origin='import'``) only when the unit is not locked, the file's target
language matches the project target, ``m:confirmed``/``m:level`` describe a real translation (never
an unknown state), and the target's mark ids and placeholders match its own source segment.
``<alt-trans>`` suggestions are never imported as committed text.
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
from app.filters.mxliff.dialect import (
    MX_NS,
    XLIFF_STRUCTURAL_CHILDREN,
    attribute_snapshot,
    container_text,
    effective_translate,
    file_key,
    file_workflow_level,
    find_child,
    iter_files,
    iter_trans_units,
    local_children,
    localname,
    mx_attr,
    namespace_of,
    nested_trans_unit_parent,
    segment_key,
    unit_key,
    validate_dialect_root,
)
from app.filters.mxliff.inline import (
    MxInlineError,
    MxInlineExtraction,
    tokenize_segment_text,
)
from app.filters.mxliff.segments import (
    count_vendor_users,
    read_unit_state,
    segment_notes,
    structural_context,
    unit_lock_reason,
    unit_metadata,
)
from app.filters.mxliff.signature import (
    profiles_match,
    text_signature,
)
from app.interchange.xliff import XLIFF_NS
from app.security.archive_guard import (
    safe_xml_fromstring,
    validate_utf8_text_document_safety,
)
from app.segmentation.srx_segmenter import PROFILE_VERSION_DEFAULT

# Direct children of a trans-unit this filter understands structurally.
_KNOWN_UNIT_CHILDREN = XLIFF_STRUCTURAL_CHILDREN


def _inline_error(
    exc: MxInlineError, *, unit_id: str, part: str, role: str
) -> CatDomainError:
    """Map an inline failure onto the MXLIFF diagnostics of the import stage."""
    unsupported = exc.kind == "unsupported"
    code = (
        DiagnosticErrorCode.MXLIFF_UNSUPPORTED_INLINE
        if unsupported
        else DiagnosticErrorCode.MXLIFF_MALFORMED
    )
    reason_text = {
        "unknown_mark_id": (
            "references a mark id that its own <source> segment does not declare"
        ),
        "crossed_or_unpaired_close": "contains a crossed or unpaired closing mark",
        "unclosed_pair": "leaves a paired mark unclosed",
        "repeated_open_mark": "opens the same paired mark twice",
        "standalone_use_of_open_mark": "uses an open paired mark as a standalone mark",
        "invalid_tag_syntax": "contains invalid inline tag syntax",
    }.get(exc.reason, "contains inline markup this filter cannot represent faithfully")
    return CatDomainError(
        code,
        (
            f"MXLIFF <{role}> of trans-unit '{unit_id}' in '{part}' {reason_text} "
            f"(reason: {exc.reason}). MXLIFF stores inline marks as text tokens "
            "({n} / {n>…<n}); unsupported or ambiguous token sequences are refused rather "
            "than flattened."
        ),
        stage=ProcessingStage.INTERCHANGE_PARSE,
        http_status=400,
        recovery_hint=(
            "Open the job in Phrase, run tag QA on the affected segment, re-download the "
            "bilingual MXLIFF and upload it again."
        ),
        diagnostics={
            "part_name": part,
            "unit_id": unit_id,
            "role": role,
            "reason": exc.reason,
            **(exc.detail or {}),
        },
    )


def _validate_unit_children(
    tu: etree._Element, *, unit_id: str, part: str
) -> tuple[etree._Element | None, etree._Element | None, dict[str, Any]]:
    """Validate a unit's direct children; return (source, target, metadata)."""
    sources: list[etree._Element] = []
    targets: list[etree._Element] = []
    unknown_xliff: set[str] = set()
    mx_children: list[str] = []
    foreign: set[str] = set()

    for child in tu:
        if not isinstance(child.tag, str):
            continue
        ns = namespace_of(child.tag)
        name = localname(child.tag)
        if ns == MX_NS:
            mx_children.append(name)
            continue
        if ns != XLIFF_NS:
            foreign.add(f"{{{ns or '(none)'}}}{name}")
            continue
        if name == "seg-source":
            raise CatDomainError(
                DiagnosticErrorCode.MXLIFF_UNSUPPORTED_STRUCTURE,
                (
                    f"MXLIFF trans-unit '{unit_id}' in '{part}' contains <seg-source>. Phrase "
                    "MXLIFF is already segmented (one trans-unit per segment) and does not "
                    "write a segmented-source mirror."
                ),
                stage=ProcessingStage.INTERCHANGE_PARSE,
                http_status=400,
                diagnostics={"part_name": part, "unit_id": unit_id},
            )
        if name == "mrk":
            raise CatDomainError(
                DiagnosticErrorCode.MXLIFF_UNSUPPORTED_STRUCTURE,
                (
                    f"MXLIFF trans-unit '{unit_id}' in '{part}' contains <mrk>. Phrase MXLIFF "
                    "carries no segment marks; this looks like an SDL Trados or generic XLIFF "
                    "document."
                ),
                stage=ProcessingStage.INTERCHANGE_PARSE,
                http_status=400,
                diagnostics={"part_name": part, "unit_id": unit_id},
            )
        if name == "source":
            sources.append(child)
            continue
        if name == "target":
            targets.append(child)
            continue
        if name in _KNOWN_UNIT_CHILDREN:
            continue
        unknown_xliff.add(name)

    if foreign:
        raise CatDomainError(
            DiagnosticErrorCode.MXLIFF_UNSUPPORTED_STRUCTURE,
            (
                f"MXLIFF trans-unit '{unit_id}' in '{part}' contains element(s) from a "
                f"foreign namespace ({', '.join(sorted(foreign)[:5])}); Phrase MXLIFF uses "
                f"only the OASIS XLIFF 1.2 namespace and '{MX_NS}'."
            ),
            stage=ProcessingStage.INTERCHANGE_PARSE,
            http_status=400,
            diagnostics={
                "part_name": part,
                "unit_id": unit_id,
                "foreign_elements": sorted(foreign)[:10],
            },
        )
    if len(sources) > 1 or len(targets) > 1:
        raise CatDomainError(
            DiagnosticErrorCode.MXLIFF_MALFORMED,
            (
                f"MXLIFF trans-unit '{unit_id}' in '{part}' declares more than one "
                f"<{'source' if len(sources) > 1 else 'target'}> element."
            ),
            stage=ProcessingStage.INTERCHANGE_PARSE,
            http_status=400,
            diagnostics={
                "part_name": part,
                "unit_id": unit_id,
                "source_count": len(sources),
                "target_count": len(targets),
            },
        )
    return (
        sources[0] if sources else None,
        targets[0] if targets else None,
        {
            "mx_children": mx_children,
            "unknown_xliff_children": sorted(unknown_xliff),
        },
    )


def parse_mxliff_document(
    file_path: Path,
    filename: str,
    *,
    source_locale: str,
    target_locale: str | None = None,
    segmentation_profile_version: str = PROFILE_VERSION_DEFAULT,
    extraction_options: dict[str, Any] | None = None,
    settings: Settings,
) -> ParsedDocxResult:
    """Parse a Phrase/Memsource MXLIFF document into canonical CAT nodes/segments."""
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
        # Phrase writes the in-context preview skeleton and several m:mark payloads as
        # CDATA-defined XHTML/XML; stripping CDATA would re-escape that payload on export.
        strip_cdata=False,
    )
    validate_dialect_root(root, filename)

    warnings: list[dict[str, Any]] = []
    nodes: list[ExtractedNodeData] = []
    node_order = 0
    global_seg_ordinal = 0
    stats_extra: dict[str, Any] = {
        "profile": "mxliff",
        "files": 0,
        "trans_units": 0,
        "translatable_units": 0,
        "protected_units": 0,
        "empty_units": 0,
        "segments": 0,
        "targets_imported": 0,
        "targets_rejected": 0,
        "targets_language_skipped": 0,
        "targets_state_skipped": 0,
        "unknown_state_units": 0,
        "locked_units": 0,
        "translate_no_units": 0,
        "unknown_lock_units": 0,
        "notes": 0,
        "annotations": 0,
        "comments": 0,
        "context_values": 0,
        "mx_child_elements": 0,
        "inline_marks": 0,
        "paired_marks": 0,
        "standalone_marks": 0,
        "placeholders": 0,
        "vendor_users": count_vendor_users(root),
        "files_with_preview_skeleton": 0,
        "files_with_metadata_schema": 0,
        "workflow_levels": [],
        "confirmed_histogram": {},
        "filter_id": detected.filter_id,
        "dialect": "phrase-mxliff-1.2",
        "xliff_version": str(root.get("version") or ""),
        "mx_version": str(root.get(mx_attr("version")) or ""),
        "detection_evidence": list(
            (detected.package_warnings or [{}])[0].get("evidence") or []
        ),
    }

    project_src = canonicalize_bcp47(source_locale)
    project_tgt = canonicalize_bcp47(target_locale) if target_locale else None

    file_elements = iter_files(root)
    if not file_elements:
        raise CatDomainError(
            DiagnosticErrorCode.MXLIFF_MALFORMED,
            f"MXLIFF document '{filename}' contains no <file> elements.",
            stage=ProcessingStage.INTERCHANGE_PARSE,
            http_status=400,
            diagnostics={"filename": filename},
        )

    seen_file_keys: set[str] = set()
    for f_index, file_el in enumerate(file_elements):
        stats_extra["files"] += 1
        part = file_key(file_el, f_index, seen_file_keys)

        file_src_lang = file_el.get("source-language")
        if file_src_lang and canonicalize_bcp47(str(file_src_lang)) != project_src:
            warnings.append(
                {
                    "code": "mxliff.source_language_mismatch",
                    "part_name": part,
                    "message": (
                        f"Phrase file declares source-language '{file_src_lang}' but the "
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
                    "code": "mxliff.target_language_missing",
                    "part_name": part,
                    "message": (
                        "Phrase file declares no target-language; shipped targets are never "
                        "imported without a declared language pair."
                    ),
                }
            )
        elif project_tgt and file_tgt_canonical != project_tgt:
            warnings.append(
                {
                    "code": "mxliff.target_language_mismatch_ignored",
                    "part_name": part,
                    "message": (
                        f"Phrase file declares target-language '{file_tgt_lang}' but the "
                        f"project targets '{target_locale}'; existing <target> segments were "
                        "NOT imported and remain untouched in the source file."
                    ),
                }
            )

        level = file_workflow_level(file_el, root)
        if level is not None and level not in stats_extra["workflow_levels"]:
            stats_extra["workflow_levels"].append(level)

        header = find_child(file_el, "header")
        if header is not None:
            if local_children(header, "in-ctx-preview-skel"):
                stats_extra["files_with_preview_skeleton"] += 1
            if local_children(header, "metadata-schema"):
                stats_extra["files_with_metadata_schema"] += 1

        units = iter_trans_units(
            file_el, max_group_depth=settings.max_mxliff_group_depth
        )
        if len(units) > settings.max_mxliff_trans_units:
            raise CatDomainError(
                DiagnosticErrorCode.MXLIFF_LIMIT_EXCEEDED,
                (
                    f"Phrase file '{part}' contains {len(units)} trans-units, exceeding the "
                    f"limit of {settings.max_mxliff_trans_units}."
                ),
                stage=ProcessingStage.INTERCHANGE_PARSE,
                http_status=400,
                diagnostics={
                    "part_name": part,
                    "trans_units": len(units),
                    "max_mxliff_trans_units": settings.max_mxliff_trans_units,
                },
            )

        seen_unit_ids: dict[str, int] = {}
        ignored_unit_children: set[str] = set()
        notes_units = 0

        for t_index, tu in enumerate(units):
            stats_extra["trans_units"] += 1
            if nested_trans_unit_parent(tu) is not None:
                raise CatDomainError(
                    DiagnosticErrorCode.MXLIFF_UNSUPPORTED_STRUCTURE,
                    (
                        f"Phrase file '{part}' contains a <trans-unit> nested inside another "
                        "<trans-unit>. Phrase writes flat units; a nested unit makes segment "
                        "identity and reconstruction ambiguous."
                    ),
                    stage=ProcessingStage.INTERCHANGE_PARSE,
                    http_status=400,
                    diagnostics={"part_name": part, "unit_index": t_index},
                )
            unit_id = str(tu.get("id") or "").strip()
            if not unit_id:
                raise CatDomainError(
                    DiagnosticErrorCode.MXLIFF_MISSING_UNIT_ID,
                    (
                        f"MXLIFF trans-unit #{t_index + 1} in '{part}' has no id attribute; "
                        "Phrase always writes one, and a missing id means the body structure "
                        "was not produced by Phrase."
                    ),
                    stage=ProcessingStage.INTERCHANGE_PARSE,
                    http_status=400,
                    diagnostics={"part_name": part, "unit_index": t_index},
                )
            if unit_id in seen_unit_ids:
                raise CatDomainError(
                    DiagnosticErrorCode.MXLIFF_DUPLICATE_UNIT_ID,
                    (
                        f"Phrase file '{part}' declares trans-unit id '{unit_id}' more than "
                        "once; duplicate ids make Phrase reconstruction ambiguous."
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
            tu_key = unit_key(part, t_index)

            source_el, target_el, child_meta = _validate_unit_children(
                tu, unit_id=unit_id, part=part
            )
            ignored_unit_children.update(child_meta["unknown_xliff_children"])
            meta = unit_metadata(tu)
            stats_extra["mx_child_elements"] += len(child_meta["mx_children"])
            stats_extra["notes"] += int(meta["notes"])
            stats_extra["annotations"] += int(meta["annotations"])
            stats_extra["comments"] += int(meta["comments"])
            stats_extra["context_values"] += len(meta["context_types"])
            if meta["notes"]:
                notes_units += 1

            target_text = (
                container_text(target_el, unit_id=unit_id, part=part, role="target")
                if target_el is not None
                else ""
            )
            has_target_text = bool(target_text.strip())

            translate_enabled = effective_translate(tu)
            state = read_unit_state(
                tu,
                level=level,
                translate_enabled=translate_enabled,
                has_target_text=has_target_text,
            )
            confirmed_histogram = stats_extra["confirmed_histogram"]
            confirmed_key = state.confirmed_raw
            if confirmed_key is not None:
                confirmed_histogram[confirmed_key] = int(
                    confirmed_histogram.get(confirmed_key, 0)
                ) + 1
            if not state.confirmed_known:
                stats_extra["unknown_state_units"] += 1
            if state.locked:
                stats_extra["locked_units"] += 1
            if not translate_enabled:
                stats_extra["translate_no_units"] += 1
            if not state.locked_value_known:
                stats_extra["unknown_lock_units"] += 1

            # ── protected (locked / translate="no") units ───────────────────
            if not translate_enabled or state.locked:
                stats_extra["protected_units"] += 1
                node_order += 1
                nodes.append(
                    ExtractedNodeData(
                        order_index=node_order,
                        node_type="mxliff_unit",
                        story_kind="mxliff_protected",
                        part_name=part,
                        structural_path=tu_key,
                        breadcrumb=f"{part} / trans-unit {unit_id} (protected)",
                        locator_json={
                            "kind": "mxliff_unit",
                            "tu_key": tu_key,
                            "unit_id": unit_id,
                            "unit_index": t_index,
                            "translate": translate_enabled,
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
                    DiagnosticErrorCode.MXLIFF_MALFORMED,
                    (
                        f"MXLIFF trans-unit '{unit_id}' in '{part}' has no <source> element; "
                        "there is no segment text to import."
                    ),
                    stage=ProcessingStage.INTERCHANGE_PARSE,
                    http_status=400,
                    diagnostics={"part_name": part, "unit_id": unit_id},
                )

            source_text = container_text(
                source_el, unit_id=unit_id, part=part, role="source"
            )
            try:
                src_extract: MxInlineExtraction = tokenize_segment_text(
                    source_text, unit_id=unit_id
                )
            except MxInlineError as exc:
                raise _inline_error(
                    exc, unit_id=unit_id, part=part, role="source"
                ) from exc
            stats_extra["inline_marks"] += (
                src_extract.pair_count + src_extract.standalone_count
            )
            stats_extra["paired_marks"] += src_extract.pair_count
            stats_extra["standalone_marks"] += src_extract.standalone_count
            stats_extra["placeholders"] += len(src_extract.placeholder_raws)

            # ── target carry-over (strict) ──────────────────────────────────
            initial_target = ""
            initial_status = ""
            target_status_note = ""
            if has_target_text:
                skip_reason = ""
                if not project_tgt or file_tgt_canonical != project_tgt:
                    stats_extra["targets_language_skipped"] += 1
                    skip_reason = "language"
                elif not state.confirmed_known:
                    stats_extra["targets_state_skipped"] += 1
                    target_status_note = (
                        f"`m:confirmed=\"{state.confirmed_raw or ''}\"` with "
                        f"`m:level=\"{level if level is not None else ''}\"` is outside the "
                        "verified Phrase confirmation model"
                    )
                elif state.status == "untranslated":
                    stats_extra["targets_state_skipped"] += 1
                    target_status_note = (
                        "the segment is not confirmed in Phrase and carries no committed "
                        "content"
                    )
                if target_status_note:
                    warnings.append(
                        {
                            "code": "mxliff.target_state_not_imported",
                            "part_name": part,
                            "message": (
                                f"Trans-unit '{unit_id}' carries target text but "
                                f"{target_status_note}; the text was NOT imported and stays "
                                "untouched in the source file."
                            ),
                        }
                    )
                elif skip_reason == "language":
                    pass
                else:
                    ok = True
                    reason = ""
                    try:
                        tgt_extract = tokenize_segment_text(
                            target_text,
                            reuse_registry=src_extract.registry,
                            unit_id=unit_id,
                        )
                    except MxInlineError as exc:
                        ok, reason = False, exc.reason
                    else:
                        if (
                            tgt_extract.token_multiset != src_extract.token_multiset
                        ):
                            ok, reason = False, "target_mark_set_mismatch"
                        elif (
                            tgt_extract.placeholder_multiset
                            != src_extract.placeholder_multiset
                        ):
                            ok, reason = False, "target_placeholder_mismatch"
                        elif not profiles_match(
                            text_signature(source_text),
                            text_signature(
                                _render_for_signature(
                                    tgt_extract, unit_id=unit_id
                                )
                            ),
                        ):
                            ok, reason = False, "target_mark_structure_mismatch"
                    if ok:
                        initial_target = tgt_extract.tagged
                        initial_status = state.status
                        stats_extra["targets_imported"] += 1
                    else:
                        stats_extra["targets_rejected"] += 1
                        warnings.append(
                            {
                                "code": "mxliff.target_rejected_structural",
                                "part_name": part,
                                "message": (
                                    f"Trans-unit '{unit_id}' target fails structural/"
                                    f"placeholder validation against its source ({reason}); "
                                    "target not imported (kept untouched in the source file)."
                                ),
                            }
                        )

            if not src_extract.tagged.strip():
                stats_extra["empty_units"] += 1
                warnings.append(
                    {
                        "code": "mxliff.empty_unit_preserved",
                        "part_name": part,
                        "message": (
                            f"Trans-unit '{unit_id}' has no translatable text; it is preserved "
                            "untouched and not offered for translation."
                        ),
                    }
                )
                continue

            segments, glue_plan, global_seg_ordinal = build_segments_for_tagged_block(
                tagged_block_text=src_extract.tagged,
                tag_registry=src_extract.registry,
                part_name=part,
                structural_path=segment_key(tu_key, 0),
                source_locale=source_locale,
                segmentation_profile_version=segmentation_profile_version,
                starting_global_ordinal=global_seg_ordinal,
                segment_sentences=False,  # Phrase has already segmented the document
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
                    node_type="mxliff_segment",
                    story_kind="mxliff_unit",
                    part_name=part,
                    structural_path=tu_key,
                    breadcrumb=f"{part} / trans-unit {unit_id}",
                    locator_json={
                        "kind": "mxliff_unit",
                        "tu_key": tu_key,
                        "unit_id": unit_id,
                        "unit_index": t_index,
                        "translate": True,
                        "locked": False,
                        "glue_plan": glue_plan,
                        "tag_registry": serialize_tag_registry(src_extract.registry),
                        "source_language": file_src_lang,
                        "target_language": file_tgt_lang,
                        "workflow_level": level,
                        "state": state.inventory(),
                        "unit_attributes": attribute_snapshot(tu),
                        "mx_children": child_meta["mx_children"],
                        "xliff_children": meta["xliff_children"],
                        "notes": segment_notes(tu),
                        "context_values": structural_context(tu.getparent() if tu.getparent() is not None else tu),
                    },
                    translatable=True,
                    segments=[segment],
                )
            )

        if ignored_unit_children:
            warnings.append(
                {
                    "code": "mxliff.ignored_unit_metadata",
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
                    "code": "mxliff.unit_notes_preserved",
                    "part_name": part,
                    "message": (
                        f"{notes_units} trans-unit(s) carry standard XLIFF <note> elements; "
                        "they are exposed as context and preserved verbatim (never "
                        "translated)."
                    ),
                }
            )

    if int(stats_extra["trans_units"]) == 0:
        raise CatDomainError(
            DiagnosticErrorCode.MXLIFF_MALFORMED,
            (
                f"Phrase document '{filename}' contains no <trans-unit> elements. A Phrase "
                "bilingual export always carries at least one; the body structure was not "
                "understood, so it was not imported as an empty document."
            ),
            stage=ProcessingStage.INTERCHANGE_PARSE,
            http_status=400,
            recovery_hint=(
                "Re-download the bilingual MXLIFF from the Phrase job and check that the body "
                "still contains the <trans-unit> elements."
            ),
            diagnostics={"filename": filename, "files": stats_extra["files"]},
        )

    total_segments = int(stats_extra["segments"])
    if total_segments > settings.max_mxliff_segments:
        raise CatDomainError(
            DiagnosticErrorCode.MXLIFF_LIMIT_EXCEEDED,
            (
                f"Phrase document '{filename}' declares {total_segments} segments, exceeding "
                f"the limit of {settings.max_mxliff_segments}."
            ),
            stage=ProcessingStage.INTERCHANGE_PARSE,
            http_status=400,
            diagnostics={
                "filename": filename,
                "segments": total_segments,
                "max_mxliff_segments": settings.max_mxliff_segments,
            },
        )

    if stats_extra["protected_units"]:
        warnings.append(
            {
                "code": "mxliff.protected_units_preserved",
                "part_name": filename,
                "message": (
                    f"{stats_extra['protected_units']} trans-unit(s) are locked "
                    '(`m:locked="true"`) or protected (`translate="no"`); they are preserved '
                    "untouched and are not offered for translation."
                ),
            }
        )
    if stats_extra["unknown_state_units"]:
        warnings.append(
            {
                "code": "mxliff.unknown_state_preserved",
                "part_name": filename,
                "message": (
                    f"{stats_extra['unknown_state_units']} trans-unit(s) declare an "
                    "`m:confirmed` value outside the verified Phrase confirmation model "
                    "(relative to the file's `m:level`); they were imported as untranslated, "
                    "their shipped content was not imported, and the value is preserved "
                    "untouched. They are refused at export if they would have to be rewritten."
                ),
            }
        )
    if stats_extra["unknown_lock_units"]:
        warnings.append(
            {
                "code": "mxliff.unknown_lock_value_preserved",
                "part_name": filename,
                "message": (
                    f"{stats_extra['unknown_lock_units']} trans-unit(s) declare an `m:locked` "
                    "value outside the verified `true`/`false` domain; they are treated as "
                    "locked (preserved, never rewritten)."
                ),
            }
        )
    if stats_extra["targets_language_skipped"]:
        warnings.append(
            {
                "code": "mxliff.targets_language_skipped",
                "part_name": filename,
                "message": (
                    f"{stats_extra['targets_language_skipped']} shipped target(s) were not "
                    "imported because the file's declared target language does not match the "
                    "project target. They remain untouched in the source file."
                ),
            }
        )
    if stats_extra["files_with_preview_skeleton"]:
        warnings.append(
            {
                "code": "mxliff.embedded_preview_skeleton_preserved",
                "part_name": filename,
                "message": (
                    f"{stats_extra['files_with_preview_skeleton']} file(s) embed Phrase's "
                    "in-context preview skeleton (`in-ctx-preview-skel`) as CDATA XHTML. It is "
                    "preserved verbatim and is NOT rendered as a page preview (MXLIFF has no "
                    "page geometry)."
                ),
            }
        )

    result = finalize_parsed_document(detected=detected, nodes=nodes, warnings=warnings)
    result.stats["mxliff"] = stats_extra
    return result


def _render_for_signature(extraction: MxInlineExtraction, *, unit_id: str) -> str:
    """Render a target extraction back to text so it shares the source's signature path."""
    from app.filters.mxliff.inline import render_segment_text

    return render_segment_text(extraction.tagged, extraction.registry, unit_id=unit_id)


__all__ = ["parse_mxliff_document"]
