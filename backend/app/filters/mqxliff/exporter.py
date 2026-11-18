"""MQXLIFF reconstruction — memoQ-structure-preserving export.

The uploaded MQXLIFF document is the **skeleton**: only the ``<target>`` content and the
``mq:status`` attribute of the units whose translation actually changed are rewritten.
``<source>``, the whole ``<header>``, memoQ history (``mq:minorversions``,
``mq:insertedmatch``), QA warnings, notes, context, locked/protected units and every unknown
memoQ attribute or element are never touched.

Guarantees (each one is asserted by tests, see
``tests/integration/test_mqxliff_workflow.py``):

1. **Zero-change export returns the source bytes unchanged** — byte-for-byte identical,
   including the UTF-8 BOM. Nothing is re-serialised unless a segment actually changed.
2. **Translated export rewrites only the changed targets** (plus ``mq:status``), keeping the
   memoQ unit inventory, the source text and all preserved metadata intact. Because
   re-serialisation cannot be byte-identical (see the documented limitations), the
   changed-export contract is *structural*: it is verified by re-parsing the output and by
   comparing per-unit source/target signatures and the memoQ metadata inventory.
3. **Deterministic**: the same document exported twice yields identical bytes.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from lxml import etree

from app.config import Settings
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.filters.base import (
    EXPORT_TARGET_LANGUAGE_GATE_KEY,
    DocumentExportSummary,
    NodeExportInput,
    assert_export_target_language_matches,
)
from app.filters.detector import FORMAT_MEDIA_TYPES
from app.filters.mqxliff.dialect import (
    effective_translate,
    file_key,
    find_child,
    iter_files,
    iter_trans_units,
    mq_attr,
    mq_inventory,
    mq_locked,
    unit_key,
    validate_dialect_root,
)
from app.filters.mqxliff.inline import emit_segment_inline
from app.filters.mqxliff.segments import (
    PLATFORM_STATUS_TO_MQ_STATUS,
    read_unit_state,
)
from app.filters.mqxliff.signature import (
    SegmentSignature,
    container_signature,
    describe_profile,
    profiles_match,
    tagged_signature,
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
        # memoQ writes its version/history payload as CDATA-embedded XML and expects it back
        # as CDATA; stripping it would re-escape that payload on a rewritten export.
        strip_cdata=False,
    )
    validate_dialect_root(root, filename)
    return root, had_bom


def _unit_inventory(root: etree._Element) -> dict[str, dict[str, Any]]:
    """Per-unit structural inventory shared by the pre- and post-export checks."""
    inventory: dict[str, dict[str, Any]] = {}
    seen_files: set[str] = set()
    for f_index, file_el in enumerate(iter_files(root)):
        part = file_key(file_el, f_index, seen_files)
        for t_index, tu in enumerate(iter_trans_units(file_el)):
            key = unit_key(part, tu, t_index)
            source_el = find_child(tu, "source")
            target_el = find_child(tu, "target")
            inventory[key] = {
                "unit_id": str(tu.get("id") or ""),
                "attributes": {str(k): str(v) for k, v in tu.attrib.items()},
                "source_signature": (
                    container_signature(source_el) if source_el is not None else None
                ),
                "target_signature": (
                    container_signature(target_el) if target_el is not None else None
                ),
                "protected": (not effective_translate(tu)) or mq_locked(tu),
            }
    return inventory


def _desired(node: NodeExportInput) -> tuple[str | None, str]:
    """Desired (tagged target or ``None``, platform status) for a single-segment unit."""
    statuses = list(node.statuses or [])
    ordered = sorted(node.segments, key=lambda item: item[0])
    if not ordered:
        return None, ""
    if len(ordered) > 1:
        # MQXLIFF models exactly one segment per trans-unit; anything else means the caller
        # passed a different filter's export payload and must not be silently truncated.
        raise CatDomainError(
            DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
            (
                f"memoQ trans-unit '{node.node_id}' was given {len(ordered)} segments, but an "
                "MQXLIFF trans-unit holds exactly one segment."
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


def reconstruct_mqxliff_document(
    source_path: Path,
    export_nodes: list[NodeExportInput],
    *,
    filename: str,
    target_locale: str,
    settings: Settings,
) -> DocumentExportSummary:
    raw = source_path.read_bytes()
    root, had_bom = _parse_source(raw, filename, settings)

    # Export-side language integrity: memoQ reloads the delivered file under its own declared
    # `<file target-language>`, so a skeleton that declares another language is refused before
    # any unit is rewritten (zero-change path included).
    gate_seen_files: set[str] = set()
    language_gate = assert_export_target_language_matches(
        [
            (str(file_key(el, index, gate_seen_files)), el.get("target-language"))
            for index, el in enumerate(iter_files(root))
        ],
        target_locale=target_locale,
        filename=filename,
        format_label="memoQ MQXLIFF",
        error_code=DiagnosticErrorCode.MQXLIFF_TARGET_LANGUAGE_MISMATCH,
    )
    gate_report = {EXPORT_TARGET_LANGUAGE_GATE_KEY: language_gate} if language_gate else {}

    inventory_before = _unit_inventory(root)
    mq_before = mq_inventory(root)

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
        for t_index, tu in enumerate(iter_trans_units(file_el)):
            units_total += 1
            key = unit_key(part, tu, t_index)
            before = inventory_before[key]
            if before["protected"]:
                protected_units += 1
                if key in nodes_by_key:
                    raise CatDomainError(
                        DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
                        (
                            f"Refusing to export locked/protected memoQ trans-unit '{key}': "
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
                # No translation in VeritasCAT: memoQ's own target stays as-is (never
                # replaced with source text, never blanked).
                continue
            mapped_status = PLATFORM_STATUS_TO_MQ_STATUS.get(status)
            if mapped_status is None:
                raise CatDomainError(
                    DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
                    (
                        f"Cannot export memoQ trans-unit '{key}': segment status '{status}' "
                        "has no verified `mq:status` mapping."
                    ),
                    stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
                    http_status=422,
                    recovery_hint=(
                        "Use a supported segment status (draft, translated, confirmed or "
                        "reviewed) before exporting a memoQ bilingual deliverable."
                    ),
                    diagnostics={"tu_key": key, "status": status},
                )
            state = read_unit_state(tu, translate_enabled=True)
            registry = (node.locator_json or {}).get("tag_registry") or {}
            desired_sig = tagged_signature(desired_tagged, registry)
            current_sig = before["target_signature"]
            status_changed = state.status_raw != mapped_status
            if current_sig == desired_sig and not status_changed:
                continue
            planned.append(
                {
                    "tu_key": key,
                    "tu": tu,
                    "desired_tagged": desired_tagged,
                    "desired_sig": desired_sig,
                    "mapped_status": mapped_status,
                    "status_changed": status_changed,
                    "content_changed": current_sig != desired_sig,
                    "state": state,
                    "registry": registry,
                }
            )

    if not planned:
        # Nothing changed: the uploaded bytes ARE the deliverable.
        return DocumentExportSummary(
            output_bytes=raw,
            export_format="mqxliff",
            media_type=FORMAT_MEDIA_TYPES["mqxliff"],
            canonical_extension=".mqxliff",
            modified_parts=[filename],
            reconstructed_nodes=0,
            untouched_parts_count=0,
            validation_report={
                "valid": True,
                "no_op_byte_identical": True,
                "dialect": "mqxliff-1.x",
                "xliff_version": str(root.get("version") or ""),
                "files_total": mq_before["files"],
                "trans_units_total": units_total,
                "segments_rewritten": 0,
                "state_records_updated": 0,
                "segments_verified": 0,
                "protected_units_untouched": protected_units,
                "preserved_metadata_verified": True,
                "reparse_ok": True,
                "deterministic_reserialization": True,
                **gate_report,
            },
        )

    # ── apply ─────────────────────────────────────────────────────────────
    expected: dict[str, dict[str, Any]] = {}
    rewritten_targets = 0
    status_updates = 0
    proofread_flags_cleared = 0
    for plan in planned:
        tu: etree._Element = plan["tu"]
        key = plan["tu_key"]
        state = plan["state"]
        if not state.status_known:
            raise CatDomainError(
                DiagnosticErrorCode.MQXLIFF_UNKNOWN_STATE,
                (
                    f"Cannot export memoQ trans-unit '{key}': it declares "
                    f"`mq:status=\"{state.status_raw}\"`, which is outside the verified memoQ "
                    "status domain. Overwriting an unknown vendor state with a guessed value "
                    "would silently change memoQ's project state, so the export was refused."
                ),
                stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
                http_status=422,
                recovery_hint=(
                    "Open the document in memoQ so the segment state is normalised, "
                    "re-export it, re-import it here and translate again."
                ),
                diagnostics={
                    "tu_key": key,
                    "mq_status": state.status_raw,
                    "reason": "unknown_mq_status",
                },
            )

        source_el = find_child(tu, "source")
        if source_el is None:
            raise CatDomainError(
                DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
                f"Cannot export memoQ trans-unit '{key}': it has no <source> element.",
                stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
                http_status=422,
                diagnostics={"tu_key": key},
            )
        desired_sig: SegmentSignature = plan["desired_sig"]

        # Fail closed on tag/placeholder loss before touching the document.
        if not profiles_match(container_signature(source_el), desired_sig):
            raise CatDomainError(
                DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
                (
                    f"MQXLIFF trans-unit '{key}' cannot be exported: its translation does not "
                    "carry the same inline codes/placeholders as the source segment "
                    f"(expected {describe_profile(container_signature(source_el))}, "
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
                    "expected": describe_profile(container_signature(source_el)),
                    "actual": describe_profile(desired_sig),
                },
            )

        target_el = find_child(tu, "target")
        if target_el is None:
            target_el = etree.Element(f"{{{XLIFF_NS}}}target")
            target_el.set(XML_SPACE, "preserve")
            source_el.addnext(target_el)
        if plan["content_changed"]:
            emit_segment_inline(
                target_el, plan["desired_tagged"], plan["registry"]
            )
            rewritten_targets += 1
        if plan["status_changed"]:
            tu.set(mq_attr("status"), plan["mapped_status"])
            status_updates += 1
        # memoQ's presence-as-value proofread flag describes the proofread *state* of the
        # text that was there. A rewritten translation is no longer proofread, so the flag is
        # kept only when the state written is `Proofread` itself; keeping it beside an
        # unproofread status would leave memoQ showing a state the document does not mean.
        # This is the single memoQ attribute this filter may remove, and only on a rewritten
        # unit (see docs/mqxliff-memoq-workflow.md §4.3).
        if tu.get(mq_attr("segmentproofread")) is not None and plan["mapped_status"] != "Proofread":
            del tu.attrib[mq_attr("segmentproofread")]
            proofread_flags_cleared += 1
        expected[key] = {
            "signature": desired_sig,
            "status": plan["mapped_status"],
            "content_changed": plan["content_changed"],
        }

    out_bytes = etree.tostring(root, xml_declaration=True, encoding="UTF-8")
    if had_bom:
        out_bytes = BOM + out_bytes

    # ── post-export verification (re-parse the deliverable) ───────────────
    out_root, _ = _parse_source(out_bytes, filename, settings)
    inventory_after = _unit_inventory(out_root)

    if list(inventory_after) != list(inventory_before):
        raise CatDomainError(
            DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
            (
                "Exported MQXLIFF document changed its file/trans-unit inventory: memoQ "
                "would no longer match the deliverable to its project document."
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
                    f"Exported MQXLIFF trans-unit '{key}' changed its <source> content. The "
                    "source side of a bilingual document must stay byte-stable."
                ),
                stage=ProcessingStage.PACKAGE_VALIDATE,
                diagnostics={"tu_key": key, "reason": "source_changed"},
            )
        if after["protected"] != before["protected"]:
            raise CatDomainError(
                DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
                (
                    f"Exported MQXLIFF trans-unit '{key}' changed its lock/translate state."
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
                        f"Exported MQXLIFF trans-unit '{key}' changed a <target> that had no "
                        "translation to export."
                    ),
                    stage=ProcessingStage.PACKAGE_VALIDATE,
                    diagnostics={"tu_key": key, "reason": "untouched_target_changed"},
                )
            if after["attributes"] != before["attributes"]:
                raise CatDomainError(
                    DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
                    (
                        f"Exported MQXLIFF trans-unit '{key}' changed memoQ state attributes "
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
                    f"Exported MQXLIFF trans-unit '{key}' does not carry the expected "
                    "translation text/inline codes."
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
            if name == mq_attr("status"):
                expected_attrs[name] = expectation["status"]
        if expectation["status"] != "Proofread":
            expected_attrs.pop(mq_attr("segmentproofread"), None)
        if after["attributes"] != expected_attrs:
            raise CatDomainError(
                DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
                (
                    f"Exported MQXLIFF trans-unit '{key}' changed memoQ attributes that this "
                    "filter must preserve (only `mq:status` may change on a rewritten unit)."
                ),
                stage=ProcessingStage.PACKAGE_VALIDATE,
                diagnostics={
                    "tu_key": key,
                    "expected_attributes": expected_attrs,
                    "output_attributes": after["attributes"],
                },
            )
        verified_targets += 1

    mq_after = mq_inventory(out_root)
    # The only memoQ attribute this exporter may remove is a stale `mq:segmentproofread`
    # flag on a rewritten unit, so the attribute floor accounts for those exact removals
    # and for nothing else.
    attribute_floor = mq_before["attributes"] - proofread_flags_cleared
    if (
        mq_after["elements"] < mq_before["elements"]
        or mq_after["attributes"] < attribute_floor
    ):
        raise CatDomainError(
            DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
            (
                "Exported MQXLIFF dropped memoQ metadata "
                f"(elements {mq_before['elements']}->{mq_after['elements']}, "
                f"attributes {mq_before['attributes']}->{mq_after['attributes']})."
            ),
            stage=ProcessingStage.PACKAGE_VALIDATE,
            diagnostics={"before": mq_before, "after": mq_after},
        )

    return DocumentExportSummary(
        output_bytes=out_bytes,
        export_format="mqxliff",
        media_type=FORMAT_MEDIA_TYPES["mqxliff"],
        canonical_extension=".mqxliff",
        modified_parts=[filename],
        reconstructed_nodes=len(expected),
        untouched_parts_count=0,
        validation_report={
            "valid": True,
            "no_op_byte_identical": False,
            "dialect": "mqxliff-1.x",
            "xliff_version": str(out_root.get("version") or ""),
            "files_total": mq_after["files"],
            "trans_units_total": units_total,
            "segments_rewritten": rewritten_targets,
            "state_records_updated": status_updates,
            "proofread_flags_cleared": proofread_flags_cleared,
            "segments_verified": verified_targets,
            "protected_units_untouched": protected_after,
            "preserved_metadata_verified": True,
            "mq_elements_preserved": mq_after["elements"],
            "mq_attributes_preserved": mq_after["attributes"],
            "reparse_ok": True,
            "deterministic_reserialization": True,
            **gate_report,
        },
    )


__all__ = ["reconstruct_mqxliff_document"]
