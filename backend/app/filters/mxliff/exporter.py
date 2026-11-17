"""MXLIFF reconstruction — Phrase-structure-preserving export.

The uploaded MXLIFF document is the **skeleton**: only the ``<target>`` text of the units whose
translation actually changed is rewritten, together with the single state field that describes that
translation (``m:confirmed``). The ``<source>``, the whole ``<header>`` (including Phrase's CDATA
``in-ctx-preview-skel``), ``<m:extra><m:users>``, ``<m:tunit-metadata>`` /
``<m:tunit-target-metadata>``, ``<m:latest-trans-props>``, ``<m:editing-stats>``,
``<m:annotations>``, ``<m:metadata>``, the deprecated ``<m:comment>``, ``<alt-trans>``,
``<context-group>``, locked/protected units and every unknown ``m:*`` element or attribute are never
touched.

Guarantees (each one is asserted by tests, see ``tests/integration/test_mxliff_workflow.py``):

1. **Zero-change export returns the source bytes unchanged** — byte-for-byte identical, including
   the UTF-8 BOM. Nothing is re-serialised unless a segment actually changed.
2. **Translated export rewrites only the changed targets and their ``m:confirmed``**, keeping the
   Phrase unit inventory, the source text and all preserved metadata intact. Because
   re-serialisation cannot be byte-identical (see the documented limitations), the changed-export
   contract is *structural*: it is verified by re-parsing the output and comparing per-unit
   source/target signatures, state and the Phrase metadata inventory.
3. **Deterministic**: the same document exported twice yields identical bytes.
4. **Fail closed**: an unknown vendor state, an unrepresentable platform status, an unknown inline
   mark or a tag-losing translation aborts the export instead of guessing.
5. **Language integrity is enforced before anything is touched, on both paths.** Every
   ``<file target-language="…">`` must equal the authoritative project/version target locale
   (canonical BCP 47), a missing or invalid declaration is refused, a mixed-language package is
   refused, and the declarations are re-verified unchanged after reconstruction
   (``filters/mxliff/language.py``, ``MXLIFF_TARGET_LANGUAGE_MISMATCH``). The zero-change path runs
   the same gate, so it cannot bypass validation.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from lxml import etree

from app.config import Settings
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.filters.base import DocumentExportSummary, NodeExportInput
from app.filters.detector import FORMAT_MEDIA_TYPES
from app.filters.mxliff.dialect import (
    container_text,
    effective_translate,
    file_key,
    file_workflow_level,
    find_child,
    iter_files,
    iter_trans_units,
    mx_attr,
    mx_inventory,
    mx_locked,
    unit_key,
    validate_dialect_root,
)
from app.filters.mxliff.inline import MxInlineError, render_segment_text
from app.filters.mxliff.language import (
    declared_file_languages,
    validate_export_target_languages,
    verify_languages_unchanged,
)
from app.filters.mxliff.segments import (
    read_unit_state,
    status_to_confirmed,
)
from app.filters.mxliff.signature import (
    SegmentSignature,
    describe_profile,
    profiles_match,
    tagged_signature,
    text_signature,
)
from app.interchange.xliff import XLIFF_NS
from app.security.archive_guard import safe_xml_fromstring

BOM = b"\xef\xbb\xbf"
XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"


def _parse_source(
    raw: bytes, filename: str, settings: Settings
) -> tuple[etree._Element, bool]:
    had_bom = raw.startswith(BOM)
    if had_bom:
        raw = raw[3:]
    root = safe_xml_fromstring(
        raw,
        filename,
        max_bytes=settings.max_single_xml_bytes,
        max_depth=settings.max_xml_depth,
        # Phrase writes the in-context preview skeleton and mark payloads as CDATA-defined
        # XHTML/XML and expects them back as CDATA; stripping it would re-escape that payload.
        strip_cdata=False,
    )
    validate_dialect_root(root, filename)
    return root, had_bom


def _unit_inventory(
    root: etree._Element, *, settings: Settings
) -> dict[str, dict[str, Any]]:
    """Per-unit structural inventory shared by the pre- and post-export checks."""
    inventory: dict[str, dict[str, Any]] = {}
    seen_files: set[str] = set()
    for f_index, file_el in enumerate(iter_files(root)):
        part = file_key(file_el, f_index, seen_files)
        level = file_workflow_level(file_el, root)
        for t_index, tu in enumerate(
            iter_trans_units(file_el, max_group_depth=settings.max_mxliff_group_depth)
        ):
            key = unit_key(part, t_index)
            unit_id = str(tu.get("id") or "")
            source_el = find_child(tu, "source")
            target_el = find_child(tu, "target")
            source_text = (
                container_text(source_el, unit_id=unit_id, part=part, role="source")
                if source_el is not None
                else ""
            )
            target_text = (
                container_text(target_el, unit_id=unit_id, part=part, role="target")
                if target_el is not None
                else ""
            )
            source_sig = _safe_signature(source_text)
            inventory[key] = {
                "unit_id": unit_id,
                "attributes": {str(k): str(v) for k, v in tu.attrib.items()},
                "source_text": source_text,
                "source_signature": source_sig,
                "target_signature": _safe_signature(target_text),
                "protected": (not effective_translate(tu)) or mx_locked(tu),
                "level": level,
                "confirmed": (
                    str(tu.get(mx_attr("confirmed")))
                    if tu.get(mx_attr("confirmed")) is not None
                    else None
                ),
            }
    return inventory


def _safe_signature(text: str) -> SegmentSignature | None:
    """Signature of a container's text, or ``None`` when the markup is not representable."""
    if not text:
        return ("", (), ())
    try:
        return text_signature(text)
    except MxInlineError:
        return None


def _desired(node: NodeExportInput) -> tuple[str | None, str]:
    """Desired (tagged target or ``None``, platform status) for a single-segment unit."""
    statuses = list(node.statuses or [])
    ordered = sorted(node.segments, key=lambda item: item[0])
    if not ordered:
        return None, ""
    if len(ordered) > 1:
        # MXLIFF models exactly one segment per trans-unit; anything else means the caller passed
        # a different filter's export payload and must not be silently truncated.
        raise CatDomainError(
            DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
            (
                f"Phrase trans-unit '{node.node_id}' was given {len(ordered)} segments, but an "
                "MXLIFF trans-unit holds exactly one segment."
            ),
            stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
            http_status=422,
            diagnostics={"node_id": node.node_id, "segments": len(ordered)},
        )
    _ordinal, rev_no, _src, tgt_tagged = ordered[0]
    translated = rev_no > 0 and bool((tgt_tagged or "").strip())
    status = statuses[0] if statuses else ""
    return (tgt_tagged if translated else None), status or (
        "translated" if translated else "untranslated"
    )


def reconstruct_mxliff_document(
    source_path: Path,
    export_nodes: list[NodeExportInput],
    *,
    filename: str,
    target_locale: str,
    settings: Settings,
) -> DocumentExportSummary:
    raw = source_path.read_bytes()
    root, had_bom = _parse_source(raw, filename, settings)

    # ── language integrity (before any modification, and for the no-op path too) ──
    # The authoritative export locale is the project/source-file-version target locale supplied by
    # the export service — never the filename and never the document's own declaration.
    language_report = validate_export_target_languages(
        root, filename=filename, target_locale=target_locale
    )
    languages_before = declared_file_languages(root)

    inventory_before = _unit_inventory(root, settings=settings)
    mx_before = mx_inventory(root)

    nodes_by_key: dict[str, NodeExportInput] = {}
    for node in export_nodes:
        loc = node.locator_json or {}
        key = loc.get("tu_key") or node.structural_path
        if key:
            nodes_by_key[str(key)] = node

    # ── plan: which units actually need a rewrite? ────────────────────────
    planned: list[dict[str, Any]] = []
    seen_files: set[str] = set()
    protected_units = 0
    units_total = 0
    for f_index, file_el in enumerate(iter_files(root)):
        part = file_key(file_el, f_index, seen_files)
        level = file_workflow_level(file_el, root)
        for t_index, tu in enumerate(
            iter_trans_units(file_el, max_group_depth=settings.max_mxliff_group_depth)
        ):
            units_total += 1
            key = unit_key(part, t_index)
            before = inventory_before[key]
            if before["protected"]:
                protected_units += 1
                if key in nodes_by_key:
                    raise CatDomainError(
                        DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
                        (
                            f"Refusing to export locked/protected Phrase trans-unit '{key}': "
                            "the document protects it, so it must stay byte-identical."
                        ),
                        stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
                        http_status=422,
                        diagnostics={"tu_key": key, "reason": "protected_unit_has_node"},
                    )
                continue
            node = nodes_by_key.get(key)
            if node is None:
                continue
            desired_tagged, status = _desired(node)
            if desired_tagged is None:
                # No translation in VeritasCAT: Phrase's own target stays as-is (never replaced
                # with source text, never blanked).
                continue
            if before["source_signature"] is None:
                raise CatDomainError(
                    DiagnosticErrorCode.MXLIFF_UNSUPPORTED_INLINE,
                    (
                        f"Cannot export Phrase trans-unit '{key}': its own <source> contains "
                        "inline markup this filter cannot represent, so a rewritten target "
                        "could not be verified against it."
                    ),
                    stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
                    http_status=422,
                    diagnostics={"tu_key": key, "reason": "source_markup_unsupported"},
                )
            try:
                mapped_confirmed = status_to_confirmed(status, level)
            except ValueError as exc:
                raise CatDomainError(
                    DiagnosticErrorCode.MXLIFF_STATE_NOT_REPRESENTABLE,
                    (
                        f"Cannot export Phrase trans-unit '{key}': segment status '{status}' "
                        "cannot be expressed in this file's confirmation model "
                        f"(reason: {exc}, file workflow level: {level}). A 'reviewed' "
                        "translation needs a review step (m:level >= 2); writing a confirmation "
                        "level the file's workflow does not have would invent a review that "
                        "never happened."
                    ),
                    stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
                    http_status=422,
                    recovery_hint=(
                        "Use 'confirmed' for a single-step Phrase job (m:level=\"1\"), or "
                        "download the job at its review level to export reviewed segments."
                    ),
                    diagnostics={
                        "tu_key": key,
                        "status": status,
                        "workflow_level": level,
                        "reason": str(exc),
                    },
                )
            registry = (node.locator_json or {}).get("tag_registry") or {}
            try:
                desired_sig = tagged_signature(desired_tagged, registry)
            except MxInlineError as exc:
                raise CatDomainError(
                    DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
                    (
                        f"Phrase trans-unit '{key}' cannot be exported: the translation's inline "
                        f"markup cannot be rendered back to MXLIFF (reason: {exc.reason})."
                    ),
                    stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
                    http_status=422,
                    recovery_hint=(
                        "Restore the protected tags in the segment (they are atomic in the "
                        "editor) and export again."
                    ),
                    diagnostics={
                        "tu_key": key,
                        "reason": exc.reason,
                        **(exc.detail or {}),
                    },
                ) from exc
            current_sig = before["target_signature"]
            status_changed = before["confirmed"] != mapped_confirmed
            if current_sig == desired_sig and not status_changed:
                continue
            planned.append(
                {
                    "tu_key": key,
                    "tu": tu,
                    "desired_tagged": desired_tagged,
                    "desired_sig": desired_sig,
                    "mapped_confirmed": mapped_confirmed,
                    "status_changed": status_changed,
                    "content_changed": current_sig != desired_sig,
                    "registry": registry,
                }
            )

    if not planned:
        # Nothing changed: the uploaded bytes ARE the deliverable.
        return DocumentExportSummary(
            output_bytes=raw,
            export_format="mxliff",
            media_type=FORMAT_MEDIA_TYPES["mxliff"],
            canonical_extension=".mxliff",
            modified_parts=[filename],
            reconstructed_nodes=0,
            untouched_parts_count=0,
            validation_report={
                "valid": True,
                "no_op_byte_identical": True,
                "dialect": "phrase-mxliff-1.2",
                "xliff_version": str(root.get("version") or ""),
                "mx_version": str(root.get(mx_attr("version")) or ""),
                "files_total": mx_before["files"],
                "trans_units_total": units_total,
                "segments_rewritten": 0,
                "state_records_updated": 0,
                "segments_verified": 0,
                "protected_units_untouched": protected_units,
                "preserved_metadata_verified": True,
                "reparse_ok": True,
                "deterministic_reserialization": True,
                "target_language_validated": True,
                "languages": language_report["languages"],
            },
        )

    # ── apply ─────────────────────────────────────────────────────────────
    expected: dict[str, dict[str, Any]] = {}
    rewritten_targets = 0
    state_updates = 0
    for plan in planned:
        tu: etree._Element = plan["tu"]
        key = plan["tu_key"]
        before = inventory_before[key]
        unit_id = before["unit_id"]

        state = read_unit_state(
            tu,
            level=before["level"],
            translate_enabled=True,
            has_target_text=True,
        )
        if not state.confirmed_known:
            raise CatDomainError(
                DiagnosticErrorCode.MXLIFF_UNKNOWN_STATE,
                (
                    f"Cannot export Phrase trans-unit '{key}': it declares "
                    f"`m:confirmed=\"{before['confirmed']}\"` with "
                    f"`m:level=\"{before['level']}\"`, which is outside the verified Phrase "
                    "confirmation model. Overwriting an unknown vendor state with a guessed "
                    "value would silently change Phrase's project state, so the export was "
                    "refused."
                ),
                stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
                http_status=422,
                recovery_hint=(
                    "Open the job in Phrase so the segment state is normalised, download the "
                    "bilingual MXLIFF again, re-import it here and translate again."
                ),
                diagnostics={
                    "tu_key": key,
                    "confirmed": before["confirmed"],
                    "workflow_level": before["level"],
                    "reason": "unknown_confirmed_state",
                },
            )

        source_el = find_child(tu, "source")
        if source_el is None:
            raise CatDomainError(
                DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
                f"Cannot export Phrase trans-unit '{key}': it has no <source> element.",
                stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
                http_status=422,
                diagnostics={"tu_key": key},
            )
        desired_sig: SegmentSignature = plan["desired_sig"]

        # Fail closed on tag/placeholder loss before touching the document.
        if not profiles_match(before["source_signature"], desired_sig):
            raise CatDomainError(
                DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
                (
                    f"MXLIFF trans-unit '{key}' cannot be exported: its translation does not "
                    "carry the same inline marks/placeholders as the source segment "
                    f"(expected {describe_profile(before['source_signature'])}, "
                    f"got {describe_profile(desired_sig)})."
                ),
                stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
                http_status=422,
                recovery_hint=(
                    "Restore the missing inline tags/placeholders in the segment (they are "
                    "protected in the editor) and export again."
                ),
                diagnostics={
                    "tu_key": key,
                    "expected": describe_profile(before["source_signature"]),
                    "actual": describe_profile(desired_sig),
                },
            )

        target_el = find_child(tu, "target")
        if target_el is None:
            target_el = etree.Element(f"{{{XLIFF_NS}}}target")
            target_el.set(XML_SPACE, "preserve")
            source_el.addnext(target_el)
        if plan["content_changed"]:
            for child in list(target_el):
                target_el.remove(child)
            try:
                rendered = render_segment_text(
                    plan["desired_tagged"], plan["registry"], unit_id=unit_id
                )
            except MxInlineError as exc:
                raise CatDomainError(
                    DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
                    (
                        f"MXLIFF trans-unit '{key}' cannot be exported: its translation's "
                        f"inline markup cannot be rendered back to Phrase tokens "
                        f"(reason: {exc.reason})."
                    ),
                    stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
                    http_status=422,
                    diagnostics={
                        "tu_key": key,
                        "reason": exc.reason,
                        **(exc.detail or {}),
                    },
                ) from exc
            target_el.text = rendered
            rewritten_targets += 1
        if plan["status_changed"]:
            tu.set(mx_attr("confirmed"), plan["mapped_confirmed"])
            state_updates += 1
        expected[key] = {
            "signature": desired_sig,
            "confirmed": plan["mapped_confirmed"],
            "content_changed": plan["content_changed"],
        }

    out_bytes = etree.tostring(root, xml_declaration=True, encoding="UTF-8")
    if had_bom:
        out_bytes = BOM + out_bytes

    # ── post-export verification (re-parse the deliverable) ───────────────
    out_root, _ = _parse_source(out_bytes, filename, settings)
    verify_languages_unchanged(
        languages_before,
        declared_file_languages(out_root),
        filename=filename,
        target_locale=target_locale,
    )
    inventory_after = _unit_inventory(out_root, settings=settings)

    if list(inventory_after) != list(inventory_before):
        raise CatDomainError(
            DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
            (
                "Exported MXLIFF document changed its file/trans-unit inventory: Phrase would "
                "no longer match the deliverable to its job document."
            ),
            stage=ProcessingStage.PACKAGE_VALIDATE,
            diagnostics={
                "source_units": list(inventory_before)[:50],
                "output_units": list(inventory_after)[:50],
                "reason": "unit_inventory_changed",
            },
        )

    protected_after = 0
    verified_targets = 0
    for key, before in inventory_before.items():
        after = inventory_after[key]
        if after["source_signature"] != before["source_signature"]:
            raise CatDomainError(
                DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
                (
                    f"Exported MXLIFF trans-unit '{key}' changed its <source> content. The "
                    "source side of a bilingual document must stay byte-stable."
                ),
                stage=ProcessingStage.PACKAGE_VALIDATE,
                diagnostics={"tu_key": key, "reason": "source_changed"},
            )
        if after["protected"] != before["protected"]:
            raise CatDomainError(
                DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
                (
                    f"Exported MXLIFF trans-unit '{key}' changed its lock/translate state."
                ),
                stage=ProcessingStage.PACKAGE_VALIDATE,
                diagnostics={"tu_key": key, "reason": "protection_changed"},
            )
        if after["protected"]:
            protected_after += 1
        if key not in expected:
            if after["target_signature"] != before["target_signature"]:
                raise CatDomainError(
                    DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
                    (
                        f"Exported MXLIFF trans-unit '{key}' changed a <target> that had no "
                        "translation to export."
                    ),
                    stage=ProcessingStage.PACKAGE_VALIDATE,
                    diagnostics={"tu_key": key, "reason": "untouched_target_changed"},
                )
            if after["attributes"] != before["attributes"]:
                raise CatDomainError(
                    DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
                    (
                        f"Exported MXLIFF trans-unit '{key}' changed Phrase state attributes "
                        "although it was not rewritten."
                    ),
                    stage=ProcessingStage.PACKAGE_VALIDATE,
                    diagnostics={
                        "tu_key": key,
                        "source_attributes": before["attributes"],
                        "output_attributes": after["attributes"],
                    },
                )
            continue

        expectation = expected[key]
        if after["target_signature"] != expectation["signature"]:
            raise CatDomainError(
                DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
                (
                    f"Exported MXLIFF trans-unit '{key}' does not carry the expected "
                    "translation text/inline marks."
                ),
                stage=ProcessingStage.PACKAGE_VALIDATE,
                diagnostics={
                    "tu_key": key,
                    "expected": describe_profile(expectation["signature"]),
                    "actual": (
                        describe_profile(after["target_signature"])
                        if after["target_signature"] is not None
                        else "(no target)"
                    ),
                },
            )
        expected_attrs = dict(before["attributes"])
        for name in list(expected_attrs):
            if name == mx_attr("confirmed"):
                expected_attrs[name] = expectation["confirmed"]
        if after["attributes"] != expected_attrs:
            raise CatDomainError(
                DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
                (
                    f"Exported MXLIFF trans-unit '{key}' changed Phrase attributes that this "
                    "filter must preserve (only `m:confirmed` may change on a rewritten unit)."
                ),
                stage=ProcessingStage.PACKAGE_VALIDATE,
                diagnostics={
                    "tu_key": key,
                    "expected_attributes": expected_attrs,
                    "output_attributes": after["attributes"],
                },
            )
        verified_targets += 1

    mx_after = mx_inventory(out_root)
    if (
        mx_after["elements"] < mx_before["elements"]
        or mx_after["attributes"] < mx_before["attributes"]
    ):
        raise CatDomainError(
            DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
            (
                "Exported MXLIFF dropped Phrase metadata "
                f"(elements {mx_before['elements']}->{mx_after['elements']}, "
                f"attributes {mx_before['attributes']}->{mx_after['attributes']})."
            ),
            stage=ProcessingStage.PACKAGE_VALIDATE,
            diagnostics={"before": mx_before, "after": mx_after},
        )

    return DocumentExportSummary(
        output_bytes=out_bytes,
        export_format="mxliff",
        media_type=FORMAT_MEDIA_TYPES["mxliff"],
        canonical_extension=".mxliff",
        modified_parts=[filename],
        reconstructed_nodes=len(expected),
        untouched_parts_count=0,
        validation_report={
            "valid": True,
            "no_op_byte_identical": False,
            "dialect": "phrase-mxliff-1.2",
            "xliff_version": str(out_root.get("version") or ""),
            "mx_version": str(out_root.get(mx_attr("version")) or ""),
            "files_total": mx_after["files"],
            "trans_units_total": units_total,
            "segments_rewritten": rewritten_targets,
            "state_records_updated": state_updates,
            "segments_verified": verified_targets,
            "protected_units_untouched": protected_after,
            "preserved_metadata_verified": True,
            "mx_elements_preserved": mx_after["elements"],
            "mx_attributes_preserved": mx_after["attributes"],
            "reparse_ok": True,
            "deterministic_reserialization": True,
            "target_language_validated": True,
            "languages": language_report["languages"],
        },
    )


__all__ = ["reconstruct_mxliff_document"]
