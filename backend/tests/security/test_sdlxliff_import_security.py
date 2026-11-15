"""SDLXLIFF import security suite — hardened XML boundary plus dialect fail-closed rules.

Covers DOCTYPE/ENTITY (XXE), excessive nesting, oversized documents, invalid/UTF-16 encodings,
empty and binary payloads, wrong root/namespace/version, duplicate unit and segment ids,
missing segment ids, nested segmentation, vendor-namespaced inline markup, and an API-level
upload control. Every case must fail closed with an explicit diagnostic code; nothing is
ever silently down-converted to the generic XLIFF 1.2 path.

All fixtures are synthetic (`tests/fixtures/sdlxliff_factory.py`).
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.filters.detector import detect_and_validate_document
from app.filters.registry import parse_document_package
from app.main import create_app
from tests.fixtures.sdlxliff_factory import (
    basic_sdlxliff,
    deep_nesting_sdlxliff,
    duplicate_mid_sdlxliff,
    duplicate_unit_id_sdlxliff,
    empty_sdlxliff,
    missing_mid_sdlxliff,
    nested_seg_mark_sdlxliff,
    plain_xliff_renamed_sdlxliff,
    sdl_inline_namespaced_sdlxliff,
    unsegmented_sdlxliff,
    unsupported_inline_sdlxliff,
    wrong_namespace_sdlxliff,
    wrong_version_sdlxliff,
    xxе_sdlxliff,
)


def _settings(
    tmp_path: Path, name: str = "sdl_sec.db", **overrides: object
) -> Settings:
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


def test_sdlxliff_valid_detection_inventory(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, "valid.sdlxliff", basic_sdlxliff())
    detected = detect_and_validate_document(path, "valid.sdlxliff", settings)
    assert detected.detected_format == "sdlxliff"
    assert detected.filter_id == "sdlxliff-studio-v1"
    assert detected.filter_version == "1.0.0"
    assert detected.media_type == "application/x-sdlxliff+xml; charset=utf-8"
    assert detected.canonical_extension == ".sdlxliff"
    assert detected.part_inventory[0]["translatable"] is True
    assert any(
        warning["code"] == "sdlxliff.dialect_detected"
        for warning in detected.package_warnings
    )


def test_sdlxliff_rejects_doctype_and_external_entities(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, "xxe.sdlxliff", xxе_sdlxliff())
    with pytest.raises(CatDomainError) as exc:
        detect_and_validate_document(path, "xxe.sdlxliff", settings)
    assert exc.value.code in {
        DiagnosticErrorCode.XML_ENTITY_OR_DTD_DISALLOWED,
        DiagnosticErrorCode.XML_MALFORMED,
    }
    # The payload must never be readable through the file.
    assert "/etc/passwd" not in exc.value.message


def test_sdlxliff_rejects_excessive_nesting(tmp_path: Path) -> None:
    settings = _settings(tmp_path, max_xml_depth=32)
    path = _write(tmp_path, "deep.sdlxliff", deep_nesting_sdlxliff(400))
    with pytest.raises(CatDomainError) as exc:
        detect_and_validate_document(path, "deep.sdlxliff", settings)
    # Either lxml's own depth guard (XML_MALFORMED) or the configured depth cap.
    assert exc.value.code in {
        DiagnosticErrorCode.XML_MALFORMED,
        DiagnosticErrorCode.XML_DEPTH_EXCEEDED,
    }
    assert exc.value.stage == ProcessingStage.XML_PARSE


def test_sdlxliff_rejects_oversized_document(tmp_path: Path) -> None:
    settings = _settings(tmp_path, max_single_xml_bytes=1024)
    path = _write(tmp_path, "big.sdlxliff", basic_sdlxliff())
    with pytest.raises(CatDomainError) as exc:
        detect_and_validate_document(path, "big.sdlxliff", settings)
    assert exc.value.code == DiagnosticErrorCode.XML_PART_TOO_LARGE


def test_sdlxliff_rejects_utf16_and_non_text_payloads(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    utf16 = _write(
        tmp_path, "utf16.sdlxliff", basic_sdlxliff().decode("utf-8").encode("utf-16")
    )
    with pytest.raises(CatDomainError) as exc:
        detect_and_validate_document(utf16, "utf16.sdlxliff", settings)
    assert exc.value.code in {
        DiagnosticErrorCode.TEXT_ENCODING_INVALID,
        DiagnosticErrorCode.EXTENSION_SIGNATURE_MISMATCH,
    }

    binary = _write(tmp_path, "fake.sdlxliff", b"PK\x03\x04rest-of-a-zip")
    with pytest.raises(CatDomainError) as exc2:
        detect_and_validate_document(binary, "fake.sdlxliff", settings)
    assert exc2.value.code == DiagnosticErrorCode.EXTENSION_SIGNATURE_MISMATCH

    empty = _write(tmp_path, "empty.sdlxliff", b"")
    with pytest.raises(CatDomainError) as exc3:
        detect_and_validate_document(empty, "empty.sdlxliff", settings)
    assert exc3.value.code == DiagnosticErrorCode.UPLOAD_EMPTY_FILE


def test_sdlxliff_rejects_malformed_xml(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, "broken.sdlxliff", b"<xliff version='1.2'><file></xliff>")
    with pytest.raises(CatDomainError) as exc:
        detect_and_validate_document(path, "broken.sdlxliff", settings)
    assert exc.value.code == DiagnosticErrorCode.XML_MALFORMED


def test_sdlxliff_rejects_wrong_root_element(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(
        tmp_path, "root.sdlxliff", b"<?xml version='1.0'?><html><body/></html>"
    )
    with pytest.raises(CatDomainError) as exc:
        detect_and_validate_document(path, "root.sdlxliff", settings)
    assert exc.value.code == DiagnosticErrorCode.EXTENSION_SIGNATURE_MISMATCH


@pytest.mark.parametrize(
    ("payload_fn", "expected_code"),
    [
        (
            plain_xliff_renamed_sdlxliff,
            DiagnosticErrorCode.SDLXLIFF_DIALECT_UNRECOGNIZED,
        ),
        (wrong_namespace_sdlxliff, DiagnosticErrorCode.XLIFF_NAMESPACE_MISMATCH),
        (wrong_version_sdlxliff, DiagnosticErrorCode.SDLXLIFF_UNSUPPORTED_VERSION),
    ],
)
def test_sdlxliff_rejects_dialect_confusion(
    tmp_path: Path, payload_fn, expected_code
) -> None:
    """The extension is never trusted on its own, and versions are never guessed."""
    settings = _settings(tmp_path, f"dialect_{payload_fn.__name__}.db")
    path = _write(tmp_path, "dialect.sdlxliff", payload_fn())
    with pytest.raises(CatDomainError) as exc:
        detect_and_validate_document(path, "dialect.sdlxliff", settings)
    assert exc.value.code == expected_code


@pytest.mark.parametrize(
    ("payload_fn", "expected_code"),
    [
        (duplicate_mid_sdlxliff, DiagnosticErrorCode.SDLXLIFF_DUPLICATE_SEGMENT_ID),
        (duplicate_unit_id_sdlxliff, DiagnosticErrorCode.SDLXLIFF_DUPLICATE_UNIT_ID),
        (missing_mid_sdlxliff, DiagnosticErrorCode.SDLXLIFF_MISSING_SEGMENT_ID),
        (nested_seg_mark_sdlxliff, DiagnosticErrorCode.SDLXLIFF_UNSUPPORTED_STRUCTURE),
        (unsegmented_sdlxliff, DiagnosticErrorCode.SDLXLIFF_UNSUPPORTED_STRUCTURE),
        (unsupported_inline_sdlxliff, DiagnosticErrorCode.SDLXLIFF_UNSUPPORTED_INLINE),
        (sdl_inline_namespaced_sdlxliff, DiagnosticErrorCode.XLIFF_NAMESPACE_MISMATCH),
    ],
)
def test_sdlxliff_structural_rejections_are_typed(
    tmp_path: Path, payload_fn, expected_code: DiagnosticErrorCode
) -> None:
    settings = _settings(tmp_path, f"struct_{payload_fn.__name__}.db")
    path = _write(tmp_path, "struct.sdlxliff", payload_fn())
    with pytest.raises(CatDomainError) as exc:
        parse_document_package(
            path,
            "struct.sdlxliff",
            source_locale="en-US",
            target_locale="fa-AF",
            settings=settings,
        )
    assert exc.value.code == expected_code
    # Rejections carry actionable diagnostics (never a bare 500-style message).
    assert exc.value.recovery_hint is not None or exc.value.diagnostics


def test_sdlxliff_api_upload_rejects_dialect_confusion(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "sdl_api_sec.db")
    app = create_app(settings)
    with TestClient(app) as client:
        project = client.post(
            "/api/v1/projects",
            json={
                "name": "SDLXLIFF Security",
                "source_locale": "en-US",
                "target_locale": "fa-AF",
            },
        ).json()
        res = client.post(
            f"/api/v1/projects/{project['id']}/documents",
            files={
                "file": (
                    "renamed.sdlxliff",
                    plain_xliff_renamed_sdlxliff(),
                    "application/x-sdlxliff+xml",
                )
            },
        )
        assert res.status_code == 400
        assert "SDLXLIFF_DIALECT_UNRECOGNIZED" in res.text

        xxe = client.post(
            f"/api/v1/projects/{project['id']}/documents",
            files={
                "file": ("xxe.sdlxliff", xxе_sdlxliff(), "application/x-sdlxliff+xml")
            },
        )
        assert xxe.status_code in (400, 422)
        assert "/etc/passwd" not in xxe.text


def test_sdlxliff_document_with_no_segments_fails_closed(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "sdl_empty.db")
    path = _write(tmp_path, "empty-body.sdlxliff", empty_sdlxliff())
    with pytest.raises(CatDomainError) as exc:
        parse_document_package(
            path,
            "empty-body.sdlxliff",
            source_locale="en-US",
            target_locale="fa-AF",
            settings=settings,
        )
    assert exc.value.code == DiagnosticErrorCode.DOCUMENT_NO_TRANSLATABLE_CONTENT


def test_sdlxliff_segment_limit_fails_closed(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "sdl_limit.db", max_sdlxliff_trans_units=1)
    path = _write(tmp_path, "limit.sdlxliff", basic_sdlxliff())
    with pytest.raises(CatDomainError) as exc:
        parse_document_package(
            path,
            "limit.sdlxliff",
            source_locale="en-US",
            target_locale="fa-AF",
            settings=settings,
        )
    assert exc.value.code == DiagnosticErrorCode.SDLXLIFF_LIMIT_EXCEEDED
