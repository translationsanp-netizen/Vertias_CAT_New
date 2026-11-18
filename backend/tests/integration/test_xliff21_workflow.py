"""End-to-end OASIS XLIFF 2.1 specialist workflow.

XLIFF 2.1 (OASIS Standard, 13 February 2018) shares the 2.0 core namespace and the 2.0 core
XML Schema, so this suite concentrates on what actually distinguishes 2.1:

* **version-based dispatch** — the same namespace must route ``version="2.1"`` to the 2.1
  profile, ``version="2.0"`` to the 2.0 profile and ``version="2.2"`` nowhere under this
  namespace (a 2.2 declaration or the 2.2 core namespace belongs to the separate
  :mod:`app.filters.xliff22` profile);
* the **ITS Module** (``its:2.0`` namespace + ``urn:…:itsm:2.1``) being structurally
  validated, counted and preserved — and explicitly **not interpreted**;
* the **Change Tracking** extension (demoted to informative in 2.1) being preserved only;
* the unchanged 2.x core workflow: identities, ``state``/``subState`` carry-over,
  ``translate="no"`` protection, zero-change byte identity, skeleton-preserving changed
  export, deterministic repeats, re-import identity, delivery/job persistence, capability
  declarations and limits.

Every fixture is synthetic (``tests/fixtures/xliff21_factory.py``, which reuses the 2.0
builders); no staging or production system is touched.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from app.config import Settings
from app.db.models import ExportDelivery, ProcessingJob
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode
from app.filters.detector import detect_and_validate_document
from app.filters.registry import parse_document_package, reconstruct_document_package
from app.filters.xliff2.signature import diff_structures, document_inventory
from app.main import create_app
from app.services.visual_preview_service import get_backend_visual_format_capability
from fastapi.testclient import TestClient
from lxml import etree
from sqlalchemy import select, text
from sqlalchemy.orm import Session
from tests.fixtures.xliff21_factory import (
    CHANGE_TRACKING_NS,
    ITS_NS,
    XLIFF2_NS,
    XLIFF21_VERSION,
    basic_xliff21,
    bom_xliff21,
    change_tracking_xliff21,
    its_and_change_tracking_xliff21,
    its_inline_attributes_only_xliff21,
    its_no_version_xliff21,
    its_rich_xliff21,
    metadata_20_module_xliff21,
    metadata_21_namespace_xliff21,
    minimal_xliff21,
    prefixed_xliff21,
    protected_content_xliff21,
    state_variants_xliff21,
    xml_lang_matching_xliff21,
)

XLIFF_MEDIA_TYPE = "application/xliff+xml"
XML_LANG = "{http://www.w3.org/XML/1998/namespace}lang"


def _settings(tmp_path: Path, name: str = "xliff21_wf.db") -> Settings:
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
        detected_format="xliff21",
        filename=path.name,
        target_locale="fa-AF",
        settings=settings,
    )


def _targets(payload: bytes) -> list[str]:
    root = etree.fromstring(payload)
    return ["".join(el.itertext()) for el in root.iter(f"{{{XLIFF2_NS}}}target")]


# ── Detection & version dispatch ────────────────────────────────────────────


def test_xliff21_detection_uses_declared_version_in_the_shared_namespace(
    tmp_path: Path,
) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, "sample.xlf", minimal_xliff21())
    detected = detect_and_validate_document(path, "sample.xlf", settings)
    assert detected.detected_format == "xliff21"
    assert detected.filter_id == "xliff21-core-v1"
    assert detected.filter_version == "1.0.0"
    assert detected.media_type == XLIFF_MEDIA_TYPE
    assert detected.canonical_extension == ".xlf"
    # The document really is in the *2.0* core namespace: the version decided the profile.
    root = etree.fromstring(minimal_xliff21())
    assert root.tag == f"{{{XLIFF2_NS}}}xliff"
    assert root.get("version") == XLIFF21_VERSION
    warnings = [w for w in detected.package_warnings if w["code"] == "xliff21.dialect_detected"]
    assert warnings
    message = warnings[0]["message"]
    assert XLIFF2_NS in message
    assert 'version="2.1"' in message
    # It must state the truth about ITS/Change Tracking rather than claim interpretation.
    assert "not interpreted" in message


def test_a_2_0_document_still_uses_the_2_0_profile(tmp_path: Path) -> None:
    """No regression: the same namespace with ``version="2.0"`` keeps the 2.0 filter."""
    from tests.fixtures.xliff2_factory import basic_xliff2

    settings = _settings(tmp_path)
    path = _write(tmp_path, "sample.xlf", basic_xliff2())
    detected = detect_and_validate_document(path, "sample.xlf", settings)
    assert detected.detected_format == "xliff2"
    assert detected.filter_id == "xliff2-core-v1"
    parsed = parse_document_package(
        path, "sample.xlf", source_locale="en-US", target_locale="fa-AF", settings=settings
    )
    assert parsed.stats["xliff2"]["xliff_profile"] == "2.0"
    # A 2.0 import is reported under exactly one key: the 2.1 statistics never appear.
    assert "xliff21" not in parsed.stats


def test_xliff21_prefix_variation_is_accepted(tmp_path: Path) -> None:
    parsed, _path, _ = _parse(tmp_path, prefixed_xliff21())
    assert parsed.stats["xliff21"]["files"] == 1
    assert len(parsed.nodes) == 1
    assert parsed.nodes[0].segments[0].initial_target


def test_xliff21_metadata_2_0_module_and_undefined_2_1_namespace_differ(
    tmp_path: Path,
) -> None:
    """A ``…:metadata:2.1`` namespace is *not* the metadata module (2.1 defines none)."""
    parsed_20, _p1, _s1 = _parse(tmp_path, metadata_20_module_xliff21(), name="m20.xlf")
    stats_20 = parsed_20.stats["xliff21"]
    assert stats_20["unsupported_modules"] == ["metadata"]
    assert stats_20["vendor_namespaces"] == []
    assert any(
        w["code"] == "xliff21.unsupported_module_preserved" for w in parsed_20.warnings
    )

    parsed_21, _p2, _s2 = _parse(tmp_path, metadata_21_namespace_xliff21(), name="m21.xlf")
    stats_21 = parsed_21.stats["xliff21"]
    assert stats_21["unsupported_modules"] == []
    assert stats_21["vendor_namespaces"] == ["urn:oasis:names:tc:xliff:metadata:2.1"]
    assert any(
        w["code"] == "xliff21.vendor_extension_preserved" for w in parsed_21.warnings
    )


# ── Core structure, state and protection ────────────────────────────────────


def test_xliff21_structure_and_identity(tmp_path: Path) -> None:
    parsed, _path, _ = _parse(tmp_path, its_and_change_tracking_xliff21())
    node = parsed.nodes[0]
    assert node.node_type == "xliff2_unit"
    assert node.locator_json["unit_key"] == "f1#u:u1"
    assert node.locator_json["group_path"] == []
    assert node.locator_json["source_language"] == "en-US"
    assert node.locator_json["target_language"] == "fa-AF"
    segment = node.segments[0]
    assert segment.ordinal_in_node == 0
    # ``natural_key`` is the engine's stable content hash; unit/segment identity is carried by
    # the locator + ordinal, which is what re-export and re-import key on.
    assert len(segment.natural_key) == 64
    assert segment.ordinal == 1
    assert segment.initial_target
    assert segment.initial_status == "translated"
    # The tag registry carries the inline code; the ITS annotation on the ``<mrk>`` becomes a
    # neutral generic tag and never a CAT-level construct of its own.
    assert segment.source_text.count("<g") == 1
    assert segment.source_text == "Inline <g1>annotated code</g1> with ITS."


def test_xliff21_state_and_substate_gating(tmp_path: Path) -> None:
    parsed, _path, _ = _parse(tmp_path, state_variants_xliff21())
    stats = parsed.stats["xliff21"]
    assert stats["segments"] == 5
    assert stats["targets_imported"] == 3  # translated, reviewed, final
    # Rejected: the "initial" segment's target (a non-initial state may not be claimed, and an
    # initial state may not carry an imported target) and the non-approved subState.
    assert stats["targets_rejected"] == 2
    statuses = [seg.initial_status for seg in parsed.nodes[0].segments]
    assert statuses == ["", "translated", "reviewed", "confirmed", ""]
    codes = {w["code"] for w in parsed.warnings}
    assert "xliff21.target_state_not_imported" in codes
    assert "xliff21.target_substate_not_approved" in codes


def test_xliff21_protected_content_is_preserved_and_not_translated(
    tmp_path: Path,
) -> None:
    parsed, path, settings = _parse(tmp_path, protected_content_xliff21())
    stats = parsed.stats["xliff21"]
    assert stats["protected_units"] == 1
    assert "xliff21.protected_units_preserved" in {w["code"] for w in parsed.warnings}
    protected = [n for n in parsed.nodes if not n.translatable]
    assert len(protected) == 1
    assert protected[0].locator_json["translate"] is False

    # A changed export must leave the protected unit and the protected span untouched.
    translated_unit = next(n for n in parsed.nodes if n.translatable)
    summary = reconstruct_document_package(
        path,
        _export_nodes(parsed, translated={translated_unit.segments[0].ordinal: "متن نو."}),
        detected_format="xliff21",
        filename=path.name,
        target_locale="fa-AF",
        settings=settings,
    )
    root = etree.fromstring(summary.output_bytes)
    protected_units = [
        u for u in root.iter(f"{{{XLIFF2_NS}}}unit") if u.get("translate") == "no"
    ]
    assert len(protected_units) == 1
    assert "".join(protected_units[0].itertext()) == "Protected unit content."
    assert 'translate="no"' in etree.tostring(root, encoding="unicode")


def test_xliff21_xml_lang_agreement_is_accepted(tmp_path: Path) -> None:
    parsed, _path, _ = _parse(tmp_path, xml_lang_matching_xliff21())
    assert parsed.stats["xliff21"]["targets_imported"] == 1


# ── ITS Module: validated, counted, preserved — not interpreted ─────────────


def test_xliff21_its_structures_are_counted_and_preserved(tmp_path: Path) -> None:
    parsed, path, settings = _parse(tmp_path, its_rich_xliff21())
    stats = parsed.stats["xliff21"]
    assert stats["its_loc_quality_issues"] == 1
    assert stats["its_loc_quality_issue_records"] == 2
    assert stats["its_provenance_records"] == 2
    assert stats["its_provenance_record_items"] == 3
    assert stats["its_standoff_refs"] == 2
    assert stats["its_namespaces"] == [ITS_NS]  # ITSM is declared but not used here
    assert stats["its_module_namespaces"] == ["its"]
    assert sorted(stats["xml_ids"]) == ["lqi1", "prov-file", "prov1"]
    assert stats["orphan_standoff_containers"] == 1  # prov-file is intentionally orphaned

    codes = {w["code"] for w in parsed.warnings}
    assert "xliff21.its_preserved_not_interpreted" in codes
    assert "xliff21.its_orphan_standoff_preserved" in codes

    # The capability profile must not overclaim data-category interpretation.
    capability = stats["capability_profile"]
    assert capability["its_module"] == "structurally_validated_preserved_not_interpreted"
    assert capability["change_tracking"] == (
        "informative_extension_preserved_not_interpreted"
    )
    assert capability["advanced_validation"].endswith("not_executed")

    # No ITS data category leaks into the CAT model.
    for node in parsed.nodes:
        for segment in node.segments:
            assert "locQualityIssue" not in segment.source_text
            assert "provenanceRecords" not in (segment.initial_target or "")

    summary = _export(parsed, path, settings)
    assert summary.output_bytes == path.read_bytes()
    assert summary.validation_report["no_op_byte_identical"] is True


def test_xliff21_its_without_version_is_accepted(tmp_path: Path) -> None:
    """``its:version`` is OPTIONAL (§5.9.12); its absence must not be a refusal."""
    parsed, _path, _ = _parse(tmp_path, its_no_version_xliff21())
    assert parsed.stats["xliff21"]["its_loc_quality_issues"] == 1
    assert parsed.stats["xliff21"]["its_loc_quality_issue_records"] == 1
    # The target annotates inline content the source does not have, so the shared
    # target-structure rule refuses to import it — an ITS fact, not a version fact.
    assert "xliff21.target_rejected_structural" in {w["code"] for w in parsed.warnings}


def test_xliff21_its_attributes_survive_a_changed_export(tmp_path: Path) -> None:
    parsed, path, settings = _parse(tmp_path, its_inline_attributes_only_xliff21())
    stats = parsed.stats["xliff21"]
    assert stats["its_loc_quality_issues"] == 0
    assert stats["its_inline_attributes"] >= 2

    segment = parsed.nodes[0].segments[0]
    summary = reconstruct_document_package(
        path,
        _export_nodes(parsed, translated={segment.ordinal: "اقتصاد در ۲۰۱۶ رشد کرد."}),
        detected_format="xliff21",
        filename=path.name,
        target_locale="fa-AF",
        settings=settings,
    )
    root = etree.fromstring(summary.output_bytes)
    its_attributes = [
        attr
        for el in root.iter()
        if isinstance(el.tag, str)
        for attr in el.attrib
        if attr.startswith(f"{{{ITS_NS}}}")
    ]
    assert its_attributes  # ITS annotations on the source are preserved verbatim
    assert root.get(f"{{{ITS_NS}}}version") == "2.0"
    assert _targets(summary.output_bytes)[-1] == "اقتصاد در ۲۰۱۶ رشد کرد."


def test_xliff21_change_tracking_is_preserved_but_not_interpreted(
    tmp_path: Path,
) -> None:
    parsed, path, settings = _parse(tmp_path, change_tracking_xliff21())
    stats = parsed.stats["xliff21"]
    assert stats["change_tracking_elements"] == 6
    assert "xliff21.change_tracking_preserved" in {w["code"] for w in parsed.warnings}
    # Revision semantics never become CAT state: the segment state is what it declares.
    assert parsed.nodes[0].segments[0].initial_status == "reviewed"

    summary = _export(parsed, path, settings)
    assert summary.output_bytes == path.read_bytes()
    root = etree.fromstring(summary.output_bytes)
    revisions = root.findall(f".//{{{CHANGE_TRACKING_NS}}}revision")
    assert len(revisions) == 2
    assert [r.get("author") for r in revisions] == [
        "Synthetic Translator",
        "Synthetic Reviewer",
    ]


# ── Export: byte identity, changed rewrite, determinism, re-import ──────────


@pytest.mark.parametrize(
    ("payload_fn", "name"),
    [
        (basic_xliff21, "basic.xlf"),
        (bom_xliff21, "bom.xlf"),
        (its_rich_xliff21, "its.xlf"),
        (its_and_change_tracking_xliff21, "both.xlf"),
        (minimal_xliff21, "minimal.xlf"),
    ],
)
def test_xliff21_zero_change_export_is_byte_identical(
    tmp_path: Path, payload_fn, name: str
) -> None:
    payload = payload_fn()
    parsed, path, settings = _parse(tmp_path, payload, name=name)
    summary = _export(parsed, path, settings)
    assert summary.output_bytes == payload
    assert summary.validation_report["no_op_byte_identical"] is True
    assert summary.export_format == "xliff21"
    assert summary.validation_report["xliff_profile"] == "2.1"
    assert summary.validation_report["xliff_version"] == "2.1"
    if name == "bom.xlf":
        assert summary.output_bytes.startswith(b"\xef\xbb\xbf")


def test_xliff21_changed_export_rewrites_only_targets(tmp_path: Path) -> None:
    payload = its_and_change_tracking_xliff21()
    parsed, path, settings = _parse(tmp_path, payload)
    segment = parsed.nodes[0].segments[0]
    summary = reconstruct_document_package(
        path,
        _export_nodes(parsed, translated={segment.ordinal: "ترجمهٔ نهایی <pc id=\"1\">کد</pc>."}),
        detected_format="xliff21",
        filename=path.name,
        target_locale="fa-AF",
        settings=settings,
    )
    report = summary.validation_report
    assert report["no_op_byte_identical"] is False
    assert report["changed_export_byte_identical"] is False  # never claimed
    assert report["structure_inventory_equal"] is True
    assert report["reparse_ok"] is True
    assert report["source_texts_unchanged"] is True
    assert report["deterministic_repeat_export"] is True
    assert report["xliff_profile"] == "2.1"

    root = etree.fromstring(summary.output_bytes)
    assert root.get("version") == "2.1"  # never normalised to 2.0
    # ITS + Change Tracking structures survive a rewrite of the target.
    assert root.find(f".//{{{ITS_NS}}}locQualityIssues") is not None
    assert root.find(f".//{{{CHANGE_TRACKING_NS}}}changeTrack") is not None
    # Exactly one target changed; the other segments keep their imported targets.
    assert "ترجمهٔ نهایی" in _targets(summary.output_bytes)[0]
    assert len(_targets(summary.output_bytes)) == 1


def test_xliff21_repeated_export_is_deterministic(tmp_path: Path) -> None:
    parsed, path, settings = _parse(tmp_path, its_rich_xliff21())
    segment = parsed.nodes[0].segments[0]
    translated = {segment.ordinal: "ترجمهٔ یکم."}
    first = _export(parsed, path, settings, translated=translated)
    second = _export(parsed, path, settings, translated=translated)
    assert first.output_bytes == second.output_bytes
    assert hashlib.sha256(first.output_bytes).hexdigest() == hashlib.sha256(
        second.output_bytes
    ).hexdigest()


def test_xliff21_reimport_after_changed_export_keeps_identity(tmp_path: Path) -> None:
    parsed, path, settings = _parse(tmp_path, its_rich_xliff21())
    original_keys = [seg.natural_key for n in parsed.nodes for seg in n.segments]
    segment = parsed.nodes[0].segments[0]
    summary = reconstruct_document_package(
        path,
        _export_nodes(parsed, translated={segment.ordinal: "ترجمهٔ <g1>بازآمده</g1>."}),
        detected_format="xliff21",
        filename=path.name,
        target_locale="fa-AF",
        settings=settings,
    )

    out_path = _write(tmp_path, "roundtrip.xlf", summary.output_bytes)
    reparsed = parse_document_package(
        out_path,
        "roundtrip.xlf",
        source_locale="en-US",
        target_locale="fa-AF",
        settings=settings,
    )
    assert [seg.natural_key for n in reparsed.nodes for seg in n.segments] == original_keys
    assert reparsed.stats["xliff21"]["its_loc_quality_issues"] == 1
    assert reparsed.nodes[0].segments[0].initial_target == "ترجمهٔ <g1>بازآمده</g1>."
    assert reparsed.nodes[0].segments[0].initial_status == "translated"


def test_xliff21_export_refuses_to_create_a_target_without_trg_lang(
    tmp_path: Path,
) -> None:
    """§4.2.2.1: writing a ``<target>`` into a target-less document would be non-conformant."""
    parsed, path, settings = _parse(tmp_path, minimal_xliff21())
    segment = parsed.nodes[0].segments[0]
    with pytest.raises(CatDomainError) as exc:
        reconstruct_document_package(
            path,
            _export_nodes(parsed, translated={segment.ordinal: "ترجمهٔ بی‌زبان."}),
            detected_format="xliff21",
            filename=path.name,
            target_locale="fa-AF",
            settings=settings,
        )
    assert exc.value.code == DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED
    assert exc.value.diagnostics.get("missing_attribute") == "trgLang"
    assert "XLIFF 2.1" in str(exc.value.message)


# ── Structural inventory (fidelity proof) ───────────────────────────────────


def test_xliff21_inventory_tracks_its_and_change_tracking_hashes(tmp_path: Path) -> None:
    payload = its_and_change_tracking_xliff21()
    parsed, _path, _ = _parse(tmp_path, payload)
    assert parsed.stats["xliff21"]["its_loc_quality_issues"] == 1

    root = etree.fromstring(payload)
    inventory = document_inventory(root)
    assert inventory["root"]["version"] == "2.1"
    unit_foreign = inventory["files"][0]["units"][0]["foreign"]
    assert any(entry.startswith(f"{ITS_NS}|locQualityIssues|") for entry in unit_foreign)
    assert any(
        entry.startswith(f"{CHANGE_TRACKING_NS}|changeTrack|") for entry in unit_foreign
    )

    # Tampering with the preserved ITS standoff content is detected, not silently accepted.
    mutated_root = etree.fromstring(payload)
    issue = mutated_root.find(f".//{{{ITS_NS}}}locQualityIssue")
    issue.set("locQualityIssueComment", "tampered")
    differences = diff_structures(inventory, document_inventory(mutated_root))
    assert differences
    assert any("foreign" in item for item in differences)


# ── Limits ──────────────────────────────────────────────────────────────────


def test_xliff21_its_item_limit_is_enforced(tmp_path: Path) -> None:
    from tests.fixtures.xliff21_factory import many_its_containers_xliff21

    settings = _settings(tmp_path, "xliff21_limits.db").model_copy(
        update={"max_xliff21_its_items": 2}
    )
    path = _write(tmp_path, "many.xlf", many_its_containers_xliff21(3))
    with pytest.raises(CatDomainError) as exc:
        parse_document_package(
            path,
            "many.xlf",
            source_locale="en-US",
            target_locale="fa-AF",
            settings=settings,
        )
    assert exc.value.code == DiagnosticErrorCode.XLIFF21_LIMIT_EXCEEDED
    assert exc.value.diagnostics["max_xliff21_its_items"] == 2


# ── Capability declarations ─────────────────────────────────────────────────


def test_xliff21_health_and_capability_declarations(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "xliff21_health.db")
    app = create_app(settings)
    with TestClient(app) as client:
        health = client.get("/api/v1/health").json()
    documents = health["supported_formats_v1"]["documents"]
    assert "xliff21" in documents
    interchange = health["supported_formats_v1"]["interchange"]
    assert any(item.startswith("xliff21 (OASIS XLIFF 2.1") for item in interchange)

    capability = get_backend_visual_format_capability("xliff21")
    assert capability["support_status"] == "unsupported"
    assert capability["supported"] is False
    assert capability["adapter_id"] is None
    assert capability["fidelity_tier"] is None
    assert capability["canonical_extension"] == ".xlf"
    assert "XLIFF 2.1" in capability["honest_explanation"]


# ── API / delivery / migration-backed format ────────────────────────────────


def test_xliff21_api_upload_translate_export_delivery(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "xliff21_api.db")
    app = create_app(settings)
    payload = its_and_change_tracking_xliff21()

    with TestClient(app) as client:
        project = client.post(
            "/api/v1/projects",
            json={
                "name": "XLIFF 2.1 API",
                "source_locale": "en-US",
                "target_locale": "fa-AF",
            },
        )
        assert project.status_code in (200, 201), project.text
        project_id = project.json()["id"]

        upload = client.post(
            f"/api/v1/projects/{project_id}/documents",
            files={"file": ("dossier.xlf", payload, XLIFF_MEDIA_TYPE)},
        )
        assert upload.status_code == 201, upload.text
        doc = upload.json()
        assert doc["format"] == "xliff21"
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
        assert tuple(sfv_format) == ("xliff21", "xliff21-core-v1")

        segments = client.get(f"/api/v1/documents/{document_id}/segments").json()["items"]
        assert len(segments) == 1
        first = segments[0]
        saved = client.put(
            f"/api/v1/segments/{first['id']}/target",
            json={
                "target_text": "ترجمهٔ نهایی <g1>کد حاشیه‌نویسی‌شده</g1>.",
                "status": "confirmed",
                "based_on_revision_no": first["current_revision_no"],
                "idempotency_key": "xliff21-api-save-1",
                "origin": "human",
            },
        )
        assert saved.status_code == 200, saved.text

        export = client.post(
            f"/api/v1/documents/{document_id}/export",
            json={"require_all_confirmed": False, "notes": "XLIFF 2.1 deliverable"},
        )
        assert export.status_code == 200, export.text
        report = export.json()
        assert report["export_format"] == "xliff21"
        assert report["export_filename"].endswith(".xlf")
        assert report["validation"]["structure_inventory_equal"] is True
        assert report["validation"]["xliff_profile"] == "2.1"

        download = client.get(report["download_url"])
        assert download.status_code == 200
        out_root = etree.fromstring(download.content)
        assert out_root.get("version") == "2.1"
        assert "ترجمهٔ نهایی" in "".join(
            el for el in _targets(download.content)
        )
        assert out_root.find(f".//{{{ITS_NS}}}locQualityIssues") is not None

        # The delivery row records the honest 2.1 format and the generic export job type.
        with Session(app.state.db_manager.engine) as db:
            deliveries = db.scalars(
                select(ExportDelivery).where(ExportDelivery.document_id == document_id)
            ).all()
            assert [d.export_format for d in deliveries] == ["xliff21"]
            jobs = db.scalars(
                select(ProcessingJob).where(ProcessingJob.output_artifact_id.is_not(None))
            ).all()
            assert any(job.job_type == "export_document" for job in jobs)

        # Re-importing the deliverable keeps identities and content stable.
        reupload = client.post(
            f"/api/v1/projects/{project_id}/documents",
            files={"file": ("dossier_v2.xlf", download.content, XLIFF_MEDIA_TYPE)},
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
        assert re_segments[0]["target_text"].startswith("ترجمهٔ نهایی")
