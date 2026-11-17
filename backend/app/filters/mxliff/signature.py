"""Structural signatures for MXLIFF segments.

A segment's *content signature* is ``(text, ordered mark descriptors, placeholders)``. It is used
for three things:

* **change detection** — an untouched Phrase target must compare equal to the desired translation,
  so a no-op export really is a no-op (and stays byte-identical);
* **structural validation of shipped targets** — a target may only be carried over when its mark
  ids and its text-level placeholders match its own source segment;
* **post-export verification** — the re-parsed deliverable must carry exactly the expected text
  and marks.

Both sides go through the *same* tokeniser: a live ``<source>``/``<target>`` text node is tokenised
directly, and platform tagged text is first rendered back into the MXLIFF spelling and then
tokenised. One implementation cannot develop false mismatches between the document side and the
platform side — a well-known trap in tag-signature comparison.

Text-level placeholders (``{var}``, ``%s``, ICU messages, literal ``<g1>`` lookalikes) are
canonicalised into ``⟦raw⟧`` tokens in the signature *text*. MXLIFF's own ``{n}`` marks are consumed
by the tokeniser first, so a mark is never mistaken for a placeholder.
"""

from __future__ import annotations

import re
from typing import Any

from app.filters.mxliff.inline import render_segment_text, tokenize_segment_text

SegmentSignature = tuple[str, tuple[str, ...], tuple[str, ...]]

_TAG_RE = re.compile(r"<(/?)(g\d+|x\d+|ph\d+)(\s*/?)>")


def _signature_from_tagged(
    tagged: str, registry: dict[str, Any]
) -> SegmentSignature:
    text_parts: list[str] = []
    codes: list[str] = []
    placeholders: list[str] = []
    pos = 0
    for match in _TAG_RE.finditer(tagged):
        if match.start() > pos:
            text_parts.append(tagged[pos : match.start()])
        closing, code = match.group(1), match.group(2)
        spec = registry.get(code)
        native = (getattr(spec, "native_ref", None) or {}) if spec is not None else {}
        kind = str(native.get("kind") or "")
        mx_id = str(native.get("mx_id") or "")
        if kind == "mx_pair":
            codes.append(("close:" if closing else "pair:") + mx_id)
        elif kind == "mx_standalone":
            codes.append("standalone:" + mx_id)
        elif kind in {"placeholder", "literal_tag_like"}:
            raw = str(getattr(spec, "protected_text", None) or native.get("raw") or "")
            text_parts.append(f"⟦{raw}⟧")
            placeholders.append(raw)
        else:
            # An unknown code cannot be verified: make the signature deliberately unmatchable
            # instead of silently dropping the mark.
            codes.append(f"unknown:{code}")
        pos = match.end()
    if pos < len(tagged):
        text_parts.append(tagged[pos:])
    return "".join(text_parts), tuple(codes), tuple(sorted(placeholders))


def text_signature(raw_text: str) -> SegmentSignature:
    """Signature of a live MXLIFF ``<source>``/``<target>`` text node."""
    extraction = tokenize_segment_text(raw_text)
    return _signature_from_tagged(extraction.tagged, extraction.registry)


def tagged_signature(tagged_text: str, registry: dict[str, Any]) -> SegmentSignature:
    """Signature of platform tagged text (rendered back through the MXLIFF tokeniser)."""
    rendered = render_segment_text(tagged_text, registry)
    return text_signature(rendered)


def structural_profile(
    sig: SegmentSignature,
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Order-independent structural fingerprint (marks + placeholder contents)."""
    _text, codes, placeholders = sig
    return tuple(sorted(codes)), tuple(sorted(placeholders))


def profiles_match(source_sig: SegmentSignature, target_sig: SegmentSignature) -> bool:
    return structural_profile(source_sig) == structural_profile(target_sig)


def describe_profile(sig: SegmentSignature) -> str:
    """Short, deterministic description used in diagnostics."""
    codes, placeholders = structural_profile(sig)
    return f"marks={list(codes)[:20]} placeholders={list(placeholders)[:20]}"


__all__ = [
    "SegmentSignature",
    "describe_profile",
    "profiles_match",
    "structural_profile",
    "tagged_signature",
    "text_signature",
]
