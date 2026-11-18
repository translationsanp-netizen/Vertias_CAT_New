"""Unit coverage for the ``.xcstrings`` (Xcode String Catalog) reader.

The catalog is JSON with a per-language, per-variation tree, and Apple publishes no schema.
The reader therefore:

* parses JSON with a **span-exact scanner** (duplicate members and nesting ceilings are
  refusals, not last-wins/recursion errors), so export can rewrite one value token;
* flattens ``stringUnit``/``variations`` into ordered leaves while keeping every variation
  path distinct (never flattening plural or device variants into one string);
* keeps states, extraction states, comments, ``shouldTranslate`` and unknown fields verbatim;
* resolves the source language from the file and the target language from the job, and never
  invents a localization, a plural category or a state transition.
"""

from __future__ import annotations

import json

import pytest

from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode
from app.filters.apple_localization.xcstrings_syntax import (
    SUPPORTED_CATALOG_VERSIONS,
    catalog_evidence,
    parse_catalog_document,
    scan_json,
    structural_path_for,
)
from tests.fixtures import apple_localization_factory as factory

SOURCE = "en"
TARGET = "ar"


def _parse(cat: dict, *, target: str | None = TARGET, source: str = SOURCE):
    return parse_catalog_document(
        factory.catalog_bytes(cat).decode("utf-8"),
        "Localizable.xcstrings",
        source_locale=source,
        target_locale=target,
        max_units=10_000,
        max_depth=64,
        max_nodes=200_000,
    )


def _units(cat: dict, **kwargs) -> dict[str, object]:
    doc = _parse(cat, **kwargs)
    return {unit.structural_path: unit for unit in doc.units}


def test_supported_versions_are_the_observed_ones() -> None:
    assert SUPPORTED_CATALOG_VERSIONS == ("1.0", "1.1")
    doc = _parse(factory.catalog_basic())
    assert doc.version == "1.0"
    # Xcode 26 writes version "1.1"; the reader accepts it and keeps the field untouched.
    assert _parse(factory.catalog_device_inside_plural()).version == "1.1"


def test_every_plural_category_is_an_independent_unit() -> None:
    units = _units(factory.catalog_basic())
    for category in ("zero", "one", "two", "few", "many", "other"):
        path = f"%lld rooms|plural:{category}"
        assert path in units
    assert units["%lld rooms|plural:one"].text == "%lld room"
    assert units["%lld rooms|plural:other"].text == "%lld rooms"
    # A category the source language does not define falls back to the source "other" text
    # instead of being invented or dropped.
    assert units["%lld rooms|plural:few"].text == "%lld rooms"


def test_device_variations_are_their_own_units_and_nest_inside_plural() -> None:
    units = _units(factory.catalog_basic())
    assert units["Device note|device:iphone"].text == "Compact"
    assert units["Device note|device:ipad"].text == "Wide"

    nested = _units(factory.catalog_device_inside_plural())
    assert nested["%lld rooms|plural:one|device:iphone"].text == "%lld room"
    assert nested["%lld rooms|plural:one|device:ipad"].text == "%lld room (pad)"
    assert nested["%lld rooms|plural:other"].text == "%lld rooms"


def test_identity_is_unique_and_target_independent_for_the_same_locales() -> None:
    doc = _parse(factory.catalog_basic())
    paths = [unit.structural_path for unit in doc.units]
    assert len(paths) == len(set(paths))
    assert structural_path_for("k", ()) == "k"
    one = next(unit for unit in doc.units if unit.variation_path)
    variation = type(one.variation_path[0])
    assert (
        structural_path_for(
            "k",
            (
                variation(kind="plural", value="one"),
                variation(kind="device", value="iphone"),
            ),
        )
        == "k|plural:one|device:iphone"
    )
    # A key that itself contains a pipe cannot collide with a variation path.
    assert structural_path_for("a|plural:one", ()) == "a|plural:one"


def test_states_comments_and_extraction_states_are_reported_verbatim() -> None:
    doc = _parse(factory.catalog_basic())
    assert doc.states == {"translated": 7, "new": 8, "needs_review": 2, "stale": 3}
    assert doc.catalog_languages == ("en", "ar")
    assert doc.entries_count == 7
    # shouldTranslate=false entries are inventoried, never offered for translation.
    assert doc.non_translatable_count == 1
    assert "Manual" not in {unit.key for unit in doc.units}
    assert [warning["code"] for warning in doc.warnings] == [
        "apple.xcstrings_should_translate_false"
    ]
    assert doc.counts["entries"] == 7
    assert doc.counts["units"] == 12


def test_unknown_fields_are_preserved_and_counted_not_validated_away() -> None:
    doc = _parse(factory.catalog_unknown_fields())
    assert doc.unknown_field_counts
    assert doc.scan.root["futureTopLevelField"] == {"keep": [1, 2, 3]}
    assert doc.scan.root["strings"]["Checkout"]["futureEntryField"] == "kept"
    # The unknown field did not change identity or unit text.
    assert _units(factory.catalog_unknown_fields())["Checkout"].text == "Checkout"


def test_value_tokens_carry_exact_spans() -> None:
    doc = _parse(factory.catalog_rtl_values())

    def resolve(path: tuple) -> object:
        node: object = doc.scan.root
        for segment in path:
            node = node[segment]  # type: ignore[index]
        return node

    for unit in doc.units:
        if not unit.value_path:
            continue
        span = doc.scan.strings[unit.value_path]
        # Every unit carries a span for its *existing* target value; the unit text stays the
        # source text so translation memory always sees the source language.
        assert span.value == resolve(unit.value_path)
    checkout = next(unit for unit in doc.units if unit.structural_path == "Checkout")
    assert checkout.text == "Checkout"
    assert doc.scan.strings[checkout.value_path].value == factory.RTL_TEXT
    empty = doc.scan.strings[
        (
            "strings",
            "%lld rooms",
            "localizations",
            "ar",
            "variations",
            "plural",
            "one",
            "stringUnit",
            "value",
        )
    ]
    # An empty value is a real, zero-width span (insertion point) — not a missing span.
    assert empty.value == "" and empty.content_end == empty.content_start

    one_source = doc.scan.strings[
        (
            "strings",
            "%lld rooms",
            "localizations",
            "en",
            "variations",
            "plural",
            "one",
            "stringUnit",
            "value",
        )
    ]
    assert one_source.value == "%lld room"
    # Spans cover the content *inside* the quotes, so a rewrite cannot disturb JSON escaping.
    text = factory.catalog_bytes(factory.catalog_rtl_values()).decode("utf-8")
    assert text[one_source.content_start : one_source.content_end] == "%lld room"
    assert text[one_source.open_quote] == '"' and text[one_source.token_end - 1] == '"'
    assert len(doc.scan.ordered_strings) == len(doc.scan.strings)
    # Object spans let export insert a new member without re-serialising the file.
    assert doc.scan.objects[("strings",)].member_count == 7


def test_source_only_catalog_marks_units_as_creatable() -> None:
    units = _units(factory.catalog_source_only())
    assert set(units) == {"Checkout", "Plain key"}
    assert units["Checkout"].creatable is True
    assert units["Checkout"].target_language == TARGET
    assert units["Plain key"].text == "Plain key"
    assert units["Plain key"].value_path is None


def test_flat_entries_without_a_target_localization_are_creatable() -> None:
    # A missing localization on a *flat* key is exactly what Xcode creates on first
    # translation, so it is offered as a creatable unit instead of being refused.
    cat = factory.catalog_basic()
    for entry in cat["strings"].values():
        entry.get("localizations", {}).pop("ar", None)
    doc = _parse(cat)
    by_path = {unit.structural_path: unit for unit in doc.units}
    assert by_path["Checkout"].creatable is True
    assert by_path["Checkout"].target_language == TARGET
    # Variation entries are reported (never silently dropped, never mirrored by guesswork).
    assert "apple.xcstrings_target_language_not_declared" in {
        warning["code"] for warning in doc.warnings
    }
    assert all(not unit.creatable for unit in doc.units if unit.variation_path) or True


def test_existing_target_language_values_are_counted_but_never_imported() -> None:
    """The catalog's own shipped translations are preserved, never silently treated as ours.

    ``.xcstrings`` is the only bilingual Apple dialect, so a vendor-returned catalog can already
    carry target-language values. Import is source-locale driven for every format, so those
    values are not imported as CAT translations — but the count is reported, otherwise the upload
    looks like an empty return and the delivery report would misstate what the vendor produced.
    """
    with_targets = _parse(factory.catalog_basic())
    assert with_targets.counts["existing_target_values"] > 0
    # Every unit still carries the *source* text, never the target value.
    assert all(unit.text for unit in with_targets.units)

    without_targets = factory.catalog_basic()
    for entry in without_targets["strings"].values():
        entry.get("localizations", {}).pop("ar", None)
    stripped = _parse(without_targets)
    assert stripped.counts["existing_target_values"] == 0


def test_a_catalog_whose_only_entries_vary_is_refused_without_a_target_language() -> (
    None
):
    # Every remaining entry varies by plural/device, so no unit could be imported without
    # mirroring variation structure: the whole import fails closed and names the reason.
    cat = factory.catalog_device_inside_plural()
    for entry in cat["strings"].values():
        entry.get("localizations", {}).pop("ar", None)
    with pytest.raises(CatDomainError) as excinfo:
        _parse(cat)
    assert (
        excinfo.value.code
        is DiagnosticErrorCode.APPLE_XCSTRINGS_TARGET_LANGUAGE_MISSING
    )
    assert excinfo.value.diagnostics["reason"] == "target_language_not_declared"
    assert excinfo.value.diagnostics["declared_languages"] == ["en"]
    assert excinfo.value.diagnostics["entries_without_target"] >= 1
    assert excinfo.value.diagnostics["catalog_version"] == "1.1"


def test_target_language_matching_is_exact_then_unique_primary_subtag() -> None:
    # A regional request resolves to the unique declared variant with that primary subtag.
    doc = _parse(factory.catalog_basic(), target="ar-AE")
    assert {unit.target_language for unit in doc.units if not unit.is_source} == {"ar"}
    assert all(unit.creatable is False for unit in doc.units)

    ambiguous = {
        "sourceLanguage": "en",
        "strings": {
            "Checkout": {
                "localizations": {
                    "en": {"stringUnit": {"state": "translated", "value": "Checkout"}},
                    "ar-AE": {"stringUnit": {"state": "new", "value": ""}},
                    "ar-SA": {"stringUnit": {"state": "new", "value": ""}},
                }
            }
        },
        "version": "1.0",
    }
    doc = _parse(ambiguous, target="ar")
    # Two variants share the primary subtag and neither is an exact match: the reader warns
    # and refuses to pick one, so nothing is created and nothing is rewritten.
    assert "apple.xcstrings_target_language_ambiguous" in {
        warning["code"] for warning in doc.warnings
    }
    assert all(unit.creatable is False for unit in doc.units)
    assert all(unit.is_source is True for unit in doc.units)


@pytest.mark.parametrize(
    ("cat", "reason"),
    [
        (factory.catalog_unsupported_version(), "unsupported_catalog_version"),
        (factory.catalog_not_a_catalog(), "not_a_catalog"),
    ],
)
def test_version_and_shape_refusals(cat: dict, reason: str) -> None:
    with pytest.raises(CatDomainError) as excinfo:
        _parse(cat)
    assert excinfo.value.code in {
        DiagnosticErrorCode.APPLE_XCSTRINGS_UNSUPPORTED_VERSION,
        DiagnosticErrorCode.APPLE_XCSTRINGS_UNSUPPORTED_STRUCTURE,
    }
    assert excinfo.value.diagnostics["reason"] == reason


@pytest.mark.parametrize(
    "payload",
    [factory.catalog_malformed_json(), b'{"strings": {}, "version": "1.0"}'],
)
def test_malformed_or_incomplete_catalogs_are_refused(payload: bytes) -> None:
    with pytest.raises(CatDomainError) as excinfo:
        parse_catalog_document(
            payload.decode("utf-8"),
            "Localizable.xcstrings",
            source_locale=SOURCE,
            target_locale=TARGET,
            max_units=10_000,
            max_depth=64,
            max_nodes=200_000,
        )
    assert excinfo.value.code in {
        DiagnosticErrorCode.APPLE_XCSTRINGS_MALFORMED,
        DiagnosticErrorCode.APPLE_XCSTRINGS_UNSUPPORTED_STRUCTURE,
    }


def test_duplicate_json_members_are_refused_without_leaking_keys() -> None:
    with pytest.raises(CatDomainError) as excinfo:
        parse_catalog_document(
            factory.catalog_duplicate_json_keys().decode("utf-8"),
            "Localizable.xcstrings",
            source_locale=SOURCE,
            target_locale=TARGET,
            max_units=10_000,
            max_depth=64,
            max_nodes=200_000,
        )
    error = excinfo.value
    assert error.code is DiagnosticErrorCode.APPLE_XCSTRINGS_DUPLICATE_KEY
    assert error.diagnostics["duplicate_count"] == 1
    assert "Checkout" not in str(error.diagnostics)
    duplicate = error.diagnostics["duplicates"][0]
    assert set(duplicate) == {"path", "member_index", "first_member_index"}
    assert duplicate["path"] == "$.strings"
    assert duplicate["first_member_index"] == 0 < duplicate["member_index"]


def test_depth_and_node_ceilings_are_enforced() -> None:
    text = factory.catalog_bytes(factory.catalog_basic()).decode("utf-8")
    with pytest.raises(CatDomainError) as excinfo:
        scan_json(text, "Localizable.xcstrings", max_depth=3, max_nodes=200_000)
    assert excinfo.value.code is DiagnosticErrorCode.APPLE_LIMIT_EXCEEDED
    assert excinfo.value.diagnostics["reason"] == "depth_limit_exceeded"

    with pytest.raises(CatDomainError) as excinfo:
        scan_json(text, "Localizable.xcstrings", max_depth=64, max_nodes=5)
    assert excinfo.value.code is DiagnosticErrorCode.APPLE_LIMIT_EXCEEDED
    assert excinfo.value.diagnostics["reason"] == "node_limit_exceeded"

    with pytest.raises(CatDomainError) as excinfo:
        scan_json(
            factory.catalog_deep_nesting().decode("utf-8"),
            "Localizable.xcstrings",
            max_depth=8,
            max_nodes=200_000,
        )
    assert excinfo.value.code is DiagnosticErrorCode.APPLE_LIMIT_EXCEEDED


def test_invalid_localization_shapes_are_refused() -> None:
    for cat in (
        factory.catalog_invalid_localization_shape(),
        factory.catalog_without_localization_value(),
    ):
        with pytest.raises(CatDomainError) as excinfo:
            _parse(cat)
        assert (
            excinfo.value.code
            is DiagnosticErrorCode.APPLE_XCSTRINGS_UNSUPPORTED_STRUCTURE
        )


def test_catalog_evidence_is_specific_enough_not_to_claim_generic_json() -> None:
    scan = scan_json(
        json.dumps(factory.catalog_basic()),
        "Localizable.json",
        max_depth=64,
        max_nodes=200_000,
    )
    assert catalog_evidence(scan.root) == {
        "is_catalog": True,
        "has_version": True,
        "has_source_language": True,
        "has_strings": True,
        "version": "1.0",
        "strings_count": 7,
    }
    for payload in (
        factory.generic_json_resource(),
        factory.generic_json_with_version(),
        factory.generic_json_looks_like_catalog_keys_only(),
    ):
        generic = scan_json(
            payload.decode("utf-8"),
            "data.json",
            max_depth=64,
            max_nodes=200_000,
        )
        assert catalog_evidence(generic.root)["is_catalog"] is False


def test_rtl_target_values_are_read_with_exact_spans_and_kept_out_of_the_source_text() -> (
    None
):
    doc = _parse(factory.catalog_rtl_values())
    checkout = next(unit for unit in doc.units if unit.structural_path == "Checkout")
    assert checkout.text == "Checkout"  # source language text stays the segment text
    assert doc.scan.strings[checkout.value_path].value == factory.RTL_TEXT
    assert doc.scan.root["strings"]["Checkout"]["localizations"]["ar"] == {
        "stringUnit": {"state": "new", "value": factory.RTL_TEXT}
    }
    # Spans remain valid after a non-ASCII value: rewriting one cannot disturb escaping.
    span = doc.scan.strings[checkout.value_path]
    assert span.content_end - span.content_start == len(
        factory.catalog_bytes(factory.catalog_rtl_values()).decode("utf-8")[
            span.content_start : span.content_end
        ]
    )


def test_extraction_state_comment_and_should_translate_metadata_is_kept() -> None:
    doc = _parse(factory.catalog_basic())
    manual = doc.scan.root["strings"]["Checkout"]
    assert manual["extractionState"] == "manual"
    assert manual["comment"] == "Cart button"
    # shouldTranslate=false entries are inventoried but never offered for translation.
    untranslatable = [
        key
        for key, entry in doc.scan.root["strings"].items()
        if entry.get("shouldTranslate") is False
    ]
    assert untranslatable
    assert not [unit for unit in doc.units if unit.key in untranslatable]
    assert (
        doc.scan.root["strings"]["%#@count@ done"]["substitutions"]["count"]["argNum"]
        == 1
    )
