"""Direct SpreadsheetML (.xlsx) structural parser and inline-tag extractor.

Implements Report §11.2, §12, §13, and §24.1:
- Discovers worksheets in workbook tab order via `xl/workbook.xml` + `xl/_rels/workbook.xml.rels`
- Extracts shared-string (`t="s"`) and inline-string (`t="inlineStr"`) cells, plus worksheet comments
- NEVER extracts or mutates formula cells (`<f>`), numeric/boolean/error cells, or styles/calcChain
- Preserves rich-text cell formatting runs (`<r><rPr>...</rPr><t>...</t></r>`) as paired `<gN>` tags
- Protects interpolation placeholders (`{{var}}`, `{0}`, `%s`) as `<phN/>` tags
- Emits structured warnings for hidden worksheets and embedded charts
"""

from __future__ import annotations

import posixpath
import re
import zipfile
from pathlib import Path
from typing import Any

from lxml import etree

from app.config import Settings
from app.domain.tags import TagSpec
from app.filters.base import (
    build_segments_for_tagged_block,
    finalize_parsed_document,
    protect_placeholders_in_text,
    serialize_tag_registry,
)
from app.filters.detector import detect_and_validate_xlsx
from app.filters.docx.constants import PKG_REL_NS, R
from app.filters.docx.parser import ExtractedNodeData, ParsedDocxResult
from app.security.archive_guard import safe_xml_fromstring
from app.segmentation.srx_segmenter import PROFILE_VERSION_DEFAULT

S_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
S = f"{{{S_NS}}}"

_CELL_REF_RE = re.compile(r"^([A-Za-z]+)(\d+)$")
_PURE_NUMERIC_LIKE_RE = re.compile(r"^[\s\d.,:;+\-*/=%$€£¥؋()#]+$")


def _resolve_rel_target(owner_part: str, target_href: str) -> str:
    if target_href.startswith("/"):
        return posixpath.normpath(target_href.lstrip("/"))
    owner_dir = posixpath.dirname(owner_part)
    return posixpath.normpath(posixpath.join(owner_dir, target_href) if owner_dir else target_href)


def _dom_index_path(root: etree._Element, target: etree._Element) -> list[int]:
    indices: list[int] = []
    cur: etree._Element | None = target
    while cur is not None and cur is not root:
        parent = cur.getparent()
        if parent is None:
            break
        indices.append(parent.index(cur))
        cur = parent
    indices.reverse()
    return indices


def _parse_cell_coords(cell_ref: str, fallback_row: int, fallback_col: int) -> tuple[int, int]:
    m = _CELL_REF_RE.match(cell_ref.strip())
    if not m:
        return fallback_row, fallback_col
    col_letters, row_digits = m.group(1).upper(), m.group(2)
    col_idx = 0
    for ch in col_letters:
        col_idx = col_idx * 26 + (ord(ch) - ord("A") + 1)
    return max(0, int(row_digits) - 1), max(0, col_idx - 1)


def _canonical_xlsx_rpr_xml(rpr: etree._Element | None) -> str:
    if rpr is None or len(rpr) == 0:
        return ""
    return etree.tostring(rpr, encoding="unicode")


def _describe_xlsx_rpr(rpr: etree._Element | None) -> str:
    if rpr is None:
        return "span"
    labels: list[str] = []

    def _flag(name: str) -> bool:
        el = rpr.find(S + name)
        if el is None:
            return False
        val = (el.attrib.get("val") or "true").strip().lower()
        return val not in {"0", "false", "none"}

    if _flag("b"):
        labels.append("bold")
    if _flag("i"):
        labels.append("italic")
    if _flag("u"):
        labels.append("underline")
    if _flag("strike"):
        labels.append("strike")
    color = rpr.find(S + "color")
    if color is not None and color.attrib.get("rgb"):
        labels.append(f"color:#{color.attrib['rgb'][-6:]}")
    return "+".join(labels) if labels else "span"


def _extract_rich_si_tagged(
    si_el: etree._Element,
) -> tuple[str, dict[str, TagSpec], str | None]:
    """Convert a SpreadsheetML `<si>`, `<is>`, or comment `<text>` element into canonical CAT tagged text."""
    tag_registry: dict[str, TagSpec] = {}
    g_seq = 1
    ph_seq = 1

    direct_t = si_el.find(S + "t")
    runs = si_el.findall(S + "r")

    if not runs:
        raw_text = (direct_t.text or "") if direct_t is not None else ""
        tagged, _ = protect_placeholders_in_text(raw_text, tag_registry, ph_seq)
        return tagged, tag_registry, None

    # Coalesce adjacent <r> elements sharing identical <rPr> XML
    coalesced: list[tuple[str, etree._Element | None, str]] = []
    for r_el in runs:
        t_el = r_el.find(S + "t")
        txt = (t_el.text or "") if t_el is not None else ""
        if not txt:
            continue
        rpr = r_el.find(S + "rPr")
        rpr_xml = _canonical_xlsx_rpr_xml(rpr)
        if coalesced and coalesced[-1][0] == rpr_xml:
            prev_xml, prev_rpr, prev_txt = coalesced[-1]
            coalesced[-1] = (prev_xml, prev_rpr, prev_txt + txt)
        else:
            coalesced.append((rpr_xml, rpr, txt))

    if not coalesced:
        return "", tag_registry, None

    # If the entire cell has only one uniform run style, store it as base_rpr_xml so translator sees zero tag clutter!
    if len(coalesced) == 1:
        only_xml, _, only_txt = coalesced[0]
        tagged, _ = protect_placeholders_in_text(only_txt, tag_registry, ph_seq)
        return tagged, tag_registry, (only_xml or None)

    pieces: list[str] = []
    for rpr_xml, rpr_el, txt in coalesced:
        chunk_tagged, ph_seq = protect_placeholders_in_text(txt, tag_registry, ph_seq)
        if rpr_xml:
            code = f"g{g_seq}"
            g_seq += 1
            tag_registry[code] = TagSpec(
                tag_code=code,
                kind="open",
                pair_code=code,
                display_label=_describe_xlsx_rpr(rpr_el),
                native_ref={"xlsx_kind": "rPr", "rpr_xml": rpr_xml},
            )
            pieces.append(f"<{code}>{chunk_tagged}</{code}>")
        else:
            pieces.append(chunk_tagged)

    return "".join(pieces), tag_registry, None


def _load_rels_map(zf: zipfile.ZipFile, owner_part: str, settings: Settings) -> list[tuple[str, str, str]]:
    """Return `(rel_id, rel_type, resolved_part_path)` for internal relationships of `owner_part`."""
    p = Path(owner_part)
    rels_part = (p.parent / "_rels" / f"{p.name}.rels").as_posix()
    if rels_part not in zf.namelist():
        return []
    rels_root = safe_xml_fromstring(
        zf.read(rels_part),
        rels_part,
        max_bytes=settings.max_single_xml_bytes,
        max_depth=settings.max_xml_depth,
    )
    out: list[tuple[str, str, str]] = []
    for rel in rels_root.findall(f"{{{PKG_REL_NS}}}Relationship"):
        tmode = (rel.attrib.get("TargetMode") or "Internal").strip().lower()
        target = (rel.attrib.get("Target") or "").strip()
        rid = rel.attrib.get("Id") or ""
        rtype = rel.attrib.get("Type") or ""
        if tmode == "external" or not target or not rid:
            continue
        out.append((rid, rtype, _resolve_rel_target(owner_part, target.split("#")[0])))
    return out


def parse_xlsx_package(
    archive_path: Path,
    filename: str,
    *,
    source_locale: str,
    segmentation_profile_version: str = PROFILE_VERSION_DEFAULT,
    extraction_options: dict[str, Any] | None = None,
    settings: Settings,
) -> ParsedDocxResult:
    """Parse a validated Excel `.xlsx` workbook into ordered structural nodes and segments."""
    opts = extraction_options or {}
    include_hidden_sheets = bool(opts.get("include_hidden_sheets", False))
    translate_comments = bool(opts.get("translate_comments", True))
    segment_cells = bool(opts.get("segment_sentences", True))

    detected = detect_and_validate_xlsx(archive_path, filename, settings)
    warnings: list[dict[str, Any]] = list(detected.package_warnings)

    nodes: list[ExtractedNodeData] = []
    node_order = 0
    global_seg_ordinal = 0

    with zipfile.ZipFile(archive_path, "r") as zf:
        entry_set = set(detected.entry_names)
        visited_comment_parts: set[str] = set()

        # Load sharedStrings table if present
        sst_items: list[etree._Element] = []
        if "xl/sharedStrings.xml" in entry_set:
            sst_root = safe_xml_fromstring(
                zf.read("xl/sharedStrings.xml"),
                "xl/sharedStrings.xml",
                max_bytes=settings.max_single_xml_bytes,
                max_depth=settings.max_xml_depth,
            )
            sst_items = sst_root.findall(S + "si")

        wb_root = safe_xml_fromstring(
            zf.read("xl/workbook.xml"),
            "xl/workbook.xml",
            max_bytes=settings.max_single_xml_bytes,
            max_depth=settings.max_xml_depth,
        )
        wb_rels = {rid: target for rid, _rtype, target in _load_rels_map(zf, "xl/workbook.xml", settings)}

        sheets_parent = wb_root.find(S + "sheets")
        sheet_els = sheets_parent.findall(S + "sheet") if sheets_parent is not None else wb_root.findall(f".//{S}sheet")

        for sheet_idx, sh_el in enumerate(sheet_els):
            sheet_name = sh_el.attrib.get("name") or f"Sheet{sheet_idx + 1}"
            state = (sh_el.attrib.get("state") or "visible").strip().lower()
            rid = sh_el.attrib.get(R + "id") or sh_el.attrib.get("id") or ""
            sheet_part = wb_rels.get(rid, "")
            if not sheet_part or sheet_part not in entry_set:
                continue

            if state in {"hidden", "veryhidden"} and not include_hidden_sheets:
                warnings.append(
                    {
                        "code": "SKIPPED_HIDDEN_WORKSHEET",
                        "part_name": sheet_part,
                        "message": f"Hidden worksheet '{sheet_name}' ({sheet_part}) was preserved untouched.",
                    }
                )
                continue

            sh_root = safe_xml_fromstring(
                zf.read(sheet_part),
                sheet_part,
                max_bytes=settings.max_single_xml_bytes,
                max_depth=settings.max_xml_depth,
            )

            sheet_data = sh_root.find(S + "sheetData")
            if sheet_data is not None:
                for r_i, row_el in enumerate(sheet_data.findall(S + "row")):
                    for c_i, c_el in enumerate(row_el.findall(S + "c")):
                        # Rule 1: NEVER extract or modify formula cells (<f>)
                        if c_el.find(S + "f") is not None:
                            continue

                        cell_type = (c_el.attrib.get("t") or "").strip()
                        cell_ref = c_el.attrib.get("r") or f"R{r_i + 1}C{c_i + 1}"
                        tagged_str = ""
                        tag_reg: dict[str, TagSpec] = {}
                        base_rpr_xml: str | None = None

                        if cell_type == "s":
                            v_el = c_el.find(S + "v")
                            if v_el is None or v_el.text is None:
                                continue
                            try:
                                si_idx = int(v_el.text.strip())
                            except ValueError:
                                continue
                            if si_idx < 0 or si_idx >= len(sst_items):
                                continue
                            tagged_str, tag_reg, base_rpr_xml = _extract_rich_si_tagged(sst_items[si_idx])
                        elif cell_type == "inlineStr":
                            is_el = c_el.find(S + "is")
                            if is_el is None:
                                continue
                            tagged_str, tag_reg, base_rpr_xml = _extract_rich_si_tagged(is_el)
                        elif cell_type == "str":
                            v_el = c_el.find(S + "v")
                            if v_el is None or not v_el.text:
                                continue
                            tagged_str, _ = protect_placeholders_in_text(v_el.text, tag_reg, 1)
                        else:
                            continue

                        if not tagged_str.strip():
                            continue
                        if not tag_reg and _PURE_NUMERIC_LIKE_RE.match(tagged_str):
                            continue

                        leading_ws = tagged_str[: len(tagged_str) - len(tagged_str.lstrip())]
                        trailing_ws = tagged_str[len(tagged_str.rstrip()) :]
                        core_tagged = tagged_str.strip()
                        structural_path = f"sheet[{sheet_idx}]/cell[{cell_ref}]"

                        segs, glue_plan, global_seg_ordinal = build_segments_for_tagged_block(
                            tagged_block_text=core_tagged,
                            tag_registry=tag_reg,
                            part_name=sheet_part,
                            structural_path=structural_path,
                            source_locale=source_locale,
                            segmentation_profile_version=segmentation_profile_version,
                            starting_global_ordinal=global_seg_ordinal,
                            segment_sentences=segment_cells,
                        )
                        if not segs:
                            continue

                        row_coord, col_coord = _parse_cell_coords(cell_ref, r_i, c_i)
                        node_order += 1
                        nodes.append(
                            ExtractedNodeData(
                                order_index=node_order,
                                node_type="cell",
                                story_kind="worksheet",
                                part_name=sheet_part,
                                structural_path=structural_path,
                                breadcrumb=f"{sheet_name} · Cell {cell_ref}",
                                locator_json={
                                    "kind": "xlsx_cell",
                                    "sheet_name": sheet_name,
                                    "sheet_index": sheet_idx,
                                    "cell_ref": cell_ref,
                                    "cell_type": cell_type,
                                    "index_path": _dom_index_path(sh_root, c_el),
                                    "base_rpr_xml": base_rpr_xml,
                                    "leading_ws": leading_ws,
                                    "trailing_ws": trailing_ws,
                                    "glue_plan": glue_plan,
                                    "tag_registry": serialize_tag_registry(tag_reg),
                                    "in_table": True,
                                    "table_index": sheet_idx,
                                    "row_index": row_coord,
                                    "cell_index": col_coord,
                                    "grid_span": 1,
                                },
                                translatable=True,
                                segments=segs,
                            )
                        )

            # Extract worksheet comments if present and enabled
            if translate_comments:
                for _rid, rtype, target_part in _load_rels_map(zf, sheet_part, settings):
                    if (
                        target_part in entry_set
                        and target_part not in visited_comment_parts
                        and ("comments" in rtype.lower() or target_part.startswith("xl/comments"))
                    ):
                        visited_comment_parts.add(target_part)
                        comm_root = safe_xml_fromstring(
                            zf.read(target_part),
                            target_part,
                            max_bytes=settings.max_single_xml_bytes,
                            max_depth=settings.max_xml_depth,
                        )
                        comm_list = comm_root.find(S + "commentList")
                        if comm_list is None:
                            continue
                        for comm_i, comm_el in enumerate(comm_list.findall(S + "comment")):
                            txt_el = comm_el.find(S + "text")
                            if txt_el is None:
                                continue
                            cref = comm_el.attrib.get("ref") or f"#{comm_i + 1}"
                            tagged_c, tag_reg_c, base_rpr_c = _extract_rich_si_tagged(txt_el)
                            if not tagged_c.strip():
                                continue
                            leading_ws_c = tagged_c[: len(tagged_c) - len(tagged_c.lstrip())]
                            trailing_ws_c = tagged_c[len(tagged_c.rstrip()) :]
                            core_tagged_c = tagged_c.strip()
                            c_path = f"commentList/comment[{cref}]"
                            segs_c, glue_c, global_seg_ordinal = build_segments_for_tagged_block(
                                tagged_block_text=core_tagged_c,
                                tag_registry=tag_reg_c,
                                part_name=target_part,
                                structural_path=c_path,
                                source_locale=source_locale,
                                segmentation_profile_version=segmentation_profile_version,
                                starting_global_ordinal=global_seg_ordinal,
                                segment_sentences=segment_cells,
                            )
                            if not segs_c:
                                continue
                            node_order += 1
                            nodes.append(
                                ExtractedNodeData(
                                    order_index=node_order,
                                    node_type="comment",
                                    story_kind="comment",
                                    part_name=target_part,
                                    structural_path=c_path,
                                    breadcrumb=f"{sheet_name} · Comment {cref}",
                                    locator_json={
                                        "kind": "xlsx_comment",
                                        "sheet_name": sheet_name,
                                        "comment_ref": cref,
                                        "index_path": _dom_index_path(comm_root, txt_el),
                                        "base_rpr_xml": base_rpr_c,
                                        "leading_ws": leading_ws_c,
                                        "trailing_ws": trailing_ws_c,
                                        "glue_plan": glue_c,
                                        "tag_registry": serialize_tag_registry(tag_reg_c),
                                    },
                                    translatable=True,
                                    segments=segs_c,
                                )
                            )

    return finalize_parsed_document(
        detected=detected,
        nodes=nodes,
        warnings=warnings,
    )
