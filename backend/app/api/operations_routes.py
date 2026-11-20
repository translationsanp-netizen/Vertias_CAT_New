"""Phase 20 — operations scheduling APIs: definitions, executions, evidence, health and providers.

Route ordering is deliberate: every literal path is registered before ``/schedules/{schedule_id}`` so a
literal segment can never be captured as an id (the same rule Phase 19 follows, with a regression test).

There is **no** execution endpoint. Running a cycle is a bounded CLI tick
(``python -m app.workers.scheduler --once``); exposing it over HTTP would create a request-reachable
execution surface with no authentication beyond the caller's session and no protection against a client
retrying it. What the API does expose is everything an operator needs to *see*: whether a tick has run,
what it claimed, what failed, what was missed, and what the declared provider is.

Authorisation lives in ``schedule_service`` (never here), and every query inside it is scoped by the
actor's organisation, so a schedule id from another tenant returns the same 404 as a missing one.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.schemas import (
    SchedulingExecutionRetryRequest,
    SchedulingScheduleCreateRequest,
    SchedulingScheduleUpdateRequest,
)
from app.config import Settings, get_settings as default_get_settings
from app.domain.diagnostics import CatDomainError
from app.security.auth import ActorContext
from app.services import schedule_service


def _execute(session: Session, func: Callable[..., Any], **kwargs: Any) -> Any:
    try:
        return func(session, **kwargs)
    except CatDomainError:
        session.rollback()
        raise
    except Exception:
        session.rollback()
        raise


def build_operations_router(
    *,
    get_db: Callable[..., Any],
    get_actor: Callable[..., ActorContext],
    get_settings: Callable[[], Settings] = default_get_settings,
) -> APIRouter:
    router = APIRouter()
    DB_DEPENDENCY = Depends(get_db)
    ACTOR_DEPENDENCY = Depends(get_actor)

    # ── Literal paths first ────────────────────────────────────────────────

    @router.get("/api/v1/operations/scheduling/providers")
    def read_scheduling_providers(
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        schedule_service.require_view(actor, "read scheduling providers")
        return schedule_service.provider_catalogue()

    @router.get("/api/v1/operations/scheduling/health")
    def read_scheduling_health(
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session, schedule_service.health, actor=actor, settings=get_settings()
        )

    @router.get("/api/v1/operations/scheduling/events")
    def read_scheduling_events(
        limit: int = Query(default=schedule_service.DEFAULT_PAGE_SIZE, ge=1, le=100),
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session, schedule_service.list_events, actor=actor, limit=limit
        )

    @router.get("/api/v1/operations/scheduling/executions")
    def read_scheduling_executions(
        schedule_id: str | None = Query(default=None),
        status: str | None = Query(default=None),
        limit: int = Query(default=schedule_service.DEFAULT_PAGE_SIZE, ge=1, le=100),
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            schedule_service.list_executions,
            actor=actor,
            schedule_id=schedule_id,
            status=status,
            limit=limit,
        )

    @router.post("/api/v1/operations/scheduling/executions/{execution_id}/retry")
    def retry_scheduling_execution(
        execution_id: str,
        payload: SchedulingExecutionRetryRequest,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            schedule_service.retry_execution,
            actor=actor,
            execution_id=execution_id,
            reason=payload.reason,
        )

    # ── Schedules ──────────────────────────────────────────────────────────

    @router.get("/api/v1/operations/scheduling/schedules")
    def read_schedules(
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(session, schedule_service.list_schedules, actor=actor)

    @router.post("/api/v1/operations/scheduling/schedules")
    def create_schedule(
        payload: SchedulingScheduleCreateRequest,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        values = payload.model_dump()
        return _execute(
            session,
            schedule_service.create_schedule,
            actor=actor,
            settings=get_settings(),
            **values,
        )

    @router.get("/api/v1/operations/scheduling/schedules/{schedule_id}")
    def read_schedule(
        schedule_id: str,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            schedule_service.get_schedule,
            actor=actor,
            schedule_id=schedule_id,
        )

    @router.patch("/api/v1/operations/scheduling/schedules/{schedule_id}")
    def update_schedule(
        schedule_id: str,
        payload: SchedulingScheduleUpdateRequest,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        values = payload.model_dump(exclude_unset=True)
        reason = values.pop("reason")
        return _execute(
            session,
            schedule_service.update_schedule,
            actor=actor,
            schedule_id=schedule_id,
            reason=reason,
            changes=values,
        )

    return router


__all__ = ["build_operations_router"]
