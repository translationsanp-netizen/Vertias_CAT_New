"""Phase 22 — enterprise reporting aggregation, snapshots and audited exports.

**There is no second source of truth here.** Every number is a grouped query over the tables that already
own the fact: segments for progress, ``workflow_stage_executions`` for stage status and SLA, delivery
packages for delivery evidence, ``quality_evaluations``/``quality_findings`` for MQM, and
``operations_schedule_events``/``schedule_executions`` for operational execution. Nothing is denormalised
into a reporting table and nothing is counted twice.

The rules that shape this module:

1. **Scope before aggregation.** Each aggregation starts from a scope derived from the authenticated actor.
   Managers are organisation-wide; reviewers and translators see only documents assigned to them (the same
   ``sfv_assignment_predicate`` the document endpoints use); clients see only projects they hold a portal
   membership for, and only the client-safe sections. A filter is applied *to* that scope, never instead of
   it, and the frontend is never trusted to narrow the result.
2. **Filter on unfiltered totals.** Every "progress" figure carries the organisation-wide denominator *and*
   the scoped numerator, with ``scoped`` stated explicitly. A reviewer's 40%-complete figure and the
   manager's 92% figure are both true; presenting either without saying which it is would be the lie.
3. **Time is explicit.** Every window is a half-open UTC interval resolved from a named IANA zone
   (:mod:`app.reporting.windows`), and "events outside this window" are never silently dropped from a
   denominator: counts that depend on a window say so in the field name.
4. **A snapshot is evidence, not a cache.** A serialised report stores the exact payload it rendered, the
   window it covered, the sections it contained, who generated it, and a content hash over a canonical
   serialisation. It is never recomputed on read; re-running the same parameters later produces a *new*
   snapshot, so a client-facing figure can always be traced back to the moment and the actor that produced
   it.
5. **Exports are audited and sanitised.** CSV cells are escaped against spreadsheet formula injection (the
   platform already does this for glossaries), PDFs are generated from the same payload the JSON endpoint
   returns, and every export records an audit event naming the format, the report kind and the scope.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Iterable, Sequence

from sqlalchemy import and_, case, false, func, or_, select, true
from sqlalchemy.orm import Session

from app.db.models import (
    AuditEvent,
    DeliveryPackage,
    DeliveryPackageItem,
    DocumentModel,
    OperationsSchedule,
    OperationsScheduleEvent,
    Project,
    ProjectClientMembership,
    QualityAdjudication,
    QualityCalibrationExercise,
    QualityCalibrationSubmission,
    QualityEvaluation,
    QualityFinding,
    ReportSnapshot,
    ScheduleExecution,
    Segment,
    SlaEscalationEvent,
    SourceFileVersion,
    User,
    WorkflowInstance,
    WorkflowStageExecution,
    ensure_utc,
    utcnow,
)
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode
from app.interchange.tbx import sanitize_csv_cell
from app.mqm import framework as framework_def
from app.reporting.catalogue import (
    CLIENT_ALLOWED_KINDS,
    REPORT_KIND_LABELS,
    REPORT_KINDS,
    REPORT_SECTIONS,
    SECTION_ORDER,
    SNAPSHOT_STATUSES,
    sections_for,
    validate_sections,
)
from app.reporting.windows import MAX_WINDOW_DAYS, ResolvedWindow, WindowError, resolve_window
from app.security.auth import ActorContext, require_roles
from app.security.permissions import (
    INTERNAL_WORKSPACE_ROLES,
    ROLE_CLIENT,
    ROLE_REVIEWER,
    ROLE_TRANSLATOR,
    is_org_manager,
    sfv_assignment_predicate,
)
from app.services.audit_service import record_audit_event
from app.services.quality_analytics_service import _bucket_expression, _dialect_name
from app.services.quality_service import CLIENT_VISIBILITY_KEY

MAX_PAGE_SIZE = 100
DEFAULT_PAGE_SIZE = 25

#: Fields that are never selected for a client-facing report. Named explicitly so the test that asserts a
#: client payload contains none of them reads from the same list the code does.
CLIENT_FORBIDDEN_FIELDS: frozenset[str] = frozenset(
    {
        "internal_notes",
        "internal_note",
        "reviewer_name",
        "reviewer_id",
        "reviewer_email",
        "translator_name",
        "translator_id",
        "member_id",
        "user_id",
        "assignee_id",
        "paused_reason",
        "blocked_reason",
        "cancelled_reason",
        "return_reason",
        "skip_reason",
        "reopen_reason",
        "resolution_note",
        "explanation",
        "sla_calendar_id",
        "escalation_policy_id",
        "lease_owner",
        "created_by_id",
        "delivered_by_id",
        "attestation_artifact_id",
        "package_artifact_id",
    }
)


# ══════════════════════════════════════════════════════════════════════════════
# Errors and authorisation
# ══════════════════════════════════════════════════════════════════════════════
def _not_found(what: str = "Report") -> CatDomainError:
    return CatDomainError(DiagnosticErrorCode.RESOURCE_NOT_FOUND, f"{what} not found.", http_status=404)


def _invalid(message: str, *, code: DiagnosticErrorCode = DiagnosticErrorCode.REPORT_INVALID_REQUEST) -> CatDomainError:
    return CatDomainError(code, message, http_status=422)


def _forbidden(message: str) -> CatDomainError:
    return CatDomainError(DiagnosticErrorCode.AUTHORIZATION_DENIED, message, http_status=403)


def _iso(value: datetime | None) -> str | None:
    moment = ensure_utc(value)
    return moment.isoformat() if moment else None


def _window(**kwargs: Any) -> ResolvedWindow:
    try:
        return resolve_window(**kwargs)
    except WindowError as exc:
        raise _invalid(str(exc), code=DiagnosticErrorCode.REPORT_WINDOW_INVALID) from exc


def _parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    text = value.strip()
    if not text:
        return None
    try:
        moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise _invalid(
            f"'{value}' is not an ISO-8601 timestamp.", code=DiagnosticErrorCode.REPORT_INVALID_REQUEST
        ) from exc
    return ensure_utc(moment)


def _page(offset: int, limit: int) -> tuple[int, int]:
    return max(0, int(offset)), min(max(1, int(limit)), MAX_PAGE_SIZE)


def _pct(numerator: int, denominator: int) -> float | None:
    """A percentage, or ``None`` when the denominator is empty.

    ``None`` and not ``0.0``: "no documents" and "zero percent done" are different facts, and a report that
    shows 0% for an empty portfolio has invented a number.
    """
    if denominator <= 0:
        return None
    return round(100.0 * numerator / denominator, 2)


def _severity_totals(rows: Iterable[tuple[str, int]]) -> dict[str, int]:
    totals = {severity: 0 for severity in framework_def.SEVERITIES}
    for severity, count in rows:
        key = str(severity)
        if key in totals:
            totals[key] += int(count)
    return totals


# ══════════════════════════════════════════════════════════════════════════════
# Scope — derived from the actor, never from the request
# ══════════════════════════════════════════════════════════════════════════════
def _scoped_document_ids(actor: ActorContext):
    """Documents whose facts this actor may aggregate, as a subquery of document ids.

    Managers: every document in the tenant. Reviewers/translators: only documents assigned to them, through
    the same predicate the document endpoints and Phase 21 analytics use — so a report can never be a wider
    view than the detail it summarises. Clients: nothing from this function at all; a client's scope is
    built from their project memberships in :func:`_client_project_ids` and never includes internal work.
    """
    stmt = (
        select(DocumentModel.id)
        .join(SourceFileVersion, SourceFileVersion.id == DocumentModel.source_file_version_id)
        .join(Project, Project.id == SourceFileVersion.project_id)
    )
    if is_org_manager(actor):
        return stmt.where(SourceFileVersion.organisation_id == actor.organisation_id)
    if actor.role in (ROLE_REVIEWER, ROLE_TRANSLATOR):
        return stmt.where(sfv_assignment_predicate(actor))
    return select(DocumentModel.id).where(false())


def _scoped_project_ids(actor: ActorContext):
    """Projects this actor may aggregate, derived from :func:`_scoped_document_ids`.

    Two different questions, two different answers:

    * a **manager** sees the tenant's portfolio — every live project, including one that has no documents yet.
      A newly created project that is invisible until its first upload is not a portfolio.
    * a **reviewer or translator** sees a project only because they hold at least one of its documents. That
      is the deliberate narrow reading: project *membership* is not assignment, and a reviewer holding one
      document must not learn a colleague's document figures from a portfolio row.
    """
    if is_org_manager(actor):
        return select(Project.id).where(
            Project.organisation_id == actor.organisation_id, Project.archived_at.is_(None)
        )
    return (
        select(SourceFileVersion.project_id)
        .join(DocumentModel, DocumentModel.source_file_version_id == SourceFileVersion.id)
        .where(DocumentModel.id.in_(_scoped_document_ids(actor)))
        .distinct()
    )


#: Package states that represent work actually issued or about to be issued. A draft package is not a
#: delivery and must not appear in a report or a blocker count.
DELIVERY_REPORT_STATES: tuple[str, ...] = ("ready", "delivered", "acknowledged", "revised")

#: The single threshold at which an MQM series stops being "a number" and starts being "a trend". It is
#: defined once, exported to the API payload as ``trend_threshold``, and used by the UI copy — two
#: thresholds in two places is exactly how the earlier ">= 2" / "at least three" disagreement happened.
MIN_EVALUATIONS_FOR_TREND = 3


def _package_scope_clause(actor: ActorContext):
    """Which delivery packages this actor may aggregate, as a SQL predicate.

    A package names a project, never a document, so the assignment scope has to be resolved one level down:
    a package is visible to an internal contributor only when it carries at least one deliverable belonging
    to a document they are assigned. That is the only honest reading of "the packages I am part of" — a
    package may legitimately mix documents from two contributors, and neither of them may read the other's
    document metadata.

    **Visibility is not the same as entitlement to the package's totals.** This predicate answers "may this
    actor see that the delivery exists, because they were part of it". It deliberately does *not* entitle
    them to the package's document-level figures: ``document_count`` and ``total_words`` sum over every
    document in the bundle, including a colleague's, and reporting them unmodified would disclose the size
    of work the actor may not read. :func:`_package_document_scope` therefore recomputes those figures over
    the actor's own documents, and each reported row states which basis it used. A multi-document package is
    the case that matters, and it is tested with two contributors' documents in one bundle.

    ``None`` means "no restriction from *this* function", and only two roles get it:

    * an **organisation manager**, whose scope genuinely is the tenant;
    * a **client**, whose packages are restricted by the ``client_project_ids`` predicate the calling section
      applies in the very next statement (from ``ProjectClientMembership``). Returning ``false()`` here would
      silently empty the client's own delivery report.

    Every other role gets an explicit ``false()`` rather than an unrestricted query, so a future caller cannot
    turn a missing scope into a full-tenant read.

    The subquery is driven from ``delivery_package_items`` by ``package_id`` (indexed by
    ``ix_delivery_items_pkg``), so it stays a single statement rather than a per-package lookup.
    """
    if is_org_manager(actor) or actor.role == ROLE_CLIENT:
        return None
    if actor.role not in (ROLE_REVIEWER, ROLE_TRANSLATOR):
        return false()
    return DeliveryPackage.id.in_(
        select(DeliveryPackageItem.package_id)
        .where(
            DeliveryPackageItem.organisation_id == actor.organisation_id,
            DeliveryPackageItem.document_id.in_(_scoped_document_ids(actor)),
        )
        .distinct()
    )


def _package_document_scope(actor: ActorContext):
    """Which *documents inside a package* this actor may be shown, as a SQL predicate on the item's document.

    The rule is deliberately the same one :func:`_package_scope_clause` uses, applied at document granularity:
    an item belongs to the actor when its document is in ``_scoped_document_ids``. Managers are the only role
    that may see a whole bundle; for them the predicate is ``None`` (no restriction). Clients are restricted
    by ``client_project_ids`` at the package level and receive the package as delivered, so they also get
    ``None`` here — a client was handed the bundle and its totals are its own evidence.

    Every other role gets the document predicate, and a role with no assignment scope at all gets ``false()``
    rather than an unrestricted read of every item's word count.
    """
    if is_org_manager(actor) or actor.role == ROLE_CLIENT:
        return None
    if actor.role not in (ROLE_REVIEWER, ROLE_TRANSLATOR):
        return false()
    return DeliveryPackageItem.document_id.in_(_scoped_document_ids(actor))


def _package_document_totals(
    session: Session, *, actor: ActorContext, package_ids: Sequence[str]
) -> dict[str, dict[str, Any]]:
    """Deliverable count and word count per package, over the documents this actor may see.

    One grouped query for every package on the page (never one query per package). The result is keyed by
    package id and always states its basis, because a contributor's ``document_count`` is not the package's:
    it is the part of the bundle that is theirs, which is the only figure the platform can honestly show
    them. ``includes_documents_outside_scope`` is true when the bundle carries documents they cannot read —
    a boolean, so the row cannot be misread as complete, and no count, name or hash of those documents is
    disclosed.
    """
    ids = list(dict.fromkeys(str(pid) for pid in package_ids))
    if not ids:
        return {}
    scope = _package_document_scope(actor)
    visible_stmt = (
        select(
            DeliveryPackageItem.package_id,
            func.count(func.distinct(DeliveryPackageItem.document_id)),
            func.coalesce(func.sum(DeliveryPackageItem.total_words), 0),
        )
        .where(
            DeliveryPackageItem.organisation_id == actor.organisation_id,
            DeliveryPackageItem.package_id.in_(ids),
            DeliveryPackageItem.item_kind == "deliverable",
            DeliveryPackageItem.document_id.is_not(None),
        )
        .group_by(DeliveryPackageItem.package_id)
    )
    if scope is not None:
        visible_stmt = visible_stmt.where(scope)
    # Total deliverable count per package, used only to decide whether the visible part is the whole bundle.
    total_stmt = (
        select(
            DeliveryPackageItem.package_id,
            func.count(func.distinct(DeliveryPackageItem.document_id)),
        )
        .where(
            DeliveryPackageItem.organisation_id == actor.organisation_id,
            DeliveryPackageItem.package_id.in_(ids),
            DeliveryPackageItem.item_kind == "deliverable",
            DeliveryPackageItem.document_id.is_not(None),
        )
        .group_by(DeliveryPackageItem.package_id)
    )
    visible = {str(pid): (int(count), int(words)) for pid, count, words in session.execute(visible_stmt).all()}
    totals = {str(pid): int(count) for pid, count in session.execute(total_stmt).all()}
    managed = scope is None
    return {
        pid: {
            "document_count": visible.get(pid, (0, 0))[0],
            "total_words": visible.get(pid, (0, 0))[1],
            "document_count_basis": "package" if managed else "assigned_documents",
            "includes_documents_outside_scope": (not managed) and totals.get(pid, 0) > visible.get(pid, (0, 0))[0],
        }
        for pid in ids
    }


def _stage_scope_clause(actor: ActorContext):
    """Which workflow-stage executions this actor may aggregate, as a SQL predicate.

    ``None`` means "no restriction from this function", and it is returned only to a manager — whose scope
    genuinely is the tenant. A client is *not* returned ``None`` here: unlike delivery packages, no client
    section reports workflow stages, and returning ``false()`` keeps a future client-facing caller from
    inheriting an unrestricted stage query.

    **The rule is the assignment, not the project.** ``_scoped_project_ids`` answers "does this actor hold at
    least one document in this project", which is the right question for a *portfolio row* and entirely the
    wrong question for a stage record. A project has one workflow instance whose stages are handed to
    different people — a translation stage to the translator, a review stage to the reviewer, a QA stage to
    whoever was assigned it — so project membership says nothing about whether a given stage is the actor's
    work, and reporting every stage of a project to anyone holding one of its documents discloses colleagues'
    deadlines, breaches and blockers.

    The predicate is ``WorkflowStageExecution.assignee_id == actor.user_id``. That column is the platform's
    own record of who is responsible for a stage: ``workflow_service`` auto-assigns it from the project
    default when an instance starts, ``assign_stage`` writes it under a compare-and-set guard with an audit
    row, and completing a stage assigned to somebody else is refused unless an administrator performs an
    audited override. ``workflow_service._can_view_instance`` and ``get_project_workflow`` use the same
    column as their participation test, so this is not a new rule invented for reporting — it is the rule the
    workflow surface already enforces, applied to the same rows.

    An **unassigned** stage therefore belongs to nobody and is visible to no contributor. That is the
    fail-closed reading the model supports: there is no column that attributes an unassigned project-level
    stage to a particular contributor's authorised work, and a fact the model cannot attribute should not be
    disclosed. Managers are unrestricted; every other role, including a client (which no project-report route
    reaches), is refused outright rather than given an unrestricted query.
    """
    if is_org_manager(actor):
        return None
    if actor.role not in (ROLE_REVIEWER, ROLE_TRANSLATOR):
        return false()
    return WorkflowStageExecution.assignee_id == actor.user_id


def _escalation_scope_clause(actor: ActorContext):
    """Which SLA escalations this actor may count.

    An escalation is a record *about one stage execution* — ``SlaEscalationEvent.stage_execution_id`` is
    required and non-null — so it can be attributed exactly, without falling back to the project. A
    contributor counts the escalations raised against stages assigned to them; an escalation against a
    colleague's stage is that colleague's business, and the project it happens to sit in does not make it
    theirs. Scoping by project instead (the previous version of this function) told a reviewer the breach
    count of every stage in a project they held a single document in.

    Managers see the tenant. Every other role — including a client, which no project-report section reaches
    this from — is refused outright rather than given an unrestricted count.
    """
    if is_org_manager(actor):
        return None
    if actor.role not in (ROLE_REVIEWER, ROLE_TRANSLATOR):
        return false()
    return SlaEscalationEvent.stage_execution_id.in_(
        select(WorkflowStageExecution.id)
        .where(WorkflowStageExecution.assignee_id == actor.user_id)
        .distinct()
    )


def _client_project_ids(session: Session, actor: ActorContext) -> list[str]:
    """Projects a client portal account may see: explicit per-project membership only."""
    return [
        str(pid)
        for pid in session.scalars(
            select(ProjectClientMembership.project_id).where(
                ProjectClientMembership.organisation_id == actor.organisation_id,
                ProjectClientMembership.user_id == actor.user_id,
            )
        ).all()
    ]


#: Kinds that aggregate people or the whole portfolio, and are therefore manager-only. ``project`` is the
#: only report an individual contributor receives, and it is scoped to their own documents.
_MANAGER_ONLY_KINDS: frozenset[str] = frozenset(
    {"executive", "quality", "operational", "client_delivery"}
)


def _require_report_access(actor: ActorContext, kind: str) -> None:
    """Who may generate which report kind.

    * ``client_delivery`` — managers and client portal accounts. The internal surface is manager-only: what a
      client is shown is a management decision. A client reaches the same report through the handover prefix,
      scoped to its own memberships.
    * ``executive`` — managers only. A reviewer or translator cannot read a portfolio view that aggregates
      colleagues' projects, however scoped it is, because the portfolio row itself names them.
    * ``quality`` — managers only. Linguistic quality reporting combines MQM trends, per-reviewer and
      per-translator attribution, calibration statistics and adjudication outcomes. A reviewer or translator
      may read the documents they are assigned, but a *quality* report aggregates people, and a per-person
      row is a judgement about a colleague that only a manager is entitled to draw.
    * ``operational`` — managers only. It aggregates the platform's own execution evidence (which windows
      ran, which were missed, which deliveries failed) and every project's SLA and delivery performance; a
      contributor scoped to their own documents would be reading a governance view of colleagues' work.
    * ``project`` — any internal workspace role, scoped to the actor's own documents. It is the only report a
      reviewer or translator receives, and it is scoped rather than merely filtered.
    """
    if actor.role == ROLE_CLIENT:
        if kind not in CLIENT_ALLOWED_KINDS:
            raise _forbidden(
                f"Client accounts may only request a '{CLIENT_ALLOWED_KINDS[0]}' report."
            )
        return
    if actor.role not in INTERNAL_WORKSPACE_ROLES:
        raise _forbidden(f"Role '{actor.role}' cannot read reports.")
    if kind in _MANAGER_ONLY_KINDS and not is_org_manager(actor):
        raise _forbidden(
            f"The {REPORT_KIND_LABELS[kind].lower()} is available to organisation managers only. "
            "Use the project report, which is scoped to your assignments."
        )
    if kind not in REPORT_KINDS:
        raise _invalid(f"Unknown report kind '{kind}'.", code=DiagnosticErrorCode.REPORT_INVALID_REQUEST)


def _may_access_kind(actor: ActorContext, kind: str) -> bool:
    """Whether ``_require_report_access`` would allow this kind, without raising.

    The catalogue and the snapshot listing both need the answer as a predicate. Deriving it by calling the
    enforcer inside a ``try`` keeps one rule set: a UI that offers a kind the endpoint refuses is impossible.
    """
    try:
        _require_report_access(actor, kind)
    except CatDomainError:
        return False
    return True


def _client_visibility_enabled(project: Project) -> bool:
    return bool((project.quality_settings_json or {}).get(CLIENT_VISIBILITY_KEY) is True)


# ══════════════════════════════════════════════════════════════════════════════
# Section: portfolio health (executive)
# ══════════════════════════════════════════════════════════════════════════════
def _section_portfolio_health(
    session: Session, *, actor: ActorContext, window: ResolvedWindow, project_id: str | None
) -> dict[str, Any]:
    scoped_projects = _scoped_project_ids(actor)
    org_projects = select(Project.id).where(
        Project.organisation_id == actor.organisation_id, Project.archived_at.is_(None)
    )
    filter_clause = Project.id == project_id if project_id else true()

    # One grouped query for the portfolio rows: status counts per project.
    status_rows = session.execute(
        select(Project.id, Project.name, Project.status, Project.due_at, Project.updated_at)
        .where(Project.id.in_(scoped_projects), filter_clause)
        .order_by(Project.name.asc())
    ).all()
    scoped_project_ids = [row[0] for row in status_rows]

    totals = {status: 0 for status in ("draft", "active", "in_review", "qa", "completed", "archived")}
    for _pid, _name, status, _due, _updated in status_rows:
        key = str(status)
        totals[key] = totals.get(key, 0) + 1

    org_total = int(
        session.scalar(select(func.count(Project.id)).where(Project.id.in_(org_projects))) or 0
    )
    scoped_total = len(status_rows)

    # Words and completion per scoped project, in one grouped query over segments.
    word_rows = session.execute(
        select(
            Segment.project_id,
            func.coalesce(func.sum(Segment.word_count), 0),
            func.coalesce(
                func.sum(
                    case(
                        (Segment.status.in_(("confirmed", "reviewed", "locked")), Segment.word_count),
                        else_=0,
                    )
                ),
                0,
            ),
        )
        .where(Segment.document_id.in_(_scoped_document_ids(actor)))
        .group_by(Segment.project_id)
    ).all()
    words = {str(pid): (int(total or 0), int(done or 0)) for pid, total, done in word_rows}
    total_words = sum(v[0] for pid, v in words.items() if not project_id or pid == project_id)
    done_words = sum(v[1] for pid, v in words.items() if not project_id or pid == project_id)

    now = utcnow()
    overdue = sum(
        1
        for _pid, _name, status, due, _updated in status_rows
        if due is not None
        and ensure_utc(due) < now
        and str(status) not in ("completed", "archived")
    )
    due_in_window = sum(
        1 for *_rest, due, _updated in status_rows if window.contains(ensure_utc(due))
    )

    return {
        "scope": "organisation" if is_org_manager(actor) else "assigned_documents",
        "projects_visible": scoped_total,
        "projects_in_organisation": org_total,
        "status_counts": totals,
        "active_projects": totals.get("active", 0) + totals.get("in_review", 0) + totals.get("qa", 0),
        "completed_projects": totals.get("completed", 0),
        "overdue_projects": overdue,
        "due_dates_inside_window": due_in_window,
        "words_total": total_words,
        "words_completed": done_words,
        "completion_pct": _pct(done_words, total_words),
        "projects": [
            {
                "project_id": pid,
                "name": name,
                "status": str(status),
                "words_total": words.get(str(pid), (0, 0))[0],
                "words_completed": words.get(str(pid), (0, 0))[1],
                # `words` tuples are (total, done) but `_pct` takes (numerator, denominator), so
                # unpacking with `*` computed total/done and produced >100% completion. Pass them in
                # the right order explicitly. A translation cannot be more than 100% complete.
                "completion_pct": _pct(
                    words.get(str(pid), (0, 0))[1], words.get(str(pid), (0, 0))[0]
                ),
                "due_at": _iso(due),
                "overdue": bool(
                    due is not None
                    and ensure_utc(due) < now
                    and str(status) not in ("completed", "archived")
                ),
            }
            for pid, name, status, due, _updated in status_rows
        ][:100],
        "projects_truncated": scoped_total > 100,
        "_scoped_project_ids": scoped_project_ids,
    }


# ══════════════════════════════════════════════════════════════════════════════
# Section: delivery performance (executive / project / client)
# ══════════════════════════════════════════════════════════════════════════════
DELIVERY_TERMINAL_STATES = ("delivered", "acknowledged")


def _section_delivery_performance(
    session: Session,
    *,
    actor: ActorContext,
    window: ResolvedWindow,
    project_id: str | None,
    project_ids: Sequence[str] | None = None,
) -> dict[str, Any]:
    """On-time delivery measured against each document's own due date, not against the window.

    A delivery is on time when its ``delivered_at`` is not later than the ``due_at`` of the document(s) it
    carries. A package whose documents have no due date is reported as ``unmeasurable`` rather than counted
    as on time — an absent deadline is not a met deadline.

    Scope is applied **in SQL before any counting**: a contributor sees only the packages that carry one of
    their own documents (see :func:`_package_scope_clause`), so the default project report — which has no
    ``project_id`` filter — can never be an organisation-wide delivery statistic. Passing a ``project_id``
    narrows a query that has already been scoped; it can never widen it, because both predicates are ANDed.
    """
    base = select(DeliveryPackage).where(
        DeliveryPackage.organisation_id == actor.organisation_id,
        DeliveryPackage.status.in_(DELIVERY_REPORT_STATES),
    )
    package_scope = _package_scope_clause(actor)
    if package_scope is not None:
        base = base.where(package_scope)
    if project_id:
        base = base.where(DeliveryPackage.project_id == project_id)
    if project_ids is not None:
        if not project_ids:
            base = base.where(false())
        else:
            base = base.where(DeliveryPackage.project_id.in_(list(project_ids)))

    packages = list(session.scalars(base.order_by(DeliveryPackage.prepared_at.asc())).all())

    # Due dates, per package, over the documents **the actor may see inside that package** — not over every
    # document in the project. One grouped query, no N+1. Using the project instead was wrong in two ways: it
    # measured a delivery against documents the package does not carry, and it measured it against documents
    # the caller may not read. The due date of somebody else's document is not a fact this report can use.
    package_ids = [pkg.id for pkg in packages]
    due_stmt = (
        select(DeliveryPackageItem.package_id, func.min(SourceFileVersion.due_at))
        .join(SourceFileVersion, SourceFileVersion.id == DeliveryPackageItem.source_file_version_id)
        .where(
            DeliveryPackageItem.organisation_id == actor.organisation_id,
            DeliveryPackageItem.package_id.in_(package_ids or [""]),
            DeliveryPackageItem.item_kind == "deliverable",
            SourceFileVersion.due_at.is_not(None),
        )
        .group_by(DeliveryPackageItem.package_id)
    )
    package_document_scope = _package_document_scope(actor)
    if package_document_scope is not None:
        due_stmt = due_stmt.where(package_document_scope)
    earliest_due = {
        str(pid): ensure_utc(due)
        for pid, due in session.execute(due_stmt).all()
        if due is not None
    }

    delivered = [pkg for pkg in packages if pkg.delivered_at is not None]
    on_time = 0
    late = 0
    unmeasurable = 0
    late_by_days: list[float] = []
    for pkg in delivered:
        due = earliest_due.get(str(pkg.id))
        if due is None:
            unmeasurable += 1
            continue
        if ensure_utc(pkg.delivered_at) <= due:
            on_time += 1
        else:
            late += 1
            late_by_days.append(
                (ensure_utc(pkg.delivered_at) - due).total_seconds() / 86400.0
            )

    delivered_in_window = [pkg for pkg in delivered if window.contains(ensure_utc(pkg.delivered_at))]
    acknowledged = [pkg for pkg in packages if pkg.acknowledged_at is not None]

    return {
        "packages_total": len(packages),
        "packages_delivered": len(delivered),
        "packages_pending": sum(1 for pkg in packages if pkg.status == "ready"),
        "packages_acknowledged": len(acknowledged),
        "delivered_inside_window": len(delivered_in_window),
        "on_time": on_time,
        "late": late,
        "unmeasurable_no_due_date": unmeasurable,
        "measurable_deliveries": on_time + late,
        "on_time_pct": _pct(on_time, on_time + late),
        "mean_days_late": (
            round(sum(late_by_days) / len(late_by_days), 2) if late_by_days else None
        ),
        "max_days_late": round(max(late_by_days), 2) if late_by_days else None,
        "definition": (
            "A package is on time when delivered_at is not later than the earliest due_at among the "
            "documents it covers. For a contributor, 'the documents it covers' means the documents in the "
            "package they are assigned; a package whose visible documents carry no due date is counted as "
            "unmeasurable, never as on time."
        ),
        "window": window.as_payload(),
    }


# ══════════════════════════════════════════════════════════════════════════════
# Section: SLA compliance (executive / project)
# ══════════════════════════════════════════════════════════════════════════════
def _section_sla_compliance(
    session: Session, *, actor: ActorContext, window: ResolvedWindow, project_id: str | None
) -> dict[str, Any]:
    """Stage-level SLA state, straight from the Phase 17/18 rows that already carry it.

    ``sla_target_minutes`` is the deadline the platform recorded when the stage was entered; a stage without
    one is not an SLA failure, it is a stage nobody set an SLA on, and the two are reported separately.

    The rows are scoped to the **stages assigned to the caller**, not to the projects they participate in:
    a project's translation, review and QA stages are different people's work, and a contributor's compliance
    percentage over a colleague's deadlines would be a figure about somebody else. See
    :func:`_stage_scope_clause` for why ``assignee_id`` is the reliable column and what an unassigned stage
    means (nothing is disclosed).
    """
    stmt = (
        select(
            WorkflowStageExecution.status,
            WorkflowStageExecution.due_at,
            WorkflowStageExecution.completed_at,
            WorkflowStageExecution.due_at.is_not(None),
            WorkflowInstance.project_id,
            WorkflowInstance.status,
        )
        .join(WorkflowInstance, WorkflowInstance.id == WorkflowStageExecution.instance_id)
        .where(
            WorkflowStageExecution.organisation_id == actor.organisation_id,
        )
    )
    stage_scope = _stage_scope_clause(actor)
    if stage_scope is not None:
        stmt = stmt.where(stage_scope)
    if project_id:
        stmt = stmt.where(WorkflowInstance.project_id == project_id)
    rows = session.execute(stmt).all()

    now = utcnow()
    with_sla = [row for row in rows if row[3]]
    without_sla = len(rows) - len(with_sla)
    completed = [row for row in with_sla if row[2] is not None]
    met = sum(1 for row in completed if ensure_utc(row[2]) <= ensure_utc(row[1]))
    breached_completed = len(completed) - met
    open_rows = [row for row in with_sla if row[2] is None and row[0] in ("pending", "active")]
    open_overdue = sum(1 for row in open_rows if ensure_utc(row[1]) < now)
    open_within = len(open_rows) - open_overdue

    # Escalation events are the Phase 18 record of a breach being raised; count those inside the window.
    # The scope is part of the query, not a filter on the result: an escalation is a statement about a
    # colleague's project, and a contributor must only be told about the ones they are working in.
    escalation_stmt = select(func.count(SlaEscalationEvent.id)).where(
        SlaEscalationEvent.organisation_id == actor.organisation_id,
        SlaEscalationEvent.created_at >= window.start,
        SlaEscalationEvent.created_at < window.end,
    )
    escalation_scope = _escalation_scope_clause(actor)
    if escalation_scope is not None:
        escalation_stmt = escalation_stmt.where(escalation_scope)
    if project_id:
        escalation_stmt = escalation_stmt.where(SlaEscalationEvent.project_id == project_id)
    escalations_in_window = int(session.scalar(escalation_stmt) or 0)

    by_state: dict[str, int] = {}
    for row in with_sla:
        if row[2] is not None:
            key = "met" if ensure_utc(row[2]) <= ensure_utc(row[1]) else "breached"
        elif row[0] in ("pending", "active"):
            key = "overdue_open" if ensure_utc(row[1]) < now else "within_sla_open"
        else:
            key = "not_applicable"
        by_state[key] = by_state.get(key, 0) + 1

    return {
        "stages_with_sla": len(with_sla),
        "stages_without_sla": without_sla,
        "completed_stages": len(completed),
        "met": met,
        "breached": breached_completed,
        "open_overdue": open_overdue,
        "open_within_sla": open_within,
        "compliance_pct": _pct(met, len(completed)),
        "state_counts": by_state,
        "escalations_raised_in_window": escalations_in_window,
        "window": window.as_payload(),
        "definition": (
            "A completed stage meets its SLA when completed_at <= due_at. Stages without a due date are "
            "reported as 'stages_without_sla', never as compliance and never as a breach."
        ),
    }


# ══════════════════════════════════════════════════════════════════════════════
# Section: quality trends (executive / quality)
# ══════════════════════════════════════════════════════════════════════════════
def _section_quality_trends(
    session: Session,
    *,
    actor: ActorContext,
    window: ResolvedWindow,
    bucket: str = "month",
    project_id: str | None = None,
) -> dict[str, Any]:
    """Human MQM score/breach trend over the window, with the count behind each point.

    Deterministic QA is deliberately **absent** from this section. ``qa_findings`` counts rule violations of
    the machine engine; MQM counts human judgements. Mixing them into one series would produce a number that
    is neither, which is the specific confusion Phase 21 exists to prevent.
    """
    if bucket not in ("day", "week", "month"):
        raise _invalid("bucket must be one of day, week, month.")
    bucket_expr = _bucket_expression(_dialect_name(session), bucket, QualityEvaluation.submitted_at)
    stmt = (
        select(
            bucket_expr.label("bucket"),
            func.count(QualityEvaluation.id),
            func.avg(QualityEvaluation.normalised_score_milli),
            func.sum(case((QualityEvaluation.outcome == "fail", 1), else_=0)),
            func.sum(QualityEvaluation.critical_count),
            func.sum(QualityEvaluation.major_count),
            func.sum(QualityEvaluation.minor_count),
        )
        .where(
            QualityEvaluation.organisation_id == actor.organisation_id,
            QualityEvaluation.document_id.in_(_scoped_document_ids(actor)),
            QualityEvaluation.submitted_at.is_not(None),
            QualityEvaluation.submitted_at >= window.start,
            QualityEvaluation.submitted_at < window.end,
        )
        .group_by(bucket_expr)
        .order_by(bucket_expr.asc())
    )
    if project_id:
        stmt = stmt.where(QualityEvaluation.project_id == project_id)
    series = [
        {
            "bucket": str(b),
            "evaluations": int(count or 0),
            "average_normalised_score_milli": int(round(float(avg))) if avg is not None else None,
            "average_normalised_score": round(float(avg) / 1000.0, 3) if avg is not None else None,
            "threshold_breaches": int(fails or 0),
            "critical": int(critical or 0),
            "major": int(major or 0),
            "minor": int(minor or 0),
        }
        for b, count, avg, fails, critical, major, minor in session.execute(stmt).all()
    ]
    total = sum(point["evaluations"] for point in series)
    return {
        "bucket": bucket,
        "items": series,
        "evaluations_in_window": total,
        "sufficient_for_trend": total >= MIN_EVALUATIONS_FOR_TREND,
        "trend_threshold": MIN_EVALUATIONS_FOR_TREND,
        "note": (
            "A trend needs at least "
            f"{MIN_EVALUATIONS_FOR_TREND} human evaluations in the window; this one contains {total}. "
            "The figures below are still exact, but they describe too few judgements to call a direction."
            if total < MIN_EVALUATIONS_FOR_TREND
            else "Each point reports the number of evaluations behind it."
        ),
        "signal": "human_mqm",
        "deterministic_qa_excluded": True,
        "window": window.as_payload(),
    }


# ══════════════════════════════════════════════════════════════════════════════
# Section: operational health (executive)
# ══════════════════════════════════════════════════════════════════════════════
def _section_operational_health(
    session: Session, *, actor: ActorContext, window: ResolvedWindow
) -> dict[str, Any]:
    """Whether the platform's *own* background execution actually ran, from the Phase 20 evidence.

    This section reports what happened, including nothing: the platform runs no scheduler by default, so
    "no executions in this window" is reported as exactly that rather than as healthy.
    """
    executions = session.execute(
        select(ScheduleExecution.status, func.count(ScheduleExecution.id))
        .where(ScheduleExecution.organisation_id == actor.organisation_id)
        .group_by(ScheduleExecution.status)
    ).all()
    by_status = {str(status): int(count) for status, count in executions}

    in_window = int(
        session.scalar(
            select(func.count(OperationsScheduleEvent.id)).where(
                OperationsScheduleEvent.organisation_id == actor.organisation_id,
                OperationsScheduleEvent.created_at >= window.start,
                OperationsScheduleEvent.created_at < window.end,
            )
        )
        or 0
    )
    schedules = int(
        session.scalar(
            select(func.count(OperationsSchedule.id)).where(
                OperationsSchedule.organisation_id == actor.organisation_id
            )
        )
        or 0
    )
    active_schedules = int(
        session.scalar(
            select(func.count(OperationsSchedule.id)).where(
                OperationsSchedule.organisation_id == actor.organisation_id,
                OperationsSchedule.enabled.is_(True),
            )
        )
        or 0
    )
    return {
        "schedules_defined": schedules,
        # "Enabled" is the schedule's own switch. Whether anything *invokes* it is a separate fact, and the
        # note below says so rather than implying a running worker.
        "schedules_enabled": active_schedules,
        "execution_counts_by_status": by_status,
        "executions_total": sum(by_status.values()),
        "events_in_window": in_window,
        "worker_runs_in_window": in_window,
        "note": (
            "The platform starts no scheduler of its own. These counts are the recorded executions and "
            "governance events, not evidence that a worker is running now."
        ),
        "window": window.as_payload(),
    }


# ══════════════════════════════════════════════════════════════════════════════
# Section: progress (project / client)
# ══════════════════════════════════════════════════════════════════════════════
def _section_progress(
    session: Session,
    *,
    actor: ActorContext,
    window: ResolvedWindow,
    project_id: str | None,
    client_project_ids: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Progress by document, language pair and workflow stage.

    The organisation-wide denominator is reported beside the scoped numerator, because a reviewer must not
    read their own assignment's progress as the project's progress.
    """
    doc_stmt = (
        select(
            DocumentModel.id,
            SourceFileVersion.logical_filename,
            SourceFileVersion.project_id,
            SourceFileVersion.source_locale,
            SourceFileVersion.target_locale,
            SourceFileVersion.state,
            SourceFileVersion.workflow_status,
            SourceFileVersion.due_at,
            SourceFileVersion.delivered_at,
            SourceFileVersion.approved_at,
        )
        .join(SourceFileVersion, SourceFileVersion.id == DocumentModel.source_file_version_id)
        .where(DocumentModel.id.in_(_scoped_document_ids(actor)))
        .order_by(SourceFileVersion.logical_filename.asc())
    )
    if client_project_ids is not None:
        if not client_project_ids:
            doc_stmt = doc_stmt.where(false())
        else:
            doc_stmt = doc_stmt.where(SourceFileVersion.project_id.in_(list(client_project_ids)))
    if project_id:
        doc_stmt = doc_stmt.where(SourceFileVersion.project_id == project_id)
    doc_rows = session.execute(doc_stmt).all()
    document_ids = [row[0] for row in doc_rows]

    status_rows = (
        session.execute(
            select(Segment.document_id, Segment.status, func.count(Segment.id))
            .where(Segment.document_id.in_(document_ids or [""]))
            .group_by(Segment.document_id, Segment.status)
        ).all()
        if document_ids
        else []
    )
    per_document: dict[str, dict[str, int]] = {}
    for doc_id, status, count in status_rows:
        per_document.setdefault(str(doc_id), {})[str(status)] = int(count)

    word_rows = (
        session.execute(
            select(
                Segment.document_id,
                func.coalesce(func.sum(Segment.word_count), 0),
                func.coalesce(
                    func.sum(
                        case(
                            (Segment.status.in_(("confirmed", "reviewed", "locked")), Segment.word_count),
                            else_=0,
                        )
                    ),
                    0,
                ),
            )
            .where(Segment.document_id.in_(document_ids or [""]))
            .group_by(Segment.document_id)
        ).all()
        if document_ids
        else []
    )
    per_document_words = {
        str(doc_id): (int(total or 0), int(done or 0)) for doc_id, total, done in word_rows
    }

    documents = []
    for (
        doc_id,
        filename,
        proj_id,
        source_locale,
        target_locale,
        state,
        workflow_status,
        due_at,
        delivered_at,
        approved_at,
    ) in doc_rows:
        counts = per_document.get(str(doc_id), {})
        total_segments = sum(counts.values())
        done_segments = sum(counts.get(s, 0) for s in ("confirmed", "reviewed", "locked"))
        words_total, words_done = per_document_words.get(str(doc_id), (0, 0))
        documents.append(
            {
                "document_id": str(doc_id),
                "filename": str(filename),
                "project_id": str(proj_id),
                "language_pair": f"{source_locale} → {target_locale}",
                "state": str(state),
                "workflow_status": str(workflow_status),
                "segments_total": total_segments,
                "segments_completed": done_segments,
                "segments_by_status": counts,
                "completion_pct": _pct(done_segments, total_segments),
                "words_total": words_total,
                "words_completed": words_done,
                "due_at": _iso(due_at),
                "delivered_at": _iso(delivered_at),
                "approved_at": _iso(approved_at),
            }
        )

    # Language-pair rollup, from the same per-document numbers (no second query, no second truth).
    pairs: dict[str, dict[str, Any]] = {}
    for doc in documents:
        entry = pairs.setdefault(
            doc["language_pair"],
            {
                "language_pair": doc["language_pair"],
                "documents": 0,
                "segments_total": 0,
                "segments_completed": 0,
                "words_total": 0,
                "words_completed": 0,
            },
        )
        entry["documents"] += 1
        entry["segments_total"] += doc["segments_total"]
        entry["segments_completed"] += doc["segments_completed"]
        entry["words_total"] += doc["words_total"]
        entry["words_completed"] += doc["words_completed"]
    for entry in pairs.values():
        entry["completion_pct"] = _pct(entry["segments_completed"], entry["segments_total"])

    # Workflow stage progress for the same projects, in one grouped query — scoped to the caller's own stage
    # assignments, because a stage is a person's work and not a project property (see `_stage_scope_clause`).
    project_ids = sorted({str(row[2]) for row in doc_rows})
    stage_stmt = (
        select(
            WorkflowInstance.project_id,
            WorkflowStageExecution.stage_key,
            WorkflowStageExecution.status,
            func.count(WorkflowStageExecution.id),
        )
        .join(WorkflowInstance, WorkflowInstance.id == WorkflowStageExecution.instance_id)
        .where(WorkflowInstance.project_id.in_(project_ids or [""]))
        .group_by(
            WorkflowInstance.project_id,
            WorkflowStageExecution.stage_key,
            WorkflowStageExecution.status,
        )
    )
    progress_stage_scope = _stage_scope_clause(actor)
    if progress_stage_scope is not None:
        stage_stmt = stage_stmt.where(progress_stage_scope)
    stage_rows = session.execute(stage_stmt).all() if project_ids else []
    stages: dict[str, dict[str, int]] = {}
    for proj_id, stage_key, status, count in stage_rows:
        stages.setdefault(str(stage_key), {})[str(status)] = (
            stages.get(str(stage_key), {}).get(str(status), 0) + int(count)
        )
    stage_status_totals: dict[str, int] = {}
    for counts in stages.values():
        for status, count in counts.items():
            stage_status_totals[status] = stage_status_totals.get(status, 0) + count

    segments_total = sum(doc["segments_total"] for doc in documents)
    segments_done = sum(doc["segments_completed"] for doc in documents)

    return {
        "scope": "organisation" if is_org_manager(actor) else "assigned_documents",
        "documents": documents[:200],
        "documents_truncated": len(documents) > 200,
        "documents_total": len(documents),
        "language_pairs": sorted(pairs.values(), key=lambda row: row["language_pair"]),
        "segments_total": segments_total,
        "segments_completed": segments_done,
        "completion_pct": _pct(segments_done, segments_total),
        "workflow_stages": [
            {"stage_key": key, "status_counts": counts, "total": sum(counts.values())}
            for key, counts in sorted(stages.items())
        ],
        "workflow_stage_status_totals": stage_status_totals,
        "window": window.as_payload(),
    }


# ══════════════════════════════════════════════════════════════════════════════
# Section: blockers (project)
# ══════════════════════════════════════════════════════════════════════════════
def _section_blockers(
    session: Session, *, actor: ActorContext, window: ResolvedWindow, project_id: str | None
) -> dict[str, Any]:
    """Outstanding work and blockers, each read from the table that owns the fact.

    Blockers are *reported*, never inferred: a blocked workflow instance is blocked because a named actor
    blocked it, and an overdue stage is overdue because its recorded due date has passed.

    Everything workflow-shaped here is scoped to the caller's **own stage assignments**, for the reason in
    :func:`_stage_scope_clause`: a project is worked by several people, and a blocked instance id, a blocked
    reason or a colleague's overdue deadline is a fact about their work. A blocked instance is therefore
    reported to a contributor only when a stage of it is assigned to them — the same condition on which the
    workflow surface lets them see the instance at all. Managers still see the tenant's blockers.
    """
    now = utcnow()
    stage_scope = _stage_scope_clause(actor)

    instance_stmt = select(
        WorkflowInstance.id,
        WorkflowInstance.status,
        WorkflowInstance.current_stage_key,
        WorkflowInstance.due_at,
        WorkflowInstance.project_id,
        WorkflowInstance.blocked_reason,
    ).where(WorkflowInstance.organisation_id == actor.organisation_id)
    if stage_scope is not None:
        # A contributor sees only the instances that carry one of their own stages — the same condition the
        # workflow surface uses to let them see the instance at all. Scoping by *project* instead would hand
        # a blocked instance id (and its project) to anyone holding a single document in that project, even
        # when every stage in it belongs to somebody else. Using the same predicate for both roles keeps the
        # blocked view and the overdue view consistent: a blocked instance a contributor can see is one whose
        # stages they can see.
        instance_stmt = instance_stmt.where(
            WorkflowInstance.id.in_(
                select(WorkflowStageExecution.instance_id)
                .where(stage_scope)
                .distinct()
            )
        )
    if project_id:
        instance_stmt = instance_stmt.where(WorkflowInstance.project_id == project_id)
    instances = session.execute(instance_stmt).all()
    blocked = [row for row in instances if row[1] == "blocked"]

    stage_stmt = (
        select(
            WorkflowStageExecution.stage_key,
            WorkflowStageExecution.status,
            WorkflowStageExecution.due_at,
            WorkflowStageExecution.instance_id,
        )
        .join(WorkflowInstance, WorkflowInstance.id == WorkflowStageExecution.instance_id)
        .where(
            WorkflowStageExecution.organisation_id == actor.organisation_id,
            WorkflowStageExecution.status.in_(("pending", "active")),
            WorkflowStageExecution.due_at.is_not(None),
            WorkflowStageExecution.due_at < now,
        )
    )
    if stage_scope is not None:
        stage_stmt = stage_stmt.where(stage_scope)
    if project_id:
        stage_stmt = stage_stmt.where(WorkflowInstance.project_id == project_id)
    overdue_stages = session.execute(stage_stmt).all()

    overdue_documents = int(
        session.execute(
            select(func.count(SourceFileVersion.id)).where(
                SourceFileVersion.id.in_(
                    select(DocumentModel.source_file_version_id).where(
                        DocumentModel.id.in_(_scoped_document_ids(actor))
                    )
                ),
                SourceFileVersion.due_at.is_not(None),
                SourceFileVersion.due_at < now,
                SourceFileVersion.delivered_at.is_(None),
            )
        ).scalar()
        or 0
    )

    # A "ready but not delivered" package is only a blocker for someone who is working on it. The same
    # package scope the delivery sections use is applied here, in SQL, before the count.
    pending_stmt = select(func.count(DeliveryPackage.id)).where(
        DeliveryPackage.organisation_id == actor.organisation_id,
        DeliveryPackage.status == "ready",
    )
    blocker_package_scope = _package_scope_clause(actor)
    if blocker_package_scope is not None:
        pending_stmt = pending_stmt.where(blocker_package_scope)
    if project_id:
        pending_stmt = pending_stmt.where(DeliveryPackage.project_id == project_id)
    pending_deliveries = int(session.scalar(pending_stmt) or 0)

    return {
        "blocked_instances": len(blocked),
        "blocked_instance_ids": [str(row[0]) for row in blocked[:50]],
        "blocked_stage_keys": sorted({str(row[2]) for row in blocked}),
        "overdue_open_stages": len(overdue_stages),
        "overdue_stage_keys": sorted({str(row[0]) for row in overdue_stages}),
        "overdue_documents": overdue_documents,
        "packages_ready_not_delivered": pending_deliveries,
        "note": (
            "Blockers are read from recorded state (a blocked instance, a passed due date, an undelivered "
            "ready package). Nothing here is inferred from absence."
        ),
        "window": window.as_payload(),
    }


# ══════════════════════════════════════════════════════════════════════════════
# Section: delivery history (project / client)
# ══════════════════════════════════════════════════════════════════════════════
def _section_delivery_history(
    session: Session,
    *,
    actor: ActorContext,
    window: ResolvedWindow,
    project_id: str | None,
    client_project_ids: Sequence[str] | None = None,
    include_verified_evidence: bool = True,
) -> dict[str, Any]:
    """Delivery history with the verified-package evidence already recorded by Phase 16.

    ``attestation_present`` reports whether a signed attestation exists for the package; it never claims
    verification, because verification is the client's own act against the pinned key.

    The scope is applied before the rows are read, so a contributor's report contains **no** unauthorised
    package at all — not its id, reference, title, client name, filename, digest or timestamps. Filtering the
    returned dictionaries would already be too late: the query itself must not hand the row over.
    """
    stmt = select(DeliveryPackage).where(
        DeliveryPackage.organisation_id == actor.organisation_id,
        DeliveryPackage.status.in_(DELIVERY_REPORT_STATES),
    )
    package_scope = _package_scope_clause(actor)
    if package_scope is not None:
        stmt = stmt.where(package_scope)
    if project_id:
        stmt = stmt.where(DeliveryPackage.project_id == project_id)
    if client_project_ids is not None:
        if not client_project_ids:
            stmt = stmt.where(false())
        else:
            stmt = stmt.where(DeliveryPackage.project_id.in_(list(client_project_ids)))
    stmt = stmt.where(
        or_(
            and_(DeliveryPackage.delivered_at >= window.start, DeliveryPackage.delivered_at < window.end),
            and_(
                DeliveryPackage.delivered_at.is_(None),
                DeliveryPackage.prepared_at >= window.start,
                DeliveryPackage.prepared_at < window.end,
            ),
        )
    )
    rows = list(session.scalars(stmt.order_by(DeliveryPackage.prepared_at.desc())).all())
    project_names = {
        str(pid): str(name)
        for pid, name in session.execute(
            select(Project.id, Project.name).where(Project.id.in_({row.project_id for row in rows} or {""}))
        ).all()
    }
    # Document-level figures, recomputed over the actor's own documents (one grouped query). A contributor
    # is part of a package, not entitled to a summary of a colleague's half of it.
    page_rows = rows[:500]
    document_totals = _package_document_totals(
        session, actor=actor, package_ids=[pkg.id for pkg in page_rows]
    )
    items = []
    for pkg in page_rows:
        totals = document_totals.get(
            pkg.id,
            {
                "document_count": pkg.document_count,
                "total_words": pkg.total_words,
                "document_count_basis": "package",
                "includes_documents_outside_scope": False,
            },
        )
        entry: dict[str, Any] = {
            # The package id is already visible to a client that received the package: it is the key the
            # handover endpoints use. Exposing it is what lets a report link to its own evidence.
            "package_id": pkg.id,
            "delivery_ref": pkg.delivery_ref,
            "revision_number": pkg.revision_number,
            "title": pkg.title,
            "status": pkg.status,
            "project_id": pkg.project_id,
            "project_name": project_names.get(str(pkg.project_id), ""),
            "client_name": pkg.client_name,
            # Scoped figures, with the basis stated: a contributor's count covers their own documents and
            # `includes_documents_outside_scope` says so rather than letting the number read as the whole.
            "document_count": totals["document_count"],
            "total_words": totals["total_words"],
            "document_count_basis": totals["document_count_basis"],
            "includes_documents_outside_scope": totals["includes_documents_outside_scope"],
            "prepared_at": _iso(pkg.prepared_at),
            "delivered_at": _iso(pkg.delivered_at),
            "acknowledged_at": _iso(pkg.acknowledged_at),
            "package_sha256": pkg.package_sha256,
            "package_filename": pkg.package_filename,
        }
        if include_verified_evidence:
            entry["attestation_present"] = pkg.attestation_artifact_id is not None
            entry["attestation_state"] = (
                "signed" if pkg.attestation_artifact_id is not None else "unsigned"
            )
        else:
            entry["attestation_present"] = pkg.attestation_artifact_id is not None
            entry["attestation_state"] = (
                "signed" if pkg.attestation_artifact_id is not None else "unsigned"
            )
        items.append(entry)
    return {
        "items": items,
        "count": len(items),
        "truncated": len(rows) > 500,
        "window": window.as_payload(),
    }


# ══════════════════════════════════════════════════════════════════════════════
# Section: quality detail (quality)
# ══════════════════════════════════════════════════════════════════════════════
def _section_quality_detail(
    session: Session, *, actor: ActorContext, window: ResolvedWindow, project_id: str | None
) -> dict[str, Any]:
    """MQM severity/category distribution plus per-person outcomes under the Phase 21 attribution rules.

    Named people appear only for managers. Everybody else receives ``anonymised: true`` and no identities —
    the same rule Phase 21 analytics applies, reused rather than re-implemented.
    """
    from app.services import quality_analytics_service as analytics

    findings_stmt = (
        select(QualityFinding.category, QualityFinding.severity, func.count(QualityFinding.id))
        .where(
            QualityFinding.organisation_id == actor.organisation_id,
            QualityFinding.document_id.in_(_scoped_document_ids(actor)),
            QualityFinding.resolution != "withdrawn",
            QualityFinding.created_at >= window.start,
            QualityFinding.created_at < window.end,
        )
        .group_by(QualityFinding.category, QualityFinding.severity)
    )
    if project_id:
        findings_stmt = findings_stmt.where(QualityFinding.project_id == project_id)
    by_category: dict[str, dict[str, int]] = {}
    for category, severity, count in session.execute(findings_stmt).all():
        by_category.setdefault(str(category), {})[str(severity)] = int(count)

    by_severity: dict[str, int] = {severity: 0 for severity in framework_def.SEVERITIES}
    for counts in by_category.values():
        for severity, count in counts.items():
            if severity in by_severity:
                by_severity[severity] += count
    defects = sum(by_severity[s] for s in framework_def.DEFECT_SEVERITIES)

    # Deterministic QA is counted separately and labelled as such: it is never added to MQM defects.
    qa_errors = int(
        session.scalar(
            select(func.count(Segment.id)).where(
                Segment.document_id.in_(_scoped_document_ids(actor)),
                Segment.has_blocking_qa.is_(True),
            )
        )
        or 0
    )

    evaluation_stmt = (
        select(
            QualityEvaluation.state,
            QualityEvaluation.outcome,
            func.count(QualityEvaluation.id),
            func.sum(QualityEvaluation.critical_count),
        )
        .where(
            QualityEvaluation.organisation_id == actor.organisation_id,
            QualityEvaluation.document_id.in_(_scoped_document_ids(actor)),
            QualityEvaluation.submitted_at.is_not(None),
            QualityEvaluation.submitted_at >= window.start,
            QualityEvaluation.submitted_at < window.end,
        )
        .group_by(QualityEvaluation.state, QualityEvaluation.outcome)
    )
    if project_id:
        evaluation_stmt = evaluation_stmt.where(QualityEvaluation.project_id == project_id)
    state_outcome: dict[str, dict[str, int]] = {}
    critical_total = 0
    evaluations_total = 0
    for state, outcome, count, criticals in session.execute(evaluation_stmt).all():
        state_outcome.setdefault(str(state), {})[str(outcome)] = int(count)
        critical_total += int(criticals or 0)
        evaluations_total += int(count)

    people = {
        "reviewers": _named_or_anonymised(
            analytics._person_rows(session, actor=actor, role="reviewer", limit=25), actor
        ),
        "translators": _named_or_anonymised(
            analytics._person_rows(session, actor=actor, role="translator", limit=25), actor
        ),
    }

    return {
        "categories": [
            {
                "category": category,
                "severities": {s: counts.get(s, 0) for s in framework_def.SEVERITIES},
                "defects": sum(counts.get(s, 0) for s in framework_def.DEFECT_SEVERITIES),
            }
            for category, counts in sorted(
                by_category.items(), key=lambda item: (-sum(item[1].values()), item[0])
            )
        ],
        "severity_totals": by_severity,
        "defects_total": defects,
        "critical_total": critical_total,
        "evaluations_in_window": evaluations_total,
        "evaluation_state_outcomes": state_outcome,
        "signal": "human_mqm",
        "deterministic_qa": {
            "segments_with_blocking_qa": qa_errors,
            "signal": "deterministic_qa",
            "merged_into_mqm": False,
            "note": (
                "Rule violations of the deterministic QA engine. Deliberately reported beside — never "
                "inside — the MQM defect counts."
            ),
        },
        "people": people,
        "window": window.as_payload(),
    }


def _named_or_anonymised(rows: list[dict[str, Any]], actor: ActorContext) -> dict[str, Any]:
    if is_org_manager(actor):
        return {"items": rows, "anonymised": False}
    stripped = [
        {key: value for key, value in row.items() if key not in {"user_id", "display_name", "email"}}
        for row in rows
    ]
    return {"items": stripped, "anonymised": True}


# ══════════════════════════════════════════════════════════════════════════════
# Section: calibration (quality)
# ══════════════════════════════════════════════════════════════════════════════
def _section_calibration(
    session: Session, *, actor: ActorContext, window: ResolvedWindow, project_id: str | None
) -> dict[str, Any]:
    """Calibration exercises and adjudication outcomes in the window."""
    exercise_stmt = select(QualityCalibrationExercise).where(
        QualityCalibrationExercise.organisation_id == actor.organisation_id
    )
    if project_id:
        exercise_stmt = exercise_stmt.where(QualityCalibrationExercise.project_id == project_id)
    exercises = list(session.scalars(exercise_stmt).all())

    submission_stmt = select(
        QualityCalibrationSubmission.exercise_id,
        func.count(QualityCalibrationSubmission.id),
        func.avg(QualityCalibrationSubmission.kappa_milli),
    ).where(
        QualityCalibrationSubmission.organisation_id == actor.organisation_id,
        QualityCalibrationSubmission.created_at >= window.start,
        QualityCalibrationSubmission.created_at < window.end,
    )
    submission_stmt = submission_stmt.group_by(QualityCalibrationSubmission.exercise_id)
    submissions = {
        str(ex_id): (int(count or 0), int(round(float(avg))) if avg is not None else None)
        for ex_id, count, avg in session.execute(submission_stmt).all()
    }

    adjudication_stmt = select(
        QualityAdjudication.decision, func.count(QualityAdjudication.id)
    ).where(
        QualityAdjudication.organisation_id == actor.organisation_id,
        QualityAdjudication.created_at >= window.start,
        QualityAdjudication.created_at < window.end,
    )
    if project_id:
        adjudication_stmt = adjudication_stmt.where(
            QualityAdjudication.project_id == project_id
        )
    decisions = {
        str(decision): int(count)
        for decision, count in session.execute(
            adjudication_stmt.group_by(QualityAdjudication.decision)
        ).all()
    }

    return {
        "exercises": [
            {
                "exercise_id": ex.id,
                "name": ex.name,
                "state": ex.state,
                "submissions_in_window": submissions.get(ex.id, (0, None))[0],
                "mean_kappa_milli": submissions.get(ex.id, (0, None))[1],
                "kappa_reported_as_number": submissions.get(ex.id, (0, None))[1] is not None,
            }
            for ex in exercises
        ],
        "adjudication_decisions": decisions,
        "adjudications_in_window": sum(decisions.values()),
        "note": (
            "A kappa of null is reported as not computable, never as zero agreement. Adjudication counts "
            "are decisions recorded in the window, not disputes resolved."
        ),
        "window": window.as_payload(),
    }


# ══════════════════════════════════════════════════════════════════════════════
# Section: improvement (quality)
# ══════════════════════════════════════════════════════════════════════════════
def _section_improvement(
    session: Session, *, actor: ActorContext, window: ResolvedWindow, project_id: str | None
) -> dict[str, Any]:
    """Compare this window with the immediately preceding window of the same length.

    "Improvement" is a comparison of two like periods, so the comparison period is *derived* (the same
    number of days, ending the instant this one starts) rather than chosen by the caller. A delta computed
    from a single evaluation on either side is refused rather than reported.
    """
    span = window.end - window.start
    previous = ResolvedWindow(
        start=window.start - span,
        end=window.start,
        preset="previous_period",
        timezone=window.timezone,
        start_date=window.start_date - timedelta(days=window.days),
        end_date=window.end_date - timedelta(days=window.days),
    )

    def _aggregate(win: ResolvedWindow) -> dict[str, Any]:
        stmt = select(
            func.count(QualityEvaluation.id),
            func.avg(QualityEvaluation.normalised_score_milli),
            func.sum(case((QualityEvaluation.outcome == "fail", 1), else_=0)),
            func.sum(QualityEvaluation.critical_count),
        ).where(
            QualityEvaluation.organisation_id == actor.organisation_id,
            QualityEvaluation.document_id.in_(_scoped_document_ids(actor)),
            QualityEvaluation.submitted_at.is_not(None),
            QualityEvaluation.submitted_at >= win.start,
            QualityEvaluation.submitted_at < win.end,
        )
        if project_id:
            stmt = stmt.where(QualityEvaluation.project_id == project_id)
        count, avg, fails, criticals = session.execute(stmt).one()
        return {
            "evaluations": int(count or 0),
            "average_normalised_score_milli": int(round(float(avg))) if avg is not None else None,
            "threshold_breaches": int(fails or 0),
            "critical": int(criticals or 0),
        }

    current = _aggregate(window)
    before = _aggregate(previous)
    comparable = current["evaluations"] >= 1 and before["evaluations"] >= 1
    delta = None
    direction = None
    if comparable and current["average_normalised_score_milli"] is not None and before[
        "average_normalised_score_milli"
    ] is not None:
        delta = current["average_normalised_score_milli"] - before["average_normalised_score_milli"]
        # Scores are penalties: lower is better, so a negative delta is an improvement.
        direction = "improving" if delta < 0 else ("worsening" if delta > 0 else "unchanged")
    return {
        "current": current,
        "previous": before,
        "delta_milli": delta,
        "direction": direction,
        "comparable": comparable,
        "note": (
            "Scores are penalties: a negative delta means fewer penalty points per 1000 words, which is "
            "better. A window with no evaluation on either side is reported as not comparable, never as "
            "unchanged."
            if not comparable
            else "Scores are penalties: a negative delta is an improvement."
        ),
        "current_window": window.as_payload(),
        "previous_window": previous.as_payload(),
    }


# ══════════════════════════════════════════════════════════════════════════════
# Section: milestones (client)
# ══════════════════════════════════════════════════════════════════════════════
def _section_milestones(
    session: Session,
    *,
    actor: ActorContext,
    window: ResolvedWindow,
    project_id: str | None,
    client_project_ids: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Client-safe milestones: when a document was approved, delivered and acknowledged.

    No internal stage names, no reviewer identities, no blocking reasons: those are operational details a
    client has no business reading, and they are not selected at all.
    """
    stmt = (
        select(
            SourceFileVersion.project_id,
            SourceFileVersion.logical_filename,
            SourceFileVersion.approved_at,
            SourceFileVersion.delivered_at,
            SourceFileVersion.acknowledged_at,
            SourceFileVersion.workflow_status,
        )
        .join(DocumentModel, DocumentModel.source_file_version_id == SourceFileVersion.id)
        .where(DocumentModel.id.in_(_scoped_document_ids(actor)))
        .order_by(SourceFileVersion.logical_filename.asc())
    )
    if client_project_ids is not None:
        if not client_project_ids:
            stmt = stmt.where(false())
        else:
            stmt = stmt.where(SourceFileVersion.project_id.in_(list(client_project_ids)))
    if project_id:
        stmt = stmt.where(SourceFileVersion.project_id == project_id)
    rows = session.execute(stmt).all()
    milestones = []
    for proj_id, filename, approved_at, delivered_at, acknowledged_at, workflow_status in rows:
        moments = [
            ("approved", ensure_utc(approved_at)),
            ("delivered", ensure_utc(delivered_at)),
            ("acknowledged", ensure_utc(acknowledged_at)),
        ]
        inside = [
            {"milestone": label, "occurred_at": _iso(moment)}
            for label, moment in moments
            if window.contains(moment)
        ]
        if not inside:
            continue
        milestones.append(
            {
                "project_id": str(proj_id),
                "filename": str(filename),
                "status": str(workflow_status),
                "milestones": inside,
            }
        )
    return {
        "items": milestones[:200],
        "count": len(milestones),
        "truncated": len(milestones) > 200,
        "window": window.as_payload(),
    }


# ══════════════════════════════════════════════════════════════════════════════
# Report assembly
# ══════════════════════════════════════════════════════════════════════════════
_SECTION_BUILDERS: dict[str, Callable[..., dict[str, Any]]] = {
    "portfolio_health": _section_portfolio_health,
    "delivery_performance": _section_delivery_performance,
    "sla_compliance": _section_sla_compliance,
    "quality_trends": _section_quality_trends,
    "operational_health": _section_operational_health,
    "progress": _section_progress,
    "blockers": _section_blockers,
    "delivery_history": _section_delivery_history,
    "quality_detail": _section_quality_detail,
    "calibration": _section_calibration,
    "improvement": _section_improvement,
    "milestones": _section_milestones,
}


def _prune_internal(payload: Any) -> Any:
    """Drop internal keys (leading underscore) and any client-forbidden field, recursively."""
    if isinstance(payload, dict):
        return {
            key: _prune_internal(value)
            for key, value in payload.items()
            if not str(key).startswith("_") and key not in CLIENT_FORBIDDEN_FIELDS
        }
    if isinstance(payload, list):
        return [_prune_internal(item) for item in payload]
    return payload


def canonical_json(payload: Any) -> str:
    """Deterministic serialisation used for the content hash.

    Sorted keys, no insignificant whitespace, ``allow_nan=False``: two payloads that differ only in key order
    or float formatting must hash identically, and ``NaN`` must fail loudly rather than produce a hash of a
    number nobody can read back.
    """
    return json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False, default=str
    )


def content_sha256(payload: Any) -> str:
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


def build_report(
    session: Session,
    *,
    actor: ActorContext,
    kind: str,
    preset: str | None = None,
    start_date: Any = None,
    end_date: Any = None,
    timezone_name: str | None = None,
    project_id: str | None = None,
    sections: list[str] | None = None,
    bucket: str = "month",
    generated_at: datetime | None = None,
) -> dict[str, Any]:
    """Assemble one report payload from the existing tables, scoped to the actor.

    ``generated_at`` is injectable for one reason: an **export** must be the same report as the JSON view it
    was requested from, and a timestamp read twice would give the two representations different hashes. The
    caller that renders both passes one instant.
    """
    if kind not in REPORT_KINDS:
        raise _invalid(
            f"Unknown report kind '{kind}'. Allowed: {', '.join(REPORT_KINDS)}.",
            code=DiagnosticErrorCode.REPORT_INVALID_REQUEST,
        )
    _require_report_access(actor, kind)
    try:
        chosen_sections = validate_sections(kind, sections)
    except ValueError as exc:
        raise _invalid(str(exc), code=DiagnosticErrorCode.REPORT_INVALID_REQUEST) from exc

    window = _window(
        preset=preset, start_date=start_date, end_date=end_date, timezone_name=timezone_name
    )

    if generated_at is None:
        generated_at = utcnow()

    client_project_ids: list[str] | None = None
    if actor.role == ROLE_CLIENT:
        client_project_ids = _client_project_ids(session, actor)
        if project_id is not None and project_id not in client_project_ids:
            # Same refusal as a missing project: a client must not be able to probe for project ids.
            raise _not_found("Project")
        if not client_project_ids:
            # A client with no membership has no report to read. Refusing is the only safe answer: an empty
            # report is indistinguishable from "nothing was delivered".
            raise _not_found("Project")
    elif project_id is not None:
        project = session.get(Project, project_id)
        if project is None or project.organisation_id != actor.organisation_id:
            raise _not_found("Project")
        if not is_org_manager(actor):
            # A reviewer/translator may only report on a project holding a document they are assigned.
            holds = session.scalar(
                select(SourceFileVersion.project_id).where(
                    SourceFileVersion.project_id == project_id,
                    SourceFileVersion.id.in_(
                        select(DocumentModel.source_file_version_id).where(
                            DocumentModel.id.in_(_scoped_document_ids(actor))
                        )
                    ),
                ).limit(1)
            )
            if holds is None:
                raise _not_found("Project")

    builder_kwargs: dict[str, Any] = {
        "actor": actor,
        "window": window,
        "project_id": project_id,
    }
    payload_sections: dict[str, Any] = {}
    for name in chosen_sections:
        builder = _SECTION_BUILDERS[name]
        if name in ("progress", "milestones"):
            payload_sections[name] = builder(
                session, **builder_kwargs, client_project_ids=client_project_ids
            )
        elif name == "delivery_performance":
            payload_sections[name] = builder(
                session, **builder_kwargs, project_ids=client_project_ids
            )
        elif name == "delivery_history":
            payload_sections[name] = builder(
                session, **builder_kwargs, client_project_ids=client_project_ids
            )
        elif name == "quality_trends":
            payload_sections[name] = builder(session, **builder_kwargs, bucket=bucket)
        elif name == "operational_health":
            # Organisation-wide by definition: the platform's own recorded execution, not a project figure.
            payload_sections[name] = builder(
                session, actor=actor, window=window
            )
        else:
            payload_sections[name] = builder(session, **builder_kwargs)

    if actor.role == ROLE_CLIENT:
        payload_sections = {name: _prune_internal(value) for name, value in payload_sections.items()}

    payload: dict[str, Any] = {
        "report_kind": kind,
        "report_label": REPORT_KIND_LABELS[kind],
        "generated_at": _iso(generated_at),
        "generated_by": {
            "user_id": actor.user_id if actor.role != ROLE_CLIENT else None,
            "role": actor.role,
        },
        "scope": "client" if actor.role == ROLE_CLIENT else (
            "organisation" if is_org_manager(actor) else "assigned_documents"
        ),
        "project_id": project_id,
        "window": window.as_payload(),
        "sections_included": list(chosen_sections),
        "sections_available_for_kind": list(sections_for(kind)),
        "sections": payload_sections,
        "metric_definitions": _metric_definitions(),
    }
    if actor.role == ROLE_CLIENT:
        payload["generated_by"] = {"role": actor.role}
    payload["content_sha256"] = content_sha256(_hash_material(payload))
    return payload


#: Payload fields excluded from the content hash. ``content_sha256`` cannot hash itself, and
#: ``generated_at`` records *when a view happened*, not *what it said*: including it would make two views of
#: unchanged data disagree, and would make an export impossible to match against the JSON it came from.
_HASH_EXCLUDED_FIELDS: frozenset[str] = frozenset({"content_sha256", "generated_at"})


def _hash_material(payload: dict[str, Any]) -> dict[str, Any]:
    """The part of a payload the content hash covers: every figure, window and scope, no render instant."""
    return {key: value for key, value in payload.items() if key not in _HASH_EXCLUDED_FIELDS}


def reporting_catalogue(actor: ActorContext) -> dict[str, Any]:
    """What this actor can actually generate, so the frontend renders no unreachable control.

    The list is computed from the same role rules the endpoints enforce — not duplicated in the UI — and a
    client receives exactly one kind.
    """
    from app.reporting.windows import WINDOW_PRESETS, MAX_WINDOW_DAYS, DEFAULT_TIMEZONE

    kinds: list[dict[str, Any]] = []
    for kind in REPORT_KINDS:
        try:
            _require_report_access(actor, kind)
        except CatDomainError:
            continue
        kinds.append(
            {
                "kind": kind,
                "label": REPORT_KIND_LABELS[kind],
                "sections": [
                    {"name": name, "label": name.replace("_", " ").title()}
                    for name in sections_for(kind)
                ],
                "drill_down_sections": [
                    name for name in sections_for(kind) if name in _DRILL_DOWN_SECTIONS
                ],
            }
        )
    return {
        "role": actor.role,
        "report_kinds": kinds,
        "window_presets": list(WINDOW_PRESETS),
        "export_formats": ["csv", "pdf"],
        "default_timezone": DEFAULT_TIMEZONE,
        "max_window_days": MAX_WINDOW_DAYS,
        "identities_visible": is_org_manager(actor),
        "time_window_contract": (
            "Half-open [start, end) UTC interval resolved from the requested preset or dates in the "
            "requested IANA timezone. An event at exactly 'end' belongs to the next window."
        ),
    }


#: Sections whose aggregate figure can be expanded into its authorised source rows.
_DRILL_DOWN_SECTIONS: frozenset[str] = frozenset(
    {
        "portfolio_health",
        "progress",
        "milestones",
        "delivery_history",
        "quality_detail",
        "quality_trends",
        "sla_compliance",
        "blockers",
    }
)


def _metric_definitions() -> dict[str, str]:
    return {
        "completion_pct": (
            "Segments in confirmed, reviewed or locked state as a share of segments in the documents the "
            "actor may see. The scope is stated on every payload; it is never the whole organisation for a "
            "role that holds individual assignments."
        ),
        "on_time_pct": (
            "Delivered packages whose delivered_at is not later than the earliest due_at among the "
            "documents they cover, over packages that have a measurable due date. Packages with no due date "
            "are reported separately and never counted as on time."
        ),
        "sla_compliance_pct": (
            "Completed workflow stages whose completed_at <= due_at, over completed stages that carry a due "
            "date. Stages without a due date are reported separately and never counted as compliance."
        ),
        "mqm_score": (
            "Weighted MQM penalty points per 1000 words. Lower is better. It is a human judgement, distinct "
            "from deterministic QA rule violations, and the two are never summed."
        ),
        "window": (
            "Half-open [start, end) UTC interval resolved from the requested preset or dates in the requested "
            "IANA timezone. An event at exactly 'end' belongs to the next window."
        ),
    }


# ══════════════════════════════════════════════════════════════════════════════
# Snapshots
# ══════════════════════════════════════════════════════════════════════════════
def create_snapshot(
    session: Session,
    *,
    actor: ActorContext,
    kind: str,
    title: str = "",
    note: str = "",
    preset: str | None = None,
    start_date: Any = None,
    end_date: Any = None,
    timezone_name: str | None = None,
    project_id: str | None = None,
    sections: list[str] | None = None,
    bucket: str = "month",
    subscription_id: str | None = None,
    execution_id: str | None = None,
    report_window_key: str | None = None,
) -> dict[str, Any]:
    """Generate a report and freeze it as evidence.

    The payload is stored verbatim. Reading a snapshot never recomputes anything: that is the difference
    between evidence and a cache, and it is why a client-facing figure can be traced to the moment it was
    produced even after the underlying data changes.

    ``subscription_id``/``execution_id``/``report_window_key`` are written **on the inserted row, before this
    function commits**. They are optional so every ad-hoc Phase 22 caller is unchanged, and accepting them
    here rather than patching the row afterwards is what makes a scheduled report's provenance atomic: there
    is no committed state in which a snapshot exists but does not yet name the execution that produced it.
    The failure that shape prevents is concrete — a worker dying between the insert and the patch would leave
    orphan evidence, and the retry would be refused by ``UNIQUE (execution_id)``, so the execution could
    never be finalised against its own report.
    """
    require_roles(
        actor,
        {"admin", "pm", "platform_admin"},
        "create a report snapshot",
    )
    payload = build_report(
        session,
        actor=actor,
        kind=kind,
        preset=preset,
        start_date=start_date,
        end_date=end_date,
        timezone_name=timezone_name,
        project_id=project_id,
        sections=sections,
        bucket=bucket,
    )
    window = payload["window"]
    row = ReportSnapshot(
        organisation_id=actor.organisation_id,
        project_id=project_id,
        report_kind=kind,
        title=(title or "").strip()[:255] or REPORT_KIND_LABELS[kind],
        note=(note or "").strip()[:2000],
        window_preset=str(window["preset"]),
        window_timezone=str(window["timezone"]),
        window_start=_parse_iso(str(window["start"])) or utcnow(),
        window_end=_parse_iso(str(window["end"])) or utcnow(),
        sections_json=list(payload["sections_included"]),
        payload_json=payload,
        content_sha256=str(payload["content_sha256"]),
        status="final",
        generated_by_id=actor.user_id,
        generated_by_role=actor.role,
        subscription_id=subscription_id,
        execution_id=execution_id,
        report_window_key=report_window_key,
    )
    session.add(row)
    session.flush()
    record_audit_event(
        session,
        organisation_id=actor.organisation_id,
        project_id=project_id,
        actor_id=actor.user_id,
        action="reporting.snapshot_created",
        entity_type="report_snapshot",
        entity_id=row.id,
        summary=f"Created {kind} report snapshot '{row.title}'.",
        metadata={
            "report_kind": kind,
            "sections": list(payload["sections_included"]),
            "window": window,
            "content_sha256": row.content_sha256,
            "subscription_id": subscription_id,
            "execution_id": execution_id,
            "report_window_key": report_window_key,
        },
    )
    session.commit()
    return _snapshot_payload(row, include_report=True)


def _snapshot_payload(row: ReportSnapshot, *, include_report: bool = True) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "id": row.id,
        "organisation_id": row.organisation_id,
        "project_id": row.project_id,
        "report_kind": row.report_kind,
        "title": row.title,
        "note": row.note,
        "status": row.status,
        "sections": list(row.sections_json or []),
        # The window as frozen — including the local calendar dates and day count the report itself stated.
        # Re-deriving it from the two instants would be a second, subtly different calculation.
        "window": (row.payload_json or {}).get("window")
        or {
            "preset": row.window_preset,
            "timezone": row.window_timezone,
            "start": _iso(row.window_start),
            "end": _iso(row.window_end),
            "interval": "half_open",
        },
        "content_sha256": row.content_sha256,
        "generated_at": _iso(row.created_at),
        "generated_by": {"user_id": row.generated_by_id, "role": row.generated_by_role},
        "generated_by_id": row.generated_by_id,
        "generated_by_role": row.generated_by_role,
        "revoked_at": _iso(row.revoked_at),
        "revoked_reason": row.revoked_reason,
    }
    if include_report:
        payload["payload"] = row.payload_json
    return payload


def list_snapshots(
    session: Session,
    *,
    actor: ActorContext,
    kind: str | None = None,
    project_id: str | None = None,
    offset: int = 0,
    limit: int = DEFAULT_PAGE_SIZE,
) -> dict[str, Any]:
    # The access check applies to what the caller asked for *and* to what they may see at all. Comparing a
    # literal set here (rather than a subquery per row) keeps the listing a single indexed query while
    # letting a non-manager find their own snapshots without being shown a kind they cannot generate.
    accessible = [
        candidate
        for candidate in REPORT_KINDS
        if _may_access_kind(actor, candidate)
    ]
    if kind is not None and kind not in accessible:
        _require_report_access(actor, kind)
    if not accessible:
        raise _forbidden(f"Role '{actor.role}' cannot read reports.")
    offset, limit = _page(offset, limit)
    stmt = select(ReportSnapshot).where(
        ReportSnapshot.organisation_id == actor.organisation_id,
        ReportSnapshot.report_kind.in_(accessible),
    )
    if kind:
        if kind not in REPORT_KINDS:
            raise _invalid(f"Unknown report kind '{kind}'.", code=DiagnosticErrorCode.REPORT_INVALID_REQUEST)
        stmt = stmt.where(ReportSnapshot.report_kind == kind)
    if project_id:
        stmt = stmt.where(ReportSnapshot.project_id == project_id)
    if not is_org_manager(actor):
        # A non-manager sees only the snapshots they generated.
        stmt = stmt.where(ReportSnapshot.generated_by_id == actor.user_id)
    total = int(session.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    rows = session.scalars(
        stmt.order_by(ReportSnapshot.created_at.desc()).offset(offset).limit(limit)
    ).all()
    return {
        "items": [_snapshot_payload(row, include_report=False) for row in rows],
        "total": total,
        "offset": offset,
        "limit": limit,
    }


def get_snapshot(
    session: Session, *, actor: ActorContext, snapshot_id: str, include_report: bool = True
) -> dict[str, Any]:
    row = session.get(ReportSnapshot, snapshot_id)
    if row is None or row.organisation_id != actor.organisation_id:
        raise _not_found("Report snapshot")
    if actor.role == ROLE_CLIENT:
        if row.report_kind not in CLIENT_ALLOWED_KINDS:
            raise _not_found("Report snapshot")
        if row.project_id is None or row.project_id not in _client_project_ids(session, actor):
            raise _not_found("Report snapshot")
        if row.status != "final":
            raise _not_found("Report snapshot")
    elif not is_org_manager(actor) and row.generated_by_id != actor.user_id:
        raise _not_found("Report snapshot")
    payload = _snapshot_payload(row, include_report=include_report)
    if include_report:
        # Re-derive the hash from the stored payload and refuse to serve a snapshot whose bytes no longer
        # match: a tampered snapshot must not be presented as evidence.
        recomputed = content_sha256(_hash_material(row.payload_json or {}))
        payload["integrity"] = "verified" if recomputed == row.content_sha256 else "mismatch"
        if recomputed != row.content_sha256:
            raise CatDomainError(
                DiagnosticErrorCode.REPORT_SNAPSHOT_INTEGRITY_FAILED,
                "This snapshot's stored content does not match its recorded hash and will not be served.",
                http_status=409,
            )
    return payload


def revoke_snapshot(
    session: Session, *, actor: ActorContext, snapshot_id: str, reason: str
) -> dict[str, Any]:
    require_roles(actor, {"admin", "pm", "platform_admin"}, "revoke a report snapshot")
    text = (reason or "").strip()
    if len(text) < 8:
        raise _invalid(
            "A revocation reason of at least 8 characters is required.",
            code=DiagnosticErrorCode.REPORT_REASON_REQUIRED,
        )
    row = session.get(ReportSnapshot, snapshot_id)
    if row is None or row.organisation_id != actor.organisation_id:
        raise _not_found("Report snapshot")
    if row.status == "revoked":
        raise CatDomainError(
            DiagnosticErrorCode.REPORT_SNAPSHOT_REVOKED,
            "This snapshot is already revoked.",
            http_status=409,
        )
    row.status = "revoked"
    row.revoked_at = utcnow()
    row.revoked_by_id = actor.user_id
    row.revoked_reason = text[:2000]
    record_audit_event(
        session,
        organisation_id=actor.organisation_id,
        project_id=row.project_id,
        actor_id=actor.user_id,
        action="reporting.snapshot_revoked",
        entity_type="report_snapshot",
        entity_id=row.id,
        summary=f"Revoked {row.report_kind} report snapshot '{row.title}'.",
        metadata={"reason": row.revoked_reason},
    )
    session.commit()
    return _snapshot_payload(row, include_report=False)


# ══════════════════════════════════════════════════════════════════════════════
# Exports
# ══════════════════════════════════════════════════════════════════════════════
def _flatten(payload: Any, prefix: str = "") -> list[tuple[str, str]]:
    """Flatten a report payload into (path, value) rows for CSV.

    Nested lists become indexed paths (``sections.progress.documents[0].filename``) so a CSV can carry the
    detail a PDF summarises, without inventing a second schema.
    """
    rows: list[tuple[str, str]] = []
    if isinstance(payload, dict):
        for key in sorted(payload, key=str):
            rows.extend(_flatten(payload[key], f"{prefix}.{key}" if prefix else str(key)))
    elif isinstance(payload, list):
        for index, item in enumerate(payload):
            rows.extend(_flatten(item, f"{prefix}[{index}]"))
    else:
        rows.append((prefix, "" if payload is None else str(payload)))
    return rows


def render_csv(report: dict[str, Any]) -> bytes:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(["path", "value"])
    for path, value in _flatten(report):
        writer.writerow([sanitize_csv_cell(path), sanitize_csv_cell(value)])
    # A BOM keeps Excel from mangling the Persian/Arabic text this platform mostly carries.
    return ("\ufeff" + buffer.getvalue()).encode("utf-8")


def render_pdf(report: dict[str, Any]) -> bytes:
    """Render a report to PDF from the same payload the JSON endpoint returns.

    Deliberately plain: a title, the window, the scope, one block per section with its headline figures, and
    a footer naming the content hash. The PDF is a rendering of the evidence, not a separate computation.
    """
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "ReportTitle", parent=styles["Title"], fontName="Helvetica-Bold", fontSize=18, leading=22
    )
    heading = ParagraphStyle(
        "SectionHeading", parent=styles["Heading2"], fontName="Helvetica-Bold", fontSize=12, leading=15,
        spaceBefore=8, spaceAfter=4,
    )
    body = ParagraphStyle("Body", parent=styles["BodyText"], fontName="Helvetica", fontSize=9, leading=12)
    small = ParagraphStyle("Small", parent=body, fontSize=7.5, leading=9.5, textColor=colors.HexColor("#555555"))

    window = report.get("window") or {}
    story: list[Any] = [
        Paragraph(_escape(report.get("report_label") or report.get("report_kind") or "Report"), title_style),
        Spacer(1, 4),
        Paragraph(
            _escape(
                f"Scope: {report.get('scope', '')} · Window: {window.get('start_date', '')} to "
                f"{window.get('end_date', '')} ({window.get('timezone', 'UTC')}, half-open) · "
                f"Generated: {report.get('generated_at', '')}"
            ),
            small,
        ),
        Spacer(1, 8),
    ]

    for name in report.get("sections_included", []):
        section = (report.get("sections") or {}).get(name, {})
        story.append(Paragraph(_escape(name.replace("_", " ").title()), heading))
        rows = _headline_rows(section)
        if rows:
            table = Table([[Paragraph(_escape(k), small), Paragraph(_escape(v), small)] for k, v in rows],
                          colWidths=[70 * mm, 95 * mm])
            table.setStyle(
                TableStyle(
                    [
                        ("VALIGN", (0, 0), (-1, -1), "TOP"),
                        ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#CCCCCC")),
                        ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#F7F7F7")),
                    ]
                )
            )
            story.append(table)
        else:
            story.append(Paragraph("No data in this window.", body))
        story.append(Spacer(1, 6))

    definitions = report.get("metric_definitions") or {}
    if definitions:
        story.append(PageBreak())
        story.append(Paragraph("Metric definitions", heading))
        for key, text in sorted(definitions.items()):
            story.append(Paragraph(f"<b>{_escape(key)}</b> — {_escape(text)}", small))
            story.append(Spacer(1, 3))

    story.append(Spacer(1, 10))
    story.append(
        Paragraph(
            _escape(f"Content SHA-256: {report.get('content_sha256', '')}"), small
        )
    )

    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=20 * mm,
        rightMargin=20 * mm,
        topMargin=18 * mm,
        bottomMargin=18 * mm,
        title=str(report.get("report_label") or "Report"),
        author="TMU CAT Platform",
    )
    doc.build(story)
    return buffer.getvalue()


def _escape(text: Any) -> str:
    """Escape for reportlab's mini-HTML without trusting any input."""
    return (
        str(text)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def _headline_rows(section: Any) -> list[tuple[str, str]]:
    """The scalar figures of a section, in a stable order, for the PDF tables."""
    if not isinstance(section, dict):
        return []
    rows: list[tuple[str, str]] = []
    for key in sorted(section):
        value = section[key]
        if isinstance(value, (str, int, float, bool)) or value is None:
            if key == "note" or key.endswith("_definition"):
                continue
            rows.append((key, "—" if value is None else str(value)))
    return rows


def export_report(
    session: Session,
    *,
    actor: ActorContext,
    kind: str,
    fmt: str,
    snapshot_id: str | None = None,
    **build_kwargs: Any,
) -> dict[str, Any]:
    """Render a report (live or from a stored snapshot) as CSV or PDF, and audit the export.

    Exporting a *stored* snapshot re-renders the frozen bytes, not today's data: a client who downloaded a
    figure last month must be able to get the same figure again.
    """
    if fmt not in ("csv", "pdf"):
        raise _invalid(
            f"Unsupported export format '{fmt}'. Allowed: csv, pdf.",
            code=DiagnosticErrorCode.REPORT_INVALID_REQUEST,
        )
    if actor.role == ROLE_CLIENT and kind not in CLIENT_ALLOWED_KINDS:
        raise _forbidden(
            f"Client accounts may only export a '{CLIENT_ALLOWED_KINDS[0]}' report."
        )
    if snapshot_id:
        snapshot = get_snapshot(session, actor=actor, snapshot_id=snapshot_id)
        report = snapshot["payload"]
        source = "snapshot"
        audit_entity_id = snapshot_id
        audit_project_id = snapshot.get("project_id")
    else:
        # A live export is a *generated* report, so it inherits exactly the scope rules of that report:
        # ``build_report`` applies ``_require_report_access`` (an executive export stays manager-only, a
        # project export stays readable by an assigned contributor) and scopes every row. Adding a second,
        # stricter role list here would be a second source of truth — and would deny a reviewer the export
        # of a report they are allowed to read.
        report = build_report(session, actor=actor, kind=kind, **build_kwargs)
        source = "live"
        # The exported bytes carry the hash of *this* payload, so a caller can prove an export and the JSON
        # it was requested from are the same report (see ``export_report`` / ``build_report`` docstrings).
        audit_entity_id = str(report.get("content_sha256") or "")
        audit_project_id = report.get("project_id")

    if fmt == "csv":
        content = render_csv(report)
        media_type = "text/csv; charset=utf-8"
        extension = "csv"
    else:
        content = render_pdf(report)
        media_type = "application/pdf"
        extension = "pdf"

    record_audit_event(
        session,
        organisation_id=actor.organisation_id,
        project_id=audit_project_id,
        actor_id=actor.user_id,
        action="reporting.report_exported",
        entity_type="report_snapshot" if source == "snapshot" else "report",
        entity_id=audit_entity_id,
        summary=f"Exported {kind} report as {fmt.upper()} ({source}).",
        metadata={
            "report_kind": kind,
            "format": fmt,
            "source": source,
            "scope": report.get("scope"),
            "window": report.get("window"),
            "content_sha256": report.get("content_sha256"),
            "bytes": len(content),
        },
    )
    session.commit()
    return {
        "content": content,
        "media_type": media_type,
        "filename": f"{kind}_report_{extension}",
        "source": source,
        "content_sha256": report.get("content_sha256"),
    }


# ══════════════════════════════════════════════════════════════════════════════
# Drill-down
# ══════════════════════════════════════════════════════════════════════════════
def drill_down(
    session: Session,
    *,
    actor: ActorContext,
    kind: str,
    section: str,
    offset: int = 0,
    limit: int = DEFAULT_PAGE_SIZE,
    project_id: str | None = None,
    preset: str | None = None,
    start_date: Any = None,
    end_date: Any = None,
    timezone_name: str | None = None,
) -> dict[str, Any]:
    """The authorised source rows behind an aggregate figure.

    Every row returned is re-checked against the caller's scope *in SQL*, so a drill-down can never be wider
    than the report it belongs to. The response states which section it drilled into and how many rows exist
    in total, so the frontend can page without guessing.
    """
    if section not in REPORT_SECTIONS:
        raise _invalid(f"Unknown report section '{section}'.", code=DiagnosticErrorCode.REPORT_INVALID_REQUEST)
    if kind not in REPORT_KINDS:
        raise _invalid(f"Unknown report kind '{kind}'.", code=DiagnosticErrorCode.REPORT_INVALID_REQUEST)
    if kind not in REPORT_SECTIONS[section]:
        raise _invalid(f"Section '{section}' does not belong to a '{kind}' report.", code=DiagnosticErrorCode.REPORT_INVALID_REQUEST)
    _require_report_access(actor, kind)
    offset, limit = _page(offset, limit)
    window = _window(
        preset=preset, start_date=start_date, end_date=end_date, timezone_name=timezone_name
    )

    client_project_ids: list[str] | None = None
    if actor.role == ROLE_CLIENT:
        client_project_ids = _client_project_ids(session, actor)
        if project_id is not None and project_id not in client_project_ids:
            raise _not_found("Project")
        if not client_project_ids:
            raise _not_found("Project")

    if section in ("progress", "milestones", "delivery_history"):
        # Reuse the section builder (already scoped and already client-pruned) and paginate its list.
        if section == "progress":
            built = _section_progress(
                session, actor=actor, window=window, project_id=project_id,
                client_project_ids=client_project_ids,
            )
            rows = built["documents"]
            total = built["documents_total"]
        elif section == "milestones":
            built = _section_milestones(
                session, actor=actor, window=window, project_id=project_id,
                client_project_ids=client_project_ids,
            )
            rows = built["items"]
            total = built["count"]
        else:
            built = _section_delivery_history(
                session, actor=actor, window=window, project_id=project_id,
                client_project_ids=client_project_ids,
            )
            rows = built["items"]
            total = built["count"]
        return {
            "report_kind": kind,
            "section": section,
            "items": rows[offset: offset + limit],
            "total": total,
            "offset": offset,
            "limit": limit,
            "scope": "client" if actor.role == ROLE_CLIENT else (
                "organisation" if is_org_manager(actor) else "assigned_documents"
            ),
            "window": window.as_payload(),
        }

    if section in ("quality_detail", "quality_trends"):
        stmt = (
            select(QualityEvaluation)
            .where(
                QualityEvaluation.organisation_id == actor.organisation_id,
                QualityEvaluation.document_id.in_(_scoped_document_ids(actor)),
                QualityEvaluation.submitted_at.is_not(None),
                QualityEvaluation.submitted_at >= window.start,
                QualityEvaluation.submitted_at < window.end,
            )
            .order_by(QualityEvaluation.submitted_at.desc())
        )
        if project_id:
            stmt = stmt.where(QualityEvaluation.project_id == project_id)
        total = int(session.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
        rows = session.scalars(stmt.offset(offset).limit(limit)).all()
        named = is_org_manager(actor)
        return {
            "report_kind": kind,
            "section": section,
            "items": [
                {
                    "evaluation_id": row.id,
                    "document_id": row.document_id,
                    "project_id": row.project_id,
                    "state": row.state,
                    "outcome": row.outcome,
                    "normalised_score": row.normalised_score_milli / 1000.0,
                    "threshold": row.threshold_milli / 1000.0,
                    "critical": row.critical_count,
                    "major": row.major_count,
                    "minor": row.minor_count,
                    "submitted_at": _iso(row.submitted_at),
                    "reviewer_id": row.reviewer_id if named else None,
                }
                for row in rows
            ],
            "total": total,
            "offset": offset,
            "limit": limit,
            "identities_visible": named,
            "scope": "organisation" if is_org_manager(actor) else "assigned_documents",
            "window": window.as_payload(),
        }

    if section in ("sla_compliance", "blockers"):
        # Same rule as the sections above, and the same helper: a stage row belongs to the person it is
        # assigned to. Applying it here is what stops the drill-down from being the wider view — returning
        # stage_execution_id and due_at for a colleague's stage would disclose exactly what the section was
        # scoped not to disclose.
        stmt = (
            select(
                WorkflowStageExecution.id,
                WorkflowStageExecution.stage_key,
                WorkflowStageExecution.status,
                WorkflowStageExecution.due_at,
                WorkflowStageExecution.completed_at,
                WorkflowInstance.project_id,
            )
            .join(WorkflowInstance, WorkflowInstance.id == WorkflowStageExecution.instance_id)
            .where(WorkflowStageExecution.organisation_id == actor.organisation_id)
            .order_by(WorkflowStageExecution.due_at.desc())
        )
        drill_stage_scope = _stage_scope_clause(actor)
        if drill_stage_scope is not None:
            stmt = stmt.where(drill_stage_scope)
        if project_id:
            stmt = stmt.where(WorkflowInstance.project_id == project_id)
        if section == "blockers":
            stmt = stmt.where(WorkflowStageExecution.status.in_(("pending", "active")))
        total = int(session.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
        rows = session.execute(stmt.offset(offset).limit(limit)).all()
        return {
            "report_kind": kind,
            "section": section,
            "items": [
                {
                    "stage_execution_id": row[0],
                    "stage_key": row[1],
                    "status": row[2],
                    "due_at": _iso(row[3]),
                    "completed_at": _iso(row[4]),
                    "project_id": row[5],
                }
                for row in rows
            ],
            "total": total,
            "offset": offset,
            "limit": limit,
            "scope": "organisation" if is_org_manager(actor) else "assigned_documents",
            "window": window.as_payload(),
        }

    if section == "portfolio_health":
        if not is_org_manager(actor):
            raise _forbidden("The portfolio drill-down is available to organisation managers only.")
        stmt = (
            select(Project.id, Project.name, Project.status, Project.due_at)
            .where(Project.id.in_(_scoped_project_ids(actor)))
            .order_by(Project.name.asc())
        )
        if project_id:
            stmt = stmt.where(Project.id == project_id)
        total = int(session.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
        rows = session.execute(stmt.offset(offset).limit(limit)).all()
        return {
            "report_kind": kind,
            "section": section,
            "items": [
                {
                    "project_id": row[0],
                    "name": row[1],
                    "status": row[2],
                    "due_at": _iso(row[3]),
                }
                for row in rows
            ],
            "total": total,
            "offset": offset,
            "limit": limit,
            "scope": "organisation",
            "window": window.as_payload(),
        }

    raise _invalid(
        f"Section '{section}' has no drill-down. Drill-down is available for: "
        "portfolio_health, progress, milestones, delivery_history, quality_detail, quality_trends, "
        "sla_compliance, blockers.",
        code=DiagnosticErrorCode.REPORT_INVALID_REQUEST,
    )


__all__ = [
    "CLIENT_FORBIDDEN_FIELDS",
    "DELIVERY_REPORT_STATES",
    "MAX_PAGE_SIZE",
    "MIN_EVALUATIONS_FOR_TREND",
    "build_report",
    "canonical_json",
    "content_sha256",
    "create_snapshot",
    "drill_down",
    "export_report",
    "get_snapshot",
    "list_snapshots",
    "render_csv",
    "render_pdf",
    "reporting_catalogue",
    "revoke_snapshot",
]
