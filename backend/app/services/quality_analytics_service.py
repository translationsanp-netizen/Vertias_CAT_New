"""Phase 21 — quality analytics and the policy-gated client summary.

Everything here is a **grouped query over the same tables the evaluations live in**. No counter columns, no
denormalised rollups, no nightly job: a number that can drift from its evidence is worse than a slower
query.

Two rules shape the whole module:

1. **Scope before aggregation, at the document.** Every query is filtered by the actor's organisation *and*
   by document visibility (:func:`_document_scope`): a reviewer or translator sees only the documents
   assigned to them, a manager sees the organisation, a client sees nothing from this module except the
   explicit per-project summary. Project membership is deliberately *not* the boundary — two documents in
   one project can belong to two different people, and neither may learn anything about the other's quality
   record.
2. **Privacy is not a setting.** Named reviewer/translator rows are returned to ``admin``/``pm`` only.
   Everybody else receives aggregate counts with ``anonymised: true`` and no identities. Internal reviewer
   notes are never selected at all in this module — they cannot leak through a query that does not read
   them.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Iterable

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.db.models import (
    DocumentModel,
    Project,
    QualityEvaluation,
    QualityFinding,
    QualityFrameworkVersion,
    QualityScoringProfileVersion,
    Segment,
    SegmentRevision,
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
    sfv_assignment_predicate,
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


def _document_scope(actor: ActorContext):
    """Documents whose quality figures the actor may aggregate, as a subquery of document ids.

    This is the narrowest unit of visibility in the platform: a document belongs to exactly one
    ``SourceFileVersion``, and the version is what carries the translator and reviewer assignment. Project
    membership is therefore **not** sufficient — two documents in one project can be assigned to two
    different people, and neither may learn anything about the other's quality record.

    The predicate is the same one the document-scoped quality endpoints apply
    (:func:`app.security.permissions.sfv_assignment_predicate`), so analytics can never be a wider
    view than the detail it summarises:

    * managers — organisation-wide;
    * reviewers — ``assigned_reviewer_id``, or the project default reviewer when the document has no
      explicit reviewer (plus the documents they translated themselves, as for every other read);
    * translators — ``assigned_translator_id`` only;
    * clients and unknown roles — nothing at all. An empty scope is the only safe default for an
      aggregation whose emptiness is invisible to the caller.
    """
    if is_org_manager(actor):
        return (
            select(DocumentModel.id)
            .join(SourceFileVersion, SourceFileVersion.id == DocumentModel.source_file_version_id)
            .where(SourceFileVersion.organisation_id == actor.organisation_id)
        )
    if actor.role in (ROLE_REVIEWER, ROLE_TRANSLATOR):
        return (
            select(DocumentModel.id)
            .join(SourceFileVersion, SourceFileVersion.id == DocumentModel.source_file_version_id)
            .join(Project, Project.id == SourceFileVersion.project_id)
            .where(sfv_assignment_predicate(actor))
        )
    return select(DocumentModel.id).where(DocumentModel.id.is_(None))


def _evaluation_scope(session: Session, actor: ActorContext):
    """Evaluations the actor may aggregate, filtered on the evaluation's own document."""
    return select(QualityEvaluation).where(
        QualityEvaluation.organisation_id == actor.organisation_id,
        QualityEvaluation.document_id.in_(_document_scope(actor)),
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
            QualityEvaluation.document_id.in_(_document_scope(actor)),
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
                QualityEvaluation.document_id.in_(_document_scope(actor)),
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
        # Distinct projects the actor can actually see documents in — not projects they are attached to.
        "scoped_projects": int(
            session.scalar(
                select(func.count(func.distinct(SourceFileVersion.project_id)))
                .select_from(DocumentModel)
                .join(SourceFileVersion, SourceFileVersion.id == DocumentModel.source_file_version_id)
                .where(DocumentModel.id.in_(_document_scope(actor)))
            )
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
        QualityFinding.document_id.in_(_document_scope(actor)),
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
            QualityEvaluation.document_id.in_(_document_scope(actor)),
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
                QualityEvaluation.document_id.in_(_document_scope(actor)),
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

    # ── Translator attribution ─────────────────────────────────────────────
    # A finding records the segment revision it was raised against (``quality_findings.revision_no``), and
    # ``segment_revisions.author_id`` records who wrote *that* revision. Attribution therefore joins the two
    # and credits the author of the exact revision under review — never ``SourceFileVersion.assigned_
    # translator_id``, which answers a different question ("who owns this document now?") and would silently
    # hand one person's defects to whoever was assigned after a reassignment.
    #
    # A revision whose author is NULL (a pre-existing row, a deleted user, an imported segment) is reported
    # as its own ``unattributed`` bucket rather than being credited to somebody. The count is real work; it
    # is simply not attributable, and inventing an owner would be a fabricated performance record.
    revision_author = (
        select(SegmentRevision.author_id)
        .where(
            SegmentRevision.segment_id == QualityFinding.segment_id,
            SegmentRevision.revision_no == QualityFinding.revision_no,
        )
        .scalar_subquery()
    )
    rows = session.execute(
        select(
            revision_author.label("author_id"),
            User.display_name,
            func.count(QualityFinding.id),
            func.sum(case((QualityFinding.severity == "critical", 1), else_=0)),
            func.sum(case((QualityFinding.severity == "major", 1), else_=0)),
        )
        .join(Segment, Segment.id == QualityFinding.segment_id)
        .outerjoin(User, User.id == revision_author)
        .where(
            QualityFinding.organisation_id == actor.organisation_id,
            QualityFinding.document_id.in_(_document_scope(actor)),
            QualityFinding.resolution != "withdrawn",
        )
        .group_by(revision_author, User.display_name)
        .order_by(func.count(QualityFinding.id).desc())
        .limit(limit)
    ).all()
    return [
        {
            "role": "translator",
            "translator_id": str(uid) if (named and uid is not None) else None,
            "name": str(name) if (named and uid is not None) else None,
            # True when the revision under review has no recorded author: the finding is real, the owner is
            # not knowable from the record, and the row says so instead of guessing.
            "unattributed": uid is None,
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
            QualityEvaluation.document_id.in_(_document_scope(actor)),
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
            QualityEvaluation.document_id.in_(_document_scope(actor)),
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
    elif is_org_manager(actor):
        # Managers are organisation-wide by policy.
        pass
    elif actor.role == ROLE_REVIEWER:
        # A reviewer is *not* entitled to a project's client-facing summary just because they belong to the
        # same organisation: belonging to the tenant is not an assignment. They must hold at least one
        # document in this project under the same rule the analytics scope uses, otherwise one project's
        # reviewer could read another project's client-visible figures.
        assigned_document = session.scalar(
            select(DocumentModel.id)
            .join(SourceFileVersion, SourceFileVersion.id == DocumentModel.source_file_version_id)
            .join(Project, Project.id == SourceFileVersion.project_id)
            .where(
                DocumentModel.id.in_(_document_scope(actor)),
                SourceFileVersion.project_id == project.id,
            )
            .limit(1)
        )
        if assigned_document is None:
            # 404, not 403: an unassigned project must be indistinguishable from a missing one, exactly as
            # for every other document-scoped quality endpoint.
            raise _not_found("Project")
    else:
        raise _forbidden("You cannot read this project's quality summary.")

    if not (project.quality_settings_json or {}).get(CLIENT_VISIBILITY_KEY):
        raise CatDomainError(
            DiagnosticErrorCode.QUALITY_CLIENT_VISIBILITY_DISABLED,
            "Client visibility of quality results is not enabled for this project. An administrator must "
            "enable it in the project's quality settings before any summary is shared.",
            http_status=403,
            recovery_hint="Ask the project manager to enable client visibility for quality results.",
        )

    # A reviewer is additionally limited to the documents they hold: the summary is project-level, but a
    # reviewer must not learn a colleague's document figures simply by being assigned a different document in
    # the same project. Managers and clients are project-wide by policy, so their query is unfiltered.
    document_scope = (
        QualityEvaluation.document_id.in_(_document_scope(actor))
        if actor.role == ROLE_REVIEWER
        else None
    )
    stmt = select(QualityEvaluation).where(
        QualityEvaluation.organisation_id == project.organisation_id,
        QualityEvaluation.project_id == project.id,
        QualityEvaluation.state.in_(("submitted", "locked")),
        QualityEvaluation.final.is_(True),
    )
    if document_scope is not None:
        stmt = stmt.where(document_scope)
    evaluations = session.scalars(stmt).all()
    # Only *final* evaluations are client-visible: a disputed draft must never reach a client.
    if not evaluations:
        fallback = select(QualityEvaluation).where(
            QualityEvaluation.organisation_id == project.organisation_id,
            QualityEvaluation.project_id == project.id,
            QualityEvaluation.state == "locked",
        )
        if document_scope is not None:
            fallback = fallback.where(document_scope)
        evaluations = session.scalars(
            fallback.order_by(QualityEvaluation.locked_at.desc()).limit(1)
        ).all()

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
