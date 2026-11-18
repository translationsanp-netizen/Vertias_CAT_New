"""Import Apple localization resources into canonical CAT nodes and segments.

One node per **translation unit**, never per file:

* ``.strings`` — one node per key/value entry (identity = the key; duplicates are refused by
  the reader), the value is Foundation-token-tagged, and the developer comment that precedes
  the entry is carried into the node metadata;
* ``.stringsdict`` — the ``NSStringLocalizedFormatKey`` is one node (``%#@variable@``
  references protected as tokens) and **every plural category of every variable dictionary
  is its own node** (``key | variable | category``). Categories are never merged and no
  category is ever synthesised;
* ``.xcstrings`` — one node per localization leaf (``key | plural:few | device:iphone``),
  with the catalog's ``state``, ``comment`` and ``extractionState`` preserved as metadata.

Diagnostics never contain source or target **text**: placeholder errors are located by
structural ordinal (``entry #12``) and identity, never by the string content.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from app.config import Settings
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.filters.apple_localization.document import (
    APPLE_STRINGS,
    APPLE_STRINGSDICT,
    APPLE_XCSTRINGS,
    load_apple_document,
)
from app.filters.apple_localization.placeholders import (
    PLURAL_VARIABLE_REF_RE,
    scan_foundation_tokens,
)
from app.filters.apple_localization.strings_syntax import StringsEntry
from app.filters.base import (
    build_segments_for_tagged_block,
    finalize_parsed_document,
    serialize_tag_registry,
)
from app.filters.detector import detect_and_validate_document
from app.filters.docx.parser import ExtractedNodeData
from app.segmentation.srx_segmenter import PROFILE_VERSION_DEFAULT

MAX_WARNING_SAMPLES = 5


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _node(
    *,
    order: int,
    node_type: str,
    filename: str,
    structural_path: str,
    breadcrumb: str,
    locator: dict[str, Any],
    segments: list[Any],
) -> ExtractedNodeData:
    return ExtractedNodeData(
        order_index=order,
        node_type=node_type,
        story_kind=node_type,
        part_name=filename,
        structural_path=structural_path,
        breadcrumb=breadcrumb,
        locator_json=locator,
        translatable=True,
        segments=segments,
    )


def _duplicate_identity_error(
    *,
    filename: str,
    fmt: str,
    sample_index: int,
) -> CatDomainError:
    code = {
        APPLE_STRINGS: DiagnosticErrorCode.APPLE_STRINGS_DUPLICATE_KEY,
        APPLE_STRINGSDICT: DiagnosticErrorCode.APPLE_STRINGSDICT_UNSUPPORTED_STRUCTURE,
        APPLE_XCSTRINGS: DiagnosticErrorCode.APPLE_XCSTRINGS_DUPLICATE_KEY,
    }[fmt]
    return CatDomainError(
        code,
        (
            f"Apple localization file '{filename}' produces two translation units with the "
            "same structural identity."
        ),
        stage=ProcessingStage.SEGMENT_EXTRACT,
        http_status=400,
        recovery_hint=(
            "Rename one of the colliding keys (a catalog key must not itself contain the "
            "'|plural:<category>' / '|device:<variant>' suffix shape) and upload again. "
            "Colliding identities cannot be exported back to the right entry."
        ),
        diagnostics={
            "filename": filename,
            "format": fmt,
            "reason": "structural_identity_collision",
            "sample_index": sample_index,
        },
    )


def parse_apple_localization_document(
    file_path: Path,
    filename: str,
    *,
    source_locale: str,
    target_locale: str | None = None,
    segmentation_profile_version: str = PROFILE_VERSION_DEFAULT,
    extraction_options: dict[str, Any] | None = None,
    settings: Settings,
    fmt: str | None = None,
) -> Any:
    """Parse an Apple ``.strings`` / ``.stringsdict`` / ``.xcstrings`` file into CAT nodes."""
    _ = extraction_options
    detected = detect_and_validate_document(file_path, filename, settings)
    resolved_fmt = fmt or detected.detected_format
    raw = file_path.read_bytes()
    doc = load_apple_document(
        raw,
        filename,
        fmt=resolved_fmt,
        settings=settings,
        source_locale=source_locale,
        target_locale=target_locale,
    )

    nodes: list[ExtractedNodeData] = []
    warnings: list[dict[str, Any]] = list(doc.warnings)
    stats_extra: dict[str, Any] = {
        "profile": resolved_fmt,
        "codec": doc.text_file.codec,
        "had_bom": doc.text_file.had_bom,
        "had_crlf": doc.text_file.had_crlf,
        "filter_id": detected.filter_id,
    }
    seen_identities: dict[str, int] = {}
    global_seg_ordinal = 0
    skipped_empty = 0
    placeholder_total = 0
    positional_total = 0
    literal_percent_total = 0
    plural_variable_total = 0

    def _register_identity(path: str, index: int) -> None:
        if path in seen_identities:
            raise _duplicate_identity_error(
                filename=filename, fmt=resolved_fmt, sample_index=index
            )
        seen_identities[path] = index

    if resolved_fmt == APPLE_STRINGS:
        assert doc.strings is not None
        stats_extra["entries"] = len(doc.strings.entries)
        stats_extra["comments"] = doc.strings.comments_count
        stats_extra["entries_with_comment"] = sum(
            1 for entry in doc.strings.entries if entry.comment
        )
        for index, entry in enumerate(doc.strings.entries, start=1):
            built = _build_strings_node(
                entry=entry,
                index=index,
                filename=filename,
                source_locale=source_locale,
                segmentation_profile_version=segmentation_profile_version,
                global_seg_ordinal=global_seg_ordinal,
            )
            if built is None:
                skipped_empty += 1
                continue
            node, scan, global_seg_ordinal, positional_count = built
            _register_identity(node.structural_path, index)
            nodes.append(node)
            placeholder_total += len(scan.tokens)
            positional_total += positional_count
            literal_percent_total += scan.literal_percent_count

    elif resolved_fmt == APPLE_STRINGSDICT:
        assert doc.stringsdict is not None
        stats_extra.update(
            {
                "entries": len(doc.stringsdict.entries),
                "plural_variables": doc.stringsdict.counts.get("plural_variables", 0),
                "non_plural_variables": doc.stringsdict.counts.get(
                    "non_plural_variables", 0
                ),
                "plural_categories": doc.stringsdict.counts.get("plural_categories", 0),
                "format_strings": doc.stringsdict.counts.get("format_strings", 0),
                "unknown_metadata_keys": doc.stringsdict.counts.get(
                    "unknown_metadata_keys", 0
                ),
            }
        )
        entry_by_key = {entry.key: entry for entry in doc.stringsdict.entries}
        for index, unit in enumerate(doc.stringsdict.units, start=1):
            entry = entry_by_key.get(unit.key)
            known_variables = (
                {variable.name for variable in entry.variables} if entry else set()
            )
            built = _build_stringsdict_node(
                unit=unit,
                entry=entry,
                index=index,
                filename=filename,
                source_locale=source_locale,
                segmentation_profile_version=segmentation_profile_version,
                known_variables=known_variables,
                global_seg_ordinal=global_seg_ordinal,
            )
            if built is None:
                skipped_empty += 1
                continue
            node, scan, global_seg_ordinal, positional_count = built
            _register_identity(node.structural_path, index)
            nodes.append(node)
            placeholder_total += len(scan.tokens)
            positional_total += positional_count
            literal_percent_total += scan.literal_percent_count
            plural_variable_total += sum(
                1 for token in scan.tokens if token.kind == "plural_variable"
            )

    else:
        assert doc.catalog is not None
        stats_extra.update(
            {
                "catalog_version": doc.catalog.version,
                "source_language": doc.catalog.source_language,
                "languages": list(doc.catalog.catalog_languages),
                "entries": doc.catalog.entries_count,
                "non_translatable_entries": doc.catalog.non_translatable_count,
                "units": len(doc.catalog.units),
                "states": dict(doc.catalog.states),
                "unknown_fields": dict(doc.catalog.unknown_field_counts),
                "existing_target_values": doc.catalog.counts.get(
                    "existing_target_values", 0
                ),
                "target_language": doc.catalog.units[0].target_language
                if doc.catalog.units
                else None,
            }
        )
        for index, unit in enumerate(doc.catalog.units, start=1):
            built = _build_catalog_node(
                unit=unit,
                catalog=doc.catalog,
                index=index,
                filename=filename,
                source_locale=source_locale,
                segmentation_profile_version=segmentation_profile_version,
                global_seg_ordinal=global_seg_ordinal,
            )
            if built is None:
                skipped_empty += 1
                continue
            node, scan, global_seg_ordinal, positional_count = built
            _register_identity(node.structural_path, index)
            nodes.append(node)
            placeholder_total += len(scan.tokens)
            positional_total += positional_count
            literal_percent_total += scan.literal_percent_count
            plural_variable_total += sum(
                1 for token in scan.tokens if token.kind == "plural_variable"
            )

    stats_extra.update(
        {
            "translatable_units": sum(1 for node in nodes if node.translatable),
            "empty_values_skipped": skipped_empty,
            "placeholders": placeholder_total,
            "positional_placeholders": positional_total,
            "literal_percent_tokens": literal_percent_total,
            "plural_variable_refs": plural_variable_total,
            "max_units_limit": settings.max_apple_units,
        }
    )

    existing_target_values = int(stats_extra.get("existing_target_values") or 0)
    if existing_target_values:
        warnings.append(
            {
                "code": "apple.xcstrings_target_values_not_imported",
                "part_name": filename,
                "message": (
                    f"{existing_target_values} value(s) already exist in the catalog's "
                    "target language. They are preserved byte-for-byte (the exporter only "
                    "rewrites the value of a translated unit) but are NOT imported as "
                    "translations, because every format's import path is source-locale "
                    "driven; re-uploading this catalog as a new version of the same document "
                    "carries the translations over through leverage instead."
                ),
            }
        )

    if skipped_empty:
        warnings.append(
            {
                "code": "apple.empty_values_skipped",
                "part_name": filename,
                "message": (
                    f"{skipped_empty} Apple localization value(s) are empty and were "
                    "skipped (nothing translatable). Their bytes are preserved on export."
                ),
            }
        )

    result = finalize_parsed_document(detected=detected, nodes=nodes, warnings=warnings)
    key = {
        APPLE_STRINGS: "apple_strings",
        APPLE_STRINGSDICT: "apple_stringsdict",
        APPLE_XCSTRINGS: "xcstrings",
    }[resolved_fmt]
    result.stats[key] = stats_extra
    return result


def _segments_for(
    *,
    tagged_text: str,
    registry: dict[str, Any],
    filename: str,
    structural_path: str,
    source_locale: str,
    segmentation_profile_version: str,
    global_seg_ordinal: int,
) -> tuple[list[Any], list[dict[str, Any]], int]:
    return build_segments_for_tagged_block(
        tagged_block_text=tagged_text,
        tag_registry=registry,
        part_name=filename,
        structural_path=structural_path,
        source_locale=source_locale,
        segmentation_profile_version=segmentation_profile_version,
        starting_global_ordinal=global_seg_ordinal,
        segment_sentences=False,
        ordinal_in_node_override=0,
    )


def _build_strings_node(
    *,
    entry: StringsEntry,
    index: int,
    filename: str,
    source_locale: str,
    segmentation_profile_version: str,
    global_seg_ordinal: int,
) -> tuple[ExtractedNodeData, Any, int, int] | None:
    if not entry.value.strip():
        return None
    scan = scan_foundation_tokens(
        entry.value,
        filename=filename,
        location=f"strings entry #{index}",
    )
    structural_path = f"key:{entry.key}"
    segments, glue_plan, next_ordinal = _segments_for(
        tagged_text=scan.tagged_text,
        registry=scan.registry,
        filename=filename,
        structural_path=structural_path,
        source_locale=source_locale,
        segmentation_profile_version=segmentation_profile_version,
        global_seg_ordinal=global_seg_ordinal,
    )
    if not segments:
        return None
    positional = sum(
        1 for token in scan.tokens if token.kind == "format" and "$" in token.raw
    )
    node = _node(
        order=index,
        node_type="apple_strings_entry",
        filename=filename,
        structural_path=structural_path,
        breadcrumb=f"{filename} / .strings entry #{index}",
        locator={
            "kind": "apple_strings_entry",
            "table_key": entry.key,
            "entry_index": index,
            "line_number": entry.line_number,
            "developer_comment": entry.comment,
            "value_quoted": entry.value_quoted,
            "value_length": len(entry.value),
            "source_value_sha256": _sha256(entry.value),
            "placeholders": len(scan.tokens),
            "literal_percent_tokens": scan.literal_percent_count,
            "tag_registry": serialize_tag_registry(scan.registry),
            "glue_plan": glue_plan,
            "context_key": structural_path,
            "source_locale": source_locale,
        },
        segments=segments,
    )
    return node, scan, next_ordinal, positional


def _build_stringsdict_node(
    *,
    unit: Any,
    entry: Any,
    index: int,
    filename: str,
    source_locale: str,
    segmentation_profile_version: str,
    known_variables: set[str],
    global_seg_ordinal: int,
) -> tuple[ExtractedNodeData, Any, int, int] | None:
    if not unit.text.strip():
        return None
    scan = scan_foundation_tokens(
        unit.text,
        filename=filename,
        location=f"stringsdict unit #{index}",
        allow_plural_variables=unit.kind == "format",
        known_variables=known_variables if unit.kind == "format" else None,
    )
    structural_path = (
        f"key:{unit.key}\u0001{unit.variable}\u0001{unit.category}"
        if unit.kind == "plural_category"
        else f"key:{unit.key}\u0001format"
    )
    segments, glue_plan, next_ordinal = _segments_for(
        tagged_text=scan.tagged_text,
        registry=scan.registry,
        filename=filename,
        structural_path=structural_path,
        source_locale=source_locale,
        segmentation_profile_version=segmentation_profile_version,
        global_seg_ordinal=global_seg_ordinal,
    )
    if not segments:
        return None
    positional = sum(
        1 for token in scan.tokens if token.kind == "format" and "$" in token.raw
    )
    node_type = (
        "apple_stringsdict_format"
        if unit.kind == "format"
        else "apple_stringsdict_plural_category"
    )
    node = _node(
        order=index,
        node_type=node_type,
        filename=filename,
        structural_path=structural_path,
        breadcrumb=(
            f"{filename} / {unit.key} / {unit.variable or 'format'}"
            + (f" / {unit.category}" if unit.category else "")
        ),
        locator={
            "kind": "apple_stringsdict_unit",
            "table_key": unit.key,
            "unit_kind": unit.kind,
            "variable": unit.variable,
            "category": unit.category,
            "value_type": unit.value_type,
            "unit_index": index,
            "line_number": unit.line_number,
            "source_value_sha256": _sha256(unit.text),
            "placeholders": len(scan.tokens),
            "plural_variable_refs": sum(
                1 for token in scan.tokens if token.kind == "plural_variable"
            ),
            "declared_categories": (
                sorted(
                    {
                        category
                        for variable in entry.variables
                        for category in variable.categories
                    }
                )
                if entry is not None
                else []
            ),
            "tag_registry": serialize_tag_registry(scan.registry),
            "glue_plan": glue_plan,
            "context_key": structural_path,
            "source_locale": source_locale,
        },
        segments=segments,
    )
    return node, scan, next_ordinal, positional


def _build_catalog_node(
    *,
    unit: Any,
    catalog: Any,
    index: int,
    filename: str,
    source_locale: str,
    segmentation_profile_version: str,
    global_seg_ordinal: int,
) -> tuple[ExtractedNodeData, Any, int, int] | None:
    if not unit.text.strip():
        return None
    substitution_names = _substitution_names(catalog, unit)
    scan = scan_foundation_tokens(
        unit.text,
        filename=filename,
        location=f"catalog unit #{index}",
        allow_plural_variables="%#@" in unit.text,
    )
    structural_path = f"catalog:{unit.structural_path}"
    segments, glue_plan, next_ordinal = _segments_for(
        tagged_text=scan.tagged_text,
        registry=scan.registry,
        filename=filename,
        structural_path=structural_path,
        source_locale=source_locale,
        segmentation_profile_version=segmentation_profile_version,
        global_seg_ordinal=global_seg_ordinal,
    )
    if not segments:
        return None
    positional = sum(
        1 for token in scan.tokens if token.kind == "format" and "$" in token.raw
    )
    variation_label = "|".join(step.label() for step in unit.variation_path) or "base"
    node = _node(
        order=index,
        node_type="xcstrings_localization",
        filename=filename,
        structural_path=structural_path,
        breadcrumb=f"{filename} / {unit.key} / {variation_label}",
        locator={
            "kind": "xcstrings_localization",
            "catalog_key": unit.key,
            "catalog_version": catalog.version,
            "catalog_source_language": catalog.source_language,
            "language": unit.language,
            "target_language": unit.target_language,
            "variation_path": [[step.kind, step.value] for step in unit.variation_path],
            "target_variation_path": [
                [step.kind, step.value] for step in (unit.target_variation_path or ())
            ],
            "creatable_target_localization": unit.creatable,
            "state": unit.state,
            "unit_index": index,
            "source_value_sha256": _sha256(unit.text),
            "placeholders": len(scan.tokens),
            "literal_percent_tokens": scan.literal_percent_count,
            "substitutions": substitution_names,
            "tag_registry": serialize_tag_registry(scan.registry),
            "glue_plan": glue_plan,
            "context_key": structural_path,
            "source_locale": source_locale,
        },
        segments=segments,
    )
    return node, scan, next_ordinal, positional


def _substitution_names(catalog: Any, unit: Any) -> list[str]:
    """Argument names declared by the entry's ``substitutions`` (metadata only)."""
    root = catalog.scan.root
    strings = root.get("strings") if isinstance(root, dict) else None
    if not isinstance(strings, dict):
        return []
    entry = strings.get(unit.key)
    if not isinstance(entry, dict):
        return []
    substitutions = entry.get("substitutions")
    if not isinstance(substitutions, dict):
        return []
    return sorted(str(name) for name in substitutions)


def describe_placeholder_inventory(text: str) -> int:
    """Small helper used by diagnostics/tests: number of ``%#@…@`` refs in a string."""
    return sum(1 for _ in PLURAL_VARIABLE_REF_RE.finditer(text))


__all__ = ["describe_placeholder_inventory", "parse_apple_localization_document"]
