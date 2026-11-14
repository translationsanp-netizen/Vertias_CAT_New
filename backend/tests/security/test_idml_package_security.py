"""IDML package security suite — hardened ZIP/XML boundaries for the InDesign workflow.

Covers archive traversal/symlink/ratio/nested-archive guards, required-part and
mimetype structure checks, cross-format (OOXML) disguises, malformed story XML,
and an API-level upload control. All fixtures are synthetic (zero customer data).
"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from app.config import Settings
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.filters.detector import detect_and_validate_document
from app.filters.registry import parse_document_package
from app.main import create_app
from tests.fixtures.idml_factory import (
    build_idml_package,
    build_idml_symlink_package,
    build_idml_traversal_package,
    build_idml_zip_bomb,
    build_ooxml_disguised_as_idml,
)


def _settings(tmp_path: Path, name: str = "idml_sec.db", **overrides: object) -> Settings:
    defaults: dict[str, object] = {
        "database_url": f"sqlite:///{(tmp_path / name).as_posix()}",
        "storage_root": tmp_path / f"store_{name}",
        "environment": "test",
        "render_worker_enabled": False,
    }
    defaults.update(overrides)
    return Settings(**defaults)  # type: ignore[arg-type]


def _write(tmp_path: Path, name: str, payload: bytes) -> Path:
    path = tmp_path / name
    path.write_bytes(payload)
    return path


def _strip_entries(base: bytes, names_to_drop: set[str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as out:
        with zipfile.ZipFile(io.BytesIO(base), "r") as src:
            for info in src.infolist():
                if info.filename in names_to_drop:
                    continue
                out.writestr(info, src.read(info.filename))
    return buf.getvalue()


def _rebuild_package(
    base: bytes, *, mimetype_first: bool, mimetype_stored: bool
) -> bytes:
    """Rebuild a valid IDML with a non-conforming mimetype placement/compression."""
    buf = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(base), "r") as src:
        infos = {i.filename: i for i in src.infolist()}
        payloads = {name: src.read(name) for name in infos}
    with zipfile.ZipFile(buf, "w") as out:
        names = list(infos)
        names.remove("mimetype")
        order = (["mimetype"] if mimetype_first else []) + names + ([] if mimetype_first else ["mimetype"])
        for name in order:
            compression = (
                zipfile.ZIP_STORED if (name == "mimetype" and mimetype_stored) else zipfile.ZIP_DEFLATED
            )
            if name == "mimetype" and not mimetype_stored:
                compression = zipfile.ZIP_DEFLATED
            out.writestr(name, payloads[name], compress_type=compression)
    return buf.getvalue()


def test_idml_valid_package_detection_and_inventory(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, "valid.idml", build_idml_package())

    # Fixture itself must satisfy the UCF rule: mimetype first + stored.
    with zipfile.ZipFile(path) as zf:
        first = zf.infolist()[0]
        assert first.filename == "mimetype"
        assert first.compress_type == zipfile.ZIP_STORED

    detected = detect_and_validate_document(path, "valid.idml", settings)
    assert detected.detected_format == "idml"
    assert detected.filter_id == "idml-package-v1"
    assert detected.media_type == "application/vnd.adobe.indesign-idml-package"
    assert detected.canonical_extension == ".idml"
    assert "designmap.xml" in detected.entry_names
    story_parts = [p for p in detected.part_inventory if p["part_name"].startswith("Stories/")]
    assert story_parts and all(p["translatable"] for p in story_parts)
    designmap_part = next(p for p in detected.part_inventory if p["part_name"] == "designmap.xml")
    assert designmap_part["translatable"] is False


def test_idml_rejects_path_traversal_entry(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, "traversal.idml", build_idml_traversal_package())
    with pytest.raises(CatDomainError) as exc:
        detect_and_validate_document(path, "traversal.idml", settings)
    assert exc.value.code == DiagnosticErrorCode.ARCHIVE_PATH_TRAVERSAL
    assert exc.value.stage == ProcessingStage.ARCHIVE_SAFETY_CHECK


def test_idml_rejects_symlink_entry(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, "symlink.idml", build_idml_symlink_package())
    with pytest.raises(CatDomainError) as exc:
        detect_and_validate_document(path, "symlink.idml", settings)
    assert exc.value.code == DiagnosticErrorCode.ARCHIVE_SYMLINK_DISALLOWED


def test_idml_rejects_compression_ratio_bomb(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, "bomb.idml", build_idml_zip_bomb())
    with pytest.raises(CatDomainError) as exc:
        detect_and_validate_document(path, "bomb.idml", settings)
    assert exc.value.code == DiagnosticErrorCode.ARCHIVE_COMPRESSION_RATIO_EXCEEDED
    assert exc.value.stage == ProcessingStage.ARCHIVE_SAFETY_CHECK


def test_idml_rejects_nested_archive_entry(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    nested = build_idml_package(extra_entries=[("Assets/pack.zip", b"PK\x03\x04fake")])
    path = _write(tmp_path, "nested.idml", nested)
    with pytest.raises(CatDomainError) as exc:
        detect_and_validate_document(path, "nested.idml", settings)
    assert exc.value.code == DiagnosticErrorCode.ARCHIVE_NESTED_ARCHIVE_DISALLOWED


def test_idml_requires_mimetype_and_designmap(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    base = build_idml_package()

    no_mimetype = _write(tmp_path, "no_mimetype.idml", _strip_entries(base, {"mimetype"}))
    with pytest.raises(CatDomainError) as exc:
        detect_and_validate_document(no_mimetype, "no_mimetype.idml", settings)
    assert exc.value.code == DiagnosticErrorCode.PACKAGE_MISSING_REQUIRED_PART
    assert exc.value.diagnostics.get("missing_entry") == "mimetype"

    no_designmap = _write(
        tmp_path, "no_designmap.idml", build_idml_package(omit_designmap=True)
    )
    with pytest.raises(CatDomainError) as exc:
        detect_and_validate_document(no_designmap, "no_designmap.idml", settings)
    assert exc.value.code == DiagnosticErrorCode.PACKAGE_MISSING_REQUIRED_PART
    assert exc.value.diagnostics.get("missing_entry") == "designmap.xml"


def test_idml_rejects_mimetype_not_first_entry(tmp_path: Path) -> None:
    """UCF/IDML rule: mimetype MUST be the first archive entry (Adobe IDML spec)."""
    settings = _settings(tmp_path)
    path = _write(
        tmp_path,
        "mimetype_not_first.idml",
        _rebuild_package(build_idml_package(), mimetype_first=False, mimetype_stored=True),
    )
    with pytest.raises(CatDomainError) as exc:
        detect_and_validate_document(path, "mimetype_not_first.idml", settings)
    assert exc.value.code == DiagnosticErrorCode.EXTENSION_SIGNATURE_MISMATCH
    assert exc.value.stage == ProcessingStage.OPC_PACKAGE_INVENTORY
    assert exc.value.diagnostics.get("reason") == "mimetype_not_first_entry"
    assert exc.value.diagnostics.get("first_entry") != "mimetype"


def test_idml_rejects_compressed_mimetype(tmp_path: Path) -> None:
    """UCF/IDML rule: mimetype MUST be stored uncompressed (ZIP_STORED)."""
    settings = _settings(tmp_path)
    path = _write(
        tmp_path,
        "mimetype_deflated.idml",
        _rebuild_package(build_idml_package(), mimetype_first=True, mimetype_stored=False),
    )
    with pytest.raises(CatDomainError) as exc:
        detect_and_validate_document(path, "mimetype_deflated.idml", settings)
    assert exc.value.code == DiagnosticErrorCode.EXTENSION_SIGNATURE_MISMATCH
    assert exc.value.stage == ProcessingStage.OPC_PACKAGE_INVENTORY
    assert exc.value.diagnostics.get("reason") == "mimetype_compressed"
    assert exc.value.diagnostics.get("compress_type") == zipfile.ZIP_DEFLATED


def test_idml_rejects_wrong_mimetype(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(
        tmp_path, "wrong_mimetype.idml",
        build_idml_package(mimetype_value=b"application/zip"),
    )
    with pytest.raises(CatDomainError) as exc:
        detect_and_validate_document(path, "wrong_mimetype.idml", settings)
    assert exc.value.code == DiagnosticErrorCode.EXTENSION_SIGNATURE_MISMATCH
    assert exc.value.stage == ProcessingStage.OPC_PACKAGE_INVENTORY


def test_idml_rejects_disguised_ooxml_package(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, "actually_word.idml", build_ooxml_disguised_as_idml())
    with pytest.raises(CatDomainError) as exc:
        detect_and_validate_document(path, "actually_word.idml", settings)
    assert exc.value.code == DiagnosticErrorCode.EXTENSION_SIGNATURE_MISMATCH


def test_idml_rejects_malformed_story_xml(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(
        tmp_path, "broken_story.idml", build_idml_package(corrupt_story="Story_uEnglish1")
    )
    with pytest.raises(CatDomainError) as exc:
        parse_document_package(
            path, "broken_story.idml", source_locale="en-US", settings=settings
        )
    assert exc.value.code == DiagnosticErrorCode.XML_MALFORMED
    assert exc.value.stage == ProcessingStage.XML_PARSE


def test_idml_api_upload_control_and_unsupported_extension(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "idml_api.db")
    app = create_app(settings)
    with TestClient(app) as client:
        proj = client.post(
            "/api/v1/projects",
            json={"name": "IDML Security", "source_locale": "en-US", "target_locale": "fa-AF"},
        )
        assert proj.status_code in (200, 201), proj.text
        pid = proj.json()["id"]

        res = client.post(
            f"/api/v1/projects/{pid}/documents",
            files={"file": ("contract.idml", build_idml_package(), "application/octet-stream")},
        )
        assert res.status_code == 201, res.text
        assert res.json()["format"] == "idml"

        # Still-rejected formats keep failing cleanly.
        res = client.post(
            f"/api/v1/projects/{pid}/documents",
            files={"file": ("legacy.doc", b"\xd0\xcf\x11\xe0fake", "application/msword")},
        )
        assert res.status_code in (400, 422), res.text
        assert res.json()["error_code"] == "LEGACY_BINARY_DOC_UNSUPPORTED"

        # Traversal upload is rejected before any node is persisted.
        res = client.post(
            f"/api/v1/projects/{pid}/documents",
            files={"file": ("evil.idml", build_idml_traversal_package(), "application/octet-stream")},
        )
        assert res.status_code == 400
        assert res.json()["error_code"] == "ARCHIVE_PATH_TRAVERSAL"
