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


def build_scanned_image_only_pdf_bytes(
    lines: list[str] | None = None, *, width_px: int = 900, height_px: int = 1200,
) -> bytes:
    """1-page scanned PDF containing ONLY a raster image XObject (zero embedded text)."""
    scan_lines = lines or [
        "SCANNED FIELD REPORT 2026",
        "Inspector verified cold-chain storage units in Herat.",
        "All temperature loggers remained within 2C to 8C.",
    ]
    png_bytes = render_synthetic_scan_png_bytes(scan_lines, width=width_px, height=height_px)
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


def encode_pdf_lzw_bytes(raw: bytes, *, early_change: int = 1) -> bytes:
    """Encode raw bytes using PDF 1.7 §7.4.4.2 MSB-first LZW compression."""
    # Note: Encoder adds phrase K one code emission ahead of the decoder, so encoder bit-width
    # transitions at 512/1024/2048 for EarlyChange=1 (and 513/1025/2049 for EarlyChange=0).
    bump_10 = 512 if early_change == 1 else 513
    bump_11 = 1024 if early_change == 1 else 1025
    bump_12 = 2048 if early_change == 1 else 2049

    def _reset() -> tuple[dict[bytes, int], int, int]:
        return ({bytes([i]): i for i in range(256)}, 258, 9)

    enc_table, next_code, bits_per_code = _reset()
    bit_buf = 0
    bits_in_buf = 0
    out = bytearray()

    def _emit(code: int, width: int) -> None:
        nonlocal bit_buf, bits_in_buf
        bit_buf = (bit_buf << width) | code
        bits_in_buf += width
        while bits_in_buf >= 8:
            bits_in_buf -= 8
            out.append((bit_buf >> bits_in_buf) & 0xFF)
            bit_buf &= (1 << bits_in_buf) - 1 if bits_in_buf > 0 else 0

    _emit(256, bits_per_code)  # CLEAR_TABLE
    cur = b""
    for b in raw:
        cand = cur + bytes([b])
        if cand in enc_table:
            cur = cand
        else:
            _emit(enc_table[cur], bits_per_code)
            max_tbl = 4096 if early_change == 1 else 4097
            if next_code < max_tbl:
                if next_code < 4096:
                    enc_table[cand] = next_code
                next_code += 1
                if next_code == bump_10:
                    bits_per_code = 10
                elif next_code == bump_11:
                    bits_per_code = 11
                elif next_code == bump_12:
                    bits_per_code = 12
            else:
                _emit(256, bits_per_code)
                enc_table, next_code, bits_per_code = _reset()
            cur = bytes([b])

    if cur:
        _emit(enc_table[cur], bits_per_code)
    _emit(257, bits_per_code)  # EOD
    if bits_in_buf > 0:
        out.append((bit_buf << (8 - bits_in_buf)) & 0xFF)
    return bytes(out)


def encode_pdf_run_length_bytes(raw: bytes) -> bytes:
    """Encode raw bytes using PDF 1.7 §7.4.5 `/RunLengthDecode` PackBits format."""
    out = bytearray()
    idx = 0
    n = len(raw)
    while idx < n:
        # Check for repeated byte run
        b = raw[idx]
        rep = 1
        while idx + rep < n and raw[idx + rep] == b and rep < 128:
            rep += 1
        if rep >= 3:
            out.append(257 - rep)
            out.append(b)
            idx += rep
        else:
            lit_end = min(n, idx + 128)
            lit_chunk = raw[idx:lit_end]
            out.append(len(lit_chunk) - 1)
            out.extend(lit_chunk)
            idx = lit_end
    out.append(128)  # EOD
    return bytes(out)


def _encode_payload_for_filter_chain(raw_payload: bytes, filter_chain: list[str]) -> bytes:
    """Apply inverse encoders in reverse PDF filter order so `filter_chain[0..k]` decodes to `raw_payload`."""
    import base64
    import binascii

    encoded = raw_payload
    for flt in reversed(filter_chain):
        if flt in {"/FlateDecode", "/Fl"}:
            encoded = zlib.compress(encoded, level=9)
        elif flt in {"/LZWDecode", "/LZW"}:
            encoded = encode_pdf_lzw_bytes(encoded, early_change=1)
        elif flt in {"/RunLengthDecode", "/RL"}:
            encoded = encode_pdf_run_length_bytes(encoded)
        elif flt in {"/ASCII85Decode", "/A85"}:
            encoded = base64.a85encode(encoded, adobe=True)
        elif flt in {"/ASCIIHexDecode", "/AHx"}:
            encoded = binascii.hexlify(encoded) + b">"
        else:
            # For unsupported filter tests, keep payload non-empty
            encoded = b"UNSUPPORTED_RAW:" + encoded[:64]
    return encoded


def _add_page_with_encoded_content_stream(
    writer: pypdf.PdfWriter,
    *,
    raw_content_ops: bytes,
    filter_spec: NameObject | ArrayObject,
    decode_parms: object | None = None,
) -> pypdf.PageObject:
    from pypdf.generic import EncodedStreamObject

    page = writer.add_blank_page(width=595, height=842)
    font_dict = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    font_ref = writer._add_object(font_dict)
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font_ref})}
    )

    chain_list = (
        [str(x) for x in filter_spec]
        if isinstance(filter_spec, ArrayObject)
        else [str(filter_spec)]
    )
    encoded_bytes = _encode_payload_for_filter_chain(raw_content_ops, chain_list)
    stm = EncodedStreamObject()
    stm._data = encoded_bytes
    stm.update(
        {
            NameObject("/Filter"): filter_spec,
            NameObject("/Length"): NumberObject(len(encoded_bytes)),
        }
    )
    if decode_parms is not None:
        stm[NameObject("/DecodeParms")] = decode_parms  # type: ignore[assignment]
    stm_ref = writer._add_object(stm)
    page[NameObject("/Contents")] = stm_ref
    return page


def build_flate_bomb_pdf_bytes(
    uncompressed_bytes: int = 8 * 1024 * 1024,
    *,
    filter_name: str = "/FlateDecode",
) -> bytes:
    """PDF containing a high-ratio Flate-compressed zero stream (`/FlateDecode` or `/Fl`)."""
    from pypdf.generic import EncodedStreamObject

    writer = pypdf.PdfWriter()
    writer.add_blank_page(width=595, height=842)

    compressed = zlib.compress(b"\x00" * uncompressed_bytes, level=9)
    bomb_obj = EncodedStreamObject()
    bomb_obj._data = compressed
    bomb_obj.update(
        {
            NameObject("/Filter"): NameObject(filter_name),
            NameObject("/Length"): NumberObject(len(compressed)),
        }
    )
    bomb_ref = writer._add_object(bomb_obj)
    writer._root_object[NameObject("/SyntheticAttachment")] = ArrayObject([bomb_ref])
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def build_lzw_bomb_pdf_bytes(
    uncompressed_bytes: int = 4 * 1024 * 1024,
    *,
    filter_name: str = "/LZWDecode",
    early_change: int = 1,
) -> bytes:
    """PDF containing a high-ratio LZW-compressed expansion stream (`/LZWDecode` or `/LZW`)."""
    from pypdf.generic import EncodedStreamObject

    writer = pypdf.PdfWriter()
    writer.add_blank_page(width=595, height=842)

    compressed = encode_pdf_lzw_bytes(b"A" * uncompressed_bytes, early_change=early_change)
    bomb_obj = EncodedStreamObject()
    bomb_obj._data = compressed
    bomb_obj.update(
        {
            NameObject("/Filter"): NameObject(filter_name),
            NameObject("/Length"): NumberObject(len(compressed)),
        }
    )
    if early_change != 1:
        bomb_obj[NameObject("/DecodeParms")] = DictionaryObject(
            {NameObject("/EarlyChange"): NumberObject(early_change)}
        )
    bomb_ref = writer._add_object(bomb_obj)
    writer._root_object[NameObject("/SyntheticLzwStream")] = ArrayObject([bomb_ref])
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def build_ascii85_flate_chained_pdf_bytes(
    *,
    uncompressed_bytes: int | None = None,
    text_line: str = "Legitimate ASCII85 plus Flate chained PDF stream 2026.",
    use_abbreviations: bool = False,
) -> bytes:
    """Synthetic PDF with `[/ASCII85Decode, /FlateDecode]` (or `[/A85, /Fl]`), legitimate or bomb."""
    from pypdf.generic import EncodedStreamObject

    flt_array = ArrayObject(
        [
            NameObject("/A85" if use_abbreviations else "/ASCII85Decode"),
            NameObject("/Fl" if use_abbreviations else "/FlateDecode"),
        ]
    )
    writer = pypdf.PdfWriter()
    if uncompressed_bytes is None:
        safe_txt = text_line.replace("(", "\\(").replace(")", "\\)")
        ops = f"BT /F1 12 Tf 56 760 Td ({safe_txt}) Tj ET".encode("latin-1")
        _add_page_with_encoded_content_stream(writer, raw_content_ops=ops, filter_spec=flt_array)
    else:
        writer.add_blank_page(width=595, height=842)
        chain_names = [str(x) for x in flt_array]
        encoded = _encode_payload_for_filter_chain(b"\x00" * uncompressed_bytes, chain_names)
        stm = EncodedStreamObject()
        stm._data = encoded
        stm.update(
            {
                NameObject("/Filter"): flt_array,
                NameObject("/Length"): NumberObject(len(encoded)),
            }
        )
        ref = writer._add_object(stm)
        writer._root_object[NameObject("/ChainedBomb")] = ArrayObject([ref])

    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def build_multi_chained_filters_pdf_bytes(
    *,
    filter_chain: list[str],
    uncompressed_bomb_bytes: int | None = None,
    text_line: str = "Multi-filter chained PDF content stream verified.",
    decode_parms: object | None = None,
) -> bytes:
    """Synthetic PDF with an arbitrary multi-filter chain (e.g. Hex -> ASCII85 -> Flate/LZW)."""
    from pypdf.generic import EncodedStreamObject

    flt_array = ArrayObject([NameObject(f) for f in filter_chain])
    writer = pypdf.PdfWriter()
    if uncompressed_bomb_bytes is None:
        safe_txt = text_line.replace("(", "\\(").replace(")", "\\)")
        ops = f"BT /F1 12 Tf 56 760 Td ({safe_txt}) Tj ET".encode("latin-1")
        _add_page_with_encoded_content_stream(
            writer,
            raw_content_ops=ops,
            filter_spec=flt_array,
            decode_parms=decode_parms,
        )
    else:
        writer.add_blank_page(width=595, height=842)
        encoded = _encode_payload_for_filter_chain(b"\x00" * uncompressed_bomb_bytes, filter_chain)
        stm = EncodedStreamObject()
        stm._data = encoded
        stm.update(
            {
                NameObject("/Filter"): flt_array,
                NameObject("/Length"): NumberObject(len(encoded)),
            }
        )
        if decode_parms is not None:
            stm[NameObject("/DecodeParms")] = decode_parms  # type: ignore[assignment]
        ref = writer._add_object(stm)
        writer._root_object[NameObject("/MultiFilterStream")] = ArrayObject([ref])

    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def build_cumulative_streams_pdf_bytes(
    *,
    stream_count: int = 4,
    per_stream_decoded_bytes: int = 1_350_000,
) -> bytes:
    """PDF with several streams that each pass per-stream & ratio caps but exceed cumulative decoded limit."""
    from pypdf.generic import EncodedStreamObject

    writer = pypdf.PdfWriter()
    safe_ops = b"BT /F1 12 Tf 56 760 Td (Cumulative stream budget test page.) Tj ET"
    _add_page_with_encoded_content_stream(
        writer,
        raw_content_ops=safe_ops,
        filter_spec=NameObject("/FlateDecode"),
    )

    # Construct moderately compressible deterministic blocks (~8:1 ratio, << 150:1 ratio limit)
    refs: list[object] = []
    filter_Specs = [
        [NameObject("/FlateDecode")],
        [NameObject("/LZWDecode")],
        [NameObject("/ASCII85Decode"), NameObject("/FlateDecode")],
        [NameObject("/ASCIIHexDecode"), NameObject("/FlateDecode")],
    ]
    for s_idx in range(stream_count):
        block = bytearray()
        counter = s_idx * 100_000
        while len(block) < per_stream_decoded_bytes:
            line = f"REC-{s_idx:02d}-{counter:08d}-{((counter * 2654435761) & 0xFFFFFFFF):08x}-PAYLOAD\n".encode(
                "ascii"
            )
            block.extend(line * 4)
            counter += 1
        raw_chunk = bytes(block[:per_stream_decoded_bytes])
        spec_names = [str(x) for x in filter_Specs[s_idx % len(filter_Specs)]]
        encoded_chunk = _encode_payload_for_filter_chain(raw_chunk, spec_names)

        stm = EncodedStreamObject()
        stm._data = encoded_chunk
        flt_val: object = (
            NameObject(spec_names[0])
            if len(spec_names) == 1
            else ArrayObject([NameObject(n) for n in spec_names])
        )
        stm.update(
            {
                NameObject("/Filter"): flt_val,  # type: ignore[dict-item]
                NameObject("/Length"): NumberObject(len(encoded_chunk)),
            }
        )
        refs.append(writer._add_object(stm))

    writer._root_object[NameObject("/CumulativeStreams")] = ArrayObject(refs)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def build_legitimate_compressed_variants_pdf_bytes() -> bytes:
    """2-page legitimate PDF combining LZW, Hex+ASCII85+Flate, PNG Predictor Flate, RunLength, and JPEG DCT."""
    from pypdf.generic import EncodedStreamObject

    writer = pypdf.PdfWriter()

    # Page 1: Legitimate /LZWDecode content stream
    p1_ops = (
        b"BT /F1 14 Tf 56 760 Td (Page One Legitimate LZW Compressed Clause 2026) Tj "
        b"0 -24 Td /F1 11 Tf (Verified lossless native extraction across LZW streams.) Tj ET"
    )
    p1 = _add_page_with_encoded_content_stream(
        writer,
        raw_content_ops=p1_ops,
        filter_spec=NameObject("/LZWDecode"),
    )

    # Embed a legitimate small JPEG /DCTDecode /Image XObject on Page 1
    im = Image.new("RGB", (64, 48), color=(235, 240, 250))
    jpeg_buf = io.BytesIO()
    im.save(jpeg_buf, format="JPEG", quality=85)
    jpeg_bytes = jpeg_buf.getvalue()
    jpeg_stm = EncodedStreamObject()
    jpeg_stm._data = jpeg_bytes
    jpeg_stm.update(
        {
            NameObject("/Type"): NameObject("/XObject"),
            NameObject("/Subtype"): NameObject("/Image"),
            NameObject("/Width"): NumberObject(64),
            NameObject("/Height"): NumberObject(48),
            NameObject("/ColorSpace"): NameObject("/DeviceRGB"),
            NameObject("/BitsPerComponent"): NumberObject(8),
            NameObject("/Filter"): NameObject("/DCTDecode"),
            NameObject("/Length"): NumberObject(len(jpeg_bytes)),
        }
    )
    jpeg_ref = writer._add_object(jpeg_stm)
    p1_res = p1[NameObject("/Resources")]
    assert isinstance(p1_res, DictionaryObject)
    p1_res[NameObject("/XObject")] = DictionaryObject({NameObject("/ImJpeg1"): jpeg_ref})

    # Page 2: Legitimate 3-filter chained [/ASCIIHexDecode, /ASCII85Decode, /FlateDecode] content stream
    p2_ops = (
        b"BT /F1 14 Tf 56 760 Td (Page Two Chained Hex ASCII85 Flate Stream) Tj "
        b"0 -24 Td /F1 11 Tf (Ordinary compressed PDF resources pass without false positives.) Tj ET"
    )
    _add_page_with_encoded_content_stream(
        writer,
        raw_content_ops=p2_ops,
        filter_spec=ArrayObject(
            [
                NameObject("/ASCIIHexDecode"),
                NameObject("/ASCII85Decode"),
                NameObject("/FlateDecode"),
            ]
        ),
    )

    # Auxiliary Flate stream with PNG Predictor 12 (8 columns, 1 byte filter prefix 0x00 per row)
    png_pred_rows = b"".join(b"\x00" + bytes([r, 1, 2, 3, 4, 5, 6, 7]) for r in range(32))
    pred_comp = zlib.compress(png_pred_rows, level=6)
    pred_stm = EncodedStreamObject()
    pred_stm._data = pred_comp
    pred_stm.update(
        {
            NameObject("/Filter"): NameObject("/FlateDecode"),
            NameObject("/DecodeParms"): DictionaryObject(
                {
                    NameObject("/Predictor"): NumberObject(12),
                    NameObject("/Columns"): NumberObject(8),
                }
            ),
            NameObject("/Length"): NumberObject(len(pred_comp)),
        }
    )

    # Auxiliary /RunLengthDecode stream
    rl_raw = b"TMU-CAT-METADATA-" + (b"=" * 40) + b"-END"
    rl_comp = encode_pdf_run_length_bytes(rl_raw)
    rl_stm = EncodedStreamObject()
    rl_stm._data = rl_comp
    rl_stm.update(
        {
            NameObject("/Filter"): NameObject("/RunLengthDecode"),
            NameObject("/Length"): NumberObject(len(rl_comp)),
        }
    )

    writer._root_object[NameObject("/LegitAuxStreams")] = ArrayObject(
        [writer._add_object(pred_stm), writer._add_object(rl_stm)]
    )
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def build_unsafe_filter_pdf_bytes(kind: str) -> bytes:
    """Build targeted adversarial PDFs for unsupported, external, corrupt, or unsafe stream filters."""
    from pypdf.generic import ByteStringObject, EncodedStreamObject

    writer = pypdf.PdfWriter()
    page = writer.add_blank_page(width=595, height=842)
    stm = EncodedStreamObject()

    if kind == "unknown_filter":
        stm._data = b"opaque compressed payload"
        stm.update(
            {
                NameObject("/Filter"): NameObject("/CustomProprietaryDecode"),
                NameObject("/Length"): NumberObject(len(stm._data)),
            }
        )
    elif kind == "crypt_filter":
        stm._data = b"encrypted stream payload"
        stm.update(
            {
                NameObject("/Filter"): NameObject("/Crypt"),
                NameObject("/Length"): NumberObject(len(stm._data)),
            }
        )
    elif kind == "dct_on_non_image":
        stm._data = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"
        stm.update(
            {
                NameObject("/Filter"): NameObject("/DCTDecode"),
                NameObject("/Length"): NumberObject(len(stm._data)),
            }
        )
    elif kind == "non_terminal_dct":
        stm._data = b"\xff\xd8\xff\xd9"
        stm.update(
            {
                NameObject("/Type"): NameObject("/XObject"),
                NameObject("/Subtype"): NameObject("/Image"),
                NameObject("/Width"): NumberObject(16),
                NameObject("/Height"): NumberObject(16),
                NameObject("/ColorSpace"): NameObject("/DeviceRGB"),
                NameObject("/BitsPerComponent"): NumberObject(8),
                NameObject("/Filter"): ArrayObject(
                    [NameObject("/DCTDecode"), NameObject("/FlateDecode")]
                ),
                NameObject("/Length"): NumberObject(len(stm._data)),
            }
        )
    elif kind == "external_file_stream":
        stm._data = b""
        stm.update(
            {
                NameObject("/F"): ByteStringObject(b"external_payload.bin"),
                NameObject("/FFilter"): NameObject("/FlateDecode"),
                NameObject("/Length"): NumberObject(0),
            }
        )
    elif kind == "decode_parms_mismatch":
        payload = _encode_payload_for_filter_chain(
            b"BT (Hello) Tj ET", ["/ASCII85Decode", "/FlateDecode"]
        )
        stm._data = payload
        stm.update(
            {
                NameObject("/Filter"): ArrayObject(
                    [NameObject("/ASCII85Decode"), NameObject("/FlateDecode")]
                ),
                NameObject("/DecodeParms"): ArrayObject([DictionaryObject()]),
                NameObject("/Length"): NumberObject(len(payload)),
            }
        )
    elif kind == "corrupt_flate":
        stm._data = b"NOT_A_VALID_ZLIB_OR_DEFLATE_STREAM_99999"
        stm.update(
            {
                NameObject("/Filter"): NameObject("/FlateDecode"),
                NameObject("/Length"): NumberObject(len(stm._data)),
            }
        )
    elif kind == "corrupt_lzw":
        # MSB-align 9-bit clear code 256 followed immediately by out-of-range 9-bit code 400 (>258)
        bad_bits = (256 << 15) | (400 << 6)
        stm._data = bad_bits.to_bytes(3, "big")
        stm.update(
            {
                NameObject("/Filter"): NameObject("/LZWDecode"),
                NameObject("/Length"): NumberObject(len(stm._data)),
            }
        )
    else:
        raise ValueError(f"Unknown unsafe filter fixture kind: {kind}")

    ref = writer._add_object(stm)
    if kind == "non_terminal_dct":
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/XObject"): DictionaryObject({NameObject("/ImBad"): ref})}
        )
    else:
        writer._root_object[NameObject("/AdversarialStream")] = ArrayObject([ref])

    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def build_inline_payload_pdf_bytes(
    payload: bytes, *, declarations: bytes = b"/F /Fl", images: int = 1,
    pages: int = 1, shared: bool = False, form: bool | str = False,
    ending: bytes = b"\nEI\nQ\n", delimiter: bytes = b"\n",
) -> bytes:
    """Synthetic inline bytes preserved exactly; dimensions deliberately do not prove payload size.

    `delimiter` is the whitespace/EOL immediately after `ID` (`\r`, `\n`, or `\r\n`).
    """
    writer = pypdf.PdfWriter()
    content = DecodedStreamObject()
    content.set_data((b"q\nBI /W 1 /H 1 /BPC 8 /CS /G " + declarations + b" ID" + delimiter + payload + ending) * images)
    if form:
        content.update({NameObject("/Subtype"): NameObject("/Form"),
                        NameObject("/BBox"): ArrayObject([NumberObject(x) for x in (0, 0, 1, 1)])})
    if form == "pattern":
        content.pop("/Subtype")
        content[NameObject("/PatternType")] = NumberObject(1)
    if form == "charproc":
        content.pop("/Subtype")
    content_ref = writer._add_object(content)
    if form == "charproc":
        font = DictionaryObject({NameObject("/Subtype"): NameObject("/Type3"),
                                 NameObject("/CharProcs"): DictionaryObject({NameObject("/A"): content_ref})})
        writer._root_object[NameObject("/SyntheticType3Font")] = writer._add_object(font)
    for _ in range(pages):
        page = writer.add_blank_page(595, 842)
        if form:
            page[NameObject("/Resources")] = DictionaryObject({
                NameObject("/XObject"): DictionaryObject({NameObject("/Fm"): content_ref})})
            ops = DecodedStreamObject()
            ops.set_data(b"/Fm Do\n")
            page[NameObject("/Contents")] = writer._add_object(ops)
        elif shared or len(writer.pages) == 1:
            page[NameObject("/Contents")] = content_ref
        else:
            duplicate = DecodedStreamObject()
            duplicate.set_data(content.get_data())
            page[NameObject("/Contents")] = writer._add_object(duplicate)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def build_encoded_payload_pdf_bytes(payload: bytes, filter_name: str, *, early_change: int = 1) -> bytes:
    """Keep arbitrary encoded bytes outside page content so guard validation cannot be hidden by extraction."""
    from pypdf.generic import EncodedStreamObject

    writer = pypdf.PdfWriter()
    writer.add_blank_page(595, 842)
    stream = EncodedStreamObject()
    stream._data = payload
    stream[NameObject("/Filter")] = NameObject(filter_name)
    if filter_name in {"/LZW", "/LZWDecode"}:
        stream[NameObject("/DecodeParms")] = DictionaryObject({NameObject("/EarlyChange"): NumberObject(early_change)})
    writer._root_object[NameObject("/SyntheticStream")] = writer._add_object(stream)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()
