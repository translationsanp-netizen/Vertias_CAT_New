"""Phase 17 — enterprise workflow orchestration service.

This module owns the *configuration and execution* of versioned production workflows. It deliberately
builds on the platform's existing governance instead of replacing it:

* **Assignments** are `users` rows validated by the existing
  :func:`app.security.permissions.validate_org_user_assignment` (tenant + active + role checks), and
  the project's existing `default_translator_id` / `default_reviewer_id` seeds a new stage. There is
  no second notion of "who does the work".
* **Approval, QA and delivery gates remain authoritative.** A stage's completion criterion *reads*
  `document_review_decisions`, `segments.has_blocking_qa` and `delivery_packages`; it can refuse to
  complete a stage, never approve a document, resolve a finding or release a package.
* **Notifications and audit** go through :func:`emit_org_notification` and
  :func:`record_audit_event` in the same transaction as the state change, so there is no silent
  transition, silent reassignment or untraceable override.
* **Document lifecycle is untouched.** `source_file_versions.workflow_status` is still written only
  by the review/QA/delivery code paths.

Concurrency
-----------
Every state change is an optimistic-concurrency operation: the caller supplies the ``revision`` it
read, and the instance row is updated with ``WHERE id = ? AND revision = ?``. A lost race affects zero
rows and returns ``409 WORKFLOW_CONCURRENCY_CONFLICT`` *before* any dependent row is written, so two
operators can never silently overwrite each other.

Time and SLA
------------
Nothing here schedules background work. SLA state is computed deterministically on read from
`entered_at`, `completed_at`, `paused_seconds` and the stage's snapshot target. A paused instance
stops its clock (the pause delta is added to the active stage execution); a *blocked* instance keeps
its clock running, because "blocked" is a visibility state, not an entitlement to miss a deadline.
Automated escalation is therefore **not** claimed anywhere in this phase.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import Select, func, select, update
from sqlalchemy.orm import Session

from app.db.models import (
    DeliveryPackage,
    DocumentModel,
    Project,
    Segment,
    SourceFileVersion,
    User,
    WorkflowAssignmentHistory,
    WorkflowInstance,
    WorkflowSlaPolicy,
    WorkflowStageDefinition,
    WorkflowStageExecution,
    WorkflowTemplate,
    WorkflowTemplateVersion,
    WorkflowTransition,
    ensure_utc,
    utcnow,
)
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode
from app.domain.workflow_definition import (
    CRITERION_LABELS,
    CRITERION_MANUAL,
    DEFAULT_OVERRIDE_ROLES,
    EVIDENCE_COMPLETION_CRITERIA,
    EXECUTION_ACTIVE,
    EXECUTION_COMPLETED,
    EXECUTION_PENDING,
    EXECUTION_RETURNED,
    EXECUTION_SKIPPED,
    INSTANCE_ACTIVE,
    INSTANCE_BLOCKED,
    INSTANCE_CANCELLED,
    INSTANCE_COMPLETED,
    INSTANCE_PAUSED,
    LIVE_INSTANCE_STATUSES,
    PROTECTED_STAGE_TYPES,
    REVIEW_LIKE_STAGE_TYPES,
    SLA_MET,
    SLA_MISSED,
    SLA_NOT_APPLICABLE,
    SLA_OVERDUE,
    SLA_WARNING,
    SOD_OVERRIDE_ROLES,
    STAGE_TYPE_TRANSLATION,
    TRANSITION_ADVANCE,
    TRANSITION_ASSIGN,
    TRANSITION_BLOCK,
    TRANSITION_CANCEL,
    TRANSITION_PAUSE,
    TRANSITION_REASSIGN,
    TRANSITION_RESUME,
    TRANSITION_RETURN,
    TRANSITION_SKIP,
    TRANSITION_SLA_OVERRIDE,
    TRANSITION_SOD_OVERRIDE,
    TRANSITION_UNASSIGN,
    CompletionEvidence,
    StageDefinition,
    WorkflowDefinitionError,
    canonical_definition_payload,
    compute_sla_state,
    definition_sha256,
    evaluate_completion_criterion,
    sla_deadline,
    sla_elapsed_seconds,
    stages_from_payload,
    starter_stages,
    validate_definition,
)
from app.api_platform.events import publish_workflow_transition_completed
from app.security.auth import ActorContext
from app.security.permissions import (
    ROLE_CLIENT,
    emit_org_notification,
    is_org_admin,
    is_org_manager,
    require_project_management_permission,
    require_roles,
    validate_org_user_assignment,
)
from app.services import sla_service
from app.services.audit_service import record_audit_event

#: Upper bound on rows any single dashboard/history/throughput query materialises. Pagination is the
#: sanctioned way to see more; the cap keeps an adversarial or merely enormous workspace from turning
#: an operations view into a memory event.
MAX_PAGE_SIZE = 200
DEFAULT_PAGE_SIZE = 25
MAX_THROUGHPUT_EXECUTIONS = 2000
MAX_LIVE_INSTANCES = 2000
THROUGHPUT_WINDOW_DAYS = 90


# ══════════════════════════════════════════════════════════════════════════════
# Small helpers
# ══════════════════════════════════════════════════════════════════════════════


def _now() -> datetime:
    return utcnow()


def _parse_iso(value: Any) -> datetime | None:
    """Parse an ISO-8601 timestamp produced by the SLA engine (never raises)."""
    if not value:
        return None
    try:
        return ensure_utc(datetime.fromisoformat(str(value)))
    except ValueError:
        return None


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _clean_reason(value: str | None, *, field: str = "reason", minimum: int = 3) -> str:
    text = (value or "").strip()
    if len(text) < minimum:
        raise CatDomainError(
            DiagnosticErrorCode.WORKFLOW_OVERRIDE_REASON_REQUIRED,
            f"A {field} of at least {minimum} characters is required for this workflow action.",
            http_status=422,
            recovery_hint="State why the workflow is being changed; the reason is stored in the audit trail.",
        )
    return text[:4000]


def _require_internal_actor(actor: ActorContext) -> None:
    """Clients never touch internal workflow data."""
    if actor.role == ROLE_CLIENT:
        raise CatDomainError(
            DiagnosticErrorCode.AUTHORIZATION_DENIED,
            "Client accounts cannot access internal workflow orchestration.",
            http_status=403,
        )


def _require_manager(actor: ActorContext, action_label: str) -> None:
    _require_internal_actor(actor)
    require_roles(actor, {"pm", "admin"}, action_label)


def _pagination(page: int, page_size: int) -> tuple[int, int]:
    safe_page = max(1, int(page or 1))
    safe_size = min(MAX_PAGE_SIZE, max(1, int(page_size or DEFAULT_PAGE_SIZE)))
    return safe_page, safe_size


# ══════════════════════════════════════════════════════════════════════════════
# Lookup / authorization
# ══════════════════════════════════════════════════════════════════════════════


def _template_or_404(session: Session, template_id: str, organisation_id: str) -> WorkflowTemplate:
    template = session.get(WorkflowTemplate, template_id)
    if template is None or template.organisation_id != organisation_id:
        # Cross-tenant and unknown ids are indistinguishable: no existence oracle.
        raise CatDomainError(
            DiagnosticErrorCode.RESOURCE_NOT_FOUND,
            "Workflow template not found.",
            http_status=404,
        )
    return template


def _version_or_404(
    session: Session, version_id: str, organisation_id: str
) -> WorkflowTemplateVersion:
    version = session.get(WorkflowTemplateVersion, version_id)
    if version is None or version.organisation_id != organisation_id:
        raise CatDomainError(
            DiagnosticErrorCode.RESOURCE_NOT_FOUND,
            "Workflow template version not found.",
            http_status=404,
        )
    return version


def _project_or_404(session: Session, project_id: str, organisation_id: str) -> Project:
    project = session.get(Project, project_id)
    if project is None or project.organisation_id != organisation_id:
        raise CatDomainError(
            DiagnosticErrorCode.RESOURCE_NOT_FOUND,
            "Project not found.",
            http_status=404,
        )
    return project


def _instance_or_404(
    session: Session, instance_id: str, actor: ActorContext
) -> WorkflowInstance:
    instance = session.get(WorkflowInstance, instance_id)
    if instance is None or instance.organisation_id != actor.organisation_id:
        raise CatDomainError(
            DiagnosticErrorCode.RESOURCE_NOT_FOUND,
            "Workflow instance not found.",
            http_status=404,
        )
    return instance


def _definition_stages(version: WorkflowTemplateVersion) -> list[StageDefinition]:
    try:
        stages = stages_from_payload(version.definition_json or [])
    except WorkflowDefinitionError as exc:
        raise CatDomainError(
            DiagnosticErrorCode.WORKFLOW_TEMPLATE_INVALID,
            "The stored workflow definition could not be read.",
            http_status=500,
            diagnostics=exc.to_dict(),
        ) from exc
    return stages


def _stage_map(stages: Sequence[StageDefinition]) -> dict[str, StageDefinition]:
    return {stage.stage_key: stage for stage in stages}


def _next_stage(stages: Sequence[StageDefinition], current_key: str) -> StageDefinition | None:
    ordered = sorted(stages, key=lambda item: item.sequence)
    for index, stage in enumerate(ordered):
        if stage.stage_key == current_key:
            return ordered[index + 1] if index + 1 < len(ordered) else None
    return None


def _earlier_stages(stages: Sequence[StageDefinition], current_key: str) -> list[StageDefinition]:
    ordered = sorted(stages, key=lambda item: item.sequence)
    current = next((s for s in ordered if s.stage_key == current_key), None)
    if current is None:
        return []
    return [s for s in ordered if s.sequence < current.sequence]


def _can_view_instance(session: Session, instance: WorkflowInstance, actor: ActorContext) -> bool:
    if actor.role == ROLE_CLIENT:
        return False
    if is_org_manager(actor):
        return True
    if instance.organisation_id != actor.organisation_id:
        return False
    assigned = session.scalar(
        select(func.count(WorkflowStageExecution.id)).where(
            WorkflowStageExecution.instance_id == instance.id,
            WorkflowStageExecution.assignee_id == actor.user_id,
        )
    )
    if assigned:
        return True
    project = session.get(Project, instance.project_id)
    if project is None:
        return False
    return actor.user_id in {project.default_translator_id, project.default_reviewer_id}


def _require_instance_visible(
    session: Session, instance: WorkflowInstance, actor: ActorContext
) -> None:
    _require_internal_actor(actor)
    if not _can_view_instance(session, instance, actor):
        raise CatDomainError(
            DiagnosticErrorCode.RESOURCE_NOT_FOUND,
            "Workflow instance not found.",
            http_status=404,
        )


# ══════════════════════════════════════════════════════════════════════════════
# Template authoring
# ══════════════════════════════════════════════════════════════════════════════


def _coerce_stages(raw: Any) -> list[StageDefinition]:
    """Accept either serialized stage dicts or ``StageDefinition`` objects."""
    if raw is None:
        return starter_stages()
    stages: list[StageDefinition] = []
    for index, item in enumerate(raw):
        if isinstance(item, StageDefinition):
            stages.append(item)
        elif isinstance(item, dict):
            payload = dict(item)
            payload.setdefault("sequence", index + 1)
            stages.append(StageDefinition.from_dict(payload))
        else:
            raise CatDomainError(
                DiagnosticErrorCode.WORKFLOW_TEMPLATE_INVALID,
                f"Stage #{index + 1} is not a workflow stage object.",
                http_status=422,
            )
    return stages


def _validate_or_422(stages: Sequence[StageDefinition]) -> None:
    try:
        validate_definition(stages)
    except WorkflowDefinitionError as exc:
        raise CatDomainError(
            DiagnosticErrorCode.WORKFLOW_TEMPLATE_INVALID,
            "The workflow definition is not publishable.",
            http_status=422,
            recovery_hint="Fix every listed problem, then save or publish again.",
            diagnostics=exc.to_dict(),
        ) from exc


def _write_stage_rows(
    session: Session,
    *,
    version: WorkflowTemplateVersion,
    organisation_id: str,
    stages: Sequence[StageDefinition],
) -> None:
    """Replace a **draft** version's stage projection. Published versions never reach this."""
    for existing in session.scalars(
        select(WorkflowStageDefinition).where(
            WorkflowStageDefinition.template_version_id == version.id
        )
    ).all():
        session.delete(existing)
    session.flush()
    for stage in sorted(stages, key=lambda item: item.sequence):
        session.add(
            WorkflowStageDefinition(
                organisation_id=organisation_id,
                template_version_id=version.id,
                stage_key=stage.stage_key,
                display_name=stage.display_name,
                stage_type=stage.stage_type,
                sequence=stage.sequence,
                responsible_roles_json=list(stage.responsible_roles),
                predecessor_keys_json=list(stage.predecessor_keys),
                skip_authorized_roles_json=list(stage.skip_authorized_roles),
                completion_criteria=stage.completion_criteria,
                is_mandatory=stage.is_mandatory,
                allow_skip=stage.allow_skip,
                sla_target_minutes=stage.sla_target_minutes,
                sla_warning_pct=stage.sla_warning_pct,
                rework_target_key=stage.rework_target_key,
                instructions=stage.instructions,
            )
        )


def _template_payload(session: Session, template: WorkflowTemplate) -> dict[str, Any]:
    versions = session.scalars(
        select(WorkflowTemplateVersion)
        .where(WorkflowTemplateVersion.template_id == template.id)
        .order_by(WorkflowTemplateVersion.version_number.desc())
    ).all()
    published = [v for v in versions if v.status == "published"]
    drafts = [v for v in versions if v.status == "draft"]
    live_instances = session.scalar(
        select(func.count(WorkflowInstance.id)).where(
            WorkflowInstance.template_id == template.id,
            WorkflowInstance.status.in_(tuple(LIVE_INSTANCE_STATUSES)),
        )
    )
    total_instances = session.scalar(
        select(func.count(WorkflowInstance.id)).where(
            WorkflowInstance.template_id == template.id
        )
    )
    return {
        "id": template.id,
        "template_key": template.template_key,
        "name": template.name,
        "description": template.description,
        "state": template.state,
        "is_default": bool(template.is_default),
        "archived_at": _iso(template.archived_at),
        "created_at": _iso(template.created_at),
        "updated_at": _iso(template.updated_at),
        "version_count": len(versions),
        "draft_version_count": len(drafts),
        "published_version_count": len(published),
        "latest_published_version_id": published[0].id if published else None,
        "latest_published_version_number": published[0].version_number if published else None,
        "latest_version_id": versions[0].id if versions else None,
        "latest_version_status": versions[0].status if versions else None,
        "live_instance_count": int(live_instances or 0),
        "total_instance_count": int(total_instances or 0),
    }


def _version_payload(version: WorkflowTemplateVersion, *, include_definition: bool = True) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "id": version.id,
        "template_id": version.template_id,
        "version_number": version.version_number,
        "status": version.status,
        "stage_count": version.stage_count,
        "definition_sha256": version.definition_sha256,
        "change_note": version.change_note,
        "validation_problems": list(version.validation_problems_json or []),
        "published_at": _iso(version.published_at),
        "published_by_id": version.published_by,
        "archived_at": _iso(version.archived_at),
        "created_at": _iso(version.created_at),
        "updated_at": _iso(version.updated_at),
    }
    if include_definition:
        payload["definition"] = list(version.definition_json or [])
    return payload


def create_template(
    session: Session,
    *,
    actor: ActorContext,
    template_key: str,
    name: str,
    description: str = "",
    is_default: bool = False,
    stages: Any = None,
    change_note: str = "",
    publish: bool = False,
    starter: bool = False,
) -> dict[str, Any]:
    """Create a template with its version 1 draft (optionally publishing immediately)."""
    require_project_management_permission(actor, "create a workflow template")
    clean_key = (template_key or "").strip().lower()
    if not clean_key or len(clean_key) > 64 or not all(
        char.isalnum() or char in {"-", "_"} for char in clean_key
    ):
        raise CatDomainError(
            DiagnosticErrorCode.WORKFLOW_TEMPLATE_INVALID,
            "template_key must be 1-64 characters of lowercase letters, digits, '-' or '_'.",
            http_status=422,
        )
    clean_name = (name or "").strip()
    if not clean_name:
        raise CatDomainError(
            DiagnosticErrorCode.WORKFLOW_TEMPLATE_INVALID,
            "A workflow template name is required.",
            http_status=422,
        )
    if session.scalar(
        select(func.count(WorkflowTemplate.id)).where(
            WorkflowTemplate.organisation_id == actor.organisation_id,
            WorkflowTemplate.template_key == clean_key,
        )
    ):
        raise CatDomainError(
            DiagnosticErrorCode.WORKFLOW_TEMPLATE_INVALID,
            f"A workflow template with key '{clean_key}' already exists in this organisation.",
            http_status=409,
        )

    if stages is not None:
        resolved_stages = _coerce_stages(stages)
    elif starter:
        resolved_stages = starter_stages()
    else:
        raise CatDomainError(
            DiagnosticErrorCode.WORKFLOW_TEMPLATE_INVALID,
            "Provide at least one stage, or request the starter template explicitly.",
            http_status=422,
            recovery_hint="Send `stages`, or set `use_starter_template` to true.",
        )
    _validate_or_422(resolved_stages)

    now = _now()
    template = WorkflowTemplate(
        organisation_id=actor.organisation_id,
        template_key=clean_key,
        name=clean_name,
        description=(description or "").strip()[:4000],
        state="active",
        is_default=False,
        created_by=actor.user_id,
        created_at=now,
        updated_at=now,
    )
    session.add(template)
    session.flush()

    version = WorkflowTemplateVersion(
        organisation_id=actor.organisation_id,
        template_id=template.id,
        version_number=1,
        status="draft",
        definition_json=canonical_definition_payload(resolved_stages),
        definition_sha256=definition_sha256(resolved_stages),
        stage_count=len(resolved_stages),
        change_note=(change_note or "Initial definition").strip()[:2000],
        validation_problems_json=[],
        created_by=actor.user_id,
        created_at=now,
        updated_at=now,
    )
    session.add(version)
    session.flush()
    _write_stage_rows(
        session,
        version=version,
        organisation_id=actor.organisation_id,
        stages=resolved_stages,
    )
    session.flush()

    if is_default:
        _apply_default_template(session, template=template, actor=actor)
    if publish:
        publish_version(
            session, version_id=version.id, actor=actor, change_note=change_note or "Initial publish"
        )

    record_audit_event(
        session,
        organisation_id=actor.organisation_id,
        project_id=None,
        actor_id=actor.user_id,
        action="workflow.template_created",
        entity_type="workflow_template",
        entity_id=template.id,
        summary=f"Created workflow template '{template.name}' v1 ({len(resolved_stages)} stage(s)).",
        metadata={"template_key": template.template_key, "stage_count": len(resolved_stages)},
    )
    session.commit()
    return {
        "template": _template_payload(session, template),
        "version": _version_payload(version),
    }


def _apply_default_template(
    session: Session, *, template: WorkflowTemplate, actor: ActorContext
) -> None:
    """Exactly one default per organisation, enforced by clearing the previous holder."""
    session.execute(
        update(WorkflowTemplate)
        .where(
            WorkflowTemplate.organisation_id == template.organisation_id,
            WorkflowTemplate.id != template.id,
        )
        .values(is_default=False)
    )
    template.is_default = True
    template.updated_at = _now()


def update_template(
    session: Session,
    *,
    template_id: str,
    actor: ActorContext,
    name: str | None = None,
    description: str | None = None,
    is_default: bool | None = None,
) -> dict[str, Any]:
    require_project_management_permission(actor, "edit a workflow template")
    template = _template_or_404(session, template_id, actor.organisation_id)
    if template.state == "archived":
        raise CatDomainError(
            DiagnosticErrorCode.WORKFLOW_TEMPLATE_IN_USE,
            "An archived workflow template must be restored before it can be edited.",
            http_status=409,
        )
    if name is not None:
        clean = name.strip()
        if not clean:
            raise CatDomainError(
                DiagnosticErrorCode.WORKFLOW_TEMPLATE_INVALID,
                "A workflow template name is required.",
                http_status=422,
            )
        template.name = clean[:120]
    if description is not None:
        template.description = description.strip()[:4000]
    if is_default is not None:
        if is_default:
            _apply_default_template(session, template=template, actor=actor)
        else:
            template.is_default = False
    template.updated_at = _now()
    record_audit_event(
        session,
        organisation_id=actor.organisation_id,
        project_id=None,
        actor_id=actor.user_id,
        action="workflow.template_updated",
        entity_type="workflow_template",
        entity_id=template.id,
        summary=f"Updated workflow template '{template.name}'.",
        metadata={"is_default": bool(template.is_default)},
    )
    session.commit()
    return _template_payload(session, template)


def set_template_state(
    session: Session, *, template_id: str, actor: ActorContext, archived: bool, reason: str = ""
) -> dict[str, Any]:
    require_project_management_permission(
        actor, "archive a workflow template" if archived else "restore a workflow template"
    )
    template = _template_or_404(session, template_id, actor.organisation_id)
    now = _now()
    if archived:
        live = session.scalar(
            select(func.count(WorkflowInstance.id)).where(
                WorkflowInstance.template_id == template.id,
                WorkflowInstance.status.in_(tuple(LIVE_INSTANCE_STATUSES)),
            )
        )
        if live:
            raise CatDomainError(
                DiagnosticErrorCode.WORKFLOW_TEMPLATE_IN_USE,
                (
                    f"{live} live workflow instance(s) still execute this template. "
                    "Cancel or complete them first: archiving must never orphan a running process."
                ),
                http_status=409,
            )
        template.state = "archived"
        template.archived_at = now
        template.is_default = False
    else:
        template.state = "active"
        template.archived_at = None
    template.updated_at = now
    record_audit_event(
        session,
        organisation_id=actor.organisation_id,
        project_id=None,
        actor_id=actor.user_id,
        action="workflow.template_archived" if archived else "workflow.template_restored",
        entity_type="workflow_template",
        entity_id=template.id,
        summary=(
            f"{'Archived' if archived else 'Restored'} workflow template '{template.name}'."
        ),
        metadata={"reason": (reason or "").strip()[:1000]},
    )
    session.commit()
    return _template_payload(session, template)


def duplicate_template(
    session: Session, *, template_id: str, actor: ActorContext, template_key: str, name: str
) -> dict[str, Any]:
    """Copy the newest published definition (or the newest draft) into a brand-new template."""
    require_project_management_permission(actor, "duplicate a workflow template")
    source = _template_or_404(session, template_id, actor.organisation_id)
    latest = session.scalars(
        select(WorkflowTemplateVersion)
        .where(WorkflowTemplateVersion.template_id == source.id)
        .order_by(
            WorkflowTemplateVersion.status.desc(), WorkflowTemplateVersion.version_number.desc()
        )
    ).first()
    stages = stages_from_payload(latest.definition_json) if latest is not None else starter_stages()
    return create_template(
        session,
        actor=actor,
        template_key=template_key,
        name=name,
        description=source.description,
        stages=stages,
        change_note=f"Duplicated from '{source.name}' ({source.template_key}).",
    )


def create_version(
    session: Session,
    *,
    template_id: str,
    actor: ActorContext,
    stages: Any = None,
    change_note: str = "",
    clone_from_version_id: str | None = None,
    publish: bool = False,
) -> dict[str, Any]:
    """Add the next draft version. A published version is never edited in place."""
    require_project_management_permission(actor, "create a workflow template version")
    template = _template_or_404(session, template_id, actor.organisation_id)
    if template.state == "archived":
        raise CatDomainError(
            DiagnosticErrorCode.WORKFLOW_TEMPLATE_IN_USE,
            "An archived workflow template cannot receive new versions.",
            http_status=409,
        )
    latest = session.scalars(
        select(WorkflowTemplateVersion)
        .where(WorkflowTemplateVersion.template_id == template.id)
        .order_by(WorkflowTemplateVersion.version_number.desc())
    ).first()
    next_number = (latest.version_number if latest else 0) + 1

    if stages is None:
        source_version: WorkflowTemplateVersion | None = None
        if clone_from_version_id:
            source_version = _version_or_404(
                session, clone_from_version_id, actor.organisation_id
            )
            if source_version.template_id != template.id:
                raise CatDomainError(
                    DiagnosticErrorCode.RESOURCE_NOT_FOUND,
                    "Workflow template version not found.",
                    http_status=404,
                )
        elif latest is not None:
            source_version = latest
        resolved = (
            stages_from_payload(source_version.definition_json)
            if source_version is not None
            else starter_stages()
        )
    else:
        resolved = _coerce_stages(stages)

    _validate_or_422(resolved)

    now = _now()
    version = WorkflowTemplateVersion(
        organisation_id=actor.organisation_id,
        template_id=template.id,
        version_number=next_number,
        status="draft",
        definition_json=canonical_definition_payload(resolved),
        definition_sha256=definition_sha256(resolved),
        stage_count=len(resolved),
        change_note=(change_note or "").strip()[:2000],
        validation_problems_json=[],
        created_by=actor.user_id,
        created_at=now,
        updated_at=now,
    )
    session.add(version)
    session.flush()
    _write_stage_rows(
        session, version=version, organisation_id=actor.organisation_id, stages=resolved
    )
    template.updated_at = now
    session.flush()

    record_audit_event(
        session,
        organisation_id=actor.organisation_id,
        project_id=None,
        actor_id=actor.user_id,
        action="workflow.version_created",
        entity_type="workflow_template_version",
        entity_id=version.id,
        summary=(
            f"Created draft v{version.version_number} of '{template.name}' "
            f"({len(resolved)} stage(s))."
        ),
        metadata={"template_id": template.id, "stage_count": len(resolved)},
    )
    if publish:
        publish_version(
            session, version_id=version.id, actor=actor, change_note=change_note or "Publish"
        )
    else:
        session.commit()
    session.refresh(version)
    return {"template": _template_payload(session, template), "version": _version_payload(version)}


def update_version(
    session: Session,
    *,
    version_id: str,
    actor: ActorContext,
    stages: Any = None,
    change_note: str | None = None,
) -> dict[str, Any]:
    """Edit a **draft**. Published versions are immutable and are rejected explicitly."""
    require_project_management_permission(actor, "edit a workflow template version")
    version = _version_or_404(session, version_id, actor.organisation_id)
    if version.status != "draft":
        raise CatDomainError(
            DiagnosticErrorCode.WORKFLOW_VERSION_IMMUTABLE,
            (
                f"Version {version.version_number} is {version.status} and cannot be edited. "
                "Create a new draft version instead: published definitions must stay reproducible "
                "for every execution that used them."
            ),
            http_status=409,
            recovery_hint="POST a new version to change the process.",
        )
    if stages is not None:
        resolved = _coerce_stages(stages)
        _validate_or_422(resolved)
        version.definition_json = canonical_definition_payload(resolved)
        version.definition_sha256 = definition_sha256(resolved)
        version.stage_count = len(resolved)
        _write_stage_rows(
            session,
            version=version,
            organisation_id=actor.organisation_id,
            stages=resolved,
        )
    if change_note is not None:
        version.change_note = change_note.strip()[:2000]
    version.updated_at = _now()
    session.flush()
    record_audit_event(
        session,
        organisation_id=actor.organisation_id,
        project_id=None,
        actor_id=actor.user_id,
        action="workflow.version_updated",
        entity_type="workflow_template_version",
        entity_id=version.id,
        summary=f"Edited draft version {version.version_number}.",
        metadata={"stage_count": version.stage_count, "definition_sha256": version.definition_sha256},
    )
    session.commit()
    return _version_payload(version)


def publish_version(
    session: Session, *, version_id: str, actor: ActorContext, change_note: str = ""
) -> dict[str, Any]:
    """Validate, freeze and publish a draft version.

    The stored ``definition_json`` is re-derived from the stage rows and compared with the draft's
    snapshot, so a projection that drifted (for example a manual SQL edit) can never be published as
    if it were the definition an operator approved.
    """
    require_project_management_permission(actor, "publish a workflow template version")
    version = _version_or_404(session, version_id, actor.organisation_id)
    if version.status == "published":
        raise CatDomainError(
            DiagnosticErrorCode.WORKFLOW_VERSION_IMMUTABLE,
            f"Version {version.version_number} is already published and cannot be re-published.",
            http_status=409,
        )
    if version.status == "archived":
        raise CatDomainError(
            DiagnosticErrorCode.WORKFLOW_VERSION_IMMUTABLE,
            "An archived version cannot be published.",
            http_status=409,
        )
    template = _template_or_404(session, version.template_id, actor.organisation_id)

    rows = session.scalars(
        select(WorkflowStageDefinition)
        .where(WorkflowStageDefinition.template_version_id == version.id)
        .order_by(WorkflowStageDefinition.sequence.asc())
    ).all()
    projected = [
        StageDefinition(
            stage_key=row.stage_key,
            display_name=row.display_name,
            stage_type=row.stage_type,
            sequence=row.sequence,
            responsible_roles=tuple(row.responsible_roles_json or ()),
            predecessor_keys=tuple(row.predecessor_keys_json or ()),
            completion_criteria=row.completion_criteria,
            is_mandatory=bool(row.is_mandatory),
            allow_skip=bool(row.allow_skip),
            skip_authorized_roles=tuple(row.skip_authorized_roles_json or ()),
            sla_target_minutes=row.sla_target_minutes,
            sla_warning_pct=row.sla_warning_pct,
            rework_target_key=row.rework_target_key,
            instructions=row.instructions,
        )
        for row in rows
    ]
    try:
        validate_definition(projected)
    except WorkflowDefinitionError as exc:
        version.validation_problems_json = exc.problems
        session.flush()
        raise CatDomainError(
            DiagnosticErrorCode.WORKFLOW_TEMPLATE_INVALID,
            "The workflow definition is not publishable.",
            http_status=422,
            diagnostics=exc.to_dict(),
        ) from exc
    if canonical_definition_payload(projected) != (version.definition_json or []):
        # The projection and the snapshot disagree: publishing either of them would mean one of the
        # two is fiction. Refuse and name the mismatch.
        raise CatDomainError(
            DiagnosticErrorCode.WORKFLOW_TEMPLATE_INVALID,
            (
                "The stored definition snapshot and its stage projection disagree. "
                "Re-save the draft so both are rewritten from one source."
            ),
            http_status=409,
        )

    now = _now()
    version.status = "published"
    version.published_at = now
    version.published_by = actor.user_id
    version.validation_problems_json = []
    if change_note.strip():
        version.change_note = change_note.strip()[:2000]
    version.updated_at = now
    # Older drafts of the same template are superseded rather than left dangling.
    session.execute(
        update(WorkflowTemplateVersion)
        .where(
            WorkflowTemplateVersion.template_id == template.id,
            WorkflowTemplateVersion.status == "draft",
            WorkflowTemplateVersion.id != version.id,
        )
        .values(status="archived", archived_at=now, updated_at=now)
    )
    template.updated_at = now
    session.flush()

    record_audit_event(
        session,
        organisation_id=actor.organisation_id,
        project_id=None,
        actor_id=actor.user_id,
        action="workflow.version_published",
        entity_type="workflow_template_version",
        entity_id=version.id,
        summary=(
            f"Published v{version.version_number} of '{template.name}' "
            f"({version.stage_count} stage(s), sha256 {version.definition_sha256[:12]}…)."
        ),
        metadata={
            "template_id": template.id,
            "definition_sha256": version.definition_sha256,
            "stage_count": version.stage_count,
        },
    )
    session.commit()
    return _version_payload(version)


def list_templates(
    session: Session,
    *,
    actor: ActorContext,
    include_archived: bool = False,
    page: int = 1,
    page_size: int = DEFAULT_PAGE_SIZE,
) -> dict[str, Any]:
    _require_internal_actor(actor)
    require_project_management_permission(actor, "list workflow templates")
    page, page_size = _pagination(page, page_size)
    stmt: Select = select(WorkflowTemplate).where(
        WorkflowTemplate.organisation_id == actor.organisation_id
    )
    if not include_archived:
        stmt = stmt.where(WorkflowTemplate.state == "active")
    total = session.scalar(
        select(func.count()).select_from(stmt.order_by(None).subquery())
    )
    rows = session.scalars(
        stmt.order_by(
            WorkflowTemplate.is_default.desc(),
            WorkflowTemplate.updated_at.desc(),
            WorkflowTemplate.id.asc(),
        )
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return {
        "items": [_template_payload(session, template) for template in rows],
        "pagination": {
            "page": page,
            "page_size": page_size,
            "total": int(total or 0),
            "total_pages": ((int(total or 0) + page_size - 1) // page_size) if total else 0,
        },
    }


def get_template_detail(
    session: Session, *, template_id: str, actor: ActorContext
) -> dict[str, Any]:
    _require_internal_actor(actor)
    require_project_management_permission(actor, "read a workflow template")
    template = _template_or_404(session, template_id, actor.organisation_id)
    versions = session.scalars(
        select(WorkflowTemplateVersion)
        .where(WorkflowTemplateVersion.template_id == template.id)
        .order_by(WorkflowTemplateVersion.version_number.desc())
    ).all()
    default_sla = session.scalars(
        select(WorkflowSlaPolicy)
        .where(
            WorkflowSlaPolicy.organisation_id == actor.organisation_id,
            WorkflowSlaPolicy.is_active.is_(True),
        )
        .order_by(WorkflowSlaPolicy.target_minutes.asc())
    ).all()
    return {
        "template": _template_payload(session, template),
        "versions": [_version_payload(v, include_definition=False) for v in versions],
        "sla_policies": [_sla_policy_payload(policy) for policy in default_sla],
    }


def get_version_detail(
    session: Session, *, version_id: str, actor: ActorContext
) -> dict[str, Any]:
    _require_internal_actor(actor)
    require_project_management_permission(actor, "read a workflow template version")
    version = _version_or_404(session, version_id, actor.organisation_id)
    return _version_payload(version)


# ══════════════════════════════════════════════════════════════════════════════
# SLA policy library
# ══════════════════════════════════════════════════════════════════════════════


def _sla_policy_payload(policy: WorkflowSlaPolicy) -> dict[str, Any]:
    return {
        "id": policy.id,
        "policy_key": policy.policy_key,
        "name": policy.name,
        "target_minutes": policy.target_minutes,
        "warning_threshold_pct": policy.warning_threshold_pct,
        "description": policy.description,
        "is_active": bool(policy.is_active),
        "created_at": _iso(policy.created_at),
        "updated_at": _iso(policy.updated_at),
    }


def list_sla_policies(
    session: Session, *, actor: ActorContext, include_inactive: bool = False
) -> dict[str, Any]:
    _require_internal_actor(actor)
    require_project_management_permission(actor, "list SLA policies")
    stmt = select(WorkflowSlaPolicy).where(
        WorkflowSlaPolicy.organisation_id == actor.organisation_id
    )
    if not include_inactive:
        stmt = stmt.where(WorkflowSlaPolicy.is_active.is_(True))
    rows = session.scalars(stmt.order_by(WorkflowSlaPolicy.target_minutes.asc())).all()
    return {"items": [_sla_policy_payload(policy) for policy in rows]}


def create_sla_policy(
    session: Session,
    *,
    actor: ActorContext,
    policy_key: str,
    name: str,
    target_minutes: int,
    warning_threshold_pct: int = 75,
    description: str = "",
) -> dict[str, Any]:
    """Authoring convenience only: published stage definitions snapshot the value they were built with."""
    _require_manager(actor, "create an SLA policy")
    if not is_org_admin(actor):
        raise CatDomainError(
            DiagnosticErrorCode.AUTHORIZATION_DENIED,
            "Only an organisation administrator may define shared SLA policies.",
            http_status=403,
        )
    clean_key = (policy_key or "").strip().lower()
    if not clean_key or len(clean_key) > 64 or not all(
        char.isalnum() or char in {"-", "_"} for char in clean_key
    ):
        raise CatDomainError(
            DiagnosticErrorCode.WORKFLOW_SLA_POLICY_INVALID,
            "policy_key must be 1-64 characters of lowercase letters, digits, '-' or '_'.",
            http_status=422,
        )
    if not isinstance(target_minutes, int) or not (1 <= target_minutes <= 525_600):
        raise CatDomainError(
            DiagnosticErrorCode.WORKFLOW_SLA_POLICY_INVALID,
            "target_minutes must be an integer between 1 and 525600.",
            http_status=422,
        )
    if not isinstance(warning_threshold_pct, int) or not (1 <= warning_threshold_pct <= 99):
        raise CatDomainError(
            DiagnosticErrorCode.WORKFLOW_SLA_POLICY_INVALID,
            "warning_threshold_pct must be an integer between 1 and 99.",
            http_status=422,
        )
    if session.scalar(
        select(func.count(WorkflowSlaPolicy.id)).where(
            WorkflowSlaPolicy.organisation_id == actor.organisation_id,
            WorkflowSlaPolicy.policy_key == clean_key,
        )
    ):
        raise CatDomainError(
            DiagnosticErrorCode.WORKFLOW_SLA_POLICY_INVALID,
            f"An SLA policy with key '{clean_key}' already exists.",
            http_status=409,
        )
    now = _now()
    policy = WorkflowSlaPolicy(
        organisation_id=actor.organisation_id,
        policy_key=clean_key,
        name=(name or clean_key).strip()[:120],
        target_minutes=target_minutes,
        warning_threshold_pct=warning_threshold_pct,
        description=(description or "").strip()[:2000],
        is_active=True,
        created_by=actor.user_id,
        created_at=now,
        updated_at=now,
    )
    session.add(policy)
    session.flush()
    record_audit_event(
        session,
        organisation_id=actor.organisation_id,
        project_id=None,
        actor_id=actor.user_id,
        action="workflow.sla_policy_created",
        entity_type="workflow_sla_policy",
        entity_id=policy.id,
        summary=f"Created SLA policy '{policy.name}' ({target_minutes} min).",
        metadata={"target_minutes": target_minutes, "warning_threshold_pct": warning_threshold_pct},
    )
    session.commit()
    return _sla_policy_payload(policy)


def update_sla_policy(
    session: Session,
    *,
    policy_id: str,
    actor: ActorContext,
    name: str | None = None,
    target_minutes: int | None = None,
    warning_threshold_pct: int | None = None,
    description: str | None = None,
    is_active: bool | None = None,
) -> dict[str, Any]:
    _require_manager(actor, "edit an SLA policy")
    if not is_org_admin(actor):
        raise CatDomainError(
            DiagnosticErrorCode.AUTHORIZATION_DENIED,
            "Only an organisation administrator may define shared SLA policies.",
            http_status=403,
        )
    policy = session.get(WorkflowSlaPolicy, policy_id)
    if policy is None or policy.organisation_id != actor.organisation_id:
        raise CatDomainError(
            DiagnosticErrorCode.RESOURCE_NOT_FOUND, "SLA policy not found.", http_status=404
        )
    if target_minutes is not None:
        if not (1 <= target_minutes <= 525_600):
            raise CatDomainError(
                DiagnosticErrorCode.WORKFLOW_SLA_POLICY_INVALID,
                "target_minutes must be between 1 and 525600.",
                http_status=422,
            )
        policy.target_minutes = target_minutes
    if warning_threshold_pct is not None:
        if not (1 <= warning_threshold_pct <= 99):
            raise CatDomainError(
                DiagnosticErrorCode.WORKFLOW_SLA_POLICY_INVALID,
                "warning_threshold_pct must be between 1 and 99.",
                http_status=422,
            )
        policy.warning_threshold_pct = warning_threshold_pct
    if name is not None:
        policy.name = name.strip()[:120]
    if description is not None:
        policy.description = description.strip()[:2000]
    if is_active is not None:
        policy.is_active = is_active
    policy.updated_at = _now()
    record_audit_event(
        session,
        organisation_id=actor.organisation_id,
        project_id=None,
        actor_id=actor.user_id,
        action="workflow.sla_policy_updated",
        entity_type="workflow_sla_policy",
        entity_id=policy.id,
        summary=(
            f"Updated SLA policy '{policy.name}' ({policy.target_minutes} min). "
            "Published stage definitions keep the target they were authored with."
        ),
        metadata={"target_minutes": policy.target_minutes},
    )
    session.commit()
    return _sla_policy_payload(policy)


# ══════════════════════════════════════════════════════════════════════════════
# Evidence gathering (read-only; never writes another subsystem's state)
# ══════════════════════════════════════════════════════════════════════════════


def gather_project_evidence(session: Session, *, organisation_id: str, project_id: str) -> CompletionEvidence:
    """Count the evidence the existing gates already produce for this project."""
    doc_join = (
        select(DocumentModel.id)
        .join(
            SourceFileVersion,
            SourceFileVersion.id == DocumentModel.source_file_version_id,
        )
        .where(
            SourceFileVersion.project_id == project_id,
            SourceFileVersion.organisation_id == organisation_id,
            SourceFileVersion.state == "ready",
        )
    )
    doc_ids = session.scalars(doc_join).all()

    total_segments = translated = reviewed = blocking = 0
    if doc_ids:
        total_segments = int(
            session.scalar(
                select(func.count(Segment.id)).where(Segment.document_id.in_(doc_ids))
            )
            or 0
        )
        translated = int(
            session.scalar(
                select(func.count(Segment.id)).where(
                    Segment.document_id.in_(doc_ids),
                    Segment.status.in_(("confirmed", "reviewed", "locked")),
                )
            )
            or 0
        )
        reviewed = int(
            session.scalar(
                select(func.count(Segment.id)).where(
                    Segment.document_id.in_(doc_ids),
                    Segment.status.in_(("reviewed", "locked")),
                )
            )
            or 0
        )
        blocking = int(
            session.scalar(
                select(func.count(Segment.id)).where(
                    Segment.document_id.in_(doc_ids),
                    Segment.has_blocking_qa.is_(True),
                )
            )
            or 0
        )

    approved_documents = int(
        session.scalar(
            select(func.count(SourceFileVersion.id)).where(
                SourceFileVersion.project_id == project_id,
                SourceFileVersion.organisation_id == organisation_id,
                SourceFileVersion.state == "ready",
                SourceFileVersion.approved_revision_no > 0,
            )
        )
        or 0
    )
    released = int(
        session.scalar(
            select(func.count(DeliveryPackage.id)).where(
                DeliveryPackage.project_id == project_id,
                DeliveryPackage.organisation_id == organisation_id,
                DeliveryPackage.status.in_(("delivered", "acknowledged")),
            )
        )
        or 0
    )
    return CompletionEvidence(
        total_segments=total_segments,
        translated_segments=translated,
        reviewed_segments=reviewed,
        blocking_qa_segments=blocking,
        total_documents=len(doc_ids),
        approved_documents=approved_documents,
        released_delivery_packages=released,
    )


# ══════════════════════════════════════════════════════════════════════════════
# Instance payloads
# ══════════════════════════════════════════════════════════════════════════════


def _execution_payload(
    execution: WorkflowStageExecution,
    *,
    stage: StageDefinition | None,
    now: datetime,
    user_names: dict[str, str],
    session: Session | None = None,
    instance: WorkflowInstance | None = None,
) -> dict[str, Any]:
    target = execution.sla_target_minutes if execution.sla_target_minutes is not None else (
        stage.sla_target_minutes if stage is not None else None
    )
    warning_pct = (
        execution.sla_warning_pct
        if execution.sla_target_minutes is not None
        else (stage.sla_warning_pct if stage is not None else 75)
    )
    state = compute_sla_state(
        entered_at=ensure_utc(execution.entered_at),
        completed_at=ensure_utc(execution.completed_at),
        target_minutes=target,
        warning_pct=warning_pct,
        paused_seconds=int(execution.paused_seconds or 0),
        now=now,
    )
    elapsed = sla_elapsed_seconds(
        entered_at=ensure_utc(execution.entered_at),
        completed_at=ensure_utc(execution.completed_at),
        paused_seconds=int(execution.paused_seconds or 0),
        now=now,
    )
    due = ensure_utc(execution.due_at)
    if due is None and target is not None and execution.entered_at is not None:
        due = sla_deadline(
            ensure_utc(execution.entered_at), target, int(execution.paused_seconds or 0)
        )
    sla_explanation: dict[str, Any] | None = None
    if session is not None:
        # Business-hours aware, explainable evaluation against the *snapshotted* calendar version.
        sla_explanation = sla_service.evaluate_execution(
            session,
            execution=execution,
            stage_target_minutes=target,
            stage_warning_pct=warning_pct,
            now=now,
            instance=instance,
        )
        state = sla_explanation["state"]
        due = _parse_iso(sla_explanation["due_at"]) or due
    return {
        "id": execution.id,
        "stage_key": execution.stage_key,
        "stage_sequence": execution.stage_sequence,
        "attempt": execution.attempt,
        "status": execution.status,
        "display_name": stage.display_name if stage is not None else execution.stage_key,
        "stage_type": stage.stage_type if stage is not None else "custom",
        "responsible_roles": list(stage.responsible_roles) if stage is not None else [],
        "completion_criteria": stage.completion_criteria if stage is not None else "manual",
        "is_mandatory": bool(stage.is_mandatory) if stage is not None else True,
        "allow_skip": bool(stage.allow_skip) if stage is not None else False,
        "instructions": stage.instructions if stage is not None else "",
        "assignee_id": execution.assignee_id,
        "assignee_name": user_names.get(execution.assignee_id or ""),
        "assigned_by_id": execution.assigned_by_id,
        "entered_at": _iso(ensure_utc(execution.entered_at)),
        "completed_at": _iso(ensure_utc(execution.completed_at)),
        "completed_by_id": execution.completed_by_id,
        "completed_by_name": user_names.get(execution.completed_by_id or ""),
        "due_at": _iso(due),
        "sla_target_minutes": target,
        "sla_warning_pct": warning_pct,
        "sla_state": state,
        "elapsed_seconds": elapsed,
        "paused_seconds": int(execution.paused_seconds or 0),
        "override_count": int(execution.override_count or 0),
        "skipped_by_id": execution.skipped_by_id,
        "skip_reason": execution.skip_reason,
        "returned_at": _iso(ensure_utc(execution.returned_at)),
        "return_reason": execution.return_reason,
        # ── Phase 18 additive SLA explainability (absent-safe for older clients) ──
        "sla_mode": execution.sla_mode or "wall_clock",
        "sla_timezone": execution.sla_timezone,
        "sla_calendar_id": execution.sla_calendar_id,
        "sla_calendar_version_id": execution.sla_calendar_version_id,
        "sla_paused_business_seconds": int(execution.sla_paused_business_seconds or 0),
        "sla_warning_at": _iso(
            _parse_iso(sla_explanation["warning_at"]) if sla_explanation else execution.sla_warning_at
        ),
        "sla_explanation": sla_explanation,
    }


def _user_names(session: Session, organisation_id: str) -> dict[str, str]:
    rows = session.execute(
        select(User.id, User.display_name).where(User.organisation_id == organisation_id)
    ).all()
    return {str(uid): str(name) for uid, name in rows}


def instance_payload(
    session: Session,
    *,
    instance: WorkflowInstance,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Full, self-contained view of one instance (tenant-scoped by the caller)."""
    now = now or _now()
    version = session.get(WorkflowTemplateVersion, instance.template_version_id)
    stages = _definition_stages(version) if version is not None else []
    stage_by_key = _stage_map(stages)
    template = session.get(WorkflowTemplate, instance.template_id)
    project = session.get(Project, instance.project_id)
    executions = session.scalars(
        select(WorkflowStageExecution)
        .where(WorkflowStageExecution.instance_id == instance.id)
        .order_by(
            WorkflowStageExecution.stage_sequence.asc(),
            WorkflowStageExecution.attempt.asc(),
        )
    ).all()
    user_names = _user_names(session, instance.organisation_id)
    active = next((e for e in executions if e.status == EXECUTION_ACTIVE), None)
    current_stage = stage_by_key.get(instance.current_stage_key)
    evidence = gather_project_evidence(
        session, organisation_id=instance.organisation_id, project_id=instance.project_id
    )
    satisfied, reasons = (
        evaluate_completion_criterion(current_stage.completion_criteria, evidence)
        if current_stage is not None and instance.status == INSTANCE_ACTIVE
        else (False, [])
    )
    predecessor_status = []
    if current_stage is not None:
        by_key: dict[str, WorkflowStageExecution] = {}
        for execution in executions:
            existing = by_key.get(execution.stage_key)
            if existing is None or execution.attempt > existing.attempt:
                by_key[execution.stage_key] = execution
        for key in current_stage.predecessor_keys:
            found = by_key.get(key)
            predecessor_status.append(
                {
                    "stage_key": key,
                    "satisfied": bool(
                        found is not None
                        and found.status in {EXECUTION_COMPLETED, EXECUTION_SKIPPED}
                    ),
                }
            )
    return {
        "id": instance.id,
        "project_id": instance.project_id,
        "project_name": project.name if project is not None else None,
        "template_id": instance.template_id,
        "template_name": template.name if template is not None else None,
        "template_key": template.template_key if template is not None else None,
        "template_version_id": instance.template_version_id,
        "template_version_number": instance.template_version_number,
        "definition_sha256": instance.definition_sha256,
        "status": instance.status,
        "current_stage_key": instance.current_stage_key,
        "current_stage": (
            _execution_payload(
                active,
                stage=current_stage,
                now=now,
                user_names=user_names,
                session=session,
                instance=instance,
            )
            if active is not None
            else (
                {
                    "stage_key": instance.current_stage_key,
                    "display_name": (
                        current_stage.display_name if current_stage is not None else instance.current_stage_key
                    ),
                    "status": "not_started",
                    "sla_state": SLA_NOT_APPLICABLE,
                }
            )
        ),
        "revision": instance.revision,
        "rework_count": instance.rework_count,
        "paused_reason": instance.paused_reason,
        "blocked_reason": instance.blocked_reason,
        "cancelled_reason": instance.cancelled_reason,
        "paused_at": _iso(ensure_utc(instance.paused_at)),
        "paused_total_seconds": instance.paused_total_seconds,
        "started_at": _iso(ensure_utc(instance.started_at)),
        "due_at": _iso(ensure_utc(instance.due_at)),
        "completed_at": _iso(ensure_utc(instance.completed_at)),
        "cancelled_at": _iso(ensure_utc(instance.cancelled_at)),
        "is_live": instance.status in LIVE_INSTANCE_STATUSES,
        "stages": [
            {
                "stage_key": stage.stage_key,
                "display_name": stage.display_name,
                "stage_type": stage.stage_type,
                "sequence": stage.sequence,
                "completion_criteria": stage.completion_criteria,
                "completion_criteria_label": CRITERION_LABELS.get(
                    stage.completion_criteria, ""
                ),
                "is_mandatory": stage.is_mandatory,
                "allow_skip": stage.allow_skip,
                "responsible_roles": list(stage.responsible_roles),
                "predecessor_keys": list(stage.predecessor_keys),
                "rework_target_key": stage.rework_target_key,
                "sla_target_minutes": stage.sla_target_minutes,
                "instructions": stage.instructions,
            }
            for stage in sorted(stages, key=lambda item: item.sequence)
        ],
        "executions": [
            _execution_payload(
                execution,
                stage=stage_by_key.get(execution.stage_key),
                now=now,
                user_names=user_names,
                session=session,
                instance=instance,
            )
            for execution in executions
        ],
        "completion_gate": {
            "criterion": current_stage.completion_criteria if current_stage is not None else None,
            "satisfied": satisfied,
            "reasons": reasons,
            "evidence": evidence.to_dict(),
        },
        "predecessors": predecessor_status,
        "updated_at": _iso(ensure_utc(instance.updated_at)),
    }


# ══════════════════════════════════════════════════════════════════════════════
# Starting / configuring a workflow
# ══════════════════════════════════════════════════════════════════════════════


def _auto_assignee(
    session: Session,
    *,
    project: Project,
    stage: StageDefinition,
    organisation_id: str,
) -> User | None:
    """Reuse the project's existing default translator/reviewer, when the role fits the stage."""
    candidates: list[str | None] = []
    if stage.stage_type == STAGE_TYPE_TRANSLATION:
        candidates = [project.default_translator_id, project.default_reviewer_id]
    elif stage.stage_type in REVIEW_LIKE_STAGE_TYPES:
        candidates = [project.default_reviewer_id, project.default_translator_id]
    else:
        candidates = [project.project_manager_id]
    for user_id in candidates:
        if not user_id:
            continue
        user = session.get(User, user_id)
        if (
            user is not None
            and user.organisation_id == organisation_id
            and user.is_active
            and user.role in stage.responsible_roles
        ):
            return user
    return None


def configure_project_workflow(
    session: Session,
    *,
    project_id: str,
    actor: ActorContext,
    template_version_id: str,
    start: bool = True,
    reason: str = "",
) -> dict[str, Any]:
    """Attach a published template version to a project and (optionally) start executing it."""
    require_project_management_permission(actor, "configure a project workflow")
    project = _project_or_404(session, project_id, actor.organisation_id)
    if project.status == "archived":
        raise CatDomainError(
            DiagnosticErrorCode.WORKFLOW_TRANSITION_INVALID,
            "An archived project cannot start a workflow.",
            http_status=409,
        )
    version = _version_or_404(session, template_version_id, actor.organisation_id)
    if version.status != "published":
        raise CatDomainError(
            DiagnosticErrorCode.WORKFLOW_VERSION_NOT_PUBLISHED,
            (
                f"Version {version.version_number} is {version.status}; only a published version "
                "can be executed. Projects must run an immutable, validated definition."
            ),
            http_status=409,
        )
    template = _template_or_404(session, version.template_id, actor.organisation_id)
    if template.state == "archived":
        raise CatDomainError(
            DiagnosticErrorCode.WORKFLOW_TEMPLATE_IN_USE,
            "An archived template cannot be selected for a project.",
            http_status=409,
        )
    live = session.scalars(
        select(WorkflowInstance).where(
            WorkflowInstance.project_id == project.id,
            WorkflowInstance.status.in_(tuple(LIVE_INSTANCE_STATUSES)),
        )
    ).first()
    if live is not None:
        raise CatDomainError(
            DiagnosticErrorCode.WORKFLOW_TRANSITION_INVALID,
            (
                "This project already has a live workflow instance. "
                "Complete, cancel or finish it before starting another."
            ),
            http_status=409,
            diagnostics={"instance_id": live.id, "status": live.status},
        )

    stages = _definition_stages(version)
    _validate_or_422(stages)
    now = _now()
    first = min(stages, key=lambda item: item.sequence)
    instance = WorkflowInstance(
        organisation_id=actor.organisation_id,
        project_id=project.id,
        template_id=template.id,
        template_version_id=version.id,
        template_version_number=version.version_number,
        definition_sha256=version.definition_sha256,
        status=INSTANCE_ACTIVE if start else INSTANCE_PAUSED,
        current_stage_key=first.stage_key,
        revision=1,
        rework_count=0,
        paused_reason="" if start else (reason.strip()[:2000] or "Started as a paused plan."),
        paused_at=None if start else now,
        paused_total_seconds=0,
        started_at=now,
        due_at=ensure_utc(project.due_at),
        created_by=actor.user_id,
        created_at=now,
        updated_at=now,
    )
    session.add(instance)
    session.flush()

    # The first attempt is created here rather than through `_enter_stage` (it also boots the
    # instance), so the Phase 18 SLA snapshot must be taken here too. Both paths freeze the same
    # inputs, and a pause-before-start keeps the deadline null exactly as Phase 17 did.
    first_sla = sla_service.stage_sla_snapshot(
        session,
        organisation_id=actor.organisation_id,
        template_id=template.id,
        entered_at=now,
        target_minutes=first.sla_target_minutes,
        warning_pct=first.sla_warning_pct,
    )
    execution = WorkflowStageExecution(
        organisation_id=actor.organisation_id,
        instance_id=instance.id,
        stage_key=first.stage_key,
        stage_sequence=first.sequence,
        attempt=1,
        status=EXECUTION_ACTIVE if start else EXECUTION_PENDING,
        entered_at=now if start else None,
        sla_target_minutes=first.sla_target_minutes,
        sla_warning_pct=first.sla_warning_pct,
        due_at=(
            first_sla["due_at"] if start else None
        ),
        sla_mode=first_sla["sla_mode"] if start else None,
        sla_calendar_id=first_sla["sla_calendar_id"] if start else None,
        sla_calendar_version_id=first_sla["sla_calendar_version_id"] if start else None,
        sla_calendar_sha256=first_sla["sla_calendar_sha256"] if start else None,
        sla_timezone=first_sla["sla_timezone"] if start else None,
        sla_warning_at=first_sla["sla_warning_at"] if start else None,
        created_at=now,
        updated_at=now,
    )
    session.add(execution)
    session.flush()

    auto = _auto_assignee(
        session, project=project, stage=first, organisation_id=actor.organisation_id
    )
    if auto is not None:
        execution.assignee_id = auto.id
        execution.assigned_by_id = actor.user_id
        session.add(
            WorkflowAssignmentHistory(
                organisation_id=actor.organisation_id,
                instance_id=instance.id,
                stage_execution_id=execution.id,
                stage_key=first.stage_key,
                action=TRANSITION_ASSIGN,
                previous_assignee_id=None,
                assignee_id=auto.id,
                actor_id=actor.user_id,
                reason="Auto-assigned from the project's default assignee.",
                created_at=now,
            )
        )
        emit_org_notification(
            session,
            organisation_id=actor.organisation_id,
            recipient_user_id=auto.id,
            kind="workflow_stage_assigned",
            title=f"New workflow stage: {first.display_name}",
            body=f"'{project.name}' is now at '{first.display_name}'.",
            link_path=f"/workflows/instances/{instance.id}",
        )

    session.add(
        WorkflowTransition(
            organisation_id=actor.organisation_id,
            instance_id=instance.id,
            stage_execution_id=execution.id,
            kind=TRANSITION_ADVANCE,
            from_stage_key=None,
            to_stage_key=first.stage_key,
            from_status="",
            to_status=INSTANCE_ACTIVE if start else INSTANCE_PAUSED,
            actor_id=actor.user_id,
            actor_role=actor.role,
            reason=(reason.strip()[:2000] or "Workflow started."),
            instance_revision_before=0,
            instance_revision_after=1,
            metadata_json={
                "template_id": template.id,
                "template_version_id": version.id,
                "template_version_number": version.version_number,
                "definition_sha256": version.definition_sha256,
            },
            created_at=now,
        )
    )
    record_audit_event(
        session,
        organisation_id=actor.organisation_id,
        project_id=project.id,
        actor_id=actor.user_id,
        action="workflow.started" if start else "workflow.planned",
        entity_type="workflow_instance",
        entity_id=instance.id,
        summary=(
            f"{'Started' if start else 'Planned'} '{template.name}' v{version.version_number} "
            f"for project '{project.name}'; current stage '{first.display_name}'."
        ),
        metadata={
            "template_key": template.template_key,
            "template_version_number": version.version_number,
            "definition_sha256": version.definition_sha256,
            "first_stage": first.stage_key,
        },
    )
    session.commit()
    return instance_payload(session, instance=instance)


def get_project_workflow(
    session: Session, *, project_id: str, actor: ActorContext
) -> dict[str, Any]:
    _require_internal_actor(actor)
    project = _project_or_404(session, project_id, actor.organisation_id)
    if not is_org_manager(actor):
        # Linguists only see a workflow they participate in.
        participates = session.scalar(
            select(func.count(WorkflowStageExecution.id))
            .join(WorkflowInstance, WorkflowInstance.id == WorkflowStageExecution.instance_id)
            .where(
                WorkflowInstance.project_id == project.id,
                WorkflowStageExecution.assignee_id == actor.user_id,
            )
        )
        default_participant = actor.user_id in {
            project.default_translator_id,
            project.default_reviewer_id,
        }
        if not participates and not default_participant:
            raise CatDomainError(
                DiagnosticErrorCode.RESOURCE_NOT_FOUND,
                "Project not found.",
                http_status=404,
            )
    instances = session.scalars(
        select(WorkflowInstance)
        .where(WorkflowInstance.project_id == project.id)
        .order_by(WorkflowInstance.created_at.desc())
    ).all()
    live = next((i for i in instances if i.status in LIVE_INSTANCE_STATUSES), None)
    return {
        "project_id": project.id,
        "project_name": project.name,
        "project_status": project.status,
        "live_instance": instance_payload(session, instance=live) if live is not None else None,
        "history": [
            {
                "id": instance.id,
                "status": instance.status,
                "template_version_number": instance.template_version_number,
                "current_stage_key": instance.current_stage_key,
                "started_at": _iso(ensure_utc(instance.started_at)),
                "completed_at": _iso(ensure_utc(instance.completed_at)),
                "cancelled_at": _iso(ensure_utc(instance.cancelled_at)),
                "rework_count": instance.rework_count,
            }
            for instance in instances
        ],
    }


def get_instance(session: Session, *, instance_id: str, actor: ActorContext) -> dict[str, Any]:
    instance = _instance_or_404(session, instance_id, actor)
    _require_instance_visible(session, instance, actor)
    return instance_payload(session, instance=instance)


# ══════════════════════════════════════════════════════════════════════════════
# Transitions
# ══════════════════════════════════════════════════════════════════════════════


def _active_execution(
    session: Session, instance: WorkflowInstance
) -> WorkflowStageExecution | None:
    return session.scalars(
        select(WorkflowStageExecution)
        .where(
            WorkflowStageExecution.instance_id == instance.id,
            WorkflowStageExecution.stage_key == instance.current_stage_key,
        )
        .order_by(WorkflowStageExecution.attempt.desc())
    ).first()


def _latest_by_stage(
    session: Session, instance_id: str
) -> dict[str, WorkflowStageExecution]:
    executions = session.scalars(
        select(WorkflowStageExecution)
        .where(WorkflowStageExecution.instance_id == instance_id)
        .order_by(WorkflowStageExecution.attempt.asc())
    ).all()
    latest: dict[str, WorkflowStageExecution] = {}
    for execution in executions:
        latest[execution.stage_key] = execution
    return latest


def _author_actor_ids(session: Session, instance: WorkflowInstance, before_sequence: int) -> set[str]:
    """People who authored content earlier in this same instance (separation of duties)."""
    rows = session.scalars(
        select(WorkflowStageExecution).where(
            WorkflowStageExecution.instance_id == instance.id,
            WorkflowStageExecution.stage_sequence < before_sequence,
            WorkflowStageExecution.status.in_((EXECUTION_COMPLETED, EXECUTION_RETURNED)),
        )
    ).all()
    authors: set[str] = set()
    for execution in rows:
        if execution.completed_by_id:
            authors.add(execution.completed_by_id)
        if execution.assignee_id:
            authors.add(execution.assignee_id)
    return authors


def _require_stage_actor(
    *,
    actor: ActorContext,
    stage: StageDefinition,
    execution: WorkflowStageExecution,
) -> None:
    """Who may advance this stage: its assignee, or a holder of a responsible role when unassigned."""
    _require_internal_actor(actor)
    if execution.assignee_id:
        if actor.user_id == execution.assignee_id:
            return
        raise CatDomainError(
            DiagnosticErrorCode.AUTHORIZATION_DENIED,
            (
                f"Stage '{stage.display_name}' is assigned to another user. "
                "Reassign it explicitly (with a reason) if you need to act on it."
            ),
            http_status=403,
            diagnostics={"stage_key": stage.stage_key},
        )
    if actor.role not in stage.responsible_roles:
        raise CatDomainError(
            DiagnosticErrorCode.AUTHORIZATION_DENIED,
            f"Role '{actor.role}' is not responsible for stage '{stage.display_name}'.",
            http_status=403,
            diagnostics={"stage_key": stage.stage_key, "role": actor.role},
        )


def _guarded_revision_bump(
    session: Session,
    *,
    instance: WorkflowInstance,
    expected_revision: int,
    values: dict[str, Any],
) -> None:
    """Optimistic concurrency: fail (409) before writing anything else when another actor won."""
    if int(expected_revision) != int(instance.revision):
        raise _conflict(instance.revision, expected_revision)
    result = session.execute(
        update(WorkflowInstance)
        .where(
            WorkflowInstance.id == instance.id,
            WorkflowInstance.organisation_id == instance.organisation_id,
            WorkflowInstance.revision == int(expected_revision),
        )
        .values(revision=int(expected_revision) + 1, **values)
    )
    if result.rowcount != 1:
        # Somebody committed between our read and this UPDATE.
        session.expire(instance)
        raise _conflict(instance.revision, expected_revision)
    session.flush()
    session.refresh(instance)


def _conflict(current: int, expected: int) -> CatDomainError:
    return CatDomainError(
        DiagnosticErrorCode.WORKFLOW_CONCURRENCY_CONFLICT,
        (
            "This workflow was changed by someone else while you were acting on it "
            f"(you had revision {expected}, the stored revision is {current}). "
            "Reload the workflow and re-apply your action."
        ),
        http_status=409,
        retryable=True,
        diagnostics={"expected_revision": expected, "current_revision": current},
    )


def _record_transition(
    session: Session,
    *,
    instance: WorkflowInstance,
    execution: WorkflowStageExecution | None,
    actor: ActorContext,
    kind: str,
    from_stage_key: str | None,
    to_stage_key: str | None,
    from_status: str,
    to_status: str,
    reason: str,
    before: int,
    after: int,
    metadata: dict[str, Any] | None = None,
    created_at: datetime | None = None,
) -> WorkflowTransition:
    transition = WorkflowTransition(
        organisation_id=instance.organisation_id,
        instance_id=instance.id,
        stage_execution_id=execution.id if execution is not None else None,
        kind=kind,
        from_stage_key=from_stage_key,
        to_stage_key=to_stage_key,
        from_status=from_status,
        to_status=to_status,
        actor_id=actor.user_id,
        actor_role=actor.role,
        reason=reason[:4000],
        instance_revision_before=before,
        instance_revision_after=after,
        metadata_json=metadata or {},
        created_at=created_at or _now(),
    )
    session.add(transition)
    return transition


#: Phase 19 delivery categories for the notification kinds this module emits.
_NOTIFICATION_CATEGORY_BY_KIND: dict[str, str] = {
    "workflow_stage_entered": "workflow_assignment",
    "workflow_stage_assigned": "workflow_assignment",
    "workflow_stage_reassigned": "workflow_reassignment",
    "workflow_completed": "workflow_returned",
}


def _notify_stage_owner(
    session: Session,
    *,
    instance: WorkflowInstance,
    stage: StageDefinition,
    recipient_id: str | None,
    actor: ActorContext,
    kind: str = "workflow_stage_entered",
    execution_id: str | None = None,
) -> None:
    if not recipient_id or recipient_id == actor.user_id:
        return
    project = session.get(Project, instance.project_id)
    # Phase 19 — an explicit delivery category (so assignment and reassignment can be preferred
    # separately) plus a stable idempotency key derived from the stage attempt, the recipient and the
    # event kind: replaying the same transition cannot enqueue a second delivery.
    category = _NOTIFICATION_CATEGORY_BY_KIND.get(kind, "workflow_assignment")
    emit_org_notification(
        session,
        organisation_id=instance.organisation_id,
        recipient_user_id=recipient_id,
        kind=kind,
        title=f"Workflow stage: {stage.display_name}",
        body=f"'{project.name if project else 'Project'}' is now at '{stage.display_name}'.",
        link_path=f"/workflows/instances/{instance.id}",
        category=category,
        # The key identifies *this attempt of this stage*: re-entering the same stage later creates a
        # new execution and therefore a legitimately new delivery, while replaying the same transition
        # cannot enqueue a second one.
        idempotency_key=(
            f"workflow-notify:{execution_id or instance.id}:{stage.stage_key}:{kind}:{recipient_id}"
        ),
    )


def _enter_stage(
    session: Session,
    *,
    instance: WorkflowInstance,
    project: Project,
    stage: StageDefinition,
    attempt: int,
    actor: ActorContext,
    now: datetime,
    previous_assignee: str | None = None,
) -> WorkflowStageExecution:
    # Phase 18: freeze every SLA input at entry. Without a published calendar this is exactly the
    # Phase 17 wall-clock deadline; with one it is business-hours, and the pinned calendar version
    # (id + digest) travels with the attempt so later calendar edits cannot move this deadline.
    sla_snapshot = sla_service.stage_sla_snapshot(
        session,
        organisation_id=instance.organisation_id,
        template_id=instance.template_id,
        entered_at=now,
        target_minutes=stage.sla_target_minutes,
        warning_pct=stage.sla_warning_pct,
    )
    execution = WorkflowStageExecution(
        organisation_id=instance.organisation_id,
        instance_id=instance.id,
        stage_key=stage.stage_key,
        stage_sequence=stage.sequence,
        attempt=attempt,
        status=EXECUTION_ACTIVE,
        entered_at=now,
        sla_target_minutes=stage.sla_target_minutes,
        sla_warning_pct=stage.sla_warning_pct,
        due_at=sla_snapshot["due_at"],
        sla_mode=sla_snapshot["sla_mode"],
        sla_calendar_id=sla_snapshot["sla_calendar_id"],
        sla_calendar_version_id=sla_snapshot["sla_calendar_version_id"],
        sla_calendar_sha256=sla_snapshot["sla_calendar_sha256"],
        sla_timezone=sla_snapshot["sla_timezone"],
        sla_warning_at=sla_snapshot["sla_warning_at"],
        created_at=now,
        updated_at=now,
    )
    session.add(execution)
    session.flush()
    auto = _auto_assignee(
        session, project=project, stage=stage, organisation_id=instance.organisation_id
    )
    if auto is not None:
        # The stage is always assigned to the eligible default; only the notification is suppressed
        # when the same person simply continues (they already know they are working on this project).
        execution.assignee_id = auto.id
        execution.assigned_by_id = actor.user_id
        session.add(
            WorkflowAssignmentHistory(
                organisation_id=instance.organisation_id,
                instance_id=instance.id,
                stage_execution_id=execution.id,
                stage_key=stage.stage_key,
                action=TRANSITION_ASSIGN,
                previous_assignee_id=None,
                assignee_id=auto.id,
                actor_id=actor.user_id,
                reason="Auto-assigned from the project's default assignee.",
                created_at=now,
            )
        )
        if auto.id != previous_assignee:
            _notify_stage_owner(
                session,
                instance=instance,
                stage=stage,
                recipient_id=auto.id,
                actor=actor,
                execution_id=execution.id,
            )
    return execution


def transition_instance(
    session: Session,
    *,
    instance_id: str,
    actor: ActorContext,
    action: str,
    expected_revision: int,
    reason: str = "",
    target_stage_key: str | None = None,
    override_separation_of_duties: bool = False,
    override_reason: str | None = None,
    due_at: datetime | None = None,
) -> dict[str, Any]:
    """Apply one validated transition. Every branch is transactional and audit-trailed."""
    instance = _instance_or_404(session, instance_id, actor)
    _require_instance_visible(session, instance, actor)
    clean_action = (action or "").strip().lower()
    now = _now()

    if instance.status == INSTANCE_COMPLETED:
        raise CatDomainError(
            DiagnosticErrorCode.WORKFLOW_INSTANCE_TERMINAL,
            "This workflow is already completed; a finished run is never reopened in place.",
            http_status=409,
        )
    if instance.status == INSTANCE_CANCELLED:
        raise CatDomainError(
            DiagnosticErrorCode.WORKFLOW_INSTANCE_TERMINAL,
            "This workflow was cancelled.",
            http_status=409,
        )

    version = session.get(WorkflowTemplateVersion, instance.template_version_id)
    if version is None:
        raise CatDomainError(
            DiagnosticErrorCode.WORKFLOW_VERSION_NOT_PUBLISHED,
            "The workflow version referenced by this instance no longer exists.",
            http_status=409,
        )
    stages = _definition_stages(version)
    stage_by_key = _stage_map(stages)
    current_stage = stage_by_key.get(instance.current_stage_key)
    if current_stage is None:
        raise CatDomainError(
            DiagnosticErrorCode.WORKFLOW_TRANSITION_INVALID,
            "The current stage is not part of this instance's definition.",
            http_status=409,
        )
    execution = _active_execution(session, instance)
    before = instance.revision
    project = session.get(Project, instance.project_id)
    if project is None:  # pragma: no cover - FK integrity guarantees this
        raise CatDomainError(
            DiagnosticErrorCode.RESOURCE_NOT_FOUND, "Project not found.", http_status=404
        )

    # ── Governed lifecycle actions ────────────────────────────────────────────
    if clean_action in {"pause", "block", "cancel", "resume"}:
        return _apply_lifecycle_action(
            session,
            instance=instance,
            execution=execution,
            actor=actor,
            action=clean_action,
            reason=reason,
            expected_revision=expected_revision,
            now=now,
        )

    if clean_action not in {"advance", "return", "skip"}:
        raise CatDomainError(
            DiagnosticErrorCode.WORKFLOW_TRANSITION_INVALID,
            f"Unsupported workflow action '{action}'.",
            http_status=400,
            diagnostics={"supported": ["advance", "return", "skip", "pause", "resume", "block", "cancel"]},
        )

    if instance.status in {INSTANCE_PAUSED, INSTANCE_BLOCKED}:
        raise CatDomainError(
            DiagnosticErrorCode.WORKFLOW_TRANSITION_INVALID,
            (
                f"The workflow is {instance.status}. Resume it before advancing, returning or "
                "skipping a stage."
            ),
            http_status=409,
        )
    if execution is None:
        raise CatDomainError(
            DiagnosticErrorCode.WORKFLOW_TRANSITION_INVALID,
            "No active stage execution exists for the current stage.",
            http_status=409,
        )

    # ── Skip ──────────────────────────────────────────────────────────────────
    if clean_action == "skip":
        return _apply_skip(
            session,
            instance=instance,
            execution=execution,
            stage=current_stage,
            stages=stages,
            project=project,
            actor=actor,
            reason=reason,
            expected_revision=expected_revision,
            now=now,
        )

    # ── Return / rework ───────────────────────────────────────────────────────
    if clean_action == "return":
        return _apply_return(
            session,
            instance=instance,
            execution=execution,
            stage=current_stage,
            stages=stages,
            project=project,
            actor=actor,
            reason=reason,
            target_stage_key=target_stage_key,
            expected_revision=expected_revision,
            now=now,
        )

    # ── Advance ───────────────────────────────────────────────────────────────
    # Who may complete this stage, and whether an administrator override is in play. Both override
    # paths (acting on another user's assignment, and reviewing your own authorship) require an
    # explicit flag, a written justification and an admin role, and produce an audit event; neither
    # can be triggered implicitly by simply posting an action.
    override_kinds: list[str] = []
    override_justification: str | None = None
    assigned_to_other = execution.assignee_id is not None and execution.assignee_id != actor.user_id

    if assigned_to_other:
        if not override_separation_of_duties:
            raise CatDomainError(
                DiagnosticErrorCode.AUTHORIZATION_DENIED,
                (
                    f"Stage '{current_stage.display_name}' is assigned to another user. "
                    "Reassign it explicitly (with a reason) rather than acting on it directly."
                ),
                http_status=403,
                recovery_hint=(
                    "A PM can reassign the stage with a written reason; an organisation "
                    "administrator can perform an audited override."
                ),
                diagnostics={"stage_key": current_stage.stage_key},
            )
        if actor.role not in SOD_OVERRIDE_ROLES:
            raise CatDomainError(
                DiagnosticErrorCode.AUTHORIZATION_DENIED,
                "Only an organisation administrator may act on another user's workflow stage.",
                http_status=403,
            )
        override_justification = _clean_reason(
            override_reason or reason,
            field="administrator override justification",
            minimum=10,
        )
        override_kinds.append("assignment")
    elif execution.assignee_id is None and actor.role not in current_stage.responsible_roles:
        raise CatDomainError(
            DiagnosticErrorCode.AUTHORIZATION_DENIED,
            f"Role '{actor.role}' is not responsible for stage '{current_stage.display_name}'.",
            http_status=403,
            diagnostics={"stage_key": current_stage.stage_key, "role": actor.role},
        )

    # Predecessor gates: a declared predecessor must have completed (or been legitimately skipped).
    latest = _latest_by_stage(session, instance.id)
    unsatisfied = [
        key
        for key in current_stage.predecessor_keys
        if key not in latest
        or latest[key].status not in {EXECUTION_COMPLETED, EXECUTION_SKIPPED}
    ]
    if unsatisfied:
        raise CatDomainError(
            DiagnosticErrorCode.WORKFLOW_PREDECESSOR_INCOMPLETE,
            (
                "This stage cannot complete before its predecessor stage(s): "
                + ", ".join(sorted(unsatisfied))
            ),
            http_status=422,
            diagnostics={"unsatisfied_predecessors": sorted(unsatisfied)},
        )

    # Separation of duties for review/approval stages: the author cannot sign off their own work.
    if current_stage.stage_type in REVIEW_LIKE_STAGE_TYPES:
        authors = _author_actor_ids(session, instance, current_stage.sequence)
        if actor.user_id in authors:
            if not override_separation_of_duties:
                raise CatDomainError(
                    DiagnosticErrorCode.WORKFLOW_SOD_VIOLATION,
                    (
                        "You authored the content this stage reviews, so you cannot complete it. "
                        "Reassign the review to an independent user."
                    ),
                    http_status=409,
                    recovery_hint=(
                        "Assign an independent reviewer, or have an administrator perform an "
                        "audited separation-of-duties override with a written reason."
                    ),
                    diagnostics={"stage_key": current_stage.stage_key},
                )
            if actor.role not in SOD_OVERRIDE_ROLES:
                raise CatDomainError(
                    DiagnosticErrorCode.AUTHORIZATION_DENIED,
                    "Only an organisation administrator may override separation of duties.",
                    http_status=403,
                )
            override_justification = _clean_reason(
                override_reason or reason,
                field="separation-of-duties override justification",
                minimum=10,
            )
            if "separation_of_duties" not in override_kinds:
                override_kinds.append("separation_of_duties")

    # Completion criteria: evidence only, never authority over the other gates.
    evidence = gather_project_evidence(
        session, organisation_id=instance.organisation_id, project_id=instance.project_id
    )
    satisfied, refusal_reasons = evaluate_completion_criterion(
        current_stage.completion_criteria, evidence
    )
    if not satisfied:
        raise CatDomainError(
            DiagnosticErrorCode.WORKFLOW_COMPLETION_BLOCKED,
            (
                f"Stage '{current_stage.display_name}' cannot complete yet: "
                + " ".join(refusal_reasons)
            ),
            http_status=422,
            recovery_hint=(
                "Finish the outstanding work through the normal translation, review, QA or "
                "delivery workflow; this stage only reads that evidence."
            ),
            diagnostics={
                "stage_key": current_stage.stage_key,
                "completion_criteria": current_stage.completion_criteria,
                "reasons": refusal_reasons,
                "evidence": evidence.to_dict(),
            },
        )

    execution.status = EXECUTION_COMPLETED
    execution.completed_at = now
    execution.completed_by_id = actor.user_id
    execution.updated_at = now
    previous_due_at = ensure_utc(instance.due_at)
    new_due_at = ensure_utc(due_at)
    if new_due_at is not None:
        # An explicit deadline is an override: it needs a reason and its own provenance row.
        due_reason = _clean_reason(reason, field="due-date override reason", minimum=3)
    if new_due_at is not None:
        instance.due_at = new_due_at

    next_stage = _next_stage(stages, current_stage.stage_key)
    values: dict[str, Any] = {"updated_at": now}
    if next_stage is None:
        values.update(
            status=INSTANCE_COMPLETED,
            completed_at=now,
            current_stage_key=current_stage.stage_key,
        )
    else:
        values.update(status=INSTANCE_ACTIVE, current_stage_key=next_stage.stage_key)

    _guarded_revision_bump(
        session, instance=instance, expected_revision=expected_revision, values=values
    )

    _record_transition(
        session,
        instance=instance,
        execution=execution,
        actor=actor,
        kind=TRANSITION_ADVANCE,
        from_stage_key=current_stage.stage_key,
        to_stage_key=next_stage.stage_key if next_stage is not None else None,
        from_status=instance.status if next_stage is None else INSTANCE_ACTIVE,
        to_status=instance.status,
        reason=(reason.strip()[:2000] or f"Completed '{current_stage.display_name}'."),
        before=before,
        after=instance.revision,
        metadata={
            "completion_criteria": current_stage.completion_criteria,
            "evidence": evidence.to_dict(),
            "completed_stage": current_stage.stage_key,
        },
        created_at=now,
    )

    if new_due_at is not None and new_due_at != previous_due_at:
        _record_transition(
            session,
            instance=instance,
            execution=execution,
            actor=actor,
            kind=TRANSITION_SLA_OVERRIDE,
            from_stage_key=current_stage.stage_key,
            to_stage_key=current_stage.stage_key,
            from_status=INSTANCE_ACTIVE,
            to_status=INSTANCE_ACTIVE,
            reason=due_reason,
            before=before,
            after=instance.revision,
            metadata={
                "previous_due_at": _iso(previous_due_at),
                "due_at": _iso(new_due_at),
            },
            created_at=now,
        )
        record_audit_event(
            session,
            organisation_id=instance.organisation_id,
            project_id=instance.project_id,
            actor_id=actor.user_id,
            action="workflow.sla_override",
            entity_type="workflow_instance",
            entity_id=instance.id,
            summary=(
                f"Deadline overridden to {_iso(new_due_at)} while completing "
                f"'{current_stage.display_name}' on '{project.name}'."
            ),
            metadata={
                "reason": due_reason,
                "previous_due_at": _iso(previous_due_at),
                "due_at": _iso(new_due_at),
                "stage_key": current_stage.stage_key,
            },
        )

    if override_kinds and override_justification:
        execution.override_count = int(execution.override_count or 0) + 1
        execution.updated_at = now
        _record_transition(
            session,
            instance=instance,
            execution=execution,
            actor=actor,
            kind=TRANSITION_SOD_OVERRIDE,
            from_stage_key=current_stage.stage_key,
            to_stage_key=current_stage.stage_key,
            from_status=INSTANCE_ACTIVE,
            to_status=INSTANCE_ACTIVE,
            reason=override_justification,
            before=before,
            after=instance.revision,
            metadata={"overrides": sorted(override_kinds)},
            created_at=now,
        )
        record_audit_event(
            session,
            organisation_id=instance.organisation_id,
            project_id=instance.project_id,
            actor_id=actor.user_id,
            action="workflow.sod_override",
            entity_type="workflow_instance",
            entity_id=instance.id,
            summary=(
                f"Administrator override ({', '.join(sorted(override_kinds))}) completing "
                f"'{current_stage.display_name}' on '{project.name}'."
            ),
            metadata={
                "reason": override_justification,
                "stage_key": current_stage.stage_key,
                "overrides": sorted(override_kinds),
            },
        )

    if next_stage is not None:
        _enter_stage(
            session,
            instance=instance,
            project=project,
            stage=next_stage,
            attempt=1,
            actor=actor,
            now=now,
            previous_assignee=execution.assignee_id,
        )
        record_audit_event(
            session,
            organisation_id=instance.organisation_id,
            project_id=instance.project_id,
            actor_id=actor.user_id,
            action="workflow.stage_completed",
            entity_type="workflow_instance",
            entity_id=instance.id,
            summary=(
                f"Completed '{current_stage.display_name}' and entered "
                f"'{next_stage.display_name}' on '{project.name}'."
            ),
            metadata={
                "from_stage": current_stage.stage_key,
                "to_stage": next_stage.stage_key,
                "instance_revision": instance.revision,
            },
        )
        # Phase 25 — `workflow.transition_completed`, in the same transaction as the transition itself.
        # Emitted only on this branch, where a stage was completed and the instance moved to the *next* one:
        # pause/resume/block/cancel change the status without moving a stage, and the terminal case below completes
        # the workflow rather than transitioning to another stage.
        publish_workflow_transition_completed(
            session,
            organisation_id=instance.organisation_id,
            instance_id=instance.id,
            project_id=instance.project_id,
            from_stage=current_stage.stage_key,
            to_stage=next_stage.stage_key,
        )
    else:
        session.execute(
            update(WorkflowStageExecution)
            .where(WorkflowStageExecution.instance_id == instance.id)
            .values(updated_at=now)
        )
        emit_org_notification(
            session,
            organisation_id=instance.organisation_id,
            recipient_user_id=project.created_by or project.project_manager_id,
            kind="workflow_completed",
            title=f"Workflow completed: {project.name}",
            body=f"All stages of '{instance.current_stage_key}' sequence finished.",
            link_path=f"/workflows/instances/{instance.id}",
        )
        record_audit_event(
            session,
            organisation_id=instance.organisation_id,
            project_id=instance.project_id,
            actor_id=actor.user_id,
            action="workflow.completed",
            entity_type="workflow_instance",
            entity_id=instance.id,
            summary=f"Workflow for '{project.name}' completed at stage '{current_stage.display_name}'.",
            metadata={"instance_revision": instance.revision, "rework_count": instance.rework_count},
        )

    session.commit()
    return instance_payload(session, instance=instance)


def _apply_lifecycle_action(
    session: Session,
    *,
    instance: WorkflowInstance,
    execution: WorkflowStageExecution | None,
    actor: ActorContext,
    action: str,
    reason: str,
    expected_revision: int,
    now: datetime,
) -> dict[str, Any]:
    """pause / resume / block / cancel. All are manager-only and require a written reason."""
    _require_manager(actor, f"'{action}' a workflow")
    before = instance.revision
    from_status = instance.status
    kind = {
        "pause": TRANSITION_PAUSE,
        "resume": TRANSITION_RESUME,
        "block": TRANSITION_BLOCK,
        "cancel": TRANSITION_CANCEL,
    }[action]

    def _finalize_open_pause() -> int:
        """Close an open pause interval exactly once: wall-clock total + business-time credit.

        Returns the wall-clock delta so the caller can persist ``paused_total_seconds`` and the
        attempt's ``paused_seconds`` in the same revision bump that clears ``paused_at``. Clearing
        ``paused_at`` is what makes a second finalisation impossible; the business credit is measured
        against the *pinned* calendar version and stored separately
        (``sla_paused_business_seconds``), never added to the wall-clock total.
        """
        paused_at_value = ensure_utc(instance.paused_at)
        if instance.status != INSTANCE_PAUSED or paused_at_value is None:
            return 0
        delta = max(0, int((now - paused_at_value).total_seconds()))
        sla_service.accumulate_pause_credit(
            session, execution=execution, started_at=paused_at_value, ended_at=now
        )
        if execution is not None and delta:
            execution.paused_seconds = int(execution.paused_seconds or 0) + delta
            execution.updated_at = now
        return delta

    if action == "pause":
        clean = _clean_reason(reason, field="pause reason")
        if instance.status != INSTANCE_ACTIVE:
            raise CatDomainError(
                DiagnosticErrorCode.WORKFLOW_TRANSITION_INVALID,
                f"Only an active workflow can be paused (current status: {instance.status}).",
                http_status=409,
            )
        _guarded_revision_bump(
            session,
            instance=instance,
            expected_revision=expected_revision,
            values={
                "status": INSTANCE_PAUSED,
                "paused_at": now,
                "paused_reason": clean,
                "updated_at": now,
            },
        )
    elif action == "resume":
        if instance.status not in {INSTANCE_PAUSED, INSTANCE_BLOCKED}:
            raise CatDomainError(
                DiagnosticErrorCode.WORKFLOW_TRANSITION_INVALID,
                f"Only a paused or blocked workflow can be resumed (current: {instance.status}).",
                http_status=409,
            )
        # Only a *paused* interval is credited; resuming a blocked run credits nothing, because
        # blocked time counts toward the SLA exactly as it did in Phase 17.
        paused_delta = _finalize_open_pause() if instance.status == INSTANCE_PAUSED else 0
        _guarded_revision_bump(
            session,
            instance=instance,
            expected_revision=expected_revision,
            values={
                "status": INSTANCE_ACTIVE,
                "paused_at": None,
                "paused_reason": "",
                "blocked_reason": "",
                "paused_total_seconds": int(instance.paused_total_seconds or 0) + paused_delta,
                "updated_at": now,
            },
        )
    elif action == "block":
        clean = _clean_reason(reason, field="blocked reason")
        if instance.status not in {INSTANCE_ACTIVE, INSTANCE_PAUSED}:
            raise CatDomainError(
                DiagnosticErrorCode.WORKFLOW_TRANSITION_INVALID,
                f"A {instance.status} workflow cannot be blocked.",
                http_status=409,
            )
        # Paused -> blocked: close the pause interval at the block instant. The blocked period then
        # counts toward the SLA (Phase 17 rule: only paused time is credited, never blocked time).
        paused_delta = _finalize_open_pause()
        _guarded_revision_bump(
            session,
            instance=instance,
            expected_revision=expected_revision,
            values={
                "status": INSTANCE_BLOCKED,
                "blocked_reason": clean,
                "paused_at": None,
                "paused_total_seconds": int(instance.paused_total_seconds or 0) + paused_delta,
                "updated_at": now,
            },
        )
    else:  # cancel
        clean = _clean_reason(reason, field="cancellation reason")
        paused_delta = _finalize_open_pause()
        _guarded_revision_bump(
            session,
            instance=instance,
            expected_revision=expected_revision,
            values={
                "status": INSTANCE_CANCELLED,
                "cancelled_reason": clean,
                "cancelled_at": now,
                "paused_at": None,
                "paused_total_seconds": int(instance.paused_total_seconds or 0) + paused_delta,
                "updated_at": now,
            },
        )
        if execution is not None and execution.status in {EXECUTION_PENDING, EXECUTION_ACTIVE}:
            # The attempt is closed, not deleted: cancelling must not erase who was working on it.
            execution.status = EXECUTION_RETURNED
            execution.returned_at = now
            execution.returned_by_id = actor.user_id
            execution.return_reason = f"Workflow cancelled: {clean}"[:4000]
            execution.updated_at = now

    verb = {
        "pause": "paused",
        "resume": "resumed",
        "block": "blocked",
        "cancel": "cancelled",
    }[action]
    _record_transition(
        session,
        instance=instance,
        execution=execution,
        actor=actor,
        kind=kind,
        from_stage_key=instance.current_stage_key,
        to_stage_key=instance.current_stage_key,
        from_status=from_status,
        to_status=instance.status,
        reason=(reason.strip()[:2000] or f"Workflow {verb}."),
        before=before,
        after=instance.revision,
        created_at=now,
    )
    record_audit_event(
        session,
        organisation_id=instance.organisation_id,
        project_id=instance.project_id,
        actor_id=actor.user_id,
        action=f"workflow.{action}",
        entity_type="workflow_instance",
        entity_id=instance.id,
        summary=f"Workflow {verb} at stage '{instance.current_stage_key}'.",
        metadata={
            "reason": (reason or "").strip()[:1000],
            "instance_revision": instance.revision,
            "previous_status": from_status,
        },
    )
    session.commit()
    return instance_payload(session, instance=instance)


def _apply_skip(
    session: Session,
    *,
    instance: WorkflowInstance,
    execution: WorkflowStageExecution,
    stage: StageDefinition,
    stages: Sequence[StageDefinition],
    project: Project,
    actor: ActorContext,
    reason: str,
    expected_revision: int,
    now: datetime,
) -> dict[str, Any]:
    _require_internal_actor(actor)
    if not stage.allow_skip:
        raise CatDomainError(
            DiagnosticErrorCode.WORKFLOW_SKIP_NOT_AUTHORIZED,
            f"Stage '{stage.display_name}' is mandatory and cannot be skipped.",
            http_status=409,
        )
    # Defence in depth: a definition published before the type rule existed (or edited outside the
    # API) must still not let anyone skip an independent-review, QA or approval control.
    if stage.stage_type in PROTECTED_STAGE_TYPES:
        raise CatDomainError(
            DiagnosticErrorCode.WORKFLOW_SKIP_BLOCKED,
            (
                f"Stage '{stage.display_name}' is a {stage.stage_type} control stage and cannot be "
                "skipped. Record the decision through the review, QA or approval workflow that owns "
                "that gate."
            ),
            http_status=409,
            recovery_hint=(
                "Complete the control through the subsystem that owns it; a workflow skip never "
                "substitutes for an independent review, QA resolution or approval."
            ),
            diagnostics={
                "stage_key": stage.stage_key,
                "stage_type": stage.stage_type,
                "protected_stage_types": sorted(PROTECTED_STAGE_TYPES),
            },
        )
    authorized = set(stage.skip_authorized_roles or DEFAULT_OVERRIDE_ROLES)
    if actor.role not in authorized:
        raise CatDomainError(
            DiagnosticErrorCode.WORKFLOW_SKIP_NOT_AUTHORIZED,
            (
                f"Role '{actor.role}' may not skip '{stage.display_name}'. "
                f"Authorized roles: {', '.join(sorted(authorized))}."
            ),
            http_status=403,
        )
    clean = _clean_reason(reason, field="skip reason")

    # A skip is a process shortcut, never a way to produce gate evidence. When the stage carries an
    # evidence-backed criterion (reviewed segments, blocking QA, document approval, delivery
    # release), the skip is only permitted once that evidence already exists.
    evidence = gather_project_evidence(
        session, organisation_id=instance.organisation_id, project_id=instance.project_id
    )
    skip_evidence: dict[str, Any] | None = None
    if stage.completion_criteria in EVIDENCE_COMPLETION_CRITERIA:
        satisfied, refusal_reasons = evaluate_completion_criterion(
            stage.completion_criteria, evidence
        )
        if not satisfied:
            raise CatDomainError(
                DiagnosticErrorCode.WORKFLOW_SKIP_BLOCKED,
                (
                    f"Stage '{stage.display_name}' cannot be skipped while its completion evidence "
                    "is unmet: " + " ".join(refusal_reasons)
                ),
                http_status=422,
                recovery_hint=(
                    "Finish the outstanding work through the normal translation, review, QA or "
                    "delivery workflow, then advance the stage instead of skipping it."
                ),
                diagnostics={
                    "stage_key": stage.stage_key,
                    "stage_type": stage.stage_type,
                    "completion_criteria": stage.completion_criteria,
                    "reasons": refusal_reasons,
                    "evidence": evidence.to_dict(),
                },
            )
        skip_evidence = evidence.to_dict()
    elif stage.completion_criteria != CRITERION_MANUAL:  # pragma: no cover - defensive
        raise CatDomainError(
            DiagnosticErrorCode.WORKFLOW_SKIP_BLOCKED,
            f"Unknown completion criterion {stage.completion_criteria!r} on a skippable stage.",
            http_status=409,
        )

    before = instance.revision
    execution.status = EXECUTION_SKIPPED
    execution.completed_at = now
    execution.skipped_by_id = actor.user_id
    execution.skip_reason = clean
    execution.updated_at = now

    previous_stage = next((s for s in stages if s.sequence == stage.sequence - 1), None)
    next_stage = _next_stage(stages, stage.stage_key)
    values: dict[str, Any] = {"updated_at": now}
    if next_stage is None:
        values.update(
            status=INSTANCE_COMPLETED, completed_at=now, current_stage_key=stage.stage_key
        )
    else:
        values.update(current_stage_key=next_stage.stage_key)

    _guarded_revision_bump(
        session, instance=instance, expected_revision=expected_revision, values=values
    )
    _record_transition(
        session,
        instance=instance,
        execution=execution,
        actor=actor,
        kind=TRANSITION_SKIP,
        from_stage_key=stage.stage_key,
        to_stage_key=next_stage.stage_key if next_stage is not None else None,
        from_status=INSTANCE_ACTIVE,
        to_status=instance.status,
        reason=clean,
        before=before,
        after=instance.revision,
        metadata={
            "skipped_stage": stage.stage_key,
            "stage_type": stage.stage_type,
            "completion_criteria": stage.completion_criteria,
            "evidence": skip_evidence,
        },
        created_at=now,
    )
    if next_stage is not None:
        _enter_stage(
            session,
            instance=instance,
            project=project,
            stage=next_stage,
            attempt=1,
            actor=actor,
            now=now,
        )
    record_audit_event(
        session,
        organisation_id=instance.organisation_id,
        project_id=instance.project_id,
        actor_id=actor.user_id,
        action="workflow.stage_skipped",
        entity_type="workflow_instance",
        entity_id=instance.id,
        summary=f"Skipped stage '{stage.display_name}' on '{project.name}' with authorization.",
        metadata={
            "stage_key": stage.stage_key,
            "stage_type": stage.stage_type,
            "completion_criteria": stage.completion_criteria,
            "reason": clean,
            "previous_stage": previous_stage.stage_key if previous_stage else None,
            "instance_revision": instance.revision,
        },
    )
    session.commit()
    return instance_payload(session, instance=instance)


def _apply_return(
    session: Session,
    *,
    instance: WorkflowInstance,
    execution: WorkflowStageExecution,
    stage: StageDefinition,
    stages: Sequence[StageDefinition],
    project: Project,
    actor: ActorContext,
    reason: str,
    target_stage_key: str | None,
    expected_revision: int,
    now: datetime,
) -> dict[str, Any]:
    _require_stage_actor(actor=actor, stage=stage, execution=execution)
    clean = _clean_reason(reason, field="return reason")

    stage_by_key = _stage_map(stages)
    candidate_keys: list[str] = []
    if target_stage_key:
        candidate_keys = [target_stage_key]
    elif stage.rework_target_key:
        candidate_keys = [stage.rework_target_key]
    else:
        candidate_keys = [s.stage_key for s in _earlier_stages(stages, stage.stage_key)][::-1][:1]
    if not candidate_keys:
        raise CatDomainError(
            DiagnosticErrorCode.WORKFLOW_TRANSITION_INVALID,
            f"Stage '{stage.display_name}' has no earlier stage to return work to.",
            http_status=409,
        )
    target_key = candidate_keys[0]
    target_stage = stage_by_key.get(target_key)
    if target_stage is None:
        raise CatDomainError(
            DiagnosticErrorCode.WORKFLOW_TRANSITION_INVALID,
            f"Unknown target stage '{target_key}'.",
            http_status=422,
        )
    if target_stage.sequence >= stage.sequence:
        raise CatDomainError(
            DiagnosticErrorCode.WORKFLOW_TRANSITION_INVALID,
            "Work can only be returned to an earlier stage.",
            http_status=422,
        )

    before = instance.revision
    execution.status = EXECUTION_RETURNED
    execution.returned_at = now
    execution.returned_by_id = actor.user_id
    execution.return_reason = clean
    execution.updated_at = now
    latest = _latest_by_stage(session, instance.id)
    next_attempt = (latest[target_key].attempt if target_key in latest else 0) + 1

    _guarded_revision_bump(
        session,
        instance=instance,
        expected_revision=expected_revision,
        values={
            "current_stage_key": target_key,
            "rework_count": int(instance.rework_count or 0) + 1,
            "updated_at": now,
        },
    )
    _record_transition(
        session,
        instance=instance,
        execution=execution,
        actor=actor,
        kind=TRANSITION_RETURN,
        from_stage_key=stage.stage_key,
        to_stage_key=target_key,
        from_status=INSTANCE_ACTIVE,
        to_status=INSTANCE_ACTIVE,
        reason=clean,
        before=before,
        after=instance.revision,
        metadata={"returned_stage": stage.stage_key, "target_attempt": next_attempt},
        created_at=now,
    )
    _enter_stage(
        session,
        instance=instance,
        project=project,
        stage=target_stage,
        attempt=next_attempt,
        actor=actor,
        now=now,
    )
    record_audit_event(
        session,
        organisation_id=instance.organisation_id,
        project_id=instance.project_id,
        actor_id=actor.user_id,
        action="workflow.returned_for_rework",
        entity_type="workflow_instance",
        entity_id=instance.id,
        summary=(
            f"Returned '{stage.display_name}' to '{target_stage.display_name}' on "
            f"'{project.name}' (rework #{instance.rework_count})."
        ),
        metadata={
            "from_stage": stage.stage_key,
            "to_stage": target_key,
            "reason": clean,
            "attempt": next_attempt,
            "rework_count": instance.rework_count,
        },
    )
    session.commit()
    return instance_payload(session, instance=instance)


# ══════════════════════════════════════════════════════════════════════════════
# Assignment
# ══════════════════════════════════════════════════════════════════════════════


def assign_stage(
    session: Session,
    *,
    instance_id: str,
    actor: ActorContext,
    assignee_id: str | None,
    reason: str = "",
    stage_key: str | None = None,
    expected_revision: int,
    override_separation_of_duties: bool = False,
) -> dict[str, Any]:
    """Assign, reassign or unassign the current (or a named) stage, with reason and audit trail.

    Assignment is a workflow mutation like any other: the caller must state the revision it read, and
    the write is applied under a compare-and-set guard *before* any assignment history, transition,
    notification or audit row is created. A stale revision therefore returns 409 with nothing written.
    """
    instance = _instance_or_404(session, instance_id, actor)
    _require_manager(actor, "assign workflow stage work")
    if expected_revision is None:  # pragma: no cover - the API schema already requires it
        raise CatDomainError(
            DiagnosticErrorCode.WORKFLOW_CONCURRENCY_CONFLICT,
            "expected_revision is required to change a stage assignment.",
            http_status=409,
            recovery_hint="Reload the workflow and send the revision you are acting on.",
        )
    if instance.status in {INSTANCE_COMPLETED, INSTANCE_CANCELLED}:
        raise CatDomainError(
            DiagnosticErrorCode.WORKFLOW_INSTANCE_TERMINAL,
            "A finished workflow cannot be reassigned.",
            http_status=409,
        )
    version = session.get(WorkflowTemplateVersion, instance.template_version_id)
    assert version is not None
    stages = _definition_stages(version)
    stage_by_key = _stage_map(stages)
    key = stage_key or instance.current_stage_key
    stage = stage_by_key.get(key)
    if stage is None:
        raise CatDomainError(
            DiagnosticErrorCode.WORKFLOW_ASSIGNMENT_INVALID,
            f"Unknown stage '{key}' for this workflow instance.",
            http_status=422,
        )
    executions = session.scalars(
        select(WorkflowStageExecution)
        .where(
            WorkflowStageExecution.instance_id == instance.id,
            WorkflowStageExecution.stage_key == key,
        )
        .order_by(WorkflowStageExecution.attempt.desc())
    ).all()
    if not executions:
        raise CatDomainError(
            DiagnosticErrorCode.WORKFLOW_ASSIGNMENT_INVALID,
            f"Stage '{stage.display_name}' has not been entered yet; it cannot be assigned.",
            http_status=409,
        )
    execution = executions[0]
    previous_assignee = execution.assignee_id
    #: True only when *this* assignment puts an author on a review/approval stage they authored and
    #: an administrator has explicitly authorized the exception. A cumulative ``override_count`` left
    #: by an earlier operation never implies an override for a later one.
    sod_override_applied = False
    sod_override_target: str | None = None

    if assignee_id:
        try:
            user = validate_org_user_assignment(
                session,
                assignee_id,
                organisation_id=actor.organisation_id,
                allowed_roles=set(stage.responsible_roles),
                field_label=f"the '{stage.display_name}' stage assignee",
            )
        except CatDomainError as exc:
            raise CatDomainError(
                DiagnosticErrorCode.WORKFLOW_ASSIGNMENT_INVALID,
                exc.message,
                http_status=exc.http_status,
                diagnostics=exc.diagnostics,
            ) from exc
        if user is None:  # pragma: no cover - guarded by assignee_id truthiness
            raise CatDomainError(
                DiagnosticErrorCode.WORKFLOW_ASSIGNMENT_INVALID,
                "A valid assignee is required.",
                http_status=422,
            )
        # Separation of duties: a reviewer must not be the author of the content under review.
        if stage.stage_type in REVIEW_LIKE_STAGE_TYPES:
            authors = _author_actor_ids(session, instance, stage.sequence)
            if user.id in authors:
                if not override_separation_of_duties:
                    raise CatDomainError(
                        DiagnosticErrorCode.WORKFLOW_SOD_VIOLATION,
                        (
                            f"{user.display_name} authored the content that "
                            f"'{stage.display_name}' must review independently."
                        ),
                        http_status=409,
                        diagnostics={"stage_key": stage.stage_key, "assignee_id": user.id},
                    )
                if actor.role not in SOD_OVERRIDE_ROLES:
                    raise CatDomainError(
                        DiagnosticErrorCode.AUTHORIZATION_DENIED,
                        "Only an organisation administrator may override separation of duties.",
                        http_status=403,
                    )
                _clean_reason(reason, field="separation-of-duties override justification", minimum=10)
                sod_override_applied = True
                sod_override_target = user.id

    action = TRANSITION_UNASSIGN if not assignee_id else (
        TRANSITION_REASSIGN if previous_assignee else TRANSITION_ASSIGN
    )
    if action in {TRANSITION_REASSIGN, TRANSITION_UNASSIGN} and previous_assignee:
        _clean_reason(reason, field="reassignment reason")

    # Concurrency first: everything above is validation only, so a stale revision can be refused
    # before this call writes a single history, transition, notification or audit row.
    before = instance.revision
    now = _now()
    _guarded_revision_bump(
        session,
        instance=instance,
        expected_revision=expected_revision,
        values={"updated_at": now},
    )
    if sod_override_applied:
        execution.override_count = int(execution.override_count or 0) + 1
        record_audit_event(
            session,
            organisation_id=instance.organisation_id,
            project_id=instance.project_id,
            actor_id=actor.user_id,
            action="workflow.sod_override",
            entity_type="workflow_stage_execution",
            entity_id=execution.id,
            summary=(
                f"Separation-of-duties override: {sod_override_target} assigned to review their own "
                f"content at '{stage.display_name}'."
            ),
            metadata={
                "reason": reason.strip()[:1000],
                "stage_key": stage.stage_key,
                "previous_assignee_id": previous_assignee,
                "assignee_id": sod_override_target,
                "instance_revision": instance.revision,
            },
        )
        # The independence exception is part of the instance's own provenance, not only the audit log.
        _record_transition(
            session,
            instance=instance,
            execution=execution,
            actor=actor,
            kind=TRANSITION_SOD_OVERRIDE,
            from_stage_key=key,
            to_stage_key=key,
            from_status=instance.status,
            to_status=instance.status,
            reason=reason.strip()[:2000],
            before=before,
            after=instance.revision,
            metadata={"overrides": ["separation_of_duties"], "assignee_id": assignee_id},
            created_at=now,
        )
    execution.assignee_id = assignee_id or None
    execution.assigned_by_id = actor.user_id
    execution.updated_at = now
    session.add(
        WorkflowAssignmentHistory(
            organisation_id=instance.organisation_id,
            instance_id=instance.id,
            stage_execution_id=execution.id,
            stage_key=key,
            action=action,
            previous_assignee_id=previous_assignee,
            assignee_id=assignee_id or None,
            actor_id=actor.user_id,
            reason=(reason.strip()[:2000]),
            created_at=now,
        )
    )
    _record_transition(
        session,
        instance=instance,
        execution=execution,
        actor=actor,
        kind=action,
        from_stage_key=key,
        to_stage_key=key,
        from_status=instance.status,
        to_status=instance.status,
        reason=(reason.strip()[:2000] or f"{action.title()} of stage '{stage.stage_key}'."),
        before=before,
        after=instance.revision,
        metadata={"previous_assignee_id": previous_assignee, "assignee_id": assignee_id},
        created_at=now,
    )
    _notify_stage_owner(
        session,
        instance=instance,
        stage=stage,
        recipient_id=assignee_id,
        actor=actor,
        execution_id=execution.id,
        # A second and later assignment of the same stage attempt is a *reassignment*: the recipient
        # can prefer one without the other, and the retention/keying stays distinct.
        kind=(
            "workflow_stage_assigned"
            if action == TRANSITION_ASSIGN
            else "workflow_stage_reassigned"
        ),
    )
    record_audit_event(
        session,
        organisation_id=instance.organisation_id,
        project_id=instance.project_id,
        actor_id=actor.user_id,
        action=f"workflow.assignment_{action}",
        entity_type="workflow_stage_execution",
        entity_id=execution.id,
        summary=(
            f"{action.title()} on stage '{stage.display_name}': "
            f"{previous_assignee or 'unassigned'} → {assignee_id or 'unassigned'}."
        ),
        metadata={
            "stage_key": key,
            "previous_assignee_id": previous_assignee,
            "assignee_id": assignee_id,
            "reason": reason.strip()[:1000],
        },
    )
    session.commit()
    return instance_payload(session, instance=instance)


# ══════════════════════════════════════════════════════════════════════════════
# Personal queue and eligible assignees
# ══════════════════════════════════════════════════════════════════════════════


def my_stage_tasks(
    session: Session,
    *,
    actor: ActorContext,
    include_completed: bool = False,
    page: int = 1,
    page_size: int = DEFAULT_PAGE_SIZE,
) -> dict[str, Any]:
    """The current user's active stage assignments (translator/reviewer/PM/QA alike)."""
    _require_internal_actor(actor)
    page, page_size = _pagination(page, page_size)
    now = _now()
    stmt = (
        select(WorkflowStageExecution, WorkflowInstance)
        .join(WorkflowInstance, WorkflowInstance.id == WorkflowStageExecution.instance_id)
        .where(
            WorkflowStageExecution.organisation_id == actor.organisation_id,
            WorkflowStageExecution.assignee_id == actor.user_id,
            WorkflowInstance.current_stage_key == WorkflowStageExecution.stage_key,
            WorkflowInstance.status.in_(tuple(LIVE_INSTANCE_STATUSES)),
        )
    )
    if not include_completed:
        stmt = stmt.where(
            WorkflowStageExecution.status.in_((EXECUTION_ACTIVE, EXECUTION_PENDING))
        )
    rows = session.execute(
        stmt.order_by(WorkflowInstance.updated_at.desc(), WorkflowInstance.id.asc())
    ).all()
    project_ids = {instance.project_id for _execution, instance in rows}
    projects = (
        {
            p.id: p
            for p in session.scalars(
                select(Project).where(
                    Project.id.in_(project_ids),
                    Project.organisation_id == actor.organisation_id,
                )
            ).all()
        }
        if project_ids
        else {}
    )
    items: list[dict[str, Any]] = []
    for execution, instance in rows:
        version = session.get(WorkflowTemplateVersion, instance.template_version_id)
        stages = _stage_map(_definition_stages(version)) if version is not None else {}
        stage = stages.get(execution.stage_key)
        project = projects.get(instance.project_id)
        task_eval = sla_service.evaluate_execution(
            session,
            execution=execution,
            stage_target_minutes=stage.sla_target_minutes if stage is not None else None,
            stage_warning_pct=stage.sla_warning_pct if stage is not None else 75,
            now=now,
            instance=instance,
        )
        task_sla = {
            "sla_state": task_eval["state"],
            "sla_mode": task_eval["mode"],
            "sla_timezone": task_eval.get("timezone"),
            "sla_paused_business_seconds": task_eval["sla_paused_business_seconds"],
            "sla_pause_credit": task_eval["pause_credit"],
            "sla_due_at": task_eval["due_at"],
        }
        items.append(
            {
                "instance_id": instance.id,
                "project_id": instance.project_id,
                "project_name": project.name if project is not None else None,
                "stage_key": execution.stage_key,
                "stage_name": stage.display_name if stage is not None else execution.stage_key,
                "stage_type": stage.stage_type if stage is not None else "custom",
                "execution_status": execution.status,
                "instance_status": instance.status,
                "can_advance_roles": list(stage.responsible_roles) if stage is not None else [],
                # One evaluation engine for every surface: business-hours aware and pause-aware.
                **task_sla,
                "due_at": _iso(_parse_iso(task_eval["due_at"]) or ensure_utc(execution.due_at)),
                "revision": instance.revision,
                "updated_at": _iso(ensure_utc(instance.updated_at)),
            }
        )
    total = len(items)
    start = (page - 1) * page_size
    return {
        "items": items[start : start + page_size],
        "pagination": {
            "page": page,
            "page_size": page_size,
            "total": total,
            "total_pages": ((total + page_size - 1) // page_size) if total else 0,
        },
    }


def list_eligible_assignees(
    session: Session, *, actor: ActorContext, roles: Sequence[str] | None = None
) -> dict[str, Any]:
    """Active members of this organisation whose role may be assigned workflow stage work."""
    _require_manager(actor, "list eligible workflow assignees")
    allowed = {str(role) for role in (roles or []) if role} or {
        "translator",
        "reviewer",
        "pm",
        "admin",
    }
    rows = session.scalars(
        select(User)
        .where(
            User.organisation_id == actor.organisation_id,
            User.is_active.is_(True),
            User.role.in_(sorted(allowed)),
        )
        .order_by(User.display_name.asc(), User.id.asc())
    ).all()
    return {
        "items": [
            {"id": user.id, "display_name": user.display_name, "role": user.role}
            for user in rows
            if user.role != ROLE_CLIENT
        ]
    }


# ══════════════════════════════════════════════════════════════════════════════
# History
# ══════════════════════════════════════════════════════════════════════════════


def list_instance_history(
    session: Session,
    *,
    instance_id: str,
    actor: ActorContext,
    page: int = 1,
    page_size: int = DEFAULT_PAGE_SIZE,
) -> dict[str, Any]:
    instance = _instance_or_404(session, instance_id, actor)
    _require_instance_visible(session, instance, actor)
    page, page_size = _pagination(page, page_size)
    names = _user_names(session, instance.organisation_id)

    transitions = session.scalars(
        select(WorkflowTransition)
        .where(WorkflowTransition.instance_id == instance.id)
        .order_by(WorkflowTransition.created_at.asc(), WorkflowTransition.id.asc())
    ).all()
    assignments = session.scalars(
        select(WorkflowAssignmentHistory)
        .where(WorkflowAssignmentHistory.instance_id == instance.id)
        .order_by(WorkflowAssignmentHistory.created_at.asc(), WorkflowAssignmentHistory.id.asc())
    ).all()

    entries: list[dict[str, Any]] = []
    for row in transitions:
        entries.append(
            {
                "kind": "transition",
                "id": row.id,
                "action": row.kind,
                "stage_key": row.to_stage_key or row.from_stage_key,
                "from_stage_key": row.from_stage_key,
                "to_stage_key": row.to_stage_key,
                "from_status": row.from_status,
                "to_status": row.to_status,
                "actor_id": row.actor_id,
                "actor_name": names.get(row.actor_id or "", "System"),
                "actor_role": row.actor_role,
                "reason": row.reason,
                "revision_before": row.instance_revision_before,
                "revision_after": row.instance_revision_after,
                "created_at": _iso(ensure_utc(row.created_at)),
            }
        )
    for row in assignments:
        entries.append(
            {
                "kind": "assignment",
                "id": row.id,
                "action": row.action,
                "stage_key": row.stage_key,
                "previous_assignee_id": row.previous_assignee_id,
                "previous_assignee_name": names.get(row.previous_assignee_id or ""),
                "assignee_id": row.assignee_id,
                "assignee_name": names.get(row.assignee_id or ""),
                "actor_id": row.actor_id,
                "actor_name": names.get(row.actor_id or "", "System"),
                "reason": row.reason,
                "created_at": _iso(ensure_utc(row.created_at)),
            }
        )
    entries.sort(key=lambda item: (item["created_at"] or "", item["id"]))
    total = len(entries)
    start = (page - 1) * page_size
    return {
        "instance_id": instance.id,
        "items": entries[start : start + page_size],
        "pagination": {
            "page": page,
            "page_size": page_size,
            "total": total,
            "total_pages": ((total + page_size - 1) // page_size) if total else 0,
        },
    }


# ══════════════════════════════════════════════════════════════════════════════
# Operations dashboard
# ══════════════════════════════════════════════════════════════════════════════


def _base_scope(actor: ActorContext) -> list[Any]:
    return [
        WorkflowInstance.organisation_id == actor.organisation_id,
        WorkflowInstance.status.in_(tuple(LIVE_INSTANCE_STATUSES)),
    ]


def operations_dashboard(
    session: Session,
    *,
    actor: ActorContext,
    scope: str = "all",
    project_id: str | None = None,
    stage_key: str | None = None,
    assignee_id: str | None = None,
    template_id: str | None = None,
    page: int = 1,
    page_size: int = DEFAULT_PAGE_SIZE,
) -> dict[str, Any]:
    """PM/admin operations view.

    Aggregates live instances only, and never returns segment text, notes or any other
    translation content. Scope filters that depend on the *computed* SLA state (`overdue`,
    `warning`) are applied over a tenant-bounded, capped set, and the response says so.
    """
    _require_manager(actor, "read the workflow operations dashboard")
    page, page_size = _pagination(page, page_size)
    now = _now()
    names = _user_names(session, actor.organisation_id)

    stmt = select(WorkflowInstance).where(*_base_scope(actor))
    if project_id:
        stmt = stmt.where(WorkflowInstance.project_id == project_id)
    if stage_key:
        stmt = stmt.where(WorkflowInstance.current_stage_key == stage_key)
    if template_id:
        stmt = stmt.where(WorkflowInstance.template_id == template_id)
    total_live = int(
        session.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0
    )
    instances = session.scalars(
        stmt.order_by(WorkflowInstance.updated_at.desc(), WorkflowInstance.id.asc()).limit(
            MAX_LIVE_INSTANCES
        )
    ).all()
    truncated = total_live > len(instances)

    executions_by_instance: dict[str, dict[str, WorkflowStageExecution]] = {}
    if instances:
        for execution in session.scalars(
            select(WorkflowStageExecution).where(
                WorkflowStageExecution.instance_id.in_([i.id for i in instances])
            )
        ).all():
            per_instance = executions_by_instance.setdefault(execution.instance_id, {})
            bucket = per_instance.setdefault(execution.stage_key, execution)
            if execution.attempt > bucket.attempt:
                per_instance[execution.stage_key] = execution

    versions: dict[str, WorkflowTemplateVersion] = {}
    stage_cache: dict[str, dict[str, StageDefinition]] = {}
    for instance in instances:
        if instance.template_version_id not in versions:
            version = session.get(WorkflowTemplateVersion, instance.template_version_id)
            if version is not None:
                versions[instance.template_version_id] = version
                stage_cache[instance.template_version_id] = _stage_map(_definition_stages(version))

    both = {
        p.id: p
        for p in session.scalars(
            select(Project).where(
                Project.id.in_({i.project_id for i in instances}),
                Project.organisation_id == actor.organisation_id,
            )
        ).all()
    } if instances else {}
    templates = {
        t.id: t
        for t in session.scalars(
            select(WorkflowTemplate).where(
                WorkflowTemplate.id.in_({i.template_id for i in instances}),
                WorkflowTemplate.organisation_id == actor.organisation_id,
            )
        ).all()
    } if instances else {}

    items: list[dict[str, Any]] = []
    for instance in instances:
        stage = stage_cache.get(instance.template_version_id, {}).get(instance.current_stage_key)
        execution = executions_by_instance.get(instance.id, {}).get(instance.current_stage_key)
        target = execution.sla_target_minutes if execution is not None else (
            stage.sla_target_minutes if stage is not None else None
        )
        warning_pct = (
            execution.sla_warning_pct if execution is not None else (
                stage.sla_warning_pct if stage is not None else 75
            )
        )
        if execution is not None:
            # Business-hours aware when the attempt snapshotted a calendar; identical to Phase 17
            # (wall clock) when it did not.
            sla_eval = sla_service.evaluate_execution(
                session,
                execution=execution,
                stage_target_minutes=target,
                stage_warning_pct=warning_pct,
                now=now,
                instance=instance,
            )
            sla_state = sla_eval["state"]
        else:
            sla_eval = None
            sla_state = compute_sla_state(
                entered_at=None,
                completed_at=None,
                target_minutes=target,
                warning_pct=warning_pct,
                paused_seconds=0,
                now=now,
            )
        item_assignee = execution.assignee_id if execution is not None else None
        if assignee_id and item_assignee != assignee_id:
            continue
        if scope == "mine" and item_assignee != actor.user_id:
            continue
        if scope == "unassigned" and item_assignee:
            continue
        if scope == "overdue" and sla_state != SLA_OVERDUE:
            continue
        if scope == "warning" and sla_state != SLA_WARNING:
            continue
        if scope == "blocked" and instance.status != INSTANCE_BLOCKED:
            continue
        if scope == "paused" and instance.status != INSTANCE_PAUSED:
            continue
        project = both.get(instance.project_id)
        template = templates.get(instance.template_id)
        items.append(
            {
                "instance_id": instance.id,
                "project_id": instance.project_id,
                "project_name": project.name if project is not None else None,
                "template_name": template.name if template is not None else None,
                "template_version_number": instance.template_version_number,
                "status": instance.status,
                "stage_key": instance.current_stage_key,
                "stage_name": (
                    stage.display_name if stage is not None else instance.current_stage_key
                ),
                "stage_type": stage.stage_type if stage is not None else "custom",
                "stage_status": (
                    execution.status if execution is not None else "not_started"
                ),
                "assignee_id": item_assignee,
                "assignee_name": names.get(item_assignee or ""),
                "is_unassigned": item_assignee is None,
                "sla_state": sla_state,
                "sla_mode": (sla_eval or {}).get("mode", "wall_clock"),
                "sla_timezone": (sla_eval or {}).get("timezone"),
                "sla_calendar_id": (execution.sla_calendar_id if execution is not None else None),
                "sla_warning_at": (sla_eval or {}).get("warning_at"),
                "sla_elapsed_business_minutes": (sla_eval or {}).get("elapsed_business_minutes"),
                "sla_remaining_business_minutes": (sla_eval or {}).get(
                    "remaining_business_minutes"
                ),
                "due_at": _iso(
                    _parse_iso((sla_eval or {}).get("due_at"))
                    if sla_eval is not None
                    else (
                        ensure_utc(execution.due_at)
                        if execution is not None and execution.due_at is not None
                        else (
                            sla_deadline(ensure_utc(execution.entered_at), target)
                            if execution is not None
                            and execution.entered_at is not None
                            and target is not None
                            else None
                        )
                    )
                ),
                "entered_at": _iso(ensure_utc(execution.entered_at)) if execution else None,
                "elapsed_seconds": (
                    sla_elapsed_seconds(
                        entered_at=ensure_utc(execution.entered_at),
                        completed_at=None,
                        paused_seconds=int(execution.paused_seconds or 0),
                        now=now,
                    )
                    if execution is not None
                    else 0
                ),
                "rework_count": instance.rework_count,
                "blocked_reason": instance.blocked_reason,
                "paused_reason": instance.paused_reason,
                "revision": instance.revision,
                "updated_at": _iso(ensure_utc(instance.updated_at)),
            }
        )

    total = len(items)
    start = (page - 1) * page_size
    page_items = items[start : start + page_size]

    by_status: dict[str, int] = {}
    by_stage: dict[str, int] = {}
    by_stage_type: dict[str, int] = {}
    for item in items:
        by_status[item["status"]] = by_status.get(item["status"], 0) + 1
        by_stage[item["stage_key"]] = by_stage.get(item["stage_key"], 0) + 1
        by_stage_type[item["stage_type"]] = by_stage_type.get(item["stage_type"], 0) + 1
    overdue = sum(1 for item in items if item["sla_state"] == SLA_OVERDUE)
    warning = sum(1 for item in items if item["sla_state"] == SLA_WARNING)
    business_hours_count = sum(1 for item in items if item["sla_mode"] == "business_hours")
    wall_clock_count = sum(1 for item in items if item["sla_mode"] != "business_hours")
    unassigned = sum(1 for item in items if item["is_unassigned"])
    rework_total = sum(int(item["rework_count"] or 0) for item in items)
    completed_sla = sum(
        1 for item in items if item["sla_state"] in {SLA_MET, SLA_MISSED}
    )

    workload: dict[str, dict[str, Any]] = {}
    for item in items:
        key = item["assignee_id"] or ""
        bucket = workload.setdefault(
            key,
            {
                "assignee_id": item["assignee_id"],
                "assignee_name": names.get(key, "Unassigned") if key else "Unassigned",
                "active_count": 0,
                "overdue_count": 0,
                "warning_count": 0,
            },
        )
        bucket["active_count"] += 1
        if item["sla_state"] == SLA_OVERDUE:
            bucket["overdue_count"] += 1
        if item["sla_state"] == SLA_WARNING:
            bucket["warning_count"] += 1

    window_start = now - timedelta(days=THROUGHPUT_WINDOW_DAYS)
    completed_rows = session.scalars(
        select(WorkflowStageExecution)
        .where(
            WorkflowStageExecution.organisation_id == actor.organisation_id,
            WorkflowStageExecution.status == EXECUTION_COMPLETED,
            WorkflowStageExecution.completed_at.is_not(None),
            WorkflowStageExecution.completed_at >= window_start,
        )
        .order_by(WorkflowStageExecution.completed_at.desc())
        .limit(MAX_THROUGHPUT_EXECUTIONS)
    ).all()
    throughput: dict[str, dict[str, Any]] = {}
    for execution in completed_rows:
        bucket = throughput.setdefault(
            execution.stage_key,
            {
                "stage_key": execution.stage_key,
                "completed_count": 0,
                "total_elapsed_seconds": 0,
                "missed_count": 0,
            },
        )
        bucket["completed_count"] += 1
        bucket["total_elapsed_seconds"] += sla_elapsed_seconds(
            entered_at=ensure_utc(execution.entered_at),
            completed_at=ensure_utc(execution.completed_at),
            paused_seconds=int(execution.paused_seconds or 0),
            now=now,
        )
        if (
            compute_sla_state(
                entered_at=ensure_utc(execution.entered_at),
                completed_at=ensure_utc(execution.completed_at),
                target_minutes=execution.sla_target_minutes,
                warning_pct=execution.sla_warning_pct,
                paused_seconds=int(execution.paused_seconds or 0),
                now=now,
            )
            == SLA_MISSED
        ):
            bucket["missed_count"] += 1
    throughput_items = [
        {
            **bucket,
            "average_elapsed_seconds": (
                bucket["total_elapsed_seconds"] // bucket["completed_count"]
                if bucket["completed_count"]
                else 0
            ),
        }
        for bucket in sorted(throughput.values(), key=lambda item: item["stage_key"])
    ]

    sla_summary = sla_service.dashboard_sla_summary(
        session, organisation_id=actor.organisation_id, now=now
    )
    limitations = [
        (
            "SLA states and business-time remaining minutes are computed on read and are always "
            "current. Escalations are only raised when the run-once SLA command is invoked; this "
            "platform does not run a scheduler."
        ),
        (
            f"Stage throughput covers the last {THROUGHPUT_WINDOW_DAYS} days and at most "
            f"{MAX_THROUGHPUT_EXECUTIONS} completed stage executions."
        ),
    ]
    if truncated:
        limitations.append(
            f"This organisation has {total_live} live instances; the dashboard evaluated the "
            f"{MAX_LIVE_INSTANCES} most recently updated."
        )

    return {
        "generated_at": _iso(now),
        "scope": scope,
        "kpis": {
            "live_instance_count": total,
            "active_count": by_status.get(INSTANCE_ACTIVE, 0),
            "paused_count": by_status.get(INSTANCE_PAUSED, 0),
            "blocked_count": by_status.get(INSTANCE_BLOCKED, 0),
            "overdue_count": overdue,
            "warning_count": warning,
            "unassigned_count": unassigned,
            "rework_total": rework_total,
            "completed_stage_count": completed_sla,
            "business_hours_sla_count": business_hours_count,
            "wall_clock_sla_count": wall_clock_count,
            "escalations_open": sla_summary["escalations_open"],
            "escalations_unacknowledged": sla_summary["escalations_unacknowledged"],
        },
        "by_status": by_status,
        "by_stage": by_stage,
        "by_stage_type": by_stage_type,
        "items": page_items,
        "workload": sorted(
            workload.values(),
            key=lambda item: (-item["active_count"], item["assignee_name"]),
        ),
        "stage_throughput": throughput_items,
        "throughput_window_days": THROUGHPUT_WINDOW_DAYS,
        "truncated": truncated,
        "sla": sla_summary,
        "pagination": {
            "page": page,
            "page_size": page_size,
            "total": total,
            "total_pages": ((total + page_size - 1) // page_size) if total else 0,
        },
        "limitations": limitations,
    }


__all__ = [
    "DEFAULT_PAGE_SIZE",
    "MAX_PAGE_SIZE",
    "assign_stage",
    "configure_project_workflow",
    "create_sla_policy",
    "create_template",
    "create_version",
    "duplicate_template",
    "gather_project_evidence",
    "get_instance",
    "get_project_workflow",
    "get_template_detail",
    "get_version_detail",
    "instance_payload",
    "list_eligible_assignees",
    "list_instance_history",
    "list_sla_policies",
    "list_templates",
    "my_stage_tasks",
    "operations_dashboard",
    "publish_version",
    "set_template_state",
    "transition_instance",
    "update_sla_policy",
    "update_template",
    "update_version",
]
