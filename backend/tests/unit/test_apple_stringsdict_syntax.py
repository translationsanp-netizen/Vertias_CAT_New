"""Unit coverage for the ``.stringsdict`` (Apple plural-rule property list) reader.

A stringsdict is an XML property list of *dictionaries of dictionaries*. The guarantees that
matter are semantic, not cosmetic:

* ``NSStringLocalizedFormatKey`` and each declared plural category are separate units;
* ``other`` is required (Apple's rule), and a category-like misspelling is refused rather than
  silently ignored by the runtime;
* a ``%#@variable@`` reference that resolves to nothing is refused;
* variable dictionaries that are not ``NSStringPluralRuleType`` are preserved and excluded;
* every value span decodes to exactly the value the hardened XML parse read.
"""

from __future__ import annotations

import pytest

from app.config import Settings
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode
from app.filters.apple_localization.document import load_apple_document
from app.filters.apple_localization.stringsdict_syntax import (
    FORMAT_KEY,
    PLURAL_CATEGORIES,
    PLURAL_RULE_SPEC_TYPE,
    context_key,
    parse_stringsdict_document,
    xml_escape_text,
    xml_unescape,
)
from tests.fixtures import apple_localization_factory as factory


def _parse(payload: bytes, *, max_units: int = 10_000):
    return parse_stringsdict_document(
        payload.decode("utf-8"),
        "Localizable.stringsdict",
        max_units=max_units,
        max_depth=64,
        max_bytes=8 * 1024 * 1024,
    )


def test_constants_match_apples_documented_vocabulary() -> None:
    assert PLURAL_CATEGORIES == ("zero", "one", "two", "few", "many", "other")
    assert PLURAL_RULE_SPEC_TYPE == "NSStringPluralRuleType"
    assert FORMAT_KEY == "NSStringLocalizedFormatKey"


def test_format_string_and_every_category_are_independent_units() -> None:
    doc = _parse(factory.stringsdict_basic())
    paths = [unit.structural_path for unit in doc.units]
    assert paths[0] == f"rooms\x01{FORMAT_KEY}"
    for category in PLURAL_CATEGORIES:
        assert f"rooms\x01rooms\x01{category}" in paths
    units = {unit.structural_path: unit for unit in doc.units}
    assert units[f"rooms\x01{FORMAT_KEY}"].kind == "format"
    assert units[f"rooms\x01{FORMAT_KEY}"].text == "%#@rooms@ booked"
    assert units["rooms\x01rooms\x01one"].kind == "plural_category"
    assert units["rooms\x01rooms\x01one"].variable == "rooms"
    assert units["rooms\x01rooms\x01one"].category == "one"
    assert units["rooms\x01rooms\x01one"].value_type == "d"
    assert units["rooms\x01rooms\x01one"].text == "%d room booked"
    # Every identity is unique and stable.
    assert len(paths) == len(set(paths))


def test_counts_reported_to_the_operator_are_exact() -> None:
    doc = _parse(factory.stringsdict_basic())
    assert doc.counts["entries"] == 4
    assert doc.counts["plural_variables"] == 4
    assert doc.counts["non_plural_variables"] == 1
    assert doc.counts["plural_categories"] == 10
    assert doc.counts["format_strings"] == 4
    assert doc.counts["unknown_metadata_keys"] == 1
    assert doc.counts["units"] == len(doc.units)


def test_a_plural_variable_that_is_not_the_format_key_target_is_still_its_own_unit() -> (
    None
):
    units = {
        unit.structural_path: unit for unit in _parse(factory.stringsdict_basic()).units
    }
    # `guests` references %#@guests@ and %#@rooms@ in one format string.
    assert units[f"guests\x01{FORMAT_KEY}"].text == "%#@guests@ and %#@rooms@"
    assert units["guests\x01guests\x01other"].text == "%lld guests"
    assert units["guests\x01rooms\x01other"].text == "%d rooms"


def test_non_plural_variable_dictionaries_are_preserved_and_excluded() -> None:
    doc = _parse(factory.stringsdict_basic())
    summary = next(entry for entry in doc.entries if entry.key == "summary")
    tally = next(variable for variable in summary.variables if variable.name == "tally")
    assert tally.is_plural is False
    assert tally.categories == ("other",)
    assert tally.unknown_keys == ("custom_metadata",)
    # No unit is emitted for a variable whose semantics Apple does not document.
    assert not [unit for unit in doc.units if unit.key == "summary" and unit.variable]
    codes = [warning["code"] for warning in doc.warnings]
    assert "apple.stringsdict_non_plural_variable_preserved" in codes
    assert "apple.stringsdict_unknown_metadata_preserved" in codes


def test_every_value_span_decodes_to_the_parsed_value() -> None:
    payload = factory.stringsdict_basic()
    text = payload.decode("utf-8")
    doc = _parse(payload)
    for unit in doc.units:
        start, end = unit.span
        assert (
            xml_unescape(text[start:end], filename="Localizable.stringsdict")
            == unit.text
        )
        assert unit.line_number == text.count("\n", 0, start) + 1


def test_xml_escaping_round_trips_and_cr_is_numeric() -> None:
    value = "5 < 6 & 7 > 4\r\n"
    escaped = xml_escape_text(value)
    assert "&#13;" in escaped
    assert xml_unescape(escaped, filename="Localizable.stringsdict") == value
    with pytest.raises(CatDomainError) as excinfo:
        xml_unescape("&nbsp;", filename="Localizable.stringsdict")
    assert excinfo.value.diagnostics["reason"] == "unknown_entity"


def test_missing_other_category_is_refused_with_the_declared_categories() -> None:
    with pytest.raises(CatDomainError) as excinfo:
        _parse(factory.stringsdict_missing_other())
    error = excinfo.value
    assert error.code is DiagnosticErrorCode.APPLE_STRINGSDICT_MISSING_OTHER
    assert error.diagnostics["reason"] == "missing_other_category"
    assert error.diagnostics["declared_categories"] == ["one"]


@pytest.mark.parametrize("category", ["onee", "Other", "oth", " many "])
def test_a_category_like_misspelling_is_refused_instead_of_ignored(
    category: str,
) -> None:
    payload = (
        '<plist version="1.0"><dict><key>rooms</key><dict>'
        f"<key>{FORMAT_KEY}</key><string>%#@rooms@</string>"
        "<key>rooms</key><dict>"
        f"<key>NSStringFormatSpecTypeKey</key><string>{PLURAL_RULE_SPEC_TYPE}</string>"
        "<key>NSStringFormatValueTypeKey</key><string>d</string>"
        "<key>other</key><string>%d rooms</string>"
        f"<key>{category}</key><string>%d room</string>"
        "</dict></dict></dict></plist>"
    ).encode()
    with pytest.raises(CatDomainError) as excinfo:
        _parse(payload)
    assert excinfo.value.code is DiagnosticErrorCode.APPLE_STRINGSDICT_INVALID_CATEGORY
    assert excinfo.value.diagnostics["category"] == category


def test_unknown_metadata_names_are_preserved_not_refused() -> None:
    payload = (
        '<plist version="1.0"><dict><key>rooms</key><dict>'
        f"<key>{FORMAT_KEY}</key><string>%#@rooms@</string>"
        "<key>rooms</key><dict>"
        f"<key>NSStringFormatSpecTypeKey</key><string>{PLURAL_RULE_SPEC_TYPE}</string>"
        "<key>NSStringFormatValueTypeKey</key><string>d</string>"
        "<key>other</key><string>%d rooms</string>"
        "<key>reviewer_note_SPACE</key><string>keep me</string>"
        "</dict></dict></dict></plist>"
    ).encode()
    doc = _parse(payload)
    entry = doc.entries[0]
    assert entry.variables[0].unknown_keys == ("reviewer_note_SPACE",)
    assert doc.counts["unknown_metadata_keys"] == 1
    assert any(
        warning["code"] == "apple.stringsdict_unknown_metadata_preserved"
        for warning in doc.warnings
    )


def test_undeclared_variable_reference_is_refused() -> None:
    with pytest.raises(CatDomainError) as excinfo:
        _parse(factory.stringsdict_unknown_variable_ref())
    assert (
        excinfo.value.code is DiagnosticErrorCode.APPLE_STRINGSDICT_UNKNOWN_VARIABLE_REF
    )
    assert excinfo.value.diagnostics["undeclared_variables"] == ["missing"]


def test_duplicate_categories_are_refused() -> None:
    with pytest.raises(CatDomainError) as excinfo:
        _parse(factory.stringsdict_duplicate_category())
    assert excinfo.value.code in {
        DiagnosticErrorCode.APPLE_STRINGSDICT_UNSUPPORTED_STRUCTURE,
        DiagnosticErrorCode.APPLE_STRINGSDICT_MALFORMED,
    }
    assert excinfo.value.diagnostics["reason"] in {
        "duplicate_variable_member",
        "duplicate_category",
        "duplicate_key",
        "span_alignment_failed",
    }


@pytest.mark.parametrize(
    ("payload", "reason"),
    [
        (factory.stringsdict_xxe(), "entity_declaration"),
        (factory.stringsdict_billion_laughs(), "entity_declaration"),
        (factory.stringsdict_custom_doctype(), "non_standard_doctype"),
        (factory.stringsdict_not_a_plist(), "missing_plist_root"),
    ],
)
def test_dtd_and_shape_attacks_are_refused_before_parsing(
    payload: bytes, reason: str
) -> None:
    with pytest.raises(CatDomainError) as excinfo:
        _parse(payload)
    assert (
        excinfo.value.code
        is DiagnosticErrorCode.APPLE_STRINGSDICT_UNSUPPORTED_STRUCTURE
    )
    assert excinfo.value.diagnostics["reason"] == reason


def test_apples_standard_plist_doctype_is_accepted_and_never_loaded() -> None:
    payload = factory.stringsdict_basic()
    assert factory.APPLE_PLIST_DOCTYPE.encode() in payload
    doc = _parse(payload)
    assert doc.counts["entries"] == 4
    assert doc.xml_declaration == '<?xml version="1.0" encoding="UTF-8"?>'


def test_rtl_values_are_read_with_exact_spans() -> None:
    payload = factory.stringsdict_rtl()
    doc = _parse(payload)
    text = payload.decode("utf-8")
    unit = next(
        unit for unit in doc.units if unit.structural_path == "rooms\x01rooms\x01few"
    )
    assert unit.text == factory.PASHTO_TEXT
    start, end = unit.span
    assert text[start:end] == factory.PASHTO_TEXT


def test_unit_ceiling_is_enforced() -> None:
    with pytest.raises(CatDomainError) as excinfo:
        _parse(factory.stringsdict_basic(), max_units=2)
    assert excinfo.value.code is DiagnosticErrorCode.APPLE_LIMIT_EXCEEDED


def test_a_binary_plist_is_refused_before_decoding() -> None:
    with pytest.raises(CatDomainError) as excinfo:
        load_apple_document(
            b"bplist00\x00\x01\x02",
            "Localizable.stringsdict",
            fmt="apple_stringsdict",
            settings=Settings(
                database_url="sqlite:///unused.db",
                storage_root="unused",
                environment="test",
            ),
        )
    assert (
        excinfo.value.code
        is DiagnosticErrorCode.APPLE_STRINGSDICT_UNSUPPORTED_STRUCTURE
    )
    assert excinfo.value.diagnostics["reason"] == "binary_plist_strings"


def test_context_key_is_a_structural_label_not_the_catalog_text() -> None:
    assert context_key("rooms\x01rooms\x01one") == "rooms|rooms|one"
    assert context_key("a|b\u0001c") == "a_b|c"
