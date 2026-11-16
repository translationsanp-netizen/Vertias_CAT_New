"""Structural signatures for MQXLIFF segments.

A segment's *content signature* is ``(text, ordered inline-code descriptors, placeholders)``.
It is used for three things:

* **change detection** — an untouched memoQ target must compare equal to the desired
  translation, so a no-op export really is a no-op (and stays byte-identical);
* **structural validation of shipped targets** — a target may only be imported when its
  inline codes (identity + attributes + placeholder payload) and its text-level placeholders
  match its own source segment;
* **post-export verification** — the re-parsed output must carry exactly the expected text
  and codes.

Text-level placeholders (``{var}``, ``%s``, ICU messages, note-like ``<g1>`` text) are
canonicalised into ``⟦raw⟧`` tokens in the signature *text*, independently of the per-pass
``phN`` numbering. Signatures therefore compare a live ``<target>`` element (whose text
literally contains ``{var}``) with platform tagged text (which carries ``<phN/>``) without
false mismatches — a well-known trap in tag-signature comparison.
"""

from __future__ import annotations

import re
from typing import Any

from lxml import etree

from app.domain.tags import (
    AstPairNode,
    AstStandaloneNode,
    AstTextNode,
    parse_tagged_text_to_ast,
)
from app.filters.base import UNIVERSAL_PLACEHOLDER_RE
from app.filters.mqxliff.dialect import localname
from app.filters.mqxliff.inline import (
    DELIMITER_PAIR_CLOSE_TO_OPEN,
    DELIMITER_PAIR_OPEN_TO_CLOSE,
)

SegmentSignature = tuple[str, tuple[str, ...], tuple[str, ...]]

# Literal CAT-tag lookalikes inside document text (mirrors ``base._LITERAL_CAT_TAG_COLLISION_RE``).
_LITERAL_TAG_RE = re.compile(r"</?(?:g|x|ph)\d*[^>]*>", re.IGNORECASE)


def _normalize_text_chunk(chunk: str) -> tuple[str, list[str]]:
    """Canonicalise placeholders in a text chunk; return (text, placeholder tokens)."""
    if not chunk:
        return "", []
    tokens: list[str] = []
    matches = sorted(
        [(m.start(), m.end(), m.group(0)) for m in UNIVERSAL_PLACEHOLDER_RE.finditer(chunk)]
        + [(m.start(), m.end(), m.group(0)) for m in _LITERAL_TAG_RE.finditer(chunk)]
    )
    # Overlapping matches (a literal tag that also looks like a placeholder) are resolved by
    # taking the earliest, longest span; the result is deterministic for identical input.
    out: list[str] = []
    pos = 0
    for start, end, raw in matches:
        if start < pos:
            continue
        if start > pos:
            out.append(chunk[pos:start])
        out.append(f"⟦{raw}⟧")
        tokens.append(raw)
        pos = end
    if pos < len(chunk):
        out.append(chunk[pos:])
    return "".join(out), tokens


def _attrs_descriptor(el: etree._Element) -> str:
    return ";".join(f"{localname(k)}={v}" for k, v in sorted(el.attrib.items()))


def container_signature(container: etree._Element) -> SegmentSignature:
    """Signature of a live memoQ ``<source>``/``<target>`` element."""
    text_parts: list[str] = []
    codes: list[str] = []
    placeholders: list[str] = []
    stack: list[tuple[str, str]] = []  # (element name, descriptor) for delimiter pairs

    def add_text(raw: str | None) -> None:
        if not raw:
            return
        normalized, tokens = _normalize_text_chunk(raw)
        text_parts.append(normalized)
        placeholders.extend(tokens)

    def walk(el: etree._Element) -> None:
        add_text(el.text)
        for child in el:
            if not isinstance(child.tag, str):
                continue
            name = localname(child.tag)
            attrs = _attrs_descriptor(child)
            if name in DELIMITER_PAIR_CLOSE_TO_OPEN:
                expected = DELIMITER_PAIR_CLOSE_TO_OPEN[name]
                if stack and stack[-1][0] == expected:
                    stack.pop()
                else:
                    codes.append(f"unpaired:{name}[{attrs}]")
            elif name == "ph":
                payload = "1" if len(child) else "0"
                protected = "".join(child.itertext())
                codes.append(f"ph[{attrs}]text={protected}payload={payload}")
            elif name == "x":
                codes.append(f"x[{attrs}]")
            else:
                codes.append(f"pair:{name}[{attrs}]")
                if name in DELIMITER_PAIR_OPEN_TO_CLOSE:
                    stack.append((name, f"pair:{name}[{attrs}]"))
                else:
                    # Container element (``g``, non-seg ``mrk`` or unknown pair).
                    walk(child)
            add_text(child.tail)

    walk(container)
    return "".join(text_parts), tuple(codes), tuple(sorted(placeholders))


def _spec_field(spec: Any, name: str, default: Any = None) -> Any:
    if spec is None:
        return default
    if isinstance(spec, dict):
        return spec.get(name, default)
    return getattr(spec, name, default)


def tagged_signature(tagged: str, registry: dict[str, Any]) -> SegmentSignature:
    """Signature of platform tagged text against the segment's tag registry."""
    ast, issues = parse_tagged_text_to_ast(tagged)
    if ast is None or issues:
        return tagged, (), ()

    text_parts: list[str] = []
    codes: list[str] = []
    placeholders: list[str] = []
    missing: list[str] = []

    def walk(nodes: list[Any]) -> None:
        for node in nodes:
            if isinstance(node, AstTextNode):
                normalized, tokens = _normalize_text_chunk(node.text)
                text_parts.append(normalized)
                placeholders.extend(tokens)
                continue
            spec = registry.get(getattr(node, "tag_code", ""))
            if spec is None:
                missing.append(str(getattr(node, "tag_code", "")))
                continue
            native = _spec_field(spec, "native_ref", {}) or {}
            kind = str(native.get("kind") or "")
            if kind in {"placeholder", "literal_tag_like"}:
                raw = str(_spec_field(spec, "protected_text") or native.get("raw") or "")
                text_parts.append(f"⟦{raw}⟧")
                placeholders.append(raw)
                continue
            element = str(native.get("xliff_element") or "g")
            attributes = {
                str(k): str(v) for k, v in (native.get("attributes") or {}).items()
            }
            attrs = ";".join(f"{localname(k)}={v}" for k, v in sorted(attributes.items()))
            if kind == "mq_ph":
                payload = "1" if native.get("has_payload") else "0"
                protected = str(_spec_field(spec, "protected_text") or "")
                codes.append(f"ph[{attrs}]text={protected}payload={payload}")
            elif kind == "mq_x":
                codes.append(f"x[{attrs}]")
            else:
                codes.append(f"pair:{element}[{attrs}]")
                if isinstance(node, AstPairNode):
                    walk(node.children)

    walk(ast)
    if missing:
        # A code the registry does not know cannot be verified; make the signature
        # deliberately unmatchable rather than silently dropping it.
        codes.append(f"missing:{','.join(sorted(missing))}")
    return "".join(text_parts), tuple(codes), tuple(sorted(placeholders))


def structural_profile(
    sig: SegmentSignature,
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Order-independent structural fingerprint (codes + placeholder contents)."""
    _text, codes, placeholders = sig
    return tuple(sorted(codes)), tuple(sorted(placeholders))


def profiles_match(source_sig: SegmentSignature, target_sig: SegmentSignature) -> bool:
    return structural_profile(source_sig) == structural_profile(target_sig)


def describe_profile(sig: SegmentSignature) -> str:
    """Short, deterministic description used in diagnostics."""
    codes, placeholders = structural_profile(sig)
    return (
        f"codes={list(codes)[:20]} placeholders={list(placeholders)[:20]}"
    )


__all__ = [
    "SegmentSignature",
    "container_signature",
    "describe_profile",
    "profiles_match",
    "structural_profile",
    "tagged_signature",
]
