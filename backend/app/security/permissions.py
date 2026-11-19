"""Centralized P0-A RBAC, assignment isolation, cross-tenant FK validation, and notification scoping.

Distinguishes six explicit security tiers:
1. Platform-level operators (`platform_admin`)
2. Organization administrators (`admin`)
3. Project managers (`pm`)
4. Assigned translators (`translator`)
5. Assigned reviewers (`reviewer`)
6. Client portal users (`client`)

Security guarantees:
- Tenant admins and authorized PMs manage projects, source uploads, and org-wide TM/TB resources.
- Translators and reviewers cannot create projects, upload/supersede source files, or bulk-import/export/overwrite
  organization-wide TM/TB assets.
- Translators and reviewers only discover and access projects, documents, segments, revisions, comments, QA findings,
  linguistic resources, activity events, and downloadable artifacts assigned to them.
- Cross-tenant or nonexistent foreign keys return uniform `404` responses without existence, count, or metadata oracles.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import and_, exists, false, or_, select, true
from sqlalchemy.orm import Session
from sqlalchemy.sql import ColumnElement, Select

from app.db.models import (
    AuditEvent,
    DocumentModel,
    ExportDelivery,
    Notification,
    Project,
    ProjectTermbaseBinding,
    ProjectTmBinding,
    QaFinding,
    Segment,
    SegmentComment,
    SegmentTrackedChange,
    SourceFileVersion,
    Termbase,
    TranslationMemory,
    User,
)
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.domain.identifiers import locales_compatible
from app.domain.notification_channels import CATEGORY_BY_KEY as NOTIFICATION_CATEGORY_BY_KEY
from app.domain.notification_channels import category_for_kind
from app.security.auth import ActorContext, require_roles
from app.services.notification_outbox import enqueue_notification_deliveries

ROLE_PLATFORM_ADMIN = "platform_admin"
ROLE_ORG_ADMIN = "admin"
ROLE_PM = "pm"
ROLE_REVIEWER = "reviewer"
ROLE_TRANSLATOR = "translator"
ROLE_CLIENT = "client"

PLATFORM_OPERATOR_ROLES: frozenset[str] = frozenset({ROLE_PLATFORM_ADMIN})
ORG_ADMIN_ROLES: frozenset[str] = frozenset({ROLE_PLATFORM_ADMIN, ROLE_ORG_ADMIN})
ORG_MANAGEMENT_ROLES: frozenset[str] = frozenset({ROLE_PLATFORM_ADMIN, ROLE_ORG_ADMIN, ROLE_PM})
REVIEW_CAPABLE_ROLES: frozenset[str] = frozenset(
    {ROLE_PLATFORM_ADMIN, ROLE_ORG_ADMIN, ROLE_PM, ROLE_REVIEWER}
)
LINGUIST_ROLES: frozenset[str] = frozenset({ROLE_TRANSLATOR, ROLE_REVIEWER})
INTERNAL_WORKSPACE_ROLES: frozenset[str] = frozenset(
    {ROLE_PLATFORM_ADMIN, ROLE_ORG_ADMIN, ROLE_PM, ROLE_REVIEWER, ROLE_TRANSLATOR}
)

# Role sets eligible to be assigned to project/document workflow slots
ELIGIBLE_PM_ROLES: frozenset[str] = frozenset({ROLE_PLATFORM_ADMIN, ROLE_ORG_ADMIN, ROLE_PM})
ELIGIBLE_TRANSLATOR_ASSIGNEE_ROLES: frozenset[str] = frozenset(
    {ROLE_TRANSLATOR, ROLE_REVIEWER, ROLE_PM, ROLE_ORG_ADMIN, ROLE_PLATFORM_ADMIN}
)
ELIGIBLE_REVIEWER_ASSIGNEE_ROLES: frozenset[str] = frozenset(
    {ROLE_REVIEWER, ROLE_PM, ROLE_ORG_ADMIN, ROLE_PLATFORM_ADMIN}
)
ELIGIBLE_DELIVERY_RECIPIENT_ROLES: frozenset[str] = frozenset(
    {ROLE_CLIENT, ROLE_PM, ROLE_ORG_ADMIN, ROLE_PLATFORM_ADMIN}
)


def is_platform_operator(actor: ActorContext) -> bool:
    return actor.role in PLATFORM_OPERATOR_ROLES


def is_org_admin(actor: ActorContext) -> bool:
    return actor.role in ORG_ADMIN_ROLES


def is_org_manager(actor: ActorContext) -> bool:
    return actor.role in ORG_MANAGEMENT_ROLES


def is_linguist(actor: ActorContext) -> bool:
    return actor.role in LINGUIST_ROLES


def require_org_admin(actor: ActorContext, action_label: str) -> None:
    require_roles(actor, {"admin"}, action_label)


def require_project_management_permission(actor: ActorContext, action_label: str) -> None:
    """Restrict project creation, settings, source upload, and sample generation to Admin/PM."""
    require_roles(actor, {"admin", "pm"}, action_label)


def require_resource_management_permission(actor: ActorContext, action_label: str) -> None:
    """Restrict org-wide TM/TB creation, bulk import, mutation, and deletion to Admin/PM."""
    require_roles(actor, {"admin", "pm"}, action_label)


def require_resource_export_permission(actor: ActorContext, action_label: str) -> None:
    """Explicit export policy: full org-wide TMX/TBX/CSV corpus export requires Admin or PM."""
    require_roles(actor, {"admin", "pm"}, action_label)


def require_review_permission(actor: ActorContext, action_label: str) -> None:
    """Restrict review workspace, tracked changes, and review sign-off actions to Reviewer/PM/Admin."""
    require_roles(actor, {"reviewer", "pm", "admin"}, action_label)


# ── Project & Document Assignment Isolation ──────────────────────────────────


def is_sfv_translator_assigned(
    sfv: SourceFileVersion,
    project: Project | None,
    user_id: str,
) -> bool:
    if sfv.assigned_translator_id == user_id:
        return True
    if sfv.assigned_translator_id is None and project is not None and project.default_translator_id == user_id:
        return True
    return False


def is_sfv_reviewer_assigned(
    sfv: SourceFileVersion,
    project: Project | None,
    user_id: str,
) -> bool:
    if sfv.assigned_reviewer_id == user_id:
        return True
    if sfv.assigned_reviewer_id is None and project is not None and project.default_reviewer_id == user_id:
        return True
    return False


def is_sfv_accessible_to_actor(
    sfv: SourceFileVersion,
    project: Project | None,
    actor: ActorContext,
    *,
    require_reviewer_assignment: bool = False,
) -> bool:
    """Evaluate role- and assignment-aware access to a specific SourceFileVersion."""
    if sfv.organisation_id != actor.organisation_id:
        return False
    if project is not None and project.organisation_id != actor.organisation_id:
        return False
    if is_org_manager(actor):
        return True
    if actor.role == ROLE_TRANSLATOR:
        if require_reviewer_assignment:
            return False
        return is_sfv_translator_assigned(sfv, project, actor.user_id)
    if actor.role == ROLE_REVIEWER:
        if require_reviewer_assignment:
            return is_sfv_reviewer_assigned(sfv, project, actor.user_id)
        return is_sfv_reviewer_assigned(sfv, project, actor.user_id) or is_sfv_translator_assigned(
            sfv, project, actor.user_id
        )
    return False


def sfv_assignment_predicate(
    actor: ActorContext,
    *,
    sfv_col: Any = SourceFileVersion,
    proj_col: Any = Project,
) -> ColumnElement[bool]:
    """Build a SQLAlchemy boolean predicate matching `is_sfv_accessible_to_actor` with 0 extra queries."""
    org_clause = and_(
        sfv_col.organisation_id == actor.organisation_id,
        proj_col.organisation_id == actor.organisation_id,
    )
    if is_org_manager(actor):
        return org_clause
    if actor.role == ROLE_TRANSLATOR:
        return and_(
            org_clause,
            or_(
                sfv_col.assigned_translator_id == actor.user_id,
                and_(
                    sfv_col.assigned_translator_id.is_(None),
                    proj_col.default_translator_id == actor.user_id,
                ),
            ),
        )
    if actor.role == ROLE_REVIEWER:
        return and_(
            org_clause,
            or_(
                sfv_col.assigned_reviewer_id == actor.user_id,
                and_(
                    sfv_col.assigned_reviewer_id.is_(None),
                    proj_col.default_reviewer_id == actor.user_id,
                ),
                sfv_col.assigned_translator_id == actor.user_id,
                and_(
                    sfv_col.assigned_translator_id.is_(None),
                    proj_col.default_translator_id == actor.user_id,
                ),
            ),
        )
    return false()


def apply_audit_event_visibility_filter(stmt: Select, actor: ActorContext) -> Select:
    """Filter `select(AuditEvent)` so operational activity never leaks auth telemetry or unassigned items."""
    stmt = stmt.where(
        AuditEvent.organisation_id == actor.organisation_id,
        ~AuditEvent.action.like("auth.%"),
    )
    if actor.role in {"platform_admin", "admin"}:
        return stmt
    if actor.role == "pm":
        return stmt.where(
            ~AuditEvent.action.like("admin.%"),
            ~AuditEvent.action.like("user.%"),
            AuditEvent.entity_type != "user",
        )
    if actor.role not in LINGUIST_ROLES:
        return stmt.where(false())

    sfv_pred = sfv_assignment_predicate(actor)

    accessible_project_exists = exists(
        apply_project_assignment_filter(
            select(1)
            .select_from(Project)
            .where(
                Project.id == AuditEvent.project_id,
                Project.organisation_id == actor.organisation_id,
            ),
            actor,
        ).correlate(AuditEvent)
    )

    doc_exists = exists(
        select(1)
        .select_from(DocumentModel)
        .join(SourceFileVersion, SourceFileVersion.id == DocumentModel.source_file_version_id)
        .join(Project, Project.id == SourceFileVersion.project_id)
        .where(
            DocumentModel.id == AuditEvent.entity_id,
            sfv_pred,
        )
        .correlate(AuditEvent)
    )

    seg_exists = exists(
        select(1)
        .select_from(Segment)
        .join(DocumentModel, DocumentModel.id == Segment.document_id)
        .join(SourceFileVersion, SourceFileVersion.id == DocumentModel.source_file_version_id)
        .join(Project, Project.id == SourceFileVersion.project_id)
        .where(
            Segment.id == AuditEvent.entity_id,
            sfv_pred,
        )
        .correlate(AuditEvent)
    )

    tc_exists = exists(
        select(1)
        .select_from(SegmentTrackedChange)
        .join(DocumentModel, DocumentModel.id == SegmentTrackedChange.document_id)
        .join(SourceFileVersion, SourceFileVersion.id == DocumentModel.source_file_version_id)
        .join(Project, Project.id == SourceFileVersion.project_id)
        .where(
            SegmentTrackedChange.id == AuditEvent.entity_id,
            sfv_pred,
        )
        .correlate(AuditEvent)
    )

    comment_exists = exists(
        select(1)
        .select_from(SegmentComment)
        .join(DocumentModel, DocumentModel.id == SegmentComment.document_id)
        .join(SourceFileVersion, SourceFileVersion.id == DocumentModel.source_file_version_id)
        .join(Project, Project.id == SourceFileVersion.project_id)
        .where(
            SegmentComment.id == AuditEvent.entity_id,
            sfv_pred,
        )
        .correlate(AuditEvent)
    )

    qa_exists = exists(
        select(1)
        .select_from(QaFinding)
        .join(DocumentModel, DocumentModel.id == QaFinding.document_id)
        .join(SourceFileVersion, SourceFileVersion.id == DocumentModel.source_file_version_id)
        .join(Project, Project.id == SourceFileVersion.project_id)
        .where(
            QaFinding.id == AuditEvent.entity_id,
            sfv_pred,
        )
        .correlate(AuditEvent)
    )

    export_artifact_exists = exists(
        select(1)
        .select_from(ExportDelivery)
        .join(SourceFileVersion, SourceFileVersion.id == ExportDelivery.source_file_version_id)
        .join(Project, Project.id == SourceFileVersion.project_id)
        .where(
            ExportDelivery.artifact_id == AuditEvent.entity_id,
            sfv_pred,
        )
        .correlate(AuditEvent)
    )

    return stmt.where(
        and_(
            AuditEvent.project_id.is_not(None),
            accessible_project_exists,
            or_(
                AuditEvent.entity_type.in_(
                    ("project", "tm", "translation_memory", "termbase", "term_concept")
                ),
                and_(AuditEvent.entity_type == "document", doc_exists),
                and_(AuditEvent.entity_type == "segment", seg_exists),
                and_(AuditEvent.entity_type == "tracked_change", tc_exists),
                and_(AuditEvent.entity_type == "segment_comment", comment_exists),
                and_(AuditEvent.entity_type == "qa_finding", qa_exists),
                and_(AuditEvent.entity_type == "artifact", export_artifact_exists),
            ),
        )
    )


def apply_project_assignment_filter(stmt: Select, actor: ActorContext) -> Select:
    """Restrict SQLAlchemy `select(Project)` queries to assigned projects for linguists."""
    if is_org_manager(actor):
        return stmt
    if actor.role == ROLE_TRANSLATOR:
        return stmt.where(
            or_(
                Project.default_translator_id == actor.user_id,
                exists(
                    select(SourceFileVersion.id).where(
                        SourceFileVersion.project_id == Project.id,
                        SourceFileVersion.state != "rejected",
                        SourceFileVersion.assigned_translator_id == actor.user_id,
                    )
                ),
            )
        )
    if actor.role == ROLE_REVIEWER:
        return stmt.where(
            or_(
                Project.default_reviewer_id == actor.user_id,
                Project.default_translator_id == actor.user_id,
                exists(
                    select(SourceFileVersion.id).where(
                        SourceFileVersion.project_id == Project.id,
                        SourceFileVersion.state != "rejected",
                        or_(
                            SourceFileVersion.assigned_reviewer_id == actor.user_id,
                            SourceFileVersion.assigned_translator_id == actor.user_id,
                        ),
                    )
                ),
            )
        )
    return stmt.where(Project.id == "__none__")


def is_project_accessible_to_actor(
    session: Session,
    project: Project,
    actor: ActorContext,
) -> bool:
    if project.organisation_id != actor.organisation_id:
        return False
    if is_org_manager(actor):
        return True
    if actor.role == ROLE_TRANSLATOR:
        if project.default_translator_id == actor.user_id:
            return True
        has_doc = session.scalar(
            select(SourceFileVersion.id)
            .where(
                SourceFileVersion.project_id == project.id,
                SourceFileVersion.state != "rejected",
                SourceFileVersion.assigned_translator_id == actor.user_id,
            )
            .limit(1)
        )
        return has_doc is not None
    if actor.role == ROLE_REVIEWER:
        if actor.user_id in {project.default_reviewer_id, project.default_translator_id}:
            return True
        has_doc = session.scalar(
            select(SourceFileVersion.id)
            .where(
                SourceFileVersion.project_id == project.id,
                SourceFileVersion.state != "rejected",
                or_(
                    SourceFileVersion.assigned_reviewer_id == actor.user_id,
                    SourceFileVersion.assigned_translator_id == actor.user_id,
                ),
            )
            .limit(1)
        )
        return has_doc is not None
    return False


def require_project_access(
    session: Session,
    project_id: str,
    actor: ActorContext,
) -> Project:
    """Resolve `Project` with strict org + assignment isolation (returns 404 without oracle leakage)."""
    proj = session.get(Project, project_id)
    if proj is None or not is_project_accessible_to_actor(session, proj, actor):
        raise CatDomainError(
            DiagnosticErrorCode.RESOURCE_NOT_FOUND,
            "Project not found.",
            http_status=404,
        )
    return proj


def get_accessible_project_ids(session: Session, actor: ActorContext) -> set[str]:
    """Return all project IDs in `actor.organisation_id` visible to `actor`."""
    stmt = select(Project.id).where(Project.organisation_id == actor.organisation_id)
    stmt = apply_project_assignment_filter(stmt, actor)
    return set(session.scalars(stmt).all())


def get_accessible_tm_ids(session: Session, actor: ActorContext) -> set[str] | None:
    """Return `None` when all org TMs are visible (Admin/PM), else the set of TMs bound to assigned projects."""
    if is_org_manager(actor):
        return None
    proj_ids = get_accessible_project_ids(session, actor)
    if not proj_ids:
        return set()
    primary_ids = {
        tid
        for tid in session.scalars(
            select(Project.primary_tm_id).where(
                Project.id.in_(proj_ids),
                Project.primary_tm_id.is_not(None),
            )
        ).all()
        if tid
    }
    cascade_ids = set(
        session.scalars(
            select(ProjectTmBinding.tm_id)
            .join(TranslationMemory, TranslationMemory.id == ProjectTmBinding.tm_id)
            .where(
                ProjectTmBinding.project_id.in_(proj_ids),
                TranslationMemory.organisation_id == actor.organisation_id,
            )
        ).all()
    )
    return primary_ids | cascade_ids


def get_accessible_termbase_ids(session: Session, actor: ActorContext) -> set[str] | None:
    """Return `None` when all org Termbases are visible (Admin/PM), else Termbases bound to assigned projects."""
    if is_org_manager(actor):
        return None
    proj_ids = get_accessible_project_ids(session, actor)
    if not proj_ids:
        return set()
    primary_ids = {
        tbid
        for tbid in session.scalars(
            select(Project.primary_termbase_id).where(
                Project.id.in_(proj_ids),
                Project.primary_termbase_id.is_not(None),
            )
        ).all()
        if tbid
    }
    cascade_ids = set(
        session.scalars(
            select(ProjectTermbaseBinding.termbase_id)
            .join(Termbase, Termbase.id == ProjectTermbaseBinding.termbase_id)
            .where(
                ProjectTermbaseBinding.project_id.in_(proj_ids),
                Termbase.organisation_id == actor.organisation_id,
            )
        ).all()
    )
    return primary_ids | cascade_ids


def require_tm_read_access(
    session: Session,
    tm_id: str,
    actor: ActorContext,
) -> TranslationMemory:
    tm = session.get(TranslationMemory, tm_id)
    if tm is None or tm.organisation_id != actor.organisation_id:
        raise CatDomainError(
            DiagnosticErrorCode.RESOURCE_NOT_FOUND,
            "Translation memory not found.",
            http_status=404,
        )
    allowed_ids = get_accessible_tm_ids(session, actor)
    if allowed_ids is not None and tm.id not in allowed_ids:
        raise CatDomainError(
            DiagnosticErrorCode.RESOURCE_NOT_FOUND,
            "Translation memory not found.",
            http_status=404,
        )
    return tm


def require_termbase_read_access(
    session: Session,
    tb_id: str,
    actor: ActorContext,
) -> Termbase:
    tb = session.get(Termbase, tb_id)
    if tb is None or tb.organisation_id != actor.organisation_id:
        raise CatDomainError(
            DiagnosticErrorCode.RESOURCE_NOT_FOUND,
            "Termbase not found.",
            http_status=404,
        )
    allowed_ids = get_accessible_termbase_ids(session, actor)
    if allowed_ids is not None and tb.id not in allowed_ids:
        raise CatDomainError(
            DiagnosticErrorCode.RESOURCE_NOT_FOUND,
            "Termbase not found.",
            http_status=404,
        )
    return tb


def assert_segment_access(
    session: Session,
    seg: Segment | None,
    actor: ActorContext,
    *,
    require_reviewer_assignment: bool = False,
    rollback_on_error: bool = False,
) -> tuple[DocumentModel, SourceFileVersion, Project]:
    """Verify org + document assignment isolation for a `Segment` (raises 404 without oracle leakage)."""
    if seg is None or seg.organisation_id != actor.organisation_id:
        if rollback_on_error:
            session.rollback()
        raise CatDomainError(
            DiagnosticErrorCode.RESOURCE_NOT_FOUND,
            "Segment not found.",
            http_status=404,
        )
    doc = session.get(DocumentModel, seg.document_id)
    sfv = session.get(SourceFileVersion, doc.source_file_version_id) if doc is not None else None
    proj = session.get(Project, sfv.project_id) if sfv is not None else None
    if doc is None or sfv is None or proj is None or not is_sfv_accessible_to_actor(
        sfv,
        proj,
        actor,
        require_reviewer_assignment=require_reviewer_assignment,
    ):
        # Distinguish a pure role/assignment violation for an already-assigned translator on a review action
        if (
            require_reviewer_assignment
            and doc is not None
            and sfv is not None
            and proj is not None
            and is_sfv_accessible_to_actor(sfv, proj, actor, require_reviewer_assignment=False)
        ):
            if rollback_on_error:
                session.rollback()
            raise CatDomainError(
                DiagnosticErrorCode.AUTHORIZATION_DENIED,
                "You are not assigned as the reviewer for this document.",
                stage=ProcessingStage.UPLOAD_STREAM,
                http_status=403,
                recovery_hint="Have a Project Manager assign you as Reviewer on this document.",
            )
        if rollback_on_error:
            session.rollback()
        raise CatDomainError(
            DiagnosticErrorCode.RESOURCE_NOT_FOUND,
            "Segment not found.",
            http_status=404,
        )
    return doc, sfv, proj


# ── Cross-Tenant Foreign-Key & Notification Validation ───────────────────────


def validate_org_tm_reference(
    session: Session,
    tm_id: str | None,
    *,
    organisation_id: str,
    source_locale: str | None = None,
    target_locale: str | None = None,
) -> TranslationMemory | None:
    """Validate that a referenced `tm_id` belongs to `organisation_id` (404 on foreign/unknown)."""
    clean_id = (tm_id or "").strip()
    if not clean_id:
        return None
    tm = session.get(TranslationMemory, clean_id)
    if tm is None or tm.organisation_id != organisation_id:
        raise CatDomainError(
            DiagnosticErrorCode.RESOURCE_NOT_FOUND,
            "Translation memory not found.",
            http_status=404,
        )
    if source_locale and target_locale:
        if not (
            locales_compatible(tm.source_locale, source_locale)
            and locales_compatible(tm.target_locale, target_locale)
        ):
            raise CatDomainError(
                DiagnosticErrorCode.LOCALE_PAIR_MISMATCH,
                (
                    f"Translation memory '{tm.name}' ({tm.source_locale}->{tm.target_locale}) does not "
                    f"match project language pair ({source_locale}->{target_locale})."
                ),
                http_status=422,
            )
    return tm


def validate_org_termbase_reference(
    session: Session,
    tb_id: str | None,
    *,
    organisation_id: str,
) -> Termbase | None:
    """Validate that a referenced `tb_id` belongs to `organisation_id` (404 on foreign/unknown)."""
    clean_id = (tb_id or "").strip()
    if not clean_id:
        return None
    tb = session.get(Termbase, clean_id)
    if tb is None or tb.organisation_id != organisation_id:
        raise CatDomainError(
            DiagnosticErrorCode.RESOURCE_NOT_FOUND,
            "Termbase not found.",
            http_status=404,
        )
    return tb


def validate_org_user_assignment(
    session: Session,
    user_id: str | None,
    *,
    organisation_id: str,
    allowed_roles: set[str] | frozenset[str],
    field_label: str,
) -> User | None:
    """Validate that an assigned user exists in `organisation_id`, is active, and holds an eligible role."""
    clean_id = (user_id or "").strip()
    if not clean_id:
        return None
    user = session.get(User, clean_id)
    if user is None or user.organisation_id != organisation_id:
        raise CatDomainError(
            DiagnosticErrorCode.RESOURCE_NOT_FOUND,
            "Referenced user not found.",
            http_status=404,
        )
    if not user.is_active:
        raise CatDomainError(
            DiagnosticErrorCode.AUTHORIZATION_DENIED,
            f"Inactive user cannot be assigned as {field_label}.",
            http_status=422,
        )
    if user.role not in allowed_roles:
        raise CatDomainError(
            DiagnosticErrorCode.AUTHORIZATION_DENIED,
            f"User role '{user.role}' cannot be assigned as {field_label}.",
            http_status=422,
        )
    return user


def emit_org_notification(
    session: Session,
    *,
    organisation_id: str,
    recipient_user_id: str | None,
    kind: str,
    title: str,
    body: str,
    link_path: str,
    allow_client_recipient: bool = False,
    category: str | None = None,
    idempotency_key: str | None = None,
    allow_email: bool | None = None,
) -> Notification | None:
    """Persist an in-app notification ONLY if `recipient_user_id` is an active member of `organisation_id`.

    Phase 19 adds the durable delivery ledger: the notification row, its ``in_app``/``email`` delivery
    records and the first in-app attempt are all added to the **caller's** session, so they commit or
    roll back as one unit with the domain change that produced them. Nothing here sends anything — the
    email intent is queued and can only be attempted by the run-once delivery worker.

    ``category`` is stored on the notification when supplied (``NULL`` means "derive it from ``kind``",
    which is what every pre-Phase-19 row means). ``idempotency_key`` lets a caller enqueue from a
    replayable event without creating a second delivery.
    """
    clean_uid = (recipient_user_id or "").strip()
    if not clean_uid:
        return None
    recipient = session.get(User, clean_uid)
    if recipient is None or recipient.organisation_id != organisation_id or not recipient.is_active:
        return None
    if not allow_client_recipient and recipient.role == ROLE_CLIENT:
        return None
    # Store the *resolved* category on every new row (an explicit category wins; otherwise it is the
    # documented mapping of the legacy ``kind``). Pre-Phase-19 rows keep ``NULL`` and are resolved from
    # ``kind`` on read, so nothing is backfilled and no historical meaning is invented.
    explicit_category = (
        category.strip() if category and category.strip() in NOTIFICATION_CATEGORY_BY_KEY else None
    )
    resolved_category = explicit_category or category_for_kind(kind)
    notif = Notification(
        organisation_id=organisation_id,
        recipient_user_id=recipient.id,
        kind=kind,
        title=title,
        body=body,
        link_path=link_path,
        category=resolved_category,
    )
    session.add(notif)
    # Flush inside the same transaction so the ledger rows can reference a real notification id; a
    # failure here rolls the notification back with it, so no orphan delivery can ever exist.
    session.flush()
    enqueue_notification_deliveries(
        session,
        notification=notif,
        recipient=recipient,
        category=category,
        idempotency_key=idempotency_key,
        allow_email=allow_email,
    )
    return notif
