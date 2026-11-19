"""Phase 18 — durable, run-once SLA evaluation worker.

Model
-----
The database *is* the queue. One invocation of :func:`run_once` performs:

1. **discover** — create a monitoring lease for every live stage attempt that has an SLA target and
   has not been seen yet (idempotent insert, unique per stage attempt);
2. **claim** — take a bounded batch of due leases. On PostgreSQL this is
   ``SELECT … FOR UPDATE SKIP LOCKED``, so two concurrent runners skip each other's rows instead of
   duplicating work. On SQLite the claim is a guarded ``UPDATE … WHERE id = ? AND (lease_expires_at
   IS NULL OR lease_expires_at <= now)`` with a ``rowcount == 1`` check — the same compare-and-set
   discipline Phase 17 uses for ``revision``;
3. **evaluate** — compute the SLA and raise any escalations, each stage in **its own transaction**,
   so one poisoned row cannot roll back a batch;
4. **summarise** — write a ``sla_evaluation_runs`` row with truthful counters and return it.

Failure handling per lease: ``attempt_count`` increments on each claim, ``last_error_class`` stores a
sanitized exception **class name only**, ``next_check_at`` gets an exponential backoff, and after
``max_attempts`` the lease becomes terminally ``failed`` — visible in the API and the UI, never
retried forever. A process killed mid-run leaves ``lease_expires_at`` behind, so the next invocation
re-claims the same row (attempt count preserved) instead of losing it.

The worker never mutates workflow state: it writes only ``sla_*`` rows, ``notifications`` and
``audit_events``. Escalation cannot advance, approve, complete or skip anything.
"""

from __future__ import annotations

import argparse
import logging
import sys
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import (
    Project,
    SlaEvaluationLease,
    SlaEvaluationRun,
    WorkflowInstance,
    WorkflowStageExecution,
    WorkflowTemplateVersion,
    ensure_utc,
    utcnow,
)
from app.services import sla_service

logger = logging.getLogger("app.services.sla_worker")

LEASE_TTL_SECONDS = 300
DEFAULT_BATCH_SIZE = 100
MAX_BATCH_SIZE = 1000
DEFAULT_MAX_ORGS = 0  # 0 = every organisation in this database
RETRY_BASE_SECONDS = 60
RETRY_MAX_SECONDS = 3600
LEASE_STATUS_PENDING = "pending"
LEASE_STATUS_CLAIMED = "claimed"
LEASE_STATUS_IDLE = "idle"
LEASE_STATUS_CLOSED = "closed"
LEASE_STATUS_FAILED = "failed"


@dataclass
class SlaRunSummary:
    """Truthful counters for one invocation (nothing here is inferred)."""

    run_id: str
    worker_id: str
    scanned: int = 0
    discovered: int = 0
    claimed: int = 0
    processed: int = 0
    skipped: int = 0
    escalated: int = 0
    retried: int = 0
    failed: int = 0
    closed: int = 0
    status: str = "succeeded"
    error_class: str = ""
    started_at: datetime = field(default_factory=utcnow)
    finished_at: datetime | None = None
    duration_ms: int = 0
    organisations: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "worker_id": self.worker_id,
            "status": self.status,
            "scanned": self.scanned,
            "discovered": self.discovered,
            "claimed": self.claimed,
            "processed": self.processed,
            "skipped": self.skipped,
            "escalated": self.escalated,
            "retried": self.retried,
            "failed": self.failed,
            "closed": self.closed,
            "error_class": self.error_class,
            "organisations": len(self.organisations),
            "started_at": self.started_at.isoformat(),
            "finished_at": (self.finished_at or self.started_at).isoformat(),
            "duration_ms": self.duration_ms,
        }


def _now() -> datetime:
    return utcnow()


def _sanitize_error(exc: BaseException) -> str:
    """Only the exception *class* is persisted — never a message, SQL fragment or data value."""
    return type(exc).__name__[:120]


def _backoff_seconds(attempt: int) -> int:
    return min(RETRY_MAX_SECONDS, RETRY_BASE_SECONDS * (2 ** max(0, attempt - 1)))


# ══════════════════════════════════════════════════════════════════════════════
# Discovery and claiming
# ══════════════════════════════════════════════════════════════════════════════


def _lease_exists_clause():
    """``NOT EXISTS (lease for this stage attempt)`` as a correlated subquery.

    Filtering in SQL — not after the ``LIMIT`` — is what prevents starvation: the page of candidates
    is always "monitorable stages that have **no** lease yet". Applying ``LIMIT`` first and skipping
    rows that already have leases would keep selecting the same oldest batch forever and later
    attempts would never be monitored.
    """
    return ~(
        select(SlaEvaluationLease.id)
        .where(
            SlaEvaluationLease.organisation_id == WorkflowStageExecution.organisation_id,
            SlaEvaluationLease.stage_execution_id == WorkflowStageExecution.id,
        )
        .exists()
    )


def _live_stage_query(organisation_id: str | None, *, limit: int):
    """Live stage attempts that carry an SLA target and have no monitoring lease yet."""
    stmt = (
        select(WorkflowStageExecution)
        .join(WorkflowInstance, WorkflowInstance.id == WorkflowStageExecution.instance_id)
        .where(
            WorkflowStageExecution.status == "active",
            WorkflowStageExecution.completed_at.is_(None),
            WorkflowStageExecution.entered_at.is_not(None),
            WorkflowStageExecution.sla_target_minutes.is_not(None),
            WorkflowInstance.status.in_(("active", "paused", "blocked")),
            _lease_exists_clause(),
        )
        .order_by(
            WorkflowStageExecution.entered_at.asc(),
            WorkflowStageExecution.id.asc(),
        )
        .limit(limit)
    )
    if organisation_id:
        stmt = stmt.where(WorkflowStageExecution.organisation_id == organisation_id)
    return stmt


def _lease_insert(dialect: str, values: dict[str, Any]):
    """Dialect-native ``INSERT … ON CONFLICT DO NOTHING`` for the lease row, or ``None``.

    The unique key ``(organisation_id, stage_execution_id)`` already makes a duplicate lease
    impossible; doing the insert conflict-safely means two discovery workers racing for the same new
    stage produce one lease and **two truthful counts** instead of one whole run failing with an
    ``IntegrityError``. A plain ``SELECT``-then-``INSERT`` check is deliberately not used: it is
    correct only when nothing else writes concurrently.
    """
    conflict_columns = ["organisation_id", "stage_execution_id"]
    if dialect == "postgresql":
        from sqlalchemy.dialects.postgresql import insert as dialect_insert
    elif dialect == "sqlite":
        from sqlalchemy.dialects.sqlite import insert as dialect_insert
    else:  # pragma: no cover - only SQLite and PostgreSQL are supported targets
        return None
    # ``RETURNING id`` is what makes the count truthful: ``rowcount`` is ``-1`` for this statement on
    # psycopg/PostgreSQL even when the row was inserted, while RETURNING yields the new id on insert
    # and nothing on conflict (SQLite ≥ 3.35 and PostgreSQL both support it).
    return (
        dialect_insert(SlaEvaluationLease)
        .values(**values)
        .on_conflict_do_nothing(index_elements=conflict_columns)
        .returning(SlaEvaluationLease.id)
    )


def discover_leases(
    session: Session, *, organisation_id: str | None, limit: int, now: datetime
) -> int:
    """Create the monitoring lease for every monitorable stage attempt (idempotent, race-safe).

    Returns the number of leases **this** call actually created, which is what the run summary
    reports; a row another runner won is not counted twice. A closed or terminally failed lease is
    still a lease row, so its stage attempt is never re-discovered and no second lease can appear.
    """
    created = 0
    dialect = session.get_bind().dialect.name
    executions = session.scalars(_live_stage_query(organisation_id, limit=limit)).all()
    for execution in executions:
        values: dict[str, Any] = {
            "organisation_id": execution.organisation_id,
            "stage_execution_id": execution.id,
            "instance_id": execution.instance_id,
            "status": LEASE_STATUS_PENDING,
            "attempt_count": 0,
            "next_check_at": now,
            "created_at": now,
            "updated_at": now,
        }
        statement = _lease_insert(dialect, values)
        if statement is not None:
            if session.execute(statement).scalar() is not None:
                created += 1
            continue
        # Portable fallback for an unexpected dialect: a savepoint keeps a lost race to this row.
        savepoint = session.begin_nested()
        try:
            session.add(SlaEvaluationLease(**values))
            session.flush()
            savepoint.commit()
            created += 1
        except IntegrityError:
            savepoint.rollback()
    if created:
        session.flush()
    return created


def claim_leases(
    session: Session,
    *,
    worker_id: str,
    now: datetime,
    batch_size: int,
    organisation_id: str | None = None,
    lease_ttl_seconds: int = LEASE_TTL_SECONDS,
) -> list[str]:
    """Claim a bounded batch of due leases.

    ``FOR UPDATE SKIP LOCKED`` on PostgreSQL makes concurrent runners disjoint; SQLite (tests and
    local use) gets a guarded per-row ``UPDATE … WHERE id = ? AND lease condition`` that only one
    writer can win.
    """
    dialect = session.get_bind().dialect.name
    due_condition = and_(
        SlaEvaluationLease.status.in_((LEASE_STATUS_PENDING, LEASE_STATUS_IDLE, LEASE_STATUS_CLAIMED)),
        SlaEvaluationLease.next_check_at <= now,
        or_(
            SlaEvaluationLease.lease_expires_at.is_(None),
            SlaEvaluationLease.lease_expires_at <= now,
        ),
    )
    stmt = select(SlaEvaluationLease.id).where(due_condition)
    if organisation_id:
        stmt = stmt.where(SlaEvaluationLease.organisation_id == organisation_id)
    stmt = stmt.order_by(SlaEvaluationLease.next_check_at.asc()).limit(batch_size)
    if dialect == "postgresql":
        stmt = stmt.with_for_update(skip_locked=True)
    candidate_ids = list(session.scalars(stmt).all())
    if not candidate_ids:
        return []
    expiry = now + timedelta(seconds=lease_ttl_seconds)
    claimed: list[str] = []
    for lease_id in candidate_ids:
        result = session.execute(
            update(SlaEvaluationLease)
            .where(
                SlaEvaluationLease.id == lease_id,
                SlaEvaluationLease.next_check_at <= now,
                or_(
                    SlaEvaluationLease.lease_expires_at.is_(None),
                    SlaEvaluationLease.lease_expires_at <= now,
                ),
            )
            .values(
                status=LEASE_STATUS_CLAIMED,
                lease_owner=worker_id,
                lease_expires_at=expiry,
                attempt_count=SlaEvaluationLease.attempt_count + 1,
                updated_at=now,
            )
        )
        if result.rowcount == 1:
            claimed.append(lease_id)
    session.commit()
    return claimed


# ══════════════════════════════════════════════════════════════════════════════
# Processing one lease
# ══════════════════════════════════════════════════════════════════════════════


@dataclass
class LeaseOutcome:
    kind: str  # processed | escalated | skipped | retried | failed | closed
    error_class: str = ""
    escalated: int = 0


def process_lease(
    session: Session,
    *,
    lease_id: str,
    worker_id: str,
    now: datetime,
    settings: Settings,
    next_interval_seconds: int = 300,
    run_id: str | None = None,
) -> LeaseOutcome:
    """Evaluate one claimed lease in its own transaction."""
    lease = session.get(SlaEvaluationLease, lease_id)
    if lease is None:
        session.rollback()
        return LeaseOutcome(kind="skipped")
    if lease.lease_owner not in (None, worker_id):
        # Somebody else holds it (its lease had not expired when we looked).
        session.rollback()
        return LeaseOutcome(kind="skipped")
    execution = session.get(WorkflowStageExecution, lease.stage_execution_id)
    instance = session.get(WorkflowInstance, lease.instance_id)
    if execution is None or instance is None:
        lease.status = LEASE_STATUS_CLOSED
        lease.terminal_reason = "stage_or_instance_missing"
        lease.lease_owner = None
        lease.lease_expires_at = None
        lease.updated_at = now
        session.commit()
        return LeaseOutcome(kind="closed")
    if (
        execution.status != "active"
        or execution.completed_at is not None
        or instance.status not in {"active", "paused", "blocked"}
    ):
        # The stage finished or the run was cancelled: stop monitoring, keep the row as history.
        lease.status = LEASE_STATUS_CLOSED
        lease.terminal_reason = f"stage_{execution.status}"
        lease.lease_owner = None
        lease.lease_expires_at = None
        lease.last_checked_at = now
        lease.next_check_at = now + timedelta(days=3650)
        lease.updated_at = now
        session.commit()
        return LeaseOutcome(kind="closed")
    project = session.get(Project, instance.project_id)
    if project is None:  # pragma: no cover - FK guarantees this
        lease.status = LEASE_STATUS_CLOSED
        lease.terminal_reason = "project_missing"
        lease.lease_owner = None
        lease.lease_expires_at = None
        lease.updated_at = now
        session.commit()
        return LeaseOutcome(kind="closed")
    version = session.get(WorkflowTemplateVersion, instance.template_version_id)
    stage = sla_service.stage_definition_for_version(version, execution.stage_key)
    try:
        evaluation, events = sla_service.evaluate_and_escalate(
            session,
            execution=execution,
            instance=instance,
            project=project,
            stage_target_minutes=stage.sla_target_minutes if stage is not None else None,
            stage_warning_pct=stage.sla_warning_pct if stage is not None else 75,
            now=now,
            commit=False,
            evaluation_run_id=run_id,
            lease_attempt=int(lease.attempt_count or 0) or None,
        )
        lease = session.get(SlaEvaluationLease, lease_id)
        assert lease is not None
        lease.status = LEASE_STATUS_PENDING
        lease.attempt_count = 0
        lease.lease_owner = None
        lease.lease_expires_at = None
        lease.last_checked_at = now
        lease.last_sla_state = str(evaluation.get("state") or "")
        lease.next_check_at = now + timedelta(seconds=max(30, next_interval_seconds))
        lease.last_error_class = ""
        lease.updated_at = now
        session.commit()
        if events:
            return LeaseOutcome(kind="escalated", escalated=len(events))
        return LeaseOutcome(kind="processed")
    except (SQLAlchemyError, ValueError, RuntimeError) as exc:
        session.rollback()
        error_class = _sanitize_error(exc)
        # Class name only: an SLA failure must never put a value, SQL fragment or tenant id in a log.
        logger.warning("sla_worker.lease_failed lease_id=%s error_class=%s", lease_id, error_class)
        lease = session.get(SlaEvaluationLease, lease_id)
        if lease is None:
            return LeaseOutcome(kind="failed", error_class=error_class)
        attempts = int(lease.attempt_count or 1)
        max_attempts = max(1, int(getattr(settings, "sla_worker_max_attempts", 5)))
        lease.last_error_class = error_class
        lease.last_error_at = now
        lease.lease_owner = None
        lease.lease_expires_at = None
        lease.updated_at = now
        if attempts >= max_attempts:
            lease.status = LEASE_STATUS_FAILED
            lease.terminal_reason = f"max_attempts_exceeded:{error_class}"
            lease.next_check_at = now + timedelta(days=3650)
            session.commit()
            return LeaseOutcome(kind="failed", error_class=error_class)
        lease.status = LEASE_STATUS_PENDING
        lease.next_check_at = now + timedelta(seconds=_backoff_seconds(attempts))
        session.commit()
        return LeaseOutcome(kind="retried", error_class=error_class)


# ══════════════════════════════════════════════════════════════════════════════
# One run
# ══════════════════════════════════════════════════════════════════════════════


def run_once(
    session_factory: Callable[[], Session],
    settings: Settings,
    *,
    worker_id: str | None = None,
    organisation_id: str | None = None,
    batch_size: int = DEFAULT_BATCH_SIZE,
    max_organisations: int = DEFAULT_MAX_ORGS,
    now_fn: Callable[[], datetime] = _now,
    next_interval_seconds: int = 300,
    mode: str = "once",
) -> SlaRunSummary:
    """Perform exactly one bounded evaluation pass and return its truthful summary."""
    worker_id = worker_id or f"sla-{uuid.uuid4().hex[:12]}"
    batch_size = max(1, min(int(batch_size or DEFAULT_BATCH_SIZE), MAX_BATCH_SIZE))
    now = ensure_utc(now_fn())
    summary = SlaRunSummary(run_id=new_run_id(), worker_id=worker_id, started_at=now, status="running")

    with session_factory() as session:
        run = SlaEvaluationRun(
            id=summary.run_id,
            organisation_id=organisation_id,
            worker_id=worker_id,
            mode=mode,
            status="running",
            batch_size=batch_size,
            max_organisations=int(max_organisations or 0),
            started_at=now,
        )
        session.add(run)
        session.commit()

    try:
        organisation_ids = _organisation_scope(
            session_factory, organisation_id=organisation_id, max_organisations=max_organisations
        )
        summary.organisations = tuple(organisation_ids)
        for org_id in organisation_ids:
            with session_factory() as session:
                summary.discovered += discover_leases(
                    session,
                    organisation_id=org_id,
                    limit=batch_size,
                    now=now,
                )
                summary.scanned += int(
                    session.scalar(
                        select(func.count())
                        .select_from(SlaEvaluationLease)
                        .where(
                            SlaEvaluationLease.organisation_id == org_id,
                            SlaEvaluationLease.status.in_(
                                (LEASE_STATUS_PENDING, LEASE_STATUS_IDLE, LEASE_STATUS_CLAIMED)
                            ),
                        )
                    )
                    or 0
                )
                session.commit()

            with session_factory() as session:
                claimed_ids = claim_leases(
                    session,
                    worker_id=worker_id,
                    now=now,
                    batch_size=batch_size,
                    organisation_id=org_id,
                )
            summary.claimed += len(claimed_ids)
            for lease_id in claimed_ids:
                with session_factory() as session:
                    try:
                        outcome = process_lease(
                            session,
                            lease_id=lease_id,
                            worker_id=worker_id,
                            now=now,
                            settings=settings,
                            next_interval_seconds=next_interval_seconds,
                            run_id=summary.run_id,
                        )
                    except (
                        SQLAlchemyError,
                        ValueError,
                        RuntimeError,
                    ) as exc:  # defensive: one poison row never aborts the batch
                        session.rollback()
                        summary.failed += 1
                        summary.error_class = summary.error_class or _sanitize_error(exc)
                        continue
                if outcome.kind in {"processed", "escalated"}:
                    summary.processed += 1
                    summary.escalated += outcome.escalated
                elif outcome.kind == "closed":
                    summary.closed += 1
                elif outcome.kind == "retried":
                    summary.retried += 1
                    summary.error_class = summary.error_class or outcome.error_class
                elif outcome.kind == "failed":
                    summary.failed += 1
                    summary.error_class = summary.error_class or outcome.error_class
                else:
                    summary.skipped += 1
        summary.status = "succeeded" if summary.failed == 0 else "failed"
    except (SQLAlchemyError, ValueError, RuntimeError) as exc:
        summary.status = "failed"
        summary.error_class = _sanitize_error(exc)
        logger.error("sla_worker.run_failed worker_id=%s error_class=%s", worker_id,
                     summary.error_class)

    summary.finished_at = ensure_utc(now_fn())
    summary.duration_ms = max(
        0, int((summary.finished_at - summary.started_at).total_seconds() * 1000)
    )
    with session_factory() as session:
        run = session.get(SlaEvaluationRun, summary.run_id)
        if run is not None:
            run.status = summary.status
            run.scanned = summary.scanned
            run.discovered = summary.discovered
            run.claimed = summary.claimed
            run.processed = summary.processed
            run.skipped = summary.skipped
            run.escalated = summary.escalated
            run.retried = summary.retried
            run.failed = summary.failed
            run.closed = summary.closed
            run.error_class = summary.error_class
            run.finished_at = summary.finished_at
            run.duration_ms = summary.duration_ms
            session.commit()
    return summary


def new_run_id() -> str:
    return str(uuid.uuid4())


def _organisation_scope(
    session_factory: Callable[[], Session],
    *,
    organisation_id: str | None,
    max_organisations: int,
) -> list[str]:
    if organisation_id:
        return [organisation_id]
    with session_factory() as session:
        rows = list(
            session.scalars(
                select(WorkflowStageExecution.organisation_id)
                .where(WorkflowStageExecution.status == "active")
                .group_by(WorkflowStageExecution.organisation_id)
                .order_by(WorkflowStageExecution.organisation_id)
            ).all()
        )
        if not rows:
            # No live work anywhere: still report the run, scoped to nothing.
            return []
        if max_organisations and max_organisations > 0:
            return rows[: int(max_organisations)]
        return rows


__all__ = [
    "DEFAULT_BATCH_SIZE",
    "LEASE_TTL_SECONDS",
    "MAX_BATCH_SIZE",
    "LeaseOutcome",
    "SlaRunSummary",
    "claim_leases",
    "discover_leases",
    "process_lease",
    "run_cli",
    "run_once",
]


def run_cli(argv: Sequence[str] | None = None) -> int:  # pragma: no cover - exercised by the module CLI
    parser = argparse.ArgumentParser(
        description="TMU CAT Platform run-once SLA evaluation worker (durable leases, no broker)"
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Perform exactly one bounded evaluation pass and exit (the supported invocation).",
    )
    parser.add_argument("--batch-size", type=int, default=DEFAULT_BATCH_SIZE)
    parser.add_argument(
        "--max-organisations",
        type=int,
        default=DEFAULT_MAX_ORGS,
        help="0 (default) processes every organisation in this database.",
    )
    parser.add_argument(
        "--organisation-id",
        default=None,
        help="Restrict the pass to one organisation (operational scoping).",
    )
    parser.add_argument("--next-interval-seconds", type=int, default=300)
    args = parser.parse_args(list(argv) if argv is not None else None)
    if not args.once:
        sys.stderr.write(
            "ERROR: this worker is run-once by design; pass --once. The platform provides no "
            "scheduler and this command does not start a loop.\n"
        )
        return 2

    from app.config import get_settings
    from app.db.session import DatabaseManager

    settings = get_settings()
    settings.validate_deployment_security()
    db_manager = DatabaseManager(settings)
    try:
        db_manager.initialize_for_runtime(create_tables_if_missing=False)
    except SQLAlchemyError as exc:
        sys.stderr.write(f"ERROR: database init failed ({_sanitize_error(exc)})\n")
        return 1
    summary = run_once(
        db_manager.session_factory,
        settings,
        organisation_id=args.organisation_id,
        batch_size=args.batch_size,
        max_organisations=args.max_organisations,
        next_interval_seconds=args.next_interval_seconds,
    )
    logger.info("sla_worker.summary %s", summary.as_dict())
    sys.stdout.write(
        "sla_scheduler run_id={run_id} status={status} scanned={scanned} discovered={discovered} "
        "claimed={claimed} processed={processed} escalated={escalated} skipped={skipped} "
        "retried={retried} failed={failed} closed={closed} organisations={orgs} "
        "duration_ms={duration_ms}\n".format(
            orgs=len(summary.organisations), **summary.as_dict()
        )
    )
    return 0 if summary.status == "succeeded" else 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(run_cli())
