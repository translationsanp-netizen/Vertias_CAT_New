"""End-to-end XLIFF 1.2 interchange workflow: ingest → edit → export → re-import.

Covers deterministic segment identity, inline-code round-trips, pre-translated
target carry-over (origin='import'), protected units, RTL (Dari/Pashto/Arabic),
zero-change byte-identical export, translated skeleton export with validation,
ingest QA gating, MT integration, honest preview capability declarations, and
delivery/job persistence. All fixtures are synthetic.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from fastapi.testclient import TestClient
from lxml import etree
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import (
    DocumentModel,
    ExportDelivery,
    ProcessingJob,
    QaFinding,
    Segment,
    SegmentRevision,
)
from app.filters.registry import parse_document_package
from app.main import create_app
from app.services.visual_preview_service import get_backend_visual_format_capability
from tests.fixtures.xliff_factory import (
    XLIFF_NS,
    basic_xliff,
    prefixed_xliff,
    inline_markup_xliff,
    mismatched_target_lang_xliff,
    multifile_xliff,
    numbers_mismatch_target_xliff,
    placeholder_mismatch_target_xliff,
    protected_xliff,
    rejected_structural_target_xliff,
    rtl_xliff,
)


def _settings(tmp_path: Path, name: str = "xliff_wf.db") -> Settings:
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
        files={"file": (name, payload, "application/xliff+xml")},
    )
    assert res.status_code == 201, res.text
    return res.json()


def _segments(client: TestClient, document_id: str) -> list[dict]:
    res = client.get(f"/api/v1/documents/{document_id}/segments")
    assert res.status_code == 200, res.text
    return res.json()["items"]


def test_xliff_ingest_identity_carryover_and_capability_declarations(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "xliff_ingest.db")
    app = create_app(settings)
    payload = basic_xliff(pretranslated=True)

    with TestClient(app) as client:
        project_id = _create_project(client, "XLIFF Ingest")
        doc = _upload(client, project_id, payload, "bilingual.xlf")
        assert doc["format"] == "xliff"
        segments = _segments(client, doc["id"])
        assert len(segments) == 3

        # Deterministic ordering + identity.
        assert [s["ordinal"] for s in segments] == [1, 2, 3]
        assert segments[0]["source_text"] == "Procurement framework agreement signed in 2026."

        # Pre-translated targets imported as revision 1 with origin='import'.
        assert segments[0]["target_text"].startswith("قرارداد")
        assert segments[0]["current_revision_no"] == 1
        assert segments[0]["status"] == "translated"
        assert segments[1]["status"] == "draft"  # state="needs-translation"
        assert segments[2]["target_text"] == "" and segments[2]["status"] == "untranslated"

        with Session(app.state.db_manager.engine) as db:
            imported_revs = db.scalars(
                select(SegmentRevision).join(Segment)
                .where(Segment.document_id == doc["id"])
            ).all()
            assert imported_revs and all(r.origin == "import" for r in imported_revs)
            assert len(imported_revs) == 2  # only units that shipped targets

        # Natural-key identity: fresh parse of identical bytes yields identical keys.
        tmp_path_x = tmp_path / "reparse.xlf"
        tmp_path_x.write_bytes(payload)
        fresh = parse_document_package(
            tmp_path_x, "reparse.xlf", source_locale="en-US", target_locale="fa-AF", settings=settings
        )
        with Session(app.state.db_manager.engine) as db:
            db_keys = {
                row[0]
                for row in db.execute(
                    text("SELECT natural_key FROM segments WHERE document_id = :d"),
                    {"d": doc["id"]},
                ).all()
            }
        fresh_keys = {seg.natural_key for nd in fresh.nodes for seg in nd.segments}
        assert db_keys == fresh_keys and len(fresh_keys) == 3

        # Stats + honest preview capability (Tier-1 only).
        with Session(app.state.db_manager.engine) as db:
            doc_row = db.scalar(select(DocumentModel).where(DocumentModel.id == doc["id"]))
            assert doc_row is not None
            xliff_stats = (doc_row.stats_json or {}).get("xliff", {})
            assert xliff_stats["files"] == 1
            assert xliff_stats["trans_units"] == 3
            assert xliff_stats["targets_imported"] == 2

        cap = get_backend_visual_format_capability("xliff")
        assert cap["supported"] is False
        assert "Structural" in cap["fidelity_label"]
        preview = client.get(f"/api/v1/documents/{doc['id']}/preview")
        assert preview.status_code == 200
        assert preview.json()["visual_preview_capability"]["supported"] is False

        # MT gateway integration works on XLIFF segments (offline mock provider).
        mt = client.post(f"/api/v1/segments/{segments[2]['id']}/mt/translate", json={})
        assert mt.status_code == 200, mt.text
        assert mt.json()["suggestion"]["provider_id"] == "mock"

        # Assistance (TM/terminology/revisions) works on XLIFF segments.
        assistance = client.get(f"/api/v1/segments/{segments[0]['id']}/assistance")
        assert assistance.status_code == 200
        assert assistance.json()["revisions"][0]["origin"] == "import"


def test_xliff_inline_markup_roundtrip_and_translated_export(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "xliff_inline.db")
    app = create_app(settings)
    payload = inline_markup_xliff()

    with TestClient(app) as client:
        project_id = _create_project(client, "XLIFF Inline")
        doc = _upload(client, project_id, payload, "inline.xlf")
        segments = _segments(client, doc["id"])
        assert len(segments) == 4

        # Supported inline codes map onto the platform tag model.
        m1 = segments[0]
        assert "<g1>" in m1["source_text"] and "</g1>" in m1["source_text"]
        assert "<ph1/>" in m1["source_text"]
        assert "<x1/>" in m1["source_text"]
        # Protected placeholder text is preserved in source_plain.
        assert "{0}" in m1["source_plain"]
        # Imported target carried with origin='import' and its own inline codes.
        assert m1["target_text"].startswith("<g1>")
        assert "<ph1/>" in m1["target_text"]

        # Capability warnings persisted on the document.
        with Session(app.state.db_manager.engine) as db:
            doc_row = db.scalar(select(DocumentModel).where(DocumentModel.id == doc["id"]))
            codes = {w["code"] for w in (doc_row.warnings_json or [])}
            assert "xliff.mrk_unwrapped" in codes
            assert "xliff.ignored_unit_metadata" in codes

        # Edit one unit, export, re-import: inline structure and notes survive.
        res = client.put(
            f"/api/v1/segments/{m1['id']}/target",
            json={
                "target_text": m1["target_text"].replace("عبارت بولد", "عبارت ویرایش‌شده"),
                "status": "translated",
                "based_on_revision_no": m1["current_revision_no"],
                "idempotency_key": "xl-inline-1",
                "origin": "human",
            },
        )
        assert res.status_code == 200, res.text

        ex = client.post(
            f"/api/v1/documents/{doc['id']}/export", json={"require_all_confirmed": False}
        )
        assert ex.status_code == 200, ex.text
        report = ex.json()
        assert report["export_format"] == "xliff12"
        assert report["validation"]["trans_units_rewritten"] == 1
        assert report["validation"]["source_texts_unchanged"] is True

        dl = client.get(f"/api/v1/artifacts/{report['export_artifact_id']}/download")
        out_bytes = dl.content
        # Untouched sibling metadata (notes, untranslated units) preserved verbatim.
        assert "inline markup round-trip" in out_bytes.decode("utf-8")
        assert "Segmented by an external tool" in out_bytes.decode("utf-8")

        out_path = tmp_path / "inline_out.xlf"
        out_path.write_bytes(out_bytes)
        reparsed = parse_document_package(
            out_path, "inline_out.xlf", source_locale="en-US", target_locale="fa-AF", settings=settings
        )
        reparsed_texts = [s.source_text for nd in reparsed.nodes for s in nd.segments]
        # Source-side inline structure is identical after the round trip.
        assert reparsed_texts[0] == m1["source_text"]
        assert reparsed.stats["total_segments"] == 4
        reparsed_targets = [
            s.initial_target for nd in reparsed.nodes for s in nd.segments if s.initial_target
        ]
        assert any("عبارت ویرایش‌شده" in t for t in reparsed_targets)


def test_xliff_zero_change_export_is_byte_identical_and_deterministic(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "xliff_noop.db")
    app = create_app(settings)
    payload = basic_xliff(pretranslated=True)
    source_sha = hashlib.sha256(payload).hexdigest()

    with TestClient(app) as client:
        project_id = _create_project(client, "XLIFF No-Op")
        doc = _upload(client, project_id, payload, "noop.xlf")

        ex = client.post(
            f"/api/v1/documents/{doc['id']}/export", json={"require_all_confirmed": False}
        )
        assert ex.status_code == 200, ex.text
        report = ex.json()
        assert report["validation"]["no_op_byte_identical"] is True
        assert report["source_sha256_verified"] == source_sha
        dl = client.get(f"/api/v1/artifacts/{report['export_artifact_id']}/download")
        assert hashlib.sha256(dl.content).hexdigest() == source_sha
        assert dl.content == payload  # byte-for-byte identity

        # Determinism: exporting the same document twice yields identical bytes.
        ex2 = client.post(
            f"/api/v1/documents/{doc['id']}/export", json={"require_all_confirmed": False}
        )
        dl2 = client.get(f"/api/v1/artifacts/{ex2.json()['export_artifact_id']}/download")
        assert dl2.content == dl.content

        with Session(app.state.db_manager.engine) as db:
            delivery = db.scalar(
                select(ExportDelivery).where(ExportDelivery.document_id == doc["id"])
            )
            assert delivery is not None and delivery.export_format == "xliff12"
            jobs = db.scalars(
                select(ProcessingJob).where(ProcessingJob.job_type == "export_xliff")
            ).all()
            assert jobs and all(j.state == "succeeded" for j in jobs)


def test_xliff_protected_units_survive_translated_export(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "xliff_protected.db")
    app = create_app(settings)
    payload = protected_xliff()

    with TestClient(app) as client:
        project_id = _create_project(client, "XLIFF Protected")
        doc = _upload(client, project_id, payload, "protected.xlf")
        segments = _segments(client, doc["id"])
        # Only the visible unit is translatable; protected content never becomes a segment.
        assert len(segments) == 1
        assert segments[0]["source_text"] == "Visible translatable sentence."
        all_text = " ".join(s["source_text"] for s in segments)
        assert "Locked legal boilerplate" not in all_text
        assert "Never extract me" not in all_text

        # Edit the visible unit, export, and verify protected content stays untouched.
        res = client.put(
            f"/api/v1/segments/{segments[0]['id']}/target",
            json={
                "target_text": "جمله قابل ترجمه ویرایش شد.",
                "status": "translated",
                "based_on_revision_no": 0,
                "idempotency_key": "xl-prot-1",
                "origin": "human",
            },
        )
        assert res.status_code == 200, res.text
        ex = client.post(
            f"/api/v1/documents/{doc['id']}/export", json={"require_all_confirmed": False}
        )
        assert ex.status_code == 200, ex.text
        assert ex.json()["validation"]["protected_units_untouched"] == 2

        dl = client.get(f"/api/v1/artifacts/{ex.json()['export_artifact_id']}/download")
        out_text = dl.content.decode("utf-8")
        assert "Locked legal boilerplate clause." in out_text
        assert "Never extract me." in out_text
        assert 'translate="no"' in out_text
        assert "جمله قابل ترجمه ویرایش شد." in out_text

        # Re-import: still exactly one translatable segment, protections intact.
        out_path = tmp_path / "protected_out.xlf"
        out_path.write_bytes(dl.content)
        reparsed = parse_document_package(
            out_path, "protected_out.xlf", source_locale="en-US", target_locale="fa-AF", settings=settings
        )
        assert reparsed.stats["total_segments"] == 1
        assert reparsed.stats["xliff"]["protected_units"] == 2


def test_xliff_rtl_targets_roundtrip(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "xliff_rtl.db")
    app = create_app(settings)
    payload = rtl_xliff()

    with TestClient(app) as client:
        project_id = _create_project(client, "XLIFF RTL")
        doc = _upload(client, project_id, payload, "rtl.xlf")
        segments = _segments(client, doc["id"])

        # Dari, Pashto and Arabic targets imported verbatim (no reversal/mojibake).
        joined_targets = " ".join(s["target_text"] for s in segments)
        assert "قرارداد تدارکات کابل" in joined_targets
        assert "نوم لیست ژباړې" in joined_targets
        assert "الملخص العربي" in joined_targets

        # Translate the remaining English unit and export.
        last = segments[3]
        res = client.put(
            f"/api/v1/segments/{last['id']}/target",
            json={
                "target_text": "جمله چهارم ترجمه شد.",
                "status": "translated",
                "based_on_revision_no": 0,
                "idempotency_key": "xl-rtl-1",
                "origin": "human",
            },
        )
        assert res.status_code == 200, res.text
        ex = client.post(
            f"/api/v1/documents/{doc['id']}/export", json={"require_all_confirmed": False}
        )
        assert ex.status_code == 200, ex.text
        dl = client.get(f"/api/v1/artifacts/{ex.json()['export_artifact_id']}/download")
        out_text = dl.content.decode("utf-8")
        assert "قرارداد تدارکات کابل آماده است." in out_text
        assert "نوم لیست ژباړې ناوې امروز وکتل شي." in out_text
        assert "الملخص العربي يلي أدناه." in out_text
        assert "جمله چهارم ترجمه شد." in out_text

        out_path = tmp_path / "rtl_out.xlf"
        out_path.write_bytes(dl.content)
        reparsed = parse_document_package(
            out_path, "rtl_out.xlf", source_locale="en-US", target_locale="fa-AF", settings=settings
        )
        assert reparsed.stats["xliff"]["targets_imported"] == 4


def test_xliff_target_carryover_policies(tmp_path: Path) -> None:
    """Language mismatch, structural rejection, and QA gating of imported targets."""
    settings = _settings(tmp_path, "xliff_targets.db")
    app = create_app(settings)

    with TestClient(app) as client:
        project_id = _create_project(client, "XLIFF Target Policies")

        # 1) target-language mismatch: targets NOT imported + explicit warning.
        doc_mm = _upload(client, project_id, mismatched_target_lang_xliff(), "mismatch.xlf")
        segs_mm = _segments(client, doc_mm["id"])
        assert all(s["target_text"] == "" for s in segs_mm)
        with Session(app.state.db_manager.engine) as db:
            row = db.scalar(select(DocumentModel).where(DocumentModel.id == doc_mm["id"]))
            codes = {w["code"] for w in (row.warnings_json or [])}
            assert "xliff.target_language_mismatch_ignored" in codes

        # 2) structurally invalid target (missing inline tag): rejected + warning.
        doc_rj = _upload(client, project_id, rejected_structural_target_xliff(), "rej.xlf")
        segs_rj = _segments(client, doc_rj["id"])
        assert segs_rj[0]["target_text"] == ""
        with Session(app.state.db_manager.engine) as db:
            row = db.scalar(select(DocumentModel).where(DocumentModel.id == doc_rj["id"]))
            codes = {w["code"] for w in (row.warnings_json or [])}
            assert "xliff.target_rejected_structural" in codes

        # 3) protected-placeholder content mismatch: structurally rejected + warning
        #    (never silently normalized to the source placeholder text).
        doc_ph = _upload(client, project_id, placeholder_mismatch_target_xliff(), "phmis.xlf")
        segs_ph = _segments(client, doc_ph["id"])
        assert segs_ph[0]["target_text"] == ""
        with Session(app.state.db_manager.engine) as db:
            row = db.scalar(select(DocumentModel).where(DocumentModel.id == doc_ph["id"]))
            codes = {w["code"] for w in (row.warnings_json or [])}
            assert "xliff.target_rejected_structural" in codes

        # 4) numeric drift in an imported target: stored, flagged by ingest QA as a
        #    warning (not silently accepted, not silently dropped).
        doc_nm = _upload(client, project_id, numbers_mismatch_target_xliff(), "numbers.xlf")
        segs_nm = _segments(client, doc_nm["id"])
        assert segs_nm[0]["target_text"].startswith("امروز")
        with Session(app.state.db_manager.engine) as db:
            seg_row = db.scalar(select(Segment).where(Segment.id == segs_nm[0]["id"]))
            assert seg_row is not None
            assert seg_row.qa_warning_count >= 1
            findings = db.scalars(
                select(QaFinding).where(QaFinding.segment_id == seg_row.id)
            ).all()
            assert findings and all(f.revision_no == 1 for f in findings)
            assert any(f.rule_id == "number.mismatch" for f in findings)


def test_xliff_multifile_and_format_regression(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "xliff_multi.db")

    # Multi-file package: both files extract with stable per-file keys.
    tmp_multi = tmp_path / "multi.xlf"
    tmp_multi.write_bytes(multifile_xliff())
    parsed = parse_document_package(
        tmp_multi, "multi.xlf", source_locale="en-US", target_locale="fa-AF", settings=settings
    )
    assert parsed.stats["xliff"]["files"] == 2
    assert parsed.stats["total_segments"] == 2
    parts = {n.part_name for n in parsed.nodes}
    assert parts == {"chapter-one.docx", "chapter-two.docx"}

    # Enabling XLIFF did not regress the existing format registry.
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
    assert EXTENSION_TO_FORMAT[".xlf"] == "xliff"
    assert EXTENSION_TO_FORMAT[".xliff"] == "xliff"
    for ext in (".docx", ".xlsx", ".pptx", ".html", ".xml", ".md", ".json", ".pdf", ".idml"):
        assert ext in EXTENSION_TO_FORMAT


# ── Namespace fidelity (OASIS XLIFF 1.2) ──────────────────────────────────────

_XLIFF_STRUCTURAL_LOCALNAMES = (
    "xliff",
    "file",
    "body",
    "trans-unit",
    "source",
    "target",
    "note",
    "g",
    "ph",
    "x",
)


def _assert_no_foreign_namespace_elements(root: etree._Element) -> None:
    """Every XLIFF structural/inline element must be in the exact OASIS namespace.

    Uses expanded-QName equality (namespace + local name) over every element
    including the root — not localname-only matching — so unqualified or
    foreign-namespace elements cannot hide behind local-name equality.
    """
    cond_set = set(_XLIFF_STRUCTURAL_LOCALNAMES)
    violations: list[str] = []
    for el in root.iter():  # iter() includes the root element itself
        tag = el.tag
        if not isinstance(tag, str):
            continue
        local = tag.rsplit("}", 1)[-1] if tag.startswith("{") else tag
        if local in cond_set and tag != f"{{{XLIFF_NS}}}{local}":
            violations.append(tag)
    assert violations == [], violations


def test_populate_xliff_inline_generates_namespaced_elements() -> None:
    """Shared inline emitter creates {OASIS-NS}g / {OASIS-NS}ph / {OASIS-NS}x in memory."""
    from app.interchange.xliff import populate_xliff_inline

    container = etree.Element(f"{{{XLIFF_NS}}}target")
    container.set("state", "translated")
    populate_xliff_inline(
        container,
        "plain <ph1/> mid <g1>bold</g1> end <x1/>.",
        {"ph1": "{var}"},
    )
    tags = [el.tag for el in container.iter()]
    assert tags[0] == f"{{{XLIFF_NS}}}target"
    assert f"{{{XLIFF_NS}}}ph" in tags
    assert f"{{{XLIFF_NS}}}g" in tags
    assert f"{{{XLIFF_NS}}}x" in tags
    # No unqualified anywhere in the generated subtree.
    assert all(t.startswith("{") and t.startswith(f"{{{XLIFF_NS}}}") for t in tags), tags
    # Serialized form re-parses into the same namespace (QName round-trip).
    reparsed = etree.fromstring(etree.tostring(container))
    assert reparsed.tag == f"{{{XLIFF_NS}}}target"
    assert all(
        el.tag.startswith(f"{{{XLIFF_NS}}}") for el in reparsed.iter()
    )


def test_xliff_translated_export_namespace_fidelity(tmp_path: Path) -> None:
    """Rewritten targets + generated inline elements stay in the OASIS namespace.

    Covers both default-namespace and prefix-variant (`x:xliff`) source documents —
    the prefix variant is the case where unqualified element creation silently
    produced no-namespace output before this remediation.
    """
    settings = _settings(tmp_path, "xliff_ns.db")

    for variant, factory in (("default", inline_markup_xliff), ("prefixed", prefixed_xliff)):
        payload = factory()
        doc_name = f"ns_{variant}.xlf"
        with TestClient(app_for(settings)) as client:
            project_id = _create_project(client, f"XLIFF NS {variant}")
            doc = _upload(client, project_id, payload, doc_name)
            segments = _segments(client, doc["id"])
            # Default variant edits the inline-markup unit so the rewritten target
            # must contain namespace-correct generated <g>/<ph>/<x> elements.
            target_seg = segments[0] if variant == "default" else segments[-1]
            edited_text = (
                target_seg["target_text"].replace("bold phrase", "bold rewritten")
                if variant == "default"
                else "ترجمه پیشوند برای بررسی فضای نام."
            )
            res = client.put(
                f"/api/v1/segments/{target_seg['id']}/target",
                json={
                    "target_text": edited_text,
                    "status": "translated",
                    "based_on_revision_no": target_seg["current_revision_no"],
                    "idempotency_key": f"ns-{variant}-1",
                    "origin": "human",
                },
            )
            assert res.status_code == 200, res.text
            ex = client.post(
                f"/api/v1/documents/{doc['id']}/export",
                json={"require_all_confirmed": False},
            )
            assert ex.status_code == 200, ex.text
            dl = client.get(f"/api/v1/artifacts/{ex.json()['export_artifact_id']}/download")
            out_bytes = dl.content

        # Namespace-aware structural assertions on the raw export bytes.
        root = etree.fromstring(out_bytes)
        assert root.tag == f"{{{XLIFF_NS}}}xliff"
        _assert_no_foreign_namespace_elements(root)

        # A namespace-aware XPath resolves the full structural path (external-parser
        # compatibility: any standards-compliant XLIFF reader finds these nodes).
        ns = {"xi": XLIFF_NS}
        assert root.xpath("/xi:xliff/xi:file/xi:body/xi:trans-unit/xi:source", namespaces=ns)
        assert root.xpath("//xi:target", namespaces=ns)
        # The rewritten inline-markup target contains namespace-correct generated
        # <g>/<ph>/<x> elements (default variant edits a unit with inline codes).
        if variant == "default":
            inline = root.xpath(
                "//xi:target//xi:g | //xi:target//xi:ph | //xi:target//xi:x", namespaces=ns
            )
            assert inline, "expected namespaced inline elements in the rewritten target"
            # Byte-level proof the generated elements are NOT in a foreign/no namespace.
            foreign_inline = root.xpath(
                f'//*[local-name()="g" or local-name()="ph" or local-name()="x"]'
                f'[namespace-uri()!="{XLIFF_NS}"]'
            )
            assert foreign_inline == []

        # Re-import through the namespace-aware pipeline.
        reimport_name = f"reimport_{variant}.xlf"
        out_path = tmp_path / reimport_name
        out_path.write_bytes(out_bytes)
        reparsed = parse_document_package(
            out_path, reimport_name, source_locale="en-US", target_locale="fa-AF", settings=settings
        )
        assert reparsed.stats["total_segments"] >= 2


def test_xliff_native_export_namespace_fidelity(tmp_path: Path) -> None:
    """The audit XLIFF export (export-xliff endpoint) emits namespace-correct markup."""
    settings = _settings(tmp_path, "xliff_native_ns.db")
    app = create_app(settings)
    with TestClient(app) as client:
        project_id = _create_project(client, "XLIFF Native NS")
        doc = _upload(client, project_id, inline_markup_xliff(), "native_ns.xlf")
        # Ensure targets carry inline codes so the emitter writes g/ph/x.
        segments = _segments(client, doc["id"])
        seg = segments[0]
        assert "<g1>" in seg["target_text"]
        res = client.post(f"/api/v1/documents/{doc['id']}/export-xliff")
        assert res.status_code == 200, res.text
        dl = client.get(f"/api/v1/artifacts/{res.json()['export_artifact_id']}/download")
        out_bytes = dl.content

    root = etree.fromstring(out_bytes)
    assert root.tag == f"{{{XLIFF_NS}}}xliff"
    _assert_no_foreign_namespace_elements(root)
    ns = {"xi": XLIFF_NS}
    assert root.xpath("/xi:xliff/xi:file/xi:body/xi:trans-unit/xi:source", namespaces=ns)
    assert root.xpath("//xi:target", namespaces=ns)
    assert root.xpath("//xi:target//xi:g | //xi:target//xi:ph | //xi:target//xi:x", namespaces=ns)
    assert root.xpath("//xi:note", namespaces=ns)  # structural breadcrumb note


def app_for(settings: Settings):
    """Small helper so the namespace test can open one app per fixture variant."""
    return create_app(settings)
