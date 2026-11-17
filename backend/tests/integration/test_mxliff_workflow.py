"""End-to-end Phrase/Memsource MXLIFF specialist workflow.

Covers dialect detection (Phrase namespace evidence, never the extension), one-trans-unit-per-
segment identity and ordering (including the verified fact that ``trans-unit/@id`` is *not* stable
across exports), ``m:confirmed``/``m:level`` state mapping and ``m:locked`` protection, inline-mark
token integrity (``{1}``, ``{2>…<2}``, letter-id intrinsic pairs, placeholders), metadata /
comment / annotation / CDATA-skeleton preservation, strict target carry-over gating (language +
state + mark structure), zero-change byte identity, changed-target export + re-import, deterministic
export, export-side tag-loss / unknown-state / unrepresentable-status failures, delivery/job
persistence, capability declarations, and non-regression of the memoQ, SDL and generic XLIFF paths.

All fixtures are synthetic (``tests/fixtures/mxliff_factory.py``). No claim is made that any of this
was tested against a live Phrase TMS account.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from app.config import Settings
from app.db.models import ExportDelivery, ProcessingJob
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode
from app.filters.base import NodeExportInput
from app.filters.detector import detect_and_validate_document
from app.filters.registry import parse_document_package, reconstruct_document_package
from app.main import create_app
from app.services.visual_preview_service import get_backend_visual_format_capability
from fastapi.testclient import TestClient
from lxml import etree
from sqlalchemy import select, text
from sqlalchemy.orm import Session
from tests.fixtures.mqxliff_factory import basic_mqxliff
from tests.fixtures.mxliff_factory import (
    MX_NS,
    XLIFF_NS,
    basic_mxliff,
    crossed_marks_mxliff,
    deep_xml_mxliff,
    duplicate_unit_id_mxliff,
    empty_unit_mxliff,
    foreign_namespace_element_mxliff,
    inconsistent_confirmed_mxliff,
    inline_element_in_source_mxliff,
    inline_marks_mxliff,
    mark_set_mismatch_target_mxliff,
    memoq_renamed_mxliff,
    metadata_mxliff,
    metadata_with_unprefixed_skeleton_mxliff,
    missing_source_mxliff,
    missing_target_language_mxliff,
    missing_unit_id_mxliff,
    mrk_unit_mxliff,
    multifile_mxliff,
    multiple_source_mxliff,
    multiple_target_mxliff,
    nested_marks_mxliff,
    nested_trans_unit_mxliff,
    no_units_mxliff,
    noncanonical_mark_ids_mxliff,
    not_xliff_root_mxliff,
    placeholder_mismatch_target_mxliff,
    placeholder_mxliff,
    plain_xliff_renamed_mxliff,
    protected_and_locked_mxliff,
    repeated_open_mark_mxliff,
    rtl_mxliff,
    seg_source_mxliff,
    stray_close_mark_mxliff,
    target_language_mismatch_mxliff,
    unclosed_pair_mxliff,
    unknown_confirmed_mxliff,
    unknown_lock_value_mxliff,
    unknown_target_mark_mxliff,
    unstable_id_mxliff,
    unsupported_version_mxliff,
    unused_mx_namespace_mxliff,
    workflow_levels_mxliff,
    wrong_namespace_mxliff,
    xxe_mxliff,
)
from tests.fixtures.sdlxliff_factory import basic_sdlxliff
from tests.fixtures.xliff_factory import basic_xliff

MX_MEDIA = "application/x-mxliff+xml"


def _settings(tmp_path: Path, name: str = "mxliff_wf.db", **kwargs) -> Settings:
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


def _create_project(client: TestClient, name: str, target_locale: str = "it-IT") -> str:
    res = client.post(
        "/api/v1/projects",
        json={"name": name, "source_locale": "en-US", "target_locale": target_locale},
    )
    assert res.status_code in (200, 201), res.text
    return res.json()["id"]


def _upload(client: TestClient, project_id: str, payload: bytes, name: str) -> dict:
    res = client.post(
        f"/api/v1/projects/{project_id}/documents",
        files={"file": (name, payload, MX_MEDIA)},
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
):
    """Build export inputs from a parsed document (direct-registry export path)."""
    nodes = []
    for node in result.nodes:
        if not node.translatable or not node.segments:
            continue
        segments = []
        for seg in node.segments:
            value = (
                target_text.format(source=seg.source_text)
                if target_text is not None
                else ""
            )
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
        detected_format="mxliff",
        filename=name or path.name,
        target_locale="it-IT",
        settings=settings,
    )


# ── Dialect detection ────────────────────────────────────────────────────


def test_mxliff_detection_requires_phrase_namespace_usage(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    detected = detect_and_validate_document(
        _write(tmp_path, basic_mxliff(), "basic.mxliff"), "basic.mxliff", settings
    )
    assert detected.detected_format == "mxliff"
    assert detected.filter_id == "mxliff-phrase-v1"
    assert detected.canonical_extension == ".mxliff"
    assert detected.media_type.startswith(MX_MEDIA)
    warning = detected.package_warnings[0]
    assert warning["code"] == "mxliff.dialect_detected"
    assert any(item == "attribute:xliff/@version" for item in warning["evidence"])
    assert any(item.startswith("element:") for item in warning["evidence"])


def test_mxliff_detected_from_xlf_extension_by_dialect(tmp_path: Path) -> None:
    """Report §16.2 rule 1: a Phrase document named .xlf is still MXLIFF."""
    settings = _settings(tmp_path)
    path = _write(tmp_path, basic_mxliff(), "bilingual.xlf")
    detected = detect_and_validate_document(path, "bilingual.xlf", settings)
    assert detected.detected_format == "mxliff"
    result = _parse(path, settings)
    assert result.detected.detected_format == "mxliff"
    assert result.stats["total_segments"] == 2


def test_mxliff_plain_xliff_with_mxliff_extension_is_rejected(tmp_path: Path) -> None:
    """A generic XLIFF 1.2 document renamed .mxliff is not guessed into the Phrase filter."""
    settings = _settings(tmp_path)
    path = _write(tmp_path, plain_xliff_renamed_mxliff(), "plain.mxliff")
    with pytest.raises(CatDomainError) as excinfo:
        detect_and_validate_document(path, "plain.mxliff", settings)
    assert excinfo.value.code is DiagnosticErrorCode.MXLIFF_DIALECT_UNRECOGNIZED
    assert excinfo.value.diagnostics["reason"] == "no_mx_namespace_evidence"
    assert ".xlf" in (excinfo.value.recovery_hint or "")


def test_mxliff_unused_namespace_declaration_is_not_evidence(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, unused_mx_namespace_mxliff(), "unused.mxliff")
    with pytest.raises(CatDomainError) as excinfo:
        detect_and_validate_document(path, "unused.mxliff", settings)
    assert excinfo.value.code is DiagnosticErrorCode.MXLIFF_DIALECT_UNRECOGNIZED
    assert excinfo.value.diagnostics["mx_namespace_declared_without_usage"] is True


def test_mxliff_memoq_document_renamed_is_refused_with_a_memoq_hint(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, memoq_renamed_mxliff(), "memoq.mxliff")
    with pytest.raises(CatDomainError) as excinfo:
        detect_and_validate_document(path, "memoq.mxliff", settings)
    assert excinfo.value.code is DiagnosticErrorCode.MXLIFF_DIALECT_UNRECOGNIZED
    assert excinfo.value.diagnostics["reason"] == "memoq_dialect_detected"
    assert ".mqxliff" in (excinfo.value.recovery_hint or "")


def test_mxliff_phrase_document_renamed_mqxliff_is_explained(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, basic_mxliff(), "phrase.mqxliff")
    with pytest.raises(CatDomainError) as excinfo:
        detect_and_validate_document(path, "phrase.mqxliff", settings)
    assert excinfo.value.code is DiagnosticErrorCode.MXLIFF_DIALECT_UNRECOGNIZED
    assert excinfo.value.diagnostics["detected_format"] == "mxliff"
    assert ".mxliff" in (excinfo.value.recovery_hint or "")


def test_mxliff_other_dialects_are_untouched(tmp_path: Path) -> None:
    """Preserve existing detection for generic XLIFF 1.2, SDLXLIFF and memoQ MQXLIFF."""
    settings = _settings(tmp_path)
    assert (
        detect_and_validate_document(
            _write(tmp_path, basic_xliff(), "sample.xlf"), "sample.xlf", settings
        ).detected_format
        == "xliff"
    )
    assert (
        detect_and_validate_document(
            _write(tmp_path, basic_sdlxliff(), "sample.sdlxliff"), "sample.sdlxliff", settings
        ).detected_format
        == "sdlxliff"
    )
    assert (
        detect_and_validate_document(
            _write(tmp_path, basic_mqxliff(), "sample.mqxliff"), "sample.mqxliff", settings
        ).detected_format
        == "mqxliff"
    )
    # A Phrase document named .sdlxliff stays a Studio-dialect rejection.
    with pytest.raises(CatDomainError) as excinfo:
        detect_and_validate_document(
            _write(tmp_path, basic_mxliff(), "phrase.sdlxliff"), "phrase.sdlxliff", settings
        )
    assert excinfo.value.code is DiagnosticErrorCode.SDLXLIFF_DIALECT_UNRECOGNIZED


# ── Structure, identity and ordering ─────────────────────────────────────


def test_mxliff_ingest_identity_ordering_and_no_resegmentation(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    app = create_app(settings)
    with TestClient(app) as client:
        project_id = _create_project(client, "MXLIFF Ingest")
        doc = _upload(client, project_id, basic_mxliff().encode(), "basic.mxliff")
        stats = _stats(app, doc["id"])["mxliff"]
        assert stats["dialect"] == "phrase-mxliff-1.2"
        assert stats["files"] == 1
        assert stats["trans_units"] == 2
        assert stats["segments"] == 2
        assert stats["targets_imported"] == 2
        assert stats["confirmed_histogram"] == {"1": 1, "0": 1}
        assert stats["workflow_levels"] == [1]
        assert stats["files_with_preview_skeleton"] == 1
        assert stats["vendor_users"] == 1

        segments = _segments(client, doc["id"])
        assert [s["source_plain"] for s in segments] == [
            "Synthetic source segment.",
            "Second synthetic segment.",
        ]
        # One CAT segment per Phrase trans-unit: no sentence re-segmentation.
        assert [s["ordinal_in_node"] for s in segments] == [0, 0]
        assert [s["target_text"] for s in segments] == [
            "Segmento sintetico.",
            "Secondo segmento sintetico.",
        ]
        assert [s["status"] for s in segments] == ["confirmed", "translated"]
        assert all(s["last_origin"] == "import" for s in segments)
        assert segments[0]["natural_key"] != segments[1]["natural_key"]
        assert "trans-unit SYNTH_TASK_1:0" in segments[0]["breadcrumb"]


def test_mxliff_identity_is_independent_of_the_unstable_vendor_id(tmp_path: Path) -> None:
    """Two exports of the same document differ in `task-uid`, never in segment identity."""
    settings = _settings(tmp_path)
    first = _parse(_write(tmp_path, unstable_id_mxliff(task_id="TASK_A"), "a.mxliff"), settings)
    second = _parse(_write(tmp_path, unstable_id_mxliff(task_id="TASK_B"), "a.mxliff"), settings)
    keys_a = [n.structural_path for n in first.nodes if n.translatable]
    keys_b = [n.structural_path for n in second.nodes if n.translatable]
    assert keys_a == keys_b == ["SYNTHETIC_01.docx#tu-0", "SYNTHETIC_01.docx#tu-1"]
    assert first.nodes[0].locator_json["unit_id"] == "TASK_A:0"
    assert second.nodes[0].locator_json["unit_id"] == "TASK_B:0"
    assert (
        first.nodes[0].segments[0].natural_key
        == second.nodes[0].segments[0].natural_key
    )


def test_mxliff_multifile_documents_keep_file_identity(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    result = _parse(_write(tmp_path, multifile_mxliff(), "multi.mxliff"), settings)
    nodes = [n for n in result.nodes if n.translatable]
    assert [n.part_name for n in nodes] == ["doc_a.docx", "doc_b.docx"]
    assert [n.locator_json["tu_key"] for n in nodes] == [
        "doc_a.docx#tu-0",
        "doc_b.docx#tu-0",
    ]
    assert result.stats["mxliff"]["files"] == 2


def test_mxliff_empty_unit_is_preserved_without_a_segment(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    result = _parse(_write(tmp_path, empty_unit_mxliff(), "empty.mxliff"), settings)
    assert result.stats["mxliff"]["empty_units"] == 1
    assert result.stats["total_segments"] == 1
    assert "mxliff.empty_unit_preserved" in {w["code"] for w in result.warnings}


def test_mxliff_unprefixed_preview_skeleton_is_accepted(tmp_path: Path) -> None:
    """Genuine Phrase exports write `in-ctx-preview-skel` both prefixed and unprefixed."""
    settings = _settings(tmp_path)
    result = _parse(
        _write(
            tmp_path,
            metadata_with_unprefixed_skeleton_mxliff(),
            "unprefixed.mxliff",
        ),
        settings,
    )
    assert result.stats["mxliff"]["files_with_preview_skeleton"] == 1
    assert result.stats["total_segments"] == 1


# ── States, locking and protection ───────────────────────────────────────


def test_mxliff_confirmed_level_mapping_and_import_gating(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    result = _parse(_write(tmp_path, workflow_levels_mxliff(), "levels.mxliff"), settings)
    segments = [s for node in result.nodes for s in node.segments]
    statuses = {s.source_plain: (s.initial_status, s.initial_target != "") for s in segments}
    assert statuses == {
        "Not confirmed at all.": ("translated", True),
        "Confirmed at the translation step.": ("confirmed", True),
        "Confirmed at the first review step.": ("confirmed", True),
        "Confirmed at the final review step.": ("reviewed", True),
    }
    stats = result.stats["mxliff"]
    assert stats["workflow_levels"] == [3]
    assert stats["confirmed_histogram"] == {"0": 1, "1": 1, "2": 1, "3": 1}
    assert stats["targets_imported"] == 4


def test_mxliff_locked_and_translate_no_units_are_protected(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    result = _parse(
        _write(tmp_path, protected_and_locked_mxliff(), "locked.mxliff"), settings
    )
    protected = [n for n in result.nodes if not n.translatable]
    reasons = sorted(n.locator_json["reason"] for n in protected)
    assert reasons == ["m_locked+translate_no", "translate_no"]
    assert all(n.story_kind == "mxliff_protected" for n in protected)
    stats = result.stats["mxliff"]
    assert stats["protected_units"] == 2
    assert stats["locked_units"] == 1
    assert stats["translate_no_units"] == 2
    assert stats["targets_imported"] == 1
    assert "mxliff.protected_units_preserved" in {w["code"] for w in result.warnings}


def test_mxliff_unknown_confirmed_state_is_preserved_never_upgraded(
    tmp_path: Path,
) -> None:
    settings = _settings(tmp_path)
    result = _parse(
        _write(tmp_path, unknown_confirmed_mxliff("banana"), "banana.mxliff"), settings
    )
    stats = result.stats["mxliff"]
    assert stats["unknown_state_units"] == 1
    assert stats["targets_imported"] == 0
    assert result.nodes[0].segments[0].initial_status == ""
    assert {
        "mxliff.unknown_state_preserved",
        "mxliff.target_state_not_imported",
    } <= {w["code"] for w in result.warnings}

    # Exporting a rewrite of that unit fails closed instead of guessing a Phrase state.
    nodes = _export_nodes(result, target_text="Testo nuovo.")
    with pytest.raises(CatDomainError) as excinfo:
        _reconstruct(
            _write(tmp_path, unknown_confirmed_mxliff("banana"), "banana.mxliff"),
            nodes,
            settings,
        )
    assert excinfo.value.code is DiagnosticErrorCode.MXLIFF_UNKNOWN_STATE
    assert excinfo.value.diagnostics["confirmed"] == "banana"
    assert excinfo.value.diagnostics["reason"] == "unknown_confirmed_state"


def test_mxliff_confirmed_above_workflow_level_is_not_interpreted(tmp_path: Path) -> None:
    """`m:confirmed` is a level: a value above the file's `m:level` is inconsistent."""
    settings = _settings(tmp_path)
    result = _parse(
        _write(tmp_path, inconsistent_confirmed_mxliff(), "inconsistent.mxliff"), settings
    )
    assert result.stats["mxliff"]["unknown_state_units"] == 1
    assert result.stats["mxliff"]["targets_imported"] == 0
    assert result.nodes[0].segments[0].initial_target == ""


def test_mxliff_unknown_lock_value_fails_towards_protected(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    result = _parse(_write(tmp_path, unknown_lock_value_mxliff(), "lock.mxliff"), settings)
    stats = result.stats["mxliff"]
    assert stats["unknown_lock_units"] == 1
    assert stats["protected_units"] == 1
    assert stats["targets_imported"] == 1
    assert "mxliff.unknown_lock_value_preserved" in {w["code"] for w in result.warnings}


# ── Inline marks, placeholders and metadata ──────────────────────────────


def test_mxliff_inline_marks_tokenise_and_round_trip(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, inline_marks_mxliff(), "inline.mxliff")
    result = _parse(path, settings)
    node = next(n for n in result.nodes if n.translatable)
    segment = node.segments[0]
    assert segment.source_text == (
        "<x1/><g1>grassetto tradotto</g1> e <g2>Page </g2><x2/> con <ph1/>."
    )
    registry = node.locator_json["tag_registry"]
    ordered = list(registry.values())
    assert [spec["tag_code"] for spec in ordered] == ["x1", "g1", "g2", "x2", "ph1"]
    assert [spec["native_ref"]["kind"] for spec in ordered] == [
        "mx_standalone",
        "mx_pair",
        "mx_pair",
        "mx_standalone",
        "placeholder",
    ]
    # Letter ids are intrinsic formatting marks and carry no m:mark entry.
    assert ordered[2]["native_ref"]["mx_id"] == "i"
    assert ordered[2]["native_ref"]["intrinsic"] is True
    assert ordered[1]["native_ref"]["mx_id"] == "2"
    assert ordered[0]["native_ref"]["mx_id"] == "1"
    assert ordered[4]["protected_text"] == "{{user}}"
    assert result.stats["mxliff"]["inline_marks"] == 4
    assert result.stats["mxliff"]["placeholders"] == 1

    nodes = [
        NodeExportInput(
            node_id=str(node.order_index),
            part_name=node.part_name,
            structural_path=node.structural_path,
            locator_json=node.locator_json,
            segments=[
                (
                    0,
                    1,
                    segment.source_text,
                    "<x1/><g1>grassa</g1> e <g2>Pagina </g2><x2/> con <ph1/>.",
                )
            ],
            statuses=["translated"],
        )
    ]
    summary = _reconstruct(path, nodes, settings)
    out = summary.output_bytes
    assert summary.validation_report["segments_verified"] == 1
    root = etree.fromstring(out)
    unit = root.find(f"{{{XLIFF_NS}}}file/{{{XLIFF_NS}}}body/{{{XLIFF_NS}}}group/"
                     f"{{{XLIFF_NS}}}trans-unit")
    source_text = "".join(unit.find(f"{{{XLIFF_NS}}}source").itertext())
    target_text = "".join(unit.find(f"{{{XLIFF_NS}}}target").itertext())
    # Marks are re-emitted as Phrase text tokens, in the original spelling.
    assert source_text == "{1}{2>grassetto tradotto<2} e {i>Page <i}{3} con {{user}}."
    assert target_text == "{1}{2>grassa<2} e {i>Pagina <i}{3} con {{user}}."
    # The mark metadata of both sides survives untouched.
    meta = unit.find(f"{{{MX_NS}}}tunit-metadata")
    assert meta is not None
    assert [m.get("id") for m in meta.findall(f"{{{MX_NS}}}mark")] == ["1", "2", "3"]
    assert b"w:bookmarkStart" in out


def test_mxliff_platform_codes_are_positional_and_vendor_ids_live_in_native_ref(
    tmp_path: Path,
) -> None:
    """Pins the documented inline contract (docs/mxliff-phrase-workflow.md §4).

    Platform tag codes are sequential per-family counters in source order — **not** the Phrase
    vendor ids — while `native_ref.mx_id` keeps the vendor id so the export re-emits the original
    `{5}` / `{6>…<6}` / `{7>…<7}` spelling.
    """
    settings = _settings(tmp_path)
    path = _write(tmp_path, noncanonical_mark_ids_mxliff(), "ids.mxliff")
    result = _parse(path, settings)
    node = next(n for n in result.nodes if n.translatable)
    segment = node.segments[0]

    # Vendor ids 5/6/7 become platform codes x1/g1/g2 (positional, per family).
    assert segment.source_text == "<x1/> ciao <g1>mondo</g1> e <g2>pagina</g2>."
    registry = node.locator_json["tag_registry"]
    assert list(registry) == ["x1", "g1", "g2"]
    assert [spec["native_ref"]["mx_id"] for spec in registry.values()] == ["5", "6", "7"]
    assert [spec["native_ref"]["kind"] for spec in registry.values()] == [
        "mx_standalone",
        "mx_pair",
        "mx_pair",
    ]
    # The old (incorrect) documentation claimed the code was `x<vendor id>` / `g<vendor id>`.
    assert "x5" not in registry and "g5" not in registry and "g6" not in registry

    nodes = [
        NodeExportInput(
            node_id=str(node.order_index),
            part_name=node.part_name,
            structural_path=node.structural_path,
            locator_json=node.locator_json,
            segments=[
                (
                    0,
                    1,
                    segment.source_text,
                    "<x1/> ciao <g1>mondo nuovo</g1> e <g2>pagina nuova</g2>.",
                )
            ],
            statuses=["translated"],
        )
    ]
    summary = _reconstruct(path, nodes, settings)
    assert summary.validation_report["segments_verified"] == 1
    root = etree.fromstring(summary.output_bytes)
    unit = root.find(f"{{{XLIFF_NS}}}file/{{{XLIFF_NS}}}body/{{{XLIFF_NS}}}group/"
                     f"{{{XLIFF_NS}}}trans-unit")
    target_text = "".join(unit.find(f"{{{XLIFF_NS}}}target").itertext())
    # Re-emission uses the vendor ids from native_ref, not the platform counter.
    assert target_text == "{5} ciao {6>mondo nuovo<6} e {7>pagina nuova<7}."
    assert "{1}" not in target_text and "{2>" not in target_text


def test_mxliff_nested_marks_are_preserved(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, nested_marks_mxliff(), "nested.mxliff")
    result = _parse(path, settings)
    segment = result.nodes[0].segments[0]
    assert segment.source_text == "<g1>prima <g2>dentro</g2> dopo</g1>"
    assert segment.initial_target == segment.source_text
    # A translation that keeps the nesting round-trips; one that drops it fails closed
    # (see the companion test below).
    summary = _reconstruct(
        path,
        _export_nodes(
            result,
            target_text="<g1>prima <g2>dentro</g2> dopo</g1> — riscritto",
        ),
        settings,
    )
    assert summary.validation_report["segments_verified"] == 1


def test_mxliff_nested_marks_export_requires_the_pairs(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, nested_marks_mxliff(), "nested.mxliff")
    result = _parse(path, settings)
    node = result.nodes[0]
    bad = NodeExportInput(
        node_id="1",
        part_name=node.part_name,
        structural_path=node.structural_path,
        locator_json=node.locator_json,
        segments=[(0, 1, node.segments[0].source_text, "Riscritto senza tag")],
        statuses=["translated"],
    )
    with pytest.raises(CatDomainError) as excinfo:
        _reconstruct(path, [bad], settings)
    assert excinfo.value.code is DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED
    assert "inline marks" in excinfo.value.message


def test_mxliff_placeholders_are_protected_and_carried_over(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, placeholder_mxliff(), "ph.mxliff")
    result = _parse(path, settings)
    segment = result.nodes[0].segments[0]
    assert "<ph" in segment.source_text
    assert "{{user}}" not in segment.source_text
    assert segment.initial_target is not None
    assert {
        tag.protected_text for tag in segment.tags if tag.protected_text
    } == {"{{user}}", "%s", "${message}"}
    summary = _reconstruct(
        path, _export_nodes(result, target_text="Tradotto: {source}"), settings
    )
    assert summary.validation_report["segments_verified"] == 1
    assert b"{{user}}" in summary.output_bytes


def test_mxliff_metadata_is_preserved_on_rewrite(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, metadata_mxliff(), "meta.mxliff")
    result = _parse(path, settings)
    stats = result.stats["mxliff"]
    assert stats["notes"] == 1
    assert stats["annotations"] == 1
    assert stats["comments"] == 1
    assert stats["vendor_users"] == 2
    assert stats["files_with_metadata_schema"] == 1
    assert "mxliff.unit_notes_preserved" in {w["code"] for w in result.warnings}

    summary = _reconstruct(
        path, _export_nodes(result, target_text="Riscritto: {source}"), settings
    )
    out = summary.output_bytes
    # CDATA-embedded Phrase preview skeleton is re-emitted as CDATA, not escaped text.
    assert b"<![CDATA[" in out
    assert b"&lt;html" not in out
    assert b"m:in-ctx-preview-skel" in out
    assert b"<m:metadata-schema>" in out
    assert b"<m:annotations>" in out
    assert b"<m:comment " in out
    assert b"<m:metadata>" in out
    assert b'<m:field rid="3">Legal</m:field>' in out
    assert b'<m:user id="43" uid="43u" username="reviewer.user"' in out
    assert b"<m:latest-trans-props>" in out
    report = summary.validation_report
    assert report["preserved_metadata_verified"] is True
    assert report["segments_rewritten"] == 1
    assert report["state_records_updated"] == 1


def test_mxliff_rtl_targets_round_trip(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, rtl_mxliff(), "rtl.mxliff")
    result = _parse(path, settings)
    assert result.nodes[0].segments[0].initial_target == "ترجمة اصطناعية للاختبار."
    summary = _reconstruct(
        path, _export_nodes(result, target_text="{source} — ترجمة"), settings
    )
    assert "ترجمة".encode() in summary.output_bytes


# ── Target carry-over gating ─────────────────────────────────────────────


def test_mxliff_target_language_mismatch_is_not_imported(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    result = _parse(
        _write(tmp_path, target_language_mismatch_mxliff(), "fr.mxliff"), settings
    )
    stats = result.stats["mxliff"]
    assert stats["targets_imported"] == 0
    assert stats["targets_language_skipped"] == 1
    assert result.nodes[0].segments[0].initial_target == ""
    assert "mxliff.target_language_mismatch_ignored" in {
        w["code"] for w in result.warnings
    }


def test_mxliff_missing_target_language_is_not_imported(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    result = _parse(
        _write(tmp_path, missing_target_language_mxliff(), "nolang.mxliff"), settings
    )
    assert result.stats["mxliff"]["targets_imported"] == 0
    assert "mxliff.target_language_missing" in {w["code"] for w in result.warnings}


def test_mxliff_target_mark_mismatch_is_not_imported(tmp_path: Path) -> None:
    """A target whose mark ids do not match its own source is never imported."""
    settings = _settings(tmp_path)
    result = _parse(
        _write(tmp_path, mark_set_mismatch_target_mxliff(), "marks.mxliff"), settings
    )
    stats = result.stats["mxliff"]
    assert stats["targets_imported"] == 0
    assert stats["targets_rejected"] == 1
    assert "mxliff.target_rejected_structural" in {w["code"] for w in result.warnings}


def test_mxliff_target_unknown_mark_is_not_imported(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    result = _parse(
        _write(tmp_path, unknown_target_mark_mxliff(), "unknown_mark.mxliff"), settings
    )
    assert result.stats["mxliff"]["targets_rejected"] == 1
    assert result.nodes[0].segments[0].initial_target == ""


def test_mxliff_target_placeholder_mismatch_is_not_imported(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    result = _parse(
        _write(tmp_path, placeholder_mismatch_target_mxliff(), "phm.mxliff"), settings
    )
    assert result.stats["mxliff"]["targets_rejected"] == 1
    assert result.nodes[0].segments[0].initial_target == ""


def test_mxliff_alt_trans_is_never_imported_as_a_translation(tmp_path: Path) -> None:
    """`<alt-trans>` holds suggestions; an empty `<target>` means "no committed content"."""
    settings = _settings(tmp_path)
    payload = basic_mxliff().replace(
        "<target xml:space=\"preserve\">Segmento sintetico.</target>",
        "<target xml:space=\"preserve\"/>",
    )
    result = _parse(_write(tmp_path, payload, "empty_target.mxliff"), settings)
    segment = result.nodes[0].segments[0]
    assert segment.initial_target == ""
    assert result.stats["mxliff"]["targets_imported"] == 1  # only the second unit


# ── Export: zero-change identity, changed export, determinism ────────────


@pytest.mark.parametrize(
    "name,payload",
    [
        ("basic.mxliff", basic_mxliff()),
        ("inline.mxliff", inline_marks_mxliff()),
        ("meta.mxliff", metadata_mxliff()),
        ("locked.mxliff", protected_and_locked_mxliff()),
        ("multi.mxliff", multifile_mxliff()),
        ("ph.mxliff", placeholder_mxliff()),
        ("levels.mxliff", workflow_levels_mxliff()),
        ("unprefixed.mxliff", metadata_with_unprefixed_skeleton_mxliff()),
    ],
)
def test_mxliff_no_op_export_is_byte_identical(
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


def test_mxliff_changed_export_is_structural_and_deterministic(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "changed.db")
    path = _write(tmp_path, workflow_levels_mxliff(), "levels.mxliff")
    result = _parse(path, settings)
    nodes = _export_nodes(result, target_text="Riscritto: {source}", status="confirmed")
    first = _reconstruct(path, nodes, settings)
    second = _reconstruct(path, nodes, settings)
    assert first.output_bytes == second.output_bytes
    report = first.validation_report
    assert report["no_op_byte_identical"] is False
    assert report["reparse_ok"] is True
    assert report["deterministic_reserialization"] is True
    assert report["segments_rewritten"] == 4
    assert report["segments_verified"] == 4
    assert report["protected_units_untouched"] == 0

    root = etree.fromstring(first.output_bytes)
    units = root.findall(
        f"{{{XLIFF_NS}}}file/{{{XLIFF_NS}}}body/{{{XLIFF_NS}}}group/"
        f"{{{XLIFF_NS}}}trans-unit"
    )
    assert len(units) == 4
    # `confirmed` -> m:confirmed="1" for every rewritten unit (translation-step confirmation).
    assert [u.get(f"{{{MX_NS}}}confirmed") for u in units] == ["1"] * 4
    # Provenance and bookkeeping never change.
    assert units[1].get(f"{{{MX_NS}}}trans-origin") == "null"
    assert units[1].get(f"{{{MX_NS}}}created-at") == "1775268971135"


def test_mxliff_export_status_mapping_per_status(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, workflow_levels_mxliff(), "levels.mxliff")
    result = _parse(path, settings)
    cases = {"translated": "0", "draft": "0", "confirmed": "1", "reviewed": "3"}
    for status, expected in cases.items():
        summary = _reconstruct(
            path,
            _export_nodes(result, target_text="Testo nuovo.", status=status),
            settings,
        )
        root = etree.fromstring(summary.output_bytes)
        units = root.findall(
            f"{{{XLIFF_NS}}}file/{{{XLIFF_NS}}}body/{{{XLIFF_NS}}}group/"
            f"{{{XLIFF_NS}}}trans-unit"
        )
        assert {u.get(f"{{{MX_NS}}}confirmed") for u in units} == {expected}, status


def test_mxliff_reviewed_status_needs_a_review_level(tmp_path: Path) -> None:
    """`m:level="1"` cannot express a reviewed translation — fail closed, never invent one."""
    settings = _settings(tmp_path)
    path = _write(tmp_path, basic_mxliff(), "single_step.mxliff")
    result = _parse(path, settings)
    with pytest.raises(CatDomainError) as excinfo:
        _reconstruct(
            path,
            _export_nodes(result, target_text="Riletto.", status="reviewed"),
            settings,
        )
    assert excinfo.value.code is DiagnosticErrorCode.MXLIFF_STATE_NOT_REPRESENTABLE
    assert excinfo.value.diagnostics["workflow_level"] == 1


def test_mxliff_export_refuses_tag_loss(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, inline_marks_mxliff(), "inline.mxliff")
    result = _parse(path, settings)
    node = next(n for n in result.nodes if n.translatable)
    node_input = NodeExportInput(
        node_id="1",
        part_name=node.part_name,
        structural_path=node.structural_path,
        locator_json=node.locator_json,
        segments=[(0, 1, node.segments[0].source_text, "Testo senza tag")],
        statuses=["translated"],
    )
    with pytest.raises(CatDomainError) as excinfo:
        _reconstruct(path, [node_input], settings)
    assert excinfo.value.code is DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED
    assert "inline marks" in excinfo.value.message


def test_mxliff_export_refuses_unknown_platform_status(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, basic_mxliff(), "basic.mxliff")
    result = _parse(path, settings)
    with pytest.raises(CatDomainError) as excinfo:
        _reconstruct(
            path, _export_nodes(result, target_text="Testo.", status="unknown_status"), settings
        )
    assert excinfo.value.code is DiagnosticErrorCode.MXLIFF_STATE_NOT_REPRESENTABLE


def test_mxliff_export_refuses_multiple_segments_per_unit(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "multi_seg.db")
    path = _write(tmp_path, basic_mxliff(), "basic.mxliff")
    result = _parse(path, settings)
    nodes = _export_nodes(result, target_text="Riscritto.")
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


def test_mxliff_export_refuses_to_rewrite_protected_units(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, protected_and_locked_mxliff(), "locked.mxliff")
    result = _parse(path, settings)
    protected_node = next(n for n in result.nodes if not n.translatable)
    node_input = NodeExportInput(
        node_id="0",
        part_name=protected_node.part_name,
        structural_path=protected_node.structural_path,
        locator_json=protected_node.locator_json,
        segments=[(0, 1, "Locked segment.", "Riscritto.")],
        statuses=["translated"],
    )
    with pytest.raises(CatDomainError) as excinfo:
        _reconstruct(path, [node_input], settings)
    assert excinfo.value.code is DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED
    assert excinfo.value.diagnostics["reason"] == "protected_unit_has_node"


# ── API-level delivery, jobs and re-import ───────────────────────────────


def test_mxliff_translated_export_reimport_and_delivery_record(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "export.db")
    app = create_app(settings)
    with TestClient(app) as client:
        project_id = _create_project(client, "MXLIFF Export")
        doc = _upload(client, project_id, workflow_levels_mxliff().encode(), "levels.mxliff")
        segments = _segments(client, doc["id"])
        assert len(segments) == 4
        for index, seg in enumerate(segments):
            _save(client, seg, f"Tradotto {index} — {seg['source_plain']}", f"mx-{index}")

        report = _export(client, doc["id"])
        validation = report["validation"]
        assert validation["valid"] is True
        assert validation["no_op_byte_identical"] is False
        assert validation["segments_rewritten"] == 4
        assert validation["segments_verified"] == 4
        assert validation["preserved_metadata_verified"] is True
        assert report["export_format"] == "mxliff"
        assert report["export_filename"].endswith(".mxliff")

        out = client.get(
            f"/api/v1/artifacts/{report['export_artifact_id']}/download"
        ).content
        assert b"<![CDATA[" in out
        root = etree.fromstring(out)
        units = root.findall(
            f"{{{XLIFF_NS}}}file/{{{XLIFF_NS}}}body/{{{XLIFF_NS}}}group/"
            f"{{{XLIFF_NS}}}trans-unit"
        )
        assert len(units) == 4
        # Saved as 'translated' -> m:confirmed="0"; Phrase's own m:level is untouched.
        assert [u.get(f"{{{MX_NS}}}confirmed") for u in units] == ["0"] * 4
        assert root.get(f"{{{MX_NS}}}level") == "3"

        with Session(app.state.db_manager.engine) as db:
            delivery = db.scalar(
                select(ExportDelivery).where(ExportDelivery.document_id == doc["id"])
            )
            assert delivery is not None
            assert delivery.export_format == "mxliff"
            assert delivery.filename.endswith(".mxliff")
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
            assert all(job.job_type != "export_mxliff" for job in jobs)

        # Re-import: identity is stable and the shipped translations come back.
        project2 = _create_project(client, "MXLIFF Export Reimport")
        doc2 = _upload(client, project2, out, "levels.mxliff")
        stats2 = _stats(app, doc2["id"])["mxliff"]
        assert stats2["segments"] == 4
        reimported = _segments(client, doc2["id"])
        assert len(reimported) == len(segments)
        assert (
            sum(1 for s in reimported if (s["target_text"] or "").startswith("Tradotto"))
            == 4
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
        (duplicate_unit_id_mxliff(), DiagnosticErrorCode.MXLIFF_DUPLICATE_UNIT_ID),
        (missing_unit_id_mxliff(), DiagnosticErrorCode.MXLIFF_MISSING_UNIT_ID),
        (missing_source_mxliff(), DiagnosticErrorCode.MXLIFF_MALFORMED),
        (multiple_source_mxliff(), DiagnosticErrorCode.MXLIFF_MALFORMED),
        (multiple_target_mxliff(), DiagnosticErrorCode.MXLIFF_MALFORMED),
        (no_units_mxliff(), DiagnosticErrorCode.MXLIFF_MALFORMED),
        (seg_source_mxliff(), DiagnosticErrorCode.MXLIFF_UNSUPPORTED_STRUCTURE),
        (mrk_unit_mxliff(), DiagnosticErrorCode.MXLIFF_UNSUPPORTED_STRUCTURE),
        (nested_trans_unit_mxliff(), DiagnosticErrorCode.MXLIFF_UNSUPPORTED_STRUCTURE),
        (foreign_namespace_element_mxliff(), DiagnosticErrorCode.MXLIFF_UNSUPPORTED_STRUCTURE),
        (inline_element_in_source_mxliff(), DiagnosticErrorCode.MXLIFF_UNSUPPORTED_INLINE),
        (crossed_marks_mxliff(), DiagnosticErrorCode.MXLIFF_MALFORMED),
        (stray_close_mark_mxliff(), DiagnosticErrorCode.MXLIFF_MALFORMED),
        (unclosed_pair_mxliff(), DiagnosticErrorCode.MXLIFF_MALFORMED),
        (repeated_open_mark_mxliff(), DiagnosticErrorCode.MXLIFF_MALFORMED),
        (unsupported_version_mxliff(), DiagnosticErrorCode.MXLIFF_UNSUPPORTED_VERSION),
        (wrong_namespace_mxliff(), DiagnosticErrorCode.XLIFF_NAMESPACE_MISMATCH),
        (not_xliff_root_mxliff(), DiagnosticErrorCode.EXTENSION_SIGNATURE_MISMATCH),
        (xxe_mxliff(), DiagnosticErrorCode.XML_ENTITY_OR_DTD_DISALLOWED),
        (deep_xml_mxliff(), DiagnosticErrorCode.XML_DEPTH_EXCEEDED),
    ],
)
def test_mxliff_rejects_malformed_or_unsupported_documents(
    tmp_path: Path, payload: str, expected_code: DiagnosticErrorCode
) -> None:
    depth_guard = expected_code is DiagnosticErrorCode.XML_DEPTH_EXCEEDED
    settings = _settings(
        tmp_path, "reject.db", **({"max_xml_depth": 16} if depth_guard else {})
    )
    path = _write(tmp_path, payload, "bad.mxliff")
    with pytest.raises(CatDomainError) as excinfo:
        _parse(path, settings)
    assert excinfo.value.code is expected_code, (
        excinfo.value.code,
        excinfo.value.message,
    )


def test_mxliff_rejections_surface_via_api(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "reject_api.db")
    app = create_app(settings)
    with TestClient(app) as client:
        project_id = _create_project(client, "MXLIFF Rejections")
        res = client.post(
            f"/api/v1/projects/{project_id}/documents",
            files={
                "file": (
                    "bad.mxliff",
                    plain_xliff_renamed_mxliff().encode(),
                    MX_MEDIA,
                )
            },
        )
        assert res.status_code == 400, res.text
        body = res.json()
        detail = body.get("detail", body)
        assert detail["error_code"] == "MXLIFF_DIALECT_UNRECOGNIZED"
        assert detail["stage"] == "interchange_parse"
        assert "Phrase" in detail["message"] or "MXLIFF" in detail["message"]


# ── Capabilities and non-regression ──────────────────────────────────────


def test_mxliff_capability_reporting_is_honest(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "caps.db")
    app = create_app(settings)
    with TestClient(app) as client:
        health = client.get("/api/v1/health").json()
        formats = health["supported_formats_v1"]
        assert "mxliff" in formats["documents"]
        assert any(item.startswith("mxliff") for item in formats["interchange"])

        project_id = _create_project(client, "MXLIFF Capability Preview")
        doc = _upload(client, project_id, inline_marks_mxliff().encode(), "caps.mxliff")
        preview = client.get(f"/api/v1/documents/{doc['id']}/preview")
        assert preview.status_code == 200, preview.text
        payload = preview.json()
        assert payload["fidelity_tier"] == 1
        assert payload["format"] == "mxliff"
        assert "MXLIFF" in payload["fidelity_label"]
        assert payload["visual_preview_capability"]["supported"] is False

    visual = get_backend_visual_format_capability("mxliff")
    assert visual["supported"] is False
    assert visual["support_status"] == "unsupported"
    assert visual["canonical_extension"] == ".mxliff"
    assert "no page preview is fabricated" in visual["honest_explanation"]


def test_mxliff_does_not_change_mqxliff_sdlxliff_or_generic_xliff_behaviour(
    tmp_path: Path,
) -> None:
    settings = _settings(tmp_path, "regression.db")
    xliff_path = _write(tmp_path, basic_xliff(), "sample.xlf")
    assert (
        detect_and_validate_document(xliff_path, "sample.xlf", settings).detected_format
        == "xliff"
    )
    assert _parse(xliff_path, settings).stats["total_segments"] >= 1

    sdl_path = _write(tmp_path, basic_sdlxliff(), "sample.sdlxliff")
    assert (
        detect_and_validate_document(
            sdl_path, "sample.sdlxliff", settings
        ).detected_format
        == "sdlxliff"
    )

    mq_path = _write(tmp_path, basic_mqxliff(), "sample.mqxliff")
    mq_detected = detect_and_validate_document(mq_path, "sample.mqxliff", settings)
    assert mq_detected.detected_format == "mqxliff"
    assert _parse(mq_path, settings).stats["total_segments"] == 2
