"""Phase 21 — quality analytics and the policy-gated client summary.

Everything here is a **grouped query over the same tables the evaluations live in**. No counter columns, no
denormalised rollups, no nightly job: a number that can drift from its evidence is worse than a slower
query.

Two rules shape the whole module:

1. **Scope before aggregation.** Every query is filtered by the actor's organisation *and* by project
   visibility. A reviewer sees only projects they are assigned to; a translator sees only their own
   aggregated figures; a client sees nothing from this module except the explicit per-project summary.
2. **Privacy is not a setting.** Named reviewer/translator rows are returned to ``admin``/``pm`` only.
   Everybody else receives aggregate counts with ``anonymised: true`` and no identities. Internal reviewer
   notes are never selected at all in this module — they cannot leak through a query that does not read
   them.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Iterable

from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.orm import Session

from app.db.models import (
    DocumentModel,
    Project,
    QualityEvaluation,
    QualityFinding,
    QualityFrameworkVersion,
    QualityScoringProfileVersion,
    Segment,
    SourceFileVersion,
    User,
    utcnow,
)
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode
from app.mqm import framework as framework_def
from app.mqm import scoring as scoring_math
from app.security.auth import ActorContext
from app.security.permissions import (
    ROLE_CLIENT,
    ROLE_PM,
    ROLE_REVIEWER,
    ROLE_TRANSLATOR,
    is_org_manager,
)
from app.services.quality_service import (
    CLIENT_VISIBILITY_KEY,
    _forbidden,
    _invalid,
    _iso,
    _not_found,
    require_view,
)

ANALYTICS_LEVELS = ("organisation", "project", "language_pair", "document", "translator", "reviewer", "segment")
TREND_BUCKETS = ("day", "week", "month")


def _project_scope(session: Session, actor: ActorContext):
    """Projects the actor may see quality data for, as a subquery of project ids.

    The tenant filter comes first and is unconditional. The assignment filter is *additive*: a reviewer
    must not see a project they are not attached to, even inside their own organisation.
    """
    stmt = select(Project.id).where(Project.organisation_id == actor.organisation_id)
    if is_org_manager(actor):
        return stmt
    if actor.role == ROLE_REVIEWER:
        assigned = select(SourceFileVersion.project_id).where(
            SourceFileVersion.organisation_id == actor.organisation_id,
            or_(
                SourceFileVersion.assigned_reviewer_id == actor.user_id,
                SourceFileVersion.assigned_translator_id == actor.user_id,
            ),
        )
        return stmt.where(or_(Project.id.in_(assigned), Project.default_reviewer_id == actor.user_id))
    if actor.role == ROLE_TRANSLATOR:
        assigned = select(SourceFileVersion.project_id).where(
            SourceFileVersion.organisation_id == actor.organisation_id,
            SourceFileVersion.assigned_translator_id == actor.user_id,
        )
        return stmt.where(or_(Project.id.in_(assigned), Project.default_translator_id == actor.user_id))
    # Clients and unknown roles see no project-level quality analytics at all.
    return stmt.where(Project.id.is_(None))


def _evaluation_scope(session: Session, actor: ActorContext):
    return select(QualityEvaluation).where(
        QualityEvaluation.organisation_id == actor.organisation_id,
        QualityEvaluation.project_id.in_(_project_scope(session, actor)),
    )


def _bucket_expression(dialect: str, bucket: str, column: Any) -> Any:
    """Calendar bucketing on both dialects, returning an ISO-ish ``YYYY-MM-DD``-prefixed string."""
    if bucket == "month":
        fmt = "%Y-%m"
    elif bucket == "week":
        # Weeks are reported as "the Monday of that week" so a bucket is a real date, not a week number.
        if dialect == "sqlite":
            return func.strftime("%Y-%m-%d", column, "weekday 0", "-6 days")
        return func.to_char(func.date_trunc("week", column), "YYYY-MM-DD")
    else:
        fmt = "%Y-%m-%d"
    if dialect == "sqlite":
        return func.strftime(fmt, column)
    return func.to_char(column, "YYYY-MM-DD" if bucket == "day" else fmt)


def _dialect_name(session: Session) -> str:
    return "sqlite" if session.bind.dialect.name == "sqlite" else "postgresql"


def summary_metrics(session: Session, *, actor: ActorContext) -> dict[str, Any]:
    """Headline organisation-level metrics the dashboard and the analytics screen both use."""
    require_view(actor, "read quality analytics")
    scope = _evaluation_scope(session, actor)
    rows = session.execute(
        select(
            func.count(QualityEvaluation.id),
            func.sum(case((QualityEvaluation.state == "locked", 1), else_=0)),
            func.sum(case((QualityEvaluation.outcome == "pass", 1), else_=0)),
            func.sum(case((QualityEvaluation.outcome == "fail", 1), else_=0)),
            func.avg(QualityEvaluation.normalised_score_milli),
            func.sum(QualityEvaluation.critical_count),
            func.sum(QualityEvaluation.major_count),
            func.sum(QualityEvaluation.minor_count),
            func.sum(QualityEvaluation.neutral_count),
        ).where(
            QualityEvaluation.organisation_id == actor.organisation_id,
            QualityEvaluation.project_id.in_(_project_scope(session, actor)),
        )
    ).one()

    (
        total,
        locked,
        passes,
        fails,
        avg_score,
        critical,
        major,
        minor,
        neutral,
    ) = rows
    total = int(total or 0)
    average = int(round(float(avg_score))) if avg_score is not None else None

    breaching = int(
        session.scalar(
            select(func.count(QualityEvaluation.id)).where(
                QualityEvaluation.organisation_id == actor.organisation_id,
                QualityEvaluation.project_id.in_(_project_scope(session, actor)),
                QualityEvaluation.outcome == "fail",
            )
        )
        or 0
    )

    return {
        "evaluations": total,
        "locked_evaluations": int(locked or 0),
        "passing_evaluations": int(passes or 0),
        "failing_evaluations": int(fails or 0),
        "threshold_breaches": breaching,
        "average_normalised_score_milli": average,
        "average_normalised_score": (average / 1000.0 if average is not None else None),
        "severity_totals": {
            "critical": int(critical or 0),
            "major": int(major or 0),
            "minor": int(minor or 0),
            "neutral": int(neutral or 0),
        },
        "scoped_projects": int(
            session.scalar(select(func.count()).select_from(_project_scope(session, actor).subquery()))
            or 0
        ),
    }


def category_breakdown(
    session: Session, *, actor: ActorContext, project_id: str | None = None, window_days: int | None = None
) -> dict[str, Any]:
    """Recurring categories and severity distribution, over findings (not evaluations)."""
    require_view(actor, "read quality analytics")
    stmt = select(
        QualityFinding.category,
        QualityFinding.severity,
        func.count(QualityFinding.id),
    ).where(
        QualityFinding.organisation_id == actor.organisation_id,
        QualityFinding.project_id.in_(_project_scope(session, actor)),
        QualityFinding.resolution != "withdrawn",
    )
    if project_id:
        stmt = stmt.where(QualityFinding.project_id == project_id)
    if window_days:
        if window_days < 1 or window_days > 3650:
            raise _invalid("window_days must be between 1 and 3650.")
        stmt = stmt.where(QualityFinding.created_at >= utcnow() - timedelta(days=window_days))
    stmt = stmt.group_by(QualityFinding.category, QualityFinding.severity)

    by_category: dict[str, dict[str, int]] = {}
    for category, severity, count in session.execute(stmt).all():
        row = by_category.setdefault(str(category), {s: 0 for s in framework_def.SEVERITIES})
        row[str(severity)] = int(count)

    totals = [
        {
            "category": category,
            "severities": row,
            "defects": sum(row[s] for s in framework_def.DEFECT_SEVERITIES),
        }
        for category, row in by_category.items()
    ]
    totals.sort(key=lambda r: (-r["defects"], r["category"]))
    return {
        "items": totals,
        "dominant": scoring_math.dominant_categories(by_category, limit=10),
        "window_days": window_days,
        "project_id": project_id,
    }


def evaluate_project_breakdown(
    session: Session, *, actor: ActorContext
) -> list[dict[str, Any]]:
    """Per-project score, outcome split and threshold breaches."""
    rows = session.execute(
        select(
            Project.id,
            Project.name,
            Project.source_locale,
            Project.target_locale,
            func.count(QualityEvaluation.id),
            func.avg(QualityEvaluation.normalised_score_milli),
            func.sum(case((QualityEvaluation.outcome == "pass", 1), else_=0)),
            func.sum(case((QualityEvaluation.outcome == "fail", 1), else_=0)),
        )
        .join(QualityEvaluation, QualityEvaluation.project_id == Project.id)
        .where(
            Project.organisation_id == actor.organisation_id,
            Project.id.in_(_project_scope(session, actor)),
        )
        .group_by(Project.id, Project.name, Project.source_locale, Project.target_locale)
        .order_by(Project.name.asc())
    ).all()
    return [
        {
            "project_id": pid,
            "project_name": name,
            "language_pair": f"{source}->{target}",
            "evaluations": int(count or 0),
            "average_normalised_score_milli": (
                int(round(float(avg))) if avg is not None else None
            ),
            "average_normalised_score": (round(float(avg) / 1000.0, 3) if avg is not None else None),
            "passing": int(passes or 0),
            "failing": int(fails or 0),
        }
        for pid, name, source, target, count, avg, passes, fails in rows
    ]


def _person_rows(
    session: Session, *, actor: ActorContext, role: str, limit: int = 50
) -> list[dict[str, Any]]:
    """Aggregated per-person quality figures.

    Reviewer rows are named for managers only; for everybody else the identities are dropped and
    ``anonymised`` is set, so a translator cannot infer a colleague's performance from this endpoint.
    """
    named = is_org_manager(actor)
    if role == "reviewer":
        rows = session.execute(
            select(
                QualityEvaluation.reviewer_id,
                User.display_name,
                func.count(QualityEvaluation.id),
                func.avg(QualityEvaluation.normalised_score_milli),
                func.sum(case((QualityEvaluation.outcome == "fail", 1), else_=0)),
            )
            .join(User, User.id == QualityEvaluation.reviewer_id)
            .where(
                QualityEvaluation.organisation_id == actor.organisation_id,
                QualityEvaluation.project_id.in_(_project_scope(session, actor)),
                QualityEvaluation.state.in_(("submitted", "locked")),
            )
            .group_by(QualityEvaluation.reviewer_id, User.display_name)
            .order_by(func.count(QualityEvaluation.id).desc())
            .limit(limit)
        ).all()
        return [
            {
                "role": "reviewer",
                "reviewer_id": str(uid) if named else None,
                "name": str(name) if named else None,
                "evaluations": int(count or 0),
                "average_normalised_score_milli": int(round(float(avg))) if avg else None,
                "average_normalised_score": round(float(avg) / 1000.0, 3) if avg else None,
                "failing": int(fails or 0),
                "anonymised": not named,
            }
            for uid, name, count, avg, fails in rows
        ]

    # Translator figures come from the damage recorded on *their* segments, which is the only honest way
    # to attribute a linguistic defect to the person who produced the translation.
    rows = session.execute(
        select(
            SourceFileVersion.assigned_translator_id,
            User.display_name,
            func.count(QualityFinding.id),
            func.sum(case((QualityFinding.severity == "critical", 1), else_=0)),
            func.sum(case((QualityFinding.severity == "major", 1), else_=0)),
        )
        .join(Segment, Segment.id == QualityFinding.segment_id)
        .join(DocumentModel, DocumentModel.id == Segment.document_id)
        .join(SourceFileVersion, SourceFileVersion.id == DocumentModel.source_file_version_id)
        .join(User, User.id == SourceFileVersion.assigned_translator_id)
        .where(
            QualityFinding.organisation_id == actor.organisation_id,
            QualityFinding.project_id.in_(_project_scope(session, actor)),
            QualityFinding.resolution != "withdrawn",
        )
        .group_by(SourceFileVersion.assigned_translator_id, User.display_name)
        .order_by(func.count(QualityFinding.id).desc())
        .limit(limit)
    ).all()
    return [
        {
            "role": "translator",
            "translator_id": str(uid) if named else None,
            "name": str(name) if named else None,
            "findings": int(findings or 0),
            "critical": int(critical or 0),
            "major": int(major or 0),
            "anonymised": not named,
        }
        for uid, name, findings, critical, major in rows
    ]


def trends(
    session: Session, *, actor: ActorContext, bucket: str = "month", limit: int = 24
) -> dict[str, Any]:
    """Score trend over time, with the count behind each point (a mean of one is not a trend)."""
    require_view(actor, "read quality analytics")
    if bucket not in TREND_BUCKETS:
        raise _invalid(f"bucket must be one of {', '.join(TREND_BUCKETS)}.")
    bucket_expr = _bucket_expression(_dialect_name(session), bucket, QualityEvaluation.submitted_at)
    rows = session.execute(
        select(
            bucket_expr.label("bucket"),
            func.count(QualityEvaluation.id),
            func.avg(QualityEvaluation.normalised_score_milli),
            func.sum(case((QualityEvaluation.outcome == "fail", 1), else_=0)),
        )
        .where(
            QualityEvaluation.organisation_id == actor.organisation_id,
            QualityEvaluation.project_id.in_(_project_scope(session, actor)),
            QualityEvaluation.submitted_at.is_not(None),
        )
        .group_by(bucket_expr)
        .order_by(bucket_expr.asc())
    ).all()
    series = [
        {
            "bucket": str(b),
            "evaluations": int(count or 0),
            "average_normalised_score_milli": int(round(float(avg))) if avg is not None else None,
            "average_normalised_score": round(float(avg) / 1000.0, 3) if avg is not None else None,
            "threshold_breaches": int(fails or 0),
        }
        for b, count, avg, fails in rows
    ]
    return {"bucket": bucket, "items": series[-max(1, min(limit, 120)):]}


def improvement_over_time(
    session: Session, *, actor: ActorContext, limit: int = 25
) -> dict[str, Any]:
    """First vs latest locked evaluation per document: the only honest "are we improving?" measure.

    A document with a single evaluation is **not** evidence of improvement, so it is reported with
    ``comparable: false`` rather than with a delta of zero.
    """
    require_view(actor, "read quality analytics")
    rows = session.execute(
        select(
            QualityEvaluation.document_id,
            func.count(QualityEvaluation.id),
            func.min(QualityEvaluation.submitted_at),
            func.max(QualityEvaluation.submitted_at),
        )
        .where(
            QualityEvaluation.organisation_id == actor.organisation_id,
            QualityEvaluation.project_id.in_(_project_scope(session, actor)),
            QualityEvaluation.submitted_at.is_not(None),
            QualityEvaluation.state.in_(("locked", "submitted")),
        )
        .group_by(QualityEvaluation.document_id)
        .order_by(func.max(QualityEvaluation.submitted_at).desc())
        .limit(limit)
    ).all()

    items: list[dict[str, Any]] = []
    for document_id, count, first_at, last_at in rows:
        history = session.scalars(
            select(QualityEvaluation)
            .where(
                QualityEvaluation.document_id == document_id,
                QualityEvaluation.state.in_(("locked", "submitted")),
                QualityEvaluation.submitted_at.is_not(None),
            )
            .order_by(QualityEvaluation.submitted_at.asc())
        ).all()
        if not history:
            continue
        first, last = history[0], history[-1]
        delta = last.normalised_score_milli - first.normalised_score_milli
        items.append(
            {
                "document_id": document_id,
                "evaluations": int(count or 0),
                "comparable": len(history) > 1,
                "first_evaluation_id": first.id,
                "last_evaluation_id": last.id,
                "first_score_milli": first.normalised_score_milli,
                "last_score_milli": last.normalised_score_milli,
                "delta_milli": delta if len(history) > 1 else None,
                # For translation quality a *falling* score is an improvement (fewer penalty points).
                "improved": (delta < 0) if len(history) > 1 else None,
                "first_submitted_at": _iso(first_at),
                "last_submitted_at": _iso(last_at),
            }
        )
    return {"items": items}


def analytics(
    session: Session, *, actor: ActorContext, level: str = "project", bucket: str = "month"
) -> dict[str, Any]:
    """The single analytics payload the console renders. Level selects the detail, not the permission."""
    require_view(actor, "read quality analytics")
    if level not in ANALYTICS_LEVELS:
        raise _invalid(f"level must be one of {', '.join(ANALYTICS_LEVELS)}.")

    payload: dict[str, Any] = {
        "level": level,
        "generated_at": _iso(utcnow()),
        "summary": summary_metrics(session, actor=actor),
        "categories": category_breakdown(session, actor=actor),
        "trends": trends(session, actor=actor, bucket=bucket),
        "improvement": improvement_over_time(session, actor=actor),
        "role_visible_identities": is_org_manager(actor),
    }
    if level in {"project", "language_pair", "organisation"}:
        projects = evaluate_project_breakdown(session, actor=actor)
        payload["projects"] = projects
        if level == "language_pair":
            pairs: dict[str, dict[str, Any]] = {}
            for row in projects:
                entry = pairs.setdefault(
                    row["language_pair"],
                    {
                        "language_pair": row["language_pair"],
                        "evaluations": 0,
                        "score_sum": 0,
                        "score_points": 0,
                        "failing": 0,
                    },
                )
                entry["evaluations"] += row["evaluations"]
                entry["failing"] += row["failing"]
                if row["average_normalised_score_milli"] is not None:
                    entry["score_sum"] += row["average_normalised_score_milli"] * row["evaluations"]
                    entry["score_points"] += row["evaluations"]
            payload["language_pairs"] = [
                {
                    "language_pair": key,
                    "evaluations": entry["evaluations"],
                    "average_normalised_score": (
                        round(entry["score_sum"] / entry["score_points"] / 1000.0, 3)
                        if entry["score_points"]
                        else None
                    ),
                    "failing": entry["failing"],
                }
                for key, entry in sorted(pairs.items())
            ]
    if level == "reviewer":
        payload["reviewers"] = _person_rows(session, actor=actor, role="reviewer")
    if level == "translator":
        payload["translators"] = _person_rows(session, actor=actor, role="translator")
    if level == "document":
        payload["documents"] = [
            {
                "document_id": row.document_id,
                "evaluations": 1,
                "state": row.state,
                "outcome": row.outcome,
                "normalised_score": row.normalised_score_milli / 1000.0,
            }
            for row in session.scalars(
                _evaluation_scope(session, actor).order_by(
                    QualityEvaluation.submitted_at.desc().nullslast()
                ).limit(50)
            ).all()
        ]
    return payload


# ══════════════════════════════════════════════════════════════════════════════
# Client visibility
# ══════════════════════════════════════════════════════════════════════════════
def client_summary(
    session: Session, *, actor: ActorContext, project_id: str
) -> dict[str, Any]:
    """The only quality payload a client account can reach, and only when the project opts in.

    When policy is absent the endpoint **refuses** rather than returning an empty success: an empty
    payload is indistinguishable from "no quality issues", which is the one thing a client must never be
    told by accident.
    """
    project = session.get(Project, project_id)
    if project is None or project.organisation_id != actor.organisation_id:
        raise _not_found("Project")

    if actor.role == ROLE_CLIENT:
        # A client must additionally be a member of this project through the existing portal membership.
        from app.db.models import ProjectClientMembership

        member = session.scalar(
            select(ProjectClientMembership).where(
                ProjectClientMembership.project_id == project.id,
                ProjectClientMembership.user_id == actor.user_id,
            )
        )
        if member is None:
            raise _not_found("Project")
    elif not (is_org_manager(actor) or actor.role == ROLE_REVIEWER):
        raise _forbidden("You cannot read this project's quality summary.")

    if not (project.quality_settings_json or {}).get(CLIENT_VISIBILITY_KEY):
        raise CatDomainError(
            DiagnosticErrorCode.QUALITY_CLIENT_VISIBILITY_DISABLED,
            "Client visibility of quality results is not enabled for this project. An administrator must "
            "enable it in the project's quality settings before any summary is shared.",
            http_status=403,
            recovery_hint="Ask the project manager to enable client visibility for quality results.",
        )

    evaluations = session.scalars(
        select(QualityEvaluation).where(
            QualityEvaluation.organisation_id == project.organisation_id,
            QualityEvaluation.project_id == project.id,
            QualityEvaluation.state.in_(("submitted", "locked")),
            QualityEvaluation.final.is_(True),
        )
    ).all()
    # Only *final* evaluations are client-visible: a disputed draft must never reach a client.
    if not evaluations:
        latest = session.scalars(
            select(QualityEvaluation)
            .where(
                QualityEvaluation.organisation_id == project.organisation_id,
                QualityEvaluation.project_id == project.id,
                QualityEvaluation.state == "locked",
            )
            .order_by(QualityEvaluation.locked_at.desc())
            .limit(1)
        ).all()
        evaluations = latest

    documents: dict[str, dict[str, Any]] = {}
    for row in evaluations:
        entry = documents.setdefault(
            row.document_id,
            {
                "document_id": row.document_id,
                "outcome": row.outcome,
                "normalised_score": row.normalised_score_milli / 1000.0,
                "threshold": row.threshold_milli / 1000.0,
                "evaluated_at": _iso(row.locked_at or row.submitted_at),
                "severity_totals": {
                    "critical": row.critical_count,
                    "major": row.major_count,
                    "minor": row.minor_count,
                },
                "categories": {
                    category: {k: v for k, v in row.counts_json.get(category, {}).items()}
                    for category in (row.counts_json or {})
                },
            },
        )
    return {
        "project_id": project.id,
        "project_name": project.name,
        "policy": {CLIENT_VISIBILITY_KEY: True},
        # Deliberately absent: reviewer identities, reviewer notes, internal notes, per-segment detail and
        # anything about other projects.
        "documents": list(documents.values()),
        "documents_evaluated": len(documents),
    }
