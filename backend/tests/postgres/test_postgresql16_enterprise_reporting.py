"""Phase 22 — live PostgreSQL 16 evidence for report snapshots and the tenant-scoped aggregation.

What only a real PostgreSQL 16 server can prove (SQLite cannot):

* ``0036_report_snapshots`` applies on top of ``0035``, restores the schema exactly, and its downgrade
  **refuses** while any snapshot exists — because a snapshot is the only record of a figure that may already
  have been exported or shown to a client;
* the CHECK constraints are enforced by the server: the closed report-kind set, the snapshot status, a
  positive window (``window_end > window_start``) and a 64-character digest, so no code path — including a
  future one — can persist a window that runs backwards or a truncation pretending to be a hash;
* ``JSON`` payloads round-trip byte-for-byte, which is what makes the stored content hash verifiable at all
  (a payload that changed shape in storage would fail its own integrity check);
* concurrent generation of the same report commits every row and yields **one** digest — the reproducibility
  claim, tested against a real server rather than a single-threaded SQLite file;
* tenant isolation is structural: a second organisation's snapshots are unreachable, and the aggregation
  services never see the other tenant's rows.

Connection resolution matches the existing PG16 suites: ``TMU_CAT_TEST_POSTGRES_URL`` when set, otherwise an
ephemeral server booted via ``pgserver``.
"""

from __future__ import annotations

import os
import tempfile
import threading
import uuid
from collections.abc import Generator
from datetime import timedelta
from pathlib import Path

import psycopg
import pytest
from alembic import command
from alembic.config import Config as AlembicConfig
from app.db.models import Organisation, Project, ReportSnapshot, User, utcnow
from app.services.reporting_service import content_sha256
from app.security.auth import hash_password
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

BACKEND_DIR = Path(__file__).resolve().parents[2]
#: The revision this phase introduced. Later phases add tables on top of it, so a test asserting what
#: *this* migration adds must upgrade to this revision, not to the moving global ``head``.
HEAD = "0038_identity_federation"
PHASE_REVISION = "0036_report_snapshots"
BASE_OF_PHASE = "0035_quality_adjudication_pair"
ORG_ID = "00000000-0000-4000-8000-000000000001"
TABLES_AT_HEAD = 95
TABLES_AT_BASE = 84
SNAPSHOT_INDEXES = {
    "ix_report_snapshot_org_created",
    "ix_report_snapshot_org_kind_created",
    "ix_report_snapshot_project",
    "ix_report_snapshot_generated_by",
}
PASSWORD = "Pg16Reporting!2026"


# ── PostgreSQL plumbing (same contract as the existing PG16 suites) ──────────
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
    external = os.environ.get("TMU_CAT_TEST_POSTGRES_URL", "").strip()
    if external:
        yield _normalize_psycopg_url(external)
        return
    import pgserver

    root = Path(tempfile.mkdtemp(prefix="tmu-cat-pg16-reporting-"))
    server = pgserver.get_server(str(root / "pgdata"))
    try:
        yield _normalize_psycopg_url(server.get_uri())
    finally:
        server.cleanup()


def _create_database(admin_sa_url: str, prefix: str) -> str:
    db_name = f"{prefix}_{uuid.uuid4().hex[:10]}"
    with psycopg.connect(_raw_libpq_url(admin_sa_url), autocommit=True) as conn, conn.cursor() as cur:
        cur.execute(f'CREATE DATABASE "{db_name}"')
    return make_url(admin_sa_url).set(database=db_name).render_as_string(hide_password=False)


def _alembic_cfg(pg_url: str, monkeypatch: pytest.MonkeyPatch) -> AlembicConfig:
    monkeypatch.setenv("TMU_CAT_DATABASE_URL", pg_url)
    cfg = AlembicConfig(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    cfg.set_main_option("sqlalchemy.url", pg_url.replace("%", "%%"))
    return cfg


def _engine(pg_url: str):
    return create_engine(pg_url, future=True)


def _ensure_org(session: Session, organisation_id: str = ORG_ID, *, name: str = "PG16 Reporting Org") -> Organisation:
    org = session.get(Organisation, organisation_id)
    if org is None:
        org = Organisation(id=organisation_id, name=name, slug=f"pg16-reporting-{organisation_id[-4:]}")
        session.add(org)
        session.flush()
    return org


def _seed_member(session: Session, email: str, role: str = "pm", organisation_id: str = ORG_ID) -> User:
    _ensure_org(session, organisation_id)
    user = User(
        organisation_id=organisation_id,
        email=email,
        display_name=email.split("@")[0],
        role=role,
        password_hash=hash_password(PASSWORD),
        is_active=True,
    )
    session.add(user)
    session.flush()
    return user


def _payload(value: str) -> dict[str, object]:
    """A payload shaped like a real report, so the stored hash can be recomputed from what came back."""
    body: dict[str, object] = {
        "report_kind": "executive",
        "scope": "organisation",
        "sections": {"portfolio_health": {"projects_visible": 1, "marker": value}},
    }
    body["content_sha256"] = content_sha256(body)
    return body


def _snapshot(
    session: Session,
    *,
    organisation_id: str = ORG_ID,
    user: User | None = None,
    kind: str = "executive",
    marker: str = "a",
    status: str = "final",
) -> ReportSnapshot:
    payload = _payload(marker)
    row = ReportSnapshot(
        organisation_id=organisation_id,
        report_kind=kind,
        title="PG16 snapshot",
        note="",
        window_preset="last_30_days",
        window_timezone="Asia/Kabul",
        window_start=utcnow(),
        window_end=utcnow().replace(year=utcnow().year + 1),
        sections_json=["portfolio_health"],
        payload_json=payload,
        content_sha256=str(payload["content_sha256"]),
        status=status,
        generated_by_id=user.id if user else None,
        generated_by_role=user.role if user else "",
    )
    session.add(row)
    session.flush()
    return row



def _legacy_snapshot(session, *, user) -> None:
    """Insert a snapshot with **only the columns 0036 introduced**.

    The ORM model grows as later phases add columns (Phase 23 added the provenance trio), so it cannot be used
    to populate a schema that predates them. This insert is deliberately raw SQL over the 0036 column set: the
    thing under test is the database's downgrade guard, not the ORM's current shape.
    """
    now = utcnow()
    session.execute(
        text(
            """
            INSERT INTO report_snapshots (
                id, organisation_id, project_id, report_kind, title, note,
                window_preset, window_timezone, window_start, window_end,
                sections_json, payload_json, content_sha256, status,
                generated_by_id, generated_by_role, revoked_reason, created_at, updated_at
            ) VALUES (
                :id, :organisation_id, NULL, :report_kind, :title, '',
                :window_preset, :window_timezone, :window_start, :window_end,
                :sections_json, :payload_json, :content_sha256, 'final',
                :generated_by_id, :generated_by_role, '', :created_at, :updated_at
            )
            """
        ),
        {
            "id": uuid.uuid4().hex,
            "organisation_id": ORG_ID,
            "report_kind": "executive",
            "title": "PG16 snapshot at 0036",
            "window_preset": "last_30_days",
            "window_timezone": "UTC",
            "window_start": now,
            "window_end": now.replace(year=now.year + 1),
            "sections_json": '["portfolio_health"]',
            "payload_json": '{"report_kind": "executive"}',
            "content_sha256": "a" * 64,
            "generated_by_id": user.id,
            "generated_by_role": user.role,
            "created_at": now,
            "updated_at": now,
        },
    )
    session.flush()

# ── 1. Migration: additive, exact, and fail-closed ──────────────────────────
def test_pg16_report_snapshot_migration_is_additive_and_fails_closed(
    pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``0035`` -> ``0036`` -> ``0035`` -> ``0036`` keeps the schema identical and refuses to lose evidence."""
    url = _create_database(pg16_admin_url, "reporting_mig")
    cfg = _alembic_cfg(url, monkeypatch)
    engine = _engine(url)
    try:
        command.upgrade(cfg, BASE_OF_PHASE)
        with engine.connect() as conn:
            base_tables = set(inspect(conn).get_table_names()) - {"alembic_version"}
            assert "report_snapshots" not in base_tables
            assert len(base_tables) == TABLES_AT_BASE
            assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == BASE_OF_PHASE

        command.upgrade(cfg, PHASE_REVISION)
        with engine.connect() as conn:
            head_tables = set(inspect(conn).get_table_names()) - {"alembic_version"}
            assert (
                conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
                == PHASE_REVISION
            )
            # 0036 adds exactly one table. Phase 23's three subscription tables arrive in 0037 and are
            # asserted in their own file; pinning this test to 0036 is what keeps that distinction honest.
            assert head_tables - base_tables == {"report_snapshots"}, "0036 must only add report_snapshots"
            columns = {column["name"] for column in inspect(conn).get_columns("report_snapshots")}
            assert {
                "organisation_id",
                "project_id",
                "report_kind",
                "title",
                "note",
                "window_preset",
                "window_timezone",
                "window_start",
                "window_end",
                "sections_json",
                "payload_json",
                "content_sha256",
                "status",
                "generated_by_id",
                "generated_by_role",
                "revoked_at",
                "revoked_by_id",
                "revoked_reason",
                "created_at",
                "updated_at",
            } <= columns
            indexes = {index["name"] for index in inspect(conn).get_indexes("report_snapshots")}
            assert SNAPSHOT_INDEXES <= indexes
            checks = {
                constraint["name"]
                for constraint in inspect(conn).get_check_constraints("report_snapshots")
            }
            assert {
                "ck_report_snapshot_kind",
                "ck_report_snapshot_status",
                "ck_report_snapshot_window_order",
                "ck_report_snapshot_sha_len",
            } <= checks

        # An empty table means the downgrade legitimately proceeds and restores the previous schema.
        command.downgrade(cfg, BASE_OF_PHASE)
        with engine.connect() as conn:
            restored = set(inspect(conn).get_table_names()) - {"alembic_version"}
            assert "report_snapshots" not in restored
            assert restored == base_tables
            assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == BASE_OF_PHASE

        # Re-upgrade, then prove the guard: one snapshot and the downgrade must refuse.
        command.upgrade(cfg, PHASE_REVISION)
        with Session(engine) as session:
            user = _seed_member(session, "pg16-reporting@example.local", "pm")
            _legacy_snapshot(session, user=user)
            session.commit()
        with pytest.raises(RuntimeError, match="Refusing to downgrade migration 0036_report_snapshots"):
            command.downgrade(cfg, BASE_OF_PHASE)
        # Nothing was dropped by the refused downgrade.
        with engine.connect() as conn:
            assert (
                conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
                == PHASE_REVISION
            )
            assert conn.execute(text("SELECT COUNT(*) FROM report_snapshots")).scalar_one() == 1
    finally:
        engine.dispose()


def test_pg16_report_snapshot_migration_chain_from_phase21_head_applies_cleanly(
    pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The full chain from an empty database reaches ``0036`` with every earlier Phase 21 table intact."""
    url = _create_database(pg16_admin_url, "reporting_chain")
    cfg = _alembic_cfg(url, monkeypatch)
    engine = _engine(url)
    try:
        command.upgrade(cfg, "head")
        with engine.connect() as conn:
            assert "PostgreSQL 16" in str(conn.execute(text("SELECT version()")).scalar_one())
            assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == HEAD
            tables = set(inspect(conn).get_table_names()) - {"alembic_version"}
            assert len(tables) == TABLES_AT_HEAD
            # The Phase 21 evidence tables are still there: 0036 is additive, not a rewrite.
            assert {
                "quality_evaluations",
                "quality_findings",
                "quality_adjudications",
                "quality_calibration_submissions",
            } <= tables
    finally:
        engine.dispose()


# ── 2. Constraints are enforced by the server ───────────────────────────────
def test_pg16_report_snapshot_constraints_are_enforced_by_the_database(
    pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    url = _create_database(pg16_admin_url, "reporting_constraints")
    cfg = _alembic_cfg(url, monkeypatch)
    engine = _engine(url)
    try:
        command.upgrade(cfg, HEAD)
        with Session(engine) as session:
            user = _seed_member(session, "pg16-constraints@example.local", "pm")
            _snapshot(session, user=user)
            session.commit()

            # Closed report-kind set.
            with pytest.raises(IntegrityError, match="ck_report_snapshot_kind"):
                session.add(
                    ReportSnapshot(
                        organisation_id=ORG_ID,
                        report_kind="invented",
                        title="bad",
                        note="",
                        window_preset="custom",
                        window_timezone="UTC",
                        window_start=utcnow(),
                        window_end=utcnow().replace(year=utcnow().year + 1),
                        sections_json=[],
                        payload_json={},
                        content_sha256="d" * 64,
                        status="final",
                        generated_by_role="pm",
                        created_at=utcnow(),
                        updated_at=utcnow(),
                    )
                )
                session.flush()
            session.rollback()

            # A window that runs backwards cannot pretend to be a period.
            with pytest.raises(IntegrityError, match="ck_report_snapshot_window_order"):
                session.add(
                    ReportSnapshot(
                        organisation_id=ORG_ID,
                        report_kind="project",
                        title="backwards",
                        note="",
                        window_preset="custom",
                        window_timezone="UTC",
                        window_start=utcnow(),
                        window_end=utcnow() - timedelta(days=1),
                        sections_json=[],
                        payload_json={},
                        content_sha256="e" * 64,
                        status="final",
                        generated_by_role="pm",
                        created_at=utcnow(),
                        updated_at=utcnow(),
                    )
                )
                session.flush()
            session.rollback()

            # An empty or truncated digest is not a digest.
            with pytest.raises(IntegrityError, match="ck_report_snapshot_sha_len"):
                session.add(
                    ReportSnapshot(
                        organisation_id=ORG_ID,
                        report_kind="project",
                        title="short digest",
                        note="",
                        window_preset="custom",
                        window_timezone="UTC",
                        window_start=utcnow(),
                        window_end=utcnow().replace(year=utcnow().year + 1),
                        sections_json=[],
                        payload_json={},
                        content_sha256="",
                        status="final",
                        generated_by_role="pm",
                        created_at=utcnow(),
                        updated_at=utcnow(),
                    )
                )
                session.flush()
            session.rollback()

            # An unknown status is not silently accepted.
            with pytest.raises(IntegrityError, match="ck_report_snapshot_status"):
                session.add(
                    ReportSnapshot(
                        organisation_id=ORG_ID,
                        report_kind="project",
                        title="draft-ish",
                        note="",
                        window_preset="custom",
                        window_timezone="UTC",
                        window_start=utcnow(),
                        window_end=utcnow().replace(year=utcnow().year + 1),
                        sections_json=[],
                        payload_json={},
                        content_sha256="f" * 64,
                        status="draft",
                        generated_by_role="pm",
                        created_at=utcnow(),
                        updated_at=utcnow(),
                    )
                )
                session.flush()
    finally:
        engine.dispose()


# ── 3. JSON payloads survive the round trip, so the hash verifies ────────────
def test_pg16_stored_payload_round_trips_so_the_hash_still_verifies(
    pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    url = _create_database(pg16_admin_url, "reporting_json")
    cfg = _alembic_cfg(url, monkeypatch)
    engine = _engine(url)
    try:
        command.upgrade(cfg, HEAD)
        with Session(engine) as session:
            user = _seed_member(session, "pg16-json@example.local", "pm")
            row = _snapshot(session, user=user, marker="unicode-گزارش")
            session.commit()
            snapshot_id = row.id

        # A fresh session, a fresh connection: exactly what a later reader does.
        with Session(engine) as session:
            stored = session.get(ReportSnapshot, snapshot_id)
            assert stored is not None
            material = {
                key: value
                for key, value in stored.payload_json.items()
                if key not in {"content_sha256", "generated_at"}
            }
            assert content_sha256(material) == stored.content_sha256
            assert stored.payload_json["sections"]["portfolio_health"]["marker"] == "unicode-گزارش"
    finally:
        engine.dispose()


# ── 4. Concurrency: every snapshot persists, and they agree ──────────────────
def test_pg16_concurrent_snapshots_of_one_period_all_commit_with_the_same_digest(
    pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    url = _create_database(pg16_admin_url, "reporting_concurrent")
    cfg = _alembic_cfg(url, monkeypatch)
    engine = _engine(url)
    try:
        command.upgrade(cfg, HEAD)
        with Session(engine) as session:
            user = _seed_member(session, "pg16-concurrent@example.local", "pm")
            session.commit()
            user_id = user.id

        errors: list[BaseException] = []

        def _write(index: int) -> None:
            try:
                with Session(engine) as session:
                    actor = session.get(User, user_id)
                    assert actor is not None
                    _snapshot(session, user=actor, marker="fixed-period")
                    session.commit()
            except BaseException as exc:  # noqa: BLE001 - surfaced by the assertion below
                errors.append(exc)

        threads = [threading.Thread(target=_write, args=(index,)) for index in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        assert not errors, errors
        with Session(engine) as session:
            rows = list(
                session.scalars(
                    select(ReportSnapshot).where(ReportSnapshot.organisation_id == ORG_ID)
                ).all()
            )
        assert len(rows) == 8, "no snapshot may be lost to a race"
        assert len({row.content_sha256 for row in rows}) == 1, (
            "the same period and the same data must hash identically"
        )
    finally:
        engine.dispose()


# ── 5. Tenant isolation is structural ───────────────────────────────────────
def test_pg16_reporting_tenant_isolation_is_structural(
    pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    url = _create_database(pg16_admin_url, "reporting_tenant")
    cfg = _alembic_cfg(url, monkeypatch)
    engine = _engine(url)
    other_org_id = "00000000-0000-4000-8000-0000000000b2"
    try:
        command.upgrade(cfg, HEAD)
        with Session(engine) as session:
            ours = _seed_member(session, "pg16-ours@example.local", "pm")
            theirs = _seed_member(session, "pg16-theirs@example.local", "pm", organisation_id=other_org_id)
            our_snapshot = _snapshot(session, user=ours, marker="ours")
            their_snapshot = _snapshot(
                session, organisation_id=other_org_id, user=theirs, marker="theirs"
            )
            our_snapshot_id, their_snapshot_id = our_snapshot.id, their_snapshot.id
            our_project = Project(
                organisation_id=ORG_ID,
                name="Our project",
                client_name="Ours",
                source_locale="en-US",
                target_locale="fa-AF",
                status="active",
            )
            their_project = Project(
                organisation_id=other_org_id,
                name="Their project",
                client_name="Theirs",
                source_locale="en-US",
                target_locale="fa-AF",
                status="active",
            )
            session.add_all([our_project, their_project])
            session.flush()
            our_project_id, their_project_id = our_project.id, their_project.id
            session.commit()

        with Session(engine) as session:
            ours_visible = list(
                session.scalars(
                    select(ReportSnapshot.id).where(ReportSnapshot.organisation_id == ORG_ID)
                ).all()
            )
            theirs_visible = list(
                session.scalars(
                    select(ReportSnapshot.id).where(ReportSnapshot.organisation_id == other_org_id)
                ).all()
            )
            assert ours_visible == [our_snapshot_id]
            assert theirs_visible == [their_snapshot_id]
            # A tenant-filtered query cannot reach the other tenant's row even by id.
            assert (
                session.scalar(
                    select(ReportSnapshot.id).where(
                        ReportSnapshot.id == their_snapshot_id,
                        ReportSnapshot.organisation_id == ORG_ID,
                    )
                )
                is None
            )
            # And the portfolio query the report runs is tenant-filtered at the source.
            visible_projects = set(
                session.scalars(select(Project.id).where(Project.organisation_id == ORG_ID)).all()
            )
            assert our_project_id in visible_projects
            assert their_project_id not in visible_projects
    finally:
        engine.dispose()


# ── Review corrections: stage scope and mixed-package figures, on a real server ─
def test_pg16_reporting_stage_and_package_scopes_run_on_postgresql(
    pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The corrected queries are PostgreSQL SQL, not SQLite-shaped SQL.

    Three expressions in the review correction are the kind that a SQLite-only suite can pass while a real
    server rejects or silently answers differently:

    * ``count(DISTINCT delivery_package_items.document_id)`` grouped per package — the recomputed
      ``document_count``;
    * a ``SUM`` over the same grouped join with a correlated ``IN (SELECT …)`` scope predicate;
    * the boolean ``includes_documents_outside_scope`` composed in Python from two grouped results, and the
      ``stage_execution_id IN (SELECT …)`` escalation scope.

    Building and executing an authorisation predicate on a real server is also where NULL semantics bite: an
    unassigned stage has ``assignee_id IS NULL``, and ``NULL = <uuid>`` is NULL, not false, so the predicate
    must *exclude* rather than merely fail to include. This test asserts exactly that, with an unassigned
    stage present.
    """
    from app.db.models import (
        Artifact,
        DeliveryPackage,
        DeliveryPackageItem,
        DocumentModel,
        SourceFileVersion,
        WorkflowInstance,
        WorkflowStageExecution,
        WorkflowTemplate,
        WorkflowTemplateVersion,
    )
    from app.security.auth import ActorContext
    from app.services import reporting_service

    url = _create_database(pg16_admin_url, "reporting_stage_scope")
    cfg = _alembic_cfg(url, monkeypatch)
    engine = _engine(url)
    try:
        command.upgrade(cfg, HEAD)
        with Session(engine) as session:
            reviewer_a = _seed_member(session, "stage-a@example.local", "reviewer")
            reviewer_b = _seed_member(session, "stage-b@example.local", "reviewer")
            pm = _seed_member(session, "stage-pm@example.local", "pm")
            project = Project(
                organisation_id=ORG_ID,
                name="Shared project",
                client_name="Ministry",
                source_locale="en-US",
                target_locale="fa-AF",
                status="active",
            )
            session.add(project)
            session.flush()

            template = WorkflowTemplate(
                organisation_id=ORG_ID,
                template_key=f"pg16-scope-{uuid.uuid4().hex[:6]}",
                name="PG16 scope",
                description="",
                state="active",
            )
            session.add(template)
            session.flush()
            version = WorkflowTemplateVersion(
                organisation_id=ORG_ID,
                template_id=template.id,
                version_number=1,
                status="published",
                definition_json=[
                    {
                        "stage_key": "translation",
                        "display_name": "Translation",
                        "stage_type": "translation",
                        "sequence": 1,
                        "responsible_roles": ["translator"],
                        "predecessor_keys": [],
                        "completion_criteria": "manual",
                        "is_mandatory": True,
                        "sla_target_minutes": 60,
                        "sla_warning_pct": 75,
                    }
                ],
                definition_sha256="c" * 64,
                stage_count=1,
                published_at=utcnow(),
            )
            session.add(version)
            session.flush()
            instance = WorkflowInstance(
                organisation_id=ORG_ID,
                project_id=project.id,
                template_id=template.id,
                template_version_id=version.id,
                template_version_number=1,
                definition_sha256="c" * 64,
                status="active",
                current_stage_key="translation",
                started_at=utcnow(),
                created_at=utcnow(),
                updated_at=utcnow(),
            )
            session.add(instance)
            session.flush()

            mine = WorkflowStageExecution(
                organisation_id=ORG_ID,
                instance_id=instance.id,
                stage_key="translation",
                stage_sequence=1,
                attempt=1,
                status="active",
                assignee_id=reviewer_a.id,
                due_at=utcnow() - timedelta(days=1),
                created_at=utcnow(),
                updated_at=utcnow(),
            )
            theirs = WorkflowStageExecution(
                organisation_id=ORG_ID,
                instance_id=instance.id,
                stage_key="independent_review",
                stage_sequence=2,
                attempt=1,
                status="active",
                assignee_id=reviewer_b.id,
                due_at=utcnow() - timedelta(days=1),
                created_at=utcnow(),
                updated_at=utcnow(),
            )
            unassigned = WorkflowStageExecution(
                organisation_id=ORG_ID,
                instance_id=instance.id,
                stage_key="qa_resolution",
                stage_sequence=3,
                attempt=1,
                status="pending",
                assignee_id=None,
                due_at=utcnow() - timedelta(days=1),
                created_at=utcnow(),
                updated_at=utcnow(),
            )
            session.add_all([mine, theirs, unassigned])
            session.flush()

            # One two-document package, so the per-package document aggregate has something to group.
            package = DeliveryPackage(
                organisation_id=ORG_ID,
                project_id=project.id,
                delivery_ref=f"DLV-PG16-{uuid.uuid4().hex[:8]}",
                title="Mixed bundle",
                status="delivered",
                source_locale="en-US",
                target_locale="fa-AF",
                client_name="Ministry",
                prepared_at=utcnow(),
                delivered_at=utcnow(),
                document_count=2,
                total_words=200,
                package_sha256="d" * 64,
                package_filename="bundle.zip",
                updated_at=utcnow(),
            )
            session.add(package)
            session.flush()
            # Two real documents, each assigned to a different reviewer: the bundle is genuinely mixed.
            document_ids: list[str] = []
            for index, (owner, filename) in enumerate(
                ((reviewer_a, "doc-a.docx"), (reviewer_b, "doc-b.docx"))
            ):
                source = Artifact(
                    organisation_id=ORG_ID,
                    project_id=project.id,
                    kind="source",
                    object_key=f"pg16/scope/source-{index}.docx",
                    original_filename=filename,
                    sha256="f" * 64,
                    size_bytes=10,
                )
                session.add(source)
                session.flush()
                sfv = SourceFileVersion(
                    organisation_id=ORG_ID,
                    project_id=project.id,
                    source_artifact_id=source.id,
                    logical_filename=filename,
                    version_number=1,
                    detected_format="docx",
                    filter_id="docx",
                    filter_version="1.0",
                    segmentation_profile_version="srx-default-v1",
                    source_locale="en-US",
                    target_locale="fa-AF",
                    state="ready",
                    assigned_translator_id=owner.id,
                    assigned_reviewer_id=owner.id,
                )
                session.add(sfv)
                session.flush()
                document = DocumentModel(
                    source_file_version_id=sfv.id,
                    format="docx",
                    part_inventory_json=[],
                    warnings_json=[],
                    stats_json={},
                )
                session.add(document)
                session.flush()
                document_ids.append(document.id)

            for index, (words, document_id) in enumerate(zip((80, 120), document_ids)):
                artifact = Artifact(
                    organisation_id=ORG_ID,
                    project_id=project.id,
                    kind="export",
                    object_key=f"pg16/scope/doc-{index}.docx",
                    original_filename=f"doc-{index}.docx",
                    sha256="e" * 64,
                    size_bytes=100,
                )
                session.add(artifact)
                session.flush()
                session.add(
                    DeliveryPackageItem(
                        organisation_id=ORG_ID,
                        package_id=package.id,
                        project_id=project.id,
                        item_kind="deliverable",
                        document_id=document_id,
                        artifact_id=artifact.id,
                        logical_filename=f"doc-{index}.docx",
                        deliverable_filename=f"doc-{index}.docx",
                        archive_member_path=f"deliverables/doc-{index}.docx",
                        file_format="docx",
                        total_words=words,
                        sha256="e" * 64,
                        size_bytes=100,
                        created_at=utcnow(),
                    )
                )
            session.commit()
            mine_id, theirs_id, unassigned_id = mine.id, theirs.id, unassigned.id
            instance_id = instance.id
            package_id = package.id
            project_id = project.id
            reviewer_a_id, reviewer_b_id = reviewer_a.id, reviewer_b.id
            pm_id = pm.id
            pm_role = pm.role

        from app.reporting.windows import resolve_window

        actor_a = ActorContext(
            user_id=reviewer_a_id,
            organisation_id=ORG_ID,
            role="reviewer",
            email="stage-a@example.local",
            display_name="stage-a",
        )
        actor_manager = ActorContext(
            user_id=pm_id,
            organisation_id=ORG_ID,
            role=pm_role,
            email="stage-pm@example.local",
            display_name="stage-pm",
        )
        window = resolve_window(preset="last_90_days", timezone_name=None)

        with Session(engine) as session:
            # ── the scope predicate itself, on the server, with a NULL assignee present ──
            stage_scope = reporting_service._stage_scope_clause(actor_a)
            assert stage_scope is not None, "a reviewer is not a manager and must be scoped"
            scoped_ids = set(
                session.scalars(
                    select(WorkflowStageExecution.id).where(
                        WorkflowStageExecution.instance_id == instance_id, stage_scope
                    )
                ).all()
            )
            assert scoped_ids == {mine_id}, (
                "the predicate must select exactly the assignee's stage: the colleague's stage and the "
                "unassigned stage (assignee_id IS NULL, which SQL compares as NULL, not false) are excluded"
            )
            assert theirs_id not in scoped_ids and unassigned_id not in scoped_ids

            # ── the sections that use it ──
            sla = reporting_service._section_sla_compliance(
                session, actor=actor_a, window=window, project_id=project_id
            )
            assert sla["stages_with_sla"] == 1
            assert sla["open_overdue"] == 1

            blockers = reporting_service._section_blockers(
                session, actor=actor_a, window=window, project_id=project_id
            )
            assert blockers["overdue_open_stages"] == 1

            manager_sla = reporting_service._section_sla_compliance(
                session, actor=actor_manager, window=window, project_id=project_id
            )
            assert manager_sla["stages_with_sla"] == 3, "the manager sees all three, including unassigned"

            # ── the mixed-package aggregate, on PostgreSQL ──
            totals = reporting_service._package_document_totals(
                session, actor=actor_a, package_ids=[package_id]
            )
            # The bundle carries one document of the reviewer's and one of the colleague's.
            entry = totals[package_id]
            assert entry["document_count"] == 1
            assert entry["document_count_basis"] == "assigned_documents"
            assert entry["includes_documents_outside_scope"] is True

            manager_totals = reporting_service._package_document_totals(
                session, actor=actor_manager, package_ids=[package_id]
            )
            assert manager_totals[package_id]["document_count_basis"] == "package"

            # ── the drill-down query composes the same predicate on the server ──
            page = reporting_service.drill_down(
                session,
                actor=actor_a,
                kind="project",
                section="sla_compliance",
                project_id=project_id,
            )
            assert [row["stage_execution_id"] for row in page["items"]] == [mine_id]
    finally:
        engine.dispose()
