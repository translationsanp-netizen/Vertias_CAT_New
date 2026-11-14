"""Direct OOXML (.docx) structural parser and inline-tag extractor.

Implements Report §1.3, §5.1–5.2, §9.1–9.5, §12.1–12.3, §13.2–13.4, and §29.2–29.3:
- Traverses body, headers, footers, footnotes, endnotes, comments, tables, nested tables,
  merged cells, content controls (w:sdt), and DrawingML text boxes (wps:txbx)
- Coalesces adjacent runs sharing identical <w:rPr> formatting to eliminate rsid tag soup
- Protects <w:instrText> complex fields and <w:fldSimple> fields as atomic <xN/> slots
- Preserves <w:hyperlink r:id="..."> as paired <gN>...</gN> tags with relationship blueprints
- Protects inline placeholders ({amount}, {{user}}, %s) as <phN/> tags
- Emits structured warnings for tracked changes, OMML equations, and embedded charts/SmartArt
"""

from __future__ import annotations

import re
import zipfile
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from lxml import etree

from app.config import Settings
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.domain.identifiers import (
    compute_context_hash,
    compute_natural_key,
    compute_source_hash,
    count_words_and_chars,
    normalize_for_matching,
)
from app.domain.tags import TagSpec, compute_tag_signature, render_plain_text
from app.filters.detector import DetectedDocxPackage, detect_and_validate_docx
from app.filters.docx.constants import (
    M,
    MC,
    PKG_REL_NS,
    PLACEHOLDER_RE,
    R,
    W,
    W14,
    WPS,
    canonical_rpr_xml,
    describe_rpr_label,
)
from app.security.archive_guard import safe_xml_fromstring
from app.segmentation.srx_segmenter import PROFILE_VERSION_DEFAULT, segment_paragraph_tagged

_ANCHOR_TAGS = {
    W + "bookmarkStart",
    W + "bookmarkEnd",
    W + "commentRangeStart",
    W + "commentRangeEnd",
}
_SYSTEM_NOTE_TYPES = {"separator", "continuationSeparator", "continuationNotice"}
_NATURAL_NUM_RE = re.compile(r"(\d+)")


@dataclass
class ExtractedSegmentData:
    ordinal: int
    ordinal_in_node: int
    following_glue: str
    natural_key: str
    source_text: str
    source_plain: str
    source_norm: str
    source_hash: str
    context_hash: str
    tag_signature: str
    word_count: int
    char_count: int
    tags: list[TagSpec]
    # Optional target shipped inside the source file itself (e.g. XLIFF <target>).
    # When set, ingest persists it as revision 1 with `initial_origin` (never used
    # for version-to-version leverage carry-over, which keeps origin='leverage').
    initial_target: str = ""
    initial_origin: str = ""
    initial_status: str = ""


@dataclass
class ExtractedNodeData:
    order_index: int
    node_type: str
    story_kind: str
    part_name: str
    structural_path: str
    breadcrumb: str
    locator_json: dict[str, Any]
    translatable: bool
    segments: list[ExtractedSegmentData] = field(default_factory=list)


@dataclass
class ParsedDocxResult:
    detected: DetectedDocxPackage
    nodes: list[ExtractedNodeData]
    warnings: list[dict[str, Any]]
    stats: dict[str, Any]


def _natural_sort_key(part_name: str) -> list[int | str]:
    return [int(tok) if tok.isdigit() else tok for tok in _NATURAL_NUM_RE.split(part_name)]


def _element_dom_index_path(root: etree._Element, target: etree._Element) -> list[int]:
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


def _load_hyperlink_targets(zf: zipfile.ZipFile, part_name: str, settings: Settings) -> dict[str, str]:
    p = Path(part_name)
    rels_name = (p.parent / "_rels" / f"{p.name}.rels").as_posix()
    if rels_name not in zf.namelist():
        return {}
    rels_root = safe_xml_fromstring(
        zf.read(rels_name),
        rels_name,
        max_bytes=settings.max_single_xml_bytes,
        max_depth=settings.max_xml_depth,
    )
    out: dict[str, str] = {}
    for rel in rels_root.findall(f"{{{PKG_REL_NS}}}Relationship"):
        rid = rel.attrib.get("Id")
        target = rel.attrib.get("Target")
        if rid and target:
            out[rid] = target
    return out


def _extract_field_label(elements: list[etree._Element]) -> str:
    instr_chunks: list[str] = []
    for el in elements:
        if el.tag == W + "fldSimple":
            instr_chunks.append(el.attrib.get(W + "instr") or el.attrib.get("instr") or "")
        for it in el.iter(W + "instrText"):
            if it.text:
                instr_chunks.append(it.text)
    joined = " ".join(instr_chunks).strip()
    if not joined:
        return "field"
    keyword = joined.split()[0].upper().lstrip("\\")
    return f"field:{keyword[:18]}"


def _is_comment_ref_only_run(el: etree._Element) -> bool:
    if el.tag != W + "r":
        return False
    meaningful = [c for c in el if c.tag != W + "rPr"]
    return len(meaningful) == 1 and meaningful[0].tag == W + "commentReference"


@dataclass
class _StreamToken:
    kind: str  # "text" | "standalone"
    text: str = ""
    rpr_xml: str = ""
    rpr_label: str = ""
    hyperlink_attrs: dict[str, str] | None = None
    hyperlink_url: str | None = None
    standalone_label: str = ""
    standalone_ref: dict[str, Any] = field(default_factory=dict)


def _tokenize_run_element(
    run_el: etree._Element,
    *,
    child_idx_in_p: int,
    hyperlink_attrs: dict[str, str] | None,
    hyperlink_url: str | None,
) -> list[_StreamToken]:
    rpr_el = run_el.find(W + "rPr")
    rpr_xml = canonical_rpr_xml(rpr_el)
    rpr_label = describe_rpr_label(rpr_el)
    tokens: list[_StreamToken] = []

    for sub_idx, child in enumerate(run_el):
        if child.tag == W + "rPr":
            continue
        if child.tag == W + "t":
            val = child.text or ""
            if val:
                tokens.append(
                    _StreamToken(
                        kind="text",
                        text=val,
                        rpr_xml=rpr_xml,
                        rpr_label=rpr_label,
                        hyperlink_attrs=hyperlink_attrs,
                        hyperlink_url=hyperlink_url,
                    )
                )
        elif child.tag == W + "br":
            br_type = child.attrib.get(W + "type") or child.attrib.get("type") or ""
            lbl = f"br:{br_type}" if br_type else "br"
            tokens.append(
                _StreamToken(
                    kind="standalone",
                    standalone_label=lbl,
                    standalone_ref={
                        "slot_kind": "inline_xml_in_run",
                        "rpr_xml": rpr_xml,
                        "element_xml": etree.tostring(child, encoding="unicode"),
                        "hyperlink_attrs": hyperlink_attrs,
                    },
                )
            )
        elif child.tag == W + "tab":
            tokens.append(
                _StreamToken(
                    kind="standalone",
                    standalone_label="tab",
                    standalone_ref={
                        "slot_kind": "inline_xml_in_run",
                        "rpr_xml": rpr_xml,
                        "element_xml": etree.tostring(child, encoding="unicode"),
                        "hyperlink_attrs": hyperlink_attrs,
                    },
                )
            )
        elif child.tag in {W + "footnoteReference", W + "endnoteReference", W + "commentReference"}:
            local = etree.QName(child).localname.replace("Reference", "")
            ref_id = child.attrib.get(W + "id") or child.attrib.get("id") or ""
            tokens.append(
                _StreamToken(
                    kind="standalone",
                    standalone_label=f"{local}:{ref_id}" if ref_id else local,
                    standalone_ref={
                        "slot_kind": "inline_xml_in_run",
                        "rpr_xml": rpr_xml,
                        "element_xml": etree.tostring(child, encoding="unicode"),
                        "hyperlink_attrs": hyperlink_attrs,
                    },
                )
            )
        elif child.tag in {W + "drawing", W + "pict", MC + "AlternateContent"}:
            # Reference the live run element in <w:p> so nested translated textboxes stay intact!
            tokens.append(
                _StreamToken(
                    kind="standalone",
                    standalone_label="image/shape",
                    standalone_ref={
                        "slot_kind": "live_p_children",
                        "child_indices": [child_idx_in_p],
                        "sub_index": sub_idx,
                    },
                )
            )

    return tokens


def _extract_paragraph_tagged(
    p_el: etree._Element,
    hyperlink_targets: dict[str, str],
    warnings_sink: list[dict[str, Any]],
    part_name: str,
) -> tuple[str, dict[str, TagSpec], dict[str, Any]] | None:
    """Convert a <w:p> into canonical tagged text + TagSpec registry + blueprint metadata."""
    children = list(p_el)
    has_ppr = len(children) > 0 and children[0].tag == W + "pPr"
    start_scan = 1 if has_ppr else 0

    # Identify leading anchors (<w:bookmarkStart>, <w:commentRangeStart>, etc.)
    idx = start_scan
    prefix_anchor_indices: list[int] = []
    while idx < len(children) and (
        children[idx].tag in _ANCHOR_TAGS or children[idx].tag == W + "proofErr"
    ):
        if children[idx].tag in _ANCHOR_TAGS:
            prefix_anchor_indices.append(idx)
        idx += 1

    # Identify trailing anchors and trailing commentReference runs
    end_scan = len(children)
    suffix_anchor_indices: list[int] = []
    while end_scan > idx and (
        children[end_scan - 1].tag in _ANCHOR_TAGS
        or children[end_scan - 1].tag == W + "proofErr"
        or _is_comment_ref_only_run(children[end_scan - 1])
    ):
        if children[end_scan - 1].tag != W + "proofErr":
            suffix_anchor_indices.append(end_scan - 1)
        end_scan -= 1
    suffix_anchor_indices.reverse()

    stream_tokens: list[_StreamToken] = []
    pos = idx
    while pos < end_scan:
        ch = children[pos]

        # Check for complex field start: <w:r><w:fldChar w:fldCharType="begin"/></w:r>
        fld_char = ch.find(W + "fldChar") if ch.tag == W + "r" else None
        if fld_char is not None and (
            fld_char.attrib.get(W + "fldCharType") == "begin"
            or fld_char.attrib.get("fldCharType") == "begin"
        ):
            field_indices = [pos]
            field_elems = [ch]
            depth = 1
            pos += 1
            while pos < end_scan and depth > 0:
                cur_el = children[pos]
                field_indices.append(pos)
                field_elems.append(cur_el)
                if cur_el.tag == W + "r":
                    for fc in cur_el.findall(W + "fldChar"):
                        ftype = fc.attrib.get(W + "fldCharType") or fc.attrib.get("fldCharType")
                        if ftype == "begin":
                            depth += 1
                        elif ftype == "end":
                            depth -= 1
                pos += 1
            stream_tokens.append(
                _StreamToken(
                    kind="standalone",
                    standalone_label=_extract_field_label(field_elems),
                    standalone_ref={
                        "slot_kind": "live_p_children",
                        "child_indices": field_indices,
                    },
                )
            )
            continue

        if ch.tag == W + "fldSimple":
            stream_tokens.append(
                _StreamToken(
                    kind="standalone",
                    standalone_label=_extract_field_label([ch]),
                    standalone_ref={
                        "slot_kind": "live_p_children",
                        "child_indices": [pos],
                    },
                )
            )
            pos += 1
            continue

        if ch.tag in {M + "oMath", M + "oMathPara"}:
            warnings_sink.append(
                {
                    "code": "OMML_EQUATION_PROTECTED",
                    "part_name": part_name,
                    "message": f"Mathematical equation in '{part_name}' protected as an atomic inline object.",
                }
            )
            stream_tokens.append(
                _StreamToken(
                    kind="standalone",
                    standalone_label="math",
                    standalone_ref={
                        "slot_kind": "live_p_children",
                        "child_indices": [pos],
                    },
                )
            )
            pos += 1
            continue

        if ch.tag == W + "del":
            warnings_sink.append(
                {
                    "code": "TRACKED_CHANGES_PRESENT",
                    "part_name": part_name,
                    "message": (
                        f"Tracked deletion (<w:del>) skipped in '{part_name}'. "
                        "Accepting tracked changes in Word prior to translation is recommended."
                    ),
                }
            )
            pos += 1
            continue

        if ch.tag == W + "ins":
            warnings_sink.append(
                {
                    "code": "TRACKED_CHANGES_PRESENT",
                    "part_name": part_name,
                    "message": f"Tracked insertion (<w:ins>) extracted as visible text in '{part_name}'.",
                }
            )
            for ins_run in ch.findall(W + "r"):
                stream_tokens.extend(
                    _tokenize_run_element(
                        ins_run,
                        child_idx_in_p=pos,
                        hyperlink_attrs=None,
                        hyperlink_url=None,
                    )
                )
            pos += 1
            continue

        if ch.tag in _ANCHOR_TAGS:
            stream_tokens.append(
                _StreamToken(
                    kind="standalone",
                    standalone_label=etree.QName(ch).localname,
                    standalone_ref={
                        "slot_kind": "live_p_children",
                        "child_indices": [pos],
                    },
                )
            )
            pos += 1
            continue

        if ch.tag == W + "hyperlink":
            hl_attrs = {k: v for k, v in ch.attrib.items() if not k.endswith("history")}
            rid = hl_attrs.get(R + "id") or ""
            hl_url = hyperlink_targets.get(rid)
            for hl_child in ch:
                if hl_child.tag == W + "r":
                    stream_tokens.extend(
                        _tokenize_run_element(
                            hl_child,
                            child_idx_in_p=pos,
                            hyperlink_attrs=hl_attrs,
                            hyperlink_url=hl_url,
                        )
                    )
            pos += 1
            continue

        if ch.tag == W + "r":
            stream_tokens.extend(
                _tokenize_run_element(
                    ch,
                    child_idx_in_p=pos,
                    hyperlink_attrs=None,
                    hyperlink_url=None,
                )
            )
            pos += 1
            continue

        if ch.tag == W + "proofErr":
            pos += 1
            continue

        # Any other unknown inline element: preserve safely via live_p_children
        stream_tokens.append(
            _StreamToken(
                kind="standalone",
                standalone_label=etree.QName(ch).localname,
                standalone_ref={
                    "slot_kind": "live_p_children",
                    "child_indices": [pos],
                },
            )
        )
        pos += 1

    # Check if there is any real translatable text (not solely standalone fields/drawings/whitespace)
    raw_concat_text = "".join(tok.text for tok in stream_tokens if tok.kind == "text")
    if not raw_concat_text.strip():
        return None

    # Coalesce adjacent text tokens that share identical rpr_xml and hyperlink_attrs
    coalesced: list[_StreamToken] = []
    for tok in stream_tokens:
        if (
            tok.kind == "text"
            and coalesced
            and coalesced[-1].kind == "text"
            and coalesced[-1].rpr_xml == tok.rpr_xml
            and coalesced[-1].hyperlink_attrs == tok.hyperlink_attrs
        ):
            coalesced[-1].text += tok.text
        else:
            coalesced.append(tok)

    # Determine paragraph base_rpr_xml: if ALL non-hyperlink text tokens share the same rpr_xml,
    # or if unstyled "" exists, choose the dominant baseline so plain paragraphs have zero tag noise.
    non_link_rprs = [t.rpr_xml for t in coalesced if t.kind == "text" and not t.hyperlink_attrs]
    unique_non_link = set(non_link_rprs)
    if len(unique_non_link) == 1:
        base_rpr_xml = next(iter(unique_non_link))
    elif "" in unique_non_link:
        base_rpr_xml = ""
    elif non_link_rprs:
        # Pick the rpr_xml covering the highest character count as baseline
        char_weights: Counter[str] = Counter()
        for t in coalesced:
            if t.kind == "text" and not t.hyperlink_attrs:
                char_weights[t.rpr_xml] += len(t.text)
        base_rpr_xml = char_weights.most_common(1)[0][0]
    else:
        base_rpr_xml = ""

    # Emit canonical tagged text + TagSpec definitions
    g_seq = 0
    x_seq = 0
    ph_seq = 0
    out_chunks: list[str] = []
    tag_registry: dict[str, TagSpec] = {}

    def _emit_text_with_placeholders(text_val: str) -> str:
        nonlocal ph_seq
        pieces: list[str] = []
        last = 0
        for m in PLACEHOLDER_RE.finditer(text_val):
            if m.start() > last:
                pieces.append(text_val[last : m.start()])
            ph_seq += 1
            ph_code = f"ph{ph_seq}"
            raw_ph = m.group(0)
            tag_registry[ph_code] = TagSpec(
                tag_code=ph_code,
                kind="placeholder",
                pair_code=None,
                display_label=raw_ph,
                native_ref={"slot_kind": "placeholder", "protected_text": raw_ph},
                protected_text=raw_ph,
            )
            pieces.append(f"<{ph_code}/>")
            last = m.end()
        if last < len(text_val):
            pieces.append(text_val[last:])
        return "".join(pieces)

    for tok in coalesced:
        if tok.kind == "standalone":
            x_seq += 1
            x_code = f"x{x_seq}"
            tag_registry[x_code] = TagSpec(
                tag_code=x_code,
                kind="standalone",
                pair_code=None,
                display_label=tok.standalone_label,
                native_ref=tok.standalone_ref,
            )
            out_chunks.append(f"<{x_code}/>")
        else:
            inner = _emit_text_with_placeholders(tok.text)
            needs_pair = bool(tok.hyperlink_attrs) or (tok.rpr_xml != base_rpr_xml)
            if not needs_pair:
                out_chunks.append(inner)
            else:
                g_seq += 1
                g_code = f"g{g_seq}"
                if tok.hyperlink_attrs:
                    lbl = f"link:{tok.hyperlink_url}" if tok.hyperlink_url else "link"
                    if tok.rpr_xml and tok.rpr_xml != base_rpr_xml and tok.rpr_label != "span":
                        lbl = f"link+{tok.rpr_label}"
                else:
                    lbl = tok.rpr_label
                native_payload: dict[str, Any] = {
                    "slot_kind": "formatted_span",
                    "rpr_xml": tok.rpr_xml,
                    "hyperlink_attrs": tok.hyperlink_attrs,
                    "hyperlink_url": tok.hyperlink_url,
                }
                tag_registry[g_code] = TagSpec(
                    tag_code=g_code,
                    kind="open",
                    pair_code=g_code,
                    display_label=lbl[:120],
                    native_ref=native_payload,
                )
                out_chunks.append(f"<{g_code}>{inner}</{g_code}>")

    blueprint_meta = {
        "has_ppr": has_ppr,
        "base_rpr_xml": base_rpr_xml,
        "prefix_anchor_indices": prefix_anchor_indices,
        "suffix_anchor_indices": suffix_anchor_indices,
    }
    return "".join(out_chunks), tag_registry, blueprint_meta


def _extract_paragraph_style_metadata(p_el: etree._Element) -> dict[str, Any]:
    ppr = p_el.find(W + "pPr")
    p_style = ""
    is_list_item = False
    if ppr is not None:
        ps = ppr.find(W + "pStyle")
        if ps is not None:
            p_style = ps.attrib.get(W + "val") or ps.attrib.get("val") or ""
        if ppr.find(W + "numPr") is not None:
            is_list_item = True
    para_id = p_el.attrib.get(W14 + "paraId") or ""
    return {
        "p_style": p_style,
        "is_list_item": is_list_item,
        "w14_para_id": para_id,
    }


def _build_segment_tag_specs(seg_tagged: str, para_registry: dict[str, TagSpec]) -> list[TagSpec]:
    """Build ordered InlineTag specs (open, close, standalone, placeholder) present in one segment."""
    specs: list[TagSpec] = []
    for m in re.finditer(r"<(/?)(g\d+|x\d+|ph\d+)(\s*/?)>", seg_tagged):
        slash_prefix, code, slash_suffix = m.group(1), m.group(2), m.group(3).strip()
        base = para_registry[code]
        if code.startswith("g"):
            kind = "close" if slash_prefix == "/" else "open"
            specs.append(
                TagSpec(
                    tag_code=code,
                    kind=kind,
                    pair_code=code,
                    display_label=base.display_label,
                    native_ref=base.native_ref,
                    protected_text=None,
                )
            )
        else:
            specs.append(base)
    return specs


def parse_docx_package(
    archive_path: Path,
    filename: str,
    *,
    source_locale: str,
    segmentation_profile_version: str = PROFILE_VERSION_DEFAULT,
    extraction_options: dict[str, Any] | None = None,
    settings: Settings,
) -> ParsedDocxResult:
    """Parse a validated .docx file into ordered structural nodes and segments."""
    opts = extraction_options or {}
    translate_headers_footers = bool(opts.get("translate_headers_footers", True))
    translate_footnotes = bool(opts.get("translate_footnotes", True))
    translate_comments = bool(opts.get("translate_comments", True))

    detected = detect_and_validate_docx(archive_path, filename, settings)
    warnings: list[dict[str, Any]] = list(detected.package_warnings)

    nodes: list[ExtractedNodeData] = []
    node_order = 0
    global_seg_ordinal = 0

    with zipfile.ZipFile(archive_path, "r") as zf:
        entry_set = set(detected.entry_names)

        # Ordered list of (part_name, story_kind, story_label)
        story_parts: list[tuple[str, str, str]] = [("word/document.xml", "body", "Body")]

        if translate_headers_footers:
            headers = sorted(
                [n for n in entry_set if n.startswith("word/header") and n.endswith(".xml")],
                key=_natural_sort_key,
            )
            for idx, hpart in enumerate(headers, 1):
                story_parts.append((hpart, "header", f"Header {idx}"))

            footers = sorted(
                [n for n in entry_set if n.startswith("word/footer") and n.endswith(".xml")],
                key=_natural_sort_key,
            )
            for idx, fpart in enumerate(footers, 1):
                story_parts.append((fpart, "footer", f"Footer {idx}"))

        if translate_footnotes and "word/footnotes.xml" in entry_set:
            story_parts.append(("word/footnotes.xml", "footnote", "Footnotes"))
        if translate_footnotes and "word/endnotes.xml" in entry_set:
            story_parts.append(("word/endnotes.xml", "endnote", "Endnotes"))
        if translate_comments and "word/comments.xml" in entry_set:
            story_parts.append(("word/comments.xml", "comment", "Comments"))

        for part_name, story_kind, story_label in story_parts:
            root = safe_xml_fromstring(
                zf.read(part_name),
                part_name,
                max_bytes=settings.max_single_xml_bytes,
                max_depth=settings.max_xml_depth,
            )
            hyperlink_targets = _load_hyperlink_targets(zf, part_name, settings)

            def _process_paragraph(
                p_el: etree._Element,
                structural_path: str,
                breadcrumb: str,
                extra_locator: dict[str, Any] | None = None,
            ) -> None:
                nonlocal node_order, global_seg_ordinal
                extracted = _extract_paragraph_tagged(p_el, hyperlink_targets, warnings, part_name)
                if extracted is None:
                    return
                tagged_para, para_tag_registry, blueprint_meta = extracted
                seg_pieces = segment_paragraph_tagged(
                    tagged_para,
                    locale=source_locale,
                    profile_version=segmentation_profile_version,
                )
                if not seg_pieces:
                    return

                style_meta = _extract_paragraph_style_metadata(p_el)
                dom_path = _element_dom_index_path(root, p_el)

                # Serialize paragraph-level tag registry for deterministic export reconstruction
                serialized_para_tags = {
                    code: {
                        "tag_code": spec.tag_code,
                        "kind": spec.kind,
                        "display_label": spec.display_label,
                        "native_ref": spec.native_ref,
                        "protected_text": spec.protected_text,
                    }
                    for code, spec in para_tag_registry.items()
                }

                locator: dict[str, Any] = {
                    "part_name": part_name,
                    "story_kind": story_kind,
                    "structural_path": structural_path,
                    "dom_index_path": dom_path,
                    "inter_segment_glues": [sp.following_glue for sp in seg_pieces],
                    "paragraph_blueprint": blueprint_meta,
                    "paragraph_tag_registry": serialized_para_tags,
                    **style_meta,
                }
                if extra_locator:
                    locator.update(extra_locator)

                node_data = ExtractedNodeData(
                    order_index=node_order,
                    node_type="textbox_paragraph" if extra_locator and extra_locator.get("in_textbox") else "paragraph",
                    story_kind=story_kind,
                    part_name=part_name,
                    structural_path=structural_path,
                    breadcrumb=breadcrumb,
                    locator_json=locator,
                    translatable=True,
                )
                node_order += 1

                for ord_in_node, piece in enumerate(seg_pieces):
                    global_seg_ordinal += 1
                    seg_tags = _build_segment_tag_specs(piece.tagged_text, para_tag_registry)
                    plain = render_plain_text(piece.tagged_text, para_tag_registry)
                    norm = normalize_for_matching(plain, source_locale)
                    words, chars = count_words_and_chars(plain)
                    nkey = compute_natural_key(
                        part_name=part_name,
                        structural_path=structural_path,
                        ordinal_in_node=ord_in_node,
                        segmentation_profile_version=segmentation_profile_version,
                    )
                    node_data.segments.append(
                        ExtractedSegmentData(
                            ordinal=global_seg_ordinal,
                            ordinal_in_node=ord_in_node,
                            following_glue=piece.following_glue,
                            natural_key=nkey,
                            source_text=piece.tagged_text,
                            source_plain=plain,
                            source_norm=norm,
                            source_hash=compute_source_hash(norm),
                            context_hash="",  # Populated once neighbour segments are finalized
                            tag_signature=compute_tag_signature(piece.tagged_text),
                            word_count=words,
                            char_count=chars,
                            tags=seg_tags,
                        )
                    )

                nodes.append(node_data)

                # Also extract any modern DrawingML textboxes (<wps:txbx>/<w:txbxContent>) inside this paragraph
                # while recording mc:Fallback parallel paths so textboxes are translated once and synced cleanly!
                txbx_idx = 0
                for alt_el in p_el.iter(MC + "AlternateContent"):
                    choice_el = alt_el.find(MC + "Choice")
                    fallback_el = alt_el.find(MC + "Fallback")
                    if choice_el is None:
                        continue
                    choice_txbx = choice_el.find(".//" + WPS + "txbx/" + W + "txbxContent")
                    if choice_txbx is None:
                        continue
                    fb_txbx = (
                        fallback_el.find(".//" + W + "txbxContent")
                        if fallback_el is not None
                        else None
                    )
                    choice_paras = choice_txbx.findall(W + "p")
                    fb_paras = fb_txbx.findall(W + "p") if fb_txbx is not None else []
                    for tp_i, tp_el in enumerate(choice_paras):
                        fb_dom_path = (
                            _element_dom_index_path(root, fb_paras[tp_i])
                            if tp_i < len(fb_paras)
                            else None
                        )
                        _process_paragraph(
                            tp_el,
                            f"{structural_path}/txbx[{txbx_idx}]/p[{tp_i}]",
                            f"{breadcrumb} > TextBox {txbx_idx + 1} P{tp_i + 1}",
                            extra_locator={
                                "in_textbox": True,
                                "fallback_dom_index_path": fb_dom_path,
                            },
                        )
                    txbx_idx += 1

                # Direct wps:txbx not wrapped in mc:AlternateContent
                for direct_txbx in p_el.findall(".//" + WPS + "txbx/" + W + "txbxContent"):
                    has_alt_ancestor = any(
                        anc.tag == MC + "AlternateContent" for anc in direct_txbx.iterancestors()
                    )
                    if has_alt_ancestor:
                        continue
                    for tp_i, tp_el in enumerate(direct_txbx.findall(W + "p")):
                        _process_paragraph(
                            tp_el,
                            f"{structural_path}/txbx[{txbx_idx}]/p[{tp_i}]",
                            f"{breadcrumb} > TextBox {txbx_idx + 1} P{tp_i + 1}",
                            extra_locator={"in_textbox": True, "fallback_dom_index_path": None},
                        )
                    txbx_idx += 1

            def _walk_block_container(
                container: etree._Element,
                path_prefix: str,
                crumb_prefix: str,
                table_ctx: dict[str, Any] | None = None,
            ) -> None:
                p_idx = 0
                tbl_idx = 0
                sdt_idx = 0
                for child in container:
                    if child.tag == W + "p":
                        _process_paragraph(
                            child,
                            f"{path_prefix}/p[{p_idx}]",
                            f"{crumb_prefix} > P{p_idx + 1}",
                            extra_locator=table_ctx,
                        )
                        p_idx += 1
                    elif child.tag == W + "tbl":
                        rows = child.findall(W + "tr")
                        for r_i, row_el in enumerate(rows):
                            cells = row_el.findall(W + "tc")
                            for c_i, cell_el in enumerate(cells):
                                tc_pr = cell_el.find(W + "tcPr")
                                grid_span = 1
                                v_merge = None
                                if tc_pr is not None:
                                    gs_el = tc_pr.find(W + "gridSpan")
                                    if gs_el is not None:
                                        try:
                                            grid_span = int(
                                                gs_el.attrib.get(W + "val") or gs_el.attrib.get("val") or "1"
                                            )
                                        except ValueError:
                                            grid_span = 1
                                    vm_el = tc_pr.find(W + "vMerge")
                                    if vm_el is not None:
                                        v_merge = vm_el.attrib.get(W + "val") or vm_el.attrib.get("val") or "continue"
                                cell_meta = {
                                    "in_table": True,
                                    "table_index": tbl_idx,
                                    "row_index": r_i,
                                    "cell_index": c_i,
                                    "grid_span": grid_span,
                                    "v_merge": v_merge,
                                }
                                _walk_block_container(
                                    cell_el,
                                    f"{path_prefix}/tbl[{tbl_idx}]/tr[{r_i}]/tc[{c_i}]",
                                    f"{crumb_prefix} > Table {tbl_idx + 1} (R{r_i + 1},C{c_i + 1})",
                                    table_ctx=cell_meta,
                                )
                        tbl_idx += 1
                    elif child.tag == W + "sdt":
                        sdt_content = child.find(W + "sdtContent")
                        if sdt_content is not None:
                            _walk_block_container(
                                sdt_content,
                                f"{path_prefix}/sdt[{sdt_idx}]",
                                f"{crumb_prefix} > Control {sdt_idx + 1}",
                                table_ctx=table_ctx,
                            )
                        sdt_idx += 1

            if story_kind == "body":
                body_el = root.find(W + "body")
                if body_el is not None:
                    _walk_block_container(body_el, "body", story_label)
            elif story_kind in {"header", "footer"}:
                _walk_block_container(root, story_kind, story_label)
            elif story_kind in {"footnote", "endnote"}:
                item_tag = W + ("footnote" if story_kind == "footnote" else "endnote")
                for note_el in root.findall(item_tag):
                    ntype = note_el.attrib.get(W + "type") or note_el.attrib.get("type") or ""
                    if ntype in _SYSTEM_NOTE_TYPES:
                        continue
                    nid = note_el.attrib.get(W + "id") or note_el.attrib.get("id") or "0"
                    _walk_block_container(
                        note_el,
                        f"{story_kind}[@id='{nid}']",
                        f"{story_label} #{nid}",
                    )
            elif story_kind == "comment":
                for comm_el in root.findall(W + "comment"):
                    cid = comm_el.attrib.get(W + "id") or comm_el.attrib.get("id") or "0"
                    author = comm_el.attrib.get(W + "author") or comm_el.attrib.get("author") or ""
                    label_suffix = f" ({author})" if author else ""
                    _walk_block_container(
                        comm_el,
                        f"comment[@id='{cid}']",
                        f"Comment #{cid}{label_suffix}",
                    )

    # Deduplicate warning entries by (code, part_name)
    dedup_warnings: list[dict[str, Any]] = []
    seen_warn_keys: set[tuple[str, str]] = set()
    for w_item in warnings:
        wkey = (str(w_item.get("code")), str(w_item.get("part_name")))
        if wkey not in seen_warn_keys:
            seen_warn_keys.add(wkey)
            dedup_warnings.append(w_item)

    segment_with_node = [(nd, seg) for nd in nodes for seg in nd.segments]
    all_segments = [seg for _, seg in segment_with_node]
    if not all_segments:
        raise CatDomainError(
            DiagnosticErrorCode.DOCX_NO_TRANSLATABLE_CONTENT,
            "The uploaded .docx package contains no translatable text segments.",
            stage=ProcessingStage.SEGMENT_EXTRACT,
            recovery_hint="Verify that the document contains editable text rather than scanned images only.",
        )

    # Compute 101% context_hash using previous & next normalized segments + structural_path
    for i, (parent_node, seg) in enumerate(segment_with_node):
        prev_norm = all_segments[i - 1].source_norm if i > 0 else None
        next_norm = all_segments[i + 1].source_norm if i + 1 < len(all_segments) else None
        seg.context_hash = compute_context_hash(
            seg.source_norm,
            prev_norm,
            next_norm,
            structural_context=f"{parent_node.part_name}:{parent_node.story_kind}",
        )

    total_words = sum(s.word_count for s in all_segments)
    total_chars = sum(s.char_count for s in all_segments)
    stories_present = sorted({nd.story_kind for nd in nodes})

    return ParsedDocxResult(
        detected=detected,
        nodes=nodes,
        warnings=dedup_warnings,
        stats={
            "total_nodes": len(nodes),
            "total_segments": len(all_segments),
            "total_words": total_words,
            "total_chars": total_chars,
            "stories_extracted": stories_present,
        },
    )
