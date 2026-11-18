"""OASIS XLIFF 2.0 inline content: validation, extraction and reconstruction.

XLIFF 2.0 replaced the 1.2 inline vocabulary (``g``/``bpt``/``ept``/``bx``/``ex``/``it``/
``et``/``x``/``ph``) with a smaller, stricter one:

===========  =========================================================  =================
Element      Semantics                                                  CAT representation
===========  =========================================================  =================
``cp``       a Unicode code point (``hex``), always empty              standalone ``phN``
``ph``       placeholder for non-translatable markup                    ``phN`` (protected)
``pc``       *paired* code whose content sits between the tags          pair ``gN``…``</gN>``
``sc``/``ec`` *start/end marker* pair (``ec/@startRef`` → ``sc/@id``)   pair ``gN``…``</gN>``
``mrk``      annotation span, optional ``translate="no"``               ``gN`` or protected ``phN``
``sm``/``em`` annotation start/end markers (``em/@startRef`` → ``sm``) pair ``gN``…``</gN>``
===========  =========================================================  =================

Everything here is fail-closed. A missing/duplicated id, a dangling ``startRef``, a
``dataRef`` that names no ``<data>``, an unpaired or crossing marker, a ``<ph>`` that is
empty without ``dataRef``, or markup in a vendor namespace inside translatable text raises a
typed :class:`CatDomainError` — inline content is never silently dropped, flattened or
"repaired".
"""

from __future__ import annotations

import copy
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
from app.filters.xliff2.dialect import (
    INLINE_ELEMENTS,
    XLIFF2_NS,
    attribute_snapshot,
    is_core_namespace,
    localname,
    namespace_of,
    qname,
    register_identifier,
    require_identifier,
    validate_hex,
)

# Kinds recorded in `TagSpec.native_ref["kind"]`; the exporter dispatches on them.
KIND_CP = "xliff2_cp"
KIND_PH = "xliff2_ph"
KIND_PC = "xliff2_pc"
KIND_SC_EC = "xliff2_sc_ec"
KIND_MRK = "xliff2_mrk"
KIND_SM_EM = "xliff2_sm_em"
KIND_PROTECTED_MRK = "xliff2_protected_mrk"
KIND_LITERAL = "literal_tag_like"

_PAIR_ELEMENT_BY_KIND = {
    KIND_PC: ("pc", "pc"),
    KIND_MRK: ("mrk", "mrk"),
    KIND_SC_EC: ("sc", "ec"),
    KIND_SM_EM: ("sm", "em"),
}


def _error(
    code: DiagnosticErrorCode,
    message: str,
    *,
    recovery_hint: str = "",
    diagnostics: dict[str, Any] | None = None,
    http_status: int = 400,
) -> CatDomainError:
    return CatDomainError(
        code,
        message,
        stage=ProcessingStage.INTERCHANGE_PARSE,
        http_status=http_status,
        recovery_hint=recovery_hint,
        diagnostics=diagnostics or {},
    )


class _OpenMarker:
    """An inline code that stays open while its content is walked."""

    __slots__ = ("attributes", "code", "element", "xliff2_id")

    def __init__(
        self, *, element: str, code: str, xliff2_id: str, attributes: dict[str, str]
    ) -> None:
        self.element = element
        self.code = code
        self.xliff2_id = xliff2_id
        self.attributes = attributes


class InlineExtractor:
    """Unit-scoped inline reader shared by every ``<segment>`` of one ``<unit>``.

    Tag codes (``g1``/``ph2``…) stay unique across the unit so the node's single
    ``tag_registry`` (persisted in ``locator_json``) can serve all of its segments. Source
    extraction assigns codes and validates the document; target extraction only *reuses*
    those source codes, which is exactly the id-reuse rule the specification imposes on
    ``<target>`` inline elements.
    """

    def __init__(self, *, unit_id: str, context: str) -> None:
        self.unit_id = unit_id
        self.context = context
        self.registry: dict[str, TagSpec] = {}
        self.placeholder_text: dict[str, str] = {}
        # (element family, xliff2 id) → platform code, filled while reading <source>.
        self.source_codes: dict[tuple[str, str], str] = {}
        self.cp_codes_by_hex: dict[str, list[str]] = {}
        self._cp_cursor: dict[str, int] = {}
        self._g_count = 0
        self._ph_count = 0
        self.seen_ids: dict[str, str] = {}
        self.data_refs: list[
            tuple[str, str]
        ] = []  # (attribute, value) for dataRef checks
        self.protected_spans = 0
        self.sub_flow_codes = 0
        self.inline_code_count = 0

    @classmethod
    def from_serialized_registry(
        cls, *, unit_id: str, context: str, registry: dict[str, Any]
    ) -> InlineExtractor:
        """Rebuild the source-code map from a persisted ``locator_json['tag_registry']``.

        Export needs this to *read* existing targets and to verify freshly written ones with
        the same code assignment the import used.
        """
        extractor = cls(unit_id=unit_id, context=context)
        for code, spec in (registry or {}).items():
            extractor.registry[code] = TagSpec(
                tag_code=str(spec.get("tag_code") or code),
                kind=str(spec.get("kind") or ""),
                pair_code=spec.get("pair_code"),
                display_label=str(spec.get("display_label") or ""),
                native_ref=dict(spec.get("native_ref") or {}),
                protected_text=spec.get("protected_text"),
            )
            native_ref = spec.get("native_ref") or {}
            kind = str(native_ref.get("kind") or "")
            element = str(native_ref.get("element") or "")
            identifier = str(native_ref.get("xliff2_id") or "")
            if kind == KIND_CP:
                extractor.cp_codes_by_hex.setdefault(
                    str(native_ref.get("hex") or ""), []
                ).append(code)
            elif (
                kind
                in (
                    KIND_PH,
                    KIND_PC,
                    KIND_MRK,
                    KIND_PROTECTED_MRK,
                    KIND_SC_EC,
                    KIND_SM_EM,
                )
                and identifier
            ):
                extractor.source_codes[(element, identifier)] = code
            protected = spec.get("protected_text")
            if protected is not None and kind in (KIND_PH, KIND_CP, KIND_PROTECTED_MRK):
                extractor.placeholder_text[code] = str(protected)
        return extractor

    # ── public API ───────────────────────────────────────────────────────────
    def extract_source(self, container: etree._Element) -> str:
        """Read a ``<source>`` (or ``<ignorable>``) into platform-tagged text."""
        return self._walk(container, mode="source")

    def extract_target(self, container: etree._Element) -> tuple[str, dict[str, str]]:
        """Read a ``<target>`` re-using the source codes; also return placeholder text."""
        self._target_placeholder_text = {}
        self._target_seen: set[str] = set()
        tagged = self._walk(container, mode="target")
        return tagged, dict(self._target_placeholder_text)

    # ── internals ────────────────────────────────────────────────────────────
    def _protect(self, text: str) -> str:
        if not text:
            return ""
        tagged, self._ph_count = protect_placeholders_in_text(
            text, self.registry, self._ph_count
        )
        return tagged

    def _next_g(self) -> str:
        self._g_count += 1
        return f"g{self._g_count}"

    def _next_ph(self) -> str:
        self._ph_count += 1
        return f"ph{self._ph_count}"

    def _register_spec(self, code: str, spec: TagSpec) -> None:
        self.registry[code] = spec
        self.inline_code_count += 1

    def _walk(self, parent: etree._Element, *, mode: str) -> str:
        parts: list[str] = []
        stack: list[_OpenMarker] = []
        if parent.text:
            parts.append(self._protect(parent.text))
        for child in parent:
            name = localname(child.tag)
            ns = namespace_of(child.tag)
            if not is_core_namespace(ns):
                raise _error(
                    DiagnosticErrorCode.XLIFF2_UNSUPPORTED_INLINE,
                    (
                        f"XLIFF 2.0 unit '{self.unit_id}' uses inline element "
                        f"'{{{ns or '(none)'}}}{name}' outside the core XLIFF 2.0 namespace "
                        f"'{XLIFF2_NS}' in {self.context}. Vendor/module inline markup inside "
                        "translatable text cannot be preserved without dropping content."
                    ),
                    recovery_hint=(
                        "Re-export without vendor-specific inline markup, or move the extension "
                        "content out of <source>/<target>."
                    ),
                    diagnostics={
                        "unit_id": self.unit_id,
                        "element": name,
                        "namespace": ns or "(none)",
                    },
                )
            if name == "cp":
                parts.append(self._handle_cp(child, mode=mode))
            elif name == "ph":
                parts.append(self._handle_ph(child, mode=mode))
            elif name in ("pc", "mrk"):
                parts.append(self._handle_paired(child, name, stack, mode=mode))
            elif name in ("sc", "sm"):
                parts.append(self._handle_marker_start(child, name, stack, mode=mode))
            elif name in ("ec", "em"):
                parts.append(self._handle_marker_end(child, name, stack, mode=mode))
            else:
                raise _error(
                    DiagnosticErrorCode.XLIFF2_UNSUPPORTED_INLINE,
                    (
                        f"XLIFF 2.0 unit '{self.unit_id}' uses unsupported inline element "
                        f"'{name}' in {self.context}. Supported inline elements: "
                        f"{', '.join(INLINE_ELEMENTS)}."
                    ),
                    recovery_hint=(
                        "XLIFF 2.0 replaced the 1.2 inline vocabulary; bpt/ept, bx/ex, it/et, "
                        "x and g are not valid XLIFF 2.0 inline codes."
                    ),
                    diagnostics={"unit_id": self.unit_id, "element": name},
                )
            if child.tail:
                parts.append(self._protect(child.tail))
        if stack:
            raise _error(
                DiagnosticErrorCode.XLIFF2_INLINE_MALFORMED,
                (
                    f"XLIFF 2.0 unit '{self.unit_id}' has unbalanced inline codes in "
                    f"{self.context}: unclosed {[m.element + ':' + m.xliff2_id for m in stack]}."
                ),
                diagnostics={
                    "unit_id": self.unit_id,
                    "reason": "unclosed_inline_codes",
                    "unclosed": [f"{m.element}:{m.xliff2_id}" for m in stack],
                },
            )
        return "".join(parts)

    # ── individual inline elements ───────────────────────────────────────────
    def _require_empty(self, el: etree._Element, name: str) -> None:
        if len(el) or (el.text or "") != "":
            raise _error(
                DiagnosticErrorCode.XLIFF2_INLINE_MALFORMED,
                (
                    f"XLIFF 2.0 <{name}> in unit '{self.unit_id}' ({self.context}) must be "
                    "empty but carries content."
                ),
                diagnostics={"unit_id": self.unit_id, "element": name},
            )

    def _handle_cp(self, el: etree._Element, *, mode: str) -> str:
        hex_value = str(el.get("hex") or "").strip()
        if not hex_value:
            raise _error(
                DiagnosticErrorCode.XLIFF2_INLINE_MALFORMED,
                (
                    f"XLIFF 2.0 <cp> in unit '{self.unit_id}' ({self.context}) has no hex "
                    "attribute; it is required."
                ),
                diagnostics={"unit_id": self.unit_id, "element": "cp"},
            )
        validate_hex(hex_value, f"unit '{self.unit_id}' ({self.context})")
        self._require_empty(el, "cp")
        if mode == "target":
            code = self._reuse_cp_code(hex_value)
            self._record_target_placeholder(code, chr(int(hex_value, 16)))
            return f"<{code}/>"
        code = self._next_ph()
        self._register_spec(
            code,
            TagSpec(
                tag_code=code,
                kind="placeholder",
                pair_code=None,
                display_label=hex_value,
                native_ref={"kind": KIND_CP, "element": "cp", "hex": hex_value},
                protected_text=chr(int(hex_value, 16)),
            ),
        )
        self.placeholder_text[code] = chr(int(hex_value, 16))
        self.cp_codes_by_hex.setdefault(hex_value, []).append(code)
        return f"<{code}/>"

    def _reuse_cp_code(self, hex_value: str) -> str:
        candidates = self.cp_codes_by_hex.get(hex_value) or []
        cursor = self._cp_cursor.get(hex_value, 0)
        if cursor >= len(candidates):
            raise _error(
                DiagnosticErrorCode.XLIFF2_INVALID_REFERENCE,
                (
                    f"XLIFF 2.0 <target> in unit '{self.unit_id}' ({self.context}) references "
                    f'<cp hex="{hex_value}"/> that its <source> does not declare.'
                ),
                diagnostics={
                    "unit_id": self.unit_id,
                    "element": "cp",
                    "hex": hex_value,
                    "reason": "target_code_not_in_source",
                },
            )
        self._cp_cursor[hex_value] = cursor + 1
        return candidates[cursor]

    def _handle_ph(self, el: etree._Element, *, mode: str) -> str:
        """``<ph>`` is *always empty* in XLIFF 2.0 (original data lives in ``dataRef``)."""
        ph_id = require_identifier(el, f"unit '{self.unit_id}' ({self.context})")
        if len(el) or (el.text or "") != "":
            raise _error(
                DiagnosticErrorCode.XLIFF2_INLINE_MALFORMED,
                (
                    f"XLIFF 2.0 <ph id=\"{ph_id}\"> in unit '{self.unit_id}' "
                    f"({self.context}) carries content. In XLIFF 2.0 <ph> is always empty; the "
                    "original data belongs in <originalData> referenced by dataRef."
                ),
                diagnostics={
                    "unit_id": self.unit_id,
                    "element": "ph",
                    "id": ph_id,
                    "reason": "placeholder_not_empty",
                },
            )
        data_ref = str(el.get("dataRef") or "").strip()
        if str(el.get("subFlows") or "").strip():
            self.sub_flow_codes += 1
        if mode == "source":
            register_identifier(
                self.seen_ids,
                ph_id,
                context=self.context,
                scope=f"unit '{self.unit_id}'",
                element="ph",
            )
            if data_ref:
                self.data_refs.append(("dataRef", data_ref))
        if mode == "target":
            code = self._lookup_source_code("ph", ph_id)
            self._record_target_placeholder(code, "")
            return f"<{code}/>"
        code = self._next_ph()
        display = str(el.get("disp") or el.get("equiv") or el.get("type") or "").strip()
        self._register_spec(
            code,
            TagSpec(
                tag_code=code,
                kind="placeholder",
                pair_code=None,
                display_label=(display or f"ph:{ph_id}")[:32],
                native_ref={
                    "kind": KIND_PH,
                    "element": "ph",
                    "xliff2_id": ph_id,
                    "attributes": attribute_snapshot(el),
                },
                protected_text="",
            ),
        )
        self.placeholder_text[code] = ""
        self.source_codes[("ph", ph_id)] = code
        return f"<{code}/>"

    def _handle_paired(
        self,
        el: etree._Element,
        name: str,
        stack: list[_OpenMarker],
        *,
        mode: str,
    ) -> str:
        element_id = require_identifier(el, f"unit '{self.unit_id}' ({self.context})")
        if mode == "source":
            register_identifier(
                self.seen_ids,
                element_id,
                context=self.context,
                scope=f"unit '{self.unit_id}'",
                element=name,
            )
            if str(el.get("dataRefStart") or "").strip():
                self.data_refs.append(
                    ("dataRefStart", str(el.get("dataRefStart")).strip())
                )
            if str(el.get("dataRefEnd") or "").strip():
                self.data_refs.append(("dataRefEnd", str(el.get("dataRefEnd")).strip()))
            if str(el.get("dataRef") or "").strip():
                self.data_refs.append(("dataRef", str(el.get("dataRef")).strip()))
        translate_flag = str(el.get("translate") or "").strip().lower()
        if name == "mrk" and translate_flag == "no":
            return self._handle_protected_mrk(el, element_id, mode=mode)

        if mode == "target":
            code = self._lookup_source_code(name, element_id)
            spec_kind = str(self.registry[code].native_ref.get("kind", ""))
            expected_kind = KIND_PC if name == "pc" else KIND_MRK
            if spec_kind != expected_kind:
                self._raise_family_mismatch(name, element_id, spec_kind)
        else:
            code = self._next_g()
            kind = KIND_PC if name == "pc" else KIND_MRK
            self._register_spec(
                code,
                TagSpec(
                    tag_code=code,
                    kind="open",
                    pair_code=code,
                    display_label=name,
                    native_ref={
                        "kind": kind,
                        "element": name,
                        "xliff2_id": element_id,
                        "attributes": attribute_snapshot(el),
                    },
                    protected_text=None,
                ),
            )
            self.source_codes[(name, element_id)] = code
        stack.append(
            _OpenMarker(
                element=name,
                code=code,
                xliff2_id=element_id,
                attributes=attribute_snapshot(el),
            )
        )
        inner = self._walk(el, mode=mode)
        stack.pop()
        return f"<{code}>{inner}</{code}>"

    def _handle_protected_mrk(
        self, el: etree._Element, element_id: str, *, mode: str
    ) -> str:
        """``<mrk translate="no">`` is protected content: it never enters the text."""
        self._validate_protected_inner_ids(el, element_id)
        text = "".join(el.itertext())
        if mode == "target":
            code = self._lookup_source_code("mrk", element_id)
            spec_kind = str(self.registry[code].native_ref.get("kind", ""))
            if spec_kind != KIND_PROTECTED_MRK:
                self._raise_family_mismatch("mrk", element_id, spec_kind)
            self._record_target_placeholder(code, text)
            return f"<{code}/>"
        code = self._next_ph()
        self.protected_spans += 1
        self._register_spec(
            code,
            TagSpec(
                tag_code=code,
                kind="placeholder",
                pair_code=None,
                display_label="mrk(translate=no)",
                native_ref={
                    "kind": KIND_PROTECTED_MRK,
                    "element": "mrk",
                    "xliff2_id": element_id,
                    "attributes": attribute_snapshot(el),
                },
                protected_text=text,
            ),
        )
        self.placeholder_text[code] = text
        self.source_codes[("mrk", element_id)] = code
        return f"<{code}/>"

    def _validate_protected_inner_ids(
        self, el: etree._Element, element_id: str
    ) -> None:
        """Protected spans are copied verbatim, but their ids still occupy the unit scope."""
        for inner in el.iter():
            if inner is el:
                continue
            if not isinstance(inner.tag, str):
                continue
            ns = namespace_of(inner.tag)
            name = localname(inner.tag)
            if not is_core_namespace(ns):
                raise _error(
                    DiagnosticErrorCode.XLIFF2_UNSUPPORTED_INLINE,
                    (
                        f'XLIFF 2.0 protected <mrk id="{element_id}"> in unit '
                        f"'{self.unit_id}' ({self.context}) contains markup from namespace "
                        f"'{ns or '(none)'}'."
                    ),
                    diagnostics={
                        "unit_id": self.unit_id,
                        "element": name,
                        "namespace": ns or "(none)",
                    },
                )
            if name not in INLINE_ELEMENTS:
                raise _error(
                    DiagnosticErrorCode.XLIFF2_UNSUPPORTED_INLINE,
                    (
                        f'XLIFF 2.0 protected <mrk id="{element_id}"> in unit '
                        f"'{self.unit_id}' contains unsupported inline element '{name}'."
                    ),
                    diagnostics={"unit_id": self.unit_id, "element": name},
                )
            raw_id = inner.get("id")
            if raw_id is not None and str(raw_id).strip():
                register_identifier(
                    self.seen_ids,
                    str(raw_id).strip(),
                    context=self.context,
                    scope=f"unit '{self.unit_id}'",
                    element=name,
                )

    def _handle_marker_start(
        self,
        el: etree._Element,
        name: str,
        stack: list[_OpenMarker],
        *,
        mode: str,
    ) -> str:
        self._require_empty(el, name)
        element_id = require_identifier(el, f"unit '{self.unit_id}' ({self.context})")
        kind = KIND_SC_EC if name == "sc" else KIND_SM_EM
        if mode == "target":
            code = self._lookup_source_code(name, element_id)
            spec_kind = str(self.registry[code].native_ref.get("kind", ""))
            if spec_kind != kind:
                self._raise_family_mismatch(name, element_id, spec_kind)
        else:
            register_identifier(
                self.seen_ids,
                element_id,
                context=self.context,
                scope=f"unit '{self.unit_id}'",
                element=name,
            )
            if str(el.get("dataRef") or "").strip():
                self.data_refs.append(("dataRef", str(el.get("dataRef")).strip()))
            code = self._next_g()
            self._register_spec(
                code,
                TagSpec(
                    tag_code=code,
                    kind="open",
                    pair_code=code,
                    display_label=name,
                    native_ref={
                        "kind": kind,
                        "element": name,
                        "xliff2_id": element_id,
                        "attributes": attribute_snapshot(el),
                    },
                    protected_text=None,
                ),
            )
            self.source_codes[(name, element_id)] = code
        stack.append(
            _OpenMarker(element=name, code=code, xliff2_id=element_id, attributes={})
        )
        return f"<{code}>"

    def _handle_marker_end(
        self,
        el: etree._Element,
        name: str,
        stack: list[_OpenMarker],
        *,
        mode: str,
    ) -> str:
        self._require_empty(el, name)
        start_ref = str(el.get("startRef") or "").strip()
        if not start_ref:
            raise _error(
                DiagnosticErrorCode.XLIFF2_INVALID_REFERENCE,
                (
                    f"XLIFF 2.0 <{name}> in unit '{self.unit_id}' ({self.context}) has no "
                    "startRef attribute; it must reference the id of its start marker."
                ),
                diagnostics={
                    "unit_id": self.unit_id,
                    "element": name,
                    "reason": "missing_start_ref",
                },
            )
        expected_element = "sc" if name == "ec" else "sm"
        if (
            not stack
            or stack[-1].element != expected_element
            or stack[-1].xliff2_id != start_ref
        ):
            crossing = any(
                marker.element == expected_element and marker.xliff2_id == start_ref
                for marker in stack
            )
            if crossing:
                raise _error(
                    DiagnosticErrorCode.XLIFF2_INLINE_MALFORMED,
                    (
                        f"XLIFF 2.0 unit '{self.unit_id}' ({self.context}) has crossing inline "
                        f'codes: <{name} startRef="{start_ref}"> closes before the codes it '
                        "encloses are closed."
                    ),
                    recovery_hint=(
                        "Crossing (partially overlapping) inline codes are not supported; "
                        "re-export the file with properly nested codes."
                    ),
                    diagnostics={
                        "unit_id": self.unit_id,
                        "element": name,
                        "start_ref": start_ref,
                        "reason": "inline_codes_cross",
                        "open_codes": [f"{m.element}:{m.xliff2_id}" for m in stack],
                    },
                )
            raise _error(
                DiagnosticErrorCode.XLIFF2_INVALID_REFERENCE,
                (
                    f"XLIFF 2.0 <{name} startRef=\"{start_ref}\"> in unit '{self.unit_id}' "
                    f"({self.context}) does not reference an open <{expected_element}> in the "
                    "same container."
                ),
                diagnostics={
                    "unit_id": self.unit_id,
                    "element": name,
                    "start_ref": start_ref,
                    "reason": "dangling_end_marker",
                    "open_codes": [f"{m.element}:{m.xliff2_id}" for m in stack],
                },
            )
        marker = stack.pop()
        end_id = str(el.get("id") or "").strip()
        if mode == "source":
            if end_id:
                register_identifier(
                    self.seen_ids,
                    end_id,
                    context=self.context,
                    scope=f"unit '{self.unit_id}'",
                    element=name,
                )
            spec = self.registry[marker.code]
            native_ref = dict(spec.native_ref)
            native_ref["end_element"] = name
            native_ref["end_id"] = end_id
            native_ref["end_attributes"] = attribute_snapshot(el)
            self.registry[marker.code] = TagSpec(
                tag_code=spec.tag_code,
                kind=spec.kind,
                pair_code=spec.pair_code,
                display_label=spec.display_label,
                native_ref=native_ref,
                protected_text=spec.protected_text,
            )
            self.inline_code_count += 1
        else:
            native_ref = self.registry[marker.code].native_ref
            source_end_id = str(native_ref.get("end_id") or "")
            if end_id and source_end_id and end_id != source_end_id:
                raise _error(
                    DiagnosticErrorCode.XLIFF2_INVALID_REFERENCE,
                    (
                        f"XLIFF 2.0 <{name}> in unit '{self.unit_id}' ({self.context}) declares "
                        f"id '{end_id}' but its source counterpart is '{source_end_id}'."
                    ),
                    diagnostics={
                        "unit_id": self.unit_id,
                        "element": name,
                        "reason": "end_marker_id_mismatch",
                    },
                )
        return f"</{marker.code}>"

    def _lookup_source_code(self, family: str, element_id: str) -> str:
        code = self.source_codes.get((family, element_id))
        if code is not None:
            return code
        raise _error(
            DiagnosticErrorCode.XLIFF2_INVALID_REFERENCE,
            (
                f"XLIFF 2.0 <target> in unit '{self.unit_id}' ({self.context}) uses inline code "
                f"id '{element_id}' (<{family}>) that its <source> does not declare; target "
                "inline codes must reuse the source ids."
            ),
            recovery_hint=(
                "Re-export the file from the originating CAT tool so targets mirror the source "
                "inline codes."
            ),
            diagnostics={
                "unit_id": self.unit_id,
                "element": family,
                "id": element_id,
                "reason": "target_code_not_in_source",
            },
        )

    def _record_target_placeholder(self, code: str, text: str) -> None:
        self._target_placeholder_text[code] = text
        self._target_seen.add(code)

    def _raise_family_mismatch(
        self, name: str, element_id: str, spec_kind: str
    ) -> None:
        raise _error(
            DiagnosticErrorCode.XLIFF2_INVALID_REFERENCE,
            (
                f"XLIFF 2.0 <target> in unit '{self.unit_id}' ({self.context}) reuses inline id "
                f"'{element_id}' for <{name}> but the source declares a different code kind "
                f"('{spec_kind}'). Target inline elements must mirror their source counterpart."
            ),
            diagnostics={
                "unit_id": self.unit_id,
                "element": name,
                "id": element_id,
                "source_kind": spec_kind,
                "reason": "target_code_family_mismatch",
            },
        )


# ── reconstruction ───────────────────────────────────────────────────────────


def _apply_attributes(el: etree._Element, attributes: dict[str, Any] | None) -> None:
    for key, value in (attributes or {}).items():
        el.set(str(key), str(value))


def _text_append(
    parent: etree._Element, last_child: etree._Element | None, text: str
) -> None:
    if not text:
        return
    if last_child is None:
        parent.text = (parent.text or "") + text
    else:
        last_child.tail = (last_child.tail or "") + text


def write_inline(
    container: etree._Element,
    tagged_text: str,
    registry: dict[str, Any],
    *,
    unit_id: str,
    source_lookup: dict[tuple[str, str], etree._Element],
) -> None:
    """Rebuild XLIFF 2.0 inline content from platform-tagged text.

    ``source_lookup`` maps ``(element, id_or_hex)`` to the *source* element of the unit; the
    exporter clones those elements verbatim for placeholders (``ph``, ``cp`` and
    ``mrk translate="no"``) so protected content and its attributes survive byte-for-byte.
    Paired codes are rebuilt from the attribute snapshots stored in ``TagSpec.native_ref``.
    """
    ast, issues = parse_tagged_text_to_ast(tagged_text)
    if ast is None or issues:
        raise CatDomainError(
            DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
            (
                f"Invalid inline tag syntax while reconstructing XLIFF 2.0 segment of unit "
                f"'{unit_id}'."
            ),
            stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
            diagnostics={"unit_id": unit_id, "issues": len(issues)},
        )

    def _clone(key: tuple[str, str], code: str) -> etree._Element:
        original = source_lookup.get(key)
        if original is None:
            raise CatDomainError(
                DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
                (
                    f"Cannot rebuild XLIFF 2.0 inline code '{code}' of unit '{unit_id}': its "
                    "source counterpart is missing."
                ),
                stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
                diagnostics={"unit_id": unit_id, "tag_code": code, "lookup": list(key)},
            )
        clone = copy.deepcopy(original)
        clone.tail = None  # the tail belongs to the text stream, not to the code
        return clone

    def _emit(parent: etree._Element, nodes: list[Any]) -> None:
        last_child: etree._Element | None = None
        for node in nodes:
            if isinstance(node, AstTextNode):
                _text_append(parent, last_child, node.text)
                continue
            spec = registry.get(node.tag_code)
            if spec is None:
                raise CatDomainError(
                    DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
                    (
                        f"XLIFF 2.0 unit '{unit_id}' target uses tag '{node.tag_code}' that is "
                        "not registered for the unit."
                    ),
                    stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
                    diagnostics={"unit_id": unit_id, "tag_code": node.tag_code},
                )
            native_ref = spec.get("native_ref") or {}
            kind = str(native_ref.get("kind") or "")
            if isinstance(node, AstStandaloneNode):
                if kind in (KIND_PH, KIND_CP, KIND_PROTECTED_MRK):
                    element = str(native_ref.get("element") or "")
                    identifier = str(
                        native_ref.get("xliff2_id") or native_ref.get("hex") or ""
                    )
                    el = _clone((element, identifier), node.tag_code)
                    parent.append(el)
                    last_child = el
                    continue
                if kind == KIND_LITERAL:
                    _text_append(
                        parent, last_child, str(spec.get("protected_text") or "")
                    )
                    continue
                raise CatDomainError(
                    DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
                    (
                        f"XLIFF 2.0 unit '{unit_id}' target uses standalone placeholder "
                        f"'{node.tag_code}' whose native kind '{kind or '(unknown)'}' cannot be "
                        "reconstructed."
                    ),
                    stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
                    diagnostics={
                        "unit_id": unit_id,
                        "tag_code": node.tag_code,
                        "kind": kind,
                    },
                )
            if not isinstance(node, AstPairNode):  # pragma: no cover — exhaustive union
                raise CatDomainError(
                    DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
                    f"Unsupported inline node in unit '{unit_id}'.",
                    stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
                    diagnostics={"unit_id": unit_id},
                )
            pair = _PAIR_ELEMENT_BY_KIND.get(kind)
            if pair is None:
                raise CatDomainError(
                    DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
                    (
                        f"XLIFF 2.0 unit '{unit_id}' target uses paired code "
                        f"'{node.tag_code}' whose native kind '{kind or '(unknown)'}' cannot be "
                        "reconstructed."
                    ),
                    stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
                    diagnostics={
                        "unit_id": unit_id,
                        "tag_code": node.tag_code,
                        "kind": kind,
                    },
                )
            start_name, end_name = pair
            if kind in (KIND_SC_EC, KIND_SM_EM):
                start_el = etree.SubElement(parent, qname(start_name))
                _apply_attributes(start_el, native_ref.get("attributes"))
                _emit(parent, node.children)
                end_el = etree.SubElement(parent, qname(end_name))
                _apply_attributes(end_el, native_ref.get("end_attributes"))
                last_child = end_el
                continue
            el = etree.SubElement(parent, qname(start_name))
            _apply_attributes(el, native_ref.get("attributes"))
            _emit(el, node.children)
            last_child = el

    _emit(container, ast)


__all__ = [
    "KIND_CP",
    "KIND_LITERAL",
    "KIND_MRK",
    "KIND_PC",
    "KIND_PH",
    "KIND_PROTECTED_MRK",
    "KIND_SC_EC",
    "KIND_SM_EM",
    "InlineExtractor",
    "write_inline",
]
