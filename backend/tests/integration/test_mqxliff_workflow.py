"""End-to-end memoQ MQXLIFF specialist workflow.

Covers dialect detection (namespace evidence, never the extension), one-trans-unit-per-segment
identity and ordering, memoQ state mapping and locking, inline-code/placeholder integrity
(including memoQ ``<mq:rxt>`` payload inside ``<ph>``), comments/notes/context and memoQ
metadata preservation, strict target carry-over gating (language + state + structure),
zero-change byte identity, changed-target export + re-import, deterministic export, export-side
tag-loss and unknown-state failures, delivery/job persistence, capability declarations, and
non-regression of the generic XLIFF 1.2 and SDLXLIFF filters.

All fixtures are synthetic (``tests/fixtures/mqxliff_factory.py``).
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from lxml import etree
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import ExportDelivery, ProcessingJob
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode
from app.filters.base import NodeExportInput
from app.filters.detector import detect_and_validate_document
from app.filters.registry import parse_document_package, reconstruct_document_package
from app.main import create_app
from app.services.visual_preview_service import get_backend_visual_format_capability
from tests.fixtures.mqxliff_factory import (
    MQ_NS,
    XLIFF_NS,
    basic_mqxliff,
    crossed_pair_mqxliff,
    deep_xml_mqxliff,
    duplicate_unit_id_mqxliff,
    empty_unit_mqxliff,
    foreign_namespace_element_mqxliff,
    generic_xliff_without_mq_markers,
    inline_codes_mqxliff,
    metadata_mqxliff,
    mismatched_pair_ids_mqxliff,
    missing_source_mqxliff,
    missing_target_language_mqxliff,
    missing_unit_id_mqxliff,
    mq_payload_inside_segment_mqxliff,
    multifile_mqxliff,
    multiple_source_mqxliff,
    multiple_target_mqxliff,
    nested_seg_mark_mqxliff,
    nested_trans_unit_mqxliff,
    no_mq_id_mqxliff,
    not_xliff_root_mqxliff,
    placeholder_mismatch_target_mqxliff,
    placeholder_mqxliff,
    plain_xliff_renamed_mqxliff,
    protected_and_locked_mqxliff,
    renumbered_target_ids_mqxliff,
    rtl_mqxliff,
    seg_source_mqxliff,
    state_variants_mqxliff,
    target_inline_shape_mismatch_mqxliff,
    target_language_mismatch_mqxliff,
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


def _settings(tmp_path: Path, name: str = "mqxliff_wf.db", **kwargs) -> Settings:
    return Settings(
        database_url=f"sqlite:///{(tmp_path / name).as_posix()}",
        storage_root=tmp_path / f"store_{name}",
        environment="test",
        render_worker_enabled=False,
        **kwargs,
    )


def _write(tmp_path: Path, payload: str | bytes, name: str) -> Path:
    path = tmp_path / name
    path.write_bytes(payload.encode("utf-8") if isinstance(payload, str) else payload)
    return path


def _create_project(
    client: TestClient, name: str, target_locale: str = "it-IT"
) -> str:
    res = client.post(
        "/api/v1/projects",
        json={"name": name, "source_locale": "en-US", "target_locale": target_locale},
    )
    assert res.status_code in (200, 201), res.text
    return res.json()["id"]


def _upload(client: TestClient, project_id: str, payload: bytes, name: str) -> dict:
    res = client.post(
        f"/api/v1/projects/{project_id}/documents",
        files={"file": (name, payload, MQ_MEDIA)},
    )
    assert res.status_code == 201, res.text
    return res.json()


def _segments(client: TestClient, document_id: str) -> list[dict]:
    res = client.get(f"/api/v1/documents/{document_id}/segments")
    assert res.status_code == 200, res.text
    return res.json()["items"]


def _save(
    client: TestClient,
    segment: dict,
    target: str,
    key: str,
    status: str = "translated",
) -> dict:
    res = client.put(
        f"/api/v1/segments/{segment['id']}/target",
        json={
            "target_text": target,
            "status": status,
            "based_on_revision_no": segment["current_revision_no"],
            "idempotency_key": key,
            "origin": "human",
        },
    )
    assert res.status_code == 200, res.text
    return res.json()


def _stats(app, document_id: str) -> dict:
    from app.db.models import DocumentModel

    with Session(app.state.db_manager.engine) as db:
        row = db.scalar(select(DocumentModel).where(DocumentModel.id == document_id))
        return dict(row.stats_json or {})


def _warnings(app, document_id: str) -> set[str]:
    from app.db.models import DocumentModel

    with Session(app.state.db_manager.engine) as db:
        row = db.scalar(select(DocumentModel).where(DocumentModel.id == document_id))
        return {w["code"] for w in (row.warnings_json or [])}


def _export(client: TestClient, document_id: str, **kwargs) -> dict:
    res = client.post(
        f"/api/v1/documents/{document_id}/export",
        json={"require_all_confirmed": False, **kwargs},
    )
    assert res.status_code == 200, res.text
    return res.json()


def _parse(path: Path, settings: Settings, *, target: str | None = "it-IT"):
    return parse_document_package(
        path,
        path.name,
        source_locale="en-US",
        target_locale=target,
        settings=settings,
    )


def _export_nodes(
    result,
    *,
    target_text: str | None = None,
    status: str = "translated",
    skip_sources: set[str] | None = None,
):
    """Build export inputs from a parsed document (direct-registry export path)."""
    from app.filters.docx.exporter import NodeExportInput

    skip = skip_sources or set()
    nodes = []
    for node in result.nodes:
        if not node.translatable or not node.segments:
            continue
        segments = []
        for seg in node.segments:
            translated = target_text is not None and seg.source_plain not in skip
            value = target_text.format(source=seg.source_text) if translated else ""
            segments.append(
                (seg.ordinal_in_node, 1 if value.strip() else 0, seg.source_text, value)
            )
        nodes.append(
            NodeExportInput(
                node_id=str(node.order_index),
                part_name=node.part_name,
                structural_path=node.structural_path,
                locator_json=node.locator_json,
                segments=segments,
                statuses=[status] * len(segments),
            )
        )
    return nodes


def _reconstruct(path: Path, nodes, settings: Settings, name: str | None = None):
    return reconstruct_document_package(
        path,
        nodes,
        detected_format="mqxliff",
        filename=name or path.name,
        target_locale="it-IT",
        settings=settings,
    )


# ── Dialect detection ────────────────────────────────────────────────────


def test_mqxliff_detection_requires_memoq_namespace_usage(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    detected = detect_and_validate_document(
        _write(tmp_path, basic_mqxliff(), "basic.mqxliff"),
        "basic.mqxliff",
        settings,
    )
    assert detected.detected_format == "mqxliff"
    assert detected.filter_id == "mqxliff-memoq-v1"
    assert detected.canonical_extension == ".mqxliff"
    assert detected.media_type == "application/x-mqxliff+xml; charset=utf-8"
    warning = detected.package_warnings[0]
    assert warning["code"] == "mqxliff.dialect_detected"
    assert any(item.startswith("attribute:") for item in warning["evidence"])
    assert any(item == "element:docinformation" for item in warning["evidence"])


def test_mqxliff_detected_from_xlf_extension_by_dialect(tmp_path: Path) -> None:
    """Report §16.2 rule 1: a memoQ document named .xlf is still memoQ MQXLIFF."""
    settings = _settings(tmp_path)
    path = _write(tmp_path, basic_mqxliff(), "bilingual.xlf")
    detected = detect_and_validate_document(path, "bilingual.xlf", settings)
    assert detected.detected_format == "mqxliff"
    result = _parse(path, settings)
    assert result.detected.detected_format == "mqxliff"
    assert result.stats["total_segments"] == 2


def test_mqxliff_plain_xliff_export_with_mqxliff_extension_is_rejected(
    tmp_path: Path,
) -> None:
    """memoQ's "plain XLIFF for other tools" keeps the .mqxliff name but has no MQ usage."""
    settings = _settings(tmp_path)
    path = _write(tmp_path, plain_xliff_renamed_mqxliff(), "plain.mqxliff")
    with pytest.raises(CatDomainError) as excinfo:
        detect_and_validate_document(path, "plain.mqxliff", settings)
    assert excinfo.value.code is DiagnosticErrorCode.MQXLIFF_DIALECT_UNRECOGNIZED
    assert excinfo.value.diagnostics["reason"] == "no_mq_namespace_evidence"
    assert ".xlf" in (excinfo.value.recovery_hint or "")


def test_mqxliff_unused_mq_namespace_declaration_is_not_evidence(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, unused_mq_namespace_mqxliff(), "unused.mqxliff")
    with pytest.raises(CatDomainError) as excinfo:
        detect_and_validate_document(path, "unused.mqxliff", settings)
    assert excinfo.value.code is DiagnosticErrorCode.MQXLIFF_DIALECT_UNRECOGNIZED
    assert excinfo.value.diagnostics["mq_namespace_declared_without_usage"] is True


def test_mqxliff_generic_xliff_is_not_false_positived(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, generic_xliff_without_mq_markers(), "generic.xlf")
    detected = detect_and_validate_document(path, "generic.xlf", settings)
    assert detected.detected_format == "xliff"
    assert detected.filter_id == "xliff-interchange-v1"


def test_mqxliff_vendor_containers_and_dialect_confusion_are_typed(
    tmp_path: Path,
) -> None:
    settings = _settings(tmp_path)
    mqxlz = tmp_path / "package.mqxlz"
    mqxlz.write_bytes(b"PK\x03\x04synthetic-zip")
    with pytest.raises(CatDomainError) as excinfo:
        detect_and_validate_document(mqxlz, "package.mqxlz", settings)
    assert excinfo.value.code is DiagnosticErrorCode.MQXLIFF_PACKAGE_UNSUPPORTED
    assert excinfo.value.diagnostics["vendor_dialect"] == "mqxliff_package"
    assert "skeleton.xml" in excinfo.value.message

    # Phrase/Memsource MXLIFF is a *supported* format, so a memoQ document renamed `.mxliff`
    # is no longer an "unsupported vendor container": it is a dialect confusion that names
    # both dialects and tells the user which extension to use.
    mxliff = _write(tmp_path, basic_mqxliff(), "phrase.mxliff")
    with pytest.raises(CatDomainError) as excinfo2:
        detect_and_validate_document(mxliff, "phrase.mxliff", settings)
    assert excinfo2.value.code is DiagnosticErrorCode.MXLIFF_DIALECT_UNRECOGNIZED
    assert excinfo2.value.diagnostics["reason"] == "memoq_dialect_detected"
    assert ".mqxliff" in (excinfo2.value.recovery_hint or "")


# ── Structure, identity and ordering ─────────────────────────────────────


def test_mqxliff_ingest_identity_ordering_and_no_resegmentation(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    app = create_app(settings)
    with TestClient(app) as client:
        project_id = _create_project(client, "MQXLIFF Ingest")
        doc = _upload(client, project_id, basic_mqxliff().encode(), "basic.mqxliff")
        stats = _stats(app, doc["id"])["mqxliff"]
        assert stats["dialect"] == "mqxliff-1.x"
        assert stats["files"] == 1
        assert stats["trans_units"] == 2
        assert stats["segments"] == 2
        assert stats["targets_imported"] == 2
        assert stats["status_histogram"]["ManuallyConfirmed"] == 1
        assert stats["files_with_docinfo"] == 1
        assert stats["files_with_tagdefinition"] == 1
        assert stats["tool_names"] == ["MemoQ"]

        segments = _segments(client, doc["id"])
        assert [s["source_plain"] for s in segments] == [
            "Hello world.",
            "Second segment.",
        ]
        # One CAT segment per memoQ trans-unit: no sentence re-segmentation.
        assert [s["ordinal_in_node"] for s in segments] == [0, 0]
        assert [s["target_text"] for s in segments] == ["Ciao mondo.", "Secondo segmento."]
        assert [s["status"] for s in segments] == ["confirmed", "translated"]
        assert all(s["last_origin"] == "import" for s in segments)
        assert segments[0]["natural_key"] != segments[1]["natural_key"]
        assert "trans-unit 1" in segments[0]["breadcrumb"]


def test_mqxliff_multifile_documents_keep_file_identity(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    result = _parse(_write(tmp_path, multifile_mqxliff(), "multi.mqxliff"), settings)
    nodes = [n for n in result.nodes if n.translatable]
    assert [n.part_name for n in nodes] == ["doc_a.docx", "doc_b.docx"]
    assert [n.locator_json["tu_key"] for n in nodes] == [
        "doc_a.docx#tu-0:1",
        "doc_b.docx#tu-0:1",
    ]
    stats = result.stats["mqxliff"]
    assert stats["files"] == 2
    assert stats["files_with_mq_id"] == 2


def test_mqxliff_file_without_mq_id_is_reported_but_usable(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    result = _parse(_write(tmp_path, no_mq_id_mqxliff(), "nomqid.mqxliff"), settings)
    assert result.stats["mqxliff"]["files_with_mq_id"] == 0
    codes = {w["code"] for w in result.warnings}
    assert "mqxliff.file_without_mq_id" in codes
    assert result.stats["total_segments"] == 1


def test_mqxliff_empty_unit_is_preserved_without_a_segment(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    result = _parse(_write(tmp_path, empty_unit_mqxliff(), "empty.mqxliff"), settings)
    assert result.stats["mqxliff"]["empty_units"] == 1
    assert result.stats["total_segments"] == 1
    assert "mqxliff.empty_unit_preserved" in {w["code"] for w in result.warnings}


# ── States, locking and protection ───────────────────────────────────────


def test_mqxliff_state_mapping_and_import_gating(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    result = _parse(_write(tmp_path, state_variants_mqxliff(), "states.mqxliff"), settings)
    segments = [s for node in result.nodes for s in node.segments]
    statuses = {s.source_plain: s.initial_status for s in segments}
    assert statuses == {
        "Not started.": "",
        "Partially edited.": "translated",
        "Machine translated.": "draft",
        "Pre translated.": "draft",
        "Manually confirmed.": "confirmed",
        "Reviewer one.": "reviewed",
        "Proofread segment.": "reviewed",
    }
    stats = result.stats["mqxliff"]
    assert stats["targets_imported"] == 6
    # The NotStarted unit ships a copy of its source: it is reported, never imported.
    assert stats["targets_status_skipped"] == 1
    assert stats["targets_rejected"] == 0
    assert "mqxliff.target_state_not_imported" in {w["code"] for w in result.warnings}


def test_mqxliff_locked_and_translate_no_units_are_protected(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    result = _parse(
        _write(tmp_path, protected_and_locked_mqxliff(), "locked.mqxliff"), settings
    )
    protected = [n for n in result.nodes if not n.translatable]
    reasons = sorted(n.locator_json["reason"] for n in protected)
    # memoQ writes both flags on a locked segment; `translate="no"` alone is also protected.
    assert reasons == ["mq_locked+translate_no", "translate_no"]
    assert all(n.story_kind == "mqxliff_protected" for n in protected)
    stats = result.stats["mqxliff"]
    assert stats["protected_units"] == 2
    assert stats["locked_units"] == 1
    assert stats["translate_no_units"] == 2
    assert stats["targets_imported"] == 1
    assert "mqxliff.protected_units_preserved" in {w["code"] for w in result.warnings}


def test_mqxliff_unknown_status_is_preserved_never_upgraded(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    result = _parse(_write(tmp_path, unknown_status_mqxliff(), "rejected.mqxliff"), settings)
    stats = result.stats["mqxliff"]
    assert stats["unknown_status_units"] == 1
    assert stats["targets_imported"] == 0
    assert result.nodes[0].segments[0].initial_status == ""
    assert {
        "mqxliff.unknown_status_preserved",
        "mqxliff.target_state_not_imported",
    } <= {w["code"] for w in result.warnings}

    # Exporting a rewrite of that unit fails closed instead of guessing a memoQ state.
    nodes = _export_nodes(result, target_text="Testo nuovo per {source}", status="translated")
    with pytest.raises(CatDomainError) as excinfo:
        _reconstruct(
            _write(tmp_path, unknown_status_mqxliff(), "rejected.mqxliff"), nodes, settings
        )
    assert excinfo.value.code is DiagnosticErrorCode.MQXLIFF_UNKNOWN_STATE
    assert excinfo.value.diagnostics["mq_status"] == "Rejected"


def test_mqxliff_proofread_flag_transitions_only_on_rewrite(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, inline_codes_mqxliff(), "proofread.mqxliff")
    result = _parse(path, settings)
    assert result.stats["mqxliff"]["proofread_units"] == 1

    # Rewriting to `translated` (-> PartiallyEdited) must not leave a stale proofread flag.
    nodes = _export_nodes(
        result, target_text="Riscritto: {source}", status="translated"
    )
    summary = _reconstruct(path, nodes, settings)
    report = summary.validation_report
    assert report["proofread_flags_cleared"] == 1
    root = etree.fromstring(summary.output_bytes.lstrip(b"\xef\xbb\xbf"))
    unit = root.find(f"{{{XLIFF_NS}}}file/{{{XLIFF_NS}}}body/{{{XLIFF_NS}}}trans-unit")
    assert unit.get(f"{{{MQ_NS}}}status") == "PartiallyEdited"
    assert unit.get(f"{{{MQ_NS}}}segmentproofread") is None

    # Rewriting to `reviewed` (-> Proofread) keeps the document's own flag by leaving it.
    nodes_reviewed = _export_nodes(
        result, target_text="Riletto: {source}", status="reviewed"
    )
    summary2 = _reconstruct(path, nodes_reviewed, settings)
    assert summary2.validation_report["proofread_flags_cleared"] == 0
    root2 = etree.fromstring(summary2.output_bytes.lstrip(b"\xef\xbb\xbf"))
    unit2 = root2.find(f"{{{XLIFF_NS}}}file/{{{XLIFF_NS}}}body/{{{XLIFF_NS}}}trans-unit")
    assert unit2.get(f"{{{MQ_NS}}}status") == "Proofread"
    assert unit2.get(f"{{{MQ_NS}}}segmentproofread") == "segmentproofread"


# ── Inline codes, placeholders and metadata ──────────────────────────────


def test_mqxliff_inline_codes_round_trip_and_memoq_payload_survives(
    tmp_path: Path,
) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, inline_codes_mqxliff(), "inline.mqxliff")
    result = _parse(path, settings)
    node = next(n for n in result.nodes if n.translatable)
    segment = node.segments[0]
    assert segment.initial_target is not None
    # Platform tagged text keeps every memoQ code as an atomic token, in document order.
    registry = node.locator_json["tag_registry"]
    ordered = list(registry.values())
    assert [spec["tag_code"] for spec in ordered] == [
        "g1",
        "g2",
        "x1",
        "ph1",
        "g3",
        "g4",
    ]
    # The registry remembers the verified memoQ element behind each token, so export re-emits
    # bpt/ept/it/et/mrk instead of flattening everything into generic <g>/<ph>.
    assert [spec["native_ref"]["xliff_element"] for spec in ordered] == [
        "bpt",
        "g",
        "x",
        "ph",
        "it",
        "mrk",
    ]
    for spec in ordered:
        assert f"<{spec['tag_code']}>" in segment.initial_target or (
            f"<{spec['tag_code']}/>" in segment.initial_target
        )
    bpt = ordered[0]["native_ref"]
    assert bpt["attributes"]["id"] == "1"
    assert bpt["attributes"]["ctype"] == "bold"
    assert bpt["close_element"] == "ept"
    assert ordered[4]["native_ref"]["attributes"]["id"] == "5"
    assert ordered[4]["native_ref"]["close_element"] == "et"
    assert ordered[3]["native_ref"]["has_payload"] is True

    nodes = _export_nodes(result, target_text="Riscritto: {source}", status="confirmed")
    summary = _reconstruct(path, nodes, settings)
    out = summary.output_bytes
    # `<ph>` keeps its memoQ payload element and attribute; only insignificant whitespace
    # before `/>` differs because the rewritten unit is re-serialized from the tag registry.
    ph = re.search(rb'<ph id="4" ctype="image">(.*?)</ph>', out)
    assert ph is not None
    assert b"mq:rxt" in ph.group(1) and b'mq:ref="synthetic"' in ph.group(1)
    # The memoQ history payload keeps its own copy of the original target untouched.
    assert b"mq:historical-unit" in out
    assert summary.validation_report["segments_verified"] == 1


def test_mqxliff_placeholders_are_protected_and_carried_over(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, placeholder_mqxliff(), "ph.mqxliff")
    result = _parse(path, settings)
    segment = result.nodes[0].segments[0]
    assert "<ph" in segment.source_text
    assert "{{user}}" not in segment.source_text
    assert segment.initial_target is not None
    assert "{0}" in "".join(
        tag.protected_text or "" for tag in segment.tags if tag.protected_text
    )
    summary = _reconstruct(
        path, _export_nodes(result, target_text="Tradotto: {source}"), settings
    )
    assert summary.validation_report["segments_verified"] == 1
    assert b"{0}" in summary.output_bytes


def test_mqxliff_target_codes_pair_structurally_when_ids_were_renumbered(
    tmp_path: Path,
) -> None:
    """memoQ may restart inline-code ids per container; pairing is structural, never by id."""
    settings = _settings(tmp_path)
    path = _write(tmp_path, renumbered_target_ids_mqxliff(), "renumbered.mqxliff")
    result = _parse(path, settings)
    segment = next(s for node in result.nodes for s in node.segments)
    assert result.stats["mqxliff"]["targets_imported"] == 1
    # The carried-over target is re-expressed on the *source* codes so the editor and the
    # exporter stay consistent (target ids 7/8/9 map onto source codes 1/2/3).
    assert segment.initial_target is not None
    assert "<g1>grassetto <ph1/></g1> e <x1/>" == segment.initial_target
    registry = next(n for n in result.nodes if n.translatable).locator_json["tag_registry"]
    assert [spec["native_ref"]["xliff_id"] for spec in registry.values()] == ["1", "2", "3"]

    # A target whose shape genuinely differs is still refused, never guessed.
    bad = _write(tmp_path, target_inline_shape_mismatch_mqxliff(), "bad_target.mqxliff")
    bad_result = _parse(bad, settings)
    assert bad_result.stats["mqxliff"]["targets_rejected"] == 1
    assert all(not (s.initial_target or "") for node in bad_result.nodes for s in node.segments)


def test_mqxliff_export_refuses_multi_segment_nodes(tmp_path: Path) -> None:
    """One memoQ trans-unit holds exactly one segment; a mismatched payload must fail closed."""
    settings = _settings(tmp_path, "multi.db")
    path = _write(tmp_path, basic_mqxliff(), "multi.mqxliff")
    result = _parse(path, settings)
    nodes = _export_nodes(result, target_text="Riscritto: {source}")
    node = nodes[0]
    nodes[0] = NodeExportInput(
        node_id=node.node_id,
        part_name=node.part_name,
        structural_path=node.structural_path,
        locator_json=node.locator_json,
        segments=[node.segments[0], node.segments[0]],
        statuses=["translated", "translated"],
    )
    with pytest.raises(CatDomainError) as excinfo:
        _reconstruct(path, nodes, settings)
    assert excinfo.value.code is DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED


def test_mqxliff_metadata_and_history_are_preserved_on_rewrite(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, metadata_mqxliff(), "meta.mqxliff")
    result = _parse(path, settings)
    stats = result.stats["mqxliff"]
    assert stats["notes"] == 2
    assert stats["context_values"] == 1
    assert stats["history_containers"] >= 1
    assert "mqxliff.unit_notes_preserved" in {w["code"] for w in result.warnings}

    summary = _reconstruct(
        path, _export_nodes(result, target_text="Riscritto: {source}"), settings
    )
    out = summary.output_bytes
    # CDATA-embedded memoQ version payload is re-emitted as CDATA, not escaped text.
    assert b"<![CDATA[" in out
    assert b"&lt;MinorVersionDetailsImport" not in out
    assert b"<mq:warnings40>" in out
    assert b'<note from="synthetic">' in out
    assert b"x-mmq-structural-context" in out
    report = summary.validation_report
    assert report["preserved_metadata_verified"] is True
    assert report["segments_rewritten"] == 1
    assert report["state_records_updated"] == 1


def test_mqxliff_rtl_targets_round_trip(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, rtl_mqxliff(), "rtl.mqxliff")
    result = _parse(path, settings)
    assert result.nodes[0].segments[0].initial_target == "ترجمة اصطناعية للاختبار."
    summary = _reconstruct(
        path, _export_nodes(result, target_text="{source} — ترجمة"), settings
    )
    assert "ترجمة".encode() in summary.output_bytes


# ── Target carry-over gating ─────────────────────────────────────────────


def test_mqxliff_target_language_mismatch_is_not_imported(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    result = _parse(
        _write(tmp_path, target_language_mismatch_mqxliff(), "fr.mqxliff"), settings
    )
    stats = result.stats["mqxliff"]
    assert stats["targets_imported"] == 0
    assert stats["targets_language_skipped"] == 1
    assert result.nodes[0].segments[0].initial_target == ""
    assert "mqxliff.target_language_mismatch_ignored" in {
        w["code"] for w in result.warnings
    }


def test_mqxliff_missing_target_language_is_not_imported(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    result = _parse(
        _write(tmp_path, missing_target_language_mqxliff(), "nolang.mqxliff"), settings
    )
    assert result.stats["mqxliff"]["targets_imported"] == 0
    assert "mqxliff.target_language_missing" in {w["code"] for w in result.warnings}


def test_mqxliff_structural_placeholder_mismatch_is_not_imported(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    result = _parse(
        _write(tmp_path, placeholder_mismatch_target_mqxliff(), "mismatch.mqxliff"),
        settings,
    )
    stats = result.stats["mqxliff"]
    assert stats["targets_imported"] == 0
    assert stats["targets_rejected"] == 1
    assert "mqxliff.target_rejected_structural" in {w["code"] for w in result.warnings}


# ── Export: zero-change identity, changed export, determinism ────────────


@pytest.mark.parametrize(
    "name,payload",
    [
        ("basic.mqxliff", basic_mqxliff()),
        ("inline.mqxliff", inline_codes_mqxliff()),
        ("meta.mqxliff", metadata_mqxliff()),
        ("locked.mqxliff", protected_and_locked_mqxliff()),
        ("multi.mqxliff", multifile_mqxliff()),
        ("ph.mqxliff", placeholder_mqxliff()),
    ],
)
def test_mqxliff_no_op_export_is_byte_identical(
    tmp_path: Path, name: str, payload: str
) -> None:
    settings = _settings(tmp_path, f"noop_{name}.db")
    path = _write(tmp_path, payload, name)
    raw = path.read_bytes()
    result = _parse(path, settings)
    summary = _reconstruct(path, _export_nodes(result), settings)
    assert summary.output_bytes == raw
    assert summary.validation_report["no_op_byte_identical"] is True
    assert hashlib.sha256(summary.output_bytes).hexdigest() == hashlib.sha256(raw).hexdigest()


def test_mqxliff_changed_export_is_structural_and_deterministic(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "changed.db")
    path = _write(tmp_path, state_variants_mqxliff(), "states.mqxliff")
    result = _parse(path, settings)
    nodes = _export_nodes(
        result,
        target_text="Riscritto: {source}",
        status="confirmed",
        skip_sources={"Not started."},
    )
    first = _reconstruct(path, nodes, settings)
    second = _reconstruct(path, nodes, settings)
    assert first.output_bytes == second.output_bytes
    report = first.validation_report
    assert report["no_op_byte_identical"] is False
    assert report["reparse_ok"] is True
    assert report["deterministic_reserialization"] is True
    assert report["segments_rewritten"] == 6
    assert report["segments_verified"] == 6
    assert report["protected_units_untouched"] == 0

    out = first.output_bytes.lstrip(b"\xef\xbb\xbf")
    root = etree.fromstring(out)
    units = root.findall(f"{{{XLIFF_NS}}}file/{{{XLIFF_NS}}}body/{{{XLIFF_NS}}}trans-unit")
    assert [u.get("id") for u in units] == ["1", "2", "3", "4", "5", "6", "7"]
    # The NotStarted unit had no VeritasCAT translation and is untouched, state included.
    assert units[0].get(f"{{{MQ_NS}}}status") == "NotStarted"
    assert "".join(units[0].find(f"{{{XLIFF_NS}}}target").itertext()) == "Not started."
    # Rewritten units carry the mapped memoQ state.
    assert units[4].get(f"{{{MQ_NS}}}status") == "ManuallyConfirmed"
    assert units[6].get(f"{{{MQ_NS}}}status") == "ManuallyConfirmed"
    # memoQ bookkeeping never changes.
    assert units[1].get(f"{{{MQ_NS}}}percent") == "101"
    assert units[1].get(f"{{{MQ_NS}}}segmentguid").startswith("00000000-0000-4000-8000-")


def test_mqxliff_export_refuses_tag_loss(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, inline_codes_mqxliff(), "inline.mqxliff")
    result = _parse(path, settings)
    node = next(n for n in result.nodes if n.translatable)
    source = node.segments[0].source_text
    import re

    from app.filters.docx.exporter import NodeExportInput

    stripped = re.sub(r"</?[A-Za-z]+\d+\s*/>|</?[A-Za-z]+\d+>", "", node.segments[0].source_text)
    node_input = NodeExportInput(
        node_id="1",
        part_name=node.part_name,
        structural_path=node.structural_path,
        locator_json=node.locator_json,
        segments=[(0, 1, source, stripped)],
        statuses=["translated"],
    )
    with pytest.raises(CatDomainError) as excinfo:
        _reconstruct(path, [node_input], settings)
    assert excinfo.value.code is DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED
    assert "inline codes" in excinfo.value.message


# ── API-level delivery, jobs and re-import ───────────────────────────────


def test_mqxliff_translated_export_reimport_and_delivery_record(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "export.db")
    app = create_app(settings)
    with TestClient(app) as client:
        project_id = _create_project(client, "MQXLIFF Export")
        doc = _upload(
            client, project_id, state_variants_mqxliff().encode(), "states.mqxliff"
        )
        segments = _segments(client, doc["id"])
        assert len(segments) == 7
        # "Not started." carries a source copy in memoQ and is not imported: translate it.
        editable = [s for s in segments if s["source_plain"] != "Pre translated."]
        for index, seg in enumerate(editable):
            _save(client, seg, f"Tradotto {index} — {seg['source_plain']}", f"mq-{index}")

        report = _export(client, doc["id"])
        validation = report["validation"]
        assert validation["valid"] is True
        assert validation["no_op_byte_identical"] is False
        assert validation["segments_rewritten"] == len(editable)
        assert validation["segments_verified"] == len(editable)
        assert validation["preserved_metadata_verified"] is True
        assert report["export_format"] == "mqxliff"
        assert report["export_filename"].endswith(".mqxliff")

        out = client.get(
            f"/api/v1/artifacts/{report['export_artifact_id']}/download"
        ).content
        assert out.startswith(b"\xef\xbb\xbf")
        root = etree.fromstring(out.lstrip(b"\xef\xbb\xbf"))
        units = root.findall(f"{{{XLIFF_NS}}}file/{{{XLIFF_NS}}}body/{{{XLIFF_NS}}}trans-unit")
        assert [u.get("id") for u in units] == ["1", "2", "3", "4", "5", "6", "7"]
        statuses = [u.get(f"{{{MQ_NS}}}status") for u in units]
        # Saved as 'translated' -> memoQ PartiallyEdited; the untouched PreTranslated unit
        # keeps its own state.
        assert statuses == [
            "PartiallyEdited",
            "PartiallyEdited",
            "PartiallyEdited",
            "PreTranslated",
            "PartiallyEdited",
            "PartiallyEdited",
            "PartiallyEdited",
        ]
        assert b"<![CDATA[" in out

        with Session(app.state.db_manager.engine) as db:
            delivery = db.scalar(
                select(ExportDelivery).where(ExportDelivery.document_id == doc["id"])
            )
            assert delivery is not None
            assert delivery.export_format == "mqxliff"
            assert delivery.filename.endswith(".mqxliff")
            jobs = db.scalars(
                select(ProcessingJob)
                .where(
                    ProcessingJob.source_file_version_id
                    == doc["source_file_version_id"]
                )
                .order_by(ProcessingJob.created_at.desc())
            ).all()
            assert jobs
            assert any(job.job_type == "export_document" for job in jobs)
            assert all(job.job_type != "export_mqxliff" for job in jobs)

        # Re-import: identity is stable and the shipped translations come back.
        project2 = _create_project(client, "MQXLIFF Export Reimport")
        doc2 = _upload(client, project2, out, "states.mqxliff")
        stats2 = _stats(app, doc2["id"])["mqxliff"]
        assert stats2["segments"] == 7
        reimported = _segments(client, doc2["id"])
        assert len(reimported) == len(segments)
        assert (
            sum(1 for s in reimported if (s["target_text"] or "").startswith("Tradotto"))
            == len(editable)
        )
        with Session(app.state.db_manager.engine) as db:
            keys_a = {
                r[0]
                for r in db.execute(
                    text("SELECT natural_key FROM segments WHERE document_id = :d"),
                    {"d": doc["id"]},
                ).all()
            }
            keys_b = {
                r[0]
                for r in db.execute(
                    text("SELECT natural_key FROM segments WHERE document_id = :d"),
                    {"d": doc2["id"]},
                ).all()
            }
        assert keys_a == keys_b


# ── Rejections ───────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "payload,expected_code",
    [
        (duplicate_unit_id_mqxliff(), DiagnosticErrorCode.MQXLIFF_DUPLICATE_UNIT_ID),
        (missing_unit_id_mqxliff(), DiagnosticErrorCode.MQXLIFF_MISSING_UNIT_ID),
        (missing_source_mqxliff(), DiagnosticErrorCode.MQXLIFF_MALFORMED),
        (multiple_source_mqxliff(), DiagnosticErrorCode.MQXLIFF_MALFORMED),
        (multiple_target_mqxliff(), DiagnosticErrorCode.MQXLIFF_MALFORMED),
        (seg_source_mqxliff(), DiagnosticErrorCode.MQXLIFF_UNSUPPORTED_STRUCTURE),
        (nested_seg_mark_mqxliff(), DiagnosticErrorCode.MQXLIFF_UNSUPPORTED_STRUCTURE),
        (nested_trans_unit_mqxliff(), DiagnosticErrorCode.MQXLIFF_UNSUPPORTED_STRUCTURE),
        (foreign_namespace_element_mqxliff(), DiagnosticErrorCode.MQXLIFF_UNSUPPORTED_STRUCTURE),
        (unsupported_inline_mqxliff(), DiagnosticErrorCode.MQXLIFF_UNSUPPORTED_INLINE),
        (mq_payload_inside_segment_mqxliff(), DiagnosticErrorCode.MQXLIFF_UNSUPPORTED_INLINE),
        (unbalanced_inline_mqxliff(), DiagnosticErrorCode.MQXLIFF_MALFORMED),
        (crossed_pair_mqxliff(), DiagnosticErrorCode.MQXLIFF_MALFORMED),
        (mismatched_pair_ids_mqxliff(), DiagnosticErrorCode.MQXLIFF_MALFORMED),
        (unsupported_version_mqxliff(), DiagnosticErrorCode.MQXLIFF_UNSUPPORTED_VERSION),
        (wrong_namespace_mqxliff(), DiagnosticErrorCode.XLIFF_NAMESPACE_MISMATCH),
        (not_xliff_root_mqxliff(), DiagnosticErrorCode.EXTENSION_SIGNATURE_MISMATCH),
        (xxe_mqxliff(), DiagnosticErrorCode.XML_ENTITY_OR_DTD_DISALLOWED),
        (deep_xml_mqxliff(), DiagnosticErrorCode.XML_DEPTH_EXCEEDED),
    ],
)
def test_mqxliff_rejects_malformed_or_unsupported_documents(
    tmp_path: Path, payload: str, expected_code: DiagnosticErrorCode
) -> None:
    # The deep-nesting fixture stays below libxml2's own 256-level limit, so the platform
    # depth guard is exercised by tightening `max_xml_depth` rather than enabling `huge_tree`.
    depth_guard = expected_code is DiagnosticErrorCode.XML_DEPTH_EXCEEDED
    settings = _settings(
        tmp_path, "reject.db", **({"max_xml_depth": 16} if depth_guard else {})
    )
    path = _write(tmp_path, payload, "bad.mqxliff")
    with pytest.raises(CatDomainError) as excinfo:
        _parse(path, settings)
    assert excinfo.value.code is expected_code, (
        excinfo.value.code,
        excinfo.value.message,
    )


def test_mqxliff_rejections_surface_via_api(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "reject_api.db")
    app = create_app(settings)
    with TestClient(app) as client:
        project_id = _create_project(client, "MQXLIFF Rejections")
        res = client.post(
            f"/api/v1/projects/{project_id}/documents",
            files={"file": ("bad.mqxliff", plain_xliff_renamed_mqxliff().encode(), MQ_MEDIA)},
        )
        assert res.status_code == 400, res.text
        body = res.json()
        detail = body.get("detail", body)
        assert detail["error_code"] == "MQXLIFF_DIALECT_UNRECOGNIZED"
        assert detail["stage"] == "interchange_parse"
        assert "memoQ" in detail["message"]


# ── Capabilities and non-regression ──────────────────────────────────────


def test_mqxliff_capability_reporting_is_honest(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "caps.db")
    app = create_app(settings)
    with TestClient(app) as client:
        health = client.get("/api/v1/health").json()
        formats = health["supported_formats_v1"]
        assert "mqxliff" in formats["documents"]
        assert any(item.startswith("mqxliff") for item in formats["interchange"])

        project_id = _create_project(client, "MQXLIFF Capability Preview")
        doc = _upload(client, project_id, inline_codes_mqxliff().encode(), "caps.mqxliff")
        preview = client.get(f"/api/v1/documents/{doc['id']}/preview")
        assert preview.status_code == 200, preview.text
        payload = preview.json()
        assert payload["fidelity_tier"] == 1
        assert payload["format"] == "mqxliff"
        assert "memoQ" in payload["fidelity_label"]
        assert payload["visual_preview_capability"]["supported"] is False

    visual = get_backend_visual_format_capability("mqxliff")
    assert visual["supported"] is False
    assert visual["support_status"] == "unsupported"
    assert visual["canonical_extension"] == ".mqxliff"
    assert "no page preview" in visual["honest_explanation"] or (
        "no page preview is fabricated" in visual["honest_explanation"]
    )


def test_mqxliff_does_not_change_generic_xliff_or_sdlxliff_behaviour(
    tmp_path: Path,
) -> None:
    settings = _settings(tmp_path, "regression.db")
    xliff_path = _write(tmp_path, basic_xliff(), "sample.xlf")
    xliff_detected = detect_and_validate_document(xliff_path, "sample.xlf", settings)
    assert xliff_detected.detected_format == "xliff"
    xliff_result = _parse(xliff_path, settings)
    assert xliff_result.stats["total_segments"] >= 1

    sdl_path = _write(tmp_path, basic_sdlxliff(), "sample.sdlxliff")
    sdl_detected = detect_and_validate_document(sdl_path, "sample.sdlxliff", settings)
    assert sdl_detected.detected_format == "sdlxliff"

    # A memoQ document named .sdlxliff is still not a Studio file: the SDL filter rejects it
    # instead of guessing, and the diagnostic points at the memoQ dialect.
    memoq_as_sdl = _write(tmp_path, basic_mqxliff(), "memoq.sdlxliff")
    with pytest.raises(CatDomainError) as excinfo:
        detect_and_validate_document(memoq_as_sdl, "memoq.sdlxliff", settings)
    assert excinfo.value.code is DiagnosticErrorCode.SDLXLIFF_DIALECT_UNRECOGNIZED
