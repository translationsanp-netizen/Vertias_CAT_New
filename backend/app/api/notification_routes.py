"""Phase 19 — notification centre, delivery preferences and delivery operations.

Route ordering matters here and is deliberate: the literal paths (``/preferences``, ``/categories``,
``/deliveries``, ``/operations/...``) are registered **before** ``/api/v1/notifications/{id}`` so a
literal segment can never be captured as a notification id. A regression test asserts that.

The existing Phase 17 endpoints — ``GET /api/v1/notifications``, ``POST .../{id}/read`` and
``POST .../read-all`` — stay where they are (``enterprise_routes``) and keep their paths, shapes and
behaviour; this router only adds. Authorisation lives in ``notification_service`` (never here), and
every service function refuses client-portal accounts explicitly rather than relying on the fact that
the client boundary happens to allow ``/api/v1/notifications*``.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.schemas import (
    NotificationDeliveryResolveRequest,
    NotificationDeliveryRetryRequest,
    NotificationPreferencesUpdateRequest,
)
from app.config import Settings, get_settings as default_get_settings
from app.domain.diagnostics import CatDomainError
from app.security.auth import ActorContext
from app.services import notification_service
from app.services.notification_service import DEFAULT_PAGE_SIZE, MAX_PAGE_SIZE


def _execute(session: Session, func: Callable[..., Any], **kwargs: Any) -> Any:
    try:
        return func(session, **kwargs)
    except CatDomainError:
        session.rollback()
        raise
    except Exception:
        session.rollback()
        raise


def build_notification_router(
    *,
    get_db: Callable[..., Any],
    get_actor: Callable[..., ActorContext],
    get_settings: Callable[[], Settings] = default_get_settings,
) -> APIRouter:
    router = APIRouter()
    DB_DEPENDENCY = Depends(get_db)
    ACTOR_DEPENDENCY = Depends(get_actor)

    # ── Catalogue and preferences (literal paths first) ───────────────────────

    @router.get("/api/v1/notifications/catalogue")
    def read_notification_catalogue(
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(session, notification_service.delivery_catalogue, actor=actor)

    @router.get("/api/v1/notifications/preferences")
    def read_notification_preferences(
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(session, notification_service.get_preferences, actor=actor)

    @router.put("/api/v1/notifications/preferences")
    def write_notification_preferences(
        payload: NotificationPreferencesUpdateRequest,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            notification_service.update_preferences,
            actor=actor,
            in_app_enabled=payload.in_app_enabled,
            email_enabled=payload.email_enabled,
            email_frequency=payload.email_frequency,
            digest_window_seconds=payload.digest_window_seconds,
            category_overrides=payload.category_overrides,
            reason=payload.reason,
        )

    @router.get("/api/v1/notifications/deliveries")
    def list_my_deliveries(
        channel: str | None = Query(default=None, max_length=16),
        status: str | None = Query(default=None, max_length=24),
        page: int = Query(default=1, ge=1),
        page_size: int = Query(default=DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            notification_service.my_deliveries,
            actor=actor,
            channel=channel,
            status=status,
            page=page,
            page_size=page_size,
        )

    # ── Administrative delivery operations (literal paths before {id}) ───────

    @router.get("/api/v1/notifications/operations/deliveries")
    def list_operation_deliveries(
        status: str | None = Query(default=None, max_length=24),
        channel: str | None = Query(default=None, max_length=16),
        category: str | None = Query(default=None, max_length=48),
        page: int = Query(default=1, ge=1),
        page_size: int = Query(default=DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            notification_service.operations_deliveries,
            actor=actor,
            status=status,
            channel=channel,
            category=category,
            page=page,
            page_size=page_size,
            settings=get_settings(),
        )

    @router.get("/api/v1/notifications/operations/deliveries/{delivery_id}/attempts")
    def read_delivery_attempts(
        delivery_id: str,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            notification_service.delivery_attempts,
            actor=actor,
            delivery_id=delivery_id,
        )

    @router.post("/api/v1/notifications/operations/deliveries/{delivery_id}/retry")
    def retry_failed_delivery(
        delivery_id: str,
        payload: NotificationDeliveryRetryRequest,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            notification_service.retry_delivery,
            actor=actor,
            delivery_id=delivery_id,
            reason=payload.reason,
        )

    @router.post("/api/v1/notifications/operations/deliveries/{delivery_id}/resolve")
    def resolve_unconfirmed_delivery(
        delivery_id: str,
        payload: NotificationDeliveryResolveRequest,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        """Resolve an ``unknown`` delivery explicitly — the only way such a row leaves that state.

        Ambiguous acceptance is terminal and never retried automatically, so this endpoint is the
        audited human decision point; ``confirm_delivered`` sends nothing, and ``requeue`` records that
        the operator accepted the possibility of a duplicate.
        """
        return _execute(
            session,
            notification_service.resolve_unknown_delivery,
            actor=actor,
            delivery_id=delivery_id,
            resolution=payload.resolution,
            reason=payload.reason,
        )

    @router.get("/api/v1/notifications/operations/health")
    def read_delivery_health(
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        # The transport status must describe *this* application's configuration, not the ambient
        # environment of whatever process happens to be reading it.
        return _execute(
            session,
            notification_service.operations_health,
            actor=actor,
            settings=get_settings(),
        )

    @router.get("/api/v1/notifications/operations/topology")
    def read_invocation_topology(
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(session, notification_service.invocation_topology, actor=actor)

    # ── One notification (last: the dynamic segment) ──────────────────────────

    @router.get("/api/v1/notifications/{notification_id}")
    def read_notification(
        notification_id: str,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            notification_service.notification_detail,
            actor=actor,
            notification_id=notification_id,
        )

    return router


__all__ = ["build_notification_router"]
