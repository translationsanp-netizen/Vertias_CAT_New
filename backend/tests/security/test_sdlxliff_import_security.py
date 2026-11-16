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
from lxml import etree

from app.config import Settings
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.filters.detector import detect_and_validate_document
from app.filters.registry import parse_document_package
from app.main import create_app
from tests.fixtures.sdlxliff_factory import (
    basic_sdlxliff,
    bpt_closed_by_et_sdlxliff,
    bpt_ept_outside_containers_sdlxliff,
    bpt_in_g_closed_outside_sdlxliff,
    bx_closed_by_ept_sdlxliff,
    bx_in_mrk_closed_outside_sdlxliff,
    deep_nesting_sdlxliff,
    delimiter_crossing_container_sdlxliff,
    delimiter_id_mismatch_sdlxliff,
    delimiter_in_sibling_container_sdlxliff,
    delimiter_partial_id_sdlxliff,
    delimiters_in_nested_containers_sdlxliff,
    duplicate_mid_sdlxliff,
    duplicate_target_mid_sdlxliff,
    duplicate_unit_id_sdlxliff,
    empty_sdlxliff,
    ept_inside_g_without_bpt_sdlxliff,
    ex_inside_mrk_without_bx_sdlxliff,
    g_with_valid_bpt_ept_sdlxliff,
    lone_isolated_et_sdlxliff,
    lone_isolated_it_sdlxliff,
    missing_closer_sdlxliff,
    missing_mid_sdlxliff,
    missing_opener_sdlxliff,
    nested_mrk_with_valid_it_et_sdlxliff,
    nested_seg_mark_sdlxliff,
    paired_it_et_sdlxliff,
    plain_xliff_renamed_sdlxliff,
    sdl_inline_namespaced_sdlxliff,
    target_mark_without_mid_sdlxliff,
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


# ── Inline delimiter pairing and segment-id integrity (review hardening) ───

_MALFORMED_INLINE_CASES: list[tuple[str, object, str]] = [
    # (case name, fixture factory, expected `reason` in the diagnostic)
    ("bpt_closed_by_et", bpt_closed_by_et_sdlxliff, "delimiter_pair_mismatch"),
    ("bx_closed_by_ept", bx_closed_by_ept_sdlxliff, "delimiter_pair_mismatch"),
    (
        "delimiter_id_mismatch",
        delimiter_id_mismatch_sdlxliff,
        "delimiter_code_id_mismatch",
    ),
    (
        "delimiter_partial_id",
        delimiter_partial_id_sdlxliff,
        "delimiter_code_id_missing",
    ),
    ("missing_closer", missing_closer_sdlxliff, "unbalanced_inline_codes"),
    ("missing_opener", missing_opener_sdlxliff, "delimiter_close_without_opener"),
    ("lone_it", lone_isolated_it_sdlxliff, "isolated_code_without_pair"),
    ("lone_et", lone_isolated_et_sdlxliff, "isolated_code_without_pair"),
]


@pytest.mark.parametrize(
    ("case_name", "payload_fn", "expected_reason"),
    _MALFORMED_INLINE_CASES,
    ids=[case[0] for case in _MALFORMED_INLINE_CASES],
)
def test_sdlxliff_malformed_inline_pairing_fails_closed(
    tmp_path: Path, case_name: str, payload_fn, expected_reason: str
) -> None:
    """Only the documented pairs are accepted; everything else is typed SDLXLIFF_MALFORMED."""
    settings = _settings(tmp_path, f"inline_{case_name}.db")
    path = _write(tmp_path, f"{case_name}.sdlxliff", payload_fn())
    with pytest.raises(CatDomainError) as exc:
        parse_document_package(
            path,
            path.name,
            source_locale="en-US",
            target_locale="fa-AF",
            settings=settings,
        )
    assert exc.value.code == DiagnosticErrorCode.SDLXLIFF_MALFORMED
    assert exc.value.diagnostics["reason"] == expected_reason
    # The diagnostic must point at the exact code that broke the contract.
    assert exc.value.diagnostics.get("mid") == "1"
    assert exc.value.recovery_hint is not None


def test_sdlxliff_mismatched_pair_reports_both_elements_and_expected_closer(
    tmp_path: Path,
) -> None:
    settings = _settings(tmp_path, "inline_detail.db")
    path = _write(tmp_path, "detail.sdlxliff", bpt_closed_by_et_sdlxliff())
    with pytest.raises(CatDomainError) as exc:
        parse_document_package(
            path,
            path.name,
            source_locale="en-US",
            target_locale="fa-AF",
            settings=settings,
        )
    diagnostics = exc.value.diagnostics
    assert diagnostics["opened_element"] == "bpt"
    assert diagnostics["closed_element"] == "et"
    assert diagnostics["expected_closer"] == "ept"
    assert diagnostics["opened_id"] == diagnostics["closed_id"] == "1"


def test_sdlxliff_valid_it_et_pair_is_accepted(tmp_path: Path) -> None:
    """Positive control: a matched <it>/<et> pair is a supported delimiter code."""
    settings = _settings(tmp_path, "inline_valid_it.db")
    path = _write(tmp_path, "valid-it.sdlxliff", paired_it_et_sdlxliff())
    result = parse_document_package(
        path, path.name, source_locale="en-US", target_locale="fa-AF", settings=settings
    )
    node = next(nd for nd in result.nodes if nd.segments)
    segment = node.segments[0]
    assert "g1" in segment.source_text  # paired code modelled as a platform tag
    registry = node.locator_json["tag_registry"]
    assert registry["g1"]["native_ref"]["xliff_element"] == "it"
    assert registry["g1"]["native_ref"]["close_element"] == "et"


def test_sdlxliff_isolated_code_policy_is_documented() -> None:
    """The rejected-but-valid XLIFF form must be documented, not silently dropped."""
    doc = (
        Path(__file__).resolve().parents[3] / "docs" / "sdlxliff-trados-workflow.md"
    ).read_text(encoding="utf-8")
    assert "isolated" in doc.lower()
    assert "it" in doc and "et" in doc
    assert "SDLXLIFF_MALFORMED" in doc


_DUPLICATE_SEGMENT_ID_CASES = [
    ("duplicate_target_mid", duplicate_target_mid_sdlxliff),
    (
        "duplicate_target_mid_completes_set",
        lambda: duplicate_target_mid_sdlxliff(duplicate_completes_set=True),
    ),
]


@pytest.mark.parametrize(
    ("case_name", "payload_fn"),
    _DUPLICATE_SEGMENT_ID_CASES,
    ids=[case[0] for case in _DUPLICATE_SEGMENT_ID_CASES],
)
def test_sdlxliff_duplicate_target_segment_ids_fail_closed(
    tmp_path: Path, case_name: str, payload_fn
) -> None:
    settings = _settings(tmp_path, f"dup_{case_name}.db")
    path = _write(tmp_path, f"{case_name}.sdlxliff", payload_fn())
    with pytest.raises(CatDomainError) as exc:
        parse_document_package(
            path,
            path.name,
            source_locale="en-US",
            target_locale="fa-AF",
            settings=settings,
        )
    assert exc.value.code == DiagnosticErrorCode.SDLXLIFF_DUPLICATE_SEGMENT_ID
    assert exc.value.diagnostics["reason"] == "duplicate_target_segment_id"
    # Every declared mid is reported, so the duplicate is visible in the error.
    assert (
        len(exc.value.diagnostics["target_mids"])
        == len(set(exc.value.diagnostics["target_mids"])) + 1
    )


def test_sdlxliff_target_mark_without_mid_fails_closed(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "target_no_mid.db")
    path = _write(
        tmp_path, "target-no-mid.sdlxliff", target_mark_without_mid_sdlxliff()
    )
    with pytest.raises(CatDomainError) as exc:
        parse_document_package(
            path,
            path.name,
            source_locale="en-US",
            target_locale="fa-AF",
            settings=settings,
        )
    assert exc.value.code == DiagnosticErrorCode.SDLXLIFF_MISSING_SEGMENT_ID
    assert exc.value.diagnostics["reason"] == "target_segment_mark_without_mid"


def test_sdlxliff_export_never_normalizes_a_malformed_delimiter_pair() -> None:
    """Export re-emits exactly the recorded pair; a non-canonical closer is refused."""
    from app.filters.sdlxliff.inline import emit_segment_inline

    container = etree.Element("{urn:oasis:names:tc:xliff:document:1.2}mrk")
    registry = {
        "g1": {
            "native_ref": {
                "kind": "paired",
                "xliff_element": "bpt",
                "close_element": "et",  # tampered: bpt must be closed by ept
                "xliff_id": "1",
            }
        }
    }
    with pytest.raises(CatDomainError) as exc:
        emit_segment_inline(container, "<g1>text</g1>", registry)
    assert exc.value.code == DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED
    assert exc.value.diagnostics["element"] == "bpt"
    assert exc.value.diagnostics["recorded_close_element"] == "et"
    assert exc.value.diagnostics["expected_close_element"] == "ept"
    # Nothing was written before the refusal: no half-normalized '<ept>' pair in the document.
    assert len(container) == 0


# ── Container/delimiter stack separation (review hardening, round 2) ───────
#
# `g` / nested non-seg `mrk` are *container* pairs: their content is enclosed by the element.
# `bpt/ept`, `bx/ex`, `it/et` are *delimiter* pairs: open and close are siblings. The walker
# keeps the two in separate stacks, so a closing delimiter can only ever consume a delimiter
# opener. Before that separation a malformed closer inside a container consumed the container
# entry, produced a nonsensical '<g>'/'<ept>' diagnostic and then blew up with an unhandled
# `IndexError` (HTTP 500) when the container tried to pop itself.

_CONTAINER_CLOSER_CASES: list[tuple[str, object, str, str]] = [
    # (case, fixture, offending element, expected opener named in the diagnostic)
    ("ept_in_g", ept_inside_g_without_bpt_sdlxliff, "ept", "bpt"),
    ("ex_in_mrk", ex_inside_mrk_without_bx_sdlxliff, "ex", "bx"),
]


@pytest.mark.parametrize(
    ("case_name", "payload_fn", "element", "expected_opener"),
    _CONTAINER_CLOSER_CASES,
    ids=[case[0] for case in _CONTAINER_CLOSER_CASES],
)
def test_sdlxliff_closing_delimiter_inside_container_never_consumes_the_container(
    tmp_path: Path, case_name: str, payload_fn, element: str, expected_opener: str
) -> None:
    """A lone closer inside `g`/`mrk` is a typed malformed diagnostic, not an IndexError."""
    settings = _settings(tmp_path, f"container_{case_name}.db")
    path = _write(tmp_path, f"{case_name}.sdlxliff", payload_fn())
    with pytest.raises(CatDomainError) as exc:
        parse_document_package(
            path,
            path.name,
            source_locale="en-US",
            target_locale="fa-AF",
            settings=settings,
        )
    assert exc.value.code == DiagnosticErrorCode.SDLXLIFF_MALFORMED
    diagnostics = exc.value.diagnostics
    assert diagnostics["reason"] == "delimiter_close_without_opener"
    assert diagnostics["element"] == element
    assert diagnostics["expected_opener"] == expected_opener
    # Crucially, the diagnostic names the *delimiter* contract, never the surrounding
    # container: the container entry was not consumed by the closer.
    assert "opened_element" not in diagnostics
    assert diagnostics["mid"] == "1"
    assert exc.value.recovery_hint is not None


@pytest.mark.parametrize(
    ("case_name", "payload_fn", "element", "expected_opener"),
    _CONTAINER_CLOSER_CASES,
    ids=[case[0] for case in _CONTAINER_CLOSER_CASES],
)
def test_sdlxliff_container_closer_rejection_is_a_client_error_not_a_crash(
    tmp_path: Path, case_name: str, payload_fn, element: str, expected_opener: str
) -> None:
    """Through the API the same shape must be a 400, never a 500."""
    settings = _settings(tmp_path, f"container_api_{case_name}.db")
    app = create_app(settings)
    with TestClient(app) as client:
        project = client.post(
            "/api/v1/projects",
            json={
                "name": "SDLXLIFF Container",
                "source_locale": "en-US",
                "target_locale": "fa-AF",
            },
        ).json()
        res = client.post(
            f"/api/v1/projects/{project['id']}/documents",
            files={
                "file": (
                    f"{case_name}.sdlxliff",
                    payload_fn(),
                    "application/x-sdlxliff+xml",
                )
            },
        )
        assert res.status_code == 400, res.text
        assert "SDLXLIFF_MALFORMED" in res.text
        assert '"delimiter_close_without_opener"' in res.text
        assert element in res.text


def test_sdlxliff_crossed_delimiter_pair_is_rejected(tmp_path: Path) -> None:
    """`<bpt/> … <g> … <ept/> </g>` cannot be re-emitted without corrupting nesting."""
    settings = _settings(tmp_path, "crossed_pair.db")
    path = _write(tmp_path, "crossed.sdlxliff", delimiter_crossing_container_sdlxliff())
    with pytest.raises(CatDomainError) as exc:
        parse_document_package(
            path,
            path.name,
            source_locale="en-US",
            target_locale="fa-AF",
            settings=settings,
        )
    assert exc.value.code == DiagnosticErrorCode.SDLXLIFF_MALFORMED
    diagnostics = exc.value.diagnostics
    assert diagnostics["reason"] == "delimiter_pair_crosses_container"
    assert diagnostics["opened_element"] == "bpt"
    assert diagnostics["closed_element"] == "ept"
    # Opened outside every container, closed from inside the `g`.
    assert diagnostics["crossing_direction"] == "opened_outside_closed_inside"
    assert diagnostics["opened_container"] is None
    assert diagnostics["closing_container"] == "g"
    assert diagnostics["opened_container_path"] == []
    assert diagnostics["closing_container_path"] == ["g"]


# ── Container crossing in BOTH directions (reverse-boundary regression) ────
#
# The forward direction (`<bpt/><g>…<ept/></g>`) was already rejected, but the reverse one
# (`<g><bpt/>…</g><ept/>`) crashed: the diagnostic read `self._containers[-1]` while the stack
# was already empty, raising `IndexError: list index out of range` -> HTTP 500. Both
# directions must now produce the same typed diagnostic, built only from the recorded
# opening path and the live (bounds-checked) closing path.

_CROSSING_CASES: list[tuple[str, object, str, str, str]] = [
    # (case, fixture, opened element, opening container, closing container)
    #   opened outside, closed inside  -> already covered, kept for parity
    ("outside_to_inside", delimiter_crossing_container_sdlxliff, "bpt", None, "g"),
    #   opened inside, closed outside  -> the reverse direction that used to crash
    ("inside_to_outside_g", bpt_in_g_closed_outside_sdlxliff, "bpt", "g", None),
    ("inside_to_outside_mrk", bx_in_mrk_closed_outside_sdlxliff, "bx", "mrk", None),
    #   sibling containers at the same depth (a depth-only check would miss this)
    ("sibling_containers", delimiter_in_sibling_container_sdlxliff, "bpt", "g", "g"),
]


@pytest.mark.parametrize(
    (
        "case_name",
        "payload_fn",
        "opened_element",
        "opened_container",
        "closing_container",
    ),
    _CROSSING_CASES,
    ids=[case[0] for case in _CROSSING_CASES],
)
def test_sdlxliff_crossing_pair_fails_closed_in_both_directions(
    tmp_path: Path,
    case_name: str,
    payload_fn,
    opened_element: str,
    opened_container: str | None,
    closing_container: str | None,
) -> None:
    """Never an unhandled exception, never a 500: always SDLXLIFF_MALFORMED/400."""
    settings = _settings(tmp_path, f"cross_{case_name}.db")
    path = _write(tmp_path, f"{case_name}.sdlxliff", payload_fn())
    with pytest.raises(CatDomainError) as exc:
        parse_document_package(
            path,
            path.name,
            source_locale="en-US",
            target_locale="fa-AF",
            settings=settings,
        )
    error = exc.value
    assert error.code == DiagnosticErrorCode.SDLXLIFF_MALFORMED
    assert error.http_status == 400
    diagnostics = error.diagnostics
    assert diagnostics["reason"] == "delimiter_pair_crosses_container"
    assert diagnostics["opened_element"] == opened_element
    # Real container context on both sides, never a stack index.
    assert diagnostics["opened_container"] == opened_container
    assert diagnostics["closing_container"] == closing_container
    assert diagnostics["opened_container_path"] == (
        [] if opened_container is None else [opened_container]
    )
    assert diagnostics["closing_container_path"] == (
        [] if closing_container is None else [closing_container]
    )
    assert diagnostics["opened_container_depth"] == len(
        diagnostics["opened_container_path"]
    )
    assert diagnostics["closing_container_depth"] == len(
        diagnostics["closing_container_path"]
    )
    assert error.recovery_hint is not None


def test_sdlxliff_crossing_diagnostic_reports_direction(tmp_path: Path) -> None:
    """The direction key distinguishes the two crossing shapes."""
    expected = {
        "forward": (
            delimiter_crossing_container_sdlxliff,
            "opened_outside_closed_inside",
        ),
        "reverse_g": (bpt_in_g_closed_outside_sdlxliff, "opened_inside_closed_outside"),
        "reverse_mrk": (
            bx_in_mrk_closed_outside_sdlxliff,
            "opened_inside_closed_outside",
        ),
        "sibling": (
            delimiter_in_sibling_container_sdlxliff,
            "opened_in_a_sibling_container",
        ),
    }
    for case_name, (payload_fn, direction) in expected.items():
        settings = _settings(tmp_path, f"dir_{case_name}.db")
        path = _write(tmp_path, f"dir_{case_name}.sdlxliff", payload_fn())
        with pytest.raises(CatDomainError) as exc:
            parse_document_package(
                path,
                path.name,
                source_locale="en-US",
                target_locale="fa-AF",
                settings=settings,
            )
        assert exc.value.diagnostics["crossing_direction"] == direction, case_name
        assert exc.value.diagnostics["reason"] == "delimiter_pair_crosses_container"


@pytest.mark.parametrize(
    ("case_name", "payload_fn"),
    [
        ("inside_to_outside_g", bpt_in_g_closed_outside_sdlxliff),
        ("inside_to_outside_mrk", bx_in_mrk_closed_outside_sdlxliff),
    ],
    ids=["inside_to_outside_g", "inside_to_outside_mrk"],
)
def test_sdlxliff_reverse_crossing_is_a_400_not_a_500(
    tmp_path: Path, case_name: str, payload_fn
) -> None:
    """The exact shape that used to raise IndexError must be an ordinary client error."""
    settings = _settings(tmp_path, f"rev_api_{case_name}.db")
    app = create_app(settings)
    with TestClient(app) as client:
        project = client.post(
            "/api/v1/projects",
            json={
                "name": "SDLXLIFF Reverse Crossing",
                "source_locale": "en-US",
                "target_locale": "fa-AF",
            },
        ).json()
        res = client.post(
            f"/api/v1/projects/{project['id']}/documents",
            files={
                "file": (
                    f"{case_name}.sdlxliff",
                    payload_fn(),
                    "application/x-sdlxliff+xml",
                )
            },
        )
        assert res.status_code == 400, (res.status_code, res.text[:400])
        assert res.status_code != 500
        assert "SDLXLIFF_MALFORMED" in res.text
        assert "delimiter_pair_crosses_container" in res.text
        assert "IndexError" not in res.text
        assert "list index out of range" not in res.text


@pytest.mark.parametrize(
    ("case_name", "payload_fn"),
    [
        ("outside", bpt_ept_outside_containers_sdlxliff),
        ("nested", delimiters_in_nested_containers_sdlxliff),
        ("inside_g", g_with_valid_bpt_ept_sdlxliff),
        ("inside_mrk", nested_mrk_with_valid_it_et_sdlxliff),
    ],
    ids=["outside", "nested", "inside_g", "inside_mrk"],
)
def test_sdlxliff_pairs_that_do_not_cross_are_accepted(
    tmp_path: Path, case_name: str, payload_fn
) -> None:
    """Positive controls: a pair entirely outside or entirely inside containers is fine."""
    settings = _settings(tmp_path, f"ok_{case_name}.db")
    path = _write(tmp_path, f"ok_{case_name}.sdlxliff", payload_fn())
    result = parse_document_package(
        path, path.name, source_locale="en-US", target_locale="fa-AF", settings=settings
    )
    node = next(nd for nd in result.nodes if nd.segments)
    assert node.segments and node.segments[0].source_text
    # Delimiter codes are modelled as paired platform tags, never as void codes.
    paired = [
        spec
        for spec in node.locator_json["tag_registry"].values()
        if spec["native_ref"].get("close_element")
    ]
    assert paired, case_name


# Malformed inline orderings that must always be *typed* rejections. Any IndexError,
# KeyError or other builtin escaping the extractor would surface here as a test error.
_MALFORMED_ORDERINGS = {
    "bpt_in_g_ept_outside": '<g id="9"><bpt id="1">&lt;b&gt;</bpt>T</g><ept id="1">&lt;/b&gt;</ept>',
    "bx_in_mrk_ex_outside": '<mrk mtype="x-term" id="5"><bx id="2"/>T</mrk><ex id="2"/>',
    "bpt_outside_ept_in_g": '<bpt id="1">&lt;b&gt;</bpt><g id="2">T<ept id="1">&lt;/b&gt;</ept></g>',
    "pair_across_siblings": '<g id="1"><bpt id="3">&lt;b&gt;</bpt>a</g><g id="2">b<ept id="3">&lt;/b&gt;</ept></g>',
    "ept_in_g_no_bpt": '<g id="1">T<ept id="1">&lt;/b&gt;</ept></g>',
    "ex_in_mrk_no_bx": '<mrk mtype="x-term" id="5">T<ex id="2"/></mrk>',
    "crossing_two_levels": (
        '<g id="1"><g id="2"><bpt id="4">&lt;b&gt;</bpt>T</g></g><ept id="4">&lt;/b&gt;</ept>'
    ),
    "unclosed_bpt_in_g_closed_at_eof": '<g id="1"><bpt id="1">&lt;b&gt;</bpt>T</g>',
    "close_then_open_same_id": '<g id="1"><ept id="1">&lt;/b&gt;</ept><bpt id="1">&lt;b&gt;</bpt></g>',
}


@pytest.mark.parametrize("case_name", sorted(_MALFORMED_ORDERINGS))
def test_sdlxliff_malformed_orderings_never_raise_builtin_exceptions(
    case_name: str,
) -> None:
    """Every malformed ordering is a typed CatDomainError (never IndexError/KeyError/500)."""
    from lxml import etree

    from app.filters.sdlxliff.inline import extract_segment_inline

    ns = "urn:oasis:names:tc:xliff:document:1.2"
    sdl = "http://sdl.com/FileTypes/SdlXliff/1.0"
    container = etree.fromstring(
        f'<mrk xmlns="{ns}" xmlns:sdl="{sdl}" mtype="seg" mid="1">'
        f"{_MALFORMED_ORDERINGS[case_name]}</mrk>"
    )
    try:
        extract_segment_inline(container, unit_id="torture", mid="1")
    except CatDomainError as exc:
        assert exc.code == DiagnosticErrorCode.SDLXLIFF_MALFORMED
        assert exc.diagnostics.get("reason")
        assert exc.http_status == 400
    # Anything other than CatDomainError is exactly what this test exists to catch.
    except Exception as exc:
        raise AssertionError(
            f"{case_name} leaked an unhandled {type(exc).__name__}: {exc}"
        ) from exc
    else:
        raise AssertionError(f"{case_name} was accepted but must fail closed")
