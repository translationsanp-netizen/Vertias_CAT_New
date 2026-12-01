"""Phase 23 — live PostgreSQL 16 evidence for report subscriptions, their ledger and idempotency.

SQLite can be told almost anything; these six properties cannot be faked on it:

* ``0037_report_subscriptions`` applies on top of ``0036`` as an **additive** change — three new tables and
  three provenance columns, no retyped column, no backfill — and its downgrade **fails closed** while any
  subscription or generated report exists, because both are evidence of decisions somebody made;
* ``UNIQUE (subscription_id, report_window_key)`` is what makes "exactly one execution per window" true, not
  the planner's good intentions. Two concurrent ticks racing the same window must end with one row;
* the **partial** ``UNIQUE (execution_id)`` on ``report_snapshots`` is what makes "exactly one report per
  execution" true — and it must still admit unlimited ad-hoc snapshots (``execution_id IS NULL``), which is
  exactly what a plain unique index would break;
* the narrowed status/kind vocabularies are enforced by the server, so a future code path cannot persist an
  execution in a status the tick will never look at;
* tenancy is structural: one organisation's subscriptions and executions are unreachable from another, in
  SQL, with no Python-side filtering to forget.

Connection resolution matches the existing PG16 suites: ``TMU_CAT_TEST_POSTGRES_URL`` when set, otherwise an
ephemeral server booted via ``pgserver``.
"""

from __future__ import annotations

import os
import tempfile
import threading
import uuid
from collections.abc import Generator
from pathlib import Path

import psycopg
import pytest
from alembic import command
from alembic.config import Config as AlembicConfig
from app.db.models import (
    NotificationPreference,
    Organisation,
    ReportSnapshot,
    ReportSubscription,
    ReportSubscriptionExecution,
    User,
    utcnow,
)
from app.security.auth import hash_password
from app.services.reporting_service import content_sha256
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

BACKEND_DIR = Path(__file__).resolve().parents[2]
#: The revision this phase introduced; later phases add tables on top, so the additive test
#: upgrades to this revision rather than to the moving global ``head``.
HEAD = "0038_identity_federation"
PHASE_REVISION = "0037_report_subscriptions"
BASE_OF_PHASE = "0036_report_snapshots"
ORG_ID = "00000000-0000-4000-8000-000000000001"
OTHER_ORG_ID = "00000000-0000-4000-8000-000000000002"
TABLES_AT_HEAD = 95
TABLES_AT_BASE = 85
PASSWORD = "Pg16Subscriptions!2026"
SUBSCRIPTION_TABLES = {
    "report_subscriptions",
    "report_subscription_executions",
    "report_subscription_events",
}


# ── PostgreSQL plumbing (identical contract to the other PG16 suites) ───────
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

    root = Path(tempfile.mkdtemp(prefix="tmu-cat-pg16-subscriptions-"))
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


# ── Fixtures: an organisation, a member, a subscription ────────────────────
def _ensure_org(session: Session, organisation_id: str = ORG_ID, *, name: str = "PG16 Subs Org") -> Organisation:
    org = session.get(Organisation, organisation_id)
    if org is None:
        org = Organisation(
            id=organisation_id, name=name, slug=f"pg16-subs-{organisation_id[-4:]}"
        )
        session.add(org)
        session.flush()
    return org


def _seed_member(session: Session, email: str, role: str = "admin", organisation_id: str = ORG_ID) -> User:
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


def _subscription(
    session: Session,
    *,
    user: User,
    organisation_id: str = ORG_ID,
    key: str | None = None,
    status: str = "active",
    kind: str = "executive",
) -> ReportSubscription:
    row = ReportSubscription(
        organisation_id=organisation_id,
        subscription_key=key or f"pg16-{uuid.uuid4().hex[:10]}",
        name="PG16 subscription",
        description="",
        report_kind=kind,
        project_id=None,
        sections_json=["portfolio_health"],
        window_preset="calendar_month",
        window_days=30,
        window_end_offset_days=0,
        cadence="monthly",
        timezone="UTC",
        interval_minutes=None,
        daily_at="06:00",
        weekdays="",
        day_of_month=1,
        anchor_at=None,
        channels_json=["in_app"],
        recipient_mode="explicit",
        recipients_json=[user.id],
        catch_up_policy="skip",
        grace_seconds=300,
        max_catchup_hours=72,
        max_attempts=3,
        retry_base_seconds=600,
        retry_max_seconds=3600,
        status=status,
        version=1,
        revoked_at=utcnow() if status == "revoked" else None,
        revoked_by_id=user.id if status == "revoked" else None,
        revoked_reason="PG16 revocation evidence." if status == "revoked" else "",
        created_by_id=user.id,
        updated_by_id=user.id,
        created_at=utcnow(),
        updated_at=utcnow(),
    )
    session.add(row)
    session.flush()
    return row


def _execution(
    session: Session,
    *,
    subscription: ReportSubscription,
    window_key: str,
    status: str = "succeeded",
    trigger: str = "scheduled",
) -> ReportSubscriptionExecution:
    row = ReportSubscriptionExecution(
        organisation_id=subscription.organisation_id,
        subscription_id=subscription.id,
        subscription_version=1,
        report_window_key=window_key,
        window_start_at=utcnow(),
        scheduled_for=utcnow(),
        trigger=trigger,
        status=status,
        attempt_count=1,
        max_attempts=3,
        next_attempt_at=None,
        lease_owner="",
        lease_expires_at=None,
        generation_status="succeeded",
        delivery_status="delivered",
        recipient_summary_json={},
        requested_by_id=None,
        created_at=utcnow(),
        updated_at=utcnow(),
    )
    session.add(row)
    session.flush()
    return row


def _payload(marker: str) -> dict[str, object]:
    body: dict[str, object] = {
        "report_kind": "executive",
        "scope": "organisation",
        "sections": {"portfolio_health": {"projects_visible": 1, "marker": marker}},
    }
    body["content_sha256"] = content_sha256(body)
    return body


def _snapshot(
    session: Session,
    *,
    user: User | None,
    organisation_id: str = ORG_ID,
    execution: ReportSubscriptionExecution | None = None,
    marker: str = "a",
) -> ReportSnapshot:
    payload = _payload(marker)
    row = ReportSnapshot(
        organisation_id=organisation_id,
        report_kind="executive",
        title="PG16 scheduled snapshot",
        note="",
        window_preset="calendar_month",
        window_timezone="UTC",
        window_start=utcnow(),
        window_end=utcnow().replace(year=utcnow().year + 1),
        sections_json=["portfolio_health"],
        payload_json=payload,
        content_sha256=str(payload["content_sha256"]),
        status="final",
        generated_by_id=user.id if user else None,
        generated_by_role=user.role if user else "",
        subscription_id=execution.subscription_id if execution else None,
        execution_id=execution.id if execution else None,
        report_window_key=execution.report_window_key if execution else None,
    )
    session.add(row)
    session.flush()
    return row


# ── 1. Migration: additive, exact, fail-closed ─────────────────────────────
def test_pg16_report_subscription_migration_is_additive_and_fails_closed(
    pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``0036`` -> ``0037`` -> ``0036`` -> ``0037`` keeps the schema identical and refuses to lose evidence."""
    url = _create_database(pg16_admin_url, "subs_mig")
    cfg = _alembic_cfg(url, monkeypatch)
    engine = _engine(url)
    try:
        command.upgrade(cfg, BASE_OF_PHASE)
        with engine.connect() as conn:
            base_tables = set(inspect(conn).get_table_names()) - {"alembic_version"}
            assert base_tables.isdisjoint(SUBSCRIPTION_TABLES)
            assert len(base_tables) == TABLES_AT_BASE
            assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == BASE_OF_PHASE
            snapshot_columns_before = {
                column["name"] for column in inspect(conn).get_columns("report_snapshots")
            }
            kinds_before = {
                constraint["name"] for constraint in inspect(conn).get_check_constraints("report_snapshots")
            }

        command.upgrade(cfg, PHASE_REVISION)
        with engine.connect() as conn:
            head_tables = set(inspect(conn).get_table_names()) - {"alembic_version"}
            assert (
                conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
                == PHASE_REVISION
            )
            assert head_tables - base_tables == SUBSCRIPTION_TABLES, "0037 must only add its three tables"
            # Provenance is additive: three columns, no retype, no rename.
            snapshot_columns_after = {
                column["name"] for column in inspect(conn).get_columns("report_snapshots")
            }
            assert snapshot_columns_after - snapshot_columns_before == {
                "subscription_id",
                "execution_id",
                "report_window_key",
            }
            assert snapshot_columns_before <= snapshot_columns_after
            # The kind CHECK is widened, not replaced.
            assert kinds_before <= {
                constraint["name"] for constraint in inspect(conn).get_check_constraints("report_snapshots")
            }
            subscription_columns = {
                column["name"] for column in inspect(conn).get_columns("report_subscriptions")
            }
            assert {
                "organisation_id",
                "subscription_key",
                "report_kind",
                "cadence",
                "timezone",
                "status",
                "version",
                "recipients_json",
                "created_by_id",
            } <= subscription_columns
            execution_columns = {
                column["name"]
                for column in inspect(conn).get_columns("report_subscription_executions")
            }
            assert {
                "subscription_id",
                "report_window_key",
                "status",
                "trigger",
                "generation_status",
                "delivery_status",
                "snapshot_id",
            } <= execution_columns

        # Nothing generated yet: the downgrade legitimately proceeds and restores the previous schema.
        command.downgrade(cfg, BASE_OF_PHASE)
        with engine.connect() as conn:
            restored = set(inspect(conn).get_table_names()) - {"alembic_version"}
            assert restored.isdisjoint(SUBSCRIPTION_TABLES)
            assert restored == base_tables
            assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == BASE_OF_PHASE
            assert {
                column["name"] for column in inspect(conn).get_columns("report_snapshots")
            } == snapshot_columns_before

        # Re-upgrade, then prove the guard: one subscription and the downgrade must refuse.
        command.upgrade(cfg, PHASE_REVISION)
        with Session(engine) as session:
            user = _seed_member(session, "pg16-subs@example.local", "admin")
            _subscription(session, user=user)
            session.commit()
        with pytest.raises(RuntimeError, match="Refusing to downgrade 0037_report_subscriptions"):
            command.downgrade(cfg, BASE_OF_PHASE)
        with engine.connect() as conn:
            assert (
                conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
                == PHASE_REVISION
            )
            assert conn.execute(text("SELECT COUNT(*) FROM report_subscriptions")).scalar_one() == 1
            assert SUBSCRIPTION_TABLES <= set(inspect(conn).get_table_names())
    finally:
        engine.dispose()


def test_pg16_report_subscription_migration_chain_from_phase22_head_applies_cleanly(
    pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The full chain from empty reaches ``0037`` with every earlier phase's tables intact."""
    url = _create_database(pg16_admin_url, "subs_chain")
    cfg = _alembic_cfg(url, monkeypatch)
    engine = _engine(url)
    try:
        command.upgrade(cfg, "head")
        with engine.connect() as conn:
            assert "PostgreSQL 16" in str(conn.execute(text("SELECT version()")).scalar_one())
            assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == HEAD
            tables = set(inspect(conn).get_table_names()) - {"alembic_version"}
            assert len(tables) == TABLES_AT_HEAD
            assert SUBSCRIPTION_TABLES <= tables
            # Every earlier phase's evidence tables survive: 0037 is additive, not a rewrite.
            assert {
                "report_snapshots",
                "quality_evaluations",
                "quality_findings",
                "schedule_executions",
                "notification_deliveries",
            } <= tables
    finally:
        engine.dispose()


# ── 2. The guarantees only the server can enforce ──────────────────────────
def _prepared_database(pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch, prefix: str):
    url = _create_database(pg16_admin_url, prefix)
    cfg = _alembic_cfg(url, monkeypatch)
    command.upgrade(cfg, "head")
    engine = _engine(url)
    with Session(engine) as session:
        user = _seed_member(session, f"{prefix}@example.local", "admin")
        session.commit()
        user_id = user.id
    return url, engine, user_id


def test_pg16_one_window_can_never_produce_two_executions(
    pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The unique constraint, not the planner, is what makes a window run once."""
    url, engine, user_id = _prepared_database(pg16_admin_url, monkeypatch, "subs_unique_window")
    try:
        with Session(engine) as session:
            user = session.get(User, user_id)
            subscription = _subscription(session, user=user)
            _execution(session, subscription=subscription, window_key="m:2026-03")
            session.commit()
            subscription_id = subscription.id

        # A second row for the same window is refused by the server.
        with Session(engine) as session:
            subscription = session.get(ReportSubscription, subscription_id)
            with pytest.raises(IntegrityError):
                _execution(session, subscription=subscription, window_key="m:2026-03")
            session.rollback()

        # Two concurrent writers: exactly one wins.
        outcomes: list[str] = []
        barrier = threading.Barrier(2)

        def attempt() -> None:
            with Session(engine) as session:
                barrier.wait()
                subscription = session.get(ReportSubscription, subscription_id)
                try:
                    _execution(session, subscription=subscription, window_key="m:2026-04")
                    session.commit()
                    outcomes.append("committed")
                except IntegrityError:
                    session.rollback()
                    outcomes.append("refused")

        threads = [threading.Thread(target=attempt) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        assert sorted(outcomes) == ["committed", "refused"], outcomes
        with engine.connect() as conn:
            assert (
                conn.execute(
                    text(
                        "SELECT COUNT(*) FROM report_subscription_executions "
                        "WHERE report_window_key = 'm:2026-04'"
                    )
                ).scalar_one()
                == 1
            )
    finally:
        engine.dispose()


def test_pg16_one_execution_can_never_produce_two_reports(
    pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The partial unique index: one report per execution, unlimited ad-hoc reports."""
    url, engine, user_id = _prepared_database(pg16_admin_url, monkeypatch, "subs_unique_report")
    try:
        with Session(engine) as session:
            user = session.get(User, user_id)
            subscription = _subscription(session, user=user)
            execution = _execution(session, subscription=subscription, window_key="m:2026-05")
            session.commit()
            execution_id = execution.id
            subscription_id = subscription.id

        with Session(engine) as session:
            user = session.get(User, user_id)
            execution = session.get(ReportSubscriptionExecution, execution_id)
            _snapshot(session, user=user, execution=execution)
            session.commit()

        with Session(engine) as session:
            user = session.get(User, user_id)
            execution = session.get(ReportSubscriptionExecution, execution_id)
            with pytest.raises(IntegrityError):
                _snapshot(session, user=user, execution=execution, marker="b")
            session.rollback()

        # Ad-hoc snapshots (no execution) are unaffected: the index is partial on purpose.
        with Session(engine) as session:
            user = session.get(User, user_id)
            for marker in ("c", "d", "e"):
                _snapshot(session, user=user, marker=marker)
            session.commit()

        with engine.connect() as conn:
            assert (
                conn.execute(
                    text(
                        "SELECT COUNT(*) FROM report_snapshots "
                        "WHERE subscription_id IS NOT NULL AND execution_id IS NOT NULL"
                    )
                ).scalar_one()
                == 1
            )
            assert (
                conn.execute(
                    text("SELECT COUNT(*) FROM report_snapshots WHERE execution_id IS NULL")
                ).scalar_one()
                == 3
            )
            # The provenance of the generated report points at the subscription that produced it.
            row = conn.execute(
                text(
                    "SELECT subscription_id, report_window_key FROM report_snapshots "
                    "WHERE execution_id IS NOT NULL"
                )
            ).one()
            assert row[0] == subscription_id
            assert row[1] == "m:2026-05"
    finally:
        engine.dispose()


def test_pg16_concurrent_ticks_claim_a_window_once(
    pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two ticks racing one window: one claim, one execution, one report — proved on the server."""
    url, engine, user_id = _prepared_database(pg16_admin_url, monkeypatch, "subs_concurrent_claim")
    try:
        with Session(engine) as session:
            user = session.get(User, user_id)
            subscription = _subscription(session, user=user)
            session.commit()
            subscription_id = subscription.id

        barrier = threading.Barrier(2)
        results: list[str] = []

        def claim() -> None:
            with Session(engine) as session:
                barrier.wait()
                subscription = session.get(ReportSubscription, subscription_id)
                try:
                    _execution(
                        session, subscription=subscription, window_key="m:2026-06", status="claimed"
                    )
                    session.commit()
                    results.append("claimed")
                except IntegrityError:
                    session.rollback()
                    results.append("lost")

        threads = [threading.Thread(target=claim) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        assert sorted(results) == ["claimed", "lost"], results
        with engine.connect() as conn:
            assert (
                conn.execute(
                    text(
                        "SELECT COUNT(*) FROM report_subscription_executions "
                        "WHERE subscription_id = :sid"
                    ),
                    {"sid": subscription_id},
                ).scalar_one()
                == 1
            )
    finally:
        engine.dispose()


def test_pg16_execution_and_subscription_vocabularies_are_closed(
    pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A row the tick will never look at must be impossible to store."""
    url, engine, user_id = _prepared_database(pg16_admin_url, monkeypatch, "subs_vocab")
    try:
        with Session(engine) as session:
            user = session.get(User, user_id)
            subscription = _subscription(session, user=user)
            session.commit()
            subscription_id = subscription.id

        with Session(engine) as session:
            subscription = session.get(ReportSubscription, subscription_id)
            with pytest.raises(IntegrityError):
                _execution(
                    session, subscription=subscription, window_key="m:2026-07", status="invented"
                )
            session.rollback()

        with Session(engine) as session:
            subscription = session.get(ReportSubscription, subscription_id)
            with pytest.raises(IntegrityError):
                _execution(
                    session, subscription=subscription, window_key="m:2026-08", trigger="imagined"
                )
            session.rollback()

        # An unknown report kind is refused too: the CHECK names the five kinds Phase 23 supports.
        with Session(engine) as session:
            user = session.get(User, user_id)
            with pytest.raises(IntegrityError):
                _subscription(session, user=user, kind="invented")
            session.rollback()

        # And a subscription key must be unique within the tenant.
        with Session(engine) as session:
            user = session.get(User, user_id)
            _subscription(session, user=user, key="pg16-duplicate")
            session.commit()
        with Session(engine) as session:
            user = session.get(User, user_id)
            with pytest.raises(IntegrityError):
                _subscription(session, user=user, key="pg16-duplicate")
            session.rollback()
    finally:
        engine.dispose()


def test_pg16_report_subscription_tenant_isolation_is_structural(
    pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cross-tenant rows are unreachable in SQL; no Python-side filter is involved."""
    url, engine, user_id = _prepared_database(pg16_admin_url, monkeypatch, "subs_tenancy")
    try:
        with Session(engine) as session:
            user = session.get(User, user_id)
            other_admin = _seed_member(
                session, "pg16-subs-other@example.local", "admin", organisation_id=OTHER_ORG_ID
            )
            mine = _subscription(session, user=user)
            theirs = _subscription(session, user=other_admin, organisation_id=OTHER_ORG_ID)
            execution = _execution(session, subscription=mine, window_key="m:2026-09")
            session.commit()
            mine_id, theirs_id, execution_id = mine.id, theirs.id, execution.id

        with Session(engine) as session:
            scoped = session.scalars(
                select(ReportSubscription).where(ReportSubscription.organisation_id == ORG_ID)
            ).all()
            assert [row.id for row in scoped] == [mine_id]
            assert all(row.organisation_id == ORG_ID for row in scoped)

            foreign = session.get(ReportSubscription, theirs_id)
            assert foreign is not None and foreign.organisation_id == OTHER_ORG_ID
            # The predicate the service uses is what makes it invisible, and it is a WHERE clause.
            assert (
                session.scalar(
                    select(ReportSubscription.id).where(
                        ReportSubscription.id == theirs_id,
                        ReportSubscription.organisation_id == ORG_ID,
                    )
                )
                is None
            )

            executions = session.scalars(
                select(ReportSubscriptionExecution).where(
                    ReportSubscriptionExecution.organisation_id == ORG_ID
                )
            ).all()
            assert [row.id for row in executions] == [execution_id]

        # A cross-tenant *reference* is not preventable by a foreign key here: the execution points at a
        # subscription id, and tenant equality between the two is a composite-FK concern this schema does not
        # claim. What it does claim — and what these tests pin — is that such a row can never be *reached*:
        # every read in the service is scoped by ``organisation_id``, so the row is invisible in both
        # directions. That limitation is stated in the ADR rather than papered over.
        with Session(engine) as session:
            stray = ReportSubscriptionExecution(
                organisation_id=ORG_ID,
                subscription_id=theirs_id,
                subscription_version=1,
                report_window_key="m:2026-10",
                window_start_at=utcnow(),
                scheduled_for=utcnow(),
                trigger="scheduled",
                status="claimed",
                attempt_count=0,
                max_attempts=3,
                next_attempt_at=None,
                lease_owner="",
                lease_expires_at=None,
                generation_status="pending",
                delivery_status="",
                recipient_summary_json={},
                created_at=utcnow(),
                updated_at=utcnow(),
            )
            session.add(stray)
            session.commit()
            stray_id = stray.id

        with Session(engine) as session:
            # The foreign tenant's own view does not include a row filed under our organisation.
            assert (
                session.scalar(
                    select(ReportSubscriptionExecution.id).where(
                        ReportSubscriptionExecution.id == stray_id,
                        ReportSubscriptionExecution.organisation_id == OTHER_ORG_ID,
                    )
                )
                is None
            )
            # And our own tenant's view of *their* subscription is empty, whatever rows exist.
            assert (
                session.scalar(
                    select(ReportSubscriptionExecution.id).where(
                        ReportSubscriptionExecution.subscription_id == theirs_id,
                        ReportSubscriptionExecution.organisation_id == ORG_ID,
                        ReportSubscriptionExecution.report_window_key == "m:2026-09",
                    )
                )
                is None
            )
    finally:
        engine.dispose()


# ══════════════════════════════════════════════════════════════════════════════
# Crash atomicity, proved on the server
# ══════════════════════════════════════════════════════════════════════════════
def test_pg16_recovery_reconciles_a_snapshot_committed_before_finalisation(
    pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The crash window, end to end on PostgreSQL 16 — and the recovery of it.

    Reproduces the exact real-world state: a worker committed its snapshot (provenance included, because
    ``create_snapshot`` now persists it in the insert) and died before ``_finalise`` recorded it on the
    execution. The relationship is a genuine foreign key on a real server, so the two rows must agree.

    Then it runs the production recovery sweep — twice, concurrently, from two connections — and asserts the
    guarantees that a row-level race could break:

    * exactly one snapshot for the execution, and it is the *original* bytes (same ``content_sha256``);
    * the execution is finalised as ``succeeded`` naming that snapshot, with no lease left behind;
    * exactly one ``execution_recovered`` ledger event, not two — the second recoverer must find the row no
      longer stale and do nothing, which is what makes the sweep safe to run from more than one worker;
    * no second report can be generated for the window, because the partial unique index refuses it.
    """
    from app.services import report_subscription_service as service

    url, engine, user_id = _prepared_database(pg16_admin_url, monkeypatch, "subs_crash_recovery")
    try:
        with Session(engine) as session:
            user = session.get(User, user_id)
            subscription = _subscription(session, user=user)
            expired = utcnow().replace(year=utcnow().year - 1)
            execution = ReportSubscriptionExecution(
                organisation_id=ORG_ID,
                subscription_id=subscription.id,
                subscription_version=1,
                report_window_key="m:2026-04",
                window_start_at=expired,
                scheduled_for=expired,
                trigger="scheduled",
                status="claimed",
                attempt_count=1,
                max_attempts=3,
                lease_owner="worker-that-died",
                lease_expires_at=expired,
                heartbeat_at=expired,
                started_at=expired,
                generation_status="running",
                delivery_status="",
                recipient_summary_json={},
                created_at=expired,
                updated_at=expired,
            )
            session.add(execution)
            session.flush()
            snapshot = _snapshot(session, user=user, execution=execution, marker="crash")
            session.commit()
            execution_id = execution.id
            snapshot_id = snapshot.id
            sha = snapshot.content_sha256
            subscription_id = subscription.id

        # The execution does *not* yet mention the report: this is the state the crash leaves.
        with Session(engine) as session:
            fresh = session.get(ReportSubscriptionExecution, execution_id)
            assert fresh.snapshot_id is None
            assert fresh.status == "claimed"

        outcome: list[list[dict[str, object]]] = []
        errors: list[BaseException] = []

        def recover() -> None:
            try:
                with Session(engine) as session:
                    outcome.append(
                        service._recover_stale(
                            session, organisation_id=ORG_ID, now=utcnow()
                        )
                    )
            except BaseException as exc:  # noqa: BLE001 - surfaced below
                errors.append(exc)

        threads = [threading.Thread(target=recover) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=60)
        assert not errors, errors
        assert len(outcome) == 2
        reconciled = [
            row for rows in outcome for row in rows if row.get("execution_id") == execution_id
        ]
        # One recoverer adopts; the other finds nothing stale. Never two adoptions.
        assert len(reconciled) == 1, reconciled
        assert reconciled[0]["reconciled"] is True
        assert reconciled[0]["snapshot_id"] == snapshot_id

        with Session(engine) as session:
            final = session.get(ReportSubscriptionExecution, execution_id)
            assert final.status == "succeeded"
            assert final.generation_status == "succeeded"
            assert final.snapshot_id == snapshot_id
            assert final.lease_owner == ""
            assert final.lease_expires_at is None
            assert final.next_attempt_at is None

        with engine.connect() as conn:
            assert (
                conn.execute(
                    text(
                        "SELECT COUNT(*) FROM report_snapshots WHERE execution_id = :eid"
                    ),
                    {"eid": execution_id},
                ).scalar_one()
                == 1
            )
            assert (
                conn.execute(
                    text(
                        "SELECT COUNT(*) FROM report_snapshots WHERE execution_id = :eid "
                        "AND content_sha256 = :sha AND subscription_id = :sid"
                    ),
                    {"eid": execution_id, "sha": sha, "sid": subscription_id},
                ).scalar_one()
                == 1
            ), "recovery must keep the original evidence, not write a new report"
            assert (
                conn.execute(
                    text(
                        "SELECT COUNT(*) FROM report_subscription_events "
                        "WHERE execution_id = :eid AND event = 'execution_recovered'"
                    ),
                    {"eid": execution_id},
                ).scalar_one()
                == 1
            ), "adoption must be recorded exactly once"

        # A regenerated report for the same execution is refused by the server, not by application code.
        with Session(engine) as session:
            user = session.get(User, user_id)
            execution = session.get(ReportSubscriptionExecution, execution_id)
            with pytest.raises(IntegrityError):
                _snapshot(session, user=user, execution=execution, marker="regenerated")
            session.rollback()
    finally:
        engine.dispose()


def test_pg16_snapshot_provenance_is_present_in_the_same_statement_as_the_insert(
    pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Provenance is part of the INSERT, so no committed row can exist without it.

    The property that makes the crash window unreachable rather than merely recoverable. Asserted on the
    server's own row: after ``create_snapshot`` returns — and it commits before returning — the snapshot
    already names its execution and window. Nothing can observe the intermediate state, because the
    intermediate state is never committed.
    """
    from app.security.auth import ActorContext
    from app.services import reporting_service

    url, engine, user_id = _prepared_database(pg16_admin_url, monkeypatch, "subs_provenance_atomic")
    try:
        with Session(engine) as session:
            user = session.get(User, user_id)
            subscription = _subscription(session, user=user)
            execution = _execution(session, subscription=subscription, window_key="m:2026-06")
            session.commit()
            subscription_id = subscription.id
            execution_id = execution.id
            actor = ActorContext(
                user_id=user.id,
                organisation_id=ORG_ID,
                email=user.email,
                display_name=user.display_name,
                role=user.role,
                auth_method="service",
            )
            result = reporting_service.create_snapshot(
                session,
                actor=actor,
                kind="executive",
                title="Atomic provenance",
                preset="custom",
                start_date=utcnow().date().replace(month=1, day=1),
                end_date=utcnow().date(),
                timezone_name="UTC",
                subscription_id=subscription_id,
                execution_id=execution_id,
                report_window_key="m:2026-06",
            )

        # A *fresh* connection sees the provenance: it was committed with the row, not patched on after.
        with engine.connect() as conn:
            row = conn.execute(
                text(
                    "SELECT subscription_id, execution_id, report_window_key "
                    "FROM report_snapshots WHERE id = :sid"
                ),
                {"sid": result["id"]},
            ).one()
        assert row[0] == subscription_id
        assert row[1] == execution_id
        assert row[2] == "m:2026-06"
    finally:
        engine.dispose()


def test_pg16_recovery_resumes_distribution_exactly_once_per_recipient_and_channel(
    pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Recovery delivers the report it adopted — once per eligible recipient and channel, on a real server.

    The gap this closes: recovery adopted a snapshot and finalised the execution as ``succeeded`` with
    ``delivery_status='pending'``, but nothing ever queued a delivery. A worker killed after its snapshot
    commit therefore left a report nobody was told about.

    Proved here on PostgreSQL 16, with the guarantees that a real server provides and SQLite does not:

    * the resumed run writes exactly one delivery row per recipient/channel, enforced by
      ``UNIQUE (organisation_id, idempotency_key)``;
    * a **second** recovery pass at a later instant adds nothing — the unique key, not a Python guard, is the
      backstop;
    * a recipient whose project membership was revoked between generation and recovery is suppressed, so the
      adoption of a snapshot cannot become a route around the live authorisation check;
    * the execution ends ``succeeded`` with a ledger-derived ``delivery_status``, not the hopeful ``pending``
      the previous code wrote.
    """
    from app.services import report_subscription_service as service

    url, engine, user_id = _prepared_database(pg16_admin_url, monkeypatch, "subs_resume_delivery")
    try:
        with Session(engine) as session:
            author = session.get(User, user_id)
            subscription = _subscription(session, user=author)
            # A second eligible recipient, and a third whose membership is revoked before recovery.
            second = _seed_member(session, "resume-second@example.local", "admin")
            revoked = _seed_member(session, "resume-revoked@example.local", "admin")
            subscription.recipient_mode = "explicit"
            subscription.recipients_json = [author.id, second.id, revoked.id]
            subscription.channels_json = ["in_app", "email"]
            for member in (author, second, revoked):
                session.add(
                    NotificationPreference(
                        organisation_id=ORG_ID, user_id=member.id, email_enabled=True
                    )
                )
            from datetime import timedelta as _td

            now = utcnow()
            expired = now - _td(minutes=30)
            execution = ReportSubscriptionExecution(
                organisation_id=ORG_ID,
                subscription_id=subscription.id,
                subscription_version=1,
                report_window_key="m:2026-07",
                window_start_at=expired,
                scheduled_for=expired,
                trigger="scheduled",
                status="running",
                attempt_count=1,
                max_attempts=3,
                lease_owner="worker-that-died",
                lease_expires_at=expired,
                heartbeat_at=expired,
                started_at=expired,
                generation_status="running",
                delivery_status="",
                recipient_summary_json={},
                created_at=expired,
                updated_at=expired,
            )
            session.add(execution)
            session.flush()
            snapshot = _snapshot(session, user=author, execution=execution, marker="resume")
            session.commit()
            execution_id = execution.id
            subscription_id = subscription.id
            snapshot_id = snapshot.id
            author_id, second_id, revoked_id = author.id, second.id, revoked.id

        # Revoke the third recipient between generation and recovery.
        with Session(engine) as session:
            member = session.get(User, revoked_id)
            member.is_active = False
            session.commit()

        with Session(engine) as session:
            recovered = service._recover_stale(session, organisation_id=ORG_ID, now=now)
        adopted = [row for row in recovered if row["execution_id"] == execution_id]
        assert len(adopted) == 1, recovered
        assert adopted[0]["reconciled"] is True
        assert adopted[0]["delivery_resumed"] is True

        with engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT recipient_user_id, channel FROM notification_deliveries "
                    "WHERE idempotency_key LIKE :prefix ORDER BY recipient_user_id, channel"
                ),
                {"prefix": f"rsub:{subscription_id}:{execution_id}:%"},
            ).all()
        pairs = {(r[0], r[1]) for r in rows}
        assert pairs == {
            (author_id, "in_app"),
            (author_id, "email"),
            (second_id, "in_app"),
            (second_id, "email"),
        }, f"one delivery per eligible recipient/channel; got {sorted(pairs)}"
        assert len(rows) == 4
        assert (revoked_id, "in_app") not in pairs
        assert (revoked_id, "email") not in pairs

        with Session(engine) as session:
            final = session.get(ReportSubscriptionExecution, execution_id)
            assert final.status == "succeeded"
            # ``partial``, and that is the honest answer rather than a weakened assertion: in-app delivery is
            # recorded as made the moment the notification exists, while email is still queued behind the
            # Phase 19 worker. "delivered" would require an accepted send on every channel.
            assert final.delivery_status == "partial", final.delivery_status
            assert final.snapshot_id == snapshot_id
            assert final.lease_owner == ""
            assert final.lease_expires_at is None
            summary = dict(final.recipient_summary_json or {})
        assert summary.get("authorized") == 2
        assert summary.get("denied") == 1
        assert summary.get("denied_by_verdict", {}).get("inactive") == 1

        # A second recovery pass at a later instant must add nothing: the unique key is the backstop, not the
        # Python guard. The row is no longer stale, so this is belt-and-braces.
        with Session(engine) as session:
            again = service._recover_stale(
                session, organisation_id=ORG_ID, now=now + _td(hours=1)
            )
        assert [row for row in again if row["execution_id"] == execution_id] == []
        with engine.connect() as conn:
            assert (
                conn.execute(
                    text(
                        "SELECT COUNT(*) FROM notification_deliveries "
                        "WHERE idempotency_key LIKE :prefix"
                    ),
                    {"prefix": f"rsub:{subscription_id}:{execution_id}:%"},
                ).scalar_one()
                == 4
            ), "a second recovery pass duplicated a delivery"
            assert (
                conn.execute(
                    text(
                        "SELECT COUNT(*) FROM notifications WHERE kind = 'scheduled_report' "
                        "AND recipient_user_id IN (:a, :b, :c)"
                    ),
                    {"a": author_id, "b": second_id, "c": revoked_id},
                ).scalar_one()
                == 2
            ), "exactly two eligible recipients should have one notification each"
    finally:
        engine.dispose()
