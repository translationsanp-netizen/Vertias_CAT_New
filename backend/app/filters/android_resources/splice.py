"""Byte-surgical span location for Android ``res/values`` resource files.

Android export must modify **only** the text of the resource values the user translated:
element order, comments, namespace declarations, ``tools:`` metadata, ``product``/
``translatable``/``formatted`` attributes, unknown resource types (``<dimen>``, ``<color>``,
``<style>``…) and every untouched value have to survive byte for byte. Re-serializing the
document with an XML library would rewrite quote style, entity spelling, self-closing forms
and indentation — silent normalization of content the user never asked to change.

This module therefore scans the **original bytes** with a small, quote/comment/CDATA-aware
tokenizer (no re-serialization) and returns:

- ``RawNode`` records for every element, comment and processing instruction with exact
  source offsets (used to prove that untouched regions did not change);
- :class:`AndroidValueSpan` records for every ``<string>``, ``<string-array>`` ``<item>`` and
  ``<plurals>`` ``<item>``, with the exact inner-content span that may be replaced;
- helpers to read (entity/CDATA-aware) and escape the raw content.

The scan **fails closed** (:class:`SpliceScanError`) on unterminated comments, CDATA
sections, processing instructions, DOCTYPE declarations or unbalanced tags: an ambiguous
boundary is exactly how a translation lands in the wrong element.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_ENTITY_RE = re.compile(r"&(#x[0-9A-Fa-f]+|#\d+|lt|gt|amp|quot|apos);")
_NAMED_ENTITIES = {
    "lt": "<",
    "gt": ">",
    "amp": "&",
    "quot": '"',
    "apos": "'",
}
_ATTR_RE = re.compile(r"""([^\s=/>]+)\s*=\s*("[^"]*"|'[^']*')""")
_QNAME_RE = re.compile(r"[A-Za-z_][\w.\-]*(?::[A-Za-z_][\w.\-]*)?")

VALUE_CONTAINER_TAGS = ("string", "plurals", "string-array")


class SpliceScanError(ValueError):
    """Raised when raw-text boundaries cannot be established safely (fail closed)."""


@dataclass(frozen=True)
class RawNode:
    """One element / comment / processing instruction located in the raw bytes."""

    qname: str
    localname: str
    prefix: str
    attrs: tuple[tuple[str, str], ...]
    start: int
    open_end: int
    close_start: int | None
    end: int
    self_closing: bool
    parent: int | None
    depth: int
    special_kind: str | None = None  # "comment" | "pi"

    @property
    def is_special(self) -> bool:
        return self.special_kind is not None

    def attr(self, name: str) -> str | None:
        for key, value in self.attrs:
            if key == name:
                return value
        return None


@dataclass(frozen=True)
class AndroidValueSpan:
    """Raw offsets of one translatable Android resource unit."""

    resource_type: str  # "string" | "string-array" | "plurals"
    name: str
    product: str | None
    quantity: str | None
    item_index: int | None
    node_index: int
    qname: str
    self_closing: bool
    content_start: int | None
    content_end: int | None
    has_cdata: bool
    children: tuple[int, ...]

    @property
    def has_child_elements(self) -> bool:
        return bool(self.children)

    def signature(self) -> tuple[str, str, str | None, str | None, int | None]:
        return (
            self.resource_type,
            self.name,
            self.product,
            self.quantity,
            self.item_index,
        )


@dataclass
class AndroidRawScan:
    text: str
    nodes: list[RawNode]
    values: list[AndroidValueSpan]
    cdata_nodes: frozenset[int]

    def raw(self, node_index: int) -> str:
        node = self.nodes[node_index]
        return self.text[node.start : node.end]

    def open_raw(self, node_index: int) -> str:
        node = self.nodes[node_index]
        return self.text[node.start : node.open_end]

    def close_raw(self, node_index: int) -> str:
        node = self.nodes[node_index]
        if node.close_start is None:
            return ""
        return self.text[node.close_start : node.end]

    def children_of(self, node_index: int) -> list[int]:
        return [idx for idx, node in enumerate(self.nodes) if node.parent == node_index]

    def node_text(self, node_index: int) -> str:
        """Entity/CDATA-aware text content of one element (comments contribute nothing)."""
        node = self.nodes[node_index]
        if node.is_special or node.self_closing:
            return ""
        assert node.close_start is not None
        pieces: list[str] = []
        cursor = node.open_end
        for child_index in self.children_of(node_index):
            child = self.nodes[child_index]
            if child.start > cursor:
                pieces.append(_read_text(self.text[cursor : child.start]))
            pieces.append(self.node_text(child_index))
            cursor = child.end
        if cursor < node.close_start:
            pieces.append(_read_text(self.text[cursor : node.close_start]))
        return "".join(pieces)

    def value_text(self, span: AndroidValueSpan) -> str:
        return self.node_text(span.node_index)

    def value_content_raw(self, span: AndroidValueSpan) -> str:
        if span.self_closing or span.content_start is None or span.content_end is None:
            return ""
        return self.text[span.content_start : span.content_end]


def xml_unescape(raw: str) -> str:
    def _sub(match: re.Match[str]) -> str:
        tok = match.group(1)
        if tok.startswith(("#x", "#X")):
            try:
                return chr(int(tok[2:], 16))  # noqa: FURB166 - '#x' prefix, not a 0x literal
            except ValueError:  # pragma: no cover - invalid refs never parse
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

    A literal carriage return is written as ``&#13;`` because an XML parser normalizes raw
    CR bytes to LF, which would silently corrupt values that intentionally contain CR.
    """
    return (
        value.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace("\r", "&#13;")
    )


def escape_cdata(value: str) -> str:
    """Wrap a value in a CDATA section, splitting an embedded ``]]>`` safely."""
    return "<![CDATA[" + value.replace("]]>", "]]]]><![CDATA[>") + "]]>"


def _read_text(raw: str) -> str:
    """Read a raw character-data run (may contain CDATA sections) as parsed text."""
    out: list[str] = []
    i = 0
    while True:
        start = raw.find("<![CDATA[", i)
        if start < 0:
            out.append(xml_unescape(raw[i:]))
            return "".join(out)
        out.append(xml_unescape(raw[i:start]))
        end = raw.find("]]>", start + 9)
        if end < 0:  # pragma: no cover - scanner rejects this first
            raise SpliceScanError("unterminated CDATA section inside element content.")
        out.append(raw[start + 9 : end])
        i = end + 3


def _find_tag_end(text: str, start: int) -> int:
    """Index just past the ``>`` of the tag at ``start`` (quote-aware), or -1."""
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


def _parse_attrs(tag_body: str, *, offset: int) -> tuple[list[tuple[str, str]], bool]:
    """Parse the attribute part of a start tag; returns (attrs, consumed_fully)."""
    attrs: list[tuple[str, str]] = []
    cursor = 0
    length = len(tag_body)
    while cursor < length:
        while cursor < length and tag_body[cursor] in " \t\r\n":
            cursor += 1
        if cursor >= length:
            break
        match = _ATTR_RE.match(tag_body, cursor)
        if match is None:
            raise SpliceScanError(
                f"unparseable attribute syntax at offset {offset + cursor} in a start tag."
            )
        raw_value = match.group(2)
        attrs.append((match.group(1), xml_unescape(raw_value[1:-1])))
        cursor = match.end()
    return attrs, True


def scan_android_document(text: str) -> AndroidRawScan:
    """Scan raw Android values XML into element/value spans, without re-serializing."""
    nodes: list[RawNode] = []
    values: list[AndroidValueSpan] = []
    cdata_nodes: set[int] = set()
    stack: list[int] = []
    length = len(text)
    i = 0

    def _current_parent() -> int | None:
        return stack[-1] if stack else None

    while i < length:
        ch = text[i]
        if ch != "<":
            i += 1
            continue

        if text.startswith("<!--", i):
            end = text.find("-->", i + 4)
            if end < 0:
                raise SpliceScanError(
                    f"unterminated XML comment starting at offset {i}."
                )
            end += 3
            nodes.append(
                RawNode(
                    qname="",
                    localname="",
                    prefix="",
                    attrs=(),
                    start=i,
                    open_end=end,
                    close_start=None,
                    end=end,
                    self_closing=True,
                    parent=_current_parent(),
                    depth=len(stack),
                    special_kind="comment",
                )
            )
            i = end
            continue

        if text.startswith("<![CDATA[", i):
            end = text.find("]]>", i + 9)
            if end < 0:
                raise SpliceScanError(
                    f"unterminated CDATA section starting at offset {i}."
                )
            parent = _current_parent()
            if parent is not None:
                cdata_nodes.add(parent)
            i = end + 3
            continue

        if text.startswith("<?", i):
            end = text.find("?>", i + 2)
            if end < 0:
                raise SpliceScanError(
                    f"unterminated processing instruction starting at offset {i}."
                )
            end += 2
            nodes.append(
                RawNode(
                    qname="",
                    localname="",
                    prefix="",
                    attrs=(),
                    start=i,
                    open_end=end,
                    close_start=None,
                    end=end,
                    self_closing=True,
                    parent=_current_parent(),
                    depth=len(stack),
                    special_kind="pi",
                )
            )
            i = end
            continue

        if text.startswith("<!", i):
            raise SpliceScanError(
                f"unexpected markup declaration '<!' at offset {i}; a DOCTYPE/DTD is not "
                "allowed in an Android resource file."
            )

        if text.startswith("</", i):
            tag_end = _find_tag_end(text, i)
            if tag_end < 0:
                raise SpliceScanError(f"unterminated end tag starting at offset {i}.")
            name = text[i + 2 : tag_end - 1].strip()
            if not stack:
                raise SpliceScanError(
                    f"end tag '</{name}>' at offset {i} has no matching start tag."
                )
            node_index = stack.pop()
            node = nodes[node_index]
            if node.qname != name:
                raise SpliceScanError(
                    f"mismatched end tag '</{name}>' at offset {i}; expected "
                    f"'</{node.qname}>'."
                )
            nodes[node_index] = RawNode(
                qname=node.qname,
                localname=node.localname,
                prefix=node.prefix,
                attrs=node.attrs,
                start=node.start,
                open_end=node.open_end,
                close_start=i,
                end=tag_end,
                self_closing=False,
                parent=node.parent,
                depth=node.depth,
                special_kind=None,
            )
            i = tag_end
            continue

        # Start tag.
        tag_end = _find_tag_end(text, i)
        if tag_end < 0:
            raise SpliceScanError(f"unterminated start tag starting at offset {i}.")
        raw_tag = text[i:tag_end]
        self_closing = raw_tag.endswith("/>")
        body = raw_tag[1:-2] if self_closing else raw_tag[1:-1]
        stripped = body.lstrip()
        name_start = len(body) - len(stripped)
        qname_match = _QNAME_RE.match(body, name_start)
        if qname_match is None:
            raise SpliceScanError(f"start tag at offset {i} has no element name.")
        qname = qname_match.group(0)
        prefix = qname.split(":", 1)[0] if ":" in qname else ""
        local = qname.split(":", 1)[1] if ":" in qname else qname
        attrs, _ = _parse_attrs(
            body[qname_match.end() :], offset=i + 1 + qname_match.end()
        )
        parent_index = _current_parent()
        node_index = len(nodes)
        nodes.append(
            RawNode(
                qname=qname,
                localname=local,
                prefix=prefix,
                attrs=tuple(attrs),
                start=i,
                open_end=tag_end,
                close_start=None if self_closing else -1,
                end=tag_end,
                self_closing=self_closing,
                parent=parent_index,
                depth=len(stack),
            )
        )
        if not self_closing:
            stack.append(node_index)
        i = tag_end

    if stack:
        unclosed = nodes[stack[-1]]
        raise SpliceScanError(
            f"unclosed element '<{unclosed.qname}>' starting at offset {unclosed.start}."
        )
    # Unclosed elements were pushed with close_start=-1; a non-empty stack is rejected
    # above, so every remaining element must have a real close_start or be self-closing.
    normalized: list[RawNode] = []
    for node in nodes:
        if node.close_start is not None and node.close_start < 0:  # pragma: no cover
            raise SpliceScanError(f"unclosed element '<{node.qname}>'.")
        normalized.append(node)

    values = _collect_value_spans(normalized, frozenset(cdata_nodes))
    return AndroidRawScan(
        text=text,
        nodes=normalized,
        values=values,
        cdata_nodes=frozenset(cdata_nodes),
    )


def _collect_value_spans(
    nodes: list[RawNode], cdata_nodes: frozenset[int]
) -> list[AndroidValueSpan]:
    spans: list[AndroidValueSpan] = []
    for index, node in enumerate(nodes):
        if node.is_special or node.parent is None:
            continue
        parent = nodes[node.parent]
        if parent.parent is not None or parent.is_special:
            continue  # value containers must be direct children of <resources>
        if node.localname == "string":
            spans.append(
                _make_span(
                    nodes,
                    cdata_nodes,
                    index,
                    "string",
                    node.attr("name") or "",
                    node.attr("product"),
                    None,
                    None,
                )
            )
            continue
        if node.localname not in {"plurals", "string-array"}:
            continue
        position = 0
        for child_index, child in enumerate(nodes):
            if child.is_special or child.parent != index or child.localname != "item":
                continue
            quantity = child.attr("quantity") if node.localname == "plurals" else None
            spans.append(
                _make_span(
                    nodes,
                    cdata_nodes,
                    child_index,
                    node.localname,
                    node.attr("name") or "",
                    node.attr("product"),
                    quantity,
                    position,
                )
            )
            position += 1
    return spans


def _make_span(
    nodes: list[RawNode],
    cdata_nodes: frozenset[int],
    index: int,
    resource_type: str,
    name: str,
    product: str | None,
    quantity: str | None,
    item_index: int | None,
) -> AndroidValueSpan:
    node = nodes[index]
    if node.is_special:  # pragma: no cover - callers only pass element nodes
        raise SpliceScanError("internal error: special node cannot be a value span.")
    return AndroidValueSpan(
        resource_type=resource_type,
        name=name,
        product=product,
        quantity=quantity,
        item_index=item_index,
        node_index=index,
        qname=node.qname,
        self_closing=node.self_closing,
        content_start=None if node.self_closing else node.open_end,
        content_end=node.close_start,
        has_cdata=index in cdata_nodes,
        children=tuple(
            child_index
            for child_index, child in enumerate(nodes)
            if child.parent == index
        ),
    )


__all__ = [
    "AndroidRawScan",
    "AndroidValueSpan",
    "RawNode",
    "SpliceScanError",
    "escape_cdata",
    "scan_android_document",
    "xml_escape_text",
    "xml_unescape",
]
