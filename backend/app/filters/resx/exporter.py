"""`.NET` RESX reconstruction — byte-surgical, structure-preserving export.

The uploaded `.resx` is the skeleton. Only the text of ``<value>`` elements belonging to
resources with an active translation is replaced, by splicing an escaped string into the
**original bytes** (see `app.filters.resx.splice`). Everything else — XML declaration,
``<resheader>`` blocks, indentation, attribute order/quoting, comments, typed resources,
serialized objects, MIME/base64 payloads and untouched values — is emitted
byte-for-byte as uploaded.

Guarantees (all verified before the bytes are returned):

1. **Zero-change export returns the source bytes unchanged.**
2. Every rewritten value is located by its own ``<data name="…">`` element; the located
   raw span must XML-unescape to exactly the value the hardened parser read (otherwise
   the export fails closed rather than writing a translation into the wrong place).
3. Placeholder integrity: the rendered translation must carry the same protected
   composite-format tokens (``{0,-10:N2}``, ``{{`` …) as the source; reordering is allowed,
   removal/duplication/corruption is refused.
4. Post-export verification re-parses the output with the same hardened reader and proves:
   identical resource inventory (names, order, attributes, comments, typed resources),
   identical values for every untouched resource, exact expected value for every
   rewritten one, and deterministic reconstruction (recomputed output is identical).
5. Unavoidable normalizations are reported explicitly in the validation report; no
   lossless claim is made for anything that was not preserved.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from app.config import Settings
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.domain.tags import parse_tagged_text_to_ast
from app.filters.base import (
    DocumentExportSummary,
    NodeExportInput,
    has_any_translated_segment,
)
from app.filters.detector import FORMAT_MEDIA_TYPES
from app.filters.json_filter.exporter import _render_json_value_from_ast
from app.filters.resx.document import (
    ResxDocument,
    ResxResource,
    check_resx_encoding,
    load_resx_document,
)
from app.filters.resx.splice import (
    SpliceScanError,
    ValueSpan,
    scan_value_spans,
    xml_escape_text,
    xml_unescape,
)
from app.security.archive_guard import UTF8_BOM, validate_utf8_text_document_safety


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


def _protected_tokens(tagged: str, tag_registry: dict[str, Any]) -> list[str]:
    """Protected token identities (compared by text so reordering stays legal)."""
    ast, issues = parse_tagged_text_to_ast(tagged)
    if ast is None or issues:
        return ["<unparsable>"]
    tokens: list[str] = []

    def _walk(items: list[Any]) -> None:
        for item in items:
            code = getattr(item, "tag_code", None)
            if code:
                meta = (tag_registry or {}).get(str(code)) or {}
                tokens.append(
                    str(meta.get("protected_text") or meta.get("display_label") or code)
                )
            children = getattr(item, "children", None)
            if children:
                _walk(list(children))

    _walk(ast)
    return sorted(tokens)


def _resource_signature(resource: ResxResource) -> tuple[Any, ...]:
    """Everything about a resource that must survive export except its value text."""
    return (
        resource.name,
        resource.index,
        resource.typed,
        resource.typed_reason,
        resource.xml_space,
        tuple(sorted((str(k), str(v)) for k, v in resource.element.attrib.items())),
        resource.comment_text,
        len(resource.element),
    )


def locate_resource_spans(raw_text: str, *, filename: str) -> list[ValueSpan]:
    """Locate `<data>`/`<value>` spans, failing closed on unsafe XML boundaries.

    ``scan_value_spans`` is comment-aware (fake `<data>`/`<value>` text inside comments is
    never located). When the raw text contains an unterminated comment/CDATA/PI/DOCTYPE the
    scanner cannot prove safe boundaries; that is surfaced as a domain export error instead
    of a crash, so no bytes are ever spliced into an ambiguous document.
    """
    try:
        return scan_value_spans(raw_text)
    except SpliceScanError as exc:
        raise _reconstruction_error(
            f"RESX export cannot establish safe XML boundaries in '{filename}': {exc}",
            filename=filename,
            reason="unsafe_xml_boundaries",
        ) from exc


def _splice_value(raw: str, span: ValueSpan, new_value: str, *, resource_name: str) -> str:
    if not span.has_value:
        raise _reconstruction_error(
            f"RESX export cannot locate the <value> element of resource '{resource_name}'.",
            resource_name=resource_name,
        )
    assert span.value_text_start is not None and span.value_text_end is not None
    return (
        raw[: span.value_text_start]
        + xml_escape_text(new_value)
        + raw[span.value_text_end :]
    )


def reconstruct_resx_document(
    file_path: Path,
    export_nodes: list[NodeExportInput],
    *,
    filename: str,
    target_locale: str,
    settings: Settings,
) -> DocumentExportSummary:
    """Reconstruct a translated .resx file, splicing only intended values."""
    _ = target_locale
    raw_bytes = file_path.read_bytes()
    check_resx_encoding(raw_bytes, filename)
    raw_text, had_bom, raw_bytes = validate_utf8_text_document_safety(
        file_path, filename, settings, check_html_dtd=False
    )

    translated_nodes = [nd for nd in export_nodes if has_any_translated_segment(nd)]
    if not translated_nodes:
        return DocumentExportSummary(
            output_bytes=raw_bytes,
            export_format="resx",
            media_type=FORMAT_MEDIA_TYPES["resx"],
            canonical_extension=".resx",
            modified_parts=[],
            reconstructed_nodes=0,
            untouched_parts_count=1,
            validation_report={
                "valid": True,
                "format": "resx",
                "byte_identical_noop": True,
            },
        )

    original: ResxDocument = load_resx_document(
        raw_bytes,
        filename,
        max_bytes=settings.max_single_xml_bytes,
        max_depth=settings.max_xml_depth,
        max_resources=settings.max_resx_resources,
    )
    resources_by_name = {r.name: r for r in original.resources}
    spans = locate_resource_spans(raw_text, filename=filename)
    if len(spans) != len(original.resources):
        raise _reconstruction_error(
            "RESX export located a different number of <data> elements in the raw file "
            f"({len(spans)}) than the parser read ({len(original.resources)}); refusing to "
            "splice values without provable alignment.",
            located=len(spans),
            parsed=len(original.resources),
        )
    spans_by_name: dict[str, ValueSpan] = {}
    for span in spans:
        if span.name in spans_by_name:
            raise _reconstruction_error(
                f"RESX export found duplicate <data name=\"{span.name}\"> spans; duplicate "
                "resource keys are rejected at import, so the file changed underneath.",
                resource_name=span.name,
            )
        spans_by_name[span.name] = span

    expected_values: dict[str, str] = {}
    splice_points: list[tuple[ValueSpan, str, str]] = []
    already_present = 0
    seen_names: set[str] = set()

    for nd in translated_nodes:
        loc = nd.locator_json or {}
        if loc.get("kind") != "resx_resource":
            continue  # typed-resource inventory nodes are never rewritten
        name = str(loc.get("resource_name") or "")
        resource = resources_by_name.get(name)
        span = spans_by_name.get(name)
        if resource is None or span is None:
            raise _reconstruction_error(
                "RESX export cannot locate the resource being exported; the source file "
                "and the stored model disagree.",
                resource_name=name,
                structural_path=nd.structural_path,
            )
        if resource.typed:
            raise _reconstruction_error(
                f"RESX export refused: resource '{name}' is a typed/serialized resource and "
                "must never receive prose text.",
                resource_name=name,
                typed_reason=resource.typed_reason,
            )
        if span.has_cdata or span.has_child_elements:
            raise _reconstruction_error(
                f"RESX export cannot safely splice the value of resource '{name}' "
                "(CDATA section or child elements inside <value>).",
                resource_name=name,
                has_cdata=span.has_cdata,
                has_child_elements=span.has_child_elements,
            )

        # Prove the located span really is this resource's value before touching it.
        assert span.value_text_start is not None and span.value_text_end is not None
        located_text = xml_unescape(raw_text[span.value_text_start : span.value_text_end])
        if located_text != resource.value_text:
            raise _reconstruction_error(
                f"RESX export refused: the located <value> span of resource '{name}' does "
                "not match the parsed value (entity/CDATA or structural drift).",
                resource_name=name,
                reason="value_span_mismatch",
            )

        rendered = _render_json_value_from_ast(nd)
        tag_registry = loc.get("tag_registry") or {}
        for _ord, rev_no, src_tagged, tgt_tagged in nd.segments:
            if rev_no <= 0 or not str(tgt_tagged).strip():
                continue
            if _protected_tokens(tgt_tagged, tag_registry) != _protected_tokens(
                src_tagged, tag_registry
            ):
                raise _verification_error(
                    "RESX export refused: the translation does not preserve the source "
                    "composite-format placeholders (e.g. {0}, {0,-10:N2}, {{, }}).",
                    reason="placeholder_mismatch",
                    resource_name=name,
                )
        if not rendered.strip():
            raise _verification_error(
                "RESX export refused: a translated resource rendered to an empty value.",
                reason="empty_translation",
                resource_name=name,
            )
        if rendered == resource.value_text:
            # Translation equals the value already in the file: nothing to splice.
            already_present += 1
            continue
        if name in seen_names:
            raise _reconstruction_error(
                f"RESX export received duplicate translated nodes for resource '{name}'.",
                resource_name=name,
            )
        seen_names.add(name)
        splice_points.append((span, rendered, name))
        expected_values[name] = rendered

    if not splice_points:
        # All supplied translations already match the file contents: true no-op.
        return DocumentExportSummary(
            output_bytes=raw_bytes,
            export_format="resx",
            media_type=FORMAT_MEDIA_TYPES["resx"],
            canonical_extension=".resx",
            modified_parts=[],
            reconstructed_nodes=0,
            untouched_parts_count=1,
            validation_report={
                "valid": True,
                "format": "resx",
                "byte_identical_noop": True,
                "translations_already_present": already_present,
            },
        )

    # Splice from the end of the document backwards so earlier offsets stay valid.
    out_text = raw_text
    for span, rendered, name in sorted(splice_points, key=lambda item: item[0].data_start, reverse=True):
        out_text = _splice_value(out_text, span, rendered, resource_name=name)

    # ── Post-export verification (fail closed) ────────────────────────────────
    rebuilt: ResxDocument = load_resx_document(
        out_text.encode("utf-8"),
        filename,
        max_bytes=settings.max_single_xml_bytes,
        max_depth=settings.max_xml_depth,
        max_resources=settings.max_resx_resources,
    )
    if len(rebuilt.resources) != len(original.resources):
        raise _verification_error(
            "RESX export validation failed: resource count changed "
            f"({len(original.resources)} -> {len(rebuilt.resources)}).",
            reason="resource_count_changed",
        )
    for before, after in zip(original.resources, rebuilt.resources):
        if _resource_signature(before) != _resource_signature(after):
            raise _verification_error(
                "RESX export validation failed: the structure/metadata of resource "
                f"'{before.name}' changed.",
                reason="resource_structure_changed",
                resource_name=before.name,
            )
        expected = expected_values.get(before.name)
        if expected is not None:
            if after.value_text != expected:
                raise _verification_error(
                    "RESX export validation failed: the rewritten value of resource "
                    f"'{before.name}' does not match the requested translation.",
                    reason="translated_value_mismatch",
                    resource_name=before.name,
                )
        elif before.value_text != after.value_text:
            raise _verification_error(
                "RESX export validation failed: an untouched resource value was modified "
                f"('{before.name}').",
                reason="untouched_value_changed",
                resource_name=before.name,
            )

    # Determinism: recomputing the splice from the original bytes must be identical.
    recheck = raw_text
    for span, rendered, name in sorted(splice_points, key=lambda item: item[0].data_start, reverse=True):
        recheck = _splice_value(recheck, span, rendered, resource_name=name)
    if recheck != out_text:
        raise _verification_error(
            "RESX export validation failed: reconstruction is not deterministic.",
            reason="non_deterministic_output",
        )

    out_bytes = (UTF8_BOM if had_bom else b"") + out_text.encode("utf-8")
    normalization_notes: list[str] = []
    if original.had_crlf:
        normalization_notes.append("crlf_line_endings_preserved")
    if had_bom:
        normalization_notes.append("utf8_bom_preserved")
    normalization_notes.append("untouched_bytes_preserved_verbatim")

    return DocumentExportSummary(
        output_bytes=out_bytes,
        export_format="resx",
        media_type=FORMAT_MEDIA_TYPES["resx"],
        canonical_extension=".resx",
        modified_parts=[filename],
        reconstructed_nodes=len(splice_points),
        untouched_parts_count=0,
        validation_report={
            "valid": True,
            "format": "resx",
            "byte_identical_noop": False,
            "reconstructed_keys": len(splice_points),
            "translated_values_verified": len(expected_values),
            "resource_structure_verified": True,
            "typed_resources_preserved": True,
            "comments_and_metadata_preserved": True,
            "placeholders_verified": True,
            "deterministic_output": True,
            "splice_only_modified_values": True,
            "normalization_notes": normalization_notes,
        },
    )


__all__ = ["reconstruct_resx_document"]
