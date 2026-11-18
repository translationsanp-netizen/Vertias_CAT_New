"""Lossless SpreadsheetML (.xlsx) reconstructor with de-aliased sharedStrings & RTL support.

Guarantees:
1. Zero-change export returns original `.xlsx` bytes 100% byte-for-byte identical.
2. Untouched worksheets, styles (`xl/styles.xml`), formulas (`<f>`), `xl/calcChain.xml`,
   merged cells, charts, and media remain 100% untouched.
3. Shared-string cells (`t="s"`) append reconstructed `<si>` entries without mutating or
   shifting original shared-string indices `0..N-1`, completely preventing cross-sheet
   shared-string aliasing bugs.
4. Sets `rightToLeft="1"` on `<sheetView>` of modified worksheets when target locale is RTL.
5. Validates reconstructed workbook via the 7-layer OPC validator.
"""

from __future__ import annotations

import copy
import io
import zipfile
from pathlib import Path

from lxml import etree

from app.config import Settings
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.domain.identifiers import is_rtl_locale
from app.domain.tags import (
    AstNode,
    AstPairNode,
    AstStandaloneNode,
    AstTextNode,
    parse_tagged_text_to_ast,
)
from app.filters.base import DocumentExportSummary, NodeExportInput, has_any_translated_segment
from app.filters.detector import FORMAT_MEDIA_TYPES
from app.filters.docx.constants import XML
from app.filters.office_evidence import (
    assert_source_unchanged,
    capture_source_fingerprint,
    collect_placeholder_texts,
    merge_placeholder_counts,
)
from app.filters.opc_validator import validate_reconstructed_opc_package
from app.filters.xlsx.parser import S, S_NS
from app.security.archive_guard import safe_xml_fromstring

_SHEET_CHILDREN_AFTER_SHEETVIEWS = {
    S + name
    for name in (
        "sheetFormatPr",
        "cols",
        "sheetData",
        "sheetCalcPr",
        "sheetProtection",
        "protectedRanges",
        "scenarios",
        "autoFilter",
        "sortState",
        "dataConsolidate",
        "customSheetViews",
        "mergeCells",
        "phoneticPr",
        "conditionalFormatting",
        "dataValidations",
        "hyperlinks",
        "printOptions",
        "pageMargins",
        "pageSetup",
        "headerFooter",
        "rowBreaks",
        "colBreaks",
        "customProperties",
        "cellWatches",
        "ignoredErrors",
        "smartTags",
        "drawing",
        "legacyDrawing",
        "legacyDrawingHF",
        "drawingHF",
        "picture",
        "oleObjects",
        "controls",
        "webPublishItems",
        "tableParts",
        "extLst",
    )
}


def _needs_preserve_space(text: str) -> bool:
    return bool(text) and (text[0].isspace() or text[-1].isspace() or "  " in text or "\n" in text)


def _resolve_by_index_path(root: etree._Element, index_path: list[int]) -> etree._Element:
    cur = root
    for idx in index_path:
        if idx < 0 or idx >= len(cur):
            raise CatDomainError(
                DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
                f"SpreadsheetML DOM locator index {idx} out of range.",
                stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
            )
        cur = cur[idx]
    return cur


def _reconstruct_full_tagged_string(node: NodeExportInput) -> tuple[str, list[str]]:
    loc = node.locator_json or {}
    leading_ws = str(loc.get("leading_ws") or "")
    trailing_ws = str(loc.get("trailing_ws") or "")
    glue_map = {
        int(item["ordinal_in_node"]): str(item.get("following_glue") or "")
        for item in (loc.get("glue_plan") or [])
    }
    pieces: list[str] = [leading_ws]
    expected_snippets: list[str] = []

    for ord_in_node, rev_no, src_tagged, tgt_tagged in sorted(node.segments, key=lambda x: x[0]):
        use_tgt = rev_no > 0 and bool(tgt_tagged.strip())
        chosen = tgt_tagged if use_tgt else src_tagged
        pieces.append(chosen)
        pieces.append(glue_map.get(ord_in_node, ""))

    pieces.append(trailing_ws)
    return "".join(pieces), expected_snippets


def _build_si_like_children(
    container_el: etree._Element,
    *,
    full_tagged: str,
    tag_registry_raw: dict[str, dict],
    base_rpr_xml: str | None,
) -> str:
    """Populate `<si>`, `<is>`, or `<text>` element from canonical CAT tagged string; returns plain text."""
    ast_nodes, issues = parse_tagged_text_to_ast(full_tagged)
    if issues or ast_nodes is None:
        raise CatDomainError(
            DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
            f"Invalid inline tag syntax while reconstructing Excel cell: {issues[0].message if issues else 'AST error'}",
            stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
        )

    runs: list[tuple[str | None, str]] = []

    def _walk(nodes_list: list[AstNode], active_rpr_xml: str | None) -> None:
        for item in nodes_list:
            if isinstance(item, AstTextNode):
                if item.text:
                    if runs and runs[-1][0] == active_rpr_xml:
                        runs[-1] = (active_rpr_xml, runs[-1][1] + item.text)
                    else:
                        runs.append((active_rpr_xml, item.text))
            elif isinstance(item, AstStandaloneNode):
                meta = tag_registry_raw.get(item.tag_code) or {}
                raw_txt = str(meta.get("protected_text") or "")
                if not raw_txt and (meta.get("display_label") == "br"):
                    raw_txt = "\n"
                if raw_txt:
                    if runs and runs[-1][0] == active_rpr_xml:
                        runs[-1] = (active_rpr_xml, runs[-1][1] + raw_txt)
                    else:
                        runs.append((active_rpr_xml, raw_txt))
            elif isinstance(item, AstPairNode):
                meta = tag_registry_raw.get(item.tag_code) or {}
                nref = meta.get("native_ref") or {}
                child_rpr = nref.get("rpr_xml") or active_rpr_xml
                _walk(item.children, child_rpr)

    _walk(ast_nodes, base_rpr_xml)

    # Clear existing children
    for child in list(container_el):
        container_el.remove(child)

    plain_joined = "".join(txt for _, txt in runs)

    if len(runs) == 1 and not runs[0][0]:
        t_el = etree.SubElement(container_el, S + "t")
        t_el.text = runs[0][1]
        if _needs_preserve_space(runs[0][1]):
            t_el.set(XML + "space", "preserve")
    elif not runs:
        t_el = etree.SubElement(container_el, S + "t")
        t_el.text = ""
    else:
        for rpr_xml, txt in runs:
            r_el = etree.SubElement(container_el, S + "r")
            if rpr_xml:
                rpr_node = etree.fromstring(rpr_xml.encode("utf-8"))
                r_el.append(rpr_node)
            t_el = etree.SubElement(r_el, S + "t")
            t_el.text = txt
            if _needs_preserve_space(txt):
                t_el.set(XML + "space", "preserve")

    return plain_joined


def _apply_rtl_to_worksheet(sheet_root: etree._Element) -> None:
    sheet_views = sheet_root.find(S + "sheetViews")
    if sheet_views is None:
        sheet_views = etree.Element(S + "sheetViews")
        inserted = False
        for idx, child in enumerate(sheet_root):
            if child.tag in _SHEET_CHILDREN_AFTER_SHEETVIEWS:
                sheet_root.insert(idx, sheet_views)
                inserted = True
                break
        if not inserted:
            sheet_root.insert(0, sheet_views)

    views = sheet_views.findall(S + "sheetView")
    if not views:
        sv = etree.SubElement(sheet_views, S + "sheetView")
        sv.set("workbookViewId", "0")
        sv.set("rightToLeft", "1")
    else:
        for sv in views:
            sv.set("rightToLeft", "1")


def reconstruct_xlsx_package(
    archive_path: Path,
    export_nodes: list[NodeExportInput],
    *,
    target_locale: str,
    settings: Settings,
) -> DocumentExportSummary:
    """Reconstruct a translated `.xlsx` workbook deterministically and validate its OPC package."""
    # Fingerprint the pinned source so the export can attest it was never modified in place.
    source_fingerprint = capture_source_fingerprint(archive_path)
    with zipfile.ZipFile(archive_path, "r") as zin:
        orig_infos = zin.infolist()
        original_parts: dict[str, bytes] = {
            info.filename: zin.read(info.filename)
            for info in orig_infos
            if not info.is_dir()
        }

    translated_nodes = [nd for nd in export_nodes if has_any_translated_segment(nd)]
    if not translated_nodes:
        raw_bytes = archive_path.read_bytes()
        validation = validate_reconstructed_opc_package(
            package_bytes=raw_bytes,
            format_label=".xlsx",
            original_parts=original_parts,
            allowed_modified_parts=set(),
            expected_snippets_by_part={},
            # Zero-change export: nothing is re-inserted, so the check trivially holds. Recorded
            # as a verified zero rather than left out, so the delivery does not report
            # "not recorded" merely because the file needed no changes.
            placeholders_by_part={},
            text_element_tags=(S + "t", S + "v"),
            settings=settings,
        )
        assert_source_unchanged(source_fingerprint, archive_path, format_label=".xlsx")
        validation["source_sha256_unchanged"] = True
        return DocumentExportSummary(
            output_bytes=raw_bytes,
            export_format="xlsx",
            media_type=FORMAT_MEDIA_TYPES["xlsx"],
            canonical_extension=".xlsx",
            modified_parts=[],
            reconstructed_nodes=0,
            untouched_parts_count=len(original_parts),
            validation_report=validation,
        )

    parsed_parts: dict[str, etree._Element] = {}
    modified_parts: set[str] = set()
    expected_snippets: dict[str, list[str]] = {}
    reconstructed_count = 0

    def _get_part_root(pname: str) -> etree._Element:
        if pname not in parsed_parts:
            if pname not in original_parts:
                raise CatDomainError(
                    DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
                    f"Missing workbook XML part '{pname}' during reconstruction.",
                    stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
                )
            parsed_parts[pname] = safe_xml_fromstring(
                original_parts[pname],
                pname,
                max_bytes=settings.max_single_xml_bytes,
                max_depth=settings.max_xml_depth,
            )
        return parsed_parts[pname]

    sst_root: etree._Element | None = None
    sst_existing_count = 0
    appended_si_by_xml: dict[str, int] = {}

    if "xl/sharedStrings.xml" in original_parts:
        sst_root = _get_part_root("xl/sharedStrings.xml")
        sst_existing_count = len(sst_root.findall(S + "si"))

    target_is_rtl = is_rtl_locale(target_locale)
    modified_worksheets: set[str] = set()
    # {part: {placeholder text: expected occurrences}} re-inserted, so the validator can prove
    # every occurrence survived (counts, not membership).
    placeholders_by_part: dict[str, dict[str, int]] = {}

    for nd in translated_nodes:
        loc = nd.locator_json or {}
        kind = str(loc.get("kind") or "xlsx_cell")
        tag_reg_raw = loc.get("tag_registry") or {}
        merge_placeholder_counts(
            placeholders_by_part.setdefault(nd.part_name, {}),
            collect_placeholder_texts(tag_reg_raw),
        )
        base_rpr_xml = loc.get("base_rpr_xml")
        full_tagged, _ = _reconstruct_full_tagged_string(nd)

        part_root = _get_part_root(nd.part_name)
        target_el = _resolve_by_index_path(part_root, list(loc.get("index_path") or []))

        if kind == "xlsx_comment":
            plain_out = _build_si_like_children(
                target_el,
                full_tagged=full_tagged,
                tag_registry_raw=tag_reg_raw,
                base_rpr_xml=base_rpr_xml,
            )
            modified_parts.add(nd.part_name)
            if plain_out.strip():
                expected_snippets.setdefault(nd.part_name, []).append(plain_out.strip()[:32])
            reconstructed_count += 1
            continue

        # Verify resolved node is the expected <c> element (or resolve by cell_ref fallback)
        cell_ref = str(loc.get("cell_ref") or "")
        if target_el.tag != S + "c" or (cell_ref and target_el.attrib.get("r") not in {None, cell_ref}):
            fallback_el = None
            if cell_ref:
                for cand in part_root.findall(f".//{S}c"):
                    if cand.attrib.get("r") == cell_ref:
                        fallback_el = cand
                        break
            if fallback_el is None:
                raise CatDomainError(
                    DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
                    f"SpreadsheetML cell locator '{cell_ref}' did not resolve to a valid <c> element.",
                    stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
                )
            target_el = fallback_el

        # Worksheet cell reconstruction
        if target_el.find(S + "f") is not None:
            # Defensive invariant: never overwrite a formula cell even if locator pointed near one
            continue

        cell_type = str(loc.get("cell_type") or target_el.attrib.get("t") or "")
        if cell_type == "s" and sst_root is not None:
            new_si = etree.Element(S + "si")
            plain_out = _build_si_like_children(
                new_si,
                full_tagged=full_tagged,
                tag_registry_raw=tag_reg_raw,
                base_rpr_xml=base_rpr_xml,
            )
            si_xml_key = etree.tostring(new_si, encoding="unicode")
            if si_xml_key in appended_si_by_xml:
                new_idx = appended_si_by_xml[si_xml_key]
            else:
                new_idx = sst_existing_count + len(appended_si_by_xml)
                appended_si_by_xml[si_xml_key] = new_idx
                sst_root.append(new_si)
            v_el = target_el.find(S + "v")
            if v_el is None:
                v_el = etree.SubElement(target_el, S + "v")
            v_el.text = str(new_idx)
            target_el.set("t", "s")
            modified_parts.add("xl/sharedStrings.xml")
            modified_parts.add(nd.part_name)
            modified_worksheets.add(nd.part_name)
            if plain_out.strip():
                expected_snippets.setdefault("xl/sharedStrings.xml", []).append(plain_out.strip()[:32])
        elif cell_type == "str":
            # Non-formula literal string cell (<c t="str"><v>...</v></c>): preserve t="str" in-place
            temp_si = etree.Element(S + "si")
            plain_out = _build_si_like_children(
                temp_si,
                full_tagged=full_tagged,
                tag_registry_raw=tag_reg_raw,
                base_rpr_xml=base_rpr_xml,
            )
            target_el.set("t", "str")
            is_old = target_el.find(S + "is")
            if is_old is not None:
                target_el.remove(is_old)
            v_el = target_el.find(S + "v")
            if v_el is None:
                v_el = etree.SubElement(target_el, S + "v")
            v_el.text = plain_out
            if _needs_preserve_space(plain_out):
                v_el.set(XML + "space", "preserve")
            modified_parts.add(nd.part_name)
            modified_worksheets.add(nd.part_name)
            if plain_out.strip():
                expected_snippets.setdefault(nd.part_name, []).append(plain_out.strip()[:32])
        else:
            # Reconstruct as inlineStr (<is>)
            target_el.set("t", "inlineStr")
            v_old = target_el.find(S + "v")
            if v_old is not None:
                target_el.remove(v_old)
            is_el = target_el.find(S + "is")
            if is_el is None:
                is_el = etree.SubElement(target_el, S + "is")
            plain_out = _build_si_like_children(
                is_el,
                full_tagged=full_tagged,
                tag_registry_raw=tag_reg_raw,
                base_rpr_xml=base_rpr_xml,
            )
            modified_parts.add(nd.part_name)
            modified_worksheets.add(nd.part_name)
            if plain_out.strip():
                expected_snippets.setdefault(nd.part_name, []).append(plain_out.strip()[:32])

        # Synchronize stale <hyperlink display="..."> on this cell if present while keeping r:id untouched
        if cell_ref:
            hl_parent = part_root.find(S + "hyperlinks")
            if hl_parent is not None:
                for hl_el in hl_parent.findall(S + "hyperlink"):
                    if hl_el.attrib.get("ref") == cell_ref and "display" in hl_el.attrib:
                        hl_el.set("display", plain_out)

        reconstructed_count += 1

    # Apply RTL <sheetViews> AFTER all cell index_path resolutions complete on each worksheet
    # so inserting <sheetViews> never shifts <sheetData> sibling indices mid-loop.
    if target_is_rtl:
        for ws_part in sorted(modified_worksheets):
            _apply_rtl_to_worksheet(parsed_parts[ws_part])

    if sst_root is not None and "xl/sharedStrings.xml" in modified_parts:
        total_si = len(sst_root.findall(S + "si"))
        sst_root.set("uniqueCount", str(total_si))
        # Keep `count` equal to total worksheet <c t="s"> references (unchanged by de-aliasing)
        if "count" in sst_root.attrib:
            try:
                old_count = int(sst_root.attrib["count"])
                if old_count <= 0:
                    sst_root.set("count", str(total_si))
            except ValueError:
                sst_root.set("count", str(total_si))

    serialized_modified: dict[str, bytes] = {}
    for pname in modified_parts:
        serialized_modified[pname] = etree.tostring(
            parsed_parts[pname],
            encoding="utf-8",
            xml_declaration=True,
            standalone=True,
        )

    out_buf = io.BytesIO()
    with zipfile.ZipFile(out_buf, "w", compression=zipfile.ZIP_DEFLATED) as zout:
        for info in orig_infos:
            if info.is_dir():
                continue
            zi = copy.copy(info)
            if info.filename in serialized_modified:
                zi.compress_type = zipfile.ZIP_DEFLATED
                zout.writestr(zi, serialized_modified[info.filename])
            else:
                zout.writestr(zi, original_parts[info.filename])

    out_bytes = out_buf.getvalue()
    validation = validate_reconstructed_opc_package(
        package_bytes=out_bytes,
        format_label=".xlsx",
        original_parts=original_parts,
        allowed_modified_parts=modified_parts,
        expected_snippets_by_part=expected_snippets,
        text_element_tags=(S + "t", S + "v"),
        settings=settings,
        placeholders_by_part=placeholders_by_part,
    )

    assert_source_unchanged(source_fingerprint, archive_path, format_label=".xlsx")
    validation["source_sha256_unchanged"] = True

    return DocumentExportSummary(
        output_bytes=out_bytes,
        export_format="xlsx",
        media_type=FORMAT_MEDIA_TYPES["xlsx"],
        canonical_extension=".xlsx",
        modified_parts=sorted(modified_parts),
        reconstructed_nodes=reconstructed_count,
        untouched_parts_count=len(original_parts) - len(modified_parts),
        validation_report=validation,
    )
