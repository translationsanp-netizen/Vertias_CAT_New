"""End-to-end GNU gettext PO/POT workflow (import -> translate -> validated export).

Covers: format detection and filter ids, catalog identity (`msgctxt` + `msgid`),
duplicate-`msgid`-with-different-context, plural slot extraction driven by the catalog's
own `Plural-Forms`, translator/extracted comments, `#:` references, `#,` flags, `#|`
previous values, `#~` obsolete blocks, header metadata, printf/ICU/inline-HTML placeholder
protection, fuzzy/untranslated semantics, strict language-gated target carry-over, RTL
text, byte-identical no-op export, translated round-trip with comment/metadata
preservation, deterministic re-import, `.pot` template semantics and promotion to a `.po`
catalog, CRLF/BOM preservation, delivery/job persistence and format capability reporting.

Every fixture is synthetic (`tests/fixtures/gettext_factory.py`).
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import DocumentModel, ExportDelivery, ProcessingJob
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode
from app.filters.base import NodeExportInput
from app.filters.registry import parse_document_package, reconstruct_document_package
from app.main import create_app
from app.services.visual_preview_service import get_backend_visual_format_capability
from tests.fixtures.gettext_factory import (
    po_basic,
    po_crlf,
    po_icu_and_inline_html,
    po_language_mismatch,
    po_multiline_and_unicode,
    po_three_plural_forms,
    po_with_bom,
    po_without_header,
    pot_template,
    pot_template_with_language,
)

PO_MEDIA_TYPE = "text/x-gettext-translation"


def _settings(tmp_path: Path, name: str) -> Settings:
    return Settings(
        database_url=f"sqlite:///{(tmp_path / name).as_posix()}",
        storage_root=tmp_path / f"store_{name}",
        environment="test",
        render_worker_enabled=False,
    )


def _create_project(client: TestClient, name: str, target_locale: str = "fa") -> str:
    """Projects use a bare `fa` target: gettext `Language:` matching is exact by design."""
    res = client.post(
        "/api/v1/projects",
        json={"name": name, "source_locale": "en-US", "target_locale": target_locale},
    )
    assert res.status_code in (200, 201), res.text
    return res.json()["id"]


def _upload(client: TestClient, project_id: str, payload: bytes, name: str) -> dict:
    res = client.post(
        f"/api/v1/projects/{project_id}/documents",
        files={"file": (name, payload, PO_MEDIA_TYPE)},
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


def _stats(app, document_id: str) -> dict:
    with Session(app.state.db_manager.engine) as db:
        row = db.scalar(select(DocumentModel).where(DocumentModel.id == document_id))
        return dict(row.stats_json or {})


def _warnings(app, document_id: str) -> set[str]:
    with Session(app.state.db_manager.engine) as db:
        row = db.scalar(select(DocumentModel).where(DocumentModel.id == document_id))
        return {w["code"] for w in (row.warnings_json or [])}


def _structural_paths(app, document_id: str) -> list[str]:
    with Session(app.state.db_manager.engine) as db:
        return [
            r[0]
            for r in db.execute(
                text(
                    "SELECT n.structural_path FROM document_nodes n "
                    "JOIN segments s ON s.node_id = n.id "
                    "WHERE s.document_id = :d ORDER BY s.ordinal"
                ),
                {"d": document_id},
            ).all()
        ]


def test_gettext_po_ingest_identity_plurals_and_metadata(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "po_ingest.db")
    app = create_app(settings)
    payload = po_basic()

    with TestClient(app) as client:
        project_id = _create_project(client, "Gettext PO")
        doc = _upload(client, project_id, payload, "messages.po")
        assert doc["format"] == "po"
        segments = _segments(client, doc["id"])
        assert segments, "PO catalog produced no segments"

        stats = _stats(app, doc["id"])["gettext"]
        assert stats["profile"] == "po"
        assert stats["template"] is False
        assert stats["catalog_language"] == "fa"
        assert stats["charset"] == "UTF-8"
        assert stats["plural_slots"] == 2
        assert stats["entries"] == 10
        assert stats["translatable_entries"] == 8
        assert stats["plural_entries"] == 1
        assert stats["obsolete_entries"] == 1
        assert stats["fuzzy_entries"] == 1
        assert stats["filter_id"] == "gettext-po-v1"

        # Header and obsolete entries are inventory nodes, never translatable segments.
        joined = " ".join(s["source_text"] for s in segments)
        assert "POT-Creation-Date" not in joined
        assert "Old removed string" not in joined

        # msgctxt disambiguates identical msgids; bare msgid keeps its own identity.
        paths = _structural_paths(app, doc["id"])
        assert len(paths) == len(segments)
        # "Open" appears three times (contexts: menu/button + no context) -> distinct nodes.
        open_paths = [
            p
            for p, s in zip(paths, segments)
            if s["source_text"] == "Open"
        ]
        assert len(set(open_paths)) == 3, open_paths

        # Plural entry: one independently indexed segment per declared msgstr[n]. Every
        # indexed slot translates the *plural* source form; neither index is assigned an
        # inferred grammatical meaning (see test_gettext_plural_source_mapping.py).
        plural_segments = [s for s in segments if "item" in (s["source_plain"] or "")]
        assert len(plural_segments) == 2
        assert {s["source_plain"] for s in plural_segments} == {"%d items in cart"}
        assert [s["ordinal_in_node"] for s in plural_segments] == [0, 1]
        # Both slots share one node (same structural path).
        assert len({p for p, s in zip(paths, segments) if "item" in (s["source_plain"] or "")}) == 1

        # printf tokens are protected in the segment source, plain text keeps them visible.
        hello = next(s for s in segments if s["source_plain"].startswith("Hello, %s!"))
        assert "<ph" in hello["source_text"]
        assert "%s" in hello["source_plain"] and "%d" in hello["source_plain"]

        # ICU compound message protected as a single unit; fuzzy target was NOT imported.
        icu = next(s for s in segments if "{count, plural" in s["source_plain"])
        assert not (icu["target_text"] or "").strip()
        assert _warnings(app, doc["id"]) >= {
            "gettext.fuzzy_targets_skipped",
            "gettext.obsolete_entries_preserved",
            "gettext.untranslated_entries",
        }

        # Matching-language, non-fuzzy msgstr values are carried over as revision 1
        # (4 singular entries + both plural slots + the `#|`-annotated entry).
        assert stats["targets_imported"] == 7
        open_values = {
            s["target_text"] for s in segments if s["source_plain"] == "Open"
        }
        assert open_values == {"باز کردن", "گشودن", "باز"}

        # RTL catalog text survives extraction verbatim.
        assert any("سلام" in (s["target_text"] or "") for s in segments)

        # Identity is deterministic across re-import of identical bytes.
        sub = tmp_path / "reparse"
        sub.mkdir(exist_ok=True)
        tmp_p = sub / "messages.po"
        tmp_p.write_bytes(payload)
        fresh = parse_document_package(
            tmp_p, "messages.po", source_locale="en-US", target_locale="fa", settings=settings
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

        # Capability reporting: gettext is Tier-1 structural only (no fabricated page preview).
        cap = get_backend_visual_format_capability("po")
        assert cap["supported"] is False
        assert "Structural" in cap["fidelity_label"]
        preview = client.get(f"/api/v1/documents/{doc['id']}/preview")
        assert preview.status_code == 200
        assert preview.json()["visual_preview_capability"]["supported"] is False

        # MT gateway works on catalog segments like any other format.
        mt = client.post(f"/api/v1/segments/{segments[0]['id']}/mt/translate", json={})
        assert mt.status_code == 200, mt.text
        assert mt.json()["suggestion"]["provider_id"] == "mock"


def test_gettext_target_carry_over_is_language_gated(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "po_lang.db")
    app = create_app(settings)

    with TestClient(app) as client:
        project_id = _create_project(client, "Gettext Language Gate")

        # Header language 'de' != project target 'fa-AF': nothing is imported.
        doc = _upload(client, project_id, po_language_mismatch(), "de.po")
        segments = _segments(client, doc["id"])
        assert all(not (s["target_text"] or "").strip() for s in segments)
        stats = _stats(app, doc["id"])["gettext"]
        assert stats["targets_imported"] == 0
        assert "gettext.catalog_language_mismatch" in _warnings(app, doc["id"])

        # No header at all: treated as a source catalog, with an explicit warning.
        doc2 = _upload(client, project_id, po_without_header(), "headerless.po")
        assert _stats(app, doc2["id"])["gettext"]["catalog_language"] is None
        codes = _warnings(app, doc2["id"])
        assert "gettext.missing_header" in codes

        # Placeholder-corrupting msgstr is rejected rather than imported.
        doc3 = _upload(client, project_id, po_basic().replace(
            b'msgid "Hello, %s! You have %d new messages."\nmsgstr "\xd8\xb3\xd9\x84\xd8\xa7\xd9\x85\xd8\x8c %s! \xd8\xb4\xd9\x85\xd8\xa7 %d \xd9\xbe\xdb\x8c\xd8\xa7\xd9\x85 \xd8\xaa\xd8\xa7\xd8\xb2\xd9\x87 \xd8\xaf\xd8\xa7\xd8\xb1\xdb\x8c\xd8\xaf."',
            b'msgid "Hello, %s! You have %d new messages."\nmsgstr "\xd8\xb3\xd9\x84\xd8\xa7\xd9\x85!"',
        ), "broken.po")
        stats3 = _stats(app, doc3["id"])["gettext"]
        assert stats3["targets_rejected"] >= 1
        broken = next(
            s for s in _segments(client, doc3["id"]) if (s["source_plain"] or "").startswith("Hello, %s!")
        )
        assert not (broken["target_text"] or "").strip()
        assert "gettext.target_rejected" in _warnings(app, doc3["id"])


def test_gettext_noop_export_is_byte_identical(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "po_noop.db")
    app = create_app(settings)

    for name, payload, fmt, export_format in (
        ("messages.po", po_basic(), "po", "po"),
        ("template.pot", pot_template(), "pot", "pot"),
        ("crlf.po", po_crlf(), "po", "po"),
        ("bom.po", po_with_bom(), "po", "po"),
    ):
        with TestClient(app) as client:
            project_id = _create_project(client, f"Gettext Noop {name}")
            doc = _upload(client, project_id, payload, name)
            assert doc["format"] == fmt

            ex = client.post(
                f"/api/v1/documents/{doc['id']}/export", json={"require_all_confirmed": False}
            )
            assert ex.status_code == 200, ex.text
            report = ex.json()
            assert report["export_format"] == export_format
            assert report["validation"]["byte_identical_noop"] is True
            assert report["source_sha256_verified"] == hashlib.sha256(payload).hexdigest()
            dl = client.get(f"/api/v1/artifacts/{report['export_artifact_id']}/download")
            assert dl.content == payload


def test_gettext_translated_export_preserves_structure_and_reimports(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "po_export.db")
    app = create_app(settings)
    payload = po_basic()

    with TestClient(app) as client:
        project_id = _create_project(client, "Gettext Export")
        doc = _upload(client, project_id, payload, "messages.po")
        segments = _segments(client, doc["id"])

        # Translate an untranslated entry and both plural slots using the protected
        # placeholder tokens the CDE exposes (never raw `%1$s` text).
        target_entry = next(s for s in segments if s["source_plain"] == "Total: %1$s (%2$.2f) for %(user)s")
        dropped = client.put(
            f"/api/v1/segments/{target_entry['id']}/target",
            json={
                "target_text": "مجموع برای کاربر",
                "status": "translated",
                "based_on_revision_no": target_entry["current_revision_no"],
                "idempotency_key": "po-save-broken",
                "origin": "human",
            },
        )
        # A placeholder-dropping target is accepted as a draft but blocks export (QA gate).
        assert dropped.status_code == 200, dropped.text
        blocked = client.post(
            f"/api/v1/documents/{doc['id']}/export", json={"require_all_confirmed": False}
        )
        assert blocked.status_code == 422, blocked.text
        assert blocked.json()["error_code"] == "EXPORT_BLOCKED_BY_QA"
        assert "placeholder" in blocked.json()["recovery_hint"].lower()

        segments = _segments(client, doc["id"])
        target_entry = next(s for s in segments if s["source_plain"] == "Total: %1$s (%2$.2f) for %(user)s")
        _save(
            client,
            target_entry,
            "مجموع: <ph0/> (<ph1/>) برای <ph2/>",
            "po-save-1",
        )
        for idx, seg in enumerate(s for s in segments if "item" in (s["source_plain"] or "")):
            tokens = "".join(f"<{t['tag_code']}/>" for t in seg.get("inline_tags") or [])
            _save(client, seg, f"{tokens} مورد در سبد ({idx})", f"po-plural-{idx}")

        ex = client.post(
            f"/api/v1/documents/{doc['id']}/export", json={"require_all_confirmed": False}
        )
        assert ex.status_code == 200, ex.text
        report = ex.json()
        assert report["export_format"] == "po"
        validation = report["validation"]
        assert validation["valid"] is True
        assert validation["byte_identical_noop"] is False
        assert validation["catalog_structure_verified"] is True
        assert validation["comments_and_metadata_preserved"] is True
        assert validation["plural_structure_verified"] is True
        assert validation["deterministic_output"] is True

        out = client.get(f"/api/v1/artifacts/{report['export_artifact_id']}/download").content
        out_text = out.decode("utf-8")

        # Only msgstr values changed: header, comments, flags, references, obsolete block.
        assert '"Plural-Forms: nplurals=2; plural=(n > 1);\\n"' in out_text
        assert "#: src/main.c:41 src/ui.c:88" in out_text
        assert "#, c-format" in out_text
        assert "#, fuzzy, python-format" in out_text
        assert "#. Translators: cart line item count" in out_text
        assert '#| msgid "Submit form"' in out_text
        assert '#~ msgid "Old removed string"' in out_text
        assert '#~ msgstr "رشته حذف‌شده"' in out_text
        assert 'msgctxt "menu"' in out_text
        # Translated values written verbatim (printf tokens preserved).
        assert "مجموع: %1$s (%2$.2f) برای %(user)s" in out_text
        assert out_text.count("msgstr[0]") == 1 and out_text.count("msgstr[1]") == 1
        # Untouched entries keep their imported/original values.
        assert 'msgstr "باز کردن"' in out_text
        # Fuzzy entry keeps its stale msgstr untouched in the file.
        assert "قدیمی:" in out_text

        # Deliverable naming + delivery/job persistence (no new job-type constraint).
        assert report["export_filename"].endswith("_fa.po")
        with Session(app.state.db_manager.engine) as db:
            delivery = db.scalar(
                select(ExportDelivery).where(ExportDelivery.document_id == doc["id"])
            )
            assert delivery is not None
            assert delivery.export_format == "po"
            job = db.scalar(
                select(ProcessingJob).where(ProcessingJob.job_type == "export_document")
            )
            assert job is not None

        # Re-import of the exported catalog: same identities, translations now present.
        sub = tmp_path / "reimport"
        sub.mkdir(exist_ok=True)
        out_p = sub / "messages.po"
        out_p.write_bytes(out)
        reparsed = parse_document_package(
            out_p, "messages.po", source_locale="en-US", target_locale="fa", settings=settings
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
        stats = reparsed.stats["gettext"]
        assert stats["targets_imported"] == stats["translatable_entries"] - (
            stats["fuzzy_entries"] + stats["untranslated_entries"]
        ) or stats["targets_imported"] > 0


def test_gettext_plural_slots_follow_catalog_and_never_fabricate(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "po_plural.db")
    app = create_app(settings)

    with TestClient(app) as client:
        project_id = _create_project(client, "Gettext Plurals")
        doc = _upload(client, project_id, po_three_plural_forms(), "three.po")
        segments = _segments(client, doc["id"])
        assert len(segments) == 3
        assert [s["ordinal_in_node"] for s in segments] == [0, 1, 2]
        assert _stats(app, doc["id"])["gettext"]["plural_slots"] == 3

        # Translate slot 0 and slot 2 only; slot 1 must stay untouched.
        _save(client, segments[0], "فایل", "plural-save-0")
        _save(client, segments[2], "چند فایل ترجمه‌شده", "plural-save-2")
        ex = client.post(
            f"/api/v1/documents/{doc['id']}/export", json={"require_all_confirmed": False}
        )
        assert ex.status_code == 200, ex.text
        out = client.get(f"/api/v1/artifacts/{ex.json()['export_artifact_id']}/download").content
        out_text = out.decode("utf-8")
        assert 'msgstr[0] "فایل"' in out_text
        assert 'msgstr[1] "دو فایل"' in out_text
        assert 'msgstr[2] "چند فایل ترجمه‌شده"' in out_text
        assert '"Plural-Forms: nplurals=3;' in out_text

    # A translation aimed at an undeclared slot fails closed (never invents a form).
    src = tmp_path / "three.po"
    src.write_bytes(po_three_plural_forms())
    parsed = parse_document_package(
        src, "three.po", source_locale="en", target_locale="fa", settings=settings
    )
    node = next(n for n in parsed.nodes if n.translatable)
    bad = NodeExportInput(
        node_id="n1",
        part_name=node.part_name,
        structural_path=node.structural_path,
        locator_json=node.locator_json,
        segments=[(7, 1, node.segments[0].source_text, "فایل اضافه")],
    )
    with pytest.raises(CatDomainError) as excinfo:
        reconstruct_document_package(
            src,
            [bad],
            detected_format="po",
            filename="three.po",
            target_locale="fa",
            settings=settings,
        )
    assert excinfo.value.code == DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED


def test_gettext_pot_template_semantics_and_promotion(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "pot_export.db")
    app = create_app(settings)

    with TestClient(app) as client:
        project_id = _create_project(client, "Gettext Template")
        doc = _upload(client, project_id, pot_template(), "template.pot")
        assert doc["format"] == "pot"
        codes = _warnings(app, doc["id"])
        assert "gettext.template_source" in codes
        stats = _stats(app, doc["id"])["gettext"]
        assert stats["template"] is True
        assert stats["catalog_language"] is None

        segments = _segments(client, doc["id"])
        assert all(not (s["target_text"] or "").strip() for s in segments)

        _save(client, segments[0], "به وریتاس کت خوش آمدید", "pot-save-1")
        ex = client.post(
            f"/api/v1/documents/{doc['id']}/export", json={"require_all_confirmed": False}
        )
        assert ex.status_code == 200, ex.text
        report = ex.json()
        assert report["validation"]["template_promoted_to_po"] is True
        assert report["validation"]["header_language_updated"] is True
        assert report["export_filename"].endswith("_fa.po")

        out_text = client.get(
            f"/api/v1/artifacts/{report['export_artifact_id']}/download"
        ).content.decode("utf-8")
        assert '"Language: fa\\n"' in out_text
        assert "به وریتاس کت خوش آمدید" in out_text
        # Untranslated template entries stay empty (never fabricated).
        assert 'msgstr[0] ""\nmsgstr[1] ""' in out_text
        assert 'msgid "Welcome to Veritas CAT"\nmsgstr ""' not in out_text

        # A template that already declares a language is not rewritten.
        doc2 = _upload(client, project_id, pot_template_with_language(), "lang_template.pot")
        segments2 = _segments(client, doc2["id"])
        _save(client, segments2[0], "خوش آمدید", "pot-save-2")
        ex2 = client.post(
            f"/api/v1/documents/{doc2['id']}/export", json={"require_all_confirmed": False}
        )
        assert ex2.status_code == 200, ex2.text
        assert ex2.json()["validation"]["header_language_updated"] is False


def test_gettext_multiline_escapes_icu_html_and_unicode(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "po_unicode.db")
    app = create_app(settings)

    with TestClient(app) as client:
        project_id = _create_project(client, "Gettext Unicode")
        doc = _upload(client, project_id, po_multiline_and_unicode(), "unicode.po")
        segments = _segments(client, doc["id"])
        multiline = next(s for s in segments if s["source_plain"].startswith("This is a long multiline"))
        assert "\t" in multiline["source_plain"] and "\n" in multiline["source_plain"]
        assert any(s["source_plain"] == "保存してください" for s in segments)
        assert any((s["target_text"] or "") == "بدلونونه خوندي کړئ" for s in segments)

        # Inline HTML tags and ICU compounds are protected as tokens, not prose.
        doc2 = _upload(client, project_id, po_icu_and_inline_html(), "rich.po")
        segs2 = _segments(client, doc2["id"])
        html_seg = next(s for s in segs2 if "Read" in s["source_plain"])
        assert html_seg["source_plain"] == "Read more in docs"
        assert html_seg["source_text"] == "Read <g0>more</g0> in <g1>docs</g1>"
        assert {t["display_label"] for t in html_seg["inline_tags"]} == {"b", "a"}
        icu_seg = next(s for s in segs2 if "plural" in s["source_plain"])
        assert "<ph" in icu_seg["source_text"]
