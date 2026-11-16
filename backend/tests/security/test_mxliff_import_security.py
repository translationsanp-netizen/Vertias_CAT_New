"""MXLIFF import security suite — hardened XML boundary plus dialect fail-closed rules.

Phrase/Memsource bilingual files arrive from external language-service providers, so the import
path is treated as hostile input. This suite pins:

* the hardened XML boundary (no DTD/DOCTYPE, no entity expansion, no network access, a depth cap
  enforced *without* libxml2's ``huge_tree`` escape hatch, and a per-part size cap);
* encoding/container hygiene (UTF-8 only, no UTF-16, no binary or empty payloads, no zipped
  package);
* dialect fail-closed rules — a ``.mxliff`` file without Phrase namespace usage is refused rather
  than guessed into the generic XLIFF filter, a memoQ MQXLIFF renamed ``.mxliff`` is named as
  such, and a Phrase file renamed ``.mqxliff``/``.sdlxliff`` never becomes a memoQ/Studio document;
* structural rejection of anything that would make segment identity or reconstruction ambiguous
  (duplicate/missing unit ids, ``<seg-source>``/``<mrk>``, nested trans-units, foreign-namespace
  elements, XLIFF inline elements inside a segment, crossed/unpaired/duplicated mark tokens);
* the configured unit / segment / group-depth limits, and API-level behaviour (typed 4xx, never a
  500).

Every case must fail closed with an explicit diagnostic code; nothing is silently down-converted,
dropped or normalised. All fixtures are synthetic (``tests/fixtures/mxliff_factory.py``).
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
from tests.fixtures.mqxliff_factory import basic_mqxliff
from tests.fixtures.mxliff_factory import (
    basic_mxliff,
    crossed_marks_mxliff,
    deep_groups_mxliff,
    deep_xml_mxliff,
    duplicate_unit_id_mxliff,
    foreign_namespace_element_mxliff,
    generic_xliff_without_mx_markers,
    inline_element_in_source_mxliff,
    memoq_renamed_mxliff,
    missing_source_mxliff,
    missing_unit_id_mxliff,
    mrk_unit_mxliff,
    multiple_source_mxliff,
    multiple_target_mxliff,
    nested_trans_unit_mxliff,
    not_xliff_root_mxliff,
    over_limit_units_mxliff,
    phrase_renamed_mqxliff,
    plain_xliff_renamed_mxliff,
    repeated_open_mark_mxliff,
    seg_source_mxliff,
    stray_close_mark_mxliff,
    unclosed_pair_mxliff,
    unsupported_version_mxliff,
    unused_mx_namespace_mxliff,
    wrong_namespace_mxliff,
    xxe_mxliff,
)
from tests.fixtures.sdlxliff_factory import basic_sdlxliff
from tests.fixtures.xliff_factory import basic_xliff

MX_MEDIA = "application/x-mxliff+xml"


def _settings(tmp_path: Path, name: str = "mx_sec.db", **overrides: object) -> Settings:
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


def _parse(path: Path, settings: Settings, name: str | None = None):
    return parse_document_package(
        path,
        name or path.name,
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


def test_mxliff_valid_detection_inventory(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    detected = detect_and_validate_document(
        _write(tmp_path, "basic.mxliff", basic_mxliff()), "basic.mxliff", settings
    )
    assert detected.detected_format == "mxliff"
    assert detected.filter_id == "mxliff-phrase-v1"
    assert detected.media_type.startswith(MX_MEDIA)
    assert detected.canonical_extension == ".mxliff"
    assert detected.entry_names == ["basic.mxliff"]
    assert detected.part_inventory[0]["translatable"] is True
    evidence = detected.package_warnings[0]["evidence"]
    assert any(item.startswith("element:") for item in evidence)
    assert any(item == "attribute:xliff/@version" for item in evidence)


def test_mxliff_rejects_doctype_and_external_entities(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, "xxe.mxliff", xxe_mxliff())
    with pytest.raises(CatDomainError) as excinfo:
        detect_and_validate_document(path, "xxe.mxliff", settings)
    assert excinfo.value.code is DiagnosticErrorCode.XML_ENTITY_OR_DTD_DISALLOWED

    with pytest.raises(CatDomainError) as parse_excinfo:
        _parse(path, settings)
    assert parse_excinfo.value.code is DiagnosticErrorCode.XML_ENTITY_OR_DTD_DISALLOWED


def test_mxliff_rejects_excessive_nesting_without_huge_tree(tmp_path: Path) -> None:
    # The fixture stays far below libxml2's own 256-level limit, so the platform depth guard is
    # what fires; `huge_tree` is deliberately never enabled for vendor documents.
    settings = _settings(tmp_path, max_xml_depth=16)
    path = _write(tmp_path, "deep.mxliff", deep_xml_mxliff())
    with pytest.raises(CatDomainError) as excinfo:
        detect_and_validate_document(path, "deep.mxliff", settings)
    assert excinfo.value.code is DiagnosticErrorCode.XML_DEPTH_EXCEEDED


def test_mxliff_rejects_oversized_document(tmp_path: Path) -> None:
    settings = _settings(tmp_path, max_single_xml_bytes=2_000)
    path = _write(tmp_path, "big.mxliff", basic_mxliff())
    with pytest.raises(CatDomainError) as excinfo:
        detect_and_validate_document(path, "big.mxliff", settings)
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
def test_mxliff_rejects_non_utf8_text_payloads(tmp_path: Path, payload: bytes) -> None:
    settings = _settings(tmp_path, "encoding.db")
    path = _write(tmp_path, "weird.mxliff", payload)
    with pytest.raises(CatDomainError) as excinfo:
        detect_and_validate_document(path, "weird.mxliff", settings)
    assert excinfo.value.code is not None
    assert 400 <= excinfo.value.http_status < 500


def test_mxliff_zip_package_is_named_explicitly(tmp_path: Path) -> None:
    """A genuine MXLIFF is a single plain-XML file; an archive is refused as a package."""
    settings = _settings(tmp_path, "package.db")
    path = _write(tmp_path, "package.mxliff", b"PK\x03\x04synthetic-zip")
    with pytest.raises(CatDomainError) as excinfo:
        detect_and_validate_document(path, "package.mxliff", settings)
    assert excinfo.value.code is DiagnosticErrorCode.MXLIFF_PACKAGE_UNSUPPORTED
    assert excinfo.value.diagnostics["vendor_dialect"] == "mxliff_package"
    assert "Bilingual MXLIFF" in (excinfo.value.recovery_hint or "")


def test_mxliff_rejects_malformed_xml(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, "broken.mxliff", basic_mxliff()[:900])
    with pytest.raises(CatDomainError) as excinfo:
        detect_and_validate_document(path, "broken.mxliff", settings)
    assert excinfo.value.code is DiagnosticErrorCode.XML_MALFORMED


# ── dialect confusion ────────────────────────────────────────────────────


def test_mxliff_generic_xliff_with_mxliff_extension_is_refused(tmp_path: Path) -> None:
    """A generic XLIFF 1.2 document renamed `.mxliff` would otherwise inherit invented Phrase
    confirmation/lock semantics, so it fails closed."""
    settings = _settings(tmp_path)
    path = _write(tmp_path, "plain.mxliff", plain_xliff_renamed_mxliff())
    with pytest.raises(CatDomainError) as excinfo:
        detect_and_validate_document(path, "plain.mxliff", settings)
    assert excinfo.value.code is DiagnosticErrorCode.MXLIFF_DIALECT_UNRECOGNIZED
    diagnostics = excinfo.value.diagnostics or {}
    assert diagnostics["reason"] == "no_mx_namespace_evidence"
    assert diagnostics["mx_namespace_declared_without_usage"] is False

    generic = _write(tmp_path, "generic.mxliff", generic_xliff_without_mx_markers())
    with pytest.raises(CatDomainError) as generic_excinfo:
        detect_and_validate_document(generic, "generic.mxliff", settings)
    assert generic_excinfo.value.code is DiagnosticErrorCode.MXLIFF_DIALECT_UNRECOGNIZED


def test_mxliff_unused_namespace_declaration_is_not_evidence(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, "declared.mxliff", unused_mx_namespace_mxliff())
    with pytest.raises(CatDomainError) as excinfo:
        detect_and_validate_document(path, "declared.mxliff", settings)
    assert excinfo.value.code is DiagnosticErrorCode.MXLIFF_DIALECT_UNRECOGNIZED
    assert (excinfo.value.diagnostics or {})[
        "mx_namespace_declared_without_usage"
    ] is True


def test_mxliff_memoq_document_with_mxliff_extension_is_refused(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "memoq.db")
    path = _write(tmp_path, "memo.mxliff", memoq_renamed_mxliff())
    with pytest.raises(CatDomainError) as excinfo:
        detect_and_validate_document(path, "memo.mxliff", settings)
    assert excinfo.value.code is DiagnosticErrorCode.MXLIFF_DIALECT_UNRECOGNIZED
    assert (excinfo.value.diagnostics or {})["reason"] == "memoq_dialect_detected"
    assert ".mqxliff" in (excinfo.value.recovery_hint or "")


def test_mxliff_memoq_containers_keep_their_own_rejection(tmp_path: Path) -> None:
    """`.mqxlz` remains a memoQ package rejection (unchanged behaviour)."""
    settings = _settings(tmp_path, "mqxlz.db")
    path = _write(tmp_path, "memo.mqxlz", b"PK\x03\x04mqxlz-package")
    with pytest.raises(CatDomainError) as excinfo:
        detect_and_validate_document(path, "memo.mqxlz", settings)
    assert excinfo.value.code is DiagnosticErrorCode.MQXLIFF_PACKAGE_UNSUPPORTED
    assert excinfo.value.diagnostics["vendor_dialect"] == "mqxliff_package"


def test_mxliff_bare_xliff_named_mxliff_is_typed_not_a_vendor_container(
    tmp_path: Path,
) -> None:
    """A bare `<xliff/>` is not Phrase MXLIFF. It used to be rejected as an unsupported vendor
    *container*; now the Phrase dialect is supported, so it fails as the malformed/non-XLIFF
    document it actually is."""
    settings = _settings(tmp_path, "bare.db")
    path = _write(tmp_path, "bare.mxliff", b"<?xml version='1.0'?><xliff/>")
    with pytest.raises(CatDomainError) as excinfo:
        detect_and_validate_document(path, "bare.mxliff", settings)
    # A root without the OASIS namespace is not XLIFF 1.2 at all — the same diagnosis the
    # generic XLIFF filter gives, never a "different vendor" container message.
    assert excinfo.value.code is DiagnosticErrorCode.XLIFF_NAMESPACE_MISMATCH
    assert "different vendor dialect" not in (excinfo.value.message or "")
    assert "namespace" in excinfo.value.message

    # The same payload under the memoQ extension is no longer a phrase-mxliff package rejection
    # either: it is a namespaceless document.
    memo_path = _write(tmp_path, "bare.mqxliff", b"<?xml version='1.0'?><xliff/>")
    with pytest.raises(CatDomainError) as memo_excinfo:
        detect_and_validate_document(memo_path, "bare.mqxliff", settings)
    assert memo_excinfo.value.code is DiagnosticErrorCode.XLIFF_NAMESPACE_MISMATCH


def test_mxliff_named_sdlxliff_never_becomes_a_studio_file(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, "phrase.sdlxliff", basic_mxliff())
    with pytest.raises(CatDomainError) as excinfo:
        detect_and_validate_document(path, "phrase.sdlxliff", settings)
    assert excinfo.value.code is DiagnosticErrorCode.SDLXLIFF_DIALECT_UNRECOGNIZED


def test_mxliff_dialect_markers_in_xlf_extension_route_to_the_phrase_filter(
    tmp_path: Path,
) -> None:
    settings = _settings(tmp_path)
    detected = detect_and_validate_document(
        _write(tmp_path, "renamed.xlf", basic_mxliff()), "renamed.xlf", settings
    )
    assert detected.detected_format == "mxliff"
    assert detected.filter_id == "mxliff-phrase-v1"

    # ...while a plain XLIFF, an SDLXLIFF and a memoQ file keep their existing routing.
    assert (
        detect_and_validate_document(
            _write(tmp_path, "plain.xlf", basic_xliff()), "plain.xlf", settings
        ).detected_format
        == "xliff"
    )
    assert (
        detect_and_validate_document(
            _write(tmp_path, "studio.sdlxliff", basic_sdlxliff()), "studio.sdlxliff", settings
        ).detected_format
        == "sdlxliff"
    )
    assert (
        detect_and_validate_document(
            _write(tmp_path, "memo.xlf", basic_mqxliff()), "memo.xlf", settings
        ).detected_format
        == "mqxliff"
    )


def test_mxliff_wrong_root_namespace_or_version_fails_closed(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "root.db")
    with pytest.raises(CatDomainError) as ns_excinfo:
        detect_and_validate_document(
            _write(tmp_path, "wrongns.mxliff", wrong_namespace_mxliff()),
            "wrongns.mxliff",
            settings,
        )
    assert ns_excinfo.value.code is DiagnosticErrorCode.XLIFF_NAMESPACE_MISMATCH

    with pytest.raises(CatDomainError) as version_excinfo:
        detect_and_validate_document(
            _write(tmp_path, "v20.mxliff", unsupported_version_mxliff()),
            "v20.mxliff",
            settings,
        )
    assert version_excinfo.value.code is DiagnosticErrorCode.MXLIFF_UNSUPPORTED_VERSION

    with pytest.raises(CatDomainError) as root_excinfo:
        detect_and_validate_document(
            _write(tmp_path, "notxliff.mxliff", not_xliff_root_mxliff()),
            "notxliff.mxliff",
            settings,
        )
    assert root_excinfo.value.code is DiagnosticErrorCode.EXTENSION_SIGNATURE_MISMATCH


# ── structural rejection ─────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("payload_factory", "expected"),
    [
        (duplicate_unit_id_mxliff, DiagnosticErrorCode.MXLIFF_DUPLICATE_UNIT_ID),
        (missing_unit_id_mxliff, DiagnosticErrorCode.MXLIFF_MISSING_UNIT_ID),
        (missing_source_mxliff, DiagnosticErrorCode.MXLIFF_MALFORMED),
        (multiple_source_mxliff, DiagnosticErrorCode.MXLIFF_MALFORMED),
        (multiple_target_mxliff, DiagnosticErrorCode.MXLIFF_MALFORMED),
        (seg_source_mxliff, DiagnosticErrorCode.MXLIFF_UNSUPPORTED_STRUCTURE),
        (mrk_unit_mxliff, DiagnosticErrorCode.MXLIFF_UNSUPPORTED_STRUCTURE),
        (nested_trans_unit_mxliff, DiagnosticErrorCode.MXLIFF_UNSUPPORTED_STRUCTURE),
        (foreign_namespace_element_mxliff, DiagnosticErrorCode.MXLIFF_UNSUPPORTED_STRUCTURE),
        (inline_element_in_source_mxliff, DiagnosticErrorCode.MXLIFF_UNSUPPORTED_INLINE),
        (crossed_marks_mxliff, DiagnosticErrorCode.MXLIFF_MALFORMED),
        (stray_close_mark_mxliff, DiagnosticErrorCode.MXLIFF_MALFORMED),
        (unclosed_pair_mxliff, DiagnosticErrorCode.MXLIFF_MALFORMED),
        (repeated_open_mark_mxliff, DiagnosticErrorCode.MXLIFF_MALFORMED),
    ],
)
def test_mxliff_structural_rejections_are_typed(
    tmp_path: Path, payload_factory, expected: DiagnosticErrorCode
) -> None:
    settings = _settings(tmp_path, "structure.db")
    path = _write(tmp_path, "bad.mxliff", payload_factory())
    with pytest.raises(CatDomainError) as excinfo:
        _parse(path, settings)
    assert excinfo.value.code is expected, excinfo.value.message
    assert 400 <= excinfo.value.http_status < 500
    assert excinfo.value.recovery_hint
    assert isinstance(excinfo.value.diagnostics, dict)


def test_mxliff_inline_element_rejection_explains_the_token_model(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "inline.db")
    path = _write(tmp_path, "inline_elem.mxliff", inline_element_in_source_mxliff())
    with pytest.raises(CatDomainError) as excinfo:
        _parse(path, settings)
    assert excinfo.value.code is DiagnosticErrorCode.MXLIFF_UNSUPPORTED_INLINE
    assert "text tokens" in excinfo.value.message
    assert excinfo.value.diagnostics["child_elements"] == ["g"]


def test_mxliff_limits_fail_closed(tmp_path: Path) -> None:
    unit_limited = _settings(tmp_path, "units.db", max_mxliff_trans_units=1)
    with pytest.raises(CatDomainError) as unit_excinfo:
        _parse(
            _write(tmp_path, "two_units.mxliff", over_limit_units_mxliff(2)),
            unit_limited,
        )
    assert unit_excinfo.value.code is DiagnosticErrorCode.MXLIFF_LIMIT_EXCEEDED

    segment_limited = _settings(tmp_path, "segs.db", max_mxliff_segments=0)
    with pytest.raises(CatDomainError) as seg_excinfo:
        _parse(
            _write(tmp_path, "one_seg.mxliff", over_limit_units_mxliff(1)),
            segment_limited,
        )
    assert seg_excinfo.value.code is DiagnosticErrorCode.MXLIFF_LIMIT_EXCEEDED

    group_limited = _settings(tmp_path, "groups.db", max_mxliff_group_depth=4)
    with pytest.raises(CatDomainError) as group_excinfo:
        _parse(
            _write(tmp_path, "deep_groups.mxliff", deep_groups_mxliff(8)),
            group_limited,
        )
    assert group_excinfo.value.code is DiagnosticErrorCode.MXLIFF_LIMIT_EXCEEDED
    assert group_excinfo.value.diagnostics["max_mxliff_group_depth"] == 4


def test_mxliff_malformed_documents_never_raise_builtin_exceptions(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "builtin.db")
    variants = {
        "duplicate.mxliff": duplicate_unit_id_mxliff()[:1200],
        "crossed.mxliff": crossed_marks_mxliff().replace("</trans-unit>", ""),
        "truncated.mxliff": basic_mxliff()[:700],
        "no_body.mxliff": basic_mxliff()
        .replace("<body>", "<bod>")
        .replace("</body>", "</bod>"),
    }
    for name, payload in variants.items():
        path = _write(tmp_path, name, payload)
        # Full pipeline (detect → parse): malformed structure must surface as a CatDomainError
        # with a diagnostic, never as a ValueError/IndexError/lxml exception.
        with pytest.raises(CatDomainError) as excinfo:
            _parse(path, settings, name)
        assert 400 <= excinfo.value.http_status < 500
        assert excinfo.value.code is not None


# ── API surface ──────────────────────────────────────────────────────────


def test_mxliff_api_upload_rejections_are_typed_4xx(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "api.db")
    app = create_app(settings)
    cases = [
        ("plain.mxliff", plain_xliff_renamed_mxliff(), "MXLIFF_DIALECT_UNRECOGNIZED"),
        ("dupes.mxliff", duplicate_unit_id_mxliff(), "MXLIFF_DUPLICATE_UNIT_ID"),
        ("xxe.mxliff", xxe_mxliff(), "XML_ENTITY_OR_DTD_DISALLOWED"),
        ("marks.mxliff", crossed_marks_mxliff(), "MXLIFF_MALFORMED"),
        ("inline.mxliff", inline_element_in_source_mxliff(), "MXLIFF_UNSUPPORTED_INLINE"),
        ("memoq.mxliff", memoq_renamed_mxliff(), "MXLIFF_DIALECT_UNRECOGNIZED"),
        ("package.mxliff", b"PK\x03\x04zip", "MXLIFF_PACKAGE_UNSUPPORTED"),
    ]
    with TestClient(app) as client:
        project_id = _project(client, "MXLIFF Security")
        for name, payload, expected in cases:
            body = payload.encode("utf-8") if isinstance(payload, str) else payload
            res = client.post(
                f"/api/v1/projects/{project_id}/documents",
                files={"file": (name, body, MX_MEDIA)},
            )
            assert res.status_code == 400, (name, res.status_code, res.text)
            detail = res.json().get("detail", res.json())
            assert detail["error_code"] == expected, (name, detail)
            assert detail["stage"] in {"format_detect", "interchange_parse", "xml_parse"}
            assert detail["message"]


def test_mxliff_phrase_document_renamed_mqxliff_is_explained_via_api(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "renamed.db")
    app = create_app(settings)
    with TestClient(app) as client:
        project_id = _project(client, "MXLIFF Renamed")
        res = client.post(
            f"/api/v1/projects/{project_id}/documents",
            files={
                "file": (
                    "phrase.mqxliff",
                    phrase_renamed_mqxliff().encode(),
                    "application/x-mqxliff+xml",
                )
            },
        )
        assert res.status_code == 400, res.text
        detail = res.json().get("detail", res.json())
        assert detail["error_code"] == "MXLIFF_DIALECT_UNRECOGNIZED"
        assert ".mxliff" in (detail.get("recovery_hint") or "")
