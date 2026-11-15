"""GNU gettext PO/POT import — catalogs to canonical CAT nodes/segments.

Implements Report §11.5 (§1043 format row: *"PO/Gettext — preserve msgid/msgid_plural,
context, references, flags, header; translate msgstr entries; protect plural forms,
#-comments, fuzzy flags, accelerator markers, printf placeholders"*) and §2599
(*"PO/RESX … are realistic"*).

Model (shared with the rest of the platform — no parallel pipeline):

- **One CAT node per catalog entry.** Segment identity is derived from the gettext
  catalog key itself — ``msgctxt`` + ``msgid`` — so the same message keeps the same
  identity across re-imports and version carry-over (``natural_key`` also hashes the
  logical filename, the platform-wide convention).
- **One segment per translation slot.** A singular entry has one slot (``msgstr``); a
  plural entry has one segment per ``msgstr[n]`` the file physically declares, with the
  slot index as ``ordinal_in_node``. Plural slot counts therefore always follow the
  *catalog's own* structure (``Plural-Forms: nplurals=…``) — forms are never invented and
  never dropped, and the declared index set must be exactly ``0..nplurals-1``.
- **Both source forms are preserved, and no index is interpreted.** A plural entry's
  source is ``msgid`` (singular form) *plus* ``msgid_plural`` (plural form). Both are kept
  on the node (``locator_json.source_forms``, the breadcrumb, and the 101% context
  identity) and restored verbatim on export. ``msgstr[n]`` indices select the *target*
  language's plural categories, so an index implies no grammatical meaning: **every**
  indexed slot — slot 0 included — is sourced from the plural form, and no slot is mapped
  back onto the singular form. Singular (non-plural) entries keep ``msgid``.
- Units arrive pre-segmented (one catalog string per slot), so SRX re-splitting is
  disabled — catalog strings are discrete UI messages, and re-splitting would break
  positional ``printf`` slot semantics.
- **Header, obsolete entries and metadata are never translatable**: they become
  non-translatable inventory nodes (preserved verbatim on export).
- **Placeholders** go through the shared machinery (``%s``, ``%d``, ``%1$s``, ``%.2f``,
  ``%(name)s``, ``%{name}``, ``{name}``, ``{{var}}``, ``$t(key)``), ICU/MessageFormat
  compounds are protected as single balanced units, and inline HTML goes through the
  JSON filter's inline-tag converter (a gettext ``%``/``{`` token is never partially
  translated).
- **Target carry-over is strict and language-gated** (mirrors the XLIFF policy): an
  existing ``msgstr`` is imported as revision 1 (``origin='import'``) only when the
  catalog's ``Language:`` matches the project target locale, the entry is not fuzzy, and
  the value passes structural + placeholder validation. Anything else is reported and
  left untouched in the source file — human-approved work is never overwritten.
- **Fuzzy entries** are extracted for correction, their stale ``msgstr`` is *not*
  imported, and the fact is reported. **Obsolete** (``#~``) entries are preserved and
  counted, never translated.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import replace
from pathlib import Path
from typing import Any

from app.config import Settings
from app.domain.diagnostics import DiagnosticErrorCode
from app.domain.identifiers import canonicalize_bcp47
from app.filters.base import (
    build_segments_for_tagged_block,
    finalize_parsed_document,
    serialize_tag_registry,
    tag_text_with_icu_protection,
)
from app.filters.detector import detect_and_validate_document
from app.filters.docx.parser import ExtractedNodeData, ParsedDocxResult
from app.filters.gettext.catalog import (
    CatalogEntry,
    GettextCatalog,
    entry_plural_indices,
    entry_slot_count,
    entry_source_forms,
    is_plural_entry,
    load_catalog,
    plural_slot_field_map,
)
from app.filters.gettext.placeholders import remap_slot_target
from app.security.archive_guard import validate_utf8_text_document_safety
from app.segmentation.srx_segmenter import PROFILE_VERSION_DEFAULT

# Accelerator markers (`&File`, `_File`) are data in classic desktop toolkits. They are
# carried as plain text (documented limitation) but counted so the UI can warn.
_ACCELERATOR_RE = re.compile(r"(?:^|[\s(\[])[&_][A-Za-z0-9]")


def catalog_entry_key(msgctxt: str | None, msgid: str) -> str:
    """Deterministic, bounded, reversible-enough identity for one catalog entry.

    The gettext catalog key is ``(msgctxt, msgid)``; ``msgid`` is unbounded prose, so
    the durable identity is a digest of exactly those two fields (the raw values stay
    available in ``locator_json`` and in the human breadcrumb).
    """
    material = f"{msgctxt if msgctxt is not None else ''}\x00{msgid}".encode()
    return "msg#" + hashlib.sha256(material).hexdigest()[:20]


def _layout(entry: CatalogEntry, *, declared_nplurals: int | None = None) -> dict[str, Any]:
    return {
        "msgctxt": entry.msgctxt,
        "msgid": entry.msgid,
        "msgid_plural": entry.msgid_plural,
        # Both gettext source forms, preserved as distinct values (never merged, and never
        # inferred from a translation slot index).
        "source_forms": entry_source_forms(entry),
        "slot_count": entry_slot_count(entry),
        # Physical translation-slot indices: `[0]` for a singular entry (bare `msgstr`), the
        # declared `msgstr[n]` set for a plural entry.
        "slot_indices": _declared_slot_indices(entry),
        # Plural slots only. A singular entry has no plural slots at all, so this stays
        # empty rather than pretending its lone `msgstr` is "plural form 0".
        "plural_indices": entry_plural_indices(entry) if is_plural_entry(entry) else [],
        "nplurals": declared_nplurals,
        "plural": is_plural_entry(entry),
        "flags": sorted(entry.flags()),
        "references": [
            line[2:].strip() for line in entry.comments if line.startswith("#:")
        ],
        "extracted_comments": [line[2:].strip() for line in entry.comments if line.startswith("#.")],
        "translator_comments": [
            line[1:].strip()
            for line in entry.comments
            if line.startswith("#") and not line.startswith(("#.", "#:", "#,", "#|", "#~"))
        ],
        "previous_msgid": next(
            (line[2:].strip() for line in entry.comments if line.startswith("#|")), None
        ),
    }


def _slot_source_text(entry: CatalogEntry, slot: int) -> str:
    """Source text of ONE indexed translation slot.

    gettext plural semantics: a plural entry is a single translation unit whose source
    consists of two forms (`msgid` singular form and `msgid_plural` plural form), and whose
    `msgstr[n]` fields are the target-language plural **categories** selected by that
    language's own `Plural-Forms` expression. Category index `n` therefore carries *no*
    universal grammatical meaning — it is not "singular" or "plural" and it does not map
    1:1 onto a source form.

    Consequently every indexed slot is sourced from the plural form (`msgid_plural`) — the
    form being pluralized — and the singular form stays available as its own preserved
    source form on the node (`locator_json.source_forms`, breadcrumb, context identity).
    Slot 0 is not special-cased. Singular (non-plural) entries keep `msgid` unchanged.
    """
    if not is_plural_entry(entry):
        return entry.msgid
    return entry.msgid_plural if entry.msgid_plural is not None else entry.msgid


def _declared_slot_indices(entry: CatalogEntry) -> list[int]:
    """Physical translation-slot indices of an entry, in catalog order.

    Singular entries declare exactly one bare `msgstr` slot (index 0); plural entries declare
    the exact `msgstr[n]` index set validated by the catalog reader.
    """
    if is_plural_entry(entry):
        return entry_plural_indices(entry)
    return [0] if entry.field("msgstr") is not None else []


def _slot_field_map(entry: CatalogEntry) -> dict[int, Any]:
    """Map each declared slot index to its physical `msgstr` field."""
    if is_plural_entry(entry):
        return plural_slot_field_map(entry)
    bare = entry.field("msgstr")
    return {0: bare} if bare is not None else {}


def _validate_imported_target(
    source_tagged: str,
    target_raw: str,
    source_registry: dict[str, Any],
) -> tuple[str | None, str]:
    """Structural + placeholder validation of a catalog ``msgstr`` against its slot source.

    The target is tagged with a throw-away registry, then remapped onto the slot's source
    codes by token identity (translators may reorder placeholders, but never add or drop
    them). A failure means the file's ``msgstr`` stays untouched.
    """
    from app.filters.base import tag_text_with_icu_protection as _tag

    target_registry: dict[str, Any] = {}
    target_tagged = _tag(target_raw, target_registry, [0, 0, 0])
    return remap_slot_target(source_tagged, target_tagged, source_registry, target_registry)


def parse_gettext_document(
    file_path: Path,
    filename: str,
    *,
    source_locale: str,
    target_locale: str | None = None,
    segmentation_profile_version: str = PROFILE_VERSION_DEFAULT,
    extraction_options: dict[str, Any] | None = None,
    settings: Settings,
) -> ParsedDocxResult:
    """Parse a PO/POT catalog into canonical CAT nodes and segments."""
    _ = extraction_options
    detected = detect_and_validate_document(file_path, filename, settings)
    text, had_bom, _raw_bytes = validate_utf8_text_document_safety(
        file_path, filename, settings, check_html_dtd=False
    )
    catalog: GettextCatalog = load_catalog(
        text, filename, max_entries=settings.max_gettext_entries
    )

    is_template = detected.detected_format == "pot"
    warnings: list[dict[str, Any]] = []
    nodes: list[ExtractedNodeData] = []
    node_order = 0
    global_seg_ordinal = 0

    project_tgt = canonicalize_bcp47(target_locale) if target_locale else None
    catalog_lang = canonicalize_bcp47(catalog.language) if catalog.language else None
    declared_nplurals = catalog.declared_nplurals

    stats_extra: dict[str, Any] = {
        "profile": detected.detected_format,
        "template": is_template,
        "catalog_language": catalog.language or None,
        "charset": catalog.charset or None,
        "plural_slots": catalog.plural_slots,
        "nplurals": declared_nplurals,
        "plural_forms_declared": declared_nplurals is not None,
        "entries": 0,
        "translatable_entries": 0,
        "plural_entries": 0,
        "obsolete_entries": 0,
        "fuzzy_entries": 0,
        "untranslated_entries": 0,
        "targets_imported": 0,
        "targets_rejected": 0,
        "placeholder_tokens": 0,
        "accelerator_markers": 0,
        "had_bom": had_bom,
        "had_crlf": catalog.had_crlf,
        "filter_id": detected.filter_id,
    }

    if not catalog.header:
        warnings.append(
            {
                "code": "gettext.missing_header",
                "part_name": filename,
                "message": (
                    "Catalog has no parseable header entry (msgid \"\"); language and "
                    "plural metadata are unknown, so plural slot counts follow the "
                    "entries themselves."
                ),
            }
        )
    else:
        charset = catalog.charset.upper()
        if charset and charset not in {"UTF-8", "UTF8"}:
            warnings.append(
                {
                    "code": "gettext.non_utf8_charset",
                    "part_name": filename,
                    "message": (
                        f"Header declares charset '{catalog.charset}'; the file content is "
                        "UTF-8 and exports are written as UTF-8. Update the header charset "
                        "to UTF-8 for tooling consistency."
                    ),
                }
            )
        if catalog_lang is None:
            warnings.append(
                {
                    "code": "gettext.missing_language",
                    "part_name": filename,
                    "message": (
                        "Header has no 'Language:' field; the catalog is treated as a source "
                        "resource and existing msgstr values are not imported as targets."
                    ),
                }
            )
        elif project_tgt is None or catalog_lang != project_tgt:
            warnings.append(
                {
                    "code": "gettext.catalog_language_mismatch",
                    "part_name": filename,
                    "message": (
                        f"Catalog language '{catalog.language}' does not match the project "
                        f"target locale '{target_locale or '(unset)'}'; existing msgstr values "
                        "were NOT imported (left untouched in the source file)."
                    ),
                }
            )
        if catalog_lang is not None and catalog_lang == canonicalize_bcp47(source_locale):
            warnings.append(
                {
                    "code": "gettext.catalog_matches_source_locale",
                    "part_name": filename,
                    "message": (
                        f"Catalog language '{catalog.language}' equals the project source "
                        "locale; the file is treated as a source catalog and its msgstr "
                        "values are not imported as translations."
                    ),
                }
            )

    for entry in catalog.entries:
        stats_extra["entries"] += 1

        if entry.obsolete:
            stats_extra["obsolete_entries"] += 1
            node_order += 1
            nodes.append(
                ExtractedNodeData(
                    order_index=node_order,
                    node_type="po_obsolete",
                    story_kind="gettext_obsolete",
                    part_name=filename,
                    structural_path=f"obsolete#{entry.position}",
                    breadcrumb=f"{filename} / obsolete entry #{entry.position + 1} (preserved)",
                    locator_json={
                        "kind": "po_obsolete",
                        "position": entry.position,
                        "raw_lines": len(entry.obsolete_lines),
                    },
                    translatable=False,
                    segments=[],
                )
            )
            continue

        if entry.is_header:
            node_order += 1
            nodes.append(
                ExtractedNodeData(
                    order_index=node_order,
                    node_type="po_header",
                    story_kind="gettext_header",
                    part_name=filename,
                    structural_path="header",
                    breadcrumb=f"{filename} / catalog header (metadata, preserved)",
                    locator_json={
                        "kind": "po_header",
                        "header": dict(catalog.header),
                        "position": entry.position,
                    },
                    translatable=False,
                    segments=[],
                )
            )
            continue

        stats_extra["translatable_entries"] += 1
        if is_plural_entry(entry):
            stats_extra["plural_entries"] += 1
        flags = entry.flags()
        is_fuzzy = "fuzzy" in flags
        if is_fuzzy:
            stats_extra["fuzzy_entries"] += 1

        structural_path = catalog_entry_key(entry.msgctxt, entry.msgid)
        slot_count = entry_slot_count(entry)
        slot_indices = _declared_slot_indices(entry)
        slot_fields = _slot_field_map(entry)
        registry: dict[str, Any] = {}
        counters = [0, 0, 0]
        segments: list[Any] = []
        glue_plan: list[dict[str, Any]] = []

        for slot in slot_indices:
            raw_source = _slot_source_text(entry, slot)
            if _ACCELERATOR_RE.search(raw_source):
                stats_extra["accelerator_markers"] += 1
            tagged = tag_text_with_icu_protection(
                raw_source,
                registry,
                counters,
                error_code=DiagnosticErrorCode.PO_UNSUPPORTED_STRUCTURE,
            )
            slot_segments, slot_glue, global_seg_ordinal = build_segments_for_tagged_block(
                tagged_block_text=tagged,
                tag_registry=registry,
                part_name=filename,
                structural_path=structural_path,
                source_locale=source_locale,
                segmentation_profile_version=segmentation_profile_version,
                starting_global_ordinal=global_seg_ordinal,
                segment_sentences=False,
                ordinal_in_node_override=slot,
            )
            if not slot_segments:
                continue
            segment = slot_segments[0]
            segments.append(segment)
            glue_plan.extend(slot_glue)

            # Optional carry-over of the msgstr declared for THIS index.
            slot_field = slot_fields.get(slot)
            if slot_field is not None:
                existing = slot_field.value
                if existing.strip():
                    if is_fuzzy:
                        pass  # reported below; fuzzy targets are never imported
                    elif catalog_lang is None or project_tgt is None or catalog_lang != project_tgt:
                        pass  # already reported once at file level
                    else:
                        target_tagged, reason = _validate_imported_target(
                            tagged, existing, registry
                        )
                        if target_tagged is not None:
                            index = len(segments) - 1
                            segments[index] = replace(
                                segments[index],
                                initial_target=target_tagged,
                                initial_origin="import",
                                initial_status="translated",
                            )
                            stats_extra["targets_imported"] += 1
                        else:
                            stats_extra["targets_rejected"] += 1
                            warnings.append(
                                {
                                    "code": "gettext.target_rejected",
                                    "part_name": filename,
                                    "message": (
                                        f"msgstr for '{entry.msgid[:60]}' (slot {slot}) failed "
                                        f"structural/placeholder validation ({reason}) and was "
                                        "not imported; the source file keeps it untouched."
                                    ),
                                }
                            )
                else:
                    stats_extra["untranslated_entries"] += 1

        if not segments:
            continue

        stats_extra["placeholder_tokens"] += sum(
            1 for spec in registry.values() if spec.kind == "placeholder"
        )

        crumb = f"{filename} / {entry.msgid[:60] or '(empty msgid)'}"
        if entry.msgctxt:
            crumb = f"{filename} / {entry.msgctxt}: {entry.msgid[:60]}"
        if is_plural_entry(entry):
            # Both preserved source forms are shown: the plural slot segments are sourced
            # from `msgid_plural`, so the singular form must stay visible as context.
            crumb += f" ⇄ {(entry.msgid_plural or '')[:60]} (plural, {slot_count} forms)"

        node_order += 1
        nodes.append(
            ExtractedNodeData(
                order_index=node_order,
                node_type="po_entry",
                story_kind="gettext_po" if not is_template else "gettext_pot",
                part_name=filename,
                structural_path=structural_path,
                breadcrumb=crumb,
                locator_json={
                    "kind": "po_entry",
                    "position": entry.position,
                    "structural_key": structural_path,
                    "plural": is_plural_entry(entry),
                    "slot_count": slot_count,
                    "glue_plan": glue_plan,
                    "tag_registry": serialize_tag_registry(registry),
                    # Distinct 101% context for entries that share a plural source form but
                    # differ in their singular form (the plural form is the segment source).
                    **({"context_key": entry.msgid} if is_plural_entry(entry) else {}),
                    **_layout(entry, declared_nplurals=declared_nplurals),
                },
                translatable=True,
                segments=segments,
            )
        )

    # Aggregate warnings (deduplicated per file by finalize_parsed_document).
    if stats_extra["obsolete_entries"]:
        warnings.append(
            {
                "code": "gettext.obsolete_entries_preserved",
                "part_name": filename,
                "message": (
                    f"{stats_extra['obsolete_entries']} obsolete (#~) entr"
                    f"{'y' if stats_extra['obsolete_entries'] == 1 else 'ies'} preserved "
                    "verbatim and excluded from translation."
                ),
            }
        )
    if stats_extra["fuzzy_entries"]:
        warnings.append(
            {
                "code": "gettext.fuzzy_targets_skipped",
                "part_name": filename,
                "message": (
                    f"{stats_extra['fuzzy_entries']} entr"
                    f"{'y' if stats_extra['fuzzy_entries'] == 1 else 'ies'} flagged "
                    "'fuzzy': sources are extracted for review, but their stale msgstr "
                    "values were not imported as translations."
                ),
            }
        )
    if stats_extra["untranslated_entries"]:
        warnings.append(
            {
                "code": "gettext.untranslated_entries",
                "part_name": filename,
                "message": (
                    f"{stats_extra['untranslated_entries']} translation slot(s) are empty "
                    "in the catalog (untranslated)."
                ),
            }
        )
    if stats_extra["plural_entries"] and declared_nplurals is None:
        warnings.append(
            {
                "code": "gettext.plural_forms_undeclared",
                "part_name": filename,
                "message": (
                    f"{stats_extra['plural_entries']} plural entry(ies) are present but the "
                    "header declares no numeric 'Plural-Forms: nplurals=…'. Each entry's own "
                    "msgstr[n] index set is preserved verbatim (contiguous indices required); "
                    "no plural-form count is assumed or added."
                ),
            }
        )
    if is_template:
        warnings.append(
            {
                "code": "gettext.template_source",
                "part_name": filename,
                "message": (
                    "POT template imported as a source resource: templates carry no "
                    "translations, so translated export produces a target .po catalog."
                ),
            }
        )
    if stats_extra["accelerator_markers"]:
        warnings.append(
            {
                "code": "gettext.accelerator_markers",
                "part_name": filename,
                "message": (
                    f"{stats_extra['accelerator_markers']} string(s) contain '&'/underscore "
                    "accelerator markers. They are carried as plain text (no accelerator "
                    "alignment checks are performed)."
                ),
            }
        )

    result = finalize_parsed_document(detected=detected, nodes=nodes, warnings=warnings)
    result.stats["gettext"] = stats_extra
    return result


__all__ = [
    "catalog_entry_key",
    "parse_gettext_document",
]
