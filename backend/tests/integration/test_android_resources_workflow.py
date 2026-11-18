"""End-to-end Android localization resource workflow (import → translate → export).

Covers: structural detection (never extension-only), Android resource identity
(``type`` + ``name`` + ``product`` + plural ``quantity``), plural variants as *distinct*
CAT segments, ``translatable="false"``/reference protection, ``formatted="false"`` literal
percent text, ``<xliff:g>`` payloads, inline styling markup, printf placeholder reordering,
byte-identical no-op export, byte-surgical translated export (only authorized values change),
CDATA handling, re-import identity, delivery/job persistence, capability reporting, RTL and
the guarantee that a plain XML document is never reclassified as Android.

All fixtures are synthetic (``tests/fixtures/android_resources_factory.py``).
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import DocumentModel, ExportDelivery, ProcessingJob
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode
from app.filters.registry import parse_document_package
from app.main import create_app
from app.services.visual_preview_service import get_backend_visual_format_capability
from tests.fixtures.android_resources_factory import (
    android_like_xml_without_evidence,
    android_values_bom,
    android_values_cdata,
    android_values_conflicting_item_translatable,
    android_values_container_translatable_false,
    android_values_crlf,
    android_values_float_placeholders,
    android_values_full,
    android_values_product_variants,
    android_values_rtl,
    generic_xml_resources_child,
    generic_xml_resources_root_items,
    rdf_resources_document,
)

ANDROID_MEDIA_TYPE = "application/xml"


def _settings(tmp_path: Path, name: str, **overrides) -> Settings:
    return Settings(
        database_url=f"sqlite:///{(tmp_path / name).as_posix()}",
        storage_root=tmp_path / f"store_{name}",
        environment="test",
        render_worker_enabled=False,
        **overrides,
    )


def _create_project(client: TestClient, name: str, target_locale: str = "fa-AF") -> str:
    res = client.post(
        "/api/v1/projects",
        json={"name": name, "source_locale": "en-US", "target_locale": target_locale},
    )
    assert res.status_code in (200, 201), res.text
    return res.json()["id"]


def _upload(
    client: TestClient, project_id: str, payload: bytes, name: str = "strings.xml"
) -> dict:
    res = client.post(
        f"/api/v1/projects/{project_id}/documents",
        files={"file": (name, payload, ANDROID_MEDIA_TYPE)},
    )
    assert res.status_code == 201, res.text
    return res.json()


def _segments(client: TestClient, document_id: str) -> list[dict]:
    res = client.get(f"/api/v1/documents/{document_id}/segments")
    assert res.status_code == 200, res.text
    return res.json()["items"]


def _save(client: TestClient, segment: dict, target: str, key: str) -> dict:
    res = client.put(
        f"/api/v1/segments/{segment['id']}/target",
        json={
            "target_text": target,
            "status": "translated",
            "based_on_revision_no": segment["current_revision_no"],
            "idempotency_key": key,
            "origin": "human",
        },
    )
    assert res.status_code == 200, res.text
    return res.json()


def _export(client: TestClient, document_id: str) -> dict:
    res = client.post(
        f"/api/v1/documents/{document_id}/export", json={"require_all_confirmed": False}
    )
    assert res.status_code == 200, res.text
    return res.json()


def _download(client: TestClient, artifact_id: str) -> bytes:
    res = client.get(f"/api/v1/artifacts/{artifact_id}/download")
    assert res.status_code == 200, res.text
    return res.content


def _stats(app, document_id: str) -> dict:
    with Session(app.state.db_manager.engine) as db:
        row = db.scalar(select(DocumentModel).where(DocumentModel.id == document_id))
        return dict(row.stats_json or {})


def _warnings(app, document_id: str) -> set[str]:
    with Session(app.state.db_manager.engine) as db:
        row = db.scalar(select(DocumentModel).where(DocumentModel.id == document_id))
        return {w["code"] for w in (row.warnings_json or [])}


def _tags(segment: dict) -> list[dict]:
    return list(segment.get("inline_tags") or [])


def _seg(segments: list[dict], structural_key: str) -> dict:
    """Find the single segment whose breadcrumb carries this Android identity."""
    matches = [
        seg for seg in segments if structural_key in str(seg.get("breadcrumb", ""))
    ]
    assert len(matches) == 1, (
        f"expected one segment for {structural_key}, got {len(matches)}"
    )
    return matches[0]


def test_android_ingest_inventory_identity_and_plural_segments(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "android_ingest.db")
    app = create_app(settings)

    with TestClient(app) as client:
        project_id = _create_project(client, "Android Ingest")
        doc = _upload(client, project_id, android_values_full())
        assert doc["format"] == "android_resources"

        stats = _stats(app, doc["id"])["android_resources"]
        assert stats["profile"] == "android_resources"
        assert stats["filter_id"] == "android-resources-v1"
        assert stats["string_resources"] == 14
        assert stats["string_arrays"] == 1
        assert stats["plurals_resources"] == 1
        assert stats["plural_items"] == 6
        assert stats["array_items"] == 3
        assert stats["translatable_items"] == 20
        assert stats["protected_items"] == 2
        assert stats["unknown_resource_elements"] == 4
        assert stats["empty_values"] == 1
        assert stats["printf_placeholders"] == 9
        assert stats["xliff_g_placeholders"] == 1
        assert stats["formatted_false_items"] == 1
        assert stats["product_variants"] == 1
        assert stats["nodes_with_developer_comment"] == 1

        warnings = _warnings(app, doc["id"])
        assert "android.unknown_resource_types_preserved" in warnings
        assert "android.non_translatable_preserved" in warnings
        assert "android.empty_values_skipped" in warnings
        assert "android.formatted_false_values" in warnings

        segments = _segments(client, doc["id"])
        assert len(segments) == 20
        keys = {seg["natural_key"] for seg in segments}
        assert len(keys) == 20  # every resource unit is a distinct segment identity

        # Every plural quantity is an independent CAT segment (never merged).
        plural_texts = sorted(
            seg["source_plain"]
            for seg in segments
            if "android:plurals#songs" in str(seg["breadcrumb"])
        )
        assert plural_texts == sorted(
            [
                "No songs",
                "%d song found",
                "%d songs found (dual)",
                "%d songs found (few)",
                "%d songs found (many)",
                "%d songs found",
            ]
        )

        # <xliff:g> payload is exposed as an atomic placeholder, never as prose.
        greeting = _seg(segments, "android:string#greeting")
        tag_texts = [tag["protected_text"] for tag in _tags(greeting)]
        assert "%1$s" in tag_texts
        assert "%2$d" in tag_texts
        assert "xliff:g" in " ".join(tag["display_label"] for tag in _tags(greeting))

        # translatable="false" values never become translatable segments.
        assert all("api_key" not in str(seg["breadcrumb"]) for seg in segments)
        assert all("terms_url" not in str(seg["breadcrumb"]) for seg in segments)

        # formatted="false" text keeps its literal percent, with no placeholder token.
        discount = _seg(segments, "android:string#discount")
        assert _tags(discount) == []


def test_android_noop_export_is_byte_identical(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "android_noop.db")
    app = create_app(settings)

    for name, payload in (
        ("strings.xml", android_values_full()),
        ("crlf.xml", android_values_crlf()),
        ("bom.xml", android_values_bom()),
        ("cdata.xml", android_values_cdata()),
        ("products.xml", android_values_product_variants()),
    ):
        with TestClient(app) as client:
            project_id = _create_project(client, f"Android Noop {name}")
            doc = _upload(client, project_id, payload, name)
            report = _export(client, doc["id"])
            assert report["export_format"] == "android_resources"
            assert report["validation"]["byte_identical_noop"] is True
            assert (
                report["source_sha256_verified"] == hashlib.sha256(payload).hexdigest()
            )
            assert _download(client, report["export_artifact_id"]) == payload


def test_android_translated_export_is_byte_surgical(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "android_export.db")
    app = create_app(settings)
    payload = android_values_full()

    with TestClient(app) as client:
        project_id = _create_project(client, "Android Export")
        doc = _upload(client, project_id, payload)
        segments = _segments(client, doc["id"])

        greeting = _seg(segments, "android:string#greeting")
        greeting_tags = _tags(greeting)
        first_ph = next(
            t["tag_code"] for t in greeting_tags if t["protected_text"] == "%1$s"
        )
        second_ph = next(
            t["tag_code"] for t in greeting_tags if t["protected_text"] == "%2$d"
        )
        # Positional placeholders may be REORDERED (required by RTL/word-order changes).
        _save(
            client,
            greeting,
            f"سلام <{first_ph}/>! <{second_ph}/> پیام تازه دارید.",
            "android-save-greeting",
        )

        styled = _seg(segments, "android:string#styled")
        bold = next(t for t in _tags(styled) if t["display_label"] == "b")
        italic = next(t for t in _tags(styled) if t["display_label"] == "i")
        _save(
            client,
            styled,
            f"همه‌چیز را <{bold['tag_code']}>بخوانید</{bold['tag_code']}> و "
            f"<{italic['tag_code']}>ببینید</{italic['tag_code']}>",
            "android-save-styled",
        )

        planet = _seg(segments, "android:string-array#planets|item=1")
        assert planet["source_plain"] == "Venus & Earth"
        _save(client, planet, "زهره و زمین", "android-save-planet")

        few = _seg(segments, "android:plurals#songs|quantity=few")
        assert few["source_plain"] == "%d songs found (few)"
        few_ph = _tags(few)[0]["tag_code"]
        _save(client, few, f"<{few_ph}/> آهنگ (چند)", "android-save-few")

        many = _seg(segments, "android:plurals#songs|quantity=many")
        assert many["source_plain"] == "%d songs found (many)"
        many_ph = _tags(many)[0]["tag_code"]
        _save(client, many, f"<{many_ph}/> آهنگ (ډېر)", "android-save-many")

        report = _export(client, doc["id"])
        validation = report["validation"]
        assert validation["valid"] is True
        assert validation["byte_identical_noop"] is False
        assert validation["splice_only_modified_values"] is True
        assert validation["untouched_bytes_verified"] is True
        assert validation["resource_inventory_verified"] is True
        assert validation["attributes_and_structure_verified"] is True
        assert validation["comments_and_unknown_elements_preserved"] is True
        assert validation["placeholders_verified"] is True
        assert validation["deterministic_output"] is True
        assert validation["reconstructed_resources"] == 5

        out = _download(client, report["export_artifact_id"])
        out_text = out.decode("utf-8")
        source_text = payload.decode("utf-8")

        # Authorized values were rewritten exactly, preserving markup/placeholders.
        assert (
            '<string name="greeting">سلام <xliff:g id="user" example="Amina">%1$s</xliff:g>! '
            "%2$d پیام تازه دارید.</string>" in out_text
        )
        assert (
            '<string name="styled">همه‌چیز را <b>بخوانید</b> و <i>ببینید</i></string>'
            in out_text
        )
        assert "<item>زهره و زمین</item>" in out_text
        assert '<item quantity="few">%d آهنگ (چند)</item>' in out_text
        assert '<item quantity="many">%d آهنگ (ډېر)</item>' in out_text

        # Untouched resources, unknown types, comments and attributes are byte-identical.
        assert (
            '<string name="api_key" translatable="false">sk-live-SYNTHETIC-NOT-A-REAL-KEY</string>'
            in out_text
        )
        assert (
            '<string name="discount" formatted="false">Save 50% today</string>'
            in out_text
        )
        assert (
            '<string name="brand" product="tablet">Vertias Tablet</string>' in out_text
        )
        assert '<dimen name="margin">16dp</dimen>' in out_text
        assert '<style name="AppTheme" parent="android:Theme.Material">' in out_text
        assert '<item type="string" name="legacy_key">Legacy value</item>' in out_text
        assert "<!-- Shown on the dashboard header -->" in out_text
        assert "<!-- Trailing comment must survive export -->" in out_text
        assert '<item quantity="two">%d songs found (dual)</item>' in out_text
        assert '<string name="entities">Fish &amp; chips &lt;3</string>' in out_text

        # Nothing outside the five authorized values changed.
        for before, after in (
            (source_text[:220], out_text[:220]),
            (source_text[-160:], out_text[-160:]),
        ):
            assert before == after
        assert len(out_text.splitlines()) == len(source_text.splitlines())

        # Delivery + job taxonomy: the generic export_document job, a truthful format label.
        with Session(app.state.db_manager.engine) as db:
            delivery = db.scalar(
                select(ExportDelivery).where(ExportDelivery.document_id == doc["id"])
            )
            assert (
                delivery is not None and delivery.export_format == "android_resources"
            )
            job = db.scalar(
                select(ProcessingJob).where(
                    ProcessingJob.job_type == "export_document",
                    ProcessingJob.state == "succeeded",
                )
            )
            assert job is not None

        # Re-importing the export yields the same identities and carries the new values.
        reparsed_path = tmp_path / "reimport_strings.xml"
        reparsed_path.write_bytes(out)
        reparsed = parse_document_package(
            reparsed_path,
            "strings.xml",
            source_locale="fa-AF",
            target_locale="en-US",
            settings=settings,
        )
        assert [nd.structural_path for nd in reparsed.nodes] == [
            nd.structural_path
            for nd in parse_document_package(
                _write(tmp_path, "source_strings.xml", payload),
                "strings.xml",
                source_locale="en-US",
                target_locale="fa-AF",
                settings=settings,
            ).nodes
        ]
        plains = {seg.source_plain for nd in reparsed.nodes for seg in nd.segments}
        assert "سلام %1$s! %2$d پیام تازه دارید." in plains
        assert "زهره و زمین" in plains
        assert "%d آهنگ (چند)" in plains


def _write(tmp_path: Path, name: str, payload: bytes) -> Path:
    path = tmp_path / name
    path.write_bytes(payload)
    return path


def test_android_rtl_workflow_plural_variants_and_markup(tmp_path: Path) -> None:
    settings = _settings(
        tmp_path,
        "android_rtl.db",
    )
    app = create_app(settings)

    with TestClient(app) as client:
        project_id = _create_project(client, "Android RTL", target_locale="ps-AF")
        doc = _upload(client, project_id, android_values_rtl())
        segments = _segments(client, doc["id"])
        assert len(segments) == 5

        welcome = _seg(segments, "android:string#welcome_back")
        welcome_tags = _tags(welcome)
        xliff_tag = next(t for t in welcome_tags if t["protected_text"] == "%1$s")
        _save(
            client,
            welcome,
            f"<{xliff_tag['tag_code']}/> ښه راغلاست، بیا هم راشه.",
            "android-rtl-1",
        )

        paint = _seg(segments, "android:string#tap_here")
        bold = next(t for t in _tags(paint) if t["display_label"] == "b")
        _save(
            client,
            paint,
            f"دلته <{bold['tag_code']}>ټک وکړئ</{bold['tag_code']}>",
            "android-rtl-2",
        )

        one = _seg(segments, "android:plurals#files|quantity=one")
        assert one["source_plain"] == "%d فایل"
        one_ph = _tags(one)[0]["tag_code"]
        _save(client, one, f"<{one_ph}/> دوتنه", "android-rtl-3")

        report = _export(client, doc["id"])
        assert report["validation"]["placeholders_verified"] is True
        out = _download(client, report["export_artifact_id"]).decode("utf-8")
        assert "دلته <b>ټک وکړئ</b>" in out
        assert '<item quantity="one">%d دوتنه</item>' in out
        assert (
            '<string name="invoice_total">ټولټال %1$s د %2$d توکو لپاره</string>' in out
        )

        # Tier-1 structural preview reports RTL targets honestly (no page rendering claim).
        preview = client.get(f"/api/v1/documents/{doc['id']}/preview")
        assert preview.status_code == 200, preview.text
        body = preview.json()
        assert body["target_rtl"] is True
        assert body["fidelity_tier"] == 1
        assert "Android Resource" in body["fidelity_label"]
        capability = body["visual_preview_capability"]
        assert capability["supported"] is False
        assert capability["fidelity_tier"] is None
        assert capability["adapter_id"] is None


def test_android_capability_reporting_and_health_metadata(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "android_caps.db")
    app = create_app(settings)

    capability = get_backend_visual_format_capability("android_resources")
    assert capability["supported"] is False
    assert capability["support_status"] == "unsupported"
    assert capability["fidelity_tier"] is None
    assert capability["adapter_id"] is None
    assert capability["pdf_export_filter"] is None
    assert capability["canonical_extension"] == ".xml"
    assert "Tier-1" in capability["fidelity_label"]
    assert "no page geometry" in capability["honest_explanation"]
    assert any("hardened XML" in note for note in capability["security_notes"])

    with TestClient(app) as client:
        health = client.get("/api/v1/health").json()
        assert "android_resources" in health["supported_formats_v1"]["documents"]


def test_android_cdata_values_stay_cdata_when_rewritten(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "android_cdata.db")
    app = create_app(settings)

    with TestClient(app) as client:
        project_id = _create_project(client, "Android CDATA")
        doc = _upload(client, project_id, android_values_cdata(), "cdata.xml")
        segments = _segments(client, doc["id"])
        cdata = _seg(segments, "android:string#cdata_value")
        assert cdata["source_plain"] == "Fish & chips <today>"
        _save(client, cdata, "ماهی و چپس <نن>", "android-cdata-1")
        mixed = _seg(segments, "android:string#mixed_cdata")
        assert mixed["source_plain"] == "Start <raw> end"
        _save(client, mixed, "پیل <raw> پای", "android-cdata-2")

        report = _export(client, doc["id"])
        assert report["validation"]["valid"] is True
        out = _download(client, report["export_artifact_id"]).decode("utf-8")
        # A pure CDATA value is rewritten *as* CDATA (the delimiters are preserved).
        assert "<![CDATA[ماهی و چپس <نن>]]>" in out
        # A mixed value keeps its inline content and stays valid XML.
        assert "پیل &lt;raw&gt; پای" in out


def test_android_generic_xml_is_never_misclassified(tmp_path: Path) -> None:
    """Plain XML (even with a ``<resources>`` element / Android namespace) stays generic XML."""
    settings = _settings(tmp_path, "android_generic.db")
    app = create_app(settings)

    for name, payload in (
        ("nested.xml", generic_xml_resources_child()),
        ("rootitems.xml", generic_xml_resources_root_items()),
        ("rdf.xml", rdf_resources_document()),
        ("androidns.xml", android_like_xml_without_evidence()),
    ):
        with TestClient(app) as client:
            project_id = _create_project(client, f"Generic {name}")
            doc = _upload(client, project_id, payload, name)
            assert doc["format"] == "xml", name
            stats = _stats(app, doc["id"])
            assert "android_resources" not in stats

            # The existing generic XML behaviour is untouched: prose elements are extracted.
            segments = _segments(client, doc["id"])
            assert segments, name
            report = _export(client, doc["id"])
            assert report["export_format"] == "xml"
            assert _download(client, report["export_artifact_id"]) == payload

    sub = tmp_path / "product.xml"
    sub.write_bytes(android_values_product_variants())
    parsed = parse_document_package(
        sub,
        "product.xml",
        source_locale="en-US",
        target_locale="fa-AF",
        settings=settings,
    )
    assert parsed.detected.detected_format == "android_resources"
    assert {nd.structural_path for nd in parsed.nodes} == {
        "android:string#app_name",
        "android:string#app_name|product=tablet",
        "android:string#app_name|product=tv",
    }


def _parse_values(tmp_path: Path, name: str, payload: bytes, settings: Settings):
    path = tmp_path / name
    path.write_bytes(payload)
    return parse_document_package(
        path, name, source_locale="en-US", target_locale="fa-AF", settings=settings
    ), path


def test_android_container_protection_applies_to_every_nested_item(
    tmp_path: Path,
) -> None:
    """`translatable="false"` on `<string-array>`/`<plurals>` protects the nested items.

    AAPT2 reads `translatable` from the resource element, so an item-level read would publish
    secrets and locked counts to translators.
    """
    settings = _settings(tmp_path, "android_container.db")
    parsed, path = _parse_values(
        tmp_path, "strings.xml", android_values_container_translatable_false(), settings
    )
    assert parsed.detected.detected_format == "android_resources"

    translatable = {nd.structural_path for nd in parsed.nodes if nd.translatable}
    protected = {nd.structural_path for nd in parsed.nodes if not nd.translatable}

    # Every item of both protected containers is inventory-only.
    assert protected == {
        "android:string-array#secrets|item=0",
        "android:string-array#secrets|item=1",
        "android:plurals#locked_counts|quantity=one",
        "android:plurals#locked_counts|quantity=other",
    }
    # The unprotected array is still fully translatable.
    assert translatable == {
        "android:string-array#planets|item=0",
        "android:string-array#planets|item=1",
        "android:string-array#raw_percents|item=0",
        "android:string-array#raw_percents|item=1",
    }
    for node in parsed.nodes:
        if not node.translatable:
            assert node.locator_json["reason"] == "translatable_false"
            assert node.locator_json["kind"] == "android_protected_resource"
            assert node.segments == []

    # `formatted="false"` on the container also reaches the items: literal '%' is prose.
    raw_nodes = [
        nd
        for nd in parsed.nodes
        if nd.structural_path.startswith("android:string-array#raw_percents")
    ]
    assert all(nd.locator_json["formatted"] is False for nd in raw_nodes)
    assert all("<ph" not in nd.segments[0].source_text for nd in raw_nodes)

    stats = parsed.stats["android_resources"]
    assert stats["protected_items"] == 4
    assert stats["translatable_items"] == 4
    assert stats["formatted_false_items"] == 2

    # Export is refused for a protected array item even when a crafted target is supplied.
    protected_node = next(nd for nd in parsed.nodes if not nd.translatable)
    from app.filters.base import NodeExportInput
    from app.filters.registry import reconstruct_document_package

    crafted = NodeExportInput(
        node_id="1",
        part_name=protected_node.part_name,
        structural_path=protected_node.structural_path,
        locator_json={**protected_node.locator_json, "kind": "android_resource"},
        segments=[(0, 1, "source", "متن محرمانه")],
        statuses=["translated"],
    )
    with pytest.raises(CatDomainError) as excinfo:
        reconstruct_document_package(
            path,
            [crafted],
            detected_format="android_resources",
            filename="strings.xml",
            target_locale="fa-AF",
            settings=settings,
        )
    # The refusal names the protection that actually applies to the item.
    assert excinfo.value.diagnostics["reason"] == "translatable_false"
    assert excinfo.value.code == DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED


def test_android_item_attribute_conflicting_with_container_fails_closed(
    tmp_path: Path,
) -> None:
    """A contradicting item-level attribute cannot be resolved safely, so import is refused."""
    settings = _settings(tmp_path, "android_conflict.db")
    path = tmp_path / "conflict.xml"
    path.write_bytes(android_values_conflicting_item_translatable())
    with pytest.raises(CatDomainError) as excinfo:
        parse_document_package(
            path,
            "conflict.xml",
            source_locale="en-US",
            target_locale="fa-AF",
            settings=settings,
        )
    assert excinfo.value.code == DiagnosticErrorCode.ANDROID_UNSUPPORTED_STRUCTURE
    assert excinfo.value.diagnostics["reason"] == "conflicting_resource_attribute"
    assert excinfo.value.diagnostics["attribute"] == "translatable"
    assert excinfo.value.diagnostics["container_value"] == "false"
    assert excinfo.value.diagnostics["item_value"] == "true"
    assert excinfo.value.recovery_hint


def test_android_float_placeholders_are_protected_and_uppercase_f_degrades_honestly(
    tmp_path: Path,
) -> None:
    """`%f`/`%.2f` are valid Java conversions; `%F` is preserved but reported, never silent."""
    settings = _settings(tmp_path, "android_float.db")
    parsed, path = _parse_values(
        tmp_path, "strings.xml", android_values_float_placeholders(), settings
    )
    stats = parsed.stats["android_resources"]

    # %1$.2f (positional float), %f, %d, %F, %e and %g = 8 argument-consuming tokens;
    # `%%` is a literal percent and is deliberately not counted as a placeholder.
    assert stats["printf_placeholders"] == 8
    assert stats["uppercase_float_placeholders"] == 1

    price = next(
        nd for nd in parsed.nodes if nd.structural_path == "android:string#price"
    )
    price_tokens = [
        tag.native_ref["raw"]
        for tag in price.segments[0].tags
        if tag.kind == "placeholder"
    ]
    assert "%1$.2f" in price_tokens, price_tokens

    ratio = next(
        nd for nd in parsed.nodes if nd.structural_path == "android:string#ratio"
    )
    ratio_tokens = [
        tag.native_ref["raw"]
        for tag in ratio.segments[0].tags
        if tag.kind == "placeholder"
    ]
    assert "%f" in ratio_tokens
    assert "%d" in ratio_tokens

    legacy = next(
        nd for nd in parsed.nodes if nd.structural_path == "android:string#legacy_float"
    )
    assert "%F" in legacy.segments[0].source_plain
    assert legacy.segments[0].source_text.count("<ph") == 1
    assert "android.uppercase_float_conversion_preserved" in {
        warning["code"] for warning in parsed.warnings
    }

    # A float placeholder cannot be dropped or edited by a translation.
    from app.filters.base import NodeExportInput
    from app.filters.registry import reconstruct_document_package

    sources = {nd.structural_path: nd.segments[0].source_text for nd in parsed.nodes}
    for target in ("مبلغ کل", "مبلغ %1$.3f"):
        nodes = [
            NodeExportInput(
                node_id=str(nd.order_index),
                part_name=nd.part_name,
                structural_path=nd.structural_path,
                locator_json=nd.locator_json,
                segments=[
                    (
                        0,
                        1,
                        sources[nd.structural_path],
                        target if nd.structural_path == "android:string#price" else "",
                    )
                ],
                statuses=[
                    "translated"
                    if nd.structural_path == "android:string#price"
                    else "draft"
                ],
            )
            for nd in parsed.nodes
        ]
        with pytest.raises(CatDomainError) as excinfo:
            reconstruct_document_package(
                path,
                nodes,
                detected_format="android_resources",
                filename="strings.xml",
                target_locale="fa-AF",
                settings=settings,
            )
        assert excinfo.value.diagnostics["reason"] == "placeholder_mismatch"

    # Reordering the float placeholder (moving it to the end) is legitimate: only the token
    # multiset is compared, not its position, which RTL languages routinely need.
    price_token = re.findall(r"<ph\d+/>", sources["android:string#price"])[0]
    nodes = [
        NodeExportInput(
            node_id=str(nd.order_index),
            part_name=nd.part_name,
            structural_path=nd.structural_path,
            locator_json=nd.locator_json,
            segments=[
                (
                    0,
                    1,
                    sources[nd.structural_path],
                    f"مبلغ کل {price_token}"
                    if nd.structural_path == "android:string#price"
                    else "",
                )
            ],
            statuses=[
                "translated"
                if nd.structural_path == "android:string#price"
                else "draft"
            ],
        )
        for nd in parsed.nodes
    ]
    summary = reconstruct_document_package(
        path,
        nodes,
        detected_format="android_resources",
        filename="strings.xml",
        target_locale="fa-AF",
        settings=settings,
    )
    assert summary.validation_report["placeholders_verified"] is True
    assert "مبلغ کل %1$.2f" in summary.output_bytes.decode("utf-8")
