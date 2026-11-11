"""Hardened Generic & Localization XML structural parser (`safe_xml_fromstring`).

Implements Report §11.4, §12, §13, and §24.1:
- Enforces XXE, DTD, entity expansion, and depth protections via `safe_xml_fromstring`
- Respects W3C ITS 2.0 `its:translate="no"`, `translate="no"`, and Android `translatable="false"`
- Distinguishes structural XML containers from leaf & mixed-content prose elements
- Preserves mixed-content inline child elements (`<bold>`, `<xref/>`, `<a href="...">`) with
  exact namespace + attribute blueprints as `<gN>` / `<xN/>` tags, and placeholders as `<phN/>`
- Extracts configurable translatable attributes (`title`, `label`, `alt`, `tooltip`, `placeholder`)
"""

from __future__ import annotations

import re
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
from app.filters.detector import detect_and_validate_document
from app.filters.docx.parser import ExtractedNodeData, ParsedDocxResult
from app.security.archive_guard import safe_xml_fromstring, validate_utf8_text_document_safety
from app.segmentation.srx_segmenter import PROFILE_VERSION_DEFAULT

ITS_NS = "http://www.w3.org/2005/11/its"
XML_NS = "http://www.w3.org/XML/1998/namespace"

DEFAULT_SKIP_XML_LOCAL_NAMES = {
    "script",
    "style",
    "code",
    "id",
    "uuid",
    "guid",
    "sha256",
    "checksum",
    "url",
    "uri",
    "href",
    "src",
    "timestamp",
    "created_at",
    "updated_at",
    "version",
    "metadata",
}

KNOWN_INLINE_XML_LOCAL_NAMES = {
    "b",
    "bold",
    "strong",
    "i",
    "italic",
    "em",
    "u",
    "underline",
    "span",
    "a",
    "link",
    "xref",
    "ref",
    "ph",
    "sub",
    "sup",
    "br",
    "lb",
    "hi",
    "emph",
    "term",
    "q",
    "inline",
}

KNOWN_PROSE_LEAF_CONTAINERS = {
    "p",
    "para",
    "title",
    "heading",
    "subtitle",
    "summary",
    "abstract",
    "description",
    "note",
    "warning",
    "caution",
    "li",
    "item",
    "td",
    "th",
    "cell",
    "caption",
    "label",
    "message",
    "string",
    "text",
    "value",
    "tooltip",
}

DEFAULT_TRANSLATABLE_XML_ATTRS = ("title", "label", "alt", "tooltip", "placeholder")
_NON_PROSE_TOKEN_RE = re.compile(
    r"^(?:https?://\S+|/[A-Za-z0-9_./\-]+|#[0-9A-Fa-f]{3,8}|[\d\s.,:;+\-*/=%$€£¥()]+|[0-9a-fA-F]{8}-[0-9a-fA-F\-]{27})$"
)
_XML_DECL_RE = re.compile(r"^\s*<\?xml\b[^?]*\?>", re.IGNORECASE)


def _local_name(tag: str) -> str:
    if tag.startswith("{") and "}" in tag:
        return tag.split("}", 1)[1]
    return tag


def _is_xml_element_notranslate(el: etree._Element) -> bool:
    for attr_key, attr_val in el.attrib.items():
        lname = _local_name(attr_key).lower()
        v = (attr_val or "").strip().lower()
        if lname == "translate" and v in {"no", "false", "0"}:
            return True
        if lname == "translatable" and v in {"false", "no", "0"}:
            return True
    return False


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


def _is_prose_unit_element(el: etree._Element, inline_names: set[str]) -> bool:
    """Return True if `el` is a leaf text node or mixed-content prose paragraph."""
    elem_children = [c for c in el if isinstance(c.tag, str)]
    has_direct_text = bool((el.text or "").strip())
    has_child_tail = any(bool((c.tail or "").strip()) for c in el)

    if not elem_children:
        return has_direct_text

    if has_direct_text or has_child_tail:
        return True

    lname = _local_name(el.tag).lower()
    if lname in KNOWN_PROSE_LEAF_CONTAINERS and all(
        _local_name(c.tag).lower() in inline_names for c in elem_children
    ):
        return bool("".join(el.itertext()).strip())

    return False


def parse_xml_document(
    file_path: Path,
    filename: str,
    *,
    source_locale: str,
    segmentation_profile_version: str = PROFILE_VERSION_DEFAULT,
    extraction_options: dict[str, Any] | None = None,
    settings: Settings,
) -> ParsedDocxResult:
    """Parse a validated XML file into ordered structural nodes and segments."""
    opts = extraction_options or {}
    skip_tags = set(DEFAULT_SKIP_XML_LOCAL_NAMES) | {
        str(t).lower() for t in (opts.get("exclude_tags") or [])
    }
    inline_names = set(KNOWN_INLINE_XML_LOCAL_NAMES) | {
        str(t).lower() for t in (opts.get("inline_tags") or [])
    }
    translatable_attrs = tuple(opts.get("translatable_attributes") or DEFAULT_TRANSLATABLE_XML_ATTRS)
    extract_attributes = bool(opts.get("extract_attributes", True))

    detected = detect_and_validate_document(file_path, filename, settings)
    text, had_bom, raw = validate_utf8_text_document_safety(file_path, filename, settings)
    xml_payload = raw[3:] if had_bom else raw
    root = safe_xml_fromstring(
        xml_payload,
        filename,
        max_bytes=settings.max_single_xml_bytes,
        max_depth=settings.max_xml_depth,
    )

    has_xml_decl = bool(_XML_DECL_RE.match(text))
    doc_meta = {"had_bom": had_bom, "has_xml_decl": has_xml_decl}

    nodes: list[ExtractedNodeData] = []
    warnings: list[dict[str, Any]] = []
    node_order = 0
    global_seg_ordinal = 0
    inline_uid_counter = 0

    def _key_hint(el: etree._Element, sibling_idx: int) -> tuple[str, str]:
        lname = _local_name(el.tag)
        for id_attr in ("name", "id", "key", "resname"):
            if el.attrib.get(id_attr):
                val = el.attrib[id_attr]
                return f"{lname}[@{id_attr}='{val}'][{sibling_idx}]", f"{lname}[{val}]"
        return f"{lname}[{sibling_idx}]", f"{lname}[{sibling_idx + 1}]"

    def _emit_xml_attr(
        el: etree._Element,
        attr_key: str,
        struct_prefix: str,
        crumb_prefix: str,
        *,
        inline_uid: str | None = None,
    ) -> None:
        nonlocal node_order, global_seg_ordinal
        raw_val = (el.attrib.get(attr_key) or "").strip()
        if not raw_val or _NON_PROSE_TOKEN_RE.match(raw_val):
            return
        attr_local = _local_name(attr_key)
        tag_reg: dict[str, TagSpec] = {}
        tagged_val, _ = protect_placeholders_in_text(raw_val, tag_reg, 1)
        apath = f"{struct_prefix}/@{attr_local}"
        segs, glue_plan, global_seg_ordinal = build_segments_for_tagged_block(
            tagged_block_text=tagged_val,
            tag_registry=tag_reg,
            part_name=filename,
            structural_path=apath,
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
                story_kind="attributes",
                part_name=filename,
                structural_path=apath,
                breadcrumb=f"{crumb_prefix} @{attr_local}",
                locator_json={
                    "kind": "xml_attr",
                    "attr_key": attr_key,
                    "index_path": _dom_index_path(root, el),
                    "inline_uid": inline_uid,
                    "glue_plan": glue_plan,
                    "tag_registry": serialize_tag_registry(tag_reg),
                    **doc_meta,
                },
                translatable=True,
                segments=segs,
            )
        )

    def _extract_prose_element(el: etree._Element, struct_path: str, crumb: str) -> None:
        nonlocal node_order, global_seg_ordinal, inline_uid_counter
        tag_reg: dict[str, TagSpec] = {}
        g_seq = 1
        x_seq = 1
        ph_seq = 1
        pending_inline_attrs: list[tuple[etree._Element, str, str, str, str]] = []

        if extract_attributes:
            for akey in el.attrib:
                if _local_name(akey).lower() in translatable_attrs:
                    _emit_xml_attr(el, akey, struct_path, crumb)

        def _serialize_mixed(parent: etree._Element, cur_path: str) -> str:
            nonlocal g_seq, x_seq, ph_seq, inline_uid_counter
            parts: list[str] = []
            if parent.text:
                chunk, ph_seq = protect_placeholders_in_text(parent.text, tag_reg, ph_seq)
                parts.append(chunk)

            c_i = 0
            for child in parent:
                if not isinstance(child.tag, str):
                    raw_c = etree.tostring(child, encoding="unicode", with_tail=False)
                    code = f"x{x_seq}"
                    x_seq += 1
                    tag_reg[code] = TagSpec(
                        tag_code=code,
                        kind="standalone",
                        pair_code=None,
                        display_label="xml-node",
                        native_ref={"xml_kind": "raw_special", "raw_xml": raw_c},
                    )
                    parts.append(f"<{code}/>")
                    if child.tail:
                        tchunk, ph_seq = protect_placeholders_in_text(child.tail, tag_reg, ph_seq)
                        parts.append(tchunk)
                    continue

                clocal = _local_name(child.tag)
                cpath = f"{cur_path}/{clocal}[{c_i}]"
                c_i += 1

                if _is_xml_element_notranslate(child) or clocal.lower() in skip_tags:
                    raw_prot = etree.tostring(child, encoding="unicode", with_tail=False)
                    disp = ("".join(child.itertext()).strip() or clocal)[:24]
                    code = f"ph{ph_seq}"
                    ph_seq += 1
                    tag_reg[code] = TagSpec(
                        tag_code=code,
                        kind="placeholder",
                        pair_code=None,
                        display_label=disp,
                        native_ref={"xml_kind": "protected_el", "raw_xml": raw_prot},
                        protected_text=disp,
                    )
                    parts.append(f"<{code}/>")
                elif len(child) == 0 and not (child.text or ""):
                    inline_uid_counter += 1
                    uid = f"u{inline_uid_counter}"
                    code = f"x{x_seq}"
                    x_seq += 1
                    tag_reg[code] = TagSpec(
                        tag_code=code,
                        kind="standalone",
                        pair_code=None,
                        display_label=clocal,
                        native_ref={
                            "xml_kind": "empty_el",
                            "qname": child.tag,
                            "attrib": dict(child.attrib),
                            "inline_uid": uid,
                        },
                    )
                    parts.append(f"<{code}/>")
                    if extract_attributes:
                        for akey in child.attrib:
                            if _local_name(akey).lower() in translatable_attrs:
                                pending_inline_attrs.append(
                                    (child, akey, cpath, f"{crumb} > <{clocal}>", uid)
                                )
                else:
                    inline_uid_counter += 1
                    uid = f"u{inline_uid_counter}"
                    code = f"g{g_seq}"
                    g_seq += 1
                    inner = _serialize_mixed(child, cpath)
                    tag_reg[code] = TagSpec(
                        tag_code=code,
                        kind="open",
                        pair_code=code,
                        display_label=clocal,
                        native_ref={
                            "xml_kind": "paired_el",
                            "qname": child.tag,
                            "attrib": dict(child.attrib),
                            "inline_uid": uid,
                        },
                    )
                    parts.append(f"<{code}>{inner}</{code}>")
                    if extract_attributes:
                        for akey in child.attrib:
                            if _local_name(akey).lower() in translatable_attrs:
                                pending_inline_attrs.append(
                                    (child, akey, cpath, f"{crumb} > <{clocal}>", uid)
                                )

                if child.tail:
                    tchunk, ph_seq = protect_placeholders_in_text(child.tail, tag_reg, ph_seq)
                    parts.append(tchunk)

            return "".join(parts)

        full_tagged = _serialize_mixed(el, struct_path)
        if not full_tagged.strip():
            return
        if not tag_reg and _NON_PROSE_TOKEN_RE.match(full_tagged.strip()):
            return

        leading_ws = full_tagged[: len(full_tagged) - len(full_tagged.lstrip())]
        trailing_ws = full_tagged[len(full_tagged.rstrip()) :]
        core_tagged = full_tagged.strip()

        segs, glue_plan, global_seg_ordinal = build_segments_for_tagged_block(
            tagged_block_text=core_tagged,
            tag_registry=tag_reg,
            part_name=filename,
            structural_path=struct_path,
            source_locale=source_locale,
            segmentation_profile_version=segmentation_profile_version,
            starting_global_ordinal=global_seg_ordinal,
            segment_sentences=True,
        )
        if segs:
            lname = _local_name(el.tag).lower()
            loc: dict[str, Any] = {
                "kind": "xml_element",
                "qname": el.tag,
                "index_path": _dom_index_path(root, el),
                "leading_ws": leading_ws,
                "trailing_ws": trailing_ws,
                "glue_plan": glue_plan,
                "tag_registry": serialize_tag_registry(tag_reg),
                **doc_meta,
            }
            if lname in {"title", "heading", "subtitle"}:
                loc["p_style"] = "Heading1" if lname != "subtitle" else "Heading2"
            elif lname in {"li", "item"}:
                loc["is_list_item"] = True

            node_order += 1
            nodes.append(
                ExtractedNodeData(
                    order_index=node_order,
                    node_type="heading" if lname in {"title", "heading"} else "element",
                    story_kind="xml_body",
                    part_name=filename,
                    structural_path=struct_path,
                    breadcrumb=crumb,
                    locator_json=loc,
                    translatable=True,
                    segments=segs,
                )
            )

        for child_el, akey, cpath, ccrumb, uid in pending_inline_attrs:
            _emit_xml_attr(child_el, akey, cpath, ccrumb, inline_uid=uid)

    def _walk_xml(el: etree._Element, struct_path: str, crumb: str) -> None:
        lname = _local_name(el.tag).lower()
        if _is_xml_element_notranslate(el):
            warnings.append(
                {
                    "code": "SKIPPED_NOTRANSLATE_XML_ELEMENT",
                    "part_name": filename,
                    "message": f"Skipped XML element '{struct_path}' marked non-translatable.",
                }
            )
            return
        if lname in skip_tags:
            return

        if _is_prose_unit_element(el, inline_names):
            _extract_prose_element(el, struct_path, crumb)
            return

        if extract_attributes:
            for akey in el.attrib:
                if _local_name(akey).lower() in translatable_attrs:
                    _emit_xml_attr(el, akey, struct_path, crumb)

        counts: dict[str, int] = {}
        for child in el:
            if not isinstance(child.tag, str):
                continue
            clocal = _local_name(child.tag)
            idx = counts.get(clocal, 0)
            counts[clocal] = idx + 1
            p_seg, c_seg = _key_hint(child, idx)
            _walk_xml(child, f"{struct_path}/{p_seg}", f"{crumb} > {c_seg}")

    root_local = _local_name(root.tag)
    _walk_xml(root, root_local, root_local)

    return finalize_parsed_document(
        detected=detected,
        nodes=nodes,
        warnings=warnings,
    )
