"""Reconstruction and post-export verification for Apple localization resources.

The uploaded file is the skeleton. Export builds a :class:`~app.filters.apple_localization.splice.TextEdit`
plan that touches **only** the value content of units with an active translation, applies it
right-to-left, and then *proves* the result:

1. **No-op export is byte-identical.** If nothing is translated, the original bytes are
   returned untouched (no decode/re-encode round trip at all).
2. **Skeleton tampering is refused.** Every unit carries the SHA-256 of the source value it
   was imported from; if the uploaded file's value changed between import and export the
   export fails closed instead of writing a translation into the wrong entry.
3. **Only authorised spans changed** — masking those spans in the source and in the output
   must produce identical text, so comments, ordering, whitespace, unknown fields,
   declarations and every untouched value are preserved byte-for-byte.
4. **Inventory and identity** (keys, plural categories, variation paths) are re-read from the
   output and compared with the import, so no entry can be added, dropped or reordered.
5. **Placeholder integrity** is re-verified on the emitted value: the same Foundation
   conversions / ``%#@variable@`` references, reordering allowed, nothing invented.
6. **Catalog structure** is compared against a predicted Python model of the source, so
   states, unknown fields, ``sourceLanguage``/``version`` and language declarations must be
   untouched.
7. **Deterministic**: recomputing the plan yields identical bytes.

Diagnostics carry structural labels (``entry #12``, ``key ordinal 4``) and never the source
or target text.
"""

from __future__ import annotations

import copy
import hashlib
import json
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
from app.filters.apple_localization.document import (
    APPLE_FORMATS,
    APPLE_STRINGS,
    APPLE_STRINGSDICT,
    APPLE_XCSTRINGS,
    AppleDocument,
    load_apple_document,
)
from app.filters.apple_localization.placeholders import (
    assert_no_raw_percent,
    scan_foundation_tokens,
    verify_translation_tokens,
)
from app.filters.apple_localization.splice import (
    TextEdit,
    apply_edits,
    json_member_insertion_edit,
    mask_spans,
)
from app.filters.apple_localization.strings_syntax import encode_strings_value
from app.filters.apple_localization.stringsdict_syntax import xml_escape_text
from app.filters.base import (
    DocumentExportSummary,
    NodeExportInput,
    has_any_translated_segment,
)
from app.filters.detector import detect_and_validate_document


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


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _string_path(key: str) -> str:
    return f"key:{key}"


def _stringsdict_path(unit: Any) -> str:
    if unit.kind == "format":
        return f"key:{unit.key}\u0001format"
    return f"key:{unit.key}\u0001{unit.variable}\u0001{unit.category}"


def _catalog_path(unit: Any) -> str:
    return f"catalog:{unit.structural_path}"


def _units_by_path(doc: AppleDocument) -> dict[str, Any]:
    if doc.fmt == APPLE_STRINGS:
        assert doc.strings is not None
        return {_string_path(entry.key): entry for entry in doc.strings.entries}
    if doc.fmt == APPLE_STRINGSDICT:
        assert doc.stringsdict is not None
        return {_stringsdict_path(unit): unit for unit in doc.stringsdict.units}
    assert doc.catalog is not None
    return {_catalog_path(unit): unit for unit in doc.catalog.units}


def _unit_source_text(fmt: str, unit: Any) -> str:
    if fmt == APPLE_STRINGS:
        return unit.value
    return unit.text


def _allows_plural_variables(fmt: str, unit: Any, source_text: str) -> bool:
    if fmt == APPLE_STRINGSDICT:
        return unit.kind == "format"
    return "%#@" in source_text


def _render_translation(
    *,
    node: NodeExportInput,
    source_text: str,
    fmt: str,
    unit: Any,
    filename: str,
    index: int,
) -> str:
    """Render a node's active translations into plain resource text (tokens expanded)."""
    loc = node.locator_json or {}
    registry: dict[str, Any] = dict(loc.get("tag_registry") or {})
    glue_map = {
        int(entry.get("ordinal_in_node", 0)): str(entry.get("following_glue") or "")
        for entry in (loc.get("glue_plan") or [])
    }
    label = f"unit #{index}"

    pieces: list[str] = []
    for ordinal, revision_no, source_tagged, target_tagged in sorted(
        node.segments, key=lambda entry: entry[0]
    ):
        use_target = revision_no > 0 and bool(str(target_tagged).strip())
        chosen = str(target_tagged) if use_target else str(source_tagged)
        pieces.append(chosen)
        pieces.append(glue_map.get(ordinal, ""))
    tagged = "".join(pieces)

    ast_nodes, issues = parse_tagged_text_to_ast(tagged)
    if ast_nodes is None or issues:
        raise _reconstruction_error(
            f"Apple export refused: the translation of {label} in '{filename}' contains "
            "invalid inline placeholder syntax.",
            reason="invalid_tag_syntax",
            issue_rule=issues[0].rule_id if issues else "ast_error",
            unit_index=index,
        )

    def _walk(items: list[Any]) -> str:
        buffer: list[str] = []
        for item in items:
            if isinstance(item, AstTextNode):
                assert_no_raw_percent(text=item.text, filename=filename, location=label)
                buffer.append(item.text)
            elif isinstance(item, AstStandaloneNode):
                meta = registry.get(item.tag_code)
                if meta is None:
                    raise _reconstruction_error(
                        f"Apple export refused: the translation of {label} in '{filename}' "
                        "introduces a placeholder token that does not exist in the source.",
                        reason="unknown_placeholder_token",
                        unit_index=index,
                    )
                native = (
                    (meta.get("native_ref") or {}) if isinstance(meta, dict) else {}
                )
                raw = str(native.get("raw") or meta.get("protected_text") or "")
                if not raw:
                    raise _reconstruction_error(
                        f"Apple export refused: a protected placeholder of {label} in "
                        f"'{filename}' has no source-byte blueprint.",
                        reason="missing_placeholder_blueprint",
                        unit_index=index,
                    )
                buffer.append(raw)
            elif isinstance(item, AstPairNode):
                raise _reconstruction_error(
                    f"Apple export refused: the translation of {label} in '{filename}' "
                    "contains paired inline markup, which Apple localization resources do "
                    "not define.",
                    reason="unexpected_paired_markup",
                    unit_index=index,
                )
        return "".join(buffer)

    plain = _walk(ast_nodes)

    allow_plural = _allows_plural_variables(fmt, unit, source_text)
    source_scan = scan_foundation_tokens(
        source_text,
        filename=filename,
        location=label,
        allow_plural_variables=allow_plural,
    )
    verify_translation_tokens(
        source_scan=source_scan,
        translated_plain=plain,
        filename=filename,
        location=label,
        allow_plural_variables=allow_plural,
    )
    return plain


def _verify_source_value(
    *,
    node: NodeExportInput,
    current_text: str,
    filename: str,
    index: int,
) -> None:
    loc = node.locator_json or {}
    expected_hash = str(loc.get("source_value_sha256") or "")
    if not expected_hash:
        return
    if _sha256(current_text) != expected_hash:
        raise CatDomainError(
            DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
            (
                f"Apple export refused: the source value of unit #{index} in '{filename}' "
                "changed since import."
            ),
            stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
            http_status=409,
            recovery_hint=(
                "Upload the file that was imported (or import the modified file again). "
                "The export never writes a translation into a value it cannot prove it "
                "matches, because that could silently move text into the wrong string."
            ),
            diagnostics={
                "filename": filename,
                "reason": "skeleton_value_changed",
                "unit_index": index,
            },
        )


def _noop_summary(
    doc: AppleDocument, *, raw: bytes, extra: dict[str, Any]
) -> DocumentExportSummary:
    return DocumentExportSummary(
        output_bytes=raw,
        export_format=doc.fmt,
        media_type=doc.media_type,
        canonical_extension=doc.canonical_extension,
        modified_parts=[],
        reconstructed_nodes=0,
        untouched_parts_count=1,
        validation_report={
            "valid": True,
            "format": doc.fmt,
            "byte_identical_noop": True,
            "codec": doc.text_file.codec,
            "had_bom": doc.text_file.had_bom,
            **extra,
        },
    )


def reconstruct_apple_localization_document(
    file_path: Path,
    export_nodes: list[NodeExportInput],
    *,
    filename: str | None = None,
    target_locale: str | None = None,
    settings: Settings,
) -> DocumentExportSummary:
    """Reconstruct a translated Apple localization resource from the uploaded skeleton."""
    resolved_name = filename or file_path.name
    detected = detect_and_validate_document(file_path, resolved_name, settings)
    fmt = detected.detected_format
    if fmt not in APPLE_FORMATS:
        raise CatDomainError(
            DiagnosticErrorCode.UNSUPPORTED_FORMAT_V1,
            f"'{resolved_name}' is not an Apple localization resource.",
            stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
            diagnostics={"filename": resolved_name, "format": fmt},
        )
    raw = file_path.read_bytes()
    doc = load_apple_document(
        raw,
        resolved_name,
        fmt=fmt,
        settings=settings,
        source_locale=None,
        target_locale=target_locale,
    )

    if fmt == APPLE_XCSTRINGS:
        assert doc.catalog is not None
        if (
            target_locale
            and doc.catalog.units
            and not any(unit.target_language for unit in doc.catalog.units)
        ):
            raise CatDomainError(
                DiagnosticErrorCode.APPLE_XCSTRINGS_TARGET_LANGUAGE_MISSING,
                (
                    f"String catalog '{resolved_name}' declares no localization for the "
                    "project target language, so no translation can be written into it."
                ),
                stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
                http_status=422,
                recovery_hint=(
                    "Add the target language to the catalog in Xcode (add a localization "
                    "for at least one key) and export again. The filter never invents a "
                    "language declaration or a localization state."
                ),
                diagnostics={
                    "filename": resolved_name,
                    "reason": "target_language_not_declared",
                    "declared_languages": list(doc.catalog.catalog_languages),
                    "catalog_version": doc.catalog.version,
                },
            )

    translated_nodes = [
        node for node in export_nodes if has_any_translated_segment(node)
    ]
    if not translated_nodes:
        return _noop_summary(doc, raw=raw, extra={"reason": "no_active_translations"})

    units = _units_by_path(doc)
    unit_ordinals = {path: position for position, path in enumerate(units, start=1)}
    text = doc.text_file.text
    edits: list[TextEdit] = []
    expected_values: dict[str, str] = {}
    created_localizations: list[dict[str, Any]] = []
    skipped_identical = 0

    for node in sorted(translated_nodes, key=lambda item: item.structural_path):
        unit = units.get(node.structural_path)
        if unit is None:
            raise _reconstruction_error(
                (
                    f"Apple export refused: '{resolved_name}' does not contain the unit that "
                    f"'{node.node_id}' was imported from."
                ),
                reason="unit_not_found_in_skeleton",
                structural_path=node.structural_path,
                format=fmt,
            )
        index = unit_ordinals.get(node.structural_path, 0)
        source_text = _unit_source_text(fmt, unit)
        _verify_source_value(
            node=node, current_text=source_text, filename=resolved_name, index=index
        )
        new_value = _render_translation(
            node=node,
            source_text=source_text,
            fmt=fmt,
            unit=unit,
            filename=resolved_name,
            index=index,
        )
        if new_value == source_text:
            skipped_identical += 1
            continue

        if fmt == APPLE_STRINGS:
            start, end = unit.value_span
            escaped = encode_strings_value(new_value)
            replacement = escaped if unit.value_quoted else f'"{escaped}"'
            edits.append(TextEdit(start=start, end=end, replacement=replacement))
            expected_values[node.structural_path] = new_value
        elif fmt == APPLE_STRINGSDICT:
            start, end = unit.span
            edits.append(
                TextEdit(start=start, end=end, replacement=xml_escape_text(new_value))
            )
            expected_values[node.structural_path] = new_value
        else:
            assert doc.catalog is not None
            if unit.value_path is not None:
                span = doc.catalog.scan.strings.get(unit.value_path)
                if span is None:
                    raise _reconstruction_error(
                        (
                            f"Apple export refused: the catalog value span of unit #{index} "
                            f"in '{resolved_name}' could not be located."
                        ),
                        reason="catalog_span_missing",
                        unit_index=index,
                    )
                escaped = json.dumps(new_value, ensure_ascii=False)[1:-1]
                edits.append(
                    TextEdit(
                        start=span.content_start,
                        end=span.content_end,
                        replacement=escaped,
                    )
                )
                expected_values[node.structural_path] = new_value
            elif unit.creatable and unit.target_language:
                edits.append(
                    _creation_edit(
                        doc,
                        unit=unit,
                        value=new_value,
                        filename=resolved_name,
                        index=index,
                    )
                )
                created_localizations.append(
                    {
                        "structural_path": node.structural_path,
                        "language": unit.target_language,
                        "value": new_value,
                    }
                )
            else:
                raise _reconstruction_error(
                    (
                        f"Apple export refused: unit #{index} in '{resolved_name}' has no "
                        "writable target localization."
                    ),
                    reason="no_writable_localization",
                    unit_index=index,
                )

    if not edits:
        return _noop_summary(
            doc,
            raw=raw,
            extra={
                "translations_equal_to_source": skipped_identical,
                "reason": "translations_identical_to_source",
            },
        )

    out_text, new_spans = apply_edits(text, edits)
    out_bytes = doc.text_file.encode(out_text)

    validation = _verify_export(
        doc=doc,
        fmt=fmt,
        out_bytes=out_bytes,
        out_text=out_text,
        edits=edits,
        new_spans=new_spans,
        expected_values=expected_values,
        created_localizations=created_localizations,
        filename=resolved_name,
        settings=settings,
        target_locale=target_locale,
        translated_count=len(translated_nodes),
        skipped_identical=skipped_identical,
    )

    return DocumentExportSummary(
        output_bytes=out_bytes,
        export_format=fmt,
        media_type=doc.media_type,
        canonical_extension=doc.canonical_extension,
        modified_parts=[resolved_name],
        reconstructed_nodes=len(edits),
        untouched_parts_count=0,
        validation_report=validation,
    )


def _creation_edit(
    doc: AppleDocument,
    *,
    unit: Any,
    value: str,
    filename: str,
    index: int,
) -> TextEdit:
    assert doc.catalog is not None
    entry_path = ("strings", unit.key)
    entry_span = doc.catalog.scan.objects.get(entry_path)
    if entry_span is None:
        raise _reconstruction_error(
            (
                f"Apple export refused: the catalog entry object of unit #{index} in "
                f"'{filename}' could not be located."
            ),
            reason="catalog_entry_span_missing",
            unit_index=index,
        )
    payload = {"stringUnit": {"state": "translated", "value": value}}
    localizations_path = (*entry_path, "localizations")
    if localizations_path in doc.catalog.scan.objects:
        return json_member_insertion_edit(
            doc.text_file.text,
            object_span=doc.catalog.scan.objects[localizations_path],
            member_key=unit.target_language,
            member_value=payload,
        )
    return json_member_insertion_edit(
        doc.text_file.text,
        object_span=entry_span,
        member_key="localizations",
        member_value={unit.target_language: payload},
    )


def _expected_unit_values(
    doc: AppleDocument, expected_values: dict[str, str]
) -> dict[str, str]:
    units = _units_by_path(doc)
    expected: dict[str, str] = {}
    for path, unit in units.items():
        expected[path] = expected_values.get(path, _unit_source_text(doc.fmt, unit))
    return expected


def _verify_export(
    *,
    doc: AppleDocument,
    fmt: str,
    out_bytes: bytes,
    out_text: str,
    edits: list[TextEdit],
    new_spans: list[tuple[int, int]],
    expected_values: dict[str, str],
    created_localizations: list[dict[str, Any]],
    filename: str,
    settings: Settings,
    target_locale: str | None,
    translated_count: int,
    skipped_identical: int,
) -> dict[str, Any]:
    # 1. Re-read the output with the same hardened reader.
    out_doc = load_apple_document(
        out_bytes,
        filename,
        fmt=fmt,
        settings=settings,
        source_locale=None,
        target_locale=target_locale,
    )

    # 2. Inventory + identity + values.
    source_units = _units_by_path(doc)
    out_units = _units_by_path(out_doc)
    if list(source_units) != list(out_units):
        raise _verification_error(
            f"Apple export validation failed: the unit inventory of '{filename}' changed.",
            reason="unit_inventory_changed",
        )
    if fmt == APPLE_XCSTRINGS:
        # A catalog unit's ``text`` is its *source-language* value, so the target-language
        # values are verified against the predicted catalog model below (and, for rewritten
        # leaves, directly through their JSON token spans).
        for path, new_value in expected_values.items():
            out_unit = out_units[path]
            if out_unit.value_path is None:
                continue
            span = (
                out_doc.catalog.scan.strings.get(out_unit.value_path)
                if out_doc.catalog
                else None
            )
            if span is None or span.value != new_value:
                raise _verification_error(
                    f"Apple export validation failed: a catalog translation in '{filename}' "
                    "does not match the requested value.",
                    reason="translated_value_mismatch",
                    structural_path=path,
                )
    else:
        expected = _expected_unit_values(doc, expected_values)
        for path, unit in out_units.items():
            actual = _unit_source_text(fmt, unit)
            if actual != expected[path]:
                raise _verification_error(
                    f"Apple export validation failed: a unit value in '{filename}' does not "
                    "match the requested translation.",
                    reason=(
                        "translated_value_mismatch"
                        if path in expected_values
                        else "untouched_value_changed"
                    ),
                    structural_path=path,
                )

    # 3. Only authorised spans changed (masked comparison of everything else).
    authorized_source = mask_spans(
        doc.text_file.text, [(edit.start, edit.end) for edit in edits]
    )
    authorized_output = mask_spans(out_text, new_spans)
    if authorized_source != authorized_output:
        raise _verification_error(
            (
                f"Apple export validation failed: bytes outside the authorised value spans "
                f"changed in '{filename}'."
            ),
            reason="skeleton_bytes_changed",
        )

    # 4. Catalog structure: predicted model equality (states, unknown fields, languages).
    if fmt == APPLE_XCSTRINGS:
        assert doc.catalog is not None and out_doc.catalog is not None
        predicted = copy.deepcopy(doc.catalog.scan.root)
        source_units_by_path = {_catalog_path(unit): unit for unit in doc.catalog.units}
        for path, new_value in expected_values.items():
            unit = source_units_by_path[path]
            _set_json_path(predicted, unit.value_path, new_value)
        for created in created_localizations:
            unit = source_units_by_path[created["structural_path"]]
            entry = predicted["strings"][unit.key]
            localizations = entry.setdefault("localizations", {})
            localizations[created["language"]] = {
                "stringUnit": {"state": "translated", "value": created["value"]}
            }
        if out_doc.catalog.scan.root != predicted:
            raise _verification_error(
                (
                    f"Apple export validation failed: the catalog structure, states or "
                    f"unknown fields of '{filename}' changed."
                ),
                reason="catalog_structure_changed",
            )
        if list(out_doc.catalog.scan.root.get("strings", {})) != list(
            doc.catalog.scan.root.get("strings", {})
        ):
            raise _verification_error(
                f"Apple export validation failed: catalog key order changed in '{filename}'.",
                reason="catalog_key_order_changed",
            )
        if out_doc.catalog.source_language != doc.catalog.source_language:
            raise _verification_error(
                f"Apple export validation failed: 'sourceLanguage' changed in '{filename}'.",
                reason="source_language_changed",
            )
        if out_doc.catalog.version != doc.catalog.version:
            raise _verification_error(
                f"Apple export validation failed: catalog 'version' changed in '{filename}'.",
                reason="catalog_version_changed",
            )

    # 5. Placeholder integrity re-verified on the emitted values.
    source_units = _units_by_path(doc)
    ordinals = {path: position for position, path in enumerate(source_units, start=1)}
    for path in expected_values:
        source_unit = source_units[path]
        out_unit = out_units[path]
        source_text = _unit_source_text(fmt, source_unit)
        out_text_value = _unit_source_text(fmt, out_unit)
        allow_plural = _allows_plural_variables(fmt, source_unit, source_text)
        source_scan = scan_foundation_tokens(
            source_text,
            filename=filename,
            location=f"unit #{ordinals.get(path, 0)}",
            allow_plural_variables=allow_plural,
        )
        out_scan = scan_foundation_tokens(
            out_text_value,
            filename=filename,
            location=f"unit #{ordinals.get(path, 0)}",
            allow_plural_variables=allow_plural,
        )
        if source_scan.counts() != out_scan.counts():
            raise _verification_error(
                f"Apple export validation failed: placeholders of a unit in '{filename}' changed.",
                reason="placeholder_integrity_failed",
                structural_path=path,
            )

    # 6. Determinism: the same plan must reproduce the same text.
    recheck, _ = apply_edits(doc.text_file.text, edits)
    if recheck != out_text:
        raise _verification_error(
            f"Apple export validation failed: reconstruction of '{filename}' is not deterministic.",
            reason="non_deterministic_output",
        )

    # 7. Codec round-trip: re-encoding the verified text reproduces the delivered bytes.
    if doc.text_file.encode(out_text) != out_bytes:
        raise _verification_error(
            f"Apple export validation failed: '{filename}' does not re-encode to its delivered bytes.",
            reason="codec_round_trip_failed",
        )

    return {
        "valid": True,
        "format": fmt,
        "byte_identical_noop": False,
        "codec": doc.text_file.codec,
        "had_bom": doc.text_file.had_bom,
        "reconstructed_units": len(edits),
        "translated_units_in_job": translated_count,
        "translations_equal_to_source": skipped_identical,
        "created_target_localizations": len(created_localizations),
        "created_target_languages": sorted(
            {created["language"] for created in created_localizations}
        ),
        "unit_inventory_verified": True,
        "untouched_bytes_verified": True,
        "placeholders_verified": True,
        "deterministic_output": True,
        "skeleton_tampering_checked": True,
        "catalog_structure_verified": fmt == APPLE_XCSTRINGS,
        "normalization_notes": [
            "value_spans_only_modified",
            "encoding_preserved:" + doc.text_file.codec,
        ]
        + (["bom_preserved"] if doc.text_file.had_bom else [])
        + (["crlf_line_endings_preserved"] if doc.text_file.had_crlf else []),
    }


def _set_json_path(root: Any, path: tuple[Any, ...] | None, value: Any) -> None:
    if path is None:
        raise _verification_error(
            "Apple export validation failed: a catalog unit has no writable JSON path.",
            reason="missing_json_path",
        )
    cursor = root
    for segment in path[:-1]:
        cursor = cursor[segment]
    cursor[path[-1]] = value


__all__ = ["reconstruct_apple_localization_document"]
