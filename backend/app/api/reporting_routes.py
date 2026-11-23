"""Phase 22 — enterprise reporting and business intelligence HTTP surface.

Wiring only: the shape of a request is validated here, and *every* access decision is made in
:mod:`app.services.reporting_service` against the authenticated actor. Nothing in this module trusts a query
parameter for authorisation — a ``project_id`` narrows a report the caller may already read; it never grants
one.

Route ordering matters and is deliberate: literal paths are registered before any ``/{id}``-shaped path, so
``/reports/snapshots`` can never be swallowed by a variable route.

The client portal boundary in :mod:`app.security.auth` confines role ``client`` to ``/api/v1/handover/*``,
so a client reaches the client-safe report through :func:`reporting_client_handover_routes` below, mounted on
that prefix, while the internal surface stays unreachable to them. Both paths call the same service and the
service repeats the refusal, so the invariant does not depend on where a router is mounted.
"""

from __future__ import annotations

from typing import Any, Callable

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.reporting.catalogue import (
    EXPORT_FORMATS,
    REPORT_KINDS,
    REPORT_KIND_LABELS,
    REPORT_SECTIONS,
    SECTION_ORDER,
)
from app.reporting.windows import MAX_WINDOW_DAYS, WINDOW_PRESETS
from app.security.auth import ActorContext
from app.services import reporting_service

DB_DEPENDENCY = Depends(lambda: None)
ACTOR_DEPENDENCY = Depends(lambda: None)


class ReportSnapshotRequest(BaseModel):
    report_kind: str = Field(..., description="One of executive, project, quality, client_delivery.")
    title: str = Field(default="", max_length=255)
    note: str = Field(default="", max_length=2000)
    window_preset: str | None = Field(default=None, description="Preset name, or 'custom' with dates.")
    start_date: str | None = Field(default=None, description="ISO date (inclusive), for a custom window.")
    end_date: str | None = Field(default=None, description="ISO date (inclusive), for a custom window.")
    timezone: str | None = Field(default=None, description="IANA zone, e.g. 'Asia/Kabul'. Defaults to UTC.")
    project_id: str | None = None
    sections: list[str] | None = None
    bucket: str = Field(default="month")


class ReportRevokeRequest(BaseModel):
    reason: str = Field(..., min_length=8, max_length=2000)


def build_reporting_router(
    *,
    get_db: Callable[..., Any],
    get_actor: Callable[..., Any],
) -> APIRouter:
    router = APIRouter()
    db_dep = Depends(get_db)
    actor_dep = Depends(get_actor)

    # ── Metadata (what exists, so the frontend never hardcodes it) ───────────

    @router.get("/api/v1/reports/catalogue")
    def read_reporting_catalogue(actor: ActorContext = actor_dep) -> dict[str, Any]:
        return reporting_service.reporting_catalogue(actor)

    # ── Live reports ─────────────────────────────────────────────────────────

    @router.get("/api/v1/reports/executive")
    def read_executive_report(
        window_preset: str | None = Query(default=None),
        start_date: str | None = Query(default=None),
        end_date: str | None = Query(default=None),
        timezone: str | None = Query(default=None),
        project_id: str | None = Query(default=None),
        bucket: str = Query(default="month"),
        session: Session = db_dep,
        actor: ActorContext = actor_dep,
    ) -> dict[str, Any]:
        return reporting_service.build_report(
            session,
            actor=actor,
            kind="executive",
            preset=window_preset,
            start_date=start_date,
            end_date=end_date,
            timezone_name=timezone,
            project_id=project_id,
            bucket=bucket,
        )

    @router.get("/api/v1/reports/project")
    def read_project_report(
        project_id: str | None = Query(default=None),
        window_preset: str | None = Query(default=None),
        start_date: str | None = Query(default=None),
        end_date: str | None = Query(default=None),
        timezone: str | None = Query(default=None),
        sections: list[str] | None = Query(default=None),
        session: Session = db_dep,
        actor: ActorContext = actor_dep,
    ) -> dict[str, Any]:
        return reporting_service.build_report(
            session,
            actor=actor,
            kind="project",
            preset=window_preset,
            start_date=start_date,
            end_date=end_date,
            timezone_name=timezone,
            project_id=project_id,
            sections=sections,
        )

    @router.get("/api/v1/reports/quality")
    def read_quality_report(
        project_id: str | None = Query(default=None),
        window_preset: str | None = Query(default=None),
        start_date: str | None = Query(default=None),
        end_date: str | None = Query(default=None),
        timezone: str | None = Query(default=None),
        bucket: str = Query(default="month"),
        sections: list[str] | None = Query(default=None),
        session: Session = db_dep,
        actor: ActorContext = actor_dep,
    ) -> dict[str, Any]:
        return reporting_service.build_report(
            session,
            actor=actor,
            kind="quality",
            preset=window_preset,
            start_date=start_date,
            end_date=end_date,
            timezone_name=timezone,
            project_id=project_id,
            sections=sections,
            bucket=bucket,
        )

    @router.get("/api/v1/reports/operational")
    def read_operational_report(
        window_preset: str | None = Query(default=None),
        start_date: str | None = Query(default=None),
        end_date: str | None = Query(default=None),
        timezone: str | None = Query(default=None),
        bucket: str = Query(default="month"),
        sections: list[str] | None = Query(default=None),
        session: Session = db_dep,
        actor: ActorContext = actor_dep,
    ) -> dict[str, Any]:
        """Phase 23 — the operational execution report (manager-only, like ``executive``).

        Composed entirely of Phase 22 sections (``operational_health``, ``sla_compliance``,
        ``delivery_performance``): it answers "is the platform's own execution healthy, and are we meeting our
        SLA and delivery commitments" for an operations lead who subscribes to it weekly. No new aggregation
        exists for it.
        """
        return reporting_service.build_report(
            session,
            actor=actor,
            kind="operational",
            preset=window_preset,
            start_date=start_date,
            end_date=end_date,
            timezone_name=timezone,
            sections=sections,
            bucket=bucket,
        )

    @router.get("/api/v1/reports/client-delivery")
    def read_client_delivery_report(
        project_id: str | None = Query(default=None),
        window_preset: str | None = Query(default=None),
        start_date: str | None = Query(default=None),
        end_date: str | None = Query(default=None),
        timezone: str | None = Query(default=None),
        session: Session = db_dep,
        actor: ActorContext = actor_dep,
    ) -> dict[str, Any]:
        return reporting_service.build_report(
            session,
            actor=actor,
            kind="client_delivery",
            preset=window_preset,
            start_date=start_date,
            end_date=end_date,
            timezone_name=timezone,
            project_id=project_id,
        )

    # ── Drill-down ───────────────────────────────────────────────────────────

    @router.get("/api/v1/reports/drill-down/{section}")
    def read_report_drill_down(
        section: str,
        report_kind: str = Query(..., alias="kind"),
        project_id: str | None = Query(default=None),
        offset: int = Query(default=0, ge=0),
        limit: int = Query(default=25, ge=1, le=250),
        window_preset: str | None = Query(default=None),
        start_date: str | None = Query(default=None),
        end_date: str | None = Query(default=None),
        timezone: str | None = Query(default=None),
        session: Session = db_dep,
        actor: ActorContext = actor_dep,
    ) -> dict[str, Any]:
        return reporting_service.drill_down(
            session,
            actor=actor,
            kind=report_kind,
            section=section,
            offset=offset,
            limit=limit,
            project_id=project_id,
            preset=window_preset,
            start_date=start_date,
            end_date=end_date,
            timezone_name=timezone,
        )

    # ── Snapshots ────────────────────────────────────────────────────────────

    @router.post("/api/v1/reports/snapshots", status_code=201)
    def create_report_snapshot(
        payload: ReportSnapshotRequest,
        session: Session = db_dep,
        actor: ActorContext = actor_dep,
    ) -> dict[str, Any]:
        return reporting_service.create_snapshot(
            session,
            actor=actor,
            kind=payload.report_kind,
            title=payload.title,
            note=payload.note,
            preset=payload.window_preset,
            start_date=payload.start_date,
            end_date=payload.end_date,
            timezone_name=payload.timezone,
            project_id=payload.project_id,
            sections=payload.sections,
            bucket=payload.bucket,
        )

    @router.get("/api/v1/reports/snapshots")
    def list_report_snapshots(
        report_kind: str | None = Query(default=None),
        project_id: str | None = Query(default=None),
        offset: int = Query(default=0, ge=0),
        limit: int = Query(default=25, ge=1, le=100),
        session: Session = db_dep,
        actor: ActorContext = actor_dep,
    ) -> dict[str, Any]:
        return reporting_service.list_snapshots(
            session,
            actor=actor,
            kind=report_kind,
            project_id=project_id,
            offset=offset,
            limit=limit,
        )

    @router.get("/api/v1/reports/snapshots/{snapshot_id}")
    def read_report_snapshot(
        snapshot_id: str,
        session: Session = db_dep,
        actor: ActorContext = actor_dep,
    ) -> dict[str, Any]:
        return reporting_service.get_snapshot(session, actor=actor, snapshot_id=snapshot_id)

    @router.post("/api/v1/reports/snapshots/{snapshot_id}/revoke")
    def revoke_report_snapshot(
        snapshot_id: str,
        payload: ReportRevokeRequest,
        session: Session = db_dep,
        actor: ActorContext = actor_dep,
    ) -> dict[str, Any]:
        return reporting_service.revoke_snapshot(
            session, actor=actor, snapshot_id=snapshot_id, reason=payload.reason
        )

    # ── Exports ──────────────────────────────────────────────────────────────

    @router.get("/api/v1/reports/snapshots/{snapshot_id}/export")
    def export_report_snapshot(
        snapshot_id: str,
        format: str = Query(default="pdf"),
        session: Session = db_dep,
        actor: ActorContext = actor_dep,
    ) -> Response:
        result = reporting_service.export_report(
            session,
            actor=actor,
            kind="project",
            fmt=format,
            snapshot_id=snapshot_id,
        )
        return Response(
            content=result["content"],
            media_type=result["media_type"],
            headers={
                "Content-Disposition": f'attachment; filename="{result["filename"]}"',
                "X-Report-Content-Sha256": str(result["content_sha256"] or ""),
                "X-Report-Source": str(result["source"]),
            },
        )

    @router.get("/api/v1/reports/export")
    def export_live_report(
        report_kind: str = Query(..., alias="kind"),
        format: str = Query(default="pdf"),
        project_id: str | None = Query(default=None),
        window_preset: str | None = Query(default=None),
        start_date: str | None = Query(default=None),
        end_date: str | None = Query(default=None),
        timezone: str | None = Query(default=None),
        bucket: str = Query(default="month"),
        session: Session = db_dep,
        actor: ActorContext = actor_dep,
    ) -> Response:
        result = reporting_service.export_report(
            session,
            actor=actor,
            kind=report_kind,
            fmt=format,
            project_id=project_id,
            preset=window_preset,
            start_date=start_date,
            end_date=end_date,
            timezone_name=timezone,
            bucket=bucket,
        )
        return Response(
            content=result["content"],
            media_type=result["media_type"],
            headers={
                "Content-Disposition": f'attachment; filename="{result["filename"]}"',
                "X-Report-Content-Sha256": str(result["content_sha256"] or ""),
                "X-Report-Source": str(result["source"]),
            },
        )

    return router


def build_client_reporting_router(
    *,
    get_db: Callable[..., Any],
    get_actor: Callable[..., Any],
) -> APIRouter:
    """Client-safe reporting, mounted under the handover prefix the portal boundary already permits.

    A client account gets exactly its own delivery report: no executive figures, no other projects, no
    internal identities. The service refuses any other kind even if this surface were widened later.
    """
    router = APIRouter()
    db_dep = Depends(get_db)
    actor_dep = Depends(get_actor)

    @router.get("/api/v1/handover/reports/client-delivery")
    def read_client_delivery_report_for_client(
        project_id: str | None = Query(default=None),
        window_preset: str | None = Query(default=None),
        start_date: str | None = Query(default=None),
        end_date: str | None = Query(default=None),
        timezone: str | None = Query(default=None),
        session: Session = db_dep,
        actor: ActorContext = actor_dep,
    ) -> dict[str, Any]:
        return reporting_service.build_report(
            session,
            actor=actor,
            kind="client_delivery",
            preset=window_preset,
            start_date=start_date,
            end_date=end_date,
            timezone_name=timezone,
            project_id=project_id,
        )

    @router.get("/api/v1/handover/reports/client-delivery/export")
    def export_client_delivery_report_for_client(
        project_id: str | None = Query(default=None),
        window_preset: str | None = Query(default=None),
        format: str = Query(default="pdf"),
        session: Session = db_dep,
        actor: ActorContext = actor_dep,
    ) -> Response:
        result = reporting_service.export_report(
            session,
            actor=actor,
            kind="client_delivery",
            fmt=format,
            project_id=project_id,
            preset=window_preset,
        )
        return Response(
            content=result["content"],
            media_type=result["media_type"],
            headers={
                "Content-Disposition": f'attachment; filename="{result["filename"]}"',
                "X-Report-Content-Sha256": str(result["content_sha256"] or ""),
            },
        )

    return router


__all__ = ["build_client_reporting_router", "build_reporting_router"]
