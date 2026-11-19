"""Phase 18 — run-once CLI entry point for SLA evaluation.

Usage::

    python -m app.workers.sla_scheduler --once [--batch-size 100] [--organisation-id <uuid>]

Why run-once
------------
The Render web service in this repository is a single ``plan: starter`` container with SQLite on a
disk and **no cron service**. A long-lived loop inside the web dyno would either be killed on
restart, duplicated across instances, or silently stop — and a scheduler that silently stops makes
the UI's "automated" claim false. So the supported contract is:

* the worker does a bounded pass and exits with a truthful summary;
* idempotency lives in the database (lease compare-and-set, unique escalation identity), so running
  the command twice — or concurrently on two hosts — cannot duplicate alerts;
* the operator (or an external cron / platform job) chooses the cadence and owns its availability.

``--once`` is mandatory: without it the command refuses (exit code 2) rather than starting a loop.
The worker does not evaluate anything at import time and is not registered in the FastAPI lifespan.
"""

from __future__ import annotations

import sys

from app.services.sla_worker import run_cli

if __name__ == "__main__":
    sys.exit(run_cli(sys.argv[1:]))
