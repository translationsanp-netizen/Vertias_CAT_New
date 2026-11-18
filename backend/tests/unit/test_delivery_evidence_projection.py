"""Unit tests for the sanitized delivery-evidence projection (Phase 14).

The projection is the only path from an exporter's internal ``validation_json`` to anything a
client can read, so these tests pin its truth rules directly:

* a field absent from the report is ``unavailable``, never ``passed``;
* a ``False`` that is a *property* of the export (e.g. ``changed_export_byte_identical``) or
  only conditionally applicable (``catalog_structure_verified`` for ``.strings``) is never
  reported as a failure;
* a genuinely failing outcome is reported as ``failed``;
* nothing outside the allowlists (paths, prose, segment text, unknown keys) can reach the output.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

import pytest
from app.domain.delivery_evidence import (
    EVIDENCE_CATEGORIES,
    EVIDENCE_NOTES,
    EVIDENCE_SCHEMA_VERSION,
    MANIFEST_SCHEMA_VERSION,
    SUPPORTED_MANIFEST_SCHEMA_VERSIONS,
    EvidenceStatus,
    build_assembly_check,
    build_document_evidence,
    build_package_check,
    sanitize_target_language_gate,
    summarize,
    worst_status,
)

RECORDED_AT = datetime(2026, 10, 27, 9, 30, tzinfo=UTC)


def _block(report: dict[str, Any] | None, *, fmt: str = "docx", **kwargs: Any) -> dict[str, Any]:
    return build_document_evidence(
        validation_report=report,
        file_format=fmt,
        export_format=kwargs.pop("export_format", fmt),
        recorded_at=kwargs.pop("recorded_at", RECORDED_AT),
        **kwargs,
    )


def _qa_gate(
    *,
    segments: int = 12,
    blocking: int = 0,
    advisory: int = 0,
    executed: bool = True,
    source: str = "export_qa_gate",
) -> dict[str, Any]:
    """The export-time quality-gate record written next to the QA counters."""
    return {
        "executed": executed,
        "source": source,
        "evaluated_segments": segments,
        "blocking_errors": blocking,
        "advisory_warnings": advisory,
    }


def _check(block: dict[str, Any], check_id: str) -> dict[str, Any]:
    for check in block["checks"]:
        if check["id"] == check_id:
            return check
    raise AssertionError(f"check '{check_id}' missing from {[c['id'] for c in block['checks']]}")


# ── schema identity ─────────────────────────────────────────────────────────
def test_schema_versions_are_declared_and_backward_compatible() -> None:
    assert MANIFEST_SCHEMA_VERSION == "1.1"
    assert EVIDENCE_SCHEMA_VERSION == "1.1"
    # 1.0 must remain readable: the evidence block is additive.
    assert SUPPORTED_MANIFEST_SCHEMA_VERSIONS == ("1.0", "1.1")


def test_category_vocabulary_is_stable_and_labelled() -> None:
    ids = [category_id for category_id, _label in EVIDENCE_CATEGORIES]
    assert ids == [
        "structure",
        "source_integrity",
        "target_language",
        "protected_content",
        "placeholders",
        "translation_applied",
        "determinism",
        "quality",
    ]
    assert len(set(ids)) == len(ids)
    assert all(label for _cid, label in EVIDENCE_CATEGORIES)


# ── never infer success ────────────────────────────────────────────────────
def test_missing_report_yields_unavailable_and_never_passed() -> None:
    block = _block(None)
    assert block["available"] is False
    assert block["status"] == "unavailable"
    assert block["checks"] == []
    assert block["reason_code"] == "empty_validation_report"
    assert "no_export" not in json.dumps(block)


def test_unlinked_export_deliverable_is_unavailable_with_its_own_reason() -> None:
    block = build_document_evidence(
        validation_report={"valid": True},  # would pass if it were consulted
        file_format="docx",
        has_linked_export=False,
    )
    assert block["available"] is False
    assert block["status"] == "unavailable"
    assert block["reason_code"] == "no_export_record"
    assert block["checks"] == []


def test_empty_report_does_not_upgrade_to_passed() -> None:
    for empty in ({}, None):
        block = _block(empty)
        assert block["status"] == "unavailable"
        assert block["counts"]["passed"] == 0


def test_unknown_only_report_still_yields_no_passed_check_from_that_field() -> None:
    block = _block({"some_future_exporter_flag": True}, fmt="docx")
    # Nothing is invented from an unknown field, and the zero-valued QA counters are *not*
    # evidence of a passed quality check, so this report earns no passed outcome at all.
    assert _check(block, "structure_validated")["status"] == "unavailable"
    assert _check(block, "quality_gate")["status"] == "unavailable"
    assert block["counts"]["passed"] == 0
    assert [c["id"] for c in block["checks"] if c["status"] == "passed"] == []


# ── partial evidence ───────────────────────────────────────────────────────
def test_partial_report_reports_only_what_was_recorded() -> None:
    block = _block(
        {"valid": True, "checked_xml_parts": 16, "verified_byte_identical_parts": 15},
        fmt="docx",
    )
    assert _check(block, "structure_validated")["status"] == "passed"
    assert _check(block, "structure_components")["status"] == "passed"
    assert _check(block, "structure_components")["observations"] == {
        "checked_xml_parts": 16,
        "verified_byte_identical_parts": 15,
    }
    # Not recorded for the format / by the exporter → unavailable, not passed.
    assert _check(block, "source_unchanged")["status"] == "unavailable"
    assert _check(block, "placeholders_verified")["status"] == "unavailable"
    assert block["available"] is True
    assert block["status"] == "passed"


# ── status semantics ───────────────────────────────────────────────────────
def test_failing_outcome_flag_is_reported_as_failed() -> None:
    block = _block({"valid": True, "reparse_ok": False}, fmt="xliff12")
    reparse = _check(block, "structure_reparse")
    assert reparse["status"] == "failed"
    assert block["status"] == "failed"


def test_conditionally_inapplicable_flag_is_skipped_not_failed() -> None:
    """``catalog_structure_verified`` is only meaningful for JSON string catalogs."""
    strings_block = _block({"valid": True, "catalog_structure_verified": False}, fmt="apple_strings")
    catalog = _check(strings_block, "structure_catalog")
    assert catalog["status"] == "skipped"
    assert "string catalog" in catalog["summary"]
    assert strings_block["counts"]["failed"] == 0
    assert strings_block["status"] != "failed"

    catalog_block = _block({"valid": True, "catalog_structure_verified": True}, fmt="xcstrings")
    assert _check(catalog_block, "structure_catalog")["status"] == "passed"


def test_export_properties_are_attributes_not_failed_checks() -> None:
    """``changed_export_byte_identical=False`` is documented as "never claimed"."""
    block = _block(
        {
            "valid": True,
            "no_op_byte_identical": False,
            "changed_export_byte_identical": False,
            "utf8_bom_preserved": False,
            "raw_compressed_streams_preserved": False,
            "header_language_updated": False,
            "had_bom": False,
        },
        fmt="xliff2",
    )
    assert block["counts"]["failed"] == 0
    assert block["status"] != "failed"
    assert block["characteristics"]["zero_change_export"] is False
    assert {check["status"] for check in block["checks"]} <= {
        "passed",
        "skipped",
        "unavailable",
    }
    serialized = json.dumps(block).lower()
    assert "changed_export_byte_identical" not in serialized
    assert "raw_compressed_streams_preserved" not in serialized
    assert "header_language_updated" not in serialized


def test_zero_change_export_characteristic_tracks_all_three_spellings() -> None:
    for key in ("no_op_byte_identical", "byte_identical_noop", "byte_identical"):
        block = _block({"valid": True, key: True}, fmt="po")
        assert block["characteristics"]["zero_change_export"] is True
    for key in ("no_op_byte_identical", "byte_identical_noop", "byte_identical"):
        block = _block({"valid": True, key: False}, fmt="po")
        assert block["characteristics"]["zero_change_export"] is False


def test_counts_are_presence_proof_not_pass_inference() -> None:
    block = _block({"protected_units_untouched": 0}, fmt="xliff12")
    protected = _check(block, "protected_units")
    assert protected["status"] == "passed"
    assert "zero affected items" in protected["summary"]
    assert protected["observations"] == {"protected_units_untouched": 0}


def test_quality_counters_map_to_passed_warning_and_failed() -> None:
    # `passed` requires the export-time gate record, not merely zero counters.
    passed = _block({"valid": True, "qa_gate": _qa_gate()})
    assert _check(passed, "quality_gate")["status"] == "passed"
    assert _check(passed, "quality_gate")["recorded_in"] == ["qa_gate"]
    assert _check(passed, "quality_gate")["observations"]["segments_evaluated"] == 12
    assert passed["status"] == "passed"

    warning = _block({"valid": True, "qa_gate": _qa_gate(advisory=3)}, quality_warnings=3)
    assert _check(warning, "quality_gate")["status"] == "warning"
    assert _check(warning, "quality_gate")["observations"]["advisory_findings"] == 3
    assert warning["status"] == "warning"

    failed = _block({"valid": True, "qa_gate": _qa_gate(blocking=2)}, quality_errors=2)
    assert _check(failed, "quality_gate")["status"] == "failed"
    assert failed["status"] == "failed"


# ── quality evidence provenance (Phase 14 correction) ──────────────────────
def test_zero_counters_without_gate_record_are_unavailable_not_passed() -> None:
    """A hard-coded/absent zero error count is not evidence that QA was executed."""
    block = _block({"some_future_flag": True}, quality_errors=0, quality_warnings=0)
    quality = _check(block, "quality_gate")
    assert quality["status"] == "unavailable"
    assert "no quality-gate record" in quality["summary"]
    # An unavailable check carries no provenance and no observations to misread.
    assert "recorded_in" not in quality
    assert "observations" not in quality
    assert block["counts"]["passed"] == 0


def test_missing_qa_execution_evidence_yields_unavailable() -> None:
    for report in (
        {"some_flag": True},
        {"valid": True},
        {"valid": True, "qa_gate": None},
        {"qa_gate": "yes"},
    ):
        block = _block(report)
        assert _check(block, "quality_gate")["status"] == "unavailable", report


def test_malformed_or_unexecuted_gate_record_is_rejected() -> None:
    unusable = [
        _qa_gate(executed=False),
        _qa_gate(source="some_other_source"),
        _qa_gate(source=""),
        {**_qa_gate(), "blocking_errors": "0"},
        {**_qa_gate(), "advisory_warnings": -1},
        {**_qa_gate(), "evaluated_segments": None},
        {key: value for key, value in _qa_gate().items() if key != "blocking_errors"},
        ["export_qa_gate"],
    ]
    for record in unusable:
        block = _block({"valid": True, "qa_gate": record})
        assert _check(block, "quality_gate")["status"] == "unavailable", record


def test_gate_that_evaluated_no_segments_cannot_pass() -> None:
    block = _block({"valid": True, "qa_gate": _qa_gate(segments=0)})
    quality = _check(block, "quality_gate")
    assert quality["status"] == "unavailable"
    assert "evaluated no segments" in quality["summary"]


def test_recorded_warning_stays_a_warning_without_gate_provenance() -> None:
    block = _block({"valid": True}, quality_warnings=4)
    quality = _check(block, "quality_gate")
    assert quality["status"] == "warning"
    assert quality["observations"] == {"blocking_issues": 0, "advisory_findings": 4}
    assert quality["recorded_in"] == ["qa_errors_count", "qa_warnings_count"]


def test_recorded_failure_stays_a_failure_without_gate_provenance() -> None:
    block = _block({"valid": True}, quality_errors=2)
    quality = _check(block, "quality_gate")
    assert quality["status"] == "failed"
    assert quality["observations"]["blocking_issues"] == 2


def test_gate_record_never_downgrades_a_recorded_finding() -> None:
    """Disagreement between the row counter and the gate record resolves to the worse claim."""
    block = _block({"valid": True, "qa_gate": _qa_gate(blocking=0)}, quality_errors=3)
    assert _check(block, "quality_gate")["status"] == "failed"
    block = _block({"valid": True, "qa_gate": _qa_gate(advisory=0)}, quality_warnings=2)
    assert _check(block, "quality_gate")["status"] == "warning"


def test_gate_record_cannot_upgrade_a_zero_counter_to_failure() -> None:
    """The gate record is a record of evaluation, not an extra source of findings."""
    block = _block({"valid": True, "qa_gate": _qa_gate(blocking=0, advisory=0)}, quality_errors=0)
    assert _check(block, "quality_gate")["status"] == "passed"


def test_missing_quality_evidence_does_not_raise_the_overall_verdict() -> None:
    with_gate = _block({"valid": True, "qa_gate": _qa_gate()})
    without_gate = _block({"valid": True})
    # The same delivery, minus the gate record: one fewer passed outcome, one more unavailable,
    # same overall verdict. Missing evidence can only ever make the picture less complete.
    assert with_gate["counts"]["passed"] == without_gate["counts"]["passed"] + 1
    assert without_gate["counts"]["unavailable"] == with_gate["counts"]["unavailable"] + 1
    assert without_gate["counts"]["failed"] == 0
    assert without_gate["status"] == with_gate["status"] == "passed"
    assert not [
        check
        for check in without_gate["checks"]
        if check["id"] == "quality_gate" and check["status"] == "passed"
    ]


def test_warnings_outrank_passes_but_not_failures() -> None:
    assert worst_status([EvidenceStatus.PASSED, EvidenceStatus.WARNING]) is EvidenceStatus.WARNING
    assert worst_status([EvidenceStatus.WARNING, EvidenceStatus.FAILED]) is EvidenceStatus.FAILED
    assert worst_status([]) is EvidenceStatus.UNAVAILABLE


def test_skipped_and_unavailable_checks_are_excluded_from_outcome_counts() -> None:
    block = _block({"catalog_structure_verified": False}, fmt="apple_strings")
    counts = block["counts"]
    # The quality gate produced no outcome either (no gate record), so a report that is all
    # skipped/unavailable has an empty outcome set — and nothing is counted as passed.
    assert counts["passed"] == 0
    assert counts["failed"] == 0
    assert counts["skipped"] >= 1
    assert counts["unavailable"] >= 1
    assert counts["total"] == sum(
        value for key, value in counts.items() if key != "total"
    )
    # Nothing applicable was recorded, so the block reports no outcome at all.
    assert block["status"] == "skipped"
    assert block["counts"]["passed"] == 0


def test_out_of_domain_checks_are_skipped_not_unavailable() -> None:
    block = _block({"valid": True}, fmt="docx")
    assert _check(block, "target_language_declared")["status"] == "skipped"
    assert _check(block, "protected_units")["status"] == "skipped"
    assert _check(block, "structure_package_layout")["status"] == "skipped"
    assert _check(block, "structure_catalog")["status"] == "skipped"
    # In-domain but unrecorded → unavailable (a transparency gap, not "not applicable").
    assert _check(block, "placeholders_verified")["status"] == "unavailable"


# ── target language gate ───────────────────────────────────────────────────
def test_target_language_gate_match_and_mismatch() -> None:
    match = _block(
        {
            "target_language_gate": {
                "result": "match",
                "export_target_locale": "fa-AF",
                "declarations_checked": 1,
                "declared_target_languages": [{"part": "dossier.docx", "declared": "fa-AF"}],
            }
        },
        fmt="xliff12",
    )
    check = _check(match, "target_language_declared")
    assert check["status"] == "passed"
    assert "fa-AF" in check["summary"]
    # Internal part filenames never leave the server.
    assert "dossier.docx" not in json.dumps(match)

    mismatch = _block(
        {
            "target_language_gate": {
                "result": "mismatch",
                "export_target_locale": "fa-AF",
                "declarations_checked": 1,
            }
        },
        fmt="xliff12",
    )
    assert _check(mismatch, "target_language_declared")["status"] == "failed"
    assert mismatch["status"] == "failed"


def test_legacy_target_language_validated_flag() -> None:
    ok = _block({"target_language_validated": True}, fmt="txlf")
    assert _check(ok, "target_language_declared")["status"] == "passed"
    bad = _block({"target_language_validated": False}, fmt="mxliff")
    assert _check(bad, "target_language_declared")["status"] == "failed"


def test_target_language_gate_sanitizer_drops_unsafe_and_unknown_fields() -> None:
    cleaned = sanitize_target_language_gate(
        {
            "result": "match",
            "export_target_locale": "fa-AF",
            "declarations_checked": 2,
            "declared_target_languages": [
                {"part": "/etc/passwd", "declared": "fa-AF", "canonical": "fa-AF"},
                {"part": "x", "declared": "<script>alert(1)</script>"},
            ],
            "internal_path": "/var/data/secret.docx",
        }
    )
    assert cleaned is not None
    assert "internal_path" not in cleaned
    assert cleaned["declared_target_languages"] == [{"declared": "fa-AF", "canonical": "fa-AF"}]
    assert "/etc/passwd" not in json.dumps(cleaned)


def test_target_language_gate_rejects_non_mapping() -> None:
    assert sanitize_target_language_gate("match") is None
    assert sanitize_target_language_gate(["match"]) is None
    assert sanitize_target_language_gate(None) is None


# ── sanitization / confidentiality ─────────────────────────────────────────
def test_confidential_and_internal_fields_never_reach_the_block() -> None:
    report = {
        "valid": True,
        "reparse_ok": True,
        "modified_parts": ["word/document.xml"],
        "rewritten_stories": ["Stories/Story_uEnglish1.xml"],
        "languages": [{"part": "guide.html", "target_language": "fa-AF"}],
        "txlf_inventory": {"ws_elements": 1},
        "materialized_alias_paths": ["app.title"],
        "severed_alias_paths": ["app.title"],
        "translations_already_present": 4,
        "source_pdf_sha256": "a" * 64,
        "validator": "translated-docx-opc-and-python-docx-v1",
        "target_language": "fa-AF",
        "format": "yaml",
        "reason": "no_active_translations",
        "no_op_byte_identical": True,
    }
    serialized = json.dumps(_block(report, fmt="xliff12"))
    for forbidden in (
        "word/document.xml",
        "Stories/Story_uEnglish1.xml",
        "txlf_inventory",
        "materialized_alias_paths",
        "severed_alias_paths",
        "translations_already_present",
        "source_pdf_sha256",
        "python-docx",
        "no_active_translations",
        "no_op_byte_identical",
    ):
        assert forbidden not in serialized, forbidden


def test_unsafe_strings_and_notes_are_filtered() -> None:
    block = _block(
        {
            "valid": True,
            "codec": "utf-8",
            "mimetype": "application/vnd.adobe.indesign-idml-package",
            "normalization_notes": [
                "untouched_bytes_preserved_verbatim",
                "encoding_preserved:utf-8",
                "leaked <script> segment text",
                "x" * 200,
            ],
        },
        fmt="idml",
    )
    notes = block["characteristics"]["normalization_notes"]
    assert notes == ["encoding_preserved:utf-8", "untouched_bytes_preserved_verbatim"]
    assert block["characteristics"]["text_encoding"] == "utf-8"
    assert "<script>" not in json.dumps(block)


def test_non_scalar_values_are_rejected_rather_than_stringified() -> None:
    block = _block(
        {
            "valid": True,
            "checked_xml_parts": "16",  # wrong type → ignored
            "had_bom": "yes",  # wrong type → ignored
            "codec": 42,  # wrong type → ignored
            "deterministic_output": "True",  # wrong type → ignored
        },
        fmt="docx",
    )
    assert "checked_xml_parts" not in _check(block, "structure_components").get(
        "observations", {}
    )
    assert _check(block, "structure_components")["status"] == "unavailable"
    assert _check(block, "deterministic_output")["status"] == "unavailable"
    assert block["characteristics"] == {}


# ── determinism ────────────────────────────────────────────────────────────
def test_projection_is_deterministic_for_identical_input() -> None:
    report = {
        "valid": True,
        "reparse_ok": True,
        "protected_units_untouched": 2,
        "target_language_gate": {"result": "match", "export_target_locale": "fa-AF"},
        "no_op_byte_identical": False,
    }
    first = _block(report, fmt="xliff12")
    second = _block(report, fmt="xliff12")
    assert json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)


def test_evidence_summary_is_deterministic_and_counts_documents() -> None:
    docs = [
        {"validation_evidence": _block({"valid": True}, fmt="docx")},
        {"validation_evidence": _block(None, fmt="docx")},
    ]
    package_checks = [build_assembly_check(deliverable_count=2, verified_artifacts=2)]
    first = summarize(documents=docs, package_checks=package_checks)
    second = summarize(documents=docs, package_checks=package_checks)
    assert first == second
    assert first["documents_total"] == 2
    assert first["documents_with_evidence"] == 1
    assert first["documents_without_evidence"] == 1
    assert first["overall_status"] == "passed"


def test_summary_with_no_outcomes_is_unavailable() -> None:
    summary = summarize(
        documents=[{"validation_evidence": _block(None)}],
        package_checks=[build_package_check(package_sha256=None, package_size_bytes=0, deliverable_count=1)],
    )
    assert summary["overall_status"] == "unavailable"
    assert summary["counts"]["passed"] == 0


# ── package-level ──────────────────────────────────────────────────────────
def test_package_integrity_passes_only_when_the_archive_exists() -> None:
    sealed = build_package_check(
        package_sha256="b" * 64, package_size_bytes=2048, deliverable_count=3
    )
    assert sealed["status"] == "passed"
    assert sealed["observations"]["deliverables"] == 3
    unsealed = build_package_check(package_sha256="", package_size_bytes=0, deliverable_count=3)
    assert unsealed["status"] == "unavailable"
    assert "not been built" in unsealed["summary"]


def test_assembly_check_reports_verified_artifact_count() -> None:
    check = build_assembly_check(deliverable_count=2, verified_artifacts=2)
    assert check["status"] == "passed"
    assert check["observations"] == {"deliverables": 2, "artifacts_verified": 2}


# ── provenance ─────────────────────────────────────────────────────────────
def test_provenance_records_source_timestamp_and_format_without_internal_ids() -> None:
    block = _block({"valid": True}, fmt="docx")
    provenance = block["provenance"]
    assert provenance["source"] == "export_deliveries.validation_json"
    assert provenance["recorded_at"] == "2026-10-27T09:30:00+00:00"
    assert provenance["export_format"] == "docx"
    assert set(provenance) == {"source", "recorded_at", "export_format"}


def test_each_recorded_check_names_the_persisted_field_it_came_from() -> None:
    block = _block({"valid": True, "reparse_ok": True}, fmt="xliff12")
    assert _check(block, "structure_validated")["recorded_in"] == ["valid"]
    assert _check(block, "structure_reparse")["recorded_in"] == ["reparse_ok"]
    # A check with no record carries no provenance claim.
    assert "recorded_in" not in _check(block, "source_unchanged")


def test_every_check_belongs_to_a_declared_category() -> None:
    declared = {category_id for category_id, _label in EVIDENCE_CATEGORIES}
    block = _block({"valid": True}, fmt="docx")
    for check in block["checks"]:
        assert check["category"] in declared or check["category"] == "package"
        assert check["status"] in {status.value for status in EvidenceStatus}
    assert {category["id"] for category in block["categories"]} <= declared
    assert sum(len(category["checks"]) for category in block["categories"]) == len(
        block["checks"]
    )


def test_notes_do_not_claim_universal_validation() -> None:
    joined = " ".join(EVIDENCE_NOTES).lower()
    assert "never as passed" in joined
    assert "unavailable" in joined
    assert "all possible" not in joined


# ── representative real reports (captured from the live exporters) ─────────
@pytest.mark.parametrize(
    ("fmt", "report", "expected_passed"),
    [
        (
            "xliff12",
            {
                "no_op_byte_identical": False,
                "xliff_version": "1.2",
                "trans_units_total": 3,
                "trans_units_rewritten": 3,
                "protected_units_untouched": 0,
                "source_texts_unchanged": True,
                "reparse_ok": True,
                "target_language": "fa-AF",
                "target_language_gate": {"result": "match", "export_target_locale": "fa-AF"},
            },
            {"structure_reparse", "source_unchanged", "target_language_declared"},
        ),
        (
            "yaml",
            {
                "valid": True,
                "format": ".yaml",
                "byte_identical_noop": False,
                "reconstructed_keys": 13,
                "skeleton_verified": True,
                "comments_and_styles_preserved": True,
                "translated_values_verified": 13,
                "utf8_bom_preserved": False,
                "materialized_alias_paths": [],
                "severed_alias_paths": [],
                "translated_paths_isolated": True,
            },
            {"structure_validated", "structure_skeleton", "structure_metadata"},
        ),
        (
            "apple_strings",
            {
                "valid": True,
                "format": "apple_strings",
                "byte_identical_noop": False,
                "codec": "utf-8",
                "had_bom": False,
                "reconstructed_units": 10,
                "translated_units_in_job": 10,
                "translations_equal_to_source": 0,
                "created_target_localizations": 0,
                "unit_inventory_verified": True,
                "untouched_bytes_verified": True,
                "placeholders_verified": True,
                "deterministic_output": True,
                "skeleton_tampering_checked": True,
                "catalog_structure_verified": False,
                "normalization_notes": ["value_spans_only_modified", "encoding_preserved:utf-8"],
            },
            {"structure_validated", "structure_skeleton", "placeholders_verified"},
        ),
        (
            "idml",
            {
                "entry_count": 9,
                "mimetype_first_and_stored": True,
                "rewritten_contents": 22,
                "unchanged_entries_verified": 6,
                "unchanged_entry_payloads_and_metadata_match": True,
                "raw_compressed_streams_preserved": False,
                "all_designmap_hrefs_resolve": True,
                "stories_reparse_ok": True,
                "no_op_byte_identical": False,
                "source_sha256_unchanged": True,
            },
            {"structure_reparse", "source_unchanged", "structure_package_layout"},
        ),
    ],
)
def test_real_exporter_reports_project_without_false_failures(
    fmt: str, report: dict[str, Any], expected_passed: set[str]
) -> None:
    block = _block(report, fmt=fmt)
    passed = {check["id"] for check in block["checks"] if check["status"] == "passed"}
    assert expected_passed <= passed
    assert block["counts"]["failed"] == 0
    assert block["status"] == "passed"
