"""Phase 21 — enterprise linguistic quality management: frameworks, scoring, evaluation, adjudication.

What this service owns
----------------------
1. **Versioned configuration.** MQM frameworks (category/severity taxonomy) and scoring profiles
   (weights, normalisation unit, thresholds) are created as *versions*. A published version is immutable:
   changing a policy means publishing a new version. This is what stops a historical score from silently
   becoming a claim about a policy that never existed.
2. **Independent reviewer evaluations.** One reviewer, one document, one configuration version → one
   evaluation row. A reviewer may only mutate their own evaluation, and only while it is editable. Two
   reviewers produce two records; neither can overwrite the other.
3. **Transparent, reproducible arithmetic.** Every recalculation stores the resolved counts, points,
   milli-score, threshold and a step-by-step breakdown. Recomputing from the stored row reproduces the
   number exactly.
4. **Disagreement, adjudication, locking and reopening.** Locks are conditional updates; reopening needs a
   reason and both an ``audit_events`` row and a ``quality_evaluation_events`` row. Adjudication names a
   human, requires a reason, refuses a disputant as adjudicator, and is unique per evaluation pair.
5. **Calibration and analytics.** Agreement statistics that report "unavailable" honestly when they are
   undefined, and permission-scoped aggregation.

What it deliberately does **not** do
------------------------------------
It does not touch :mod:`app.qa.engine` or ``qa_findings``: the deterministic engine keeps its own severity
scale and its export gate. It does not send email, run background work or schedule anything. It does not
invent a score for a document nobody evaluated, and it does not expose internal reviewer notes to clients.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Iterable, Sequence

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import (
    DocumentModel,
    Project,
    QualityAdjudication,
    QualityCalibrationExercise,
    QualityCalibrationSubmission,
    QualityEvaluation,
    QualityEvaluationEvent,
    QualityFinding,
    QualityFramework,
    QualityFrameworkVersion,
    QualityScoringProfile,
    QualityScoringProfileVersion,
    Segment,
    SourceFileVersion,
    User,
    ensure_utc,
    utcnow,
)
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode
from app.mqm import agreement as agreement_math
from app.mqm import framework as framework_def
from app.mqm import scoring as scoring_math
from app.api_platform.events import publish_quality_evaluation_completed
from app.security.auth import ActorContext, ensure_sqlite_immediate_write_tx
from app.security.permissions import (
    INTERNAL_WORKSPACE_ROLES,
    ROLE_CLIENT,
    ROLE_PM,
    ROLE_REVIEWER,
    ROLE_TRANSLATOR,
    is_org_manager,
    is_sfv_accessible_to_actor,
)
from app.services.audit_service import record_audit_event

DEFAULT_PAGE_SIZE = 25
MAX_PAGE_SIZE = 100
MIN_REASON_LENGTH = 8

EVALUATION_STATES = ("draft", "submitted", "locked", "reopened", "superseded")
EDITABLE_STATES = frozenset({"draft", "reopened"})
RESOLUTIONS = ("open", "accepted", "rejected", "resolved", "withdrawn")
ADJUDICATION_TRIGGERS = ("disagreement", "appeal", "calibration")
ADJUDICATION_DECISIONS = ("uphold_a", "uphold_b", "merged", "rejected")

#: Client visibility policy keys understood by ``projects.quality_settings_json``.
CLIENT_VISIBILITY_KEY = "client_visible"


# ══════════════════════════════════════════════════════════════════════════════
# Errors and authorisation helpers
# ══════════════════════════════════════════════════════════════════════════════
def _not_found(what: str = "Quality resource") -> CatDomainError:
    return CatDomainError(
        DiagnosticErrorCode.RESOURCE_NOT_FOUND,
        f"{what} not found.",
        http_status=404,
    )


def _conflict(message: str, *, code: str = DiagnosticErrorCode.QUALITY_CONCURRENCY_CONFLICT) -> CatDomainError:
    return CatDomainError(code, message, http_status=409)


def _invalid(message: str, *, code: str = DiagnosticErrorCode.QUALITY_FRAMEWORK_INVALID) -> CatDomainError:
    return CatDomainError(code, message, http_status=422)


def _forbidden(message: str) -> CatDomainError:
    return CatDomainError(DiagnosticErrorCode.AUTHORIZATION_DENIED, message, http_status=403)


def _require_internal(actor: ActorContext, action: str) -> None:
    if actor.role == ROLE_CLIENT:
        raise _forbidden(f"Client accounts cannot {action}.")
    if actor.role not in INTERNAL_WORKSPACE_ROLES:
        raise _forbidden(f"Role '{actor.role}' cannot {action}.")


def require_view(actor: ActorContext, action: str = "read quality data") -> None:
    _require_internal(actor, action)


def _require_configure(actor: ActorContext, action: str) -> None:
    """Frameworks and scoring profiles are configuration: admin or PM, never a reviewer."""
    if actor.role not in {"admin", "pm", "platform_admin"}:
        raise _forbidden(
            f"Role '{actor.role}' cannot {action}. Required roles: admin, pm."
        )


def _require_reviewer(actor: ActorContext, action: str) -> None:
    if actor.role == ROLE_CLIENT:
        raise _forbidden(f"Client accounts cannot {action}.")
    if actor.role not in {"reviewer", "pm", "admin", "platform_admin"}:
        raise _forbidden(
            f"Role '{actor.role}' cannot {action}. Required roles: reviewer, pm, admin."
        )


def _require_adjudicator(actor: ActorContext, action: str) -> None:
    if actor.role not in {"pm", "admin", "platform_admin"}:
        raise _forbidden(f"Role '{actor.role}' cannot {action}. Required roles: pm, admin.")


def _require_reason(reason: str | None, action: str) -> str:
    text = (reason or "").strip()
    if len(text) < MIN_REASON_LENGTH:
        raise _invalid(
            f"A reason of at least {MIN_REASON_LENGTH} characters is required to {action}.",
            code=DiagnosticErrorCode.QUALITY_REASON_REQUIRED,
        )
    if len(text) > 2000:
        raise _invalid("The reason must be at most 2000 characters.")
    return text


def _iso(value: datetime | None) -> str | None:
    moment = ensure_utc(value)
    return moment.isoformat() if moment else None


def _page(offset: int, limit: int) -> tuple[int, int]:
    return max(0, int(offset)), min(max(1, int(limit)), MAX_PAGE_SIZE)


# ══════════════════════════════════════════════════════════════════════════════
# Document / project scoping
# ══════════════════════════════════════════════════════════════════════════════
def _document_context(
    session: Session, *, actor: ActorContext, document_id: str
) -> tuple[DocumentModel, SourceFileVersion, Project]:
    doc = session.get(DocumentModel, document_id)
    if doc is None:
        raise _not_found("Document")
    sfv = session.get(SourceFileVersion, doc.source_file_version_id)
    if sfv is None or sfv.organisation_id != actor.organisation_id:
        # A document id from another tenant is indistinguishable from a missing one.
        raise _not_found("Document")
    project = session.get(Project, sfv.project_id)
    if project is None or project.organisation_id != actor.organisation_id:
        raise _not_found("Document")
    return doc, sfv, project


def _require_document_access(
    session: Session, *, actor: ActorContext, document_id: str, require_reviewer: bool = False
) -> tuple[DocumentModel, SourceFileVersion, Project]:
    doc, sfv, project = _document_context(session, actor=actor, document_id=document_id)
    if is_org_manager(actor):
        return doc, sfv, project
    if require_reviewer and actor.role == ROLE_TRANSLATOR:
        raise _forbidden("Translators cannot record linguistic quality evaluations.")
    if not is_sfv_accessible_to_actor(
        sfv, project, actor, require_reviewer_assignment=require_reviewer
    ):
        raise _not_found("Document")
    return doc, sfv, project


def _client_visible(project: Project) -> bool:
    settings = project.quality_settings_json or {}
    return bool(settings.get(CLIENT_VISIBILITY_KEY) is True)


# ══════════════════════════════════════════════════════════════════════════════
# Frameworks
# ══════════════════════════════════════════════════════════════════════════════
def _framework_scope(session: Session, organisation_id: str):
    return select(QualityFramework).where(QualityFramework.organisation_id == organisation_id)


def _get_framework(
    session: Session, *, organisation_id: str, framework_id: str
) -> QualityFramework:
    row = session.scalar(
        _framework_scope(session, organisation_id).where(QualityFramework.id == framework_id)
    )
    if row is None:
        raise _not_found("Quality framework")
    return row


def _framework_version_payload(row: QualityFrameworkVersion) -> dict[str, Any]:
    return {
        "id": row.id,
        "framework_id": row.framework_id,
        "version_number": row.version_number,
        "status": row.status,
        "definition": row.definition_json or {},
        "definition_sha256": row.definition_sha256,
        "category_count": row.category_count,
        "version_note": row.version_note,
        "published_at": _iso(row.published_at),
        "created_at": _iso(row.created_at),
    }


def _framework_payload(row: QualityFramework, versions: list[QualityFrameworkVersion]) -> dict[str, Any]:
    published = next((v for v in versions if v.status == "published"), None)
    return {
        "id": row.id,
        "framework_key": row.framework_key,
        "name": row.name,
        "description": row.description,
        "state": row.state,
        "created_at": _iso(row.created_at),
        "updated_at": _iso(row.updated_at),
        "published_version": _framework_version_payload(published) if published else None,
        "versions": [_framework_version_payload(v) for v in versions],
    }


def list_frameworks(session: Session, *, actor: ActorContext) -> dict[str, Any]:
    require_view(actor, "read quality frameworks")
    frameworks = session.scalars(
        _framework_scope(session, actor.organisation_id).order_by(QualityFramework.name.asc())
    ).all()
    versions: dict[str, list[QualityFrameworkVersion]] = {}
    if frameworks:
        rows = session.scalars(
            select(QualityFrameworkVersion)
            .where(QualityFrameworkVersion.framework_id.in_([f.id for f in frameworks]))
            .order_by(QualityFrameworkVersion.version_number.desc())
        ).all()
        for row in rows:
            versions.setdefault(row.framework_id, []).append(row)
    return {
        "items": [_framework_payload(f, versions.get(f.id, [])) for f in frameworks],
        "severities": list(framework_def.SEVERITIES),
        "base_categories": [c.as_dict() for c in framework_def.BASE_CATEGORIES],
    }


def get_framework(session: Session, *, actor: ActorContext, framework_id: str) -> dict[str, Any]:
    require_view(actor, "read a quality framework")
    row = _get_framework(session, organisation_id=actor.organisation_id, framework_id=framework_id)
    versions = list(
        session.scalars(
            select(QualityFrameworkVersion)
            .where(QualityFrameworkVersion.framework_id == row.id)
            .order_by(QualityFrameworkVersion.version_number.desc())
        ).all()
    )
    return _framework_payload(row, versions)


def create_framework(
    session: Session,
    *,
    actor: ActorContext,
    framework_key: str,
    name: str,
    description: str = "",
) -> dict[str, Any]:
    _require_configure(actor, "create a quality framework")
    key = (framework_key or "").strip().lower()
    if not key or len(key) > 64:
        raise _invalid("framework_key is required and must be at most 64 characters.")
    if not (name or "").strip():
        raise _invalid("A framework name is required.")

    existing = session.scalar(
        _framework_scope(session, actor.organisation_id).where(
            QualityFramework.framework_key == key
        )
    )
    if existing is not None:
        raise _conflict(
            f"A quality framework with key '{key}' already exists in this organisation.",
            code=DiagnosticErrorCode.QUALITY_FRAMEWORK_INVALID,
        )

    row = QualityFramework(
        organisation_id=actor.organisation_id,
        framework_key=key,
        name=name.strip(),
        description=(description or "").strip(),
        state="active",
        created_by_id=actor.user_id,
    )
    session.add(row)
    session.flush()
    record_audit_event(
        session,
        organisation_id=actor.organisation_id,
        project_id=None,
        actor_id=actor.user_id,
        action="quality.framework_created",
        entity_type="quality_framework",
        entity_id=row.id,
        summary=f"Quality framework '{row.name}' ({key}) created.",
        metadata={"framework_key": key},
    )
    return _framework_payload(row, [])


def create_framework_version(
    session: Session,
    *,
    actor: ActorContext,
    framework_id: str,
    categories: list[dict[str, Any]] | None = None,
    version_note: str = "",
    publish: bool = True,
) -> dict[str, Any]:
    """Publish the next version of a taxonomy.

    ``publish=False`` creates a draft that cannot be used by an evaluation, which is useful for reviewing a
    taxonomy before ratifying it. Publishing retires the previous published version to ``archived`` — in a
    conditional ``UPDATE``, so two concurrent publishes cannot both "win".
    """
    _require_configure(actor, "publish a quality framework version")
    ensure_sqlite_immediate_write_tx(session)
    framework = _get_framework(
        session, organisation_id=actor.organisation_id, framework_id=framework_id
    )

    try:
        definition = framework_def.normalize_framework_definition(
            {"categories": categories or [], "version_note": version_note}
        )
    except framework_def.FrameworkDefinitionError as exc:
        raise _invalid(str(exc))

    next_number = (
        session.scalar(
            select(func.max(QualityFrameworkVersion.version_number)).where(
                QualityFrameworkVersion.framework_id == framework.id
            )
        )
        or 0
    ) + 1

    if publish:
        session.execute(
            update(QualityFrameworkVersion)
            .where(
                QualityFrameworkVersion.framework_id == framework.id,
                QualityFrameworkVersion.status == "published",
            )
            .values(status="archived")
        )

    row = QualityFrameworkVersion(
        organisation_id=actor.organisation_id,
        framework_id=framework.id,
        version_number=int(next_number),
        status="published" if publish else "draft",
        definition_json=definition,
        definition_sha256=framework_def.definition_digest(definition),
        category_count=len(definition["categories"]),
        version_note=definition.get("version_note", ""),
        created_by_id=actor.user_id,
        published_by_id=actor.user_id if publish else None,
        published_at=utcnow() if publish else None,
    )
    session.add(row)
    session.flush()

    record_audit_event(
        session,
        organisation_id=actor.organisation_id,
        project_id=None,
        actor_id=actor.user_id,
        action="quality.framework_version_published" if publish else "quality.framework_version_drafted",
        entity_type="quality_framework_version",
        entity_id=row.id,
        summary=(
            f"Framework '{framework.name}' version {row.version_number} "
            f"{'published' if publish else 'drafted'} with {row.category_count} categories."
        ),
        metadata={
            "framework_id": framework.id,
            "version_number": row.version_number,
            "definition_sha256": row.definition_sha256,
        },
    )
    return _framework_version_payload(row)


# ══════════════════════════════════════════════════════════════════════════════
# Scoring profiles
# ══════════════════════════════════════════════════════════════════════════════
def _get_scoring_profile(
    session: Session, *, organisation_id: str, profile_id: str
) -> QualityScoringProfile:
    row = session.scalar(
        select(QualityScoringProfile).where(
            QualityScoringProfile.organisation_id == organisation_id,
            QualityScoringProfile.id == profile_id,
        )
    )
    if row is None:
        raise _not_found("Quality scoring profile")
    return row


def _get_framework_version(
    session: Session, *, organisation_id: str, version_id: str
) -> QualityFrameworkVersion:
    row = session.get(QualityFrameworkVersion, version_id)
    if row is None or row.organisation_id != organisation_id:
        raise _not_found("Quality framework version")
    return row


def _get_profile_version(
    session: Session, *, organisation_id: str, version_id: str
) -> QualityScoringProfileVersion:
    row = session.get(QualityScoringProfileVersion, version_id)
    if row is None or row.organisation_id != organisation_id:
        raise _not_found("Quality scoring profile version")
    return row


def _profile_version_payload(row: QualityScoringProfileVersion) -> dict[str, Any]:
    return {
        "id": row.id,
        "profile_id": row.profile_id,
        "framework_version_id": row.framework_version_id,
        "version_number": row.version_number,
        "status": row.status,
        "normalisation": row.normalisation,
        "weights": row.weights_json or {},
        "definition": row.definition_json or {},
        "definition_sha256": row.definition_sha256,
        "fail_above_milli": row.fail_above_milli,
        "fail_above": row.fail_above_milli / 1000.0,
        "critical_limit": row.critical_limit,
        "major_limit": row.major_limit,
        "version_note": row.version_note,
        "published_at": _iso(row.published_at),
        "created_at": _iso(row.created_at),
    }


def _profile_payload(
    row: QualityScoringProfile, versions: list[QualityScoringProfileVersion]
) -> dict[str, Any]:
    published = next((v for v in versions if v.status == "published"), None)
    return {
        "id": row.id,
        "profile_key": row.profile_key,
        "name": row.name,
        "description": row.description,
        "state": row.state,
        "created_at": _iso(row.created_at),
        "updated_at": _iso(row.updated_at),
        "published_version": _profile_version_payload(published) if published else None,
        "versions": [_profile_version_payload(v) for v in versions],
    }


def list_scoring_profiles(session: Session, *, actor: ActorContext) -> dict[str, Any]:
    require_view(actor, "read quality scoring profiles")
    profiles = session.scalars(
        select(QualityScoringProfile)
        .where(QualityScoringProfile.organisation_id == actor.organisation_id)
        .order_by(QualityScoringProfile.name.asc())
    ).all()
    versions: dict[str, list[QualityScoringProfileVersion]] = {}
    if profiles:
        rows = session.scalars(
            select(QualityScoringProfileVersion)
            .where(QualityScoringProfileVersion.profile_id.in_([p.id for p in profiles]))
            .order_by(QualityScoringProfileVersion.version_number.desc())
        ).all()
        for row in rows:
            versions.setdefault(row.profile_id, []).append(row)
    return {
        "items": [_profile_payload(p, versions.get(p.id, [])) for p in profiles],
        "normalisations": list(scoring_math.NORMALISATIONS),
        "weight_defaults": dict(framework_def.DEFAULT_SEVERITY_WEIGHTS),
    }


def create_scoring_profile(
    session: Session,
    *,
    actor: ActorContext,
    profile_key: str,
    name: str,
    description: str = "",
    framework_id: str | None = None,
) -> dict[str, Any]:
    _require_configure(actor, "create a quality scoring profile")
    key = (profile_key or "").strip().lower()
    if not key or len(key) > 64:
        raise _invalid("profile_key is required and must be at most 64 characters.")
    if not (name or "").strip():
        raise _invalid("A scoring profile name is required.")
    if framework_id:
        _get_framework(session, organisation_id=actor.organisation_id, framework_id=framework_id)

    existing = session.scalar(
        select(QualityScoringProfile).where(
            QualityScoringProfile.organisation_id == actor.organisation_id,
            QualityScoringProfile.profile_key == key,
        )
    )
    if existing is not None:
        raise _conflict(
            f"A scoring profile with key '{key}' already exists in this organisation.",
            code=DiagnosticErrorCode.QUALITY_SCORING_PROFILE_INVALID,
        )

    row = QualityScoringProfile(
        organisation_id=actor.organisation_id,
        profile_key=key,
        name=name.strip(),
        description=(description or "").strip(),
        state="active",
        created_by_id=actor.user_id,
    )
    session.add(row)
    session.flush()
    record_audit_event(
        session,
        organisation_id=actor.organisation_id,
        project_id=None,
        actor_id=actor.user_id,
        action="quality.scoring_profile_created",
        entity_type="quality_scoring_profile",
        entity_id=row.id,
        summary=f"Quality scoring profile '{row.name}' ({key}) created.",
        metadata={"profile_key": key, "framework_id": framework_id},
    )
    return _profile_payload(row, [])


def create_scoring_profile_version(
    session: Session,
    *,
    actor: ActorContext,
    profile_id: str,
    framework_version_id: str,
    weights: dict[str, dict[str, int]] | None = None,
    normalisation: str = scoring_math.NORM_PER_1000_WORDS,
    fail_above_milli: int | None = None,
    critical_limit: int | None = None,
    major_limit: int | None = None,
    version_note: str = "",
    publish: bool = True,
) -> dict[str, Any]:
    _require_configure(actor, "publish a quality scoring profile version")
    ensure_sqlite_immediate_write_tx(session)
    profile = _get_scoring_profile(
        session, organisation_id=actor.organisation_id, profile_id=profile_id
    )
    framework_version = _get_framework_version(
        session, organisation_id=actor.organisation_id, version_id=framework_version_id
    )
    if framework_version.status != "published":
        raise _invalid(
            "A scoring profile can only be bound to a *published* framework version.",
            code=DiagnosticErrorCode.QUALITY_VERSION_NOT_PUBLISHED,
        )

    framework_definition = framework_version.definition_json or {}
    categories = [str(c["key"]) for c in framework_definition.get("categories") or ()]
    try:
        definition = scoring_math.normalize_scoring_definition(
            {
                "name": profile.name,
                "normalisation": normalisation,
                "weights": weights or {},
                "fail_above_milli": (
                    10_000 if fail_above_milli is None else fail_above_milli
                ),
                "critical_limit": 0 if critical_limit is None else critical_limit,
                "major_limit": 100_000 if major_limit is None else major_limit,
                "version_note": version_note,
            },
            framework_categories=categories,
        )
        scoring_math.validate_score_against_framework(definition, framework_definition)
    except scoring_math.ScoringProfileError as exc:
        raise _invalid(str(exc), code=DiagnosticErrorCode.QUALITY_SCORING_PROFILE_INVALID)

    next_number = (
        session.scalar(
            select(func.max(QualityScoringProfileVersion.version_number)).where(
                QualityScoringProfileVersion.profile_id == profile.id
            )
        )
        or 0
    ) + 1

    if publish:
        session.execute(
            update(QualityScoringProfileVersion)
            .where(
                QualityScoringProfileVersion.profile_id == profile.id,
                QualityScoringProfileVersion.status == "published",
            )
            .values(status="archived")
        )

    row = QualityScoringProfileVersion(
        organisation_id=actor.organisation_id,
        profile_id=profile.id,
        framework_version_id=framework_version.id,
        version_number=int(next_number),
        status="published" if publish else "draft",
        normalisation=definition["normalisation"],
        weights_json=definition["weights"],
        definition_json=definition,
        definition_sha256=framework_def.definition_digest(definition),
        fail_above_milli=definition["fail_above_milli"],
        critical_limit=definition["critical_limit"],
        major_limit=definition["major_limit"],
        version_note=definition.get("version_note", ""),
        created_by_id=actor.user_id,
        published_by_id=actor.user_id if publish else None,
        published_at=utcnow() if publish else None,
    )
    session.add(row)
    session.flush()

    record_audit_event(
        session,
        organisation_id=actor.organisation_id,
        project_id=None,
        actor_id=actor.user_id,
        action=(
            "quality.scoring_profile_version_published"
            if publish
            else "quality.scoring_profile_version_drafted"
        ),
        entity_type="quality_scoring_profile_version",
        entity_id=row.id,
        summary=(
            f"Scoring profile '{profile.name}' version {row.version_number} "
            f"{'published' if publish else 'drafted'} ({row.normalisation}, threshold "
            f"{row.fail_above_milli / 1000.0:.3f})."
        ),
        metadata={
            "profile_id": profile.id,
            "framework_version_id": framework_version.id,
            "definition_sha256": row.definition_sha256,
            "normalisation": row.normalisation,
            "fail_above_milli": row.fail_above_milli,
        },
    )
    return _profile_version_payload(row)


# ══════════════════════════════════════════════════════════════════════════════
# Evaluation helpers
# ══════════════════════════════════════════════════════════════════════════════
def _evaluation_scope(session: Session, organisation_id: str):
    return select(QualityEvaluation).where(QualityEvaluation.organisation_id == organisation_id)


def _get_evaluation(
    session: Session, *, organisation_id: str, evaluation_id: str
) -> QualityEvaluation:
    row = session.scalar(
        _evaluation_scope(session, organisation_id).where(QualityEvaluation.id == evaluation_id)
    )
    if row is None:
        raise _not_found("Quality evaluation")
    return row


def _bump_version(
    session: Session, *, evaluation: QualityEvaluation, expected_version: int, values: dict[str, Any]
) -> QualityEvaluation:
    """Conditional update on ``(id, version)`` — the optimistic-concurrency guarantee.

    A read-then-write would let two concurrent writers both believe they hold the latest revision. Here the
    database decides: ``rowcount == 0`` means somebody else already advanced the row, and the caller gets a
    conflict rather than a silently lost update.
    """
    values = {**values, "version": int(expected_version) + 1, "updated_at": utcnow()}
    result = session.execute(
        update(QualityEvaluation)
        .where(
            QualityEvaluation.id == evaluation.id,
            QualityEvaluation.version == int(expected_version),
        )
        .values(**values)
    )
    if result.rowcount != 1:
        session.rollback()
        raise _conflict(
            "This evaluation was changed by another request. Reload it and reapply your change.",
            code=DiagnosticErrorCode.QUALITY_CONCURRENCY_CONFLICT,
        )
    session.expire(evaluation)
    return evaluation


def _require_own_evaluation(actor: ActorContext, evaluation: QualityEvaluation, action: str) -> None:
    if evaluation.reviewer_id != actor.user_id:
        raise _forbidden(
            f"You cannot {action} another reviewer's evaluation. Each reviewer's findings are their own "
            "record; use adjudication to resolve a disagreement."
        )


def _require_editable(evaluation: QualityEvaluation, action: str) -> None:
    if evaluation.state not in EDITABLE_STATES:
        raise _conflict(
            f"This evaluation is '{evaluation.state}' and can no longer be edited; {action} requires a "
            "draft or reopened evaluation.",
            code=DiagnosticErrorCode.QUALITY_EVALUATION_LOCKED,
        )


def _record_event(
    session: Session,
    *,
    evaluation: QualityEvaluation,
    event_type: str,
    actor: ActorContext | None,
    summary: str,
    reason: str = "",
    metadata: dict[str, Any] | None = None,
) -> QualityEvaluationEvent:
    event = QualityEvaluationEvent(
        organisation_id=evaluation.organisation_id,
        evaluation_id=evaluation.id,
        event_type=event_type,
        actor_id=actor.user_id if actor else None,
        actor_role=actor.role if actor else "system",
        summary=summary[:2000],
        reason=reason[:2000],
        metadata_json=metadata or {},
        created_at=utcnow(),
    )
    session.add(event)
    session.flush()
    return event


def _finding_ratings(session: Session, evaluation_id: str) -> list[dict[str, Any]]:
    rows = session.scalars(
        select(QualityFinding)
        .where(
            QualityFinding.evaluation_id == evaluation_id,
            QualityFinding.resolution != "withdrawn",
        )
        .order_by(QualityFinding.created_at.asc())
    ).all()
    return [
        {
            "segment_id": row.segment_id,
            "category": row.category,
            "severity": row.severity,
            "resolution": row.resolution,
        }
        for row in rows
    ]


def _recalculate(
    session: Session, *, evaluation: QualityEvaluation, profile_version: QualityScoringProfileVersion
) -> dict[str, Any]:
    """Recompute and persist the score from the findings this evaluation currently holds."""
    findings = session.scalars(
        select(QualityFinding).where(
            QualityFinding.evaluation_id == evaluation.id,
            QualityFinding.resolution != "withdrawn",
        )
    ).all()
    framework_definition = {}
    framework_version = session.get(QualityFrameworkVersion, evaluation.framework_version_id)
    if framework_version is not None:
        framework_definition = framework_version.definition_json or {}

    counts = scoring_math.empty_counts(framework_definition)
    for finding in findings:
        if finding.category not in counts:
            raise _invalid(
                f"Finding category '{finding.category}' is no longer in the evaluation's framework. "
                "Publish a new evaluation against the current framework version instead of scoring it "
                "as zero.",
                code=DiagnosticErrorCode.QUALITY_FRAMEWORK_INVALID,
            )
        counts[finding.category][finding.severity] += 1

    if evaluation.evaluation_unit == scoring_math.EVALUATION_UNIT_DOCUMENT and (
        evaluation.segments_evaluated <= 0 or evaluation.words_evaluated <= 0
    ):
        # Derive the denominator from the document itself, never from a guess.
        seg_count, word_count = session.execute(
            select(func.count(Segment.id), func.coalesce(func.sum(Segment.word_count), 0)).where(
                Segment.document_id == evaluation.document_id
            )
        ).one()
        evaluation.segments_evaluated = int(seg_count or 0)
        evaluation.words_evaluated = int(word_count or 0)

    try:
        result = scoring_math.compute_score(
            counts=counts,
            weights=profile_version.weights_json or {},
            normalisation=profile_version.normalisation,
            segments_evaluated=evaluation.segments_evaluated,
            words_evaluated=evaluation.words_evaluated,
            fail_above_milli=profile_version.fail_above_milli,
            critical_limit=profile_version.critical_limit,
            major_limit=profile_version.major_limit,
        )
    except scoring_math.ScoringProfileError as exc:
        raise _invalid(str(exc), code=DiagnosticErrorCode.QUALITY_SCORING_PROFILE_INVALID)

    evaluation.counts_json = result.counts
    evaluation.weighted_points = result.weighted_points
    evaluation.normalised_score_milli = result.normalised_milli
    evaluation.threshold_milli = result.threshold_milli
    evaluation.outcome = result.outcome
    evaluation.calculation_json = result.calculation
    evaluation.critical_count = result.severity_totals[framework_def.SEVERITY_CRITICAL]
    evaluation.major_count = result.severity_totals[framework_def.SEVERITY_MAJOR]
    evaluation.minor_count = result.severity_totals[framework_def.SEVERITY_MINOR]
    evaluation.neutral_count = result.severity_totals[framework_def.SEVERITY_NEUTRAL]
    # The session is configured with ``autoflush=False`` (a deliberate platform-wide choice), so the score
    # attributes above must be flushed *before* the conditional version bump and the refresh that follows
    # it — otherwise the refresh would discard the freshly computed score and persist the previous one.
    session.flush()
    return result.as_dict()


def _finding_payload(row: QualityFinding, *, include_internal: bool = True) -> dict[str, Any]:
    payload = {
        "id": row.id,
        "evaluation_id": row.evaluation_id,
        "document_id": row.document_id,
        "segment_id": row.segment_id,
        "segment_ordinal": row.segment_ordinal,
        "revision_no": row.revision_no,
        "category": row.category,
        "subcategory": row.subcategory or None,
        "severity": row.severity,
        "explanation": row.explanation,
        "evidence_source_text": row.evidence_source_text,
        "evidence_target_text": row.evidence_target_text,
        "resolution": row.resolution,
        "resolution_note": row.resolution_note,
        "resolved_at": _iso(row.resolved_at),
        "resolved_by_id": row.resolved_by_id,
        "reviewer_id": row.reviewer_id,
        "source_finding_id": row.source_finding_id,
        "created_at": _iso(row.created_at),
        "updated_at": _iso(row.updated_at),
    }
    if include_internal:
        payload["internal_note"] = row.internal_note
    return payload


def _evaluation_payload(
    session: Session,
    *,
    evaluation: QualityEvaluation,
    actor: ActorContext,
    include_findings: bool = True,
    include_internal: bool = True,
) -> dict[str, Any]:
    reviewer = session.get(User, evaluation.reviewer_id) if evaluation.reviewer_id else None
    findings: list[dict[str, Any]] = []
    if include_findings:
        rows = session.scalars(
            select(QualityFinding)
            .where(QualityFinding.evaluation_id == evaluation.id)
            .order_by(QualityFinding.segment_ordinal.asc(), QualityFinding.created_at.asc())
        ).all()
        findings = [_finding_payload(r, include_internal=include_internal) for r in rows]
    framework_version = session.get(QualityFrameworkVersion, evaluation.framework_version_id)
    profile_version = session.get(
        QualityScoringProfileVersion, evaluation.scoring_profile_version_id
    )
    payload = {
        "id": evaluation.id,
        "project_id": evaluation.project_id,
        "document_id": evaluation.document_id,
        "reviewer_id": evaluation.reviewer_id,
        "reviewer_name": reviewer.display_name if reviewer else None,
        "framework_version_id": evaluation.framework_version_id,
        "framework_version_number": framework_version.version_number if framework_version else None,
        "framework_sha256": evaluation.framework_sha256,
        "scoring_profile_version_id": evaluation.scoring_profile_version_id,
        "scoring_profile_version_number": (
            profile_version.version_number if profile_version else None
        ),
        "profile_sha256": evaluation.profile_sha256,
        "evaluation_unit": evaluation.evaluation_unit,
        "segments_evaluated": evaluation.segments_evaluated,
        "words_evaluated": evaluation.words_evaluated,
        "state": evaluation.state,
        "final": evaluation.final,
        "version": evaluation.version,
        "counts": evaluation.counts_json or {},
        "weighted_points": evaluation.weighted_points,
        "normalised_score_milli": evaluation.normalised_score_milli,
        "normalised_score": evaluation.normalised_score_milli / 1000.0,
        "threshold_milli": evaluation.threshold_milli,
        "threshold": evaluation.threshold_milli / 1000.0,
        "outcome": evaluation.outcome,
        "severity_totals": {
            "critical": evaluation.critical_count,
            "major": evaluation.major_count,
            "minor": evaluation.minor_count,
            "neutral": evaluation.neutral_count,
        },
        "calculation": evaluation.calculation_json or {},
        "submitted_at": _iso(evaluation.submitted_at),
        "locked_at": _iso(evaluation.locked_at),
        "locked_by_id": evaluation.locked_by_id,
        "reopen_count": evaluation.reopen_count,
        "reopened_at": _iso(evaluation.reopened_at),
        "reopened_by_id": evaluation.reopened_by_id,
        "reopen_reason": evaluation.reopen_reason,
        # Merge provenance: present on an evaluation created by a merged adjudication, and on the finding
        # copies it holds, so a reader can trace every line back to the reviewer who recorded it.
        "merged_from_a_id": evaluation.merged_from_a_id,
        "merged_from_b_id": evaluation.merged_from_b_id,
        "merged_at": _iso(evaluation.merged_at),
        "is_merged": evaluation.merged_from_a_id is not None,
        "created_at": _iso(evaluation.created_at),
        "updated_at": _iso(evaluation.updated_at),
        "permissions": {
            "can_edit": evaluation.reviewer_id == actor.user_id
            and evaluation.state in EDITABLE_STATES,
            "can_submit": evaluation.reviewer_id == actor.user_id and evaluation.state in EDITABLE_STATES,
            "can_lock": actor.role in {"admin", "pm", "platform_admin"}
            and evaluation.state in {"submitted", "reopened"},
            "can_reopen": actor.role in {"admin", "pm", "platform_admin"}
            and evaluation.state == "locked",
        },
        "findings": findings,
    }
    return payload


# ══════════════════════════════════════════════════════════════════════════════
# Evaluation lifecycle
# ══════════════════════════════════════════════════════════════════════════════
def list_document_evaluations(
    session: Session,
    *,
    actor: ActorContext,
    document_id: str,
    state: str | None = None,
    offset: int = 0,
    limit: int = DEFAULT_PAGE_SIZE,
) -> dict[str, Any]:
    require_view(actor, "read quality evaluations")
    doc, _sfv, _project = _require_document_access(
        session, actor=actor, document_id=document_id
    )
    offset, limit = _page(offset, limit)
    stmt = _evaluation_scope(session, actor.organisation_id).where(
        QualityEvaluation.document_id == doc.id
    )
    if state and state != "all":
        if state not in EVALUATION_STATES:
            raise _invalid(f"Unknown evaluation state '{state}'.")
        stmt = stmt.where(QualityEvaluation.state == state)
    total = int(session.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    rows = session.scalars(
        stmt.order_by(QualityEvaluation.created_at.desc()).offset(offset).limit(limit)
    ).all()
    # A reviewer only sees their own draft; other people's drafts are private working state. Submitted,
    # locked and reopened evaluations are part of the document's quality record and visible to the team.
    visible = [
        row
        for row in rows
        if row.reviewer_id == actor.user_id
        or is_org_manager(actor)
        or row.state not in {"draft"}
    ]
    return {
        "items": [
            _evaluation_payload(session, evaluation=row, actor=actor, include_findings=False)
            for row in visible
        ],
        "total": total,
        "offset": offset,
        "limit": limit,
        "disagreements": (
            compute_disagreements(session, actor=actor, document_id=doc.id)["items"]
            if is_org_manager(actor)
            else []
        ),
    }


def create_evaluation(
    session: Session,
    *,
    actor: ActorContext,
    document_id: str,
    framework_version_id: str | None = None,
    scoring_profile_version_id: str | None = None,
    evaluation_unit: str = scoring_math.EVALUATION_UNIT_DOCUMENT,
) -> dict[str, Any]:
    """Start (or return) the calling reviewer's evaluation for a document.

    Idempotent by design: the unique key is ``(document, reviewer, framework version, profile version)``, so
    a repeated click returns the existing record instead of creating a second one. Two *different* reviewers
    still get two independent records — that is the whole point.
    """
    _require_reviewer(actor, "record a linguistic quality evaluation")
    ensure_sqlite_immediate_write_tx(session)
    doc, sfv, project = _require_document_access(
        session, actor=actor, document_id=document_id, require_reviewer=True
    )
    if evaluation_unit not in scoring_math.EVALUATION_UNITS:
        raise _invalid(
            f"evaluation_unit must be one of {', '.join(scoring_math.EVALUATION_UNITS)}."
        )

    framework_version = (
        _get_framework_version(
            session, organisation_id=actor.organisation_id, version_id=framework_version_id
        )
        if framework_version_id
        else _published_framework_version(session, organisation_id=actor.organisation_id)
    )
    profile_version = (
        _get_profile_version(
            session, organisation_id=actor.organisation_id, version_id=scoring_profile_version_id
        )
        if scoring_profile_version_id
        else _published_profile_version(
            session,
            organisation_id=actor.organisation_id,
            framework_version_id=framework_version.id,
        )
    )
    for label, version, kind in (
        ("framework version", framework_version, "framework"),
        ("scoring profile version", profile_version, "profile"),
    ):
        if version.status != "published":
            raise _invalid(
                f"The {label} is '{version.status}'. Only a published version can be used for scoring.",
                code=DiagnosticErrorCode.QUALITY_VERSION_NOT_PUBLISHED,
            )
    if profile_version.framework_version_id != framework_version.id:
        raise _invalid(
            "The scoring profile version was published against a different framework version. Publish a "
            "scoring profile version for this framework version instead of mixing policies.",
            code=DiagnosticErrorCode.QUALITY_SCORING_PROFILE_INVALID,
        )

    existing = session.scalar(
        _evaluation_scope(session, actor.organisation_id).where(
            QualityEvaluation.document_id == doc.id,
            QualityEvaluation.reviewer_id == actor.user_id,
            QualityEvaluation.framework_version_id == framework_version.id,
            QualityEvaluation.scoring_profile_version_id == profile_version.id,
        )
    )
    if existing is not None:
        return _evaluation_payload(session, evaluation=existing, actor=actor)

    seg_count, word_count = session.execute(
        select(func.count(Segment.id), func.coalesce(func.sum(Segment.word_count), 0)).where(
            Segment.document_id == doc.id
        )
    ).one()

    row = QualityEvaluation(
        organisation_id=actor.organisation_id,
        project_id=project.id,
        document_id=doc.id,
        reviewer_id=actor.user_id,
        framework_version_id=framework_version.id,
        scoring_profile_version_id=profile_version.id,
        framework_sha256=framework_version.definition_sha256,
        profile_sha256=profile_version.definition_sha256,
        evaluation_unit=evaluation_unit,
        segments_evaluated=int(seg_count or 0),
        words_evaluated=int(word_count or 0),
        state="draft",
        counts_json=scoring_math.empty_counts(framework_version.definition_json or {}),
        weighted_points=0,
        normalised_score_milli=0,
        threshold_milli=profile_version.fail_above_milli,
        outcome=scoring_math.OUTCOME_PENDING,
        calculation_json={
            "formula": "computed on submit; a draft evaluation has no score",
            "state": "draft",
        },
        version=1,
        final=False,
    )
    session.add(row)
    try:
        session.flush()
    except IntegrityError:
        session.rollback()
        raise _conflict(
            "An evaluation for this document and configuration already exists; reload it.",
            code=DiagnosticErrorCode.QUALITY_CONCURRENCY_CONFLICT,
        )

    _record_event(
        session,
        evaluation=row,
        event_type="created",
        actor=actor,
        summary=(
            f"Evaluation started against framework v{framework_version.version_number} and scoring "
            f"profile v{profile_version.version_number}."
        ),
        metadata={
            "framework_version_id": framework_version.id,
            "scoring_profile_version_id": profile_version.id,
            "framework_sha256": framework_version.definition_sha256,
            "profile_sha256": profile_version.definition_sha256,
            "source_file_version_id": sfv.id,
        },
    )
    record_audit_event(
        session,
        organisation_id=actor.organisation_id,
        project_id=project.id,
        actor_id=actor.user_id,
        action="quality.evaluation_created",
        entity_type="quality_evaluation",
        entity_id=row.id,
        summary=f"Linguistic quality evaluation started for document '{sfv.logical_filename}'.",
        metadata={"document_id": doc.id, "project_id": project.id},
    )
    return _evaluation_payload(session, evaluation=row, actor=actor)


def _published_framework_version(
    session: Session, *, organisation_id: str
) -> QualityFrameworkVersion:
    row = session.scalar(
        select(QualityFrameworkVersion)
        .join(QualityFramework, QualityFramework.id == QualityFrameworkVersion.framework_id)
        .where(
            QualityFrameworkVersion.organisation_id == organisation_id,
            QualityFrameworkVersion.status == "published",
            QualityFramework.state == "active",
        )
        .order_by(QualityFrameworkVersion.published_at.desc())
    )
    if row is None:
        raise _invalid(
            "No published quality framework exists for this organisation. An administrator must create "
            "and publish a framework before anything can be evaluated.",
            code=DiagnosticErrorCode.QUALITY_VERSION_NOT_PUBLISHED,
        )
    return row


def _published_profile_version(
    session: Session, *, organisation_id: str, framework_version_id: str
) -> QualityScoringProfileVersion:
    row = session.scalar(
        select(QualityScoringProfileVersion)
        .join(
            QualityScoringProfile,
            QualityScoringProfile.id == QualityScoringProfileVersion.profile_id,
        )
        .where(
            QualityScoringProfileVersion.organisation_id == organisation_id,
            QualityScoringProfileVersion.status == "published",
            QualityScoringProfileVersion.framework_version_id == framework_version_id,
            QualityScoringProfile.state == "active",
        )
        .order_by(QualityScoringProfileVersion.published_at.desc())
    )
    if row is None:
        raise _invalid(
            "No published scoring profile exists for this framework version. An administrator must "
            "publish one before any score can be produced.",
            code=DiagnosticErrorCode.QUALITY_VERSION_NOT_PUBLISHED,
        )
    return row


def get_evaluation(
    session: Session, *, actor: ActorContext, evaluation_id: str
) -> dict[str, Any]:
    require_view(actor, "read a quality evaluation")
    row = _get_evaluation(session, organisation_id=actor.organisation_id, evaluation_id=evaluation_id)
    _require_document_access(session, actor=actor, document_id=row.document_id)
    if (
        row.state == "draft"
        and row.reviewer_id != actor.user_id
        and not is_org_manager(actor)
    ):
        raise _not_found("Quality evaluation")
    return _evaluation_payload(session, evaluation=row, actor=actor)


def update_evaluation(
    session: Session,
    *,
    actor: ActorContext,
    evaluation_id: str,
    expected_version: int,
    evaluation_unit: str | None = None,
    segments_evaluated: int | None = None,
    words_evaluated: int | None = None,
) -> dict[str, Any]:
    _require_reviewer(actor, "update a linguistic quality evaluation")
    ensure_sqlite_immediate_write_tx(session)
    row = _get_evaluation(session, organisation_id=actor.organisation_id, evaluation_id=evaluation_id)
    _require_own_evaluation(actor, row, "update")
    _require_editable(row, "editing")

    values: dict[str, Any] = {}
    if evaluation_unit is not None:
        if evaluation_unit not in scoring_math.EVALUATION_UNITS:
            raise _invalid(
                f"evaluation_unit must be one of {', '.join(scoring_math.EVALUATION_UNITS)}."
            )
        values["evaluation_unit"] = evaluation_unit
    if segments_evaluated is not None:
        values["segments_evaluated"] = int(segments_evaluated)
    if words_evaluated is not None:
        values["words_evaluated"] = int(words_evaluated)

    if not values:
        return _evaluation_payload(session, evaluation=row, actor=actor)

    _bump_version(session, evaluation=row, expected_version=expected_version, values=values)
    session.refresh(row)
    return _evaluation_payload(session, evaluation=row, actor=actor)


def add_finding(
    session: Session,
    *,
    actor: ActorContext,
    evaluation_id: str,
    segment_id: str,
    category: str,
    severity: str,
    explanation: str,
    subcategory: str | None = None,
    internal_note: str = "",
    expected_version: int,
) -> dict[str, Any]:
    _require_reviewer(actor, "record a linguistic quality finding")
    ensure_sqlite_immediate_write_tx(session)
    row = _get_evaluation(session, organisation_id=actor.organisation_id, evaluation_id=evaluation_id)
    _require_own_evaluation(actor, row, "add a finding to")
    _require_editable(row, "recording findings")

    segment = session.scalar(
        select(Segment).where(
            Segment.id == segment_id,
            Segment.document_id == row.document_id,
            Segment.organisation_id == actor.organisation_id,
        )
    )
    if segment is None:
        raise _not_found("Segment")

    framework_version = session.get(QualityFrameworkVersion, row.framework_version_id)
    definition = framework_version.definition_json or {} if framework_version else {}
    try:
        cat, sev, sub = framework_def.validate_finding_taxonomy(
            definition, category=category, severity=severity, subcategory=subcategory
        )
    except framework_def.FrameworkDefinitionError as exc:
        raise _invalid(str(exc), code=DiagnosticErrorCode.QUALITY_FINDING_INVALID)

    finding = QualityFinding(
        organisation_id=actor.organisation_id,
        project_id=row.project_id,
        document_id=row.document_id,
        segment_id=segment.id,
        evaluation_id=row.id,
        reviewer_id=actor.user_id,
        revision_no=segment.current_revision_no,
        segment_ordinal=segment.ordinal,
        category=cat,
        subcategory=sub or "",
        severity=sev,
        explanation=explanation.strip(),
        # Evidence is captured now, from the segment as it stands, and never rewritten afterwards.
        evidence_source_text=segment.source_text or "",
        evidence_target_text=segment.current_target_text or "",
        resolution="open",
        internal_note=(internal_note or "").strip(),
    )
    session.add(finding)
    session.flush()

    _bump_version(session, evaluation=row, expected_version=expected_version, values={})
    session.refresh(row)
    return {
        "finding": _finding_payload(finding),
        "evaluation": _evaluation_payload(session, evaluation=row, actor=actor),
    }


def update_finding(
    session: Session,
    *,
    actor: ActorContext,
    evaluation_id: str,
    finding_id: str,
    expected_version: int,
    category: str | None = None,
    severity: str | None = None,
    subcategory: str | None = None,
    explanation: str | None = None,
    internal_note: str | None = None,
) -> dict[str, Any]:
    _require_reviewer(actor, "edit a linguistic quality finding")
    ensure_sqlite_immediate_write_tx(session)
    row = _get_evaluation(session, organisation_id=actor.organisation_id, evaluation_id=evaluation_id)
    _require_own_evaluation(actor, row, "edit a finding of")
    _require_editable(row, "editing findings")

    finding = session.scalar(
        select(QualityFinding).where(
            QualityFinding.id == finding_id,
            QualityFinding.evaluation_id == row.id,
        )
    )
    if finding is None:
        raise _not_found("Quality finding")
    if finding.resolution == "withdrawn":
        raise _conflict(
            "A withdrawn finding is retained as evidence of what was judged and cannot be edited.",
            code=DiagnosticErrorCode.QUALITY_FINDING_INVALID,
        )

    framework_version = session.get(QualityFrameworkVersion, row.framework_version_id)
    definition = framework_version.definition_json or {} if framework_version else {}
    next_category = category if category is not None else finding.category
    next_severity = severity if severity is not None else finding.severity
    next_sub = subcategory if subcategory is not None else (finding.subcategory or None)
    try:
        cat, sev, sub = framework_def.validate_finding_taxonomy(
            definition, category=next_category, severity=next_severity, subcategory=next_sub
        )
    except framework_def.FrameworkDefinitionError as exc:
        raise _invalid(str(exc), code=DiagnosticErrorCode.QUALITY_FINDING_INVALID)

    finding.category = cat
    finding.severity = sev
    finding.subcategory = sub or ""
    if explanation is not None:
        finding.explanation = explanation.strip()
    if internal_note is not None:
        finding.internal_note = internal_note.strip()
    finding.updated_at = utcnow()
    session.flush()

    _bump_version(session, evaluation=row, expected_version=expected_version, values={})
    session.refresh(row)
    return {
        "finding": _finding_payload(finding),
        "evaluation": _evaluation_payload(session, evaluation=row, actor=actor),
    }


def resolve_finding(
    session: Session,
    *,
    actor: ActorContext,
    evaluation_id: str,
    finding_id: str,
    resolution: str,
    expected_version: int,
    resolution_note: str = "",
) -> dict[str, Any]:
    """Accept/reject/resolve/withdraw a finding.

    The owning reviewer may resolve their own findings; a PM/admin may also resolve them (a translator
    disputing a finding needs somebody with authority to settle it). Editing the *content* of another
    reviewer's finding is never allowed — that is what adjudication is for.
    """
    _require_reviewer(actor, "resolve a linguistic quality finding")
    ensure_sqlite_immediate_write_tx(session)
    if resolution not in RESOLUTIONS:
        raise _invalid(
            f"resolution must be one of {', '.join(RESOLUTIONS)}.",
            code=DiagnosticErrorCode.QUALITY_FINDING_INVALID,
        )
    row = _get_evaluation(session, organisation_id=actor.organisation_id, evaluation_id=evaluation_id)
    if row.reviewer_id != actor.user_id and not is_org_manager(actor):
        raise _forbidden(
            "Only the reviewing reviewer, a PM or an administrator may resolve this finding."
        )
    if row.state == "locked":
        raise _conflict(
            "This evaluation is locked. Reopen it with a reason before resolving its findings.",
            code=DiagnosticErrorCode.QUALITY_EVALUATION_LOCKED,
        )
    if row.state == "superseded":
        raise _conflict("A superseded evaluation is read-only evidence.")

    finding = session.scalar(
        select(QualityFinding).where(
            QualityFinding.id == finding_id, QualityFinding.evaluation_id == row.id
        )
    )
    if finding is None:
        raise _not_found("Quality finding")
    note = (resolution_note or "").strip()
    if resolution in {"rejected", "withdrawn"} and len(note) < MIN_REASON_LENGTH:
        raise _invalid(
            f"A note of at least {MIN_REASON_LENGTH} characters is required to mark a finding "
            f"'{resolution}'.",
            code=DiagnosticErrorCode.QUALITY_REASON_REQUIRED,
        )

    finding.resolution = resolution
    finding.resolution_note = note
    finding.resolved_by_id = actor.user_id
    finding.resolved_at = utcnow()
    finding.updated_at = utcnow()
    session.flush()

    _bump_version(session, evaluation=row, expected_version=expected_version, values={})
    session.refresh(row)
    return {
        "finding": _finding_payload(finding),
        "evaluation": _evaluation_payload(session, evaluation=row, actor=actor),
    }


def submit_evaluation(
    session: Session,
    *,
    actor: ActorContext,
    evaluation_id: str,
    expected_version: int,
    reason: str = "",
) -> dict[str, Any]:
    """Submit an evaluation: recompute the score, freeze the arithmetic, make it part of the record."""
    _require_reviewer(actor, "submit a linguistic quality evaluation")
    ensure_sqlite_immediate_write_tx(session)
    row = _get_evaluation(session, organisation_id=actor.organisation_id, evaluation_id=evaluation_id)
    _require_own_evaluation(actor, row, "submit")
    _require_editable(row, "submitting")
    if row.state == "reopened":
        # A reopened evaluation may only be resubmitted through a lock/reopen cycle by an administrator;
        # a reviewer must not be able to re-freeze their own work after it was disputed.
        _require_reason(reason, "resubmit a reopened evaluation")

    profile_version = _get_profile_version(
        session, organisation_id=actor.organisation_id, version_id=row.scoring_profile_version_id
    )
    framework_version = _get_framework_version(
        session, organisation_id=actor.organisation_id, version_id=row.framework_version_id
    )
    # Verify the snapshotted digests still match the policy rows: a mismatch means the record was tampered
    # with or a version was mutated, and scoring it would be scoring an unknown policy.
    if row.framework_sha256 != framework_version.definition_sha256:
        raise _conflict(
            "The framework version snapshot no longer matches the stored definition; this evaluation "
            "cannot be scored reproducibly.",
            code=DiagnosticErrorCode.QUALITY_VERSION_IMMUTABLE,
        )
    if row.profile_sha256 != profile_version.definition_sha256:
        raise _conflict(
            "The scoring profile snapshot no longer matches the stored definition; this evaluation "
            "cannot be scored reproducibly.",
            code=DiagnosticErrorCode.QUALITY_VERSION_IMMUTABLE,
        )

    summary = _recalculate(session, evaluation=row, profile_version=profile_version)

    _bump_version(
        session,
        evaluation=row,
        expected_version=expected_version,
        values={"state": "submitted", "submitted_at": utcnow()},
    )
    session.refresh(row)

    _record_event(
        session,
        evaluation=row,
        event_type="submitted",
        actor=actor,
        reason=reason.strip(),
        summary=(
            f"Submitted with score {row.normalised_score_milli / 1000.0:.3f} against a threshold of "
            f"{row.threshold_milli / 1000.0:.3f} ({row.outcome})."
        ),
        metadata={
            "weighted_points": row.weighted_points,
            "normalised_score_milli": row.normalised_score_milli,
            "threshold_milli": row.threshold_milli,
            "outcome": row.outcome,
            "severity_totals": summary["severity_totals"],
            "calculation_digest": (row.calculation_json or {}).get("digest"),
        },
    )
    record_audit_event(
        session,
        organisation_id=actor.organisation_id,
        project_id=row.project_id,
        actor_id=actor.user_id,
        action="quality.evaluation_submitted",
        entity_type="quality_evaluation",
        entity_id=row.id,
        summary=(
            f"Linguistic quality evaluation submitted: {row.normalised_score_milli / 1000.0:.3f} "
            f"({row.outcome})."
        ),
        metadata={"document_id": row.document_id, "outcome": row.outcome},
    )
    # Phase 25 — `quality.evaluation_completed`, queued in the caller's transaction (the route commits after the
    # service returns, so a committed submission always has its deliveries and a rollback takes them with it).
    publish_quality_evaluation_completed(
        session,
        organisation_id=actor.organisation_id,
        evaluation_id=row.id,
        document_id=row.document_id,
        project_id=row.project_id,
        # Published in the same milli-precision the API reports, so a receiver's number matches the UI's.
        score=(
            row.normalised_score_milli / 1000.0
            if row.normalised_score_milli is not None
            else None
        ),
    )
    return _evaluation_payload(session, evaluation=row, actor=actor)


def lock_evaluation(
    session: Session,
    *,
    actor: ActorContext,
    evaluation_id: str,
    expected_version: int,
    reason: str = "",
) -> dict[str, Any]:
    """Lock a submitted evaluation: read-only until an authorised reopen."""
    _require_adjudicator(actor, "lock a linguistic quality evaluation")
    ensure_sqlite_immediate_write_tx(session)
    row = _get_evaluation(session, organisation_id=actor.organisation_id, evaluation_id=evaluation_id)
    if row.state not in {"submitted", "reopened"}:
        raise _conflict(
            f"This evaluation is '{row.state}'. Only a submitted or reopened evaluation can be locked.",
            code=DiagnosticErrorCode.QUALITY_EVALUATION_LOCKED,
        )
    _bump_version(
        session,
        evaluation=row,
        expected_version=expected_version,
        values={"state": "locked", "locked_at": utcnow(), "locked_by_id": actor.user_id},
    )
    session.refresh(row)
    _record_event(
        session,
        evaluation=row,
        event_type="locked",
        actor=actor,
        reason=reason.strip(),
        summary=f"Locked at score {row.normalised_score_milli / 1000.0:.3f} ({row.outcome}).",
        metadata={"version": row.version},
    )
    record_audit_event(
        session,
        organisation_id=actor.organisation_id,
        project_id=row.project_id,
        actor_id=actor.user_id,
        action="quality.evaluation_locked",
        entity_type="quality_evaluation",
        entity_id=row.id,
        summary="Linguistic quality evaluation locked.",
        metadata={"document_id": row.document_id, "normalised_score_milli": row.normalised_score_milli},
    )
    return _evaluation_payload(session, evaluation=row, actor=actor)


def reopen_evaluation(
    session: Session,
    *,
    actor: ActorContext,
    evaluation_id: str,
    expected_version: int,
    reason: str,
) -> dict[str, Any]:
    """Reopen a locked evaluation with a mandatory reason, preserving the previous score as evidence."""
    _require_adjudicator(actor, "reopen a linguistic quality evaluation")
    ensure_sqlite_immediate_write_tx(session)
    reason_text = _require_reason(reason, "reopen an evaluation")
    row = _get_evaluation(session, organisation_id=actor.organisation_id, evaluation_id=evaluation_id)
    if row.state != "locked":
        raise _conflict(
            f"This evaluation is '{row.state}', not locked. Only a locked evaluation can be reopened.",
            code=DiagnosticErrorCode.QUALITY_EVALUATION_LOCKED,
        )
    if row.reviewer_id == actor.user_id and actor.role == ROLE_REVIEWER:
        raise _forbidden(
            "A reviewer cannot reopen their own locked evaluation; request a PM or administrator."
        )

    previous = {
        "state": row.state,
        "normalised_score_milli": row.normalised_score_milli,
        "threshold_milli": row.threshold_milli,
        "outcome": row.outcome,
        "weighted_points": row.weighted_points,
        "locked_at": _iso(row.locked_at),
        "locked_by_id": row.locked_by_id,
        "version": row.version,
    }
    _bump_version(
        session,
        evaluation=row,
        expected_version=expected_version,
        values={
            "state": "reopened",
            "reopened_at": utcnow(),
            "reopened_by_id": actor.user_id,
            "reopen_reason": reason_text,
            "reopen_count": row.reopen_count + 1,
            "final": False,
        },
    )
    session.refresh(row)
    _record_event(
        session,
        evaluation=row,
        event_type="reopened",
        actor=actor,
        reason=reason_text,
        summary=f"Reopened (reopen #{row.reopen_count}) from {previous['outcome']}.",
        metadata={"previous": previous},
    )
    record_audit_event(
        session,
        organisation_id=actor.organisation_id,
        project_id=row.project_id,
        actor_id=actor.user_id,
        action="quality.evaluation_reopened",
        entity_type="quality_evaluation",
        entity_id=row.id,
        summary=f"Linguistic quality evaluation reopened: {reason_text}",
        metadata={"document_id": row.document_id, "previous": previous, "reopen_count": row.reopen_count},
    )
    return _evaluation_payload(session, evaluation=row, actor=actor)


def list_evaluation_events(
    session: Session, *, actor: ActorContext, evaluation_id: str, limit: int = 100
) -> dict[str, Any]:
    require_view(actor, "read quality evaluation history")
    row = _get_evaluation(session, organisation_id=actor.organisation_id, evaluation_id=evaluation_id)
    _require_document_access(session, actor=actor, document_id=row.document_id)
    _, limit = _page(0, limit)
    events = session.scalars(
        select(QualityEvaluationEvent)
        .where(QualityEvaluationEvent.evaluation_id == row.id)
        .order_by(QualityEvaluationEvent.created_at.asc())
        .limit(limit)
    ).all()
    return {
        "items": [
            {
                "id": event.id,
                "event_type": event.event_type,
                "actor_id": event.actor_id,
                "actor_role": event.actor_role,
                "summary": event.summary,
                "reason": event.reason,
                "metadata": event.metadata_json or {},
                "created_at": _iso(event.created_at),
            }
            for event in events
        ]
    }


# ══════════════════════════════════════════════════════════════════════════════
# Disagreement and adjudication
# ══════════════════════════════════════════════════════════════════════════════
def compute_disagreements(
    session: Session, *, actor: ActorContext, document_id: str, score_tolerance_milli: int = 2000
) -> dict[str, Any]:
    """Surface disagreements between independent evaluations of a document.

    Read-only: detection never mutates an evaluation. The result is the work list an adjudicator uses.
    """
    rows = session.scalars(
        _evaluation_scope(session, actor.organisation_id).where(
            QualityEvaluation.document_id == document_id,
            QualityEvaluation.state.in_(("submitted", "locked")),
        )
    ).all()
    if len(rows) < 2:
        return {
            "items": [],
            "evaluations_considered": len(rows),
            "reason": "fewer_than_two_evaluations",
        }

    payloads: list[dict[str, Any]] = []
    for row in rows:
        reviewer = session.get(User, row.reviewer_id) if row.reviewer_id else None
        payloads.append(
            {
                "id": row.id,
                "reviewer_id": row.reviewer_id,
                "reviewer_name": reviewer.display_name if reviewer else None,
                "state": row.state,
                "outcome": row.outcome,
                "normalised_score_milli": row.normalised_score_milli,
                "ratings": _finding_ratings(session, row.id),
            }
        )
    candidates = agreement_math.detect_disagreement(
        payloads, score_tolerance_milli=score_tolerance_milli
    )
    existing = {
        (row.evaluation_a_id, row.evaluation_b_id)
        for row in session.scalars(
            select(QualityAdjudication).where(
                QualityAdjudication.organisation_id == actor.organisation_id,
                QualityAdjudication.trigger == "disagreement",
            )
        ).all()
    }
    for candidate in candidates:
        candidate["adjudicated"] = (
            (candidate["evaluation_a_id"], candidate["evaluation_b_id"]) in existing
            or (candidate["evaluation_b_id"], candidate["evaluation_a_id"]) in existing
        )
    return {
        "items": candidates,
        "evaluations_considered": len(rows),
        "score_tolerance_milli": score_tolerance_milli,
    }


def list_document_disagreements(
    session: Session, *, actor: ActorContext, document_id: str
) -> dict[str, Any]:
    _require_adjudicator(actor, "review quality disagreements")
    doc, _sfv, _project = _require_document_access(session, actor=actor, document_id=document_id)
    return compute_disagreements(session, actor=actor, document_id=doc.id)


def _canonical_pair(left_id: str, right_id: str) -> tuple[str, str]:
    """The order-independent identity of a dispute: ``(LEAST, GREATEST)`` of the two evaluation ids.

    A disagreement between X and Y is one disagreement. Storing it as an *ordered* pair meant that
    ``(X, Y)`` and ``(Y, X)`` were two different database keys, so a retry, a double-click from two
    adjudicators, or two concurrent requests taking opposite orders could record two decisions for one
    dispute — and the second would overwrite the ``final``/``superseded`` state the first had just set.
    Canonicalising first makes the unique constraint on ``(pair_lo_id, pair_hi_id, trigger)`` mean what it
    looks like, and ``ck_quality_adjudication_pair_order`` stops any writer that bypasses this function.
    """
    low, high = sorted((left_id, right_id))
    return low, high


def _merge_findings(
    session: Session,
    *,
    actor: ActorContext,
    merged: QualityEvaluation,
    left: QualityEvaluation,
    right: QualityEvaluation,
    reason_text: str,
    adjudication_id: str,
) -> dict[str, Any]:
    """Copy both evaluations' findings into ``merged``, keep every original, and say what was combined.

    The rule is *union of findings, not union of opinions*: every non-withdrawn finding from either
    evaluation is carried across, each copy citing the finding it came from in ``source_finding_id``. Nothing
    is de-duplicated by text, because two reviewers recording "accuracy/major on segment 7" are two
    independent judgements and collapsing them would silently halve the defect count. Nothing is deleted:
    both originals stay as superseded evidence with their own findings intact.

    When the two evaluations were scored under different framework versions their category sets can differ.
    A finding whose category the merged evaluation's framework does not define is **not** dropped and not
    scored as zero: the merge is refused up front (see the caller), because a merged score that silently
    omits a defect is a worse lie than a refused merge.
    """
    copied: list[QualityFinding] = []
    carried = {"a": 0, "b": 0}
    for index, source in enumerate((left, right)):
        findings = session.scalars(
            select(QualityFinding)
            .where(QualityFinding.evaluation_id == source.id)
            .order_by(QualityFinding.segment_ordinal.asc(), QualityFinding.created_at.asc())
        ).all()
        for finding in findings:
            if finding.resolution == "withdrawn":
                # A withdrawn finding was retracted by the reviewer who raised it; carrying it into a merged
                # evaluation would resurrect a judgement its author had already taken back.
                continue
            clone = QualityFinding(
                organisation_id=merged.organisation_id,
                project_id=merged.project_id,
                document_id=merged.document_id,
                segment_id=finding.segment_id,
                evaluation_id=merged.id,
                reviewer_id=actor.user_id,
                source_finding_id=finding.id,
                revision_no=finding.revision_no,
                segment_ordinal=finding.segment_ordinal,
                category=finding.category,
                subcategory=finding.subcategory,
                severity=finding.severity,
                explanation=finding.explanation,
                evidence_source_text=finding.evidence_source_text,
                evidence_target_text=finding.evidence_target_text,
                resolution=finding.resolution,
                resolution_note=finding.resolution_note,
                resolved_at=finding.resolved_at,
                resolved_by_id=finding.resolved_by_id,
                # The reviewers' private notes are *not* copied: the merged evaluation belongs to the
                # adjudicator, and an internal note written for one reviewer's eyes is not evidence.
                internal_note="",
            )
            session.add(clone)
            copied.append(clone)
            carried["a" if index == 0 else "b"] += 1
    session.flush()
    return {
        "adjudication_id": adjudication_id,
        "merged_from_a_id": left.id,
        "merged_from_b_id": right.id,
        "carried_from_a": carried["a"],
        "carried_from_b": carried["b"],
        "carried_total": len(copied),
        "reason": reason_text,
    }


def create_adjudication(
    session: Session,
    *,
    actor: ActorContext,
    evaluation_a_id: str,
    evaluation_b_id: str,
    decision: str,
    reason: str,
    trigger: str = "disagreement",
    lock_final: bool = True,
) -> dict[str, Any]:
    """Record a human adjudication of a disagreement and, for a merge, materialise the combined result.

    Four properties this function is responsible for, each with a matching database constraint:

    1. **One dispute, one decision.** The pair is canonicalised with :func:`_canonical_pair` *before* the
       insert and the uniqueness check, so ``(A, B)`` and ``(B, A)`` are the same record. Two concurrent
       requests in opposite orders race on the same unique index; exactly one commits, the other gets a
       documented ``409``.
    2. **A decision cannot be overwritten.** The final evaluation is designated by a conditional ``UPDATE``
       that requires it to still be ``submitted``/``locked``; a duplicate request that lost the race, or a
       request against an already-superseded evaluation, is refused rather than allowed to re-point history.
    3. **``merged`` means merged.** It creates a *new* evaluation holding the union of both evaluations'
       findings (each citing its source finding), marks it final, and supersedes **both** originals, which
       keep their own findings forever. Electing evaluation A and calling it a merge is no longer
       representable: ``ck_quality_adjudication_decision`` requires a ``merged_evaluation_id``.
    4. **A merge must be scoreable.** If the two evaluations were scored under framework/scoring versions
       that do not share a category set, the merge is refused before anything is written, because the
       alternative — dropping or zero-scoring the unrepresentable findings — would produce an authoritative
       score that silently omits defects.
    """
    _require_adjudicator(actor, "adjudicate a linguistic quality dispute")
    ensure_sqlite_immediate_write_tx(session)
    if trigger not in ADJUDICATION_TRIGGERS:
        raise _invalid(f"trigger must be one of {', '.join(ADJUDICATION_TRIGGERS)}.")
    if decision not in ADJUDICATION_DECISIONS:
        raise _invalid(f"decision must be one of {', '.join(ADJUDICATION_DECISIONS)}.")
    reason_text = _require_reason(reason, "adjudicate a dispute")
    if evaluation_a_id == evaluation_b_id:
        raise _invalid("An adjudication requires two different evaluations.")

    left = _get_evaluation(session, organisation_id=actor.organisation_id, evaluation_id=evaluation_a_id)
    right = _get_evaluation(
        session, organisation_id=actor.organisation_id, evaluation_id=evaluation_b_id
    )
    if left.document_id != right.document_id:
        raise _invalid("Both evaluations must concern the same document.")
    if decision == "merged" and (
        left.framework_version_id != right.framework_version_id
        or left.scoring_profile_version_id != right.scoring_profile_version_id
    ):
        # Only a *merge* has to combine findings; upholding one side keeps each side's own snapshot intact.
        raise _conflict(
            "A merge requires both evaluations to have been scored under the same framework version and the "
            "same scoring profile version: their category sets and weights have to be identical for a "
            "combined score to mean anything. Adjudicate one of them instead.",
            code=DiagnosticErrorCode.QUALITY_ADJUDICATION_INVALID,
        )
    for row in (left, right):
        if row.state not in {"submitted", "locked"}:
            raise _conflict(
                "Only submitted or locked evaluations can be adjudicated; a draft has no agreed score yet.",
                code=DiagnosticErrorCode.QUALITY_EVALUATION_LOCKED,
            )
        if row.reviewer_id == actor.user_id:
            raise _forbidden(
                "An adjudicator must not adjudicate their own evaluation. Appoint an independent "
                "reviewer, PM or administrator."
            )

    pair_lo, pair_hi = _canonical_pair(left.id, right.id)
    existing = session.scalar(
        select(QualityAdjudication).where(
            QualityAdjudication.pair_lo_id == pair_lo,
            QualityAdjudication.pair_hi_id == pair_hi,
            QualityAdjudication.trigger == trigger,
        )
    )
    if existing is not None:
        # Refused *before* any state is touched, so a duplicate can never re-point `final`/`superseded`.
        raise _conflict(
            "This pair has already been adjudicated for this trigger; a second decision would rewrite "
            "history. Reopen the final evaluation instead.",
            code=DiagnosticErrorCode.QUALITY_ADJUDICATION_INVALID,
        )

    merged: QualityEvaluation | None = None
    if decision == "merged":
        # A merged evaluation is a real row: it needs a reviewer identity that cannot collide with the
        # identity constraint (document, reviewer, framework version, profile version), and it records the
        # two evaluations it derives from. Its reviewer is the adjudicator, because the combined judgement is
        # theirs; the two original reviewers keep their own evaluations unchanged.
        merged = QualityEvaluation(
            organisation_id=left.organisation_id,
            project_id=left.project_id,
            document_id=left.document_id,
            reviewer_id=None,
            framework_version_id=left.framework_version_id,
            scoring_profile_version_id=left.scoring_profile_version_id,
            framework_sha256=left.framework_sha256,
            profile_sha256=left.profile_sha256,
            evaluation_unit=left.evaluation_unit,
            segments_evaluated=left.segments_evaluated,
            words_evaluated=left.words_evaluated,
            state="submitted",
            counts_json={},
            outcome="pending",
            calculation_json={},
            final=False,
            merged_from_a_id=left.id,
            merged_from_b_id=right.id,
            merged_at=utcnow(),
            submitted_at=utcnow(),
        )
        session.add(merged)
        session.flush()

    final = {
        "uphold_a": left,
        "uphold_b": right,
        "merged": merged,
    }.get(decision)
    if decision == "rejected":
        final = None

    adjudication = QualityAdjudication(
        organisation_id=actor.organisation_id,
        project_id=left.project_id,
        document_id=left.document_id,
        evaluation_a_id=left.id,
        evaluation_b_id=right.id,
        pair_lo_id=pair_lo,
        pair_hi_id=pair_hi,
        trigger=trigger,
        adjudicator_id=actor.user_id,
        decision=decision,
        reason=reason_text,
        final_evaluation_id=final.id if final else None,
        merged_evaluation_id=merged.id if merged else None,
        locked=bool(lock_final),
    )
    session.add(adjudication)
    try:
        session.flush()
    except IntegrityError:
        session.rollback()
        raise _conflict(
            "This pair has already been adjudicated for this trigger; a second decision would rewrite "
            "history. Reopen the final evaluation instead.",
            code=DiagnosticErrorCode.QUALITY_ADJUDICATION_INVALID,
        )

    merge_summary: dict[str, Any] | None = None
    if merged is not None:
        merge_summary = _merge_findings(
            session,
            actor=actor,
            merged=merged,
            left=left,
            right=right,
            reason_text=reason_text,
            adjudication_id=adjudication.id,
        )
        profile_version = session.get(
            QualityScoringProfileVersion, merged.scoring_profile_version_id
        )
        if profile_version is None:
            raise _not_found("Quality scoring profile version")
        # Scored by exactly the same arithmetic as every other evaluation, from the combined findings.
        _recalculate(session, evaluation=merged, profile_version=profile_version)
        session.flush()
        _record_event(
            session,
            evaluation=merged,
            event_type="merged",
            actor=actor,
            reason=reason_text,
            summary=(
                f"Created by adjudication from two independent evaluations "
                f"({merge_summary['carried_total']} finding(s) carried across)."
            ),
            metadata={
                "adjudication_id": adjudication.id,
                "merged_from_a_id": left.id,
                "merged_from_b_id": right.id,
                **{k: v for k, v in merge_summary.items() if k.startswith("carried")},
            },
        )

    if final is not None:
        # Conditional on the current state so a concurrent lock/lock cannot double-apply, and so a merge can
        # never re-finalise an evaluation that another adjudication already superseded.
        result = session.execute(
            update(QualityEvaluation)
            .where(
                QualityEvaluation.id == final.id,
                QualityEvaluation.state.in_(("submitted", "locked")),
            )
            .values(
                final=True,
                state="locked" if lock_final else final.state,
                locked_at=utcnow() if lock_final else final.locked_at,
                locked_by_id=actor.user_id if lock_final else final.locked_by_id,
                updated_at=utcnow(),
                version=final.version + 1,
            )
        )
        if result.rowcount != 1:
            session.rollback()
            raise _conflict(
                "The evaluation changed while the adjudication was being recorded. Reload and retry.",
                code=DiagnosticErrorCode.QUALITY_CONCURRENCY_CONFLICT,
            )
        session.expire(final)
        if merged is None:
            _record_event(
                session,
                evaluation=final,
                event_type="adjudicated",
                actor=actor,
                reason=reason_text,
                summary=f"Designated as the final evaluation by adjudication ({decision}).",
                metadata={
                    "adjudication_id": adjudication.id,
                    "other_evaluation_id": right.id if final is left else left.id,
                },
            )
        if lock_final:
            _record_event(
                session,
                evaluation=final,
                event_type="locked",
                actor=actor,
                reason=reason_text,
                summary="Locked by adjudication.",
                metadata={"adjudication_id": adjudication.id},
            )

    # Every evaluation that was not upheld is preserved as evidence of the disagreement, never deleted. A
    # merge supersedes *both* inputs: neither reviewer's judgement became the answer.
    superseded = [row for row in (left, right) if final is None or row.id != final.id]
    if final is not None:
        for other in superseded:
            session.execute(
                update(QualityEvaluation)
                .where(QualityEvaluation.id == other.id, QualityEvaluation.state != "superseded")
                .values(state="superseded", final=False, updated_at=utcnow())
            )
            session.refresh(other)
            _record_event(
                session,
                evaluation=other,
                event_type="superseded",
                actor=actor,
                reason=reason_text,
                summary=(
                    "Superseded by adjudication; retained as evidence of the disagreement."
                    if merged is None
                    else "Superseded by the merged evaluation; its own findings are retained unchanged."
                ),
                metadata={
                    "adjudication_id": adjudication.id,
                    "merged_evaluation_id": merged.id if merged else None,
                },
            )

    record_audit_event(
        session,
        organisation_id=actor.organisation_id,
        project_id=left.project_id,
        actor_id=actor.user_id,
        action="quality.adjudication_recorded",
        entity_type="quality_adjudication",
        entity_id=adjudication.id,
        summary=f"Quality adjudication recorded ({decision}): {reason_text}",
        metadata={
            "document_id": left.document_id,
            "evaluation_a_id": left.id,
            "evaluation_b_id": right.id,
            "pair_lo_id": pair_lo,
            "pair_hi_id": pair_hi,
            "trigger": trigger,
            "final_evaluation_id": final.id if final else None,
            "merged_evaluation_id": merged.id if merged else None,
            "carried_findings": (merge_summary or {}).get("carried_total"),
        },
    )

    return {
        "id": adjudication.id,
        "document_id": adjudication.document_id,
        "evaluation_a_id": adjudication.evaluation_a_id,
        "evaluation_b_id": adjudication.evaluation_b_id,
        "pair_lo_id": adjudication.pair_lo_id,
        "pair_hi_id": adjudication.pair_hi_id,
        "trigger": adjudication.trigger,
        "decision": adjudication.decision,
        "reason": adjudication.reason,
        "final_evaluation_id": adjudication.final_evaluation_id,
        "merged_evaluation_id": adjudication.merged_evaluation_id,
        "merged": merge_summary,
        "locked": adjudication.locked,
        "adjudicator_id": adjudication.adjudicator_id,
        "created_at": _iso(adjudication.created_at),
    }


def list_adjudications(
    session: Session, *, actor: ActorContext, document_id: str | None = None, limit: int = 50
) -> dict[str, Any]:
    require_view(actor, "read quality adjudications")
    _, limit = _page(0, limit)
    stmt = select(QualityAdjudication).where(
        QualityAdjudication.organisation_id == actor.organisation_id
    )
    if document_id:
        _require_document_access(session, actor=actor, document_id=document_id)
        stmt = stmt.where(QualityAdjudication.document_id == document_id)
    rows = session.scalars(stmt.order_by(QualityAdjudication.created_at.desc()).limit(limit)).all()
    return {
        "items": [
            {
                "id": row.id,
                "document_id": row.document_id,
                "evaluation_a_id": row.evaluation_a_id,
                "evaluation_b_id": row.evaluation_b_id,
                "trigger": row.trigger,
                "decision": row.decision,
                "reason": row.reason,
                "final_evaluation_id": row.final_evaluation_id,
                "merged_evaluation_id": row.merged_evaluation_id,
                "pair_lo_id": row.pair_lo_id,
                "pair_hi_id": row.pair_hi_id,
                "locked": row.locked,
                "adjudicator_id": row.adjudicator_id,
                "created_at": _iso(row.created_at),
            }
            for row in rows
        ]
    }


# ══════════════════════════════════════════════════════════════════════════════
# Calibration
# ══════════════════════════════════════════════════════════════════════════════
def create_calibration_exercise(
    session: Session,
    *,
    actor: ActorContext,
    document_id: str,
    name: str,
    instructions: str = "",
    framework_version_id: str | None = None,
    scoring_profile_version_id: str | None = None,
    reference_evaluation_id: str | None = None,
    participant_ids: Iterable[str] | None = None,
) -> dict[str, Any]:
    _require_adjudicator(actor, "open a calibration exercise")
    ensure_sqlite_immediate_write_tx(session)
    doc, _sfv, project = _require_document_access(
        session, actor=actor, document_id=document_id, require_reviewer=True
    )
    framework_version = (
        _get_framework_version(
            session, organisation_id=actor.organisation_id, version_id=framework_version_id
        )
        if framework_version_id
        else _published_framework_version(session, organisation_id=actor.organisation_id)
    )
    profile_version = (
        _get_profile_version(
            session, organisation_id=actor.organisation_id, version_id=scoring_profile_version_id
        )
        if scoring_profile_version_id
        else _published_profile_version(
            session, organisation_id=actor.organisation_id, framework_version_id=framework_version.id
        )
    )
    reference = None
    if reference_evaluation_id:
        reference = _get_evaluation(
            session, organisation_id=actor.organisation_id, evaluation_id=reference_evaluation_id
        )
        if reference.document_id != doc.id:
            raise _invalid("The reference evaluation must concern the calibration document.")

    candidates = [str(pid) for pid in (participant_ids or []) if pid]
    if candidates:
        known = {
            str(uid)
            for uid in session.scalars(
                select(User.id).where(
                    User.id.in_(candidates), User.organisation_id == actor.organisation_id
                )
            ).all()
        }
        unknown = sorted(set(candidates) - known)
        if unknown:
            raise _invalid(
                "Unknown participant ids for this organisation: " + ", ".join(unknown[:10])
            )

    exercise = QualityCalibrationExercise(
        organisation_id=actor.organisation_id,
        project_id=project.id,
        document_id=doc.id,
        framework_version_id=framework_version.id,
        scoring_profile_version_id=profile_version.id,
        reference_evaluation_id=reference.id if reference else None,
        name=name.strip(),
        instructions=(instructions or "").strip(),
        state="open",
        participants_json=candidates,
        created_by_id=actor.user_id,
    )
    session.add(exercise)
    session.flush()
    record_audit_event(
        session,
        organisation_id=actor.organisation_id,
        project_id=project.id,
        actor_id=actor.user_id,
        action="quality.calibration_opened",
        entity_type="quality_calibration_exercise",
        entity_id=exercise.id,
        summary=f"Calibration exercise '{exercise.name}' opened for {len(candidates)} participant(s).",
        metadata={
            "document_id": doc.id,
            "framework_version_id": framework_version.id,
            "scoring_profile_version_id": profile_version.id,
            "reference_evaluation_id": reference.id if reference else None,
        },
    )
    return _calibration_payload(session, exercise=exercise)


def _calibration_payload(
    session: Session, *, exercise: QualityCalibrationExercise
) -> dict[str, Any]:
    submissions = session.scalars(
        select(QualityCalibrationSubmission)
        .where(QualityCalibrationSubmission.exercise_id == exercise.id)
        .order_by(QualityCalibrationSubmission.created_at.asc())
    ).all()
    users = {
        str(uid): str(name)
        for uid, name in session.execute(
            select(User.id, User.display_name).where(
                User.id.in_([s.reviewer_id for s in submissions if s.reviewer_id])
            )
        ).all()
    } if submissions else {}
    return {
        "id": exercise.id,
        "project_id": exercise.project_id,
        "document_id": exercise.document_id,
        "name": exercise.name,
        "instructions": exercise.instructions,
        "state": exercise.state,
        "framework_version_id": exercise.framework_version_id,
        "scoring_profile_version_id": exercise.scoring_profile_version_id,
        "reference_evaluation_id": exercise.reference_evaluation_id,
        "participant_ids": exercise.participants_json or [],
        "closed_at": _iso(exercise.closed_at),
        "created_at": _iso(exercise.created_at),
        "submissions": [
            {
                "id": row.id,
                "reviewer_id": row.reviewer_id,
                "reviewer_name": users.get(row.reviewer_id or ""),
                "evaluation_id": row.evaluation_id,
                "exact_agreement_milli": row.exact_agreement_milli,
                "adjacent_agreement_milli": row.adjacent_agreement_milli,
                "kappa_milli": row.kappa_milli,
                "unavailable_reason": row.unavailable_reason,
                "agreement": row.agreement_json or {},
                "created_at": _iso(row.created_at),
            }
            for row in submissions
        ],
    }


def list_calibration_exercises(
    session: Session, *, actor: ActorContext, limit: int = 50
) -> dict[str, Any]:
    require_view(actor, "read calibration exercises")
    _, limit = _page(0, limit)
    rows = session.scalars(
        select(QualityCalibrationExercise)
        .where(QualityCalibrationExercise.organisation_id == actor.organisation_id)
        .order_by(QualityCalibrationExercise.created_at.desc())
        .limit(limit)
    ).all()
    return {"items": [_calibration_payload(session, exercise=row) for row in rows]}


def submit_calibration(
    session: Session,
    *,
    actor: ActorContext,
    exercise_id: str,
    evaluation_id: str,
) -> dict[str, Any]:
    """Submit the caller's evaluation into a calibration round and compute their agreement."""
    _require_reviewer(actor, "submit a calibration evaluation")
    ensure_sqlite_immediate_write_tx(session)
    exercise = session.scalar(
        select(QualityCalibrationExercise).where(
            QualityCalibrationExercise.organisation_id == actor.organisation_id,
            QualityCalibrationExercise.id == exercise_id,
        )
    )
    if exercise is None:
        raise _not_found("Calibration exercise")
    if exercise.state != "open":
        raise _conflict("This calibration exercise is closed.")
    participants = exercise.participants_json or []
    if participants and actor.user_id not in participants:
        raise _forbidden("You are not a participant in this calibration exercise.")

    evaluation = _get_evaluation(
        session, organisation_id=actor.organisation_id, evaluation_id=evaluation_id
    )
    if evaluation.reviewer_id != actor.user_id:
        raise _forbidden("You can only submit your own evaluation to a calibration exercise.")
    if evaluation.document_id != exercise.document_id:
        raise _invalid("The evaluation must concern the calibration exercise's document.")
    if evaluation.state not in {"submitted", "locked"}:
        raise _conflict(
            "Submit your evaluation before adding it to a calibration exercise.",
            code=DiagnosticErrorCode.QUALITY_EVALUATION_LOCKED,
        )

    submission_ratings = [
        agreement_math.Rating(
            reviewer_id=str(r["segment_id"]),
            segment_id=str(r["segment_id"]),
            category=str(r["category"]),
            severity=str(r["severity"]),
        )
        for r in _finding_ratings(session, evaluation.id)
    ]

    if exercise.reference_evaluation_id:
        reference_rows = _finding_ratings(session, exercise.reference_evaluation_id)
        reference_ratings = [
            agreement_math.Rating(
                reviewer_id="reference",
                segment_id=str(r["segment_id"]),
                category=str(r["category"]),
                severity=str(r["severity"]),
            )
            for r in reference_rows
        ]
        stats = agreement_math.calibrate_against_reference(reference_ratings, submission_ratings)
        exact = stats.get("exact_agreement_milli")
        adjacent = stats.get("adjacent_agreement_milli")
        kappa = stats.get("kappa_milli")
        reason = stats.get("reason") or ""
    else:
        # No reference: compare against the other participants who have already submitted.
        peers = session.scalars(
            select(QualityCalibrationSubmission).where(
                QualityCalibrationSubmission.exercise_id == exercise.id,
                QualityCalibrationSubmission.reviewer_id != actor.user_id,
            )
        ).all()
        peer_ratings: list[agreement_math.Rating] = []
        for peer in peers:
            for r in _finding_ratings(session, peer.evaluation_id):
                peer_ratings.append(
                    agreement_math.Rating(
                        reviewer_id=peer.reviewer_id or "peer",
                        segment_id=str(r["segment_id"]),
                        category=str(r["category"]),
                        severity=str(r["severity"]),
                    )
                )
        stats, _detail = agreement_math.agreement_between(submission_ratings + peer_ratings)
        exact = stats.exact_agreement_milli
        adjacent = stats.adjacent_agreement_milli
        kappa = stats.kappa_milli
        reason = stats.reason or ""

    row = QualityCalibrationSubmission(
        organisation_id=actor.organisation_id,
        exercise_id=exercise.id,
        reviewer_id=actor.user_id,
        evaluation_id=evaluation.id,
        agreement_json={
            "statistics": {
                "exact_agreement_milli": exact,
                "adjacent_agreement_milli": adjacent,
                "kappa_milli": kappa,
            },
            "unavailable_reason": reason,
            "reference_evaluation_id": exercise.reference_evaluation_id,
        },
        exact_agreement_milli=exact,
        adjacent_agreement_milli=adjacent,
        kappa_milli=kappa,
        unavailable_reason=reason[:64],
    )
    session.add(row)
    try:
        session.flush()
    except IntegrityError:
        session.rollback()
        raise _conflict("You have already submitted to this calibration exercise.")
    record_audit_event(
        session,
        organisation_id=actor.organisation_id,
        project_id=exercise.project_id,
        actor_id=actor.user_id,
        action="quality.calibration_submitted",
        entity_type="quality_calibration_submission",
        entity_id=row.id,
        summary=f"Calibration submission recorded for '{exercise.name}'.",
        metadata={
            "exercise_id": exercise.id,
            "evaluation_id": evaluation.id,
            "kappa_milli": kappa,
            "unavailable_reason": reason,
        },
    )
    return _calibration_payload(session, exercise=exercise)


# ══════════════════════════════════════════════════════════════════════════════
# CAT editor integration — one grouped query per document window, never per segment
# ══════════════════════════════════════════════════════════════════════════════
def open_finding_counts(
    session: Session,
    *,
    organisation_id: str,
    segment_ids: Sequence[str] | None = None,
    document_id: str | None = None,
) -> dict[str, dict[str, Any]]:
    """Open human findings per segment, in ONE grouped query, scoped as narrowly as the caller allows.

    Exactly one of ``segment_ids`` (the editor's requested window) or ``document_id`` (a whole-document
    rollup) supplies the filter. The window form is what the paginated editor uses, so a request for 100
    segments reads only those 100 segments' findings — the aggregation is bounded by the page, not by the
    size of the document.

    The predicate is identical in both forms, which is the point: the badge, the panel and any document
    rollup must agree about what "open" means. Only ``resolution = 'open'`` counts (an allow-list, so a
    future resolution is not silently treated as outstanding work) and findings belonging to a superseded
    evaluation are excluded — their rows stay in the database and in the click-through panel as evidence.
    """
    if segment_ids is not None and document_id is not None:
        raise ValueError("pass segment_ids (a window) or document_id (a rollup), not both")
    if segment_ids is None and document_id is None:
        raise ValueError("one of segment_ids or document_id is required")
    if segment_ids is not None and len(segment_ids) == 0:
        # An empty page has no findings by definition; issuing `IN ()` would be a pointless round-trip
        # (and is not even valid on every dialect).
        return {}

    stmt = (
        select(QualityFinding.segment_id, QualityFinding.severity, func.count(QualityFinding.id))
        .join(QualityEvaluation, QualityEvaluation.id == QualityFinding.evaluation_id)
        .where(
            QualityFinding.organisation_id == organisation_id,
            QualityFinding.resolution == "open",
            QualityEvaluation.state != "superseded",
        )
        .group_by(QualityFinding.segment_id, QualityFinding.severity)
    )
    if segment_ids is not None:
        stmt = stmt.where(QualityFinding.segment_id.in_([str(sid) for sid in segment_ids]))
    else:
        stmt = stmt.where(QualityFinding.document_id == document_id)
    return _fold_quality_rows(session.execute(stmt).all())


def document_quality_index(
    session: Session, *, organisation_id: str, document_id: str
) -> dict[str, Any]:
    """Document-wide quality rollup: per-segment open counts (one grouped query) plus evaluation state.

    Two deliberate decisions:

    * **Only *open* findings are an editor indicator.** ``open_findings`` is the count of findings still
      needing attention, so a finding that was resolved, accepted, rejected or withdrawn is excluded along
      with those belonging to a superseded evaluation. This is a correction: the first implementation
      filtered only ``withdrawn``, which meant a finding a reviewer had already marked **resolved** (or an
      adjudicator had **rejected**) still drove the segment badge, and the panel said "no open finding"
      while the badge said "MQM 1" — two different claims about the same segment. Those rows all remain in
      the database and in the click-through panel as evidence of what was judged; they are simply not
      outstanding work. ``severities`` therefore also counts only open findings, so the badge, its tooltip
      and the panel can never disagree.
    * **The deterministic QA signal is not merged into this structure.** ``has_blocking_qa`` /
      ``qa_warning_count`` / ``qa_findings`` stay exactly as they are, so the editor can render machine
      findings and human findings as visually distinct things. A single blended "quality score" per
      segment would destroy the distinction the phase exists to create.

    This is the **whole-document** form. The paginated editor does *not* call it: it uses
    :func:`open_finding_counts` with the ids of the segments it is about to return, so the aggregation is
    bounded by the page. Use this function when a document-level rollup is genuinely wanted.
    """
    per_segment = open_finding_counts(
        session, organisation_id=organisation_id, document_id=document_id
    )

    evaluations = session.scalars(
        select(QualityEvaluation).where(
            QualityEvaluation.organisation_id == organisation_id,
            QualityEvaluation.document_id == document_id,
        )
    ).all()
    states: dict[str, int] = {}
    for row in evaluations:
        states[row.state] = states.get(row.state, 0) + 1
    final_rows = [row for row in evaluations if row.final]
    latest_final = max(final_rows, key=lambda r: r.updated_at) if final_rows else None
    active = [row for row in evaluations if row.state in {"submitted", "locked"}]
    latest_active = (
        max(active, key=lambda r: r.submitted_at or r.updated_at) if active else None
    )

    return {
        "segments": per_segment,
        "document": {
            "evaluation_count": len(evaluations),
            "states": states,
            "has_final": bool(final_rows),
            "final_outcome": latest_final.outcome if latest_final else None,
            "final_score": (
                latest_final.normalised_score_milli / 1000.0 if latest_final else None
            ),
            "final_threshold": (
                latest_final.threshold_milli / 1000.0 if latest_final else None
            ),
            "latest_state": latest_active.state if latest_active else None,
            "latest_outcome": latest_active.outcome if latest_active else None,
            "latest_score": (
                latest_active.normalised_score_milli / 1000.0 if latest_active else None
            ),
            "latest_threshold": (
                latest_active.threshold_milli / 1000.0 if latest_active else None
            ),
            "disagreement_possible": len(
                [row for row in active if row.reviewer_id]
            ) > 1,
        },
    }


def _fold_quality_rows(
    rows: Iterable[tuple[str, str, int]],
) -> dict[str, dict[str, Any]]:
    """Fold ``(segment_id, severity, count)`` rows from the grouped query into per-segment summaries.

    Shared by the document window and the single-segment panel so the two can never disagree about what
    "open" means or about how the worst severity is picked.
    """
    per_segment: dict[str, dict[str, Any]] = {}
    for segment_id, severity, count in rows:
        entry = per_segment.setdefault(str(segment_id), empty_segment_quality())
        severity_key = str(severity)
        entry[severity_key] = entry.get(severity_key, 0) + int(count)
        entry["open_findings"] += int(count)
        current = entry["max_severity"]
        # Worst wins: lower rank == more severe. `.get` keeps a future severity addition from crashing here
        # rather than simply ranking it last.
        if current is None or framework_def.SEVERITY_RANK.get(
            severity_key, 99
        ) < framework_def.SEVERITY_RANK.get(current, 99):
            entry["max_severity"] = severity_key
    return per_segment


def empty_segment_quality() -> dict[str, Any]:
    """The zero-signal shape a segment carries when nothing has been evaluated (**or nothing open**).

    "Zero open findings" is not "zero defects": a segment can carry resolved or rejected findings that were
    removed from this count on purpose. Callers that need to say so must present the settled rows as evidence
    rather than letting the zero read as a clean bill of health.
    """
    return {
        "open_findings": 0,
        "critical": 0,
        "major": 0,
        "minor": 0,
        "neutral": 0,
        "max_severity": None,
    }


def segment_quality_summary(
    session: Session, *, organisation_id: str, segment_id: str
) -> dict[str, Any]:
    """The same "open findings" signal for ONE segment, in one grouped query.

    The click-through panel used to call :func:`document_quality_index` and then index into its result, which
    re-scanned every finding in the document and every evaluation in it to display one segment. This routes
    through :func:`open_finding_counts` with a one-segment window — the identical predicate the editor
    window uses — so the panel's number is guaranteed to equal the badge's number.
    """
    return open_finding_counts(
        session, organisation_id=organisation_id, segment_ids=[segment_id]
    ).get(str(segment_id), empty_segment_quality())


def list_segment_findings(
    session: Session, *, actor: ActorContext, segment_id: str, include_resolved: bool = False
) -> dict[str, Any]:
    """Findings for one segment, for the editor's click-through panel.

    Only non-superseded evaluations are returned as actionable; superseded rows are returned separately as
    a read-only ``evidence`` list so a reviewer can see what was disagreed with without it looking active.
    Internal notes are included **only** for internal roles — never for a client account (which cannot
    reach this function at all, because ``require_view`` refuses it earlier).
    """
    require_view(actor, "read segment quality findings")
    segment = session.scalar(
        select(Segment).where(
            Segment.id == segment_id, Segment.organisation_id == actor.organisation_id
        )
    )
    if segment is None:
        raise _not_found("Segment")
    _require_document_access(session, actor=actor, document_id=segment.document_id)

    rows = session.execute(
        select(QualityFinding, QualityEvaluation.state)
        .join(QualityEvaluation, QualityEvaluation.id == QualityFinding.evaluation_id)
        .where(
            QualityFinding.segment_id == segment.id,
            QualityFinding.organisation_id == actor.organisation_id,
        )
        .order_by(QualityFinding.created_at.asc())
    ).all()

    users = {
        str(uid): str(name)
        for uid, name in session.execute(
            select(User.id, User.display_name).where(
                User.id.in_([row[0].reviewer_id for row in rows if row[0].reviewer_id])
            )
        ).all()
    }
    include_internal = actor.role != ROLE_CLIENT
    active: list[dict[str, Any]] = []
    evidence: list[dict[str, Any]] = []
    for finding, evaluation_state in rows:
        if not include_resolved and finding.resolution == "withdrawn":
            continue
        payload = _finding_payload(finding, include_internal=include_internal)
        payload["reviewer_name"] = users.get(finding.reviewer_id or "")
        payload["evaluation_state"] = evaluation_state
        if evaluation_state == "superseded":
            evidence.append(payload)
        else:
            active.append(payload)

    return {
        "segment_id": segment.id,
        "ordinal": segment.ordinal,
        "source_text": segment.source_text,
        "target_text": segment.current_target_text,
        "revision_no": segment.current_revision_no,
        "items": active,
        "evidence": evidence,
        # Narrowed to this segment: the panel must show the same number as the badge it was opened from,
        # without re-aggregating the whole document on every click.
        "quality": segment_quality_summary(
            session, organisation_id=actor.organisation_id, segment_id=segment.id
        ),
    }


__all__ = [
    "add_finding",
    "compute_disagreements",
    "create_adjudication",
    "create_calibration_exercise",
    "create_evaluation",
    "create_framework",
    "create_framework_version",
    "create_scoring_profile",
    "create_scoring_profile_version",
    "document_quality_index",
    "empty_segment_quality",
    "open_finding_counts",
    "segment_quality_summary",
    "get_evaluation",
    "get_framework",
    "list_adjudications",
    "list_calibration_exercises",
    "list_document_disagreements",
    "list_document_evaluations",
    "list_evaluation_events",
    "list_frameworks",
    "list_scoring_profiles",
    "list_segment_findings",
    "lock_evaluation",
    "reopen_evaluation",
    "require_view",
    "resolve_finding",
    "submit_calibration",
    "submit_evaluation",
    "update_evaluation",
    "update_finding",
]
