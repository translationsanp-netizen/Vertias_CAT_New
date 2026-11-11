#!/usr/bin/env python3
"""Synthetic End-to-End Tier-2 Visual Rendering Verifier (Zero External Dependencies).

Talks over HTTP to an isolated disposable `tmu-cat-api` instance (`http://127.0.0.1:8000`
by default), creates synthetic multi-page `.docx` (with Dari + Pashto RTL translations
and installed + unavailable font references), multi-sheet `.xlsx`, and multi-slide `.pptx`
packages in memory using pure stdlib `zipfile`, triggers real Tier-2 visual previews,
verifies SHA-256 digests on every returned PDF and PNG page, and writes a JSON verification
bundle for independent `pypdf` + `Pillow` inspection inside `tmu-render-sidecar`.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import sys
import time
import urllib.error
import urllib.request
import uuid
import zipfile
from typing import Any


def build_synthetic_multipage_docx() -> bytes:
    """Build a valid 2-page OOXML `.docx` referencing installed `DejaVu Sans` and missing `B Nazanin`."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "[Content_Types].xml",
            """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
  <Override PartName="/word/fontTable.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.fontTable+xml"/>
</Types>""",
        )
        zf.writestr(
            "_rels/.rels",
            """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>""",
        )
        zf.writestr(
            "word/_rels/document.xml.rels",
            """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rIdFont1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/fontTable" Target="fontTable.xml"/>
</Relationships>""",
        )
        zf.writestr(
            "word/fontTable.xml",
            """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:fonts xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:font w:name="DejaVu Sans"/>
  <w:font w:name="B Nazanin"/>
</w:fonts>""",
        )
        zf.writestr(
            "word/document.xml",
            """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:body>
    <w:p>
      <w:r>
        <w:rPr><w:rFonts w:ascii="DejaVu Sans" w:hAnsi="DejaVu Sans" w:cs="DejaVu Sans"/><w:sz w:val="32"/></w:rPr>
        <w:t>Synthetic Customs Governance Policy Overview</w:t>
      </w:r>
    </w:p>
    <w:p>
      <w:r>
        <w:rPr><w:rFonts w:ascii="B Nazanin" w:hAnsi="B Nazanin" w:cs="B Nazanin"/><w:sz w:val="26"/></w:rPr>
        <w:t>Section One: Regional Border Inspection Procedures.</w:t>
      </w:r>
    </w:p>
    <w:p>
      <w:r><w:br w:type="page"/></w:r>
    </w:p>
    <w:p>
      <w:r>
        <w:rPr><w:rFonts w:ascii="DejaVu Sans" w:hAnsi="DejaVu Sans" w:cs="DejaVu Sans"/><w:sz w:val="28"/></w:rPr>
        <w:t>Section Two: Bilingual Tariff Verification Schedule.</w:t>
      </w:r>
    </w:p>
    <w:sectPr>
      <w:pgSz w:w="12240" w:h="15840"/>
      <w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440"/>
    </w:sectPr>
  </w:body>
</w:document>""",
        )
    return buf.getvalue()


def build_synthetic_multisheet_xlsx() -> bytes:
    """Build a valid 2-worksheet OOXML `.xlsx` workbook."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "[Content_Types].xml",
            """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>
  <Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
  <Override PartName="/xl/worksheets/sheet2.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
  <Override PartName="/xl/sharedStrings.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/>
  <Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>
</Types>""",
        )
        zf.writestr(
            "_rels/.rels",
            """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>
</Relationships>""",
        )
        zf.writestr(
            "xl/workbook.xml",
            """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"
          xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
  <sheets>
    <sheet name="Summary" sheetId="1" r:id="rId1"/>
    <sheet name="Schedule" sheetId="2" r:id="rId2"/>
  </sheets>
</workbook>""",
        )
        zf.writestr(
            "xl/_rels/workbook.xml.rels",
            """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>
  <Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet2.xml"/>
  <Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/sharedStrings" Target="sharedStrings.xml"/>
  <Relationship Id="rId4" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
</Relationships>""",
        )
        zf.writestr(
            "xl/styles.xml",
            """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
  <fonts count="1"><font><sz val="12"/><name val="DejaVu Sans"/></font></fonts>
  <fills count="1"><fill><patternFill patternType="none"/></fill></fills>
  <borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>
  <cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
  <cellXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/></cellXfs>
</styleSheet>""",
        )
        zf.writestr(
            "xl/sharedStrings.xml",
            """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" count="4" uniqueCount="4">
  <si><t>Transit Corridor Budget Summary</t></si>
  <si><t>پیمان همکاری گمرکی و ترانزیت</t></si>
  <si><t>Quarterly Customs Inspection Schedule</t></si>
  <si><t>د پښتو او دري رسمي مهالوېش</t></si>
</sst>""",
        )
        zf.writestr(
            "xl/worksheets/sheet1.xml",
            """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
  <sheetData>
    <row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1"><v>125000</v></c></row>
    <row r="2"><c r="A2" t="s"><v>1</v></c><c r="B2"><v>250000</v></c></row>
  </sheetData>
</worksheet>""",
        )
        zf.writestr(
            "xl/worksheets/sheet2.xml",
            """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
  <sheetData>
    <row r="1"><c r="A1" t="s"><v>2</v></c><c r="B1"><v>42</v></c></row>
    <row r="2"><c r="A2" t="s"><v>3</v></c><c r="B2"><v>84</v></c></row>
  </sheetData>
</worksheet>""",
        )
    return buf.getvalue()


def build_synthetic_multislide_pptx() -> bytes:
    """Build a valid 2-slide widescreen 16:9 OOXML `.pptx` presentation."""
    slide_tpl = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<p:sld xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"
       xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"
       xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">
  <p:cSld>
    <p:spTree>
      <p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>
      <p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>
      <p:sp>
        <p:nvSpPr><p:cNvPr id="2" name="Title 1"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr>
        <p:spPr>
          <a:xfrm><a:off x="914400" y="914400"/><a:ext cx="10363200" cy="1828800"/></a:xfrm>
          <a:prstGeom prst="rect"><a:avLst/></a:prstGeom>
        </p:spPr>
        <p:txBody>
          <a:bodyPr/>
          <a:lstStyle/>
          <a:p>
            <a:r>
              <a:rPr lang="en-US" sz="3200" b="1"><a:latin typeface="DejaVu Sans"/><a:cs typeface="DejaVu Sans"/></a:rPr>
              <a:t>{title}</a:t>
            </a:r>
          </a:p>
          <a:p>
            <a:r>
              <a:rPr lang="fa-AF" sz="2400"><a:latin typeface="DejaVu Sans"/><a:cs typeface="DejaVu Sans"/></a:rPr>
              <a:t>{subtitle}</a:t>
            </a:r>
          </a:p>
        </p:txBody>
      </p:sp>
    </p:spTree>
  </p:cSld>
</p:sld>"""

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "[Content_Types].xml",
            """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/ppt/presentation.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"/>
  <Override PartName="/ppt/slides/slide1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>
  <Override PartName="/ppt/slides/slide2.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>
  <Override PartName="/ppt/slideLayouts/slideLayout1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideLayout+xml"/>
  <Override PartName="/ppt/slideMasters/slideMaster1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideMaster+xml"/>
</Types>""",
        )
        zf.writestr(
            "_rels/.rels",
            """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="ppt/presentation.xml"/>
</Relationships>""",
        )
        zf.writestr(
            "ppt/presentation.xml",
            """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<p:presentation xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"
                xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"
                xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">
  <p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rIdMaster1"/></p:sldMasterIdLst>
  <p:sldIdLst>
    <p:sldId id="256" r:id="rIdSlide1"/>
    <p:sldId id="257" r:id="rIdSlide2"/>
  </p:sldIdLst>
  <p:sldSz cx="12192000" cy="6858000"/>
  <p:notesSz cx="6858000" cy="9144000"/>
</p:presentation>""",
        )
        zf.writestr(
            "ppt/_rels/presentation.xml.rels",
            """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rIdMaster1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster" Target="slideMasters/slideMaster1.xml"/>
  <Relationship Id="rIdSlide1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="slides/slide1.xml"/>
  <Relationship Id="rIdSlide2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="slides/slide2.xml"/>
</Relationships>""",
        )
        zf.writestr(
            "ppt/slideMasters/slideMaster1.xml",
            """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<p:sldMaster xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"
             xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"
             xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">
  <p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/></p:spTree></p:cSld>
  <p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" accent2="accent2" accent3="accent3" accent4="accent4" accent5="accent5" accent6="accent6" hlink="hlink" folHlink="folHlink"/>
  <p:sldLayoutIdLst><p:sldLayoutId id="2147483649" r:id="rIdLayout1"/></p:sldLayoutIdLst>
</p:sldMaster>""",
        )
        zf.writestr(
            "ppt/slideMasters/_rels/slideMaster1.xml.rels",
            """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rIdLayout1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout" Target="../slideLayouts/slideLayout1.xml"/>
</Relationships>""",
        )
        zf.writestr(
            "ppt/slideLayouts/slideLayout1.xml",
            """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<p:sldLayout xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"
             xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"
             xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" type="blank">
  <p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/></p:spTree></p:cSld>
</p:sldLayout>""",
        )
        zf.writestr(
            "ppt/slideLayouts/_rels/slideLayout1.xml.rels",
            """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rIdMaster1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster" Target="../slideMasters/slideMaster1.xml"/>
</Relationships>""",
        )
        slide_rels = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rIdLayout1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout" Target="../slideLayouts/slideLayout1.xml"/>
</Relationships>"""
        zf.writestr("ppt/slides/_rels/slide1.xml.rels", slide_rels)
        zf.writestr("ppt/slides/_rels/slide2.xml.rels", slide_rels)
        zf.writestr(
            "ppt/slides/slide1.xml",
            slide_tpl.format(
                title="Slide 1: Regional Customs Modernization",
                subtitle="پیمان همکاری گمرکی و ترجمه اسناد رسمی",
            ),
        )
        zf.writestr(
            "ppt/slides/slide2.xml",
            slide_tpl.format(
                title="Slide 2: Cross-Border Verification Workflow",
                subtitle="د پښتو ژباړې ځانګړی ډول او رسمي سندونه",
            ),
        )
    return buf.getvalue()


def _http_json(
    method: str,
    url: str,
    *,
    headers: dict[str, str] | None = None,
    json_body: dict[str, Any] | None = None,
    raw_body: bytes | None = None,
    content_type: str | None = None,
) -> tuple[int, dict[str, Any]]:
    req_headers = dict(headers or {})
    data = raw_body
    if json_body is not None:
        data = json.dumps(json_body).encode("utf-8")
        req_headers["Content-Type"] = "application/json"
    elif content_type:
        req_headers["Content-Type"] = content_type
    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=45) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body_txt = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {exc.code} on {method} {url}: {body_txt}") from exc


def _http_bytes(url: str, *, headers: dict[str, str]) -> tuple[int, bytes, str]:
    req = urllib.request.Request(url, headers=headers, method="GET")
    with urllib.request.urlopen(req, timeout=45) as resp:
        return resp.status, resp.read(), resp.headers.get("Content-Type", "")


def _multipart_file_body(filename: str, content_type: str, payload: bytes) -> tuple[bytes, str]:
    boundary = f"----TmuVerifyBoundary{uuid.uuid4().hex}"
    chunks = [
        f"--{boundary}\r\n".encode("utf-8"),
        f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'.encode("utf-8"),
        f"Content-Type: {content_type}\r\n\r\n".encode("utf-8"),
        payload,
        f"\r\n--{boundary}--\r\n".encode("utf-8"),
    ]
    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"


def run_live_render_verification(api_origin: str, demo_password: str) -> dict[str, Any]:
    _, login_pm = _http_json(
        "POST",
        f"{api_origin}/api/v1/auth/login",
        json_body={"email": "pm@tmu.local", "password": demo_password},
    )
    pm_hdr = {"Authorization": f"Bearer {login_pm['access_token']}"}

    _, login_tr = _http_json(
        "POST",
        f"{api_origin}/api/v1/auth/login",
        json_body={"email": "translator@tmu.local", "password": demo_password},
    )
    tr_hdr = {"Authorization": f"Bearer {login_tr['access_token']}"}
    tr_user_id = login_tr["user"]["id"]

    _, proj = _http_json(
        "POST",
        f"{api_origin}/api/v1/projects",
        headers=pm_hdr,
        json_body={
            "name": "Phase 3 Isolated Docker Runtime Verification (Dari/Pashto RTL)",
            "source_locale": "en-US",
            "target_locale": "fa-AF",
            "default_translator_id": tr_user_id,
        },
    )
    project_id = proj["id"]

    fixtures = [
        (
            "docx",
            "synthetic_rtl_policy.docx",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            build_synthetic_multipage_docx(),
            True,
        ),
        (
            "xlsx",
            "synthetic_schedule.xlsx",
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            build_synthetic_multisheet_xlsx(),
            False,
        ),
        (
            "pptx",
            "synthetic_briefing.pptx",
            "application/vnd.openxmlformats-officedocument.presentationml.presentation",
            build_synthetic_multislide_pptx(),
            False,
        ),
    ]

    results: list[dict[str, Any]] = []
    for fmt, fname, mime, raw_bytes, translate_rtl in fixtures:
        mp_body, mp_ct = _multipart_file_body(fname, mime, raw_bytes)
        _, doc_info = _http_json(
            "POST",
            f"{api_origin}/api/v1/projects/{project_id}/documents",
            headers=pm_hdr,
            raw_body=mp_body,
            content_type=mp_ct,
        )
        doc_id = doc_info["id"]

        if translate_rtl:
            _, seg_listing = _http_json(
                "GET",
                f"{api_origin}/api/v1/documents/{doc_id}/segments",
                headers=tr_hdr,
            )
            rtl_translations = [
                "پالیسی نظارت گمرکی ملی و ترجمه اسناد رسمی",
                "بخش اول: طرزالعمل تفتیش سرحدی — د پښتو او دري رسمي بڼه",
                "بخش دوم: جدول تصدیق تعرفه دو زبانه — ځانګړی ډول",
            ]
            for idx, seg in enumerate(seg_listing["items"][: len(rtl_translations)]):
                _http_json(
                    "PUT",
                    f"{api_origin}/api/v1/segments/{seg['id']}/target",
                    headers=tr_hdr,
                    json_body={
                        "target_text": rtl_translations[idx],
                        "status": "confirmed",
                        "based_on_revision_no": seg["current_revision_no"],
                        "idempotency_key": f"docker-verify-{fmt}-{idx}",
                    },
                )

        status_code, trig = _http_json(
            "POST",
            f"{api_origin}/api/v1/documents/{doc_id}/visual-preview",
            headers=tr_hdr,
            json_body={"mode": "target", "dpi": 144, "force_refresh": True},
        )
        assert status_code in (200, 202), f"Unexpected trigger status {status_code}: {trig}"

        final_render: dict[str, Any] | None = None
        deadline = time.monotonic() + 60.0
        while time.monotonic() < deadline:
            _, state = _http_json(
                "GET",
                f"{api_origin}/api/v1/documents/{doc_id}/visual-preview?mode=target",
                headers=tr_hdr,
            )
            lr = state.get("latest_render")
            if lr and lr["status"] in {"succeeded", "failed"}:
                final_render = lr
                break
            time.sleep(0.4)

        if final_render is None:
            raise RuntimeError(f"Timed out waiting for {fmt} Tier-2 render to finish.")
        if final_render["status"] != "succeeded":
            raise RuntimeError(f"Tier-2 render failed for {fmt}: {final_render}")

        pdf_status, pdf_bytes, pdf_ct = _http_bytes(
            f"{api_origin}{final_render['pdf_download_url']}",
            headers=tr_hdr,
        )
        assert pdf_status == 200 and pdf_ct.startswith("application/pdf")
        pdf_sha256 = hashlib.sha256(pdf_bytes).hexdigest()
        art_status, art_pdf_bytes, _ = _http_bytes(
            f"{api_origin}/api/v1/artifacts/{final_render['pdf_artifact_id']}/download",
            headers=tr_hdr,
        )
        assert art_status == 200 and hashlib.sha256(art_pdf_bytes).hexdigest() == pdf_sha256

        page_bundles: list[dict[str, Any]] = []
        for pg in final_render["pages"]:
            pg_status, pg_bytes, pg_ct = _http_bytes(
                f"{api_origin}{pg['image_url']}",
                headers=tr_hdr,
            )
            assert pg_status == 200 and pg_ct.startswith("image/png")
            actual_sha = hashlib.sha256(pg_bytes).hexdigest()
            if actual_sha != pg["sha256"]:
                raise RuntimeError(
                    f"SHA-256 mismatch on {fmt} page {pg['page_number']}: expected {pg['sha256']}, got {actual_sha}"
                )
            if len(pg_bytes) != pg["size_bytes"]:
                raise RuntimeError(
                    f"Byte-length mismatch on {fmt} page {pg['page_number']}: expected {pg['size_bytes']}, got {len(pg_bytes)}"
                )
            page_bundles.append(
                {
                    "page_number": pg["page_number"],
                    "sha256": actual_sha,
                    "size_bytes": len(pg_bytes),
                    "reported_width_px": pg["width_px"],
                    "reported_height_px": pg["height_px"],
                    "png_b64": base64.b64encode(pg_bytes).decode("ascii"),
                }
            )

        ft = final_render["font_telemetry"]
        env_meta = final_render["environment"]
        if fmt == "docx":
            assert "B Nazanin" in ft.get("missing_document_fonts", []), ft
            assert ft.get("rtl_dari_pashto_font_available") is True, ft
            assert ft.get("substitution_likely") is True, ft
            assert len(ft.get("detection_limitations", [])) >= 1, ft

        results.append(
            {
                "format": fmt,
                "filename": fname,
                "render_id": final_render["render_id"],
                "duration_ms": final_render["duration_ms"],
                "page_count": final_render["page_count"],
                "pdf_sha256": pdf_sha256,
                "pdf_size_bytes": len(pdf_bytes),
                "pdf_b64": base64.b64encode(pdf_bytes).decode("ascii"),
                "pages": page_bundles,
                "font_telemetry": ft,
                "environment": env_meta,
                "warnings": final_render.get("warnings", []),
            }
        )

    return {"project_id": project_id, "renders": results}


if __name__ == "__main__":
    origin = os.environ.get("TMU_VERIFY_API_ORIGIN", "http://127.0.0.1:8000").rstrip("/")
    password = os.environ.get("TMU_VERIFY_DEMO_PASSWORD", "TmuCatDevBootstrap!2026")
    bundle = run_live_render_verification(origin, password)
    sys.stdout.write(json.dumps(bundle))
