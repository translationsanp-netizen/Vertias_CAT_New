"""Phase 20 integration tests — scheduling, run governance, retries, recovery, RBAC and honesty.

These exercise the real HTTP surface and the real service/tick code against a real SQLite database.
Nothing here contacts SMTP: every cycle runs with :class:`InMemoryEmailTransport`.

Each test gets its own application and database. That is deliberate: a scheduler tick is global, so a
schedule created by one test would otherwise be claimed by another test's tick and the assertions would
stop being about the thing under test.

The groups pin these guarantees:

* **Configuration and evidence** — cadence/timezone validation, administrator-only changes, append-only
  audit + event rows, tenant isolation, refusal of client accounts.
* **Exactly one execution per window** — a repeated tick, a live execution and two concurrent ticks all
  leave a single row; the per-tick window limit defers work without dropping it.
* **Missed windows and catch-up** — missed occurrences are *reported*, and catch-up claims one window at a
  time, never a burst.
* **Ordering and truthfulness** — SLA evaluation precedes delivery, and a failed first step is never
  reported as a completed cycle.
* **Retries and recovery** — bounded attempts with backoff on the same row, an abandoned lease recovered
  as evidence, and an administrative retry that cannot duplicate the window.
* **Honest health** — "configured" is not "running", and a declared provider is never reported as
  available or installed.
"""

from __future__ import annotations

import threading
import time
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from app.config import Settings
from app.db.models import (
    AuditEvent,
    OperationalJobLock,
    OperationsSchedule,
    OperationsScheduleEvent,
    Organisation,
    ScheduleExecution,
    SchedulerHeartbeat,
    User,
    ensure_utc,
)
from app.domain import scheduling
from app.main import create_app
from app.security.auth import hash_password
from app.services import notification_worker, operational_cycle, schedule_service, sla_worker
from app.services.email_transport import InMemoryEmailTransport
from fastapi.testclient import TestClient
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

PASSWORD = "Phase20Schedule!2026"
BASE = "/api/v1/operations/scheduling"
EMAILS = {
    "admin": "admin@tmu.local",
    "pm": "pm@tmu.local",
    "reviewer": "reviewer@tmu.local",
    "translator": "translator@tmu.local",
    "client": "client@tmu.local",
    "other_admin": "other-admin@tmu.local",
}


def _settings(tmp_path: Any, name: str, **overrides: Any) -> Settings:
    values: dict[str, Any] = dict(
        environment="staging",
        database_url=f"sqlite:///{(tmp_path / name).as_posix()}",
        storage_backend="local",
        storage_root=tmp_path / f"store_{name}",
        session_secret="11223344556677889900aabbccddeeff11223344556677889900aabbccddeeff",
        require_authenticated_session=True,
        allow_dev_actor_header=False,
        default_demo_password=PASSWORD,
        cors_origins="https://cat.example.org",
        email_backend="memory_test",
        email_smtp_from_address="no-reply@cat.example.org",
        public_app_base_url="https://cat.example.org",
        operations_scheduler_heartbeat_stale_seconds=600,
        operations_scheduler_max_windows_per_tick=10,
    )
    values.update(overrides)
    return Settings(**values)


def _login(client: TestClient, email: str) -> dict[str, str]:
    res = client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


@pytest.fixture()
def env(tmp_path: Any) -> Iterator[dict[str, Any]]:
    settings = _settings(tmp_path, "phase20.db")
    app = create_app(settings)
    with TestClient(app) as client:
        assert app.state.db_manager is not None
        engine = app.state.db_manager.engine
        with Session(engine) as session:
            other_org = Organisation(
                name="Phase 20 Other Tenant", slug=f"phase20-other-{uuid.uuid4().hex[:8]}"
            )
            session.add(other_org)
            session.flush()
            session.add(
                User(
                    organisation_id=other_org.id,
                    email=EMAILS["other_admin"],
                    display_name="Other Tenant Admin",
                    role="admin",
                    password_hash=hash_password(PASSWORD),
                    is_active=True,
                )
            )
            session.commit()
            org_id = session.scalar(
                select(User.organisation_id).where(User.email == EMAILS["admin"])
            )
            other_org_id = other_org.id

        cache: dict[str, dict[str, str]] = {}

        def headers_for(role: str) -> dict[str, str]:
            if role not in cache:
                cache[role] = _login(client, EMAILS[role])
            return cache[role]

        yield {
            "client": client,
            "app": app,
            "engine": engine,
            "settings": settings,
            "session_factory": app.state.db_manager.session_factory,
            "headers": headers_for,
            "org_id": org_id,
            "other_org_id": other_org_id,
        }


def _create(env: dict[str, Any], *, key: str | None = None, actor: str = "admin", **overrides: Any):
    payload = {
        "schedule_key": key or f"sched-{uuid.uuid4().hex[:8]}",
        "name": "Operations cycle",
        "reason": "Phase 20 integration test schedule",
        "cadence": "interval",
        "interval_minutes": 60,
        "grace_seconds": 0,
        "max_catchup_hours": 24,
        "catch_up_policy": "skip",
        "max_attempts": 3,
        "retry_base_seconds": 60,
        "retry_max_seconds": 300,
    }
    payload.update(overrides)
    res = env["client"].post(
        f"{BASE}/schedules", headers=env["headers"](actor), json=payload
    )
    assert res.status_code == 200, res.text
    return res.json()


def _tick(env: dict[str, Any], *, now: datetime | None = None, **kwargs: Any) -> dict[str, Any]:
    moment = now or datetime.now(UTC)

    def now_fn() -> datetime:
        return moment

    kwargs.setdefault("transport", InMemoryEmailTransport())
    return schedule_service.run_tick(
        env["session_factory"], env["settings"], now_fn=now_fn, **kwargs
    )


def _executions(env: dict[str, Any], schedule_id: str) -> list[ScheduleExecution]:
    with Session(env["engine"]) as session:
        return list(
            session.scalars(
                select(ScheduleExecution)
                .where(ScheduleExecution.schedule_id == schedule_id)
                .order_by(ScheduleExecution.window_start_at.asc())
            ).all()
        )


def _count(env: dict[str, Any], model: Any, *conditions: Any) -> int:
    with Session(env["engine"]) as session:
        return int(session.scalar(select(func.count()).select_from(model).where(*conditions)) or 0)


def _health(env: dict[str, Any], role: str = "admin") -> dict[str, Any]:
    res = env["client"].get(f"{BASE}/health", headers=env["headers"](role))
    assert res.status_code == 200, res.text
    return res.json()


# ══════════════════════════════════════════════════════════════════════════════
# Configuration, authorisation and evidence
# ══════════════════════════════════════════════════════════════════════════════
def test_schedule_creation_is_admin_only_validated_and_audited(env: dict[str, Any]) -> None:
    payload = {
        "schedule_key": "governed-cycle",
        "name": "Governed cycle",
        "reason": "Enable the managed operations cycle",
        "cadence": "interval",
        "interval_minutes": 30,
    }
    denied = env["client"].post(
        f"{BASE}/schedules", headers=env["headers"]("pm"), json=payload
    )
    assert denied.status_code == 403
    assert _count(env, OperationsSchedule, OperationsSchedule.schedule_key == "governed-cycle") == 0

    created = env["client"].post(
        f"{BASE}/schedules", headers=env["headers"]("admin"), json=payload
    )
    assert created.status_code == 200, created.text
    body = created.json()
    assert body["schedule_key"] == "governed-cycle"
    assert body["version"] == 1
    assert body["state"] == "never_run"
    assert body["anchor_at"] is not None
    assert body["next_window_at"] is not None

    # Both evidence trails exist: the platform audit row and the scheduling event.
    with Session(env["engine"]) as session:
        audit = session.scalar(
            select(AuditEvent).where(
                AuditEvent.action == "operations.schedule_created",
                AuditEvent.entity_id == body["id"],
            )
        )
        event = session.scalar(
            select(OperationsScheduleEvent).where(
                OperationsScheduleEvent.schedule_id == body["id"],
                OperationsScheduleEvent.event_type == "schedule_created",
            )
        )
    assert audit is not None
    assert audit.metadata_json["reason"].startswith("Enable the managed")
    assert event is not None and event.actor_role == "admin"

    duplicate = env["client"].post(
        f"{BASE}/schedules", headers=env["headers"]("admin"), json=payload
    )
    assert duplicate.status_code == 409


def test_schedule_validation_refuses_incoherent_definitions(env: dict[str, Any]) -> None:
    admin = env["headers"]("admin")
    short_reason = env["client"].post(
        f"{BASE}/schedules",
        headers=admin,
        json={"schedule_key": "no-reason", "name": "x", "reason": "short"},
    )
    assert short_reason.status_code == 422

    bad_tz = env["client"].post(
        f"{BASE}/schedules",
        headers=admin,
        json={
            "schedule_key": "bad-tz",
            "name": "Bad timezone",
            "reason": "Attempt an invalid timezone definition",
            "cadence": "daily",
            "timezone": "Mars/Olympus",
        },
    )
    assert bad_tz.status_code == 422
    assert bad_tz.json()["error_code"] == "OPERATIONS_SCHEDULE_INVALID"

    bad_cadence = env["client"].post(
        f"{BASE}/schedules",
        headers=admin,
        json={
            "schedule_key": "bad-cadence",
            "name": "Bad cadence",
            "reason": "Attempt an invalid cadence definition",
            "cadence": "hourly",
        },
    )
    assert bad_cadence.status_code == 422

    bad_policy = env["client"].post(
        f"{BASE}/schedules",
        headers=admin,
        json={
            "schedule_key": "bad-policy",
            "name": "Bad policy",
            "reason": "Attempt an invalid catch-up policy",
            "interval_minutes": 60,
            "catch_up_policy": "run_everything",
        },
    )
    assert bad_policy.status_code == 422

    for key in ("no-reason", "bad-tz", "bad-cadence", "bad-policy"):
        assert _count(env, OperationsSchedule, OperationsSchedule.schedule_key == key) == 0


def test_schedule_update_records_before_and_after_and_bumps_version(env: dict[str, Any]) -> None:
    created = _create(env, key=f"patch-{uuid.uuid4().hex[:6]}", interval_minutes=60)
    patched = env["client"].patch(
        f"{BASE}/schedules/{created['id']}",
        headers=env["headers"]("admin"),
        json={
            "reason": "Reduce the cadence to five minutes",
            "interval_minutes": 5,
            "enabled": False,
        },
    )
    assert patched.status_code == 200, patched.text
    body = patched.json()
    assert body["interval_minutes"] == 5
    assert body["enabled"] is False
    assert body["state"] == "disabled"
    assert body["version"] == created["version"] + 1

    with Session(env["engine"]) as session:
        audit = session.scalar(
            select(AuditEvent).where(
                AuditEvent.action == "operations.schedule_updated",
                AuditEvent.entity_id == created["id"],
            )
        )
    assert audit is not None
    assert audit.metadata_json["before"]["interval_minutes"] == 60
    assert audit.metadata_json["after"]["interval_minutes"] == 5
    assert audit.metadata_json["after"]["enabled"] is False

    denied = env["client"].patch(
        f"{BASE}/schedules/{created['id']}",
        headers=env["headers"]("pm"),
        json={"reason": "Project manager would like to change the cadence", "interval_minutes": 15},
    )
    assert denied.status_code == 403
    assert _count(env, OperationsSchedule, OperationsSchedule.id == created["id"]) == 1
    current = env["client"].get(
        f"{BASE}/schedules/{created['id']}", headers=env["headers"]("admin")
    ).json()
    assert current["interval_minutes"] == 5


def test_schedules_are_tenant_isolated(env: dict[str, Any]) -> None:
    mine = _create(env, key=f"tenant-{uuid.uuid4().hex[:6]}")
    other = env["headers"]("other_admin")
    listed = env["client"].get(f"{BASE}/schedules", headers=other)
    assert listed.status_code == 200
    assert listed.json()["items"] == []

    # Reading or patching an id from another tenant is a 404, identical to a missing id.
    assert env["client"].get(f"{BASE}/schedules/{mine['id']}", headers=other).status_code == 404
    assert (
        env["client"].patch(
            f"{BASE}/schedules/{mine['id']}",
            headers=other,
            json={"reason": "Cross tenant attempt", "enabled": False},
        ).status_code
        == 404
    )
    missing = env["client"].get(f"{BASE}/schedules/{uuid.uuid4()}", headers=other)
    assert missing.status_code == 404
    assert missing.json()["error_code"] == "RESOURCE_NOT_FOUND"


def test_a_tick_scoped_to_one_tenant_never_touches_another(env: dict[str, Any]) -> None:
    created = _create(env, key=f"scoped-{uuid.uuid4().hex[:6]}", interval_minutes=60)
    summary = _tick(env, now=datetime.now(UTC), organisation_id=env["other_org_id"])
    assert summary["schedules_evaluated"] == 0
    assert summary["executions_claimed"] == 0
    assert _executions(env, created["id"]) == []

    # The owning tenant's tick does claim it.
    owned = _tick(env, now=datetime.now(UTC), organisation_id=env["org_id"])
    assert owned["executions_claimed"] == 1
    assert len(_executions(env, created["id"])) == 1


def test_client_and_read_only_roles_cannot_reach_the_scheduling_surface(
    env: dict[str, Any],
) -> None:
    for path in (f"{BASE}/schedules", f"{BASE}/health", f"{BASE}/executions", f"{BASE}/providers"):
        assert env["client"].get(path, headers=env["headers"]("client")).status_code == 403
        assert env["client"].get(path, headers=env["headers"]("translator")).status_code == 403
        assert env["client"].get(path, headers=env["headers"]("pm")).status_code == 200

    # No deletion surface: a schedule's history must not be removable through the API.
    created = _create(env, key=f"nodelete-{uuid.uuid4().hex[:6]}")
    assert (
        env["client"].delete(
            f"{BASE}/schedules/{created['id']}", headers=env["headers"]("admin")
        ).status_code
        in (404, 405)
    )
    assert env["client"].delete(f"{BASE}/events", headers=env["headers"]("admin")).status_code in (
        404,
        405,
    )


# ══════════════════════════════════════════════════════════════════════════════
# Exactly one execution per window
# ══════════════════════════════════════════════════════════════════════════════
def test_repeated_ticks_produce_exactly_one_execution_per_window(env: dict[str, Any]) -> None:
    created = _create(env, key=f"once-{uuid.uuid4().hex[:6]}", interval_minutes=60)
    now = datetime.now(UTC)
    first = _tick(env, now=now)
    assert first["status"] == "succeeded"
    assert first["executions_claimed"] == 1

    second = _tick(env, now=now + timedelta(seconds=30))
    assert second["executions_claimed"] == 0
    rows = _executions(env, created["id"])
    assert len(rows) == 1
    assert rows[0].status == scheduling.STATUS_SUCCEEDED
    assert rows[0].attempt_count == 1


def test_a_live_execution_prevents_an_overlapping_run(env: dict[str, Any]) -> None:
    created = _create(env, key=f"overlap-{uuid.uuid4().hex[:6]}", interval_minutes=60)
    now = datetime.now(UTC)
    with Session(env["engine"]) as session:
        session.add(
            ScheduleExecution(
                organisation_id=env["org_id"],
                schedule_id=created["id"],
                schedule_version=created["version"],
                window_key="i:19990101T0000Z",
                window_start_at=now - timedelta(hours=2),
                scheduled_for=now - timedelta(hours=2),
                trigger=scheduling.TRIGGER_SCHEDULED,
                status=scheduling.STATUS_RUNNING,
                attempt_count=1,
                max_attempts=3,
                lease_owner="other-runner",
                lease_expires_at=now + timedelta(minutes=30),
                started_at=now - timedelta(minutes=1),
            )
        )
        session.commit()

    summary = _tick(env, now=now)
    assert summary["executions_deferred"] == 1
    assert summary["executions_claimed"] == 0
    assert len(_executions(env, created["id"])) == 1

    health = _health(env)
    entry = next(item for item in health["schedules"] if item["id"] == created["id"])
    assert entry["state"] == "running"
    assert entry["live_execution_id"] is not None


def test_tick_is_bounded_by_the_maximum_window_limit(env: dict[str, Any]) -> None:
    created = [_create(env, key=f"bound-{uuid.uuid4().hex[:6]}", interval_minutes=60) for _ in range(3)]
    now = datetime.now(UTC)
    summary = _tick(env, now=now, max_windows=2)
    assert summary["executions_claimed"] == 2
    assert "Bounded at 2 windows" in summary["note"]

    # The deferred window is not dropped: the next tick claims it.
    second = _tick(env, now=now + timedelta(seconds=10), max_windows=10)
    assert second["executions_claimed"] == 1
    assert all(len(_executions(env, item["id"])) == 1 for item in created)


def test_concurrent_ticks_never_claim_the_same_window_twice(env: dict[str, Any]) -> None:
    """Two real threads, one database, one window: exactly one execution row may exist."""
    created = _create(env, key=f"race-{uuid.uuid4().hex[:6]}", interval_minutes=60)
    now = datetime.now(UTC)
    results: list[dict[str, Any]] = []
    errors: list[BaseException] = []
    barrier = threading.Barrier(2)

    def run() -> None:
        try:
            barrier.wait(timeout=30)
            results.append(_tick(env, now=now))
        except BaseException as exc:  # pragma: no cover - surfaced by the assertion below
            errors.append(exc)

    threads = [threading.Thread(target=run) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=120)

    assert not errors, errors
    rows = _executions(env, created["id"])
    assert len(rows) == 1
    assert rows[0].status == scheduling.STATUS_SUCCEEDED
    assert sum(int(item["executions_claimed"]) for item in results) == 1
    assert sum(int(item["executions_completed"]) for item in results) == 1
    # One invocation did the work; the other either lost the scope lock or the window claim, and said so.
    assert {item["status"] for item in results} <= {"succeeded", "skipped_locked"}


# ══════════════════════════════════════════════════════════════════════════════
# Missed windows and catch-up
# ══════════════════════════════════════════════════════════════════════════════
def test_missed_windows_are_reported_and_catch_up_claims_one_at_a_time(
    env: dict[str, Any],
) -> None:
    created = _create(
        env,
        key=f"catchup-{uuid.uuid4().hex[:6]}",
        interval_minutes=60,
        catch_up_policy="run_once",
        max_catchup_hours=12,
    )
    now = datetime.now(UTC)
    # Three hours of history with no tick: the current window runs, the older ones are reported.
    first = _tick(env, now=now + timedelta(hours=3))
    assert first["missed_windows"] >= 2
    assert first["executions_claimed"] == 1
    rows = _executions(env, created["id"])
    assert len(rows) == 1
    assert rows[0].trigger == scheduling.TRIGGER_SCHEDULED

    # The next tick cannot re-run the current window, so it takes exactly one missed window — the
    # oldest one, which is why the catch-up row sorts *before* the current window in the history.
    second = _tick(env, now=now + timedelta(hours=3, seconds=20))
    assert second["executions_claimed"] == 1
    rows = _executions(env, created["id"])
    assert len(rows) == 2
    assert [row.trigger for row in rows] == [
        scheduling.TRIGGER_CATCH_UP,
        scheduling.TRIGGER_SCHEDULED,
    ]
    assert rows[0].window_start_at < rows[1].window_start_at


def test_skip_policy_reports_missed_windows_without_running_them(env: dict[str, Any]) -> None:
    created = _create(
        env,
        key=f"skipmiss-{uuid.uuid4().hex[:6]}",
        interval_minutes=60,
        catch_up_policy="skip",
        max_catchup_hours=6,
    )
    now = datetime.now(UTC)
    summary = _tick(env, now=now + timedelta(hours=2, minutes=30))
    assert summary["missed_windows"] >= 1
    rows = _executions(env, created["id"])
    assert len(rows) == 1
    assert rows[0].trigger == scheduling.TRIGGER_SCHEDULED

    # A second tick still refuses to invent runs for the backlog under "skip".
    second = _tick(env, now=now + timedelta(hours=2, minutes=40))
    assert second["executions_claimed"] == 0
    assert len(_executions(env, created["id"])) == 1


def test_a_long_outage_reports_the_backlog_without_running_it_all(env: dict[str, Any]) -> None:
    """Thirty hours without a tick must not become thirty executions: the backlog is reported, not run."""
    created = _create(
        env,
        key=f"horizon-{uuid.uuid4().hex[:6]}",
        interval_minutes=60,
        catch_up_policy="run_once",
        max_catchup_hours=1,
    )
    late = datetime.now(UTC) + timedelta(hours=30)
    summary = _tick(env, now=late)
    rows = _executions(env, created["id"])
    # Exactly one window — the current one — runs. The 29 older windows are counted as missed, not run.
    assert summary["executions_claimed"] == 1
    assert summary["missed_windows"] >= 1
    assert len(rows) == 1
    assert rows[0].trigger == scheduling.TRIGGER_SCHEDULED
    assert rows[0].window_start_at.replace(tzinfo=UTC) > late - timedelta(hours=2)

    # A follow-up tick can catch up one window *inside* the one-hour horizon, never the whole outage.
    follow_up = _tick(env, now=late + timedelta(minutes=1))
    assert follow_up["executions_claimed"] <= 1
    assert len(_executions(env, created["id"])) <= 2


# ══════════════════════════════════════════════════════════════════════════════
# Ordering and truthfulness
# ══════════════════════════════════════════════════════════════════════════════
def test_sla_evaluation_always_precedes_delivery(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    created = _create(env, key=f"order-{uuid.uuid4().hex[:6]}", interval_minutes=60)
    order: list[str] = []
    real_sla, real_delivery = sla_worker.run_once, notification_worker.run_once

    def sla_run(*args: Any, **kwargs: Any) -> Any:
        order.append("sla")
        return real_sla(*args, **kwargs)

    def delivery_run(*args: Any, **kwargs: Any) -> Any:
        order.append("delivery")
        return real_delivery(*args, **kwargs)

    monkeypatch.setattr(sla_worker, "run_once", sla_run)
    monkeypatch.setattr(notification_worker, "run_once", delivery_run)
    summary = _tick(env, now=datetime.now(UTC))

    assert order == ["sla", "delivery"]
    assert summary["executions_completed"] == 1
    row = _executions(env, created["id"])[0]
    assert row.status == scheduling.STATUS_SUCCEEDED
    assert row.sla_status == "succeeded"
    assert row.delivery_status == "succeeded"


def test_a_failed_first_step_is_never_reported_as_completion(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    created = _create(env, key=f"firstfail-{uuid.uuid4().hex[:6]}", interval_minutes=60)
    real_sla = sla_worker.run_once
    real_delivery = notification_worker.run_once
    attempted: list[str] = []

    def failing_sla(*args: Any, **kwargs: Any) -> Any:
        summary = real_sla(*args, **kwargs)
        summary.status = "failed"
        summary.error_class = "sla_step_failed"
        attempted.append("sla")
        return summary

    def delivery(*args: Any, **kwargs: Any) -> Any:
        attempted.append("delivery")
        return real_delivery(*args, **kwargs)

    monkeypatch.setattr(sla_worker, "run_once", failing_sla)
    monkeypatch.setattr(notification_worker, "run_once", delivery)
    summary = _tick(env, now=datetime.now(UTC))

    assert summary["status"] == "failed"
    assert summary["exit_code"] == 1
    assert summary["executions_failed"] == 1
    assert summary["executions_completed"] == 0
    # The second step still ran and is recorded: a partial cycle is visible, not hidden.
    assert attempted == ["sla", "delivery"]
    row = _executions(env, created["id"])[0]
    assert row.status == scheduling.STATUS_FAILED
    assert row.sla_status == "failed"
    assert row.delivery_status == "succeeded"
    assert row.error_class == "sla_step_failed"
    assert row.exit_code == 1
    assert row.next_attempt_at is not None  # attempts remain, so it is retryable

    health = _health(env)
    entry = next(item for item in health["schedules"] if item["id"] == created["id"])
    assert entry["state"] == "failing"
    assert health["executions_last_24h"]["failed"] >= 1


def test_a_raising_step_records_the_cycle_as_failed(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    created = _create(env, key=f"raise-{uuid.uuid4().hex[:6]}", interval_minutes=60)

    def boom(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("simulated SLA evaluation failure")

    monkeypatch.setattr(sla_worker, "run_once", boom)
    summary = _tick(env, now=datetime.now(UTC))
    assert summary["status"] == "failed"
    row = _executions(env, created["id"])[0]
    assert row.status == scheduling.STATUS_FAILED
    # A step that raised produced no summary, so the record says "not run" rather than inventing counts.
    assert row.sla_status == "not_run"
    assert row.delivery_status == "not_run"
    assert row.exit_code == 1
    assert row.error_class == "RuntimeError"


# ══════════════════════════════════════════════════════════════════════════════
# Retries, backoff and recovery
# ══════════════════════════════════════════════════════════════════════════════
def test_retry_backoff_bounds_attempts_and_never_duplicates_the_window(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    created = _create(
        env,
        key=f"retry-{uuid.uuid4().hex[:6]}",
        interval_minutes=60,
        max_attempts=2,
        retry_base_seconds=60,
        retry_max_seconds=120,
    )

    def always_fails(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("simulated cycle failure")

    monkeypatch.setattr(sla_worker, "run_once", always_fails)
    start = datetime.now(UTC)
    first = _tick(env, now=start)
    assert first["executions_failed"] == 1
    row = _executions(env, created["id"])[0]
    assert row.status == scheduling.STATUS_FAILED
    assert row.attempt_count == 1
    assert row.next_attempt_at is not None
    backoff = (row.next_attempt_at.replace(tzinfo=UTC) - start).total_seconds()
    assert 1 <= backoff <= 120

    # Before the backoff elapses the window is not retried.
    early = _tick(env, now=start + timedelta(seconds=5))
    assert early["executions_claimed"] == 0
    assert _executions(env, created["id"])[0].attempt_count == 1

    # After it elapses the *same* row is attempted again, and the budget is then spent.
    second = _tick(env, now=start + timedelta(seconds=backoff + 5))
    assert second["executions_claimed"] == 1
    rows = _executions(env, created["id"])
    assert len(rows) == 1
    assert rows[0].attempt_count == 2
    assert rows[0].status == scheduling.STATUS_FAILED
    assert rows[0].next_attempt_at is None

    # Exhausted: a tick inside the same window never resurrects it, and no second row appears.
    third = _tick(env, now=start + timedelta(minutes=20))
    assert third["executions_claimed"] == 0
    rows = _executions(env, created["id"])
    assert len(rows) == 1
    assert rows[0].attempt_count == 2
    assert rows[0].status == scheduling.STATUS_FAILED


def test_an_abandoned_execution_is_recovered_as_evidence_not_silently_rerun(
    env: dict[str, Any]
) -> None:
    created = _create(env, key=f"stale-{uuid.uuid4().hex[:6]}", interval_minutes=60)
    now = datetime.now(UTC)
    with Session(env["engine"]) as session:
        session.add(
            ScheduleExecution(
                organisation_id=env["org_id"],
                schedule_id=created["id"],
                schedule_version=created["version"],
                window_key="i:20260101T0000Z",
                window_start_at=now - timedelta(hours=1),
                scheduled_for=now - timedelta(hours=1),
                trigger=scheduling.TRIGGER_SCHEDULED,
                status=scheduling.STATUS_RUNNING,
                attempt_count=1,
                max_attempts=1,  # no budget left, so recovery must not re-run it
                lease_owner="dead-runner",
                lease_expires_at=now - timedelta(minutes=5),
                started_at=now - timedelta(minutes=30),
            )
        )
        session.commit()

    summary = _tick(env, now=now)
    assert summary["stale_recovered"] == 1
    stale = next(
        row for row in _executions(env, created["id"]) if row.window_key == "i:20260101T0000Z"
    )
    assert stale.status == scheduling.STATUS_ABANDONED
    assert stale.error_class == "worker_abandoned"
    assert stale.lease_owner == ""
    assert stale.next_attempt_at is None

    with Session(env["engine"]) as session:
        event = session.scalar(
            select(OperationsScheduleEvent).where(
                OperationsScheduleEvent.execution_id == stale.id,
                OperationsScheduleEvent.event_type == "execution_abandoned",
            )
        )
    assert event is not None
    assert event.actor_id is None  # no fabricated human actor: this was a worker crash
    assert event.actor_role == "worker"


def test_administrative_retry_requires_admin_a_reason_and_keeps_one_row(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    created = _create(env, key=f"opretry-{uuid.uuid4().hex[:6]}", interval_minutes=60, max_attempts=3)

    def boom(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("simulated failure for the retry path")

    monkeypatch.setattr(sla_worker, "run_once", boom)
    _tick(env, now=datetime.now(UTC))
    row = _executions(env, created["id"])[0]
    assert row.status == scheduling.STATUS_FAILED

    short = env["client"].post(
        f"{BASE}/executions/{row.id}/retry",
        headers=env["headers"]("admin"),
        json={"reason": "short"},
    )
    assert short.status_code == 422
    denied = env["client"].post(
        f"{BASE}/executions/{row.id}/retry",
        headers=env["headers"]("pm"),
        json={"reason": "Project manager would like another attempt"},
    )
    assert denied.status_code == 403

    accepted = env["client"].post(
        f"{BASE}/executions/{row.id}/retry",
        headers=env["headers"]("admin"),
        json={"reason": "Investigated the simulated failure and re-queued the window"},
    )
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["trigger"] == scheduling.TRIGGER_OPERATOR_RETRY
    assert accepted.json()["status"] == scheduling.STATUS_FAILED
    assert len(_executions(env, created["id"])) == 1  # one row per window, always

    with Session(env["engine"]) as session:
        audit = session.scalar(
            select(AuditEvent).where(
                AuditEvent.action == "operations.execution_retry_requested",
                AuditEvent.entity_id == row.id,
            )
        )
    assert audit is not None
    assert audit.metadata_json["window_key"] == row.window_key

    # A completed window is not retryable at all, and the refusal is explicit.
    monkeypatch.undo()
    _tick(env, now=datetime.now(UTC) + timedelta(minutes=5))
    rows = _executions(env, created["id"])
    assert len(rows) == 1
    assert rows[0].status == scheduling.STATUS_SUCCEEDED
    refused = env["client"].post(
        f"{BASE}/executions/{rows[0].id}/retry",
        headers=env["headers"]("admin"),
        json={"reason": "Attempt to retry a completed window"},
    )
    assert refused.status_code == 409
    assert refused.json()["error_code"] == "OPERATIONS_EXECUTION_RETRY_REFUSED"


def test_retry_of_an_exhausted_window_is_refused_with_the_budget_in_the_payload(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    created = _create(env, key=f"budget-{uuid.uuid4().hex[:6]}", max_attempts=1, interval_minutes=60)

    def boom(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("simulated failure with no budget left")

    monkeypatch.setattr(sla_worker, "run_once", boom)
    _tick(env, now=datetime.now(UTC))
    row = _executions(env, created["id"])[0]
    assert row.next_attempt_at is None
    refused = env["client"].post(
        f"{BASE}/executions/{row.id}/retry",
        headers=env["headers"]("admin"),
        json={"reason": "Operator wants another attempt anyway"},
    )
    assert refused.status_code == 409
    assert refused.json()["error_code"] == "OPERATIONS_EXECUTION_RETRY_REFUSED"
    assert refused.json()["diagnostics"]["max_attempts"] == 1


# ══════════════════════════════════════════════════════════════════════════════
# Honest health and provider neutrality
# ══════════════════════════════════════════════════════════════════════════════
def test_health_separates_configured_from_actually_running(env: dict[str, Any]) -> None:
    before = _health(env)
    assert before["heartbeat"]["has_ever_run"] is False
    assert before["heartbeat"]["is_fresh"] is False
    assert before["provider"]["key"] == "none"
    assert before["provider"]["configured"] is False
    assert before["invocation"]["scheduler_installed_by_platform"] is False
    assert before["invocation"]["ordering"] == ["sla_evaluation", "notification_delivery"]
    assert any("does not run itself" in line for line in before["guidance"])

    _create(env, key=f"health-{uuid.uuid4().hex[:6]}", interval_minutes=60)
    summary = _tick(env, now=datetime.now(UTC))
    after = _health(env)
    assert after["heartbeat"]["has_ever_run"] is True
    assert after["heartbeat"]["is_fresh"] is True
    assert after["heartbeat"]["age_seconds"] >= 0
    assert after["heartbeat"]["last"]["status"] == "succeeded"
    assert after["heartbeat"]["last"]["executions_claimed"] == summary["executions_claimed"] == 1
    assert after["executions_last_24h"]["succeeded"] == 1

    providers = env["client"].get(
        f"{BASE}/providers", headers=env["headers"]("admin")
    ).json()
    external = next(item for item in providers["items"] if item["key"] == "external_cron")
    assert external["available_on_current_hosting"] is False
    assert external["requires_external_service"] is True
    platform = next(item for item in providers["items"] if item["key"] == "platform_scheduler")
    assert "purchase" in platform["cost_assumption"].lower()
    assert providers["default"] == "none"


def test_declared_provider_does_not_claim_availability(tmp_path: Any) -> None:
    settings = _settings(tmp_path, "provider.db", operations_scheduling_provider="external_cron")
    app = create_app(settings)
    with TestClient(app) as client:
        admin = _login(client, EMAILS["admin"])
        health = client.get(f"{BASE}/health", headers=admin).json()
        assert health["provider"]["configured"] is True
        assert health["provider"]["key"] == "external_cron"
        assert health["provider"]["available_on_current_hosting"] is False
        # Declared but never invoked: the heartbeat is the truth, and it says "never".
        assert health["heartbeat"]["has_ever_run"] is False
        assert health["heartbeat"]["is_fresh"] is False
        assert health["guidance"]
        assert not any("purchase" in str(item) for item in health["schedules"])


def test_an_unknown_provider_fails_closed(tmp_path: Any) -> None:
    settings = _settings(tmp_path, "badprovider.db", operations_scheduling_provider="cron-magic")
    app = create_app(settings)
    with TestClient(app) as client:
        admin = _login(client, EMAILS["admin"])
        summary = schedule_service.run_tick(app.state.db_manager.session_factory, settings)
        assert summary["status"] == "failed"
        assert summary["exit_code"] == 1
        assert summary["error_class"] == "provider_invalid"
        assert summary["executions_claimed"] == 0
        health = client.get(f"{BASE}/health", headers=admin).json()
        assert health["provider"]["problem"]
        assert health["provider"]["configured"] is False


def test_heartbeat_staleness_is_reported_in_seconds(tmp_path: Any) -> None:
    settings = _settings(tmp_path, "stale.db", operations_scheduler_heartbeat_stale_seconds=60)
    app = create_app(settings)
    with TestClient(app) as client:
        admin = _login(client, EMAILS["admin"])
        with Session(app.state.db_manager.engine) as session:
            old = datetime.now(UTC) - timedelta(minutes=30)
            session.add(
                SchedulerHeartbeat(
                    worker_id="old-tick",
                    provider="manual",
                    status="succeeded",
                    started_at=old,
                    finished_at=old + timedelta(seconds=2),
                    duration_ms=2000,
                )
            )
            session.commit()
        health = client.get(f"{BASE}/health", headers=admin).json()
        assert health["heartbeat"]["has_ever_run"] is True
        assert health["heartbeat"]["is_fresh"] is False
        assert health["heartbeat"]["age_seconds"] >= 1790
        assert health["heartbeat"]["stale_after_seconds"] == 60
        assert any("does not run itself" in line for line in health["guidance"])


def test_tick_reports_locked_scope_without_running_a_second_cycle(env: dict[str, Any]) -> None:
    created = _create(env, key=f"locked-{uuid.uuid4().hex[:6]}", interval_minutes=60)
    now = datetime.now(UTC)
    lock_key = f"{schedule_service.SCHEDULER_LOCK_PREFIX}:all"
    with env["session_factory"]() as session:
        assert (
            operational_cycle.acquire_lock(
                session,
                lock_key=lock_key,
                owner="another-tick",
                now=now,
                ttl_seconds=600,
            )
            is True
        )
    try:
        summary = _tick(env, now=now)
        assert summary["status"] == "skipped_locked"
        assert summary["exit_code"] == 3
        assert summary["executions_claimed"] == 0
        assert _executions(env, created["id"]) == []
    finally:
        with env["session_factory"]() as session:
            operational_cycle.release_lock(
                session, lock_key=lock_key, owner="another-tick", now=datetime.now(UTC)
            )

    # Once the lock is released the window is still available: a skipped tick loses nothing.
    summary = _tick(env, now=datetime.now(UTC))
    assert summary["executions_claimed"] == 1


def test_dry_run_claims_nothing_but_reports_the_windows(env: dict[str, Any]) -> None:
    created = _create(env, key=f"dry-{uuid.uuid4().hex[:6]}", interval_minutes=60)
    summary = _tick(env, now=datetime.now(UTC), dry_run=True)
    assert summary["dry_run"] is True
    assert summary["executions_claimed"] == 0
    assert any(entry["schedule_id"] == created["id"] for entry in summary["executions"])
    assert all(entry["claimed"] is False for entry in summary["executions"])
    assert _executions(env, created["id"]) == []
    # A dry run must not create an execution, but it may not pretend the tick happened either: the
    # heartbeat records the mode so "a tick ran" is never confused with "windows ran".
    with Session(env["engine"]) as session:
        heartbeat = session.scalar(
            select(SchedulerHeartbeat).order_by(SchedulerHeartbeat.started_at.desc()).limit(1)
        )
    assert heartbeat is not None
    assert heartbeat.mode == "dry_run"
    assert heartbeat.executions_claimed == 0


def test_daily_timezone_schedule_claims_the_local_date_window(env: dict[str, Any]) -> None:
    created = _create(
        env,
        key=f"kabul-{uuid.uuid4().hex[:6]}",
        cadence="daily",
        timezone="Asia/Kabul",
        daily_at="06:00",
        interval_minutes=None,
        grace_seconds=0,
    )
    assert created["anchor_at"] is None
    # 2026-11-20 01:30 UTC is 06:00 in Kabul.
    now = datetime(2026, 11, 20, 2, 0, tzinfo=UTC)
    first = _tick(env, now=now)
    assert first["executions_claimed"] == 1
    row = _executions(env, created["id"])[0]
    assert row.window_key == "d:2026-11-20"
    assert row.window_start_at.replace(tzinfo=UTC) == datetime(2026, 11, 20, 1, 30, tzinfo=UTC)

    # A later tick on the same local day cannot run the same window again.
    second = _tick(env, now=now + timedelta(hours=6))
    assert second["executions_claimed"] == 0
    assert len(_executions(env, created["id"])) == 1


def test_a_disabled_schedule_never_runs(env: dict[str, Any]) -> None:
    created = _create(env, key=f"disabled-{uuid.uuid4().hex[:6]}", enabled=False)
    summary = _tick(env, now=datetime.now(UTC))
    assert summary["schedules_evaluated"] == 0
    assert summary["executions_claimed"] == 0
    assert _executions(env, created["id"]) == []
    health = _health(env)
    entry = next(item for item in health["schedules"] if item["id"] == created["id"])
    assert entry["state"] == "disabled"
    assert entry["enabled"] is False
    assert entry["last_execution"] is None


def test_executions_endpoint_filters_and_scopes(env: dict[str, Any]) -> None:
    created = _create(env, key=f"listing-{uuid.uuid4().hex[:6]}", interval_minutes=60)
    _tick(env, now=datetime.now(UTC))

    admin = env["headers"]("admin")
    listed = env["client"].get(f"{BASE}/executions?limit=5", headers=admin)
    assert listed.status_code == 200
    items = listed.json()["items"]
    assert 1 <= len(items) <= 5
    assert items[0]["schedule_id"] == created["id"]
    assert items[0]["status"] == scheduling.STATUS_SUCCEEDED

    by_schedule = env["client"].get(
        f"{BASE}/executions?schedule_id={created['id']}", headers=admin
    ).json()["items"]
    assert [item["schedule_id"] for item in by_schedule] == [created["id"]]
    by_status = env["client"].get(
        f"{BASE}/executions?status=succeeded", headers=admin
    ).json()["items"]
    assert by_status and all(item["status"] == "succeeded" for item in by_status)

    invalid = env["client"].get(f"{BASE}/executions?status=exploded", headers=admin)
    assert invalid.status_code == 422
    assert invalid.json()["error_code"] == "OPERATIONS_SCHEDULE_INVALID"

    other = env["client"].get(f"{BASE}/executions?limit=100", headers=env["headers"]("other_admin"))
    assert other.status_code == 200
    assert other.json()["items"] == []
    # Asking for another tenant's schedule by id is a 404, not an empty list.
    cross = env["client"].get(
        f"{BASE}/executions?schedule_id={created['id']}", headers=env["headers"]("other_admin")
    )
    assert cross.status_code == 404


def test_events_endpoint_is_append_only_evidence(env: dict[str, Any]) -> None:
    created = _create(env, key=f"evidence-{uuid.uuid4().hex[:6]}", interval_minutes=60)
    _tick(env, now=datetime.now(UTC))
    response = env["client"].get(f"{BASE}/events?limit=50", headers=env["headers"]("admin"))
    assert response.status_code == 200
    items = response.json()["items"]
    assert items
    assert {item["event_type"] for item in items} >= {
        "schedule_created",
        "execution_completed",
    }
    assert all(item["created_at"] for item in items)
    assert all(item["schedule_id"] == created["id"] for item in items)
    assert env["client"].get(f"{BASE}/events?limit=0", headers=env["headers"]("admin")).status_code == 422


def test_schedule_payload_exposes_missed_windows_and_next_attempt(env: dict[str, Any]) -> None:
    created = _create(
        env,
        key=f"surface-{uuid.uuid4().hex[:6]}",
        interval_minutes=60,
        max_catchup_hours=6,
        catch_up_policy="skip",
    )
    now = datetime.now(UTC)
    _tick(env, now=now + timedelta(hours=2, minutes=30))
    detail = env["client"].get(
        f"{BASE}/schedules/{created['id']}", headers=env["headers"]("admin")
    ).json()
    assert detail["missed_windows"] >= 1
    assert detail["oldest_missed_window_at"] is not None
    assert detail["last_execution"]["status"] == scheduling.STATUS_SUCCEEDED
    assert len(detail["executions"]) == 1
    assert detail["events"]


# ══════════════════════════════════════════════════════════════════════════════
# The run-once CLI (the supported invocation)
# ══════════════════════════════════════════════════════════════════════════════
def test_the_worker_cli_refuses_to_start_without_once(capsys: pytest.CaptureFixture[str]) -> None:
    from app.workers import scheduler

    assert scheduler.run_cli([]) == scheduler.EXIT_MISUSE == 2
    captured = capsys.readouterr()
    assert "run-once by design" in captured.err
    assert "--once" in captured.err
    # Nothing was claimed, so nothing could have run: the refusal happens before any database work.
    assert captured.out == ""


def test_the_worker_cli_runs_one_bounded_tick_and_reports_json(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import json

    from app.workers import scheduler

    created = _create(env, key=f"cli-{uuid.uuid4().hex[:6]}", interval_minutes=60)
    monkeypatch.setattr("app.config.get_settings", lambda: env["settings"])
    assert scheduler.run_cli(["--once", "--json"]) == scheduler.EXIT_OK == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "succeeded"
    assert payload["executions_claimed"] == 1
    assert payload["scheduler_installed_by_platform"] is False
    assert payload["ordering"] == ["sla_evaluation", "notification_delivery"]
    assert payload["executions"][0]["schedule_id"] == created["id"]
    assert len(_executions(env, created["id"])) == 1


def test_the_worker_cli_dry_run_claims_nothing(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import json

    from app.workers import scheduler

    created = _create(env, key=f"clidry-{uuid.uuid4().hex[:6]}", interval_minutes=60)
    monkeypatch.setattr("app.config.get_settings", lambda: env["settings"])
    assert scheduler.run_cli(["--once", "--dry-run", "--json"]) == scheduler.EXIT_OK == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["dry_run"] is True
    assert payload["executions_claimed"] == 0
    assert _executions(env, created["id"]) == []


# ══════════════════════════════════════════════════════════════════════════════
# Reliability corrections: lease timing, recovery fencing, dry-run honesty,
# transport forwarding
# ══════════════════════════════════════════════════════════════════════════════

LEASE_FLOOR_SECONDS = 120  # the scheduler's own floor (``max(120, settings…)``)


def _virtual_tick(env: dict[str, Any], *, clock: list[datetime], **kwargs: Any) -> dict[str, Any]:
    """A tick whose clock the test advances — so "a slow cycle" is deterministic, not a sleep."""

    def now_fn() -> datetime:
        return clock[0]

    kwargs.setdefault("transport", InMemoryEmailTransport())
    return schedule_service.run_tick(
        env["session_factory"], env["settings"], now_fn=now_fn, **kwargs
    )


def _succeeded_cycle(*_args: Any, **_: Any) -> dict[str, Any]:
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


def test_windows_claimed_just_in_time_never_let_their_lease_expire_in_the_batch(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Regression: leases used to start at *claim* time, for a whole batch, before any cycle ran.

    Two schedules are due in one tick and the first cycle takes longer than the whole lease. Under the old
    behaviour the second window was claimed at t=0 with a 120 s lease and only started at t=130 s, so it was
    recoverable (and recoverable *by another tick*) while it was still waiting. With just-in-time claiming
    the second window is claimed after the first finishes, so its lease is fresh and nothing can recover it.
    """
    monkeypatch.setattr(schedule_service.operational_cycle, "run_cycle", _succeeded_cycle)
    first = _create(env, key=f"lease-a-{uuid.uuid4().hex[:6]}", interval_minutes=60)
    second = _create(env, key=f"lease-b-{uuid.uuid4().hex[:6]}", interval_minutes=60)

    clock = [datetime.now(UTC)]
    observed: list[dict[str, Any]] = []

    def slow_cycle(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        # What *another* tick's recovery pass would see right now: the windows still queued must not be
        # recoverable, because they are not claimed yet.
        with env["session_factory"]() as session:
            observed.append(
                {
                    "at": clock[0],
                    "stale_candidates": schedule_service.stale_candidates(
                        session, now=clock[0], organisation_id=None
                    ),
                }
            )
        clock[0] = clock[0] + timedelta(seconds=LEASE_FLOOR_SECONDS + 10)
        return _succeeded_cycle()

    monkeypatch.setattr(schedule_service.operational_cycle, "run_cycle", slow_cycle)
    summary = _virtual_tick(env, clock=clock, max_windows=5)

    assert summary["status"] == "succeeded", summary
    assert summary["executions_claimed"] == 2
    assert summary["executions_completed"] == 2
    # No window was recoverable while it waited behind the first cycle.
    assert [entry["stale_candidates"] for entry in observed] == [[], []]
    assert summary["stale_recovered"] == 0

    rows = sorted(
        _executions(env, first["id"]) + _executions(env, second["id"]),
        key=lambda row: row.started_at.replace(tzinfo=UTC),
    )
    assert len(rows) == 2
    assert [row.status for row in rows] == [
        scheduling.STATUS_SUCCEEDED,
        scheduling.STATUS_SUCCEEDED,
    ]
    assert [row.attempt_count for row in rows] == [1, 1]
    # Both completed, so both leases are cleared: nothing is left looking live after a finished cycle.
    assert [row.lease_expires_at for row in rows] == [None, None]
    for row in rows:
        assert row.finished_at.replace(tzinfo=UTC) >= row.started_at.replace(tzinfo=UTC)
    # The second window started only after the first cycle had consumed its time: claims are sequential and
    # just-in-time, which is the property the old batch-claim broke.
    first_row, second_row = rows
    assert second_row.started_at.replace(tzinfo=UTC) - first_row.started_at.replace(
        tzinfo=UTC
    ) >= timedelta(seconds=LEASE_FLOOR_SECONDS)


def test_a_running_cycle_renews_its_lease_and_is_never_recovered_past_the_original_lease(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A window that is *executing* keeps extending its lease, so no tick may abandon it mid-cycle.

    The renewal interval is shortened for the test and the cycle is held open for longer than the original
    lease. If the keeper did not run, the row would be recoverable at `claim + lease + 1s` while its worker
    is still working — the exact false abandonment this correction removes.
    """
    created = _create(env, key=f"renew-{uuid.uuid4().hex[:6]}", interval_minutes=60, max_attempts=2)
    monkeypatch.setattr(schedule_service, "_lease_renewal_seconds", lambda _lease: 1)

    claim_time = [datetime.now(UTC)]
    observed: list[dict[str, Any]] = []

    def slow_cycle(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        # A tick trying to recover 1 second past the ORIGINAL claim lease must find nothing: the keeper has
        # renewed the lease for as long as the cycle runs.
        beyond_original_lease = claim_time[0] + timedelta(
            seconds=LEASE_FLOOR_SECONDS + 1, milliseconds=500
        )
        with env["session_factory"]() as session:
            observed.append(
                {
                    "candidates": schedule_service.stale_candidates(
                        session, now=beyond_original_lease, organisation_id=None
                    )
                }
            )
        time.sleep(2.5)
        return _succeeded_cycle()

    monkeypatch.setattr(schedule_service.operational_cycle, "run_cycle", slow_cycle)
    summary = _tick(env, now=claim_time[0])

    assert summary["status"] == "succeeded", summary
    assert summary["stale_recovered"] == 0
    # Nothing was recoverable past the original lease, because the lease kept moving forward.
    assert [entry["candidates"] for entry in observed] == [[]]
    assert summary["executions"][0]["lease_renewals_lost"] == 0

    row = _executions(env, created["id"])[0]
    assert row.status == scheduling.STATUS_SUCCEEDED
    assert row.attempt_count == 1
    assert row.lease_expires_at is None  # cleared on completion: nothing looks live afterwards


def test_the_lease_keeper_stops_and_reports_loss_when_ownership_is_taken_away(
    env: dict[str, Any]
) -> None:
    """Renewal is owner-fenced: losing the row stops the keeper instead of fighting over it."""
    created = _create(env, key=f"keeper-{uuid.uuid4().hex[:6]}", interval_minutes=60)
    now = datetime.now(UTC)
    with Session(env["engine"]) as session:
        session.add(
            ScheduleExecution(
                organisation_id=env["org_id"],
                schedule_id=created["id"],
                schedule_version=created["version"],
                window_key="i:20260101T0000Z",
                window_start_at=now - timedelta(minutes=5),
                scheduled_for=now - timedelta(minutes=5),
                trigger=scheduling.TRIGGER_SCHEDULED,
                status=scheduling.STATUS_RUNNING,
                attempt_count=1,
                max_attempts=3,
                lease_owner="keeper-owner",
                lease_expires_at=now + timedelta(seconds=30),
                started_at=now,
            )
        )
        session.commit()
    execution_id = _executions(env, created["id"])[0].id

    stop = threading.Event()
    lost: list[str] = []
    keeper = threading.Thread(
        target=schedule_service._lease_keeper,
        kwargs={
            "session_factory": env["session_factory"],
            "execution_id": execution_id,
            "owner": "keeper-owner",
            "lease_seconds": 600,
            "interval_seconds": 1,
            "stop": stop,
            "lost": lost,
            "now_fn": lambda: now + timedelta(seconds=120),
        },
        daemon=True,
    )
    keeper.start()
    try:
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            row = _executions(env, created["id"])[0]
            if row.lease_expires_at is not None and row.lease_expires_at.replace(
                tzinfo=UTC
            ) > now + timedelta(seconds=30):
                break
            time.sleep(0.1)
        else:  # pragma: no cover - only on a pathological environment
            raise AssertionError("the lease keeper never renewed the lease")
        assert lost == []
    finally:
        stop.set()
        keeper.join(timeout=10)

    # Take the row away from that owner; the next renewal must fail and be reported, not retried for ever.
    with Session(env["engine"]) as session:
        row = session.get(ScheduleExecution, execution_id)
        assert row is not None
        row.lease_owner = "new-owner"
        session.commit()
    assert (
        schedule_service._renew_lease(
            env["session_factory"],
            execution_id=execution_id,
            owner="keeper-owner",
            now=now + timedelta(seconds=130),
            lease_seconds=600,
        )
        is False
    )
    assert _executions(env, created["id"])[0].lease_owner == "new-owner"


def test_lease_renewal_is_owner_fenced(env: dict[str, Any]) -> None:
    """A renewal can only extend a lease its own owner still holds — it cannot steal a window."""
    created = _create(env, key=f"fence-{uuid.uuid4().hex[:6]}", interval_minutes=60)
    now = datetime.now(UTC)
    with Session(env["engine"]) as session:
        session.add(
            ScheduleExecution(
                organisation_id=env["org_id"],
                schedule_id=created["id"],
                schedule_version=created["version"],
                window_key="i:20260101T0000Z",
                window_start_at=now - timedelta(hours=1),
                scheduled_for=now - timedelta(hours=1),
                trigger=scheduling.TRIGGER_SCHEDULED,
                status=scheduling.STATUS_RUNNING,
                attempt_count=1,
                max_attempts=3,
                lease_owner="someone-else",
                lease_expires_at=now + timedelta(minutes=5),
                started_at=now - timedelta(minutes=1),
            )
        )
        session.commit()

    assert (
        schedule_service._renew_lease(
            env["session_factory"],
            execution_id=_executions(env, created["id"])[0].id,
            owner="not-the-owner",
            now=now,
            lease_seconds=600,
        )
        is False
    )
    assert (
        schedule_service._renew_lease(
            env["session_factory"],
            execution_id=_executions(env, created["id"])[0].id,
            owner="someone-else",
            now=now,
            lease_seconds=600,
        )
        is True
    )
    row = _executions(env, created["id"])[0]
    assert row.lease_owner == "someone-else"
    assert row.lease_expires_at.replace(tzinfo=UTC) >= now + timedelta(minutes=9)


def test_recovery_transition_is_conditional_against_a_finishing_worker(
    env: dict[str, Any]
) -> None:
    """The race that matters: a worker finishes between the candidate scan and the transition.

    The candidate list is a *hint*. The transition re-checks the row's state and expiry in SQL, so a window
    that finished in the meantime is left alone and no `execution_abandoned` event is invented for it.
    """
    created = _create(env, key=f"race-finish-{uuid.uuid4().hex[:6]}", interval_minutes=60)
    now = datetime.now(UTC)
    with Session(env["engine"]) as session:
        session.add(
            ScheduleExecution(
                organisation_id=env["org_id"],
                schedule_id=created["id"],
                schedule_version=created["version"],
                window_key="i:20260101T0000Z",
                window_start_at=now - timedelta(hours=1),
                scheduled_for=now - timedelta(hours=1),
                trigger=scheduling.TRIGGER_SCHEDULED,
                status=scheduling.STATUS_RUNNING,
                attempt_count=1,
                max_attempts=3,
                lease_owner="slow-worker",
                lease_expires_at=now - timedelta(minutes=1),
                started_at=now - timedelta(minutes=30),
            )
        )
        session.commit()
    execution_id = _executions(env, created["id"])[0].id

    # 1. The recovery pass lists it as a candidate (its lease really has expired).
    with env["session_factory"]() as session:
        candidates = schedule_service.stale_candidates(session, now=now, organisation_id=None)
    assert execution_id in candidates

    # 2. Before the transition runs, its worker finishes successfully (and clears its lease).
    with env["session_factory"]() as session:
        row = session.get(ScheduleExecution, execution_id)
        assert row is not None
        row.status = scheduling.STATUS_SUCCEEDED
        row.lease_expires_at = None
        row.finished_at = now
        session.commit()

    # 3. The transition matches nothing, reports nothing, and invents no abandonment evidence.
    with env["session_factory"]() as session:
        assert schedule_service.recover_execution(session, execution_id=execution_id, now=now) is None
        session.commit()
    row = _executions(env, created["id"])[0]
    assert row.status == scheduling.STATUS_SUCCEEDED
    assert row.error_class == ""
    assert (
        _count(
            env,
            OperationsScheduleEvent,
            OperationsScheduleEvent.execution_id == execution_id,
            OperationsScheduleEvent.event_type == "execution_abandoned",
        )
        == 0
    )

    # A full tick also leaves it alone: a succeeded window is never recovered or re-run.
    summary = _tick(env, now=now + timedelta(minutes=1))
    assert summary["stale_recovered"] == 0
    assert _executions(env, created["id"])[0].status == scheduling.STATUS_SUCCEEDED


def test_concurrent_recovery_yields_one_transition_and_one_abandonment_event(
    env: dict[str, Any]
) -> None:
    """Two invocations recovering the same scope: exactly one transitions and writes the evidence."""
    created = _create(env, key=f"race-recover-{uuid.uuid4().hex[:6]}", interval_minutes=60)
    now = datetime.now(UTC)
    with Session(env["engine"]) as session:
        session.add(
            ScheduleExecution(
                organisation_id=env["org_id"],
                schedule_id=created["id"],
                schedule_version=created["version"],
                window_key="i:20260101T0000Z",
                window_start_at=now - timedelta(hours=1),
                scheduled_for=now - timedelta(hours=1),
                trigger=scheduling.TRIGGER_SCHEDULED,
                status=scheduling.STATUS_RUNNING,
                attempt_count=1,
                max_attempts=3,
                lease_owner="dead-worker",
                lease_expires_at=now - timedelta(minutes=2),
                started_at=now - timedelta(minutes=30),
            )
        )
        session.commit()
    execution_id = _executions(env, created["id"])[0].id

    recovered: list[list[dict[str, Any]]] = []
    errors: list[BaseException] = []
    barrier = threading.Barrier(2)

    def recover() -> None:
        try:
            barrier.wait(timeout=30)
            with env["session_factory"]() as session:
                recovered.append(
                    schedule_service._recover_stale_executions(
                        session, now=now, organisation_id=None
                    )
                )
        except BaseException as exc:  # pragma: no cover - surfaced by the assertion below
            errors.append(exc)

    # SQLite serialises writers, so this proves the *conditional* transition rather than row-level
    # locking; the PostgreSQL 16 suite proves the same statement under real concurrency.
    threads = [threading.Thread(target=recover) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=120)

    assert not errors, errors
    total = [item for batch in recovered for item in batch]
    assert len(total) == 1
    assert total[0]["execution_id"] == execution_id
    assert total[0]["attempt_count"] == 1
    row = _executions(env, created["id"])[0]
    assert row.status == scheduling.STATUS_ABANDONED
    assert row.error_class == "worker_abandoned"
    assert (
        _count(
            env,
            OperationsScheduleEvent,
            OperationsScheduleEvent.execution_id == execution_id,
            OperationsScheduleEvent.event_type == "execution_abandoned",
        )
        == 1
    )


def test_recovery_runs_inside_the_scope_lock(env: dict[str, Any]) -> None:
    """A tick that cannot take the lock recovers nothing: the holder owns the scope's recovery."""
    created = _create(env, key=f"lock-recover-{uuid.uuid4().hex[:6]}", interval_minutes=60)
    now = datetime.now(UTC)
    with Session(env["engine"]) as session:
        session.add(
            ScheduleExecution(
                organisation_id=env["org_id"],
                schedule_id=created["id"],
                schedule_version=created["version"],
                window_key="i:20260101T0000Z",
                window_start_at=now - timedelta(hours=1),
                scheduled_for=now - timedelta(hours=1),
                trigger=scheduling.TRIGGER_SCHEDULED,
                status=scheduling.STATUS_RUNNING,
                attempt_count=1,
                max_attempts=3,
                lease_owner="dead-worker",
                lease_expires_at=now - timedelta(minutes=2),
                started_at=now - timedelta(minutes=30),
            )
        )
        session.commit()

    lock_key = f"{schedule_service.SCHEDULER_LOCK_PREFIX}:all"
    with env["session_factory"]() as session:
        assert (
            operational_cycle.acquire_lock(
                session, lock_key=lock_key, owner="holder-tick", now=now, ttl_seconds=600
            )
            is True
        )
    try:
        summary = _tick(env, now=now)
        assert summary["status"] == "skipped_locked"
        assert summary["stale_recovered"] == 0
        assert summary["recovered_executions"] == []
        assert _executions(env, created["id"])[0].status == scheduling.STATUS_RUNNING
        assert (
            _count(
                env,
                OperationsScheduleEvent,
                OperationsScheduleEvent.event_type == "execution_abandoned",
            )
            == 0
        )
    finally:
        with env["session_factory"]() as session:
            operational_cycle.release_lock(
                session, lock_key=lock_key, owner="holder-tick", now=datetime.now(UTC)
            )

    # The next tick holds the lock, so it performs the recovery itself — and, because the abandoned window
    # still has attempts left, it is requeued and retried by that same tick (never a second row).
    execution_id = _executions(env, created["id"])[0].id
    summary = _tick(env, now=now + timedelta(minutes=1))
    assert summary["stale_recovered"] == 1
    assert [item["execution_id"] for item in summary["recovered_executions"]] == [execution_id]
    assert (
        _count(
            env,
            OperationsScheduleEvent,
            OperationsScheduleEvent.execution_id == execution_id,
            OperationsScheduleEvent.event_type == "execution_abandoned",
        )
        == 1
    )
    rows = _executions(env, created["id"])
    assert len(rows) == 1
    assert rows[0].attempt_count == 2
    assert rows[0].status == scheduling.STATUS_SUCCEEDED


def test_a_dry_run_never_establishes_worker_health(env: dict[str, Any]) -> None:
    """A successful dry run is invocation evidence, never health evidence."""
    created = _create(env, key=f"dryhealth-{uuid.uuid4().hex[:6]}", interval_minutes=60)
    summary = _tick(env, now=datetime.now(UTC), dry_run=True)
    assert summary["status"] == "succeeded"
    assert summary["executions_claimed"] == 0
    assert _executions(env, created["id"]) == []

    health = _health(env)
    assert health["heartbeat"]["has_ever_run"] is True  # the command really was invoked
    assert health["heartbeat"]["mode"] == "dry_run"
    assert health["heartbeat"]["is_dry_run"] is True
    assert health["heartbeat"]["last"]["is_dry_run"] is True
    # …and that is not health: nothing was claimed, executed or proven.
    assert health["heartbeat"]["verified"] is False
    assert health["heartbeat"]["is_fresh"] is False
    assert health["provider"]["verified"] is False
    assert health["heartbeat"]["has_operational_tick"] is False
    assert health["heartbeat"]["last_operational_tick"] is None
    assert health["executions_last_24h"]["succeeded"] == 0
    assert any("dry run" in line for line in health["guidance"])

    # A real tick is what establishes health, and the payload distinguishes the two invocations.
    real = _tick(env, now=datetime.now(UTC))
    assert real["executions_claimed"] == 1
    after = _health(env)
    assert after["heartbeat"]["mode"] == "once"
    assert after["heartbeat"]["is_dry_run"] is False
    assert after["heartbeat"]["verified"] is True
    assert after["heartbeat"]["is_fresh"] is True
    assert after["provider"]["verified"] is True
    assert after["heartbeat"]["has_operational_tick"] is True
    assert after["heartbeat"]["last_operational_tick"]["mode"] == "once"
    assert after["heartbeat"]["last_operational_tick"]["status"] == "succeeded"
    assert not any("dry run" in line for line in after["guidance"])


def test_a_dry_run_after_a_real_tick_neither_verifies_nor_un_verifies(
    env: dict[str, Any]
) -> None:
    created = _create(env, key=f"dryafter-{uuid.uuid4().hex[:6]}", interval_minutes=60)
    _tick(env, now=datetime.now(UTC))
    assert _executions(env, created["id"])[0].status == scheduling.STATUS_SUCCEEDED
    verified_after_tick = _health(env)["heartbeat"]["verified"]
    assert verified_after_tick is True

    _tick(env, now=datetime.now(UTC) + timedelta(seconds=30), dry_run=True)
    health = _health(env)
    # The newest invocation is a dry run, and is reported as such…
    assert health["heartbeat"]["mode"] == "dry_run"
    assert health["heartbeat"]["is_dry_run"] is True
    # …while health still reflects the real tick that actually established it.
    assert health["heartbeat"]["verified"] is True
    assert health["heartbeat"]["last_operational_tick"]["mode"] == "once"
    assert health["heartbeat"]["age_seconds"] is not None


def test_the_supplied_transport_reaches_the_notification_worker(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Regression: `_execute_cycle` accepted a transport and silently dropped it."""
    from app.security.permissions import emit_org_notification

    monkeypatch.setattr(schedule_service.operational_cycle, "run_cycle", schedule_service.operational_cycle.run_cycle)
    created = _create(env, key=f"transport-{uuid.uuid4().hex[:6]}", interval_minutes=60)

    # Reviewers receive email once they opt in; the delivery row then waits for a cycle to send it.
    enabled = env["client"].put(
        "/api/v1/notifications/preferences",
        headers=env["headers"]("reviewer"),
        json={"email_enabled": True},
    )
    assert enabled.status_code == 200, enabled.text
    with Session(env["engine"]) as session:
        recipient_id = session.scalar(select(User.id).where(User.email == EMAILS["reviewer"]))
        emit_org_notification(
            session,
            organisation_id=env["org_id"],
            recipient_user_id=recipient_id,
            kind="workflow_stage_assigned",
            title="Workflow stage: Translation",
            body="'Treaty Review' is now at 'Translation'.",
            link_path="/workflows/instances/abc",
        )
        session.commit()

    transport = InMemoryEmailTransport()
    captured: list[Any] = []
    from app.services import notification_worker as worker_module

    real_run_once = worker_module.run_once

    def capturing_run_once(*args: Any, **kwargs: Any) -> Any:
        captured.append(kwargs.get("transport"))
        return real_run_once(*args, **kwargs)

    monkeypatch.setattr(worker_module, "run_once", capturing_run_once)
    summary = _tick(env, now=datetime.now(UTC), transport=transport)

    assert summary["status"] == "succeeded", summary
    # The exact object handed to the tick is what the notification worker received…
    assert captured == [transport]
    # …and it is the one that actually sent the queued email (no transport was created behind our back).
    assert [message.to_address for message in transport.sent] == [EMAILS["reviewer"]]
    execution = _executions(env, created["id"])[0]
    assert execution.delivery_status == "succeeded"
    assert execution.delivery_summary_json["delivered"] == 1


# ── Follow-up review: tick-lock renewal, dry-run non-mutation and global-vs-tenant exclusion ────


def _settings_with(env: dict[str, Any], **overrides: Any) -> Any:
    return env["settings"].model_copy(update=overrides)


def _advance_clock_until_renewed(
    env: dict[str, Any],
    lock_key: str,
    *,
    clock: list[datetime],
    ttl_seconds: int,
    step_seconds: int,
    steps: int,
    timeout_seconds: float = 20.0,
) -> None:
    """Advance the virtual clock in steps the keeper can keep up with, proving renewal at each step.

    Each step is smaller than the TTL (as real time is), and the test waits until the lock row's deadline is a
    *full TTL ahead of the new now* — which only happens if the keeper renewed at that new time. A single jump
    past the TTL would be an expired lease, which is now (correctly) not renewable at all.
    """
    assert step_seconds < ttl_seconds
    for _ in range(steps):
        clock[0] = clock[0] + timedelta(seconds=step_seconds)
        target = clock[0] + timedelta(seconds=ttl_seconds - 1)
        renewed = False
        deadline_at = time.monotonic() + timeout_seconds
        while time.monotonic() < deadline_at:
            with env["session_factory"]() as session:
                row = session.get(OperationalJobLock, lock_key)
                assert row is not None, "the tick must still hold its scope lock"
                if ensure_utc(row.expires_at) >= target:
                    renewed = True
                    break
            time.sleep(0.02)
        assert renewed, "the tick lock was not renewed as the clock advanced"


def test_a_tick_that_outlives_its_lock_ttl_keeps_its_scope(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A long tick keeps the scope lock by renewing it; a concurrent tick cannot enter.

    Deterministic, not timing-dependent: the fake cycle advances the virtual clock in steps the keeper can
    keep up with (each smaller than the TTL, as real elapsed time is), waiting at every step until the lock
    row's deadline has actually been extended. After 120 s of virtual time on a 30 s lock a second
    invocation arrives; at that moment the *original* deadline is provably long past, so only a renewed lease
    can refuse it.
    """
    created = _create(env, key=f"renew-{uuid.uuid4().hex[:6]}", interval_minutes=60)
    lock_key = schedule_service._lock_key(env["org_id"])
    t0 = datetime.now(UTC)
    clock = [t0]
    ttl = 30
    original_deadline = t0 + timedelta(seconds=ttl)
    challenger: list[dict[str, Any]] = []

    def slow_cycle(*_: Any, **__: Any) -> dict[str, Any]:
        _advance_clock_until_renewed(
            env, lock_key, clock=clock, ttl_seconds=ttl, step_seconds=10, steps=12
        )
        # A second invocation arrives while this tick is still working, 120 s into a 30 s lock.
        challenger.append(_virtual_tick(env, clock=clock))
        return _succeeded_cycle()

    monkeypatch.setattr(schedule_service.operational_cycle, "run_cycle", slow_cycle)
    monkeypatch.setattr(schedule_service, "_tick_lock_renewal_seconds", lambda _ttl: 0.02)

    summary = schedule_service.run_tick(
        env["session_factory"],
        _settings_with(env, operations_scheduler_lock_seconds=ttl),
        now_fn=lambda: clock[0],
        transport=InMemoryEmailTransport(),
    )

    assert summary["status"] == "succeeded"
    assert summary["lock_ttl_seconds"] == ttl
    assert summary["tick_lock_renewals"] >= 1
    assert summary["tick_lock_lost"] == []
    assert summary["lock_released"] is True
    assert summary["executions_claimed"] == 1

    # The concurrent invocation was refused — and it was refused *because* the lease was renewed.
    assert len(challenger) == 1
    assert challenger[0]["status"] == "skipped_locked"
    assert challenger[0]["exit_code"] == 3
    assert challenger[0]["executions_claimed"] == 0
    assert _count(env, ScheduleExecution, ScheduleExecution.schedule_id == created["id"]) == 1

    # Counterfactual, for the record: at t+120 s the *original* deadline is in the past, so an unrenewed
    # lock would have been acquirable. This is the door the keeper closes.
    assert original_deadline <= clock[0]

    # After the tick released, the next invocation may run normally.
    later = _virtual_tick(env, clock=[clock[0]])
    assert later["status"] in {"succeeded", "skipped_locked"}  # nothing due; never a second row
    assert later["executions_claimed"] == 0


def test_an_expired_scope_lease_can_never_be_renewed_by_its_owner(
    env: dict[str, Any]
) -> None:
    """Requirement: expiry ends ownership, even when the ``owner`` column still matches.

    No challenger takes the row here. The lease simply runs out while its owner is paused, and the owner then
    tries to renew the lock it still nominally holds. It must be refused, and the expired row must not be
    extended by a single second — otherwise a frozen process could resurrect a dead lease.
    """
    lock_key = schedule_service._lock_key(env["org_id"])
    t0 = datetime.now(UTC)
    ttl = 60
    with env["session_factory"]() as session:
        assert operational_cycle.acquire_lock(
            session, lock_key=lock_key, owner="paused-owner", now=t0, ttl_seconds=ttl
        ) is True
    with env["session_factory"]() as session:
        row = session.get(OperationalJobLock, lock_key)
        assert row is not None
        deadline = ensure_utc(row.expires_at)
    assert deadline == t0 + timedelta(seconds=ttl)

    def assert_untouched() -> None:
        with env["session_factory"]() as session:
            row = session.get(OperationalJobLock, lock_key)
            assert row is not None
            assert ensure_utc(row.expires_at) == deadline  # not extended, not resurrected
            assert row.owner == "paused-owner"  # untouched: a refused renewal is not a takeover
            assert row.released_at is None

    # 1. One second past the lease: refused.
    after_expiry = deadline + timedelta(seconds=1)
    with env["session_factory"]() as session:
        assert (
            operational_cycle.renew_lock(
                session, lock_key=lock_key, owner="paused-owner", now=after_expiry, ttl_seconds=ttl
            )
            is False
        )
    assert_untouched()
    with env["session_factory"]() as session:
        assert (
            operational_cycle.lock_status(session, lock_key=lock_key, now=after_expiry)["held"] is False
        )

    # 2. Waiting does not help: no challenger has ever touched the row, and the lease stays dead.
    for minutes in (1, 60, 24 * 60):
        with env["session_factory"]() as session:
            assert (
                operational_cycle.renew_lock(
                    session,
                    lock_key=lock_key,
                    owner="paused-owner",
                    now=deadline + timedelta(minutes=minutes),
                    ttl_seconds=ttl,
                )
                is False
            )
        assert_untouched()

    # 3. Exactly at the deadline the lease has already expired (renewal needs ``expires_at > now``).
    with env["session_factory"]() as session:
        assert (
            operational_cycle.renew_lock(
                session, lock_key=lock_key, owner="paused-owner", now=deadline, ttl_seconds=ttl
            )
            is False
        )
    assert_untouched()

    # 4. Because the stale owner never extended it, the scope is genuinely free for the next invocation.
    with env["session_factory"]() as session:
        assert operational_cycle.acquire_lock(
            session, lock_key=lock_key, owner="next-owner", now=after_expiry, ttl_seconds=ttl
        ) is True
    with env["session_factory"]() as session:
        row = session.get(OperationalJobLock, lock_key)
        assert row is not None and row.owner == "next-owner"

    # 5. The boundary is a real boundary: one second *before* the deadline, renewal still succeeds.
    other_key = schedule_service._lock_key("boundary-tenant")
    with env["session_factory"]() as session:
        assert operational_cycle.acquire_lock(
            session, lock_key=other_key, owner="live-owner", now=t0, ttl_seconds=ttl
        ) is True
        assert (
            operational_cycle.renew_lock(
                session,
                lock_key=other_key,
                owner="live-owner",
                now=deadline - timedelta(seconds=1),
                ttl_seconds=ttl,
            )
            is True
        )
    with env["session_factory"]() as session:
        row = session.get(OperationalJobLock, other_key)
        assert row is not None
        assert ensure_utc(row.expires_at) == deadline - timedelta(seconds=1) + timedelta(seconds=ttl)


def test_scope_locks_reports_an_expired_lease_as_a_lost_scope(
    env: dict[str, Any]
) -> None:
    """``_ScopeLocks`` propagates the refusal: an expired key is lost, not silently re-held."""
    lock_key = schedule_service._lock_key(env["org_id"])
    t0 = datetime.now(UTC)
    locks = schedule_service._ScopeLocks(
        env["session_factory"], owner="paused-tick", ttl_seconds=60, now_fn=lambda: t0
    )
    assert locks.acquire(lock_key, now=t0) is True
    # Inside the lease: renewed, and the deadline moves a full TTL ahead of the renewal time.
    assert locks.renew_all(now=t0 + timedelta(seconds=30)) == []
    assert locks.renewals == 1
    extended_deadline = t0 + timedelta(seconds=90)

    # Past that (renewed) deadline: refused, and the refusal is reported as a lost scope.
    assert locks.renew_all(now=extended_deadline + timedelta(seconds=1)) == [lock_key]
    assert locks.lost == [lock_key]
    assert locks.any_lost() is True
    assert locks.scope_lost(env["org_id"]) is True
    # A lost key is not re-acquired by the same instance, and its row is left for the next owner.
    assert locks.acquire(lock_key, now=extended_deadline + timedelta(seconds=2)) is False
    assert locks.release_all(now=extended_deadline + timedelta(seconds=3)) == []
    with env["session_factory"]() as session:
        row = session.get(OperationalJobLock, lock_key)
        assert row is not None
        assert row.released_at is None
        assert ensure_utc(row.expires_at) == extended_deadline


def test_a_tick_that_resumes_after_its_scope_lease_expires_stops_claiming(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Requirement: a tick whose scope lease expired mid-run reports ``scope_lock_lost`` and claims no more.

    The keeper is made inert (a one-hour interval) so no renewal can happen while the virtual clock jumps past
    the 30 s TTL: this is exactly "the process was frozen for longer than its lease". The first planned
    window still finishes — its execution lease is separate and still valid — but the second window must be
    left untouched, and the tick must not report a clean run.
    """
    first = _create(env, key=f"resume-a-{uuid.uuid4().hex[:6]}", interval_minutes=60)
    second = _create(env, key=f"resume-b-{uuid.uuid4().hex[:6]}", interval_minutes=60)
    lock_key = schedule_service._lock_key(env["org_id"])
    t0 = datetime.now(UTC)
    clock = [t0]

    def frozen_then_resumed(*_: Any, **__: Any) -> dict[str, Any]:
        # 10 minutes pass on a 30 s lease with no renewal: the lock is long dead, nobody took it.
        clock[0] = t0 + timedelta(minutes=10)
        return _succeeded_cycle()

    monkeypatch.setattr(schedule_service.operational_cycle, "run_cycle", frozen_then_resumed)
    monkeypatch.setattr(schedule_service, "_tick_lock_renewal_seconds", lambda _ttl: 3600)

    summary = schedule_service.run_tick(
        env["session_factory"],
        _settings_with(env, operations_scheduler_lock_seconds=30),
        now_fn=lambda: clock[0],
        transport=InMemoryEmailTransport(),
    )

    assert summary["status"] == "failed"
    assert summary["error_class"] == "scope_lock_lost"
    assert summary["scope_lost"] is True
    # A global tick held the gate *and* this organisation's key; both leases expired, so both are lost.
    assert sorted(summary["tick_lock_lost"]) == sorted(
        [schedule_service._lock_key(None), lock_key]
    )
    # Renewals are counted per key: the gate and the organisation key were both renewed once (before the
    # first claim, while the lease was still live) and never again once it had expired.
    assert summary["tick_lock_renewals"] == 2
    # The first window ran (it was claimed under a live lease); the second was never touched.
    assert summary["executions_claimed"] == 1
    assert summary["executions_completed"] == 1
    assert _count(env, ScheduleExecution, ScheduleExecution.schedule_id == first["id"]) == 1
    assert _count(env, ScheduleExecution, ScheduleExecution.schedule_id == second["id"]) == 0
    # The dead leases were neither extended nor released: the next owner acquires them normally.
    assert summary["scopes_released"] == []
    for expired_key in (lock_key, schedule_service._lock_key(None)):
        with env["session_factory"]() as session:
            row = session.get(OperationalJobLock, expired_key)
            assert row is not None
            assert row.owner == summary["worker_id"]
            assert row.released_at is None
            assert ensure_utc(row.expires_at) == t0 + timedelta(seconds=30)
    assert summary["lock_released"] is False

    later = _virtual_tick(env, clock=[clock[0]])
    assert later["lock_acquired"] is True  # the expired lease was genuinely free again
    assert later["executions_claimed"] == 1  # the untouched window is picked up


def test_a_tick_never_releases_or_renews_a_lock_a_later_owner_took(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Owner fencing: once the lease expires and someone else takes it, the old owner is a spectator."""
    lock_key = schedule_service._lock_key(env["org_id"])
    t0 = datetime.now(UTC)
    monkeypatch.setattr(
        schedule_service,
        "_tick_lock_renewal_seconds",
        lambda _ttl: schedule_service.TICK_LOCK_RENEW_MIN_SECONDS,
    )

    locks = schedule_service._ScopeLocks(
        env["session_factory"], owner="first-owner", ttl_seconds=60, now_fn=lambda: t0
    )
    assert locks.acquire(lock_key, now=t0) is True

    # The first owner's lease expires and a later tick takes the scope.
    takeover = t0 + timedelta(seconds=61)
    with env["session_factory"]() as session:
        assert (
            operational_cycle.acquire_lock(
                session, lock_key=lock_key, owner="later-owner", now=takeover, ttl_seconds=600
            )
            is True
        )
    with env["session_factory"]() as session:
        row = session.get(OperationalJobLock, lock_key)
        assert row is not None
        later_deadline = ensure_utc(row.expires_at)

    # The stale owner can neither renew nor release it, and reports the loss instead of guessing.
    assert locks.renew_all(now=takeover + timedelta(seconds=1)) == [lock_key]
    assert locks.lost == [lock_key]
    assert locks.release_all(now=takeover + timedelta(seconds=2)) == []
    with env["session_factory"]() as session:
        row = session.get(OperationalJobLock, lock_key)
        assert row is not None
        assert row.owner == "later-owner"
        assert row.released_at is None
        assert ensure_utc(row.expires_at) == later_deadline


def test_a_tick_that_loses_its_lock_mid_run_stops_claiming(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Losing the scope is reported as a failed tick, and no further window is claimed under it."""
    first = _create(env, key=f"lost-a-{uuid.uuid4().hex[:6]}", interval_minutes=60)
    second = _create(env, key=f"lost-b-{uuid.uuid4().hex[:6]}", interval_minutes=60)
    lock_key = schedule_service._lock_key(env["org_id"])
    t0 = datetime.now(UTC)
    clock = [t0]

    def cycle_then_steal(*_: Any, **__: Any) -> dict[str, Any]:
        # A later owner takes the scope while this tick is executing its first window.
        with env["session_factory"]() as session:
            session.execute(
                update(OperationalJobLock)
                .where(OperationalJobLock.lock_key == lock_key)
                .values(owner="usurper", expires_at=t0 + timedelta(hours=1), released_at=None)
            )
            session.commit()
        return _succeeded_cycle()

    monkeypatch.setattr(schedule_service.operational_cycle, "run_cycle", cycle_then_steal)

    summary = schedule_service.run_tick(
        env["session_factory"],
        env["settings"],
        organisation_id=env["org_id"],
        now_fn=lambda: clock[0],
        transport=InMemoryEmailTransport(),
    )

    assert summary["status"] == "failed"
    assert summary["error_class"] == "scope_lock_lost"
    assert summary["scope_lost"] is True
    # The window it had already claimed did run; the one behind it was never touched.
    assert summary["executions_claimed"] == 1
    assert _count(env, ScheduleExecution, ScheduleExecution.schedule_id == second["id"]) == 0
    assert summary["tick_lock_lost"] == [lock_key]
    # Owner-fenced: it no longer owns the key, so it must not release the usurper's row.
    assert summary["lock_released"] is False
    assert summary["scopes_released"] == []
    with env["session_factory"]() as session:
        row = session.get(OperationalJobLock, lock_key)
        assert row is not None
        assert row.owner == "usurper"
        assert row.released_at is None
    # The first window's own outcome is not erased by the loss.
    assert _count(env, ScheduleExecution, ScheduleExecution.schedule_id == first["id"]) == 1


def test_a_dry_run_leaves_an_expired_execution_completely_untouched(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A dry run is read-only: no recovery, no requeue, no event, no claim, no cycle."""
    created = _create(env, key=f"dry-run-stale-{uuid.uuid4().hex[:6]}", interval_minutes=60)
    now = datetime.now(UTC)
    lease_deadline = now - timedelta(seconds=90)
    with env["session_factory"]() as session:
        stale = ScheduleExecution(
            organisation_id=env["org_id"],
            schedule_id=created["id"],
            schedule_version=created["version"],
            window_key="i:20260101T0000Z",
            window_start_at=now - timedelta(hours=2),
            scheduled_for=now - timedelta(hours=2),
            trigger=scheduling.TRIGGER_SCHEDULED,
            status=scheduling.STATUS_RUNNING,
            attempt_count=1,
            max_attempts=3,
            lease_owner="dead-dry-run-worker",
            lease_expires_at=lease_deadline,
            started_at=now - timedelta(minutes=30),
            error_class="",
        )
        session.add(stale)
        session.commit()
        stale_id = stale.id

    calls: list[str] = []

    def forbidden(*_: Any, **__: Any) -> dict[str, Any]:
        calls.append("cycle")
        raise AssertionError("a dry run must never execute the operational cycle")

    monkeypatch.setattr(schedule_service.operational_cycle, "run_cycle", forbidden)

    def snapshot() -> dict[str, Any]:
        with env["session_factory"]() as session:
            row = session.get(ScheduleExecution, stale_id)
            assert row is not None
            return {
                "status": row.status,
                "lease_owner": row.lease_owner,
                "lease_expires_at": ensure_utc(row.lease_expires_at),
                "attempt_count": row.attempt_count,
                "max_attempts": row.max_attempts,
                "next_attempt_at": row.next_attempt_at,
                "finished_at": row.finished_at,
                "error_class": row.error_class,
                "updated_at": ensure_utc(row.updated_at) if row.updated_at else None,
                "events": _count(
                    env, OperationsScheduleEvent,
                    OperationsScheduleEvent.execution_id == stale_id,
                ),
            }

    before = snapshot()
    assert before["status"] == scheduling.STATUS_RUNNING
    assert before["events"] == 0

    summary = _tick(env, now=now, dry_run=True)

    assert summary["dry_run"] is True
    assert summary["status"] == "succeeded"
    assert summary["stale_recovered"] == 0
    assert summary["recovered_executions"] == []
    assert summary["executions_claimed"] == 0
    assert calls == []
    assert snapshot() == before

    # The heartbeat is the one row a dry run writes, and it says exactly what it is.
    with Session(env["engine"]) as session:
        heartbeat = session.get(SchedulerHeartbeat, summary["heartbeat_id"])
    assert heartbeat is not None
    assert heartbeat.mode == "dry_run"
    assert heartbeat.status == "succeeded"
    assert heartbeat.executions_claimed == 0
    assert heartbeat.stale_recovered == 0

    # The very next real tick does recover it — proof the dry run did not, rather than could not.
    monkeypatch.setattr(schedule_service.operational_cycle, "run_cycle", _succeeded_cycle)
    real = _tick(env, now=now + timedelta(seconds=5))
    assert real["stale_recovered"] == 1
    assert [item["execution_id"] for item in real["recovered_executions"]] == [stale_id]


def test_a_dry_run_still_takes_the_gate_and_says_so(env: dict[str, Any]) -> None:
    """A dry run does hold the gate while it plans, so it *can* exclude a concurrent global tick."""
    now = datetime.now(UTC)
    gate = schedule_service._lock_key(None)
    with env["session_factory"]() as session:
        assert (
            operational_cycle.acquire_lock(
                session, lock_key=gate, owner="real-tick", now=now, ttl_seconds=600
            )
            is True
        )
    try:
        summary = _tick(env, now=now, dry_run=True)
        assert summary["status"] == "skipped_locked"
        assert summary["lock_acquired"] is False
        assert summary["executions"] == []
        with Session(env["engine"]) as session:
            heartbeat = session.get(SchedulerHeartbeat, summary["heartbeat_id"])
        assert heartbeat is not None and heartbeat.mode == "dry_run"
        assert heartbeat.status == "skipped_locked"
    finally:
        with env["session_factory"]() as session:
            operational_cycle.release_lock(
                session, lock_key=gate, owner="real-tick", now=datetime.now(UTC)
            )


def test_a_global_tick_defers_a_scope_a_tenant_tick_holds(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Global-vs-tenant exclusion: the global tick never touches an organisation it cannot lock."""
    created = _create(env, key=f"scope-global-{uuid.uuid4().hex[:6]}", interval_minutes=60)
    now = datetime.now(UTC)
    # A genuinely stale execution in that organisation: a global tick that ignored the tenant's lock would
    # recover it. Exclusion therefore also protects recovery, not just claiming.
    with env["session_factory"]() as session:
        session.add(
            ScheduleExecution(
                organisation_id=env["org_id"],
                schedule_id=created["id"],
                schedule_version=created["version"],
                window_key="i:20251231T0000Z",
                window_start_at=now - timedelta(hours=3),
                scheduled_for=now - timedelta(hours=3),
                trigger=scheduling.TRIGGER_SCHEDULED,
                status=scheduling.STATUS_RUNNING,
                attempt_count=1,
                max_attempts=3,
                lease_owner="dead-global-worker",
                lease_expires_at=now - timedelta(minutes=5),
                started_at=now - timedelta(hours=1),
            )
        )
        session.commit()

    monkeypatch.setattr(schedule_service.operational_cycle, "run_cycle", _succeeded_cycle)
    tenant_key = schedule_service._lock_key(env["org_id"])
    with env["session_factory"]() as session:
        assert (
            operational_cycle.acquire_lock(
                session, lock_key=tenant_key, owner="tenant-tick", now=now, ttl_seconds=600
            )
            is True
        )
    try:
        summary = _tick(env, now=now)  # global invocation: no organisation_id
        assert summary["scopes_deferred"] == [env["org_id"]]
        assert summary["stale_recovered"] == 0
        assert summary["executions_claimed"] == 0
        assert _executions(env, created["id"])[-1].status == scheduling.STATUS_RUNNING
        assert _count(
            env, OperationsScheduleEvent,
            OperationsScheduleEvent.event_type == "execution_abandoned",
        ) == 0
    finally:
        with env["session_factory"]() as session:
            operational_cycle.release_lock(
                session, lock_key=tenant_key, owner="tenant-tick", now=datetime.now(UTC)
            )

    # With the tenant's lock gone, the same global tick does recover and run that organisation.
    summary = _tick(env, now=now)
    assert summary["scopes_deferred"] == []
    assert summary["stale_recovered"] == 1
    assert summary["executions_claimed"] == 1


def test_a_global_tick_excludes_a_tenant_tick_only_for_the_scope_it_holds(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Tenant-vs-global, from the tenant's side, with the exact key layout the design uses.

    The gate alone does **not** block tenants — that is deliberate, so unrelated tenants never serialise.
    What excludes a tenant tick is the global tick holding *that organisation's* key, which it does for the
    whole time it works that organisation.
    """
    monkeypatch.setattr(schedule_service.operational_cycle, "run_cycle", _succeeded_cycle)
    created = _create(env, key=f"scope-order-{uuid.uuid4().hex[:6]}", interval_minutes=60)
    now = datetime.now(UTC)
    gate = schedule_service._lock_key(None)
    tenant_key = schedule_service._lock_key(env["org_id"])

    with env["session_factory"]() as session:
        assert operational_cycle.acquire_lock(
            session, lock_key=gate, owner="global-tick", now=now, ttl_seconds=600
        )
    try:
        # Gate only: the tenant tick is *not* blocked (and must not claim anything a global tick could
        # be planning differently — it simply runs its own scope).
        with_gate_only = _tick(env, now=now, organisation_id=env["org_id"])
        assert with_gate_only["status"] == "succeeded"
        assert with_gate_only["executions_claimed"] == 1
        with env["session_factory"]() as session:
            operational_cycle.release_lock(
                session, lock_key=tenant_key, owner=with_gate_only["worker_id"], now=now
            )

        # Gate + this organisation's key: exactly what a global tick holds while working this tenant.
        with env["session_factory"]() as session:
            assert operational_cycle.acquire_lock(
                session, lock_key=tenant_key, owner="global-tick", now=now, ttl_seconds=600
            )
        blocked = _tick(env, now=now + timedelta(seconds=1), organisation_id=env["org_id"])
        assert blocked["status"] == "skipped_locked"
        assert blocked["exit_code"] == 3
        assert blocked["executions_claimed"] == 0
        assert _count(env, ScheduleExecution, ScheduleExecution.schedule_id == created["id"]) == 1
    finally:
        with env["session_factory"]() as session:
            operational_cycle.release_lock(
                session, lock_key=gate, owner="global-tick", now=datetime.now(UTC)
            )
            operational_cycle.release_lock(
                session, lock_key=tenant_key, owner="global-tick", now=datetime.now(UTC)
            )


def test_one_busy_tenant_does_not_serialise_another_tenant(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The design claim behind the key layout: unrelated tenants never block each other."""
    monkeypatch.setattr(schedule_service.operational_cycle, "run_cycle", _succeeded_cycle)
    now = datetime.now(UTC)
    # A schedule in the *other* organisation, and our organisation's lock held the whole time.
    with env["session_factory"]() as session:
        session.add(
            OperationsSchedule(
                organisation_id=env["other_org_id"],
                schedule_key=f"other-{uuid.uuid4().hex[:6]}",
                name="Other tenant schedule",
                cadence="interval",
                timezone="UTC",
                interval_minutes=60,
                daily_at="06:00",
                weekdays="",
                anchor_at=now - timedelta(minutes=65),
                enabled=True,
                catch_up_policy="skip",
                grace_seconds=0,
                max_catchup_hours=24,
                max_attempts=3,
                retry_base_seconds=60,
                retry_max_seconds=300,
                version=1,
            )
        )
        session.commit()

    with env["session_factory"]() as session:
        assert (
            operational_cycle.acquire_lock(
                session,
                lock_key=schedule_service._lock_key(env["org_id"]),
                owner="busy-tenant",
                now=now,
                ttl_seconds=600,
            )
            is True
        )
    try:
        summary = _tick(env, now=now, organisation_id=env["other_org_id"])
        assert summary["status"] == "succeeded"
        assert summary["executions_claimed"] == 1
        assert summary["scopes_deferred"] == []
    finally:
        with env["session_factory"]() as session:
            operational_cycle.release_lock(
                session,
                lock_key=schedule_service._lock_key(env["org_id"]),
                owner="busy-tenant",
                now=datetime.now(UTC),
            )
