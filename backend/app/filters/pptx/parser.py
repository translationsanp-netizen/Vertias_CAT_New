"""Direct PresentationML (.pptx) structural parser and inline-tag extractor.

Implements Report §11.3, §12, §13, and §24.1:
- Discovers slides in presentation deck order via `ppt/presentation.xml` (`<p:sldIdLst>`)
- Traverses shapes (`<p:sp>`), nested group shapes (`<p:grpSp>`), DrawingML tables
  (`<p:graphicFrame>//<a:tbl>`), and linked speaker notes (`ppt/notesSlides/notesSlide*.xml`)
- Strips transient PowerPoint authoring attributes (`dirty`, `smtClean`, `err`, `noProof`)
  to coalesce shattered `<a:r>` runs cleanly
- Preserves inline formatting (`b`, `i`, `u`, `strike`, `<a:hlinkClick>`, colors/sizes) as `<gN>`,
  line breaks (`<a:br>`) as `<xN/>`, and fields (`<a:fld>`) + placeholders as `<phN/>`
"""

from __future__ import annotations

import copy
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
from app.filters.detector import detect_and_validate_pptx
from app.filters.docx.constants import MC, PKG_REL_NS, R
from app.filters.docx.parser import ExtractedNodeData, ParsedDocxResult
from app.security.archive_guard import safe_xml_fromstring
from app.segmentation.srx_segmenter import PROFILE_VERSION_DEFAULT

P_NS = "http://schemas.openxmlformats.org/presentationml/2006/main"
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
P = f"{{{P_NS}}}"
A = f"{{{A_NS}}}"

_TRANSIENT_ARPR_ATTRS = {"dirty", "smtClean", "err", "noProof"}
_NATURAL_NUM_RE = re.compile(r"(\d+)")


def _natural_sort_key(part_name: str) -> list[int | str]:
    return [int(tok) if tok.isdigit() else tok for tok in _NATURAL_NUM_RE.split(part_name)]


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


def _load_rels(zf: zipfile.ZipFile, owner_part: str, settings: Settings) -> list[tuple[str, str, str, str]]:
    """Return `(rel_id, rel_type, target_mode, resolved_or_raw_target)`."""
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
    out: list[tuple[str, str, str, str]] = []
    for rel in rels_root.findall(f"{{{PKG_REL_NS}}}Relationship"):
        rid = rel.attrib.get("Id") or ""
        rtype = rel.attrib.get("Type") or ""
        tmode = (rel.attrib.get("TargetMode") or "Internal").strip()
        target = (rel.attrib.get("Target") or "").strip()
        if not rid or not target:
            continue
        resolved = target if tmode.lower() == "external" else _resolve_rel_target(owner_part, target.split("#")[0])
        out.append((rid, rtype, tmode, resolved))
    return out


def _canonical_arpr_xml(rpr: etree._Element | None) -> str:
    if rpr is None:
        return ""
    cloned = copy.deepcopy(rpr)
    for k in list(cloned.attrib.keys()):
        if k in _TRANSIENT_ARPR_ATTRS:
            del cloned.attrib[k]
    if len(cloned.attrib) == 0 and len(cloned) == 0:
        return ""
    # Distinguish only meaningful visual/link properties (ignore lang-only differences if no other attrs/children)
    if set(cloned.attrib.keys()) <= {"lang", "altLang"} and len(cloned) == 0:
        return ""
    return etree.tostring(cloned, encoding="unicode")


def _full_arpr_blueprint_xml(rpr: etree._Element | None) -> str:
    if rpr is None:
        return ""
    cloned = copy.deepcopy(rpr)
    for k in list(cloned.attrib.keys()):
        if k in _TRANSIENT_ARPR_ATTRS:
            del cloned.attrib[k]
    return etree.tostring(cloned, encoding="unicode")


def _describe_arpr(rpr: etree._Element | None) -> str:
    if rpr is None:
        return "span"
    labels: list[str] = []
    if (rpr.attrib.get("b") or "") in {"1", "true"}:
        labels.append("bold")
    if (rpr.attrib.get("i") or "") in {"1", "true"}:
        labels.append("italic")
    u_val = rpr.attrib.get("u") or ""
    if u_val and u_val != "none":
        labels.append("underline")
    strike = rpr.attrib.get("strike") or ""
    if strike and strike != "noStrike":
        labels.append("strike")
    if rpr.find(A + "hlinkClick") is not None:
        labels.append("link")
    if not labels and rpr.attrib.get("sz"):
        labels.append(f"size:{rpr.attrib['sz']}")
    return "+".join(labels) if labels else "span"


def _extract_ap_tagged(
    ap_el: etree._Element,
) -> tuple[str, dict[str, TagSpec], str | None]:
    """Extract canonical CAT tagged text + TagSpec registry from a DrawingML `<a:p>` element."""
    tag_registry: dict[str, TagSpec] = {}
    g_seq = 1
    x_seq = 1
    ph_seq = 1

    # Step 1: Collect linear sequence of items ('run', 'br', 'fld')
    raw_items: list[tuple[str, Any]] = []
    for child in ap_el:
        if child.tag == A + "r":
            t_el = child.find(A + "t")
            txt = (t_el.text or "") if t_el is not None else ""
            if not txt:
                continue
            rpr = child.find(A + "rPr")
            sig = _canonical_arpr_xml(rpr)
            bp = _full_arpr_blueprint_xml(rpr)
            if raw_items and raw_items[-1][0] == "run" and raw_items[-1][1][0] == sig:
                prev_sig, prev_bp, prev_rpr, prev_txt = raw_items[-1][1]
                raw_items[-1] = ("run", (prev_sig, prev_bp, prev_rpr, prev_txt + txt))
            else:
                raw_items.append(("run", (sig, bp, rpr, txt)))
        elif child.tag == A + "br":
            raw_items.append(("br", etree.tostring(child, encoding="unicode")))
        elif child.tag == A + "fld":
            t_el = child.find(A + "t")
            disp = (t_el.text or "") if t_el is not None else ""
            raw_items.append(("fld", (disp, etree.tostring(child, encoding="unicode"))))

    if not raw_items:
        return "", tag_registry, None

    run_items = [payload for kind, payload in raw_items if kind == "run"]
    distinct_sigs = {payload[0] for payload in run_items}
    base_rpr_xml: str | None = None
    if len(distinct_sigs) == 1 and run_items:
        base_rpr_xml = run_items[0][1] or None

    pieces: list[str] = []
    for kind, payload in raw_items:
        if kind == "run":
            sig, bp_xml, rpr_el, txt = payload
            chunk_tagged, ph_seq = protect_placeholders_in_text(txt, tag_registry, ph_seq)
            if base_rpr_xml is not None or not sig:
                pieces.append(chunk_tagged)
            else:
                code = f"g{g_seq}"
                g_seq += 1
                tag_registry[code] = TagSpec(
                    tag_code=code,
                    kind="open",
                    pair_code=code,
                    display_label=_describe_arpr(rpr_el),
                    native_ref={"pptx_kind": "a_rPr", "rpr_xml": bp_xml or sig},
                )
                pieces.append(f"<{code}>{chunk_tagged}</{code}>")
        elif kind == "br":
            code = f"x{x_seq}"
            x_seq += 1
            tag_registry[code] = TagSpec(
                tag_code=code,
                kind="standalone",
                pair_code=None,
                display_label="br",
                native_ref={"pptx_kind": "a_br", "br_xml": payload},
            )
            pieces.append(f"<{code}/>")
        elif kind == "fld":
            disp, fld_xml = payload
            code = f"ph{ph_seq}"
            ph_seq += 1
            tag_registry[code] = TagSpec(
                tag_code=code,
                kind="placeholder",
                pair_code=None,
                display_label=(disp or "field")[:24],
                native_ref={"pptx_kind": "a_fld", "fld_xml": fld_xml},
                protected_text=disp or "{field}",
            )
            pieces.append(f"<{code}/>")

    return "".join(pieces), tag_registry, base_rpr_xml


def parse_pptx_package(
    archive_path: Path,
    filename: str,
    *,
    source_locale: str,
    segmentation_profile_version: str = PROFILE_VERSION_DEFAULT,
    extraction_options: dict[str, Any] | None = None,
    settings: Settings,
) -> ParsedDocxResult:
    """Parse a validated PowerPoint `.pptx` presentation into ordered structural nodes and segments."""
    opts = extraction_options or {}
    translate_notes = bool(opts.get("translate_notes", True))

    detected = detect_and_validate_pptx(archive_path, filename, settings)
    warnings: list[dict[str, Any]] = list(detected.package_warnings)

    nodes: list[ExtractedNodeData] = []
    node_order = 0
    global_seg_ordinal = 0

    with zipfile.ZipFile(archive_path, "r") as zf:
        entry_set = set(detected.entry_names)

        pres_root = safe_xml_fromstring(
            zf.read("ppt/presentation.xml"),
            "ppt/presentation.xml",
            max_bytes=settings.max_single_xml_bytes,
            max_depth=settings.max_xml_depth,
        )
        pres_rels = {
            rid: resolved
            for rid, _rtype, tmode, resolved in _load_rels(zf, "ppt/presentation.xml", settings)
            if tmode.lower() != "external"
        }

        slide_parts: list[str] = []
        sld_id_lst = pres_root.find(P + "sldIdLst")
        if sld_id_lst is not None:
            for sld_id_el in sld_id_lst.findall(P + "sldId"):
                rid = sld_id_el.attrib.get(R + "id") or ""
                spart = pres_rels.get(rid, "")
                if spart and spart in entry_set and spart not in slide_parts:
                    slide_parts.append(spart)

        if not slide_parts:
            slide_parts = sorted(
                [n for n in entry_set if n.startswith("ppt/slides/slide") and n.endswith(".xml")],
                key=_natural_sort_key,
            )

        visited_notes: set[str] = set()

        def _extract_txbody_paragraphs(
            *,
            part_root: etree._Element,
            tx_body: etree._Element,
            part_name: str,
            story_kind: str,
            path_prefix: str,
            crumb_prefix: str,
            heading_level: int | None = None,
            table_meta: dict[str, Any] | None = None,
        ) -> None:
            nonlocal node_order, global_seg_ordinal
            for p_idx, ap_el in enumerate(tx_body.findall(A + "p")):
                tagged_str, tag_reg, base_rpr_xml = _extract_ap_tagged(ap_el)
                if not tagged_str.strip():
                    continue

                ppr = ap_el.find(A + "pPr")
                is_bullet = False
                if ppr is not None:
                    if (
                        ppr.find(A + "buChar") is not None
                        or ppr.find(A + "buAutoNum") is not None
                        or (ppr.attrib.get("lvl") not in {None, "0"})
                    ):
                        is_bullet = True

                leading_ws = tagged_str[: len(tagged_str) - len(tagged_str.lstrip())]
                trailing_ws = tagged_str[len(tagged_str.rstrip()) :]
                core_tagged = tagged_str.strip()
                structural_path = f"{path_prefix}/p[{p_idx}]"
                segs, glue_plan, global_seg_ordinal = build_segments_for_tagged_block(
                    tagged_block_text=core_tagged,
                    tag_registry=tag_reg,
                    part_name=part_name,
                    structural_path=structural_path,
                    source_locale=source_locale,
                    segmentation_profile_version=segmentation_profile_version,
                    starting_global_ordinal=global_seg_ordinal,
                    segment_sentences=True,
                )
                if not segs:
                    continue

                loc: dict[str, Any] = {
                    "kind": "pptx_ap",
                    "index_path": _dom_index_path(part_root, ap_el),
                    "base_rpr_xml": base_rpr_xml,
                    "leading_ws": leading_ws,
                    "trailing_ws": trailing_ws,
                    "glue_plan": glue_plan,
                    "tag_registry": serialize_tag_registry(tag_reg),
                    "is_list_item": is_bullet,
                }
                if heading_level is not None:
                    loc["p_style"] = f"Heading{heading_level}"
                if table_meta:
                    loc.update(table_meta)

                node_order += 1
                nodes.append(
                    ExtractedNodeData(
                        order_index=node_order,
                        node_type="table_cell" if table_meta else ("heading" if heading_level else "paragraph"),
                        story_kind=story_kind,
                        part_name=part_name,
                        structural_path=structural_path,
                        breadcrumb=f"{crumb_prefix} · ¶{p_idx + 1}",
                        locator_json=loc,
                        translatable=True,
                        segments=segs,
                    )
                )

        def _iter_effective_shape_children(container: etree._Element) -> list[etree._Element]:
            """Unwrap `<mc:AlternateContent>` selecting `<mc:Choice>` (skipping `<mc:Fallback>` duplicates)."""
            effective: list[etree._Element] = []
            for ch in container:
                if ch.tag == MC + "AlternateContent":
                    choice = ch.find(MC + "Choice")
                    branch = choice if choice is not None else ch.find(MC + "Fallback")
                    if branch is not None:
                        effective.extend(_iter_effective_shape_children(branch))
                else:
                    effective.append(ch)
            return effective

        def _walk_shape_tree(
            *,
            part_root: etree._Element,
            sp_tree: etree._Element,
            part_name: str,
            story_kind: str,
            path_prefix: str,
            crumb_prefix: str,
            is_notes_part: bool = False,
        ) -> None:
            sp_i = 0
            grp_i = 0
            gf_i = 0
            for child in _iter_effective_shape_children(sp_tree):
                if child.tag == P + "sp":
                    nv_sp_pr = child.find(P + "nvSpPr")
                    shape_name = f"Shape {sp_i + 1}"
                    ph_type = ""
                    if nv_sp_pr is not None:
                        c_nv_pr = nv_sp_pr.find(P + "cNvPr")
                        if c_nv_pr is not None and c_nv_pr.attrib.get("name"):
                            shape_name = c_nv_pr.attrib["name"]
                        nv_pr = nv_sp_pr.find(P + "nvPr")
                        if nv_pr is not None:
                            ph_el = nv_pr.find(P + "ph")
                            if ph_el is not None:
                                ph_type = (ph_el.attrib.get("type") or "body").strip()

                    # Never extract auto slide numbers or slide image placeholders
                    if ph_type in {"sldNum", "sldImg", "dt", "ftr", "hdr"} and is_notes_part:
                        sp_i += 1
                        continue
                    if ph_type == "sldNum":
                        sp_i += 1
                        continue

                    tx_body = child.find(P + "txBody")
                    if tx_body is not None:
                        h_lvl: int | None = None
                        if ph_type in {"title", "ctrTitle"}:
                            h_lvl = 1
                        elif ph_type == "subTitle":
                            h_lvl = 2
                        _extract_txbody_paragraphs(
                            part_root=part_root,
                            tx_body=tx_body,
                            part_name=part_name,
                            story_kind=story_kind,
                            path_prefix=f"{path_prefix}/sp[{sp_i}]",
                            crumb_prefix=f"{crumb_prefix} · {shape_name}",
                            heading_level=h_lvl,
                        )
                    sp_i += 1

                elif child.tag == P + "grpSp":
                    _walk_shape_tree(
                        part_root=part_root,
                        sp_tree=child,
                        part_name=part_name,
                        story_kind=story_kind,
                        path_prefix=f"{path_prefix}/grpSp[{grp_i}]",
                        crumb_prefix=f"{crumb_prefix} · Group {grp_i + 1}",
                        is_notes_part=is_notes_part,
                    )
                    grp_i += 1

                elif child.tag == P + "graphicFrame":
                    tbl_el = child.find(f".//{A}tbl")
                    if tbl_el is not None:
                        for r_i, tr_el in enumerate(tbl_el.findall(A + "tr")):
                            for c_i, tc_el in enumerate(tr_el.findall(A + "tc")):
                                # Skip spanned continuation cells in DrawingML tables
                                if (tc_el.attrib.get("hMerge") or "") in {"1", "true"} or (
                                    tc_el.attrib.get("vMerge") or ""
                                ) in {"1", "true"}:
                                    continue
                                tx_body = tc_el.find(A + "txBody")
                                if tx_body is None:
                                    continue
                                grid_span = 1
                                try:
                                    grid_span = int(tc_el.attrib.get("gridSpan") or "1")
                                except ValueError:
                                    grid_span = 1
                                tbl_meta = {
                                    "in_table": True,
                                    "table_index": gf_i,
                                    "row_index": r_i,
                                    "cell_index": c_i,
                                    "grid_span": grid_span,
                                }
                                _extract_txbody_paragraphs(
                                    part_root=part_root,
                                    tx_body=tx_body,
                                    part_name=part_name,
                                    story_kind=story_kind,
                                    path_prefix=f"{path_prefix}/graphicFrame[{gf_i}]/tbl/tr[{r_i}]/tc[{c_i}]",
                                    crumb_prefix=f"{crumb_prefix} · Table {gf_i + 1} (R{r_i + 1},C{c_i + 1})",
                                    table_meta=tbl_meta,
                                )
                    gf_i += 1

        for slide_idx, slide_part in enumerate(slide_parts, 1):
            sld_root = safe_xml_fromstring(
                zf.read(slide_part),
                slide_part,
                max_bytes=settings.max_single_xml_bytes,
                max_depth=settings.max_xml_depth,
            )
            sp_tree = sld_root.find(f"{P}cSld/{P}spTree")
            if sp_tree is not None:
                _walk_shape_tree(
                    part_root=sld_root,
                    sp_tree=sp_tree,
                    part_name=slide_part,
                    story_kind="slide",
                    path_prefix="cSld/spTree",
                    crumb_prefix=f"Slide {slide_idx}",
                )

            if translate_notes:
                for _rid, rtype, tmode, resolved_part in _load_rels(zf, slide_part, settings):
                    if tmode.lower() == "external":
                        continue
                    if (
                        resolved_part in entry_set
                        and resolved_part not in visited_notes
                        and ("notesslide" in rtype.lower() or resolved_part.startswith("ppt/notesSlides/"))
                    ):
                        visited_notes.add(resolved_part)
                        notes_root = safe_xml_fromstring(
                            zf.read(resolved_part),
                            resolved_part,
                            max_bytes=settings.max_single_xml_bytes,
                            max_depth=settings.max_xml_depth,
                        )
                        notes_tree = notes_root.find(f"{P}cSld/{P}spTree")
                        if notes_tree is not None:
                            _walk_shape_tree(
                                part_root=notes_root,
                                sp_tree=notes_tree,
                                part_name=resolved_part,
                                story_kind="notes",
                                path_prefix="cSld/spTree",
                                crumb_prefix=f"Slide {slide_idx} Speaker Notes",
                                is_notes_part=True,
                            )

    return finalize_parsed_document(
        detected=detected,
        nodes=nodes,
        warnings=warnings,
    )
