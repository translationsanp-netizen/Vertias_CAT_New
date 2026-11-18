"""Security and adversarial-input coverage for the Apple localization workflows.

Threats exercised here:

* XXE / billion-laughs / custom DTD in ``.stringsdict`` (refused before parsing, nothing is
  fetched or expanded);
* duplicate keys / duplicate JSON members (refused, never last-wins overwrite);
* unsupported or ambiguous encodings (UTF-32, BOM-less UTF-16, Latin-1 bytes) — refused
  rather than guessed, because a wrong guess silently corrupts Arabic/Dari/Pashto text;
* resource ceilings (unit count, JSON depth, node count, file size);
* malformed JSON/plist/OpenStep syntax and unterminated constructs;
* placeholder corruption and literal-``%`` smuggling;
* skeleton tampering between import and export;
* "no partial import": a refused document produces no nodes at all;
* diagnostics that never contain the source/target strings.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from app.config import Settings
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode
from app.filters.registry import parse_document_package
from tests.fixtures import apple_localization_factory as factory


def _settings(tmp_path: Path, name: str, **overrides: Any) -> Settings:
    return Settings(
        database_url=f"sqlite:///{(tmp_path / name).as_posix()}",
        storage_root=tmp_path / f"store_{name}",
        environment="test",
        render_worker_enabled=False,
        **overrides,
    )


def _import(tmp_path: Path, name: str, payload: bytes, settings: Settings):
    path = tmp_path / name
    path.write_bytes(payload)
    return parse_document_package(
        path, name, source_locale="en", target_locale="ar", settings=settings
    )


@pytest.mark.parametrize(
    "payload",
    [factory.stringsdict_xxe(), factory.stringsdict_billion_laughs()],
)
def test_stringsdict_xxe_and_entity_expansion_are_refused(
    tmp_path: Path, payload: bytes
) -> None:
    settings = _settings(tmp_path, "xxe.db")
    with pytest.raises(CatDomainError) as excinfo:
        _import(tmp_path, "Localizable.stringsdict", payload, settings)
    error = excinfo.value
    assert error.code is DiagnosticErrorCode.APPLE_STRINGSDICT_UNSUPPORTED_STRUCTURE
    assert error.diagnostics["reason"] in {"entity_declaration", "non_standard_doctype"}
    # No resolved entity text and no file-system paths leak into the diagnostic.
    assert "root:" not in str(error.diagnostics)
    assert "/etc/passwd" not in str(error)


def test_stringsdict_custom_dtd_is_refused(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "customdtd.db")
    with pytest.raises(CatDomainError) as excinfo:
        _import(
            tmp_path,
            "Localizable.stringsdict",
            factory.stringsdict_custom_doctype(),
            settings,
        )
    assert excinfo.value.diagnostics["reason"] == "non_standard_doctype"


def test_unsupported_encodings_are_refused_not_guessed(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "encoding.db")

    utf32 = b"\xff\xfe\x00\x00" + factory.strings_basic().decode().encode("utf-32-le")
    with pytest.raises(CatDomainError) as excinfo:
        _import(tmp_path, "Utf32.strings", utf32, settings)
    assert excinfo.value.code is DiagnosticErrorCode.APPLE_UNSUPPORTED_ENCODING
    assert excinfo.value.diagnostics["reason"] == "utf32_unsupported"

    bomless_utf16 = factory.strings_basic().decode().encode("utf-16-le")
    with pytest.raises(CatDomainError) as excinfo:
        _import(tmp_path, "NoBom.strings", bomless_utf16, settings)
    assert excinfo.value.diagnostics["reason"] == "utf16_without_bom"

    latin1 = "Café = Café;\n".encode("latin-1")
    with pytest.raises(CatDomainError) as excinfo:
        _import(tmp_path, "Latin1.strings", latin1, settings)
    assert excinfo.value.diagnostics["reason"] == "invalid_byte_sequence"


def test_xcstrings_must_be_utf8(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "catalog_encoding.db")
    payload = b"\xff\xfe" + factory.catalog_bytes(
        factory.catalog_basic()
    ).decode().encode("utf-16-le")
    with pytest.raises(CatDomainError) as excinfo:
        _import(tmp_path, "Localizable.xcstrings", payload, settings)
    assert excinfo.value.code is DiagnosticErrorCode.APPLE_UNSUPPORTED_ENCODING


def test_oversized_files_are_refused(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "oversize.db", max_single_xml_bytes=256)
    with pytest.raises(CatDomainError) as excinfo:
        _import(tmp_path, "Localizable.strings", factory.strings_basic(), settings)
    assert excinfo.value.code is DiagnosticErrorCode.APPLE_LIMIT_EXCEEDED


def test_unit_ceiling_is_enforced(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "units.db", max_apple_units=3)
    with pytest.raises(CatDomainError) as excinfo:
        _import(tmp_path, "Localizable.strings", factory.strings_basic(), settings)
    assert excinfo.value.code is DiagnosticErrorCode.APPLE_LIMIT_EXCEEDED


def test_catalog_node_and_depth_ceilings_are_enforced(tmp_path: Path) -> None:
    shallow = _settings(tmp_path, "nodes.db", max_apple_structure_nodes=5)
    with pytest.raises(CatDomainError) as excinfo:
        _import(
            tmp_path,
            "Localizable.xcstrings",
            factory.catalog_bytes(factory.catalog_basic()),
            shallow,
        )
    assert excinfo.value.code is DiagnosticErrorCode.APPLE_LIMIT_EXCEEDED

    deep = _settings(tmp_path, "depth.db", max_apple_structure_depth=4)
    with pytest.raises(CatDomainError) as excinfo:
        _import(
            tmp_path,
            "Localizable.xcstrings",
            factory.catalog_bytes(factory.catalog_basic()),
            deep,
        )
    assert excinfo.value.code is DiagnosticErrorCode.APPLE_LIMIT_EXCEEDED


@pytest.mark.parametrize(
    "payload",
    [
        factory.catalog_malformed_json(),
        b'{"sourceLanguage": "en", "strings": {"a": {"localizations": {}}}, "version": "1.0"}trailing',
        b'{"sourceLanguage": "en", "strings": {"a": "\\q"}, "version": "1.0"}',
    ],
)
def test_malformed_catalog_json_is_refused(tmp_path: Path, payload: bytes) -> None:
    settings = _settings(tmp_path, "malformed.db")
    with pytest.raises(CatDomainError) as excinfo:
        _import(tmp_path, "Localizable.xcstrings", payload, settings)
    assert excinfo.value.code in {
        DiagnosticErrorCode.APPLE_XCSTRINGS_MALFORMED,
        DiagnosticErrorCode.APPLE_XCSTRINGS_UNSUPPORTED_STRUCTURE,
    }


def test_no_partial_import_on_refused_documents(tmp_path: Path) -> None:
    """A refused file must produce no nodes: import is all-or-nothing."""
    settings = _settings(tmp_path, "atomic.db")
    mixed = factory.strings_basic() + b'"Broken" = "unterminated;\n'
    with pytest.raises(CatDomainError):
        _import(tmp_path, "Localizable.strings", mixed, settings)
    # Nothing was persisted as a parsed document because parse never returned.
    assert not (tmp_path / "atomic.db").exists()


def test_diagnostics_never_contain_source_or_target_text(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "leak.db")
    cases = [
        ("Localizable.strings", factory.strings_duplicate_key()),
        ("Localizable.strings", factory.strings_invalid_placeholder()),
        ("Localizable.stringsdict", factory.stringsdict_missing_other()),
        ("Localizable.xcstrings", factory.catalog_duplicate_json_keys()),
    ]
    for name, payload in cases:
        with pytest.raises(CatDomainError) as excinfo:
            _import(tmp_path, name, payload, settings)
        rendered = json.dumps(
            excinfo.value.diagnostics, ensure_ascii=False, default=str
        )
        for forbidden in (
            "Greeting",
            "Checkout",
            "rooms booked",
            "Cart button",
            "Hello",
        ):
            assert forbidden not in rendered, (name, forbidden, rendered)


def test_literal_percent_smuggling_in_translation_is_refused(tmp_path: Path) -> None:
    from app.filters.docx.exporter import NodeExportInput
    from app.filters.registry import reconstruct_document_package

    settings = _settings(tmp_path, "percent.db")
    path = tmp_path / "Localizable.strings"
    path.write_bytes(factory.strings_basic())
    parsed = parse_document_package(
        path,
        "Localizable.strings",
        source_locale="en",
        target_locale="ar",
        settings=settings,
    )
    node = next(
        n for n in parsed.nodes if n.structural_path == "key:%1$@ sent %2$d files"
    )
    with pytest.raises(CatDomainError) as excinfo:
        reconstruct_document_package(
            path,
            [
                NodeExportInput(
                    node_id="1",
                    part_name="Localizable.strings",
                    structural_path=node.structural_path,
                    locator_json=node.locator_json,
                    segments=[
                        (
                            0,
                            1,
                            node.segments[0].source_text,
                            "<ph1/> %2$d files by 100% <ph0/>",
                        )
                    ],
                )
            ],
            detected_format="apple_strings",
            filename="Localizable.strings",
            target_locale="ar",
            settings=settings,
        )
    assert excinfo.value.code is DiagnosticErrorCode.APPLE_PLACEHOLDER_MISMATCH


def test_export_refuses_unknown_structural_identity(tmp_path: Path) -> None:
    from app.filters.docx.exporter import NodeExportInput
    from app.filters.registry import reconstruct_document_package

    settings = _settings(tmp_path, "unknown_unit.db")
    path = tmp_path / "Localizable.strings"
    path.write_bytes(factory.strings_basic())
    with pytest.raises(CatDomainError) as excinfo:
        reconstruct_document_package(
            path,
            [
                NodeExportInput(
                    node_id="1",
                    part_name="Localizable.strings",
                    structural_path="key:NotInTheFile",
                    locator_json={},
                    segments=[(0, 1, "NotInTheFile", "x")],
                )
            ],
            detected_format="apple_strings",
            filename="Localizable.strings",
            target_locale="ar",
            settings=settings,
        )
    assert excinfo.value.code is DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED
    assert excinfo.value.diagnostics["reason"] == "unit_not_found_in_skeleton"


def test_generic_documents_are_never_reclassified(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "negatives.db")
    cases = [
        ("data.json", factory.generic_json_resource(), "json"),
        ("versioned.json", factory.generic_json_with_version(), "json"),
        ("books.xml", factory.generic_xml_document(), "xml"),
    ]
    for name, payload, expected in cases:
        parsed = _import(tmp_path, name, payload, settings)
        assert parsed.detected.detected_format == expected, name
