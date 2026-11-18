"""FastAPI router for Release 2 Increment 3 Delivery Management, Client Handover,
Document Lifecycle Governance, and Operational Delivery Reporting.
"""

from __future__ import annotations

from typing import Any, Callable

from fastapi import APIRouter, Depends, File, Query, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from starlette.background import BackgroundTask

from app.config import Settings
from app.db.models import Artifact, DeliveryPackage
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.security.auth import ActorContext, require_roles, revalidate_live_actor
from app.services.delivery_service import (
    acknowledge_delivery_package,
    attach_supporting_file_to_package,
    build_delivery_operations_report,
    create_delivery_package,
    get_client_handover_attestation,
    get_client_handover_attestation_public_key,
    get_client_handover_delivery_detail,
    get_client_handover_delivery_evidence,
    get_delivery_package_detail,
    get_document_lifecycle_details,
    is_client_authorized_for_package,
    list_client_handover_deliveries,
    list_delivery_packages,
    list_project_client_access,
    reopen_document_for_revision,
    transition_delivery_package,
    update_delivery_package_metadata,
    update_project_client_access,
)
from app.storage.artifacts import ArtifactStore


class CreateDeliveryPackageRequest(BaseModel):
    document_ids: list[str] = Field(min_length=1)
    title: str = Field(default="", max_length=255)
    recipient_user_id: str | None = None
    recipient_name: str = Field(default="", max_length=255)
    recipient_email: str = Field(default="", max_length=255)
    recipient_organisation: str = Field(default="", max_length=255)
    delivery_notes: str = Field(default="", max_length=8000)
    internal_notes: str = Field(default="", max_length=8000)
    include_xliff: bool = False
    supersedes_package_id: str | None = None
    revision_reason: str = Field(default="", max_length=4000)
    auto_mark_ready: bool = False


class UpdateDeliveryPackageRequest(BaseModel):
    title: str | None = Field(default=None, max_length=255)
    recipient_user_id: str | None = None
    recipient_name: str | None = Field(default=None, max_length=255)
    recipient_email: str | None = Field(default=None, max_length=255)
    recipient_organisation: str | None = Field(default=None, max_length=255)
    delivery_notes: str | None = Field(default=None, max_length=8000)
    internal_notes: str | None = Field(default=None, max_length=8000)


class TransitionDeliveryPackageRequest(BaseModel):
    target_status: str = Field(min_length=2, max_length=32)
    note: str = Field(default="", max_length=4000)


class AcknowledgeDeliveryRequest(BaseModel):
    acknowledged_by_name: str = Field(default="", max_length=255)
    acknowledgement_note: str = Field(default="", max_length=4000)


class ClientAccessGrantItem(BaseModel):
    user_id: str = Field(min_length=1, max_length=36)
    can_acknowledge: bool = True


class UpdateProjectClientAccessRequest(BaseModel):
    grants: list[ClientAccessGrantItem] = Field(default_factory=list)


class ReopenDocumentRevisionRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=4000)


def build_delivery_router(
    *,
    settings: Settings,
    artifact_store: ArtifactStore,
    get_db: Callable[..., Any],
    get_actor: Callable[..., Any],
) -> APIRouter:
    router = APIRouter()

    @router.get("/api/v1/delivery-packages")
    def api_list_delivery_packages(
        project_id: str | None = Query(default=None),
        client: str | None = Query(default=None),
        source_locale: str | None = Query(default=None),
        target_locale: str | None = Query(default=None),
        status: str | None = Query(default=None),
        search: str | None = Query(default=None),
        date_from: str | None = Query(default=None),
        date_to: str | None = Query(default=None),
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        return list_delivery_packages(
            session,
            actor=actor,
            project_id=project_id,
            client_query=client,
            source_locale=source_locale,
            target_locale=target_locale,
            status_filter=status,
            search=search,
            date_from=date_from,
            date_to=date_to,
        )

    @router.post("/api/v1/projects/{project_id}/delivery-packages", status_code=201)
    def api_create_delivery_package(
        project_id: str,
        payload: CreateDeliveryPackageRequest,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        actor = revalidate_live_actor(session, actor, settings)
        return create_delivery_package(
            session,
            project_id=project_id,
            document_ids=payload.document_ids,
            title=payload.title,
            recipient_user_id=payload.recipient_user_id,
            recipient_name=payload.recipient_name,
            recipient_email=payload.recipient_email,
            recipient_organisation=payload.recipient_organisation,
            delivery_notes=payload.delivery_notes,
            internal_notes=payload.internal_notes,
            include_xliff=payload.include_xliff,
            supersedes_package_id=payload.supersedes_package_id,
            revision_reason=payload.revision_reason,
            auto_mark_ready=payload.auto_mark_ready,
            actor=actor,
            store=artifact_store,
            settings=settings,
        )

    @router.get("/api/v1/delivery-packages/{package_id}")
    def api_get_delivery_package(
        package_id: str,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        return get_delivery_package_detail(session, package_id=package_id, actor=actor)

    @router.patch("/api/v1/delivery-packages/{package_id}")
    def api_patch_delivery_package(
        package_id: str,
        payload: UpdateDeliveryPackageRequest,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        actor = revalidate_live_actor(session, actor, settings)
        return update_delivery_package_metadata(
            session,
            package_id=package_id,
            title=payload.title,
            recipient_user_id=payload.recipient_user_id,
            recipient_name=payload.recipient_name,
            recipient_email=payload.recipient_email,
            recipient_organisation=payload.recipient_organisation,
            delivery_notes=payload.delivery_notes,
            internal_notes=payload.internal_notes,
            actor=actor,
            store=artifact_store,
            settings=settings,
        )

    @router.post("/api/v1/delivery-packages/{package_id}/supporting-files", status_code=201)
    def api_attach_supporting_file(
        package_id: str,
        file: UploadFile = File(...),
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        actor = revalidate_live_actor(session, actor, settings)
        return attach_supporting_file_to_package(
            session,
            package_id=package_id,
            file_stream=file.file,
            filename=file.filename or "supporting_note.txt",
            actor=actor,
            store=artifact_store,
            settings=settings,
        )

    @router.post("/api/v1/delivery-packages/{package_id}/transition")
    def api_transition_delivery_package(
        package_id: str,
        payload: TransitionDeliveryPackageRequest,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        actor = revalidate_live_actor(session, actor, settings)
        return transition_delivery_package(
            session,
            package_id=package_id,
            target_status=payload.target_status,
            note=payload.note,
            actor=actor,
            store=artifact_store,
        )

    @router.post("/api/v1/delivery-packages/{package_id}/acknowledge")
    def api_acknowledge_delivery_package(
        package_id: str,
        payload: AcknowledgeDeliveryRequest,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        actor = revalidate_live_actor(session, actor, settings)
        return acknowledge_delivery_package(
            session,
            package_id=package_id,
            acknowledgement_note=payload.acknowledgement_note,
            acknowledged_by_name=payload.acknowledged_by_name,
            actor=actor,
        )

    @router.get("/api/v1/delivery-packages/{package_id}/manifest")
    def api_download_delivery_manifest(
        package_id: str,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> JSONResponse:
        require_roles(actor, {"admin", "pm", "client"}, "download delivery manifest")
        pkg = session.get(DeliveryPackage, package_id)
        if pkg is None or pkg.organisation_id != actor.organisation_id:
            raise CatDomainError(
                DiagnosticErrorCode.RESOURCE_NOT_FOUND,
                "Delivery package not found.",
                http_status=404,
            )
        if actor.role == "client":
            if pkg.status not in {"delivered", "acknowledged", "revised"} or not is_client_authorized_for_package(
                session, actor=actor, pkg=pkg
            ):
                raise CatDomainError(
                    DiagnosticErrorCode.AUTHORIZATION_DENIED,
                    "You are not authorized to access this delivery manifest.",
                    stage=ProcessingStage.ARTIFACT_VERIFY,
                    http_status=403,
                )
        if pkg.manifest_artifact_id:
            man_art = session.get(Artifact, pkg.manifest_artifact_id)
            if man_art is not None:
                raw_bytes = artifact_store.read_verified_bytes(man_art)
                return JSONResponse(
                    content=pkg.manifest_json or {},
                    headers={
                        "Content-Disposition": f'attachment; filename="{pkg.delivery_ref}_manifest.json"',
                        "X-Artifact-SHA256": man_art.sha256,
                        "X-Verified-Bytes": str(len(raw_bytes)),
                    },
                )
        return JSONResponse(content=pkg.manifest_json or {})

    @router.get("/api/v1/delivery-packages/{package_id}/download")
    def api_download_delivery_package_zip(
        package_id: str,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> FileResponse:
        require_roles(actor, {"admin", "pm", "client"}, "download delivery package")
        pkg = session.get(DeliveryPackage, package_id)
        if pkg is None or pkg.organisation_id != actor.organisation_id:
            raise CatDomainError(
                DiagnosticErrorCode.RESOURCE_NOT_FOUND,
                "Delivery package not found.",
                http_status=404,
            )
        if actor.role == "client":
            if pkg.status not in {"delivered", "acknowledged", "revised"} or not is_client_authorized_for_package(
                session, actor=actor, pkg=pkg
            ):
                raise CatDomainError(
                    DiagnosticErrorCode.AUTHORIZATION_DENIED,
                    "You are not authorized to download this delivery package.",
                    stage=ProcessingStage.ARTIFACT_VERIFY,
                    http_status=403,
                )
        if not pkg.package_artifact_id:
            raise CatDomainError(
                DiagnosticErrorCode.ARTIFACT_MISSING,
                "Delivery package archive is missing.",
                stage=ProcessingStage.ARTIFACT_VERIFY,
                http_status=404,
            )
        art = session.get(Artifact, pkg.package_artifact_id)
        if art is None or art.lifecycle_state in {"rejected", "quarantined", "archived"}:
            raise CatDomainError(
                DiagnosticErrorCode.ARTIFACT_MISSING,
                "Delivery package archive is expired or unavailable.",
                stage=ProcessingStage.ARTIFACT_VERIFY,
                http_status=410,
            )
        verified_path = artifact_store.acquire_verified_path(art)
        try:
            return FileResponse(
                path=verified_path,
                media_type=art.media_type,
                filename=pkg.package_filename or art.original_filename,
                background=BackgroundTask(artifact_store.release_verified_path, verified_path),
            )
        except Exception:
            artifact_store.release_verified_path(verified_path)
            raise

    # ── Project Client Portal Access Governance ──────────────────────────────

    @router.get("/api/v1/projects/{project_id}/client-access")
    def api_get_project_client_access(
        project_id: str,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        return list_project_client_access(session, project_id=project_id, actor=actor)

    @router.put("/api/v1/projects/{project_id}/client-access")
    def api_put_project_client_access(
        project_id: str,
        payload: UpdateProjectClientAccessRequest,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        actor = revalidate_live_actor(session, actor, settings)
        return update_project_client_access(
            session,
            project_id=project_id,
            grants=[g.model_dump() for g in payload.grants],
            actor=actor,
        )

    # ── Client Handover Workspace (Strictly Sanitized) ───────────────────────

    @router.get("/api/v1/handover/deliveries")
    def api_list_client_handover_deliveries(
        project_id: str | None = Query(default=None),
        status: str | None = Query(default=None),
        search: str | None = Query(default=None),
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        return list_client_handover_deliveries(
            session,
            actor=actor,
            project_id=project_id,
            status_filter=status,
            search=search,
        )

    @router.get("/api/v1/handover/deliveries/{package_id}")
    def api_get_client_handover_delivery_detail(
        package_id: str,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        return get_client_handover_delivery_detail(session, package_id=package_id, actor=actor)

    @router.get("/api/v1/handover/deliveries/{package_id}/evidence")
    def api_get_client_handover_delivery_evidence(
        package_id: str,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        """Read-only, sanitized verification evidence for one delivered package."""
        return get_client_handover_delivery_evidence(
            session,
            package_id=package_id,
            actor=actor,
            store=artifact_store,
            settings=settings,
        )

    @router.get("/api/v1/handover/deliveries/{package_id}/attestation")
    def api_get_client_handover_delivery_attestation(
        package_id: str,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> Response:
        """Detached signed attestation JSON for one package (read-only, byte-stable)."""
        filename, payload, digest = get_client_handover_attestation(
            session, package_id=package_id, actor=actor, store=artifact_store
        )
        return Response(
            content=payload,
            media_type="application/json",
            headers={
                "Content-Disposition": f'attachment; filename="{filename}"',
                # Lets a client compare the downloaded bytes against the manifest inventory.
                "ETag": f'"{digest}"',
                "Cache-Control": "no-store",
            },
        )

    @router.get("/api/v1/handover/deliveries/{package_id}/attestation/public-key")
    def api_get_client_handover_delivery_attestation_public_key(
        package_id: str,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        """Trusted public key information for an independent out-of-band verification."""
        return get_client_handover_attestation_public_key(
            session,
            package_id=package_id,
            actor=actor,
            store=artifact_store,
            settings=settings,
        )

    @router.post("/api/v1/handover/deliveries/{package_id}/acknowledge")
    def api_client_acknowledge_delivery(
        package_id: str,
        payload: AcknowledgeDeliveryRequest,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        actor = revalidate_live_actor(session, actor, settings)
        return acknowledge_delivery_package(
            session,
            package_id=package_id,
            acknowledgement_note=payload.acknowledgement_note,
            acknowledged_by_name=payload.acknowledged_by_name,
            actor=actor,
        )

    # ── Document Lifecycle Lineage & Controlled Revision Reopen ──────────────

    @router.get("/api/v1/documents/{document_id}/lifecycle")
    def api_get_document_lifecycle(
        document_id: str,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        return get_document_lifecycle_details(session, document_id=document_id, actor=actor)

    @router.post("/api/v1/documents/{document_id}/reopen-revision")
    def api_reopen_document_for_revision(
        document_id: str,
        payload: ReopenDocumentRevisionRequest,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        actor = revalidate_live_actor(session, actor, settings)
        return reopen_document_for_revision(
            session,
            document_id=document_id,
            reason=payload.reason,
            actor=actor,
        )

    # ── Operational Delivery & Handover Reporting ────────────────────────────

    @router.get("/api/v1/reports/deliveries")
    def api_get_delivery_operations_report(
        client: str | None = Query(default=None),
        project_id: str | None = Query(default=None),
        source_locale: str | None = Query(default=None),
        target_locale: str | None = Query(default=None),
        status: str | None = Query(default=None),
        date_from: str | None = Query(default=None),
        date_to: str | None = Query(default=None),
        search: str | None = Query(default=None),
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        return build_delivery_operations_report(
            session,
            actor=actor,
            client_query=client,
            project_id=project_id,
            source_locale=source_locale,
            target_locale=target_locale,
            status_filter=status,
            date_from=date_from,
            date_to=date_to,
            search=search,
        )

    return router
