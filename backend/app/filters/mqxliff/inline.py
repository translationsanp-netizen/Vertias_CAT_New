"""MQXLIFF inline codes: extraction to platform tagged text and faithful re-emission.

Verified memoQ inline vocabulary (see ``docs/mqxliff-memoq-workflow.md`` §0/§1.2): standard
XLIFF 1.2 codes — ``g``, ``bpt``/``ept``, ``bx``/``ex``, ``it``/``et``, ``ph``, ``x`` and
non-``seg`` ``mrk`` — with memoQ's own code text (for example ``<bpt id="1"
ctype="x-sub">{}</bpt>``) and memoQ payload nested inside ``<ph>`` (for example
``<ph id="1"><mq:rxt .../></ph>``).

Two properties matter for a lossless round trip:

1. code identity is the XLIFF ``id`` plus the element kind, never the position — a translator
   may reorder tags legitimately, and the code must travel with its id;
2. everything inside a code element belongs to the *code*, not to the prose, so it is kept as
   the element's own serialized XML (``element_xml``) and re-emitted verbatim. Rebuilding a
   ``<ph>`` from its text would silently drop memoQ's ``<mq:rxt>`` payload.

Elements that cannot be represented without inventing memoQ semantics fail closed with a
typed diagnostic instead of being flattened.
"""

from __future__ import annotations

from typing import Any

from lxml import etree

from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.domain.tags import (
    AstPairNode,
    AstStandaloneNode,
    AstTextNode,
    TagSpec,
    parse_tagged_text_to_ast,
)
from app.filters.base import protect_placeholders_in_text
from app.filters.mqxliff.dialect import (
    XLIFF_NS,
    attribute_snapshot,
    localname,
    namespace_of,
    require_xliff_ns,
)

# Delimiter-style pairs: the closer must match the opener exactly.
DELIMITER_PAIR_OPEN_TO_CLOSE = {"bpt": "ept", "bx": "ex", "it": "et"}
DELIMITER_PAIR_CLOSE_TO_OPEN = {v: k for k, v in DELIMITER_PAIR_OPEN_TO_CLOSE.items()}
_ISOLATED_CODES = {"it", "et"}
SUPPORTED_INLINE = "g, bpt/ept, bx/ex, it/et, ph, x, non-seg mrk"


def _serialize(el: etree._Element) -> str:
    return etree.tostring(el, encoding="unicode", with_tail=False)


class MqInlineExtractor:
    """Walk a memoQ ``<source>``/``<target>`` container into platform tagged text."""

    def __init__(self, *, unit_id: str) -> None:
        self.registry: dict[str, TagSpec] = {}
        self.unit_id = unit_id
        self._g = 0
        self._x = 0
        self._ph = 0
        # Container pairs opened by the recursive walk itself (``g``, non-seg ``mrk``).
        self._containers: list[tuple[str, str | None, str]] = []
        # Delimiter pairs (``bpt/ept``, ``bx/ex``, ``it/et``), matched by their closer, with
        # the container path they were opened in so a crossed pair can be diagnosed.
        self._delimiters: list[
            tuple[str, str | None, str, tuple[tuple[str, str], ...]]
        ] = []
        self.inline_code_ids: list[str] = []
        self.mrk_containers = 0
        self.ph_with_payload = 0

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
        # The nesting depth of the code (container pairs + open delimiter pairs) is part of
        # the import inventory: it lets a carried-over target be re-expressed on the source's
        # tag codes positionally when memoQ renumbered the ids in one of the containers.
        native.setdefault("depth", len(self._containers) + len(self._delimiters))
        self.registry[code] = TagSpec(
            tag_code=code,
            kind=kind,
            pair_code=pair,
            display_label=label,
            native_ref=native,
            protected_text=protected,
        )

    def _pair(self, el: etree._Element, *, element_name: str) -> str:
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
            str(el.get("ctype") or element_name),
            {
                "kind": "mq_mrk" if element_name == "mrk" else "mq_pair",
                "xliff_element": element_name,
                "xliff_id": xliff_id,
                "attributes": attrs,
            },
        )
        return code

    def _delimiter_open(self, el: etree._Element, *, element_name: str) -> str:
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
            element_name,
            {
                "kind": "mq_delimiter",
                "xliff_element": element_name,
                "xliff_id": xliff_id,
                "attributes": attrs,
                "element_xml": _serialize(el),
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
                "kind": "mq_x",
                "xliff_element": element_name,
                "xliff_id": xliff_id,
                "attributes": attrs,
                "element_xml": _serialize(el),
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
        has_payload = len(el) > 0
        if has_payload:
            self.ph_with_payload += 1
        self._register(
            code,
            "placeholder",
            None,
            (protected or "ph")[:32],
            {
                "kind": "mq_ph",
                "xliff_element": "ph",
                "xliff_id": xliff_id,
                "attributes": attrs,
                # The whole element, so nested memoQ payload (``mq:rxt``) survives a rewrite.
                "element_xml": _serialize(el),
                "has_payload": has_payload,
            },
            protected=protected,
        )
        return code

    def _container_path(self) -> tuple[tuple[str, str], ...]:
        return tuple((code, element) for code, _id, element in self._containers)

    def _protect_text(self, text: str) -> str:
        if not text:
            return ""
        tagged, self._ph = protect_placeholders_in_text(text, self.registry, self._ph)
        return tagged

    # ── traversal ────────────────────────────────────────────────────────
    def extract(self, container: etree._Element) -> str:
        parts: list[str] = []
        self._walk(container, parts)
        unclosed = [element for _c, _i, element in self._containers] + [
            element for _c, _i, element, _p in self._delimiters
        ]
        if unclosed:
            isolated = [name for name in unclosed if name in _ISOLATED_CODES]
            raise CatDomainError(
                DiagnosticErrorCode.MQXLIFF_MALFORMED,
                (
                    f"MQXLIFF trans-unit '{self.unit_id}' has unbalanced inline codes "
                    f"(unclosed: {', '.join(f'<{name}>' for name in unclosed)})."
                    + (
                        " A standalone isolated code is only accepted as a matched it/et pair."
                        if isolated
                        else ""
                    )
                ),
                stage=ProcessingStage.INTERCHANGE_PARSE,
                http_status=400,
                recovery_hint=(
                    "Open the bilingual document in memoQ and re-export it so inline codes "
                    "are written as complete, matched pairs."
                ),
                diagnostics={
                    "unit": self.unit_id,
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
                continue  # comments / PIs are not translatable content
            ns = namespace_of(child.tag)
            name = localname(child.tag)
            if ns == "MQXliff":
                # memoQ payload belongs inside code elements (``<ph><mq:rxt/></ph>``), which
                # this walk never descends into. Anywhere else it cannot be represented as a
                # platform inline code, so it fails closed instead of being dropped.
                raise CatDomainError(
                    DiagnosticErrorCode.MQXLIFF_UNSUPPORTED_INLINE,
                    (
                        f"MQXLIFF trans-unit '{self.unit_id}' contains the memoQ element "
                        f"'<mq:{name}>' directly inside translatable content. memoQ payload is "
                        "preserved inside code elements (for example <ph>), but it has no "
                        "translatable-inline representation."
                    ),
                    stage=ProcessingStage.INTERCHANGE_PARSE,
                    http_status=400,
                    recovery_hint=(
                        "Re-export the bilingual document from memoQ, or remove the "
                        "vendor-specific inline payload from the segment."
                    ),
                    diagnostics={"unit": self.unit_id, "element": f"mq:{name}"},
                )
            require_xliff_ns(
                child, name, f"inline markup of trans-unit '{self.unit_id}'"
            )

            if name == "g":
                code = self._pair(child, element_name="g")
                self._containers.append((code, child.get("id"), name))
                parts.append(f"<{code}>")
                self._walk(child, parts)
                parts.append(f"</{code}>")
                self._containers.pop()
            elif name in DELIMITER_PAIR_OPEN_TO_CLOSE:
                code = self._delimiter_open(child, element_name=name)
                self._delimiters.append((code, child.get("id"), name, self._container_path()))
                parts.append(f"<{code}>")
            elif name in DELIMITER_PAIR_CLOSE_TO_OPEN:
                self._close_delimiter(child, name, parts)
            elif name == "ph":
                parts.append(f"<{self._placeholder(child)}/>")
            elif name == "x":
                parts.append(f"<{self._standalone(child, element_name='x')}/>")
            elif name == "mrk":
                mtype = str(child.get("mtype") or "").strip().lower()
                if mtype == "seg":
                    raise CatDomainError(
                        DiagnosticErrorCode.MQXLIFF_UNSUPPORTED_STRUCTURE,
                        (
                            f"MQXLIFF trans-unit '{self.unit_id}' contains an XLIFF "
                            '<mrk mtype="seg"> segmentation mark. memoQ writes one '
                            "trans-unit per segment and never segments inside a unit, so this "
                            "structure is not an MQXLIFF segment model."
                        ),
                        stage=ProcessingStage.INTERCHANGE_PARSE,
                        http_status=400,
                        recovery_hint=(
                            "Import the file with the SDLXLIFF or generic XLIFF filter it was "
                            "actually produced for, or re-export it from memoQ."
                        ),
                        diagnostics={
                            "unit": self.unit_id,
                            "reason": "nested_segment_mark",
                        },
                    )
                self.mrk_containers += 1
                code = self._pair(child, element_name="mrk")
                self._containers.append((code, child.get("id"), name))
                parts.append(f"<{code}>")
                self._walk(child, parts)
                parts.append(f"</{code}>")
                self._containers.pop()
            else:
                raise CatDomainError(
                    DiagnosticErrorCode.MQXLIFF_UNSUPPORTED_INLINE,
                    (
                        f"MQXLIFF trans-unit '{self.unit_id}' uses an unsupported inline "
                        f"element '<{name}>'. Supported: {SUPPORTED_INLINE}."
                    ),
                    stage=ProcessingStage.INTERCHANGE_PARSE,
                    http_status=400,
                    recovery_hint=(
                        "Convert vendor-specific inline markup to standard XLIFF 1.2 inline "
                        "elements, or re-export the bilingual document from memoQ."
                    ),
                    diagnostics={"unit": self.unit_id, "element": name},
                )
            if child.tail:
                parts.append(self._protect_text(child.tail))

    def _close_delimiter(
        self, child: etree._Element, name: str, parts: list[str]
    ) -> None:
        expected_open = DELIMITER_PAIR_CLOSE_TO_OPEN[name]
        if not self._delimiters:
            raise CatDomainError(
                DiagnosticErrorCode.MQXLIFF_MALFORMED,
                (
                    f"MQXLIFF trans-unit '{self.unit_id}' closes inline code '<{name}>' "
                    f"without a matching '<{expected_open}>' opener."
                ),
                stage=ProcessingStage.INTERCHANGE_PARSE,
                http_status=400,
                diagnostics={
                    "unit": self.unit_id,
                    "reason": "delimiter_close_without_opener",
                    "element": name,
                },
            )
        code, opened_id, opened_name, opened_path = self._delimiters[-1]
        if DELIMITER_PAIR_OPEN_TO_CLOSE.get(opened_name) != name:
            raise CatDomainError(
                DiagnosticErrorCode.MQXLIFF_MALFORMED,
                (
                    f"MQXLIFF trans-unit '{self.unit_id}' has a mismatched inline code pair: "
                    f"'<{opened_name}>' must be closed by "
                    f"'<{DELIMITER_PAIR_OPEN_TO_CLOSE.get(opened_name)}>' but was closed by "
                    f"'<{name}>'."
                ),
                stage=ProcessingStage.INTERCHANGE_PARSE,
                http_status=400,
                diagnostics={
                    "unit": self.unit_id,
                    "reason": "delimiter_pair_mismatch",
                    "opened_element": opened_name,
                    "closed_element": name,
                },
            )
        closing_path = self._container_path()
        if opened_path != closing_path:
            raise CatDomainError(
                DiagnosticErrorCode.MQXLIFF_MALFORMED,
                (
                    f"MQXLIFF trans-unit '{self.unit_id}' has a crossed inline code pair: "
                    f"'<{opened_name}>' was opened "
                    f"{'inside ' + opened_path[-1][1] if opened_path else 'outside any container'}"
                    f" but '<{name}>' closes it "
                    f"{'inside ' + closing_path[-1][1] if closing_path else 'outside any container'}"
                    "; the pair does not nest inside the container structure."
                ),
                stage=ProcessingStage.INTERCHANGE_PARSE,
                http_status=400,
                diagnostics={
                    "unit": self.unit_id,
                    "reason": "delimiter_pair_crosses_container",
                    "opened_element": opened_name,
                    "closed_element": name,
                },
            )
        ext_id = child.get("id")
        if (opened_id is None) != (ext_id is None):
            raise CatDomainError(
                DiagnosticErrorCode.MQXLIFF_MALFORMED,
                (
                    f"MQXLIFF trans-unit '{self.unit_id}' has an inline code pair "
                    f"'<{opened_name}>'/'<{name}>' with an id on only one half "
                    f"(opener id={opened_id!r}, closer id={ext_id!r}); the pair cannot be "
                    "verified."
                ),
                stage=ProcessingStage.INTERCHANGE_PARSE,
                http_status=400,
                diagnostics={
                    "unit": self.unit_id,
                    "reason": "delimiter_code_id_missing",
                },
            )
        if (
            ext_id is not None
            and opened_id is not None
            and str(ext_id) != str(opened_id)
        ):
            raise CatDomainError(
                DiagnosticErrorCode.MQXLIFF_MALFORMED,
                (
                    f"MQXLIFF trans-unit '{self.unit_id}' has an inline code id mismatch: "
                    f"'<{opened_name}>' opened id '{opened_id}' but '<{name}>' closed id "
                    f"'{ext_id}'."
                ),
                stage=ProcessingStage.INTERCHANGE_PARSE,
                http_status=400,
                diagnostics={
                    "unit": self.unit_id,
                    "reason": "delimiter_code_id_mismatch",
                    "opened_id": opened_id,
                    "closed_id": ext_id,
                },
            )
        self._delimiters.pop()
        self.registry[code].native_ref["close_element"] = name
        self.registry[code].native_ref["close_attributes"] = attribute_snapshot(child)
        self.registry[code].native_ref["close_element_xml"] = _serialize(child)
        parts.append(f"</{code}>")


def extract_inline(container: etree._Element, unit_id: str) -> tuple[str, MqInlineExtractor]:
    """Extract one ``<source>``/``<target>`` container into tagged text + registry."""
    extractor = MqInlineExtractor(unit_id=unit_id)
    return extractor.extract(container), extractor


def _code_identity(native: dict[str, Any]) -> tuple[str, str]:
    element = str(native.get("xliff_element") or "")
    xliff_id = native.get("xliff_id")
    return element, "" if xliff_id is None else str(xliff_id)


def _positional_remap(
    ast: list[Any],
    source_registry: dict[str, Any],
    target_registry: dict[str, Any],
) -> dict[str, str] | None:
    """Map target codes onto source codes by position when the inline shapes agree."""
    source_codes: list[tuple[str, str, int]] = []
    for code, spec in source_registry.items():
        native = getattr(spec, "native_ref", None) or {}
        if str(native.get("kind") or "") in {"placeholder", "literal_tag_like"}:
            continue
        source_codes.append(
            (code, str(native.get("xliff_element") or ""), int(native.get("depth") or 0))
        )

    target_codes: list[tuple[str, str, int]] = []

    def collect(nodes: list[Any], depth: int) -> None:
        for node in nodes:
            if isinstance(node, AstTextNode):
                continue
            spec = target_registry.get(getattr(node, "tag_code", ""))
            if spec is None:
                return
            native = getattr(spec, "native_ref", None) or {}
            kind = str(native.get("kind") or "")
            if kind in {"placeholder", "literal_tag_like"}:
                continue
            target_codes.append(
                (str(node.tag_code), str(native.get("xliff_element") or ""), depth)
            )
            if isinstance(node, AstPairNode):
                collect(node.children, depth + 1)

    collect(ast, 0)
    if len(source_codes) != len(target_codes):
        return None
    if [item[1:] for item in source_codes] != [item[1:] for item in target_codes]:
        return None
    return {target: source for (target, _e, _d), (source, _se, _sd) in zip(target_codes, source_codes)}


def remap_target_codes(
    tagged: str,
    *,
    source_registry: dict[str, Any],
    target_registry: dict[str, Any],
) -> str | None:
    """Re-express a shipped target's tagged text with the source segment's tag codes.

    memoQ pairs inline codes by XLIFF ``id`` (plus element kind), so a carried-over target
    must be re-expressed on the source registry before it can be edited and re-exported.

    A single memoQ trans-unit holds exactly one segment, so the lookup scope is the unit's
    source registry. Duplicate identities inside it (a broken file) are ambiguous: the
    function returns ``None`` instead of binding a code to the wrong target.
    """
    ast, issues = parse_tagged_text_to_ast(tagged)
    if ast is None or issues:
        return None

    by_identity: dict[tuple[str, str], str] = {}
    ambiguous: set[tuple[str, str]] = set()
    for code, spec in source_registry.items():
        native = getattr(spec, "native_ref", None) or {}
        if str(native.get("kind") or "") in {"placeholder", "literal_tag_like"}:
            continue
        identity = _code_identity(native)
        if identity in by_identity:
            ambiguous.add(identity)
            continue
        by_identity[identity] = code
    for identity in ambiguous:
        by_identity.pop(identity, None)

    mapping: dict[str, str] = {}

    def collect(nodes: list[Any]) -> bool:
        for node in nodes:
            if isinstance(node, AstTextNode):
                continue
            spec = target_registry.get(node.tag_code)
            if spec is None:
                return False
            native = getattr(spec, "native_ref", None) or {}
            if str(native.get("kind") or "") in {"placeholder", "literal_tag_like"}:
                continue  # text-level placeholder: no XML code to remap
            identity = _code_identity(native)
            if identity in ambiguous:
                return False
            source_code = by_identity.get(identity)
            if source_code is None:
                return False
            mapping[node.tag_code] = source_code
            if isinstance(node, AstPairNode) and not collect(node.children):
                return False
        return True

    if not collect(ast):
        # memoQ has been observed renumbering inline-code ids per container (for example a
        # history container restarting at 7 while its source uses 1..6). Ids alone are then
        # not enough to pair the codes. Fall back to a *positional* mapping, but only when the
        # target's inline shape (element kind + nesting depth, in document order) is exactly
        # the source's — otherwise the pairing would be a guess and import must fail closed.
        fallback = _positional_remap(ast, source_registry, target_registry)
        if fallback is None:
            return None
        mapping = fallback

    out: list[str] = []

    def render(nodes: list[Any]) -> None:
        for node in nodes:
            if isinstance(node, AstTextNode):
                out.append(node.text)
                continue
            code = mapping.get(node.tag_code, node.tag_code)
            if isinstance(node, AstStandaloneNode):
                out.append(f"<{code}/>")
            else:
                out.append(f"<{code}>")
                render(node.children)
                out.append(f"</{code}>")

    render(ast)
    return "".join(out)


def _element_from_xml(xml: str) -> etree._Element:
    """Rebuild a code element from its recorded serialization (attributes + payload)."""
    parser = etree.XMLParser(
        resolve_entities=False,
        no_network=True,
        load_dtd=False,
        remove_blank_text=False,
    )
    return etree.fromstring(xml.encode("utf-8"), parser)


def emit_segment_inline(
    container: etree._Element,
    tagged_text: str,
    tag_registry: dict[str, Any],
) -> list[str]:
    """Replace a ``<target>`` container's content with ``tagged_text`` rendered as MQXLIFF.

    Every code is re-emitted as the element the document actually contained (``bpt`` stays
    ``bpt``, memoQ ``<ph><mq:rxt/></ph>`` payload is restored verbatim). Returns the inline
    code ids written, for post-export verification.
    """
    written_ids: list[str] = []
    for child in list(container):
        container.remove(child)
    container.text = None

    ast, issues = parse_tagged_text_to_ast(tagged_text)
    if ast is None or issues:
        raise CatDomainError(
            DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
            "Invalid inline tag syntax while reconstructing an MQXLIFF target segment.",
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

    def _native(node: Any) -> tuple[dict[str, Any], dict[str, Any]]:
        spec = tag_registry.get(getattr(node, "tag_code", "")) or {}
        native = spec.get("native_ref") or {}
        return spec, native

    def _emit(
        parent: etree._Element, nodes: list[Any], last: etree._Element | None
    ) -> etree._Element | None:
        for node in nodes:
            if isinstance(node, AstTextNode):
                last = _append_text(parent, last, node.text)
                continue

            spec, native = _native(node)
            kind = str(native.get("kind") or "")

            if isinstance(node, AstStandaloneNode):
                if kind in {"placeholder", "literal_tag_like"}:
                    # Text-level placeholder protection: re-emit as plain text, never as an
                    # XML code the source document does not contain.
                    last = _append_text(
                        parent, last, str(spec.get("protected_text") or "")
                    )
                    continue
                element_xml = native.get("element_xml")
                if element_xml:
                    el = _element_from_xml(str(element_xml))
                    parent.append(el)
                else:
                    element_name = str(
                        native.get("xliff_element")
                        or ("ph" if node.kind == "placeholder" else "x")
                    )
                    el = etree.SubElement(parent, f"{{{XLIFF_NS}}}{element_name}")
                    for key, value in (native.get("attributes") or {}).items():
                        el.set(str(key), str(value))
                    if element_name == "ph":
                        el.text = str(spec.get("protected_text") or "")
                if native.get("xliff_id"):
                    written_ids.append(str(native["xliff_id"]))
                last = el
                continue

            element_name = str(native.get("xliff_element") or "g")
            if kind == "mq_delimiter":
                opener_xml = native.get("element_xml")
                closer_xml = native.get("close_element_xml")
                canonical_closer = DELIMITER_PAIR_OPEN_TO_CLOSE.get(element_name)
                recorded_closer = str(native.get("close_element") or canonical_closer)
                if canonical_closer is None or recorded_closer != canonical_closer:
                    raise CatDomainError(
                        DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
                        (
                            f"Refusing to export inline code '<{element_name} "
                            f"id={native.get('xliff_id')!r}>': its recorded closing element "
                            f"'{recorded_closer}' is not the documented counterpart."
                        ),
                        stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
                        http_status=422,
                        recovery_hint=(
                            "Re-import the bilingual document; memoQ inline code pairs must "
                            "be bpt/ept, bx/ex or it/et."
                        ),
                        diagnostics={
                            "element": element_name,
                            "recorded_close_element": recorded_closer,
                            "expected_close_element": canonical_closer,
                        },
                    )
                if not opener_xml or not closer_xml:
                    raise CatDomainError(
                        DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
                        (
                            f"Refusing to export inline code '<{element_name} "
                            f"id={native.get('xliff_id')!r}>': its original element payload "
                            "is missing from the import inventory."
                        ),
                        stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
                        http_status=422,
                        recovery_hint="Re-import the bilingual document and export again.",
                        diagnostics={"element": element_name},
                    )
                open_el = _element_from_xml(str(opener_xml))
                parent.append(open_el)
                if native.get("xliff_id"):
                    written_ids.append(str(native["xliff_id"]))
                last = _emit(parent, node.children, open_el)
                close_el = _element_from_xml(str(closer_xml))
                parent.append(close_el)
                last = close_el
                continue

            # Container pair (``g`` / non-seg ``mrk``).
            el = etree.SubElement(parent, f"{{{XLIFF_NS}}}{element_name}")
            for key, value in (native.get("attributes") or {}).items():
                el.set(str(key), str(value))
            if native.get("xliff_id"):
                written_ids.append(str(native["xliff_id"]))
            _emit(el, node.children, None)
            last = el
        return last

    _emit(container, ast, None)
    return written_ids


__all__ = [
    "DELIMITER_PAIR_CLOSE_TO_OPEN",
    "DELIMITER_PAIR_OPEN_TO_CLOSE",
    "SUPPORTED_INLINE",
    "MqInlineExtractor",
    "emit_segment_inline",
    "extract_inline",
    "remap_target_codes",
]
