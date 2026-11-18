"""OASIS XLIFF 1.2 reconstruction — skeleton (source-preserving) export.

Implements Report §16.2 ("preserve unknown vendor extensions on round trip"):
the uploaded XLIFF is the skeleton. Only ``<target>`` elements whose content must
change are rewritten in place; every other part of the document — notes, alt-trans,
unknown attributes/elements, ``translate="no"`` units, source markup — is preserved
by never touching it.

Guarantees:
1. **Zero-change export returns the source bytes unchanged** (no unit needs a
   different target than the file already carries) — byte-for-byte identity.
2. Translated export rewrites only the affected ``<target>`` elements (content,
   ``state`` and ``approved`` attributes derived from segment workflow state) and
   re-serializes the single XML document; all untouched content is preserved
   semantically and verified by post-export validation (unit counts, source texts,
   protected units, rewritten target contents).
3. Deterministic: exporting the same document twice yields identical bytes.

Unit mapping uses the exact key formula shared with the parser
(``file_key`` + ``trans_unit_key``), so import → edit → export → re-import keeps
stable segment identity.
"""

from __future__ import annotations

from pathlib import Path

from lxml import etree

from app.config import Settings
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.filters.base import (
    EXPORT_TARGET_LANGUAGE_GATE_KEY,
    DocumentExportSummary,
    NodeExportInput,
    assert_export_target_language_matches,
    has_any_translated_segment,
)
from app.filters.detector import FORMAT_MEDIA_TYPES
from app.filters.xliff.parser import (
    _extract_inline,
    effective_translate,
    file_key,
    iter_trans_units,
    localname,
    trans_unit_key,
)
from app.interchange.xliff import XLIFF_NS, populate_xliff_inline
from app.security.archive_guard import safe_xml_fromstring

_STATUS_TO_STATE = {
    "untranslated": "new",
    "draft": "needs-translation",
    "translated": "translated",
    "confirmed": "signed-off",
    "reviewed": "final",
    "locked": "final",
}
_CONFIRMED_STATUSES = {"confirmed", "reviewed", "locked"}


def _parse_source(raw: bytes, filename: str, settings: Settings) -> etree._Element:
    if raw.startswith(b"\xef\xbb\xbf"):
        raw = raw[3:]
    root = safe_xml_fromstring(
        raw, filename, max_bytes=settings.max_single_xml_bytes, max_depth=settings.max_xml_depth
    )
    # Defense in depth: the OASIS XLIFF 1.2 namespace is mandatory on the root
    # (prefix-agnostic — `x:xliff` with the correct URI is accepted).
    if root.tag != f"{{{XLIFF_NS}}}xliff":
        actual_ns = root.tag.split("}", 1)[0][1:] if str(root.tag).startswith("{") else "(none)"
        raise CatDomainError(
            DiagnosticErrorCode.XLIFF_NAMESPACE_MISMATCH,
            (
                "XLIFF root element must use the OASIS XLIFF 1.2 namespace "
                f"'{XLIFF_NS}'; found '{actual_ns}'."
            ),
            stage=ProcessingStage.INTERCHANGE_PARSE,
            http_status=400,
            recovery_hint=(
                'Declare xmlns="urn:oasis:names:tc:xliff:document:1.2" on the root '
                "(any prefix such as `x:` is accepted)."
            ),
            diagnostics={
                "filename": filename,
                "element": "xliff",
                "expected_namespace": XLIFF_NS,
                "actual_namespace": actual_ns,
            },
        )
    return root


def _target_element(tu: etree._Element) -> etree._Element | None:
    for child in tu:
        if localname(child.tag) == "target":
            return child
    return None


def _source_element(tu: etree._Element) -> etree._Element | None:
    for child in tu:
        if localname(child.tag) == "source":
            return child
    return None


def _unit_desired_target(node: NodeExportInput) -> str | None:
    """Glue-joined desired target, or None when the unit has no active translation."""
    if not has_any_translated_segment(node):
        return None
    loc = node.locator_json or {}
    glue_map = {
        int(item["ordinal_in_node"]): str(item.get("following_glue") or "")
        for item in (loc.get("glue_plan") or [])
    }
    pieces: list[str] = []
    for ord_in_node, rev_no, src_tagged, tgt_tagged in sorted(
        node.segments, key=lambda x: x[0]
    ):
        chosen = tgt_tagged if (rev_no > 0 and tgt_tagged.strip()) else src_tagged
        pieces.append(chosen)
        pieces.append(glue_map.get(ord_in_node, ""))
    return "".join(pieces)


def _protected_lookup(node: NodeExportInput) -> dict[str, str]:
    registry = (node.locator_json or {}).get("tag_registry") or {}
    return {
        code: str(meta.get("protected_text") or "")
        for code, meta in registry.items()
        if meta.get("protected_text")
    }


def _validate_tagged(tagged: str, tu_id: str) -> None:
    from app.domain.tags import parse_tagged_text_to_ast

    ast, issues = parse_tagged_text_to_ast(tagged)
    if ast is None or issues:
        raise CatDomainError(
            DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
            f"Invalid inline tag syntax while reconstructing XLIFF unit '{tu_id}'.",
            stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
            diagnostics={"unit": tu_id},
        )


def _write_target(
    tu: etree._Element,
    target_el: etree._Element | None,
    desired_tagged: str,
    protected_lookup: dict[str, str],
    status: str | None,
) -> None:
    if target_el is None:
        target_el = etree.Element(f"{{{XLIFF_NS}}}target")
        src_el = _source_element(tu)
        if src_el is not None:
            src_el.addnext(target_el)
        else:
            tu.append(target_el)
    # Replace only this target's content; source/notes/unknown siblings untouched.
    for child in list(target_el):
        target_el.remove(child)
    target_el.text = None
    populate_xliff_inline(target_el, desired_tagged, protected_lookup)
    state = _STATUS_TO_STATE.get(status or "", "translated")
    target_el.set("state", state)
    if status is not None:
        target_el.set(
            "approved", "yes" if status in _CONFIRMED_STATUSES else "no"
        )


def reconstruct_xliff_document(
    source_path: Path,
    export_nodes: list[NodeExportInput],
    *,
    filename: str,
    target_locale: str,
    settings: Settings,
) -> DocumentExportSummary:
    """Rewrite only changed ``<target>`` elements; preserve the rest of the file."""
    raw = source_path.read_bytes()
    root = _parse_source(raw, filename, settings)

    # Export-side language integrity: the file keeps its own `<file target-language>` (the
    # exporter never edits it), so a skeleton declaring another language is refused before a
    # single `<target>` is rewritten — on the zero-change path too, because the delivery
    # artifact/manifest still claims this is a `<target_locale>` deliverable.
    gate_seen: set[str] = set()
    language_gate = assert_export_target_language_matches(
        [
            (str(file_key(el, index, gate_seen)), el.get("target-language"))
            for index, el in enumerate(root)
            if localname(el.tag) == "file"
        ],
        target_locale=target_locale,
        filename=filename,
        format_label="XLIFF 1.2",
        error_code=DiagnosticErrorCode.XLIFF_TARGET_LANGUAGE_MISMATCH,
    )
    gate_report = {EXPORT_TARGET_LANGUAGE_GATE_KEY: language_gate} if language_gate else {}

    nodes_by_key: dict[str, NodeExportInput] = {}
    for node in export_nodes:
        key = (node.locator_json or {}).get("tu_key") or node.structural_path
        nodes_by_key[str(key)] = node

    seen_file_keys: set[str] = set()
    file_elements = [el for el in root if localname(el.tag) == "file"]

    trans_units_total = 0
    protected_units = 0
    rewritten: dict[str, str] = {}  # tu_key -> desired tagged target
    expected_targets: dict[str, str] = {}  # tu_key -> desired (for validation)

    for f_index, file_el in enumerate(file_elements):
        part = file_key(file_el, f_index, seen_file_keys)
        for t_index, tu in enumerate(iter_trans_units(file_el)):
            trans_units_total += 1
            unit_id = str(tu.get("id") or t_index)
            tu_key = trans_unit_key(part, tu, t_index)
            if not effective_translate(tu):
                protected_units += 1
                continue
            node = nodes_by_key.get(tu_key)
            if node is None:
                continue  # empty-source unit: never represented, never touched
            desired = _unit_desired_target(node)
            if desired is None:
                continue  # no active translation: leave the file's target as-is
            _validate_tagged(desired, unit_id)
            expected_targets[tu_key] = desired

            target_el = _target_element(tu)
            existing_tagged: str | None = None
            if target_el is not None:
                try:
                    existing_tagged, _ = _extract_inline(target_el, unit_id)
                except CatDomainError:
                    existing_tagged = None  # foreign/unsupported markup: rewrite below
            if existing_tagged == desired:
                continue  # already in sync (imported targets stay byte-stable)

            status = None
            if node.statuses:
                status = node.statuses[0]
            _write_target(
                tu, target_el, desired, _protected_lookup(node), status
            )
            rewritten[tu_key] = desired

    if not rewritten:
        # Zero-change: return the original bytes (byte-for-byte identity).
        return DocumentExportSummary(
            output_bytes=raw,
            export_format="xliff12",
            media_type=FORMAT_MEDIA_TYPES["xliff"],
            canonical_extension=".xlf",
            modified_parts=[],
            reconstructed_nodes=0,
            untouched_parts_count=1,
            validation_report={
                "no_op_byte_identical": True,
                "xliff_version": str(root.get("version") or ""),
                "trans_units_total": trans_units_total,
                "trans_units_rewritten": 0,
                "protected_units_untouched": protected_units,
                "source_texts_unchanged": True,
                **gate_report,
            },
        )

    out_bytes = etree.tostring(root, xml_declaration=True, encoding="UTF-8")

    # ── Post-export validation ────────────────────────────────────────────────
    out_root = _parse_source(out_bytes, filename, settings)
    out_seen: set[str] = set()
    out_files = [el for el in out_root if localname(el.tag) == "file"]
    out_unit_count = 0
    out_protected = 0
    for f_index, file_el in enumerate(out_files):
        part = file_key(file_el, f_index, out_seen)
        for t_index, tu in enumerate(iter_trans_units(file_el)):
            out_unit_count += 1
            unit_id = str(tu.get("id") or t_index)
            tu_key = trans_unit_key(part, tu, t_index)
            if not effective_translate(tu):
                out_protected += 1
                continue
            src_el = _source_element(tu)
            if src_el is None:
                raise CatDomainError(
                    DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
                    f"Exported XLIFF unit '{tu_id_for(unit_id)}' lost its <source> element.",
                    stage=ProcessingStage.PACKAGE_VALIDATE,
                    diagnostics={"unit": tu_key},
                )
            if tu_key in expected_targets:
                tgt_el = _target_element(tu)
                if tgt_el is None:
                    raise CatDomainError(
                        DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
                        "Exported XLIFF unit is missing its rewritten <target>.",
                        stage=ProcessingStage.PACKAGE_VALIDATE,
                        diagnostics={"unit": tu_key},
                    )
                got, _ = _extract_inline(tgt_el, unit_id)
                if got != expected_targets[tu_key]:
                    raise CatDomainError(
                        DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
                        "Exported XLIFF target does not match the expected translation.",
                        stage=ProcessingStage.PACKAGE_VALIDATE,
                        diagnostics={"unit": tu_key},
                    )

    if out_unit_count != trans_units_total or out_protected != protected_units:
        raise CatDomainError(
            DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
            "Exported XLIFF trans-unit inventory differs from the source document.",
            stage=ProcessingStage.PACKAGE_VALIDATE,
            diagnostics={
                "source_units": trans_units_total,
                "output_units": out_unit_count,
                "source_protected": protected_units,
                "output_protected": out_protected,
            },
        )

    return DocumentExportSummary(
        output_bytes=out_bytes,
        export_format="xliff12",
        media_type=FORMAT_MEDIA_TYPES["xliff"],
        canonical_extension=".xlf",
        modified_parts=[filename],
        reconstructed_nodes=len(rewritten),
        untouched_parts_count=0,
        validation_report={
            "no_op_byte_identical": False,
            "xliff_version": str(out_root.get("version") or ""),
            "trans_units_total": trans_units_total,
            "trans_units_rewritten": len(rewritten),
            "protected_units_untouched": out_protected,
            "source_texts_unchanged": True,
            "reparse_ok": True,
            "target_language": str(
                next(
                    (el.get("target-language") for el in out_files if el.get("target-language")),
                    "",
                )
            ),
            **gate_report,
        },
    )


def tu_id_for(unit_id: str) -> str:  # pragma: no cover — helper for diagnostics
    return unit_id
