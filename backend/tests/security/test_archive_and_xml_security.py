"""Adversarial security boundary tests for archives and XML parsing (Report §24.1)."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest

from app.config import Settings
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode
from app.filters.detector import detect_and_validate_docx
from app.security.archive_guard import OLE2_MAGIC, safe_xml_fromstring


def test_rejects_legacy_doc_and_macro_docm_and_fake_docx(tmp_path: Path) -> None:
    settings = Settings(storage_root=tmp_path / "store")

    doc_file = tmp_path / "legacy.doc"
    doc_file.write_bytes(OLE2_MAGIC + b"\x00" * 64)
    with pytest.raises(CatDomainError) as exc_doc:
        detect_and_validate_docx(doc_file, "legacy.doc", settings)
    assert exc_doc.value.code == DiagnosticErrorCode.LEGACY_BINARY_DOC_UNSUPPORTED

    renamed_ole = tmp_path / "disguised.docx"
    renamed_ole.write_bytes(OLE2_MAGIC + b"\x00" * 64)
    with pytest.raises(CatDomainError) as exc_ole:
        detect_and_validate_docx(renamed_ole, "disguised.docx", settings)
    assert exc_ole.value.code == DiagnosticErrorCode.LEGACY_BINARY_DOC_UNSUPPORTED

    docm_file = tmp_path / "macro.docm"
    docm_file.write_bytes(b"PK\x03\x04dummy")
    with pytest.raises(CatDomainError) as exc_docm:
        detect_and_validate_docx(docm_file, "macro.docm", settings)
    assert exc_docm.value.code == DiagnosticErrorCode.MACRO_FORMAT_DISALLOWED

    plain_fake = tmp_path / "plain.docx"
    plain_fake.write_bytes(b"This is plain text pretending to be docx")
    with pytest.raises(CatDomainError) as exc_fake:
        detect_and_validate_docx(plain_fake, "plain.docx", settings)
    assert exc_fake.value.code == DiagnosticErrorCode.EXTENSION_SIGNATURE_MISMATCH


def test_rejects_path_traversal_and_symlinks_in_zip(tmp_path: Path) -> None:
    settings = Settings(storage_root=tmp_path / "store")

    traversal_zip = tmp_path / "traversal.docx"
    with zipfile.ZipFile(traversal_zip, "w") as zf:
        zf.writestr("../../etc/passwd", b"root:x:0:0:")
    with pytest.raises(CatDomainError) as exc_trav:
        detect_and_validate_docx(traversal_zip, "traversal.docx", settings)
    assert exc_trav.value.code == DiagnosticErrorCode.ARCHIVE_PATH_TRAVERSAL

    symlink_zip = tmp_path / "symlink.docx"
    with zipfile.ZipFile(symlink_zip, "w") as zf:
        zi = zipfile.ZipInfo("word/link.xml")
        zi.external_attr = (0o120777) << 16  # POSIX symlink bitmask
        zf.writestr(zi, b"/etc/shadow")
    with pytest.raises(CatDomainError) as exc_sym:
        detect_and_validate_docx(symlink_zip, "symlink.docx", settings)
    assert exc_sym.value.code == DiagnosticErrorCode.ARCHIVE_SYMLINK_DISALLOWED


def test_rejects_zip_bomb_compression_ratio_and_entry_flood(tmp_path: Path) -> None:
    # 1. Compression ratio bomb (highly repetitive zeros > 100:1)
    settings_ratio = Settings(storage_root=tmp_path / "store", max_compression_ratio=50.0)
    bomb_zip = tmp_path / "bomb.docx"
    with zipfile.ZipFile(bomb_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("word/document.xml", b"0" * (2 * 1024 * 1024))
    with pytest.raises(CatDomainError) as exc_bomb:
        detect_and_validate_docx(bomb_zip, "bomb.docx", settings_ratio)
    assert exc_bomb.value.code == DiagnosticErrorCode.ARCHIVE_COMPRESSION_RATIO_EXCEEDED

    # 2. Excessive entry count
    settings_entries = Settings(storage_root=tmp_path / "store", max_zip_entries=10)
    flood_zip = tmp_path / "flood.docx"
    with zipfile.ZipFile(flood_zip, "w") as zf:
        for idx in range(25):
            zf.writestr(f"word/part_{idx}.xml", b"<a/>")
    with pytest.raises(CatDomainError) as exc_flood:
        detect_and_validate_docx(flood_zip, "flood.docx", settings_entries)
    assert exc_flood.value.code == DiagnosticErrorCode.ARCHIVE_TOO_MANY_ENTRIES


def test_rejects_xxe_and_billion_laughs_entity_expansion() -> None:
    xxe_payload = b"""<?xml version="1.0"?>
    <!DOCTYPE foo [ <!ENTITY xxe SYSTEM "file:///etc/passwd"> ]>
    <root>&xxe;</root>
    """
    with pytest.raises(CatDomainError) as exc_xxe:
        safe_xml_fromstring(xxe_payload, "word/document.xml")
    assert exc_xxe.value.code == DiagnosticErrorCode.XML_ENTITY_OR_DTD_DISALLOWED

    billion_laughs = b"""<?xml version="1.0"?>
    <!DOCTYPE lolz [
      <!ENTITY lol "lol">
      <!ENTITY lol2 "&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;">
    ]>
    <root>&lol2;</root>
    """
    with pytest.raises(CatDomainError) as exc_lol:
        safe_xml_fromstring(billion_laughs, "word/document.xml")
    assert exc_lol.value.code == DiagnosticErrorCode.XML_ENTITY_OR_DTD_DISALLOWED


def test_rejects_zip_missing_required_docx_parts(tmp_path: Path) -> None:
    settings = Settings(storage_root=tmp_path / "store")
    incomplete = tmp_path / "incomplete.docx"
    with zipfile.ZipFile(incomplete, "w") as zf:
        zf.writestr("hello.txt", b"not an opc package")
    with pytest.raises(CatDomainError) as exc_inc:
        detect_and_validate_docx(incomplete, "incomplete.docx", settings)
    assert exc_inc.value.code == DiagnosticErrorCode.DOCX_MISSING_REQUIRED_PART
