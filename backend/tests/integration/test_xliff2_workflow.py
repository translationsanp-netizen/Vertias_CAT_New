"""End-to-end OASIS XLIFF 2.0 specialist workflow.

Covers root-namespace/version detection, ``file``/``group``/``unit``/``segment``/``ignorable``
structure and stable identity, the full 2.0 inline vocabulary, ``state``/``subState`` carry-over
gating, protected (``translate="no"``/``<mrk translate="no">``) content, notes/originalData/
module/vendor preservation, ``target/@order`` validation and preservation (never reordering),
zero-change byte identity, changed export + skeleton reconstruction, deterministic repeated
export, re-import identity stability, delivery/job persistence, capability declarations and RTL
handling.

All fixtures are synthetic (`tests/fixtures/xliff2_factory.py`); no staging or production
system is touched.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from lxml import etree
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import ExportDelivery, ProcessingJob
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode
from app.filters.detector import detect_and_validate_document
from app.filters.registry import parse_document_package, reconstruct_document_package
from app.main import create_app
from app.services.preview_service import build_verified_document_preview  # noqa: F401
from app.services.visual_preview_service import get_backend_visual_format_capability
from tests.fixtures.xliff2_factory import (
    VENDOR_NS,
    XLIFF2_NS,
    basic_xliff2,
    bom_xliff2,
    inline_codes_xliff2,
    metadata_and_modules_xliff2,
    minimal_xliff2,
    multifile_nested_groups_xliff2,
    placeholder_mismatch_target_xliff2,
    prefixed_xliff2,
    protected_content_xliff2,
    rtl_targets_xliff2,
    state_variants_xliff2,
    structurally_invalid_target_xliff2,
    target_language_mismatch_xliff2,
    target_order_implicit_xliff2,
    target_order_xliff2,
)

XLIFF2_MEDIA_TYPE = "application/xliff+xml"
# lxml expands the reserved xml: prefix to Clark notation.
XML_LANG = "{http://www.w3.org/XML/1998/namespace}lang"
XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"


def _settings(tmp_path: Path, name: str = "xliff2_wf.db") -> Settings:
    return Settings(
        database_url=f"sqlite:///{(tmp_path / name).as_posix()}",
        storage_root=tmp_path / f"store_{name}",
        environment="test",
        render_worker_enabled=False,
    )


def _write(tmp_path: Path, name: str, payload: bytes) -> Path:
    path = tmp_path / name
    path.write_bytes(payload)
    return path


def _parse(tmp_path: Path, payload: bytes, name: str = "sample.xlf", **kwargs):
    settings = kwargs.pop("settings", None) or _settings(tmp_path)
    path = _write(tmp_path, name, payload)
    return (
        parse_document_package(
            path,
            name,
            source_locale=kwargs.pop("source_locale", "en-US"),
            target_locale=kwargs.pop("target_locale", "fa-AF"),
            settings=settings,
            **kwargs,
        ),
        path,
        settings,
    )


def _zero_revision_nodes(parsed):
    """Export inputs with no active translation (revision 0) for every segment."""
    from app.filters.docx.exporter import NodeExportInput

    return [
        NodeExportInput(
            node_id=node.structural_path,
            part_name=node.part_name,
            structural_path=node.structural_path,
            locator_json=node.locator_json,
            segments=[
                (seg.ordinal_in_node, 0, seg.source_text, "") for seg in node.segments
            ],
            statuses=[None for _ in node.segments],
        )
        for node in parsed.nodes
    ]


def _imported_target_nodes(parsed):
    """Export inputs that repeat the already-imported target (revision 1, unchanged text)."""
    from app.filters.docx.exporter import NodeExportInput

    return [
        NodeExportInput(
            node_id=node.structural_path,
            part_name=node.part_name,
            structural_path=node.structural_path,
            locator_json=node.locator_json,
            segments=[
                (seg.ordinal_in_node, 1, seg.source_text, seg.initial_target)
                for seg in node.segments
            ],
            statuses=[seg.initial_status or "translated" for seg in node.segments],
        )
        for node in parsed.nodes
    ]


def _export_nodes(parsed, *, translated: dict[int, str] | None = None, statuses=None):
    """Build ``NodeExportInput`` values from a parsed document (no DB needed)."""
    from app.filters.docx.exporter import NodeExportInput

    translated = translated or {}
    nodes = []
    for node in parsed.nodes:
        segments = []
        node_statuses = []
        for seg in node.segments:
            if seg.ordinal in translated:
                target = translated[seg.ordinal]
            else:
                target = seg.initial_target
            revision = 1 if target else 0
            segments.append((seg.ordinal_in_node, revision, seg.source_text, target))
            node_statuses.append(
                (statuses or {}).get(seg.ordinal, seg.initial_status or "translated")
            )
        nodes.append(
            NodeExportInput(
                node_id=node.structural_path,
                part_name=node.part_name,
                structural_path=node.structural_path,
                locator_json=node.locator_json,
                segments=segments,
                statuses=node_statuses,
            )
        )
    return nodes


def _container_target_attrs(payload: bytes) -> list[dict[str, str]]:
    """Attribute maps of every ``<target>`` in document (container) order."""
    root = etree.fromstring(payload)
    out: list[dict[str, str]] = []
    for container in root.iter():
        if not isinstance(container.tag, str):
            continue
        if container.tag not in {
            f"{{{XLIFF2_NS}}}segment",
            f"{{{XLIFF2_NS}}}ignorable",
        }:
            continue
        target = container.find(f"{{{XLIFF2_NS}}}target")
        out.append(dict(target.attrib) if target is not None else {})
    return out


def _target_texts(payload: bytes) -> list[str]:
    root = etree.fromstring(payload)
    return [
        "".join(el.itertext())
        for el in root.iter(f"{{{XLIFF2_NS}}}target")
        if el is not None
    ]


# ── Detection ───────────────────────────────────────────────────────────────


def test_xliff2_detection_uses_validated_root_not_extension(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, "sample.xlf", minimal_xliff2())
    detected = detect_and_validate_document(path, "sample.xlf", settings)
    assert detected.detected_format == "xliff2"
    assert detected.filter_id == "xliff2-core-v1"
    assert detected.filter_version == "1.0.0"
    assert detected.media_type == XLIFF2_MEDIA_TYPE
    assert detected.canonical_extension == ".xlf"
    assert detected.part_inventory[0]["translatable"] is True
    assert [w["code"] for w in detected.package_warnings] == ["xliff2.dialect_detected"]

    # The same validated root is detected for the `.xliff` extension too.
    other = _write(tmp_path, "sample.xliff", minimal_xliff2())
    assert (
        detect_and_validate_document(other, "sample.xliff", settings).detected_format
        == "xliff2"
    )


def test_xliff2_prefix_variant_is_accepted(tmp_path: Path) -> None:
    """`x:xliff`/`x:file` with the correct URI is valid XLIFF 2.0 (prefix-agnostic)."""
    settings = _settings(tmp_path)
    path = _write(tmp_path, "prefixed.xlf", prefixed_xliff2())
    detected = detect_and_validate_document(path, "prefixed.xlf", settings)
    assert detected.detected_format == "xliff2"
    parsed = parse_document_package(
        path,
        "prefixed.xlf",
        source_locale="en-US",
        target_locale="fa-AF",
        settings=settings,
    )
    assert [s.source_plain for n in parsed.nodes for s in n.segments] == [
        "Prefixed namespace text."
    ]


# ── Structure & identity ────────────────────────────────────────────────────


def test_xliff2_structure_groups_units_segments_and_ignorables(tmp_path: Path) -> None:
    parsed, _path, _configured = _parse(tmp_path, multifile_nested_groups_xliff2())
    assert parsed.detected.detected_format == "xliff2"
    stats = parsed.stats["xliff2"]
    assert stats["files"] == 2
    assert stats["units"] == 3
    assert stats["segments"] == 4
    assert stats["ignorables"] == 1
    assert stats["groups"] == 2
    assert stats["filter_id"] == "xliff2-core-v1"

    parts = [n.part_name for n in parsed.nodes]
    assert parts == ["f1", "f1", "f2"]
    nested = parsed.nodes[2]
    assert nested.locator_json["group_path"] == ["g1", "g2"]
    assert nested.locator_json["unit_key"] == "f2#u:u1"
    # `<ignorable>` is never turned into a translatable segment.
    assert [s.ordinal_in_node for s in nested.segments] == [0, 1]
    assert all("ignorable" not in s.source_text for s in nested.segments)
    warnings = {w["code"] for w in parsed.warnings}
    assert "xliff2.ignorables_preserved" in warnings


def test_xliff2_identity_is_deterministic_across_repeated_imports(
    tmp_path: Path,
) -> None:
    payload = multifile_nested_groups_xliff2()
    first, _p1, settings = _parse(tmp_path, payload, "repeat1.xlf")
    second, _p2, _settings2 = _parse(
        tmp_path, payload, "repeat2.xlf", settings=settings
    )

    def identity(parsed) -> list[tuple[str, str, int]]:
        return [
            (node.locator_json["unit_key"], seg.natural_key, seg.ordinal_in_node)
            for node in parsed.nodes
            for seg in node.segments
        ]

    assert identity(first) == identity(second)
    assert len({key for _u, key, _o in identity(first)}) == len(identity(first))


def test_xliff2_minimal_document_and_optional_segment_id(tmp_path: Path) -> None:
    parsed, _path, _s = _parse(tmp_path, minimal_xliff2())
    assert len(parsed.nodes) == 1
    node = parsed.nodes[0]
    assert node.locator_json["unit_key"] == "f1#u:u1"
    assert len(node.segments) == 1
    assert (
        node.segments[0].source_plain
        == "Procurement framework agreement signed in 2026."
    )


# ── Inline codes ────────────────────────────────────────────────────────────


def test_xliff2_inline_vocabulary_is_preserved_and_typed(tmp_path: Path) -> None:
    parsed, path, settings = _parse(tmp_path, inline_codes_xliff2())
    node = parsed.nodes[0]
    segment = node.segments[0]
    registry = node.locator_json["tag_registry"]
    kinds = {spec["native_ref"]["kind"] for spec in registry.values()}
    assert kinds == {
        "xliff2_pc",
        "xliff2_ph",
        "xliff2_sc_ec",
        "xliff2_mrk",
        "xliff2_sm_em",
        "xliff2_cp",
    }
    assert "<g1>" in segment.source_text and "</g1>" in segment.source_text
    assert "<ph" in segment.source_text
    assert segment.initial_status == "translated"
    assert segment.initial_target  # the mirrored target is structurally compatible

    # A changed export rebuilds every inline form in the 2.0 vocabulary.
    nodes = _export_nodes(
        parsed, translated={segment.ordinal: "نوی متن <g1>رایانه</g1>."}
    )
    summary = reconstruct_document_package(
        path,
        nodes,
        detected_format="xliff2",
        filename="sample.xlf",
        target_locale="fa-AF",
        settings=settings,
    )
    out_root = etree.fromstring(summary.output_bytes)
    names = {
        el.tag.rsplit("}", 1)[-1] for el in out_root.iter() if isinstance(el.tag, str)
    }
    assert {"pc", "ph", "sc", "ec", "mrk", "sm", "em", "cp"} <= names
    # Only the rewritten target lost the source's codes; the source keeps all of them.
    source_els = [el for el in out_root.iter() if el.tag == f"{{{XLIFF2_NS}}}source"]
    assert any(el.find(f"{{{XLIFF2_NS}}}sc") is not None for el in source_els)


# ── Target carry-over policy ────────────────────────────────────────────────


def test_xliff2_target_carry_over_states(tmp_path: Path) -> None:
    parsed, _path, _s = _parse(tmp_path, state_variants_xliff2())
    by_unit = {n.locator_json["unit_id"]: n.segments[0] for n in parsed.nodes}

    assert by_unit["u-translated"].initial_status == "translated"
    assert by_unit["u-reviewed"].initial_status == "reviewed"
    assert by_unit["u-final"].initial_status == "confirmed"
    assert by_unit["u-initial"].initial_target == ""  # state=initial is never imported
    assert by_unit["u-draft"].initial_target == ""  # draft subState is never imported
    assert (
        by_unit["u-rejected"].initial_target == ""
    )  # rejected subState is never imported
    assert by_unit["u-ghost"].initial_target == ""  # approved state but no target
    assert by_unit["u-plain"].initial_target == ""

    stats = parsed.stats["xliff2"]
    assert stats["targets_imported"] == 3
    assert stats["targets_rejected"] == 3
    assert stats["state_without_target"] == 1
    warning_codes = {w["code"] for w in parsed.warnings}
    assert {
        "xliff2.target_state_not_imported",
        "xliff2.state_without_target",
    } <= warning_codes


def test_xliff2_target_language_mismatch_is_never_imported(tmp_path: Path) -> None:
    parsed, _path, _s = _parse(tmp_path, target_language_mismatch_xliff2())
    segment = parsed.nodes[0].segments[0]
    assert segment.initial_target == ""
    assert parsed.stats["xliff2"]["targets_language_skipped"] == 1
    assert "xliff2.target_language_mismatch_ignored" in {
        w["code"] for w in parsed.warnings
    }


@pytest.mark.parametrize(
    "fixture", [structurally_invalid_target_xliff2, placeholder_mismatch_target_xliff2]
)
def test_xliff2_structurally_invalid_targets_are_rejected(
    tmp_path: Path, fixture
) -> None:
    parsed, _path, _s = _parse(tmp_path, fixture())
    segment = parsed.nodes[0].segments[0]
    assert segment.initial_target == ""
    assert segment.initial_status == ""
    assert parsed.stats["xliff2"]["targets_rejected"] == 1
    assert "xliff2.target_rejected_structural" in {w["code"] for w in parsed.warnings}


# ── Protected content, notes, modules, original data ────────────────────────


def test_xliff2_protected_units_and_mrk_spans(tmp_path: Path) -> None:
    parsed, _path, _s = _parse(tmp_path, protected_content_xliff2())
    protected = [n for n in parsed.nodes if n.locator_json["unit_id"] == "u-locked"]
    assert protected and protected[0].translatable is False
    assert protected[0].segments == []

    mrk_unit = next(n for n in parsed.nodes if n.locator_json["unit_id"] == "u-mrk")
    segment = mrk_unit.segments[0]
    assert "ACME" not in segment.source_text  # protected span becomes a placeholder
    assert parsed.stats["xliff2"]["protected_spans"] == 1
    protected_specs = [
        spec
        for spec in mrk_unit.locator_json["tag_registry"].values()
        if spec["native_ref"]["kind"] == "xliff2_protected_mrk"
    ]
    assert protected_specs and protected_specs[0]["protected_text"] == "© ACME 2026"


def test_xliff2_notes_original_data_modules_and_vendor_extensions(
    tmp_path: Path,
) -> None:
    parsed, path, settings = _parse(tmp_path, metadata_and_modules_xliff2())
    stats = parsed.stats["xliff2"]
    assert stats["notes_units"] == 1
    assert stats["original_data_units"] == 1
    assert stats["skeleton_files"] == 1
    assert stats["unsupported_modules"] == ["metadata"]
    assert stats["vendor_namespaces"] == ["https://example.test/vendor/xliff2/1.0"]
    warning_codes = {w["code"] for w in parsed.warnings}
    assert {
        "xliff2.skeleton_preserved",
        "xliff2.unsupported_module_preserved",
        "xliff2.vendor_extension_preserved",
    } <= warning_codes

    summary = reconstruct_document_package(
        path,
        _export_nodes(
            parsed, translated={parsed.nodes[0].segments[0].ordinal: "Metadane po."}
        ),
        detected_format="xliff2",
        filename="sample.xlf",
        target_locale="fa-AF",
        settings=settings,
    )
    out_root = etree.fromstring(summary.output_bytes)
    serialized = etree.tostring(out_root, encoding="unicode")
    assert (
        "md:meta" in serialized and "v:ext" in serialized and "skeleton" in serialized
    )
    assert '<note id="n1" category="file">' in serialized
    assert '<data id="d1">&lt;i&gt;</data>' in serialized


# ── Export: zero-change identity, reconstruction, determinism ───────────────


@pytest.mark.parametrize("fixture", [minimal_xliff2, basic_xliff2, bom_xliff2])
def test_xliff2_zero_change_export_is_byte_identical(tmp_path: Path, fixture) -> None:
    payload = fixture()
    parsed, path, settings = _parse(tmp_path, payload)
    nodes = _zero_revision_nodes(parsed)
    summary = reconstruct_document_package(
        path,
        nodes,
        detected_format="xliff2",
        filename="sample.xlf",
        target_locale="fa-AF",
        settings=settings,
    )
    assert summary.output_bytes == payload  # BOM (when present) is preserved too
    assert summary.validation_report["no_op_byte_identical"] is True
    assert summary.export_format == "xliff2"
    assert summary.canonical_extension == ".xlf"
    assert summary.modified_parts == []


def test_xliff2_changed_export_preserves_skeleton_and_is_deterministic(
    tmp_path: Path,
) -> None:
    payload = multifile_nested_groups_xliff2()
    parsed, path, settings = _parse(tmp_path, payload)
    second_segment = parsed.nodes[2].segments[1]
    nodes = _export_nodes(
        parsed,
        translated={second_segment.ordinal: "بند دوم ترجمه شد."},
        statuses={second_segment.ordinal: "confirmed"},
    )
    summary = reconstruct_document_package(
        path,
        nodes,
        detected_format="xliff2",
        filename="sample.xlf",
        target_locale="fa-AF",
        settings=settings,
    )
    report = summary.validation_report
    assert report["no_op_byte_identical"] is False
    assert report["changed_export_byte_identical"] is False  # never claimed
    assert report["structure_inventory_equal"] is True
    assert report["source_texts_unchanged"] is True
    assert report["reparse_ok"] is True
    assert report["segments_rewritten"] == 1

    # The rewritten segment carries the translation and the mapped state.
    out_root = etree.fromstring(summary.output_bytes)
    target_texts = [
        "".join(el.itertext())
        for el in out_root.iter()
        if el.tag == f"{{{XLIFF2_NS}}}target"
    ]
    assert "بند دوم ترجمه شد." in target_texts
    states = {
        str(el.get("id")): el.get("state")
        for el in out_root.iter()
        if el.tag == f"{{{XLIFF2_NS}}}segment"
    }
    assert states["s2"] == "final"

    # Old source bytes are untouched (the skeleton is never regenerated).
    assert path.read_bytes() == payload

    # Deterministic repeat export: identical bytes.
    again = reconstruct_document_package(
        path,
        nodes,
        detected_format="xliff2",
        filename="sample.xlf",
        target_locale="fa-AF",
        settings=settings,
    )
    assert again.output_bytes == summary.output_bytes
    assert (
        hashlib.sha256(again.output_bytes).hexdigest()
        == hashlib.sha256(summary.output_bytes).hexdigest()
    )


def test_xliff2_export_clears_stale_substate_when_state_changes(tmp_path: Path) -> None:
    parsed, path, settings = _parse(tmp_path, state_variants_xliff2())
    draft_unit = next(n for n in parsed.nodes if n.locator_json["unit_id"] == "u-draft")
    segment = draft_unit.segments[0]
    nodes = _export_nodes(
        parsed,
        translated={segment.ordinal: "نوی پیش‌نویس."},
        statuses={segment.ordinal: "reviewed"},
    )
    summary = reconstruct_document_package(
        path,
        nodes,
        detected_format="xliff2",
        filename="sample.xlf",
        target_locale="fa-AF",
        settings=settings,
    )
    out_root = etree.fromstring(summary.output_bytes)
    draft_segment = next(
        el
        for el in out_root.iter()
        if el.tag == f"{{{XLIFF2_NS}}}segment"
        and el.get("id") == "s1"
        and el.find(f"{{{XLIFF2_NS}}}target") is not None
        and "پیش‌نویس" in "".join(el.itertext())
    )
    assert draft_segment.get("state") == "reviewed"
    assert draft_segment.get("subState") is None
    assert summary.validation_report["sub_states_cleared"] == 1


def test_xliff2_export_fails_closed_when_a_tag_cannot_be_rebuilt(
    tmp_path: Path,
) -> None:
    parsed, path, settings = _parse(tmp_path, basic_xliff2())
    segment = parsed.nodes[0].segments[0]
    broken = parsed.nodes[0]
    from app.filters.docx.exporter import NodeExportInput

    node = NodeExportInput(
        node_id=broken.structural_path,
        part_name=broken.part_name,
        structural_path=broken.structural_path,
        locator_json={**broken.locator_json, "tag_registry": {}},  # registry lost
        segments=[(0, 1, segment.source_text, "<g9>unregistered</g9>")],
        statuses=["translated"],
    )
    with pytest.raises(CatDomainError) as exc:
        reconstruct_document_package(
            path,
            [node],
            detected_format="xliff2",
            filename="sample.xlf",
            target_locale="fa-AF",
            settings=settings,
        )
    assert exc.value.code == DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED


def test_xliff2_export_refuses_a_foreign_skeleton(tmp_path: Path) -> None:
    """Export re-validates the root: a 1.2 skeleton can never be exported as 2.0."""
    from tests.fixtures.xliff_factory import basic_xliff

    settings = _settings(tmp_path)
    path = _write(tmp_path, "legacy.xlf", basic_xliff())
    with pytest.raises(CatDomainError) as exc:
        reconstruct_document_package(
            path,
            [],
            detected_format="xliff2",
            filename="legacy.xlf",
            target_locale="fa-AF",
            settings=settings,
        )
    assert exc.value.code == DiagnosticErrorCode.XLIFF2_NAMESPACE_MISMATCH
    assert exc.value.http_status == 400


# ── target/@order (XLIFF 2.0 §4.3.1.24, §4.8.2) ─────────────────────────────


def test_xliff2_target_order_keeps_source_target_association(tmp_path: Path) -> None:
    """Non-monotonic ``target/@order`` is metadata: segments keep their own target."""
    parsed, _path, _settings_used = _parse(tmp_path, target_order_xliff2())
    stats = parsed.stats["xliff2"]
    assert stats["units"] == 1
    assert stats["segments"] == 5
    assert stats["ignorables"] == 1
    assert stats["containers"] == 6
    assert stats["targets_imported"] == 5
    assert stats["target_order_attributes"] == 6
    assert stats["reordered_units"] == 1

    unit = parsed.nodes[0]
    # Segments stay in document (source) order — the target order is NOT applied.
    pairs = [(seg.source_plain, seg.initial_target) for seg in unit.segments]
    assert pairs == [
        ("Segment one.", "قطعه یک."),
        ("Segment two.", "قطعه دو."),
        ("Segment three.", "قطعه سه."),
        ("Segment four.", "قطعه چهار."),
        ("Segment five.", "قطعه پنج."),
    ]
    # The validated metadata is recorded per segment (5, 1, 3, 6, 4 — the ignorable holds 2).
    assert [
        item["resolved_target_order"] for item in unit.locator_json["segment_map"]
    ] == [
        5,
        1,
        3,
        6,
        4,
    ]
    assert [
        item["target_order_attribute"] for item in unit.locator_json["segment_map"]
    ] == ["5", "1", "3", "6", "4"]

    # The limitation is reported, never silently claimed as order-aware processing.
    warning = next(
        w for w in parsed.warnings if w["code"] == "xliff2.target_order_not_interpreted"
    )
    assert "does not reorder segments" in warning["message"]
    assert "preserved verbatim on export" in warning["message"]


def test_xliff2_changed_export_preserves_target_order_and_attributes(
    tmp_path: Path,
) -> None:
    payload = target_order_xliff2()
    parsed, path, settings = _parse(tmp_path, payload)
    assert [a["order"] for a in _container_target_attrs(payload)] == [
        "5",
        "1",
        "3",
        "2",
        "6",
        "4",
    ]

    segment = parsed.nodes[0].segments[1]  # "Segment two." → target order="1"
    nodes = _export_nodes(
        parsed,
        translated={segment.ordinal: "قطعه دو بازنویسی شد."},
        statuses={segment.ordinal: "confirmed"},
    )
    summary = reconstruct_document_package(
        path,
        nodes,
        detected_format="xliff2",
        filename="sample.xlf",
        target_locale="fa-AF",
        settings=settings,
    )
    assert summary.validation_report["segments_rewritten"] == 1
    assert summary.validation_report["structure_inventory_equal"] is True
    assert summary.validation_report["source_texts_unchanged"] is True
    assert summary.validation_report["changed_export_byte_identical"] is False

    # Exact order values (never renumbered) and every other target attribute survive.
    attrs = _container_target_attrs(summary.output_bytes)
    assert [a["order"] for a in attrs] == ["5", "1", "3", "2", "6", "4"]
    assert attrs[0] == {"order": "5", XML_LANG: "fa-AF", XML_SPACE: "preserve"}
    assert attrs[1] == {"order": "1", f"{{{VENDOR_NS}}}origin": "mt"}
    assert attrs[2] == {"order": "3"}
    assert attrs[3] == {"order": "2"}  # the <ignorable> target
    assert attrs[4] == {"order": "6"}
    assert attrs[5] == {"order": "4", XML_SPACE: "preserve"}

    # Only the rewritten target's text changed; everyone else is byte-stable.
    texts = _target_texts(summary.output_bytes)
    assert texts == [
        "قطعه یک.",
        "قطعه دو بازنویسی شد.",
        "قطعه سه.",
        " ",
        "قطعه چهار.",
        "قطعه پنج.",
    ]
    # The uploaded skeleton is never rewritten in place.
    assert path.read_bytes() == payload

    # Re-import: same identity, same source/target association, same order metadata.
    reparsed, _re_path, _re_settings = _parse(
        tmp_path, summary.output_bytes, name="reexport.xlf"
    )
    assert [seg.natural_key for n in parsed.nodes for seg in n.segments] == [
        seg.natural_key for n in reparsed.nodes for seg in n.segments
    ]
    assert [seg.source_plain for n in reparsed.nodes for seg in n.segments] == [
        "Segment one.",
        "Segment two.",
        "Segment three.",
        "Segment four.",
        "Segment five.",
    ]
    assert [seg.initial_target for n in reparsed.nodes for seg in n.segments] == [
        "قطعه یک.",
        "قطعه دو بازنویسی شد.",
        "قطعه سه.",
        "قطعه چهار.",
        "قطعه پنج.",
    ]
    assert [seg.initial_status for n in reparsed.nodes for seg in n.segments] == [
        "translated",
        "confirmed",
        "translated",
        "translated",
        "reviewed",
    ]
    assert [
        item["resolved_target_order"]
        for item in reparsed.nodes[0].locator_json["segment_map"]
    ] == [5, 1, 3, 6, 4]


def test_xliff2_target_order_zero_change_export_is_byte_identical(
    tmp_path: Path,
) -> None:
    for payload in (
        target_order_xliff2(),
        # An explicit '+' sign is a valid `xs:int` lexical form: accepted, never normalised.
        target_order_xliff2().replace(b'order="4"', b'order="+4"'),
    ):
        parsed, path, settings = _parse(tmp_path, payload)
        summary = reconstruct_document_package(
            path,
            _zero_revision_nodes(parsed),
            detected_format="xliff2",
            filename="sample.xlf",
            target_locale="fa-AF",
            settings=settings,
        )
        assert summary.validation_report["no_op_byte_identical"] is True
        assert summary.output_bytes == payload
        assert (
            hashlib.sha256(summary.output_bytes).hexdigest()
            == hashlib.sha256(payload).hexdigest()
        )


def test_xliff2_target_order_mixed_with_implicit_order(tmp_path: Path) -> None:
    """A target without ``order`` keeps its implicit sibling position (§4.3.1.24)."""
    parsed, path, settings = _parse(tmp_path, target_order_implicit_xliff2())
    stats = parsed.stats["xliff2"]
    assert stats["target_order_attributes"] == 1
    assert stats["reordered_units"] == 1
    unit = parsed.nodes[0]
    assert [
        (item["target_order_attribute"], item["resolved_target_order"])
        for item in unit.locator_json["segment_map"]
    ] == [("", 1), ("3", 3), ("", None)]  # segment #3 carries no target at all

    segment = unit.segments[0]
    nodes = _export_nodes(
        parsed,
        translated={segment.ordinal: "اول بازنویسی شد."},
        statuses={segment.ordinal: "translated"},
    )
    summary = reconstruct_document_package(
        path,
        nodes,
        detected_format="xliff2",
        filename="sample.xlf",
        target_locale="fa-AF",
        settings=settings,
    )
    attrs = _container_target_attrs(summary.output_bytes)
    assert attrs[0] == {}  # still implicit: exporting never invents an order attribute
    assert attrs[1] == {"order": "3"}


def test_xliff2_target_attributes_are_part_of_the_structural_inventory(
    tmp_path: Path,
) -> None:
    """Target *attributes* are compared after export; target text never is."""
    from app.filters.xliff2.signature import diff_structures, document_inventory

    root = etree.fromstring(target_order_xliff2())
    inventory = document_inventory(root)
    container = inventory["files"][0]["units"][0]["containers"][1]
    assert container["target_attributes"] == {
        "order": "1",
        f"{{{VENDOR_NS}}}origin": "mt",
    }

    # Changing only the target text is exactly what a changed export may do: no diff.
    target = root.findall(f".//{{{XLIFF2_NS}}}target")[1]
    target.text = "متن تازه"
    text_only = document_inventory(root)
    assert diff_structures(inventory, text_only) == []

    # Dropping/renumbering a target attribute is a structural difference.
    target.attrib["order"] = "5"
    mutated = document_inventory(root)
    differences = diff_structures(inventory, mutated)
    assert differences
    assert any("target_attributes" in item for item in differences)

    # The exporter's own validator therefore fails closed instead of shipping the change.
    from app.filters.xliff2.exporter import _validate_export

    with pytest.raises(CatDomainError) as exc:
        _validate_export(
            etree.tostring(root),
            filename="sample.xlf",
            settings=_settings(tmp_path),
            expected_inventory=inventory,
            expected_targets={},
            rewritten_count=0,
        )
    assert exc.value.code == DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED
    assert any(
        "target_attributes" in item
        for item in exc.value.diagnostics.get("differences", [])
    )


# ── RTL handling ────────────────────────────────────────────────────────────


def test_xliff2_rtl_targets_are_preserved_verbatim(tmp_path: Path) -> None:
    parsed, path, settings = _parse(
        tmp_path, rtl_targets_xliff2(), target_locale="ps-AF"
    )
    assert parsed.stats["xliff2"]["targets_imported"] == 3
    targets = [n.segments[0].initial_target for n in parsed.nodes]
    assert any("\u200c" in text or "\u0645" in text for text in targets)
    assert all(target for target in targets)

    nodes = _imported_target_nodes(parsed)
    summary = reconstruct_document_package(
        path,
        nodes,
        detected_format="xliff2",
        filename="sample.xlf",
        target_locale="ps-AF",
        settings=settings,
    )
    assert summary.output_bytes == path.read_bytes()  # all targets already in sync
    assert summary.validation_report["no_op_byte_identical"] is True


# ── API / delivery / capability integration ─────────────────────────────────


def test_xliff2_api_upload_translate_export_delivery(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "xliff2_api.db")
    app = create_app(settings)
    payload = basic_xliff2()

    with TestClient(app) as client:
        project = client.post(
            "/api/v1/projects",
            json={
                "name": "XLIFF 2.0 API",
                "source_locale": "en-US",
                "target_locale": "fa-AF",
            },
        )
        assert project.status_code in (200, 201), project.text
        project_id = project.json()["id"]

        upload = client.post(
            f"/api/v1/projects/{project_id}/documents",
            files={"file": ("dossier.xlf", payload, XLIFF2_MEDIA_TYPE)},
        )
        assert upload.status_code == 201, upload.text
        doc = upload.json()
        assert doc["format"] == "xliff2"
        document_id = doc["id"]

        with Session(app.state.db_manager.engine) as db:
            sfv_format = db.execute(
                text(
                    "SELECT detected_format, filter_id FROM source_file_versions "
                    "WHERE id = (SELECT source_file_version_id FROM document_models "
                    "WHERE id = :d)"
                ),
                {"d": document_id},
            ).one()
        assert tuple(sfv_format) == ("xliff2", "xliff2-core-v1")

        segments = client.get(f"/api/v1/documents/{document_id}/segments").json()[
            "items"
        ]
        assert len(segments) == 3
        first = segments[0]
        saved = client.put(
            f"/api/v1/segments/{first['id']}/target",
            json={
                "target_text": "قرارداد چارچوب در سال ۲۰۲۶ امضا شد.",
                "status": "confirmed",
                "based_on_revision_no": first["current_revision_no"],
                "idempotency_key": "xliff2-api-save-1",
                "origin": "human",
            },
        )
        assert saved.status_code == 200, saved.text

        export = client.post(
            f"/api/v1/documents/{document_id}/export",
            json={"require_all_confirmed": False, "notes": "XLFF 2.0 deliverable"},
        )
        assert export.status_code == 200, export.text
        report = export.json()
        assert report["export_format"] == "xliff2"
        assert report["export_filename"].endswith(".xlf")
        assert report["validation"]["structure_inventory_equal"] is True

        download = client.get(report["download_url"])
        assert download.status_code == 200
        out_root = etree.fromstring(download.content)
        assert out_root.get("version") == "2.0"
        out_targets = [
            "".join(el.itertext())
            for el in out_root.iter()
            if el.tag == f"{{{XLIFF2_NS}}}target"
        ]
        assert "قرارداد چارچوب در سال ۲۰۲۶ امضا شد." in out_targets

        # The delivery row records the honest format and the generic export job type.
        with Session(app.state.db_manager.engine) as db:
            deliveries = db.scalars(
                select(ExportDelivery).where(ExportDelivery.document_id == document_id)
            ).all()
            assert [d.export_format for d in deliveries] == ["xliff2"]
            jobs = db.scalars(
                select(ProcessingJob).where(
                    ProcessingJob.output_artifact_id.is_not(None)
                )
            ).all()
            assert any(job.job_type == "export_document" for job in jobs)

        # Re-importing the exported file keeps unit/segment identity stable.
        reupload = client.post(
            f"/api/v1/projects/{project_id}/documents",
            files={"file": ("dossier_fa-AF.xlf", download.content, XLIFF2_MEDIA_TYPE)},
        )
        assert reupload.status_code == 201, reupload.text
        reuploaded_id = reupload.json()["id"]
        re_segments = client.get(f"/api/v1/documents/{reuploaded_id}/segments").json()[
            "items"
        ]
        assert [s["natural_key"] for s in re_segments] == [
            s["natural_key"] for s in segments
        ]
        assert re_segments[0]["status"] == "confirmed"
        assert re_segments[0]["target_text"].startswith("قرارداد")


def test_xliff2_health_and_capability_declarations(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "xliff2_health.db")
    app = create_app(settings)
    with TestClient(app) as client:
        health = client.get("/api/v1/health").json()
    documents = health["supported_formats_v1"]["documents"]
    assert "xliff2" in documents
    assert (
        "xliff2 (OASIS XLIFF 2.0 core, 2014)"
        in health["supported_formats_v1"]["interchange"]
    )

    capability = get_backend_visual_format_capability("xliff2")
    assert capability["support_status"] == "unsupported"
    assert capability["supported"] is False
    assert capability["adapter_id"] is None
    assert capability["pdf_export_filter"] is None
    assert capability["fidelity_tier"] is None
    assert capability["canonical_extension"] == ".xlf"


def test_xliff2_limits_are_enforced(tmp_path: Path) -> None:
    from tests.fixtures.xliff2_factory import deep_groups_xliff2, many_units_xliff2

    settings = _settings(tmp_path, "xliff2_limits.db").model_copy(
        update={"max_xliff2_units": 2, "max_xliff2_group_depth": 3}
    )
    units_path = _write(tmp_path, "many.xlf", many_units_xliff2(count=4))
    with pytest.raises(CatDomainError) as units_exc:
        parse_document_package(
            units_path,
            "many.xlf",
            source_locale="en-US",
            target_locale="fa-AF",
            settings=settings,
        )
    assert units_exc.value.code == DiagnosticErrorCode.XLIFF2_LIMIT_EXCEEDED

    deep_path = _write(tmp_path, "deep.xlf", deep_groups_xliff2(depth=6))
    with pytest.raises(CatDomainError) as deep_exc:
        parse_document_package(
            deep_path,
            "deep.xlf",
            source_locale="en-US",
            target_locale="fa-AF",
            settings=settings,
        )
    assert deep_exc.value.code == DiagnosticErrorCode.XLIFF2_LIMIT_EXCEEDED
