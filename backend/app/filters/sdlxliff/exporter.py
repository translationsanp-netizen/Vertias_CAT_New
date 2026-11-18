"""SDLXLIFF reconstruction — Studio-structure-preserving export.

The uploaded SDLXLIFF document is the **skeleton**: only the ``<mrk mtype="seg">`` marks of
changed segments (and their ``<sdl:seg>`` state records) are rewritten. ``<source>``,
``<seg-source>``, ``<header>``, ``<doc-info>``, ``<sdl:cmt-defs>``, ``<sdl:cxts>``,
``<tag-defs>``, ``translate="no"`` units, locked segments and every unknown SDL attribute or
element are never touched.

Guarantees (each one is asserted by tests, see ``tests/integration/test_sdlxliff_workflow.py``):

1. **Zero-change export returns the source bytes unchanged** — byte-for-byte identical,
   including the UTF-8 BOM. Nothing is re-serialized unless a segment actually changed.
2. **Translated export rewrites only changed segment marks**, keeping Studio's segment ids
   (``mid``), the target's mark set, and the ``<sdl:seg>`` ↔ ``<mrk>`` pairing intact.
   Because re-serialization cannot be byte-identical (see the docs' limitations section), the
   changed-export contract is *structural*: same unit/mark inventory, same source text, same
   preserved metadata, verified by re-parsing the output.
3. **Deterministic**: the same document exported twice yields identical bytes.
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
)
from app.filters.detector import FORMAT_MEDIA_TYPES
from app.filters.sdlxliff.dialect import (
    SDL_NS,
    effective_translate,
    file_key,
    find_child,
    find_sdl_child,
    iter_files,
    iter_trans_units,
    localname,
    qname,
    seg_marks,
    unit_key,
    validate_dialect_root,
)
from app.filters.sdlxliff.inline import emit_segment_inline
from app.filters.sdlxliff.segments import STATUS_TO_CONF
from app.filters.sdlxliff.signature import (
    container_signature,
    is_comment_mark,
    profiles_match,
    structural_profile,
    tagged_signature,
)
from app.interchange.xliff import XLIFF_NS
from app.security.archive_guard import safe_xml_fromstring

BOM = b"\xef\xbb\xbf"


def _parse_source(
    raw: bytes, filename: str, settings: Settings
) -> tuple[etree._Element, bool]:
    had_bom = raw.startswith(BOM)
    if had_bom:
        raw = raw[3:]
    root = safe_xml_fromstring(
        raw,
        filename,
        max_bytes=settings.max_single_xml_bytes,
        max_depth=settings.max_xml_depth,
    )
    validate_dialect_root(root, filename)
    return root, had_bom


def _seg_def_ids(tu: etree._Element) -> list[str]:
    defs = find_sdl_child(tu, "seg-defs")
    if defs is None:
        return []
    return [
        str(el.get("id") or "")
        for el in defs
        if isinstance(el.tag, str) and el.tag == qname(SDL_NS, "seg")
    ]


def _desired_segments(node: NodeExportInput) -> dict[int, tuple[str | None, str]]:
    """``ordinal_in_node -> (desired tagged text or None, status)`` for a trans-unit."""
    statuses = list(node.statuses or [])
    desired: dict[int, tuple[str | None, str]] = {}
    ordered = sorted(node.segments, key=lambda item: item[0])
    for idx, (ord_in_node, rev_no, src_tagged, tgt_tagged) in enumerate(ordered):
        translated = rev_no > 0 and bool((tgt_tagged or "").strip())
        status = statuses[idx] if idx < len(statuses) else ""
        desired[int(ord_in_node)] = (
            (tgt_tagged if translated else None),
            status or ("translated" if translated else "untranslated"),
        )
    return desired


def reconstruct_sdlxliff_document(
    source_path: Path,
    export_nodes: list[NodeExportInput],
    *,
    filename: str,
    target_locale: str,
    settings: Settings,
) -> DocumentExportSummary:
    raw = source_path.read_bytes()
    root, had_bom = _parse_source(raw, filename, settings)

    # Export-side language integrity (Trados Studio reloads the file under every
    # `<file target-language>`), on the zero-change path too: a skeleton that declares another
    # language is refused before any segment is rewritten, like the MXLIFF/TXLF gates.
    gate_seen_files: set[str] = set()
    language_gate = assert_export_target_language_matches(
        [
            (str(file_key(el, index, gate_seen_files)), el.get("target-language"))
            for index, el in enumerate(iter_files(root))
        ],
        target_locale=target_locale,
        filename=filename,
        format_label="SDL XLIFF",
        error_code=DiagnosticErrorCode.SDLXLIFF_TARGET_LANGUAGE_MISMATCH,
    )
    gate_report = {EXPORT_TARGET_LANGUAGE_GATE_KEY: language_gate} if language_gate else {}

    nodes_by_key: dict[str, NodeExportInput] = {}
    for node in export_nodes:
        loc = node.locator_json or {}
        key = loc.get("tu_key") or node.structural_path
        if key:
            nodes_by_key[str(key)] = node

    seen_file_keys: set[str] = set()
    file_elements = iter_files(root)

    units_total = 0
    protected_units = 0
    locked_segments_untouched = 0
    rewritten_targets = 0
    rewritten_state_records = 0
    expected: dict[tuple[str, str], tuple[str, tuple[str, ...], str]] = {}
    inventory_before: dict[str, dict[str, Any]] = {}

    for f_index, file_el in enumerate(file_elements):
        part = file_key(file_el, f_index, seen_file_keys)
        for t_index, tu in enumerate(iter_trans_units(file_el)):
            units_total += 1
            tu_key = unit_key(part, tu, t_index)
            marks = []
            seg_source = find_child(tu, "seg-source")
            if seg_source is not None:
                marks = seg_marks(seg_source)
            inventory_before[tu_key] = {
                "mids": [str(m.get("mid") or "") for m in marks],
                "seg_def_ids": _seg_def_ids(tu),
                "sdl_children": sorted(
                    localname(el.tag)
                    for el in tu
                    if isinstance(el.tag, str)
                    and localname(el.tag) not in {"source", "seg-source", "target"}
                ),
            }
            if not effective_translate(tu):
                protected_units += 1
                continue
            node = nodes_by_key.get(tu_key)
            if node is None:
                continue
            desired = _desired_segments(node)
            if not desired:
                continue

            source_marks: dict[str, etree._Element] = {}
            for mark in marks:
                mid_value = str(mark.get("mid") or "").strip()
                if mid_value in source_marks:
                    raise CatDomainError(
                        DiagnosticErrorCode.SDLXLIFF_DUPLICATE_SEGMENT_ID,
                        (
                            f"Cannot export SDLXLIFF trans-unit '{tu_key}': its <seg-source> "
                            f'declares segment id mid="{mid_value}" more than once.'
                        ),
                        stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
                        http_status=422,
                        diagnostics={
                            "tu_key": tu_key,
                            "mid": mid_value,
                            "reason": "duplicate_source_segment_id",
                        },
                    )
                source_marks[mid_value] = mark
            target_el = find_child(tu, "target")
            existing_marks: dict[str, etree._Element] = {}
            if target_el is not None:
                for mark in seg_marks(target_el):
                    mid_value = str(mark.get("mid") or "").strip()
                    if not mid_value:
                        raise CatDomainError(
                            DiagnosticErrorCode.SDLXLIFF_MISSING_SEGMENT_ID,
                            (
                                f"Cannot export SDLXLIFF trans-unit '{tu_key}': a <target> "
                                'segment mark has no "mid" attribute to pair it with.'
                            ),
                            stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
                            http_status=422,
                            diagnostics={
                                "tu_key": tu_key,
                                "reason": "target_segment_mark_without_mid",
                            },
                        )
                    if mid_value in existing_marks:
                        # Never collapse two target marks into one: that would silently drop
                        # a translation from the deliverable.
                        raise CatDomainError(
                            DiagnosticErrorCode.SDLXLIFF_DUPLICATE_SEGMENT_ID,
                            (
                                f"Cannot export SDLXLIFF trans-unit '{tu_key}': its <target> "
                                f'declares segment id mid="{mid_value}" more than once, so the '
                                "translation to write is ambiguous."
                            ),
                            stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
                            http_status=422,
                            recovery_hint=(
                                "Re-save the source SDLXLIFF in SDL Trados Studio so each "
                                "target segment mark appears exactly once, then re-import it."
                            ),
                            diagnostics={
                                "tu_key": tu_key,
                                "mid": mid_value,
                                "reason": "duplicate_target_segment_id",
                            },
                        )
                    existing_marks[mid_value] = mark

            seg_defs_el = find_sdl_child(tu, "seg-defs")
            seg_def_by_id: dict[str, etree._Element] = {}
            if seg_defs_el is not None:
                for el in seg_defs_el:
                    if isinstance(el.tag, str) and el.tag == qname(SDL_NS, "seg"):
                        seg_def_by_id[str(el.get("id") or "")] = el

            # mid for each modelled ordinal, from the import-time segment map.
            loc = node.locator_json or {}
            mid_by_ordinal: dict[int, str] = {}
            locked_ords: set[int] = set()
            for item in loc.get("segment_map") or []:
                try:
                    ordinal_value = int(item.get("ordinal_in_node"))
                except (TypeError, ValueError):
                    continue
                mid_value = str(item.get("mid") or "")
                if mid_value:
                    mid_by_ordinal[ordinal_value] = mid_value
                if not item.get("translatable", True):
                    locked_ords.add(ordinal_value)
                    locked_segments_untouched += 1

            for ord_in_node, (desired_tagged, status) in desired.items():
                if ord_in_node in locked_ords:
                    continue  # never rewritten (counted when the map was read)
                mid_value = mid_by_ordinal.get(ord_in_node)
                if not mid_value:
                    raise CatDomainError(
                        DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
                        (
                            f"Segment (ordinal {ord_in_node + 1}) of SDLXLIFF trans-unit "
                            f"'{tu_key}' has no recorded Studio segment id; refusing to guess "
                            "which <mrk> to update."
                        ),
                        stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
                        diagnostics={"tu_key": tu_key, "ordinal_in_node": ord_in_node},
                    )
                if desired_tagged is None:
                    # No translation in VeritasCAT: Studio's own target content stays as-is
                    # (never replaced with source text, never blanked).
                    continue
                mark = existing_marks.get(mid_value)
                if mark is None:
                    if target_el is None:
                        target_el = etree.Element(qname(XLIFF_NS, "target"))
                        source_el = find_child(tu, "source")
                        anchor = seg_source or source_el
                        if anchor is not None:
                            anchor.addnext(target_el)
                        else:
                            tu.append(target_el)
                    new_mark = etree.SubElement(target_el, qname(XLIFF_NS, "mrk"))
                    new_mark.set("mtype", "seg")
                    new_mark.set("mid", mid_value)
                    existing_marks[mid_value] = new_mark
                    mark = new_mark

                registry = loc.get("tag_registry") or {}
                desired_sig = tagged_signature(desired_tagged, registry)

                # Fail closed: a translation that lost/renamed inline codes or placeholders
                # would corrupt Studio's tag pairing, so it is never written.
                source_mark = source_marks.get(mid_value)
                if source_mark is not None and not profiles_match(
                    container_signature(source_mark), desired_sig
                ):
                    raise CatDomainError(
                        DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
                        (
                            f"SDLXLIFF segment mid=\"{mid_value}\" of trans-unit '{tu_key}' "
                            "cannot be exported: its translation does not carry the same inline "
                            "codes/placeholders as the source segment ("
                            f"expected {structural_profile(container_signature(source_mark))[0]}, "
                            f"got {structural_profile(desired_sig)[0]})."
                        ),
                        stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
                        http_status=422,
                        recovery_hint=(
                            "Restore the missing inline tags/placeholders in the segment (they "
                            "are protected in the editor) and export again."
                        ),
                        diagnostics={
                            "tu_key": tu_key,
                            "mid": mid_value,
                            "expected_codes": list(
                                structural_profile(container_signature(source_mark))[0]
                            ),
                            "actual_codes": list(structural_profile(desired_sig)[0]),
                        },
                    )
                current_sig = container_signature(mark)
                rewritten_this_segment = False

                if current_sig != desired_sig:
                    # Studio comment anchors inside the target mark are preserved by
                    # re-wrapping the rewritten text in the same anchor element (the same
                    # `sdl:cid` keeps pointing at the same <sdl:cmt>). An anchor that only
                    # covers part of the text cannot be repositioned safely, so that
                    # segment fails closed instead of silently losing the anchor.
                    anchors = [
                        child
                        for child in mark
                        if isinstance(child.tag, str) and is_comment_mark(child)
                    ]
                    for anchor in anchors:
                        element_children = [c for c in mark if isinstance(c.tag, str)]
                        if (
                            element_children != [anchor]
                            or (mark.text or "").strip()
                            or (anchor.tail or "").strip()
                        ):
                            raise CatDomainError(
                                DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
                                (
                                    f'SDLXLIFF segment mid="{mid_value}" of trans-unit '
                                    f"'{tu_key}' carries a Studio comment anchor that covers only "
                                    "part of the segment text. Rewriting the translation would "
                                    "move or drop that anchor, so the export was refused."
                                ),
                                stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
                                http_status=422,
                                recovery_hint=(
                                    "Resolve or delete the partial comment anchor in SDL Trados "
                                    "Studio, or leave this segment untranslated here and edit it "
                                    "in Studio."
                                ),
                                diagnostics={"tu_key": tu_key, "mid": mid_value},
                            )
                    anchor = anchors[0] if anchors else None
                    if anchor is not None:
                        mark.remove(anchor)
                    emit_segment_inline(mark, desired_tagged, registry)
                    if anchor is not None:
                        anchor.text = mark.text
                        mark.text = None
                        for child in list(mark):
                            mark.remove(child)
                            anchor.append(child)
                        anchor.tail = mark.tail
                        mark.tail = None
                        mark.append(anchor)
                    rewritten_targets += 1
                    rewritten_this_segment = True

                expected[(tu_key, mid_value)] = (
                    desired_sig[0],
                    desired_sig[1],
                    STATUS_TO_CONF.get(status or "", "Translated")
                    if rewritten_this_segment
                    else None,
                )

                if not rewritten_this_segment:
                    # Untouched segments keep their Studio record verbatim — including
                    # states this platform does not reproduce (e.g. RejectedSignOff). Only a
                    # segment whose content we rewrote has its state recomputed.
                    continue

                # Studio's per-segment state record: only the state/provenance this edit
                # invalidates is updated; every other attribute/child is preserved.
                new_conf = STATUS_TO_CONF.get(status or "", "Translated")
                seg_def = seg_def_by_id.get(mid_value)
                if seg_def is None:
                    if seg_defs_el is None:
                        seg_defs_el = etree.SubElement(tu, qname(SDL_NS, "seg-defs"))
                        anchor_el = (
                            target_el
                            if target_el is not None
                            else find_child(tu, "seg-source")
                        )
                        if anchor_el is not None and anchor_el.getparent() is tu:
                            anchor_el.addnext(seg_defs_el)
                    seg_def = etree.SubElement(seg_defs_el, qname(SDL_NS, "seg"))
                    seg_def.set("id", mid_value)
                    seg_def_by_id[mid_value] = seg_def
                if seg_def.get("conf") != new_conf:
                    seg_def.set("conf", new_conf)
                    rewritten_state_records += 1
                if status in {"draft", "translated", "confirmed", "reviewed", "locked"}:
                    if seg_def.get("origin") != "interactive":
                        seg_def.set("origin", "interactive")
                    if seg_def.get("percent") != "100":
                        seg_def.set("percent", "100")
                # A locked record must never survive an accepted edit of the same segment.
                if seg_def.get("locked") is not None:
                    seg_def.attrib.pop("locked", None)
                expected[(tu_key, mid_value)] = (
                    desired_sig[0],
                    desired_sig[1],
                    new_conf,
                )

    if rewritten_targets == 0:
        # Zero-change export: byte-for-byte identity with the uploaded file (BOM included).
        return DocumentExportSummary(
            output_bytes=raw,
            export_format="sdlxliff",
            media_type=FORMAT_MEDIA_TYPES["sdlxliff"],
            canonical_extension=".sdlxliff",
            modified_parts=[],
            reconstructed_nodes=0,
            untouched_parts_count=1,
            validation_report={
                "valid": True,
                "no_op_byte_identical": True,
                "dialect": "sdlxliff-1.0",
                "xliff_version": str(root.get("version") or ""),
                "sdl_version": str(root.get(qname(SDL_NS, "version")) or ""),
                "files_total": len(file_elements),
                "trans_units_total": units_total,
                "segments_rewritten": 0,
                "state_records_updated": 0,
                "protected_units_untouched": protected_units,
                "locked_segments_untouched": locked_segments_untouched,
                "preserved_metadata_verified": True,
                **gate_report,
            },
        )

    out_bytes = etree.tostring(root, xml_declaration=True, encoding="UTF-8")
    if had_bom:
        out_bytes = BOM + out_bytes

    # ── Post-export structural validation ────────────────────────────────────
    out_root, _ = _parse_source(out_bytes, filename, settings)
    out_seen: set[str] = set()
    out_units = 0
    out_protected = 0
    verified_targets = 0
    for f_index, file_el in enumerate(iter_files(out_root)):
        part = file_key(file_el, f_index, out_seen)
        for t_index, tu in enumerate(iter_trans_units(file_el)):
            out_units += 1
            tu_key = unit_key(part, tu, t_index)
            if not effective_translate(tu):
                out_protected += 1
                continue
            before = inventory_before.get(tu_key)
            if before is not None:
                out_seg_source = find_child(tu, "seg-source")
                out_mids = (
                    [str(m.get("mid") or "") for m in seg_marks(out_seg_source)]
                    if out_seg_source is not None
                    else []
                )
                if out_mids != before["mids"]:
                    raise CatDomainError(
                        DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
                        (
                            f"Exported SDLXLIFF trans-unit '{tu_key}' no longer has the same "
                            "segment marks as the source document."
                        ),
                        stage=ProcessingStage.PACKAGE_VALIDATE,
                        diagnostics={
                            "tu_key": tu_key,
                            "source_mids": before["mids"],
                            "output_mids": out_mids,
                        },
                    )
                out_def_ids = _seg_def_ids(tu)
                source_def_ids = before["seg_def_ids"]
                rewritten_mids = {
                    exp_mid for (exp_key, exp_mid) in expected if exp_key == tu_key
                }
                # Every pre-existing Studio state record must survive, and the only records
                # that may be *added* are the ones for segments we rewrote (Studio tolerates
                # files without <sdl:seg-defs>, so a rewrite legitimately adds one).
                if not set(source_def_ids) <= set(out_def_ids) or (
                    set(out_def_ids) - set(source_def_ids) - rewritten_mids
                ):
                    raise CatDomainError(
                        DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
                        (
                            f"Exported SDLXLIFF trans-unit '{tu_key}' changed its Studio "
                            "segment-definition inventory."
                        ),
                        stage=ProcessingStage.PACKAGE_VALIDATE,
                        diagnostics={
                            "tu_key": tu_key,
                            "source_seg_defs": source_def_ids,
                            "output_seg_defs": out_def_ids,
                            "rewritten_mids": sorted(rewritten_mids),
                        },
                    )
            target_el = find_child(tu, "target")
            out_marks = {
                str(m.get("mid") or ""): m
                for m in seg_marks(target_el)
                if target_el is not None
            }
            for (exp_key, exp_mid), (exp_text, exp_codes, exp_conf) in expected.items():
                if exp_key != tu_key:
                    continue
                out_mark = out_marks.get(exp_mid)
                if out_mark is None:
                    raise CatDomainError(
                        DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
                        (
                            f"Exported SDLXLIFF trans-unit '{tu_key}' lost the target mark for "
                            f'segment mid="{exp_mid}".'
                        ),
                        stage=ProcessingStage.PACKAGE_VALIDATE,
                        diagnostics={"tu_key": tu_key, "mid": exp_mid},
                    )
                got_text, got_codes = container_signature(out_mark)
                if got_text != exp_text or got_codes != exp_codes:
                    raise CatDomainError(
                        DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
                        (
                            f"Exported SDLXLIFF segment mid=\"{exp_mid}\" of '{tu_key}' does not "
                            "match the expected translation (text or inline codes differ)."
                        ),
                        stage=ProcessingStage.PACKAGE_VALIDATE,
                        diagnostics={
                            "tu_key": tu_key,
                            "mid": exp_mid,
                            "expected_text": exp_text[:120],
                            "actual_text": got_text[:120],
                            "expected_codes": list(exp_codes)[:20],
                            "actual_codes": list(got_codes)[:20],
                        },
                    )
                if before is not None and exp_conf is not None:
                    out_seg_defs = find_sdl_child(tu, "seg-defs")
                    conf = None
                    if out_seg_defs is not None:
                        for el in out_seg_defs:
                            if isinstance(el.tag, str) and el.get("id") == exp_mid:
                                conf = el.get("conf")
                                break
                    if conf != exp_conf:
                        raise CatDomainError(
                            DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
                            (
                                f"Exported SDLXLIFF segment mid=\"{exp_mid}\" of '{tu_key}' has "
                                f"Studio conf='{conf}', expected '{exp_conf}'."
                            ),
                            stage=ProcessingStage.PACKAGE_VALIDATE,
                            diagnostics={"tu_key": tu_key, "mid": exp_mid},
                        )
                verified_targets += 1

    if out_units != units_total or out_protected != protected_units:
        raise CatDomainError(
            DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
            "Exported SDLXLIFF trans-unit inventory differs from the source document.",
            stage=ProcessingStage.PACKAGE_VALIDATE,
            diagnostics={
                "source_units": units_total,
                "output_units": out_units,
                "source_protected": protected_units,
                "output_protected": out_protected,
            },
        )

    # Preserved-metadata verification: the SDL extension inventory is unchanged.
    preserved_verified = _verify_preserved_metadata(root, out_root)

    return DocumentExportSummary(
        output_bytes=out_bytes,
        export_format="sdlxliff",
        media_type=FORMAT_MEDIA_TYPES["sdlxliff"],
        canonical_extension=".sdlxliff",
        modified_parts=[filename],
        reconstructed_nodes=len({key for key, _mid in expected}),
        untouched_parts_count=0,
        validation_report={
            "valid": True,
            "no_op_byte_identical": False,
            "dialect": "sdlxliff-1.0",
            "xliff_version": str(out_root.get("version") or ""),
            "sdl_version": str(out_root.get(qname(SDL_NS, "version")) or ""),
            "files_total": len(iter_files(out_root)),
            "trans_units_total": units_total,
            "segments_rewritten": rewritten_targets,
            "state_records_updated": rewritten_state_records,
            "segments_verified": verified_targets,
            "protected_units_untouched": out_protected,
            "locked_segments_untouched": locked_segments_untouched,
            "preserved_metadata_verified": preserved_verified,
            "reparse_ok": True,
            "deterministic_reserialization": True,
            **gate_report,
        },
    )


def _sdl_inventory(root: etree._Element) -> dict[str, int]:
    """Counts of SDL extension elements/attributes that must survive a round trip."""
    counts: dict[str, int] = {"elements": 0, "attributes": 0}
    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        if el.tag.startswith(f"{{{SDL_NS}}}"):
            counts["elements"] += 1
        counts["attributes"] += sum(
            1 for k in el.attrib if str(k).startswith(f"{{{SDL_NS}}}")
        )
    return counts


def _verify_preserved_metadata(
    source_root: etree._Element, out_root: etree._Element
) -> bool:
    before = _sdl_inventory(source_root)
    after = _sdl_inventory(out_root)
    if after["elements"] < before["elements"]:
        raise CatDomainError(
            DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
            (
                "Exported SDLXLIFF dropped SDL metadata elements "
                f"({before['elements']} before, {after['elements']} after)."
            ),
            stage=ProcessingStage.PACKAGE_VALIDATE,
            diagnostics={"before": before, "after": after},
        )
    if after["attributes"] < before["attributes"]:
        raise CatDomainError(
            DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
            (
                "Exported SDLXLIFF dropped SDL namespaced attributes "
                f"({before['attributes']} before, {after['attributes']} after)."
            ),
            stage=ProcessingStage.PACKAGE_VALIDATE,
            diagnostics={"before": before, "after": after},
        )
    return True
