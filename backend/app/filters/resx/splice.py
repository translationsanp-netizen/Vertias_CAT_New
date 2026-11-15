"""Byte-surgical ``<value>`` span location for .NET RESX files.

RESX export must modify **only** the intended translation values: entry order, comments,
``<resheader>`` blocks, typed/serialized resources, MIME/base64 payloads, attribute
style, entity usage, indentation and the XML declaration all have to survive untouched.

Re-serializing the whole document with an XML library rewrites formatting (entity
spelling, quote style, self-closing forms), which would silently normalize content the
user never asked to change. Instead this module locates the raw text span of each
``<data>`` element and of its ``<value>`` child directly in the original bytes, so the
exporter can splice a single escaped string in place and leave every other byte alone.

Correctness is not assumed: callers must verify each located span by comparing its
XML-unescaped content against the value the hardened parser produced (see
``app.filters.resx.exporter``). Any ambiguity (missing/duplicate span, CDATA, child
elements, mismatched text) fails closed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_DATA_OPEN_RE = re.compile(r"<(?:[A-Za-z_][\w.\-]*:)?data(?=[\s/>])")
_DATA_CLOSE_RE = re.compile(r"</(?:[A-Za-z_][\w.\-]*:)?data\s*>")
_VALUE_OPEN_RE = re.compile(r"<(?:[A-Za-z_][\w.\-]*:)?value(?=[\s/>])")
_VALUE_CLOSE_RE = re.compile(r"</(?:[A-Za-z_][\w.\-]*:)?value\s*>")
_NAME_ATTR_RE = re.compile(r"""\bname\s*=\s*(?:"([^"]*)"|'([^']*)')""")

_ENTITY_RE = re.compile(r"&(#x[0-9A-Fa-f]+|#\d+|lt|gt|amp|quot|apos);")
_NAMED_ENTITIES = {
    "lt": "<",
    "gt": ">",
    "amp": "&",
    "quot": '"',
    "apos": "'",
}


@dataclass(frozen=True)
class ValueSpan:
    """Raw text offsets of one ``<data>`` element and its ``<value>`` text."""

    name: str
    data_start: int
    data_end: int
    value_open_end: int | None
    value_text_start: int | None
    value_text_end: int | None
    value_close_start: int | None
    has_child_elements: bool
    has_cdata: bool

    @property
    def has_value(self) -> bool:
        return self.value_text_start is not None and self.value_text_end is not None


def _find_tag_end(text: str, start: int) -> int:
    """Return the index just past the '>' of the tag starting at ``start`` (quote-aware)."""
    quote: str | None = None
    i = start
    length = len(text)
    while i < length:
        ch = text[i]
        if quote is not None:
            if ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
        elif ch == ">":
            return i + 1
        i += 1
    return -1


def xml_unescape(raw: str) -> str:
    def _sub(match: re.Match[str]) -> str:
        tok = match.group(1)
        if tok.startswith(("#x", "#X")):
            try:
                return chr(int(tok[2:].lstrip("xX"), 16))
            except ValueError:  # pragma: no cover — invalid refs never parse
                return match.group(0)
        if tok.startswith("#"):
            try:
                return chr(int(tok[1:]))
            except ValueError:  # pragma: no cover
                return match.group(0)
        return _NAMED_ENTITIES.get(tok, match.group(0))

    return _ENTITY_RE.sub(_sub, raw)


def xml_escape_text(value: str) -> str:
    """Escape a translation for insertion as XML element text.

    A literal carriage return must be written as ``&#13;``: XML parsers normalize raw CR
    bytes to LF, which would silently corrupt values that intentionally contain CR.
    """
    return (
        value.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace("\r", "&#13;")
    )


def scan_value_spans(text: str) -> list[ValueSpan]:
    """Locate top-level ``<data>`` elements (in document order) and their value spans."""
    spans: list[ValueSpan] = []
    stack: list[tuple[int, str]] = []
    # Interleave data open/close tags in document order via a merged scan.
    events: list[tuple[int, str, re.Match[str]]] = [
        (m.start(), "open", m) for m in _DATA_OPEN_RE.finditer(text)
    ]
    events.extend((m.start(), "close", m) for m in _DATA_CLOSE_RE.finditer(text))
    events.sort(key=lambda item: item[0])

    for _pos, kind, match in events:
        if kind == "open":
            tag_end = _find_tag_end(text, match.start())
            if tag_end < 0:
                stack.append((match.start(), ""))
                continue
            raw_tag = text[match.start() : tag_end]
            name_match = _NAME_ATTR_RE.search(raw_tag)
            raw_name = ""
            if name_match is not None:
                raw_name = name_match.group(1) if name_match.group(1) is not None else name_match.group(2)
            name = xml_unescape(raw_name or "")
            if len(stack) > 0:
                # `<data>` nested inside another `<data>` (serialized payload): not a
                # resource element, the outer one is the resource.
                stack.append((match.start(), name))
                continue
            if raw_tag.rstrip().endswith("/>"):
                spans.append(
                    ValueSpan(
                        name=name,
                        data_start=match.start(),
                        data_end=tag_end,
                        value_open_end=None,
                        value_text_start=None,
                        value_text_end=None,
                        value_close_start=None,
                        has_child_elements=False,
                        has_cdata=False,
                    )
                )
                continue
            stack.append((match.start(), name))
            continue

        if not stack:
            continue  # stray close tag: XML parse would already have failed
        open_start, open_name = stack.pop()
        if stack:
            continue  # closing a nested `<data>`; the outer one is the resource
        spans.append(_scan_single_data(text, open_start, open_name, match.end()))

    return spans


def _scan_single_data(text: str, data_start: int, name: str, data_end: int) -> ValueSpan:
    value_open = _VALUE_OPEN_RE.search(text, data_start, data_end)
    if value_open is None:
        return ValueSpan(
            name=name,
            data_start=data_start,
            data_end=data_end,
            value_open_end=None,
            value_text_start=None,
            value_text_end=None,
            value_close_start=None,
            has_child_elements=False,
            has_cdata=False,
        )
    open_tag_end = _find_tag_end(text, value_open.start())
    if open_tag_end < 0 or open_tag_end > data_end:
        return ValueSpan(
            name=name,
            data_start=data_start,
            data_end=data_end,
            value_open_end=None,
            value_text_start=None,
            value_text_end=None,
            value_close_start=None,
            has_child_elements=False,
            has_cdata=False,
        )

    # Find the matching close tag, tolerating nested `<value>` elements in serialized
    # payloads (depth counting keeps the span aligned with the XML tree).
    depth = 0
    cursor = open_tag_end
    close_start: int | None = None
    while cursor < data_end:
        next_open = _VALUE_OPEN_RE.search(text, cursor, data_end)
        next_close = _VALUE_CLOSE_RE.search(text, cursor, data_end)
        if next_close is None:
            break
        if next_open is not None and next_open.start() < next_close.start():
            depth += 1
            open_end = _find_tag_end(text, next_open.start())
            if open_end < 0:
                break
            cursor = open_end
            continue
        if depth == 0:
            close_start = next_close.start()
            break
        depth -= 1
        cursor = next_close.end()
    else:  # pragma: no cover — loop exits via break/condition
        close_start = None

    if close_start is None:
        return ValueSpan(
            name=name,
            data_start=data_start,
            data_end=data_end,
            value_open_end=None,
            value_text_start=None,
            value_text_end=None,
            value_close_start=None,
            has_child_elements=False,
            has_cdata=False,
        )

    value_text = text[open_tag_end:close_start]
    return ValueSpan(
        name=name,
        data_start=data_start,
        data_end=data_end,
        value_open_end=open_tag_end,
        value_text_start=open_tag_end,
        value_text_end=close_start,
        value_close_start=close_start,
        has_child_elements="<" in value_text,
        has_cdata="<![CDATA[" in value_text,
    )


__all__ = [
    "ValueSpan",
    "scan_value_spans",
    "xml_escape_text",
    "xml_unescape",
]
