"""Live PostgreSQL 16 Security, Authorization, Transaction, and Migration Suite (P0-A §6).

Executes real SQL queries, Alembic migrations (`0001..0008`), PostgreSQL CHECK / FK
constraints, `SELECT ... FOR UPDATE` row-locking / rollback semantics, RBAC enforcement,
correlated `EXISTS` assignment-isolation subqueries, cross-tenant FK / notification
scoping, and `review-action` watermark invalidation + delivery immutability against a
live PostgreSQL 16 server (`postgresql+psycopg`).

Connection resolution:
1. If `TMU_CAT_TEST_POSTGRES_URL` is set (e.g., GitHub Actions `postgres:16-alpine`
   service container or developer Docker PostgreSQL 16), connects to that server and
   creates isolated per-test databases.
2. Otherwise, boots an isolated ephemeral PostgreSQL 16 server in `/tmp` via `pgserver`.
"""

from __future__ import annotations

from collections.abc import Generator
import io
import os
from pathlib import Path
import tempfile
import uuid

from alembic import command
from alembic.config import Config as AlembicConfig
from docx import Document as PythonDocx
from fastapi.testclient import TestClient
import psycopg
import pytest
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import Organisation, User
from app.main import create_app
from app.security.auth import hash_password

BACKEND_DIR = Path(__file__).resolve().parents[2]


def _normalize_psycopg_url(raw_url: str) -> str:
    url = raw_url.strip()
    if url.startswith("postgres://"):
        return "postgresql+psycopg://" + url[len("postgres://") :]
    if url.startswith("postgresql://"):
        return "postgresql+psycopg://" + url[len("postgresql://") :]
    return url


def _raw_libpq_url(sa_url: str) -> str:
    if sa_url.startswith("postgresql+psycopg://"):
        return "postgresql://" + sa_url[len("postgresql+psycopg://") :]
    return sa_url


@pytest.fixture(scope="module")
def pg16_admin_url() -> Generator[str, None, None]:
    """Yield a live PostgreSQL 16 admin URL (`postgresql+psycopg://.../postgres`)."""
    ext_url = os.environ.get("TMU_CAT_TEST_POSTGRES_URL", "").strip()
    if ext_url:
        yield _normalize_psycopg_url(ext_url)
        return

    pgserver = pytest.importorskip(
        "pgserver",
        reason="Neither TMU_CAT_TEST_POSTGRES_URL nor pgserver is available for live PostgreSQL 16 tests.",
    )
    pg_tmp_root = Path(tempfile.mkdtemp(prefix="tmu-cat-pg16-"))
    server = pgserver.get_server(str(pg_tmp_root / "pgdata"))
    try:
        uri = _normalize_psycopg_url(server.get_uri())
        yield uri
    finally:
        server.cleanup()


def _create_isolated_pg_database(admin_sa_url: str, prefix: str) -> str:
    """Create a fresh isolated database on the live PostgreSQL 16 server and return its SQLAlchemy URL."""
    db_name = f"{prefix}_{uuid.uuid4().hex[:10]}"
    admin_libpq = _raw_libpq_url(admin_sa_url)
    with psycopg.connect(admin_libpq, autocommit=True) as conn:
        with conn.cursor() as cur:
            cur.execute(f'CREATE DATABASE "{db_name}"')
    target_sa_url = make_url(admin_sa_url).set(database=db_name).render_as_string(hide_password=False)
    with psycopg.connect(_raw_libpq_url(target_sa_url), autocommit=True) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM pg_available_extensions WHERE name = 'pg_trgm'")
            if cur.fetchone() is not None:
                cur.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    return target_sa_url


def _make_pg_settings(tmp_path: Path, pg_url: str, bootstrap_pw: str) -> Settings:
    return Settings(
        database_url=pg_url,
        storage_backend="local",
        storage_root=tmp_path / f"storage_{uuid.uuid4().hex[:6]}",
        require_authenticated_session=True,
        allow_dev_actor_header=False,
        default_demo_password=bootstrap_pw,
    )


def _login(client: TestClient, email: str, password: str) -> dict[str, str]:
    res = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, f"Login failed for {email}: {res.text}"
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def _make_docx(heading: str, paragraphs: list[str]) -> bytes:
    d = PythonDocx()
    d.add_heading(heading, level=1)
    for p in paragraphs:
        d.add_paragraph(p)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _alembic_cfg(pg_url: str, monkeypatch: pytest.MonkeyPatch) -> AlembicConfig:
    monkeypatch.setenv("TMU_CAT_DATABASE_URL", pg_url)
    cfg = AlembicConfig(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    cfg.set_main_option("sqlalchemy.url", pg_url.replace("%", "%%"))
    return cfg


def test_pg16_alembic_reversible_migrations_constraints_and_dialect(
    pg16_admin_url: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify Alembic 0001..0008 upgrade -> downgrade base -> upgrade head and native PG16 constraints."""
    pg_url = _create_isolated_pg_database(pg16_admin_url, "p0a_mig")
    cfg = _alembic_cfg(pg_url, monkeypatch)

    # 1. Forward upgrade base -> head (0008)
    command.upgrade(cfg, "head")

    engine = create_engine(pg_url, future=True)
    try:
        with engine.connect() as conn:
            assert conn.dialect.name == "postgresql"
            version_str = str(conn.execute(text("SELECT version()")).scalar_one())
            assert "PostgreSQL 16" in version_str, version_str

            rev = conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            assert rev == "0009_p0b_wp1_session_hardening_and_security_audit"

            tables = set(inspect(conn).get_table_names())
            assert len(tables - {"alembic_version"}) == 31
            assert {
                "organisations",
                "users",
                "user_sessions",
                "auth_security_events",
                "projects",
                "source_file_versions",
                "document_models",
                "segments",
                "delivery_packages",
                "document_review_decisions",
                "notifications",
            }.issubset(tables)

        # 2. Verify PostgreSQL native CHECK constraint `ck_users_role` (accepts platform_admin, rejects invalid role)
        with Session(engine) as db:
            org = Organisation(name="PG16 Constraint Org", slug="pg16-constraint-org")
            db.add(org)
            db.flush()

            valid_op = User(
                organisation_id=org.id,
                email="op@pg16.local",
                display_name="PG16 Platform Operator",
                role="platform_admin",
                password_hash=hash_password("ValidPass!2026"),
                is_active=True,
            )
            db.add(valid_op)
            db.commit()

            invalid_user = User(
                organisation_id=org.id,
                email="bad@pg16.local",
                display_name="Invalid Role",
                role="root_superuser",
                password_hash=hash_password("ValidPass!2026"),
                is_active=True,
            )
            db.add(invalid_user)
            with pytest.raises(IntegrityError):
                db.commit()
            db.rollback()

            # Verify PostgreSQL native ForeignKey enforcement
            orphan_user = User(
                organisation_id=str(uuid.uuid4()),
                email="orphan@pg16.local",
                display_name="Orphan FK",
                role="translator",
                password_hash=hash_password("ValidPass!2026"),
                is_active=True,
            )
            db.add(orphan_user)
            with pytest.raises(IntegrityError):
                db.commit()
            db.rollback()
    finally:
        engine.dispose()

    # 3. Full rollback head -> base on live PostgreSQL 16
    command.downgrade(cfg, "base")
    engine2 = create_engine(pg_url, future=True)
    try:
        with engine2.connect() as conn:
            remaining = set(inspect(conn).get_table_names()) - {"alembic_version"}
            assert remaining == set(), f"Tables left behind after PG16 downgrade: {remaining}"
    finally:
        engine2.dispose()

    # 4. Re-upgrade base -> head on live PostgreSQL 16
    command.upgrade(cfg, "head")
    engine3 = create_engine(pg_url, future=True)
    try:
        with engine3.connect() as conn:
            rev2 = conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            assert rev2 == "0009_p0b_wp1_session_hardening_and_security_audit"
            assert len(set(inspect(conn).get_table_names()) - {"alembic_version"}) == 31
    finally:
        engine3.dispose()


def test_pg16_rbac_assignment_isolation_and_correlated_queries(
    pg16_admin_url: str,
    tmp_path: Path,
) -> None:
    """Verify RBAC matrix and correlated EXISTS assignment-isolation queries on live PostgreSQL 16."""
    pg_url = _create_isolated_pg_database(pg16_admin_url, "p0a_rbac")
    pw = "Pg16Security!2026"
    settings = _make_pg_settings(tmp_path, pg_url, pw)
    app = create_app(settings)

    with TestClient(app) as client:
        health = client.get("/api/v1/health").json()
        assert health["database_dialect"] == "postgresql"
        assert "project_count" not in health
        assert "artifact_count" not in health

        with Session(app.state.db_manager.engine) as db:
            op_user = User(
                organisation_id=settings.default_org_id,
                email="operator@tmu.local",
                display_name="PG16 Operator",
                role="platform_admin",
                password_hash=hash_password(pw),
                is_active=True,
            )
            tr_b = User(
                organisation_id=settings.default_org_id,
                email="translator.b@tmu.local",
                display_name="Translator B",
                role="translator",
                password_hash=hash_password(pw),
                is_active=True,
            )
            rv_b = User(
                organisation_id=settings.default_org_id,
                email="reviewer.b@tmu.local",
                display_name="Reviewer B",
                role="reviewer",
                password_hash=hash_password(pw),
                is_active=True,
            )
            db.add_all([op_user, tr_b, rv_b])
            db.commit()
            op_id = op_user.id
            tr_b_id = tr_b.id
            rv_b_id = rv_b.id

        op_hdr = _login(client, "operator@tmu.local", pw)
        ad_hdr = _login(client, "admin@tmu.local", pw)
        pm_hdr = _login(client, "pm@tmu.local", pw)
        rv_hdr = _login(client, "reviewer@tmu.local", pw)
        tr_hdr = _login(client, "translator@tmu.local", pw)
        cl_hdr = _login(client, "client@tmu.local", pw)
        tr_b_hdr = _login(client, "translator.b@tmu.local", pw)

        # Tenant admin cannot modify/deactivate platform_admin on PostgreSQL 16
        assert (
            client.patch(
                f"/api/v1/admin/users/{op_id}",
                headers=ad_hdr,
                json={"is_active": False},
            ).status_code
            == 403
        )
        assert client.get("/api/v1/projects", headers=op_hdr).status_code == 200

        # Confidential project for Team B + Shared project with Doc A1 (Team A) and Doc B2 (Team B)
        secret_tm = client.post(
            "/api/v1/tms",
            headers=pm_hdr,
            json={"name": "PG16 Secret TM", "source_locale": "en-US", "target_locale": "fa-AF"},
        ).json()
        client.post(
            f"/api/v1/tms/{secret_tm['id']}/entries",
            headers=pm_hdr,
            json={"source_text": "PG16_SECRET_TM_CLAUSE", "target_text": "محرمانه"},
        )
        secret_proj = client.post(
            "/api/v1/projects",
            headers=pm_hdr,
            json={
                "name": "PG16 Classified Project",
                "source_locale": "en-US",
                "target_locale": "fa-AF",
                "default_translator_id": tr_b_id,
                "default_reviewer_id": rv_b_id,
                "primary_tm_id": secret_tm["id"],
                "create_default_resources": False,
            },
        ).json()
        secret_doc = client.post(
            f"/api/v1/projects/{secret_proj['id']}/documents",
            headers=pm_hdr,
            files={
                "file": (
                    "secret_pg.docx",
                    _make_docx("Secret", ["PG16_CLASSIFIED_BODY_9911"]),
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
            },
        ).json()

        shared_proj = client.post(
            "/api/v1/projects",
            headers=pm_hdr,
            json={
                "name": "PG16 Shared Project",
                "source_locale": "en-US",
                "target_locale": "fa-AF",
            },
        ).json()
        doc_a1 = client.post(
            f"/api/v1/projects/{shared_proj['id']}/documents",
            headers=pm_hdr,
            files={
                "file": (
                    "doc_a1.docx",
                    _make_docx("A1", ["Assigned contract clause for Translator A."]),
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
            },
        ).json()
        doc_b2 = client.post(
            f"/api/v1/projects/{shared_proj['id']}/documents",
            headers=pm_hdr,
            files={
                "file": (
                    "doc_b2.docx",
                    _make_docx("B2", ["PG16_SIBLING_SECRET_B2"]),
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
            },
        ).json()
        client.patch(
            f"/api/v1/documents/{doc_a1['id']}",
            headers=pm_hdr,
            json={
                "assigned_translator_id": settings.default_translator_id,
                "assigned_reviewer_id": settings.default_reviewer_id,
            },
        )
        client.patch(
            f"/api/v1/documents/{doc_b2['id']}",
            headers=pm_hdr,
            json={"assigned_translator_id": tr_b_id, "assigned_reviewer_id": rv_b_id},
        )

        # RBAC: Translator, Reviewer, and Client blocked (403) on management & export routes
        for hdr in (tr_hdr, rv_hdr, cl_hdr):
            assert (
                client.post(
                    "/api/v1/projects",
                    headers=hdr,
                    json={"name": "Nope", "source_locale": "en-US", "target_locale": "fa-AF"},
                ).status_code
                == 403
            )
            assert client.post(f"/api/v1/projects/{shared_proj['id']}/sample-docx", headers=hdr).status_code == 403
            assert client.get(f"/api/v1/tms/{shared_proj['primary_tm_id']}/export-tmx", headers=hdr).status_code == 403
            assert (
                client.get(f"/api/v1/termbases/{shared_proj['primary_termbase_id']}/export-csv", headers=hdr).status_code
                == 403
            )

        # Assignment isolation over PostgreSQL 16 SQL queries (including M-01 activity, dashboard, and summary counts):
        for hdr in (tr_hdr, rv_hdr):
            projs_payload = client.get("/api/v1/projects", headers=hdr).json()
            pids = [p["id"] for p in projs_payload["items"]]
            assert pids == [shared_proj["id"]]
            assert projs_payload["items"][0]["active_documents_count"] == 1
            assert projs_payload["items"][0]["total_words"] == doc_a1["total_words"]

            detail = client.get(f"/api/v1/projects/{shared_proj['id']}", headers=hdr).json()
            assert [d["id"] for d in detail["documents"]] == [doc_a1["id"]]
            assert detail["active_documents_count"] == 1
            assert detail["total_words"] == doc_a1["total_words"]
            assert "doc_b2.docx" not in str(detail)

            act = client.get("/api/v1/activity", headers=hdr).json()
            dash = client.get("/api/v1/dashboard", headers=hdr).json()
            assert "doc_b2.docx" not in str(act) and doc_b2["id"] not in str(act)
            assert "doc_b2.docx" not in str(dash) and doc_b2["id"] not in str(dash)
            assert dash["kpis"]["active_documents_count"] == 1
            assert dash["kpis"]["total_words"] == doc_a1["total_words"]

            assert client.get(f"/api/v1/projects/{secret_proj['id']}", headers=hdr).status_code == 404
            assert client.get(f"/api/v1/documents/{secret_doc['id']}/preview", headers=hdr).status_code == 404
            assert client.get(f"/api/v1/documents/{doc_b2['id']}/preview", headers=hdr).status_code == 404
            assert client.get(f"/api/v1/documents/{doc_b2['id']}/segments", headers=hdr).status_code == 404
            assert client.get(f"/api/v1/tms/{secret_tm['id']}", headers=hdr).status_code == 404
            sr = client.get("/api/v1/search?q=PG16_CLASSIFIED", headers=hdr).json()
            assert sr["segments"] == [] and sr["projects"] == []
            sr2 = client.get("/api/v1/search?q=PG16_SECRET_TM", headers=hdr).json()
            assert sr2["tm_entries"] == []

        # Translator B can access their own secret_doc and doc_b2 on PostgreSQL 16
        assert client.get(f"/api/v1/documents/{secret_doc['id']}/preview", headers=tr_b_hdr).status_code == 200
        assert client.get(f"/api/v1/documents/{doc_b2['id']}/segments", headers=tr_b_hdr).status_code == 200


def test_pg16_cross_tenant_fk_validation_and_notification_scoping(
    pg16_admin_url: str,
    tmp_path: Path,
) -> None:
    """Verify cross-tenant FK rejection (404), zero-oracle counts, and notification scoping on PostgreSQL 16."""
    pg_url = _create_isolated_pg_database(pg16_admin_url, "p0a_xtenant")
    pw = "Pg16XTenant!2026"
    settings = _make_pg_settings(tmp_path, pg_url, pw)
    app = create_app(settings)

    with TestClient(app) as client:
        with Session(app.state.db_manager.engine) as db:
            org_b = Organisation(name="PG16 Foreign Org", slug="pg16-foreign-org")
            db.add(org_b)
            db.flush()
            pm_b = User(
                organisation_id=org_b.id,
                email="pm@foreign-pg16.local",
                display_name="Foreign PM",
                role="pm",
                password_hash=hash_password(pw),
                is_active=True,
            )
            tr_b = User(
                organisation_id=org_b.id,
                email="tr@foreign-pg16.local",
                display_name="Foreign Translator",
                role="translator",
                password_hash=hash_password(pw),
                is_active=True,
            )
            cl_b = User(
                organisation_id=org_b.id,
                email="cl@foreign-pg16.local",
                display_name="Foreign Client",
                role="client",
                password_hash=hash_password(pw),
                is_active=True,
            )
            db.add_all([pm_b, tr_b, cl_b])
            db.commit()
            tr_b_id = tr_b.id
            cl_b_id = cl_b.id

        pm_a = _login(client, "pm@tmu.local", pw)
        ad_a = _login(client, "admin@tmu.local", pw)
        pm_b_hdr = _login(client, "pm@foreign-pg16.local", pw)
        tr_b_hdr = _login(client, "tr@foreign-pg16.local", pw)

        foreign_tm = client.post(
            "/api/v1/tms",
            headers=pm_b_hdr,
            json={"name": "Foreign PG16 TM", "source_locale": "en-US", "target_locale": "fa-AF"},
        ).json()
        client.post(
            f"/api/v1/tms/{foreign_tm['id']}/entries",
            headers=pm_b_hdr,
            json={"source_text": "Foreign secret", "target_text": "راز خارجی"},
        )
        foreign_tb = client.post(
            "/api/v1/termbases",
            headers=pm_b_hdr,
            json={"name": "Foreign PG16 TB"},
        ).json()

        # Tenant A /reports/summary counts MUST exclude Org B's TM entries on PostgreSQL 16
        rep_a = client.get("/api/v1/reports/summary", headers=pm_a).json()
        assert rep_a["resources"]["tm_entries"] == 0

        # Cross-tenant primary_tm_id, primary_termbase_id, default_translator_id -> 404
        for bad_field in (
            {"primary_tm_id": foreign_tm["id"]},
            {"primary_termbase_id": foreign_tb["id"]},
            {"default_translator_id": tr_b_id},
        ):
            assert (
                client.post(
                    "/api/v1/projects",
                    headers=pm_a,
                    json={"name": "Cross Tenant Probe", "source_locale": "en-US", "target_locale": "fa-AF", **bad_field},
                ).status_code
                == 404
            )

        # M-02 on PostgreSQL 16: Org A platform_admin gets uniform 404 (never 500) on foreign-org document & segments
        with Session(app.state.db_manager.engine) as db:
            op_a_user = User(
                organisation_id=settings.default_org_id,
                email="operator.a@tmu.local",
                display_name="Org A Operator",
                role="platform_admin",
                password_hash=hash_password(pw),
                is_active=True,
            )
            db.add(op_a_user)
            db.commit()
        op_a_hdr = _login(client, "operator.a@tmu.local", pw)
        proj_b = client.post(
            "/api/v1/projects",
            headers=pm_b_hdr,
            json={"name": "Foreign PG16 Project", "source_locale": "en-US", "target_locale": "fa-AF"},
        ).json()
        doc_b = client.post(f"/api/v1/projects/{proj_b['id']}/sample-docx", headers=pm_b_hdr).json()
        assert client.get(f"/api/v1/documents/{doc_b['id']}", headers=op_a_hdr).status_code == 404
        assert client.get(f"/api/v1/documents/{doc_b['id']}/segments", headers=op_a_hdr).status_code == 404

        proj_a = client.post(
            "/api/v1/projects",
            headers=pm_a,
            json={
                "name": "Tenant A Clean Project",
                "source_locale": "en-US",
                "target_locale": "fa-AF",
                "default_translator_id": settings.default_translator_id,
            },
        ).json()
        doc_a = client.post(f"/api/v1/projects/{proj_a['id']}/sample-docx", headers=pm_a).json()

        # Cross-tenant client membership grant -> 404
        assert (
            client.put(
                f"/api/v1/projects/{proj_a['id']}/client-access",
                headers=ad_a,
                json={"grants": [{"user_id": cl_b_id, "can_download": True, "can_acknowledge": True}]},
            ).status_code
            == 404
        )

        # Cross-tenant @mention on Tenant A segment NEVER creates notification for Foreign Translator
        seg_a = client.get(f"/api/v1/documents/{doc_a['id']}/segments", headers=pm_a).json()["items"][0]
        client.post(
            f"/api/v1/segments/{seg_a['id']}/comments",
            headers=pm_a,
            json={"comment_kind": "comment", "body": "Probe @tr@foreign-pg16.local and @Foreign"},
        )
        assert client.get("/api/v1/notifications", headers=tr_b_hdr).json()["items"] == []


def test_pg16_transactions_locking_review_governance_and_delivery_immutability(
    pg16_admin_url: str,
    tmp_path: Path,
) -> None:
    """Verify PG16 FOR UPDATE concurrency, pg_trgm fallback safety, watermark invalidation, and delivery immutability."""
    pg_url = _create_isolated_pg_database(pg16_admin_url, "p0a_gov")
    pw = "Pg16Governance!2026"
    settings = _make_pg_settings(tmp_path, pg_url, pw)
    app = create_app(settings)

    with TestClient(app) as client:
        ad_hdr = _login(client, "admin@tmu.local", pw)
        pm_hdr = _login(client, "pm@tmu.local", pw)
        tr_hdr = _login(client, "translator@tmu.local", pw)
        rv_hdr = _login(client, "reviewer@tmu.local", pw)
        cl_hdr = _login(client, "client@tmu.local", pw)

        proj = client.post(
            "/api/v1/projects",
            headers=pm_hdr,
            json={
                "name": "PG16 Governance & Locking Project",
                "source_locale": "en-US",
                "target_locale": "fa-AF",
                "default_translator_id": settings.default_translator_id,
                "default_reviewer_id": settings.default_reviewer_id,
            },
        ).json()
        pid = proj["id"]
        tm_id = proj["primary_tm_id"]

        # Seed TM entry and verify TM concordance + segment assistance run cleanly inside PG16 transactions
        client.post(
            f"/api/v1/tms/{tm_id}/entries",
            headers=pm_hdr,
            json={"source_text": "Official delivery clause.", "target_text": "بند تحویل رسمی."},
        )
        doc = client.post(
            f"/api/v1/projects/{pid}/documents",
            headers=pm_hdr,
            files={
                "file": (
                    "pg16_gov.docx",
                    _make_docx("Agreement", ["Official delivery clause."]),
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
            },
        ).json()
        doc_id = doc["id"]

        segs = client.get(f"/api/v1/documents/{doc_id}/segments", headers=tr_hdr).json()["items"]
        assert len(segs) == 2

        # Verify segment assistance (TM fuzzy + concordance) works on PG16 without aborting PG transactions
        assist = client.get(f"/api/v1/segments/{segs[1]['id']}/assistance", headers=tr_hdr)
        assert assist.status_code == 200
        assert len(assist.json()["tm_matches"]) >= 1

        # Save translations & test optimistic concurrency conflict + clean rollback on PG16
        r0 = client.put(
            f"/api/v1/segments/{segs[0]['id']}/target",
            headers=tr_hdr,
            json={
                "target_text": "توافق‌نامه",
                "status": "confirmed",
                "based_on_revision_no": 0,
                "idempotency_key": "pg16-s0-1",
            },
        )
        assert r0.status_code == 200

        # Stale revision_no=0 triggers 409 conflict on PG16 `SELECT ... FOR UPDATE`, and session stays healthy
        stale = client.put(
            f"/api/v1/segments/{segs[0]['id']}/target",
            headers=tr_hdr,
            json={
                "target_text": "تغییر کهنه",
                "status": "confirmed",
                "based_on_revision_no": 0,
                "idempotency_key": "pg16-s0-stale",
            },
        )
        assert stale.status_code == 409

        r1 = client.put(
            f"/api/v1/segments/{segs[1]['id']}/target",
            headers=tr_hdr,
            json={
                "target_text": "بند تحویل رسمی.",
                "status": "confirmed",
                "based_on_revision_no": 0,
                "idempotency_key": "pg16-s1-1",
            },
        )
        assert r1.status_code == 200

        # Submit for review & approve document -> records approval SHA-256 watermark on PG16
        assert (
            client.post(
                f"/api/v1/documents/{doc_id}/workflow",
                headers=tr_hdr,
                json={"target_workflow_status": "in_review"},
            ).status_code
            == 200
        )
        for s in segs:
            assert (
                client.post(
                    f"/api/v1/segments/{s['id']}/review-action",
                    headers=rv_hdr,
                    json={"action": "approve"},
                ).status_code
                == 200
            )
        approve_res = client.post(
            f"/api/v1/documents/{doc_id}/review-decision",
            headers=rv_hdr,
            json={"decision": "approved", "rationale": "Approved on PostgreSQL 16."},
        )
        assert approve_res.status_code == 200

        # Post-approval `review-action(return_for_correction)` invalidates watermark & blocks delivery packaging (422)
        ret = client.post(
            f"/api/v1/segments/{segs[1]['id']}/review-action",
            headers=rv_hdr,
            json={"action": "return_for_correction", "note": "Refine wording."},
        )
        assert ret.status_code == 200

        stale_pkg = client.post(
            f"/api/v1/projects/{pid}/delivery-packages",
            headers=pm_hdr,
            json={"title": "Stale PG16 Package", "document_ids": [doc_id]},
        )
        assert stale_pkg.status_code == 422

        # Re-confirm, re-approve, package, deliver, and client-acknowledge on PG16
        s1_now = client.get(f"/api/v1/documents/{doc_id}/segments", headers=tr_hdr).json()["items"][1]
        assert (
            client.put(
                f"/api/v1/segments/{segs[1]['id']}/target",
                headers=tr_hdr,
                json={
                    "target_text": "بند تحویل رسمی نهایی.",
                    "status": "confirmed",
                    "based_on_revision_no": s1_now["current_revision_no"],
                    "idempotency_key": "pg16-s1-final",
                },
            ).status_code
            == 200
        )
        assert (
            client.post(
                f"/api/v1/documents/{doc_id}/workflow",
                headers=tr_hdr,
                json={"target_workflow_status": "in_review"},
            ).status_code
            == 200
        )
        assert (
            client.post(
                f"/api/v1/segments/{segs[1]['id']}/review-action",
                headers=rv_hdr,
                json={"action": "approve"},
            ).status_code
            == 200
        )
        assert (
            client.post(
                f"/api/v1/documents/{doc_id}/review-decision",
                headers=rv_hdr,
                json={"decision": "approved", "rationale": "Final PG16 approval."},
            ).status_code
            == 200
        )

        assert (
            client.put(
                f"/api/v1/projects/{pid}/client-access",
                headers=ad_hdr,
                json={"grants": [{"user_id": settings.default_client_id, "can_download": True, "can_acknowledge": True}]},
            ).status_code
            == 200
        )
        # M-03 on PostgreSQL 16: Direct workflow_status='delivered' blocked (422) even after approval
        assert (
            client.patch(
                f"/api/v1/documents/{doc_id}",
                headers=pm_hdr,
                json={"workflow_status": "delivered"},
            ).status_code
            == 422
        )
        assert (
            client.post(
                f"/api/v1/documents/{doc_id}/workflow",
                headers=pm_hdr,
                json={"target_workflow_status": "delivered"},
            ).status_code
            == 422
        )

        pkg = client.post(
            f"/api/v1/projects/{pid}/delivery-packages",
            headers=pm_hdr,
            json={
                "title": "Final PG16 Delivery",
                "document_ids": [doc_id],
                "recipient_user_id": settings.default_client_id,
            },
        )
        assert pkg.status_code in (200, 201), pkg.text
        pkg_id = pkg.json()["id"]

        # L-02 on PostgreSQL 16: Attach supporting file, verify immediate POST response consistency & 403 linguist isolation
        supp_pdf = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\n%%EOF\n"
        supp_res = client.post(
            f"/api/v1/delivery-packages/{pkg_id}/supporting-files",
            headers=pm_hdr,
            files={"file": ("pg16_handover_note.pdf", supp_pdf, "application/pdf")},
        )
        assert supp_res.status_code in (200, 201), supp_res.text
        supp_items = [it for it in supp_res.json()["items"] if it["item_kind"] == "supporting"]
        assert len(supp_items) == 1
        supp_art_id = supp_items[0]["artifact_id"]
        assert client.get(f"/api/v1/artifacts/{supp_art_id}/download", headers=tr_hdr).status_code == 403
        assert client.get(f"/api/v1/artifacts/{supp_art_id}/download", headers=cl_hdr).status_code == 403

        assert (
            client.post(
                f"/api/v1/delivery-packages/{pkg_id}/transition",
                headers=pm_hdr,
                json={"target_status": "delivered"},
            ).status_code
            == 200
        )
        assert client.get(f"/api/v1/artifacts/{supp_art_id}/download", headers=cl_hdr).status_code == 200

        # L-01 on PostgreSQL 16: rerun_document_qa blocked (409) on delivered document
        assert client.post(f"/api/v1/documents/{doc_id}/qa/run", headers=pm_hdr).status_code == 409

        assert (
            client.post(
                f"/api/v1/handover/deliveries/{pkg_id}/acknowledge",
                headers=cl_hdr,
                json={"acknowledgement_note": "Acknowledged on PostgreSQL 16."},
            ).status_code
            == 200
        )
        assert client.post(f"/api/v1/documents/{doc_id}/qa/run", headers=ad_hdr).status_code == 409

        # Delivered/acknowledged immutability enforced (409) on PostgreSQL 16
        assert (
            client.post(
                f"/api/v1/segments/{segs[1]['id']}/review-action",
                headers=rv_hdr,
                json={"action": "return_for_correction", "note": "Blocked after delivery"},
            ).status_code
            == 409
        )
        assert (
            client.put(
                f"/api/v1/segments/{segs[1]['id']}/target",
                headers=pm_hdr,
                json={
                    "target_text": "Blocked edit",
                    "status": "confirmed",
                    "based_on_revision_no": 3,
                    "idempotency_key": "pg16-blocked",
                },
            ).status_code
            == 409
        )
