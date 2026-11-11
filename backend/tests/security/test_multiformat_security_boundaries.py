"""Adversarial Security & Malformed Input Boundary Suite for Multi-Format Ingestion.

Verifies rejection of:
- Macro-enabled Office packages (`.xlsm`, `.pptm`, `.xltm`, `.potm`) and embedded `vbaProject.bin`
- Legacy OLE2 binary Office documents (`.xls`, `.ppt`, or OLE2 disguised as `.xlsx`/`.html`/`.json`)
- Cross-OOXML spoofing (`.docx` renamed to `.xlsx`, `.xlsx` renamed to `.pptx`, etc.)
- Binary PDF/ZIP/PNG/NUL streams disguised as `.html`, `.xml`, `.md`, or `.json`
- Invalid UTF-8 / UTF-16 streams (`TEXT_ENCODING_INVALID`)
- HTML & XML XXE / Billion Laughs `<!ENTITY ...>` declarations (`XML_ENTITY_OR_DTD_DISALLOWED`)
- Excessive XML/HTML/JSON nesting depth (`XML_DEPTH_EXCEEDED`)
- Malformed JSON (`JSON_MALFORMED`) and formula-only/empty documents (`DOCUMENT_NO_TRANSLATABLE_CONTENT`)
"""

from __future__ import annotations

import zipfile
from pathlib import Path

import openpyxl
import pytest

from fastapi.testclient import TestClient

from app.config import Settings
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode
from app.filters.docx.sample_generator import generate_tmu_sample_docx_bytes
from app.filters.registry import parse_document_package
from app.main import create_app
from app.security.archive_guard import OLE2_MAGIC, PDF_MAGIC, PNG_MAGIC


def test_rejects_macro_enabled_xlsm_pptm_and_embedded_vba_project(tmp_path: Path) -> None:
    settings = Settings(storage_root=tmp_path / "store")

    for ext in (".xlsm", ".pptm", ".xltm", ".potm"):
        macro_file = tmp_path / f"dangerous{ext}"
        macro_file.write_bytes(b"PK\x03\x04dummy")
        with pytest.raises(CatDomainError) as exc_info:
            parse_document_package(macro_file, macro_file.name, source_locale="en-US", settings=settings)
        assert exc_info.value.code == DiagnosticErrorCode.MACRO_FORMAT_DISALLOWED

    # Genuine xlsx containing an injected xl/vbaProject.bin entry must also be blocked
    clean_xlsx = tmp_path / "clean.xlsx"
    wb = openpyxl.Workbook()
    wb.active["A1"] = "Hello"
    wb.save(clean_xlsx)

    poisoned_xlsx = tmp_path / "poisoned.xlsx"
    with zipfile.ZipFile(clean_xlsx, "r") as zin, zipfile.ZipFile(poisoned_xlsx, "w") as zout:
        for item in zin.infolist():
            zout.writestr(item, zin.read(item.filename))
        zout.writestr("xl/vbaProject.bin", b"VBA_PAYLOAD")

    with pytest.raises(CatDomainError) as exc_vba:
        parse_document_package(poisoned_xlsx, "poisoned.xlsx", source_locale="en-US", settings=settings)
    assert exc_vba.value.code == DiagnosticErrorCode.MACRO_FORMAT_DISALLOWED


def test_rejects_legacy_xls_ppt_and_disguised_ole2_binaries(tmp_path: Path) -> None:
    settings = Settings(storage_root=tmp_path / "store")

    for name in ("legacy.xls", "legacy.ppt", "disguised.xlsx", "disguised.json", "disguised.html"):
        fpath = tmp_path / name
        fpath.write_bytes(OLE2_MAGIC + b"\x00" * 64)
        with pytest.raises(CatDomainError) as exc_info:
            parse_document_package(fpath, name, source_locale="en-US", settings=settings)
        assert exc_info.value.code == DiagnosticErrorCode.LEGACY_BINARY_DOC_UNSUPPORTED


def test_rejects_cross_ooxml_extension_spoofing_and_pdf(tmp_path: Path) -> None:
    settings = Settings(storage_root=tmp_path / "store")

    docx_bytes = generate_tmu_sample_docx_bytes()
    spoofed_xlsx = tmp_path / "actually_word.xlsx"
    spoofed_xlsx.write_bytes(docx_bytes)
    with pytest.raises(CatDomainError) as exc_spoof1:
        parse_document_package(spoofed_xlsx, "actually_word.xlsx", source_locale="en-US", settings=settings)
    assert exc_spoof1.value.code == DiagnosticErrorCode.EXTENSION_SIGNATURE_MISMATCH

    wb = openpyxl.Workbook()
    wb.active["A1"] = "Test"
    real_xlsx = tmp_path / "real.xlsx"
    wb.save(real_xlsx)

    spoofed_pptx = tmp_path / "actually_excel.pptx"
    spoofed_pptx.write_bytes(real_xlsx.read_bytes())
    with pytest.raises(CatDomainError) as exc_spoof2:
        parse_document_package(spoofed_pptx, "actually_excel.pptx", source_locale="en-US", settings=settings)
    assert exc_spoof2.value.code == DiagnosticErrorCode.EXTENSION_SIGNATURE_MISMATCH

    spoofed_docx = tmp_path / "actually_excel.docx"
    spoofed_docx.write_bytes(real_xlsx.read_bytes())
    with pytest.raises(CatDomainError) as exc_spoof3:
        parse_document_package(spoofed_docx, "actually_excel.docx", source_locale="en-US", settings=settings)
    assert exc_spoof3.value.code == DiagnosticErrorCode.EXTENSION_SIGNATURE_MISMATCH

    pdf_file = tmp_path / "scan.pdf"
    pdf_file.write_bytes(PDF_MAGIC + b"1.7\n%EOF")
    with pytest.raises(CatDomainError) as exc_pdf:
        parse_document_package(pdf_file, "scan.pdf", source_locale="en-US", settings=settings)
    assert exc_pdf.value.code == DiagnosticErrorCode.PDF_MALFORMED

    unsupported_file = tmp_path / "legacy.rtf"
    unsupported_file.write_bytes(b"{\\rtf1\\ansi Hello}")
    with pytest.raises(CatDomainError) as exc_rtf:
        parse_document_package(unsupported_file, "legacy.rtf", source_locale="en-US", settings=settings)
    assert exc_rtf.value.code == DiagnosticErrorCode.UNSUPPORTED_FORMAT_V1


def test_rejects_disguised_binaries_invalid_utf8_xxe_depth_and_malformed_json(tmp_path: Path) -> None:
    settings = Settings(storage_root=tmp_path / "store", max_xml_depth=16)

    # PNG disguised as .md / .html
    for name in ("fake.md", "fake.html", "fake.xml", "fake.json"):
        p = tmp_path / name
        p.write_bytes(PNG_MAGIC + b"\x00\x01\x02")
        with pytest.raises(CatDomainError) as exc_bin:
            parse_document_package(p, name, source_locale="en-US", settings=settings)
        assert exc_bin.value.code == DiagnosticErrorCode.EXTENSION_SIGNATURE_MISMATCH

    # Invalid UTF-8 & UTF-16 rejected deterministically
    bad_utf8 = tmp_path / "latin1.md"
    bad_utf8.write_bytes(b"# Heading\nInvalid byte: \xff\xfe\xfd")
    with pytest.raises(CatDomainError) as exc_enc:
        parse_document_package(bad_utf8, "latin1.md", source_locale="en-US", settings=settings)
    assert exc_enc.value.code == DiagnosticErrorCode.TEXT_ENCODING_INVALID

    utf16_file = tmp_path / "utf16.json"
    utf16_file.write_bytes('{"hello": "world"}'.encode("utf-16"))
    with pytest.raises(CatDomainError) as exc_u16:
        parse_document_package(utf16_file, "utf16.json", source_locale="en-US", settings=settings)
    assert exc_u16.value.code == DiagnosticErrorCode.TEXT_ENCODING_INVALID

    # HTML & XML XXE entity attacks rejected even after >64KB whitespace padding!
    padded_xxe_xml = (b" " * 70000) + b'<!DOCTYPE root [ <!ENTITY xxe SYSTEM "file:///etc/passwd"> ]><root>&xxe;</root>'
    xxe_xml_path = tmp_path / "xxe.xml"
    xxe_xml_path.write_bytes(padded_xxe_xml)
    with pytest.raises(CatDomainError) as exc_xxe_xml:
        parse_document_package(xxe_xml_path, "xxe.xml", source_locale="en-US", settings=settings)
    assert exc_xxe_xml.value.code == DiagnosticErrorCode.XML_ENTITY_OR_DTD_DISALLOWED

    xxe_html_path = tmp_path / "xxe.html"
    xxe_html_path.write_bytes(b'<!DOCTYPE html [ <!ENTITY lol "boom"> ]><html><body><p>&lol;</p></body></html>')
    with pytest.raises(CatDomainError) as exc_xxe_html:
        parse_document_package(xxe_html_path, "xxe.html", source_locale="en-US", settings=settings)
    assert exc_xxe_html.value.code == DiagnosticErrorCode.XML_ENTITY_OR_DTD_DISALLOWED

    # Deep JSON nesting rejected
    deep_json: dict = {"leaf": "Hello world"}
    for _ in range(25):
        deep_json = {"nested": deep_json}
    deep_json_path = tmp_path / "deep.json"
    import json

    deep_json_path.write_text(json.dumps(deep_json), encoding="utf-8")
    with pytest.raises(CatDomainError) as exc_depth:
        parse_document_package(deep_json_path, "deep.json", source_locale="en-US", settings=settings)
    assert exc_depth.value.code == DiagnosticErrorCode.XML_DEPTH_EXCEEDED

    # Malformed JSON rejected with JSON_MALFORMED
    bad_json_path = tmp_path / "broken.json"
    bad_json_path.write_text('{"title": "Missing comma" "desc": "oops"}', encoding="utf-8")
    with pytest.raises(CatDomainError) as exc_jmal:
        parse_document_package(bad_json_path, "broken.json", source_locale="en-US", settings=settings)
    assert exc_jmal.value.code == DiagnosticErrorCode.JSON_MALFORMED

    # Formula-only workbook rejected with DOCUMENT_NO_TRANSLATABLE_CONTENT
    formula_only = tmp_path / "formulas_only.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws["A1"] = 100
    ws["A2"] = 200
    ws["A3"] = "=SUM(A1:A2)"
    wb.save(formula_only)
    with pytest.raises(CatDomainError) as exc_empty:
        parse_document_package(formula_only, "formulas_only.xlsx", source_locale="en-US", settings=settings)
    assert exc_empty.value.code == DiagnosticErrorCode.DOCUMENT_NO_TRANSLATABLE_CONTENT

    # XML external PUBLIC DTD rejected with XML_ENTITY_OR_DTD_DISALLOWED, while legacy HTML4 PUBLIC doctype works
    public_dtd_xml = tmp_path / "public_dtd.xml"
    public_dtd_xml.write_bytes(
        b'<?xml version="1.0"?>'
        b'<!DOCTYPE root PUBLIC "-//OASIS//DTD DocBook XML V4.5//EN" "http://example.org/docbookx.dtd">'
        b"<root><item>Hello</item></root>"
    )
    with pytest.raises(CatDomainError) as exc_pub_xml:
        parse_document_package(public_dtd_xml, "public_dtd.xml", source_locale="en-US", settings=settings)
    assert exc_pub_xml.value.code == DiagnosticErrorCode.XML_ENTITY_OR_DTD_DISALLOWED

    html4_public = tmp_path / "legacy_html4.html"
    html4_public.write_bytes(
        b'<!DOCTYPE HTML PUBLIC "-//W3C//DTD HTML 4.01 Transitional//EN" "http://www.w3.org/TR/html4/loose.dtd">'
        b"<html><body><p>Legacy HTML4 Paragraph</p></body></html>"
    )
    parsed_html4 = parse_document_package(html4_public, "legacy_html4.html", source_locale="en-US", settings=settings)
    assert parsed_html4.nodes[0].segments[0].source_plain == "Legacy HTML4 Paragraph"

    # Duplicate JSON object keys rejected fail-closed with JSON_MALFORMED
    dup_json = tmp_path / "dup_keys.json"
    dup_json.write_text('{"welcome": "First value", "welcome": "Silent overwrite"}', encoding="utf-8")
    with pytest.raises(CatDomainError) as exc_dup:
        parse_document_package(dup_json, "dup_keys.json", source_locale="en-US", settings=settings)
    assert exc_dup.value.code == DiagnosticErrorCode.JSON_MALFORMED


def test_html_artifact_download_enforces_sandbox_csp_and_nosniff_headers(tmp_path: Path) -> None:
    """Verify /api/v1/artifacts/{id}/download serves HTML/XML artifacts with strict anti-XSS headers."""
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'dl_headers.db'}",
        storage_root=tmp_path / "store",
    )
    app = create_app(settings)
    with TestClient(app) as client:
        login_res = client.post(
            "/api/v1/auth/login",
            json={"email": "pm@tmu.local", "password": settings.default_demo_password},
        )
        assert login_res.status_code == 200, login_res.text
        pm_hdr = {"Authorization": f"Bearer {login_res.json()['access_token']}"}
        proj = client.post(
            "/api/v1/projects",
            headers=pm_hdr,
            json={"name": "HTML Header Sec", "source_locale": "en-US", "target_locale": "fa-AF"},
        ).json()
        up = client.post(
            f"/api/v1/projects/{proj['id']}/documents",
            headers=pm_hdr,
            files={"file": ("landing.html", b"<!DOCTYPE html><html><body><p>Hello</p></body></html>", "text/html")},
        )
        assert up.status_code in {200, 201}, up.text
        doc_id = up.json()["id"]
        exp = client.post(
            f"/api/v1/documents/{doc_id}/export",
            headers=pm_hdr,
            json={"require_all_confirmed": False},
        )
        assert exp.status_code == 200, exp.text
        dl = client.get(exp.json()["download_url"], headers=pm_hdr)
        assert dl.status_code == 200
        assert dl.headers.get("x-content-type-options") == "nosniff"
        assert "sandbox" in (dl.headers.get("content-security-policy") or "")
        assert "default-src 'none'" in (dl.headers.get("content-security-policy") or "")
        assert "no-store" in (dl.headers.get("cache-control") or "")

