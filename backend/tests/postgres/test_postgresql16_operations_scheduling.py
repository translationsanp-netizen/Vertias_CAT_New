"""Phase 20 — live PostgreSQL 16 evidence for managed operations scheduling.

What only a real PostgreSQL 16 server can prove (SQLite cannot):

* ``0033_operations_scheduling`` applies on top of ``0032`` and restores the schema exactly, and its
  downgrade **refuses** while schedule, execution, heartbeat or event history exists — because that
  history *is* the evidence of what was scheduled, what ran and what was missed;
* ``UNIQUE (schedule_id, window_key)`` — not an advisory lock and not a read-then-write check — is the
  exactly-one-execution-per-window guarantee, and the database rejects a second row for the same window
  even when the application tries;
* two scheduler ticks running concurrently against one tenant claim a given window exactly once: one
  invocation records the execution, the other reports that it claimed nothing;
* the status/trigger/attempt CHECK constraints are enforced by the server, so no code path — including a
  future one — can persist a status the platform does not understand;
* the full chain (``0001`` → ``0035_quality_adjudication_pair``) applies cleanly on PostgreSQL 16 — Phase
  21's ``0034`` and its ``0035`` correction are additive on top of ``0033``, so the Phase 20 guarantees below
  are still proved at head.

Connection resolution matches the existing PG16 suites: ``TMU_CAT_TEST_POSTGRES_URL`` when set, otherwise
an ephemeral server booted via ``pgserver``.
"""

from __future__ import annotations

import os
import tempfile
import threading
import time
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
    OperationalJobLock,
    OperationsSchedule,
    OperationsScheduleEvent,
    Organisation,
    ScheduleExecution,
    SchedulerHeartbeat,
    User,
)
from app.domain import scheduling
from app.security.auth import hash_password
from app.services import operational_cycle, schedule_service
from app.services.email_transport import InMemoryEmailTransport
from sqlalchemy import create_engine, func, inspect, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

BACKEND_DIR = Path(__file__).resolve().parents[2]
HEAD = "0035_quality_adjudication_pair"
BASE_OF_PHASE = "0032_notification_delivery"
ORG_ID = "00000000-0000-4000-8000-000000000001"
TABLES_AT_HEAD = 84
TABLES_AT_BASE = 70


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

    root = Path(tempfile.mkdtemp(prefix="tmu-cat-pg16-sched-"))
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


def _settings() -> Settings:
    return Settings(
        environment="staging",
        database_url="postgresql+psycopg://unused/unused",
        storage_backend="local",
        storage_root=Path(tempfile.mkdtemp(prefix="tmu-cat-p20-store-")),
        session_secret="11223344556677889900aabbccddeeff11223344556677889900aabbccddeeff",
        require_authenticated_session=True,
        allow_dev_actor_header=False,
        default_demo_password="Pg16Scheduling!2026",
        cors_origins="https://cat.example.org",
        email_backend="memory_test",
        email_smtp_from_address="no-reply@cat.example.org",
        public_app_base_url="https://cat.example.org",
        operations_scheduler_max_windows_per_tick=10,
    )


def _ensure_org(session: Session) -> Organisation:
    org = session.get(Organisation, ORG_ID)
    if org is None:
        org = Organisation(id=ORG_ID, name="PG16 Scheduling Org", slug="pg16-scheduling")
        session.add(org)
        session.flush()
    return org


def _seed_member(session: Session, email: str, role: str = "admin") -> User:
    _ensure_org(session)
    user = User(
        organisation_id=ORG_ID,
        email=email,
        display_name=email.split("@")[0],
        role=role,
        password_hash=hash_password("Pg16Scheduling!2026"),
        is_active=True,
    )
    session.add(user)
    session.flush()
    return user


def _seed_schedule(session: Session, *, key: str, interval_minutes: int = 60) -> OperationsSchedule:
    _ensure_org(session)
    now = datetime.now(UTC)
    row = OperationsSchedule(
        organisation_id=ORG_ID,
        schedule_key=key,
        name="PG16 operations cycle",
        cadence="interval",
        timezone="UTC",
        interval_minutes=interval_minutes,
        daily_at="06:00",
        weekdays="",
        anchor_at=now - timedelta(minutes=interval_minutes + 5),
        enabled=True,
        catch_up_policy="skip",
        grace_seconds=0,
        max_catchup_hours=24,
        max_attempts=3,
        retry_base_seconds=60,
        retry_max_seconds=300,
        version=1,
        created_at=now,
        updated_at=now,
    )
    session.add(row)
    session.flush()
    return row


def _execution(schedule: OperationsSchedule, *, window_key: str, now: datetime) -> ScheduleExecution:
    return ScheduleExecution(
        id=str(uuid.uuid4()),
        organisation_id=ORG_ID,
        schedule_id=schedule.id,
        schedule_version=1,
        window_key=window_key,
        window_start_at=now,
        scheduled_for=now,
        trigger=scheduling.TRIGGER_SCHEDULED,
        status=scheduling.STATUS_SUCCEEDED,
        attempt_count=1,
        max_attempts=3,
        lease_owner="pg16-runner",
        created_at=now,
        updated_at=now,
    )


# ── Migration ──────────────────────────────────────────────────────────────


def test_pg16_scheduling_migration_and_fail_closed_downgrade(
    pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    pg_url = _create_database(pg16_admin_url, "p20_mig")
    cfg = _alembic_cfg(pg_url, monkeypatch)

    command.upgrade(cfg, "head")
    engine = create_engine(pg_url, future=True)
    try:
        with engine.connect() as conn:
            assert "PostgreSQL 16" in str(conn.execute(text("SELECT version()")).scalar_one())
            assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == HEAD
            tables = set(inspect(conn).get_table_names()) - {"alembic_version"}
            assert len(tables) == TABLES_AT_HEAD
            assert {
                "operations_schedules",
                "schedule_executions",
                "scheduler_heartbeats",
                "operations_schedule_events",
            }.issubset(tables)
            index_names = {
                index["name"] for index in inspect(conn).get_indexes("schedule_executions")
            }
            assert {
                "ix_schedule_execution_org_started",
                "ix_schedule_execution_schedule_started",
                "ix_schedule_execution_due",
                "ix_schedule_execution_lease",
            }.issubset(index_names)

        # With no history the downgrade is a clean, reversible step. Phase 21 sits above this revision, so
        # the chain is stepped down through 0035 and 0034 first: unwinding one migration at a time is exactly
        # what a real operator does, and it proves neither strands 0033.
        command.downgrade(cfg, BASE_OF_PHASE)
        with engine.connect() as conn:
            assert (
                conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
                == BASE_OF_PHASE
            )
            tables = set(inspect(conn).get_table_names()) - {"alembic_version"}
            assert len(tables) == TABLES_AT_BASE
            assert not (tables & {"operations_schedules", "schedule_executions"})

        # Re-upgrade and create genuine history, then prove the downgrade refuses and destroys nothing.
        command.upgrade(cfg, "head")
        with Session(engine) as session:
            schedule = _seed_schedule(session, key="pg16-downgrade-guard")
            session.add(_execution(schedule, window_key="i:20261120T1000Z", now=datetime.now(UTC)))
            session.add(
                SchedulerHeartbeat(
                    worker_id="pg16-tick",
                    provider="manual",
                    status="succeeded",
                    started_at=datetime.now(UTC),
                )
            )
            session.commit()

        with pytest.raises(
            RuntimeError, match="Refusing to downgrade migration 0033_operations_scheduling"
        ):
            command.downgrade(cfg, BASE_OF_PHASE)
        with engine.connect() as conn:
            # Still at head, still holding the evidence: nothing was dropped before the refusal.
            assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == HEAD
            assert conn.execute(text("SELECT count(*) FROM operations_schedules")).scalar_one() == 1
            assert conn.execute(text("SELECT count(*) FROM schedule_executions")).scalar_one() == 1
            assert conn.execute(text("SELECT count(*) FROM scheduler_heartbeats")).scalar_one() == 1

        # Archiving the history explicitly is what the operator message asks for; then it proceeds.
        with Session(engine) as session:
            session.execute(text("DELETE FROM operations_schedule_events"))
            session.execute(text("DELETE FROM scheduler_heartbeats"))
            session.execute(text("DELETE FROM schedule_executions"))
            session.execute(text("DELETE FROM operations_schedules"))
            session.commit()
        command.downgrade(cfg, BASE_OF_PHASE)
        with engine.connect() as conn:
            assert (
                conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
                == BASE_OF_PHASE
            )
            assert len(set(inspect(conn).get_table_names()) - {"alembic_version"}) == TABLES_AT_BASE
    finally:
        engine.dispose()


def test_pg16_migration_chain_from_phase19_head_applies_cleanly(
    pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    pg_url = _create_database(pg16_admin_url, "p20_chain")
    cfg = _alembic_cfg(pg_url, monkeypatch)
    command.upgrade(cfg, BASE_OF_PHASE)
    engine = create_engine(pg_url, future=True)
    try:
        with engine.connect() as conn:
            assert (
                conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
                == BASE_OF_PHASE
            )
            assert len(set(inspect(conn).get_table_names()) - {"alembic_version"}) == TABLES_AT_BASE
        # Realistic pre-existing data must survive the additive migration untouched.
        with Session(engine) as session:
            _seed_member(session, "pre-existing@pg16.local")
            session.commit()
        command.upgrade(cfg, "head")
        with engine.connect() as conn:
            assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == HEAD
            # Additive only: no existing table gained or lost a column.
            assert len(set(inspect(conn).get_table_names()) - {"alembic_version"}) == TABLES_AT_HEAD
        with Session(engine) as session:
            assert session.scalar(select(User).where(User.email == "pre-existing@pg16.local"))
            # No fabricated schedule or execution appeared alongside the new tables.
            assert session.scalar(select(OperationsSchedule)) is None
            assert session.scalar(select(ScheduleExecution)) is None
    finally:
        engine.dispose()


# ── Constraints enforced by PostgreSQL, not only by Python ──────────────────


def test_pg16_one_execution_per_window_is_enforced_by_the_database(
    pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    pg_url = _create_database(pg16_admin_url, "p20_unique")
    cfg = _alembic_cfg(pg_url, monkeypatch)
    command.upgrade(cfg, "head")
    engine = create_engine(pg_url, future=True)
    try:
        now = datetime.now(UTC)
        with Session(engine) as session:
            schedule = _seed_schedule(session, key="pg16-unique-window")
            session.add(_execution(schedule, window_key="i:20261120T1000Z", now=now))
            session.commit()
            schedule_id = schedule.id

        # The database — not the service — refuses a second row for the same window.
        with Session(engine) as session:
            schedule = session.get(OperationsSchedule, schedule_id)
            assert schedule is not None
            session.add(_execution(schedule, window_key="i:20261120T1000Z", now=now))
            with pytest.raises(IntegrityError, match="uq_schedule_execution_window"):
                session.commit()

        # A different window for the same schedule is fine, and so is the same window for another
        # schedule: the guarantee is per (schedule, window), not a global mutex.
        with Session(engine) as session:
            schedule = session.get(OperationsSchedule, schedule_id)
            assert schedule is not None
            session.add(_execution(schedule, window_key="i:20261120T1100Z", now=now))
            other = _seed_schedule(session, key="pg16-unique-window-other")
            session.add(_execution(other, window_key="i:20261120T1000Z", now=now))
            session.commit()

        with engine.connect() as conn:
            assert conn.execute(text("SELECT count(*) FROM schedule_executions")).scalar_one() == 3

        # Status, trigger and attempt bounds are server-side guarantees too.
        with Session(engine) as session:
            schedule = session.get(OperationsSchedule, schedule_id)
            assert schedule is not None
            bad = _execution(schedule, window_key="i:20261120T1200Z", now=now)
            bad.status = "invented"
            session.add(bad)
            with pytest.raises(IntegrityError, match="ck_schedule_execution_status"):
                session.commit()
        with Session(engine) as session:
            schedule = session.get(OperationsSchedule, schedule_id)
            assert schedule is not None
            bad_trigger = _execution(schedule, window_key="i:20261120T1300Z", now=now)
            bad_trigger.trigger = "whenever"
            session.add(bad_trigger)
            with pytest.raises(IntegrityError, match="ck_schedule_execution_trigger"):
                session.commit()
        with Session(engine) as session:
            schedule = session.get(OperationsSchedule, schedule_id)
            assert schedule is not None
            bad_attempts = _execution(schedule, window_key="i:20261120T1400Z", now=now)
            bad_attempts.attempt_count = -1
            session.add(bad_attempts)
            with pytest.raises(IntegrityError, match="ck_schedule_execution_attempts"):
                session.commit()
        # …and a schedule's cadence cannot be invented either.
        with Session(engine) as session:
            schedule = session.get(OperationsSchedule, schedule_id)
            assert schedule is not None
            schedule.cadence = "sometimes"
            with pytest.raises(IntegrityError, match="ck_operations_schedule_cadence"):
                session.commit()
    finally:
        engine.dispose()


def test_pg16_concurrent_ticks_claim_each_window_exactly_once(
    pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The headline Phase 20 guarantee, proven against a real server with two real connections."""
    pg_url = _create_database(pg16_admin_url, "p20_tick")
    cfg = _alembic_cfg(pg_url, monkeypatch)
    command.upgrade(cfg, "head")
    engine = create_engine(pg_url, future=True, pool_size=8, max_overflow=8)
    try:
        with Session(engine) as session:
            schedule = _seed_schedule(session, key="pg16-concurrent-window")
            session.commit()
            schedule_id = schedule.id

        settings = _settings()
        now = datetime.now(UTC)
        results: list[dict[str, Any]] = []
        errors: list[BaseException] = []
        barrier = threading.Barrier(2)

        def run(worker_id: str) -> None:
            try:
                barrier.wait(timeout=30)
                results.append(
                    schedule_service.run_tick(
                        lambda: Session(engine),
                        settings,
                        worker_id=worker_id,
                        now_fn=lambda: now,
                        transport=InMemoryEmailTransport(),
                        organisation_id=ORG_ID,
                    )
                )
            except BaseException as exc:  # pragma: no cover - surfaced by the assertion below
                errors.append(exc)

        threads = [threading.Thread(target=run, args=(f"pg16-tick-{index}",)) for index in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=180)

        assert not errors, errors
        with Session(engine) as session:
            rows = session.scalars(
                select(ScheduleExecution).where(ScheduleExecution.schedule_id == schedule_id)
            ).all()
        # Exactly one execution row for the window, whoever won.
        assert len(rows) == 1
        assert rows[0].status == scheduling.STATUS_SUCCEEDED
        assert rows[0].attempt_count == 1
        # One invocation did the work and one said it did not; neither invented a fake run.
        assert sum(int(item["executions_claimed"]) for item in results) == 1
        assert sum(int(item["executions_completed"]) for item in results) == 1
        assert {item["status"] for item in results} <= {"succeeded", "skipped_locked"}

        # A third tick with the window already used claims nothing at all.
        third = schedule_service.run_tick(
            lambda: Session(engine),
            settings,
            worker_id="pg16-tick-3",
            now_fn=lambda: now + timedelta(seconds=20),
            transport=InMemoryEmailTransport(),
            organisation_id=ORG_ID,
        )
        assert third["executions_claimed"] == 0
        with Session(engine) as session:
            assert (
                session.scalar(
                    select(ScheduleExecution).where(ScheduleExecution.schedule_id == schedule_id)
                )
                is not None
            )
            assert (
                len(
                    session.scalars(
                        select(ScheduleExecution).where(
                            ScheduleExecution.schedule_id == schedule_id
                        )
                    ).all()
                )
                == 1
            )

        # Both ticks wrote a heartbeat: invocation evidence is separate from execution evidence.
        with Session(engine) as session:
            heartbeats = session.scalars(select(SchedulerHeartbeat)).all()
        assert len(heartbeats) == 3
        assert {item.status for item in heartbeats} <= {"succeeded", "skipped_locked"}
    finally:
        engine.dispose()


def test_pg16_retry_claim_is_atomic_and_keeps_one_row(
    pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A retry is a conditional ``UPDATE`` on the window's single row, not a second insert."""
    pg_url = _create_database(pg16_admin_url, "p20_retry")
    cfg = _alembic_cfg(pg_url, monkeypatch)
    command.upgrade(cfg, "head")
    engine = create_engine(pg_url, future=True, pool_size=8, max_overflow=8)
    try:
        now = datetime.now(UTC)
        with Session(engine) as session:
            schedule = _seed_schedule(session, key="pg16-retry-claim")
            execution = _execution(schedule, window_key="i:20261120T1000Z", now=now)
            execution.status = scheduling.STATUS_FAILED
            execution.attempt_count = 1
            execution.max_attempts = 3
            execution.next_attempt_at = now - timedelta(minutes=1)
            session.add(execution)
            session.commit()
            execution_id, schedule_id = execution.id, schedule.id

        claimed: list[bool] = []
        barrier = threading.Barrier(2)

        def claim(owner: str) -> None:
            with Session(engine) as session:
                barrier.wait(timeout=30)
                # The retry claim now takes the planned window (claiming is just-in-time); the conditional
                # UPDATE it runs is unchanged, which is what this test proves.
                row = schedule_service._claim_retry(
                    session,
                    plan=schedule_service._PlannedWindow(
                        schedule_id=schedule_id,
                        schedule_key="pg16-retry-claim",
                        organisation_id=ORG_ID,
                        schedule_version=1,
                        max_attempts=3,
                        cycle_batch_size=100,
                        retry_base_seconds=60,
                        retry_max_seconds=300,
                        action="retry",
                        trigger=scheduling.TRIGGER_SCHEDULED,
                        window_key="i:20261120T1000Z",
                        window_start_at=now,
                        scheduled_for=now,
                        execution_id=execution_id,
                    ),
                    owner=owner,
                    now=now,
                    lease_seconds=900,
                )
                claimed.append(row is not None)

        threads = [threading.Thread(target=claim, args=(f"pg16-retry-{index}",)) for index in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=120)

        # Exactly one of the two claims wins; the attempt count moved once, and no row was duplicated.
        assert sorted(claimed) == [False, True]
        with Session(engine) as session:
            rows = session.scalars(
                select(ScheduleExecution).where(ScheduleExecution.schedule_id == schedule_id)
            ).all()
        assert len(rows) == 1
        assert rows[0].attempt_count == 2
        assert rows[0].status == scheduling.STATUS_CLAIMED
    finally:
        engine.dispose()


def test_pg16_tenant_isolation_is_structural(
    pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every Phase 20 row carries its tenant; a cascade delete of the tenant cannot orphan evidence."""
    pg_url = _create_database(pg16_admin_url, "p20_tenant")
    cfg = _alembic_cfg(pg_url, monkeypatch)
    command.upgrade(cfg, "head")
    engine = create_engine(pg_url, future=True)
    try:
        other_org_id = str(uuid.uuid4())
        with Session(engine) as session:
            _ensure_org(session)
            session.add(Organisation(id=other_org_id, name="Other", slug="pg16-other-tenant"))
            first = _seed_schedule(session, key="pg16-tenant-a")
            session.add(_execution(first, window_key="i:20261120T1000Z", now=datetime.now(UTC)))
            session.commit()

        # Uniqueness of a schedule key is per tenant, so two tenants may use the same key.
        with Session(engine) as session:
            session.add(
                OperationsSchedule(
                    organisation_id=other_org_id,
                    schedule_key="pg16-tenant-a",
                    name="Same key, different tenant",
                    cadence="interval",
                    timezone="UTC",
                    interval_minutes=60,
                    daily_at="06:00",
                    weekdays="",
                    anchor_at=datetime.now(UTC) - timedelta(hours=2),
                    enabled=True,
                    catch_up_policy="skip",
                    grace_seconds=0,
                    max_catchup_hours=24,
                    max_attempts=3,
                    retry_base_seconds=60,
                    retry_max_seconds=300,
                    version=1,
                    created_at=datetime.now(UTC),
                    updated_at=datetime.now(UTC),
                )
            )
            session.commit()
        with engine.connect() as conn:
            assert conn.execute(text("SELECT count(*) FROM operations_schedules")).scalar_one() == 2
            # Deleting the tenant removes its schedules and executions rather than orphaning them.
            conn.execute(text("DELETE FROM organisations WHERE id = :id"), {"id": ORG_ID})
            conn.commit()
            assert conn.execute(text("SELECT count(*) FROM operations_schedules")).scalar_one() == 1
            assert conn.execute(text("SELECT count(*) FROM schedule_executions")).scalar_one() == 0
    finally:
        engine.dispose()


# ── Phase 20 reliability corrections: conditional recovery and lease behaviour ──────────────────


def _stale_execution(
    session: Session,
    schedule: OperationsSchedule,
    *,
    window_key: str,
    now: datetime,
    lease_expired_seconds: int = 60,
    status: str = scheduling.STATUS_RUNNING,
    owner: str = "dead-pg16-worker",
) -> ScheduleExecution:
    row = ScheduleExecution(
        id=str(uuid.uuid4()),
        organisation_id=ORG_ID,
        schedule_id=schedule.id,
        schedule_version=1,
        window_key=window_key,
        window_start_at=now - timedelta(hours=1),
        scheduled_for=now - timedelta(hours=1),
        trigger=scheduling.TRIGGER_SCHEDULED,
        status=status,
        attempt_count=1,
        max_attempts=3,
        lease_owner=owner,
        lease_expires_at=now - timedelta(seconds=lease_expired_seconds),
        started_at=now - timedelta(minutes=30),
        created_at=now,
        updated_at=now,
    )
    session.add(row)
    session.flush()
    return row


def test_pg16_concurrent_recovery_transitions_each_execution_exactly_once(
    pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two invocations recovering the same scope: one transition, one abandonment event, per execution.

    PostgreSQL is what makes this a real test: the losing ``UPDATE`` blocks on the winner's write, and under
    ``READ COMMITTED`` its predicate is then re-evaluated against the committed row — which is no longer
    live — so it matches zero rows and writes no evidence.
    """
    pg_url = _create_database(pg16_admin_url, "p20_recover")
    cfg = _alembic_cfg(pg_url, monkeypatch)
    command.upgrade(cfg, "head")
    engine = create_engine(pg_url, future=True, pool_size=8, max_overflow=8)
    try:
        now = datetime.now(UTC)
        with Session(engine) as session:
            schedule = _seed_schedule(session, key="pg16-recovery-race")
            first = _stale_execution(session, schedule, window_key="i:20261120T0800Z", now=now)
            second = _stale_execution(session, schedule, window_key="i:20261120T0900Z", now=now)
            # A third window is live and healthy: it must never be touched by recovery.
            live = _stale_execution(
                session, schedule, window_key="i:20261120T1000Z", now=now, lease_expired_seconds=-600
            )
            session.commit()
            ids = [first.id, second.id, live.id]

        recovered: list[list[dict[str, Any]]] = []
        errors: list[BaseException] = []
        barrier = threading.Barrier(2)

        def recover() -> None:
            try:
                barrier.wait(timeout=30)
                with Session(engine) as session:
                    recovered.append(
                        schedule_service._recover_stale_executions(
                            session, now=now, organisation_id=ORG_ID
                        )
                    )
            except BaseException as exc:  # pragma: no cover - surfaced by the assertion below
                errors.append(exc)

        threads = [threading.Thread(target=recover) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=180)

        assert not errors, errors
        flattened = [item for batch in recovered for item in batch]
        assert len(flattened) == 2
        assert sorted(item["execution_id"] for item in flattened) == sorted(ids[:2])
        assert len({item["execution_id"] for item in flattened}) == 2
        # Each invocation reported only what it itself transitioned.
        assert all(len(batch) <= 2 for batch in recovered)

        with Session(engine) as session:
            rows = {
                row.id: row
                for row in session.scalars(
                    select(ScheduleExecution).where(ScheduleExecution.id.in_(ids))
                ).all()
            }
            events = session.scalars(
                select(OperationsScheduleEvent).where(
                    OperationsScheduleEvent.event_type == "execution_abandoned"
                )
            ).all()
        assert rows[ids[0]].status == scheduling.STATUS_ABANDONED
        assert rows[ids[1]].status == scheduling.STATUS_ABANDONED
        assert rows[ids[2]].status == scheduling.STATUS_RUNNING  # untouched: its lease is valid
        assert sorted(event.execution_id for event in events) == sorted(ids[:2])
        # The requeue is faithful: attempts remain, so the window is due again.
        assert rows[ids[0]].next_attempt_at is not None
        assert rows[ids[0]].attempt_count == 1
        assert all(event.actor_id is None for event in events)
        assert all(event.actor_role == "worker" for event in events)
        assert len(recovered) == 2, "both racing invocations must report a result"

        # ── The sharpest form of the race: one row, two invocations, one transition ─────────────
        with Session(engine) as session:
            schedule = _seed_schedule(session, key="pg16-recovery-single")
            single = _stale_execution(session, schedule, window_key="i:20261120T0700Z", now=now)
            session.commit()
            single_id = single.id

        outcomes: list[dict[str, Any] | None] = []
        errors.clear()
        barrier_single = threading.Barrier(2)

        def recover_single() -> None:
            try:
                barrier_single.wait(timeout=30)
                with Session(engine) as session:
                    outcomes.append(
                        schedule_service.recover_execution(
                            session, execution_id=single_id, now=now
                        )
                    )
                    session.commit()
            except BaseException as exc:  # pragma: no cover - surfaced by the assertion below
                errors.append(exc)

        racers = [threading.Thread(target=recover_single) for _ in range(2)]
        for thread in racers:
            thread.start()
        for thread in racers:
            thread.join(timeout=180)

        assert not errors, errors
        assert len(outcomes) == 2
        assert sum(1 for item in outcomes if item is not None) == 1
        with Session(engine) as session:
            single_row = session.get(ScheduleExecution, single_id)
            single_events = session.scalar(
                select(func.count())
                .select_from(OperationsScheduleEvent)
                .where(
                    OperationsScheduleEvent.execution_id == single_id,
                    OperationsScheduleEvent.event_type == "execution_abandoned",
                )
            )
        assert single_row is not None
        assert single_row.status == scheduling.STATUS_ABANDONED
        assert int(single_events or 0) == 1
    finally:
        engine.dispose()


def test_pg16_recovery_leaves_alone_a_window_whose_worker_finishes_first(
    pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A candidate that finishes (or renews) between the scan and the transition is not abandoned."""
    pg_url = _create_database(pg16_admin_url, "p20_finish")
    cfg = _alembic_cfg(pg_url, monkeypatch)
    command.upgrade(cfg, "head")
    engine = create_engine(pg_url, future=True)
    try:
        now = datetime.now(UTC)
        with Session(engine) as session:
            schedule = _seed_schedule(session, key="pg16-finish-race")
            stale = _stale_execution(session, schedule, window_key="i:20261120T0800Z", now=now)
            renewed = _stale_execution(session, schedule, window_key="i:20261120T0900Z", now=now)
            session.commit()
            stale_id, renewed_id = stale.id, renewed.id

        # Scan: both are candidates (their leases really have expired).
        with Session(engine) as session:
            candidates = schedule_service.stale_candidates(
                session, now=now, organisation_id=ORG_ID
            )
        assert {stale_id, renewed_id} <= set(candidates)

        # A worker finishes one and renews the other — both before the transition runs.
        with Session(engine) as session:
            row = session.get(ScheduleExecution, stale_id)
            assert row is not None
            row.status = scheduling.STATUS_SUCCEEDED
            row.lease_expires_at = None
            row.finished_at = now
            session.commit()
        assert (
            schedule_service._renew_lease(
                lambda: Session(engine),
                execution_id=renewed_id,
                owner="dead-pg16-worker",
                now=now,
                lease_seconds=900,
            )
            is True
        )

        with Session(engine) as session:
            assert schedule_service.recover_execution(session, execution_id=stale_id, now=now) is None
            assert schedule_service.recover_execution(session, execution_id=renewed_id, now=now) is None
            session.commit()

        with Session(engine) as session:
            finished = session.get(ScheduleExecution, stale_id)
            retried = session.get(ScheduleExecution, renewed_id)
            event_count = session.scalar(
                select(func.count())
                .select_from(OperationsScheduleEvent)
                .where(OperationsScheduleEvent.event_type == "execution_abandoned")
            )
        assert finished is not None and finished.status == scheduling.STATUS_SUCCEEDED
        assert finished.error_class == ""
        assert retried is not None and retried.status == scheduling.STATUS_RUNNING
        assert retried.error_class == ""
        assert retried.lease_owner == "dead-pg16-worker"
        assert int(event_count or 0) == 0  # no evidence invented for work that was not abandoned
    finally:
        engine.dispose()


def test_pg16_just_in_time_lease_covers_execution_and_renewal_is_owner_fenced(
    pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The lease starts when the window starts, is extendable by its owner, and is not stealable."""
    pg_url = _create_database(pg16_admin_url, "p20_lease")
    cfg = _alembic_cfg(pg_url, monkeypatch)
    command.upgrade(cfg, "head")
    engine = create_engine(pg_url, future=True)
    try:
        now = datetime.now(UTC)
        lease_seconds = 900
        with Session(engine) as session:
            schedule = _seed_schedule(session, key="pg16-lease", interval_minutes=60)
            session.commit()
            schedule_id = schedule.id

        # Claim the way the tick now does: immediately before execution, stamping the lease then.
        with Session(engine) as session:
            schedule = session.get(OperationsSchedule, schedule_id)
            assert schedule is not None
            spec = schedule_service.spec_for(schedule)
            window = scheduling.latest_window(spec, now)
            assert window is not None
            plan = schedule_service._PlannedWindow(
                schedule_id=str(schedule.id),
                schedule_key=schedule.schedule_key,
                organisation_id=str(schedule.organisation_id),
                schedule_version=1,
                max_attempts=3,
                cycle_batch_size=100,
                retry_base_seconds=60,
                retry_max_seconds=300,
                action="scheduled",
                trigger=scheduling.TRIGGER_SCHEDULED,
                window_key=window.key,
                window_start_at=window.start_at,
                scheduled_for=window.scheduled_for,
            )
            claimed = schedule_service._claim_new_execution(
                session, plan=plan, owner="pg16-lease-owner", now=now, lease_seconds=lease_seconds
            )
        assert claimed is not None

        with Session(engine) as session:
            row = session.get(ScheduleExecution, claimed.execution_id)
            assert row is not None
            started = ensure_utc_from_db(row.started_at)
            expires = ensure_utc_from_db(row.lease_expires_at)
            assert started == now
            assert expires - started >= timedelta(seconds=lease_seconds)
            assert row.lease_owner == "pg16-lease-owner"
            # Nothing about this window is recoverable while its lease runs.
            assert (
                schedule_service.recover_execution(session, execution_id=row.id, now=now) is None
            )
            session.commit()

        # Renewal extends it, but only for the owner.
        assert (
            schedule_service._renew_lease(
                lambda: Session(engine),
                execution_id=claimed.execution_id,
                owner="not-the-owner",
                now=now + timedelta(seconds=60),
                lease_seconds=lease_seconds,
            )
            is False
        )
        assert (
            schedule_service._renew_lease(
                lambda: Session(engine),
                execution_id=claimed.execution_id,
                owner="pg16-lease-owner",
                now=now + timedelta(seconds=60),
                lease_seconds=lease_seconds,
            )
            is True
        )
        with Session(engine) as session:
            row = session.get(ScheduleExecution, claimed.execution_id)
            assert row is not None
            extended = ensure_utc_from_db(row.lease_expires_at)
            assert extended >= now + timedelta(seconds=60 + lease_seconds - 1)
            # A window that keeps renewing is never recovered past its original lease.
            original_expiry = now + timedelta(seconds=lease_seconds)
            assert (
                schedule_service.recover_execution(
                    session, execution_id=row.id, now=original_expiry + timedelta(seconds=1)
                )
                is None
            )
            session.commit()
            assert row.status == scheduling.STATUS_CLAIMED
    finally:
        engine.dispose()


def ensure_utc_from_db(value: datetime | None) -> datetime:
    """PostgreSQL returns aware datetimes; normalise defensively so the assertion is about the instant."""
    assert value is not None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


# ── Follow-up review: tick-lock renewal, dry-run non-mutation, global-vs-tenant exclusion ──────

SECOND_ORG_ID = "00000000-0000-4000-8000-0000000000b2"


def _aware(value: datetime | None) -> datetime:
    assert value is not None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _seed_schedule_for(
    session: Session, *, organisation_id: str, key: str, interval_minutes: int = 60
) -> OperationsSchedule:
    if organisation_id != ORG_ID and session.get(Organisation, organisation_id) is None:
        session.add(
            Organisation(id=organisation_id, name="PG16 Second Tenant", slug="pg16-second-tenant")
        )
        session.flush()
    now = datetime.now(UTC)
    row = OperationsSchedule(
        organisation_id=organisation_id,
        schedule_key=key,
        name="PG16 scope schedule",
        cadence="interval",
        timezone="UTC",
        interval_minutes=interval_minutes,
        daily_at="06:00",
        weekdays="",
        anchor_at=now - timedelta(minutes=interval_minutes + 5),
        enabled=True,
        catch_up_policy="skip",
        grace_seconds=0,
        max_catchup_hours=24,
        max_attempts=3,
        retry_base_seconds=60,
        retry_max_seconds=300,
        version=1,
        created_at=now,
        updated_at=now,
    )
    session.add(row)
    session.flush()
    return row


def _stale_running_execution(
    session: Session,
    schedule: OperationsSchedule,
    *,
    window_key: str,
    now: datetime,
    organisation_id: str = ORG_ID,
) -> ScheduleExecution:
    row = ScheduleExecution(
        id=str(uuid.uuid4()),
        organisation_id=organisation_id,
        schedule_id=schedule.id,
        schedule_version=1,
        window_key=window_key,
        window_start_at=now - timedelta(hours=2),
        scheduled_for=now - timedelta(hours=2),
        trigger=scheduling.TRIGGER_SCHEDULED,
        status=scheduling.STATUS_RUNNING,
        attempt_count=1,
        max_attempts=3,
        lease_owner="pg16-dead-worker",
        lease_expires_at=now - timedelta(minutes=5),
        started_at=now - timedelta(hours=1),
        error_class="",
        created_at=now,
        updated_at=now,
    )
    session.add(row)
    session.flush()
    return row


def _cycle_summary() -> dict[str, Any]:
    return {
        "status": "succeeded",
        "exit_code": 0,
        "error_class": "",
        "steps": [
            {"order": 1, "name": "sla_evaluation", "ran": True, "status": "succeeded"},
            {"order": 2, "name": "notification_delivery", "ran": True, "status": "succeeded"},
        ],
        "sla": {"status": "succeeded", "error_class": "", "claimed": 0, "processed": 0},
        "delivery": {"status": "succeeded", "error_class": "", "claimed": 0, "delivered": 0},
    }


def test_pg16_tick_lock_renewal_is_owner_fenced(
    pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``renew_lock`` extends only the caller's own row — never a later owner's, never a released one."""
    pg_url = _create_database(pg16_admin_url, "p20_renew")
    cfg = _alembic_cfg(pg_url, monkeypatch)
    command.upgrade(cfg, "head")
    engine = create_engine(pg_url, future=True)
    try:
        now = datetime.now(UTC)
        key = schedule_service._lock_key(ORG_ID)
        with Session(engine) as session:
            assert operational_cycle.acquire_lock(
                session, lock_key=key, owner="leader", now=now, ttl_seconds=30
            )
        original = _aware(
            Session(engine).get(OperationalJobLock, key).expires_at  # type: ignore[union-attr]
        )

        # 1. The owner renews: the deadline moves, ownership does not.
        with Session(engine) as session:
            assert operational_cycle.renew_lock(
                session, lock_key=key, owner="leader", now=now + timedelta(seconds=20), ttl_seconds=30
            )
        renewed = _aware(
            Session(engine).get(OperationalJobLock, key).expires_at  # type: ignore[union-attr]
        )
        assert renewed == now + timedelta(seconds=50) > original

        # 2. A different owner cannot renew it, and cannot take it while it is live.
        with Session(engine) as session:
            assert (
                operational_cycle.renew_lock(
                    session, lock_key=key, owner="stranger", now=now + timedelta(seconds=21),
                    ttl_seconds=30,
                )
                is False
            )
        with Session(engine) as session:
            assert (
                operational_cycle.acquire_lock(
                    session, lock_key=key, owner="stranger", now=now + timedelta(seconds=22),
                    ttl_seconds=30,
                )
                is False
            )
        with Session(engine) as session:
            assert operational_cycle.lock_status(session, lock_key=key, now=now + timedelta(seconds=23))[
                "owner"
            ] == "leader"

        # 3. Once it expires, a later owner may take it — and the old owner is then a spectator.
        takeover = now + timedelta(seconds=51)
        with Session(engine) as session:
            assert operational_cycle.acquire_lock(
                session, lock_key=key, owner="later", now=takeover, ttl_seconds=600
            )
        later_deadline = _aware(
            Session(engine).get(OperationalJobLock, key).expires_at  # type: ignore[union-attr]
        )
        with Session(engine) as session:
            assert (
                operational_cycle.renew_lock(
                    session, lock_key=key, owner="leader", now=takeover + timedelta(seconds=1),
                    ttl_seconds=600,
                )
                is False
            )
            assert (
                operational_cycle.release_lock(
                    session, lock_key=key, owner="leader", now=takeover + timedelta(seconds=2)
                )
                is False
            )
        with Session(engine) as session:
            row = session.get(OperationalJobLock, key)
        assert row is not None
        assert row.owner == "later"
        assert row.released_at is None
        assert _aware(row.expires_at) == later_deadline

        # 4. A released lock is not renewed back into existence.
        with Session(engine) as session:
            assert operational_cycle.release_lock(
                session, lock_key=key, owner="later", now=takeover + timedelta(seconds=3)
            )
        with Session(engine) as session:
            assert (
                operational_cycle.renew_lock(
                    session, lock_key=key, owner="later", now=takeover + timedelta(seconds=4),
                    ttl_seconds=600,
                )
                is False
            )
    finally:
        engine.dispose()


def test_pg16_a_renewed_tick_lock_keeps_a_concurrent_tick_out(
    pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A tick that outlives its lock TTL still owns the scope, across two real PostgreSQL connections.

    The virtual clock makes this deterministic, and the clock is advanced in steps *smaller than the TTL* —
    as real elapsed time is — with each step waiting until the row's deadline has actually been extended. A
    single jump past the TTL would (correctly) be an expired lease, which is not renewable at all. After
    300 s of virtual time on a 30 s lock a second invocation arrives; at that moment the original deadline is
    long past, so only a renewed lease can refuse it.
    """
    pg_url = _create_database(pg16_admin_url, "p20_ttl")
    cfg = _alembic_cfg(pg_url, monkeypatch)
    command.upgrade(cfg, "head")
    engine = create_engine(pg_url, future=True, pool_size=8, max_overflow=8)
    try:
        with Session(engine) as session:
            schedule = _seed_schedule(session, key="pg16-renewed-lock")
            session.commit()
            schedule_id = schedule.id

        settings = _settings().model_copy(update={"operations_scheduler_lock_seconds": 30})
        t0 = datetime.now(UTC)
        clock = [t0]
        key = schedule_service._lock_key(ORG_ID)
        original_deadline = t0 + timedelta(seconds=30)
        late: list[dict[str, Any]] = []

        def slow_cycle(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
            # 10 s steps against a 30 s lease: each step must be met by a renewal, or the next one expires.
            for _ in range(30):
                clock[0] = clock[0] + timedelta(seconds=10)
                target = clock[0] + timedelta(seconds=29)
                renewed = False
                give_up_at = time.monotonic() + 40.0
                while time.monotonic() < give_up_at:
                    with Session(engine) as session:
                        row = session.get(OperationalJobLock, key)
                    assert row is not None, "the tick must hold its scope lock while executing"
                    if _aware(row.expires_at) >= target:
                        renewed = True
                        break
                    time.sleep(0.02)
                assert renewed, "the tick lock was not renewed as the clock advanced"
            late.append(
                schedule_service.run_tick(
                    lambda: Session(engine),
                    settings,
                    worker_id="pg16-late-tick",
                    now_fn=lambda: clock[0],
                    transport=InMemoryEmailTransport(),
                    organisation_id=ORG_ID,
                )
            )
            return _cycle_summary()

        monkeypatch.setattr(schedule_service.operational_cycle, "run_cycle", slow_cycle)
        monkeypatch.setattr(schedule_service, "_tick_lock_renewal_seconds", lambda _ttl: 0.1)

        summary = schedule_service.run_tick(
            lambda: Session(engine),
            settings,
            worker_id="pg16-long-tick",
            now_fn=lambda: clock[0],
            transport=InMemoryEmailTransport(),
            organisation_id=ORG_ID,
        )

        assert summary["status"] == "succeeded", summary
        assert summary["lock_ttl_seconds"] == 30
        assert summary["tick_lock_renewals"] >= 1
        assert summary["tick_lock_lost"] == []
        assert summary["executions_claimed"] == 1

        assert len(late) == 1
        assert late[0]["status"] == "skipped_locked"
        assert late[0]["lock_acquired"] is False
        assert late[0]["executions_claimed"] == 0

        # Exactly one execution row, and the original TTL really had passed.
        with Session(engine) as session:
            rows = session.scalars(
                select(ScheduleExecution).where(ScheduleExecution.schedule_id == schedule_id)
            ).all()
        assert len(rows) == 1
        assert rows[0].status == scheduling.STATUS_SUCCEEDED
        assert original_deadline <= clock[0]

        # And after release the next invocation is allowed in normally.
        clock[0] = clock[0] + timedelta(seconds=1)
        after = schedule_service.run_tick(
            lambda: Session(engine),
            settings,
            worker_id="pg16-after",
            now_fn=lambda: clock[0],
            transport=InMemoryEmailTransport(),
            organisation_id=ORG_ID,
        )
        assert after["lock_acquired"] is True
        assert after["executions_claimed"] == 0  # nothing due; never a second row
    finally:
        engine.dispose()


def test_pg16_a_dry_run_never_recovers_claims_or_touches_an_expired_execution(
    pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Dry run against a genuinely stale row on PostgreSQL: nothing but the labelled heartbeat changes."""
    pg_url = _create_database(pg16_admin_url, "p20_dry")
    cfg = _alembic_cfg(pg_url, monkeypatch)
    command.upgrade(cfg, "head")
    engine = create_engine(pg_url, future=True)
    try:
        now = datetime.now(UTC)
        with Session(engine) as session:
            schedule = _seed_schedule(session, key="pg16-dry-run")
            stale = _stale_running_execution(session, schedule, window_key="i:20261120T0600Z", now=now)
            session.commit()
            schedule_id, stale_id = schedule.id, stale.id

        def forbidden(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
            raise AssertionError("a dry run must never execute the operational cycle")

        monkeypatch.setattr(schedule_service.operational_cycle, "run_cycle", forbidden)

        def snapshot() -> dict[str, Any]:
            with Session(engine) as session:
                row = session.get(ScheduleExecution, stale_id)
                assert row is not None
                return {
                    "status": row.status,
                    "lease_owner": row.lease_owner,
                    "lease_expires_at": _aware(row.lease_expires_at),
                    "attempt_count": row.attempt_count,
                    "next_attempt_at": row.next_attempt_at,
                    "finished_at": row.finished_at,
                    "error_class": row.error_class,
                    "events": int(
                        session.scalar(
                            select(func.count())
                            .select_from(OperationsScheduleEvent)
                            .where(OperationsScheduleEvent.execution_id == stale_id)
                        )
                        or 0
                    ),
                }

        before = snapshot()
        assert before["status"] == scheduling.STATUS_RUNNING

        summary = schedule_service.run_tick(
            lambda: Session(engine),
            _settings(),
            worker_id="pg16-dry-run",
            now_fn=lambda: now,
            organisation_id=ORG_ID,
            dry_run=True,
        )

        assert summary["status"] == "succeeded"
        assert summary["dry_run"] is True
        assert summary["stale_recovered"] == 0
        assert summary["recovered_executions"] == []
        assert summary["executions_claimed"] == 0
        assert snapshot() == before
        # The plan is still reported, marked as *not* claimed.
        assert any(item["schedule_id"] == schedule_id for item in summary["executions"])
        assert all(item["claimed"] is False and item["reason"] == "dry_run" for item in summary["executions"])

        with Session(engine) as session:
            heartbeat = session.get(SchedulerHeartbeat, summary["heartbeat_id"])
            assert heartbeat is not None
            assert heartbeat.mode == "dry_run"
            assert heartbeat.status == "succeeded"
            assert heartbeat.executions_claimed == 0
            assert heartbeat.stale_recovered == 0

        # The next *real* tick does recover it: proof the dry run did not, rather than could not.
        monkeypatch.setattr(
            schedule_service.operational_cycle, "run_cycle", lambda *a, **k: _cycle_summary()
        )
        real = schedule_service.run_tick(
            lambda: Session(engine),
            _settings(),
            worker_id="pg16-real-tick",
            now_fn=lambda: now + timedelta(seconds=5),
            transport=InMemoryEmailTransport(),
            organisation_id=ORG_ID,
        )
        assert real["stale_recovered"] == 1
        assert [item["execution_id"] for item in real["recovered_executions"]] == [stale_id]
    finally:
        engine.dispose()


def test_pg16_a_global_tick_defers_a_scope_a_tenant_tick_holds(
    pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Global-vs-tenant, order 1: the global tick leaves the tenant's organisation completely alone.

    "Completely" is the point: it does not claim, and it does not *recover* the tenant's abandoned
    execution either, because a live tenant tick owns that decision.
    """
    pg_url = _create_database(pg16_admin_url, "p20_global_first")
    cfg = _alembic_cfg(pg_url, monkeypatch)
    command.upgrade(cfg, "head")
    engine = create_engine(pg_url, future=True)
    try:
        now = datetime.now(UTC)
        with Session(engine) as session:
            schedule = _seed_schedule(session, key="pg16-deferred-scope")
            stale = _stale_running_execution(
                session, schedule, window_key="i:20261120T0500Z", now=now
            )
            session.commit()
            schedule_id, stale_id = schedule.id, stale.id

        monkeypatch.setattr(
            schedule_service.operational_cycle, "run_cycle", lambda *a, **k: _cycle_summary()
        )
        tenant_key = schedule_service._lock_key(ORG_ID)
        with Session(engine) as session:
            assert operational_cycle.acquire_lock(
                session, lock_key=tenant_key, owner="pg16-tenant", now=now, ttl_seconds=600
            )
        try:
            summary = schedule_service.run_tick(
                lambda: Session(engine),
                _settings(),
                worker_id="pg16-global",
                now_fn=lambda: now,
                transport=InMemoryEmailTransport(),
            )
            assert summary["scopes_deferred"] == [ORG_ID]
            assert summary["stale_recovered"] == 0
            assert summary["executions_claimed"] == 0
            with Session(engine) as session:
                row = session.get(ScheduleExecution, stale_id)
                assert row is not None and row.status == scheduling.STATUS_RUNNING
                abandoned = session.scalar(
                    select(func.count())
                    .select_from(OperationsScheduleEvent)
                    .where(OperationsScheduleEvent.event_type == "execution_abandoned")
                )
            assert int(abandoned or 0) == 0
        finally:
            with Session(engine) as session:
                operational_cycle.release_lock(
                    session, lock_key=tenant_key, owner="pg16-tenant", now=datetime.now(UTC)
                )

        # Once the tenant's lock is gone, the same global tick does the work itself.
        summary = schedule_service.run_tick(
            lambda: Session(engine),
            _settings(),
            worker_id="pg16-global-2",
            now_fn=lambda: now,
            transport=InMemoryEmailTransport(),
        )
        assert summary["scopes_deferred"] == []
        assert summary["stale_recovered"] == 1
        assert summary["executions_claimed"] == 1
        with Session(engine) as session:
            assert (
                len(
                    session.scalars(
                        select(ScheduleExecution).where(ScheduleExecution.schedule_id == schedule_id)
                    ).all()
                )
                == 1  # the recovered row was retried, never duplicated
            )
    finally:
        engine.dispose()


def test_pg16_a_tenant_tick_is_refused_for_a_scope_a_global_tick_holds(
    pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Global-vs-tenant, order 2: the organisation key refuses the tenant tick while a global tick works it.

    The gate alone does **not** block tenants (that is what keeps unrelated tenants parallel); the tenant's
    own key does, and a global tick holds it for the whole time it works that organisation.
    """
    pg_url = _create_database(pg16_admin_url, "p20_tenant_first")
    cfg = _alembic_cfg(pg_url, monkeypatch)
    command.upgrade(cfg, "head")
    engine = create_engine(pg_url, future=True)
    try:
        now = datetime.now(UTC)
        with Session(engine) as session:
            schedule = _seed_schedule(session, key="pg16-refused-tenant")
            session.commit()
            schedule_id = schedule.id

        monkeypatch.setattr(
            schedule_service.operational_cycle, "run_cycle", lambda *a, **k: _cycle_summary()
        )
        gate = schedule_service._lock_key(None)
        tenant_key = schedule_service._lock_key(ORG_ID)
        with Session(engine) as session:
            assert operational_cycle.acquire_lock(
                session, lock_key=gate, owner="pg16-global", now=now, ttl_seconds=600
            )
            assert operational_cycle.acquire_lock(
                session, lock_key=tenant_key, owner="pg16-global", now=now, ttl_seconds=600
            )
        try:
            summary = schedule_service.run_tick(
                lambda: Session(engine),
                _settings(),
                worker_id="pg16-tenant",
                now_fn=lambda: now,
                transport=InMemoryEmailTransport(),
                organisation_id=ORG_ID,
            )
            assert summary["status"] == "skipped_locked"
            assert summary["exit_code"] == 3
            assert summary["executions_claimed"] == 0
            with Session(engine) as session:
                assert (
                    session.scalars(
                        select(ScheduleExecution).where(ScheduleExecution.schedule_id == schedule_id)
                    ).all()
                    == []
                )
        finally:
            with Session(engine) as session:
                operational_cycle.release_lock(
                    session, lock_key=tenant_key, owner="pg16-global", now=datetime.now(UTC)
                )
                operational_cycle.release_lock(
                    session, lock_key=gate, owner="pg16-global", now=datetime.now(UTC)
                )

        # A second tenant is unaffected by the first tenant's scope being busy.
        with Session(engine) as session:
            other = _seed_schedule_for(
                session, organisation_id=SECOND_ORG_ID, key="pg16-other-tenant"
            )
            session.commit()
            other_id = other.id
        with Session(engine) as session:
            assert operational_cycle.acquire_lock(
                session,
                lock_key=schedule_service._lock_key(ORG_ID),
                owner="pg16-busy-tenant",
                now=now,
                ttl_seconds=600,
            )
        try:
            other_summary = schedule_service.run_tick(
                lambda: Session(engine),
                _settings(),
                worker_id="pg16-other",
                now_fn=lambda: now,
                transport=InMemoryEmailTransport(),
                organisation_id=SECOND_ORG_ID,
            )
            assert other_summary["status"] == "succeeded", other_summary
            assert other_summary["executions_claimed"] == 1
            with Session(engine) as session:
                assert (
                    len(
                        session.scalars(
                            select(ScheduleExecution).where(ScheduleExecution.schedule_id == other_id)
                        ).all()
                    )
                    == 1
                )
        finally:
            with Session(engine) as session:
                operational_cycle.release_lock(
                    session,
                    lock_key=schedule_service._lock_key(ORG_ID),
                    owner="pg16-busy-tenant",
                    now=datetime.now(UTC),
                )
    finally:
        engine.dispose()


def test_pg16_concurrent_global_and_tenant_ticks_never_duplicate_work_or_recovery(
    pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Both invocations in flight at once: one execution row, one recovery, one abandonment event."""
    pg_url = _create_database(pg16_admin_url, "p20_scope_race")
    cfg = _alembic_cfg(pg_url, monkeypatch)
    command.upgrade(cfg, "head")
    engine = create_engine(pg_url, future=True, pool_size=8, max_overflow=8)
    try:
        now = datetime.now(UTC)
        with Session(engine) as session:
            schedule = _seed_schedule(session, key="pg16-scope-race")
            stale = _stale_running_execution(
                session, schedule, window_key="i:20261120T0400Z", now=now
            )
            session.commit()
            schedule_id, stale_id = schedule.id, stale.id

        def slow_cycle(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
            time.sleep(0.3)  # widen the window for the race
            return _cycle_summary()

        monkeypatch.setattr(schedule_service.operational_cycle, "run_cycle", slow_cycle)

        results: list[dict[str, Any]] = []
        errors: list[BaseException] = []
        barrier = threading.Barrier(2)

        def run(worker_id: str, organisation_id: str | None) -> None:
            try:
                barrier.wait(timeout=30)
                results.append(
                    schedule_service.run_tick(
                        lambda: Session(engine),
                        _settings(),
                        worker_id=worker_id,
                        now_fn=lambda: now,
                        transport=InMemoryEmailTransport(),
                        organisation_id=organisation_id,
                    )
                )
            except BaseException as exc:  # pragma: no cover - surfaced by the assertion below
                errors.append(exc)

        threads = [
            threading.Thread(target=run, args=("pg16-global", None)),
            threading.Thread(target=run, args=("pg16-tenant", ORG_ID)),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=180)

        assert not errors, errors
        assert len(results) == 2
        assert {item["status"] for item in results} <= {"succeeded", "skipped_locked"}

        with Session(engine) as session:
            rows = session.scalars(
                select(ScheduleExecution).where(ScheduleExecution.schedule_id == schedule_id)
            ).all()
            abandoned = session.scalar(
                select(func.count())
                .select_from(OperationsScheduleEvent)
                .where(OperationsScheduleEvent.event_type == "execution_abandoned")
            )
        # One row for the (schedule, window) pair, whichever invocation ran it.
        assert len(rows) == 1
        assert rows[0].id == stale_id  # the abandoned row was retried, not replaced
        assert rows[0].status == scheduling.STATUS_SUCCEEDED
        assert rows[0].attempt_count == 2
        # Exactly one recovery happened in total, and exactly one invocation claimed work.
        assert int(abandoned or 0) == 1
        assert sum(int(item["stale_recovered"]) for item in results) == 1
        assert sum(int(item["executions_claimed"]) for item in results) == 1
        assert sum(int(item["executions_completed"]) for item in results) == 1
        # The scope never ended up "held by nobody" (a leak) or "released by both".
        with Session(engine) as session:
            lock_rows = session.scalars(
                select(OperationalJobLock).where(
                    OperationalJobLock.lock_key.in_(
                        [schedule_service._lock_key(None), schedule_service._lock_key(ORG_ID)]
                    )
                )
            ).all()
        assert all(row.released_at is not None for row in lock_rows)
    finally:
        engine.dispose()


def test_pg16_an_expired_scope_lease_can_never_be_renewed_by_its_own_owner(
    pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Expiry ends ownership on the server: the owner column matching is not enough.

    Nobody challenges the lock here. The lease simply runs out while its owner is paused, and the owner then
    asks to renew the row it still nominally holds. PostgreSQL must match zero rows, and the row must be
    byte-for-byte unchanged — no extension, no ownership change, no release.
    """
    pg_url = _create_database(pg16_admin_url, "p20_expired")
    cfg = _alembic_cfg(pg_url, monkeypatch)
    command.upgrade(cfg, "head")
    engine = create_engine(pg_url, future=True)
    try:
        now = datetime.now(UTC)
        key = schedule_service._lock_key(ORG_ID)
        ttl = 60
        with Session(engine) as session:
            assert operational_cycle.acquire_lock(
                session, lock_key=key, owner="paused-owner", now=now, ttl_seconds=ttl
            )
        with Session(engine) as session:
            row = session.get(OperationalJobLock, key)
            assert row is not None
            deadline = _aware(row.expires_at)
        assert deadline == now + timedelta(seconds=ttl)

        # 1. One second past the deadline: refused, and the row is not touched at all.
        after = deadline + timedelta(seconds=1)
        with Session(engine) as session:
            assert (
                operational_cycle.renew_lock(
                    session, lock_key=key, owner="paused-owner", now=after, ttl_seconds=ttl
                )
                is False
            )
        with Session(engine) as session:
            row = session.get(OperationalJobLock, key)
            assert row is not None
            assert _aware(row.expires_at) == deadline
            assert row.owner == "paused-owner"
            assert row.released_at is None
            assert operational_cycle.lock_status(session, lock_key=key, now=after)["held"] is False

        # 2. It cannot be resurrected later either, however long the owner waits and however empty the
        #    field is: no challenger has ever taken the row.
        for minutes in (1, 60, 24 * 60):
            later = deadline + timedelta(minutes=minutes)
            with Session(engine) as session:
                assert (
                    operational_cycle.renew_lock(
                        session, lock_key=key, owner="paused-owner", now=later, ttl_seconds=ttl
                    )
                    is False
                )
            with Session(engine) as session:
                row = session.get(OperationalJobLock, key)
                assert row is not None
                assert _aware(row.expires_at) == deadline
                assert row.owner == "paused-owner"

        # 3. Exactly at the deadline the lease has already expired (renewal needs ``expires_at > now``).
        with Session(engine) as session:
            assert (
                operational_cycle.renew_lock(
                    session, lock_key=key, owner="paused-owner", now=deadline, ttl_seconds=ttl
                )
                is False
            )
        with Session(engine) as session:
            row = session.get(OperationalJobLock, key)
            assert row is not None
            assert _aware(row.expires_at) == deadline

        # 4. And because the stale owner never extended it, a later invocation takes the scope normally.
        with Session(engine) as session:
            assert operational_cycle.acquire_lock(
                session, lock_key=key, owner="next-owner", now=after, ttl_seconds=ttl
            )
        with Session(engine) as session:
            row = session.get(OperationalJobLock, key)
            assert row is not None and row.owner == "next-owner"
            # The old owner is fenced out of the row that now belongs to someone else.
            assert (
                operational_cycle.renew_lock(
                    session, lock_key=key, owner="paused-owner", now=after, ttl_seconds=ttl
                )
                is False
            )

        # 5. The boundary is a real boundary: one second *before* its deadline, renewal still succeeds.
        live_key = schedule_service._lock_key("pg16-boundary-tenant")
        with Session(engine) as session:
            assert operational_cycle.acquire_lock(
                session, lock_key=live_key, owner="live-owner", now=now, ttl_seconds=ttl
            )
        with Session(engine) as session:
            assert (
                operational_cycle.renew_lock(
                    session,
                    lock_key=live_key,
                    owner="live-owner",
                    now=deadline - timedelta(seconds=1),
                    ttl_seconds=ttl,
                )
                is True
            )
        with Session(engine) as session:
            row = session.get(OperationalJobLock, live_key)
            assert row is not None
            assert _aware(row.expires_at) == deadline - timedelta(seconds=1) + timedelta(seconds=ttl)
    finally:
        engine.dispose()


def test_pg16_concurrent_renewal_after_expiry_yields_exactly_one_owner(
    pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The sharpest form: a paused owner renews while a challenger acquires, at the same instant.

    Whichever statement PostgreSQL runs first, exactly one of them may end up owning the live lease — the
    renewal must never "revive" the row a challenger just took, and the challenger must never be handed a
    lease the old owner then extends. Both orders end with one owner and one live deadline.
    """
    pg_url = _create_database(pg16_admin_url, "p20_expired_race")
    cfg = _alembic_cfg(pg_url, monkeypatch)
    command.upgrade(cfg, "head")
    engine = create_engine(pg_url, future=True, pool_size=8, max_overflow=8)
    try:
        now = datetime.now(UTC)
        key = schedule_service._lock_key(ORG_ID)
        ttl = 30
        with Session(engine) as session:
            assert operational_cycle.acquire_lock(
                session, lock_key=key, owner="paused-owner", now=now, ttl_seconds=ttl
            )
        after = now + timedelta(seconds=ttl + 5)

        renewed: list[bool] = []
        acquired: list[bool] = []
        errors: list[BaseException] = []
        barrier = threading.Barrier(2)

        def renew() -> None:
            try:
                barrier.wait(timeout=30)
                with Session(engine) as session:
                    renewed.append(
                        operational_cycle.renew_lock(
                            session, lock_key=key, owner="paused-owner", now=after, ttl_seconds=ttl
                        )
                    )
            except BaseException as exc:  # pragma: no cover - surfaced by the assertion below
                errors.append(exc)

        def acquire() -> None:
            try:
                barrier.wait(timeout=30)
                with Session(engine) as session:
                    acquired.append(
                        operational_cycle.acquire_lock(
                            session, lock_key=key, owner="challenger", now=after, ttl_seconds=ttl
                        )
                    )
            except BaseException as exc:  # pragma: no cover - surfaced by the assertion below
                errors.append(exc)

        threads = [threading.Thread(target=renew), threading.Thread(target=acquire)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=180)

        assert not errors, errors
        assert renewed == [False], "an expired lease must never be renewable, even under a race"
        assert acquired == [True]
        with Session(engine) as session:
            row = session.get(OperationalJobLock, key)
            assert row is not None
        assert row.owner == "challenger"
        assert row.released_at is None
        assert _aware(row.expires_at) == after + timedelta(seconds=ttl)

        # The old owner is a spectator for good.
        with Session(engine) as session:
            assert (
                operational_cycle.renew_lock(
                    session, lock_key=key, owner="paused-owner", now=after, ttl_seconds=ttl
                )
                is False
            )
            assert (
                operational_cycle.release_lock(
                    session, lock_key=key, owner="paused-owner", now=after
                )
                is False
            )
        with Session(engine) as session:
            row = session.get(OperationalJobLock, key)
            assert row is not None
            assert row.owner == "challenger"
            assert row.released_at is None
    finally:
        engine.dispose()
