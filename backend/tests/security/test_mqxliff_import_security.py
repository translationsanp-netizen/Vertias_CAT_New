"""MQXLIFF import security suite — hardened XML boundary plus dialect fail-closed rules.

memoQ bilingual files arrive from external language-service providers, so the import path is
treated as hostile input. This suite pins:

* the hardened XML boundary (no DTD/DOCTYPE, no entity expansion, no network access, a depth
  cap enforced *without* libxml2's ``huge_tree`` escape hatch, and a per-part size cap);
* encoding/container hygiene (UTF-8 only, no UTF-16, no binary or empty payloads);
* dialect fail-closed rules — a ``.mqxliff`` file without memoQ namespace usage is refused
  rather than being guessed into the generic XLIFF filter, the ``.mqxlz`` vendor package is
  refused with its own diagnostic, and a memoQ/Phrase file renamed with the other vendor's
  extension (``.mxliff``/``.mqxliff``/``.sdlxliff``) never becomes that vendor's document;
* structural rejection of anything that would make segment identity or reconstruction
  ambiguous (duplicate/missing unit ids, ``<seg-source>``/``<mrk mtype="seg">``, nested
  trans-units, foreign-namespace elements, memoQ payload in prose, unsupported inline codes,
  unbalanced/crossed/mismatched inline pairs);
* the configured unit and segment limits, and API-level behaviour (typed 4xx, never a 500).

Every case must fail closed with an explicit diagnostic code; nothing is silently
down-converted, dropped or normalised. All fixtures are synthetic
(``tests/fixtures/mqxliff_factory.py``).
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode
from app.filters.detector import detect_and_validate_document
from app.filters.registry import parse_document_package
from app.main import create_app
from tests.fixtures.mqxliff_factory import (
    basic_mqxliff,
    crossed_pair_mqxliff,
    deep_xml_mqxliff,
    duplicate_unit_id_mqxliff,
    empty_unit_mqxliff,
    foreign_namespace_element_mqxliff,
    generic_xliff_without_mq_markers,
    mismatched_pair_ids_mqxliff,
    missing_source_mqxliff,
    missing_unit_id_mqxliff,
    mq_payload_inside_segment_mqxliff,
    multiple_source_mqxliff,
    multiple_target_mqxliff,
    nested_seg_mark_mqxliff,
    nested_trans_unit_mqxliff,
    plain_xliff_renamed_mqxliff,
    seg_source_mqxliff,
    unbalanced_inline_mqxliff,
    unknown_status_mqxliff,
    unsupported_inline_mqxliff,
    unsupported_version_mqxliff,
    unused_mq_namespace_mqxliff,
    wrong_namespace_mqxliff,
    xxe_mqxliff,
)
from tests.fixtures.sdlxliff_factory import basic_sdlxliff
from tests.fixtures.xliff_factory import basic_xliff

MQ_MEDIA = "application/x-mqxliff+xml"


def _settings(tmp_path: Path, name: str = "mq_sec.db", **overrides: object) -> Settings:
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


def test_mqxliff_valid_detection_inventory(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    detected = detect_and_validate_document(
        _write(tmp_path, "basic.mqxliff", basic_mqxliff()), "basic.mqxliff", settings
    )
    assert detected.detected_format == "mqxliff"
    assert detected.filter_id == "mqxliff-memoq-v1"
    assert detected.media_type.startswith(MQ_MEDIA)
    assert detected.canonical_extension == ".mqxliff"
    assert detected.entry_names == ["basic.mqxliff"]
    assert detected.part_inventory[0]["translatable"] is True
    evidence = detected.package_warnings[0]["evidence"]
    assert any(item.startswith("element:docinformation") for item in evidence)
    assert any(item.startswith("attribute:file/@id") for item in evidence)


def test_mqxliff_rejects_doctype_and_external_entities(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, "xxe.mqxliff", xxe_mqxliff())
    with pytest.raises(CatDomainError) as excinfo:
        detect_and_validate_document(path, "xxe.mqxliff", settings)
    assert excinfo.value.code is DiagnosticErrorCode.XML_ENTITY_OR_DTD_DISALLOWED

    with pytest.raises(CatDomainError) as parse_excinfo:
        _parse(path, settings)
    assert parse_excinfo.value.code is DiagnosticErrorCode.XML_ENTITY_OR_DTD_DISALLOWED


def test_mqxliff_rejects_excessive_nesting_without_huge_tree(tmp_path: Path) -> None:
    # The fixture stays far below libxml2's own 256-level limit, so the platform depth guard
    # is what fires; `huge_tree` is deliberately never enabled for vendor documents.
    settings = _settings(tmp_path, max_xml_depth=16)
    path = _write(tmp_path, "deep.mqxliff", deep_xml_mqxliff())
    with pytest.raises(CatDomainError) as excinfo:
        detect_and_validate_document(path, "deep.mqxliff", settings)
    assert excinfo.value.code is DiagnosticErrorCode.XML_DEPTH_EXCEEDED


def test_mqxliff_rejects_oversized_document(tmp_path: Path) -> None:
    settings = _settings(tmp_path, max_single_xml_bytes=2_000)
    path = _write(tmp_path, "big.mqxliff", basic_mqxliff())
    with pytest.raises(CatDomainError) as excinfo:
        detect_and_validate_document(path, "big.mqxliff", settings)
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
def test_mqxliff_rejects_non_utf8_text_payloads(tmp_path: Path, payload: bytes) -> None:
    settings = _settings(tmp_path, "encoding.db")
    path = _write(tmp_path, "weird.mqxliff", payload)
    with pytest.raises(CatDomainError) as excinfo:
        detect_and_validate_document(path, "weird.mqxliff", settings)
    assert excinfo.value.code is not None
    assert 400 <= excinfo.value.http_status < 500


def test_mqxliff_rejects_malformed_xml(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, "broken.mqxliff", basic_mqxliff()[:900])
    with pytest.raises(CatDomainError) as excinfo:
        detect_and_validate_document(path, "broken.mqxliff", settings)
    assert excinfo.value.code is DiagnosticErrorCode.XML_MALFORMED


# ── dialect confusion ────────────────────────────────────────────────────


def test_mqxliff_plain_xliff_with_mqxliff_extension_is_refused(tmp_path: Path) -> None:
    """memoQ's own "plain XLIFF for other tools" export keeps the extension but no memoQ
    namespace usage: importing it as MQXLIFF would invent state semantics, so it fails closed.
    """
    settings = _settings(tmp_path)
    path = _write(tmp_path, "plain.mqxliff", plain_xliff_renamed_mqxliff())
    with pytest.raises(CatDomainError) as excinfo:
        detect_and_validate_document(path, "plain.mqxliff", settings)
    assert excinfo.value.code is DiagnosticErrorCode.MQXLIFF_DIALECT_UNRECOGNIZED
    diagnostics = excinfo.value.diagnostics or {}
    assert diagnostics["reason"] == "no_mq_namespace_evidence"
    assert diagnostics["mq_namespace_declared_without_usage"] is False


def test_mqxliff_unused_namespace_declaration_is_not_evidence(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(
        tmp_path, "declared.mqxliff", unused_mq_namespace_mqxliff()
    )
    with pytest.raises(CatDomainError) as excinfo:
        detect_and_validate_document(path, "declared.mqxliff", settings)
    assert excinfo.value.code is DiagnosticErrorCode.MQXLIFF_DIALECT_UNRECOGNIZED
    assert (excinfo.value.diagnostics or {})[
        "mq_namespace_declared_without_usage"
    ] is True


def test_mqxliff_package_container_is_refused_with_precise_diagnostics(
    tmp_path: Path,
) -> None:
    settings = _settings(tmp_path, "vendor.db")
    path = _write(tmp_path, "memo.mqxlz", b"PK\x03\x04mqxlz-package")
    with pytest.raises(CatDomainError) as excinfo:
        detect_and_validate_document(path, "memo.mqxlz", settings)
    assert excinfo.value.code is DiagnosticErrorCode.MQXLIFF_PACKAGE_UNSUPPORTED
    diagnostics = excinfo.value.diagnostics or {}
    assert diagnostics["vendor_dialect"] == "mqxliff_package"
    assert excinfo.value.recovery_hint


def test_mqxliff_phrase_mxliff_extension_is_now_a_supported_dialect(tmp_path: Path) -> None:
    """Phrase/Memsource MXLIFF is supported by its own filter, so a memoQ document saved as
    `.mxliff` is a *dialect confusion* (typed, with a rename hint), not an unsupported vendor
    container. A bare `<xliff/>` under the same extension is a non-XLIFF document."""
    settings = _settings(tmp_path, "vendor_phrase.db")

    memoq_as_mxliff = _write(tmp_path, "memo.mxliff", basic_mqxliff())
    with pytest.raises(CatDomainError) as excinfo:
        detect_and_validate_document(memoq_as_mxliff, "memo.mxliff", settings)
    assert excinfo.value.code is DiagnosticErrorCode.MXLIFF_DIALECT_UNRECOGNIZED
    assert (excinfo.value.diagnostics or {})["reason"] == "memoq_dialect_detected"
    assert ".mqxliff" in (excinfo.value.recovery_hint or "")

    bare = _write(tmp_path, "bare.mxliff", b"<?xml version='1.0'?><xliff/>")
    with pytest.raises(CatDomainError) as bare_excinfo:
        detect_and_validate_document(bare, "bare.mxliff", settings)
    assert bare_excinfo.value.code is DiagnosticErrorCode.XLIFF_NAMESPACE_MISMATCH


def test_mqxliff_named_sdlxliff_never_becomes_a_studio_file(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, "memo.sdlxliff", basic_mqxliff())
    with pytest.raises(CatDomainError) as excinfo:
        detect_and_validate_document(path, "memo.sdlxliff", settings)
    assert excinfo.value.code is DiagnosticErrorCode.SDLXLIFF_DIALECT_UNRECOGNIZED


def test_mqxliff_dialect_markers_in_xlf_extension_route_to_the_memoq_filter(
    tmp_path: Path,
) -> None:
    settings = _settings(tmp_path)
    detected = detect_and_validate_document(
        _write(tmp_path, "renamed.xlf", basic_mqxliff()), "renamed.xlf", settings
    )
    assert detected.detected_format == "mqxliff"
    assert detected.filter_id == "mqxliff-memoq-v1"

    # ...while a plain XLIFF and an SDLXLIFF keep their existing routing.
    plain = detect_and_validate_document(
        _write(tmp_path, "plain.xlf", basic_xliff()), "plain.xlf", settings
    )
    assert plain.detected_format == "xliff"
    studio = detect_and_validate_document(
        _write(tmp_path, "studio.sdlxliff", basic_sdlxliff()), "studio.sdlxliff", settings
    )
    assert studio.detected_format == "sdlxliff"

    # A generic XLIFF document (no memoQ markers at all) keeps the generic filter even when
    # it is uploaded with the memoQ extension.
    with pytest.raises(CatDomainError) as generic_excinfo:
        detect_and_validate_document(
            _write(tmp_path, "generic.mqxliff", generic_xliff_without_mq_markers()),
            "generic.mqxliff",
            settings,
        )
    assert generic_excinfo.value.code is DiagnosticErrorCode.MQXLIFF_DIALECT_UNRECOGNIZED


def test_mqxliff_wrong_root_namespace_or_version_fails_closed(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "root.db")
    with pytest.raises(CatDomainError) as ns_excinfo:
        detect_and_validate_document(
            _write(tmp_path, "wrongns.mqxliff", wrong_namespace_mqxliff()),
            "wrongns.mqxliff",
            settings,
        )
    assert ns_excinfo.value.code is DiagnosticErrorCode.XLIFF_NAMESPACE_MISMATCH

    with pytest.raises(CatDomainError) as version_excinfo:
        detect_and_validate_document(
            _write(tmp_path, "v20.mqxliff", unsupported_version_mqxliff()),
            "v20.mqxliff",
            settings,
        )
    assert version_excinfo.value.code is DiagnosticErrorCode.MQXLIFF_UNSUPPORTED_VERSION


# ── structural rejection ─────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("payload_factory", "expected"),
    [
        (duplicate_unit_id_mqxliff, DiagnosticErrorCode.MQXLIFF_DUPLICATE_UNIT_ID),
        (missing_unit_id_mqxliff, DiagnosticErrorCode.MQXLIFF_MISSING_UNIT_ID),
        (missing_source_mqxliff, DiagnosticErrorCode.MQXLIFF_MALFORMED),
        (multiple_source_mqxliff, DiagnosticErrorCode.MQXLIFF_MALFORMED),
        (multiple_target_mqxliff, DiagnosticErrorCode.MQXLIFF_MALFORMED),
        (seg_source_mqxliff, DiagnosticErrorCode.MQXLIFF_UNSUPPORTED_STRUCTURE),
        (nested_seg_mark_mqxliff, DiagnosticErrorCode.MQXLIFF_UNSUPPORTED_STRUCTURE),
        (nested_trans_unit_mqxliff, DiagnosticErrorCode.MQXLIFF_UNSUPPORTED_STRUCTURE),
        (foreign_namespace_element_mqxliff, DiagnosticErrorCode.MQXLIFF_UNSUPPORTED_STRUCTURE),
        (mq_payload_inside_segment_mqxliff, DiagnosticErrorCode.MQXLIFF_UNSUPPORTED_INLINE),
        (unsupported_inline_mqxliff, DiagnosticErrorCode.MQXLIFF_UNSUPPORTED_INLINE),
        (unbalanced_inline_mqxliff, DiagnosticErrorCode.MQXLIFF_MALFORMED),
        (crossed_pair_mqxliff, DiagnosticErrorCode.MQXLIFF_MALFORMED),
        (mismatched_pair_ids_mqxliff, DiagnosticErrorCode.MQXLIFF_MALFORMED),
    ],
)
def test_mqxliff_structural_rejections_are_typed(
    tmp_path: Path, payload_factory, expected: DiagnosticErrorCode
) -> None:
    settings = _settings(tmp_path, "structure.db")
    path = _write(tmp_path, "bad.mqxliff", payload_factory())
    with pytest.raises(CatDomainError) as excinfo:
        _parse(path, settings)
    assert excinfo.value.code is expected, excinfo.value.message
    assert 400 <= excinfo.value.http_status < 500
    assert excinfo.value.recovery_hint
    assert isinstance(excinfo.value.diagnostics, dict)


def test_mqxliff_limits_fail_closed(tmp_path: Path) -> None:
    unit_limited = _settings(tmp_path, "units.db", max_mqxliff_trans_units=1)
    with pytest.raises(CatDomainError) as unit_excinfo:
        _parse(
            _write(tmp_path, "two_units.mqxliff", basic_mqxliff() + ""),
            unit_limited,
            "two_units.mqxliff",
        )
    assert unit_excinfo.value.code is DiagnosticErrorCode.MQXLIFF_LIMIT_EXCEEDED

    segment_limited = _settings(tmp_path, "segs.db", max_mqxliff_segments=0)
    with pytest.raises(CatDomainError) as seg_excinfo:
        _parse(
            _write(tmp_path, "one_seg.mqxliff", basic_mqxliff()),
            segment_limited,
            "one_seg.mqxliff",
        )
    assert seg_excinfo.value.code is DiagnosticErrorCode.MQXLIFF_LIMIT_EXCEEDED


def test_mqxliff_malformed_documents_never_raise_builtin_exceptions(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "builtin.db")
    variants = {
        "duplicate.mqxliff": duplicate_unit_id_mqxliff()[:1200],
        "crossed.mqxliff": crossed_pair_mqxliff().replace("</trans-unit>", ""),
        "truncated.mqxliff": basic_mqxliff()[:700],
        "no_body.mqxliff": basic_mqxliff().replace("<body>", "<bod>").replace("</body>", "</bod>"),
    }
    for name, payload in variants.items():
        path = _write(tmp_path, name, payload)
        # Full pipeline (detect → parse): malformed structure must surface as a CatDomainError
        # with a diagnostic, never as a ValueError/IndexError/lxml exception.
        with pytest.raises(CatDomainError) as excinfo:
            _parse(path, settings, name)
        assert 400 <= excinfo.value.http_status < 500
        assert excinfo.value.code is not None


# ── export-side fail-closed rules ────────────────────────────────────────


def test_mqxliff_unknown_state_is_never_rewritten_at_export(tmp_path: Path) -> None:
    """An out-of-domain memoQ status must block a rewrite instead of being normalised."""
    from app.filters.base import NodeExportInput

    settings = _settings(tmp_path, "unknown.db")
    path = _write(tmp_path, "unknown.mqxliff", unknown_status_mqxliff("Rejected"))
    result = _parse(path, settings)
    nodes = []
    for node in result.nodes:
        if not node.translatable or not node.segments:
            continue
        segments = [
            (segment.ordinal_in_node, 1, segment.source_text, "Riscritto.")
            for segment in node.segments
        ]
        nodes.append(
            NodeExportInput(
                node_id=str(node.order_index),
                part_name=node.part_name,
                structural_path=node.structural_path,
                locator_json=node.locator_json,
                segments=segments,
                statuses=["translated"] * len(segments),
            )
        )
    from app.filters.registry import reconstruct_document_package

    with pytest.raises(CatDomainError) as excinfo:
        reconstruct_document_package(
            path,
            nodes,
            detected_format="mqxliff",
            filename="unknown.mqxliff",
            target_locale="it-IT",
            settings=settings,
        )
    assert excinfo.value.code is DiagnosticErrorCode.MQXLIFF_UNKNOWN_STATE
    assert (excinfo.value.diagnostics or {})["mq_status"] == "Rejected"


# ── API surface ──────────────────────────────────────────────────────────


def test_mqxliff_api_upload_rejections_are_typed_4xx(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "api.db")
    app = create_app(settings)
    cases = [
        ("plain.mqxliff", plain_xliff_renamed_mqxliff(), "MQXLIFF_DIALECT_UNRECOGNIZED"),
        ("dupes.mqxliff", duplicate_unit_id_mqxliff(), "MQXLIFF_DUPLICATE_UNIT_ID"),
        ("xxe.mqxliff", xxe_mqxliff(), "XML_ENTITY_OR_DTD_DISALLOWED"),
    ]
    with TestClient(app) as client:
        project_id = _project(client, "MQXLIFF Security")
        for name, payload, code in cases:
            res = client.post(
                f"/api/v1/projects/{project_id}/documents",
                files={"file": (name, payload.encode("utf-8"), MQ_MEDIA)},
            )
            assert res.status_code == 400, (name, res.text)
            body = res.json()
            detail = body.get("detail", body)
            assert detail["error_code"] == code, (name, detail)
            assert detail["message"]
            assert detail["retryable"] is False


def test_mqxliff_empty_units_are_preserved_not_rejected(tmp_path: Path) -> None:
    """An empty memoQ unit is legal (memoQ keeps placeholders); it is preserved, not an error."""
    settings = _settings(tmp_path, "empty_unit.db")
    result = _parse(
        _write(tmp_path, "empty.mqxliff", empty_unit_mqxliff()), settings
    )
    stats = result.stats["mqxliff"]
    # The empty unit is counted and preserved; only the real unit becomes a segment.
    assert stats["empty_units"] == 1
    assert stats["segments"] == 1
    assert stats["trans_units"] == 2
