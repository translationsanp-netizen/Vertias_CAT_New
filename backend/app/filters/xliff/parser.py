"""OASIS XLIFF 1.2 import — bilingual interchange to canonical CAT nodes/segments.

Implements Report §16.1–16.2 (import by dialect detection, preserve vendor
extensions on round trip, report drops):

- One CAT node per ``<trans-unit>``; **one segment per unit** (XLIFF units arrive
  pre-segmented by the originating CAT tool, so SRX re-splitting is skipped —
  `segment_sentences=False` — keeping unit identity exact for round trips).
- Supported inline codes (Report §11.5/§16): paired ``<g>`` (container), paired
  delimiters ``<bpt>/<ept>``, ``<bx>/<ex>``, ``<it>/<et>`` (code representation
  inside delimiters is markup metadata, not document text), placeholders
  ``<ph>…</ph>`` (protected text), standalone ``<x/>``, and transparent ``<mrk>``
  unwrapping (documented with a capability warning).
- Anything else inline fails closed with ``XLIFF_UNSUPPORTED_INLINE`` — unknown
  vendor markup is never silently dropped (Report §16.2 rule 2).
- ``translate="no"`` files/groups/units become non-translatable inventory nodes.
- Targets shipped in ``<target>`` are imported as revision 1 with origin ``import``
  only when the file's ``target-language`` matches the project target (canonical
  BCP-47 compare) and the target passes structural/placeholder validation; rejected
  or language-mismatched targets produce explicit warnings and remain untouched in
  the source file (skeleton export never rewrites them).
- Dari/Pashto/Arabic RTL text passes through the shared Unicode-safe pipeline.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

from lxml import etree

from app.config import Settings
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.domain.identifiers import canonicalize_bcp47
from app.domain.tags import TagSpec, validate_target_tags
from app.filters.base import (
    build_segments_for_tagged_block,
    finalize_parsed_document,
    protect_placeholders_in_text,
    serialize_tag_registry,
)
from app.filters.detector import detect_and_validate_document
from app.filters.docx.parser import ExtractedNodeData, ParsedDocxResult
from app.interchange.xliff import XLIFF_NS
from app.security.archive_guard import safe_xml_fromstring, validate_utf8_text_document_safety
from app.segmentation.srx_segmenter import PROFILE_VERSION_DEFAULT

# XLIFF 1.2 child of <trans-unit> we understand without warnings.
_KNOWN_UNIT_CHILDREN = {"source", "target", "note"}

# Delimiter-style paired codes: the element itself carries the code's textual
# representation; document text sits BETWEEN the open/close siblings.
_OPEN_DELIMITER_CODES = {"bpt", "bx", "it"}
_CLOSE_DELIMITER_CODES = {"ept", "ex", "et"}

_STATE_TO_STATUS = {
    "new": "untranslated",
    "needs-translation": "draft",
    "translated": "translated",
    "signed-off": "confirmed",
    "final": "confirmed",
}


def localname(tag: Any) -> str:
    if not isinstance(tag, str):
        return ""
    return tag.rsplit("}", 1)[-1]


def _namespace_of(tag: Any) -> str:
    if isinstance(tag, str) and tag.startswith("{"):
        return tag.split("}", 1)[0][1:]
    return ""


def require_xliff_ns(el: etree._Element, local: str, context: str) -> None:
    """Fail closed unless an element is in the exact OASIS XLIFF 1.2 namespace.

    Prefix-agnostic: `x:trans-unit` with the correct URI passes because lxml
    expands prefixed tags to `{uri}local`; only the URI is compared.
    """
    expected = f"{{{XLIFF_NS}}}{local}"
    if el.tag != expected:
        actual_ns = _namespace_of(el.tag)
        raise CatDomainError(
            DiagnosticErrorCode.XLIFF_NAMESPACE_MISMATCH,
            (
                f"XLIFF element '{local}' in {context} must use the OASIS XLIFF 1.2 "
                f"namespace '{XLIFF_NS}'; found namespace "
                f"'{actual_ns or '(none)'}'."
            ),
            stage=ProcessingStage.INTERCHANGE_PARSE,
            http_status=400,
            recovery_hint=(
                'All structural and inline elements must be in xmlns='
                '"urn:oasis:names:tc:xliff:document:1.2" (any prefix is accepted; '
                "resetting it with xmlns=\"\" is not)."
            ),
            diagnostics={
                "context": context,
                "element": local,
                "expected_namespace": XLIFF_NS,
                "actual_namespace": actual_ns or "(none)",
            },
        )


def file_key(file_el: etree._Element, index: int, seen: set[str]) -> str:
    """Deterministic per-file key shared by import and export (duplicates suffixed)."""
    base = str(file_el.get("original") or file_el.get("id") or "").strip() or f"file-{index}"
    key = base
    suffix = 2
    while key in seen:
        key = f"{base}#{suffix}"
        suffix += 1
    seen.add(key)
    return key


def trans_unit_key(file_key_str: str, tu_el: etree._Element, index: int) -> str:
    """Stable unit key: file + document-order index + optional external id."""
    tid = str(tu_el.get("id") or "").strip()
    return f"{file_key_str}#tu-{index}:{tid}"


def iter_trans_units(file_el: etree._Element) -> list[etree._Element]:
    return [el for el in file_el.iter() if localname(el.tag) == "trans-unit"]


def effective_translate(el: etree._Element) -> bool:
    """Honour translate='no' on the unit, ancestor groups, or the file."""
    cur: etree._Element | None = el
    while cur is not None:
        attr = cur.get("translate")
        if attr is not None and str(attr).strip().lower() == "no":
            return False
        cur = cur.getparent()
    return True


class _InlineExtraction:
    """Walk a source/target element into platform-tagged text + TagSpec registry."""

    def __init__(self) -> None:
        self.registry: dict[str, TagSpec] = {}
        self._g = 0
        self._x = 0
        self._ph = 0
        self.open_pairs: list[tuple[str, str | None]] = []  # (gN, external_id)
        self.mrk_unwrapped = False

    def _next_g(self, *, external_id: str | None, label: str, kind_extra: dict[str, Any]) -> str:
        self._g += 1
        code = f"g{self._g}"
        self.registry[code] = TagSpec(
            tag_code=code,
            kind="open",
            pair_code=code,
            display_label=label,
            native_ref={"kind": "xliff_pair", "xliff_element": kind_extra.get("element"), **kind_extra},
            protected_text=None,
        )
        return code

    def _next_x(self, *, external_id: str | None, element: str) -> str:
        self._x += 1
        code = f"x{self._x}"
        self.registry[code] = TagSpec(
            tag_code=code,
            kind="standalone",
            pair_code=None,
            display_label=element,
            native_ref={"kind": "xliff_standalone", "xliff_element": element, "xliff_id": external_id},
            protected_text=None,
        )
        return code

    def _next_ph(self, *, external_id: str | None, protected_text: str, element: str) -> str:
        self._ph += 1
        code = f"ph{self._ph}"
        self.registry[code] = TagSpec(
            tag_code=code,
            kind="placeholder",
            pair_code=None,
            display_label=(protected_text or element)[:32],
            native_ref={"kind": "xliff_ph", "xliff_element": element, "xliff_id": external_id},
            protected_text=protected_text,
        )
        return code

    def _protect_chunk(self, text: str) -> str:
        if not text:
            return ""
        tagged, self._ph = protect_placeholders_in_text(text, self.registry, self._ph)
        return tagged

    def extract(self, container: etree._Element, unit_id: str) -> str:
        parts: list[str] = []
        self._walk(container, parts, unit_id)
        if self.open_pairs:
            raise CatDomainError(
                DiagnosticErrorCode.XML_MALFORMED,
                (
                    f"XLIFF trans-unit '{unit_id}' has unbalanced inline codes "
                    f"(unclosed: {', '.join(c for c, _ in self.open_pairs)})."
                ),
                stage=ProcessingStage.INTERCHANGE_PARSE,
                http_status=400,
                diagnostics={"unit": unit_id},
            )
        return "".join(parts)

    def _walk(self, parent: etree._Element, parts: list[str], unit_id: str) -> None:
        if parent.text:
            parts.append(self._protect_chunk(parent.text))
        for child in parent:
            name = localname(child.tag)
            require_xliff_ns(child, name, f"inline markup of trans-unit '{unit_id}'")
            if name == "g":
                code = self._next_g(
                    external_id=child.get("id"), label="g", kind_extra={"element": "g"}
                )
                self.open_pairs.append((code, child.get("id")))
                parts.append(f"<{code}>")
                self._walk(child, parts, unit_id)
                parts.append(f"</{code}>")
                self.open_pairs.pop()
            elif name in _OPEN_DELIMITER_CODES:
                code = self._next_g(
                    external_id=child.get("id"),
                    label=name,
                    kind_extra={"element": name, "xliff_id": child.get("id")},
                )
                self.open_pairs.append((code, child.get("id")))
                parts.append(f"<{code}>")
                # child's own text is the code representation (metadata), not prose.
            elif name in _CLOSE_DELIMITER_CODES:
                if not self.open_pairs:
                    raise CatDomainError(
                        DiagnosticErrorCode.XML_MALFORMED,
                        f"XLIFF trans-unit '{unit_id}' closes inline code '{name}' without an opener.",
                        stage=ProcessingStage.INTERCHANGE_PARSE,
                        http_status=400,
                        diagnostics={"unit": unit_id, "element": name},
                    )
                code, opened_id = self.open_pairs.pop()
                ext_id = child.get("id")
                if ext_id is not None and opened_id is not None and str(ext_id) != str(opened_id):
                    raise CatDomainError(
                        DiagnosticErrorCode.XML_MALFORMED,
                        (
                            f"XLIFF trans-unit '{unit_id}' inline code id mismatch: "
                            f"opened '{opened_id}' closed by '{ext_id}'."
                        ),
                        stage=ProcessingStage.INTERCHANGE_PARSE,
                        http_status=400,
                        diagnostics={"unit": unit_id},
                    )
                parts.append(f"</{code}>")
            elif name == "ph":
                protected = "".join(child.itertext())
                code = self._next_ph(
                    external_id=child.get("id"), protected_text=protected, element="ph"
                )
                parts.append(f"<{code}/>")
            elif name == "x":
                code = self._next_x(external_id=child.get("id"), element="x")
                parts.append(f"<{code}/>")
            elif name == "mrk":
                self.mrk_unwrapped = True
                self._walk(child, parts, unit_id)
            else:
                raise CatDomainError(
                    DiagnosticErrorCode.XLIFF_UNSUPPORTED_INLINE,
                    (
                        f"XLIFF trans-unit '{unit_id}' uses unsupported inline element "
                        f"'{name}'. Supported: g, bpt/ept, bx/ex, it/et, ph, x, mrk."
                    ),
                    stage=ProcessingStage.INTERCHANGE_PARSE,
                    http_status=400,
                    recovery_hint=(
                        "Re-export the file without vendor-specific inline markup, or "
                        "convert unsupported codes to standard XLIFF 1.2 inline elements."
                    ),
                    diagnostics={"unit": unit_id, "element": name},
                )
            if child.tail:
                parts.append(self._protect_chunk(child.tail))


def _extract_inline(container: etree._Element, unit_id: str) -> tuple[str, _InlineExtraction]:
    extractor = _InlineExtraction()
    tagged = extractor.extract(container, unit_id)
    return tagged, extractor


def _file_child(file_el: etree._Element, name: str) -> etree._Element | None:
    for child in file_el:
        if localname(child.tag) == name:
            return child
    return None


def parse_xliff_document(
    file_path: Path,
    filename: str,
    *,
    source_locale: str,
    target_locale: str | None = None,
    segmentation_profile_version: str = PROFILE_VERSION_DEFAULT,
    extraction_options: dict[str, Any] | None = None,
    settings: Settings,
) -> ParsedDocxResult:
    """Parse an XLIFF 1.2 document into canonical CAT nodes/segments."""
    _ = extraction_options
    detected = detect_and_validate_document(file_path, filename, settings)
    _text, _bom, raw = validate_utf8_text_document_safety(
        file_path, filename, settings, check_html_dtd=False
    )
    if raw.startswith(b"\xef\xbb\xbf"):
        raw = raw[3:]
    root = safe_xml_fromstring(
        raw, filename, max_bytes=settings.max_single_xml_bytes, max_depth=settings.max_xml_depth
    )
    require_xliff_ns(root, "xliff", f"'{filename}' root")

    warnings: list[dict[str, Any]] = []
    nodes: list[ExtractedNodeData] = []
    node_order = 0
    global_seg_ordinal = 0
    stats_extra: dict[str, Any] = {
        "files": 0,
        "trans_units": 0,
        "protected_units": 0,
        "empty_units": 0,
        "targets_imported": 0,
        "targets_rejected": 0,
        "targets_language_skipped": 0,
        "mrk_unwrapped_units": 0,
        "filter_id": detected.filter_id,
    }

    project_src = canonicalize_bcp47(source_locale)
    project_tgt = canonicalize_bcp47(target_locale) if target_locale else None

    seen_file_keys: set[str] = set()
    file_elements: list[etree._Element] = []
    for child in root:
        if localname(child.tag) == "file":
            require_xliff_ns(child, "file", f"'{filename}'")
            file_elements.append(child)
    if not file_elements:
        raise CatDomainError(
            DiagnosticErrorCode.XML_MALFORMED,
            f"XLIFF document '{filename}' contains no <file> elements.",
            stage=ProcessingStage.INTERCHANGE_PARSE,
            http_status=400,
            diagnostics={"filename": filename},
        )

    for f_index, file_el in enumerate(file_elements):
        stats_extra["files"] += 1
        part = file_key(file_el, f_index, seen_file_keys)

        file_src_lang = file_el.get("source-language")
        if file_src_lang and canonicalize_bcp47(str(file_src_lang)) != project_src:
            warnings.append(
                {
                    "code": "xliff.source_language_mismatch",
                    "part_name": part,
                    "message": (
                        f"XLIFF file declares source-language '{file_src_lang}' but the "
                        f"project source locale is '{source_locale}'; the project locale "
                        "is authoritative for QA and segmentation."
                    ),
                }
            )
        file_tgt_lang = file_el.get("target-language")
        file_tgt_canonical = canonicalize_bcp47(str(file_tgt_lang)) if file_tgt_lang else None

        ignored_children: set[str] = set()
        mrk_units = 0
        for t_index, tu in enumerate(iter_trans_units(file_el)):
            require_xliff_ns(tu, "trans-unit", f"'{part}'")
            stats_extra["trans_units"] += 1
            unit_id = str(tu.get("id") or t_index)
            tu_key = trans_unit_key(part, tu, t_index)

            # Known structural children must be in the XLIFF namespace; unknown
            # children are reported as ignored metadata, never silently dropped.
            for child in tu:
                child_name = localname(child.tag)
                if child_name in _KNOWN_UNIT_CHILDREN:
                    require_xliff_ns(child, child_name, f"trans-unit '{unit_id}' in '{part}'")
                else:
                    ignored_children.add(child_name)

            if not effective_translate(tu):
                stats_extra["protected_units"] += 1
                node_order += 1
                nodes.append(
                    ExtractedNodeData(
                        order_index=node_order,
                        node_type="xliff_unit",
                        story_kind="xliff_protected",
                        part_name=part,
                        structural_path=tu_key,
                        breadcrumb=f"{part} / trans-unit {unit_id} (protected)",
                        locator_json={
                            "kind": "xliff_unit",
                            "tu_key": tu_key,
                            "translate": False,
                        },
                        translatable=False,
                        segments=[],
                    )
                )
                continue

            source_el = None
            target_el = None
            for child in tu:
                cname = localname(child.tag)
                if cname == "source" and source_el is None:
                    source_el = child
                elif cname == "target" and target_el is None:
                    target_el = child
            if source_el is None:
                raise CatDomainError(
                    DiagnosticErrorCode.XML_MALFORMED,
                    f"XLIFF trans-unit '{unit_id}' in '{part}' has no <source> element.",
                    stage=ProcessingStage.INTERCHANGE_PARSE,
                    http_status=400,
                    diagnostics={"unit": unit_id, "part_name": part},
                )

            src_tagged, src_extract = _extract_inline(source_el, unit_id)
            if src_extract.mrk_unwrapped:
                mrk_units += 1
            if not src_tagged.strip():
                stats_extra["empty_units"] += 1
                continue

            # Optional initial target from <target> (strict carry-over policy).
            initial_target = ""
            initial_status = ""
            if target_el is not None:
                has_target_text = "".join(target_el.itertext()).strip() != ""
                if has_target_text:
                    if not project_tgt or file_tgt_canonical != project_tgt:
                        stats_extra["targets_language_skipped"] += 1
                        warnings.append(
                            {
                                "code": "xliff.target_language_mismatch_ignored",
                                "part_name": part,
                                "message": (
                                    f"trans-unit '{unit_id}' has a <target> but the file's "
                                    f"target-language '{file_tgt_lang or '(unset)'}' does not "
                                    f"match the project target '{target_locale or '(unset)'}'; "
                                    "the target was NOT imported (left untouched in the source file)."
                                ),
                            }
                        )
                    else:
                        try:
                            tgt_tagged, tgt_extract = _extract_inline(target_el, unit_id)
                        except CatDomainError:
                            tgt_tagged = None
                        if tgt_tagged is None:
                            stats_extra["targets_rejected"] += 1
                            warnings.append(
                                {
                                    "code": "xliff.target_rejected_structural",
                                    "part_name": part,
                                    "message": (
                                        f"trans-unit '{unit_id}' target uses unsupported or "
                                        "malformed inline markup; target not imported."
                                    ),
                                }
                            )
                        else:
                            # Structural + placeholder-content validation against the SOURCE.
                            from app.domain.tags import parse_tagged_text_to_ast

                            ast, issues = parse_tagged_text_to_ast(tgt_tagged)
                            src_specs = list(src_extract.registry.values())
                            structural_ok = (
                                ast is not None
                                and not issues
                                and not [
                                    i
                                    for i in validate_target_tags(src_specs, tgt_tagged)
                                    if i.severity == "error"
                                ]
                            )
                            src_ph = {
                                code: spec.protected_text
                                for code, spec in src_extract.registry.items()
                                if spec.kind == "placeholder"
                            }
                            tgt_ph = {
                                code: spec.protected_text
                                for code, spec in tgt_extract.registry.items()
                                if spec.kind == "placeholder"
                            }
                            placeholders_ok = all(
                                tgt_ph.get(code) == text for code, text in src_ph.items()
                            ) and set(tgt_ph) == set(src_ph)
                            if structural_ok and placeholders_ok:
                                initial_target = tgt_tagged
                                initial_status = _STATE_TO_STATUS.get(
                                    str(target_el.get("state") or ""), "translated"
                                )
                            else:
                                stats_extra["targets_rejected"] += 1
                                warnings.append(
                                    {
                                        "code": "xliff.target_rejected_structural",
                                        "part_name": part,
                                        "message": (
                                            f"trans-unit '{unit_id}' target fails structural/"
                                            "placeholder validation against its source; target "
                                            "not imported (kept untouched in the source file)."
                                        ),
                                    }
                                )

            segments, glue_plan, global_seg_ordinal = build_segments_for_tagged_block(
                tagged_block_text=src_tagged,
                tag_registry=src_extract.registry,
                part_name=part,
                structural_path=tu_key,
                source_locale=source_locale,
                segmentation_profile_version=segmentation_profile_version,
                starting_global_ordinal=global_seg_ordinal,
                segment_sentences=False,  # XLIFF units are already segment-sized
            )
            if not segments:
                stats_extra["empty_units"] += 1
                continue
            if initial_target:
                stats_extra["targets_imported"] += 1
                segments[0] = replace(
                    segments[0],
                    initial_target=initial_target,
                    initial_origin="import",
                    initial_status=initial_status or "translated",
                )

            node_order += 1
            nodes.append(
                ExtractedNodeData(
                    order_index=node_order,
                    node_type="xliff_unit",
                    story_kind="xliff_trans_unit",
                    part_name=part,
                    structural_path=tu_key,
                    breadcrumb=f"{part} / trans-unit {unit_id}",
                    locator_json={
                        "kind": "xliff_unit",
                        "tu_key": tu_key,
                        "unit_id": unit_id,
                        "translate": True,
                        "glue_plan": glue_plan,
                        "tag_registry": serialize_tag_registry(src_extract.registry),
                        "source_language": file_src_lang,
                        "target_language": file_tgt_lang,
                    },
                    translatable=True,
                    segments=segments,
                )
            )

        if mrk_units:
            stats_extra["mrk_unwrapped_units"] += mrk_units
            warnings.append(
                {
                    "code": "xliff.mrk_unwrapped",
                    "part_name": part,
                    "message": (
                        f"{mrk_units} trans-unit(s) use <mrk> segmentation markers; they were "
                        "unwrapped transparently (segment structure follows the platform SRX "
                        "profile; vendor segmentation markers are not reproduced on export)."
                    ),
                }
            )
        if ignored_children:
            warnings.append(
                {
                    "code": "xliff.ignored_unit_metadata",
                    "part_name": part,
                    "message": (
                        "Unsupported trans-unit metadata element(s) ignored (content-preserving, "
                        f"metadata-only): {', '.join(sorted(ignored_children))}."
                    ),
                }
            )

    result = finalize_parsed_document(detected=detected, nodes=nodes, warnings=warnings)
    result.stats["xliff"] = stats_extra
    return result
