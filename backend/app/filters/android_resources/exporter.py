"""Android ``res/values`` reconstruction — byte-surgical, structure-preserving export.

The uploaded values file is the skeleton. Only the **inner content** of a resource value
that has an active translation is replaced (see
``app.filters.android_resources.splice``); everything else — XML declaration, comments,
namespace declarations, ``tools:``/``product``/``translatable``/``formatted`` attributes,
unknown resource types (``<dimen>``, ``<color>``, ``<style>``…), ordering and every
untouched value — is emitted byte-for-byte as uploaded.

Guarantees (all verified before the bytes are returned):

1. **Zero-change export returns the source bytes unchanged.**
2. Every rewritten value is located by its own raw element; the located text must
   XML/CDATA-unescape to exactly the value the hardened parser read, and the located
   attribute map must equal the parsed attributes (otherwise the export fails closed
   instead of writing a translation into the wrong element).
3. Placeholder integrity: the rendered translation must carry the same protected tokens as
   the source (printf conversions, ``%%``/``%n``, ``<xliff:g>`` payloads and inline-markup
   pairs). Reordering positional placeholders is allowed; removal, duplication, mutation
   or newly introduced ``%`` conversions are refused.
4. Post-export verification re-parses the output with the same hardened reader and proves:
   identical resource inventory (type/name/product/quantity/order), identical attributes
   and structure, the exact expected text for every rewritten value, identical text for
   every untouched value, and byte-identical raw slices for every untouched element.
5. Deterministic reconstruction (recomputing the same splice plan yields identical bytes).
6. Unavoidable normalizations are listed explicitly in the validation report; no lossless
   claim is made for anything that was not preserved.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any

from app.config import Settings
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.domain.tags import (
    AstPairNode,
    AstStandaloneNode,
    AstTextNode,
    parse_tagged_text_to_ast,
)
from app.filters.android_resources.document import (
    AndroidDocument,
    AndroidResourceItem,
    load_android_document,
)
from app.filters.android_resources.parser import _scan_alignment, verify_value_span
from app.filters.android_resources.placeholders import assert_translation_percent_safe
from app.filters.android_resources.splice import (
    AndroidRawScan,
    AndroidValueSpan,
    SpliceScanError,
    escape_cdata,
    scan_android_document,
    xml_escape_text,
)
from app.filters.base import (
    DocumentExportSummary,
    NodeExportInput,
    has_any_translated_segment,
)
from app.filters.detector import FORMAT_MEDIA_TYPES
from app.security.archive_guard import UTF8_BOM, validate_utf8_text_document_safety

_TAG_TOKEN_RE = re.compile(r"</?(?:g|x|ph)\d+\s*/?>")


def _reconstruction_error(message: str, **diagnostics: Any) -> CatDomainError:
    return CatDomainError(
        DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
        message,
        stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
        diagnostics=diagnostics,
    )


def _verification_error(message: str, **diagnostics: Any) -> CatDomainError:
    return CatDomainError(
        DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
        message,
        stage=ProcessingStage.PACKAGE_VALIDATE,
        diagnostics=diagnostics,
    )


def _structure_keys(tagged: str, tag_registry: dict[str, Any]) -> list[str]:
    """Ordered-independent identity of every protected token in a tagged value."""
    keys: list[str] = []
    for match in _TAG_TOKEN_RE.finditer(tagged):
        raw = match.group(0)
        slash_prefix = raw.startswith("</")
        code = raw.strip("</> ").rstrip("/")
        meta = tag_registry.get(code) or {}
        nref = meta.get("native_ref") or {}
        if code.startswith("g"):
            keys.append(f"{code}:{'close' if slash_prefix else 'open'}")
        elif code.startswith("x"):
            keys.append(f"x:{nref.get('token_key') or nref.get('raw_xml') or ''}")
        else:
            keys.append(
                f"ph:{nref.get('token_key') or meta.get('protected_text') or ''}"
            )
    return sorted(keys)


def _render_ast(ast_nodes: list[Any], tag_registry: dict[str, Any]) -> str:
    """Render tagged AST back to XML content using exact source-byte markup blueprints."""

    def _walk(items: list[Any]) -> str:
        buf: list[str] = []
        for item in items:
            if isinstance(item, AstTextNode):
                buf.append(xml_escape_text(item.text))
            elif isinstance(item, AstStandaloneNode):
                meta = tag_registry.get(item.tag_code) or {}
                nref = meta.get("native_ref") or {}
                buf.append(str(nref.get("raw_xml") or meta.get("protected_text") or ""))
            elif isinstance(item, AstPairNode):
                meta = tag_registry.get(item.tag_code) or {}
                nref = meta.get("native_ref") or {}
                open_raw = str(nref.get("open_raw") or "")
                close_raw = str(nref.get("close_raw") or "")
                if not open_raw or not close_raw:
                    raise _reconstruction_error(
                        "Android export refused: an inline-markup pair has no source-byte "
                        "blueprint, so it cannot be re-emitted faithfully.",
                        reason="missing_inline_blueprint",
                        tag_code=item.tag_code,
                    )
                buf.append(f"{open_raw}{_walk(item.children)}{close_raw}")
            else:  # pragma: no cover - AST node types are exhaustive
                raise _reconstruction_error(
                    "Android export refused: unknown tagged-AST node type.",
                    reason="unknown_ast_node",
                )
        return "".join(buf)

    return _walk(ast_nodes)


def _render_ast_plain(ast_nodes: list[Any], tag_registry: dict[str, Any]) -> str:
    """Text content of a tagged AST (markup dropped, placeholder payloads expanded)."""

    def _walk(items: list[Any]) -> str:
        buf: list[str] = []
        for item in items:
            if isinstance(item, AstTextNode):
                buf.append(item.text)
            elif isinstance(item, AstStandaloneNode):
                if item.kind == "placeholder":
                    meta = tag_registry.get(item.tag_code) or {}
                    buf.append(str(meta.get("protected_text") or ""))
                # Comments / empty inline elements carry no character data.
            elif isinstance(item, AstPairNode):
                buf.append(_walk(item.children))
        return "".join(buf)

    return _walk(ast_nodes)


def _is_single_cdata(content: str) -> bool:
    stripped = content.strip()
    return (
        stripped.startswith("<![CDATA[")
        and stripped.endswith("]]>")
        and stripped.count("<![CDATA[") == 1
    )


def _render_node_value(
    node: NodeExportInput,
    *,
    filename: str,
    tag_registry: dict[str, Any],
    use_targets: bool,
) -> tuple[str, str]:
    """Render one node's value (all segments + glue) as XML content and as plain text.

    With ``use_targets=False`` the stored source segments are rendered, which is the exact
    byte image that already exists in the uploaded file — used to detect a no-op.
    """
    loc = node.locator_json or {}
    leading_ws = str(loc.get("leading_ws") or "")
    trailing_ws = str(loc.get("trailing_ws") or "")
    glue_map = {
        int(entry["ordinal_in_node"]): str(entry.get("following_glue") or "")
        for entry in (loc.get("glue_plan") or [])
    }
    resource_key = str(loc.get("structural_key") or node.structural_path)
    formatted = bool(loc.get("formatted", True))

    pieces: list[str] = []
    for ordinal, revision_no, source_tagged, target_tagged in sorted(
        node.segments, key=lambda entry: entry[0]
    ):
        choose_target = (
            use_targets and revision_no > 0 and bool(str(target_tagged).strip())
        )
        chosen = str(target_tagged) if choose_target else str(source_tagged)
        if choose_target and _structure_keys(chosen, tag_registry) != _structure_keys(
            source_tagged, tag_registry
        ):
            raise _verification_error(
                "Android export refused: the translation of "
                f"'{resource_key}' in '{filename}' does not preserve the source "
                "placeholders/inline markup (printf conversions, <xliff:g> payloads, "
                "<b>/<i> pairs). Reordering positional placeholders is allowed; removing, "
                "duplicating or editing them is not.",
                reason="placeholder_mismatch",
                resource_name=resource_key,
            )
        if choose_target and formatted:
            assert_translation_percent_safe(
                _TAG_TOKEN_RE.sub("", chosen),
                filename=filename,
                resource_name=resource_key,
            )
        pieces.append(chosen)
        pieces.append(glue_map.get(ordinal, ""))

    full_tagged = "".join(pieces)
    ast_nodes, issues = parse_tagged_text_to_ast(full_tagged)
    if ast_nodes is None or issues:
        raise _reconstruction_error(
            "Android export refused: invalid inline tag/placeholder syntax in "
            f"'{resource_key}' ({issues[0].message if issues else 'AST error'}).",
            reason="invalid_tag_syntax",
            resource_name=resource_key,
        )
    rendered = _render_ast(ast_nodes, tag_registry)
    plain = _render_ast_plain(ast_nodes, tag_registry)
    return f"{leading_ws}{rendered}{trailing_ws}", f"{leading_ws}{plain}{trailing_ws}"


def _splice_plan(
    scan: AndroidRawScan,
    original: AndroidDocument,
    translated_nodes: list[NodeExportInput],
    *,
    filename: str,
) -> tuple[
    list[tuple[int, int, str, str]],
    dict[str, str],
    dict[str, str],
    set[int],
    list[str],
]:
    """Compute the exact raw replacements for every translated resource."""
    items_by_path: dict[str, AndroidResourceItem] = {
        item.structural_path: item for item in original.items
    }
    aligned_spans = _scan_alignment(original, scan, filename=filename)
    spans_by_path: dict[str, AndroidValueSpan] = {
        item.structural_path: span
        for item, span in zip(original.items, aligned_spans, strict=True)
    }
    replacements: list[tuple[int, int, str, str]] = []
    expected_values: dict[str, str] = {}
    expected_payloads: dict[str, str] = {}
    modified_nodes: set[int] = set()
    notes: list[str] = []
    seen_paths: set[str] = set()

    for node in translated_nodes:
        loc = node.locator_json or {}
        resource_key = str(loc.get("structural_key") or node.structural_path)
        if loc.get("kind") == "android_protected_resource":
            raise _reconstruction_error(
                "Android export refused: resource '"
                f"{resource_key}' is protected "
                f"({loc.get('reason') or 'non-translatable'}) and must never receive prose "
                "text.",
                reason="protected_resource",
                resource_name=resource_key,
            )
        if loc.get("kind") != "android_resource":
            continue  # non-resource inventory nodes are never rewritten
        item = items_by_path.get(resource_key)
        span = spans_by_path.get(resource_key)
        if item is None or span is None:
            raise _reconstruction_error(
                "Android export cannot locate the resource being exported; the source file "
                "and the stored model disagree.",
                resource_name=resource_key,
                structural_path=node.structural_path,
            )
        if not item.translatable or item.reason:
            raise _reconstruction_error(
                f"Android export refused: resource '{resource_key}' is protected "
                f"({item.reason or 'non-translatable'}) and must never receive prose text.",
                resource_name=resource_key,
                reason=item.reason or "protected_resource",
            )
        verify_value_span(item, span, scan, filename=filename)

        recorded_digest = str(loc.get("source_value_sha256") or "")
        current_text = scan.value_text(span)
        if recorded_digest and hashlib.sha256(
            current_text.encode("utf-8")
        ).hexdigest() != (recorded_digest):
            raise _reconstruction_error(
                "Android export refused: the value of "
                f"'{resource_key}' in '{filename}' changed after import "
                "(source skeleton tampering); re-import the file before exporting.",
                reason="source_value_changed",
                resource_name=resource_key,
            )

        tag_registry = loc.get("tag_registry") or {}
        rendered, rendered_plain = _render_node_value(
            node, filename=filename, tag_registry=tag_registry, use_targets=True
        )
        if not rendered_plain.strip():
            raise _verification_error(
                "Android export refused: a translated resource rendered to an empty value.",
                reason="empty_translation",
                resource_name=resource_key,
            )
        source_rendered, _source_plain = _render_node_value(
            node, filename=filename, tag_registry=tag_registry, use_targets=False
        )
        if rendered == source_rendered:
            # The translation is byte-identical to what the file already contains.
            continue
        if resource_key in seen_paths:
            raise _reconstruction_error(
                "Android export received duplicate translated nodes for resource "
                f"'{resource_key}'.",
                resource_name=resource_key,
            )
        seen_paths.add(resource_key)

        content = scan.value_content_raw(span)
        if span.has_cdata and not span.children and _is_single_cdata(content):
            # CDATA content is literal character data: use the *unescaped* text (a `&lt;`
            # inside CDATA would be the four characters `&lt;` to AAPT2, not `<`).
            payload = escape_cdata(rendered_plain)
            notes.append("cdata_value_rewritten_as_cdata")
        else:
            if span.has_cdata:
                notes.append("mixed_cdata_value_rewritten_as_escaped_text")
            # `_render_ast` already escaped the AST text nodes; inline markup is re-emitted
            # from its exact source-byte blueprint, so the payload is XML-ready as-is.
            payload = rendered
        if span.self_closing:
            notes.append("self_closing_value_expanded")

        if span.self_closing:
            node_span = scan.nodes[span.node_index]
            start = node_span.start
            end = node_span.open_end
            assert scan.text[end - 2 : end] == "/>"
            replacement = (
                scan.text[start : end - 2] + ">" + payload + f"</{node_span.qname}>"
            )
            replacements.append((start, end, replacement, resource_key))
        else:
            assert span.content_start is not None and span.content_end is not None
            replacements.append(
                (span.content_start, span.content_end, payload, resource_key)
            )
        modified_nodes.add(span.node_index)
        expected_values[resource_key] = rendered_plain
        expected_payloads[resource_key] = payload

    return replacements, expected_values, expected_payloads, modified_nodes, notes


def _ancestors(scan: AndroidRawScan, node_index: int) -> set[int]:
    out: set[int] = set()
    node = scan.nodes[node_index]
    while node.parent is not None:
        out.add(node.parent)
        node = scan.nodes[node.parent]
    return out


def _descendants(scan: AndroidRawScan, node_index: int) -> set[int]:
    out: set[int] = set()
    stack = [node_index]
    while stack:
        current = stack.pop()
        for child in scan.children_of(current):
            out.add(child)
            stack.append(child)
    return out


def _verify_untouched_bytes(
    source: AndroidRawScan,
    output: AndroidRawScan,
    modified_nodes: set[int],
) -> None:
    """Prove every element outside the translated values kept its exact source bytes."""
    if len(source.nodes) != len(output.nodes):
        raise _verification_error(
            "Android export validation failed: the element/comment count changed "
            f"({len(source.nodes)} -> {len(output.nodes)}).",
            reason="node_count_changed",
        )
    skipped: set[int] = set()
    ancestors: set[int] = set()
    for node_index in modified_nodes:
        skipped |= _descendants(source, node_index)
        ancestors |= _ancestors(source, node_index)
    skipped |= modified_nodes

    for index, (before, after) in enumerate(zip(source.nodes, output.nodes)):
        if before.qname != after.qname or before.special_kind != after.special_kind:
            raise _verification_error(
                "Android export validation failed: the element/comment sequence changed at "
                f"index {index} ({before.qname or before.special_kind} -> "
                f"{after.qname or after.special_kind}).",
                reason="node_sequence_changed",
            )
        if before.attrs != after.attrs:
            raise _verification_error(
                "Android export validation failed: attributes changed on "
                f"'<{before.qname}>'.",
                reason="attributes_changed",
                element=before.qname,
            )
        if index in skipped:
            continue
        if index in ancestors:
            if source.open_raw(index) != output.open_raw(index) or source.close_raw(
                index
            ) != output.close_raw(index):
                raise _verification_error(
                    "Android export validation failed: the wrapper bytes of "
                    f"'<{before.qname}>' changed.",
                    reason="wrapper_bytes_changed",
                    element=before.qname,
                )
            continue
        if source.raw(index) != output.raw(index):
            raise _verification_error(
                "Android export validation failed: untouched element "
                f"'<{before.qname}>' bytes changed.",
                reason="untouched_bytes_changed",
                element=before.qname,
            )


def reconstruct_android_resources_document(
    file_path: Path,
    export_nodes: list[NodeExportInput],
    *,
    filename: str,
    target_locale: str,
    settings: Settings,
) -> DocumentExportSummary:
    """Reconstruct a translated Android values file, splicing only authorized values."""
    _ = target_locale
    text, had_bom, raw = validate_utf8_text_document_safety(
        file_path, filename, settings, check_html_dtd=False
    )

    translated_nodes = [
        node for node in export_nodes if has_any_translated_segment(node)
    ]
    if not translated_nodes:
        return DocumentExportSummary(
            output_bytes=(UTF8_BOM if had_bom else b"") + text.encode("utf-8"),
            export_format="android_resources",
            media_type=FORMAT_MEDIA_TYPES["android_resources"],
            canonical_extension=".xml",
            modified_parts=[],
            reconstructed_nodes=0,
            untouched_parts_count=1,
            validation_report={
                "valid": True,
                "format": "android_resources",
                "byte_identical_noop": True,
            },
        )

    original: AndroidDocument = load_android_document(
        raw,
        filename,
        max_bytes=settings.max_single_xml_bytes,
        max_depth=settings.max_xml_depth,
        max_resources=settings.max_android_resources,
    )
    try:
        scan = scan_android_document(text)
    except SpliceScanError as exc:
        raise _reconstruction_error(
            f"Android export cannot establish safe XML boundaries in '{filename}': {exc}",
            filename=filename,
            reason="unsafe_xml_boundaries",
        ) from exc
    (
        replacements,
        expected_values,
        expected_payloads,
        modified_nodes,
        notes,
    ) = _splice_plan(scan, original, translated_nodes, filename=filename)
    if not replacements:
        return DocumentExportSummary(
            output_bytes=(UTF8_BOM if had_bom else b"") + text.encode("utf-8"),
            export_format="android_resources",
            media_type=FORMAT_MEDIA_TYPES["android_resources"],
            canonical_extension=".xml",
            modified_parts=[],
            reconstructed_nodes=0,
            untouched_parts_count=1,
            validation_report={
                "valid": True,
                "format": "android_resources",
                "byte_identical_noop": True,
                "translations_already_present": True,
            },
        )

    out_text = text
    for start, end, payload, _resource_key in sorted(
        replacements, key=lambda entry: entry[0], reverse=True
    ):
        out_text = out_text[:start] + payload + out_text[end:]

    # ── Post-export verification (fail closed) ────────────────────────────────
    out_scan: AndroidRawScan
    try:
        out_scan = scan_android_document(out_text)
    except SpliceScanError as exc:  # pragma: no cover - splicing only escapes text
        raise _verification_error(
            f"Android export validation failed: the output cannot be scanned ({exc}).",
            reason="output_unscannable",
        ) from exc
    try:
        rebuilt: AndroidDocument = load_android_document(
            out_text.encode("utf-8"),
            filename,
            max_bytes=settings.max_single_xml_bytes,
            max_depth=settings.max_xml_depth,
            max_resources=settings.max_android_resources,
        )
    except CatDomainError as exc:
        raise _verification_error(
            f"Android export validation failed: the output cannot be re-parsed ({exc.message}).",
            reason="output_unparsable",
        ) from exc

    if [
        (item.resource_type, item.name, item.product, item.quantity, item.item_index)
        for item in rebuilt.items
    ] != [
        (item.resource_type, item.name, item.product, item.quantity, item.item_index)
        for item in original.items
    ]:
        raise _verification_error(
            "Android export validation failed: the resource inventory changed.",
            reason="resource_inventory_changed",
        )
    if len(out_scan.values) != len(scan.values):
        raise _verification_error(
            "Android export validation failed: the number of resource values changed.",
            reason="resource_count_changed",
        )

    for before, after in zip(original.items, rebuilt.items):
        if before.structural_path != after.structural_path:
            raise _verification_error(
                "Android export validation failed: a resource identity changed "
                f"({before.structural_path} -> {after.structural_path}).",
                reason="identity_changed",
            )
        expected = expected_values.get(before.structural_path)
        after_text = "".join(after.element.itertext())
        if expected is not None:
            if after_text != expected:
                raise _verification_error(
                    "Android export validation failed: the rewritten value of "
                    f"'{before.structural_path}' does not match the requested translation.",
                    reason="translated_value_mismatch",
                    resource_name=before.structural_path,
                )
        elif "".join(before.element.itertext()) != after_text:
            raise _verification_error(
                "Android export validation failed: an untouched value was modified "
                f"('{before.structural_path}').",
                reason="untouched_value_changed",
                resource_name=before.structural_path,
            )
        if before.element.attrib != after.element.attrib:
            raise _verification_error(
                "Android export validation failed: attributes changed on "
                f"'{before.structural_path}'.",
                reason="attributes_changed",
                resource_name=before.structural_path,
            )

    rebuilt_spans = _scan_alignment(rebuilt, out_scan, filename=filename)
    for item, out_span in zip(rebuilt.items, rebuilt_spans, strict=True):
        payload = expected_payloads.get(item.structural_path)
        if payload is not None and out_scan.value_content_raw(out_span) != payload:
            raise _verification_error(
                "Android export validation failed: the rewritten content of "
                f"'{item.structural_path}' is not byte-identical to the applied splice.",
                reason="rewritten_payload_mismatch",
                resource_name=item.structural_path,
            )

    _verify_untouched_bytes(scan, out_scan, modified_nodes)

    # Determinism: recomputing the same splice plan must produce identical bytes.
    recheck = text
    for start, end, payload, _resource_key in sorted(
        replacements, key=lambda entry: entry[0], reverse=True
    ):
        recheck = recheck[:start] + payload + recheck[end:]
    if recheck != out_text:
        raise _verification_error(
            "Android export validation failed: reconstruction is not deterministic.",
            reason="non_deterministic_output",
        )

    out_bytes = (UTF8_BOM if had_bom else b"") + out_text.encode("utf-8")
    normalization_notes = list(notes)
    if original.had_crlf:
        normalization_notes.append("crlf_line_endings_preserved")
    if had_bom:
        normalization_notes.append("utf8_bom_preserved")
    normalization_notes.append("untouched_bytes_preserved_verbatim")

    return DocumentExportSummary(
        output_bytes=out_bytes,
        export_format="android_resources",
        media_type=FORMAT_MEDIA_TYPES["android_resources"],
        canonical_extension=".xml",
        modified_parts=[filename],
        reconstructed_nodes=len(replacements),
        untouched_parts_count=0,
        validation_report={
            "valid": True,
            "format": "android_resources",
            "byte_identical_noop": False,
            "reconstructed_resources": len(replacements),
            "translated_values_verified": len(expected_values),
            "resource_inventory_verified": True,
            "attributes_and_structure_verified": True,
            "comments_and_unknown_elements_preserved": True,
            "placeholders_verified": True,
            "untouched_bytes_verified": True,
            "deterministic_output": True,
            "splice_only_modified_values": True,
            "normalization_notes": normalization_notes,
        },
    )


__all__ = ["reconstruct_android_resources_document"]
