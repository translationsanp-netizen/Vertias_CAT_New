"""Phase 20 — the scheduler tick, as a run-once command.

This is the *only* supported way to make scheduled operations happen, and it is deliberately a command
rather than a loop:

```bash
python -m app.workers.scheduler --once                 # claim and run every due window
python -m app.workers.scheduler --once --dry-run --json # report what would run, claim nothing
python -m app.workers.scheduler --once --organisation-id <id>
```

Exit codes match the Phase 18/19 workers so an external scheduler can reason about them uniformly:

* ``0`` — the tick completed (including "nothing was due": a tick that has nothing to do is a success);
* ``1`` — a window failed, or the tick itself failed;
* ``2`` — misuse (no ``--once``); the command never starts a loop;
* ``3`` — another tick holds the scope lock and this invocation claimed nothing.

Nothing here installs, enables or assumes a scheduler. If nobody invokes this command, no window is
claimed, the health payload reports a stale heartbeat, and the dashboard says so in words.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence

from sqlalchemy.exc import SQLAlchemyError

from app.services.schedule_service import run_tick

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_MISUSE = 2
EXIT_LOCK_HELD = 3


def _format_summary(result: dict) -> str:
    return (
        "scheduler status={status} exit={exit_code} provider={provider} "
        "heartbeat={heartbeat} schedules={schedules} due={due} claimed={claimed} "
        "completed={completed} failed={failed} deferred={deferred} missed={missed} "
        "stale_recovered={stale} dry_run={dry_run} lock={lock} lock_renewals={renewals} "
        "scopes_deferred={deferred_scopes} scope_lost={scope_lost}\n".format(
            status=result.get("status"),
            exit_code=result.get("exit_code"),
            provider=result.get("provider") or "-",
            heartbeat=result.get("heartbeat_id") or "-",
            schedules=result.get("schedules_evaluated", 0),
            due=result.get("due_windows", 0),
            claimed=result.get("executions_claimed", 0),
            completed=result.get("executions_completed", 0),
            failed=result.get("executions_failed", 0),
            deferred=result.get("executions_deferred", 0),
            missed=result.get("missed_windows", 0),
            stale=result.get("stale_recovered", 0),
            dry_run=bool(result.get("dry_run")),
            # A tick's authority is part of its evidence: which scope it held, whether it renewed that
            # lock while running, and whether it lost it (and therefore stopped claiming).
            lock=result.get("lock_key") or "-",
            renewals=result.get("tick_lock_renewals", 0),
            deferred_scopes=len(result.get("scopes_deferred") or []),
            scope_lost=bool(result.get("scope_lost")),
        )
    )


def run_cli(argv: Sequence[str] | None = None) -> int:  # pragma: no cover - exercised via subprocess
    parser = argparse.ArgumentParser(
        description=(
            "TMU CAT Platform operations scheduler tick: claim due schedule windows and run the "
            "operational cycle (SLA evaluation, then notification delivery). Run-once by design: this "
            "command does not start a loop and the platform installs no scheduler."
        )
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Run exactly one bounded tick and exit (the supported invocation).",
    )
    parser.add_argument("--organisation-id", default=None)
    parser.add_argument("--max-windows", type=int, default=None)
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Report the windows that would be claimed without claiming or running them.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print the structured summary as JSON (default is a one-line summary).",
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
        return EXIT_FAILED

    result = run_tick(
        db_manager.session_factory,
        settings,
        organisation_id=args.organisation_id,
        max_windows=args.max_windows,
        dry_run=bool(args.dry_run),
    )
    if args.json:
        sys.stdout.write(json.dumps(result, sort_keys=True) + "\n")
    else:
        sys.stdout.write(_format_summary(result))
    return int(result.get("exit_code", EXIT_FAILED))


def main() -> None:  # pragma: no cover - module entry point
    raise SystemExit(run_cli())


if __name__ == "__main__":  # pragma: no cover
    main()


__all__ = ["EXIT_FAILED", "EXIT_LOCK_HELD", "EXIT_MISUSE", "EXIT_OK", "run_cli"]
