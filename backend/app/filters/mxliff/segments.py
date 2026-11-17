"""MXLIFF per-segment state: ``m:confirmed``, ``m:level``, ``m:locked`` and unit metadata.

Phrase keeps a segment's workflow state **on the ``<trans-unit>`` element itself** — there is no
``<sdl:seg-defs>`` equivalent, no ``<mrk mtype="seg">`` and no ``<m:status>`` element/attribute
(``m:status`` is not part of the Phrase reference and does not occur in any examined genuine
file; the filter neither reads nor writes it).

The verified state attributes are:

* ``m:confirmed`` — the workflow **level at which the segment is confirmed**; ``0``/absent means
  "not confirmed" (verified domain in real files: ``0``, ``1``, ``2``, ``3``);
* ``m:level`` (on the root or the file) — the workflow level of the exported job;
* ``m:locked`` — ``true``/``false`` (plus ``m:locked-by``/``m:locked-by-detail``);
* ``translate="no"`` — the standard XLIFF protection flag, honoured together with ``m:locked``.

Because ``m:confirmed`` is a *level*, its meaning only exists relative to ``m:level``: on a
``m:level="2"`` review export, ``m:confirmed="1"`` is "confirmed at the translation step" while
``m:confirmed="2"`` is "confirmed at the review step". This module is the only place where that
interpretation happens; everything outside the verified model is preserved and reported, never
guessed.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from lxml import etree

from app.filters.mxliff.dialect import (
    local_children,
    localname,
    mx_attr,
    mx_locked,
    mx_locked_value_known,
    namespace_of,
    qname,
)
from app.interchange.xliff import XLIFF_NS

# Platform statuses this filter can produce and consume.
PLATFORM_IMPORTABLE_STATUSES = {"translated", "confirmed", "reviewed"}

# Context types Phrase writes inside a group's unnamed <context-group>.
CONTEXT_TYPES = ("x-file-part", "x-key", "x-key-note", "x-max-len")

# `m:*` children of a trans-unit that carry vendor data this filter preserves verbatim.
UNIT_METADATA_CHILDREN = (
    "tunit-metadata",
    "tunit-target-metadata",
    "latest-trans-props",
    "editing-stats",
    "annotations",
    "comment",
    "metadata",
)


@dataclass
class MxUnitState:
    """Verified state of one Phrase ``<trans-unit>``."""

    confirmed_raw: str | None
    confirmed: int | None
    confirmed_known: bool
    level: int | None
    locked: bool
    locked_value_known: bool
    locked_by: str | None
    translate_enabled: bool
    origin_raw: str | None
    has_target_text: bool
    attributes: dict[str, str] = field(default_factory=dict)

    @property
    def status(self) -> str:
        """Platform status this unit imports as (``untranslated`` when unknown)."""
        if not self.confirmed_known:
            return "untranslated"
        if self.confirmed is None or self.confirmed == 0:
            return "translated" if self.has_target_text else "untranslated"
        assert self.confirmed is not None
        if self.level is not None and self.level > 1 and self.confirmed >= self.level:
            return "reviewed"
        return "confirmed"

    @property
    def importable(self) -> bool:
        """Whether the shipped target content may be imported as an existing translation."""
        if self.locked or not self.translate_enabled or not self.has_target_text:
            return False
        if not self.confirmed_known:
            return False
        return self.status in PLATFORM_IMPORTABLE_STATUSES

    def inventory(self) -> dict[str, Any]:
        """Compact, JSON-safe summary for locators/stats (never contains segment text)."""
        return {
            "confirmed": self.confirmed_raw,
            "confirmed_known": self.confirmed_known,
            "level": self.level,
            "locked": self.locked,
            "locked_value_known": self.locked_value_known,
            "translate": self.translate_enabled,
            "trans_origin": self.origin_raw,
        }


def _parse_confirmed(raw: str | None) -> tuple[int | None, bool]:
    """``(value, known)`` for ``m:confirmed``; unknown/invalid values report ``known=False``."""
    if raw is None:
        return None, True
    text = str(raw).strip()
    if not text:
        return None, False
    try:
        value = int(text)
    except ValueError:
        return None, False
    if value < 0:
        return value, False
    return value, True


def read_unit_state(
    tu: etree._Element,
    *,
    level: int | None,
    translate_enabled: bool,
    has_target_text: bool,
) -> MxUnitState:
    """Read the verified state of a Phrase trans-unit."""
    confirmed_raw = tu.get(mx_attr("confirmed"))
    confirmed, known = _parse_confirmed(confirmed_raw)
    if confirmed is not None and level is not None and confirmed > level:
        # A confirmation level above the file's own workflow level is internally inconsistent:
        # preserve it and refuse to interpret (and to rewrite) it.
        known = False
    locked_by = tu.get(mx_attr("locked-by"))
    attributes = {
        name: str(tu.get(mx_attr(name)))
        for name in (
            "confirmed",
            "locked",
            "locked-by",
            "locked-by-detail",
            "score",
            "gross-score",
            "trans-origin",
            "trans-origin-detail",
            "created-at",
            "created-by",
            "modified-at",
            "modified-by",
            "level-edited",
            "para-id",
            "repetition-exception",
        )
        if tu.get(mx_attr(name)) is not None
    }
    return MxUnitState(
        confirmed_raw=None if confirmed_raw is None else str(confirmed_raw),
        confirmed=confirmed,
        confirmed_known=known,
        level=level,
        locked=mx_locked(tu),
        locked_value_known=mx_locked_value_known(tu),
        locked_by=None if locked_by is None else str(locked_by),
        translate_enabled=translate_enabled,
        origin_raw=(
            str(tu.get(mx_attr("trans-origin")))
            if tu.get(mx_attr("trans-origin")) is not None
            else None
        ),
        has_target_text=has_target_text,
        attributes=attributes,
    )


def unit_lock_reason(state: MxUnitState) -> str:
    """Deterministic reason string for a protected unit (used in locators)."""
    reasons: list[str] = []
    if state.locked:
        reasons.append("m_locked")
    if not state.translate_enabled:
        reasons.append("translate_no")
    return "+".join(reasons) or "none"


def status_to_confirmed(status: str, level: int | None) -> str:
    """``m:confirmed`` value to write for a rewritten unit with platform status ``status``.

    Raises ``ValueError`` when the status cannot be expressed in this file's workflow: a
    ``reviewed`` segment in a single-step file (``m:level="1"``) has no confirmation level to
    claim, and writing one would invent a review that never happened.
    """
    if status in {"draft", "translated"}:
        return "0"
    if status == "confirmed":
        return "1"
    if status == "reviewed":
        if level is None or level < 2:
            raise ValueError("reviewed_requires_review_level")
        return str(level)
    raise ValueError("unsupported_platform_status")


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


def structural_context(container: etree._Element) -> dict[str, list[str]]:
    """Phrase ``<context-group>`` values (``x-file-part``, ``x-key`` …) of a group/unit."""
    out: dict[str, list[str]] = {}
    for group in local_children(container, "context-group"):
        for ctx in local_children(group, "context"):
            ctype = str(ctx.get("context-type") or "").strip()
            if not ctype:
                continue
            text = "".join(ctx.itertext()).strip()
            if not text:
                continue
            out.setdefault(ctype, []).append(text)
    return out


def unit_metadata(tu: etree._Element) -> dict[str, Any]:
    """Report which vendor/structural children a trans-unit carries (never dropped)."""
    metadata: dict[str, Any] = {
        "mx_children": [],
        "xliff_children": [],
        "notes": 0,
        "annotations": 0,
        "comments": 0,
        "context_types": sorted(structural_context(tu)),
    }
    for child in tu:
        if not isinstance(child.tag, str):
            continue
        name = localname(child.tag)
        if namespace_of(child.tag) != XLIFF_NS:
            metadata["mx_children"].append(name)
            if name == "annotations":
                metadata["annotations"] += len(local_children(child, "annotation"))
            if name == "comment":
                metadata["comments"] += 1
            continue
        if name in {"source", "target"}:
            continue
        if name == "note":
            metadata["notes"] = int(metadata["notes"]) + 1
        else:
            metadata["xliff_children"].append(name)
    return metadata


def count_vendor_users(root: etree._Element) -> int:
    """Number of ``<m:user>`` entries in ``<m:extra>`` (comment authorship, preserved)."""
    return sum(
        1
        for el in root.iter()
        if isinstance(el.tag, str)
        and namespace_of(el.tag) != XLIFF_NS
        and localname(el.tag) == "user"
    )


__all__ = [
    "CONTEXT_TYPES",
    "PLATFORM_IMPORTABLE_STATUSES",
    "UNIT_METADATA_CHILDREN",
    "MxUnitState",
    "count_vendor_users",
    "read_unit_state",
    "segment_notes",
    "status_to_confirmed",
    "structural_context",
    "unit_lock_reason",
    "unit_metadata",
]
