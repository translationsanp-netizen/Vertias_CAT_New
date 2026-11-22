"""Phase 22 — enterprise reporting, business intelligence and client reporting.

This package holds the *domain* half of reporting: the closed sets of report kinds and sections, the rules
for resolving a requested time window into a half-open UTC interval, and the canonical hashing used to make
a report snapshot reproduce exactly.

Nothing here touches the database. The aggregation itself is
:mod:`app.services.reporting_service` — deliberately a sibling of the phase-20/21 service modules rather
than a new persistence layer, because every number a report shows must come from the tables that already own
that fact.
"""

from app.reporting.windows import (
    DEFAULT_WINDOW_DAYS,
    MAX_WINDOW_DAYS,
    WINDOW_PRESETS,
    ResolvedWindow,
    resolve_window,
)
from app.reporting.catalogue import (
    EXPORT_FORMATS,
    REPORT_KINDS,
    REPORT_SECTIONS,
    SNAPSHOT_STATUSES,
    sections_for,
)

__all__ = [
    "DEFAULT_WINDOW_DAYS",
    "EXPORT_FORMATS",
    "MAX_WINDOW_DAYS",
    "REPORT_KINDS",
    "REPORT_SECTIONS",
    "SNAPSHOT_STATUSES",
    "ResolvedWindow",
    "WINDOW_PRESETS",
    "resolve_window",
    "sections_for",
]
