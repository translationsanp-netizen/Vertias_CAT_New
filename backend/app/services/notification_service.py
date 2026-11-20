"""Phase 19 — notification centre, delivery status, preferences and delivery operations.

Authorisation lives here, not in the router (the same discipline as ``calendar_service`` and
``sla_service``), and every function refuses client-portal accounts: the platform's client boundary
deliberately permits ``/api/v1/notifications*`` for the handover surface, so the refusal has to be
repeated in the service layer rather than assumed from the path.

Two visibility levels
---------------------
* **Own** — a user reads their own notifications, their own delivery states and their own preferences.
  They see a status label and nothing more: an SMTP error class is operational information.
* **Operations** — ``admin``/``pm`` may read the delivery ledger, failed deliveries and worker health;
  only ``admin`` may retry a failed delivery, and every retry is audited with a written reason.

What is never exposed
---------------------
SMTP host, port, username, password, from-address and TLS policy never leave the process except as
booleans ("configured", "tls"), and a message body is never returned by an operational endpoint. The
error class exposed to managers is a sanitised token like ``smtp_temporary_failure``, which is an
exception *class*, not a server banner.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db.models import (
    Notification,
    NotificationDelivery,
    NotificationDeliveryAttempt,
    NotificationDeliveryRun,
    NotificationPreference,
    User,
    ensure_utc,
    utcnow,
)
from app.domain import notification_channels as channels
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode
from app.domain.notification_templates import template_catalogue
from app.security.auth import ActorContext, require_roles
from app.services import email_transport as transport_module
from app.services import notification_outbox as outbox
from app.services import notification_worker
from app.services.audit_service import record_audit_event

DEFAULT_PAGE_SIZE = 25
MAX_PAGE_SIZE = 100
MAX_NOTIFICATION_ITEMS = 40
MAX_DIGEST_WINDOW_SECONDS = 604_800
MIN_DIGEST_WINDOW_SECONDS = 900


# ── Authorisation helpers ────────────────────────────────────────────────────


def _require_internal(actor: ActorContext, action: str) -> None:
    """Refuse client-portal accounts explicitly (defence in depth, not a path assumption)."""
    if actor.role == "client":
        raise CatDomainError(
            DiagnosticErrorCode.AUTHORIZATION_DENIED,
            f"Client portal accounts cannot {action}.",
            http_status=403,
            recovery_hint="Use the Client Handover workspace for authorised deliveries.",
            diagnostics={"actor_role": actor.role, "action": action},
        )


def _require_operations_view(actor: ActorContext, action: str) -> None:
    _require_internal(actor, action)
    require_roles(actor, {"admin", "pm"}, action)


def _require_operations_admin(actor: ActorContext, action: str) -> None:
    _require_internal(actor, action)
    require_roles(actor, {"admin"}, action)


def _pagination(page: int, page_size: int) -> tuple[int, int]:
    page = max(1, int(page or 1))
    page_size = max(1, min(int(page_size or DEFAULT_PAGE_SIZE), MAX_PAGE_SIZE))
    return page, page_size


def _iso(value: datetime | None) -> str | None:
    return ensure_utc(value).isoformat() if value else None


# ══════════════════════════════════════════════════════════════════════════════
# Catalogue (what the UI renders)
# ══════════════════════════════════════════════════════════════════════════════


def delivery_catalogue(session: Session, *, actor: ActorContext) -> dict[str, Any]:
    """Channels, statuses, categories and defaults — one source of truth for the console."""
    del session
    _require_internal(actor, "read the notification catalogue")
    defaults = outbox.default_preferences()
    return {
        "channels": [
            {"key": key, "label": channels.CHANNEL_LABELS[key]} for key in channels.CHANNELS
        ],
        "statuses": [
            {"key": key, "label": channels.STATUS_LABELS[key]}
            for key in channels.DELIVERY_STATUSES
        ],
        "categories": channels.category_catalogue(),
        "defaults": {
            "in_app_enabled": defaults.in_app_enabled,
            "email_enabled": defaults.email_enabled,
            "email_frequency": defaults.email_frequency,
            "digest_window_seconds": defaults.digest_window_seconds,
        },
        "mandatory_categories": sorted(channels.MANDATORY_CATEGORIES),
        "urgent_categories": sorted(channels.URGENT_CATEGORIES),
        "templates": template_catalogue(),
    }


# ══════════════════════════════════════════════════════════════════════════════
# Own notifications and their delivery state
# ══════════════════════════════════════════════════════════════════════════════


def in_app_visibility_predicate(
    session: Session, *, organisation_id: str, user_id: str
) -> Any:
    """SQL predicate selecting the notifications this user may currently see in-app.

    The Phase 19 preference screen offers an in-app switch (global and per category), so the read path
    has to *apply* it: a muted category disappears from the list, from the unread count and from
    "mark all read". Mandatory categories are never hidden, and phrases are evaluated against the same
    effective-preferences resolver the worker uses, so the screen and the delivery ledger cannot
    disagree about what a preference means.

    Rows written before the additive ``category`` column carry ``NULL``; their category is derived from
    the legacy ``kind``, which is what :func:`channels.kinds_for_categories` translates back into SQL.
    ``None`` means "no filtering needed" (every in-app category is enabled).
    """
    preferences = outbox.effective_preferences(
        session, organisation_id=organisation_id, user_id=user_id
    )
    hidden = frozenset(
        key
        for key in channels.CATEGORY_KEYS
        if not channels.in_app_visible(key, preferences=preferences)
    )
    if not hidden:
        return None
    visible = tuple(key for key in channels.CATEGORY_KEYS if key not in hidden)
    hidden_kinds = channels.kinds_for_categories(hidden)
    if not hidden_kinds:
        return Notification.category.in_(visible)
    return or_(
        Notification.category.in_(visible),
        and_(Notification.category.is_(None), Notification.kind.not_in(hidden_kinds)),
    )


def notification_is_visible(
    session: Session, *, notification: Notification
) -> bool:
    """Single-row form of :func:`in_app_visibility_predicate` (404 rather than a silent no-op)."""
    preferences = outbox.effective_preferences(
        session,
        organisation_id=notification.organisation_id,
        user_id=notification.recipient_user_id,
    )
    category = channels.resolve_category(notification.category, notification.kind)
    return channels.in_app_visible(category, preferences=preferences)


def _deliveries_for_notifications(
    session: Session, *, notification_ids: list[str]
) -> dict[str, list[NotificationDelivery]]:
    if not notification_ids:
        return {}
    rows = session.scalars(
        select(NotificationDelivery)
        .where(NotificationDelivery.notification_id.in_(notification_ids))
        .order_by(NotificationDelivery.channel.asc())
    ).all()
    grouped: dict[str, list[NotificationDelivery]] = {}
    for row in rows:
        grouped.setdefault(row.notification_id, []).append(row)
    return grouped


def notification_items_payload(
    session: Session, *, notifications: list[Notification], include_internal: bool = False
) -> list[dict[str, Any]]:
    """Notification list shape, extended with the Phase 19 category and delivery state."""
    grouped = _deliveries_for_notifications(
        session, notification_ids=[row.id for row in notifications]
    )
    items: list[dict[str, Any]] = []
    for row in notifications:
        category = channels.resolve_category(row.category, row.kind)
        items.append(
            {
                "id": row.id,
                "kind": row.kind,
                "category": category,
                "category_label": channels.category_spec(category).label,
                "title": row.title,
                "body": row.body,
                "link_path": row.link_path,
                "is_read": row.is_read,
                "created_at": _iso(row.created_at),
                "deliveries": [
                    outbox.delivery_payload(delivery, include_internal=include_internal)
                    for delivery in grouped.get(row.id, [])
                ],
            }
        )
    return items


def _own_notification(
    session: Session, *, actor: ActorContext, notification_id: str
) -> Notification:
    row = session.get(Notification, notification_id)
    if (
        row is None
        or row.organisation_id != actor.organisation_id
        or row.recipient_user_id != actor.user_id
    ):
        # Deliberately the same 404 for "does not exist" and "belongs to someone else".
        raise CatDomainError(
            DiagnosticErrorCode.RESOURCE_NOT_FOUND,
            "Notification not found.",
            http_status=404,
        )
    return row


def visible_own_notification(
    session: Session, *, actor: ActorContext, notification_id: str
) -> Notification:
    """Own notification that the viewer may actually see.

    A muted category is hidden from the list, so reading or marking it read by id must behave the same
    way: the same 404 as a notification that does not exist. That keeps "in-app off" a real boundary
    rather than a cosmetic filter, while mandatory security notices stay reachable.
    """
    row = _own_notification(session, actor=actor, notification_id=notification_id)
    if not notification_is_visible(session, notification=row):
        raise CatDomainError(
            DiagnosticErrorCode.RESOURCE_NOT_FOUND,
            "Notification not found.",
            http_status=404,
        )
    return row


def notification_detail(
    session: Session, *, actor: ActorContext, notification_id: str
) -> dict[str, Any]:
    """One notification with its per-channel delivery state and attempt history."""
    _require_internal(actor, "read a notification")
    row = visible_own_notification(session, actor=actor, notification_id=notification_id)
    deliveries = session.scalars(
        select(NotificationDelivery)
        .where(NotificationDelivery.notification_id == row.id)
        .order_by(NotificationDelivery.channel.asc())
    ).all()
    attempts = session.scalars(
        select(NotificationDeliveryAttempt)
        .where(NotificationDeliveryAttempt.delivery_id.in_([d.id for d in deliveries]))
        .order_by(
            NotificationDeliveryAttempt.delivery_id.asc(),
            NotificationDeliveryAttempt.attempt_number.asc(),
        )
    ).all() if deliveries else []
    attempts_by_delivery: dict[str, list[dict[str, Any]]] = {}
    for attempt in attempts:
        attempts_by_delivery.setdefault(attempt.delivery_id, []).append(
            outbox.attempt_payload(attempt)
        )
    payload = notification_items_payload(session, notifications=[row])[0]
    for delivery in payload["deliveries"]:
        delivery["attempts"] = attempts_by_delivery.get(delivery["id"], [])
    return payload


def my_deliveries(
    session: Session,
    *,
    actor: ActorContext,
    channel: str | None = None,
    status: str | None = None,
    page: int = 1,
    page_size: int = DEFAULT_PAGE_SIZE,
) -> dict[str, Any]:
    """The caller's own delivery records across notifications (bounded, paginated)."""
    _require_internal(actor, "read their delivery status")
    page, page_size = _pagination(page, page_size)
    stmt = select(NotificationDelivery).where(
        NotificationDelivery.organisation_id == actor.organisation_id,
        NotificationDelivery.recipient_user_id == actor.user_id,
    )
    if channel:
        stmt = stmt.where(NotificationDelivery.channel == channel)
    if status:
        stmt = stmt.where(NotificationDelivery.status == status)
    total = int(session.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    rows = session.scalars(
        stmt.order_by(NotificationDelivery.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return {
        "items": [outbox.delivery_payload(row) for row in rows],
        "pagination": {
            "page": page,
            "page_size": page_size,
            "total": total,
            "total_pages": (total + page_size - 1) // page_size if page_size else 0,
        },
    }


# ══════════════════════════════════════════════════════════════════════════════
# Preferences
# ══════════════════════════════════════════════════════════════════════════════


def _preferences_payload(
    effective: outbox.EffectivePreferences, row: NotificationPreference | None
) -> dict[str, Any]:
    return {
        "in_app_enabled": effective.in_app_enabled,
        "email_enabled": effective.email_enabled,
        "email_frequency": effective.email_frequency,
        "digest_window_seconds": effective.digest_window_seconds,
        "category_overrides": effective.overrides,
        "is_default": effective.is_default,
        "mandatory_categories": sorted(channels.MANDATORY_CATEGORIES),
        "urgent_categories": sorted(channels.URGENT_CATEGORIES),
        "effective": {
            spec.key: {
                channel: effective.allows(spec.key, channel) for channel in channels.CHANNELS
            }
            for spec in channels.CATEGORY_SPECS
        },
        "updated_at": _iso(row.updated_at) if row is not None else None,
        "notes": [
            "Email is off by default. Turning it on only queues email; a message is delivered only "
            "after the operator has configured a provider and the run-once delivery worker has run.",
            "Security and administrative notifications cannot be disabled.",
            "Urgent categories (SLA warning, SLA overdue, escalation) are never held back for a "
            "digest.",
        ],
    }


def get_preferences(session: Session, *, actor: ActorContext) -> dict[str, Any]:
    _require_internal(actor, "read their notification preferences")
    effective = outbox.effective_preferences(
        session, organisation_id=actor.organisation_id, user_id=actor.user_id
    )
    row = outbox.load_preference_row(
        session, organisation_id=actor.organisation_id, user_id=actor.user_id
    )
    return _preferences_payload(effective, row)


def update_preferences(
    session: Session,
    *,
    actor: ActorContext,
    in_app_enabled: bool | None = None,
    email_enabled: bool | None = None,
    email_frequency: str | None = None,
    digest_window_seconds: int | None = None,
    category_overrides: dict[str, dict[str, bool]] | None = None,
    reason: str = "",
) -> dict[str, Any]:
    """Validate and store the caller's own preferences, then audit the change.

    The actor's live membership is re-verified here: a preference row can only exist for an active
    member of the organisation, and the user id always comes from the authenticated actor — there is no
    parameter that would let somebody write another user's preferences.
    """
    _require_internal(actor, "change notification preferences")
    user = session.get(User, actor.user_id)
    if user is None or user.organisation_id != actor.organisation_id or not user.is_active:
        raise CatDomainError(
            DiagnosticErrorCode.AUTHORIZATION_DENIED,
            "Only an active member of this organisation can manage notification preferences.",
            http_status=403,
        )

    row = outbox.load_preference_row(
        session, organisation_id=actor.organisation_id, user_id=actor.user_id
    )
    before = _preferences_payload(
        outbox.effective_preferences(
            session, organisation_id=actor.organisation_id, user_id=actor.user_id
        ),
        row,
    )
    if row is None:
        row = NotificationPreference(
            organisation_id=actor.organisation_id,
            user_id=actor.user_id,
            in_app_enabled=True,
            email_enabled=False,
            category_overrides_json={},
            email_frequency="immediate",
            digest_window_seconds=86400,
            updated_by_id=actor.user_id,
        )
        session.add(row)
        session.flush()

    if in_app_enabled is not None:
        row.in_app_enabled = bool(in_app_enabled)
    if email_enabled is not None:
        row.email_enabled = bool(email_enabled)
    if email_frequency is not None:
        frequency = (email_frequency or "").strip().lower()
        if frequency not in {"immediate", "daily_digest"}:
            raise CatDomainError(
                DiagnosticErrorCode.NOTIFICATION_PREFERENCE_INVALID,
                f"Unsupported email frequency {email_frequency!r}.",
                http_status=422,
                diagnostics={"allowed": ["immediate", "daily_digest"]},
            )
        row.email_frequency = frequency
    if digest_window_seconds is not None:
        window = int(digest_window_seconds)
        if window < MIN_DIGEST_WINDOW_SECONDS or window > MAX_DIGEST_WINDOW_SECONDS:
            raise CatDomainError(
                DiagnosticErrorCode.NOTIFICATION_PREFERENCE_INVALID,
                (
                    "Digest window must be between "
                    f"{MIN_DIGEST_WINDOW_SECONDS} and {MAX_DIGEST_WINDOW_SECONDS} seconds."
                ),
                http_status=422,
            )
        row.digest_window_seconds = window
    if category_overrides is not None:
        merged = dict(row.category_overrides_json or {})
        for key, value in category_overrides.items():
            clean_key = (key or "").strip()
            if clean_key not in channels.CATEGORY_BY_KEY:
                raise CatDomainError(
                    DiagnosticErrorCode.NOTIFICATION_PREFERENCE_INVALID,
                    f"Unknown notification category {key!r}.",
                    http_status=422,
                    diagnostics={"allowed": sorted(channels.CATEGORY_BY_KEY)},
                )
            if clean_key in channels.MANDATORY_CATEGORIES:
                raise CatDomainError(
                    DiagnosticErrorCode.NOTIFICATION_PREFERENCE_INVALID,
                    (
                        f"Category {clean_key!r} is mandatory and cannot be disabled or "
                        "overridden."
                    ),
                    http_status=422,
                    recovery_hint=(
                        "Security and administrative notifications must remain deliverable."
                    ),
                )
            if not isinstance(value, dict) or not value:
                raise CatDomainError(
                    DiagnosticErrorCode.NOTIFICATION_PREFERENCE_INVALID,
                    f"Override for {clean_key!r} must be an object of channel booleans.",
                    http_status=422,
                )
            entry: dict[str, bool] = {}
            for channel, enabled in value.items():
                if channel not in channels.CHANNELS:
                    raise CatDomainError(
                        DiagnosticErrorCode.NOTIFICATION_PREFERENCE_INVALID,
                        f"Unknown notification channel {channel!r}.",
                        http_status=422,
                        diagnostics={"allowed": list(channels.CHANNELS)},
                    )
                if not isinstance(enabled, bool):
                    raise CatDomainError(
                        DiagnosticErrorCode.NOTIFICATION_PREFERENCE_INVALID,
                        f"Override for {clean_key!r} must use booleans.",
                        http_status=422,
                    )
                entry[channel] = enabled
            merged[clean_key] = {**entry}
        # Store a canonical, copy-only dict; SQLAlchemy does not track in-place JSON mutation.
        row.category_overrides_json = {
            key: dict(value) for key, value in merged.items() if isinstance(value, dict)
        }
    row.updated_by_id = actor.user_id
    row.updated_at = utcnow()

    record_audit_event(
        session,
        organisation_id=actor.organisation_id,
        project_id=None,
        actor_id=actor.user_id,
        action="notification.preferences_updated",
        entity_type="notification_preference",
        entity_id=row.id,
        summary="Notification delivery preferences updated.",
        metadata={
            "reason": (reason or "").strip()[:500],
            "before": {
                "in_app_enabled": before["in_app_enabled"],
                "email_enabled": before["email_enabled"],
                "email_frequency": before["email_frequency"],
                "digest_window_seconds": before["digest_window_seconds"],
                "category_overrides": before["category_overrides"],
            },
            "after": {
                "in_app_enabled": bool(row.in_app_enabled),
                "email_enabled": bool(row.email_enabled),
                "email_frequency": row.email_frequency,
                "digest_window_seconds": int(row.digest_window_seconds),
                "category_overrides": dict(row.category_overrides_json or {}),
            },
        },
    )
    session.commit()
    return _preferences_payload(
        outbox.effective_preferences(
            session, organisation_id=actor.organisation_id, user_id=actor.user_id
        ),
        row,
    )


# ══════════════════════════════════════════════════════════════════════════════
# Operational visibility and authorised retry
# ══════════════════════════════════════════════════════════════════════════════


def operations_deliveries(
    session: Session,
    *,
    actor: ActorContext,
    status: str | None = None,
    channel: str | None = None,
    category: str | None = None,
    page: int = 1,
    page_size: int = DEFAULT_PAGE_SIZE,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Org-scoped delivery ledger for managers (sanitised error classes, no message bodies)."""
    _require_operations_view(actor, "read delivery operations")
    resolved_settings = settings if settings is not None else get_settings()
    page, page_size = _pagination(page, page_size)
    stmt = select(NotificationDelivery).where(
        NotificationDelivery.organisation_id == actor.organisation_id
    )
    if status:
        stmt = stmt.where(NotificationDelivery.status == status)
    if channel:
        stmt = stmt.where(NotificationDelivery.channel == channel)
    if category:
        stmt = stmt.where(NotificationDelivery.category == category)
    total = int(session.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    rows = session.scalars(
        stmt.order_by(NotificationDelivery.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    items = []
    for row in rows:
        payload = outbox.delivery_payload(row, include_internal=True)
        # ``max_attempts == 0`` means "deployment policy", which is meaningless to an operator without
        # the resolved number. Report the effective budget alongside it rather than rewriting the row.
        payload["effective_max_attempts"] = notification_worker.effective_max_attempts(
            row, resolved_settings
        )
        items.append(payload)
    return {
        "items": items,
        "pagination": {
            "page": page,
            "page_size": page_size,
            "total": total,
            "total_pages": (total + page_size - 1) // page_size if page_size else 0,
        },
        "scope": "organisation",
    }


def delivery_attempts(
    session: Session, *, actor: ActorContext, delivery_id: str
) -> dict[str, Any]:
    """Immutable attempt history for one delivery (org-scoped, managers only)."""
    _require_operations_view(actor, "read delivery attempts")
    delivery = session.get(NotificationDelivery, delivery_id)
    if delivery is None or delivery.organisation_id != actor.organisation_id:
        raise CatDomainError(
            DiagnosticErrorCode.RESOURCE_NOT_FOUND, "Delivery not found.", http_status=404
        )
    attempts = session.scalars(
        select(NotificationDeliveryAttempt)
        .where(NotificationDeliveryAttempt.delivery_id == delivery.id)
        .order_by(NotificationDeliveryAttempt.attempt_number.asc())
    ).all()
    return {
        "delivery": outbox.delivery_payload(delivery, include_internal=True),
        "attempts": [outbox.attempt_payload(row) for row in attempts],
    }


def _run_payload(run: NotificationDeliveryRun) -> dict[str, Any]:
    return {
        "id": run.id,
        "worker_id": run.worker_id,
        "mode": run.mode,
        "status": run.status,
        "transport_backend": run.transport_backend,
        "email_configured": bool(run.email_configured),
        "batch_size": int(run.batch_size or 0),
        "claimed": int(run.claimed or 0),
        "delivered": int(run.delivered or 0),
        "suppressed": int(run.suppressed or 0),
        "deferred": int(run.deferred or 0),
        "retried": int(run.retried or 0),
        "failed": int(run.failed or 0),
        "skipped": int(run.skipped or 0),
        "unconfirmed": int(run.unconfirmed or 0),
        "error_class": run.error_class or "",
        "started_at": _iso(run.started_at),
        "finished_at": _iso(run.finished_at),
        "duration_ms": int(run.duration_ms or 0),
    }


def operations_health(
    session: Session, *, actor: ActorContext, settings: Settings | None = None
) -> dict[str, Any]:
    """Truthful delivery status: what ran, what is queued, what the platform does not run."""
    _require_operations_view(actor, "read notification delivery health")
    resolved_settings = settings if settings is not None else get_settings()
    org_id = actor.organisation_id

    def _count(*conditions: Any) -> int:
        return int(
            session.scalar(
                select(func.count())
                .select_from(NotificationDelivery)
                .where(NotificationDelivery.organisation_id == org_id, *conditions)
            )
            or 0
        )

    last_run = session.scalar(
        select(NotificationDeliveryRun)
        .where(
            or_(
                NotificationDeliveryRun.organisation_id == org_id,
                NotificationDeliveryRun.organisation_id.is_(None),
            )
        )
        .order_by(NotificationDeliveryRun.started_at.desc())
        .limit(1)
    )
    last_success = session.scalar(
        select(NotificationDeliveryRun)
        .where(
            or_(
                NotificationDeliveryRun.organisation_id == org_id,
                NotificationDeliveryRun.organisation_id.is_(None),
            ),
            NotificationDeliveryRun.status == "succeeded",
        )
        .order_by(NotificationDeliveryRun.finished_at.desc())
        .limit(1)
    )
    due_queued = _count(
        NotificationDelivery.status.in_(
            (channels.STATUS_PENDING, channels.STATUS_RETRYABLE_FAILED)
        ),
        NotificationDelivery.next_attempt_at <= utcnow(),
    )
    transport_status = transport_module.email_transport_status(resolved_settings)
    return {
        "scheduler_provided_by_platform": False,
        "invocation": "python -m app.workers.notification_delivery --once",
        "orchestrated_invocation": "python -m app.workers.operational_cycle --once",
        "last_run": _run_payload(last_run) if last_run is not None else None,
        "last_successful_run": _run_payload(last_success) if last_success is not None else None,
        "has_ever_run": last_run is not None,
        "email": transport_status,
        "counts": {
            "queued": _count(NotificationDelivery.status == channels.STATUS_PENDING),
            "in_flight": _count(NotificationDelivery.status == channels.STATUS_PROCESSING),
            "delivered": _count(NotificationDelivery.status == channels.STATUS_DELIVERED),
            "retrying": _count(NotificationDelivery.status == channels.STATUS_RETRYABLE_FAILED),
            "failed": _count(NotificationDelivery.status == channels.STATUS_FAILED),
            "suppressed": _count(NotificationDelivery.status == channels.STATUS_SUPPRESSED),
            # Acceptance could not be established: terminal, never retried automatically, and waiting
            # for an operator decision. Surfaced next to the other counts so it cannot go unnoticed.
            "needs_reconciliation": _count(
                NotificationDelivery.status == channels.STATUS_UNKNOWN
            ),
            "due_now": due_queued,
        },
        "limitations": [
            (
                "The platform does not run a scheduler. Queued notifications are delivered only when "
                "the run-once command above is invoked by an operator or an external scheduler."
            ),
            (
                "Email is delivered only after an operator configures SMTP. Until then email "
                "deliveries stay queued and are never reported as sent; in-app notifications are "
                "unaffected."
            ),
            (
                "A message counts as delivered only when the SMTP server accepted it. Queueing, "
                "leasing and retrying never imply delivery."
            ),
            (
                "Email delivery is at-least-once. If a process dies between an SMTP accept and the "
                "outcome being stored, the delivery becomes 'unknown' (needs reconciliation) and is "
                "never retried automatically; an administrator must confirm it as delivered or "
                "deliberately re-queue it, accepting a possible duplicate."
            ),
        ],
    }


def retry_delivery(
    session: Session,
    *,
    actor: ActorContext,
    delivery_id: str,
    reason: str,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Administrator-only, reasoned, audited re-queue of a failed delivery.

    Refused for a delivery that already succeeded (a successful send must never happen twice through
    an ordinary retry) and for one suppressed by the recipient's own preference (an administrator may
    not override a user's delivery choice). The attempt counter is *not* reset — history stays
    immutable — instead the row is granted a fresh attempt budget above the current count.
    """
    _require_operations_admin(actor, "retry a notification delivery")
    resolved_settings = settings if settings is not None else get_settings()
    clean_reason = (reason or "").strip()
    if len(clean_reason) < 4:
        raise CatDomainError(
            DiagnosticErrorCode.NOTIFICATION_DELIVERY_RETRY_REFUSED,
            "A written reason (at least 4 characters) is required to retry a delivery.",
            http_status=422,
        )
    delivery = session.get(NotificationDelivery, delivery_id)
    if delivery is None or delivery.organisation_id != actor.organisation_id:
        raise CatDomainError(
            DiagnosticErrorCode.RESOURCE_NOT_FOUND, "Delivery not found.", http_status=404
        )
    if delivery.status == channels.STATUS_DELIVERED:
        raise CatDomainError(
            DiagnosticErrorCode.NOTIFICATION_DELIVERY_RETRY_REFUSED,
            "This delivery has already succeeded and will not be sent again.",
            http_status=409,
            diagnostics={"status": delivery.status},
        )
    if delivery.status == channels.STATUS_SUPPRESSED:
        raise CatDomainError(
            DiagnosticErrorCode.NOTIFICATION_DELIVERY_RETRY_REFUSED,
            (
                "This delivery was suppressed by the recipient's own preference; an administrator "
                "cannot override a user's delivery choice."
            ),
            http_status=409,
            diagnostics={"status": delivery.status, "suppressed_reason": delivery.suppressed_reason},
        )
    if delivery.status not in {channels.STATUS_FAILED, channels.STATUS_RETRYABLE_FAILED}:
        raise CatDomainError(
            DiagnosticErrorCode.NOTIFICATION_DELIVERY_RETRY_REFUSED,
            (
                "Only a failed or retrying delivery can be re-queued; this delivery is "
                f"'{delivery.status}'."
            ),
            http_status=409,
            diagnostics={"status": delivery.status},
        )
    now = utcnow()
    previous_status = delivery.status
    previous_error = delivery.last_error_class
    budget = max(1, int(resolved_settings.notification_delivery_max_attempts))
    delivery.status = channels.STATUS_PENDING
    delivery.next_attempt_at = now
    delivery.max_attempts = int(delivery.attempt_count or 0) + budget
    delivery.lease_owner = None
    delivery.lease_expires_at = None
    delivery.suppressed_reason = ""
    delivery.updated_at = now
    record_audit_event(
        session,
        organisation_id=actor.organisation_id,
        project_id=None,
        actor_id=actor.user_id,
        action="notification.delivery_retried",
        entity_type="notification_delivery",
        entity_id=delivery.id,
        summary=(
            f"Delivery {delivery.channel} re-queued by an administrator "
            f"(was '{previous_status}')."
        ),
        metadata={
            "reason": clean_reason[:500],
            "previous_status": previous_status,
            "previous_error_class": previous_error,
            "channel": delivery.channel,
            "attempt_count": int(delivery.attempt_count or 0),
            "granted_max_attempts": int(delivery.max_attempts),
        },
    )
    session.commit()
    return {
        "delivery": outbox.delivery_payload(delivery, include_internal=True),
        "requeued": True,
        "granted_max_attempts": int(delivery.max_attempts),
    }


#: Resolutions an operator may apply to an ``unknown`` delivery. ``confirm_delivered`` records that the
#: message did reach the recipient (no new attempt); ``requeue`` deliberately accepts the risk of a
#: duplicate because the operator judged the message was not sent.
RECONCILIATION_CONFIRM_DELIVERED = "confirm_delivered"
RECONCILIATION_REQUEUE = "requeue"
RECONCILIATION_ACTIONS: tuple[str, ...] = (
    RECONCILIATION_CONFIRM_DELIVERED,
    RECONCILIATION_REQUEUE,
)


def resolve_unknown_delivery(
    session: Session,
    *,
    actor: ActorContext,
    delivery_id: str,
    resolution: str,
    reason: str,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Administrator-only, reasoned, audited resolution of an ambiguous acceptance.

    ``unknown`` exists because SMTP cannot tell us whether the server accepted a message whose outcome
    we never persisted. Such a row is terminal and **never retried automatically**; it is resolved here,
    deliberately, by a person who knows what happened:

    * ``confirm_delivered`` — the message arrived. The delivery becomes ``delivered``; no send occurs.
    * ``requeue`` — the message did not arrive. The delivery returns to the queue and **may** be sent
      again (the documented at-least-once window); the audit metadata records that the operator
      accepted that risk.

    Nothing else is resolvable, so an ordinary failure cannot be laundered into "delivered" and a
    successful delivery can never be re-sent through this path.
    """
    _require_operations_admin(actor, "resolve an unconfirmed notification delivery")
    resolved_settings = settings if settings is not None else get_settings()
    clean_reason = (reason or "").strip()
    if len(clean_reason) < 4:
        raise CatDomainError(
            DiagnosticErrorCode.NOTIFICATION_DELIVERY_RETRY_REFUSED,
            "A written reason (at least 4 characters) is required to resolve a delivery.",
            http_status=422,
        )
    if resolution not in RECONCILIATION_ACTIONS:
        raise CatDomainError(
            DiagnosticErrorCode.NOTIFICATION_DELIVERY_RETRY_REFUSED,
            (
                "Unsupported resolution: expected one of "
                + ", ".join(RECONCILIATION_ACTIONS)
                + "."
            ),
            http_status=422,
            diagnostics={"supported": list(RECONCILIATION_ACTIONS)},
        )
    delivery = session.get(NotificationDelivery, delivery_id)
    if delivery is None or delivery.organisation_id != actor.organisation_id:
        raise CatDomainError(
            DiagnosticErrorCode.RESOURCE_NOT_FOUND, "Delivery not found.", http_status=404
        )
    if delivery.status not in channels.RESOLVABLE_STATUSES:
        raise CatDomainError(
            DiagnosticErrorCode.NOTIFICATION_DELIVERY_RETRY_REFUSED,
            (
                "Only a delivery whose acceptance is unconfirmed can be resolved; this delivery is "
                f"'{delivery.status}'."
            ),
            http_status=409,
            diagnostics={"status": delivery.status},
        )
    now = utcnow()
    if resolution == RECONCILIATION_CONFIRM_DELIVERED:
        delivery.status = channels.STATUS_DELIVERED
        delivery.delivered_at = delivery.delivered_at or now
        delivery.last_error_class = ""
        delivery.last_error_at = None
    else:
        budget = max(1, int(resolved_settings.notification_delivery_max_attempts))
        delivery.status = channels.STATUS_PENDING
        delivery.next_attempt_at = now
        # A fresh budget above the current count: history is never rewritten, so the attempt counter
        # cannot be reset and the row still shows how many times delivery was actually tried.
        delivery.max_attempts = int(delivery.attempt_count or 0) + budget
        delivery.last_error_class = "operator_requeued_unconfirmed"
    delivery.lease_owner = None
    delivery.lease_expires_at = None
    delivery.updated_at = now
    record_audit_event(
        session,
        organisation_id=actor.organisation_id,
        project_id=None,
        actor_id=actor.user_id,
        action="notification.delivery_reconciled",
        entity_type="notification_delivery",
        entity_id=delivery.id,
        summary=(
            f"Delivery {delivery.channel} unconfirmed acceptance resolved as '{resolution}' "
            "by an administrator."
        ),
        metadata={
            "reason": clean_reason[:500],
            "resolution": resolution,
            "previous_status": channels.STATUS_UNKNOWN,
            "channel": delivery.channel,
            "attempt_count": int(delivery.attempt_count or 0),
            "duplicate_risk_accepted": resolution == RECONCILIATION_REQUEUE,
        },
    )
    session.commit()
    return {
        "delivery": outbox.delivery_payload(delivery, include_internal=True),
        "resolution": resolution,
        "requeued": resolution == RECONCILIATION_REQUEUE,
    }


# ══════════════════════════════════════════════════════════════════════════════
# Invocation topology (documented in the operations guide, surfaced in the UI)
# ══════════════════════════════════════════════════════════════════════════════


def invocation_topology(session: Session, *, actor: ActorContext) -> dict[str, Any]:
    """What exists, what must be invoked, and what the platform does not provide."""
    _require_operations_view(actor, "read worker invocation topology")
    del session
    return {
        "commands": [
            {
                "name": "sla_evaluation",
                "command": "python -m app.workers.sla_scheduler --once",
                "purpose": "Evaluate stage SLAs and raise escalations (Phase 18).",
            },
            {
                "name": "notification_delivery",
                "command": "python -m app.workers.notification_delivery --once",
                "purpose": "Deliver queued in-app/email notifications with leases and retries.",
            },
            {
                "name": "operational_cycle",
                "command": "python -m app.workers.operational_cycle --once",
                "purpose": (
                    "Run both workers in one guarded cycle: SLA evaluation first, then delivery, so an "
                    "escalation raised in this cycle is delivered in the same cycle."
                ),
            },
        ],
        "ordering": "sla_evaluation -> notification_delivery",
        "overlap_guard": (
            "The operational cycle takes a database lock row (operational_job_locks). A second "
            "concurrent cycle exits with code 3 instead of duplicating work."
        ),
        "exit_codes": {
            "0": "the step(s) succeeded",
            "1": "at least one step reported a failure",
            "2": "the command was invoked without --once (unsupported)",
            "3": "another operational cycle holds the lock; nothing was run",
        },
        "scheduler_provided_by_platform": False,
        "installed_vs_invoked": (
            "Installed code is not a running worker. Nothing is delivered until an operator or an "
            "external scheduler invokes one of these commands."
        ),
    }


__all__ = [
    "DEFAULT_PAGE_SIZE",
    "RECONCILIATION_ACTIONS",
    "RECONCILIATION_CONFIRM_DELIVERED",
    "RECONCILIATION_REQUEUE",
    "delivery_attempts",
    "delivery_catalogue",
    "get_preferences",
    "in_app_visibility_predicate",
    "invocation_topology",
    "my_deliveries",
    "notification_detail",
    "notification_is_visible",
    "notification_items_payload",
    "operations_deliveries",
    "operations_health",
    "resolve_unknown_delivery",
    "retry_delivery",
    "update_preferences",
    "visible_own_notification",
]
