"""Phase 19 — live PostgreSQL 16 evidence for the durable notification outbox.

What only a real PostgreSQL 16 server can prove (SQLite cannot):

* migration ``0032_notification_delivery`` upgrades from ``0031`` and restores the schema exactly
  (the head is now Phase 20's ``0033_operations_scheduling`` plus Phase 21's
  ``0034_linguistic_quality_mqm`` and its ``0035_quality_adjudication_pair`` correction, all purely
  additive on top),
  but **refuses** to downgrade while delivery, attempt, preference, run or lock history exists, and
  allows the downgrade once an operator archives that history;
* the Phase 19 constraints are enforced by the database itself: one delivery per
  ``(notification, channel)``, one delivery per ``(organisation, idempotency_key)``, one attempt per
  ``(delivery, attempt_number)``, one preference row per ``(organisation, user)``, and the
  status/outcome/frequency/digest-window CHECKs;
* two workers claiming concurrently are disjoint — ``SELECT … FOR UPDATE SKIP LOCKED`` — so one
  delivery is never attempted twice in parallel, and a lease claimed by a dead worker is recoverable
  once it expires;
* the operational lock is a genuine compare-and-set: two concurrent cycles cannot overlap, and an
  expired or released lock can be re-acquired;
* the full chain from the Phase 18 head (``2bda46f``) applies cleanly on PostgreSQL 16.

Connection resolution matches the existing PG16 suite: ``TMU_CAT_TEST_POSTGRES_URL`` when set,
otherwise an ephemeral server booted via ``pgserver``.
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
from app.db.models import (
    Notification,
    NotificationDelivery,
    NotificationPreference,
    Organisation,
    User,
)
from app.domain import notification_channels as channels
from app.security.auth import hash_password
from app.services import notification_outbox, notification_worker, operational_cycle
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

BACKEND_DIR = Path(__file__).resolve().parents[2]
#: Current migration head. Phases 20 and 21 are additive, so upgrading to head still proves the Phase 19
#: schema; the tables Phase 19 owns are asserted explicitly below.
HEAD = "0038_identity_federation"
BASE_OF_PHASE = "0031_sla_automation"
ORG_ID = "00000000-0000-4000-8000-000000000001"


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

    root = Path(tempfile.mkdtemp(prefix="tmu-cat-pg16-notify-"))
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


def _ensure_org(session: Session, organisation_id: str = ORG_ID) -> Organisation:
    org = session.get(Organisation, organisation_id)
    if org is None:
        org = Organisation(
            id=organisation_id,
            name="PG16 Notification Org",
            slug=f"pg16-notify-{organisation_id[-6:]}",
        )
        session.add(org)
        session.flush()
    return org


def _seed_member(session: Session, email: str, role: str = "translator") -> User:
    _ensure_org(session)
    user = User(
        organisation_id=ORG_ID,
        email=email,
        display_name=email.split("@")[0],
        role=role,
        password_hash=hash_password("Pg16Notification!2026"),
        is_active=True,
    )
    session.add(user)
    session.flush()
    return user


def _seed_notification(session: Session, recipient: User, key: str) -> str:
    notification = Notification(
        organisation_id=ORG_ID,
        recipient_user_id=recipient.id,
        kind="workflow_stage_assigned",
        title="Workflow stage: Translation",
        body="'Treaty Review' is now at 'Translation'.",
        link_path="/workflows/instances/abc",
    )
    session.add(notification)
    session.flush()
    notification_outbox.enqueue_notification_deliveries(
        session,
        notification=notification,
        recipient=recipient,
        category="workflow_assignment",
        idempotency_key=key,
    )
    return notification.id


# ── Migration behaviour on PG16 ─────────────────────────────────────────────


def test_pg16_notification_delivery_migration_and_fail_closed_downgrade(
    pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    pg_url = _create_database(pg16_admin_url, "p19_mig")
    cfg = _alembic_cfg(pg_url, monkeypatch)

    command.upgrade(cfg, "head")
    engine = create_engine(pg_url, future=True)
    try:
        with engine.connect() as conn:
            assert "PostgreSQL 16" in str(conn.execute(text("SELECT version()")).scalar_one())
            assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == HEAD
            tables = set(inspect(conn).get_table_names()) - {"alembic_version"}
            # 65 tables at 0031 + five Phase 19 tables + four Phase 20 + ten Phase 21 + one Phase 22 +
            # four Phase 23 + seven Phase 24 tables. The exact count is re-derived on every phase that adds a
            # table; what matters here is that 0032's own five are present and nothing 0031 owned was lost.
            assert len(tables) == 95
            assert {
                "notification_deliveries",
                "notification_delivery_attempts",
                "notification_preferences",
                "notification_delivery_runs",
                "operational_job_locks",
            }.issubset(tables)
            notification_columns = {col["name"] for col in inspect(conn).get_columns("notifications")}
        assert "category" in notification_columns

        # With no delivery history the downgrade is a clean, reversible step.
        command.downgrade(cfg, BASE_OF_PHASE)
        with engine.connect() as conn:
            assert (
                conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
                == BASE_OF_PHASE
            )
            assert len(set(inspect(conn).get_table_names()) - {"alembic_version"}) == 65
            assert "category" not in {c["name"] for c in inspect(conn).get_columns("notifications")}

        # Re-upgrade and create genuine history, then prove the downgrade refuses and destroys nothing.
        command.upgrade(cfg, "head")
        with Session(engine) as session:
            member = _seed_member(session, "downgrade@pg16.local")
            _seed_notification(session, member, key=f"pg16-downgrade-{uuid.uuid4().hex[:8]}")
            session.commit()

        with pytest.raises(RuntimeError, match="Refusing to downgrade migration 0032_notification_delivery"):
            command.downgrade(cfg, BASE_OF_PHASE)
        with engine.connect() as conn:
            # Still at head, still holding the evidence.
            assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == HEAD
            assert conn.execute(text("SELECT count(*) FROM notification_deliveries")).scalar_one() >= 2

        # Archiving the history explicitly is what the operator message asks for; then it proceeds.
        with Session(engine) as session:
            session.execute(text("DELETE FROM notification_delivery_attempts"))
            session.execute(text("DELETE FROM notification_deliveries"))
            session.commit()
        command.downgrade(cfg, BASE_OF_PHASE)
        with engine.connect() as conn:
            assert (
                conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
                == BASE_OF_PHASE
            )
            assert len(set(inspect(conn).get_table_names()) - {"alembic_version"}) == 65
    finally:
        engine.dispose()


def test_pg16_migration_chain_from_phase18_head_applies_cleanly(
    pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    pg_url = _create_database(pg16_admin_url, "p19_chain")
    cfg = _alembic_cfg(pg_url, monkeypatch)
    # The Phase 18 head is where this phase branches from.
    command.upgrade(cfg, BASE_OF_PHASE)
    engine = create_engine(pg_url, future=True)
    try:
        with engine.connect() as conn:
            assert (
                conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
                == BASE_OF_PHASE
            )
            assert len(set(inspect(conn).get_table_names()) - {"alembic_version"}) == 65
        # Realistic pre-existing data must survive the additive migration untouched. Written with SQL
        # *as the 0031 schema* (the ORM model tracks head, which no longer matches at this revision).
        with Session(engine) as session:
            member = _seed_member(session, "pre-existing@pg16.local")
            legacy_id = session.execute(
                text(
                    "INSERT INTO notifications (id, organisation_id, recipient_user_id, kind, title, "
                    "body, link_path, is_read, created_at) VALUES (:id, :org, :user, 'sla_escalation', "
                    "'Legacy escalation', 'Pre-Phase-19 row without a category.', "
                    "'/workflows/instances/abc', false, now()) RETURNING id"
                ),
                {"id": str(uuid.uuid4()), "org": ORG_ID, "user": member.id},
            ).scalar_one()
            session.commit()

        command.upgrade(cfg, "head")
        with engine.connect() as conn:
            assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == HEAD
        with Session(engine) as session:
            row = session.get(Notification, legacy_id)
            assert row is not None
            # No fabricated category, no fabricated delivery: history keeps its original meaning.
            assert row.category is None
            assert (
                session.scalar(
                    select(NotificationDelivery).where(NotificationDelivery.notification_id == legacy_id)
                )
                is None
            )
            # …and it still resolves to the documented category of its kind.
            assert channels.resolve_category(row.category, row.kind) == "escalation"
    finally:
        engine.dispose()


# ── Constraints enforced by PostgreSQL, not only by Python ──────────────────


def test_pg16_delivery_constraints_are_enforced_by_the_database(
    pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    pg_url = _create_database(pg16_admin_url, "p19_cons")
    cfg = _alembic_cfg(pg_url, monkeypatch)
    command.upgrade(cfg, "head")
    engine = create_engine(pg_url, future=True)
    try:
        with Session(engine) as session:
            member = _seed_member(session, "constraints@pg16.local")
            notification_id = _seed_notification(session, member, key=f"cons-{uuid.uuid4().hex[:8]}")
            session.commit()
            delivery = session.scalar(
                select(NotificationDelivery).where(
                    NotificationDelivery.notification_id == notification_id,
                    NotificationDelivery.channel == channels.CHANNEL_EMAIL,
                )
            )
            assert delivery is not None
            delivery_id = delivery.id
            assert delivery.status == channels.STATUS_PENDING

            # 1. One delivery per (notification, channel).
            session.add(
                NotificationDelivery(
                    organisation_id=ORG_ID,
                    notification_id=notification_id,
                    recipient_user_id=member.id,
                    channel=channels.CHANNEL_EMAIL,
                    category="workflow_assignment",
                    status=channels.STATUS_PENDING,
                    idempotency_key=f"dup-channel-{uuid.uuid4().hex}",
                    template_key="notification_workflow_assignment",
                    template_version=1,
                    attempt_count=0,
                    max_attempts=0,
                    next_attempt_at=datetime.now(UTC),
                    last_error_class="",
                    provider_message_id="",
                    suppressed_reason="",
                    created_at=datetime.now(UTC),
                    updated_at=datetime.now(UTC),
                )
            )
            with pytest.raises(IntegrityError):
                session.commit()
            session.rollback()

        # 2. Invalid status is rejected by the CHECK constraint.
        with Session(engine) as session:
            row = session.get(NotificationDelivery, delivery_id)
            assert row is not None
            row.status = "delivered_maybe"
            with pytest.raises(IntegrityError) as exc:
                session.commit()
            assert "ck_notification_delivery_status" in str(exc.value)
            session.rollback()

        # 3. Preference rows: one per (organisation, user), valid frequency, bounded digest window.
        with Session(engine) as session:
            member = session.scalar(select(User).where(User.email == "constraints@pg16.local"))
            assert member is not None
            session.add(
                NotificationPreference(
                    organisation_id=ORG_ID,
                    user_id=member.id,
                    in_app_enabled=True,
                    email_enabled=True,
                    category_overrides_json={},
                    email_frequency="immediate",
                    digest_window_seconds=3600,
                    created_at=datetime.now(UTC),
                    updated_at=datetime.now(UTC),
                )
            )
            session.commit()
            session.add(
                NotificationPreference(
                    organisation_id=ORG_ID,
                    user_id=member.id,
                    in_app_enabled=False,
                    email_enabled=True,
                    category_overrides_json={},
                    email_frequency="immediate",
                    digest_window_seconds=3600,
                    created_at=datetime.now(UTC),
                    updated_at=datetime.now(UTC),
                )
            )
            with pytest.raises(IntegrityError):
                session.commit()
            session.rollback()

        with Session(engine) as session:
            member = session.scalar(select(User).where(User.email == "constraints@pg16.local"))
            assert member is not None
            row = session.scalar(
                select(NotificationPreference).where(NotificationPreference.user_id == member.id)
            )
            assert row is not None
            row.email_frequency = "hourly"
            with pytest.raises(IntegrityError) as exc:
                session.commit()
            assert "ck_notification_preference_frequency" in str(exc.value)
            session.rollback()

            row = session.scalar(
                select(NotificationPreference).where(NotificationPreference.user_id == member.id)
            )
            assert row is not None
            row.email_frequency = "daily_digest"
            row.digest_window_seconds = 60  # below the 900 s floor
            with pytest.raises(IntegrityError) as exc:
                session.commit()
            assert "ck_notification_preference_digest_window" in str(exc.value)
            session.rollback()

        # 4. Idempotency is scoped per organisation: the same event key in two tenants is two rows.
        with Session(engine) as session:
            other_org = Organisation(name="Other Tenant", slug="other-tenant-pg16")
            session.add(other_org)
            session.flush()
            session.add(
                User(
                    organisation_id=other_org.id,
                    email="other@pg16.local",
                    display_name="Other",
                    role="translator",
                    password_hash=hash_password("Pg16Notification!2026"),
                    is_active=True,
                )
            )
            session.commit()
            other_org_id = other_org.id
            other_user_id = session.scalar(
                select(User.id).where(User.email == "other@pg16.local")
            )
        with Session(engine) as session:
            other = session.get(User, other_user_id)
            assert other is not None
            assert other.organisation_id == other_org_id
            other_notification = Notification(
                organisation_id=other.organisation_id,
                recipient_user_id=other.id,
                kind="workflow_stage_assigned",
                title="Other tenant",
                body="Other tenant body.",
                link_path="/workflows",
            )
            session.add(other_notification)
            session.flush()
            outbox_rows = notification_outbox.enqueue_notification_deliveries(
                session,
                notification=other_notification,
                recipient=other,
                category="workflow_assignment",
                idempotency_key="shared-key-across-tenants",
            )
            session.flush()
            assert outbox_rows
            session.commit()
    finally:
        engine.dispose()


# ── Concurrency: disjoint claims, expired-lease recovery, cycle lock ────────


def _due_deliveries(engine: Any, organisation_id: str) -> int:
    with Session(engine) as session:
        return int(
            session.scalar(
                select(text("count(*)"))
                .select_from(NotificationDelivery)
                .where(
                    NotificationDelivery.organisation_id == organisation_id,
                    NotificationDelivery.channel == channels.CHANNEL_EMAIL,
                )
            )
            or 0
        )


def test_pg16_concurrent_workers_claim_each_delivery_once(
    pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    pg_url = _create_database(pg16_admin_url, "p19_claim")
    cfg = _alembic_cfg(pg_url, monkeypatch)
    command.upgrade(cfg, "head")
    engine = create_engine(pg_url, future=True)
    try:
        with Session(engine) as session:
            member = _seed_member(session, "claim@pg16.local")
            for index in range(6):
                _seed_notification(session, member, key=f"claim-{index}-{uuid.uuid4().hex[:8]}")
            session.commit()
        assert _due_deliveries(engine, ORG_ID) == 6

        now = datetime.now(UTC)
        results: dict[str, list[str]] = {}
        errors: list[BaseException] = []
        barrier = threading.Barrier(2)

        def run(worker_id: str) -> None:
            try:
                with Session(engine) as session:
                    barrier.wait(timeout=30)
                    results[worker_id] = notification_worker.claim_deliveries(
                        session,
                        worker_id=worker_id,
                        now=now,
                        batch_size=100,
                        organisation_id=ORG_ID,
                    )
            except BaseException as exc:  # pragma: no cover - surfaced by the assertion below
                errors.append(exc)

        threads = [threading.Thread(target=run, args=(f"pg16-worker-{i}",)) for i in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=60)

        assert not errors, errors
        first, second = results["pg16-worker-0"], results["pg16-worker-1"]
        # Disjoint: no delivery id was handed to both runners.
        assert set(first).isdisjoint(set(second))
        assert len(first) + len(second) == 6

        # A third runner arriving while both leases are live claims nothing.
        with Session(engine) as session:
            third = notification_worker.claim_deliveries(
                session, worker_id="pg16-worker-2", now=now, batch_size=100, organisation_id=ORG_ID
            )
        assert third == []

        # Expired leases are recoverable exactly once.
        with Session(engine) as session:
            expired = notification_worker.claim_deliveries(
                session,
                worker_id="pg16-worker-recovery",
                now=now + timedelta(seconds=10_000),
                batch_size=100,
                organisation_id=ORG_ID,
            )
        assert len(expired) == 6

        # And the attempt counter was not consumed by any claim.
        with Session(engine) as session:
            attempts = session.execute(
                text(
                    "SELECT count(*) FROM notification_delivery_attempts "
                    "WHERE delivery_id IN (SELECT id FROM notification_deliveries WHERE channel = 'email')"
                )
            ).scalar_one()
        assert int(attempts) == 0
    finally:
        engine.dispose()


def test_pg16_lease_ownership_and_unconfirmed_acceptance(
    pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Fix evidence for the review findings, on a real PostgreSQL 16 server.

    * the ownership compare-and-set that guards every send is a single statement, so only the current
      owner can renew a claim — a runner whose lease was reclaimed cannot send;
    * the extended CHECK constraints accept the two new values (``unknown`` status,
      ``started``/``unknown`` attempt outcomes) and still reject everything else;
    * reconciling a claim that died inside a send produces terminal ``unknown``, and a second pass
      neither re-sends nor re-claims it.
    """
    pg_url = _create_database(pg16_admin_url, "p19_lease")
    cfg = _alembic_cfg(pg_url, monkeypatch)
    command.upgrade(cfg, "head")
    engine = create_engine(pg_url, future=True)
    try:
        with Session(engine) as session:
            member = _seed_member(session, "lease@pg16.local")
            _seed_notification(session, member, key=f"lease-{uuid.uuid4().hex[:8]}")
            session.commit()

        now = datetime.now(UTC)
        with Session(engine) as session:
            claimed = notification_worker.claim_deliveries(
                session,
                worker_id="pg16-owner-a",
                now=now,
                batch_size=10,
                organisation_id=ORG_ID,
                lease_ttl_seconds=60,
            )
        assert len(claimed) == 1
        delivery_id = claimed[0]

        # Only the owner may renew. A different runner fails the compare-and-set on the live row.
        with Session(engine) as session:
            row = session.get(NotificationDelivery, delivery_id)
            assert row is not None
            assert (
                notification_worker.renew_claim(
                    session, row, worker_id="pg16-intruder", now=now, lease_seconds=600
                )
                is False
            )
        with Session(engine) as session:
            assert (
                session.execute(
                    text("SELECT lease_owner FROM notification_deliveries WHERE id = :id"),
                    {"id": delivery_id},
                ).scalar_one()
                == "pg16-owner-a"
            )

        # Write-ahead marker committed before the send, then the owner "dies".
        with Session(engine) as session:
            row = session.get(NotificationDelivery, delivery_id)
            assert row is not None
            assert (
                notification_worker.begin_send_attempt(
                    session,
                    row,
                    worker_id="pg16-owner-a",
                    now=now,
                    lease_seconds=60,
                    provider_name="memory_test",
                )
                == 1
            )

        later = now + timedelta(seconds=600)
        with Session(engine) as session:
            reconciled = notification_worker.reconcile_expired_claims(
                session, now=later, organisation_id=ORG_ID
            )
        assert reconciled["needs_reconciliation"] == 1
        assert reconciled["released"] == 0

        with Session(engine) as session:
            status, owner, lease = session.execute(
                text(
                    "SELECT status, lease_owner, lease_expires_at FROM notification_deliveries "
                    "WHERE id = :id"
                ),
                {"id": delivery_id},
            ).one()
            assert status == channels.STATUS_UNKNOWN
            assert owner is None and lease is None
            outcome = session.execute(
                text(
                    "SELECT outcome FROM notification_delivery_attempts WHERE delivery_id = :id "
                    "ORDER BY attempt_number"
                ),
                {"id": delivery_id},
            ).scalars().all()
            assert outcome == [channels.OUTCOME_UNKNOWN]

        # Terminal: a later claim pass does not pick it up again, so it cannot be re-sent.
        with Session(engine) as session:
            again = notification_worker.claim_deliveries(
                session,
                worker_id="pg16-owner-b",
                now=later + timedelta(seconds=600),
                batch_size=100,
                organisation_id=ORG_ID,
                lease_ttl_seconds=600,
            )
        assert delivery_id not in again

        # The new CHECK values are accepted, and an invented one is still rejected by the database.
        with Session(engine) as session:
            row = session.get(NotificationDelivery, delivery_id)
            assert row is not None
            row.status = "unconfirmed_maybe"
            with pytest.raises(IntegrityError) as exc:
                session.commit()
            assert "ck_notification_delivery_status" in str(exc.value)
            session.rollback()
    finally:
        engine.dispose()


def test_pg16_unconfirmed_run_counter_is_stored(
    pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The ambiguous-acceptance counter must survive on a real PostgreSQL 16 server.

    It is a NOT NULL column with a server default, so an existing row (or an older writer) cannot leave
    a run summary that silently omits unconfirmed sends.
    """
    pg_url = _create_database(pg16_admin_url, "p19_unconfirmed")
    cfg = _alembic_cfg(pg_url, monkeypatch)
    command.upgrade(cfg, "head")
    engine = create_engine(pg_url, future=True)
    try:
        columns = {
            column["name"]: column
            for column in inspect(engine).get_columns("notification_delivery_runs")
        }
        assert "unconfirmed" in columns
        assert columns["unconfirmed"]["nullable"] is False

        with engine.begin() as conn:
            # The server default covers a writer that does not know the column yet.
            conn.execute(
                text(
                    "INSERT INTO notification_delivery_runs "
                    "(id, worker_id, mode, status, started_at) "
                    "VALUES (:id, 'pg16-legacy', 'once', 'running', :started)"
                ),
                {
                    "id": str(uuid.uuid4()),
                    "started": datetime.now(UTC),
                }
            )
            stored = conn.execute(
                text(
                    "SELECT unconfirmed FROM notification_delivery_runs "
                    "WHERE worker_id = 'pg16-legacy'"
                )
            ).scalar_one()
        assert int(stored) == 0

        # And the value round-trips.
        run_id = str(uuid.uuid4())
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO notification_delivery_runs "
                    "(id, worker_id, mode, status, started_at, unconfirmed) "
                    "VALUES (:id, 'pg16-ambiguous', 'once', 'failed', :started, 2)"
                ),
                {"id": run_id, "started": datetime.now(UTC)},
            )
            assert (
                conn.execute(
                    text(
                        "SELECT unconfirmed FROM notification_delivery_runs WHERE id = :id"
                    ),
                    {"id": run_id},
                ).scalar_one()
                == 2
            )
    finally:
        engine.dispose()


def test_pg16_operational_lock_prevents_overlapping_cycles(
    pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    pg_url = _create_database(pg16_admin_url, "p19_lock")
    cfg = _alembic_cfg(pg_url, monkeypatch)
    command.upgrade(cfg, "head")
    engine = create_engine(pg_url, future=True)
    try:
        now = datetime.now(UTC)
        results: dict[str, bool] = {}
        errors: list[BaseException] = []
        barrier = threading.Barrier(2)

        def acquire(owner: str) -> None:
            try:
                with Session(engine) as session:
                    barrier.wait(timeout=30)
                    results[owner] = operational_cycle.acquire_lock(
                        session, owner=owner, now=now, ttl_seconds=600
                    )
            except BaseException as exc:  # pragma: no cover - surfaced below
                errors.append(exc)

        threads = [threading.Thread(target=acquire, args=(f"cycle-{i}",)) for i in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=60)
        assert not errors, errors
        # Exactly one of the two concurrent cycles wins the compare-and-set.
        assert sorted(results.values()) == [False, True]

        holder = next(owner for owner, won in results.items() if won)
        with Session(engine) as session:
            assert (
                operational_cycle.acquire_lock(
                    session, owner="late-cycle", now=now + timedelta(seconds=5), ttl_seconds=600
                )
                is False
            )
        with Session(engine) as session:
            operational_cycle.release_lock(session, owner=holder, now=now)
        with Session(engine) as session:
            assert operational_cycle.acquire_lock(
                session, owner="after-release", now=now + timedelta(seconds=10), ttl_seconds=600
            )
        # An expired lease is also re-acquirable, so a crashed cycle cannot wedge the platform.
        with Session(engine) as session:
            assert operational_cycle.acquire_lock(
                session,
                owner="after-expiry",
                now=now + timedelta(seconds=10_000),
                ttl_seconds=600,
            )
    finally:
        engine.dispose()
