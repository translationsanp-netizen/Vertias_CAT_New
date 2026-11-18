"""End-to-end YAML localization workflow: Vue i18n & Rails locale files.

Covers profile detection, deterministic identity, placeholder/ICU protection,
RTL (Dari/Pashto/Arabic), array/non-string/empty handling, multi-root Rails
selection, comment-preserving skeleton export with byte-identical no-op,
translated round-trip + re-import, QA placeholder gating, MT integration,
delivery/job persistence, and format-registry regression. Also covers alias/merge
safety on export (copy-on-write path detachment so one translation never overwrites
a sibling alias path; aliases outside translated paths stay aliased) and real
UTF-8 BOM bytes on translated output. All fixtures synthetic.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from fastapi.testclient import TestClient
import pytest
from ruamel.yaml.comments import CommentedMap
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import DocumentModel, ExportDelivery, ProcessingJob
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode
from app.filters.base import NodeExportInput
from app.filters.registry import parse_document_package, reconstruct_document_package
from app.filters.yaml_filter.loader import load_yaml_document
from app.main import create_app
from app.services.visual_preview_service import get_backend_visual_format_capability
from tests.fixtures.yaml_factory import (
    alias_fanout_yaml,
    alias_sibling_yaml,
    bom_yaml,
    crlf_yaml,
    merge_inside_alias_yaml,
    merge_keys_yaml,
    mixed_alias_yaml,
    mixed_nested_alias_yaml,
    nested_alias_fanout_yaml,
    nested_alias_yaml,
    nested_merge_derived_yaml,
    nested_merge_keys_yaml,
    rails_locale_yaml,
    rails_mismatched_root_yaml,
    rails_multi_root_yaml,
    rails_shared_alias_yaml,
    shared_alias_yaml,
    vue_i18n_yaml,
)

UTF8_BOM_BYTES = b"\xef\xbb\xbf"


def _settings(tmp_path: Path, name: str = "yaml_wf.db") -> Settings:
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


def _upload(client: TestClient, project_id: str, payload: bytes, name: str) -> dict:
    res = client.post(
        f"/api/v1/projects/{project_id}/documents",
        files={"file": (name, payload, "application/yaml")},
    )
    assert res.status_code == 201, res.text
    return res.json()


def _segments(client: TestClient, document_id: str) -> list[dict]:
    res = client.get(f"/api/v1/documents/{document_id}/segments")
    assert res.status_code == 200, res.text
    return res.json()["items"]


def _save(client: TestClient, segment: dict, target: str, key: str, *, status: str = "translated") -> dict:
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


def test_yaml_vue_ingest_identity_placeholders_and_rtl(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "yaml_vue.db")
    app = create_app(settings)
    payload = vue_i18n_yaml()

    with TestClient(app) as client:
        project_id = _create_project(client, "YAML Vue")
        doc = _upload(client, project_id, payload, "messages.yml")
        assert doc["format"] == "yaml"
        segments = _segments(client, doc["id"])

        # Deterministic ordering and locale-qualified identity.
        assert [s["ordinal"] for s in segments] == list(range(1, len(segments) + 1))
        first = segments[0]
        assert first["source_text"] == "Home"

        # Placeholder protection: {name}, %{name} and the ICU message are protected.
        greeting = next(s for s in segments if s["source_text"].startswith("Hello"))
        assert "<ph" in greeting["source_text"]
        assert "{name}" in greeting["source_plain"]
        railsy = next(s for s in segments if s["source_text"].startswith("Welcome"))
        assert "%{user}" in railsy["source_plain"]
        icu = next(s for s in segments if s["source_text"].startswith("<ph"))
        assert "{count, plural" in icu["source_plain"]

        # Arrays / non-strings / empties are preserved, never extracted.
        joined = " ".join(s["source_text"] for s in segments)
        assert "Sunday" not in joined and "version" not in joined
        with Session(app.state.db_manager.engine) as db:
            row = db.scalar(select(DocumentModel).where(DocumentModel.id == doc["id"]))
            stats = (row.stats_json or {}).get("yaml", {})
            assert stats["profile"] == "vue"
            assert stats["arrays_preserved"] == 1
            assert stats["non_string_values"] == 2
            assert stats["empty_values"] >= 1
            assert stats["icu_messages_protected"] >= 1
            codes = {w["code"] for w in (row.warnings_json or [])}
            assert "yaml.source_locale_assumed" in codes
            assert "yaml.array_values_not_translated" in codes

        # RTL content (Dari / Pashto / Arabic / mixed) extracted verbatim.
        assert "قرارداد خدمات تدارکاتی" in joined
        assert "د کابل تدارکاتو" in joined
        assert "اتفاقية الخدمات" in joined
        assert "Clause 4.2" in joined and "ضمیمه" in joined

        # Natural-key identity: fresh parse of identical bytes under the same
        # logical filename (platform convention — version carry-over keys on it).
        sub = tmp_path / "reparse"
        sub.mkdir(exist_ok=True)
        tmp_p = sub / "messages.yml"
        tmp_p.write_bytes(payload)
        fresh = parse_document_package(
            tmp_p, "messages.yml", source_locale="en-US", target_locale="fa-AF", settings=settings
        )
        with Session(app.state.db_manager.engine) as db:
            db_keys = {
                row_[0]
                for row_ in db.execute(
                    text("SELECT natural_key FROM segments WHERE document_id = :d"),
                    {"d": doc["id"]},
                ).all()
            }
        fresh_keys = {seg.natural_key for nd in fresh.nodes for seg in nd.segments}
        assert db_keys == fresh_keys and len(fresh_keys) == len(segments)

        # Preview capability declaration (Tier-1 only) + MT gateway integration.
        cap = get_backend_visual_format_capability("yaml")
        assert cap["supported"] is False
        assert "Structural" in cap["fidelity_label"]
        preview = client.get(f"/api/v1/documents/{doc['id']}/preview")
        assert preview.status_code == 200
        assert preview.json()["visual_preview_capability"]["supported"] is False
        mt = client.post(f"/api/v1/segments/{segments[0]['id']}/mt/translate", json={})
        assert mt.status_code == 200, mt.text
        assert mt.json()["suggestion"]["provider_id"] == "mock"


def test_yaml_rails_ingest_plurals_and_identity(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "yaml_rails.db")
    app = create_app(settings)
    payload = rails_locale_yaml()

    with TestClient(app) as client:
        project_id = _create_project(client, "YAML Rails")
        doc = _upload(client, project_id, payload, "en.yml")
        segments = _segments(client, doc["id"])

        with Session(app.state.db_manager.engine) as db:
            row = db.scalar(select(DocumentModel).where(DocumentModel.id == doc["id"]))
            stats = (row.stats_json or {}).get("yaml", {})
            assert stats["profile"] == "rails"
            assert stats["active_locales"] == ["en"]

        # Locale-qualified key paths (identity includes locale + key path).
        with Session(app.state.db_manager.engine) as db:
            paths = [
                r[0]
                for r in db.execute(
                    text(
                        "SELECT n.structural_path FROM document_nodes n "
                        "JOIN segments s ON s.node_id = n.id "
                        "WHERE s.document_id = :d ORDER BY s.ordinal"
                    ),
                    {"d": doc["id"]},
                ).all()
            ]
        assert all(p.startswith("/en/") for p in paths), paths
        assert "/en/activerecord/models/user" in paths
        assert "/en/plural_sample/one" in paths

        # Plural categories are ordinary leaves; keys never translated, values are.
        one = next(s for s in segments if s["source_text"] == "one item")
        # Placeholder-protected values render back to their literal form in source_plain.
        other = next(s for s in segments if s["source_plain"] == "%{count} items")
        assert one["ordinal"] < other["ordinal"]
        assert "<ph" in other["source_text"]

        # Identity determinism across re-ingest (same logical filename).
        sub = tmp_path / "reparse"
        sub.mkdir(exist_ok=True)
        tmp_p = sub / "en.yml"
        tmp_p.write_bytes(payload)
        fresh = parse_document_package(
            tmp_p, "en.yml", source_locale="en-US", target_locale="fa-AF", settings=settings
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


def test_yaml_multi_root_selection_and_mismatch_warnings(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "yaml_roots.db")
    app = create_app(settings)

    with TestClient(app) as client:
        project_id = _create_project(client, "YAML Roots")

        # Multi-root: only the source-matching root is extracted; others preserved.
        doc = _upload(client, project_id, rails_multi_root_yaml(), "messages.yaml")
        segments = _segments(client, doc["id"])
        texts = [s["source_text"] for s in segments]
        assert "English title" in texts and "English subtitle" in texts
        assert not any("فارسی" in t for t in texts)
        with Session(app.state.db_manager.engine) as db:
            row = db.scalar(select(DocumentModel).where(DocumentModel.id == doc["id"]))
            codes = {w["code"] for w in (row.warnings_json or [])}
            assert "yaml.other_locale_roots_ignored" in codes

        # Single mismatched root: extracted with an explicit warning.
        doc2 = _upload(client, project_id, rails_mismatched_root_yaml(), "fa.yml")
        segments2 = _segments(client, doc2["id"])
        assert any("فقط ریشه فارسی" in s["source_text"] for s in segments2)
        with Session(app.state.db_manager.engine) as db:
            row = db.scalar(select(DocumentModel).where(DocumentModel.id == doc2["id"]))
            codes = {w["code"] for w in (row.warnings_json or [])}
            assert "yaml.source_locale_mismatch" in codes


def test_yaml_noop_and_translated_roundtrip_with_comments(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "yaml_export.db")
    app = create_app(settings)
    payload = vue_i18n_yaml()
    source_sha = hashlib.sha256(payload).hexdigest()

    with TestClient(app) as client:
        project_id = _create_project(client, "YAML Export")
        doc = _upload(client, project_id, payload, "messages.yml")
        segments = _segments(client, doc["id"])

        # Zero-change export: byte-for-byte identical, comments included.
        ex = client.post(
            f"/api/v1/documents/{doc['id']}/export", json={"require_all_confirmed": False}
        )
        assert ex.status_code == 200, ex.text
        report = ex.json()
        assert report["export_format"] == "yaml"
        assert report["validation"]["byte_identical_noop"] is True
        assert report["source_sha256_verified"] == source_sha
        dl = client.get(f"/api/v1/artifacts/{report['export_artifact_id']}/download")
        assert dl.content == payload

        with Session(app.state.db_manager.engine) as db:
            delivery = db.scalar(
                select(ExportDelivery).where(ExportDelivery.document_id == doc["id"])
            )
            assert delivery is not None and delivery.export_format == "yaml"
            job = db.scalar(
                select(ProcessingJob).where(ProcessingJob.job_type == "export_document")
            )
            assert job is not None and job.state == "succeeded"

        # Translate one leaf (keeping its placeholder intact) and re-export.
        greeting = next(s for s in segments if s["source_text"].startswith("Hello"))
        res = _save(
            client,
            greeting,
            "سلام <ph1/>، شما <ph2/> پیام جدید دارید.",
            "yaml-rt-1",
        )
        assert res["segment"]["has_blocking_qa"] is False

        ex2 = client.post(
            f"/api/v1/documents/{doc['id']}/export", json={"require_all_confirmed": False}
        )
        assert ex2.status_code == 200, ex2.text
        report2 = ex2.json()
        assert report2["validation"]["byte_identical_noop"] is False
        assert report2["validation"]["skeleton_verified"] is True
        assert report2["validation"]["comments_and_styles_preserved"] is True

        dl2 = client.get(f"/api/v1/artifacts/{report2['export_artifact_id']}/download")
        out_bytes = dl2.content
        out_text = out_bytes.decode("utf-8")

        # Comments, structure and protected values survive; only the leaf changed.
        assert "# Vue i18n synthetic fixture" in out_text
        assert "سلام {name}" in out_text
        assert "{count, plural, one {# file} other {# files}}" in out_text
        assert "%{user} to the portal" in out_text
        assert "- Sunday" in out_text and "version: 2" in out_text
        assert out_bytes != payload

        # Determinism: exporting again yields identical bytes.
        ex3 = client.post(
            f"/api/v1/documents/{doc['id']}/export", json={"require_all_confirmed": False}
        )
        dl3 = client.get(f"/api/v1/artifacts/{ex3.json()['export_artifact_id']}/download")
        assert dl3.content == out_bytes

        # Re-import: identity and content round-trip.
        out_path = tmp_path / "messages_out.yml"
        out_path.write_bytes(out_bytes)
        reparsed = parse_document_package(
            out_path, "messages_out.yml", source_locale="en-US", target_locale="fa-AF", settings=settings
        )
        assert reparsed.stats["total_segments"] == len(segments)
        texts = [s.source_text for nd in reparsed.nodes for s in nd.segments]
        assert any("سلام" in t for t in texts)


def test_yaml_placeholder_mismatch_blocks_export_gate(tmp_path: Path) -> None:
    """Invalid/missing placeholders never silently pass as valid translations."""
    settings = _settings(tmp_path, "yaml_qa.db")
    app = create_app(settings)

    with TestClient(app) as client:
        project_id = _create_project(client, "YAML QA")
        doc = _upload(client, project_id, vue_i18n_yaml(), "messages.yml")
        segments = _segments(client, doc["id"])
        greeting = next(s for s in segments if s["source_text"].startswith("Hello"))

        # Target drops {name}/{count} -> placeholder mismatch stored as blocking QA.
        res = _save(client, greeting, "پیام بدون متغیر.", "yaml-qa-1")
        assert res["segment"]["has_blocking_qa"] is True
        findings = res["segment"]["qa_findings"]
        assert any(f["rule_id"] == "placeholder.mismatch" for f in findings)

        # Export gate refuses to ship the corrupted target.
        ex = client.post(
            f"/api/v1/documents/{doc['id']}/export", json={"require_all_confirmed": False}
        )
        assert ex.status_code == 422
        assert ex.json()["error_code"] == "EXPORT_BLOCKED_BY_QA"

        # Fixing the target clears the gate.
        segments = _segments(client, doc["id"])
        greeting = next(s for s in segments if s["source_text"].startswith("Hello"))
        res = _save(client, greeting, "پیام با <ph1/> و <ph2/> متغیر.", "yaml-qa-2")
        assert res["segment"]["has_blocking_qa"] is False
        ex2 = client.post(
            f"/api/v1/documents/{doc['id']}/export", json={"require_all_confirmed": False}
        )
        assert ex2.status_code == 200, ex2.text


def test_yaml_crlf_and_format_regression(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "yaml_crlf.db")

    # CRLF source parses and no-op export preserves CRLF byte-for-byte.
    tmp_crlf = tmp_path / "crlf.yml"
    tmp_crlf.write_bytes(crlf_yaml())
    parsed = parse_document_package(
        tmp_crlf, "crlf.yml", source_locale="en-US", target_locale="fa-AF", settings=settings
    )
    assert parsed.stats["yaml"]["had_crlf"] is True
    assert parsed.stats["total_segments"] > 0

    from app.filters.base import NodeExportInput
    from app.filters.registry import reconstruct_document_package

    inputs = [
        NodeExportInput(
            node_id=f"n{i}",
            part_name=nd.part_name,
            structural_path=nd.structural_path,
            locator_json=nd.locator_json,
            segments=[
                (s.ordinal_in_node, 0, s.source_text, "") for s in nd.segments
            ],
        )
        for i, nd in enumerate(parsed.nodes)
    ]
    summary = reconstruct_document_package(
        tmp_crlf,
        inputs,
        detected_format="yaml",
        filename="crlf.yml",
        target_locale="fa-AF",
        settings=settings,
    )
    assert summary.output_bytes == tmp_crlf.read_bytes()

    # Enabling YAML did not regress the existing format registry.
    from app.filters.detector import EXTENSION_TO_FORMAT, SUPPORTED_DOCUMENT_FORMATS

    assert set(SUPPORTED_DOCUMENT_FORMATS) == {
        "docx",
        "xlsx",
        "pptx",
        "html",
        "xml",
        "md",
        "json",
        "pdf",
        "idml",
        "xliff",
        "yaml",
        "po",
        "pot",
        "resx",
        "android_resources",
        "apple_strings",
        "apple_stringsdict",
        "xcstrings",
        "sdlxliff",
        "mqxliff",
        "mxliff",
        "txlf",
        "xliff2",
        "xliff21",
        "xliff22",
    }
    assert EXTENSION_TO_FORMAT[".yml"] == "yaml"
    assert EXTENSION_TO_FORMAT[".yaml"] == "yaml"
    for ext in (".docx", ".xlsx", ".pptx", ".html", ".xml", ".md", ".json", ".pdf", ".idml", ".xlf"):
        assert ext in EXTENSION_TO_FORMAT


def _source_file(tmp_path: Path, name: str, payload: bytes) -> Path:
    path = tmp_path / name
    path.write_bytes(payload)
    return path


def _export_inputs(parsed, translations: dict[str, str]) -> list[NodeExportInput]:
    """Build exporter inputs; `translations` maps structural_path -> target text.

    Segment revision numbers > 0 mark a translated target, mirroring how the
    document service hands approved targets to the exporters.
    """
    inputs: list[NodeExportInput] = []
    for idx, node in enumerate(parsed.nodes):
        target = translations.get(node.structural_path, "")
        inputs.append(
            NodeExportInput(
                node_id=f"n{idx}",
                part_name=node.part_name,
                structural_path=node.structural_path,
                locator_json=node.locator_json,
                segments=[
                    (
                        seg.ordinal_in_node,
                        1 if target else 0,
                        seg.source_text,
                        target,
                    )
                    for seg in node.segments
                ],
            )
        )
    return inputs


def _export(
    tmp_path: Path,
    name: str,
    payload: bytes,
    translations: dict[str, str],
    settings: Settings,
):
    src = _source_file(tmp_path, name, payload)
    parsed = parse_document_package(
        src, name, source_locale="en-US", target_locale="fa-AF", settings=settings
    )
    summary = reconstruct_document_package(
        src,
        _export_inputs(parsed, translations),
        detected_format="yaml",
        filename=name,
        target_locale="fa-AF",
        settings=settings,
    )
    return parsed, summary


def _reload(data_bytes: bytes, name: str, settings: Settings):
    return load_yaml_document(data_bytes.decode("utf-8"), name, settings).data


def test_yaml_shared_alias_paths_translate_independently(tmp_path: Path) -> None:
    """One translated alias path must never overwrite its sibling alias path."""
    settings = _settings(tmp_path, "yaml_alias.db")
    payload = shared_alias_yaml()

    parsed, summary = _export(
        tmp_path,
        "shared.yml",
        payload,
        {"/en-US/aliased_block/greeting": "سلام"},
        settings,
    )
    values = _reload(summary.output_bytes, "shared.yml", settings)
    assert values["aliased_block"]["greeting"] == "سلام"
    assert values["shared_block"]["greeting"] == "Hello"  # sibling alias untouched
    assert values["shared_block"]["farewell"] == "Goodbye"
    assert values["aliased_block"]["farewell"] == "Goodbye"
    assert summary.validation_report["skeleton_verified"] is True
    assert summary.validation_report["translated_values_verified"] == 1
    assert summary.validation_report["materialized_alias_paths"] == ["aliased_block"]

    # Both alias paths, two different translations: still independent.
    translations = {
        "/en-US/shared_block/greeting": "Hallo",
        "/en-US/aliased_block/greeting": "Bonjour",
    }
    _, summary2 = _export(tmp_path, "shared.yml", payload, translations, settings)
    values2 = _reload(summary2.output_bytes, "shared.yml", settings)
    assert values2["shared_block"]["greeting"] == "Hallo"
    assert values2["aliased_block"]["greeting"] == "Bonjour"
    assert values2["shared_block"]["farewell"] == "Goodbye"
    assert values2["aliased_block"]["farewell"] == "Goodbye"
    # Only the first translated path needs a private copy: afterwards it is the sole
    # receiver of the original node, so the second path writes through the original
    # (fewer materializations than detaching both). Either way the values stay apart.
    assert summary2.validation_report["materialized_alias_paths"] == ["shared_block"]
    assert summary2.validation_report["severed_alias_paths"] == ["aliased_block"]

    # Determinism: the same document + translations export identical bytes.
    _, summary3 = _export(tmp_path, "shared.yml", payload, translations, settings)
    assert summary3.output_bytes == summary2.output_bytes

    # Re-import: identity paths and segment count round-trip.
    out_path = _source_file(tmp_path, "shared_out.yml", summary2.output_bytes)
    reparsed = parse_document_package(
        out_path,
        "shared_out.yml",
        source_locale="en-US",
        target_locale="fa-AF",
        settings=settings,
    )
    assert {nd.structural_path for nd in reparsed.nodes} == {
        nd.structural_path for nd in parsed.nodes
    }
    assert reparsed.stats["total_segments"] == parsed.stats["total_segments"]


def test_yaml_alias_shared_across_locale_roots_is_materialized_safely(
    tmp_path: Path,
) -> None:
    """Translating an aliased source root must not alter the other locale root."""
    settings = _settings(tmp_path, "yaml_alias_roots.db")
    payload = rails_shared_alias_yaml()

    parsed, summary = _export(
        tmp_path, "shared_roots.yml", payload, {"/en/greeting": "Hallo"}, settings
    )
    assert [nd.structural_path for nd in parsed.nodes] == ["/en/greeting", "/en/farewell"]

    values = _reload(summary.output_bytes, "shared_roots.yml", settings)
    assert values["en"]["greeting"] == "Hallo"
    assert values["en"]["farewell"] == "Goodbye"
    # The aliased locale root keeps the original source values.
    assert values["fa"]["greeting"] == "Hello"
    assert values["fa"]["farewell"] == "Goodbye"

    out_text = summary.output_bytes.decode("utf-8")
    assert "# Rails fixture" in out_text  # comment preserved
    assert "*en_messages" not in out_text  # detached alias is materialized
    assert summary.validation_report["materialized_alias_paths"] == ["en"]

    out_path = _source_file(tmp_path, "shared_roots_out.yml", summary.output_bytes)
    reparsed = parse_document_package(
        out_path,
        "shared_roots_out.yml",
        source_locale="en-US",
        target_locale="fa-AF",
        settings=settings,
    )
    assert [nd.structural_path for nd in reparsed.nodes] == ["/en/greeting", "/en/farewell"]
    assert reparsed.stats["yaml"]["profile"] == "rails"


def test_yaml_untouched_alias_pair_stays_aliased(tmp_path: Path) -> None:
    """Aliases on paths that are not translated keep their anchor/alias form."""
    settings = _settings(tmp_path, "yaml_alias_keep.db")
    payload = mixed_alias_yaml()

    _, summary = _export(
        tmp_path, "mixed.yml", payload, {"/en-US/standalone": "مرا ترجمه کن"}, settings
    )
    out_text = summary.output_bytes.decode("utf-8")
    assert "&alias_block" in out_text
    assert "*alias_block" in out_text
    assert summary.validation_report["materialized_alias_paths"] == []

    values = _reload(summary.output_bytes, "mixed.yml", settings)
    assert values["standalone"] == "مرا ترجمه کن"
    assert values["alias_block"]["greeting"] == "Hello"
    assert values["alias_copy"]["greeting"] == "Hello"


def test_yaml_alias_export_fails_closed_if_detachment_is_skipped(
    tmp_path: Path, monkeypatch
) -> None:
    """Without copy-on-write detachment the silent alias overwrite is refused."""
    from app.filters.yaml_filter import exporter as yaml_exporter

    settings = _settings(tmp_path, "yaml_alias_failclosed.db")
    monkeypatch.setattr(
        yaml_exporter,
        "_detach_shared_ancestors",
        lambda root, key_path, shared_refs, materialized_paths, detached_originals=None: root,
    )

    with pytest.raises(CatDomainError) as exc:
        _export(
            tmp_path,
            "shared_failclosed.yml",
            shared_alias_yaml(),
            {"/en-US/aliased_block/greeting": "سلام"},
            settings,
        )
    assert exc.value.code == DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED
    # Pre-serialization isolation guard names the aliased mapping on the path.
    assert exc.value.diagnostics.get("reason") == "translated_path_not_isolated"
    assert exc.value.diagnostics.get("shared_key_path") == "aliased_block"


def test_yaml_translated_export_emits_real_utf8_bom_bytes(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "yaml_bom.db")
    payload = bom_yaml()

    parsed, summary = _export(
        tmp_path,
        "bom.yml",
        payload,
        {"/en-US/greeting": "سلام <ph1/>، شما <ph2/> پیام جدید دارید."},
        settings,
    )
    out = summary.output_bytes
    assert out.startswith(UTF8_BOM_BYTES)
    assert out[:3] == b"\xef\xbb\xbf"
    assert out.count(UTF8_BOM_BYTES) == 1
    # Regression guard: the BOM must never be emitted as the literal text
    # ``\xef\xbb\xbf`` (12 backslash characters) instead of the three bytes.
    assert not out.startswith(b"\\xef")
    assert out[3:].decode("utf-8").startswith("# Vue i18n synthetic fixture")
    assert "سلام".encode("utf-8") in out
    assert summary.validation_report["utf8_bom_preserved"] is True

    assert parsed.stats["yaml"]["had_bom"] is True
    out_path = _source_file(tmp_path, "bom_out.yml", out)
    reparsed = parse_document_package(
        out_path, "bom_out.yml", source_locale="en-US", target_locale="fa-AF", settings=settings
    )
    assert reparsed.stats["yaml"]["had_bom"] is True
    assert reparsed.stats["total_segments"] == parsed.stats["total_segments"]


def test_yaml_bom_and_crlf_translated_export_preserved(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "yaml_bom_crlf.db")
    payload = bom_yaml(crlf_yaml())

    parsed, summary = _export(
        tmp_path, "bom_crlf.yml", payload, {"/en-US/greeting": "سلام <ph1/> و <ph2/>"}, settings
    )
    out = summary.output_bytes
    assert out.startswith(UTF8_BOM_BYTES)
    assert out.count(UTF8_BOM_BYTES) == 1
    body = out[3:]
    assert b"\r\n" in body
    assert body.replace(b"\r\n", b"").count(b"\n") == 0  # no bare LF
    assert "سلام".encode("utf-8") in out

    out_path = _source_file(tmp_path, "bom_crlf_out.yml", out)
    reparsed = parse_document_package(
        out_path,
        "bom_crlf_out.yml",
        source_locale="en-US",
        target_locale="fa-AF",
        settings=settings,
    )
    assert reparsed.stats["yaml"]["had_crlf"] is True
    assert reparsed.stats["total_segments"] == parsed.stats["total_segments"]


def test_yaml_translated_export_without_bom_stays_bomless(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "yaml_no_bom.db")
    _, summary = _export(
        tmp_path, "plain.yml", vue_i18n_yaml(), {"/en-US/greeting": "سلام <ph1/> و <ph2/>"}, settings
    )
    assert not summary.output_bytes.startswith(UTF8_BOM_BYTES)
    assert summary.validation_report["utf8_bom_preserved"] is False


def test_yaml_bom_noop_export_is_byte_identical(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "yaml_bom_noop.db")
    for name, payload in (
        ("bom_noop.yml", bom_yaml()),
        ("bom_crlf_noop.yml", bom_yaml(crlf_yaml())),
    ):
        src = _source_file(tmp_path, name, payload)
        parsed = parse_document_package(
            src, name, source_locale="en-US", target_locale="fa-AF", settings=settings
        )
        summary = reconstruct_document_package(
            src,
            _export_inputs(parsed, {}),
            detected_format="yaml",
            filename=name,
            target_locale="fa-AF",
            settings=settings,
        )
        assert summary.validation_report["byte_identical_noop"] is True
        assert summary.output_bytes == payload
        assert summary.output_bytes.startswith(UTF8_BOM_BYTES)


def test_yaml_alias_sibling_export_is_deterministic_and_reimportable(
    tmp_path: Path,
) -> None:
    """Both alias paths under one locale root translate independently (no bleed)."""
    settings = _settings(tmp_path, "yaml_alias_sibling.db")
    payload = alias_sibling_yaml()
    translations = {
        "/en/primary/greeting": "Hallo",
        "/en/secondary/greeting": "Bonjour",
    }

    parsed, summary = _export(tmp_path, "sibling.yml", payload, translations, settings)
    values = _reload(summary.output_bytes, "sibling.yml", settings)
    assert values["en"]["primary"]["greeting"] == "Hallo"
    assert values["en"]["secondary"]["greeting"] == "Bonjour"
    assert values["en"]["primary"]["farewell"] == "Goodbye"
    assert values["en"]["secondary"]["farewell"] == "Goodbye"

    _, summary2 = _export(tmp_path, "sibling.yml", payload, translations, settings)
    assert summary2.output_bytes == summary.output_bytes

    out_path = _source_file(tmp_path, "sibling_out.yml", summary.output_bytes)
    reparsed = parse_document_package(
        out_path, "sibling_out.yml", source_locale="en-US", target_locale="fa-AF", settings=settings
    )
    assert reparsed.stats["total_segments"] == parsed.stats["total_segments"]


def test_yaml_merge_key_export_keeps_shared_source_values(tmp_path: Path) -> None:
    """Merge keys share mapping objects too: an override must not rewrite the source."""
    settings = _settings(tmp_path, "yaml_merge.db")

    _, summary = _export(
        tmp_path,
        "merge.yml",
        merge_keys_yaml(),
        {"/en-US/derived/greeting": "Hallo"},
        settings,
    )
    values = _reload(summary.output_bytes, "merge.yml", settings)
    assert values["derived"]["greeting"] == "Hallo"
    assert values["derived"]["farewell"] == "Goodbye"
    assert values["base"]["greeting"] == "Hello"  # merge source untouched
    assert summary.validation_report["skeleton_verified"] is True


def test_yaml_nested_merge_key_export_detaches_shared_mapping(tmp_path: Path) -> None:
    """A translated leaf under a merge-shared nested mapping is isolated too."""
    settings = _settings(tmp_path, "yaml_merge_nested.db")

    _, summary = _export(
        tmp_path,
        "merge_nested.yml",
        nested_merge_keys_yaml(),
        {"/en-US/derived/nested/x": "Eins"},
        settings,
    )
    values = _reload(summary.output_bytes, "merge_nested.yml", settings)
    assert values["derived"]["nested"]["x"] == "Eins"
    assert values["derived"]["y"] == "Two"
    assert values["base"]["nested"]["x"] == "One"  # merge source untouched
    assert summary.validation_report["materialized_alias_paths"] == ["derived/nested"]

    out_path = _source_file(tmp_path, "merge_nested_out.yml", summary.output_bytes)
    reparsed = parse_document_package(
        out_path,
        "merge_nested_out.yml",
        source_locale="en-US",
        target_locale="fa-AF",
        settings=settings,
    )
    assert {nd.structural_path for nd in reparsed.nodes} == {
        "/en-US/base/nested/x",
        "/en-US/derived/y",
        "/en-US/derived/nested/x",
    }


# ── Nested alias copy-on-write (path-level detachment) ────────────────────────
#
# `copy.deepcopy` preserves the *internal* alias relations of the subtree it copies,
# so detaching an outer shared mapping does not isolate a nested shared mapping on the
# same translated path. Every shared mapping along the path must be detached, with
# reference counts recalculated as the tree changes.


def test_yaml_nested_shared_alias_single_translation_isolated(tmp_path: Path) -> None:
    """Translating one nested alias path leaves its sibling and the outer branch intact."""
    settings = _settings(tmp_path, "yaml_nested_single.db")
    payload = nested_alias_yaml()

    parsed, summary = _export(
        tmp_path, "nested.yml", payload, {"/en/section/first/title": "Hallo"}, settings
    )
    assert [nd.structural_path for nd in parsed.nodes] == [
        "/en/section/first/title",
        "/en/section/second/title",
        "/en/other/first/title",
        "/en/other/second/title",
    ]

    values = _reload(summary.output_bytes, "nested.yml", settings)
    assert values["en"]["section"]["first"]["title"] == "Hallo"
    # Sibling alias path under the same (detached) outer mapping: unchanged.
    assert values["en"]["section"]["second"]["title"] == "Original"
    # Outer alias branch: unchanged.
    assert values["en"]["other"]["first"]["title"] == "Original"
    assert values["en"]["other"]["second"]["title"] == "Original"

    report = summary.validation_report
    assert report["skeleton_verified"] is True
    assert report["translated_values_verified"] == 1
    assert report["translated_paths_isolated"] is True
    # Both the outer and the inner shared mapping had to be detached.
    assert report["materialized_alias_paths"] == ["en/section", "en/section/first"]
    assert report["severed_alias_paths"] == ["en/other", "en/section/second"]

    out_text = summary.output_bytes.decode("utf-8")
    assert "# Nested alias fixture" in out_text  # comments preserved
    # The untouched outer branch keeps its anchor/alias syntax.
    assert "&shared" in out_text and "*shared" in out_text
    assert "*section" not in out_text  # the translated branch is materialized


def test_yaml_nested_shared_alias_paths_translate_independently(tmp_path: Path) -> None:
    """Two nested alias paths keep both requested translations, sibling branch intact."""
    settings = _settings(tmp_path, "yaml_nested_both.db")
    payload = nested_alias_yaml()
    translations = {
        "/en/section/first/title": "Hallo",
        "/en/section/second/title": "Bonjour",
    }

    _, summary = _export(tmp_path, "nested.yml", payload, translations, settings)
    values = _reload(summary.output_bytes, "nested.yml", settings)
    assert values["en"]["section"]["first"]["title"] == "Hallo"
    assert values["en"]["section"]["second"]["title"] == "Bonjour"
    assert values["en"]["other"]["first"]["title"] == "Original"
    assert values["en"]["other"]["second"]["title"] == "Original"
    assert summary.validation_report["translated_values_verified"] == 2
    assert summary.validation_report["translated_paths_isolated"] is True

    # Determinism + re-import of the nested output.
    _, summary2 = _export(tmp_path, "nested.yml", payload, translations, settings)
    assert summary2.output_bytes == summary.output_bytes

    out_path = _source_file(tmp_path, "nested_out.yml", summary.output_bytes)
    reparsed = parse_document_package(
        out_path, "nested_out.yml", source_locale="en-US", target_locale="fa-AF", settings=settings
    )
    assert [nd.structural_path for nd in reparsed.nodes] == [
        "/en/section/first/title",
        "/en/section/second/title",
        "/en/other/first/title",
        "/en/other/second/title",
    ]
    texts = [seg.source_text for nd in reparsed.nodes for seg in nd.segments]
    assert texts == ["Hallo", "Bonjour", "Original", "Original"]


def test_yaml_three_or_more_alias_paths_sharing_mappings(tmp_path: Path) -> None:
    """Fan-out of four alias paths: translated ones are independent, others untouched."""
    settings = _settings(tmp_path, "yaml_fanout.db")
    payload = alias_fanout_yaml()
    translations = {"/en/a/title": "A-one", "/en/c/title": "C-one"}

    parsed, summary = _export(tmp_path, "fanout.yml", payload, translations, settings)
    assert parsed.stats["yaml"]["alias_count"] == 3

    values = _reload(summary.output_bytes, "fanout.yml", settings)
    assert values["en"]["a"]["title"] == "A-one"
    assert values["en"]["c"]["title"] == "C-one"
    assert values["en"]["b"]["title"] == "Original"
    assert values["en"]["d"]["title"] == "Original"
    for path in ("a", "b", "c", "d"):
        assert values["en"][path]["note"] == "Keep me"

    report = summary.validation_report
    assert report["translated_paths_isolated"] is True
    assert report["materialized_alias_paths"] == ["en/a", "en/c"]
    assert report["severed_alias_paths"] == ["en/b", "en/d"]

    # Determinism + re-import.
    _, summary2 = _export(tmp_path, "fanout.yml", payload, translations, settings)
    assert summary2.output_bytes == summary.output_bytes
    out_path = _source_file(tmp_path, "fanout_out.yml", summary.output_bytes)
    reparsed = parse_document_package(
        out_path, "fanout_out.yml", source_locale="en-US", target_locale="fa-AF", settings=settings
    )
    assert reparsed.stats["total_segments"] == parsed.stats["total_segments"]


def test_yaml_nested_alias_fanout_inside_outer_alias(tmp_path: Path) -> None:
    """Three inner alias paths share a nested mapping inside an aliased outer mapping."""
    settings = _settings(tmp_path, "yaml_nested_fanout.db")
    payload = nested_alias_fanout_yaml()
    translations = {
        "/en/sec/two/title": "Two-one",
        "/en/sec/three/title": "Three-one",
    }

    parsed, summary = _export(tmp_path, "nested_fanout.yml", payload, translations, settings)
    values = _reload(summary.output_bytes, "nested_fanout.yml", settings)
    assert values["en"]["sec"]["two"]["title"] == "Two-one"
    assert values["en"]["sec"]["three"]["title"] == "Three-one"
    assert values["en"]["sec"]["one"]["title"] == "Original"
    assert values["en"]["sec"]["label"] == "Section"
    # The aliased copy branch is fully untouched (nested alias intact).
    assert values["en"]["copy"]["one"]["title"] == "Original"
    assert values["en"]["copy"]["two"]["title"] == "Original"
    assert values["en"]["copy"]["label"] == "Section"

    report = summary.validation_report
    assert report["translated_paths_isolated"] is True
    assert report["materialized_alias_paths"] == [
        "en/sec",
        "en/sec/two",
        "en/sec/three",
    ]
    out_text = summary.output_bytes.decode("utf-8")
    assert "*inner" in out_text  # untouched nested alias pair still aliased

    out_path = _source_file(tmp_path, "nested_fanout_out.yml", summary.output_bytes)
    reparsed = parse_document_package(
        out_path,
        "nested_fanout_out.yml",
        source_locale="en-US",
        target_locale="fa-AF",
        settings=settings,
    )
    assert reparsed.stats["total_segments"] == parsed.stats["total_segments"]


def test_yaml_nested_merge_key_translations_are_independent(tmp_path: Path) -> None:
    """Two merge-key children translate their shared nested mapping independently."""
    settings = _settings(tmp_path, "yaml_nested_merge.db")
    payload = nested_merge_derived_yaml()
    translations = {
        "/en/derived/nested/x": "D1",
        "/en/derived2/nested/x": "D2",
    }

    parsed, summary = _export(tmp_path, "nested_merge.yml", payload, translations, settings)
    assert [nd.structural_path for nd in parsed.nodes] == [
        "/en/base/nested/x",
        "/en/derived/y",
        "/en/derived/nested/x",
        "/en/derived2/z",
        "/en/derived2/nested/x",
    ]

    values = _reload(summary.output_bytes, "nested_merge.yml", settings)
    assert values["en"]["derived"]["nested"]["x"] == "D1"
    assert values["en"]["derived2"]["nested"]["x"] == "D2"
    assert values["en"]["derived"]["y"] == "Two"
    assert values["en"]["derived2"]["z"] == "Three"
    # Merge source untouched.
    assert values["en"]["base"]["nested"]["x"] == "One"
    assert summary.validation_report["translated_paths_isolated"] is True

    out_path = _source_file(tmp_path, "nested_merge_out.yml", summary.output_bytes)
    reparsed = parse_document_package(
        out_path,
        "nested_merge_out.yml",
        source_locale="en-US",
        target_locale="fa-AF",
        settings=settings,
    )
    assert reparsed.stats["total_segments"] == parsed.stats["total_segments"]


def test_yaml_merge_key_inside_alias_translates_safely(tmp_path: Path) -> None:
    """A merge-key mapping that is itself aliased detaches without touching the alias."""
    settings = _settings(tmp_path, "yaml_merge_alias.db")
    payload = merge_inside_alias_yaml()

    _, summary = _export(
        tmp_path, "merge_alias.yml", payload, {"/en/merged/nested/x": "Hallo"}, settings
    )
    values = _reload(summary.output_bytes, "merge_alias.yml", settings)
    assert values["en"]["merged"]["nested"]["x"] == "Hallo"
    assert values["en"]["merged"]["y"] == "Two"
    # Sibling alias of the materialized merge mapping keeps its original values.
    assert values["en"]["merged_alias"]["nested"]["x"] == "One"
    assert values["en"]["merged_alias"]["y"] == "Two"
    # Merge source untouched.
    assert values["en"]["src"]["nested"]["x"] == "One"

    report = summary.validation_report
    assert report["translated_paths_isolated"] is True
    assert report["materialized_alias_paths"] == ["en/merged"]
    assert report["severed_alias_paths"] == ["en/merged_alias"]


def test_yaml_mixed_outer_and_inner_aliases(tmp_path: Path) -> None:
    """Outer and inner aliases mixed on the same document stay independent."""
    settings = _settings(tmp_path, "yaml_mixed_alias.db")
    payload = mixed_nested_alias_yaml()
    translations = {
        "/en/outer/inner/title": "Inner one",
        "/en/outer/alias_inner/title": "Inner two",
    }

    parsed, summary = _export(tmp_path, "mixed_nested.yml", payload, translations, settings)
    values = _reload(summary.output_bytes, "mixed_nested.yml", settings)
    assert values["en"]["outer"]["inner"]["title"] == "Inner one"
    assert values["en"]["outer"]["alias_inner"]["title"] == "Inner two"
    assert values["en"]["outer"]["label"] == "Outer label"
    # The outer alias branch keeps the original values (and its anchor/alias pair).
    assert values["en"]["outer_alias"]["inner"]["title"] == "Original"
    assert values["en"]["outer_alias"]["alias_inner"]["title"] == "Original"
    assert values["en"]["plain"] == "Plain value"

    report = summary.validation_report
    assert report["translated_paths_isolated"] is True
    # One copy is enough for the inner mapping: after detaching `inner`, the sibling
    # `alias_inner` becomes its sole receiver, so it is written through directly.
    assert report["materialized_alias_paths"] == ["en/outer", "en/outer/inner"]
    assert report["severed_alias_paths"] == ["en/outer/alias_inner", "en/outer_alias"]
    out_text = summary.output_bytes.decode("utf-8")
    assert "# Mixed outer + inner aliases" in out_text
    # The untouched branch keeps its anchor/alias pair (anchor names are re-decided by
    # the emitter, so only the alias relationship itself is asserted).
    assert "&inner" in out_text and "*inner" in out_text
    assert "*outer" not in out_text  # the translated outer mapping is materialized

    # Determinism + re-import.
    _, summary2 = _export(tmp_path, "mixed_nested.yml", payload, translations, settings)
    assert summary2.output_bytes == summary.output_bytes
    out_path = _source_file(tmp_path, "mixed_nested_out.yml", summary.output_bytes)
    reparsed = parse_document_package(
        out_path,
        "mixed_nested_out.yml",
        source_locale="en-US",
        target_locale="fa-AF",
        settings=settings,
    )
    assert reparsed.stats["total_segments"] == parsed.stats["total_segments"]


def test_yaml_nested_alias_isolation_guard_rejects_surviving_shared_mapping(
    tmp_path: Path, monkeypatch
) -> None:
    """The pre-serialization guard fails closed if a shared mapping survives on a path.

    Reproduces the reported defect: detaching only the first shared ancestor leaves the
    nested shared mapping on the path, so the guard must refuse the export instead of
    silently overwriting `section.second.title`.
    """
    import copy as _copy

    from app.filters.yaml_filter import exporter as yaml_exporter

    settings = _settings(tmp_path, "yaml_nested_guard.db")

    def _legacy_detach_first_only(
        root, key_path, shared_refs, materialized_paths, detached_originals=None
    ):
        cur = root
        for depth, step in enumerate(key_path[:-1]):
            if not isinstance(cur, CommentedMap) or step not in cur:
                return root
            child = cur[step]
            if not isinstance(child, CommentedMap):
                return root
            if shared_refs.get(id(child), 0) > 1:
                cur[step] = _copy.deepcopy(child)
                materialized_paths.append("/".join(key_path[: depth + 1]))
                return root  # BUG under test: nested shared mappings are not checked
            cur = child
        return root

    monkeypatch.setattr(
        yaml_exporter, "_detach_shared_ancestors", _legacy_detach_first_only
    )

    with pytest.raises(CatDomainError) as exc:
        _export(
            tmp_path,
            "nested_guard.yml",
            nested_alias_yaml(),
            {"/en/section/first/title": "Hallo"},
            settings,
        )
    assert exc.value.code == DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED
    assert exc.value.diagnostics.get("reason") == "translated_path_not_isolated"
    assert exc.value.diagnostics.get("shared_key_path") == "en/section/first"
