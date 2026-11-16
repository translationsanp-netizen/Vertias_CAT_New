"""SDLXLIFF per-segment state: ``<sdl:seg-defs>`` confirmation, lock and match metadata.

In SDLXLIFF the translation state is **not** the XLIFF ``<target state=…>`` attribute: Studio
stores it per segment in ``<sdl:seg-defs><sdl:seg id="<mid>" conf="…" locked="…">``. The
``id`` matches the ``mid`` of the corresponding ``<mrk mtype="seg">``, so state, lock and
match provenance are read and written by segment id, never by position.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from lxml import etree

from app.filters.sdlxliff.dialect import (
    KNOWN_CONF_VALUES,
    SDL_NS,
    find_sdl_child,
    localname,
    qname,
)

# Studio `conf` -> platform segment status.
#
# `RejectedTranslation` is a rejected (machine/suggestion) translation, so it must not be
# presented as finished work; `RejectedSignOff` still carries an approved *translation*
# whose sign-off was rejected, so it imports as `confirmed` (translation-level approval) and
# is re-emitted as `ApprovedTranslation` if the segment is later rewritten here.
CONF_TO_STATUS: dict[str, str] = {
    "draft": "draft",
    "translated": "translated",
    "rejectedtranslation": "draft",
    "approvedtranslation": "confirmed",
    "rejectedsignoff": "confirmed",
    "approvedsignoff": "reviewed",
}

# Platform status -> Studio `conf` written back for rewritten segments.
STATUS_TO_CONF: dict[str, str] = {
    "draft": "Draft",
    "translated": "Translated",
    "confirmed": "ApprovedTranslation",
    "reviewed": "ApprovedSignOff",
    "locked": "ApprovedSignOff",
}

# Confirmation levels whose target text is a real, approved translation of the segment.
# `Draft` (work in progress) and `RejectedTranslation` (rejected content) are excluded, as is
# an absent `conf` (an untranslated segment).
IMPORTABLE_CONF = {
    "translated",
    "approvedtranslation",
    "approvedsignoff",
    "rejectedsignoff",
}


@dataclass
class SegDef:
    """One ``<sdl:seg>`` record (``id`` == the segment ``mid``)."""

    mid: str
    element: etree._Element | None
    conf: str | None
    locked: bool
    origin: str | None
    percent: str | None
    text_match: str | None
    unknown_attributes: dict[str, str] = field(default_factory=dict)

    @property
    def conf_known(self) -> bool:
        return self.conf is None or self.conf in KNOWN_CONF_VALUES

    @property
    def status(self) -> str:
        """Platform status this segment is imported with.

        An unknown vendor ``conf`` value is never guessed: it stays ``untranslated`` (so the
        shipped content is not imported and the file's own bytes are preserved) and the
        caller reports the unknown state.
        """
        if self.conf is None:
            return "untranslated"
        return CONF_TO_STATUS.get(self.conf.strip().lower(), "untranslated")

    @property
    def importable(self) -> bool:
        """Whether the shipped target content may be imported as an existing translation."""
        if self.locked or self.conf is None:
            return False
        return self.conf.strip().lower() in IMPORTABLE_CONF


def read_seg_defs(tu: etree._Element) -> dict[str, SegDef]:
    """Read every ``<sdl:seg>`` of one trans-unit, keyed by segment id (``mid``)."""
    defs: dict[str, SegDef] = {}
    seg_defs_el = find_sdl_child(tu, "seg-defs")
    if seg_defs_el is None:
        return defs
    for child in seg_defs_el:
        if not isinstance(child.tag, str) or child.tag != qname(SDL_NS, "seg"):
            continue
        sid = str(child.get("id") or "").strip()
        if not sid:
            continue
        locked_raw = child.get("locked")
        defs[sid] = SegDef(
            mid=sid,
            element=child,
            conf=(
                str(child.get("conf")).strip()
                if child.get("conf") is not None
                else None
            ),
            locked=locked_raw is not None and str(locked_raw).strip().lower() == "true",
            origin=(
                str(child.get("origin")).strip()
                if child.get("origin") is not None
                else None
            ),
            percent=(
                str(child.get("percent")).strip()
                if child.get("percent") is not None
                else None
            ),
            text_match=(
                str(child.get("text-match")).strip()
                if child.get("text-match") is not None
                else None
            ),
        )
    return defs


def segment_notes(tu: etree._Element) -> list[str]:
    """Standard XLIFF ``<note>`` texts of a trans-unit (context only, never translated)."""
    notes: list[str] = []
    for child in tu:
        if not isinstance(child.tag, str) or localname(child.tag) != "note":
            continue
        text = "".join(child.itertext()).strip()
        if text:
            notes.append(text)
    return notes


def unit_metadata(tu: etree._Element) -> dict[str, Any]:
    """Report which vendor/structural children a trans-unit carries (never dropped).

    Used for the "preserved but not editable" side of the compatibility matrix: the exporter
    never touches these elements, and the importer reports them so nothing looks modeled
    when it is not.
    """
    metadata: dict[str, Any] = {"sdl_children": [], "xliff_children": [], "notes": 0}
    for child in tu:
        if not isinstance(child.tag, str):
            continue
        if isinstance(child.tag, str) and child.tag.startswith("{http://sdl.com"):
            metadata["sdl_children"].append(localname(child.tag))
        elif localname(child.tag) not in {"source", "seg-source", "target"}:
            if localname(child.tag) == "note":
                metadata["notes"] = int(metadata["notes"]) + 1
            else:
                metadata["xliff_children"].append(localname(child.tag))
    return metadata
