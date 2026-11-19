"""Phase 17 — enterprise workflow orchestration HTTP surface.

Every endpoint is authenticated (`get_actor`), tenant-scoped inside the service layer, and typed
against the existing ``CatDomainError`` diagnostics contract. Route handlers do no authorization
logic of their own beyond wiring: RBAC lives next to the data it protects
(``app.services.workflow_service`` → ``app.security.permissions``), so the HTTP layer can never
become a second, divergent policy.

Design notes
------------
* Mutating handlers roll the session back on any domain error, so a rejected transition cannot leave
  a half-applied assignment or a stray audit row behind.
* Client accounts are already excluded from ``/api/v1/workflows/*`` by the platform's client-portal
  boundary; the service additionally refuses them, so this surface holds even if it is mounted
  elsewhere.
* Pagination is always ``page`` / ``page_size`` with a server-side cap (``MAX_PAGE_SIZE``).
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.schemas import (
    WorkflowAssignmentRequest,
    WorkflowProjectConfigRequest,
    WorkflowPublishRequest,
    WorkflowSlaPolicyCreateRequest,
    WorkflowSlaPolicyUpdateRequest,
    WorkflowStageDefinitionPayload,
    WorkflowTemplateCreateRequest,
    WorkflowTemplateDuplicateRequest,
    WorkflowTemplateStateRequest,
    WorkflowTemplateUpdateRequest,
    WorkflowTransitionRequest,
    WorkflowVersionCreateRequest,
    WorkflowVersionUpdateRequest,
)
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode
from app.security.auth import ActorContext
from app.services import workflow_service
from app.services.workflow_service import DEFAULT_PAGE_SIZE


def _stages_payload(
    stages: list[WorkflowStageDefinitionPayload] | None,
) -> list[dict[str, Any]] | None:
    if stages is None:
        return None
    return [stage.model_dump() for stage in stages]


def _parse_due_at(value: str | None) -> datetime | None:
    if value is None or not value.strip():
        return None
    raw = value.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError as exc:
        raise CatDomainError(
            DiagnosticErrorCode.WORKFLOW_OVERRIDE_REASON_REQUIRED,
            f"Invalid ISO-8601 due date/time '{value}'.",
            http_status=422,
            recovery_hint="Send an ISO-8601 timestamp, for example 2026-12-01T17:00:00Z.",
        ) from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed


def _execute(session: Session, func: Callable[..., Any], **kwargs: Any) -> Any:
    """Run one service call, rolling back on any failure so no partial state survives."""
    try:
        return func(session, **kwargs)
    except CatDomainError:
        session.rollback()
        raise
    except Exception:
        session.rollback()
        raise


def build_workflow_router(
    *,
    get_db: Callable[..., Any],
    get_actor: Callable[..., ActorContext],
) -> APIRouter:
    router = APIRouter()
    # Dependency singletons: keeping the `Depends(...)` call out of each signature default keeps the
    # module lint-clean without changing FastAPI's behaviour.
    DB_DEPENDENCY = Depends(get_db)
    ACTOR_DEPENDENCY = Depends(get_actor)

    # ── Templates ────────────────────────────────────────────────────────────

    @router.get("/api/v1/workflows/templates")
    def list_workflow_templates(
        include_archived: bool = Query(default=False),
        page: int = Query(default=1, ge=1),
        page_size: int = Query(default=DEFAULT_PAGE_SIZE, ge=1, le=workflow_service.MAX_PAGE_SIZE),
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            workflow_service.list_templates,
            actor=actor,
            include_archived=include_archived,
            page=page,
            page_size=page_size,
        )

    @router.post("/api/v1/workflows/templates", status_code=201)
    def create_workflow_template(
        payload: WorkflowTemplateCreateRequest,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            workflow_service.create_template,
            actor=actor,
            template_key=payload.template_key,
            name=payload.name,
            description=payload.description,
            is_default=payload.is_default,
            stages=_stages_payload(payload.stages),
            change_note=payload.change_note,
            publish=payload.publish,
            starter=payload.use_starter_template,
        )

    @router.get("/api/v1/workflows/templates/{template_id}")
    def read_workflow_template(
        template_id: str,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session, workflow_service.get_template_detail, template_id=template_id, actor=actor
        )

    @router.patch("/api/v1/workflows/templates/{template_id}")
    def update_workflow_template(
        template_id: str,
        payload: WorkflowTemplateUpdateRequest,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            workflow_service.update_template,
            template_id=template_id,
            actor=actor,
            name=payload.name,
            description=payload.description,
            is_default=payload.is_default,
        )

    @router.post("/api/v1/workflows/templates/{template_id}/state")
    def set_workflow_template_state(
        template_id: str,
        payload: WorkflowTemplateStateRequest,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            workflow_service.set_template_state,
            template_id=template_id,
            actor=actor,
            archived=payload.archived,
            reason=payload.reason,
        )

    @router.post("/api/v1/workflows/templates/{template_id}/duplicate", status_code=201)
    def duplicate_workflow_template(
        template_id: str,
        payload: WorkflowTemplateDuplicateRequest,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            workflow_service.duplicate_template,
            template_id=template_id,
            actor=actor,
            template_key=payload.template_key,
            name=payload.name,
        )

    @router.post("/api/v1/workflows/templates/{template_id}/versions", status_code=201)
    def create_workflow_version(
        template_id: str,
        payload: WorkflowVersionCreateRequest,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            workflow_service.create_version,
            template_id=template_id,
            actor=actor,
            stages=_stages_payload(payload.stages),
            change_note=payload.change_note,
            clone_from_version_id=payload.clone_from_version_id,
            publish=payload.publish,
        )

    # ── Versions ─────────────────────────────────────────────────────────────

    @router.get("/api/v1/workflows/versions/{version_id}")
    def read_workflow_version(
        version_id: str,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session, workflow_service.get_version_detail, version_id=version_id, actor=actor
        )

    @router.patch("/api/v1/workflows/versions/{version_id}")
    def update_workflow_version(
        version_id: str,
        payload: WorkflowVersionUpdateRequest,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            workflow_service.update_version,
            version_id=version_id,
            actor=actor,
            stages=_stages_payload(payload.stages),
            change_note=payload.change_note,
        )

    @router.post("/api/v1/workflows/versions/{version_id}/publish")
    def publish_workflow_version(
        version_id: str,
        payload: WorkflowPublishRequest,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            workflow_service.publish_version,
            version_id=version_id,
            actor=actor,
            change_note=payload.change_note,
        )

    # ── SLA policy library ───────────────────────────────────────────────────

    @router.get("/api/v1/workflows/sla-policies")
    def list_workflow_sla_policies(
        include_inactive: bool = Query(default=False),
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            workflow_service.list_sla_policies,
            actor=actor,
            include_inactive=include_inactive,
        )

    @router.post("/api/v1/workflows/sla-policies", status_code=201)
    def create_workflow_sla_policy(
        payload: WorkflowSlaPolicyCreateRequest,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            workflow_service.create_sla_policy,
            actor=actor,
            policy_key=payload.policy_key,
            name=payload.name,
            target_minutes=payload.target_minutes,
            warning_threshold_pct=payload.warning_threshold_pct,
            description=payload.description,
        )

    @router.patch("/api/v1/workflows/sla-policies/{policy_id}")
    def update_workflow_sla_policy(
        policy_id: str,
        payload: WorkflowSlaPolicyUpdateRequest,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            workflow_service.update_sla_policy,
            policy_id=policy_id,
            actor=actor,
            name=payload.name,
            target_minutes=payload.target_minutes,
            warning_threshold_pct=payload.warning_threshold_pct,
            description=payload.description,
            is_active=payload.is_active,
        )

    # ── Eligible assignees / personal queue ──────────────────────────────────

    @router.get("/api/v1/workflows/eligible-assignees")
    def list_workflow_eligible_assignees(
        roles: str | None = Query(default=None, max_length=256),
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        parsed = [role.strip() for role in (roles or "").split(",") if role.strip()]
        return _execute(
            session,
            workflow_service.list_eligible_assignees,
            actor=actor,
            roles=parsed or None,
        )

    @router.get("/api/v1/workflows/my-tasks")
    def read_my_workflow_tasks(
        include_completed: bool = Query(default=False),
        page: int = Query(default=1, ge=1),
        page_size: int = Query(default=DEFAULT_PAGE_SIZE, ge=1, le=workflow_service.MAX_PAGE_SIZE),
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            workflow_service.my_stage_tasks,
            actor=actor,
            include_completed=include_completed,
            page=page,
            page_size=page_size,
        )

    # ── Operations dashboard ─────────────────────────────────────────────────

    @router.get("/api/v1/workflows/dashboard")
    def read_workflow_dashboard(
        scope: str = Query(default="all", max_length=24),
        project_id: str | None = Query(default=None, max_length=36),
        stage_key: str | None = Query(default=None, max_length=64),
        assignee_id: str | None = Query(default=None, max_length=36),
        template_id: str | None = Query(default=None, max_length=36),
        page: int = Query(default=1, ge=1),
        page_size: int = Query(default=DEFAULT_PAGE_SIZE, ge=1, le=workflow_service.MAX_PAGE_SIZE),
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        allowed_scopes = {
            "all",
            "mine",
            "unassigned",
            "overdue",
            "warning",
            "blocked",
            "paused",
        }
        if scope not in allowed_scopes:
            raise CatDomainError(
                DiagnosticErrorCode.WORKFLOW_TRANSITION_INVALID,
                f"Unknown dashboard scope '{scope}'.",
                http_status=422,
                diagnostics={"allowed_scopes": sorted(allowed_scopes)},
            )
        return _execute(
            session,
            workflow_service.operations_dashboard,
            actor=actor,
            scope=scope,
            project_id=project_id,
            stage_key=stage_key,
            assignee_id=assignee_id,
            template_id=template_id,
            page=page,
            page_size=page_size,
        )

    # ── Project workflow configuration ───────────────────────────────────────

    @router.get("/api/v1/workflows/projects/{project_id}")
    def read_project_workflow(
        project_id: str,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session, workflow_service.get_project_workflow, project_id=project_id, actor=actor
        )

    @router.post("/api/v1/workflows/projects/{project_id}/configure", status_code=201)
    def configure_project_workflow(
        project_id: str,
        payload: WorkflowProjectConfigRequest,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            workflow_service.configure_project_workflow,
            project_id=project_id,
            actor=actor,
            template_version_id=payload.template_version_id,
            start=payload.start,
            reason=payload.reason,
        )

    # ── Instances ────────────────────────────────────────────────────────────

    @router.get("/api/v1/workflows/instances/{instance_id}")
    def read_workflow_instance(
        instance_id: str,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session, workflow_service.get_instance, instance_id=instance_id, actor=actor
        )

    @router.get("/api/v1/workflows/instances/{instance_id}/history")
    def read_workflow_instance_history(
        instance_id: str,
        page: int = Query(default=1, ge=1),
        page_size: int = Query(default=DEFAULT_PAGE_SIZE, ge=1, le=workflow_service.MAX_PAGE_SIZE),
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            workflow_service.list_instance_history,
            instance_id=instance_id,
            actor=actor,
            page=page,
            page_size=page_size,
        )

    @router.post("/api/v1/workflows/instances/{instance_id}/transition")
    def apply_workflow_transition(
        instance_id: str,
        payload: WorkflowTransitionRequest,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            workflow_service.transition_instance,
            instance_id=instance_id,
            actor=actor,
            action=payload.action,
            expected_revision=payload.expected_revision,
            reason=payload.reason,
            target_stage_key=payload.target_stage_key,
            override_separation_of_duties=payload.override_separation_of_duties,
            override_reason=payload.override_reason,
            due_at=_parse_due_at(payload.due_at),
        )

    @router.post("/api/v1/workflows/instances/{instance_id}/assignment")
    def assign_workflow_stage(
        instance_id: str,
        payload: WorkflowAssignmentRequest,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            workflow_service.assign_stage,
            instance_id=instance_id,
            actor=actor,
            assignee_id=payload.assignee_id,
            reason=payload.reason,
            stage_key=payload.stage_key,
            expected_revision=payload.expected_revision,
            override_separation_of_duties=payload.override_separation_of_duties,
        )

    return router


__all__ = ["build_workflow_router"]
