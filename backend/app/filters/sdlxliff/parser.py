"""SDLXLIFF import — SDL Trados Studio bilingual files to canonical CAT nodes/segments.

Scope (verified against publicly documented SDLXLIFF structure and synthetic fixtures; see
``docs/sdlxliff-trados-workflow.md`` for the compatibility matrix):

**Modelled (editable).** One CAT node per ``<trans-unit>``; **one CAT segment per
``<mrk mtype="seg" mid="N">``** inside ``<seg-source>``. Studio's segment identity (``mid``)
is the segment key, so a unit split into several sentences yields several independently
addressable segments that map back to exactly one Studio mark each.

**Preserved, not modelled.** ``<source>`` (the unsegmented original), ``<sdl:seg-defs>``
match provenance, ``<sdl:cmt-defs>`` comments, ``<sdl:cxts>``/``<sdl:cxt>``/``<sdl:node>``
context, ``<doc-info>``, ``<sdl:file-info>``/``<sdl:filetype-info>``, ``<tag-defs>``,
``<note>``, ``<alt-trans>`` and unknown SDL attributes/elements. They are read for metadata
and never rewritten, so they round-trip untouched.

**Rejected (fail closed).** Non-SDL dialect (extension without SDL namespace evidence),
XLIFF versions other than 1.2, translatable units without segmentation marks, nested
``mtype="seg"`` marks, unsupported inline elements, duplicate unit/segment ids, missing
segment ids, and target mark sets that do not mirror the source mark set.

Target carry-over follows the platform's strict interchange policy: a shipped translation is
imported as revision 1 (``origin='import'``) only when it is not locked, Studio's ``conf``
says the translation is real (not ``Draft``/``RejectedTranslation``), the file's
``target-language`` matches the project target, and the content passes structural and
placeholder validation against its own source segment. Everything else is reported and left
untouched in the source file.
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
from app.filters.sdlxliff.dialect import (
    SDL_NS,
    attribute_snapshot,
    effective_translate,
    file_key,
    find_child,
    find_sdl_child,
    iter_files,
    iter_trans_units,
    localname,
    require_xliff_ns,
    seg_marks,
    segment_key,
    unit_key,
    validate_dialect_root,
)
from app.filters.sdlxliff.inline import SdlInlineExtractor, extract_segment_inline
from app.filters.sdlxliff.segments import read_seg_defs, segment_notes, unit_metadata
from app.filters.sdlxliff.signature import (
    container_signature,
    profiles_match,
    remap_tagged_codes,
    tagged_signature,
)
from app.security.archive_guard import (
    safe_xml_fromstring,
    validate_utf8_text_document_safety,
)
from app.segmentation.srx_segmenter import PROFILE_VERSION_DEFAULT

# Children of <trans-unit> that this filter understands structurally.
_KNOWN_UNIT_CHILDREN = {"source", "seg-source", "target", "note", "alt-trans"}


def _validate_target_against_source(
    source_mark: etree._Element, target_mark: etree._Element
) -> tuple[bool, str]:
    """Structural + placeholder equivalence of a shipped target against its source mark.

    Studio pairs inline codes by ``id``; a target is only imported when its code multiset
    (including protected placeholder content) matches the source segment exactly.
    """
    source_text, source_codes = container_signature(source_mark)
    target_text, target_codes = container_signature(target_mark)
    if not profiles_match((source_text, source_codes), (target_text, target_codes)):
        return False, "target_inline_structure_mismatch"
    return True, ""


def parse_sdlxliff_document(
    file_path: Path,
    filename: str,
    *,
    source_locale: str,
    target_locale: str | None = None,
    segmentation_profile_version: str = PROFILE_VERSION_DEFAULT,
    extraction_options: dict[str, Any] | None = None,
    settings: Settings,
) -> ParsedDocxResult:
    """Parse an SDLXLIFF file into canonical CAT nodes/segments."""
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
    )
    validate_dialect_root(root, filename)

    warnings: list[dict[str, Any]] = []
    nodes: list[ExtractedNodeData] = []
    node_order = 0
    global_seg_ordinal = 0
    stats_extra: dict[str, Any] = {
        "profile": "sdlxliff",
        "files": 0,
        "trans_units": 0,
        "translatable_units": 0,
        "protected_units": 0,
        "unsegmented_units": 0,
        "segments": 0,
        "translatable_segments": 0,
        "empty_segments": 0,
        "locked_segments": 0,
        "segments_with_outside_content": 0,
        "targets_imported": 0,
        "targets_rejected": 0,
        "targets_language_skipped": 0,
        "unknown_conf_segments": 0,
        "comment_marks": 0,
        "nested_marks": 0,
        "notes": 0,
        "doc_info_present": False,
        "file_info_present": False,
        "filetype_ids": [],
        "tag_defs": 0,
        "cmt_defs": 0,
        "groups": 0,
        "filter_id": detected.filter_id,
        "dialect": "sdlxliff-1.0",
        "xliff_version": str(root.get("version") or ""),
        "sdl_version": str(root.get(qname_sdl("version")) or "") or None,
    }

    project_src = canonicalize_bcp47(source_locale)
    project_tgt = canonicalize_bcp47(target_locale) if target_locale else None

    # SDL document-level extension point (present in Studio files, preserved verbatim).
    if find_sdl_child(root, "doc-info") is not None:
        stats_extra["doc_info_present"] = True

    file_elements = iter_files(root)
    if not file_elements:
        raise CatDomainError(
            DiagnosticErrorCode.SDLXLIFF_MALFORMED,
            f"SDLXLIFF document '{filename}' contains no <file> elements.",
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
                    "code": "sdlxliff.source_language_mismatch",
                    "part_name": part,
                    "message": (
                        f"SDLXLIFF file declares source-language '{file_src_lang}' but the "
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
                    "code": "sdlxliff.target_language_missing",
                    "part_name": part,
                    "message": (
                        "SDLXLIFF file declares no target-language; existing targets are "
                        "never imported without a declared language pair."
                    ),
                }
            )
        elif project_tgt and file_tgt_canonical != project_tgt:
            warnings.append(
                {
                    "code": "sdlxliff.target_language_mismatch_ignored",
                    "part_name": part,
                    "message": (
                        f"SDLXLIFF file declares target-language '{file_tgt_lang}' but the "
                        f"project targets '{target_locale}'; existing <target> segments were "
                        "NOT imported and remain untouched in the source file."
                    ),
                }
            )

        header = find_child(file_el, "header")
        if header is not None:
            file_info = find_sdl_child(header, "file-info")
            if file_info is not None:
                stats_extra["file_info_present"] = True
            filetype_info = find_sdl_child(header, "filetype-info")
            if filetype_info is not None:
                filetype_id = find_sdl_child(filetype_info, "filetype-id")
                if filetype_id is not None and (filetype_id.text or "").strip():
                    stats_extra["filetype_ids"].append(filetype_id.text.strip())
            tag_defs = find_sdl_child(header, "tag-defs")
            if tag_defs is not None:
                stats_extra["tag_defs"] += len(tag_defs)

        cmt_defs = None
        for candidate in (file_el, find_child(file_el, "body")):
            if candidate is not None:
                found = find_sdl_child(candidate, "cmt-defs")
                if found is not None:
                    cmt_defs = found
                    break
        if cmt_defs is not None:
            stats_extra["cmt_defs"] += len(cmt_defs)

        stats_extra["groups"] += len(
            [
                el
                for el in file_el.iter()
                if isinstance(el.tag, str) and localname(el.tag) == "group"
            ]
        )

        ignored_unit_children: set[str] = set()
        seen_unit_ids: dict[str, int] = {}
        seen_mids: dict[str, str] = {}
        locked_units = 0
        unsegmented_units = 0
        notes_units = 0

        units = iter_trans_units(file_el)
        if len(units) > settings.max_sdlxliff_trans_units:
            raise CatDomainError(
                DiagnosticErrorCode.SDLXLIFF_LIMIT_EXCEEDED,
                (
                    f"SDLXLIFF file '{part}' contains {len(units)} trans-units, exceeding the "
                    f"limit of {settings.max_sdlxliff_trans_units}."
                ),
                stage=ProcessingStage.INTERCHANGE_PARSE,
                http_status=400,
                diagnostics={
                    "part_name": part,
                    "trans_units": len(units),
                    "max_sdlxliff_trans_units": settings.max_sdlxliff_trans_units,
                },
            )

        for t_index, tu in enumerate(units):
            require_xliff_ns(tu, "trans-unit", f"'{part}'")
            stats_extra["trans_units"] += 1
            unit_id = str(tu.get("id") or "").strip()
            if not unit_id:
                raise CatDomainError(
                    DiagnosticErrorCode.SDLXLIFF_MALFORMED,
                    (
                        f"SDLXLIFF trans-unit #{t_index + 1} in '{part}' has no id attribute; "
                        "Studio unit ids are required for stable reconstruction."
                    ),
                    stage=ProcessingStage.INTERCHANGE_PARSE,
                    http_status=400,
                    diagnostics={"part_name": part, "unit_index": t_index},
                )
            if unit_id in seen_unit_ids:
                raise CatDomainError(
                    DiagnosticErrorCode.SDLXLIFF_DUPLICATE_UNIT_ID,
                    (
                        f"SDLXLIFF file '{part}' declares trans-unit id '{unit_id}' more than "
                        "once; duplicate unit ids make Studio reconstruction ambiguous."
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

            # Structural children must be plain XLIFF 1.2; unknown metadata is reported.
            for child in tu:
                if not isinstance(child.tag, str):
                    continue
                child_name = localname(child.tag)
                if child.tag == f"{{{SDL_NS}}}{child_name}":
                    continue  # SDL extension: preserved, reported via stats
                if child_name in _KNOWN_UNIT_CHILDREN:
                    require_xliff_ns(
                        child, child_name, f"trans-unit '{unit_id}' in '{part}'"
                    )
                else:
                    ignored_unit_children.add(child_name)

            meta = unit_metadata(tu)
            stats_extra["notes"] = int(stats_extra["notes"]) + int(meta["notes"])
            if meta["notes"]:
                notes_units += 1

            if not effective_translate(tu):
                locked_units += 1
                stats_extra["protected_units"] += 1
                node_order += 1
                nodes.append(
                    ExtractedNodeData(
                        order_index=node_order,
                        node_type="sdlxliff_unit",
                        story_kind="sdlxliff_protected",
                        part_name=part,
                        structural_path=tu_key,
                        breadcrumb=f"{part} / trans-unit {unit_id} (protected)",
                        locator_json={
                            "kind": "sdlxliff_unit",
                            "tu_key": tu_key,
                            "unit_id": unit_id,
                            "translate": False,
                            "reason": "translate_no",
                        },
                        translatable=False,
                        segments=[],
                    )
                )
                continue

            source_el = find_child(tu, "source")
            if source_el is None:
                raise CatDomainError(
                    DiagnosticErrorCode.SDLXLIFF_MALFORMED,
                    f"SDLXLIFF trans-unit '{unit_id}' in '{part}' has no <source> element.",
                    stage=ProcessingStage.INTERCHANGE_PARSE,
                    http_status=400,
                    diagnostics={"unit": unit_id, "part_name": part},
                )
            seg_source_el = find_child(tu, "seg-source")
            target_el = find_child(tu, "target")

            if seg_source_el is None:
                # Studio always segments translatable units. Guessing a single segment (and
                # writing a target without marks) makes Studio show no segment at all, so
                # this structure is rejected rather than approximated.
                unsegmented_units += 1
                stats_extra["unsegmented_units"] += 1
                raise CatDomainError(
                    DiagnosticErrorCode.SDLXLIFF_UNSUPPORTED_STRUCTURE,
                    (
                        f"SDLXLIFF trans-unit '{unit_id}' in '{part}' is translatable but has "
                        "no <seg-source> segmentation. SDL Trados Studio always segments "
                        "translatable units, so this file cannot be reconstructed safely."
                    ),
                    stage=ProcessingStage.INTERCHANGE_PARSE,
                    http_status=400,
                    recovery_hint=(
                        "Open and re-save the file in SDL Trados Studio (or run 'Apply Perfect "
                        "Match / batch task > Export'), then upload the segmented file."
                    ),
                    diagnostics={
                        "unit_id": unit_id,
                        "part_name": part,
                        "reason": "translatable_unit_without_seg_source",
                    },
                )

            marks = seg_marks(seg_source_el)
            if not marks:
                raise CatDomainError(
                    DiagnosticErrorCode.SDLXLIFF_UNSUPPORTED_STRUCTURE,
                    (
                        f"SDLXLIFF trans-unit '{unit_id}' in '{part}' has a <seg-source> with "
                        'no <mrk mtype="seg"> marks; there is no segment identity to import.'
                    ),
                    stage=ProcessingStage.INTERCHANGE_PARSE,
                    http_status=400,
                    recovery_hint="Re-save the file in SDL Trados Studio so segments are marked.",
                    diagnostics={
                        "unit_id": unit_id,
                        "part_name": part,
                        "reason": "seg_source_without_segment_marks",
                    },
                )

            # Content outside the segment marks belongs to the paragraph, not to a segment.
            # It is preserved untouched in the file and reported (never modelled), so the
            # exporter can leave it byte-for-byte alone.
            outside_parts: list[str] = []
            if (seg_source_el.text or "").strip():
                outside_parts.append("leading")
            for mark in marks:
                if (mark.tail or "").strip():
                    outside_parts.append("between")
            if outside_parts:
                stats_extra["segments_with_outside_content"] += 1

            seg_defs = read_seg_defs(tu)
            source_mids = {str(m.get("mid") or "").strip() for m in marks}
            # A `<target>` with no segment marks at all is a valid supported shape (an
            # untranslated unit): it simply carries no translations.
            target_marks: dict[str, etree._Element] = {}
            if target_el is not None:
                for mark in seg_marks(target_el):
                    mid_value = str(mark.get("mid") or "").strip()
                    if not mid_value:
                        raise CatDomainError(
                            DiagnosticErrorCode.SDLXLIFF_MISSING_SEGMENT_ID,
                            (
                                f"SDLXLIFF trans-unit '{unit_id}' in '{part}' has a <target> "
                                'segment mark without a "mid" attribute; it cannot be paired '
                                "with a source segment."
                            ),
                            stage=ProcessingStage.INTERCHANGE_PARSE,
                            http_status=400,
                            recovery_hint=(
                                "Re-save the file in SDL Trados Studio so every target segment "
                                "mark carries the source segment's mid."
                            ),
                            diagnostics={
                                "unit_id": unit_id,
                                "part_name": part,
                                "reason": "target_segment_mark_without_mid",
                            },
                        )
                    if mid_value in target_marks:
                        # Two target marks with the same mid would make the source->target
                        # pairing ambiguous; keeping one and dropping the other would
                        # silently discard a translation, so the unit is rejected.
                        raise CatDomainError(
                            DiagnosticErrorCode.SDLXLIFF_DUPLICATE_SEGMENT_ID,
                            (
                                f"SDLXLIFF trans-unit '{unit_id}' in '{part}' declares the "
                                f'target segment id mid="{mid_value}" more than once; target '
                                "marks must pair 1:1 with the source segments."
                            ),
                            stage=ProcessingStage.INTERCHANGE_PARSE,
                            http_status=400,
                            recovery_hint=(
                                "Re-save the file in SDL Trados Studio so the target contains "
                                "exactly one mark per source segment, then upload it again."
                            ),
                            diagnostics={
                                "unit_id": unit_id,
                                "part_name": part,
                                "reason": "duplicate_target_segment_id",
                                "mid": mid_value,
                                "source_mids": sorted(source_mids),
                                "target_mids": sorted(
                                    str(m.get("mid") or "").strip()
                                    for m in seg_marks(target_el)
                                ),
                            },
                        )
                    target_marks[mid_value] = mark
                if target_marks and set(target_marks) != source_mids:
                    raise CatDomainError(
                        DiagnosticErrorCode.SDLXLIFF_UNSUPPORTED_STRUCTURE,
                        (
                            f"SDLXLIFF trans-unit '{unit_id}' in '{part}' has <target> segment "
                            f"marks {sorted(target_marks)} that do not mirror the <seg-source> "
                            f"marks {sorted(source_mids)}; rewriting would misplace translations."
                        ),
                        stage=ProcessingStage.INTERCHANGE_PARSE,
                        http_status=400,
                        recovery_hint=(
                            "Re-save the file in SDL Trados Studio so the target segment marks "
                            "mirror the source segments."
                        ),
                        diagnostics={
                            "unit_id": unit_id,
                            "part_name": part,
                            "reason": "target_segment_set_mismatch",
                            "source_mids": sorted(source_mids),
                            "target_mids": sorted(target_marks),
                        },
                    )

            if (
                target_el is not None
                and not target_marks
                and "".join(target_el.itertext()).strip()
            ):
                # Unsegmented target text cannot be paired with any segment: it stays in the
                # file untouched and is reported instead of being silently ignored.
                warnings.append(
                    {
                        "code": "sdlxliff.target_without_segment_marks",
                        "part_name": part,
                        "message": (
                            f"Trans-unit '{unit_id}' carries <target> text outside any "
                            '<mrk mtype="seg"> mark; that text is preserved but cannot be '
                            "paired with a segment, so it was not imported."
                        ),
                    }
                )

            segments: list[Any] = []
            glue_plan: list[dict[str, Any]] = []
            segment_map: list[dict[str, Any]] = []
            locked_mids: list[str] = []
            file_inline_ids: list[str] = []

            unit_extractor = SdlInlineExtractor(unit_id=unit_id, mid="")
            for seg_index, mark in enumerate(marks):
                mid = str(mark.get("mid") or "").strip()
                if not mid:
                    raise CatDomainError(
                        DiagnosticErrorCode.SDLXLIFF_MISSING_SEGMENT_ID,
                        (
                            f"SDLXLIFF trans-unit '{unit_id}' in '{part}' has a segmentation "
                            'mark without a "mid" attribute; Studio segment ids are required '
                            "for stable identity."
                        ),
                        stage=ProcessingStage.INTERCHANGE_PARSE,
                        http_status=400,
                        diagnostics={
                            "unit_id": unit_id,
                            "part_name": part,
                            "mark_index": seg_index,
                        },
                    )
                if mid in seen_mids:
                    raise CatDomainError(
                        DiagnosticErrorCode.SDLXLIFF_DUPLICATE_SEGMENT_ID,
                        (
                            f"SDLXLIFF file '{part}' uses segment id mid=\"{mid}\" twice "
                            f"(trans-units '{seen_mids[mid]}' and '{unit_id}'); segment ids must "
                            "be unique inside a file."
                        ),
                        stage=ProcessingStage.INTERCHANGE_PARSE,
                        http_status=400,
                        diagnostics={
                            "part_name": part,
                            "mid": mid,
                            "first_unit": seen_mids[mid],
                            "duplicate_unit": unit_id,
                        },
                    )
                seen_mids[mid] = unit_id

                seg_def = seg_defs.get(mid)
                if (
                    seg_def is not None
                    and seg_def.conf is not None
                    and not seg_def.conf_known
                ):
                    stats_extra["unknown_conf_segments"] += 1
                    warnings.append(
                        {
                            "code": "sdlxliff.unknown_conf_state",
                            "part_name": part,
                            "message": (
                                f"Segment mid=\"{mid}\" (trans-unit '{unit_id}') declares an "
                                f"unknown Studio confirmation level 'conf=\"{seg_def.conf}\"'; it "
                                "was imported as 'translated' (never as approved/confirmed)."
                            ),
                        }
                    )

                # One extractor per unit: platform tag codes stay unique across the unit's
                # segments, matching the single node-level tag_registry.
                src_tagged = unit_extractor.extract_segment(mark, mid)
                file_inline_ids.extend(unit_extractor.code_ids_by_mid.get(mid, []))

                locked = seg_def is not None and seg_def.locked
                if locked:
                    locked_mids.append(mid)
                    stats_extra["locked_segments"] += 1
                    segment_map.append(
                        {
                            "ordinal_in_node": seg_index,
                            "mid": mid,
                            "seg_index": seg_index,
                            "status": "locked",
                            "translatable": False,
                        }
                    )
                    global_seg_ordinal += 1
                    continue

                built, slot_glue, global_seg_ordinal = build_segments_for_tagged_block(
                    tagged_block_text=src_tagged,
                    tag_registry=unit_extractor.registry,
                    part_name=part,
                    structural_path=segment_key(tu_key, mid),
                    source_locale=source_locale,
                    segmentation_profile_version=segmentation_profile_version,
                    starting_global_ordinal=global_seg_ordinal,
                    segment_sentences=False,  # Studio already segmented the unit
                )
                if not built:
                    stats_extra["empty_segments"] += 1
                    segment_map.append(
                        {
                            "ordinal_in_node": seg_index,
                            "mid": mid,
                            "seg_index": seg_index,
                            "status": "empty",
                            "translatable": True,
                        }
                    )
                    continue

                segment = built[0]
                segment = replace(segment, ordinal_in_node=seg_index)

                # ── target carry-over (strict) ──────────────────────────────
                status = seg_def.status if seg_def is not None else "untranslated"
                initial_target = ""
                initial_status = ""
                target_mark = target_marks.get(mid)
                has_target_text = (
                    target_mark is not None
                    and "".join(target_mark.itertext()).strip() != ""
                )
                if has_target_text:
                    if not project_tgt or file_tgt_canonical != project_tgt:
                        stats_extra["targets_language_skipped"] += 1
                    elif seg_def is not None and seg_def.locked:
                        stats_extra["targets_rejected"] += 1
                    elif seg_def is None or not seg_def.importable:
                        # Empty/Draft/RejectedTranslation: content exists but is not an
                        # approved translation; keep it out of the model, and leave the
                        # file's value untouched.
                        stats_extra["targets_rejected"] += 1
                        warnings.append(
                            {
                                "code": "sdlxliff.target_state_not_imported",
                                "part_name": part,
                                "message": (
                                    f"Segment mid=\"{mid}\" (trans-unit '{unit_id}') carries "
                                    "target text whose Studio state is not an approved "
                                    f"translation (conf={seg_def.conf if seg_def else None!r}); "
                                    "it was NOT imported and stays untouched in the source file."
                                ),
                            }
                        )
                    else:
                        ok, reason = _validate_target_against_source(mark, target_mark)
                        tgt_tagged = ""
                        if ok:
                            try:
                                raw_target_tagged, target_extract = (
                                    extract_segment_inline(
                                        target_mark, unit_id=unit_id, mid=mid
                                    )
                                )
                            except CatDomainError:
                                ok, reason = False, "target_inline_syntax_invalid"
                            else:
                                mapped = remap_tagged_codes(
                                    raw_target_tagged,
                                    source_registry=unit_extractor.registry,
                                    target_registry=target_extract.registry,
                                    # Identity is resolved inside THIS segment: Studio code
                                    # ids are only unique per segment, so a unit-wide lookup
                                    # could bind a later segment's target to an earlier
                                    # segment's tag.
                                    scope_codes=unit_extractor.codes_by_mid.get(
                                        mid, []
                                    ),
                                )
                                if mapped is None:
                                    ok, reason = False, "target_inline_code_unpairable"
                                else:
                                    tgt_tagged = mapped
                                    ok = profiles_match(
                                        container_signature(mark),
                                        tagged_signature(
                                            mapped, unit_extractor.registry
                                        ),
                                    )
                                    if not ok:
                                        reason = "target_inline_structure_mismatch"
                        if ok:
                            initial_target = tgt_tagged
                            initial_status = status
                        else:
                            stats_extra["targets_rejected"] += 1
                            warnings.append(
                                {
                                    "code": "sdlxliff.target_rejected_structural",
                                    "part_name": part,
                                    "message": (
                                        f"Segment mid=\"{mid}\" (trans-unit '{unit_id}') "
                                        f"target fails structural/placeholder validation "
                                        f"against its source ({reason}); target not imported "
                                        "(kept untouched in the source file)."
                                    ),
                                }
                            )
                if initial_target:
                    stats_extra["targets_imported"] += 1
                    segment = replace(
                        segment,
                        initial_target=initial_target,
                        initial_origin="import",
                        initial_status=initial_status or "translated",
                    )

                segments.append(segment)
                glue_plan.extend(slot_glue)
                segment_map.append(
                    {
                        "ordinal_in_node": seg_index,
                        "mid": mid,
                        "seg_index": seg_index,
                        "status": status,
                        "translatable": True,
                    }
                )

            stats_extra["comment_marks"] = int(stats_extra["comment_marks"]) + (
                unit_extractor.comment_marks
            )
            stats_extra["nested_marks"] = int(stats_extra["nested_marks"]) + (
                unit_extractor.nested_marks
            )
            if len(file_inline_ids) != len(set(file_inline_ids)):
                duplicate_ids = sorted(
                    {
                        code
                        for code in file_inline_ids
                        if file_inline_ids.count(code) > 1
                    }
                )
                warnings.append(
                    {
                        "code": "sdlxliff.duplicate_inline_code_ids",
                        "part_name": part,
                        "message": (
                            f"Trans-unit '{unit_id}' reuses inline code id(s) "
                            f"{duplicate_ids[:10]} across segments. Studio code ids are only "
                            "unique per segment, so identity, target carry-over and export all "
                            "resolve inline codes inside the segment that declared them."
                        ),
                    }
                )
            stats_extra["segments"] += len(marks)
            stats_extra["translatable_segments"] += len(segments)

            if not segments:
                # Every segment is locked or empty: keep the unit as preserved inventory so
                # the document structure stays visible (no silent content loss).
                stats_extra["protected_units"] += 1
                node_order += 1
                nodes.append(
                    ExtractedNodeData(
                        order_index=node_order,
                        node_type="sdlxliff_unit",
                        story_kind="sdlxliff_protected",
                        part_name=part,
                        structural_path=tu_key,
                        breadcrumb=f"{part} / trans-unit {unit_id} (no editable segments)",
                        locator_json={
                            "kind": "sdlxliff_unit",
                            "tu_key": tu_key,
                            "unit_id": unit_id,
                            "translate": True,
                            "locked_mids": locked_mids,
                            "segment_map": segment_map,
                            "reason": "all_segments_locked_or_empty",
                        },
                        translatable=False,
                        segments=[],
                    )
                )
                continue

            stats_extra["translatable_units"] += 1
            node_order += 1
            nodes.append(
                ExtractedNodeData(
                    order_index=node_order,
                    node_type="sdlxliff_segment",
                    story_kind="sdlxliff_unit",
                    part_name=part,
                    structural_path=tu_key,
                    breadcrumb=(
                        f"{part} / trans-unit {unit_id} "
                        f"({len(segments)} of {len(marks)} segment(s))"
                    ),
                    locator_json={
                        "kind": "sdlxliff_unit",
                        "tu_key": tu_key,
                        "unit_id": unit_id,
                        "translate": True,
                        "segment_count": len(marks),
                        "locked_mids": locked_mids,
                        "segment_map": segment_map,
                        "glue_plan": glue_plan,
                        "tag_registry": serialize_tag_registry(unit_extractor.registry),
                        "source_language": file_src_lang,
                        "target_language": file_tgt_lang,
                        "has_seg_defs": find_sdl_child(tu, "seg-defs") is not None,
                        "unit_attributes": attribute_snapshot(tu),
                        "notes": segment_notes(tu),
                        "sdl_children": meta["sdl_children"],
                        "xliff_children": meta["xliff_children"],
                        "segments_with_outside_content": bool(outside_parts),
                    },
                    translatable=True,
                    segments=segments,
                )
            )

        if ignored_unit_children:
            warnings.append(
                {
                    "code": "sdlxliff.ignored_unit_metadata",
                    "part_name": part,
                    "message": (
                        "Unsupported trans-unit metadata element(s) preserved but not modelled: "
                        f"{', '.join(sorted(ignored_unit_children))}."
                    ),
                }
            )
        if locked_units:
            warnings.append(
                {
                    "code": "sdlxliff.protected_units_preserved",
                    "part_name": part,
                    "message": (
                        f'{locked_units} trans-unit(s) are marked translate="no" and are '
                        "preserved untouched (never translated, never rewritten)."
                    ),
                }
            )
        if unsegmented_units:
            warnings.append(
                {
                    "code": "sdlxliff.unsegmented_units",
                    "part_name": part,
                    "message": (
                        f"{unsegmented_units} translatable trans-unit(s) carry no <seg-source>."
                    ),
                }
            )
        if notes_units:
            warnings.append(
                {
                    "code": "sdlxliff.unit_notes_preserved",
                    "part_name": part,
                    "message": (
                        f"{notes_units} trans-unit(s) carry standard XLIFF <note> elements; they "
                        "are exposed as context and preserved verbatim (never translated)."
                    ),
                }
            )

    total_segments = int(stats_extra["segments"])
    if total_segments > settings.max_sdlxliff_segments:
        raise CatDomainError(
            DiagnosticErrorCode.SDLXLIFF_LIMIT_EXCEEDED,
            (
                f"SDLXLIFF document '{filename}' declares {total_segments} segments, exceeding "
                f"the limit of {settings.max_sdlxliff_segments}."
            ),
            stage=ProcessingStage.INTERCHANGE_PARSE,
            http_status=400,
            diagnostics={
                "filename": filename,
                "segments": total_segments,
                "max_sdlxliff_segments": settings.max_sdlxliff_segments,
            },
        )

    if stats_extra["locked_segments"]:
        warnings.append(
            {
                "code": "sdlxliff.locked_segments_preserved",
                "part_name": filename,
                "message": (
                    f"{stats_extra['locked_segments']} segment(s) are locked in Studio "
                    '(`<sdl:seg locked="true">`). They are preserved untouched and are not '
                    "offered for translation in VeritasCAT."
                ),
            }
        )
    if stats_extra["segments_with_outside_content"]:
        warnings.append(
            {
                "code": "sdlxliff.content_outside_segments",
                "part_name": filename,
                "message": (
                    f"{stats_extra['segments_with_outside_content']} trans-unit(s) carry content "
                    "outside the segmentation marks (leading/inter-segment text or inline codes). "
                    "That content belongs to the paragraph and is preserved byte-for-byte; only "
                    'the text inside <mrk mtype="seg"> is translatable.'
                ),
            }
        )

    result = finalize_parsed_document(detected=detected, nodes=nodes, warnings=warnings)
    result.stats["sdlxliff"] = stats_extra
    return result


def qname_sdl(local: str) -> str:
    """Clark-notation QName in the SDL namespace (small helper used by stats)."""
    return f"{{{SDL_NS}}}{local}"
