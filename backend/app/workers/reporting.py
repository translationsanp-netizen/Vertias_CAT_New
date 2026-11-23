"""Phase 23 — the scheduled-reporting tick, as a run-once command.

```bash
python -m app.workers.reporting --once                    # claim and run every due report window
python -m app.workers.reporting --once --dry-run --json   # report what would run, claim nothing
python -m app.workers.reporting --once --organisation-id <id> --max-windows 10
```

Why a command and not a loop
----------------------------
The same reason Phases 18–20 use run-once commands: a loop inside the web process is duplicated per
instance, killed on restart, and — worst — stops silently while the UI keeps claiming reports are on their
way. The contract is that one invocation does bounded work, writes evidence (a heartbeat and an execution
ledger), and exits with a truthful code. **Nothing here installs, enables or assumes a scheduler.**

Resulting distribution behaviour
--------------------------------
This command *generates* reports and *queues* their delivery through the Phase 19 outbox. It does not send
email: sending is the Phase 19 delivery worker's job
(``python -m app.workers.notification_delivery --once``, or the Phase 19/20 cycle). That separation is what
lets a deployment with no email transport record ``deferred`` rather than failing a generation, and it means
a scheduled report can never be marked sent by the process that assembled it.

Exit codes match the Phase 18/19/20 workers so one external scheduler can reason about all of them:

* ``0`` — the pass completed (including "nothing was due");
* ``1`` — a window failed, or the pass itself failed;
* ``2`` — misuse (no ``--once``): the command never starts a loop;
* ``3`` — another reporting tick holds the scope lock and this invocation claimed nothing.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence

from sqlalchemy.exc import SQLAlchemyError

from app.services.report_subscription_service import run_reporting_tick

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_MISUSE = 2
EXIT_LOCK_HELD = 3


def _format_summary(result: dict) -> str:
    return (
        "reporting status={status} exit={exit_code} provider={provider} heartbeat={heartbeat} "
        "subscriptions={subscriptions} due={due} claimed={claimed} completed={completed} "
        "failed={failed} deferred={deferred} missed={missed} stale_recovered={stale} "
        "dry_run={dry_run} lock={lock} lock_lost={lost} email={email}\n".format(
            status=result.get("status"),
            exit_code=result.get("exit_code"),
            provider=result.get("provider") or "-",
            heartbeat=result.get("heartbeat_id") or "-",
            subscriptions=result.get("subscriptions_evaluated", 0),
            due=result.get("due_windows", 0),
            claimed=result.get("executions_claimed", 0),
            completed=result.get("executions_completed", 0),
            failed=result.get("executions_failed", 0),
            deferred=result.get("executions_deferred", 0),
            missed=result.get("missed_windows", 0),
            stale=result.get("stale_recovered", 0),
            dry_run=result.get("mode") == "report_dry_run",
            lock=result.get("lock_key") or "-",
            lost=bool(result.get("scope_lost")),
            email=result.get("email_channel_state") or "-",
        )
    )


def run_cli(argv: Sequence[str] | None = None) -> int:  # pragma: no cover - exercised via subprocess
    parser = argparse.ArgumentParser(
        description=(
            "TMU CAT Platform scheduled-reporting tick: generate due subscription reports and queue their "
            "distribution. Run-once by design: this command does not start a loop and the platform "
            "installs no scheduler."
        )
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Run exactly one bounded pass and exit (the only supported invocation).",
    )
    parser.add_argument("--organisation-id", default=None)
    parser.add_argument("--max-windows", type=int, default=None)
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Report the windows that would be claimed without claiming, generating or queueing anything.",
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

    result = run_reporting_tick(
        db_manager.session_factory,
        settings,
        organisation_id=args.organisation_id,
        max_windows=args.max_windows,
        dry_run=bool(args.dry_run),
    )
    if args.json:
        sys.stdout.write(json.dumps(result, sort_keys=True, default=str) + "\n")
    else:
        sys.stdout.write(_format_summary(result))
    return int(result.get("exit_code", EXIT_FAILED))


def main() -> None:  # pragma: no cover - module entry point
    raise SystemExit(run_cli())


if __name__ == "__main__":  # pragma: no cover
    main()


__all__ = ["EXIT_FAILED", "EXIT_LOCK_HELD", "EXIT_MISUSE", "EXIT_OK", "run_cli"]
