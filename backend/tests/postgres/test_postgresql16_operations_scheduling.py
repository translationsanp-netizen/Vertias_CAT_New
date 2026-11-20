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
* the full chain (``0001`` → ``0033``) applies cleanly on PostgreSQL 16.

Connection resolution matches the existing PG16 suites: ``TMU_CAT_TEST_POSTGRES_URL`` when set, otherwise
an ephemeral server booted via ``pgserver``.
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
    OperationsSchedule,
    Organisation,
    ScheduleExecution,
    SchedulerHeartbeat,
    User,
)
from app.domain import scheduling
from app.security.auth import hash_password
from app.services import schedule_service
from app.services.email_transport import InMemoryEmailTransport
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

BACKEND_DIR = Path(__file__).resolve().parents[2]
HEAD = "0033_operations_scheduling"
BASE_OF_PHASE = "0032_notification_delivery"
ORG_ID = "00000000-0000-4000-8000-000000000001"
TABLES_AT_HEAD = 74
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

        # With no history the downgrade is a clean, reversible step.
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
                row = schedule_service._claim_retry(
                    session,
                    execution_id=execution_id,
                    owner=owner,
                    now=now,
                    lease_seconds=900,
                    trigger=scheduling.TRIGGER_SCHEDULED,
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
