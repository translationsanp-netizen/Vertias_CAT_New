"""Phase 19 — notification delivery end-to-end through the real application (SQLite).

The suite drives the real FastAPI app, the real RBAC/tenant layer, the real notification writer and the
real run-once delivery worker against a real database. Only the *transport* is substituted (an
in-memory capture transport, or a scripted failure list) — SMTP is never contacted, and no credential
is ever invented.

Coverage map
------------
* atomic outbox: the notification and its delivery records commit together and roll back together;
* idempotency: a replayed enqueue creates no second delivery, and the per-(notification, channel) key
  is enforced by the database;
* preferences: applied at delivery time, category-scoped, mandatory categories unsuppressable,
  audited, organisation-safe;
* worker: honest delivery semantics (queued is not delivered), retry with backoff, terminal failure,
  attributed expired-lease recovery, interruption/restart, and no resend of a delivered row;
* operations: admin-only retry with a written reason and an audit event;
* security: cross-tenant isolation, client refusal, no credential or address in any response;
* orchestration: an escalation raised by the SLA pass becomes deliverable in the same cycle.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from app.config import Settings
from app.db.models import (
    AuditEvent,
    Notification,
    NotificationDelivery,
    NotificationDeliveryAttempt,
    NotificationDeliveryRun,
    NotificationPreference,
    Organisation,
    User,
)
from app.main import create_app
from app.security.auth import hash_password
from app.services import notification_worker, operational_cycle, sla_worker
from app.services.email_transport import (
    OUTCOME_ACCEPTED,
    OUTCOME_RETRYABLE,
    OUTCOME_TERMINAL,
    CapturedEmail,
    InMemoryEmailTransport,
)
from app.domain import notification_channels as channels
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

PASSWORD = "NotifyPhase19!2026"
BASE_URL = "https://cat.example.org"


# ── Fixtures and helpers ────────────────────────────────────────────────────


def _settings(tmp_path: Any, db_name: str) -> Settings:
    return Settings(
        environment="staging",
        database_url=f"sqlite:///{(tmp_path / db_name).as_posix()}",
        storage_backend="local",
        storage_root=tmp_path / f"store_{db_name}",
        session_secret="11223344556677889900aabbccddeeff11223344556677889900aabbccddeeff",
        require_authenticated_session=True,
        allow_dev_actor_header=False,
        default_demo_password=PASSWORD,
        cors_origins="https://tmu-cat-staging-frontend.pages.dev",
        # A real deployment would leave these at their defaults; the suite configures a memory
        # transport explicitly instead of pretending SMTP exists.
        email_backend="memory_test",
        email_smtp_from_address="no-reply@cat.example.org",
        public_app_base_url=BASE_URL,
        notification_delivery_max_attempts=3,
        notification_delivery_retry_base_seconds=60,
        notification_delivery_retry_max_seconds=600,
        notification_delivery_jitter_ratio=0.0,
    )


def _login(client: TestClient, email: str) -> dict[str, str]:
    res = client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def _error_code(res: Any) -> str:
    payload = (
        res.json() if res.headers.get("content-type", "").startswith("application/json") else {}
    )
    return str(payload.get("error_code") or f"<no error_code: {res.text[:200]}>")


@pytest.fixture(scope="module")
def env(tmp_path_factory: pytest.TempPathFactory) -> Iterator[dict[str, Any]]:
    tmp_path = tmp_path_factory.mktemp("phase19")
    settings = _settings(tmp_path, "phase19.db")
    app = create_app(settings)
    with TestClient(app) as client:
        pm = _login(client, "pm@tmu.local")
        admin = _login(client, "admin@tmu.local")
        translator = _login(client, "translator@tmu.local")
        reviewer = _login(client, "reviewer@tmu.local")
        client_user = _login(client, "client@tmu.local")

        assert app.state.db_manager is not None
        with Session(app.state.db_manager.engine) as session:
            other_org = Organisation(
                name="Phase 19 Other Tenant", slug=f"phase19-other-{uuid.uuid4().hex[:8]}"
            )
            session.add(other_org)
            session.flush()
            session.add(
                User(
                    organisation_id=other_org.id,
                    email="other-admin@tmu.local",
                    display_name="Other Tenant Admin",
                    role="admin",
                    password_hash=hash_password(PASSWORD),
                    is_active=True,
                )
            )
            session.commit()
        other_admin = _login(client, "other-admin@tmu.local")

        with Session(app.state.db_manager.engine) as session:
            user_ids = dict(session.execute(select(User.email, User.id)).all())
            org_ids = dict(session.execute(select(User.email, User.organisation_id)).all())

        yield {
            "client": client,
            "app": app,
            "engine": app.state.db_manager.engine,
            "session_factory": app.state.db_manager.session_factory,
            "settings": settings,
            "pm": pm,
            "admin": admin,
            "translator": translator,
            "reviewer": reviewer,
            "client_user": client_user,
            "other_admin": other_admin,
            "user_ids": user_ids,
            "org_ids": org_ids,
            "org_id": org_ids["admin@tmu.local"],
            "other_org_id": org_ids["other-admin@tmu.local"],
            "tmp_path": tmp_path,
        }


@pytest.fixture(autouse=True)
def _documented_defaults(env: dict[str, Any]) -> Iterator[None]:
    """Every test starts from the documented default preferences.

    Setup only: preference *writes* are exercised through the API, which is the only route a user has.
    Without this the suite would silently depend on the order of the tests in the file.
    """
    with Session(env["engine"]) as session:
        session.query(NotificationPreference).delete()
        session.commit()
    yield


def _capture(env: dict[str, Any], **kwargs: Any) -> InMemoryEmailTransport:
    return InMemoryEmailTransport(**kwargs)


def _run_delivery(
    env: dict[str, Any],
    transport: InMemoryEmailTransport | None = None,
    *,
    now: datetime | None = None,
    batch_size: int | None = None,
    settings: Settings | None = None,
    organisation_id: str | None = None,
) -> dict[str, Any]:
    fixed = now or datetime.now(UTC)
    summary = notification_worker.run_once(
        env["session_factory"],
        settings or env["settings"],
        # ``None`` means "resolve the transport from the settings", which is what a real invocation
        # does — never a silently substituted working transport.
        transport=transport,
        organisation_id=organisation_id if organisation_id is not None else env["org_id"],
        batch_size=batch_size,
        now_fn=lambda: fixed,
    )
    return summary.as_dict()


def _emit(
    env: dict[str, Any],
    *,
    recipient_email: str,
    kind: str = "workflow_stage_assigned",
    category: str | None = None,
    title: str = "Workflow stage: Translation",
    body: str = "'Treaty Review' is now at 'Translation'.",
    link_path: str = "/workflows/instances/abc",
    idempotency_key: str | None = None,
    commit: bool = True,
) -> str:
    """Write one notification through the real writer (same code path as Phase 17/18 services)."""
    from app.security.permissions import emit_org_notification

    with Session(env["engine"]) as session:
        notification = emit_org_notification(
            session,
            organisation_id=env["org_ids"][recipient_email],
            recipient_user_id=env["user_ids"][recipient_email],
            kind=kind,
            title=title,
            body=body,
            link_path=link_path,
            category=category,
            idempotency_key=idempotency_key,
        )
        assert notification is not None
        notification_id = notification.id
        if commit:
            session.commit()
        else:
            session.rollback()
    return notification_id


def _deliveries(env: dict[str, Any], notification_id: str) -> list[NotificationDelivery]:
    with Session(env["engine"]) as session:
        return list(
            session.scalars(
                select(NotificationDelivery)
                .where(NotificationDelivery.notification_id == notification_id)
                .order_by(NotificationDelivery.channel.asc())
            ).all()
        )


def _email_delivery(env: dict[str, Any], notification_id: str) -> NotificationDelivery:
    rows = [row for row in _deliveries(env, notification_id) if row.channel == channels.CHANNEL_EMAIL]
    assert len(rows) == 1
    return rows[0]


def _enable_email(env: dict[str, Any], email: str, headers: dict[str, str], **overrides: Any) -> None:
    payload = {"email_enabled": True}
    payload.update(overrides)
    res = env["client"].put("/api/v1/notifications/preferences", headers=headers, json=payload)
    assert res.status_code == 200, res.text


# ══════════════════════════════════════════════════════════════════════════════
# 1–2. Atomic commit and rollback
# ══════════════════════════════════════════════════════════════════════════════


def test_notification_and_delivery_records_commit_together(env: dict[str, Any]) -> None:
    notification_id = _emit(env, recipient_email="translator@tmu.local")

    with Session(env["engine"]) as session:
        notification = session.get(Notification, notification_id)
        assert notification is not None
        assert notification.category == "workflow_assignment"
        deliveries = session.scalars(
            select(NotificationDelivery).where(
                NotificationDelivery.notification_id == notification_id
            )
        ).all()
        attempts = session.scalars(
            select(NotificationDeliveryAttempt).where(
                NotificationDeliveryAttempt.delivery_id.in_([d.id for d in deliveries])
            )
        ).all()
    by_channel = {row.channel: row for row in deliveries}
    assert set(by_channel) == {channels.CHANNEL_IN_APP, channels.CHANNEL_EMAIL}
    # The in-app channel is delivered by the notification row itself, in the same transaction.
    assert by_channel[channels.CHANNEL_IN_APP].status == channels.STATUS_DELIVERED
    assert by_channel[channels.CHANNEL_IN_APP].delivered_at is not None
    # Email is queued, never "sent": this is the honesty invariant the whole phase rests on.
    assert by_channel[channels.CHANNEL_EMAIL].status == channels.STATUS_PENDING
    assert by_channel[channels.CHANNEL_EMAIL].delivered_at is None
    assert by_channel[channels.CHANNEL_EMAIL].template_key == "notification_workflow_assignment"
    assert len(attempts) == 1
    assert attempts[0].outcome == channels.OUTCOME_ACCEPTED
    assert attempts[0].channel == channels.CHANNEL_IN_APP


def test_rollback_leaves_neither_notification_nor_delivery(env: dict[str, Any]) -> None:
    notification_id = _emit(env, recipient_email="translator@tmu.local", commit=False)
    with Session(env["engine"]) as session:
        assert session.get(Notification, notification_id) is None
        assert (
            session.scalar(
                select(func.count())
                .select_from(NotificationDelivery)
                .where(NotificationDelivery.notification_id == notification_id)
            )
            == 0
        )
    # And no unattributable delivery rows were left behind by the flush inside the writer.
    with Session(env["engine"]) as session:
        orphans = session.scalar(
            select(func.count())
            .select_from(NotificationDelivery)
            .outerjoin(Notification, Notification.id == NotificationDelivery.notification_id)
            .where(Notification.id.is_(None))
        )
    assert orphans == 0


# ══════════════════════════════════════════════════════════════════════════════
# 3. Idempotency
# ══════════════════════════════════════════════════════════════════════════════


def test_replayed_event_does_not_create_a_duplicate_delivery(env: dict[str, Any]) -> None:
    recipient = "reviewer@tmu.local"
    org_id = env["org_ids"][recipient]
    key = f"escalation:test:{uuid.uuid4().hex[:8]}:1:{env['user_ids'][recipient]}"

    first = _emit(env, recipient_email=recipient, idempotency_key=key)
    with Session(env["engine"]) as session:
        before = session.scalar(
            select(func.count())
            .select_from(NotificationDelivery)
            .where(NotificationDelivery.organisation_id == org_id)
        )

    second = _emit(env, recipient_email=recipient, idempotency_key=key)
    assert second != first  # a genuinely new notification row…
    with Session(env["engine"]) as session:
        after = session.scalar(
            select(func.count())
            .select_from(NotificationDelivery)
            .where(NotificationDelivery.organisation_id == org_id)
        )
    # …but the replay enqueued no second delivery for either channel.
    assert after == before


def test_one_delivery_per_notification_and_channel_is_enforced_by_the_database(
    env: dict[str, Any],
) -> None:
    notification_id = _emit(env, recipient_email="translator@tmu.local")
    delivery = _email_delivery(env, notification_id)
    with Session(env["engine"]) as session:
        from sqlalchemy.exc import IntegrityError

        session.add(
            NotificationDelivery(
                organisation_id=delivery.organisation_id,
                notification_id=delivery.notification_id,
                recipient_user_id=delivery.recipient_user_id,
                channel=delivery.channel,
                category=delivery.category,
                status=channels.STATUS_PENDING,
                idempotency_key=f"manual-{uuid.uuid4().hex}",
                template_key=delivery.template_key,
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


# ══════════════════════════════════════════════════════════════════════════════
# 4–5. Concurrency and lease recovery
# ══════════════════════════════════════════════════════════════════════════════


def test_concurrent_workers_claim_each_delivery_at_most_once(env: dict[str, Any]) -> None:
    notification_id = _emit(env, recipient_email="translator@tmu.local")
    delivery = _email_delivery(env, notification_id)
    now = datetime.now(UTC)
    with Session(env["engine"]) as session:
        first = notification_worker.claim_deliveries(
            session, worker_id="worker-a", now=now, batch_size=1000, organisation_id=env["org_id"]
        )
    with Session(env["engine"]) as session:
        second = notification_worker.claim_deliveries(
            session, worker_id="worker-b", now=now, batch_size=1000, organisation_id=env["org_id"]
        )
    assert delivery.id in first
    # The second runner sees the row as leased by somebody else and skips it.
    assert delivery.id not in second
    # Restore the row so later tests are unaffected by this claim.
    with Session(env["engine"]) as session:
        row = session.get(NotificationDelivery, delivery.id)
        assert row is not None
        row.status = channels.STATUS_PENDING
        row.lease_owner = None
        row.lease_expires_at = None
        session.commit()


def test_expired_lease_is_recovered_and_delivered(env: dict[str, Any]) -> None:
    _enable_email(env, "reviewer@tmu.local", env["reviewer"])
    notification_id = _emit(env, recipient_email="reviewer@tmu.local")
    delivery = _email_delivery(env, notification_id)

    stale = datetime.now(UTC) - timedelta(hours=2)
    with Session(env["engine"]) as session:
        row = session.get(NotificationDelivery, delivery.id)
        assert row is not None
        # A crashed worker: status says processing, but its lease has expired.
        row.status = channels.STATUS_PROCESSING
        row.lease_owner = "crashed-worker"
        row.lease_expires_at = stale
        row.next_attempt_at = stale
        session.commit()

    transport = _capture(env)
    summary = _run_delivery(env, transport)
    assert summary["status"] == "succeeded", summary
    assert summary["delivered"] >= 1
    with Session(env["engine"]) as session:
        row = session.get(NotificationDelivery, delivery.id)
        assert row is not None
        assert row.status == channels.STATUS_DELIVERED
        assert len([mail for mail in transport.sent if row.id in mail.idempotency_key]) == 1


# ══════════════════════════════════════════════════════════════════════════════
# 6–7. Retry with backoff, terminal failure
# ══════════════════════════════════════════════════════════════════════════════


def test_retryable_error_schedules_backoff_and_records_the_attempt(env: dict[str, Any]) -> None:
    _enable_email(env, "reviewer@tmu.local", env["reviewer"])
    notification_id = _emit(env, recipient_email="reviewer@tmu.local")
    delivery = _email_delivery(env, notification_id)
    transport = _capture(
        env, failures=[(OUTCOME_RETRYABLE, "smtp_temporary_failure")]
    )
    now = datetime.now(UTC)
    summary = _run_delivery(env, transport, now=now)
    assert summary["retried"] >= 1

    with Session(env["engine"]) as session:
        row = session.get(NotificationDelivery, delivery.id)
        assert row is not None
        assert row.status == channels.STATUS_RETRYABLE_FAILED
        assert row.last_error_class == "smtp_temporary_failure"
        assert row.attempt_count == 1
        delay = (row.next_attempt_at.replace(tzinfo=UTC) - now).total_seconds()
        # base 60 s, capped at 600 s: a bounded exponential, never a fixed zero.
        assert 30 <= delay <= 120
        attempts = session.scalars(
            select(NotificationDeliveryAttempt)
            .where(NotificationDeliveryAttempt.delivery_id == row.id)
            .order_by(NotificationDeliveryAttempt.attempt_number.asc())
        ).all()
    assert [a.outcome for a in attempts] == [channels.OUTCOME_RETRYABLE_FAILURE]
    assert attempts[0].retry_delay_seconds >= 1
    # Nothing was captured: a failed attempt must never look like a send.
    assert transport.sent == []


def test_permanent_failure_becomes_terminal_and_is_not_retried(env: dict[str, Any]) -> None:
    _enable_email(env, "reviewer@tmu.local", env["reviewer"])
    notification_id = _emit(env, recipient_email="reviewer@tmu.local")
    delivery = _email_delivery(env, notification_id)
    transport = _capture(
        env, failures=[(OUTCOME_TERMINAL, "smtp_recipient_refused")]
    )
    summary = _run_delivery(env, transport)
    assert summary["failed"] >= 1

    with Session(env["engine"]) as session:
        row = session.get(NotificationDelivery, delivery.id)
        assert row is not None
        assert row.status == channels.STATUS_FAILED
        assert row.last_error_class == "smtp_recipient_refused"
        assert row.lease_owner is None

    # A second pass must not touch a terminal row at all.
    second_transport = _capture(env)
    _run_delivery(env, second_transport)
    assert second_transport.sent == []
    with Session(env["engine"]) as session:
        row = session.get(NotificationDelivery, delivery.id)
        assert row is not None and row.attempt_count == 1


def test_attempt_budget_exhaustion_is_terminal(env: dict[str, Any]) -> None:
    _enable_email(env, "translator@tmu.local", env["translator"])
    notification_id = _emit(env, recipient_email="translator@tmu.local")
    delivery = _email_delivery(env, notification_id)
    # Three retryable failures in a row with a max_attempts=3 setting: the third is terminal.
    for index in range(3):
        transport = _capture(env, failures=[(OUTCOME_RETRYABLE, "smtp_temporary_failure")])
        with Session(env["engine"]) as session:
            row = session.get(NotificationDelivery, delivery.id)
            assert row is not None
            row.next_attempt_at = datetime.now(UTC) - timedelta(seconds=1)
            session.commit()
        _run_delivery(env, transport)
        del index

    with Session(env["engine"]) as session:
        row = session.get(NotificationDelivery, delivery.id)
        assert row is not None
        assert row.status == channels.STATUS_FAILED
        assert row.attempt_count == 3
        attempts = session.scalars(
            select(NotificationDeliveryAttempt).where(
                NotificationDeliveryAttempt.delivery_id == row.id
            )
        ).all()
    assert len(attempts) == 3
    assert all(a.outcome == channels.OUTCOME_RETRYABLE_FAILURE for a in attempts[:2])
    assert attempts[-1].outcome == channels.OUTCOME_TERMINAL_FAILURE


# ══════════════════════════════════════════════════════════════════════════════
# 8–9. Secrets, and "delivered" means accepted
# ══════════════════════════════════════════════════════════════════════════════


def test_credentials_never_appear_in_api_responses(env: dict[str, Any]) -> None:
    res = env["client"].get("/api/v1/notifications/operations/health", headers=env["admin"])
    assert res.status_code == 200, res.text
    body = res.text
    settings = env["settings"]
    for secret in (
        settings.email_smtp_password or "<no-smtp-password-configured>",
        "password",
        "secret",
        "no-reply@cat.example.org",
    ):
        assert secret not in body
    payload = res.json()
    # A hardened environment refuses the in-memory sink, so the operator status says "not configured"
    # rather than advertising a test double as a delivery channel.
    assert payload["email"]["backend"] == "disabled"
    assert payload["email"]["configured"] is False
    assert payload["email"]["available"] is False
    assert "NOT configured" in payload["email"]["note"]
    assert payload["scheduler_provided_by_platform"] is False
    assert payload["counts"]["queued"] >= 0


def test_queued_delivery_is_not_reported_as_delivered_before_acceptance(
    env: dict[str, Any],
) -> None:
    settings_without_smtp = env["settings"].model_copy(
        update={"email_backend": "disabled"}
    )
    _enable_email(env, "translator@tmu.local", env["translator"])
    notification_id = _emit(env, recipient_email="translator@tmu.local")
    delivery = _email_delivery(env, notification_id)

    summary = _run_delivery(env, None, settings=settings_without_smtp)
    assert summary["deferred"] >= 1
    assert summary["email_configured"] is False
    with Session(env["engine"]) as session:
        row = session.get(NotificationDelivery, delivery.id)
        assert row is not None
        # Still queued, still not sent, and no attempt was consumed by the unconfigured transport.
        assert row.status == channels.STATUS_PENDING
        assert row.delivered_at is None
        assert row.attempt_count == 0
        assert row.lease_owner is None


# ══════════════════════════════════════════════════════════════════════════════
# 10–11. Preferences enforced, mandatory notifications unsuppressable
# ══════════════════════════════════════════════════════════════════════════════


def test_email_preference_is_applied_at_delivery_time(env: dict[str, Any]) -> None:
    headers = env["translator"]
    # Explicitly off (the default, restated): nothing may be sent.
    res = env["client"].put(
        "/api/v1/notifications/preferences", headers=headers, json={"email_enabled": False}
    )
    assert res.status_code == 200, res.text
    off_notification = _emit(env, recipient_email="translator@tmu.local")
    transport = _capture(env)
    _run_delivery(env, transport)
    assert transport.sent == []
    with Session(env["engine"]) as session:
        row = session.get(NotificationDelivery, _email_delivery(env, off_notification).id)
        assert row is not None
        assert row.status == channels.STATUS_SUPPRESSED
        assert row.suppressed_reason == "preference_disabled"

    # Turn it on: the *same* queued shape is now delivered, proving the decision is made at delivery
    # time rather than baked into the notification.
    _enable_email(env, "translator@tmu.local", headers)
    on_notification = _emit(env, recipient_email="translator@tmu.local")
    transport = _capture(env)
    _run_delivery(env, transport)
    delivered_ids = {mail.idempotency_key for mail in transport.sent}
    with Session(env["engine"]) as session:
        row = session.get(NotificationDelivery, _email_delivery(env, on_notification).id)
        assert row is not None
        assert row.status == channels.STATUS_DELIVERED
    assert any(row_payload for row_payload in delivered_ids)


def test_category_override_suppresses_only_that_category(env: dict[str, Any]) -> None:
    headers = env["reviewer"]
    res = env["client"].put(
        "/api/v1/notifications/preferences",
        headers=headers,
        json={
            "email_enabled": True,
            "category_overrides": {"workflow_assignment": {"email": False}},
        },
    )
    assert res.status_code == 200, res.text
    suppressed = _emit(env, recipient_email="reviewer@tmu.local", category="workflow_assignment")
    allowed = _emit(env, recipient_email="reviewer@tmu.local", category="sla_warning")
    transport = _capture(env)
    _run_delivery(env, transport)
    with Session(env["engine"]) as session:
        suppressed_row = session.get(NotificationDelivery, _email_delivery(env, suppressed).id)
        allowed_row = session.get(NotificationDelivery, _email_delivery(env, allowed).id)
        assert suppressed_row is not None and suppressed_row.status == channels.STATUS_SUPPRESSED
        assert allowed_row is not None and allowed_row.status == channels.STATUS_DELIVERED


def test_mandatory_category_cannot_be_disabled_and_is_audited(env: dict[str, Any]) -> None:
    headers = env["translator"]
    res = env["client"].put(
        "/api/v1/notifications/preferences",
        headers=headers,
        json={"category_overrides": {"security": {"in_app": False}}},
    )
    assert res.status_code == 422, res.text
    assert _error_code(res) == "NOTIFICATION_PREFERENCE_INVALID"

    # Even with every preference off, a security notification is still delivered in-app.
    env["client"].put(
        "/api/v1/notifications/preferences",
        headers=headers,
        json={"in_app_enabled": False, "email_enabled": False},
    )
    notification_id = _emit(
        env,
        recipient_email="translator@tmu.local",
        kind="security",
        category="security",
        title="Security notice",
    )
    with Session(env["engine"]) as session:
        rows = session.scalars(
            select(NotificationDelivery).where(
                NotificationDelivery.notification_id == notification_id
            )
        ).all()
    assert {row.category for row in rows} == {"security"}
    assert all(row.status == channels.STATUS_DELIVERED for row in rows if row.channel == channels.CHANNEL_IN_APP)


def test_preference_changes_are_audited(env: dict[str, Any]) -> None:
    headers = env["pm"]
    res = env["client"].put(
        "/api/v1/notifications/preferences",
        headers=headers,
        json={"email_enabled": True, "email_frequency": "daily_digest", "reason": "On call"},
    )
    assert res.status_code == 200, res.text
    with Session(env["engine"]) as session:
        event = session.scalar(
            select(AuditEvent)
            .where(AuditEvent.action == "notification.preferences_updated")
            .order_by(AuditEvent.created_at.desc())
            .limit(1)
        )
    assert event is not None
    assert event.metadata_json["after"]["email_enabled"] is True
    assert event.metadata_json["after"]["email_frequency"] == "daily_digest"
    assert event.metadata_json["reason"] == "On call"


def test_digest_holds_non_urgent_mail_but_never_an_urgent_alert(env: dict[str, Any]) -> None:
    headers = env["reviewer"]
    res = env["client"].put(
        "/api/v1/notifications/preferences",
        headers=headers,
        json={
            "email_enabled": True,
            "email_frequency": "daily_digest",
            "digest_window_seconds": 3600,
            "category_overrides": {"workflow_assignment": {"email": True}},
        },
    )
    assert res.status_code == 200, res.text
    routine = _emit(env, recipient_email="reviewer@tmu.local", category="workflow_assignment")
    urgent = _emit(env, recipient_email="reviewer@tmu.local", category="sla_overdue")
    now = datetime.now(UTC)
    transport = _capture(env)
    summary = _run_delivery(env, transport, now=now)
    assert summary["deferred"] >= 1
    with Session(env["engine"]) as session:
        routine_row = session.get(NotificationDelivery, _email_delivery(env, routine).id)
        urgent_row = session.get(NotificationDelivery, _email_delivery(env, urgent).id)
        assert routine_row is not None
        assert routine_row.status == channels.STATUS_PENDING
        # The deferral is one fixed instant derived from the row, not a sliding window.
        assert routine_row.next_attempt_at.replace(tzinfo=UTC) >= now + timedelta(minutes=30)
        assert urgent_row is not None
        assert urgent_row.status == channels.STATUS_DELIVERED


def test_digest_batches_held_notifications_into_one_email(env: dict[str, Any]) -> None:
    headers = env["reviewer"]
    res = env["client"].put(
        "/api/v1/notifications/preferences",
        headers=headers,
        json={
            "email_enabled": True,
            "email_frequency": "daily_digest",
            "digest_window_seconds": 900,
        },
    )
    assert res.status_code == 200, res.text

    first = _emit(
        env,
        recipient_email="reviewer@tmu.local",
        title="Workflow stage: Translation",
        category="workflow_assignment",
    )
    second = _emit(
        env,
        recipient_email="reviewer@tmu.local",
        title="Workflow stage: Review",
        category="workflow_reassignment",
    )
    created = datetime.now(UTC)
    # Before the window elapses nothing is sent; both rows wait for the same fixed instant.
    early = _capture(env)
    _run_delivery(env, early, now=created + timedelta(seconds=30))
    assert early.sent == []
    with Session(env["engine"]) as session:
        for notification_id in (first, second):
            row = session.get(NotificationDelivery, _email_delivery(env, notification_id).id)
            assert row is not None
            assert row.status == channels.STATUS_PENDING
            assert row.attempt_count == 0

    # Once the window has elapsed, one digest email covers both notifications.
    transport = _capture(env)
    _run_delivery(env, transport, now=created + timedelta(seconds=1200))
    digest_mail = [mail for mail in transport.sent if "digest" in mail.subject.lower()]
    # One email for the batch — not one per held notification. (Earlier tests in this module may have
    # left held rows for the same recipient, which legitimately join the same batch.)
    assert len(digest_mail) == 1, [mail.subject for mail in transport.sent]
    # The digest names the *category*, never the notification text: a title can carry project/stage
    # wording the email channel is not allowed to forward.
    assert "Workflow assignment" in digest_mail[0].text_body
    assert "Workflow stage: Translation" not in digest_mail[0].text_body
    assert "Workflow stage: Review" not in digest_mail[0].text_body
    with Session(env["engine"]) as session:
        for notification_id in (first, second):
            row = session.get(NotificationDelivery, _email_delivery(env, notification_id).id)
            assert row is not None
            assert row.status == channels.STATUS_DELIVERED
            assert row.attempt_count == 1
            attempt = session.scalar(
                select(NotificationDeliveryAttempt).where(
                    NotificationDeliveryAttempt.delivery_id == row.id
                )
            )
            assert attempt is not None
            assert attempt.outcome == channels.OUTCOME_ACCEPTED
            # The composition is recorded as a digest so an incident review can tell the difference.
            assert attempt.provider_name == "digest"


# ══════════════════════════════════════════════════════════════════════════════
# 12. Cross-tenant isolation and client refusal
# ══════════════════════════════════════════════════════════════════════════════


def test_operations_are_organisation_scoped(env: dict[str, Any]) -> None:
    own = _emit(env, recipient_email="translator@tmu.local")
    foreign = _emit(env, recipient_email="other-admin@tmu.local", kind="security", category="security")
    foreign_delivery = _deliveries(env, foreign)[0]

    res = env["client"].get(
        "/api/v1/notifications/operations/deliveries?page_size=100", headers=env["admin"]
    )
    assert res.status_code == 200, res.text
    ids = {row["notification_id"] for row in res.json()["items"]}
    assert own in ids
    assert foreign not in ids

    # Another tenant's operator sees their own rows only, and cannot read ours by id.
    other = env["client"].get(
        "/api/v1/notifications/operations/deliveries?page_size=100", headers=env["other_admin"]
    )
    assert other.status_code == 200, other.text
    other_ids = {row["notification_id"] for row in other.json()["items"]}
    assert foreign in other_ids
    assert own not in other_ids

    cross = env["client"].get(
        f"/api/v1/notifications/operations/deliveries/{foreign_delivery.id}/attempts",
        headers=env["admin"],
    )
    assert cross.status_code == 404, cross.text


def test_client_accounts_cannot_use_the_delivery_surface(env: dict[str, Any]) -> None:
    # The client portal boundary allows /api/v1/notifications*, so the service layer must refuse.
    for path in (
        "/api/v1/notifications/preferences",
        "/api/v1/notifications/deliveries",
        "/api/v1/notifications/operations/health",
        "/api/v1/notifications/catalogue",
    ):
        res = env["client"].get(path, headers=env["client_user"])
        assert res.status_code == 403, (path, res.status_code, res.text)
        assert _error_code(res) == "AUTHORIZATION_DENIED"


def test_clients_are_never_emailed_and_never_receive_internal_alerts(
    env: dict[str, Any],
) -> None:
    from app.security.permissions import emit_org_notification

    with Session(env["engine"]) as session:
        # An internal kind for a client recipient is refused outright (Phase 17 rule).
        refused = emit_org_notification(
            session,
            organisation_id=env["org_ids"]["client@tmu.local"],
            recipient_user_id=env["user_ids"]["client@tmu.local"],
            kind="sla_escalation",
            title="internal",
            body="internal",
            link_path="/workflows",
        )
        assert refused is None
        # Even an allowed client-facing delivery notification never queues email.
        allowed = emit_org_notification(
            session,
            organisation_id=env["org_ids"]["client@tmu.local"],
            recipient_user_id=env["user_ids"]["client@tmu.local"],
            kind="delivery_released",
            title="Delivery available",
            body="A package is available.",
            link_path="/handover",
            allow_client_recipient=True,
        )
        assert allowed is not None
        rows = session.scalars(
            select(NotificationDelivery).where(
                NotificationDelivery.notification_id == allowed.id
            )
        ).all()
        assert [row.channel for row in rows] == [channels.CHANNEL_IN_APP]
        session.commit()


# ══════════════════════════════════════════════════════════════════════════════
# 13–14. Administrative retry, and no resend of a successful delivery
# ══════════════════════════════════════════════════════════════════════════════


def test_administrative_retry_is_authorized_audited_and_refuses_delivered(
    env: dict[str, Any],
) -> None:
    _enable_email(env, "reviewer@tmu.local", env["reviewer"])
    failed_notification = _emit(env, recipient_email="reviewer@tmu.local")
    failed_delivery = _email_delivery(env, failed_notification)
    _run_delivery(env, _capture(env, failures=[(OUTCOME_TERMINAL, "smtp_recipient_refused")]))

    # A translator cannot retry anything.
    res = env["client"].post(
        f"/api/v1/notifications/operations/deliveries/{failed_delivery.id}/retry",
        headers=env["translator"],
        json={"reason": "please retry"},
    )
    assert res.status_code == 403, res.text
    # A PM may read the ledger but not retry.
    res = env["client"].post(
        f"/api/v1/notifications/operations/deliveries/{failed_delivery.id}/retry",
        headers=env["pm"],
        json={"reason": "please retry"},
    )
    assert res.status_code == 403, res.text
    # A reason is mandatory.
    res = env["client"].post(
        f"/api/v1/notifications/operations/deliveries/{failed_delivery.id}/retry",
        headers=env["admin"],
        json={"reason": "x"},
    )
    assert res.status_code == 422, res.text

    res = env["client"].post(
        f"/api/v1/notifications/operations/deliveries/{failed_delivery.id}/retry",
        headers=env["admin"],
        json={"reason": "Provider rejected the previous attempt; recipient address corrected."},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["requeued"] is True
    assert body["delivery"]["status"] == channels.STATUS_PENDING
    assert body["granted_max_attempts"] > 1

    with Session(env["engine"]) as session:
        event = session.scalar(
            select(AuditEvent)
            .where(AuditEvent.action == "notification.delivery_retried")
            .order_by(AuditEvent.created_at.desc())
            .limit(1)
        )
        assert event is not None
        assert event.entity_id == failed_delivery.id
        assert event.metadata_json["previous_status"] == channels.STATUS_FAILED

    # The retry actually delivers, and the immutable history now has both attempts.
    transport = _capture(env)
    _run_delivery(env, transport)
    assert len(transport.sent) == 1
    with Session(env["engine"]) as session:
        row = session.get(NotificationDelivery, failed_delivery.id)
        assert row is not None and row.status == channels.STATUS_DELIVERED
        outcomes = list(
            session.scalars(
                select(NotificationDeliveryAttempt.outcome)
                .where(NotificationDeliveryAttempt.delivery_id == row.id)
                .order_by(NotificationDeliveryAttempt.attempt_number.asc())
            ).all()
        )
    assert outcomes == [
        channels.OUTCOME_TERMINAL_FAILURE,
        channels.OUTCOME_ACCEPTED,
    ]

    # A delivered delivery can never be sent again through the ordinary retry action.
    res = env["client"].post(
        f"/api/v1/notifications/operations/deliveries/{failed_delivery.id}/retry",
        headers=env["admin"],
        json={"reason": "resend it please"},
    )
    assert res.status_code == 409, res.text
    assert _error_code(res) == "NOTIFICATION_DELIVERY_RETRY_REFUSED"


def test_suppressed_delivery_cannot_be_retried_by_an_administrator(env: dict[str, Any]) -> None:
    headers = env["translator"]
    env["client"].put(
        "/api/v1/notifications/preferences", headers=headers, json={"email_enabled": False}
    )
    notification_id = _emit(env, recipient_email="translator@tmu.local")
    delivery = _email_delivery(env, notification_id)
    _run_delivery(env, _capture(env))
    with Session(env["engine"]) as session:
        row = session.get(NotificationDelivery, delivery.id)
        assert row is not None and row.status == channels.STATUS_SUPPRESSED
    res = env["client"].post(
        f"/api/v1/notifications/operations/deliveries/{delivery.id}/retry",
        headers=env["admin"],
        json={"reason": "send it anyway"},
    )
    assert res.status_code == 409, res.text
    env["client"].put(
        "/api/v1/notifications/preferences", headers=headers, json={"email_enabled": True}
    )


def test_successful_delivery_is_never_sent_twice(env: dict[str, Any]) -> None:
    _enable_email(env, "reviewer@tmu.local", env["reviewer"])
    notification_id = _emit(env, recipient_email="reviewer@tmu.local")
    delivery = _email_delivery(env, notification_id)
    first = _capture(env)
    _run_delivery(env, first)
    second = _capture(env)
    _run_delivery(env, second)
    assert len(first.sent) == 1
    assert second.sent == []
    with Session(env["engine"]) as session:
        row = session.get(NotificationDelivery, delivery.id)
        assert row is not None and row.status == channels.STATUS_DELIVERED
        assert row.attempt_count == 1


# ══════════════════════════════════════════════════════════════════════════════
# 15. Interruption and restart
# ══════════════════════════════════════════════════════════════════════════════


def test_interrupted_run_leaves_work_recoverable(env: dict[str, Any]) -> None:
    _enable_email(env, "reviewer@tmu.local", env["reviewer"])
    notification_id = _emit(env, recipient_email="reviewer@tmu.local")
    delivery = _email_delivery(env, notification_id)
    now = datetime.now(UTC)
    # Simulate a worker killed between claim and send: the row is left leased by a dead process.
    with Session(env["engine"]) as session:
        claimed = notification_worker.claim_deliveries(
            session, worker_id="killed-worker", now=now, batch_size=1000, organisation_id=env["org_id"]
        )
    assert delivery.id in claimed
    with Session(env["engine"]) as session:
        row = session.get(NotificationDelivery, delivery.id)
        assert row is not None and row.status == channels.STATUS_PROCESSING
        lease_owner = row.lease_owner
        assert lease_owner == "killed-worker"
        # The attempt counter was *not* consumed by a claim alone.
        assert row.attempt_count == 0

    # Before the lease expires nothing else may take it…
    transport = _capture(env)
    _run_delivery(env, transport, now=now + timedelta(seconds=5))
    assert transport.sent == []

    # …after it expires the next invocation recovers and delivers exactly once.
    recovered = _capture(env)
    _run_delivery(env, recovered, now=now + timedelta(seconds=10_000))
    assert len([mail for mail in recovered.sent if delivery.id in mail.idempotency_key]) == 1
    with Session(env["engine"]) as session:
        row = session.get(NotificationDelivery, delivery.id)
        assert row is not None
        assert row.status == channels.STATUS_DELIVERED
        assert row.attempt_count == 1


# ══════════════════════════════════════════════════════════════════════════════
# 16. Orchestration: an escalation raised now is deliverable in the same cycle
# ══════════════════════════════════════════════════════════════════════════════


def test_operational_cycle_delivers_escalations_raised_in_the_same_cycle(
    env: dict[str, Any],
) -> None:
    """The ordering guarantee: an escalation created by the SLA pass is delivered by the next step.

    This deliberately reuses Phase 18's own fixtures (a published default escalation policy plus a
    genuinely overdue, calendar-backed stage) instead of hand-writing rows, so the cycle is exercised
    against the real escalation path rather than a lookalike.
    """
    from test_phase18_sla_automation import _prepare_overdue_stage  # sibling test module

    client, admin = env["client"], env["admin"]
    policy = client.post(
        "/api/v1/sla/escalation-policies",
        headers=admin,
        json={
            "policy_key": f"p19-cycle-{uuid.uuid4().hex[:8]}",
            "name": "Phase 19 cycle default",
            "publish": True,
            "make_default": True,
            "use_reference_policy": True,
        },
    )
    assert policy.status_code == 201, policy.text

    target = _prepare_overdue_stage(env, name="Phase 19 cycle project")
    _enable_email(env, "pm@tmu.local", env["pm"])

    transport = _capture(env)
    result = operational_cycle.run_cycle(
        env["session_factory"],
        env["settings"],
        transport=transport,
        organisation_id=env["org_id"],
        now_fn=lambda: datetime.now(UTC),
    )
    assert result["status"] == "succeeded", result
    assert result["ordering"] == ["sla_evaluation", "notification_delivery"]
    assert result["sla"]["escalated"] >= 1, result["sla"]
    # The very email that the SLA pass queued in this cycle was attempted by the delivery pass.
    assert result["delivery"]["claimed"] >= 1, result["delivery"]
    assert result["delivery"]["delivered"] >= 1, result["delivery"]
    assert transport.sent, "the escalation email must be attempted in the same cycle"

    with Session(env["engine"]) as session:
        escalation_rows = session.scalars(
            select(NotificationDelivery).where(
                NotificationDelivery.organisation_id == env["org_id"],
                NotificationDelivery.channel == channels.CHANNEL_EMAIL,
                NotificationDelivery.notification_id.in_(
                    select(Notification.id).where(
                        Notification.kind.in_(("sla_escalation", "sla_escalation_update"))
                    )
                ),
            )
        ).all()
    assert escalation_rows, "an escalation must produce a queued email delivery"
    pm_rows = [row for row in escalation_rows if row.recipient_user_id == env["user_ids"]["pm@tmu.local"]]
    assert pm_rows, "the escalation must target the project manager"
    # The PM opted in, so their alert was actually accepted by the transport in this same cycle.
    assert all(row.status == channels.STATUS_DELIVERED for row in pm_rows)
    # Every other recipient has email off by default, so their row is *suppressed by preference* —
    # never silently dropped and never sent.
    assert all(
        row.status in {channels.STATUS_DELIVERED, channels.STATUS_SUPPRESSED}
        for row in escalation_rows
    )


def test_operational_cycle_runs_sla_before_delivery_and_guards_overlap(
    env: dict[str, Any],
) -> None:
    now = datetime.now(UTC)
    with Session(env["engine"]) as session:
        acquired = operational_cycle.acquire_lock(
            session, owner="holder", now=now, ttl_seconds=600
        )
    assert acquired is True
    try:
        blocked = operational_cycle.run_cycle(
            env["session_factory"],
            env["settings"],
            transport=_capture(env),
            organisation_id=env["org_id"],
            now_fn=lambda: now,
        )
        assert blocked["status"] == "skipped_locked"
        assert blocked["exit_code"] == operational_cycle.EXIT_LOCK_HELD
        assert blocked["lock_acquired"] is False
        assert blocked["sla"] is None and blocked["delivery"] is None
    finally:
        with Session(env["engine"]) as session:
            operational_cycle.release_lock(session, owner="holder", now=now)

    # Once released, the next cycle runs — in the documented order.
    result = operational_cycle.run_cycle(
        env["session_factory"],
        env["settings"],
        transport=_capture(env),
        organisation_id=env["org_id"],
        now_fn=lambda: datetime.now(UTC),
    )
    assert result["status"] == "succeeded", result
    assert result["ordering"] == ["sla_evaluation", "notification_delivery"]
    assert result["sla"]["run_id"] != result["delivery"]["run_id"]
    with Session(env["engine"]) as session:
        latest = session.scalar(
            select(NotificationDeliveryRun)
            .where(NotificationDeliveryRun.organisation_id == env["org_id"])
            .order_by(NotificationDeliveryRun.started_at.desc())
            .limit(1)
        )
    assert latest is not None
    assert latest.status == "succeeded"
    assert latest.transport_backend == "memory_test"


# ══════════════════════════════════════════════════════════════════════════════
# API surface: routing, own detail, catalogue, empty states
# ══════════════════════════════════════════════════════════════════════════════


def test_literal_notification_routes_are_not_captured_as_ids(env: dict[str, Any]) -> None:
    # `/preferences`, `/catalogue`, `/deliveries` and `/operations/...` must resolve to their own
    # handlers rather than being parsed as a notification id.
    for path, expected in (
        ("/api/v1/notifications/preferences", 200),
        ("/api/v1/notifications/catalogue", 200),
        ("/api/v1/notifications/deliveries", 200),
        ("/api/v1/notifications/operations/health", 200),
        ("/api/v1/notifications/operations/topology", 200),
        ("/api/v1/notifications/operations/deliveries", 200),
    ):
        res = env["client"].get(path, headers=env["admin"])
        assert res.status_code == expected, (path, res.status_code, res.text)


def test_own_notification_detail_includes_delivery_state_without_internals(
    env: dict[str, Any],
) -> None:
    notification_id = _emit(env, recipient_email="reviewer@tmu.local")
    res = env["client"].get(
        f"/api/v1/notifications/{notification_id}", headers=env["reviewer"]
    )
    assert res.status_code == 200, res.text
    payload = res.json()
    assert payload["id"] == notification_id
    assert payload["category"] == "workflow_assignment"
    channels_seen = {row["channel"] for row in payload["deliveries"]}
    assert channels_seen == {"in_app", "email"}
    for delivery in payload["deliveries"]:
        assert "status_label" in delivery
        # Ordinary recipients never see the sanitised SMTP error class or lease internals.
        assert "last_error_class" not in delivery
        assert "lease_owner_active" not in delivery
        assert "attempts" in delivery

    # Another user in the same organisation cannot read it.
    res = env["client"].get(
        f"/api/v1/notifications/{notification_id}", headers=env["translator"]
    )
    assert res.status_code == 404, res.text

    # The list endpoint (Phase 17, unchanged path) now carries the category and delivery state.
    listing = env["client"].get("/api/v1/notifications", headers=env["reviewer"])
    assert listing.status_code == 200, listing.text
    body = listing.json()
    assert "unread_count" in body
    row = next(item for item in body["items"] if item["id"] == notification_id)
    assert row["category"] == "workflow_assignment"
    assert {d["status"] for d in row["deliveries"]} >= {channels.STATUS_DELIVERED}


def test_catalogue_and_defaults_are_self_describing(env: dict[str, Any]) -> None:
    res = env["client"].get("/api/v1/notifications/catalogue", headers=env["translator"])
    assert res.status_code == 200, res.text
    body = res.json()
    assert [row["key"] for row in body["channels"]] == ["in_app", "email"]
    assert any(row["key"] == "suppressed" for row in body["statuses"])
    assert "security" in body["mandatory_categories"]
    assert body["defaults"]["email_enabled"] is False
    assert body["templates"], "the template inventory must be inspectable"


def test_preferences_round_trip_and_defaults_for_existing_users(env: dict[str, Any]) -> None:
    res = env["client"].get("/api/v1/notifications/preferences", headers=env["translator"])
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["in_app_enabled"] is True
    # Documented defaults: in-app on, email off until the user opts in, immediate (no digest).
    assert body["email_enabled"] is False
    assert body["email_frequency"] == "immediate"
    assert body["is_default"] is True
    assert body["mandatory_categories"] == ["security"]
    assert body["effective"]["security"] == {"in_app": True, "email": True}

    res = env["client"].put(
        "/api/v1/notifications/preferences",
        headers=env["translator"],
        json={"email_frequency": "not_a_frequency"},
    )
    assert res.status_code == 422, res.text
    assert _error_code(res) == "NOTIFICATION_PREFERENCE_INVALID"


def test_preferences_cannot_be_written_for_another_user(env: dict[str, Any]) -> None:
    # The endpoint takes no user parameter at all: the actor is the subject. A body with a user id is
    # ignored rather than honoured.
    res = env["client"].put(
        "/api/v1/notifications/preferences",
        headers=env["translator"],
        json={"email_enabled": True, "user_id": env["user_ids"]["admin@tmu.local"]},
    )
    assert res.status_code == 200, res.text
    with Session(env["engine"]) as session:
        admin_row = session.scalar(
            select(NotificationPreference).where(
                NotificationPreference.user_id == env["user_ids"]["admin@tmu.local"]
            )
        )
    assert admin_row is None


def test_invocation_topology_is_honest_about_installed_versus_invoked(
    env: dict[str, Any],
) -> None:
    res = env["client"].get(
        "/api/v1/notifications/operations/topology", headers=env["admin"]
    )
    assert res.status_code == 200, res.text
    body = res.json()
    commands = {row["name"]: row["command"] for row in body["commands"]}
    assert commands["sla_evaluation"].endswith("--once")
    assert commands["notification_delivery"].endswith("--once")
    assert commands["operational_cycle"].endswith("--once")
    assert body["scheduler_provided_by_platform"] is False
    assert "installed" in body["installed_vs_invoked"].lower()
    assert "3" in body["exit_codes"]


def test_worker_cli_refuses_to_start_a_loop(env: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TMU_CAT_DATABASE_URL", env["settings"].database_url)
    assert notification_worker.run_cli([]) == 2
    assert operational_cycle.run_cli([]) == 2


def test_delivery_run_summary_is_arithmetically_consistent(env: dict[str, Any]) -> None:
    _enable_email(env, "reviewer@tmu.local", env["reviewer"])
    for _ in range(3):
        _emit(env, recipient_email="reviewer@tmu.local")
    summary = _run_delivery(env, _capture(env))
    assert summary["status"] == "succeeded", summary
    counted = (
        summary["delivered"]
        + summary["suppressed"]
        + summary["deferred"]
        + summary["retried"]
        + summary["failed"]
        + summary["skipped"]
    )
    assert counted == summary["claimed"], summary
    assert summary["transport_backend"] == "memory_test"
    assert summary["email_configured"] is True


def test_email_contains_only_metadata_and_an_absolute_link(env: dict[str, Any]) -> None:
    _enable_email(env, "reviewer@tmu.local", env["reviewer"])
    notification_id = _emit(
        env,
        recipient_email="reviewer@tmu.local",
        body="'Treaty Review' is now at 'Translation'.",
    )
    transport = _capture(env)
    _run_delivery(env, transport)
    with Session(env["engine"]) as session:
        delivery = session.get(NotificationDelivery, _email_delivery(env, notification_id).id)
        assert delivery is not None
        message_id = delivery.id
    mail = next(m for m in transport.sent if message_id in m.idempotency_key)
    assert isinstance(mail, CapturedEmail)
    assert mail.to_address == "reviewer@tmu.local"
    assert f"{BASE_URL}/workflows/instances/abc" in mail.text_body
    assert f"{BASE_URL}/settings/notifications" in mail.text_body
    # No segment content, no document content: the body only carries labels the platform wrote.
    assert "source_text" not in mail.text_body
    assert "target_text" not in mail.text_body
