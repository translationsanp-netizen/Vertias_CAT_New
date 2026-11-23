"""A closed, versioned catalogue of report kinds and sections.

A report is identified by a **kind** (what question it answers) and carries a list of **sections** (the
blocks that answer it). Both are closed sets, for the same reason the MQM taxonomy is closed: an
exported PDF is a document somebody may rely on months later, so the set of things it can contain must not
depend on what happened to be in the database when it was generated.

Sections are declared as data rather than being inferred from the payload so that:

* the API can reject an unknown section name instead of silently ignoring it (a silently ignored filter is
  how a caller ends up believing a report covers something it does not);
* a stored snapshot records *which* sections it contains, so a reader can tell "this report had no quality
  section" from "this report's quality section was empty";
* the frontend and the exporters render from the same list.
"""

from __future__ import annotations

from typing import Final

#: The report kinds. One per view in the reporting workspace.
#:
#: ``operational`` (Phase 23) is a first-class kind rather than a fourth section bolted onto ``executive``
#: because the question it answers — "is the platform's own execution healthy, and are we meeting our SLA
#: and delivery commitments" — is the one an operations lead subscribes to on a weekly cadence. It is
#: composed *entirely of Phase 22 sections*; no new aggregation exists for it.
REPORT_KINDS: Final[tuple[str, ...]] = (
    "executive",
    "project",
    "quality",
    "operational",
    "client_delivery",
)

REPORT_KIND_LABELS: Final[dict[str, str]] = {
    "executive": "Executive portfolio report",
    "project": "Project reporting",
    "quality": "Linguistic quality reporting",
    "operational": "Operational execution report",
    "client_delivery": "Client delivery report",
}

#: Every section a report can carry, with the kinds that may contain it.
REPORT_SECTIONS: Final[dict[str, tuple[str, ...]]] = {
    "portfolio_health": ("executive",),
    "delivery_performance": ("executive", "project", "operational", "client_delivery"),
    "sla_compliance": ("executive", "project", "operational"),
    "quality_trends": ("executive", "quality"),
    "operational_health": ("executive", "operational"),
    "progress": ("project", "client_delivery"),
    "blockers": ("project",),
    "delivery_history": ("project", "client_delivery"),
    "quality_detail": ("quality",),
    "calibration": ("quality",),
    "improvement": ("quality",),
    "milestones": ("client_delivery",),
}

#: The order sections are rendered in, so two payloads with the same content hash identically.
SECTION_ORDER: Final[tuple[str, ...]] = (
    "portfolio_health",
    "delivery_performance",
    "sla_compliance",
    "quality_trends",
    "operational_health",
    "progress",
    "blockers",
    "delivery_history",
    "quality_detail",
    "calibration",
    "improvement",
    "milestones",
)

#: Default section set per kind. A caller may narrow this, never widen it.
DEFAULT_SECTIONS: Final[dict[str, tuple[str, ...]]] = {
    "executive": (
        "portfolio_health",
        "delivery_performance",
        "sla_compliance",
        "quality_trends",
        "operational_health",
    ),
    "project": ("progress", "delivery_performance", "sla_compliance", "blockers", "delivery_history"),
    "quality": ("quality_detail", "quality_trends", "calibration", "improvement"),
    "operational": ("operational_health", "sla_compliance", "delivery_performance"),
    "client_delivery": ("progress", "delivery_history", "delivery_performance", "milestones"),
}

EXPORT_FORMATS: Final[tuple[str, ...]] = ("json", "csv", "pdf")

SNAPSHOT_STATUSES: Final[tuple[str, ...]] = ("final", "revoked")

#: Kinds a client account may ever request. Enforcement lives in the service; this is the declaration the
#: service and the tests both read, so the two cannot drift apart.
CLIENT_ALLOWED_KINDS: Final[tuple[str, ...]] = ("client_delivery",)

#: Kinds a subscription may name, in the order the subscription workspace lists them. Identical to
#: :data:`REPORT_KINDS`; declared separately so a test can assert the two never drift and so a future
#: kind has to make a deliberate decision about being subscribable.
SUBSCRIBABLE_KINDS: Final[tuple[str, ...]] = REPORT_KINDS


def sections_for(kind: str) -> tuple[str, ...]:
    """The default, canonically ordered section list for a report kind."""
    return tuple(name for name in SECTION_ORDER if name in DEFAULT_SECTIONS.get(kind, ()))


def validate_sections(kind: str, requested: list[str] | tuple[str, ...] | None) -> tuple[str, ...]:
    """Validate and canonicalise a requested section list for ``kind``.

    Raises ``ValueError`` with the offending name so the API can answer 422 rather than quietly returning a
    report missing the block the caller asked for.
    """
    if not requested:
        return sections_for(kind)
    allowed = {name for name in SECTION_ORDER if kind in REPORT_SECTIONS[name]}
    unknown = [name for name in requested if name not in REPORT_SECTIONS]
    if unknown:
        raise ValueError(f"Unknown report section(s): {', '.join(sorted(set(unknown)))}.")
    wrong_kind = [name for name in requested if name not in allowed]
    if wrong_kind:
        raise ValueError(
            f"Section(s) {', '.join(sorted(set(wrong_kind)))} do not belong to a '{kind}' report."
        )
    return tuple(name for name in SECTION_ORDER if name in set(requested))


__all__ = [
    "CLIENT_ALLOWED_KINDS",
    "SUBSCRIBABLE_KINDS",
    "DEFAULT_SECTIONS",
    "EXPORT_FORMATS",
    "REPORT_KINDS",
    "REPORT_KIND_LABELS",
    "REPORT_SECTIONS",
    "SECTION_ORDER",
    "SNAPSHOT_STATUSES",
    "sections_for",
    "validate_sections",
]
