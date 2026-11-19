"""Out-of-request durable workers.

Phase 18 adds the SLA evaluation worker here rather than in ``app/main.py``'s lifespan: the platform
provides no scheduler, so scheduled evaluation is an explicitly invoked run-once command
(``python -m app.workers.sla_scheduler --once``) and never a per-process background loop.
"""

from __future__ import annotations

__all__ = []
