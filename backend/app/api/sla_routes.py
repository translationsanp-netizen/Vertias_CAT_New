"""Phase 18 — business calendars, SLA evaluation history, escalation governance and worker health.

Authorisation lives in the service layer (``calendar_service`` / ``sla_service`` call
``app.security.permissions``), never here; this module is wiring, validation of the *shape* of a
request, and the translation between the friendly API payload (``"mon": ["09:00"-"17:00"]``) and the
canonical, hashed calendar definition (local minute integers).

Client accounts cannot reach any of this: the platform's client-portal boundary rejects every
``/api/v1/*`` path outside the handover surface for role ``client``, and each service call repeats
the refusal so the invariant does not depend on where the router is mounted.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.schemas import (
    BusinessCalendarAssignmentClearRequest,
    BusinessCalendarAssignmentRequest,
    BusinessCalendarCreateRequest,
    BusinessCalendarDefinitionPayload,
    BusinessCalendarDuplicateRequest,
    BusinessCalendarStateRequest,
    BusinessCalendarUpdateRequest,
    BusinessCalendarVersionCreateRequest,
    BusinessCalendarVersionUpdateRequest,
    EscalationAcknowledgementRequest,
    EscalationPolicyCreateRequest,
    EscalationPolicyStateRequest,
    EscalationPolicyVersionCreateRequest,
    EscalationResolutionRequest,
    SlaDeadlineRecalculationRequest,
)
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode
from app.security.auth import ActorContext
from app.services import calendar_service, sla_service
from app.services.calendar_service import DEFAULT_PAGE_SIZE, MAX_PAGE_SIZE

_WEEKDAY_ALIASES: dict[str, int] = {
    "mon": 0,
    "monday": 0,
    "tue": 1,
    "tues": 1,
    "tuesday": 1,
    "wed": 2,
    "wednesday": 2,
    "thu": 3,
    "thur": 3,
    "thurs": 3,
    "thursday": 3,
    "fri": 4,
    "friday": 4,
    "sat": 5,
    "saturday": 5,
    "sun": 6,
    "sunday": 6,
}


def _invalid(message: str, *, hint: str | None = None) -> CatDomainError:
    """One uniform diagnostic shape: every calendar refusal carries a ``problems`` list."""
    return CatDomainError(
        DiagnosticErrorCode.BUSINESS_CALENDAR_INVALID,
        message,
        http_status=422,
        recovery_hint=hint,
        diagnostics={"problems": [message], "problem_count": 1},
    )


def _minute_of_day(value: str, *, field: str) -> int:
    """``"09:30"`` → 570 local minutes. Malformed values are refused, never coerced."""
    raw = (value or "").strip()
    parts = raw.split(":")
    if len(parts) != 2 or not all(part.isdigit() for part in parts):
        raise _invalid(
            f"{field} must be HH:MM (24-hour), for example 09:00.",
            hint="Use 24-hour local time such as 09:00 or 17:30.",
        )
    hours, minutes = int(parts[0]), int(parts[1])
    if not (0 <= hours <= 24) or not (0 <= minutes <= 59):
        raise _invalid(f"{field} must be a valid 24-hour time between 00:00 and 24:00.")
    total = hours * 60 + minutes
    if total > 24 * 60:
        raise _invalid(f"{field} cannot exceed 24:00.")
    return total


def _intervals(intervals: Iterable[Any], *, field: str) -> list[list[int]]:
    parsed: list[list[int]] = []
    for interval in intervals:
        start = _minute_of_day(interval.start, field=f"{field} start")
        end = _minute_of_day(interval.end, field=f"{field} end")
        if end <= start:
            raise _invalid(
                f"{field} interval {interval.start}-{interval.end} does not end after it starts.",
                hint=(
                    "Overnight windows are not supported by validation; declare the evening part "
                    "on one weekday and the morning part on the next weekday."
                ),
            )
        parsed.append([start, end])
    return parsed


def _definition_payload(
    definition: BusinessCalendarDefinitionPayload | None,
) -> dict[str, Any] | None:
    """Translate the API payload into the canonical calendar definition the domain validates."""
    if definition is None:
        return None
    weekdays: dict[str, list[list[int]]] = {}
    for raw_key, day in definition.weekdays.items():
        key = (raw_key or "").strip().lower()
        weekday = _WEEKDAY_ALIASES.get(key)
        if weekday is None:
            raise _invalid(
                f"Unknown weekday key '{raw_key}'.",
                hint="Use mon, tue, wed, thu, fri, sat, sun (or 0-6).",
            )
        weekdays[str(weekday)] = _intervals(day.intervals, field=f"{key} working hours")
    holidays = list(definition.holidays)
    exceptions: dict[str, list[list[int]]] = {}
    for exception in definition.exceptions:
        windows = _intervals(exception.intervals, field=f"exception {exception.date}")
        if exception.is_working and windows:
            exceptions.setdefault(exception.date, []).extend(windows)
        else:
            # A closed day is a holiday in the canonical model: one representation, one validation
            # path, no second "closed exception" concept that could disagree with it.
            holidays.append(exception.date)
    return {
        "timezone": definition.timezone,
        "weekdays": weekdays,
        "holidays": holidays,
        "working_exceptions": exceptions,
    }


def _execute(session: Session, func: Callable[..., Any], **kwargs: Any) -> Any:
    try:
        return func(session, **kwargs)
    except CatDomainError:
        session.rollback()
        raise
    except Exception:
        session.rollback()
        raise


def build_sla_router(
    *,
    get_db: Callable[..., Any],
    get_actor: Callable[..., ActorContext],
) -> APIRouter:
    router = APIRouter()
    DB_DEPENDENCY = Depends(get_db)
    ACTOR_DEPENDENCY = Depends(get_actor)

    # ── Business calendars ───────────────────────────────────────────────────

    @router.get("/api/v1/sla/calendars")
    def list_business_calendars(
        include_archived: bool = Query(default=False),
        page: int = Query(default=1, ge=1),
        page_size: int = Query(default=DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            calendar_service.list_calendars,
            actor=actor,
            include_archived=include_archived,
            page=page,
            page_size=page_size,
        )

    @router.get("/api/v1/sla/calendars/reference")
    def read_reference_calendar(
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            lambda _session, **_: {
                "reference_calendar": calendar_service.reference_calendar_payload(),
                "note": (
                    "A Monday-Friday 09:00-17:00 UTC calendar offered as a starting point. It is "
                    "never applied implicitly: send it as a definition, or pass "
                    "use_reference_calendar when creating a calendar."
                ),
            },
            actor=actor,
        )

    @router.post("/api/v1/sla/calendars", status_code=201)
    def create_business_calendar(
        payload: BusinessCalendarCreateRequest,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            calendar_service.create_calendar,
            actor=actor,
            calendar_key=payload.calendar_key,
            name=payload.name,
            description=payload.description,
            definition=_definition_payload(payload.definition),
            publish=payload.publish,
            make_default=payload.make_default,
            use_reference_calendar=payload.use_reference_calendar,
        )

    @router.get("/api/v1/sla/calendars/{calendar_id}")
    def read_business_calendar(
        calendar_id: str,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session, calendar_service.get_calendar, actor=actor, calendar_id=calendar_id
        )

    @router.patch("/api/v1/sla/calendars/{calendar_id}")
    def update_business_calendar(
        calendar_id: str,
        payload: BusinessCalendarUpdateRequest,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            calendar_service.update_calendar,
            actor=actor,
            calendar_id=calendar_id,
            name=payload.name,
            description=payload.description,
            expected_revision=payload.expected_revision,
        )

    @router.post("/api/v1/sla/calendars/{calendar_id}/versions", status_code=201)
    def create_business_calendar_version(
        calendar_id: str,
        payload: BusinessCalendarVersionCreateRequest,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            calendar_service.create_version,
            actor=actor,
            calendar_id=calendar_id,
            definition=_definition_payload(payload.definition),
            change_note=payload.change_note,
            publish=payload.publish,
        )

    @router.get("/api/v1/sla/calendars/{calendar_id}/versions/{version_id}")
    def read_business_calendar_version(
        calendar_id: str,
        version_id: str,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(session, calendar_service.get_version, actor=actor, version_id=version_id)

    @router.patch("/api/v1/sla/calendars/{calendar_id}/versions/{version_id}")
    def update_business_calendar_version(
        calendar_id: str,
        version_id: str,
        payload: BusinessCalendarVersionUpdateRequest,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            calendar_service.update_version,
            actor=actor,
            version_id=version_id,
            definition=_definition_payload(payload.definition),
            change_note=payload.change_note,
        )

    @router.post("/api/v1/sla/calendars/{calendar_id}/versions/{version_id}/publish")
    def publish_business_calendar_version(
        calendar_id: str,
        version_id: str,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(session, calendar_service.publish_version, actor=actor, version_id=version_id)

    @router.post("/api/v1/sla/calendars/{calendar_id}/duplicate", status_code=201)
    def duplicate_business_calendar(
        calendar_id: str,
        payload: BusinessCalendarDuplicateRequest,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            calendar_service.duplicate_calendar,
            actor=actor,
            calendar_id=calendar_id,
            calendar_key=payload.calendar_key,
            name=payload.name,
        )

    @router.post("/api/v1/sla/calendars/{calendar_id}/state")
    def set_business_calendar_state(
        calendar_id: str,
        payload: BusinessCalendarStateRequest,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            calendar_service.set_calendar_state,
            actor=actor,
            calendar_id=calendar_id,
            state=payload.state,
            reason=payload.reason,
        )

    @router.post("/api/v1/sla/calendars/{calendar_id}/default")
    def set_default_business_calendar(
        calendar_id: str,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session, calendar_service.set_default_calendar, actor=actor, calendar_id=calendar_id
        )

    @router.post("/api/v1/sla/calendars/{calendar_id}/assignments")
    def assign_business_calendar(
        calendar_id: str,
        payload: BusinessCalendarAssignmentRequest,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            calendar_service.assign_calendar,
            actor=actor,
            calendar_id=calendar_id,
            template_id=payload.template_id,
            calendar_version_id=payload.calendar_version_id,
            reason=payload.reason,
        )

    @router.post("/api/v1/sla/calendars/{calendar_id}/assignments/clear")
    def clear_business_calendar_assignment(
        calendar_id: str,
        payload: BusinessCalendarAssignmentClearRequest,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            calendar_service.clear_assignment,
            actor=actor,
            template_id=payload.template_id,
            reason=payload.reason,
        )

    # ── Escalation policies ──────────────────────────────────────────────────

    @router.get("/api/v1/sla/escalation-policies")
    def list_escalation_policies(
        include_archived: bool = Query(default=False),
        page: int = Query(default=1, ge=1),
        page_size: int = Query(default=DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            sla_service.list_escalation_policies,
            actor=actor,
            include_archived=include_archived,
            page=page,
            page_size=page_size,
        )

    @router.post("/api/v1/sla/escalation-policies", status_code=201)
    def create_escalation_policy(
        payload: EscalationPolicyCreateRequest,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            sla_service.create_escalation_policy,
            actor=actor,
            policy_key=payload.policy_key,
            name=payload.name,
            description=payload.description,
            definition=(
                payload.definition.model_dump() if payload.definition is not None else None
            ),
            publish=payload.publish,
            make_default=payload.make_default,
            use_reference_policy=payload.use_reference_policy,
        )

    @router.get("/api/v1/sla/escalation-policies/{policy_id}")
    def read_escalation_policy(
        policy_id: str,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session, sla_service.get_escalation_policy, actor=actor, policy_id=policy_id
        )

    @router.post("/api/v1/sla/escalation-policies/{policy_id}/versions", status_code=201)
    def create_escalation_policy_version(
        policy_id: str,
        payload: EscalationPolicyVersionCreateRequest,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            sla_service.create_escalation_version,
            actor=actor,
            policy_id=policy_id,
            definition=(
                payload.definition.model_dump() if payload.definition is not None else None
            ),
            change_note=payload.change_note,
            publish=payload.publish,
        )

    @router.post("/api/v1/sla/escalation-policies/{policy_id}/versions/{version_id}/publish")
    def publish_escalation_policy_version(
        policy_id: str,
        version_id: str,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session, sla_service.publish_escalation_version, actor=actor, version_id=version_id
        )

    @router.post("/api/v1/sla/escalation-policies/{policy_id}/state")
    def set_escalation_policy_state(
        policy_id: str,
        payload: EscalationPolicyStateRequest,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            sla_service.set_policy_state,
            actor=actor,
            policy_id=policy_id,
            state=payload.state,
            reason=payload.reason,
        )

    @router.post("/api/v1/sla/escalation-policies/{policy_id}/default")
    def set_default_escalation_policy(
        policy_id: str,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session, sla_service.set_default_policy, actor=actor, policy_id=policy_id
        )

    # ── Escalations ──────────────────────────────────────────────────────────

    @router.get("/api/v1/sla/escalations")
    def list_sla_escalations(
        state: str | None = Query(default=None, max_length=24),
        severity: str | None = Query(default=None, max_length=16),
        project_id: str | None = Query(default=None, max_length=64),
        instance_id: str | None = Query(default=None, max_length=64),
        unacknowledged_only: bool = Query(default=False),
        page: int = Query(default=1, ge=1),
        page_size: int = Query(default=DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            sla_service.list_escalations,
            actor=actor,
            state=state,
            severity=severity,
            project_id=project_id,
            instance_id=instance_id,
            unacknowledged_only=unacknowledged_only,
            page=page,
            page_size=page_size,
        )

    @router.post("/api/v1/sla/escalations/{escalation_id}/acknowledge")
    def acknowledge_sla_escalation(
        escalation_id: str,
        payload: EscalationAcknowledgementRequest,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            sla_service.acknowledge_escalation,
            actor=actor,
            escalation_id=escalation_id,
            note=payload.note,
        )

    @router.post("/api/v1/sla/escalations/{escalation_id}/resolve")
    def resolve_sla_escalation(
        escalation_id: str,
        payload: EscalationResolutionRequest,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            sla_service.resolve_escalation,
            actor=actor,
            escalation_id=escalation_id,
            note=payload.note,
        )

    # ── Evaluation history and authorised recalculation ──────────────────────

    @router.get("/api/v1/sla/evaluations")
    def list_sla_evaluations(
        instance_id: str | None = Query(default=None, max_length=64),
        project_id: str | None = Query(default=None, max_length=64),
        page: int = Query(default=1, ge=1),
        page_size: int = Query(default=DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            sla_service.evaluation_history,
            actor=actor,
            instance_id=instance_id,
            project_id=project_id,
            page=page,
            page_size=page_size,
        )

    @router.post("/api/v1/sla/stage-executions/{execution_id}/recalculate")
    def recalculate_sla_deadline(
        execution_id: str,
        payload: SlaDeadlineRecalculationRequest,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            sla_service.recalculate_deadline,
            actor=actor,
            execution_id=execution_id,
            reason=payload.reason,
            calendar_version_id=payload.calendar_version_id,
        )

    # ── Worker health (explicitly honest about what the platform does not run) ─

    @router.get("/api/v1/sla/worker/health")
    def read_sla_worker_health(
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(session, sla_service.worker_health, actor=actor)

    @router.get("/api/v1/sla/worker/runs")
    def list_sla_worker_runs(
        page: int = Query(default=1, ge=1),
        page_size: int = Query(default=20, ge=1, le=100),
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session, sla_service.recent_runs, actor=actor, page=page, page_size=page_size
        )

    return router


__all__ = ["build_sla_router"]
