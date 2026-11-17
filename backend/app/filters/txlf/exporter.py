"""TXLF reconstruction — Wordfast-structure-preserving export.

The uploaded TXLF document is the **skeleton**: only the ``<target>`` content (or, in a
``<seg-source>`` document, the matching ``<mrk mtype="seg" mid>`` container's content), the
target's ``state`` attribute and the match-provenance attributes the replaced text no longer
honours are rewritten, and only for segments whose translation actually changed.

Guarantees (each asserted by ``tests/integration/test_txlf_workflow.py``):

1. **Zero-change export returns the source bytes unchanged** — byte-for-byte, including a UTF-8
   BOM and the original XML declaration. Nothing is re-serialised unless something changed.
2. **A translated export rewrites only what it must.** ``<source>``, the whole ``<header>``
   (``<skl><internal-file>`` skeleton, ``<phase-group>``, ``<tool>``), every gs4tr file
   attribute, ``gs4tr:locked``/``translate="no"`` units, ``<note>``, ``<alt-trans>``,
   ``<context-group>``, the ``gs4tr:ws`` whitespace elements and every unknown attribute are
   preserved. The changed-export contract is *structural* and is verified by re-parsing the
   deliverable and comparing per-unit source signatures, protection, state and metadata.
3. **Language integrity runs before anything is modified**, on both paths, and the declarations
   are re-verified byte-for-byte afterwards.
4. **Deterministic**: the same document exported twice yields identical bytes.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from lxml import etree

from app.config import Settings
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.filters.base import DocumentExportSummary, NodeExportInput
from app.filters.detector import FORMAT_MEDIA_TYPES
from app.filters.txlf.dialect import (
    file_key,
    gs_attr,
    iter_files,
    iter_trans_units,
    localname,
    namespace_of,
    txlf_inventory,
    unit_key,
    validate_dialect_root,
)
from app.filters.txlf.inline import emit_inline
from app.filters.txlf.language import (
    declared_file_languages,
    validate_export_target_languages,
    verify_languages_unchanged,
)
from app.filters.txlf.segments import (
    PLATFORM_STATUS_TO_TXLF_STATE,
    STALE_MATCH_ATTRIBUTES,
    read_unit_state,
)
from app.filters.txlf.signature import (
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

# State strength order: when a multi-segment unit's segments disagree, the least-confirmed
# state is written, because a file that claims more confirmation than its content has would
# overstate the translation to Wordfast.
_STATE_STRENGTH = {
    "needs-translation": 0,
    "translated": 1,
    "final": 2,
    "signed-off": 3,
}


def _parse_source(raw: bytes, filename: str, settings: Settings) -> tuple[etree._Element, bool]:
    had_bom = raw.startswith(BOM)
    payload = raw[len(BOM):] if had_bom else raw
    root = safe_xml_fromstring(
        payload,
        filename,
        max_bytes=settings.max_single_xml_bytes,
        max_depth=settings.max_xml_depth,
        # The original skeleton lives in <skl><internal-file> as CDATA/escaped XML and must
        # stay that way on a rewritten export.
        strip_cdata=False,
    )
    return root, had_bom


def _target_of(tu: etree._Element) -> etree._Element | None:
    for child in tu:
        if (
            isinstance(child.tag, str)
            and namespace_of(child.tag) == XLIFF_NS
            and localname(child.tag) == "target"
        ):
            return child
    return None


def _source_of(tu: etree._Element) -> etree._Element | None:
    for child in tu:
        if (
            isinstance(child.tag, str)
            and namespace_of(child.tag) == XLIFF_NS
            and localname(child.tag) == "source"
        ):
            return child
    return None


def _seg_source_marks(tu: etree._Element) -> dict[str, etree._Element]:
    out: dict[str, etree._Element] = {}
    for child in tu:
        if (
            isinstance(child.tag, str)
            and namespace_of(child.tag) == XLIFF_NS
            and localname(child.tag) == "seg-source"
        ):
            for mark in child:
                if (
                    isinstance(mark.tag, str)
                    and namespace_of(mark.tag) == XLIFF_NS
                    and localname(mark.tag) == "mrk"
                    and str(mark.get("mtype") or "") == "seg"
                ):
                    mid = str(mark.get("mid") or "").strip()
                    if mid:
                        out[mid] = mark
    return out


def _target_marks(target: etree._Element | None) -> dict[str, etree._Element]:
    out: dict[str, etree._Element] = {}
    if target is None:
        return out
    for child in target:
        if (
            isinstance(child.tag, str)
            and namespace_of(child.tag) == XLIFF_NS
            and localname(child.tag) == "mrk"
            and str(child.get("mtype") or "") == "seg"
        ):
            mid = str(child.get("mid") or "").strip()
            if mid:
                out[mid] = child
    return out


def _container_signature(container: etree._Element | None) -> SegmentSignature:
    if container is None:
        return SegmentSignature(text="", codes=())
    return container_signature(container)


def _unit_inventory(root: etree._Element) -> dict[str, dict[str, Any]]:
    """Per-unit structural inventory used to prove a rewrite changed nothing else."""
    inventory: dict[str, dict[str, Any]] = {}
    seen_files: set[str] = set()
    for f_index, file_el in enumerate(iter_files(root)):
        part = file_key(file_el, f_index, seen_files)
        for t_index, tu in enumerate(iter_trans_units(file_el)):
            key = unit_key(part, tu, t_index)
            source_el = _source_of(tu)
            target_el = _target_of(tu)
            marks = _target_marks(target_el)
            seg_marks = _seg_source_marks(tu)
            state = read_unit_state(tu)
            targets: dict[str, SegmentSignature] = {}
            if marks:
                for mid, mark in marks.items():
                    targets[f"mid:{mid}"] = container_signature(mark)
            else:
                targets["#0"] = _container_signature(target_el)
            inventory[key] = {
                "protected": state.protected,
                "state": state.state_raw,
                "source": _container_signature(source_el),
                "seg_source": {
                    mid: container_signature(mark) for mid, mark in seg_marks.items()
                },
                "targets": targets,
                "attributes": {
                    name: value
                    for name, value in tu.attrib.items()
                    if name
                    not in {
                        "state",
                        gs_attr("score"),
                        gs_attr("repscore"),
                        gs_attr("engine"),
                    }
                },
                "notes": [("".join(n.itertext())) for n in tu if localname(n.tag) == "note"],
                "ws": sum(
                    1
                    for child in tu
                    if isinstance(child.tag, str)
                    and namespace_of(child.tag) != XLIFF_NS
                    and localname(child.tag) == "ws"
                ),
            }
    return inventory


def _desired_segments(node: NodeExportInput) -> dict[int, tuple[str | None, str]]:
    """``{ordinal: (tagged target or None, platform status)}`` for one unit's segments."""
    out: dict[int, tuple[str | None, str]] = {}
    statuses = list(node.statuses or [])
    for index, item in enumerate(sorted(node.segments, key=lambda entry: entry[0])):
        ordinal, rev_no, _src, tgt_tagged = item
        status = statuses[index] if index < len(statuses) else ""
        translated = rev_no > 0 and bool((tgt_tagged or "").strip())
        out[int(ordinal)] = (tgt_tagged if translated else None, str(status or ""))
    return out


def reconstruct_txlf_document(
    source_path: Path,
    export_nodes: list[NodeExportInput],
    *,
    filename: str,
    target_locale: str,
    settings: Settings,
) -> DocumentExportSummary:
    raw = source_path.read_bytes()
    root, had_bom = _parse_source(raw, filename, settings)
    validate_dialect_root(root, filename)

    # ── language integrity (before any modification, and for the no-op path too) ──
    language_report = validate_export_target_languages(
        root, filename=filename, target_locale=target_locale
    )
    languages_before = declared_file_languages(root)

    inventory_before = _unit_inventory(root)
    txlf_before = txlf_inventory(root)

    nodes_by_key: dict[str, NodeExportInput] = {}
    for node in export_nodes:
        loc = node.locator_json or {}
        key = loc.get("tu_key") or node.structural_path
        if key:
            nodes_by_key[str(key)] = node

    planned: list[dict[str, Any]] = []
    protected_units = 0
    units_total = 0
    seen_files: set[str] = set()
    for f_index, file_el in enumerate(iter_files(root)):
        part = file_key(file_el, f_index, seen_files)
        for t_index, tu in enumerate(iter_trans_units(file_el)):
            units_total += 1
            key = unit_key(part, tu, t_index)
            before = inventory_before[key]
            state = read_unit_state(tu)
            if before["protected"]:
                protected_units += 1
                # The platform legitimately records a node row for a protected unit (it is
                # counted, previewed and skipped), so the rejection fires only when a
                # translation is actually supplied for it.
                supplied = nodes_by_key.get(key)
                if supplied is not None and supplied.segments:
                    marker = 'gs4tr:locked="true"' if state.locked else 'translate="no"'
                    raise CatDomainError(
                        DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
                        (
                            f"Refusing to export protected Wordfast trans-unit '{key}': the "
                            f"document marks it {marker}, so it must stay byte-identical and "
                            "cannot receive a translation."
                        ),
                        stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
                        http_status=422,
                        diagnostics={"tu_key": key, "reason": "protected_unit_has_node"},
                    )
                continue
            node = nodes_by_key.get(key)
            if node is None:
                continue

            desired = _desired_segments(node)
            registry = (node.locator_json or {}).get("tag_registry") or {}
            source_el = _source_of(tu)
            seg_marks = _seg_source_marks(tu)
            mids = {
                int(ordinal): str(mid)
                for ordinal, mid in ((node.locator_json or {}).get("segment_mids") or {}).items()
            }
            target_el = _target_of(tu)
            target_marks = _target_marks(target_el)

            unit_changes: list[dict[str, Any]] = []
            for ordinal, (desired_tagged, status) in sorted(desired.items()):
                if desired_tagged is None:
                    # No translation in VeritasCAT: Wordfast's own target stays as-is (never
                    # replaced with source text, never blanked).
                    continue
                mapped_state = PLATFORM_STATUS_TO_TXLF_STATE.get(status)
                if mapped_state is None:
                    raise CatDomainError(
                        DiagnosticErrorCode.TXLF_STATE_NOT_REPRESENTABLE,
                        (
                            f"Cannot export Wordfast trans-unit '{key}': segment status "
                            f"'{status}' has no verified XLIFF 1.2 `state` mapping."
                        ),
                        stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
                        http_status=422,
                        recovery_hint=(
                            "Use a supported segment status (draft, translated, confirmed or "
                            "reviewed) before exporting a TXLF bilingual deliverable."
                        ),
                        diagnostics={"tu_key": key, "status": status},
                    )
                mid = mids.get(ordinal)
                if mid:
                    source_container = seg_marks.get(mid)
                    current_container = target_marks.get(mid)
                else:
                    source_container = source_el
                    current_container = target_el
                if source_container is None:
                    raise CatDomainError(
                        DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
                        (
                            f"Cannot export Wordfast trans-unit '{key}': segment {ordinal} "
                            f"(mid '{mid or '(none)'}') has no matching source container."
                        ),
                        stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
                        http_status=422,
                        diagnostics={"tu_key": key, "ordinal": ordinal, "mid": mid},
                    )
                desired_sig = tagged_signature(desired_tagged, registry)
                source_sig = container_signature(source_container)
                if not profiles_match(source_sig, desired_sig):
                    raise CatDomainError(
                        DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
                        (
                            f"Refusing to export Wordfast trans-unit '{key}': the translation "
                            "would drop, add or reorder inline codes/placeholders (expected "
                            f"{describe_profile(source_sig)}, got {describe_profile(desired_sig)})."
                        ),
                        stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
                        http_status=422,
                        recovery_hint=(
                            "Restore the missing inline tags/placeholders in the segment (they "
                            "are protected in the editor) and export again."
                        ),
                        diagnostics={
                            "tu_key": key,
                            "mid": mid,
                            "expected": describe_profile(source_sig),
                            "actual": describe_profile(desired_sig),
                        },
                    )
                current_sig = (
                    container_signature(current_container)
                    if current_container is not None
                    else SegmentSignature(text="", codes=())
                )
                if current_sig == desired_sig and state.state_raw == mapped_state:
                    continue
                unit_changes.append(
                    {
                        "ordinal": ordinal,
                        "mid": mid,
                        "desired_tagged": desired_tagged,
                        "desired_sig": desired_sig,
                        "mapped_state": mapped_state,
                        "content_changed": current_sig != desired_sig,
                    }
                )

            if unit_changes:
                planned.append(
                    {
                        "tu": tu,
                        "tu_key": key,
                        "part": part,
                        "registry": registry,
                        "changes": unit_changes,
                        "has_seg_source": bool(seg_marks),
                    }
                )

    if not planned:
        # ── byte-identical no-op path (the gate above still ran) ─────────────
        return DocumentExportSummary(
            output_bytes=raw,
            export_format="txlf",
            media_type=FORMAT_MEDIA_TYPES["txlf"],
            canonical_extension=".txlf",
            modified_parts=[],
            reconstructed_nodes=0,
            untouched_parts_count=len({entry["part"] for entry in languages_before}),
            validation_report={
                "no_op": True,
                "byte_identical": True,
                **language_report,
                "target_language_validated": True,
                "units_total": units_total,
                "protected_units": protected_units,
                "units_rewritten": 0,
                "segments_rewritten": 0,
                "txlf_inventory": txlf_before,
            },
        )

    # ── write ────────────────────────────────────────────────────────────
    expected: dict[str, dict[str, Any]] = {}
    rewritten_targets = 0
    state_updates = 0
    stale_attributes_cleared = 0
    for plan in planned:
        tu = plan["tu"]
        key = plan["tu_key"]
        source_el = _source_of(tu)
        target_el = _target_of(tu)
        seg_marks = _seg_source_marks(tu)
        target_marks = _target_marks(target_el)

        if target_el is None:
            target_el = etree.Element(f"{{{XLIFF_NS}}}target")
            target_el.set(XML_SPACE, "preserve")
            if source_el is not None:
                source_el.addnext(target_el)
            else:  # pragma: no cover - a unit without a source is refused at import
                tu.append(target_el)
            target_marks = {}

        if plan["has_seg_source"]:
            # Ensure a target mark exists for every source mark, in source order, so the
            # deliverable keeps Wordfast's mark structure.
            previous: etree._Element | None = None
            for mid in seg_marks:
                mark = target_marks.get(mid)
                if mark is None:
                    mark = etree.SubElement(target_el, f"{{{XLIFF_NS}}}mrk")
                    mark.set("mtype", "seg")
                    mark.set("mid", mid)
                    if previous is None:
                        target_el.insert(0, mark)
                    else:
                        previous.addnext(mark)
                previous = mark
            target_marks = _target_marks(target_el)

        states_written: list[str] = []
        for change in plan["changes"]:
            mid = change["mid"]
            container = target_marks.get(mid) if mid else target_el
            if container is None:  # pragma: no cover - created above
                container = target_el
            if change["content_changed"]:
                emit_inline(container, change["desired_tagged"], plan["registry"])
                rewritten_targets += 1
            states_written.append(change["mapped_state"])

        weakest = min(states_written, key=lambda value: _STATE_STRENGTH.get(value, 0))
        if target_el.get("state") != weakest:
            target_el.set("state", weakest)
            state_updates += 1
        # The match provenance described the text that was just replaced. Leaving it would
        # tell Wordfast a human translation is an unedited fuzzy/MT match, so the *target this
        # export rewrote* loses exactly those attributes.
        for attribute in STALE_MATCH_ATTRIBUTES:
            if attribute in target_el.attrib:
                del target_el.attrib[attribute]
                stale_attributes_cleared += 1

        expected[key] = {
            "state": weakest,
            # Inventory slots are `mid:<mid>` for segmentation marks and `#0` for a plain
            # single-segment target; the expectation must use the same keys.
            "targets": {
                (f"mid:{change['mid']}" if change["mid"] else "#0"): change["desired_sig"]
                for change in plan["changes"]
            },
            "content_changed": any(change["content_changed"] for change in plan["changes"]),
        }

    out_bytes = etree.tostring(root, xml_declaration=True, encoding="UTF-8")
    if had_bom:
        out_bytes = BOM + out_bytes

    # ── post-export verification (re-parse the deliverable) ───────────────
    out_root, _ = _parse_source(out_bytes, filename, settings)
    validate_dialect_root(out_root, filename)
    inventory_after = _unit_inventory(out_root)
    txlf_after = txlf_inventory(out_root)

    if list(inventory_after) != list(inventory_before):
        raise CatDomainError(
            DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
            (
                "Exported TXLF document changed its file/trans-unit inventory: Wordfast would "
                "no longer match the deliverable to its project document."
            ),
            stage=ProcessingStage.PACKAGE_VALIDATE,
            diagnostics={
                "source_units": list(inventory_before)[:50],
                "output_units": list(inventory_after)[:50],
                "reason": "unit_inventory_changed",
            },
        )

    # The header/skeleton/notes/ws and every structural count must survive untouched.
    structural_keys = (
        "files",
        "groups",
        "trans_units",
        "skeletons",
        "internal_files",
        "phases",
        "tools",
        "notes",
        "alt_trans",
        "context_groups",
        "ws_elements",
        "seg_sources",
    )
    for name in structural_keys:
        if txlf_after[name] != txlf_before[name]:
            raise CatDomainError(
                DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
                (
                    f"Exported TXLF document changed its preserved vendor structure "
                    f"({name}: {txlf_before[name]} -> {txlf_after[name]})."
                ),
                stage=ProcessingStage.PACKAGE_VALIDATE,
                diagnostics={
                    "structure": name,
                    "before": txlf_before[name],
                    "after": txlf_after[name],
                },
            )

    # Segmentation marks may be *added* on a rewritten unit (a target that had no marks yet
    # receives the source's marks in source order), but they must never be lost. Source-side
    # marks are compared per unit below through the `seg_source` inventory.
    if txlf_after["seg_marks"] < txlf_before["seg_marks"]:
        raise CatDomainError(
            DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
            (
                "Exported TXLF document lost segmentation marks "
                f"({txlf_before['seg_marks']} -> {txlf_after['seg_marks']})."
            ),
            stage=ProcessingStage.PACKAGE_VALIDATE,
            diagnostics={
                "before": txlf_before["seg_marks"],
                "after": txlf_after["seg_marks"],
            },
        )

    verified_targets = 0
    for key, before in inventory_before.items():
        after = inventory_after[key]
        if after["source"] != before["source"]:
            raise CatDomainError(
                DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
                (
                    f"Exported TXLF trans-unit '{key}' changed its <source> content. The source "
                    "side of a bilingual document must stay byte-stable."
                ),
                stage=ProcessingStage.PACKAGE_VALIDATE,
                diagnostics={"tu_key": key, "reason": "source_changed"},
            )
        if after["seg_source"] != before["seg_source"]:
            raise CatDomainError(
                DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
                (
                    f"Exported TXLF trans-unit '{key}' changed its <seg-source> marks."
                ),
                stage=ProcessingStage.PACKAGE_VALIDATE,
                diagnostics={"tu_key": key, "reason": "seg_source_changed"},
            )
        if after["protected"] != before["protected"]:
            raise CatDomainError(
                DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
                (
                    f"Exported TXLF trans-unit '{key}' changed its lock/translate state."
                ),
                stage=ProcessingStage.PACKAGE_VALIDATE,
                diagnostics={"tu_key": key, "reason": "protection_changed"},
            )
        if after["notes"] != before["notes"] or after["ws"] != before["ws"]:
            raise CatDomainError(
                DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
                (
                    f"Exported TXLF trans-unit '{key}' changed its preserved notes or "
                    "whitespace elements."
                ),
                stage=ProcessingStage.PACKAGE_VALIDATE,
                diagnostics={"tu_key": key, "reason": "metadata_changed"},
            )
        if key not in expected:
            if after["targets"] != before["targets"]:
                raise CatDomainError(
                    DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
                    (
                        f"Exported TXLF trans-unit '{key}' changed a <target> that had no "
                        "translation to export."
                    ),
                    stage=ProcessingStage.PACKAGE_VALIDATE,
                    diagnostics={"tu_key": key, "reason": "untouched_target_changed"},
                )
            if after["state"] != before["state"]:
                raise CatDomainError(
                    DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
                    (
                        f"Exported TXLF trans-unit '{key}' changed its XLIFF state although it "
                        "was not rewritten."
                    ),
                    stage=ProcessingStage.PACKAGE_VALIDATE,
                    diagnostics={"tu_key": key, "reason": "untouched_state_changed"},
                )
            if after["attributes"] != before["attributes"]:
                raise CatDomainError(
                    DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
                    (
                        f"Exported TXLF trans-unit '{key}' changed unit attributes although it "
                        "was not rewritten."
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
        if after["state"] != expectation["state"]:
            raise CatDomainError(
                DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
                (
                    f"Exported TXLF trans-unit '{key}' did not receive the state this export "
                    f"wrote ({expectation['state']})."
                ),
                stage=ProcessingStage.PACKAGE_VALIDATE,
                diagnostics={"tu_key": key, "expected": expectation["state"], "actual": after["state"]},
            )
        for slot, sig in expectation["targets"].items():
            if after["targets"].get(slot) != sig:
                raise CatDomainError(
                    DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
                    (
                        f"Exported TXLF trans-unit '{key}' segment '{slot}' does not re-parse to "
                        "the translation this export wrote (content or inline codes differ)."
                    ),
                    stage=ProcessingStage.PACKAGE_VALIDATE,
                    diagnostics={"tu_key": key, "slot": slot},
                )
            verified_targets += 1
        if after["attributes"] != before["attributes"]:
            raise CatDomainError(
                DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
                (
                    f"Exported TXLF trans-unit '{key}' changed unit attributes outside the "
                    "state this export wrote."
                ),
                stage=ProcessingStage.PACKAGE_VALIDATE,
                diagnostics={
                    "tu_key": key,
                    "source_attributes": before["attributes"],
                    "output_attributes": after["attributes"],
                },
            )

    verify_languages_unchanged(
        languages_before,
        declared_file_languages(out_root),
        filename=filename,
        target_locale=target_locale,
    )

    modified_parts = sorted({str(plan["part"]) for plan in planned})
    return DocumentExportSummary(
        output_bytes=out_bytes,
        export_format="txlf",
        media_type=FORMAT_MEDIA_TYPES["txlf"],
        canonical_extension=".txlf",
        modified_parts=modified_parts,
        reconstructed_nodes=len(planned),
        untouched_parts_count=max(0, len({e["part"] for e in languages_before}) - len(modified_parts)),
        validation_report={
            "no_op": False,
            "byte_identical": False,
            **language_report,
            "target_language_validated": True,
            "units_total": units_total,
            "protected_units": protected_units,
            "units_rewritten": len(planned),
            "segments_rewritten": rewritten_targets,
            "state_updates": state_updates,
            "stale_match_attributes_cleared": stale_attributes_cleared,
            "verified_targets": verified_targets,
            "txlf_inventory": txlf_after,
        },
    )


__all__ = ["reconstruct_txlf_document"]
