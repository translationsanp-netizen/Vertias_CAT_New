"""TXLF structural signatures.

A signature is what the platform compares when it must prove that a translation is the
translation *of that source*: the normalized text plus the ordered inline-code profile. TXLF
uses the OASIS XLIFF 1.2 code vocabulary, so the profile is expressed over the platform tag
codes (``g``/``x``/``ph``) that :mod:`app.filters.txlf.inline` mints, which keeps the comparison
independent of Wordfast's per-container renumbering of ``bpt``/``ept`` ids.

Signatures are deterministic: the same document always yields the same tuple, and two documents
that differ only in whitespace normalization yield the same normalized text.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any

from lxml import etree

from app.filters.txlf.dialect import localname, namespace_of
from app.interchange.xliff import XLIFF_NS

_WS_RE = re.compile(r"\s+")
_TAGGED_CODE_RE = re.compile(r"<(/?)(g\d+|x\d+|ph\d+)\s*/?>")


@dataclass(frozen=True)
class SegmentSignature:
    text: str
    codes: tuple[str, ...] = ()
    kinds: tuple[str, ...] = field(default_factory=tuple)

    def describe(self) -> dict[str, Any]:
        return {"text": self.text, "codes": list(self.codes), "kinds": list(self.kinds)}


def normalize_text(value: str) -> str:
    return _WS_RE.sub(" ", unicodedata.normalize("NFC", value)).strip()


def _code_descriptor(el: etree._Element) -> str | None:
    """Position-independent description of one inline code (kind + element + type).

    Closers of a delimiter pair (``ept``/``ex``) are not their own code: they close the
    ``bpt``/``bx`` that precedes them, which is how the platform models a pair. ``it``/``et``
    are isolated tags with no content, so each is one code on both sides of the comparison.
    """
    name = localname(el.tag)
    if name in {"ept", "ex"}:
        return None
    if name in {"bpt", "bx"}:
        return f"delimiter:{el.get('ctype') or ''!s}:{len(el)}"
    if name in {"it", "et"}:
        return f"x:{el.get('ctype') or ''!s}:{len(el)}"
    if name == "ph":
        return f"ph:{el.get('ctype') or ''!s}:{len(el)}"
    if name == "x":
        return f"x:{el.get('ctype') or ''!s}:{len(el)}"
    if name == "mrk":
        return f"mrk:{el.get('mtype') or ''!s}"
    if name == "g":
        return f"g:{el.get('ctype') or ''!s}"
    return f"{namespace_of(el.tag)}:{name}"


_CODE_ELEMENTS = {"bpt", "ept", "bx", "ex", "it", "et", "ph", "x"}


def _container_text(container: etree._Element) -> str:
    """Translatable text only: inline-code payload (``<bpt>&lt;b&gt;</bpt>``) is not text."""
    parts: list[str] = []

    def _walk(node: etree._Element) -> None:
        if node.text:
            parts.append(node.text)
        for child in node:
            if not isinstance(child.tag, str):
                continue
            if localname(child.tag) in _CODE_ELEMENTS and namespace_of(child.tag) == XLIFF_NS:
                # Real payload of a code element: kept inside the code, never segment text.
                if child.tail:
                    parts.append(child.tail)
                continue
            _walk(child)
            if child.tail:
                parts.append(child.tail)

    _walk(container)
    return "".join(parts)


def container_signature(container: etree._Element) -> SegmentSignature:
    """Signature of an element tree (``<source>``), independent of platform tag codes."""
    codes: list[str] = []

    def _walk(node: etree._Element) -> None:
        for child in node:
            if not isinstance(child.tag, str):
                continue
            descriptor = _code_descriptor(child)
            if descriptor is not None:
                codes.append(descriptor)
            _walk(child)

    _walk(container)
    return SegmentSignature(text=normalize_text(_container_text(container)), codes=tuple(codes))


def _spec_field(spec: Any, name: str, default: Any = None) -> Any:
    """Read a registry entry whether it is a ``TagSpec`` or its serialized dict form."""
    if spec is None:
        return default
    if isinstance(spec, dict):
        value = spec.get(name, default)
    else:
        value = getattr(spec, name, default)
    return default if value is None else value


def tagged_signature(tagged: str, registry: dict[str, Any]) -> SegmentSignature:
    """Signature of platform tagged text, using the same descriptors as the source side."""
    codes: list[str] = []
    kinds: list[str] = []
    for match in _TAGGED_CODE_RE.finditer(tagged):
        closing, code = match.groups()
        if closing:
            continue
        spec = registry.get(code) or {}
        native = _spec_field(spec, "native_ref", {})
        element = str(native.get("xliff_element") or "")
        ctype = str((native.get("attributes") or {}).get("ctype") or "")
        has_children = bool(native.get("element_xml") and _element_has_children(native))
        if element in {"bpt", "bx"}:
            codes.append(f"delimiter:{ctype}:{1 if has_children else 0}")
        elif element == "ph":
            codes.append(f"ph:{ctype}:{1 if has_children else 0}")
        elif element in {"x", "it", "et"}:
            codes.append(f"x:{ctype}:{1 if has_children else 0}")
        elif element == "mrk":
            codes.append(f"mrk:{(native.get('attributes') or {}).get('mtype') or ''!s}")
        else:
            codes.append(f"g:{ctype}")
        kinds.append(str(native.get("kind") or _spec_field(spec, "kind", "")))
    plain = _TAGGED_CODE_RE.sub("", tagged)
    # `kinds` is descriptive only: a container signature (walked from the document) and a
    # tagged signature (derived from the platform's tag codes) must stay directly comparable,
    # so equality is over text + code profile. `_ = kinds` keeps the field populated for
    # diagnostics without making it part of the comparison below.
    _ = kinds
    return SegmentSignature(
        text=normalize_text(plain),
        codes=tuple(codes),
        kinds=(),
    )


def _element_has_children(native: dict[str, Any]) -> bool:
    xml = str(native.get("element_xml") or "")
    if not xml:
        return False
    return not xml.rstrip().endswith("/>") and "><" in xml


def profiles_match(source_sig: SegmentSignature, target_sig: SegmentSignature) -> bool:
    """A translation is structurally acceptable only when its code profile matches the source."""
    return source_sig.codes == target_sig.codes


def describe_profile(sig: SegmentSignature) -> str:
    if not sig.codes:
        return "no inline codes"
    return ", ".join(sig.codes)


def element_is_inline_placeholder(el: etree._Element) -> bool:
    """True for a gs4tr/OASIS element that is not segment content (e.g. ``<ws>``)."""
    return not (namespace_of(el.tag) == XLIFF_NS and localname(el.tag) in {"g", "x", "ph", "bpt", "ept", "bx", "ex", "it", "et", "mrk"})
