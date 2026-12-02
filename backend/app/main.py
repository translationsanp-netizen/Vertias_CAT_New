"""FastAPI modular monolith entrypoint for TMU CAT Platform."""

from __future__ import annotations

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
import hmac
import logging
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, File, Form, Header, Query, Request, UploadFile
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload
from starlette.background import BackgroundTask

from app import site_scope
from app.api.enterprise_routes import build_enterprise_router, parse_iso_datetime
from app.api.api_platform_admin_routes import build_api_platform_admin_router
from app.api_platform.events import publish_glossary_updated, publish_project_created
from app.api.api_platform_routes import build_api_platform_router
from app.api.identity_admin_routes import build_identity_admin_router
from app.api.identity_sso_routes import build_identity_sso_router
from app.api.mt_routes import build_mt_router
from app.api.notification_routes import build_notification_router
from app.api.operations_routes import build_operations_router
from app.api.quality_routes import build_quality_router
from app.api.report_subscription_routes import build_report_subscription_router
from app.api.reporting_routes import build_client_reporting_router, build_reporting_router
from app.api.scim_routes import build_scim_router
from app.identity.scim.protocol import ScimError
from app.api.sla_routes import build_sla_router
from app.api.workflow_routes import build_workflow_router
from app.api.schemas import (
    CreateConceptRequest,
    CreateProjectRequest,
    CreateTermbaseRequest,
    CreateTmRequest,
    DocumentFindReplaceRequest,
    ExportDocxRequest,
    OverrideQaFindingRequest,
    PretranslateDocumentRequest,
    ReprocessPdfOcrRequest,
    RequestVisualPreviewRequest,
    SaveSegmentTargetRequest,
)
from app.config import REPO_ROOT, Settings, get_settings, is_serverless_environment

logger = logging.getLogger(__name__)
from app.db.models import (
    Artifact,
    AuditEvent,
    DocumentModel,
    ProcessingJob,
    Project,
    QaFinding,
    Segment,
    SourceFileVersion,
    TermConcept,
    Termbase,
    TmEntry,
    TranslationMemory,
    User,
    ensure_utc,
    utcnow,
)
from app.db.session import DatabaseManager
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.domain.identifiers import canonicalize_bcp47, is_rtl_locale
from app.filters.docx.sample_generator import generate_tmu_sample_docx_bytes
from app.interchange.tbx import (
    export_csv_glossary,
    export_tbx_bytes,
    import_csv_glossary,
    import_tbx_bytes,
)
from app.interchange.tmx import export_tmx_bytes, import_tmx_bytes
from app.api.delivery_routes import build_delivery_router
from app.qa.engine import normalize_qa_profile
from app.security.auth import (
    ActorContext,
    enforce_client_portal_boundary,
    ensure_sqlite_immediate_write_tx,
    resolve_actor,
    revalidate_live_actor,
)
from app.security.permissions import (
    ELIGIBLE_PM_ROLES,
    ELIGIBLE_REVIEWER_ASSIGNEE_ROLES,
    ELIGIBLE_TRANSLATOR_ASSIGNEE_ROLES,
    apply_audit_event_visibility_filter,
    apply_project_assignment_filter,
    get_accessible_termbase_ids,
    get_accessible_tm_ids,
    is_org_manager,
    is_sfv_accessible_to_actor,
    require_project_access,
    require_project_management_permission,
    require_resource_export_permission,
    require_resource_management_permission,
    require_termbase_read_access,
    require_tm_read_access,
    validate_org_termbase_reference,
    validate_org_tm_reference,
    validate_org_user_assignment,
)
from app.services.audit_service import record_audit_event
from app.services.delivery_service import authorize_artifact_download
from app.services.document_service import (
    analyze_document_tm_leverage,
    export_document_docx,
    export_document_xliff_package,
    get_document_details,
    get_documents_details_batch,
    ingest_docx_into_project,
    override_qa_finding,
    pretranslate_document_from_tm,
    serialize_project_summaries_batch,
    serialize_project_summary,
)
from app.services import quality_service
from app.services.preview_service import build_verified_document_preview
from app.services.project_resources import (
    get_project_tm_cascade,
    serialize_project_resource_bindings,
    sync_primary_resource_bindings,
)
from app.services.segment_service import (
    acquire_segment_lease,
    find_and_replace_in_document,
    get_segment_assistance,
    query_document_segments,
    save_segment_target,
)
from app.services.term_service import add_concept_with_terms, list_termbase_concepts
from app.services.tm_service import search_cascade_concordance, search_concordance
from app.services.password_reset_delivery import (
    PasswordResetDeliveryAdapter,
    create_password_reset_delivery_adapter,
)
from app.services.password_reset_outbox import PasswordResetOutboxWorker
from app.services.ocr_worker_client import (
    DEFAULT_LANGUAGE_METADATA,
    OcrWorkerClientProtocol,
    build_ocr_worker_client,
)
from app.services.mt_service import MtGatewayRuntime
from app.services.pdf_service import (
    get_pdf_document_state,
    reprocess_pdf_document_with_ocr,
    resolve_or_render_pdf_source_page_png,
)
from app.services.visual_preview_service import (
    HttpRenderSidecarClient,
    RenderSidecarClient,
    VisualPreviewRenderWorker,
    get_visual_preview_state,
    request_visual_preview_render,
    resolve_authorized_visual_preview_page,
    resolve_authorized_visual_preview_pdf,
)
from app.storage.artifacts import create_artifact_store


def create_app(
    custom_settings: Settings | None = None,
    *,
    password_reset_delivery_adapter: PasswordResetDeliveryAdapter | None = None,
    render_sidecar_client: RenderSidecarClient | None = None,
    ocr_worker_client: OcrWorkerClientProtocol | None = None,
) -> FastAPI:
    settings = custom_settings or get_settings()
    settings.validate_deployment_security()
    db_manager = DatabaseManager(settings)
    artifact_store = create_artifact_store(settings)
    reset_delivery_adapter = (
        password_reset_delivery_adapter or create_password_reset_delivery_adapter(settings)
    )
    reset_outbox_worker = PasswordResetOutboxWorker(
        session_factory=db_manager.session_factory,
        settings=settings,
        delivery_adapter=reset_delivery_adapter,
    )
    default_sidecar_client = render_sidecar_client or HttpRenderSidecarClient(
        base_url=settings.render_sidecar_url,
        shared_token=settings.render_sidecar_shared_token,
        timeout_seconds=settings.render_sidecar_timeout_seconds,
    )
    default_ocr_worker_client = ocr_worker_client or build_ocr_worker_client(settings)
    visual_preview_worker = VisualPreviewRenderWorker(
        session_factory=db_manager.session_factory,
        store=artifact_store,
        settings=settings,
        sidecar_client_getter=lambda: app.state.render_sidecar_client,
        poll_seconds=settings.render_worker_poll_seconds,
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncGenerator[None, None]:
        # Phase 24 — record which Public Suffix List revision decided the SSO cookie scope for this process.
        # The same-site decision is a security property, so "which data was it made with?" has to be answerable
        # from an incident, not inferred from a container's dependency versions.
        logger.info(
            "identity.site_scope: public_suffix_list=%s frontend_site=%s api_site=%s same_site=%s samesite=%s",
            site_scope.public_suffix_list_version(),
            site_scope.describe_site(settings.frontend_origin()).get("site", ""),
            site_scope.describe_site(settings.api_origin()).get("site", ""),
            not settings.sso_cross_site_cookies_required(),
            settings.sso_cookie_samesite(),
        )
        db_manager.initialize_for_runtime(create_tables_if_missing=True)
        reset_outbox_worker.start()
        active_sidecar_client = getattr(_app.state, "render_sidecar_client", None)
        if (
            settings.render_worker_enabled
            and active_sidecar_client is not None
            and active_sidecar_client.is_configured()
        ):
            visual_preview_worker.start()
        try:
            yield
        finally:
            visual_preview_worker.stop()
            reset_outbox_worker.stop()
            db_manager.engine.dispose()

    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        docs_url="/api/docs",
        redoc_url="/api/redoc",
        openapi_url="/api/openapi.json",
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.db_manager = db_manager
    app.state.artifact_store = artifact_store
    app.state.password_reset_delivery_adapter = reset_delivery_adapter
    app.state.password_reset_outbox_worker = reset_outbox_worker
    app.state.render_sidecar_client = default_sidecar_client
    app.state.visual_preview_worker = visual_preview_worker
    app.state.ocr_worker_client = default_ocr_worker_client

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.parsed_cors_origins(),
        # Phase 24 — the SSO handoff is delivered as a cookie. In the approved deployment the application is
        # served from a different origin (Cloudflare Pages) than this API (Render), so redeeming it is a
        # cross-origin request that must be allowed to carry credentials. That is only ever enabled when the
        # frontend origin is configured *and* it is an explicit entry in TMU_CAT_CORS_ORIGINS — never beside a
        # wildcard, which is the combination browsers reject and which `validate_public_origin_configuration`
        # already refuses in a hardened environment. Same-origin deployments keep `allow_credentials=False`.
        allow_credentials=bool(settings.frontend_origin())
        and "*" not in settings.parsed_cors_origins(),
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["Content-Disposition"],
    )

    expected_origin_token = settings.origin_shared_token.strip()
    if expected_origin_token:
        @app.middleware("http")
        async def _verify_cloudflare_origin_token(request: Request, call_next: Any) -> Any:
            if (
                request.method.upper() != "OPTIONS"
                and request.url.path.startswith("/api/")
                and request.url.path != "/api/v1/health"
            ):
                supplied = request.headers.get("X-TMU-Origin-Token", "")
                if not supplied or not hmac.compare_digest(supplied, expected_origin_token):
                    return JSONResponse(
                        status_code=403,
                        content={
                            "error_code": "ORIGIN_TOKEN_REJECTED",
                            "stage": "origin_security",
                            "message": "Direct origin access is forbidden; traffic must traverse the authorized gateway.",
                        },
                    )
            return await call_next(request)

    _SENSITIVE_VALIDATION_FIELDS = frozenset(
        {
            "password",
            "current_password",
            "new_password",
            "reset_password",
            "token",
            "reset_token",
            "access_token",
            "secret",
            "code",
            "totp_code",
            "recovery_code",
            "challenge_token",
            "step_up_token",
            "otpauth_uri",
            "mfa_encryption_keys",
            "mfa_hmac_secret",
        }
    )

    @app.exception_handler(RequestValidationError)
    async def _handle_validation_error(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        sanitized_errors: list[dict[str, Any]] = []
        for err in exc.errors():
            item = dict(err)
            loc = item.get("loc") or ()
            if any(str(part).lower() in _SENSITIVE_VALIDATION_FIELDS for part in loc):
                if "input" in item:
                    item["input"] = "[REDACTED]"
                if "ctx" in item and isinstance(item["ctx"], dict):
                    item["ctx"] = {
                        k: ("[REDACTED]" if isinstance(v, str) else v)
                        for k, v in item["ctx"].items()
                    }
            sanitized_errors.append(item)
        return JSONResponse(
            status_code=422,
            content={"detail": jsonable_encoder(sanitized_errors)},
        )

    @app.exception_handler(ScimError)
    async def _handle_scim_error(_request: Request, exc: ScimError) -> JSONResponse:
        """Render a SCIM protocol failure as an RFC 7644 §3.12 body.

        Registered globally rather than per-route because a SCIM error can be raised from the authentication
        dependency, before any handler runs — a token that fails to resolve must still receive a SCIM-shaped
        401 rather than the platform's default JSON error.
        """
        headers = dict(getattr(exc, "headers", None) or {})
        headers.setdefault("Content-Type", "application/scim+json")
        headers.setdefault("Cache-Control", "no-store")
        body = exc.to_body() if exc.status != 304 else None
        return JSONResponse(status_code=exc.status, content=body, headers=headers)

    @app.exception_handler(CatDomainError)
    async def _handle_domain_error(_request: Request, exc: CatDomainError) -> JSONResponse:
        headers: dict[str, str] | None = None
        retry_s = (exc.diagnostics or {}).get("retry_after_seconds")
        if exc.http_status == 429 and retry_s is not None:
            headers = {"Retry-After": str(max(1, int(retry_s)))}
        return JSONResponse(
            status_code=exc.http_status,
            content=exc.to_payload(),
            headers=headers,
        )

    def get_db() -> Any:
        yield from db_manager.get_session()

    def get_actor(
        request: Request,
        session: Session = Depends(get_db),
        authorization: str | None = Header(default=None),
        x_tmu_actor_id: str | None = Header(default=None),
    ) -> ActorContext:
        actor = resolve_actor(
            session,
            settings,
            actor_header=x_tmu_actor_id,
            authorization_header=authorization,
            allow_unverified_mfa_for_logout=(request.url.path == "/api/v1/auth/logout"),
        )
        enforce_client_portal_boundary(actor, request.url.path)
        return actor

    # ── Health, Diagnostics & Actors ──────────────────────────────────────────

    @app.get("/api/v1/health")
    def health_diagnostics(session: Session = Depends(get_db)) -> dict[str, Any]:
        # Lightweight database liveness probe without disclosing global tenant/artifact counts.
        session.scalar(select(1))
        missing_artifacts = 0
        if artifact_store.backend_kind == "local":
            artifact_rows = session.scalars(select(Artifact).limit(100)).all()
            for art in artifact_rows:
                if not artifact_store.is_artifact_present(art):
                    missing_artifacts += 1

        return {
            "status": "healthy" if missing_artifacts == 0 else "degraded",
            "app_name": settings.app_name,
            "version": settings.app_version,
            "environment": settings.environment,
            "database_dialect": db_manager.engine.dialect.name,
            "storage_backend": artifact_store.backend_kind,
            "supported_formats_v1": {
                "documents": [
                    "docx",
                    "xlsx",
                    "pptx",
                    "html",
                    "xml",
                    "md",
                    "json",
                    "idml",
                    "xliff",
                    "yaml",
                    "po",
                    "pot",
                    "resx",
                    "android_resources",
                    "apple_strings",
                    "apple_stringsdict",
                    "xcstrings",
                    "sdlxliff",
                    "mqxliff",
                    "mxliff",
                    "txlf",
                    "xliff2",
                    "xliff21",
                    "xliff22",
                ],
                "pdf_extraction": ["pdf (native/ocr/hybrid -> pdf_translated_docx)"],
                "interchange": [
                    "tmx (1.4b)",
                    "tbx (ISO 30042)",
                    "csv (glossary)",
                    "xliff (1.2 export)",
                    "sdlxliff (SDL Trados Studio bilingual)",
                    "mqxliff (memoQ bilingual)",
                    "mxliff (Phrase/Memsource bilingual)",
                    "xliff2 (OASIS XLIFF 2.0 core, 2014)",
                    "xliff21 (OASIS XLIFF 2.1, 2018; core + ITS/Change-Tracking preservation)",
                    "xliff22 (OASIS XLIFF 2.2 Committee Specification, 2025-03-13; core + "
                    "Plural/Gender/Select variants + ITS preservation)",
                ],
            },
            "limits": {
                "max_upload_bytes": settings.max_upload_bytes,
                "max_zip_entries": settings.max_zip_entries,
                "max_uncompressed_bytes": settings.max_uncompressed_bytes,
                "max_compression_ratio": settings.max_compression_ratio,
            },
        }

    @app.get("/api/v1/actors")
    def list_workspace_actors(
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        users_stmt = select(User).where(
            User.organisation_id == actor.organisation_id,
            User.is_active.is_(True),
        )
        if not is_org_manager(actor):
            users_stmt = users_stmt.where(User.role != "client")
        users = session.scalars(users_stmt.order_by(User.created_at.asc())).all()
        env_norm = settings.environment.strip().lower()
        is_hardened = env_norm in {"staging", "production"} or env_norm.startswith(
            ("prod", "vercel-production")
        )
        return {
            "dev_quick_switch_enabled": bool(
                settings.allow_dev_actor_header
                and not settings.require_authenticated_session
                and not is_hardened
            ),
            "items": [
                {
                    "id": u.id,
                    "email": u.email,
                    "display_name": u.display_name,
                    "role": u.role,
                    "job_title": u.job_title,
                    "organisation_id": u.organisation_id,
                }
                for u in users
            ],
        }

    # ── Projects (DEF-002 Single Authoritative Source of Truth) ──────────────

    def _serialize_project_summary(
        session: Session,
        p: Project,
        actor: ActorContext | None = None,
    ) -> dict[str, Any]:
        return serialize_project_summary(session, p, actor=actor)

    def _read_bounded_upload_bytes(upload: UploadFile, max_bytes: int) -> bytes:
        raw = upload.file.read(max_bytes + 1)
        if len(raw) == 0:
            raise CatDomainError(
                DiagnosticErrorCode.UPLOAD_EMPTY_FILE,
                "Uploaded file is empty (0 bytes).",
                stage=ProcessingStage.UPLOAD_STREAM,
                recovery_hint="Select a non-empty supported file and upload again.",
            )
        if len(raw) > max_bytes:
            raise CatDomainError(
                DiagnosticErrorCode.UPLOAD_TOO_LARGE,
                f"Uploaded stream exceeds configured limit ({max_bytes} bytes).",
                stage=ProcessingStage.UPLOAD_STREAM,
                http_status=413,
                recovery_hint="Split the file or adjust TMU_CAT_MAX_UPLOAD_BYTES.",
                diagnostics={"max_upload_bytes": max_bytes},
            )
        return raw

    @app.get("/api/v1/projects")
    def list_projects(
        search: str | None = Query(default=None),
        status: str | None = Query(default=None),  # active | archived | all | specific
        include_archived: bool = Query(default=False),
        sort_by: str = Query(default="updated_desc"),  # updated_desc | name_asc | due_asc | progress_desc
        offset: int = Query(default=0, ge=0),
        limit: int = Query(default=100, ge=1, le=500),
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        stmt = select(Project).where(Project.organisation_id == actor.organisation_id)
        stmt = apply_project_assignment_filter(stmt, actor)
        if status and status != "all":
            stmt = stmt.where(Project.status == status)
        elif not include_archived and status != "all":
            stmt = stmt.where(Project.status != "archived")

        if search and search.strip():
            q = f"%{search.strip()}%"
            stmt = stmt.where(
                Project.name.ilike(q)
                | Project.description.ilike(q)
                | Project.client_name.ilike(q)
                | Project.domain.ilike(q)
            )

        projects = session.scalars(stmt.order_by(Project.updated_at.desc())).all()
        summaries = serialize_project_summaries_batch(session, projects, actor=actor)

        if sort_by == "name_asc":
            summaries.sort(key=lambda x: x["name"].lower())
        elif sort_by == "due_asc":
            summaries.sort(key=lambda x: (x["due_at"] is None, x["due_at"] or ""))
        elif sort_by == "progress_desc":
            summaries.sort(key=lambda x: x["completion_pct"], reverse=True)

        total = len(summaries)
        paged = summaries[offset : offset + limit]
        return {"total": total, "items": paged}

    @app.post("/api/v1/projects", status_code=201)
    def create_project(
        payload: CreateProjectRequest,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        actor = revalidate_live_actor(session, actor, settings)
        require_project_management_permission(actor, "create project")
        src_loc = canonicalize_bcp47(payload.source_locale)
        tgt_loc = canonicalize_bcp47(payload.target_locale)

        validated_tm = validate_org_tm_reference(
            session,
            payload.primary_tm_id,
            organisation_id=actor.organisation_id,
            source_locale=src_loc,
            target_locale=tgt_loc,
        )
        validated_tb = validate_org_termbase_reference(
            session,
            payload.primary_termbase_id,
            organisation_id=actor.organisation_id,
        )
        validated_pm = validate_org_user_assignment(
            session,
            payload.project_manager_id,
            organisation_id=actor.organisation_id,
            allowed_roles=ELIGIBLE_PM_ROLES,
            field_label="project manager",
        )
        validated_tr = validate_org_user_assignment(
            session,
            payload.default_translator_id,
            organisation_id=actor.organisation_id,
            allowed_roles=ELIGIBLE_TRANSLATOR_ASSIGNEE_ROLES,
            field_label="default translator",
        )
        validated_rv = validate_org_user_assignment(
            session,
            payload.default_reviewer_id,
            organisation_id=actor.organisation_id,
            allowed_roles=ELIGIBLE_REVIEWER_ASSIGNEE_ROLES,
            field_label="default reviewer",
        )

        tm_id = validated_tm.id if validated_tm is not None else None
        tb_id = validated_tb.id if validated_tb is not None else None

        if payload.create_default_resources:
            if not tm_id:
                tm = TranslationMemory(
                    organisation_id=actor.organisation_id,
                    name=f"{payload.name.strip()} — Project TM",
                    description=f"Writable project TM ({src_loc} -> {tgt_loc})",
                    source_locale=src_loc,
                    target_locale=tgt_loc,
                    is_writable=True,
                )
                session.add(tm)
                session.flush()
                tm_id = tm.id
            if not tb_id:
                tb = Termbase(
                    organisation_id=actor.organisation_id,
                    name=f"{payload.name.strip()} — Project Termbase",
                    description="Concept-oriented project glossary",
                )
                session.add(tb)
                session.flush()
                tb_id = tb.id

        proj = Project(
            organisation_id=actor.organisation_id,
            name=payload.name.strip(),
            description=payload.description.strip(),
            client_name=payload.client_name.strip(),
            domain=payload.domain.strip() or "general",
            source_locale=src_loc,
            target_locale=tgt_loc,
            status="active",
            primary_tm_id=tm_id,
            primary_termbase_id=tb_id,
            project_manager_id=validated_pm.id if validated_pm is not None else actor.user_id,
            default_translator_id=validated_tr.id if validated_tr is not None else None,
            default_reviewer_id=validated_rv.id if validated_rv is not None else None,
            due_at=parse_iso_datetime(payload.due_at),
            qa_settings_json=normalize_qa_profile(payload.qa_settings) if payload.qa_settings else {},
            created_by=actor.user_id,
        )
        session.add(proj)
        session.flush()
        sync_primary_resource_bindings(session, proj)

        record_audit_event(
            session,
            organisation_id=actor.organisation_id,
            project_id=proj.id,
            actor_id=actor.user_id,
            action="project.created",
            entity_type="project",
            entity_id=proj.id,
            summary=f"Created project '{proj.name}' ({src_loc} -> {tgt_loc}).",
        )
        # Phase 25 — a webhook event is queued in the same transaction as the project (§`app.api_platform.events`).
        publish_project_created(
            session,
            organisation_id=actor.organisation_id,
            project_id=proj.id,
            name=proj.name,
            source_locale=src_loc,
            target_locale=tgt_loc,
            created_by_id=actor.user_id,
        )
        session.commit()
        return get_project_detail(proj.id, session=session, actor=actor)

    @app.get("/api/v1/projects/{project_id}")
    def get_project_detail(
        project_id: str,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        proj = require_project_access(session, project_id, actor)

        all_sfvs = session.scalars(
            select(SourceFileVersion)
            .where(SourceFileVersion.project_id == proj.id)
            .order_by(SourceFileVersion.created_at.desc())
        ).all()
        sfvs = [
            sfv
            for sfv in all_sfvs
            if is_sfv_accessible_to_actor(sfv, proj, actor)
        ]

        # DEF-002 Fix: `documents` strictly contains active ('ready') document versions so
        # len(documents) ALWAYS matches `active_documents_count` 1:1. Superseded historical
        # versions are returned explicitly in `version_history`.
        details_by_sfv = get_documents_details_batch(session, sfvs, actor)
        documents: list[dict[str, Any]] = []
        version_history: list[dict[str, Any]] = []
        for sfv in sfvs:
            detail = details_by_sfv.get(sfv.id)
            if detail is not None:
                if sfv.state == "ready":
                    documents.append(detail)
                else:
                    version_history.append(detail)

        visible_sfv_ids = {sfv.id for sfv in sfvs}
        visible_doc_ids = {d["id"] for d in documents} | {d["id"] for d in version_history}

        jobs_stmt = select(ProcessingJob).where(ProcessingJob.project_id == proj.id)
        if not is_org_manager(actor):
            if visible_sfv_ids:
                jobs_stmt = jobs_stmt.where(ProcessingJob.source_file_version_id.in_(visible_sfv_ids))
            else:
                jobs_stmt = jobs_stmt.where(ProcessingJob.id == "__none__")
        jobs = session.scalars(jobs_stmt.order_by(ProcessingJob.created_at.desc()).limit(25)).all()

        audit_stmt = apply_audit_event_visibility_filter(
            select(AuditEvent).where(AuditEvent.project_id == proj.id),
            actor,
        )
        audits = list(
            session.scalars(audit_stmt.order_by(AuditEvent.created_at.desc()).limit(30)).all()
        )

        resource_bindings = serialize_project_resource_bindings(session, proj)
        total_tm_entries = sum(int(b["entry_count"]) for b in resource_bindings["tm_bindings"])
        total_tb_concepts = sum(int(b["concept_count"]) for b in resource_bindings["termbase_bindings"])

        summary_payload = _serialize_project_summary(session, proj, actor=actor)
        if not is_org_manager(actor):
            summary_payload["active_documents_count"] = len(documents)
            summary_payload["documents_count"] = len(documents)

        return {
            **summary_payload,
            "qa_settings": normalize_qa_profile(proj.qa_settings_json),
            "resource_bindings": resource_bindings,
            "tm_entry_count": int(total_tm_entries),
            "termbase_concept_count": int(total_tb_concepts),
            "documents": documents,
            "version_history": version_history,
            "recent_jobs": [
                {
                    "id": j.id,
                    "job_type": j.job_type,
                    "state": j.state,
                    "current_stage": j.current_stage,
                    "error_code": j.error_code,
                    "user_message": j.user_message,
                    "diagnostics": j.diagnostics_json or {},
                    "output_artifact_id": j.output_artifact_id,
                    "created_at": j.created_at.isoformat() if j.created_at else None,
                }
                for j in jobs
            ],
            "audit_events": [
                {
                    "id": a.id,
                    "action": a.action,
                    "entity_type": a.entity_type,
                    "entity_id": a.entity_id,
                    "actor_id": a.actor_id,
                    "summary": a.summary,
                    "metadata": a.metadata_json or {},
                    "created_at": a.created_at.isoformat() if a.created_at else None,
                }
                for a in audits
            ],
        }

    # ── Document Upload, Sample Generator, Segments, Preview, Export ─────────

    @app.get("/api/v1/ocr/capabilities")
    def read_ocr_worker_capabilities(
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        enforce_client_portal_boundary(actor, "query OCR worker capabilities")
        active_ocr_client = getattr(app.state, "ocr_worker_client", None)
        caps = active_ocr_client.get_capabilities() if active_ocr_client is not None else {}
        inst_langs = list(caps.get("installed_lang_packs") or [])
        return {
            "configured": bool(caps.get("configured", False)),
            "available": bool(caps.get("available", False)),
            "engine_name": caps.get("engine_name"),
            "engine_version": caps.get("engine_version"),
            "installed_lang_packs": inst_langs,
            "installed_languages": inst_langs,
            "language_packs": list(caps.get("language_details") or DEFAULT_LANGUAGE_METADATA),
            "language_details": list(caps.get("language_details") or DEFAULT_LANGUAGE_METADATA),
            "reason": caps.get("reason"),
            "unavailable_reason": caps.get("reason")
            or ("OCR worker is not configured." if not caps.get("configured") else None),
            "limits": {
                "max_pdf_pages": settings.max_pdf_pages,
                "ocr_worker_default_dpi": settings.ocr_worker_default_dpi,
                "max_pdf_page_preview_dpi": settings.max_pdf_page_preview_dpi,
            },
        }

    @app.post("/api/v1/projects/{project_id}/documents", status_code=201)
    def upload_project_document(
        project_id: str,
        file: UploadFile = File(...),
        translate_headers_footers: bool = Form(default=True),
        translate_footnotes: bool = Form(default=True),
        translate_comments: bool = Form(default=True),
        pdf_extraction_mode: str = Form(default="auto"),
        ocr_languages: str | None = Form(default=None),
        pdf_ocr_dpi: int | None = Form(default=None),
        idempotency_key: str | None = Form(default=None),
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        actor = revalidate_live_actor(session, actor, settings)
        require_project_management_permission(actor, "upload project source document")
        ext_opts: dict[str, Any] = {
            "translate_headers_footers": translate_headers_footers,
            "translate_footnotes": translate_footnotes,
            "translate_comments": translate_comments,
            "pdf_extraction_mode": pdf_extraction_mode,
        }
        if ocr_languages:
            ext_opts["ocr_languages"] = [
                tok.strip().lower() for tok in ocr_languages.split(",") if tok.strip()
            ]
        if pdf_ocr_dpi is not None:
            ext_opts["pdf_ocr_dpi"] = pdf_ocr_dpi
        return ingest_docx_into_project(
            session,
            project_id=project_id,
            file_bytes=file.file,
            filename=file.filename or "document.docx",
            extraction_options=ext_opts,
            idempotency_key=idempotency_key,
            actor=actor,
            store=artifact_store,
            settings=settings,
            ocr_worker_client=app.state.ocr_worker_client,
        )

    @app.post("/api/v1/projects/{project_id}/sample-docx", status_code=201)
    def ingest_sample_docx_into_project(
        project_id: str,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        actor = revalidate_live_actor(session, actor, settings)
        require_project_management_permission(actor, "generate sample project document")
        sample_bytes = generate_tmu_sample_docx_bytes()
        return ingest_docx_into_project(
            session,
            project_id=project_id,
            file_bytes=sample_bytes,
            filename="TMU_Procurement_Agreement_Sample.docx",
            extraction_options={
                "translate_headers_footers": True,
                "translate_footnotes": True,
                "translate_comments": True,
            },
            actor=actor,
            store=artifact_store,
            settings=settings,
        )

    @app.get("/api/v1/documents/{document_id}")
    def read_document_info(
        document_id: str,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        return get_document_details(session, document_id, actor)

    @app.get("/api/v1/documents/{document_id}/segments")
    def list_document_segments(
        document_id: str,
        search: str | None = Query(default=None),
        status: str | None = Query(default=None),
        story: str | None = Query(default=None),
        page: int | None = Query(default=None, ge=1),
        qa: str | None = Query(default=None),
        origin: str | None = Query(default=None),
        repetitions_only: bool = Query(default=False),
        has_comments: bool = Query(default=False),
        has_tracked_changes: bool = Query(default=False),
        tracked_change_status: str | None = Query(default=None),
        offset: int = Query(default=0, ge=0),
        limit: int = Query(default=500, ge=1, le=2000),
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        doc_info = get_document_details(session, document_id, actor)
        # Phase 21 — the human-quality signal is aggregated for *the requested window only*: one grouped
        # query whose filter is `segment_id IN (this page)`, not one per segment and not the whole document.
        # A 1,000-segment document therefore costs the same as a 100-segment one for a 100-segment page.
        def _window_quality(segment_ids: list[str]) -> dict[str, Any]:
            return quality_service.open_finding_counts(
                session,
                organisation_id=actor.organisation_id,
                segment_ids=segment_ids,
            )

        return query_document_segments(
            session,
            document_id=doc_info["id"],
            search=search,
            status_filter=status,
            story_filter=story,
            page_filter=page,
            qa_filter=qa,
            origin_filter=origin,
            repetitions_only=repetitions_only,
            has_comments=has_comments,
            has_tracked_changes=has_tracked_changes,
            tracked_change_status=tracked_change_status,
            offset=offset,
            limit=limit,
            quality_loader=_window_quality,
        )

    @app.get("/api/v1/documents/{document_id}/analysis")
    def read_document_leverage_analysis(
        document_id: str,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        return analyze_document_tm_leverage(
            session,
            document_id=document_id,
            actor=actor,
        )

    @app.post("/api/v1/documents/{document_id}/pretranslate")
    def run_document_pretranslate(
        document_id: str,
        payload: PretranslateDocumentRequest,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        ensure_sqlite_immediate_write_tx(session)
        actor = revalidate_live_actor(session, actor, settings)
        return pretranslate_document_from_tm(
            session,
            document_id=document_id,
            min_score=payload.min_score,
            confirm_exact=payload.confirm_exact,
            overwrite_drafts=payload.overwrite_drafts,
            propagate_repetitions=payload.propagate_repetitions,
            actor=actor,
            settings=settings,
            _actor_revalidated=True,
        )

    @app.post("/api/v1/documents/{document_id}/replace")
    def run_document_find_replace(
        document_id: str,
        payload: DocumentFindReplaceRequest,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        if not payload.preview_only:
            ensure_sqlite_immediate_write_tx(session)
        actor = revalidate_live_actor(session, actor, settings)
        return find_and_replace_in_document(
            session,
            document_id=document_id,
            find_text=payload.find_text,
            replace_text=payload.replace_text,
            search_in=payload.search_in,
            match_case=payload.match_case,
            whole_word=payload.whole_word,
            segment_ids=payload.segment_ids,
            preview_only=payload.preview_only,
            keep_confirmed=payload.keep_confirmed,
            actor=actor,
            settings=settings,
            _actor_revalidated=True,
        )

    @app.get("/api/v1/documents/{document_id}/preview")
    def read_document_structural_preview(
        document_id: str,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        return build_verified_document_preview(
            session,
            document_or_version_id=document_id,
            actor=actor,
            store=artifact_store,
        )

    @app.get("/api/v1/documents/{document_id}/pdf")
    def read_pdf_document_extraction_state(
        document_id: str,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        return get_pdf_document_state(
            session,
            document_or_version_id=document_id,
            actor=actor,
            settings=settings,
            ocr_worker_client=app.state.ocr_worker_client,
        )

    @app.get("/api/v1/documents/{document_id}/pdf/pages/{page_number}.png")
    def read_pdf_source_page_png(
        document_id: str,
        page_number: int,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> FileResponse:
        img_art = resolve_or_render_pdf_source_page_png(
            session,
            document_or_version_id=document_id,
            page_number=page_number,
            actor=actor,
            store=artifact_store,
            settings=settings,
        )
        authorize_artifact_download(session, actor=actor, artifact=img_art)
        verified_path = artifact_store.acquire_verified_path(img_art)
        try:
            return FileResponse(
                path=verified_path,
                media_type="image/png",
                filename=img_art.original_filename,
                headers={
                    "X-Content-Type-Options": "nosniff",
                    "Content-Security-Policy": "default-src 'none'; sandbox",
                    "Cache-Control": "private, no-store",
                },
                background=BackgroundTask(artifact_store.release_verified_path, verified_path),
            )
        except Exception:
            artifact_store.release_verified_path(verified_path)
            raise

    @app.post("/api/v1/documents/{document_id}/pdf/reprocess-ocr")
    def run_pdf_reprocess_with_ocr(
        document_id: str,
        payload: ReprocessPdfOcrRequest,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        ensure_sqlite_immediate_write_tx(session)
        actor = revalidate_live_actor(session, actor, settings)
        return reprocess_pdf_document_with_ocr(
            session,
            document_or_version_id=document_id,
            actor=actor,
            store=artifact_store,
            settings=settings,
            ocr_worker_client=app.state.ocr_worker_client,
            mode=payload.mode,
            pages=payload.pages,
            ocr_languages=payload.ocr_languages,
            dpi=payload.dpi,
            carry_over_translations=payload.carry_over_translations,
            idempotency_key=payload.idempotency_key,
        )

    @app.get("/api/v1/documents/{document_id}/visual-preview")
    def read_document_visual_preview(
        document_id: str,
        mode: str = Query(default="target"),
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        return get_visual_preview_state(
            session,
            document_or_version_id=document_id,
            actor=actor,
            store=artifact_store,
            sidecar_client=app.state.render_sidecar_client,
            mode=mode,
        )

    @app.post("/api/v1/documents/{document_id}/visual-preview")
    def trigger_document_visual_preview(
        document_id: str,
        payload: RequestVisualPreviewRequest,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> JSONResponse:
        ensure_sqlite_immediate_write_tx(session)
        actor = revalidate_live_actor(session, actor, settings)
        state_payload, newly_enqueued = request_visual_preview_render(
            session,
            document_or_version_id=document_id,
            actor=actor,
            store=artifact_store,
            settings=settings,
            sidecar_client=app.state.render_sidecar_client,
            mode=payload.mode,
            dpi=payload.dpi,
            force_refresh=payload.force_refresh,
        )
        if newly_enqueued and settings.render_worker_enabled:
            visual_preview_worker.notify()
        status_code = 202 if newly_enqueued else 200
        return JSONResponse(status_code=status_code, content=state_payload)

    @app.get("/api/v1/documents/{document_id}/visual-preview/renders/{render_id}/pdf")
    def download_visual_preview_pdf(
        document_id: str,
        render_id: str,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> FileResponse:
        _render, pdf_art = resolve_authorized_visual_preview_pdf(
            session,
            document_or_version_id=document_id,
            render_id=render_id,
            actor=actor,
        )
        authorize_artifact_download(session, actor=actor, artifact=pdf_art)
        verified_path = artifact_store.acquire_verified_path(pdf_art)
        try:
            return FileResponse(
                path=verified_path,
                media_type="application/pdf",
                filename=pdf_art.original_filename,
                headers={
                    "X-Content-Type-Options": "nosniff",
                    "Content-Security-Policy": "default-src 'none'; sandbox",
                    "Cache-Control": "private, no-store",
                },
                background=BackgroundTask(artifact_store.release_verified_path, verified_path),
            )
        except Exception:
            artifact_store.release_verified_path(verified_path)
            raise

    @app.get("/api/v1/documents/{document_id}/visual-preview/renders/{render_id}/pages/{page_number}.png")
    def read_visual_preview_page_png(
        document_id: str,
        render_id: str,
        page_number: int,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> FileResponse:
        _render, _page, img_art = resolve_authorized_visual_preview_page(
            session,
            document_or_version_id=document_id,
            render_id=render_id,
            page_number=page_number,
            actor=actor,
        )
        authorize_artifact_download(session, actor=actor, artifact=img_art)
        verified_path = artifact_store.acquire_verified_path(img_art)
        try:
            return FileResponse(
                path=verified_path,
                media_type="image/png",
                filename=img_art.original_filename,
                headers={
                    "X-Content-Type-Options": "nosniff",
                    "Content-Security-Policy": "default-src 'none'; sandbox",
                    "Cache-Control": "private, no-store",
                },
                background=BackgroundTask(artifact_store.release_verified_path, verified_path),
            )
        except Exception:
            artifact_store.release_verified_path(verified_path)
            raise

    @app.get("/api/v1/documents/{document_id}/qa")
    def read_document_qa_summary(
        document_id: str,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        doc_info = get_document_details(session, document_id, actor)
        segs = session.scalars(
            select(Segment)
            .where(Segment.document_id == doc_info["id"])
            .options(selectinload(Segment.qa_findings))
            .order_by(Segment.ordinal.asc())
        ).all()
        findings_out: list[dict[str, Any]] = []
        open_errors = 0
        open_warnings = 0
        for s in segs:
            for f in s.qa_findings:
                if f.revision_no != s.current_revision_no:
                    continue
                st = "overridden" if f.overridden else "open"
                if st == "open":
                    if f.severity == "error":
                        open_errors += 1
                    elif f.severity == "warning":
                        open_warnings += 1
                findings_out.append(
                    {
                        "id": f.id,
                        "segment_id": s.id,
                        "segment_ordinal": s.ordinal,
                        "rule_id": f.rule_id,
                        "severity": f.severity,
                        "category": f.scope,
                        "message": f.message,
                        "status": st,
                        "can_override": f.can_override,
                        "overridden_reason": f.override_reason,
                    }
                )
        return {
            "document_id": document_id,
            "total_open_errors": open_errors,
            "total_open_warnings": open_warnings,
            "export_ready": open_errors == 0,
            "findings": findings_out,
        }

    @app.get("/api/v1/projects/{project_id}/audit")
    def read_project_audit_trail(
        project_id: str,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        require_project_management_permission(actor, "view project audit trail")
        proj = require_project_access(session, project_id, actor)
        audits = session.scalars(
            select(AuditEvent)
            .where(AuditEvent.project_id == proj.id)
            .order_by(AuditEvent.created_at.desc())
            .limit(100)
        ).all()
        return {
            "items": [
                {
                    "id": a.id,
                    "action": a.action,
                    "entity_type": a.entity_type,
                    "entity_id": a.entity_id,
                    "actor_id": a.actor_id,
                    "summary": a.summary,
                    "details": a.metadata_json or {},
                    "created_at": a.created_at.isoformat() if a.created_at else "",
                }
                for a in audits
            ]
        }

    @app.post("/api/v1/documents/{document_id}/export")
    def create_docx_export(
        document_id: str,
        payload: ExportDocxRequest,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        actor = revalidate_live_actor(session, actor, settings)
        artifact, _bytes, report = export_document_docx(
            session,
            document_id=document_id,
            require_all_confirmed=payload.require_all_confirmed,
            actor=actor,
            store=artifact_store,
            settings=settings,
            notes=payload.notes,
        )
        return {
            **report,
            "download_url": f"/api/v1/artifacts/{artifact.id}/download",
        }

    @app.post("/api/v1/documents/{document_id}/export-xliff")
    def create_xliff_export(
        document_id: str,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        actor = revalidate_live_actor(session, actor, settings)
        artifact, _bytes = export_document_xliff_package(
            session,
            document_id=document_id,
            actor=actor,
            store=artifact_store,
        )
        return {
            "export_artifact_id": artifact.id,
            "export_filename": artifact.original_filename,
            "sha256": artifact.sha256,
            "download_url": f"/api/v1/artifacts/{artifact.id}/download",
        }

    @app.get("/api/v1/artifacts/{artifact_id}/download")
    def download_verified_artifact(
        artifact_id: str,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> FileResponse:
        art = session.get(Artifact, artifact_id)
        if art is None or art.organisation_id != actor.organisation_id:
            raise CatDomainError(
                DiagnosticErrorCode.RESOURCE_NOT_FOUND,
                f"Artifact '{artifact_id}' not found.",
                http_status=404,
            )
        authorize_artifact_download(session, actor=actor, artifact=art)
        verified_path = artifact_store.acquire_verified_path(art)
        try:
            return FileResponse(
                path=verified_path,
                media_type=art.media_type,
                filename=art.original_filename,
                headers={
                    "X-Content-Type-Options": "nosniff",
                    "Content-Security-Policy": "default-src 'none'; sandbox",
                    "Cache-Control": "private, no-store",
                },
                background=BackgroundTask(artifact_store.release_verified_path, verified_path),
            )
        except Exception:
            artifact_store.release_verified_path(verified_path)
            raise

    # ── Segment Editing, Assistance, Leases & QA Overrides ───────────────────

    @app.put("/api/v1/segments/{segment_id}/target")
    def update_segment_target(
        segment_id: str,
        payload: SaveSegmentTargetRequest,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        return save_segment_target(
            session,
            segment_id=segment_id,
            target_text=payload.target_text,
            requested_status=payload.status,
            based_on_revision_no=payload.based_on_revision_no,
            idempotency_key=payload.idempotency_key,
            origin=payload.origin,
            comment=payload.comment,
            propagate_repetitions=payload.propagate_repetitions,
            track_changes=payload.track_changes,
            actor=actor,
            settings=settings,
        )

    @app.post("/api/v1/segments/{segment_id}/lease")
    def lease_segment(
        segment_id: str,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        return acquire_segment_lease(
            session,
            segment_id=segment_id,
            actor=actor,
            settings=settings,
        )

    @app.get("/api/v1/segments/{segment_id}/assistance")
    def read_segment_assistance(
        segment_id: str,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        return get_segment_assistance(session, segment_id=segment_id, actor=actor)

    @app.post("/api/v1/qa-findings/{finding_id}/override")
    def override_finding(
        finding_id: str,
        payload: OverrideQaFindingRequest,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        ensure_sqlite_immediate_write_tx(session)
        actor = revalidate_live_actor(session, actor, settings)
        return override_qa_finding(
            session,
            finding_id=finding_id,
            reason=payload.reason,
            actor=actor,
            settings=settings,
            _actor_revalidated=True,
        )

    # ── Translation Memory & TMX Endpoints ───────────────────────────────────

    @app.get("/api/v1/tms")
    def list_tms(
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        allowed_tm_ids = get_accessible_tm_ids(session, actor)
        tm_stmt = select(TranslationMemory).where(
            TranslationMemory.organisation_id == actor.organisation_id
        )
        if allowed_tm_ids is not None:
            if not allowed_tm_ids:
                return {"items": []}
            tm_stmt = tm_stmt.where(TranslationMemory.id.in_(allowed_tm_ids))
        tms = session.scalars(tm_stmt.order_by(TranslationMemory.created_at.desc())).all()
        counts_by_tm = (
            {
                tmid: int(cnt)
                for tmid, cnt in session.execute(
                    select(TmEntry.tm_id, func.count(TmEntry.id))
                    .where(TmEntry.tm_id.in_([tm.id for tm in tms]))
                    .group_by(TmEntry.tm_id)
                ).all()
            }
            if tms
            else {}
        )
        return {
            "items": [
                {
                    "id": tm.id,
                    "name": tm.name,
                    "description": tm.description,
                    "source_locale": tm.source_locale,
                    "target_locale": tm.target_locale,
                    "is_writable": tm.is_writable,
                    "entry_count": counts_by_tm.get(tm.id, 0),
                }
                for tm in tms
            ]
        }

    @app.post("/api/v1/tms", status_code=201)
    def create_tm(
        payload: CreateTmRequest,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        actor = revalidate_live_actor(session, actor, settings)
        require_resource_management_permission(actor, "create translation memory")
        tm = TranslationMemory(
            organisation_id=actor.organisation_id,
            name=payload.name.strip(),
            description=payload.description.strip(),
            source_locale=canonicalize_bcp47(payload.source_locale),
            target_locale=canonicalize_bcp47(payload.target_locale),
            is_writable=payload.is_writable,
        )
        session.add(tm)
        session.commit()
        return {
            "id": tm.id,
            "name": tm.name,
            "source_locale": tm.source_locale,
            "target_locale": tm.target_locale,
            "is_writable": tm.is_writable,
            "entry_count": 0,
        }

    @app.get("/api/v1/tms/{tm_id}/concordance")
    def tm_concordance(
        tm_id: str,
        q: str = Query(..., min_length=1),
        side: str = Query(default="both"),
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        tm = require_tm_read_access(session, tm_id, actor)
        hits = search_concordance(
            session,
            tm_id=tm.id,
            query=q,
            locale=tm.source_locale,
            side=side,
        )
        return {"tm_id": tm.id, "query": q, "side": side, "items": hits}

    @app.get("/api/v1/projects/{project_id}/concordance")
    def project_concordance(
        project_id: str,
        q: str = Query(..., min_length=1),
        side: str = Query(default="both"),
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        proj = require_project_access(session, project_id, actor)
        bindings = get_project_tm_cascade(session, proj)
        hits = search_cascade_concordance(
            session,
            bindings=bindings,
            query=q,
            side=side,
        )
        return {"project_id": proj.id, "query": q, "side": side, "count": len(hits), "items": hits}

    @app.post("/api/v1/tms/{tm_id}/import-tmx")
    def import_tmx_endpoint(
        tm_id: str,
        file: UploadFile = File(...),
        conflict_policy: str = Form(default="keep_existing"),
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        actor = revalidate_live_actor(session, actor, settings)
        require_resource_management_permission(actor, "import TMX into translation memory")
        tm = session.get(TranslationMemory, tm_id)
        if tm is None or tm.organisation_id != actor.organisation_id:
            raise CatDomainError(
                DiagnosticErrorCode.RESOURCE_NOT_FOUND,
                f"Translation Memory '{tm_id}' not found.",
                http_status=404,
            )
        raw = _read_bounded_upload_bytes(file, settings.max_upload_bytes)
        report = import_tmx_bytes(
            session,
            tm=tm,
            tmx_bytes=raw,
            conflict_policy=conflict_policy,
            settings=settings,
        )
        record_audit_event(
            session,
            organisation_id=actor.organisation_id,
            project_id=None,
            actor_id=actor.user_id,
            action="tm.imported_tmx",
            entity_type="translation_memory",
            entity_id=tm.id,
            summary=f"Imported TMX into '{tm.name}': {report['inserted']} inserted, {report['conflicts_detected']} conflicts.",
            metadata=report,
        )
        session.commit()
        return report

    @app.get("/api/v1/tms/{tm_id}/export-tmx")
    def export_tmx_endpoint(
        tm_id: str,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> Response:
        require_resource_export_permission(actor, "export translation memory TMX")
        tm = session.get(TranslationMemory, tm_id)
        if tm is None or tm.organisation_id != actor.organisation_id:
            raise CatDomainError(
                DiagnosticErrorCode.RESOURCE_NOT_FOUND,
                f"Translation Memory '{tm_id}' not found.",
                http_status=404,
            )
        xml_bytes = export_tmx_bytes(session, tm=tm)
        return Response(
            content=xml_bytes,
            media_type="application/x-tmx+xml",
            headers={"Content-Disposition": f'attachment; filename="{tm.id[:8]}_memory.tmx"'},
        )

    # ── Termbases & TBX/CSV Endpoints ────────────────────────────────────────

    @app.get("/api/v1/termbases")
    def list_termbases_endpoint(
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        allowed_tb_ids = get_accessible_termbase_ids(session, actor)
        tb_stmt = select(Termbase).where(Termbase.organisation_id == actor.organisation_id)
        if allowed_tb_ids is not None:
            if not allowed_tb_ids:
                return {"items": []}
            tb_stmt = tb_stmt.where(Termbase.id.in_(allowed_tb_ids))
        tbs = session.scalars(tb_stmt.order_by(Termbase.created_at.desc())).all()
        counts_by_tb = (
            {
                tbid: int(cnt)
                for tbid, cnt in session.execute(
                    select(TermConcept.termbase_id, func.count(TermConcept.id))
                    .where(TermConcept.termbase_id.in_([tb.id for tb in tbs]))
                    .group_by(TermConcept.termbase_id)
                ).all()
            }
            if tbs
            else {}
        )
        return {
            "items": [
                {
                    "id": tb.id,
                    "name": tb.name,
                    "description": tb.description,
                    "concept_count": counts_by_tb.get(tb.id, 0),
                }
                for tb in tbs
            ]
        }

    @app.post("/api/v1/termbases", status_code=201)
    def create_termbase_endpoint(
        payload: CreateTermbaseRequest,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        actor = revalidate_live_actor(session, actor, settings)
        require_resource_management_permission(actor, "create termbase")
        tb = Termbase(
            organisation_id=actor.organisation_id,
            name=payload.name.strip(),
            description=payload.description.strip(),
        )
        session.add(tb)
        session.commit()
        return {"id": tb.id, "name": tb.name, "description": tb.description, "concept_count": 0}

    @app.get("/api/v1/termbases/{tb_id}/concepts")
    def read_termbase_concepts(
        tb_id: str,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        tb = require_termbase_read_access(session, tb_id, actor)
        return {"termbase_id": tb.id, "name": tb.name, "items": list_termbase_concepts(session, tb.id)}

    @app.post("/api/v1/termbases/{tb_id}/concepts", status_code=201)
    def add_termbase_concept(
        tb_id: str,
        payload: CreateConceptRequest,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        actor = revalidate_live_actor(session, actor, settings)
        require_resource_management_permission(actor, "add terminology concept")
        tb = session.get(Termbase, tb_id)
        if tb is None or tb.organisation_id != actor.organisation_id:
            raise CatDomainError(
                DiagnosticErrorCode.RESOURCE_NOT_FOUND,
                f"Termbase '{tb_id}' not found.",
                http_status=404,
            )
        concept = add_concept_with_terms(
            session,
            termbase=tb,
            domain=payload.domain,
            definition=payload.definition,
            terms_input=[t.model_dump() for t in payload.terms],
        )
        record_audit_event(
            session,
            organisation_id=actor.organisation_id,
            project_id=None,
            actor_id=actor.user_id,
            action="termbase.concept_added",
            entity_type="term_concept",
            entity_id=concept.id,
            summary=f"Added terminology concept to '{tb.name}'.",
        )
        # Phase 25 — `glossary.updated`, same transaction as the concept (see `app.api_platform.events`).
        publish_glossary_updated(
            session,
            organisation_id=actor.organisation_id,
            termbase_id=tb.id,
            concept_id=concept.id,
            termbase_name=tb.name,
        )
        session.commit()
        return {"concept_id": concept.id, "items": list_termbase_concepts(session, tb.id)}

    @app.post("/api/v1/termbases/{tb_id}/import")
    def import_termbase_file(
        tb_id: str,
        file: UploadFile = File(...),
        source_locale: str = Form(default="en-US"),
        target_locale: str = Form(default="fa-AF"),
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        actor = revalidate_live_actor(session, actor, settings)
        require_resource_management_permission(actor, "import glossary into termbase")
        tb = session.get(Termbase, tb_id)
        if tb is None or tb.organisation_id != actor.organisation_id:
            raise CatDomainError(
                DiagnosticErrorCode.RESOURCE_NOT_FOUND,
                f"Termbase '{tb_id}' not found.",
                http_status=404,
            )
        raw = _read_bounded_upload_bytes(file, settings.max_upload_bytes)
        fname = (file.filename or "").lower()
        if fname.endswith(".csv"):
            report = import_csv_glossary(
                session,
                termbase=tb,
                csv_text=raw.decode("utf-8", errors="replace"),
                default_source_locale=source_locale,
                default_target_locale=target_locale,
            )
        else:
            report = import_tbx_bytes(session, termbase=tb, tbx_bytes=raw, settings=settings)

        record_audit_event(
            session,
            organisation_id=actor.organisation_id,
            project_id=None,
            actor_id=actor.user_id,
            action="termbase.imported",
            entity_type="termbase",
            entity_id=tb.id,
            summary=f"Imported {report['concepts_imported']} concepts into '{tb.name}'.",
            metadata=report,
        )
        session.commit()
        return report

    @app.get("/api/v1/termbases/{tb_id}/export-tbx")
    def export_tbx_endpoint(
        tb_id: str,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> Response:
        require_resource_export_permission(actor, "export termbase TBX")
        tb = session.get(Termbase, tb_id)
        if tb is None or tb.organisation_id != actor.organisation_id:
            raise CatDomainError(
                DiagnosticErrorCode.RESOURCE_NOT_FOUND,
                f"Termbase '{tb_id}' not found.",
                http_status=404,
            )
        return Response(
            content=export_tbx_bytes(session, termbase=tb),
            media_type="application/x-tbx+xml",
            headers={"Content-Disposition": f'attachment; filename="{tb.id[:8]}_glossary.tbx"'},
        )

    @app.get("/api/v1/termbases/{tb_id}/export-csv")
    def export_csv_endpoint(
        tb_id: str,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> Response:
        require_resource_export_permission(actor, "export termbase CSV")
        tb = session.get(Termbase, tb_id)
        if tb is None or tb.organisation_id != actor.organisation_id:
            raise CatDomainError(
                DiagnosticErrorCode.RESOURCE_NOT_FOUND,
                f"Termbase '{tb_id}' not found.",
                http_status=404,
            )
        return Response(
            content=export_csv_glossary(session, termbase=tb).encode("utf-8"),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{tb.id[:8]}_glossary.csv"'},
        )

    enterprise_router = build_enterprise_router(
        settings=settings,
        artifact_store=artifact_store,
        get_db=get_db,
        get_actor=get_actor,
        serialize_project_summary=_serialize_project_summary,
        default_password_reset_delivery_adapter=reset_delivery_adapter,
    )
    app.include_router(enterprise_router)
    #: Phase 24's SSO callback returns the *same* `user` shape as `POST /api/v1/auth/login`, reused from the
    #: enterprise router. A federated session and a password session must be indistinguishable to the client,
    #: or the frontend grows two user models.
    _serialize_user_for_db = enterprise_router.serialize_user_for_db  # type: ignore[attr-defined]
    app.include_router(
        build_delivery_router(
            settings=settings,
            artifact_store=artifact_store,
            get_db=get_db,
            get_actor=get_actor,
        )
    )

    # Phase 5 — Enterprise MT/LLM gateway (provider registry, cache, breaker)
    mt_gateway = MtGatewayRuntime.build(settings)
    app.state.mt_gateway = mt_gateway
    app.include_router(
        build_mt_router(
            settings=settings,
            get_db=get_db,
            get_actor=get_actor,
            gateway=mt_gateway,
        )
    )

    # Phase 17 — enterprise workflow orchestration (templates, execution, assignment, SLA, dashboard)
    app.include_router(
        build_workflow_router(
            get_db=get_db,
            get_actor=get_actor,
        )
    )

    # Phase 18 — business calendars, SLA evaluations, escalation governance and worker health.
    # Deliberately *not* paired with a background loop: scheduled evaluation is a run-once CLI
    # (`python -m app.workers.sla_scheduler --once`) and nothing is registered in this lifespan.
    app.include_router(
        build_sla_router(
            get_db=get_db,
            get_actor=get_actor,
        )
    )

    # Phase 19 — notification centre, delivery preferences and delivery operations. Like Phase 18,
    # deliberately *not* paired with a background loop: delivery is a run-once CLI
    # (`python -m app.workers.notification_delivery --once`, optionally wrapped by
    # `python -m app.workers.operational_cycle --once`) and nothing is registered in this lifespan.
    app.include_router(
        build_notification_router(
            get_db=get_db,
            get_actor=get_actor,
            get_settings=lambda: settings,
        )
    )

    # Phase 20 — managed operations scheduling and run governance. Read-only visibility plus
    # administrator-only schedule changes; the *execution* path is a run-once CLI
    # (`python -m app.workers.scheduler --once`), deliberately not an HTTP endpoint, and nothing is
    # registered in this lifespan that could schedule itself.
    app.include_router(
        build_operations_router(
            get_db=get_db,
            get_actor=get_actor,
            get_settings=lambda: settings,
        )
    )

    # Phase 21 — enterprise linguistic quality management (MQM evaluation, weighted scoring,
    # adjudication and calibration). Human judgement lives in its own tables and its own severities;
    # the deterministic QA gate (`qa_findings`) is untouched and still blocks export on its own terms.
    app.include_router(
        build_quality_router(
            get_db=get_db,
            get_actor=get_actor,
        )
    )

    # Phase 22 — enterprise reporting, business intelligence and client reporting. Read-only aggregation:
    # no scheduler, no worker, and the only write is a deliberate, audited snapshot or export.
    app.include_router(
        build_reporting_router(
            get_db=get_db,
            get_actor=get_actor,
        )
    )
    # The client-safe delivery report lives under the handover prefix the portal boundary already permits,
    # so a client account can reach it without widening that boundary.
    app.include_router(
        build_client_reporting_router(
            get_db=get_db,
            get_actor=get_actor,
        )
    )

    # Phase 23 — scheduled reporting, subscription governance and automated distribution. Read/write
    # *governance* only: authoring, pausing, revoking and previewing subscriptions. Generation and
    # distribution are a bounded run-once command (`python -m app.workers.reporting --once`), deliberately
    # not an HTTP endpoint and deliberately not registered in this lifespan, because the platform starts no
    # scheduler of its own.
    app.include_router(
        build_report_subscription_router(
            get_db=get_db,
            get_actor=get_actor,
            get_settings=lambda: settings,
        )
    )

    # Phase 24 — enterprise identity federation (OIDC SSO) and SCIM 2.0 provisioning.
    #
    # Three routers, deliberately separate because they have three different authorisation models:
    #   * `identity_sso_router`  — unauthenticated (availability, start, callback). It never accepts a redirect
    #                              URI, issuer, client id or scope from the caller; the callback URL is derived
    #                              from configuration.
    #   * `identity_admin_router` — tenant administrators only, via the platform's existing `require_roles`.
    #   * `scim_router`          — provisioning bearer tokens, tenant-scoped, and no `ActorContext` at all: a
    #                              provisioning credential is not a person and must not act as one.
    # Providers are disabled by default, so registering these routes cannot make federation live.
    app.include_router(
        build_identity_sso_router(
            get_db=get_db,
            get_settings=lambda: settings,
            # The *same* user shape `POST /api/v1/auth/login` returns, bound to the request's own session.
            user_serializer=lambda db, user: _serialize_user_for_db(db)(user),
        )
    )
    app.include_router(
        build_identity_admin_router(
            get_db=get_db,
            get_actor=get_actor,
            get_settings=lambda: settings,
        )
    )
    app.include_router(
        build_scim_router(
            get_db=get_db,
            get_settings=lambda: settings,
        )
    )

    # Phase 25 — enterprise API platform. Two routers, deliberately separate: the admin surface authenticates
    # with a *session* (`get_actor`), the public surface authenticates with an *API credential*. Registering them
    # together would be a standing invitation to wire the wrong dependency into a handler.
    if settings.api_platform_enabled:
        app.include_router(
            build_api_platform_admin_router(
                get_db=get_db,
                get_actor=get_actor,
                get_settings=lambda: settings,
            )
        )
        app.include_router(
            build_api_platform_router(
                get_db=get_db,
                get_settings=lambda: settings,
            )
        )

    # Optionally serve built frontend static bundle with SPA deep-link fallback in single-port production mode
    # (On Vercel Multi-Services, `frontend` is served by its own Vite static service.)
    frontend_dist = REPO_ROOT / "frontend" / "dist"
    if not is_serverless_environment() and frontend_dist.is_dir():
        assets_dir = frontend_dist / "assets"
        if assets_dir.is_dir():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="spa-assets")

        @app.get("/{full_path:path}", include_in_schema=False)
        def serve_spa_or_static(full_path: str) -> Response:
            if full_path.startswith("api/"):
                return JSONResponse(status_code=404, content={"detail": "API endpoint not found."})
            candidate = (frontend_dist / full_path).resolve()
            if full_path and candidate.is_file() and str(candidate).startswith(str(frontend_dist.resolve())):
                return FileResponse(path=candidate)
            return FileResponse(path=frontend_dist / "index.html")

    return app


app: FastAPI = create_app()
