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
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from app.config import Settings
from app.db.models import (
    AuditEvent,
    OperationsSchedule,
    OperationsScheduleEvent,
    Organisation,
    ScheduleExecution,
    SchedulerHeartbeat,
    User,
)
from app.domain import scheduling
from app.main import create_app
from app.security.auth import hash_password
from app.services import notification_worker, operational_cycle, schedule_service, sla_worker
from app.services.email_transport import InMemoryEmailTransport
from fastapi.testclient import TestClient
from sqlalchemy import func, select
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
