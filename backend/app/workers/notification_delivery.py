"""Phase 19 — run-once CLI entry point for notification delivery.

Usage::

    python -m app.workers.notification_delivery --once [--batch-size N] [--organisation-id <uuid>]

Why run-once
------------
The Render web service in this repository is a single ``plan: starter`` container with SQLite on a
disk and **no cron service** (see ``render.yaml``). A delivery loop inside the web process would be
duplicated per instance, killed on restart, or silently stop — and a sender that silently stops is
worse than one that never started, because the UI would keep claiming messages were on their way.

So the contract is:

* one bounded pass over the durable outbox, then exit with a truthful summary;
* idempotency and crash-safety live in the database (lease compare-and-set, terminal statuses,
  immutable attempt history), so running the command twice — or concurrently on two hosts — cannot
  deliver the same notification twice;
* the operator (or an external cron / platform job) chooses the cadence and owns its availability.

``--once`` is mandatory: without it the command refuses (exit code 2). Nothing is delivered at import
time and nothing is registered in the FastAPI lifespan.
"""

from __future__ import annotations

import sys

from app.services.notification_worker import run_cli

if __name__ == "__main__":
    sys.exit(run_cli(sys.argv[1:]))
