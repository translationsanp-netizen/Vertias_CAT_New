"""Unit coverage for the ``.strings`` (OpenStep string table) reader.

The reader has to be exact about bytes because export splices value spans in place. These
tests pin the token grammar (comments, quoting, escapes), the decoded values, the span
arithmetic, the encoding gate and the refusal policy for structures this workflow does not
import (the XML property-list spelling, binary plists).
"""

from __future__ import annotations

import pytest

from app.config import Settings
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode
from app.filters.apple_localization.document import load_apple_document
from app.filters.apple_localization.loading import decode_apple_text
from app.filters.apple_localization.strings_syntax import (
    decode_apple_escape,
    encode_strings_value,
    is_xml_plist_strings,
    looks_like_strings_text,
    parse_strings_document,
)
from tests.fixtures import apple_localization_factory as factory


def _parse(payload: bytes, *, max_units: int = 10_000):
    text_file = decode_apple_text(
        payload, "Localizable.strings", max_bytes=8 * 1024 * 1024
    )
    return text_file, parse_strings_document(
        text_file.text, "Localizable.strings", max_units=max_units
    )


def test_basic_table_is_read_in_document_order_with_decoded_values() -> None:
    _, doc = _parse(factory.strings_basic())
    keys = [entry.key for entry in doc.entries]
    assert keys[0] == "Checkout %@"
    assert keys[-1] == "No translation yet"
    values = {entry.key: entry.value for entry in doc.entries}
    assert values["Checkout %@"] == "Checkout %@"
    assert values["Progress"] == "%d%% complete"
    assert values["Discount"] == "50% off"
    assert values["Multi-line"] == "Line one\nLine two\ttabbed"
    assert values["Quote"] == 'She said "hi"'
    assert values["Unicode escape"] == "مرحبا"
    assert values["Greeting"] == factory.RTL_TEXT
    assert doc.comments_count == 2
    assert doc.had_crlf is False


def test_comments_are_attached_to_the_following_entry_and_counted() -> None:
    _, doc = _parse(factory.strings_basic())
    by_key = {entry.key: entry for entry in doc.entries}
    assert by_key["Checkout %@"].comment == "Section: cart"
    assert by_key["Greeting"].comment == "RTL sample"
    assert by_key["Multi-line"].comment is None


def test_value_spans_point_at_the_exact_raw_content() -> None:
    text_file, doc = _parse(factory.strings_basic())
    text = text_file.text
    for entry in doc.entries:
        start, end = entry.value_span
        key_start, key_end = entry.key_span
        assert text[key_start:key_end] == entry.key
        assert text[start - 1] == '"' and text[end] == '"'
        # Raw slice must decode (escapes included) to exactly the parsed value.
        raw = text[start:end]
        decoded: list[str] = []
        cursor = 0
        while cursor < len(raw):
            if raw[cursor] == "\\":
                char, cursor = decode_apple_escape(
                    raw, cursor, filename="Localizable.strings"
                )
                decoded.append(char)
            else:
                decoded.append(raw[cursor])
                cursor += 1
        assert "".join(decoded) == entry.value, entry.key


def test_crlf_file_keeps_exact_spans_and_no_carriage_returns_in_values() -> None:
    text_file, doc = _parse(factory.strings_crlf())
    assert doc.had_crlf is True
    assert "\r\n" in text_file.text
    for entry in doc.entries:
        assert "\r" not in entry.value
        start, end = entry.value_span
        assert (
            text_file.text[start:end].endswith("\\nLine two\\ttabbed")
            or entry.key != "Multi-line"
        )


def test_utf16_with_bom_is_decoded_and_reported() -> None:
    text_file, doc = _parse(factory.strings_utf16())
    assert text_file.codec == "utf-16-le"
    assert text_file.had_bom is True
    assert len(doc.entries) == 10
    assert doc.warnings == []
    # Re-encoding with the detected codec reproduces the uploaded bytes exactly (the
    # byte-identical no-op guarantee and the changed-export encoder both rely on this).
    assert text_file.encode(text_file.text) == factory.strings_utf16()


def test_utf8_bom_is_preserved_in_the_decoded_text_and_on_re_encode() -> None:
    text_file, doc = _parse(factory.strings_bom_utf8())
    assert text_file.had_bom is True
    assert text_file.codec == "utf-8"
    assert len(doc.entries) == 10
    assert text_file.encode(text_file.text) == factory.strings_bom_utf8()


def test_unquoted_entries_are_read_and_reported() -> None:
    _, doc = _parse(factory.strings_unquoted())
    assert [(entry.key, entry.value, entry.value_quoted) for entry in doc.entries] == [
        ("KeyOne", "ValueOne", False),
        ("KeyTwo", "Value Two", True),
    ]
    assert [warning["code"] for warning in doc.warnings] == [
        "apple.strings_unquoted_values"
    ]


def test_empty_values_are_kept_as_entries_not_invented_as_text() -> None:
    _, doc = _parse(factory.strings_empty_value())
    assert [(entry.key, entry.value) for entry in doc.entries] == [
        ("Blank", ""),
        ("Body", "Body text"),
    ]


def test_duplicate_keys_are_refused_with_line_numbers_only() -> None:
    with pytest.raises(CatDomainError) as excinfo:
        _parse(factory.strings_duplicate_key())
    error = excinfo.value
    assert error.code is DiagnosticErrorCode.APPLE_STRINGS_DUPLICATE_KEY
    assert error.diagnostics["reason"] == "duplicate_key"
    assert error.diagnostics["duplicate_count"] == 1
    assert error.diagnostics["duplicates"] == [{"first_line": 1, "duplicate_line": 2}]
    # Duplicate examples describe positions, never the duplicated text.
    assert "Hello" not in str(error.diagnostics)


@pytest.mark.parametrize(
    ("payload", "code", "reason"),
    [
        (
            factory.strings_missing_semicolon(),
            DiagnosticErrorCode.APPLE_STRINGS_MALFORMED,
            "missing_semicolon",
        ),
        (
            factory.strings_malformed_escape(),
            DiagnosticErrorCode.APPLE_STRINGS_MALFORMED_ESCAPE,
            "dangling_backslash",
        ),
        (
            factory.strings_bad_unicode_escape(),
            DiagnosticErrorCode.APPLE_STRINGS_MALFORMED_ESCAPE,
            "invalid_unicode_escape",
        ),
        (
            factory.strings_high_octal_escape(),
            DiagnosticErrorCode.APPLE_STRINGS_MALFORMED_ESCAPE,
            "nextstep_high_octal_unsupported",
        ),
        (
            b'"Key" = "unterminated;\n',
            DiagnosticErrorCode.APPLE_STRINGS_MALFORMED,
            "unterminated_string",
        ),
        (
            b"/* open comment\n",
            DiagnosticErrorCode.APPLE_STRINGS_MALFORMED,
            "unterminated_comment",
        ),
        (b'"Key";\n', DiagnosticErrorCode.APPLE_STRINGS_MALFORMED, "missing_equals"),
    ],
)
def test_malformed_syntax_is_refused_with_a_specific_reason(
    payload: bytes, code: DiagnosticErrorCode, reason: str
) -> None:
    with pytest.raises(CatDomainError) as excinfo:
        _parse(payload)
    assert excinfo.value.code is code
    assert excinfo.value.diagnostics["reason"] == reason


def test_a_table_without_entries_is_refused() -> None:
    with pytest.raises(CatDomainError) as excinfo:
        _parse(factory.strings_no_entries())
    assert excinfo.value.code is DiagnosticErrorCode.APPLE_STRINGS_UNSUPPORTED_STRUCTURE
    assert excinfo.value.diagnostics["reason"] == "no_entries"


def test_the_xml_property_list_spelling_is_refused_with_a_conversion_hint() -> None:
    assert is_xml_plist_strings(factory.strings_xml_plist().decode("utf-8")) is True
    with pytest.raises(CatDomainError) as excinfo:
        _parse(factory.strings_xml_plist())
    assert excinfo.value.code is DiagnosticErrorCode.APPLE_STRINGS_UNSUPPORTED_STRUCTURE
    assert excinfo.value.diagnostics["reason"] == "xml_plist_strings"
    assert "plutil -convert strings" in (excinfo.value.recovery_hint or "")


def test_binary_plists_are_refused_before_any_decoding() -> None:
    with pytest.raises(CatDomainError) as excinfo:
        load_apple_document(
            b"bplist00\x00\x01\x02nonsense",
            "Localizable.strings",
            fmt="apple_strings",
            settings=Settings(
                database_url="sqlite:///unused.db",
                storage_root="unused",
                environment="test",
            ),
        )
    assert excinfo.value.code is DiagnosticErrorCode.APPLE_STRINGS_UNSUPPORTED_STRUCTURE
    assert excinfo.value.diagnostics["reason"] == "binary_plist_strings"
    assert "plutil -convert strings" in (excinfo.value.recovery_hint or "")


def test_entry_ceiling_is_enforced() -> None:
    with pytest.raises(CatDomainError) as excinfo:
        _parse(factory.strings_basic(), max_units=3)
    assert excinfo.value.code is DiagnosticErrorCode.APPLE_LIMIT_EXCEEDED
    assert excinfo.value.diagnostics["reason"] == "unit_limit_exceeded"


def test_utf32_and_bomless_utf16_are_refused_rather_than_guessed() -> None:
    with pytest.raises(CatDomainError) as excinfo:
        decode_apple_text(
            b"\xff\xfe\x00\x00" + factory.strings_basic().decode().encode("utf-32-le"),
            "Localizable.strings",
            max_bytes=8 * 1024 * 1024,
        )
    assert excinfo.value.code is DiagnosticErrorCode.APPLE_UNSUPPORTED_ENCODING
    assert excinfo.value.diagnostics["reason"] == "utf32_unsupported"

    with pytest.raises(CatDomainError) as excinfo:
        decode_apple_text(
            factory.strings_basic().decode().encode("utf-16-le"),
            "Localizable.strings",
            max_bytes=8 * 1024 * 1024,
        )
    assert excinfo.value.diagnostics["reason"] == "utf16_without_bom"


def test_escaping_round_trips_every_documented_escape() -> None:
    value = 'Tab\tNewline\nQuote"Backslash\\CR\rBell\x07Unit\x1fEnd'
    encoded = encode_strings_value(value)
    decoded: list[str] = []
    cursor = 0
    while cursor < len(encoded):
        if encoded[cursor] == "\\":
            char, cursor = decode_apple_escape(
                encoded, cursor, filename="Localizable.strings"
            )
            decoded.append(char)
        else:
            decoded.append(encoded[cursor])
            cursor += 1
    assert "".join(decoded) == value
    # Double quotes and backslashes are escaped; non-ASCII prose is written literally.
    assert '\\"' in encoded and "\\\\" in encoded
    assert encode_strings_value(factory.RTL_TEXT) == factory.RTL_TEXT


def test_octal_escapes_in_the_ascii_range_are_decoded() -> None:
    payload = b'"Bell" = "\\007";\n"Letter" = "\\101\\102";\n'
    _, doc = _parse(payload)
    assert [entry.value for entry in doc.entries] == ["\x07", "AB"]


def test_the_structural_probe_does_not_claim_generic_text_or_json() -> None:
    assert looks_like_strings_text(factory.strings_basic().decode("utf-8")) is True
    assert (
        looks_like_strings_text(factory.catalog_bytes(factory.catalog_basic()).decode())
        is False
    )
    assert looks_like_strings_text("just prose without any entry") is False
    assert looks_like_strings_text('<?xml version="1.0"?><plist/>') is False
