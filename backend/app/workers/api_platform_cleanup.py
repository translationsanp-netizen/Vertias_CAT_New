"""Phase 25 — run-once CLI entry point for API platform retention cleanup.

Usage::

    python -m app.workers.api_platform_cleanup --once [--batch-size N] [--max-batches N] [--json]

Why run-once, and why it is not registered in the lifespan
----------------------------------------------------------
The same reason every other worker in this repository is a command: this deployment has no cron service, and a loop
inside the web process would be duplicated per instance, killed on restart, or silently stop — and a cleanup that
silently stops is invisible until a table is enormous.

The three retention policies are bounded per call and this worker performs at most ``--max-batches`` batches per
table, so one invocation has a predictable ceiling. ``more_work_remaining`` in the summary says honestly whether the
ceiling was hit; running the command again continues the work.

Nothing is destroyed ahead of its policy:

* rate-limit buckets only once expired (never a live window's counter);
* idempotency records only once expired (the point at which a replay stops being answerable);
* webhook deliveries only in a terminal status and past the retention window (a retrying delivery is never
  collected).
"""

from __future__ import annotations

import sys

from app.services.api_platform_cleanup import run_cli

if __name__ == "__main__":
    sys.exit(run_cli(sys.argv[1:]))
