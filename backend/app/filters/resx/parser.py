"""`.NET` RESX import — string resources to canonical CAT nodes/segments.

Implements Report §11.5 (§1043 format row: *"RESX (.resx) — preserve resource keys,
``<comment>``, typed/binary resources; translate string ``<value>`` only; protect
composite-format placeholders ``{0:N2}``/``{1,-10}`` with escaped ``{{``/``}}``"*) and
§2599 (*"PO/RESX … are realistic"*).

Model (shared with the rest of the platform — no parallel pipeline):

- **One CAT node per ``<data>`` element.** Resource ``name`` is the .NET resource key and
  the CAT identity; the durable ``structural_path`` is a bounded digest of exactly that
  key (``res#<sha256[:20]>``) because names may be long, while the raw key stays in
  ``locator_json`` and in the human breadcrumb.
- **One segment per string resource.** RESX resource values are discrete UI strings (often
  composite format strings), so SRX re-splitting is disabled: splitting would break
  ``{0}``/``{1}`` slot semantics. Each segment is ``ordinal_in_node = 0``.
- **Only plain string resources are translatable.** ``<data>`` elements carrying a
  ``type``/``mimetype`` attribute, child elements (serialized objects/arrays) or no
  ``<value>`` at all are *typed resources*: they become non-translatable inventory nodes,
  are never treated as prose, and are re-emitted byte-for-byte on export. Nothing is ever
  deserialized or executed.
- **``<comment>`` is context, not prose.** It is captured in ``locator_json`` (and counted)
  so reviewers can see developer/translator notes; it is never translated and always
  preserved verbatim.
- **Mono-lingual by design.** RESX carries no bilingual pairs, so *no* translation is
  ever auto-imported from an uploaded file (there is nothing to import and nothing that
  could overwrite human work). Satellite files (``Foo.fa.resx``) are detected and
  reported: their values are extracted as source text with an explicit warning telling
  the user to upload the neutral ``.resx`` instead.
- **Placeholders** use the dedicated composite-format protector (`app.filters.resx
  .placeholders`): ``{0}``, ``{1,-10}``, ``{0,-10:N2}``, ``{2:yyyy-MM-dd}`` and escaped
  ``{{``/``}}`` are atomic tokens; a lone brace is a hard error, never guessed to be prose.
  Non-placeholder text still flows through the shared inline-markup converter.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any

from app.config import Settings
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.domain.identifiers import canonicalize_bcp47, primary_language_subtag
from app.filters.base import (
    build_segments_for_tagged_block,
    finalize_parsed_document,
    serialize_tag_registry,
)
from app.filters.detector import detect_and_validate_document
from app.filters.docx.parser import ExtractedNodeData, ParsedDocxResult
from app.filters.resx.document import (
    ResxDocument,
    check_resx_encoding,
    load_resx_document,
)
from app.filters.resx.placeholders import count_composite_placeholders, tag_resx_string
from app.security.archive_guard import validate_utf8_text_document_safety
from app.segmentation.srx_segmenter import PROFILE_VERSION_DEFAULT

# `Strings.fa.resx`, `AppStrings.pt-BR.resx`, `Neutral.prs.resx` — MSBuild satellite naming.
_CULTURE_IN_FILENAME_RE = re.compile(
    r"^.+\.(?P<culture>[A-Za-z]{2,3}(?:[-_][A-Za-z0-9]{2,8}){0,3})\.resx$", re.IGNORECASE
)


def resource_key_path(name: str) -> str:
    """Deterministic, bounded identity for one .NET resource key."""
    return "res#" + hashlib.sha256(name.encode("utf-8")).hexdigest()[:20]


def _detect_satellite_culture(filename: str) -> str | None:
    match = _CULTURE_IN_FILENAME_RE.match(Path(filename).name)
    if not match:
        return None
    culture = match.group("culture")
    # Neutral resource files are `<name>.resx`; any culture-looking infix is a satellite.
    if culture.lower() in {"resx", "resources"}:
        return None
    return culture.replace("_", "-")


def parse_resx_document(
    file_path: Path,
    filename: str,
    *,
    source_locale: str,
    target_locale: str | None = None,
    segmentation_profile_version: str = PROFILE_VERSION_DEFAULT,
    extraction_options: dict[str, Any] | None = None,
    settings: Settings,
) -> ParsedDocxResult:
    """Parse a .NET RESX resource file into canonical CAT nodes and segments."""
    _ = extraction_options
    detected = detect_and_validate_document(file_path, filename, settings)
    raw = file_path.read_bytes()
    check_resx_encoding(raw, filename)
    _text, had_bom, _raw_bytes = validate_utf8_text_document_safety(
        file_path, filename, settings, check_html_dtd=False
    )
    doc: ResxDocument = load_resx_document(
        raw,
        filename,
        max_bytes=settings.max_single_xml_bytes,
        max_depth=settings.max_xml_depth,
        max_resources=settings.max_resx_resources,
    )

    warnings: list[dict[str, Any]] = []
    nodes: list[ExtractedNodeData] = []
    node_order = 0
    global_seg_ordinal = 0

    stats_extra: dict[str, Any] = {
        "profile": "resx",
        "resources": len(doc.resources),
        "translatable_resources": 0,
        "typed_resources": doc.counts.get("typed_resources", 0),
        "string_typed_resources": doc.counts.get("explicit_string_typed_resources", 0),
        "empty_values": 0,
        "resources_with_comments": doc.counts.get("resources_with_comments", 0),
        "resheaders": doc.counts.get("resheaders", 0),
        "composite_placeholders": 0,
        "literal_brace_tokens": 0,
        "satellite_culture": None,
        "had_bom": had_bom,
        "had_crlf": doc.had_crlf,
        "filter_id": detected.filter_id,
    }

    # ── Satellite / culture-name reporting (never silently "translate" a translated file)
    satellite = _detect_satellite_culture(filename)
    if satellite:
        stats_extra["satellite_culture"] = satellite
        # Culture comparison is by primary language subtag here: satellite naming is
        # reporting-only (no target is ever imported from RESX), so `Strings.fa.resx`
        # must still be flagged for a `fa-AF` project.
        canonical = canonicalize_bcp47(satellite)
        project_tgt = canonicalize_bcp47(target_locale) if target_locale else None
        project_src = canonicalize_bcp47(source_locale)
        if project_tgt is not None and primary_language_subtag(canonical) == (
            primary_language_subtag(project_tgt)
        ):
            warnings.append(
                {
                    "code": "resx.satellite_resource_detected",
                    "part_name": filename,
                    "message": (
                        f"'{filename}' is named like an already-translated satellite resource "
                        f"('{satellite}', the project target locale). Its values are extracted "
                        "as source text and no translations are auto-imported. Upload the "
                        "neutral '.resx' file to translate from source."
                    ),
                }
            )
        elif primary_language_subtag(canonical) != primary_language_subtag(project_src):
            warnings.append(
                {
                    "code": "resx.culture_name_mismatch",
                    "part_name": filename,
                    "message": (
                        f"'{filename}' is named for culture '{satellite}', which is neither the "
                        f"project source ('{source_locale}') nor target locale; the file is "
                        "treated as a plain source resource file."
                    ),
                }
            )

    for resource in doc.resources:
        structural_path = resource_key_path(resource.name)

        if resource.typed or not resource.translatable:
            node_order += 1
            nodes.append(
                ExtractedNodeData(
                    order_index=node_order,
                    node_type="resx_typed_resource",
                    story_kind="resx_typed_resource",
                    part_name=filename,
                    structural_path=structural_path,
                    breadcrumb=f"{filename} / {resource.name} (non-string resource, preserved)",
                    locator_json={
                        "kind": "resx_typed_resource",
                        "resource_name": resource.name,
                        "resource_index": resource.index,
                        "typed_reason": resource.typed_reason,
                        "type": resource.element.get("type"),
                        "mimetype": resource.element.get("mimetype"),
                        "xml_space": resource.xml_space,
                    },
                    translatable=False,
                    segments=[],
                )
            )
            continue

        raw_value = resource.value_text
        if not raw_value.strip():
            stats_extra["empty_values"] += 1
            continue

        registry: dict[str, Any] = {}
        counters = [0, 0, 0]
        tagged = tag_resx_string(
            raw_value,
            registry,
            counters,
            filename=filename,
            resource_name=resource.name,
        )
        if not tagged.strip():
            continue

        leading_ws = tagged[: len(tagged) - len(tagged.lstrip())]
        trailing_ws = tagged[len(tagged.rstrip()) :]
        core_tagged = tagged.strip()

        segments, glue_plan, global_seg_ordinal = build_segments_for_tagged_block(
            tagged_block_text=core_tagged,
            tag_registry=registry,
            part_name=filename,
            structural_path=structural_path,
            source_locale=source_locale,
            segmentation_profile_version=segmentation_profile_version,
            starting_global_ordinal=global_seg_ordinal,
            segment_sentences=False,
            ordinal_in_node_override=0,
        )
        if not segments:
            continue

        composite_tokens = count_composite_placeholders(registry)
        stats_extra["translatable_resources"] += 1
        stats_extra["composite_placeholders"] += composite_tokens
        stats_extra["literal_brace_tokens"] += sum(
            1
            for spec in registry.values()
            if str((spec.native_ref or {}).get("kind", "")) == "composite_literal_brace"
        )

        node_order += 1
        nodes.append(
            ExtractedNodeData(
                order_index=node_order,
                node_type="resx_resource",
                story_kind="resx_string",
                part_name=filename,
                structural_path=structural_path,
                breadcrumb=f"{filename} / {resource.name}",
                locator_json={
                    "kind": "resx_resource",
                    "resource_name": resource.name,
                    "structural_key": structural_path,
                    "resource_index": resource.index,
                    "comment": resource.comment_text,
                    "has_comment": resource.comment_element is not None,
                    "xml_space": resource.xml_space,
                    # Explicit `type="System.String"` declarations are preserved verbatim on
                    # export; recording them keeps the declaration auditable in the model.
                    "declared_type": resource.element.get("type"),
                    "typed_as_string": resource.typed_reason == "String",
                    "value_length": len(raw_value),
                    "composite_placeholders": composite_tokens,
                    "leading_ws": leading_ws,
                    "trailing_ws": trailing_ws,
                    "glue_plan": glue_plan,
                    "tag_registry": serialize_tag_registry(registry),
                },
                translatable=True,
                segments=segments,
            )
        )

    if stats_extra["typed_resources"]:
        warnings.append(
            {
                "code": "resx.typed_resources_preserved",
                "part_name": filename,
                "message": (
                    f"{stats_extra['typed_resources']} non-string resource(s) "
                    "(typed, serialized, MIME/base64 or file references) were preserved "
                    "untouched and are not translatable. Their payloads are never "
                    "deserialized or executed."
                ),
            }
        )
    if stats_extra["empty_values"]:
        warnings.append(
            {
                "code": "resx.empty_values_skipped",
                "part_name": filename,
                "message": (
                    f"{stats_extra['empty_values']} string resource(s) have empty values and "
                    "were skipped (nothing translatable)."
                ),
            }
        )
    if not any(node.translatable for node in nodes):
        raise CatDomainError(
            DiagnosticErrorCode.DOCUMENT_NO_TRANSLATABLE_CONTENT,
            (
                f"RESX file '{filename}' contains no translatable string resources "
                "(only typed/binary resources or empty values)."
            ),
            stage=ProcessingStage.SEGMENT_EXTRACT,
            http_status=422,
            recovery_hint=(
                "Confirm the .resx contains <data> entries with plain string <value> text; "
                "typed/serialized resources are intentionally not translated."
            ),
            diagnostics={"filename": filename, "format": "resx"},
        )

    result = finalize_parsed_document(detected=detected, nodes=nodes, warnings=warnings)
    result.stats["resx"] = stats_extra
    return result


__all__ = ["parse_resx_document", "resource_key_path"]
