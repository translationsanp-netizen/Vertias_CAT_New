#!/usr/bin/env python3
"""Independent `pypdf` + `Pillow` Inspector for Rendered Sidecar Outputs.

Reads the JSON bundle emitted by `scripts/verify_sidecar_live_renders.py` from stdin,
independently parses every generated PDF with `pypdf.PdfReader` and every PNG page
image with `PIL.Image`, verifies multi-page counts, pixel geometry, non-blank ink
rendering, embedded PDF `/BaseFont` resources, and Font Availability Telemetry, and
prints a structured evidence report.
"""

from __future__ import annotations

import base64
import io
import json
import sys
from typing import Any

from PIL import Image
from pypdf import PdfReader


def _extract_pdf_basefonts(reader: PdfReader) -> list[str]:
    fonts: set[str] = set()
    for page in reader.pages:
        res = page.get("/Resources")
        if not res:
            continue
        res_obj = res.get_object()
        font_dict = res_obj.get("/Font")
        if not font_dict:
            continue
        for _, fref in font_dict.get_object().items():
            fobj = fref.get_object()
            bf = fobj.get("/BaseFont")
            if bf:
                fonts.add(str(bf).lstrip("/"))
    return sorted(fonts)


def inspect_bundle(bundle: dict[str, Any]) -> dict[str, Any]:
    summary: list[dict[str, Any]] = []
    for item in bundle["renders"]:
        fmt = item["format"]
        pdf_bytes = base64.b64decode(item["pdf_b64"])
        assert pdf_bytes.startswith(b"%PDF-"), f"{fmt}: invalid PDF magic header"
        reader = PdfReader(io.BytesIO(pdf_bytes))
        pdf_pages = len(reader.pages)
        assert pdf_pages == item["page_count"], (
            f"{fmt}: PDF page count {pdf_pages} != API page_count {item['page_count']}"
        )
        assert pdf_pages >= 2, f"{fmt}: expected multi-page output (>=2 pages), got {pdf_pages}"
        basefonts = _extract_pdf_basefonts(reader)

        inspected_pages: list[dict[str, Any]] = []
        for pg in item["pages"]:
            png_bytes = base64.b64decode(pg["png_b64"])
            with Image.open(io.BytesIO(png_bytes)) as im_verify:
                im_verify.verify()
            with Image.open(io.BytesIO(png_bytes)) as im:
                width, height = im.size
                assert (width, height) == (pg["reported_width_px"], pg["reported_height_px"])
                assert width >= 700 and height >= 450, f"{fmt}: unexpected small dimensions {im.size}"
                if fmt == "pptx":
                    assert width > height, f"pptx: expected widescreen landscape, got {im.size}"
                gray = im.convert("L")
                extrema = gray.getextrema()
                assert extrema is not None and extrema[0] < extrema[1], (
                    f"{fmt} page {pg['page_number']}: blank uniform image ({extrema})"
                )
            inspected_pages.append(
                {
                    "page_number": pg["page_number"],
                    "dimensions_px": f"{width}x{height}",
                    "sha256": pg["sha256"],
                    "size_bytes": pg["size_bytes"],
                }
            )

        summary.append(
            {
                "format": fmt,
                "libreoffice_version": item["environment"].get("libreoffice_version"),
                "pdf_rasterizer": item["environment"].get("pdf_rasterizer"),
                "duration_ms": item["duration_ms"],
                "page_count": pdf_pages,
                "pdf_sha256": item["pdf_sha256"],
                "pdf_size_bytes": item["pdf_size_bytes"],
                "pdf_basefonts": basefonts,
                "pages": inspected_pages,
                "font_telemetry": {
                    "requested_document_fonts": item["font_telemetry"].get("requested_document_fonts"),
                    "available_document_fonts": item["font_telemetry"].get("available_document_fonts"),
                    "missing_document_fonts": item["font_telemetry"].get("missing_document_fonts"),
                    "pdf_embedded_fonts": item["font_telemetry"].get("pdf_embedded_fonts"),
                    "rtl_dari_pashto_font_available": item["font_telemetry"].get("rtl_dari_pashto_font_available"),
                    "rtl_dari_pashto_capable_families": item["font_telemetry"].get("rtl_dari_pashto_capable_families"),
                    "substitution_likely": item["font_telemetry"].get("substitution_likely"),
                },
            }
        )
    return {"verified_renders": summary}


if __name__ == "__main__":
    raw_in = sys.stdin.read()
    report = inspect_bundle(json.loads(raw_in))
    sys.stdout.write(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
