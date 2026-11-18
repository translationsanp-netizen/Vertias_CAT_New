"""End-to-end SDLXLIFF (SDL Trados Studio bilingual) specialist workflow.

Covers dialect detection, Studio segment identity (``mid``), multi-file/multi-segment units,
Studio confirmation-state mapping, locked/protected content, comments and vendor metadata,
inline-code and placeholder integrity, target carry-over gating (language + structure),
zero-change byte identity, translated export + re-import, deterministic repeated export,
export-side tag-loss refusal, RTL targets, delivery/job persistence, capability declarations,
and non-regression of the generic XLIFF 1.2 filter.

All fixtures are synthetic (`tests/fixtures/sdlxliff_factory.py`).
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from lxml import etree
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import ExportDelivery, ProcessingJob
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode
from app.filters.detector import detect_and_validate_document
from app.filters.registry import parse_document_package
from app.main import create_app
from app.services.visual_preview_service import get_backend_visual_format_capability
from tests.fixtures.sdlxliff_factory import (
    SDL_NS,
    basic_sdlxliff,
    bpt_ept_outside_containers_sdlxliff,
    comments_and_context_sdlxliff,
    duplicate_mid_sdlxliff,
    duplicate_target_mid_sdlxliff,
    duplicate_unit_id_sdlxliff,
    duplicated_inline_id_in_one_segment_sdlxliff,
    g_with_valid_bpt_ept_sdlxliff,
    inline_codes_sdlxliff,
    missing_mid_sdlxliff,
    multifile_sdlxliff,
    nested_mrk_with_valid_it_et_sdlxliff,
    nested_seg_mark_sdlxliff,
    no_seg_defs_sdlxliff,
    partial_comment_anchor_sdlxliff,
    placeholder_mismatch_target_sdlxliff,
    plain_xliff_renamed_sdlxliff,
    protected_and_metadata_sdlxliff,
    reused_inline_id_same_shape_sdlxliff,
    reused_inline_id_sdlxliff,
    rtl_sdlxliff,
    sdl_inline_namespaced_sdlxliff,
    state_variants_sdlxliff,
    target_language_mismatch_sdlxliff,
    target_mark_without_mid_sdlxliff,
    target_marks_mismatch_sdlxliff,
    unsegmented_sdlxliff,
    unsegmented_target_text_sdlxliff,
    unsupported_inline_sdlxliff,
    wrong_namespace_sdlxliff,
    wrong_version_sdlxliff,
)
from tests.fixtures.xliff_factory import basic_xliff

SDLXL_NS = "urn:oasis:names:tc:xliff:document:1.2"


def _settings(tmp_path: Path, name: str = "sdlxliff_wf.db") -> Settings:
    return Settings(
        database_url=f"sqlite:///{(tmp_path / name).as_posix()}",
        storage_root=tmp_path / f"store_{name}",
        environment="test",
        render_worker_enabled=False,
    )


def _create_project(client: TestClient, name: str, target_locale: str = "fa-AF") -> str:
    res = client.post(
        "/api/v1/projects",
        json={"name": name, "source_locale": "en-US", "target_locale": target_locale},
    )
    assert res.status_code in (200, 201), res.text
    return res.json()["id"]


def _upload(client: TestClient, project_id: str, payload: bytes, name: str) -> dict:
    res = client.post(
        f"/api/v1/projects/{project_id}/documents",
        files={"file": (name, payload, "application/x-sdlxliff+xml")},
    )
    assert res.status_code == 201, res.text
    return res.json()


def _segments(client: TestClient, document_id: str) -> list[dict]:
    res = client.get(f"/api/v1/documents/{document_id}/segments")
    assert res.status_code == 200, res.text
    return res.json()["items"]


def _save(
    client: TestClient, segment: dict, target: str, key: str, status: str = "translated"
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


# ── Dialect detection and structure ───────────────────────────────────────


def test_sdlxliff_ingest_segment_identity_and_studio_state(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "sdl_ingest.db")
    app = create_app(settings)
    payload = basic_sdlxliff()

    with TestClient(app) as client:
        project_id = _create_project(client, "SDLXLIFF Ingest")
        doc = _upload(client, project_id, payload, "sample.sdlxliff")
        assert doc["format"] == "sdlxliff"

        stats = _stats(app, doc["id"])["sdlxliff"]
        assert stats["profile"] == "sdlxliff"
        assert stats["dialect"] == "sdlxliff-1.0"
        assert stats["xliff_version"] == "1.2"
        assert stats["sdl_version"] == "1.0"
        assert stats["filter_id"] == "sdlxliff-studio-v1"
        assert stats["files"] == 1
        assert stats["trans_units"] == 2
        assert stats["segments"] == 3
        assert stats["targets_imported"] == 1
        assert stats["targets_rejected"] == 1
        assert stats["doc_info_present"] is True
        assert stats["file_info_present"] is True
        assert stats["filetype_ids"] == ["Any XML v 1.0.0.0"]

        segments = _segments(client, doc["id"])
        assert [s["ordinal"] for s in segments] == [1, 2, 3]
        # One segment per Studio mark, ordered exactly like the file.
        assert segments[0]["source_plain"] == "Framework agreement signed in 2026."
        assert segments[1]["source_plain"] == "Second sentence of the same paragraph."
        # conf="Translated" carries over as a real translation, revision 1, origin='import'.
        assert segments[0]["status"] == "translated"
        assert segments[0]["current_revision_no"] == 1
        assert segments[0]["target_text"].startswith("قرارداد")
        # conf="Draft" is never imported as finished work.
        assert segments[1]["status"] == "untranslated"
        assert segments[2]["status"] == "untranslated"
        assert "sdlxliff.target_state_not_imported" in _warnings(app, doc["id"])

        # Segment identity is Studio's `mid`, not a positional index.
        keys = {
            r[0]
            for r in Session(app.state.db_manager.engine)
            .execute(
                text("SELECT natural_key FROM segments WHERE document_id = :d"),
                {"d": doc["id"]},
            )
            .all()
        }
        import json as _json

        with Session(app.state.db_manager.engine) as db:
            paths = [
                r[0]
                for r in db.execute(
                    text(
                        "SELECT structural_path FROM document_nodes WHERE document_id = :d "
                        "ORDER BY order_index"
                    ),
                    {"d": doc["id"]},
                ).all()
            ]
            locators = [
                _json.loads(r[0]) if isinstance(r[0], str) else r[0]
                for r in db.execute(
                    text(
                        "SELECT locator_json FROM document_nodes WHERE document_id = :d "
                        "ORDER BY order_index"
                    ),
                    {"d": doc["id"]},
                ).all()
            ]
        assert paths[0].endswith(":6b1f2c9e-0b1a-4d31-9d38-2a8a10f0a001")
        assert [item["mid"] for item in locators[0]["segment_map"]] == ["1", "2"]
        assert [item["mid"] for item in locators[1]["segment_map"]] == ["3"]

        # Deterministic identity across a fresh parse of identical bytes.
        sub = tmp_path / "reparse"
        sub.mkdir(exist_ok=True)
        path = sub / "sample.sdlxliff"
        path.write_bytes(payload)
        fresh = parse_document_package(
            path,
            "sample.sdlxliff",
            source_locale="en-US",
            target_locale="fa-AF",
            settings=settings,
        )
        fresh_keys = {seg.natural_key for nd in fresh.nodes for seg in nd.segments}
        assert fresh_keys == keys

        with Session(app.state.db_manager.engine) as db:
            origins = {
                r[0]
                for r in db.execute(
                    text(
                        "SELECT DISTINCT origin FROM segment_revisions WHERE segment_id IN "
                        "(SELECT id FROM segments WHERE document_id = :d)"
                    ),
                    {"d": doc["id"]},
                ).all()
            }
        assert origins == {"import"}

        # Tier-1 structural preview + honest capability declaration.
        preview = client.get(f"/api/v1/documents/{doc['id']}/preview")
        assert preview.status_code == 200, preview.text
        body = preview.json()
        assert body["format"] == "sdlxliff"
        assert body["visual_preview_capability"]["supported"] is False
        assert "SDLXLIFF" in body["fidelity_label"]
        cap = get_backend_visual_format_capability("sdlxliff")
        assert cap["supported"] is False
        assert cap["canonical_extension"] == ".sdlxliff"


def test_sdlxliff_multifile_groups_and_repeated_segment_ids(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "sdl_multi.db")
    app = create_app(settings)

    with TestClient(app) as client:
        project_id = _create_project(client, "SDLXLIFF Multi")
        doc = _upload(client, project_id, multifile_sdlxliff(), "book.sdlxliff")
        stats = _stats(app, doc["id"])["sdlxliff"]
        assert stats["files"] == 2
        assert stats["groups"] == 1
        assert stats["trans_units"] == 2
        assert stats["segments"] == 4

        segments = _segments(client, doc["id"])
        assert len(segments) == 4
        # `mid` values repeat across files (Studio scopes them per file): identity must not.
        with Session(app.state.db_manager.engine) as db:
            keys = [
                r[0]
                for r in db.execute(
                    text(
                        "SELECT natural_key FROM segments WHERE document_id = :d "
                        "ORDER BY ordinal"
                    ),
                    {"d": doc["id"]},
                ).all()
            ]
        assert len(set(keys)) == 4
        assert len(keys) == 4
        assert {seg["source_plain"] for seg in segments} == {
            "Chapter one paragraph.",
            "Chapter one second segment.",
            "Chapter two paragraph.",
            "Chapter two second segment.",
        }


def test_sdlxliff_studio_state_mapping_locked_and_unknown_conf(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "sdl_states.db")
    app = create_app(settings)

    with TestClient(app) as client:
        project_id = _create_project(client, "SDLXLIFF States")
        doc = _upload(client, project_id, state_variants_sdlxliff(), "states.sdlxliff")
        stats = _stats(app, doc["id"])["sdlxliff"]
        assert stats["segments"] == 8
        assert stats["locked_segments"] == 1
        assert stats["unknown_conf_segments"] == 1
        assert (
            stats["targets_imported"] == 4
        )  # Translated, ApprovedTranslation, ApprovedSignOff, RejectedSignOff

        warnings = _warnings(app, doc["id"])
        assert "sdlxliff.locked_segments_preserved" in warnings
        assert "sdlxliff.unknown_conf_state" in warnings

        segments = {s["source_plain"]: s for s in _segments(client, doc["id"])}
        # Draft and RejectedTranslation are never presented as finished translations.
        assert segments["Draft segment here."]["status"] == "untranslated"
        assert segments["Rejected translation segment."]["status"] == "untranslated"
        # Approved states are preserved with their level.
        assert segments["Approved translation segment."]["status"] == "confirmed"
        assert segments["Approved sign-off segment."]["status"] == "reviewed"
        # An unknown vendor state is never guessed: content is not imported, bytes preserved.
        assert segments["Unknown vendor state segment."]["status"] == "untranslated"
        assert segments["Unknown vendor state segment."]["target_text"] == ""
        # A locked Studio segment is not offered as editable work at all (7 of 8 segments).
        assert "Locked segment text." not in segments
        assert len(segments) == 7
        breadcrumbs = {s["breadcrumb"] for s in _segments(client, doc["id"])}
        assert any("7 of 8 segment(s)" in b for b in breadcrumbs)


def test_sdlxliff_protected_units_comments_and_vendor_metadata(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "sdl_meta.db")
    app = create_app(settings)

    with TestClient(app) as client:
        project_id = _create_project(client, "SDLXLIFF Metadata")
        doc = _upload(
            client, project_id, protected_and_metadata_sdlxliff(), "meta.sdlxliff"
        )
        stats = _stats(app, doc["id"])["sdlxliff"]
        assert stats["protected_units"] == 1
        assert stats["translatable_units"] == 1

        segments = _segments(client, doc["id"])
        assert [s["source_plain"] for s in segments] == ["Vendor annotated segment."]
        assert "DO NOT TRANSLATE" not in " ".join(s["source_plain"] for s in segments)
        warnings = _warnings(app, doc["id"])
        assert "sdlxliff.protected_units_preserved" in warnings

        # No-op export keeps translate="no", alt-trans, notes and unknown SDL metadata.
        report = _export(client, doc["id"])
        assert report["export_format"] == "sdlxliff"
        assert report["validation"]["no_op_byte_identical"] is True
        out = client.get(
            f"/api/v1/artifacts/{report['export_artifact_id']}/download"
        ).content
        assert out == protected_and_metadata_sdlxliff()

        project2 = _create_project(client, "SDLXLIFF Comments")
        doc2 = _upload(
            client, project2, comments_and_context_sdlxliff(), "comments.sdlxliff"
        )
        assert _stats(app, doc2["id"])["sdlxliff"]["targets_imported"] == 1
        assert "sdlxliff.unit_notes_preserved" in _warnings(app, doc2["id"])


def test_sdlxliff_inline_codes_and_placeholders_round_trip(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "sdl_inline.db")
    app = create_app(settings)

    with TestClient(app) as client:
        project_id = _create_project(client, "SDLXLIFF Inline")
        doc = _upload(client, project_id, inline_codes_sdlxliff(), "inline.sdlxliff")
        segments = _segments(client, doc["id"])
        assert len(segments) == 3

        bold = next(s for s in segments if s["source_plain"].startswith("Press Start"))
        assert "<g1>" in bold["source_text"] and "</g1>" in bold["source_text"]
        assert "<ph1/>" in bold["source_text"]
        assert [
            t["protected_text"]
            for t in bold["inline_tags"]
            if t["kind"] == "placeholder"
        ] == ["{0}"]
        # Text-level placeholders the source does not encode as XML codes stay plain text.
        percent = next(
            s for s in segments if s["source_plain"].startswith("Total amount")
        )
        assert "%s" in percent["source_plain"]

        # Translate the bold segment, keeping the protected tag structure.
        target = (
            bold["source_text"]
            .replace("Start", "شروع")
            .replace("continue", "ادامه دهید")
        )
        _save(client, bold, target, "sdl-inline-1")

        report = _export(client, doc["id"])
        validation = report["validation"]
        assert validation["segments_rewritten"] == 1
        assert validation["segments_verified"] >= 1
        assert validation["preserved_metadata_verified"] is True
        out = client.get(
            f"/api/v1/artifacts/{report['export_artifact_id']}/download"
        ).content

        root = etree.fromstring(out.lstrip(b"\xef\xbb\xbf"))
        target_mark = root.find(
            f".//{{{SDLXL_NS}}}trans-unit[@id='inline-unit']/{{{SDLXL_NS}}}target/"
            f"{{{SDLXL_NS}}}mrk[@mid='1']"
        )
        assert target_mark is not None
        # Studio code ids survive verbatim, including the bpt/ept pair of the untouched unit.
        xml = etree.tostring(target_mark, encoding="unicode")
        assert 'id="1"' in xml
        assert 'ctype="bold"' in xml
        assert "<ph" in xml and 'id="ph2"' in xml
        assert "شروع" in xml
        bpt = root.find(f".//{{{SDLXL_NS}}}bpt")
        ept = root.find(f".//{{{SDLXL_NS}}}ept")
        assert bpt is not None and ept is not None
        assert bpt.get("id") == ept.get("id") == "3"

        # Re-import of the exported file keeps identity and the new translation.
        project2 = _create_project(client, "SDLXLIFF Inline Reimport")
        doc2 = _upload(client, project2, out, "inline.sdlxliff")
        segs2 = {s["source_plain"]: s for s in _segments(client, doc2["id"])}
        reimported = next(s for s in segs2 if s.startswith("Press Start"))
        assert "شروع" in segs2[reimported]["target_text"]
        assert _stats(app, doc2["id"])["sdlxliff"]["segments"] == 3


def test_sdlxliff_no_op_export_is_byte_identical_for_every_shape(
    tmp_path: Path,
) -> None:
    settings = _settings(tmp_path, "sdl_noop.db")
    app = create_app(settings)

    payloads = {
        "Basic.sdlxliff": basic_sdlxliff(),
        "BasicNoBom.sdlxliff": basic_sdlxliff(bom=False),
        "Multi.sdlxliff": multifile_sdlxliff(),
        "Comments.sdlxliff": comments_and_context_sdlxliff(),
        "States.sdlxliff": state_variants_sdlxliff(),
        "Inline.sdlxliff": inline_codes_sdlxliff(),
        "Meta.sdlxliff": protected_and_metadata_sdlxliff(),
        # The declaration must agree with the project target (see
        # `test_sdlxliff_target_language_mismatch_is_not_exported` for the refusing case);
        # the byte-identical zero-change guarantee itself is unchanged.
        "Rtl.sdlxliff": rtl_sdlxliff("ps-AF"),
    }
    for name, payload in payloads.items():
        with TestClient(app) as client:
            target_locale = "ps-AF" if name == "Rtl.sdlxliff" else "fa-AF"
            project_id = _create_project(client, f"Noop {name}", target_locale=target_locale)
            doc = _upload(client, project_id, payload, name)
            report = _export(client, doc["id"])
            assert report["export_format"] == "sdlxliff", name
            assert report["validation"]["no_op_byte_identical"] is True, name
            assert (
                report["source_sha256_verified"] == hashlib.sha256(payload).hexdigest()
            ), name
            delivered = client.get(
                f"/api/v1/artifacts/{report['export_artifact_id']}/download"
            ).content
            assert delivered == payload, name


def test_sdlxliff_translated_export_reimport_and_delivery_record(
    tmp_path: Path,
) -> None:
    settings = _settings(tmp_path, "sdl_export.db")
    app = create_app(settings)
    payload = state_variants_sdlxliff()

    with TestClient(app) as client:
        project_id = _create_project(client, "SDLXLIFF Export")
        doc = _upload(client, project_id, payload, "states.sdlxliff")
        segments = _segments(client, doc["id"])

        editable = [s for s in segments if s["source_plain"] != "Locked segment text."]
        for index, seg in enumerate(editable):
            _save(
                client,
                seg,
                f"{seg['source_text']} — ترجمه {index}",
                f"sdl-export-{index}",
            )

        report = _export(client, doc["id"])
        validation = report["validation"]
        assert validation["valid"] is True
        assert validation["no_op_byte_identical"] is False
        assert validation["segments_rewritten"] == len(editable)
        assert validation["segments_verified"] == len(editable)
        assert validation["locked_segments_untouched"] >= 1
        assert validation["preserved_metadata_verified"] is True
        assert validation["reparse_ok"] is True
        assert report["export_format"] == "sdlxliff"
        assert report["export_filename"].endswith(".sdlxliff")

        out = client.get(
            f"/api/v1/artifacts/{report['export_artifact_id']}/download"
        ).content
        assert out.startswith(b"\xef\xbb\xbf")  # Studio's UTF-8 BOM is preserved

        root = etree.fromstring(out.lstrip(b"\xef\xbb\xbf"))
        unit_ids = [el.get("id") for el in root.iter(f"{{{SDLXL_NS}}}trans-unit")]
        assert unit_ids == ["state-unit"]
        # Every Studio segment mark still exists exactly once, and seg-defs stay paired.
        mids = [el.get("mid") for el in root.iter(f"{{{SDLXL_NS}}}mrk")]
        assert sorted(mids) == sorted([str(i) for i in range(1, 9)] * 2)
        seg_def_ids = [el.get("id") for el in root.iter(f"{{{SDL_NS}}}seg")]
        assert seg_def_ids == [str(i) for i in range(1, 9)]
        # The locked segment keeps its content and its lock.
        locked_def = next(
            el for el in root.iter(f"{{{SDL_NS}}}seg") if el.get("id") == "7"
        )
        assert locked_def.get("locked") == "true"
        locked_target = next(
            el
            for el in root.iter(f"{{{SDLXL_NS}}}mrk")
            if el.get("mid") == "7" and el.getparent().tag.endswith("target")
        )
        assert "".join(locked_target.itertext()) == "قطعه قفل‌شده."
        # Rewritten segments record human, 100%-match state and the platform's level
        # (the segment was saved as 'translated', so Studio sees a Translated segment).
        rewritten_def = next(
            el for el in root.iter(f"{{{SDL_NS}}}seg") if el.get("id") == "1"
        )
        assert rewritten_def.get("origin") == "interactive"
        assert rewritten_def.get("conf") == "Translated"
        # Unknown vendor child metadata survives untouched.
        assert (
            root.find(f".//{{{SDL_NS}}}value[@key='SDL:SegmentIdentityHash']")
            is not None
        )

        with Session(app.state.db_manager.engine) as db:
            delivery = db.scalar(
                select(ExportDelivery).where(ExportDelivery.document_id == doc["id"])
            )
            assert delivery is not None
            assert delivery.export_format == "sdlxliff"
            assert delivery.filename.endswith(".sdlxliff")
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
            assert all(job.job_type != "export_sdlxliff" for job in jobs)

        # Re-import: identity is stable and the new translations come back as Studio state.
        project2 = _create_project(client, "SDLXLIFF Export Reimport")
        doc2 = _upload(client, project2, out, "states.sdlxliff")
        stats2 = _stats(app, doc2["id"])["sdlxliff"]
        assert stats2["segments"] == 8
        assert stats2["locked_segments"] == 1
        reimported = _segments(client, doc2["id"])
        assert len(reimported) == len(segments)
        assert (
            sum(1 for s in reimported if "ترجمه" in (s["target_text"] or ""))
            >= len(editable) - 1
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


def test_sdlxliff_export_is_deterministic(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "sdl_determinism.db")
    app = create_app(settings)

    with TestClient(app) as client:
        project_id = _create_project(client, "SDLXLIFF Determinism")
        doc = _upload(client, project_id, basic_sdlxliff(), "sample.sdlxliff")
        segments = _segments(client, doc["id"])
        for index, seg in enumerate(segments):
            _save(
                client, seg, f"{seg['source_text']} — ترجمه {index}", f"sdl-det-{index}"
            )

        first = _export(client, doc["id"])
        second = _export(client, doc["id"])
        out_a = client.get(
            f"/api/v1/artifacts/{first['export_artifact_id']}/download"
        ).content
        out_b = client.get(
            f"/api/v1/artifacts/{second['export_artifact_id']}/download"
        ).content
        assert out_a == out_b
        assert first["export_sha256"] == second["export_sha256"]


@pytest.mark.parametrize("locale", ["fa-AF", "ps-AF", "ar"])
def test_sdlxliff_rtl_targets(tmp_path: Path, locale: str) -> None:
    settings = _settings(tmp_path, f"sdl_rtl_{locale.replace('-', '_')}.db")
    app = create_app(settings)

    with TestClient(app) as client:
        project_id = _create_project(
            client, f"SDLXLIFF RTL {locale}", target_locale=locale
        )
        doc = _upload(client, project_id, rtl_sdlxliff(locale), "rtl.sdlxliff")
        assert doc["format"] == "sdlxliff"
        segments = _segments(client, doc["id"])
        assert [s["source_plain"] for s in segments] == [
            "The public contract was signed in the capital.",
            "Payment is due within 30 days.",
        ]

        preview = client.get(f"/api/v1/documents/{doc['id']}/preview")
        assert preview.status_code == 200, preview.text
        assert preview.json()["target_rtl"] is True

        _save(
            client,
            segments[1],
            "پرداخت باید ظرف ۳۰ روز انجام شود.",
            f"sdl-rtl-{locale}",
        )
        report = _export(client, doc["id"])
        out = client.get(
            f"/api/v1/artifacts/{report['export_artifact_id']}/download"
        ).content
        root = etree.fromstring(out.lstrip(b"\xef\xbb\xbf"))
        assert root.get("target-language") is None  # language lives on <file>
        file_el = root.find(f"{{{SDLXL_NS}}}file")
        assert file_el.get("target-language") == locale
        assert "پرداخت" in out.decode("utf-8")


# ── Target carry-over gating ──────────────────────────────────────────────


def test_sdlxliff_target_language_mismatch_is_not_imported(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "sdl_langmismatch.db")
    app = create_app(settings)

    with TestClient(app) as client:
        project_id = _create_project(
            client, "SDLXLIFF LangMismatch", target_locale="fa-AF"
        )
        doc = _upload(
            client, project_id, target_language_mismatch_sdlxliff(), "mismatch.sdlxliff"
        )
        stats = _stats(app, doc["id"])["sdlxliff"]
        assert stats["targets_imported"] == 0
        assert stats["targets_language_skipped"] == 1
        assert "sdlxliff.target_language_mismatch_ignored" in _warnings(app, doc["id"])

        segments = _segments(client, doc["id"])
        assert all((s["target_text"] or "") == "" for s in segments)
        assert all(s["current_revision_no"] == 0 for s in segments)

        # The file's own (mismatched) translation is never rewritten — and because the skeleton
        # would keep declaring `ps-AF`, the export is refused instead of shipping a
        # `*_fa-AF.sdlxliff` whose own declaration contradicts it (platform-wide language gate).
        refused = client.post(
            f"/api/v1/documents/{doc['id']}/export",
            json={"require_all_confirmed": False},
        )
        assert refused.status_code == 422, refused.text
        body = refused.json()
        assert body["error_code"] == "SDLXLIFF_TARGET_LANGUAGE_MISMATCH"
        assert body["stage"] == "reconstruct_document"
        assert body["diagnostics"]["declared_target_languages"][0]["declared"] == "ps-AF"
        assert body["diagnostics"]["export_target_locale"] == "fa-AF"

        # Nothing was delivered and the uploaded source bytes are untouched.
        with Session(app.state.db_manager.engine) as db:
            exports = db.scalars(
                select(ExportDelivery).where(ExportDelivery.document_id == doc["id"])
            ).all()
            assert exports == []
        uploaded = client.get(
            f"/api/v1/artifacts/{doc['source_artifact_id']}/download"
        ).content
        assert uploaded == target_language_mismatch_sdlxliff()


def test_sdlxliff_placeholder_mismatch_target_is_not_imported(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "sdl_phmismatch.db")
    app = create_app(settings)

    with TestClient(app) as client:
        project_id = _create_project(client, "SDLXLIFF PHMismatch")
        doc = _upload(
            client, project_id, placeholder_mismatch_target_sdlxliff(), "ph.sdlxliff"
        )
        stats = _stats(app, doc["id"])["sdlxliff"]
        assert stats["targets_rejected"] == 1
        assert stats["targets_imported"] == 1
        assert "sdlxliff.target_rejected_structural" in _warnings(app, doc["id"])

        segments = {s["source_plain"]: s for s in _segments(client, doc["id"])}
        assert segments["Value {0} required."]["target_text"] == ""
        assert segments["Plain segment."]["target_text"] == "قطعه ساده."


def test_sdlxliff_export_refuses_tag_loss(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "sdl_tagloss.db")
    app = create_app(settings)

    with TestClient(app) as client:
        project_id = _create_project(client, "SDLXLIFF TagLoss")
        doc = _upload(client, project_id, inline_codes_sdlxliff(), "inline.sdlxliff")
        bold = next(
            s
            for s in _segments(client, doc["id"])
            if s["source_plain"].startswith("Press")
        )
        # A translation that dropped the protected <ph> element must never be written.
        _save(client, bold, "دکمه شروع را بزنید.", "sdl-tagloss-1")

        res = client.post(
            f"/api/v1/documents/{doc['id']}/export",
            json={"require_all_confirmed": False},
        )
        assert res.status_code in (409, 422), res.text
        assert "EXPORT_BLOCKED_BY_QA" in res.text
        assert "placeholder" in res.text.lower() or "tag" in res.text.lower()

        # Defense in depth: even with the QA gate bypassed, the SDLXLIFF reconstructor itself
        # refuses to write a target that lost protected inline structure.
        payload = inline_codes_sdlxliff()
        path = tmp_path / "direct.sdlxliff"
        path.write_bytes(payload)
        parsed = parse_document_package(
            path,
            "direct.sdlxliff",
            source_locale="en-US",
            target_locale="fa-AF",
            settings=settings,
        )
        from app.filters.base import NodeExportInput
        from app.filters.sdlxliff.exporter import reconstruct_sdlxliff_document

        inputs = [
            NodeExportInput(
                node_id=nd.structural_path,
                part_name=nd.part_name,
                structural_path=nd.structural_path,
                locator_json=nd.locator_json,
                segments=[
                    (seg.ordinal_in_node, 1, seg.source_text, "دکمه شروع را بزنید.")
                    for seg in nd.segments
                ],
                statuses=["translated"] * len(nd.segments),
            )
            for nd in parsed.nodes
            if nd.segments
        ]
        with pytest.raises(CatDomainError) as excinfo:
            reconstruct_sdlxliff_document(
                path,
                inputs,
                filename="direct.sdlxliff",
                target_locale="fa-AF",
                settings=settings,
            )
        assert excinfo.value.code == DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED
        assert "inline codes/placeholders" in excinfo.value.message


def test_sdlxliff_unit_without_seg_defs_imports_and_gains_state_on_export(
    tmp_path: Path,
) -> None:
    """Studio tolerates a unit with no `<sdl:seg-defs>`; we import it and add state only when rewriting."""
    settings = _settings(tmp_path, "sdl_nosegdefs.db")
    app = create_app(settings)

    with TestClient(app) as client:
        project_id = _create_project(client, "SDLXLIFF NoSegDefs")
        doc = _upload(client, project_id, no_seg_defs_sdlxliff(), "nosd.sdlxliff")
        segments = _segments(client, doc["id"])
        assert [s["source_plain"] for s in segments] == [
            "Unit without Studio state records.",
            "Second segment of the same unit.",
        ]
        # No state records at all → nothing is presented as an existing translation.
        stats = _stats(app, doc["id"])["sdlxliff"]
        assert stats["targets_imported"] == 0

        # Zero-change export still returns the exact upload (no seg-defs are invented).
        report = _export(client, doc["id"])
        assert report["validation"]["no_op_byte_identical"] is True

        _save(client, segments[0], "ترجمه بدون رکورد وضعیت.", "sdl-nosd-1")
        report2 = _export(client, doc["id"])
        out = client.get(
            f"/api/v1/artifacts/{report2['export_artifact_id']}/download"
        ).content
        root = etree.fromstring(out.lstrip(b"\xef\xbb\xbf"))
        # A single state record is created for the rewritten segment, placed after <target>.
        seg_defs = root.find(f".//{{{SDL_NS}}}seg-defs")
        assert seg_defs is not None
        ids = [el.get("id") for el in seg_defs]
        assert ids == ["1"]
        assert root.find(f".//{{{SDL_NS}}}seg").get("conf") == "Translated"
        # The untouched second segment gains no state record.
        assert "2" not in ids

        project2 = _create_project(client, "SDLXLIFF NoSegDefs Reimport")
        doc2 = _upload(client, project2, out, "nosd.sdlxliff")
        reimported = _segments(client, doc2["id"])
        assert reimported[0]["target_text"].startswith("ترجمه")


def test_sdlxliff_partial_comment_anchor_fails_export_closed(tmp_path: Path) -> None:
    """An anchor covering part of the segment cannot be repositioned → export refused."""
    settings = _settings(tmp_path, "sdl_partial_anchor.db")
    app = create_app(settings)

    with TestClient(app) as client:
        project_id = _create_project(client, "SDLXLIFF PartialAnchor")
        doc = _upload(
            client, project_id, partial_comment_anchor_sdlxliff(), "partial.sdlxliff"
        )
        segments = _segments(client, doc["id"])
        # The anchor is transparent on import: the text is translatable, the anchor is not a tag.
        assert segments[0]["source_plain"] == "Alpha beta gamma."
        assert segments[0]["inline_tags"] == []

        _save(client, segments[0], "آلفا بتا گاما (ویرایش‌شده).", "sdl-partial-1")

        res = client.post(
            f"/api/v1/documents/{doc['id']}/export",
            json={"require_all_confirmed": False},
        )
        assert res.status_code in (409, 422), res.text
        assert (
            "comment anchor" in res.text.lower()
            or "EXPORT_RECONSTRUCTION_FAILED" in res.text
        )


# ── Duplicate target segment ids ──────────────────────────────────────────


def test_sdlxliff_duplicate_target_segment_ids_are_rejected(tmp_path: Path) -> None:
    """Two <target> marks with the same mid must never be collapsed into one."""
    settings = _settings(tmp_path, "sdl_dup_target.db")
    path = tmp_path / "dup-target.sdlxliff"
    path.write_bytes(duplicate_target_mid_sdlxliff())
    with pytest.raises(CatDomainError) as excinfo:
        parse_document_package(
            path,
            path.name,
            source_locale="en-US",
            target_locale="fa-AF",
            settings=settings,
        )
    assert excinfo.value.code == DiagnosticErrorCode.SDLXLIFF_DUPLICATE_SEGMENT_ID
    assert excinfo.value.diagnostics["reason"] == "duplicate_target_segment_id"
    assert excinfo.value.diagnostics["mid"] == "1"
    # The diagnostic shows the real mark list (with the duplicate), not a de-duplicated one.
    assert excinfo.value.diagnostics["target_mids"] == ["1", "1"]


def test_sdlxliff_duplicate_target_ids_rejected_even_when_id_set_matches_source(
    tmp_path: Path,
) -> None:
    """The nastiest shape: the target id *set* still equals the source set.

    A naive ``set(target) == set(source)`` comparison accepts this file, and any dict-based
    lookup silently drops the second mark. Duplicate detection runs before the dict is built,
    so the unit is rejected instead.
    """
    settings = _settings(tmp_path, "sdl_dup_target_set.db")
    payload = duplicate_target_mid_sdlxliff(duplicate_completes_set=True)
    path = tmp_path / "dup-target-set.sdlxliff"
    path.write_bytes(payload)

    root = etree.fromstring(payload.lstrip(b"\xef\xbb\xbf"))
    target_mids = [
        mark.get("mid")
        for mark in root.iter(f"{{{SDLXL_NS}}}mrk")
        if mark.getparent().tag.endswith("target")
    ]
    assert sorted(set(target_mids)) == ["1", "2"]  # set comparison alone would pass
    assert target_mids.count("1") == 2  # ...but the mark list is not 1:1

    with pytest.raises(CatDomainError) as excinfo:
        parse_document_package(
            path,
            path.name,
            source_locale="en-US",
            target_locale="fa-AF",
            settings=settings,
        )
    assert excinfo.value.code == DiagnosticErrorCode.SDLXLIFF_DUPLICATE_SEGMENT_ID
    assert excinfo.value.diagnostics["reason"] == "duplicate_target_segment_id"
    assert excinfo.value.diagnostics["target_mids"] == ["1", "1", "2"]


def test_sdlxliff_target_mark_without_mid_is_rejected(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "sdl_target_no_mid.db")
    path = tmp_path / "target-no-mid.sdlxliff"
    path.write_bytes(target_mark_without_mid_sdlxliff())
    with pytest.raises(CatDomainError) as excinfo:
        parse_document_package(
            path,
            path.name,
            source_locale="en-US",
            target_locale="fa-AF",
            settings=settings,
        )
    assert excinfo.value.code == DiagnosticErrorCode.SDLXLIFF_MISSING_SEGMENT_ID
    assert excinfo.value.diagnostics["reason"] == "target_segment_mark_without_mid"


def test_sdlxliff_empty_target_and_unsegmented_target_text_are_handled(
    tmp_path: Path,
) -> None:
    """A `<target>` with no marks is valid; unpaired target text is reported, never imported."""
    settings = _settings(tmp_path, "sdl_target_shapes.db")
    app = create_app(settings)

    with TestClient(app) as client:
        project_id = _create_project(client, "SDLXLIFF Target Shapes")
        # No target marks at all (the factory writes <target></target>) → plain untranslated doc.
        doc = _upload(client, project_id, no_seg_defs_sdlxliff(), "no-marks.sdlxliff")
        segments = _segments(client, doc["id"])
        assert segments and all(not (s["target_text"] or "").strip() for s in segments)

        # Target text outside any segment mark: preserved untouched, reported, never imported.
        doc2 = _upload(
            client,
            project_id,
            unsegmented_target_text_sdlxliff(),
            "unsegmented-target.sdlxliff",
        )
        assert "sdlxliff.target_without_segment_marks" in _warnings(app, doc2["id"])
        assert all(
            (s["target_text"] or "") == "" for s in _segments(client, doc2["id"])
        )
        report = _export(client, doc2["id"])
        assert report["validation"]["no_op_byte_identical"] is True
        out = client.get(
            f"/api/v1/artifacts/{report['export_artifact_id']}/download"
        ).content
        assert out == unsegmented_target_text_sdlxliff()


def test_sdlxliff_export_refuses_ambiguous_target_marks(tmp_path: Path) -> None:
    """Direct export call with duplicate target marks must fail closed, not collapse them."""
    from app.filters.base import NodeExportInput
    from app.filters.sdlxliff.exporter import reconstruct_sdlxliff_document

    settings = _settings(tmp_path, "sdl_dup_target_export.db")
    source = Path(tmp_path / "source.sdlxliff")
    source.write_bytes(basic_sdlxliff())
    parsed = parse_document_package(
        source,
        source.name,
        source_locale="en-US",
        target_locale="fa-AF",
        settings=settings,
    )
    node = next(nd for nd in parsed.nodes if nd.segments)

    # A tampered source carrying two target marks for the same mid.
    tampered = Path(tmp_path / "tampered.sdlxliff")
    # Duplicate the first <target> mark inside <target> (Studio merge/split corruption shape).
    root = etree.fromstring(basic_sdlxliff().lstrip(b"\xef\xbb\xbf"))
    target = next(root.iter(f"{{{SDLXL_NS}}}target"))
    first_mark = target[0]
    import copy as _copy

    target.append(_copy.deepcopy(first_mark))
    tampered.write_bytes(etree.tostring(root, xml_declaration=True, encoding="UTF-8"))
    tampered_mids = [mark.get("mid") for mark in target]
    assert tampered_mids.count(tampered_mids[0]) == 2

    inputs = [
        NodeExportInput(
            node_id=node.structural_path,
            part_name=node.part_name,
            structural_path=node.structural_path,
            locator_json=node.locator_json,
            segments=[
                (seg.ordinal_in_node, 1, seg.source_text, f"{seg.source_text} edited")
                for seg in node.segments
            ],
            statuses=["translated"] * len(node.segments),
        )
    ]
    with pytest.raises(CatDomainError) as excinfo:
        reconstruct_sdlxliff_document(
            tampered,
            inputs,
            filename=tampered.name,
            target_locale="fa-AF",
            settings=settings,
        )
    assert excinfo.value.code == DiagnosticErrorCode.SDLXLIFF_DUPLICATE_SEGMENT_ID
    assert excinfo.value.diagnostics["reason"] == "duplicate_target_segment_id"


# ── Segment-scoped inline code identity ───────────────────────────────────


def test_sdlxliff_reused_inline_id_keeps_per_segment_identity(tmp_path: Path) -> None:
    """Two segments reuse Studio code id 1 with different markup: each keeps its own code."""
    settings = _settings(tmp_path, "sdl_reused_id.db")
    app = create_app(settings)

    with TestClient(app) as client:
        project_id = _create_project(client, "SDLXLIFF ReusedId")
        doc = _upload(
            client, project_id, reused_inline_id_sdlxliff(), "reused.sdlxliff"
        )
        segments = _segments(client, doc["id"])
        assert [s["source_plain"] for s in segments] == [
            "Bold phrase.",
            "Italic phrase.",
        ]
        # Both approved translations survive: each segment validated against its OWN code.
        assert all(s["target_text"] for s in segments)
        assert _stats(app, doc["id"])["sdlxliff"]["targets_imported"] == 2

        with Session(app.state.db_manager.engine) as db:
            locator = db.execute(
                text(
                    "SELECT locator_json FROM document_nodes WHERE document_id = :d "
                    "AND translatable = 1"
                ),
                {"d": doc["id"]},
            ).scalar_one()
        import json as _json

        registry = (_json.loads(locator) if isinstance(locator, str) else locator)[
            "tag_registry"
        ]
        ctypes = sorted(
            meta["native_ref"]["attributes"].get("ctype") for meta in registry.values()
        )
        # Two distinct platform codes, each bound to the Studio code its own segment declared.
        assert ctypes == ["bold", "italic"]

        for index, seg in enumerate(segments):
            _save(client, seg, f"{seg['source_text']} ویرایش", f"sdl-reused-{index}")

        report = _export(client, doc["id"])
        assert report["validation"]["valid"] is True
        out = client.get(
            f"/api/v1/artifacts/{report['export_artifact_id']}/download"
        ).content
        root = etree.fromstring(out.lstrip(b"\xef\xbb\xbf"))
        target_marks = {
            mark.get("mid"): mark
            for mark in root.iter(f"{{{SDLXL_NS}}}mrk")
            if mark.getparent().tag.endswith("target")
        }
        bold_g = target_marks["1"].find(f"{{{SDLXL_NS}}}g")
        italic_g = target_marks["2"].find(f"{{{SDLXL_NS}}}g")
        # Studio's own ids are reused verbatim (`id="1"` in both segments)...
        assert bold_g.get("id") == italic_g.get("id") == "1"
        # ...while each keeps the formatting it had: no cross-segment binding.
        assert bold_g.get("ctype") == "bold"
        assert italic_g.get("ctype") == "italic"


def test_sdlxliff_reused_inline_id_same_shape_imports_and_exports_per_segment(
    tmp_path: Path,
) -> None:
    """Identical markup shapes: only per-segment scoping can pair each segment correctly.

    With a unit-wide ``(element, id)`` lookup both segments bound to the first segment's code,
    which is only visible on export when the second segment's attributes change.
    """
    settings = _settings(tmp_path, "sdl_reused_shape.db")
    app = create_app(settings)

    with TestClient(app) as client:
        project_id = _create_project(client, "SDLXLIFF ReusedShape")
        doc = _upload(
            client, project_id, reused_inline_id_same_shape_sdlxliff(), "shape.sdlxliff"
        )
        segments = _segments(client, doc["id"])
        assert [s["source_plain"] for s in segments] == ["Bold one.", "Bold two."]
        assert _stats(app, doc["id"])["sdlxliff"]["targets_imported"] == 2

        for index, seg in enumerate(segments):
            _save(client, seg, f"{seg['source_text']} ویرایش", f"sdl-shape-{index}")

        report = _export(client, doc["id"])
        out = client.get(
            f"/api/v1/artifacts/{report['export_artifact_id']}/download"
        ).content
        root = etree.fromstring(out.lstrip(b"\xef\xbb\xbf"))
        target_marks = {
            mark.get("mid"): mark
            for mark in root.iter(f"{{{SDLXL_NS}}}mrk")
            if mark.getparent().tag.endswith("target")
        }
        first = target_marks["1"].find(f"{{{SDLXL_NS}}}g")
        second = target_marks["2"].find(f"{{{SDLXL_NS}}}g")
        assert first.get("id") == second.get("id") == "1"
        assert first.get("ctype") == second.get("ctype") == "bold"
        assert "ویرایش" in "".join(target_marks["1"].itertext())
        assert "ویرایش" in "".join(target_marks["2"].itertext())


def test_sdlxliff_ambiguous_inline_identity_within_one_segment_fails_closed(
    tmp_path: Path,
) -> None:
    """Duplicate code identity *inside* one segment cannot be paired → not carried over."""
    settings = _settings(tmp_path, "sdl_ambiguous_id.db")
    app = create_app(settings)

    with TestClient(app) as client:
        project_id = _create_project(client, "SDLXLIFF AmbiguousId")
        doc = _upload(
            client,
            project_id,
            duplicated_inline_id_in_one_segment_sdlxliff(),
            "ambiguous.sdlxliff",
        )
        stats = _stats(app, doc["id"])["sdlxliff"]
        assert stats["targets_imported"] == 0
        assert stats["targets_rejected"] == 1
        assert "sdlxliff.target_rejected_structural" in _warnings(app, doc["id"])
        segments = _segments(client, doc["id"])
        assert segments[0]["target_text"] == ""
        # Both distinct codes stay addressable for a human edit (g1 and g2 are separate tags).
        assert (
            "<g1>" in segments[0]["source_text"]
            and "<g2>" in segments[0]["source_text"]
        )


# ── Container pairs vs delimiter pairs ────────────────────────────────────


def test_sdlxliff_g_container_accepts_a_matched_bpt_ept_pair(tmp_path: Path) -> None:
    """Positive control: a properly paired delimiter inside a `g` container still imports."""
    settings = _settings(tmp_path, "sdl_g_bpt.db")
    app = create_app(settings)

    with TestClient(app) as client:
        project_id = _create_project(client, "SDLXLIFF G+Bpt")
        doc = _upload(
            client, project_id, g_with_valid_bpt_ept_sdlxliff(), "g-bpt.sdlxliff"
        )
        segments = _segments(client, doc["id"])
        assert len(segments) == 1
        # Two independent paired codes: the outer `g`, then the inner `bpt`/`ept`.
        assert segments[0]["source_text"].count("<g") == 2
        assert _stats(app, doc["id"])["sdlxliff"]["segments"] == 1

        _save(client, segments[0], "<g1>see <g2>پررنگ</g2> اینجا</g1>", "sdl-g-bpt")
        report = _export(client, doc["id"])
        assert report["validation"]["valid"] is True
        out = client.get(
            f"/api/v1/artifacts/{report['export_artifact_id']}/download"
        ).content
        mark = next(
            m
            for m in etree.fromstring(out.lstrip(b"\xef\xbb\xbf")).iter(
                f"{{{SDLXL_NS}}}mrk"
            )
            if m.get("mid") == "1" and m.getparent().tag.endswith("target")
        )
        # The g container is preserved and the delimiter pair is re-emitted as bpt/ept
        # *inside* it (never normalized to another <g>).
        assert [etree.QName(child).localname for child in mark] == ["g"]
        container = mark[0]
        assert container.get("ctype") == "link"
        assert [etree.QName(child).localname for child in container] == ["bpt", "ept"]
        assert container[0].get("id") == container[1].get("id") == "1"
        assert container[0].text == "<b>"
        assert container[1].text == "</b>"


def test_sdlxliff_nested_mrk_accepts_a_matched_it_et_pair(tmp_path: Path) -> None:
    """Positive control: a properly paired isolated-delimiter inside a `mrk` container."""
    settings = _settings(tmp_path, "sdl_mrk_it.db")
    app = create_app(settings)

    with TestClient(app) as client:
        project_id = _create_project(client, "SDLXLIFF Mrk+It")
        doc = _upload(
            client,
            project_id,
            nested_mrk_with_valid_it_et_sdlxliff(),
            "mrk-it.sdlxliff",
        )
        segments = _segments(client, doc["id"])
        assert len(segments) == 1
        assert segments[0]["source_text"].count("<g") == 2
        assert _stats(app, doc["id"])["sdlxliff"]["segments"] == 1

        _save(client, segments[0], "<g1>the <g2>اصطلاح</g2> here</g1>", "sdl-mrk-it")
        report = _export(client, doc["id"])
        assert report["validation"]["valid"] is True
        out = client.get(
            f"/api/v1/artifacts/{report['export_artifact_id']}/download"
        ).content
        mark = next(
            m
            for m in etree.fromstring(out.lstrip(b"\xef\xbb\xbf")).iter(
                f"{{{SDLXL_NS}}}mrk"
            )
            if m.get("mid") == "1" and m.getparent().tag.endswith("target")
        )
        # The non-seg mrk container is preserved and its it/et pair is re-emitted inside it.
        assert [etree.QName(child).localname for child in mark] == ["mrk"]
        container = mark[0]
        assert container.get("mtype") == "x-term"
        assert [etree.QName(child).localname for child in container] == ["it", "et"]
        assert container[0].get("id") == container[1].get("id") == "3"


def test_sdlxliff_delimiter_pair_outside_containers_round_trips(tmp_path: Path) -> None:
    """Positive control for the crossing check: a pair at the top level is not "crossing"."""
    settings = _settings(tmp_path, "sdl_pair_outside.db")
    app = create_app(settings)

    with TestClient(app) as client:
        project_id = _create_project(client, "SDLXLIFF Pair Outside")
        doc = _upload(
            client,
            project_id,
            bpt_ept_outside_containers_sdlxliff(),
            "pair-outside.sdlxliff",
        )
        segments = _segments(client, doc["id"])
        assert len(segments) == 1
        assert segments[0]["source_text"].count("<g") == 1

        _save(client, segments[0], "ببینید <g1>پررنگ</g1> اینجا", "sdl-pair-outside")
        report = _export(client, doc["id"])
        assert report["validation"]["valid"] is True
        out = client.get(
            f"/api/v1/artifacts/{report['export_artifact_id']}/download"
        ).content
        mark = next(
            m
            for m in etree.fromstring(out.lstrip(b"\xef\xbb\xbf")).iter(
                f"{{{SDLXL_NS}}}mrk"
            )
            if m.get("mid") == "1" and m.getparent().tag.endswith("target")
        )
        # Top-level delimiter pair re-emitted verbatim: bpt then ept, no container invented.
        assert [etree.QName(child).localname for child in mark] == ["bpt", "ept"]
        assert mark[0].get("id") == mark[1].get("id") == "1"
        assert mark[0].text == "<b>" and mark[1].text == "</b>"
        assert "پررنگ" in (mark[0].tail or "")


# ── Rejection of unsupported / unsafe structures ──────────────────────────


@pytest.mark.parametrize(
    ("payload_fn", "expected_code"),
    [
        (
            plain_xliff_renamed_sdlxliff,
            DiagnosticErrorCode.SDLXLIFF_DIALECT_UNRECOGNIZED,
        ),
        (wrong_namespace_sdlxliff, DiagnosticErrorCode.XLIFF_NAMESPACE_MISMATCH),
        (wrong_version_sdlxliff, DiagnosticErrorCode.SDLXLIFF_UNSUPPORTED_VERSION),
        (duplicate_mid_sdlxliff, DiagnosticErrorCode.SDLXLIFF_DUPLICATE_SEGMENT_ID),
        (duplicate_unit_id_sdlxliff, DiagnosticErrorCode.SDLXLIFF_DUPLICATE_UNIT_ID),
        (missing_mid_sdlxliff, DiagnosticErrorCode.SDLXLIFF_MISSING_SEGMENT_ID),
        (nested_seg_mark_sdlxliff, DiagnosticErrorCode.SDLXLIFF_UNSUPPORTED_STRUCTURE),
        (unsupported_inline_sdlxliff, DiagnosticErrorCode.SDLXLIFF_UNSUPPORTED_INLINE),
        (unsegmented_sdlxliff, DiagnosticErrorCode.SDLXLIFF_UNSUPPORTED_STRUCTURE),
        (
            target_marks_mismatch_sdlxliff,
            DiagnosticErrorCode.SDLXLIFF_UNSUPPORTED_STRUCTURE,
        ),
    ],
)
def test_sdlxliff_rejects_unsupported_structures(
    tmp_path: Path, payload_fn, expected_code: DiagnosticErrorCode
) -> None:
    settings = _settings(tmp_path, f"sdl_reject_{payload_fn.__name__}.db")
    path = tmp_path / "reject.sdlxliff"
    path.write_bytes(payload_fn())
    with pytest.raises(CatDomainError) as excinfo:
        parse_document_package(
            path,
            "reject.sdlxliff",
            source_locale="en-US",
            target_locale="fa-AF",
            settings=settings,
        )
    assert excinfo.value.code == expected_code, excinfo.value.message


def test_sdlxliff_rejects_sdl_namespaced_inline_markup(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "sdl_vendorinline.db")
    path = tmp_path / "vendor.sdlxliff"
    path.write_bytes(sdl_inline_namespaced_sdlxliff())
    with pytest.raises(CatDomainError) as excinfo:
        parse_document_package(
            path,
            "vendor.sdlxliff",
            source_locale="en-US",
            target_locale="fa-AF",
            settings=settings,
        )
    assert excinfo.value.code == DiagnosticErrorCode.XLIFF_NAMESPACE_MISMATCH


def test_sdlxliff_rejections_surface_via_api(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "sdl_api_reject.db")
    app = create_app(settings)

    with TestClient(app) as client:
        project_id = _create_project(client, "SDLXLIFF Reject API")
        res = client.post(
            f"/api/v1/projects/{project_id}/documents",
            files={
                "file": (
                    "plain.sdlxliff",
                    plain_xliff_renamed_sdlxliff(),
                    "application/x-sdlxliff+xml",
                )
            },
        )
        assert res.status_code == 400, res.text
        assert "SDLXLIFF_DIALECT_UNRECOGNIZED" in res.text


def test_generic_xliff_filter_is_unchanged(tmp_path: Path) -> None:
    """The generic XLIFF 1.2 path must behave exactly as before for .xlf uploads."""
    settings = _settings(tmp_path, "sdl_xliff_regression.db")
    app = create_app(settings)

    with TestClient(app) as client:
        project_id = _create_project(client, "XLIFF Regression")
        doc = _upload(
            client, project_id, basic_xliff(pretranslated=True), "bilingual.xlf"
        )
        assert doc["format"] == "xliff"
        assert len(_segments(client, doc["id"])) == 3

    # An SDLXLIFF-shaped document keeps its extension-based routing: `.xlf` stays generic.
    path = tmp_path / "renamed.xlf"
    path.write_bytes(basic_sdlxliff())
    detected = detect_and_validate_document(path, "renamed.xlf", settings)
    assert detected.detected_format == "xliff"
    assert detected.filter_id == "xliff-interchange-v1"
