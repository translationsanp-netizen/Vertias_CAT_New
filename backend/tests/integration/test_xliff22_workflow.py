"""End-to-end OASIS XLIFF 2.2 specialist workflow.

XLIFF 2.2 (Part 1: Core + Part 2: Extended, both **OASIS Committee Specifications** dated
13 March 2025 — not an OASIS Standard) is the first XLIFF 2.x version with its own core
namespace (``urn:oasis:names:tc:xliff:document:2.2``), so this suite concentrates on what
actually distinguishes it from 2.0/2.1:

* **namespace + version dispatch** — the 2.2 namespace with the exact raw ``version="2.2"``
  routes to the 2.2 profile, while 2.0/2.1 keep their own namespaces, profiles and contracts;
* the **ordered root content model** ``<notes>?``, ``<mda:metadata>?``, ``<file>+``;
* the conditional ``trgLang`` rule and ``xml:lang`` agreement;
* ``<note>/@ref`` scoped to the enclosing ``<unit>`` via Part 2 fragment identifiers;
* the **Plural, Gender and Select module** — every variant imported as its own translatable
  segment (never flattened), selectors preserved and re-validated on export;
* the **ITS Module** validated and preserved but explicitly **not interpreted**;
* **Change Tracking**, which 2.2 *removed*, preserved as extension data only;
* the unchanged core workflow: identities, ``state``/``subState`` carry-over,
  ``translate="no"`` protection, zero-change byte identity, skeleton-preserving changed
  export, deterministic repeats, re-import identity, delivery/job persistence and the
  truthful capability declarations.

Every fixture is synthetic (``tests/fixtures/xliff22_factory.py``, which reuses the 2.0
builders); no staging, production or live TMU-ANP system is touched.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from app.config import Settings
from app.db.models import ExportDelivery, ProcessingJob
from app.filters.detector import detect_and_validate_document
from app.filters.registry import parse_document_package, reconstruct_document_package
from app.filters.xliff2.signature import diff_structures, document_inventory
from app.main import create_app
from app.services.visual_preview_service import get_backend_visual_format_capability
from fastapi.testclient import TestClient
from lxml import etree
from sqlalchemy import select, text
from sqlalchemy.orm import Session
from tests.fixtures.xliff2_factory import basic_xliff2
from tests.fixtures.xliff21_factory import basic_xliff21
from tests.fixtures.xliff22_factory import (
    CHANGE_TRACKING_NS,
    ITSM_LEGACY_NS,
    ITSM_NS,
    PGS_NS,
    XLIFF22_NS,
    XLIFF22_VERSION,
    basic_xliff22,
    bom_xliff22,
    change_tracking_xliff22,
    full_core_xliff22,
    its_legacy_namespace_xliff22,
    its_xliff22,
    many_units_xliff22,
    metadata_20_module_xliff22,
    minimal_xliff22,
    note_ref_absolute_full_path_xliff22,
    note_ref_bare_id_xliff22,
    note_ref_nested_group_outer_selector_xliff22,
    note_ref_relative_inherits_file_xliff22,
    note_ref_relative_inherits_unit_xliff22,
    note_ref_source_inline_xliff22,
    note_ref_to_target_inline_xliff22,
    note_ref_xliff22,
    pgs_combined_xliff22,
    pgs_gender_xliff22,
    pgs_nested_in_group_xliff22,
    pgs_ordinal_xliff22,
    pgs_plural_xliff22,
    pgs_select_xliff22,
    prefixed_xliff22,
    protected_content_xliff22,
    vendor_extension_xliff22,
    xliff20_document,
)

XLIFF_MEDIA_TYPE = "application/xliff+xml"


def _settings(tmp_path: Path, name: str = "xliff22_wf.db") -> Settings:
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
    parsed = parse_document_package(
        path,
        name,
        source_locale=kwargs.pop("source_locale", "en-US"),
        target_locale=kwargs.pop("target_locale", "fa-AF"),
        settings=settings,
        **kwargs,
    )
    return parsed, path, settings


def _export_nodes(parsed, *, translated: dict[int, str] | None = None, statuses=None):
    """Build ``NodeExportInput`` values from a parsed document (no DB needed)."""
    from app.filters.docx.exporter import NodeExportInput

    translated = translated or {}
    nodes = []
    for node in parsed.nodes:
        segments = []
        node_statuses = []
        for seg in node.segments:
            target = translated.get(seg.ordinal, seg.initial_target)
            segments.append((seg.ordinal_in_node, 1 if target else 0, seg.source_text, target))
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


def _export(parsed, path: Path, settings: Settings, **kwargs):
    return reconstruct_document_package(
        path,
        _export_nodes(parsed, **kwargs),
        detected_format="xliff22",
        filename=path.name,
        target_locale="fa-AF",
        settings=settings,
    )


def _targets(payload: bytes) -> list[str]:
    root = etree.fromstring(payload)
    return ["".join(el.itertext()) for el in root.iter(f"{{{XLIFF22_NS}}}target")]


# ── Detection & namespace/version dispatch ──────────────────────────────────────────────


def test_xliff22_detection_uses_the_dedicated_core_namespace(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, "sample.xlf", minimal_xliff22())
    detected = detect_and_validate_document(path, "sample.xlf", settings)
    assert detected.detected_format == "xliff22"
    assert detected.filter_id == "xliff22-core-v1"
    assert detected.filter_version == "1.0.0"
    assert detected.media_type == XLIFF_MEDIA_TYPE
    assert detected.canonical_extension == ".xlf"

    root = etree.fromstring(minimal_xliff22())
    assert root.tag == f"{{{XLIFF22_NS}}}xliff"
    assert root.get("version") == XLIFF22_VERSION
    warnings = [
        w for w in detected.package_warnings if w["code"] == "xliff22.dialect_detected"
    ]
    assert warnings
    message = warnings[0]["message"]
    assert XLIFF22_NS in message
    assert 'version="2.2"' in message
    # The publication status must be stated correctly and the module handling must be honest.
    assert "Committee Specification" in message
    assert "not an OASIS Standard" in message
    assert "interpreted per variant" in message
    assert "preserved" in message


def test_xliff22_prefix_variation_is_accepted(tmp_path: Path) -> None:
    """Only the URI matters: a prefixed 2.2 document is a 2.2 document."""
    parsed, _path, _ = _parse(tmp_path, prefixed_xliff22())
    assert parsed.stats["xliff22"]["files"] == 1
    assert len(parsed.nodes) == 1
    assert parsed.nodes[0].segments[0].initial_target


def test_a_2_0_document_still_uses_the_2_0_profile(tmp_path: Path) -> None:
    """No regression: the 2.0 namespace keeps the 2.0 filter and the 2.0 contracts."""
    settings = _settings(tmp_path)
    path = _write(tmp_path, "sample.xlf", basic_xliff2())
    detected = detect_and_validate_document(path, "sample.xlf", settings)
    assert detected.detected_format == "xliff2"
    parsed = parse_document_package(
        path, "sample.xlf", source_locale="en-US", target_locale="fa-AF", settings=settings
    )
    assert parsed.stats["xliff2"]["xliff_profile"] == "2.0"
    assert "xliff22" not in parsed.stats


def test_a_2_1_document_still_uses_the_2_1_profile(tmp_path: Path) -> None:
    """No regression: 2.1 keeps its own profile in the shared 2.0 namespace."""
    settings = _settings(tmp_path, "reg21.db")
    path = _write(tmp_path, "sample.xlf", basic_xliff21())
    detected = detect_and_validate_document(path, "sample.xlf", settings)
    assert detected.detected_format == "xliff21"
    parsed = parse_document_package(
        path, "sample.xlf", source_locale="en-US", target_locale="fa-AF", settings=settings
    )
    assert parsed.stats["xliff21"]["xliff_profile"] == "2.1"
    assert "xliff22" not in parsed.stats


# ── Zero-change / changed / deterministic export ────────────────────────────────────────


@pytest.mark.parametrize(
    ("payload_fn", "name"),
    [
        (minimal_xliff22, "minimal.xlf"),
        (basic_xliff22, "basic.xlf"),
        (bom_xliff22, "bom.xlf"),
        (full_core_xliff22, "full.xlf"),
        (pgs_plural_xliff22, "pgs.xlf"),
    ],
)
def test_xliff22_zero_change_export_is_byte_identical(
    tmp_path: Path, payload_fn, name: str
) -> None:
    payload = payload_fn()
    parsed, path, settings = _parse(tmp_path, payload, name=name)
    summary = _export(parsed, path, settings)
    assert summary.output_bytes == payload
    assert summary.validation_report["no_op_byte_identical"] is True
    assert summary.export_format == "xliff22"
    assert summary.validation_report["xliff_profile"] == "2.2"
    assert summary.validation_report["xliff_version"] == "2.2"
    if name == "bom.xlf":
        assert summary.output_bytes.startswith(b"\xef\xbb\xbf")


def test_xliff22_changed_export_rewrites_only_the_authorised_target(tmp_path: Path) -> None:
    payload = full_core_xliff22()
    parsed, path, settings = _parse(tmp_path, payload)
    summary = _export(
        parsed, path, settings, translated={1: "ترجمهٔ تغییرکردهٔ <g1>کد</g1> و <ph1/>"}
    )
    report = summary.validation_report
    assert report["no_op_byte_identical"] is False
    assert report["changed_export_byte_identical"] is False  # never claimed
    assert report["structure_inventory_equal"] is True
    assert report["reparse_ok"] is True
    assert report["source_texts_unchanged"] is True
    assert report["deterministic_repeat_export"] is True
    assert report["xliff_profile"] == "2.2"

    out = etree.fromstring(summary.output_bytes)
    # Root-level notes/metadata, the skeleton, originalData and the ignorable survive.
    assert out.find(f"{{{XLIFF22_NS}}}notes") is not None
    assert out.find(
        "{urn:oasis:names:tc:xliff:metadata:2.0}metadata"
    ) is not None
    assert out.find(f".//{{{XLIFF22_NS}}}skeleton") is not None
    assert out.find(f".//{{{XLIFF22_NS}}}originalData") is not None
    assert out.find(f".//{{{XLIFF22_NS}}}ignorable") is not None
    # The rewritten target is the only content change; the source is untouched.
    targets = _targets(summary.output_bytes)
    assert "ترجمهٔ تغییرکرده" in targets[0]
    sources = ["".join(el.itertext()) for el in out.iter(f"{{{XLIFF22_NS}}}source")]
    assert any("codes" in source for source in sources)
    assert any("Second" in source for source in sources)


def test_xliff22_changed_export_is_deterministic(tmp_path: Path) -> None:
    parsed, path, settings = _parse(tmp_path, pgs_plural_xliff22(), name="pgs.xlf")
    first = _export(parsed, path, settings, translated={1: "الف"})
    second = _export(parsed, path, settings, translated={1: "الف"})
    assert first.output_bytes == second.output_bytes
    assert hashlib.sha256(first.output_bytes).hexdigest() == hashlib.sha256(
        second.output_bytes
    ).hexdigest()


def test_xliff22_reimport_after_changed_export_keeps_identity(tmp_path: Path) -> None:
    parsed, path, settings = _parse(tmp_path, pgs_plural_xliff22(), name="pgs.xlf")
    summary = _export(parsed, path, settings, translated={2: "یک فایل حذف کردید"})

    reimport_path = _write(tmp_path, "reimport.xlf", summary.output_bytes)
    reimported = parse_document_package(
        reimport_path,
        "reimport.xlf",
        source_locale="en-US",
        target_locale="fa-AF",
        settings=_settings(tmp_path, "reimport.db"),
    )
    before = [(n.structural_path, [s.natural_key for s in n.segments]) for n in parsed.nodes]
    after = [
        (n.structural_path, [s.natural_key for s in n.segments]) for n in reimported.nodes
    ]
    assert before == after
    # pgs metadata survived the export unchanged.
    assert reimported.stats["xliff22"]["pgs_variants"] == 3
    assert reimported.stats["xliff22"]["pgs_switch_units"] == 1
    assert document_inventory(etree.fromstring(summary.output_bytes))["counts"]["units"] == 1


def test_xliff22_export_structure_diff_is_empty(tmp_path: Path) -> None:
    """The exported document differs from the skeleton only inside authored targets."""
    payload = basic_xliff22()
    parsed, path, settings = _parse(tmp_path, payload)
    summary = _export(parsed, path, settings, translated={1: "درود بر جهان"})
    # Only target *text* changed, so the inventoried structure is identical to the skeleton's:
    # the diff of the two structural signatures is empty (target text is deliberately
    # considered volatile; every other field, sources included, must match).
    before = document_inventory(etree.fromstring(payload))
    after = document_inventory(etree.fromstring(summary.output_bytes))
    assert diff_structures(before, after) == []
    assert summary.validation_report["structure_inventory_equal"] is True
    # Same file/unit/container counts, and the only volatile fields are target presence/inline
    # descriptors — every source hash and every preserved structure still matches.
    assert before["counts"] == after["counts"]
    assert before["root"]["version"] == after["root"]["version"] == "2.2"
    assert before["root"]["namespace"] == after["root"]["namespace"] == XLIFF22_NS


# ── Core structures ────────────────────────────────────────────────────────────────────


def test_xliff22_full_core_structures_are_preserved_and_counted(tmp_path: Path) -> None:
    parsed, _path, _ = _parse(tmp_path, full_core_xliff22())
    stats = parsed.stats["xliff22"]
    assert stats["root_notes"] == 1
    assert stats["root_metadata"] == 1
    assert stats["files"] == 1
    assert stats["skeleton_files"] == 1
    assert stats["original_data_units"] == 1
    assert stats["ignorables"] == 1
    assert stats["notes_units"] >= 1
    codes = [w["code"] for w in parsed.warnings]
    assert "xliff22.unsupported_module_preserved" in codes


def test_xliff22_metadata_module_keeps_its_2_0_namespace(tmp_path: Path) -> None:
    """2.2 defines no ``metadata:2.2``; the 2.0 metadata module is preserved, not interpreted."""
    parsed, _path, _ = _parse(tmp_path, metadata_20_module_xliff22())
    stats = parsed.stats["xliff22"]
    assert stats["unsupported_modules"] == ["metadata"]
    assert stats["vendor_namespaces"] == []
    assert any(w["code"] == "xliff22.unsupported_module_preserved" for w in parsed.warnings)


def test_xliff22_note_ref_forms_resolve_within_the_unit(tmp_path: Path) -> None:
    # Part 2 §2.3 relative forms inherit their omitted f/g/u selectors from the enclosing
    # file/group/unit, and the §2.1 side-aware inline selectors address source vs target.
    for payload, name in (
        (note_ref_xliff22(), "full_path.xlf"),
        (note_ref_bare_id_xliff22(), "relative.xlf"),
        (note_ref_relative_inherits_unit_xliff22(), "inherit_unit.xlf"),
        (note_ref_relative_inherits_file_xliff22(), "inherit_file.xlf"),
        (note_ref_absolute_full_path_xliff22(), "absolute_full.xlf"),
        (note_ref_nested_group_outer_selector_xliff22(), "nested_group.xlf"),
        (note_ref_source_inline_xliff22(), "source_inline.xlf"),
        (note_ref_to_target_inline_xliff22(), "target_inline.xlf"),
    ):
        parsed, path, settings = _parse(tmp_path, payload, name=name)
        assert parsed.stats["xliff22"]["note_refs"] == 1, name
        # A conformant reference must survive a no-op export untouched.
        summary = _export(parsed, path, settings)
        assert summary.output_bytes == payload, name


def test_xliff22_protected_content_is_never_overwritten(tmp_path: Path) -> None:
    parsed, path, settings = _parse(tmp_path, protected_content_xliff22())
    stats = parsed.stats["xliff22"]
    assert stats["protected_units"] == 1
    summary = _export(parsed, path, settings, translated={2: "قابل ترجمه شد"})
    out = etree.fromstring(summary.output_bytes)
    protected = out.find(f".//{{{XLIFF22_NS}}}unit[@id='u_keep']")
    assert protected is not None
    kept = "".join(protected.findall(f".//{{{XLIFF22_NS}}}target")[0].itertext())
    assert kept == "نام تجاری"


def test_xliff22_target_order_is_validated_but_never_applied(tmp_path: Path) -> None:
    payload = (
        '<?xml version="1.0" encoding="utf-8"?>'
        f'<xliff xmlns="{XLIFF22_NS}" version="2.2" srcLang="en" trgLang="fa-AF">'
        '<file id="f1"><unit id="u1">'
        '<segment id="s1" state="translated"><source>A</source>'
        '<target order="2">الف</target></segment>'
        '<segment id="s2" state="translated"><source>B</source>'
        '<target order="1">ب</target></segment>'
        "</unit></file></xliff>"
    ).encode()
    parsed, _path, _ = _parse(tmp_path, payload)
    stats = parsed.stats["xliff22"]
    assert stats["target_order_attributes"] == 2
    # Order is preserved in the file and never used to reorder the CAT segments.
    assert [s.source_text for n in parsed.nodes for s in n.segments] == ["A", "B"]


# ── Plural, Gender and Select module ───────────────────────────────────────────────────


def test_xliff22_pgs_variants_are_independent_segments_never_flattened(
    tmp_path: Path,
) -> None:
    parsed, _path, _ = _parse(tmp_path, pgs_plural_xliff22())
    stats = parsed.stats["xliff22"]
    assert stats["pgs_switch_units"] == 1
    assert stats["pgs_case_segments"] == 3
    assert stats["pgs_variants"] == 3
    segments = [s for n in parsed.nodes for s in n.segments]
    assert len(segments) == 3
    # Each variant keeps its own source; nothing was merged into a single string.
    assert segments[0].source_text == "You deleted no file."
    assert segments[1].source_text == "You deleted one file."
    assert "files." in segments[2].source_text
    assert any(w["code"] == "xliff22.pgs_variants_preserved" for w in parsed.warnings)
    message = next(
        w["message"] for w in parsed.warnings if w["code"] == "xliff22.pgs_variants_preserved"
    )
    # Honest about the limit: per-variant editing yes, variant-set remodelling no.
    assert "independent segments" in message
    assert "not remodelled" in message


@pytest.mark.parametrize(
    ("payload_fn", "variants", "switch"),
    [
        (pgs_plural_xliff22, 3, "plural:file_count"),
        (pgs_ordinal_xliff22, 4, "ordinal:place"),
        (pgs_gender_xliff22, 4, "gender:host_gender"),
        (pgs_combined_xliff22, 6, "gender:host_gender plural:guest_count"),
        (pgs_select_xliff22, 3, "select:browser"),
    ],
)
def test_xliff22_pgs_selector_kinds_are_accepted(
    tmp_path: Path, payload_fn, variants: int, switch: str
) -> None:
    parsed, path, settings = _parse(tmp_path, payload_fn(), name="pgs_kind.xlf")
    assert parsed.stats["xliff22"]["pgs_variants"] == variants
    # The switch attribute survives a changed export verbatim (it is never rewritten).
    summary = _export(parsed, path, settings, translated={1: "ترجمه"})
    out = etree.fromstring(summary.output_bytes)
    units = list(out.iter(f"{{{XLIFF22_NS}}}unit"))
    assert units[0].get(f"{{{PGS_NS}}}switch") == switch
    cases = [
        el.get(f"{{{PGS_NS}}}case") for el in out.iter(f"{{{XLIFF22_NS}}}segment")
    ]
    assert len(cases) == variants
    assert all(case is not None for case in cases)


def test_xliff22_pgs_unit_nested_in_a_group_is_scoped_correctly(tmp_path: Path) -> None:
    parsed, _path, _ = _parse(tmp_path, pgs_nested_in_group_xliff22())
    stats = parsed.stats["xliff22"]
    assert stats["groups"] == 1
    assert stats["pgs_variants"] == 2
    assert stats["root_notes"] == 1


# ── ITS / Change Tracking / vendor extensions ──────────────────────────────────────────


def test_xliff22_its_is_validated_and_preserved_but_not_interpreted(tmp_path: Path) -> None:
    parsed, path, settings = _parse(tmp_path, its_xliff22())
    stats = parsed.stats["xliff22"]
    assert stats["its_elements"] >= 1
    assert stats["its_attributes"] >= 1
    message = next(w["message"] for w in parsed.warnings if w["code"] == "xliff22.its_preserved")
    assert "NOT interpreted" in message

    summary = _export(
        parsed, path, settings, translated={1: "یک <g1>اصطلاح</g1> و <g2>توضیح</g2>"}
    )
    out = etree.fromstring(summary.output_bytes)
    assert out.find(f".//{{{ITSM_NS}}}locQualityIssues") is not None
    assert summary.validation_report["structure_inventory_equal"] is True


def test_xliff22_its_legacy_namespace_is_reported_not_rewritten(tmp_path: Path) -> None:
    parsed, _path, _ = _parse(tmp_path, its_legacy_namespace_xliff22())
    assert parsed.stats["xliff22"]["its_legacy_namespaces"] == 1
    message = next(
        w["message"] for w in parsed.warnings if w["code"] == "xliff22.its_legacy_namespace"
    )
    assert ITSM_LEGACY_NS in message
    assert "never rewritten" in message


def test_xliff22_change_tracking_is_preserved_as_removed_extension_data(
    tmp_path: Path,
) -> None:
    parsed, path, settings = _parse(tmp_path, change_tracking_xliff22())
    assert parsed.stats["xliff22"]["change_tracking_elements"] >= 1
    message = next(
        w["message"] for w in parsed.warnings if w["code"] == "xliff22.change_tracking_removed"
    )
    assert "REMOVED" in message
    assert "never validated or interpreted" in message

    summary = _export(parsed, path, settings)
    assert summary.output_bytes == change_tracking_xliff22()
    out = etree.fromstring(summary.output_bytes)
    assert out.find(f".//{{{CHANGE_TRACKING_NS}}}changeTrack") is not None


def test_xliff22_vendor_extensions_survive_a_changed_export(tmp_path: Path) -> None:
    parsed, path, settings = _parse(tmp_path, vendor_extension_xliff22())
    summary = _export(parsed, path, settings, translated={1: "سلام"})
    out = etree.fromstring(summary.output_bytes)
    custom = out.find(".//{https://example.test/vendor/xliff2/1.0}custom")
    assert custom is not None
    assert custom.get("{https://example.test/vendor/xliff2/1.0}flag") == "1"
    assert summary.validation_report["structure_inventory_equal"] is True


# ── Capability + platform integration ──────────────────────────────────────────────────


def test_xliff22_capability_matrix_is_truthful() -> None:
    from app.filters.xliff22 import CAPABILITY_22

    assert CAPABILITY_22["specification_status"] == "committee_specification"
    assert CAPABILITY_22["is_oasis_standard"] is False
    assert CAPABILITY_22["core_namespace"] == XLIFF22_NS
    modules = CAPABILITY_22["modules"]
    assert modules["plural_gender_select"] == "interpreted_per_variant_metadata_preserved"
    assert modules["plural_gender_select_variant_remodelling"] == "unsupported_not_offered"
    assert modules["its"] == "structurally_validated_preserved_not_interpreted"
    assert modules["change_tracking"] == (
        "removed_from_2_2_preserved_as_extension_not_interpreted"
    )
    for name in ("matches", "glossary", "fs", "resourcedata", "sizerestriction", "validation"):
        assert modules[name] == "preserved_not_interpreted"


def test_xliff22_visual_capability_is_structural_only() -> None:
    capability = get_backend_visual_format_capability("xliff22")
    assert capability is not None
    assert capability["supported"] is False
    assert capability["support_status"] == "unsupported"
    assert capability["fidelity_tier"] is None
    assert capability["pdf_export_filter"] is None
    assert "no page preview is fabricated" in capability["honest_explanation"]


def test_xliff22_limits_accept_a_document_within_the_unit_ceiling(tmp_path: Path) -> None:
    parsed, _path, _ = _parse(tmp_path, many_units_xliff22(5))
    assert parsed.stats["xliff22"]["units"] == 5


def test_xliff22_api_upload_translate_export_delivery_and_reimport(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "xliff22_api.db")
    app = create_app(settings)
    payload = pgs_plural_xliff22()

    with TestClient(app) as client:
        project = client.post(
            "/api/v1/projects",
            json={
                "name": "XLIFF 2.2 API",
                "source_locale": "en-US",
                "target_locale": "fa-AF",
            },
        )
        assert project.status_code in (200, 201), project.text
        project_id = project.json()["id"]

        upload = client.post(
            f"/api/v1/projects/{project_id}/documents",
            files={"file": ("plurals.xlf", payload, XLIFF_MEDIA_TYPE)},
        )
        assert upload.status_code == 201, upload.text
        doc = upload.json()
        assert doc["format"] == "xliff22"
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
        assert tuple(sfv_format) == ("xliff22", "xliff22-core-v1")

        segments = client.get(f"/api/v1/documents/{document_id}/segments").json()["items"]
        # Three Plural variants => three independently editable segments.
        assert len(segments) == 3
        first = segments[0]
        saved = client.put(
            f"/api/v1/segments/{first['id']}/target",
            json={
                "target_text": "شما هیچ فایلی را حذف نکردید.",
                "status": "confirmed",
                "based_on_revision_no": first["current_revision_no"],
                "idempotency_key": "xliff22-api-save-1",
                "origin": "human",
            },
        )
        assert saved.status_code == 200, saved.text

        export = client.post(
            f"/api/v1/documents/{document_id}/export",
            json={"require_all_confirmed": False, "notes": "XLIFF 2.2 deliverable"},
        )
        assert export.status_code == 200, export.text
        report = export.json()
        assert report["export_format"] == "xliff22"
        assert report["export_filename"].endswith(".xlf")
        assert report["validation"]["structure_inventory_equal"] is True
        assert report["validation"]["xliff_profile"] == "2.2"

        download = client.get(report["download_url"])
        assert download.status_code == 200
        out_root = etree.fromstring(download.content)
        assert out_root.get("version") == "2.2"
        assert out_root.tag == f"{{{XLIFF22_NS}}}xliff"
        assert "شما هیچ فایلی را حذف نکردید." in _targets(download.content)
        # The pgs selectors survive the whole API round-trip.
        assert out_root.find(f".//{{{XLIFF22_NS}}}unit").get(f"{{{PGS_NS}}}switch") == (
            "plural:file_count"
        )

        # The delivery row records the honest 2.2 format and the generic export job type.
        with Session(app.state.db_manager.engine) as db:
            deliveries = db.scalars(
                select(ExportDelivery).where(ExportDelivery.document_id == document_id)
            ).all()
            assert [d.export_format for d in deliveries] == ["xliff22"]
            jobs = db.scalars(
                select(ProcessingJob).where(ProcessingJob.output_artifact_id.is_not(None))
            ).all()
            assert any(job.job_type == "export_document" for job in jobs)

        # Re-importing the deliverable keeps identities and content stable.
        reupload = client.post(
            f"/api/v1/projects/{project_id}/documents",
            files={"file": ("plurals_v2.xlf", download.content, XLIFF_MEDIA_TYPE)},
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
        assert re_segments[0]["target_text"].startswith("شما هیچ فایلی")


def test_xliff22_health_advertises_the_format(tmp_path: Path) -> None:
    app = create_app(_settings(tmp_path, "health.db"))
    with TestClient(app) as client:
        health = client.get("/api/v1/health").json()
    assert "xliff22" in health["supported_formats_v1"]["documents"]
    assert any("xliff22" in entry for entry in health["supported_formats_v1"]["interchange"])
    assert "xliff21" in health["supported_formats_v1"]["documents"]


def test_xliff22_does_not_disturb_the_2_0_document_model(tmp_path: Path) -> None:
    """A 2.2 import never creates 2.0 statistics keys, and vice versa."""
    parsed22, _p1, _s1 = _parse(tmp_path, minimal_xliff22(), name="v22.xlf")
    assert "xliff2" not in parsed22.stats
    assert "xliff21" not in parsed22.stats
    parsed20, _p2, _s2 = _parse(
        tmp_path, xliff20_document(), name="v20.xlf", settings=_settings(tmp_path, "v20.db")
    )
    assert "xliff22" not in parsed20.stats
    assert parsed20.stats["xliff2"]["xliff_profile"] == "2.0"
