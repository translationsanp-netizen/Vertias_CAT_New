"""XLIFF 1.2 import security suite — hardened XML/interchange boundaries.

Covers adversarial input rejection (DOCTYPE/ENTITY, wrong root, unsupported
version, malformed structure, unsupported/unbalanced inline codes, missing source,
excessive nesting, invalid encoding) plus an API-level upload control. All fixtures
are synthetic (zero customer data).
"""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from app.config import Settings
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.filters.detector import detect_and_validate_document
from app.filters.registry import parse_document_package
from app.main import create_app
from tests.fixtures.xliff_factory import (
    XLIFF_NS,
    basic_xliff,
    build_xliff,
    prefixed_xliff,
    deep_nesting_xliff,
    doctype_xliff,
    malformed_xliff,
    missing_source_xliff,
    unbalanced_inline_xliff,
    unknown_inline_xliff,
    version2_xliff,
    wrong_root_xliff,
)


def _settings(tmp_path: Path, name: str = "xliff_sec.db", **overrides: object) -> Settings:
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


def test_xliff_valid_detection_and_inventory(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, "valid.xlf", basic_xliff())
    detected = detect_and_validate_document(path, "valid.xlf", settings)
    assert detected.detected_format == "xliff"
    assert detected.filter_id == "xliff-interchange-v1"
    assert detected.media_type == "application/xliff+xml"
    assert detected.canonical_extension == ".xlf"
    assert detected.part_inventory[0]["translatable"] is True


def test_xliff_rejects_doctype_and_entities(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, "evil_doctype.xlf", doctype_xliff())
    with pytest.raises(CatDomainError) as exc:
        detect_and_validate_document(path, "evil_doctype.xlf", settings)
    assert exc.value.code == DiagnosticErrorCode.XML_ENTITY_OR_DTD_DISALLOWED
    assert exc.value.stage == ProcessingStage.XML_PARSE


def test_xliff_rejects_version_mismatch_in_1_2_namespace(tmp_path: Path) -> None:
    """A 1.2-namespaced document declaring another version is still rejected.

    XLIFF 2.0 is supported, but only through its own validated root
    (namespace + version, see `tests/integration/test_xliff2_workflow.py`); an
    XLIFF 1.2 namespace carrying `version="2.0"` is not a valid document of either
    standard, so it stays rejected instead of being guessed into a filter.
    """
    settings = _settings(tmp_path)
    path = _write(tmp_path, "v2.xlf", version2_xliff())
    with pytest.raises(CatDomainError) as exc:
        detect_and_validate_document(path, "v2.xlf", settings)
    assert exc.value.code == DiagnosticErrorCode.UNSUPPORTED_FORMAT_V1
    assert exc.value.stage == ProcessingStage.INTERCHANGE_PARSE
    assert "1.2" in exc.value.message
    assert exc.value.diagnostics.get("xliff_version") == "2.0"


def test_xliff_rejects_wrong_root_element(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, "actually_html.xlf", wrong_root_xliff())
    with pytest.raises(CatDomainError) as exc:
        detect_and_validate_document(path, "actually_html.xlf", settings)
    assert exc.value.code == DiagnosticErrorCode.EXTENSION_SIGNATURE_MISMATCH
    assert exc.value.stage == ProcessingStage.INTERCHANGE_PARSE
    assert exc.value.diagnostics.get("root_element") == "html"


def test_xliff_rejects_malformed_document(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, "malformed.xlf", malformed_xliff())
    with pytest.raises(CatDomainError) as exc:
        detect_and_validate_document(path, "malformed.xlf", settings)
    assert exc.value.code == DiagnosticErrorCode.XML_MALFORMED
    assert exc.value.stage == ProcessingStage.XML_PARSE


def test_xliff_rejects_unsupported_inline_element(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, "vendor.xlf", unknown_inline_xliff())
    with pytest.raises(CatDomainError) as exc:
        parse_document_package(path, "vendor.xlf", source_locale="en-US", target_locale="fa-AF", settings=settings)
    assert exc.value.code == DiagnosticErrorCode.XLIFF_UNSUPPORTED_INLINE
    assert exc.value.stage == ProcessingStage.INTERCHANGE_PARSE
    assert exc.value.diagnostics.get("element") == "slc"
    assert "bpt/ept" in exc.value.message or "Supported" in exc.value.message


def test_xliff_rejects_unbalanced_inline_codes(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, "unbalanced.xlf", unbalanced_inline_xliff())
    with pytest.raises(CatDomainError) as exc:
        parse_document_package(path, "unbalanced.xlf", source_locale="en-US", target_locale="fa-AF", settings=settings)
    assert exc.value.code == DiagnosticErrorCode.XML_MALFORMED
    assert exc.value.stage == ProcessingStage.INTERCHANGE_PARSE


def test_xliff_rejects_missing_source_element(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, "no_source.xlf", missing_source_xliff())
    with pytest.raises(CatDomainError) as exc:
        parse_document_package(path, "no_source.xlf", source_locale="en-US", target_locale="fa-AF", settings=settings)
    assert exc.value.code == DiagnosticErrorCode.XML_MALFORMED
    assert "source" in exc.value.message


def test_xliff_rejects_excessive_nesting(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, "deep.xlf", deep_nesting_xliff())
    with pytest.raises(CatDomainError) as exc:
        parse_document_package(path, "deep.xlf", source_locale="en-US", target_locale="fa-AF", settings=settings)
    # Either lxml's own depth guard (XML_MALFORMED) or the configured depth cap.
    assert exc.value.code in {
        DiagnosticErrorCode.XML_MALFORMED,
        DiagnosticErrorCode.XML_DEPTH_EXCEEDED,
    }
    assert exc.value.stage == ProcessingStage.XML_PARSE


def test_xliff_rejects_invalid_encoding(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, "binary.xlf", b"\xff\xfe\x00\x81 invalid utf-8 \x82")
    with pytest.raises(CatDomainError) as exc:
        detect_and_validate_document(path, "binary.xlf", settings)
    assert exc.value.code in {
        DiagnosticErrorCode.TEXT_ENCODING_INVALID,
        DiagnosticErrorCode.XML_MALFORMED,
    }


def test_xliff_api_upload_control_and_unsupported_extension(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "xliff_api.db")
    app = create_app(settings)
    with TestClient(app) as client:
        proj = client.post(
            "/api/v1/projects",
            json={"name": "XLIFF Security", "source_locale": "en-US", "target_locale": "fa-AF"},
        )
        assert proj.status_code in (200, 201), proj.text
        pid = proj.json()["id"]

        res = client.post(
            f"/api/v1/projects/{pid}/documents",
            files={"file": ("bilingual.xlf", basic_xliff(), "application/xliff+xml")},
        )
        assert res.status_code == 201, res.text
        assert res.json()["format"] == "xliff"

        # Rejected variants never persist nodes.
        res = client.post(
            f"/api/v1/projects/{pid}/documents",
            files={"file": ("evil.xlf", doctype_xliff(), "application/xliff+xml")},
        )
        assert res.status_code == 400
        assert res.json()["error_code"] == "XML_ENTITY_OR_DTD_DISALLOWED"

        res = client.post(
            f"/api/v1/projects/{pid}/documents",
            files={"file": ("legacy.doc", b"\xd0\xcf\x11\xe0fake", "application/msword")},
        )
        assert res.status_code in (400, 422), res.text
        assert res.json()["error_code"] == "LEGACY_BINARY_DOC_UNSUPPORTED"


def test_xliff_rejects_missing_root_namespace(tmp_path: Path) -> None:
    """A bare `<xliff version="1.2">` without the OASIS namespace is not XLIFF 1.2."""
    settings = _settings(tmp_path)
    path = _write(
        tmp_path,
        "no_ns.xlf",
        build_xliff(
            files=[
                {
                    "original": "plain.docx",
                    "source_language": "en-US",
                    "target_language": "fa-AF",
                    "units": [{"id": "u1", "source": "Plain text."}],
                }
            ],
            xmlns=None,
        ),
    )
    with pytest.raises(CatDomainError) as exc:
        detect_and_validate_document(path, "no_ns.xlf", settings)
    assert exc.value.code == DiagnosticErrorCode.XLIFF_NAMESPACE_MISMATCH
    assert exc.value.stage == ProcessingStage.INTERCHANGE_PARSE
    assert exc.value.http_status == 400
    assert exc.value.diagnostics.get("expected_namespace") == XLIFF_NS
    assert exc.value.diagnostics.get("actual_namespace") == "(none)"
    assert exc.value.diagnostics.get("reason") == "root_namespace_missing_or_wrong"
    assert "urn:oasis:names:tc:xliff:document:1.2" in exc.value.recovery_hint


def test_xliff_rejects_wrong_root_namespace(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(
        tmp_path,
        "wrong_ns.xlf",
        build_xliff(
            files=[
                {
                    "original": "plain.docx",
                    "source_language": "en-US",
                    "target_language": "fa-AF",
                    "units": [{"id": "u1", "source": "Plain text."}],
                }
            ],
            xmlns="urn:example:not-the-xliff-namespace",
        ),
    )
    with pytest.raises(CatDomainError) as exc:
        detect_and_validate_document(path, "wrong_ns.xlf", settings)
    assert exc.value.code == DiagnosticErrorCode.XLIFF_NAMESPACE_MISMATCH
    assert exc.value.diagnostics.get("expected_namespace") == XLIFF_NS
    assert exc.value.diagnostics.get("actual_namespace") == "urn:example:not-the-xliff-namespace"


def test_xliff_rejects_structural_element_in_foreign_namespace(tmp_path: Path) -> None:
    """A namespace reset (xmlns="") on a structural element fails closed."""
    settings = _settings(tmp_path)
    raw = (
        f'<xliff xmlns="{XLIFF_NS}" version="1.2">'
        f'<file original="reset.docx" source-language="en-US" target-language="fa-AF"><body>'
        f'<trans-unit xmlns="" id="s1"><source>text</source></trans-unit>'
        f"</body></file></xliff>"
    ).encode("utf-8")
    path = _write(tmp_path, "reset_ns.xlf", raw)
    with pytest.raises(CatDomainError) as exc:
        parse_document_package(
            path, "reset_ns.xlf", source_locale="en-US", target_locale="fa-AF", settings=settings
        )
    assert exc.value.code == DiagnosticErrorCode.XLIFF_NAMESPACE_MISMATCH
    assert exc.value.diagnostics.get("element") == "trans-unit"
    assert exc.value.diagnostics.get("actual_namespace") == "(none)"


def test_xliff_rejects_mixed_namespace_inline_markup(tmp_path: Path) -> None:
    """Inline markup outside the XLIFF namespace is rejected, not silently accepted."""
    settings = _settings(tmp_path)
    raw = (
        f'<xliff xmlns="{XLIFF_NS}" version="1.2">'
        f'<file original="mixed.docx" source-language="en-US" target-language="fa-AF"><body>'
        f'<trans-unit id="m1"><source>ok <ph xmlns="">bad</ph></source></trans-unit>'
        f"</body></file></xliff>"
    ).encode("utf-8")
    path = _write(tmp_path, "mixed_ns.xlf", raw)
    with pytest.raises(CatDomainError) as exc:
        parse_document_package(
            path, "mixed_ns.xlf", source_locale="en-US", target_locale="fa-AF", settings=settings
        )
    assert exc.value.code == DiagnosticErrorCode.XLIFF_NAMESPACE_MISMATCH
    assert exc.value.diagnostics.get("element") == "ph"
    assert "namespace" in exc.value.message.lower()


def test_xliff_accepts_namespace_prefix_variant(tmp_path: Path) -> None:
    """`x:xliff` / `x:file` / `x:trans-unit` with the correct URI is valid XLIFF 1.2."""
    settings = _settings(tmp_path)
    path = _write(tmp_path, "prefixed.xlf", prefixed_xliff())
    detected = detect_and_validate_document(path, "prefixed.xlf", settings)
    assert detected.detected_format == "xliff"
    parsed = parse_document_package(
        path, "prefixed.xlf", source_locale="en-US", target_locale="fa-AF", settings=settings
    )
    assert parsed.stats["total_segments"] == 2
    targets = [seg.initial_target for nd in parsed.nodes for seg in nd.segments if seg.initial_target]
    assert targets and "نوع پیشونددار" in targets[0]
