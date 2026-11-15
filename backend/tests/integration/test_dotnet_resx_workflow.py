"""End-to-end .NET RESX workflow (import -> translate -> validated export).

Covers: detection/filter id, resource-key identity, `#` developer `<comment>` context,
typed/serialized/file-ref/MIME-base64 resources preserved untouched (never prose),
composite-format placeholder protection (`{0}`, `{1,-10:N0}`, `{0:yyyy-MM-dd}`, escaped
`{{`/`}}`), `xml:space`, empty values, satellite-file reporting, byte-identical no-op
export, byte-surgical translated export (only `<value>` text changes; every other byte is
preserved), re-import identity, delivery/job persistence, capability reporting and RTL.

All fixtures are synthetic (`tests/fixtures/resx_factory.py`).
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import DocumentModel, ExportDelivery, ProcessingJob
from app.filters.registry import parse_document_package
from app.main import create_app
from app.services.visual_preview_service import get_backend_visual_format_capability
from tests.fixtures.resx_factory import (
    resx_crlf,
    resx_inline_markup,
    resx_neutral,
    resx_satellite_target,
    resx_with_bom,
)

RESX_MEDIA_TYPE = "application/xml"


def _settings(tmp_path: Path, name: str) -> Settings:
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
        files={"file": (name, payload, RESX_MEDIA_TYPE)},
    )
    assert res.status_code == 201, res.text
    return res.json()


def _segments(client: TestClient, document_id: str) -> list[dict]:
    res = client.get(f"/api/v1/documents/{document_id}/segments")
    assert res.status_code == 200, res.text
    return res.json()["items"]


def _save(client: TestClient, segment: dict, target: str, key: str) -> dict:
    res = client.put(
        f"/api/v1/segments/{segment['id']}/target",
        json={
            "target_text": target,
            "status": "translated",
            "based_on_revision_no": segment["current_revision_no"],
            "idempotency_key": key,
            "origin": "human",
        },
    )
    assert res.status_code == 200, res.text
    return res.json()


def _stats(app, document_id: str) -> dict:
    with Session(app.state.db_manager.engine) as db:
        row = db.scalar(select(DocumentModel).where(DocumentModel.id == document_id))
        return dict(row.stats_json or {})


def _warnings(app, document_id: str) -> set[str]:
    with Session(app.state.db_manager.engine) as db:
        row = db.scalar(select(DocumentModel).where(DocumentModel.id == document_id))
        return {w["code"] for w in (row.warnings_json or [])}


def test_resx_ingest_resources_comments_and_typed_preservation(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "resx_ingest.db")
    app = create_app(settings)

    with TestClient(app) as client:
        project_id = _create_project(client, "RESX Ingest")
        doc = _upload(client, project_id, resx_neutral(), "Strings.resx")
        assert doc["format"] == "resx"

        stats = _stats(app, doc["id"])["resx"]
        assert stats["profile"] == "resx"
        assert stats["resources"] == 9
        assert stats["translatable_resources"] == 3
        assert stats["typed_resources"] == 5
        assert stats["empty_values"] == 1
        assert stats["resources_with_comments"] == 1
        assert stats["filter_id"] == "dotnet-resx-v1"
        assert stats["composite_placeholders"] == 5
        assert stats["literal_brace_tokens"] == 1

        segments = _segments(client, doc["id"])
        assert len(segments) == 3
        texts = {s["source_plain"] for s in segments}
        assert "Hello, {0}! You have {1,-10:N0} new messages." in texts
        assert "Use {{braces}} literally: {0}" in texts
        assert "Appointment: {0:yyyy-MM-dd} at {1:HH:mm}" in texts

        # Typed / serialized / binary / file-ref resources never become prose segments.
        joined = " ".join(s["source_text"] for s in segments)
        for forbidden in ("logo.png", "iVBORw0KGgo", "ArrayOfString", "10, 20", "AAEAAAD/////"):
            assert forbidden not in joined
        assert "resx.typed_resources_preserved" in _warnings(app, doc["id"])
        assert "resx.empty_values_skipped" in _warnings(app, doc["id"])

        # Placeholders are atomic tokens; the plain text keeps them readable.
        greeting = next(s for s in segments if s["source_plain"].startswith("Hello, {0}"))
        assert greeting["source_text"].count("<ph") == 2
        assert [(t["protected_text"], t["kind"]) for t in greeting["inline_tags"]] == [
            ("{0}", "placeholder"),
            ("{1,-10:N0}", "placeholder"),
        ]

        # Developer <comment> is exposed as context on the node, not as translatable text.
        with Session(app.state.db_manager.engine) as db:
            locator = db.execute(
                text(
                    "SELECT locator_json FROM document_nodes WHERE document_id = :d "
                    "AND translatable = 1"
                ),
                {"d": doc["id"]},
            ).scalars().all()
        import json as _json

        comments = [
            str((_json.loads(item) if isinstance(item, str) else item).get("comment") or "")
            for item in locator
        ]
        assert any("dashboard header" in c for c in comments)

        # Identity determinism across re-import of identical bytes.
        sub = tmp_path / "reparse"
        sub.mkdir(exist_ok=True)
        tmp_p = sub / "Strings.resx"
        tmp_p.write_bytes(resx_neutral())
        fresh = parse_document_package(
            tmp_p, "Strings.resx", source_locale="en-US", target_locale="fa-AF", settings=settings
        )
        with Session(app.state.db_manager.engine) as db:
            db_keys = {
                r[0]
                for r in db.execute(
                    text("SELECT natural_key FROM segments WHERE document_id = :d"),
                    {"d": doc["id"]},
                ).all()
            }
        fresh_keys = {seg.natural_key for nd in fresh.nodes for seg in nd.segments}
        assert db_keys == fresh_keys

        # Tier-1 structural capability + MT gateway parity with other formats.
        cap = get_backend_visual_format_capability("resx")
        assert cap["supported"] is False
        assert "Structural" in cap["fidelity_label"]
        preview = client.get(f"/api/v1/documents/{doc['id']}/preview")
        assert preview.status_code == 200
        assert preview.json()["visual_preview_capability"]["supported"] is False
        mt = client.post(f"/api/v1/segments/{segments[0]['id']}/mt/translate", json={})
        assert mt.status_code == 200, mt.text
        assert mt.json()["suggestion"]["provider_id"] == "mock"


def test_resx_satellite_resource_is_reported_not_translated(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "resx_sat.db")
    app = create_app(settings)

    with TestClient(app) as client:
        project_id = _create_project(client, "RESX Satellite")
        doc = _upload(client, project_id, resx_satellite_target(), "Strings.fa.resx")
        stats = _stats(app, doc["id"])["resx"]
        assert stats["satellite_culture"] == "fa"
        assert "resx.satellite_resource_detected" in _warnings(app, doc["id"])
        # Mono-lingual RESX never auto-imports translations (nothing can be overwritten).
        segments = _segments(client, doc["id"])
        assert segments and all(not (s["target_text"] or "").strip() for s in segments)


def test_resx_noop_export_is_byte_identical(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "resx_noop.db")
    app = create_app(settings)

    for name, payload in (
        ("Strings.resx", resx_neutral()),
        ("Crlf.resx", resx_crlf()),
        ("Bom.resx", resx_with_bom()),
    ):
        with TestClient(app) as client:
            project_id = _create_project(client, f"RESX Noop {name}")
            doc = _upload(client, project_id, payload, name)
            ex = client.post(
                f"/api/v1/documents/{doc['id']}/export", json={"require_all_confirmed": False}
            )
            assert ex.status_code == 200, ex.text
            report = ex.json()
            assert report["export_format"] == "resx"
            assert report["validation"]["byte_identical_noop"] is True
            assert report["source_sha256_verified"] == hashlib.sha256(payload).hexdigest()
            dl = client.get(f"/api/v1/artifacts/{report['export_artifact_id']}/download")
            assert dl.content == payload


def test_resx_translated_export_splices_only_values(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "resx_export.db")
    app = create_app(settings)
    payload = resx_neutral()

    with TestClient(app) as client:
        project_id = _create_project(client, "RESX Export")
        doc = _upload(client, project_id, payload, "Strings.resx")
        segments = _segments(client, doc["id"])

        greeting = next(s for s in segments if s["source_plain"].startswith("Hello, {0}"))
        _save(client, greeting, "سلام، <ph0/>! شما <ph1/> پیام تازه دارید.", "resx-save-1")
        # `{{...}}` runs are atomic: the placeholder name is never translated.
        braces = next(s for s in segments if s["source_plain"].startswith("Use {{"))
        assert [t["protected_text"] for t in braces["inline_tags"]] == ["{{braces}}", "{0}"]
        _save(client, braces, "از <ph0/> به‌صورت عینی استفاده کنید: <ph1/>", "resx-save-2")

        ex = client.post(
            f"/api/v1/documents/{doc['id']}/export", json={"require_all_confirmed": False}
        )
        assert ex.status_code == 200, ex.text
        report = ex.json()
        validation = report["validation"]
        assert validation["valid"] is True
        assert validation["byte_identical_noop"] is False
        assert validation["splice_only_modified_values"] is True
        assert validation["resource_structure_verified"] is True
        assert validation["typed_resources_preserved"] is True
        assert validation["comments_and_metadata_preserved"] is True
        assert validation["placeholders_verified"] is True
        assert validation["deterministic_output"] is True

        out = client.get(f"/api/v1/artifacts/{report['export_artifact_id']}/download").content
        out_text = out.decode("utf-8")

        # Only intended values changed...
        assert "<value>سلام، {0}! شما {1,-10:N0} پیام تازه دارید.</value>" in out_text
        assert "<value>از {{braces}} به‌صورت عینی استفاده کنید: {0}</value>" in out_text
        # ...and every other byte is byte-for-byte the uploaded content.
        assert "<comment>Shown on the dashboard header.</comment>" in out_text
        assert 'xml:space="preserve"' in out_text
        assert "System.Resources.ResXResourceReader" in out_text
        assert "Resources\\logo.png" in out_text
        assert "iVBORw0KGgoAAAANSUhEUg==" in out_text
        assert "<string>one</string>" in out_text
        assert "<value>Appointment: {0:yyyy-MM-dd} at {1:HH:mm}</value>" in out_text

        # Splice check: unchanged prefix/suffix regions are identical to the source.
        assert out_text.startswith(payload.decode("utf-8")[:200])
        assert out_text.endswith(payload.decode("utf-8")[-400:])
        assert report["export_filename"].endswith("_fa-AF.resx")

        with Session(app.state.db_manager.engine) as db:
            delivery = db.scalar(
                select(ExportDelivery).where(ExportDelivery.document_id == doc["id"])
            )
            assert delivery is not None and delivery.export_format == "resx"
            job = db.scalar(
                select(ProcessingJob).where(ProcessingJob.job_type == "export_document")
            )
            assert job is not None

        # Re-importing the export yields the same keys and carries the new values as source.
        sub = tmp_path / "reimport"
        sub.mkdir(exist_ok=True)
        out_p = sub / "Strings.resx"
        out_p.write_bytes(out)
        reparsed = parse_document_package(
            out_p, "Strings.resx", source_locale="fa-AF", target_locale="en-US", settings=settings
        )
        fresh_keys = {seg.natural_key for nd in reparsed.nodes for seg in nd.segments}
        with Session(app.state.db_manager.engine) as db:
            db_keys = {
                r[0]
                for r in db.execute(
                    text("SELECT natural_key FROM segments WHERE document_id = :d"),
                    {"d": doc["id"]},
                ).all()
            }
        assert fresh_keys == db_keys
        assert any(
            seg.source_plain == "سلام، {0}! شما {1,-10:N0} پیام تازه دارید."
            for nd in reparsed.nodes
            for seg in nd.segments
        )


def test_resx_inline_markup_and_percent_tokens_are_protected(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "resx_inline.db")
    app = create_app(settings)

    with TestClient(app) as client:
        project_id = _create_project(client, "RESX Inline")
        doc = _upload(client, project_id, resx_inline_markup(), "Rich.resx")
        segments = _segments(client, doc["id"])

        rich = next(s for s in segments if s["source_plain"].startswith("Read more"))
        assert "<g" in rich["source_text"]
        assert all(t["kind"] in {"open", "close"} for t in rich["inline_tags"])
        percent = next(s for s in segments if "100%" in s["source_plain"])
        assert "%s" in percent["source_plain"] and "%d" in percent["source_plain"]
        assert percent["source_text"].count("<ph") == 2
