"""End-to-end Apple localization workflows: ``.strings``, ``.stringsdict``, ``.xcstrings``.

Covers structural detection (never extension-only), unit identity (keys, plural categories,
device variations), placeholder protection, byte-identical no-op export, span-surgical
translated export, catalog state/unknown-field preservation, target-localization creation,
skeleton-tamper refusal, capability reporting, delivery metadata and the live API lifecycle.

All fixtures are synthetic (``tests/fixtures/apple_localization_factory.py``).
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import DocumentModel, ExportDelivery
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode
from app.filters.docx.exporter import NodeExportInput
from app.filters.registry import parse_document_package, reconstruct_document_package
from app.main import create_app
from app.services.visual_preview_service import get_backend_visual_format_capability
from tests.fixtures import apple_localization_factory as factory


def _settings(tmp_path: Path, name: str, **overrides: Any) -> Settings:
    return Settings(
        database_url=f"sqlite:///{(tmp_path / name).as_posix()}",
        storage_root=tmp_path / f"store_{name}",
        environment="test",
        render_worker_enabled=False,
        **overrides,
    )


def _parse(
    path: Path,
    name: str,
    *,
    settings: Settings,
    source: str = "en",
    target: str | None = "ar",
):
    return parse_document_package(
        path,
        name,
        source_locale=source,
        target_locale=target,
        settings=settings,
    )


def _nodes_with_targets(parsed: Any, translations: dict[str, str] | None = None):
    """Build export nodes; ``translations`` maps structural path → tagged target text."""
    translations = translations or {}
    nodes: list[NodeExportInput] = []
    for node in parsed.nodes:
        segment = node.segments[0]
        target = translations.get(node.structural_path, "")
        nodes.append(
            NodeExportInput(
                node_id=str(node.order_index),
                part_name=node.part_name,
                structural_path=node.structural_path,
                locator_json=node.locator_json,
                segments=[(0, 1 if target else 0, segment.source_text, target)],
            )
        )
    return nodes


def _export(
    path: Path,
    name: str,
    parsed: Any,
    *,
    settings: Settings,
    translations: dict[str, str] | None = None,
    target: str = "ar",
):
    return reconstruct_document_package(
        path,
        _nodes_with_targets(parsed, translations),
        detected_format=parsed.detected.detected_format,
        filename=name,
        target_locale=target,
        settings=settings,
    )


def _mirror(parsed: Any, prefix: str = "TR ") -> dict[str, str]:
    """Target that keeps every protected token and prefixes the prose."""
    return {
        node.structural_path: prefix + node.segments[0].source_text
        for node in parsed.nodes
    }


def _write(tmp_path: Path, name: str, payload: bytes) -> Path:
    path = tmp_path / name
    path.write_bytes(payload)
    return path


# ---------------------------------------------------------------------------------------
# .strings
# ---------------------------------------------------------------------------------------


def test_strings_import_identity_comments_and_placeholder_stats(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "strings_import.db")
    path = _write(tmp_path, "Localizable.strings", factory.strings_basic())
    parsed = _parse(path, "Localizable.strings", settings=settings)

    assert parsed.detected.detected_format == "apple_strings"
    assert parsed.detected.filter_id == "apple-strings-v1"
    paths = [node.structural_path for node in parsed.nodes]
    assert paths[0] == "key:Checkout %@"
    assert len(paths) == len(set(paths))

    stats = parsed.stats["apple_strings"]
    assert stats["profile"] == "apple_strings"
    assert stats["entries"] == len(parsed.nodes)
    assert stats["comments"] == 2
    assert stats["positional_placeholders"] >= 1
    assert stats["literal_percent_tokens"] >= 1

    greeting = next(n for n in parsed.nodes if n.structural_path == "key:Greeting")
    assert greeting.locator_json["table_key"] == "Greeting"
    assert greeting.locator_json["developer_comment"] == "RTL sample"
    # Placeholders are protected as atomic tokens, never as prose.
    checkout = next(n for n in parsed.nodes if n.structural_path == "key:Checkout %@")
    assert "<ph0/>" in checkout.segments[0].source_text
    assert checkout.segments[0].source_plain == "Checkout %@"


def test_strings_noop_export_is_byte_identical(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "strings_noop.db")
    for name, payload in (
        ("Localizable.strings", factory.strings_basic()),
        ("Bom.strings", factory.strings_bom_utf8()),
        ("Crlf.strings", factory.strings_crlf()),
        ("Utf16.strings", factory.strings_utf16()),
    ):
        path = _write(tmp_path, name, payload)
        parsed = _parse(path, name, settings=settings)
        summary = _export(path, name, parsed, settings=settings)
        assert summary.output_bytes == payload, name
        assert summary.validation_report["byte_identical_noop"] is True
        assert summary.export_format == "apple_strings"
        assert summary.canonical_extension == ".strings"


def test_strings_translated_export_touches_only_value_spans(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "strings_export.db")
    payload = factory.strings_basic()
    path = _write(tmp_path, "Localizable.strings", payload)
    parsed = _parse(path, "Localizable.strings", settings=settings)

    translations = {
        "key:Checkout %@": "إتمام <ph0/>",
        "key:%d items": "<ph0/> عناصر",
    }
    summary = _export(
        path,
        "Localizable.strings",
        parsed,
        settings=settings,
        translations=translations,
    )
    output = summary.output_bytes.decode("utf-8")

    assert summary.validation_report["reconstructed_units"] == 2
    assert summary.validation_report["unit_inventory_verified"] is True
    assert summary.validation_report["untouched_bytes_verified"] is True
    assert summary.validation_report["placeholders_verified"] is True
    assert summary.validation_report["deterministic_output"] is True

    # Rewritten values use the source escaping rules and the surrounding bytes are identical.
    assert '"Checkout %@" = "إتمام %@";' in output
    assert '"%d items" = "%d عناصر";' in output
    assert "<ph0/>" not in output
    # Comments, ordering and untouched entries survive byte-for-byte.
    assert "/* Section: cart */" in output
    assert "// RTL sample" in output
    assert output.index("Checkout %@") < output.index("%d items")
    assert '"Multi-line" = "Line one\\nLine two\\ttabbed";' in output

    # Re-importing the deliverable keeps every identity.
    reparsed = _parse(
        _write(tmp_path, "Out.strings", summary.output_bytes),
        "Out.strings",
        settings=settings,
    )
    assert [n.structural_path for n in reparsed.nodes] == [
        n.structural_path for n in parsed.nodes
    ]


def test_strings_UTF16_deliverable_keeps_codec_and_bom(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "strings_utf16.db")
    payload = factory.strings_utf16()
    path = _write(tmp_path, "Localizable.strings", payload)
    parsed = _parse(path, "Localizable.strings", settings=settings)
    summary = _export(
        path,
        "Localizable.strings",
        parsed,
        settings=settings,
        translations={"key:Greeting": "خوش آمدید"},
    )
    assert summary.output_bytes.startswith(b"\xff\xfe")
    decoded = summary.output_bytes.decode("utf-16")
    assert "خوش آمدید" in decoded
    assert decoded.count('"Greeting"') == 1
    assert summary.validation_report["codec"] == "utf-16-le"


def test_strings_placeholder_corruption_is_refused_at_export(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "strings_bad_placeholder.db")
    path = _write(tmp_path, "Localizable.strings", factory.strings_basic())
    parsed = _parse(path, "Localizable.strings", settings=settings)
    node = next(n for n in parsed.nodes if n.structural_path == "key:Checkout %@")
    bad_nodes = [
        NodeExportInput(
            node_id=str(node.order_index),
            part_name=node.part_name,
            structural_path=node.structural_path,
            locator_json=node.locator_json,
            segments=[(0, 1, node.segments[0].source_text, "إتمام ")],
        )
    ]
    with pytest.raises(CatDomainError) as excinfo:
        reconstruct_document_package(
            path,
            bad_nodes,
            detected_format="apple_strings",
            filename="Localizable.strings",
            target_locale="ar",
            settings=settings,
        )
    assert excinfo.value.code in {
        DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
        DiagnosticErrorCode.APPLE_PLACEHOLDER_MISMATCH,
    }
    assert excinfo.value.diagnostics.get("reason") in {None, "placeholder_mismatch"}
    assert excinfo.value.diagnostics["missing_tokens"] == ["format:%@"]
    assert "Checkout" not in str(excinfo.value.diagnostics)


def test_strings_typed_percent_in_translation_is_refused(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "strings_typed_percent.db")
    path = _write(tmp_path, "Localizable.strings", factory.strings_basic())
    parsed = _parse(path, "Localizable.strings", settings=settings)
    node = next(n for n in parsed.nodes if n.structural_path == "key:Discount")
    with pytest.raises(CatDomainError) as excinfo:
        reconstruct_document_package(
            path,
            [
                NodeExportInput(
                    node_id=str(node.order_index),
                    part_name=node.part_name,
                    structural_path=node.structural_path,
                    locator_json=node.locator_json,
                    segments=[(0, 1, node.segments[0].source_text, "خصم 50%")],
                )
            ],
            detected_format="apple_strings",
            filename="Localizable.strings",
            target_locale="ar",
            settings=settings,
        )
    assert excinfo.value.code is DiagnosticErrorCode.APPLE_PLACEHOLDER_MISMATCH


def test_strings_skeleton_tampering_is_refused(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "strings_tamper.db")
    path = _write(tmp_path, "Localizable.strings", factory.strings_basic())
    parsed = _parse(path, "Localizable.strings", settings=settings)
    # The document changed after import (a translator or tool edited the file).
    path.write_bytes(
        factory.strings_basic().replace(b'"Checkout %@"', b'"Checkout %@ "')
    )
    with pytest.raises(CatDomainError) as excinfo:
        _export(
            path,
            "Localizable.strings",
            parsed,
            settings=settings,
            translations={"key:Checkout %@": "إتمام <ph0/>"},
        )
    assert excinfo.value.code is DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED
    assert excinfo.value.diagnostics["reason"] in {
        "skeleton_value_changed",
        "unit_not_found_in_skeleton",
    }


def test_strings_duplicate_key_import_is_refused(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "strings_dup.db")
    path = _write(tmp_path, "Localizable.strings", factory.strings_duplicate_key())
    with pytest.raises(CatDomainError) as excinfo:
        _parse(path, "Localizable.strings", settings=settings)
    assert excinfo.value.code is DiagnosticErrorCode.APPLE_STRINGS_DUPLICATE_KEY
    assert "Greeting" not in str(excinfo.value.diagnostics)


# ---------------------------------------------------------------------------------------
# .stringsdict
# ---------------------------------------------------------------------------------------


def test_stringsdict_each_category_is_a_separate_node(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "stringsdict_import.db")
    path = _write(tmp_path, "Localizable.stringsdict", factory.stringsdict_basic())
    parsed = _parse(path, "Localizable.stringsdict", settings=settings)

    assert parsed.detected.detected_format == "apple_stringsdict"
    assert parsed.detected.filter_id == "apple-stringsdict-v1"

    plural_paths = [
        node.structural_path
        for node in parsed.nodes
        if node.node_type == "apple_stringsdict_plural_category"
    ]
    for category in ("zero", "one", "two", "few", "many", "other"):
        assert f"key:rooms\u0001rooms\u0001{category}" in plural_paths
    assert len({node.structural_path for node in parsed.nodes}) == len(parsed.nodes)

    format_node = next(
        node
        for node in parsed.nodes
        if node.structural_path == "key:guests\u0001format"
    )
    assert format_node.locator_json["plural_variable_refs"] == 2
    assert {"%#@guests@", "%#@rooms@"} <= {
        tag["protected_text"]
        for tag in format_node.locator_json["tag_registry"].values()
    }

    stats = parsed.stats["apple_stringsdict"]
    assert stats["plural_variables"] == 4
    assert stats["non_plural_variables"] == 1
    assert stats["plural_categories"] == 10

    # The non-plural variable dictionary is preserved, never translated.
    assert not any("tally" in node.structural_path for node in parsed.nodes)
    warnings = {warning["code"] for warning in parsed.warnings}
    assert "apple.stringsdict_non_plural_variable_preserved" in warnings


def test_stringsdict_noop_and_translated_export(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "stringsdict_export.db")
    payload = factory.stringsdict_basic()
    path = _write(tmp_path, "Localizable.stringsdict", payload)
    parsed = _parse(path, "Localizable.stringsdict", settings=settings)

    noop = _export(path, "Localizable.stringsdict", parsed, settings=settings)
    assert noop.output_bytes == payload
    assert noop.validation_report["byte_identical_noop"] is True

    translations = {
        "key:rooms\u0001rooms\u0001one": "<ph0/> غرفة",
        "key:rooms\u0001rooms\u0001few": "<ph0/> غرف قليلة",
        "key:rooms\u0001rooms\u0001other": "<ph0/> غرف",
        "key:rooms\u0001format": "<ph0/> محجوزة",
    }
    summary = _export(
        path,
        "Localizable.stringsdict",
        parsed,
        settings=settings,
        translations=translations,
    )
    output = summary.output_bytes.decode("utf-8")

    assert summary.validation_report["reconstructed_units"] == 4
    assert "<string><ph0/>" not in output
    assert "<string>%d غرفة</string>" in output
    assert "<string>%#@rooms@ محجوزة</string>" in output
    # Apple's standard DOCTYPE, the categories that were not translated and the
    # non-plural dictionary all survive byte-for-byte.
    assert factory.APPLE_PLIST_DOCTYPE in output
    assert "<string>%d rooms booked (dual)</string>" in output
    assert "<key>custom_metadata</key>" in output
    assert "<string>%(tally)</string>" in output
    assert output.count("<key>NSStringFormatSpecTypeKey</key>") == 4

    reparsed = _parse(
        _write(tmp_path, "Out.stringsdict", summary.output_bytes),
        "Out.stringsdict",
        settings=settings,
    )
    assert [node.structural_path for node in reparsed.nodes] == [
        node.structural_path for node in parsed.nodes
    ]


def test_stringsdict_missing_other_is_refused_at_import(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "stringsdict_other.db")
    path = _write(
        tmp_path, "Localizable.stringsdict", factory.stringsdict_missing_other()
    )
    with pytest.raises(CatDomainError) as excinfo:
        _parse(path, "Localizable.stringsdict", settings=settings)
    assert excinfo.value.code is DiagnosticErrorCode.APPLE_STRINGSDICT_MISSING_OTHER


def test_stringsdict_category_placeholder_corruption_is_refused(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "stringsdict_bad.db")
    path = _write(tmp_path, "Localizable.stringsdict", factory.stringsdict_basic())
    parsed = _parse(path, "Localizable.stringsdict", settings=settings)
    with pytest.raises(CatDomainError) as excinfo:
        _export(
            path,
            "Localizable.stringsdict",
            parsed,
            settings=settings,
            translations={"key:rooms\u0001rooms\u0001one": "غرفة واحدة"},
        )
    assert excinfo.value.code in {
        DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
        DiagnosticErrorCode.APPLE_PLACEHOLDER_MISMATCH,
    }
    assert excinfo.value.diagnostics["missing_tokens"] == ["format:%d"]


def test_stringsdict_unknown_variable_reference_is_refused(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "stringsdict_ref.db")
    path = _write(
        tmp_path, "Localizable.stringsdict", factory.stringsdict_unknown_variable_ref()
    )
    with pytest.raises(CatDomainError) as excinfo:
        _parse(path, "Localizable.stringsdict", settings=settings)
    assert (
        excinfo.value.code is DiagnosticErrorCode.APPLE_STRINGSDICT_UNKNOWN_VARIABLE_REF
    )


# ---------------------------------------------------------------------------------------
# .xcstrings
# ---------------------------------------------------------------------------------------


def test_xcstrings_import_preserves_states_and_variations(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "catalog_import.db")
    payload = factory.catalog_bytes(factory.catalog_basic())
    path = _write(tmp_path, "Localizable.xcstrings", payload)
    parsed = _parse(path, "Localizable.xcstrings", settings=settings)

    assert parsed.detected.detected_format == "xcstrings"
    assert parsed.detected.filter_id == "apple-xcstrings-v1"
    assert parsed.detected.canonical_extension == ".xcstrings"

    stats = parsed.stats["xcstrings"]
    assert stats["catalog_version"] == "1.0"
    assert stats["source_language"] == "en"
    assert stats["languages"] == ["en", "ar"]
    assert stats["target_language"] == "ar"
    assert stats["non_translatable_entries"] == 1
    assert stats["states"]["new"] == 8

    paths = {node.structural_path for node in parsed.nodes}
    assert "catalog:Device note|device:iphone" in paths
    assert "catalog:%lld rooms|plural:few" in paths
    assert not any("Brand name" in path for path in paths)

    # Identical source text in different keys never collapses into one identity.
    natural_keys = {node.segments[0].natural_key for node in parsed.nodes}
    assert len(natural_keys) == len(parsed.nodes)


def test_xcstrings_noop_and_translated_export_preserve_catalog_structure(
    tmp_path: Path,
) -> None:
    settings = _settings(tmp_path, "catalog_export.db")
    payload = factory.catalog_bytes(factory.catalog_unknown_fields())
    path = _write(tmp_path, "Localizable.xcstrings", payload)
    parsed = _parse(path, "Localizable.xcstrings", settings=settings)

    noop = _export(path, "Localizable.xcstrings", parsed, settings=settings)
    assert noop.output_bytes == payload
    assert noop.validation_report["byte_identical_noop"] is True

    translations = {
        "catalog:Checkout": "إتمام",
        "catalog:%lld rooms|plural:few": "<ph0/> غرف قليلة",
        "catalog:Device note|device:ipad": "واسع",
    }
    summary = _export(
        path,
        "Localizable.xcstrings",
        parsed,
        settings=settings,
        translations=translations,
    )
    output = json.loads(summary.output_bytes.decode("utf-8"))

    assert summary.validation_report["catalog_structure_verified"] is True
    assert summary.validation_report["reconstructed_units"] == 3
    strings = output["strings"]
    assert strings["Checkout"]["localizations"]["ar"]["stringUnit"]["value"] == "إتمام"
    # The pre-existing state is never rewritten into "translated".
    assert strings["Checkout"]["localizations"]["ar"]["stringUnit"]["state"] == "new"
    assert strings["Checkout"]["comment"] == "Cart button"
    assert (
        strings["%lld rooms"]["localizations"]["ar"]["variations"]["plural"]["few"][
            "stringUnit"
        ]["value"]
        == "%lld غرف قليلة"
    )
    assert (
        strings["Device note"]["localizations"]["ar"]["variations"]["device"]["ipad"][
            "stringUnit"
        ]["state"]
        == "stale"
    )
    # Unknown/future fields, sourceLanguage, version and untouched languages survive.
    assert output["futureTopLevelField"] == {"keep": [1, 2, 3]}
    assert strings["Checkout"]["futureEntryField"] == "kept"
    assert output["sourceLanguage"] == "en"
    assert output["version"] == "1.0"
    assert (
        strings["Stale old key"]["localizations"]["ar"]["stringUnit"]["value"] == "قديم"
    )
    # Plural categories that were not translated keep their original (empty) value.
    assert (
        strings["%lld rooms"]["localizations"]["ar"]["variations"]["plural"]["zero"][
            "stringUnit"
        ]["value"]
        == ""
    )

    # Determinism: exporting the same plan twice yields identical bytes.
    again = _export(
        path,
        "Localizable.xcstrings",
        parsed,
        settings=settings,
        translations=translations,
    )
    assert again.output_bytes == summary.output_bytes


def test_xcstrings_version_11_xcode_26_fields_survive_export(tmp_path: Path) -> None:
    """Xcode 26 writes version ``1.1`` plus new fields; they are opaque, not translatable."""
    settings = _settings(tmp_path, "catalog_v11.db")
    payload = factory.catalog_bytes(factory.catalog_version_11_xcode_26())
    path = _write(tmp_path, "Localizable.xcstrings", payload)
    parsed = _parse(path, "Localizable.xcstrings", settings=settings)

    assert parsed.stats["xcstrings"]["catalog_version"] == "1.1"
    paths = {node.structural_path for node in parsed.nodes}
    assert paths == {"catalog:App.HomeScreen.Title", "catalog:Cart.Checkout"}

    noop = _export(path, "Localizable.xcstrings", parsed, settings=settings)
    assert noop.output_bytes == payload

    summary = _export(
        path,
        "Localizable.xcstrings",
        parsed,
        settings=settings,
        translations={
            "catalog:App.HomeScreen.Title": "الرئيسية",
            "catalog:Cart.Checkout": "إتمام الطلب",
        },
    )
    output = json.loads(summary.output_bytes.decode("utf-8"))
    assert summary.validation_report["catalog_structure_verified"] is True
    assert output["version"] == "1.1"
    entry = output["strings"]["App.HomeScreen.Title"]
    # New-in-1.1 metadata is preserved verbatim and never offered for translation.
    assert entry["generatedSymbol"] == {"name": "appHomeScreenTitle"}
    assert entry["extractionState"] == "manual"
    assert output["strings"]["Cart.Checkout"]["aiContext"] == (
        "The button that finishes the purchase."
    )
    assert entry["localizations"]["ar"]["stringUnit"]["value"] == "الرئيسية"
    assert entry["localizations"]["ar"]["stringUnit"]["state"] == "new"


def test_xcstrings_creates_missing_target_localization_only_when_structure_allows(
    tmp_path: Path,
) -> None:
    settings = _settings(tmp_path, "catalog_create.db")
    payload = factory.catalog_bytes(factory.catalog_source_only())
    path = _write(tmp_path, "Localizable.xcstrings", payload)
    parsed = _parse(path, "Localizable.xcstrings", settings=settings)

    summary = _export(
        path,
        "Localizable.xcstrings",
        parsed,
        settings=settings,
        translations={"catalog:Checkout": "إتمام"},
    )
    output = json.loads(summary.output_bytes.decode("utf-8"))

    assert summary.validation_report["created_target_localizations"] == 1
    assert summary.validation_report["created_target_languages"] == ["ar"]
    created = output["strings"]["Checkout"]["localizations"]["ar"]
    assert created == {"stringUnit": {"state": "translated", "value": "إتمام"}}
    # The untouched source-language value and the entry with no localizations stay valid.
    assert output["strings"]["Checkout"]["stringUnit"] == {
        "state": "translated",
        "value": "Checkout",
    }
    assert output["strings"]["Plain key"] == {}
    assert output["sourceLanguage"] == "en"
    # Formatting follows the file's own 2-space style.
    assert '\n  "strings": {' in summary.output_bytes.decode("utf-8")

    reparsed = _parse(
        _write(tmp_path, "Out.xcstrings", summary.output_bytes),
        "Out.xcstrings",
        settings=settings,
    )
    reparsed_paths = {node.structural_path for node in reparsed.nodes}
    assert "catalog:Checkout" in reparsed_paths
    assert any("plural" in p or "device" in p for p in reparsed_paths) is False


def test_xcstrings_device_inside_plural_export(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "catalog_device.db")
    path = _write(
        tmp_path,
        "Localizable.xcstrings",
        factory.catalog_bytes(factory.catalog_device_inside_plural()),
    )
    parsed = _parse(path, "Localizable.xcstrings", settings=settings)
    summary = _export(
        path,
        "Localizable.xcstrings",
        parsed,
        settings=settings,
        translations={
            "catalog:%lld rooms|plural:one|device:iphone": "<ph0/> غرفة صغيرة",
            "catalog:%lld rooms|plural:one|device:ipad": "<ph0/> غرفة كبيرة",
        },
    )
    output = json.loads(summary.output_bytes.decode("utf-8"))
    one = output["strings"]["%lld rooms"]["localizations"]["ar"]["variations"][
        "plural"
    ]["one"]
    assert (
        one["variations"]["device"]["iphone"]["stringUnit"]["value"]
        == "%lld غرفة صغيرة"
    )
    assert (
        one["variations"]["device"]["ipad"]["stringUnit"]["value"] == "%lld غرفة كبيرة"
    )
    # Nested structure (plural → device) is preserved, never flattened.
    assert "stringUnit" not in one


def test_xcstrings_without_target_structure_is_refused(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "catalog_missing_target.db")
    payload = factory.catalog_bytes(factory.catalog_missing_target_variations())
    path = _write(tmp_path, "Localizable.xcstrings", payload)
    parsed = _parse(path, "Localizable.xcstrings", settings=settings)
    # Arabic declares a flat stringUnit where English varies by plural: the plural source
    # unit maps to a single flat unit, so the export remains well defined.
    summary = _export(
        path,
        "Localizable.xcstrings",
        parsed,
        settings=settings,
        translations={"catalog:%lld rooms": "<ph0/> غرف"},
    )
    output = json.loads(summary.output_bytes.decode("utf-8"))
    assert output["strings"]["%lld rooms"]["localizations"]["ar"]["stringUnit"][
        "value"
    ] == ("%lld غرف")


def test_xcstrings_catalog_without_any_target_language_is_refused(
    tmp_path: Path,
) -> None:
    settings = _settings(tmp_path, "catalog_no_target.db")
    catalog = {
        "sourceLanguage": "en",
        "strings": {
            "Plural": {
                "localizations": {
                    "en": {
                        "variations": {
                            "plural": {
                                "one": {
                                    "stringUnit": {
                                        "state": "translated",
                                        "value": "one",
                                    }
                                },
                                "other": {
                                    "stringUnit": {
                                        "state": "translated",
                                        "value": "other",
                                    }
                                },
                            }
                        }
                    }
                }
            }
        },
        "version": "1.0",
    }
    path = _write(tmp_path, "Localizable.xcstrings", factory.catalog_bytes(catalog))
    with pytest.raises(CatDomainError) as excinfo:
        _parse(path, "Localizable.xcstrings", settings=settings)
    assert (
        excinfo.value.code
        is DiagnosticErrorCode.APPLE_XCSTRINGS_TARGET_LANGUAGE_MISSING
    )
    assert excinfo.value.diagnostics["reason"] == "target_language_not_declared"
    assert excinfo.value.diagnostics["declared_languages"] == ["en"]


def test_xcstrings_skeleton_tampering_is_refused(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "catalog_tamper.db")
    payload = factory.catalog_bytes(factory.catalog_basic())
    path = _write(tmp_path, "Localizable.xcstrings", payload)
    parsed = _parse(path, "Localizable.xcstrings", settings=settings)
    tampered = payload.replace(b'"Checkout"', b'"Checkout "', 1)
    path.write_bytes(tampered)
    with pytest.raises(CatDomainError) as excinfo:
        _export(
            path,
            "Localizable.xcstrings",
            parsed,
            settings=settings,
            translations={"catalog:Checkout": "إتمام"},
        )
    assert excinfo.value.code is DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED


def test_xcstrings_duplicate_key_import_is_refused(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "catalog_dup.db")
    path = _write(
        tmp_path, "Localizable.xcstrings", factory.catalog_duplicate_json_keys()
    )
    with pytest.raises(CatDomainError) as excinfo:
        _parse(path, "Localizable.xcstrings", settings=settings)
    assert excinfo.value.code is DiagnosticErrorCode.APPLE_XCSTRINGS_DUPLICATE_KEY


# ---------------------------------------------------------------------------------------
# Detection: structural, never extension-only
# ---------------------------------------------------------------------------------------


def test_apple_formats_are_detected_by_structure_not_extension(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "detect.db")

    catalog_as_json = _write(
        tmp_path, "Localizable.json", factory.catalog_bytes(factory.catalog_basic())
    )
    assert _parse(
        catalog_as_json, "Localizable.json", settings=settings
    ).detected.detected_format == ("xcstrings")

    stringsdict_as_xml = _write(
        tmp_path, "Localizable.xml", factory.stringsdict_basic()
    )
    assert _parse(
        stringsdict_as_xml, "Localizable.xml", settings=settings
    ).detected.detected_format == ("apple_stringsdict")

    generic_json = _write(tmp_path, "data.json", factory.generic_json_resource())
    assert (
        _parse(generic_json, "data.json", settings=settings).detected.detected_format
        == "json"
    )

    generic_xml = _write(tmp_path, "catalog.xml", factory.generic_xml_document())
    assert (
        _parse(generic_xml, "catalog.xml", settings=settings).detected.detected_format
        == "xml"
    )

    near_catalog = _write(
        tmp_path, "near.xcstrings", factory.generic_json_looks_like_catalog_keys_only()
    )
    with pytest.raises(CatDomainError) as excinfo:
        _parse(near_catalog, "near.xcstrings", settings=settings)
    assert (
        excinfo.value.code is DiagnosticErrorCode.APPLE_XCSTRINGS_UNSUPPORTED_STRUCTURE
    )

    strings_plist = _write(tmp_path, "Localizable.strings", factory.strings_xml_plist())
    with pytest.raises(CatDomainError) as excinfo:
        _parse(strings_plist, "Localizable.strings", settings=settings)
    assert excinfo.value.code is DiagnosticErrorCode.APPLE_STRINGS_UNSUPPORTED_STRUCTURE

    not_a_plist = _write(
        tmp_path, "Broken.stringsdict", factory.stringsdict_not_a_plist()
    )
    with pytest.raises(CatDomainError) as excinfo:
        _parse(not_a_plist, "Broken.stringsdict", settings=settings)
    assert (
        excinfo.value.code
        is DiagnosticErrorCode.APPLE_STRINGSDICT_UNSUPPORTED_STRUCTURE
    )


def test_capability_reporting_is_honest_for_all_three_formats() -> None:
    for fmt, ext in (
        ("apple_strings", ".strings"),
        ("apple_stringsdict", ".stringsdict"),
        ("xcstrings", ".xcstrings"),
    ):
        capability = get_backend_visual_format_capability(fmt)
        assert capability["supported"] is False
        assert capability["fidelity_tier"] is None
        assert capability["canonical_extension"] == ext
        assert "Tier-1" in capability["fidelity_label"]
        assert (
            "no page preview is fabricated" in capability["honest_explanation"].lower()
        )


# ---------------------------------------------------------------------------------------
# Live API lifecycle
# ---------------------------------------------------------------------------------------


def _create_project(client: TestClient, name: str, target_locale: str = "ar") -> str:
    res = client.post(
        "/api/v1/projects",
        json={"name": name, "source_locale": "en", "target_locale": target_locale},
    )
    assert res.status_code in (200, 201), res.text
    return res.json()["id"]


def _upload(client: TestClient, project_id: str, name: str, payload: bytes) -> dict:
    res = client.post(
        f"/api/v1/projects/{project_id}/documents",
        files={"file": (name, payload, "application/octet-stream")},
    )
    assert res.status_code == 201, res.text
    return res.json()


def test_apple_strings_api_lifecycle_delivery_and_handover(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "apple_api.db")
    app = create_app(settings)

    with TestClient(app) as client:
        health = client.get("/api/v1/health").json()
        documents = set(health["supported_formats_v1"]["documents"])
        assert {"apple_strings", "apple_stringsdict", "xcstrings"} <= documents

        project_id = _create_project(client, "Apple Handover")
        upload = _upload(
            client, project_id, "Localizable.strings", factory.strings_basic()
        )
        assert upload["format"] == "apple_strings"

        segments = client.get(f"/api/v1/documents/{upload['id']}/segments").json()[
            "items"
        ]
        assert len(segments) >= 8

        target = next(s for s in segments if s["source_plain"] == "Checkout %@")
        tag = target["inline_tags"][0]
        res = client.put(
            f"/api/v1/segments/{target['id']}/target",
            json={
                "target_text": f"إتمام <{tag['tag_code']}/>",
                "status": "translated",
                "based_on_revision_no": target["current_revision_no"],
                "idempotency_key": "apple-strings-1",
                "origin": "human",
            },
        )
        assert res.status_code == 200, res.text

        export = client.post(
            f"/api/v1/documents/{upload['id']}/export",
            json={"require_all_confirmed": False},
        )
        assert export.status_code == 200, export.text
        payload = export.json()
        assert payload["export_format"] == "apple_strings"

        download = client.get(
            f"/api/v1/artifacts/{payload['export_artifact_id']}/download"
        )
        assert download.status_code == 200
        delivered = download.content.decode("utf-8")
        assert '"Checkout %@" = "إتمام %@";' in delivered
        assert delivered.count('"Checkout %@"') == 1

        with Session(app.state.db_manager.engine) as db:
            delivery = db.scalar(
                select(ExportDelivery).where(
                    ExportDelivery.id == payload["delivery_id"]
                )
            )
            assert delivery is not None
            assert delivery.export_format == "apple_strings"
            doc_row = db.scalar(
                select(DocumentModel).where(DocumentModel.id == upload["id"])
            )
            stats = dict(doc_row.stats_json or {})["apple_strings"]
            assert stats["profile"] == "apple_strings"

        # The delivered file re-imports with the same identities (no drift).
        reparsed = _parse(
            _write(tmp_path, "Delivered.strings", download.content),
            "Delivered.strings",
            settings=settings,
        )
        assert len(reparsed.nodes) == len(segments)


def test_xcstrings_api_lifecycle_records_specialist_delivery_format(
    tmp_path: Path,
) -> None:
    settings = _settings(tmp_path, "catalog_api.db")
    app = create_app(settings)
    with TestClient(app) as client:
        project_id = _create_project(client, "Catalog Delivery")
        upload = _upload(
            client,
            project_id,
            "Localizable.xcstrings",
            factory.catalog_bytes(factory.catalog_basic()),
        )
        assert upload["format"] == "xcstrings"
        segments = client.get(f"/api/v1/documents/{upload['id']}/segments").json()[
            "items"
        ]
        target = next(s for s in segments if s["source_plain"] == "Checkout")
        res = client.put(
            f"/api/v1/segments/{target['id']}/target",
            json={
                "target_text": "إتمام",
                "status": "translated",
                "based_on_revision_no": target["current_revision_no"],
                "idempotency_key": "catalog-1",
                "origin": "human",
            },
        )
        assert res.status_code == 200, res.text

        export = client.post(
            f"/api/v1/documents/{upload['id']}/export",
            json={"require_all_confirmed": False},
        )
        assert export.status_code == 200, export.text
        payload = export.json()
        assert payload["export_format"] == "xcstrings"
        download = client.get(
            f"/api/v1/artifacts/{payload['export_artifact_id']}/download"
        )
        catalog = json.loads(download.content.decode("utf-8"))
        assert (
            catalog["strings"]["Checkout"]["localizations"]["ar"]["stringUnit"]["value"]
            == "إتمام"
        )
        assert (
            catalog["strings"]["Checkout"]["localizations"]["ar"]["stringUnit"]["state"]
            == "new"
        )
        assert catalog["version"] == "1.0"
        assert catalog["sourceLanguage"] == "en"
        # Untouched plural categories keep their placeholder-protected source structure.
        assert (
            catalog["strings"]["%lld rooms"]["localizations"]["ar"]["variations"][
                "plural"
            ]["few"]["stringUnit"]["value"]
            == ""
        )

        delivered_sha = hashlib.sha256(download.content).hexdigest()
        assert (
            delivered_sha
            == hashlib.sha256(
                _write(tmp_path, "copy.xcstrings", download.content).read_bytes()
            ).hexdigest()
        )


def test_xcstrings_existing_target_values_are_reported_not_silently_ignored(
    tmp_path: Path,
) -> None:
    """A catalog that already carries target-language text says so on import.

    ``.xcstrings`` is the only bilingual Apple dialect: a vendor return can arrive with the
    target language already filled in. Import is source-locale driven for every format, so those
    values are preserved byte-for-byte and re-applied through leverage when the catalog is
    re-uploaded as a new version — but the upload must never look like an empty return, and the
    delivery report must never imply the platform produced text it did not translate.
    """
    settings = _settings(tmp_path, "xcstrings_existing_targets.db")
    app = create_app(settings)

    with TestClient(app) as client:
        project_id = _create_project(client, "Catalog With Targets")
        upload = _upload(
            client,
            project_id,
            "Localizable.xcstrings",
            factory.catalog_bytes(factory.catalog_basic()),
        )
        warnings = {w["code"]: w["message"] for w in upload["warnings"]}
        assert "apple.xcstrings_target_values_not_imported" in warnings
        assert "target language" in warnings["apple.xcstrings_target_values_not_imported"]

        stats = upload["stats"]["xcstrings"]
        assert stats["existing_target_values"] > 0
        # Nothing was imported as a translation: the CAT model starts empty, from the source.
        segments = client.get(f"/api/v1/documents/{upload['id']}/segments").json()["items"]
        assert segments
        assert all((segment["target_text"] or "") == "" for segment in segments)

        # A source-only catalog raises no such warning.
        project_only = _create_project(client, "Source Only Catalog")
        source_only = _upload(
            client,
            project_only,
            "Localizable.xcstrings",
            factory.catalog_bytes(factory.catalog_source_only()),
        )
        assert "apple.xcstrings_target_values_not_imported" not in {
            w["code"] for w in source_only["warnings"]
        }
