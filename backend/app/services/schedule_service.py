"""Phase 20 — managed operations scheduling, run governance and worker reliability.

The service owns four things and deliberately nothing else:

1. **Definitions** — administrator-owned schedules (cadence + IANA timezone + policy), with audit.
2. **Claims** — deciding which windows are due and claiming each one exactly once, using the database
   unique constraint ``(schedule_id, window_key)`` rather than a read-then-write check or an advisory lock.
3. **Execution** — invoking the *existing* Phase 19 ``operational_cycle`` (SLA evaluation first, then
   notification delivery) and recording the per-step truth of what happened.
4. **Recovery** — bounded retries with backoff for failed windows, stale-lease recovery for a process that
   died mid-cycle, and missed-window detection for windows nobody ran at all.

It never re-implements delivery, escalation, notification or audit. A cycle is the Phase 19 cycle; an
audit row is a Phase 17 ``audit_events`` row; the tenant boundary is the platform's ``ActorContext``.

Honesty rules that are enforced in code, not just documented:

* an execution is ``succeeded`` only when the SLA step succeeded **and** the delivery step succeeded;
* a failed first step can never be reported as completion, and the delivery step is still recorded so an
  operator sees the whole cycle;
* a lease that outlives its process is recovered as ``abandoned`` evidence, never silently re-run;
* a heartbeat is written on every tick, so "configured" and "actually invoked" are different fields.
"""

from __future__ import annotations

import threading
import uuid
from collections.abc import Callable, Iterable
from typing import NamedTuple
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import case, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db.models import (
    NotificationDelivery,
    OperationsSchedule,
    OperationsScheduleEvent,
    ScheduleExecution,
    SchedulerHeartbeat,
    SlaEvaluationLease,
    ensure_utc,
    utcnow,
)
from app.domain import scheduling
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode
from app.security.auth import ActorContext, require_roles
from app.services import operational_cycle
from app.services.audit_service import record_audit_event
from app.services.email_transport import EmailTransport

DEFAULT_PAGE_SIZE = 25
MAX_PAGE_SIZE = 100

#: Prefix of the per-organisation tick lock held in ``operational_job_locks``. Two ticks cannot evaluate
#: the same tenant concurrently, but two ticks for different tenants do not block each other.
SCHEDULER_LOCK_PREFIX = "scheduler"

#: A window that is actually executing renews its lease this often (``lease_seconds / 3``), bounded so a
#: long lease is still refreshed regularly and a short lease is not renewed in a busy loop.
LEASE_RENEW_MIN_SECONDS = 5
LEASE_RENEW_MAX_SECONDS = 300

#: A tick renews the scope lock it holds this often (``lock_seconds / 3``), bounded for the same reasons.
#: Without this a tick that outlives ``operations_scheduler_lock_seconds`` would silently lose the scope
#: while it was still working in it, which is what the renewal exists to prevent.
TICK_LOCK_RENEW_MIN_SECONDS = 5
TICK_LOCK_RENEW_MAX_SECONDS = 300

STATE_RUNNING = "running"
STATE_DUE = "due"
STATE_IDLE = "idle"
STATE_DISABLED = "disabled"
STATE_NEVER_RUN = "never_run"
STATE_FAILING = "failing"
STATE_MISSED = "missed"


# ══════════════════════════════════════════════════════════════════════════════
# Authorisation
# ══════════════════════════════════════════════════════════════════════════════
def _require_internal(actor: ActorContext, action: str) -> None:
    if getattr(actor, "role", "") == "client":
        raise CatDomainError(
            DiagnosticErrorCode.AUTHORIZATION_DENIED,
            f"Client portal accounts cannot {action}.",
            http_status=403,
            diagnostics={"action": action},
        )


def _require_view(actor: ActorContext, action: str) -> None:
    _require_internal(actor, action)
    require_roles(actor, {"admin", "pm"}, action)


def require_view(actor: ActorContext, action: str) -> None:
    """Public form of :func:`_require_view` for API routes that need no session (e.g. the catalogue)."""
    _require_view(actor, action)


def _require_admin(actor: ActorContext, action: str) -> None:
    _require_internal(actor, action)
    require_roles(actor, {"admin"}, action)


def _invalid(message: str, *, code: str = "schedule") -> CatDomainError:
    return CatDomainError(
        DiagnosticErrorCode.OPERATIONS_SCHEDULE_INVALID,
        message,
        http_status=422,
        diagnostics={"subject": code},
    )


def _invalid_spec(exc: "scheduling.ScheduleSpecError") -> CatDomainError:
    """Translate a cadence/timezone problem into the Phase 20 diagnostic, with every problem listed."""
    return CatDomainError(
        DiagnosticErrorCode.OPERATIONS_SCHEDULE_INVALID,
        "This schedule definition is not valid: " + " ".join(exc.problems),
        http_status=422,
        diagnostics={"subject": "spec", "problems": list(exc.problems)},
    )


def _not_found() -> CatDomainError:
    return CatDomainError(
        DiagnosticErrorCode.RESOURCE_NOT_FOUND,
        "Schedule or execution not found.",
        http_status=404,
    )


def _require_reason(reason: str, action: str) -> str:
    cleaned = (reason or "").strip()
    if len(cleaned) < 8:
        raise CatDomainError(
            DiagnosticErrorCode.OPERATIONS_SCHEDULE_INVALID,
            f"A written reason of at least 8 characters is required to {action}.",
            http_status=422,
            diagnostics={"action": action},
        )
    return cleaned[:500]


# ══════════════════════════════════════════════════════════════════════════════
# Row helpers
# ══════════════════════════════════════════════════════════════════════════════
def _iso(value: datetime | None) -> str | None:
    resolved = ensure_utc(value)
    return resolved.isoformat() if resolved else None


def _weekdays_from_csv(text: str) -> tuple[int, ...]:
    values: list[int] = []
    for part in (text or "").split(","):
        part = part.strip()
        if not part:
            continue
        try:
            values.append(int(part))
        except ValueError:  # pragma: no cover - guarded on write
            continue
    return tuple(sorted({v for v in values if 0 <= v <= 6}))


def _weekdays_to_csv(values: Iterable[int]) -> str:
    return ",".join(str(int(v)) for v in sorted(set(values)))


def spec_for(row: OperationsSchedule) -> scheduling.ScheduleSpec:
    """Rebuild the validated cadence from a persisted row.

    A corrupt row raises ``ScheduleSpecError``; the tick reports it as a schedule-level failure instead of
    guessing a cadence that would run work at the wrong time.
    """
    return scheduling.ScheduleSpec.from_values(
        cadence=row.cadence,
        timezone=row.timezone,
        interval_minutes=row.interval_minutes,
        daily_at=row.daily_at,
        weekdays=_weekdays_from_csv(row.weekdays),
        anchor_at=ensure_utc(row.anchor_at),
    )


def _schedule_scope(session: Session, organisation_id: str):
    return select(OperationsSchedule).where(
        OperationsSchedule.organisation_id == organisation_id
    )


def _get_schedule(session: Session, *, organisation_id: str, schedule_id: str) -> OperationsSchedule:
    row = session.scalar(
        _schedule_scope(session, organisation_id).where(
            OperationsSchedule.id == schedule_id
        )
    )
    if row is None:
        raise _not_found()
    return row


def _last_execution(session: Session, schedule_id: str) -> ScheduleExecution | None:
    return session.scalar(
        select(ScheduleExecution)
        .where(ScheduleExecution.schedule_id == schedule_id)
        .order_by(ScheduleExecution.window_start_at.desc())
        .limit(1)
    )


def _live_execution(session: Session, schedule_id: str, now: datetime) -> ScheduleExecution | None:
    return session.scalar(
        select(ScheduleExecution)
        .where(
            ScheduleExecution.schedule_id == schedule_id,
            ScheduleExecution.status.in_(tuple(scheduling.LIVE_STATUSES)),
            or_(
                ScheduleExecution.lease_expires_at.is_(None),
                ScheduleExecution.lease_expires_at > now,
            ),
        )
        .order_by(ScheduleExecution.window_start_at.desc())
        .limit(1)
    )


def _execution_payload(row: ScheduleExecution | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {
        "id": row.id,
        "schedule_id": row.schedule_id,
        "schedule_version": row.schedule_version,
        "window_key": row.window_key,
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
        "exit_code": row.exit_code,
        "error_class": row.error_class,
        "sla_status": row.sla_status,
        "delivery_status": row.delivery_status,
        "sla_summary": row.sla_summary_json or {},
        "delivery_summary": row.delivery_summary_json or {},
        "created_at": _iso(row.created_at),
    }


def _missed_windows(
    session: Session,
    schedule: OperationsSchedule,
    spec: scheduling.ScheduleSpec,
    now: datetime,
) -> list[scheduling.Window]:
    """Windows inside the catch-up horizon that have no execution row and are past their grace."""
    horizon_start = now - timedelta(hours=max(0, int(schedule.max_catchup_hours)))
    windows = scheduling.windows_since(spec, horizon_start, now)
    if not windows:
        return []
    known = set(
        session.scalars(
            select(ScheduleExecution.window_key).where(
                ScheduleExecution.schedule_id == schedule.id,
                ScheduleExecution.window_key.in_([w.key for w in windows]),
            )
        ).all()
    )
    grace = timedelta(seconds=max(0, int(schedule.grace_seconds)))
    return [w for w in windows if w.key not in known and w.start_at + grace <= now]


def _schedule_payload(
    session: Session, row: OperationsSchedule, *, now: datetime
) -> dict[str, Any]:
    spec = spec_for(row)
    last = _last_execution(session, row.id)
    live = _live_execution(session, row.id, now)
    missed = _missed_windows(session, row, spec, now) if row.enabled else []
    last_status = last.status if last is not None else None

    if not row.enabled:
        state = STATE_DISABLED
    elif live is not None:
        state = STATE_RUNNING
    elif last is None:
        state = STATE_NEVER_RUN
    elif last_status in (scheduling.STATUS_FAILED, scheduling.STATUS_ABANDONED):
        state = STATE_FAILING
    elif missed:
        state = STATE_MISSED
    else:
        state = STATE_IDLE

    return {
        "id": row.id,
        "schedule_key": row.schedule_key,
        "name": row.name,
        "description": row.description,
        "enabled": bool(row.enabled),
        "state": state,
        "cadence": row.cadence,
        "timezone": row.timezone,
        "interval_minutes": row.interval_minutes,
        "daily_at": row.daily_at,
        "weekdays": list(_weekdays_from_csv(row.weekdays)),
        "anchor_at": _iso(row.anchor_at),
        "catch_up_policy": row.catch_up_policy,
        "grace_seconds": row.grace_seconds,
        "max_catchup_hours": row.max_catchup_hours,
        "max_attempts": row.max_attempts,
        "retry_base_seconds": row.retry_base_seconds,
        "retry_max_seconds": row.retry_max_seconds,
        "cycle_batch_size": row.cycle_batch_size,
        "version": row.version,
        "created_at": _iso(row.created_at),
        "updated_at": _iso(row.updated_at),
        "disabled_at": _iso(row.disabled_at),
        "last_enabled_at": _iso(row.last_enabled_at),
        **scheduling.describe_schedule_window(spec, now),
        "last_execution": _execution_payload(last),
        "live_execution_id": live.id if live is not None else None,
        "missed_windows": len(missed),
        "oldest_missed_window_at": _iso(min((w.start_at for w in missed), default=None)),
        "next_attempt_at": _iso(last.next_attempt_at) if last is not None else None,
    }


# ══════════════════════════════════════════════════════════════════════════════
# Evidence
# ══════════════════════════════════════════════════════════════════════════════
def _record_event(
    session: Session,
    *,
    organisation_id: str,
    schedule_id: str | None,
    event_type: str,
    summary: str,
    actor: ActorContext | None = None,
    execution_id: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> OperationsScheduleEvent:
    event = OperationsScheduleEvent(
        organisation_id=organisation_id,
        schedule_id=schedule_id,
        execution_id=execution_id,
        event_type=event_type,
        actor_id=actor.user_id if actor is not None else None,
        actor_role=actor.role if actor is not None else "worker",
        summary=summary[:2000],
        metadata_json=metadata or {},
        created_at=utcnow(),
    )
    session.add(event)
    session.flush()
    return event


def _audit(
    session: Session,
    *,
    actor: ActorContext,
    action: str,
    entity_type: str,
    entity_id: str,
    summary: str,
    metadata: dict[str, Any] | None = None,
) -> None:
    record_audit_event(
        session,
        organisation_id=actor.organisation_id,
        project_id=None,
        actor_id=actor.user_id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        summary=summary,
        metadata=metadata or {},
    )


# ══════════════════════════════════════════════════════════════════════════════
# CRUD
# ══════════════════════════════════════════════════════════════════════════════
def list_schedules(session: Session, *, actor: ActorContext) -> dict[str, Any]:
    _require_view(actor, "read operations schedules")
    now = utcnow()
    rows = session.scalars(
        _schedule_scope(session, actor.organisation_id).order_by(
            OperationsSchedule.created_at.asc()
        )
    ).all()
    return {
        "generated_at": _iso(now),
        "items": [_schedule_payload(session, row, now=now) for row in rows],
    }


def get_schedule(session: Session, *, actor: ActorContext, schedule_id: str) -> dict[str, Any]:
    _require_view(actor, "read an operations schedule")
    row = _get_schedule(session, organisation_id=actor.organisation_id, schedule_id=schedule_id)
    now = utcnow()
    payload = _schedule_payload(session, row, now=now)
    payload["executions"] = [
        _execution_payload(execution)
        for execution in session.scalars(
            select(ScheduleExecution)
            .where(ScheduleExecution.schedule_id == row.id)
            .order_by(ScheduleExecution.window_start_at.desc())
            .limit(20)
        ).all()
    ]
    payload["events"] = [
        {
            "id": event.id,
            "event_type": event.event_type,
            "actor_role": event.actor_role,
            "summary": event.summary,
            "metadata": event.metadata_json,
            "created_at": _iso(event.created_at),
        }
        for event in session.scalars(
            select(OperationsScheduleEvent)
            .where(OperationsScheduleEvent.schedule_id == row.id)
            .order_by(OperationsScheduleEvent.created_at.desc())
            .limit(20)
        ).all()
    ]
    return payload


def _clean_schedule_key(value: str) -> str:
    key = (value or "").strip().lower().replace(" ", "-")
    if not key or len(key) > 64:
        raise _invalid("schedule_key must be 1-64 characters.")
    allowed = set("abcdefghijklmnopqrstuvwxyz0123456789-_.")
    if not set(key) <= allowed:
        raise _invalid("schedule_key may contain only a-z, 0-9, '-', '_' and '.'.")
    return key


def create_schedule(
    session: Session,
    *,
    actor: ActorContext,
    schedule_key: str,
    name: str,
    reason: str,
    settings: Settings | None = None,
    description: str = "",
    cadence: str = scheduling.CADENCE_INTERVAL,
    timezone: str = "UTC",
    interval_minutes: int | None = None,
    daily_at: str | None = None,
    weekdays: Iterable[int] | None = None,
    enabled: bool = True,
    catch_up_policy: str = scheduling.CATCH_UP_SKIP,
    grace_seconds: int = 300,
    max_catchup_hours: int = 24,
    max_attempts: int | None = None,
    retry_base_seconds: int | None = None,
    retry_max_seconds: int | None = None,
    cycle_batch_size: int = 100,
    now: datetime | None = None,
) -> dict[str, Any]:
    _require_admin(actor, "create an operations schedule")
    reason_text = _require_reason(reason, "create a schedule")
    resolved_settings = settings if settings is not None else get_settings()
    moment = ensure_utc(now) or utcnow()
    key = _clean_schedule_key(schedule_key)
    title = (name or "").strip()
    if not title:
        raise _invalid("A schedule name is required.")

    existing = session.scalar(
        _schedule_scope(session, actor.organisation_id).where(
            OperationsSchedule.schedule_key == key
        )
    )
    if existing is not None:
        raise CatDomainError(
            DiagnosticErrorCode.OPERATIONS_SCHEDULE_INVALID,
            f"A schedule with key '{key}' already exists in this organisation.",
            http_status=409,
        )

    policy = (catch_up_policy or scheduling.CATCH_UP_SKIP).strip().lower()
    if policy not in scheduling.CATCH_UP_POLICIES:
        raise _invalid(f"catch_up_policy must be one of {', '.join(scheduling.CATCH_UP_POLICIES)}.")
    if not 0 <= int(grace_seconds) <= 86400:
        raise _invalid("grace_seconds must be between 0 and 86400.")
    if not 0 <= int(max_catchup_hours) <= 720:
        raise _invalid("max_catchup_hours must be between 0 and 720.")
    if not 1 <= int(cycle_batch_size) <= 1000:
        raise _invalid("cycle_batch_size must be between 1 and 1000.")

    try:
        spec = scheduling.ScheduleSpec.from_values(
            cadence=cadence,
            timezone=timezone,
            interval_minutes=interval_minutes if interval_minutes is not None else 15,
            daily_at=daily_at,
            weekdays=weekdays,
            anchor_at=(
                moment if (cadence or "").strip().lower() == scheduling.CADENCE_INTERVAL else None
            ),
        )
    except scheduling.ScheduleSpecError as exc:
        # An incoherent definition is a refused request (422), never a stored schedule and never a 500.
        raise _invalid_spec(exc) from exc

    resolved_attempts = int(
        max_attempts
        if max_attempts is not None
        else resolved_settings.operations_scheduler_default_max_attempts
    )
    if not 1 <= resolved_attempts <= 50:
        raise _invalid("max_attempts must be between 1 and 50.")
    base = int(
        retry_base_seconds
        if retry_base_seconds is not None
        else resolved_settings.operations_scheduler_retry_base_seconds
    )
    ceiling = int(
        retry_max_seconds
        if retry_max_seconds is not None
        else resolved_settings.operations_scheduler_retry_max_seconds
    )
    if base < 1 or ceiling < base:
        raise _invalid("retry_max_seconds must be greater than or equal to retry_base_seconds.")

    row = OperationsSchedule(
        organisation_id=actor.organisation_id,
        schedule_key=key,
        name=title,
        description=(description or "").strip()[:2000],
        cadence=spec.cadence,
        timezone=spec.timezone,
        interval_minutes=spec.interval_minutes,
        daily_at=spec.daily_at,
        weekdays=_weekdays_to_csv(spec.weekdays),
        anchor_at=ensure_utc(spec.anchor_at),
        enabled=bool(enabled),
        catch_up_policy=policy,
        grace_seconds=int(grace_seconds),
        max_catchup_hours=int(max_catchup_hours),
        max_attempts=resolved_attempts,
        retry_base_seconds=base,
        retry_max_seconds=ceiling,
        cycle_batch_size=int(cycle_batch_size),
        version=1,
        created_by_id=actor.user_id,
        updated_by_id=actor.user_id,
        created_at=moment,
        updated_at=moment,
        last_enabled_at=moment if enabled else None,
    )
    session.add(row)
    try:
        session.flush()
    except IntegrityError as exc:  # pragma: no cover - defensive against a concurrent create
        session.rollback()
        raise CatDomainError(
            DiagnosticErrorCode.OPERATIONS_SCHEDULE_INVALID,
            f"A schedule with key '{key}' already exists in this organisation.",
            http_status=409,
        ) from exc

    metadata = {
        "schedule_key": key,
        "cadence": spec.cadence,
        "timezone": spec.timezone,
        "interval_minutes": spec.interval_minutes if spec.cadence == "interval" else None,
        "daily_at": spec.daily_at if spec.cadence == "daily" else None,
        "weekdays": list(spec.weekdays),
        "enabled": bool(enabled),
        "catch_up_policy": policy,
        "max_attempts": resolved_attempts,
        "reason": reason_text,
    }
    _audit(
        session,
        actor=actor,
        action="operations.schedule_created",
        entity_type="operations_schedule",
        entity_id=row.id,
        summary=f"Operations schedule '{row.name}' ({key}) created.",
        metadata=metadata,
    )
    _record_event(
        session,
        organisation_id=actor.organisation_id,
        schedule_id=row.id,
        event_type="schedule_created",
        summary=f"Schedule '{row.name}' created with {spec.cadence} cadence in {spec.timezone}.",
        actor=actor,
        metadata=metadata,
    )
    session.commit()
    return get_schedule(session, actor=actor, schedule_id=row.id)


#: Fields an administrator may change, mapped to a human label for the before/after evidence.
_MUTABLE_FIELDS = (
    "name",
    "description",
    "cadence",
    "timezone",
    "interval_minutes",
    "daily_at",
    "weekdays",
    "enabled",
    "catch_up_policy",
    "grace_seconds",
    "max_catchup_hours",
    "max_attempts",
    "retry_base_seconds",
    "retry_max_seconds",
    "cycle_batch_size",
)


def update_schedule(
    session: Session,
    *,
    actor: ActorContext,
    schedule_id: str,
    reason: str,
    changes: dict[str, Any],
    now: datetime | None = None,
) -> dict[str, Any]:
    _require_admin(actor, "change an operations schedule")
    reason_text = _require_reason(reason, "change a schedule")
    row = _get_schedule(session, organisation_id=actor.organisation_id, schedule_id=schedule_id)
    moment = ensure_utc(now) or utcnow()

    unknown = sorted(set(changes) - set(_MUTABLE_FIELDS))
    if unknown:
        raise _invalid(f"Unknown schedule field(s): {', '.join(unknown)}.")

    before: dict[str, Any] = {}
    after: dict[str, Any] = {}
    for field in _MUTABLE_FIELDS:
        if field not in changes:
            continue
        new_value = changes[field]
        if field == "weekdays":
            new_value = list(new_value or [])
            current = list(_weekdays_from_csv(row.weekdays))
            stored = _weekdays_to_csv(new_value)
        elif field == "enabled":
            new_value = bool(new_value)
            current = bool(row.enabled)
            stored = new_value
        elif field in ("interval_minutes", "grace_seconds", "max_catchup_hours", "max_attempts",
                       "retry_base_seconds", "retry_max_seconds", "cycle_batch_size"):
            new_value = int(new_value)
            current = int(getattr(row, field))
            stored = new_value
        else:
            new_value = (new_value or "").strip() if isinstance(new_value, str) else new_value
            current = getattr(row, field)
            stored = new_value
        if current == new_value:
            continue
        before[field] = current
        after[field] = new_value
        setattr(row, field, stored)

    if not after:
        # Still auditable: an administrator asserted the schedule and nothing changed. Recording that is
        # more honest than pretending the request did something.
        _record_event(
            session,
            organisation_id=actor.organisation_id,
            schedule_id=row.id,
            event_type="schedule_unchanged",
            summary="Schedule change requested with no effective difference.",
            actor=actor,
            metadata={"reason": reason_text},
        )
        session.commit()
        return get_schedule(session, actor=actor, schedule_id=row.id)

    # Re-validate the resulting definition as a whole: changing one field can invalidate another
    # (e.g. weekly days on an interval cadence, or a timezone typo).
    try:
        spec = scheduling.ScheduleSpec.from_values(
            cadence=row.cadence,
            timezone=row.timezone,
            interval_minutes=row.interval_minutes,
            daily_at=row.daily_at,
            weekdays=_weekdays_from_csv(row.weekdays),
            anchor_at=ensure_utc(row.anchor_at),
        )
    except scheduling.ScheduleSpecError as exc:
        # The combination is invalid: refuse the whole change rather than persist half of it.
        raise _invalid_spec(exc) from exc
    if spec.cadence == scheduling.CADENCE_INTERVAL and spec.anchor_at is None:
        row.anchor_at = moment
    if spec.cadence == scheduling.CADENCE_DAILY and row.anchor_at is not None:
        # A daily cadence needs no anchor; keeping a stale one would imply an interval grid.
        row.anchor_at = None
    if "enabled" in after:
        row.disabled_at = None if after["enabled"] else moment
        row.disabled_by_id = None if after["enabled"] else actor.user_id
        if after["enabled"]:
            row.last_enabled_at = moment

    row.version = int(row.version or 1) + 1
    row.updated_by_id = actor.user_id
    row.updated_at = moment
    session.flush()

    metadata = {"reason": reason_text, "before": before, "after": after, "version": row.version}
    _audit(
        session,
        actor=actor,
        action="operations.schedule_updated",
        entity_type="operations_schedule",
        entity_id=row.id,
        summary=f"Operations schedule '{row.name}' ({row.schedule_key}) changed.",
        metadata=metadata,
    )
    _record_event(
        session,
        organisation_id=actor.organisation_id,
        schedule_id=row.id,
        event_type="schedule_updated",
        summary="Schedule changed: " + ", ".join(sorted(after.keys())) + ".",
        actor=actor,
        metadata=metadata,
    )
    session.commit()
    return get_schedule(session, actor=actor, schedule_id=row.id)


def list_executions(
    session: Session,
    *,
    actor: ActorContext,
    schedule_id: str | None = None,
    status: str | None = None,
    limit: int = DEFAULT_PAGE_SIZE,
) -> dict[str, Any]:
    _require_view(actor, "read schedule executions")
    limit = max(1, min(int(limit or DEFAULT_PAGE_SIZE), MAX_PAGE_SIZE))
    stmt = select(ScheduleExecution).where(
        ScheduleExecution.organisation_id == actor.organisation_id
    )
    if schedule_id:
        # Tenant-scoped: an id from another organisation behaves exactly like a missing one.
        _get_schedule(session, organisation_id=actor.organisation_id, schedule_id=schedule_id)
        stmt = stmt.where(ScheduleExecution.schedule_id == schedule_id)
    if status:
        if status not in scheduling.EXECUTION_STATUSES:
            raise _invalid(
                f"status must be one of {', '.join(scheduling.EXECUTION_STATUSES)}."
            )
        stmt = stmt.where(ScheduleExecution.status == status)
    rows = session.scalars(
        stmt.order_by(ScheduleExecution.window_start_at.desc()).limit(limit)
    ).all()
    return {
        "generated_at": _iso(utcnow()),
        "items": [_execution_payload(row) for row in rows],
    }


def retry_execution(
    session: Session,
    *,
    actor: ActorContext,
    execution_id: str,
    reason: str,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Administrator retry of a failed window. It never creates a second execution for the window."""
    _require_admin(actor, "retry a schedule execution")
    reason_text = _require_reason(reason, "retry an execution")
    moment = ensure_utc(now) or utcnow()
    row = session.scalar(
        select(ScheduleExecution).where(
            ScheduleExecution.id == execution_id,
            ScheduleExecution.organisation_id == actor.organisation_id,
        )
    )
    if row is None:
        raise _not_found()
    if row.status not in scheduling.RETRYABLE_STATUSES:
        raise CatDomainError(
            DiagnosticErrorCode.OPERATIONS_EXECUTION_RETRY_REFUSED,
            f"Execution is '{row.status}'; only failed or abandoned executions can be retried.",
            http_status=409,
            diagnostics={"status": row.status},
        )
    if int(row.attempt_count) >= int(row.max_attempts):
        raise CatDomainError(
            DiagnosticErrorCode.OPERATIONS_EXECUTION_RETRY_REFUSED,
            "The attempt budget for this window is exhausted; raise it on the schedule first.",
            http_status=409,
            diagnostics={"attempt_count": row.attempt_count, "max_attempts": row.max_attempts},
        )

    row.status = scheduling.STATUS_FAILED
    row.next_attempt_at = moment
    row.finished_at = row.finished_at or moment
    row.lease_owner = ""
    row.lease_expires_at = None
    row.trigger = scheduling.TRIGGER_OPERATOR_RETRY
    row.updated_at = moment
    session.flush()
    _audit(
        session,
        actor=actor,
        action="operations.execution_retry_requested",
        entity_type="schedule_execution",
        entity_id=row.id,
        summary=f"Retry of window {row.window_key} requested.",
        metadata={
            "reason": reason_text,
            "window_key": row.window_key,
            "attempt_count": row.attempt_count,
            "max_attempts": row.max_attempts,
        },
    )
    _record_event(
        session,
        organisation_id=actor.organisation_id,
        schedule_id=row.schedule_id,
        execution_id=row.id,
        event_type="execution_retry_requested",
        summary=f"Retry requested for window {row.window_key}.",
        actor=actor,
        metadata={"reason": reason_text},
    )
    session.commit()
    return _execution_payload(row) or {}


def list_events(
    session: Session, *, actor: ActorContext, limit: int = DEFAULT_PAGE_SIZE
) -> dict[str, Any]:
    _require_view(actor, "read scheduling events")
    limit = max(1, min(int(limit or DEFAULT_PAGE_SIZE), MAX_PAGE_SIZE))
    rows = session.scalars(
        select(OperationsScheduleEvent)
        .where(OperationsScheduleEvent.organisation_id == actor.organisation_id)
        .order_by(OperationsScheduleEvent.created_at.desc())
        .limit(limit)
    ).all()
    return {
        "items": [
            {
                "id": row.id,
                "schedule_id": row.schedule_id,
                "execution_id": row.execution_id,
                "event_type": row.event_type,
                "actor_role": row.actor_role,
                "summary": row.summary,
                "metadata": row.metadata_json,
                "created_at": _iso(row.created_at),
            }
            for row in rows
        ]
    }


# ══════════════════════════════════════════════════════════════════════════════
# Health
# ══════════════════════════════════════════════════════════════════════════════
def health(
    session: Session,
    *,
    actor: ActorContext,
    settings: Settings | None = None,
) -> dict[str, Any]:
    _require_view(actor, "read operations scheduling health")
    resolved_settings = settings if settings is not None else get_settings()
    now = utcnow()
    org_id = actor.organisation_id

    provider_spec, provider_problem = scheduling.resolve_provider(
        resolved_settings.operations_scheduling_provider
    )

    def _latest_heartbeat(*, mode_scope: frozenset[str]) -> SchedulerHeartbeat | None:
        statement = select(SchedulerHeartbeat).where(
            or_(
                SchedulerHeartbeat.organisation_id == org_id,
                SchedulerHeartbeat.organisation_id.is_(None),
            )
        )
        # A dry run proves the command was invoked and nothing more. It never establishes worker health,
        # so the "is this working?" question is answered only by a real tick. Phase 23's reporting ticks
        # share this table, so the scope is an explicit mode set: otherwise a reporting tick would make
        # this page claim an operations cycle had run.
        statement = statement.where(
            SchedulerHeartbeat.mode.in_(tuple(sorted(mode_scope)))
        )
        return session.scalar(statement.order_by(SchedulerHeartbeat.started_at.desc()).limit(1))

    # Phase 23 shares ``scheduler_heartbeats``. This page is the *operations* scheduler's page, so its
    # "last tick" is the last operations tick: a reporting tick proves something else entirely and must not
    # be presented here as an operations run.
    heartbeat = _latest_heartbeat(mode_scope=scheduling.OPERATIONAL_HEARTBEAT_MODES)
    # A real tick's evidence: a dry run proves the command was invoked and nothing more, so "is this
    # working?" is answered only by a non-dry-run operations tick.
    operational_heartbeat = _latest_heartbeat(mode_scope=frozenset({scheduling.MODE_ONCE}))
    stale_after = max(60, int(resolved_settings.operations_scheduler_heartbeat_stale_seconds))
    finished = ensure_utc(heartbeat.finished_at) if heartbeat is not None else None
    reference = finished or (ensure_utc(heartbeat.started_at) if heartbeat is not None else None)
    age_seconds = int((now - reference).total_seconds()) if reference is not None else None
    operational_finished = (
        ensure_utc(operational_heartbeat.finished_at) if operational_heartbeat is not None else None
    )
    operational_reference = operational_finished or (
        ensure_utc(operational_heartbeat.started_at) if operational_heartbeat is not None else None
    )
    operational_age_seconds = (
        int((now - operational_reference).total_seconds())
        if operational_reference is not None
        else None
    )
    last_was_dry_run = bool(heartbeat is not None and heartbeat.mode == "dry_run")

    schedules = session.scalars(
        _schedule_scope(session, org_id).order_by(OperationsSchedule.created_at.asc())
    ).all()
    schedule_payloads = [_schedule_payload(session, row, now=now) for row in schedules]

    window_start = now - timedelta(hours=24)
    counts = {
        status: int(
            session.scalar(
                select(func.count())
                .select_from(ScheduleExecution)
                .where(
                    ScheduleExecution.organisation_id == org_id,
                    ScheduleExecution.status == status,
                    ScheduleExecution.window_start_at >= window_start,
                )
            )
            or 0
        )
        for status in scheduling.EXECUTION_STATUSES
    }

    pending_deliveries = int(
        session.scalar(
            select(func.count())
            .select_from(NotificationDelivery)
            .where(
                NotificationDelivery.organisation_id == org_id,
                NotificationDelivery.status.in_(("pending", "retryable_failed")),
            )
        )
        or 0
    )
    due_sla_leases = int(
        session.scalar(
            select(func.count())
            .select_from(SlaEvaluationLease)
            .where(
                SlaEvaluationLease.organisation_id == org_id,
                SlaEvaluationLease.status.in_(("pending", "idle")),
                SlaEvaluationLease.next_check_at <= now,
            )
        )
        or 0
    )

    # Verified == "a real (non-dry-run) tick succeeded recently". A successful dry run is honestly
    # reported as a heartbeat, and honestly excluded from this.
    verified = bool(
        operational_heartbeat is not None
        and operational_heartbeat.status == "succeeded"
        and operational_heartbeat.mode != "dry_run"
        and operational_age_seconds is not None
        and operational_age_seconds <= stale_after
    )
    guidance: list[str] = []
    if not verified:
        guidance.append(
            "No recent scheduler tick has been recorded. A configured schedule does not run itself: "
            f"invoke '{operational_cycle_invocation()}' from an external scheduler or run it manually."
        )
    if last_was_dry_run:
        guidance.append(
            "The most recent invocation was a dry run (mode=dry_run). It claimed and executed nothing, so "
            "it does not establish that the scheduler is working; only a real tick does."
        )
    if provider_problem:
        guidance.append(
            "The configured scheduling provider is not a known provider; nothing is assumed about it."
        )
    if any(item["missed_windows"] for item in schedule_payloads):
        guidance.append(
            "Some schedule windows were missed. Missed windows are reported, never invented as runs."
        )

    return {
        "generated_at": _iso(now),
        "organisation_id": org_id,
        "provider": {
            # "configured" means a *resolvable* provider other than "none" has been declared. Neither
            # "none" nor an unknown provider name is reported as configured: claiming a provider is in
            # place while nothing can invoke a tick is exactly the false impression this phase removes.
            "configured": bool(provider_spec) and provider_spec.key != scheduling.DEFAULT_PROVIDER,
            "key": provider_spec.key if provider_spec else None,
            "label": provider_spec.label if provider_spec else None,
            "kind": provider_spec.kind if provider_spec else None,
            "problem": provider_problem,
            "verified": verified,
            "available_on_current_hosting": (
                provider_spec.available_on_current_hosting if provider_spec else None
            ),
            "cost_assumption": provider_spec.cost_assumption if provider_spec else "",
            "notes": provider_spec.notes if provider_spec else "",
        },
        "invocation": {
            "command": operational_cycle_invocation(),
            "mode": "run-once",
            "scheduler_installed_by_platform": False,
            "ordering": ["sla_evaluation", "notification_delivery"],
        },
        "heartbeat": {
            "has_ever_run": heartbeat is not None,
            "is_fresh": verified,
            "age_seconds": age_seconds,
            "stale_after_seconds": stale_after,
            # Mode is part of the evidence, not a detail: "dry_run" invoked the command without touching
            # a single window, so it can never be mistaken for an operational tick.
            "mode": heartbeat.mode if heartbeat is not None else None,
            "is_dry_run": last_was_dry_run,
            "verified": verified,
            "verified_definition": (
                "A non-dry-run tick succeeded within stale_after_seconds."
            ),
            "has_operational_tick": operational_heartbeat is not None,
            "operational_age_seconds": operational_age_seconds,
            "last_operational_tick": (
                {
                    "id": operational_heartbeat.id,
                    "status": operational_heartbeat.status,
                    "mode": operational_heartbeat.mode,
                    "provider": operational_heartbeat.provider,
                    "worker_id": operational_heartbeat.worker_id,
                    "started_at": _iso(operational_heartbeat.started_at),
                    "finished_at": _iso(operational_heartbeat.finished_at),
                    "executions_claimed": operational_heartbeat.executions_claimed,
                    "executions_completed": operational_heartbeat.executions_completed,
                    "executions_failed": operational_heartbeat.executions_failed,
                }
                if operational_heartbeat is not None
                else None
            ),
            "last": (
                {
                    "id": heartbeat.id,
                    "status": heartbeat.status,
                    "mode": heartbeat.mode,
                    "is_dry_run": heartbeat.mode == "dry_run",
                    "provider": heartbeat.provider,
                    "worker_id": heartbeat.worker_id,
                    "started_at": _iso(heartbeat.started_at),
                    "finished_at": _iso(heartbeat.finished_at),
                    "duration_ms": heartbeat.duration_ms,
                    "executions_claimed": heartbeat.executions_claimed,
                    "executions_completed": heartbeat.executions_completed,
                    "executions_failed": heartbeat.executions_failed,
                    "missed_windows": heartbeat.missed_windows,
                    "stale_recovered": heartbeat.stale_recovered,
                    "error_class": heartbeat.error_class,
                }
                if heartbeat is not None
                else None
            ),
        },
        "schedules": schedule_payloads,
        "executions_last_24h": counts,
        "backlog": {
            "pending_notification_deliveries": pending_deliveries,
            "sla_leases_due": due_sla_leases,
        },
        "guidance": guidance,
    }


def operational_cycle_invocation() -> str:
    return "python -m app.workers.operational_cycle --once"


def scheduler_invocation() -> str:
    return "python -m app.workers.scheduler --once"


def provider_catalogue() -> dict[str, Any]:
    return {
        "default": scheduling.DEFAULT_PROVIDER,
        "items": scheduling.provider_catalogue(),
        "note": (
            "A provider is a declaration of intent, not an installation. Nothing in this platform "
            "enables, purchases or assumes a scheduler."
        ),
    }


# ══════════════════════════════════════════════════════════════════════════════
# Tick: claim, execute, recover
# ══════════════════════════════════════════════════════════════════════════════
def _lock_key(organisation_id: str | None) -> str:
    """The ``operational_job_locks`` key guarding a scope.

    ``scheduler:all`` is the **gate** a global tick holds; ``scheduler:<org>`` guards one tenant. A tenant
    tick takes only its own organisation key, so two tenants never block each other. A global tick takes
    the gate *and* each organisation key it actually works on, in sorted order, which is what makes a
    global tick and a tenant tick mutually exclusive **for the same organisation** without serialising
    unrelated tenants (see ADR §11).
    """
    return f"{SCHEDULER_LOCK_PREFIX}:{organisation_id or 'all'}"


def _tick_lock_renewal_seconds(ttl_seconds: int) -> int:
    return max(TICK_LOCK_RENEW_MIN_SECONDS, min(int(ttl_seconds) // 3, TICK_LOCK_RENEW_MAX_SECONDS))


class _ScopeLocks:
    """The scope locks one tick owns, kept alive for the whole tick lifecycle.

    The scope lock is what makes recovery and claiming safe: **whoever holds an organisation's key does
    that organisation's recovery, planning and claiming**, and nobody else touches it. It is a *lease*,
    not a mutex, so three rules apply and all three are enforced by conditional SQL:

    * every renewal is owner-fenced (:func:`operational_cycle.renew_lock`), so an owner that lost the
      lock to a later invocation can never renew, release or overwrite that invocation's lock;
    * a keeper thread renews the whole set every ``ttl / 3`` seconds, so a tick that runs longer than
      ``operations_scheduler_lock_seconds`` keeps its scope instead of being silently replaced mid-flight;
    * a failed renewal is remembered (:attr:`lost`) and the caller stops working in that scope, because
      claiming work under a lock this process no longer holds would be exactly the double-recovery the
      lock exists to prevent.
    """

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
        self._ttl_seconds = max(30, int(ttl_seconds))
        self._now_fn = now_fn
        self._guard = threading.Lock()
        self._held: list[str] = []
        self._lost: list[str] = []
        self._renewals = 0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    # ── state ──────────────────────────────────────────────────────────────
    @property
    def owner(self) -> str:
        return self._owner

    @property
    def held(self) -> list[str]:
        with self._guard:
            return list(self._held)

    @property
    def lost(self) -> list[str]:
        with self._guard:
            return list(self._lost)

    @property
    def renewals(self) -> int:
        with self._guard:
            return self._renewals

    def any_lost(self) -> bool:
        with self._guard:
            return bool(self._lost)

    def scope_lost(self, organisation_id: str | None) -> bool:
        with self._guard:
            return _lock_key(organisation_id) in self._lost

    # ── acquisition ────────────────────────────────────────────────────────
    def acquire(self, key: str, *, now: datetime) -> bool:
        """Take a key, unless this instance has already lost it.

        ``lost`` wins over ``held``: a key whose renewal was refused (expired lease, or a later owner) is gone
        for this tick, so re-acquiring it here would resurrect exactly the ownership the refusal denied. In
        practice ``run_tick`` stops on ``any_lost()``; this makes the class itself refuse, not just its caller.
        """
        with self._guard:
            if key in self._lost:
                return False
            if key in self._held:
                return True
        with self._session_factory() as session:
            acquired = operational_cycle.acquire_lock(
                session,
                lock_key=key,
                owner=self._owner,
                now=now,
                ttl_seconds=self._ttl_seconds,
                note="operations scheduler tick",
            )
        if acquired:
            with self._guard:
                if key not in self._held:
                    self._held.append(key)
        return acquired

    def acquire_scope(self, organisation_id: str | None, *, now: datetime) -> bool:
        return self.acquire(_lock_key(organisation_id), now=now)

    # ── renewal ────────────────────────────────────────────────────────────
    def renew_all(self, *, now: datetime) -> list[str]:
        """Renew every lock still held. Returns the keys that could **not** be renewed.

        A key that fails to renew is moved to :attr:`lost` and is never renewed, released or re-acquired
        by this instance again: ownership moved, so this process must stop acting in that scope.
        """
        with self._guard:
            candidates = [key for key in self._held if key not in self._lost]
        newly_lost: list[str] = []
        for key in candidates:
            try:
                with self._session_factory() as session:
                    renewed = operational_cycle.renew_lock(
                        session,
                        lock_key=key,
                        owner=self._owner,
                        now=now,
                        ttl_seconds=self._ttl_seconds,
                    )
            except Exception:  # noqa: BLE001 - a keeper must never break the tick it protects
                renewed = False
            with self._guard:
                if renewed:
                    self._renewals += 1
                else:
                    if key not in self._lost:
                        self._lost.append(key)
                    newly_lost.append(key)
        return newly_lost

    def start_keeper(self) -> None:
        interval = _tick_lock_renewal_seconds(self._ttl_seconds)

        def keep() -> None:
            while not self._stop.wait(interval):
                self.renew_all(now=ensure_utc(self._now_fn()) or utcnow())

        self._thread = threading.Thread(
            target=keep, name=f"tick-lock-keeper-{self._owner[:12]}", daemon=True
        )
        self._thread.start()

    def stop_keeper(self) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None:
            thread.join(timeout=5.0)
            self._thread = None

    # ── release ────────────────────────────────────────────────────────────
    def release_all(self, *, now: datetime) -> list[str]:
        """Release every lock this instance still owns. Owner-fenced, so it is always safe to call."""
        with self._guard:
            keys = list(self._held)
            self._held = []
        released: list[str] = []
        for key in keys:
            if key in self._lost:
                # Ownership moved; the row now belongs to a later owner and must not be touched.
                continue
            try:
                with self._session_factory() as session:
                    if operational_cycle.release_lock(
                        session, lock_key=key, owner=self._owner, now=now
                    ):
                        released.append(key)
            except Exception:  # noqa: BLE001 - releasing is best effort; the lease expires anyway
                continue
        return released


def _claim_new_execution(
    session: Session,
    *,
    plan: "_PlannedWindow",
    owner: str,
    now: datetime,
    lease_seconds: int,
) -> "_ClaimedWindow | None":
    """Insert the one execution row for this window, or return ``None`` if it already exists.

    The database unique constraint ``(schedule_id, window_key)`` decides the winner. Two processes that
    compute the same window at the same time both attempt this insert; exactly one commits a row, and the
    loser is told so instead of running a second cycle.

    The claim happens **immediately before** the cycle runs (just-in-time claiming: planning writes
    nothing), so the lease stamped here covers execution rather than queueing.
    """
    execution_id = str(uuid.uuid4())
    row = ScheduleExecution(
        id=execution_id,
        organisation_id=plan.organisation_id,
        schedule_id=plan.schedule_id,
        schedule_version=plan.schedule_version,
        window_key=plan.window_key,
        window_start_at=ensure_utc(plan.window_start_at),
        scheduled_for=ensure_utc(plan.scheduled_for),
        trigger=plan.trigger,
        status=scheduling.STATUS_CLAIMED,
        attempt_count=1,
        max_attempts=int(plan.max_attempts or 1),
        next_attempt_at=None,
        lease_owner=owner,
        lease_expires_at=now + timedelta(seconds=max(60, lease_seconds)),
        started_at=now,
        created_at=now,
        updated_at=now,
    )
    savepoint = session.begin_nested()
    try:
        session.add(row)
        session.flush()
        savepoint.commit()
        session.commit()
    except IntegrityError:
        savepoint.rollback()
        session.rollback()
        return None
    return _claimed_snapshot(plan, execution_id=execution_id, attempt_count=1)


def _claim_retry(
    session: Session,
    *,
    plan: "_PlannedWindow",
    owner: str,
    now: datetime,
    lease_seconds: int,
) -> "_ClaimedWindow | None":
    """Take over a retryable execution for another attempt, atomically.

    The conditional ``UPDATE`` is the claim: it only matches a row that is still retryable, still under
    its attempt budget and actually due, so two ticks cannot both start the same attempt. ``RETURNING``
    reports the values of the row this statement actually updated — no second read is needed, and no
    expired ORM instance is dereferenced afterwards.

    ``synchronize_session=False`` matters: the ORM's "evaluate" strategy would compare the in-memory
    ``next_attempt_at`` (which SQLite hands back naive) with the timezone-aware ``now`` and raise
    ``TypeError`` before the statement ever reaches the database. The statement is authoritative.
    """
    result = session.execute(
        update(ScheduleExecution)
        .where(
            ScheduleExecution.id == plan.execution_id,
            ScheduleExecution.status.in_(tuple(scheduling.RETRYABLE_STATUSES)),
            ScheduleExecution.attempt_count < ScheduleExecution.max_attempts,
            or_(
                ScheduleExecution.next_attempt_at.is_(None),
                ScheduleExecution.next_attempt_at <= now,
            ),
        )
        .values(
            status=scheduling.STATUS_CLAIMED,
            attempt_count=ScheduleExecution.attempt_count + 1,
            trigger=plan.trigger,
            lease_owner=owner,
            lease_expires_at=now + timedelta(seconds=max(60, lease_seconds)),
            started_at=now,
            finished_at=None,
            next_attempt_at=None,
            error_class="",
            updated_at=now,
        )
        .returning(ScheduleExecution.window_key, ScheduleExecution.attempt_count)
        .execution_options(synchronize_session=False)
    )
    row = result.first()
    session.commit()
    if row is None:
        return None
    return _claimed_snapshot(
        plan, execution_id=str(plan.execution_id), attempt_count=int(row.attempt_count)
    )


def stale_candidates(
    session: Session, *, now: datetime, organisation_id: str | None
) -> list[str]:
    """Ids of executions whose lease has expired while they still claim to be live.

    A candidate is only a *candidate*: by the time the transition runs the row may already have been
    recovered by another invocation, renewed, or finished by its worker.
    """
    stmt = select(ScheduleExecution.id).where(
        ScheduleExecution.status.in_(tuple(scheduling.LIVE_STATUSES)),
        ScheduleExecution.lease_expires_at.is_not(None),
        ScheduleExecution.lease_expires_at <= now,
    )
    if organisation_id:
        stmt = stmt.where(ScheduleExecution.organisation_id == organisation_id)
    return [str(row) for row in session.scalars(stmt).all()]


def recover_execution(session: Session, *, execution_id: str, now: datetime) -> dict[str, Any] | None:
    """Conditionally abandon **one** execution row, and return it only if this call recovered it.

    The ``UPDATE`` restates the row's live state and expiry in its ``WHERE`` clause, so it can only move a
    row that is *still* live and *still* expired at the moment the statement runs. Under PostgreSQL's
    ``READ COMMITTED`` the predicate is re-evaluated against the committed row, so a worker that finished
    (or renewed) concurrently makes this statement match zero rows — and then no abandonment evidence is
    written, because nothing was abandoned.

    ``RETURNING`` is what makes the evidence fenced: the event is emitted for the row this statement
    actually transitioned, never for a row that merely looked stale a moment earlier.
    """
    result = session.execute(
        update(ScheduleExecution)
        .where(
            ScheduleExecution.id == execution_id,
            # Re-stated so the transition is atomic: only a live row with an expired lease changes.
            ScheduleExecution.status.in_(tuple(scheduling.LIVE_STATUSES)),
            ScheduleExecution.lease_expires_at.is_not(None),
            ScheduleExecution.lease_expires_at <= now,
        )
        .values(
            status=scheduling.STATUS_ABANDONED,
            error_class="worker_abandoned",
            finished_at=func.coalesce(ScheduleExecution.finished_at, now),
            lease_owner="",
            lease_expires_at=None,
            # A window with attempts left becomes due again; the next claim increments the attempt count
            # and re-runs the *cycle*, which is safe because the Phase 18/19 workers are lease-based and
            # idempotent per stage/delivery.
            next_attempt_at=case(
                (ScheduleExecution.attempt_count < ScheduleExecution.max_attempts, now),
                else_=None,
            ),
            updated_at=now,
        )
        .returning(
            ScheduleExecution.id,
            ScheduleExecution.organisation_id,
            ScheduleExecution.schedule_id,
            ScheduleExecution.window_key,
            ScheduleExecution.attempt_count,
            ScheduleExecution.max_attempts,
        )
        .execution_options(synchronize_session=False)
    )
    row = result.first()
    if row is None:
        return None
    _record_event(
        session,
        organisation_id=row.organisation_id,
        schedule_id=row.schedule_id,
        execution_id=row.id,
        event_type="execution_abandoned",
        summary=(
            f"Execution of window {row.window_key} was abandoned by its worker "
            f"(attempt {row.attempt_count}/{row.max_attempts})."
        ),
        metadata={
            "window_key": row.window_key,
            "attempt_count": int(row.attempt_count),
            "max_attempts": int(row.max_attempts),
        },
    )
    return {
        "execution_id": row.id,
        "schedule_id": row.schedule_id,
        "organisation_id": row.organisation_id,
        "window_key": row.window_key,
        "attempt_count": int(row.attempt_count),
        "max_attempts": int(row.max_attempts),
    }


def _recover_stale_executions(
    session: Session, *, now: datetime, organisation_id: str | None
) -> list[dict[str, Any]]:
    """Recover every genuinely-abandoned execution in scope, one conditional transition at a time."""
    recovered: list[dict[str, Any]] = []
    for execution_id in stale_candidates(
        session, now=now, organisation_id=organisation_id
    ):
        item = recover_execution(session, execution_id=execution_id, now=now)
        if item is not None:
            recovered.append(item)
    if recovered:
        session.commit()
    return recovered


class _PlannedWindow(NamedTuple):
    """A window this tick *intends* to run, computed from a read-only planning pass.

    Planning writes nothing at all: no execution row, no lease. The row is claimed immediately before the
    cycle runs, so two ticks cannot leave half this batch claimed while the first cycles execute.
    """

    schedule_id: str
    schedule_key: str
    organisation_id: str
    schedule_version: int
    max_attempts: int
    cycle_batch_size: int
    retry_base_seconds: int
    retry_max_seconds: int
    action: str
    trigger: str
    window_key: str
    window_start_at: datetime
    scheduled_for: datetime
    execution_id: str | None = None


class _ClaimedWindow(NamedTuple):
    """A plain snapshot of everything the execution phase needs, taken at claim time.

    ORM instances must not be carried across sessions: every claim commits, which expires the
    instances, and reading an expired attribute after its session has closed raises
    ``DetachedInstanceError``. On SQLite a single-window tick happened to hide that; PostgreSQL exposed it
    immediately. A snapshot is also the honest unit here — the execution is described by ids and policy
    values, not by a live database object.
    """

    schedule_id: str
    schedule_key: str
    execution_id: str
    window_key: str
    organisation_id: str
    cycle_batch_size: int
    retry_base_seconds: int
    retry_max_seconds: int
    attempt_count: int


def _claimed_snapshot(
    plan: _PlannedWindow, *, execution_id: str, attempt_count: int
) -> _ClaimedWindow:
    return _ClaimedWindow(
        schedule_id=plan.schedule_id,
        schedule_key=plan.schedule_key,
        execution_id=execution_id,
        window_key=plan.window_key,
        organisation_id=plan.organisation_id,
        cycle_batch_size=plan.cycle_batch_size,
        retry_base_seconds=plan.retry_base_seconds,
        retry_max_seconds=plan.retry_max_seconds,
        attempt_count=int(attempt_count),
    )


def _plan_from_schedule(
    schedule: OperationsSchedule,
    *,
    action: str,
    trigger: str,
    window_key: str,
    window_start_at: datetime,
    scheduled_for: datetime,
    execution_id: str | None = None,
) -> _PlannedWindow:
    """Snapshot the schedule policy while its session is open (a plan outlives that session)."""
    return _PlannedWindow(
        schedule_id=str(schedule.id),
        schedule_key=str(schedule.schedule_key),
        organisation_id=str(schedule.organisation_id),
        schedule_version=int(schedule.version or 1),
        max_attempts=int(schedule.max_attempts or 1),
        cycle_batch_size=int(schedule.cycle_batch_size or 100),
        retry_base_seconds=int(schedule.retry_base_seconds or 300),
        retry_max_seconds=int(schedule.retry_max_seconds or 3600),
        action=action,
        trigger=trigger,
        window_key=window_key,
        window_start_at=ensure_utc(window_start_at) or window_start_at,
        scheduled_for=ensure_utc(scheduled_for) or scheduled_for,
        execution_id=execution_id,
    )


def _lease_renewal_seconds(lease_seconds: int) -> int:
    return max(LEASE_RENEW_MIN_SECONDS, min(int(lease_seconds) // 3, LEASE_RENEW_MAX_SECONDS))


def _renew_lease(
    session_factory: Callable[[], Session],
    *,
    execution_id: str,
    owner: str,
    now: datetime,
    lease_seconds: int,
) -> bool:
    """Extend the lease of a window this process still owns. Owner-fenced, so it cannot steal a row.

    Returns ``False`` when ownership was lost (or the row already finished), which the caller treats as a
    fence: the cycle keeps running but its outcome will not be written by this owner.
    """
    with session_factory() as session:
        result = session.execute(
            update(ScheduleExecution)
            .where(
                ScheduleExecution.id == execution_id,
                ScheduleExecution.lease_owner == owner,
                ScheduleExecution.status.in_(tuple(scheduling.LIVE_STATUSES)),
            )
            .values(
                lease_expires_at=now + timedelta(seconds=max(60, lease_seconds)),
                updated_at=now,
            )
            .execution_options(synchronize_session=False)
        )
        session.commit()
        return result.rowcount == 1


def _lease_keeper(
    session_factory: Callable[[], Session],
    *,
    execution_id: str,
    owner: str,
    lease_seconds: int,
    interval_seconds: int,
    stop: threading.Event,
    lost: list[str],
    now_fn: Callable[[], datetime],
) -> None:
    """Heartbeat the lease of the window being executed, so a long cycle is never recovered underneath it.

    A live execution is not only "claimed recently": it renews for as long as it runs. If renewal fails —
    the row was recovered, or finished by someone else — the fence is recorded and renewals stop.
    """
    while not stop.wait(interval_seconds):
        try:
            renewed = _renew_lease(
                session_factory,
                execution_id=execution_id,
                owner=owner,
                now=ensure_utc(now_fn()) or utcnow(),
                lease_seconds=lease_seconds,
            )
        except Exception as exc:  # noqa: BLE001 - a keeper must never break the cycle it protects
            lost.append(type(exc).__name__)
            return
        if not renewed:
            lost.append("lease_lost")
            return


def _execute_cycle(
    session_factory: Callable[[], Session],
    settings: Settings,
    *,
    plan: _ClaimedWindow,
    owner: str,
    transport: EmailTransport | None,
    now_fn: Callable[[], datetime],
) -> dict[str, Any]:
    """Run the Phase 19 operational cycle for one claimed window."""
    return operational_cycle.run_cycle(
        session_factory,
        settings,
        transport=transport,
        worker_id=owner,
        organisation_id=plan.organisation_id,
        sla_batch_size=int(plan.cycle_batch_size or settings.sla_worker_batch_size),
        delivery_batch_size=int(
            plan.cycle_batch_size or settings.notification_delivery_batch_size
        ),
        now_fn=now_fn,
        lock_key=operational_cycle.lock_key_for_organisation(plan.organisation_id),
    )


def _finalise_execution(
    session: Session,
    *,
    execution_id: str,
    owner: str,
    result: dict[str, Any],
    now: datetime,
    retry_base_seconds: int,
    retry_max_seconds: int,
    settings: Settings,
) -> dict[str, Any] | None:
    """Write the outcome back, but only while this process still owns the lease.

    Returns a plain snapshot rather than the ORM row: the commit below expires the instance, and the
    caller's next attribute read would happen outside this session.
    """
    sla_status = str((result.get("sla") or {}).get("status") or "not_run")
    delivery_status = str((result.get("delivery") or {}).get("status") or "not_run")
    cycle_status = str(result.get("status") or "failed")
    succeeded = (
        cycle_status == "succeeded"
        and sla_status == "succeeded"
        and delivery_status == "succeeded"
    )
    row = session.get(ScheduleExecution, execution_id)
    if row is None or row.lease_owner != owner:
        return None

    row.sla_status = sla_status
    row.delivery_status = delivery_status
    row.sla_summary_json = _bounded_summary(result.get("sla"))
    row.delivery_summary_json = _bounded_summary(result.get("delivery"))
    row.exit_code = int(result.get("exit_code") or 0)
    row.duration_ms = max(
        0, int((now - (ensure_utc(row.started_at) or now)).total_seconds() * 1000)
    )
    row.finished_at = now
    row.lease_expires_at = None
    row.updated_at = now
    if succeeded:
        row.status = scheduling.STATUS_SUCCEEDED
        row.error_class = ""
        row.next_attempt_at = None
    else:
        row.status = scheduling.STATUS_FAILED
        row.error_class = str(
            result.get("error_class")
            or (result.get("sla") or {}).get("error_class")
            or (result.get("delivery") or {}).get("error_class")
            or ("sla_step_failed" if sla_status != "succeeded" else "cycle_failed")
        )[:120]
        attempts = int(row.attempt_count)
        if attempts < int(row.max_attempts):
            delay = scheduling.retry_delay_seconds(
                attempts,
                base_seconds=int(retry_base_seconds or 300),
                max_seconds=int(retry_max_seconds or 3600),
                jitter_ratio=float(settings.notification_delivery_jitter_ratio or 0.0),
                seed=f"{row.schedule_id}:{row.window_key}",
            )
            row.next_attempt_at = now + timedelta(seconds=delay)
        else:
            row.next_attempt_at = None
    session.flush()
    _record_event(
        session,
        organisation_id=row.organisation_id,
        schedule_id=row.schedule_id,
        execution_id=row.id,
        event_type="execution_completed" if succeeded else "execution_failed",
        summary=(
            f"Window {row.window_key} completed (sla={sla_status}, delivery={delivery_status})."
            if succeeded
            else f"Window {row.window_key} failed (sla={sla_status}, delivery={delivery_status}, "
            f"error_class={row.error_class})."
        ),
        metadata={
            "window_key": row.window_key,
            "attempt_count": row.attempt_count,
            "sla_status": sla_status,
            "delivery_status": delivery_status,
            "exit_code": row.exit_code,
        },
    )
    snapshot = {
        "status": row.status,
        "sla_status": row.sla_status,
        "delivery_status": row.delivery_status,
        "attempt_count": int(row.attempt_count),
        "error_class": row.error_class,
    }
    session.commit()
    return snapshot


def _bounded_summary(value: Any) -> dict[str, Any]:
    """Keep the audit-visible summary small and free of anything that is not a counter or a class."""
    if not isinstance(value, dict):
        return {}
    keep = (
        "status",
        "error_class",
        "claimed",
        "delivered",
        "suppressed",
        "deferred",
        "retried",
        "failed",
        "skipped",
        "unconfirmed",
        "reconciled",
        "needs_reconciliation",
        "discovered",
        "escalated",
        "processed",
        "closed",
        "scanned",
        "organisations",
        "duration_ms",
        "transport",
    )
    return {key: value[key] for key in keep if key in value}


def _empty_summary(worker_id: str, provider: str, started: datetime) -> dict[str, Any]:
    return {
        "worker_id": worker_id,
        "provider": provider,
        "started_at": started.isoformat(),
        "finished_at": None,
        "status": "running",
        "exit_code": 0,
        "lock_acquired": False,
        "lock_released": False,
        "lock_key": "",
        "lock_ttl_seconds": 0,
        "lock_renewal_seconds": 0,
        "tick_lock_renewals": 0,
        "tick_lock_lost": [],
        "locks_held": [],
        "scopes": [],
        "scopes_deferred": [],
        "scopes_released": [],
        "scope_lost": False,
        "storage": "database",
        "scheduler_installed_by_platform": False,
        "ordering": ["sla_evaluation", "notification_delivery"],
        "schedules_evaluated": 0,
        "due_windows": 0,
        "executions_claimed": 0,
        "executions_completed": 0,
        "executions_failed": 0,
        "executions_deferred": 0,
        "missed_windows": 0,
        "stale_recovered": 0,
        "recovered_executions": [],
        "provider_problem": "",
        "schedule_errors": [],
        "executions": [],
        "error_class": "",
        "dry_run": False,
        "note": "",
    }


def run_tick(
    session_factory: Callable[[], Session],
    settings: Settings,
    *,
    organisation_id: str | None = None,
    worker_id: str | None = None,
    now_fn: Callable[[], datetime] = utcnow,
    transport: EmailTransport | None = None,
    max_windows: int | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Perform exactly one bounded scheduler tick and return its truthful summary.

    Order of operations, and why:

    1. resolve the declared provider (reporting only) and refuse to pretend when it is unknown;
    2. take the scope lock — a *lease*, renewed for the whole tick by a keeper thread and again immediately
       before every claim. A second concurrent tick touching the same scope does nothing and says so
       (``skipped_locked``); an invocation that loses its lease mid-run stops claiming and reports
       ``scope_lock_lost``;
    3. **inside that lock**, recover leases that expired. Recovery is a conditional database transition, so
       it is safe even between scopes, but it belongs inside the lock so only the tick that holds the
       scope can abandon the scope's work — and so an abandoned window is requeued before this tick plans
       anything;
    4. plan, read-only, which windows this tick would run, bounded by ``max_windows``;
    5. claim each window **just before** running it, stamping its lease then, and keep renewing that lease
       with a keeper thread for as long as the cycle runs;
    6. execute the Phase 19 cycle and record per-step truth;
    7. write the heartbeat and exit.

    ``dry_run`` performs no recovery, claims nothing, writes no execution event and runs no cycle: it reports
    the plan it *would* execute and writes a heartbeat marked ``mode=dry_run``, which never makes the worker
    look healthy. It **does** take the scope gate key while it plans (so the plan it reports is one coherent
    snapshot), which means a dry run can temporarily exclude a concurrent invocation on the same scope: a
    global tick may legitimately answer ``skipped_locked`` because a dry run is in flight. Dry runs are
    non-mutating, not side-effect free. See ADR §12 and the runbook.
    """
    owner = worker_id or f"scheduler-{uuid.uuid4().hex[:12]}"
    started = ensure_utc(now_fn()) or utcnow()
    provider_spec, provider_problem = scheduling.resolve_provider(
        settings.operations_scheduling_provider
    )
    summary = _empty_summary(owner, provider_spec.key if provider_spec else "", started)
    summary["provider_problem"] = provider_problem
    summary["dry_run"] = bool(dry_run)
    limit = max(
        1,
        min(
            int(max_windows or settings.operations_scheduler_max_windows_per_tick or 25),
            200,
        ),
    )
    lease_seconds = max(120, int(settings.operations_scheduler_lease_seconds or 900))

    with session_factory() as session:
        heartbeat = SchedulerHeartbeat(
            id=str(uuid.uuid4()),
            organisation_id=organisation_id,
            worker_id=owner,
            provider=summary["provider"],
            mode="dry_run" if dry_run else "once",
            status="running",
            started_at=started,
        )
        session.add(heartbeat)
        session.commit()
        summary["heartbeat_id"] = heartbeat.id

    if provider_problem:
        _finish_heartbeat(
            session_factory,
            heartbeat_id=summary["heartbeat_id"],
            summary=summary,
            status="failed",
            error_class="provider_invalid",
            now=ensure_utc(now_fn()) or utcnow(),
        )
        summary["status"] = "failed"
        summary["exit_code"] = 1
        summary["error_class"] = "provider_invalid"
        summary["finished_at"] = (ensure_utc(now_fn()) or utcnow()).isoformat()
        return summary

    # ── 1. Scope lock: leased *and renewed for the whole tick* ──────────────
    #
    # The lock is a lease with a TTL, so a tick that outlives ``operations_scheduler_lock_seconds`` would
    # otherwise let the next invocation in while it was still working. A keeper thread renews every
    # ``ttl / 3`` seconds with an owner-fenced conditional UPDATE, which means (a) the scope stays ours for
    # as long as we are alive, and (b) if we ever *do* lose it, we stop claiming instead of fighting.
    tick_ttl = max(30, int(settings.operations_scheduler_lock_seconds or 900))
    locks = _ScopeLocks(session_factory, owner=owner, ttl_seconds=tick_ttl, now_fn=now_fn)
    gate_key = _lock_key(organisation_id)
    summary["lock_key"] = gate_key
    summary["lock_ttl_seconds"] = tick_ttl
    summary["lock_renewal_seconds"] = int(_tick_lock_renewal_seconds(tick_ttl))
    summary["lock_acquired"] = locks.acquire(gate_key, now=started)
    if not summary["lock_acquired"]:
        summary["status"] = "skipped_locked"
        summary["exit_code"] = 3
        summary["note"] = (
            "Another scheduler tick holds the scope lock; this invocation recovered nothing and claimed "
            "nothing. The lock holder is responsible for recovering abandoned leases in this scope."
        )
        summary["finished_at"] = (ensure_utc(now_fn()) or utcnow()).isoformat()
        _finish_heartbeat(
            session_factory,
            heartbeat_id=summary["heartbeat_id"],
            summary=summary,
            status="skipped_locked",
            error_class="",
            now=ensure_utc(now_fn()) or utcnow(),
        )
        return summary

    locks.start_keeper()
    try:
        if dry_run:
            # ── 2. Dry run: read-only planning, and *only* planning ──────────
            #
            # No recovery (an expired execution is left exactly as it is, evidence and all), no claim,
            # no execution event, no cycle. It holds the gate key so the plan it reports is a coherent
            # snapshot, and it holds it briefly — but it does hold it, so a concurrent global tick can
            # legitimately report ``skipped_locked`` while a dry run is planning (ADR §12).
            plans = _plan_windows(
                session_factory,
                summary=summary,
                organisation_id=organisation_id,
                started=started,
                now_fn=now_fn,
                limit=limit,
            )
            for plan in plans:
                summary["executions"] = summary["executions"] + [
                    {
                        "schedule_id": plan.schedule_id,
                        "schedule_key": plan.schedule_key,
                        "window_key": plan.window_key,
                        "action": plan.action,
                        "claimed": False,
                        "reason": "dry_run",
                    }
                ]
            summary["status"] = "succeeded"
            summary["exit_code"] = 0
            summary["note"] = (
                "Dry run: nothing was recovered, claimed or executed. The heartbeat this wrote is "
                "evidence of a dry-run invocation only and cannot verify the worker."
            )
        else:
            scopes = _scope_organisations(session_factory, organisation_id=organisation_id)
            summary["scopes"] = scopes
            remaining = limit
            for org in scopes:
                if remaining <= 0:
                    break
                if organisation_id is None:
                    # A global tick works an organisation only while holding *that* organisation's key.
                    # A concurrent tenant tick keeps its own scope and this tick defers that org rather
                    # than touching a single row of it (ADR §11).
                    if not locks.acquire_scope(org, now=ensure_utc(now_fn()) or started):
                        summary["scopes_deferred"].append(org)
                        continue
                if locks.any_lost():
                    summary["scope_lost"] = True
                    summary["error_class"] = "scope_lock_lost"
                    break

                # ── 3. Recovery, inside the lock for this scope ─────────────
                with session_factory() as session:
                    recovered = _recover_stale_executions(
                        session, now=ensure_utc(now_fn()) or started, organisation_id=org
                    )
                summary["stale_recovered"] += len(recovered)
                summary["recovered_executions"].extend(
                    {
                        "execution_id": item["execution_id"],
                        "schedule_id": item["schedule_id"],
                        "window_key": item["window_key"],
                    }
                    for item in recovered
                )

                plans = _plan_windows(
                    session_factory,
                    summary=summary,
                    organisation_id=org,
                    started=started,
                    now_fn=now_fn,
                    limit=remaining,
                )
                remaining -= len(plans)
                _run_tick_body(
                    session_factory,
                    settings,
                    summary=summary,
                    plans=plans,
                    owner=owner,
                    organisation_id=org,
                    started=started,
                    now_fn=now_fn,
                    transport=transport,
                    lease_seconds=lease_seconds,
                    locks=locks,
                )

            if summary["scope_lost"]:
                # Partial work may well have succeeded, but this tick lost the authority it was relying
                # on, so it must not report a clean run. The new owner finishes the scope.
                summary["status"] = "failed"
                summary["exit_code"] = 1
                summary["error_class"] = summary["error_class"] or "scope_lock_lost"
                summary["note"] = (
                    "This tick lost its scope lock mid-run (renewal was refused). It stopped claiming; "
                    "the invocation that now owns the scope is responsible for the remaining windows."
                )
            elif summary["executions_failed"]:
                summary["status"] = "failed"
                summary["exit_code"] = 1
                summary["error_class"] = summary["error_class"] or "execution_failed"
            else:
                summary["status"] = "succeeded"
                summary["exit_code"] = 0
    except Exception as exc:  # noqa: BLE001 - classified, reported, never swallowed
        summary["status"] = "failed"
        summary["exit_code"] = 1
        summary["error_class"] = type(exc).__name__[:120]
    finally:
        finished = ensure_utc(now_fn()) or utcnow()
        locks.stop_keeper()
        held = locks.held
        lost = locks.lost
        released = locks.release_all(now=finished)
        summary["tick_lock_renewals"] = locks.renewals
        summary["tick_lock_lost"] = lost
        summary["locks_held"] = held
        summary["scopes_released"] = released
        # Owner-fenced: ``False`` here means ownership had already moved on and this tick correctly left
        # the later owner's row untouched.
        summary["lock_released"] = gate_key in released
        summary["finished_at"] = finished.isoformat()
        _finish_heartbeat(
            session_factory,
            heartbeat_id=summary["heartbeat_id"],
            summary=summary,
            status=summary["status"],
            error_class=summary["error_class"],
            now=finished,
        )
    return summary


def _finish_heartbeat(
    session_factory: Callable[[], Session],
    *,
    heartbeat_id: str,
    summary: dict[str, Any],
    status: str,
    error_class: str,
    now: datetime,
) -> None:
    with session_factory() as session:
        row = session.get(SchedulerHeartbeat, heartbeat_id)
        if row is None:  # pragma: no cover - defensive
            return
        row.status = status if status in (
            "succeeded",
            "failed",
            "skipped_locked",
            "running",
        ) else "failed"
        row.schedules_evaluated = int(summary.get("schedules_evaluated") or 0)
        row.due_windows = int(summary.get("due_windows") or 0)
        row.executions_claimed = int(summary.get("executions_claimed") or 0)
        row.executions_completed = int(summary.get("executions_completed") or 0)
        row.executions_failed = int(summary.get("executions_failed") or 0)
        row.executions_deferred = int(summary.get("executions_deferred") or 0)
        row.missed_windows = int(summary.get("missed_windows") or 0)
        row.stale_recovered = int(summary.get("stale_recovered") or 0)
        row.error_class = (error_class or "")[:120]
        row.finished_at = now
        started_at = ensure_utc(row.started_at) or now
        row.duration_ms = max(0, int((now - started_at).total_seconds() * 1000))
        session.commit()


def _run_tick_body(
    session_factory: Callable[[], Session],
    settings: Settings,
    *,
    summary: dict[str, Any],
    plans: list[_PlannedWindow],
    owner: str,
    organisation_id: str | None,
    started: datetime,
    now_fn: Callable[[], datetime],
    transport: EmailTransport | None,
    lease_seconds: int,
    locks: _ScopeLocks,
) -> None:
    """Claim and execute the planned windows of one scope, just in time, while holding its lock."""
    for plan in plans:
        now = ensure_utc(now_fn()) or started
        # Prove ownership *immediately before* claiming, not just "we took it once at the beginning":
        # the keeper exists for long cycles, this covers everything between them. If the renewal is
        # refused, another invocation owns this scope now and this one must not touch another window.
        locks.renew_all(now=now)
        if locks.any_lost():
            summary["scope_lost"] = True
            summary["error_class"] = summary["error_class"] or "scope_lock_lost"
            return
        # Just-in-time claim: the lease is stamped when this window is about to run, not when the batch
        # was planned. A window waiting behind earlier cycles holds no lease that could expire.

        with session_factory() as session:
            claimed = (
                _claim_retry(session, plan=plan, owner=owner, now=now, lease_seconds=lease_seconds)
                if plan.action == "retry"
                else _claim_new_execution(
                    session, plan=plan, owner=owner, now=now, lease_seconds=lease_seconds
                )
            )
        if claimed is None:
            # Another worker holds it, it was recovered first, or it already ran. Never a second row.
            summary["executions_deferred"] += 1
            continue
        summary["executions_claimed"] += 1

        with session_factory() as session:
            live = session.get(ScheduleExecution, claimed.execution_id)
            if live is None or live.lease_owner != owner:
                summary["executions_deferred"] += 1
                continue
            live.status = scheduling.STATUS_RUNNING
            live.lease_expires_at = now + timedelta(seconds=max(60, lease_seconds))
            live.updated_at = now
            session.commit()

        stop = threading.Event()
        lost: list[str] = []
        keeper = threading.Thread(
            target=_lease_keeper,
            kwargs={
                "session_factory": session_factory,
                "execution_id": claimed.execution_id,
                "owner": owner,
                "lease_seconds": lease_seconds,
                "interval_seconds": _lease_renewal_seconds(lease_seconds),
                "stop": stop,
                "lost": lost,
                "now_fn": now_fn,
            },
            name=f"lease-keeper-{claimed.execution_id[:8]}",
            daemon=True,
        )
        keeper.start()
        try:
            result = _execute_cycle(
                session_factory,
                settings,
                plan=claimed,
                owner=owner,
                transport=transport,
                now_fn=now_fn,
            )
        finally:
            stop.set()
            keeper.join(timeout=5.0)

        finished = ensure_utc(now_fn()) or utcnow()
        with session_factory() as session:
            row = _finalise_execution(
                session,
                execution_id=claimed.execution_id,
                owner=owner,
                result=result,
                now=finished,
                retry_base_seconds=claimed.retry_base_seconds,
                retry_max_seconds=claimed.retry_max_seconds,
                settings=settings,
            )
        executed = row is not None
        summary["executions"] = summary["executions"] + [
            {
                "execution_id": claimed.execution_id,
                "schedule_id": claimed.schedule_id,
                "schedule_key": claimed.schedule_key,
                "window_key": claimed.window_key,
                "status": row["status"] if executed else "unknown",
                "sla_status": row["sla_status"] if executed else "",
                "delivery_status": row["delivery_status"] if executed else "",
                "attempt_count": row["attempt_count"] if executed else claimed.attempt_count,
                "error_class": row["error_class"] if executed else "",
                "lease_renewals_lost": len(lost),
            }
        ]
        if executed and row["status"] == scheduling.STATUS_SUCCEEDED:
            summary["executions_completed"] += 1
        else:
            summary["executions_failed"] += 1
            if executed and row["error_class"]:
                summary["error_class"] = summary["error_class"] or row["error_class"]


def _scope_organisations(
    session_factory: Callable[[], Session], *, organisation_id: str | None
) -> list[str]:
    """Organisations this tick may work on, in a stable order.

    A tenant tick has exactly one scope. A global tick covers every organisation that either has an
    enabled schedule (so there is something to plan) or still has a live execution (so a crashed worker's
    lease can be recovered even if the schedule was disabled in the meantime). Each of those organisations
    is then worked only while holding its own lock key.
    """
    if organisation_id:
        return [organisation_id]
    with session_factory() as session:
        organisations = set(
            str(value)
            for value in session.scalars(
                select(OperationsSchedule.organisation_id)
                .where(OperationsSchedule.enabled.is_(True))
                .distinct()
            ).all()
        )
        organisations |= set(
            str(value)
            for value in session.scalars(
                select(ScheduleExecution.organisation_id)
                .where(ScheduleExecution.status.in_(tuple(scheduling.LIVE_STATUSES)))
                .distinct()
            ).all()
        )
    return sorted(organisations)


def _plan_windows(
    session_factory: Callable[[], Session],
    *,
    summary: dict[str, Any],
    organisation_id: str | None,
    started: datetime,
    now_fn: Callable[[], datetime],
    limit: int,
) -> list[_PlannedWindow]:
    """Decide which windows this tick would run. **Read-only**: no row, lease or counter is written.

    Bounding happens here (so ``--max-windows`` still limits a real tick) and the deciding queries are the
    same ownership checks the claim repeats under a conditional write.
    """
    plans: list[_PlannedWindow] = []
    with session_factory() as session:
        stmt = select(OperationsSchedule).where(OperationsSchedule.enabled.is_(True))
        if organisation_id:
            stmt = stmt.where(OperationsSchedule.organisation_id == organisation_id)
        schedules = session.scalars(
            stmt.order_by(
                OperationsSchedule.organisation_id.asc(), OperationsSchedule.created_at.asc()
            )
        ).all()
        summary["schedules_evaluated"] += len(schedules)

        for schedule in schedules:
            if len(plans) >= limit:
                summary["note"] = (
                    f"Bounded at {limit} windows for this tick; remaining due windows are handled by "
                    "the next tick."
                )
                break
            try:
                spec = spec_for(schedule)
            except scheduling.ScheduleSpecError as exc:
                summary["schedule_errors"].append(
                    {
                        "schedule_id": schedule.id,
                        "schedule_key": schedule.schedule_key,
                        "error_class": "invalid_schedule_definition",
                        "problems": exc.problems,
                    }
                )
                continue

            now = ensure_utc(now_fn()) or started
            missed = _missed_windows(session, schedule, spec, now)
            summary["missed_windows"] += len(missed)

            live = _live_execution(session, schedule.id, now)
            if live is not None:
                # Overlap prevention: one live execution per schedule. Recorded, not silent.
                summary["executions_deferred"] += 1
                continue

            # (a) A retry of an already-recorded failed window.
            due_retry = session.scalar(
                select(ScheduleExecution)
                .where(
                    ScheduleExecution.schedule_id == schedule.id,
                    ScheduleExecution.status.in_(tuple(scheduling.RETRYABLE_STATUSES)),
                    ScheduleExecution.attempt_count < ScheduleExecution.max_attempts,
                    or_(
                        ScheduleExecution.next_attempt_at.is_(None),
                        ScheduleExecution.next_attempt_at <= now,
                    ),
                )
                .order_by(ScheduleExecution.window_start_at.asc())
                .limit(1)
            )
            if due_retry is not None:
                summary["due_windows"] += 1
                plans.append(
                    _plan_from_schedule(
                        schedule,
                        action="retry",
                        trigger=due_retry.trigger or scheduling.TRIGGER_SCHEDULED,
                        window_key=str(due_retry.window_key),
                        window_start_at=due_retry.window_start_at,
                        scheduled_for=due_retry.scheduled_for,
                        execution_id=str(due_retry.id),
                    )
                )
                continue

            current = scheduling.latest_window(spec, now)
            lateness_ok = (
                current is not None
                and now <= current.start_at + timedelta(hours=max(0, int(schedule.max_catchup_hours)))
                and now >= current.start_at + timedelta(seconds=max(0, int(schedule.grace_seconds)))
            )
            already = None
            if current is not None:
                already = session.scalar(
                    select(ScheduleExecution).where(
                        ScheduleExecution.schedule_id == schedule.id,
                        ScheduleExecution.window_key == current.key,
                    )
                )
            if lateness_ok and already is None:
                summary["due_windows"] += 1
                plans.append(
                    _plan_from_schedule(
                        schedule,
                        action="scheduled",
                        trigger=scheduling.TRIGGER_SCHEDULED,
                        window_key=current.key,
                        window_start_at=current.start_at,
                        scheduled_for=current.scheduled_for,
                    )
                )
                continue

            # (c) Catch-up: at most one missed window per schedule per tick.
            if (
                missed
                and schedule.catch_up_policy == scheduling.CATCH_UP_RUN_ONCE
                and len(plans) < limit
            ):
                target = missed[0]
                summary["due_windows"] += 1
                plans.append(
                    _plan_from_schedule(
                        schedule,
                        action="catch_up",
                        trigger=scheduling.TRIGGER_CATCH_UP,
                        window_key=target.key,
                        window_start_at=target.start_at,
                        scheduled_for=target.scheduled_for,
                    )
                )
    return plans



__all__ = [
    "LEASE_RENEW_MAX_SECONDS",
    "LEASE_RENEW_MIN_SECONDS",
    "SCHEDULER_LOCK_PREFIX",
    "create_schedule",
    "get_schedule",
    "health",
    "list_events",
    "list_executions",
    "list_schedules",
    "operational_cycle_invocation",
    "provider_catalogue",
    "recover_execution",
    "require_view",
    "retry_execution",
    "run_tick",
    "scheduler_invocation",
    "spec_for",
    "stale_candidates",
    "update_schedule",
]
