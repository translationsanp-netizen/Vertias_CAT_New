"""Unit coverage for Apple Foundation format-specifier protection.

Apple's grammar is IEEE printf *as implemented by* ``CFStringCreateWithFormat`` plus the
Apple-only additions (positional ``%1$@``, ``%@``, ``%D/%U/%O``, ``%F``, ``%a/%A``). It is
not a generic ``%s`` regex, not Java ``Formatter`` and not ICU MessageFormat, so these tests
pin the accepted spellings, the atomic tokens, the literal-percent policy and the
token-multiset contract used at export.
"""

from __future__ import annotations

import pytest

from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode
from app.filters.apple_localization.placeholders import (
    FOUNDATION_CONVERSIONS,
    assert_no_raw_percent,
    scan_foundation_tokens,
    verify_translation_tokens,
)


def _scan(
    text: str, *, allow_plural_variables: bool = False, known: set[str] | None = None
):
    return scan_foundation_tokens(
        text,
        filename="Localizable.strings",
        location="entry #1",
        allow_plural_variables=allow_plural_variables,
        known_variables=known,
    )


def _raws(scan) -> list[str]:
    return [token.raw for token in scan.tokens]


def test_conversions_become_atomic_placeholder_tokens() -> None:
    scan = _scan("Checkout %@")
    assert scan.tagged_text == "Checkout <ph0/>"
    assert _raws(scan) == ["%@"]
    assert scan.tokens[0].kind == "format"
    spec = scan.registry["ph0"]
    assert spec.kind == "placeholder"
    assert spec.protected_text == "%@"
    assert spec.native_ref == {"kind": "format", "raw": "%@", "token_key": "%@"}


def test_positional_and_long_integer_forms_are_protected_whole() -> None:
    scan = _scan("%1$@ sent %2$d files at %3$ld")
    assert _raws(scan) == ["%1$@", "%2$d", "%3$ld"]
    assert scan.tagged_text == "<ph0/> sent <ph1/> files at <ph2/>"


@pytest.mark.parametrize(
    "specifier",
    [
        "%-10.2f",
        "%+.3e",
        "%- 5d",
        "%#08x",
        "%'lu",
        "%02.1f",
        "%*d",
        "%.*f",
        "%lld",
        "%zd",
        "%td",
        "%jd",
        "%hhd",
        "%qd",
        "%Lf",
        "%.2F",
    ],
)
def test_flags_width_precision_and_length_modifiers_stay_inside_the_token(
    specifier: str,
) -> None:
    scan = _scan(f"value {specifier}")
    assert _raws(scan) == [specifier]
    assert scan.tagged_text.count("<ph0/>") == 1


@pytest.mark.parametrize(
    "specifier",
    [
        "%@",
        "%d",
        "%D",
        "%i",
        "%u",
        "%U",
        "%o",
        "%O",
        "%x",
        "%X",
        "%f",
        "%F",
        "%e",
        "%E",
    ],
)
def test_every_documented_apple_conversion_is_accepted(specifier: str) -> None:
    assert specifier[-1] in FOUNDATION_CONVERSIONS
    assert _raws(_scan(f"x {specifier}")) == [specifier]


def test_apple_only_conversions_that_java_rejects_are_not_aliased() -> None:
    # %D/%U/%O are Apple long-integer aliases, not ISO C conversions; %F is valid for Apple
    # (Java only defines %f). Each must survive as its own opaque token, never rewritten.
    scan = _scan("%D %U %O %F %a %A %p")
    assert _raws(scan) == ["%D", "%U", "%O", "%F", "%a", "%A", "%p"]


def test_percent_percent_is_a_protected_literal_and_not_a_literal_percent() -> None:
    scan = _scan("Progress %d%% complete")
    assert _raws(scan) == ["%d", "%%"]
    assert scan.literal_percent_count == 0
    assert scan.tagged_text == "Progress <ph0/><ph1/> complete"


def test_a_percent_that_cannot_open_a_conversion_is_protected_literal_text() -> None:
    scan = _scan("50% off, 100 % done, %")
    assert scan.literal_percent_count == 3
    assert all(token.kind == "literal_percent" for token in scan.tokens)
    # Non-letter look-alikes are prose, not broken conversions.
    assert scan.tagged_text == "50<ph0/> off, 100 <ph1/> done, <ph2/>"


@pytest.mark.parametrize("specifier", ["%q", "%b", "%n", "%Y", "%1$q", "%-q"])
def test_a_letter_that_is_not_an_apple_conversion_is_refused(specifier: str) -> None:
    # %n/%b are Java-only; %q/%Y are simply not Foundation conversions. Refusing is honest:
    # CFString would not format them the way the author expects.
    with pytest.raises(CatDomainError) as excinfo:
        _scan(f"value {specifier}")
    assert excinfo.value.code is DiagnosticErrorCode.APPLE_MALFORMED_PLACEHOLDER
    assert excinfo.value.diagnostics["reason"] == "unknown_conversion"
    assert excinfo.value.diagnostics["location"] == "entry #1"


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("value %l@", "length_modifier_not_allowed"),
        ("value %l@%s", "length_modifier_not_allowed"),
        ("value %1234$@", "argument_index_too_long"),
        ("value %9999999d", "width_too_long"),
        ("value %.9999999f", "precision_too_long"),
    ],
)
def test_structurally_impossible_placeholders_are_refused(
    text: str, reason: str
) -> None:
    with pytest.raises(CatDomainError) as excinfo:
        _scan(text)
    assert excinfo.value.code is DiagnosticErrorCode.APPLE_MALFORMED_PLACEHOLDER
    assert excinfo.value.diagnostics["reason"] == reason


def test_plural_variable_references_are_atomic_tokens() -> None:
    scan = _scan(
        "%#@rooms@ booked for %1$@",
        allow_plural_variables=True,
        known={"rooms"},
    )
    assert [(token.raw, token.kind) for token in scan.tokens] == [
        ("%#@rooms@", "plural_variable"),
        ("%1$@", "format"),
    ]
    assert scan.tagged_text == "<ph0/> booked for <ph1/>"


def test_plural_variable_reference_must_resolve_to_a_declared_variable() -> None:
    with pytest.raises(CatDomainError) as excinfo:
        _scan("%#@ghost@ booked", allow_plural_variables=True, known={"rooms"})
    assert (
        excinfo.value.code is DiagnosticErrorCode.APPLE_STRINGSDICT_UNKNOWN_VARIABLE_REF
    )
    assert excinfo.value.diagnostics["variable"] == "ghost"


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("%#@rooms booked", "unterminated_plural_variable"),
        ("%#@9bad@ booked", "invalid_plural_variable_name"),
        ("%#@@ booked", "invalid_plural_variable_name"),
    ],
)
def test_malformed_plural_variable_references_are_refused(
    text: str, reason: str
) -> None:
    with pytest.raises(CatDomainError) as excinfo:
        _scan(text, allow_plural_variables=True)
    assert excinfo.value.code is DiagnosticErrorCode.APPLE_MALFORMED_PLACEHOLDER
    assert excinfo.value.diagnostics["reason"] == reason


def test_plural_variable_syntax_in_a_plain_strings_value_is_not_a_variable_reference() -> (
    None
):
    # A plain .strings value is not a stringsdict format string, so '%#@rooms@' is not read as
    # a variable reference. '%#@' is nonetheless a syntactically valid Foundation conversion
    # ('#' flag + '%@'), so the tokenisation protects exactly those three characters and
    # leaves the identifier as ordinary prose rather than inventing a variable.
    scan = _scan("%#@rooms@ booked")
    assert _raws(scan) == ["%#@"]
    assert scan.tagged_text == "<ph0/>rooms@ booked"
    assert scan.literal_percent_count == 0


def test_translation_may_reorder_positional_placeholders() -> None:
    source = _scan("%1$@ sent %2$d files")
    verified = verify_translation_tokens(
        source_scan=source,
        translated_plain="<ph1/> ملفات أرسلها <ph0/>".replace("<ph1/>", "%2$d").replace(
            "<ph0/>", "%1$@"
        ),
        filename="Localizable.strings",
        location="entry #1",
    )
    assert sorted(_raws(verified)) == ["%1$@", "%2$d"]


@pytest.mark.parametrize(
    ("translated", "missing", "extra"),
    [
        ("أرسل الملفات", ["format:%1$@", "format:%2$d"], []),
        ("%1$@ أرسل %2$d ملفات %2$d", [], ["format:%2$d"]),
        ("%1$d أرسل %2$d ملفات", ["format:%1$@"], ["format:%1$d"]),
        ("%1$@ أرسل الملفات", ["format:%2$d"], []),
    ],
)
def test_deletion_duplication_and_editing_of_tokens_are_refused(
    translated: str, missing: list[str], extra: list[str]
) -> None:
    source = _scan("%1$@ sent %2$d files")
    with pytest.raises(CatDomainError) as excinfo:
        verify_translation_tokens(
            source_scan=source,
            translated_plain=translated,
            filename="Localizable.strings",
            location="entry #1",
        )
    assert excinfo.value.code is DiagnosticErrorCode.APPLE_PLACEHOLDER_MISMATCH
    assert excinfo.value.diagnostics["missing_tokens"] == missing
    assert excinfo.value.diagnostics["unexpected_tokens"] == extra
    assert excinfo.value.diagnostics["source_token_count"] == 2


def test_literal_percent_tokens_are_part_of_the_export_contract() -> None:
    source = _scan("50% off")
    # The translator may move the literal percent, but cannot drop or duplicate it.
    verify_translation_tokens(
        source_scan=source,
        translated_plain="خصم 50%",
        filename="Localizable.strings",
        location="entry #1",
    )
    for bad in ("خصم 50", "خصم 50%%", "خصم 50% % off"):
        with pytest.raises(CatDomainError) as excinfo:
            verify_translation_tokens(
                source_scan=source,
                translated_plain=bad,
                filename="Localizable.strings",
                location="entry #1",
            )
        assert excinfo.value.code is DiagnosticErrorCode.APPLE_PLACEHOLDER_MISMATCH


def test_a_typed_percent_in_translated_prose_is_refused() -> None:
    assert_no_raw_percent(text="إتمام الطلب", filename="f.strings", location="entry #2")
    with pytest.raises(CatDomainError) as excinfo:
        assert_no_raw_percent(
            text="100% خصم", filename="f.strings", location="entry #2"
        )
    assert excinfo.value.code is DiagnosticErrorCode.APPLE_PLACEHOLDER_MISMATCH
    assert excinfo.value.diagnostics["reason"] == "raw_percent_in_translation"


def test_diagnostics_carry_a_structural_location_not_the_value_text() -> None:
    with pytest.raises(CatDomainError) as excinfo:
        _scan("Confidential customer name %q")
    rendered = str(excinfo.value) + str(excinfo.value.diagnostics)
    assert "Confidential" not in rendered
    assert excinfo.value.diagnostics["location"] == "entry #1"
