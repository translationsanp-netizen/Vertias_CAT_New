"""Release 1 performance optimization verification tests across Scopes 1–8.

Verifies:
1. Upload/interchange routes run in worker threadpool without freezing the ASGI event loop.
2. Batched DOCX ingestion SQL reduction + full DOCX formatting/RTL/tag/leverage preservation.
3. Precompiled termbase matcher + batched QA execution equivalence and SQL reduction.
4. Elimination of N+1 SQL queries across dashboard, project list, project detail, my-work, reports, TMs, and termbases.
5. PostgreSQL pg_trgm '%' operator + SET LOCAL similarity_threshold and Alembic 0004 indexes.
6. Streaming R2 PUT uploads from staged disk file without loading full blobs into RAM.
7. Bounded local R2 LRU read-through cache eviction with intact SHA-256 verification.
8. Bounded /api/v1/admin/diagnostics R2 HEAD spot-checks without cold-cache GET storms.
"""

from __future__ import annotations

import asyncio
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
from pathlib import Path
import shutil
import threading
from typing import Any
from unittest.mock import MagicMock
import urllib.parse
import zipfile

from alembic import command
from alembic.config import Config
from docx import Document as PythonDocxDocument
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
import httpx
import pytest
from sqlalchemy import event, inspect, select

from app.config import Settings
from app.db.models import Project, QaFinding, Segment, SourceFileVersion, Termbase, TranslationMemory
from app.db.session import create_db_engine
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode
from app.filters.docx.sample_generator import generate_tmu_sample_docx_bytes
from app.main import create_app
from app.security.auth import ActorContext
from app.services.document_service import (
    export_document_docx,
    get_document_details,
    get_documents_details_batch,
    ingest_docx_into_project,
    override_qa_finding,
    rerun_document_qa,
    serialize_project_summaries_batch,
    serialize_project_summary,
)
from app.services.term_service import (
    add_concept_with_terms,
    build_termbase_matcher,
    recognize_terms_for_segment,
)
from app.services.tm_service import lookup_tm_matches
from app.storage.artifacts import R2ImmutableArtifactStore


class LocalMockR2Server:
    """In-memory/local HTTP server implementing S3 SigV4 PUT/GET/HEAD semantics for tests."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.objects: dict[str, bytes] = {}
        self.head_status_overrides: dict[str, int] = {}
        self.head_length_overrides: dict[str, int] = {}
        self.counts = {"PUT": 0, "GET": 0, "HEAD": 0}
        self.put_headers: list[dict[str, str]] = []
        parent = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, _fmt: str, *_args: Any) -> None:
                return

            def _key(self) -> str:
                return urllib.parse.unquote(self.path.lstrip("/"))

            def do_PUT(self) -> None:
                hdrs = {k.lower(): v for k, v in self.headers.items()}
                length = int(self.headers.get("Content-Length", "0"))
                body = self.rfile.read(length)
                expected_sha = self.headers.get("x-amz-content-sha256", "")
                actual_sha = hashlib.sha256(body).hexdigest()
                with parent._lock:
                    parent.counts["PUT"] += 1
                    parent.put_headers.append(hdrs)
                if not self.headers.get("Authorization", "").startswith("AWS4-HMAC-SHA256 "):
                    self.send_response(403)
                    self.end_headers()
                    return
                if expected_sha and expected_sha != "UNSIGNED-PAYLOAD" and expected_sha != actual_sha:
                    self.send_response(400)
                    self.end_headers()
                    return
                with parent._lock:
                    parent.objects[self._key()] = body
                self.send_response(200)
                self.send_header("ETag", f'"{actual_sha}"')
                self.end_headers()

            def do_HEAD(self) -> None:
                key = self._key()
                with parent._lock:
                    parent.counts["HEAD"] += 1
                    override_code = parent.head_status_overrides.get(key)
                    override_len = parent.head_length_overrides.get(key)
                    payload = parent.objects.get(key)
                if override_code is not None:
                    self.send_response(override_code)
                    self.end_headers()
                    return
                if payload is None:
                    self.send_response(404)
                    self.end_headers()
                    return
                self.send_response(200)
                reported_len = override_len if override_len is not None else len(payload)
                self.send_header("Content-Length", str(reported_len))
                self.end_headers()

            def do_GET(self) -> None:
                key = self._key()
                with parent._lock:
                    parent.counts["GET"] += 1
                    payload = parent.objects.get(key)
                if payload is None:
                    self.send_response(404)
                    self.end_headers()
                    self.wfile.write(b"<Error><Code>NoSuchKey</Code></Error>")
                    return
                self.send_response(200)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        host, port = self.httpd.server_address
        self.endpoint_url = f"http://{host}:{port}"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def close(self) -> None:
        self.httpd.shutdown()


def _build_rich_docx_bytes(paragraph_count: int = 120, media_bytes: int = 0) -> bytes:
    doc = PythonDocxDocument()
    section = doc.sections[0]
    section.header.paragraphs[0].text = "Institutional Governance Header — Fiscal Report 2026"
    section.footer.paragraphs[0].text = "Confidential — Page Footer Notice"

    tbl = doc.add_table(rows=2, cols=2)
    tbl.cell(0, 0).text = "Clause Reference"
    tbl.cell(0, 1).text = "Quality assurance obligation"
    tbl.cell(1, 0).text = "Section 4.2"
    tbl.cell(1, 1).text = "Financial statements must be audited by 2026-12-31."

    for idx in range(paragraph_count):
        p = doc.add_paragraph()
        r1 = p.add_run(f"Article {idx + 1}: The quality assurance committee reviewed ")
        r2 = p.add_run("financial statements")
        r2.bold = True
        r3 = p.add_run(f" totalling {1000 + idx} AFN. Follow-up verification #{idx + 1} remains mandatory.")
        if idx % 5 == 0:
            r3.italic = True

    buf = io.BytesIO()
    doc.save(buf)
    raw = buf.getvalue()
    if media_bytes <= 0:
        return raw

    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(raw), "r") as zin, zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as zout:
        for item in zin.infolist():
            payload = zin.read(item.filename)
            if item.filename == "[Content_Types].xml" and b'Extension="png"' not in payload:
                payload = payload.replace(
                    b"</Types>",
                    b'<Default Extension="png" ContentType="image/png"/></Types>',
                )
            zout.writestr(item, payload)
        zout.writestr("word/media/embedded_chart.png", b"\x89PNG\r\n\x1a\n" + (b"\x5a" * media_bytes))
    return out.getvalue()


def _count_sql(engine: Any, fn: Any) -> tuple[Any, int]:
    count = 0

    def _listener(*_args: Any) -> None:
        nonlocal count
        count += 1

    event.listen(engine, "before_cursor_execute", _listener)
    try:
        res = fn()
    finally:
        event.remove(engine, "before_cursor_execute", _listener)
    return res, count


def test_upload_and_interchange_endpoints_run_off_event_loop_and_preserve_concurrency(
    tmp_path: Path,
) -> None:
    settings = Settings(
        database_url=f"sqlite:///{(tmp_path / 'conc.db').as_posix()}",
        storage_root=tmp_path / "store",
        require_authenticated_session=True,
        allow_dev_actor_header=False,
        max_upload_bytes=512 * 1024,
    )
    app = create_app(settings)
    app.state.db_manager.initialize_for_runtime()

    target_paths = {
        "/api/v1/projects/{project_id}/documents",
        "/api/v1/tms/{tm_id}/import-tmx",
        "/api/v1/termbases/{tb_id}/import",
    }
    matched_routes = [
        r for r in app.routes if isinstance(r, APIRoute) and r.path in target_paths
    ]
    assert len(matched_routes) == 3
    for route in matched_routes:
        assert not asyncio.iscoroutinefunction(route.endpoint), (
            f"{route.path} must execute in FastAPI worker threadpool, not async event loop"
        )

    large_docx = _build_rich_docx_bytes(paragraph_count=450)

    async def _exercise_concurrent_requests() -> tuple[float, float]:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
            login = await ac.post(
                "/api/v1/auth/login",
                json={"email": "admin@tmu.local", "password": settings.default_demo_password},
            )
            assert login.status_code == 200
            headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

            proj_resp = await ac.post(
                "/api/v1/projects",
                headers=headers,
                json={"name": "Concurrent Ingest Test", "source_locale": "en-US", "target_locale": "fa-AF"},
            )
            assert proj_resp.status_code == 201
            proj = proj_resp.json()
            proj_id = proj["id"]
            tm_id = proj["primary_tm_id"]
            tb_id = proj["primary_termbase_id"]

            import time

            async def _upload() -> float:
                t0 = time.perf_counter()
                resp = await ac.post(
                    f"/api/v1/projects/{proj_id}/documents",
                    headers=headers,
                    files={
                        "file": (
                            "large.docx",
                            large_docx,
                            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                        )
                    },
                )
                assert resp.status_code == 201
                assert resp.json()["total_segments"] > 800
                return (time.perf_counter() - t0) * 1000.0

            async def _concurrent_probe() -> float:
                await asyncio.sleep(0)
                await asyncio.sleep(0)
                t0 = time.perf_counter()
                resp = await ac.get("/api/v1/health")
                assert resp.status_code == 200
                return (time.perf_counter() - t0) * 1000.0

            upload_ms, probe_ms = await asyncio.gather(_upload(), _concurrent_probe())

            # Verify TMX and glossary imports + upload size/empty guards
            tmx_xml = (
                b'<?xml version="1.0" encoding="UTF-8"?>'
                b'<tmx version="1.4"><header srclang="en-US"/><body>'
                b'<tu><tuv xml:lang="en-US"><seg>Quality assurance</seg></tuv>'
                b'<tuv xml:lang="fa-AF"><seg>\xd8\xaa\xd8\xb6\xd9\x85\xdb\x8c\xd9\x86 \xda\xa9\xdb\x8c\xd9\x81\xdb\x8c\xd8\xaa</seg></tuv></tu>'
                b"</body></tmx>"
            )
            r_tmx = await ac.post(
                f"/api/v1/tms/{tm_id}/import-tmx",
                headers=headers,
                files={"file": ("mem.tmx", tmx_xml, "application/xml")},
            )
            assert r_tmx.status_code == 200
            assert r_tmx.json()["inserted"] == 1

            csv_bytes = "source_term,target_term\nfinancial statements,صورت‌های مالی\n".encode("utf-8")
            r_csv = await ac.post(
                f"/api/v1/termbases/{tb_id}/import",
                headers=headers,
                files={"file": ("terms.csv", csv_bytes, "text/csv")},
            )
            assert r_csv.status_code == 200
            assert r_csv.json()["concepts_imported"] == 1

            # Empty and oversized guards
            r_empty = await ac.post(
                f"/api/v1/termbases/{tb_id}/import",
                headers=headers,
                files={"file": ("empty.csv", b"", "text/csv")},
            )
            assert r_empty.status_code == 400
            assert r_empty.json()["error_code"] == "UPLOAD_EMPTY_FILE"

            r_big = await ac.post(
                f"/api/v1/tms/{tm_id}/import-tmx",
                headers=headers,
                files={"file": ("big.tmx", b"x" * (settings.max_upload_bytes + 10), "application/xml")},
            )
            assert r_big.status_code == 413
            assert r_big.json()["error_code"] == "UPLOAD_TOO_LARGE"

            return upload_ms, probe_ms

    upload_ms, probe_ms = asyncio.run(_exercise_concurrent_requests())
    # Health probe must respond while the worker thread is still ingesting the large DOCX
    assert probe_ms < upload_ms * 0.5


def test_docx_ingestion_batches_sql_and_preserves_full_docx_rtl_and_tag_fidelity(
    tmp_path: Path,
) -> None:
    settings = Settings(
        database_url=f"sqlite:///{(tmp_path / 'fidelity.db').as_posix()}",
        storage_root=tmp_path / "store",
    )
    app = create_app(settings)
    dbm = app.state.db_manager
    dbm.initialize_for_runtime()
    store = app.state.artifact_store
    actor = ActorContext(
        user_id=settings.default_admin_id,
        organisation_id=settings.default_org_id,
        email="admin@tmu.local",
        display_name="Admin",
        role="admin",
        auth_method="session",
    )

    rich_docx = _build_rich_docx_bytes(paragraph_count=150, media_bytes=32 * 1024)

    with next(dbm.get_session()) as session:
        proj_dari = Project(
            organisation_id=actor.organisation_id,
            name="Dari Fidelity",
            source_locale="en-US",
            target_locale="fa-AF",
        )
        proj_pashto = Project(
            organisation_id=actor.organisation_id,
            name="Pashto Fidelity",
            source_locale="en-US",
            target_locale="ps-AF",
        )
        session.add_all([proj_dari, proj_pashto])
        session.commit()

        doc_info, sql_count = _count_sql(
            dbm.engine,
            lambda: ingest_docx_into_project(
                session,
                project_id=proj_dari.id,
                file_bytes=rich_docx,
                filename="contract_v1.docx",
                actor=actor,
                store=store,
                settings=settings,
            ),
        )
        assert doc_info["total_segments"] >= 300
        # Pre-optimization executed >620 SQL statements for 300+ segments; batched must stay <= 30
        assert sql_count <= 30

        # Translate first segment with inline bold tag preserved, then re-upload v1 -> v2 to test leverage carry-over
        first_seg = session.scalars(
            select(Segment)
            .where(Segment.document_id == doc_info["id"])
            .order_by(Segment.ordinal.asc())
        ).first()
        assert first_seg is not None

        tagged_seg = session.scalars(
            select(Segment)
            .where(Segment.document_id == doc_info["id"], Segment.tag_signature != "")
            .order_by(Segment.ordinal.asc())
        ).first()
        assert tagged_seg is not None
        assert "<g1>" in tagged_seg.source_text and "</g1>" in tagged_seg.source_text
        tagged_seg.current_revision_no = 1
        tagged_seg.current_target_text = "ماده ۱: کمیته تضمین کیفیت <g1>صورت‌های مالی</g1> را بررسی نمود."
        tagged_seg.current_target_plain = "ماده ۱: کمیته تضمین کیفیت صورت‌های مالی را بررسی نمود."
        tagged_seg.status = "confirmed"
        session.commit()

        # Re-upload v2 under same filename -> carries over confirmed translation + creates leverage SegmentRevision
        doc_v2 = ingest_docx_into_project(
            session,
            project_id=proj_dari.id,
            file_bytes=rich_docx,
            filename="contract_v1.docx",
            actor=actor,
            store=store,
            settings=settings,
        )
        assert doc_v2["version_number"] == 2
        assert doc_v2["progress"]["confirmed_segments"] == 1

        _, exported_dari, report_dari = export_document_docx(
            session,
            document_id=doc_v2["id"],
            actor=actor,
            store=store,
            settings=settings,
        )
        assert report_dari["validation"]["valid"] is True

        # Verify untouched PNG binary byte-for-byte identity and Dari RTL markers in exported OOXML
        with zipfile.ZipFile(io.BytesIO(rich_docx), "r") as z_orig, zipfile.ZipFile(
            io.BytesIO(exported_dari), "r"
        ) as z_exp:
            assert z_orig.read("word/media/embedded_chart.png") == z_exp.read("word/media/embedded_chart.png")
            doc_xml = z_exp.read("word/document.xml").decode("utf-8")
            assert "صورت‌های مالی" in doc_xml
            assert "<w:bidi" in doc_xml

        # Also verify sample DOCX (hyperlinks, footnotes, comments, tables, headers/footers) for Pashto RTL
        sample_bytes = generate_tmu_sample_docx_bytes()
        doc_ps = ingest_docx_into_project(
            session,
            project_id=proj_pashto.id,
            file_bytes=sample_bytes,
            filename="sample_ps.docx",
            actor=actor,
            store=store,
            settings=settings,
        )
        ps_first = session.scalars(
            select(Segment).where(Segment.document_id == doc_ps["id"]).order_by(Segment.ordinal.asc())
        ).first()
        assert ps_first is not None
        if not ps_first.tag_signature:
            ps_first.current_revision_no = 1
            ps_first.current_target_text = "د تدارکاتو تړون رسمي متن."
            ps_first.current_target_plain = "د تدارکاتو تړون رسمي متن."
            ps_first.status = "confirmed"
            session.commit()
        _, exported_ps, report_ps = export_document_docx(
            session,
            document_id=doc_ps["id"],
            actor=actor,
            store=store,
            settings=settings,
        )
        assert report_ps["validation"]["valid"] is True
        assert len(exported_ps) > 1000


def test_batch_qa_precompiled_termbase_matcher_equivalence_and_sql_reduction(
    tmp_path: Path,
) -> None:
    settings = Settings(
        database_url=f"sqlite:///{(tmp_path / 'qa.db').as_posix()}",
        storage_root=tmp_path / "store",
    )
    app = create_app(settings)
    dbm = app.state.db_manager
    dbm.initialize_for_runtime()
    store = app.state.artifact_store
    actor = ActorContext(
        user_id=settings.default_admin_id,
        organisation_id=settings.default_org_id,
        email="admin@tmu.local",
        display_name="Admin",
        role="admin",
        auth_method="session",
    )

    with next(dbm.get_session()) as session:
        tb = Termbase(organisation_id=actor.organisation_id, name="Enterprise QA TB")
        session.add(tb)
        session.flush()

        add_concept_with_terms(
            session,
            termbase=tb,
            domain="audit",
            terms_input=[
                {"locale": "en-US", "term_text": "quality", "status": "preferred"},
                {"locale": "fa-AF", "term_text": "کیفیت", "status": "preferred"},
            ],
        )
        add_concept_with_terms(
            session,
            termbase=tb,
            domain="audit",
            terms_input=[
                {"locale": "en-US", "term_text": "quality assurance", "status": "preferred"},
                {"locale": "fa-AF", "term_text": "تضمین کیفیت", "status": "preferred"},
                {"locale": "fa-AF", "term_text": "کنترول غلط", "status": "forbidden"},
            ],
        )
        for i in range(50):
            add_concept_with_terms(
                session,
                termbase=tb,
                domain="general",
                terms_input=[
                    {"locale": "en-US", "term_text": f"glossary_term_{i}", "status": "preferred"},
                    {"locale": "fa-AF", "term_text": f"معادل_{i}", "status": "preferred"},
                ],
            )
        proj = Project(
            organisation_id=actor.organisation_id,
            name="Batch QA Project",
            source_locale="en-US",
            target_locale="fa-AF",
            primary_termbase_id=tb.id,
        )
        session.add(proj)
        session.commit()

        matcher = build_termbase_matcher(
            session,
            termbase_id=tb.id,
            source_locale="en-US",
            target_locale="fa-AF",
        )
        sample_sentences = [
            "The quality assurance committee met with quality officers.",
            "No glossary hits exist here at all.",
            "Review glossary_term_12 and glossary_term_49 immediately.",
        ]
        for s_txt in sample_sentences:
            direct = recognize_terms_for_segment(
                session,
                termbase_id=tb.id,
                source_plain=s_txt,
                source_locale="en-US",
                target_locale="fa-AF",
            )
            compiled = matcher.recognize(s_txt)
            assert compiled == direct

        docx_bytes = _build_rich_docx_bytes(paragraph_count=110)
        doc_info = ingest_docx_into_project(
            session,
            project_id=proj.id,
            file_bytes=docx_bytes,
            filename="qa_doc.docx",
            actor=actor,
            store=store,
            settings=settings,
        )

        segs = session.scalars(
            select(Segment).where(Segment.document_id == doc_info["id"]).order_by(Segment.ordinal.asc())
        ).all()
        assert len(segs) >= 200

        # Populate translations: first segment mentioning 'quality assurance' uses forbidden term (blocking error)
        forbidden_assigned = False
        for s in segs[:200]:
            s.current_revision_no = 1
            if not forbidden_assigned and "quality assurance" in s.source_plain.lower() and not s.tag_signature:
                s.current_target_text = "این کنترول غلط است."
                s.current_target_plain = "این کنترول غلط است."
                forbidden_assigned = True
            else:
                s.current_target_text = s.source_text
                s.current_target_plain = s.source_plain
            s.status = "translated"
        assert forbidden_assigned
        session.commit()

        qa_summary, qa_sql = _count_sql(
            dbm.engine,
            lambda: rerun_document_qa(session, document_id=doc_info["id"], actor=actor),
        )
        # Pre-optimization ran >800 SQL statements for 200 segments; batched QA stays <= 25
        assert qa_sql <= 25
        assert qa_summary["blocking_segments"] >= 1
        assert qa_summary["warning_count"] >= 1

        # Override one warning finding and verify rerun_document_qa preserves the override
        warn_finding = session.scalars(
            select(QaFinding).where(
                QaFinding.document_id == doc_info["id"],
                QaFinding.severity == "warning",
                QaFinding.can_override.is_(True),
            )
        ).first()
        assert warn_finding is not None
        override_qa_finding(
            session,
            finding_id=warn_finding.id,
            reason="Approved stylistic variation for executive summary",
            actor=actor,
        )

        qa_summary_after = rerun_document_qa(session, document_id=doc_info["id"], actor=actor)
        assert qa_summary_after["warning_count"] == qa_summary["warning_count"] - 1


def test_dashboard_projects_my_work_and_reports_eliminate_n_plus_1_queries(
    tmp_path: Path,
) -> None:
    settings = Settings(
        database_url=f"sqlite:///{(tmp_path / 'nplus1.db').as_posix()}",
        storage_root=tmp_path / "store",
        require_authenticated_session=True,
        allow_dev_actor_header=False,
    )
    app = create_app(settings)
    dbm = app.state.db_manager
    dbm.initialize_for_runtime()
    store = app.state.artifact_store
    actor = ActorContext(
        user_id=settings.default_admin_id,
        organisation_id=settings.default_org_id,
        email="admin@tmu.local",
        display_name="Admin",
        role="admin",
        auth_method="session",
    )

    small_docx = _build_rich_docx_bytes(paragraph_count=8)
    with next(dbm.get_session()) as session:
        projects: list[Project] = []
        for idx in range(10):
            tm = TranslationMemory(
                organisation_id=actor.organisation_id,
                name=f"TM {idx}",
                source_locale="en-US",
                target_locale="fa-AF",
            )
            tb = Termbase(organisation_id=actor.organisation_id, name=f"TB {idx}")
            session.add_all([tm, tb])
            session.flush()
            p = Project(
                organisation_id=actor.organisation_id,
                name=f"Program {idx:02d}",
                source_locale="en-US",
                target_locale="fa-AF",
                primary_tm_id=tm.id,
                primary_termbase_id=tb.id,
                default_translator_id=settings.default_translator_id,
            )
            session.add(p)
            session.flush()
            projects.append(p)
        session.commit()

        for p in projects[:6]:
            ingest_docx_into_project(
                session,
                project_id=p.id,
                file_bytes=small_docx,
                filename=f"{p.name}.docx",
                actor=actor,
                store=store,
                settings=settings,
            )

        # Verify 1:1 payload identity between single and batch serializers
        proj_list = session.scalars(select(Project).order_by(Project.created_at.asc())).all()
        batched_proj = serialize_project_summaries_batch(session, proj_list)
        single_proj = [serialize_project_summary(session, p) for p in proj_list]
        assert batched_proj == single_proj

        sfv_list = session.scalars(select(SourceFileVersion).where(SourceFileVersion.state == "ready")).all()
        batched_docs = get_documents_details_batch(session, sfv_list, actor)
        for sfv in sfv_list:
            single_doc = get_document_details(session, sfv.id, actor)
            assert batched_docs[sfv.id] == single_doc

    with TestClient(app) as client:
        login = client.post(
            "/api/v1/auth/login",
            json={"email": "admin@tmu.local", "password": settings.default_demo_password},
        )
        assert login.status_code == 200
        hdrs = {"Authorization": f"Bearer {login.json()['access_token']}"}

        for path, max_sql in (
            ("/api/v1/projects", 10),
            ("/api/v1/dashboard", 20),
            ("/api/v1/my-work", 14),
            ("/api/v1/reports/summary", 20),
            ("/api/v1/tms", 6),
            ("/api/v1/termbases", 6),
        ):
            resp, sql_cnt = _count_sql(dbm.engine, lambda p=path: client.get(p, headers=hdrs))
            assert resp.status_code == 200, resp.text
            assert sql_cnt <= max_sql, f"{path} executed {sql_cnt} SQL queries (expected <= {max_sql})"


def test_postgresql_pg_trgm_operator_sql_and_alembic_0004_indexes(tmp_path: Path) -> None:
    backend_dir = Path(__file__).resolve().parents[2]
    db_path = tmp_path / "mig0004.db"
    db_url = f"sqlite:///{db_path.as_posix()}"
    cfg = Config(str(backend_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_dir / "migrations"))
    cfg.set_main_option("sqlalchemy.url", db_url)

    # Verify offline PostgreSQL SQL generation includes all 5 new indexes
    sql_buf = io.StringIO()
    pg_cfg = Config(str(backend_dir / "alembic.ini"))
    pg_cfg.set_main_option("script_location", str(backend_dir / "migrations"))
    pg_cfg.set_main_option("sqlalchemy.url", "postgresql+psycopg://u:p@localhost/cat")
    pg_cfg.output_buffer = sql_buf
    command.upgrade(pg_cfg, "head", sql=True)
    pg_sql = sql_buf.getvalue()

    expected_indexes = {
        "ix_qa_findings_segment_rev": "qa_findings",
        "ix_segments_doc_source_hash": "segments",
        "ix_segments_node_id": "segments",
        "ix_sfv_org_state_updated": "source_file_versions",
        "ix_audit_org_created": "audit_events",
    }
    for idx_name in expected_indexes:
        assert idx_name in pg_sql

    # Verify online upgrade -> inspect indexes -> downgrade to 0003 -> upgrade back to head
    command.upgrade(cfg, "head")
    engine = create_db_engine(db_url)
    insp = inspect(engine)
    for idx_name, tbl_name in expected_indexes.items():
        present = {ix["name"] for ix in insp.get_indexes(tbl_name)}
        assert idx_name in present, f"Missing index {idx_name} on {tbl_name}"

    command.downgrade(cfg, "0003_enterprise_workflow_and_collaboration")
    insp_down = inspect(engine)
    for idx_name, tbl_name in expected_indexes.items():
        present_down = {ix["name"] for ix in insp_down.get_indexes(tbl_name)}
        assert idx_name not in present_down

    command.upgrade(cfg, "head")
    engine.dispose()

    # Verify PostgreSQL TM fuzzy candidate query uses SET LOCAL similarity_threshold + '%' operator
    executed_sql: list[str] = []
    mock_session = MagicMock()
    mock_bind = MagicMock()
    mock_bind.dialect.name = "postgresql"
    mock_session.get_bind.return_value = mock_bind
    mock_scalars_res = MagicMock()
    mock_scalars_res.all.return_value = []
    mock_session.scalars.return_value = mock_scalars_res

    def _capture_exec(stmt: Any, *_args: Any, **_kwargs: Any) -> Any:
        executed_sql.append(str(stmt))
        res = MagicMock()
        res.fetchall.return_value = []
        return res

    mock_session.execute.side_effect = _capture_exec

    lookup_tm_matches(
        mock_session,
        tm_id="tm-123",
        source_locale="en-US",
        target_locale="fa-AF",
        source_text="The financial statements were approved.",
        source_plain="The financial statements were approved.",
    )
    assert any("SET LOCAL pg_trgm.similarity_threshold = 0.18" in s for s in executed_sql)
    assert any("source_norm % :q" in s for s in executed_sql)
    assert not any("similarity(source_norm, :q) >=" in s for s in executed_sql)


def test_r2_streaming_upload_bounded_lru_cache_eviction_and_sha256_integrity(
    tmp_path: Path,
) -> None:
    r2 = LocalMockR2Server()
    try:
        settings = Settings(
            database_url=f"sqlite:///{(tmp_path / 'r2cache.db').as_posix()}",
            storage_backend="r2",
            storage_root=tmp_path / "r2_local",
            r2_endpoint_url=r2.endpoint_url,
            r2_bucket_name="tmu-test",
            r2_access_key_id="AKIA_TEST",
            r2_secret_access_key="SECRET_TEST_KEY",
            r2_cache_max_bytes=60_000,  # 60 KB cap to test deterministic LRU eviction
        )
        app = create_app(settings)
        dbm = app.state.db_manager
        dbm.initialize_for_runtime()
        store = app.state.artifact_store
        assert isinstance(store, R2ImmutableArtifactStore)

        artifacts = []
        with next(dbm.get_session()) as session:
            for idx in range(4):
                payload = (f"artifact-{idx}-".encode("utf-8") * 2500)[:25_000]  # 25 KB each (100 KB total)
                staged = store.stage_bytes(io.BytesIO(payload), f"doc_{idx}.bin")
                art = store.promote_staged_blob(
                    session,
                    staged,
                    organisation_id=settings.default_org_id,
                    project_id=None,
                    kind="source",
                    media_type="application/octet-stream",
                )
                artifacts.append((art, payload))
            session.commit()

            # 4 * 25 KB = 100 KB uploaded, but bounded LRU cache must keep <= 60 KB (at most 2 files)
            assert r2.counts["PUT"] == 4
            assert all(h.get("content-length") == "25000" for h in r2.put_headers)
            assert store.cached_bytes() <= 60_000
            assert not (store.objects_dir / artifacts[0][0].object_key).exists()
            assert (store.objects_dir / artifacts[3][0].object_key).is_file()

            # Reading evicted artifact[0] re-fetches from R2, verifies SHA-256, and keeps cache <= 60 KB
            gets_before = r2.counts["GET"]
            verified_p0 = store.resolve_verified_path(artifacts[0][0])
            assert r2.counts["GET"] == gets_before + 1
            assert verified_p0.read_bytes() == artifacts[0][1]
            assert store.cached_bytes() <= 60_000

            # Tamper with evicted artifact[1] inside remote R2 bucket -> SHA-256 verification must reject!
            evicted_art, _ = artifacts[1]
            if (store.objects_dir / evicted_art.object_key).exists():
                (store.objects_dir / evicted_art.object_key).chmod(0o644)
                (store.objects_dir / evicted_art.object_key).unlink()
            remote_key = f"tmu-test/{store._remote_key(evicted_art.object_key)}"
            r2.objects[remote_key] = b"corrupted-remote-bytes"

            with pytest.raises(CatDomainError) as exc_info:
                store.resolve_verified_path(evicted_art)
            assert exc_info.value.code == DiagnosticErrorCode.ARTIFACT_HASH_MISMATCH
    finally:
        r2.close()


def test_admin_diagnostics_r2_cold_and_warm_cache_no_get_storm(tmp_path: Path) -> None:
    r2 = LocalMockR2Server()
    try:
        settings = Settings(
            database_url=f"sqlite:///{(tmp_path / 'diag.db').as_posix()}",
            storage_backend="r2",
            storage_root=tmp_path / "r2_diag",
            r2_endpoint_url=r2.endpoint_url,
            r2_bucket_name="tmu-diag",
            r2_access_key_id="AKIA_DIAG",
            r2_secret_access_key="SECRET_DIAG",
            require_authenticated_session=True,
            allow_dev_actor_header=False,
        )
        app = create_app(settings)
        dbm = app.state.db_manager
        dbm.initialize_for_runtime()
        store = app.state.artifact_store

        created_artifacts = []
        with next(dbm.get_session()) as session:
            for idx in range(12):
                staged = store.stage_bytes(f"payload-{idx}".encode("utf-8") * 500, f"f_{idx}.bin")
                art = store.promote_staged_blob(
                    session,
                    staged,
                    organisation_id=settings.default_org_id,
                    project_id=None,
                    kind="source",
                    media_type="application/octet-stream",
                )
                created_artifacts.append(art)
            session.commit()

        # Simulate Render Free ephemeral container restart: wipe local r2_cache directory completely
        for fpath in store.objects_dir.rglob("*"):
            if fpath.is_file():
                fpath.chmod(0o644)
        shutil.rmtree(store.objects_dir)
        store.objects_dir.mkdir(parents=True, exist_ok=True)

        with TestClient(app) as client:
            login = client.post(
                "/api/v1/auth/login",
                json={"email": "admin@tmu.local", "password": settings.default_demo_password},
            )
            assert login.status_code == 200
            hdrs = {"Authorization": f"Bearer {login.json()['access_token']}"}

            gets_before = r2.counts["GET"]
            heads_before = r2.counts["HEAD"]
            resp = client.get("/api/v1/admin/diagnostics", headers=hdrs)
            assert resp.status_code == 200
            payload = resp.json()

            # Zero R2 GET downloads, bounded (<=5) R2 HEAD spot-checks
            assert r2.counts["GET"] - gets_before == 0
            assert 1 <= (r2.counts["HEAD"] - heads_before) <= 5
            integ = payload["artifact_integrity"]
            assert integ["total_registered"] == 12
            assert integ["remote_head_ok"] == 5
            assert integ["issues"] == []

            # Delete the newest artifact from remote R2 -> HEAD spot-check detects missing object without GETs
            newest = created_artifacts[-1]
            r2.objects.pop(f"tmu-diag/{store._remote_key(newest.object_key)}", None)
            gets_before_2 = r2.counts["GET"]
            resp2 = client.get("/api/v1/admin/diagnostics", headers=hdrs)
            assert resp2.status_code == 200
            body2 = resp2.json()
            assert r2.counts["GET"] - gets_before_2 == 0
            assert body2["status"] == "attention_required"
            assert any(i["artifact_id"] == newest.id and i["error_code"] == "ARTIFACT_MISSING" for i in body2["artifact_integrity"]["issues"])
    finally:
        r2.close()


def test_admin_diagnostics_mixed_cached_corrupt_missing_remote_errors_and_single_counting(
    tmp_path: Path,
) -> None:
    """Prove exact HTTP method counts, single-counting invariants, SHA-256 cache checks, and R2 error reporting."""
    r2 = LocalMockR2Server()
    try:
        settings = Settings(
            database_url=f"sqlite:///{(tmp_path / 'diag_mixed.db').as_posix()}",
            storage_backend="r2",
            storage_root=tmp_path / "r2_diag_mixed",
            r2_endpoint_url=r2.endpoint_url,
            r2_bucket_name="tmu-diag-mixed",
            r2_access_key_id="AKIA_DIAG",
            r2_secret_access_key="SECRET_DIAG",
            require_authenticated_session=True,
            allow_dev_actor_header=False,
        )
        app = create_app(settings)
        dbm = app.state.db_manager
        dbm.initialize_for_runtime()
        store = app.state.artifact_store
        assert isinstance(store, R2ImmutableArtifactStore)

        # Create 14 artifacts ordered oldest -> newest (diagnostics samples newest -> oldest):
        # Newest 5 (idx 13..9) stay cached locally:
        #   - idx 13, 12: intact cached -> verified_sha256_ok (2)
        #   - idx 11, 10, 9: corrupted local cache bytes (same length, bad SHA-256) -> issues ARTIFACT_HASH_MISMATCH (3)
        #     CRITICAL REGRESSION: these 3 local cache failures MUST NOT consume `remote_heads_used`!
        # Next 9 (idx 8..0) are evicted from local cache:
        #   - idx 8, 7: intact remote R2 -> HEAD 200 -> remote_head_ok (2)
        #   - idx 6: missing from R2 -> HEAD 404 -> issues ARTIFACT_MISSING (1)
        #   - idx 5: size mismatch in R2 -> HEAD 200 wrong Content-Length -> issues ARTIFACT_HASH_MISMATCH (1)
        #   - idx 4: remote 503 error -> HEAD 503 -> issues INTERNAL_UNEXPECTED (1)
        #   - idx 3..0: uncached beyond max_remote_heads=5 -> skipped_uncached (not double-counted, 0 extra HEADs)
        arts = []
        with next(dbm.get_session()) as session:
            for idx in range(14):
                raw = f"diag-item-{idx:02d}-".encode("utf-8") * 200
                staged = store.stage_bytes(raw, f"item_{idx:02d}.bin")
                art = store.promote_staged_blob(
                    session,
                    staged,
                    organisation_id=settings.default_org_id,
                    project_id=None,
                    kind="source",
                    media_type="application/octet-stream",
                )
                arts.append((art, raw))
            session.commit()

        # Corrupt local cached copies for idx 11, 10, 9 (same byte length, altered content -> SHA-256 mismatch)
        for bad_idx in (11, 10, 9):
            cpath = store.objects_dir / arts[bad_idx][0].object_key
            cpath.chmod(0o644)
            orig = arts[bad_idx][1]
            cpath.write_bytes(b"X" + orig[1:])

        # Remove local cache copies for idx 8..0 so they are uncached
        for uncached_idx in range(0, 9):
            cpath = store.objects_dir / arts[uncached_idx][0].object_key
            if cpath.exists():
                cpath.chmod(0o644)
                cpath.unlink()

        # Configure R2 faults on idx 6 (missing 404), idx 5 (size mismatch), idx 4 (HTTP 503)
        rkey_6 = f"tmu-diag-mixed/{store._remote_key(arts[6][0].object_key)}"
        rkey_5 = f"tmu-diag-mixed/{store._remote_key(arts[5][0].object_key)}"
        rkey_4 = f"tmu-diag-mixed/{store._remote_key(arts[4][0].object_key)}"
        r2.objects.pop(rkey_6, None)
        r2.head_length_overrides[rkey_5] = len(arts[5][1]) + 77
        r2.head_status_overrides[rkey_4] = 503

        with TestClient(app) as client:
            login = client.post(
                "/api/v1/auth/login",
                json={"email": "admin@tmu.local", "password": settings.default_demo_password},
            )
            assert login.status_code == 200
            hdrs = {"Authorization": f"Bearer {login.json()['access_token']}"}

            gets_before = r2.counts["GET"]
            heads_before = r2.counts["HEAD"]
            executed_sql: list[str] = []

            def _sql_spy(_conn: Any, _cur: Any, stmt: str, *_rest: Any) -> None:
                executed_sql.append(stmt)

            event.listen(dbm.engine, "before_cursor_execute", _sql_spy)
            try:
                resp = client.get("/api/v1/admin/diagnostics", headers=hdrs)
            finally:
                event.remove(dbm.engine, "before_cursor_execute", _sql_spy)

            assert resp.status_code == 200
            body = resp.json()
            integ = body["artifact_integrity"]

            # (1) Zero R2 GET requests
            assert r2.counts["GET"] - gets_before == 0
            # (2) Exactly 5 R2 HEAD requests (not starved by the 3 corrupted cached files, and capped at 5!)
            assert r2.counts["HEAD"] - heads_before == 5
            # No deferred inline_blob SELECT queries triggered
            assert not any("inline_blob" in s for s in executed_sql)

            # (3) Cached SHA-256 + (4) Exact single-increment counter invariants
            assert integ["total_registered"] == 14
            assert integ["verified_sha256_ok"] == 2
            assert integ["remote_head_ok"] == 2
            assert len(integ["issues"]) == 6
            assert integ["sampled_count"] == 10  # 5 cached + 5 remote HEADs; 4 skipped uncached not counted
            assert (
                integ["sampled_count"]
                == integ["verified_sha256_ok"] + integ["remote_head_ok"] + len(integ["issues"])
            )

            # (5) Exact per-artifact error codes without duplicates
            issue_by_id = {item["artifact_id"]: item["error_code"] for item in integ["issues"]}
            assert len(issue_by_id) == len(integ["issues"])
            assert issue_by_id[arts[11][0].id] == "ARTIFACT_HASH_MISMATCH"
            assert issue_by_id[arts[10][0].id] == "ARTIFACT_HASH_MISMATCH"
            assert issue_by_id[arts[9][0].id] == "ARTIFACT_HASH_MISMATCH"
            assert issue_by_id[arts[6][0].id] == "ARTIFACT_MISSING"
            assert issue_by_id[arts[5][0].id] == "ARTIFACT_HASH_MISMATCH"
            assert issue_by_id[arts[4][0].id] == "INTERNAL_UNEXPECTED"
    finally:
        r2.close()


def test_admin_diagnostics_local_storage_sha256_corrupt_and_missing(tmp_path: Path) -> None:
    """Prove local storage diagnostics verify SHA-256, detect missing/corrupted files, and count once."""
    settings = Settings(
        database_url=f"sqlite:///{(tmp_path / 'diag_local.db').as_posix()}",
        storage_backend="local",
        storage_root=tmp_path / "local_diag_store",
        persist_artifacts_in_db=False,
        require_authenticated_session=True,
        allow_dev_actor_header=False,
    )
    app = create_app(settings)
    dbm = app.state.db_manager
    dbm.initialize_for_runtime()
    store = app.state.artifact_store

    arts = []
    with next(dbm.get_session()) as session:
        for idx in range(4):
            raw = f"local-artifact-{idx}-".encode("utf-8") * 120
            staged = store.stage_bytes(raw, f"local_{idx}.bin")
            art = store.promote_staged_blob(
                session,
                staged,
                organisation_id=settings.default_org_id,
                project_id=None,
                kind="source",
                media_type="application/octet-stream",
            )
            arts.append((art, raw))
        session.commit()

    # Keep arts[0] and arts[1] intact; corrupt arts[2]; delete arts[3]
    corrupt_path = store.objects_dir / arts[2][0].object_key
    corrupt_path.chmod(0o644)
    corrupt_path.write_bytes(b"Z" + arts[2][1][1:])

    missing_path = store.objects_dir / arts[3][0].object_key
    missing_path.chmod(0o644)
    missing_path.unlink()

    with TestClient(app) as client:
        login = client.post(
            "/api/v1/auth/login",
            json={"email": "admin@tmu.local", "password": settings.default_demo_password},
        )
        assert login.status_code == 200
        hdrs = {"Authorization": f"Bearer {login.json()['access_token']}"}

        resp = client.get("/api/v1/admin/diagnostics", headers=hdrs)
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "attention_required"
        integ = body["artifact_integrity"]
        assert integ["verification_mode"] == "local_sha256_sample"
        assert integ["total_registered"] == 4
        assert integ["sampled_count"] == 4
        assert integ["verified_sha256_ok"] == 2
        assert integ["remote_head_ok"] == 0
        issue_map = {i["artifact_id"]: i["error_code"] for i in integ["issues"]}
        assert issue_map == {
            arts[2][0].id: "ARTIFACT_HASH_MISMATCH",
            arts[3][0].id: "ARTIFACT_MISSING",
        }


def test_concurrent_r2_readers_under_aggressive_cache_eviction_and_qa_doc_override(
    tmp_path: Path,
) -> None:
    """Prove concurrent artifact downloads/pins never race with LRU eviction and doc-scope QA overrides persist."""
    r2 = LocalMockR2Server()
    try:
        settings = Settings(
            database_url=f"sqlite:///{(tmp_path / 'conc_r2.db').as_posix()}",
            storage_backend="r2",
            storage_root=tmp_path / "r2_conc_store",
            r2_endpoint_url=r2.endpoint_url,
            r2_bucket_name="tmu-conc",
            r2_access_key_id="AKIA_CONC",
            r2_secret_access_key="SECRET_CONC",
            r2_cache_max_bytes=55_000,  # Holds at most 2 x 25 KB files while 6 files are read concurrently
            require_authenticated_session=True,
            allow_dev_actor_header=False,
        )
        app = create_app(settings)
        dbm = app.state.db_manager
        dbm.initialize_for_runtime()
        store = app.state.artifact_store
        assert isinstance(store, R2ImmutableArtifactStore)

        artifacts = []
        with next(dbm.get_session()) as session:
            for idx in range(6):
                payload = (f"concurrent-blob-{idx:02d}-".encode("utf-8") * 1500)[:25_000]
                staged = store.stage_bytes(payload, f"conc_{idx}.bin")
                art = store.promote_staged_blob(
                    session,
                    staged,
                    organisation_id=settings.default_org_id,
                    project_id=None,
                    kind="source",
                    media_type="application/octet-stream",
                )
                artifacts.append((art, payload))
            session.commit()

        errors: list[Exception] = []
        barrier = threading.Barrier(12)

        def _reader_worker(worker_id: int) -> None:
            try:
                barrier.wait(timeout=10.0)
                for round_no in range(4):
                    art, expected = artifacts[(worker_id + round_no) % len(artifacts)]
                    with store.pinned_verified_path(art) as vpath:
                        data = vpath.read_bytes()
                        assert data == expected
            except Exception as exc:  # pragma: no cover
                errors.append(exc)

        threads = [threading.Thread(target=_reader_worker, args=(i,)) for i in range(12)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30.0)

        assert errors == []
        assert store.cached_bytes() <= 55_000

        # Also verify HTTP /api/v1/artifacts/{id}/download releases BackgroundTask pin and preserves bytes
        with TestClient(app) as client:
            login = client.post(
                "/api/v1/auth/login",
                json={"email": "admin@tmu.local", "password": settings.default_demo_password},
            )
            hdrs = {"Authorization": f"Bearer {login.json()['access_token']}"}
            for art, expected in artifacts:
                dl = client.get(f"/api/v1/artifacts/{art.id}/download", headers=hdrs)
                assert dl.status_code == 200
                assert dl.content == expected
            assert store.cached_bytes() <= 55_000

            # Verify document-scope QA inconsistency override persists across rerun_document_qa
            proj = client.post(
                "/api/v1/projects",
                headers=hdrs,
                json={"name": "Doc Override Persistence", "source_locale": "en-US", "target_locale": "fa-AF"},
            ).json()
            doc_buf = io.BytesIO()
            d = PythonDocxDocument()
            d.add_paragraph("Repeated clause requiring identical translation.")
            d.add_paragraph("Repeated clause requiring identical translation.")
            d.save(doc_buf)
            up = client.post(
                f"/api/v1/projects/{proj['id']}/documents",
                headers=hdrs,
                files={
                    "file": (
                        "repeat.docx",
                        doc_buf.getvalue(),
                        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    )
                },
            )
            assert up.status_code == 201
            doc_id = up.json()["id"]
            segs = client.get(f"/api/v1/documents/{doc_id}/segments", headers=hdrs).json()["items"]
            assert len(segs) == 2

            r_put0 = client.put(
                f"/api/v1/segments/{segs[0]['id']}/target",
                headers=hdrs,
                json={
                    "target_text": "ترجمه اول.",
                    "status": "draft",
                    "based_on_revision_no": 0,
                    "idempotency_key": "ovr-seg-0",
                    "propagate_repetitions": False,
                },
            )
            assert r_put0.status_code == 200
            r_put1 = client.put(
                f"/api/v1/segments/{segs[1]['id']}/target",
                headers=hdrs,
                json={
                    "target_text": "ترجمه دوم.",
                    "status": "draft",
                    "based_on_revision_no": 0,
                    "idempotency_key": "ovr-seg-1",
                    "propagate_repetitions": False,
                },
            )
            assert r_put1.status_code == 200

            actor = ActorContext(
                user_id=settings.default_admin_id,
                organisation_id=settings.default_org_id,
                email="admin@tmu.local",
                display_name="Admin",
                role="admin",
            )
            with next(dbm.get_session()) as session:
                qa1 = rerun_document_qa(session, document_id=doc_id, actor=actor)
                assert qa1["warning_count"] >= 2
                doc_finding = session.scalar(
                    select(QaFinding).where(
                        QaFinding.document_id == doc_id,
                        QaFinding.segment_id == segs[0]["id"],
                        QaFinding.rule_id == "consistency.inconsistent_target",
                    )
                )
                assert doc_finding is not None
                override_qa_finding(
                    session,
                    finding_id=doc_finding.id,
                    reason="Contextually distinct legal clause heading",
                    actor=actor,
                )
                qa2 = rerun_document_qa(session, document_id=doc_id, actor=actor)
                assert qa2["warning_count"] == qa1["warning_count"] - 1
                persisted = session.scalar(
                    select(QaFinding).where(
                        QaFinding.document_id == doc_id,
                        QaFinding.segment_id == segs[0]["id"],
                        QaFinding.rule_id == "consistency.inconsistent_target",
                    )
                )
                assert persisted is not None
                assert persisted.overridden is True
                assert persisted.override_reason == "Contextually distinct legal clause heading"
    finally:
        r2.close()
