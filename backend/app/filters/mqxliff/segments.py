"""MQXLIFF per-segment state: ``mq:status``, ``mq:percent``, locking and unit metadata.

memoQ keeps a segment's translation state **on the ``<trans-unit>`` element itself** — there
is no ``<sdl:seg-defs>`` equivalent and no `<mrk mtype="seg">` whose ``mid`` would identify a
segment record. The verified attributes are ``mq:status``, ``mq:percent``, ``mq:locked``,
``mq:segmentproofread``, ``mq:segmentguid``, ``mq:minorversionstart``/``mq:minorversionend``
and the match/commit bookkeeping listed in ``docs/mqxliff-memoq-workflow.md`` §0.

The mapping below is the only place where memoQ state semantics are interpreted. It encodes
the verified 7-value domain and the round-trip fixed points documented in §3 of the workflow
document; anything outside that domain is preserved and reported, never guessed.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from lxml import etree

from app.filters.mqxliff.dialect import (
    KNOWN_STATUS_VALUES,
    local_children,
    localname,
    mq_attr,
    mq_locked,
    namespace_of,
    qname,
    segment_proofread,
)
from app.interchange.xliff import XLIFF_NS

# memoQ `mq:status` -> platform segment status.
#
# Verified domain (see the workflow document §0): NotStarted, PartiallyEdited,
# MachineTranslated, PreTranslated, ManuallyConfirmed, Reviewer1Confirmed, Proofread.
#
# `PartiallyEdited` is memoQ's "the segment has a translation that was confirmed and then
# edited without re-confirming", which is exactly the platform's `translated` (content
# exists, not confirmed). `PreTranslated`/`MachineTranslated` are unconfirmed, machine or
# TM-derived content, so they import as `draft` — honest, and never presented as finished.
MQ_STATUS_TO_PLATFORM: dict[str, str] = {
    "NotStarted": "untranslated",
    "PartiallyEdited": "translated",
    "PreTranslated": "draft",
    "MachineTranslated": "draft",
    "ManuallyConfirmed": "confirmed",
    "Reviewer1Confirmed": "reviewed",
    "Proofread": "reviewed",
}

# Platform status -> `mq:status` written for a *rewritten* segment.
#
# The mapping is a round-trip fixed point for every value the platform can produce:
#   draft <-> PreTranslated, translated <-> PartiallyEdited,
#   confirmed <-> ManuallyConfirmed, reviewed <-> Proofread.
# Documented normalisations: Reviewer1Confirmed -> reviewed -> Proofread, and
# MachineTranslated -> draft -> PreTranslated (machine provenance is reported on import but
# never re-asserted, because claiming MT for human draft work would be false).
PLATFORM_STATUS_TO_MQ_STATUS: dict[str, str] = {
    "draft": "PreTranslated",
    "translated": "PartiallyEdited",
    "confirmed": "ManuallyConfirmed",
    "reviewed": "Proofread",
}

# States whose shipped target content is a real translation (imported with that status).
IMPORTABLE_STATUSES = {
    "PartiallyEdited",
    "PreTranslated",
    "MachineTranslated",
    "ManuallyConfirmed",
    "Reviewer1Confirmed",
    "Proofread",
}

# States that assert human confirmation/review (never used for unconfirmed content).
CONFIRMED_STATUSES = {"ManuallyConfirmed", "Reviewer1Confirmed", "Proofread"}

# memoQ attributes on a trans-unit that carry state/provenance; preserved, never invented.
UNIT_STATE_ATTRIBUTES = (
    "status",
    "percent",
    "locked",
    "segmentproofread",
    "segmentguid",
    "minorversionstart",
    "minorversionend",
    "maxlengthchars",
    "nosplitjoin",
    "firstlabel",
    "lastlabel",
    "autosplitjoinstate",
    "lastmodifrole",
    "multipleexactmatch",
    "lastchangedtimestamp",
    "lastchanginguser",
    "reviewer1commitusername",
    "reviewer1committimestamp",
    "segmentproofreadchangedtimestamp",
)


@dataclass
class UnitState:
    """Verified state of one memoQ ``<trans-unit>``."""

    status_raw: str | None
    percent: str | None
    locked: bool
    locked_by_translate: bool
    proofread: bool
    segmentguid: str | None
    attributes: dict[str, str] = field(default_factory=dict)

    @property
    def status_known(self) -> bool:
        return self.status_raw is None or self.status_raw in KNOWN_STATUS_VALUES

    @property
    def status(self) -> str:
        """Platform status this unit is imported with.

        An unknown memoQ status (or a missing one) is never mapped to a confirmed state: it
        stays ``untranslated`` so the shipped content is not imported and the file's own
        bytes are preserved.
        """
        if self.status_raw is None:
            return "untranslated"
        return MQ_STATUS_TO_PLATFORM.get(self.status_raw, "untranslated")

    @property
    def importable(self) -> bool:
        """Whether the shipped target content may be imported as an existing translation."""
        if self.locked or not self.translate_enabled:
            return False
        if self.status_raw is None:
            return False
        return self.status_raw in IMPORTABLE_STATUSES

    # Set by :func:`read_unit_state` from the surrounding markup; not an attribute of the
    # unit element itself.
    translate_enabled: bool = True

    def inventory(self) -> dict[str, Any]:
        """Compact, JSON-safe summary for locator/stats (never contains segment text)."""
        return {
            "status": self.status_raw,
            "status_known": self.status_known,
            "percent": self.percent,
            "locked": self.locked,
            "proofread": self.proofread,
            "segmentguid_present": bool(self.segmentguid),
        }


def read_unit_state(tu: etree._Element, *, translate_enabled: bool) -> UnitState:
    """Read the verified state attributes of a memoQ trans-unit."""
    raw_status = tu.get(mq_attr("status"))
    status_raw = str(raw_status).strip() if raw_status is not None else None
    attributes = {
        name: str(tu.get(mq_attr(name)))
        for name in UNIT_STATE_ATTRIBUTES
        if tu.get(mq_attr(name)) is not None
    }
    return UnitState(
        status_raw=status_raw,
        percent=(
            str(tu.get(mq_attr("percent"))).strip()
            if tu.get(mq_attr("percent")) is not None
            else None
        ),
        locked=mq_locked(tu),
        locked_by_translate=not translate_enabled,
        proofread=segment_proofread(tu),
        segmentguid=(
            str(tu.get(mq_attr("segmentguid"))).strip()
            if tu.get(mq_attr("segmentguid")) is not None
            else None
        ),
        attributes=attributes,
        translate_enabled=translate_enabled,
    )


def unit_lock_reason(state: UnitState) -> str:
    """Deterministic reason string for a protected unit (used in locators)."""
    reasons: list[str] = []
    if state.locked:
        reasons.append("mq_locked")
    if state.locked_by_translate:
        reasons.append("translate_no")
    return "+".join(reasons) or "none"


def segment_notes(tu: etree._Element) -> list[str]:
    """Standard XLIFF ``<note>`` texts of a trans-unit (context only, never translated)."""
    notes: list[str] = []
    for child in tu:
        if not isinstance(child.tag, str) or child.tag != qname(XLIFF_NS, "note"):
            continue
        text = "".join(child.itertext()).strip()
        if text:
            notes.append(text)
    return notes


def structural_context(tu: etree._Element) -> list[str]:
    """memoQ's ``x-mmq-structural-context`` values (preserved, used as preview context)."""
    values: list[str] = []
    for group in local_children(tu, "context-group"):
        for ctx in local_children(group, "context"):
            ctype = str(ctx.get("context-type") or "").strip().lower()
            if ctype != "x-mmq-structural-context":
                continue
            text = "".join(ctx.itertext()).strip()
            if text:
                values.append(text)
    return values


def unit_metadata(tu: etree._Element) -> dict[str, Any]:
    """Report which vendor/structural children a trans-unit carries (never dropped)."""
    metadata: dict[str, Any] = {
        "mq_children": [],
        "xliff_children": [],
        "notes": 0,
        "context_values": structural_context(tu),
    }
    for child in tu:
        if not isinstance(child.tag, str):
            continue
        name = localname(child.tag)
        if namespace_of(child.tag) == "MQXliff":
            metadata["mq_children"].append(name)
            continue
        if name in {"source", "target"}:
            continue
        if name == "note":
            metadata["notes"] = int(metadata["notes"]) + 1
        else:
            metadata["xliff_children"].append(name)
    return metadata


# Child elements of a trans-unit whose own ``<source>``/``<target>`` copies are memoQ
# history, not the segment's content. Counted for the preserved-metadata inventory.
HISTORY_CONTAINER_NAMES = ("minorversions", "insertedmatch", "historical-unit")


def history_container_count(tu: etree._Element) -> int:
    """Number of memoQ history containers inside a unit (``mq:minorversions`` etc.)."""
    return sum(1 for name in HISTORY_CONTAINER_NAMES for _ in local_children(tu, name))


__all__ = [
    "CONFIRMED_STATUSES",
    "HISTORY_CONTAINER_NAMES",
    "IMPORTABLE_STATUSES",
    "MQ_STATUS_TO_PLATFORM",
    "PLATFORM_STATUS_TO_MQ_STATUS",
    "UNIT_STATE_ATTRIBUTES",
    "UnitState",
    "history_container_count",
    "read_unit_state",
    "segment_notes",
    "structural_context",
    "unit_lock_reason",
    "unit_metadata",
]
