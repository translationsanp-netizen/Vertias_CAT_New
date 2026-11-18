"""GNU gettext PO/POT reconstruction — structure-preserving round-trip export.

The uploaded catalog is the skeleton: only the ``msgstr`` slots that carry an active
translation are rewritten. Comments (all five families), references, flags, previous
values, obsolete blocks, the header block, entry order, quoting style, escapes, BOM and
line endings are preserved because untouched fields are re-emitted from their **original
physical lines**.

Guarantees:
1. **Zero-change export returns the source bytes unchanged** (byte-for-byte).
2. Translated export rewrites only the affected slots; a translated ``.pot`` template is
   promoted to a target ``.po`` catalog (reported, never silent) and — only when the
   template header has no ``Language:`` field — that one header line is added and
   reported.
3. Plural slot counts are never changed: a slot index that the catalog does not declare
   fails closed instead of being invented, and slots with no translation keep their
   original (often empty) value.
4. Post-export validation re-parses the output with the same hardened catalog reader and
   proves: identical entry/comment/obsolete structure, identical values for every
   untouched field, exact requested value for every rewritten slot, preserved
   placeholder tokens, and byte-stable re-serialization (determinism + re-import).
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

from app.config import Settings
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.domain.tags import parse_tagged_text_to_ast
from app.filters.base import (
    EXPORT_TARGET_LANGUAGE_GATE_KEY,
    DocumentExportSummary,
    NodeExportInput,
    assert_export_target_language_matches,
    has_any_translated_segment,
)
from app.filters.detector import FORMAT_MEDIA_TYPES
from app.filters.gettext.catalog import (
    GettextCatalog,
    entry_plural_indices,
    entry_slot_count,
    load_catalog,
    plural_slot_field_map,
    serialize_catalog,
)
from app.filters.gettext.parser import catalog_entry_key
from app.filters.json_filter.exporter import _render_json_value_from_ast
from app.security.archive_guard import (
    UTF8_BOM,
    validate_utf8_text_document_safety,
)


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
    """Placeholder/inline-token identities present in a tagged string.

    Compared by *protected text* rather than by tag code so that a translator may
    legitimately reorder placeholders without tripping validation.
    """
    ast, issues = parse_tagged_text_to_ast(tagged)
    if ast is None or issues:
        return ["<unparsable>"]
    tokens: list[str] = []

    def _walk(items: list[Any]) -> None:
        for item in items:
            code = getattr(item, "tag_code", None)
            if code:
                meta = (tag_registry or {}).get(str(code)) or {}
                tokens.append(str(meta.get("protected_text") or meta.get("display_label") or code))
            children = getattr(item, "children", None)
            if children:
                _walk(list(children))

    _walk(ast)
    return sorted(tokens)


def _slot_field_map(entry: Any) -> dict[int, Any]:
    """Physical `msgstr` index -> field for an entry (bare msgstr is index 0)."""
    if entry.field("msgid_plural") is not None:
        return plural_slot_field_map(entry)
    bare = entry.field("msgstr")
    return {0: bare} if bare is not None else {}


def _render_slot(node: NodeExportInput, slot: int, rev_no: int, src: str, tgt: str) -> str:
    """Render one slot's target (reuses the platform's tagged-AST renderer)."""
    single = replace(
        node,
        locator_json={**(node.locator_json or {}), "glue_plan": [], "leading_ws": "", "trailing_ws": ""},
        segments=[(slot, rev_no, src, tgt)],
    )
    return _render_json_value_from_ast(single)


def _header_text_with_language(header_value: str, locale: str) -> str:
    """Return the header msgstr with a `Language:` line inserted (gettext convention)."""
    gettext_locale = locale.replace("-", "_")
    lines = header_value.split("\n")
    out: list[str] = []
    inserted = False
    for line in lines:
        if not line:
            continue
        if line.lower().startswith("language:") and not inserted:
            out.append(f"Language: {gettext_locale}")
            inserted = True
            continue
        out.append(line)
        if not inserted and line.lower().startswith("project-id-version"):
            out.append(f"Language: {gettext_locale}")
            inserted = True
    if not inserted:
        out.append(f"Language: {gettext_locale}")
    return "".join(f"{line}\n" for line in out)


def _verify_catalog_roundtrip(
    original: GettextCatalog,
    rebuilt: GettextCatalog,
    expected_slots: dict[str, dict[int, str]],
) -> None:
    """Fail closed unless structure survived and every rewritten slot is exact."""
    if len(original.entries) != len(rebuilt.entries):
        raise _verification_error(
            "PO export validation failed: catalog entry count changed "
            f"({len(original.entries)} -> {len(rebuilt.entries)}).",
            reason="entry_count_changed",
        )
    if original.trailing_newline != rebuilt.trailing_newline:
        raise _verification_error(
            "PO export validation failed: trailing-newline convention changed.",
            reason="trailing_newline_changed",
        )
    if original.prefix_lines != rebuilt.prefix_lines:
        raise _verification_error(
            "PO export validation failed: leading catalog lines were modified.",
            reason="prefix_changed",
        )

    for index, (before, after) in enumerate(zip(original.entries, rebuilt.entries)):
        if before.obsolete != after.obsolete:
            raise _verification_error(
                f"PO export validation failed: entry #{index + 1} obsolete status changed.",
                reason="obsolete_status_changed",
                entry=index + 1,
            )
        if before.obsolete:
            if before.obsolete_lines != after.obsolete_lines:
                raise _verification_error(
                    f"PO export validation failed: obsolete block #{index + 1} changed.",
                    reason="obsolete_block_changed",
                    entry=index + 1,
                )
            continue
        if before.comments != after.comments:
            raise _verification_error(
                f"PO export validation failed: comment lines of entry #{index + 1} changed.",
                reason="comments_changed",
                entry=index + 1,
            )
        if before.msgctxt != after.msgctxt or before.msgid != after.msgid:
            raise _verification_error(
                f"PO export validation failed: catalog identity of entry #{index + 1} changed.",
                reason="identity_changed",
                entry=index + 1,
            )
        if before.msgid_plural != after.msgid_plural:
            raise _verification_error(
                f"PO export validation failed: msgid_plural of entry #{index + 1} changed.",
                reason="plural_source_changed",
                entry=index + 1,
            )
        if entry_slot_count(before) != entry_slot_count(after):
            raise _verification_error(
                "PO export validation failed: plural slot count of entry "
                f"#{index + 1} changed ({entry_slot_count(before)} -> "
                f"{entry_slot_count(after)}).",
                reason="plural_slot_count_changed",
                entry=index + 1,
            )
        before_indices = entry_plural_indices(before)
        after_indices = entry_plural_indices(after)
        if before_indices != after_indices:
            raise _verification_error(
                "PO export validation failed: the plural index set of entry "
                f"#{index + 1} changed ({before_indices} -> {after_indices}).",
                reason="plural_index_set_changed",
                entry=index + 1,
            )

        key = None
        if not before.is_header:
            key = catalog_entry_key(before.msgctxt, before.msgid)
        expected = expected_slots.get(key or ("header" if before.is_header else ""), {})

        before_slots = {f.index: f for f in before.msgstr_slots()}
        after_slots = {f.index: f for f in after.msgstr_slots()}
        if set(before_slots) != set(after_slots):
            raise _verification_error(
                "PO export validation failed: the msgstr field set of entry "
                f"#{index + 1} changed ({sorted(before_slots, key=str)} -> "
                f"{sorted(after_slots, key=str)}).",
                reason="msgstr_field_set_changed",
                entry=index + 1,
            )
        for slot_key, bf in before_slots.items():
            af = after_slots[slot_key]
            # A bare `msgstr` is slot index 0 (matching the segment's ordinal_in_node).
            slot_index = 0 if slot_key is None else slot_key
            if slot_index in expected:
                if af.value != expected[slot_index]:
                    raise _verification_error(
                        "PO export validation failed: rewritten msgstr does not match the "
                        "requested translation.",
                        reason="translated_value_mismatch",
                        msgid=before.msgid[:120],
                        slot=slot_index,
                    )
            elif bf.value != af.value:
                raise _verification_error(
                    "PO export validation failed: an untouched msgstr was modified.",
                    reason="untouched_value_changed",
                    msgid=before.msgid[:120],
                    slot=slot_index,
                )


def reconstruct_gettext_document(
    file_path: Path,
    export_nodes: list[NodeExportInput],
    *,
    filename: str,
    target_locale: str,
    settings: Settings,
) -> DocumentExportSummary:
    """Reconstruct a translated PO/POT catalog with structure preservation."""
    text, had_bom, raw_bytes = validate_utf8_text_document_safety(
        file_path, filename, settings, check_html_dtd=False
    )
    source_is_template = Path(filename).suffix.lower() == ".pot"
    source_format = "pot" if source_is_template else "po"

    # Export-side language integrity: gettext tooling loads a catalog under its own ``Language:``
    # header, which this exporter never overwrites (only a *missing* line is added, for
    # templates). A catalog declaring another language is therefore refused before a single
    # ``msgstr`` is written — on the zero-change path too, because the delivery artifact/manifest
    # would still claim it is a ``target_locale`` deliverable.
    catalog = load_catalog(text, filename, max_entries=settings.max_gettext_entries)
    language_gate = assert_export_target_language_matches(
        [("header", catalog.header.get("language"))],
        target_locale=target_locale,
        filename=filename,
        format_label="gettext PO",
        error_code=DiagnosticErrorCode.PO_TARGET_LANGUAGE_MISMATCH,
        attribute_label="Language",
    )
    gate_report = {EXPORT_TARGET_LANGUAGE_GATE_KEY: language_gate} if language_gate else {}

    translated_nodes = [nd for nd in export_nodes if has_any_translated_segment(nd)]

    if not translated_nodes:
        # Zero-change: return the original bytes (byte-for-byte identity).
        return DocumentExportSummary(
            output_bytes=raw_bytes,
            export_format=source_format,
            media_type=FORMAT_MEDIA_TYPES[source_format],
            canonical_extension=f".{source_format}",
            modified_parts=[],
            reconstructed_nodes=0,
            untouched_parts_count=1,
            validation_report={
                "valid": True,
                "format": source_format,
                "byte_identical_noop": True,
                **gate_report,
            },
        )

    by_key: dict[str, Any] = {}
    for entry in catalog.entries:
        if entry.obsolete or entry.is_header:
            continue
        by_key[catalog_entry_key(entry.msgctxt, entry.msgid)] = entry

    expected_slots: dict[str, dict[int, str]] = {}
    translated_slot_count = 0
    rewritten_entries: list[str] = []

    for nd in translated_nodes:
        loc = nd.locator_json or {}
        if loc.get("kind") != "po_entry":
            continue  # header/obsolete inventory nodes are never rewritten
        key = str(loc.get("structural_key") or nd.structural_path)
        entry = by_key.get(key)
        if entry is None:
            raise _reconstruction_error(
                "PO export cannot locate the catalog entry for an exported node; the source "
                "file and the stored model disagree.",
                structural_path=key,
                msgid=str(loc.get("msgid") or "")[:120],
            )
        # Slot addressing is by the entry's own physical `msgstr` index: a segment's
        # ordinal_in_node IS the catalog's plural-form index (or 0 for a bare msgstr), so a
        # translation can never drift onto a different plural category.
        slot_fields = _slot_field_map(entry)

        for ordinal_in_node, rev_no, src_tagged, tgt_tagged in sorted(
            nd.segments, key=lambda item: item[0]
        ):
            if rev_no <= 0 or not str(tgt_tagged).strip():
                continue
            slot = int(ordinal_in_node)
            if slot not in slot_fields:
                raise _reconstruction_error(
                    "PO export cannot write a translation into a plural slot the catalog "
                    "does not declare (plural forms are never fabricated).",
                    structural_path=key,
                    slot=slot,
                    declared_indices=sorted(slot_fields),
                )
            tag_registry = loc.get("tag_registry") or {}
            if _protected_tokens(tgt_tagged, tag_registry) != _protected_tokens(
                src_tagged, tag_registry
            ):
                raise _verification_error(
                    "PO export refused: the segment target does not preserve the source "
                    "placeholder/inline-tag tokens.",
                    reason="placeholder_mismatch",
                    structural_path=key,
                    slot=slot,
                )
            rendered = _render_slot(nd, slot, int(rev_no), src_tagged, tgt_tagged)
            if rendered == slot_fields[slot].value:
                # Translation is identical to the value already in the file: not a change
                # (keeps zero-change exports byte-identical instead of re-encoding them).
                continue
            slot_fields[slot].new_value = rendered
            expected_slots.setdefault(key, {})[slot] = rendered
            translated_slot_count += 1
            if key not in rewritten_entries:
                rewritten_entries.append(key)

    header_language_updated = False
    if not expected_slots:
        # Every supplied translation already matches the catalog contents: true no-op.
        return DocumentExportSummary(
            output_bytes=raw_bytes,
            export_format=source_format,
            media_type=FORMAT_MEDIA_TYPES[source_format],
            canonical_extension=f".{source_format}",
            modified_parts=[],
            reconstructed_nodes=0,
            untouched_parts_count=1,
            validation_report={
                "valid": True,
                "format": source_format,
                "byte_identical_noop": True,
                "translations_already_present": translated_slot_count,
                **gate_report,
            },
        )

    if source_is_template and target_locale:
        header_entry = catalog.header_entry
        header_field = header_entry.field("msgstr") if header_entry is not None else None
        if header_field is not None and not catalog.header.get("language"):
            header_field.new_value = _header_text_with_language(
                header_field.value, target_locale
            )
            expected_slots.setdefault("header", {})[0] = header_field.new_value
            header_language_updated = True

    output_text = serialize_catalog(catalog)

    # ── Post-export verification (fail closed) ────────────────────────────────
    rebuilt = load_catalog(output_text, filename, max_entries=settings.max_gettext_entries)
    _verify_catalog_roundtrip(catalog, rebuilt, expected_slots)
    if serialize_catalog(rebuilt) != output_text:
        raise _verification_error(
            "PO export validation failed: re-serializing the output is not byte-stable "
            "(non-deterministic reconstruction).",
            reason="non_deterministic_output",
        )

    export_format = "po"
    out_bytes = (UTF8_BOM if had_bom else b"") + output_text.encode("utf-8")

    normalization_notes: list[str] = []
    if catalog.had_crlf:
        normalization_notes.append("crlf_line_endings_preserved")
    if had_bom:
        normalization_notes.append("utf8_bom_preserved")

    return DocumentExportSummary(
        output_bytes=out_bytes,
        export_format=export_format,
        media_type=FORMAT_MEDIA_TYPES[export_format],
        canonical_extension=".po",
        modified_parts=[filename],
        reconstructed_nodes=len(rewritten_entries),
        untouched_parts_count=0,
        validation_report={
            "valid": True,
            "format": export_format,
            "byte_identical_noop": False,
            "template_promoted_to_po": source_is_template,
            "header_language_updated": header_language_updated,
            "reconstructed_keys": len(rewritten_entries),
            "translated_slots_verified": translated_slot_count,
            "catalog_structure_verified": True,
            "plural_structure_verified": True,
            "comments_and_metadata_preserved": True,
            "deterministic_output": True,
            "normalization_notes": normalization_notes,
            **gate_report,
        },
    )
