"""Adversarial / security tests for the OASIS XLIFF 2.2 import and export path.

The threat model is the one the merged 2.0/2.1 profiles were built for, re-verified for the
2.2 workflow *including* the 2.2-only attack surface:

* **its own core namespace** — a document can be "XLIFF 2.x core" yet carry the other
  version's namespace, so cross-version confusion and mixed-namespace trees must be refused;
* **an enumerated ``@version``** (``2.0|2.1|2.2``) — a 2.2-namespace document can schema-
  validly declare an older version, and the raw value can be whitespace-padded, so the
  allow-list comparison must be exact and never normalised;
* **the ordered root content model** — modules sit at fixed root positions;
* **the new Plural/Gender/Select module** — cross-segment arity and per-selector typing;
* **``<note>/@ref``** — a fragment identifier resolved *inside* one unit;
* **the ITS Module with a new ITSM namespace**, and **Change Tracking**, which 2.2 removed.

Every refusal must be a **typed** ``CatDomainError`` carrying a stage, an HTTP status and
structured diagnostics, must never leak a filesystem path, and a failed upload must leave
**no partial database records** behind. Fixtures are synthetic
(``tests/fixtures/xliff22_factory.py``).
"""

from __future__ import annotations

from pathlib import Path

import pytest
from app.config import Settings
from app.db.models import DocumentModel, Segment, SourceFileVersion
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.filters.detector import detect_and_validate_document
from app.filters.registry import parse_document_package, reconstruct_document_package
from app.filters.xliff2.parser import parse_xliff2_document
from app.filters.xliff2.signature import document_inventory
from app.filters.xliff21.parser import parse_xliff21_document
from app.filters.xliff22.dialect import (
    _resolve_fragment,
    is_xml_nmtoken,
    iter_core,
)
from app.filters.xliff22.dialect import validate_root as validate_xliff22_root
from app.filters.xliff22.parser import parse_xliff22_document
from app.filters.xliff22.profile import PROFILE_22
from app.main import create_app
from fastapi.testclient import TestClient
from lxml import etree
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from tests.fixtures.xliff2_factory import basic_xliff2
from tests.fixtures.xliff21_factory import basic_xliff21
from tests.fixtures.xliff22_factory import (
    XLIFF22_NS,
    basic_xliff22,
    dangling_start_ref_end_only_xliff22,
    deep_groups_xliff22,
    doctype_xliff22,
    duplicate_segment_id_xliff22,
    duplicate_unit_id_xliff22,
    invalid_src_lang_xliff22,
    its_misplaced_xliff22,
    its_ref_unresolved_xliff22,
    its_version_invalid_xliff22,
    malformed_xliff22,
    many_units_xliff22,
    metadata_22_namespace_xliff22,
    missing_src_lang_xliff22,
    missing_version_xliff22,
    mixed_core_namespace_xliff22,
    no_file_xliff22,
    note_ref_absolute_full_path_xliff22,
    note_ref_absolute_missing_unit_xliff22,
    note_ref_bare_id_xliff22,
    note_ref_combining_mark_id_xliff22,
    note_ref_duplicate_file_prefix_xliff22,
    note_ref_duplicate_terminal_xliff22,
    note_ref_duplicate_unit_prefix_xliff22,
    note_ref_group_selector_outside_group_xliff22,
    note_ref_invalid_nmtoken_char_xliff22,
    note_ref_malformed_selector_xliff22,
    note_ref_missing_terminal_xliff22,
    note_ref_module_prefix_xliff22,
    note_ref_nested_group_outer_selector_xliff22,
    note_ref_nmtoken_punctuation_id_xliff22,
    note_ref_not_a_fragment_xliff22,
    note_ref_out_of_order_group_before_file_xliff22,
    note_ref_out_of_order_unit_before_file_xliff22,
    note_ref_out_of_unit_xliff22,
    note_ref_relative_inherits_all_xliff22,
    note_ref_relative_inherits_file_xliff22,
    note_ref_relative_inherits_unit_xliff22,
    note_ref_source_inline_xliff22,
    note_ref_terminal_not_last_xliff22,
    note_ref_to_note_xliff22,
    note_ref_to_target_inline_xliff22,
    note_ref_unregistered_prefix_xliff22,
    note_ref_unresolved_xliff22,
    note_ref_without_unit_xliff22,
    note_ref_wrong_file_xliff22,
    note_ref_wrong_group_xliff22,
    note_ref_wrong_unit_xliff22,
    note_ref_xliff22,
    padded_src_lang_xliff22,
    padded_version_xliff22,
    pgs_arity_mismatch_xliff22,
    pgs_attribute_wrong_element_xliff22,
    pgs_bad_numeric_xliff22,
    pgs_case_without_switch_xliff22,
    pgs_empty_switch_xliff22,
    pgs_icu_equals_spelling_xliff22,
    pgs_many_variants_xliff22,
    pgs_missing_colon_xliff22,
    pgs_module_element_xliff22,
    pgs_unknown_keyword_xliff22,
    prefixed_xliff22,
    root_metadata_before_notes_xliff22,
    root_metadata_duplicate_xliff22,
    root_notes_after_file_xliff22,
    root_notes_duplicate_xliff22,
    root_unknown_child_xliff22,
    source_xml_lang_mismatch_xliff22,
    targets_without_trg_lang_xliff22,
    unsupported_language_override_xliff22,
    vendor_inline_xliff22,
    weird_namespace_xliff22,
    wrong_namespace_xliff22,
    wrong_version_xliff22,
    xliff20_document,
    xliff21_document,
    xliff21_namespace_xliff22_version,
)

XLIFF_MEDIA_TYPE = "application/xliff+xml"


def _settings(tmp_path: Path, name: str = "xliff22_sec.db", **overrides) -> Settings:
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
    # A 2.2 refusal never mislabels the document it is talking about: the profile stamp is
    # 2.2 and the message either says "XLIFF 2.2" or does not name a version at all (a
    # mention of 2.0/2.1 is legitimate only as a *different* version).
    assert exc.diagnostics.get("xliff_profile") in (None, "2.2")
    assert not str(exc.message).startswith("XLIFF 2.0")
    assert not str(exc.message).startswith("XLIFF 2.1")
    # No filesystem leakage in the operator-facing message or the structured payload.
    rendered = f"{exc.message} {exc.recovery_hint} {exc.diagnostics}"
    assert "/tmp" not in rendered
    assert "Traceback" not in rendered


def _assert_refused(tmp_path: Path, payload: bytes, code: DiagnosticErrorCode, name="bad.xlf"):
    settings = _settings(tmp_path, f"{name}.db")
    with pytest.raises(CatDomainError) as exc:
        _parse(tmp_path, payload, settings, name=name)
    _assert_typed(exc.value, code)
    return exc.value


# ── XML-layer hardening (shared input path, re-verified for 2.2) ────────────────────────


def test_xliff22_rejects_doctype_and_external_entities(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, "xxe.xlf", doctype_xliff22())
    with pytest.raises(CatDomainError) as exc:
        detect_and_validate_document(path, "xxe.xlf", settings)
    assert exc.value.code == DiagnosticErrorCode.XML_ENTITY_OR_DTD_DISALLOWED
    assert exc.value.stage == ProcessingStage.XML_PARSE


def test_xliff22_rejects_entity_expansion_bomb(tmp_path: Path) -> None:
    payload = (
        b'<?xml version="1.0" encoding="utf-8"?>'
        b"<!DOCTYPE xliff ["
        b'<!ENTITY a "aaaaaaaaaa">'
        b'<!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;">'
        b'<!ENTITY c "&b;&b;&b;&b;&b;&b;&b;&b;&b;&b;">'
        b"]>"
        b'<xliff xmlns="urn:oasis:names:tc:xliff:document:2.2" version="2.2" srcLang="en-US">'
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


def test_xliff22_rejects_malformed_xml(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "malformed.db")
    path = _write(tmp_path, "malformed.xlf", malformed_xliff22())
    with pytest.raises(CatDomainError) as exc:
        detect_and_validate_document(path, "malformed.xlf", settings)
    assert exc.value.code == DiagnosticErrorCode.XML_MALFORMED


def test_xliff22_rejects_excessive_group_nesting(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "deep.db")
    with pytest.raises(CatDomainError) as exc:
        _parse(tmp_path, deep_groups_xliff22(40), settings, name="deep.xlf")
    assert exc.value.code == DiagnosticErrorCode.XLIFF2_LIMIT_EXCEEDED


# ── Namespace / version confusion ──────────────────────────────────────────────────────


def test_xliff22_rejects_the_shared_2_0_namespace(tmp_path: Path) -> None:
    """The 2.0/2.1 core namespace is not 2.2 content, even with ``version="2.2"``."""
    settings = _settings(tmp_path, "ns20.db")
    path = _write(tmp_path, "ns20.xlf", wrong_namespace_xliff22())
    # The 2.2 parser refuses it with the 2.2 namespace code...
    with pytest.raises(CatDomainError) as exc:
        parse_xliff22_document(
            path, "ns20.xlf", source_locale="en-US", target_locale="fa-AF", settings=settings
        )
    _assert_typed(exc.value, DiagnosticErrorCode.XLIFF22_CORE_NAMESPACE_UNSUPPORTED)
    assert exc.value.diagnostics["actual_namespace"] == (
        "urn:oasis:names:tc:xliff:document:2.0"
    )
    assert exc.value.diagnostics["expected_namespace"] == XLIFF22_NS
    assert exc.value.diagnostics["supported_versions"] == ["2.2"]
    # ...while the detector keeps its *unchanged* 2.0-namespace behaviour (that namespace
    # belongs to the 2.0/2.1 workflow, so the 2.0 version contract answers first).
    with pytest.raises(CatDomainError) as detected:
        detect_and_validate_document(path, "ns20.xlf", settings)
    assert detected.value.code == DiagnosticErrorCode.XLIFF2_VERSION_UNSUPPORTED


def test_xliff22_rejects_a_foreign_namespace_claiming_2_2(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "foreign.db")
    path = _write(tmp_path, "foreign.xlf", weird_namespace_xliff22())
    with pytest.raises(CatDomainError) as exc:
        parse_xliff22_document(
            path,
            "foreign.xlf",
            source_locale="en-US",
            target_locale="fa-AF",
            settings=settings,
        )
    _assert_typed(exc.value, DiagnosticErrorCode.XLIFF22_NAMESPACE_MISMATCH)
    assert exc.value.diagnostics["namespace_kind"] == "vendor"


def test_xliff22_rejects_a_2_0_namespace_document_with_2_2_version(tmp_path: Path) -> None:
    """The classic 2.1-era confusion: shared namespace + a 2.2 version string."""
    settings = _settings(tmp_path, "confused.db")
    path = _write(tmp_path, "confused.xlf", xliff21_namespace_xliff22_version())
    # The 2.0/2.1 path refuses it (it is not a 2.0 document), and the 2.2 path refuses it too.
    with pytest.raises(CatDomainError) as exc:
        detect_and_validate_document(path, "confused.xlf", settings)
    assert exc.value.code == DiagnosticErrorCode.XLIFF2_VERSION_UNSUPPORTED
    with pytest.raises(CatDomainError) as exc22:
        parse_xliff22_document(
            path,
            "confused.xlf",
            source_locale="en-US",
            target_locale="fa-AF",
            settings=settings,
        )
    assert exc22.value.code == DiagnosticErrorCode.XLIFF22_CORE_NAMESPACE_UNSUPPORTED


@pytest.mark.parametrize("version", ["2.0", "2.1", "2.3", "2", "2.2.0", ""])
def test_xliff22_rejects_any_version_that_is_not_exactly_2_2(
    tmp_path: Path, version: str
) -> None:
    """The 2.2 XSD enumerates ``2.0|2.1|2.2``; only the exact 2.2 value may enter this profile."""
    exc = _assert_refused(
        tmp_path,
        wrong_version_xliff22(version),
        DiagnosticErrorCode.XLIFF22_VERSION_UNSUPPORTED,
        name=f"ver-{version or 'empty'}.xlf",
    )
    assert exc.diagnostics["declared_version_raw"] == version
    assert exc.diagnostics["expected_version"] == "2.2"
    assert exc.diagnostics["normalisation_applied"] is False


@pytest.mark.parametrize("version", [" 2.2", "2.2 ", " 2.2 ", "  2.2  "])
def test_xliff22_rejects_whitespace_padded_versions_and_preserves_the_raw_value(
    tmp_path: Path, version: str
) -> None:
    """No ``strip()``: a padded version is refused, with the raw value kept for the operator."""
    exc = _assert_refused(
        tmp_path,
        padded_version_xliff22(version),
        DiagnosticErrorCode.XLIFF22_VERSION_UNSUPPORTED,
        name="padded.xlf",
    )
    assert exc.diagnostics["declared_version_raw"] == version
    assert exc.diagnostics["declared_version_trimmed"] == "2.2"
    assert exc.diagnostics["whitespace_only_mismatch"] is True
    assert "differs from '2.2' only by surrounding whitespace" in str(exc.message)


def test_xliff22_rejects_a_missing_version(tmp_path: Path) -> None:
    exc = _assert_refused(
        tmp_path,
        missing_version_xliff22(),
        DiagnosticErrorCode.XLIFF22_VERSION_UNSUPPORTED,
        name="noversion.xlf",
    )
    assert exc.diagnostics["declared_version_raw"] == ""


def test_xliff22_rejects_a_mixed_core_namespace_tree(tmp_path: Path) -> None:
    """Namespace confusion: a 2.0 ``<file>`` inside a 2.2 root."""
    exc = _assert_refused(
        tmp_path,
        mixed_core_namespace_xliff22(),
        DiagnosticErrorCode.XLIFF22_NAMESPACE_MISMATCH,
        name="mixed.xlf",
    )
    assert exc.diagnostics["root_namespace"] == XLIFF22_NS
    assert exc.diagnostics["expected_namespace"] == XLIFF22_NS


def test_xliff22_parser_refuses_a_genuine_2_0_document(tmp_path: Path) -> None:
    """A 2.0 document handed straight to the 2.2 parser is refused, not reinterpreted."""
    settings = _settings(tmp_path, "direct20.db")
    path = _write(tmp_path, "v20.xlf", xliff20_document())
    with pytest.raises(CatDomainError) as exc:
        parse_xliff22_document(
            path, "v20.xlf", source_locale="en-US", target_locale="fa-AF", settings=settings
        )
    assert exc.value.code == DiagnosticErrorCode.XLIFF22_CORE_NAMESPACE_UNSUPPORTED
    assert exc.value.diagnostics["xliff_profile"] == "2.2"


def test_xliff22_parser_refuses_a_genuine_2_1_document(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "direct21.db")
    path = _write(tmp_path, "v21.xlf", xliff21_document())
    with pytest.raises(CatDomainError) as exc:
        parse_xliff22_document(
            path, "v21.xlf", source_locale="en-US", target_locale="fa-AF", settings=settings
        )
    assert exc.value.code == DiagnosticErrorCode.XLIFF22_CORE_NAMESPACE_UNSUPPORTED


def test_xliff21_parser_still_refuses_a_2_2_document(tmp_path: Path) -> None:
    """The 2.1 contract is unchanged: 2.2 is refused, never imported as 2.1 content."""
    settings = _settings(tmp_path, "direct22.db")
    path = _write(tmp_path, "v22.xlf", basic_xliff22())
    with pytest.raises(CatDomainError) as exc:
        parse_xliff21_document(
            path, "v22.xlf", source_locale="en-US", target_locale="fa-AF", settings=settings
        )
    assert exc.value.code == DiagnosticErrorCode.XLIFF21_CORE_NAMESPACE_UNSUPPORTED
    # And the 2.0 profile refuses it as well (no permissive fallthrough).
    with pytest.raises(CatDomainError) as exc20:
        parse_xliff2_document(
            path,
            "v22.xlf",
            source_locale="en-US",
            target_locale="fa-AF",
            settings=_settings(tmp_path, "direct22b.db"),
        )
    assert exc20.value.code in {
        DiagnosticErrorCode.XLIFF2_NAMESPACE_MISMATCH,
        DiagnosticErrorCode.XLIFF2_MALFORMED,
    }


def test_xliff22_detector_keeps_routing_2_0_and_2_1_documents(tmp_path: Path) -> None:
    """Cross-version routing: the 2.2 dispatch must not shadow the 2.0/2.1 profiles."""
    settings = _settings(tmp_path, "routing.db")
    path20 = _write(tmp_path, "v20.xlf", basic_xliff2())
    path21 = _write(tmp_path, "v21.xlf", basic_xliff21())
    path22 = _write(tmp_path, "v22.xlf", basic_xliff22())
    assert detect_and_validate_document(path20, "v20.xlf", settings).detected_format == "xliff2"
    assert (
        detect_and_validate_document(path21, "v21.xlf", settings).detected_format == "xliff21"
    )
    assert (
        detect_and_validate_document(path22, "v22.xlf", settings).detected_format == "xliff22"
    )


def test_xliff22_root_validator_is_callable_without_the_detector(tmp_path: Path) -> None:
    """The parser- and exporter-boundary gate is the same function the detector uses."""
    with pytest.raises(CatDomainError) as exc:
        validate_xliff22_root(etree.fromstring(wrong_namespace_xliff22()), "direct.xlf")
    assert exc.value.code == DiagnosticErrorCode.XLIFF22_CORE_NAMESPACE_UNSUPPORTED
    assert validate_xliff22_root(etree.fromstring(basic_xliff22()), "ok.xlf") == "2.2"


# ── Root content model ─────────────────────────────────────────────────────────────────


def test_xliff22_rejects_notes_after_file(tmp_path: Path) -> None:
    exc = _assert_refused(
        tmp_path,
        root_notes_after_file_xliff22(),
        DiagnosticErrorCode.XLIFF22_ROOT_STRUCTURE_INVALID,
        name="order.xlf",
    )
    assert exc.diagnostics["allowed_root_children"] == ["notes?", "mda:metadata?", "file+"]


def test_xliff22_rejects_metadata_before_notes(tmp_path: Path) -> None:
    _assert_refused(
        tmp_path,
        root_metadata_before_notes_xliff22(),
        DiagnosticErrorCode.XLIFF22_ROOT_STRUCTURE_INVALID,
        name="order2.xlf",
    )


def test_xliff22_rejects_duplicate_root_notes(tmp_path: Path) -> None:
    _assert_refused(
        tmp_path,
        root_notes_duplicate_xliff22(),
        DiagnosticErrorCode.XLIFF22_ROOT_STRUCTURE_INVALID,
        name="dupnotes.xlf",
    )


def test_xliff22_rejects_duplicate_root_metadata(tmp_path: Path) -> None:
    _assert_refused(
        tmp_path,
        root_metadata_duplicate_xliff22(),
        DiagnosticErrorCode.XLIFF22_ROOT_STRUCTURE_INVALID,
        name="dupmeta.xlf",
    )


def test_xliff22_rejects_an_unknown_root_child(tmp_path: Path) -> None:
    exc = _assert_refused(
        tmp_path,
        root_unknown_child_xliff22(),
        DiagnosticErrorCode.XLIFF22_ROOT_STRUCTURE_INVALID,
        name="rootchild.xlf",
    )
    assert exc.diagnostics["namespace_kind"] == "vendor"


def test_xliff22_rejects_a_document_without_files(tmp_path: Path) -> None:
    exc = _assert_refused(
        tmp_path,
        no_file_xliff22(),
        DiagnosticErrorCode.XLIFF22_ROOT_STRUCTURE_INVALID,
        name="nofile.xlf",
    )
    assert exc.diagnostics["min_occurs"] == 1


def test_xliff22_metadata_2_2_namespace_is_not_the_metadata_module(tmp_path: Path) -> None:
    """2.2 defines no ``metadata:2.2``; an undefined namespace has no root position."""
    _assert_refused(
        tmp_path,
        metadata_22_namespace_xliff22(),
        DiagnosticErrorCode.XLIFF22_ROOT_STRUCTURE_INVALID,
        name="meta22.xlf",
    )


# ── Language declarations ──────────────────────────────────────────────────────────────


def test_xliff22_rejects_a_missing_src_lang(tmp_path: Path) -> None:
    _assert_refused(
        tmp_path,
        missing_src_lang_xliff22(),
        DiagnosticErrorCode.XLIFF22_LANGUAGE_DECLARATION_MISMATCH,
        name="nosrc.xlf",
    )


def test_xliff22_rejects_an_invalid_src_lang(tmp_path: Path) -> None:
    _assert_refused(
        tmp_path,
        invalid_src_lang_xliff22(),
        DiagnosticErrorCode.XLIFF22_LANGUAGE_TAG_INVALID,
        name="badsrc.xlf",
    )


def test_xliff22_rejects_a_padded_src_lang(tmp_path: Path) -> None:
    """Language values are checked as declared, never trimmed into validity."""
    exc = _assert_refused(
        tmp_path,
        padded_src_lang_xliff22(),
        DiagnosticErrorCode.XLIFF22_LANGUAGE_TAG_INVALID,
        name="paddedsrc.xlf",
    )
    assert exc.diagnostics["declared_value_raw"] == " en "


def test_xliff22_rejects_targets_without_trg_lang(tmp_path: Path) -> None:
    exc = _assert_refused(
        tmp_path,
        targets_without_trg_lang_xliff22(),
        DiagnosticErrorCode.XLIFF22_TARGET_LANGUAGE_REQUIRED,
        name="notrg.xlf",
    )
    assert exc.diagnostics["has_target_elements"] is True


def test_xliff22_rejects_a_source_xml_lang_mismatch(tmp_path: Path) -> None:
    _assert_refused(
        tmp_path,
        source_xml_lang_mismatch_xliff22(),
        DiagnosticErrorCode.XLIFF22_LANGUAGE_DECLARATION_MISMATCH,
        name="srclang.xlf",
    )


def test_xliff22_rejects_a_target_xml_lang_mismatch(tmp_path: Path) -> None:
    _assert_refused(
        tmp_path,
        unsupported_language_override_xliff22(),
        DiagnosticErrorCode.XLIFF22_LANGUAGE_DECLARATION_MISMATCH,
        name="trglang.xlf",
    )


# ── Plural / Gender / Select ──────────────────────────────────────────────────────────


def test_xliff22_rejects_an_unknown_selector_keyword(tmp_path: Path) -> None:
    exc = _assert_refused(
        tmp_path,
        pgs_unknown_keyword_xliff22(),
        DiagnosticErrorCode.XLIFF22_PGS_INVALID,
        name="pgs_kw.xlf",
    )
    assert exc.diagnostics["reason"] == "switch_keyword_unknown"
    assert exc.diagnostics["allowed_keywords"] == ["plural", "ordinal", "gender", "select"]


def test_xliff22_rejects_a_switch_item_without_a_colon(tmp_path: Path) -> None:
    exc = _assert_refused(
        tmp_path,
        pgs_missing_colon_xliff22(),
        DiagnosticErrorCode.XLIFF22_PGS_INVALID,
        name="pgs_colon.xlf",
    )
    assert exc.diagnostics["reason"] == "switch_item_not_keyword_colon_variable"


def test_xliff22_rejects_an_empty_switch(tmp_path: Path) -> None:
    exc = _assert_refused(
        tmp_path,
        pgs_empty_switch_xliff22(),
        DiagnosticErrorCode.XLIFF22_PGS_INVALID,
        name="pgs_empty.xlf",
    )
    assert exc.diagnostics["reason"] == "switch_empty"


def test_xliff22_rejects_a_case_arity_mismatch(tmp_path: Path) -> None:
    """§4.9.5.2: the number of ``switch`` selectors MUST match the ``case`` tuple length."""
    exc = _assert_refused(
        tmp_path,
        pgs_arity_mismatch_xliff22(),
        DiagnosticErrorCode.XLIFF22_PGS_INVALID,
        name="pgs_arity.xlf",
    )
    assert exc.diagnostics["reason"] == "case_arity_mismatch"
    assert exc.diagnostics["expected_arity"] == 2
    assert exc.diagnostics["actual_arity"] == 1


def test_xliff22_rejects_a_case_value_incompatible_with_its_selector(tmp_path: Path) -> None:
    exc = _assert_refused(
        tmp_path,
        pgs_bad_numeric_xliff22(),
        DiagnosticErrorCode.XLIFF22_PGS_INVALID,
        name="pgs_badnum.xlf",
    )
    assert exc.diagnostics["reason"] == "case_value_incompatible_with_selector"
    assert exc.diagnostics["selector_keyword"] == "plural"
    assert exc.diagnostics["case_value"] == "lots"


def test_xliff22_rejects_the_icu_equals_spelling(tmp_path: Path) -> None:
    """``=0`` is ICU MessageFormat syntax, not part of the module's value space."""
    exc = _assert_refused(
        tmp_path,
        pgs_icu_equals_spelling_xliff22(),
        DiagnosticErrorCode.XLIFF22_PGS_INVALID,
        name="pgs_icu.xlf",
    )
    assert exc.diagnostics["case_value"] == "=0"


def test_xliff22_rejects_a_case_without_a_switch(tmp_path: Path) -> None:
    exc = _assert_refused(
        tmp_path,
        pgs_case_without_switch_xliff22(),
        DiagnosticErrorCode.XLIFF22_PGS_INVALID,
        name="pgs_dangling.xlf",
    )
    assert exc.diagnostics["reason"] == "case_without_switch"


def test_xliff22_rejects_a_pgs_module_element(tmp_path: Path) -> None:
    """§4.9.4 "Module Elements: None" — the module contributes attributes only."""
    exc = _assert_refused(
        tmp_path,
        pgs_module_element_xliff22(),
        DiagnosticErrorCode.XLIFF22_PGS_INVALID,
        name="pgs_elem.xlf",
    )
    assert exc.diagnostics["reason"] == "module_element_not_defined"


def test_xliff22_rejects_a_pgs_attribute_on_the_wrong_element(tmp_path: Path) -> None:
    exc = _assert_refused(
        tmp_path,
        pgs_attribute_wrong_element_xliff22(),
        DiagnosticErrorCode.XLIFF22_PGS_INVALID,
        name="pgs_place.xlf",
    )
    assert exc.diagnostics["reason"] == "attribute_wrong_element"
    assert exc.diagnostics["allowed_placement"] == {
        "pgs:switch": "unit",
        "pgs:case": "segment",
    }


def test_xliff22_enforces_the_per_unit_variant_ceiling(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "pgs_limit.db", max_xliff22_pgs_variants=5)
    path = _write(tmp_path, "pgs_limit.xlf", pgs_many_variants_xliff22(6))
    with pytest.raises(CatDomainError) as exc:
        parse_document_package(
            path,
            "pgs_limit.xlf",
            source_locale="en-US",
            target_locale="fa-AF",
            settings=settings,
        )
    assert exc.value.code == DiagnosticErrorCode.XLIFF22_LIMIT_EXCEEDED
    assert exc.value.http_status == 413
    assert exc.value.diagnostics["limit_name"] == "max_xliff22_pgs_variants"
    assert exc.value.diagnostics["variants"] == 6

    # The same document is accepted when the ceiling is raised.
    ok_settings = _settings(tmp_path, "pgs_limit_ok.db", max_xliff22_pgs_variants=10)
    parsed = _parse(tmp_path, pgs_many_variants_xliff22(6), ok_settings, name="pgs_ok.xlf")
    assert parsed.stats["xliff22"]["pgs_variants"] == 6


# ── note/@ref ─────────────────────────────────────────────────────────────────────────


def test_xliff22_rejects_an_unresolved_note_ref(tmp_path: Path) -> None:
    exc = _assert_refused(
        tmp_path,
        note_ref_unresolved_xliff22(),
        DiagnosticErrorCode.XLIFF22_NOTE_REF_INVALID,
        name="noteref.xlf",
    )
    assert exc.diagnostics["declared_ref"] == "#nope"
    assert exc.diagnostics["reason"] == "unresolved"
    assert exc.diagnostics["scope"] == "enclosing <unit>"


def test_xliff22_rejects_a_note_ref_pointing_outside_the_unit(tmp_path: Path) -> None:
    exc = _assert_refused(
        tmp_path,
        note_ref_out_of_unit_xliff22(),
        DiagnosticErrorCode.XLIFF22_NOTE_REF_INVALID,
        name="noteref_out.xlf",
    )
    assert exc.diagnostics["reason"] == "unresolved"
    assert exc.diagnostics["unit_id"] == "u1"


def test_xliff22_rejects_a_note_ref_to_a_note(tmp_path: Path) -> None:
    exc = _assert_refused(
        tmp_path,
        note_ref_to_note_xliff22(),
        DiagnosticErrorCode.XLIFF22_NOTE_REF_INVALID,
        name="noteref_note.xlf",
    )
    assert exc.diagnostics["reason"] == "references_note_or_data"


def test_xliff22_rejects_a_file_level_note_ref(tmp_path: Path) -> None:
    exc = _assert_refused(
        tmp_path,
        note_ref_without_unit_xliff22(),
        DiagnosticErrorCode.XLIFF22_NOTE_REF_INVALID,
        name="noteref_file.xlf",
    )
    assert exc.diagnostics["reason"] == "no_enclosing_unit"


# ── Fragment identification: the *whole* expression (Part 2 §2.1–§2.3) ────────────────
#
# §2 Constraint 2: "There MUST NOT be two identical prefixes in the expression."
# §2 Constraint 3: "the following selectors MUST be declared in this order: file selector,
#                   group selector and unit selector."
# §2 Constraint 4: exactly one module/note/segment/ignorable/source-inline/target-inline/data
#                   selector, and "The one used MUST be the last selector".
# §2.1: ``f``/``g``/``u`` name real ``<file>``/``<group>``/``<unit>`` ids.
# §2.3: an expression without a leading ``/`` is relative and inherits the omitted
#       unit/group/file selectors from the enclosing elements.
#
# These cases exist because a resolver that only validates the *last* selector accepts
# ``#f=wrong/u=u1/s1``, ``#u=u1/f=f1/s1`` and ``#f=f1/f=f1/u=u1/s1`` — all non-conformant.


_NOTE_REF = DiagnosticErrorCode.XLIFF22_NOTE_REF_INVALID


@pytest.mark.parametrize(
    ("payload_fn", "reason", "expected"),
    [
        # §2.1 — a declared ancestor selector that does not name the real ancestry.
        (
            note_ref_wrong_file_xliff22,
            "file_selector_mismatch",
            {"declared_file": "f_other", "enclosing_file": "f1"},
        ),
        (
            note_ref_wrong_group_xliff22,
            "group_selector_mismatch",
            {"declared_group": "g_other", "enclosing_groups": ["g1"]},
        ),
        (
            note_ref_group_selector_outside_group_xliff22,
            "group_selector_outside_enclosing_group",
            {"declared_group": "g1"},
        ),
        (
            note_ref_wrong_unit_xliff22,
            "unit_selector_mismatch",
            {"declared_unit": "u_other", "enclosing_unit": "u1"},
        ),
    ],
)
def test_xliff22_note_ref_rejects_a_wrong_ancestor_selector(
    tmp_path: Path, payload_fn, reason: str, expected: dict
) -> None:
    """A wrong file/group/unit id in an earlier selector never resolves."""
    exc = _assert_refused(
        tmp_path, payload_fn(), _NOTE_REF, name=f"ref_{payload_fn.__name__}.xlf"
    )
    assert exc.diagnostics["reason"] == reason
    for key, value in expected.items():
        assert exc.diagnostics[key] == value
    # The expression is reported whole, not just the selector that failed.
    assert exc.diagnostics["selectors"]
    assert exc.diagnostics["scope"] == "enclosing <unit>"


@pytest.mark.parametrize(
    ("payload_fn", "reason", "expected"),
    [
        (
            note_ref_duplicate_file_prefix_xliff22,
            "duplicate_prefix",
            {"duplicate_prefix": "f", "selector_prefixes": ["f", "f", "u"]},
        ),
        (
            note_ref_duplicate_unit_prefix_xliff22,
            "duplicate_prefix",
            {"duplicate_prefix": "u", "selector_prefixes": ["u", "u"]},
        ),
        (
            note_ref_out_of_order_unit_before_file_xliff22,
            "selectors_out_of_order",
            {"ancestor_selectors": ["u", "f"], "required_order": ["f", "g", "u"]},
        ),
        (
            note_ref_out_of_order_group_before_file_xliff22,
            "selectors_out_of_order",
            {"ancestor_selectors": ["g", "f", "u"]},
        ),
    ],
)
def test_xliff22_note_ref_rejects_duplicate_or_misordered_ancestor_selectors(
    tmp_path: Path, payload_fn, reason: str, expected: dict
) -> None:
    """§2: no duplicate prefixes, and f → g → u in exactly that order."""
    exc = _assert_refused(
        tmp_path, payload_fn(), _NOTE_REF, name=f"ref_{payload_fn.__name__}.xlf"
    )
    assert exc.diagnostics["reason"] == reason
    for key, value in expected.items():
        assert exc.diagnostics[key] == value


@pytest.mark.parametrize(
    ("payload_fn", "reason", "expected"),
    [
        (
            note_ref_duplicate_terminal_xliff22,
            "multiple_terminal_selectors",
            {"terminal_selectors": ["", ""]},
        ),
        (
            note_ref_terminal_not_last_xliff22,
            "terminal_selector_not_last",
            {"terminal_selector": "", "terminal_id": "s1", "position": 0, "selector_count": 2},
        ),
        (
            note_ref_missing_terminal_xliff22,
            "missing_terminal_selector",
            {"ancestor_selectors": ["f", "u"]},
        ),
        (
            note_ref_absolute_missing_unit_xliff22,
            "absolute_reference_missing_ancestor_selector",
            {"absolute": True, "missing_selectors": ["u"]},
        ),
        (
            note_ref_module_prefix_xliff22,
            "references_module_element",
            {"selector_prefix": "mda"},
        ),
        (
            note_ref_unregistered_prefix_xliff22,
            "unregistered_selector_prefix",
            {"selector_prefix": "zz"},
        ),
    ],
)
def test_xliff22_note_ref_rejects_invalid_terminal_selectors(
    tmp_path: Path, payload_fn, reason: str, expected: dict
) -> None:
    """Exactly one terminal selector, it must be last, and it must be a note-ref target."""
    exc = _assert_refused(
        tmp_path, payload_fn(), _NOTE_REF, name=f"ref_{payload_fn.__name__}.xlf"
    )
    assert exc.diagnostics["reason"] == reason
    for key, value in expected.items():
        assert exc.diagnostics[key] == value


@pytest.mark.parametrize(
    ("payload_fn", "reason"),
    [
        (note_ref_malformed_selector_xliff22, "empty_selector"),
        (note_ref_not_a_fragment_xliff22, "not_a_fragment_identifier"),
    ],
)
def test_xliff22_note_ref_rejects_a_malformed_expression(
    tmp_path: Path, payload_fn, reason: str
) -> None:
    """A malformed or non-fragment expression is refused lexically, never half-parsed."""
    exc = _assert_refused(
        tmp_path, payload_fn(), _NOTE_REF, name=f"ref_{payload_fn.__name__}.xlf"
    )
    assert exc.diagnostics["reason"] == reason
    assert exc.diagnostics["declared_ref"]


@pytest.mark.parametrize(
    ("payload_fn", "name"),
    [
        # §2.3 relative forms: every omitted selector is inherited from the enclosing element.
        (note_ref_relative_inherits_unit_xliff22, "rel_unit.xlf"),
        (note_ref_relative_inherits_file_xliff22, "rel_file.xlf"),
        (note_ref_relative_inherits_all_xliff22, "rel_all.xlf"),
        (note_ref_bare_id_xliff22, "rel_bare.xlf"),
        # §2/§2.1 absolute form with every ancestor selector declared, in order.
        (note_ref_absolute_full_path_xliff22, "abs_full.xlf"),
        # An outer ancestor group is a truthful ancestor selector.
        (note_ref_nested_group_outer_selector_xliff22, "nested_group.xlf"),
        # §2.1 source- and target-inline selectors.
        (note_ref_source_inline_xliff22, "src_inline.xlf"),
        (note_ref_to_target_inline_xliff22, "tgt_inline.xlf"),
    ],
)
def test_xliff22_note_ref_accepts_truthful_expressions(
    tmp_path: Path, payload_fn, name: str
) -> None:
    """Full-expression validation must not reject conformant references."""
    settings = _settings(tmp_path, f"{name}.db")
    parsed = _parse(tmp_path, payload_fn(), settings, name=name)
    assert parsed.stats["xliff22"]["note_refs"] == 1


@pytest.mark.parametrize(
    ("ref", "side", "local", "reason"),
    [
        # §2.1: a bare id addresses a <segment>, an <ignorable> or an inline element in
        # <source>; ``t=`` addresses the matching inline element in <target>.
        ("#t=1", "target", "ph", "target-inline"),
        ("#m1", "source", "mrk", "source-inline"),
    ],
)
def test_xliff22_note_ref_t_inline_selectors_are_side_aware(
    ref: str, side: str, local: str, reason: str
) -> None:
    """The resolver returns the element on the *requested* side, never the first id match."""
    payload = (
        note_ref_to_target_inline_xliff22()
        if side == "target"
        else note_ref_source_inline_xliff22()
    )
    root = etree.fromstring(payload)
    unit = next(iter_core(root, "unit"))
    assert unit is not None
    resolved, resolved_reason, detail = _resolve_fragment(root, unit, ref)
    assert resolved is not None, resolved_reason
    assert resolved_reason == reason
    assert etree.QName(resolved).localname == local
    in_target = any(
        etree.QName(ancestor).localname == "target"
        for ancestor in resolved.iterancestors()
    )
    assert in_target is (side == "target")
    assert detail["absolute"] is False
    assert detail["selectors"] == [ref.lstrip("#")]


# The `NMTOKEN` production is XML 1.0 (Fifth Edition) §2.3 [7]/[4]/[4a], restated here
# **independently** of the implementation so the two definitions can be compared.
_XML_NAME_START_RANGES = (
    (0x3A, 0x3A), (0x41, 0x5A), (0x5F, 0x5F), (0x61, 0x7A),
    (0xC0, 0xD6), (0xD8, 0xF6), (0xF8, 0x2FF), (0x370, 0x37D), (0x37F, 0x1FFF),
    (0x200C, 0x200D), (0x2070, 0x218F), (0x2C00, 0x2FEF), (0x3001, 0xD7FF),
    (0xF900, 0xFDCF), (0xFDF0, 0xFFFD), (0x10000, 0xEFFFF),
)
_XML_NAME_CHAR_RANGES = _XML_NAME_START_RANGES + (
    (0x2D, 0x2D), (0x2E, 0x2E), (0x30, 0x39), (0xB7, 0xB7), (0x300, 0x36F), (0x203F, 0x2040)
)


def _is_name_char(cp: int) -> bool:
    return any(low <= cp <= high for low, high in _XML_NAME_CHAR_RANGES)


def _nmtoken_boundaries() -> list[int]:
    """Every range edge, plus its neighbours, so an off-by-one cannot pass unnoticed."""
    codes: set[int] = set()
    for low, high in _XML_NAME_CHAR_RANGES:
        for edge in (low, high):
            codes.update({edge - 1, edge, edge + 1})
    return sorted(code for code in codes if 0 <= code <= 0x10FFFF)


def test_xliff22_fragment_nmtoken_is_the_exact_xml_production() -> None:
    """The selector character set is XML's ``NameChar``, not a language-specific approximation.

    Part 2 §2 types ``<prefix>``/``<id>`` as ``NMTOKEN``. Python's ``\\w`` is *not* that set: it
    rejects combining marks (legal ``NameChar``, and required for Persian/Arabic/Devanagari
    identifiers) and accepts characters XML excludes (``U+00AA``, ``U+00B2``). Every range edge of
    the production is checked against an independently written predicate.
    """
    offenders = [
        f"U+{cp:04X}"
        for cp in _nmtoken_boundaries()
        if is_xml_nmtoken(chr(cp)) != _is_name_char(cp)
    ]
    assert offenders == [], f"NMTOKEN set disagrees with XML 1.0 NameChar at {offenders}"

    accepted = {
        "s1": "letters and digits",
        "1": "a digit may start an NMTOKEN",
        "-x": "leading hyphen",
        ".x": "leading dot",
        ":x": "leading colon",
        "my:elem": "colon inside",
        "a\u0301": "combining acute",
        "\u0645\u064e": "Arabic letter + fatha",
        "\u0915\u093c": "Devanagari ka + nukta",
        "\u00b7": "middle dot",
        "\u203f": "undertie",
        "\u4e2d\u6587": "CJK",
    }
    for value, why in accepted.items():
        assert is_xml_nmtoken(value), f"{value!r} ({why}) must be a valid NMTOKEN"

    rejected = {
        "": "empty",
        "a b": "space",
        "a\tb": "tab",
        "a/b": "selector separator",
        "a=b": "prefix separator",
        "#a": "fragment marker",
        "\u037e": "U+037E Greek question mark (excluded by the #x370-#x37D / #x37F gap)",
        "\u00aa": "U+00AA (matched by Python \\w, not a NameChar)",
        "\u00b2": "U+00B2 (matched by Python \\w, not a NameChar)",
        "\ufffe": "U+FFFE (not in the production)",
        "\uffff": "U+FFFF (not in the production)",
    }
    for value, why in rejected.items():
        assert not is_xml_nmtoken(value), f"{value!r} ({why}) must not be a valid NMTOKEN"


@pytest.mark.parametrize(
    ("payload_fn", "name"),
    [
        # A combining mark inside an identifier: refused by a ``\w``-based approximation,
        # required here because Part 2 §2 types <id> as NMTOKEN.
        (note_ref_combining_mark_id_xliff22, "combining.xlf"),
        # ``.``, ``-`` and digits are NameChars that are not letters.
        (note_ref_nmtoken_punctuation_id_xliff22, "punctuation.xlf"),
    ],
)
def test_xliff22_note_ref_accepts_nmtoken_identifiers(
    tmp_path: Path, payload_fn, name: str
) -> None:
    settings = _settings(tmp_path, f"{name}.db")
    parsed = _parse(tmp_path, payload_fn(), settings, name=name)
    assert parsed.stats["xliff22"]["note_refs"] == 1
    # The reference also survives a byte-identical no-op export.
    summary = _export(tmp_path / name, parsed, settings)
    assert summary.output_bytes == payload_fn()


def test_xliff22_note_ref_rejects_a_non_nmtoken_character(tmp_path: Path) -> None:
    r"""``U+00AA`` is matched by Python's ``\w`` but is not an XML ``NameChar``."""
    exc = _assert_refused(
        tmp_path, note_ref_invalid_nmtoken_char_xliff22(), _NOTE_REF, name="nmtoken_bad.xlf"
    )
    assert exc.diagnostics["reason"] == "malformed_selector"
    assert exc.diagnostics["selector"] == "\u00aa1"


@pytest.mark.parametrize("bad", ["#a b", "#a\tb", "#a=b=c", "#a#b"])
def test_xliff22_note_ref_rejects_other_non_nmtoken_selectors(bad: str) -> None:
    """Whitespace, extra separators and the fragment marker itself are not NMTOKEN characters."""
    payload = (
        f'<unit xmlns="{XLIFF22_NS}" id="u1"><notes><note ref="{bad}">x</note></notes>'
        "<segment id=\"s1\"><source>A</source></segment></unit>"
    ).encode()
    root = etree.fromstring(payload)
    resolved, reason, detail = _resolve_fragment(root, root, bad)
    assert resolved is None
    assert reason in {"malformed_selector", "empty_selector"}, (reason, detail)


def test_xliff22_note_ref_ambiguity_is_refused_not_guessed() -> None:
    """Defence in depth: an id collision inside one unit must not resolve to an arbitrary node.

    Part 1 §3.3.1.21 makes these ids unique within the unit, and the importer rejects a
    duplicate id before it reaches the resolver — but the resolver is also used at the export
    boundary, so it refuses an ambiguous match instead of silently choosing the first one.
    """
    payload = (
        f'<unit xmlns="{XLIFF22_NS}" id="u1"><segment id="clash">'
        "<source><mrk id=\"clash\">term</mrk></source></segment></unit>"
    ).encode()
    root = etree.fromstring(payload)
    resolved, reason, detail = _resolve_fragment(root, root, "#clash")
    assert resolved is None
    assert reason == "ambiguous_reference"
    assert detail["terminal_id"] == "clash"
    assert detail["matched_elements"] == ["segment", "mrk"]


def test_xliff22_export_refuses_a_skeleton_with_a_wrong_ancestor_selector(
    tmp_path: Path,
) -> None:
    """The exporter re-validates the whole expression, not just the final selector."""
    settings = _settings(tmp_path, "ref_export.db")
    parsed = _parse(tmp_path, note_ref_xliff22(), settings, name="ref_export.xlf")
    path = tmp_path / "ref_export.xlf"
    tampered = (
        note_ref_xliff22()
        .decode()
        .replace('ref="#f=f1/u=u1/s2"', 'ref="#f=f_other/u=u1/s2"')
        .encode()
    )
    path.write_bytes(tampered)
    with pytest.raises(CatDomainError) as exc:
        _export(path, parsed, settings)
    _assert_typed(exc.value, _NOTE_REF)
    assert exc.value.diagnostics["reason"] == "file_selector_mismatch"
    assert exc.value.diagnostics["declared_file"] == "f_other"


# ── ITS Module / Change Tracking ──────────────────────────────────────────────────────


def test_xliff22_rejects_a_misplaced_its_element(tmp_path: Path) -> None:
    exc = _assert_refused(
        tmp_path,
        its_misplaced_xliff22(),
        DiagnosticErrorCode.XLIFF22_ITS_INVALID,
        name="its_place.xlf",
    )
    assert exc.diagnostics["reason"] == "its_element_misplaced"
    assert exc.diagnostics["allowed_parents"] == ["unit"]


def test_xliff22_rejects_an_unresolved_its_standoff_reference(tmp_path: Path) -> None:
    exc = _assert_refused(
        tmp_path,
        its_ref_unresolved_xliff22(),
        DiagnosticErrorCode.XLIFF22_ITS_INVALID,
        name="its_ref.xlf",
    )
    assert exc.diagnostics["reason"] == "its_reference_not_found"
    assert exc.diagnostics["declared_value"] == "#lqiX"


def test_xliff22_rejects_an_its_version_other_than_2_0(tmp_path: Path) -> None:
    exc = _assert_refused(
        tmp_path,
        its_version_invalid_xliff22(),
        DiagnosticErrorCode.XLIFF22_ITS_INVALID,
        name="its_ver.xlf",
    )
    assert exc.diagnostics["expected_value"] == "2.0"


# ── Identity / inline integrity ───────────────────────────────────────────────────────


def test_xliff22_rejects_a_duplicate_unit_id(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "dupu.db")
    with pytest.raises(CatDomainError) as exc:
        _parse(tmp_path, duplicate_unit_id_xliff22(), settings, name="dupu.xlf")
    assert exc.value.code == DiagnosticErrorCode.XLIFF2_DUPLICATE_ID


def test_xliff22_rejects_a_duplicate_segment_id(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "dups.db")
    with pytest.raises(CatDomainError) as exc:
        _parse(tmp_path, duplicate_segment_id_xliff22(), settings, name="dups.xlf")
    assert exc.value.code == DiagnosticErrorCode.XLIFF2_DUPLICATE_ID


def test_xliff22_rejects_a_dangling_inline_start_ref(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "dangling.db")
    with pytest.raises(CatDomainError) as exc:
        _parse(tmp_path, dangling_start_ref_end_only_xliff22(), settings, name="dangling.xlf")
    assert exc.value.code in {
        DiagnosticErrorCode.XLIFF2_INVALID_REFERENCE,
        DiagnosticErrorCode.XLIFF2_UNSUPPORTED_STRUCTURE,
    }


def test_xliff22_rejects_vendor_markup_inside_source(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "vendorinline.db")
    with pytest.raises(CatDomainError) as exc:
        _parse(tmp_path, vendor_inline_xliff22(), settings, name="vendorinline.xlf")
    assert exc.value.code == DiagnosticErrorCode.XLIFF2_UNSUPPORTED_INLINE


# ── Export-boundary re-validation (skeleton tampering) ────────────────────────────────


def _export_nodes(parsed):
    from app.filters.docx.exporter import NodeExportInput

    nodes = []
    for node in parsed.nodes:
        segments = [
            (
                seg.ordinal_in_node,
                1 if seg.initial_target else 0,
                seg.source_text,
                seg.initial_target,
            )
            for seg in node.segments
        ]
        nodes.append(
            NodeExportInput(
                node_id=node.structural_path,
                part_name=node.part_name,
                structural_path=node.structural_path,
                locator_json=node.locator_json,
                segments=segments,
                statuses=[seg.initial_status or "translated" for seg in node.segments],
            )
        )
    return nodes


def _export(path: Path, parsed, settings: Settings):
    return reconstruct_document_package(
        path,
        _export_nodes(parsed),
        detected_format="xliff22",
        filename=path.name,
        target_locale="fa-AF",
        settings=settings,
    )


def test_xliff22_export_refuses_a_skeleton_that_lost_its_2_2_namespace(
    tmp_path: Path,
) -> None:
    """The exporter re-validates the skeleton root instead of trusting the detector."""
    settings = _settings(tmp_path, "skeleton.db")
    parsed = _parse(tmp_path, basic_xliff22(), settings, name="skeleton.xlf")
    path = tmp_path / "skeleton.xlf"
    tampered = path.read_bytes().replace(
        XLIFF22_NS.encode(), b"urn:oasis:names:tc:xliff:document:2.0"
    )
    path.write_bytes(tampered)
    with pytest.raises(CatDomainError) as exc:
        _export(path, parsed, settings)
    assert exc.value.code == DiagnosticErrorCode.XLIFF22_CORE_NAMESPACE_UNSUPPORTED
    assert exc.value.diagnostics["xliff_profile"] == "2.2"


def test_xliff22_export_refuses_a_padded_version_skeleton(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "padded_skeleton.db")
    parsed = _parse(tmp_path, basic_xliff22(), settings, name="padded_skel.xlf")
    path = tmp_path / "padded_skel.xlf"
    path.write_bytes(path.read_bytes().replace(b'version="2.2"', b'version=" 2.2 "'))
    with pytest.raises(CatDomainError) as exc:
        _export(path, parsed, settings)
    assert exc.value.code == DiagnosticErrorCode.XLIFF22_VERSION_UNSUPPORTED
    assert exc.value.diagnostics["declared_version_raw"] == " 2.2 "
    assert exc.value.diagnostics["whitespace_only_mismatch"] is True


def test_xliff22_export_refuses_tampered_pgs_arity(tmp_path: Path) -> None:
    """A middlebox that breaks the switch/case arity is caught on the export boundary."""
    settings = _settings(tmp_path, "pgs_tamper.db")
    parsed = _parse(
        tmp_path, pgs_many_variants_xliff22(2), settings, name="pgs_tamper.xlf"
    )
    path = tmp_path / "pgs_tamper.xlf"
    tampered = etree.fromstring(path.read_bytes())
    unit = tampered.find(f".//{{{XLIFF22_NS}}}unit")
    unit.set("{urn:oasis:names:tc:xliff:pgs:1.0}switch", "plural:count gender:who")
    path.write_bytes(etree.tostring(tampered, xml_declaration=True, encoding="UTF-8"))
    with pytest.raises(CatDomainError) as exc:
        _export(path, parsed, settings)
    assert exc.value.code == DiagnosticErrorCode.XLIFF22_PGS_INVALID
    assert exc.value.diagnostics["reason"] == "case_arity_mismatch"


def test_xliff22_export_refuses_a_skeleton_that_lost_its_files(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "lost_files.db")
    parsed = _parse(tmp_path, basic_xliff22(), settings, name="lost_files.xlf")
    path = tmp_path / "lost_files.xlf"
    tampered = etree.fromstring(path.read_bytes())
    for file_el in list(tampered):
        if etree.QName(file_el).localname == "file":
            tampered.remove(file_el)
    path.write_bytes(etree.tostring(tampered, xml_declaration=True, encoding="UTF-8"))
    with pytest.raises(CatDomainError) as exc:
        _export(path, parsed, settings)
    assert exc.value.code == DiagnosticErrorCode.XLIFF22_ROOT_STRUCTURE_INVALID


def test_xliff22_export_refuses_a_skeleton_that_lost_its_trg_lang(
    tmp_path: Path,
) -> None:
    settings = _settings(tmp_path, "lost_trg.db")
    parsed = _parse(tmp_path, basic_xliff22(), settings, name="lost_trg.xlf")
    path = tmp_path / "lost_trg.xlf"
    tampered = etree.fromstring(path.read_bytes())
    del tampered.attrib["trgLang"]
    path.write_bytes(etree.tostring(tampered, xml_declaration=True, encoding="UTF-8"))
    with pytest.raises(CatDomainError) as exc:
        _export(path, parsed, settings)
    assert exc.value.code == DiagnosticErrorCode.XLIFF22_TARGET_LANGUAGE_REQUIRED


def test_xliff22_export_refuses_a_tampered_note_ref(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "note_tamper.db")
    parsed = _parse(tmp_path, basic_xliff22(), settings, name="note_tamper.xlf")
    path = tmp_path / "note_tamper.xlf"
    tampered = etree.fromstring(path.read_bytes())
    file_el = tampered.find(f"{{{XLIFF22_NS}}}file")
    notes = etree.SubElement(file_el, f"{{{XLIFF22_NS}}}notes")
    note = etree.SubElement(notes, f"{{{XLIFF22_NS}}}note")
    note.set("id", "n1")
    note.set("ref", "#does-not-exist")
    note.text = "tampered"
    path.write_bytes(etree.tostring(tampered, xml_declaration=True, encoding="UTF-8"))
    with pytest.raises(CatDomainError) as exc:
        _export(path, parsed, settings)
    assert exc.value.code == DiagnosticErrorCode.XLIFF22_NOTE_REF_INVALID


# ── API-level refusals leave no partial records ───────────────────────────────────────


@pytest.mark.parametrize(
    ("payload_fn", "code", "name"),
    [
        (lambda: wrong_version_xliff22("2.0"), DiagnosticErrorCode.XLIFF22_VERSION_UNSUPPORTED, "a"),
        (padded_version_xliff22, DiagnosticErrorCode.XLIFF22_VERSION_UNSUPPORTED, "b"),
        (pgs_arity_mismatch_xliff22, DiagnosticErrorCode.XLIFF22_PGS_INVALID, "c"),
        (mixed_core_namespace_xliff22, DiagnosticErrorCode.XLIFF22_NAMESPACE_MISMATCH, "d"),
        (root_notes_after_file_xliff22, DiagnosticErrorCode.XLIFF22_ROOT_STRUCTURE_INVALID, "e"),
    ],
)
def test_xliff22_api_rejection_is_typed_and_leaves_no_records(
    tmp_path: Path, payload_fn, code: DiagnosticErrorCode, name: str
) -> None:
    settings = _settings(tmp_path, f"api_{name}.db")
    app = create_app(settings)
    payload = payload_fn(" 2.2 ") if payload_fn is padded_version_xliff22 else payload_fn()
    with TestClient(app) as client:
        project = client.post(
            "/api/v1/projects",
            json={"name": f"XLIFF 2.2 sec {name}", "source_locale": "en", "target_locale": "fa"},
        )
        project_id = project.json()["id"]
        upload = client.post(
            f"/api/v1/projects/{project_id}/documents",
            files={"file": (f"{name}.xlf", payload, XLIFF_MEDIA_TYPE)},
        )
        assert upload.status_code in (400, 413, 422), upload.text
        body = upload.json()
        detail = body.get("detail", body)
        assert detail.get("error_code") == code.value, detail
        # No filesystem/infrastructure leakage in the API error payload.
        rendered = str(body)
        assert "/tmp" not in rendered
        assert "storage" not in rendered.lower() or "storage_root" not in rendered

    with Session(app.state.db_manager.engine) as db:
        assert db.scalar(select(func.count()).select_from(DocumentModel)) == 0
        assert db.scalar(select(func.count()).select_from(SourceFileVersion)) == 0
        assert db.scalar(select(func.count()).select_from(Segment)) == 0


def test_xliff22_api_accepts_a_valid_document_and_keeps_prefixed_forms_working(
    tmp_path: Path,
) -> None:
    """Control case: the same API accepts a valid 2.2 document (including a prefixed one)."""
    settings = _settings(tmp_path, "api_ok.db")
    app = create_app(settings)
    with TestClient(app) as client:
        project = client.post(
            "/api/v1/projects",
            json={"name": "XLIFF 2.2 ok", "source_locale": "en", "target_locale": "fa"},
        )
        project_id = project.json()["id"]
        ok = client.post(
            f"/api/v1/projects/{project_id}/documents",
            files={"file": ("ok.xlf", prefixed_xliff22(), XLIFF_MEDIA_TYPE)},
        )
        assert ok.status_code == 201, ok.text
        assert ok.json()["format"] == "xliff22"
        # A 2.1 document uploaded to the same endpoint keeps its own format.
        v21 = client.post(
            f"/api/v1/projects/{project_id}/documents",
            files={"file": ("v21.xlf", basic_xliff21(), XLIFF_MEDIA_TYPE)},
        )
        assert v21.status_code == 201, v21.text
        assert v21.json()["format"] == "xliff21"
        # And a 2.0 document too.
        v20 = client.post(
            f"/api/v1/projects/{project_id}/documents",
            files={"file": ("v20.xlf", basic_xliff2(), XLIFF_MEDIA_TYPE)},
        )
        assert v20.status_code == 201, v20.text
        assert v20.json()["format"] == "xliff2"


# ── Determinism / signature integrity ─────────────────────────────────────────────────


def test_xliff22_inventory_detects_a_preserved_structure_change(tmp_path: Path) -> None:
    """The structural signature must be 2.2-aware, not vacuously equal."""
    payload = many_units_xliff22(3)
    root = etree.fromstring(payload)
    inventory = document_inventory(root)
    assert inventory["counts"]["units"] == 3
    assert inventory["root"]["namespace"] == XLIFF22_NS

    mutated = etree.fromstring(payload)
    last_unit = list(mutated.iter(f"{{{XLIFF22_NS}}}unit"))[-1]
    last_unit.getparent().remove(last_unit)
    mutated_inventory = document_inventory(mutated)
    assert mutated_inventory["counts"]["units"] == 2
    assert mutated_inventory != inventory


def test_xliff22_profile_declares_the_export_and_import_contract() -> None:
    assert PROFILE_22.version == "2.2"
    assert PROFILE_22.format_id == "xliff22"
    assert PROFILE_22.filter_id == "xliff22-core-v1"
    assert PROFILE_22.requires_target_language_for_export is True
    assert PROFILE_22.validate_root is validate_xliff22_root
    assert PROFILE_22.capability is not None
    assert PROFILE_22.capability["is_oasis_standard"] is False
