"""TXLF segment state, protection and metadata reading.

Two attribute families carry segment state in a Wordfast TXLF document:

* the **OASIS XLIFF 1.2** attributes on ``<target>`` — ``state`` and ``state-qualifier`` — which
  Wordfast writes for every leveraged/edited segment (verified: genuine exports carry
  ``state="needs-translation" state-qualifier="x-no-match"`` and
  ``state-qualifier="fuzzy-match"``/``"mt-suggestion"``);
* the **gs4tr extensions** — ``gs4tr:locked`` (unit lock, verified in GlobalSight/Wordfast
  documentation and community reports), ``gs4tr:editStatus`` (``leveraged``/``modified``),
  ``gs4tr:score``/``gs4tr:repscore`` (match scores) and ``gs4tr:seginfo`` (who/when/tool
  provenance, escaped XML).

Everything below is read-only: state is *reported* and used for the strict target carry-over
decision, and the exporter may only write the values listed in
:data:`PLATFORM_STATUS_TO_TXLF_STATE`. Unknown states are never guessed at — see
:func:`read_unit_state`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from lxml import etree

from app.filters.txlf.dialect import (
    UNIT_STATE_ATTRIBUTES,
    effective_translate,
    find_child,
    find_children,
    gs_attr,
    gs_locked,
    localname,
    namespace_of,
)
from app.interchange.xliff import XLIFF_NS

# OASIS XLIFF 1.2 §3.1.1 `state` values (the whole documented domain).
SPEC_STATES = {
    "new",
    "needs-translation",
    "needs-review-translation",
    "needs-review-l10n",
    "needs-adaptation",
    "needs-review-adaptation",
    "final",
    "signed-off",
}

# `translated` is **not** an OASIS XLIFF 1.2 state. It is written by SDL-family tools and by
# TXLF documents in the public corpus, so it is accepted as "a translation exists" instead of
# being treated as unknown — but it is documented as a non-spec value (see the workflow doc §4.2).
NON_SPEC_STATES = {"translated"}

KNOWN_STATES = SPEC_STATES | NON_SPEC_STATES

# States whose shipped <target> content is a real translation this platform may import.
IMPORTABLE_STATES = {
    "translated",
    "needs-review-translation",
    "needs-review-l10n",
    "final",
    "signed-off",
}

# States that assert the translation was reviewed/approved.
CONFIRMED_STATES = {"final", "signed-off"}

# OASIS XLIFF 1.2 §3.1.2 `state-qualifier` values (match provenance of the target text).
MATCH_QUALIFIERS = {
    "exact-match",
    "fuzzy-match",
    "mt-suggestion",
    "mt-rejected",
    "fuzzy-rejected",
    "exact-rejected",
    "id-match",
    "leverage",
    "repetition-match",
}

# Platform segment status → TXLF `state`. Only these four writes are ever performed.
PLATFORM_STATUS_TO_TXLF_STATE: dict[str, str] = {
    "draft": "needs-translation",
    "translated": "translated",
    "confirmed": "final",
    "reviewed": "signed-off",
}

# Attributes that describe the *match provenance of the text that was there*. They are removed
# from a target this export rewrites (only that one), because leaving them would tell Wordfast a
# human translation is an unedited fuzzy/MT match (see the workflow doc §4.3).
STALE_MATCH_ATTRIBUTES = ("state-qualifier", gs_attr("score"), gs_attr("repscore"), gs_attr("engine"))


@dataclass
class UnitState:
    """Everything this filter reads about one unit's translation state."""

    translate_enabled: bool
    locked: bool
    state_raw: str | None = None
    state_known: bool = True
    qualifier_raw: str | None = None
    qualifier_known: bool = True
    edit_status: str | None = None
    score: str | None = None
    rep_score: str | None = None
    engine: str | None = None
    seginfo: str | None = None
    wordcount: str | None = None
    extra_attributes: dict[str, str] = field(default_factory=dict)

    @property
    def status(self) -> str:
        """Platform status this unit maps to when its translation is imported."""
        if self.state_raw in CONFIRMED_STATES:
            return "reviewed"
        return "translated"

    @property
    def importable(self) -> bool:
        """Whether a shipped target may be imported as revision 1."""
        return (
            self.translate_enabled
            and not self.locked
            and self.state_known
            and self.state_raw in IMPORTABLE_STATES
        )

    @property
    def protected(self) -> bool:
        """Units a deliverable must never rewrite (``translate="no"`` or ``gs4tr:locked``)."""
        return (not self.translate_enabled) or self.locked

    def inventory(self) -> dict[str, Any]:
        return {
            "translate": self.translate_enabled,
            "locked": self.locked,
            "state": self.state_raw,
            "state_known": self.state_known,
            "state_qualifier": self.qualifier_raw,
            "edit_status": self.edit_status,
            "score": self.score,
            "repscore": self.rep_score,
            "engine": self.engine,
            "wordcount": self.wordcount,
            "has_seginfo": self.seginfo is not None,
        }


def _target_of(tu: etree._Element) -> etree._Element | None:
    return find_child(tu, "target")


def read_unit_state(tu: etree._Element, *, translate_enabled: bool | None = None) -> UnitState:
    """Read a unit's translation state; unknown values are flagged, never corrected."""
    translate = effective_translate(tu) if translate_enabled is None else translate_enabled
    target = _target_of(tu)
    state_raw = (target.get("state") if target is not None else None)
    state_raw = str(state_raw).strip() if state_raw is not None else None
    if state_raw == "":
        state_raw = None
    qualifier = (target.get("state-qualifier") if target is not None else None)
    qualifier = str(qualifier).strip() if qualifier is not None else None
    if qualifier == "":
        qualifier = None

    extra: dict[str, str] = {}
    for name in UNIT_STATE_ATTRIBUTES:
        key = gs_attr(name)
        value = tu.get(key)
        if value is not None:
            extra.setdefault(name, value)

    return UnitState(
        translate_enabled=translate,
        locked=gs_locked(tu),
        state_raw=state_raw,
        state_known=state_raw is None or state_raw in KNOWN_STATES,
        qualifier_raw=qualifier,
        qualifier_known=qualifier is None or qualifier in MATCH_QUALIFIERS,
        edit_status=tu.get(gs_attr("editStatus")),
        score=tu.get(gs_attr("score")) or (target.get(gs_attr("score")) if target is not None else None),
        rep_score=tu.get(gs_attr("repscore"))
        or (target.get(gs_attr("repscore")) if target is not None else None),
        engine=tu.get(gs_attr("engine")) or (target.get(gs_attr("engine")) if target is not None else None),
        seginfo=tu.get(gs_attr("seginfo"))
        or (target.get(gs_attr("seginfo")) if target is not None else None),
        wordcount=tu.get(gs_attr("wordcount")),
        extra_attributes=extra,
    )


def unit_lock_reason(state: UnitState) -> str:
    if state.locked:
        return "gs4tr:locked"
    if not state.translate_enabled:
        return "translate_no"
    return ""


def segment_notes(tu: etree._Element) -> list[str]:
    """``<note>`` texts of a unit (preserved verbatim on export, reported on import)."""
    out: list[str] = []
    for note in find_children(tu, "note"):
        text = "".join(note.itertext()).strip()
        if text:
            out.append(text)
    return out


def structural_context(tu: etree._Element) -> list[str]:
    """Ancestor ``<group>`` ids/restypes, outermost first — the TXLF page/paragraph hierarchy."""
    chain: list[str] = []
    node = tu.getparent()
    while node is not None:
        if namespace_of(node.tag) == XLIFF_NS and localname(node.tag) == "group":
            group_id = str(node.get("id") or "").strip()
            restype = str(node.get("restype") or "").strip()
            if group_id:
                chain.append(f"{group_id}{f' ({restype})' if restype else ''}")
        node = node.getparent()
    return list(reversed(chain))


def unit_metadata(tu: etree._Element) -> dict[str, Any]:
    """Unit-level metadata reported on import and preserved untouched on export."""
    notes = segment_notes(tu)
    context_values: list[dict[str, str]] = []
    for group in find_children(tu, "context-group"):
        for ctx in group:
            if (
                isinstance(ctx.tag, str)
                and namespace_of(ctx.tag) == XLIFF_NS
                and localname(ctx.tag) == "context"
            ):
                context_values.append(
                    {
                        "context-type": str(ctx.get("context-type") or ""),
                        "value": "".join(ctx.itertext()).strip(),
                    }
                )
    alt_trans = find_children(tu, "alt-trans")
    return {
        "notes": notes,
        "context_values": context_values,
        "alt_trans_count": len(alt_trans),
        "has_seg_source": find_child(tu, "seg-source") is not None,
    }
