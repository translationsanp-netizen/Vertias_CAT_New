"""Phase 18 — SLA evaluation, escalation governance and worker health.

One engine, three entry points:

* :func:`evaluate_execution` — used by the instance view, ``my-tasks`` and the dashboard.
* :func:`evaluate_and_escalate` — used by the run-once worker.
* :func:`recalculate_deadline` — the only authorised way to change an existing deadline.

The engine never writes workflow state. It reads a stage attempt, computes an explainable SLA
snapshot, and (when escalated) writes exactly three things inside one transaction: an escalation
event, a notification per eligible recipient, and an audit event.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import (
    BusinessCalendar,
    BusinessCalendarVersion,
    EscalationPolicy,
    EscalationPolicyVersion,
    Project,
    SlaEscalationEvent,
    SlaEvaluationLease,
    SlaEvaluationRun,
    User,
    WorkflowInstance,
    WorkflowStageExecution,
    WorkflowTemplateVersion,
    ensure_utc,
    utcnow,
)
from app.domain.business_time import (
    SLA_MODE_BUSINESS_HOURS,
    SLA_MODE_WALL_CLOCK,
    CalendarDefinition,
    CalendarDefinitionError,
    SlaInputs,
    add_business_minutes,
    business_seconds_between,
    calendar_sha256,
    evaluate_sla,
)
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode
from app.domain.escalation_policy import (
    RECIPIENT_ASSIGNEE,
    RECIPIENT_ORG_ADMINS,
    RECIPIENT_PROJECT_MANAGER,
    RECIPIENT_ROLES,
    RECIPIENT_USERS,
    SEVERITY_RANK,
    TRIGGER_OVERDUE,
    TRIGGER_OVERDUE_EXTENSION,
    TRIGGER_WARNING,
    EscalationPolicyDefinition,
    EscalationPolicyError,
    EscalationRule,
)
from app.domain.workflow_definition import (
    SLA_OVERDUE,
    SLA_WARNING,
    StageDefinition,
    WorkflowDefinitionError,
    stages_from_payload,
)
from app.security.auth import ActorContext
from app.security.permissions import emit_org_notification, is_org_manager
from app.services import calendar_service
from app.services.audit_service import record_audit_event

DEFAULT_PAGE_SIZE = 25
MAX_PAGE_SIZE = 200
MAX_ESCALATION_RECIPIENTS = 25


def _now() -> datetime:
    return utcnow()


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    return ensure_utc(value).isoformat()


def _pagination(page: int, page_size: int) -> tuple[int, int]:
    page = max(1, int(page or 1))
    page_size = max(1, min(int(page_size or DEFAULT_PAGE_SIZE), MAX_PAGE_SIZE))
    return page, page_size


def _require_manager(actor: ActorContext, action: str) -> None:
    if actor.role == "client":
        raise CatDomainError(
            DiagnosticErrorCode.AUTHORIZATION_DENIED,
            "Client accounts cannot access internal SLA governance.",
            http_status=403,
        )
    if not is_org_manager(actor):
        raise CatDomainError(
            DiagnosticErrorCode.AUTHORIZATION_DENIED,
            f"Role '{actor.role}' may not {action}.",
            http_status=403,
            diagnostics={"role": actor.role},
        )


# ══════════════════════════════════════════════════════════════════════════════
# Calendar resolution and snapshotting
# ══════════════════════════════════════════════════════════════════════════════


#: Workflow instance status that opens a pause interval. Blocked time is *not* excluded: Phase 17
#: counts it toward the SLA, and blocking a paused run finalises its pause credit first.
INSTANCE_STATUS_PAUSED = "paused"


def load_calendar_definition(version: BusinessCalendarVersion | None) -> CalendarDefinition | None:
    if version is None:
        return None
    try:
        return CalendarDefinition.from_payload(version.definition_json or {})
    except CalendarDefinitionError:
        # A corrupt pinned version must degrade visibly (``degraded_reason``) rather than crash an
        # entire dashboard or worker run.
        return None


def resolve_calendar_for_template(
    session: Session, *, organisation_id: str, template_id: str
) -> tuple[BusinessCalendar | None, BusinessCalendarVersion | None]:
    """Template assignment wins; otherwise the organisation default; otherwise no calendar at all."""
    binding = calendar_service.template_assignment(
        session, organisation_id=organisation_id, template_id=template_id
    )
    if binding is not None:
        version = session.get(BusinessCalendarVersion, binding.calendar_version_id)
        if version is not None and version.status in {"published", "archived"}:
            calendar = session.get(BusinessCalendar, binding.calendar_id)
            if calendar is not None and calendar.state == "active":
                return calendar, version
    default = calendar_service.org_default_calendar(session, organisation_id=organisation_id)
    if default is not None and default.current_published_version_id:
        version = session.get(BusinessCalendarVersion, default.current_published_version_id)
        if version is not None and version.status == "published":
            return default, version
    return None, None


def stage_sla_snapshot(
    session: Session,
    *,
    organisation_id: str,
    template_id: str,
    entered_at: datetime,
    target_minutes: int | None,
    warning_pct: int,
) -> dict[str, Any]:
    """The SLA inputs frozen onto a stage attempt at entry.

    A stage with no target, or an organisation with no published calendar, gets ``wall_clock`` — the
    exact Phase 17 behaviour. Nothing is ever switched to business hours implicitly.
    """
    snapshot: dict[str, Any] = {
        "sla_mode": SLA_MODE_WALL_CLOCK,
        "sla_calendar_id": None,
        "sla_calendar_version_id": None,
        "sla_calendar_sha256": None,
        "sla_timezone": None,
        "due_at": None,
        "sla_warning_at": None,
    }
    if target_minutes is None:
        return snapshot
    calendar, version = resolve_calendar_for_template(
        session, organisation_id=organisation_id, template_id=template_id
    )
    if calendar is None or version is None:
        snapshot["due_at"] = entered_at + timedelta(minutes=target_minutes)
        snapshot["sla_warning_at"] = entered_at + timedelta(
            minutes=target_minutes * (warning_pct / 100.0)
        )
        return snapshot
    definition = load_calendar_definition(version)
    if definition is None:
        snapshot["due_at"] = entered_at + timedelta(minutes=target_minutes)
        return snapshot
    due = add_business_minutes(definition, entered_at, target_minutes)
    warning_at = add_business_minutes(definition, entered_at, target_minutes * (warning_pct / 100.0))
    snapshot.update(
        {
            "sla_mode": SLA_MODE_BUSINESS_HOURS,
            "sla_calendar_id": calendar.id,
            "sla_calendar_version_id": version.id,
            "sla_calendar_sha256": version.definition_sha256 or calendar_sha256(definition),
            "sla_timezone": definition.timezone,
            # If the horizon is exhausted (a calendar with no reachable working time), fall back to
            # the wall-clock deadline rather than storing a null the UI cannot explain.
            "due_at": due or (entered_at + timedelta(minutes=target_minutes)),
            "sla_warning_at": warning_at,
        }
    )
    return snapshot


def stage_definition_for_version(
    version: WorkflowTemplateVersion | None, stage_key: str
) -> StageDefinition | None:
    """The retained definition of one stage in a pinned template version (read-only lookup)."""
    if version is None:
        return None
    try:
        stages = stages_from_payload(version.definition_json or [])
    except WorkflowDefinitionError:
        return None
    for stage in stages:
        if stage.stage_key == stage_key:
            return stage
    return None


def _pinned_calendar(
    session: Session, execution: WorkflowStageExecution
) -> tuple[CalendarDefinition | None, BusinessCalendarVersion | None]:
    if not execution.sla_calendar_version_id:
        return None, None
    version = session.get(BusinessCalendarVersion, execution.sla_calendar_version_id)
    return load_calendar_definition(version), version


# ══════════════════════════════════════════════════════════════════════════════
# Evaluation
# ══════════════════════════════════════════════════════════════════════════════


def _instance_pause_state(
    session: Session, execution: WorkflowStageExecution, instance: WorkflowInstance | None
) -> tuple[datetime | None, str]:
    """The *open* pause interval of the owning instance, if it is paused right now.

    Only an instance in ``paused`` status contributes an open interval. ``blocked`` deliberately does
    not: Phase 17 counts blocked time toward the SLA, and a paused workflow that is blocked finalises
    its pause credit at the moment of the block (see :func:`finalize_open_pause`).
    """
    row = instance
    if row is None and execution.instance_id:
        row = session.get(WorkflowInstance, execution.instance_id)
    if row is None or row.status != INSTANCE_STATUS_PAUSED:
        return None, ""
    started = ensure_utc(row.paused_at)
    if started is None:
        return None, ""
    return started, row.status


def evaluate_execution(
    session: Session,
    *,
    execution: WorkflowStageExecution,
    stage_target_minutes: int | None,
    stage_warning_pct: int,
    now: datetime | None = None,
    instance: WorkflowInstance | None = None,
) -> dict[str, Any]:
    """Explainable SLA evaluation for one stage attempt (business or wall clock).

    ``instance`` supplies the *live* pause state. A paused workflow's current pause interval is
    credited up to ``now``, so a dashboard read, an instance view, a task list entry or a worker run
    taken during a pause never counts paused time as consumed SLA budget.
    """
    now = ensure_utc(now or _now())
    target = execution.sla_target_minutes if execution.sla_target_minutes is not None else (
        stage_target_minutes
    )
    warning_pct = (
        execution.sla_warning_pct
        if execution.sla_target_minutes is not None
        else stage_warning_pct
    )
    mode = execution.sla_mode or SLA_MODE_WALL_CLOCK
    calendar, version = _pinned_calendar(session, execution)
    pause_started_at, _status = _instance_pause_state(session, execution, instance)
    inputs = SlaInputs(
        entered_at=ensure_utc(execution.entered_at),
        completed_at=ensure_utc(execution.completed_at),
        target_minutes=target,
        warning_pct=int(warning_pct or 75),
        paused_seconds=int(execution.paused_seconds or 0),
        now=now,
        mode=mode,
        due_at=ensure_utc(execution.due_at),
        calendar=calendar,
        calendar_id=execution.sla_calendar_id,
        calendar_version_id=execution.sla_calendar_version_id,
        calendar_sha256=execution.sla_calendar_sha256,
        paused_business_seconds=int(execution.sla_paused_business_seconds or 0),
        pause_started_at=pause_started_at,
    )
    payload = evaluate_sla(inputs)
    payload["timezone"] = execution.sla_timezone or (
        calendar.timezone if calendar is not None else None
    )
    payload["calendar_version_number"] = version.version_number if version is not None else None
    payload["is_business_hours"] = payload["mode"] == SLA_MODE_BUSINESS_HOURS
    payload["sla_paused_business_seconds"] = int(execution.sla_paused_business_seconds or 0)
    return payload


def pause_business_credit(
    session: Session,
    *,
    execution: WorkflowStageExecution,
    started_at: datetime | None,
    ended_at: datetime | None,
) -> int:
    """Working seconds inside one closed pause interval, using the *pinned* calendar version.

    Returns ``0`` for a wall-clock attempt (its Phase 17 ``paused_seconds`` remains the only credit),
    for a stage with no pinned calendar, or for an interval that lies entirely outside working hours.
    The result is never written by this function; callers accumulate it once per closed pause.
    """
    if execution.sla_mode != SLA_MODE_BUSINESS_HOURS:
        return 0
    started = ensure_utc(started_at)
    ended = ensure_utc(ended_at)
    if started is None or ended is None or ended <= started:
        return 0
    calendar, _version = _pinned_calendar(session, execution)
    if calendar is None:
        # The pinned version could not be read. Do not invent a credit: the evaluation reports the
        # degradation instead and falls back to wall-clock pause accounting.
        return 0
    return round(business_seconds_between(calendar, started, ended))


def accumulate_pause_credit(
    session: Session,
    *,
    execution: WorkflowStageExecution | None,
    started_at: datetime | None,
    ended_at: datetime | None,
) -> int:
    """Persist one closed pause interval's business credit exactly once, on the attempt.

    Called at resume, and at block/cancel while paused, *in the same transaction* that clears
    ``instance.paused_at``. Because clearing ``paused_at`` is what makes a second call impossible, the
    credit cannot be double-counted; multiple pause/resume cycles simply accumulate.
    """
    if execution is None:
        return 0
    credited = pause_business_credit(
        session, execution=execution, started_at=started_at, ended_at=ended_at
    )
    if credited <= 0:
        return 0
    execution.sla_paused_business_seconds = int(
        execution.sla_paused_business_seconds or 0
    ) + int(credited)
    return credited


# ══════════════════════════════════════════════════════════════════════════════
# Escalation policy authoring
# ══════════════════════════════════════════════════════════════════════════════


def _policy_or_404(session: Session, policy_id: str, actor: ActorContext) -> EscalationPolicy:
    policy = session.get(EscalationPolicy, policy_id)
    if policy is None or policy.organisation_id != actor.organisation_id:
        raise CatDomainError(
            DiagnosticErrorCode.RESOURCE_NOT_FOUND,
            f"Escalation policy '{policy_id}' was not found.",
            http_status=404,
        )
    return policy


def _policy_version_or_404(
    session: Session, version_id: str, actor: ActorContext
) -> EscalationPolicyVersion:
    version = session.get(EscalationPolicyVersion, version_id)
    if version is None or version.organisation_id != actor.organisation_id:
        raise CatDomainError(
            DiagnosticErrorCode.RESOURCE_NOT_FOUND,
            f"Escalation policy version '{version_id}' was not found.",
            http_status=404,
        )
    return version


def _policy_definition(version: EscalationPolicyVersion) -> EscalationPolicyDefinition:
    try:
        return EscalationPolicyDefinition.from_payload(version.definition_json or {})
    except EscalationPolicyError as exc:
        raise CatDomainError(
            DiagnosticErrorCode.ESCALATION_POLICY_INVALID,
            "The stored escalation policy could not be read.",
            http_status=500,
            diagnostics=exc.to_dict(),
        ) from exc


def _parse_policy(payload: dict[str, Any] | None) -> EscalationPolicyDefinition:
    try:
        return EscalationPolicyDefinition.from_payload(payload or {})
    except EscalationPolicyError as exc:
        raise CatDomainError(
            DiagnosticErrorCode.ESCALATION_POLICY_INVALID,
            "The escalation policy is not valid.",
            http_status=422,
            recovery_hint="Fix every listed problem, then save or publish again.",
            diagnostics=exc.to_dict(),
        ) from exc


def _policy_version_payload(
    version: EscalationPolicyVersion, *, include_definition: bool = True
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "id": version.id,
        "policy_id": version.policy_id,
        "version_number": version.version_number,
        "status": version.status,
        "definition_sha256": version.definition_sha256,
        "change_note": version.change_note,
        "validation_problems": list(version.validation_problems_json or []),
        "published_at": _iso(version.published_at),
        "published_by_id": version.published_by_id,
        "created_at": _iso(version.created_at),
        "updated_at": _iso(version.updated_at),
    }
    if include_definition:
        definition = _policy_definition(version)
        payload["definition"] = {
            "rules": [rule.to_dict() for rule in definition.rules],
            "notes": definition.notes,
        }
    return payload


def _policy_payload(
    session: Session, policy: EscalationPolicy, *, include_versions: bool = False
) -> dict[str, Any]:
    published = (
        session.get(EscalationPolicyVersion, policy.current_published_version_id)
        if policy.current_published_version_id
        else None
    )
    draft = session.scalar(
        select(EscalationPolicyVersion)
        .where(
            EscalationPolicyVersion.policy_id == policy.id,
            EscalationPolicyVersion.status == "draft",
        )
        .order_by(EscalationPolicyVersion.version_number.desc())
        .limit(1)
    )
    payload: dict[str, Any] = {
        "id": policy.id,
        "policy_key": policy.policy_key,
        "name": policy.name,
        "description": policy.description,
        "state": policy.state,
        "is_org_default": bool(policy.is_org_default),
        "revision": int(policy.revision),
        "current_published_version_id": policy.current_published_version_id,
        "published_version_number": published.version_number if published else None,
        "draft_version_id": draft.id if draft else None,
        "has_unpublished_changes": draft is not None,
        "created_at": _iso(policy.created_at),
        "updated_at": _iso(policy.updated_at),
    }
    if published is not None:
        payload["rule_count"] = len(_policy_definition(published).rules)
    if include_versions:
        payload["versions"] = [
            _policy_version_payload(version, include_definition=False)
            for version in session.scalars(
                select(EscalationPolicyVersion)
                .where(EscalationPolicyVersion.policy_id == policy.id)
                .order_by(EscalationPolicyVersion.version_number.desc())
                .limit(50)
            ).all()
        ]
    return payload


def list_escalation_policies(
    session: Session,
    *,
    actor: ActorContext,
    include_archived: bool = False,
    page: int = 1,
    page_size: int = DEFAULT_PAGE_SIZE,
) -> dict[str, Any]:
    _require_manager(actor, "list escalation policies")
    page, page_size = _pagination(page, page_size)
    stmt = select(EscalationPolicy).where(
        EscalationPolicy.organisation_id == actor.organisation_id
    )
    if not include_archived:
        stmt = stmt.where(EscalationPolicy.state == "active")
    total = int(session.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    rows = session.scalars(
        stmt.order_by(EscalationPolicy.is_org_default.desc(), EscalationPolicy.name.asc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return {
        "items": [_policy_payload(session, row) for row in rows],
        "pagination": {
            "page": page,
            "page_size": page_size,
            "total": total,
            "total_pages": (total + page_size - 1) // page_size if page_size else 0,
        },
    }


def create_escalation_policy(
    session: Session,
    *,
    actor: ActorContext,
    policy_key: str,
    name: str,
    description: str = "",
    definition: dict[str, Any] | None = None,
    publish: bool = False,
    make_default: bool = False,
    use_reference_policy: bool = False,
) -> dict[str, Any]:
    _require_manager(actor, "create escalation policies")
    key = (policy_key or "").strip()[:64]
    if not key or not key[0].isalpha() or not key.replace("-", "").replace("_", "").isalnum():
        raise CatDomainError(
            DiagnosticErrorCode.ESCALATION_POLICY_INVALID,
            "policy_key must start with a letter and contain only letters, digits, '-' or '_'.",
            http_status=422,
        )
    if session.scalar(
        select(EscalationPolicy.id).where(
            EscalationPolicy.organisation_id == actor.organisation_id,
            EscalationPolicy.policy_key == key,
        )
    ):
        raise CatDomainError(
            DiagnosticErrorCode.ESCALATION_POLICY_INVALID,
            f"A policy with key '{key}' already exists.",
            http_status=409,
        )
    if definition is None:
        if not use_reference_policy:
            raise CatDomainError(
                DiagnosticErrorCode.ESCALATION_POLICY_INVALID,
                "Provide escalation rules, or request the reference policy explicitly.",
                http_status=422,
                recovery_hint="Send `definition.rules`, or set `use_reference_policy` to true.",
            )
        from app.domain.escalation_policy import default_policy_definition

        definition = default_policy_definition().to_dict()
    parsed = _parse_policy(definition)
    now = _now()
    _validate_policy_users(session, actor=actor, definition=parsed)
    policy = EscalationPolicy(
        organisation_id=actor.organisation_id,
        policy_key=key,
        name=(name or "").strip()[:120] or key,
        description=(description or "").strip()[:4000],
        state="active",
        is_org_default=False,
        revision=1,
        created_by_id=actor.user_id,
        created_at=now,
        updated_at=now,
    )
    session.add(policy)
    session.flush()
    version = EscalationPolicyVersion(
        organisation_id=actor.organisation_id,
        policy_id=policy.id,
        version_number=1,
        status="draft",
        definition_json={"rules": [rule.to_dict() for rule in parsed.rules], "notes": parsed.notes},
        definition_sha256=parsed.sha256(),
        change_note="Initial version.",
        validation_problems_json=[],
        created_by_id=actor.user_id,
        created_at=now,
        updated_at=now,
    )
    session.add(version)
    session.flush()
    if publish:
        _publish_policy_in_session(session, actor=actor, policy=policy, version=version, now=now)
    if make_default:
        _set_default_policy_in_session(session, actor=actor, policy=policy, now=now)
    record_audit_event(
        session,
        organisation_id=actor.organisation_id,
        project_id=None,
        actor_id=actor.user_id,
        action="sla.escalation_policy_created",
        entity_type="escalation_policy",
        entity_id=policy.id,
        summary=f"Escalation policy '{policy.name}' ({policy.policy_key}) created.",
        metadata={"rule_count": len(parsed.rules), "published": bool(publish)},
    )
    session.commit()
    return {
        "policy": _policy_payload(session, policy, include_versions=True),
        "version": _policy_version_payload(version),
    }


def get_escalation_policy(
    session: Session, *, actor: ActorContext, policy_id: str
) -> dict[str, Any]:
    _require_manager(actor, "read escalation policies")
    return _policy_payload(session, _policy_or_404(session, policy_id, actor), include_versions=True)


def create_escalation_version(
    session: Session,
    *,
    actor: ActorContext,
    policy_id: str,
    definition: dict[str, Any] | None = None,
    change_note: str = "",
    publish: bool = False,
) -> dict[str, Any]:
    _require_manager(actor, "version escalation policies")
    policy = _policy_or_404(session, policy_id, actor)
    if policy.state == "archived":
        raise CatDomainError(
            DiagnosticErrorCode.ESCALATION_POLICY_INVALID,
            "An archived policy cannot receive new versions; restore it first.",
            http_status=409,
        )
    if definition is None:
        published = (
            session.get(EscalationPolicyVersion, policy.current_published_version_id)
            if policy.current_published_version_id
            else None
        )
        if published is None:
            raise CatDomainError(
                DiagnosticErrorCode.ESCALATION_POLICY_NOT_PUBLISHED,
                "This policy has no published version to copy; supply full rules.",
                http_status=422,
            )
        definition = published.definition_json or {}
    parsed = _parse_policy(definition)
    _validate_policy_users(session, actor=actor, definition=parsed)
    now = _now()
    for draft in session.scalars(
        select(EscalationPolicyVersion).where(
            EscalationPolicyVersion.policy_id == policy.id,
            EscalationPolicyVersion.status == "draft",
        )
    ).all():
        session.delete(draft)
    session.flush()
    next_number = (
        int(
            session.scalar(
                select(func.max(EscalationPolicyVersion.version_number)).where(
                    EscalationPolicyVersion.policy_id == policy.id
                )
            )
            or 0
        )
        + 1
    )
    version = EscalationPolicyVersion(
        organisation_id=actor.organisation_id,
        policy_id=policy.id,
        version_number=next_number,
        status="draft",
        definition_json={"rules": [rule.to_dict() for rule in parsed.rules], "notes": parsed.notes},
        definition_sha256=parsed.sha256(),
        change_note=(change_note or "").strip()[:2000],
        validation_problems_json=[],
        created_by_id=actor.user_id,
        created_at=now,
        updated_at=now,
    )
    session.add(version)
    session.flush()
    policy.revision = int(policy.revision) + 1
    policy.updated_at = now
    if publish:
        _publish_policy_in_session(session, actor=actor, policy=policy, version=version, now=now)
    record_audit_event(
        session,
        organisation_id=actor.organisation_id,
        project_id=None,
        actor_id=actor.user_id,
        action="sla.escalation_version_created",
        entity_type="escalation_policy_version",
        entity_id=version.id,
        summary=(
            f"Escalation policy '{policy.name}' version {version.version_number} created"
            f"{' and published' if publish else ''}."
        ),
        metadata={"version_number": version.version_number, "published": bool(publish)},
    )
    session.commit()
    return _policy_version_payload(version)


def publish_escalation_version(
    session: Session, *, actor: ActorContext, version_id: str
) -> dict[str, Any]:
    _require_manager(actor, "publish escalation policies")
    version = _policy_version_or_404(session, version_id, actor)
    if version.status != "draft":
        raise CatDomainError(
            DiagnosticErrorCode.ESCALATION_POLICY_VERSION_IMMUTABLE,
            f"Version {version.version_number} is {version.status} and cannot be re-published.",
            http_status=409,
        )
    policy = _policy_or_404(session, version.policy_id, actor)
    _publish_policy_in_session(session, actor=actor, policy=policy, version=version, now=_now())
    session.commit()
    return _policy_version_payload(version)


def _publish_policy_in_session(
    session: Session,
    *,
    actor: ActorContext,
    policy: EscalationPolicy,
    version: EscalationPolicyVersion,
    now: datetime,
) -> None:
    definition = _policy_definition(version)
    _validate_policy_users(session, actor=actor, definition=definition)
    previous = policy.current_published_version_id
    if previous and previous != version.id:
        previous_row = session.get(EscalationPolicyVersion, previous)
        if previous_row is not None and previous_row.status == "published":
            previous_row.status = "archived"
            previous_row.updated_at = now
    version.status = "published"
    version.published_at = now
    version.published_by_id = actor.user_id
    version.updated_at = now
    version.validation_problems_json = []
    policy.current_published_version_id = version.id
    policy.revision = int(policy.revision) + 1
    policy.updated_at = now
    record_audit_event(
        session,
        organisation_id=actor.organisation_id,
        project_id=None,
        actor_id=actor.user_id,
        action="sla.escalation_version_published",
        entity_type="escalation_policy_version",
        entity_id=version.id,
        summary=(
            f"Escalation policy '{policy.name}' version {version.version_number} published with "
            f"{len(definition.rules)} rule(s)."
        ),
        metadata={
            "definition_sha256": version.definition_sha256,
            "previous_published_version_id": previous,
            "triggers": sorted({rule.trigger for rule in definition.rules}),
        },
    )


def _validate_policy_users(
    session: Session, *, actor: ActorContext, definition: EscalationPolicyDefinition
) -> None:
    """Every explicitly named recipient must be an active member of this organisation."""
    for rule in definition.rules:
        for user_id in rule.user_ids:
            user = session.get(User, user_id)
            if (
                user is None
                or user.organisation_id != actor.organisation_id
                or not user.is_active
                or user.role == "client"
            ):
                raise CatDomainError(
                    DiagnosticErrorCode.ESCALATION_POLICY_INVALID,
                    (
                        f"Recipient '{user_id}' is not an active internal member of this "
                        "organisation."
                    ),
                    http_status=422,
                    diagnostics={"user_id": user_id, "trigger": rule.trigger},
                )


def set_policy_state(
    session: Session, *, actor: ActorContext, policy_id: str, state: str, reason: str = ""
) -> dict[str, Any]:
    _require_manager(actor, "archive or restore escalation policies")
    policy = _policy_or_404(session, policy_id, actor)
    if state not in {"active", "archived"}:
        raise CatDomainError(
            DiagnosticErrorCode.ESCALATION_POLICY_INVALID,
            "state must be 'active' or 'archived'.",
            http_status=422,
        )
    if state == "archived" and policy.is_org_default:
        raise CatDomainError(
            DiagnosticErrorCode.ESCALATION_POLICY_INVALID,
            "The organisation default policy cannot be archived; choose another default first.",
            http_status=409,
        )
    policy.state = state
    policy.revision = int(policy.revision) + 1
    policy.updated_at = _now()
    record_audit_event(
        session,
        organisation_id=actor.organisation_id,
        project_id=None,
        actor_id=actor.user_id,
        action=(
            "sla.escalation_policy_archived" if state == "archived"
            else "sla.escalation_policy_restored"
        ),
        entity_type="escalation_policy",
        entity_id=policy.id,
        summary=f"Escalation policy '{policy.name}' {state}.",
        metadata={"reason": (reason or "").strip()[:1000]},
    )
    session.commit()
    return _policy_payload(session, policy, include_versions=True)


def set_default_policy(
    session: Session, *, actor: ActorContext, policy_id: str
) -> dict[str, Any]:
    _require_manager(actor, "set the organisation default escalation policy")
    policy = _policy_or_404(session, policy_id, actor)
    if policy.state == "archived":
        raise CatDomainError(
            DiagnosticErrorCode.ESCALATION_POLICY_INVALID,
            "An archived policy cannot be the organisation default.",
            http_status=409,
        )
    _set_default_policy_in_session(session, actor=actor, policy=policy, now=_now())
    session.commit()
    return _policy_payload(session, policy, include_versions=True)


def _set_default_policy_in_session(
    session: Session, *, actor: ActorContext, policy: EscalationPolicy, now: datetime
) -> None:
    if policy.is_org_default:
        return
    for other in session.scalars(
        select(EscalationPolicy).where(
            EscalationPolicy.organisation_id == policy.organisation_id,
            EscalationPolicy.is_org_default.is_(True),
        )
    ).all():
        other.is_org_default = False
        other.updated_at = now
    policy.is_org_default = True
    policy.revision = int(policy.revision) + 1
    policy.updated_at = now
    record_audit_event(
        session,
        organisation_id=actor.organisation_id,
        project_id=None,
        actor_id=actor.user_id,
        action="sla.escalation_policy_default_set",
        entity_type="escalation_policy",
        entity_id=policy.id,
        summary=f"Escalation policy '{policy.name}' is now the organisation default.",
        metadata={},
    )


# ══════════════════════════════════════════════════════════════════════════════
# Escalation evaluation (idempotent)
# ══════════════════════════════════════════════════════════════════════════════


def default_escalation_policy(
    session: Session, *, organisation_id: str
) -> tuple[EscalationPolicy, EscalationPolicyVersion] | tuple[None, None]:
    policy = session.scalar(
        select(EscalationPolicy).where(
            EscalationPolicy.organisation_id == organisation_id,
            EscalationPolicy.is_org_default.is_(True),
            EscalationPolicy.state == "active",
        )
    )
    if policy is None or not policy.current_published_version_id:
        return None, None
    version = session.get(EscalationPolicyVersion, policy.current_published_version_id)
    if version is None or version.status != "published":
        return None, None
    return policy, version


def resolve_recipients(
    session: Session,
    *,
    instance: WorkflowInstance,
    project: Project,
    execution: WorkflowStageExecution,
    rule: EscalationRule,
) -> tuple[list[str], list[dict[str, str]]]:
    """Resolve a rule's recipients, filtered to active internal members of the same organisation.

    A ``client`` account is never a recipient — not by role, not by explicit user id, not when they
    are the project manager. Escalation is an internal operational signal.
    """
    org_id = instance.organisation_id
    candidates: list[str] = []
    strategy = rule.recipient_strategy
    if strategy == RECIPIENT_ASSIGNEE:
        candidates = [execution.assignee_id] if execution.assignee_id else []
    elif strategy == RECIPIENT_PROJECT_MANAGER:
        candidates = [project.project_manager_id] if project.project_manager_id else []
    elif strategy == RECIPIENT_ORG_ADMINS:
        candidates = list(
            session.scalars(
                select(User.id).where(
                    User.organisation_id == org_id,
                    User.role == "admin",
                    User.is_active.is_(True),
                )
            ).all()
        )
    elif strategy == RECIPIENT_ROLES and rule.roles:
        candidates = list(
            session.scalars(
                select(User.id).where(
                    User.organisation_id == org_id,
                    User.role.in_(tuple(rule.roles)),
                    User.is_active.is_(True),
                )
            ).all()
        )
    elif strategy == RECIPIENT_USERS:
        candidates = [user_id for user_id in rule.user_ids]

    eligible: list[str] = []
    skipped: list[dict[str, str]] = []
    seen: set[str] = set()
    for user_id in candidates:
        if not user_id or user_id in seen:
            continue
        seen.add(user_id)
        user = session.get(User, user_id)
        if user is None:
            skipped.append({"user_id": user_id, "reason": "unknown_user"})
            continue
        if user.organisation_id != org_id:
            skipped.append({"user_id": user_id, "reason": "cross_tenant"})
            continue
        if user.role == "client":
            skipped.append({"user_id": user_id, "reason": "client_account_never_notified"})
            continue
        if not user.is_active:
            skipped.append({"user_id": user_id, "reason": "inactive"})
            continue
        eligible.append(user.id)
        if len(eligible) >= MAX_ESCALATION_RECIPIENTS:
            break
    return eligible, skipped


def _trigger_for_rule(
    rule: EscalationRule, *, evaluation: dict[str, Any]
) -> tuple[bool, datetime | None]:
    """Does this rule fire for this evaluation, and what threshold time does it correspond to?"""
    state = evaluation.get("state")
    if rule.trigger == TRIGGER_WARNING:
        if state != SLA_WARNING:
            return False, _parse_iso(evaluation.get("warning_at"))
        return True, _parse_iso(evaluation.get("warning_at"))
    if rule.trigger == TRIGGER_OVERDUE:
        if state != SLA_OVERDUE:
            return False, _parse_iso(evaluation.get("due_at"))
        return True, _parse_iso(evaluation.get("due_at"))
    if rule.trigger == TRIGGER_OVERDUE_EXTENSION:
        if state != SLA_OVERDUE:
            return False, None
        due = _parse_iso(evaluation.get("due_at"))
        if due is None:
            return False, None
        threshold = due + timedelta(minutes=int(rule.offset_minutes or 0))
        now = _parse_iso(evaluation.get("evaluated_at"))
        if now is None or now < threshold:
            return False, threshold
        return True, threshold
    return False, None


def _parse_iso(value: Any) -> datetime | None:
    if not value:
        return None
    if isinstance(value, datetime):
        return ensure_utc(value)
    try:
        parsed = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return ensure_utc(parsed)


def evaluate_and_escalate(
    session: Session,
    *,
    execution: WorkflowStageExecution,
    instance: WorkflowInstance,
    project: Project,
    stage_target_minutes: int | None,
    stage_warning_pct: int,
    now: datetime,
    commit: bool = True,
    evaluation_run_id: str | None = None,
    lease_attempt: int | None = None,
) -> tuple[dict[str, Any], list[SlaEscalationEvent]]:
    """Evaluate one stage attempt and raise any escalations that are due — once.

    Transactional contract: the escalation row, its notifications and its audit event are written in
    the caller's transaction. The unique constraint on
    ``(stage_execution_id, policy_version_id, trigger, level)`` means a duplicate insert can only be
    a no-op, never a second alert.
    """
    evaluation = evaluate_execution(
        session,
        execution=execution,
        stage_target_minutes=stage_target_minutes,
        stage_warning_pct=stage_warning_pct,
        now=now,
        instance=instance,
    )
    created: list[SlaEscalationEvent] = []
    policy, policy_version = default_escalation_policy(
        session, organisation_id=instance.organisation_id
    )
    if policy is None or policy_version is None:
        if commit:
            session.commit()
        return evaluation, created
    definition = _policy_definition(policy_version)
    for rule in definition.rules:
        if not rule.is_active:
            continue
        matched, threshold = _trigger_for_rule(rule, evaluation=evaluation)
        if not matched:
            continue
        if (rule.trigger, rule.level) in {(e.trigger, e.level) for e in created}:
            continue
        existing = session.scalar(
            select(SlaEscalationEvent.id).where(
                SlaEscalationEvent.stage_execution_id == execution.id,
                SlaEscalationEvent.policy_version_id == policy_version.id,
                SlaEscalationEvent.trigger == rule.trigger,
                SlaEscalationEvent.level == rule.level,
            )
        )
        if existing is not None:
            continue
        recipients, skipped = resolve_recipients(
            session, instance=instance, project=project, execution=execution, rule=rule
        )
        event = SlaEscalationEvent(
            organisation_id=instance.organisation_id,
            instance_id=instance.id,
            stage_execution_id=execution.id,
            project_id=project.id,
            stage_key=execution.stage_key,
            policy_id=policy.id,
            policy_version_id=policy_version.id,
            calendar_version_id=execution.sla_calendar_version_id,
            trigger=rule.trigger,
            level=rule.level,
            severity=rule.severity,
            recipient_strategy=rule.recipient_strategy,
            recipients_json=list(recipients),
            snapshot_json={
                "sla_state": evaluation.get("state"),
                "mode": evaluation.get("mode"),
                "timezone": evaluation.get("timezone"),
                "elapsed_seconds": evaluation.get("elapsed_seconds"),
                "elapsed_business_minutes": evaluation.get("elapsed_business_minutes"),
                "remaining_business_minutes": evaluation.get("remaining_business_minutes"),
                "due_at": evaluation.get("due_at"),
                "warning_at": evaluation.get("warning_at"),
                "threshold_at": _iso(threshold),
                "paused_seconds": evaluation.get("paused_adjustment_seconds"),
                "calendar": evaluation.get("calendar"),
                "skipped_recipients": skipped,
            },
            evaluation_run_id=evaluation_run_id,
            lease_attempt=lease_attempt,
            state="open",
            detected_at=now,
            threshold_at=threshold,
            detection_lag_seconds=int(
                max(0, (now - threshold).total_seconds()) if threshold is not None else 0
            ),
            created_at=now,
            updated_at=now,
        )
        savepoint = session.begin_nested()
        try:
            session.add(event)
            session.flush()
            savepoint.commit()
        except IntegrityError:
            savepoint.rollback()
            # Another runner won the race for this exact escalation; the constraint did its job.
            continue
        notification = _notify_escalation(
            session,
            event=event,
            instance=instance,
            project=project,
            execution=execution,
            rule=rule,
            recipients=recipients,
            evaluation=evaluation,
            now=now,
        )
        event.notification_id = notification
        record_audit_event(
            session,
            organisation_id=instance.organisation_id,
            project_id=project.id,
            actor_id=None,
            action="sla.escalation_raised",
            entity_type="sla_escalation_event",
            entity_id=event.id,
            summary=(
                f"SLA escalation level {rule.level} ({rule.trigger}, {rule.severity}) raised for "
                f"stage '{execution.stage_key}' on '{project.name}'."
            ),
            metadata={
                "trigger": rule.trigger,
                "level": rule.level,
                "severity": rule.severity,
                "recipient_strategy": rule.recipient_strategy,
                "recipient_count": len(recipients),
                "policy_id": policy.id,
                "policy_version_id": policy_version.id,
                "calendar_version_id": execution.sla_calendar_version_id,
                "sla_state": evaluation.get("state"),
                "sla_mode": evaluation.get("mode"),
                "detection_lag_seconds": event.detection_lag_seconds,
                "evaluation_run_id": evaluation_run_id,
                "lease_attempt": lease_attempt,
                "threshold_at": _iso(threshold),
            },
        )
        created.append(event)
    if commit:
        session.commit()
    return evaluation, created


#: Which preference category a Phase 18 trigger notification belongs to. ``warning`` and ``overdue``
#: are distinct because an operator may reasonably want one without the other; an extension is part of
#: the escalation ladder.
_ESCALATION_CATEGORY_BY_TRIGGER: dict[str, str] = {
    "warning": "sla_warning",
    "overdue": "sla_overdue",
    "overdue_extension": "escalation",
}


def _notify_escalation(
    session: Session,
    *,
    event: SlaEscalationEvent,
    instance: WorkflowInstance,
    project: Project,
    execution: WorkflowStageExecution,
    rule: EscalationRule,
    recipients: list[str],
    evaluation: dict[str, Any],
    now: datetime,
) -> str | None:
    """One in-app notification per eligible recipient. Never contains translation content.

    Phase 19 supplies an explicit delivery *category* (so a user can choose ``sla_warning`` separately
    from ``escalation``) and a stable *idempotency key* built from the same identity that makes the
    escalation row unique. Replaying the same evaluation therefore cannot enqueue a second delivery.
    """
    first_id: str | None = None
    state_label = evaluation.get("state") or "unknown"
    category = _ESCALATION_CATEGORY_BY_TRIGGER.get(rule.trigger, "escalation")
    # A recipient strategy can legitimately resolve the same person twice (an admin who is also the
    # project manager). One alert per person: the delivery ledger keys on the event, so a duplicate
    # would be rejected as a duplicate enqueue anyway, and a manager does not need two emails.
    for recipient_id in dict.fromkeys(recipients):
        notification = emit_org_notification(
            session,
            organisation_id=instance.organisation_id,
            recipient_user_id=recipient_id,
            kind="sla_escalation",
            title=f"SLA escalation ({rule.severity}): {project.name}",
            body=(
                f"Stage '{execution.stage_key}' is {state_label} "
                f"({rule.trigger}, level {rule.level}). "
                "This alert notifies only; it does not change the workflow."
            ),
            link_path=f"/workflows/instances/{instance.id}",
            category=category,
            idempotency_key=(
                f"escalation:{execution.id}:{event.policy_version_id}:"
                f"{event.trigger}:{event.level}:{recipient_id}"
            ),
        )
        if notification is not None and first_id is None:
            first_id = notification.id
    session.flush()
    return first_id


# ══════════════════════════════════════════════════════════════════════════════
# Escalation history, acknowledgement and deadlines
# ══════════════════════════════════════════════════════════════════════════════


def list_escalations(
    session: Session,
    *,
    actor: ActorContext,
    state: str | None = None,
    severity: str | None = None,
    project_id: str | None = None,
    instance_id: str | None = None,
    unacknowledged_only: bool = False,
    page: int = 1,
    page_size: int = DEFAULT_PAGE_SIZE,
) -> dict[str, Any]:
    _require_manager(actor, "read SLA escalations")
    page, page_size = _pagination(page, page_size)
    stmt = select(SlaEscalationEvent).where(
        SlaEscalationEvent.organisation_id == actor.organisation_id
    )
    if state:
        stmt = stmt.where(SlaEscalationEvent.state == state)
    if severity:
        stmt = stmt.where(SlaEscalationEvent.severity == severity)
    if project_id:
        stmt = stmt.where(SlaEscalationEvent.project_id == project_id)
    if instance_id:
        stmt = stmt.where(SlaEscalationEvent.instance_id == instance_id)
    if unacknowledged_only:
        stmt = stmt.where(SlaEscalationEvent.state == "open")
    total = int(session.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    rows = session.scalars(
        stmt.order_by(SlaEscalationEvent.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    projects = {
        project.id: project.name
        for project in session.scalars(
            select(Project).where(Project.organisation_id == actor.organisation_id)
        ).all()
    }
    names = {
        user.id: user.display_name
        for user in session.scalars(
            select(User).where(User.organisation_id == actor.organisation_id)
        ).all()
    }
    return {
        "items": [
            _escalation_payload(row, projects=projects, names=names) for row in rows
        ],
        "pagination": {
            "page": page,
            "page_size": page_size,
            "total": total,
            "total_pages": (total + page_size - 1) // page_size if page_size else 0,
        },
    }


def _escalation_payload(
    row: SlaEscalationEvent, *, projects: dict[str, str], names: dict[str, str]
) -> dict[str, Any]:
    return {
        "id": row.id,
        "instance_id": row.instance_id,
        "project_id": row.project_id,
        "project_name": projects.get(row.project_id),
        "stage_execution_id": row.stage_execution_id,
        "stage_key": row.stage_key,
        "trigger": row.trigger,
        "level": row.level,
        "severity": row.severity,
        "state": row.state,
        "recipient_strategy": row.recipient_strategy,
        "recipients": [
            {"user_id": user_id, "display_name": names.get(user_id, user_id)}
            for user_id in (row.recipients_json or [])
            if isinstance(user_id, str)
        ],
        "policy_id": row.policy_id,
        "policy_version_id": row.policy_version_id,
        "calendar_version_id": row.calendar_version_id,
        "snapshot": dict(row.snapshot_json or {}),
        "evaluation_run_id": row.evaluation_run_id,
        "lease_attempt": row.lease_attempt,
        "detected_at": _iso(row.detected_at),
        "threshold_at": _iso(row.threshold_at),
        "detection_lag_seconds": int(row.detection_lag_seconds or 0),
        "acknowledged_at": _iso(row.acknowledged_at),
        "acknowledged_by_id": row.acknowledged_by_id,
        "acknowledged_by_name": names.get(row.acknowledged_by_id or ""),
        "acknowledgement_note": row.acknowledgement_note,
        "resolved_at": _iso(row.resolved_at),
        "resolved_by_id": row.resolved_by_id,
        "resolved_by_name": names.get(row.resolved_by_id or ""),
        "resolution_note": row.resolution_note,
        "created_at": _iso(row.created_at),
    }


def _escalation_or_404(
    session: Session, escalation_id: str, actor: ActorContext
) -> SlaEscalationEvent:
    row = session.get(SlaEscalationEvent, escalation_id)
    if row is None or row.organisation_id != actor.organisation_id:
        raise CatDomainError(
            DiagnosticErrorCode.RESOURCE_NOT_FOUND,
            f"Escalation '{escalation_id}' was not found.",
            http_status=404,
        )
    return row


def _notify_escalation_update(
    session: Session,
    *,
    event: SlaEscalationEvent,
    actor: ActorContext,
    state: str,
    note: str,
    now: datetime,
) -> int:
    """Tell the escalation's original internal recipients that it changed state.

    Only the recipients recorded on the escalation are notified (they were resolved from the pinned
    policy version and are internal members by construction), never the acting manager, and never a
    client. The idempotency key includes the new state, so acknowledging twice cannot enqueue twice.
    """
    notified = 0
    for recipient_id in event.recipients_json or []:
        if str(recipient_id) == actor.user_id:
            continue
        notification = emit_org_notification(
            session,
            organisation_id=event.organisation_id,
            recipient_user_id=str(recipient_id),
            kind="sla_escalation_update",
            title=f"Escalation {state}: level {event.level} ({event.severity})",
            body=(
                f"The escalation for stage '{event.stage_key}' is now {state}."
                + (f" Note: {note.strip()[:200]}" if note.strip() else "")
            ),
            link_path=f"/workflows/instances/{event.instance_id}",
            category="escalation_update",
            idempotency_key=(
                f"escalation-update:{event.id}:{state}:{recipient_id}"
            ),
        )
        if notification is not None:
            notified += 1
    return notified


def acknowledge_escalation(
    session: Session,
    *,
    actor: ActorContext,
    escalation_id: str,
    note: str = "",
) -> dict[str, Any]:
    """Record who acknowledged an escalation and why. Never changes the workflow."""
    _require_manager(actor, "acknowledge escalations")
    row = _escalation_or_404(session, escalation_id, actor)
    if row.state in {"resolved", "suppressed"}:
        raise CatDomainError(
            DiagnosticErrorCode.SLA_ESCALATION_STATE_INVALID,
            f"Escalation is {row.state} and can no longer be acknowledged.",
            http_status=409,
        )
    now = _now()
    if row.state == "open":
        row.state = "acknowledged"
        row.acknowledged_at = now
        row.acknowledged_by_id = actor.user_id
        row.acknowledgement_note = (note or "").strip()[:2000]
        row.updated_at = now
        record_audit_event(
            session,
            organisation_id=row.organisation_id,
            project_id=row.project_id,
            actor_id=actor.user_id,
            action="sla.escalation_acknowledged",
            entity_type="sla_escalation_event",
            entity_id=row.id,
            summary=f"Escalation level {row.level} acknowledged for stage '{row.stage_key}'.",
            metadata={"note": row.acknowledgement_note, "trigger": row.trigger},
        )
        _notify_escalation_update(
            session,
            event=row,
            actor=actor,
            state="acknowledged",
            note=row.acknowledgement_note,
            now=now,
        )
        session.commit()
    return _escalation_payload(row, projects={}, names={})


def resolve_escalation(
    session: Session,
    *,
    actor: ActorContext,
    escalation_id: str,
    note: str,
) -> dict[str, Any]:
    _require_manager(actor, "resolve escalations")
    row = _escalation_or_404(session, escalation_id, actor)
    if row.state == "resolved":
        return _escalation_payload(row, projects={}, names={})
    now = _now()
    row.state = "resolved"
    row.resolved_at = now
    row.resolved_by_id = actor.user_id
    row.resolution_note = (note or "").strip()[:2000]
    if row.acknowledged_at is None:
        row.acknowledged_at = now
        row.acknowledged_by_id = actor.user_id
    row.updated_at = now
    record_audit_event(
        session,
        organisation_id=row.organisation_id,
        project_id=row.project_id,
        actor_id=actor.user_id,
        action="sla.escalation_resolved",
        entity_type="sla_escalation_event",
        entity_id=row.id,
        summary=f"Escalation level {row.level} resolved for stage '{row.stage_key}'.",
        metadata={"note": row.resolution_note, "trigger": row.trigger},
    )
    _notify_escalation_update(
        session,
        event=row,
        actor=actor,
        state="resolved",
        note=row.resolution_note,
        now=now,
    )
    session.commit()
    return _escalation_payload(row, projects={}, names={})


def recalculate_deadline(
    session: Session,
    *,
    actor: ActorContext,
    execution_id: str,
    reason: str,
    calendar_version_id: str | None = None,
) -> dict[str, Any]:
    """Explicitly re-pin one stage attempt to a published calendar version.

    This is the *only* operation that may change an existing deadline, it requires an administrator
    and a written reason, and it records the before/after snapshot in the audit trail. Calendar edits
    alone never trigger it.
    """
    if actor.role == "client" or not is_org_manager(actor):
        raise CatDomainError(
            DiagnosticErrorCode.AUTHORIZATION_DENIED,
            "Only a PM or organisation administrator may recalculate an SLA deadline.",
            http_status=403,
        )
    if actor.role != "admin":
        raise CatDomainError(
            DiagnosticErrorCode.AUTHORIZATION_DENIED,
            "Only an organisation administrator may recalculate an SLA deadline.",
            http_status=403,
            recovery_hint="Ask an administrator; the change is audited with before/after evidence.",
        )
    clean_reason = (reason or "").strip()
    if len(clean_reason) < 10:
        raise CatDomainError(
            DiagnosticErrorCode.WORKFLOW_OVERRIDE_REASON_REQUIRED,
            "A recalculation reason of at least 10 characters is required.",
            http_status=422,
            recovery_hint="State why the deadline is being recalculated; it is stored in the audit.",
        )
    execution = session.get(WorkflowStageExecution, execution_id)
    if execution is None or execution.organisation_id != actor.organisation_id:
        raise CatDomainError(
            DiagnosticErrorCode.RESOURCE_NOT_FOUND,
            f"Stage execution '{execution_id}' was not found.",
            http_status=404,
        )
    if execution.completed_at is not None or execution.status != "active":
        raise CatDomainError(
            DiagnosticErrorCode.SLA_RECALCULATION_REFUSED,
            "Only a live stage attempt can be recalculated; finished attempts are historical.",
            http_status=409,
        )
    if execution.sla_target_minutes is None or execution.entered_at is None:
        raise CatDomainError(
            DiagnosticErrorCode.SLA_RECALCULATION_REFUSED,
            "This stage attempt has no SLA target to recalculate.",
            http_status=422,
        )
    instance = session.get(WorkflowInstance, execution.instance_id)
    if instance is None:  # pragma: no cover - FK guarantees this
        raise CatDomainError(
            DiagnosticErrorCode.RESOURCE_NOT_FOUND,
            "The workflow instance for this stage no longer exists.",
            http_status=404,
        )
    if calendar_version_id:
        version = session.get(BusinessCalendarVersion, calendar_version_id)
        if (
            version is None
            or version.organisation_id != actor.organisation_id
            or version.status not in {"published", "archived"}
        ):
            raise CatDomainError(
                DiagnosticErrorCode.BUSINESS_CALENDAR_NOT_PUBLISHED,
                "The requested calendar version is not a published version of this organisation.",
                http_status=422,
            )
        calendar = session.get(BusinessCalendar, version.calendar_id)
    else:
        calendar, version = resolve_calendar_for_template(
            session, organisation_id=instance.organisation_id, template_id=instance.template_id
        )
    if version is None:
        raise CatDomainError(
            DiagnosticErrorCode.BUSINESS_CALENDAR_NOT_PUBLISHED,
            (
                "No published business calendar is assigned to this workflow template or "
                "organisation, so there is nothing to recalculate onto."
            ),
            http_status=422,
        )
    definition = load_calendar_definition(version)
    if definition is None:
        raise CatDomainError(
            DiagnosticErrorCode.BUSINESS_CALENDAR_INVALID,
            "The selected calendar version cannot be read.",
            http_status=422,
        )
    before = {
        "sla_mode": execution.sla_mode,
        "sla_calendar_id": execution.sla_calendar_id,
        "sla_calendar_version_id": execution.sla_calendar_version_id,
        "sla_calendar_sha256": execution.sla_calendar_sha256,
        "sla_timezone": execution.sla_timezone,
        "due_at": _iso(execution.due_at),
        "sla_warning_at": _iso(execution.sla_warning_at),
    }
    entered_at = ensure_utc(execution.entered_at)
    paused = int(execution.paused_seconds or 0)
    due = add_business_minutes(definition, entered_at, execution.sla_target_minutes)
    warning_at = add_business_minutes(
        definition, entered_at, execution.sla_target_minutes * (execution.sla_warning_pct / 100.0)
    )
    if due is None:
        raise CatDomainError(
            DiagnosticErrorCode.SLA_RECALCULATION_REFUSED,
            "The calendar has no reachable working time for this target.",
            http_status=422,
        )
    now = _now()
    execution.sla_mode = SLA_MODE_BUSINESS_HOURS
    execution.sla_calendar_id = calendar.id if calendar is not None else version.calendar_id
    execution.sla_calendar_version_id = version.id
    execution.sla_calendar_sha256 = version.definition_sha256 or calendar_sha256(definition)
    execution.sla_timezone = definition.timezone
    execution.due_at = due + timedelta(seconds=paused)
    execution.sla_warning_at = (
        warning_at + timedelta(seconds=paused) if warning_at is not None else None
    )
    execution.updated_at = now
    after = {
        "sla_mode": execution.sla_mode,
        "sla_calendar_id": execution.sla_calendar_id,
        "sla_calendar_version_id": execution.sla_calendar_version_id,
        "sla_calendar_sha256": execution.sla_calendar_sha256,
        "sla_timezone": execution.sla_timezone,
        "due_at": _iso(execution.due_at),
        "sla_warning_at": _iso(execution.sla_warning_at),
    }
    record_audit_event(
        session,
        organisation_id=execution.organisation_id,
        project_id=instance.project_id,
        actor_id=actor.user_id,
        action="sla.deadline_recalculated",
        entity_type="workflow_stage_execution",
        entity_id=execution.id,
        summary=(
            f"SLA deadline recalculated for stage '{execution.stage_key}' onto calendar version "
            f"{version.version_number}."
        ),
        metadata={
            "reason": clean_reason[:1000],
            "before": before,
            "after": after,
            "calendar_id": execution.sla_calendar_id,
            "calendar_version_id": version.id,
        },
    )
    session.commit()
    return {
        "execution_id": execution.id,
        "before": before,
        "after": after,
        "reason": clean_reason[:1000],
    }


# ══════════════════════════════════════════════════════════════════════════════
# Worker health and evaluation history
# ══════════════════════════════════════════════════════════════════════════════


def _run_payload(run: SlaEvaluationRun) -> dict[str, Any]:
    return {
        "id": run.id,
        "worker_id": run.worker_id,
        "mode": run.mode,
        "status": run.status,
        "batch_size": int(run.batch_size),
        "max_organisations": int(run.max_organisations),
        "scanned": int(run.scanned),
        "discovered": int(run.discovered),
        "claimed": int(run.claimed),
        "processed": int(run.processed),
        "skipped": int(run.skipped),
        "escalated": int(run.escalated),
        "retried": int(run.retried),
        "failed": int(run.failed),
        "closed": int(run.closed),
        "error_class": run.error_class,
        "started_at": _iso(run.started_at),
        "finished_at": _iso(run.finished_at),
        "duration_ms": int(run.duration_ms),
    }


def _run_visibility(organisation_id: str) -> Any:
    """A run is visible to an org when it is scoped to it, or when it is a global (unscoped) pass.

    A global run legitimately evaluated this organisation's stages, so hiding it would make the
    scheduler look like it never ran. A run *scoped to another* organisation stays hidden.
    """
    return or_(
        SlaEvaluationRun.organisation_id == organisation_id,
        SlaEvaluationRun.organisation_id.is_(None),
    )


def worker_health(session: Session, *, actor: ActorContext) -> dict[str, Any]:
    """Truthful scheduler status: what ran, when, and what the platform does *not* provide."""
    _require_manager(actor, "read SLA worker health")
    org_id = actor.organisation_id
    scope = _run_visibility(actor.organisation_id)
    last_run = session.scalar(
        select(SlaEvaluationRun)
        .where(scope)
        .order_by(SlaEvaluationRun.started_at.desc())
        .limit(1)
    )
    last_success = session.scalar(
        select(SlaEvaluationRun)
        .where(scope, SlaEvaluationRun.status == "succeeded")
        .order_by(SlaEvaluationRun.finished_at.desc())
        .limit(1)
    )
    failed_leases = int(
        session.scalar(
            select(func.count())
            .select_from(SlaEvaluationLease)
            .where(
                SlaEvaluationLease.organisation_id == org_id,
                SlaEvaluationLease.status == "failed",
            )
        )
        or 0
    )
    due_leases = int(
        session.scalar(
            select(func.count())
            .select_from(SlaEvaluationLease)
            .where(
                SlaEvaluationLease.organisation_id == org_id,
                SlaEvaluationLease.status.in_(("pending", "claimed", "idle")),
                SlaEvaluationLease.next_check_at <= _now(),
            )
        )
        or 0
    )
    open_escalations = int(
        session.scalar(
            select(func.count())
            .select_from(SlaEscalationEvent)
            .where(
                SlaEscalationEvent.organisation_id == org_id,
                SlaEscalationEvent.state == "open",
            )
        )
        or 0
    )
    return {
        "scheduler_provided_by_platform": False,
        "invocation": "python -m app.workers.sla_scheduler --once",
        "last_run": _run_payload(last_run) if last_run is not None else None,
        "last_successful_run": _run_payload(last_success) if last_success is not None else None,
        "has_ever_run": last_run is not None,
        "failed_leases": failed_leases,
        "due_leases": due_leases,
        "open_escalations": open_escalations,
        "limitations": [
            (
                "The platform does not run a scheduler. Warning and overdue notifications are only "
                "emitted when the run-once command above is invoked by an operator or an external "
                "scheduler."
            ),
            (
                "On-read SLA state (on track, warning, overdue) is always accurate and visible in "
                "the dashboard even when the worker has never run."
            ),
            (
                "If the worker has not run, escalations are raised at the next invocation; the "
                "detection lag is recorded on each escalation."
            ),
        ],
    }


def recent_runs(
    session: Session, *, actor: ActorContext, page: int = 1, page_size: int = 20
) -> dict[str, Any]:
    _require_manager(actor, "read SLA evaluation history")
    page, page_size = _pagination(page, page_size)
    stmt = select(SlaEvaluationRun).order_by(SlaEvaluationRun.started_at.desc())
    total = int(session.scalar(select(func.count()).select_from(SlaEvaluationRun)) or 0)
    rows = session.scalars(stmt.offset((page - 1) * page_size).limit(page_size)).all()
    return {
        "items": [_run_payload(row) for row in rows],
        "pagination": {
            "page": page,
            "page_size": page_size,
            "total": total,
            "total_pages": (total + page_size - 1) // page_size if page_size else 0,
        },
    }


def evaluation_history(
    session: Session,
    *,
    actor: ActorContext,
    instance_id: str | None = None,
    project_id: str | None = None,
    page: int = 1,
    page_size: int = DEFAULT_PAGE_SIZE,
) -> dict[str, Any]:
    """Per-stage SLA evaluation history (the current state of every monitored attempt)."""
    _require_manager(actor, "read SLA evaluation history")
    page, page_size = _pagination(page, page_size)
    stmt = (
        select(SlaEvaluationLease, WorkflowStageExecution, WorkflowInstance)
        .join(
            WorkflowStageExecution,
            WorkflowStageExecution.id == SlaEvaluationLease.stage_execution_id,
        )
        .join(WorkflowInstance, WorkflowInstance.id == SlaEvaluationLease.instance_id)
        .where(SlaEvaluationLease.organisation_id == actor.organisation_id)
    )
    if instance_id:
        stmt = stmt.where(SlaEvaluationLease.instance_id == instance_id)
    if project_id:
        stmt = stmt.where(WorkflowInstance.project_id == project_id)
    total = int(session.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    rows = session.execute(
        stmt.order_by(SlaEvaluationLease.next_check_at.asc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    items: list[dict[str, Any]] = []
    for lease, execution, instance in rows:
        version = (
            session.get(WorkflowTemplateVersion, instance.template_version_id)
            if instance.template_version_id
            else None
        )
        stage_target = None
        stage_warning = 75
        if version is not None:
            stage = stage_definition_for_version(version, execution.stage_key)
            if stage is not None:
                stage_target = stage.sla_target_minutes
                stage_warning = stage.sla_warning_pct
        evaluation = evaluate_execution(
            session,
            execution=execution,
            stage_target_minutes=stage_target,
            stage_warning_pct=stage_warning,
            instance=instance,
        )
        items.append(
            {
                "lease_id": lease.id,
                "instance_id": instance.id,
                "project_id": instance.project_id,
                "stage_execution_id": execution.id,
                "stage_key": execution.stage_key,
                "lease_status": lease.status,
                "attempt_count": int(lease.attempt_count),
                "lease_owner": lease.lease_owner,
                "lease_expires_at": _iso(lease.lease_expires_at),
                "next_check_at": _iso(lease.next_check_at),
                "last_checked_at": _iso(lease.last_checked_at),
                "last_error_class": lease.last_error_class,
                "terminal_reason": lease.terminal_reason,
                "sla": {
                    "state": evaluation["state"],
                    "mode": evaluation["mode"],
                    "due_at": evaluation["due_at"],
                    "warning_at": evaluation["warning_at"],
                    "elapsed_business_minutes": evaluation["elapsed_business_minutes"],
                    "remaining_business_minutes": evaluation["remaining_business_minutes"],
                    "timezone": evaluation["timezone"],
                },
            }
        )
    return {
        "items": items,
        "pagination": {
            "page": page,
            "page_size": page_size,
            "total": total,
            "total_pages": (total + page_size - 1) // page_size if page_size else 0,
        },
    }


def dashboard_sla_summary(
    session: Session, *, organisation_id: str, now: datetime | None = None
) -> dict[str, Any]:
    """Escalation and scheduler facts for the workflow operations dashboard (org-scoped)."""
    now = ensure_utc(now or _now())
    by_severity: dict[str, int] = {}
    for severity, count in session.execute(
        select(SlaEscalationEvent.severity, func.count())
        .where(
            SlaEscalationEvent.organisation_id == organisation_id,
            SlaEscalationEvent.state.in_(("open", "acknowledged")),
        )
        .group_by(SlaEscalationEvent.severity)
    ).all():
        by_severity[str(severity)] = int(count)
    unacknowledged = int(
        session.scalar(
            select(func.count())
            .select_from(SlaEscalationEvent)
            .where(
                SlaEscalationEvent.organisation_id == organisation_id,
                SlaEscalationEvent.state == "open",
            )
        )
        or 0
    )
    open_total = int(
        session.scalar(
            select(func.count())
            .select_from(SlaEscalationEvent)
            .where(
                SlaEscalationEvent.organisation_id == organisation_id,
                SlaEscalationEvent.state.in_(("open", "acknowledged")),
            )
        )
        or 0
    )
    max_severity = max(
        (severity for severity, count in by_severity.items() if count > 0),
        key=lambda name: SEVERITY_RANK.get(name, -1),
        default=None,
    )
    scope = _run_visibility(organisation_id)
    last_run = session.scalar(
        select(SlaEvaluationRun)
        .where(scope)
        .order_by(SlaEvaluationRun.started_at.desc())
        .limit(1)
    )
    last_success = session.scalar(
        select(SlaEvaluationRun)
        .where(scope, SlaEvaluationRun.status == "succeeded")
        .order_by(SlaEvaluationRun.finished_at.desc())
        .limit(1)
    )
    stalled = due_stages_without_recent_run(session, organisation_id=organisation_id, now=now)
    return {
        "escalations_by_severity": by_severity,
        "escalations_open": open_total,
        "escalations_unacknowledged": unacknowledged,
        "severity_ceiling": max_severity,
        "scheduler": {
            "provided_by_platform": False,
            "invocation": "python -m app.workers.sla_scheduler --once",
            "last_run_at": _iso(last_run.started_at) if last_run is not None else None,
            "last_run_status": last_run.status if last_run is not None else "never_run",
            "last_successful_run_at": (
                _iso(last_success.finished_at) if last_success is not None else None
            ),
            "has_ever_run": last_run is not None,
            "stalled": stalled,
        },
        "limitations": [
            (
                "Notifications and escalations are emitted only by the run-once SLA command; the "
                "platform provides no scheduler."
            ),
        ],
    }


def due_stages_without_recent_run(
    session: Session, *, organisation_id: str, now: datetime
) -> bool:
    """True when work is waiting but the scheduler has not run recently (honest UI signal)."""
    due = session.scalar(
        select(func.count())
        .select_from(SlaEvaluationLease)
        .where(
            SlaEvaluationLease.organisation_id == organisation_id,
            SlaEvaluationLease.status.in_(("pending", "idle")),
            SlaEvaluationLease.next_check_at <= now,
        )
    )
    if not int(due or 0):
        return False
    last_success = session.scalar(
        select(SlaEvaluationRun.finished_at)
        .where(SlaEvaluationRun.status == "succeeded")
        .order_by(SlaEvaluationRun.finished_at.desc())
        .limit(1)
    )
    if last_success is None:
        return True
    return (now - ensure_utc(last_success)) > timedelta(hours=1)


__all__ = [
    "accumulate_pause_credit",
    "acknowledge_escalation",
    "create_escalation_policy",
    "create_escalation_version",
    "dashboard_sla_summary",
    "default_escalation_policy",
    "evaluate_and_escalate",
    "evaluate_execution",
    "evaluation_history",
    "get_escalation_policy",
    "list_escalation_policies",
    "list_escalations",
    "load_calendar_definition",
    "pause_business_credit",
    "publish_escalation_version",
    "recalculate_deadline",
    "recent_runs",
    "resolve_calendar_for_template",
    "resolve_escalation",
    "resolve_recipients",
    "set_default_policy",
    "set_policy_state",
    "stage_definition_for_version",
    "stage_sla_snapshot",
    "worker_health",
]
