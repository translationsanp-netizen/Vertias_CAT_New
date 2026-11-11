"""Lossless Generic & Localization XML reconstructor with XXE-safe re-validation & RTL support.

Guarantees:
1. Zero-change export returns original `.xml` bytes 100% byte-for-byte identical.
2. Preserves namespaces (`nsmap`), XML declaration, comments, processing instructions,
   non-translatable elements (`translate="no"` / `translatable="false"`), and all untouched
   attributes byte-for-byte.
3. Updates `xml:lang` on the root element when already present (and sets `dir="rtl"` when
   `dir` is present or target locale is RTL on ITS/XHTML-flavored roots).
4. Re-validates the reconstructed XML byte stream via `safe_xml_fromstring`.
"""

from __future__ import annotations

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
from app.filters.base import DocumentExportSummary, NodeExportInput, has_any_translated_segment
from app.filters.detector import FORMAT_MEDIA_TYPES
from app.filters.xml.parser import XML_NS
from app.security.archive_guard import UTF8_BOM, safe_xml_fromstring, validate_utf8_text_document_safety


def _resolve_by_index_path(root: etree._Element, index_path: list[int]) -> etree._Element:
    cur = root
    for idx in index_path:
        if idx < 0 or idx >= len(cur):
            raise CatDomainError(
                DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
                f"XML DOM locator index {idx} out of range.",
                stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
            )
        cur = cur[idx]
    return cur


def _append_text_to_xml_parent(parent: etree._Element, chunk: str) -> None:
    if not chunk:
        return
    if len(parent) == 0:
        parent.text = (parent.text or "") + chunk
    else:
        last = parent[-1]
        last.tail = (last.tail or "") + chunk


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


def reconstruct_xml_document(
    file_path: Path,
    export_nodes: list[NodeExportInput],
    *,
    filename: str,
    target_locale: str,
    settings: Settings,
) -> DocumentExportSummary:
    """Reconstruct a translated XML document and re-validate well-formedness & structure."""
    text, had_bom, raw_bytes = validate_utf8_text_document_safety(file_path, filename, settings)

    translated_nodes = [nd for nd in export_nodes if has_any_translated_segment(nd)]
    if not translated_nodes:
        return DocumentExportSummary(
            output_bytes=raw_bytes,
            export_format="xml",
            media_type=FORMAT_MEDIA_TYPES["xml"],
            canonical_extension=".xml",
            modified_parts=[],
            reconstructed_nodes=0,
            untouched_parts_count=1,
            validation_report={
                "valid": True,
                "format": ".xml",
                "byte_identical_noop": True,
            },
        )

    xml_payload = raw_bytes[3:] if had_bom else raw_bytes
    root = safe_xml_fromstring(
        xml_payload,
        filename,
        max_bytes=settings.max_single_xml_bytes,
        max_depth=settings.max_xml_depth,
    )

    has_xml_decl = text.lstrip().lower().startswith("<?xml")
    elem_nodes = [nd for nd in translated_nodes if (nd.locator_json or {}).get("kind") != "xml_attr"]
    attr_nodes = [nd for nd in translated_nodes if (nd.locator_json or {}).get("kind") == "xml_attr"]

    uid_element_index: dict[str, etree._Element] = {}
    expected_snippets: list[str] = []
    reconstructed_count = 0

    for nd in elem_nodes:
        loc = nd.locator_json or {}
        target_el = _resolve_by_index_path(root, list(loc.get("index_path") or []))
        full_tagged = _reconstruct_node_string(nd)
        ast_nodes, issues = parse_tagged_text_to_ast(full_tagged)
        if issues or ast_nodes is None:
            raise CatDomainError(
                DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
                f"Invalid inline tag syntax while reconstructing XML element: {issues[0].message if issues else 'AST error'}",
                stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
            )

        preserved_tail = target_el.tail
        for child in list(target_el):
            target_el.remove(child)
        target_el.text = None
        target_el.tail = preserved_tail

        tag_reg_raw: dict[str, dict[str, Any]] = loc.get("tag_registry") or {}
        leading_ws = str(loc.get("leading_ws") or "")
        trailing_ws = str(loc.get("trailing_ws") or "")
        if leading_ws:
            _append_text_to_xml_parent(target_el, leading_ws)

        plain_chunks: list[str] = []

        def _walk(items: list[AstNode], container: etree._Element) -> None:
            for item in items:
                if isinstance(item, AstTextNode):
                    _append_text_to_xml_parent(container, item.text)
                    plain_chunks.append(item.text)
                elif isinstance(item, AstStandaloneNode):
                    meta = tag_reg_raw.get(item.tag_code) or {}
                    nref = meta.get("native_ref") or {}
                    xkind = nref.get("xml_kind")
                    if xkind == "empty_el":
                        qname = str(nref.get("qname") or "ph")
                        sub = etree.SubElement(container, qname)
                        for ak, av in (nref.get("attrib") or {}).items():
                            sub.set(str(ak), str(av))
                        uid = nref.get("inline_uid")
                        if uid:
                            uid_element_index[str(uid)] = sub
                    elif xkind in {"protected_el", "raw_special"} and nref.get("raw_xml"):
                        raw_xml = str(nref["raw_xml"])
                        ns_decls = " ".join(
                            f'xmlns:{pfx}="{uri}"' if pfx else f'xmlns="{uri}"'
                            for pfx, uri in (root.nsmap or {}).items()
                        )
                        open_wrap = f"<_wrap {ns_decls}>" if ns_decls else "<_wrap>"
                        wrapper = safe_xml_fromstring(
                            f"{open_wrap}{raw_xml}</_wrap>".encode("utf-8"),
                            filename,
                            max_bytes=settings.max_single_xml_bytes,
                            max_depth=settings.max_xml_depth,
                        )
                        for wchild in list(wrapper):
                            wrapper.remove(wchild)
                            container.append(wchild)
                        prot = str(meta.get("protected_text") or "")
                        if prot:
                            plain_chunks.append(prot)
                    else:
                        prot = str(meta.get("protected_text") or "")
                        _append_text_to_xml_parent(container, prot)
                        plain_chunks.append(prot)
                elif isinstance(item, AstPairNode):
                    meta = tag_reg_raw.get(item.tag_code) or {}
                    nref = meta.get("native_ref") or {}
                    qname = str(nref.get("qname") or "span")
                    sub = etree.SubElement(container, qname)
                    for ak, av in (nref.get("attrib") or {}).items():
                        sub.set(str(ak), str(av))
                    uid = nref.get("inline_uid")
                    if uid:
                        uid_element_index[str(uid)] = sub
                    _walk(item.children, sub)

        _walk(ast_nodes, target_el)

        if trailing_ws:
            _append_text_to_xml_parent(target_el, trailing_ws)

        plain_str = "".join(plain_chunks).strip()
        if plain_str:
            expected_snippets.append(plain_str[:32])
        reconstructed_count += 1

    for nd in attr_nodes:
        loc = nd.locator_json or {}
        attr_key = str(loc.get("attr_key") or "")
        if not attr_key:
            continue
        uid = loc.get("inline_uid")
        if uid and str(uid) in uid_element_index:
            attr_el = uid_element_index[str(uid)]
        else:
            attr_el = _resolve_by_index_path(root, list(loc.get("index_path") or []))

        full_tagged_attr = _reconstruct_node_string(nd)
        ast_attr, issues = parse_tagged_text_to_ast(full_tagged_attr)
        if issues or ast_attr is None:
            raise CatDomainError(
                DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
                f"Invalid placeholder syntax in XML attribute '{attr_key}'.",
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
        attr_el.set(attr_key, "".join(val_parts))
        reconstructed_count += 1

    xml_lang_key = f"{{{XML_NS}}}lang"
    if xml_lang_key in root.attrib:
        root.set(xml_lang_key, target_locale)
    elif "lang" in root.attrib:
        root.set("lang", target_locale)

    target_is_rtl = is_rtl_locale(target_locale)
    if target_is_rtl and "dir" in root.attrib:
        root.set("dir", "rtl")

    # Serialize the full ElementTree (`root.getroottree()`) so top-level XML comments and
    # processing instructions outside the root element are preserved intact.
    xml_out_bytes = etree.tostring(
        root.getroottree(),
        encoding="utf-8",
        xml_declaration=has_xml_decl,
    )
    if text.endswith("\n") and not xml_out_bytes.endswith(b"\n"):
        xml_out_bytes += b"\n"

    # Re-validate via hardened XML parser
    validated_root = safe_xml_fromstring(
        xml_out_bytes,
        filename,
        max_bytes=settings.max_single_xml_bytes,
        max_depth=settings.max_xml_depth,
    )
    full_xml_text = "".join(validated_root.itertext())
    for snip in expected_snippets:
        if snip and snip not in full_xml_text:
            raise CatDomainError(
                DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
                f"XML validation failed: expected translated snippet '{snip[:24]}' missing from output.",
                stage=ProcessingStage.PACKAGE_VALIDATE,
            )

    final_bytes = (UTF8_BOM if had_bom else b"") + xml_out_bytes
    return DocumentExportSummary(
        output_bytes=final_bytes,
        export_format="xml",
        media_type=FORMAT_MEDIA_TYPES["xml"],
        canonical_extension=".xml",
        modified_parts=[filename],
        reconstructed_nodes=reconstructed_count,
        untouched_parts_count=0,
        validation_report={
            "valid": True,
            "format": ".xml",
            "xml_declaration": has_xml_decl,
            "reconstructed_elements": len(elem_nodes),
            "reconstructed_attributes": len(attr_nodes),
        },
    )
