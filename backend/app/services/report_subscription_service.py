"""Phase 23 — subscription governance, scheduled generation and automated distribution.

This service is the *governance* layer between three things that already exist and are deliberately not
modified in their responsibilities:

* **Phase 22 reporting** produces every figure and freezes it as evidence
  (``reporting_service.create_snapshot`` → ``report_snapshots``).
* **Phase 20 scheduling** supplies the window arithmetic, the lease pattern, the bounded tick and the
  retry semantics (``app.domain.scheduling``, ``operational_job_locks``).
* **Phase 19 delivery** owns the durable outbox, its attempts, its idempotency keys and its honest
  statuses (``notification_outbox``, ``notification_worker``, ``email_transport``).

What this module adds is the part none of them should own: **who is allowed to be told what, how often, and
with what evidence that they were**.

The rules that shape every function here
----------------------------------------
1. **Scope is applied in SQL, in this layer.** Every read and write is filtered by ``organisation_id`` and,
   for a PM, by project management. The frontend is never trusted to narrow anything: it chooses *what to
   display*, never *what is permitted*.
2. **Nothing is generated that a person could not have generated.** Generation calls
   ``create_snapshot(actor=<the subscription's authorising principal>)``, so the subscription inherits the
   Phase 22 role rules, section validation, window resolution, content hash and audit trail. There is no
   second report builder.
3. **A recipient is authorised at generation *and* again at delivery.** Between those two moments a person
   can be reassigned, deactivated or removed from a project; the second check is what makes the first one
   safe. A lost grant produces a recorded suppression, never a send.
4. **Idempotency is structural.** ``UNIQUE (subscription_id, report_window_key)`` and Phase 19's
   ``UNIQUE (organisation_id, idempotency_key)`` decide what happened. Retries update rows; they never
   insert duplicates.
5. **Honesty is a feature.** No figure, title, recipient address or report body appears in a summary, log,
   error class or diagnostic. A channel that cannot deliver is reported ``deferred``/``disabled``;
   never ``sent``.
6. **CAS for mutable state.** Every administrative change names the ``version`` it read, so two
   administrators editing one subscription cannot silently overwrite each other, and every change is
   attributed.

There is no scheduler here. ``run_reporting_tick`` is a bounded, run-once function called by
``python -m app.workers.reporting --once``; nothing in the FastAPI lifespan invokes it.
"""

from __future__ import annotations

import threading
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any, Final

from sqlalchemy import and_, delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db.models import (
    AuditEvent,
    Notification,
    NotificationDelivery,
    NotificationDeliveryAttempt,
    Project,
    ProjectClientMembership,
    ReportSnapshot,
    ReportSubscription,
    ReportSubscriptionEvent,
    ReportSubscriptionExecution,
    User,
    ensure_utc,
    utcnow,
)
from app.domain import scheduling
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode
from app.domain.notification_channels import (
    CHANNEL_EMAIL,
    CHANNEL_IN_APP,
    CATEGORY_BY_KEY,
    EMAIL_ELIGIBLE_ROLES,
    STATUS_DELIVERED,
    STATUS_FAILED,
    STATUS_PENDING,
    STATUS_PROCESSING,
    STATUS_RETRYABLE_FAILED,
    STATUS_SUPPRESSED,
    STATUS_UNKNOWN,
)
from app.reporting import recipients as recipient_policy
from app.reporting import subscriptions as policy
from app.reporting.catalogue import REPORT_KIND_LABELS, REPORT_KINDS
from app.reporting.recipients import RecipientVerdict
from app.reporting.subscriptions import (
    DefinitionInput,
    RecipientPlan,
    SubscriptionDefinition,
    SubscriptionPolicyError,
)
from app.reporting.windows import resolve_window
from app.security.auth import ActorContext, require_roles
from app.security.permissions import is_org_manager
from app.services import notification_outbox, operational_cycle, reporting_service
from app.services.audit_service import record_audit_event

#: Category every scheduled-report notification carries. Declared here (and in the Phase 19 catalogue) so a
#: preference matrix has one name for it.
NOTIFICATION_CATEGORY: Final[str] = "report_delivery"
NOTIFICATION_KIND: Final[str] = "scheduled_report"

#: Lock key prefix for the reporting tick, separate from the Phase 19/20 cycle keys.
TICK_LOCK_PREFIX: Final[str] = "reporting-tick"

#: Bounded batch defaults. One tick can never become an unbounded run.
DEFAULT_MAX_WINDOWS_PER_TICK: Final[int] = 25
MAX_WINDOWS_PER_TICK: Final[int] = 200
#: The lease a recovery pass takes while it resumes distribution. Short on purpose: recovery work is a
#: handful of inserts, and a longer lease would delay the next pass from cleaning up a recoverer that itself
#: died mid-resume (which the ``delivering`` guard above then handles).
RECOVERY_LEASE_SECONDS: Final[int] = 120
DEFAULT_LEASE_SECONDS: Final[int] = 900
MIN_LEASE_SECONDS: Final[int] = 60
MAX_LEASE_SECONDS: Final[int] = 7200
LEASE_RENEW_MIN_SECONDS: Final[int] = 30
LEASE_RENEW_MAX_SECONDS: Final[int] = 300

#: How many upcoming windows a preview resolves.
PREVIEW_WINDOWS: Final[int] = 3

DEFAULT_PAGE_SIZE: Final[int] = 25
MAX_PAGE_SIZE: Final[int] = 100

#: Outcomes a subscription payload reports per channel, in the vocabulary the UI renders.
DELIVERY_STATE_LABELS: Final[dict[str, str]] = {
    "not_run": "Never executed",
    "pending": "Queued",
    "processing": "Delivering",
    "delivered": "Delivered",
    "retryable_failed": "Retrying",
    "failed": "Failed",
    "suppressed": "Not sent",
    "partial": "Partially delivered",
    "unknown": "Unconfirmed",
    "deferred": "Deferred — transport not configured",
    "disabled": "Disabled",
    "withheld": "Withheld",
}


# ══════════════════════════════════════════════════════════════════════════════
# Errors and small helpers
# ══════════════════════════════════════════════════════════════════════════════
def _invalid(message: str) -> CatDomainError:
    return CatDomainError(
        DiagnosticErrorCode.REPORT_SUBSCRIPTION_INVALID,
        message,
        http_status=422,
    )


def _forbidden(message: str) -> CatDomainError:
    return CatDomainError(
        DiagnosticErrorCode.AUTHORIZATION_DENIED, message, http_status=403
    )


def _not_found(what: str = "Subscription") -> CatDomainError:
    # The same 404 for "does not exist" and "exists in another tenant": a distinguishable answer would be an
    # existence oracle across tenants.
    return CatDomainError(
        DiagnosticErrorCode.RESOURCE_NOT_FOUND,
        f"{what} not found.",
        http_status=404,
    )


def _conflict(message: str) -> CatDomainError:
    return CatDomainError(
        DiagnosticErrorCode.REPORT_SUBSCRIPTION_CONFLICT, message, http_status=409
    )


def _iso(value: datetime | None) -> str | None:
    moment = ensure_utc(value)
    return moment.isoformat() if moment is not None else None


def _clean(value: Any, *, limit: int = 2000) -> str:
    return str(value or "").strip()[:limit]


def sanitize_error_class(exc: BaseException | str) -> str:
    """A class name only — never a message, which could quote a payload or an address."""
    if isinstance(exc, str):
        safe = "".join(char for char in exc if char.isalnum() or char == "_")
        return safe[:120]
    return type(exc).__name__[:120]


def _weekdays_from_csv(value: str | None) -> list[int] | None:
    if not value:
        return None
    parts = [part.strip() for part in str(value).split(",") if part.strip()]
    resolved: list[int] = []
    for part in parts:
        try:
            resolved.append(int(part))
        except ValueError:
            continue
    return resolved or None


def _csv_from_weekdays(values: Sequence[int]) -> str:
    return ",".join(str(int(value)) for value in sorted(set(int(v) for v in values)))


def _window_for_row(row: ReportSubscription) -> scheduling.Window | None:
    """The *current* window of a subscription, from the persisted cadence (Phase 20 arithmetic)."""
    spec = spec_for_row(row)
    return scheduling.latest_window(spec, ensure_utc(utcnow()) or utcnow())


def spec_for_row(row: ReportSubscription) -> scheduling.ScheduleSpec:
    """Rebuild the validated cadence from a persisted row (mirrors ``schedule_service.spec_for``)."""
    return scheduling.ScheduleSpec.from_values(
        cadence=row.cadence,
        timezone=row.timezone,
        interval_minutes=row.interval_minutes,
        daily_at=row.daily_at,
        weekdays=_weekdays_from_csv(row.weekdays),
        anchor_at=ensure_utc(row.anchor_at),
        day_of_month=row.day_of_month,
    )


def definition_for_row(row: ReportSubscription) -> SubscriptionDefinition:
    """The validated definition a persisted row represents, rebuilt through the same validation."""
    return policy.build_definition(
        DefinitionInput(
            subscription_key=row.subscription_key,
            name=row.name,
            description=row.description,
            report_kind=row.report_kind,
            project_id=row.project_id,
            sections=list(row.sections_json or []),
            window_preset=row.window_preset,
            window_days=row.window_days,
            window_end_offset_days=row.window_end_offset_days,
            cadence=row.cadence,
            timezone=row.timezone,
            interval_minutes=row.interval_minutes,
            daily_at=row.daily_at,
            weekdays=_weekdays_from_csv(row.weekdays),
            day_of_month=row.day_of_month,
            anchor_at=ensure_utc(row.anchor_at),
            channels=list(row.channels_json or []),
            recipient_mode=row.recipient_mode,
            recipients=list(row.recipients_json or []),
            catch_up_policy=row.catch_up_policy,
            grace_seconds=row.grace_seconds,
            max_catchup_hours=row.max_catchup_hours,
            max_attempts=row.max_attempts,
            retry_base_seconds=row.retry_base_seconds,
            retry_max_seconds=row.retry_max_seconds,
        ),
        authority=policy.authority_for("admin"),
    )


# ══════════════════════════════════════════════════════════════════════════════
# Authorisation (service layer — never the frontend)
# ══════════════════════════════════════════════════════════════════════════════
def authority_for_actor(actor: ActorContext) -> policy.AuthoringAuthority:
    return policy.authority_for(actor.role)


def require_read(actor: ActorContext, action: str = "read report subscriptions") -> None:
    authority = authority_for_actor(actor)
    if not authority.can_read:
        raise _forbidden(f"Role '{actor.role}' is not permitted to {action}.")


def _require_manage(actor: ActorContext, action: str) -> None:
    require_read(actor, action)
    authority = authority_for_actor(actor)
    if not (authority.can_manage_project_scoped or authority.can_manage_organisation_wide):
        raise _forbidden(f"Role '{actor.role}' is not permitted to {action}.")


def _scope_statement(actor: ActorContext):
    """The tenant scope, plus the PM's project scope, applied **in SQL**.

    A PM sees the project-scoped subscriptions of projects they manage. Managers see the whole tenant. A
    contributor sees nothing: authoring policy already refuses them, and this is the second, structural
    layer that keeps a future route from leaking one.
    """
    stmt = select(ReportSubscription).where(
        ReportSubscription.organisation_id == actor.organisation_id
    )
    if actor.role == "pm":
        managed = select(Project.id).where(
            Project.organisation_id == actor.organisation_id,
            Project.project_manager_id == actor.user_id,
        )
        stmt = stmt.where(
            ReportSubscription.project_id.is_not(None),
            ReportSubscription.project_id.in_(managed),
        )
    elif not is_org_manager(actor):
        # Not a manager and not a PM: no subscription is visible.
        stmt = stmt.where(False)  # noqa: E712 - explicit "nothing", not a truthiness test
    return stmt


def _load(session: Session, actor: ActorContext, subscription_id: str) -> ReportSubscription:
    """Load a subscription this actor may act on, or raise the tenant-uniform 404.

    Existence is deliberately indistinguishable from a foreign id: the scope predicate is part of the query,
    so a subscription in another tenant returns ``None`` and the caller sees the same 404 it would for a
    random uuid.
    """
    row = session.scalar(
        _scope_statement(actor).where(ReportSubscription.id == (subscription_id or "").strip())
    )
    if row is None:
        raise _not_found()
    return row


# ══════════════════════════════════════════════════════════════════════════════
# Project management check
# ══════════════════════════════════════════════════════════════════════════════
def _manages_project(session: Session, actor: ActorContext, project_id: str) -> bool:
    """Whether this actor may bind a subscription to this project.

    Managers may; a PM may only for a project they manage; anybody else may not. The check reads the project
    *in this tenant*, so a foreign project id is indistinguishable from a missing one.
    """
    project = session.get(Project, project_id)
    if project is None or project.organisation_id != actor.organisation_id:
        raise _not_found("Project")
    if is_org_manager(actor):
        return True
    if actor.role == "pm" and str(project.project_manager_id or "") == actor.user_id:
        return True
    raise _forbidden(
        "A subscription may only be bound to a project you manage."
    )


# ══════════════════════════════════════════════════════════════════════════════
# Governance events
# ══════════════════════════════════════════════════════════════════════════════
def _record_event(
    session: Session,
    *,
    subscription: ReportSubscription,
    event: str,
    summary: str,
    actor_id: str | None,
    metadata: dict[str, Any] | None = None,
    execution_id: str | None = None,
    audit: bool = True,
) -> ReportSubscriptionEvent:
    """Append one governance event, and (for human actions) one platform audit row.

    ``actor_id`` is ``None`` for tick-driven events — an automatic retry has no human author, and inventing
    one would falsify the ledger. The two records carry the same actor so they cannot disagree.
    """
    now = utcnow()
    row = ReportSubscriptionEvent(
        organisation_id=subscription.organisation_id,
        subscription_id=subscription.id,
        execution_id=execution_id,
        actor_id=actor_id,
        event=event[:64],
        summary=summary[:2000],
        metadata_json=metadata or {},
        created_at=now,
    )
    session.add(row)
    if audit and actor_id is not None:
        record_audit_event(
            session,
            organisation_id=subscription.organisation_id,
            project_id=subscription.project_id,
            actor_id=actor_id,
            action=f"reporting.{event}",
            entity_type="report_subscription",
            entity_id=subscription.id,
            summary=summary,
            metadata={
                "subscription_key": subscription.subscription_key,
                "report_kind": subscription.report_kind,
                **(metadata or {}),
            },
        )
    session.flush()
    return row


# ══════════════════════════════════════════════════════════════════════════════
# Serialisation
# ══════════════════════════════════════════════════════════════════════════════
#: Worst-first ordering for the *headline* delivery state. A headline that says "Delivered" while a channel
#: was suppressed or deferred would be exactly the kind of half-truth this phase exists to prevent, so the
#: headline reports the least-good real outcome and the per-channel detail explains it.
_STATE_SEVERITY: Final[tuple[str, ...]] = (
    "failed",
    "unknown",
    "deferred",
    "pending",
    "partial",
    "suppressed",
    "delivered",
)


def _channel_state(counts: dict[str, int]) -> str:
    """One channel's outcome, from its own ledger counts."""
    states = {status for status, count in counts.items() if int(count or 0) > 0}
    if not states:
        return "not_run"
    if STATUS_UNKNOWN in states:
        return "unknown"
    if STATUS_FAILED in states:
        return "failed"
    if states & {"deferred", "disabled"}:
        return "deferred"
    if states & {STATUS_PENDING, STATUS_PROCESSING, STATUS_RETRYABLE_FAILED}:
        return "pending" if STATUS_DELIVERED not in states else "partial"
    if states <= {STATUS_SUPPRESSED}:
        return "suppressed"
    if STATUS_DELIVERED in states:
        return "delivered"
    return "pending"


def _delivery_state(execution: ReportSubscriptionExecution | None) -> dict[str, Any]:
    """Per-channel delivery state, read from the Phase 19 ledger rather than assumed.

    This is the single most important honesty surface in the phase. A channel with no ledger rows says
    ``not_run``; a channel whose rows are all ``deferred`` says ``deferred``; a channel disabled by the
    recipient's own preference says ``suppressed`` — and **no combination is ever reported as "sent" unless
    something was actually accepted**.
    """
    if execution is None:
        return {"state": "not_run", "label": DELIVERY_STATE_LABELS["not_run"], "channels": {}}
    summary = (execution.recipient_summary_json or {}).get("channel_outcomes") or {}
    channels: dict[str, Any] = {}
    for channel, counts in summary.items():
        state = _channel_state(counts or {})
        channels[str(channel)] = {
            "state": state,
            "label": DELIVERY_STATE_LABELS.get(state, state),
            "counts": counts or {},
        }
    if not channels:
        # An execution that produced a report but queued nothing (nobody was authorised) still has a
        # truthful answer, and it is the execution's own recorded aggregate.
        recorded = execution.delivery_status or ""
        if recorded:
            return {
                "state": recorded,
                "label": DELIVERY_STATE_LABELS.get(recorded, recorded),
                "channels": {},
            }
        return {"state": "not_run", "label": DELIVERY_STATE_LABELS["not_run"], "channels": {}}
    present = {detail["state"] for detail in channels.values()}
    headline = next((state for state in _STATE_SEVERITY if state in present), "pending")
    return {
        "state": headline,
        "label": DELIVERY_STATE_LABELS.get(headline, headline),
        "channels": channels,
    }


def _execution_payload(row: ReportSubscriptionExecution | None) -> dict[str, Any] | None:
    if row is None:
        return None
    summary = row.recipient_summary_json or {}
    return {
        "id": row.id,
        "subscription_id": row.subscription_id,
        "subscription_version": row.subscription_version,
        "report_window_key": row.report_window_key,
        "window_start_at": _iso(row.window_start_at),
        "scheduled_for": _iso(row.scheduled_for),
        "trigger": row.trigger,
        "status": row.status,
        "attempt_count": row.attempt_count,
        "max_attempts": row.max_attempts,
        "next_attempt_at": _iso(row.next_attempt_at),
        "started_at": _iso(row.started_at),
        "finished_at": _iso(row.finished_at),
        "duration_ms": row.duration_ms,
        "snapshot_id": row.snapshot_id,
        "generation_status": row.generation_status,
        "delivery_status": row.delivery_status,
        "error_class": row.error_class,
        "requested_by_id": row.requested_by_id,
        # Recipient *ids and verdict counts* only: no address, no figure, no report content.
        "recipients": summary.get("recipients") or [],
        "recipient_counts": {
            "requested": summary.get("requested", 0),
            "authorized": summary.get("authorized", 0),
            "denied": summary.get("denied", 0),
            "denied_by_verdict": summary.get("denied_by_verdict") or {},
        },
        "channel_outcomes": summary.get("channel_outcomes") or {},
        "delivery": _delivery_state(row),
        "created_at": _iso(row.created_at),
    }


def _last_execution(session: Session, subscription_id: str) -> ReportSubscriptionExecution | None:
    return session.scalar(
        select(ReportSubscriptionExecution)
        .where(ReportSubscriptionExecution.subscription_id == subscription_id)
        .order_by(
            ReportSubscriptionExecution.window_start_at.desc(),
            ReportSubscriptionExecution.created_at.desc(),
        )
        .limit(1)
    )


def _live_execution(
    session: Session, subscription_id: str, now: datetime
) -> ReportSubscriptionExecution | None:
    """A window another worker currently holds, or ``None``.

    "Live" means *somebody owns this window right now*: a claimed or running row with a lease that has not
    expired. A row with **no owner and no lease** is not live, whoever wrote it — a manual run queues a
    window exactly that way (owner cleared, lease cleared) so that the next tick claims it. Treating such a
    row as live would make an operator's "run this now" request permanently deferred: the tick would skip the
    subscription on every pass because the subscription appears busy with work that does not exist.
    """
    return session.scalar(
        select(ReportSubscriptionExecution)
        .where(
            ReportSubscriptionExecution.subscription_id == subscription_id,
            ReportSubscriptionExecution.status.in_(
                (scheduling.STATUS_CLAIMED, scheduling.STATUS_RUNNING)
            ),
            ReportSubscriptionExecution.lease_owner != "",
            ReportSubscriptionExecution.lease_expires_at.is_not(None),
            ReportSubscriptionExecution.lease_expires_at > now,
        )
        .order_by(ReportSubscriptionExecution.window_start_at.desc())
        .limit(1)
    )


def _failed_execution(session: Session, subscription_id: str):
    return session.scalar(
        select(ReportSubscriptionExecution)
        .where(
            ReportSubscriptionExecution.subscription_id == subscription_id,
            ReportSubscriptionExecution.status == scheduling.STATUS_FAILED,
            ReportSubscriptionExecution.attempt_count
            < ReportSubscriptionExecution.max_attempts,
        )
        .order_by(ReportSubscriptionExecution.next_attempt_at.asc())
        .limit(1)
    )


def _subscription_payload(
    session: Session,
    row: ReportSubscription,
    *,
    now: datetime,
    settings: Settings | None = None,
    include_recipients: bool = True,
) -> dict[str, Any]:
    """The API shape of one subscription, with next/last execution and *honest* delivery state."""
    resolved_settings = settings if settings is not None else get_settings()
    spec = spec_for_row(row)
    described = scheduling.describe_schedule_window(spec, now)
    last = _last_execution(session, row.id)
    live = _live_execution(session, row.id, now)
    failed = _failed_execution(session, row.id)
    channels = list(row.channels_json or [])
    email_configured = _email_is_configured(resolved_settings)

    payload: dict[str, Any] = {
        "id": row.id,
        "subscription_key": row.subscription_key,
        "name": row.name,
        "description": row.description,
        "status": row.status,
        "status_label": policy.status_label(row.status),
        "report_kind": row.report_kind,
        "report_label": REPORT_KIND_LABELS.get(row.report_kind, row.report_kind),
        "project_id": row.project_id,
        "sections": list(row.sections_json or []),
        "period": {
            "window_preset": row.window_preset,
            "window_days": row.window_days,
            "window_end_offset_days": row.window_end_offset_days,
            "description": policy.ReportingPeriod(
                preset=row.window_preset,
                window_days=row.window_days,
                window_end_offset_days=row.window_end_offset_days,
            ).describe(),
        },
        "cadence": row.cadence,
        "cadence_summary": described.get("cadence_summary"),
        "timezone": row.timezone,
        "next_window": described.get("next_window"),
        "next_window_at": described.get("next_window_at"),
        "latest_window": described.get("latest_window"),
        "day_clamped": described.get("day_clamped"),
        "channels": channels,
        "email_configured": email_configured,
        "channels_detail": [
            {
                "channel": channel,
                "state": _channel_declared_state(
                    channel,
                    email_configured=email_configured,
                    status=row.status,
                ),
                "label": DELIVERY_STATE_LABELS[
                    _channel_declared_state(
                        channel,
                        email_configured=email_configured,
                        status=row.status,
                    )
                ],
            }
            for channel in channels
        ],
        "recipient_mode": row.recipient_mode,
        "recipients": list(row.recipients_json or []) if include_recipients else [],
        "last_execution": _execution_payload(last),
        "delivery": _delivery_state(last),
        "running": live is not None,
        "retry": (
            {
                "execution_id": failed.id,
                "attempt_count": failed.attempt_count,
                "max_attempts": failed.max_attempts,
                "next_attempt_at": _iso(failed.next_attempt_at),
                "error_class": failed.error_class,
            }
            if failed is not None
            else None
        ),
        "condition": policy.condition_label(
            status=row.status,
            email_configured=email_configured,
            has_email_channel=CHANNEL_EMAIL in channels,
        ),
        "version": row.version,
        "paused_at": _iso(row.paused_at),
        "revoked_at": _iso(row.revoked_at),
        "revoked_reason": row.revoked_reason,
        "created_by_id": row.created_by_id,
        "updated_by_id": row.updated_by_id,
        "created_at": _iso(row.created_at),
        "updated_at": _iso(row.updated_at),
    }
    return payload


def _email_is_configured(settings: Settings) -> bool:
    """Whether an email transport is *actually* available in this deployment.

    Asked of the transport factory rather than by inspecting settings: the single source of truth for "can
    we send" is the transport itself, which is what the Phase 19 worker uses when it decides to defer.
    """
    try:
        from app.services import email_transport

        transport = email_transport.create_email_transport(settings)
        return bool(transport.is_available())
    except Exception:  # noqa: BLE001 - a broken transport is "not configured", not an exception to raise
        return False


def _channel_declared_state(channel: str, *, email_configured: bool, status: str) -> str:
    if status == policy.STATUS_REVOKED:
        return "disabled"
    if channel == CHANNEL_EMAIL and not email_configured:
        return "deferred"
    return "pending"


# ══════════════════════════════════════════════════════════════════════════════
# Governance: create / update / pause / resume / revoke
# ══════════════════════════════════════════════════════════════════════════════
def _apply_definition(row: ReportSubscription, definition: SubscriptionDefinition) -> None:
    row.name = definition.name
    row.description = definition.description
    row.report_kind = definition.report_kind
    row.project_id = definition.project_id
    row.sections_json = list(definition.sections)
    row.window_preset = definition.period.preset
    row.window_days = definition.period.window_days
    row.window_end_offset_days = definition.period.window_end_offset_days
    row.timezone = definition.timezone
    row.cadence = definition.cadence
    row.interval_minutes = definition.spec.interval_minutes if definition.spec else 60
    row.daily_at = definition.spec.daily_at if definition.spec else "06:00"
    row.weekdays = _csv_from_weekdays(definition.weekdays)
    row.day_of_month = definition.day_of_month
    row.anchor_at = ensure_utc(definition.anchor_at)
    row.channels_json = list(definition.channels)
    row.recipient_mode = definition.recipient_plan.mode
    row.recipients_json = list(definition.recipient_plan.entries)
    row.catch_up_policy = definition.catch_up_policy
    row.grace_seconds = definition.grace_seconds
    row.max_catchup_hours = definition.max_catchup_hours
    row.max_attempts = definition.max_attempts
    row.retry_base_seconds = definition.retry_base_seconds
    row.retry_max_seconds = definition.retry_max_seconds


def _validate_project_and_recipients(
    session: Session,
    *,
    actor: ActorContext,
    definition: SubscriptionDefinition,
) -> None:
    """Checks that need live data: project authority, and whether *anybody* would receive the report.

    A subscription whose entire audience is unauthorised is refused at authoring time. It would otherwise be
    a silent no-op that an administrator believes is working — the exact failure mode this phase exists to
    prevent. It is *not* refused at execution time: by then people may legitimately have lost access, and the
    honest answer is an execution that records the suppression.
    """
    if definition.project_id:
        _manages_project(session, actor, definition.project_id)
    verdicts = recipient_policy.resolve_recipients(
        session,
        organisation_id=actor.organisation_id,
        report_kind=definition.report_kind,
        project_id=definition.project_id,
        plan=definition.recipient_plan,
    )
    if not any(verdict.authorized for verdict in verdicts):
        problems = sorted({verdict.verdict for verdict in verdicts}) or ["empty"]
        raise _invalid(
            "No requested recipient is authorised to receive this report "
            f"({', '.join(problems)}). A subscription nobody may receive would be a silent no-op."
        )


def create_subscription(
    session: Session,
    *,
    actor: ActorContext,
    values: DefinitionInput,
    reason: str,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Author a subscription. Every field is validated, and the author is recorded."""
    _require_manage(actor, "create a report subscription")
    _require_reason(reason, "create a subscription")
    authority = authority_for_actor(actor)
    if not values.project_id and not authority.can_manage_organisation_wide:
        raise _forbidden(
            f"Role '{actor.role}' may only author a project-scoped subscription."
        )
    try:
        definition = policy.build_definition(values, authority=authority)
    except SubscriptionPolicyError as exc:
        raise _invalid(str(exc)) from exc
    _validate_project_and_recipients(session, actor=actor, definition=definition)

    exists = session.scalar(
        select(ReportSubscription.id).where(
            ReportSubscription.organisation_id == actor.organisation_id,
            ReportSubscription.subscription_key == definition.subscription_key,
        )
    )
    if exists is not None:
        raise _conflict(
            f"A subscription with key '{definition.subscription_key}' already exists in this organisation."
        )

    now = utcnow()
    row = ReportSubscription(
        id=str(uuid.uuid4()),
        organisation_id=actor.organisation_id,
        subscription_key=definition.subscription_key,
        name=definition.name,
        description=definition.description,
        report_kind=definition.report_kind,
        project_id=definition.project_id,
        sections_json=list(definition.sections),
        window_preset=definition.period.preset,
        window_days=definition.period.window_days,
        window_end_offset_days=definition.period.window_end_offset_days,
        window_calendar_month=definition.period.preset
        == policy.WINDOW_PRESET_CALENDAR_MONTH,
        timezone=definition.timezone,
        cadence=definition.cadence,
        interval_minutes=definition.spec.interval_minutes if definition.spec else 60,
        daily_at=definition.spec.daily_at if definition.spec else "06:00",
        weekdays=_csv_from_weekdays(definition.weekdays),
        day_of_month=definition.day_of_month,
        anchor_at=ensure_utc(definition.anchor_at) or now,
        channels_json=list(definition.channels),
        recipient_mode=definition.recipient_plan.mode,
        recipients_json=list(definition.recipient_plan.entries),
        status=policy.STATUS_ACTIVE,
        catch_up_policy=definition.catch_up_policy,
        grace_seconds=definition.grace_seconds,
        max_catchup_hours=definition.max_catchup_hours,
        max_attempts=definition.max_attempts,
        retry_base_seconds=definition.retry_base_seconds,
        retry_max_seconds=definition.retry_max_seconds,
        version=1,
        last_enabled_at=now,
        created_by_id=actor.user_id,
        updated_by_id=actor.user_id,
        created_at=now,
        updated_at=now,
    )
    session.add(row)
    session.flush()
    _record_event(
        session,
        subscription=row,
        event="subscription_created",
        summary=f"Created {definition.report_kind} subscription '{definition.name}'.",
        actor_id=actor.user_id,
        metadata={"reason": _clean(reason, limit=500), "definition": definition.to_dict()},
    )
    session.commit()
    return _subscription_payload(session, row, now=now, settings=settings)


def _require_reason(reason: str | None, action: str) -> str:
    text = _clean(reason, limit=policy.MAX_REASON_LENGTH)
    if len(text) < policy.MIN_REASON_LENGTH:
        raise CatDomainError(
            DiagnosticErrorCode.REPORT_REASON_REQUIRED,
            f"A reason of at least {policy.MIN_REASON_LENGTH} characters is required to {action}.",
            http_status=422,
        )
    return text


#: Fields a change record may name. A closed set, so an unknown key is a 422 rather than a silent no-op.
_MUTABLE_FIELDS: Final[frozenset[str]] = frozenset(
    {
        "name",
        "description",
        "report_kind",
        "project_id",
        "sections",
        "window_preset",
        "window_days",
        "window_end_offset_days",
        "cadence",
        "timezone",
        "interval_minutes",
        "daily_at",
        "weekdays",
        "day_of_month",
        "channels",
        "recipient_mode",
        "recipients",
        "catch_up_policy",
        "grace_seconds",
        "max_catchup_hours",
        "max_attempts",
        "retry_base_seconds",
        "retry_max_seconds",
    }
)


def update_subscription(
    session: Session,
    *,
    actor: ActorContext,
    subscription_id: str,
    changes: dict[str, Any],
    reason: str,
    expected_version: int | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Edit a subscription with compare-and-set and full attribution.

    Two properties matter here and are easy to lose:

    * a **recipient change re-validates the whole audience**, not just the delta, because the new person may
      be unauthorised or may have made the audience unauthorisable as a whole;
    * a **kind or scope change re-validates authoring authority**, so an edit cannot become a privilege
      escalation route that creation would have refused.
    """
    _require_manage(actor, "edit a report subscription")
    text = _require_reason(reason, "edit a subscription")
    row = _load(session, actor, subscription_id)
    if row.status == policy.STATUS_REVOKED:
        raise CatDomainError(
            DiagnosticErrorCode.REPORT_SUBSCRIPTION_REVOKED,
            "This subscription is revoked and cannot be edited. Author a new subscription instead.",
            http_status=409,
        )
    unknown = sorted(set(changes) - _MUTABLE_FIELDS)
    if unknown:
        raise _invalid(f"Unknown or immutable field(s): {', '.join(unknown)}.")
    if expected_version is not None and int(expected_version) != int(row.version):
        raise _conflict(
            f"This subscription was changed by someone else (version {row.version}, "
            f"you read {int(expected_version)}). Reload and re-apply your change."
        )

    current = definition_for_row(row)
    merged = DefinitionInput(
        subscription_key=row.subscription_key,
        name=changes.get("name", current.name),
        description=changes.get("description", current.description),
        report_kind=changes.get("report_kind", current.report_kind),
        project_id=changes.get("project_id", current.project_id),
        sections=changes.get("sections", list(current.sections)),
        window_preset=changes.get("window_preset", current.period.preset),
        window_days=changes.get("window_days", current.period.window_days),
        window_end_offset_days=changes.get(
            "window_end_offset_days", current.period.window_end_offset_days
        ),
        cadence=changes.get("cadence", current.cadence),
        timezone=changes.get("timezone", current.timezone),
        interval_minutes=changes.get("interval_minutes", current.spec.interval_minutes),
        daily_at=changes.get("daily_at", current.spec.daily_at),
        weekdays=changes.get("weekdays", list(current.weekdays)),
        day_of_month=changes.get("day_of_month", current.day_of_month),
        channels=changes.get("channels", list(current.channels)),
        recipient_mode=changes.get("recipient_mode", current.recipient_plan.mode),
        recipients=changes.get("recipients", list(current.recipient_plan.entries)),
        catch_up_policy=changes.get("catch_up_policy", current.catch_up_policy),
        grace_seconds=changes.get("grace_seconds", current.grace_seconds),
        max_catchup_hours=changes.get("max_catchup_hours", current.max_catchup_hours),
        max_attempts=changes.get("max_attempts", current.max_attempts),
        retry_base_seconds=changes.get("retry_base_seconds", current.retry_base_seconds),
        retry_max_seconds=changes.get("retry_max_seconds", current.retry_max_seconds),
    )
    try:
        definition = policy.build_definition(merged, authority=authority_for_actor(actor))
    except SubscriptionPolicyError as exc:
        raise _invalid(str(exc)) from exc
    _validate_project_and_recipients(session, actor=actor, definition=definition)

    before = current.to_dict()
    after = definition.to_dict()
    changed = {
        key: {"before": before.get(key), "after": after.get(key)}
        for key in sorted(_MUTABLE_FIELDS)
        if key in changes
    }
    _apply_definition(row, definition)
    row.version = int(row.version) + 1
    row.updated_by_id = actor.user_id
    row.updated_at = utcnow()
    if row.status == policy.STATUS_PAUSED and not changes.get("status"):
        # Editing a paused subscription does not silently resume it.
        row.last_enabled_at = row.last_enabled_at
    session.flush()
    _record_event(
        session,
        subscription=row,
        event="subscription_updated",
        summary=f"Updated subscription '{row.name}' ({len(changed)} field(s) changed).",
        actor_id=actor.user_id,
        metadata={
            "reason": text,
            "version_before": int(row.version) - 1,
            "version_after": int(row.version),
            "changed": changed,
        },
    )
    session.commit()
    return _subscription_payload(session, row, now=utcnow(), settings=settings)


def _transition(
    session: Session,
    *,
    actor: ActorContext,
    subscription_id: str,
    target: str,
    reason: str,
    settings: Settings | None,
) -> dict[str, Any]:
    _require_manage(actor, f"{target} a report subscription")
    text = _require_reason(reason, f"{target} a subscription")
    row = _load(session, actor, subscription_id)
    now = utcnow()

    if target == policy.STATUS_REVOKED:
        if row.status == policy.STATUS_REVOKED:
            raise CatDomainError(
                DiagnosticErrorCode.REPORT_SUBSCRIPTION_REVOKED,
                "This subscription is already revoked.",
                http_status=409,
            )
        row.status = policy.STATUS_REVOKED
        row.revoked_at = now
        row.revoked_by_id = actor.user_id
        row.revoked_reason = text
    elif target == policy.STATUS_PAUSED:
        if row.status == policy.STATUS_REVOKED:
            raise CatDomainError(
                DiagnosticErrorCode.REPORT_SUBSCRIPTION_REVOKED,
                "A revoked subscription cannot be paused: revocation is terminal.",
                http_status=409,
            )
        if row.status == policy.STATUS_PAUSED:
            raise _conflict("This subscription is already paused.")
        row.status = policy.STATUS_PAUSED
        row.paused_at = now
        row.paused_by_id = actor.user_id
    elif target == policy.STATUS_ACTIVE:
        if row.status == policy.STATUS_REVOKED:
            raise CatDomainError(
                DiagnosticErrorCode.REPORT_SUBSCRIPTION_REVOKED,
                "A revoked subscription cannot be resumed. Author a new subscription instead.",
                http_status=409,
            )
        if row.status == policy.STATUS_ACTIVE:
            raise _conflict("This subscription is already active.")
        # Resuming re-validates the audience: a pause may have outlived the access that justified it.
        definition = definition_for_row(row)
        _validate_project_and_recipients(session, actor=actor, definition=definition)
        row.status = policy.STATUS_ACTIVE
        row.paused_at = None
        row.paused_by_id = None
        row.last_enabled_at = now
    else:  # pragma: no cover - the caller is internal and the set is closed
        raise _invalid(f"Unknown target status {target!r}.")

    row.version = int(row.version) + 1
    row.updated_by_id = actor.user_id
    row.updated_at = now
    session.flush()
    event = {
        policy.STATUS_PAUSED: "subscription_paused",
        policy.STATUS_ACTIVE: "subscription_resumed",
        policy.STATUS_REVOKED: "subscription_revoked",
    }[target]
    verb = {
        policy.STATUS_PAUSED: "Paused",
        policy.STATUS_ACTIVE: "Resumed",
        policy.STATUS_REVOKED: "Revoked",
    }[target]
    _record_event(
        session,
        subscription=row,
        event=event,
        summary=f"{verb} subscription '{row.name}'.",
        actor_id=actor.user_id,
        metadata={"reason": text, "version_after": int(row.version)},
    )
    session.commit()
    return _subscription_payload(session, row, now=now, settings=settings)


def pause_subscription(session: Session, *, actor: ActorContext, subscription_id: str, reason: str) -> dict[str, Any]:
    return _transition(
        session,
        actor=actor,
        subscription_id=subscription_id,
        target=policy.STATUS_PAUSED,
        reason=reason,
        settings=None,
    )


def resume_subscription(session: Session, *, actor: ActorContext, subscription_id: str, reason: str) -> dict[str, Any]:
    return _transition(
        session,
        actor=actor,
        subscription_id=subscription_id,
        target=policy.STATUS_ACTIVE,
        reason=reason,
        settings=None,
    )


def revoke_subscription(session: Session, *, actor: ActorContext, subscription_id: str, reason: str) -> dict[str, Any]:
    return _transition(
        session,
        actor=actor,
        subscription_id=subscription_id,
        target=policy.STATUS_REVOKED,
        reason=reason,
        settings=None,
    )


# ══════════════════════════════════════════════════════════════════════════════
# Reads
# ══════════════════════════════════════════════════════════════════════════════
def list_subscriptions(
    session: Session,
    *,
    actor: ActorContext,
    status: str | None = None,
    report_kind: str | None = None,
    project_id: str | None = None,
    offset: int = 0,
    limit: int = DEFAULT_PAGE_SIZE,
    settings: Settings | None = None,
) -> dict[str, Any]:
    require_read(actor)
    offset = max(0, int(offset))
    limit = max(1, min(int(limit), MAX_PAGE_SIZE))
    stmt = _scope_statement(actor)
    if status:
        if status not in policy.SUBSCRIPTION_STATUSES:
            raise _invalid(f"Unknown status {status!r}.")
        stmt = stmt.where(ReportSubscription.status == status)
    if report_kind:
        if report_kind not in REPORT_KINDS:
            raise _invalid(f"Unknown report kind {report_kind!r}.")
        stmt = stmt.where(ReportSubscription.report_kind == report_kind)
    if project_id:
        stmt = stmt.where(ReportSubscription.project_id == project_id)
    total = int(session.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    rows = session.scalars(
        stmt.order_by(ReportSubscription.created_at.desc()).offset(offset).limit(limit)
    ).all()
    now = utcnow()
    return {
        "items": [
            _subscription_payload(session, row, now=now, settings=settings) for row in rows
        ],
        "total": total,
        "offset": offset,
        "limit": limit,
    }


def get_subscription(
    session: Session,
    *,
    actor: ActorContext,
    subscription_id: str,
    settings: Settings | None = None,
) -> dict[str, Any]:
    require_read(actor)
    row = _load(session, actor, subscription_id)
    payload = _subscription_payload(session, row, now=utcnow(), settings=settings)
    # Live authorisation of the declared audience, so the workspace can show who will *not* receive it and
    # why, rather than letting an administrator assume the list is still valid.
    definition = definition_for_row(row)
    verdicts = recipient_policy.resolve_recipients(
        session,
        organisation_id=row.organisation_id,
        report_kind=row.report_kind,
        project_id=row.project_id,
        plan=definition.recipient_plan,
    )
    payload["audience"] = recipient_policy.summarise(verdicts)
    payload["audience_detail"] = [verdict.to_dict() for verdict in verdicts]
    return payload


def list_executions(
    session: Session,
    *,
    actor: ActorContext,
    subscription_id: str,
    offset: int = 0,
    limit: int = DEFAULT_PAGE_SIZE,
) -> dict[str, Any]:
    require_read(actor)
    row = _load(session, actor, subscription_id)
    offset = max(0, int(offset))
    limit = max(1, min(int(limit), MAX_PAGE_SIZE))
    stmt = select(ReportSubscriptionExecution).where(
        ReportSubscriptionExecution.organisation_id == row.organisation_id,
        ReportSubscriptionExecution.subscription_id == row.id,
    )
    total = int(session.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    rows = session.scalars(
        stmt.order_by(ReportSubscriptionExecution.window_start_at.desc())
        .offset(offset)
        .limit(limit)
    ).all()
    return {
        "items": [_execution_payload(item) for item in rows],
        "total": total,
        "offset": offset,
        "limit": limit,
    }


def get_execution(
    session: Session, *, actor: ActorContext, execution_id: str
) -> dict[str, Any]:
    require_read(actor)
    row = session.scalar(
        select(ReportSubscriptionExecution).where(
            ReportSubscriptionExecution.id == execution_id,
            ReportSubscriptionExecution.organisation_id == actor.organisation_id,
        )
    )
    if row is None:
        raise CatDomainError(
            DiagnosticErrorCode.REPORT_EXECUTION_NOT_FOUND,
            "Report execution not found.",
            http_status=404,
        )
    # The execution is only visible if its subscription is visible to this actor: a PM must not be able to
    # read a company-wide subscription's execution by id.
    _load(session, actor, row.subscription_id)
    return _execution_payload(row) or {}


def list_events(
    session: Session,
    *,
    actor: ActorContext,
    subscription_id: str,
    offset: int = 0,
    limit: int = 50,
) -> dict[str, Any]:
    require_read(actor)
    row = _load(session, actor, subscription_id)
    offset = max(0, int(offset))
    limit = max(1, min(int(limit), MAX_PAGE_SIZE))
    stmt = select(ReportSubscriptionEvent).where(
        ReportSubscriptionEvent.organisation_id == row.organisation_id,
        ReportSubscriptionEvent.subscription_id == row.id,
    )
    total = int(session.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    rows = session.scalars(
        stmt.order_by(ReportSubscriptionEvent.created_at.desc()).offset(offset).limit(limit)
    ).all()
    return {
        "items": [
            {
                "id": item.id,
                "event": item.event,
                "summary": item.summary,
                "actor_id": item.actor_id,
                "execution_id": item.execution_id,
                "metadata": item.metadata_json or {},
                "created_at": _iso(item.created_at),
            }
            for item in rows
        ],
        "total": total,
        "offset": offset,
        "limit": limit,
    }


# ══════════════════════════════════════════════════════════════════════════════
# Preview — read-only, writes nothing, claims nothing
# ══════════════════════════════════════════════════════════════════════════════
def _windows_ahead(
    spec: scheduling.ScheduleSpec, *, start: datetime, count: int
) -> list[scheduling.Window]:
    windows: list[scheduling.Window] = []
    cursor = ensure_utc(start) or start
    for _ in range(max(0, int(count))):
        upcoming = scheduling.next_window(spec, cursor)
        if upcoming is None:
            break
        windows.append(upcoming)
        cursor = upcoming.start_at
    return windows


def _resolve_period_dates(
    definition: SubscriptionDefinition, *, run_instant: datetime, spec: scheduling.ScheduleSpec
) -> tuple[date, date]:
    """The reporting period a window would cover, in the subscription's own timezone.

    ``run_instant`` is the *window's* scheduled instant, not "now": a preview must show what the report for
    that window would contain, and a catch-up run of an old window must compute the period that window
    implies rather than the period today implies.
    """
    local_run_date = run_instant.astimezone(spec.zone).date()
    return definition.period.resolve(run_date=local_run_date, timezone_name=spec.timezone)


def preview_subscription(
    session: Session,
    *,
    actor: ActorContext,
    subscription_id: str | None = None,
    values: DefinitionInput | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Show what would happen, without making it happen.

    Two modes, one implementation:

    * ``subscription_id`` — preview an existing subscription (including a paused one: an operator deciding
      whether to resume it needs exactly this);
    * ``values`` — preview an **unsaved draft**, so the "configuration preview before enabling" requirement
      can be met before the row exists.

    The function performs no writes, takes no lock and claims nothing. It is safe to call on every keystroke
    of a form, and a test asserts the row counts are unchanged afterwards.
    """
    require_read(actor, "preview a report subscription")
    now = utcnow()
    if values is not None:
        try:
            definition = policy.build_definition(values, authority=authority_for_actor(actor))
        except SubscriptionPolicyError as exc:
            raise _invalid(str(exc)) from exc
        project_id = definition.project_id
        if project_id:
            _manages_project(session, actor, project_id)
        draft = True
        status = policy.STATUS_ACTIVE
    else:
        row = _load(session, actor, subscription_id or "")
        definition = definition_for_row(row)
        project_id = row.project_id
        draft = False
        status = row.status

    spec = definition.spec
    assert spec is not None  # build_definition guarantees a validated spec
    upcoming = _windows_ahead(spec, start=now, count=PREVIEW_WINDOWS)
    windows: list[dict[str, Any]] = []
    for window in upcoming:
        start_date, end_date = _resolve_period_dates(
            definition, run_instant=window.start_at, spec=spec
        )
        windows.append(
            {
                **window.to_dict(),
                "report_period": {
                    "start_date": start_date.isoformat(),
                    "end_date": end_date.isoformat(),
                    "days": (end_date - start_date).days + 1,
                    "timezone": spec.timezone,
                    "description": definition.period.describe(),
                },
            }
        )

    verdicts = recipient_policy.resolve_recipients(
        session,
        organisation_id=actor.organisation_id,
        report_kind=definition.report_kind,
        project_id=project_id,
        plan=definition.recipient_plan,
    )
    email_configured = _email_is_configured(settings if settings is not None else get_settings())
    return {
        "draft": draft,
        "status": status,
        "definition": definition.to_dict(),
        "cadence_summary": scheduling.describe_cadence(spec),
        "windows": windows,
        "audience": recipient_policy.summarise(verdicts),
        "audience_detail": [verdict.to_dict() for verdict in verdicts],
        "channel_plan": [
            {
                "channel": channel,
                "state": _channel_declared_state(
                    channel, email_configured=email_configured, status=status
                ),
                "label": DELIVERY_STATE_LABELS[
                    _channel_declared_state(
                        channel, email_configured=email_configured, status=status
                    )
                ],
            }
            for channel in definition.channels
        ],
        "would_run": status == policy.STATUS_ACTIVE,
        "notes": [
            f"Report kind: {REPORT_KIND_LABELS.get(definition.report_kind, definition.report_kind)}.",
            f"{len([v for v in verdicts if v.authorized])} of {len(verdicts)} recipient(s) are "
            "authorised right now; authorisation is re-checked when the report is generated and again "
            "when each delivery is attempted.",
            (
                "Email is deferred in this deployment until an operator configures a transport."
                if not email_configured
                else "Email transport is available in this deployment."
            ),
            "Nothing was written by this preview.",
        ],
    }


# ══════════════════════════════════════════════════════════════════════════════
# Manual run — records a request; the tick claims it
# ══════════════════════════════════════════════════════════════════════════════
def request_manual_run(
    session: Session,
    *,
    actor: ActorContext,
    subscription_id: str,
    reason: str,
) -> dict[str, Any]:
    """Queue one operator-requested execution for the subscription's *current* window.

    The request does not generate anything in the request thread. It inserts (or reuses) the execution row for
    the current window with ``trigger='manual'``, and the tick claims it like any other window. That keeps
    report generation and delivery off the HTTP path, and means a manual run is subject to exactly the same
    authorisation, idempotency and audit as a scheduled one.

    Re-requesting an already-completed window is refused rather than silently producing a second report: the
    ``(subscription, window)`` pair is the unit of evidence, and evidence is not re-issued under the same
    identity. An operator who needs a fresh report of the same data generates a Phase 22 snapshot instead,
    which is exactly what that surface is for.
    """
    require_read(actor, "run a report subscription")
    text = _require_reason(reason, "request a manual report run")
    authority = authority_for_actor(actor)
    if not authority.can_manually_run:
        raise _forbidden(f"Role '{actor.role}' is not permitted to run a subscription manually.")
    row = _load(session, actor, subscription_id)
    if row.status == policy.STATUS_REVOKED:
        raise CatDomainError(
            DiagnosticErrorCode.REPORT_SUBSCRIPTION_REVOKED,
            "This subscription is revoked; no report can be run for it.",
            http_status=409,
        )

    now = utcnow()
    spec = spec_for_row(row)
    window = scheduling.latest_window(spec, now)
    if window is None:
        raise CatDomainError(
            DiagnosticErrorCode.REPORT_MANUAL_RUN_NOT_READY,
            "This subscription has no scheduled window yet; wait for its anchor or edit the cadence.",
            http_status=409,
        )

    existing = session.scalar(
        select(ReportSubscriptionExecution).where(
            ReportSubscriptionExecution.subscription_id == row.id,
            ReportSubscriptionExecution.report_window_key == window.key,
        )
    )
    if existing is not None and existing.status in (
        scheduling.STATUS_CLAIMED,
        scheduling.STATUS_RUNNING,
    ):
        raise CatDomainError(
            DiagnosticErrorCode.REPORT_MANUAL_RUN_NOT_READY,
            "This window is already claimed or running.",
            http_status=409,
        )
    if existing is not None and existing.status in (
        scheduling.STATUS_SUCCEEDED,
        scheduling.STATUS_WITHHELD,
    ):
        raise _conflict(
            "This window has already produced its report. A manual run cannot produce a second report for "
            "the same window; generate a fresh snapshot from the reporting workspace instead."
        )

    if existing is not None:
        # A failed/abandoned/missed window: an operator retry grants a fresh attempt budget on the *same*
        # row, exactly as Phase 20 does, so the window still has exactly one identity.
        #
        # The lease is cleared as well. A retried row inherits whatever lease it had when it failed; leaving a
        # future ``lease_expires_at`` behind makes the planner treat the row as *live* (``_live_execution``)
        # and defer it — i.e. the operator's retry would be silently unclaimable until the old lease expired,
        # which is the "queued but nothing happens" dishonesty this phase exists to remove.
        existing.status = scheduling.STATUS_CLAIMED
        existing.trigger = scheduling.TRIGGER_OPERATOR_RETRY
        existing.max_attempts = max(int(existing.max_attempts), int(existing.attempt_count) + 1)
        existing.next_attempt_at = None
        existing.lease_owner = ""
        existing.lease_expires_at = None
        existing.requested_by_id = actor.user_id
        existing.error_class = ""
        existing.updated_at = now
        execution = existing
        reused = True
    else:
        execution = ReportSubscriptionExecution(
            id=str(uuid.uuid4()),
            organisation_id=row.organisation_id,
            subscription_id=row.id,
            subscription_version=int(row.version),
            report_window_key=window.key,
            window_start_at=ensure_utc(window.start_at) or now,
            scheduled_for=ensure_utc(window.scheduled_for) or now,
            trigger=scheduling.TRIGGER_MANUAL,
            status=scheduling.STATUS_CLAIMED,
            attempt_count=0,
            max_attempts=int(row.max_attempts),
            next_attempt_at=None,
            lease_owner="",
            lease_expires_at=None,
            generation_status="pending",
            delivery_status="",
            recipient_summary_json={},
            requested_by_id=actor.user_id,
            created_at=now,
            updated_at=now,
        )
        savepoint = session.begin_nested()
        try:
            session.add(execution)
            session.flush()
            savepoint.commit()
        except IntegrityError:
            savepoint.rollback()
            raise _conflict(
                "Another worker claimed this window first. Reload the subscription."
            ) from None
        reused = False
    session.flush()
    _record_event(
        session,
        subscription=row,
        event="manual_run_requested",
        summary=(
            f"Requested a manual run for window {window.key}"
            f"{' (retrying the existing window)' if reused else ''}."
        ),
        actor_id=actor.user_id,
        execution_id=execution.id,
        metadata={"reason": text, "window_key": window.key, "reused_execution": reused},
    )
    session.commit()
    return {
        "execution_id": execution.id,
        "subscription_id": row.id,
        "report_window_key": window.key,
        "trigger": execution.trigger,
        "status": execution.status,
        "reused_execution": reused,
        "note": (
            "Queued. The reporting tick will claim this window; nothing is generated by this request, and "
            "the execution history will record the outcome."
        ),
    }


# ══════════════════════════════════════════════════════════════════════════════
# Generation — through Phase 22, with the subscription's own provenance
# ══════════════════════════════════════════════════════════════════════════════
def _authorising_actor(session: Session, row: ReportSubscription) -> ActorContext:
    """The principal a subscription generates *as*.

    The author is the right principal: they are the person whose authority justified the subscription, and
    using them means Phase 22's own role checks apply to the generated report exactly as they would if that
    person had clicked "generate" themselves. If the author has since been deactivated or removed, generation
    refuses (the entitlement is gone) rather than silently escalating to an administrator.

    A subscription authored by somebody who no longer exists cannot generate: there is no principal left whose
    authority could justify it.
    """
    author = session.get(User, row.created_by_id) if row.created_by_id else None
    if author is None:
        raise CatDomainError(
            DiagnosticErrorCode.REPORT_RECIPIENT_NOT_AUTHORIZED,
            "The administrator who authored this subscription no longer exists, so no principal remains "
            "whose authority could justify generating it. Re-author the subscription.",
            http_status=409,
        )
    if not author.is_active:
        raise CatDomainError(
            DiagnosticErrorCode.REPORT_RECIPIENT_NOT_AUTHORIZED,
            "The administrator who authored this subscription is no longer active. Re-author the "
            "subscription under a current administrator.",
            http_status=409,
        )
    if author.organisation_id != row.organisation_id:  # pragma: no cover - FK + tenant invariants
        raise _not_found()
    return ActorContext(
        user_id=author.id,
        organisation_id=author.organisation_id,
        email=author.email,
        display_name=author.display_name,
        role=author.role,
        auth_method="service",
    )


def _period_dates_for_execution(
    definition: SubscriptionDefinition,
    *,
    scheduled_for: datetime,
    spec: scheduling.ScheduleSpec,
) -> tuple[date, date]:
    local_run_date = (ensure_utc(scheduled_for) or scheduled_for).astimezone(spec.zone).date()
    return definition.period.resolve(run_date=local_run_date, timezone_name=spec.timezone)


def generate_report_for_execution(
    session: Session,
    *,
    row: ReportSubscription,
    execution: ReportSubscriptionExecution,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Generate *this window's* report as a Phase 22 snapshot and link it to the execution.

    The whole point of the function is what it does **not** do: it does not aggregate anything, does not
    resolve a window of its own, and does not persist figures. It computes the period the window implies,
    asks ``reporting_service.create_snapshot`` for the report as the authorising principal, and records the
    returned snapshot id. Every figure, every section and every hash is Phase 22's.

    Failure is total and recorded: a partially generated report is not evidence, so an exception leaves
    ``generation_status='failed'`` and no snapshot.
    """
    del settings  # reserved: generation takes no deployment settings by design
    definition = definition_for_row(row)
    spec = spec_for_row(row)
    actor = _authorising_actor(session, row)
    start_date, end_date = _period_dates_for_execution(
        definition, scheduled_for=execution.scheduled_for, spec=spec
    )

    # Provenance goes in with the insert, not through a follow-up UPDATE. ``create_snapshot`` commits, so a
    # patch afterwards would leave a window in which a committed snapshot exists that does not yet name the
    # execution that produced it: a crash there orphans the evidence, and the retry is then refused by
    # ``uq_report_snapshot_execution`` because a report for this execution already exists. Passing the three
    # fields in means every committed snapshot names its execution, and there is no orphan state to recover
    # from in the first place.
    snapshot = reporting_service.create_snapshot(
        session,
        actor=actor,
        kind=row.report_kind,
        title=f"{row.name} — {start_date.isoformat()} to {end_date.isoformat()}",
        note=(
            f"Generated by subscription '{row.subscription_key}' for window "
            f"{execution.report_window_key}."
        ),
        preset="custom",
        start_date=start_date,
        end_date=end_date,
        timezone_name=row.timezone,
        project_id=row.project_id,
        sections=list(row.sections_json or []) or None,
        subscription_id=row.id,
        execution_id=execution.id,
        report_window_key=execution.report_window_key,
    )
    snapshot_row = session.get(ReportSnapshot, snapshot["id"])
    if snapshot_row is None:  # pragma: no cover - create_snapshot returns a committed row
        raise CatDomainError(
            DiagnosticErrorCode.REPORT_INVALID_REQUEST,
            "The generated snapshot could not be reloaded.",
            http_status=500,
        )
    # The snapshot is the only thing committed by the call above; the execution's own
    # ``snapshot_id``/``generation_status`` are written by ``_finalise`` in its own transaction. That window
    # is covered by recovery, not by hope — see ``_recover_stale``.
    return {
        "snapshot_id": snapshot_row.id,
        "content_sha256": snapshot_row.content_sha256,
        "window_start": ensure_utc(snapshot_row.window_start),
        "window_end": ensure_utc(snapshot_row.window_end),
        "sections": list(snapshot_row.sections_json or []),
        "report_period": {
            "start_date": start_date.isoformat(),
            "end_date": end_date.isoformat(),
        },
    }


# ══════════════════════════════════════════════════════════════════════════════
# Distribution — through Phase 19, with a second authorisation check
# ══════════════════════════════════════════════════════════════════════════════
def _window_label(execution: ReportSubscriptionExecution) -> str:
    """A bounded, human window label for the notification body — never a figure."""
    start = ensure_utc(execution.window_start_at)
    end = ensure_utc(execution.scheduled_for)
    if start is None:
        return execution.report_window_key
    return start.strftime("%d %B %Y") if end is None else start.strftime("%d %B %Y")


def distribute_report(
    session: Session,
    *,
    row: ReportSubscription,
    execution: ReportSubscriptionExecution,
    snapshot: ReportSnapshot,
    settings: Settings | None = None,
    now: datetime,
) -> dict[str, Any]:
    """Queue in-app notifications and email deliveries for an authorised audience.

    Every recipient is re-authorised here, at delivery-decision time, from live data. A recipient who lost
    access between generation and now is *not* sent anything: they are recorded as suppressed with the reason,
    which is what makes a standing subscription unable to outlive the role that justified it.

    The function writes Phase 19 rows only (``notifications``, ``notification_deliveries`` and the in-app
    attempt row). It does not send: sending is the Phase 19 worker's job, so a disabled transport defers
    honestly instead of failing here.

    It is **idempotent per execution**, which is what lets stale recovery resume it for a window whose
    generation already happened. Three layers, in order:

    1. the per-recipient guard below — if the in-app delivery row for this execution and user already
       exists, that user is skipped entirely, so no second ``Notification`` is created for them;
    2. ``notification_deliveries`` carries ``UNIQUE (organisation_id, idempotency_key)``, and the outbox
       inserts with ``ON CONFLICT DO NOTHING``, so even a row that slipped past the guard cannot double-write;
    3. ``notifications`` itself has **no** uniqueness constraint — the guard, not the schema, is what
       prevents a duplicate notification. That asymmetry is stated here because it is the load-bearing part
       and it is not obvious from the model.

    ``settings`` is accepted for symmetry with the worker and is unused: distribution takes no deployment
    decision that is not already in the database.
    """
    del settings
    definition = definition_for_row(row)
    verdicts = recipient_policy.resolve_recipients(
        session,
        organisation_id=row.organisation_id,
        report_kind=row.report_kind,
        project_id=row.project_id,
        plan=definition.recipient_plan,
    )
    authorized = [verdict for verdict in verdicts if verdict.authorized]
    summary = recipient_policy.summarise(verdicts)
    channel_outcomes: dict[str, dict[str, int]] = {}
    created_notifications: list[str] = []

    if snapshot.status != "final":
        return {
            "delivery_status": "withheld",
            "channel_outcomes": {},
            "summary": summary,
            "withheld_reason": "snapshot_revoked",
        }

    link_path = "/reports"
    label = REPORT_KIND_LABELS.get(row.report_kind, row.report_kind)
    window_label = _window_label(execution)

    for verdict in authorized:
        channels = [
            channel
            for channel in (row.channels_json or [])
            if channel != CHANNEL_EMAIL or verdict.email_eligible
        ]
        if not channels:
            continue
        notification_id = policy.notification_idempotency_key(
            subscription_id=row.id,
            execution_id=execution.id,
            user_id=verdict.user_id,
        )
        in_app_key = policy.delivery_idempotency_key(
            subscription_id=row.id,
            execution_id=execution.id,
            user_id=verdict.user_id,
            channel=CHANNEL_IN_APP,
        )
        existing = session.scalar(
            select(NotificationDelivery.id).where(
                NotificationDelivery.organisation_id == row.organisation_id,
                NotificationDelivery.idempotency_key == in_app_key,
            )
        )
        if existing is not None:
            # Already handled for this window: a retried or resumed execution must not notify twice. Nothing
            # is asserted about the outcome here. The previous version counted every configured channel as
            # ``delivered`` at this point, which was wrong twice over: ``_refresh_delivery_outcomes`` below
            # overwrites these counts from the ledger whenever any row exists (so the values only ever
            # showed for an in-app-suppressed recipient), and an email-only recipient whose delivery was
            # already queued would have been reported as delivered before the transport had run. The ledger
            # is the authority on outcomes.
            continue
        notification = Notification(
            id=str(uuid.uuid4()),
            organisation_id=row.organisation_id,
            recipient_user_id=verdict.user_id,
            kind=NOTIFICATION_KIND,
            title=f"{label} ready: {window_label}",
            # Metadata only. The report is behind the login, where access is re-checked; a body containing
            # figures would be a copy of evidence that cannot be revoked.
            body=(
                f"The scheduled {label.lower()} for {window_label} is available in the reporting "
                "workspace."
            ),
            link_path=link_path,
            category=NOTIFICATION_CATEGORY,
            created_at=now,
        )
        session.add(notification)
        session.flush()
        created_notifications.append(notification.id)
        rows = notification_outbox.enqueue_notification_deliveries(
            session,
            notification=notification,
            recipient=session.get(User, verdict.user_id),
            category=NOTIFICATION_CATEGORY,
            idempotency_key=notification_id,
            now=now,
            allow_email=bool(
                CHANNEL_EMAIL in channels
                and verdict.email_eligible
                and verdict.user_id
                and verdict.role in EMAIL_ELIGIBLE_ROLES
            ),
        )
        for delivery in rows:
            channel_outcomes.setdefault(delivery.channel, {})[delivery.status] = (
                channel_outcomes.setdefault(delivery.channel, {}).get(delivery.status, 0) + 1
            )
    session.flush()

    summary["channel_outcomes"] = channel_outcomes
    report_deliveries = _refresh_delivery_outcomes(
        session, organisation_id=row.organisation_id, execution=execution, now=now
    )
    if report_deliveries:
        summary["channel_outcomes"] = report_deliveries
        channel_outcomes = report_deliveries

    delivery_status = _derive_delivery_status(channel_outcomes, authorized=len(authorized))
    return {
        "delivery_status": delivery_status,
        "channel_outcomes": channel_outcomes,
        "summary": summary,
        "notifications": created_notifications,
    }


def _derive_delivery_status(channel_outcomes: dict[str, dict[str, int]], *, authorized: int) -> str:
    """The honest aggregate delivery state for one execution.

    ``delivered`` only when every recorded outcome is ``delivered``; ``deferred`` when nothing was accepted
    but something is still queued behind a disabled transport; ``suppressed`` when nobody could be sent
    anything. Never "delivered" because a row exists.
    """
    if authorized == 0:
        return "suppressed"
    if not channel_outcomes:
        return "suppressed"
    states: set[str] = set()
    for counts in channel_outcomes.values():
        states.update(status for status, count in counts.items() if int(count or 0) > 0)
    if not states:
        return "pending"
    if states == {STATUS_DELIVERED}:
        return "delivered"
    if states <= {STATUS_DELIVERED, STATUS_PENDING, STATUS_PROCESSING, STATUS_RETRYABLE_FAILED}:
        return "pending" if STATUS_DELIVERED not in states else "partial"
    if STATUS_FAILED in states or STATUS_UNKNOWN in states:
        return "failed"
    if states <= {STATUS_SUPPRESSED}:
        return "suppressed"
    if STATES_DEFERRED & states:
        return "deferred"
    return "pending"


STATES_DEFERRED: Final[frozenset[str]] = frozenset({"deferred", "disabled"})


def _refresh_delivery_outcomes(
    session: Session, *, organisation_id: str, execution: ReportSubscriptionExecution, now: datetime
) -> dict[str, dict[str, int]]:
    """Re-read the Phase 19 ledger for this window's deliveries.

    The ledger is the authority: a previous execution attempt, a separate delivery worker run, or an
    operator resolution may all have moved these rows since they were written. Reading them back means the
    execution summary reports what the *database* says, not what this function hoped.
    """
    del now
    prefix = f"{policy.DELIVERY_KEY_PREFIX}:{execution.subscription_id}:{execution.id}:"
    rows = session.execute(
        select(NotificationDelivery.channel, NotificationDelivery.status, func.count())
        .where(
            NotificationDelivery.organisation_id == organisation_id,
            NotificationDelivery.idempotency_key.like(f"{prefix}%"),
        )
        .group_by(NotificationDelivery.channel, NotificationDelivery.status)
    ).all()
    outcomes: dict[str, dict[str, int]] = {}
    for channel, status, count in rows:
        outcomes.setdefault(str(channel), {})[str(status)] = int(count or 0)
    return outcomes


def _suppress_unauthorised(
    session: Session,
    *,
    row: ReportSubscription,
    execution: ReportSubscriptionExecution,
    verdicts: Sequence[RecipientVerdict],
    now: datetime,
) -> int:
    """Record a suppression for every recipient the generation-time check refused.

    No notification and no delivery row is created for them: there is nothing to deliver, and a delivery row
    with a ``suppressed`` status would imply a message existed. The verdict is stored on the execution
    summary, which is the auditable record that a person was deliberately not sent something.
    """
    del row, now
    return sum(1 for verdict in verdicts if not verdict.authorized)


def resume_distribution_for_execution(
    session: Session,
    *,
    row: ReportSubscription,
    execution: ReportSubscriptionExecution,
    snapshot: ReportSnapshot,
    now: datetime,
) -> dict[str, Any]:
    """Finish a recovered window: deliver the report that generation already produced.

    Stale recovery adopts a snapshot and finalises the execution. Without this, it would also declare the
    window finished — ``status='succeeded'``, ``delivery_status='pending'`` — while nothing had queued a
    single delivery, so a worker killed after its snapshot commit could leave subscribers waiting for a report
    that had been sitting in ``report_snapshots`` the whole time. Recovery finalises generation; this
    finishes the window.

    It is the *same* function the normal execution path calls, not a second implementation, so the two cannot
    drift: recipients are re-authorised here from live data (a subscription revoked, a project reassigned or a
    membership revoked since generation all take effect now), refusals are counted, and the outbox deduplicates
    through ``UNIQUE (organisation_id, idempotency_key)``. Calling it twice for one execution changes nothing.

    A revoked subscription is not resumed at all — the operator's instruction is newer than the report, so the
    report is retained and the delivery is recorded as ``withheld`` rather than sent.
    """
    if row.status in (policy.STATUS_PAUSED, policy.STATUS_REVOKED):
        # Conservative on purpose: the report was produced under an instruction that has since been withdrawn
        # or suspended, so a queued delivery is withheld rather than sent. Revoking is terminal and this is the
        # narrow window after a report already exists; pausing is reversible, so the stricter reading keeps
        # "paused" from becoming a channel through which a suspended subscription still delivers.
        return {
            "delivery_status": "withheld",
            "withheld_reason": (
                "subscription_revoked" if row.status == policy.STATUS_REVOKED else "subscription_paused"
            ),
            "channel_outcomes": {},
            "summary": {"requested": 0, "authorized": 0, "denied": 0, "verdict_counts": {}},
            "notifications": [],
        }
    return distribute_report(session, row=row, execution=execution, snapshot=snapshot, now=now)


# ══════════════════════════════════════════════════════════════════════════════
# The tick
# ══════════════════════════════════════════════════════════════════════════════
@dataclass
class _PlannedWindow:
    """One window this tick intends to run. Read-only planning output; nothing is reserved here."""

    subscription_id: str
    subscription_key: str
    organisation_id: str
    subscription_version: int
    report_window_key: str
    window_start_at: datetime
    scheduled_for: datetime
    action: str
    trigger: str
    execution_id: str | None = None


@dataclass
class _ClaimedWindow(_PlannedWindow):
    attempt_count: int = 0
    max_attempts: int = 1
    retry_base_seconds: int = 600
    retry_max_seconds: int = 3600


def reporting_tick_invocation() -> str:
    return "python -m app.workers.reporting --once"


def _lock_key(organisation_id: str | None) -> str:
    """The reporting tick's own lock key.

    Deliberately **not** the operations cycle key: a reporting tick and an operations cycle do different work
    and serialising them against each other would make one block the other for no safety benefit. Two
    reporting ticks do exclude each other, which is the property that matters.
    """
    return TICK_LOCK_PREFIX if not organisation_id else f"{TICK_LOCK_PREFIX}:{organisation_id}"


class _ScopeLocks:
    """A leased, renewed, owner-fenced lock per scope (the Phase 20 pattern, reporting keys)."""

    def __init__(
        self,
        session_factory: Callable[[], Session],
        *,
        owner: str,
        ttl_seconds: int,
        now_fn: Callable[[], datetime],
    ) -> None:
        self._session_factory = session_factory
        self._owner = owner
        self._ttl = max(MIN_LEASE_SECONDS, int(ttl_seconds))
        self._now_fn = now_fn
        self._held: dict[str, datetime] = {}
        self._lost: list[str] = []
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def ttl_seconds(self) -> int:
        return self._ttl

    def acquire(self, key: str, *, now: datetime) -> bool:
        with self._session_factory() as session:
            acquired = operational_cycle.acquire_lock(
                session,
                lock_key=key,
                owner=self._owner,
                now=now,
                ttl_seconds=self._ttl,
                note="reporting tick",
            )
        if acquired:
            self._held[key] = now
        return acquired

    def renew_all(self, *, now: datetime) -> None:
        for key in list(self._held):
            with self._session_factory() as session:
                renewed = operational_cycle.renew_lock(
                    session, lock_key=key, owner=self._owner, now=now, ttl_seconds=self._ttl
                )
            if not renewed:
                self._lost.append(key)
                self._held.pop(key, None)

    def any_lost(self) -> bool:
        return bool(self._lost)

    def release_all(self, *, now: datetime) -> None:
        for key in list(self._held):
            with self._session_factory() as session:
                operational_cycle.release_lock(session, lock_key=key, owner=self._owner, now=now)
            self._held.pop(key, None)

    def start_keeper(self) -> None:
        interval = max(LEASE_RENEW_MIN_SECONDS, min(self._ttl // 3, LEASE_RENEW_MAX_SECONDS))

        def _loop() -> None:
            while not self._stop.wait(interval):
                try:
                    self.renew_all(now=ensure_utc(self._now_fn()) or utcnow())
                except Exception:  # noqa: BLE001 - a keeper must never break the work it protects
                    self._lost.append("keeper_error")
                    return

        self._thread = threading.Thread(target=_loop, name="reporting-lock-keeper", daemon=True)
        self._thread.start()

    def stop_keeper(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5.0)


def _heartbeat_start(
    session_factory: Callable[[], Session],
    *,
    organisation_id: str | None,
    worker_id: str,
    mode: str,
    provider: str,
    now: datetime,
) -> str:
    from app.db.models import SchedulerHeartbeat

    heartbeat_id = str(uuid.uuid4())
    with session_factory() as session:
        session.add(
            SchedulerHeartbeat(
                id=heartbeat_id,
                organisation_id=organisation_id,
                worker_id=worker_id,
                provider=provider[:32],
                mode=mode,
                status="running",
                started_at=now,
            )
        )
        session.commit()
    return heartbeat_id


def _heartbeat_finish(
    session_factory: Callable[[], Session],
    *,
    heartbeat_id: str,
    status: str,
    summary: dict[str, Any],
    error_class: str,
    now: datetime,
) -> None:
    from app.db.models import SchedulerHeartbeat

    with session_factory() as session:
        row = session.get(SchedulerHeartbeat, heartbeat_id)
        if row is None:  # pragma: no cover - the row was written by this process
            return
        row.status = status
        row.schedules_evaluated = int(summary.get("subscriptions_evaluated", 0))
        row.due_windows = int(summary.get("due_windows", 0))
        row.executions_claimed = int(summary.get("executions_claimed", 0))
        row.executions_completed = int(summary.get("executions_completed", 0))
        row.executions_failed = int(summary.get("executions_failed", 0))
        row.executions_deferred = int(summary.get("executions_deferred", 0))
        row.missed_windows = int(summary.get("missed_windows", 0))
        row.stale_recovered = int(summary.get("stale_recovered", 0))
        row.error_class = error_class[:120]
        row.finished_at = now
        started = ensure_utc(row.started_at) or now
        row.duration_ms = max(0, int((now - started).total_seconds() * 1000))
        session.commit()


def _generation_from_snapshot(
    *, row: ReportSubscription, snapshot: ReportSnapshot
) -> dict[str, Any]:
    """The generation result a previously-created snapshot implies, in the shape callers expect.

    Used when an attempt finds that a prior attempt already produced this window's report. Nothing is
    recomputed: the frozen payload is the evidence, and these are the fields the distribution and
    finalisation paths read.
    """
    period = snapshot.payload_json.get("window") if isinstance(snapshot.payload_json, dict) else None
    report_period: dict[str, str] = {}
    if isinstance(period, dict):
        start = str(period.get("start") or "")
        end = str(period.get("end") or "")
        if start[:10] and end[:10]:
            report_period = {"start_date": start[:10], "end_date": end[:10]}
    return {
        "snapshot_id": snapshot.id,
        "content_sha256": snapshot.content_sha256,
        "window_start": ensure_utc(snapshot.window_start),
        "window_end": ensure_utc(snapshot.window_end),
        "sections": list(snapshot.sections_json or []),
        "report_period": report_period,
        "adopted_existing_snapshot": True,
        "subscription_key": row.subscription_key,
    }


def _snapshot_for_execution(
    session: Session, *, execution: ReportSubscriptionExecution
) -> ReportSnapshot | None:
    """The report this execution already produced, if any.

    Asked of the database rather than of the execution row, because the two can disagree: a worker that
    committed its snapshot and died before ``_finalise`` wrote ``snapshot_id`` leaves a real report and an
    execution row that does not mention it. The partial unique index ``uq_report_snapshot_execution`` is what
    makes this lookup authoritative — at most one row can ever match.
    """
    return session.scalars(
        select(ReportSnapshot).where(
            ReportSnapshot.execution_id == execution.id,
            ReportSnapshot.organisation_id == execution.organisation_id,
        )
    ).first()


def _resume_recovered_delivery(
    session: Session,
    *,
    row: ReportSubscriptionExecution,
    subscription: ReportSubscription | None,
    snapshot: ReportSnapshot,
    now: datetime,
) -> dict[str, Any]:
    """Resume distribution for a recovered window and write the execution's final state.

    The recovery pass has already settled generation (``delivery_status='delivering'``) and is holding a short
    lease. This decides delivery — through the same function the normal path uses — and then finalises the
    execution the way ``_finalise`` would: ``succeeded`` (or ``withheld``), the ledger-derived delivery status,
    the recipient summary, and the lease released.

    A failure here does **not** lose the report. The snapshot stays adopted, the execution becomes
    ``failed``/retryable with the error class recorded, and the next tick's claim retries the window through
    the normal path — where ``_execute_one`` finds the existing snapshot and proceeds straight to
    distribution. So a distribution failure degrades to a retry, never to a silently finished window.
    """
    if subscription is None:  # pragma: no cover - FK integrity
        session.rollback()
        return {"delivery_status": "", "delivery_resumed": False, "authorized": 0, "denied": 0}
    try:
        distribution = resume_distribution_for_execution(
            session, row=subscription, execution=row, snapshot=snapshot, now=now
        )
    except Exception as exc:  # noqa: BLE001 - classified and recorded, never swallowed
        row.status = scheduling.STATUS_FAILED
        row.generation_status = "succeeded"
        row.delivery_status = "pending"
        row.error_class = sanitize_error_class(exc)
        row.lease_owner = ""
        row.lease_expires_at = None
        row.finished_at = now
        row.updated_at = now
        row.next_attempt_at = now
        session.flush()
        return {
            "delivery_status": "pending",
            "delivery_resumed": False,
            "authorized": 0,
            "denied": 0,
        }

    delivery_status = str(distribution.get("delivery_status") or "")
    summary = dict(distribution.get("summary") or {})
    summary["channel_outcomes"] = distribution.get("channel_outcomes") or {}
    if delivery_status == "withheld":
        summary["withheld_reason"] = distribution.get("withheld_reason", "")
    row.status = (
        scheduling.STATUS_WITHHELD
        if delivery_status == "withheld"
        else scheduling.STATUS_SUCCEEDED
    )
    row.generation_status = "succeeded"
    row.delivery_status = delivery_status
    row.recipient_summary_json = summary
    row.error_class = ""
    row.lease_owner = ""
    row.lease_expires_at = None
    row.finished_at = now
    row.heartbeat_at = now
    row.updated_at = now
    row.next_attempt_at = None
    session.flush()
    return {
        "delivery_status": delivery_status,
        "delivery_resumed": True,
        "authorized": int(summary.get("authorized", 0) or 0),
        "denied": int(summary.get("denied", 0) or 0),
    }


def _recover_stale(
    session: Session, *, organisation_id: str, now: datetime
) -> list[dict[str, Any]]:
    """Recover expired ``claimed``/``running`` rows — by adopting a report, or by abandoning the window.

    Two outcomes, decided by the database rather than by this function's preferences:

    * **a report already exists** for the execution (a worker committed its snapshot and died before
      finalising): the snapshot *is* the evidence for this window, so it is adopted and the execution is
      finalised as succeeded. Regenerating would produce different figures for a period that has already been
      reported, and ``uq_report_snapshot_execution`` would refuse to store them anyway;
    * **no report exists**: the window is marked ``abandoned`` with the retry policy deciding what happens
      next, on the same row. A crash before generation is not evidence that anything was produced.

    Both paths are conditional ``UPDATE``s fenced on the recorded owner, the expired lease and — for adoption
    — ``snapshot_id IS NULL``, so two recoverers racing the same row produce exactly one reconciliation and
    exactly one ledger event. A worker that finished half a second ago is never rewritten underneath itself.
    """
    stale = session.scalars(
        select(ReportSubscriptionExecution).where(
            ReportSubscriptionExecution.organisation_id == organisation_id,
            ReportSubscriptionExecution.status.in_(
                (scheduling.STATUS_CLAIMED, scheduling.STATUS_RUNNING)
            ),
            ReportSubscriptionExecution.lease_expires_at.is_not(None),
            ReportSubscriptionExecution.lease_expires_at < now,
        )
    ).all()
    recovered: list[dict[str, Any]] = []
    for row in stale:
        previous_owner = row.lease_owner

        # Reconcile first, and *before* deciding the row is abandoned. A worker that died after committing
        # its snapshot leaves a real report that the execution row does not mention; regenerating would
        # produce different evidence and the partial unique index would refuse it, so the report would be
        # stranded and the execution would be marked failed against a window that actually succeeded.
        # Adoption is the only outcome consistent with both facts, and it is decided from the database
        # rather than from the row's own (possibly stale) ``snapshot_id``.
        existing_snapshot = _snapshot_for_execution(session, execution=row)
        if existing_snapshot is not None:
            # Fenced exactly like the abandonment below. Two recoverers running at once both see the stale
            # row; without the conditional UPDATE both would adopt it and both would write an
            # ``execution_recovered`` event, so the append-only ledger would claim the same reconciliation
            # happened twice. The WHERE clause makes exactly one recoverer win and the other a no-op.
            adopted = session.execute(
                update(ReportSubscriptionExecution)
                .where(
                    ReportSubscriptionExecution.id == row.id,
                    ReportSubscriptionExecution.lease_owner == previous_owner,
                    ReportSubscriptionExecution.status.in_(
                        (scheduling.STATUS_CLAIMED, scheduling.STATUS_RUNNING)
                    ),
                    ReportSubscriptionExecution.lease_expires_at < now,
                    # Not already finalised for delivery. ``pending`` and ``""`` are the two states a window
                    # can be in before distribution has decided anything, so they are the two this may resume;
                    # a window that already reached ``delivered``/``deferred``/``suppressed``/``withheld`` is
                    # left alone. A recoverer that itself died mid-resume therefore leaves a row the next
                    # pass can pick up again, which is what makes recovery of recovery work.
                    ReportSubscriptionExecution.delivery_status.in_(("", "pending")),
                )
                .values(
                    # Generation is settled here; delivery is settled by ``resume_distribution_for_execution``
                    # below. The row stays ``pending`` because that is the truth — nothing has been queued
                    # yet — and two recoverers are kept apart by the lease below rather than by a new status
                    # value (adding one would need a migration for a state no reader ever observes).
                    status=scheduling.STATUS_RUNNING,
                    generation_status="succeeded",
                    delivery_status="pending",
                    snapshot_id=existing_snapshot.id,
                    error_class="",
                    lease_owner=previous_owner,
                    # Taking a live lease is the concurrency fence, and it needs no new column or vocabulary:
                    # a second recoverer's ``lease_expires_at < now`` predicate fails against this value, so
                    # exactly one recoverer resumes a given window. If the winner dies mid-resume the lease
                    # lapses and the next pass legitimately takes over.
                    lease_expires_at=now + timedelta(seconds=RECOVERY_LEASE_SECONDS),
                    heartbeat_at=now,
                    updated_at=now,
                    next_attempt_at=None,
                )
                .execution_options(synchronize_session=False)
            )
            if adopted.rowcount != 1:
                continue
            session.refresh(row)
            subscription = session.get(ReportSubscription, row.subscription_id)
            resume = _resume_recovered_delivery(
                session,
                row=row,
                subscription=subscription,
                snapshot=existing_snapshot,
                now=now,
            )
            if subscription is not None:
                _record_event(
                    session,
                    subscription=subscription,
                    event="execution_recovered",
                    summary=(
                        f"Execution for window {row.report_window_key} was reconciled: its report had "
                        "already been generated and frozen, so the existing snapshot was adopted instead "
                        f"of generating a second one, and delivery was resumed ({resume['delivery_status']})."
                    ),
                    actor_id=None,
                    execution_id=row.id,
                    metadata={
                        "window_key": row.report_window_key,
                        "snapshot_id": existing_snapshot.id,
                        "content_sha256": existing_snapshot.content_sha256,
                        "reconciled_from": "snapshot_present_execution_unfinalised",
                        "delivery_resumed": resume["delivery_resumed"],
                        "delivery_status": resume["delivery_status"],
                        "authorized": resume["authorized"],
                        "denied": resume["denied"],
                    },
                )
            recovered.append(
                {
                    "execution_id": row.id,
                    "subscription_id": row.subscription_id,
                    "window_key": row.report_window_key,
                    "reconciled": True,
                    "snapshot_id": existing_snapshot.id,
                    "delivery_status": resume["delivery_status"],
                    "delivery_resumed": resume["delivery_resumed"],
                }
            )
            continue

        result = session.execute(
            update(ReportSubscriptionExecution)
            .where(
                ReportSubscriptionExecution.id == row.id,
                ReportSubscriptionExecution.lease_owner == previous_owner,
                ReportSubscriptionExecution.status.in_(
                    (scheduling.STATUS_CLAIMED, scheduling.STATUS_RUNNING)
                ),
                ReportSubscriptionExecution.lease_expires_at < now,
            )
            .values(
                status=scheduling.STATUS_ABANDONED,
                error_class="lease_expired",
                lease_owner="",
                lease_expires_at=None,
                finished_at=now,
                updated_at=now,
                next_attempt_at=now,
            )
            .execution_options(synchronize_session=False)
        )
        if result.rowcount != 1:
            continue
        subscription = session.get(ReportSubscription, row.subscription_id)
        if subscription is not None:
            _record_event(
                session,
                subscription=subscription,
                event="execution_abandoned",
                summary=(
                    f"Execution for window {row.report_window_key} was abandoned: its lease expired while "
                    "the worker held it."
                ),
                actor_id=None,
                execution_id=row.id,
                metadata={"window_key": row.report_window_key, "error_class": "lease_expired"},
            )
        recovered.append(
            {
                "execution_id": row.id,
                "subscription_id": row.subscription_id,
                "window_key": row.report_window_key,
            }
        )
    session.commit()
    return recovered


def _missed_windows(
    session: Session,
    row: ReportSubscription,
    spec: scheduling.ScheduleSpec,
    now: datetime,
) -> list[scheduling.Window]:
    """Windows inside the catch-up horizon with no execution row, past their grace period.

    Asked as a query rather than tracked as a counter: a counter drifts, and "how many reports did we fail to
    produce" is not a question to answer from a number nobody reconciles.
    """
    horizon_start = now - timedelta(hours=max(0, int(row.max_catchup_hours or 0)))
    windows = scheduling.windows_since(spec, horizon_start, now)
    if not windows:
        return []
    known = set(
        session.scalars(
            select(ReportSubscriptionExecution.report_window_key).where(
                ReportSubscriptionExecution.subscription_id == row.id,
                ReportSubscriptionExecution.report_window_key.in_([w.key for w in windows]),
            )
        ).all()
    )
    grace = timedelta(seconds=max(0, int(row.grace_seconds or 0)))
    return [w for w in windows if w.key not in known and w.start_at + grace <= now]


def plan_tick(
    session_factory: Callable[[], Session],
    *,
    organisation_id: str | None,
    now_fn: Callable[[], datetime],
    limit: int,
) -> tuple[list[_PlannedWindow], dict[str, Any]]:
    """Decide which windows this tick would run. **Read-only**: no row, lease or counter is written.

    The planner and the claim use the same predicates, so what is planned is exactly what is claimable; the
    claim is a conditional insert that can still lose a race, and losing it is recorded, not retried blindly.
    """
    plans: list[_PlannedWindow] = []
    diagnostics: dict[str, Any] = {
        "subscriptions_evaluated": 0,
        "due_windows": 0,
        "missed_windows": 0,
        "executions_deferred": 0,
        "subscription_errors": [],
        "notes": [],
    }
    with session_factory() as session:
        stmt = select(ReportSubscription).where(
            ReportSubscription.status == policy.STATUS_ACTIVE
        )
        if organisation_id:
            stmt = stmt.where(ReportSubscription.organisation_id == organisation_id)
        rows = session.scalars(
            stmt.order_by(
                ReportSubscription.organisation_id.asc(), ReportSubscription.created_at.asc()
            )
        ).all()
        diagnostics["subscriptions_evaluated"] = len(rows)
        now = ensure_utc(now_fn()) or utcnow()

        for row in rows:
            if len(plans) >= limit:
                diagnostics["notes"].append(
                    f"Bounded at {limit} windows for this tick; remaining due windows are handled by the "
                    "next tick."
                )
                break
            try:
                spec = spec_for_row(row)
            except scheduling.ScheduleSpecError as exc:
                diagnostics["subscription_errors"].append(
                    {
                        "subscription_id": row.id,
                        "subscription_key": row.subscription_key,
                        "error_class": "invalid_cadence",
                        "problems": exc.problems,
                    }
                )
                continue

            missed = _missed_windows(session, row, spec, now)
            diagnostics["missed_windows"] += len(missed)

            live = _live_execution(session, row.id, now)
            if live is not None:
                diagnostics["executions_deferred"] += 1
                continue

            # (a) A retry of an already-recorded, recoverable window. A manual request counts here too: it is
            # a claimable row, and it must not be ignored in favour of a newer scheduled window.
            due_retry = session.scalar(
                select(ReportSubscriptionExecution)
                .where(
                    ReportSubscriptionExecution.subscription_id == row.id,
                    or_(
                        and_(
                            ReportSubscriptionExecution.status.in_(
                                tuple(scheduling.RETRYABLE_STATUSES)
                            ),
                            ReportSubscriptionExecution.attempt_count
                            < ReportSubscriptionExecution.max_attempts,
                        ),
                        and_(
                            ReportSubscriptionExecution.status == scheduling.STATUS_CLAIMED,
                            ReportSubscriptionExecution.lease_owner == "",
                        ),
                    ),
                    or_(
                        ReportSubscriptionExecution.next_attempt_at.is_(None),
                        ReportSubscriptionExecution.next_attempt_at <= now,
                    ),
                )
                .order_by(ReportSubscriptionExecution.window_start_at.asc())
                .limit(1)
            )
            if due_retry is not None:
                diagnostics["due_windows"] += 1
                plans.append(
                    _PlannedWindow(
                        subscription_id=row.id,
                        subscription_key=row.subscription_key,
                        organisation_id=row.organisation_id,
                        subscription_version=int(row.version),
                        report_window_key=due_retry.report_window_key,
                        window_start_at=ensure_utc(due_retry.window_start_at) or now,
                        scheduled_for=ensure_utc(due_retry.scheduled_for) or now,
                        action="retry",
                        trigger=due_retry.trigger or scheduling.TRIGGER_SCHEDULED,
                        execution_id=due_retry.id,
                    )
                )
                continue

            # (b) The current window, if it is due and inside its grace/catch-up envelope.
            current = scheduling.latest_window(spec, now)
            lateness_ok = (
                current is not None
                and now <= current.start_at
                + timedelta(hours=max(0, int(row.max_catchup_hours or 0)))
                and now
                >= current.start_at + timedelta(seconds=max(0, int(row.grace_seconds or 0)))
            )
            already = None
            if current is not None:
                already = session.scalar(
                    select(ReportSubscriptionExecution.id).where(
                        ReportSubscriptionExecution.subscription_id == row.id,
                        ReportSubscriptionExecution.report_window_key == current.key,
                    )
                )
            if lateness_ok and already is None:
                diagnostics["due_windows"] += 1
                plans.append(
                    _PlannedWindow(
                        subscription_id=row.id,
                        subscription_key=row.subscription_key,
                        organisation_id=row.organisation_id,
                        subscription_version=int(row.version),
                        report_window_key=current.key,
                        window_start_at=ensure_utc(current.start_at) or now,
                        scheduled_for=ensure_utc(current.scheduled_for) or now,
                        action="scheduled",
                        trigger=scheduling.TRIGGER_SCHEDULED,
                    )
                )
                continue

            # (c) Catch-up: at most one missed window per subscription per tick.
            if (
                missed
                and row.catch_up_policy == scheduling.CATCH_UP_RUN_ONCE
                and len(plans) < limit
            ):
                target = missed[0]
                diagnostics["due_windows"] += 1
                plans.append(
                    _PlannedWindow(
                        subscription_id=row.id,
                        subscription_key=row.subscription_key,
                        organisation_id=row.organisation_id,
                        subscription_version=int(row.version),
                        report_window_key=target.key,
                        window_start_at=ensure_utc(target.start_at) or now,
                        scheduled_for=ensure_utc(target.scheduled_for) or now,
                        action="catch_up",
                        trigger=scheduling.TRIGGER_CATCH_UP,
                    )
                )
    return plans, diagnostics


def _claim(
    session: Session,
    *,
    plan: _PlannedWindow,
    owner: str,
    now: datetime,
    lease_seconds: int,
) -> _ClaimedWindow | None:
    """Claim one window just in time, exactly once, and hand back the policy snapshot to run it with.

    Two paths, one guarantee:

    * a **retry** of an existing row is a conditional ``UPDATE … WHERE id AND status<i> AND attempt_count<max``
      so two workers cannot both take it;
    * a **new window** is an ``INSERT`` that relies on ``UNIQUE (subscription_id, report_window_key)``.

    Neither path requires the other to be absent; both end with exactly one owner and at most one report.
    """
    row = session.get(ReportSubscription, plan.subscription_id)
    if row is None or row.organisation_id != plan.organisation_id:
        return None
    if row.status in (policy.STATUS_PAUSED, policy.STATUS_REVOKED):
        # Re-checked here, not only in the planner: a pause that landed between planning and claiming must
        # win, because the operator's instruction is newer than the plan.
        return None

    base = _ClaimedWindow(
        subscription_id=plan.subscription_id,
        subscription_key=plan.subscription_key,
        organisation_id=plan.organisation_id,
        subscription_version=int(row.version),
        report_window_key=plan.report_window_key,
        window_start_at=plan.window_start_at,
        scheduled_for=plan.scheduled_for,
        action=plan.action,
        trigger=plan.trigger,
        execution_id=plan.execution_id,
        max_attempts=int(row.max_attempts or 1),
        retry_base_seconds=int(row.retry_base_seconds or 600),
        retry_max_seconds=int(row.retry_max_seconds or 3600),
    )

    if plan.execution_id:
        result = session.execute(
            update(ReportSubscriptionExecution)
            .where(
                ReportSubscriptionExecution.id == plan.execution_id,
                ReportSubscriptionExecution.subscription_id == plan.subscription_id,
                ReportSubscriptionExecution.attempt_count
                < ReportSubscriptionExecution.max_attempts,
                # Only a *free* row is claimable. A ``claimed`` row is claimable solely when no worker owns
                # it (``lease_owner=""``) — that is what a manual run writes, and what a stale recovery
                # leaves behind. Accepting a claimed row regardless of ownership would let two ticks (or a
                # tick and a retry request) both execute the same window.
                or_(
                    ReportSubscriptionExecution.status.in_(tuple(scheduling.RETRYABLE_STATUSES)),
                    and_(
                        ReportSubscriptionExecution.status == scheduling.STATUS_CLAIMED,
                        ReportSubscriptionExecution.lease_owner == "",
                    ),
                ),
            )
            .values(
                status=scheduling.STATUS_CLAIMED,
                lease_owner=owner,
                lease_expires_at=now + timedelta(seconds=lease_seconds),
                heartbeat_at=now,
                attempt_count=ReportSubscriptionExecution.attempt_count + 1,
                started_at=now,
                finished_at=None,
                error_class="",
                next_attempt_at=None,
                updated_at=now,
            )
            .execution_options(synchronize_session=False)
        )
        session.commit()
        if result.rowcount != 1:
            return None
        fresh = session.get(ReportSubscriptionExecution, plan.execution_id)
        if fresh is None:  # pragma: no cover - just updated
            return None
        base.execution_id = fresh.id
        base.attempt_count = int(fresh.attempt_count)
        base.max_attempts = int(fresh.max_attempts)
        return base

    execution = ReportSubscriptionExecution(
        id=str(uuid.uuid4()),
        organisation_id=plan.organisation_id,
        subscription_id=plan.subscription_id,
        subscription_version=plan.subscription_version,
        report_window_key=plan.report_window_key,
        window_start_at=ensure_utc(plan.window_start_at) or now,
        scheduled_for=ensure_utc(plan.scheduled_for) or now,
        trigger=plan.trigger,
        status=scheduling.STATUS_CLAIMED,
        attempt_count=1,
        max_attempts=int(row.max_attempts or 1),
        next_attempt_at=None,
        lease_owner=owner,
        lease_expires_at=now + timedelta(seconds=lease_seconds),
        heartbeat_at=now,
        started_at=now,
        generation_status="pending",
        delivery_status="",
        recipient_summary_json={},
        created_at=now,
        updated_at=now,
    )
    savepoint = session.begin_nested()
    try:
        session.add(execution)
        session.flush()
        savepoint.commit()
        session.commit()
    except IntegrityError:
        savepoint.rollback()
        session.rollback()
        return None
    base.execution_id = execution.id
    base.attempt_count = 1
    return base


def _finalise(
    session: Session,
    *,
    claimed: _ClaimedWindow,
    owner: str,
    generation: dict[str, Any],
    distribution: dict[str, Any],
    error: BaseException | None,
    now: datetime,
) -> dict[str, Any] | None:
    """Write the execution's truthful outcome, fenced to the owner that actually ran it.

    A worker that lost its lease (because a recovery pass handed the row to somebody else) writes **nothing**:
    the new owner's outcome is the true one, and a late write from the original owner would silently overwrite
    it with a stale result.
    """
    row = session.get(ReportSubscriptionExecution, claimed.execution_id)
    if row is None:
        return None
    if row.lease_owner != owner:
        session.rollback()
        return None
    row.lease_owner = ""
    row.lease_expires_at = None
    row.finished_at = now
    started = ensure_utc(row.started_at) or now
    row.duration_ms = max(0, int((now - started).total_seconds() * 1000))
    row.updated_at = now

    if error is not None:
        row.status = scheduling.STATUS_FAILED
        row.generation_status = "failed"
        row.delivery_status = ""
        row.error_class = sanitize_error_class(error)
        if int(row.attempt_count) < int(row.max_attempts):
            delay = scheduling.retry_delay_seconds(
                int(row.attempt_count),
                base_seconds=int(claimed.retry_base_seconds),
                max_seconds=int(claimed.retry_max_seconds),
                jitter_ratio=0.1,
                seed=f"{row.subscription_id}:{row.report_window_key}",
            )
            row.next_attempt_at = now + timedelta(seconds=delay)
        else:
            row.next_attempt_at = None
        session.commit()
        return {
            "status": row.status,
            "generation_status": row.generation_status,
            "delivery_status": row.delivery_status,
            "error_class": row.error_class,
            "attempt_count": int(row.attempt_count),
        }

    row.snapshot_id = generation.get("snapshot_id")
    row.generation_status = "succeeded" if generation.get("snapshot_id") else "skipped"
    delivery_status = str(distribution.get("delivery_status") or "")
    row.delivery_status = delivery_status
    summary = dict(distribution.get("summary") or {})
    summary["channel_outcomes"] = distribution.get("channel_outcomes") or {}
    if generation.get("report_period"):
        summary["report_period"] = generation["report_period"]
    summary["content_sha256"] = generation.get("content_sha256", "")
    row.recipient_summary_json = summary
    row.status = (
        scheduling.STATUS_WITHHELD
        if delivery_status == "withheld"
        else scheduling.STATUS_SUCCEEDED
    )
    row.error_class = ""
    row.next_attempt_at = None
    session.commit()
    return {
        "status": row.status,
        "generation_status": row.generation_status,
        "delivery_status": row.delivery_status,
        "error_class": row.error_class,
        "attempt_count": int(row.attempt_count),
        "snapshot_id": row.snapshot_id,
    }


def _execute_one(
    session_factory: Callable[[], Session],
    settings: Settings,
    *,
    claimed: _ClaimedWindow,
    owner: str,
    now_fn: Callable[[], datetime],
) -> dict[str, Any]:
    """Run one claimed window: mark running, generate through Phase 22, distribute through Phase 19."""
    now = ensure_utc(now_fn()) or utcnow()
    with session_factory() as session:
        row = session.get(ReportSubscriptionExecution, claimed.execution_id)
        if row is None or row.lease_owner != owner:
            return {"skipped": True, "reason": "lease_not_owned"}
        row.subscription_version = int(claimed.subscription_version)
        row.status = scheduling.STATUS_RUNNING
        row.generation_status = "running"
        row.heartbeat_at = now
        row.lease_expires_at = now + timedelta(seconds=_lease_seconds(settings))
        row.updated_at = now
        session.commit()

    generation: dict[str, Any] = {}
    distribution: dict[str, Any] = {}
    error: BaseException | None = None
    try:
        with session_factory() as session:
            subscription = session.get(ReportSubscription, claimed.subscription_id)
            execution = session.get(ReportSubscriptionExecution, claimed.execution_id)
            if subscription is None or execution is None:  # pragma: no cover - FK integrity
                raise RuntimeError("subscription_or_execution_missing")
            # Idempotent *before* generating, not after a constraint violation. If this execution already
            # produced a report — because a previous attempt committed one and died before finalising —
            # regenerating would either duplicate evidence or, more likely, be refused by
            # ``uq_report_snapshot_execution`` and report a failure for a window that partly succeeded.
            # The existing snapshot is the truth; adopt it and continue to distribution.
            adopted = _snapshot_for_execution(session, execution=execution)
            if adopted is not None:
                generation = _generation_from_snapshot(row=subscription, snapshot=adopted)
                # A retry that finds a report already produced must honour the same withdrawal rule as the
                # recovery sweep. Until this existed, the two paths disagreed: recovery withheld, the retry
                # delivered, and which one ran depended on whether the previous tick's row happened to be
                # ``failed`` (a retry) or still lease-bound (recovery).
                if subscription.status in (policy.STATUS_PAUSED, policy.STATUS_REVOKED):
                    distribution = resume_distribution_for_execution(
                        session, row=subscription, execution=execution, snapshot=adopted, now=now
                    )
                    session.commit()
                    finished = ensure_utc(now_fn()) or utcnow()
                    with session_factory() as final_session:
                        outcome = _finalise(
                            final_session,
                            claimed=claimed,
                            owner=owner,
                            generation=generation,
                            distribution=distribution,
                            error=None,
                            now=finished,
                        )
                    if outcome is None:
                        return {"skipped": True, "reason": "lease_lost"}
                    return {
                        "skipped": False,
                        "generation": generation,
                        "distribution": distribution,
                        **outcome,
                    }
            else:
                generation = generate_report_for_execution(
                    session, row=subscription, execution=execution, settings=settings
                )
            snapshot = session.get(ReportSnapshot, generation["snapshot_id"])
            distribution = distribute_report(
                session,
                row=subscription,
                execution=execution,
                snapshot=snapshot,
                settings=settings,
                now=ensure_utc(now_fn()) or utcnow(),
            )
            session.commit()
    except Exception as exc:  # noqa: BLE001 - classified, recorded, never swallowed silently
        error = exc

    finished = ensure_utc(now_fn()) or utcnow()
    with session_factory() as session:
        outcome = _finalise(
            session,
            claimed=claimed,
            owner=owner,
            generation=generation,
            distribution=distribution,
            error=error,
            now=finished,
        )
    if outcome is None:
        return {"skipped": True, "reason": "lease_lost"}
    return {"skipped": False, "generation": generation, "distribution": distribution, **outcome}


def _lease_seconds(settings: Settings) -> int:
    configured = int(getattr(settings, "reporting_tick_lease_seconds", DEFAULT_LEASE_SECONDS) or 0)
    return max(MIN_LEASE_SECONDS, min(configured or DEFAULT_LEASE_SECONDS, MAX_LEASE_SECONDS))


def _summarise_missed(
    session_factory: Callable[[], Session],
    *,
    organisation_id: str | None,
    now: datetime,
    summary: dict[str, Any],
) -> None:
    """Record a ``missed`` execution row for each window that elapsed without one.

    This is the part that makes an unattended deployment honest: if nothing invoked the tick for a month,
    the workspace shows *which* windows were lost, by name, instead of an empty history that looks like
    nothing was ever due. Recording is idempotent thanks to ``UNIQUE (subscription_id, report_window_key)``,
    so a second tick cannot add a second row for the same lost window.
    """
    with session_factory() as session:
        stmt = select(ReportSubscription).where(
            ReportSubscription.status == policy.STATUS_ACTIVE
        )
        if organisation_id:
            stmt = stmt.where(ReportSubscription.organisation_id == organisation_id)
        rows = session.scalars(stmt).all()
        for row in rows:
            try:
                spec = spec_for_row(row)
            except scheduling.ScheduleSpecError:
                continue
            for window in _missed_windows(session, row, spec, now):
                execution = ReportSubscriptionExecution(
                    id=str(uuid.uuid4()),
                    organisation_id=row.organisation_id,
                    subscription_id=row.id,
                    subscription_version=int(row.version),
                    report_window_key=window.key,
                    window_start_at=ensure_utc(window.start_at) or now,
                    scheduled_for=ensure_utc(window.scheduled_for) or now,
                    trigger=scheduling.TRIGGER_SCHEDULED,
                    status=scheduling.STATUS_MISSED,
                    attempt_count=0,
                    max_attempts=int(row.max_attempts or 1),
                    next_attempt_at=None,
                    lease_owner="",
                    generation_status="skipped",
                    delivery_status="",
                    recipient_summary_json={},
                    error_class="window_elapsed_without_execution",
                    finished_at=now,
                    created_at=now,
                    updated_at=now,
                )
                savepoint = session.begin_nested()
                try:
                    session.add(execution)
                    session.flush()
                    savepoint.commit()
                except IntegrityError:
                    savepoint.rollback()
                    continue
                summary["missed_recorded"] = int(summary.get("missed_recorded", 0)) + 1
                summary["missed"].append(
                    {"subscription_id": row.id, "window_key": window.key}
                )
        session.commit()


def run_reporting_tick(
    session_factory: Callable[[], Session],
    settings: Settings,
    *,
    organisation_id: str | None = None,
    worker_id: str | None = None,
    now_fn: Callable[[], datetime] | None = None,
    max_windows: int | None = None,
    dry_run: bool = False,
    transport: Any = None,
) -> dict[str, Any]:
    """One bounded reporting pass: recover, plan, claim, generate, distribute, finalise.

    This is an ordinary function, not a loop and not a background task. ``python -m app.workers.reporting
    --once`` calls it once and exits with an exit code that reflects what happened. Nothing in the FastAPI
    lifespan calls it, and **the platform starts no scheduler of its own** — if nobody invokes it, the health
    payload says so in words rather than implying a worker is running.

    ``transport`` is accepted for symmetry with the Phase 19/20 workers and is **not** used: distribution
    writes the Phase 19 outbox, and the Phase 19 delivery worker performs the send. That separation is what
    lets a disabled transport be reported as ``deferred`` rather than as a failure of generation.

    Exit codes (mirrored by the worker module):
    ``0`` the pass completed, ``1`` a window failed or the pass itself failed, ``3`` another tick holds the
    scope lock.
    """
    del transport
    clock = now_fn or utcnow
    worker = worker_id or f"reporting-{uuid.uuid4().hex[:12]}"
    started = ensure_utc(clock()) or utcnow()
    limit = max(
        1,
        min(
            int(
                max_windows
                if max_windows is not None
                else getattr(settings, "reporting_tick_max_windows", DEFAULT_MAX_WINDOWS_PER_TICK)
                or DEFAULT_MAX_WINDOWS_PER_TICK
            ),
            MAX_WINDOWS_PER_TICK,
        ),
    )
    lease_seconds = _lease_seconds(settings)
    from app.domain.scheduling import resolve_provider

    provider_spec, provider_problem = resolve_provider(
        getattr(settings, "operations_scheduling_provider", "none")
    )
    summary: dict[str, Any] = {
        "mode": scheduling.MODE_REPORT_DRY_RUN if dry_run else scheduling.MODE_REPORT,
        "worker_id": worker,
        "provider": provider_spec.key if provider_spec is not None else "",
        "organisation_id": organisation_id,
        "started_at": started.isoformat(),
        "max_windows": limit,
        "lease_seconds": lease_seconds,
        "subscriptions_evaluated": 0,
        "due_windows": 0,
        "missed_windows": 0,
        "missed_detected": 0,
        "missed_recorded": 0,
        "stale_recovered": 0,
        "executions_claimed": 0,
        "executions_completed": 0,
        "executions_failed": 0,
        "executions_deferred": 0,
        "executions": [],
        "recovered": [],
        "missed": [],
        "subscription_errors": [],
        "notes": [],
        "status": "running",
        "exit_code": 0,
        "error_class": "",
    }
    if provider_problem:
        summary["status"] = "failed"
        summary["exit_code"] = 1
        summary["error_class"] = "provider_invalid"
        summary["finished_at"] = started.isoformat()
        summary["note"] = provider_problem
        return summary

    heartbeat_id = _heartbeat_start(
        session_factory,
        organisation_id=organisation_id,
        worker_id=worker,
        mode=str(summary["mode"]),
        provider=str(summary["provider"]),
        now=started,
    )
    summary["heartbeat_id"] = heartbeat_id

    locks = _ScopeLocks(
        session_factory,
        owner=worker,
        ttl_seconds=max(MIN_LEASE_SECONDS, int(getattr(settings, "operations_scheduler_lock_seconds", 900) or 900)),
        now_fn=clock,
    )
    gate_key = _lock_key(organisation_id)
    summary["lock_key"] = gate_key
    summary["lock_acquired"] = locks.acquire(gate_key, now=started)
    if not summary["lock_acquired"]:
        summary["status"] = "skipped_locked"
        summary["exit_code"] = 3
        summary["note"] = (
            "Another reporting tick holds the scope lock; this invocation recovered nothing and claimed "
            "nothing."
        )
        summary["finished_at"] = (ensure_utc(clock()) or utcnow()).isoformat()
        _heartbeat_finish(
            session_factory,
            heartbeat_id=heartbeat_id,
            status="skipped_locked",
            summary=summary,
            error_class="",
            now=ensure_utc(clock()) or utcnow(),
        )
        return summary

    locks.start_keeper()
    try:
        scopes = [organisation_id] if organisation_id else _scope_organisations(session_factory)
        summary["scopes"] = scopes
        remaining = limit
        for scope in scopes:
            if remaining <= 0:
                break
            now = ensure_utc(clock()) or started
            if not dry_run:
                with session_factory() as session:
                    recovered = _recover_stale(session, organisation_id=scope, now=now)
                summary["stale_recovered"] += len(recovered)
                summary["recovered"].extend(recovered)

            plans, diagnostics = plan_tick(
                session_factory,
                organisation_id=scope,
                now_fn=clock,
                limit=remaining,
            )
            summary["subscriptions_evaluated"] += diagnostics["subscriptions_evaluated"]
            summary["due_windows"] += diagnostics["due_windows"]
            summary["executions_deferred"] += diagnostics["executions_deferred"]
            summary["missed_detected"] += diagnostics["missed_windows"]
            summary["subscription_errors"].extend(diagnostics["subscription_errors"])
            summary["notes"].extend(diagnostics["notes"])
            remaining -= len(plans)

            if dry_run:
                for plan in plans:
                    summary["executions"].append(
                        {
                            "subscription_id": plan.subscription_id,
                            "subscription_key": plan.subscription_key,
                            "window_key": plan.report_window_key,
                            "action": plan.action,
                            "claimed": False,
                            "reason": "dry_run",
                        }
                    )
                continue

            for plan in plans:
                now = ensure_utc(clock()) or started
                locks.renew_all(now=now)
                if locks.any_lost():
                    summary["scope_lost"] = True
                    summary["error_class"] = summary["error_class"] or "scope_lock_lost"
                    break
                with session_factory() as session:
                    claimed = _claim(
                        session, plan=plan, owner=worker, now=now, lease_seconds=lease_seconds
                    )
                if claimed is None:
                    summary["executions_deferred"] += 1
                    continue
                summary["executions_claimed"] += 1
                outcome = _execute_one(
                    session_factory, settings, claimed=claimed, owner=worker, now_fn=clock
                )
                summary["executions"].append(
                    {
                        "execution_id": claimed.execution_id,
                        "subscription_id": claimed.subscription_id,
                        "subscription_key": claimed.subscription_key,
                        "window_key": claimed.report_window_key,
                        "action": claimed.action,
                        # Ids and outcome classes only: **no report content, no title, no address**.
                        "status": outcome.get("status", "unknown"),
                        "generation_status": outcome.get("generation_status", ""),
                        "delivery_status": outcome.get("delivery_status", ""),
                        "snapshot_id": outcome.get("snapshot_id"),
                        "attempt_count": outcome.get("attempt_count", claimed.attempt_count),
                        "error_class": outcome.get("error_class", ""),
                        "skipped_reason": outcome.get("reason", "") if outcome.get("skipped") else "",
                    }
                )
                if outcome.get("skipped"):
                    summary["executions_deferred"] += 1
                elif outcome.get("status") in (
                    scheduling.STATUS_SUCCEEDED,
                    scheduling.STATUS_WITHHELD,
                ):
                    summary["executions_completed"] += 1
                else:
                    summary["executions_failed"] += 1
                    if outcome.get("error_class"):
                        summary["error_class"] = summary["error_class"] or outcome["error_class"]
            if summary.get("scope_lost"):
                break

        if not dry_run:
            _summarise_missed(
                session_factory,
                organisation_id=organisation_id,
                now=ensure_utc(clock()) or started,
                summary=summary,
            )
            # One number an operator can trust: the missed executions actually *recorded* in this pass.
            # ``missed_detected`` is what the planner saw before this pass claimed a window (so it includes a
            # window that was subsequently executed), and using it as the reported figure would overstate the
            # damage.
            summary["missed_windows"] = int(summary.get("missed_recorded", 0))

        if summary.get("scope_lost"):
            summary["status"] = "failed"
            summary["exit_code"] = 1
            summary["error_class"] = summary["error_class"] or "scope_lock_lost"
        elif summary["executions_failed"]:
            summary["status"] = "failed"
            summary["exit_code"] = 1
            summary["error_class"] = summary["error_class"] or "execution_failed"
        else:
            summary["status"] = "succeeded"
            summary["exit_code"] = 0
    except Exception as exc:  # noqa: BLE001 - classified and reported, never silently swallowed
        summary["status"] = "failed"
        summary["exit_code"] = 1
        summary["error_class"] = sanitize_error_class(exc)
        summary["note"] = type(exc).__name__
    finally:
        locks.stop_keeper()
        finished = ensure_utc(clock()) or utcnow()
        try:
            locks.release_all(now=finished)
        except Exception:  # noqa: BLE001 - releasing is best-effort; the lease expires anyway
            pass
        summary["finished_at"] = finished.isoformat()
        _heartbeat_finish(
            session_factory,
            heartbeat_id=heartbeat_id,
            status=summary["status"] if summary["status"] != "running" else "failed",
            summary=summary,
            error_class=summary["error_class"],
            now=finished,
        )
    if dry_run and summary["status"] == "succeeded":
        summary["note"] = (
            "Dry run: nothing was recovered, claimed, generated or queued. The heartbeat this wrote is "
            "evidence of a dry-run invocation only and cannot verify the worker."
        )
    return summary


def _scope_organisations(session_factory: Callable[[], Session]) -> list[str]:
    from app.db.models import Organisation

    with session_factory() as session:
        return [
            str(oid)
            for oid in session.scalars(
                select(Organisation.id).order_by(Organisation.id.asc())
            ).all()
        ]


def reporting_health(
    session: Session, *, actor: ActorContext, settings: Settings | None = None
) -> dict[str, Any]:
    """What an operator needs to answer "is scheduled reporting actually happening?".

    Every number here is read from evidence: the execution ledger and the heartbeat table. Nothing is
    inferred from configuration, because configuration proves nothing about whether anything ran.
    """
    require_read(actor, "read reporting health")
    from app.db.models import SchedulerHeartbeat
    from app.domain.scheduling import resolve_provider

    resolved = settings if settings is not None else get_settings()
    now = utcnow()
    org_id = actor.organisation_id
    provider_spec, provider_problem = resolve_provider(
        getattr(resolved, "operations_scheduling_provider", "none")
    )

    def _latest(mode_scope: frozenset[str]) -> SchedulerHeartbeat | None:
        return session.scalar(
            select(SchedulerHeartbeat)
            .where(
                or_(
                    SchedulerHeartbeat.organisation_id == org_id,
                    SchedulerHeartbeat.organisation_id.is_(None),
                ),
                SchedulerHeartbeat.mode.in_(tuple(sorted(mode_scope))),
            )
            .order_by(SchedulerHeartbeat.started_at.desc())
            .limit(1)
        )

    heartbeat = _latest(frozenset({scheduling.MODE_REPORT}))
    dry = _latest(frozenset({scheduling.MODE_REPORT_DRY_RUN}))
    # "Verified" is deliberately narrower than "ran": only a *non-dry-run* pass that succeeded recently
    # establishes that scheduled reporting is actually happening. A dry run is honest evidence that the
    # command was invoked, and honest evidence of nothing else.
    most_recent = max(
        [row for row in (heartbeat, dry) if row is not None],
        key=lambda row: ensure_utc(row.started_at) or utcnow(),
        default=None,
    )
    stale_after = max(60, int(getattr(resolved, "operations_scheduler_heartbeat_stale_seconds", 900) or 900))

    def _describe(row: SchedulerHeartbeat | None) -> dict[str, Any] | None:
        if row is None:
            return None
        finished = ensure_utc(row.finished_at)
        reference = finished or ensure_utc(row.started_at)
        age = int((now - reference).total_seconds()) if reference is not None else None
        return {
            "id": row.id,
            "mode": row.mode,
            "status": row.status,
            "worker_id": row.worker_id,
            "started_at": _iso(row.started_at),
            "finished_at": _iso(row.finished_at),
            "age_seconds": age,
            "stale": bool(age is None or age > stale_after),
            "executions_claimed": row.executions_claimed,
            "executions_completed": row.executions_completed,
            "executions_failed": row.executions_failed,
            "missed_windows": row.missed_windows,
            # Whether this invocation *did* anything, as distinct from whether it succeeded: a dry run
            # succeeds at doing nothing, and an operator must not read that as work completed.
            "executed": bool(
                row.mode == scheduling.MODE_REPORT
                and int(row.executions_claimed or 0) > 0
            ),
            "error_class": row.error_class,
            "is_dry_run": row.mode == scheduling.MODE_REPORT_DRY_RUN,
            # Only a real, recent, successful pass proves the worker is doing its job. Everything else —
            # never invoked, a dry run, a failure, or a stale heartbeat — is reported as not verified.
            "verified": bool(
                row.mode == scheduling.MODE_REPORT
                and row.status == "succeeded"
                and age is not None
                and age <= stale_after
            ),
            "verified_definition": (
                "A non-dry-run reporting pass succeeded within heartbeat_stale_after_seconds."
            ),
        }

    counts = {
        status: int(
            session.scalar(
                select(func.count())
                .select_from(ReportSubscriptionExecution)
                .where(
                    ReportSubscriptionExecution.organisation_id == org_id,
                    ReportSubscriptionExecution.status == status,
                )
            )
            or 0
        )
        for status in scheduling.REPORT_EXECUTION_STATUSES
    }
    subscriptions = {
        status: int(
            session.scalar(
                select(func.count())
                .select_from(ReportSubscription)
                .where(
                    ReportSubscription.organisation_id == org_id,
                    ReportSubscription.status == status,
                )
            )
            or 0
        )
        for status in policy.SUBSCRIPTION_STATUSES
    }
    email_configured = _email_is_configured(resolved)
    return {
        "provider": provider_spec.to_dict() if provider_spec is not None else None,
        "provider_problem": provider_problem,
        "invocation": reporting_tick_invocation(),
        # No loop, no thread, no installed provider: the platform owns no scheduler for reports.
        "scheduler_running": False,
        "scheduler_installed": False,
        "last_tick": _describe(heartbeat),
        "last_dry_run": _describe(dry),
        # The most recent invocation of either kind, so an operator cannot mistake a dry run for a real one
        # by reading only one of the two fields above.
        "last_invocation": _describe(most_recent),
        "verified": bool(_describe(heartbeat) and _describe(heartbeat)["verified"]),
        "heartbeat_stale_after_seconds": stale_after,
        "subscriptions": subscriptions,
        "execution_counts": counts,
        "executions_total": sum(counts.values()),
        "email_configured": email_configured,
        "email_channel_state": "pending" if email_configured else "deferred",
        "email_channel_label": DELIVERY_STATE_LABELS[
            "pending" if email_configured else "deferred"
        ],
        "notes": [
            "The platform starts no scheduler of its own. A subscription runs only when this command is "
            f"invoked: {reporting_tick_invocation()}",
            (
                "No email transport is configured in this deployment, so email deliveries remain queued "
                "and are reported as deferred — never as sent."
                if not email_configured
                else "An email transport is configured; deliveries are attempted by the Phase 19 worker."
            ),
            (
                "Windows that elapsed without an execution are recorded as 'missed' and remain visible."
            ),
        ],
    }


__all__ = [
    "DELIVERY_STATE_LABELS",
    "NOTIFICATION_CATEGORY",
    "TICK_LOCK_PREFIX",
    "authority_for_actor",
    "create_subscription",
    "definition_for_row",
    "distribute_report",
    "generate_report_for_execution",
    "get_execution",
    "get_subscription",
    "list_events",
    "list_executions",
    "list_subscriptions",
    "pause_subscription",
    "plan_tick",
    "preview_subscription",
    "reporting_health",
    "reporting_tick_invocation",
    "request_manual_run",
    "require_read",
    "resume_subscription",
    "revoke_subscription",
    "run_reporting_tick",
    "sanitize_error_class",
    "spec_for_row",
    "update_subscription",
]
