"""SDLXLIFF inline-code extraction and re-emission (Studio-specific rules).

SDLXLIFF puts the translatable text of a segment inside ``<mrk mtype="seg" mid="N">`` and
expresses formatting with ordinary XLIFF 1.2 inline elements. Two rules matter for fidelity:

1. **Inline code ids are the pairing contract.** Studio matches an inline code in
   ``<seg-source>`` with the same ``id`` in ``<target>``. The platform's own tag codes
   (``g1``/``x2``/``ph3``) are internal only; the original ``id`` (which may be numeric,
   ``ph7``, or a GUID) is captured on the tag's ``native_ref`` and re-emitted verbatim.
2. **Text-level placeholders are not XML codes.** ``{0}``/``%s`` inside segment text are
   protected as platform placeholders for QA, but they are re-emitted as plain text — the
   exporter never invents ``<ph>`` elements the source does not have.

Nested ``<mrk>`` elements that are *not* segmentation marks (Studio comment anchors such as
``<mrk mtype="x-sdl-comment" sdl:cid="3">``, terminology marks, …) are preserved as paired
tags, so rewriting a translated segment keeps its comment anchors and inline metadata.
"""

from __future__ import annotations

from typing import Any

from lxml import etree

from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.domain.tags import (
    AstNode,
    AstStandaloneNode,
    AstTextNode,
    parse_tagged_text_to_ast,
)
from app.filters.base import protect_placeholders_in_text
from app.filters.sdlxliff.dialect import (
    attribute_snapshot,
    localname,
    qname,
    require_xliff_ns,
)
from app.interchange.xliff import XLIFF_NS

# Delimiter-style paired codes: the element carries the code's textual representation and
# the document text flows BETWEEN the open/close siblings.
_OPEN_DELIMITER_CODES = {"bpt", "bx", "it"}
_CLOSE_DELIMITER_CODES = {"ept", "ex", "et"}

SUPPORTED_INLINE = "g, bpt/ept, bx/ex, it/et, ph, x, nested mrk (non-seg)"


class SdlInlineExtractor:
    """Walk a ``<seg-source>``/``<target>`` segment container into platform tagged text."""

    def __init__(self, *, unit_id: str, mid: str) -> None:
        self.registry: dict[str, Any] = {}
        self.unit_id = unit_id
        self.mid = mid
        self._g = 0
        self._x = 0
        self._ph = 0
        self._open: list[
            tuple[str, str | None, str]
        ] = []  # (tag_code, xliff id, element)
        self.comment_marks = 0
        self.nested_marks = 0
        self.inline_code_ids: list[str] = []

    # ── tag minting ──────────────────────────────────────────────────────
    def _register(
        self,
        code: str,
        kind: str,
        pair: str | None,
        label: str,
        native: dict[str, Any],
        protected: str | None = None,
    ) -> None:
        from app.domain.tags import TagSpec

        self.registry[code] = TagSpec(
            tag_code=code,
            kind=kind,
            pair_code=pair,
            display_label=label,
            native_ref=native,
            protected_text=protected,
        )

    def _pair(self, el: etree._Element, *, element_name: str, label: str) -> str:
        self._g += 1
        code = f"g{self._g}"
        attrs = attribute_snapshot(el)
        xliff_id = attrs.get("id")
        if xliff_id:
            self.inline_code_ids.append(xliff_id)
        self._register(
            code,
            "open",
            code,
            label,
            {
                "kind": "sdlxliff_mrk" if element_name == "mrk" else "sdlxliff_pair",
                "xliff_element": element_name,
                "xliff_id": xliff_id,
                "attributes": attrs,
            },
        )
        return code

    def _standalone(self, el: etree._Element, *, element_name: str) -> str:
        self._x += 1
        code = f"x{self._x}"
        attrs = attribute_snapshot(el)
        xliff_id = attrs.get("id")
        if xliff_id:
            self.inline_code_ids.append(xliff_id)
        self._register(
            code,
            "standalone",
            None,
            element_name,
            {
                "kind": "sdlxliff_standalone",
                "xliff_element": element_name,
                "xliff_id": xliff_id,
                "attributes": attrs,
            },
        )
        return code

    def _placeholder(self, el: etree._Element) -> str:
        self._ph += 1
        code = f"ph{self._ph}"
        attrs = attribute_snapshot(el)
        protected = "".join(el.itertext())
        xliff_id = attrs.get("id")
        if xliff_id:
            self.inline_code_ids.append(xliff_id)
        self._register(
            code,
            "placeholder",
            None,
            (protected or "ph")[:32],
            {
                "kind": "sdlxliff_ph",
                "xliff_element": "ph",
                "xliff_id": xliff_id,
                "attributes": attrs,
            },
            protected=protected,
        )
        return code

    def _protect_text(self, text: str) -> str:
        if not text:
            return ""
        tagged, self._ph = protect_placeholders_in_text(text, self.registry, self._ph)
        return tagged

    # ── traversal ────────────────────────────────────────────────────────
    def extract_segment(self, container: etree._Element, mid: str) -> str:
        """Extract one segment mark, sharing this unit's code numbering."""
        self.mid = mid
        return self.extract(container)

    def extract(self, container: etree._Element) -> str:
        parts: list[str] = []
        self._walk(container, parts)
        if self._open:
            raise CatDomainError(
                DiagnosticErrorCode.SDLXLIFF_MALFORMED,
                (
                    f"SDLXLIFF segment {self.mid} of trans-unit '{self.unit_id}' has "
                    f"unbalanced inline codes (unclosed: "
                    f"{', '.join(code for code, _i, _e in self._open)})."
                ),
                stage=ProcessingStage.INTERCHANGE_PARSE,
                http_status=400,
                diagnostics={"unit": self.unit_id, "mid": self.mid},
            )
        return "".join(parts)

    def _walk(self, parent: etree._Element, parts: list[str]) -> None:
        if parent.text:
            parts.append(self._protect_text(parent.text))
        for child in parent:
            if not isinstance(child.tag, str):
                continue  # comments/PIs inside a segment are not translatable content
            name = localname(child.tag)
            require_xliff_ns(
                child,
                name,
                f"inline markup of segment {self.mid} (unit '{self.unit_id}')",
            )

            if name == "g":
                code = self._pair(
                    child, element_name="g", label=str(child.get("ctype") or "g")
                )
                self._open.append((code, child.get("id"), name))
                parts.append(f"<{code}>")
                self._walk(child, parts)
                parts.append(f"</{code}>")
                self._open.pop()
            elif name in _OPEN_DELIMITER_CODES:
                code = self._pair(child, element_name=name, label=name)
                # The element's own text is the code representation (metadata), not prose; it
                # is kept so the exported code is byte-faithful when the segment is rewritten.
                self.registry[code].native_ref["code_text"] = child.text or ""
                self._open.append((code, child.get("id"), name))
                parts.append(f"<{code}>")
            elif name in _CLOSE_DELIMITER_CODES:
                # `ept`/`ex`/`et` intentionally reuse their opener's id, so no id recording.
                if not self._open:
                    raise CatDomainError(
                        DiagnosticErrorCode.SDLXLIFF_MALFORMED,
                        (
                            f"SDLXLIFF segment {self.mid} of trans-unit '{self.unit_id}' "
                            f"closes inline code '{name}' without an opener."
                        ),
                        stage=ProcessingStage.INTERCHANGE_PARSE,
                        http_status=400,
                        diagnostics={
                            "unit": self.unit_id,
                            "mid": self.mid,
                            "element": name,
                        },
                    )
                code, opened_id, _opened_name = self._open.pop()
                ext_id = child.get("id")
                if (
                    ext_id is not None
                    and opened_id is not None
                    and str(ext_id) != str(opened_id)
                ):
                    raise CatDomainError(
                        DiagnosticErrorCode.SDLXLIFF_MALFORMED,
                        (
                            f"SDLXLIFF segment {self.mid} of trans-unit '{self.unit_id}' has "
                            f"an inline code id mismatch: opened '{opened_id}', closed by "
                            f"'{ext_id}'."
                        ),
                        stage=ProcessingStage.INTERCHANGE_PARSE,
                        http_status=400,
                        diagnostics={"unit": self.unit_id, "mid": self.mid},
                    )
                self.registry[code].native_ref["close_attributes"] = attribute_snapshot(
                    child
                )
                self.registry[code].native_ref["close_code_text"] = child.text or ""
                parts.append(f"</{code}>")
            elif name == "ph":
                parts.append(f"<{self._placeholder(child)}/>")
            elif name == "x":
                parts.append(f"<{self._standalone(child, element_name='x')}/>")
            elif name == "mrk":
                mtype = str(child.get("mtype") or "").strip().lower()
                if mtype == "seg":
                    raise CatDomainError(
                        DiagnosticErrorCode.SDLXLIFF_UNSUPPORTED_STRUCTURE,
                        (
                            f"SDLXLIFF segment {self.mid} of trans-unit '{self.unit_id}' "
                            'contains a nested <mrk mtype="seg"> segmentation mark; nested '
                            "segmentation cannot be represented without changing Studio's "
                            "segment structure."
                        ),
                        stage=ProcessingStage.INTERCHANGE_PARSE,
                        http_status=400,
                        recovery_hint=(
                            "Re-save the file in SDL Trados Studio so segmentation marks are "
                            "not nested, or flatten the nested segments before upload."
                        ),
                        diagnostics={"unit": self.unit_id, "mid": self.mid},
                    )
                if mtype.startswith("x-sdl-comment") or child.get(
                    qname("http://sdl.com/FileTypes/SdlXliff/1.0", "cid")
                ):
                    self.comment_marks += 1
                else:
                    self.nested_marks += 1
                code = self._pair(
                    child, element_name="mrk", label=str(child.get("mtype") or "mrk")
                )
                self._open.append((code, child.get("id"), name))
                parts.append(f"<{code}>")
                self._walk(child, parts)
                parts.append(f"</{code}>")
                self._open.pop()
            else:
                raise CatDomainError(
                    DiagnosticErrorCode.SDLXLIFF_UNSUPPORTED_INLINE,
                    (
                        f"SDLXLIFF segment {self.mid} of trans-unit '{self.unit_id}' uses an "
                        f"unsupported inline element '{name}' (namespace "
                        f"'{child.tag.split('}')[0][1:] if child.tag.startswith('{') else '(none)'}'). "
                        f"Supported: {SUPPORTED_INLINE}."
                    ),
                    stage=ProcessingStage.INTERCHANGE_PARSE,
                    http_status=400,
                    recovery_hint=(
                        "Convert vendor-specific inline markup to standard XLIFF 1.2 inline "
                        "elements, or re-export the file from SDL Trados Studio."
                    ),
                    diagnostics={
                        "unit": self.unit_id,
                        "mid": self.mid,
                        "element": name,
                    },
                )
            if child.tail:
                parts.append(self._protect_text(child.tail))


def extract_segment_inline(
    container: etree._Element, *, unit_id: str, mid: str
) -> tuple[str, SdlInlineExtractor]:
    extractor = SdlInlineExtractor(unit_id=unit_id, mid=mid)
    return extractor.extract(container), extractor


def _clean_attributes(attrs: dict[str, Any]) -> dict[str, str]:
    return {str(k): str(v) for k, v in attrs.items() if v is not None}


CLOSE_ELEMENT_FOR = {"bpt": "ept", "bx": "ex", "it": "et"}


def emit_segment_inline(
    container: etree._Element,
    tagged_text: str,
    tag_registry: dict[str, dict[str, Any]],
) -> list[str]:
    """Replace a segment container's content with ``tagged_text`` rendered as SDLXLIFF.

    Delimiter-style codes are re-emitted as their original open/close element pair (with the
    original ``id``, attributes and code text), because Studio pairs them by id. Returns the
    inline code ids written, for post-export verification.
    """
    written_ids: list[str] = []
    for child in list(container):
        container.remove(child)
    container.text = None

    ast, issues = parse_tagged_text_to_ast(tagged_text)
    if ast is None or issues:
        raise CatDomainError(
            DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
            "Invalid inline tag syntax while reconstructing an SDLXLIFF segment.",
            stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
            diagnostics={"tagged_text": tagged_text[:200]},
        )

    def _append_text(
        parent: etree._Element, last: etree._Element | None, text: str
    ) -> etree._Element | None:
        if not text:
            return last
        if last is None:
            parent.text = (parent.text or "") + text
        else:
            last.tail = (last.tail or "") + text
        return last

    def _set_attributes(el: etree._Element, attrs: dict[str, Any]) -> None:
        for key, value in attrs.items():
            if value is None:
                continue
            el.set(str(key), str(value))

    def _emit(
        parent: etree._Element, nodes: list[AstNode], last: etree._Element | None
    ) -> etree._Element | None:
        for node in nodes:
            if isinstance(node, AstTextNode):
                last = _append_text(parent, last, node.text)
                continue

            spec = tag_registry.get(getattr(node, "tag_code", "")) or {}
            native = spec.get("native_ref") or {}
            kind = str(native.get("kind") or "")

            if isinstance(node, AstStandaloneNode):
                if kind in {"placeholder", "literal_tag_like"}:
                    # Text-level placeholder protection: re-emit as plain text, never as an
                    # XML code the source document does not contain.
                    last = _append_text(
                        parent, last, str(spec.get("protected_text") or "")
                    )
                    continue
                element_name = str(
                    native.get("xliff_element")
                    or ("ph" if node.kind == "placeholder" else "x")
                )
                el = etree.SubElement(parent, qname(XLIFF_NS, element_name))
                _set_attributes(el, native.get("attributes") or {})
                if element_name == "ph":
                    el.text = str(spec.get("protected_text") or "")
                if native.get("xliff_id"):
                    written_ids.append(str(native["xliff_id"]))
                last = el
                continue

            element_name = str(native.get("xliff_element") or "g")
            if element_name in CLOSE_ELEMENT_FOR:
                open_el = etree.SubElement(parent, qname(XLIFF_NS, element_name))
                _set_attributes(open_el, native.get("attributes") or {})
                code_text = str(native.get("code_text") or "")
                if code_text:
                    open_el.text = code_text
                if native.get("xliff_id"):
                    written_ids.append(str(native["xliff_id"]))
                _emit(parent, node.children, open_el)
                close_el = etree.SubElement(
                    parent, qname(XLIFF_NS, CLOSE_ELEMENT_FOR[element_name])
                )
                close_attrs = dict(native.get("close_attributes") or {})
                if not close_attrs and native.get("attributes"):
                    close_attrs = {
                        key: value
                        for key, value in (native.get("attributes") or {}).items()
                        if localname(key) == "id"
                    }
                _set_attributes(close_el, close_attrs)
                close_text = str(native.get("close_code_text") or "")
                if close_text:
                    close_el.text = close_text
                last = close_el
                continue

            el = etree.SubElement(parent, qname(XLIFF_NS, element_name))
            _set_attributes(el, native.get("attributes") or {})
            if native.get("xliff_id"):
                written_ids.append(str(native["xliff_id"]))
            _emit(el, node.children, None)
            last = el
        return last

    _emit(container, ast, None)
    return written_ids
