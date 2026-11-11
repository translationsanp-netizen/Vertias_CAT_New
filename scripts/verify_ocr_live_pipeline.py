#!/usr/bin/env python3
"""Live end-to-end Phase 4 OCR + Hybrid PDF + Reflowed Translated-DOCX verifier.

Exercises the running `docker-compose.ocr.yml` stack (`tmu-cat-api` + isolated `tmu-ocr-worker`
with real Tesseract 5 CLI and real `eng`, `fas`, `pus`, and `ara` traineddata) using strictly
synthetic scanned PDFs rendered via `pango-view` (HarfBuzz + Pango OpenType GSUB shaping for
Dari, Pashto, and Arabic scripts) and wrapped as pure image-only PDFs (0 embedded text bytes).
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont


def _http_json(
    url: str,
    *,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    json_body: dict[str, Any] | None = None,
    raw_body: bytes | None = None,
    content_type: str | None = None,
    expected_statuses: tuple[int, ...] = (200, 201),
) -> tuple[int, dict[str, Any]]:
    req_headers = dict(headers or {})
    body_bytes = raw_body
    if json_body is not None:
        body_bytes = json.dumps(json_body).encode("utf-8")
        req_headers["Content-Type"] = "application/json"
    elif content_type:
        req_headers["Content-Type"] = content_type

    req = urllib.request.Request(url, data=body_bytes, headers=req_headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            status = resp.status
            payload = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        status = exc.code
        raw_err = exc.read().decode("utf-8", errors="replace")
        try:
            payload = json.loads(raw_err)
        except Exception:
            payload = {"raw_error": raw_err}
    if status not in expected_statuses:
        raise RuntimeError(f"HTTP {method} {url} returned {status} (expected {expected_statuses}): {payload}")
    return status, payload


def _http_bytes(url: str, *, headers: dict[str, str]) -> tuple[int, str, bytes]:
    req = urllib.request.Request(url, headers=headers, method="GET")
    with urllib.request.urlopen(req, timeout=60) as resp:
        return resp.status, resp.headers.get("Content-Type", ""), resp.read()


def _encode_multipart_formdata(
    fields: dict[str, str],
    file_field: str,
    filename: str,
    file_bytes: bytes,
    mime_type: str = "application/pdf",
) -> tuple[str, bytes]:
    boundary = "----TmuPhase4LiveOcrBoundary9a00892d"
    out = io.BytesIO()
    for k, v in fields.items():
        out.write(f"--{boundary}\r\n".encode("utf-8"))
        out.write(f'Content-Disposition: form-data; name="{k}"\r\n\r\n'.encode("utf-8"))
        out.write(f"{v}\r\n".encode("utf-8"))
    out.write(f"--{boundary}\r\n".encode("utf-8"))
    out.write(
        f'Content-Disposition: form-data; name="{file_field}"; filename="{filename}"\r\n'.encode("utf-8")
    )
    out.write(f"Content-Type: {mime_type}\r\n\r\n".encode("utf-8"))
    out.write(file_bytes)
    out.write(f"\r\n--{boundary}--\r\n".encode("utf-8"))
    return f"multipart/form-data; boundary={boundary}", out.getvalue()


def _render_shaped_text_to_png(text: str, *, rtl: bool, out_png: Path) -> None:
    """Render synthetic text to a crisp 220-DPI PNG using `pango-view` (HarfBuzz OpenType shaping)."""
    pango_bin = shutil.which("pango-view")
    if pango_bin:
        font_desc = "Noto Naskh Arabic, Noto Sans Arabic, DejaVu Sans 26" if rtl else "DejaVu Sans 24"
        cmd = [
            pango_bin,
            "-q",
            f"--font={font_desc}",
            "--dpi=220",
            "--margin=64",
            "--background=#FFFFFF",
            "--foreground=#000000",
            "--width=1400",
            "--wrap=word",
            "-t",
            text,
            "-o",
            str(out_png),
        ]
        if rtl:
            cmd.insert(2, "--rtl")
        subprocess.run(cmd, check=True, timeout=15)
        # Pad onto a clean A4-proportioned white canvas so Tesseract layout analysis sees realistic margins
        with Image.open(out_png) as rendered:
            rendered_rgb = rendered.convert("RGB")
            canvas_w = max(1654, rendered_rgb.width + 160)
            canvas_h = max(2339, rendered_rgb.height + 240)
            page_im = Image.new("RGB", (canvas_w, canvas_h), (255, 255, 255))
            paste_x = canvas_w - rendered_rgb.width - 90 if rtl else 90
            page_im.paste(rendered_rgb, (max(40, paste_x), 120))
            page_im.save(out_png, format="PNG")
        return

    if rtl:
        raise RuntimeError(
            "`pango-view` is required to shape RTL Dari/Pashto/Arabic synthetic scan fixtures with OpenType GSUB."
        )
    im = Image.new("RGB", (1654, 2339), (255, 255, 255))
    draw = ImageDraw.Draw(im)
    font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 44)
    draw.multiline_text((90, 140), text, fill=(0, 0, 0), font=font, spacing=20)
    im.save(out_png, format="PNG")


def _png_to_image_only_pdf_bytes(png_path: Path) -> bytes:
    with Image.open(png_path) as im:
        rgb = im.convert("RGB")
        buf = io.BytesIO()
        rgb.save(buf, format="PDF", resolution=200.0)
        return buf.getvalue()


def _build_two_page_hybrid_pdf_bytes(scan_png_path: Path) -> bytes:
    """Page 1 = native PDF text operator stream; Page 2 = image-only raster scan."""
    # Minimal valid 1-page native PDF + merge with 1-page scan PDF via reportlab or raw PDF
    # Since `pypdf` may or may not be installed on the bare host, build Page 1 native PDF in pure Python!
    stream = (
        b"BT /F1 18 Tf 56 760 Td (DIGITAL PAGE ONE HEADER 2026) Tj "
        b"0 -32 Td /F1 12 Tf (Native embedded clause preserved without rasterization.) Tj ET"
    )
    objs: list[bytes] = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        (
            b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
            b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>\nendobj\n"
        ),
        b"4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
        f"5 0 obj\n<< /Length {len(stream)} >>\nstream\n".encode("ascii") + stream + b"\nendstream\nendobj\n",
    ]
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets: list[int] = []
    for o in objs:
        offsets.append(out.tell())
        out.write(o)
    xref_pos = out.tell()
    out.write(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets:
        out.write(f"{off:010d} 00000 n \n".encode("ascii"))
    out.write(
        f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    native_p1 = out.getvalue()
    scan_p2 = _png_to_image_only_pdf_bytes(scan_png_path)

    # Merge inside Python if pypdf is available, else return native_p1 if needed
    import pypdf

    writer = pypdf.PdfWriter()
    writer.append(io.BytesIO(native_p1))
    writer.append(io.BytesIO(scan_p2))
    merged = io.BytesIO()
    writer.write(merged)
    return merged.getvalue()


def _canon_match_text(value: str) -> str:
    """Normalize Arabic/Persian Kaf/Yeh variants and Eastern Arabic digits for substring assertions."""
    table = str.maketrans(
        {
            "\u0643": "\u06a9",  # Arabic Kaf -> Persian/Dari Kaf
            "\u064a": "\u06cc",  # Arabic Yeh -> Persian/Dari Yeh
            "\u0649": "\u06cc",  # Alef Maksura -> Yeh
            "\u200c": "",        # ZWNJ
            **{chr(0x0660 + d): str(d) for d in range(10)},  # Arabic-Indic digits
            **{chr(0x06F0 + d): str(d) for d in range(10)},  # Extended Arabic-Indic (Persian/Dari) digits
        }
    )
    return value.lower().translate(table)


def main() -> int:
    api_origin = os.environ.get("TMU_VERIFY_API_ORIGIN", "http://127.0.0.1:8000").rstrip("/")
    admin_email = os.environ.get("TMU_VERIFY_EMAIL", "pm@tmu.local")
    admin_password = os.environ.get("TMU_VERIFY_PASSWORD", "TmuCatDevBootstrap!2026")

    # 1. Authenticate
    _, login_res = _http_json(
        f"{api_origin}/api/v1/auth/login",
        method="POST",
        json_body={"email": admin_email, "password": admin_password},
    )
    token = login_res["access_token"]
    auth_hdr = {"Authorization": f"Bearer {token}"}

    # 2. Verify live OCR capabilities & all 4 traineddata packs
    _, ocr_caps = _http_json(f"{api_origin}/api/v1/ocr/capabilities", headers=auth_hdr)
    assert ocr_caps["configured"] is True, ocr_caps
    assert ocr_caps["available"] is True, ocr_caps
    assert ocr_caps["engine_name"] == "tesseract", ocr_caps
    installed = set(ocr_caps["installed_languages"])
    assert {"ara", "eng", "fas", "pus"}.issubset(installed), f"Missing traineddata packs: {ocr_caps}"

    lang_pack_sizes = {
        (lp.get("code") or lp.get("lang_pack")): lp.get("traineddata_bytes")
        for lp in ocr_caps.get("language_packs", [])
    }
    for code in ("ara", "eng", "fas", "pus"):
        assert (lang_pack_sizes.get(code) or 0) > 100_000, f"Unexpectedly small traineddata for {code}: {lang_pack_sizes}"

    # 3. Run real Tesseract 5 OCR across synthetic scanned PDFs in English, Dari, Pashto, and Arabic
    language_cases = [
        {
            "label": "English (eng)",
            "source_locale": "en-US",
            "target_locale": "fa-AF",
            "rtl": False,
            "synthetic_text": "PROCUREMENT FRAMEWORK AGREEMENT 2026\nMandatory Translation Quality Controls",
            "expected_any_substrings": ["procurement", "framework", "agreement", "translation", "2026"],
            "min_matches": 3,
        },
        {
            "label": "Dari / Persian (fas)",
            "source_locale": "fa-AF",
            "target_locale": "en-US",
            "rtl": True,
            "synthetic_text": "موافقتنامه تدارکات خدمات ترجمه کابل 2026",
            "expected_any_substrings": ["موافقت", "تدارکات", "خدمات", "ترجمه", "کابل", "2026"],
            "min_matches": 3,
        },
        {
            "label": "Pashto (pus)",
            "source_locale": "ps-AF",
            "target_locale": "en-US",
            "rtl": True,
            "synthetic_text": "د کابل تدارکاتو او ژباړې پروژه پښتو 2026",
            "expected_any_substrings": ["کابل", "تدارکات", "پروژه", "پښتو", "ژباړ", "2026"],
            "min_matches": 3,
        },
        {
            "label": "Arabic (ara)",
            "source_locale": "ar-SA",
            "target_locale": "en-US",
            "rtl": True,
            "synthetic_text": "اتفاقية خدمات الترجمة المعتمدة في المكتب 2026",
            "expected_any_substrings": ["اتفاق", "خدمات", "الترجم", "المعتمد", "المكتب", "2026"],
            "min_matches": 3,
        },
    ]

    language_evidence: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="tmu_live_ocr_scans_") as tmp_dir:
        tmp = Path(tmp_dir)

        for idx, case in enumerate(language_cases, start=1):
            png_path = tmp / f"scan_{idx}.png"
            _render_shaped_text_to_png(case["synthetic_text"], rtl=case["rtl"], out_png=png_path)
            scan_pdf_bytes = _png_to_image_only_pdf_bytes(png_path)
            src_sha = hashlib.sha256(scan_pdf_bytes).hexdigest()

            _, proj = _http_json(
                f"{api_origin}/api/v1/projects",
                method="POST",
                headers=auth_hdr,
                json_body={
                    "name": f"Live OCR Verify — {case['label']}",
                    "source_locale": case["source_locale"],
                    "target_locale": case["target_locale"],
                },
            )
            proj_id = proj["id"]

            ctype, body = _encode_multipart_formdata(
                {"pdf_extraction_mode": "auto"},
                "file",
                f"synthetic_scan_{idx}.pdf",
                scan_pdf_bytes,
            )
            _, doc = _http_json(
                f"{api_origin}/api/v1/projects/{proj_id}/documents",
                method="POST",
                headers=auth_hdr,
                raw_body=body,
                content_type=ctype,
            )
            doc_id = doc["id"]
            assert doc["format"] == "pdf", doc
            assert doc["source_sha256"] == src_sha
            assert doc["pdf_meta"]["overall_provenance"] == "ocr", doc["pdf_meta"]
            assert (doc["pdf_meta"]["ocr_confidence_mean"] or 0.0) > 40.0, doc["pdf_meta"]

            _, seg_res = _http_json(f"{api_origin}/api/v1/documents/{doc_id}/segments", headers=auth_hdr)
            segs = seg_res["items"]
            assert len(segs) >= 1, f"No OCR segments extracted for {case['label']}"
            combined_extracted = " ".join(s["source_text"] for s in segs)
            norm_extracted = _canon_match_text(combined_extracted)
            matched_tokens = [
                tok for tok in case["expected_any_substrings"] if _canon_match_text(tok) in norm_extracted
            ]
            assert len(matched_tokens) >= case["min_matches"], (
                f"Live OCR recognition check failed for {case['label']}: "
                f"extracted={combined_extracted!r}, matched={matched_tokens}"
            )

            # Verify PNG source-page preview + Reflowed Translated-DOCX export
            png_status, png_ct, png_bytes = _http_bytes(
                f"{api_origin}/api/v1/documents/{doc_id}/pdf/pages/1.png",
                headers=auth_hdr,
            )
            assert png_status == 200 and "image/png" in png_ct and len(png_bytes) > 1000

            _, exp_res = _http_json(
                f"{api_origin}/api/v1/documents/{doc_id}/export",
                method="POST",
                headers=auth_hdr,
                json_body={"require_all_confirmed": False, "notes": f"Live OCR export {case['label']}"},
            )
            assert exp_res["export_format"] == "pdf_translated_docx"
            assert exp_res["validation"]["source_pdf_sha256"] == src_sha
            dl_status, _, docx_bytes = _http_bytes(f"{api_origin}{exp_res['download_url']}", headers=auth_hdr)
            assert dl_status == 200
            with zipfile.ZipFile(io.BytesIO(docx_bytes), "r") as zf:
                assert "word/document.xml" in zf.namelist()

            language_evidence.append(
                {
                    "language": case["label"],
                    "source_locale": case["source_locale"],
                    "segments_extracted": len(segs),
                    "ocr_confidence_mean": doc["pdf_meta"]["ocr_confidence_mean"],
                    "matched_tokens": matched_tokens,
                    "extracted_preview": combined_extracted[:120],
                }
            )

        # 4. Verify 2-page Hybrid PDF (Page 1 Native + Page 2 Real Tesseract OCR)
        en_png = tmp / "scan_1.png"
        hybrid_pdf_bytes = _build_two_page_hybrid_pdf_bytes(en_png)
        _, hyb_proj = _http_json(
            f"{api_origin}/api/v1/projects",
            method="POST",
            headers=auth_hdr,
            json_body={"name": "Live Hybrid PDF Verify", "source_locale": "en-US", "target_locale": "fa-AF"},
        )
        ctype_h, body_h = _encode_multipart_formdata(
            {"pdf_extraction_mode": "auto"},
            "file",
            "hybrid_packet.pdf",
            hybrid_pdf_bytes,
        )
        _, hyb_doc = _http_json(
            f"{api_origin}/api/v1/projects/{hyb_proj['id']}/documents",
            method="POST",
            headers=auth_hdr,
            raw_body=body_h,
            content_type=ctype_h,
        )
        assert hyb_doc["pdf_meta"]["overall_provenance"] == "hybrid", hyb_doc["pdf_meta"]
        assert hyb_doc["pdf_meta"]["native_pages_count"] == 1
        assert hyb_doc["pdf_meta"]["ocr_pages_count"] == 1

        # Verify authorized Retry-with-OCR (`v1 -> v2`) on Page 1 via real Tesseract 5
        _, reproc_res = _http_json(
            f"{api_origin}/api/v1/documents/{hyb_doc['id']}/pdf/reprocess-ocr",
            method="POST",
            headers=auth_hdr,
            json_body={"mode": "ocr", "pages": [1, 2], "carry_over_translations": True},
        )
        assert reproc_res["document"]["version_number"] == 2, reproc_res["document"]
        assert reproc_res["document"]["pdf_meta"]["overall_provenance"] == "ocr", reproc_res["document"]["pdf_meta"]
        assert reproc_res["document"]["pdf_meta"]["ocr_pages_count"] == 2, reproc_res["document"]["pdf_meta"]

        # 5. Verify honest missing language pack failure (`deu` not installed -> 422 OCR_LANGUAGE_PACK_MISSING)
        ctype_bad, body_bad = _encode_multipart_formdata(
            {"pdf_extraction_mode": "ocr", "ocr_languages": "deu"},
            "file",
            "uninstalled_deu.pdf",
            _png_to_image_only_pdf_bytes(en_png),
        )
        bad_status, bad_payload = _http_json(
            f"{api_origin}/api/v1/projects/{hyb_proj['id']}/documents",
            method="POST",
            headers=auth_hdr,
            raw_body=body_bad,
            content_type=ctype_bad,
            expected_statuses=(422,),
        )
        assert bad_status == 422
        assert bad_payload.get("error_code") == "OCR_LANGUAGE_PACK_MISSING", bad_payload

    report = {
        "status": "ALL_LIVE_OCR_CHECKS_PASSED",
        "tesseract_version": ocr_caps.get("engine_version"),
        "installed_languages": ocr_caps.get("installed_languages"),
        "traineddata_bytes": lang_pack_sizes,
        "language_recognition_evidence": language_evidence,
        "hybrid_pdf_verified": True,
        "missing_lang_fail_closed_verified": True,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
