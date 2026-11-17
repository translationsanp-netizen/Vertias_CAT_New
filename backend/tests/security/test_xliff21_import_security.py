"""Adversarial / security tests for the OASIS XLIFF 2.1 import and export path.

The threat model is the one the merged 2.0 profile was built for, re-verified for the 2.1
workflow *including* the 2.1-only attack surface (a document that lies about its version, ITS
standoff structures, the informative Change Tracking extension, and a shared core namespace
that makes 2.0/2.1/2.2 confusion possible).

Every refusal must be a **typed** ``CatDomainError`` with a stage, an HTTP status and structured
diagnostics — and an upload that fails must leave **no partial database records** behind.
Fixtures are synthetic (``tests/fixtures/xliff21_factory.py``); several 2.1 refusals are
produced by re-declaring an existing 2.0-shaped synthetic fixture as ``version="2.1"``, which is
sound because 2.1 kept the 2.0 core grammar.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest
from app.config import Settings
from app.db.models import DocumentModel, Segment, SourceFileVersion
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.filters.detector import detect_and_validate_document
from app.filters.registry import parse_document_package, reconstruct_document_package
from app.filters.xliff2.exporter import _validate_export
from app.filters.xliff2.signature import document_inventory
from app.filters.xliff21.dialect import validate_root as validate_xliff21_root
from app.filters.xliff21.parser import parse_xliff21_document
from app.filters.xliff21.profile import PROFILE_21
from app.main import create_app
from fastapi.testclient import TestClient
from lxml import etree
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from tests.fixtures.xliff2_factory import (
    crossing_inline_xliff2,
    dangling_start_ref_xliff2,
    deep_groups_xliff2,
    doctype_xliff2,
    duplicate_file_id_xliff2,
    duplicate_inline_id_xliff2,
    duplicate_segment_id_xliff2,
    duplicate_unit_id_xliff2,
    invalid_data_ref_xliff2,
    invalid_state_xliff2,
    malformed_xliff2,
    many_units_xliff2,
    missing_file_id_xliff2,
    missing_placeholder_id_xliff2,
    missing_unit_id_xliff2,
    placeholder_with_content_xliff2,
    target_before_source_xliff2,
    two_targets_xliff2,
    unclosed_inline_xliff2,
    unit_without_segment_xliff2,
    unknown_inline_element_xliff2,
    unsupported_core_element_xliff2,
    vendor_inline_xliff2,
)
from tests.fixtures.xliff21_factory import (
    PADDED_VERSION_VALUES,
    as_xliff21,
    basic_xliff21,
    bom_xliff21,
    change_tracking_bad_child_xliff21,
    change_tracking_bad_position_xliff21,
    change_tracking_missing_applies_to_xliff21,
    change_tracking_missing_property_xliff21,
    core_namespace_22_xliff21,
    invalid_language_tag_xliff21,
    invalid_target_language_tag_xliff21,
    its_bad_version_xliff21,
    its_container_under_file_xliff21,
    its_cross_unit_ref_xliff21,
    its_dangling_ref_xliff21,
    its_duplicate_xml_id_xliff21,
    its_empty_container_xliff21,
    its_inside_segment_xliff21,
    its_missing_xml_id_xliff21,
    its_record_without_data_xliff21,
    its_rich_xliff21,
    its_unknown_element_xliff21,
    itsm_bad_lang_xliff21,
    minimal_xliff21,
    missing_src_lang_xliff21,
    missing_version_xliff21,
    padded_version_xliff21,
    protected_content_xliff21,
    trg_lang_missing_with_target_xliff21,
    version_20_xliff21,
    version_22_xliff21,
    wrong_namespace_xliff21,
    xml_lang_mismatch_source_xliff21,
    xml_lang_mismatch_target_xliff21,
)

XLIFF_MEDIA_TYPE = "application/xliff+xml"


def _settings(tmp_path: Path, name: str = "xliff21_sec.db", **overrides) -> Settings:
    settings = Settings(
        database_url=f"sqlite:///{(tmp_path / name).as_posix()}",
        storage_root=tmp_path / f"store_{name}",
        environment="test",
        render_worker_enabled=False,
    )
    return settings.model_copy(update=overrides) if overrides else settings


def _write(tmp_path: Path, name: str, payload: bytes) -> Path:
    path = tmp_path / name
    path.write_bytes(payload)
    return path


def _parse(tmp_path: Path, payload: bytes, settings: Settings, name: str = "payload.xlf"):
    path = _write(tmp_path, name, payload)
    return parse_document_package(
        path, name, source_locale="en-US", target_locale="fa-AF", settings=settings
    )


def _assert_typed(exc: CatDomainError, code: DiagnosticErrorCode) -> None:
    assert exc.code == code
    assert exc.http_status in (400, 413, 422)
    assert exc.diagnostics, "every refusal must carry structured diagnostics"
    # A 2.1 refusal never mislabels the document it is talking about.
    assert "XLIFF 2.0" not in str(exc.message)


# ── XML-layer hardening (shared 2.x input path) ─────────────────────────────


def test_xliff21_rejects_doctype_and_external_entities(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, "xxe.xlf", as_xliff21(doctype_xliff2()))
    with pytest.raises(CatDomainError) as exc:
        detect_and_validate_document(path, "xxe.xlf", settings)
    assert exc.value.code == DiagnosticErrorCode.XML_ENTITY_OR_DTD_DISALLOWED
    assert exc.value.stage == ProcessingStage.XML_PARSE


def test_xliff21_rejects_entity_expansion_bomb(tmp_path: Path) -> None:
    """Billion-laughs style expansion is refused at the DTD layer, before any expansion."""
    payload = (
        b'<?xml version="1.0" encoding="utf-8"?>'
        b'<!DOCTYPE xliff ['
        b'<!ENTITY a "aaaaaaaaaa">'
        b'<!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;">'
        b'<!ENTITY c "&b;&b;&b;&b;&b;&b;&b;&b;&b;&b;">'
        b"]>"
        b'<xliff xmlns="urn:oasis:names:tc:xliff:document:2.0" version="2.1" srcLang="en-US">'
        b'<file id="f1"><unit id="u1"><segment id="s1">'
        b"<source>&c;</source></segment></unit></file></xliff>"
    )
    settings = _settings(tmp_path, "bomb.db")
    path = _write(tmp_path, "bomb.xlf", payload)
    with pytest.raises(CatDomainError) as exc:
        detect_and_validate_document(path, "bomb.xlf", settings)
    assert exc.value.code in {
        DiagnosticErrorCode.XML_ENTITY_OR_DTD_DISALLOWED,
        DiagnosticErrorCode.XML_MALFORMED,
    }


def test_xliff21_rejects_malformed_xml(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "malformed.db")
    path = _write(tmp_path, "malformed.xlf", as_xliff21(malformed_xliff2()).replace(
        b"</xliff>", b""
    ))
    with pytest.raises(CatDomainError) as exc:
        detect_and_validate_document(path, "malformed.xlf", settings)
    assert exc.value.code == DiagnosticErrorCode.XML_MALFORMED


def test_xliff21_rejects_excessive_nesting(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "deep.db", max_xml_depth=8)
    path = _write(tmp_path, "deep.xlf", as_xliff21(deep_groups_xliff2(depth=12)))
    with pytest.raises(CatDomainError) as exc:
        detect_and_validate_document(path, "deep.xlf", settings)
    assert exc.value.code in {
        DiagnosticErrorCode.XML_MALFORMED,
        DiagnosticErrorCode.XML_DEPTH_EXCEEDED,
    }


def test_xliff21_rejects_oversized_document(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "big.db", max_single_xml_bytes=200)
    path = _write(tmp_path, "big.xlf", as_xliff21(many_units_xliff2(count=40)))
    with pytest.raises(CatDomainError) as exc:
        detect_and_validate_document(path, "big.xlf", settings)
    assert exc.value.code in {
        DiagnosticErrorCode.UPLOAD_TOO_LARGE,
        DiagnosticErrorCode.XML_PART_TOO_LARGE,
        DiagnosticErrorCode.XML_MALFORMED,
    }


def test_xliff21_rejects_utf16_encoded_payload(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "utf16.db")
    path = _write(
        tmp_path, "utf16.xlf", basic_xliff21().decode("utf-8").encode("utf-16")
    )
    with pytest.raises(CatDomainError) as exc:
        detect_and_validate_document(path, "utf16.xlf", settings)
    assert exc.value.code == DiagnosticErrorCode.TEXT_ENCODING_INVALID


# ── Version / namespace confusion ───────────────────────────────────────────


@pytest.mark.parametrize(
    ("payload_fn", "expected_code"),
    [
        # An explicit 2.2 *core namespace* belongs to the XLIFF 2.2 profile: detection routes
        # it there (asserted below), and the 2.1 profile still refuses it outright.
        (core_namespace_22_xliff21, DiagnosticErrorCode.XLIFF21_CORE_NAMESPACE_UNSUPPORTED),
        # ``@version="2.2"`` under the 2.0/2.1 core namespace is refused by the shared
        # version gate before any profile is chosen.
        (version_22_xliff21, DiagnosticErrorCode.XLIFF2_VERSION_UNSUPPORTED),
        (missing_version_xliff21, DiagnosticErrorCode.XLIFF2_VERSION_UNSUPPORTED),
        (wrong_namespace_xliff21, DiagnosticErrorCode.UNSUPPORTED_FORMAT_V1),
    ],
)
def test_xliff21_rejects_version_and_namespace_confusion(
    tmp_path: Path, payload_fn, expected_code: DiagnosticErrorCode
) -> None:
    settings = _settings(tmp_path, f"dialect_{payload_fn.__name__}.db")
    path = _write(tmp_path, "dialect.xlf", payload_fn())
    with pytest.raises(CatDomainError) as exc:
        if payload_fn is core_namespace_22_xliff21:
            # A 2.2-namespace document is now a first-class format, so detection no longer
            # refuses it; the 2.1 profile still must.
            parse_xliff21_document(
                path,
                "dialect.xlf",
                source_locale="en-US",
                target_locale="fa-AF",
                settings=settings,
            )
        else:
            detect_and_validate_document(path, "dialect.xlf", settings)
    assert exc.value.code == expected_code
    assert exc.value.stage in {
        ProcessingStage.INTERCHANGE_PARSE,
        ProcessingStage.FORMAT_DETECT,
    }


def test_xliff21_2_2_namespace_refusal_is_actionable(tmp_path: Path) -> None:
    """The 2.2 core namespace is routed to the 2.2 profile and refused by the 2.1 one."""
    settings = _settings(tmp_path, "ns22.db")
    path = _write(tmp_path, "v22.xlf", core_namespace_22_xliff21())

    # Detection hands a 2.2-namespace document to the dedicated 2.2 filter; it is never
    # silently parsed by the 2.0 or the 2.1 profile.
    detected = detect_and_validate_document(path, "v22.xlf", settings)
    assert detected.detected_format == "xliff22"
    assert detected.filter_id == "xliff22-core-v1"

    # Asked directly, the 2.1 parser still refuses it, actionably.
    with pytest.raises(CatDomainError) as exc:
        parse_xliff21_document(
            path,
            "v22.xlf",
            source_locale="en-US",
            target_locale="fa-AF",
            settings=settings,
        )
    assert exc.value.code == DiagnosticErrorCode.XLIFF21_CORE_NAMESPACE_UNSUPPORTED
    assert exc.value.diagnostics.get("actual_namespace") == (
        "urn:oasis:names:tc:xliff:document:2.2"
    )
    assert exc.value.diagnostics.get("supported_versions") == ["2.0", "2.1"]
    assert "2.2" in str(exc.value.message)


def test_xliff21_a_2_0_document_is_not_imported_as_2_1(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "v20.db")
    path = _write(tmp_path, "v20.xlf", version_20_xliff21())
    detected = detect_and_validate_document(path, "v20.xlf", settings)
    assert detected.detected_format == "xliff2"
    assert detected.filter_id == "xliff2-core-v1"


# ── The exact-version contract: no trimming, no normalisation ───────────────


@pytest.mark.parametrize("padded", PADDED_VERSION_VALUES)
def test_xliff21_rejects_whitespace_padded_version_at_detection(
    tmp_path: Path, padded: str
) -> None:
    """``" 2.1 "`` / ``"2.1 "`` / ``" 2.1"`` are *not* the allow-listed value ``"2.1"``.

    Detection compares the raw ``@version`` attribute, so a padded spelling can never reach the
    2.1 workflow through a ``strip()``. It must also not be reported as an unsupported *2.0*
    version, and the diagnostic must preserve the value exactly as the file declared it.
    """
    settings = _settings(tmp_path, f"padded_{len(padded)}.db")
    path = _write(tmp_path, "padded.xlf", padded_version_xliff21(padded))
    with pytest.raises(CatDomainError) as exc:
        detect_and_validate_document(path, "padded.xlf", settings)
    error = exc.value
    assert error.code == DiagnosticErrorCode.XLIFF21_VERSION_UNSUPPORTED
    assert error.stage == ProcessingStage.INTERCHANGE_PARSE
    assert error.http_status == 400
    # The raw value is preserved verbatim (not the trimmed form)...
    assert error.diagnostics["declared_version_raw"] == padded
    assert error.diagnostics["xliff_version"] == padded
    assert error.diagnostics["reason"] == "version_has_surrounding_whitespace"
    assert error.diagnostics["whitespace_only_mismatch"] is True
    assert error.diagnostics["declared_version_trimmed"] == "2.1"
    assert error.diagnostics["supported_versions"] == ["2.1"]
    assert error.diagnostics["xliff_profile"] == "2.1"
    # ...and the message shows it, so the defect is diagnosable.
    message = str(error.message)
    assert f"'{padded}'" in message
    assert "whitespace" in message
    assert "not supported by the XLIFF 2.1 profile" in message


@pytest.mark.parametrize("padded", PADDED_VERSION_VALUES)
def test_xliff21_profile_validation_rejects_padded_version_directly(
    tmp_path: Path, padded: str
) -> None:
    """The profile validator itself refuses a padded value (defence in depth).

    ``validate_root`` is called by the detector, the parser and the exporter; none of them may
    rely on an earlier trimming step having happened.
    """
    root = etree.fromstring(padded_version_xliff21(padded))
    with pytest.raises(CatDomainError) as exc:
        validate_xliff21_root(root, "padded.xlf")
    error = exc.value
    assert error.code == DiagnosticErrorCode.XLIFF21_VERSION_UNSUPPORTED
    assert error.diagnostics["declared_version_raw"] == padded
    assert error.diagnostics["declared_version_trimmed"] == "2.1"
    assert error.diagnostics["reason"] == "version_has_surrounding_whitespace"


def test_xliff21_exact_version_is_still_accepted(tmp_path: Path) -> None:
    """The correction must not over-reject: the ordinary ``version="2.1"`` still works."""
    payload = padded_version_xliff21(" 2.1 ").decode("utf-8")
    exact = payload.replace('version=" 2.1 "', 'version="2.1"', 1).encode("utf-8")
    root = etree.fromstring(exact)
    assert root.get("version") == "2.1"  # no padding at all
    assert validate_xliff21_root(root, "exact.xlf") == "2.1"

    settings = _settings(tmp_path, "exact.db")
    path = _write(tmp_path, "exact.xlf", exact)
    detected = detect_and_validate_document(path, "exact.xlf", settings)
    assert detected.detected_format == "xliff21"
    assert detected.filter_id == "xliff21-core-v1"
    parsed = _parse(tmp_path, exact, settings, name="exact.xlf")
    assert parsed.stats["xliff21"]["targets_imported"] == 2


def test_xliff21_export_refuses_a_padded_version_skeleton(tmp_path: Path) -> None:
    """The export path re-validates the skeleton root and refuses a padded version too."""
    settings = _settings(tmp_path, "padded_export.db")
    path = _write(tmp_path, "padded.xlf", padded_version_xliff21("2.1 "))
    with pytest.raises(CatDomainError) as exc:
        reconstruct_document_package(
            path,
            [],
            detected_format="xliff21",
            filename=path.name,
            target_locale="fa-AF",
            settings=settings,
        )
    assert exc.value.code == DiagnosticErrorCode.XLIFF21_VERSION_UNSUPPORTED
    assert exc.value.diagnostics["declared_version_raw"] == "2.1 "


# ── Root contract and language declarations ─────────────────────────────────


@pytest.mark.parametrize(
    ("payload_fn", "expected_code"),
    [
        (missing_src_lang_xliff21, DiagnosticErrorCode.XLIFF21_MALFORMED),
        (invalid_language_tag_xliff21, DiagnosticErrorCode.XLIFF21_LANGUAGE_TAG_INVALID),
        (
            invalid_target_language_tag_xliff21,
            DiagnosticErrorCode.XLIFF21_LANGUAGE_TAG_INVALID,
        ),
        (
            trg_lang_missing_with_target_xliff21,
            DiagnosticErrorCode.XLIFF21_TARGET_LANGUAGE_REQUIRED,
        ),
        (
            xml_lang_mismatch_source_xliff21,
            DiagnosticErrorCode.XLIFF21_LANGUAGE_DECLARATION_MISMATCH,
        ),
        (
            xml_lang_mismatch_target_xliff21,
            DiagnosticErrorCode.XLIFF21_LANGUAGE_DECLARATION_MISMATCH,
        ),
    ],
)
def test_xliff21_root_and_language_refusals_are_typed(
    tmp_path: Path, payload_fn, expected_code: DiagnosticErrorCode
) -> None:
    settings = _settings(tmp_path, f"root_{payload_fn.__name__}.db")
    with pytest.raises(CatDomainError) as exc:
        _parse(tmp_path, payload_fn(), settings, name="root.xlf")
    _assert_typed(exc.value, expected_code)


# ── ITS Module ──────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("payload_fn", "expected_code"),
    [
        (its_container_under_file_xliff21, DiagnosticErrorCode.XLIFF21_ITS_INVALID),
        (its_inside_segment_xliff21, DiagnosticErrorCode.XLIFF21_ITS_INVALID),
        (its_missing_xml_id_xliff21, DiagnosticErrorCode.XLIFF21_ITS_INVALID),
        (its_empty_container_xliff21, DiagnosticErrorCode.XLIFF21_ITS_INVALID),
        (its_record_without_data_xliff21, DiagnosticErrorCode.XLIFF21_ITS_INVALID),
        (its_unknown_element_xliff21, DiagnosticErrorCode.XLIFF21_ITS_INVALID),
        (its_dangling_ref_xliff21, DiagnosticErrorCode.XLIFF21_ITS_INVALID),
        (its_cross_unit_ref_xliff21, DiagnosticErrorCode.XLIFF21_ITS_INVALID),
        (its_bad_version_xliff21, DiagnosticErrorCode.XLIFF21_ITS_INVALID),
        (its_duplicate_xml_id_xliff21, DiagnosticErrorCode.XLIFF21_DUPLICATE_XML_ID),
        (itsm_bad_lang_xliff21, DiagnosticErrorCode.XLIFF21_LANGUAGE_TAG_INVALID),
    ],
)
def test_xliff21_its_refusals_are_typed(
    tmp_path: Path, payload_fn, expected_code: DiagnosticErrorCode
) -> None:
    settings = _settings(tmp_path, f"its_{payload_fn.__name__}.db")
    with pytest.raises(CatDomainError) as exc:
        _parse(tmp_path, payload_fn(), settings, name="its.xlf")
    _assert_typed(exc.value, expected_code)


def test_xliff21_its_refusal_names_the_its_rule(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "its_rule.db")
    with pytest.raises(CatDomainError) as exc:
        _parse(tmp_path, its_dangling_ref_xliff21(), settings, name="its.xlf")
    assert exc.value.diagnostics.get("attribute", "").startswith("its:")
    assert exc.value.diagnostics.get("context")
    assert "its:" in str(exc.value.message)


# ── Change Tracking extension ───────────────────────────────────────────────


@pytest.mark.parametrize(
    "payload_fn",
    [
        change_tracking_bad_child_xliff21,
        change_tracking_missing_applies_to_xliff21,
        change_tracking_missing_property_xliff21,
        change_tracking_bad_position_xliff21,
    ],
)
def test_xliff21_change_tracking_refusals_are_typed(
    tmp_path: Path, payload_fn
) -> None:
    settings = _settings(tmp_path, f"ct_{payload_fn.__name__}.db")
    with pytest.raises(CatDomainError) as exc:
        _parse(tmp_path, payload_fn(), settings, name="ct.xlf")
    _assert_typed(exc.value, DiagnosticErrorCode.XLIFF21_CHANGE_TRACKING_INVALID)


# ── Identifiers, structure and inline content ───────────────────────────────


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
        (unsupported_core_element_xliff2, DiagnosticErrorCode.XLIFF2_UNSUPPORTED_STRUCTURE),
        (unit_without_segment_xliff2, DiagnosticErrorCode.XLIFF2_MALFORMED),
        (target_before_source_xliff2, DiagnosticErrorCode.XLIFF2_MALFORMED),
        (two_targets_xliff2, DiagnosticErrorCode.XLIFF2_MALFORMED),
        (invalid_state_xliff2, DiagnosticErrorCode.XLIFF2_MALFORMED),
        (dangling_start_ref_xliff2, DiagnosticErrorCode.XLIFF2_INVALID_REFERENCE),
        (invalid_data_ref_xliff2, DiagnosticErrorCode.XLIFF2_INVALID_REFERENCE),
        (crossing_inline_xliff2, DiagnosticErrorCode.XLIFF2_INLINE_MALFORMED),
        (unclosed_inline_xliff2, DiagnosticErrorCode.XLIFF2_INLINE_MALFORMED),
        (placeholder_with_content_xliff2, DiagnosticErrorCode.XLIFF2_INLINE_MALFORMED),
        (unknown_inline_element_xliff2, DiagnosticErrorCode.XLIFF2_UNSUPPORTED_INLINE),
        (vendor_inline_xliff2, DiagnosticErrorCode.XLIFF2_UNSUPPORTED_INLINE),
    ],
)
def test_xliff21_shared_core_refusals_are_typed_and_relabelled(
    tmp_path: Path, payload_fn, expected_code: DiagnosticErrorCode
) -> None:
    """Shared-core violations keep the shared 2.x code but are reported as 2.1 refusals.

    The 2.1 core grammar *is* the 2.0 core grammar, so the diagnostic code is shared on
    purpose (duplicating codes would create two taxonomies for one rule). What must not be
    shared is the version the customer sees: the message says XLIFF 2.1 and the structured
    diagnostics carry ``xliff_profile="2.1"``.
    """
    settings = _settings(tmp_path, f"core_{payload_fn.__name__}.db")
    with pytest.raises(CatDomainError) as exc:
        _parse(tmp_path, as_xliff21(payload_fn()), settings, name="core.xlf")
    assert exc.value.code == expected_code
    assert exc.value.stage == ProcessingStage.INTERCHANGE_PARSE
    assert exc.value.diagnostics.get("xliff_profile") == "2.1"
    assert "XLIFF 2.0" not in str(exc.value.message)


# ── Export-side attacks ─────────────────────────────────────────────────────


def _export_nodes(parsed, *, translated: dict[int, str] | None = None):
    from app.filters.docx.exporter import NodeExportInput

    translated = translated or {}
    nodes = []
    for node in parsed.nodes:
        segments = []
        statuses = []
        for seg in node.segments:
            target = translated.get(seg.ordinal, seg.initial_target)
            segments.append((seg.ordinal_in_node, 1 if target else 0, seg.source_text, target))
            statuses.append(seg.initial_status or "translated")
        nodes.append(
            NodeExportInput(
                node_id=node.structural_path,
                part_name=node.part_name,
                structural_path=node.structural_path,
                locator_json=node.locator_json,
                segments=segments,
                statuses=statuses,
            )
        )
    return nodes


def test_xliff21_export_refuses_tampered_its_content(tmp_path: Path) -> None:
    """A deliverable whose preserved ITS standoff content changed is refused, not shipped."""
    settings = _settings(tmp_path, "tamper.db")
    raw = its_rich_xliff21()
    root = etree.fromstring(raw)
    inventory = document_inventory(root)

    tampered = etree.fromstring(raw)
    for el in tampered.iter():
        if isinstance(el.tag, str) and etree.QName(el).localname == "locQualityIssue":
            el.set("locQualityIssueComment", "tampered by a middlebox")

    with pytest.raises(CatDomainError) as exc:
        _validate_export(
            etree.tostring(tampered, xml_declaration=True, encoding="UTF-8"),
            filename="tampered.xlf",
            settings=settings,
            expected_inventory=inventory,
            expected_targets={},
            rewritten_count=0,
            profile=PROFILE_21,
        )
    assert exc.value.code == DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED
    assert exc.value.diagnostics.get("differences")
    assert "XLIFF 2.1" in str(exc.value.message)


def test_xliff21_export_refuses_a_skeleton_that_is_no_longer_2_1(
    tmp_path: Path,
) -> None:
    """Export re-validates the *source* skeleton; a swapped file is refused, not rewritten."""
    settings = _settings(tmp_path, "skeleton.db")
    path = _write(tmp_path, "skeleton.xlf", basic_xliff21())
    parsed = _parse(tmp_path, basic_xliff21(), settings, name="skeleton.xlf")
    path.write_bytes(
        path.read_bytes().replace(b'version="2.1"', b'version="2.0"', 1)
    )
    with pytest.raises(CatDomainError) as exc:
        reconstruct_document_package(
            path,
            _export_nodes(parsed, translated={0: "نوی متن."}),
            detected_format="xliff21",
            filename=path.name,
            target_locale="fa-AF",
            settings=settings,
        )
    assert exc.value.code == DiagnosticErrorCode.XLIFF21_VERSION_UNSUPPORTED


def test_xliff21_export_refuses_to_drop_its_containers(tmp_path: Path) -> None:
    """Skeleton loss is detected structurally (foreign-content digest), not trusted."""
    settings = _settings(tmp_path, "loss.db")
    raw = its_rich_xliff21()
    root = etree.fromstring(raw)
    inventory = document_inventory(root)

    stripped = etree.fromstring(raw)
    for el in list(stripped.iter()):
        if isinstance(el.tag, str) and etree.QName(el).localname == "locQualityIssues":
            el.getparent().remove(el)
    with pytest.raises(CatDomainError) as exc:
        _validate_export(
            etree.tostring(stripped, xml_declaration=True, encoding="UTF-8"),
            filename="loss.xlf",
            settings=settings,
            expected_inventory=inventory,
            expected_targets={},
            rewritten_count=0,
            profile=PROFILE_21,
        )
    # Fail closed at whichever guard fires first: the 2.1 document constraints (a standoff
    # reference that no longer resolves) or the structural inventory comparison.
    assert exc.value.code in {
        DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
        DiagnosticErrorCode.XLIFF21_ITS_INVALID,
    }


def test_xliff21_translate_no_units_are_never_written(tmp_path: Path) -> None:
    """A translation supplied for protected content is ignored; the source stays verbatim."""
    settings = _settings(tmp_path, "protected.db")
    payload = protected_content_xliff21()
    path = _write(tmp_path, "protected.xlf", payload)
    parsed = _parse(tmp_path, payload, settings, name="protected.xlf")

    nodes = _export_nodes(parsed)
    # Attempt to smuggle a target into the protected unit by forcing every segment.
    nodes = [
        dataclasses.replace(
            node,
            segments=[
                (ordinal, 1, source, "متن دستکاری‌شده.")
                for ordinal, _rev, source, _target in node.segments
            ],
        )
        if not node.locator_json.get("translate", True)
        else node
        for node in nodes
    ]
    summary = reconstruct_document_package(
        path,
        nodes,
        detected_format="xliff21",
        filename=path.name,
        target_locale="fa-AF",
        settings=settings,
    )
    root = etree.fromstring(summary.output_bytes)
    ns = "{urn:oasis:names:tc:xliff:document:2.0}"
    protected = [u for u in root.iter(f"{ns}unit") if u.get("translate") == "no"]
    assert len(protected) == 1
    assert "".join(protected[0].itertext()) == "Protected unit content."
    assert "متن دستکاری‌شده." not in summary.output_bytes.decode("utf-8")


# ── BOM / declaration / encoding integrity ──────────────────────────────────


def test_xliff21_bom_and_declaration_survive_a_zero_change_export(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "bom.db")
    payload = bom_xliff21()
    assert payload.startswith(b"\xef\xbb\xbf")
    path = _write(tmp_path, "bom.xlf", payload)
    parsed = _parse(tmp_path, payload, settings, name="bom.xlf")
    summary = reconstruct_document_package(
        path,
        _export_nodes(parsed),
        detected_format="xliff21",
        filename=path.name,
        target_locale="fa-AF",
        settings=settings,
    )
    assert summary.output_bytes[:3] == b"\xef\xbb\xbf"
    assert summary.output_bytes[3:].lstrip().startswith(b"<?xml")
    assert summary.validation_report["no_op_byte_identical"] is True


def test_xliff21_changed_export_has_exactly_one_xml_declaration(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "decl.db")
    payload = basic_xliff21()
    path = _write(tmp_path, "decl.xlf", payload)
    parsed = _parse(tmp_path, payload, settings, name="decl.xlf")
    ordinals = [seg.ordinal for n in parsed.nodes for seg in n.segments]
    summary = reconstruct_document_package(
        path,
        _export_nodes(parsed, translated={ordinals[0]: "نوی متن."}),
        detected_format="xliff21",
        filename=path.name,
        target_locale="fa-AF",
        settings=settings,
    )
    assert summary.output_bytes.count(b"<?xml") == 1
    assert summary.output_bytes.startswith(b"<?xml")


# ── Fail-closed API behaviour: no partial records ───────────────────────────


@pytest.mark.parametrize(
    ("payload_fn", "expected_code"),
    [
        (its_dangling_ref_xliff21, "XLIFF21_ITS_INVALID"),
        (its_duplicate_xml_id_xliff21, "XLIFF21_DUPLICATE_XML_ID"),
        (
            change_tracking_missing_applies_to_xliff21,
            "XLIFF21_CHANGE_TRACKING_INVALID",
        ),
        (wrong_namespace_xliff21, "UNSUPPORTED_FORMAT_V1"),
        (version_22_xliff21, "XLIFF2_VERSION_UNSUPPORTED"),
    ],
)
def test_xliff21_api_upload_refusal_leaves_no_partial_records(
    tmp_path: Path, payload_fn, expected_code: str
) -> None:
    settings = _settings(tmp_path, f"api_{payload_fn.__name__}.db")
    app = create_app(settings)
    with TestClient(app) as client:
        project = client.post(
            "/api/v1/projects",
            json={"name": "XLIFF 2.1 Security", "source_locale": "en-US", "target_locale": "fa-AF"},
        )
        assert project.status_code in (200, 201), project.text
        project_id = project.json()["id"]

        upload = client.post(
            f"/api/v1/projects/{project_id}/documents",
            files={"file": ("payload.xlf", payload_fn(), XLIFF_MEDIA_TYPE)},
        )
        assert 400 <= upload.status_code < 500, upload.text
        assert upload.json()["error_code"] == expected_code

        with Session(app.state.db_manager.engine) as db:
            # Nothing about the rejected upload may be persisted: no document, no source
            # version, no model, no segments.
            assert db.scalar(select(func.count()).select_from(DocumentModel)) == 0
            assert db.scalar(select(func.count()).select_from(SourceFileVersion)) == 0
            assert db.scalar(select(func.count()).select_from(Segment)) == 0


def test_xliff21_rejected_upload_does_not_block_a_valid_one(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "api_recover.db")
    app = create_app(settings)
    with TestClient(app) as client:
        project = client.post(
            "/api/v1/projects",
            json={"name": "XLIFF 2.1 Recovery", "source_locale": "en-US", "target_locale": "fa-AF"},
        )
        project_id = project.json()["id"]
        bad = client.post(
            f"/api/v1/projects/{project_id}/documents",
            files={"file": ("bad.xlf", its_dangling_ref_xliff21(), XLIFF_MEDIA_TYPE)},
        )
        assert bad.status_code == 400

        good = client.post(
            f"/api/v1/projects/{project_id}/documents",
            files={"file": ("good.xlf", minimal_xliff21(), XLIFF_MEDIA_TYPE)},
        )
        assert good.status_code == 201, good.text
        assert good.json()["format"] == "xliff21"

        with Session(app.state.db_manager.engine) as db:
            assert db.scalar(select(func.count()).select_from(DocumentModel)) == 1
            assert db.scalar(select(func.count()).select_from(SourceFileVersion)) == 1
