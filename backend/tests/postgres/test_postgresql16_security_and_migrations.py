"""Live PostgreSQL 16 Security, Authorization, Transaction, and Migration Suite (P0-A §6).

Executes real SQL queries, Alembic migrations (`0001..0038`, head `0038_identity_federation`),
PostgreSQL CHECK / FK constraints, `SELECT ... FOR UPDATE` row-locking / rollback semantics,
RBAC enforcement, correlated `EXISTS` assignment-isolation subqueries, cross-tenant FK /
notification scoping, and `review-action` watermark invalidation + delivery immutability
against a live PostgreSQL 16 server (`postgresql+psycopg`).

Connection resolution:
1. If `TMU_CAT_TEST_POSTGRES_URL` is set (e.g., GitHub Actions `postgres:16-alpine`
   service container or developer Docker PostgreSQL 16), connects to that server and
   creates isolated per-test databases.
2. Otherwise, boots an isolated ephemeral PostgreSQL 16 server in `/tmp` via `pgserver`.
"""

from __future__ import annotations

from collections.abc import Callable, Generator
import io
import os
from pathlib import Path
import sqlite3
import tempfile
import threading
import time
import uuid

from alembic import command
from alembic.config import Config as AlembicConfig
from docx import Document as PythonDocx
from fastapi.testclient import TestClient
import psycopg
import pytest
from sqlalchemy import create_engine, func, inspect, select, text, update
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from app.config import Settings
from _migration_head import assert_schema_matches_metadata, resolved_head

from app.db.models import (
    AuditEvent,
    Organisation,
    Project,
    QaFinding,
    Segment,
    SegmentRevision,
    SourceFileVersion,
    Term,
    TermConcept,
    Termbase,
    TmEntry,
    TranslationMemory,
    User,
    UserSession,
)
from app.db.session import create_db_engine
from app.domain.diagnostics import CatDomainError
from app.main import create_app
from app.security.auth import (
    ActorContext,
    ensure_sqlite_immediate_write_tx,
    hash_password,
    resolve_actor,
    revalidate_live_actor,
    revoke_user_sessions,
)
from app.services.document_service import pretranslate_document_from_tm
from app.services.review_service import restore_segment_revision
from app.services.segment_service import find_and_replace_in_document
from app.services.term_service import quick_add_term_to_project
from app.services.tm_service import create_manual_tm_entry, update_manual_tm_entry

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
    """Verify Alembic 0001..0038 (head `0038_identity_federation`) upgrade -> downgrade
    base -> upgrade head and native PG16 constraints."""
    pg_url = _create_isolated_pg_database(pg16_admin_url, "p0a_mig")
    cfg = _alembic_cfg(pg_url, monkeypatch)

    # 1. Forward upgrade base -> head (0038_identity_federation)
    command.upgrade(cfg, "head")

    engine = create_engine(pg_url, future=True)
    try:
        with engine.connect() as conn:
            assert conn.dialect.name == "postgresql"
            version_str = str(conn.execute(text("SELECT version()")).scalar_one())
            assert "PostgreSQL 16" in version_str, version_str

            rev = conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            assert rev == resolved_head()
            # The set of tables is compared against the ORM metadata rather than a literal count. A count has to
            # be edited by every later phase — and a *correct* additive migration then fails five unrelated
            # suites, which is what happened when Phase 25 added six tables. Agreement with the metadata is the
            # invariant that was actually intended, and it also catches a model with no migration.
            tables = assert_schema_matches_metadata(conn)
            assert {
                "report_subscriptions",
                "report_subscription_executions",
                "report_subscription_events",
            }.issubset(tables)
            assert {
                "quality_frameworks",
                "quality_framework_versions",
                "quality_scoring_profiles",
                "quality_scoring_profile_versions",
                "quality_evaluations",
                "quality_findings",
                "quality_evaluation_events",
                "quality_adjudications",
                "quality_calibration_exercises",
                "quality_calibration_submissions",
            }.issubset(tables)
            assert {
                "notification_deliveries",
                "notification_delivery_attempts",
                "notification_preferences",
                "notification_delivery_runs",
                "operational_job_locks",
            }.issubset(tables)
            assert {
                "organisations",
                "users",
                "user_sessions",
                "user_session_mfa_states",
                "organisation_mfa_policies",
                "user_mfa_authenticators",
                "user_mfa_recovery_codes",
                "mfa_login_challenges",
                "mfa_step_up_grants",
                "mfa_rate_limit_buckets",
                "auth_security_events",
                "login_rate_limit_buckets",
                "password_reset_tokens",
                "password_reset_rate_limit_buckets",
                "password_reset_delivery_outbox",
                "projects",
                "source_file_versions",
                "document_models",
                "pdf_document_pages",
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
            assert rev2 == resolved_head()
            assert_schema_matches_metadata(conn)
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


def _wait_until_pg_pid_blocked_on_lock(
    libpq_url: str,
    waiter_pid: int,
    *,
    timeout_s: float = 10.0,
) -> list[tuple[str, str]]:
    """Observe PostgreSQL's `pg_locks` catalog until `waiter_pid` has an ungranted lock."""
    deadline = time.monotonic() + timeout_s
    with psycopg.connect(libpq_url, autocommit=True) as obs_conn:
        while time.monotonic() < deadline:
            rows = obs_conn.execute(
                "SELECT locktype, mode FROM pg_locks WHERE pid = %s AND NOT granted",
                (waiter_pid,),
            ).fetchall()
            if rows:
                return [(str(r[0]), str(r[1])) for r in rows]
            obs_conn.execute("SELECT pg_sleep(0.005)")
    raise AssertionError(f"PostgreSQL backend pid={waiter_pid} never entered lock-wait in pg_locks.")


def test_pg16_wp1_f03b_concurrent_revocation_demotion_and_deactivation_lock_serialization(
    pg16_admin_url: str,
    tmp_path: Path,
) -> None:
    """WP1-F03-B (A, B, C, D, E): Verify real multi-connection PostgreSQL 16 transaction-boundary
    concurrency using deterministic `threading.Event` barriers and `pg_locks` lock-wait verification:
      A. Concurrent session revocation (both lock orderings + post-revocation rejection `401`).
      B. Concurrent role demotion (both lock orderings + stale authorization rejected `403`).
      C. Concurrent account deactivation (lock serialization + post-deactivation rejection `403`).
      D. Dirty ORM transaction safety (both pending unflushed and already-flushed uncommitted
         unrelated ORM rows are never committed on auth failure).
      E. Atomicity on rejection across all protected mutations (`pretranslate`, `replace`,
         `quick-term`, `POST /tms/{id}/entries`, `PATCH /tms/{id}/entries/{entry_id}`,
         and `restore_segment_revision`).
    """
    pg_url = _create_isolated_pg_database(pg16_admin_url, "wp1_f03b_pg16")
    raw_libpq_url = _raw_libpq_url(pg_url)
    pw = "Pg16Wp1F03bPass!2026"
    settings = _make_pg_settings(tmp_path, pg_url, pw)

    with TestClient(create_app(settings)) as client:
        ad_hdr = _login(client, "admin@tmu.local", pw)
        pm_hdr = _login(client, "pm@tmu.local", pw)
        tr_hdr = _login(client, "translator@tmu.local", pw)
        rv_hdr = _login(client, "reviewer@tmu.local", pw)

        # Create TM, initial TM entry, bound Termbase, bound Project, and unbound Project
        tm_id = client.post(
            "/api/v1/tms",
            headers=pm_hdr,
            json={"name": "PG16 F03B TM", "source_locale": "en-US", "target_locale": "fa-AF"},
        ).json()["id"]
        entry_id = client.post(
            f"/api/v1/tms/{tm_id}/entries",
            headers=pm_hdr,
            json={
                "source_text": "Exact concurrency source sentence.",
                "target_text": "جمله دقیق همزمانی.",
                "status": "approved",
            },
        ).json()["id"]
        tb_id = client.post(
            "/api/v1/termbases",
            headers=pm_hdr,
            json={"name": "PG16 F03B TB", "description": "Bound glossary"},
        ).json()["id"]
        proj_id = client.post(
            "/api/v1/projects",
            headers=pm_hdr,
            json={
                "name": "PG16 F03B Bound Project",
                "source_locale": "en-US",
                "target_locale": "fa-AF",
                "domain": "legal",
                "primary_tm_id": tm_id,
                "primary_termbase_id": tb_id,
            },
        ).json()["id"]
        proj_notb_id = client.post(
            "/api/v1/projects",
            headers=pm_hdr,
            json={
                "name": "PG16 F03B Unbound Project",
                "source_locale": "en-US",
                "target_locale": "fa-AF",
                "domain": "legal",
            },
        ).json()["id"]

        docx_bytes = _make_docx(
            "Concurrency Circular",
            [
                "Exact concurrency source sentence.",
                "Draft target with oldtoken word.",
                "Reviewed segment for revision restore.",
            ],
        )
        doc_id = client.post(
            f"/api/v1/projects/{proj_id}/documents",
            headers=pm_hdr,
            files={
                "file": (
                    "pg16_f03b.docx",
                    docx_bytes,
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
            },
        ).json()["id"]
        assert (
            client.patch(
                f"/api/v1/documents/{doc_id}",
                headers=pm_hdr,
                json={
                    "assigned_translator_id": settings.default_translator_id,
                    "assigned_reviewer_id": settings.default_reviewer_id,
                },
            ).status_code
            == 200
        )

        segs = client.get(f"/api/v1/documents/{doc_id}/segments", headers=pm_hdr).json()["items"]
        pre_seg = next(s for s in segs if s["source_plain"] == "Exact concurrency source sentence.")
        rep_seg = next(s for s in segs if s["source_plain"] == "Draft target with oldtoken word.")
        rev_seg = next(
            s for s in segs if s["source_plain"] == "Reviewed segment for revision restore."
        )

        # Prepare draft target on `rep_seg` and two revisions on `rev_seg`
        assert (
            client.put(
                f"/api/v1/segments/{rep_seg['id']}/target",
                headers=tr_hdr,
                json={
                    "target_text": "جمله پیش‌نویس با واژه قدیم.",
                    "status": "draft",
                    "based_on_revision_no": rep_seg["current_revision_no"],
                    "idempotency_key": "pg16-f03b-rep-r1",
                },
            ).status_code
            == 200
        )
        assert (
            client.put(
                f"/api/v1/segments/{rev_seg['id']}/target",
                headers=tr_hdr,
                json={
                    "target_text": "نسخه اول بازنگری.",
                    "status": "confirmed",
                    "based_on_revision_no": rev_seg["current_revision_no"],
                    "idempotency_key": "pg16-f03b-rev-r1",
                },
            ).status_code
            == 200
        )
        assert (
            client.put(
                f"/api/v1/segments/{rev_seg['id']}/target",
                headers=rv_hdr,
                json={
                    "target_text": "نسخه دوم بازنگری.",
                    "status": "reviewed",
                    "based_on_revision_no": 1,
                    "idempotency_key": "pg16-f03b-rev-r2",
                },
            ).status_code
            == 200
        )

        engine = create_db_engine(pg_url)
        try:
            def _snapshot_pg_state() -> dict[str, object]:
                with Session(engine) as sdb:
                    s_pre = sdb.get(Segment, pre_seg["id"])
                    s_rep = sdb.get(Segment, rep_seg["id"])
                    s_rev = sdb.get(Segment, rev_seg["id"])
                    sfv = sdb.scalar(
                        select(SourceFileVersion).where(SourceFileVersion.project_id == proj_id)
                    )
                    proj_u = sdb.get(Project, proj_notb_id)
                    tm_e = sdb.get(TmEntry, entry_id)
                    assert s_pre and s_rep and s_rev and sfv and proj_u and tm_e
                    return {
                        "pre": (s_pre.status, s_pre.current_revision_no, s_pre.current_target_text),
                        "rep": (s_rep.status, s_rep.current_revision_no, s_rep.current_target_text),
                        "rev": (s_rev.status, s_rev.current_revision_no, s_rev.current_target_text),
                        "sfv_status": sfv.workflow_status,
                        "unbound_tb": proj_u.primary_termbase_id,
                        "entry": (tm_e.source_text, tm_e.target_text, tm_e.status),
                        "project_count": int(sdb.scalar(select(func.count(Project.id))) or 0),
                        "termbase_count": int(sdb.scalar(select(func.count(Termbase.id))) or 0),
                        "rev_count": int(sdb.scalar(select(func.count(SegmentRevision.id))) or 0),
                        "audit_count": int(sdb.scalar(select(func.count(AuditEvent.id))) or 0),
                        "tm_entry_count": int(sdb.scalar(select(func.count(TmEntry.id))) or 0),
                        "concept_count": int(sdb.scalar(select(func.count(TermConcept.id))) or 0),
                        "term_count": int(sdb.scalar(select(func.count(Term.id))) or 0),
                        "qa_count": int(sdb.scalar(select(func.count(QaFinding.id))) or 0),
                    }

            def _run_admin_first_lock_rejection(
                *,
                admin_mutate_fn: Callable[[Session], None],
                worker_mutate_fn: Callable[[Session, ActorContext], object],
                frozen_actor: ActorContext,
                expected_http_status: int,
                pre_flush_dirty: bool,
            ) -> None:
                """Admin connection acquires row lock on `users`/`user_sessions` BEFORE worker calls
                `revalidate_live_actor`; verifies worker blocks in `pg_locks`, wakes on admin commit,
                rejects with `expected_http_status`, and rolls back dirty ORM + business mutations.
                """
                snap_before = _snapshot_pg_state()
                dirty_proj_id = str(uuid.uuid4())
                admin_locked = threading.Event()
                release_admin = threading.Event()
                worker_pid_ready = threading.Event()
                worker_pid_box: list[int] = []
                worker_outcome: dict[str, object] = {}

                def _admin_thread() -> None:
                    with Session(engine) as adm_sess:
                        admin_mutate_fn(adm_sess)
                        adm_sess.flush()
                        admin_locked.set()
                        assert release_admin.wait(timeout=10.0)
                        adm_sess.commit()

                def _worker_thread() -> None:
                    assert admin_locked.wait(timeout=10.0)
                    with Session(engine) as wrk_sess:
                        try:
                            wrk_pid = int(wrk_sess.scalar(text("SELECT pg_backend_pid()")) or 0)
                            # Warm identity map with stale User/UserSession if not locked yet, and stage dirty ORM row
                            wrk_sess.add(
                                Project(
                                    id=dirty_proj_id,
                                    organisation_id=settings.default_org_id,
                                    name=f"Dirty PG16 flush={pre_flush_dirty}",
                                    source_locale="en-US",
                                    target_locale="fa-AF",
                                )
                            )
                            if pre_flush_dirty:
                                wrk_sess.flush()
                            worker_pid_box.append(wrk_pid)
                            worker_pid_ready.set()
                            worker_mutate_fn(wrk_sess, frozen_actor)
                            worker_outcome["status"] = "unexpected_success"
                        except CatDomainError as exc:
                            worker_outcome["status"] = exc.http_status
                            wrk_sess.rollback()

                t_adm = threading.Thread(target=_admin_thread)
                t_wrk = threading.Thread(target=_worker_thread)
                t_adm.start()
                t_wrk.start()
                assert worker_pid_ready.wait(timeout=10.0)

                # Deterministically prove Worker is blocked on Admin's PostgreSQL row lock!
                ungranted = _wait_until_pg_pid_blocked_on_lock(raw_libpq_url, worker_pid_box[0])
                assert any(lock_type in {"transactionid", "tuple"} for lock_type, _ in ungranted)

                release_admin.set()
                t_adm.join(timeout=10.0)
                t_wrk.join(timeout=10.0)

                assert worker_outcome.get("status") == expected_http_status
                with Session(engine) as check_db:
                    assert check_db.get(Project, dirty_proj_id) is None
                assert _snapshot_pg_state() == snap_before

            # ──────────────────────────────────────────────────────────────────────
            # A. CONCURRENT SESSION REVOCATION (Ordering 1: Worker FOR SHARE first,
            #    then Ordering 2: Admin UPDATE first across protected mutations)
            # ──────────────────────────────────────────────────────────────────────
            pm_hdr_a1 = _login(client, "pm@tmu.local", pw)
            with Session(engine) as s_actor:
                pm_actor_a1 = resolve_actor(
                    s_actor, settings, authorization_header=pm_hdr_a1["Authorization"]
                )

            reval_held = threading.Event()
            finish_worker_a1 = threading.Event()
            admin_pid_ready = threading.Event()
            admin_pid_box: list[int] = []
            a1_results: dict[str, object] = {}

            def _worker_holds_for_share_first() -> None:
                with Session(engine) as ws:
                    revalidated = revalidate_live_actor(ws, pm_actor_a1, settings)
                    reval_held.set()
                    assert finish_worker_a1.wait(timeout=10.0)
                    res = create_manual_tm_entry(
                        ws,
                        tm_id=tm_id,
                        source_text="In-flight authorized before revocation",
                        target_text="ترجمه مجاز پیش از ابطال",
                        actor=revalidated,
                        settings=settings,
                        _actor_revalidated=True,
                    )
                    a1_results["worker_entry_id"] = res["id"]

            def _admin_revokes_while_for_share_held() -> None:
                assert reval_held.wait(timeout=10.0)
                with Session(engine) as asess:
                    apid = int(asess.scalar(text("SELECT pg_backend_pid()")) or 0)
                    admin_pid_box.append(apid)
                    admin_pid_ready.set()
                    rev_cnt = revoke_user_sessions(
                        asess,
                        user_id=settings.default_pm_id,
                        organisation_id=settings.default_org_id,
                        reason="admin_revoked",
                        revoked_by_user_id=settings.default_admin_id,
                    )
                    asess.commit()
                    a1_results["revoked_count"] = rev_cnt

            tw1 = threading.Thread(target=_worker_holds_for_share_first)
            ta1 = threading.Thread(target=_admin_revokes_while_for_share_held)
            tw1.start()
            ta1.start()
            assert admin_pid_ready.wait(timeout=10.0)

            # Prove Admin's `UPDATE user_sessions` is blocked in `pg_locks` by Worker's `FOR SHARE`!
            adm_ungranted = _wait_until_pg_pid_blocked_on_lock(raw_libpq_url, admin_pid_box[0])
            assert any(lt in {"transactionid", "tuple"} for lt, _ in adm_ungranted)

            finish_worker_a1.set()
            tw1.join(timeout=10.0)
            ta1.join(timeout=10.0)
            assert a1_results.get("worker_entry_id")
            assert int(a1_results.get("revoked_count", 0)) >= 1

            # Immediately after revocation commits, subsequent mutation with `pm_actor_a1` MUST reject (`401`)!
            snap_after_a1 = _snapshot_pg_state()
            with Session(engine) as post_rev_sess:
                with pytest.raises(CatDomainError) as exc_post_rev:
                    create_manual_tm_entry(
                        post_rev_sess,
                        tm_id=tm_id,
                        source_text="Post-revocation blocked",
                        target_text="مسدود پس از ابطال",
                        actor=pm_actor_a1,
                        settings=settings,
                    )
                assert exc_post_rev.value.http_status == 401
            assert _snapshot_pg_state() == snap_after_a1

            # Ordering 2 (Admin `UPDATE user_sessions` first -> Worker blocks on `FOR SHARE` -> `401` + rollback)
            mutation_factories: list[tuple[str, Callable[[Session, ActorContext], object]]] = [
                (
                    "pretranslate",
                    lambda s, act: pretranslate_document_from_tm(
                        s, document_id=doc_id, min_score=100, confirm_exact=True, actor=act, settings=settings
                    ),
                ),
                (
                    "replace",
                    lambda s, act: find_and_replace_in_document(
                        s,
                        document_id=doc_id,
                        find_text="قدیم",
                        replace_text="جدید",
                        preview_only=False,
                        actor=act,
                        settings=settings,
                    ),
                ),
                (
                    "quick_term",
                    lambda s, act: quick_add_term_to_project(
                        s,
                        project_id=proj_notb_id,
                        source_term="ConcurrentTerm",
                        target_term="اصطلاح",
                        actor=act,
                        settings=settings,
                    ),
                ),
                (
                    "tm_create",
                    lambda s, act: create_manual_tm_entry(
                        s,
                        tm_id=tm_id,
                        source_text="Blocked TM create",
                        target_text="ترجمه مسدود",
                        actor=act,
                        settings=settings,
                    ),
                ),
                (
                    "tm_update",
                    lambda s, act: update_manual_tm_entry(
                        s,
                        tm_id=tm_id,
                        entry_id=entry_id,
                        source_text="Exact concurrency source sentence.",
                        target_text="ویرایش مسدود",
                        actor=act,
                        settings=settings,
                    ),
                ),
            ]

            for idx, (_mname, m_fn) in enumerate(mutation_factories):
                pm_hdr_loop = _login(client, "pm@tmu.local", pw)
                with Session(engine) as s_act:
                    frozen_pm = resolve_actor(
                        s_act, settings, authorization_header=pm_hdr_loop["Authorization"]
                    )
                assert frozen_pm.session_id is not None
                sid_to_revoke = frozen_pm.session_id
                _run_admin_first_lock_rejection(
                    admin_mutate_fn=lambda adm_s, sid=sid_to_revoke: adm_s.execute(
                        update(UserSession)
                        .where(UserSession.id == sid)
                        .values(revoked_at= text("NOW()"), revoked_reason="admin_revoked")
                    ),
                    worker_mutate_fn=m_fn,
                    frozen_actor=frozen_pm,
                    expected_http_status=401,
                    pre_flush_dirty=(idx % 2 == 1),
                )

            # ──────────────────────────────────────────────────────────────────────
            # B. CONCURRENT ROLE DEMOTION (Ordering 1: Worker FOR SHARE blocks Admin
            #    role UPDATE; Ordering 2: Admin role UPDATE blocks Worker -> `403`)
            # ──────────────────────────────────────────────────────────────────────
            pm_hdr_b1 = _login(client, "pm@tmu.local", pw)
            with Session(engine) as s_b1:
                pm_actor_b1 = resolve_actor(
                    s_b1, settings, authorization_header=pm_hdr_b1["Authorization"]
                )

            b1_reval_held = threading.Event()
            b1_finish = threading.Event()
            b1_adm_ready = threading.Event()
            b1_adm_pid: list[int] = []

            def _b1_worker() -> None:
                with Session(engine) as ws:
                    rev_act = revalidate_live_actor(ws, pm_actor_b1, settings)
                    b1_reval_held.set()
                    assert b1_finish.wait(timeout=10.0)
                    quick_add_term_to_project(
                        ws,
                        project_id=proj_id,
                        source_term="AuthorizedBeforeDemotion",
                        target_term="مجاز",
                        actor=rev_act,
                        settings=settings,
                        _actor_revalidated=True,
                    )

            def _b1_admin_demotes() -> None:
                assert b1_reval_held.wait(timeout=10.0)
                with Session(engine) as asess:
                    b1_adm_pid.append(int(asess.scalar(text("SELECT pg_backend_pid()")) or 0))
                    b1_adm_ready.set()
                    asess.execute(
                        update(User)
                        .where(User.id == settings.default_pm_id)
                        .values(role="translator")
                    )
                    asess.commit()

            tbw = threading.Thread(target=_b1_worker)
            tba = threading.Thread(target=_b1_admin_demotes)
            tbw.start()
            tba.start()
            assert b1_adm_ready.wait(timeout=10.0)
            demote_ungranted = _wait_until_pg_pid_blocked_on_lock(raw_libpq_url, b1_adm_pid[0])
            assert any(lt in {"transactionid", "tuple"} for lt, _ in demote_ungranted)
            b1_finish.set()
            tbw.join(timeout=10.0)
            tba.join(timeout=10.0)

            # Reset role to `pm`, then verify Ordering 2 (Admin role demotion first -> `403` across all 5 + reviewer restore)
            with Session(engine) as rst_db:
                rst_db.execute(
                    update(User).where(User.id == settings.default_pm_id).values(role="pm")
                )
                rst_db.commit()

            for pre_flush in (False, True):
                for _mname, m_fn in mutation_factories:
                    pm_hdr_dem = _login(client, "pm@tmu.local", pw)
                    with Session(engine) as s_dem:
                        frozen_pm_dem = resolve_actor(
                            s_dem, settings, authorization_header=pm_hdr_dem["Authorization"]
                        )
                    _run_admin_first_lock_rejection(
                        admin_mutate_fn=lambda adm_s: adm_s.execute(
                            update(User)
                            .where(User.id == settings.default_pm_id)
                            .values(role="translator")
                        ),
                        worker_mutate_fn=m_fn,
                        frozen_actor=frozen_pm_dem,
                        expected_http_status=403,
                        pre_flush_dirty=pre_flush,
                    )
                    with Session(engine) as rst_db:
                        rst_db.execute(
                            update(User).where(User.id == settings.default_pm_id).values(role="pm")
                        )
                        rst_db.commit()

            # Also verify Reviewer -> Translator demotion on `restore_segment_revision`
            rv_hdr_dem = _login(client, "reviewer@tmu.local", pw)
            with Session(engine) as s_rv:
                frozen_rv = resolve_actor(
                    s_rv, settings, authorization_header=rv_hdr_dem["Authorization"]
                )
            _run_admin_first_lock_rejection(
                admin_mutate_fn=lambda adm_s: adm_s.execute(
                    update(User)
                    .where(User.id == settings.default_reviewer_id)
                    .values(role="translator")
                ),
                worker_mutate_fn=lambda s, act: restore_segment_revision(
                    s,
                    segment_id=rev_seg["id"],
                    target_revision_no=1,
                    based_on_revision_no=2,
                    reason="Concurrent demotion check",
                    actor=act,
                    settings=settings,
                ),
                frozen_actor=frozen_rv,
                expected_http_status=403,
                pre_flush_dirty=True,
            )
            with Session(engine) as rst_rv:
                rst_rv.execute(
                    update(User)
                    .where(User.id == settings.default_reviewer_id)
                    .values(role="reviewer")
                )
                rst_rv.commit()

            # ──────────────────────────────────────────────────────────────────────
            # C. CONCURRENT ACCOUNT DEACTIVATION (`is_active = False` -> `403` +
            #    dirty ORM unflushed/flushed rollback + cross-table atomicity)
            # ──────────────────────────────────────────────────────────────────────
            for pre_flush in (False, True):
                for _mname, m_fn in mutation_factories:
                    pm_hdr_deact = _login(client, "pm@tmu.local", pw)
                    with Session(engine) as s_deact:
                        frozen_pm_deact = resolve_actor(
                            s_deact, settings, authorization_header=pm_hdr_deact["Authorization"]
                        )
                    _run_admin_first_lock_rejection(
                        admin_mutate_fn=lambda adm_s: adm_s.execute(
                            update(User)
                            .where(User.id == settings.default_pm_id)
                            .values(is_active=False)
                        ),
                        worker_mutate_fn=m_fn,
                        frozen_actor=frozen_pm_deact,
                        expected_http_status=403,
                        pre_flush_dirty=pre_flush,
                    )
                    with Session(engine) as rst_active:
                        rst_active.execute(
                            update(User)
                            .where(User.id == settings.default_pm_id)
                            .values(is_active=True)
                        )
                        rst_active.commit()
            assert ad_hdr
        finally:
            engine.dispose()


def test_wp1_f03b_sqlite_immediate_write_tx_parity_and_serialization(
    tmp_path: Path,
) -> None:
    """WP1-F03-B (F): Verify SQLite parity using `ensure_sqlite_immediate_write_tx()`:
    1. Enters an active `BEGIN IMMEDIATE` write transaction without autoflushing pending
       ORM objects or prematurely committing pre-flushed dirty ORM objects.
    2. Serializes concurrent SQLite writers (`BEGIN IMMEDIATE` on a second connection
       cannot interleave while `ensure_sqlite_immediate_write_tx` holds the write lock).
    3. Rejects revoked/demoted/deactivated actors (`401`/`403`) cleanly with full rollback
       and cross-table atomicity across all 5 protected endpoints.
    """
    sqlite_file = tmp_path / "wp1_f03b_parity.db"
    sqlite_url = f"sqlite:///{sqlite_file.as_posix()}"
    pw = "SqliteParityPass!2026"
    settings = Settings(
        environment="staging",
        database_url=sqlite_url,
        storage_backend="local",
        storage_root=tmp_path / "sqlite_parity_store",
        session_secret="sqlite_parity_secret_0123456789abcdef0123456789abcdef0123456789ab",
        security_audit_hmac_secret="sqlite_parity_hmac_fedcba9876543210fedcba9876543210fedcba98765432",
        require_authenticated_session=True,
        allow_dev_actor_header=False,
        default_demo_password=pw,
        cors_origins="https://tmu-cat-staging-frontend.pages.dev",
    )

    with TestClient(create_app(settings)) as client:
        pm_hdr = _login(client, "pm@tmu.local", pw)
        tr_hdr = _login(client, "translator@tmu.local", pw)

        tm_id = client.post(
            "/api/v1/tms",
            headers=pm_hdr,
            json={"name": "SQLite Parity TM", "source_locale": "en-US", "target_locale": "fa-AF"},
        ).json()["id"]
        entry_id = client.post(
            f"/api/v1/tms/{tm_id}/entries",
            headers=pm_hdr,
            json={"source_text": "SQLite exact source.", "target_text": "منبع دقیق.", "status": "approved"},
        ).json()["id"]
        proj_id = client.post(
            "/api/v1/projects",
            headers=pm_hdr,
            json={
                "name": "SQLite Parity Project",
                "source_locale": "en-US",
                "target_locale": "fa-AF",
                "domain": "legal",
                "primary_tm_id": tm_id,
            },
        ).json()["id"]
        doc_id = client.post(
            f"/api/v1/projects/{proj_id}/documents",
            headers=pm_hdr,
            files={
                "file": (
                    "sqlite_parity.docx",
                    _make_docx("SQLite Doc", ["SQLite exact source.", "Draft oldword line."]),
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
            },
        ).json()["id"]
        client.patch(
            f"/api/v1/documents/{doc_id}",
            headers=pm_hdr,
            json={"assigned_translator_id": settings.default_translator_id},
        )
        segs = client.get(f"/api/v1/documents/{doc_id}/segments", headers=pm_hdr).json()["items"]
        rep_seg = next(s for s in segs if s["source_plain"] == "Draft oldword line.")
        client.put(
            f"/api/v1/segments/{rep_seg['id']}/target",
            headers=tr_hdr,
            json={
                "target_text": "خط قدیم.",
                "status": "draft",
                "based_on_revision_no": rep_seg["current_revision_no"],
                "idempotency_key": "sqlite-parity-draft",
            },
        )

        engine = create_db_engine(sqlite_url)
        try:
            # 1 & 2. Prove `ensure_sqlite_immediate_write_tx` acquires SQLite writer lock without autoflush/commit
            unflushed_proj_id = str(uuid.uuid4())
            with Session(engine) as writer_sess:
                writer_sess.add(
                    Project(
                        id=unflushed_proj_id,
                        organisation_id=settings.default_org_id,
                        name="Unflushed Pending Project",
                        source_locale="en-US",
                        target_locale="fa-AF",
                    )
                )
                ensure_sqlite_immediate_write_tx(writer_sess)
                raw_conn = writer_sess.connection().connection.dbapi_connection
                assert raw_conn is not None and raw_conn.in_transaction is True
                # Pending object MUST still be in `writer_sess.new` (NOT autoflushed!)
                assert any(getattr(o, "id", None) == unflushed_proj_id for o in writer_sess.new)

                # A competing connection attempting `BEGIN IMMEDIATE` MUST be blocked by SQLite's writer lock
                competing = sqlite3.connect(str(sqlite_file), timeout=0.05, isolation_level=None)
                try:
                    with pytest.raises(sqlite3.OperationalError, match="locked"):
                        competing.execute("BEGIN IMMEDIATE")
                finally:
                    competing.close()

                writer_sess.rollback()

            with Session(engine) as check_db:
                assert check_db.get(Project, unflushed_proj_id) is None

            # 3. Verify SQLite parity across revocation (`401`), demotion (`403`), and deactivation (`403`)
            with Session(engine) as s_act:
                frozen_pm = resolve_actor(
                    s_act, settings, authorization_header=pm_hdr["Authorization"]
                )
            assert frozen_pm.session_id is not None

            def _sqlite_counts() -> tuple[int, int, int, int]:
                with Session(engine) as cdb:
                    return (
                        int(cdb.scalar(select(func.count(SegmentRevision.id))) or 0),
                        int(cdb.scalar(select(func.count(AuditEvent.id))) or 0),
                        int(cdb.scalar(select(func.count(TmEntry.id))) or 0),
                        int(cdb.scalar(select(func.count(TermConcept.id))) or 0),
                    )

            baseline_counts = _sqlite_counts()

            # Revoke session and verify all 5 services reject `401` and roll back pre-flushed dirty ORM rows
            with Session(engine) as rev_db:
                revoke_user_sessions(
                    rev_db,
                    user_id=settings.default_pm_id,
                    organisation_id=settings.default_org_id,
                    reason="admin_revoked",
                    revoked_by_user_id=settings.default_admin_id,
                )
                rev_db.commit()

            for svc_call in (
                lambda s: pretranslate_document_from_tm(
                    s, document_id=doc_id, actor=frozen_pm, settings=settings
                ),
                lambda s: find_and_replace_in_document(
                    s,
                    document_id=doc_id,
                    find_text="قدیم",
                    replace_text="جدید",
                    actor=frozen_pm,
                    settings=settings,
                ),
                lambda s: quick_add_term_to_project(
                    s,
                    project_id=proj_id,
                    source_term="SqliteTerm",
                    target_term="اصطلاح",
                    actor=frozen_pm,
                    settings=settings,
                ),
                lambda s: create_manual_tm_entry(
                    s,
                    tm_id=tm_id,
                    source_text="Sqlite blocked",
                    target_text="مسدود",
                    actor=frozen_pm,
                    settings=settings,
                ),
                lambda s: update_manual_tm_entry(
                    s,
                    tm_id=tm_id,
                    entry_id=entry_id,
                    source_text="SQLite exact source.",
                    target_text="ویرایش مسدود",
                    actor=frozen_pm,
                    settings=settings,
                ),
            ):
                dirty_id = str(uuid.uuid4())
                with Session(engine) as s_mut:
                    s_mut.add(
                        Termbase(
                            id=dirty_id,
                            organisation_id=settings.default_org_id,
                            name="Dirty Flushed Termbase",
                        )
                    )
                    s_mut.flush()
                    with pytest.raises(CatDomainError) as exc_sq:
                        svc_call(s_mut)
                    assert exc_sq.value.http_status == 401
                with Session(engine) as vdb:
                    assert vdb.get(Termbase, dirty_id) is None
                assert _sqlite_counts() == baseline_counts

            # Re-login PM and verify SQLite role demotion (`403`) and deactivation (`403`) parity
            pm_hdr2 = _login(client, "pm@tmu.local", pw)
            with Session(engine) as s_act2:
                frozen_pm2 = resolve_actor(
                    s_act2, settings, authorization_header=pm_hdr2["Authorization"]
                )

            with Session(engine) as dem_db:
                dem_db.execute(
                    update(User).where(User.id == settings.default_pm_id).values(role="translator")
                )
                dem_db.commit()

            for svc_call_2 in (
                lambda s: pretranslate_document_from_tm(
                    s, document_id=doc_id, actor=frozen_pm2, settings=settings
                ),
                lambda s: find_and_replace_in_document(
                    s,
                    document_id=doc_id,
                    find_text="قدیم",
                    replace_text="جدید",
                    actor=frozen_pm2,
                    settings=settings,
                ),
                lambda s: quick_add_term_to_project(
                    s,
                    project_id=proj_id,
                    source_term="SqliteDemoted",
                    target_term="اصطلاح",
                    actor=frozen_pm2,
                    settings=settings,
                ),
                lambda s: create_manual_tm_entry(
                    s,
                    tm_id=tm_id,
                    source_text="Sqlite demoted",
                    target_text="مسدود",
                    actor=frozen_pm2,
                    settings=settings,
                ),
                lambda s: update_manual_tm_entry(
                    s,
                    tm_id=tm_id,
                    entry_id=entry_id,
                    source_text="SQLite exact source.",
                    target_text="ویرایش مسدود",
                    actor=frozen_pm2,
                    settings=settings,
                ),
            ):
                with Session(engine) as s_mut2:
                    with pytest.raises(CatDomainError) as exc_dem_sq:
                        svc_call_2(s_mut2)
                    assert exc_dem_sq.value.http_status == 403
                assert _sqlite_counts() == baseline_counts

            with Session(engine) as deact_db:
                deact_db.execute(
                    update(User)
                    .where(User.id == settings.default_pm_id)
                    .values(role="pm", is_active=False)
                )
                deact_db.commit()

            with Session(engine) as s_mut3:
                with pytest.raises(CatDomainError) as exc_deact_sq:
                    create_manual_tm_entry(
                        s_mut3,
                        tm_id=tm_id,
                        source_text="Sqlite deactivated",
                        target_text="مسدود",
                        actor=frozen_pm2,
                        settings=settings,
                    )
                assert exc_deact_sq.value.http_status == 403
            assert _sqlite_counts() == baseline_counts
        finally:
            engine.dispose()


def test_pg16_wp3_password_policy_reset_constraints_and_concurrent_redemption(
    pg16_admin_url: str,
    tmp_path: Path,
) -> None:
    """Verify WP-3 PostgreSQL 16 FK/CHECK constraints, single-use FOR UPDATE reset redemption, and session revocation."""
    from concurrent.futures import ThreadPoolExecutor
    from datetime import timedelta

    from app.db.models import PasswordResetRateLimitBucket, PasswordResetToken, utcnow
    from app.services.password_reset_delivery import InMemoryTestPasswordResetDeliveryAdapter

    pg_url = _create_isolated_pg_database(pg16_admin_url, "p0b_wp3_reset")
    bootstrap_pw = "Pg16Wp3BootstrapPassphrase#2026"
    settings = _make_pg_settings(tmp_path, pg_url, bootstrap_pw)
    adapter = InMemoryTestPasswordResetDeliveryAdapter()
    app = create_app(settings, password_reset_delivery_adapter=adapter)

    with TestClient(app) as client:
        tr_hdr_1 = _login(client, "translator@tmu.local", bootstrap_pw)
        tr_hdr_2 = _login(client, "translator@tmu.local", bootstrap_pw)

        # Native PostgreSQL 16 FK + CHECK constraints on `password_reset_tokens` & `password_reset_rate_limit_buckets`
        engine = create_db_engine(settings.database_url)
        try:
            with Session(engine) as db:
                now = utcnow()
                # Orphan user_id FK rejected by PostgreSQL 16
                db.add(
                    PasswordResetToken(
                        organisation_id=settings.default_org_id,
                        user_id=str(uuid.uuid4()),
                        token_hmac="c" * 64,
                        created_at=now,
                        expires_at=now + timedelta(minutes=30),
                    )
                )
                with pytest.raises(IntegrityError):
                    db.commit()
                db.rollback()

                # Negative counter rejected by PostgreSQL 16 `ck_pw_reset_rl_buckets_non_negative`
                db.add(
                    PasswordResetRateLimitBucket(
                        scope="ip",
                        bucket_key="d" * 64,
                        attempt_count=-1,
                        window_started_at=now,
                        expires_at=now + timedelta(minutes=30),
                    )
                )
                with pytest.raises(IntegrityError):
                    db.commit()
                db.rollback()
        finally:
            engine.dispose()

        # Concurrent single-use redemption on live PostgreSQL 16 (`SELECT ... FOR UPDATE` + conditional UPDATE)
        req = client.post(
            "/api/v1/auth/password-reset/request",
            json={"email": "translator@tmu.local"},
        )
        assert req.status_code == 200
        app.state.password_reset_outbox_worker.drain_now()
        tok = adapter.outbox[-1].raw_token
        barrier = threading.Barrier(6)

        def _redeem(i: int) -> tuple[int, str]:
            new_pw = f"Pg16ConcurrentWinnerPass#{i:02d}_Aurora!"
            tc = TestClient(app, raise_server_exceptions=False)
            barrier.wait(timeout=10)
            r = tc.post(
                "/api/v1/auth/password-reset/confirm",
                json={"token": tok, "new_password": new_pw},
            )
            return r.status_code, new_pw

        with ThreadPoolExecutor(max_workers=6) as pool:
            outcomes = list(pool.map(_redeem, range(6)))

        winners = [pw for status, pw in outcomes if status == 200]
        assert len(winners) == 1
        assert all(status == 400 for status, _ in outcomes if status != 200)

        # Both pre-reset sessions are immediately 401 on PostgreSQL 16
        assert client.get("/api/v1/auth/me", headers=tr_hdr_1).status_code == 401
        assert client.get("/api/v1/auth/me", headers=tr_hdr_2).status_code == 401

        # Authenticated password change revokes the session performing the change too
        fresh_hdr = _login(client, "translator@tmu.local", winners[0])
        chg = client.post(
            "/api/v1/auth/password/change",
            headers=fresh_hdr,
            json={
                "current_password": winners[0],
                "new_password": "Pg16PostResetChangedPassphrase#2026!",
            },
        )
        assert chg.status_code == 200
        assert chg.json()["reauthentication_required"] is True
        assert client.get("/api/v1/auth/me", headers=fresh_hdr).status_code == 401


def test_pg16_wp3_f03_orchestrated_lock_order_deadlock_and_cross_user_isolation(
    pg16_admin_url: str,
    tmp_path: Path,
) -> None:
    """Orchestrate conflicting WP-3 transactions on live PostgreSQL 16.2 (`WP3-F03`).

    Synchronizes racing PostgreSQL transactions right before acquiring `SELECT ... FROM users ... FOR UPDATE`
    using SQLAlchemy `before_cursor_execute` hooks to verify:
      1. Reset confirmation racing with a new reset request for the same account (zero deadlock;
         if reset request wins first and supersedes the token, confirmation fails 400; if
         confirmation wins first, new request mints a fresh post-reset token cleanly).
      2. Reset confirmation racing with authenticated password change for the same account
         (zero deadlock; exactly one operation wins and revokes all prior sessions).
      3. Two reset confirmations racing to redeem the same token (exactly one 200, one 400).
      4. Authenticated password change racing with reset request (zero deadlock; if password
         change runs second, pending reset token is revoked; if request runs second, new token
         is valid against the updated account).
      5. Cross-user concurrency: holding an active uncommitted PostgreSQL `SELECT ... FOR UPDATE`
         row lock on User A (`translator@tmu.local`) NEVER blocks reset request, outbox delivery,
         reset confirmation, or password change for User B (`reviewer@tmu.local`).
      6. Mid-transaction rollback leaves token, password hash, and sessions completely consistent.
    """
    from concurrent.futures import ThreadPoolExecutor
    import time
    from sqlalchemy import event
    from sqlalchemy.engine import Engine
    from sqlalchemy.exc import OperationalError

    from app.db.models import PasswordResetDeliveryOutbox, PasswordResetToken
    from app.security.auth import verify_password
    from app.services.password_reset_delivery import InMemoryTestPasswordResetDeliveryAdapter

    pg_url = _create_isolated_pg_database(pg16_admin_url, "p0b_wp3_f03_locks")
    bootstrap_pw = "Pg16F03BootstrapPassphrase#2026"
    settings = Settings(
        database_url=pg_url,
        storage_backend="local",
        storage_root=tmp_path / f"storage_{uuid.uuid4().hex[:6]}",
        require_authenticated_session=True,
        allow_dev_actor_header=False,
        default_demo_password=bootstrap_pw,
        password_reset_outbox_worker_enabled=False,
        password_reset_max_requests_per_email=50,
        password_reset_max_requests_per_email_ip=50,
        password_reset_max_requests_per_ip=100,
        password_reset_confirm_max_attempts_per_ip=100,
    )
    adapter = InMemoryTestPasswordResetDeliveryAdapter()
    app = create_app(settings, password_reset_delivery_adapter=adapter)

    with TestClient(app) as client:
        db_engine: Engine = app.state.db_manager.engine

        def _issue_and_drain(email: str) -> str:
            r = client.post("/api/v1/auth/password-reset/request", json={"email": email})
            assert r.status_code == 200
            app.state.password_reset_outbox_worker.drain_now()
            return adapter.outbox[-1].raw_token

        def _orchestrate_two_way_user_lock_race(
            fn_a,
            fn_b,
        ):
            sql_barrier = threading.Barrier(2)
            thread_ids: set[int] = set()
            seen_threads: set[int] = set()
            guard = threading.Lock()

            def _on_before_cursor(conn, cursor, statement, parameters, context, executemany):
                tid = threading.get_ident()
                with guard:
                    if tid not in thread_ids or tid in seen_threads:
                        return
                    norm_sql = " ".join(statement.upper().split())
                    if "FROM USERS" in norm_sql and "FOR UPDATE" in norm_sql and "FOR SHARE" not in norm_sql:
                        seen_threads.add(tid)
                        should_wait = True
                    else:
                        should_wait = False
                if should_wait:
                    try:
                        sql_barrier.wait(timeout=5.0)
                    except threading.BrokenBarrierError:
                        pass

            event.listen(db_engine, "before_cursor_execute", _on_before_cursor)
            start_gate = threading.Barrier(2)

            def _wrap(fn):
                tid = threading.get_ident()
                with guard:
                    thread_ids.add(tid)
                start_gate.wait(timeout=10.0)
                return fn()

            try:
                with ThreadPoolExecutor(max_workers=2) as pool:
                    fut_a = pool.submit(_wrap, fn_a)
                    fut_b = pool.submit(_wrap, fn_b)
                    return fut_a.result(timeout=20.0), fut_b.result(timeout=20.0)
            finally:
                event.remove(db_engine, "before_cursor_execute", _on_before_cursor)

        current_tr_pw = bootstrap_pw

        # ── Scenario 1: Reset confirmation racing with a new reset request (same account) ──
        for round_idx in range(3):
            tok_s1 = _issue_and_drain("translator@tmu.local")
            tr_sess = _login(client, "translator@tmu.local", current_tr_pw)
            cand_pw_s1 = f"Pg16F03_ConfirmVsReq_R{round_idx}#Solar!"

            def _do_confirm_s1():
                tc = TestClient(app, raise_server_exceptions=False)
                return tc.post(
                    "/api/v1/auth/password-reset/confirm",
                    json={"token": tok_s1, "new_password": cand_pw_s1},
                )

            def _do_request_s1():
                tc = TestClient(app, raise_server_exceptions=False)
                return tc.post(
                    "/api/v1/auth/password-reset/request",
                    json={"email": "translator@tmu.local"},
                )

            r_conf, r_req = _orchestrate_two_way_user_lock_race(_do_confirm_s1, _do_request_s1)
            # Zero PostgreSQL deadlocks (never 500 or 503)!
            assert r_req.status_code == 200
            assert r_conf.status_code in {200, 400}, (r_conf.status_code, r_conf.text)
            if r_conf.status_code == 200:
                current_tr_pw = cand_pw_s1
                assert client.get("/api/v1/auth/me", headers=tr_sess).status_code == 401
            else:
                # Request ran first and superseded `tok_s1` -> `tok_s1` cannot be redeemed!
                assert (
                    client.post(
                        "/api/v1/auth/password-reset/confirm",
                        json={"token": tok_s1, "new_password": cand_pw_s1},
                    ).status_code
                    == 400
                )
            app.state.password_reset_outbox_worker.drain_now()

        # ── Scenario 2: Reset confirmation racing with authenticated password change ──
        for round_idx in range(3):
            tok_s2 = _issue_and_drain("translator@tmu.local")
            chg_hdr = _login(client, "translator@tmu.local", current_tr_pw)
            sib_hdr = _login(client, "translator@tmu.local", current_tr_pw)
            conf_pw = f"Pg16F03_ConfVsChg_ConfirmR{round_idx}#Luna!"
            chg_pw = f"Pg16F03_ConfVsChg_ChangeR{round_idx}#Terra!"
            prior_pw = current_tr_pw

            def _do_confirm_s2():
                tc = TestClient(app, raise_server_exceptions=False)
                return tc.post(
                    "/api/v1/auth/password-reset/confirm",
                    json={"token": tok_s2, "new_password": conf_pw},
                )

            def _do_change_s2():
                tc = TestClient(app, raise_server_exceptions=False)
                return tc.post(
                    "/api/v1/auth/password/change",
                    headers=chg_hdr,
                    json={"current_password": prior_pw, "new_password": chg_pw},
                )

            r_conf, r_chg = _orchestrate_two_way_user_lock_race(_do_confirm_s2, _do_change_s2)
            # Conflicting operations: BOTH revoke each other's prerequisites under canonical `User` lock,
            # so AT MOST ONE (and here EXACTLY ONE) wins with 200 and the loser fails 400/401 — zero 500/503!
            statuses = (r_conf.status_code, r_chg.status_code)
            assert statuses in {(200, 400), (200, 401), (400, 200)}, statuses
            if r_conf.status_code == 200:
                current_tr_pw = conf_pw
            else:
                current_tr_pw = chg_pw
            # All prior sessions revoked regardless of which operation won
            assert client.get("/api/v1/auth/me", headers=chg_hdr).status_code == 401
            assert client.get("/api/v1/auth/me", headers=sib_hdr).status_code == 401
            with Session(db_engine) as chk_db:
                u_row = chk_db.get(User, settings.default_translator_id)
                assert u_row is not None
                assert verify_password(current_tr_pw, u_row.password_hash) is True

        # ── Scenario 3: Two reset confirmations racing to redeem the EXACT SAME token ──
        tok_s3 = _issue_and_drain("translator@tmu.local")
        s3_hdr = _login(client, "translator@tmu.local", current_tr_pw)
        pw_s3_a = "Pg16F03_DoubleConfirm_Alpha#2026!"
        pw_s3_b = "Pg16F03_DoubleConfirm_Bravo#2026!"

        r_c1, r_c2 = _orchestrate_two_way_user_lock_race(
            lambda: TestClient(app, raise_server_exceptions=False).post(
                "/api/v1/auth/password-reset/confirm",
                json={"token": tok_s3, "new_password": pw_s3_a},
            ),
            lambda: TestClient(app, raise_server_exceptions=False).post(
                "/api/v1/auth/password-reset/confirm",
                json={"token": tok_s3, "new_password": pw_s3_b},
            ),
        )
        assert sorted([r_c1.status_code, r_c2.status_code]) == [200, 400]
        current_tr_pw = pw_s3_a if r_c1.status_code == 200 else pw_s3_b
        loser_s3_pw = pw_s3_b if r_c1.status_code == 200 else pw_s3_a
        assert client.get("/api/v1/auth/me", headers=s3_hdr).status_code == 401
        with Session(db_engine) as chk_db:
            u_row = chk_db.get(User, settings.default_translator_id)
            assert u_row is not None
            assert verify_password(current_tr_pw, u_row.password_hash) is True
            assert verify_password(loser_s3_pw, u_row.password_hash) is False

        # ── Scenario 4: Password change racing with reset request (same account) ──
        s4_hdr = _login(client, "translator@tmu.local", current_tr_pw)
        pw_s4 = "Pg16F03_ChangeVsRequest_Winner#2026!"
        prior_s4_pw = current_tr_pw
        before_outbox_len = len(adapter.outbox)

        r_chg4, r_req4 = _orchestrate_two_way_user_lock_race(
            lambda: TestClient(app, raise_server_exceptions=False).post(
                "/api/v1/auth/password/change",
                headers=s4_hdr,
                json={"current_password": prior_s4_pw, "new_password": pw_s4},
            ),
            lambda: TestClient(app, raise_server_exceptions=False).post(
                "/api/v1/auth/password-reset/request",
                json={"email": "translator@tmu.local"},
            ),
        )
        assert r_chg4.status_code == 200
        assert r_req4.status_code == 200
        current_tr_pw = pw_s4
        assert client.get("/api/v1/auth/me", headers=s4_hdr).status_code == 401
        app.state.password_reset_outbox_worker.drain_now()
        if len(adapter.outbox) == before_outbox_len:
            # Request ran BEFORE password change -> password change revoked the token & cancelled outbox!
            with Session(db_engine) as chk_db:
                active_left = chk_db.scalars(
                    select(PasswordResetToken).where(
                        PasswordResetToken.user_id == settings.default_translator_id,
                        PasswordResetToken.consumed_at.is_(None),
                        PasswordResetToken.revoked_at.is_(None),
                    )
                ).all()
                assert len(active_left) == 0
        else:
            # Request ran AFTER password change -> newly minted token is valid & active
            assert len(adapter.outbox) == before_outbox_len + 1

        # ── Scenario 5: Different users NEVER serialize behind each other's locks ──
        # Hold an explicit uncommitted `SELECT ... FOR UPDATE` on `translator@tmu.local` in PG16
        # while `reviewer@tmu.local` executes full reset request + outbox drain + confirm + password change!
        with db_engine.connect() as lock_conn:
            trans = lock_conn.begin()
            try:
                locked_id = lock_conn.execute(
                    text("SELECT id FROM users WHERE id = :uid FOR UPDATE"),
                    {"uid": settings.default_translator_id},
                ).scalar_one()
                assert locked_id == settings.default_translator_id

                t0 = time.perf_counter()
                rv_sess = _login(client, "reviewer@tmu.local", bootstrap_pw)
                rv_tok = _issue_and_drain("reviewer@tmu.local")
                rv_pw_1 = "Pg16CrossUserReviewerResetPw#2026!"
                rv_conf = client.post(
                    "/api/v1/auth/password-reset/confirm",
                    json={"token": rv_tok, "new_password": rv_pw_1},
                )
                assert rv_conf.status_code == 200
                assert client.get("/api/v1/auth/me", headers=rv_sess).status_code == 401

                rv_sess_2 = _login(client, "reviewer@tmu.local", rv_pw_1)
                rv_pw_2 = "Pg16CrossUserReviewerChangedPw#2026!"
                rv_chg = client.post(
                    "/api/v1/auth/password/change",
                    headers=rv_sess_2,
                    json={"current_password": rv_pw_1, "new_password": rv_pw_2},
                )
                assert rv_chg.status_code == 200
                elapsed_s = time.perf_counter() - t0
                assert elapsed_s < 5.0  # Completed without blocking on User A's row lock!
            finally:
                trans.rollback()

        # ── Scenario 6: Mid-transaction PostgreSQL rollback leaves consistent state ──
        tok_rb = _issue_and_drain("translator@tmu.local")
        rb_hdr = _login(client, "translator@tmu.local", current_tr_pw)

        def _boom_on_session_revoke(conn, cursor, statement, parameters, context, executemany):
            norm = " ".join(statement.upper().split())
            if norm.startswith("UPDATE USER_SESSIONS"):
                raise OperationalError(statement, {}, Exception("injected pg16 mid-tx failure"))

        event.listen(db_engine, "before_cursor_execute", _boom_on_session_revoke)
        try:
            rb_resp = client.post(
                "/api/v1/auth/password-reset/confirm",
                json={"token": tok_rb, "new_password": "Pg16RollbackShouldNotPersist#2026!"},
            )
            assert rb_resp.status_code == 503
        finally:
            event.remove(db_engine, "before_cursor_execute", _boom_on_session_revoke)

        # Session still live, prior password still active, and `tok_rb` was NOT consumed!
        assert client.get("/api/v1/auth/me", headers=rb_hdr).status_code == 200
        ok_after_rb = client.post(
            "/api/v1/auth/password-reset/confirm",
            json={"token": tok_rb, "new_password": "Pg16RecoveredAfterRollback#2026!"},
        )
        assert ok_after_rb.status_code == 200
        assert client.get("/api/v1/auth/me", headers=rb_hdr).status_code == 401
        with Session(db_engine) as chk_db:
            pending_ob = chk_db.scalars(
                select(PasswordResetDeliveryOutbox).where(
                    PasswordResetDeliveryOutbox.envelope_ciphertext.is_not(None)
                )
            ).all()
            assert len(pending_ob) == 0


def test_pg16_wp3_f04_orchestrated_retention_cleanup_lock_hierarchy_and_races(
    pg16_admin_url: str,
    tmp_path: Path,
) -> None:
    """Verify WP3-F04 on live PostgreSQL 16.2: canonical cleanup lock hierarchy & all 5 race scenarios."""
    from concurrent.futures import ThreadPoolExecutor
    from datetime import datetime, timedelta
    import re
    import time
    from sqlalchemy import event
    from sqlalchemy.orm import undefer
    from app.db.models import (
        PasswordResetDeliveryOutbox,
        PasswordResetRateLimitBucket,
        PasswordResetToken,
        utcnow,
    )
    from app.security.auth import verify_password
    from app.services.password_reset_delivery import InMemoryTestPasswordResetDeliveryAdapter
    from app.services.password_reset_outbox import (
        encrypt_outbox_envelope,
        process_password_reset_outbox_batch,
    )
    from app.services.password_reset_service import (
        compute_reset_token_hmac,
        generate_raw_reset_token,
        purge_expired_password_reset_records,
        run_password_reset_maintenance_cleanup,
    )

    db_url = _create_isolated_pg_database(pg16_admin_url, "p0b_wp3_f04_locks")
    bootstrap_pw = "Pg16Wp3F04BootstrapPassphrase!2026"
    adapter = InMemoryTestPasswordResetDeliveryAdapter()
    settings = Settings(
        database_url=db_url,
        storage_backend="local",
        storage_root=tmp_path / f"storage_wp3_f04_{uuid.uuid4().hex[:6]}",
        require_authenticated_session=True,
        allow_dev_actor_header=False,
        session_secret="pg16-wp3-f04-session-secret-0123456789abcdef0123456789",
        password_reset_hmac_secret="pg16-wp3-f04-reset-hmac-secret-0123456789abcdef0123456789",
        password_reset_outbox_secret="pg16-wp3-f04-outbox-aead-secret-0123456789abcdef0123456789",
        default_demo_password=bootstrap_pw,
        password_reset_delivery_backend="memory_test",
        password_reset_outbox_worker_enabled=False,
        password_reset_max_active_tokens_per_user=3,
        password_reset_retention_seconds=3600,
        password_reset_cleanup_batch_size=10,
        password_reset_max_requests_per_email=50,
        password_reset_max_requests_per_email_ip=50,
        password_reset_max_requests_per_ip=100,
        password_reset_confirm_max_attempts_per_ip=100,
    )
    app = create_app(settings, password_reset_delivery_adapter=adapter)

    # Canonical hierarchy table levels (WP-3 + WP-4 unified hierarchy):
    table_levels = {
        "password_reset_rate_limit_buckets": 1,
        "mfa_rate_limit_buckets": 1,
        "users": 2,
        "mfa_login_challenges": 3,
        "mfa_step_up_grants": 4,
        "user_mfa_authenticators": 5,
        "user_mfa_recovery_codes": 6,
        "user_sessions": 7,
        "user_session_mfa_states": 8,
        "password_reset_tokens": 9,
        "password_reset_delivery_outbox": 10,
        "organisation_mfa_policies": 11,
    }
    lock_stmt_patterns: list[tuple[re.Pattern[str], str]] = [
        (
            re.compile(
                rf"\bSELECT\b.+\bFROM\s+{tbl}\b.+\bFOR\s+UPDATE\b",
                re.IGNORECASE | re.DOTALL,
            ),
            tbl,
        )
        for tbl in table_levels
    ] + [
        (
            re.compile(
                rf"^\s*(?:INSERT\s+INTO|UPDATE|DELETE\s+FROM)\s+{tbl}\b",
                re.IGNORECASE,
            ),
            tbl,
        )
        for tbl in table_levels
    ]

    auditor_lock = threading.Lock()
    conn_locked_tables: dict[int, dict[str, int]] = {}
    conn_sql_history: dict[int, list[str]] = {}
    hierarchy_violations: list[str] = []
    deadlock_errors: list[str] = []

    def _audit_sql_lock_order(conn, cursor, statement, parameters, context, executemany):
        cid = id(conn.connection.dbapi_connection)
        norm = " ".join(statement.strip().split())
        matched_tbl: str | None = None
        for pat, tbl in lock_stmt_patterns:
            if pat.search(norm):
                # Ignore `FOR SHARE` read locks from `revalidate_live_actor` (rolled back before write tx)
                if "FOR SHARE" in norm.upper():
                    continue
                matched_tbl = tbl
                break
        if matched_tbl is None:
            return
        lvl = table_levels[matched_tbl]
        with auditor_lock:
            held = conn_locked_tables.setdefault(cid, {})
            hist = conn_sql_history.setdefault(cid, [])
            hist.append(f"[L{lvl}:{matched_tbl}] {norm[:140]}")
            if matched_tbl not in held:
                max_prev = max(held.values(), default=0)
                if lvl < max_prev:
                    hierarchy_violations.append(
                        f"Lock-order inversion on conn={cid}: acquired L{lvl} ({matched_tbl}) "
                        f"after holding {held}; trace={hist}"
                    )
                held[matched_tbl] = lvl

    def _clear_conn_locks(conn) -> None:
        raw_dbapi = getattr(getattr(conn, "connection", None), "dbapi_connection", conn)
        with auditor_lock:
            conn_locked_tables.pop(id(raw_dbapi), None)
            conn_sql_history.pop(id(raw_dbapi), None)

    def _on_handle_error(exception_context) -> None:
        orig = getattr(exception_context, "original_exception", None)
        msg = f"{type(orig).__name__}: {orig}"
        if "deadlock" in msg.lower() or "40p01" in msg.lower():
            with auditor_lock:
                deadlock_errors.append(msg)

    def _seed_token_and_outbox(
        db: Session,
        *,
        user_id: str,
        org_id: str,
        email: str,
        created_at: datetime,
        expires_at: datetime,
        outbox_status: str = "pending",
        consumed_at: datetime | None = None,
        revoked_at: datetime | None = None,
        revoked_reason: str | None = None,
        lease_owner: str | None = None,
        lease_expires_at: datetime | None = None,
        updated_at: datetime | None = None,
    ) -> tuple[str, str, str]:
        raw_tok = generate_raw_reset_token()
        tok_id = str(uuid.uuid4())
        ob_id = str(uuid.uuid4())
        tok_row = PasswordResetToken(
            id=tok_id,
            organisation_id=org_id,
            user_id=user_id,
            token_hmac=compute_reset_token_hmac(raw_tok, settings),
            created_at=created_at,
            expires_at=expires_at,
            consumed_at=consumed_at,
            revoked_at=revoked_at,
            revoked_reason=revoked_reason,
        )
        db.add(tok_row)
        db.flush()
        if outbox_status in ("pending", "processing"):
            nonce, ct = encrypt_outbox_envelope(
                settings,
                outbox_id=ob_id,
                token_id=tok_id,
                organisation_id=org_id,
                user_id=user_id,
                raw_token=raw_tok,
                recipient_email=email,
                recipient_display_name="PG16 Test User",
            )
        else:
            nonce, ct = None, None
        ob_row = PasswordResetDeliveryOutbox(
            id=ob_id,
            token_id=tok_id,
            organisation_id=org_id,
            user_id=user_id,
            status=outbox_status,
            envelope_nonce=nonce,
            envelope_ciphertext=ct,
            attempt_count=1 if outbox_status == "processing" else 0,
            max_attempts=3,
            available_at=created_at,
            lease_owner=lease_owner,
            lease_expires_at=lease_expires_at,
            expires_at=expires_at,
            created_at=created_at,
            updated_at=updated_at or created_at,
        )
        db.add(ob_row)
        db.flush()
        return raw_tok, tok_id, ob_id

    with TestClient(app) as client:
        db_engine = app.state.db_manager.engine
        sess_factory = app.state.db_manager.session_factory
        event.listen(db_engine, "before_cursor_execute", _audit_sql_lock_order)
        event.listen(db_engine, "commit", _clear_conn_locks)
        event.listen(db_engine, "rollback", _clear_conn_locks)
        event.listen(db_engine, "handle_error", _on_handle_error)

        try:
            def _race_on_user_for_update(
                fn_a: Callable[[], object],
                fn_b: Callable[[], object],
            ) -> tuple[object, object]:
                tx_barrier = threading.Barrier(2)
                seen_threads: set[int] = set()
                seen_lock = threading.Lock()

                def _sync_user_lock(conn, cursor, statement, parameters, context, executemany):
                    tid = threading.get_ident()
                    norm = " ".join(statement.upper().split())
                    if "FROM USERS" in norm and "FOR UPDATE" in norm and "FOR SHARE" not in norm:
                        should_wait = False
                        with seen_lock:
                            if tid not in seen_threads and len(seen_threads) < 2:
                                seen_threads.add(tid)
                                should_wait = True
                        if should_wait:
                            try:
                                tx_barrier.wait(timeout=5.0)
                            except threading.BrokenBarrierError:
                                pass

                event.listen(db_engine, "before_cursor_execute", _sync_user_lock)
                try:
                    with ThreadPoolExecutor(max_workers=2) as pool:
                        fa = pool.submit(fn_a)
                        fb = pool.submit(fn_b)
                        return fa.result(timeout=20), fb.result(timeout=20)
                finally:
                    event.remove(db_engine, "before_cursor_execute", _sync_user_lock)

            # ── Scenario 1: Cleanup vs. Outbox Worker on the SAME expired pending/processing records ──
            now_s1 = utcnow()
            with Session(db_engine) as seed_db:
                _, s1_tok_pend, s1_ob_pend = _seed_token_and_outbox(
                    seed_db,
                    user_id=settings.default_translator_id,
                    org_id=settings.default_org_id,
                    email="translator@tmu.local",
                    created_at=now_s1 - timedelta(minutes=45),
                    expires_at=now_s1 - timedelta(minutes=5),
                    outbox_status="pending",
                )
                _, s1_tok_proc, s1_ob_proc = _seed_token_and_outbox(
                    seed_db,
                    user_id=settings.default_translator_id,
                    org_id=settings.default_org_id,
                    email="translator@tmu.local",
                    created_at=now_s1 - timedelta(minutes=50),
                    expires_at=now_s1 - timedelta(minutes=10),
                    outbox_status="processing",
                    lease_owner="stale-crashed-worker",
                    lease_expires_at=now_s1 - timedelta(minutes=2),
                )
                seed_db.commit()

            def _run_s1_worker():
                return process_password_reset_outbox_batch(
                    sess_factory,
                    settings,
                    adapter,
                    worker_id="s1-live-worker",
                )

            def _run_s1_cleanup():
                with sess_factory() as clean_s:
                    res = purge_expired_password_reset_records(clean_s, settings, force=True)
                    clean_s.commit()
                    return res

            w_res_s1, c_res_s1 = _race_on_user_for_update(_run_s1_worker, _run_s1_cleanup)
            assert len(adapter.outbox) == 0
            assert c_res_s1 == {"purged_tokens": 0, "purged_buckets": 0, "purged_outbox": 0}
            with Session(db_engine) as chk_db:
                for tid, oid in ((s1_tok_pend, s1_ob_pend), (s1_tok_proc, s1_ob_proc)):
                    t_row = chk_db.get(PasswordResetToken, tid)
                    o_row = chk_db.scalars(
                        select(PasswordResetDeliveryOutbox)
                        .options(
                            undefer(PasswordResetDeliveryOutbox.envelope_nonce),
                            undefer(PasswordResetDeliveryOutbox.envelope_ciphertext),
                        )
                        .where(PasswordResetDeliveryOutbox.id == oid)
                    ).one()
                    assert t_row is not None and t_row.revoked_reason == "expired"
                    assert o_row.status == "expired"
                    assert o_row.envelope_nonce is None
                    assert o_row.envelope_ciphertext is None

            # ── Scenario 2: Cleanup vs. Password-Reset Request (same account with expired + active records) ──
            now_s2 = utcnow()
            with Session(db_engine) as seed_db:
                # Expired RL bucket (should be deleted) + active RL bucket (MUST NOT be deleted)
                stale_bkt_id = str(uuid.uuid4())
                live_bkt_id = str(uuid.uuid4())
                seed_db.add_all(
                    [
                        PasswordResetRateLimitBucket(
                            id=stale_bkt_id,
                            scope="ip",
                            bucket_key="a" * 64,
                            attempt_count=2,
                            window_started_at=now_s2 - timedelta(hours=3),
                            expires_at=now_s2 - timedelta(minutes=15),
                        ),
                        PasswordResetRateLimitBucket(
                            id=live_bkt_id,
                            scope="ip",
                            bucket_key="b" * 64,
                            attempt_count=1,
                            window_started_at=now_s2,
                            expires_at=now_s2 + timedelta(hours=1),
                        ),
                    ]
                )
                seed_db.flush()
                # Retention-stale token + terminal outbox (should be deleted)
                _, s2_stale_tok, s2_stale_ob = _seed_token_and_outbox(
                    seed_db,
                    user_id=settings.default_translator_id,
                    org_id=settings.default_org_id,
                    email="translator@tmu.local",
                    created_at=now_s2 - timedelta(hours=4),
                    expires_at=now_s2 - timedelta(hours=3),
                    outbox_status="sent",
                    consumed_at=now_s2 - timedelta(hours=3, minutes=30),
                    updated_at=now_s2 - timedelta(hours=3),
                )
                # Active unconsumed token + pending outbox (MUST NOT be deleted; max_active=3 keeps it active!)
                _, s2_active_tok, s2_active_ob = _seed_token_and_outbox(
                    seed_db,
                    user_id=settings.default_translator_id,
                    org_id=settings.default_org_id,
                    email="translator@tmu.local",
                    created_at=now_s2 - timedelta(minutes=2),
                    expires_at=now_s2 + timedelta(minutes=28),
                    outbox_status="pending",
                )
                seed_db.commit()

            def _run_s2_cleanup():
                with sess_factory() as clean_s:
                    res = purge_expired_password_reset_records(clean_s, settings, force=True)
                    clean_s.commit()
                    return res

            def _run_s2_request():
                return TestClient(app, raise_server_exceptions=False).post(
                    "/api/v1/auth/password-reset/request",
                    json={"email": "translator@tmu.local"},
                )

            c_res_s2, req_res_s2 = _race_on_user_for_update(_run_s2_cleanup, _run_s2_request)
            assert req_res_s2.status_code == 200
            assert c_res_s2["purged_tokens"] >= 1
            assert c_res_s2["purged_outbox"] >= 1
            assert c_res_s2["purged_buckets"] == 1

            with Session(db_engine) as chk_db:
                assert chk_db.get(PasswordResetToken, s2_stale_tok) is None
                assert chk_db.get(PasswordResetDeliveryOutbox, s2_stale_ob) is None
                assert chk_db.get(PasswordResetRateLimitBucket, stale_bkt_id) is None
                assert chk_db.get(PasswordResetRateLimitBucket, live_bkt_id) is not None
                # Both the pre-existing active token AND the newly requested token + outbox are intact!
                active_toks = chk_db.scalars(
                    select(PasswordResetToken).where(
                        PasswordResetToken.user_id == settings.default_translator_id,
                        PasswordResetToken.consumed_at.is_(None),
                        PasswordResetToken.revoked_at.is_(None),
                    )
                ).all()
                assert len(active_toks) == 2
                assert s2_active_tok in {t.id for t in active_toks}

            drain_s2 = app.state.password_reset_outbox_worker.drain_now()
            assert drain_s2.sent == 2
            assert len(adapter.outbox) == 2
            adapter.clear()

            # ── Scenario 3: Cleanup vs. Reset Confirmation (beyond retention boundary & active sibling) ──
            tr_sess_s3 = _login(client, "translator@tmu.local", bootstrap_pw)
            now_s3 = utcnow()
            with Session(db_engine) as seed_db:
                raw_past_ret, s3_past_tok, s3_past_ob = _seed_token_and_outbox(
                    seed_db,
                    user_id=settings.default_translator_id,
                    org_id=settings.default_org_id,
                    email="translator@tmu.local",
                    created_at=now_s3 - timedelta(hours=3),
                    expires_at=now_s3 - timedelta(hours=2),
                    outbox_status="expired",
                    updated_at=now_s3 - timedelta(hours=2),
                )
                seed_db.commit()

            # 3A: Confirming a token beyond the retention boundary while cleanup deletes it
            c_res_3a, conf_3a = _race_on_user_for_update(
                lambda: run_password_reset_maintenance_cleanup(
                    sess_factory,
                    settings,
                    force=True,
                    skip_locked_users=False,
                ),
                lambda: TestClient(app, raise_server_exceptions=False).post(
                    "/api/v1/auth/password-reset/confirm",
                    json={
                        "token": raw_past_ret,
                        "new_password": "Pg16S3ExpiredCannotRedeem#2026!",
                    },
                ),
            )
            assert conf_3a.status_code == 400
            # Session and password hash were NOT mutated!
            assert client.get("/api/v1/auth/me", headers=tr_sess_s3).status_code == 200
            with Session(db_engine) as chk_db:
                assert chk_db.get(PasswordResetToken, s3_past_tok) is None
                assert chk_db.get(PasswordResetDeliveryOutbox, s3_past_ob) is None

            # 3B: Confirming a valid live token (`User -> UserSession -> Token -> Outbox`) while
            # cleanup concurrently purges stale sibling records (`User -> Token -> Outbox`)
            now_s3b = utcnow()
            with Session(db_engine) as seed_db:
                _, s3b_stale_tok, s3b_stale_ob = _seed_token_and_outbox(
                    seed_db,
                    user_id=settings.default_translator_id,
                    org_id=settings.default_org_id,
                    email="translator@tmu.local",
                    created_at=now_s3b - timedelta(hours=4),
                    expires_at=now_s3b - timedelta(hours=3),
                    outbox_status="cancelled",
                    revoked_at=now_s3b - timedelta(hours=3),
                    revoked_reason="superseded",
                    updated_at=now_s3b - timedelta(hours=3),
                )
                raw_live_s3b, s3b_live_tok, _ = _seed_token_and_outbox(
                    seed_db,
                    user_id=settings.default_translator_id,
                    org_id=settings.default_org_id,
                    email="translator@tmu.local",
                    created_at=now_s3b - timedelta(minutes=1),
                    expires_at=now_s3b + timedelta(minutes=29),
                    outbox_status="sent",
                )
                seed_db.commit()

            new_tr_pw_s3b = "Pg16S3LiveConfirmWinnerPass#2026!"
            c_res_3b, conf_3b = _race_on_user_for_update(
                lambda: run_password_reset_maintenance_cleanup(
                    sess_factory,
                    settings,
                    force=True,
                    skip_locked_users=False,
                ),
                lambda: TestClient(app, raise_server_exceptions=False).post(
                    "/api/v1/auth/password-reset/confirm",
                    json={"token": raw_live_s3b, "new_password": new_tr_pw_s3b},
                ),
            )
            assert conf_3b.status_code == 200
            assert client.get("/api/v1/auth/me", headers=tr_sess_s3).status_code == 401
            with Session(db_engine) as chk_db:
                assert chk_db.get(PasswordResetToken, s3b_stale_tok) is None
                assert chk_db.get(PasswordResetDeliveryOutbox, s3b_stale_ob) is None
                live_after = chk_db.get(PasswordResetToken, s3b_live_tok)
                assert live_after is not None and live_after.consumed_at is not None
                u_tr = chk_db.get(User, settings.default_translator_id)
                assert u_tr is not None and verify_password(new_tr_pw_s3b, u_tr.password_hash)

            # ── Scenario 4: Cleanup vs. Two Concurrent Outbox Workers ──
            adapter.clear()
            now_s4 = utcnow()
            with Session(db_engine) as seed_db:
                # Valid deliverable items across 2 accounts
                _, s4_valid_tok_1, _ = _seed_token_and_outbox(
                    seed_db,
                    user_id=settings.default_pm_id,
                    org_id=settings.default_org_id,
                    email="pm@tmu.local",
                    created_at=now_s4 - timedelta(seconds=30),
                    expires_at=now_s4 + timedelta(minutes=29),
                    outbox_status="pending",
                )
                _, s4_valid_tok_2, _ = _seed_token_and_outbox(
                    seed_db,
                    user_id=settings.default_client_id,
                    org_id=settings.default_org_id,
                    email="client@tmu.local",
                    created_at=now_s4 - timedelta(seconds=30),
                    expires_at=now_s4 + timedelta(minutes=29),
                    outbox_status="pending",
                )
                # Overdue pending item + retention-stale item on the SAME accounts
                _, s4_overdue_tok, s4_overdue_ob = _seed_token_and_outbox(
                    seed_db,
                    user_id=settings.default_pm_id,
                    org_id=settings.default_org_id,
                    email="pm@tmu.local",
                    created_at=now_s4 - timedelta(minutes=45),
                    expires_at=now_s4 - timedelta(minutes=5),
                    outbox_status="pending",
                )
                _, s4_stale_tok, s4_stale_ob = _seed_token_and_outbox(
                    seed_db,
                    user_id=settings.default_client_id,
                    org_id=settings.default_org_id,
                    email="client@tmu.local",
                    created_at=now_s4 - timedelta(hours=5),
                    expires_at=now_s4 - timedelta(hours=4),
                    outbox_status="sent",
                    updated_at=now_s4 - timedelta(hours=4),
                )
                seed_db.commit()

            barrier_s4 = threading.Barrier(3)

            def _s4_worker(wid: str):
                barrier_s4.wait(timeout=10.0)
                return process_password_reset_outbox_batch(
                    sess_factory,
                    settings,
                    adapter,
                    worker_id=wid,
                )

            def _s4_cleanup():
                barrier_s4.wait(timeout=10.0)
                return run_password_reset_maintenance_cleanup(
                    sess_factory,
                    settings,
                    force=True,
                    skip_locked_users=False,
                )

            with ThreadPoolExecutor(max_workers=3) as pool:
                fw1 = pool.submit(_s4_worker, "s4-worker-1")
                fw2 = pool.submit(_s4_worker, "s4-worker-2")
                fcl = pool.submit(_s4_cleanup)
                rw1, rw2, rcl = fw1.result(timeout=20), fw2.result(timeout=20), fcl.result(timeout=20)

            # Drain any item that had not yet run if contended, then verify exact single delivery!
            app.state.password_reset_outbox_worker.drain_now()
            assert len(adapter.outbox) == 2
            assert {m.recipient_email for m in adapter.outbox} == {
                "pm@tmu.local",
                "client@tmu.local",
            }
            with Session(db_engine) as chk_db:
                assert chk_db.get(PasswordResetToken, s4_stale_tok) is None
                assert chk_db.get(PasswordResetDeliveryOutbox, s4_stale_ob) is None
                ov_ob = chk_db.scalars(
                    select(PasswordResetDeliveryOutbox)
                    .options(undefer(PasswordResetDeliveryOutbox.envelope_ciphertext))
                    .where(PasswordResetDeliveryOutbox.id == s4_overdue_ob)
                ).one()
                assert ov_ob.status == "expired"
                assert ov_ob.envelope_ciphertext is None

            # ── Scenario 5: Cross-User Isolation Under Held `User` Row Lock ──
            adapter.clear()
            now_s5 = utcnow()
            with Session(db_engine) as seed_db:
                # Seed retention-stale records on BOTH `admin@tmu.local` (will be locked!) AND `reviewer@tmu.local`
                _, s5_adm_stale_tok, _ = _seed_token_and_outbox(
                    seed_db,
                    user_id=settings.default_admin_id,
                    org_id=settings.default_org_id,
                    email="admin@tmu.local",
                    created_at=now_s5 - timedelta(hours=4),
                    expires_at=now_s5 - timedelta(hours=3),
                    outbox_status="expired",
                    updated_at=now_s5 - timedelta(hours=3),
                )
                _, s5_rev_stale_tok, s5_rev_stale_ob = _seed_token_and_outbox(
                    seed_db,
                    user_id=settings.default_reviewer_id,
                    org_id=settings.default_org_id,
                    email="reviewer@tmu.local",
                    created_at=now_s5 - timedelta(hours=4),
                    expires_at=now_s5 - timedelta(hours=3),
                    outbox_status="expired",
                    updated_at=now_s5 - timedelta(hours=3),
                )
                seed_db.commit()

            with db_engine.connect() as hold_conn:
                hold_tx = hold_conn.begin()
                try:
                    held_uid = hold_conn.execute(
                        text("SELECT id FROM users WHERE id = :uid FOR UPDATE"),
                        {"uid": settings.default_admin_id},
                    ).scalar_one()
                    assert held_uid == settings.default_admin_id

                    t0 = time.perf_counter()
                    # Maintenance cleanup (`skip_locked_users=True`) cleans `reviewer@tmu.local`
                    # immediately while skipping locked `admin@tmu.local` without blocking!
                    maint_s5 = run_password_reset_maintenance_cleanup(
                        sess_factory,
                        settings,
                        force=True,
                        skip_locked_users=True,
                    )
                    assert maint_s5["purged_tokens"] >= 1
                    assert maint_s5["purged_outbox"] >= 1

                    # Complete password-reset lifecycle for `reviewer@tmu.local` while `admin` lock is STILL held!
                    rv_login = _login(client, "reviewer@tmu.local", bootstrap_pw)
                    assert (
                        client.post(
                            "/api/v1/auth/password-reset/request",
                            json={"email": "reviewer@tmu.local"},
                        ).status_code
                        == 200
                    )
                    app.state.password_reset_outbox_worker.drain_now()
                    assert len(adapter.outbox) == 1
                    rv_tok_s5 = adapter.outbox[-1].raw_token
                    rv_new_pw = "Pg16S5CrossUserIsolatedPass#2026!"
                    assert (
                        client.post(
                            "/api/v1/auth/password-reset/confirm",
                            json={"token": rv_tok_s5, "new_password": rv_new_pw},
                        ).status_code
                        == 200
                    )
                    assert client.get("/api/v1/auth/me", headers=rv_login).status_code == 401
                    assert _login(client, "reviewer@tmu.local", rv_new_pw)["Authorization"]
                    elapsed_s5 = time.perf_counter() - t0
                    assert elapsed_s5 < 5.0

                    with Session(db_engine) as chk_db:
                        # Reviewer's stale records were cleaned; locked Admin's stale record was safely deferred
                        assert chk_db.get(PasswordResetToken, s5_rev_stale_tok) is None
                        assert chk_db.get(PasswordResetDeliveryOutbox, s5_rev_stale_ob) is None
                        assert chk_db.get(PasswordResetToken, s5_adm_stale_tok) is not None
                finally:
                    hold_tx.rollback()

            # Once `admin@tmu.local`'s lock is released, the next sweep cleans `s5_adm_stale_tok` cleanly!
            post_hold_maint = run_password_reset_maintenance_cleanup(
                sess_factory,
                settings,
                force=True,
            )
            assert post_hold_maint["purged_tokens"] >= 1
            with Session(db_engine) as chk_db:
                assert chk_db.get(PasswordResetToken, s5_adm_stale_tok) is None

            # Verify ZERO SQL lock-hierarchy inversions and ZERO PostgreSQL deadlocks across the entire run!
            assert deadlock_errors == []
            assert hierarchy_violations == []
        finally:
            event.remove(db_engine, "before_cursor_execute", _audit_sql_lock_order)
            event.remove(db_engine, "commit", _clear_conn_locks)
            event.remove(db_engine, "rollback", _clear_conn_locks)
            event.remove(db_engine, "handle_error", _on_handle_error)


def test_pg16_wp3_f05_live_deadlock_40p01_surfaced_across_cleanup_worker_and_cli(
    pg16_admin_url: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """WP3-F05 on live PostgreSQL 16.2: genuine `DeadlockDetected` (`SQLSTATE 40P01`) is surfaced, logged sanitized, and fails `--once`."""
    from contextlib import contextmanager
    from datetime import datetime, timedelta
    import logging

    import psycopg
    import psycopg.errors
    from sqlalchemy import event
    from sqlalchemy.exc import OperationalError
    from sqlalchemy.orm import undefer

    import app.services.password_reset_outbox as outbox_mod
    from app.db.models import (
        PasswordResetDeliveryOutbox,
        PasswordResetToken,
        utcnow,
    )
    from app.services.password_reset_delivery import InMemoryTestPasswordResetDeliveryAdapter
    from app.services.password_reset_outbox import (
        PasswordResetOutboxWorker,
        encrypt_outbox_envelope,
    )
    from app.services.password_reset_service import (
        compute_reset_token_hmac,
        run_password_reset_maintenance_cleanup,
    )

    db_url = _create_isolated_pg_database(pg16_admin_url, "p0b_wp3_f05_deadlock")
    raw_pg_dsn = (
        "postgresql://" + db_url.split("://", 1)[1]
        if db_url.startswith("postgresql+psycopg://")
        else db_url
    )
    bootstrap_pw = "Pg16Wp3F05BootstrapPassphrase!2026"
    SECRET_PG_RAW_TOKEN = "tmucat_pwr_Pg16LiveDeadlockSecretSentinel999777"
    SECRET_PG_EMAIL = "admin@tmu.local"

    adapter = InMemoryTestPasswordResetDeliveryAdapter()
    settings = Settings(
        environment="development",
        database_url=db_url,
        storage_backend="local",
        storage_root=tmp_path / f"storage_wp3_f05_{uuid.uuid4().hex[:6]}",
        require_authenticated_session=True,
        allow_dev_actor_header=False,
        session_secret="pg16-wp3-f05-session-secret-0123456789abcdef0123456789",
        security_audit_hmac_secret="pg16-wp3-f05-audit-hmac-secret-0123456789abcdef0123456789",
        password_reset_hmac_secret="pg16-wp3-f05-reset-hmac-secret-0123456789abcdef0123456789",
        password_reset_outbox_secret="pg16-wp3-f05-outbox-aead-secret-0123456789abcdef0123456789",
        default_demo_password=bootstrap_pw,
        password_reset_delivery_backend="dev_safe_log",
        password_reset_outbox_worker_enabled=False,
        password_reset_retention_seconds=3600,
        password_reset_cleanup_batch_size=20,
    )
    app = create_app(settings, password_reset_delivery_adapter=adapter)

    with TestClient(app) as client:
        assert client.get("/api/v1/health").status_code == 200
        db_engine = app.state.db_manager.engine
        sess_factory = app.state.db_manager.session_factory
        now: datetime = utcnow()

        with Session(db_engine) as lookup_db:
            admin_user = lookup_db.get(User, settings.default_admin_id)
            assert admin_user is not None
            org_id = admin_user.organisation_id

        admin_stale_tok_id = str(uuid.uuid4())
        admin_stale_ob_id = str(uuid.uuid4())
        admin_overdue_tok_id = str(uuid.uuid4())
        admin_overdue_ob_id = str(uuid.uuid4())
        trans_stale_tok_id = str(uuid.uuid4())
        trans_stale_ob_id = str(uuid.uuid4())

        nonce_ov, ct_ov = encrypt_outbox_envelope(
            settings,
            outbox_id=admin_overdue_ob_id,
            token_id=admin_overdue_tok_id,
            organisation_id=org_id,
            user_id=settings.default_admin_id,
            raw_token=SECRET_PG_RAW_TOKEN,
            recipient_email=SECRET_PG_EMAIL,
            recipient_display_name="Admin User",
        )

        with Session(db_engine) as seed_db:
            seed_db.add_all(
                [
                    PasswordResetToken(
                        id=admin_stale_tok_id,
                        organisation_id=org_id,
                        user_id=settings.default_admin_id,
                        token_hmac=compute_reset_token_hmac("tmucat_pwr_pg16_f05_admin_stale", settings),
                        expires_at=now - timedelta(hours=4),
                        revoked_at=now - timedelta(hours=4),
                        revoked_reason="expired",
                        created_at=now - timedelta(hours=5),
                    ),
                    PasswordResetToken(
                        id=admin_overdue_tok_id,
                        organisation_id=org_id,
                        user_id=settings.default_admin_id,
                        token_hmac=compute_reset_token_hmac(SECRET_PG_RAW_TOKEN, settings),
                        expires_at=now - timedelta(minutes=20),
                        created_at=now - timedelta(minutes=50),
                    ),
                    PasswordResetToken(
                        id=trans_stale_tok_id,
                        organisation_id=org_id,
                        user_id=settings.default_translator_id,
                        token_hmac=compute_reset_token_hmac("tmucat_pwr_pg16_f05_trans_stale", settings),
                        expires_at=now - timedelta(hours=4),
                        revoked_at=now - timedelta(hours=4),
                        revoked_reason="expired",
                        created_at=now - timedelta(hours=5),
                    ),
                ]
            )
            seed_db.flush()
            seed_db.add_all(
                [
                    PasswordResetDeliveryOutbox(
                        id=admin_stale_ob_id,
                        token_id=admin_stale_tok_id,
                        organisation_id=org_id,
                        user_id=settings.default_admin_id,
                        status="expired",
                        envelope_nonce=None,
                        envelope_ciphertext=None,
                        attempt_count=0,
                        max_attempts=3,
                        available_at=now - timedelta(hours=5),
                        expires_at=now - timedelta(hours=4),
                        created_at=now - timedelta(hours=5),
                        updated_at=now - timedelta(hours=4),
                    ),
                    PasswordResetDeliveryOutbox(
                        id=admin_overdue_ob_id,
                        token_id=admin_overdue_tok_id,
                        organisation_id=org_id,
                        user_id=settings.default_admin_id,
                        status="pending",
                        envelope_nonce=nonce_ov,
                        envelope_ciphertext=ct_ov,
                        attempt_count=0,
                        max_attempts=3,
                        available_at=now - timedelta(minutes=50),
                        expires_at=now - timedelta(minutes=20),
                        created_at=now - timedelta(minutes=50),
                        updated_at=now - timedelta(minutes=50),
                    ),
                    PasswordResetDeliveryOutbox(
                        id=trans_stale_ob_id,
                        token_id=trans_stale_tok_id,
                        organisation_id=org_id,
                        user_id=settings.default_translator_id,
                        status="sent",
                        envelope_nonce=None,
                        envelope_ciphertext=None,
                        attempt_count=1,
                        max_attempts=3,
                        available_at=now - timedelta(hours=5),
                        expires_at=now - timedelta(hours=4),
                        sent_at=now - timedelta(hours=5),
                        created_at=now - timedelta(hours=5),
                        updated_at=now - timedelta(hours=4),
                    ),
                ]
            )
            seed_db.commit()

        @contextmanager
        def _provoke_genuine_pg16_deadlock_on_admin(target_engine):
            """Deterministically close a real PostgreSQL 16.2 lock cycle (`40P01`) on `admin`'s cleanup tx."""
            maint_locked_admin_user_evt = threading.Event()
            rogue_waiting_on_admin_user_evt = threading.Event()
            stop_rogue_evt = threading.Event()
            hook_triggered = {"done": False}
            rogue_errors: list[BaseException] = []

            def _rogue_worker() -> None:
                try:
                    if not maint_locked_admin_user_evt.wait(timeout=10.0) or stop_rogue_evt.is_set():
                        return
                    with psycopg.connect(raw_pg_dsn, autocommit=False) as rogue_conn, psycopg.connect(
                        raw_pg_dsn, autocommit=True
                    ) as obs_conn:
                        with rogue_conn.cursor() as rcur:
                            rcur.execute("SET LOCAL deadlock_timeout = '10s'")
                            rcur.execute("SELECT pg_backend_pid()")
                            rogue_pid = rcur.fetchone()[0]
                            # Rogue out-of-band lock order: Outbox FIRST, then Users!
                            rcur.execute(
                                "SELECT id FROM password_reset_delivery_outbox WHERE id = %s FOR UPDATE",
                                (admin_stale_ob_id,),
                            )

                            def _watch_pg_locks() -> None:
                                deadline = time.monotonic() + 10.0
                                with obs_conn.cursor() as ocur:
                                    while time.monotonic() < deadline and not stop_rogue_evt.is_set():
                                        ocur.execute(
                                            "SELECT count(*) FROM pg_locks WHERE pid = %s AND NOT granted",
                                            (rogue_pid,),
                                        )
                                        if ocur.fetchone()[0] >= 1:
                                            rogue_waiting_on_admin_user_evt.set()
                                            return
                                        time.sleep(0.005)
                                rogue_waiting_on_admin_user_evt.set()

                            watcher = threading.Thread(target=_watch_pg_locks, daemon=True)
                            watcher.start()
                            # Blocks on `users(admin_id)` already held by maintenance `acct_session`!
                            rcur.execute(
                                "SELECT id FROM users WHERE id = %s FOR UPDATE",
                                (settings.default_admin_id,),
                            )
                            watcher.join(timeout=2.0)
                        rogue_conn.rollback()
                except BaseException as exc:  # pragma: no cover
                    rogue_errors.append(exc)
                    rogue_waiting_on_admin_user_evt.set()

            def _before_exec(conn, cursor, statement, parameters, context, executemany):
                if hook_triggered["done"]:
                    return
                sql_norm = " ".join(statement.lower().split())
                if (
                    "from password_reset_delivery_outbox" in sql_norm
                    and "for update" in sql_norm
                    and admin_stale_ob_id in str(parameters)
                ):
                    hook_triggered["done"] = True
                    cursor.execute("SET LOCAL deadlock_timeout = '50ms'")
                    maint_locked_admin_user_evt.set()
                    rogue_waiting_on_admin_user_evt.wait(timeout=10.0)

            rogue_thread = threading.Thread(target=_rogue_worker, daemon=True)
            rogue_thread.start()
            event.listen(target_engine, "before_cursor_execute", _before_exec)
            try:
                yield rogue_errors
            finally:
                stop_rogue_evt.set()
                maint_locked_admin_user_evt.set()
                rogue_waiting_on_admin_user_evt.set()
                event.remove(target_engine, "before_cursor_execute", _before_exec)
                rogue_thread.join(timeout=5.0)

        def _assert_no_pg_secrets(blobs: list[str]) -> None:
            joined = "\n".join(blobs)
            for forbidden in (SECRET_PG_RAW_TOKEN, SECRET_PG_EMAIL, bootstrap_pw, raw_pg_dsn):
                assert forbidden not in joined, f"Sensitive value leaked: {forbidden}"

        # ── Run 1: `run_password_reset_maintenance_cleanup` surfaces genuine PG16 `40P01` deadlock ──
        caplog.clear()
        with _provoke_genuine_pg16_deadlock_on_admin(db_engine) as rogue_errs:
            with caplog.at_level(logging.ERROR):
                res_dl = run_password_reset_maintenance_cleanup(
                    sess_factory,
                    settings,
                    force=True,
                    skip_locked_users=False,
                )
        assert rogue_errs == []
        assert res_dl.ok is False
        assert res_dl.status == "failed"
        assert res_dl.bucket_cleanup_succeeded is True
        assert res_dl.discovery_succeeded is True
        assert res_dl.discovered_accounts == 2
        assert res_dl.cleaned_accounts == 1
        assert res_dl.failed_accounts == 1
        assert res_dl.failure_count == 1
        assert res_dl.deadlock_count == 1
        assert res_dl.failures[0].stage == "account_cleanup"
        assert res_dl.failures[0].error_class == "OperationalError"
        assert res_dl.failures[0].orig_error_class == "DeadlockDetected"
        assert res_dl.failures[0].sqlstate == "40P01"
        assert res_dl.failures[0].is_deadlock is True
        assert "sqlstate=40P01" in caplog.text
        assert "deadlock=true" in caplog.text
        _assert_no_pg_secrets([caplog.text, str(dict(res_dl))])

        # Admin rolled back 100% atomically; independent Translator account succeeded!
        with Session(db_engine) as chk_db:
            assert chk_db.get(PasswordResetToken, admin_stale_tok_id) is not None
            assert chk_db.get(PasswordResetDeliveryOutbox, admin_stale_ob_id) is not None
            ov_row = chk_db.scalars(
                select(PasswordResetDeliveryOutbox)
                .options(undefer(PasswordResetDeliveryOutbox.envelope_ciphertext))
                .where(PasswordResetDeliveryOutbox.id == admin_overdue_ob_id)
            ).one()
            assert ov_row.status == "pending"
            assert ov_row.envelope_ciphertext is not None
            assert chk_db.get(PasswordResetToken, trans_stale_tok_id) is None
            assert chk_db.get(PasswordResetDeliveryOutbox, trans_stale_ob_id) is None

        # ── Run 2: `raise_on_error=True` surfaces authentic `psycopg.errors.DeadlockDetected` (`40P01`) ──
        with _provoke_genuine_pg16_deadlock_on_admin(db_engine) as rogue_errs_2:
            with pytest.raises(OperationalError) as exc_info:
                run_password_reset_maintenance_cleanup(
                    sess_factory,
                    settings,
                    force=True,
                    skip_locked_users=False,
                    raise_on_error=True,
                )
        assert rogue_errs_2 == []
        assert isinstance(exc_info.value.orig, psycopg.errors.DeadlockDetected)
        assert getattr(exc_info.value.orig, "sqlstate", None) == "40P01"

        # ── Run 3: Worker `drain_now(run_maintenance=True)` & CLI `--once` report `40P01` and exit nonzero ──
        worker = PasswordResetOutboxWorker(
            session_factory=sess_factory,
            settings=settings,
            delivery_adapter=adapter,
        )
        caplog.clear()
        with _provoke_genuine_pg16_deadlock_on_admin(db_engine):
            with caplog.at_level(logging.ERROR):
                worker.drain_now(run_maintenance=True, force_maintenance=True)
        assert worker.maintenance_failure_runs == 1
        assert worker.maintenance_deadlock_total == 1
        assert worker.last_maintenance_result is not None
        assert worker.last_maintenance_result.ok is False
        assert worker.last_maintenance_result.deadlock_count == 1
        assert "password_reset.worker_maintenance_failed" in caplog.text
        assert "sqlstates=40P01" in caplog.text
        _assert_no_pg_secrets([caplog.text, str(worker.get_operational_status())])

        # CLI `--once` against live PostgreSQL 16.2 (`DatabaseManager` creates its own engine -> hook via `SaEngine`)
        from sqlalchemy.engine import Engine as SaEngine

        monkeypatch.setenv("TMU_CAT_ENVIRONMENT", "development")
        monkeypatch.setenv("TMU_CAT_DATABASE_URL", db_url)
        monkeypatch.setenv("TMU_CAT_PASSWORD_RESET_DELIVERY_BACKEND", "dev_safe_log")
        monkeypatch.setenv("TMU_CAT_SESSION_SECRET", settings.session_secret)
        monkeypatch.setenv("TMU_CAT_SECURITY_AUDIT_HMAC_SECRET", settings.security_audit_hmac_secret)
        monkeypatch.setenv("TMU_CAT_PASSWORD_RESET_HMAC_SECRET", settings.password_reset_hmac_secret)
        monkeypatch.setenv("TMU_CAT_PASSWORD_RESET_OUTBOX_SECRET", settings.password_reset_outbox_secret)
        monkeypatch.setenv("TMU_CAT_DEFAULT_DEMO_PASSWORD", bootstrap_pw)
        monkeypatch.setenv("TMU_CAT_PASSWORD_RESET_RETENTION_SECONDS", "3600")

        capsys.readouterr()
        caplog.clear()
        with _provoke_genuine_pg16_deadlock_on_admin(SaEngine):
            with caplog.at_level(logging.ERROR):
                rc_cli_dl = outbox_mod.main(["--once"])
        captured_dl = capsys.readouterr()
        assert rc_cli_dl == 1
        assert "ERROR: password_reset.cli_once_failed" in captured_dl.err
        assert "maintenance_ok=false" in captured_dl.err
        assert "deadlock_count=1" in captured_dl.err
        assert "sqlstates=40P01" in captured_dl.err
        assert "OperationalError:DeadlockDetected" in captured_dl.err
        _assert_no_pg_secrets([captured_dl.out, captured_dl.err, caplog.text])

        # ── Run 4: Healthy CLI `--once` on PostgreSQL 16.2 exits `0` and completes cleanup ──
        capsys.readouterr()
        rc_cli_ok = outbox_mod.main(["--once"])
        captured_ok = capsys.readouterr()
        assert rc_cli_ok == 0
        assert captured_ok.err == ""

        with Session(db_engine) as chk_final:
            assert chk_final.get(PasswordResetToken, admin_stale_tok_id) is None
            assert chk_final.get(PasswordResetDeliveryOutbox, admin_stale_ob_id) is None
            ov_final = chk_final.scalars(
                select(PasswordResetDeliveryOutbox)
                .options(
                    undefer(PasswordResetDeliveryOutbox.envelope_nonce),
                    undefer(PasswordResetDeliveryOutbox.envelope_ciphertext),
                )
                .where(PasswordResetDeliveryOutbox.id == admin_overdue_ob_id)
            ).one()
            assert ov_final.status == "expired"
            assert ov_final.envelope_nonce is None
            assert ov_final.envelope_ciphertext is None


def test_pg16_migration_0013_multiformat_constraints_and_native_pipeline(
    pg16_admin_url: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify migration 0013 check constraints (`ck_jobs_type`, `ck_deliveries_format`) and multi-format pipeline on PostgreSQL 16."""
    import io
    import json
    import openpyxl
    from app.db.models import ExportDelivery, ProcessingJob

    pg_url = _create_isolated_pg_database(pg16_admin_url, "multiformat_pg16")
    cfg = _alembic_cfg(pg_url, monkeypatch)

    # Upgrade to 0012 first, then 0013 -> downgrade 0012 -> upgrade head (0013)
    command.upgrade(cfg, "0012_p0b_wp4_enterprise_mfa")
    command.upgrade(cfg, "0013_multiformat_document_pipeline")
    command.downgrade(cfg, "0012_p0b_wp4_enterprise_mfa")
    command.upgrade(cfg, "head")

    pw = "Pg16MultiFormat!2026"
    settings = _make_pg_settings(tmp_path, pg_url, pw)
    app = create_app(settings)

    with TestClient(app) as client:
        pm_hdr = _login(client, "pm@tmu.local", pw)
        tr_hdr = _login(client, "translator@tmu.local", pw)

        proj = client.post(
            "/api/v1/projects",
            headers=pm_hdr,
            json={
                "name": "PG16 Multi-Format Verification",
                "client_name": "MoF",
                "domain": "Finance",
                "source_locale": "en-US",
                "target_locale": "fa-AF",
            },
        ).json()
        proj_id = proj["id"]

        # Upload real .xlsx and .json on PostgreSQL 16
        wb = openpyxl.Workbook()
        wb.active["A1"] = "Fiscal Allocation"
        wb.active["B1"] = "=SUM(10,20)"
        xbuf = io.BytesIO()
        wb.save(xbuf)

        r_xlsx = client.post(
            f"/api/v1/projects/{proj_id}/documents",
            headers=pm_hdr,
            files={"file": ("pg_budget.xlsx", xbuf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        )
        assert r_xlsx.status_code in {200, 201}, r_xlsx.text
        xlsx_doc_id = r_xlsx.json()["id"]

        r_json = client.post(
            f"/api/v1/projects/{proj_id}/documents",
            headers=pm_hdr,
            files={"file": ("pg_ui.json", json.dumps({"title": "Approve Budget"}).encode("utf-8"), "application/json")},
        )
        assert r_json.status_code in {200, 201}, r_json.text
        json_doc_id = r_json.json()["id"]

        # Confirm & export both on PostgreSQL 16 -> exercises ProcessingJob('export_xlsx'/'export_json') & ExportDelivery('xlsx'/'json')
        for did, dari_txt, expected_fmt in (
            (xlsx_doc_id, "تخصیص مالی", "xlsx"),
            (json_doc_id, "تصویب بودجه", "json"),
        ):
            # Assign translator so RBAC isolation permits translator confirm/export
            users_list = client.get("/api/v1/actors", headers=pm_hdr).json()["items"]
            tr_id = next(u["id"] for u in users_list if u["role"] == "translator")
            client.patch(
                f"/api/v1/documents/{did}",
                headers=pm_hdr,
                json={"assigned_translator_id": tr_id},
            )
            seg = client.get(f"/api/v1/documents/{did}/segments", headers=tr_hdr).json()["items"][0]
            client.put(
                f"/api/v1/segments/{seg['id']}/target",
                headers=tr_hdr,
                json={
                    "target_text": dari_txt,
                    "status": "confirmed",
                    "based_on_revision_no": 0,
                    "idempotency_key": f"pg16-{expected_fmt}",
                },
            )
            exp = client.post(
                f"/api/v1/documents/{did}/export",
                headers=tr_hdr,
                json={"require_all_confirmed": True},
            )
            assert exp.status_code == 200, exp.text
            assert exp.json()["export_format"] == expected_fmt

        # Verify native PostgreSQL 16 CHECK constraints reject invalid job_type / export_format
        with Session(app.state.db_manager.engine) as db:
            bad_job = ProcessingJob(
                organisation_id=settings.default_org_id,
                project_id=proj_id,
                job_type="export_pdf",
                state="failed_final",
                current_stage="validate_export_package",
                idempotency_key="pg16-bad-job-pdf-1",
            )
            db.add(bad_job)
            with pytest.raises(IntegrityError) as exc_job:
                db.commit()
            assert "ck_jobs_type" in str(exc_job.value)
            db.rollback()

            existing_deliv = db.scalars(select(ExportDelivery)).first()
            assert existing_deliv is not None
            bad_deliv = ExportDelivery(
                organisation_id=settings.default_org_id,
                project_id=proj_id,
                document_id=existing_deliv.document_id,
                source_file_version_id=existing_deliv.source_file_version_id,
                artifact_id=existing_deliv.artifact_id,
                export_format="pdf",
                filename="illegal.pdf",
                sha256="a" * 64,
                size_bytes=123,
            )
            db.add(bad_deliv)
            with pytest.raises(IntegrityError) as exc_deliv:
                db.commit()
            assert "ck_deliveries_format" in str(exc_deliv.value)
            db.rollback()

        # Phase 19 adds a *later* fail-closed guard: once real delivery history exists, the schema
        # cannot be walked back past 0032 at all, because the ledger is the evidence of what was sent.
        # Prove that guard here, then archive the delivery rows explicitly (exactly what the operator
        # message instructs) so the pre-existing 0013 guard can still be exercised below.
        with pytest.raises(RuntimeError, match="Refusing to downgrade migration 0032_notification_delivery"):
            command.downgrade(cfg, "0031_sla_automation")
        with Session(app.state.db_manager.engine) as db:
            db.execute(text("DELETE FROM notification_delivery_attempts"))
            db.execute(text("DELETE FROM notification_deliveries"))
            db.commit()

        # Verify PostgreSQL 16 migration 0013 downgrade fails closed and never rewrites history to docx
        with pytest.raises(RuntimeError, match="Refusing to downgrade migration 0013_multiformat_document_pipeline"):
            command.downgrade(cfg, "0012_p0b_wp4_enterprise_mfa")

        with Session(app.state.db_manager.engine) as db:
            formats_preserved = set(db.scalars(select(ExportDelivery.export_format)).all())
            assert {"xlsx", "json"}.issubset(formats_preserved)
            assert "docx" not in formats_preserved
            job_types_preserved = set(db.scalars(select(ProcessingJob.job_type)).all())
            assert {"export_xlsx", "export_json"}.issubset(job_types_preserved)
            assert "export_docx" not in job_types_preserved


def test_pg16_migration_0014_visual_rendering_sidecar_constraints_and_downgrade_guard(
    pg16_admin_url: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify PostgreSQL 16 migration 0014 DDL, CHECK/FK constraints on visual_preview_renders/pages, and fail-closed downgrade."""
    from app.db.models import ProcessingJob, VisualPreviewRender

    pg_url = _create_isolated_pg_database(pg16_admin_url, "phase3_vp0014")
    cfg = _alembic_cfg(pg_url, monkeypatch)

    command.upgrade(cfg, "0013_multiformat_document_pipeline")
    command.upgrade(cfg, "0014_visual_rendering_sidecar")
    command.downgrade(cfg, "0013_multiformat_document_pipeline")
    command.upgrade(cfg, "head")

    pw = "Pg16VisualPreview#2026"
    settings = _make_pg_settings(tmp_path, pg_url, pw)
    app = create_app(settings)

    with TestClient(app) as client:
        pm_hdr = _login(client, "pm@tmu.local", pw)
        pr = client.post(
            "/api/v1/projects",
            headers=pm_hdr,
            json={"name": "PG16 Phase3 Project", "source_locale": "en-US", "target_locale": "ps-AF"},
        )
        assert pr.status_code in (200, 201), pr.text
        proj_id = pr.json()["id"]

        # Unconfigured sidecar returns 503 honestly while Tier-1 works
        sample_resp = client.post(f"/api/v1/projects/{proj_id}/sample-docx", headers=pm_hdr)
        assert sample_resp.status_code in (200, 201), sample_resp.text
        doc_id = sample_resp.json()["id"]

        vp_state = client.get(f"/api/v1/documents/{doc_id}/visual-preview", headers=pm_hdr)
        assert vp_state.status_code == 200
        assert vp_state.json()["sidecar_configured"] is False
        assert vp_state.json()["capability"]["support_status"] == "supported_native"

        vp_trig = client.post(
            f"/api/v1/documents/{doc_id}/visual-preview",
            headers=pm_hdr,
            json={"mode": "target"},
        )
        assert vp_trig.status_code == 503
        assert vp_trig.json()["error_code"] == "VISUAL_PREVIEW_SIDECAR_UNAVAILABLE"

        # Verify native PostgreSQL 16 CHECK constraint on VisualPreviewRender.dpi and ProcessingJob('render_preview')
        with Session(app.state.db_manager.engine) as db:
            sfv_id = sample_resp.json()["source_file_version_id"]
            job = ProcessingJob(
                organisation_id=settings.default_org_id,
                project_id=proj_id,
                source_file_version_id=sfv_id,
                job_type="render_preview",
                state="queued",
                current_stage="visual_render_queued",
                idempotency_key="pg16-vp-job-1",
            )
            db.add(job)
            db.flush()

            bad_render = VisualPreviewRender(
                organisation_id=settings.default_org_id,
                project_id=proj_id,
                document_id=doc_id,
                source_file_version_id=sfv_id,
                processing_job_id=job.id,
                render_mode="target",
                source_format="docx",
                support_status="supported_native",
                content_watermark_sha256="b" * 64,
                status="queued",
                dpi=999,  # Violates ck_vp_renders_dpi (72..300)
            )
            db.add(bad_render)
            with pytest.raises(IntegrityError) as exc_dpi:
                db.commit()
            assert "ck_vp_renders_dpi" in str(exc_dpi.value)
            db.rollback()

            # Insert a valid render_preview ProcessingJob and verify fail-closed downgrade guard on PG16
            valid_job = ProcessingJob(
                organisation_id=settings.default_org_id,
                project_id=proj_id,
                source_file_version_id=sfv_id,
                job_type="render_preview",
                state="failed_final",
                current_stage="visual_render_sidecar",
                idempotency_key="pg16-vp-job-valid",
            )
            db.add(valid_job)
            db.commit()

        with pytest.raises(RuntimeError, match="Refusing to downgrade migration 0014_visual_rendering_sidecar"):
            command.downgrade(cfg, "0013_multiformat_document_pipeline")


def test_pg16_migration_0015_tiered_pdf_extraction_and_ocr_constraints_and_downgrade_guard(
    pg16_admin_url: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify PostgreSQL 16 migration 0015 DDL, CHECK/FK constraints on pdf_document_pages,
    PDF Translated-DOCX ingestion/export on PG16, and fail-closed downgrade guard.
    """
    from app.db.models import ExportDelivery, PdfDocumentPage, ProcessingJob
    from tests.fixtures.pdf_fixture_factory import build_digital_english_pdf_bytes

    pg_url = _create_isolated_pg_database(pg16_admin_url, "phase4_pdf0015")
    cfg = _alembic_cfg(pg_url, monkeypatch)

    command.upgrade(cfg, "0014_visual_rendering_sidecar")
    command.upgrade(cfg, "0015_tiered_pdf_extraction_and_ocr")
    command.downgrade(cfg, "0014_visual_rendering_sidecar")
    command.upgrade(cfg, "head")

    pw = "Pg16Phase4Pdf#2026"
    settings = _make_pg_settings(tmp_path, pg_url, pw)
    app = create_app(settings)

    with TestClient(app) as client:
        pm_hdr = _login(client, "pm@tmu.local", pw)
        pr = client.post(
            "/api/v1/projects",
            headers=pm_hdr,
            json={"name": "PG16 Phase4 PDF Project", "source_locale": "en-US", "target_locale": "fa-AF"},
        )
        assert pr.status_code in (200, 201), pr.text
        proj_id = pr.json()["id"]

        pdf_bytes = build_digital_english_pdf_bytes()
        up = client.post(
            f"/api/v1/projects/{proj_id}/documents",
            headers=pm_hdr,
            files={"file": ("PG16_Agreement.pdf", pdf_bytes, "application/pdf")},
            data={"pdf_extraction_mode": "auto"},
        )
        assert up.status_code == 201, up.text
        doc_id = up.json()["id"]
        sfv_id = up.json()["source_file_version_id"]
        assert up.json()["pdf_meta"]["output_tier"] == "pdf_translated_docx"
        assert up.json()["pdf_meta"]["ocr_confidence_mean"] is None

        png_res = client.get(f"/api/v1/documents/{doc_id}/pdf/pages/1.png", headers=pm_hdr)
        assert png_res.status_code == 200
        assert png_res.headers["content-type"] == "image/png"

        exp_res = client.post(
            f"/api/v1/documents/{doc_id}/export",
            headers=pm_hdr,
            json={"require_all_confirmed": False, "notes": "PG16 Translated-DOCX"},
        )
        assert exp_res.status_code == 200, exp_res.text
        assert exp_res.json()["export_format"] == "pdf_translated_docx"

        # Verify native PostgreSQL 16 CHECK constraints on pdf_document_pages, jobs, and deliveries
        with Session(app.state.db_manager.engine) as db:
            existing_page = db.scalars(
                select(PdfDocumentPage).where(PdfDocumentPage.document_id == doc_id)
            ).first()
            assert existing_page is not None
            bad_page = PdfDocumentPage(
                organisation_id=settings.default_org_id,
                project_id=proj_id,
                document_id=doc_id,
                source_file_version_id=sfv_id,
                source_artifact_id=existing_page.source_artifact_id,
                page_index=99,
                page_number=100,
                width_pt=595.0,
                height_pt=842.0,
                rotation_deg=0,
                extraction_method="magic_ai",  # Violates ck_pdf_pages_method
            )
            db.add(bad_page)
            with pytest.raises(IntegrityError) as exc_method:
                db.commit()
            assert "ck_pdf_pages_method" in str(exc_method.value)
            db.rollback()

            reproc_job = ProcessingJob(
                organisation_id=settings.default_org_id,
                project_id=proj_id,
                source_file_version_id=sfv_id,
                job_type="pdf_ocr_reprocess",
                state="failed_final",
                current_stage="pdf_ocr_extract",
                idempotency_key="pg16-pdf-reproc-job-1",
            )
            db.add(reproc_job)
            db.commit()

            deliv_formats = set(
                db.scalars(select(ExportDelivery.export_format).where(ExportDelivery.document_id == doc_id)).all()
            )
            assert deliv_formats == {"pdf_translated_docx"}

        with pytest.raises(RuntimeError, match="Refusing to downgrade migration 0015_tiered_pdf_extraction_and_ocr"):
            command.downgrade(cfg, "0014_visual_rendering_sidecar")

# ── Migration 0020 (SDLXLIFF) on live PostgreSQL 16 ───────────────────────


def test_pg16_migration_0020_sdlxliff_constraint_and_downgrade_guard(
    pg16_admin_url: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """0020 on live PG16: step-wise upgrade, the `sdlxliff` constraint, and the downgrade guard.

    Proves on a real PostgreSQL 16 server (not SQLite, not a mock):
    1. `0019_gettext_resx` does **not** accept `export_format='sdlxliff'`;
    2. stepping to `0020_sdlxliff_format` adds exactly that value and nothing else changed;
    3. an `sdlxliff` delivery row is accepted at 0020 while an unknown format is still rejected;
    4. downgrading `0020 -> 0019` while such a row exists fails closed and mutates nothing;
    5. after the row is gone the downgrade succeeds and `sdlxliff` is rejected again;
    6. re-upgrading restores the constraint (chain remains reversible).
    """
    pg_url = _create_isolated_pg_database(pg16_admin_url, "mig0020")
    cfg = _alembic_cfg(pg_url, monkeypatch)
    settings = Settings(
        database_url=pg_url,
        storage_root=tmp_path / "storage_0020",
        storage_backend="local",
    )

    # 1. Stop at the revision immediately before the SDLXLIFF migration.
    command.upgrade(cfg, "0019_gettext_resx")
    engine = create_engine(pg_url, future=True)
    try:
        with engine.connect() as conn:
            assert (
                conn.execute(
                    text("SELECT version_num FROM alembic_version")
                ).scalar_one()
                == "0019_gettext_resx"
            )
            constraint_def = str(
                conn.execute(
                    text(
                        "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
                        "WHERE conname = 'ck_deliveries_format'"
                    )
                ).scalar_one()
            )
        assert "sdlxliff" not in constraint_def, constraint_def
        assert "'resx'" in constraint_def and "'xliff12'" in constraint_def

        # `sdlxliff` is genuinely rejected by the 0019 CHECK constraint on PG16.
        with Session(engine) as session:
            seeded = _seed_sdlxliff_delivery_graph(session, settings)
        with pytest.raises(IntegrityError):
            with Session(engine) as session:
                session.execute(
                    text(
                        "UPDATE export_deliveries SET export_format = 'sdlxliff' "
                        "WHERE id = :id"
                    ),
                    {"id": seeded["delivery_id"]},
                )
                session.commit()

        # 2. Step to 0020 explicitly (not just `head`).
        command.upgrade(cfg, "0020_sdlxliff_format")
        with engine.connect() as conn:
            assert (
                conn.execute(
                    text("SELECT version_num FROM alembic_version")
                ).scalar_one()
                == "0020_sdlxliff_format"
            )
            upgraded_def = str(
                conn.execute(
                    text(
                        "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
                        "WHERE conname = 'ck_deliveries_format'"
                    )
                ).scalar_one()
            )
        assert "'sdlxliff'" in upgraded_def, upgraded_def
        # Every previously permitted format survives the constraint rewrite.
        for fmt in (
            "docx",
            "xlsx",
            "pptx",
            "html",
            "xml",
            "md",
            "json",
            "idml",
            "yaml",
            "po",
            "pot",
            "resx",
            "pdf_translated_docx",
            "xliff12",
        ):
            assert f"'{fmt}'" in upgraded_def, (fmt, upgraded_def)

        # 3. The constraint now accepts a real SDLXLIFF delivery record...
        with Session(engine) as session:
            session.execute(
                text(
                    "UPDATE export_deliveries SET export_format = 'sdlxliff' WHERE id = :id"
                ),
                {"id": seeded["delivery_id"]},
            )
            session.commit()
            stored = session.execute(
                text("SELECT export_format FROM export_deliveries WHERE id = :id"),
                {"id": seeded["delivery_id"]},
            ).scalar_one()
        assert stored == "sdlxliff"
        # ...while an unknown format is still refused (the constraint is not loosened).
        with pytest.raises(IntegrityError):
            with Session(engine) as session:
                session.execute(
                    text(
                        "UPDATE export_deliveries SET export_format = 'sdlppx' WHERE id = :id"
                    ),
                    {"id": seeded["delivery_id"]},
                )
                session.commit()

        # 4. Downgrade must fail closed while an SDLXLIFF delivery is recorded.
        with pytest.raises(RuntimeError, match="Refusing to downgrade migration 0020"):
            command.downgrade(cfg, "0019_gettext_resx")
        with engine.connect() as conn:
            # Nothing was mutated: same revision, same constraint, same row.
            assert (
                conn.execute(
                    text("SELECT version_num FROM alembic_version")
                ).scalar_one()
                == "0020_sdlxliff_format"
            )
            assert "'sdlxliff'" in str(
                conn.execute(
                    text(
                        "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
                        "WHERE conname = 'ck_deliveries_format'"
                    )
                ).scalar_one()
            )
            assert (
                conn.execute(
                    text("SELECT export_format FROM export_deliveries WHERE id = :id"),
                    {"id": seeded["delivery_id"]},
                ).scalar_one()
                == "sdlxliff"
            )

        # 5. Once no SDLXLIFF delivery remains, the downgrade is clean and re-narrows.
        with Session(engine) as session:
            session.execute(
                text(
                    "UPDATE export_deliveries SET export_format = 'xliff12' WHERE id = :id"
                ),
                {"id": seeded["delivery_id"]},
            )
            session.commit()
        command.downgrade(cfg, "0019_gettext_resx")
        with engine.connect() as conn:
            assert (
                conn.execute(
                    text("SELECT version_num FROM alembic_version")
                ).scalar_one()
                == "0019_gettext_resx"
            )
            narrowed_def = str(
                conn.execute(
                    text(
                        "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
                        "WHERE conname = 'ck_deliveries_format'"
                    )
                ).scalar_one()
            )
        assert "sdlxliff" not in narrowed_def, narrowed_def
        with pytest.raises(IntegrityError):
            with Session(engine) as session:
                session.execute(
                    text(
                        "UPDATE export_deliveries SET export_format = 'sdlxliff' WHERE id = :id"
                    ),
                    {"id": seeded["delivery_id"]},
                )
                session.commit()

        # 6. Re-upgrade restores the SDLXLIFF support.
        command.upgrade(cfg, "0020_sdlxliff_format")
        with engine.connect() as conn:
            assert (
                conn.execute(
                    text("SELECT version_num FROM alembic_version")
                ).scalar_one()
                == "0020_sdlxliff_format"
            )
            assert "'sdlxliff'" in str(
                conn.execute(
                    text(
                        "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
                        "WHERE conname = 'ck_deliveries_format'"
                    )
                ).scalar_one()
            )
    finally:
        engine.dispose()


def _seed_sdlxliff_delivery_graph(
    session: Session, settings: Settings
) -> dict[str, str]:
    """Create the minimal delivery graph (org/project/file/artifact/document/delivery)."""
    from app.db.models import DocumentModel, ExportDelivery, Project, SourceFileVersion
    from app.storage.artifacts import LocalImmutableArtifactStore

    org_id = settings.default_org_id
    org = session.get(Organisation, org_id)
    if org is None:
        org = Organisation(
            id=org_id, name="PG16 0020 Org", slug=f"pg16-0020-{uuid.uuid4().hex[:8]}"
        )
        session.add(org)
        session.flush()

    project = Project(
        organisation_id=org_id,
        name=f"PG16 SDLXLIFF 0020 {uuid.uuid4().hex[:6]}",
        source_locale="en-US",
        target_locale="fa-AF",
    )
    session.add(project)
    session.flush()

    store = LocalImmutableArtifactStore(
        settings.storage_root, max_upload_bytes=settings.max_upload_bytes
    )
    staged = store.stage_bytes(b"<xliff/>", "sample.sdlxliff")
    artifact = store.promote_staged_blob(
        session,
        staged,
        organisation_id=org_id,
        project_id=project.id,
        kind="source",
        media_type="application/x-sdlxliff+xml",
    )
    sfv = SourceFileVersion(
        organisation_id=org_id,
        project_id=project.id,
        source_artifact_id=artifact.id,
        logical_filename="sample.sdlxliff",
        version_number=1,
        detected_format="sdlxliff",
        filter_id="sdlxliff-studio-v1",
        filter_version="1.0.0",
        segmentation_profile_version="srx-default-v1",
        source_locale="en-US",
        target_locale="fa-AF",
        state="ready",
    )
    session.add(sfv)
    session.flush()

    document = DocumentModel(source_file_version_id=sfv.id, format="sdlxliff")
    session.add(document)
    session.flush()

    delivery = ExportDelivery(
        organisation_id=org_id,
        project_id=project.id,
        document_id=document.id,
        source_file_version_id=sfv.id,
        artifact_id=artifact.id,
        export_format="xliff12",  # the 0019-compatible value; flipped to sdlxliff in the test
        filename="sample_fa-AF.sdlxliff",
        sha256=artifact.sha256,
        size_bytes=artifact.size_bytes,
    )
    session.add(delivery)
    session.commit()
    return {"delivery_id": delivery.id, "document_id": document.id}


# ── Migration 0021 (OASIS XLIFF 2.0) on live PostgreSQL 16 ─────────────────


def test_pg16_migration_0021_xliff2_constraint_and_downgrade_guard(
    pg16_admin_url: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """0021 on live PG16: step-wise upgrade, the `xliff2` constraint, and the downgrade guard.

    Proves on a real PostgreSQL 16 server (not SQLite, not a mock):
    1. `0020_sdlxliff_format` does **not** accept `export_format='xliff2'`;
    2. stepping to `0021_xliff2_format` adds exactly that value and nothing else changed
       (`sdlxliff` and every earlier format survive the constraint rewrite);
    3. an `xliff2` delivery row is accepted at 0021 while an unknown format is still rejected;
    4. downgrading `0021 -> 0020` while such a row exists fails closed and mutates nothing;
    5. after the row is gone the downgrade succeeds and `xliff2` is rejected again while
       `sdlxliff` (introduced by 0020) is still accepted;
    6. re-upgrading restores the constraint (chain remains reversible).
    """
    pg_url = _create_isolated_pg_database(pg16_admin_url, "mig0021")
    cfg = _alembic_cfg(pg_url, monkeypatch)
    settings = Settings(
        database_url=pg_url,
        storage_root=tmp_path / "storage_0021",
        storage_backend="local",
    )

    def _constraint_def(conn: object) -> str:
        return str(
            conn.execute(  # type: ignore[attr-defined]
                text(
                    "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
                    "WHERE conname = 'ck_deliveries_format'"
                )
            ).scalar_one()
        )

    # 1. Stop at the revision immediately before the XLIFF 2.0 migration.
    command.upgrade(cfg, "0020_sdlxliff_format")
    engine = create_engine(pg_url, future=True)
    try:
        with engine.connect() as conn:
            assert (
                conn.execute(
                    text("SELECT version_num FROM alembic_version")
                ).scalar_one()
                == "0020_sdlxliff_format"
            )
            constraint_def = _constraint_def(conn)
        assert "'xliff2'" not in constraint_def, constraint_def
        assert "'sdlxliff'" in constraint_def and "'xliff12'" in constraint_def

        # `xliff2` is genuinely rejected by the 0020 CHECK constraint on PG16.
        with Session(engine) as session:
            seeded = _seed_sdlxliff_delivery_graph(session, settings)
        with pytest.raises(IntegrityError):
            with Session(engine) as session:
                session.execute(
                    text(
                        "UPDATE export_deliveries SET export_format = 'xliff2' "
                        "WHERE id = :id"
                    ),
                    {"id": seeded["delivery_id"]},
                )
                session.commit()

        # 2. Step to 0021 explicitly (not just `head`).
        command.upgrade(cfg, "0021_xliff2_format")
        with engine.connect() as conn:
            assert (
                conn.execute(
                    text("SELECT version_num FROM alembic_version")
                ).scalar_one()
                == "0021_xliff2_format"
            )
            upgraded_def = _constraint_def(conn)
        assert "'xliff2'" in upgraded_def, upgraded_def
        for fmt in (
            "docx",
            "xlsx",
            "pptx",
            "html",
            "xml",
            "md",
            "json",
            "idml",
            "yaml",
            "po",
            "pot",
            "resx",
            "pdf_translated_docx",
            "xliff12",
            "sdlxliff",
        ):
            assert f"'{fmt}'" in upgraded_def, (fmt, upgraded_def)

        # 3. The constraint now accepts a real XLIFF 2.0 delivery record...
        with Session(engine) as session:
            session.execute(
                text(
                    "UPDATE export_deliveries SET export_format = 'xliff2' WHERE id = :id"
                ),
                {"id": seeded["delivery_id"]},
            )
            session.commit()
            stored = session.execute(
                text("SELECT export_format FROM export_deliveries WHERE id = :id"),
                {"id": seeded["delivery_id"]},
            ).scalar_one()
        assert stored == "xliff2"
        # ...while an unknown format is still refused (the constraint is not loosened).
        with pytest.raises(IntegrityError):
            with Session(engine) as session:
                session.execute(
                    text(
                        "UPDATE export_deliveries SET export_format = 'xliff21' "
                        "WHERE id = :id"
                    ),
                    {"id": seeded["delivery_id"]},
                )
                session.commit()

        # 4. Downgrade must fail closed while an XLIFF 2.0 delivery is recorded.
        with pytest.raises(RuntimeError, match="Refusing to downgrade migration 0021"):
            command.downgrade(cfg, "0020_sdlxliff_format")
        with engine.connect() as conn:
            assert (
                conn.execute(
                    text("SELECT version_num FROM alembic_version")
                ).scalar_one()
                == "0021_xliff2_format"
            )
            assert "'xliff2'" in _constraint_def(conn)
            assert (
                conn.execute(
                    text("SELECT export_format FROM export_deliveries WHERE id = :id"),
                    {"id": seeded["delivery_id"]},
                ).scalar_one()
                == "xliff2"
            )

        # 5. Once no XLIFF 2.0 delivery remains, the downgrade is clean and re-narrows.
        with Session(engine) as session:
            session.execute(
                text(
                    "UPDATE export_deliveries SET export_format = 'sdlxliff' WHERE id = :id"
                ),
                {"id": seeded["delivery_id"]},
            )
            session.commit()
        command.downgrade(cfg, "0020_sdlxliff_format")
        with engine.connect() as conn:
            assert (
                conn.execute(
                    text("SELECT version_num FROM alembic_version")
                ).scalar_one()
                == "0020_sdlxliff_format"
            )
            narrowed_def = _constraint_def(conn)
        assert "'xliff2'" not in narrowed_def, narrowed_def
        assert "'sdlxliff'" in narrowed_def, narrowed_def
        with pytest.raises(IntegrityError):
            with Session(engine) as session:
                session.execute(
                    text(
                        "UPDATE export_deliveries SET export_format = 'xliff2' WHERE id = :id"
                    ),
                    {"id": seeded["delivery_id"]},
                )
                session.commit()

        # 6. Re-upgrade restores the XLIFF 2.0 support.
        command.upgrade(cfg, "0021_xliff2_format")
        with engine.connect() as conn:
            assert (
                conn.execute(
                    text("SELECT version_num FROM alembic_version")
                ).scalar_one()
                == "0021_xliff2_format"
            )
            assert "'xliff2'" in _constraint_def(conn)
    finally:
        engine.dispose()


def test_pg16_migration_0022_mqxliff_constraint_and_downgrade_guard(
    pg16_admin_url: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """0022 on live PG16: step-wise upgrade, the `mqxliff` constraint, and the downgrade guard.

    Proves on a real PostgreSQL 16 server (not SQLite, not a mock):
    1. `0021_xliff2_format` does **not** accept `export_format='mqxliff'`;
    2. stepping to `0022_mqxliff_format` adds exactly that value and every earlier format
       (`xliff2` included) survives the constraint rewrite;
    3. an `mqxliff` delivery row is accepted at 0022 while an unknown format is still
       rejected, and `processing_jobs.ck_jobs_type` was not touched (the memoQ filter reuses
       the generic `export_document` job type);
    4. downgrading `0022 -> 0021` while such a row exists fails closed and mutates nothing;
    5. after the row is gone the downgrade succeeds and `mqxliff` is rejected again while
       `xliff2` (introduced by 0021) is still accepted;
    6. re-upgrading restores the constraint (chain remains reversible).
    """
    pg_url = _create_isolated_pg_database(pg16_admin_url, "mig0022")
    cfg = _alembic_cfg(pg_url, monkeypatch)
    settings = Settings(
        database_url=pg_url,
        storage_root=tmp_path / "storage_0022",
        storage_backend="local",
    )

    def _constraint_def(conn: object, name: str = "ck_deliveries_format") -> str:
        return str(
            conn.execute(  # type: ignore[attr-defined]
                text(
                    "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
                    "WHERE conname = :name"
                ),
                {"name": name},
            ).scalar_one()
        )

    # 1. Stop at the revision immediately before the memoQ migration.
    command.upgrade(cfg, "0021_xliff2_format")
    engine = create_engine(pg_url, future=True)
    try:
        with engine.connect() as conn:
            assert (
                conn.execute(
                    text("SELECT version_num FROM alembic_version")
                ).scalar_one()
                == "0021_xliff2_format"
            )
            constraint_def = _constraint_def(conn)
            jobs_def = _constraint_def(conn, "ck_jobs_type")
        assert "'mqxliff'" not in constraint_def, constraint_def
        assert "'xliff2'" in constraint_def and "'sdlxliff'" in constraint_def

        # `mqxliff` is genuinely rejected by the 0021 CHECK constraint on PG16.
        with Session(engine) as session:
            seeded = _seed_sdlxliff_delivery_graph(session, settings)
        with pytest.raises(IntegrityError):
            with Session(engine) as session:
                session.execute(
                    text(
                        "UPDATE export_deliveries SET export_format = 'mqxliff' "
                        "WHERE id = :id"
                    ),
                    {"id": seeded["delivery_id"]},
                )
                session.commit()

        # 2. Step to 0022 explicitly (not just `head`).
        command.upgrade(cfg, "0022_mqxliff_format")
        with engine.connect() as conn:
            assert (
                conn.execute(
                    text("SELECT version_num FROM alembic_version")
                ).scalar_one()
                == "0022_mqxliff_format"
            )
            upgraded_def = _constraint_def(conn)
            upgraded_jobs_def = _constraint_def(conn, "ck_jobs_type")
        assert "'mqxliff'" in upgraded_def, upgraded_def
        for fmt in (
            "docx",
            "xlsx",
            "pptx",
            "html",
            "xml",
            "md",
            "json",
            "idml",
            "yaml",
            "po",
            "pot",
            "resx",
            "pdf_translated_docx",
            "xliff12",
            "sdlxliff",
            "xliff2",
        ):
            assert f"'{fmt}'" in upgraded_def, (fmt, upgraded_def)
        # The memoQ workflow reuses the existing export job type: no job-schema change.
        assert upgraded_jobs_def == jobs_def

        # 3. The constraint now accepts a real memoQ delivery record...
        with Session(engine) as session:
            session.execute(
                text(
                    "UPDATE export_deliveries SET export_format = 'mqxliff' WHERE id = :id"
                ),
                {"id": seeded["delivery_id"]},
            )
            session.commit()
            stored = session.execute(
                text("SELECT export_format FROM export_deliveries WHERE id = :id"),
                {"id": seeded["delivery_id"]},
            ).scalar_one()
        assert stored == "mqxliff"
        # ...while an unknown format is still refused (the constraint is not loosened).
        with pytest.raises(IntegrityError):
            with Session(engine) as session:
                session.execute(
                    text(
                        "UPDATE export_deliveries SET export_format = 'mqxliff2' "
                        "WHERE id = :id"
                    ),
                    {"id": seeded["delivery_id"]},
                )
                session.commit()

        # 4. Downgrade must fail closed while a memoQ delivery is recorded.
        with pytest.raises(RuntimeError, match="Refusing to downgrade migration 0022"):
            command.downgrade(cfg, "0021_xliff2_format")
        with engine.connect() as conn:
            assert (
                conn.execute(
                    text("SELECT version_num FROM alembic_version")
                ).scalar_one()
                == "0022_mqxliff_format"
            )
            assert "'mqxliff'" in _constraint_def(conn)
            assert (
                conn.execute(
                    text("SELECT export_format FROM export_deliveries WHERE id = :id"),
                    {"id": seeded["delivery_id"]},
                ).scalar_one()
                == "mqxliff"
            )

        # 5. Once no memoQ delivery remains, the downgrade is clean and re-narrows.
        with Session(engine) as session:
            session.execute(
                text(
                    "UPDATE export_deliveries SET export_format = 'xliff2' WHERE id = :id"
                ),
                {"id": seeded["delivery_id"]},
            )
            session.commit()
        command.downgrade(cfg, "0021_xliff2_format")
        with engine.connect() as conn:
            assert (
                conn.execute(
                    text("SELECT version_num FROM alembic_version")
                ).scalar_one()
                == "0021_xliff2_format"
            )
            narrowed_def = _constraint_def(conn)
        assert "'mqxliff'" not in narrowed_def, narrowed_def
        assert "'xliff2'" in narrowed_def and "'sdlxliff'" in narrowed_def
        with pytest.raises(IntegrityError):
            with Session(engine) as session:
                session.execute(
                    text(
                        "UPDATE export_deliveries SET export_format = 'mqxliff' "
                        "WHERE id = :id"
                    ),
                    {"id": seeded["delivery_id"]},
                )
                session.commit()

        # 6. Re-upgrade restores the memoQ support.
        command.upgrade(cfg, "0022_mqxliff_format")
        with engine.connect() as conn:
            assert (
                conn.execute(
                    text("SELECT version_num FROM alembic_version")
                ).scalar_one()
                == "0022_mqxliff_format"
            )
            assert "'mqxliff'" in _constraint_def(conn)
    finally:
        engine.dispose()


def test_pg16_migration_0023_mxliff_constraint_and_downgrade_guard(
    pg16_admin_url: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """0023 on live PG16: step-wise upgrade, the `mxliff` constraint, and the downgrade guard.

    Proves on a real PostgreSQL 16 server (not SQLite, not a mock):
    1. `0022_mqxliff_format` does **not** accept `export_format='mxliff'`;
    2. stepping to `0023_mxliff_format` adds exactly that value and every earlier format
       (`mqxliff` included) survives the constraint rewrite;
    3. an `mxliff` delivery row is accepted at 0023 while an unknown format is still rejected,
       and `processing_jobs.ck_jobs_type` was not touched (the Phrase filter reuses the generic
       `export_document` job type);
    4. downgrading `0023 -> 0022` while such a row exists fails closed and mutates nothing;
    5. after the row is gone the downgrade succeeds and `mxliff` is rejected again while
       `mqxliff` (introduced by 0022) is still accepted;
    6. re-upgrading restores the constraint (chain remains reversible).
    """
    pg_url = _create_isolated_pg_database(pg16_admin_url, "mig0023")
    cfg = _alembic_cfg(pg_url, monkeypatch)
    settings = Settings(
        database_url=pg_url,
        storage_root=tmp_path / "storage_0023",
        storage_backend="local",
    )

    def _constraint_def(conn: object, name: str = "ck_deliveries_format") -> str:
        return str(
            conn.execute(  # type: ignore[attr-defined]
                text(
                    "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
                    "WHERE conname = :name"
                ),
                {"name": name},
            ).scalar_one()
        )

    # 1. Stop at the revision immediately before the Phrase migration.
    command.upgrade(cfg, "0022_mqxliff_format")
    engine = create_engine(pg_url, future=True)
    try:
        with engine.connect() as conn:
            assert (
                conn.execute(
                    text("SELECT version_num FROM alembic_version")
                ).scalar_one()
                == "0022_mqxliff_format"
            )
            constraint_def = _constraint_def(conn)
            jobs_def = _constraint_def(conn, "ck_jobs_type")
        assert "'mxliff'" not in constraint_def, constraint_def
        assert "'mqxliff'" in constraint_def and "'xliff2'" in constraint_def

        # `mxliff` is genuinely rejected by the 0022 CHECK constraint on PG16.
        with Session(engine) as session:
            seeded = _seed_sdlxliff_delivery_graph(session, settings)
        with pytest.raises(IntegrityError):
            with Session(engine) as session:
                session.execute(
                    text(
                        "UPDATE export_deliveries SET export_format = 'mxliff' "
                        "WHERE id = :id"
                    ),
                    {"id": seeded["delivery_id"]},
                )
                session.commit()

        # 2. Step to 0023 explicitly (not just `head`).
        command.upgrade(cfg, "0023_mxliff_format")
        with engine.connect() as conn:
            assert (
                conn.execute(
                    text("SELECT version_num FROM alembic_version")
                ).scalar_one()
                == "0023_mxliff_format"
            )
            upgraded_def = _constraint_def(conn)
            upgraded_jobs_def = _constraint_def(conn, "ck_jobs_type")
        assert "'mxliff'" in upgraded_def, upgraded_def
        for fmt in (
            "docx",
            "xlsx",
            "pptx",
            "html",
            "xml",
            "md",
            "json",
            "idml",
            "yaml",
            "po",
            "pot",
            "resx",
            "pdf_translated_docx",
            "xliff12",
            "sdlxliff",
            "xliff2",
            "mqxliff",
        ):
            assert f"'{fmt}'" in upgraded_def, (fmt, upgraded_def)
        # The Phrase workflow reuses the existing export job type: no job-schema change.
        assert upgraded_jobs_def == jobs_def

        # 3. The constraint now accepts a real Phrase/Memsource delivery record...
        with Session(engine) as session:
            session.execute(
                text(
                    "UPDATE export_deliveries SET export_format = 'mxliff' WHERE id = :id"
                ),
                {"id": seeded["delivery_id"]},
            )
            session.commit()
            stored = session.execute(
                text("SELECT export_format FROM export_deliveries WHERE id = :id"),
                {"id": seeded["delivery_id"]},
            ).scalar_one()
        assert stored == "mxliff"
        # ...while an unknown format is still refused (the constraint is not loosened).
        with pytest.raises(IntegrityError):
            with Session(engine) as session:
                session.execute(
                    text(
                        "UPDATE export_deliveries SET export_format = 'mxliff2' "
                        "WHERE id = :id"
                    ),
                    {"id": seeded["delivery_id"]},
                )
                session.commit()

        # 4. Downgrade must fail closed while a Phrase delivery is recorded.
        with pytest.raises(RuntimeError, match="Refusing to downgrade migration 0023"):
            command.downgrade(cfg, "0022_mqxliff_format")
        with engine.connect() as conn:
            assert (
                conn.execute(
                    text("SELECT version_num FROM alembic_version")
                ).scalar_one()
                == "0023_mxliff_format"
            )
            assert "'mxliff'" in _constraint_def(conn)
            assert (
                conn.execute(
                    text("SELECT export_format FROM export_deliveries WHERE id = :id"),
                    {"id": seeded["delivery_id"]},
                ).scalar_one()
                == "mxliff"
            )

        # 5. Once no Phrase delivery remains, the downgrade is clean and re-narrows.
        with Session(engine) as session:
            session.execute(
                text(
                    "UPDATE export_deliveries SET export_format = 'mqxliff' WHERE id = :id"
                ),
                {"id": seeded["delivery_id"]},
            )
            session.commit()
        command.downgrade(cfg, "0022_mqxliff_format")
        with engine.connect() as conn:
            assert (
                conn.execute(
                    text("SELECT version_num FROM alembic_version")
                ).scalar_one()
                == "0022_mqxliff_format"
            )
            narrowed_def = _constraint_def(conn)
        assert "'mxliff'" not in narrowed_def, narrowed_def
        assert "'mqxliff'" in narrowed_def and "'xliff2'" in narrowed_def
        with pytest.raises(IntegrityError):
            with Session(engine) as session:
                session.execute(
                    text(
                        "UPDATE export_deliveries SET export_format = 'mxliff' "
                        "WHERE id = :id"
                    ),
                    {"id": seeded["delivery_id"]},
                )
                session.commit()

        # 6. Re-upgrade restores the Phrase support.
        command.upgrade(cfg, "0023_mxliff_format")
        with engine.connect() as conn:
            assert (
                conn.execute(
                    text("SELECT version_num FROM alembic_version")
                ).scalar_one()
                == "0023_mxliff_format"
            )
            assert "'mxliff'" in _constraint_def(conn)
    finally:
        engine.dispose()


def test_pg16_migration_0024_txlf_constraint_and_downgrade_guard(
    pg16_admin_url: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """0024 on live PG16: step-wise upgrade, the `txlf` constraint, and the downgrade guard.

    Proves on a real PostgreSQL 16 server (not SQLite, not a mock):
    1. `0023_mxliff_format` does **not** accept `export_format='txlf'`;
    2. stepping to `0024_txlf_format` adds exactly that value and every earlier format
       (`mxliff` included) survives the constraint rewrite;
    3. a `txlf` delivery row is accepted at 0024 while an unknown format is still rejected, and
       `processing_jobs.ck_jobs_type` was not touched (the TXLF filter reuses the generic
       `export_document` job type);
    4. downgrading `0024 -> 0023` while such a row exists fails closed and mutates nothing;
    5. after the row is gone the downgrade succeeds and `txlf` is rejected again while `mxliff`
       (introduced by 0023) is still accepted;
    6. re-upgrading restores the constraint (chain remains reversible).
    """
    pg_url = _create_isolated_pg_database(pg16_admin_url, "mig0024")
    cfg = _alembic_cfg(pg_url, monkeypatch)
    settings = Settings(
        database_url=pg_url,
        storage_root=tmp_path / "storage_0024",
        storage_backend="local",
    )

    def _constraint_def(conn: object, name: str = "ck_deliveries_format") -> str:
        return str(
            conn.execute(  # type: ignore[attr-defined]
                text(
                    "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
                    "WHERE conname = :name"
                ),
                {"name": name},
            ).scalar_one()
        )

    # 1. Stop at the revision immediately before the Wordfast migration.
    command.upgrade(cfg, "0023_mxliff_format")
    engine = create_engine(pg_url, future=True)
    try:
        with engine.connect() as conn:
            assert (
                conn.execute(
                    text("SELECT version_num FROM alembic_version")
                ).scalar_one()
                == "0023_mxliff_format"
            )
            constraint_def = _constraint_def(conn)
            jobs_def = _constraint_def(conn, "ck_jobs_type")
        assert "'txlf'" not in constraint_def, constraint_def
        assert "'mxliff'" in constraint_def and "'xliff12'" in constraint_def

        # `txlf` is genuinely rejected by the 0023 CHECK constraint on PG16.
        with Session(engine) as session:
            seeded = _seed_sdlxliff_delivery_graph(session, settings)
        with pytest.raises(IntegrityError):
            with Session(engine) as session:
                session.execute(
                    text(
                        "UPDATE export_deliveries SET export_format = 'txlf' "
                        "WHERE id = :id"
                    ),
                    {"id": seeded["delivery_id"]},
                )
                session.commit()

        # 2. Step to 0024 explicitly (not just `head`).
        command.upgrade(cfg, "0024_txlf_format")
        with engine.connect() as conn:
            assert (
                conn.execute(
                    text("SELECT version_num FROM alembic_version")
                ).scalar_one()
                == "0024_txlf_format"
            )
            upgraded_def = _constraint_def(conn)
            upgraded_jobs_def = _constraint_def(conn, "ck_jobs_type")
        assert "'txlf'" in upgraded_def, upgraded_def
        for fmt in (
            "docx",
            "xlsx",
            "pptx",
            "html",
            "xml",
            "md",
            "json",
            "idml",
            "yaml",
            "po",
            "pot",
            "resx",
            "pdf_translated_docx",
            "xliff12",
            "sdlxliff",
            "xliff2",
            "mqxliff",
            "mxliff",
        ):
            assert f"'{fmt}'" in upgraded_def, (fmt, upgraded_def)
        # The Wordfast workflow reuses the existing export job type: no job-schema change.
        assert upgraded_jobs_def == jobs_def

        # 3. The constraint now accepts a real Wordfast TXLF delivery record...
        with Session(engine) as session:
            session.execute(
                text(
                    "UPDATE export_deliveries SET export_format = 'txlf' WHERE id = :id"
                ),
                {"id": seeded["delivery_id"]},
            )
            session.commit()
            stored = session.execute(
                text("SELECT export_format FROM export_deliveries WHERE id = :id"),
                {"id": seeded["delivery_id"]},
            ).scalar_one()
        assert stored == "txlf"
        # ...while an unknown format is still refused (the constraint is not loosened).
        with pytest.raises(IntegrityError):
            with Session(engine) as session:
                session.execute(
                    text(
                        "UPDATE export_deliveries SET export_format = 'txlf2' "
                        "WHERE id = :id"
                    ),
                    {"id": seeded["delivery_id"]},
                )
                session.commit()

        # 4. Downgrade must fail closed while a Wordfast delivery is recorded.
        with pytest.raises(RuntimeError, match="Refusing to downgrade migration 0024"):
            command.downgrade(cfg, "0023_mxliff_format")
        with engine.connect() as conn:
            assert (
                conn.execute(
                    text("SELECT version_num FROM alembic_version")
                ).scalar_one()
                == "0024_txlf_format"
            )
            assert "'txlf'" in _constraint_def(conn)
            assert (
                conn.execute(
                    text("SELECT export_format FROM export_deliveries WHERE id = :id"),
                    {"id": seeded["delivery_id"]},
                ).scalar_one()
                == "txlf"
            )

        # 5. Once no Wordfast delivery remains, the downgrade is clean and re-narrows.
        with Session(engine) as session:
            session.execute(
                text(
                    "UPDATE export_deliveries SET export_format = 'mxliff' WHERE id = :id"
                ),
                {"id": seeded["delivery_id"]},
            )
            session.commit()
        command.downgrade(cfg, "0023_mxliff_format")
        with engine.connect() as conn:
            assert (
                conn.execute(
                    text("SELECT version_num FROM alembic_version")
                ).scalar_one()
                == "0023_mxliff_format"
            )
            narrowed_def = _constraint_def(conn)
        assert "'txlf'" not in narrowed_def, narrowed_def
        assert "'mxliff'" in narrowed_def and "'xliff12'" in narrowed_def
        with pytest.raises(IntegrityError):
            with Session(engine) as session:
                session.execute(
                    text(
                        "UPDATE export_deliveries SET export_format = 'txlf' "
                        "WHERE id = :id"
                    ),
                    {"id": seeded["delivery_id"]},
                )
                session.commit()

        # 6. Re-upgrade restores the Wordfast support.
        command.upgrade(cfg, "0024_txlf_format")
        with engine.connect() as conn:
            assert (
                conn.execute(
                    text("SELECT version_num FROM alembic_version")
                ).scalar_one()
                == "0024_txlf_format"
            )
            assert "'txlf'" in _constraint_def(conn)
    finally:
        engine.dispose()


def test_pg16_migration_0025_xliff21_constraint_and_downgrade_guard(
    pg16_admin_url: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """0025 on live PG16: step-wise upgrade, the `xliff21` constraint, downgrade guard.

    Proves on a real PostgreSQL 16 server (not SQLite, not a mock):
    1. `0024_txlf_format` does **not** accept `export_format='xliff21'`, so a 2.1 deliverable
       could only have been recorded as `xliff2` (the mislabelling this migration fixes);
    2. stepping to `0025_xliff21_format` adds exactly that value and every earlier format
       survives the constraint rewrite;
    3. a `xliff21` delivery row is accepted at 0025 while an unknown format is still rejected,
       and `processing_jobs.ck_jobs_type` was **not** touched (the XLIFF 2.1 filter reuses the
       generic `export_document` job type);
    4. downgrading `0025 -> 0024` while such a row exists fails closed and mutates nothing;
    5. after the row is gone the downgrade succeeds and `xliff21` is rejected again while
       `txlf` (introduced by 0024) is still accepted;
    6. re-upgrading restores the constraint (the chain remains reversible).

    Note that 0025 adds **no table**, so the schema fingerprint asserted by
    `test_pg16_full_migration_chain_and_constraint_verification` is unchanged apart from the
    head revision.
    """
    pg_url = _create_isolated_pg_database(pg16_admin_url, "mig0025")
    cfg = _alembic_cfg(pg_url, monkeypatch)
    settings = Settings(
        database_url=pg_url,
        storage_root=tmp_path / "storage_0025",
        storage_backend="local",
    )

    def _constraint_def(conn: object, name: str = "ck_deliveries_format") -> str:
        return str(
            conn.execute(  # type: ignore[attr-defined]
                text(
                    "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
                    "WHERE conname = :name"
                ),
                {"name": name},
            ).scalar_one()
        )

    # 1. Stop at the revision immediately before the XLIFF 2.1 migration.
    command.upgrade(cfg, "0024_txlf_format")
    engine = create_engine(pg_url, future=True)
    try:
        with engine.connect() as conn:
            assert (
                conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
                == "0024_txlf_format"
            )
            constraint_def = _constraint_def(conn)
            jobs_def = _constraint_def(conn, "ck_jobs_type")
        assert "'xliff21'" not in constraint_def, constraint_def
        assert "'txlf'" in constraint_def and "'xliff2'" in constraint_def

        # A 2.1 delivery cannot be recorded as 2.1 yet on PG16 (it would be mislabelled 2.0).
        with Session(engine) as session:
            seeded = _seed_sdlxliff_delivery_graph(session, settings)
        with pytest.raises(IntegrityError):
            with Session(engine) as session:
                session.execute(
                    text(
                        "UPDATE export_deliveries SET export_format = 'xliff21' "
                        "WHERE id = :id"
                    ),
                    {"id": seeded["delivery_id"]},
                )
                session.commit()

        # 2. Step to 0025 explicitly (not just `head`).
        command.upgrade(cfg, "0025_xliff21_format")
        with engine.connect() as conn:
            assert (
                conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
                == "0025_xliff21_format"
            )
            upgraded_def = _constraint_def(conn)
            upgraded_jobs_def = _constraint_def(conn, "ck_jobs_type")
        assert "'xliff21'" in upgraded_def, upgraded_def
        for fmt in (
            "docx",
            "xlsx",
            "pptx",
            "html",
            "xml",
            "md",
            "json",
            "idml",
            "yaml",
            "po",
            "pot",
            "resx",
            "pdf_translated_docx",
            "xliff12",
            "sdlxliff",
            "xliff2",
            "mqxliff",
            "mxliff",
            "txlf",
        ):
            assert f"'{fmt}'" in upgraded_def, (fmt, upgraded_def)
        # The XLIFF 2.1 workflow reuses the existing export job type: no job-schema change.
        assert upgraded_jobs_def == jobs_def

        # 3. The constraint now accepts a real XLIFF 2.1 delivery record...
        with Session(engine) as session:
            session.execute(
                text(
                    "UPDATE export_deliveries SET export_format = 'xliff21' "
                    "WHERE id = :id"
                ),
                {"id": seeded["delivery_id"]},
            )
            session.commit()
            stored = session.execute(
                text("SELECT export_format FROM export_deliveries WHERE id = :id"),
                {"id": seeded["delivery_id"]},
            ).scalar_one()
        assert stored == "xliff21"
        # ...while an unknown format is still refused (the constraint is not loosened). A
        # 2.2 format is still refused *at this revision*: 0026 introduces 'xliff22', so a
        # 0025 database cannot record one (that is exactly what 0026 fixes).
        for unsupported in ("xliff21x", "xliff22", "xliff2.1"):
            with pytest.raises(IntegrityError):
                with Session(engine) as session:
                    session.execute(
                        text(
                            "UPDATE export_deliveries SET export_format = :fmt "
                            "WHERE id = :id"
                        ),
                        {"fmt": unsupported, "id": seeded["delivery_id"]},
                    )
                    session.commit()

        # 4. Downgrade must fail closed while an XLIFF 2.1 delivery is recorded.
        with pytest.raises(RuntimeError, match="Refusing to downgrade migration 0025"):
            command.downgrade(cfg, "0024_txlf_format")
        with engine.connect() as conn:
            assert (
                conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
                == "0025_xliff21_format"
            )
            assert "'xliff21'" in _constraint_def(conn)
            assert (
                conn.execute(
                    text("SELECT export_format FROM export_deliveries WHERE id = :id"),
                    {"id": seeded["delivery_id"]},
                ).scalar_one()
                == "xliff21"
            )

        # 5. Once no XLIFF 2.1 delivery remains, the downgrade is clean and re-narrows.
        with Session(engine) as session:
            session.execute(
                text("UPDATE export_deliveries SET export_format = 'txlf' WHERE id = :id"),
                {"id": seeded["delivery_id"]},
            )
            session.commit()
        command.downgrade(cfg, "0024_txlf_format")
        with engine.connect() as conn:
            assert (
                conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
                == "0024_txlf_format"
            )
            narrowed_def = _constraint_def(conn)
        assert "'xliff21'" not in narrowed_def, narrowed_def
        assert "'txlf'" in narrowed_def and "'xliff2'" in narrowed_def
        with pytest.raises(IntegrityError):
            with Session(engine) as session:
                session.execute(
                    text(
                        "UPDATE export_deliveries SET export_format = 'xliff21' "
                        "WHERE id = :id"
                    ),
                    {"id": seeded["delivery_id"]},
                )
                session.commit()

        # 6. Re-upgrade restores the XLIFF 2.1 support.
        command.upgrade(cfg, "0025_xliff21_format")
        with engine.connect() as conn:
            assert (
                conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
                == "0025_xliff21_format"
            )
            assert "'xliff21'" in _constraint_def(conn)
    finally:
        engine.dispose()


def test_pg16_migration_0026_xliff22_constraint_and_downgrade_guard(
    pg16_admin_url: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """0026 on live PG16: step-wise upgrade, the `xliff22` constraint, downgrade guard.

    Proves on a real PostgreSQL 16 server (not SQLite, not a mock):
    1. `0025_xliff21_format` does **not** accept `export_format='xliff22'`, so an XLIFF 2.2
       deliverable could only have been mislabelled `xliff2`/`xliff21` (the defect 0026 fixes);
    2. stepping to `0026_xliff22_format` adds exactly that value and every earlier format —
       including `'xliff21'` from 0025 — survives the constraint rewrite;
    3. a `xliff22` delivery row is accepted at 0026 while an unknown format is still rejected,
       and `processing_jobs.ck_jobs_type` was **not** touched (the XLIFF 2.2 filter reuses the
       generic `export_document` job type, so no job-schema change accompanies the format);
    4. downgrading `0026 -> 0025` while such a row exists fails closed and mutates nothing;
    5. after the row is gone the downgrade succeeds and `xliff22` is rejected again while
       `xliff21` (introduced by 0025) is still accepted;
    6. re-upgrading restores the constraint (the chain remains reversible).

    Note that 0026 adds **no table** and no column, so the schema fingerprint asserted by
    `test_pg16_full_migration_chain_and_constraint_verification` is unchanged apart from the
    head revision.
    """
    pg_url = _create_isolated_pg_database(pg16_admin_url, "mig0026")
    cfg = _alembic_cfg(pg_url, monkeypatch)
    settings = Settings(
        database_url=pg_url,
        storage_root=tmp_path / "storage_0026",
        storage_backend="local",
    )

    def _constraint_def(conn: object, name: str = "ck_deliveries_format") -> str:
        return str(
            conn.execute(  # type: ignore[attr-defined]
                text(
                    "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
                    "WHERE conname = :name"
                ),
                {"name": name},
            ).scalar_one()
        )

    # 1. Stop at the revision immediately before the XLIFF 2.2 migration.
    command.upgrade(cfg, "0025_xliff21_format")
    engine = create_engine(pg_url, future=True)
    try:
        with engine.connect() as conn:
            assert (
                conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
                == "0025_xliff21_format"
            )
            constraint_def = _constraint_def(conn)
            jobs_def = _constraint_def(conn, "ck_jobs_type")
        assert "'xliff22'" not in constraint_def, constraint_def
        assert "'xliff21'" in constraint_def and "'txlf'" in constraint_def

        # An XLIFF 2.2 delivery cannot be recorded as 2.2 yet on PG16.
        with Session(engine) as session:
            seeded = _seed_sdlxliff_delivery_graph(session, settings)
        with pytest.raises(IntegrityError):
            with Session(engine) as session:
                session.execute(
                    text(
                        "UPDATE export_deliveries SET export_format = 'xliff22' "
                        "WHERE id = :id"
                    ),
                    {"id": seeded["delivery_id"]},
                )
                session.commit()

        # 2. Step to 0026 explicitly (not just `head`).
        command.upgrade(cfg, "0026_xliff22_format")
        with engine.connect() as conn:
            assert (
                conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
                == "0026_xliff22_format"
            )
            upgraded_def = _constraint_def(conn)
            upgraded_jobs_def = _constraint_def(conn, "ck_jobs_type")
        assert "'xliff22'" in upgraded_def, upgraded_def
        for fmt in (
            "docx",
            "xlsx",
            "pptx",
            "html",
            "xml",
            "md",
            "json",
            "idml",
            "yaml",
            "po",
            "pot",
            "resx",
            "pdf_translated_docx",
            "xliff12",
            "sdlxliff",
            "xliff2",
            "mqxliff",
            "mxliff",
            "txlf",
            "xliff21",
        ):
            assert f"'{fmt}'" in upgraded_def, (fmt, upgraded_def)
        # The XLIFF 2.2 workflow reuses the existing export job type: no job-schema change.
        assert upgraded_jobs_def == jobs_def

        # 3. The constraint now accepts a real XLIFF 2.2 delivery record...
        with Session(engine) as session:
            session.execute(
                text(
                    "UPDATE export_deliveries SET export_format = 'xliff22' "
                    "WHERE id = :id"
                ),
                {"id": seeded["delivery_id"]},
            )
            session.commit()
            stored = session.execute(
                text("SELECT export_format FROM export_deliveries WHERE id = :id"),
                {"id": seeded["delivery_id"]},
            ).scalar_one()
        assert stored == "xliff22"
        # ...while an unknown format is still refused (the constraint is not loosened).
        for unsupported in ("xliff22x", "xliff2.2", "xliff23"):
            with pytest.raises(IntegrityError):
                with Session(engine) as session:
                    session.execute(
                        text(
                            "UPDATE export_deliveries SET export_format = :fmt "
                            "WHERE id = :id"
                        ),
                        {"fmt": unsupported, "id": seeded["delivery_id"]},
                    )
                    session.commit()

        # 4. Downgrade must fail closed while an XLIFF 2.2 delivery is recorded.
        with pytest.raises(RuntimeError, match="Refusing to downgrade migration 0026"):
            command.downgrade(cfg, "0025_xliff21_format")
        with engine.connect() as conn:
            assert (
                conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
                == "0026_xliff22_format"
            )
            assert "'xliff22'" in _constraint_def(conn)
            assert (
                conn.execute(
                    text("SELECT export_format FROM export_deliveries WHERE id = :id"),
                    {"id": seeded["delivery_id"]},
                ).scalar_one()
                == "xliff22"
            )

        # 5. Once no XLIFF 2.2 delivery remains, the downgrade is clean and re-narrows.
        with Session(engine) as session:
            session.execute(
                text("UPDATE export_deliveries SET export_format = 'xliff21' WHERE id = :id"),
                {"id": seeded["delivery_id"]},
            )
            session.commit()
        command.downgrade(cfg, "0025_xliff21_format")
        with engine.connect() as conn:
            assert (
                conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
                == "0025_xliff21_format"
            )
            narrowed_def = _constraint_def(conn)
        assert "'xliff22'" not in narrowed_def, narrowed_def
        assert "'xliff21'" in narrowed_def and "'txlf'" in narrowed_def
        with pytest.raises(IntegrityError):
            with Session(engine) as session:
                session.execute(
                    text(
                        "UPDATE export_deliveries SET export_format = 'xliff22' "
                        "WHERE id = :id"
                    ),
                    {"id": seeded["delivery_id"]},
                )
                session.commit()

        # 6. Re-upgrade restores the XLIFF 2.2 support.
        command.upgrade(cfg, "0026_xliff22_format")
        with engine.connect() as conn:
            assert (
                conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
                == "0026_xliff22_format"
            )
            assert "'xliff22'" in _constraint_def(conn)
    finally:
        engine.dispose()


def test_pg16_migration_0027_android_resources_constraint_and_downgrade_guard(
    pg16_admin_url: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """0027 on live PG16: step-wise upgrade, the `android_resources` value, downgrade guard.

    Proves on a real PostgreSQL 16 server (not SQLite, not a mock):
    1. `0026_xliff22_format` does **not** accept `export_format='android_resources'`, so an
       Android `res/values` deliverable could only have been mislabelled `xml` (the defect
       0027 fixes: plural quantity variants, `translatable="false"` protection and
       `<xliff:g>` payloads would all be attributed to the generic XML workflow);
    2. stepping to `0027_android_resources_format` adds exactly that value and every earlier
       format — including `'xliff22'` from 0026 — survives the constraint rewrite;
    3. an `android_resources` delivery row is accepted at 0027 while unknown formats are still
       rejected, and `processing_jobs.ck_jobs_type` was **not** touched (the Android filter
       reuses the generic `export_document` job type — no new job type, no job-schema change);
    4. downgrading `0027 -> 0026` while such a row exists fails closed and mutates nothing;
    5. after the row is gone the downgrade succeeds and `android_resources` is rejected again
       while `xliff22` (introduced by 0026) is still accepted;
    6. re-upgrading restores the constraint (the chain remains reversible).

    Note that 0027 adds **no table** and no column, so the schema fingerprint asserted by
    `test_pg16_alembic_reversible_migrations_constraints_and_dialect` is unchanged apart from
    the head revision.
    """
    pg_url = _create_isolated_pg_database(pg16_admin_url, "mig0027")
    cfg = _alembic_cfg(pg_url, monkeypatch)
    settings = Settings(
        database_url=pg_url,
        storage_root=tmp_path / "storage_0027",
        storage_backend="local",
    )

    def _constraint_def(conn: object, name: str = "ck_deliveries_format") -> str:
        return str(
            conn.execute(  # type: ignore[attr-defined]
                text(
                    "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
                    "WHERE conname = :name"
                ),
                {"name": name},
            ).scalar_one()
        )

    # 1. Stop at the revision immediately before the Android resource migration.
    command.upgrade(cfg, "0026_xliff22_format")
    engine = create_engine(pg_url, future=True)
    try:
        with engine.connect() as conn:
            assert (
                conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
                == "0026_xliff22_format"
            )
            constraint_def = _constraint_def(conn)
            jobs_def = _constraint_def(conn, "ck_jobs_type")
        assert "'android_resources'" not in constraint_def, constraint_def
        assert "'xliff22'" in constraint_def and "'resx'" in constraint_def

        # An Android resource delivery cannot be recorded as such yet on PG16.
        with Session(engine) as session:
            seeded = _seed_sdlxliff_delivery_graph(session, settings)
        with pytest.raises(IntegrityError), Session(engine) as session:
            session.execute(
                text(
                    "UPDATE export_deliveries SET export_format = 'android_resources' "
                    "WHERE id = :id"
                ),
                {"id": seeded["delivery_id"]},
            )
            session.commit()

        # 2. Step to 0027 explicitly (not just `head`).
        command.upgrade(cfg, "0027_android_resources_format")
        with engine.connect() as conn:
            assert (
                conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
                == "0027_android_resources_format"
            )
            upgraded_def = _constraint_def(conn)
            upgraded_jobs_def = _constraint_def(conn, "ck_jobs_type")
        assert "'android_resources'" in upgraded_def, upgraded_def
        for fmt in (
            "docx",
            "xlsx",
            "pptx",
            "html",
            "xml",
            "md",
            "json",
            "idml",
            "yaml",
            "po",
            "pot",
            "resx",
            "pdf_translated_docx",
            "xliff12",
            "sdlxliff",
            "xliff2",
            "mqxliff",
            "mxliff",
            "txlf",
            "xliff21",
            "xliff22",
        ):
            assert f"'{fmt}'" in upgraded_def, (fmt, upgraded_def)
        # The Android workflow reuses the existing export job type: no job-schema change.
        assert upgraded_jobs_def == jobs_def

        # 3. The constraint now accepts a real Android resource delivery record...
        with Session(engine) as session:
            session.execute(
                text(
                    "UPDATE export_deliveries SET export_format = 'android_resources' "
                    "WHERE id = :id"
                ),
                {"id": seeded["delivery_id"]},
            )
            session.commit()
            stored = session.execute(
                text("SELECT export_format FROM export_deliveries WHERE id = :id"),
                {"id": seeded["delivery_id"]},
            ).scalar_one()
        assert stored == "android_resources"
        # ...while an unknown format is still refused (the constraint is not loosened).
        for unsupported in ("android_resources_v2", "android", "values", "androidres"):
            with pytest.raises(IntegrityError), Session(engine) as session:
                session.execute(
                    text(
                        "UPDATE export_deliveries SET export_format = :fmt WHERE id = :id"
                    ),
                    {"fmt": unsupported, "id": seeded["delivery_id"]},
                )
                session.commit()

        # 4. Downgrade must fail closed while an Android resource delivery is recorded.
        with pytest.raises(RuntimeError, match="Refusing to downgrade migration 0027"):
            command.downgrade(cfg, "0026_xliff22_format")
        with engine.connect() as conn:
            assert (
                conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
                == "0027_android_resources_format"
            )
            assert "'android_resources'" in _constraint_def(conn)
            assert (
                conn.execute(
                    text("SELECT export_format FROM export_deliveries WHERE id = :id"),
                    {"id": seeded["delivery_id"]},
                ).scalar_one()
                == "android_resources"
            )

        # 5. Once no Android resource delivery remains, the downgrade is clean and re-narrows.
        with Session(engine) as session:
            session.execute(
                text("UPDATE export_deliveries SET export_format = 'xml' WHERE id = :id"),
                {"id": seeded["delivery_id"]},
            )
            session.commit()
        command.downgrade(cfg, "0026_xliff22_format")
        with engine.connect() as conn:
            assert (
                conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
                == "0026_xliff22_format"
            )
            narrowed_def = _constraint_def(conn)
        assert "'android_resources'" not in narrowed_def, narrowed_def
        assert "'xliff22'" in narrowed_def and "'resx'" in narrowed_def
        with pytest.raises(IntegrityError), Session(engine) as session:
            session.execute(
                text(
                    "UPDATE export_deliveries SET export_format = 'android_resources' "
                    "WHERE id = :id"
                ),
                {"id": seeded["delivery_id"]},
            )
            session.commit()

        # 6. Re-upgrade restores the Android resource support.
        command.upgrade(cfg, "0027_android_resources_format")
        with engine.connect() as conn:
            assert (
                conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
                == "0027_android_resources_format"
            )
            assert "'android_resources'" in _constraint_def(conn)
    finally:
        engine.dispose()


def test_pg16_migration_0028_apple_localization_constraint_and_downgrade_guard(
    pg16_admin_url: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """0028 on live PG16: the three Apple format labels and the fail-closed downgrade guard.

    Proves on a real PostgreSQL 16 server:
    1. `0027_android_resources_format` does **not** accept `export_format='apple_strings'`,
       `'apple_stringsdict'` or `'xcstrings'`, so those deliverables could only have been
       mislabelled `xml`/`json` (the defect 0028 fixes: plural-category and variation
       identity, Apple placeholder protection and the specialist capability matrix would all
       be attributed to a generic workflow);
    2. stepping to `0028_apple_localization_format` adds exactly those three values and every
       earlier format — including `'android_resources'` from 0027 — survives the rewrite;
    3. all three Apple delivery rows are accepted at 0028 while look-alike/unknown formats
       are still rejected, and `processing_jobs.ck_jobs_type` was **not** touched (the Apple
       filters reuse the generic `export_document` job type: no new job type, no schema
       change);
    4. downgrading `0028 -> 0027` while such a row exists fails closed and mutates nothing;
    5. after the rows are gone the downgrade succeeds and the Apple values are rejected again
       while `'android_resources'` (introduced by 0027) is still accepted;
    6. re-upgrading restores the constraint (the chain remains reversible).

    0028 adds **no table** and no column, so the schema fingerprint asserted by
    `test_pg16_alembic_reversible_migrations_constraints_and_dialect` only changes in its
    head revision.
    """
    pg_url = _create_isolated_pg_database(pg16_admin_url, "mig0028")
    cfg = _alembic_cfg(pg_url, monkeypatch)
    settings = Settings(
        database_url=pg_url,
        storage_root=tmp_path / "storage_0028",
        storage_backend="local",
    )
    apple_formats = ("apple_strings", "apple_stringsdict", "xcstrings")

    def _constraint_def(conn: object, name: str = "ck_deliveries_format") -> str:
        return str(
            conn.execute(  # type: ignore[attr-defined]
                text(
                    "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
                    "WHERE conname = :name"
                ),
                {"name": name},
            ).scalar_one()
        )

    # 1. Stop at the revision immediately before the Apple localization migration.
    command.upgrade(cfg, "0027_android_resources_format")
    engine = create_engine(pg_url, future=True)
    try:
        with engine.connect() as conn:
            assert (
                conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
                == "0027_android_resources_format"
            )
            constraint_def = _constraint_def(conn)
            jobs_def = _constraint_def(conn, "ck_jobs_type")
        for fmt in apple_formats:
            assert f"'{fmt}'" not in constraint_def, (fmt, constraint_def)
        assert "'android_resources'" in constraint_def and "'resx'" in constraint_def

        with Session(engine) as session:
            seeded = _seed_sdlxliff_delivery_graph(session, settings)
        for fmt in apple_formats:
            with pytest.raises(IntegrityError), Session(engine) as session:
                session.execute(
                    text("UPDATE export_deliveries SET export_format = :fmt WHERE id = :id"),
                    {"fmt": fmt, "id": seeded["delivery_id"]},
                )
                session.commit()

        # 2. Step to 0028 explicitly (not just `head`).
        command.upgrade(cfg, "0028_apple_localization_format")
        with engine.connect() as conn:
            assert (
                conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
                == "0028_apple_localization_format"
            )
            upgraded_def = _constraint_def(conn)
            upgraded_jobs_def = _constraint_def(conn, "ck_jobs_type")
        for fmt in apple_formats:
            assert f"'{fmt}'" in upgraded_def, (fmt, upgraded_def)
        for fmt in (
            "docx",
            "xlsx",
            "pptx",
            "html",
            "xml",
            "md",
            "json",
            "idml",
            "yaml",
            "po",
            "pot",
            "resx",
            "pdf_translated_docx",
            "xliff12",
            "sdlxliff",
            "xliff2",
            "mqxliff",
            "mxliff",
            "txlf",
            "xliff21",
            "xliff22",
            "android_resources",
        ):
            assert f"'{fmt}'" in upgraded_def, (fmt, upgraded_def)
        # The Apple workflows reuse the existing export job type: no job-schema change.
        assert upgraded_jobs_def == jobs_def

        # 3. Every Apple format label is accepted; look-alikes and unknown values are not.
        for fmt in apple_formats:
            with Session(engine) as session:
                session.execute(
                    text("UPDATE export_deliveries SET export_format = :fmt WHERE id = :id"),
                    {"fmt": fmt, "id": seeded["delivery_id"]},
                )
                session.commit()
                stored = session.execute(
                    text("SELECT export_format FROM export_deliveries WHERE id = :id"),
                    {"id": seeded["delivery_id"]},
                ).scalar_one()
            assert stored == fmt
        for unsupported in (
            "apple_string",
            "strings",
            "stringsdict",
            "xcstrings_v2",
            "apple-localization",
        ):
            with pytest.raises(IntegrityError), Session(engine) as session:
                session.execute(
                    text("UPDATE export_deliveries SET export_format = :fmt WHERE id = :id"),
                    {"fmt": unsupported, "id": seeded["delivery_id"]},
                )
                session.commit()

        # 4. Downgrade must fail closed while any Apple delivery is recorded.
        with Session(engine) as session:
            session.execute(
                text("UPDATE export_deliveries SET export_format = 'apple_strings' WHERE id = :id"),
                {"id": seeded["delivery_id"]},
            )
            session.commit()
        with pytest.raises(RuntimeError, match="Refusing to downgrade migration 0028"):
            command.downgrade(cfg, "0027_android_resources_format")
        with engine.connect() as conn:
            assert (
                conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
                == "0028_apple_localization_format"
            )
            assert "'xcstrings'" in _constraint_def(conn)
            assert (
                conn.execute(
                    text("SELECT export_format FROM export_deliveries WHERE id = :id"),
                    {"id": seeded["delivery_id"]},
                ).scalar_one()
                == "apple_strings"
            )

        # 5. Once no Apple delivery remains, the downgrade narrows the constraint cleanly.
        with Session(engine) as session:
            session.execute(
                text("UPDATE export_deliveries SET export_format = 'xml' WHERE id = :id"),
                {"id": seeded["delivery_id"]},
            )
            session.commit()
        command.downgrade(cfg, "0027_android_resources_format")
        with engine.connect() as conn:
            assert (
                conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
                == "0027_android_resources_format"
            )
            narrowed_def = _constraint_def(conn)
        for fmt in apple_formats:
            assert f"'{fmt}'" not in narrowed_def, (fmt, narrowed_def)
        assert "'android_resources'" in narrowed_def
        with pytest.raises(IntegrityError), Session(engine) as session:
            session.execute(
                text("UPDATE export_deliveries SET export_format = 'xcstrings' WHERE id = :id"),
                {"id": seeded["delivery_id"]},
            )
            session.commit()

        # 6. Re-upgrade restores Apple localization support.
        command.upgrade(cfg, "0028_apple_localization_format")
        with engine.connect() as conn:
            assert (
                conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
                == "0028_apple_localization_format"
            )
            assert "'xcstrings'" in _constraint_def(conn)
    finally:
        engine.dispose()


def test_pg16_migration_0029_delivery_attestation_kind_fk_and_downgrade_guard(
    pg16_admin_url: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """0029 on live PG16: the attestation artifact kind, the nullable FK, and the downgrade guard.

    Proves on a real PostgreSQL 16 server that:

    1. at `0028_apple_localization_format` the `ck_artifacts_kind` CHECK rejects
       `kind='delivery_attestation'` (so a signed attestation could only have been mislabelled as
       the package ZIP, the manifest or a customer attachment — each of which would misrepresent
       what the row is) and `delivery_packages` has no `attestation_artifact_id` column;
    2. stepping to `0029_delivery_attestation` accepts the new kind while every earlier kind
       survives, adds a **nullable** column and an `ON DELETE SET NULL` foreign key to
       `artifacts.id` (deleting the artifact must not cascade-delete the delivery record);
    3. downgrading `0029 -> 0028` while any delivery is linked fails closed and mutates nothing;
    4. after the link is cleared and the attestation row removed, the downgrade succeeds, the
       column disappears and the kind is rejected again;
    5. re-upgrading restores the capability (the chain stays reversible).

    0029 adds **no table**, so the schema fingerprint asserted by
    `test_pg16_alembic_reversible_migrations_constraints_and_dialect` changes only in its head
    revision.
    """
    from app.db.models import Artifact as ArtifactModel
    from app.db.models import DeliveryPackage as DeliveryPackageModel
    from app.db.models import Organisation as OrganisationModel
    from app.db.models import Project as ProjectModel
    from sqlalchemy.exc import ProgrammingError

    pg_url = _create_isolated_pg_database(pg16_admin_url, "mig0029")
    cfg = _alembic_cfg(pg_url, monkeypatch)

    def _kind_def(conn: object) -> str:
        return str(
            conn.execute(  # type: ignore[attr-defined]
                text(
                    "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
                    "WHERE conname = 'ck_artifacts_kind'"
                )
            ).scalar_one()
        )

    def _columns(conn: object, table: str) -> dict[str, str]:
        return {
            str(row[0]): str(row[1])
            for row in conn.execute(  # type: ignore[attr-defined]
                text(
                    "SELECT column_name, is_nullable FROM information_schema.columns "
                    "WHERE table_name = :t"
                ),
                {"t": table},
            )
        }

    # 1. Stop immediately before the attestation migration.
    command.upgrade(cfg, "0028_apple_localization_format")
    engine = create_engine(pg_url, future=True)
    try:
        with engine.connect() as conn:
            assert (
                conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
                == "0028_apple_localization_format"
            )
            before_def = _kind_def(conn)
            before_cols = _columns(conn, "delivery_packages")
        assert "'delivery_attestation'" not in before_def
        for earlier in ("'delivery_package'", "'delivery_manifest'", "'delivery_support'"):
            assert earlier in before_def, earlier
        assert "attestation_artifact_id" not in before_cols

        # The new kind is genuinely rejected by the 0028 constraint, and the column is absent.
        with Session(engine) as session:
            org = OrganisationModel(name="PG16 0029 Org", slug=f"pg16-0029-{uuid.uuid4().hex[:8]}")
            session.add(org)
            session.flush()
            project = ProjectModel(
                organisation_id=org.id,
                name="PG16 0029 Project",
                source_locale="en-US",
                target_locale="fa-AF",
            )
            session.add(project)
            session.flush()
            org_id, project_id = org.id, project.id
            artifact = ArtifactModel(
                organisation_id=org_id,
                project_id=project_id,
                kind="delivery_manifest",
                object_key=f"{org_id}/delivery_manifest/aa/{uuid.uuid4().hex}_att.json",
                original_filename="delivery_attestation.json",
                sha256="0" * 64,
                size_bytes=1,
                media_type="application/json",
                lifecycle_state="stored",
            )
            session.add(artifact)
            session.commit()
            artifact_id = artifact.id
        with pytest.raises(IntegrityError), Session(engine) as session:
            session.execute(
                text("UPDATE artifacts SET kind = 'delivery_attestation' WHERE id = :id"),
                {"id": artifact_id},
            )
            session.commit()
        with pytest.raises(ProgrammingError), Session(engine) as session:
            # The column does not exist yet, so even addressing it fails.
            session.execute(
                text("UPDATE delivery_packages SET attestation_artifact_id = NULL WHERE id = 'x'")
            )

        # 2. Step to 0029 explicitly.
        command.upgrade(cfg, "0029_delivery_attestation")
        with engine.connect() as conn:
            assert (
                conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
                == "0029_delivery_attestation"
            )
            after_def = _kind_def(conn)
            after_cols = _columns(conn, "delivery_packages")
            fk = conn.execute(
                text(
                    "SELECT confdeltype FROM pg_constraint "
                    "WHERE conname = 'fk_delivery_pkg_attestation_artifact'"
                )
            ).scalar_one()
        assert "'delivery_attestation'" in after_def
        for earlier in ("'delivery_package'", "'delivery_manifest'", "'delivery_support'", "'source'"):
            assert earlier in after_def, (earlier, after_def)
        assert after_cols["attestation_artifact_id"] == "YES", after_cols
        # 'n' = ON DELETE SET NULL: removing the artifact must never delete the delivery record.
        assert fk == "n", fk

        # The kind is accepted and a delivery can be linked to it.
        with Session(engine) as session:
            assert (
                session.execute(
                    text("UPDATE artifacts SET kind = 'delivery_attestation' WHERE id = :id"),
                    {"id": artifact_id},
                ).rowcount
                == 1
            )
            package = DeliveryPackageModel(
                organisation_id=org_id,
                project_id=project_id,
                delivery_ref="DLV-2026-9001",
                revision_number=1,
                title="PG16 signed bundle",
                status="delivered",
                source_locale="en-US",
                target_locale="fa-AF",
                attestation_artifact_id=artifact_id,
            )
            session.add(package)
            session.commit()
            package_id = package.id
        with engine.connect() as conn:
            assert (
                conn.execute(
                    text(
                        "SELECT attestation_artifact_id FROM delivery_packages WHERE id = :id"
                    ),
                    {"id": package_id},
                ).scalar_one()
                == artifact_id
            )

        # 3. Downgrade must fail closed while a signed delivery is linked.
        with pytest.raises(RuntimeError, match="Refusing to downgrade migration 0029"):
            command.downgrade(cfg, "0028_apple_localization_format")
        with engine.connect() as conn:
            assert (
                conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
                == "0029_delivery_attestation"
            )
            assert "attestation_artifact_id" in _columns(conn, "delivery_packages")
            assert "'delivery_attestation'" in _kind_def(conn)
            assert (
                conn.execute(
                    text(
                        "SELECT attestation_artifact_id FROM delivery_packages WHERE id = :id"
                    ),
                    {"id": package_id},
                ).scalar_one()
                == artifact_id
            )

        # 4. Once the link and the artifact row are gone, the downgrade narrows cleanly.
        with Session(engine) as session:
            session.execute(
                text("UPDATE delivery_packages SET attestation_artifact_id = NULL WHERE id = :id"),
                {"id": package_id},
            )
            session.execute(
                text("UPDATE artifacts SET kind = 'delivery_manifest' WHERE id = :id"),
                {"id": artifact_id},
            )
            session.commit()
        command.downgrade(cfg, "0028_apple_localization_format")
        with engine.connect() as conn:
            assert (
                conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
                == "0028_apple_localization_format"
            )
            narrowed_def = _kind_def(conn)
            assert "attestation_artifact_id" not in _columns(conn, "delivery_packages")
        assert "'delivery_attestation'" not in narrowed_def
        assert "'delivery_manifest'" in narrowed_def
        with pytest.raises(IntegrityError), Session(engine) as session:
            session.execute(
                text("UPDATE artifacts SET kind = 'delivery_attestation' WHERE id = :id"),
                {"id": artifact_id},
            )
            session.commit()

        # 5. Re-upgrading restores signed delivery support.
        command.upgrade(cfg, "0029_delivery_attestation")
        with engine.connect() as conn:
            assert (
                conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
                == "0029_delivery_attestation"
            )
            assert "'delivery_attestation'" in _kind_def(conn)
            assert "attestation_artifact_id" in _columns(conn, "delivery_packages")
    finally:
        engine.dispose()


def test_pg16_migration_0030_workflow_orchestration_constraints_and_downgrade_guard(
    pg16_admin_url: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """0030 on live PG16: eight new tables, their CHECK/unique constraints, the partial unique
    index that keeps one live workflow per project, and the fail-closed downgrade guard.

    Proves on a real PostgreSQL 16 server that:

    1. at `0029_delivery_attestation` none of the eight workflow tables exist;
    2. `0030_workflow_orchestration` creates exactly those eight tables without touching an
       existing one (the pre-0030 table set is a strict subset), and the native CHECK constraints
       reject an unknown transition kind, an unknown instance status and a zero SLA target;
    3. the partial unique index enforces **one live instance per project** in the database, while
       still allowing a second instance once the first is completed (partial index, not a plain
       unique constraint);
    4. downgrading `0030 -> 0029` with any instance or published version present fails closed and
       mutates nothing;
    5. with those rows removed the downgrade drops all eight tables, and re-upgrading restores
       them (the chain stays reversible).
    """
    from app.db.models import Organisation as OrganisationModel
    from app.db.models import Project as ProjectModel
    from app.db.models import User as UserModel
    from app.db.models import WorkflowInstance as WorkflowInstanceModel
    from app.db.models import WorkflowTemplate as WorkflowTemplateModel
    from app.db.models import WorkflowTemplateVersion as WorkflowTemplateVersionModel
    from app.db.models import WorkflowTransition as WorkflowTransitionModel

    workflow_tables = {
        "workflow_sla_policies",
        "workflow_templates",
        "workflow_template_versions",
        "workflow_stage_definitions",
        "workflow_instances",
        "workflow_stage_executions",
        "workflow_transitions",
        "workflow_assignment_history",
    }

    pg_url = _create_isolated_pg_database(pg16_admin_url, "mig0030")
    cfg = _alembic_cfg(pg_url, monkeypatch)

    command.upgrade(cfg, "0029_delivery_attestation")
    engine = create_engine(pg_url, future=True)
    try:
        with engine.connect() as conn:
            assert (
                conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
                == "0029_delivery_attestation"
            )
            pre_tables = set(inspect(conn).get_table_names()) - {"alembic_version"}
        assert pre_tables.isdisjoint(workflow_tables), pre_tables & workflow_tables

        # 2. Apply 0030 and inspect the resulting schema.
        command.upgrade(cfg, "0030_workflow_orchestration")
        with engine.connect() as conn:
            assert (
                conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
                == "0030_workflow_orchestration"
            )
            post_tables = set(inspect(conn).get_table_names()) - {"alembic_version"}
            assert pre_tables.issubset(post_tables)
            assert workflow_tables.issubset(post_tables)
            assert len(post_tables - pre_tables) == 8
            assert len(post_tables) == 54
            index_def = str(
                conn.execute(
                    text(
                        "SELECT indexdef FROM pg_indexes WHERE indexname = "
                        "'uq_wf_instance_live_project'"
                    )
                ).scalar_one()
            )
        assert "UNIQUE INDEX" in index_def, index_def
        # The predicate (not a plain unique constraint) is what allows a new run after completion.
        assert "WHERE" in index_def, index_def
        for live_status in ("'active'", "'paused'", "'blocked'"):
            assert live_status in index_def, (live_status, index_def)

        with Session(engine) as session:
            org = OrganisationModel(name="PG16 0030 Org", slug=f"pg16-0030-{uuid.uuid4().hex[:8]}")
            session.add(org)
            session.flush()
            pm = UserModel(
                organisation_id=org.id,
                email=f"pm-{uuid.uuid4().hex[:8]}@pg16.local",
                display_name="PG16 0030 PM",
                role="pm",
                password_hash="x",
                is_active=True,
            )
            session.add(pm)
            session.flush()
            project = ProjectModel(
                organisation_id=org.id,
                name="PG16 0030 Project",
                source_locale="en-US",
                target_locale="fa-AF",
                project_manager_id=pm.id,
            )
            session.add(project)
            session.flush()
            template = WorkflowTemplateModel(
                organisation_id=org.id,
                template_key="pg16-starter",
                name="PG16 starter",
                created_by=pm.id,
            )
            session.add(template)
            session.flush()
            version = WorkflowTemplateVersionModel(
                organisation_id=org.id,
                template_id=template.id,
                version_number=1,
                status="published",
                definition_json=[],
                definition_sha256="0" * 64,
                stage_count=1,
                created_by=pm.id,
                published_by=pm.id,
            )
            session.add(version)
            session.flush()
            # Read the identities *before* the commit: the commit expires the instances, and re-loading a
            # ``Project`` row would SELECT the full head column list — which this 0030-era schema does not
            # have yet (``projects.quality_settings_json`` arrives in 0034).
            org_id, project_id, template_id, version_id = (
                org.id,
                project.id,
                template.id,
                version.id,
            )
            session.commit()

        def _new_instance(status: str) -> WorkflowInstanceModel:
            return WorkflowInstanceModel(
                organisation_id=org_id,
                project_id=project_id,
                template_id=template_id,
                template_version_id=version_id,
                template_version_number=1,
                definition_sha256="0" * 64,
                status=status,
                current_stage_key="preparation",
            )

        # 3. One live instance per project, enforced by the partial unique index.
        with Session(engine) as session:
            live = _new_instance("active")
            session.add(live)
            session.commit()
            live_id = live.id
        with pytest.raises(IntegrityError), Session(engine) as session:
            session.add(_new_instance("paused"))
            session.commit()
        with engine.connect() as conn:
            assert (
                conn.execute(
                    text("SELECT count(*) FROM workflow_instances WHERE project_id = :p"),
                    {"p": project_id},
                ).scalar_one()
                == 1
            )

        # Native CHECK constraints reject values the application would never send.
        with pytest.raises(IntegrityError), Session(engine) as session:
            session.execute(
                text("UPDATE workflow_instances SET status = 'sleeping' WHERE id = :id"),
                {"id": live_id},
            )
            session.commit()
        with pytest.raises(IntegrityError), Session(engine) as session:
            session.add(
                WorkflowTransitionModel(
                    organisation_id=org_id,
                    instance_id=live_id,
                    kind="teleport",
                    instance_revision_before=0,
                    instance_revision_after=1,
                )
            )
            session.commit()
        with pytest.raises(IntegrityError), Session(engine) as session:
            session.execute(
                text(
                    "INSERT INTO workflow_sla_policies "
                    "(id, organisation_id, policy_key, name, target_minutes, warning_threshold_pct, "
                    "description, is_active, created_at, updated_at) VALUES "
                    "(:id, :org, 'zero-target', 'Zero', 0, 75, '', true, now(), now())"
                ),
                {"id": str(uuid.uuid4()), "org": org_id},
            )
            session.commit()

        # A finished instance frees the project for a new run (partial, not plain, unique).
        with Session(engine) as session:
            session.execute(
                text("UPDATE workflow_instances SET status = 'completed' WHERE id = :id"),
                {"id": live_id},
            )
            session.commit()
            session.add(_new_instance("active"))
            session.commit()

        # 4. Downgrade must fail closed while any instance exists, and mutate nothing. Phase 21 (0034 and
        # its 0035 correction) and Phases 18-20 sit above this revision, so "nothing" means: the revision is unchanged and every
        # row — including the pre-existing project written through the *current* ORM, whose columns come
        # from later migrations — is still there.
        def _current_revision() -> str:
            with engine.connect() as connection:
                return str(
                    connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
                )

        before = _current_revision()
        with pytest.raises(RuntimeError, match="Refusing to downgrade migration 0030"):
            command.downgrade(cfg, "0029_delivery_attestation")
        assert _current_revision() == before
        with engine.connect() as conn:
            assert workflow_tables.issubset(set(inspect(conn).get_table_names()))
            assert (
                conn.execute(text("SELECT count(*) FROM workflow_instances")).scalar_one() == 2
            )

        # 5. With the history removed, the downgrade drops exactly the eight new tables.
        with Session(engine) as session:
            session.execute(text("DELETE FROM workflow_assignment_history"))
            session.execute(text("DELETE FROM workflow_transitions"))
            session.execute(text("DELETE FROM workflow_stage_executions"))
            session.execute(text("DELETE FROM workflow_instances"))
            # Published versions are guarded too: removing the definition history is the operator's
            # explicit decision, never a side effect of running a migration.
            session.execute(text("DELETE FROM workflow_stage_definitions"))
            session.execute(text("DELETE FROM workflow_template_versions"))
            session.execute(text("DELETE FROM workflow_templates"))
            session.commit()
        command.downgrade(cfg, "0029_delivery_attestation")
        with engine.connect() as conn:
            assert (
                conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
                == "0029_delivery_attestation"
            )
            narrowed = set(inspect(conn).get_table_names()) - {"alembic_version"}
        assert narrowed.isdisjoint(workflow_tables)
        assert pre_tables.issubset(narrowed)

        command.upgrade(cfg, "head")
        with engine.connect() as conn:
            assert (
                conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
                == resolved_head()
            )
            assert workflow_tables.issubset(set(inspect(conn).get_table_names()))
    finally:
        engine.dispose()
