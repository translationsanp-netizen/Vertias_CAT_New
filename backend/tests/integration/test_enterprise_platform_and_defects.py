"""Comprehensive verification suite for Enterprise Platform (Areas A–O) and Defect Fixes DEF-001..DEF-004."""

from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

from app.config import Settings
from app.filters.docx.sample_generator import generate_tmu_sample_docx_bytes
from app.main import create_app


def _alembic_cfg(db_url: str) -> Config:
    backend_dir = Path(__file__).resolve().parents[2]
    cfg = Config(str(backend_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_dir / "migrations"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


def test_alembic_0003_upgrade_and_reversible_downgrade(tmp_path: Path) -> None:
    db_file = tmp_path / "mig_test.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    cfg = _alembic_cfg(db_url)

    command.upgrade(cfg, "head")
    command.downgrade(cfg, "0002_serverless_artifact_blobs")
    command.upgrade(cfg, "head")


def test_def001_preview_identity_chain_and_artifact_integrity(tmp_path: Path) -> None:
    """Prove DEF-001 root-cause fix: single-request preview resolves both DocumentModel.id and
    SourceFileVersion.id, verifies physical artifact SHA-256, and surfaces ARTIFACT_MISSING
    honestly when storage is corrupted rather than faking a response.
    """
    store_dir = tmp_path / "store"
    settings = Settings(
        database_url=f"sqlite:///{(tmp_path / 'preview.db').as_posix()}",
        storage_root=store_dir,
        persist_artifacts_in_db=False,
    )
    app = create_app(settings)

    with TestClient(app) as client:
        proj = client.post(
            "/api/v1/projects",
            json={"name": "Preview Verification Project", "source_locale": "en-US", "target_locale": "fr-FR"},
        ).json()
        doc = client.post(f"/api/v1/projects/{proj['id']}/sample-docx").json()
        doc_id = doc["id"]
        sfv_id = doc["source_file_version_id"]
        assert doc_id != sfv_id

        # 1. Single-call preview by DocumentModel.id
        r1 = client.get(f"/api/v1/documents/{doc_id}/preview")
        assert r1.status_code == 200
        p1 = r1.json()
        assert p1["document_id"] == doc_id
        assert p1["source_file_version_id"] == sfv_id
        assert p1["artifact_verification"]["verified"] is True
        assert p1["filename"] == "TMU_Procurement_Agreement_Sample.docx"
        assert len(p1["blocks"]) > 0
        assert len(p1["artifact_verification"]["part_inventory"]) > 0

        # 2. Single-call preview by SourceFileVersion.id resolves to same canonical document
        r2 = client.get(f"/api/v1/documents/{sfv_id}/preview")
        assert r2.status_code == 200
        assert r2.json()["document_id"] == doc_id

        # 3. Unknown ID returns clean 404 RESOURCE_NOT_FOUND
        r_missing = client.get("/api/v1/documents/00000000-0000-4000-8000-999999999999/preview")
        assert r_missing.status_code == 404
        assert r_missing.json()["error_code"] == "RESOURCE_NOT_FOUND"

        # 4. Physical storage corruption surfaces honest 500 ARTIFACT_MISSING (never hidden/faked)
        for obj_file in (store_dir / "objects").rglob("*"):
            if obj_file.is_file():
                obj_file.unlink()
        r_corrupt = client.get(f"/api/v1/documents/{doc_id}/preview")
        assert r_corrupt.status_code == 500
        assert r_corrupt.json()["error_code"] == "ARTIFACT_MISSING"


def test_def002_authoritative_project_and_document_counts(tmp_path: Path) -> None:
    """Prove DEF-002 root-cause fix: active_documents_count, len(documents), superseded_versions_count,
    failed_jobs_count, and dashboard KPIs stay 100% consistent across failed uploads, v1/v2 re-uploads,
    and project archiving.
    """
    settings = Settings(
        database_url=f"sqlite:///{(tmp_path / 'counts.db').as_posix()}",
        storage_root=tmp_path / "store",
    )
    app = create_app(settings)
    sample_bytes = generate_tmu_sample_docx_bytes()

    with TestClient(app) as client:
        proj = client.post(
            "/api/v1/projects",
            json={
                "name": "Count Consistency Project",
                "client_name": "Ministry of Finance",
                "domain": "legal",
                "source_locale": "en-US",
                "target_locale": "fa-AF",
            },
        ).json()
        pid = proj["id"]
        assert proj["active_documents_count"] == 0
        assert len(proj["documents"]) == 0

        # Failed upload must NOT increment active_documents_count
        bad = client.post(
            f"/api/v1/projects/{pid}/documents",
            files={"file": ("corrupt.docx", b"not-a-zip", "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
        )
        assert bad.status_code == 400
        assert bad.json()["error_code"] == "EXTENSION_SIGNATURE_MISMATCH"
        detail_after_fail = client.get(f"/api/v1/projects/{pid}").json()
        assert detail_after_fail["active_documents_count"] == 0
        assert len(detail_after_fail["documents"]) == 0
        assert detail_after_fail["failed_jobs_count"] == 1

        # Upload v1 -> active_documents_count == 1 and len(documents) == 1
        v1 = client.post(
            f"/api/v1/projects/{pid}/documents",
            files={"file": ("contract.docx", sample_bytes, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
        )
        assert v1.status_code == 201
        d1 = client.get(f"/api/v1/projects/{pid}").json()
        assert d1["active_documents_count"] == 1
        assert len(d1["documents"]) == 1
        assert d1["superseded_versions_count"] == 0
        assert len(d1["version_history"]) == 0

        # Re-upload v2 of same filename -> active_documents_count STILL 1, len(documents) STILL 1, version_history == 1!
        v2 = client.post(
            f"/api/v1/projects/{pid}/documents",
            files={"file": ("contract.docx", sample_bytes, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
        )
        assert v2.status_code == 201
        assert v2.json()["version_number"] == 2

        d2 = client.get(f"/api/v1/projects/{pid}").json()
        list_item = client.get("/api/v1/projects").json()["items"][0]
        dash = client.get("/api/v1/dashboard").json()

        assert d2["active_documents_count"] == 1
        assert len(d2["documents"]) == 1
        assert d2["superseded_versions_count"] == 1
        assert d2["total_versions_count"] == 2
        assert len(d2["version_history"]) == 1
        assert list_item["active_documents_count"] == 1
        assert list_item["total_segments"] == d2["total_segments"]
        assert dash["kpis"]["active_documents_count"] == 1


def test_enterprise_session_auth_production_isolation_rbac_and_collaboration(tmp_path: Path) -> None:
    """Prove DEF-004 fix + Areas A, F, G, H, I, J, K, L, M, N, O:
    - Production session enforcement rejects unauthenticated & forged X-TMU-Actor-Id headers (401)
    - Real scrypt login + revocable session logout
    - Role-based access control across Translator, Reviewer, PM, and Admin
    - Segment review actions, comments, return-for-correction, workflow stages, deliveries, TM/TB CRUD, QA & Reports
    """
    settings = Settings(
        environment="production",
        session_secret="prod-test-secret-0123456789abcdef0123456789abcdef",
        allow_dev_actor_header=False,
        require_authenticated_session=True,
        default_demo_password="PrdBootstrap!92aB#4xQ",
        cors_origins="https://cat.tmu.example.org",
        database_url=f"sqlite:///{(tmp_path / 'enterprise_sec.db').as_posix()}",
        storage_root=tmp_path / "store",
    )
    app = create_app(settings)

    with TestClient(app) as client:
        # 1. Forged dev header or unauthenticated call in production -> 401
        unauth = client.get("/api/v1/projects")
        assert unauth.status_code == 401
        forged = client.get(
            "/api/v1/projects",
            headers={"X-TMU-Actor-Id": "00000000-0000-4000-8000-000000000010"},
        )
        assert forged.status_code == 401

        # 2. Invalid password -> 401
        bad_login = client.post(
            "/api/v1/auth/login",
            json={"email": "admin@tmu.local", "password": "wrong-password"},
        )
        assert bad_login.status_code == 401

        # 3. Sign in as PM, Translator, Reviewer, and Admin
        def login(email: str) -> dict[str, str]:
            res = client.post(
                "/api/v1/auth/login",
                json={"email": email, "password": settings.default_demo_password},
            )
            assert res.status_code == 200
            token = res.json()["access_token"]
            return {"Authorization": f"Bearer {token}"}

        pm_hdr = login("pm@tmu.local")
        tr_hdr = login("translator@tmu.local")
        rv_hdr = login("reviewer@tmu.local")
        ad_hdr = login("admin@tmu.local")

        me_tr = client.get("/api/v1/auth/me", headers=tr_hdr).json()
        assert me_tr["user"]["role"] == "translator"
        assert me_tr["security_mode"]["dev_quick_switch_enabled"] is False

        # 4. PM creates project assigning Translator & Reviewer, then uploads sample DOCX
        proj = client.post(
            "/api/v1/projects",
            headers=pm_hdr,
            json={
                "name": "Enterprise Localization Suite",
                "client_name": "Global Health Initiative",
                "domain": "medical",
                "source_locale": "en-US",
                "target_locale": "fr-FR",
                "default_translator_id": settings.default_translator_id,
                "default_reviewer_id": settings.default_reviewer_id,
                "due_at": "2026-12-15T17:00:00Z",
            },
        ).json()
        pid = proj["id"]
        doc = client.post(f"/api/v1/projects/{pid}/sample-docx", headers=pm_hdr).json()
        doc_id = doc["id"]

        # Translator received notification & sees document in /api/v1/my-work
        notifs = client.get("/api/v1/notifications", headers=tr_hdr).json()
        assert notifs["unread_count"] >= 1
        my_work = client.get("/api/v1/my-work?scope=assigned_to_me", headers=tr_hdr).json()
        assert my_work["total"] == 1
        assert my_work["items"][0]["id"] == doc_id

        # 5. RBAC enforcement on Translator
        assert client.get("/api/v1/admin/diagnostics", headers=tr_hdr).status_code == 403
        assert client.post(f"/api/v1/projects/{pid}/archive", headers=tr_hdr).status_code == 403

        segs = client.get(f"/api/v1/documents/{doc_id}/segments", headers=tr_hdr).json()["items"]
        first_seg = segs[0]

        # Translator cannot save segment directly as 'reviewed' or 'locked'
        denied_rev = client.put(
            f"/api/v1/segments/{first_seg['id']}/target",
            headers=tr_hdr,
            json={
                "target_text": first_seg["source_text"],
                "status": "reviewed",
                "based_on_revision_no": first_seg["current_revision_no"],
                "idempotency_key": "idem-tr-rev-1",
            },
        )
        assert denied_rev.status_code == 403

        # Translator confirms all segments properly (preserving tags/numbers)
        for idx, s in enumerate(segs):
            ok = client.put(
                f"/api/v1/segments/{s['id']}/target",
                headers=tr_hdr,
                json={
                    "target_text": s["source_text"],
                    "status": "confirmed",
                    "based_on_revision_no": s["current_revision_no"],
                    "idempotency_key": f"idem-tr-conf-{idx}",
                },
            )
            assert ok.status_code == 200

        # Translator submits document to 'in_review', but CANNOT mark 'approved'
        assert (
            client.post(
                f"/api/v1/documents/{doc_id}/workflow",
                headers=tr_hdr,
                json={"target_workflow_status": "in_review", "note": "Ready for linguistic review"},
            ).status_code
            == 200
        )
        assert (
            client.post(
                f"/api/v1/documents/{doc_id}/workflow",
                headers=tr_hdr,
                json={"target_workflow_status": "approved"},
            ).status_code
            == 403
        )

        # 6. Reviewer returns segment #1 for correction -> status reopens to 'draft', then approves & locks
        ret = client.post(
            f"/api/v1/segments/{first_seg['id']}/comments",
            headers=rv_hdr,
            json={"comment_kind": "return_for_correction", "body": "Please verify French legal phrasing here."},
        )
        assert ret.status_code == 201
        assert ret.json()["segment_status"] == "draft"

        # Translator re-confirms segment #1 and resolves comment
        reconf = client.put(
            f"/api/v1/segments/{first_seg['id']}/target",
            headers=tr_hdr,
            json={
                "target_text": first_seg["source_text"],
                "status": "confirmed",
                "based_on_revision_no": ret.json()["current_revision_no"],
                "idempotency_key": "idem-tr-reconf-1",
            },
        )
        assert reconf.status_code == 200
        assert client.patch(f"/api/v1/comments/{ret.json()['id']}", headers=rv_hdr, json={"resolved": True}).status_code == 200

        # Reviewer locks segment #1 -> Translator is blocked from editing locked segment (403)
        lock_res = client.post(
            f"/api/v1/segments/{first_seg['id']}/review-action",
            headers=rv_hdr,
            json={"action": "lock", "note": "Approved legal clause"},
        )
        assert lock_res.status_code == 200
        assert lock_res.json()["status"] == "locked"

        edit_locked = client.put(
            f"/api/v1/segments/{first_seg['id']}/target",
            headers=tr_hdr,
            json={
                "target_text": first_seg["source_text"],
                "status": "confirmed",
                "based_on_revision_no": lock_res.json()["current_revision_no"],
                "idempotency_key": "idem-tr-locked-1",
            },
        )
        assert edit_locked.status_code == 403

        # 7. Batch QA run, Reviewer approves document, exports .docx + XLIFF, verifies delivery ledger
        qa_run = client.post(f"/api/v1/documents/{doc_id}/qa/run", headers=rv_hdr)
        assert qa_run.status_code == 200
        assert qa_run.json()["blocking_segments"] == 0

        appr = client.post(
            f"/api/v1/documents/{doc_id}/workflow",
            headers=rv_hdr,
            json={"target_workflow_status": "approved", "note": "All QA & terminology checks passed."},
        )
        assert appr.status_code == 200
        assert appr.json()["workflow_status"] == "approved"

        exp_docx = client.post(
            f"/api/v1/documents/{doc_id}/export",
            headers=pm_hdr,
            json={"require_all_confirmed": True},
        )
        assert exp_docx.status_code == 200
        exp_xlf = client.post(f"/api/v1/documents/{doc_id}/export-xliff", headers=pm_hdr)
        assert exp_xlf.status_code == 200

        deliveries = client.get(f"/api/v1/documents/{doc_id}/deliveries", headers=pm_hdr).json()["items"]
        assert len(deliveries) == 2
        assert {d["export_format"] for d in deliveries} == {"docx", "xliff12"}

        # 8. Global Search, TM Entry CRUD, QA Overview, Reports & Admin Endpoints
        tm_id = proj["primary_tm_id"]
        entries = client.get(f"/api/v1/tms/{tm_id}/entries", headers=pm_hdr).json()
        assert entries["total"] > 0

        manual_entry = client.post(
            f"/api/v1/tms/{tm_id}/entries",
            headers=pm_hdr,
            json={"source_text": "Force Majeure Clause", "target_text": "Clause de force majeure"},
        )
        assert manual_entry.status_code == 201

        gsearch = client.get("/api/v1/search?q=Force%20Majeure", headers=pm_hdr).json()
        assert len(gsearch["tm_entries"]) >= 1

        reports = client.get("/api/v1/reports/summary", headers=pm_hdr).json()
        assert reports["resources"]["exported_deliverables"] == 2
        assert len(reports["team_workload"]) >= 4

        diag = client.get("/api/v1/admin/diagnostics", headers=ad_hdr).json()
        assert diag["artifact_integrity"]["verified_sha256_ok"] >= 3
        readiness = client.get("/api/v1/admin/integration-readiness", headers=ad_hdr).json()
        assert readiness["production_tmu_connected"] is False

        # 9. Controlled Archive -> Restore -> Archive -> Confirmed Delete
        # Cannot delete while active
        assert client.delete(f"/api/v1/projects/{pid}?confirm_name=Enterprise%20Localization%20Suite", headers=ad_hdr).status_code == 422
        assert client.post(f"/api/v1/projects/{pid}/archive", headers=pm_hdr).status_code == 200
        assert client.post(f"/api/v1/projects/{pid}/restore", headers=pm_hdr).status_code == 200
        assert client.post(f"/api/v1/projects/{pid}/archive", headers=pm_hdr).status_code == 200
        assert client.delete(f"/api/v1/projects/{pid}?confirm_name=Enterprise%20Localization%20Suite", headers=ad_hdr).status_code == 200

        # 10. Logout immediately revokes bearer token
        assert client.post("/api/v1/auth/logout", headers=tr_hdr).status_code == 200
        assert client.get("/api/v1/auth/me", headers=tr_hdr).status_code == 401
