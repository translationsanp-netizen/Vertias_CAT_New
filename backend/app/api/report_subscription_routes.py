"""Phase 23 — subscription governance APIs.

Route ordering follows the same rule as Phases 19 and 20: every **literal** path is registered before
``/{subscription_id}``, so a literal segment can never be captured as an id.

There is deliberately **no execution endpoint**. Generating a report and queueing its distribution are the
tick's job (``python -m app.workers.reporting --once``), for the same reason Phase 20 exposes no cycle
endpoint: a request-reachable execution surface has no protection against a caller retrying it, and a report
that is generated on demand is what the Phase 22 workspace already provides. What ``POST /{id}/run`` does is
*queue* one operator-requested window, with a mandatory reason, for the tick to claim — which keeps the
request thread out of report generation and off the delivery path.

Authorisation lives in ``report_subscription_service``, never here: every service query is scoped by the
actor's organisation (and a PM's projects) in SQL, so a subscription id from another tenant returns the same
404 as a random one.

Client portal accounts cannot reach this router at all: ``enforce_client_portal_boundary`` permits a client
only ``/api/v1/handover/*`` (plus notifications and downloads), so the Phase 22 boundary refuses these paths
with a 403 before a handler runs.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.config import Settings, get_settings as default_get_settings
from app.domain.diagnostics import CatDomainError
from app.reporting.subscriptions import DefinitionInput
from app.security.auth import ActorContext
from app.services import report_subscription_service
from app.services.report_subscription_service import (
    DEFAULT_PAGE_SIZE,
    MAX_PAGE_SIZE,
)


def _execute(session: Session, func: Callable[..., Any], **kwargs: Any) -> Any:
    try:
        return func(session, **kwargs)
    except CatDomainError:
        session.rollback()
        raise
    except Exception:
        session.rollback()
        raise


class SubscriptionDefinitionRequest(BaseModel):
    """The untrusted request shape. Every field is optional here and validated by the policy module.

    Validation lives in ``app.reporting.subscriptions`` rather than in field constraints, because the
    coherence of the *combination* (kind + project + cadence + timezone + recipients) is what matters, and a
    422 that lists every problem at once is more useful than one that reveals them one at a time.
    """

    subscription_key: str = Field(default="", max_length=64)
    name: str = Field(default="", max_length=160)
    description: str = Field(default="", max_length=2000)
    report_kind: str = Field(default="", max_length=32)
    project_id: str | None = None
    sections: list[str] | None = None
    window_preset: str | None = Field(default=None, max_length=32)
    window_days: int | None = Field(default=None, ge=1, le=731)
    window_end_offset_days: int | None = Field(default=None, ge=0, le=400)
    cadence: str | None = Field(default=None, max_length=16)
    timezone: str | None = Field(default=None, max_length=64)
    interval_minutes: int | None = Field(default=None, ge=1, le=1440)
    daily_at: str | None = Field(default=None, max_length=8)
    weekdays: list[int] | None = None
    day_of_month: int | None = Field(default=None, ge=1, le=31)
    channels: list[str] | None = None
    recipient_mode: str | None = Field(default=None, max_length=16)
    recipients: list[str] | None = None
    catch_up_policy: str | None = Field(default=None, max_length=16)
    grace_seconds: int | None = Field(default=None, ge=0, le=86400)
    max_catchup_hours: int | None = Field(default=None, ge=0, le=720)
    max_attempts: int | None = Field(default=None, ge=1, le=50)
    retry_base_seconds: int | None = Field(default=None, ge=1)
    retry_max_seconds: int | None = Field(default=None, ge=1)

    def to_definition_input(self) -> DefinitionInput:
        # Only the definition fields, never the request envelope's ``reason``: the policy module validates a
        # definition, and the reason is governance metadata that belongs to the audit trail.
        return DefinitionInput(**self.model_dump(exclude={"reason"}))


class SubscriptionCreateRequest(SubscriptionDefinitionRequest):
    reason: str = Field(min_length=8, max_length=500)


class SubscriptionUpdateRequest(BaseModel):
    """A change set plus the reason and the version the caller read.

    ``expected_version`` is optional so a first-pass UI can omit it, but when supplied it is enforced: an edit
    that raced another edit is refused rather than silently overwriting it.
    """

    reason: str = Field(min_length=8, max_length=500)
    expected_version: int | None = Field(default=None, ge=1)
    changes: dict[str, Any] = Field(default_factory=dict)


class SubscriptionReasonRequest(BaseModel):
    reason: str = Field(min_length=8, max_length=500)


class SubscriptionPreviewRequest(BaseModel):
    """A draft preview: the definition being edited, before it exists."""

    draft: SubscriptionDefinitionRequest


def build_report_subscription_router(
    *,
    get_db: Callable[..., Any],
    get_actor: Callable[..., ActorContext],
    get_settings: Callable[[], Settings] = default_get_settings,
) -> APIRouter:
    router = APIRouter()
    DB_DEPENDENCY = Depends(get_db)
    ACTOR_DEPENDENCY = Depends(get_actor)

    # ── Literal paths first ────────────────────────────────────────────────

    @router.get("/api/v1/reports/subscriptions/catalogue")
    def read_subscription_catalogue(
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        from app.reporting import subscriptions as policy

        report_subscription_service.require_read(actor, "read the subscription catalogue")
        return policy.catalogue(report_subscription_service.authority_for_actor(actor))

    @router.get("/api/v1/reports/subscriptions/health")
    def read_subscription_health(
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            report_subscription_service.reporting_health,
            actor=actor,
            settings=get_settings(),
        )

    @router.get("/api/v1/reports/subscriptions/executions/{execution_id}")
    def read_execution(
        execution_id: str,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            report_subscription_service.get_execution,
            actor=actor,
            execution_id=execution_id,
        )

    @router.post("/api/v1/reports/subscriptions/preview")
    def preview_draft(
        payload: SubscriptionPreviewRequest,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            report_subscription_service.preview_subscription,
            actor=actor,
            values=payload.draft.to_definition_input(),
            settings=get_settings(),
        )

    # ── Collection ─────────────────────────────────────────────────────────

    @router.get("/api/v1/reports/subscriptions")
    def list_subscriptions(
        status: str | None = Query(default=None),
        report_kind: str | None = Query(default=None),
        project_id: str | None = Query(default=None),
        offset: int = Query(default=0, ge=0),
        limit: int = Query(default=DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            report_subscription_service.list_subscriptions,
            actor=actor,
            status=status,
            report_kind=report_kind,
            project_id=project_id,
            offset=offset,
            limit=limit,
            settings=get_settings(),
        )

    @router.post("/api/v1/reports/subscriptions", status_code=201)
    def create_subscription(
        payload: SubscriptionCreateRequest,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            report_subscription_service.create_subscription,
            actor=actor,
            values=payload.to_definition_input(),
            reason=payload.reason,
            settings=get_settings(),
        )

    # ── One subscription ───────────────────────────────────────────────────

    @router.get("/api/v1/reports/subscriptions/{subscription_id}")
    def read_subscription(
        subscription_id: str,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            report_subscription_service.get_subscription,
            actor=actor,
            subscription_id=subscription_id,
            settings=get_settings(),
        )

    @router.patch("/api/v1/reports/subscriptions/{subscription_id}")
    def update_subscription(
        subscription_id: str,
        payload: SubscriptionUpdateRequest,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            report_subscription_service.update_subscription,
            actor=actor,
            subscription_id=subscription_id,
            changes=payload.changes,
            reason=payload.reason,
            expected_version=payload.expected_version,
            settings=get_settings(),
        )

    @router.post("/api/v1/reports/subscriptions/{subscription_id}/pause")
    def pause_subscription(
        subscription_id: str,
        payload: SubscriptionReasonRequest,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            report_subscription_service.pause_subscription,
            actor=actor,
            subscription_id=subscription_id,
            reason=payload.reason,
        )

    @router.post("/api/v1/reports/subscriptions/{subscription_id}/resume")
    def resume_subscription(
        subscription_id: str,
        payload: SubscriptionReasonRequest,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            report_subscription_service.resume_subscription,
            actor=actor,
            subscription_id=subscription_id,
            reason=payload.reason,
        )

    @router.post("/api/v1/reports/subscriptions/{subscription_id}/revoke")
    def revoke_subscription(
        subscription_id: str,
        payload: SubscriptionReasonRequest,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            report_subscription_service.revoke_subscription,
            actor=actor,
            subscription_id=subscription_id,
            reason=payload.reason,
        )

    @router.post("/api/v1/reports/subscriptions/{subscription_id}/preview")
    def preview_subscription(
        subscription_id: str,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            report_subscription_service.preview_subscription,
            actor=actor,
            subscription_id=subscription_id,
            settings=get_settings(),
        )

    @router.post("/api/v1/reports/subscriptions/{subscription_id}/run")
    def request_manual_run(
        subscription_id: str,
        payload: SubscriptionReasonRequest,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            report_subscription_service.request_manual_run,
            actor=actor,
            subscription_id=subscription_id,
            reason=payload.reason,
        )

    @router.get("/api/v1/reports/subscriptions/{subscription_id}/executions")
    def list_executions(
        subscription_id: str,
        offset: int = Query(default=0, ge=0),
        limit: int = Query(default=DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            report_subscription_service.list_executions,
            actor=actor,
            subscription_id=subscription_id,
            offset=offset,
            limit=limit,
        )

    @router.get("/api/v1/reports/subscriptions/{subscription_id}/events")
    def list_events(
        subscription_id: str,
        offset: int = Query(default=0, ge=0),
        limit: int = Query(default=50, ge=1, le=MAX_PAGE_SIZE),
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            report_subscription_service.list_events,
            actor=actor,
            subscription_id=subscription_id,
            offset=offset,
            limit=limit,
        )

    return router


__all__ = [
    "SubscriptionCreateRequest",
    "SubscriptionDefinitionRequest",
    "SubscriptionPreviewRequest",
    "SubscriptionReasonRequest",
    "SubscriptionUpdateRequest",
    "build_report_subscription_router",
]
