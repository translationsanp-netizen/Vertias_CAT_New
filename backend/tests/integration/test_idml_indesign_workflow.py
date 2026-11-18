"""End-to-end IDML (InDesign) specialist workflow: ingest → edit → export → validate.

Covers deterministic segment ordering/identity, placeholder & RTL preservation,
no-op byte-identical export, translated round-trip with untouched-part verification,
source-package immutability, delivery/job persistence, capability warnings, and the
honest Tier-1-only visual-preview capability. All fixtures are synthetic.
"""

from __future__ import annotations

import hashlib
import io
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import DocumentModel, ExportDelivery, ProcessingJob
from app.filters.registry import parse_document_package
from app.main import create_app
from app.services.visual_preview_service import get_backend_visual_format_capability
from tests.fixtures.idml_factory import build_idml_package, build_story_xml


def _settings(tmp_path: Path, name: str = "idml_wf.db") -> Settings:
    return Settings(
        database_url=f"sqlite:///{(tmp_path / name).as_posix()}",
        storage_root=tmp_path / f"store_{name}",
        environment="test",
        render_worker_enabled=False,
    )


def _create_project(client: TestClient, name: str) -> str:
    res = client.post(
        "/api/v1/projects",
        json={"name": name, "source_locale": "en-US", "target_locale": "fa-AF"},
    )
    assert res.status_code in (200, 201), res.text
    return res.json()["id"]


def _upload_idml(client: TestClient, project_id: str, payload: bytes, name: str = "dossier.idml") -> dict:
    res = client.post(
        f"/api/v1/projects/{project_id}/documents",
        files={"file": (name, payload, "application/octet-stream")},
    )
    assert res.status_code == 201, res.text
    return res.json()


def _segments(client: TestClient, document_id: str) -> list[dict]:
    res = client.get(f"/api/v1/documents/{document_id}/segments")
    assert res.status_code == 200, res.text
    return res.json()["items"]


def _save_target(client: TestClient, segment: dict, target: str, key: str) -> None:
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


def test_idml_ingest_order_identity_placeholders_rtl_and_capabilities(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "idml_ingest.db")
    app = create_app(settings)
    payload = build_idml_package()

    with TestClient(app) as client:
        project_id = _create_project(client, "IDML Ingest")
        doc = _upload_idml(client, project_id, payload)
        assert doc["format"] == "idml"
        segments = _segments(client, doc["id"])
        assert len(segments) >= 20

        # Deterministic order: first segment is the English story heading; ordinal 1..N ascending.
        assert segments[0]["ordinal"] == 1
        assert segments[0]["source_text"] == "Procurement Framework Agreement 2026"
        ordinals = [s["ordinal"] for s in segments]
        assert ordinals == sorted(ordinals)
        assert ordinals == list(range(1, len(segments) + 1))

        # Story order: English story first, RTL story after, appendix last.
        rtl_idx = next(i for i, s in enumerate(segments) if "قرارداد" in s["source_text"])
        appendix_idx = next(i for i, s in enumerate(segments) if "customs clearance" in s["source_text"])
        assert rtl_idx > 0 and appendix_idx > rtl_idx

        # Inline placeholder protection: {var} becomes a protected <ph1/> token.
        ph_seg = next(s for s in segments if "<ph1/>" in s["source_text"])
        assert "{var}" in ph_seg["source_plain"]

        # RTL content preserved verbatim (no reversal / mojibake).
        rtl_texts = " ".join(s["source_text"] for s in segments)
        for needle in ("قرارداد", "ژباړه", "اتفاقية"):
            assert needle in rtl_texts

        # Hyperlink anchor text and table cells are translatable content.
        assert "supplier portal" in rtl_texts
        assert "Milestone" in rtl_texts and "Terminology prep" in rtl_texts

        # Protected field content is NEVER extracted.
        assert "%%PAGE%%" not in rtl_texts

        # Capability/stats inventory persisted on the document row.
        with Session(app.state.db_manager.engine) as db:
            doc_row = db.scalar(select(DocumentModel).where(DocumentModel.id == doc["id"]))
            assert doc_row is not None
            idml_stats = (doc_row.stats_json or {}).get("idml", {})
            assert idml_stats["stories"] == 3
            assert idml_stats["spreads"] == 2
            assert idml_stats["text_frames_inventory"] == 4
            assert idml_stats["protected_contents"] == 1
            assert idml_stats["hyperlink_objects"] == 1
            assert idml_stats["tables"] == 1
            assert idml_stats["fields"] == 1
            db_nkeys = {
                row[0]
                for row in db.execute(
                    text("SELECT natural_key FROM segments WHERE document_id = :d"),
                    {"d": doc["id"]},
                ).all()
            }

        # Natural-key identity: a fresh parse of the same bytes yields the same keys.
        tmp_payload = tmp_path / "reparse.idml"
        tmp_payload.write_bytes(payload)
        fresh = parse_document_package(
            tmp_payload, "reparse.idml", source_locale="en-US", settings=settings
        )
        fresh_nkeys = {seg.natural_key for nd in fresh.nodes for seg in nd.segments}
        assert db_nkeys == fresh_nkeys
        assert len(fresh_nkeys) == len(segments)

        # Visual capability: honest Tier-1 structural only (no fabricated preview).
        cap = get_backend_visual_format_capability("idml")
        assert cap["supported"] is False
        assert "Structural" in cap["fidelity_label"]
        preview = client.get(f"/api/v1/documents/{doc['id']}/preview")
        assert preview.status_code == 200, preview.text
        body = preview.json()
        assert body["visual_preview_capability"]["supported"] is False

        # Design-map consistency warnings surface as structured document warnings.
        ordered = [
            "Stories/Story_uEnglish1.xml",
            "Stories/Story_uRTL2.xml",
            "Stories/Story_uAppendix3.xml",
        ]
        warn_pkg = build_idml_package(
            story_order=ordered + ["Stories/Story_uMissing.xml"],
            extra_entries=[
                ("Stories/Story_uExtra.xml", build_story_xml(self_id="Story_uExtra", blocks=[]))
            ],
        )
        warn_doc = _upload_idml(client, project_id, warn_pkg, "warnings.idml")
        with Session(app.state.db_manager.engine) as db:
            warn_row = db.scalar(
                select(DocumentModel).where(DocumentModel.id == warn_doc["id"])
            )
            assert warn_row is not None
            codes = {w["code"] for w in (warn_row.warnings_json or [])}
            assert "idml.designmap_missing_story" in codes
            assert "idml.story_not_in_designmap" in codes


def test_idml_no_op_export_is_byte_identical_and_source_immutable(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "idml_noop.db")
    app = create_app(settings)
    payload = build_idml_package()
    source_sha = hashlib.sha256(payload).hexdigest()

    with TestClient(app) as client:
        project_id = _create_project(client, "IDML No-Op Export")
        doc = _upload_idml(client, project_id, payload)

        res = client.post(
            f"/api/v1/documents/{doc['id']}/export",
            json={"require_all_confirmed": False, "notes": "no-op"},
        )
        assert res.status_code == 200, res.text
        report = res.json()
        assert report["export_format"] == "idml"
        assert report["export_filename"].endswith("_fa-AF.idml")
        assert report["validation"]["no_op_byte_identical"] is True
        assert report["validation"]["raw_compressed_streams_preserved"] is True
        assert report["modified_parts"] == []
        assert report["source_sha256_verified"] == source_sha

        dl = client.get(f"/api/v1/artifacts/{report['export_artifact_id']}/download")
        assert dl.status_code == 200
        assert hashlib.sha256(dl.content).hexdigest() == source_sha
        assert dl.content == payload

        # Source bytes on disk are never rewritten (immutability is structural:
        # export reads a pinned, hash-verified copy of the source artifact).
        with Session(app.state.db_manager.engine) as db:
            delivery = db.scalar(
                select(ExportDelivery).where(ExportDelivery.document_id == doc["id"])
            )
            assert delivery is not None
            assert delivery.export_format == "idml"
            job = db.scalar(
                select(ProcessingJob).where(
                    ProcessingJob.source_file_version_id == delivery.source_file_version_id,
                    ProcessingJob.job_type == "export_idml",
                )
            )
            assert job is not None and job.state == "succeeded"


def test_idml_translated_roundtrip_restores_placeholders_and_keeps_structure(
    tmp_path: Path,
) -> None:
    settings = _settings(tmp_path, "idml_roundtrip.db")
    app = create_app(settings)
    payload = build_idml_package()
    source_sha = hashlib.sha256(payload).hexdigest()

    with TestClient(app) as client:
        project_id = _create_project(client, "IDML Roundtrip")
        doc = _upload_idml(client, project_id, payload)
        segments = _segments(client, doc["id"])

        # Translate: heading, placeholder-bearing body, hyperlink anchor, RTL sentence.
        heading = segments[0]
        _save_target(client, heading, "چارچوب تدارکات 2026", "idml-rt-1")
        ph_seg = next(s for s in segments if "<ph1/>" in s["source_text"])
        _save_target(
            client,
            ph_seg,
            "شرایط پرداخت با <ph1/> حفظ می‌شود.",
            "idml-rt-2",
        )
        link_seg = next(s for s in segments if s["source_text"] == "supplier portal")
        _save_target(client, link_seg, "پورتال تأمین‌کنندگان", "idml-rt-3")
        rtl_seg = next(s for s in segments if s["source_text"].startswith("قرارداد"))
        _save_target(client, rtl_seg, "متن ترجمه‌شده قرارداد تدارکات ۲۰۲۶.", "idml-rt-4")

        res = client.post(
            f"/api/v1/documents/{doc['id']}/export",
            json={"require_all_confirmed": False, "notes": "translated"},
        )
        assert res.status_code == 200, res.text
        report = res.json()
        assert report["export_format"] == "idml"
        assert report["validation"]["no_op_byte_identical"] is False
        assert report["validation"]["stories_reparse_ok"] is True
        assert report["validation"]["all_designmap_hrefs_resolve"] is True
        # Finding A/B: export obeys the UCF mimetype rule and reports honest
        # preservation levels (payloads+metadata yes, raw compressed streams no).
        assert report["validation"]["mimetype_first_and_stored"] is True
        assert report["validation"]["unchanged_entry_payloads_and_metadata_match"] is True
        assert report["validation"]["raw_compressed_streams_preserved"] is False
        assert report["modified_parts"]  # at least the English + RTL stories changed
        assert report["source_sha256_verified"] == source_sha

        dl = client.get(f"/api/v1/artifacts/{report['export_artifact_id']}/download")
        assert dl.status_code == 200
        out_bytes = dl.content
        assert hashlib.sha256(out_bytes).hexdigest() != source_sha  # content changed
        # Exporter output itself obeys the UCF mimetype packaging rule.
        with zipfile.ZipFile(io.BytesIO(out_bytes)) as out_zf_for_rule:
            out_first = out_zf_for_rule.infolist()[0]
            assert out_first.filename == "mimetype"
            assert out_first.compress_type == zipfile.ZIP_STORED

        # Every UNCHANGED entry keeps its uncompressed payload AND ZIP metadata
        # (order, compression method, timestamp, CRC). Raw compressed streams are
        # re-deflated by design and are NOT compared (documented, not claimed).
        modified = set(report["modified_parts"])
        with zipfile.ZipFile(io.BytesIO(payload)) as src, zipfile.ZipFile(io.BytesIO(out_bytes)) as out:
            assert src.namelist() == out.namelist()
            unchanged_count = 0
            for name in src.namelist():
                if name in modified:
                    continue
                src_info, out_info = src.getinfo(name), out.getinfo(name)
                assert src_info.compress_type == out_info.compress_type, f"method changed: {name}"
                assert src_info.date_time == out_info.date_time, f"timestamp changed: {name}"
                assert src_info.CRC == out_info.CRC, f"CRC changed: {name}"
                assert src.read(name) == out.read(name), f"untouched payload changed: {name}"
                unchanged_count += 1
            assert unchanged_count == report["validation"]["unchanged_entries_verified"]

        # Re-parse the export: translated texts present, placeholders restored,
        # and structural inventory (hyperlink/table/styles) preserved.
        out_path = tmp_path / "translated.idml"
        out_path.write_bytes(out_bytes)
        reparsed = parse_document_package(
            out_path, "translated.idml", source_locale="en-US", settings=settings
        )
        texts = [s.source_text for nd in reparsed.nodes for s in nd.segments]
        assert "چارچوب تدارکات 2026" in texts
        assert "پورتال تأمین‌کنندگان" in texts
        assert "متن ترجمه‌شده قرارداد تدارکات ۲۰۲۶." in texts
        # Placeholder-bearing segment round-trips: source_text re-protects {var} as
        # <ph1/> on ingest, and the plain rendering keeps the literal {var}.
        reparsed_texts = [
            seg.source_text for nd in reparsed.nodes for seg in nd.segments
        ]
        reparsed_plains = [
            seg.source_plain for nd in reparsed.nodes for seg in nd.segments
        ]
        assert any("<ph1/>" in t for t in reparsed_texts)
        assert any("{var}" in t for t in reparsed_plains)
        _ = texts
        # Untargeted segments keep their source text (untouched content preserved).
        assert "Terminology prep" in texts
        # Untargeted Pashto sentence stays byte-identical (data-driven, not retyped).
        untouched_pashto = next(
            s0["source_text"] for s0 in segments if s0["source_text"].startswith("د د")
        )
        assert untouched_pashto in texts

        stats = reparsed.stats["idml"]
        assert stats["hyperlink_objects"] == 1
        assert stats["tables"] == 1
        assert stats["protected_contents"] == 1
        assert stats["stories"] == 3

        # Raw XML check: the protected placeholder is literal text in the story file,
        # and no protection token leaked into the package.
        with zipfile.ZipFile(io.BytesIO(out_bytes)) as out:
            english = out.read("Stories/Story_uEnglish1.xml").decode("utf-8")
            assert "{var}" in english
            assert "<ph1/>" not in english
            assert "Payment terms are non-negotiable" in english  # untargeted run preserved
            assert 'AppliedStyleSheet="CharacterStyle/$ID/Strong"' in english  # styles intact
            assert 'DestinationUniqueKey="dest-portal-2026"' in english  # hyperlink intact
            field_xml = out.read("Stories/Story_uEnglish1.xml").decode("utf-8")
            assert "%%PAGE%%" in field_xml  # protected field untouched


def test_idml_reupload_carries_segments_by_natural_key(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "idml_versions.db")
    app = create_app(settings)
    payload = build_idml_package()

    with TestClient(app) as client:
        project_id = _create_project(client, "IDML Versions")
        doc_v1 = _upload_idml(client, project_id, payload, "versioned.idml")
        segs_v1 = _segments(client, doc_v1["id"])
        target_seg = segs_v1[0]
        _save_target(client, target_seg, "نسخه اول ترجمه شده", "idml-v1-save")

        # Same logical filename, same bytes -> v2 with translation carry-over.
        doc_v2 = _upload_idml(client, project_id, payload, "versioned.idml")
        assert doc_v2["version_number"] == 2
        segs_v2 = _segments(client, doc_v2["id"])
        assert len(segs_v2) == len(segs_v1)

        by_nkey_v1 = {s.get("natural_key") or s["id"]: s for s in segs_v1}
        carried = next(s for s in segs_v2 if s["ordinal"] == target_seg["ordinal"])
        assert carried["target_text"] == "نسخه اول ترجمه شده"
        assert carried["current_revision_no"] >= 1
        _ = by_nkey_v1

        # Natural keys are stable across versions: v1 and v2 map ordinals identically.
        with Session(app.state.db_manager.engine) as db:
            def keys_for(document_id: str) -> list[tuple[int, str]]:
                rows = db.execute(
                    text(
                        "SELECT ordinal, natural_key FROM segments "
                        "WHERE document_id = :d ORDER BY ordinal"
                    ),
                    {"d": document_id},
                ).all()
                return [(int(o), str(k)) for o, k in rows]

            assert keys_for(doc_v1["id"]) == keys_for(doc_v2["id"])


def test_idml_multiformat_regressions_still_pass(tmp_path: Path) -> None:
    """Guard: enabling IDML/XLIFF did not change detection of the existing format set."""
    from app.filters.detector import EXTENSION_TO_FORMAT, SUPPORTED_DOCUMENT_FORMATS

    assert set(SUPPORTED_DOCUMENT_FORMATS) == {
        "docx", "xlsx", "pptx", "html", "xml", "md", "json", "pdf", "idml", "xliff",
        "yaml", "po", "pot", "resx", "android_resources", "sdlxliff", "mqxliff", "mxliff",
        "txlf", "xliff2", "xliff21", "xliff22",
        "apple_strings", "apple_stringsdict", "xcstrings",
    }
    assert EXTENSION_TO_FORMAT[".idml"] == "idml"
    for ext in (".docx", ".xlsx", ".pptx", ".html", ".xml", ".md", ".json", ".pdf"):
        assert ext in EXTENSION_TO_FORMAT
