"""OASIS XLIFF 2.0 import security suite — hardened XML boundary plus fail-closed 2.0 rules.

Covers DOCTYPE/ENTITY (XXE), oversized and excessively nested documents, malformed XML,
wrong namespace/version, missing ``srcLang``, duplicate/missing required ids, dangling and
crossing inline references, ``dataRef`` integrity, unrepresentable inline content (vendor
namespaces, XLIFF 1.2 inline vocabulary, non-empty placeholders), structural content-model
violations, and an API-level upload control.

Every case must fail closed with an explicit, typed diagnostic — never an unhandled exception
and never a silent down-conversion to the XLIFF 1.2 filter.

All fixtures are synthetic (`tests/fixtures/xliff2_factory.py`).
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
from tests.fixtures.xliff2_factory import (
    crossing_inline_xliff2,
    dangling_start_ref_xliff2,
    deep_groups_xliff2,
    doctype_xliff2,
    duplicate_file_id_xliff2,
    duplicate_inline_id_xliff2,
    duplicate_segment_id_xliff2,
    duplicate_target_order_xliff2,
    duplicate_unit_id_xliff2,
    invalid_data_ref_xliff2,
    invalid_state_xliff2,
    malformed_xliff2,
    many_units_xliff2,
    minimal_xliff2,
    missing_file_id_xliff2,
    missing_placeholder_id_xliff2,
    missing_src_lang_xliff2,
    missing_unit_id_xliff2,
    placeholder_with_content_xliff2,
    substate_without_state_xliff2,
    target_before_source_xliff2,
    target_order_conflicts_implicit_xliff2,
    target_order_invalid_value_xliff2,
    target_order_out_of_range_xliff2,
    unsupported_version_22_xliff2,
    target_order_xliff2,
    two_targets_xliff2,
    unclosed_inline_xliff2,
    unit_without_segment_xliff2,
    unknown_inline_element_xliff2,
    unsupported_core_element_xliff2,
    vendor_inline_xliff2,
    wrong_namespace_xliff2,
    wrong_version_xliff2,
)

XLIFF2_MEDIA_TYPE = "application/xliff+xml"


def _settings(tmp_path: Path, name: str = "xliff2_sec.db", **overrides) -> Settings:
    return Settings(
        database_url=f"sqlite:///{(tmp_path / name).as_posix()}",
        storage_root=tmp_path / f"store_{name}",
        environment="test",
        render_worker_enabled=False,
        **overrides,
    )


def _write(tmp_path: Path, name: str, payload: bytes) -> Path:
    path = tmp_path / name
    path.write_bytes(payload)
    return path


def _parse(
    tmp_path: Path, payload: bytes, settings: Settings | None = None, name="sec.xlf"
):
    settings = settings or _settings(tmp_path)
    path = _write(tmp_path, name, payload)
    return parse_document_package(
        path, name, source_locale="en-US", target_locale="fa-AF", settings=settings
    )


# ── XML boundary ────────────────────────────────────────────────────────────


def test_xliff2_rejects_doctype_and_external_entities(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, "xxe.xlf", doctype_xliff2())
    with pytest.raises(CatDomainError) as exc:
        detect_and_validate_document(path, "xxe.xlf", settings)
    assert exc.value.code == DiagnosticErrorCode.XML_ENTITY_OR_DTD_DISALLOWED
    assert exc.value.stage == ProcessingStage.XML_PARSE


def test_xliff2_rejects_malformed_xml(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, "malformed.xlf", malformed_xliff2())
    with pytest.raises(CatDomainError) as exc:
        detect_and_validate_document(path, "malformed.xlf", settings)
    assert exc.value.code == DiagnosticErrorCode.XML_MALFORMED


def test_xliff2_rejects_excessive_nesting(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "deep_sec.db", max_xml_depth=8)
    path = _write(tmp_path, "deep.xlf", deep_groups_xliff2(depth=12))
    with pytest.raises(CatDomainError) as exc:
        detect_and_validate_document(path, "deep.xlf", settings)
    assert exc.value.code in {
        DiagnosticErrorCode.XML_MALFORMED,
        DiagnosticErrorCode.XML_DEPTH_EXCEEDED,
    }


def test_xliff2_rejects_oversized_document(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "big_sec.db", max_single_xml_bytes=200)
    path = _write(tmp_path, "big.xlf", many_units_xliff2(count=40))
    with pytest.raises(CatDomainError) as exc:
        detect_and_validate_document(path, "big.xlf", settings)
    assert exc.value.code in {
        DiagnosticErrorCode.UPLOAD_TOO_LARGE,
        DiagnosticErrorCode.XML_PART_TOO_LARGE,
        DiagnosticErrorCode.XML_MALFORMED,
    }


def test_xliff2_rejects_utf16_encoded_payload(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(
        tmp_path, "utf16.xlf", minimal_xliff2().decode("utf-8").encode("utf-16")
    )
    with pytest.raises(CatDomainError) as exc:
        detect_and_validate_document(path, "utf16.xlf", settings)
    assert exc.value.code == DiagnosticErrorCode.TEXT_ENCODING_INVALID


# ── Dialect confusion ───────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("payload_fn", "expected_code"),
    [
        (wrong_namespace_xliff2, DiagnosticErrorCode.UNSUPPORTED_FORMAT_V1),
        (unsupported_version_22_xliff2, DiagnosticErrorCode.XLIFF2_VERSION_UNSUPPORTED),
        (missing_src_lang_xliff2, DiagnosticErrorCode.XLIFF2_MALFORMED),
    ],
)
def test_xliff2_rejects_namespace_and_version_confusion(
    tmp_path: Path, payload_fn, expected_code: DiagnosticErrorCode
) -> None:
    """The root QName + version decide the filter; nothing is guessed from the extension."""
    settings = _settings(tmp_path, f"dialect_{payload_fn.__name__}.db")
    path = _write(tmp_path, "dialect.xlf", payload_fn())
    with pytest.raises(CatDomainError) as exc:
        detect_and_validate_document(path, "dialect.xlf", settings)
    assert exc.value.code == expected_code
    assert exc.value.stage in {
        ProcessingStage.INTERCHANGE_PARSE,
        ProcessingStage.FORMAT_DETECT,
    }


def test_xliff2_unsupported_version_error_is_actionable(tmp_path: Path) -> None:
    """A version outside {2.0, 2.1} is refused with an actionable, version-aware message.

    XLIFF 2.1 became a supported workflow in its own right (it shares the 2.0 core
    namespace), so the ``@version`` this test drives the 2.0 refusal with is ``2.2`` — the
    version that is still explicitly deferred.
    """
    settings = _settings(tmp_path)
    path = _write(tmp_path, "v22.xlf", unsupported_version_22_xliff2())
    with pytest.raises(CatDomainError) as exc:
        detect_and_validate_document(path, "v22.xlf", settings)
    assert exc.value.http_status == 400
    assert exc.value.diagnostics.get("xliff_version") == "2.2"
    assert exc.value.diagnostics.get("supported_versions") == ["2.0", "2.1"]
    assert "2.0" in exc.value.recovery_hint


def test_xliff2_profile_still_refuses_a_2_1_document(tmp_path: Path) -> None:
    """The 2.0 *profile* must never parse 2.1 content, even though detection now routes it.

    This preserves the original guarantee (``XLIFF2_VERSION_UNSUPPORTED`` for a non-2.0
    ``@version``) at the layer that owns it: the 2.0 parser re-validates the root itself and
    is not allowed to trust the detector.
    """
    from app.filters.xliff2.parser import parse_xliff2_document

    settings = _settings(tmp_path)
    path = _write(tmp_path, "v21.xlf", wrong_version_xliff2())
    # Detection dispatches the 2.1 document to its own profile...
    assert (
        detect_and_validate_document(path, "v21.xlf", settings).detected_format
        == "xliff21"
    )
    # ...and the 2.0 parser, asked directly, still refuses it.
    with pytest.raises(CatDomainError) as exc:
        parse_xliff2_document(
            path,
            "v21.xlf",
            source_locale="en-US",
            target_locale="fa-AF",
            settings=settings,
        )
    assert exc.value.code == DiagnosticErrorCode.XLIFF2_VERSION_UNSUPPORTED
    assert exc.value.diagnostics.get("xliff_version") == "2.1"


# ── Identifier integrity ────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("payload_fn", "expected_code"),
    [
        (duplicate_file_id_xliff2, DiagnosticErrorCode.XLIFF2_DUPLICATE_ID),
        (duplicate_unit_id_xliff2, DiagnosticErrorCode.XLIFF2_DUPLICATE_ID),
        (duplicate_segment_id_xliff2, DiagnosticErrorCode.XLIFF2_DUPLICATE_ID),
        (duplicate_inline_id_xliff2, DiagnosticErrorCode.XLIFF2_DUPLICATE_ID),
        (missing_file_id_xliff2, DiagnosticErrorCode.XLIFF2_MALFORMED),
        (missing_unit_id_xliff2, DiagnosticErrorCode.XLIFF2_MALFORMED),
        (missing_placeholder_id_xliff2, DiagnosticErrorCode.XLIFF2_MALFORMED),
        (unit_without_segment_xliff2, DiagnosticErrorCode.XLIFF2_MALFORMED),
        (target_before_source_xliff2, DiagnosticErrorCode.XLIFF2_MALFORMED),
        (two_targets_xliff2, DiagnosticErrorCode.XLIFF2_MALFORMED),
        (invalid_state_xliff2, DiagnosticErrorCode.XLIFF2_MALFORMED),
        (substate_without_state_xliff2, DiagnosticErrorCode.XLIFF2_MALFORMED),
        (
            unsupported_core_element_xliff2,
            DiagnosticErrorCode.XLIFF2_UNSUPPORTED_STRUCTURE,
        ),
    ],
)
def test_xliff2_structural_rejections_are_typed(
    tmp_path: Path, payload_fn, expected_code: DiagnosticErrorCode
) -> None:
    settings = _settings(tmp_path, f"struct_{payload_fn.__name__}.db")
    with pytest.raises(CatDomainError) as exc:
        _parse(tmp_path, payload_fn(), settings=settings, name="struct.xlf")
    assert exc.value.code == expected_code
    assert exc.value.stage == ProcessingStage.INTERCHANGE_PARSE
    assert exc.value.http_status in (400, 413, 422)
    assert exc.value.diagnostics  # always actionable diagnostics, never a bare message


# ── Inline-code integrity ───────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("payload_fn", "expected_code"),
    [
        (dangling_start_ref_xliff2, DiagnosticErrorCode.XLIFF2_INVALID_REFERENCE),
        (invalid_data_ref_xliff2, DiagnosticErrorCode.XLIFF2_INVALID_REFERENCE),
        (crossing_inline_xliff2, DiagnosticErrorCode.XLIFF2_INLINE_MALFORMED),
        (unclosed_inline_xliff2, DiagnosticErrorCode.XLIFF2_INLINE_MALFORMED),
        (placeholder_with_content_xliff2, DiagnosticErrorCode.XLIFF2_INLINE_MALFORMED),
        (unknown_inline_element_xliff2, DiagnosticErrorCode.XLIFF2_UNSUPPORTED_INLINE),
        (vendor_inline_xliff2, DiagnosticErrorCode.XLIFF2_UNSUPPORTED_INLINE),
    ],
)
def test_xliff2_inline_rejections_are_typed(
    tmp_path: Path, payload_fn, expected_code: DiagnosticErrorCode
) -> None:
    settings = _settings(tmp_path, f"inline_{payload_fn.__name__}.db")
    with pytest.raises(CatDomainError) as exc:
        _parse(tmp_path, payload_fn(), settings=settings, name="inline.xlf")
    assert exc.value.code == expected_code
    assert exc.value.http_status == 400
    assert exc.value.diagnostics.get("unit_id") or exc.value.diagnostics.get("context")
    # Malformed inline content is never "repaired" — no partially parsed document is returned.
    assert exc.value.stage == ProcessingStage.INTERCHANGE_PARSE


def test_xliff2_crossing_codes_report_both_open_codes(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "crossing.db")
    with pytest.raises(CatDomainError) as exc:
        _parse(
            tmp_path, crossing_inline_xliff2(), settings=settings, name="crossing.xlf"
        )
    assert exc.value.code == DiagnosticErrorCode.XLIFF2_INLINE_MALFORMED
    assert exc.value.diagnostics.get("reason") == "inline_codes_cross"
    assert len(exc.value.diagnostics.get("open_codes", [])) == 2


# ── target/@order (XLIFF 2.0 §4.3.1.24, §4.8.2) ─────────────────────────────


@pytest.mark.parametrize(
    ("payload_fn", "reason"),
    [
        (duplicate_target_order_xliff2, "duplicate_resolved_order"),
        (target_order_conflicts_implicit_xliff2, "duplicate_resolved_order"),
        (target_order_out_of_range_xliff2, "order_exceeds_unit_container_count"),
        (target_order_invalid_value_xliff2, "not_a_positive_integer"),
    ],
)
def test_xliff2_invalid_target_order_is_rejected_with_reason(
    tmp_path: Path, payload_fn, reason: str
) -> None:
    """Unsafe/ambiguous target ordering is rejected, never silently reinterpreted."""
    settings = _settings(tmp_path, f"order_{payload_fn.__name__}.db")
    with pytest.raises(CatDomainError) as exc:
        _parse(tmp_path, payload_fn(), settings=settings, name="order.xlf")
    assert exc.value.code == DiagnosticErrorCode.XLIFF2_INVALID_TARGET_ORDER
    assert exc.value.stage == ProcessingStage.INTERCHANGE_PARSE
    assert exc.value.http_status == 400
    assert exc.value.diagnostics.get("reason") == reason
    assert exc.value.diagnostics.get("attribute") == "order"
    assert exc.value.diagnostics.get("context")


@pytest.mark.parametrize("value", ["0", "-1", "1.0", "1e3", "abc", ""])
def test_xliff2_target_order_must_be_a_positive_integer(
    tmp_path: Path, value: str
) -> None:
    settings = _settings(tmp_path, "order_value.db")
    with pytest.raises(CatDomainError) as exc:
        _parse(
            tmp_path,
            target_order_invalid_value_xliff2(value=value),
            settings=settings,
            name="order_value.xlf",
        )
    assert exc.value.code == DiagnosticErrorCode.XLIFF2_INVALID_TARGET_ORDER
    assert exc.value.diagnostics.get("reason") == "not_a_positive_integer"
    assert exc.value.diagnostics.get("value") == value


@pytest.mark.parametrize("order", ["3", "9", "100"])
def test_xliff2_target_order_above_unit_container_count_is_rejected(
    tmp_path: Path, order: str
) -> None:
    settings = _settings(tmp_path, "order_range.db")
    with pytest.raises(CatDomainError) as exc:
        _parse(
            tmp_path,
            target_order_out_of_range_xliff2(order=order),
            settings=settings,
            name="order_range.xlf",
        )
    assert exc.value.code == DiagnosticErrorCode.XLIFF2_INVALID_TARGET_ORDER
    assert exc.value.diagnostics.get("reason") == "order_exceeds_unit_container_count"
    assert exc.value.diagnostics.get("order") == int(order)
    assert exc.value.diagnostics.get("container_count") == 2


def test_xliff2_valid_non_monotonic_target_order_is_not_rejected(
    tmp_path: Path,
) -> None:
    """Positive control: §4.8.2 explicitly allows target order to differ from source order."""
    parsed = _parse(
        tmp_path, target_order_xliff2(), settings=_settings(tmp_path, "order_ok.db")
    )
    stats = parsed.stats["xliff2"]
    assert stats["target_order_attributes"] == 6
    assert stats["reordered_units"] == 1
    assert stats["targets_imported"] == 5
    # The values are validated but never rewritten in the parsed source.
    assert b'order="5"' in target_order_xliff2()
    assert any(
        w["code"] == "xliff2.target_order_not_interpreted" for w in parsed.warnings
    )


# ── Limits ──────────────────────────────────────────────────────────────────


def test_xliff2_unit_and_segment_limits_fail_closed(tmp_path: Path) -> None:
    settings = _settings(
        tmp_path, "limits.db", max_xliff2_units=1, max_xliff2_segments=1
    )
    with pytest.raises(CatDomainError) as exc:
        _parse(
            tmp_path, many_units_xliff2(count=3), settings=settings, name="limits.xlf"
        )
    assert exc.value.code == DiagnosticErrorCode.XLIFF2_LIMIT_EXCEEDED
    assert exc.value.diagnostics.get("max_xliff2_units") == 1


# ── API boundary ────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("payload_fn", "expected_code"),
    [
        (wrong_namespace_xliff2, "UNSUPPORTED_FORMAT_V1"),
        (duplicate_unit_id_xliff2, "XLIFF2_DUPLICATE_ID"),
        (crossing_inline_xliff2, "XLIFF2_INLINE_MALFORMED"),
        (vendor_inline_xliff2, "XLIFF2_UNSUPPORTED_INLINE"),
        (doctype_xliff2, "XML_ENTITY_OR_DTD_DISALLOWED"),
        (duplicate_target_order_xliff2, "XLIFF2_INVALID_TARGET_ORDER"),
        (target_order_out_of_range_xliff2, "XLIFF2_INVALID_TARGET_ORDER"),
    ],
)
def test_xliff2_api_upload_returns_typed_4xx(
    tmp_path: Path, payload_fn, expected_code: str
) -> None:
    app = create_app(_settings(tmp_path, f"api_{payload_fn.__name__}.db"))
    with TestClient(app) as client:
        project = client.post(
            "/api/v1/projects",
            json={
                "name": "XLIFF 2.0 Security",
                "source_locale": "en-US",
                "target_locale": "fa-AF",
            },
        )
        assert project.status_code in (200, 201), project.text
        project_id = project.json()["id"]
        upload = client.post(
            f"/api/v1/projects/{project_id}/documents",
            files={"file": ("payload.xlf", payload_fn(), XLIFF2_MEDIA_TYPE)},
        )
    assert 400 <= upload.status_code < 500, upload.text
    body = upload.json()
    assert body["error_code"] == expected_code, body


# ── Non-regression of the existing interchange filters ──────────────────────


def test_xliff_12_and_sdlxliff_behaviour_is_unchanged(tmp_path: Path) -> None:
    """Adding the 2.0 filter must not change 1.2 or SDLXLIFF detection/rejection."""
    from tests.fixtures.sdlxliff_factory import basic_sdlxliff, wrong_namespace_sdlxliff
    from tests.fixtures.xliff_factory import basic_xliff, version2_xliff

    settings = _settings(tmp_path, "regression.db")

    # Generic XLIFF 1.2 still routes to the 1.2 filter.
    path = _write(tmp_path, "legacy.xlf", basic_xliff())
    assert (
        detect_and_validate_document(path, "legacy.xlf", settings).detected_format
        == "xliff"
    )

    # A 1.2-namespace document claiming version 2.0 is still rejected by the 1.2 filter.
    path = _write(tmp_path, "legacy_v2.xlf", version2_xliff())
    with pytest.raises(CatDomainError) as exc:
        detect_and_validate_document(path, "legacy_v2.xlf", settings)
    assert exc.value.code == DiagnosticErrorCode.UNSUPPORTED_FORMAT_V1

    # SDLXLIFF still routes to the Studio filter, and a 2.0 namespace inside `.sdlxliff`
    # is still rejected by the SDLXLIFF dialect guard (never accepted as XLIFF 2.0).
    path = _write(tmp_path, "studio.sdlxliff", basic_sdlxliff())
    detected = detect_and_validate_document(path, "studio.sdlxliff", settings)
    assert detected.detected_format == "sdlxliff"
    path = _write(tmp_path, "studio_ns.sdlxliff", wrong_namespace_sdlxliff())
    with pytest.raises(CatDomainError) as exc:
        detect_and_validate_document(path, "studio_ns.sdlxliff", settings)
    assert exc.value.code == DiagnosticErrorCode.XLIFF_NAMESPACE_MISMATCH


def test_xliff2_filter_is_not_the_12_filter(tmp_path: Path) -> None:
    """A 2.0 document is never parsed by the 1.2 parser (identity model differs)."""
    parsed = _parse(tmp_path, minimal_xliff2(), name="identity.xlf")
    assert parsed.detected.detected_format == "xliff2"
    node = parsed.nodes[0]
    assert node.node_type == "xliff2_unit"
    assert node.locator_json["unit_key"] == "f1#u:u1"
    # The 1.2 parser exposes `xliff` stats; 2.0 exposes its own namespace of stats.
    assert "xliff2" in parsed.stats
    assert "xliff" not in parsed.stats
