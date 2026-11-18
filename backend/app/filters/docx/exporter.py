"""Deterministic OOXML (.docx) reconstructor preserving untouched parts byte-for-byte.

Implements Report §1.2, §1.3, §9.2–9.5, §22.1, and §29.11:
- Leaves untouched package entries 100% byte-for-byte identical (including zero-change no-op export!)
- Reconstructs only <w:p> elements that contain at least one translated segment
- Processes inner textbox <w:p> nodes before ancestor <w:p> nodes so live <w:drawing>
  subtrees preserve translated textbox text AND media/anchors simultaneously
- Restores exact <w:rPr> blueprints, <w:hyperlink r:id="..."> wrappers, <w:br/>, <w:tab/>,
  footnote/endnote references, protected <w:instrText> fields, bookmarks/comment ranges,
  and sets xml:space="preserve" accurately
- Sets RTL paragraph/run directionality (<w:bidi/> / <w:rtl/>) when target locale is RTL
"""

from __future__ import annotations

import copy
import io
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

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
from app.filters.docx.constants import W, XML
from app.filters.docx.validator import validate_reconstructed_docx
from app.filters.office_evidence import (
    assert_source_unchanged,
    capture_source_fingerprint,
    collect_placeholder_texts,
    merge_placeholder_counts,
)
from app.security.archive_guard import safe_xml_fromstring

# Canonical ECMA-376 Part 1 child element sequences for Word desktop schema validity
_PPR_SUCCESSORS_AFTER_BIDI = {
    W + name
    for name in (
        "adjustRightInd",
        "snapToGrid",
        "spacing",
        "ind",
        "contextualSpacing",
        "mirrorIndents",
        "suppressOverlap",
        "jc",
        "textDirection",
        "textAlignment",
        "textboxTightWrap",
        "outlineLvl",
        "divId",
        "cnfStyle",
        "rPr",
        "sectPr",
        "pPrChange",
    )
}

_RPR_TAG_ORDER = [
    W + name
    for name in (
        "rStyle",
        "rFonts",
        "b",
        "bCs",
        "i",
        "iCs",
        "caps",
        "smallCaps",
        "strike",
        "dstrike",
        "outline",
        "shadow",
        "emboss",
        "imprint",
        "noProof",
        "snapToGrid",
        "vanish",
        "webHidden",
        "color",
        "spacing",
        "w",
        "kern",
        "position",
        "sz",
        "szCs",
        "highlight",
        "u",
        "effect",
        "bdr",
        "shd",
        "fitText",
        "vertAlign",
        "rtl",
        "cs",
        "em",
        "lang",
        "eastAsianLayout",
        "specVanish",
        "oMath",
        "rPrChange",
    )
]
_RPR_INDEX_MAP = {tag: idx for idx, tag in enumerate(_RPR_TAG_ORDER)}

_TBLPR_SUCCESSORS_AFTER_BIDIVISUAL = {
    W + name
    for name in (
        "tblStyleRowBandSize",
        "tblStyleColBandSize",
        "tblW",
        "jc",
        "tblCellSpacing",
        "tblInd",
        "tblBorders",
        "shd",
        "tblLayout",
        "tblCellMar",
        "tblLook",
        "tblCaption",
        "tblDescription",
        "tblPrChange",
    )
}


def _insert_in_rpr_sequence(rpr: etree._Element, new_child: etree._Element) -> None:
    target_rank = _RPR_INDEX_MAP.get(new_child.tag, len(_RPR_TAG_ORDER))
    for idx, existing in enumerate(rpr):
        existing_rank = _RPR_INDEX_MAP.get(existing.tag, len(_RPR_TAG_ORDER))
        if existing_rank > target_rank:
            rpr.insert(idx, new_child)
            return
    rpr.append(new_child)


def _is_on_off_enabled(el: etree._Element | None) -> bool:
    if el is None:
        return False
    val = (el.attrib.get(W + "val") or el.attrib.get("val") or "true").strip().lower()
    return val not in {"0", "false", "off", "none"}


@dataclass(frozen=True)
class NodeExportInput:
    node_id: str
    part_name: str
    structural_path: str
    locator_json: dict[str, Any]
    segments: list[tuple[int, int, str, str]]  # (ordinal_in_node, revision_no, source_text, target_text)
    # Parallel per-segment status (e.g. XLIFF state mapping); None for exporters
    # that do not need workflow state.
    statuses: list[str] | None = None


@dataclass(frozen=True)
class DocxExportSummary:
    docx_bytes: bytes
    modified_parts: list[str]
    reconstructed_paragraphs: int
    untouched_parts_count: int
    validation_report: dict[str, Any]


def _resolve_by_dom_index_path(root: etree._Element, index_path: list[int]) -> etree._Element:
    cur = root
    for idx in index_path:
        if idx < 0 or idx >= len(cur):
            raise CatDomainError(
                DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
                f"DOM locator index {idx} out of range while reconstructing element.",
                stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
            )
        cur = cur[idx]
    return cur


def _needs_preserve_space(text: str) -> bool:
    return bool(text) and (text[0].isspace() or text[-1].isspace() or "  " in text)


def _build_rpr_element(rpr_xml: str, rtl_target: bool) -> etree._Element | None:
    if not rpr_xml and not rtl_target:
        return None
    if rpr_xml:
        rpr = etree.fromstring(rpr_xml)
    else:
        rpr = etree.Element(W + "rPr")
    if rtl_target:
        # Mirror non-CS bold/italic/font-size into Complex Script equivalents (<w:bCs/>, <w:iCs/>, <w:szCs/>)
        # so Microsoft Word desktop renders formatting on Arabic/Dari/Pashto/Urdu runs accurately.
        if _is_on_off_enabled(rpr.find(W + "b")) and rpr.find(W + "bCs") is None:
            _insert_in_rpr_sequence(rpr, etree.Element(W + "bCs"))
        if _is_on_off_enabled(rpr.find(W + "i")) and rpr.find(W + "iCs") is None:
            _insert_in_rpr_sequence(rpr, etree.Element(W + "iCs"))
        sz_el = rpr.find(W + "sz")
        if sz_el is not None and rpr.find(W + "szCs") is None:
            sz_val = sz_el.attrib.get(W + "val") or sz_el.attrib.get("val")
            if sz_val:
                sz_cs = etree.Element(W + "szCs")
                sz_cs.set(W + "val", sz_val)
                _insert_in_rpr_sequence(rpr, sz_cs)
        if rpr.find(W + "rtl") is None:
            _insert_in_rpr_sequence(rpr, etree.Element(W + "rtl"))
        rpr[:] = sorted(list(rpr), key=lambda ch: _RPR_INDEX_MAP.get(ch.tag, len(_RPR_TAG_ORDER)))
    return rpr


def _make_text_run(text: str, rpr_xml: str, rtl_target: bool) -> etree._Element:
    run = etree.Element(W + "r")
    rpr = _build_rpr_element(rpr_xml, rtl_target)
    if rpr is not None and len(rpr) > 0:
        run.append(rpr)
    t_el = etree.SubElement(run, W + "t")
    if _needs_preserve_space(text):
        t_el.set(XML + "space", "preserve")
    t_el.text = text
    return run


def _make_inline_xml_run(element_xml: str, rpr_xml: str, rtl_target: bool) -> etree._Element:
    run = etree.Element(W + "r")
    rpr = _build_rpr_element(rpr_xml, rtl_target)
    if rpr is not None and len(rpr) > 0:
        run.append(rpr)
    child_el = etree.fromstring(element_xml)
    run.append(child_el)
    return run


def _wrap_if_hyperlink(
    elements: list[etree._Element],
    hyperlink_attrs: dict[str, str] | None,
) -> list[etree._Element]:
    if not hyperlink_attrs:
        return elements
    hl = etree.Element(W + "hyperlink")
    for k, v in hyperlink_attrs.items():
        hl.set(k, v)
    for el in elements:
        hl.append(el)
    return [hl]


def _render_ast_to_ooxml_elements(
    ast_nodes: list[AstNode],
    *,
    para_tag_registry: dict[str, dict[str, Any]],
    orig_p_children: list[etree._Element],
    active_rpr_xml: str,
    active_hyperlink_attrs: dict[str, str] | None,
    rtl_target: bool,
) -> list[etree._Element]:
    """Recursively convert segment AST into WordprocessingML <w:r> / <w:hyperlink> / live slot elements."""
    emitted: list[etree._Element] = []

    for node in ast_nodes:
        if isinstance(node, AstTextNode):
            if not node.text:
                continue
            run = _make_text_run(node.text, active_rpr_xml, rtl_target)
            emitted.extend(_wrap_if_hyperlink([run], active_hyperlink_attrs))

        elif isinstance(node, AstStandaloneNode):
            spec = para_tag_registry.get(node.tag_code)
            if spec is None:
                raise CatDomainError(
                    DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
                    f"Tag '{node.tag_code}' is missing from paragraph blueprint registry.",
                    stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
                )
            nref = spec.get("native_ref") or {}
            slot_kind = nref.get("slot_kind")

            if slot_kind == "placeholder":
                ptext = spec.get("protected_text") or nref.get("protected_text") or ""
                if ptext:
                    run = _make_text_run(ptext, active_rpr_xml, rtl_target)
                    emitted.extend(_wrap_if_hyperlink([run], active_hyperlink_attrs))

            elif slot_kind == "inline_xml_in_run":
                el_xml = nref["element_xml"]
                rpr_use = nref.get("rpr_xml") or active_rpr_xml
                hl_use = active_hyperlink_attrs or nref.get("hyperlink_attrs")
                run = _make_inline_xml_run(el_xml, rpr_use, rtl_target)
                emitted.extend(_wrap_if_hyperlink([run], hl_use))

            elif slot_kind == "live_p_children":
                for c_idx in nref.get("child_indices", []):
                    emitted.append(copy.deepcopy(orig_p_children[c_idx]))

            else:
                raise CatDomainError(
                    DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
                    f"Unsupported standalone slot_kind '{slot_kind}' for tag '{node.tag_code}'.",
                    stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
                )

        elif isinstance(node, AstPairNode):
            spec = para_tag_registry.get(node.tag_code)
            if spec is None:
                raise CatDomainError(
                    DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
                    f"Paired tag '{node.tag_code}' is missing from paragraph blueprint registry.",
                    stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
                )
            nref = spec.get("native_ref") or {}
            span_rpr = nref.get("rpr_xml") if nref.get("rpr_xml") is not None else active_rpr_xml
            if not span_rpr:
                span_rpr = active_rpr_xml
            span_hl = nref.get("hyperlink_attrs") or active_hyperlink_attrs

            if span_hl and not active_hyperlink_attrs:
                # Render children inside a single <w:hyperlink> element so multi-piece links aren't fragmented
                inner_els = _render_ast_to_ooxml_elements(
                    node.children,
                    para_tag_registry=para_tag_registry,
                    orig_p_children=orig_p_children,
                    active_rpr_xml=span_rpr,
                    active_hyperlink_attrs=None,
                    rtl_target=rtl_target,
                )
                emitted.extend(_wrap_if_hyperlink(inner_els, span_hl))
            else:
                inner_els = _render_ast_to_ooxml_elements(
                    node.children,
                    para_tag_registry=para_tag_registry,
                    orig_p_children=orig_p_children,
                    active_rpr_xml=span_rpr,
                    active_hyperlink_attrs=span_hl,
                    rtl_target=rtl_target,
                )
                emitted.extend(inner_els)

    return emitted


def _ensure_paragraph_rtl(ppr: etree._Element) -> None:
    had_bidi = ppr.find(W + "bidi") is not None
    if not had_bidi:
        bidi_el = etree.Element(W + "bidi")
        inserted = False
        for idx, child in enumerate(ppr):
            if child.tag in _PPR_SUCCESSORS_AFTER_BIDI:
                ppr.insert(idx, bidi_el)
                inserted = True
                break
        if not inserted:
            ppr.append(bidi_el)

        # If an LTR paragraph had explicit physical <w:jc w:val="left"/>, adapt it to "right"
        # so Word desktop does not pin the RTL paragraph against the left margin.
        jc_el = ppr.find(W + "jc")
        if jc_el is not None:
            jc_val = (jc_el.attrib.get(W + "val") or jc_el.attrib.get("val") or "").strip().lower()
            if jc_val == "left":
                jc_el.set(W + "val", "right")
                if "val" in jc_el.attrib:
                    del jc_el.attrib["val"]


def _ensure_ancestor_tables_rtl(p_el: etree._Element) -> None:
    for anc in p_el.iterancestors(W + "tbl"):
        tbl_pr = anc.find(W + "tblPr")
        if tbl_pr is None:
            tbl_pr = etree.Element(W + "tblPr")
            anc.insert(0, tbl_pr)
        if tbl_pr.find(W + "bidiVisual") is None:
            bv = etree.Element(W + "bidiVisual")
            inserted = False
            for idx, child in enumerate(tbl_pr):
                if child.tag in _TBLPR_SUCCESSORS_AFTER_BIDIVISUAL:
                    tbl_pr.insert(idx, bv)
                    inserted = True
                    break
            if not inserted:
                tbl_pr.append(bv)


def _collect_ast_text_snippets(ast_nodes: list[AstNode], out: list[str]) -> None:
    for item in ast_nodes:
        if isinstance(item, AstTextNode) and item.text.strip():
            out.append(item.text.strip()[:40])
        elif isinstance(item, AstPairNode):
            _collect_ast_text_snippets(item.children, out)


def reconstruct_docx_package(
    source_docx_path: Path,
    nodes_for_export: list[NodeExportInput],
    *,
    target_locale: str,
    settings: Settings,
) -> DocxExportSummary:
    """Rebuild a translated .docx package deterministically and validate it thoroughly."""
    rtl_target = is_rtl_locale(target_locale)
    # Fingerprint the pinned source so the export can attest it was never modified in place.
    source_fingerprint = capture_source_fingerprint(source_docx_path)

    # Group nodes by part_name, filtering to parts that actually contain >=1 edited segment
    nodes_by_part: dict[str, list[NodeExportInput]] = {}
    expected_plain_snippets_by_part: dict[str, list[str]] = {}
    # {part: {placeholder text: expected occurrences}} — counts, not membership, so a slot that
    # appears twice must survive twice.
    placeholders_by_part: dict[str, dict[str, int]] = {}

    for nd in nodes_for_export:
        ordered_segs = sorted(nd.segments, key=lambda x: x[0])
        has_translation = any(rev_no > 0 and tgt.strip() for _, rev_no, _, tgt in ordered_segs)
        if has_translation:
            nodes_by_part.setdefault(nd.part_name, []).append(nd)

    modified_parts: set[str] = set()
    reconstructed_paragraphs = 0
    untouched_parts_count = 0
    original_bytes_by_part: dict[str, bytes] = {}

    out_buf = io.BytesIO()
    with zipfile.ZipFile(source_docx_path, "r") as zf_in:
        for info in zf_in.infolist():
            if not info.is_dir():
                original_bytes_by_part[info.filename] = zf_in.read(info.filename)

        with zipfile.ZipFile(out_buf, "w", compression=zipfile.ZIP_DEFLATED) as zf_out:
            for info in zf_in.infolist():
                part_name = info.filename
                if info.is_dir():
                    continue
                orig_data = original_bytes_by_part[part_name]

                if part_name not in nodes_by_part:
                    # Copy untouched entry byte-for-byte
                    out_info = zipfile.ZipInfo(filename=part_name, date_time=info.date_time)
                    out_info.compress_type = info.compress_type
                    out_info.external_attr = info.external_attr
                    zf_out.writestr(out_info, orig_data)
                    untouched_parts_count += 1
                    continue

                root = safe_xml_fromstring(
                    orig_data,
                    part_name,
                    max_bytes=settings.max_single_xml_bytes,
                    max_depth=settings.max_xml_depth,
                )

                # Process deeper DOM nodes (nested textboxes) BEFORE outer ancestor paragraphs!
                # Resolve live <w:p> pointers up front before any RTL <w:tblPr> insertion can shift
                # sibling child indices inside tables that originally lacked <w:tblPr>.
                part_nodes = sorted(
                    nodes_by_part[part_name],
                    key=lambda n: len(n.locator_json.get("dom_index_path", [])),
                    reverse=True,
                )
                resolved_part_nodes = [
                    (nd, _resolve_by_dom_index_path(root, nd.locator_json["dom_index_path"]))
                    for nd in part_nodes
                ]

                for nd, p_el in resolved_part_nodes:
                    ordered_segs = sorted(nd.segments, key=lambda x: x[0])
                    glues: list[str] = nd.locator_json.get("inter_segment_glues") or [""] * len(ordered_segs)
                    para_registry: dict[str, dict[str, Any]] = nd.locator_json.get("paragraph_tag_registry") or {}
                    # Record the placeholders this paragraph protects so the validator can prove
                    # every occurrence survived reconstruction instead of assuming it.
                    merge_placeholder_counts(
                        placeholders_by_part.setdefault(part_name, {}),
                        collect_placeholder_texts(para_registry),
                    )
                    blueprint: dict[str, Any] = nd.locator_json.get("paragraph_blueprint") or {}
                    base_rpr_xml: str = blueprint.get("base_rpr_xml") or ""

                    combined_parts: list[str] = []
                    for idx_s, (_, rev_no, src_txt, tgt_txt) in enumerate(ordered_segs):
                        chosen = tgt_txt if (rev_no > 0 and tgt_txt.strip()) else src_txt
                        combined_parts.append(chosen)
                        glue = glues[idx_s] if idx_s < len(glues) else ""
                        if glue and idx_s + 1 < len(ordered_segs):
                            combined_parts.append(glue)

                    combined_tagged = "".join(combined_parts)
                    ast, tag_issues = parse_tagged_text_to_ast(combined_tagged)
                    if ast is None or tag_issues:
                        detail = "; ".join(iss.message for iss in tag_issues)
                        raise CatDomainError(
                            DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
                            f"Cannot reconstruct '{nd.structural_path}' due to invalid inline tag structure: {detail}",
                            stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
                            diagnostics={"node_id": nd.node_id, "structural_path": nd.structural_path},
                        )

                    orig_children = list(p_el)

                    new_children: list[etree._Element] = []
                    if blueprint.get("has_ppr") and orig_children and orig_children[0].tag == W + "pPr":
                        ppr_copy = copy.deepcopy(orig_children[0])
                        if rtl_target:
                            _ensure_paragraph_rtl(ppr_copy)
                        new_children.append(ppr_copy)
                    elif rtl_target:
                        ppr_new = etree.Element(W + "pPr")
                        _ensure_paragraph_rtl(ppr_new)
                        new_children.append(ppr_new)

                    for pre_idx in blueprint.get("prefix_anchor_indices", []):
                        if 0 <= pre_idx < len(orig_children):
                            new_children.append(copy.deepcopy(orig_children[pre_idx]))

                    rebuilt_content = _render_ast_to_ooxml_elements(
                        ast,
                        para_tag_registry=para_registry,
                        orig_p_children=orig_children,
                        active_rpr_xml=base_rpr_xml,
                        active_hyperlink_attrs=None,
                        rtl_target=rtl_target,
                    )
                    new_children.extend(rebuilt_content)

                    for suf_idx in blueprint.get("suffix_anchor_indices", []):
                        if 0 <= suf_idx < len(orig_children):
                            new_children.append(copy.deepcopy(orig_children[suf_idx]))

                    p_el[:] = new_children
                    if rtl_target:
                        _ensure_ancestor_tables_rtl(p_el)
                    reconstructed_paragraphs += 1

                    # Record expected text snippet for post-export verification (including nested <gN> spans)
                    _collect_ast_text_snippets(
                        ast,
                        expected_plain_snippets_by_part.setdefault(part_name, []),
                    )

                    # Mirror into VML mc:Fallback textbox paragraph if present
                    fb_path = nd.locator_json.get("fallback_dom_index_path")
                    if fb_path:
                        try:
                            fb_p = _resolve_by_dom_index_path(root, fb_path)
                            fb_orig = list(fb_p)
                            fb_new: list[etree._Element] = []
                            if fb_orig and fb_orig[0].tag == W + "pPr":
                                fb_ppr = copy.deepcopy(fb_orig[0])
                                if rtl_target:
                                    _ensure_paragraph_rtl(fb_ppr)
                                fb_new.append(fb_ppr)
                            for el in rebuilt_content:
                                fb_new.append(copy.deepcopy(el))
                            fb_p[:] = fb_new
                        except Exception:
                            pass

                serialized_xml = etree.tostring(
                    root,
                    encoding="UTF-8",
                    xml_declaration=True,
                    standalone=True,
                )
                out_info = zipfile.ZipInfo(filename=part_name, date_time=info.date_time)
                out_info.compress_type = zipfile.ZIP_DEFLATED
                out_info.external_attr = info.external_attr
                zf_out.writestr(out_info, serialized_xml)
                modified_parts.add(part_name)

    docx_bytes = out_buf.getvalue()
    validation_report = validate_reconstructed_docx(
        docx_bytes=docx_bytes,
        original_parts=original_bytes_by_part,
        allowed_modified_parts=modified_parts,
        expected_snippets_by_part=expected_plain_snippets_by_part,
        settings=settings,
        placeholders_by_part=placeholders_by_part,
    )
    # Verify the source artifact *after* reconstruction, so the checked window is the whole
    # export. Raises rather than recording a False: a mutated source invalidates every other
    # claim in this report.
    assert_source_unchanged(source_fingerprint, source_docx_path, format_label=".docx")
    validation_report["source_sha256_unchanged"] = True

    return DocxExportSummary(
        docx_bytes=docx_bytes,
        modified_parts=sorted(modified_parts),
        reconstructed_paragraphs=reconstructed_paragraphs,
        untouched_parts_count=untouched_parts_count,
        validation_report=validation_report,
    )
