"""Phase 19 — durable, run-once notification delivery worker.

Model
-----
The database *is* the queue: the outbox rows written by :mod:`app.services.notification_outbox` are the
work items. One invocation of :func:`run_once` performs

1. **claim** — take a bounded batch of due deliveries. PostgreSQL uses
   ``SELECT … FOR UPDATE SKIP LOCKED`` so concurrent runners skip each other's rows instead of
   duplicating work; SQLite uses a guarded ``UPDATE … WHERE id = ? AND (lease is free or expired)`` with
   a ``rowcount == 1`` check. Both paths set ``lease_owner``/``lease_expires_at``, so a process killed
   mid-attempt leaves a lease that simply expires and is re-claimable with its attempt count intact.
2. **deliver** — one transaction per delivery, so a poisoned row cannot roll back a batch.
3. **summarise** — write a ``notification_delivery_runs`` row with truthful counters.

Honesty rules baked into this module
------------------------------------
* A message is ``delivered`` **only** when the transport reported that it accepted the message. A row
  that is merely queued stays ``pending``; a row whose transport is not configured stays ``pending``
  and is counted as ``deferred`` — it is never marked delivered, never failed, and never silently
  dropped.
* Terminal statuses (``delivered``/``failed``/``suppressed``) are excluded from the claim query, so a
  successful delivery can never be sent again, and retrying a failure can never duplicate a send.
* Only a sanitised exception **class** is persisted or logged. No recipient address, subject, body,
  SMTP banner or credential is written anywhere.
* Preferences are evaluated at delivery time. A suppressed delivery is recorded as ``suppressed`` with
  an attempt row, so "we deliberately did not send this" is evidence rather than an absence.
"""

from __future__ import annotations

import argparse
import logging
import sys
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import and_, or_, select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import (
    Notification,
    NotificationDelivery,
    NotificationDeliveryAttempt,
    NotificationDeliveryRun,
    User,
    ensure_utc,
    utcnow,
)
from app.domain import notification_channels as channels
from app.domain import notification_templates as templates
from app.services import email_transport as transport_module
from app.services import notification_outbox as outbox
from app.services.email_transport import EmailMessageData, EmailTransport

logger = logging.getLogger("app.services.notification_worker")

LEASE_STATUSES = channels.CLAIMABLE_STATUSES
DEFAULT_BATCH_SIZE = 100
MAX_BATCH_SIZE = 1000

#: Preferences page size when building a digest group is bounded by the claim batch, so this exists
#: only to cap the number of rows folded into a single email.
MAX_DIGEST_ITEMS = 50


class DeliveryRunSummary:
    """Truthful counters for one invocation. Every number is observed, never inferred."""

    __slots__ = (
        "run_id",
        "worker_id",
        "status",
        "transport_backend",
        "email_configured",
        "claimed",
        "delivered",
        "suppressed",
        "deferred",
        "retried",
        "failed",
        "skipped",
        "error_class",
        "started_at",
        "finished_at",
        "duration_ms",
        "organisations",
    )

    def __init__(self, *, run_id: str, worker_id: str, started_at: datetime) -> None:
        self.run_id = run_id
        self.worker_id = worker_id
        self.status = "running"
        self.transport_backend = ""
        self.email_configured = False
        self.claimed = 0
        self.delivered = 0
        self.suppressed = 0
        self.deferred = 0
        self.retried = 0
        self.failed = 0
        self.skipped = 0
        self.error_class = ""
        self.started_at = started_at
        self.finished_at: datetime | None = None
        self.duration_ms = 0
        self.organisations: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "worker_id": self.worker_id,
            "status": self.status,
            "transport_backend": self.transport_backend,
            "email_configured": self.email_configured,
            "claimed": self.claimed,
            "delivered": self.delivered,
            "suppressed": self.suppressed,
            "deferred": self.deferred,
            "retried": self.retried,
            "failed": self.failed,
            "skipped": self.skipped,
            "error_class": self.error_class,
            "organisations": len(self.organisations),
            "started_at": self.started_at.isoformat(),
            "finished_at": (self.finished_at or self.started_at).isoformat(),
            "duration_ms": self.duration_ms,
        }


def _now() -> datetime:
    return utcnow()


def sanitize_error_class(exc: BaseException) -> str:
    """Only the exception *class* — never a message, SQL fragment, address or server banner."""
    return type(exc).__name__[:120]


def effective_max_attempts(delivery: NotificationDelivery, settings: Settings) -> int:
    """Per-row budget wins when an operator raised it; ``0`` means the deployment policy."""
    row_value = int(delivery.max_attempts or 0)
    if row_value > 0:
        return row_value
    return max(1, int(settings.notification_delivery_max_attempts))


# ══════════════════════════════════════════════════════════════════════════════
# Claiming
# ══════════════════════════════════════════════════════════════════════════════


def _due_condition(now: datetime):
    return and_(
        NotificationDelivery.status.in_(tuple(LEASE_STATUSES)),
        NotificationDelivery.next_attempt_at <= now,
        or_(
            NotificationDelivery.lease_expires_at.is_(None),
            NotificationDelivery.lease_expires_at <= now,
        ),
    )


def claim_deliveries(
    session: Session,
    *,
    worker_id: str,
    now: datetime,
    batch_size: int,
    organisation_id: str | None = None,
    lease_ttl_seconds: int = 120,
) -> list[str]:
    """Claim a bounded batch of due deliveries (disjoint across workers, recoverable when abandoned)."""
    dialect = session.get_bind().dialect.name
    stmt = select(NotificationDelivery.id).where(_due_condition(now))
    if organisation_id:
        stmt = stmt.where(NotificationDelivery.organisation_id == organisation_id)
    stmt = stmt.order_by(
        NotificationDelivery.next_attempt_at.asc(), NotificationDelivery.id.asc()
    ).limit(batch_size)
    if dialect == "postgresql":
        # Locked rows are skipped, not waited on: a competing runner takes the next batch instead of
        # blocking this one.
        stmt = stmt.with_for_update(skip_locked=True)
    candidate_ids = list(session.scalars(stmt).all())
    if not candidate_ids:
        return []
    expiry = now + timedelta(seconds=max(5, int(lease_ttl_seconds)))
    claimed: list[str] = []
    for delivery_id in candidate_ids:
        result = session.execute(
            update(NotificationDelivery)
            .where(
                NotificationDelivery.id == delivery_id,
                NotificationDelivery.status.in_(tuple(LEASE_STATUSES)),
                NotificationDelivery.next_attempt_at <= now,
                or_(
                    NotificationDelivery.lease_expires_at.is_(None),
                    NotificationDelivery.lease_expires_at <= now,
                ),
            )
            .values(
                status=channels.STATUS_PROCESSING,
                lease_owner=worker_id,
                lease_expires_at=expiry,
                updated_at=now,
            )
        )
        if result.rowcount == 1:
            claimed.append(delivery_id)
    session.commit()
    return claimed


def release_lease(
    session: Session, delivery: NotificationDelivery, *, worker_id: str, now: datetime
) -> None:
    """Return a row to the queue without consuming an attempt (deferral / unconfigured transport)."""
    if delivery.lease_owner not in (None, worker_id):
        return
    delivery.status = (
        channels.STATUS_RETRYABLE_FAILED
        if int(delivery.attempt_count or 0) > 0
        else channels.STATUS_PENDING
    )
    delivery.lease_owner = None
    delivery.lease_expires_at = None
    delivery.updated_at = now


# ══════════════════════════════════════════════════════════════════════════════
# Attempt bookkeeping
# ══════════════════════════════════════════════════════════════════════════════


def begin_attempt(delivery: NotificationDelivery) -> int:
    """Consume one attempt: increment the counter and return the attempt number to record.

    Every path that appends an attempt row goes through this, so attempt numbers are strictly
    increasing and ``(delivery_id, attempt_number)`` can never collide — including when a suppressed
    delivery follows a retried one.
    """
    delivery.attempt_count = int(delivery.attempt_count or 0) + 1
    return delivery.attempt_count


def record_attempt(
    session: Session,
    *,
    delivery: NotificationDelivery,
    outcome: str,
    error_class: str,
    provider_name: str,
    provider_message_id: str,
    started_at: datetime,
    finished_at: datetime,
    retry_delay_seconds: int = 0,
) -> NotificationDeliveryAttempt:
    """Append one immutable attempt row. ``(delivery_id, attempt_number)`` is unique."""
    attempt = NotificationDeliveryAttempt(
        organisation_id=delivery.organisation_id,
        delivery_id=delivery.id,
        attempt_number=max(1, int(delivery.attempt_count or 1)),
        channel=delivery.channel,
        outcome=outcome,
        error_class=error_class[:120],
        provider_name=provider_name[:32],
        provider_message_id=provider_message_id[:255],
        retry_delay_seconds=max(0, int(retry_delay_seconds)),
        started_at=started_at,
        finished_at=finished_at,
        duration_ms=max(0, int((finished_at - started_at).total_seconds() * 1000)),
        created_at=finished_at,
    )
    session.add(attempt)
    return attempt


# ══════════════════════════════════════════════════════════════════════════════
# Processing one delivery
# ══════════════════════════════════════════════════════════════════════════════


@dataclass
class DeliveryOutcome:
    kind: str  # delivered | suppressed | retried | failed | skipped | deferred
    error_class: str = ""


def _link_url(settings: Settings, link_path: str | None) -> str:
    base = settings.email_link_base()
    if not base:
        return ""
    path = (link_path or "/dashboard").strip() or "/dashboard"
    if not path.startswith("/"):
        path = f"/{path}"
    return f"{base}{path}"


def _template_context(
    *,
    delivery: NotificationDelivery,
    notification: Notification,
    recipient: User,
    instance_meta: dict[str, Any],
    settings: Settings,
) -> dict[str, Any]:
    """Minimum necessary metadata for an email — never source, target or segment content."""
    context: dict[str, Any] = {
        "recipient_display_name": recipient.display_name,
        "category": delivery.category,
        "category_label": channels.category_spec(delivery.category).label,
        "title": notification.title,
        "summary": "",
        "link_url": _link_url(settings, notification.link_path),
        "preferences_url": _link_url(settings, "/settings/notifications"),
        "app_name": "TMU VeritasCAT",
    }
    context.update({k: v for k, v in instance_meta.items() if v is not None})
    return context


def _assert_recipient_binding(
    delivery: NotificationDelivery, *, notification: Notification | None, recipient: User | None
) -> str:
    """Return an error class when the delivery cannot legitimately be sent, else ``""``.

    Binding checks make recipient substitution and cross-organisation delivery structurally
    impossible: the delivery, the notification and the user must all agree on organisation *and* user.
    """
    if notification is None:
        return "notification_missing"
    if recipient is None:
        return "recipient_missing"
    if notification.organisation_id != delivery.organisation_id:
        return "notification_org_mismatch"
    if notification.recipient_user_id != delivery.recipient_user_id:
        return "notification_recipient_mismatch"
    if recipient.organisation_id != delivery.organisation_id:
        return "recipient_org_mismatch"
    if not recipient.is_active:
        return "recipient_inactive"
    if recipient.role not in channels.EMAIL_ELIGIBLE_ROLES:
        return "recipient_role_not_email_eligible"
    return ""


def process_delivery(
    session: Session,
    *,
    delivery_id: str,
    worker_id: str,
    now: datetime,
    settings: Settings,
    transport: EmailTransport,
) -> DeliveryOutcome:
    """Attempt one claimed delivery in its own transaction."""
    delivery = session.get(NotificationDelivery, delivery_id)
    if delivery is None:
        session.rollback()
        return DeliveryOutcome(kind="skipped")
    if delivery.lease_owner not in (None, worker_id):
        session.rollback()
        return DeliveryOutcome(kind="skipped")
    if delivery.status in channels.TERMINAL_STATUSES:
        # Already resolved (a concurrent runner finished it, or an operator retried and won).
        session.rollback()
        return DeliveryOutcome(kind="skipped")

    notification = session.get(Notification, delivery.notification_id)
    recipient = session.get(User, delivery.recipient_user_id)
    preferences = outbox.effective_preferences(
        session,
        organisation_id=delivery.organisation_id,
        user_id=delivery.recipient_user_id,
    )

    binding_error = _assert_recipient_binding(
        delivery, notification=notification, recipient=recipient
    )
    if notification is None or recipient is None:
        # Nothing can be delivered for a record that no longer resolves: terminal, visible, honest.
        _fail_terminal(
            session,
            delivery,
            worker_id=worker_id,
            now=now,
            error_class=binding_error or "binding_unresolved",
            provider_name=transport.backend_name,
        )
        return DeliveryOutcome(kind="failed", error_class=binding_error or "binding_unresolved")

    channel = delivery.channel

    # ── Preference evaluation at delivery time ───────────────────────────────
    if channel == channels.CHANNEL_EMAIL and binding_error:
        _fail_terminal(
            session,
            delivery,
            worker_id=worker_id,
            now=now,
            error_class=binding_error,
            provider_name=transport.backend_name,
        )
        return DeliveryOutcome(kind="failed", error_class=binding_error)
    if not preferences.allows(delivery.category, channel):
        _suppress(session, delivery, worker_id=worker_id, now=now, reason="preference_disabled")
        return DeliveryOutcome(kind="suppressed")

    # ── In-app: the notification row *is* the delivery ───────────────────────
    if channel == channels.CHANNEL_IN_APP:
        begin_attempt(delivery)
        delivery.status = channels.STATUS_DELIVERED
        delivery.delivered_at = delivery.delivered_at or now
        delivery.lease_owner = None
        delivery.lease_expires_at = None
        delivery.updated_at = now
        record_attempt(
            session,
            delivery=delivery,
            outcome=channels.OUTCOME_ACCEPTED,
            error_class="",
            provider_name=outbox.IN_APP_PROVIDER,
            provider_message_id="",
            started_at=now,
            finished_at=now,
        )
        session.commit()
        return DeliveryOutcome(kind="delivered")

    if preferences.uses_digest(delivery.category):
        digest_due = ensure_utc(delivery.created_at) + timedelta(
            seconds=int(preferences.digest_window_seconds)
        )
        if digest_due > now:
            # One forward move to a *fixed* instant derived from the row itself, so a row cannot creep
            # forward indefinitely each time it is looked at.
            delivery.next_attempt_at = digest_due
            release_lease(session, delivery, worker_id=worker_id, now=now)
            session.commit()
            return DeliveryOutcome(kind="deferred", error_class="digest_window")

    # ── Email ────────────────────────────────────────────────────────────────
    if not transport.is_available() or not settings.email_link_base():
        # Fail closed and stay queued: no attempt is consumed, nothing is marked delivered, and the run
        # summary reports the deferral so an operator sees "queued, not configured".
        release_lease(session, delivery, worker_id=worker_id, now=now)
        session.commit()
        return DeliveryOutcome(kind="deferred", error_class="email_not_configured")

    max_attempts = effective_max_attempts(delivery, settings)
    if int(delivery.attempt_count or 0) + 1 > max_attempts:
        begin_attempt(delivery)
        _fail_terminal(
            session,
            delivery,
            worker_id=worker_id,
            now=now,
            error_class="max_attempts_exceeded",
            provider_name=transport.backend_name,
        )
        return DeliveryOutcome(kind="failed", error_class="max_attempts_exceeded")

    # ── Digest: one email for several held notifications ──────────────────────
    if preferences.uses_digest(delivery.category):
        group = _digest_group(
            session,
            delivery=delivery,
            worker_id=worker_id,
            now=now,
            settings=settings,
        )
        if len(group) > 1:
            return _send_digest(
                session,
                group=group,
                recipient=recipient,
                worker_id=worker_id,
                now=now,
                settings=settings,
                transport=transport,
            )

    attempt_number = begin_attempt(delivery)
    rendered = None
    context = _template_context(
        delivery=delivery,
        notification=notification,
        recipient=recipient,
        instance_meta=_delivery_metadata(notification),
        settings=settings,
    )
    try:
        rendered = templates.render_notification_email(
            template_key=delivery.template_key or channels.template_key_for_category(delivery.category),
            template_version=int(delivery.template_version or 1),
            context=context,
            locale=recipient.locale_preference,
        )
    except templates.NotificationTemplateError as exc:
        # A missing or refused template is an operator/development defect: terminal, never retried with
        # a different (guessed) message.
        error_class = sanitize_error_class(exc)
        record_attempt(
            session,
            delivery=delivery,
            outcome=channels.OUTCOME_TERMINAL_FAILURE,
            error_class=error_class,
            provider_name="template",
            provider_message_id="",
            started_at=now,
            finished_at=now,
        )
        _fail_terminal(
            session,
            delivery,
            worker_id=worker_id,
            now=now,
            error_class=error_class,
            provider_name="template",
            attempt_already_recorded=True,
        )
        return DeliveryOutcome(kind="failed", error_class=error_class)

    message = EmailMessageData(
        to_address=recipient.email,
        to_display_name=recipient.display_name,
        subject=rendered.subject,
        text_body=rendered.text_body,
        idempotency_key=f"<{delivery.id}@{_message_id_domain(settings)}>",
    )
    started_at = utcnow()
    try:
        result = transport.send(message)
    except transport_module.EmailTransportUnavailable as exc:
        # Losing the transport between the availability check and the send is a configuration problem,
        # not a failed attempt: release the lease and keep the message queued.
        delivery.attempt_count = max(0, attempt_number - 1)
        release_lease(session, delivery, worker_id=worker_id, now=now)
        session.commit()
        return DeliveryOutcome(kind="deferred", error_class=sanitize_error_class(exc))
    except Exception as exc:  # noqa: BLE001 - sanitised and turned into a retryable failure
        result = transport_module.EmailSendResult(
            outcome=transport_module.OUTCOME_RETRYABLE,
            provider_name=transport.backend_name,
            error_class=sanitize_error_class(exc),
        )
    finished_at = utcnow()

    if result.accepted:
        delivery.status = channels.STATUS_DELIVERED
        delivery.delivered_at = now
        delivery.provider_message_id = result.provider_message_id[:255]
        delivery.last_error_class = ""
        delivery.last_error_at = None
        delivery.lease_owner = None
        delivery.lease_expires_at = None
        delivery.updated_at = now
        record_attempt(
            session,
            delivery=delivery,
            outcome=channels.OUTCOME_ACCEPTED,
            error_class="",
            provider_name=result.provider_name,
            provider_message_id=result.provider_message_id,
            started_at=started_at,
            finished_at=finished_at,
        )
        session.commit()
        return DeliveryOutcome(kind="delivered")

    retryable = result.retryable
    if retryable and attempt_number < max_attempts:
        delay = outbox.backoff_seconds(
            attempt_number,
            base_seconds=int(settings.notification_delivery_retry_base_seconds),
            max_seconds=int(settings.notification_delivery_retry_max_seconds),
            jitter_ratio=float(settings.notification_delivery_jitter_ratio),
            seed=delivery.id,
        )
        delivery.status = channels.STATUS_RETRYABLE_FAILED
        delivery.last_error_class = result.error_class[:120]
        delivery.last_error_at = now
        delivery.next_attempt_at = now + timedelta(seconds=delay)
        delivery.lease_owner = None
        delivery.lease_expires_at = None
        delivery.updated_at = now
        record_attempt(
            session,
            delivery=delivery,
            outcome=channels.OUTCOME_RETRYABLE_FAILURE,
            error_class=result.error_class,
            provider_name=result.provider_name,
            provider_message_id=result.provider_message_id,
            started_at=started_at,
            finished_at=finished_at,
            retry_delay_seconds=delay,
        )
        session.commit()
        return DeliveryOutcome(kind="retried", error_class=result.error_class)

    # Permanent, or the budget is exhausted: terminal. The attempt row records which.
    record_attempt(
        session,
        delivery=delivery,
        outcome=channels.OUTCOME_TERMINAL_FAILURE,
        error_class=result.error_class,
        provider_name=result.provider_name,
        provider_message_id=result.provider_message_id,
        started_at=started_at,
        finished_at=finished_at,
    )
    _fail_terminal(
        session,
        delivery,
        worker_id=worker_id,
        now=now,
        error_class=result.error_class or "delivery_failed",
        provider_name=result.provider_name,
        attempt_already_recorded=True,
    )
    return DeliveryOutcome(kind="failed", error_class=result.error_class or "delivery_failed")


def _digest_group(
    session: Session,
    *,
    delivery: NotificationDelivery,
    worker_id: str,
    now: datetime,
    settings: Settings,
) -> list[NotificationDelivery]:
    """Other digest-eligible deliveries this worker holds for the same recipient, due now.

    Only rows **already claimed by this runner** are considered, so a digest can never include a row
    another runner is concurrently sending, and a batch is never counted twice. A large volume may
    therefore produce more than one digest email in a window — stated in the operations guide.
    """
    rows = list(
        session.scalars(
            select(NotificationDelivery).where(
                NotificationDelivery.organisation_id == delivery.organisation_id,
                NotificationDelivery.recipient_user_id == delivery.recipient_user_id,
                NotificationDelivery.channel == channels.CHANNEL_EMAIL,
                NotificationDelivery.status == channels.STATUS_PROCESSING,
                NotificationDelivery.lease_owner == worker_id,
                NotificationDelivery.next_attempt_at <= now,
            ).order_by(NotificationDelivery.created_at.asc())
        ).all()
    )
    preferences = outbox.effective_preferences(
        session,
        organisation_id=delivery.organisation_id,
        user_id=delivery.recipient_user_id,
    )
    eligible: list[NotificationDelivery] = []
    for row in rows:
        if not preferences.uses_digest(row.category):
            continue
        if int(row.attempt_count or 0) + 1 > effective_max_attempts(row, settings):
            continue
        eligible.append(row)
        if len(eligible) >= MAX_DIGEST_ITEMS:
            break
    # The current delivery must be part of its own group, even if the bound truncated it.
    if delivery not in eligible:
        eligible.insert(0, delivery)
    return eligible


def _send_digest(
    session: Session,
    *,
    group: list[NotificationDelivery],
    recipient: User,
    worker_id: str,
    now: datetime,
    settings: Settings,
    transport: EmailTransport,
) -> DeliveryOutcome:
    """Send one digest email covering ``group`` and record an attempt for every member."""
    started_at = utcnow()
    items: list[dict[str, str]] = []
    for row in group:
        notification = session.get(Notification, row.notification_id)
        items.append(
            {
                "category_label": channels.category_spec(row.category).label,
                "title": (notification.title if notification is not None else "")[:200],
            }
        )
    rendered = templates.render_digest(
        items=items,
        context={
            "recipient_display_name": recipient.display_name,
            "link_url": _link_url(settings, "/notifications"),
            "preferences_url": _link_url(settings, "/settings/notifications"),
            "app_name": "TMU VeritasCAT",
        },
        locale=recipient.locale_preference,
    )
    message = EmailMessageData(
        to_address=recipient.email,
        to_display_name=recipient.display_name,
        subject=rendered.subject,
        text_body=rendered.text_body,
        idempotency_key=f"<digest-{group[0].id}@{_message_id_domain(settings)}>",
    )
    try:
        result = transport.send(message)
    except transport_module.EmailTransportUnavailable as exc:
        for row in group:
            release_lease(session, row, worker_id=worker_id, now=now)
        session.commit()
        return DeliveryOutcome(kind="deferred", error_class=sanitize_error_class(exc))
    except Exception as exc:  # noqa: BLE001 - sanitised and turned into a retryable failure
        result = transport_module.EmailSendResult(
            outcome=transport_module.OUTCOME_RETRYABLE,
            provider_name=transport.backend_name,
            error_class=sanitize_error_class(exc),
        )
    finished_at = utcnow()

    if result.accepted:
        for row in group:
            begin_attempt(row)
            row.status = channels.STATUS_DELIVERED
            row.delivered_at = now
            row.provider_message_id = result.provider_message_id[:255]
            row.last_error_class = ""
            row.last_error_at = None
            row.lease_owner = None
            row.lease_expires_at = None
            row.updated_at = now
            record_attempt(
                session,
                delivery=row,
                outcome=channels.OUTCOME_ACCEPTED,
                error_class="",
                provider_name="digest",
                provider_message_id=result.provider_message_id,
                started_at=started_at,
                finished_at=finished_at,
            )
        session.commit()
        return DeliveryOutcome(kind="delivered")

    retryable = result.retryable
    for row in group:
        attempt_number = begin_attempt(row)
        limit = effective_max_attempts(row, settings)
        if retryable and attempt_number < limit:
            delay = outbox.backoff_seconds(
                attempt_number,
                base_seconds=int(settings.notification_delivery_retry_base_seconds),
                max_seconds=int(settings.notification_delivery_retry_max_seconds),
                jitter_ratio=float(settings.notification_delivery_jitter_ratio),
                seed=row.id,
            )
            row.status = channels.STATUS_RETRYABLE_FAILED
            row.last_error_class = result.error_class[:120]
            row.last_error_at = now
            row.next_attempt_at = now + timedelta(seconds=delay)
            row.lease_owner = None
            row.lease_expires_at = None
            row.updated_at = now
            record_attempt(
                session,
                delivery=row,
                outcome=channels.OUTCOME_RETRYABLE_FAILURE,
                error_class=result.error_class,
                provider_name="digest",
                provider_message_id="",
                started_at=started_at,
                finished_at=finished_at,
                retry_delay_seconds=delay,
            )
            continue
        record_attempt(
            session,
            delivery=row,
            outcome=channels.OUTCOME_TERMINAL_FAILURE,
            error_class=result.error_class,
            provider_name="digest",
            provider_message_id="",
            started_at=started_at,
            finished_at=finished_at,
        )
        _fail_terminal(
            session,
            row,
            worker_id=worker_id,
            now=now,
            error_class=result.error_class or "delivery_failed",
            provider_name="digest",
            attempt_already_recorded=True,
        )
    session.commit()
    return DeliveryOutcome(
        kind="retried" if retryable else "failed", error_class=result.error_class
    )


def _delivery_metadata(notification: Notification) -> dict[str, Any]:
    """Metadata safe to include in an email, taken from the notification body itself.

    The notification body is written by the platform's own services and contains project/stage labels
    and state names only (Phase 17/18 invariant). It is passed through as ``summary`` so a generic
    template still says something useful without reading any document content.
    """
    return {"summary": (notification.body or "").strip()[:400]}


def _message_id_domain(settings: Settings) -> str:
    base = settings.email_link_base()
    host = ""
    if base.startswith("https://"):
        host = base[len("https://") :].split("/")[0]
    elif base.startswith("http://"):
        host = base[len("http://") :].split("/")[0]
    return host or "tmu-cat.local"


def _suppress(
    session: Session,
    delivery: NotificationDelivery,
    *,
    worker_id: str,
    now: datetime,
    reason: str,
) -> None:
    # A suppression is a *recorded outcome*, so it takes an attempt number: the history then says
    # "attempt N was not sent because a preference disabled it" instead of leaving a silent gap.
    begin_attempt(delivery)
    delivery.status = channels.STATUS_SUPPRESSED
    delivery.suppressed_reason = reason[:64]
    delivery.lease_owner = None
    delivery.lease_expires_at = None
    delivery.updated_at = now
    record_attempt(
        session,
        delivery=delivery,
        outcome=channels.OUTCOME_SUPPRESSED,
        error_class=reason,
        provider_name="preferences",
        provider_message_id="",
        started_at=now,
        finished_at=now,
    )
    session.commit()


def _fail_terminal(
    session: Session,
    delivery: NotificationDelivery,
    *,
    worker_id: str,
    now: datetime,
    error_class: str,
    provider_name: str,
    attempt_already_recorded: bool = False,
) -> None:
    if not attempt_already_recorded:
        begin_attempt(delivery)
        record_attempt(
            session,
            delivery=delivery,
            outcome=channels.OUTCOME_TERMINAL_FAILURE,
            error_class=error_class,
            provider_name=provider_name,
            provider_message_id="",
            started_at=now,
            finished_at=now,
        )
    delivery.status = channels.STATUS_FAILED
    delivery.last_error_class = error_class[:120]
    delivery.last_error_at = now
    delivery.lease_owner = None
    delivery.lease_expires_at = None
    delivery.updated_at = now
    session.commit()


# ══════════════════════════════════════════════════════════════════════════════
# One run
# ══════════════════════════════════════════════════════════════════════════════


def _organisation_scope(
    session_factory: Callable[[], Session],
    *,
    organisation_id: str | None,
    max_organisations: int,
) -> list[str]:
    if organisation_id:
        return [organisation_id]
    with session_factory() as session:
        rows = list(
            session.scalars(
                select(NotificationDelivery.organisation_id)
                .where(NotificationDelivery.status.in_(tuple(LEASE_STATUSES)))
                .group_by(NotificationDelivery.organisation_id)
                .order_by(NotificationDelivery.organisation_id)
            ).all()
        )
    if max_organisations and max_organisations > 0:
        return rows[: int(max_organisations)]
    return rows


def run_once(
    session_factory: Callable[[], Session],
    settings: Settings,
    *,
    transport: EmailTransport | None = None,
    worker_id: str | None = None,
    organisation_id: str | None = None,
    batch_size: int | None = None,
    max_organisations: int = 0,
    now_fn: Callable[[], datetime] = _now,
    mode: str = "once",
) -> DeliveryRunSummary:
    """Perform exactly one bounded delivery pass and return its truthful summary."""
    worker_id = worker_id or f"delivery-{uuid.uuid4().hex[:12]}"
    resolved_batch = max(
        1,
        min(
            int(batch_size or settings.notification_delivery_batch_size or DEFAULT_BATCH_SIZE),
            MAX_BATCH_SIZE,
        ),
    )
    resolved_transport = transport if transport is not None else transport_module.create_email_transport(settings)
    now = ensure_utc(now_fn()) or utcnow()
    summary = DeliveryRunSummary(
        run_id=str(uuid.uuid4()), worker_id=worker_id, started_at=now
    )
    summary.transport_backend = resolved_transport.backend_name
    summary.email_configured = bool(resolved_transport.is_available() and settings.email_link_base())

    with session_factory() as session:
        session.add(
            NotificationDeliveryRun(
                id=summary.run_id,
                organisation_id=organisation_id,
                worker_id=worker_id,
                mode=mode,
                status="running",
                transport_backend=summary.transport_backend,
                email_configured=summary.email_configured,
                batch_size=resolved_batch,
                started_at=now,
            )
        )
        session.commit()

    try:
        organisation_ids = _organisation_scope(
            session_factory,
            organisation_id=organisation_id,
            max_organisations=max_organisations,
        )
        summary.organisations = tuple(organisation_ids)
        for org_id in organisation_ids:
            with session_factory() as session:
                claimed_ids = claim_deliveries(
                    session,
                    worker_id=worker_id,
                    now=now,
                    batch_size=resolved_batch,
                    organisation_id=org_id,
                    lease_ttl_seconds=int(settings.notification_delivery_lease_seconds),
                )
            summary.claimed += len(claimed_ids)
            for delivery_id in claimed_ids:
                with session_factory() as session:
                    try:
                        outcome = process_delivery(
                            session,
                            delivery_id=delivery_id,
                            worker_id=worker_id,
                            now=now,
                            settings=settings,
                            transport=resolved_transport,
                        )
                    except (SQLAlchemyError, ValueError, RuntimeError, KeyError) as exc:
                        session.rollback()
                        summary.failed += 1
                        summary.error_class = summary.error_class or sanitize_error_class(exc)
                        _abandon_lease(session_factory, delivery_id, now=now)
                        continue
                if outcome.kind == "delivered":
                    summary.delivered += 1
                elif outcome.kind == "suppressed":
                    summary.suppressed += 1
                elif outcome.kind == "deferred":
                    summary.deferred += 1
                elif outcome.kind == "retried":
                    summary.retried += 1
                elif outcome.kind == "failed":
                    summary.failed += 1
                    summary.error_class = summary.error_class or outcome.error_class
                else:
                    summary.skipped += 1
        summary.status = "succeeded" if summary.failed == 0 else "failed"
    except (SQLAlchemyError, ValueError, RuntimeError) as exc:
        summary.status = "failed"
        summary.error_class = sanitize_error_class(exc)
        logger.error(
            "notification_worker.run_failed worker_id=%s error_class=%s",
            worker_id,
            summary.error_class,
        )

    summary.finished_at = ensure_utc(now_fn()) or utcnow()
    summary.duration_ms = max(
        0, int((summary.finished_at - summary.started_at).total_seconds() * 1000)
    )
    with session_factory() as session:
        run = session.get(NotificationDeliveryRun, summary.run_id)
        if run is not None:
            run.status = summary.status
            run.claimed = summary.claimed
            run.delivered = summary.delivered
            run.suppressed = summary.suppressed
            run.deferred = summary.deferred
            run.retried = summary.retried
            run.failed = summary.failed
            run.skipped = summary.skipped
            run.error_class = summary.error_class
            run.finished_at = summary.finished_at
            run.duration_ms = summary.duration_ms
            session.commit()
    return summary


def _abandon_lease(
    session_factory: Callable[[], Session], delivery_id: str, *, now: datetime
) -> None:
    """Never leave a claimed row leased by a run that crashed: clear the lease so it is re-claimable."""
    with session_factory() as session:
        session.execute(
            update(NotificationDelivery)
            .where(
                NotificationDelivery.id == delivery_id,
                NotificationDelivery.status == channels.STATUS_PROCESSING,
            )
            .values(lease_owner=None, lease_expires_at=None, updated_at=now)
        )
        session.commit()


def run_cli(argv: Sequence[str] | None = None) -> int:  # pragma: no cover - exercised via subprocess
    parser = argparse.ArgumentParser(
        description="TMU CAT Platform run-once notification delivery worker (durable outbox, no broker)"
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Perform exactly one bounded delivery pass and exit (the supported invocation).",
    )
    parser.add_argument("--batch-size", type=int, default=None)
    parser.add_argument(
        "--max-organisations",
        type=int,
        default=0,
        help="0 (default) processes every organisation with queued deliveries.",
    )
    parser.add_argument("--organisation-id", default=None)
    args = parser.parse_args(list(argv) if argv is not None else None)
    if not args.once:
        sys.stderr.write(
            "ERROR: this worker is run-once by design; pass --once. The platform provides no "
            "scheduler and this command does not start a loop.\n"
        )
        return 2

    from app.config import get_settings
    from app.db.session import DatabaseManager

    settings = get_settings()
    settings.validate_deployment_security()
    db_manager = DatabaseManager(settings)
    try:
        db_manager.initialize_for_runtime(create_tables_if_missing=False)
    except SQLAlchemyError as exc:
        sys.stderr.write(f"ERROR: database init failed ({sanitize_error_class(exc)})\n")
        return 1
    summary = run_once(
        db_manager.session_factory,
        settings,
        organisation_id=args.organisation_id,
        batch_size=args.batch_size,
        max_organisations=args.max_organisations,
    )
    logger.info("notification_worker.summary %s", summary.as_dict())
    payload = summary.as_dict()
    sys.stdout.write(
        "notification_delivery run_id={run_id} status={status} transport={transport_backend} "
        "email_configured={email_configured} claimed={claimed} delivered={delivered} "
        "suppressed={suppressed} deferred={deferred} retried={retried} failed={failed} "
        "skipped={skipped} organisations={organisations} duration_ms={duration_ms}\n".format(**payload)
    )
    return 0 if summary.status == "succeeded" else 1


__all__ = [
    "DEFAULT_BATCH_SIZE",
    "DeliveryOutcome",
    "DeliveryRunSummary",
    "claim_deliveries",
    "effective_max_attempts",
    "process_delivery",
    "record_attempt",
    "release_lease",
    "run_cli",
    "run_once",
    "sanitize_error_class",
]
