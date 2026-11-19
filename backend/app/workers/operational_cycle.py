"""Phase 19 — run-once CLI entry point for the guarded operational cycle.

Usage::

    python -m app.workers.operational_cycle --once [--json]

Runs SLA evaluation and then notification delivery in one cycle, under a database lock, so an
escalation raised by the SLA pass is eligible for email in the *same* cycle. Exit codes:

===== ==========================================================================
0     every step succeeded
1     at least one step reported a failure (details in the structured summary)
2     invoked without ``--once`` (unsupported: this command never starts a loop)
3     another operational cycle holds the lock; this invocation did nothing
===== ==========================================================================

The individual commands remain available and are equally supported; this wrapper only fixes the
ordering and the overlap guard. Nothing is registered in the FastAPI lifespan.
"""

from __future__ import annotations

import sys

from app.services.operational_cycle import run_cli

if __name__ == "__main__":
    sys.exit(run_cli(sys.argv[1:]))
