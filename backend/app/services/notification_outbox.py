"""Phase 19 — transactional notification outbox and delivery preferences.

Two responsibilities, both deliberately narrow:

1. **Enqueue.** When :func:`app.security.permissions.emit_org_notification` persists an in-app
   notification it also calls :func:`enqueue_notification_deliveries` *in the same session*. The
   notification row, the delivery ledger rows and the first attempt row therefore commit or roll back
   together: a committed notification can never lose its intended delivery, and a rollback can never
   leave an orphan delivery pointing at a notification that does not exist.

2. **Resolve preferences.** :func:`effective_preferences` turns the stored, sparse preference row (plus
   the mandatory-category policy) into a concrete decision per ``(category, channel)``. It is called by
   the *worker* at delivery time — not by the request that wrote the notification — so changing a
   preference takes effect on everything still queued, without rewriting a single notification record.

Why an ``in_app`` delivery row exists at all
--------------------------------------------
The directive requires a typed channel model with per-channel status. The in-app channel is already
delivered by the notification row itself, so its ledger row is written as ``delivered`` with an
``accepted`` attempt at enqueue time. It is *ledger*, not a second notification: nothing is duplicated
in ``notifications``, and the delivery API can still answer "was this seen in-app and was an email
attempted?" for every message.

Idempotency
-----------
``(notification_id, channel)`` is unique, and ``(organisation_id, idempotency_key)`` is unique. The key
defaults to ``<notification_id>:<channel>``; a caller that enqueues from a replayed domain event can
pass a stable key (for example ``escalation:<event_id>:<user_id>:<channel>``) and the second enqueue
becomes a no-op instead of a duplicate delivery.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import (
    Notification,
    NotificationDelivery,
    NotificationDeliveryAttempt,
    NotificationPreference,
    User,
    ensure_utc,
    utcnow,
)
from app.domain import notification_channels as channels
from app.domain.notification_templates import LATEST_VERSIONS

#: Width of ``notification_deliveries.idempotency_key`` (see migration 0032).
IDEMPOTENCY_KEY_MAX_LENGTH = 160

#: Sentinel stored in ``notification_deliveries.max_attempts`` meaning "use the deployment policy".
DEPLOYMENT_POLICY_ATTEMPTS = 0

#: Provider label recorded on the in-app attempt row (no transport is involved).
IN_APP_PROVIDER = "in_app"
#: Stored in ``suppressed_reason`` when the recipient muted the channel/category. Kept identical to
#: the reason the worker writes, so the ledger reads the same whether the decision happened at enqueue
#: or at delivery time.
PREFERENCE_SUPPRESSED_REASON = "preference_disabled"


class NotificationDeliveryError(RuntimeError):
    """Raised for impossible local states (never wraps a transport/credential detail)."""


# ══════════════════════════════════════════════════════════════════════════════
# Preferences
# ══════════════════════════════════════════════════════════════════════════════


@dataclass(frozen=True)
class EffectivePreferences:
    """Resolved delivery decision for one user. ``source``/``version`` make it auditable."""

    in_app_enabled: bool
    email_enabled: bool
    email_frequency: str
    digest_window_seconds: int
    overrides: dict[str, dict[str, bool]] = field(default_factory=dict)
    is_default: bool = True

    def allows(self, category: str, channel: str) -> bool:
        """Mandatory categories ignore every preference; everything else honours them."""
        if category in channels.MANDATORY_CATEGORIES:
            return True
        override = self.overrides.get(category) or {}
        base = self.in_app_enabled if channel == channels.CHANNEL_IN_APP else self.email_enabled
        value = override.get(channel)
        return bool(base if value is None else value)

    def suppresses_all(self, category: str) -> bool:
        return not (
            self.allows(category, channels.CHANNEL_IN_APP)
            or self.allows(category, channels.CHANNEL_EMAIL)
        )

    def uses_digest(self, category: str) -> bool:
        if category in channels.URGENT_CATEGORIES or category in channels.MANDATORY_CATEGORIES:
            # Urgent and mandatory mail must never wait for a digest window.
            return False
        return self.email_frequency == "daily_digest"


def default_preferences() -> EffectivePreferences:
    """Documented defaults for every existing user: in-app on, email off, immediate.

    Email is **off** by default on purpose. Turning a new channel on for a whole organisation by
    upgrading the platform would be a change of consent, and the operator has not configured a
    provider yet in most deployments.
    """
    return EffectivePreferences(
        in_app_enabled=True,
        email_enabled=False,
        email_frequency="immediate",
        digest_window_seconds=86400,
        overrides={},
        is_default=True,
    )


def load_preference_row(
    session: Session, *, organisation_id: str, user_id: str
) -> NotificationPreference | None:
    return session.scalar(
        select(NotificationPreference).where(
            NotificationPreference.organisation_id == organisation_id,
            NotificationPreference.user_id == user_id,
        )
    )


def effective_preferences(
    session: Session, *, organisation_id: str, user_id: str
) -> EffectivePreferences:
    """Resolve the stored (sparse) preferences into concrete per-channel decisions."""
    row = load_preference_row(session, organisation_id=organisation_id, user_id=user_id)
    if row is None:
        return default_preferences()
    overrides: dict[str, dict[str, bool]] = {}
    raw = row.category_overrides_json or {}
    if isinstance(raw, dict):
        for key, value in raw.items():
            if key not in channels.CATEGORY_BY_KEY or not isinstance(value, dict):
                # Unknown categories are ignored rather than trusted: a stale row must not be able to
                # silently suppress a category the code no longer knows about.
                continue
            if key in channels.MANDATORY_CATEGORIES:
                continue
            entry: dict[str, bool] = {}
            for channel in channels.CHANNELS:
                if channel in value and isinstance(value[channel], bool):
                    entry[channel] = value[channel]
            if entry:
                overrides[key] = entry
    return EffectivePreferences(
        in_app_enabled=bool(row.in_app_enabled),
        email_enabled=bool(row.email_enabled),
        email_frequency=row.email_frequency or "immediate",
        digest_window_seconds=int(row.digest_window_seconds or 86400),
        overrides=overrides,
        is_default=False,
    )


# ══════════════════════════════════════════════════════════════════════════════
# Enqueue
# ══════════════════════════════════════════════════════════════════════════════


def default_idempotency_key(notification_id: str, channel: str) -> str:
    return f"{notification_id}:{channel}"


def _insert_ignore(session: Session, model: Any, values: dict[str, Any], conflict_columns: list[str]):
    """Dialect-native ``INSERT … ON CONFLICT DO NOTHING RETURNING id`` (``None`` on other dialects).

    The same reasoning as the Phase 18 lease fix applies: a plain check-then-insert is only correct
    when nothing else writes concurrently, and ``RETURNING`` is the only truthful "did I insert it"
    signal on psycopg (``rowcount`` is ``-1`` for this statement).
    """
    dialect = session.get_bind().dialect.name
    if dialect == "postgresql":
        from sqlalchemy.dialects.postgresql import insert as dialect_insert
    elif dialect == "sqlite":
        from sqlalchemy.dialects.sqlite import insert as dialect_insert
    else:  # pragma: no cover - only SQLite and PostgreSQL are supported targets
        return None
    # No conflict target on purpose: the enqueue must be idempotent against *both* unique keys — one
    # delivery per `(notification, channel)` and one delivery per `(organisation, idempotency_key)`.
    # Naming only one of them would let the other surface as an IntegrityError that aborts the business
    # transaction that produced the notification (for example a duplicated escalation recipient).
    del conflict_columns
    return (
        dialect_insert(model)
        .values(**values)
        .on_conflict_do_nothing()
        .returning(model.id)
    )


def _insert_row(session: Session, model: Any, values: dict[str, Any], conflict_columns: list[str]) -> str | None:
    """Insert one row idempotently; return the new id, or ``None`` when it already existed."""
    statement = _insert_ignore(session, model, values, conflict_columns)
    if statement is not None:
        return session.execute(statement).scalar()
    savepoint = session.begin_nested()
    try:
        row = model(**values)
        session.add(row)
        session.flush()
        savepoint.commit()
        return str(row.id)
    except IntegrityError:
        savepoint.rollback()
        return None


def _in_app_attempt_values(
    *,
    organisation_id: str,
    delivery_id: str,
    now: datetime,
    outcome: str = channels.OUTCOME_ACCEPTED,
    error_class: str = "",
) -> dict[str, Any]:
    return {
        "organisation_id": organisation_id,
        "delivery_id": delivery_id,
        "attempt_number": 1,
        "channel": channels.CHANNEL_IN_APP,
        "outcome": outcome,
        "error_class": error_class,
        "provider_name": IN_APP_PROVIDER,
        "provider_message_id": "",
        "retry_delay_seconds": 0,
        "started_at": now,
        "finished_at": now,
        "duration_ms": 0,
        "created_at": now,
    }


#: Phase 23 scheduled reports pass *one* notification key (``rsubn:{subscription}:{execution}:{user}``)
#: and expect the ledger to hold a **per-channel delivery key**
#: ``rsub:{subscription}:{execution}:{user}:{channel}``.
#:
#: That shape is a contract, not a convention: ``notification_worker`` parses these keys back to
#: ``(subscription, execution, recipient, channel)`` so it can re-authorise the recipient at send time. If
#: the outbox appended its own ``:channel`` suffix the keys would be unparseable and the delivery-time
#: re-authorisation — the reason Phase 23 checks recipients twice — would silently never run. The email
#: template's report labels read the same key, so this also keeps "what arrived" consistent with "what was
#: authorised".
PHASE23_NOTIFICATION_KEY_PREFIX = "rsubn:"
PHASE23_DELIVERY_KEY_PREFIX = "rsub:"
#: ``rsubn:`` → ``rsub:`` is a 5-character prefix swap; the longest key is therefore bounded by
#: ``5 + 36 + 36 + 36 + 1 + len(channel)``, comfortably inside the 160-character column.


def _scoped_idempotency_key(base: str, channel: str) -> str:
    """Scope an event key to one channel, keeping it inside the 160-character column.

    The unique constraint is ``(organisation_id, idempotency_key)``, so a single event key reused for
    both channels would let the in-app row silently swallow the email row (``ON CONFLICT DO NOTHING``).
    The channel suffix makes "one delivery per event per channel" explicit; an over-long key is
    replaced by a stable digest of the full value rather than truncated, so two different events can
    never collapse onto the same truncated prefix.

    A Phase 23 scheduled report is a special case (see ``PHASE23_NOTIFICATION_KEY_PREFIX``): its
    notification key is rewritten into the per-channel *delivery* key the worker parses back, rather than
    being suffixed.
    """
    if base.startswith(PHASE23_NOTIFICATION_KEY_PREFIX):
        return (
            f"{PHASE23_DELIVERY_KEY_PREFIX}"
            f"{base[len(PHASE23_NOTIFICATION_KEY_PREFIX):]}:{channel}"
        )
    if base.startswith(PHASE23_DELIVERY_KEY_PREFIX):
        # Already a per-channel Phase 23 delivery key: suffixing it again would break the parser.
        return base
    suffix = f":{channel}"
    candidate = f"{base}{suffix}"
    if len(candidate) <= IDEMPOTENCY_KEY_MAX_LENGTH:
        return candidate
    digest = hashlib.sha256(base.encode("utf-8")).hexdigest()[:32]
    head = base[: IDEMPOTENCY_KEY_MAX_LENGTH - len(suffix) - len(digest) - 1]
    return f"{head}:{digest}{suffix}"


def enqueue_notification_deliveries(
    session: Session,
    *,
    notification: Notification,
    recipient: User,
    category: str | None = None,
    idempotency_key: str | None = None,
    now: datetime | None = None,
    allow_email: bool | None = None,
) -> list[NotificationDelivery]:
    """Write the durable delivery ledger for one notification, in the caller's transaction.

    ``allow_email`` defaults to "the recipient is an active internal member": client portal accounts
    never receive email in this release, so email can never become an alternative route around the
    handover/download authorisation checks.

    The in-app row is written unconditionally — the notification already exists, and the ledger must be
    able to say so — but its *status* is decided by the recipient's effective preferences, evaluated
    here in the caller's transaction. A user who turned in-app off (globally or for this category)
    gets a ``suppressed`` row with an attempt row explaining why, never a false ``delivered``. The
    notification itself stays in the authoritative table and the read path re-evaluates preferences,
    so nothing is destroyed and re-enabling the channel makes it visible again.
    """
    moment = ensure_utc(now) or utcnow()
    resolved_category = channels.resolve_category(category or notification.category, notification.kind)
    email_allowed = (
        allow_email
        if allow_email is not None
        else bool(recipient.is_active and recipient.role in channels.EMAIL_ELIGIBLE_ROLES)
    )
    created: list[NotificationDelivery] = []

    preferences = effective_preferences(
        session,
        organisation_id=notification.organisation_id,
        user_id=notification.recipient_user_id,
    )

    def _enqueue(channel: str, *, delivered: bool, suppressed_reason: str = "") -> None:
        key = _scoped_idempotency_key(
            idempotency_key or default_idempotency_key(notification.id, channel), channel
        )
        template_key = channels.template_key_for_category(resolved_category, kind=notification.kind)
        values: dict[str, Any] = {
            "organisation_id": notification.organisation_id,
            "notification_id": notification.id,
            "recipient_user_id": notification.recipient_user_id,
            "channel": channel,
            "category": resolved_category,
            "status": (
                channels.STATUS_DELIVERED
                if delivered
                else channels.STATUS_SUPPRESSED
                if suppressed_reason
                else channels.STATUS_PENDING
            ),
            "idempotency_key": key,
            "template_key": template_key,
            "template_version": LATEST_VERSIONS.get(template_key, 1),
            "attempt_count": 1 if (delivered or suppressed_reason) else 0,
            "max_attempts": DEPLOYMENT_POLICY_ATTEMPTS,
            "next_attempt_at": moment,
            "last_error_class": suppressed_reason[:120],
            "provider_message_id": "",
            "delivered_at": moment if delivered else None,
            "suppressed_reason": suppressed_reason[:64],
            "created_at": moment,
            "updated_at": moment,
        }
        delivery_id = _insert_row(
            session,
            NotificationDelivery,
            values,
            ["notification_id", "channel"],
        )
        if delivery_id is None:
            return
        if delivered or suppressed_reason:
            _insert_row(
                session,
                NotificationDeliveryAttempt,
                _in_app_attempt_values(
                    organisation_id=notification.organisation_id,
                    delivery_id=delivery_id,
                    now=moment,
                    outcome=(
                        channels.OUTCOME_ACCEPTED if delivered else channels.OUTCOME_SUPPRESSED
                    ),
                    error_class=suppressed_reason,
                ),
                ["delivery_id", "attempt_number"],
            )
        created.append(session.get(NotificationDelivery, delivery_id))

    # In-app delivery is evaluated like any other channel: a category the user muted in-app is
    # recorded as ``suppressed`` (with the reason) instead of being reported as delivered.
    in_app_allowed = channels.in_app_visible(resolved_category, preferences=preferences)
    _enqueue(
        channels.CHANNEL_IN_APP,
        delivered=in_app_allowed,
        suppressed_reason="" if in_app_allowed else PREFERENCE_SUPPRESSED_REASON,
    )
    if email_allowed:
        _enqueue(channels.CHANNEL_EMAIL, delivered=False)
    session.flush()
    return [row for row in created if row is not None]


# ══════════════════════════════════════════════════════════════════════════════
# Payloads
# ══════════════════════════════════════════════════════════════════════════════


def _iso_utc(value: datetime | None) -> str | None:
    """ISO-8601 in UTC with an explicit offset.

    A naive timestamp would be read as *local* time by a browser, which silently shifts every
    displayed delivery time by the viewer's offset. Stored values are UTC, so the payload says so.
    """
    moment = ensure_utc(value)
    return moment.isoformat() if moment is not None else None


def delivery_payload(
    delivery: NotificationDelivery, *, include_internal: bool = False
) -> dict[str, Any]:
    """API shape of a delivery record.

    Ordinary recipients see the status and a human label. Internal detail — the sanitised error class,
    the lease owner, attempt counts beyond a simple count, template keys — is admin-only: an SMTP
    failure class is operational information, not user-facing content.
    """
    payload: dict[str, Any] = {
        "id": delivery.id,
        "notification_id": delivery.notification_id,
        "channel": delivery.channel,
        "channel_label": channels.CHANNEL_LABELS.get(delivery.channel, delivery.channel),
        "category": delivery.category,
        "status": delivery.status,
        "status_label": channels.STATUS_LABELS.get(delivery.status, delivery.status),
        "delivered_at": _iso_utc(delivery.delivered_at),
        "created_at": _iso_utc(delivery.created_at),
    }
    if include_internal:
        payload.update(
            {
                "recipient_user_id": delivery.recipient_user_id,
                "attempt_count": int(delivery.attempt_count or 0),
                "max_attempts": int(delivery.max_attempts or 0),
                "next_attempt_at": _iso_utc(delivery.next_attempt_at),
                "last_error_class": delivery.last_error_class or "",
                "last_error_at": _iso_utc(delivery.last_error_at),
                "suppressed_reason": delivery.suppressed_reason or "",
                "provider_message_id": delivery.provider_message_id or "",
                "template_key": delivery.template_key,
                "template_version": int(delivery.template_version or 1),
                "idempotency_key": delivery.idempotency_key,
                "lease_owner_active": bool(
                    delivery.lease_owner
                    and delivery.lease_expires_at
                    and ensure_utc(delivery.lease_expires_at) > utcnow()
                ),
            }
        )
    return payload


def attempt_payload(attempt: NotificationDeliveryAttempt) -> dict[str, Any]:
    """Immutable attempt record, sanitised (an error *class*, never a message)."""
    return {
        "id": attempt.id,
        "attempt_number": int(attempt.attempt_number),
        "channel": attempt.channel,
        "outcome": attempt.outcome,
        "error_class": attempt.error_class or "",
        "provider_name": attempt.provider_name or "",
        "provider_message_id": attempt.provider_message_id or "",
        "retry_delay_seconds": int(attempt.retry_delay_seconds or 0),
        "started_at": _iso_utc(attempt.started_at),
        "finished_at": _iso_utc(attempt.finished_at),
        "duration_ms": int(attempt.duration_ms or 0),
    }


def deterministic_jitter(seed: str, *, attempt: int, ratio: float) -> float:
    """Stable multiplier in ``[1-ratio, 1+ratio]`` derived from the delivery and attempt.

    Deterministic rather than random so a retry schedule is reproducible in a test and in an incident
    review; the spread still prevents a batch of failures from retrying in lockstep.
    """
    digest = hashlib.sha256(f"{seed}:{attempt}".encode()).digest()
    fraction = int.from_bytes(digest[:4], "big") / 0xFFFFFFFF  # 0.0 .. 1.0
    return 1.0 + (fraction * 2.0 - 1.0) * ratio


def backoff_seconds(
    attempt: int,
    *,
    base_seconds: int,
    max_seconds: int,
    jitter_ratio: float = 0.0,
    seed: str = "",
) -> int:
    """Bounded exponential backoff (``base * 2^(n-1)``, capped) with optional deterministic jitter."""
    exponent = max(1, int(attempt))
    raw = int(base_seconds) * (2 ** (exponent - 1))
    capped = min(int(max_seconds), raw)
    if jitter_ratio <= 0:
        return max(1, capped)
    jittered = int(round(capped * deterministic_jitter(seed or "seed", attempt=exponent, ratio=jitter_ratio)))
    return max(1, min(int(max_seconds), jittered))


__all__ = [
    "DEPLOYMENT_POLICY_ATTEMPTS",
    "IN_APP_PROVIDER",
    "PREFERENCE_SUPPRESSED_REASON",
    "EffectivePreferences",
    "NotificationDeliveryError",
    "attempt_payload",
    "backoff_seconds",
    "default_idempotency_key",
    "default_preferences",
    "delivery_payload",
    "deterministic_jitter",
    "effective_preferences",
    "enqueue_notification_deliveries",
    "load_preference_row",
]
