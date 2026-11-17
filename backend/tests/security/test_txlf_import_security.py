"""Wordfast TXLF import security suite — hardened XML boundary plus dialect fail-closed rules.

A TXLF arrives from external translators and from Wordfast Pro itself, so the import path is
treated as hostile input. This suite pins:

* the hardened XML boundary (no DTD/DOCTYPE, no entity expansion, no network access, a depth cap
  enforced *without* libxml2's ``huge_tree`` escape hatch, and a per-part size cap);
* encoding/container hygiene (UTF-8 only, no UTF-16, no binary or empty payloads, no zipped
  package);
* dialect fail-closed rules — a plain OASIS XLIFF 1.2 renamed ``.txlf`` is refused instead of
  guessed into the TXLF filter, a memoQ/XLIFF 2.0 document renamed ``.txlf`` is named as such,
  and a gs4tr namespace declaration without usage is not evidence;
* structural rejection of anything that would make segment identity or reconstruction ambiguous
  (duplicate/missing unit ids, unbalanced or foreign inline markup);
* the configured trans-unit / segment / group-depth limits, and API-level behaviour (typed 4xx,
  never a 500).

Every case must fail closed with an explicit diagnostic code; nothing is silently down-converted,
dropped or normalised. All fixtures are synthetic (``tests/fixtures/txlf_factory.py``).
"""

from __future__ import annotations

from pathlib import Path

import pytest
from app.config import Settings
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode
from app.filters.detector import detect_and_validate_document
from app.filters.registry import parse_document_package
from app.main import create_app
from fastapi.testclient import TestClient
from tests.fixtures.txlf_factory import (
    basic_txlf,
    deep_group_txlf,
    duplicate_unit_id_txlf,
    foreign_inline_txlf,
    many_units_txlf,
    memoq_named_txlf,
    missing_unit_id_txlf,
    plain_xliff_txlf,
    unbalanced_inline_txlf,
    xliff2_named_txlf,
    xxe_txlf,
)

TX_MEDIA = "application/x-txlf+xml; charset=utf-8"


def _settings(tmp_path: Path, name: str = "tx_sec.db", **overrides: object) -> Settings:
    defaults: dict[str, object] = {
        "database_url": f"sqlite:///{(tmp_path / name).as_posix()}",
        "storage_root": tmp_path / f"store_{name}",
        "environment": "test",
        "render_worker_enabled": False,
    }
    defaults.update(overrides)
    return Settings(**defaults)  # type: ignore[arg-type]


def _write(tmp_path: Path, name: str, payload: str | bytes) -> Path:
    path = tmp_path / name
    path.write_bytes(payload.encode("utf-8") if isinstance(payload, str) else payload)
    return path


def _parse(path: Path, settings: Settings):
    return parse_document_package(
        path,
        path.name,
        source_locale="en-US",
        target_locale="it-IT",
        settings=settings,
    )


def _project(client: TestClient, name: str) -> str:
    res = client.post(
        "/api/v1/projects",
        json={
            "name": name,
            "source_locale": "en-US",
            "target_locale": "it-IT",
            "domain": "general",
        },
    )
    assert res.status_code in (200, 201), res.text
    return res.json()["id"]


# ── XML boundary ─────────────────────────────────────────────────────────


def test_txlf_valid_detection_inventory(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, "ok.txlf", basic_txlf())
    detected = detect_and_validate_document(path, "ok.txlf", settings)
    assert detected.detected_format == "txlf"
    assert detected.filter_id == "txlf-wordfast-v1"
    assert detected.media_type == "application/x-txlf+xml; charset=utf-8"
    assert detected.canonical_extension == ".txlf"


def test_txlf_rejects_doctype_and_external_entities(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, "xxe.txlf", xxe_txlf())
    with pytest.raises(CatDomainError) as excinfo:
        detect_and_validate_document(path, "xxe.txlf", settings)
    assert excinfo.value.code is DiagnosticErrorCode.XML_ENTITY_OR_DTD_DISALLOWED

    with pytest.raises(CatDomainError) as parse_excinfo:
        _parse(path, settings)
    assert parse_excinfo.value.code is DiagnosticErrorCode.XML_ENTITY_OR_DTD_DISALLOWED


def test_txlf_rejects_excessive_nesting_without_huge_tree(tmp_path: Path) -> None:
    settings = _settings(tmp_path, max_xml_depth=16)
    # Stays far below libxml2's own 256-level limit, so the platform guard is what fires.
    path = _write(tmp_path, "deep.txlf", deep_group_txlf(depth=40))
    with pytest.raises(CatDomainError) as excinfo:
        detect_and_validate_document(path, "deep.txlf", settings)
    assert excinfo.value.code is DiagnosticErrorCode.XML_DEPTH_EXCEEDED


def test_txlf_rejects_oversized_document(tmp_path: Path) -> None:
    settings = _settings(tmp_path, max_single_xml_bytes=2_000)
    path = _write(tmp_path, "big.txlf", basic_txlf())
    with pytest.raises(CatDomainError) as excinfo:
        detect_and_validate_document(path, "big.txlf", settings)
    assert excinfo.value.code is DiagnosticErrorCode.XML_PART_TOO_LARGE


@pytest.mark.parametrize(
    "payload",
    [
        b"",
        b"\xff\xfe\x00<\x00x\x00l\x00i\x00f\x00f\x00",
        b"PK\x03\x04binary-zip-payload",
        b"%PDF-1.7\nbinary-pdf-payload",
        b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1OLE2-legacy-binary",
    ],
    ids=["empty", "utf16", "zip", "pdf", "ole2"],
)
def test_txlf_rejects_non_utf8_text_payloads(tmp_path: Path, payload: bytes) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, "weird.txlf", payload)
    with pytest.raises(CatDomainError) as excinfo:
        detect_and_validate_document(path, "weird.txlf", settings)
    # Typed, explicit refusals: never an empty/binary payload silently accepted as text.
    assert excinfo.value.code in {
        DiagnosticErrorCode.UPLOAD_EMPTY_FILE,
        DiagnosticErrorCode.TEXT_ENCODING_INVALID,
        DiagnosticErrorCode.TXLF_MALFORMED,
        DiagnosticErrorCode.EXTENSION_SIGNATURE_MISMATCH,
        DiagnosticErrorCode.LEGACY_BINARY_DOC_UNSUPPORTED,
    }


def test_txlf_rejects_malformed_xml(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, "broken.txlf", basic_txlf()[:-40])
    with pytest.raises(CatDomainError) as excinfo:
        detect_and_validate_document(path, "broken.txlf", settings)
    assert excinfo.value.code is DiagnosticErrorCode.XML_MALFORMED


# ── dialect fail-closed ──────────────────────────────────────────────────


def test_txlf_plain_xliff_with_txlf_extension_is_refused(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, "plain.txlf", plain_xliff_txlf())
    with pytest.raises(CatDomainError) as excinfo:
        _parse(path, settings)
    error = excinfo.value
    assert error.code is DiagnosticErrorCode.TXLF_DIALECT_UNRECOGNIZED
    assert error.diagnostics["reason"] == "no_gs4tr_usage"


def test_txlf_unused_gs4tr_namespace_declaration_is_not_evidence(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, "unused.txlf", plain_xliff_txlf())
    with pytest.raises(CatDomainError) as excinfo:
        detect_and_validate_document(path, "unused.txlf", settings)
    assert excinfo.value.code is DiagnosticErrorCode.TXLF_DIALECT_UNRECOGNIZED


def test_txlf_memoq_document_with_txlf_extension_is_refused(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, "memoq.txlf", memoq_named_txlf())
    with pytest.raises(CatDomainError) as excinfo:
        _parse(path, settings)
    assert excinfo.value.code is DiagnosticErrorCode.TXLF_DIALECT_UNRECOGNIZED


def test_txlf_xliff20_document_with_txlf_extension_is_refused(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, "xliff2.txlf", xliff2_named_txlf())
    with pytest.raises(CatDomainError) as excinfo:
        _parse(path, settings)
    assert excinfo.value.code in {
        DiagnosticErrorCode.TXLF_DIALECT_UNRECOGNIZED,
        DiagnosticErrorCode.TXLF_UNSUPPORTED_VERSION,
    }


# ── structural fail-closed ───────────────────────────────────────────────


@pytest.mark.parametrize(
    ("factory", "expected"),
    [
        (duplicate_unit_id_txlf, DiagnosticErrorCode.TXLF_DUPLICATE_UNIT_ID),
        (missing_unit_id_txlf, DiagnosticErrorCode.TXLF_MISSING_UNIT_ID),
        (unbalanced_inline_txlf, DiagnosticErrorCode.TXLF_UNBALANCED_INLINE),
        (foreign_inline_txlf, DiagnosticErrorCode.TXLF_UNSUPPORTED_INLINE),
    ],
    ids=["duplicate-id", "missing-id", "unbalanced-inline", "foreign-inline"],
)
def test_txlf_structural_rejections_are_typed(tmp_path: Path, factory, expected) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, "bad.txlf", factory())
    with pytest.raises(CatDomainError) as excinfo:
        _parse(path, settings)
    error = excinfo.value
    assert error.code is expected
    assert error.message
    assert error.recovery_hint


def test_txlf_rejections_never_raise_builtin_exceptions(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    for index, factory in enumerate(
        [duplicate_unit_id_txlf, missing_unit_id_txlf, unbalanced_inline_txlf, foreign_inline_txlf]
    ):
        path = _write(tmp_path, f"case{index}.txlf", factory())
        with pytest.raises(CatDomainError):
            _parse(path, settings)


# ── configured limits ────────────────────────────────────────────────────


def test_txlf_trans_unit_limit_fails_closed(tmp_path: Path) -> None:
    settings = _settings(tmp_path, max_txlf_trans_units=5)
    path = _write(tmp_path, "many.txlf", many_units_txlf(12))
    with pytest.raises(CatDomainError) as excinfo:
        _parse(path, settings)
    assert excinfo.value.code is DiagnosticErrorCode.TXLF_LIMIT_EXCEEDED
    assert "trans-unit" in excinfo.value.message


def test_txlf_segment_limit_fails_closed(tmp_path: Path) -> None:
    settings = _settings(tmp_path, max_txlf_segments=1)
    path = _write(tmp_path, "segs.txlf", many_units_txlf(4))
    with pytest.raises(CatDomainError) as excinfo:
        _parse(path, settings)
    assert excinfo.value.code is DiagnosticErrorCode.TXLF_LIMIT_EXCEEDED


def test_txlf_group_depth_limit_fails_closed(tmp_path: Path) -> None:
    settings = _settings(tmp_path, max_txlf_group_depth=4)
    path = _write(tmp_path, "deep.txlf", deep_group_txlf(depth=12))
    with pytest.raises(CatDomainError) as excinfo:
        _parse(path, settings)
    assert excinfo.value.code is DiagnosticErrorCode.TXLF_LIMIT_EXCEEDED


# ── API boundary ─────────────────────────────────────────────────────────


def test_txlf_api_upload_rejections_are_typed_4xx(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "api.db")
    app = create_app(settings)
    cases = [
        ("plain.txlf", plain_xliff_txlf(), "TXLF_DIALECT_UNRECOGNIZED"),
        ("dupes.txlf", duplicate_unit_id_txlf(), "TXLF_DUPLICATE_UNIT_ID"),
        ("xxe.txlf", xxe_txlf(), "XML_ENTITY_OR_DTD_DISALLOWED"),
        ("inline.txlf", unbalanced_inline_txlf(), "TXLF_UNBALANCED_INLINE"),
        ("foreign.txlf", foreign_inline_txlf(), "TXLF_UNSUPPORTED_INLINE"),
        ("memoq.txlf", memoq_named_txlf(), "TXLF_DIALECT_UNRECOGNIZED"),
        ("package.txlf", b"PK\x03\x04zip", "TXLF_MALFORMED"),
    ]
    with TestClient(app) as client:
        project_id = _project(client, "TXLF Security")
        for name, payload, expected in cases:
            body = payload.encode("utf-8") if isinstance(payload, str) else payload
            res = client.post(
                f"/api/v1/projects/{project_id}/documents",
                files={"file": (name, body, TX_MEDIA)},
            )
            assert res.status_code == 400, (name, res.status_code, res.text)
            detail = res.json().get("detail", res.json())
            assert detail["error_code"] == expected, (name, detail)
            assert detail["stage"] in {"format_detect", "interchange_parse", "xml_parse"}
            assert detail["message"]
