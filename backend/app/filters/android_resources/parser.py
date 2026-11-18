"""Android ``res/values`` import — string resources to canonical CAT nodes/segments.

Model (shared with the rest of the platform — no parallel pipeline):

- **One CAT node per translatable resource unit**: ``<string>``, each
  ``<string-array><item>`` and each ``<plurals><item quantity>``. The durable
  ``structural_path`` is the Android identity itself (``android:string#foo``,
  ``android:plurals#foo|quantity=one``, ``android:string-array#foo|item=2``), so
  re-importing the original or an exported file yields identical segment identities.
- **One segment per unit** (``segment_sentences=False``). Android strings are discrete UI
  values: SRX sentence splitting would break printf placement across sentences and split a
  plural variant into several unrelated segments.
- **Plural variants are never merged.** ``zero``/``one``/``two``/``few``/``many``/``other``
  are distinct CAT segments keyed by the quantity keyword, so a translator cannot silently
  overwrite one variant with another even when the XML order changes.
- **``translatable="false"``, ``@string/...`` references and empty values** become
  non-translatable inventory nodes (or reported skips); their bytes are never rewritten.
- **Unknown resource types** (``<dimen>``, ``<color>``, ``<style>``, ``<item type=…>``,
  foreign-namespace elements) are preserved untouched and reported explicitly — never
  flattened into prose and never translated by accident.
- **``formatted="false"``** resources are plain text: ``%`` is literal there.
- **``<xliff:g>``** is an *atomic protected placeholder*: Android drops the element at
  compile time and its payload is definitionally not translatable, while ``id``/``example``
  stay preserved. Translators may move the token; they can never edit or delete it.
- **Inline styling markup** (``<b>``, ``<i>``, ``<u>``, ``<font>``, ``<annotation>``…)
  becomes paired ``g`` tags whose open/close bytes are the *exact source bytes* captured
  from the raw document, so a rewritten value re-emits the original markup instead of a
  re-serialized approximation.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from lxml import etree

from app.config import Settings
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.domain.tags import TagSpec
from app.filters.android_resources.document import (
    INLINE_MARKUP_TAGS,
    XLIFF_12_NS,
    AndroidDocument,
    AndroidResourceItem,
    android_error,
    load_android_document,
    localname,
    namespace_of,
)
from app.filters.android_resources.placeholders import (
    count_printf_placeholders,
    count_uppercase_float_placeholders,
    tag_android_text,
)
from app.filters.android_resources.splice import (
    AndroidRawScan,
    AndroidValueSpan,
    SpliceScanError,
    _read_text,
    scan_android_document,
)
from app.filters.base import (
    build_segments_for_tagged_block,
    finalize_parsed_document,
    serialize_tag_registry,
)
from app.filters.detector import detect_and_validate_document
from app.filters.docx.parser import ExtractedNodeData, ParsedDocxResult
from app.security.archive_guard import validate_utf8_text_document_safety
from app.segmentation.srx_segmenter import PROFILE_VERSION_DEFAULT

MAX_UNKNOWN_ELEMENT_SAMPLES = 12
MAX_COMMENT_CONTEXT_CHARS = 2000


def _scan_alignment(
    doc: AndroidDocument, scan: AndroidRawScan, *, filename: str
) -> list[AndroidValueSpan]:
    """Prove the raw byte scan and the hardened DOM describe the same resource unit list."""
    parsed = [
        (item.resource_type, item.name, item.product, item.quantity, item.item_index)
        for item in doc.items
    ]
    scanned = [span.signature() for span in scan.values]
    if parsed != scanned:
        raise android_error(
            DiagnosticErrorCode.ANDROID_MALFORMED,
            (
                f"Android resource file '{filename}': the raw byte scan and the parsed "
                "document disagree about the resource unit list, so safe byte-surgical "
                "export cannot be guaranteed."
            ),
            filename=filename,
            reason="raw_scan_alignment_failed",
            parsed_count=len(parsed),
            scanned_count=len(scanned),
            recovery_hint="Re-save the values XML with a standard editor and upload again.",
        )
    return scan.values


def _attr_local_map(element: etree._Element) -> dict[str, str]:
    return {key.rsplit("}", 1)[-1]: str(value) for key, value in element.attrib.items()}


def _span_attr_local_map(
    span: AndroidValueSpan, scan: AndroidRawScan
) -> dict[str, str]:
    node = scan.nodes[span.node_index]
    return {key.split(":", 1)[-1]: value for key, value in node.attrs}


def _expected_qname(element: etree._Element) -> str:
    local = localname(element.tag)
    return f"{element.prefix}:{local}" if element.prefix else local


def verify_value_span(
    item: AndroidResourceItem,
    span: AndroidValueSpan,
    scan: AndroidRawScan,
    *,
    filename: str,
) -> None:
    """Cross-check the located raw element against the hardened parse (fail closed)."""
    element = item.element
    node = scan.nodes[span.node_index]
    if node.qname != _expected_qname(element):
        raise android_error(
            DiagnosticErrorCode.ANDROID_MALFORMED,
            (
                f"Android resource '{item.structural_path}' in '{filename}': located element "
                f"'{node.qname}' does not match parsed element "
                f"'{_expected_qname(element)}'."
            ),
            filename=filename,
            reason="raw_element_mismatch",
            structural_key=item.structural_path,
        )
    if _attr_local_map(element) != _span_attr_local_map(span, scan):
        raise android_error(
            DiagnosticErrorCode.ANDROID_MALFORMED,
            (
                f"Android resource '{item.structural_path}' in '{filename}': located "
                "attribute values do not match the hardened parse."
            ),
            filename=filename,
            reason="raw_attribute_mismatch",
            structural_key=item.structural_path,
        )
    if "".join(element.itertext()) != scan.value_text(span):
        raise android_error(
            DiagnosticErrorCode.ANDROID_MALFORMED,
            (
                f"Android resource '{item.structural_path}' in '{filename}': located text "
                "does not match the hardened parse (entity/CDATA or structural drift)."
            ),
            filename=filename,
            reason="raw_text_mismatch",
            structural_key=item.structural_path,
        )


class _ValueTagger:
    """Convert one Android value into canonical tagged text plus its tag registry."""

    def __init__(
        self,
        scan: AndroidRawScan,
        *,
        filename: str,
        resource_name: str,
        formatted: bool,
    ) -> None:
        self.scan = scan
        self.filename = filename
        self.resource_name = resource_name
        self.formatted = formatted
        self.registry: dict[str, TagSpec] = {}
        self.counters = [1, 1, 1]  # g_seq, x_seq, ph_seq
        self.elements: dict[int, etree._Element] = {}
        self.has_inline_markup = False
        self.unknown_inline: list[str] = []

    # ── element mapping (fail closed on structural drift) ────────────────────────────
    def map_elements(self, span: AndroidValueSpan, element: etree._Element) -> None:
        self.elements[span.node_index] = element
        self._map_children(span.node_index, element)

    def _map_children(self, node_index: int, element: etree._Element) -> None:
        scan_children = self.scan.children_of(node_index)
        tree_children = list(element)
        if len(scan_children) != len(tree_children):
            raise android_error(
                DiagnosticErrorCode.ANDROID_MALFORMED,
                (
                    f"Android resource '{self.resource_name}' in '{self.filename}': raw and "
                    "parsed child counts differ inside the value."
                ),
                filename=self.filename,
                reason="raw_child_count_mismatch",
                structural_key=self.resource_name,
            )
        for scan_index, child in zip(scan_children, tree_children):
            node = self.scan.nodes[scan_index]
            if not isinstance(child.tag, str):
                if not node.is_special:
                    raise android_error(
                        DiagnosticErrorCode.ANDROID_MALFORMED,
                        (
                            f"Android resource '{self.resource_name}' in '{self.filename}': "
                            "raw and parsed comment/PI positions differ."
                        ),
                        filename=self.filename,
                        reason="raw_special_node_mismatch",
                    )
                self.elements[scan_index] = child
                continue
            if node.qname != _expected_qname(child):
                raise android_error(
                    DiagnosticErrorCode.ANDROID_MALFORMED,
                    (
                        f"Android resource '{self.resource_name}' in '{self.filename}': "
                        f"inline element '{node.qname}' does not match the parsed element "
                        f"'{_expected_qname(child)}'."
                    ),
                    filename=self.filename,
                    reason="raw_inline_element_mismatch",
                )
            self.elements[scan_index] = child
            self._map_children(scan_index, child)

    # ── tagging ──────────────────────────────────────────────────────────────────────
    def tag(self, span: AndroidValueSpan) -> str:
        return self._walk(span.node_index)

    def _text(self, raw: str) -> str:
        return tag_android_text(
            _read_text(raw),
            self.registry,
            self.counters,
            filename=self.filename,
            resource_name=self.resource_name,
            formatted=self.formatted,
        )

    def _standalone(self, raw_xml: str, label: str, xml_kind: str) -> str:
        code = f"x{self.counters[1]}"
        self.counters[1] += 1
        self.registry[code] = TagSpec(
            tag_code=code,
            kind="standalone",
            pair_code=None,
            display_label=label[:32],
            native_ref={"xml_kind": xml_kind, "raw_xml": raw_xml, "token_key": raw_xml},
            protected_text=None,
        )
        return f"<{code}/>"

    def _protected_inline(self, raw_xml: str, label: str, kind: str, inner: str) -> str:
        code = f"ph{self.counters[2]}"
        self.counters[2] += 1
        self.registry[code] = TagSpec(
            tag_code=code,
            kind="placeholder",
            pair_code=None,
            display_label=label[:32],
            native_ref={
                "kind": kind,
                "raw_xml": raw_xml,
                "inner_text": inner,
                "token_key": raw_xml,
            },
            protected_text=inner,
        )
        return f"<{code}/>"

    def _walk(self, node_index: int) -> str:
        node = self.scan.nodes[node_index]
        assert node.close_start is not None or node.self_closing
        parts: list[str] = []
        cursor = node.open_end
        for scan_index in self.scan.children_of(node_index):
            child_node = self.scan.nodes[scan_index]
            if child_node.start > cursor:
                parts.append(self._text(self.scan.text[cursor : child_node.start]))
            parts.append(self._child(scan_index, self.elements[scan_index]))
            cursor = child_node.end
        if node.close_start is not None and cursor < node.close_start:
            parts.append(self._text(self.scan.text[cursor : node.close_start]))
        return "".join(parts)

    def _child(self, scan_index: int, element: etree._Element) -> str:
        node = self.scan.nodes[scan_index]
        if not isinstance(element.tag, str):
            return self._standalone(
                self.scan.raw(scan_index), "comment", "special_node"
            )
        ns = namespace_of(element.tag)
        lname = localname(element.tag)
        if ns == XLIFF_12_NS and lname == "g":
            self.has_inline_markup = True
            identifier = str(element.get("id") or "")
            label = f'xliff:g id="{identifier}"' if identifier else "xliff:g"
            return self._protected_inline(
                self.scan.raw(scan_index),
                label,
                "xliff_g",
                self.scan.node_text(scan_index),
            )
        if ns is None and lname in INLINE_MARKUP_TAGS:
            self.has_inline_markup = True
            if node.self_closing:
                return self._standalone(
                    self.scan.raw(scan_index), lname, "empty_inline"
                )
            code = f"g{self.counters[0]}"
            self.counters[0] += 1
            self.registry[code] = TagSpec(
                tag_code=code,
                kind="open",
                pair_code=code,
                display_label=lname,
                native_ref={
                    "xml_kind": "paired_el",
                    "qname": node.qname,
                    "open_raw": self.scan.open_raw(scan_index),
                    "close_raw": self.scan.close_raw(scan_index),
                },
            )
            inner = self._walk(scan_index)
            return f"<{code}>{inner}</{code}>"
        # Foreign-namespace or unknown inline element: preserve atomically, report it.
        self.unknown_inline.append(lname)
        return self._protected_inline(
            self.scan.raw(scan_index),
            lname,
            "unknown_inline",
            self.scan.node_text(scan_index),
        )


def _developer_comment(element: etree._Element) -> str | None:
    """Immediately preceding sibling XML comment, surfaced as translator context.

    Only the comment that sits directly above the resource is used: walking further back
    would attach a section header to every following string and mislead translators. The
    comment bytes are preserved on export regardless of this context capture.
    """
    previous = element.getprevious()
    if previous is None or isinstance(previous.tag, str):
        return None
    text = (previous.text or "").strip()
    return text[:MAX_COMMENT_CONTEXT_CHARS] if text else None


def _read_scan(text: str, *, filename: str) -> AndroidRawScan:
    try:
        return scan_android_document(text)
    except SpliceScanError as exc:
        raise android_error(
            DiagnosticErrorCode.ANDROID_MALFORMED,
            (
                f"Android resource file '{filename}' cannot be scanned safely for "
                f"byte-preserving export: {exc}"
            ),
            filename=filename,
            reason="unsafe_xml_boundaries",
            recovery_hint="Repair the XML (unterminated comment/CDATA/tag) and upload again.",
        ) from exc


def parse_android_resources_document(
    file_path: Path,
    filename: str,
    *,
    source_locale: str,
    target_locale: str | None = None,
    segmentation_profile_version: str = PROFILE_VERSION_DEFAULT,
    extraction_options: dict[str, Any] | None = None,
    settings: Settings,
) -> ParsedDocxResult:
    """Parse an Android ``res/values`` resource file into canonical CAT nodes and segments."""
    _ = extraction_options
    detected = detect_and_validate_document(file_path, filename, settings)
    text, had_bom, raw = validate_utf8_text_document_safety(
        file_path, filename, settings, check_html_dtd=False
    )
    doc: AndroidDocument = load_android_document(
        raw,
        filename,
        max_bytes=settings.max_single_xml_bytes,
        max_depth=settings.max_xml_depth,
        max_resources=settings.max_android_resources,
    )
    scan = _read_scan(text, filename=filename)
    spans = _scan_alignment(doc, scan, filename=filename)

    warnings: list[dict[str, Any]] = []
    nodes: list[ExtractedNodeData] = []
    node_order = 0
    global_seg_ordinal = 0
    skipped_empty = 0
    translatable_nodes = 0

    stats_extra: dict[str, Any] = {
        "profile": "android_resources",
        "resource_elements": doc.counts.get("resource_elements", 0),
        "string_resources": doc.counts.get("string_resources", 0),
        "string_arrays": doc.counts.get("string_arrays", 0),
        "plurals_resources": doc.counts.get("plurals_resources", 0),
        "plural_items": doc.counts.get("plural_items", 0),
        "array_items": doc.counts.get("array_items", 0),
        "translatable_items": 0,
        "protected_items": doc.counts.get("protected_items", 0),
        "resource_reference_items": doc.counts.get("resource_reference_items", 0),
        "unknown_resource_elements": doc.counts.get("unknown_resource_elements", 0),
        "formatted_false_items": doc.counts.get("formatted_false_items", 0),
        "product_variants": doc.counts.get("product_variants", 0),
        "empty_values": 0,
        "printf_placeholders": 0,
        "uppercase_float_placeholders": 0,
        "positional_placeholders": 0,
        "xliff_g_placeholders": 0,
        "inline_markup_nodes": 0,
        "nodes_with_developer_comment": 0,
        "namespaces": dict(doc.namespaces),
        "had_bom": had_bom,
        "had_crlf": doc.had_crlf,
        "filter_id": detected.filter_id,
    }

    for item, span in zip(doc.items, spans):
        verify_value_span(item, span, scan, filename=filename)

        if item.reason == "empty_value":
            skipped_empty += 1
            continue

        if not item.translatable:
            node_order += 1
            nodes.append(
                ExtractedNodeData(
                    order_index=node_order,
                    node_type="android_protected_resource",
                    story_kind="android_protected_resource",
                    part_name=filename,
                    structural_path=item.structural_path,
                    breadcrumb=(
                        f"{filename} / {item.structural_path} "
                        f"({'non-translatable' if item.reason == 'translatable_false' else item.reason}, preserved)"
                    ),
                    locator_json={
                        "kind": "android_protected_resource",
                        "resource_type": item.resource_type,
                        "resource_name": item.name,
                        "product": item.product,
                        "quantity": item.quantity,
                        "item_index": item.item_index,
                        "structural_key": item.structural_path,
                        "reason": item.reason,
                        "attributes": _attr_local_map(item.element),
                        "developer_comment": _developer_comment(item.element),
                    },
                    translatable=False,
                    segments=[],
                )
            )
            continue

        tagger = _ValueTagger(
            scan,
            filename=filename,
            resource_name=item.structural_path,
            formatted=item.formatted,
        )
        tagger.map_elements(span, item.element)
        tagged = tagger.tag(span)
        if not tagged.strip():
            skipped_empty += 1
            continue

        leading_ws = tagged[: len(tagged) - len(tagged.lstrip())]
        trailing_ws = tagged[len(tagged.rstrip()) :]
        core_tagged = tagged.strip()

        segments, glue_plan, global_seg_ordinal = build_segments_for_tagged_block(
            tagged_block_text=core_tagged,
            tag_registry=tagger.registry,
            part_name=filename,
            structural_path=item.structural_path,
            source_locale=source_locale,
            segmentation_profile_version=segmentation_profile_version,
            starting_global_ordinal=global_seg_ordinal,
            segment_sentences=False,
            ordinal_in_node_override=0,
        )
        if not segments:
            skipped_empty += 1
            continue

        translatable_nodes += 1
        printf_count = count_printf_placeholders(tagger.registry)
        xliff_g_count = sum(
            1
            for spec in tagger.registry.values()
            if str((spec.native_ref or {}).get("kind", "")) == "xliff_g"
        )
        positional_count = sum(
            1
            for spec in tagger.registry.values()
            if str((spec.native_ref or {}).get("kind", "")) == "printf_positional"
        )
        stats_extra["printf_placeholders"] += printf_count
        stats_extra["uppercase_float_placeholders"] += (
            count_uppercase_float_placeholders(tagger.registry)
        )
        stats_extra["positional_placeholders"] += positional_count
        stats_extra["xliff_g_placeholders"] += xliff_g_count
        if tagger.has_inline_markup:
            stats_extra["inline_markup_nodes"] += 1
        comment = _developer_comment(item.element)
        if comment:
            stats_extra["nodes_with_developer_comment"] += 1

        source_value = scan.value_text(span)
        node_type = {
            "string": "android_string",
            "string-array": "android_array_item",
            "plurals": "android_plural_item",
        }[item.resource_type]

        node_order += 1
        nodes.append(
            ExtractedNodeData(
                order_index=node_order,
                node_type=node_type,
                story_kind=node_type,
                part_name=filename,
                structural_path=item.structural_path,
                breadcrumb=f"{filename} / {item.structural_path}",
                locator_json={
                    "kind": "android_resource",
                    "resource_type": item.resource_type,
                    "resource_name": item.name,
                    "product": item.product,
                    "quantity": item.quantity,
                    "item_index": item.item_index,
                    "structural_key": item.structural_path,
                    "formatted": item.formatted,
                    "translatable": True,
                    "developer_comment": comment,
                    "attributes": _attr_local_map(item.element),
                    "value_length": len(source_value),
                    # Import-time content digest: export proves the skeleton value was not
                    # changed between import and export (skeleton-tampering refusal).
                    "source_value_sha256": hashlib.sha256(
                        source_value.encode("utf-8")
                    ).hexdigest(),
                    "has_inline_markup": bool(
                        tagger.has_inline_markup or tagger.unknown_inline
                    ),
                    "unknown_inline_elements": sorted(set(tagger.unknown_inline)),
                    "printf_placeholders": printf_count,
                    "xliff_g_placeholders": xliff_g_count,
                    "leading_ws": leading_ws,
                    "trailing_ws": trailing_ws,
                    "glue_plan": glue_plan,
                    "tag_registry": serialize_tag_registry(tagger.registry),
                    # Every Android resource unit has a unique structural identity, so the
                    # 101% context hash is disambiguated by it (plural variants in
                    # particular must never look like the same segment).
                    "context_key": item.structural_path,
                },
                translatable=True,
                segments=segments,
            )
        )

    stats_extra["translatable_items"] = translatable_nodes
    stats_extra["empty_values"] = skipped_empty

    unknown_count = doc.counts.get("unknown_resource_elements", 0)
    if unknown_count:
        samples = [
            entry.get("element")
            for entry in doc.unsupported[:MAX_UNKNOWN_ELEMENT_SAMPLES]
        ]
        warnings.append(
            {
                "code": "android.unknown_resource_types_preserved",
                "part_name": filename,
                "message": (
                    f"{unknown_count} resource element(s) of unsupported types "
                    f"({', '.join(sorted({str(s) for s in samples if s}))}) were preserved "
                    "untouched and are NOT translatable in this workflow. They are reported "
                    "explicitly instead of being flattened into prose."
                ),
            }
        )
    if doc.counts.get("protected_items"):
        warnings.append(
            {
                "code": "android.non_translatable_preserved",
                "part_name": filename,
                "message": (
                    f"{doc.counts['protected_items']} resource item(s) are marked "
                    'translatable="false" or are resource references (@string/…, ?attr/…); '
                    "they are preserved byte-for-byte and never exported to other locales."
                ),
            }
        )
    if doc.counts.get("string_resources_without_other_plural"):
        warnings.append(
            {
                "code": "android.plurals_missing_other",
                "part_name": filename,
                "message": (
                    f"{doc.counts['string_resources_without_other_plural']} <plurals> "
                    "resource(s) declare no 'other' quantity. Android requires 'other' for "
                    "every locale; add it before release."
                ),
            }
        )
    if skipped_empty:
        warnings.append(
            {
                "code": "android.empty_values_skipped",
                "part_name": filename,
                "message": (
                    f"{skipped_empty} resource item(s) have empty values and were skipped "
                    "(nothing translatable). Their bytes are preserved on export."
                ),
            }
        )
    if doc.counts.get("formatted_false_items"):
        warnings.append(
            {
                "code": "android.formatted_false_values",
                "part_name": filename,
                "message": (
                    f"{doc.counts['formatted_false_items']} resource item(s) declare "
                    'formatted="false": their "%" characters are literal text and are not '
                    "protected as placeholders."
                ),
            }
        )

    if stats_extra["uppercase_float_placeholders"]:
        warnings.append(
            {
                "code": "android.uppercase_float_conversion_preserved",
                "part_name": filename,
                "message": (
                    f"{stats_extra['uppercase_float_placeholders']} format placeholder(s) use "
                    "the uppercase '%F' conversion. It is protected and re-emitted verbatim, "
                    "but java.util.Formatter defines only the lowercase '%f', so aapt2/Java "
                    "will reject it at build/run time; rewrite it as '%f' in the source if the "
                    "value really is a decimal float."
                ),
            }
        )

    if not any(node.translatable for node in nodes):
        raise CatDomainError(
            DiagnosticErrorCode.DOCUMENT_NO_TRANSLATABLE_CONTENT,
            (
                f"Android resource file '{filename}' contains no translatable string "
                "resources (only protected/empty values or unsupported resource types)."
            ),
            stage=ProcessingStage.SEGMENT_EXTRACT,
            http_status=422,
            recovery_hint=(
                "Confirm the file contains <string>, <string-array> or <plurals> entries with "
                'translatable text (translatable="false" values are intentionally skipped).'
            ),
            diagnostics={"filename": filename, "format": "android_resources"},
        )

    result = finalize_parsed_document(detected=detected, nodes=nodes, warnings=warnings)
    result.stats["android_resources"] = stats_extra
    return result


__all__ = ["parse_android_resources_document", "verify_value_span"]
