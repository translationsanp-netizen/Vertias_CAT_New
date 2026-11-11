"""Lossless HTML5 / XHTML reconstructor preserving markup, attributes, scripts/styles & RTL.

Guarantees:
1. Zero-change export returns original `.html` bytes 100% byte-for-byte identical.
2. Preserves `<script>`, `<style>`, `translate="no"` elements, CSS classes, IDs, `href`/`src`
   URLs, and `data-*` attributes intact.
3. Reconstructs block elements first and applies translated inline/element attributes (`alt`,
   `title`, `placeholder`, `aria-label`, `<meta content>`) second via `inline_uid` / DOM locator
   so inline `<img>`/`<a>` tags inside translated paragraphs retain both translated prose AND
   translated attributes.
4. Sets `dir="rtl"` and `lang="{target_locale}"` on `<html>` (or top-level reconstructed blocks
   in fragments) when target locale is RTL (`fa-AF`, `ps-AF`, `ar`).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from lxml import etree
from lxml import html as lhtml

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
from app.filters.html.parser import parse_html_root_from_text
from app.security.archive_guard import UTF8_BOM, validate_utf8_text_document_safety


def _resolve_by_index_path(root: etree._Element, index_path: list[int]) -> etree._Element:
    cur = root
    for idx in index_path:
        if idx < 0 or idx >= len(cur):
            raise CatDomainError(
                DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
                f"HTML DOM locator index {idx} out of range.",
                stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
            )
        cur = cur[idx]
    return cur


def _append_text_to_parent(parent: etree._Element, text_chunk: str) -> None:
    if not text_chunk:
        return
    if len(parent) == 0:
        parent.text = (parent.text or "") + text_chunk
    else:
        last = parent[-1]
        last.tail = (last.tail or "") + text_chunk


def _reconstruct_node_string(node: NodeExportInput) -> str:
    loc = node.locator_json or {}
    glue_map = {
        int(item["ordinal_in_node"]): str(item.get("following_glue") or "")
        for item in (loc.get("glue_plan") or [])
    }
    pieces: list[str] = []
    for ord_in_node, rev_no, src_tagged, tgt_tagged in sorted(node.segments, key=lambda x: x[0]):
        chosen = tgt_tagged if (rev_no > 0 and bool(tgt_tagged.strip())) else src_tagged
        pieces.append(chosen)
        pieces.append(glue_map.get(ord_in_node, ""))
    return "".join(pieces)


def _populate_html_block_from_ast(
    target_el: etree._Element,
    *,
    full_tagged: str,
    leading_ws: str,
    trailing_ws: str,
    tag_registry_raw: dict[str, dict[str, Any]],
    uid_element_index: dict[str, etree._Element],
) -> str:
    ast_nodes, issues = parse_tagged_text_to_ast(full_tagged)
    if issues or ast_nodes is None:
        raise CatDomainError(
            DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
            f"Invalid inline tag syntax while reconstructing HTML element: {issues[0].message if issues else 'AST error'}",
            stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
        )

    preserved_tail = target_el.tail
    for child in list(target_el):
        target_el.remove(child)
    target_el.text = None
    target_el.tail = preserved_tail

    plain_chunks: list[str] = []
    if leading_ws:
        _append_text_to_parent(target_el, leading_ws)

    def _walk(items: list[AstNode], container: etree._Element) -> None:
        for item in items:
            if isinstance(item, AstTextNode):
                _append_text_to_parent(container, item.text)
                plain_chunks.append(item.text)
            elif isinstance(item, AstStandaloneNode):
                meta = tag_registry_raw.get(item.tag_code) or {}
                nref = meta.get("native_ref") or {}
                hkind = nref.get("html_kind")
                if hkind == "void":
                    vtag = str(nref.get("tag") or "br")
                    vel = etree.SubElement(container, vtag)
                    for ak, av in (nref.get("attrib") or {}).items():
                        vel.set(str(ak), str(av))
                    uid = nref.get("inline_uid")
                    if uid:
                        uid_element_index[str(uid)] = vel
                elif hkind in {"protected_el", "raw_comment"} and nref.get("raw_html"):
                    raw_html = str(nref["raw_html"])
                    frag = lhtml.fragment_fromstring(raw_html, create_parent="span")
                    for sub in list(frag):
                        frag.remove(sub)
                        container.append(sub)
                    if frag.text:
                        _append_text_to_parent(container, frag.text)
                    prot_txt = str(meta.get("protected_text") or "")
                    if prot_txt:
                        plain_chunks.append(prot_txt)
                else:
                    prot = str(meta.get("protected_text") or "")
                    _append_text_to_parent(container, prot)
                    plain_chunks.append(prot)
            elif isinstance(item, AstPairNode):
                meta = tag_registry_raw.get(item.tag_code) or {}
                nref = meta.get("native_ref") or {}
                ptag = str(nref.get("tag") or "span")
                pel = etree.SubElement(container, ptag)
                for ak, av in (nref.get("attrib") or {}).items():
                    pel.set(str(ak), str(av))
                uid = nref.get("inline_uid")
                if uid:
                    uid_element_index[str(uid)] = pel
                _walk(item.children, pel)

    _walk(ast_nodes, target_el)

    if trailing_ws:
        _append_text_to_parent(target_el, trailing_ws)

    return "".join(plain_chunks)


def reconstruct_html_document(
    file_path: Path,
    export_nodes: list[NodeExportInput],
    *,
    filename: str,
    target_locale: str,
    settings: Settings,
) -> DocumentExportSummary:
    """Reconstruct a translated HTML5/XHTML document and validate its DOM integrity."""
    text, had_bom, raw_bytes = validate_utf8_text_document_safety(
        file_path,
        filename,
        settings,
        check_html_dtd=True,
    )

    ext = Path(filename).suffix.lower()
    canonical_ext = ".htm" if ext == ".htm" else ".html"

    translated_nodes = [nd for nd in export_nodes if has_any_translated_segment(nd)]
    if not translated_nodes:
        return DocumentExportSummary(
            output_bytes=raw_bytes,
            export_format="html",
            media_type=FORMAT_MEDIA_TYPES["html"],
            canonical_extension=canonical_ext,
            modified_parts=[],
            reconstructed_nodes=0,
            untouched_parts_count=1,
            validation_report={
                "valid": True,
                "format": ".html",
                "byte_identical_noop": True,
            },
        )

    root, is_full_doc, doctype_decl = parse_html_root_from_text(
        text,
        filename,
        settings.max_xml_depth,
    )

    orig_script_count = len(root.findall(".//script"))
    orig_style_count = len(root.findall(".//style"))

    block_nodes = [nd for nd in translated_nodes if (nd.locator_json or {}).get("kind") != "html_attr"]
    attr_nodes = [nd for nd in translated_nodes if (nd.locator_json or {}).get("kind") == "html_attr"]

    uid_element_index: dict[str, etree._Element] = {}
    expected_snippets: list[str] = []
    target_is_rtl = is_rtl_locale(target_locale)
    reconstructed_count = 0

    for nd in block_nodes:
        loc = nd.locator_json or {}
        block_el = _resolve_by_index_path(root, list(loc.get("index_path") or []))
        full_tagged = _reconstruct_node_string(nd)
        plain_out = _populate_html_block_from_ast(
            block_el,
            full_tagged=full_tagged,
            leading_ws=str(loc.get("leading_ws") or ""),
            trailing_ws=str(loc.get("trailing_ws") or ""),
            tag_registry_raw=loc.get("tag_registry") or {},
            uid_element_index=uid_element_index,
        )
        if target_is_rtl and not is_full_doc:
            block_el.set("dir", "rtl")
        if plain_out.strip():
            expected_snippets.append(plain_out.strip()[:32])
        reconstructed_count += 1

    for nd in attr_nodes:
        loc = nd.locator_json or {}
        attr_name = str(loc.get("attr_name") or "")
        if not attr_name:
            continue
        uid = loc.get("inline_uid")
        if uid and str(uid) in uid_element_index:
            attr_target = uid_element_index[str(uid)]
        else:
            attr_target = _resolve_by_index_path(root, list(loc.get("index_path") or []))

        full_tagged_attr = _reconstruct_node_string(nd)
        ast_attr, issues = parse_tagged_text_to_ast(full_tagged_attr)
        if issues or ast_attr is None:
            raise CatDomainError(
                DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
                f"Invalid placeholder syntax in HTML attribute '@{attr_name}'.",
                stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
            )
        tag_reg_attr = loc.get("tag_registry") or {}
        val_parts: list[str] = []
        for item in ast_attr:
            if isinstance(item, AstTextNode):
                val_parts.append(item.text)
            elif isinstance(item, AstStandaloneNode):
                meta = tag_reg_attr.get(item.tag_code) or {}
                val_parts.append(str(meta.get("protected_text") or ""))
        attr_val = "".join(val_parts)
        attr_target.set(attr_name, attr_val)
        reconstructed_count += 1

    if is_full_doc:
        root.set("lang", target_locale)
        if target_is_rtl:
            root.set("dir", "rtl")
        serialized_str = lhtml.tostring(
            root,
            encoding="unicode",
            method="html",
            doctype=doctype_decl or None,
        )
    else:
        inner_parts: list[str] = []
        if root.text:
            inner_parts.append(root.text)
        for child in root:
            inner_parts.append(lhtml.tostring(child, encoding="unicode", method="html"))
        serialized_str = "".join(inner_parts)

    if text.endswith("\n") and not serialized_str.endswith("\n"):
        serialized_str += "\n"

    out_bytes = (UTF8_BOM if had_bom else b"") + serialized_str.encode("utf-8")

    # Post-reconstruction structural validation
    re_root, _, _ = parse_html_root_from_text(
        serialized_str,
        filename,
        settings.max_xml_depth,
    )
    if len(re_root.findall(".//script")) != orig_script_count or len(re_root.findall(".//style")) != orig_style_count:
        raise CatDomainError(
            DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
            "HTML validation failed: <script> or <style> element count changed during reconstruction.",
            stage=ProcessingStage.PACKAGE_VALIDATE,
        )

    full_text_content = re_root.text_content() or ""
    for snip in expected_snippets:
        if snip and snip not in full_text_content:
            raise CatDomainError(
                DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
                f"HTML validation failed: expected translated snippet '{snip[:24]}' missing from output.",
                stage=ProcessingStage.PACKAGE_VALIDATE,
            )

    return DocumentExportSummary(
        output_bytes=out_bytes,
        export_format="html",
        media_type=FORMAT_MEDIA_TYPES["html"],
        canonical_extension=canonical_ext,
        modified_parts=[filename],
        reconstructed_nodes=reconstructed_count,
        untouched_parts_count=0,
        validation_report={
            "valid": True,
            "format": canonical_ext,
            "is_full_document": is_full_doc,
            "preserved_scripts": orig_script_count,
            "preserved_styles": orig_style_count,
            "rtl_applied": target_is_rtl,
        },
    )
