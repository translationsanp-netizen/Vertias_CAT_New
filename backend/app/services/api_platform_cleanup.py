"""Phase 25 — the retention policies' execution path.

The gap this closes
-------------------
Phase 25 defined three cleanup functions (rate-limit buckets, idempotency records, terminal webhook deliveries) and
a retention setting for each, but nothing invoked them. A retention policy with no worker is a comment: the tables
grow until someone notices, and the "bounded retention" claim is untrue in the only sense that matters.

Shape
-----
Deliberately the same shape as the other run-once workers in this repository (``notification_delivery``,
``operational_cycle``, ``scheduler``), for the reason those documents give: the deployment has no cron service, so a
loop inside the web process would be duplicated per instance or silently stop. Instead the command makes **one
bounded pass** and exits with a truthful summary, and the operator (or a platform job) owns the cadence.

Why each pass is bounded
------------------------
An unbounded ``DELETE`` after a long outage would take locks on hot tables and could hold a transaction open for
minutes. Each function deletes at most ``limit`` rows per call and this worker loops a bounded number of batches per
run, so a single invocation has a predictable ceiling and the next invocation continues where this one stopped.

Why nothing here is destructive beyond what its own policy says
---------------------------------------------------------------
* Buckets: deleted only once ``expires_at`` has passed — past the retention window, so no live window's counter is
  ever reset by cleanup.
* Idempotency records: deleted only once expired, which is exactly the point at which a replay stops being
  answerable. Deleting them earlier would make a legitimate retry re-execute its side effect.
* Webhook deliveries: deleted only in a **terminal** status and only past the retention window. A pending or
  retrying delivery is never collected — that would silently drop an event an administrator is still owed.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import utcnow

logger = logging.getLogger("app.services.api_platform_cleanup")

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_MISUSE = 2

#: Rows deleted per statement. Small enough that one statement never holds a long lock on a hot table.
DEFAULT_BATCH_SIZE = 500
#: Batches per run. This is what bounds a single invocation: 10 × 500 = at most 5,000 rows per table per run.
DEFAULT_MAX_BATCHES = 10


@dataclass
class CleanupSummary:
    """A truthful account of what one run did, and what it deliberately did not finish."""

    batches: int = 0
    rate_limit_buckets: int = 0
    idempotency_records: int = 0
    webhook_deliveries: int = 0
    #: ``True`` when a batch came back full, i.e. more rows remain than this run's ceiling allowed.
    more_work_remaining: bool = False
    status: str = "succeeded"
    error_class: str = ""
    per_table: dict[str, int] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "batches": self.batches,
            "rate_limit_buckets": self.rate_limit_buckets,
            "idempotency_records": self.idempotency_records,
            "webhook_deliveries": self.webhook_deliveries,
            "more_work_remaining": self.more_work_remaining,
            "error_class": self.error_class,
        }


def run_once(
    session_factory: Callable[[], Session],
    settings: Settings,
    *,
    batch_size: int | None = None,
    max_batches: int | None = None,
    now_fn: Callable[[], Any] = utcnow,
) -> CleanupSummary:
    """One bounded cleanup pass across all three retention policies."""
    from app.api_platform.idempotency import purge_expired_records
    from app.api_platform.rate_limit import purge_expired_buckets
    from app.api_platform.webhooks import purge_old_deliveries

    resolved_batch = max(1, min(int(batch_size or DEFAULT_BATCH_SIZE), 5_000))
    resolved_batches = max(1, min(int(max_batches or DEFAULT_MAX_BATCHES), 100))
    summary = CleanupSummary()

    # (label, callable) so adding a fourth policy later is one line rather than a fourth copy of this loop.
    policies = (
        ("rate_limit_buckets", lambda db: purge_expired_buckets(db, settings=settings, limit=resolved_batch)),
        ("idempotency_records", lambda db: purge_expired_records(db, limit=resolved_batch)),
        ("webhook_deliveries", lambda db: purge_old_deliveries(db, settings=settings, limit=resolved_batch)),
    )

    for label, purge in policies:
        removed_total = 0
        for _batch in range(resolved_batches):
            with session_factory() as session:
                try:
                    removed = purge(session)
                    session.commit()
                except SQLAlchemyError as exc:
                    session.rollback()
                    # One failing table must not stop the others: a poisoned retention policy would otherwise
                    # silently disable every other cleanup for as long as it kept failing.
                    summary.status = "failed"
                    summary.error_class = type(exc).__name__[:120]
                    logger.warning(
                        "api_platform_cleanup.batch_failed table=%s error_class=%s",
                        label,
                        type(exc).__name__,
                    )
                    break
            summary.batches += 1
            removed_total += removed
            if removed < resolved_batch:
                # A short batch means the table is drained as far as this policy is concerned.
                break
        setattr(summary, label, removed_total)
        summary.per_table[label] = removed_total
        if removed_total >= resolved_batch * resolved_batches:
            # Hit this run's ceiling: say so rather than implying everything was collected.
            summary.more_work_remaining = True

    return summary


def run_cli(argv: Sequence[str] | None = None) -> int:  # pragma: no cover - exercised via subprocess
    parser = argparse.ArgumentParser(
        description=(
            "TMU CAT API platform run-once retention cleanup (rate-limit buckets, idempotency records, "
            "terminal webhook deliveries)"
        )
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Perform exactly one bounded cleanup pass and exit (the supported invocation).",
    )
    parser.add_argument("--batch-size", type=int, default=None)
    parser.add_argument("--max-batches", type=int, default=None)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(list(argv) if argv is not None else None)
    if not args.once:
        sys.stderr.write(
            "ERROR: this worker is run-once by design; pass --once. The platform provides no scheduler and this "
            "command does not start a loop. Invoke it from cron, a platform job, or the operational cycle.\n"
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
        return EXIT_FAILED

    summary = run_once(
        db_manager.session_factory,
        settings,
        batch_size=args.batch_size,
        max_batches=args.max_batches,
    )
    logger.info("api_platform_cleanup.summary %s", summary.as_dict())
    if args.json:
        sys.stdout.write(json.dumps(summary.as_dict(), sort_keys=True) + "\n")
    else:
        sys.stdout.write(
            "api-platform-cleanup "
            f"status={summary.status} batches={summary.batches} "
            f"buckets={summary.rate_limit_buckets} "
            f"idempotency={summary.idempotency_records} "
            f"deliveries={summary.webhook_deliveries} "
            f"more_work_remaining={str(summary.more_work_remaining).lower()}\n"
        )
    return EXIT_OK if summary.status == "succeeded" else EXIT_FAILED


__all__ = ["CleanupSummary", "DEFAULT_BATCH_SIZE", "DEFAULT_MAX_BATCHES", "run_cli", "run_once"]
