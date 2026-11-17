"""TXLF inline-code extraction and re-emission.

Wordfast TXLF uses the **OASIS XLIFF 1.2 inline vocabulary** (verified in genuine exports):
``<g>`` container pairs, ``<bpt>``/``<ept>`` and ``<bx>``/``<ex>`` delimiter pairs, isolated
``<it>``/``<et>`` tags, ``<ph>`` placeholders and ``<x>`` standalone codes. There are no
vendor-specific placeholder tokens (unlike Phrase ``{1}`` marks or memoQ ``mq:`` payloads).

Mapping to the platform's tagged text:

===========================  ==========================================  =====================
XLIFF 1.2 element            platform code                               notes
===========================  ==========================================  =====================
``g`` / non-seg ``mrk``      ``<gN> … </gN>``                            container pair
``bpt``/``ept``              ``<gN> … </gN>``                            delimiter pair by ``id``
``bx``/``ex``                ``<gN> … </gN>``                            delimiter pair by ``id``
``it`` / ``et``              ``<xN/>``                                   isolated: no content
``ph``                       ``<phN/>``                                  payload preserved
``x``                        ``<xN/>``                                   standalone
===========================  ==========================================  =====================

``it``/``et`` are modelled as isolated codes rather than as a pair: XLIFF 1.2 defines them as
tags with no translatable content, so pairing them would invent a nesting the document does not
express. Each keeps its original element payload, so re-emission is exact.

Everything else fails closed (:data:`app.domain.diagnostics.DiagnosticErrorCode.TXLF_UNSUPPORTED_INLINE`
or ``TXLF_UNBALANCED_INLINE``): an unknown XLIFF-namespace inline element inside
``<source>``/``<target>``, a foreign-namespace element, a ``gs4tr:ws`` element inside segment
content (it belongs beside the target, not in it), nested ``mtype="seg"`` marks outside a
``<seg-source>``, unbalanced delimiter pairs and crossed pairs.
"""

from __future__ import annotations

from typing import Any

from lxml import etree

from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.domain.tags import TagSpec
from app.filters.base import protect_placeholders_in_text
from app.filters.txlf.dialect import (
    TXLF_NS,
    attribute_snapshot,
    localname,
    namespace_of,
)
from app.interchange.xliff import XLIFF_NS

# XLIFF 1.2 inline elements this filter understands.
CONTAINER_PAIRS = {"g", "mrk"}
DELIMITER_OPENERS = {"bpt": "ept", "bx": "ex"}
ISOLATED_TAGS = {"it", "et"}
STANDALONE_CODES = {"ph", "x"}

SUPPORTED_INLINE = "g, bpt/ept, bx/ex, it, et, ph, x, non-seg mrk"


def _serialize(el: etree._Element) -> str:
    return etree.tostring(el, encoding="unicode", with_tail=False)


def _serialize_shallow(el: etree._Element) -> str:
    """Serialize a container's start tag only: its children are re-emitted from the AST."""
    clone = etree.Element(el.tag, nsmap=el.nsmap)
    for key, value in el.attrib.items():
        clone.set(key, value)
    return etree.tostring(clone, encoding="unicode", with_tail=False)


def _element_from_xml(xml: str) -> etree._Element:
    parser = etree.XMLParser(
        resolve_entities=False,
        no_network=True,
        load_dtd=False,
        remove_blank_text=False,
    )
    return etree.fromstring(xml.encode("utf-8"), parser)


class TxlfInlineExtractor:
    """Walk an XLIFF 1.2 ``<source>``/``<target>`` container into platform tagged text."""

    def __init__(self, *, unit_id: str) -> None:
        self.unit_id = unit_id
        self.registry: dict[str, TagSpec] = {}
        self.inline_code_ids: list[str] = []
        # Open container pairs (g/mrk) — proper nesting is enforced.
        self._containers: list[str] = []
        # Open delimiter pairs: (code, element_name, id, closer_element).
        self._delimiters: list[tuple[str, str, str | None, str]] = []
        self._g = 0
        self._x = 0
        self._ph = 0

    # ── registry ─────────────────────────────────────────────────────────
    def _register(
        self,
        code: str,
        kind: str,
        pair: str | None,
        label: str,
        native: dict[str, Any],
        protected: str | None = None,
    ) -> None:
        native.setdefault("depth", len(self._containers) + len(self._delimiters))
        self.registry[code] = TagSpec(
            tag_code=code,
            kind=kind,
            pair_code=pair,
            display_label=label,
            native_ref=native,
            protected_text=protected,
        )

    def _fail(self, code: DiagnosticErrorCode, message: str, **diagnostics: Any) -> None:
        raise CatDomainError(
            code,
            message,
            stage=ProcessingStage.INTERCHANGE_PARSE,
            http_status=400,
            recovery_hint=(
                "Re-export the job as TXLF from Wordfast Pro. VeritasCAT never rewrites inline "
                "codes it cannot model exactly."
            ),
            diagnostics={"unit_id": self.unit_id, **diagnostics},
        )

    # ── codes ────────────────────────────────────────────────────────────
    def _pair(self, el: etree._Element, name: str) -> str:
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
            str(el.get("ctype") or name),
            {
                "kind": "mrk" if name == "mrk" else "g",
                "xliff_element": name,
                "xliff_id": xliff_id,
                "attributes": attrs,
                "element_xml": _serialize_shallow(el),
            },
        )
        return code

    def _delimiter_open(self, el: etree._Element, name: str) -> str:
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
            name,
            {
                "kind": "delimiter",
                "xliff_element": name,
                "xliff_id": xliff_id,
                "attributes": attrs,
                "element_xml": _serialize(el),
                "close_element": DELIMITER_OPENERS[name],
            },
        )
        match_id = attrs.get("id") or attrs.get("rid")
        self._delimiters.append((code, name, match_id, DELIMITER_OPENERS[name]))
        return code

    def _delimiter_close(self, el: etree._Element, name: str) -> str:
        attrs = attribute_snapshot(el)
        match_id = attrs.get("id") or attrs.get("rid")
        if not self._delimiters:
            self._fail(
                DiagnosticErrorCode.TXLF_UNBALANCED_INLINE,
                (
                    f"TXLF element <{name}> in unit '{self.unit_id}' closes a tag that was "
                    "never opened; the inline structure cannot be modelled safely."
                ),
                element=name,
                xliff_id=match_id,
                reason="unexpected_closer",
            )
        code, opener_name, opener_id, expected_closer = self._delimiters[-1]
        if expected_closer != name or (opener_id is not None and match_id is not None and opener_id != match_id):
            self._fail(
                DiagnosticErrorCode.TXLF_UNBALANCED_INLINE,
                (
                    f"TXLF element <{name}> in unit '{self.unit_id}' does not close the open "
                    f"<{opener_name} id={opener_id!r}> tag (crossed or mismatched inline "
                    "code pair)."
                ),
                element=name,
                opener=f"{opener_name}:{opener_id}",
                closer=f"{name}:{match_id}",
                reason="crossed_pair",
            )
        self._delimiters.pop()
        spec = self.registry[code]
        native = dict(spec.native_ref)
        native["close_element"] = name
        native["close_attributes"] = attrs
        native["close_element_xml"] = _serialize(el)
        if match_id:
            self.inline_code_ids.append(match_id)
        self.registry[code] = TagSpec(
            tag_code=spec.tag_code,
            kind=spec.kind,
            pair_code=spec.pair_code,
            display_label=spec.display_label,
            native_ref=native,
            protected_text=spec.protected_text,
        )
        return code

    def _standalone(self, el: etree._Element, name: str) -> str:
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
            name,
            {
                "kind": "isolated" if name in ISOLATED_TAGS else "x",
                "xliff_element": name,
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
        self._register(
            code,
            "placeholder",
            None,
            (protected or "ph")[:32],
            {
                "kind": "ph",
                "xliff_element": "ph",
                "xliff_id": xliff_id,
                "attributes": attrs,
                "element_xml": _serialize(el),
                "has_payload": len(el) > 0,
            },
            protected=protected,
        )
        return code

    # ── walk ─────────────────────────────────────────────────────────────
    def extract(self, container: etree._Element) -> str:
        """Return the container's content as platform tagged text.

        Delimiter pairs (``bpt``/``ept``, ``bx``/``ex``) are handled as a stream: the opener
        starts a pair and the closer ends it, with the content *between* them belonging to the
        pair. Their own text payload (the escaped original-format tag, e.g. ``&lt;b&gt;``) is
        code payload, not translatable text, so it stays inside the recorded element XML.
        """
        parts: list[str] = []

        def _text(value: str | None) -> None:
            if not value:
                return
            tagged, self._ph = protect_placeholders_in_text(value, self.registry, self._ph)
            parts.append(tagged)

        def _check(child: etree._Element, name: str, ns: str) -> None:
            if ns == TXLF_NS:
                self._fail(
                    DiagnosticErrorCode.TXLF_UNSUPPORTED_INLINE,
                    (
                        f"TXLF unit '{self.unit_id}' has a gs4tr element <{name}> inside "
                        "segment content; Wordfast writes <ws> beside the target, and "
                        "segment-internal vendor markup cannot be modelled without "
                        "fabricating semantics."
                    ),
                    element=f"{{{TXLF_NS}}}{name}",
                    reason="vendor_element_inside_segment",
                )
            if ns != XLIFF_NS:
                self._fail(
                    DiagnosticErrorCode.TXLF_UNSUPPORTED_INLINE,
                    (
                        f"TXLF unit '{self.unit_id}' has a foreign-namespace element "
                        f"<{name}> (namespace '{ns or '(none)'}') inside segment content."
                    ),
                    element=f"{{{ns or '(none)'}}}{name}",
                    reason="foreign_namespace_inside_segment",
                )

        def _walk(node: etree._Element) -> None:
            _text(node.text)
            for child in node:
                if not isinstance(child.tag, str):
                    continue
                ns = namespace_of(child.tag)
                name = localname(child.tag)
                _check(child, name, ns)
                if name == "mrk":
                    mtype = str(child.get("mtype") or "").strip().lower()
                    if mtype and mtype not in {"generic", "seg"}:
                        self._fail(
                            DiagnosticErrorCode.TXLF_UNSUPPORTED_INLINE,
                            (
                                f"TXLF unit '{self.unit_id}' uses <mrk mtype=\"{mtype}\"> in "
                                "segment content; XLIFF 1.2 assigns that mark a meaning "
                                "(protected, term, comment, ...) the platform cannot carry "
                                "through export, so it is refused instead of being flattened "
                                "into a formatting code."
                            ),
                            element=name,
                            mtype=mtype,
                            reason="unsupported_mrk_type",
                        )
                if name == "mrk" and str(child.get("mtype") or "") == "seg":
                    self._fail(
                        DiagnosticErrorCode.TXLF_UNSUPPORTED_STRUCTURE,
                        (
                            f"TXLF unit '{self.unit_id}' has a segmentation mark "
                            "(<mrk mtype=\"seg\">) inside ordinary segment content; TXLF "
                            "segmentation marks belong in <seg-source>."
                        ),
                        element=name,
                        reason="seg_mark_outside_seg_source",
                    )
                if name in CONTAINER_PAIRS:
                    code = self._pair(child, name)
                    parts.append(f"<{code}>")
                    self._containers.append(code)
                    _walk(child)
                    self._containers.pop()
                    parts.append(f"</{code}>")
                elif name in DELIMITER_OPENERS:
                    parts.append(f"<{self._delimiter_open(child, name)}>")
                elif name in {"ept", "ex"}:
                    parts.append(f"</{self._delimiter_close(child, name)}>")
                elif name == "ph":
                    parts.append(f"<{self._placeholder(child)}/>")
                elif name in {"x"}:
                    parts.append(f"<{self._standalone(child, name)}/>")
                elif name in ISOLATED_TAGS:
                    # XLIFF 1.2 isolated tags carry no translatable content; anything inside
                    # them would be lost on re-emission, so it is refused rather than dropped.
                    if len(child) > 0:
                        self._fail(
                            DiagnosticErrorCode.TXLF_UNSUPPORTED_INLINE,
                            (
                                f"TXLF unit '{self.unit_id}': isolated <{name}> tag carries "
                                "child elements; TXLF isolated tags are empty markers."
                            ),
                            element=name,
                            reason="isolated_tag_with_content",
                        )
                    parts.append(f"<{self._standalone(child, name)}/>")
                else:
                    self._fail(
                        DiagnosticErrorCode.TXLF_UNSUPPORTED_INLINE,
                        (
                            f"TXLF unit '{self.unit_id}' uses inline element <{name}>, which "
                            f"is outside the supported set ({SUPPORTED_INLINE})."
                        ),
                        element=name,
                        reason="unsupported_inline_element",
                    )
                _text(child.tail)

        _walk(container)
        if self._containers or self._delimiters:
            self._fail(
                DiagnosticErrorCode.TXLF_UNBALANCED_INLINE,
                (
                    f"TXLF unit '{self.unit_id}' ends with unclosed inline codes "
                    f"(containers={self._containers}, delimiters={[d[0] for d in self._delimiters]})."
                ),
                reason="unclosed_code",
            )
        return "".join(parts)


def extract_inline(container: etree._Element, unit_id: str) -> tuple[str, TxlfInlineExtractor]:
    extractor = TxlfInlineExtractor(unit_id=unit_id)
    return extractor.extract(container), extractor


def emit_inline(
    container: etree._Element,
    tagged_text: str,
    tag_registry: dict[str, Any],
) -> list[str]:
    """Replace a ``<target>`` container's content with ``tagged_text`` rendered as XLIFF 1.2.

    Every code is re-emitted as the exact element the document contained (its recorded XML,
    attributes and payload), so ``bpt``/``ept`` ids, ``ctype``/``cname`` metadata and gs4tr
    attributes survive verbatim. Container pairs (``g``/``mrk``) re-nest their children; delimiter
    pairs (``bpt``/``ept``, ``bx``/``ex``) are emitted as siblings with the translation between
    them, exactly as XLIFF 1.2 expresses them. Returns the inline code ids written.
    """
    from app.domain.tags import (
        AstPairNode,
        AstStandaloneNode,
        AstTextNode,
        parse_tagged_text_to_ast,
    )

    ast, issues = parse_tagged_text_to_ast(tagged_text)
    if ast is None or issues:
        raise CatDomainError(
            DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
            "Invalid inline tag syntax while reconstructing a TXLF target segment.",
            stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
            http_status=422,
            diagnostics={
                "tagged_text": tagged_text[:200],
                "issues": [issue.message for issue in issues[:5]],
            },
        )

    for child in list(container):
        container.remove(child)
    container.text = None

    written_ids: list[str] = []

    def _native(code: str) -> dict[str, Any]:
        spec = tag_registry.get(code) or {}
        native = spec.get("native_ref") if isinstance(spec, dict) else getattr(spec, "native_ref", None)
        return native or {}

    def _append_text(parent: etree._Element, last: etree._Element | None, text: str) -> etree._Element | None:
        if not text:
            return last
        if last is None:
            parent.text = (parent.text or "") + text
        else:
            last.tail = (last.tail or "") + text
        return last

    def _payload(native: dict[str, Any], *, what: str, tag_code: str) -> etree._Element:
        xml = native.get(what)
        if not xml:
            raise CatDomainError(
                DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
                (
                    f"Refusing to export TXLF inline code '{tag_code}': its original element "
                    f"payload ({what}) is missing from the import inventory."
                ),
                stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
                http_status=422,
                diagnostics={"tag_code": tag_code, "missing": what},
            )
        return _element_from_xml(str(xml))

    def _emit(parent: etree._Element, nodes: list[Any], last: etree._Element | None) -> etree._Element | None:
        for node in nodes:
            if isinstance(node, AstTextNode):
                last = _append_text(parent, last, node.text)
                continue
            native = _native(node.tag_code)
            if isinstance(node, AstStandaloneNode):
                el = _payload(native, what="element_xml", tag_code=node.tag_code)
                parent.append(el)
                if native.get("xliff_id"):
                    written_ids.append(str(native["xliff_id"]))
                last = el
                continue
            assert isinstance(node, AstPairNode)
            opener = _payload(native, what="element_xml", tag_code=node.tag_code)
            if str(native.get("kind") or "") == "delimiter":
                parent.append(opener)
                inner_last = _emit(parent, node.children, opener)
                closer = _payload(native, what="close_element_xml", tag_code=node.tag_code)
                if inner_last is None:
                    parent.append(closer)
                else:
                    inner_last.addnext(closer)
                if native.get("xliff_id"):
                    written_ids.append(str(native["xliff_id"]))
                last = closer
            else:
                parent.append(opener)
                _emit(opener, node.children, None)
                if native.get("xliff_id"):
                    written_ids.append(str(native["xliff_id"]))
                last = opener
        return last

    _emit(container, ast, None)
    return written_ids
