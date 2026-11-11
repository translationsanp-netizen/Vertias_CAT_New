"""Deterministic synthetic PDF fixture factory for Phase 4 tests.

Generates strictly synthetic digital, scanned (image-only), hybrid, duplicate-layer,
RTL (Dari `fa-AF`, Pashto `ps-AF`, Arabic `ar`), and adversarial/malformed PDFs
in memory using `reportlab`, `Pillow`, and `pypdf`. Contains zero customer or user data.
"""

from __future__ import annotations

import io
import zlib

from PIL import Image, ImageDraw
import pypdf
from pypdf.generic import (
    ArrayObject,
    DecodedStreamObject,
    DictionaryObject,
    NameObject,
    NumberObject,
)
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas
from reportlab.platypus import Table, TableStyle

_REGISTERED_ARABIC_FONT: str | None = None


def _ensure_arabic_ttf_font() -> str:
    """Register system DejaVuSans.ttf if available so synthetic RTL glyphs embed Unicode cmap."""
    global _REGISTERED_ARABIC_FONT
    if _REGISTERED_ARABIC_FONT is not None:
        return _REGISTERED_ARABIC_FONT

    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/TTF/DejaVuSans.ttf",
    ]
    for path in candidates:
        try:
            pdfmetrics.registerFont(TTFont("SyntheticDejaVu", path))
            _REGISTERED_ARABIC_FONT = "SyntheticDejaVu"
            return _REGISTERED_ARABIC_FONT
        except Exception:
            continue
    _REGISTERED_ARABIC_FONT = "Helvetica"
    return _REGISTERED_ARABIC_FONT


def build_digital_english_pdf_bytes() -> bytes:
    """2-page synthetic digital PDF with headings, body prose, bullets, placeholders, and a ruled table."""
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    width, height = A4

    # Page 1: Heading + paragraphs + bullet list + ruled table
    c.setFont("Helvetica-Bold", 18)
    c.drawString(56, height - 64, "PROCUREMENT FRAMEWORK AGREEMENT")

    c.setFont("Helvetica", 11)
    c.drawString(
        56,
        height - 96,
        "This synthetic agreement governs translation delivery for {{client_org}} under portal https://portal.tmu.local/ref/2026.",
    )
    c.drawString(
        56,
        height - 114,
        "All deliverables must preserve financial ceiling USD 12,500 and reference code %s.",
    )

    c.setFont("Helvetica-Bold", 14)
    c.drawString(56, height - 150, "Section 1: Mandatory Quality Controls")

    c.setFont("Helvetica", 11)
    c.drawString(68, height - 174, "- Verify terminology consistency across every deliverable.")
    c.drawString(68, height - 192, "- Maintain immutable SHA-256 source archive integrity.")

    # Ruled table (structurally evidenced with explicit grid lines)
    tbl = Table(
        [
            ["Milestone", "Owner", "Target Days"],
            ["Terminology Prep", "Lead Linguist", "3"],
            ["Bilingual Review", "Senior Reviewer", "5"],
        ],
        colWidths=[160, 160, 110],
    )
    tbl.setStyle(
        TableStyle(
            [
                ("GRID", (0, 0), (-1, -1), 1.0, colors.black),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 10),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    tbl.wrapOn(c, width - 112, 200)
    tbl.drawOn(c, 56, height - 300)

    c.setFont("Helvetica", 9)
    c.drawString(56, 28, "Synthetic Footer — Confidential")
    c.showPage()

    # Page 2: Second heading + bold inline span + closing clause
    c.setFont("Helvetica-Bold", 15)
    c.drawString(56, height - 64, "Section 2: Handover and Acceptance")

    c.setFont("Helvetica-Bold", 11)
    c.drawString(56, height - 96, "Important Notice:")
    c.setFont("Helvetica", 11)
    c.drawString(155, height - 96, "Client sign-off completes the controlled delivery lifecycle.")
    c.drawString(
        56,
        height - 118,
        "Disputes shall be resolved amicably within 14 calendar days of written notice.",
    )
    c.setFont("Helvetica", 9)
    c.drawString(56, 28, "Synthetic Footer — Confidential")
    c.showPage()
    c.save()
    return buf.getvalue()


def build_borderless_two_column_pdf_bytes() -> bytes:
    """1-page borderless two-column PDF with NO ruling lines (must NOT hallucinate a table)."""
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    _w, height = A4

    c.setFont("Helvetica-Bold", 16)
    c.drawString(56, height - 60, "Dual Column Executive Brief")

    c.setFont("Helvetica", 10.5)
    left_lines = [
        "Left column paragraph one describes regional logistics.",
        "Supply corridors remained operational throughout Q3 2026.",
        "Local warehousing capacity increased by fifteen percent.",
        "Field coordinators submitted weekly inventory reconciliations.",
    ]
    right_lines = [
        "Right column paragraph one summarizes financial disbursements.",
        "Quarterly audit verification confirmed zero variance.",
        "Grant tranche two was released on schedule in October.",
        "Updated procurement schedules apply to all sub-recipients.",
    ]
    for idx, txt in enumerate(left_lines):
        c.drawString(50, height - 105 - idx * 16, txt)
    for idx, txt in enumerate(right_lines):
        c.drawString(320, height - 105 - idx * 16, txt)

    c.showPage()
    c.save()
    return buf.getvalue()


def build_visual_rtl_dari_pashto_pdf_bytes() -> bytes:
    """1-page synthetic RTL PDF emitting Dari (`fa-AF`), Pashto (`ps-AF`), and Arabic glyphs in visual RTL X order."""
    font_name = _ensure_arabic_ttf_font()
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    _w, height = A4

    def _draw_visual_rtl_line(logical_text: str, y_pos: float, size: float = 12.0) -> None:
        c.setFont(font_name, size)
        space_w = max(3.5, pdfmetrics.stringWidth(" ", font_name, size) * 1.25)
        cursor_x = 520.0
        for token in logical_text.split(" "):
            is_ascii_num_or_lat = all(ord(ch) < 128 for ch in token)
            if is_ascii_num_or_lat:
                widths = [max(2.5, pdfmetrics.stringWidth(ch, font_name, size)) for ch in token]
                tok_w = sum(widths)
                start_x = cursor_x - tok_w
                gx = start_x
                for ch, gw in zip(token, widths):
                    c.drawString(gx, y_pos, ch)
                    gx += gw
                cursor_x = start_x - space_w
            else:
                for ch in token:
                    gw = max(2.5, pdfmetrics.stringWidth(ch, font_name, size))
                    cursor_x -= gw
                    c.drawString(cursor_x, y_pos, ch)
                cursor_x -= space_w

    # Dari (`fa-AF`) with embedded LTR year
    _draw_visual_rtl_line("قرارداد خدمات 2026 کابل", height - 80, 14.0)
    # Pashto (`ps-AF`) with Pashto-specific letters (ښ, ځ, ړ, ڼ)
    _draw_visual_rtl_line("د ژباړې تخنیکي کړنلاره او څېړنه", height - 115, 12.0)
    # Arabic (`ar`)
    _draw_visual_rtl_line("اتفاقية التعاون الفني لعام 2026", height - 150, 12.0)

    c.showPage()
    c.save()
    return buf.getvalue()


def build_logical_rtl_dari_pashto_pdf_bytes() -> bytes:
    """1-page synthetic RTL PDF emitting logical-order Dari & Pashto strings via `drawString`."""
    font_name = _ensure_arabic_ttf_font()
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    _w, height = A4
    c.setFont(font_name, 13)
    c.drawString(72, height - 80, "قرارداد خدمات 2026 کابل")
    c.drawString(72, height - 115, "د پښتو ژباړې معیاري سند")
    c.showPage()
    c.save()
    return buf.getvalue()


def render_synthetic_scan_png_bytes(lines: list[str], *, width: int = 1200, height: int = 1600) -> bytes:
    """Create a crisp high-contrast synthetic scanned page PNG in memory."""
    img = Image.new("RGB", (width, height), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)
    y = 90
    for line in lines:
        draw.text((80, y), line, fill=(10, 10, 10))
        y += 55
    out = io.BytesIO()
    img.save(out, format="PNG")
    return out.getvalue()


def build_scanned_image_only_pdf_bytes(lines: list[str] | None = None) -> bytes:
    """1-page scanned PDF containing ONLY a raster image XObject (zero embedded text)."""
    scan_lines = lines or [
        "SCANNED FIELD REPORT 2026",
        "Inspector verified cold-chain storage units in Herat.",
        "All temperature loggers remained within 2C to 8C.",
    ]
    png_bytes = render_synthetic_scan_png_bytes(scan_lines, width=900, height=1200)
    img = Image.open(io.BytesIO(png_bytes))

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    width, height = A4
    c.drawInlineImage(img, 36, 36, width=width - 72, height=height - 72)
    c.showPage()
    c.save()
    return buf.getvalue()


def build_hybrid_pdf_bytes() -> bytes:
    """2-page Hybrid PDF: Page 1 has clean digital embedded text; Page 2 is a raster scan image."""
    png_bytes = render_synthetic_scan_png_bytes(
        [
            "ANNEX B SCANNED CERTIFICATE",
            "Certified true copy of customs clearance 4491.",
        ],
        width=900,
        height=1200,
    )
    img = Image.open(io.BytesIO(png_bytes))

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    width, height = A4

    # Page 1: Digital native text
    c.setFont("Helvetica-Bold", 16)
    c.drawString(56, height - 70, "Hybrid Dossier — Page 1 Native Cover")
    c.setFont("Helvetica", 11)
    c.drawString(
        56,
        height - 102,
        "This cover page contains clean digital vector typography and requires zero OCR.",
    )
    c.drawString(
        56,
        height - 122,
        "Page two attaches a rasterized customs certificate requiring isolated OCR extraction.",
    )
    c.showPage()

    # Page 2: Image-only scan
    c.drawInlineImage(img, 36, 36, width=width - 72, height=height - 72)
    c.showPage()
    c.save()
    return buf.getvalue()


def build_invisible_ocr_layer_pdf_bytes() -> bytes:
    """1-page scanned PDF with BOTH a raster image AND an invisible `3 Tr` legacy OCR text layer."""
    png_bytes = render_synthetic_scan_png_bytes(
        ["LEGACY SCAN WITH INVISIBLE LAYER"], width=800, height=1000
    )
    img = Image.open(io.BytesIO(png_bytes))

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    width, height = A4
    c.drawInlineImage(img, 36, 36, width=width - 72, height=height - 72)
    t = c.beginText(56, height - 90)
    t.setFont("Helvetica", 12)
    t.setTextRenderMode(3)  # PDF Tr=3 invisible text rendering mode!
    t.textLine("GHOST DUPLICATE INVISIBLE OCR LAYER TEXT 9988")
    c.drawText(t)
    c.showPage()
    c.save()
    return buf.getvalue()


def build_encrypted_pdf_bytes() -> bytes:
    """Password-encrypted PDF (must fail closed with `PDF_ENCRYPTED_UNSUPPORTED`)."""
    raw = build_digital_english_pdf_bytes()
    reader = pypdf.PdfReader(io.BytesIO(raw))
    writer = pypdf.PdfWriter()
    for p in reader.pages:
        writer.add_page(p)
    writer.encrypt("SyntheticSecretPassword!2026")
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def build_many_pages_pdf_bytes(page_count: int) -> bytes:
    """Multi-page PDF for testing `PDF_PAGE_LIMIT_EXCEEDED`."""
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    for idx in range(page_count):
        c.setFont("Helvetica", 11)
        c.drawString(72, 750, f"Synthetic Page {idx + 1}")
        c.showPage()
    c.save()
    return buf.getvalue()


def build_oversized_dimension_pdf_bytes() -> bytes:
    """1-page PDF exceeding `pdf_max_page_dimension_pt` (e.g. 25,000 pt wide)."""
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(25_000, 800))
    c.setFont("Helvetica", 12)
    c.drawString(72, 400, "Oversized architectural banner")
    c.showPage()
    c.save()
    return buf.getvalue()


def build_huge_image_pixel_pdf_bytes() -> bytes:
    """PDF embedding an `/Image` XObject claiming 12000x12000 (144 MP) without huge file size."""
    writer = pypdf.PdfWriter()
    page = writer.add_blank_page(width=595, height=842)

    img_stream = DecodedStreamObject()
    img_stream.set_data(b"\x00" * 64)
    img_stream.update(
        {
            NameObject("/Type"): NameObject("/XObject"),
            NameObject("/Subtype"): NameObject("/Image"),
            NameObject("/Width"): NumberObject(12_000),
            NameObject("/Height"): NumberObject(12_000),
            NameObject("/ColorSpace"): NameObject("/DeviceGray"),
            NameObject("/BitsPerComponent"): NumberObject(1),
        }
    )
    img_ref = writer._add_object(img_stream)
    resources = DictionaryObject(
        {NameObject("/XObject"): DictionaryObject({NameObject("/ImHuge"): img_ref})}
    )
    page[NameObject("/Resources")] = resources
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def build_flate_bomb_pdf_bytes(uncompressed_bytes: int = 8 * 1024 * 1024) -> bytes:
    """PDF containing a high-ratio Flate-compressed zero stream to test `PDF_DECOMPRESSION_BOMB`."""
    writer = pypdf.PdfWriter()
    writer.add_blank_page(width=595, height=842)

    compressed = zlib.compress(b"\x00" * uncompressed_bytes, level=9)
    # Attach raw compressed stream object
    from pypdf.generic import EncodedStreamObject

    bomb_obj = EncodedStreamObject()
    bomb_obj._data = compressed
    bomb_obj.update(
        {
            NameObject("/Filter"): NameObject("/FlateDecode"),
            NameObject("/Length"): NumberObject(len(compressed)),
        }
    )
    bomb_ref = writer._add_object(bomb_obj)
    writer._root_object[NameObject("/SyntheticAttachment")] = ArrayObject([bomb_ref])
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()
