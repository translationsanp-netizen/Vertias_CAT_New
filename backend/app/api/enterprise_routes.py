"""Enterprise platform routes covering Areas A–O of the Master Directive.

Includes:
- Session authentication, profile & preferences (Area M, N)
- Workspace dashboard, My Work queue, Global Search, Activity & Notifications (Area A)
- Project settings, assignments, archive/restore/delete (Area B, K)
- Document assignment, review workflow transitions, batch QA, delivery ledger (Area C, H, I, J)
- Segment comments, reviewer approve/lock/return-for-correction actions (Area I)
- Full Translation Memory & Termbase CRUD + entry/concept editors (Area F, G)
- Cross-project QA Center & explainable Resource/Workload Reports (Area H, L)
- Role-gated Enterprise Administration, System Diagnostics & TMU Integration Contracts (Area K, M, O)
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Callable

from fastapi import APIRouter, Body, Depends, Header, Query, Request
from sqlalchemy import func, or_, select, text
from sqlalchemy.orm import Session, selectinload

from app.api.schemas import (
    AdminCreateUserRequest,
    AdminResetUserMfaRequest,
    AdminRevokeUserSessionsRequest,
    AdminUpdateOrgMfaPolicyRequest,
    AdminUpdateUserRequest,
    ChangePasswordRequest,
    CreateConceptRequest,
    CreateSegmentCommentRequest,
    DocumentReviewDecisionRequest,
    DocumentWorkflowTransitionRequest,
    LoginMfaCompleteRequest,
    LoginRequest,
    MfaEnrollmentConfirmRequest,
    MfaEnrollmentStartRequest,
    MfaStepUpActionRequest,
    MfaStepUpChallengeRequest,
    PasswordResetConfirmPayload,
    PasswordResetRequestPayload,
    ProposeTrackedChangesRequest,
    QuickAddProjectTermRequest,
    ResolveSegmentCommentRequest,
    RestoreSegmentRevisionRequest,
    SegmentReviewActionRequest,
    TrackedChangeDecisionRequest,
    UpdateDocumentRequest,
    UpdateProfileRequest,
    UpdateProjectRequest,
    UpdateProjectResourcesRequest,
    UpdateTermbaseRequest,
    UpdateTmRequest,
    UpsertTmEntryRequest,
)
from app.config import MFA_LOGIN_CHALLENGE_TTL_SECONDS, Settings, is_serverless_environment
from app.db.models import (
    Artifact,
    AuditEvent,
    DocumentModel,
    DeliveryLifecycleEvent,
    DocumentReviewDecision,
    ExportDelivery,
    Notification,
    Organisation,
    ProcessingJob,
    Project,
    QaFinding,
    Segment,
    SegmentComment,
    SegmentRevision,
    SegmentTrackedChange,
    SourceFileVersion,
    Term,
    TermConcept,
    Termbase,
    TmEntry,
    TranslationMemory,
    User,
    UserSession,
    ensure_utc,
    utcnow,
)
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.domain.lifecycle import (
    assert_document_mutable_for_edit,
    compute_document_content_sha256,
    invalidate_document_approval_if_needed,
)
from app.domain.identifiers import (
    canonicalize_bcp47,
    compute_source_hash,
    normalize_for_matching,
)
from app.domain.tags import compute_tag_signature, extract_tag_tokens_snapshot, render_plain_text
from app.qa.engine import normalize_qa_profile
from app.security.auth import (
    ActorContext,
    build_user_sessions_query,
    create_user_session,
    enforce_client_portal_boundary,
    ensure_sqlite_immediate_write_tx,
    extract_bearer_token,
    hash_password,
    require_roles,
    resolve_actor,
    revalidate_live_actor,
    revoke_session_by_id,
    revoke_session_by_token,
    revoke_user_sessions,
    serialize_user_session,
    session_idle_expires_at,
    verify_password,
)
from app.services.security_audit_service import (
    extract_client_request_metadata,
    query_org_security_audit_events,
    record_auth_security_event,
)
from app.security.permissions import (
    ELIGIBLE_PM_ROLES,
    ELIGIBLE_REVIEWER_ASSIGNEE_ROLES,
    ELIGIBLE_TRANSLATOR_ASSIGNEE_ROLES,
    apply_audit_event_visibility_filter,
    apply_project_assignment_filter,
    assert_segment_access,
    emit_org_notification,
    get_accessible_project_ids,
    get_accessible_termbase_ids,
    get_accessible_tm_ids,
    is_org_manager,
    is_sfv_accessible_to_actor,
    require_project_access,
    require_project_management_permission,
    require_resource_management_permission,
    require_review_permission,
    require_tm_read_access,
    validate_org_termbase_reference,
    validate_org_tm_reference,
    validate_org_user_assignment,
)
from app.services.audit_service import record_audit_event
from app.services.login_abuse_service import authenticate_with_login_abuse_protection
from app.services import notification_service
from app.services.document_service import (
    get_document_details,
    get_documents_details_batch,
    rerun_document_qa,
    resolve_document_and_version,
    serialize_project_summaries_batch,
)
from app.services.project_resources import (
    get_project_termbase_cascade,
    get_project_tm_cascade,
    serialize_project_resource_bindings,
    sync_primary_resource_bindings,
    update_project_resource_bindings,
)
from app.services.review_service import (
    compare_document_translation_vs_review,
    compare_segment_revisions,
    create_threaded_segment_comment,
    decide_all_segment_tracked_changes,
    decide_tracked_change,
    enforce_separation_of_duties,
    get_reviewer_workspace_overview,
    list_document_comments,
    list_document_review_decisions,
    list_document_revisions,
    list_document_tracked_changes,
    list_segment_revisions,
    list_segment_tracked_changes,
    list_threaded_segment_comments,
    propose_segment_tracked_changes,
    restore_segment_revision,
    submit_document_review_decision,
    toggle_segment_comment_resolution,
    validate_document_approval_gates,
)
from app.services.term_service import add_concept_with_terms, quick_add_term_to_project
from app.services.tm_service import (
    create_manual_tm_entry,
    update_manual_tm_entry,
    upsert_tm_entry_from_confirmed_segment,
)
from app.services.password_policy_service import (
    AccountPasswordContext,
    ensure_password_policy,
)
from app.services.password_reset_delivery import (
    PasswordResetDeliveryAdapter,
    create_password_reset_delivery_adapter,
)
from app.services.password_reset_outbox import PasswordResetOutboxWorker
from app.services.password_reset_service import (
    ProfileMetadataUpdateSpec,
    change_authenticated_user_password,
    confirm_password_reset,
    request_password_reset,
    revoke_outstanding_reset_tokens_for_user,
)
from app.services.mfa_service import (
    admin_reset_user_mfa,
    complete_mfa_login,
    confirm_mfa_enrollment,
    disable_own_mfa,
    get_admin_org_mfa_policy,
    get_org_required_mfa_roles,
    get_own_mfa_status,
    get_user_enabled_authenticator,
    get_users_mfa_summary_map,
    issue_mfa_step_up_grant,
    regenerate_own_recovery_codes,
    revoke_open_mfa_transients_for_user,
    start_mfa_enrollment,
    update_admin_org_mfa_policy,
)
from app.storage.artifacts import ArtifactStore


def parse_iso_datetime(val: str | None) -> datetime | None:
    if not val or not val.strip():
        return None
    raw = val.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(raw)
        return ensure_utc(dt)
    except ValueError as exc:
        raise CatDomainError(
            DiagnosticErrorCode.TAG_SYNTAX_INVALID,
            f"Invalid ISO-8601 date/time '{val}'.",
            http_status=400,
        ) from exc


def build_enterprise_router(
    *,
    settings: Settings,
    artifact_store: ArtifactStore,
    get_db: Callable[..., Any],
    get_actor: Callable[..., ActorContext],
    serialize_project_summary: Callable[[Session, Project], dict[str, Any]],
    default_password_reset_delivery_adapter: PasswordResetDeliveryAdapter | None = None,
) -> APIRouter:
    router = APIRouter()
    fallback_reset_adapter = (
        default_password_reset_delivery_adapter
        or create_password_reset_delivery_adapter(settings)
    )

    def _resolve_reset_delivery_adapter(request: Request) -> PasswordResetDeliveryAdapter:
        app_obj = getattr(request, "app", None)
        state_obj = getattr(app_obj, "state", None) if app_obj is not None else None
        adapter = getattr(state_obj, "password_reset_delivery_adapter", None)
        return adapter if adapter is not None else fallback_reset_adapter

    def _resolve_reset_outbox_worker(request: Request) -> PasswordResetOutboxWorker | None:
        app_obj = getattr(request, "app", None)
        state_obj = getattr(app_obj, "state", None) if app_obj is not None else None
        worker = getattr(state_obj, "password_reset_outbox_worker", None)
        return worker if isinstance(worker, PasswordResetOutboxWorker) else None

    def _users_map(session: Session, org_id: str) -> dict[str, User]:
        users = session.scalars(select(User).where(User.organisation_id == org_id)).all()
        return {u.id: u for u in users}

    def _serialize_user(
        u: User,
        *,
        mfa_summary: dict[str, Any] | None = None,
        db_session: Session | None = None,
    ) -> dict[str, Any]:
        resolved_mfa = mfa_summary
        if resolved_mfa is None and db_session is not None:
            enabled_auth = get_user_enabled_authenticator(
                db_session,
                organisation_id=u.organisation_id,
                user_id=u.id,
            )
            required_roles = set(get_org_required_mfa_roles(db_session, u.organisation_id))
            enrolled_dt = enabled_auth.enrolled_at if enabled_auth is not None else None
            resolved_mfa = {
                "mfa_enabled": enabled_auth is not None,
                "mfa_enrolled_at": enrolled_dt.isoformat() if enrolled_dt is not None else None,
                "mfa_required_by_org": u.role.strip().lower() in required_roles,
            }
        payload: dict[str, Any] = {
            "id": u.id,
            "organisation_id": u.organisation_id,
            "email": u.email,
            "display_name": u.display_name,
            "role": u.role,
            "job_title": u.job_title,
            "is_active": u.is_active,
            "locale_preference": u.locale_preference,
            "editor_preferences": u.editor_preferences_json or {},
            "created_at": u.created_at.isoformat() if u.created_at else None,
            "mfa_enabled": bool(resolved_mfa.get("mfa_enabled", False)) if resolved_mfa else False,
            "mfa_enrolled_at": resolved_mfa.get("mfa_enrolled_at") if resolved_mfa else None,
            "mfa_required_by_org": bool(resolved_mfa.get("mfa_required_by_org", False)) if resolved_mfa else False,
        }
        return payload

    #: The same serialiser `POST /api/v1/auth/login` uses, republished on the returned router so Phase 24's SSO
    #: callback can return an identically shaped `user` object. Reusing it is the point: a federated session and
    #: a password session must be indistinguishable to the client, or the frontend grows two user models.
    def _serialize_user_for_db(db_session: Session) -> Callable[[User], dict[str, Any]]:
        def _serialize(u: User) -> dict[str, Any]:
            return _serialize_user(u, db_session=db_session)

        return _serialize


    def _extract_step_up_token(
        payload_token: str | None,
        header_token: str | None,
    ) -> str | None:
        if payload_token and payload_token.strip():
            return payload_token.strip()
        if header_token and header_token.strip():
            return header_token.strip()
        return None

    # ── AREA N & M: Authentication, Session Lifecycle & User Profile ─────────

    @router.post("/api/v1/auth/login")
    def auth_login(
        payload: LoginRequest,
        request: Request,
        session: Session = Depends(get_db),
    ) -> dict[str, Any]:
        auth_result = authenticate_with_login_abuse_protection(
            session,
            settings,
            raw_email=payload.email,
            raw_password=payload.password,
            request=request,
        )
        if auth_result.mfa_required:
            assert auth_result.challenge_token is not None
            assert auth_result.challenge_expires_at is not None
            return {
                "status": (
                    "mfa_enrollment_required"
                    if auth_result.mfa_enrollment_required
                    else "mfa_required"
                ),
                "mfa_required": True,
                "mfa_enrollment_required": bool(auth_result.mfa_enrollment_required),
                "challenge_token": auth_result.challenge_token,
                "challenge_expires_at": auth_result.challenge_expires_at.isoformat(),
                "expires_in_seconds": int(
                    auth_result.challenge_expires_in_seconds
                    or MFA_LOGIN_CHALLENGE_TTL_SECONDS
                ),
                "methods": (
                    ["totp_enrollment"]
                    if auth_result.mfa_enrollment_required
                    else ["totp", "recovery_code"]
                ),
            }
        sess_row = auth_result.session_row
        assert sess_row is not None and auth_result.raw_token is not None
        return {
            "status": "authenticated",
            "mfa_required": False,
            "mfa_enrollment_required": False,
            "access_token": auth_result.raw_token,
            "token_type": "bearer",
            "session_id": sess_row.id,
            "expires_at": sess_row.expires_at.isoformat(),
            "idle_expires_at": session_idle_expires_at(sess_row, settings).isoformat(),
            **(
                {"mfa_suspension_applied": True, "mfa_verified": False}
                if auth_result.mfa_suspension_applied
                else {}
            ),
            "user": _serialize_user(auth_result.user, db_session=session),
        }

    @router.post("/api/v1/auth/login/mfa")
    def auth_login_mfa(
        payload: LoginMfaCompleteRequest,
        request: Request,
        session: Session = Depends(get_db),
    ) -> dict[str, Any]:
        return complete_mfa_login(
            session,
            settings,
            raw_challenge_token=payload.challenge_token,
            raw_code=payload.code,
            user_serializer=lambda u: _serialize_user(u, db_session=session),
            request=request,
        )

    @router.get("/api/v1/auth/mfa/status")
    def auth_mfa_status(
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        return get_own_mfa_status(session, settings, actor=actor)

    @router.post("/api/v1/auth/mfa/challenge")
    def auth_mfa_step_up_challenge(
        payload: MfaStepUpChallengeRequest,
        request: Request,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        return issue_mfa_step_up_grant(
            session,
            settings,
            actor=actor,
            raw_current_password=payload.current_password,
            raw_code=payload.code,
            scope=payload.scope,
            request=request,
        )

    @router.post("/api/v1/auth/mfa/enrollment/start")
    def auth_mfa_enrollment_start(
        request: Request,
        payload: MfaEnrollmentStartRequest | None = Body(default=None),
        authorization: str | None = Header(default=None),
        x_tmu_actor_id: str | None = Header(default=None),
        x_tmu_step_up_token: str | None = Header(default=None),
        session: Session = Depends(get_db),
    ) -> dict[str, Any]:
        raw_challenge_token = (
            payload.challenge_token.strip()
            if payload and payload.challenge_token and payload.challenge_token.strip()
            else None
        )
        if raw_challenge_token:
            return start_mfa_enrollment(
                session,
                settings,
                actor=None,
                raw_step_up_token=None,
                raw_challenge_token=raw_challenge_token,
                request=request,
            )
        actor = resolve_actor(
            session,
            settings,
            actor_header=x_tmu_actor_id,
            authorization_header=authorization,
        )
        enforce_client_portal_boundary(actor, request.url.path)
        return start_mfa_enrollment(
            session,
            settings,
            actor=actor,
            raw_step_up_token=_extract_step_up_token(
                payload.step_up_token if payload else None,
                x_tmu_step_up_token,
            ),
            raw_challenge_token=None,
            request=request,
        )

    @router.post("/api/v1/auth/mfa/enrollment/confirm")
    def auth_mfa_enrollment_confirm(
        payload: MfaEnrollmentConfirmRequest,
        request: Request,
        authorization: str | None = Header(default=None),
        x_tmu_actor_id: str | None = Header(default=None),
        x_tmu_step_up_token: str | None = Header(default=None),
        session: Session = Depends(get_db),
    ) -> dict[str, Any]:
        raw_challenge_token = (
            payload.challenge_token.strip()
            if payload.challenge_token and payload.challenge_token.strip()
            else None
        )
        if raw_challenge_token:
            return confirm_mfa_enrollment(
                session,
                settings,
                raw_code=payload.code,
                actor=None,
                raw_step_up_token=None,
                raw_challenge_token=raw_challenge_token,
                user_serializer=lambda u: _serialize_user(u, db_session=session),
                request=request,
            )
        actor = resolve_actor(
            session,
            settings,
            actor_header=x_tmu_actor_id,
            authorization_header=authorization,
        )
        enforce_client_portal_boundary(actor, request.url.path)
        return confirm_mfa_enrollment(
            session,
            settings,
            raw_code=payload.code,
            actor=actor,
            raw_step_up_token=_extract_step_up_token(
                payload.step_up_token,
                x_tmu_step_up_token,
            ),
            raw_challenge_token=None,
            user_serializer=lambda u: _serialize_user(u, db_session=session),
            request=request,
        )

    @router.post("/api/v1/auth/mfa/disable")
    def auth_mfa_disable(
        request: Request,
        payload: MfaStepUpActionRequest | None = Body(default=None),
        x_tmu_step_up_token: str | None = Header(default=None),
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        return disable_own_mfa(
            session,
            settings,
            actor=actor,
            raw_step_up_token=_extract_step_up_token(
                payload.step_up_token if payload else None,
                x_tmu_step_up_token,
            ),
            request=request,
        )

    @router.post("/api/v1/auth/mfa/recovery-codes/regenerate")
    def auth_mfa_regenerate_recovery_codes(
        request: Request,
        payload: MfaStepUpActionRequest | None = Body(default=None),
        x_tmu_step_up_token: str | None = Header(default=None),
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        return regenerate_own_recovery_codes(
            session,
            settings,
            actor=actor,
            raw_step_up_token=_extract_step_up_token(
                payload.step_up_token if payload else None,
                x_tmu_step_up_token,
            ),
            request=request,
        )

    @router.post("/api/v1/auth/logout")
    def auth_logout(
        request: Request,
        authorization: str | None = Header(default=None),
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        bearer = extract_bearer_token(authorization)
        revoked = False
        if bearer:
            revoked = revoke_session_by_token(
                session,
                bearer,
                settings,
                reason="user_logout",
                revoked_by_user_id=actor.user_id,
            )
        record_auth_security_event(
            session,
            settings,
            event_type="auth.logout",
            outcome="revoked" if revoked else "success",
            organisation_id=actor.organisation_id,
            user_id=actor.user_id,
            actor_id=actor.user_id,
            session_id=actor.session_id,
            email_for_hmac=actor.email,
            request=request,
            metadata={"session_revoked": revoked},
        )
        session.commit()
        return {"status": "signed_out", "session_revoked": revoked}

    @router.post("/api/v1/auth/password/change")
    def auth_change_password(
        payload: ChangePasswordRequest,
        request: Request,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        return change_authenticated_user_password(
            session,
            settings,
            actor=actor,
            raw_current_password=payload.current_password,
            raw_new_password=payload.new_password,
            request=request,
        )

    @router.post("/api/v1/auth/password-reset/request")
    def auth_request_password_reset(
        payload: PasswordResetRequestPayload,
        request: Request,
        session: Session = Depends(get_db),
    ) -> dict[str, Any]:
        delivery_adapter = _resolve_reset_delivery_adapter(request)
        outbox_worker = _resolve_reset_outbox_worker(request)
        return request_password_reset(
            session,
            settings,
            raw_email=payload.email,
            delivery_adapter=delivery_adapter,
            outbox_worker=outbox_worker,
            request=request,
        )

    @router.post("/api/v1/auth/password-reset/confirm")
    def auth_confirm_password_reset(
        payload: PasswordResetConfirmPayload,
        request: Request,
        session: Session = Depends(get_db),
    ) -> dict[str, Any]:
        return confirm_password_reset(
            session,
            settings,
            raw_token=payload.token,
            raw_new_password=payload.new_password,
            request=request,
        )

    @router.get("/api/v1/auth/sessions")
    def list_own_sessions(
        include_inactive: bool = Query(default=False),
        limit: int = Query(default=50, ge=1, le=100),
        offset: int = Query(default=0, ge=0, le=10000),
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        now = utcnow()
        stmt = build_user_sessions_query(
            organisation_id=actor.organisation_id,
            user_id=actor.user_id,
            include_inactive=include_inactive,
            now=now,
            settings=settings,
            limit=limit,
            offset=offset,
        )
        rows = session.scalars(stmt).all()
        serialized = [
            serialize_user_session(
                r,
                current_session_id=actor.session_id,
                now=now,
                settings=settings,
            )
            for r in rows
        ]
        return {
            "items": serialized,
            "current_session_id": actor.session_id,
            "idle_timeout_seconds": settings.session_idle_timeout_seconds,
        }

    @router.delete("/api/v1/auth/sessions/{session_id}")
    def revoke_own_session(
        session_id: str,
        request: Request,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        actor = revalidate_live_actor(session, actor, settings)
        found, newly_revoked = revoke_session_by_id(
            session,
            session_id=session_id,
            user_id=actor.user_id,
            organisation_id=actor.organisation_id,
            reason="user_revoked_session",
            revoked_by_user_id=actor.user_id,
        )
        if not found:
            record_auth_security_event(
                session,
                settings,
                event_type="auth.session.revoke_denied",
                outcome="denied",
                organisation_id=actor.organisation_id,
                user_id=actor.user_id,
                actor_id=actor.user_id,
                session_id=actor.session_id,
                email_for_hmac=actor.email,
                request=request,
                metadata={"target_session_id": session_id},
            )
            session.commit()
            raise CatDomainError(
                DiagnosticErrorCode.RESOURCE_NOT_FOUND,
                "Session not found.",
                http_status=404,
            )
        is_current = bool(actor.session_id and session_id == actor.session_id)
        record_auth_security_event(
            session,
            settings,
            event_type="auth.session.revoked",
            outcome="revoked",
            organisation_id=actor.organisation_id,
            user_id=actor.user_id,
            actor_id=actor.user_id,
            session_id=session_id,
            email_for_hmac=actor.email,
            request=request,
            metadata={
                "revoked_session_id": session_id,
                "newly_revoked": newly_revoked,
                "revoked_current_session": is_current,
            },
        )
        session.commit()
        return {
            "status": "revoked",
            "session_id": session_id,
            "session_revoked": newly_revoked,
            "is_current": is_current,
        }

    @router.post("/api/v1/auth/sessions/revoke-others")
    def revoke_own_other_sessions(
        request: Request,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        actor = revalidate_live_actor(session, actor, settings)
        if not actor.session_id:
            raise CatDomainError(
                DiagnosticErrorCode.AUTHORIZATION_DENIED,
                "An active Bearer session is required to revoke other sessions.",
                http_status=400,
            )
        revoked_count = revoke_user_sessions(
            session,
            user_id=actor.user_id,
            organisation_id=actor.organisation_id,
            reason="user_revoked_other_sessions",
            revoked_by_user_id=actor.user_id,
            exclude_session_id=actor.session_id,
        )
        record_auth_security_event(
            session,
            settings,
            event_type="auth.session.revoked_others",
            outcome="revoked",
            organisation_id=actor.organisation_id,
            user_id=actor.user_id,
            actor_id=actor.user_id,
            session_id=actor.session_id,
            email_for_hmac=actor.email,
            request=request,
            metadata={
                "revoked_count": revoked_count,
                "preserved_session_id": actor.session_id,
            },
        )
        session.commit()
        return {
            "status": "revoked_others",
            "revoked_count": revoked_count,
            "current_session_id": actor.session_id,
        }

    @router.get("/api/v1/auth/me")
    def auth_me(
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        user = session.get(User, actor.user_id)
        assert user is not None
        unread_conditions: list[Any] = [
            Notification.organisation_id == actor.organisation_id,
            Notification.recipient_user_id == user.id,
            Notification.is_read.is_(False),
        ]
        visibility = notification_service.in_app_visibility_predicate(
            session, organisation_id=actor.organisation_id, user_id=user.id
        )
        if visibility is not None:
            unread_conditions.append(visibility)
        unread_notifications = session.scalar(
            select(func.count(Notification.id)).where(*unread_conditions)
        ) or 0
        is_hardened = settings.is_hardened_environment()
        return {
            "user": _serialize_user(user, db_session=session),
            "auth_method": actor.auth_method,
            "session_id": actor.session_id,
            "unread_notifications_count": int(unread_notifications),
            "security_mode": {
                "require_authenticated_session": settings.require_authenticated_session,
                "dev_quick_switch_enabled": bool(
                    settings.allow_dev_actor_header
                    and not settings.require_authenticated_session
                    and not is_hardened
                ),
            },
        }

    @router.patch("/api/v1/auth/profile")
    def update_own_profile(
        payload: UpdateProfileRequest,
        request: Request,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        if payload.new_password is not None:
            # Consolidated WP-3 password-change execution (`WP3-F02`): verifies current_password,
            # enforces centralized password policy, atomically updates profile fields + password_hash,
            # revokes ALL active sessions INCLUDING the performing session, revokes pending reset
            # tokens & outbox items, and returns `reauthentication_required: True` alongside `user`.
            return change_authenticated_user_password(
                session,
                settings,
                actor=actor,
                raw_current_password=payload.current_password,
                raw_new_password=payload.new_password,
                request=request,
                profile_updates=ProfileMetadataUpdateSpec(
                    display_name=payload.display_name,
                    job_title=payload.job_title,
                    locale_preference=payload.locale_preference,
                    editor_preferences=payload.editor_preferences,
                    emit_profile_audit=True,
                ),
                user_serializer=_serialize_user,
            )

        actor = revalidate_live_actor(session, actor, settings)
        session.rollback()
        ensure_sqlite_immediate_write_tx(session)
        user_stmt = (
            select(User)
            .where(
                User.id == actor.user_id,
                User.organisation_id == actor.organisation_id,
            )
            .execution_options(populate_existing=True)
        )
        if session.get_bind().dialect.name == "postgresql":
            user_stmt = user_stmt.with_for_update()
        with session.no_autoflush:
            user = session.scalar(user_stmt)
        if user is None or not user.is_active:
            session.rollback()
            raise CatDomainError(
                DiagnosticErrorCode.AUTHORIZATION_DENIED,
                "Account is inactive or no longer exists.",
                http_status=403,
            )
        if payload.display_name is not None:
            user.display_name = payload.display_name.strip()
        if payload.job_title is not None:
            user.job_title = payload.job_title.strip()
        if payload.locale_preference is not None:
            user.locale_preference = canonicalize_bcp47(payload.locale_preference)
        if payload.editor_preferences is not None:
            merged = {**(user.editor_preferences_json or {}), **payload.editor_preferences}
            user.editor_preferences_json = merged

        record_audit_event(
            session,
            organisation_id=actor.organisation_id,
            project_id=None,
            actor_id=actor.user_id,
            action="user.profile_updated",
            entity_type="user",
            entity_id=user.id,
            summary=f"Updated profile preferences for '{user.display_name}'.",
        )
        session.commit()
        return {
            "user": _serialize_user(user),
            "reauthentication_required": False,
            "session_revoked": False,
        }

    # ── AREA A: Dashboard, My Work, Global Search, Activity & Notifications ──

    @router.get("/api/v1/dashboard")
    def read_operational_dashboard(
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        now = utcnow()
        proj_stmt = apply_project_assignment_filter(
            select(Project).where(Project.organisation_id == actor.organisation_id),
            actor,
        )
        projects = session.scalars(proj_stmt.order_by(Project.updated_at.desc())).all()
        project_summaries = serialize_project_summaries_batch(session, projects, actor=actor)
        active_projects = [ps for ps in project_summaries if ps["status"] != "archived"]

        ready_sfvs = session.scalars(
            select(SourceFileVersion)
            .where(
                SourceFileVersion.organisation_id == actor.organisation_id,
                SourceFileVersion.state == "ready",
            )
            .order_by(SourceFileVersion.updated_at.desc())
        ).all()

        projects_by_id = {p.id: p for p in projects}
        candidate_sfvs = [
            sfv
            for sfv in ready_sfvs
            if sfv.project_id in projects_by_id
            and projects_by_id[sfv.project_id].status != "archived"
            and is_sfv_accessible_to_actor(sfv, projects_by_id[sfv.project_id], actor)
        ]

        docs_for_candidates = (
            {
                d.source_file_version_id: d
                for d in session.scalars(
                    select(DocumentModel)
                    .join(
                        SourceFileVersion,
                        SourceFileVersion.id == DocumentModel.source_file_version_id,
                    )
                    .where(
                        SourceFileVersion.organisation_id == actor.organisation_id,
                        SourceFileVersion.state == "ready",
                    )
                ).all()
            }
            if candidate_sfvs
            else {}
        )
        active_sfvs = [sfv for sfv in candidate_sfvs if sfv.id in docs_for_candidates]

        my_assigned_count = 0
        pending_reviews_count = 0
        overdue_count = 0

        for sfv in active_sfvs:
            is_mine = (
                sfv.assigned_translator_id == actor.user_id
                or sfv.assigned_reviewer_id == actor.user_id
            )
            if is_mine:
                my_assigned_count += 1
            if sfv.workflow_status == "in_review":
                pending_reviews_count += 1
            due_dt = ensure_utc(sfv.due_at)
            if due_dt and due_dt < now and sfv.workflow_status not in {"approved", "delivered"}:
                overdue_count += 1

        top_sfvs = active_sfvs[:8]
        top_docs_map = {sfv.id: docs_for_candidates[sfv.id] for sfv in top_sfvs}
        top_details_by_sfv = get_documents_details_batch(
            session,
            top_sfvs,
            actor,
            docs_by_sfv_id=top_docs_map,
        )
        recent_documents: list[dict[str, Any]] = []
        for sfv in top_sfvs:
            details = top_details_by_sfv.get(sfv.id)
            if details is not None:
                details["project_name"] = projects_by_id[sfv.project_id].name
                recent_documents.append(details)

        total_segments = sum(p["total_segments"] for p in active_projects)
        confirmed_segments = sum(p["confirmed_segments"] for p in active_projects)
        total_words = sum(p["total_words"] for p in active_projects)
        confirmed_words = sum(p["confirmed_words"] for p in active_projects)
        open_qa_errors = sum(p["qa_open_errors"] for p in active_projects)
        open_qa_warnings = sum(p["qa_open_warnings"] for p in active_projects)

        users_by_id = _users_map(session, actor.organisation_id)
        audit_stmt = apply_audit_event_visibility_filter(select(AuditEvent), actor)
        if not is_org_manager(actor):
            if projects_by_id:
                audit_stmt = audit_stmt.where(AuditEvent.project_id.in_(set(projects_by_id.keys())))
            else:
                audit_stmt = audit_stmt.where(AuditEvent.id == "__none__")
        audits = session.scalars(audit_stmt.order_by(AuditEvent.created_at.desc()).limit(12)).all()

        return {
            "kpis": {
                "active_projects_count": len(active_projects),
                "archived_projects_count": len(project_summaries) - len(active_projects),
                "active_documents_count": len(candidate_sfvs),
                "my_assigned_documents_count": my_assigned_count,
                "pending_reviews_count": pending_reviews_count,
                "overdue_documents_count": overdue_count,
                "total_segments": total_segments,
                "confirmed_segments": confirmed_segments,
                "total_words": total_words,
                "confirmed_words": confirmed_words,
                "overall_completion_pct": round(100.0 * confirmed_segments / total_segments, 1) if total_segments else 0.0,
                "open_qa_errors": open_qa_errors,
                "open_qa_warnings": open_qa_warnings,
            },
            "recent_projects": active_projects[:6],
            "recent_documents": recent_documents,
            "recent_activity": [
                {
                    "id": a.id,
                    "action": a.action,
                    "entity_type": a.entity_type,
                    "entity_id": a.entity_id,
                    "project_id": a.project_id,
                    "project_name": projects_by_id[a.project_id].name if a.project_id in projects_by_id else None,
                    "actor_id": a.actor_id,
                    "actor_name": users_by_id[a.actor_id].display_name if a.actor_id in users_by_id else "System",
                    "summary": a.summary,
                    "created_at": a.created_at.isoformat() if a.created_at else None,
                }
                for a in audits
            ],
        }

    @router.get("/api/v1/my-work")
    def read_my_work_queue(
        scope: str = Query(default="assigned_or_open"),  # assigned_to_me | assigned_or_open | review_queue
        workflow_status: str | None = Query(default=None),
        search: str | None = Query(default=None),
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        now = utcnow()
        projects = {
            p.id: p
            for p in session.scalars(
                apply_project_assignment_filter(
                    select(Project).where(
                        Project.organisation_id == actor.organisation_id,
                        Project.status != "archived",
                    ),
                    actor,
                )
            ).all()
        }
        sfvs = session.scalars(
            select(SourceFileVersion)
            .where(
                SourceFileVersion.organisation_id == actor.organisation_id,
                SourceFileVersion.state == "ready",
            )
            .order_by(SourceFileVersion.updated_at.desc())
        ).all()

        matched_sfvs: list[tuple[SourceFileVersion, Project, bool, bool]] = []
        q = (search or "").strip().lower()
        for sfv in sfvs:
            proj = projects.get(sfv.project_id)
            if proj is None:
                continue
            if not is_sfv_accessible_to_actor(sfv, proj, actor):
                continue
            if workflow_status and workflow_status != "all" and sfv.workflow_status != workflow_status:
                continue
            is_mine_trans = sfv.assigned_translator_id == actor.user_id or (
                sfv.assigned_translator_id is None and proj.default_translator_id == actor.user_id
            )
            is_mine_rev = sfv.assigned_reviewer_id == actor.user_id or (
                sfv.assigned_reviewer_id is None and proj.default_reviewer_id == actor.user_id
            )
            is_unassigned = sfv.assigned_translator_id is None and sfv.assigned_reviewer_id is None

            if scope == "assigned_to_me" and not (is_mine_trans or is_mine_rev):
                continue
            if scope == "review_queue" and sfv.workflow_status != "in_review" and not is_mine_rev:
                continue
            if scope == "assigned_or_open" and not (is_mine_trans or is_mine_rev or (is_unassigned and is_org_manager(actor)) or is_org_manager(actor)):
                continue

            if q and q not in sfv.logical_filename.lower() and q not in proj.name.lower():
                continue

            matched_sfvs.append((sfv, proj, is_mine_trans, is_mine_rev))

        details_by_sfv = get_documents_details_batch(
            session,
            [sfv for sfv, _, _, _ in matched_sfvs],
            actor,
        )

        items: list[dict[str, Any]] = []
        for sfv, proj, is_mine_trans, is_mine_rev in matched_sfvs:
            detail = details_by_sfv.get(sfv.id)
            if detail is None:
                continue
            due_dt = ensure_utc(sfv.due_at)
            detail["project_name"] = proj.name
            detail["client_name"] = proj.client_name
            detail["domain"] = proj.domain
            detail["assignment_role"] = (
                "translator" if is_mine_trans else ("reviewer" if is_mine_rev else "open")
            )
            detail["is_overdue"] = bool(
                due_dt and due_dt < now and sfv.workflow_status not in {"approved", "delivered"}
            )
            items.append(detail)

        return {"total": len(items), "items": items}

    @router.get("/api/v1/search")
    def global_workspace_search(
        q: str = Query(min_length=1, max_length=200),
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        needle = f"%{q.strip()}%"
        proj_search_stmt = apply_project_assignment_filter(
            select(Project).where(
                Project.organisation_id == actor.organisation_id,
                or_(
                    Project.name.ilike(needle),
                    Project.description.ilike(needle),
                    Project.client_name.ilike(needle),
                    Project.domain.ilike(needle),
                ),
            ),
            actor,
        )
        projects = session.scalars(proj_search_stmt.limit(8)).all()

        sfvs = session.scalars(
            select(SourceFileVersion)
            .where(
                SourceFileVersion.organisation_id == actor.organisation_id,
                SourceFileVersion.state == "ready",
                SourceFileVersion.logical_filename.ilike(needle),
            )
            .limit(40)
        ).all()
        doc_hits: list[dict[str, Any]] = []
        for sfv in sfvs:
            proj = session.get(Project, sfv.project_id)
            if proj is None or not is_sfv_accessible_to_actor(sfv, proj, actor):
                continue
            doc = session.scalar(select(DocumentModel).where(DocumentModel.source_file_version_id == sfv.id))
            if doc:
                doc_hits.append(
                    {
                        "document_id": doc.id,
                        "project_id": proj.id,
                        "project_name": proj.name,
                        "filename": sfv.logical_filename,
                        "version_number": sfv.version_number,
                        "locale_pair": f"{sfv.source_locale} → {sfv.target_locale}",
                    }
                )
                if len(doc_hits) >= 8:
                    break

        raw_seg_rows = session.execute(
            select(Segment, DocumentModel.id, SourceFileVersion)
            .join(DocumentModel, DocumentModel.id == Segment.document_id)
            .join(SourceFileVersion, SourceFileVersion.id == DocumentModel.source_file_version_id)
            .where(
                Segment.organisation_id == actor.organisation_id,
                SourceFileVersion.state == "ready",
                or_(Segment.source_plain.ilike(needle), Segment.current_target_plain.ilike(needle)),
            )
            .limit(50)
        ).all()
        seg_rows: list[tuple[Segment, str, str, str]] = []
        for seg, doc_id, sfv_item in raw_seg_rows:
            proj_item = session.get(Project, sfv_item.project_id)
            if proj_item is None or not is_sfv_accessible_to_actor(sfv_item, proj_item, actor):
                continue
            seg_rows.append((seg, doc_id, sfv_item.logical_filename, sfv_item.project_id))
            if len(seg_rows) >= 10:
                break

        allowed_tm_ids = get_accessible_tm_ids(session, actor)
        if allowed_tm_ids is not None and not allowed_tm_ids:
            tm_hits: list[TmEntry] = []
        else:
            tm_stmt = select(TmEntry).where(
                TmEntry.organisation_id == actor.organisation_id,
                or_(TmEntry.source_plain.ilike(needle), TmEntry.target_plain.ilike(needle)),
            )
            if allowed_tm_ids is not None:
                tm_stmt = tm_stmt.where(TmEntry.tm_id.in_(allowed_tm_ids))
            tm_hits = list(session.scalars(tm_stmt.limit(8)).all())

        allowed_tb_ids = get_accessible_termbase_ids(session, actor)
        if allowed_tb_ids is not None and not allowed_tb_ids:
            term_hits: list[Term] = []
        else:
            term_stmt = (
                select(Term)
                .join(Termbase, Termbase.id == Term.termbase_id)
                .where(
                    Termbase.organisation_id == actor.organisation_id,
                    Term.term_text.ilike(needle),
                )
            )
            if allowed_tb_ids is not None:
                term_stmt = term_stmt.where(Termbase.id.in_(allowed_tb_ids))
            term_hits = list(session.scalars(term_stmt.limit(8)).all())

        return {
            "query": q.strip(),
            "projects": [
                {
                    "id": p.id,
                    "name": p.name,
                    "status": p.status,
                    "locale_pair": f"{p.source_locale} → {p.target_locale}",
                }
                for p in projects
            ],
            "documents": doc_hits,
            "segments": [
                {
                    "segment_id": seg.id,
                    "ordinal": seg.ordinal,
                    "document_id": doc_id,
                    "project_id": proj_id,
                    "filename": fname,
                    "source_plain": seg.source_plain[:140],
                    "target_plain": seg.current_target_plain[:140],
                }
                for seg, doc_id, fname, proj_id in seg_rows
            ],
            "tm_entries": [
                {
                    "id": e.id,
                    "tm_id": e.tm_id,
                    "source_plain": e.source_plain[:120],
                    "target_plain": e.target_plain[:120],
                    "locale_pair": f"{e.source_locale} → {e.target_locale}",
                }
                for e in tm_hits
            ],
            "terms": [
                {
                    "id": t.id,
                    "termbase_id": t.termbase_id,
                    "term_text": t.term_text,
                    "locale": t.locale,
                    "status": t.status,
                }
                for t in term_hits
            ],
        }

    @router.get("/api/v1/activity")
    def list_workspace_activity(
        project_id: str | None = Query(default=None),
        action_prefix: str | None = Query(default=None),
        limit: int = Query(default=80, ge=1, le=300),
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        stmt = apply_audit_event_visibility_filter(select(AuditEvent), actor)
        if project_id:
            require_project_access(session, project_id, actor)
            stmt = stmt.where(AuditEvent.project_id == project_id)
        elif not is_org_manager(actor):
            accessible_pids = get_accessible_project_ids(session, actor)
            if not accessible_pids:
                return {"items": []}
            stmt = stmt.where(AuditEvent.project_id.in_(accessible_pids))
        if action_prefix:
            stmt = stmt.where(AuditEvent.action.like(f"{action_prefix}%"))
        events = session.scalars(stmt.order_by(AuditEvent.created_at.desc()).limit(limit)).all()
        users_by_id = _users_map(session, actor.organisation_id)
        projects_by_id = {
            p.id: p.name
            for p in session.scalars(
                apply_project_assignment_filter(
                    select(Project).where(Project.organisation_id == actor.organisation_id),
                    actor,
                )
            ).all()
        }
        return {
            "items": [
                {
                    "id": a.id,
                    "action": a.action,
                    "entity_type": a.entity_type,
                    "entity_id": a.entity_id,
                    "project_id": a.project_id,
                    "project_name": projects_by_id.get(a.project_id or ""),
                    "actor_id": a.actor_id,
                    "actor_name": users_by_id[a.actor_id].display_name if a.actor_id in users_by_id else "System",
                    "actor_role": users_by_id[a.actor_id].role if a.actor_id in users_by_id else None,
                    "summary": a.summary,
                    "details": a.metadata_json or {},
                    "created_at": a.created_at.isoformat() if a.created_at else None,
                }
                for a in events
            ]
        }

    @router.get("/api/v1/notifications")
    def list_notifications(
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        conditions: list[Any] = [
            Notification.organisation_id == actor.organisation_id,
            Notification.recipient_user_id == actor.user_id,
        ]
        visibility = notification_service.in_app_visibility_predicate(
            session, organisation_id=actor.organisation_id, user_id=actor.user_id
        )
        if visibility is not None:
            # An in-app preference that does not filter the list is a decorative toggle. The predicate
            # is the same one the notification centre, the unread count and "mark all read" use, and it
            # never hides mandatory security/administrative notices.
            conditions.append(visibility)
        rows = session.scalars(
            select(Notification)
            .where(*conditions)
            .order_by(Notification.created_at.desc())
            .limit(40)
        ).all()
        # Phase 19 only *adds* keys to this shape: ``category``/``category_label`` and the per-channel
        # ``deliveries`` state come from the same builder the notification centre uses, so the two
        # read paths cannot drift. Existing keys, ordering and the 40-row bound are unchanged, and the
        # ordinary recipient view never includes sanitised provider error classes or lease internals.
        return {
            "unread_count": sum(1 for r in rows if not r.is_read),
            "items": notification_service.notification_items_payload(session, notifications=rows),
        }

    @router.post("/api/v1/notifications/{notification_id}/read")
    def mark_notification_read(
        notification_id: str,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        # The service helper repeats the ownership check and adds the preference check, so a muted
        # category cannot be marked read by guessing its id (same 404 as someone else's row).
        row = notification_service.visible_own_notification(
            session, actor=actor, notification_id=notification_id
        )
        row.is_read = True
        session.commit()
        return {"id": row.id, "is_read": True}

    @router.post("/api/v1/notifications/read-all")
    def mark_all_notifications_read(
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        conditions: list[Any] = [
            Notification.organisation_id == actor.organisation_id,
            Notification.recipient_user_id == actor.user_id,
            Notification.is_read.is_(False),
        ]
        visibility = notification_service.in_app_visibility_predicate(
            session, organisation_id=actor.organisation_id, user_id=actor.user_id
        )
        if visibility is not None:
            # "Mark all read" must not touch notifications the user cannot see: otherwise a muted
            # category would be silently consumed and would reappear already-read after re-enabling it.
            conditions.append(visibility)
        rows = session.scalars(select(Notification).where(*conditions)).all()
        for r in rows:
            r.is_read = True
        session.commit()
        return {"marked_read": len(rows)}

    # ── AREA B: Project Settings, Assignments, Archive, Restore & Delete ─────

    @router.patch("/api/v1/projects/{project_id}")
    def update_project_settings(
        project_id: str,
        payload: UpdateProjectRequest,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        actor = revalidate_live_actor(session, actor, settings)
        require_roles(actor, {"admin", "pm"}, "update project settings")
        proj = session.get(Project, project_id)
        if proj is None or proj.organisation_id != actor.organisation_id:
            raise CatDomainError(DiagnosticErrorCode.RESOURCE_NOT_FOUND, "Project not found.", http_status=404)

        if payload.name is not None:
            proj.name = payload.name.strip()
        if payload.description is not None:
            proj.description = payload.description.strip()
        if payload.client_name is not None:
            proj.client_name = payload.client_name.strip()
        if payload.domain is not None:
            proj.domain = payload.domain.strip() or "general"
        if payload.status is not None:
            if payload.status not in {"draft", "active", "in_review", "qa", "completed", "archived"}:
                raise CatDomainError(DiagnosticErrorCode.TAG_SYNTAX_INVALID, f"Invalid project status '{payload.status}'.")
            proj.status = payload.status
            if payload.status == "archived" and proj.archived_at is None:
                proj.archived_at = utcnow()
            elif payload.status != "archived":
                proj.archived_at = None
        if payload.project_manager_id is not None:
            validated_pm = validate_org_user_assignment(
                session,
                payload.project_manager_id,
                organisation_id=actor.organisation_id,
                allowed_roles=ELIGIBLE_PM_ROLES,
                field_label="project manager",
            )
            proj.project_manager_id = validated_pm.id if validated_pm is not None else None
        if payload.default_translator_id is not None:
            validated_tr = validate_org_user_assignment(
                session,
                payload.default_translator_id,
                organisation_id=actor.organisation_id,
                allowed_roles=ELIGIBLE_TRANSLATOR_ASSIGNEE_ROLES,
                field_label="default translator",
            )
            proj.default_translator_id = validated_tr.id if validated_tr is not None else None
        if payload.default_reviewer_id is not None:
            validated_rv = validate_org_user_assignment(
                session,
                payload.default_reviewer_id,
                organisation_id=actor.organisation_id,
                allowed_roles=ELIGIBLE_REVIEWER_ASSIGNEE_ROLES,
                field_label="default reviewer",
            )
            proj.default_reviewer_id = validated_rv.id if validated_rv is not None else None
        if payload.due_at is not None:
            proj.due_at = parse_iso_datetime(payload.due_at) if payload.due_at != "" else None
        if payload.primary_tm_id is not None:
            validated_tm = validate_org_tm_reference(
                session,
                payload.primary_tm_id,
                organisation_id=actor.organisation_id,
                source_locale=proj.source_locale,
                target_locale=proj.target_locale,
            )
            proj.primary_tm_id = validated_tm.id if validated_tm is not None else None
        if payload.primary_termbase_id is not None:
            validated_tb = validate_org_termbase_reference(
                session,
                payload.primary_termbase_id,
                organisation_id=actor.organisation_id,
            )
            proj.primary_termbase_id = validated_tb.id if validated_tb is not None else None
        if payload.qa_settings is not None:
            proj.qa_settings_json = normalize_qa_profile(payload.qa_settings)

        proj.updated_at = utcnow()
        sync_primary_resource_bindings(session, proj)
        record_audit_event(
            session,
            organisation_id=actor.organisation_id,
            project_id=proj.id,
            actor_id=actor.user_id,
            action="project.updated",
            entity_type="project",
            entity_id=proj.id,
            summary=f"Updated settings and assignments for project '{proj.name}'.",
        )
        session.commit()
        return serialize_project_summary(session, proj)

    @router.get("/api/v1/projects/{project_id}/resources")
    def get_project_resources(
        project_id: str,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        proj = require_project_access(session, project_id, actor)
        return {
            "project_id": proj.id,
            "qa_settings": normalize_qa_profile(proj.qa_settings_json),
            **serialize_project_resource_bindings(session, proj),
        }

    @router.put("/api/v1/projects/{project_id}/resources")
    def put_project_resources(
        project_id: str,
        payload: UpdateProjectResourcesRequest,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        actor = revalidate_live_actor(session, actor, settings)
        require_roles(actor, {"admin", "pm"}, "configure project linguistic resource cascade")
        proj = session.get(Project, project_id)
        if proj is None or proj.organisation_id != actor.organisation_id:
            raise CatDomainError(DiagnosticErrorCode.RESOURCE_NOT_FOUND, "Project not found.", http_status=404)
        updated = update_project_resource_bindings(
            session,
            project=proj,
            tm_bindings_input=[b.model_dump() for b in payload.tm_bindings]
            if payload.tm_bindings is not None
            else None,
            termbase_bindings_input=[b.model_dump() for b in payload.termbase_bindings]
            if payload.termbase_bindings is not None
            else None,
            actor=actor,
        )
        session.commit()
        return {
            "project_id": proj.id,
            "primary_tm_id": proj.primary_tm_id,
            "primary_termbase_id": proj.primary_termbase_id,
            **updated,
        }

    @router.post("/api/v1/projects/{project_id}/quick-term", status_code=201)
    def quick_add_project_term(
        project_id: str,
        payload: QuickAddProjectTermRequest,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        ensure_sqlite_immediate_write_tx(session)
        actor = revalidate_live_actor(session, actor, settings)
        return quick_add_term_to_project(
            session,
            project_id=project_id,
            source_term=payload.source_term,
            target_term=payload.target_term,
            target_status=payload.target_status,
            domain=payload.domain,
            definition=payload.definition,
            part_of_speech=payload.part_of_speech,
            note=payload.note,
            termbase_id=payload.termbase_id,
            actor=actor,
            settings=settings,
            _actor_revalidated=True,
        )

    @router.post("/api/v1/projects/{project_id}/archive")
    def archive_project(
        project_id: str,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        actor = revalidate_live_actor(session, actor, settings)
        require_roles(actor, {"admin", "pm"}, "archive project")
        proj = session.get(Project, project_id)
        if proj is None or proj.organisation_id != actor.organisation_id:
            raise CatDomainError(DiagnosticErrorCode.RESOURCE_NOT_FOUND, "Project not found.", http_status=404)
        proj.status = "archived"
        proj.archived_at = utcnow()
        proj.updated_at = utcnow()
        record_audit_event(
            session,
            organisation_id=actor.organisation_id,
            project_id=proj.id,
            actor_id=actor.user_id,
            action="project.archived",
            entity_type="project",
            entity_id=proj.id,
            summary=f"Archived project '{proj.name}'. All translations and artifacts remain preserved.",
        )
        session.commit()
        return serialize_project_summary(session, proj)

    @router.post("/api/v1/projects/{project_id}/restore")
    def restore_project(
        project_id: str,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        actor = revalidate_live_actor(session, actor, settings)
        require_roles(actor, {"admin", "pm"}, "restore project")
        proj = session.get(Project, project_id)
        if proj is None or proj.organisation_id != actor.organisation_id:
            raise CatDomainError(DiagnosticErrorCode.RESOURCE_NOT_FOUND, "Project not found.", http_status=404)
        proj.status = "active"
        proj.archived_at = None
        proj.updated_at = utcnow()
        record_audit_event(
            session,
            organisation_id=actor.organisation_id,
            project_id=proj.id,
            actor_id=actor.user_id,
            action="project.restored",
            entity_type="project",
            entity_id=proj.id,
            summary=f"Restored project '{proj.name}' to active workspace.",
        )
        session.commit()
        return serialize_project_summary(session, proj)

    @router.delete("/api/v1/projects/{project_id}")
    def delete_project_controlled(
        project_id: str,
        confirm_name: str = Query(default=""),
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        actor = revalidate_live_actor(session, actor, settings)
        require_roles(actor, {"admin"}, "permanently delete project")
        proj = session.get(Project, project_id)
        if proj is None or proj.organisation_id != actor.organisation_id:
            raise CatDomainError(DiagnosticErrorCode.RESOURCE_NOT_FOUND, "Project not found.", http_status=404)
        if proj.status != "archived":
            raise CatDomainError(
                DiagnosticErrorCode.EXPORT_BLOCKED_BY_QA,
                "Active projects cannot be permanently deleted directly. Archive the project first to protect completed translation work.",
                http_status=422,
                recovery_hint="Archive the project first, then confirm deletion by exact project name if permanent removal is required.",
            )
        if confirm_name.strip() != proj.name:
            raise CatDomainError(
                DiagnosticErrorCode.EXPORT_BLOCKED_BY_QA,
                "Confirmation project name does not match.",
                http_status=422,
                recovery_hint=f"Pass confirm_name='{proj.name}' to confirm permanent deletion.",
            )
        pname = proj.name
        session.delete(proj)
        record_audit_event(
            session,
            organisation_id=actor.organisation_id,
            project_id=None,
            actor_id=actor.user_id,
            action="project.deleted",
            entity_type="project",
            entity_id=project_id,
            summary=f"Permanently deleted archived project '{pname}'.",
        )
        session.commit()
        return {"deleted_project_id": project_id, "name": pname}

    # ── AREA C, H, I, J: Document Assignment, Workflow, Batch QA & Deliveries ─

    @router.patch("/api/v1/documents/{document_id}")
    def update_document_assignment(
        document_id: str,
        payload: UpdateDocumentRequest,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        actor = revalidate_live_actor(session, actor, settings)
        require_project_management_permission(actor, "update document assignments")
        doc, sfv = resolve_document_and_version(session, document_id, actor)
        proj = session.get(Project, sfv.project_id)
        assert proj is not None

        if payload.assigned_translator_id is not None:
            validated_tr = validate_org_user_assignment(
                session,
                payload.assigned_translator_id,
                organisation_id=actor.organisation_id,
                allowed_roles=ELIGIBLE_TRANSLATOR_ASSIGNEE_ROLES,
                field_label="assigned translator",
            )
            new_t = validated_tr.id if validated_tr is not None else None
            if new_t and new_t != sfv.assigned_translator_id and new_t != actor.user_id:
                emit_org_notification(
                    session,
                    organisation_id=actor.organisation_id,
                    recipient_user_id=new_t,
                    kind="assignment",
                    title=f"Assigned as Translator: {sfv.logical_filename}",
                    body=f"You have been assigned to translate '{sfv.logical_filename}' in '{proj.name}'.",
                    link_path=f"/projects/{proj.id}/documents/{doc.id}/editor",
                )
            sfv.assigned_translator_id = new_t

        if payload.assigned_reviewer_id is not None:
            validated_rv = validate_org_user_assignment(
                session,
                payload.assigned_reviewer_id,
                organisation_id=actor.organisation_id,
                allowed_roles=ELIGIBLE_REVIEWER_ASSIGNEE_ROLES,
                field_label="assigned reviewer",
            )
            new_r = validated_rv.id if validated_rv is not None else None
            if new_r and new_r != sfv.assigned_reviewer_id and new_r != actor.user_id:
                emit_org_notification(
                    session,
                    organisation_id=actor.organisation_id,
                    recipient_user_id=new_r,
                    kind="assignment",
                    title=f"Assigned as Reviewer: {sfv.logical_filename}",
                    body=f"You have been assigned to review '{sfv.logical_filename}' in '{proj.name}'.",
                    link_path=f"/projects/{proj.id}/documents/{doc.id}/editor",
                )
            sfv.assigned_reviewer_id = new_r

        if payload.due_at is not None:
            sfv.due_at = parse_iso_datetime(payload.due_at) if payload.due_at != "" else None

        if payload.workflow_status is not None:
            if payload.workflow_status == "delivered":
                raise CatDomainError(
                    DiagnosticErrorCode.DELIVERY_INVALID_TRANSITION,
                    "Document workflow_status cannot be set directly to 'delivered'. Release a validated Delivery Package instead.",
                    stage=ProcessingStage.DELIVERY_PACKAGE,
                    http_status=422,
                    recovery_hint="Approve the document first, then create and transition a delivery package to 'delivered'.",
                )
            valid_wf = {"in_translation", "in_review", "qa_check", "approved"}
            if payload.workflow_status not in valid_wf:
                raise CatDomainError(DiagnosticErrorCode.TAG_SYNTAX_INVALID, "Invalid workflow status.")
            if payload.workflow_status != sfv.workflow_status:
                assert_document_mutable_for_edit(session, sfv, document_id=doc.id)
            if payload.workflow_status == "approved":
                require_roles(actor, {"reviewer", "pm", "admin"}, f"mark document as '{payload.workflow_status}'")
                if not is_sfv_accessible_to_actor(sfv, proj, actor, require_reviewer_assignment=True):
                    raise CatDomainError(
                        DiagnosticErrorCode.AUTHORIZATION_DENIED,
                        "You are not assigned as the reviewer for this document.",
                        http_status=403,
                    )
                approval_stats_patch = validate_document_approval_gates(session, doc=doc, sfv=sfv, actor=actor)
                if sfv.workflow_status != "approved":
                    now_patch = utcnow()
                    digest_patch, _ = compute_document_content_sha256(session, doc.id)
                    next_rev_patch = int(sfv.approved_revision_no or 0) + 1
                    dec_patch = DocumentReviewDecision(
                        organisation_id=actor.organisation_id,
                        project_id=proj.id,
                        document_id=doc.id,
                        source_file_version_id=sfv.id,
                        decision="approved",
                        from_workflow_status=sfv.workflow_status,
                        to_workflow_status="approved",
                        reviewer_id=actor.user_id,
                        reason="Approved via document assignment update",
                        blocking_qa_count=approval_stats_patch["blocking_qa_count"],
                        overridden_qa_count=approval_stats_patch["overridden_qa_count"],
                        pending_tracked_changes_count=approval_stats_patch["pending_tracked_changes_count"],
                        total_segments=approval_stats_patch["total_segments"],
                        reviewed_segments=approval_stats_patch["reviewed_segments"],
                        approved_revision_no=next_rev_patch,
                        content_sha256=digest_patch,
                        created_at=now_patch,
                    )
                    session.add(dec_patch)
                    session.flush()
                    sfv.approved_decision_id = dec_patch.id
                    sfv.approved_revision_no = next_rev_patch
                    sfv.approved_content_sha256 = digest_patch
                    sfv.approved_by_id = actor.user_id
                    sfv.approved_at = now_patch
            elif payload.workflow_status == "in_translation" and sfv.workflow_status in {
                "in_review",
                "qa_check",
                "approved",
                "delivered",
                "acknowledged",
            }:
                require_roles(actor, {"reviewer", "pm", "admin"}, "return document to translation")
                sfv.approved_decision_id = None
                sfv.approved_content_sha256 = ""
            sfv.workflow_status = payload.workflow_status

        sfv.updated_at = utcnow()
        proj.updated_at = utcnow()
        record_audit_event(
            session,
            organisation_id=actor.organisation_id,
            project_id=proj.id,
            actor_id=actor.user_id,
            action="document.assignment_updated",
            entity_type="document",
            entity_id=doc.id,
            summary=f"Updated assignments/deadline for '{sfv.logical_filename}' v{sfv.version_number}.",
        )
        session.commit()
        return get_document_details(session, doc.id, actor)

    @router.post("/api/v1/documents/{document_id}/workflow")
    def transition_document_workflow(
        document_id: str,
        payload: DocumentWorkflowTransitionRequest,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        actor = revalidate_live_actor(session, actor, settings)
        doc, sfv = resolve_document_and_version(session, document_id, actor)
        proj = session.get(Project, sfv.project_id)
        assert proj is not None

        target = payload.target_workflow_status.strip()
        if target == "delivered":
            raise CatDomainError(
                DiagnosticErrorCode.DELIVERY_INVALID_TRANSITION,
                "Document workflow_status cannot be transitioned directly to 'delivered'. Release a validated Delivery Package instead.",
                stage=ProcessingStage.DELIVERY_PACKAGE,
                http_status=422,
                recovery_hint="Approve the document first, then create and transition a delivery package to 'delivered'.",
            )
        allowed = {"in_translation", "in_review", "qa_check", "approved"}
        if target not in allowed:
            raise CatDomainError(
                DiagnosticErrorCode.TAG_SYNTAX_INVALID,
                f"Invalid workflow stage '{target}'.",
                http_status=400,
            )

        assert_document_mutable_for_edit(session, sfv, document_id=doc.id)

        approval_stats: dict[str, int] | None = None
        if target == "approved":
            require_roles(actor, {"reviewer", "pm", "admin"}, f"mark document as '{target}'")
            approval_stats = validate_document_approval_gates(
                session, doc=doc, sfv=sfv, actor=actor
            )
            if not is_sfv_accessible_to_actor(sfv, proj, actor, require_reviewer_assignment=True):
                raise CatDomainError(
                    DiagnosticErrorCode.AUTHORIZATION_DENIED,
                    "You are not assigned as the reviewer for this document.",
                    http_status=403,
                )
        elif target == "in_translation" and sfv.workflow_status in {
            "in_review",
            "qa_check",
            "approved",
            "delivered",
            "acknowledged",
        }:
            require_roles(actor, {"reviewer", "pm", "admin"}, "return document to translation")
            if not is_sfv_accessible_to_actor(sfv, proj, actor, require_reviewer_assignment=True):
                raise CatDomainError(
                    DiagnosticErrorCode.AUTHORIZATION_DENIED,
                    "You are not assigned as the reviewer for this document.",
                    http_status=403,
                )

        prev = sfv.workflow_status
        now_ts = utcnow()
        sfv.workflow_status = target
        sfv.updated_at = now_ts
        proj.updated_at = now_ts

        if target == "approved" and approval_stats is not None:
            approved_digest, _ = compute_document_content_sha256(session, doc.id)
            next_approved_rev = int(sfv.approved_revision_no or 0) + 1
            dec_wf = DocumentReviewDecision(
                organisation_id=actor.organisation_id,
                project_id=proj.id,
                document_id=doc.id,
                source_file_version_id=sfv.id,
                decision="approved",
                from_workflow_status=prev,
                to_workflow_status=target,
                reviewer_id=actor.user_id,
                reason=payload.note.strip(),
                blocking_qa_count=approval_stats["blocking_qa_count"],
                overridden_qa_count=approval_stats["overridden_qa_count"],
                pending_tracked_changes_count=approval_stats["pending_tracked_changes_count"],
                total_segments=approval_stats["total_segments"],
                reviewed_segments=approval_stats["reviewed_segments"],
                approved_revision_no=next_approved_rev,
                content_sha256=approved_digest,
                created_at=now_ts,
            )
            session.add(dec_wf)
            session.flush()
            sfv.approved_decision_id = dec_wf.id
            sfv.approved_revision_no = next_approved_rev
            sfv.approved_content_sha256 = approved_digest
            sfv.approved_by_id = actor.user_id
            sfv.approved_at = now_ts
            session.add(
                DeliveryLifecycleEvent(
                    organisation_id=actor.organisation_id,
                    project_id=proj.id,
                    package_id=None,
                    document_id=doc.id,
                    source_file_version_id=sfv.id,
                    event_type="document.approved_revision",
                    from_state=prev,
                    to_state=target,
                    actor_id=actor.user_id,
                    actor_name=actor.display_name,
                    actor_role=actor.role,
                    client_visible=False,
                    summary=f"Approved revision r{next_approved_rev} of '{sfv.logical_filename}' v{sfv.version_number}.",
                    metadata_json={
                        "decision_id": dec_wf.id,
                        "approved_revision_no": next_approved_rev,
                        "content_sha256": approved_digest,
                    },
                    created_at=now_ts,
                )
            )
        elif target == "in_translation" and prev in {
            "in_review",
            "qa_check",
            "approved",
            "delivered",
            "acknowledged",
        }:
            sfv.approved_decision_id = None
            sfv.approved_content_sha256 = ""
            session.add(
                DeliveryLifecycleEvent(
                    organisation_id=actor.organisation_id,
                    project_id=proj.id,
                    package_id=None,
                    document_id=doc.id,
                    source_file_version_id=sfv.id,
                    event_type="document.reopened_for_revision",
                    from_state=prev,
                    to_state=target,
                    actor_id=actor.user_id,
                    actor_name=actor.display_name,
                    actor_role=actor.role,
                    client_visible=False,
                    summary=(
                        f"Returned '{sfv.logical_filename}' v{sfv.version_number} from '{prev}' "
                        f"to '{target}' for revision."
                    ),
                    metadata_json={"note": payload.note.strip()},
                    created_at=now_ts,
                )
            )

        if target == "in_review" and sfv.assigned_reviewer_id and sfv.assigned_reviewer_id != actor.user_id:
            emit_org_notification(
                session,
                organisation_id=actor.organisation_id,
                recipient_user_id=sfv.assigned_reviewer_id,
                kind="review_ready",
                title=f"Ready for Review: {sfv.logical_filename}",
                body=payload.note.strip() or f"'{sfv.logical_filename}' was submitted for review by {actor.display_name}.",
                link_path=f"/projects/{proj.id}/documents/{doc.id}/editor",
            )
        elif target == "in_translation" and prev in {"in_review", "qa_check", "approved"} and sfv.assigned_translator_id:
            emit_org_notification(
                session,
                organisation_id=actor.organisation_id,
                recipient_user_id=sfv.assigned_translator_id,
                kind="returned",
                title=f"Returned for Revision: {sfv.logical_filename}",
                body=payload.note.strip() or f"Reviewer {actor.display_name} returned '{sfv.logical_filename}' for corrections.",
                link_path=f"/projects/{proj.id}/documents/{doc.id}/editor",
            )
            if payload.note.strip():
                total_segs = int(
                    session.scalar(select(func.count(Segment.id)).where(Segment.document_id == doc.id)) or 0
                )
                session.add(
                    DocumentReviewDecision(
                        organisation_id=actor.organisation_id,
                        project_id=proj.id,
                        document_id=doc.id,
                        source_file_version_id=sfv.id,
                        decision="returned_for_revision",
                        from_workflow_status=prev,
                        to_workflow_status=target,
                        reviewer_id=actor.user_id,
                        reason=payload.note.strip(),
                        total_segments=total_segs,
                        created_at=now_ts,
                    )
                )

        record_audit_event(
            session,
            organisation_id=actor.organisation_id,
            project_id=proj.id,
            actor_id=actor.user_id,
            action="document.workflow_changed",
            entity_type="document",
            entity_id=doc.id,
            summary=f"Changed '{sfv.logical_filename}' workflow stage from '{prev}' to '{target}'.",
            metadata={"from": prev, "to": target, "note": payload.note.strip()},
        )
        session.commit()
        return get_document_details(session, doc.id, actor)

    @router.post("/api/v1/documents/{document_id}/qa/run")
    def execute_batch_document_qa(
        document_id: str,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        return rerun_document_qa(session, document_id=document_id, actor=actor)

    @router.get("/api/v1/documents/{document_id}/deliveries")
    def list_document_deliveries(
        document_id: str,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        doc, _sfv = resolve_document_and_version(session, document_id, actor)
        users_by_id = _users_map(session, actor.organisation_id)
        rows = session.scalars(
            select(ExportDelivery)
            .where(ExportDelivery.document_id == doc.id)
            .order_by(ExportDelivery.created_at.desc())
        ).all()
        return {
            "items": [
                {
                    "id": d.id,
                    "document_id": d.document_id,
                    "project_id": d.project_id,
                    "artifact_id": d.artifact_id,
                    "export_format": d.export_format,
                    "filename": d.filename,
                    "sha256": d.sha256,
                    "size_bytes": int(d.size_bytes),
                    "exported_by": d.exported_by,
                    "exported_by_name": users_by_id[d.exported_by].display_name if d.exported_by in users_by_id else "System",
                    "qa_errors_count": d.qa_errors_count,
                    "qa_warnings_count": d.qa_warnings_count,
                    "validation": d.validation_json or {},
                    "notes": d.notes,
                    "download_url": f"/api/v1/artifacts/{d.artifact_id}/download",
                    "created_at": d.created_at.isoformat() if d.created_at else None,
                }
                for d in rows
            ]
        }

    @router.get("/api/v1/deliveries")
    def list_project_or_org_deliveries(
        project_id: str | None = Query(default=None),
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        stmt = select(ExportDelivery).where(ExportDelivery.organisation_id == actor.organisation_id)
        if project_id:
            require_project_access(session, project_id, actor)
            stmt = stmt.where(ExportDelivery.project_id == project_id)
        elif not is_org_manager(actor):
            accessible_pids = get_accessible_project_ids(session, actor)
            if not accessible_pids:
                return {"items": []}
            stmt = stmt.where(ExportDelivery.project_id.in_(accessible_pids))
        raw_rows = session.scalars(stmt.order_by(ExportDelivery.created_at.desc()).limit(60)).all()
        if not is_org_manager(actor):
            rows: list[ExportDelivery] = []
            for d in raw_rows:
                sfv_d = session.get(SourceFileVersion, d.source_file_version_id) if d.source_file_version_id else None
                proj_d = session.get(Project, d.project_id) if d.project_id else None
                if sfv_d is not None and proj_d is not None and is_sfv_accessible_to_actor(sfv_d, proj_d, actor):
                    rows.append(d)
        else:
            rows = list(raw_rows)
        users_by_id = _users_map(session, actor.organisation_id)
        return {
            "items": [
                {
                    "id": d.id,
                    "document_id": d.document_id,
                    "project_id": d.project_id,
                    "artifact_id": d.artifact_id,
                    "export_format": d.export_format,
                    "filename": d.filename,
                    "sha256": d.sha256,
                    "size_bytes": int(d.size_bytes),
                    "exported_by_name": users_by_id[d.exported_by].display_name if d.exported_by in users_by_id else "System",
                    "qa_errors_count": d.qa_errors_count,
                    "qa_warnings_count": d.qa_warnings_count,
                    "validation": d.validation_json or {},
                    "notes": d.notes,
                    "download_url": f"/api/v1/artifacts/{d.artifact_id}/download",
                    "created_at": d.created_at.isoformat() if d.created_at else None,
                }
                for d in rows
            ]
        }

    # ── AREA I & RELEASE 2 INCREMENT 2: Review, Tracked Changes, Revisions & Collaboration ─

    @router.get("/api/v1/reviews/queue")
    def read_reviewer_workspace_queue(
        scope: str = Query(default="awaiting_review"),
        search: str | None = Query(default=None),
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        return get_reviewer_workspace_overview(
            session,
            scope=scope,
            search=search,
            actor=actor,
        )

    @router.get("/api/v1/documents/{document_id}/review-decisions")
    def read_document_review_decisions(
        document_id: str,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        return list_document_review_decisions(session, document_id=document_id, actor=actor)

    @router.post("/api/v1/documents/{document_id}/review-decision")
    def create_document_review_decision(
        document_id: str,
        payload: DocumentReviewDecisionRequest,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        ensure_sqlite_immediate_write_tx(session)
        actor = revalidate_live_actor(session, actor, settings)
        try:
            return submit_document_review_decision(
                session,
                document_id=document_id,
                decision=payload.decision,
                reason=payload.reason,
                mark_confirmed_as_reviewed=payload.mark_confirmed_as_reviewed,
                actor=actor,
            )
        except Exception:
            session.rollback()
            raise

    @router.get("/api/v1/documents/{document_id}/tracked-changes")
    def read_document_tracked_changes(
        document_id: str,
        status: str | None = Query(default=None),
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        return list_document_tracked_changes(
            session,
            document_id=document_id,
            status_filter=status,
            actor=actor,
        )

    @router.get("/api/v1/segments/{segment_id}/tracked-changes")
    def read_segment_tracked_changes(
        segment_id: str,
        status: str | None = Query(default=None),
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        return list_segment_tracked_changes(
            session,
            segment_id=segment_id,
            status_filter=status,
            actor=actor,
        )

    @router.post("/api/v1/segments/{segment_id}/tracked-changes")
    def create_segment_tracked_changes(
        segment_id: str,
        payload: ProposeTrackedChangesRequest,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        ensure_sqlite_immediate_write_tx(session)
        actor = revalidate_live_actor(session, actor, settings)
        return propose_segment_tracked_changes(
            session,
            segment_id=segment_id,
            target_text=payload.target_text,
            based_on_revision_no=payload.based_on_revision_no,
            idempotency_key=payload.idempotency_key,
            comment=payload.comment,
            actor=actor,
            settings=settings,
            _actor_revalidated=True,
        )

    @router.post("/api/v1/tracked-changes/{change_id}/decision")
    def resolve_individual_tracked_change(
        change_id: str,
        payload: TrackedChangeDecisionRequest,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        ensure_sqlite_immediate_write_tx(session)
        actor = revalidate_live_actor(session, actor, settings)
        return decide_tracked_change(
            session,
            change_id=change_id,
            decision=payload.decision,
            based_on_revision_no=payload.based_on_revision_no,
            note=payload.note,
            actor=actor,
            settings=settings,
            _actor_revalidated=True,
        )

    @router.post("/api/v1/segments/{segment_id}/tracked-changes/decision-all")
    def resolve_all_tracked_changes_in_segment(
        segment_id: str,
        payload: TrackedChangeDecisionRequest,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        ensure_sqlite_immediate_write_tx(session)
        actor = revalidate_live_actor(session, actor, settings)
        return decide_all_segment_tracked_changes(
            session,
            segment_id=segment_id,
            decision=payload.decision,
            based_on_revision_no=payload.based_on_revision_no,
            note=payload.note,
            actor=actor,
            settings=settings,
            _actor_revalidated=True,
        )

    @router.get("/api/v1/segments/{segment_id}/revisions")
    def read_segment_revision_history(
        segment_id: str,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        return list_segment_revisions(session, segment_id=segment_id, actor=actor)

    @router.get("/api/v1/segments/{segment_id}/revisions/compare")
    def compare_two_segment_revisions(
        segment_id: str,
        from_rev: int = Query(..., ge=0),
        to_rev: int = Query(..., ge=0),
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        return compare_segment_revisions(
            session,
            segment_id=segment_id,
            from_revision_no=from_rev,
            to_revision_no=to_rev,
            actor=actor,
        )

    @router.post("/api/v1/segments/{segment_id}/revisions/{revision_no}/restore")
    def restore_prior_segment_revision(
        segment_id: str,
        revision_no: int,
        payload: RestoreSegmentRevisionRequest,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        ensure_sqlite_immediate_write_tx(session)
        actor = revalidate_live_actor(session, actor, settings)
        return restore_segment_revision(
            session,
            segment_id=segment_id,
            target_revision_no=revision_no,
            based_on_revision_no=payload.based_on_revision_no,
            reason=payload.reason,
            idempotency_key=payload.idempotency_key,
            actor=actor,
            settings=settings,
            _actor_revalidated=True,
        )

    @router.get("/api/v1/documents/{document_id}/revisions")
    def read_document_revision_history(
        document_id: str,
        segment_ordinal: int | None = Query(default=None, ge=1),
        origin: str | None = Query(default=None),
        limit: int = Query(default=100, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        return list_document_revisions(
            session,
            document_id=document_id,
            segment_ordinal=segment_ordinal,
            origin_filter=origin,
            limit=limit,
            offset=offset,
            actor=actor,
        )

    @router.get("/api/v1/documents/{document_id}/revisions/compare")
    def compare_document_revisions_endpoint(
        document_id: str,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        return compare_document_translation_vs_review(
            session,
            document_id=document_id,
            actor=actor,
        )

    @router.get("/api/v1/documents/{document_id}/comments")
    def read_document_comments(
        document_id: str,
        unresolved_only: bool = Query(default=False),
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        return list_document_comments(
            session,
            document_id=document_id,
            unresolved_only=unresolved_only,
            actor=actor,
        )

    @router.get("/api/v1/segments/{segment_id}/comments")
    def list_segment_comments(
        segment_id: str,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        return list_threaded_segment_comments(
            session,
            segment_id=segment_id,
            actor=actor,
        )

    @router.post("/api/v1/segments/{segment_id}/comments", status_code=201)
    def add_segment_comment(
        segment_id: str,
        payload: CreateSegmentCommentRequest,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        is_return_governance = payload.comment_kind.strip() == "return_for_correction"
        if is_return_governance:
            ensure_sqlite_immediate_write_tx(session)
            actor = revalidate_live_actor(session, actor, settings)
        return create_threaded_segment_comment(
            session,
            segment_id=segment_id,
            body=payload.body,
            comment_kind=payload.comment_kind,
            parent_comment_id=payload.parent_comment_id,
            mentioned_user_ids=payload.mentioned_user_ids,
            actor=actor,
            settings=settings,
            _actor_revalidated=is_return_governance,
        )

    @router.patch("/api/v1/comments/{comment_id}")
    def resolve_or_reopen_comment(
        comment_id: str,
        payload: ResolveSegmentCommentRequest,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        return toggle_segment_comment_resolution(
            session,
            comment_id=comment_id,
            resolved=payload.resolved,
            cascade_replies=payload.cascade_replies,
            actor=actor,
        )

    @router.post("/api/v1/segments/{segment_id}/review-action")
    def perform_segment_review_action(
        segment_id: str,
        payload: SegmentReviewActionRequest,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        ensure_sqlite_immediate_write_tx(session)
        actor = revalidate_live_actor(session, actor, settings)

        try:
            require_review_permission(actor, f"segment review action '{payload.action}'")
            seg_stmt = (
                select(Segment)
                .where(Segment.id == segment_id)
                .execution_options(populate_existing=True)
            )
            if session.get_bind().dialect.name == "postgresql":
                seg_stmt = seg_stmt.with_for_update()
            with session.no_autoflush:
                seg = session.scalar(seg_stmt)

            doc, sfv, proj = assert_segment_access(
                session, seg, actor, rollback_on_error=True
            )
            assert seg is not None

            action = payload.action.strip()
            status_map = {
                "approve": "reviewed",
                "lock": "locked",
                "unlock": "confirmed" if seg.current_target_plain.strip() else "untranslated",
                "return_for_correction": "draft",
            }
            if action not in status_map:
                raise CatDomainError(
                    DiagnosticErrorCode.TAG_SYNTAX_INVALID,
                    f"Unknown review action '{action}'.",
                )

            # Enforce delivered/acknowledged document & active delivery package immutability
            assert_document_mutable_for_edit(
                session, sfv, document_id=doc.id, rollback_on_error=True
            )

            if action in {"approve", "lock"} and (
                not seg.current_target_plain.strip() or seg.has_blocking_qa
            ):
                raise CatDomainError(
                    DiagnosticErrorCode.CONFIRM_BLOCKED_BY_QA,
                    "Cannot approve or lock an empty segment or a segment with unresolved blocking QA errors.",
                    http_status=422,
                )

            if action == "approve":
                enforce_separation_of_duties(
                    session, doc=doc, sfv=sfv, actor=actor, segment=seg
                )

            # Verify actor holds reviewer assignment on this document (not merely translator assignment)
            assert_segment_access(
                session,
                seg,
                actor,
                require_reviewer_assignment=True,
                rollback_on_error=True,
            )

            if action in {"approve", "lock"}:
                with session.no_autoflush:
                    pending_tc_cnt = int(
                        session.scalar(
                            select(func.count(SegmentTrackedChange.id)).where(
                                SegmentTrackedChange.segment_id == seg.id,
                                SegmentTrackedChange.status == "pending",
                            )
                        )
                        or 0
                    )
                if pending_tc_cnt > 0:
                    raise CatDomainError(
                        DiagnosticErrorCode.CONFIRM_BLOCKED_BY_QA,
                        f"Cannot {action} segment #{seg.ordinal} while {pending_tc_cnt} tracked change(s) remain pending.",
                        http_status=422,
                        recovery_hint="Accept or reject pending tracked changes on this segment first.",
                    )

            next_status = status_map[action]
            now_ts = utcnow()
            next_rev = seg.current_revision_no + 1
            seg.current_revision_no = next_rev
            seg.status = next_status
            seg.updated_at = now_ts
            proj.updated_at = now_ts

            session.add(
                SegmentRevision(
                    segment_id=seg.id,
                    revision_no=next_rev,
                    based_on_revision_no=next_rev - 1,
                    target_text=seg.current_target_text,
                    target_plain=seg.current_target_plain,
                    tag_snapshot_json=extract_tag_tokens_snapshot(seg.current_target_text),
                    status=next_status,
                    origin="review_edit",
                    author_id=actor.user_id,
                    idempotency_key=f"review:{action}:{seg.id}:r{next_rev}",
                    comment=payload.note.strip() or f"Reviewer action: {action}",
                    created_at=now_ts,
                )
            )
            invalidate_document_approval_if_needed(
                session,
                sfv=sfv,
                document_id=doc.id,
                segment_ordinal=seg.ordinal,
                new_revision_no=next_rev,
                actor=actor,
                action_description=f"review action '{action}'",
            )
            if action in {"approve", "lock"} and not seg.has_blocking_qa:
                for binding in get_project_tm_cascade(session, proj):
                    if binding.is_writable:
                        upsert_tm_entry_from_confirmed_segment(
                            session,
                            tm=binding.tm,
                            source_locale=proj.source_locale,
                            target_locale=proj.target_locale,
                            source_text=seg.source_text,
                            target_text=seg.current_target_text,
                            source_plain=seg.source_plain,
                            target_plain=seg.current_target_plain,
                            context_hash=seg.context_hash,
                            origin="review_edit",
                            provenance={
                                "project_id": proj.id,
                                "segment_id": seg.id,
                                "revision_no": next_rev,
                            },
                        )

            record_audit_event(
                session,
                organisation_id=actor.organisation_id,
                project_id=seg.project_id,
                actor_id=actor.user_id,
                action=f"segment.review_{action}",
                entity_type="segment",
                entity_id=seg.id,
                summary=f"Reviewer '{actor.display_name}' applied '{action}' on segment #{seg.ordinal} (→ {next_status}).",
            )
            session.commit()
        except Exception:
            session.rollback()
            raise

        return {
            "segment_id": seg.id,
            "status": seg.status,
            "current_revision_no": seg.current_revision_no,
        }

    # ── AREA F & G: Dedicated Translation Memory & Termbase CRUD ─────────────

    @router.get("/api/v1/tms/{tm_id}")
    def read_tm_detail(
        tm_id: str,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        tm = require_tm_read_access(session, tm_id, actor)
        cnt = session.scalar(select(func.count(TmEntry.id)).where(TmEntry.tm_id == tm.id)) or 0
        linked_projects = session.scalars(
            apply_project_assignment_filter(
                select(Project).where(Project.primary_tm_id == tm.id, Project.organisation_id == actor.organisation_id),
                actor,
            )
        ).all()
        return {
            "id": tm.id,
            "name": tm.name,
            "description": tm.description,
            "source_locale": tm.source_locale,
            "target_locale": tm.target_locale,
            "is_writable": tm.is_writable,
            "entry_count": int(cnt),
            "linked_projects": [{"id": p.id, "name": p.name} for p in linked_projects],
            "created_at": tm.created_at.isoformat() if tm.created_at else None,
        }

    @router.patch("/api/v1/tms/{tm_id}")
    def update_tm_metadata(
        tm_id: str,
        payload: UpdateTmRequest,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        actor = revalidate_live_actor(session, actor, settings)
        require_resource_management_permission(actor, "update translation memory")
        tm = session.get(TranslationMemory, tm_id)
        if tm is None or tm.organisation_id != actor.organisation_id:
            raise CatDomainError(DiagnosticErrorCode.RESOURCE_NOT_FOUND, "Translation memory not found.", http_status=404)
        if payload.name is not None:
            tm.name = payload.name.strip()
        if payload.description is not None:
            tm.description = payload.description.strip()
        if payload.is_writable is not None:
            tm.is_writable = payload.is_writable
        session.commit()
        return read_tm_detail(tm.id, session=session, actor=actor)

    @router.delete("/api/v1/tms/{tm_id}")
    def delete_tm(
        tm_id: str,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        actor = revalidate_live_actor(session, actor, settings)
        require_resource_management_permission(actor, "delete translation memory")
        tm = session.get(TranslationMemory, tm_id)
        if tm is None or tm.organisation_id != actor.organisation_id:
            raise CatDomainError(DiagnosticErrorCode.RESOURCE_NOT_FOUND, "Translation memory not found.", http_status=404)
        if session.get_bind().dialect.name == "sqlite":
            session.execute(text("DELETE FROM tm_entries_fts WHERE tm_id = :tmid"), {"tmid": tm.id})
        name = tm.name
        session.delete(tm)
        record_audit_event(
            session,
            organisation_id=actor.organisation_id,
            project_id=None,
            actor_id=actor.user_id,
            action="tm.deleted",
            entity_type="tm",
            entity_id=tm_id,
            summary=f"Deleted translation memory '{name}'.",
        )
        session.commit()
        return {"deleted_tm_id": tm_id}

    @router.get("/api/v1/tms/{tm_id}/entries")
    def list_tm_entries(
        tm_id: str,
        search: str | None = Query(default=None),
        status: str | None = Query(default=None),
        offset: int = Query(default=0, ge=0),
        limit: int = Query(default=100, ge=1, le=500),
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        tm = require_tm_read_access(session, tm_id, actor)
        stmt = select(TmEntry).where(TmEntry.tm_id == tm.id)
        if search and search.strip():
            q = f"%{search.strip()}%"
            stmt = stmt.where(or_(TmEntry.source_plain.ilike(q), TmEntry.target_plain.ilike(q)))
        if status and status != "all":
            stmt = stmt.where(TmEntry.status == status)
        total = session.scalar(stmt.with_only_columns(func.count(TmEntry.id)).order_by(None)) or 0
        rows = session.scalars(stmt.order_by(TmEntry.updated_at.desc()).offset(offset).limit(limit)).all()
        return {
            "tm_id": tm.id,
            "total": int(total),
            "items": [
                {
                    "id": r.id,
                    "source_locale": r.source_locale,
                    "target_locale": r.target_locale,
                    "source_text": r.source_text,
                    "target_text": r.target_text,
                    "source_plain": r.source_plain,
                    "target_plain": r.target_plain,
                    "status": r.status,
                    "origin": r.origin,
                    "usage_count": r.usage_count,
                    "updated_at": r.updated_at.isoformat() if r.updated_at else None,
                }
                for r in rows
            ],
        }

    @router.post("/api/v1/tms/{tm_id}/entries", status_code=201)
    def add_manual_tm_entry(
        tm_id: str,
        payload: UpsertTmEntryRequest,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        ensure_sqlite_immediate_write_tx(session)
        actor = revalidate_live_actor(session, actor, settings)
        return create_manual_tm_entry(
            session,
            tm_id=tm_id,
            source_text=payload.source_text,
            target_text=payload.target_text,
            status=payload.status or "approved",
            actor=actor,
            settings=settings,
            _actor_revalidated=True,
        )

    @router.patch("/api/v1/tms/{tm_id}/entries/{entry_id}")
    def update_tm_entry(
        tm_id: str,
        entry_id: str,
        payload: UpsertTmEntryRequest,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        ensure_sqlite_immediate_write_tx(session)
        actor = revalidate_live_actor(session, actor, settings)
        return update_manual_tm_entry(
            session,
            tm_id=tm_id,
            entry_id=entry_id,
            source_text=payload.source_text,
            target_text=payload.target_text,
            status=payload.status,
            actor=actor,
            settings=settings,
            _actor_revalidated=True,
        )

    @router.delete("/api/v1/tms/{tm_id}/entries/{entry_id}")
    def delete_tm_entry(
        tm_id: str,
        entry_id: str,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        actor = revalidate_live_actor(session, actor, settings)
        require_resource_management_permission(actor, "delete TM entry")
        entry = session.get(TmEntry, entry_id)
        if entry is None or entry.tm_id != tm_id or entry.organisation_id != actor.organisation_id:
            raise CatDomainError(DiagnosticErrorCode.RESOURCE_NOT_FOUND, "TM entry not found.", http_status=404)
        if session.get_bind().dialect.name == "sqlite":
            session.execute(text("DELETE FROM tm_entries_fts WHERE entry_id = :eid"), {"eid": entry.id})
        session.delete(entry)
        session.commit()
        return {"deleted_entry_id": entry_id}

    @router.patch("/api/v1/termbases/{tb_id}")
    def update_termbase_metadata(
        tb_id: str,
        payload: UpdateTermbaseRequest,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        actor = revalidate_live_actor(session, actor, settings)
        require_resource_management_permission(actor, "update termbase")
        tb = session.get(Termbase, tb_id)
        if tb is None or tb.organisation_id != actor.organisation_id:
            raise CatDomainError(DiagnosticErrorCode.RESOURCE_NOT_FOUND, "Termbase not found.", http_status=404)
        if payload.name is not None:
            tb.name = payload.name.strip()
        if payload.description is not None:
            tb.description = payload.description.strip()
        session.commit()
        return {"id": tb.id, "name": tb.name, "description": tb.description}

    @router.delete("/api/v1/termbases/{tb_id}")
    def delete_termbase(
        tb_id: str,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        actor = revalidate_live_actor(session, actor, settings)
        require_resource_management_permission(actor, "delete termbase")
        tb = session.get(Termbase, tb_id)
        if tb is None or tb.organisation_id != actor.organisation_id:
            raise CatDomainError(DiagnosticErrorCode.RESOURCE_NOT_FOUND, "Termbase not found.", http_status=404)
        session.delete(tb)
        session.commit()
        return {"deleted_termbase_id": tb_id}

    @router.put("/api/v1/termbases/{tb_id}/concepts/{concept_id}")
    def replace_term_concept(
        tb_id: str,
        concept_id: str,
        payload: CreateConceptRequest,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        actor = revalidate_live_actor(session, actor, settings)
        require_resource_management_permission(actor, "edit terminology concept")
        tb = session.get(Termbase, tb_id)
        concept = session.get(TermConcept, concept_id)
        if tb is None or tb.organisation_id != actor.organisation_id or concept is None or concept.termbase_id != tb.id:
            raise CatDomainError(DiagnosticErrorCode.RESOURCE_NOT_FOUND, "Term concept not found.", http_status=404)

        concept.domain = payload.domain.strip()
        concept.definition = payload.definition.strip()
        for existing_term in list(concept.terms):
            session.delete(existing_term)
        session.flush()
        for item in payload.terms:
            loc = canonicalize_bcp47(item.locale)
            t_text = item.term_text.strip()
            if not t_text:
                continue
            status = item.status.strip().lower()
            if status not in {"preferred", "admitted", "forbidden"}:
                status = "preferred"
            session.add(
                Term(
                    concept_id=concept.id,
                    termbase_id=tb.id,
                    locale=loc,
                    term_text=t_text,
                    term_norm=normalize_for_matching(t_text, loc),
                    status=status,
                    part_of_speech=item.part_of_speech.strip(),
                    note=item.note.strip(),
                )
            )
        session.commit()
        return {"concept_id": concept.id}

    @router.delete("/api/v1/termbases/{tb_id}/concepts/{concept_id}")
    def delete_term_concept(
        tb_id: str,
        concept_id: str,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        actor = revalidate_live_actor(session, actor, settings)
        require_resource_management_permission(actor, "delete terminology concept")
        tb = session.get(Termbase, tb_id)
        concept = session.get(TermConcept, concept_id)
        if tb is None or tb.organisation_id != actor.organisation_id or concept is None or concept.termbase_id != tb.id:
            raise CatDomainError(DiagnosticErrorCode.RESOURCE_NOT_FOUND, "Term concept not found.", http_status=404)
        session.delete(concept)
        session.commit()
        return {"deleted_concept_id": concept_id}

    # ── AREA H & L: Cross-Project QA Center & Explainable Reports ────────────

    @router.get("/api/v1/qa/overview")
    def read_qa_workspace_overview(
        project_id: str | None = Query(default=None),
        severity: str | None = Query(default=None),
        status: str | None = Query(default="open"),  # open | overridden | all
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        if project_id:
            require_project_access(session, project_id, actor)
        projects = {
            p.id: p
            for p in session.scalars(
                apply_project_assignment_filter(
                    select(Project).where(
                        Project.organisation_id == actor.organisation_id,
                        Project.status != "archived",
                    ),
                    actor,
                )
            ).all()
        }
        sfv_stmt = select(SourceFileVersion).where(
            SourceFileVersion.organisation_id == actor.organisation_id,
            SourceFileVersion.state == "ready",
        )
        if project_id:
            sfv_stmt = sfv_stmt.where(SourceFileVersion.project_id == project_id)
        sfvs = session.scalars(sfv_stmt).all()

        findings_out: list[dict[str, Any]] = []
        rule_counts: dict[str, int] = {}
        open_errors = 0
        open_warnings = 0
        overridden_total = 0

        for sfv in sfvs:
            proj = projects.get(sfv.project_id)
            if proj is None or not is_sfv_accessible_to_actor(sfv, proj, actor):
                continue
            doc = session.scalar(select(DocumentModel).where(DocumentModel.source_file_version_id == sfv.id))
            if doc is None:
                continue
            segs = session.scalars(
                select(Segment)
                .where(Segment.document_id == doc.id)
                .options(selectinload(Segment.qa_findings))
                .order_by(Segment.ordinal.asc())
            ).all()
            for s in segs:
                for f in s.qa_findings:
                    if f.revision_no != s.current_revision_no:
                        continue
                    st = "overridden" if f.overridden else "open"
                    if st == "open":
                        rule_counts[f.rule_id] = rule_counts.get(f.rule_id, 0) + 1
                        if f.severity == "error":
                            open_errors += 1
                        elif f.severity == "warning":
                            open_warnings += 1
                    else:
                        overridden_total += 1

                    if severity and severity != "all" and f.severity != severity:
                        continue
                    if status and status != "all" and st != status:
                        continue

                    findings_out.append(
                        {
                            "id": f.id,
                            "project_id": proj.id,
                            "project_name": proj.name,
                            "document_id": doc.id,
                            "filename": sfv.logical_filename,
                            "segment_id": s.id,
                            "segment_ordinal": s.ordinal,
                            "source_plain": s.source_plain[:160],
                            "target_plain": s.current_target_plain[:160],
                            "rule_id": f.rule_id,
                            "severity": f.severity,
                            "scope": f.scope,
                            "message": f.message,
                            "status": st,
                            "can_override": f.can_override,
                            "overridden_reason": f.override_reason,
                        }
                    )

        return {
            "summary": {
                "open_errors": open_errors,
                "open_warnings": open_warnings,
                "overridden_count": overridden_total,
                "by_rule": rule_counts,
            },
            "findings": findings_out[:300],
        }

    @router.get("/api/v1/reports/summary")
    def read_enterprise_reports(
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        require_project_management_permission(actor, "view enterprise reports")
        projects = session.scalars(
            select(Project)
            .where(Project.organisation_id == actor.organisation_id)
            .order_by(Project.updated_at.desc())
        ).all()
        active_projects = [p for p in projects if p.status != "archived"]
        project_rows = serialize_project_summaries_batch(session, active_projects)

        users = session.scalars(
            select(User).where(User.organisation_id == actor.organisation_id).order_by(User.display_name.asc())
        ).all()
        sfvs = session.scalars(
            select(SourceFileVersion).where(
                SourceFileVersion.organisation_id == actor.organisation_id,
                SourceFileVersion.state == "ready",
            )
        ).all()

        words_by_sfv_id = (
            {
                sfv_id: int(words or 0)
                for sfv_id, words in session.execute(
                    select(
                        DocumentModel.source_file_version_id,
                        func.coalesce(func.sum(Segment.word_count), 0),
                    )
                    .join(Segment, Segment.document_id == DocumentModel.id)
                    .join(
                        SourceFileVersion,
                        SourceFileVersion.id == DocumentModel.source_file_version_id,
                    )
                    .where(
                        SourceFileVersion.organisation_id == actor.organisation_id,
                        SourceFileVersion.state == "ready",
                    )
                    .group_by(DocumentModel.source_file_version_id)
                ).all()
            }
            if sfvs
            else {}
        )

        workload_by_user: dict[str, dict[str, Any]] = {
            u.id: {
                "user_id": u.id,
                "display_name": u.display_name,
                "role": u.role,
                "job_title": u.job_title,
                "assigned_translation_docs": 0,
                "assigned_review_docs": 0,
                "assigned_words": 0,
                "revisions_authored": 0,
            }
            for u in users
        }
        for sfv in sfvs:
            words = words_by_sfv_id.get(sfv.id, 0)
            if sfv.assigned_translator_id in workload_by_user:
                workload_by_user[sfv.assigned_translator_id]["assigned_translation_docs"] += 1
                workload_by_user[sfv.assigned_translator_id]["assigned_words"] += words
            if sfv.assigned_reviewer_id in workload_by_user:
                workload_by_user[sfv.assigned_reviewer_id]["assigned_review_docs"] += 1

        rev_counts = session.execute(
            select(SegmentRevision.author_id, func.count(SegmentRevision.id))
            .join(Segment, Segment.id == SegmentRevision.segment_id)
            .where(Segment.organisation_id == actor.organisation_id, SegmentRevision.author_id.is_not(None))
            .group_by(SegmentRevision.author_id)
        ).all()
        for uid, cnt in rev_counts:
            if uid in workload_by_user:
                workload_by_user[uid]["revisions_authored"] = int(cnt)

        tms_count = session.scalar(
            select(func.count(TranslationMemory.id)).where(TranslationMemory.organisation_id == actor.organisation_id)
        ) or 0
        tm_entries_count = session.scalar(
            select(func.count(TmEntry.id)).where(TmEntry.organisation_id == actor.organisation_id)
        ) or 0
        tbs_count = session.scalar(
            select(func.count(Termbase.id)).where(Termbase.organisation_id == actor.organisation_id)
        ) or 0
        terms_count = session.scalar(
            select(func.count(Term.id))
            .join(Termbase, Termbase.id == Term.termbase_id)
            .where(Termbase.organisation_id == actor.organisation_id)
        ) or 0
        deliveries_count = session.scalar(
            select(func.count(ExportDelivery.id)).where(ExportDelivery.organisation_id == actor.organisation_id)
        ) or 0

        return {
            "metric_definitions": {
                "word_count_method": "Unicode whitespace/punctuation token count computed on plain source text excluding inline formatting tags.",
                "completion_pct_method": "Percentage of segments in confirmed, reviewed, or locked state out of total segments in active (ready) document versions.",
            },
            "projects": project_rows,
            "team_workload": list(workload_by_user.values()),
            "resources": {
                "translation_memories": int(tms_count),
                "tm_entries": int(tm_entries_count),
                "termbases": int(tbs_count),
                "terms": int(terms_count),
                "exported_deliverables": int(deliveries_count),
            },
        }

    # ── AREA K, M, O: Enterprise Administration & Diagnostics ────────────────

    @router.get("/api/v1/admin/users")
    def admin_list_users(
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        require_roles(actor, {"admin", "pm"}, "view workspace team")
        users = session.scalars(
            select(User)
            .where(User.organisation_id == actor.organisation_id)
            .order_by(User.created_at.asc())
        ).all()
        required_roles, enrolled_map = get_users_mfa_summary_map(
            session,
            organisation_id=actor.organisation_id,
        )
        return {
            "items": [
                _serialize_user(
                    u,
                    mfa_summary={
                        "mfa_enabled": u.id in enrolled_map,
                        "mfa_enrolled_at": (
                            enrolled_map[u.id].isoformat()
                            if u.id in enrolled_map and enrolled_map[u.id] is not None
                            else None
                        ),
                        "mfa_required_by_org": u.role.strip().lower() in required_roles,
                    },
                )
                for u in users
            ]
        }

    @router.post("/api/v1/admin/users", status_code=201)
    def admin_create_user(
        payload: AdminCreateUserRequest,
        request: Request,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        actor = revalidate_live_actor(session, actor, settings)
        require_roles(actor, {"admin"}, "create workspace user")
        role = payload.role.strip().lower()
        allowed_roles = {"admin", "pm", "translator", "reviewer", "client"}
        if actor.role == "platform_admin":
            allowed_roles.add("platform_admin")
        if role not in allowed_roles:
            raise CatDomainError(DiagnosticErrorCode.TAG_SYNTAX_INVALID, f"Invalid role '{role}'.")
        email_norm = payload.email.strip().lower()
        existing = session.scalar(select(User).where(func.lower(User.email) == email_norm))
        if existing is not None:
            raise CatDomainError(
                DiagnosticErrorCode.TAG_SYNTAX_INVALID,
                f"A user with email '{email_norm}' already exists.",
                http_status=409,
            )
        clean_display_name = payload.display_name.strip()
        org = session.get(Organisation, actor.organisation_id)
        ensure_password_policy(
            payload.password,
            account_context=AccountPasswordContext(
                email=email_norm,
                display_name=clean_display_name,
                organisation_slug=org.slug if org is not None else "",
                organisation_name=org.name if org is not None else "",
                role=role,
            ),
            http_status=422,
        )
        user = User(
            organisation_id=actor.organisation_id,
            email=email_norm,
            display_name=clean_display_name,
            role=role,
            job_title=payload.job_title.strip(),
            is_active=True,
            password_hash=hash_password(payload.password),
        )
        session.add(user)
        session.flush()
        record_auth_security_event(
            session,
            settings,
            event_type="auth.user.created",
            outcome="success",
            organisation_id=actor.organisation_id,
            user_id=user.id,
            actor_id=actor.user_id,
            session_id=actor.session_id,
            email_for_hmac=user.email,
            request=request,
            metadata={"assigned_role": user.role},
        )
        record_audit_event(
            session,
            organisation_id=actor.organisation_id,
            project_id=None,
            actor_id=actor.user_id,
            action="admin.user_created",
            entity_type="user",
            entity_id=user.id,
            summary=f"Created user '{user.display_name}' ({user.email}) with role '{user.role}'.",
        )
        session.commit()
        return _serialize_user(user)

    @router.patch("/api/v1/admin/users/{user_id}")
    def admin_update_user(
        user_id: str,
        payload: AdminUpdateUserRequest,
        request: Request,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        actor = revalidate_live_actor(session, actor, settings)
        require_roles(actor, {"admin"}, "modify user role or status")
        # Release `FOR SHARE` from `revalidate_live_actor` before acquiring exclusive `FOR UPDATE`
        # on `User` in canonical WP-3 lock order (`User` -> `UserSession` -> `PasswordResetToken`).
        session.rollback()
        ensure_sqlite_immediate_write_tx(session)
        user_stmt = select(User).where(User.id == user_id).execution_options(populate_existing=True)
        if session.get_bind().dialect.name == "postgresql":
            user_stmt = user_stmt.with_for_update()
        user = session.scalar(user_stmt)
        if user is None or user.organisation_id != actor.organisation_id:
            session.rollback()
            raise CatDomainError(DiagnosticErrorCode.RESOURCE_NOT_FOUND, "User not found.", http_status=404)
        if user.role == "platform_admin" and actor.role != "platform_admin":
            record_auth_security_event(
                session,
                settings,
                event_type="auth.user.update_denied",
                outcome="denied",
                organisation_id=actor.organisation_id,
                user_id=user.id,
                actor_id=actor.user_id,
                session_id=actor.session_id,
                email_for_hmac=user.email,
                request=request,
                metadata={"reason": "target_is_platform_admin"},
            )
            session.commit()
            raise CatDomainError(
                DiagnosticErrorCode.AUTHORIZATION_DENIED,
                "Only a platform operator can modify a platform_admin account.",
                http_status=403,
            )

        if user.id == actor.user_id and payload.is_active is False:
            raise CatDomainError(
                DiagnosticErrorCode.EXPORT_BLOCKED_BY_QA,
                "Administrators cannot deactivate their own active account.",
                http_status=422,
            )

        prev_role = user.role
        prev_active = bool(user.is_active)

        if payload.role is not None:
            role = payload.role.strip().lower()
            allowed_target_roles = {"admin", "pm", "translator", "reviewer", "client"}
            if actor.role == "platform_admin":
                allowed_target_roles.add("platform_admin")
            if role not in allowed_target_roles:
                raise CatDomainError(DiagnosticErrorCode.TAG_SYNTAX_INVALID, f"Invalid role '{role}'.")
            if user.id == actor.user_id and role != actor.role:
                raise CatDomainError(
                    DiagnosticErrorCode.EXPORT_BLOCKED_BY_QA,
                    "Administrators cannot demote their own account.",
                    http_status=422,
                )
            user.role = role
        if payload.display_name is not None:
            user.display_name = payload.display_name.strip()
        if payload.job_title is not None:
            user.job_title = payload.job_title.strip()
        if payload.is_active is not None:
            user.is_active = payload.is_active
        if payload.reset_password is not None:
            org = session.get(Organisation, user.organisation_id)
            ensure_password_policy(
                payload.reset_password,
                account_context=AccountPasswordContext.from_user(user, org),
                http_status=422,
            )
            user.password_hash = hash_password(payload.reset_password)

        role_changed = payload.role is not None and user.role != prev_role
        explicit_deactivate = payload.is_active is False
        deactivated = prev_active and explicit_deactivate
        reactivated = (not prev_active) and (payload.is_active is True)
        password_reset = payload.reset_password is not None

        revoked_count = 0
        revoked_reset_tokens_count = 0
        if explicit_deactivate or password_reset or role_changed:
            if explicit_deactivate:
                revocation_reason = "account_deactivated"
            elif password_reset:
                revocation_reason = "admin_password_reset"
            else:
                revocation_reason = "role_changed"
            revoke_open_mfa_transients_for_user(
                session,
                organisation_id=user.organisation_id,
                user_id=user.id,
                reason=revocation_reason,
            )
            revoked_count = revoke_user_sessions(
                session,
                user_id=user.id,
                organisation_id=user.organisation_id,
                reason=revocation_reason,
                revoked_by_user_id=actor.user_id,
                exclude_session_id=None,
            )
        if explicit_deactivate or password_reset:
            revoked_reset_tokens_count = revoke_outstanding_reset_tokens_for_user(
                session,
                user_id=user.id,
                organisation_id=user.organisation_id,
                reason="account_deactivated" if explicit_deactivate else "admin_password_reset",
            )

        if password_reset:
            record_auth_security_event(
                session,
                settings,
                event_type="auth.password.admin_reset",
                outcome="revoked" if revoked_count else "success",
                organisation_id=actor.organisation_id,
                user_id=user.id,
                actor_id=actor.user_id,
                session_id=actor.session_id,
                email_for_hmac=user.email,
                request=request,
                metadata={
                    "revoked_sessions_count": revoked_count,
                    "revoked_reset_tokens_count": revoked_reset_tokens_count,
                },
            )
        if role_changed:
            record_auth_security_event(
                session,
                settings,
                event_type="auth.user.role_changed",
                outcome="revoked" if revoked_count else "success",
                organisation_id=actor.organisation_id,
                user_id=user.id,
                actor_id=actor.user_id,
                session_id=actor.session_id,
                email_for_hmac=user.email,
                request=request,
                metadata={
                    "previous_role": prev_role,
                    "new_role": user.role,
                    "revoked_sessions_count": revoked_count,
                },
            )
        if deactivated or (explicit_deactivate and revoked_count > 0):
            record_auth_security_event(
                session,
                settings,
                event_type="auth.user.deactivated",
                outcome="revoked" if revoked_count else "success",
                organisation_id=actor.organisation_id,
                user_id=user.id,
                actor_id=actor.user_id,
                session_id=actor.session_id,
                email_for_hmac=user.email,
                request=request,
                metadata={
                    "previously_active": prev_active,
                    "revoked_sessions_count": revoked_count,
                },
            )
        if reactivated:
            record_auth_security_event(
                session,
                settings,
                event_type="auth.user.reactivated",
                outcome="success",
                organisation_id=actor.organisation_id,
                user_id=user.id,
                actor_id=actor.user_id,
                session_id=actor.session_id,
                email_for_hmac=user.email,
                request=request,
                metadata={"previously_active": False},
            )

        record_audit_event(
            session,
            organisation_id=actor.organisation_id,
            project_id=None,
            actor_id=actor.user_id,
            action="admin.user_updated",
            entity_type="user",
            entity_id=user.id,
            summary=f"Updated user '{user.display_name}' (role={user.role}, active={user.is_active}).",
        )
        session.commit()
        return _serialize_user(user, db_session=session)

    @router.get("/api/v1/admin/mfa-policy")
    def admin_get_mfa_policy_route(
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        return get_admin_org_mfa_policy(session, actor=actor)

    @router.put("/api/v1/admin/mfa-policy")
    def admin_update_mfa_policy_route(
        payload: AdminUpdateOrgMfaPolicyRequest,
        request: Request,
        x_tmu_step_up_token: str | None = Header(default=None),
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        return update_admin_org_mfa_policy(
            session,
            settings,
            actor=actor,
            raw_roles=payload.require_mfa_roles,
            raw_step_up_token=_extract_step_up_token(
                payload.step_up_token,
                x_tmu_step_up_token,
            ),
            request=request,
        )

    @router.post("/api/v1/admin/users/{user_id}/reset-mfa")
    def admin_reset_user_mfa_route(
        user_id: str,
        payload: AdminResetUserMfaRequest,
        request: Request,
        x_tmu_step_up_token: str | None = Header(default=None),
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        return admin_reset_user_mfa(
            session,
            settings,
            actor=actor,
            target_user_id=user_id,
            raw_reason=payload.reason,
            raw_step_up_token=_extract_step_up_token(
                payload.step_up_token,
                x_tmu_step_up_token,
            ),
            request=request,
        )

    @router.post("/api/v1/admin/users/{user_id}/revoke-sessions")
    def admin_revoke_user_sessions(
        user_id: str,
        request: Request,
        payload: AdminRevokeUserSessionsRequest | None = Body(default=None),
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        actor = revalidate_live_actor(session, actor, settings)
        require_roles(actor, {"admin"}, "revoke user sessions")
        session.rollback()
        ensure_sqlite_immediate_write_tx(session)
        user_stmt = (
            select(User)
            .where(
                User.id == user_id,
                User.organisation_id == actor.organisation_id,
            )
            .execution_options(populate_existing=True)
        )
        if session.get_bind().dialect.name == "postgresql":
            user_stmt = user_stmt.with_for_update()
        with session.no_autoflush:
            user = session.scalar(user_stmt)
        if user is None:
            session.rollback()
            raise CatDomainError(
                DiagnosticErrorCode.RESOURCE_NOT_FOUND,
                "User not found.",
                http_status=404,
            )
        if user.role == "platform_admin" and actor.role != "platform_admin":
            record_auth_security_event(
                session,
                settings,
                event_type="auth.session.admin_revoke_denied",
                outcome="denied",
                organisation_id=actor.organisation_id,
                user_id=user.id,
                actor_id=actor.user_id,
                session_id=actor.session_id,
                email_for_hmac=user.email,
                request=request,
                metadata={"reason": "target_is_platform_admin"},
            )
            session.commit()
            raise CatDomainError(
                DiagnosticErrorCode.AUTHORIZATION_DENIED,
                "Only a platform operator can revoke sessions of a platform_admin account.",
                http_status=403,
            )

        revoke_open_mfa_transients_for_user(
            session,
            organisation_id=actor.organisation_id,
            user_id=user.id,
            reason="admin_revoked_sessions",
        )
        revoked_count = revoke_user_sessions(
            session,
            user_id=user.id,
            organisation_id=actor.organisation_id,
            reason="admin_revoked_sessions",
            revoked_by_user_id=actor.user_id,
            exclude_session_id=None,
        )
        note = payload.reason.strip() if payload and payload.reason else ""
        record_auth_security_event(
            session,
            settings,
            event_type="auth.session.admin_revoked",
            outcome="revoked",
            organisation_id=actor.organisation_id,
            user_id=user.id,
            actor_id=actor.user_id,
            session_id=actor.session_id,
            email_for_hmac=user.email,
            request=request,
            metadata={"revoked_count": revoked_count, **({"note": note} if note else {})},
        )
        record_audit_event(
            session,
            organisation_id=actor.organisation_id,
            project_id=None,
            actor_id=actor.user_id,
            action="admin.user_sessions_revoked",
            entity_type="user",
            entity_id=user.id,
            summary=f"Revoked {revoked_count} active session(s) for '{user.display_name}'.",
        )
        session.commit()
        return {
            "status": "revoked",
            "user_id": user.id,
            "revoked_count": revoked_count,
            "revoked_reason": "admin_revoked_sessions",
        }

    @router.get("/api/v1/admin/security-audit")
    def admin_list_security_audit(
        event_type: str | None = Query(default=None, max_length=64),
        outcome: str | None = Query(default=None, max_length=32),
        user_id: str | None = Query(default=None, max_length=36),
        limit: int = Query(default=50, ge=1, le=200),
        offset: int = Query(default=0, ge=0, le=10000),
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        require_roles(actor, {"admin"}, "inspect authentication security audit events")
        return query_org_security_audit_events(
            session,
            organisation_id=actor.organisation_id,
            event_type=event_type,
            outcome=outcome,
            user_id=user_id,
            limit=limit,
            offset=offset,
        )

    @router.get("/api/v1/admin/diagnostics")
    def admin_system_diagnostics(
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        require_roles(actor, {"admin"}, "inspect system infrastructure diagnostics")
        dialect = session.get_bind().dialect.name
        serverless = is_serverless_environment()
        project_count = int(
            session.scalar(
                select(func.count(Project.id)).where(
                    Project.organisation_id == actor.organisation_id
                )
            )
            or 0
        )
        total_registered = int(
            session.scalar(
                select(func.count(Artifact.id)).where(
                    Artifact.organisation_id == actor.organisation_id
                )
            )
            or 0
        )
        sample_artifacts = session.scalars(
            select(Artifact)
            .where(Artifact.organisation_id == actor.organisation_id)
            .order_by(Artifact.created_at.desc())
            .limit(50)
        ).all()

        verified_ok = 0
        remote_head_ok = 0
        sampled_count = 0
        remote_heads_used = 0
        max_remote_heads = 5
        missing_or_corrupt: list[dict[str, str]] = []

        for art in sample_artifacts:
            allow_head = artifact_store.backend_kind == "r2" and remote_heads_used < max_remote_heads
            sample_res = artifact_store.verify_diagnostic_sample(
                art,
                allow_remote_head=allow_head,
            )
            if sample_res.remote_head_attempted:
                remote_heads_used += 1
            if sample_res.outcome == "skipped_uncached":
                continue

            sampled_count += 1
            if sample_res.outcome == "verified_sha256":
                verified_ok += 1
            elif sample_res.outcome == "verified_remote_head":
                remote_head_ok += 1
            else:
                missing_or_corrupt.append(
                    {
                        "artifact_id": art.id,
                        "kind": art.kind,
                        "error_code": sample_res.error_code
                        or str(DiagnosticErrorCode.INTERNAL_UNEXPECTED),
                    }
                )

        job_counts = dict(
            session.execute(
                select(ProcessingJob.state, func.count(ProcessingJob.id))
                .where(ProcessingJob.organisation_id == actor.organisation_id)
                .group_by(ProcessingJob.state)
            ).all()
        )

        warnings: list[str] = []
        if serverless and dialect == "sqlite":
            warnings.append(
                "Ephemeral SQLite detected in serverless runtime (/tmp). Multi-instance requests will not share state until PostgreSQL (TMU_CAT_DATABASE_URL / POSTGRES_URL) is configured."
            )
        if artifact_store.backend_kind == "local" and dialect == "postgresql" and not settings.persist_artifacts_in_db:
            warnings.append(
                "PostgreSQL is active with local filesystem storage (storage_backend='local') and persist_artifacts_in_db=false. Configure Cloudflare R2 (TMU_CAT_STORAGE_BACKEND=r2) before running multiple container instances."
            )
        if settings.allow_dev_actor_header:
            warnings.append(
                "Development X-TMU-Actor-Id header switching is enabled. Set TMU_CAT_ALLOW_DEV_ACTOR_HEADER=false and TMU_CAT_REQUIRE_AUTHENTICATED_SESSION=true in staging/production."
            )

        return {
            "status": "healthy" if not missing_or_corrupt and not warnings else "attention_required",
            "app_version": settings.app_version,
            "environment": settings.environment,
            "database_dialect": dialect,
            "storage_backend": artifact_store.backend_kind,
            "serverless_ephemeral": serverless,
            "persist_artifacts_in_db": settings.persist_artifacts_in_db,
            "project_count": project_count,
            "artifact_count": total_registered,
            "artifact_integrity": {
                "total_registered": total_registered,
                "sampled_count": sampled_count,
                "verified_sha256_ok": verified_ok,
                "remote_head_ok": remote_head_ok,
                "verification_mode": (
                    "r2_cache_sha256_plus_head_sample"
                    if artifact_store.backend_kind == "r2"
                    else "local_sha256_sample"
                ),
                "issues": missing_or_corrupt,
            },
            "job_states": {k: int(v) for k, v in job_counts.items()},
            "security_limits": {
                "max_upload_bytes": settings.max_upload_bytes,
                "max_zip_entries": settings.max_zip_entries,
                "max_uncompressed_bytes": settings.max_uncompressed_bytes,
                "max_compression_ratio": settings.max_compression_ratio,
                "max_single_xml_bytes": settings.max_single_xml_bytes,
                "max_xml_depth": settings.max_xml_depth,
                "segment_lease_seconds": settings.segment_lease_seconds,
            },
            "operational_warnings": warnings,
        }

    @router.get("/api/v1/admin/integration-readiness")
    def admin_tmu_integration_readiness(
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        require_roles(actor, {"admin", "pm"}, "view TMU integration readiness")
        return {
            "isolation_status": "standalone_isolated",
            "production_tmu_connected": False,
            "legacy_veritascat_untouched": True,
            "contracts": [
                {
                    "domain": "Identity & Authentication",
                    "interface": "OIDC / JWT Bearer mapping into ActorContext (organisation_id, user_id, role)",
                    "status": "ready_disconnected",
                },
                {
                    "domain": "Project & Job Synchronization",
                    "interface": "REST /api/v1/projects + idempotency-keyed ingestion & delivery webhooks",
                    "status": "ready_disconnected",
                },
                {
                    "domain": "Artifact Storage Boundary",
                    "interface": "SHA-256 content-addressed object_key contract compatible with S3/R2/Supabase Storage",
                    "status": "ready_disconnected",
                },
                {
                    "domain": "Linguistic Interchange",
                    "interface": (
                        "OASIS XLIFF 1.2, TMX 1.4b, ISO 30042 TBX, and validated native document "
                        "filters (.docx, .xlsx, .pptx, .html, .xml, .md, .json)"
                    ),
                    "status": "verified",
                },
            ],
        }

    router.serialize_user_for_db = _serialize_user_for_db  # type: ignore[attr-defined]
    return router
