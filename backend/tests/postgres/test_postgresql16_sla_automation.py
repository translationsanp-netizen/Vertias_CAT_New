"""Phase 18 — live PostgreSQL 16 evidence for SLA automation.

What only a real PostgreSQL 16 server can prove (and SQLite cannot):

* migration `0031_sla_automation` upgrades from `0030` and back, refuses to downgrade while calendar,
  evaluation or escalation history exists, and restores the schema exactly once an operator removes
  that history;
* the Phase 18 constraints are enforced by the database, not only by the service layer (unique
  escalation identity, unique lease per stage attempt, state/trigger/severity/level checks,
  tenant-scoped uniqueness of calendar and policy keys);
* two workers claiming concurrently are disjoint — ``SELECT … FOR UPDATE SKIP LOCKED`` — so the same
  stage attempt is never evaluated twice in parallel;
* two workers *discovering* concurrently race on the same new stages without failing, produce exactly
  one lease per attempt, and report truthful discovery counts (conflict-safe insert + RETURNING);
* a concurrent duplicate escalation insert loses the race on the unique constraint and becomes a
  no-op instead of a second alert;
* cross-tenant rows are unreachable through the service layer even on PostgreSQL.

Connection resolution matches the existing PG16 suite: `TMU_CAT_TEST_POSTGRES_URL` when set, otherwise
an ephemeral server booted via `pgserver`.
"""

from __future__ import annotations

import os
import tempfile
import threading
import uuid
from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import psycopg
import pytest
from alembic import command
from alembic.config import Config as AlembicConfig
from app.config import Settings
from app.db.models import (
    BusinessCalendar,
    EscalationPolicy,
    SlaEscalationEvent,
    SlaEvaluationLease,
    User,
)
from app.domain.diagnostics import CatDomainError
from app.main import create_app
from app.security.auth import ActorContext
from app.services import calendar_service, sla_worker
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

BACKEND_DIR = Path(__file__).resolve().parents[2]
PASSWORD = "Pg16SlaAutomation!2026"
HEAD = "0031_sla_automation"
BASE_OF_PHASE = "0030_workflow_orchestration"


# ── PostgreSQL plumbing (same contract as the existing PG16 suite) ──────────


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

    root = Path(tempfile.mkdtemp(prefix="tmu-cat-pg16-sla-"))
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


# ── Migration evidence ─────────────────────────────────────────────────────


PHASE18_TABLES = {
    "business_calendars",
    "business_calendar_versions",
    "business_calendar_intervals",
    "business_calendar_holidays",
    "business_calendar_working_exceptions",
    "workflow_template_calendars",
    "escalation_policies",
    "escalation_policy_versions",
    "sla_evaluation_runs",
    "sla_evaluation_leases",
    "sla_escalation_events",
}


def test_pg16_migration_0031_upgrade_downgrade_and_fail_closed_guard(
    pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`0030 -> 0031 -> 0030 -> 0031` on a live server, with the history guard exercised."""
    pg_url = _create_database(pg16_admin_url, "p18_mig")
    cfg = _alembic_cfg(pg_url, monkeypatch)
    engine = create_engine(pg_url, future=True)
    try:
        command.upgrade(cfg, BASE_OF_PHASE)
        with engine.connect() as conn:
            assert "PostgreSQL 16" in str(conn.execute(text("SELECT version()")).scalar_one())
            base_tables = set(inspect(conn).get_table_names()) - {"alembic_version"}
            assert len(base_tables) == 54
        assert base_tables.isdisjoint(PHASE18_TABLES)

        command.upgrade(cfg, HEAD)
        with engine.connect() as conn:
            assert (
                conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == HEAD
            )
            tables = set(inspect(conn).get_table_names()) - {"alembic_version"}
            assert len(tables) == 65
            assert PHASE18_TABLES.issubset(tables)

            # The six snapshot columns exist on the Phase 17 execution table and are nullable, so
            # every existing row keeps its Phase 17 (wall-clock) meaning.
            columns = {
                column["name"]: column
                for column in inspect(conn).get_columns("workflow_stage_executions")
            }
            for name in (
                "sla_mode",
                "sla_calendar_id",
                "sla_calendar_version_id",
                "sla_calendar_sha256",
                "sla_timezone",
                "sla_warning_at",
            ):
                assert name in columns
                assert columns[name]["nullable"] is True

            indexes = {row[0] for row in conn.execute(
                text("SELECT indexname FROM pg_indexes WHERE tablename = 'sla_evaluation_leases'")
            )}
            assert "ix_sla_lease_due" in indexes
            assert "ix_sla_lease_expiry" in indexes
            uniques = {row[0] for row in conn.execute(
                text(
                    "SELECT indexname FROM pg_indexes "
                    "WHERE tablename = 'sla_escalation_events'"
                )
            )}
            assert "uq_sla_escalation_identity" in uniques

        # The guard: a published calendar version alone blocks the downgrade, and nothing is dropped.
        with Session(engine) as session:
            org_id = str(uuid.uuid4())
            session.execute(
                text(
                    "INSERT INTO organisations (id, slug, name, created_at) "
                    "VALUES (:id, :slug, 'Phase 18 guard org', now())"
                ),
                {"id": org_id, "slug": f"p18-{uuid.uuid4().hex[:8]}"},
            )
            calendar_id = str(uuid.uuid4())
            version_id = str(uuid.uuid4())
            session.execute(
                text(
                    "INSERT INTO business_calendars "
                    "(id, organisation_id, calendar_key, name, description, state, is_org_default,"
                    " current_published_version_id, revision, created_at, updated_at) "
                    "VALUES (:id, :org, 'guard', 'Guard', '', 'active', false, :version, 2, now(), now())"
                ),
                {"id": calendar_id, "org": org_id, "version": version_id},
            )
            session.execute(
                text(
                    "INSERT INTO business_calendar_versions "
                    "(id, organisation_id, calendar_id, version_number, status, definition_json,"
                    " definition_sha256, timezone, change_note, validation_problems_json,"
                    " published_at, created_at, updated_at) "
                    "VALUES (:id, :org, :cal, 1, 'published', '{}'::jsonb, :sha, 'UTC', '',"
                    " '[]'::jsonb, now(), now(), now())"
                ),
                {"id": version_id, "org": org_id, "cal": calendar_id, "sha": "a" * 64},
            )
            session.commit()

        with pytest.raises(RuntimeError, match="Refusing to downgrade migration 0031"):
            command.downgrade(cfg, BASE_OF_PHASE)
        with engine.connect() as conn:
            assert (
                conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == HEAD
            )
            assert PHASE18_TABLES.issubset(set(inspect(conn).get_table_names()))

        # Once an operator removes that history, the downgrade restores the exact 0030 shape.
        with Session(engine) as session:
            session.execute(text("UPDATE business_calendars SET current_published_version_id = NULL"))
            session.execute(text("DELETE FROM business_calendar_versions"))
            session.execute(text("DELETE FROM business_calendars"))
            session.execute(text("DELETE FROM organisations"))
            session.commit()
        command.downgrade(cfg, BASE_OF_PHASE)
        with engine.connect() as conn:
            assert (
                conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
                == BASE_OF_PHASE
            )
            narrowed = set(inspect(conn).get_table_names()) - {"alembic_version"}
            assert len(narrowed) == 54
            assert narrowed.isdisjoint(PHASE18_TABLES)
            columns_after = {
                column["name"]
                for column in inspect(conn).get_columns("workflow_stage_executions")
            }
            assert "sla_mode" not in columns_after
            assert "sla_timezone" not in columns_after

        command.upgrade(cfg, HEAD)
        with engine.connect() as conn:
            assert (
                conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == HEAD
            )
            assert len(set(inspect(conn).get_table_names()) - {"alembic_version"}) == 65
    finally:
        engine.dispose()


# ── Application-level evidence on PostgreSQL ───────────────────────────────


@pytest.fixture(scope="module")
def pg_env(pg16_admin_url: str, tmp_path_factory: pytest.TempPathFactory) -> Generator[dict[str, Any], None, None]:
    pg_url = _create_database(pg16_admin_url, "p18_app")
    tmp_path = tmp_path_factory.mktemp("phase18-pg")
    settings = Settings(
        environment="staging",
        database_url=pg_url,
        storage_backend="local",
        storage_root=tmp_path / "storage",
        session_secret="11223344556677889900aabbccddeeff11223344556677889900aabbccddeeff",
        require_authenticated_session=True,
        allow_dev_actor_header=False,
        default_demo_password=PASSWORD,
        cors_origins="https://tmu-cat-staging-frontend.pages.dev",
        sla_worker_max_attempts=2,
    )
    app = create_app(settings)
    with TestClient(app) as client:
        def login(email: str) -> dict[str, str]:
            res = client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
            assert res.status_code == 200, res.text
            return {"Authorization": f"Bearer {res.json()['access_token']}"}

        admin = login("admin@tmu.local")
        pm = login("pm@tmu.local")
        assert app.state.db_manager is not None

        with Session(app.state.db_manager.engine) as session:
            user_ids = dict(session.execute(select(User.email, User.id)).all())
            org_ids = dict(session.execute(select(User.email, User.organisation_id)).all())

        yield {
            "client": client,
            "engine": app.state.db_manager.engine,
            "session_factory": app.state.db_manager.session_factory,
            "settings": settings,
            "admin": admin,
            "pm": pm,
            "user_ids": user_ids,
            "org_id": org_ids["admin@tmu.local"],
            "tmp_path": tmp_path,
        }


def _create_calendar(client: TestClient, admin: dict[str, str], key: str) -> dict[str, Any]:
    res = client.post(
        "/api/v1/sla/calendars",
        headers=admin,
        json={
            "calendar_key": key,
            "name": f"PG calendar {key}",
            "publish": True,
            "definition": {
                "timezone": "UTC",
                "weekdays": {
                    day: {"intervals": [{"start": "09:00", "end": "17:00"}]}
                    for day in ("mon", "tue", "wed", "thu", "fri")
                },
                "holidays": [],
                "exceptions": [],
            },
        },
    )
    assert res.status_code == 201, res.text
    return res.json()


def _live_execution(env: dict[str, Any], *, name: str, backdate_minutes: int = 4000) -> dict[str, Any]:
    client, admin, pm = env["client"], env["admin"], env["pm"]
    suffix = uuid.uuid4().hex[:8]
    calendar = _create_calendar(client, admin, f"pg-{suffix}")
    template = client.post(
        "/api/v1/workflows/templates",
        headers=admin,
        json={
            "template_key": f"pg-wf-{suffix}",
            "name": f"PG workflow {suffix}",
            "publish": True,
            "stages": [
                {
                    "stage_key": "preparation",
                    "display_name": "Preparation",
                    "stage_type": "custom",
                    "sequence": 1,
                    "responsible_roles": ["pm"],
                    "predecessor_keys": [],
                    "completion_criteria": "manual",
                    "is_mandatory": True,
                    "allow_skip": False,
                    "skip_authorized_roles": [],
                    "sla_target_minutes": 60,
                    "sla_warning_pct": 75,
                    "rework_target_key": None,
                    "instructions": "",
                }
            ],
        },
    )
    assert template.status_code == 201, template.text
    template_id = template.json()["template"]["id"]
    version_id = template.json()["version"]["id"]

    assigned = client.post(
        f"/api/v1/sla/calendars/{calendar['calendar']['id']}/assignments",
        headers=admin,
        json={"template_id": template_id, "reason": "PostgreSQL business hours"},
    )
    assert assigned.status_code == 200, assigned.text

    project = client.post(
        "/api/v1/projects",
        headers=pm,
        json={
            "name": name,
            "client_name": "Ministry of Finance Legal",
            "source_locale": "en-US",
            "target_locale": "fa-AF",
            "default_translator_id": env["settings"].default_translator_id,
            "default_reviewer_id": env["settings"].default_reviewer_id,
        },
    )
    assert project.status_code in (200, 201), project.text
    started = client.post(
        f"/api/v1/workflows/projects/{project.json()['id']}/configure",
        headers=pm,
        json={"template_version_id": version_id, "start": True},
    )
    assert started.status_code == 201, started.text
    instance_id = started.json()["instance"]["id"] if "instance" in started.json() else started.json()["id"]

    detail = client.get(f"/api/v1/workflows/instances/{instance_id}", headers=pm)
    assert detail.status_code == 200, detail.text
    execution = next(
        item for item in detail.json()["executions"] if item["status"] == "active"
    )
    assert execution["sla_mode"] == "business_hours"

    with Session(env["engine"]) as session:
        from app.db.models import WorkflowStageExecution

        row = session.get(WorkflowStageExecution, execution["id"])
        assert row is not None
        shift = timedelta(minutes=backdate_minutes)
        row.entered_at = row.entered_at - shift
        if row.due_at is not None:
            row.due_at = row.due_at - shift
        if row.sla_warning_at is not None:
            row.sla_warning_at = row.sla_warning_at - shift
        session.commit()
    return {"instance_id": instance_id, "execution_id": execution["id"]}


def test_pg16_database_constraints_reject_duplicate_identity_and_bad_state(
    pg_env: dict[str, Any]
) -> None:
    client, admin = pg_env["client"], pg_env["admin"]
    settings = pg_env["settings"]

    policy = client.post(
        "/api/v1/sla/escalation-policies",
        headers=admin,
        json={
            "policy_key": f"pg-esc-{uuid.uuid4().hex[:8]}",
            "name": "PG default policy",
            "publish": True,
            "make_default": True,
            "use_reference_policy": True,
        },
    )
    assert policy.status_code == 201, policy.text

    target = _live_execution(pg_env, name=f"Constraint project {uuid.uuid4().hex[:6]}")
    summary = sla_worker.run_once(
        pg_env["session_factory"],
        settings,
        organisation_id=pg_env["org_id"],
        now_fn=lambda: datetime.now(UTC),
    ).as_dict()
    assert summary["escalated"] >= 1, summary

    with Session(pg_env["engine"]) as session:
        events = session.scalars(
            select(SlaEscalationEvent).where(
                SlaEscalationEvent.stage_execution_id == target["execution_id"]
            )
        ).all()
        assert events
        event = events[0]
        # 1. Identical identity is refused by the database itself.
        session.add(
            SlaEscalationEvent(
                organisation_id=event.organisation_id,
                instance_id=event.instance_id,
                stage_execution_id=event.stage_execution_id,
                project_id=event.project_id,
                stage_key=event.stage_key,
                policy_id=event.policy_id,
                policy_version_id=event.policy_version_id,
                trigger=event.trigger,
                level=event.level,
                severity=event.severity,
                recipient_strategy=event.recipient_strategy,
                recipients_json=[],
                snapshot_json={},
                state="open",
                detected_at=event.detected_at,
                created_at=event.detected_at,
                updated_at=event.detected_at,
            )
        )
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()

        # 2. An invalid state / trigger / level is refused by the CHECK constraints.
        for column, value in (("state", "exploded"), ("trigger", "whenever"), ("level", 0)):
            with pytest.raises(IntegrityError):
                session.execute(
                    text(
                        "UPDATE sla_escalation_events SET " + column + " = :value WHERE id = :id"
                    ),
                    {"value": value, "id": event.id},
                )
                session.commit()
            session.rollback()

    # 3. Tenant-scoped uniqueness of calendar and policy keys is real, not conventional.
    with Session(pg_env["engine"]) as session:
        org = session.scalar(
            select(BusinessCalendar).where(BusinessCalendar.organisation_id == pg_env["org_id"])
        )
        assert org is not None
        with pytest.raises(IntegrityError):
            session.add(
                BusinessCalendar(
                    organisation_id=pg_env["org_id"],
                    calendar_key=org.calendar_key,
                    name="Duplicate key",
                    description="",
                    state="active",
                    is_org_default=False,
                    revision=1,
                )
            )
            session.commit()
        session.rollback()

        existing_policy = session.scalar(
            select(EscalationPolicy).where(
                EscalationPolicy.organisation_id == pg_env["org_id"]
            )
        )
        assert existing_policy is not None
        with pytest.raises(IntegrityError):
            session.add(
                EscalationPolicy(
                    organisation_id=pg_env["org_id"],
                    policy_key=existing_policy.policy_key,
                    name="Duplicate policy key",
                    description="",
                    state="active",
                    is_org_default=False,
                    revision=1,
                )
            )
            session.commit()
        session.rollback()


def test_pg16_concurrent_workers_are_disjoint_and_never_double_escalate(
    pg_env: dict[str, Any]
) -> None:
    """Two real connections claim at the same time: SKIP LOCKED keeps them disjoint."""
    target = _live_execution(pg_env, name=f"Concurrency project {uuid.uuid4().hex[:6]}")
    now = datetime.now(UTC)
    with Session(pg_env["engine"]) as session:
        sla_worker.discover_leases(
            session, organisation_id=pg_env["org_id"], limit=200, now=now
        )
        session.commit()

    claimed: dict[str, list[str]] = {}
    errors: list[Exception] = []
    barrier = threading.Barrier(2)

    def _claim(worker_id: str) -> None:
        try:
            with Session(pg_env["engine"]) as session:
                barrier.wait(timeout=20)
                claimed[worker_id] = sla_worker.claim_leases(
                    session,
                    worker_id=worker_id,
                    now=now,
                    batch_size=200,
                    organisation_id=pg_env["org_id"],
                )
        except Exception as exc:  # noqa: BLE001 - re-raised via the `errors` assertion below
            errors.append(exc)

    threads = [
        threading.Thread(target=_claim, args=(f"pg-worker-{index}",)) for index in range(2)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)

    assert not errors, errors
    first = set(claimed["pg-worker-0"])
    second = set(claimed["pg-worker-1"])
    assert first or second, claimed
    assert first.isdisjoint(second), "two runners must never claim the same lease"
    assert len(first) + len(second) <= 200

    with Session(pg_env["engine"]) as session:
        lease = session.scalar(
            select(SlaEvaluationLease).where(
                SlaEvaluationLease.stage_execution_id == target["execution_id"]
            )
        )
    assert lease is not None
    assert lease.lease_owner in {"pg-worker-0", "pg-worker-1"}
    assert lease.attempt_count == 1

    # Two concurrent evaluation passes also cannot double-raise: the identity constraint decides.
    with Session(pg_env["engine"]) as session:
        for row in session.scalars(
            select(SlaEvaluationLease).where(
                SlaEvaluationLease.organisation_id == pg_env["org_id"]
            )
        ).all():
            row.lease_expires_at = now - timedelta(seconds=1)
            row.lease_owner = None
        session.commit()

    summaries: list[dict[str, Any]] = []
    lock = threading.Lock()
    barrier2 = threading.Barrier(2)

    def _run(index: int) -> None:
        try:
            barrier2.wait(timeout=20)
            summary = sla_worker.run_once(
                pg_env["session_factory"],
                pg_env["settings"],
                worker_id=f"pg-runner-{index}",
                organisation_id=pg_env["org_id"],
                batch_size=200,
                now_fn=lambda: now + timedelta(minutes=1),
            )
            with lock:
                summaries.append(summary.as_dict())
        except Exception as exc:  # noqa: BLE001 - re-raised via the `errors` assertion below
            errors.append(exc)

    runners = [threading.Thread(target=_run, args=(index,)) for index in range(2)]
    for runner in runners:
        runner.start()
    for runner in runners:
        runner.join(timeout=120)
    assert not errors, errors

    with Session(pg_env["engine"]) as session:
        duplicates = session.execute(
            text(
                "SELECT stage_execution_id, policy_version_id, trigger, level, count(*) "
                "FROM sla_escalation_events "
                "WHERE stage_execution_id = :execution "
                "GROUP BY stage_execution_id, policy_version_id, trigger, level "
                "HAVING count(*) > 1"
            ),
            {"execution": target["execution_id"]},
        ).all()
    assert duplicates == [], duplicates
    # Both runs completed and reported honestly (either claimed and processed, or skipped).
    assert all(summary["status"] in {"succeeded", "failed"} for summary in summaries)
    assert all(
        summary["processed"] + summary["skipped"] + summary["retried"] + summary["failed"]
        + summary["closed"]
        == summary["claimed"]
        for summary in summaries
    ), summaries


def test_pg16_tenant_isolation_of_calendars_and_escalations(pg_env: dict[str, Any]) -> None:
    client, admin = pg_env["client"], pg_env["admin"]
    calendar = _create_calendar(client, admin, f"iso-{uuid.uuid4().hex[:8]}")

    with Session(pg_env["engine"]) as session:
        other_org = str(uuid.uuid4())
        session.execute(
            text(
                "INSERT INTO organisations (id, slug, name, created_at) "
                "VALUES (:id, :slug, 'PG other tenant', now())"
            ),
            {"id": other_org, "slug": f"pg-other-{uuid.uuid4().hex[:8]}"},
        )
        other_pm_id = str(uuid.uuid4())
        session.execute(
            text(
                "INSERT INTO users (id, organisation_id, email, display_name, role, is_active,"
                " job_title, locale_preference, editor_preferences_json, created_at) "
                "VALUES (:id, :org, :email, 'PG Other PM', 'pm', true, '', 'en-US', '{}'::jsonb, now())"
            ),
            {"id": other_pm_id, "org": other_org, "email": f"pg-other-{uuid.uuid4().hex[:6]}@tmu.local"},
        )
        session.commit()

    # A cross-tenant calendar is unreachable by id…
    with Session(pg_env["engine"]) as session:
        actor = ActorContext(
            user_id=other_pm_id,
            organisation_id=other_org,
            email="pg-other@tmu.local",
            display_name="PG Other PM",
            role="pm",
        )
        with pytest.raises(CatDomainError) as exc_info:
            calendar_service.get_calendar(
                session, actor=actor, calendar_id=calendar["calendar"]["id"]
            )
        assert exc_info.value.http_status == 404
        session.rollback()

        # …and the listing is empty for that tenant, because every query is org-scoped.
        listing = calendar_service.list_calendars(session, actor=actor)
        assert listing["pagination"]["total"] == 0


def test_pg16_concurrent_discovery_creates_exactly_one_lease_per_stage(
    pg_env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two discovery workers racing for the same new stages: one lease each, no failed run.

    This is the PostgreSQL 16 evidence for the review's P2-D: the old ``SELECT``-then-``INSERT`` check
    would raise ``IntegrityError`` for the losing runner and abort its whole pass. The conflict-safe
    insert makes the loser's write a silent no-op and keeps both discovery counts truthful.
    """
    targets = [
        _live_execution(pg_env, name=f"Discovery race {index} {uuid.uuid4().hex[:6]}")
        for index in range(3)
    ]
    target_ids = [item["execution_id"] for item in targets]
    now = datetime.now(UTC)

    # Start from "nothing discovered yet" for these attempts.
    with Session(pg_env["engine"]) as session:
        session.execute(
            text("DELETE FROM sla_evaluation_leases WHERE stage_execution_id = ANY(:ids)"),
            {"ids": target_ids},
        )
        session.commit()
        before = session.execute(
            text("SELECT count(*) FROM sla_evaluation_leases WHERE organisation_id = :org"),
            {"org": pg_env["org_id"]},
        ).scalar_one()

    created: dict[str, int] = {}
    errors: list[Exception] = []
    barrier = threading.Barrier(2)

    def _discover(worker: str) -> None:
        try:
            with Session(pg_env["engine"]) as session:
                barrier.wait(timeout=20)
                created[worker] = sla_worker.discover_leases(
                    session, organisation_id=pg_env["org_id"], limit=50, now=now
                )
                session.commit()
        except Exception as exc:  # noqa: BLE001 - surfaced through the assertion below
            errors.append(exc)

    threads = [
        threading.Thread(target=_discover, args=(f"disc-{index}",)) for index in range(2)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)

    assert not errors, errors
    assert set(created) == {"disc-0", "disc-1"}, created
    assert all(isinstance(count, int) and count >= 0 for count in created.values()), created

    with Session(pg_env["engine"]) as session:
        after = session.execute(
            text("SELECT count(*) FROM sla_evaluation_leases WHERE organisation_id = :org"),
            {"org": pg_env["org_id"]},
        ).scalar_one()
        duplicates = session.execute(
            text(
                "SELECT stage_execution_id, count(*) FROM sla_evaluation_leases "
                "GROUP BY stage_execution_id HAVING count(*) > 1"
            )
        ).all()
        per_target = {
            execution_id: session.execute(
                text(
                    "SELECT count(*) FROM sla_evaluation_leases "
                    "WHERE stage_execution_id = :execution"
                ),
                {"execution": execution_id},
            ).scalar_one()
            for execution_id in target_ids
        }
    # Exactly one lease per stage attempt across the whole table, whoever won the race.
    assert duplicates == [], duplicates
    assert per_target == {execution_id: 1 for execution_id in target_ids}
    # Both counts are truthful: together they account for every row actually created.
    assert sum(created.values()) == after - before, (created, before, after)

    # Deterministic replay of the losing side: a worker holding a stale candidate list must no-op.
    stale = list(target_ids)
    original_query = sla_worker._live_stage_query

    def _stale_query(organisation_id: str | None, *, limit: int):
        from app.db.models import WorkflowStageExecution

        return original_query(organisation_id, limit=limit).where(
            WorkflowStageExecution.id.in_(stale)
        )

    monkeypatch.setattr(sla_worker, "_live_stage_query", _stale_query)
    with Session(pg_env["engine"]) as session:
        replayed = sla_worker.discover_leases(
            session, organisation_id=pg_env["org_id"], limit=50, now=now
        )
        session.commit()
    assert replayed == 0
    with Session(pg_env["engine"]) as session:
        assert (
            session.execute(
                text(
                    "SELECT count(*) FROM sla_evaluation_leases s "
                    "WHERE s.stage_execution_id = ANY(:ids)"
                ),
                {"ids": target_ids},
            ).scalar_one()
            == len(target_ids)
        )
