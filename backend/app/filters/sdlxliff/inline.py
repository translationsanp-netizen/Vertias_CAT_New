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

**Exact delimiter pairing.** Delimiter-style codes are only accepted as their documented
open/close pair — ``bpt``→``ept``, ``bx``→``ex``, ``it``→``et`` — and the closing element
must carry the same ``id`` as its opener. A mismatched pair (``<bpt id="1">…</et>``), a
missing id on either half, or a lone isolated code is rejected with ``SDLXLIFF_MALFORMED``
rather than normalized into another pair on export, because re-emitting a different element
than the file contained would silently rewrite the vendor's markup.

**Isolated codes (`it`/`et`) are supported only as a matched pair.** OASIS XLIFF 1.2 also
allows a *standalone* ``<it/>``/``<et/>`` (an isolated code with no counterpart), but the
platform models inline codes as either paired or void codes, and re-emitting a lone isolated
code as a ``<g>``/``<x>`` would change the document's markup. That valid-but-unverified form
is therefore rejected explicitly (``SDLXLIFF_MALFORMED`` with
``reason="isolated_code_without_pair"``) and documented as unsupported in
``docs/sdlxliff-trados-workflow.md`` instead of being approximated.

**Segment-scoped identity.** One extractor serves a whole trans-unit so platform tag codes
stay unique across its segments, but every code is also recorded under the segment (``mid``)
that produced it (``codes_by_mid``). Inline-code identity is therefore always resolved inside
one segment, never across segments that happen to reuse the same Studio ``id``.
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
# the document text flows BETWEEN the open/close siblings. The pairing is exact — a closing
# element may only close its documented opener (`bpt`→`ept`, `bx`→`ex`, `it`→`et`).
DELIMITER_PAIR_OPEN_TO_CLOSE: dict[str, str] = {"bpt": "ept", "bx": "ex", "it": "et"}
DELIMITER_PAIR_CLOSE_TO_OPEN: dict[str, str] = {
    close: open_ for open_, close in DELIMITER_PAIR_OPEN_TO_CLOSE.items()
}
_OPEN_DELIMITER_CODES = set(DELIMITER_PAIR_OPEN_TO_CLOSE)
_CLOSE_DELIMITER_CODES = set(DELIMITER_PAIR_CLOSE_TO_OPEN)
_ISOLATED_CODES = {"it", "et"}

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
        # Two *independent* stacks. Container pairs (`g`, nested non-seg `mrk`) are opened
        # and closed by the recursive walk itself; delimiter pairs (`bpt/ept`, `bx/ex`,
        # `it/et`) are siblings of the surrounding text and are matched by their closing
        # element. Keeping them apart means a malformed closer can only ever consume a
        # *delimiter* opener — never a `g`/`mrk` container entry (which used to pop the
        # container and then raise an unhandled IndexError on the container's own pop).
        self._containers: list[
            tuple[str, str | None, str]
        ] = []  # (tag_code, xliff id, element)
        # (tag_code, xliff id, element, container path at open). The path — not just its
        # length — is recorded so a pair that is reopened in a *sibling* container after its
        # opener's container closed is caught too, and so the crossing diagnostic can name
        # both sides without indexing a stack that may already be empty.
        self._delimiters: list[
            tuple[str, str | None, str, tuple[tuple[str, str], ...]]
        ] = []
        self.comment_marks = 0
        self.nested_marks = 0
        self.inline_code_ids: list[str] = []
        # mid -> platform tag codes minted while walking that segment, and mid -> the
        # Studio inline ids seen there. Identity/remapping is always resolved per segment.
        self.codes_by_mid: dict[str, list[str]] = {}
        self.code_ids_by_mid: dict[str, list[str]] = {}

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

    def _container_path(self) -> tuple[tuple[str, str], ...]:
        """Container nesting at the current walk position: ((tag_code, element), …)."""
        return tuple((code, element) for code, _id, element in self._containers)

    def _protect_text(self, text: str) -> str:
        if not text:
            return ""
        tagged, self._ph = protect_placeholders_in_text(text, self.registry, self._ph)
        return tagged

    # ── traversal ────────────────────────────────────────────────────────
    def extract_segment(self, container: etree._Element, mid: str) -> str:
        """Extract one segment mark, sharing this unit's code numbering.

        Codes minted here are recorded under ``mid`` so target carry-over can resolve
        inline-code identity inside this segment only.
        """
        self.mid = mid
        codes_before = set(self.registry)
        ids_before = len(self.inline_code_ids)
        tagged = self.extract(container)
        self.codes_by_mid[mid] = [
            code for code in self.registry if code not in codes_before
        ]
        self.code_ids_by_mid[mid] = list(self.inline_code_ids[ids_before:])
        return tagged

    def extract(self, container: etree._Element) -> str:
        parts: list[str] = []
        self._walk(container, parts)
        unclosed_all = list(self._containers) + [
            (code, xliff_id, element)
            for code, xliff_id, element, _path in self._delimiters
        ]
        if unclosed_all:
            unclosed = [element for _code, _id, element in unclosed_all]
            isolated = [name for name in unclosed if name in _ISOLATED_CODES]
            if isolated:
                raise CatDomainError(
                    DiagnosticErrorCode.SDLXLIFF_MALFORMED,
                    (
                        f"SDLXLIFF segment {self.mid} of trans-unit '{self.unit_id}' contains "
                        f"a standalone isolated inline code "
                        f"('<{isolated[0]}/>' without its "
                        f"'<{DELIMITER_PAIR_OPEN_TO_CLOSE.get(isolated[0]) or DELIMITER_PAIR_CLOSE_TO_OPEN.get(isolated[0], '?')}'"
                        " counterpart). VeritasCAT supports isolated codes only as a matched "
                        "it/et pair; re-emitting a lone isolated code would change the "
                        "document's markup."
                    ),
                    stage=ProcessingStage.INTERCHANGE_PARSE,
                    http_status=400,
                    recovery_hint=(
                        "Open the file in SDL Trados Studio and re-save it (Studio writes "
                        "matched pairs / standard g, x or ph codes), or remove the standalone "
                        "isolated code before uploading."
                    ),
                    diagnostics={
                        "unit": self.unit_id,
                        "mid": self.mid,
                        "reason": "isolated_code_without_pair",
                        "unclosed_elements": unclosed,
                    },
                )
            raise CatDomainError(
                DiagnosticErrorCode.SDLXLIFF_MALFORMED,
                (
                    f"SDLXLIFF segment {self.mid} of trans-unit '{self.unit_id}' has "
                    f"unbalanced inline codes (unclosed: "
                    f"{', '.join(f'<{element}>' for element in unclosed)})."
                ),
                stage=ProcessingStage.INTERCHANGE_PARSE,
                http_status=400,
                diagnostics={
                    "unit": self.unit_id,
                    "mid": self.mid,
                    "reason": "unbalanced_inline_codes",
                    "unclosed_elements": unclosed,
                },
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
                self._containers.append((code, child.get("id"), name))
                parts.append(f"<{code}>")
                self._walk(child, parts)
                parts.append(f"</{code}>")
                self._containers.pop()
            elif name in _OPEN_DELIMITER_CODES:
                code = self._pair(child, element_name=name, label=name)
                # The element's own text is the code representation (metadata), not prose; it
                # is kept so the exported code is byte-faithful when the segment is rewritten.
                self.registry[code].native_ref["code_text"] = child.text or ""
                self._delimiters.append(
                    (code, child.get("id"), name, self._container_path())
                )
                parts.append(f"<{code}>")
            elif name in _CLOSE_DELIMITER_CODES:
                # `ept`/`ex`/`et` intentionally reuse their opener's id, so no id recording.
                expected_open = DELIMITER_PAIR_CLOSE_TO_OPEN[name]
                if not self._delimiters:
                    isolated_hint = (
                        " A standalone isolated code is not supported; isolated codes are "
                        "only accepted as a matched it/et pair."
                        if name in _ISOLATED_CODES
                        else ""
                    )
                    raise CatDomainError(
                        DiagnosticErrorCode.SDLXLIFF_MALFORMED,
                        (
                            f"SDLXLIFF segment {self.mid} of trans-unit '{self.unit_id}' "
                            f"closes inline code '<{name}>' without a matching "
                            f"'<{expected_open}>' opener.{isolated_hint}"
                        ),
                        stage=ProcessingStage.INTERCHANGE_PARSE,
                        http_status=400,
                        recovery_hint=(
                            "Re-save the file in SDL Trados Studio so inline codes are emitted "
                            "as complete, matched pairs."
                        ),
                        diagnostics={
                            "unit": self.unit_id,
                            "mid": self.mid,
                            "reason": (
                                "isolated_code_without_pair"
                                if name in _ISOLATED_CODES
                                else "delimiter_close_without_opener"
                            ),
                            "element": name,
                            "expected_opener": expected_open,
                        },
                    )
                code, opened_id, opened_name, opened_path = self._delimiters[-1]

                # A delimiter code may not span across a container in *either* direction:
                #   - opened outside, closed inside   (`<bpt/><g>…<ept/></g>`)
                #   - opened inside,  closed outside  (`<g><bpt/>…</g><ept/>`)
                # would both re-emit as a crossed pair and corrupt the markup. Compare the
                # recorded container path with the current one so sibling containers at the
                # same depth are caught as well.
                closing_path = self._container_path()
                if opened_path != closing_path:
                    raise CatDomainError(
                        DiagnosticErrorCode.SDLXLIFF_MALFORMED,
                        (
                            f"SDLXLIFF segment {self.mid} of trans-unit '{self.unit_id}' has "
                            f"a crossed inline code pair: '<{opened_name}>' (id "
                            f"{opened_id!r}) was opened {_describe_container_path(opened_path)} "
                            f"but '<{name}>' closes it "
                            f"{_describe_container_path(closing_path)}, so the pair does not "
                            "nest inside the container structure."
                        ),
                        stage=ProcessingStage.INTERCHANGE_PARSE,
                        http_status=400,
                        recovery_hint=(
                            "Re-save the file in SDL Trados Studio so paired inline codes do "
                            "not cross a g/mrk container boundary."
                        ),
                        diagnostics={
                            "unit": self.unit_id,
                            "mid": self.mid,
                            "reason": "delimiter_pair_crosses_container",
                            "opened_element": opened_name,
                            "closed_element": name,
                            "opened_id": opened_id,
                            "closed_id": child.get("id"),
                            # Both sides are derived from the recorded path and the live
                            # stack; neither is indexed without a bounds check.
                            "opened_container": opened_path[-1][1]
                            if opened_path
                            else None,
                            "closing_container": (
                                closing_path[-1][1] if closing_path else None
                            ),
                            "opened_container_path": [
                                name for _code, name in opened_path
                            ],
                            "closing_container_path": [
                                name for _code, name in closing_path
                            ],
                            "opened_container_depth": len(opened_path),
                            "closing_container_depth": len(closing_path),
                            "crossing_direction": _crossing_direction(
                                opened_path, closing_path
                            ),
                        },
                    )

                # Exact pair compatibility: <bpt> may only be closed by <ept>, <bx> by <ex>,
                # <it> by <et>. Anything else would have to be rewritten as a different
                # element on export, which is a silent markup change.
                if opened_name in _OPEN_DELIMITER_CODES and (
                    DELIMITER_PAIR_OPEN_TO_CLOSE[opened_name] != name
                ):
                    raise CatDomainError(
                        DiagnosticErrorCode.SDLXLIFF_MALFORMED,
                        (
                            f"SDLXLIFF segment {self.mid} of trans-unit '{self.unit_id}' has "
                            f"a mismatched inline code pair: '<{opened_name}>' must be closed "
                            f"by '<{DELIMITER_PAIR_OPEN_TO_CLOSE[opened_name]}>' but was "
                            f"closed by '<{name}>'."
                        ),
                        stage=ProcessingStage.INTERCHANGE_PARSE,
                        http_status=400,
                        recovery_hint=(
                            "Correct the malformed inline code pair (bpt/ept, bx/ex, it/et) in "
                            "SDL Trados Studio and re-save the file."
                        ),
                        diagnostics={
                            "unit": self.unit_id,
                            "mid": self.mid,
                            "reason": "delimiter_pair_mismatch",
                            "opened_element": opened_name,
                            "closed_element": name,
                            "expected_closer": DELIMITER_PAIR_OPEN_TO_CLOSE.get(
                                opened_name
                            ),
                            "opened_id": opened_id,
                            "closed_id": child.get("id"),
                        },
                    )

                # Code ids are the pairing contract, so they must be present on both halves
                # and identical. A half-open id cannot be verified and is rejected too.
                ext_id = child.get("id")
                if (opened_id is None) != (ext_id is None):
                    raise CatDomainError(
                        DiagnosticErrorCode.SDLXLIFF_MALFORMED,
                        (
                            f"SDLXLIFF segment {self.mid} of trans-unit '{self.unit_id}' has "
                            f"an inline code pair '<{opened_name}>'/'<{name}>' with an id on "
                            f"only one half (opener id={opened_id!r}, closer id={ext_id!r}); "
                            "the pair cannot be verified."
                        ),
                        stage=ProcessingStage.INTERCHANGE_PARSE,
                        http_status=400,
                        diagnostics={
                            "unit": self.unit_id,
                            "mid": self.mid,
                            "reason": "delimiter_code_id_missing",
                            "opened_element": opened_name,
                            "closed_element": name,
                            "opened_id": opened_id,
                            "closed_id": ext_id,
                        },
                    )
                if (
                    ext_id is not None
                    and opened_id is not None
                    and str(ext_id) != str(opened_id)
                ):
                    raise CatDomainError(
                        DiagnosticErrorCode.SDLXLIFF_MALFORMED,
                        (
                            f"SDLXLIFF segment {self.mid} of trans-unit '{self.unit_id}' has "
                            f"an inline code id mismatch: '<{opened_name}>' opened id "
                            f"'{opened_id}' but '<{name}>' closed id '{ext_id}'."
                        ),
                        stage=ProcessingStage.INTERCHANGE_PARSE,
                        http_status=400,
                        diagnostics={
                            "unit": self.unit_id,
                            "mid": self.mid,
                            "reason": "delimiter_code_id_mismatch",
                            "opened_element": opened_name,
                            "closed_element": name,
                            "opened_id": opened_id,
                            "closed_id": ext_id,
                        },
                    )

                # Every check passed: only now may the opener leave the stack.
                self._delimiters.pop()

                # Record the exact closing element so export re-emits the same pair and can
                # never substitute a different delimiter element.
                self.registry[code].native_ref["close_element"] = name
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
                self._containers.append((code, child.get("id"), name))
                parts.append(f"<{code}>")
                self._walk(child, parts)
                parts.append(f"</{code}>")
                self._containers.pop()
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


def _describe_container_path(path: tuple[tuple[str, str], ...]) -> str:
    """Human-readable description of a container path (never indexes an empty stack)."""
    if not path:
        return "outside any container"
    # The platform tag code is included so two *sibling* containers of the same kind are
    # distinguishable in the message (`<g g1>` vs `<g g2>`).
    rendered = " > ".join(f"<{element} {code}>" for code, element in path)
    return f"inside container {rendered}"


def _crossing_direction(
    opened_path: tuple[tuple[str, str], ...],
    closing_path: tuple[tuple[str, str], ...],
) -> str:
    """Classify how a delimiter pair crosses a container boundary."""
    if len(opened_path) < len(closing_path):
        return "opened_outside_closed_inside"
    if len(opened_path) > len(closing_path):
        return "opened_inside_closed_outside"
    return "opened_in_a_sibling_container"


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
                # Re-emit exactly the pair the document contained: a delimiter opener whose
                # recorded closer is not the documented counterpart would mean the parse-time
                # pairing guarantee was bypassed, so export refuses instead of normalizing.
                canonical_closer = DELIMITER_PAIR_OPEN_TO_CLOSE[element_name]
                recorded_closer = str(native.get("close_element") or canonical_closer)
                if recorded_closer != canonical_closer:
                    raise CatDomainError(
                        DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
                        (
                            f"Refusing to export inline code '<{element_name} "
                            f"id={native.get('xliff_id')!r}>': its recorded closing element "
                            f"'{recorded_closer}' is not the documented counterpart "
                            f"'{canonical_closer}'."
                        ),
                        stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
                        http_status=422,
                        recovery_hint=(
                            "Re-import the SDLXLIFF file; its inline code pairing must be "
                            "bpt/ept, bx/ex or it/et."
                        ),
                        diagnostics={
                            "element": element_name,
                            "recorded_close_element": recorded_closer,
                            "expected_close_element": canonical_closer,
                        },
                    )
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
