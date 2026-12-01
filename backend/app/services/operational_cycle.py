"""Phase 19 — safe operational ordering of the two run-once workers.

Why an orchestrator exists
--------------------------
Phase 18 evaluates SLAs and raises escalations. Phase 19 delivers them. If the two commands are
invoked independently and the delivery command runs first, every escalation raised by the following
SLA pass waits a full interval before anyone is emailed about it. :func:`run_cycle` runs them in the
order that makes an alert raised in this cycle eligible for delivery **in the same cycle**:

    sla evaluation  ->  notification delivery

Overlap prevention
------------------
Two overlapping cycles are prevented by a single compare-and-set statement against
``operational_job_locks``:

```sql
INSERT INTO operational_job_locks (lock_key, owner, acquired_at, expires_at)
VALUES (:key, :owner, :now, :expiry)
ON CONFLICT (lock_key) DO UPDATE
   SET owner = :owner, acquired_at = :now, expires_at = :expiry, released_at = NULL
 WHERE operational_job_locks.expires_at <= :now OR operational_job_locks.released_at IS NOT NULL
RETURNING lock_key
```

That is atomic on both SQLite and PostgreSQL 16, needs no broker and no advisory-lock portability
work, and the row it holds is *leased*: a crashed cycle leaves an expired lock that the next
invocation re-acquires instead of blocking for ever.

It is deliberately **not** the only safety net: the SLA worker's leases and the delivery worker's
leases are the real idempotency guarantees. The lock is there so an operator does not pay for two
overlapping passes, not because correctness depends on it.
"""

from __future__ import annotations

import json
import sys
import uuid
from collections.abc import Callable, Sequence
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import OperationalJobLock, ensure_utc, utcnow
from app.services import notification_worker, sla_worker
from app.services.email_transport import EmailTransport

CYCLE_LOCK_KEY = "operational_cycle"
EXIT_OK = 0
EXIT_STEP_FAILED = 1
EXIT_MISUSE = 2
EXIT_LOCK_HELD = 3


def acquire_lock(
    session: Session,
    *,
    lock_key: str = CYCLE_LOCK_KEY,
    owner: str,
    now: datetime,
    ttl_seconds: int,
    note: str = "",
) -> bool:
    """Try to take the cycle lock. Returns ``True`` only if this caller now owns it."""
    expires_at = now + timedelta(seconds=max(30, int(ttl_seconds)))
    values = {
        "lock_key": lock_key,
        "owner": owner,
        "note": note[:255],
        "acquired_at": now,
        "expires_at": expires_at,
        "released_at": None,
    }
    dialect = session.get_bind().dialect.name
    if dialect == "postgresql":
        from sqlalchemy.dialects.postgresql import insert as dialect_insert
    elif dialect == "sqlite":
        from sqlalchemy.dialects.sqlite import insert as dialect_insert
    else:  # pragma: no cover - only SQLite and PostgreSQL are supported targets
        dialect_insert = None
    if dialect_insert is not None:
        statement = (
            dialect_insert(OperationalJobLock)
            .values(**values)
            .on_conflict_do_update(
                index_elements=["lock_key"],
                set_={
                    "owner": values["owner"],
                    "note": values["note"],
                    "acquired_at": values["acquired_at"],
                    "expires_at": values["expires_at"],
                    "released_at": None,
                },
                where=(
                    (OperationalJobLock.expires_at <= now)
                    | (OperationalJobLock.released_at.is_not(None))
                ),
            )
            .returning(OperationalJobLock.lock_key)
        )
        acquired = session.execute(statement).scalar() is not None
        session.commit()
        return acquired
    savepoint = session.begin_nested()
    try:
        session.add(OperationalJobLock(**values))
        session.flush()
        savepoint.commit()
        session.commit()
        return True
    except IntegrityError:
        savepoint.rollback()
        session.rollback()
        return False


def lock_key_for_organisation(organisation_id: str | None) -> str:
    """Per-tenant cycle lock. ``None`` keeps the Phase 19 single-database key unchanged."""
    return CYCLE_LOCK_KEY if not organisation_id else f"{CYCLE_LOCK_KEY}:{organisation_id}"


def release_lock(
    session: Session, *, lock_key: str = CYCLE_LOCK_KEY, owner: str, now: datetime
) -> bool:
    """Release the lock if (and only if) this caller still owns it."""
    result = session.execute(
        update(OperationalJobLock)
        .where(
            OperationalJobLock.lock_key == lock_key,
            OperationalJobLock.owner == owner,
        )
        .values(released_at=now)
    )
    session.commit()
    return result.rowcount == 1


def renew_lock(
    session: Session,
    *,
    lock_key: str = CYCLE_LOCK_KEY,
    owner: str,
    now: datetime,
    ttl_seconds: int,
) -> bool:
    """Extend a lock **this caller still owns and that has not expired**. Owner-fenced, single statement.

    ``acquire_lock`` hands out a *leased* row, so a lock that is not renewed expires and may legitimately
    be taken by the next invocation. A holder that outlives its TTL therefore has to keep its lease alive,
    and the only way to do that is a conditional renewal that matches on ownership **and** on the lease
    still being live:

    * ``lock_key = :key``: it renews the exact row it holds;
    * ``owner = :owner``: it can never extend (or resurrect) a lock some later owner took;
    * ``released_at IS NULL``: a released lock is not renewed back into existence;
    * ``expires_at > :now``: an **expired** lease is never renewable, even when the ``owner`` column still
      matches. Expiry is what makes the lock a lease: a process paused beyond its TTL has genuinely lost
      ownership, whether or not a challenger has already taken the row. Without this predicate a frozen
      holder could resume and "renew" a dead lease, quietly breaking the guarantee that ownership ends
      when the TTL does;
    * ``acquired_at <= :now``: renewal only moves the deadline *forward*, so the
      ``expires_at >= acquired_at`` check constraint can never be violated by a clock that stepped back.

    Returns ``True`` only when this statement matched the row, i.e. this owner still holds a live lease.
    ``False`` means the caller has lost the lock and must stop acting under it.
    """
    deadline = now + timedelta(seconds=max(30, int(ttl_seconds)))
    result = session.execute(
        update(OperationalJobLock)
        .where(
            OperationalJobLock.lock_key == lock_key,
            OperationalJobLock.owner == owner,
            OperationalJobLock.released_at.is_(None),
            OperationalJobLock.acquired_at <= now,
            # A lease that has already expired is gone: renewal may extend a live lock, never resurrect a
            # dead one. This is the predicate that makes "frozen longer than the TTL loses ownership" true
            # instead of merely documented.
            OperationalJobLock.expires_at > now,
        )
        .values(expires_at=deadline)
        .execution_options(synchronize_session=False)
    )
    session.commit()
    return result.rowcount == 1


def lock_status(session: Session, *, lock_key: str = CYCLE_LOCK_KEY, now: datetime) -> dict[str, Any]:
    row = session.get(OperationalJobLock, lock_key)
    if row is None:
        return {"lock_key": lock_key, "held": False, "owner": None, "expires_at": None}
    held = row.released_at is None and ensure_utc(row.expires_at) > now
    return {
        "lock_key": lock_key,
        "held": held,
        "owner": row.owner,
        "acquired_at": ensure_utc(row.acquired_at).isoformat() if row.acquired_at else None,
        "expires_at": ensure_utc(row.expires_at).isoformat() if row.expires_at else None,
        "released_at": ensure_utc(row.released_at).isoformat() if row.released_at else None,
    }


def run_cycle(
    session_factory: Callable[[], Session],
    settings: Settings,
    *,
    transport: EmailTransport | None = None,
    worker_id: str | None = None,
    organisation_id: str | None = None,
    sla_batch_size: int | None = None,
    delivery_batch_size: int | None = None,
    max_organisations: int = 0,
    now_fn: Callable[[], datetime] = utcnow,
    lock_ttl_seconds: int | None = None,
    acquire: bool = True,
    lock_key: str | None = None,
) -> dict[str, Any]:
    """Run SLA evaluation and then notification delivery as one guarded cycle.

    ``lock_key`` scopes the overlap lock. The default keeps the Phase 19 single-database behaviour
    (``operational_cycle``); Phase 20's scheduler passes a per-organisation key so two ticks evaluating
    different tenants do not block each other, while two ticks evaluating the *same* tenant still cannot
    run a cycle concurrently.
    """
    owner = worker_id or f"cycle-{uuid.uuid4().hex[:12]}"
    started = ensure_utc(now_fn()) or utcnow()
    ttl = int(lock_ttl_seconds or settings.operational_cycle_lock_seconds or 900)
    resolved_lock_key = lock_key or CYCLE_LOCK_KEY
    result: dict[str, Any] = {
        "worker_id": owner,
        "started_at": started.isoformat(),
        "ordering": ["sla_evaluation", "notification_delivery"],
        "steps": [],
        "first_step_failed": False,
        "lock_key": resolved_lock_key,
        "lock_acquired": False,
        "status": "unknown",
        "exit_code": EXIT_OK,
        "sla": None,
        "delivery": None,
        "error_class": "",
    }

    if acquire:
        with session_factory() as session:
            result["lock_acquired"] = acquire_lock(
                session,
                lock_key=resolved_lock_key,
                owner=owner,
                now=started,
                ttl_seconds=ttl,
                note="operational cycle",
            )
        if not result["lock_acquired"]:
            with session_factory() as session:
                result["lock"] = lock_status(session, lock_key=resolved_lock_key, now=started)
            result["status"] = "skipped_locked"
            result["exit_code"] = EXIT_LOCK_HELD
            result["note"] = (
                "Another operational cycle holds the lock; this invocation did nothing. The "
                "run-once workers are also lease-based, so a lock miss never loses work."
            )
            result["finished_at"] = (ensure_utc(now_fn()) or utcnow()).isoformat()
            return result

    try:
        sla_summary = sla_worker.run_once(
            session_factory,
            settings,
            organisation_id=organisation_id,
            batch_size=sla_batch_size or settings.sla_worker_batch_size,
            max_organisations=max_organisations,
            now_fn=now_fn,
            next_interval_seconds=settings.sla_worker_next_interval_seconds,
        )
        result["sla"] = sla_summary.as_dict()
        result["steps"].append(
            {
                "order": 1,
                "name": "sla_evaluation",
                "ran": True,
                "status": sla_summary.status,
                "error_class": sla_summary.error_class,
            }
        )
        result["first_step_failed"] = sla_summary.status != "succeeded"
        delivery_summary = notification_worker.run_once(
            session_factory,
            settings,
            transport=transport,
            worker_id=f"{owner}-delivery",
            organisation_id=organisation_id,
            batch_size=delivery_batch_size,
            max_organisations=max_organisations,
            now_fn=now_fn,
        )
        result["delivery"] = delivery_summary.as_dict()
        result["steps"].append(
            {
                "order": 2,
                "name": "notification_delivery",
                "ran": True,
                "status": delivery_summary.status,
                "error_class": delivery_summary.error_class,
            }
        )
        # Order 3 — Phase 25 retention cleanup. It runs *after* delivery so a delivery this cycle made terminal is
        # still inside its retention window, and it is included here so the retention policies have an execution
        # path in deployments that already invoke the operational cycle, without a second scheduler to forget.
        # It cannot lose work: every policy is bounded and idempotent, and a failure here is reported separately
        # rather than being allowed to fail the delivery steps.
        cleanup_summary = None
        if settings.api_platform_enabled:
            from app.services.api_platform_cleanup import run_once as run_cleanup_once

            cleanup_summary = run_cleanup_once(session_factory, settings)
            result["cleanup"] = cleanup_summary.as_dict()
            result["steps"].append(
                {
                    "order": 3,
                    "name": "api_platform_cleanup",
                    "ran": True,
                    "status": cleanup_summary.status,
                    "error_class": cleanup_summary.error_class,
                }
            )
        failed = sla_summary.status != "succeeded" or delivery_summary.status != "succeeded"
        result["status"] = "failed" if failed else "succeeded"
        result["exit_code"] = EXIT_STEP_FAILED if failed else EXIT_OK
        if failed:
            result["error_class"] = (
                sla_summary.error_class or delivery_summary.error_class or "step_failed"
            )
    except (SQLAlchemyError, ValueError, RuntimeError) as exc:
        result["status"] = "failed"
        result["exit_code"] = EXIT_STEP_FAILED
        result["error_class"] = type(exc).__name__[:120]
        # A step that raised did not complete. Recorded explicitly so a caller can never read a failed
        # first step as "delivery happened, therefore the cycle succeeded".
        ran = {step["name"] for step in result["steps"]}
        if "sla_evaluation" not in ran:
            result["steps"].append(
                {
                    "order": 1,
                    "name": "sla_evaluation",
                    "ran": False,
                    "status": "failed",
                    "error_class": result["error_class"],
                }
            )
            result["first_step_failed"] = True
        if "notification_delivery" not in ran:
            result["steps"].append(
                {
                    "order": 2,
                    "name": "notification_delivery",
                    "ran": False,
                    "status": "not_run",
                    "error_class": "",
                }
            )
        if settings.api_platform_enabled and "api_platform_cleanup" not in ran:
            result["steps"].append(
                {
                    "order": 3,
                    "name": "api_platform_cleanup",
                    "ran": False,
                    "status": "not_run",
                    "error_class": "",
                }
            )
    finally:
        if acquire:
            with session_factory() as session:
                result["lock_released"] = release_lock(
                    session,
                    lock_key=resolved_lock_key,
                    owner=owner,
                    now=ensure_utc(now_fn()) or utcnow(),
                )
    result["finished_at"] = (ensure_utc(now_fn()) or utcnow()).isoformat()
    return result


def run_cli(argv: Sequence[str] | None = None) -> int:  # pragma: no cover - exercised via subprocess
    import argparse

    parser = argparse.ArgumentParser(
        description=(
            "TMU CAT Platform run-once operational cycle: SLA evaluation, then notification delivery."
        )
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Run exactly one guarded cycle and exit (the supported invocation).",
    )
    parser.add_argument("--sla-batch-size", type=int, default=None)
    parser.add_argument("--delivery-batch-size", type=int, default=None)
    parser.add_argument("--max-organisations", type=int, default=0)
    parser.add_argument("--organisation-id", default=None)
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print the structured summary as JSON (default is a one-line summary per step).",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)
    if not args.once:
        sys.stderr.write(
            "ERROR: this command is run-once by design; pass --once. The platform provides no "
            "scheduler and this command does not start a loop.\n"
        )
        return EXIT_MISUSE

    from app.config import get_settings
    from app.db.session import DatabaseManager

    settings = get_settings()
    settings.validate_deployment_security()
    db_manager = DatabaseManager(settings)
    try:
        db_manager.initialize_for_runtime(create_tables_if_missing=False)
    except SQLAlchemyError as exc:
        sys.stderr.write(f"ERROR: database init failed ({type(exc).__name__})\n")
        return EXIT_STEP_FAILED
    result = run_cycle(
        db_manager.session_factory,
        settings,
        organisation_id=args.organisation_id,
        sla_batch_size=args.sla_batch_size,
        delivery_batch_size=args.delivery_batch_size,
        max_organisations=args.max_organisations,
    )
    if args.json:
        sys.stdout.write(json.dumps(result, sort_keys=True) + "\n")
    else:
        sla = result.get("sla") or {}
        delivery = result.get("delivery") or {}
        sys.stdout.write(
            "operational_cycle status={status} lock_acquired={lock} "
            "sla(status={sla_status} discovered={sla_discovered} escalated={sla_escalated}) "
            "delivery(status={delivery_status} claimed={claimed} delivered={delivered} "
            "deferred={deferred} retried={retried} failed={failed})\n".format(
                status=result.get("status"),
                lock=result.get("lock_acquired"),
                sla_status=sla.get("status", "-"),
                sla_discovered=sla.get("discovered", "-"),
                sla_escalated=sla.get("escalated", "-"),
                delivery_status=delivery.get("status", "-"),
                claimed=delivery.get("claimed", "-"),
                delivered=delivery.get("delivered", "-"),
                deferred=delivery.get("deferred", "-"),
                retried=delivery.get("retried", "-"),
                failed=delivery.get("failed", "-"),
            )
        )
    return int(result.get("exit_code", EXIT_STEP_FAILED))


__all__ = [
    "CYCLE_LOCK_KEY",
    "EXIT_LOCK_HELD",
    "EXIT_MISUSE",
    "EXIT_OK",
    "EXIT_STEP_FAILED",
    "acquire_lock",
    "lock_key_for_organisation",
    "lock_status",
    "release_lock",
    "renew_lock",
    "run_cli",
    "run_cycle",
]
