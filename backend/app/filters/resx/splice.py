"""Byte-surgical ``<value>`` span location for .NET RESX files.

RESX export must modify **only** the intended translation values: entry order, comments,
``<resheader>`` blocks, typed/serialized resources, MIME/base64 payloads, attribute
style, entity usage, indentation and the XML declaration all have to survive untouched.

Re-serializing the whole document with an XML library rewrites formatting (entity
spelling, quote style, self-closing forms), which would silently normalize content the
user never asked to change. Instead this module locates the raw text span of each
``<data>`` element and of its ``<value>`` child directly in the original bytes, so the
exporter can splice a single escaped string in place and leave every other byte alone.

Scanning is **XML-comment safe**: every regular-expression search runs over a masked view
of the document in which comments, CDATA sections, processing instructions and DOCTYPE
declarations cannot contribute tag matches. A comment such as
``<!-- <data name="Fake"><value>x</value></data> -->`` therefore never produces a span, and
a comment sitting between two real resources does not shift the alignment that the
exporter verifies. If an unterminated construct is found the scan fails closed
(``SpliceScanError``) instead of guessing at boundaries.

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

_DOCTYPE_RE = re.compile(r"<!DOCTYPE\b", re.IGNORECASE)

_ENTITY_RE = re.compile(r"&(#x[0-9A-Fa-f]+|#\d+|lt|gt|amp|quot|apos);")
_NAMED_ENTITIES = {
    "lt": "<",
    "gt": ">",
    "amp": "&",
    "quot": '"',
    "apos": "'",
}


class SpliceScanError(ValueError):
    """Raised when raw-text boundaries cannot be established safely (fail closed)."""


@dataclass(frozen=True)
class _Masked:
    """A copy of the document with non-markup regions blanked out, plus their offsets.

    ``text`` has the same length as the source and keeps newlines, so offsets computed on
    the mask are directly usable against the original bytes.
    """

    text: str
    regions: tuple[tuple[int, int], ...]
    comments: tuple[tuple[int, int], ...] = ()


def _mask_non_markup(text: str) -> _Masked:
    """Blank comments/CDATA/PI/DOCTYPE so they can never be mistaken for markup.

    Every region is replaced by spaces (newlines preserved) — length and therefore all
    offsets are unchanged. Unterminated regions raise :class:`SpliceScanError`: an
    unterminated comment would swallow the rest of the document, and silently treating it
    as text is exactly how a translation lands in the wrong element.
    """
    chars = list(text)
    regions: list[tuple[int, int]] = []
    comments: list[tuple[int, int]] = []

    def _blank(start: int, end: int) -> None:
        for idx in range(start, end):
            if chars[idx] not in "\r\n":
                chars[idx] = " "

    i = 0
    length = len(text)
    while i < length:
        if text.startswith("<!--", i):
            end = text.find("-->", i + 4)
            if end < 0:
                raise SpliceScanError(
                    f"unterminated XML comment starting at offset {i}; refusing to locate "
                    "<data>/<value> boundaries in a document with unbalanced comments."
                )
            end += 3
            _blank(i, end)
            regions.append((i, end))
            comments.append((i, end))
            i = end
            continue
        if text.startswith("<![CDATA[", i):
            end = text.find("]]>", i + 9)
            if end < 0:
                raise SpliceScanError(
                    f"unterminated CDATA section starting at offset {i}; refusing to locate "
                    "<data>/<value> boundaries."
                )
            end += 3
            # Keep the delimiters visible so `has_cdata` detection still works; blank only
            # the enclosed content.
            _blank(i + 9, end - 3)
            regions.append((i, end))
            i = end
            continue
        if text.startswith("<?", i):
            end = text.find("?>", i + 2)
            if end < 0:
                raise SpliceScanError(
                    f"unterminated processing instruction starting at offset {i}."
                )
            end += 2
            _blank(i, end)
            regions.append((i, end))
            i = end
            continue
        if text[i] == "<" and _DOCTYPE_RE.match(text, i):
            # DOCTYPE may carry an internal subset in [...]; track brackets to find the end.
            depth = 0
            j = i
            while j < length:
                ch = text[j]
                if ch == "[":
                    depth += 1
                elif ch == "]":
                    depth -= 1
                elif ch == ">" and depth <= 0:
                    j += 1
                    break
                j += 1
            else:
                raise SpliceScanError(
                    f"unterminated DOCTYPE declaration starting at offset {i}."
                )
            _blank(i, j)
            regions.append((i, j))
            i = j
            continue
        i += 1

    return _Masked(
        text="".join(chars), regions=tuple(regions), comments=tuple(comments)
    )


def _iter_outside(
    regex: re.Pattern[str], masked: _Masked, start: int = 0, end: int | None = None
) -> list[re.Match[str]]:
    """All ``regex`` matches in the masked text that do not overlap a blanked region."""
    limit = len(masked.text) if end is None else min(end, len(masked.text))
    matches: list[re.Match[str]] = []
    for match in regex.finditer(masked.text, start, limit):
        if any(s < match.end() and match.start() < e for s, e in masked.regions):
            continue
        matches.append(match)
    return matches


def _search_outside(
    regex: re.Pattern[str], masked: _Masked, start: int, end: int | None = None
) -> re.Match[str] | None:
    """First ``regex`` match at/after ``start`` that is not inside a blanked region."""
    limit = len(masked.text) if end is None else min(end, len(masked.text))
    cursor = start
    while cursor <= limit:
        match = regex.search(masked.text, cursor, limit)
        if match is None:
            return None
        if not any(s < match.end() and match.start() < e for s, e in masked.regions):
            return match
        # Skip to the end of the region that swallowed this match (regions are ordered).
        next_cursor = match.start() + 1
        for s, e in masked.regions:
            if s <= match.start() < e:
                next_cursor = e
                break
        cursor = next_cursor
    return None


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
    """Locate top-level ``<data>`` elements (in document order) and their value spans.

    Comments, CDATA sections, processing instructions and DOCTYPE declarations are masked
    out first, so fake ``<data>``/``<value>`` tags inside a comment are never located and a
    comment between real resources cannot break the open/close pairing. All returned
    offsets index the *original* text (masking preserves length).

    Raises:
        SpliceScanError: an unterminated comment/CDATA/PI/DOCTYPE makes safe boundaries
            unprovable; callers must fail closed.
    """
    masked = _mask_non_markup(text)
    spans: list[ValueSpan] = []
    stack: list[tuple[int, str]] = []
    # Interleave data open/close tags in document order via a merged scan.
    events: list[tuple[int, str, re.Match[str]]] = [
        (m.start(), "open", m) for m in _iter_outside(_DATA_OPEN_RE, masked)
    ]
    events.extend(
        (m.start(), "close", m) for m in _iter_outside(_DATA_CLOSE_RE, masked)
    )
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
        spans.append(_scan_single_data(masked, open_start, open_name, match.end()))

    return spans


def _scan_single_data(masked: _Masked, data_start: int, name: str, data_end: int) -> ValueSpan:
    """Locate the ``<value>`` child of one ``<data>`` element, ignoring comments.

    ``masked`` must be the mask of the original document; every offset stored in the
    returned :class:`ValueSpan` is a position in that original document.
    """
    text = masked.text
    value_open = _search_outside(_VALUE_OPEN_RE, masked, data_start, data_end)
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
        next_open = _search_outside(_VALUE_OPEN_RE, masked, cursor, data_end)
        next_close = _search_outside(_VALUE_CLOSE_RE, masked, cursor, data_end)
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

    raw_value = text[open_tag_end:close_start]
    # `masked.text` blanks comment bodies, so a comment between <value> tags no longer looks
    # like a child element. A comment actually *inside* the value text is still detected
    # explicitly: splicing over it would delete the comment, so such a span is reported as
    # carrying child content and the exporter fails closed instead.
    masked_value = masked.text[open_tag_end:close_start]
    has_comment_inside = any(
        start >= open_tag_end and end <= close_start for start, end in masked.comments
    )
    return ValueSpan(
        name=name,
        data_start=data_start,
        data_end=data_end,
        value_open_end=open_tag_end,
        value_text_start=open_tag_end,
        value_text_end=close_start,
        value_close_start=close_start,
        has_child_elements="<" in masked_value or has_comment_inside,
        has_cdata="<![CDATA[" in raw_value,
    )


__all__ = [
    "SpliceScanError",
    "ValueSpan",
    "scan_value_spans",
    "xml_escape_text",
    "xml_unescape",
]
