"""Phase 19 review regressions — the four blockers found after the first implementation pass.

Each class targets one finding, and each test fails against the pre-review code:

* **P1-A — in-app preferences must actually take effect.** The first implementation wrote the in-app
  delivery row as ``delivered`` at enqueue and the read endpoints never consulted preferences, so the
  in-app switch was cosmetic. Now the enqueue records a *suppressed* row when the channel is muted,
  and the list / unread count / read / read-all paths filter through the same effective-preferences
  resolver — mandatory security notices excepted.
* **P1-B — batch lease expiry and stale abandonment.** A single batch-wide expiry let a second runner
  reclaim a row the first runner was still sending, and ``_abandon_lease`` cleared leases it no longer
  owned. Now ownership is re-established with an owner-scoped compare-and-set immediately before the
  send, abandonment is owner-scoped, and a claim that dies *inside* a send is not re-delivered.
* **P1-C — no exactly-once claim.** An SMTP accept followed by a persistence failure cannot be
  distinguished from a send that never happened. It is now modelled honestly as at-least-once: a
  write-ahead marker makes such a delivery terminal ``unknown`` (never auto-retried), resolved only by
  an audited administrator decision.
* **P1-D — the template guard checked key names only.** ``notification.body`` was forwarded as
  ``summary`` and rendered. The guard is now a strict allowlist and no notification text is forwarded
  at all; these tests plant confidential-looking text and assert it never reaches an email.

SMTP is never contacted: only the transport is substituted, exactly as in the main Phase 19 suite.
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
    NotificationPreference,
    Organisation,
    User,
)
from app.domain import notification_channels as channels
from app.domain import notification_templates as templates
from app.main import create_app
from app.security.auth import hash_password
from app.services import notification_worker
from app.services.email_transport import (
    CapturedEmail,
    InMemoryEmailTransport,
)
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

PASSWORD = "NotifyReview!2026"
BASE_URL = "https://cat.example.org"

#: Text a producer must never be able to push into an email. Deliberately looks like source/target
#: content and like a client-facing document excerpt.
CONFIDENTIAL_SOURCE = "SECRET-SOURCE: the quick brown fox jumps over the lazy dog"
CONFIDENTIAL_TARGET = "SECRET-TARGET: der schnelle braune Fuchs springt"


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
    tmp_path = tmp_path_factory.mktemp("phase19_review")
    settings = _settings(tmp_path, "phase19_review.db")
    app = create_app(settings)
    with TestClient(app) as client:
        admin = _login(client, "admin@tmu.local")
        pm = _login(client, "pm@tmu.local")
        reviewer = _login(client, "reviewer@tmu.local")
        translator = _login(client, "translator@tmu.local")
        assert app.state.db_manager is not None
        engine = app.state.db_manager.engine
        with Session(engine) as session:
            with Session(engine) as peek:
                org_id = peek.execute(select(User.organisation_id).where(User.email == "admin@tmu.local")).scalar_one()
            other_org = Organisation(
                name="Phase 19 Review Tenant", slug=f"phase19-review-{uuid.uuid4().hex[:8]}"
            )
            session.add(other_org)
            session.flush()
            session.add(
                User(
                    organisation_id=other_org.id,
                    email="review-admin@tmu.local",
                    display_name="Review Tenant Admin",
                    role="admin",
                    password_hash=hash_password(PASSWORD),
                    is_active=True,
                )
            )
            session.commit()
            user_ids = dict(session.execute(select(User.email, User.id)).all())
            org_ids = dict(session.execute(select(User.email, User.organisation_id)).all())
        other_admin = _login(client, "review-admin@tmu.local")
        yield {
            "client": client,
            "app": app,
            "engine": engine,
            "session_factory": app.state.db_manager.session_factory,
            "settings": settings,
            "admin": admin,
            "pm": pm,
            "reviewer": reviewer,
            "translator": translator,
            "other_admin": other_admin,
            "user_ids": user_ids,
            "org_ids": org_ids,
            "org_id": org_id,
            "other_org_id": org_ids["review-admin@tmu.local"],
            "tmp_path": tmp_path,
        }


@pytest.fixture(autouse=True)
def _documented_defaults(env: dict[str, Any]) -> Iterator[None]:
    """Every test starts from the documented default preferences (written through the API)."""
    with Session(env["engine"]) as session:
        session.query(NotificationPreference).delete()
        session.commit()
    yield


# ── Helpers ─────────────────────────────────────────────────────────────────


def _now() -> datetime:
    """Current time plus a small margin: an emitted row's ``next_attempt_at`` is its commit moment."""
    return datetime.now(UTC) + timedelta(seconds=5)


def _capture(env: dict[str, Any], **kwargs: Any) -> InMemoryEmailTransport:
    return InMemoryEmailTransport(**kwargs)


def _run_delivery(
    env: dict[str, Any],
    transport: InMemoryEmailTransport | None = None,
    *,
    now: datetime | None = None,
    organisation_id: str | None = None,
) -> dict[str, Any]:
    fixed = now or _now()
    summary = notification_worker.run_once(
        env["session_factory"],
        env["settings"],
        transport=transport,
        organisation_id=organisation_id if organisation_id is not None else env["org_id"],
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
) -> str:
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
        )
        assert notification is not None
        notification_id = notification.id
        session.commit()
    return notification_id


def _delivery(env: dict[str, Any], notification_id: str, channel: str) -> NotificationDelivery:
    with Session(env["engine"]) as session:
        rows = list(
            session.scalars(
                select(NotificationDelivery).where(
                    NotificationDelivery.notification_id == notification_id,
                    NotificationDelivery.channel == channel,
                )
            ).all()
        )
    assert len(rows) == 1, rows
    return rows[0]


def _attempts(env: dict[str, Any], delivery_id: str) -> list[NotificationDeliveryAttempt]:
    with Session(env["engine"]) as session:
        return list(
            session.scalars(
                select(NotificationDeliveryAttempt)
                .where(NotificationDeliveryAttempt.delivery_id == delivery_id)
                .order_by(NotificationDeliveryAttempt.attempt_number.asc())
            ).all()
        )


def _reload(env: dict[str, Any], delivery_id: str) -> NotificationDelivery:
    with Session(env["engine"]) as session:
        row = session.get(NotificationDelivery, delivery_id)
        assert row is not None
        return row


# ══════════════════════════════════════════════════════════════════════════════
# P1-A — in-app preferences are enforced, including mandatory categories
# ══════════════════════════════════════════════════════════════════════════════


def _list_notifications(env: dict[str, Any], headers: dict[str, str]) -> dict[str, Any]:
    res = env["client"].get("/api/v1/notifications", headers=headers)
    assert res.status_code == 200, res.text
    return res.json()


def test_in_app_disable_hides_the_notification_from_the_list_and_unread_count(
    env: dict[str, Any],
) -> None:
    headers = env["translator"]
    res = env["client"].put(
        "/api/v1/notifications/preferences", headers=headers, json={"in_app_enabled": False}
    )
    assert res.status_code == 200, res.text

    notification_id = _emit(env, recipient_email="translator@tmu.local", category="workflow_assignment")

    listing = _list_notifications(env, headers)
    assert notification_id not in [item["id"] for item in listing["items"]]
    assert listing["unread_count"] == 0
    me = env["client"].get("/api/v1/auth/me", headers=headers)
    assert me.status_code == 200, me.text
    assert me.json()["unread_notifications_count"] == 0

    # Re-enabling the channel makes it visible again: nothing was destroyed, it was muted.
    res = env["client"].put(
        "/api/v1/notifications/preferences", headers=headers, json={"in_app_enabled": True}
    )
    assert res.status_code == 200, res.text
    listing = _list_notifications(env, headers)
    assert notification_id in [item["id"] for item in listing["items"]]


def test_in_app_disable_is_recorded_as_suppressed_not_delivered(env: dict[str, Any]) -> None:
    headers = env["translator"]
    env["client"].put(
        "/api/v1/notifications/preferences", headers=headers, json={"in_app_enabled": False}
    )
    notification_id = _emit(env, recipient_email="translator@tmu.local", category="workflow_assignment")

    row = _delivery(env, notification_id, channels.CHANNEL_IN_APP)
    assert row.status == channels.STATUS_SUPPRESSED
    assert row.suppressed_reason == "preference_disabled"
    assert row.delivered_at is None
    attempts = _attempts(env, row.id)
    assert len(attempts) == 1
    assert attempts[0].outcome == channels.OUTCOME_SUPPRESSED


def test_per_category_in_app_disable_only_hides_that_category(env: dict[str, Any]) -> None:
    headers = env["reviewer"]
    res = env["client"].put(
        "/api/v1/notifications/preferences",
        headers=headers,
        json={"category_overrides": {"sla_warning": {"in_app": False}}},
    )
    assert res.status_code == 200, res.text
    muted = _emit(env, recipient_email="reviewer@tmu.local", category="sla_warning")
    visible = _emit(env, recipient_email="reviewer@tmu.local", category="workflow_assignment")

    ids = [item["id"] for item in _list_notifications(env, headers)["items"]]
    assert muted not in ids
    assert visible in ids


def test_mandatory_security_notification_survives_in_app_disable(env: dict[str, Any]) -> None:
    headers = env["translator"]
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
        body="Your password was changed.",
        link_path="/settings/security",
    )

    ids = [item["id"] for item in _list_notifications(env, headers)["items"]]
    assert notification_id in ids
    row = _delivery(env, notification_id, channels.CHANNEL_IN_APP)
    assert row.status == channels.STATUS_DELIVERED


def test_muted_notification_cannot_be_read_or_marked_read_by_id(env: dict[str, Any]) -> None:
    headers = env["translator"]
    env["client"].put(
        "/api/v1/notifications/preferences", headers=headers, json={"in_app_enabled": False}
    )
    hidden = _emit(env, recipient_email="translator@tmu.local", category="workflow_assignment")

    assert env["client"].get(f"/api/v1/notifications/{hidden}", headers=headers).status_code == 404
    assert (
        env["client"].post(f"/api/v1/notifications/{hidden}/read", headers=headers).status_code
        == 404
    )
    with Session(env["engine"]) as session:
        row = session.get(Notification, hidden)
        assert row is not None and row.is_read is False


def test_read_all_does_not_consume_hidden_notifications(env: dict[str, Any]) -> None:
    headers = env["translator"]
    env["client"].put(
        "/api/v1/notifications/preferences", headers=headers, json={"in_app_enabled": False}
    )
    hidden = _emit(env, recipient_email="translator@tmu.local", category="workflow_assignment")

    res = env["client"].post("/api/v1/notifications/read-all", headers=headers)
    assert res.status_code == 200, res.text
    with Session(env["engine"]) as session:
        row = session.get(Notification, hidden)
        assert row is not None
        # Not silently consumed while invisible: it reappears unread when the user re-enables in-app.
        assert row.is_read is False

    env["client"].put(
        "/api/v1/notifications/preferences", headers=headers, json={"in_app_enabled": True}
    )
    listing = _list_notifications(env, headers)
    assert hidden in [item["id"] for item in listing["items"]]
    assert listing["unread_count"] >= 1


# ══════════════════════════════════════════════════════════════════════════════
# P1-B — ownership before send, owner-scoped abandonment, safe stale recovery
# ══════════════════════════════════════════════════════════════════════════════


def _claimed_email_delivery(
    env: dict[str, Any], *, worker_id: str, now: datetime, lease_seconds: int
) -> tuple[str, str]:
    """Create one queued email delivery and claim it for ``worker_id``. Returns (notification, delivery).

    Email is turned on through the API first, so a delivery that later goes out proves the *lease*
    behaviour rather than accidentally proving a suppression.
    """
    res = env["client"].put(
        "/api/v1/notifications/preferences",
        headers=env["reviewer"],
        json={"email_enabled": True},
    )
    assert res.status_code == 200, res.text
    notification_id = _emit(env, recipient_email="reviewer@tmu.local", category="workflow_assignment")
    delivery = _delivery(env, notification_id, channels.CHANNEL_EMAIL)
    with Session(env["engine"]) as session:
        claimed = notification_worker.claim_deliveries(
            session,
            worker_id=worker_id,
            now=now,
            batch_size=10,
            organisation_id=env["org_id"],
            lease_ttl_seconds=lease_seconds,
        )
    assert delivery.id in claimed, claimed
    return notification_id, delivery.id


def test_lease_renewal_is_owner_scoped(env: dict[str, Any]) -> None:
    now = _now()
    _, delivery_id = _claimed_email_delivery(
        env, worker_id="owner-a", now=now, lease_seconds=int(env["settings"].effective_delivery_lease_seconds())
    )
    with Session(env["engine"]) as session:
        row = session.get(NotificationDelivery, delivery_id)
        assert row is not None
        # A different worker cannot extend (and therefore cannot take over) someone else's claim.
        assert (
            notification_worker.renew_claim(
                session, row, worker_id="intruder-b", now=now, lease_seconds=600
            )
            is False
        )
        session.rollback()
    with Session(env["engine"]) as session:
        row = session.get(NotificationDelivery, delivery_id)
        assert row is not None and row.lease_owner == "owner-a"
        # The owner can.
        assert (
            notification_worker.renew_claim(session, row, worker_id="owner-a", now=now, lease_seconds=600)
            is True
        )
        session.commit()
    assert _reload(env, delivery_id).lease_owner == "owner-a"


def test_stale_worker_never_sends_a_row_another_runner_owns(env: dict[str, Any]) -> None:
    """The exact interleaving the review described.

    Worker A loads the row and sees itself as the owner. Before A reaches its send step the claim
    expires, worker B takes the row, and A then tries to send. The pre-review code read
    ``lease_owner`` from its (already stale) ORM object and sent anyway — a duplicate. The fix is a
    compare-and-set against the database immediately before the send, so A is refused.
    """
    now = _now()
    _, delivery_id = _claimed_email_delivery(env, worker_id="slow-a", now=now, lease_seconds=30)

    transport = _capture(env)
    with Session(env["engine"]) as stale_session:
        # A's view of the row: claimed, owned by A.
        stale_row = stale_session.get(NotificationDelivery, delivery_id)
        assert stale_row is not None and stale_row.lease_owner == "slow-a"

        later = now + timedelta(seconds=300)
        with Session(env["engine"]) as thief_session:
            reclaimed = notification_worker.claim_deliveries(
                thief_session,
                worker_id="fast-b",
                now=later,
                batch_size=10,
                organisation_id=env["org_id"],
                lease_ttl_seconds=600,
            )
        assert delivery_id in reclaimed

        # A now attempts the delivery, believing it still owns the row.
        outcome = notification_worker.process_delivery(
            stale_session,
            delivery_id=delivery_id,
            worker_id="slow-a",
            now=later,
            settings=env["settings"],
            transport=transport,
        )

    assert outcome.kind == "skipped"
    assert outcome.error_class in {"lease_lost", ""}
    assert transport.sent == []
    row = _reload(env, delivery_id)
    assert row.status == channels.STATUS_PROCESSING
    assert row.lease_owner == "fast-b"
    assert row.attempt_count == 0
    assert _attempts(env, delivery_id) == []


def test_abandoning_a_lease_is_owner_scoped(env: dict[str, Any]) -> None:
    now = _now()
    _, delivery_id = _claimed_email_delivery(env, worker_id="owner-a", now=now, lease_seconds=600)
    # A worker that no longer owns the row attempts its crash-recovery path.
    notification_worker._abandon_lease(
        env["session_factory"], delivery_id, worker_id="stale-worker", now=now
    )
    row = _reload(env, delivery_id)
    assert row.lease_owner == "owner-a"
    assert row.status == channels.STATUS_PROCESSING

    # The owner can abandon its own claim, and the row becomes queued again (nothing was sent).
    notification_worker._abandon_lease(
        env["session_factory"], delivery_id, worker_id="owner-a", now=now
    )
    row = _reload(env, delivery_id)
    assert row.lease_owner is None
    assert row.lease_expires_at is None
    assert row.status == channels.STATUS_PROCESSING


def test_expired_claim_without_send_evidence_returns_to_the_queue(env: dict[str, Any]) -> None:
    now = _now()
    notification_id, delivery_id = _claimed_email_delivery(
        env, worker_id="dead-a", now=now, lease_seconds=30
    )
    transport = _capture(env)
    summary = _run_delivery(env, transport, now=now + timedelta(seconds=120))
    assert summary["reconciled"] >= 1
    assert summary["needs_reconciliation"] == 0
    row = _reload(env, delivery_id)
    assert row.status == channels.STATUS_DELIVERED
    assert row.attempt_count == 1
    # Scoped to this delivery: earlier tests in this module legitimately leave other queued rows behind.
    assert len([mail for mail in transport.sent if delivery_id in mail.idempotency_key]) == 1
    assert [attempt.outcome for attempt in _attempts(env, delivery_id)] == [
        channels.OUTCOME_ACCEPTED
    ]
    assert notification_id


def test_expired_claim_with_a_write_ahead_marker_is_never_resent(env: dict[str, Any]) -> None:
    """A runner died inside the SMTP call. The message may already be delivered.

    The row becomes terminal ``unknown`` (needs reconciliation) and the transport is *not* called
    again — the at-least-once window is closed off from automatic retries.
    """
    now = _now()
    _, delivery_id = _claimed_email_delivery(env, worker_id="crashed-a", now=now, lease_seconds=30)
    with Session(env["engine"]) as session:
        row = session.get(NotificationDelivery, delivery_id)
        assert row is not None
        number = notification_worker.begin_send_attempt(
            session,
            row,
            worker_id="crashed-a",
            now=now,
            lease_seconds=30,
            provider_name="memory_test",
        )
    assert number == 1
    assert [attempt.outcome for attempt in _attempts(env, delivery_id)] == [
        channels.OUTCOME_STARTED
    ]

    transport = _capture(env)
    summary = _run_delivery(env, transport, now=now + timedelta(seconds=120))
    assert summary["needs_reconciliation"] >= 1
    assert transport.sent == []
    row = _reload(env, delivery_id)
    assert row.status == channels.STATUS_UNKNOWN
    assert row.lease_owner is None
    attempts = _attempts(env, delivery_id)
    assert [attempt.outcome for attempt in attempts] == [channels.OUTCOME_UNKNOWN]

    # A second pass must still leave it alone: unknown is terminal, not retryable.
    again = _run_delivery(env, _capture(env), now=now + timedelta(seconds=240))
    assert again["delivered"] == 0
    assert _reload(env, delivery_id).status == channels.STATUS_UNKNOWN


def test_effective_lease_outlives_the_transport_timeout(env: dict[str, Any]) -> None:
    settings = env["settings"]
    lease = settings.effective_delivery_lease_seconds()
    assert lease >= 2 * int(settings.email_smtp_timeout_seconds)
    assert lease >= int(settings.notification_delivery_lease_seconds)


# ══════════════════════════════════════════════════════════════════════════════
# P1-C — ambiguous acceptance is modelled and resolved by a person, not a retry loop
# ══════════════════════════════════════════════════════════════════════════════


def _unconfirmed_delivery(env: dict[str, Any], *, worker_id: str = "crashed") -> str:
    """Reproduce "SMTP accepted the message, the process died before storing the outcome"."""
    now = _now()
    _, delivery_id = _claimed_email_delivery(env, worker_id=worker_id, now=now, lease_seconds=30)
    transport = _capture(env)
    with Session(env["engine"]) as session:
        row = session.get(NotificationDelivery, delivery_id)
        assert row is not None
        assert (
            notification_worker.begin_send_attempt(
                session,
                row,
                worker_id=worker_id,
                now=now,
                lease_seconds=30,
                provider_name="memory_test",
            )
            == 1
        )
    recipient = _reload(env, delivery_id).recipient_user_id
    transport.send(
        _message_for(env, delivery_id=delivery_id, recipient_user_id=recipient)
    )
    assert len(transport.sent) == 1
    _run_delivery(env, _capture(env), now=now + timedelta(seconds=120))
    assert _reload(env, delivery_id).status == channels.STATUS_UNKNOWN
    return delivery_id


def _message_for(env: dict[str, Any], *, delivery_id: str, recipient_user_id: str) -> Any:
    from app.services.email_transport import EmailMessageData

    with Session(env["engine"]) as session:
        user = session.get(User, recipient_user_id)
        assert user is not None
    return EmailMessageData(
        to_address=user.email,
        to_display_name=user.display_name,
        subject="Notification",
        text_body="body",
        idempotency_key=f"<{delivery_id}@cat.example.org>",
    )


def test_confirm_delivered_resolution_is_audited_and_sends_nothing(env: dict[str, Any]) -> None:
    delivery_id = _unconfirmed_delivery(env, worker_id="confirm-a")
    transport = _capture(env)
    res = env["client"].post(
        f"/api/v1/notifications/operations/deliveries/{delivery_id}/resolve",
        headers=env["admin"],
        json={"resolution": "confirm_delivered", "reason": "Mail server log shows the message."},
    )
    assert res.status_code == 200, res.text
    assert res.json()["resolution"] == "confirm_delivered"
    assert res.json()["requeued"] is False
    row = _reload(env, delivery_id)
    assert row.status == channels.STATUS_DELIVERED
    assert row.delivered_at is not None
    assert transport.sent == []
    with Session(env["engine"]) as session:
        audit = session.scalar(
            select(AuditEvent).where(
                AuditEvent.action == "notification.delivery_reconciled",
                AuditEvent.entity_id == delivery_id,
            )
        )
    assert audit is not None
    assert audit.metadata_json["resolution"] == "confirm_delivered"
    assert audit.metadata_json["duplicate_risk_accepted"] is False
    assert audit.actor_id == env["user_ids"]["admin@tmu.local"]


def test_requeue_resolution_records_the_duplicate_risk_and_can_resend(env: dict[str, Any]) -> None:
    delivery_id = _unconfirmed_delivery(env, worker_id="requeue-a")
    res = env["client"].post(
        f"/api/v1/notifications/operations/deliveries/{delivery_id}/resolve",
        headers=env["admin"],
        json={"resolution": "requeue", "reason": "Recipient confirms nothing arrived."},
    )
    assert res.status_code == 200, res.text
    assert res.json()["requeued"] is True
    with Session(env["engine"]) as session:
        audit = session.scalar(
            select(AuditEvent).where(
                AuditEvent.action == "notification.delivery_reconciled",
                AuditEvent.entity_id == delivery_id,
            )
        )
    assert audit is not None
    # The duplicate risk is recorded, not hidden: the operator knowingly allowed a second send.
    assert audit.metadata_json["duplicate_risk_accepted"] is True

    transport = _capture(env)
    _run_delivery(env, transport)
    assert len([mail for mail in transport.sent if delivery_id in mail.idempotency_key]) == 1
    row = _reload(env, delivery_id)
    assert row.status == channels.STATUS_DELIVERED
    assert row.attempt_count == 2  # history preserved: the unconfirmed attempt is still there
    assert [attempt.outcome for attempt in _attempts(env, delivery_id)] == [
        channels.OUTCOME_UNKNOWN,
        channels.OUTCOME_ACCEPTED,
    ]


def test_resolution_requires_admin_a_reason_and_an_unconfirmed_delivery(env: dict[str, Any]) -> None:
    delivery_id = _unconfirmed_delivery(env, worker_id="perm-a")
    url = f"/api/v1/notifications/operations/deliveries/{delivery_id}/resolve"

    res = env["client"].post(
        url, headers=env["pm"], json={"resolution": "confirm_delivered", "reason": "Looks fine."}
    )
    assert res.status_code == 403, res.text

    # A written reason is mandatory and enforced by the schema as well as by the service.
    res = env["client"].post(
        url, headers=env["admin"], json={"resolution": "confirm_delivered", "reason": "no"}
    )
    assert res.status_code == 422, res.text

    res = env["client"].post(
        url, headers=env["admin"], json={"resolution": "pretend_delivered", "reason": "whatever"}
    )
    assert res.status_code == 422, res.text
    assert _error_code(res) == "NOTIFICATION_DELIVERY_RETRY_REFUSED"

    res = env["client"].post(
        url, headers=env["other_admin"], json={"resolution": "confirm_delivered", "reason": "x y z"}
    )
    assert res.status_code == 404, res.text

    # A delivery that already succeeded is not resolvable, so it can never be re-sent this way.
    delivered_id = _delivery(
        env,
        _emit(env, recipient_email="reviewer@tmu.local", category="workflow_assignment"),
        channels.CHANNEL_IN_APP,
    ).id
    res = env["client"].post(
        f"/api/v1/notifications/operations/deliveries/{delivered_id}/resolve",
        headers=env["admin"],
        json={"resolution": "requeue", "reason": "Please send it again."},
    )
    assert res.status_code == 409, res.text
    assert _error_code(res) == "NOTIFICATION_DELIVERY_RETRY_REFUSED"


def test_operations_health_surfaces_unconfirmed_deliveries(env: dict[str, Any]) -> None:
    _unconfirmed_delivery(env, worker_id="health-a")
    res = env["client"].get("/api/v1/notifications/operations/health", headers=env["admin"])
    assert res.status_code == 200, res.text
    payload = res.json()
    assert payload["counts"]["needs_reconciliation"] >= 1
    assert any("at-least-once" in limitation for limitation in payload["limitations"])


# ══════════════════════════════════════════════════════════════════════════════
# P1-D — no notification text reaches an email, and the guard is an allowlist
# ══════════════════════════════════════════════════════════════════════════════


def _deliver_and_capture(env: dict[str, Any], notification_id: str) -> CapturedEmail:
    transport = _capture(env)
    _run_delivery(env, transport)
    delivery = _delivery(env, notification_id, channels.CHANNEL_EMAIL)
    matches = [mail for mail in transport.sent if delivery.id in mail.idempotency_key]
    assert len(matches) == 1, [mail.subject for mail in transport.sent]
    return matches[0]


def test_generic_email_never_carries_notification_text(env: dict[str, Any]) -> None:
    env["client"].put(
        "/api/v1/notifications/preferences", headers=env["reviewer"], json={"email_enabled": True}
    )
    notification_id = _emit(
        env,
        recipient_email="reviewer@tmu.local",
        kind="system",
        category="system",
        title=f"Notice {CONFIDENTIAL_SOURCE}",
        body=f"{CONFIDENTIAL_SOURCE} / {CONFIDENTIAL_TARGET}",
        link_path="/notifications",
    )
    mail = _deliver_and_capture(env, notification_id)
    assert CONFIDENTIAL_SOURCE not in mail.subject
    assert CONFIDENTIAL_SOURCE not in mail.text_body
    assert CONFIDENTIAL_TARGET not in mail.text_body
    # It still says something useful and points at the authenticated workspace.
    assert "Platform notices" in mail.text_body
    assert f"{BASE_URL}/notifications" in mail.text_body


def test_security_email_never_carries_notification_text(env: dict[str, Any]) -> None:
    env["client"].put(
        "/api/v1/notifications/preferences", headers=env["reviewer"], json={"email_enabled": True}
    )
    notification_id = _emit(
        env,
        recipient_email="reviewer@tmu.local",
        kind="security",
        category="security",
        title=f"Security {CONFIDENTIAL_SOURCE}",
        body=f"{CONFIDENTIAL_TARGET}",
        link_path="/settings/security",
    )
    mail = _deliver_and_capture(env, notification_id)
    assert CONFIDENTIAL_SOURCE not in mail.text_body
    assert CONFIDENTIAL_TARGET not in mail.text_body
    assert CONFIDENTIAL_SOURCE not in mail.subject
    assert "security or administrative event" in mail.text_body
    assert f"{BASE_URL}/settings/security" in mail.text_body


def test_template_guard_refuses_a_value_carrying_key_and_unknown_fields() -> None:
    allowed_context = {
        "recipient_display_name": "Ada",
        "link_url": "https://cat.example.org/notifications",
    }
    # A *known-bad* key is refused even when it is not one of the historic blocklist entries.
    for context in (
        {**allowed_context, "summary": CONFIDENTIAL_SOURCE},
        {**allowed_context, "body": CONFIDENTIAL_SOURCE},
        {**allowed_context, "notification_body": CONFIDENTIAL_SOURCE},
        {**allowed_context, "translation_memory": CONFIDENTIAL_SOURCE},
        {**allowed_context, "project_name": "ok", "unexpected_field": CONFIDENTIAL_SOURCE},
    ):
        with pytest.raises(templates.TemplateContextRefused):
            templates.render_notification_email(
                template_key=channels.template_key_for_category("system"),
                template_version=1,
                context=context,
                locale="en-US",
            )


def test_worker_forwards_no_free_text_into_the_template_context() -> None:
    """The guard is the second line of defence: the worker must not build a context with text at all."""
    from app.db.models import Notification as NotificationModel

    notification = NotificationModel(
        id="n1",
        organisation_id="o1",
        recipient_user_id="u1",
        kind="system",
        title=CONFIDENTIAL_SOURCE,
        body=CONFIDENTIAL_TARGET,
        link_path="/notifications",
        category="system",
    )
    user = User(
        id="u1",
        organisation_id="o1",
        email="someone@tmu.local",
        display_name="Someone",
        role="reviewer",
        password_hash="x",
        is_active=True,
    )
    delivery = NotificationDelivery(
        id="d1",
        organisation_id="o1",
        notification_id="n1",
        recipient_user_id="u1",
        channel=channels.CHANNEL_EMAIL,
        category="system",
        template_key=channels.template_key_for_category("system"),
        template_version=1,
    )
    context = notification_worker._template_context(
        delivery=delivery,
        notification=notification,
        recipient=user,
        settings=Settings(environment="development"),
    )
    assert set(context).issubset(templates.ALLOWED_CONTEXT_KEYS)
    rendered = templates.render_notification_email(
        template_key=delivery.template_key,
        template_version=delivery.template_version,
        context=context,
        locale="en-US",
    )
    assert CONFIDENTIAL_TARGET not in rendered.text_body
    assert CONFIDENTIAL_SOURCE not in rendered.text_body
    assert CONFIDENTIAL_SOURCE not in rendered.subject
