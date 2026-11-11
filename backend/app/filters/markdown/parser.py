"""Span-slicing Markdown (CommonMark + GFM + Frontmatter) parser and inline-tag mapper.

Implements Report §11.5, §12, §13, and §24.1:
- Preserves fenced code blocks (` ``` ` / ` ~~~ `), inline backtick code spans, link/image URLs,
  list markers, blockquote prefixes, ATX heading levels, GFM pipe tables, and YAML frontmatter
  keys byte-for-byte on untouched regions
- Maps inline code spans (`` `cmd` ``) to protected `<phN/>` placeholders
- Maps `[Link text](url)` and `![Alt text](url)` to paired `<gN>...</gN>` tags keeping URLs
  safely outside the editable target string
- Maps `**bold**`, `*italic*`, and `~~strike~~` to paired `<gN>...</gN>` formatting tags
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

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
from app.security.archive_guard import validate_utf8_text_document_safety
from app.segmentation.srx_segmenter import PROFILE_VERSION_DEFAULT

TRANSLATABLE_FRONTMATTER_KEYS = {
    "title",
    "subtitle",
    "description",
    "summary",
    "excerpt",
    "tagline",
}

_FENCE_OPEN_RE = re.compile(r"^(\s*)(`{3,}|~{3,})(.*)$")
_HR_RE = re.compile(r"^\s*(?:-\s*-\s*-[- ]*|\*\s*\*\s*\*[* ]*|_\s*_\s*_[_ ]*)\s*$")
_ATX_HEADING_RE = re.compile(r"^(\s*#{1,6}\s+)(.*?)(\s+#+\s*|\s+\{#[-A-Za-z0-9_:]+\}\s*)?$")
_LIST_ITEM_RE = re.compile(r"^(\s*(?:[-*+]|\d+[.)])\s+(?:\[[ xX]\]\s+)?)(.+)$")
_BLOCKQUOTE_RE = re.compile(r"^(\s*>\s?)(.*)$")
_REF_LINK_DEF_RE = re.compile(r'^\s*\[[^\]]+\]:\s*\S+(?:\s+["\x27(].*["\x27)])?\s*$')
_TABLE_SEP_CELL_RE = re.compile(r"^:?-{2,}:?$")
_YAML_KV_RE = re.compile(r"^([A-Za-z0-9_-]+)\s*:\s*(.+?)\s*$")
_YAML_NON_PROSE_SCALAR_RE = re.compile(
    r"^(?:[|>][-+]?\d*|null|~|true|false|\[\]|\{\})$",
    re.IGNORECASE,
)

# Ordered inline Markdown patterns:
# 0. Backslash-escaped CommonMark punctuation (\*, \[, \], \`, \_, \|, \\, etc.)
# 1. Code span (`...` or ``...``)
# 2. Image ![alt](url)
# 3. Link [text](url)
# 4. Autolink <https://...>
# 5. Inline HTML void <br> / <br/> / <hr/>
# 6. Bold **...** or __...__
# 7. Strikethrough ~~...~~
# 8. Italic *...* or word-bounded _..._
_INLINE_MD_TOKEN_RE = re.compile(
    r"(?P<escaped>\\[\\`*{}\[\]()#+\-.!_~|<>])"
    r"|(?P<codespan>`+[^`\n]+?`+)"
    r"|(?P<image>!\[(?P<img_alt>[^\]]*)\](?P<img_dest>\([^)\n]+\)))"
    r"|(?P<link>\[(?P<link_txt>[^\]]+)\](?P<link_dest>\([^)\n]+\)))"
    r"|(?P<autolink><https?://[^>\s]+>)"
    r"|(?P<htmlbr><br\s*/?>)"
    r"|(?P<bold>\*\*(?=\S)(?P<b1>.+?)(?<=\S)\*\*|__(?=\S)(?P<b2>.+?)(?<=\S)__)"
    r"|(?P<strike>~~(?=\S)(?P<s1>.+?)(?<=\S)~~)"
    r"|(?P<italic>(?<!\*)\*(?=\S)(?P<i1>[^*\n]+?)(?<=\S)\*(?!\*)|(?<![A-Za-z0-9])_(?=\S)(?P<i2>[^_\n]+?)(?<=\S)_(?![A-Za-z0-9]))"
)


def extract_fenced_code_blocks(text: str) -> list[str]:
    """Return exact raw substrings of all fenced code blocks for post-export integrity checks."""
    blocks: list[str] = []
    lines = text.splitlines(keepends=True)
    in_fence = False
    fence_char = ""
    fence_len = 0
    buf: list[str] = []
    for line in lines:
        stripped = line.rstrip("\r\n")
        if not in_fence:
            m = _FENCE_OPEN_RE.match(stripped)
            if m:
                in_fence = True
                marker = m.group(2)
                fence_char = marker[0]
                fence_len = len(marker)
                buf = [line]
        else:
            buf.append(line)
            s_trim = stripped.lstrip()
            if s_trim.startswith(fence_char * fence_len) and set(s_trim.rstrip()) <= {fence_char}:
                in_fence = False
                blocks.append("".join(buf))
                buf = []
    if in_fence and buf:
        blocks.append("".join(buf))
    return blocks


def convert_markdown_inline_to_tagged(
    raw_inline: str,
    tag_registry: dict[str, TagSpec],
    counters: list[int],  # [g_seq, x_seq, ph_seq]
) -> str:
    """Recursively convert Markdown inline syntax into canonical CAT `<gN>`, `<xN/>`, `<phN/>` tags."""
    out: list[str] = []
    pos = 0

    for match in _INLINE_MD_TOKEN_RE.finditer(raw_inline):
        start, end = match.span()
        if start > pos:
            plain_chunk, counters[2] = protect_placeholders_in_text(
                raw_inline[pos:start],
                tag_registry,
                counters[2],
            )
            out.append(plain_chunk)

        if match.group("escaped"):
            raw_esc = match.group("escaped")
            code = f"ph{counters[2]}"
            counters[2] += 1
            tag_registry[code] = TagSpec(
                tag_code=code,
                kind="placeholder",
                pair_code=None,
                display_label=raw_esc,
                native_ref={"md_kind": "escaped", "raw": raw_esc},
                protected_text=raw_esc,
            )
            out.append(f"<{code}/>")

        elif match.group("codespan"):
            raw_cs = match.group("codespan")
            code = f"ph{counters[2]}"
            counters[2] += 1
            tag_registry[code] = TagSpec(
                tag_code=code,
                kind="placeholder",
                pair_code=None,
                display_label=raw_cs[:28],
                native_ref={"md_kind": "code_span", "raw": raw_cs},
                protected_text=raw_cs,
            )
            out.append(f"<{code}/>")

        elif match.group("image"):
            alt_txt = match.group("img_alt") or ""
            dest = match.group("img_dest")
            if alt_txt.strip():
                inner = convert_markdown_inline_to_tagged(alt_txt, tag_registry, counters)
                code = f"g{counters[0]}"
                counters[0] += 1
                tag_registry[code] = TagSpec(
                    tag_code=code,
                    kind="open",
                    pair_code=code,
                    display_label="img",
                    native_ref={"md_kind": "image", "dest": dest},
                )
                out.append(f"<{code}>{inner}</{code}>")
            else:
                raw_img = match.group("image")
                code = f"x{counters[1]}"
                counters[1] += 1
                tag_registry[code] = TagSpec(
                    tag_code=code,
                    kind="standalone",
                    pair_code=None,
                    display_label="img",
                    native_ref={"md_kind": "raw_image", "raw": raw_img},
                )
                out.append(f"<{code}/>")

        elif match.group("link"):
            ltxt = match.group("link_txt")
            dest = match.group("link_dest")
            inner = convert_markdown_inline_to_tagged(ltxt, tag_registry, counters)
            code = f"g{counters[0]}"
            counters[0] += 1
            tag_registry[code] = TagSpec(
                tag_code=code,
                kind="open",
                pair_code=code,
                display_label="link",
                native_ref={"md_kind": "link", "dest": dest},
            )
            out.append(f"<{code}>{inner}</{code}>")

        elif match.group("autolink"):
            raw_al = match.group("autolink")
            code = f"ph{counters[2]}"
            counters[2] += 1
            tag_registry[code] = TagSpec(
                tag_code=code,
                kind="placeholder",
                pair_code=None,
                display_label=raw_al[:28],
                native_ref={"md_kind": "autolink", "raw": raw_al},
                protected_text=raw_al,
            )
            out.append(f"<{code}/>")

        elif match.group("htmlbr"):
            raw_br = match.group("htmlbr")
            code = f"x{counters[1]}"
            counters[1] += 1
            tag_registry[code] = TagSpec(
                tag_code=code,
                kind="standalone",
                pair_code=None,
                display_label="br",
                native_ref={"md_kind": "html_br", "raw": raw_br},
            )
            out.append(f"<{code}/>")

        elif match.group("bold"):
            raw_b = match.group("bold")
            marker = "**" if raw_b.startswith("**") else "__"
            inner_raw = match.group("b1") if marker == "**" else match.group("b2")
            inner = convert_markdown_inline_to_tagged(inner_raw, tag_registry, counters)
            code = f"g{counters[0]}"
            counters[0] += 1
            tag_registry[code] = TagSpec(
                tag_code=code,
                kind="open",
                pair_code=code,
                display_label="bold",
                native_ref={"md_kind": "emphasis", "marker": marker},
            )
            out.append(f"<{code}>{inner}</{code}>")

        elif match.group("strike"):
            inner = convert_markdown_inline_to_tagged(match.group("s1"), tag_registry, counters)
            code = f"g{counters[0]}"
            counters[0] += 1
            tag_registry[code] = TagSpec(
                tag_code=code,
                kind="open",
                pair_code=code,
                display_label="strike",
                native_ref={"md_kind": "emphasis", "marker": "~~"},
            )
            out.append(f"<{code}>{inner}</{code}>")

        elif match.group("italic"):
            raw_i = match.group("italic")
            marker = "*" if raw_i.startswith("*") else "_"
            inner_raw = match.group("i1") if marker == "*" else match.group("i2")
            inner = convert_markdown_inline_to_tagged(inner_raw, tag_registry, counters)
            code = f"g{counters[0]}"
            counters[0] += 1
            tag_registry[code] = TagSpec(
                tag_code=code,
                kind="open",
                pair_code=code,
                display_label="italic",
                native_ref={"md_kind": "emphasis", "marker": marker},
            )
            out.append(f"<{code}>{inner}</{code}>")

        pos = end

    if pos < len(raw_inline):
        tail_chunk, counters[2] = protect_placeholders_in_text(
            raw_inline[pos:],
            tag_registry,
            counters[2],
        )
        out.append(tail_chunk)

    return "".join(out)


def _split_pipe_row_spans(line_no_nl: str, line_abs_offset: int) -> list[tuple[int, int, str]]:
    """Split a GFM pipe table row into `(abs_start, abs_end, trimmed_cell_text)` spans."""
    s = line_no_nl
    n = len(s)
    idx = 0
    while idx < n and s[idx].isspace():
        idx += 1
    if idx < n and s[idx] == "|":
        idx += 1

    end_limit = n
    while end_limit > idx and s[end_limit - 1].isspace():
        end_limit -= 1
    if end_limit > idx and s[end_limit - 1] == "|" and (end_limit - 2 < idx or s[end_limit - 2] != "\\"):
        end_limit -= 1

    cells: list[tuple[int, int, str]] = []
    cell_start = idx
    cur = idx
    while cur < end_limit:
        if s[cur] == "|" and (cur == 0 or s[cur - 1] != "\\"):
            raw_cell = s[cell_start:cur]
            l_trim = len(raw_cell) - len(raw_cell.lstrip())
            r_trim = len(raw_cell) - len(raw_cell.rstrip())
            trimmed = raw_cell.strip()
            if trimmed:
                cells.append((line_abs_offset + cell_start + l_trim, line_abs_offset + cur - r_trim, trimmed))
            else:
                cells.append((line_abs_offset + cell_start, line_abs_offset + cur, ""))
            cell_start = cur + 1
        cur += 1

    raw_last = s[cell_start:end_limit]
    l_trim = len(raw_last) - len(raw_last.lstrip())
    r_trim = len(raw_last) - len(raw_last.rstrip())
    trimmed_last = raw_last.strip()
    if trimmed_last:
        cells.append((line_abs_offset + cell_start + l_trim, line_abs_offset + end_limit - r_trim, trimmed_last))
    else:
        cells.append((line_abs_offset + cell_start, line_abs_offset + end_limit, ""))
    return cells


def _is_table_separator_line(line_no_nl: str) -> bool:
    if "|" not in line_no_nl:
        return False
    cells = _split_pipe_row_spans(line_no_nl, 0)
    return bool(cells) and all(bool(_TABLE_SEP_CELL_RE.match(c[2])) for c in cells if c[2] != "") and any(
        c[2] != "" for c in cells
    )


def parse_markdown_document(
    file_path: Path,
    filename: str,
    *,
    source_locale: str,
    segmentation_profile_version: str = PROFILE_VERSION_DEFAULT,
    extraction_options: dict[str, Any] | None = None,
    settings: Settings,
) -> ParsedDocxResult:
    """Parse a validated Markdown (`.md` / `.markdown`) file into structural nodes and segments."""
    _ = extraction_options
    detected = detect_and_validate_document(file_path, filename, settings)
    text, had_bom, _raw = validate_utf8_text_document_safety(file_path, filename, settings)

    # Build line table with exact character start offsets
    lines_with_ends = text.splitlines(keepends=True)
    line_records: list[tuple[int, str, str]] = []  # (abs_start, line_no_nl, full_line)
    cursor = 0
    for full_line in lines_with_ends:
        no_nl = full_line.rstrip("\r\n")
        line_records.append((cursor, no_nl, full_line))
        cursor += len(full_line)

    nodes: list[ExtractedNodeData] = []
    warnings: list[dict[str, Any]] = []
    node_order = 0
    global_seg_ordinal = 0

    def _emit_md_span(
        *,
        raw_span: str,
        span_start: int,
        span_end: int,
        node_type: str,
        story_kind: str,
        structural_path: str,
        breadcrumb: str,
        kind: str,
        segment_sentences: bool = True,
        extra_locator: dict[str, Any] | None = None,
    ) -> None:
        nonlocal node_order, global_seg_ordinal
        if not raw_span.strip():
            return
        tag_reg: dict[str, TagSpec] = {}
        tagged_str = convert_markdown_inline_to_tagged(raw_span, tag_reg, [1, 1, 1])
        if not tagged_str.strip():
            return

        leading_ws = tagged_str[: len(tagged_str) - len(tagged_str.lstrip())]
        trailing_ws = tagged_str[len(tagged_str.rstrip()) :]
        core_tagged = tagged_str.strip()
        segs, glue_plan, global_seg_ordinal = build_segments_for_tagged_block(
            tagged_block_text=core_tagged,
            tag_registry=tag_reg,
            part_name=filename,
            structural_path=structural_path,
            source_locale=source_locale,
            segmentation_profile_version=segmentation_profile_version,
            starting_global_ordinal=global_seg_ordinal,
            segment_sentences=segment_sentences,
        )
        if not segs:
            return

        loc: dict[str, Any] = {
            "kind": kind,
            "span_start": span_start,
            "span_end": span_end,
            "had_bom": had_bom,
            "leading_ws": leading_ws,
            "trailing_ws": trailing_ws,
            "glue_plan": glue_plan,
            "tag_registry": serialize_tag_registry(tag_reg),
        }
        if extra_locator:
            loc.update(extra_locator)

        node_order += 1
        nodes.append(
            ExtractedNodeData(
                order_index=node_order,
                node_type=node_type,
                story_kind=story_kind,
                part_name=filename,
                structural_path=structural_path,
                breadcrumb=breadcrumb,
                locator_json=loc,
                translatable=True,
                segments=segs,
            )
        )

    idx = 0
    total_lines = len(line_records)

    # 1. Optional YAML frontmatter at top of file
    if total_lines >= 3 and line_records[0][1].strip() == "---":
        fm_end = None
        for scan_i in range(1, total_lines):
            if line_records[scan_i][1].strip() in {"---", "..."}:
                fm_end = scan_i
                break
        if fm_end is not None:
            for fm_i in range(1, fm_end):
                abs_s, no_nl, _ = line_records[fm_i]
                m_kv = _YAML_KV_RE.match(no_nl)
                if not m_kv:
                    continue
                key_name = m_kv.group(1)
                if key_name.lower() not in TRANSLATABLE_FRONTMATTER_KEYS:
                    continue
                val_raw = m_kv.group(2)
                if _YAML_NON_PROSE_SCALAR_RE.match(val_raw.strip()):
                    continue
                val_offset_in_line = m_kv.start(2)
                quote_char = ""
                if len(val_raw) >= 2 and val_raw[0] == val_raw[-1] and val_raw[0] in {'"', "'"}:
                    quote_char = val_raw[0]
                    inner_val = val_raw[1:-1]
                    v_start = abs_s + val_offset_in_line + 1
                    v_end = abs_s + val_offset_in_line + len(val_raw) - 1
                else:
                    inner_val = val_raw
                    v_start = abs_s + val_offset_in_line
                    v_end = abs_s + val_offset_in_line + len(val_raw)
                if not any(ch.isalpha() for ch in inner_val):
                    continue
                _emit_md_span(
                    raw_span=inner_val,
                    span_start=v_start,
                    span_end=v_end,
                    node_type="metadata",
                    story_kind="frontmatter",
                    structural_path=f"frontmatter/{key_name}",
                    breadcrumb=f"Frontmatter · {key_name}",
                    kind="md_frontmatter",
                    segment_sentences=False,
                    extra_locator={"quote_char": quote_char},
                )
            idx = fm_end + 1

    heading_idx = 0
    para_idx = 0
    list_idx = 0
    quote_idx = 0
    table_idx = 0

    while idx < total_lines:
        abs_s, no_nl, _full = line_records[idx]
        stripped = no_nl.strip()

        # Blank lines or horizontal rules
        if not stripped or _HR_RE.match(no_nl) or _REF_LINK_DEF_RE.match(no_nl):
            idx += 1
            continue

        # Fenced code blocks (` ``` ` or ` ~~~ `) -> skip completely!
        m_fence = _FENCE_OPEN_RE.match(no_nl)
        if m_fence:
            marker = m_fence.group(2)
            f_char = marker[0]
            f_len = len(marker)
            idx += 1
            while idx < total_lines:
                s_line = line_records[idx][1].lstrip()
                idx += 1
                if s_line.startswith(f_char * f_len) and set(s_line.rstrip()) <= {f_char}:
                    break
            continue

        # HTML raw script/style/comment block
        if stripped.lower().startswith(("<script", "<style", "<!--")):
            end_tok = "</script>" if stripped.lower().startswith("<script") else (
                "</style>" if stripped.lower().startswith("<style") else "-->"
            )
            while idx < total_lines:
                cur_low = line_records[idx][1].lower()
                idx += 1
                if end_tok in cur_low:
                    break
            continue

        # ATX Heading (# .. ######)
        m_head = _ATX_HEADING_RE.match(no_nl)
        if m_head:
            prefix, content, _suffix = m_head.group(1), m_head.group(2), m_head.group(3) or ""
            hashes = prefix.strip()
            h_level = min(6, max(1, len(hashes)))
            c_start = abs_s + m_head.start(2)
            c_end = abs_s + m_head.end(2)
            _emit_md_span(
                raw_span=content,
                span_start=c_start,
                span_end=c_end,
                node_type="heading",
                story_kind="markdown",
                structural_path=f"md/heading[{heading_idx}]",
                breadcrumb=f"Heading {h_level} (#{heading_idx + 1})",
                kind="md_heading",
                segment_sentences=True,
                extra_locator={"p_style": f"Heading{h_level}"},
            )
            heading_idx += 1
            idx += 1
            continue

        # GFM Pipe Table (header line followed by separator line `| --- | --- |`)
        if "|" in no_nl and (idx + 1 < total_lines) and _is_table_separator_line(line_records[idx + 1][1]):
            cur_tbl = table_idx
            table_idx += 1
            # Header row at idx
            hdr_cells = _split_pipe_row_spans(no_nl, abs_s)
            for c_i, (cs, ce, ctxt) in enumerate(hdr_cells):
                if ctxt:
                    _emit_md_span(
                        raw_span=ctxt.replace("\\|", "|"),
                        span_start=cs,
                        span_end=ce,
                        node_type="table_cell",
                        story_kind="table",
                        structural_path=f"md/table[{cur_tbl}]/row[0]/cell[{c_i}]",
                        breadcrumb=f"Table {cur_tbl + 1} (R1,C{c_i + 1})",
                        kind="md_table_cell",
                        segment_sentences=True,
                        extra_locator={
                            "in_table": True,
                            "table_index": cur_tbl,
                            "row_index": 0,
                            "cell_index": c_i,
                            "grid_span": 1,
                        },
                    )
            idx += 2  # Skip header + separator row
            row_num = 1
            while idx < total_lines:
                r_abs, r_no_nl, _ = line_records[idx]
                if not r_no_nl.strip() or "|" not in r_no_nl or _FENCE_OPEN_RE.match(r_no_nl):
                    break
                row_cells = _split_pipe_row_spans(r_no_nl, r_abs)
                for c_i, (cs, ce, ctxt) in enumerate(row_cells):
                    if ctxt:
                        _emit_md_span(
                            raw_span=ctxt.replace("\\|", "|"),
                            span_start=cs,
                            span_end=ce,
                            node_type="table_cell",
                            story_kind="table",
                            structural_path=f"md/table[{cur_tbl}]/row[{row_num}]/cell[{c_i}]",
                            breadcrumb=f"Table {cur_tbl + 1} (R{row_num + 1},C{c_i + 1})",
                            kind="md_table_cell",
                            segment_sentences=True,
                            extra_locator={
                                "in_table": True,
                                "table_index": cur_tbl,
                                "row_index": row_num,
                                "cell_index": c_i,
                                "grid_span": 1,
                            },
                        )
                row_num += 1
                idx += 1
            continue

        # Blockquote (`> ...`)
        m_bq = _BLOCKQUOTE_RE.match(no_nl)
        if m_bq:
            bq_prefix = m_bq.group(1)
            c_start = abs_s + m_bq.start(2)
            c_end = abs_s + m_bq.end(2)
            _emit_md_span(
                raw_span=m_bq.group(2),
                span_start=c_start,
                span_end=c_end,
                node_type="blockquote",
                story_kind="markdown",
                structural_path=f"md/blockquote[{quote_idx}]",
                breadcrumb=f"Blockquote #{quote_idx + 1}",
                kind="md_blockquote",
                extra_locator={"line_prefix": bq_prefix},
            )
            quote_idx += 1
            idx += 1
            continue

        # Bullet / Ordered / Task List Item
        m_li = _LIST_ITEM_RE.match(no_nl)
        if m_li:
            c_start = abs_s + m_li.start(2)
            c_end = abs_s + m_li.end(2)
            _emit_md_span(
                raw_span=m_li.group(2),
                span_start=c_start,
                span_end=c_end,
                node_type="list_item",
                story_kind="markdown",
                structural_path=f"md/list_item[{list_idx}]",
                breadcrumb=f"List Item #{list_idx + 1}",
                kind="md_list_item",
                extra_locator={"is_list_item": True},
            )
            list_idx += 1
            idx += 1
            continue

        # Contiguous prose paragraph
        p_start_line = idx
        p_end_line = idx
        while p_end_line + 1 < total_lines:
            nxt_no_nl = line_records[p_end_line + 1][1]
            nxt_strip = nxt_no_nl.strip()
            if (
                not nxt_strip
                or _HR_RE.match(nxt_no_nl)
                or _FENCE_OPEN_RE.match(nxt_no_nl)
                or _ATX_HEADING_RE.match(nxt_no_nl)
                or _BLOCKQUOTE_RE.match(nxt_no_nl)
                or _LIST_ITEM_RE.match(nxt_no_nl)
                or _REF_LINK_DEF_RE.match(nxt_no_nl)
                or (
                    "|" in nxt_no_nl
                    and (p_end_line + 2 < total_lines)
                    and _is_table_separator_line(line_records[p_end_line + 2][1])
                )
            ):
                break
            p_end_line += 1

        span_start = line_records[p_start_line][0]
        last_abs, last_no_nl, _ = line_records[p_end_line]
        span_end = last_abs + len(last_no_nl)
        raw_para = text[span_start:span_end]
        _emit_md_span(
            raw_span=raw_para,
            span_start=span_start,
            span_end=span_end,
            node_type="paragraph",
            story_kind="markdown",
            structural_path=f"md/p[{para_idx}]",
            breadcrumb=f"Paragraph #{para_idx + 1}",
            kind="md_paragraph",
        )
        para_idx += 1
        idx = p_end_line + 1

    return finalize_parsed_document(
        detected=detected,
        nodes=nodes,
        warnings=warnings,
    )
