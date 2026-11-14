"""Phase 5 — Enterprise MT/LLM gateway API routes.

Conventions follow `enterprise_routes.py` / `delivery_routes.py`: full paths on the
router, `get_db` / `get_actor` injected, domain errors mapped centrally by the
app-level exception handler. No provider secret is ever serialized in a response.
"""

from __future__ import annotations

from typing import Any, Callable

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.schemas import (
    MtBatchTranslateRequest,
    MtTranslateSegmentRequest,
    ProjectMtConfigRequest,
)
from app.config import Settings
from app.security.auth import ActorContext, ensure_sqlite_immediate_write_tx, revalidate_live_actor
from app.security.permissions import require_project_management_permission
from app.services import mt_service


def build_mt_router(
    *,
    settings: Settings,
    get_db: Callable[..., Any],
    get_actor: Callable[..., Any],
    gateway: mt_service.MtGatewayRuntime,
) -> APIRouter:
    router = APIRouter()

    @router.get("/api/v1/mt/providers")
    def list_mt_providers(
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        # Capabilities only (no network probes for external providers here).
        _ = (session, actor)
        return mt_service.list_mt_providers(gateway)

    @router.post("/api/v1/mt/providers/{provider_id}/health")
    def probe_mt_provider_health(
        provider_id: str,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        # Live probes can generate outbound calls to configured endpoints; restrict
        # them to project-management roles (admin/PM), consistent with other
        # management actions. Catalog listing stays available to all members.
        _ = session
        require_project_management_permission(actor, "probe MT provider health")
        return mt_service.probe_provider_health(gateway, provider_id)

    @router.get("/api/v1/mt/usage")
    def read_mt_usage(
        project_id: str | None = Query(default=None),
        provider_id: str | None = Query(default=None),
        limit: int = Query(default=100, ge=1, le=500),
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        return mt_service.get_mt_usage(
            session,
            actor=actor,
            project_id=project_id,
            provider_id=provider_id,
            limit=limit,
        )

    @router.post("/api/v1/segments/{segment_id}/mt/translate")
    def translate_segment_mt(
        segment_id: str,
        payload: MtTranslateSegmentRequest,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        # No write lock at request start: the service releases its read transaction
        # before provider I/O and acquires the write transaction only to persist
        # the usage row (short persistence transaction).
        actor = revalidate_live_actor(session, actor, settings)
        return mt_service.translate_segment_suggestion(
            session,
            segment_id=segment_id,
            provider_id=payload.provider_id,
            model_id=payload.model_id,
            actor=actor,
            settings=settings,
            gateway=gateway,
        )

    @router.post("/api/v1/documents/{document_id}/mt/batch")
    def translate_document_mt_batch(
        document_id: str,
        payload: MtBatchTranslateRequest,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        # No write lock / SFV row lock at request start: the batch runs in three
        # phases (plan -> provider I/O without a DB transaction -> short persistence
        # transaction); see mt_service.translate_document_batch.
        actor = revalidate_live_actor(session, actor, settings)
        return mt_service.translate_document_batch(
            session,
            document_id=document_id,
            segment_ids=payload.segment_ids,
            provider_id=payload.provider_id,
            model_id=payload.model_id,
            mode=payload.mode,
            overwrite_drafts=payload.overwrite_drafts,
            limit=payload.limit,
            actor=actor,
            settings=settings,
            gateway=gateway,
        )

    @router.get("/api/v1/projects/{project_id}/mt-config")
    def read_project_mt_config(
        project_id: str,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        return mt_service.get_project_mt_config(
            session, project_id=project_id, actor=actor, gateway=gateway
        )

    @router.put("/api/v1/projects/{project_id}/mt-config")
    def update_project_mt_config(
        project_id: str,
        payload: ProjectMtConfigRequest,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        ensure_sqlite_immediate_write_tx(session)
        actor = revalidate_live_actor(session, actor, settings)
        return mt_service.update_project_mt_config(
            session,
            project_id=project_id,
            provider_id=payload.provider_id,
            model_id=payload.model_id,
            enabled=payload.enabled,
            actor=actor,
            gateway=gateway,
            settings=settings,
        )

    return router
