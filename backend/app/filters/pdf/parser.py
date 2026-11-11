"""Tiered PDF Extraction Filter (`pdf-tiered-v1`, Report §10.1–10.4).

Implements:
- **Tier 1 (Native Embedded Text):** Uses `pdfplumber` (`pdfminer.six`) + `pypdf` security/Tr-mode
  inventory to extract characters, words, lines, blocks, coordinates, font metadata, inline bold/italic
  spans, placeholders, and structurally evidenced bordered tables without rasterizing native pages.
- **Tier 2 (Isolated OCR Worker):** Delegates scanned/low-text or explicitly requested OCR pages to
  `OcrWorkerClientProtocol` (`tmu-ocr-worker`), preserving word/line bounding boxes, confidence scores,
  and Tesseract engine/language pack provenance without ever silently substituting missing language packs.
- **Tier 3 (Hybrid Per-Page Selector & Duplicate-Layer Suppression):** Evaluates each page independently
  (`native`, `ocr`, `hybrid`), suppresses pre-existing invisible `Tr 3` scan OCR text layers when fresh
  OCR runs, deduplicates spatially overlapping native/OCR blocks, and preserves logical Unicode reading
  order for RTL scripts (`fa-AF`, `ps-AF`, `ar`).

Coordinate convention (`coord_origin = 'top_left_pt'`):
- Upright page dimensions `(width_pt, height_pt)` in PDF points (`1 pt = 1/72 inch`).
- Every `bbox` is `[x0, top, x1, bottom]` measured from top-left `(0, 0)` with `x0 <= x1`, `top <= bottom`.
"""

from __future__ import annotations

import re
import statistics
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pdfplumber

from app.config import Settings
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.domain.tags import TagSpec
from app.filters.base import (
    build_segments_for_tagged_block,
    finalize_parsed_document,
    protect_placeholders_in_text,
    serialize_tag_registry,
)
from app.filters.detector import DetectedDocumentPackage, detect_and_validate_document
from app.filters.docx.parser import ExtractedNodeData, ParsedDocxResult
from app.security.pdf_guard import ValidatedPdfPageGeometry, validate_pdf_document_safety
from app.segmentation.srx_segmenter import PROFILE_VERSION_DEFAULT
from app.services.ocr_worker_client import (
    OcrWorkerClientProtocol,
    build_ocr_worker_client,
)

_SUBSET_FONT_PREFIX_RE = re.compile(r"^[A-Z]{6}\+")
_LIST_MARKER_RE = re.compile(
    r"^(?:[•●◦▪▫–—\-*]\s+|(?:\(?\d{1,3}|[\u06F0-\u06F9]{1,3}|[\u0660-\u0669]{1,3}|[a-zA-Z])[.)]\s+)"
)


@dataclass
class ParsedPdfResult(ParsedDocxResult):
    """Extends `ParsedDocxResult` with structured per-page provenance for `PdfDocumentPage` rows."""

    pdf_pages: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class _LineSpanRun:
    text: str
    font_name: str
    font_size: float
    bold: bool
    italic: bool


@dataclass
class _ExtractedLine:
    raw_text: str
    normalized_text: str
    bbox: tuple[float, float, float, float]
    font_name: str
    font_size: float
    bold: bool
    italic: bool
    runs: list[_LineSpanRun]
    words: list[dict[str, Any]]
    provenance: str = "native"
    confidence_mean: float | None = None
    confidence_min: float | None = None


@dataclass
class _ExtractedBlock:
    block_kind: str  # "heading" | "paragraph" | "list_item" | "table_cell"
    heading_level: int | None
    raw_text: str
    normalized_text: str
    tagged_text: str
    tag_registry: dict[str, TagSpec]
    bbox: tuple[float, float, float, float]
    font_name: str
    font_size: float
    bold: bool
    italic: bool
    lines: list[_ExtractedLine]
    provenance: str  # "native" | "ocr"
    confidence_mean: float | None = None
    confidence_min: float | None = None
    table_coords: dict[str, int] | None = None


def _clean_font_name(raw_font: str | None) -> str:
    if not raw_font:
        return ""
    cleaned = _SUBSET_FONT_PREFIX_RE.sub("", str(raw_font).strip())
    return cleaned[:96]


def _font_flags(font_name: str) -> tuple[bool, bool]:
    low = font_name.lower()
    is_bold = any(tok in low for tok in ("bold", "black", "heavy", "demi", "semibold", "-bd"))
    is_italic = any(tok in low for tok in ("italic", "oblique", "-it", "boldit"))
    return is_bold, is_italic


def _has_presentation_forms(chars: list[dict[str, Any]]) -> bool:
    for c in chars:
        for ch in str(c.get("text") or ""):
            cp = ord(ch)
            if (0xFB50 <= cp <= 0xFDFF) or (0xFE70 <= cp <= 0xFEFF):
                return True
    return False


def _normalize_char_codepoint(ch: str) -> str:
    if not ch:
        return ""
    out: list[str] = []
    for c in ch:
        cp = ord(c)
        if (0xFB50 <= cp <= 0xFDFF) or (0xFE70 <= cp <= 0xFEFF):
            out.append(unicodedata.normalize("NFKC", c))
        else:
            out.append(c)
    return "".join(out)


def _order_line_chars_logically(chars: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Order PDF glyph boxes on a horizontal line into logical Unicode reading order.

    Never manually reverses logical Unicode strings:
    - Pure LTR lines sort left-to-right (`x0` ascending).
    - RTL (`R`/`AL`) lines inspect whether the PDF producer positioned glyphs visually along
      the X-axis right-to-left (`x0` decreasing or Arabic Presentation Forms) vs emitted
      unshaped logical characters left-to-right. When visually laid out, right-to-left reading
      order (`-x1`) is traversed while keeping contiguous embedded LTR/numeric (`L`, `EN`)
      runs ordered left-to-right (`+x0`).
    """
    if not chars:
        return []

    rtl_items = [
        c
        for c in chars
        if any(unicodedata.bidirectional(ch) in {"R", "AL"} for ch in str(c.get("text") or ""))
    ]
    if not rtl_items:
        return sorted(chars, key=lambda c: (round(float(c.get("x0", 0.0)), 2), round(float(c.get("top", 0.0)), 2)))

    dec_steps = 0
    inc_steps = 0
    for i in range(len(rtl_items) - 1):
        dx = float(rtl_items[i + 1].get("x0", 0.0)) - float(rtl_items[i].get("x0", 0.0))
        if dx < -0.5:
            dec_steps += 1
        elif dx > 0.5:
            inc_steps += 1

    if dec_steps >= inc_steps or _has_presentation_forms(rtl_items):
        visual_rtl = sorted(
            chars,
            key=lambda c: -round(0.5 * (float(c.get("x0", 0.0)) + float(c.get("x1", 0.0))), 2),
        )
        ordered: list[dict[str, Any]] = []
        buf_ltr: list[dict[str, Any]] = []
        for c in visual_rtl:
            txt = str(c.get("text") or "")
            btypes = {unicodedata.bidirectional(ch) for ch in txt if ch}
            if btypes and btypes.issubset({"L", "EN"}):
                buf_ltr.append(c)
            else:
                if buf_ltr:
                    ordered.extend(sorted(buf_ltr, key=lambda x: float(x.get("x0", 0.0))))
                    buf_ltr = []
                ordered.append(c)
        if buf_ltr:
            ordered.extend(sorted(buf_ltr, key=lambda x: float(x.get("x0", 0.0))))
        return ordered

    return list(chars)


def _build_line_from_chars(
    chars: list[dict[str, Any]],
    *,
    width_pt: float,
    height_pt: float,
) -> _ExtractedLine | None:
    ordered = _order_line_chars_logically(chars)
    if not ordered:
        return None

    raw_parts: list[str] = []
    norm_parts: list[str] = []
    runs: list[_LineSpanRun] = []
    words: list[dict[str, Any]] = []

    cur_word_chars: list[str] = []
    cur_word_boxes: list[tuple[float, float, float, float]] = []

    def _flush_word() -> None:
        if not cur_word_chars or not cur_word_boxes:
            cur_word_chars.clear()
            cur_word_boxes.clear()
            return
        w_txt = unicodedata.normalize("NFC", "".join(cur_word_chars)).strip()
        if w_txt:
            wx0 = round(max(0.0, min(b[0] for b in cur_word_boxes)), 2)
            wtop = round(max(0.0, min(b[1] for b in cur_word_boxes)), 2)
            wx1 = round(min(width_pt, max(b[2] for b in cur_word_boxes)), 2)
            wbot = round(min(height_pt, max(b[3] for b in cur_word_boxes)), 2)
            words.append(
                {
                    "text": w_txt,
                    "bbox": [wx0, wtop, wx1, wbot],
                    "confidence": None,
                }
            )
        cur_word_chars.clear()
        cur_word_boxes.clear()

    def _append_run_piece(piece: str, fn: str, fsz: float, bold: bool, italic: bool) -> None:
        if not piece:
            return
        if runs and runs[-1].bold == bold and runs[-1].italic == italic and runs[-1].font_name == fn:
            runs[-1].text += piece
        else:
            runs.append(
                _LineSpanRun(
                    text=piece,
                    font_name=fn,
                    font_size=fsz,
                    bold=bold,
                    italic=italic,
                )
            )

    for idx, c in enumerate(ordered):
        raw_ch = str(c.get("text") or "")
        if not raw_ch or raw_ch in {"\r", "\n", "\x00"}:
            continue
        norm_ch = _normalize_char_codepoint(raw_ch)
        fn = _clean_font_name(c.get("fontname"))
        fsz = round(float(c.get("size") or 10.0), 2)
        bold, italic = _font_flags(fn)
        cx0 = float(c.get("x0") or 0.0)
        ctop = float(c.get("top") or 0.0)
        cx1 = float(c.get("x1") or cx0)
        cbot = float(c.get("bottom") or ctop)

        if idx > 0:
            prev = ordered[idx - 1]
            prev_txt = str(prev.get("text") or "")
            if not prev_txt.isspace() and not raw_ch.isspace():
                avg_sz = max(4.0, (float(prev.get("size") or 10.0) + fsz) / 2.0)
                px0 = float(prev.get("x0") or 0.0)
                px1 = float(prev.get("x1") or px0)
                gap = max(cx0 - px1, px0 - cx1)
                if gap > avg_sz * 0.24:
                    raw_parts.append(" ")
                    norm_parts.append(" ")
                    _append_run_piece(" ", fn, fsz, bold, italic)
                    _flush_word()

        raw_parts.append(raw_ch)
        norm_parts.append(norm_ch)
        _append_run_piece(norm_ch, fn, fsz, bold, italic)
        if norm_ch.isspace():
            _flush_word()
        else:
            cur_word_chars.append(norm_ch)
            cur_word_boxes.append((cx0, ctop, cx1, cbot))

    _flush_word()

    raw_line = "".join(raw_parts).strip()
    norm_line = unicodedata.normalize("NFC", re.sub(r"[ \t]+", " ", "".join(norm_parts))).strip()
    if not norm_line:
        return None

    lx0 = round(max(0.0, min(float(c.get("x0") or 0.0) for c in ordered)), 2)
    ltop = round(max(0.0, min(float(c.get("top") or 0.0) for c in ordered)), 2)
    lx1 = round(min(width_pt, max(float(c.get("x1") or 0.0) for c in ordered)), 2)
    lbot = round(min(height_pt, max(float(c.get("bottom") or 0.0) for c in ordered)), 2)

    sizes = [float(c.get("size") or 10.0) for c in ordered if not str(c.get("text") or "").isspace()]
    dom_size = round(statistics.median(sizes), 2) if sizes else 10.0
    fonts = [_clean_font_name(c.get("fontname")) for c in ordered if not str(c.get("text") or "").isspace()]
    dom_font = max(set(fonts), key=fonts.count) if fonts else ""
    non_space_runs = [r for r in runs if r.text.strip()]
    all_bold = bool(non_space_runs) and all(r.bold for r in non_space_runs)
    all_italic = bool(non_space_runs) and all(r.italic for r in non_space_runs)

    return _ExtractedLine(
        raw_text=raw_line,
        normalized_text=norm_line,
        bbox=(min(lx0, lx1), min(ltop, lbot), max(lx0, lx1), max(ltop, lbot)),
        font_name=dom_font,
        font_size=dom_size,
        bold=all_bold,
        italic=all_italic,
        runs=runs,
        words=words,
        provenance="native",
    )


def _group_chars_into_lines(
    chars: list[dict[str, Any]],
    *,
    width_pt: float,
    height_pt: float,
) -> list[_ExtractedLine]:
    if not chars:
        return []
    # Group by vertical midpoint proximity while preserving stream order inside each line!
    buckets: list[tuple[float, float, list[dict[str, Any]]]] = []
    for c in chars:
        txt = str(c.get("text") or "")
        if not txt or txt in {"\r", "\n", "\x00"}:
            continue
        top = float(c.get("top") or 0.0)
        bot = float(c.get("bottom") or top)
        mid_y = (top + bot) / 2.0
        sz = max(4.0, float(c.get("size") or 10.0))
        tol = max(3.0, sz * 0.45)

        placed = False
        for idx, (b_mid, b_tol, b_chars) in enumerate(buckets):
            if abs(mid_y - b_mid) <= max(tol, b_tol):
                b_chars.append(c)
                new_mid = (b_mid * (len(b_chars) - 1) + mid_y) / len(b_chars)
                buckets[idx] = (new_mid, max(tol, b_tol), b_chars)
                placed = True
                break
        if not placed:
            buckets.append((mid_y, tol, [c]))

    lines: list[_ExtractedLine] = []
    for _mid, _tol, b_chars in sorted(buckets, key=lambda item: item[0]):
        # Split horizontal multi-column lines separated by a wide gutter (> 42 pt)
        x_sorted = sorted(b_chars, key=lambda x: float(x.get("x0") or 0.0))
        col_spans: list[tuple[float, float]] = []
        for ch in x_sorted:
            cx0 = float(ch.get("x0") or 0.0)
            cx1 = float(ch.get("x1") or cx0)
            sz = max(6.0, float(ch.get("size") or 10.0))
            gutter_thresh = max(38.0, sz * 3.4)
            if not col_spans or (cx0 - col_spans[-1][1]) > gutter_thresh:
                col_spans.append((cx0, cx1))
            else:
                col_spans[-1] = (col_spans[-1][0], max(col_spans[-1][1], cx1))

        if len(col_spans) <= 1:
            ln = _build_line_from_chars(b_chars, width_pt=width_pt, height_pt=height_pt)
            if ln is not None:
                lines.append(ln)
        else:
            for span_x0, span_x1 in col_spans:
                sub = [
                    ch
                    for ch in b_chars
                    if (span_x0 - 1.0) <= float(ch.get("x0") or 0.0) <= (span_x1 + 1.0)
                ]
                ln = _build_line_from_chars(sub, width_pt=width_pt, height_pt=height_pt)
                if ln is not None:
                    lines.append(ln)
    return lines


def _order_lines_columns_and_group_blocks(
    lines: list[_ExtractedLine],
    *,
    width_pt: float,
    body_median_size: float,
) -> tuple[list[_ExtractedBlock], bool]:
    """Order lines across single or multi-column layouts and merge paragraph continuations."""
    if not lines:
        return [], False

    # Detect two-column layout when multiple lines live strictly left of midpoint and strictly right of midpoint
    mid_x = width_pt / 2.0
    left_col = [ln for ln in lines if ln.bbox[2] <= mid_x + 8.0 and (ln.bbox[2] - ln.bbox[0]) < width_pt * 0.48]
    right_col = [ln for ln in lines if ln.bbox[0] >= mid_x - 8.0 and (ln.bbox[2] - ln.bbox[0]) < width_pt * 0.48]
    has_multicolumn = len(left_col) >= 2 and len(right_col) >= 2

    if has_multicolumn:
        spanning = [ln for ln in lines if ln not in left_col and ln not in right_col]
        # Order: top spanning headers -> left column top-to-bottom -> right column top-to-bottom -> bottom spanning footers
        col_top_y = min(min(ln.bbox[1] for ln in left_col), min(ln.bbox[1] for ln in right_col))
        col_bot_y = max(max(ln.bbox[3] for ln in left_col), max(ln.bbox[3] for ln in right_col))
        top_span = sorted([ln for ln in spanning if ln.bbox[3] <= col_top_y + 6.0], key=lambda l: l.bbox[1])
        bot_span = sorted([ln for ln in spanning if ln.bbox[1] > col_top_y + 6.0], key=lambda l: l.bbox[1])
        ordered_lines = (
            top_span
            + sorted(left_col, key=lambda l: l.bbox[1])
            + sorted(right_col, key=lambda l: l.bbox[1])
            + bot_span
        )
    else:
        ordered_lines = sorted(lines, key=lambda l: (round(l.bbox[1] / 3.0), l.bbox[0]))

    line_groups: list[list[_ExtractedLine]] = []
    for ln in ordered_lines:
        if not line_groups:
            line_groups.append([ln])
            continue
        prev = line_groups[-1][-1]
        v_gap = ln.bbox[1] - prev.bbox[3]
        avg_h = max(8.0, ((prev.bbox[3] - prev.bbox[1]) + (ln.bbox[3] - ln.bbox[1])) / 2.0)
        same_size = abs(ln.font_size - prev.font_size) <= 1.2
        starts_list = bool(_LIST_MARKER_RE.match(ln.normalized_text))
        prev_is_heading = prev.font_size >= body_median_size * 1.18 and len(prev.normalized_text) <= 180
        cur_is_heading = ln.font_size >= body_median_size * 1.18 and len(ln.normalized_text) <= 180
        horiz_overlap = min(prev.bbox[2], ln.bbox[2]) - max(prev.bbox[0], ln.bbox[0])

        if (
            0.0 <= v_gap <= avg_h * 0.85
            and same_size
            and not starts_list
            and not prev_is_heading
            and not cur_is_heading
            and horiz_overlap >= -12.0
        ):
            line_groups[-1].append(ln)
        else:
            line_groups.append([ln])

    blocks: list[_ExtractedBlock] = []
    for grp in line_groups:
        blk = _build_block_from_lines(grp, body_median_size=body_median_size)
        if blk is not None:
            blocks.append(blk)

    return blocks, has_multicolumn


def _build_tagged_text_for_lines(
    lines: list[_ExtractedLine],
    *,
    block_bold: bool,
    block_italic: bool,
) -> tuple[str, dict[str, TagSpec]]:
    """Build canonical tagged string preserving inline bold/italic runs (`<gN>`) and placeholders (`<phN/>`)."""
    tag_registry: dict[str, TagSpec] = {}
    next_g = 1
    next_ph = 1
    pieces: list[str] = []

    for l_idx, ln in enumerate(lines):
        if l_idx > 0:
            pieces.append(" ")
        if not ln.runs:
            seg_txt, next_ph = protect_placeholders_in_text(
                ln.normalized_text, tag_registry, next_ph
            )
            pieces.append(seg_txt)
            continue

        # Coalesce adjacent runs with identical inline emphasis relative to block baseline
        coalesced: list[tuple[bool, bool, str, str]] = []
        for r in ln.runs:
            rel_bold = r.bold and not block_bold
            rel_italic = r.italic and not block_italic
            if coalesced and coalesced[-1][0] == rel_bold and coalesced[-1][1] == rel_italic:
                prev_b, prev_i, prev_fn, prev_txt = coalesced[-1]
                coalesced[-1] = (prev_b, prev_i, prev_fn, prev_txt + r.text)
            else:
                coalesced.append((rel_bold, rel_italic, r.font_name, r.text))

        for rel_b, rel_i, r_fn, r_txt in coalesced:
            if not r_txt:
                continue
            prot_txt, next_ph = protect_placeholders_in_text(r_txt, tag_registry, next_ph)
            if (rel_b or rel_i) and r_txt.strip():
                g_code = f"g{next_g}"
                next_g += 1
                lbl = "b+i" if (rel_b and rel_i) else ("b" if rel_b else "i")
                tag_registry[g_code] = TagSpec(
                    tag_code=g_code,
                    kind="open",
                    pair_code=g_code,
                    display_label=lbl,
                    native_ref={
                        "kind": "pdf_inline_style",
                        "bold": rel_b,
                        "italic": rel_i,
                        "font_name": r_fn,
                    },
                    protected_text=None,
                )
                pieces.append(f"<{g_code}>{prot_txt}</{g_code}>")
            else:
                pieces.append(prot_txt)

    tagged = re.sub(r"[ \t]+", " ", "".join(pieces)).strip()
    return tagged, tag_registry


def _build_block_from_lines(
    lines: list[_ExtractedLine],
    *,
    body_median_size: float,
    force_kind: str | None = None,
    table_coords: dict[str, int] | None = None,
) -> _ExtractedBlock | None:
    if not lines:
        return None
    raw_text = "\n".join(ln.raw_text for ln in lines).strip()
    norm_text = unicodedata.normalize(
        "NFC",
        re.sub(r"[ \t]+", " ", " ".join(ln.normalized_text for ln in lines)),
    ).strip()
    if not norm_text:
        return None

    bx0 = round(min(ln.bbox[0] for ln in lines), 2)
    btop = round(min(ln.bbox[1] for ln in lines), 2)
    bx1 = round(max(ln.bbox[2] for ln in lines), 2)
    bbot = round(max(ln.bbox[3] for ln in lines), 2)

    dom_size = round(statistics.median([ln.font_size for ln in lines]), 2)
    fonts = [ln.font_name for ln in lines if ln.font_name]
    dom_font = max(set(fonts), key=fonts.count) if fonts else ""
    block_bold = all(ln.bold for ln in lines)
    block_italic = all(ln.italic for ln in lines)

    heading_level: int | None = None
    if force_kind is not None:
        block_kind = force_kind
    elif dom_size >= body_median_size * 1.45 and len(norm_text) <= 220:
        block_kind = "heading"
        heading_level = 1
    elif (dom_size >= body_median_size * 1.18 or (block_bold and len(lines) == 1 and len(norm_text) <= 95)) and len(norm_text) <= 220 and not norm_text.endswith("."):
        block_kind = "heading"
        heading_level = 2
    elif _LIST_MARKER_RE.match(norm_text):
        block_kind = "list_item"
    else:
        block_kind = "paragraph"

    tagged_text, tag_reg = _build_tagged_text_for_lines(
        lines,
        block_bold=block_bold,
        block_italic=block_italic,
    )
    confs = [ln.confidence_mean for ln in lines if ln.confidence_mean is not None]
    min_confs = [ln.confidence_min for ln in lines if ln.confidence_min is not None]
    prov = "ocr" if any(ln.provenance == "ocr" for ln in lines) else "native"

    return _ExtractedBlock(
        block_kind=block_kind,
        heading_level=heading_level,
        raw_text=raw_text,
        normalized_text=norm_text,
        tagged_text=tagged_text,
        tag_registry=tag_reg,
        bbox=(bx0, btop, bx1, bbot),
        font_name=dom_font,
        font_size=dom_size,
        bold=block_bold,
        italic=block_italic,
        lines=lines,
        provenance=prov,
        confidence_mean=round(sum(confs) / len(confs), 2) if confs else None,
        confidence_min=round(min(min_confs), 2) if min_confs else None,
        table_coords=table_coords,
    )


def _bbox_contains_point(bbox: tuple[float, float, float, float], x: float, y: float, pad: float = 1.5) -> bool:
    return (bbox[0] - pad) <= x <= (bbox[2] + pad) and (bbox[1] - pad) <= y <= (bbox[3] + pad)


def _bbox_iou(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> float:
    ix0 = max(a[0], b[0])
    iy0 = max(a[1], b[1])
    ix1 = min(a[2], b[2])
    iy1 = min(a[3], b[3])
    iw = max(0.0, ix1 - ix0)
    ih = max(0.0, iy1 - iy0)
    inter = iw * ih
    if inter <= 0.0:
        return 0.0
    area_a = max(1.0, (a[2] - a[0]) * (a[3] - a[1]))
    area_b = max(1.0, (b[2] - b[0]) * (b[3] - b[1]))
    return inter / min(area_a, area_b)


def _extract_native_page_blocks(
    plumber_page: pdfplumber.page.Page,
    geom: ValidatedPdfPageGeometry,
) -> tuple[list[_ExtractedBlock], float, bool, int]:
    """Extract Tier-1 native blocks & structurally evidenced tables for a single page."""
    w_pt = geom.width_pt
    h_pt = geom.height_pt
    page_area = max(1.0, w_pt * h_pt)

    # Compute embedded image area ratio
    img_area_sum = 0.0
    for im in plumber_page.images or []:
        ix0 = max(0.0, float(im.get("x0") or 0.0))
        itop = max(0.0, float(im.get("top") or 0.0))
        ix1 = min(w_pt, float(im.get("x1") or ix0))
        ibot = min(h_pt, float(im.get("bottom") or itop))
        img_area_sum += max(0.0, ix1 - ix0) * max(0.0, ibot - itop)
    image_coverage = round(min(1.0, img_area_sum / page_area), 4)

    all_chars = list(plumber_page.chars or [])
    non_space_sizes = [
        float(c.get("size") or 10.0)
        for c in all_chars
        if str(c.get("text") or "").strip()
    ]
    body_median_size = round(statistics.median(non_space_sizes), 2) if non_space_sizes else 11.0

    # Detect ONLY structurally evidenced tables backed by explicit PDF lines/rectangles
    evidenced_tables = plumber_page.find_tables(
        table_settings={
            "vertical_strategy": "lines",
            "horizontal_strategy": "lines",
            "snap_tolerance": 3,
            "join_tolerance": 3,
        }
    )
    table_bboxes: list[tuple[float, float, float, float]] = []
    positioned_items: list[tuple[float, float, _ExtractedBlock]] = []

    for t_idx, tbl in enumerate(evidenced_tables or []):
        rows_cells = tbl.rows or []
        num_rows = len(rows_cells)
        num_cols = max((len(r.cells) for r in rows_cells), default=0)
        if num_rows == 0 or num_cols == 0 or (num_rows == 1 and num_cols == 1):
            continue
        tb = tbl.bbox
        tb_tuple = (
            round(max(0.0, float(tb[0])), 2),
            round(max(0.0, float(tb[1])), 2),
            round(min(w_pt, float(tb[2])), 2),
            round(min(h_pt, float(tb[3])), 2),
        )
        cell_blocks_for_table: list[_ExtractedBlock] = []
        for r_idx, row_obj in enumerate(rows_cells):
            for c_idx, cell_bbox in enumerate(row_obj.cells):
                if cell_bbox is None:
                    continue
                cb = (
                    float(cell_bbox[0]),
                    float(cell_bbox[1]),
                    float(cell_bbox[2]),
                    float(cell_bbox[3]),
                )
                cell_chars = [
                    ch
                    for ch in all_chars
                    if _bbox_contains_point(
                        cb,
                        (float(ch.get("x0") or 0.0) + float(ch.get("x1") or 0.0)) / 2.0,
                        (float(ch.get("top") or 0.0) + float(ch.get("bottom") or 0.0)) / 2.0,
                    )
                ]
                cell_lines = _group_chars_into_lines(cell_chars, width_pt=w_pt, height_pt=h_pt)
                if not cell_lines:
                    continue
                c_blk = _build_block_from_lines(
                    cell_lines,
                    body_median_size=body_median_size,
                    force_kind="table_cell",
                    table_coords={
                        "table_index": t_idx,
                        "row_index": r_idx,
                        "cell_index": c_idx,
                        "num_rows": num_rows,
                        "num_cols": num_cols,
                    },
                )
                if c_blk is not None:
                    c_blk.bbox = (
                        round(max(0.0, cb[0]), 2),
                        round(max(0.0, cb[1]), 2),
                        round(min(w_pt, cb[2]), 2),
                        round(min(h_pt, cb[3]), 2),
                    )
                    cell_blocks_for_table.append(c_blk)

        if len(cell_blocks_for_table) >= 2:
            table_bboxes.append(tb_tuple)
            for c_blk in cell_blocks_for_table:
                tc = c_blk.table_coords or {}
                sort_y = tb_tuple[1] + (tc.get("row_index", 0) * 0.01) + (tc.get("cell_index", 0) * 0.0001)
                positioned_items.append((sort_y, tb_tuple[0], c_blk))

    # Extract remaining body/heading/list characters outside evidenced tables
    free_chars = [
        ch
        for ch in all_chars
        if not any(
            _bbox_contains_point(
                tb,
                (float(ch.get("x0") or 0.0) + float(ch.get("x1") or 0.0)) / 2.0,
                (float(ch.get("top") or 0.0) + float(ch.get("bottom") or 0.0)) / 2.0,
            )
            for tb in table_bboxes
        )
    ]
    free_lines = _group_chars_into_lines(free_chars, width_pt=w_pt, height_pt=h_pt)
    prose_blocks, has_multicolumn = _order_lines_columns_and_group_blocks(
        free_lines,
        width_pt=w_pt,
        body_median_size=body_median_size,
    )
    for p_idx, p_blk in enumerate(prose_blocks):
        # Preserve column-aware ordering among prose blocks while interleaving tables by vertical position
        sort_y = p_blk.bbox[1] if not has_multicolumn else (p_blk.bbox[1] + (10000.0 if p_idx > 0 and p_blk.bbox[0] > w_pt * 0.48 else 0.0))
        positioned_items.append((sort_y, p_blk.bbox[0], p_blk))

    positioned_items.sort(key=lambda item: (item[0], item[1]))
    ordered_blocks = [item[2] for item in positioned_items]
    native_char_count = sum(len(b.normalized_text) for b in ordered_blocks)
    return ordered_blocks, image_coverage, has_multicolumn, native_char_count


def _convert_ocr_page_dict_to_blocks(ocr_page: dict[str, Any]) -> list[_ExtractedBlock]:
    blocks_raw = list(ocr_page.get("blocks") or [])
    converted: list[_ExtractedBlock] = []
    for b in blocks_raw:
        raw_txt = str(b.get("raw_text") or "").strip()
        norm_txt = unicodedata.normalize("NFC", str(b.get("normalized_text") or raw_txt)).strip()
        if not norm_txt:
            continue
        bb = list(b.get("bbox") or [0.0, 0.0, 100.0, 20.0])
        bbox_tuple = (
            round(float(bb[0]), 2),
            round(float(bb[1]), 2),
            round(float(bb[2]), 2),
            round(float(bb[3]), 2),
        )
        c_mean = float(b["confidence_mean"]) if b.get("confidence_mean") is not None else None
        c_min = float(b["confidence_min"]) if b.get("confidence_min") is not None else None

        line_objs: list[_ExtractedLine] = []
        for ln in b.get("lines") or []:
            l_txt = unicodedata.normalize("NFC", str(ln.get("text") or "")).strip()
            if not l_txt:
                continue
            lbb = list(ln.get("bbox") or bb)
            lbbox = (
                round(float(lbb[0]), 2),
                round(float(lbb[1]), 2),
                round(float(lbb[2]), 2),
                round(float(lbb[3]), 2),
            )
            est_font_sz = round(max(8.0, min(28.0, (lbbox[3] - lbbox[1]) * 0.78)), 1)
            lc_mean = float(ln["confidence_mean"]) if ln.get("confidence_mean") is not None else c_mean
            lc_min = float(ln["confidence_min"]) if ln.get("confidence_min") is not None else c_min
            line_objs.append(
                _ExtractedLine(
                    raw_text=l_txt,
                    normalized_text=l_txt,
                    bbox=lbbox,
                    font_name="OCR-Tesseract",
                    font_size=est_font_sz,
                    bold=False,
                    italic=False,
                    runs=[
                        _LineSpanRun(
                            text=l_txt,
                            font_name="OCR-Tesseract",
                            font_size=est_font_sz,
                            bold=False,
                            italic=False,
                        )
                    ],
                    words=list(ln.get("words") or []),
                    provenance="ocr",
                    confidence_mean=lc_mean,
                    confidence_min=lc_min,
                )
            )

        tag_reg: dict[str, TagSpec] = {}
        tagged_txt, _ = protect_placeholders_in_text(norm_txt, tag_reg, 1)
        block_kind = "list_item" if _LIST_MARKER_RE.match(norm_txt) else "paragraph"
        est_sz = line_objs[0].font_size if line_objs else 11.0
        converted.append(
            _ExtractedBlock(
                block_kind=block_kind,
                heading_level=None,
                raw_text=raw_txt or norm_txt,
                normalized_text=norm_txt,
                tagged_text=tagged_txt,
                tag_registry=tag_reg,
                bbox=bbox_tuple,
                font_name="OCR-Tesseract",
                font_size=est_sz,
                bold=False,
                italic=False,
                lines=line_objs,
                provenance="ocr",
                confidence_mean=c_mean,
                confidence_min=c_min,
            )
        )
    return converted


def _merge_hybrid_blocks(
    native_blocks: list[_ExtractedBlock],
    ocr_blocks: list[_ExtractedBlock],
    *,
    suppress_invisible_native_layer: bool,
) -> tuple[list[_ExtractedBlock], bool]:
    """Combine visible native blocks with non-duplicate OCR blocks (`Tier 3 Hybrid`)."""
    if suppress_invisible_native_layer or not native_blocks:
        return list(ocr_blocks), bool(suppress_invisible_native_layer and native_blocks)

    merged: list[_ExtractedBlock] = list(native_blocks)
    suppressed_any = False
    for ob in ocr_blocks:
        ob_norm_compact = re.sub(r"\s+", "", ob.normalized_text.lower())
        is_dup = False
        for nb in native_blocks:
            nb_norm_compact = re.sub(r"\s+", "", nb.normalized_text.lower())
            if _bbox_iou(nb.bbox, ob.bbox) >= 0.40:
                is_dup = True
                break
            if ob_norm_compact and nb_norm_compact and (
                ob_norm_compact in nb_norm_compact or nb_norm_compact in ob_norm_compact
            ):
                is_dup = True
                break
        if is_dup:
            suppressed_any = True
        else:
            merged.append(ob)

    merged.sort(key=lambda b: (round(b.bbox[1] / 4.0), b.bbox[0]))
    return merged, suppressed_any


def _serialize_block_provenance(blk: _ExtractedBlock, block_idx: int) -> dict[str, Any]:
    return {
        "block_index": block_idx,
        "block_kind": blk.block_kind,
        "heading_level": blk.heading_level,
        "bbox": list(blk.bbox),
        "raw_text": blk.raw_text,
        "normalized_text": blk.normalized_text,
        "font_name": blk.font_name,
        "font_size": blk.font_size,
        "bold": blk.bold,
        "italic": blk.italic,
        "provenance": blk.provenance,
        "ocr_confidence_mean": blk.confidence_mean,
        "ocr_confidence_min": blk.confidence_min,
        "table_coords": blk.table_coords,
        "lines": [
            {
                "text": ln.normalized_text,
                "raw_text": ln.raw_text,
                "bbox": list(ln.bbox),
                "font_name": ln.font_name,
                "font_size": ln.font_size,
                "provenance": ln.provenance,
                "ocr_confidence_mean": ln.confidence_mean,
                "words": ln.words,
            }
            for ln in blk.lines
        ],
    }


def parse_pdf_document(
    file_path: Path,
    filename: str,
    *,
    source_locale: str,
    segmentation_profile_version: str = PROFILE_VERSION_DEFAULT,
    extraction_options: dict[str, Any] | None = None,
    settings: Settings,
    detected: DetectedDocumentPackage | None = None,
    ocr_worker_client: OcrWorkerClientProtocol | None = None,
) -> ParsedPdfResult:
    """Run Tier 1 Native + Tier 2 Isolated OCR + Tier 3 Hybrid PDF extraction."""
    opts = extraction_options or {}
    mode_raw = str(opts.get("pdf_extraction_mode") or "auto").strip().lower()
    if mode_raw not in {"auto", "native", "ocr", "hybrid"}:
        mode_raw = "auto"

    explicit_langs_raw = opts.get("ocr_languages")
    explicit_lang_packs: list[str] | None = None
    if isinstance(explicit_langs_raw, str) and explicit_langs_raw.strip():
        explicit_lang_packs = [
            tok.strip() for tok in re.split(r"[,+]", explicit_langs_raw) if tok.strip()
        ]
    elif isinstance(explicit_langs_raw, list):
        explicit_lang_packs = [str(tok).strip() for tok in explicit_langs_raw if str(tok).strip()]

    forced_ocr_pages_raw = opts.get("ocr_pages")
    forced_ocr_pages: set[int] | None = (
        {int(p) for p in forced_ocr_pages_raw}
        if isinstance(forced_ocr_pages_raw, (list, set, tuple)) and forced_ocr_pages_raw
        else None
    )

    det = detected or detect_and_validate_document(file_path, filename, settings)
    pdf_summary = validate_pdf_document_safety(file_path, filename, settings)
    ocr_client = ocr_worker_client or build_ocr_worker_client(settings)

    warnings: list[dict[str, Any]] = list(det.package_warnings) + list(pdf_summary.warnings)

    # Step 1: Tier 1 Native inspection & extraction per page (zero rasterization)
    native_per_page: dict[int, dict[str, Any]] = {}
    ocr_target_pages: list[int] = []

    with pdfplumber.open(file_path) as pdf_doc:
        for geom in pdf_summary.pages:
            p_no = geom.page_number
            p_obj = pdf_doc.pages[geom.page_index]
            n_blocks, img_cov, has_multicol, n_chars = _extract_native_page_blocks(p_obj, geom)

            has_embedded_text = n_chars > 0
            has_invisible_layer = bool(
                geom.invisible_text_chars > 0 and geom.visible_text_ops == 0 and n_chars > 0
            )
            has_images = (geom.image_count > 0) or (img_cov > 0.01)

            is_low_text_scan = (
                n_chars == 0
                or (
                    n_chars < settings.pdf_low_text_char_threshold
                    and (geom.image_count >= 1 or img_cov >= settings.pdf_scan_image_coverage_threshold)
                )
            )
            is_ocr_cand = bool(is_low_text_scan or has_invisible_layer)

            native_per_page[p_no] = {
                "geom": geom,
                "native_blocks": n_blocks,
                "image_coverage": img_cov,
                "has_multicol": has_multicol,
                "native_chars": n_chars,
                "has_embedded_text": has_embedded_text,
                "has_invisible_layer": has_invisible_layer,
                "has_images": has_images,
                "is_low_text_scan": is_low_text_scan,
                "is_ocr_cand": is_ocr_cand,
            }

            if mode_raw == "ocr":
                if forced_ocr_pages is None or p_no in forced_ocr_pages:
                    ocr_target_pages.append(p_no)
            elif forced_ocr_pages is not None and p_no in forced_ocr_pages:
                ocr_target_pages.append(p_no)
            elif mode_raw == "hybrid" and is_ocr_cand:
                ocr_target_pages.append(p_no)
            elif mode_raw == "auto" and is_low_text_scan:
                ocr_target_pages.append(p_no)

    # Step 2: Tier 2 Isolated OCR Worker invocation ONLY for selected candidate pages
    ocr_results_by_page: dict[int, dict[str, Any]] = {}
    ocr_unavailable_reason: str | None = None

    if ocr_target_pages:
        caps = ocr_client.get_capabilities()
        worker_explicitly_required = (mode_raw == "ocr") or (forced_ocr_pages is not None)
        if not caps.get("available", False):
            ocr_unavailable_reason = str(
                caps.get("reason") or "Isolated OCR worker is not available."
            )
            if worker_explicitly_required:
                raise CatDomainError(
                    DiagnosticErrorCode.OCR_WORKER_UNAVAILABLE,
                    f"OCR was explicitly requested, but the isolated OCR worker is unavailable: {ocr_unavailable_reason}",
                    stage=ProcessingStage.PDF_OCR_EXTRACT,
                    http_status=503,
                    retryable=True,
                    recovery_hint=(
                        "Start `tmu-ocr-worker` (`docker-compose.ocr.yml`) or switch extraction mode to 'auto'/'native' "
                        "for digital PDFs."
                    ),
                    diagnostics={
                        "requested_pages": ocr_target_pages,
                        "ocr_capabilities": caps,
                    },
                )
        else:
            pdf_bytes = file_path.read_bytes()
            batch_size = max(1, int(settings.ocr_worker_max_pages_per_request))
            for start_i in range(0, len(ocr_target_pages), batch_size):
                batch_pages = ocr_target_pages[start_i : start_i + batch_size]
                batch_out = ocr_client.extract_pdf_pages(
                    pdf_bytes,
                    filename=filename,
                    page_numbers=batch_pages,
                    source_locale=source_locale,
                    explicit_lang_packs=explicit_lang_packs,
                    dpi=settings.ocr_worker_default_dpi,
                )
                for page_dict in batch_out:
                    ocr_results_by_page[int(page_dict["page_number"])] = page_dict

    # Step 3: Tier 3 Hybrid per-page selection, duplicate-layer suppression, and IDR Node/Segment creation
    nodes: list[ExtractedNodeData] = []
    pdf_pages_records: list[dict[str, Any]] = []
    global_seg_ordinal = 0
    node_order_index = 0

    for geom in pdf_summary.pages:
        p_no = geom.page_number
        p_part_name = f"pdf/page-{p_no:04d}"
        info = native_per_page[p_no]
        n_blocks: list[_ExtractedBlock] = info["native_blocks"]
        n_chars: int = info["native_chars"]
        has_inv_layer: bool = info["has_invisible_layer"]
        has_multicol: bool = info["has_multicol"]
        page_warnings: list[dict[str, Any]] = []

        if has_multicol:
            w_mc = {
                "code": "PDF_BORDERLESS_LAYOUT_REFLOWED",
                "severity": "info",
                "part_name": p_part_name,
                "page_number": p_no,
                "message": (
                    f"Page {p_no} contains multi-column prose without explicit table ruling lines; "
                    "blocks were ordered column-by-column for clean reflowed Translated-DOCX output."
                ),
            }
            page_warnings.append(w_mc)
            warnings.append(w_mc)

        ocr_page = ocr_results_by_page.get(p_no)
        dup_suppressed = False
        ocr_chars = 0
        ocr_conf_mean: float | None = None
        ocr_conf_min: float | None = None
        ocr_engine: str | None = None
        ocr_engine_ver: str | None = None
        ocr_langs_str: str | None = None

        if ocr_page is not None:
            o_blocks = _convert_ocr_page_dict_to_blocks(ocr_page)
            ocr_chars = int(ocr_page.get("char_count") or sum(len(b.normalized_text) for b in o_blocks))
            ocr_conf_mean = (
                float(ocr_page["confidence_mean"])
                if ocr_page.get("confidence_mean") is not None
                else None
            )
            ocr_conf_min = (
                float(ocr_page["confidence_min"])
                if ocr_page.get("confidence_min") is not None
                else None
            )
            ocr_engine = str(ocr_page.get("engine_name") or "tesseract")
            ocr_engine_ver = str(ocr_page.get("engine_version") or "unknown")
            ocr_langs_str = "+".join(ocr_page.get("lang_packs_used") or [])
            locale_note = ocr_page.get("locale_mapping_note")
            if locale_note:
                w_map = {
                    "code": "PDF_OCR_LOCALE_PACK_NOTE",
                    "severity": "info",
                    "part_name": p_part_name,
                    "page_number": p_no,
                    "message": str(locale_note),
                }
                page_warnings.append(w_map)
                warnings.append(w_map)

            force_replace_native = (
                has_inv_layer
                or mode_raw == "ocr"
                or (forced_ocr_pages is not None and p_no in forced_ocr_pages)
            )
            chosen_blocks, dup_suppressed = _merge_hybrid_blocks(
                n_blocks,
                o_blocks,
                suppress_invisible_native_layer=force_replace_native,
            )
            if dup_suppressed and has_inv_layer:
                w_dup = {
                    "code": "PDF_DUPLICATE_OCR_LAYER_SUPPRESSED",
                    "severity": "info",
                    "part_name": p_part_name,
                    "page_number": p_no,
                    "message": (
                        f"Page {p_no} contained both a scanned image and a pre-existing invisible OCR text layer; "
                        "the embedded duplicate layer was suppressed in favor of fresh verified OCR."
                    ),
                }
                page_warnings.append(w_dup)
                warnings.append(w_dup)

            has_nat_in_chosen = any(b.provenance == "native" for b in chosen_blocks)
            has_ocr_in_chosen = any(b.provenance == "ocr" for b in chosen_blocks)
            if has_nat_in_chosen and has_ocr_in_chosen:
                extraction_method = "hybrid"
            elif chosen_blocks:
                extraction_method = "ocr" if has_ocr_in_chosen else "native"
            else:
                extraction_method = "unreadable"

            if not chosen_blocks:
                extraction_status = "unreadable"
                w_unr = {
                    "code": "PDF_PAGE_UNREADABLE",
                    "severity": "warning",
                    "part_name": p_part_name,
                    "page_number": p_no,
                    "message": f"Page {p_no} yielded 0 readable text blocks even after OCR.",
                }
                page_warnings.append(w_unr)
                warnings.append(w_unr)
            elif (
                ocr_conf_mean is not None
                and ocr_conf_mean < settings.pdf_ocr_low_confidence_threshold
            ):
                extraction_status = "low_confidence"
                w_low = {
                    "code": "PDF_OCR_LOW_CONFIDENCE",
                    "severity": "warning",
                    "part_name": p_part_name,
                    "page_number": p_no,
                    "message": (
                        f"Page {p_no} OCR mean confidence is {ocr_conf_mean:.1f}% "
                        f"(below {settings.pdf_ocr_low_confidence_threshold:.0f}% threshold). "
                        "Verify recognized segments carefully against the Source Page Context image."
                    ),
                }
                page_warnings.append(w_low)
                warnings.append(w_low)
            else:
                extraction_status = "ready"
        else:
            chosen_blocks = n_blocks
            if chosen_blocks:
                extraction_method = "native"
                extraction_status = "ready"
                if has_inv_layer:
                    w_emb = {
                        "code": "PDF_EMBEDDED_OCR_LAYER_DETECTED",
                        "severity": "warning",
                        "part_name": p_part_name,
                        "page_number": p_no,
                        "message": (
                            f"Page {p_no} appears to be a scanned page with a pre-existing invisible OCR text layer. "
                            "Extracted once without duplication; use 'Retry with OCR' if recognition quality is poor."
                        ),
                    }
                    page_warnings.append(w_emb)
                    warnings.append(w_emb)
                elif info["is_low_text_scan"] and mode_raw == "native":
                    w_cand = {
                        "code": "PDF_PAGE_LOW_TEXT_OCR_CANDIDATE",
                        "severity": "warning",
                        "part_name": p_part_name,
                        "page_number": p_no,
                        "message": (
                            f"Page {p_no} has minimal embedded text ({n_chars} chars) over page imagery "
                            "while native-only mode was selected."
                        ),
                    }
                    page_warnings.append(w_cand)
                    warnings.append(w_cand)
            else:
                extraction_method = "unreadable"
                if p_no in ocr_target_pages and ocr_unavailable_reason:
                    extraction_status = "ocr_required_unavailable"
                    w_unavail = {
                        "code": "PDF_OCR_WORKER_UNAVAILABLE_FOR_SCANNED_PAGES",
                        "severity": "warning",
                        "part_name": p_part_name,
                        "page_number": p_no,
                        "message": (
                            f"Page {p_no} appears to be scanned/image-only (0 native text blocks) and "
                            "could not be OCR-processed because the isolated OCR worker is unavailable."
                        ),
                    }
                    page_warnings.append(w_unavail)
                    warnings.append(w_unavail)
                else:
                    extraction_status = "unreadable"
                    w_blank = {
                        "code": "PDF_PAGE_NO_EXTRACTABLE_TEXT",
                        "severity": "warning",
                        "part_name": p_part_name,
                        "page_number": p_no,
                        "message": f"Page {p_no} contains no extractable text.",
                    }
                    page_warnings.append(w_blank)
                    warnings.append(w_blank)

        # Build canonical DocumentNode & Segment items for this page
        page_seg_count = 0
        serialized_blocks: list[dict[str, Any]] = []
        for b_idx, blk in enumerate(chosen_blocks):
            serialized_blocks.append(_serialize_block_provenance(blk, b_idx))
            segs, glue_plan, global_seg_ordinal = build_segments_for_tagged_block(
                tagged_block_text=blk.tagged_text,
                tag_registry=blk.tag_registry,
                part_name=p_part_name,
                structural_path=(
                    f"page[{p_no}]/table[{blk.table_coords['table_index']}]/r[{blk.table_coords['row_index']}]/c[{blk.table_coords['cell_index']}]"
                    if blk.table_coords
                    else f"page[{p_no}]/block[{b_idx}]"
                ),
                source_locale=source_locale,
                segmentation_profile_version=segmentation_profile_version,
                starting_global_ordinal=global_seg_ordinal,
                segment_sentences=(blk.block_kind != "heading"),
            )
            if not segs:
                continue

            page_seg_count += len(segs)
            prov_badge = (
                f"OCR {blk.confidence_mean:.0f}%"
                if blk.provenance == "ocr" and blk.confidence_mean is not None
                else ("OCR" if blk.provenance == "ocr" else "Native")
            )
            if blk.table_coords:
                tc = blk.table_coords
                bcrumb = (
                    f"Page {p_no} · Table {tc['table_index'] + 1} "
                    f"[R{tc['row_index'] + 1}C{tc['cell_index'] + 1}] · {prov_badge}"
                )
                struct_path = f"page[{p_no}]/table[{tc['table_index']}]/r[{tc['row_index']}]/c[{tc['cell_index']}]"
                p_style = ""
            elif blk.block_kind == "heading":
                hlvl = blk.heading_level or 1
                bcrumb = f"Page {p_no} · Heading {hlvl} · {prov_badge}"
                struct_path = f"page[{p_no}]/block[{b_idx}]"
                p_style = f"Heading {hlvl}"
            elif blk.block_kind == "list_item":
                bcrumb = f"Page {p_no} · List Item {b_idx + 1} · {prov_badge}"
                struct_path = f"page[{p_no}]/block[{b_idx}]"
                p_style = "List Paragraph"
            else:
                bcrumb = f"Page {p_no} · Block {b_idx + 1} · {prov_badge}"
                struct_path = f"page[{p_no}]/block[{b_idx}]"
                p_style = ""

            locator: dict[str, Any] = {
                "filter": "pdf-tiered-v1",
                "page_index": geom.page_index,
                "page_number": p_no,
                "page_width_pt": geom.width_pt,
                "page_height_pt": geom.height_pt,
                "page_rotation_deg": geom.rotation_deg,
                "coord_origin": "top_left_pt",
                "block_index": b_idx,
                "block_kind": blk.block_kind,
                "heading_level": blk.heading_level,
                "p_style": p_style,
                "is_list_item": blk.block_kind == "list_item",
                "in_table": bool(blk.table_coords),
                **(blk.table_coords or {}),
                "bbox": list(blk.bbox),
                "font_name": blk.font_name,
                "font_size": blk.font_size,
                "bold": blk.bold,
                "italic": blk.italic,
                "raw_text": blk.raw_text,
                "normalized_text": blk.normalized_text,
                "extraction_source": blk.provenance,
                "page_extraction_method": extraction_method,
                "ocr_confidence": blk.confidence_mean,
                "ocr_confidence_min": blk.confidence_min,
                "ocr_engine": ocr_engine if blk.provenance == "ocr" else None,
                "ocr_engine_version": ocr_engine_ver if blk.provenance == "ocr" else None,
                "ocr_lang_packs": ocr_langs_str if blk.provenance == "ocr" else None,
                "glue_plan": glue_plan,
                "tag_registry": serialize_tag_registry(blk.tag_registry),
            }

            node_order_index += 1
            nodes.append(
                ExtractedNodeData(
                    order_index=node_order_index,
                    node_type=blk.block_kind,
                    story_kind="body",
                    part_name=p_part_name,
                    structural_path=struct_path,
                    breadcrumb=bcrumb[:512],
                    locator_json=locator,
                    translatable=True,
                    segments=segs,
                )
            )

        pdf_pages_records.append(
            {
                "page_index": geom.page_index,
                "page_number": p_no,
                "width_pt": geom.width_pt,
                "height_pt": geom.height_pt,
                "rotation_deg": geom.rotation_deg,
                "coord_origin": "top_left_pt",
                "has_embedded_text": bool(info["has_embedded_text"]),
                "has_invisible_text_layer": has_inv_layer,
                "has_images": bool(info["has_images"]),
                "image_count": int(geom.image_count),
                "image_coverage_ratio": float(info["image_coverage"]),
                "is_ocr_candidate": bool(info["is_ocr_cand"]),
                "duplicate_layer_suppressed": dup_suppressed,
                "extraction_method": extraction_method,
                "extraction_status": extraction_status,
                "native_char_count": n_chars,
                "ocr_char_count": ocr_chars,
                "extracted_block_count": len(chosen_blocks),
                "extracted_segment_count": page_seg_count,
                "ocr_confidence_mean": ocr_conf_mean,
                "ocr_confidence_min": ocr_conf_min,
                "ocr_engine": ocr_engine,
                "ocr_engine_version": ocr_engine_ver,
                "ocr_lang_packs": ocr_langs_str,
                "blocks_json": serialized_blocks,
                "warnings_json": page_warnings,
                "diagnostics_json": {
                    "mode_requested": mode_raw,
                    "has_multicolumn": has_multicol,
                    "invisible_tr3_chars": geom.invisible_text_chars,
                    "visible_text_ops": geom.visible_text_ops,
                },
            }
        )

    if not nodes:
        if ocr_target_pages and ocr_unavailable_reason:
            raise CatDomainError(
                DiagnosticErrorCode.PDF_SCANNED_OCR_UNAVAILABLE,
                (
                    f"PDF '{filename}' contains 0 extractable native text segments across "
                    f"{len(pdf_summary.pages)} page(s) and appears to be scanned/image-only, while "
                    f"the isolated OCR worker is unavailable ({ocr_unavailable_reason})."
                ),
                stage=ProcessingStage.PDF_OCR_EXTRACT,
                http_status=422,
                retryable=True,
                recovery_hint=(
                    "Enable the isolated `tmu-ocr-worker` service (`docker-compose.ocr.yml`) with matching "
                    "Tesseract language packs (`eng`, `fas`, `pus`, `ara`), or upload an editable digital source file."
                ),
                diagnostics={
                    "page_count": len(pdf_summary.pages),
                    "ocr_candidate_pages": ocr_target_pages,
                    "ocr_unavailable_reason": ocr_unavailable_reason,
                },
            )

    base_res = finalize_parsed_document(
        detected=det,
        nodes=nodes,
        warnings=warnings,
    )

    methods_used = {p["extraction_method"] for p in pdf_pages_records if p["extracted_segment_count"] > 0}
    if "hybrid" in methods_used or ("native" in methods_used and "ocr" in methods_used):
        overall_provenance = "hybrid"
    elif methods_used == {"ocr"}:
        overall_provenance = "ocr"
    else:
        overall_provenance = "native"

    ocr_confs = [
        float(p["ocr_confidence_mean"])
        for p in pdf_pages_records
        if p["ocr_confidence_mean"] is not None
    ]
    enriched_stats = {
        **base_res.stats,
        "page_count": len(pdf_pages_records),
        "pdf_provenance": overall_provenance,
        "pdf_extraction_mode": mode_raw,
        "native_pages_count": sum(1 for p in pdf_pages_records if p["extraction_method"] == "native"),
        "ocr_pages_count": sum(1 for p in pdf_pages_records if p["extraction_method"] == "ocr"),
        "hybrid_pages_count": sum(1 for p in pdf_pages_records if p["extraction_method"] == "hybrid"),
        "unreadable_pages_count": sum(1 for p in pdf_pages_records if p["extraction_method"] == "unreadable"),
        "ocr_confidence_mean": round(sum(ocr_confs) / len(ocr_confs), 2) if ocr_confs else None,
        "output_tier": "pdf_translated_docx",
        "output_fidelity_note": (
            "Editable reflowed Translated-DOCX (.docx) — preserves page boundaries, headings, "
            "paragraphs, RTL flow, and evidenced bordered tables; not a pixel-identical PDF layout replica."
        ),
    }

    return ParsedPdfResult(
        detected=base_res.detected,
        nodes=base_res.nodes,
        warnings=base_res.warnings,
        stats=enriched_stats,
        pdf_pages=pdf_pages_records,
    )
