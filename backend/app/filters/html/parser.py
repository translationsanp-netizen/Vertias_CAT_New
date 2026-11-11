"""Hardened HTML5 / XHTML structural parser, attribute extractor, and inline-tag mapper.

Implements Report §11.4, §12, §13, and §24.1:
- Preserves full HTML5 documents (`<!DOCTYPE html><html>...`) AND fragments (`<div>...</div>`)
- Never extracts `<script>`, `<style>`, `<svg>`, `<math>`, `<template>`, `<pre>`, or comments
- Respects HTML5 `translate="no"` and `class="notranslate"` on both blocks (skipped) and
  inline spans/code (protected as atomic `<phN/>` placeholders)
- Extracts `<head><title>`, `<meta name="description|keywords" / property="og:*">`, and
  translatable attributes (`alt`, `title`, `placeholder`, `aria-label`)
- Preserves inline tags (`<a>`, `<strong>`, `<em>`, `<span>`, `<code>`, `<br>`, `<img>`) with
  full attribute blueprints (`href`, `class`, `id`, `target`, `data-*`)
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from lxml import etree
from lxml import html as lhtml

from app.config import Settings
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.domain.tags import TagSpec
from app.filters.base import (
    build_segments_for_tagged_block,
    finalize_parsed_document,
    protect_placeholders_in_text,
    serialize_tag_registry,
)
from app.filters.detector import detect_and_validate_document
from app.filters.docx.parser import ExtractedNodeData, ParsedDocxResult
from app.security.archive_guard import validate_utf8_text_document_safety
from app.segmentation.srx_segmenter import PROFILE_VERSION_DEFAULT

NON_TRANSLATABLE_HTML_TAGS = {
    "script",
    "style",
    "noscript",
    "svg",
    "math",
    "template",
    "canvas",
    "iframe",
    "object",
    "audio",
    "video",
    "pre",
}

VOID_INLINE_HTML_TAGS = {
    "br",
    "hr",
    "img",
    "wbr",
    "input",
    "source",
    "track",
    "embed",
}

PAIRED_INLINE_HTML_TAGS = {
    "a",
    "abbr",
    "b",
    "bdi",
    "bdo",
    "cite",
    "code",
    "data",
    "del",
    "dfn",
    "em",
    "i",
    "ins",
    "kbd",
    "label",
    "mark",
    "q",
    "s",
    "samp",
    "small",
    "span",
    "strong",
    "sub",
    "sup",
    "time",
    "u",
    "var",
}

BLOCK_PROSE_HTML_TAGS = {
    "p",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "li",
    "dt",
    "dd",
    "td",
    "th",
    "caption",
    "figcaption",
    "blockquote",
    "summary",
    "button",
    "option",
    "legend",
}

TRANSLATABLE_HTML_ATTRS = ("alt", "title", "placeholder", "aria-label")
TRANSLATABLE_META_NAMES = {
    "description",
    "keywords",
    "og:title",
    "og:description",
    "twitter:title",
    "twitter:description",
}

_DOCTYPE_PREFIX_RE = re.compile(r"^\s*(<!DOCTYPE[^>]*>)\s*", re.IGNORECASE)
_HAS_HTML_ROOT_RE = re.compile(r"<\s*html(?:\s|>)", re.IGNORECASE)
_WS_COLLAPSE_RE = re.compile(r"\s+")


def _is_notranslate_element(el: etree._Element) -> bool:
    tr_attr = (el.attrib.get("translate") or "").strip().lower()
    if tr_attr == "no":
        return True
    classes = set((el.attrib.get("class") or "").split())
    return "notranslate" in classes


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


def _verify_html_depth(root: etree._Element, filename: str, max_depth: int) -> None:
    stack: list[tuple[etree._Element, int]] = [(root, 1)]
    while stack:
        elem, depth = stack.pop()
        if depth > max_depth:
            raise CatDomainError(
                DiagnosticErrorCode.XML_DEPTH_EXCEEDED,
                f"HTML document '{filename}' exceeds maximum DOM nesting depth ({max_depth}).",
                stage=ProcessingStage.XML_PARSE,
                diagnostics={"filename": filename, "max_depth": max_depth},
            )
        for child in elem:
            stack.append((child, depth + 1))


def parse_html_root_from_text(text: str, filename: str, max_depth: int) -> tuple[etree._Element, bool, str]:
    """Parse HTML5 text into a deterministic DOM root; returns `(root, is_full_doc, doctype_decl)`."""
    m_doc = _DOCTYPE_PREFIX_RE.match(text)
    doctype_decl = m_doc.group(1) if m_doc else ""
    is_full_doc = bool(_HAS_HTML_ROOT_RE.search(text))

    try:
        if is_full_doc:
            root = lhtml.document_fromstring(text)
        else:
            root = lhtml.fragment_fromstring(text, create_parent="div")
            root.set("data-veritas-fragment-root", "1")
    except (etree.ParserError, etree.XMLSyntaxError, ValueError) as exc:
        raise CatDomainError(
            DiagnosticErrorCode.HTML_MALFORMED,
            f"Malformed HTML document '{filename}': {exc}",
            stage=ProcessingStage.XML_PARSE,
            diagnostics={"filename": filename},
        ) from exc

    _verify_html_depth(root, filename, max_depth)
    return root, is_full_doc, doctype_decl


def _has_block_descendant(el: etree._Element) -> bool:
    for child in el:
        if not isinstance(child.tag, str):
            continue
        ctag = child.tag.lower()
        if ctag in NON_TRANSLATABLE_HTML_TAGS:
            return True
        if ctag not in PAIRED_INLINE_HTML_TAGS and ctag not in VOID_INLINE_HTML_TAGS:
            return True
        if _has_block_descendant(child):
            return True
    return False


def parse_html_document(
    file_path: Path,
    filename: str,
    *,
    source_locale: str,
    segmentation_profile_version: str = PROFILE_VERSION_DEFAULT,
    extraction_options: dict[str, Any] | None = None,
    settings: Settings,
) -> ParsedDocxResult:
    """Parse an HTML5/XHTML file into ordered structural nodes, inline tags, and attribute segments."""
    opts = extraction_options or {}
    extract_attributes = bool(opts.get("extract_attributes", True))

    detected = detect_and_validate_document(file_path, filename, settings)
    text, had_bom, _raw = validate_utf8_text_document_safety(
        file_path,
        filename,
        settings,
        check_html_dtd=True,
    )
    root, is_full_doc, doctype_decl = parse_html_root_from_text(
        text,
        filename,
        settings.max_xml_depth,
    )

    nodes: list[ExtractedNodeData] = []
    warnings: list[dict[str, Any]] = []
    node_order = 0
    global_seg_ordinal = 0
    inline_uid_counter = 0

    doc_meta = {
        "is_full_doc": is_full_doc,
        "doctype_decl": doctype_decl,
        "had_bom": had_bom,
    }

    def _emit_attribute_node(
        el: etree._Element,
        attr_name: str,
        struct_prefix: str,
        crumb_prefix: str,
        *,
        inline_uid: str | None = None,
        owner_block_path: str | None = None,
    ) -> None:
        nonlocal node_order, global_seg_ordinal
        val = (el.attrib.get(attr_name) or "").strip()
        if not val:
            return
        tag_reg: dict[str, TagSpec] = {}
        tagged_attr, _ = protect_placeholders_in_text(val, tag_reg, 1)
        attr_struct_path = f"{struct_prefix}/@{attr_name}"
        segs, glue_plan, global_seg_ordinal = build_segments_for_tagged_block(
            tagged_block_text=tagged_attr,
            tag_registry=tag_reg,
            part_name=filename,
            structural_path=attr_struct_path,
            source_locale=source_locale,
            segmentation_profile_version=segmentation_profile_version,
            starting_global_ordinal=global_seg_ordinal,
            segment_sentences=False,
        )
        if not segs:
            return
        node_order += 1
        nodes.append(
            ExtractedNodeData(
                order_index=node_order,
                node_type="attribute",
                story_kind="metadata" if el.tag.lower() == "meta" else "attributes",
                part_name=filename,
                structural_path=attr_struct_path,
                breadcrumb=f"{crumb_prefix} @{attr_name}",
                locator_json={
                    "kind": "html_attr",
                    "attr_name": attr_name,
                    "index_path": _dom_index_path(root, el),
                    "inline_uid": inline_uid,
                    "owner_block_path": owner_block_path,
                    "glue_plan": glue_plan,
                    "tag_registry": serialize_tag_registry(tag_reg),
                    **doc_meta,
                },
                translatable=True,
                segments=segs,
            )
        )

    def _extract_inline_block(
        block_el: etree._Element,
        struct_path: str,
        crumb: str,
        *,
        story_kind: str = "body",
        table_meta: dict[str, Any] | None = None,
    ) -> None:
        nonlocal node_order, global_seg_ordinal, inline_uid_counter
        tag_reg: dict[str, TagSpec] = {}
        g_seq = 1
        x_seq = 1
        ph_seq = 1
        pending_inline_attrs: list[tuple[etree._Element, str, str, str, str]] = []

        def _serialize_children(parent: etree._Element, cur_path: str) -> str:
            nonlocal g_seq, x_seq, ph_seq, inline_uid_counter
            buf: list[str] = []
            if parent.text:
                chunk, ph_seq = protect_placeholders_in_text(parent.text, tag_reg, ph_seq)
                buf.append(chunk)

            c_idx = 0
            for child in parent:
                if not isinstance(child.tag, str):
                    # Preserve HTML comment inside mixed prose as standalone tag
                    raw_comm = etree.tostring(child, encoding="unicode", with_tail=False)
                    code = f"x{x_seq}"
                    x_seq += 1
                    tag_reg[code] = TagSpec(
                        tag_code=code,
                        kind="standalone",
                        pair_code=None,
                        display_label="comment",
                        native_ref={"html_kind": "raw_comment", "raw_html": raw_comm},
                    )
                    buf.append(f"<{code}/>")
                    if child.tail:
                        tchunk, ph_seq = protect_placeholders_in_text(child.tail, tag_reg, ph_seq)
                        buf.append(tchunk)
                    continue

                ctag = child.tag.lower()
                child_path = f"{cur_path}/{ctag}[{c_idx}]"
                c_idx += 1

                if _is_notranslate_element(child) or ctag in NON_TRANSLATABLE_HTML_TAGS:
                    raw_el = lhtml.tostring(child, encoding="unicode", with_tail=False)
                    disp = (child.text_content() or ctag).strip()[:24]
                    code = f"ph{ph_seq}"
                    ph_seq += 1
                    tag_reg[code] = TagSpec(
                        tag_code=code,
                        kind="placeholder",
                        pair_code=None,
                        display_label=disp or ctag,
                        native_ref={"html_kind": "protected_el", "raw_html": raw_el},
                        protected_text=disp or f"<{ctag}>",
                    )
                    buf.append(f"<{code}/>")
                elif ctag in VOID_INLINE_HTML_TAGS:
                    inline_uid_counter += 1
                    uid = f"u{inline_uid_counter}"
                    code = f"x{x_seq}"
                    x_seq += 1
                    tag_reg[code] = TagSpec(
                        tag_code=code,
                        kind="standalone",
                        pair_code=None,
                        display_label=ctag,
                        native_ref={
                            "html_kind": "void",
                            "tag": ctag,
                            "attrib": dict(child.attrib),
                            "inline_uid": uid,
                        },
                    )
                    buf.append(f"<{code}/>")
                    if extract_attributes:
                        for aname in TRANSLATABLE_HTML_ATTRS:
                            if child.attrib.get(aname, "").strip():
                                pending_inline_attrs.append(
                                    (child, aname, child_path, f"{crumb} > <{ctag}>", uid)
                                )
                else:
                    inline_uid_counter += 1
                    uid = f"u{inline_uid_counter}"
                    code = f"g{g_seq}"
                    g_seq += 1
                    inner_str = _serialize_children(child, child_path)
                    label = ctag
                    if ctag == "a" and child.attrib.get("href"):
                        label = "link"
                    elif ctag in {"strong", "b"}:
                        label = "bold"
                    elif ctag in {"em", "i"}:
                        label = "italic"
                    tag_reg[code] = TagSpec(
                        tag_code=code,
                        kind="open",
                        pair_code=code,
                        display_label=label,
                        native_ref={
                            "html_kind": "paired",
                            "tag": ctag,
                            "attrib": dict(child.attrib),
                            "inline_uid": uid,
                        },
                    )
                    buf.append(f"<{code}>{inner_str}</{code}>")
                    if extract_attributes:
                        for aname in TRANSLATABLE_HTML_ATTRS:
                            if child.attrib.get(aname, "").strip():
                                pending_inline_attrs.append(
                                    (child, aname, child_path, f"{crumb} > <{ctag}>", uid)
                                )

                if child.tail:
                    tchunk, ph_seq = protect_placeholders_in_text(child.tail, tag_reg, ph_seq)
                    buf.append(tchunk)

            return "".join(buf)

        # Also extract translatable attributes directly on the block element itself
        if extract_attributes:
            for aname in TRANSLATABLE_HTML_ATTRS:
                if block_el.attrib.get(aname, "").strip():
                    _emit_attribute_node(block_el, aname, struct_path, crumb)

        raw_tagged = _serialize_children(block_el, struct_path)
        # Normalize multi-newline HTML indentation gently while keeping leading/trailing spaces deterministic
        leading_ws = raw_tagged[: len(raw_tagged) - len(raw_tagged.lstrip())]
        trailing_ws = raw_tagged[len(raw_tagged.rstrip()) :] if raw_tagged.strip() else ""
        core_tagged = _WS_COLLAPSE_RE.sub(" ", raw_tagged.strip()) if raw_tagged.strip() else ""

        if core_tagged:
            segs, glue_plan, global_seg_ordinal = build_segments_for_tagged_block(
                tagged_block_text=core_tagged,
                tag_registry=tag_reg,
                part_name=filename,
                structural_path=struct_path,
                source_locale=source_locale,
                segmentation_profile_version=segmentation_profile_version,
                starting_global_ordinal=global_seg_ordinal,
                segment_sentences=(block_el.tag.lower() != "title"),
            )
            if segs:
                btag = block_el.tag.lower()
                loc: dict[str, Any] = {
                    "kind": "html_block",
                    "tag": btag,
                    "index_path": _dom_index_path(root, block_el),
                    "leading_ws": leading_ws,
                    "trailing_ws": trailing_ws,
                    "glue_plan": glue_plan,
                    "tag_registry": serialize_tag_registry(tag_reg),
                    **doc_meta,
                }
                if btag in {"h1", "h2", "h3", "h4", "h5", "h6"}:
                    loc["p_style"] = f"Heading{btag[1]}"
                elif btag == "li":
                    loc["is_list_item"] = True
                if table_meta:
                    loc.update(table_meta)

                node_order += 1
                nodes.append(
                    ExtractedNodeData(
                        order_index=node_order,
                        node_type="heading" if btag.startswith("h") and len(btag) == 2 else btag,
                        story_kind=story_kind,
                        part_name=filename,
                        structural_path=struct_path,
                        breadcrumb=crumb,
                        locator_json=loc,
                        translatable=True,
                        segments=segs,
                    )
                )

        # Emit any inline element attributes (e.g. <img alt="..."> inside <p>) AFTER parent block
        for child_el, aname, cpath, ccrumb, uid in pending_inline_attrs:
            _emit_attribute_node(
                child_el,
                aname,
                cpath,
                ccrumb,
                inline_uid=uid,
                owner_block_path=struct_path,
            )

    def _walk_dom(
        container: etree._Element,
        path_prefix: str,
        crumb_prefix: str,
        *,
        table_idx_ref: list[int],
    ) -> None:
        counts: dict[str, int] = {}
        for child in container:
            if not isinstance(child.tag, str):
                continue
            ctag = child.tag.lower()
            idx = counts.get(ctag, 0)
            counts[ctag] = idx + 1
            c_path = f"{path_prefix}/{ctag}[{idx}]"
            id_hint = f"#{child.attrib['id']}" if child.attrib.get("id") else ""
            c_crumb = f"{crumb_prefix} > <{ctag}{id_hint}>"

            if _is_notranslate_element(child):
                warnings.append(
                    {
                        "code": "SKIPPED_NOTRANSLATE_ELEMENT",
                        "part_name": filename,
                        "message": f"Skipped HTML element '{c_path}' marked translate='no' / .notranslate.",
                    }
                )
                continue

            if ctag in NON_TRANSLATABLE_HTML_TAGS:
                continue

            if ctag == "head":
                _walk_dom(child, c_path, "Head", table_idx_ref=table_idx_ref)
                continue

            if ctag == "title":
                _extract_inline_block(child, c_path, "Head > <title>", story_kind="metadata")
                continue

            if ctag == "meta":
                mname = (child.attrib.get("name") or child.attrib.get("property") or "").strip().lower()
                if extract_attributes and mname in TRANSLATABLE_META_NAMES and child.attrib.get("content", "").strip():
                    _emit_attribute_node(child, "content", c_path, f"Head > meta[{mname}]")
                continue

            if ctag == "table":
                cur_tbl = table_idx_ref[0]
                table_idx_ref[0] += 1
                cap = child.find("caption")
                if cap is not None and not _is_notranslate_element(cap):
                    _extract_inline_block(cap, f"{c_path}/caption[0]", f"{c_crumb} > Caption")
                rows = child.xpath("./tr | ./thead/tr | ./tbody/tr | ./tfoot/tr")
                for r_i, tr_el in enumerate(rows):
                    if _is_notranslate_element(tr_el):
                        continue
                    cells = [c for c in tr_el if isinstance(c.tag, str) and c.tag.lower() in {"td", "th"}]
                    for c_i, cell_el in enumerate(cells):
                        if _is_notranslate_element(cell_el):
                            continue
                        cell_path = f"{c_path}/tr[{r_i}]/{cell_el.tag.lower()}[{c_i}]"
                        cell_crumb = f"Table {cur_tbl + 1} (R{r_i + 1},C{c_i + 1})"
                        tmeta = {
                            "in_table": True,
                            "table_index": cur_tbl,
                            "row_index": r_i,
                            "cell_index": c_i,
                            "grid_span": int(cell_el.attrib.get("colspan") or 1)
                            if (cell_el.attrib.get("colspan") or "1").isdigit()
                            else 1,
                        }
                        if _has_block_descendant(cell_el):
                            _walk_dom(cell_el, cell_path, cell_crumb, table_idx_ref=table_idx_ref)
                        else:
                            _extract_inline_block(cell_el, cell_path, cell_crumb, table_meta=tmeta)
                continue

            if ctag in VOID_INLINE_HTML_TAGS:
                if extract_attributes:
                    for aname in TRANSLATABLE_HTML_ATTRS:
                        if child.attrib.get(aname, "").strip():
                            _emit_attribute_node(child, aname, c_path, c_crumb)
                continue

            if ctag in BLOCK_PROSE_HTML_TAGS and not _has_block_descendant(child):
                _extract_inline_block(child, c_path, c_crumb)
                continue

            # Generic container (div, section, article, header, footer, main, form, ul, ol, etc.)
            if extract_attributes:
                for aname in TRANSLATABLE_HTML_ATTRS:
                    if child.attrib.get(aname, "").strip():
                        _emit_attribute_node(child, aname, c_path, c_crumb)

            if not _has_block_descendant(child):
                # Leaf div/span/header with direct inline content
                if (child.text and child.text.strip()) or len(child) > 0:
                    _extract_inline_block(child, c_path, c_crumb)
            else:
                # Mixed container: check if direct non-whitespace text exists alongside block children
                has_direct_prose = bool((child.text or "").strip()) or any(
                    (isinstance(sub.tag, str) and sub.tag.lower() in PAIRED_INLINE_HTML_TAGS)
                    or bool((sub.tail or "").strip())
                    for sub in child
                )
                if has_direct_prose and not any(
                    isinstance(sub.tag, str) and sub.tag.lower() in BLOCK_PROSE_HTML_TAGS for sub in child
                ):
                    _extract_inline_block(child, c_path, c_crumb)
                else:
                    _walk_dom(child, c_path, c_crumb, table_idx_ref=table_idx_ref)

    start_label = "Document" if is_full_doc else "Fragment"
    _walk_dom(root, "html" if is_full_doc else "fragment", start_label, table_idx_ref=[0])

    return finalize_parsed_document(
        detected=detected,
        nodes=nodes,
        warnings=warnings,
    )
