"""Phrase/Memsource MXLIFF **export-side target-language integrity**.

The parser already declines to carry over shipped ``<target>`` text when a file's declared
``target-language`` does not match the project. This suite covers the other half of the contract:
an export must never *write* translations into a document that declares a different language, and
must not do so on the byte-identical no-op path either.

The authoritative export locale is the project/source-file-version target locale that
``export_document_native`` passes down through ``reconstruct_document_package`` — never the
filename and never the document's own declaration. Language integrity
(``app/filters/mxliff/language.py``) runs *before* any modification, so a refused export cannot
have touched the document.

All fixtures are synthetic (``tests/fixtures/mxliff_factory.py``). No live Phrase account, no Phrase
API and no staging system is involved.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from app.config import Settings
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode
from app.domain.identifiers import canonicalize_bcp47
from app.filters.base import NodeExportInput
from app.filters.mxliff.language import (
    BCP47_INVALID_SYNTAX,
    BCP47_UNSUPPORTED_FORM,
    BCP47_UNUSABLE_TARGET,
    BCP47_VALID,
    check_bcp47_tag,
    classify_bcp47_tag,
    declared_file_languages,
    is_usable_target_language_tag,
)
from app.filters.registry import (
    parse_document_package,
    reconstruct_document_package,
)
from app.main import create_app
from fastapi.testclient import TestClient
from lxml import etree
from tests.fixtures.mqxliff_factory import basic_mqxliff
from tests.fixtures.mxliff_factory import (
    XLIFF_NS,
    basic_mxliff,
    invalid_target_language_mxliff,
    missing_target_language_mxliff,
    mixed_language_files_mxliff,
    multifile_mxliff,
    target_language_mismatch_mxliff,
)
from tests.fixtures.sdlxliff_factory import basic_sdlxliff
from tests.fixtures.xliff2_factory import basic_xliff2
from tests.fixtures.xliff_factory import basic_xliff

MX_MEDIA = "application/x-mxliff+xml"
IT_IT = "it-IT"


def _settings(tmp_path: Path, name: str = "mxliff_lang.db") -> Settings:
    return Settings(
        database_url=f"sqlite:///{(tmp_path / name).as_posix()}",
        storage_root=tmp_path / f"store_{name}",
        environment="test",
        render_worker_enabled=False,
    )


def _write(tmp_path: Path, payload: str | bytes, name: str = "fixture.mxliff") -> Path:
    path = tmp_path / name
    path.write_bytes(payload.encode("utf-8") if isinstance(payload, str) else payload)
    return path


def _parse(path: Path, settings: Settings, *, target: str | None = IT_IT):
    return parse_document_package(
        path,
        path.name,
        source_locale="en-US",
        target_locale=target,
        settings=settings,
    )


def _nodes(result, *, target_for: dict[str, str] | None = None) -> list[NodeExportInput]:
    """Export inputs for a parsed document; ``target_for`` maps a unit key to a translation."""
    out: list[NodeExportInput] = []
    for node in result.nodes:
        if not node.translatable or not node.segments:
            continue
        key = str(node.structural_path)
        text = (target_for or {}).get(key)
        segments = [
            (seg.ordinal_in_node, 1 if text else 0, seg.source_text, text or "")
            for seg in node.segments
        ]
        out.append(
            NodeExportInput(
                node_id=str(node.order_index),
                part_name=node.part_name,
                structural_path=node.structural_path,
                locator_json=node.locator_json,
                segments=segments,
                statuses=[("translated" if text else "untranslated")] * len(segments),
            )
        )
    return out


def _reconstruct(
    path: Path,
    nodes,
    settings: Settings,
    *,
    target_locale: str = IT_IT,
    name: str | None = None,
):
    """Export through the real registry entry point, exactly like ``export_document_native``."""
    return reconstruct_document_package(
        path,
        nodes,
        detected_format="mxliff",
        filename=name or path.name,
        target_locale=target_locale,
        settings=settings,
    )


@pytest.fixture()
def settings(tmp_path: Path) -> Settings:
    return _settings(tmp_path)


def _language_error(excinfo: pytest.ExceptionInfo[CatDomainError]) -> dict:
    error = excinfo.value
    assert error.code is DiagnosticErrorCode.MXLIFF_TARGET_LANGUAGE_MISMATCH
    assert error.http_status == 422
    assert error.recovery_hint
    return dict(error.diagnostics or {})


# ── 1. matching locales export successfully ──────────────────────────────


def test_matching_project_and_file_target_locale_exports_successfully(
    tmp_path: Path, settings: Settings
) -> None:
    path = _write(tmp_path, basic_mxliff())
    result = _parse(path, settings)
    nodes = _nodes(result, target_for={str(result.nodes[0].structural_path): "Segmento nuovo."})
    summary = _reconstruct(path, nodes, settings)

    assert summary.export_format == "mxliff"
    assert summary.validation_report["valid"] is True
    assert summary.validation_report["target_language_validated"] is True
    assert summary.validation_report["no_op_byte_identical"] is False
    assert summary.validation_report["segments_rewritten"] == 1
    languages = summary.validation_report["languages"]
    assert languages == [
        {
            "part": "SYNTHETIC_01.docx",
            "target_language": "it-it",
            "source_language": "en-us",
        }
    ]

    # The rewritten file still carries the translations.
    root = etree.fromstring(summary.output_bytes)
    targets = [
        "".join(el.itertext())
        for el in root.iter(f"{{{XLIFF_NS}}}target")
    ]
    assert "Segmento nuovo." in targets


def test_language_comparison_is_canonical_bcp47(tmp_path: Path, settings: Settings) -> None:
    """`IT_it`, `it-IT` and Phrase's lower-cased `it-it` are the same language."""
    assert canonicalize_bcp47("IT_it") == canonicalize_bcp47("it-IT") == canonicalize_bcp47("it-it")
    path = _write(tmp_path, basic_mxliff())
    for locale in ("it-IT", "IT_it", "it-it"):
        summary = _reconstruct(
            path, _nodes(_parse(path, settings)), settings, target_locale=locale
        )
        assert summary.validation_report["target_language_validated"] is True

    # Case and separator *style* are normalised; padding is not silently trimmed — an untrimmed
    # locale is a data defect and is refused as malformed (see §3c).
    with pytest.raises(CatDomainError) as excinfo:
        _reconstruct(path, [], settings, target_locale=" it-IT ")
    assert _language_error(excinfo)["reason"] == "export_target_locale_malformed"


# ── 2. mismatched locales fail closed (both paths) ───────────────────────


def test_mismatched_target_locale_fails_closed_on_changed_export(
    tmp_path: Path, settings: Settings
) -> None:
    path = _write(tmp_path, target_language_mismatch_mxliff())
    result = _parse(path, settings)
    nodes = _nodes(result, target_for={str(result.nodes[0].structural_path): "Uno nuovo."})
    before = path.read_bytes()

    with pytest.raises(CatDomainError) as excinfo:
        _reconstruct(path, nodes, settings)
    diagnostics = _language_error(excinfo)
    assert diagnostics["reason"] == "target_language_mismatch"
    assert diagnostics["export_target_locale"] == IT_IT
    assert diagnostics["canonical_export_target_locale"] == IT_IT
    assert diagnostics["mismatched_files"][0]["target_language"] == "fr-fr"
    assert "fr" in excinfo.value.message and "it-IT" in excinfo.value.message
    # Fail closed before touching anything.
    assert path.read_bytes() == before


def test_mismatched_target_locale_fails_closed_on_no_op_export(
    tmp_path: Path, settings: Settings
) -> None:
    """A no-op export must not bypass the gate: no nodes, mismatched declaration, still refused."""
    path = _write(tmp_path, target_language_mismatch_mxliff())
    with pytest.raises(CatDomainError) as excinfo:
        _reconstruct(path, [], settings)
    assert _language_error(excinfo)["reason"] == "target_language_mismatch"


def test_project_locale_mismatch_fails_closed_when_project_targets_other_language(
    tmp_path: Path, settings: Settings
) -> None:
    """A perfectly valid Italian file cannot be exported into a project targeting French."""
    path = _write(tmp_path, basic_mxliff())
    with pytest.raises(CatDomainError) as excinfo:
        _reconstruct(path, [], settings, target_locale="fr-FR")
    diagnostics = _language_error(excinfo)
    assert diagnostics["reason"] == "target_language_mismatch"
    assert diagnostics["canonical_export_target_locale"] == "fr-FR"


# ── 3. missing / invalid declarations fail closed ────────────────────────


def test_missing_target_language_fails_closed(tmp_path: Path, settings: Settings) -> None:
    path = _write(tmp_path, missing_target_language_mxliff())
    with pytest.raises(CatDomainError) as excinfo:
        _reconstruct(path, [], settings)
    diagnostics = _language_error(excinfo)
    assert diagnostics["reason"] == "target_language_missing"
    assert diagnostics["parts_missing_target_language"] == ["SYNTHETIC_01.docx"]
    assert "target-language" in excinfo.value.message


def test_invalid_target_language_fails_closed(tmp_path: Path, settings: Settings) -> None:
    path = _write(tmp_path, invalid_target_language_mxliff())
    with pytest.raises(CatDomainError) as excinfo:
        _reconstruct(path, [], settings)
    diagnostics = _language_error(excinfo)
    assert diagnostics["reason"] == "target_language_malformed"
    assert diagnostics["bcp47_class"] == BCP47_INVALID_SYNTAX
    rejected = diagnostics["rejected_target_languages"][0]
    assert rejected["target_language"] == "it IT!!"
    assert rejected["bcp47_violation"] == "internal_whitespace"


def test_missing_export_target_locale_fails_closed(tmp_path: Path, settings: Settings) -> None:
    """The authoritative locale is required; an empty one cannot establish the language."""
    path = _write(tmp_path, basic_mxliff())
    with pytest.raises(CatDomainError) as excinfo:
        _reconstruct(path, [], settings, target_locale="")
    assert _language_error(excinfo)["reason"] == "export_target_locale_missing"


def test_invalid_export_target_locale_fails_closed(tmp_path: Path, settings: Settings) -> None:
    path = _write(tmp_path, basic_mxliff())
    with pytest.raises(CatDomainError) as excinfo:
        _reconstruct(path, [], settings, target_locale="not a locale!")
    diagnostics = _language_error(excinfo)
    assert diagnostics["reason"] == "export_target_locale_malformed"
    assert diagnostics["bcp47_class"] == BCP47_INVALID_SYNTAX


# ── 3b. BCP 47 syntax classes: malformed vs unsupported vs unusable ───────
#
# The taxonomy is deliberately three-way (docs/mxliff-phrase-workflow.md §6.1):
#   invalid_syntax   — not well-formed BCP 47 (bad separators, bad subtag shape, duplicates)
#   unsupported_form — well-formed BCP 47 this filter refuses by policy (grandfathered, extlang)
#   unusable_target  — well-formed BCP 47 that cannot identify a target language (und/mul/zxx,
#                      private-use-only)
# Calling the last two "malformed" would be factually wrong, so they are classified and reported
# separately.

# Raw values a permissive `language[-chunk]*` pattern accepts and that are *not* well-formed BCP 47.
MALFORMED_SYNTAX = [
    ("it-", "trailing separator (the canonicalizer would drop the empty subtag)"),
    ("-it", "leading separator"),
    ("it--IT", "consecutive separators"),
    ("it__IT", "consecutive underscore separators"),
    ("it_-IT", "mixed consecutive separators"),
    (" it-IT", "leading whitespace"),
    ("it-IT ", "trailing whitespace"),
    ("it IT", "internal whitespace (not a separator)"),
    ("it-a", "extension singleton with no extension content"),
    ("it-12", "two-digit subtag (a region is 2 alpha or 3 digits)"),
    ("it-123456789", "nine-character subtag (variants are 5-8)"),
    ("en-US-a", "extension singleton without extension subtags"),
    ("en-US-x", "private-use marker without private-use subtags"),
    ("de-DE-1901-1901", "duplicate variant subtag"),
    ("en-a-foo-a-bar", "duplicate extension singleton"),
    ("i-klingon-oed", "grandfathered tag with an extra subtag"),
    ("x", "private-use marker alone"),
]

# Well-formed BCP 47 that this filter refuses by policy — NOT malformed.
UNSUPPORTED_FORMS = [
    ("i-klingon", "registered irregular grandfathered tag"),
    ("en-GB-oed", "registered irregular grandfathered tag"),
    ("zh-min-nan", "registered regular grandfathered tag"),
    ("sgn-BE-FR", "registered irregular grandfathered tag (sign language)"),
    ("zh-cmn-Hans", "registered extlang form; extlang registration cannot be verified here"),
    ("it-abc", "extlang-shaped subtag; unverifiable without a subtag registry"),
]

# Well-formed BCP 47 that cannot identify one target language.
UNUSABLE_TARGETS = [
    ("und", "undetermined language code"),
    ("und-US", "undetermined language with a region"),
    ("mul", "multiple-languages code"),
    ("zxx", "no-linguistic-content code"),
    ("x-private", "private-use-only tag"),
]

USABLE_TAGS = [
    "it-IT", "it-it", "IT_it", "en-US", "es-419", "zh-Hans-CN", "sr-Latn-RS", "de-CH-1901",
    "ca-valencia", "fa-AF", "prs", "fil-PH", "yue", "nb-NO", "it-1234", "en-US-x-private",
    "de-DE-u-co-phonebk", "sl-rozaj-biske",
]


@pytest.mark.parametrize("tag", USABLE_TAGS)
def test_usable_tags_are_accepted(tag: str) -> None:
    assert check_bcp47_tag(tag)[0] is True
    assert classify_bcp47_tag(tag)[0] == BCP47_VALID
    assert is_usable_target_language_tag(tag) is True


@pytest.mark.parametrize(("tag", "why"), MALFORMED_SYNTAX, ids=[i[0] for i in MALFORMED_SYNTAX])
def test_malformed_syntax_is_classified_as_invalid_syntax(tag: str, why: str) -> None:
    cls, violation, detail = classify_bcp47_tag(tag)
    assert cls == BCP47_INVALID_SYNTAX, f"{tag!r} ({why}) must be malformed syntax"
    assert check_bcp47_tag(tag)[0] is False
    assert violation
    assert isinstance(detail, dict)


@pytest.mark.parametrize(("tag", "why"), UNSUPPORTED_FORMS, ids=[i[0] for i in UNSUPPORTED_FORMS])
def test_valid_but_unsupported_forms_are_classified_not_called_malformed(
    tag: str, why: str
) -> None:
    """Grandfathered tags and extlang forms are *valid* BCP 47 — refused by policy, not malformed."""
    cls, violation, _detail = classify_bcp47_tag(tag)
    assert cls == BCP47_UNSUPPORTED_FORM, f"{tag!r} ({why})"
    assert violation in {"grandfathered_tag", "unverifiable_extlang"}
    # Syntax-wise these ARE well-formed; only usability is refused.
    assert check_bcp47_tag(tag)[0] is True
    assert is_usable_target_language_tag(tag) is False


@pytest.mark.parametrize(("tag", "why"), UNUSABLE_TARGETS, ids=[i[0] for i in UNUSABLE_TARGETS])
def test_valid_but_unusable_targets_are_classified_separately(tag: str, why: str) -> None:
    cls, violation, _detail = classify_bcp47_tag(tag)
    assert cls == BCP47_UNUSABLE_TARGET, f"{tag!r} ({why})"
    assert violation in {"non_identifying_language", "private_use_only"}
    assert check_bcp47_tag(tag)[0] is True
    assert is_usable_target_language_tag(tag) is False


# ── 3c. the export gate itself: separator defects that the *canonicalizer* hides ──
#
# Regression for the review finding: `canonicalize_bcp47` drops empty subtags, so `it-`, `-it` and
# `it--IT` become `it`/`it-IT` and previously PASSED the export gate. These tests go through
# `validate_export_target_languages` (via the real registry entry point), not just the tag helper.

SEPARATOR_DEFECTS = ["it-", "-it", "it--IT", "it__IT", "it_-IT"]


@pytest.mark.parametrize("value", SEPARATOR_DEFECTS)
def test_export_gate_rejects_separator_defect_in_file_declaration(
    tmp_path: Path, settings: Settings, value: str
) -> None:
    path = _write(tmp_path, invalid_target_language_mxliff(value), "sep.mxliff")
    with pytest.raises(CatDomainError) as excinfo:
        _reconstruct(path, [], settings)
    diagnostics = _language_error(excinfo)
    assert diagnostics["reason"] == "target_language_malformed"
    assert diagnostics["bcp47_class"] == BCP47_INVALID_SYNTAX
    assert diagnostics["bcp47_violation"] in {
        "trailing_separator",
        "leading_separator",
        "consecutive_separators",
    }
    entry = diagnostics["rejected_target_languages"][0]
    assert entry["target_language"] == value
    assert entry["bcp47_class"] == BCP47_INVALID_SYNTAX


@pytest.mark.parametrize("value", SEPARATOR_DEFECTS)
def test_export_gate_rejects_separator_defect_in_authoritative_locale(
    tmp_path: Path, settings: Settings, value: str
) -> None:
    path = _write(tmp_path, basic_mxliff())
    with pytest.raises(CatDomainError) as excinfo:
        _reconstruct(path, [], settings, target_locale=value)
    diagnostics = _language_error(excinfo)
    assert diagnostics["reason"] == "export_target_locale_malformed"
    assert diagnostics["bcp47_class"] == BCP47_INVALID_SYNTAX
    assert diagnostics["bcp47_violation"] in {
        "trailing_separator",
        "leading_separator",
        "consecutive_separators",
    }


@pytest.mark.parametrize("value", SEPARATOR_DEFECTS)
def test_separator_defect_is_rejected_on_the_no_op_path_too(
    tmp_path: Path, settings: Settings, value: str
) -> None:
    """Even with nothing to translate (byte-identical path), the gate must refuse."""
    payload = (
        basic_mxliff()
        .replace('target-language="it-it"', f'target-language="{value}"')
    )
    path = _write(tmp_path, payload, "sep_noop.mxliff")
    before = path.read_bytes()
    with pytest.raises(CatDomainError) as excinfo:
        _reconstruct(path, [], settings)
    assert _language_error(excinfo)["reason"] == "target_language_malformed"
    assert path.read_bytes() == before


@pytest.mark.parametrize(
    ("value", "expected_reason", "expected_class", "expected_violation"),
    [
        ("i-klingon", "target_language_unsupported", BCP47_UNSUPPORTED_FORM, "grandfathered_tag"),
        (
            "zh-cmn-Hans",
            "target_language_unsupported",
            BCP47_UNSUPPORTED_FORM,
            "unverifiable_extlang",
        ),
        ("x-private", "target_language_unusable", BCP47_UNUSABLE_TARGET, "private_use_only"),
        ("und", "target_language_unusable", BCP47_UNUSABLE_TARGET, "non_identifying_language"),
    ],
)
def test_export_gate_reason_matches_the_class(
    tmp_path: Path,
    settings: Settings,
    value: str,
    expected_reason: str,
    expected_class: str,
    expected_violation: str,
) -> None:
    """A valid-but-refused tag must never be reported as malformed syntax."""
    path = _write(tmp_path, invalid_target_language_mxliff(value), "cls.mxliff")
    with pytest.raises(CatDomainError) as excinfo:
        _reconstruct(path, [], settings)
    diagnostics = _language_error(excinfo)
    assert diagnostics["reason"] == expected_reason
    assert diagnostics["bcp47_class"] == expected_class
    assert diagnostics["bcp47_violation"] == expected_violation
    assert "malformed BCP 47 syntax" not in excinfo.value.message


@pytest.mark.parametrize(
    ("tag", "expected_reason", "expected_class"),
    [
        ("it-", "export_target_locale_malformed", BCP47_INVALID_SYNTAX),
        ("i-klingon", "export_target_locale_unsupported", BCP47_UNSUPPORTED_FORM),
        ("und", "export_target_locale_unusable", BCP47_UNUSABLE_TARGET),
    ],
)
def test_export_gate_classifies_the_authoritative_locale(
    tmp_path: Path, settings: Settings, tag: str, expected_reason: str, expected_class: str
) -> None:
    path = _write(tmp_path, basic_mxliff())
    with pytest.raises(CatDomainError) as excinfo:
        _reconstruct(path, [], settings, target_locale=tag)
    diagnostics = _language_error(excinfo)
    assert diagnostics["reason"] == expected_reason
    assert diagnostics["bcp47_class"] == expected_class


def test_script_and_region_declarations_export_successfully(
    tmp_path: Path, settings: Settings
) -> None:
    """Bona fide subtag-rich tags keep working (script + region + variant)."""
    payload = mixed_language_files_mxliff(second_target="zh-hans-cn")
    path = _write(tmp_path, payload)
    # Files disagree (it-it vs zh-hans-cn) ⇒ still refused, but as a *mixed* package.
    with pytest.raises(CatDomainError) as excinfo:
        _reconstruct(path, [], settings)
    assert _language_error(excinfo)["reason"] == "mixed_target_languages"

    # A single-file document with a script+region tag is accepted for the matching locale.
    single = basic_mxliff().replace('target-language="it-it"', 'target-language="zh-hans-cn"')
    single_path = _write(tmp_path, single, "single.mxliff")
    summary = _reconstruct(single_path, [], settings, target_locale="zh-Hans-CN")
    assert summary.validation_report["target_language_validated"] is True
    assert summary.validation_report["languages"][0]["target_language"] == "zh-hans-cn"


# ── 3d. the raw declaration must survive to the gate ──────────────────────
#
# Regression for the review finding: `declared_file_languages()` used to `.strip()` the
# `target-language` attribute *before* the gate saw it, so `" it-IT"` / `"it-IT "` reached
# `_raw_structure_problem` already repaired and the surrounding-whitespace refusal never fired.
# These tests go through `reconstruct_document_package` (the real export entry point used by
# `export_document_native`), not through the tag helpers.

UNTRIMMED_DECLARATIONS = [
    (" it-IT", "surrounding_whitespace"),
    ("it-IT ", "surrounding_whitespace"),
    ("it IT", "internal_whitespace"),
]


@pytest.mark.parametrize(("value", "expected_violation"), UNTRIMMED_DECLARATIONS)
def test_export_gate_rejects_untrimmed_file_declaration(
    tmp_path: Path, settings: Settings, value: str, expected_violation: str
) -> None:
    """` it-IT` / `it-IT ` / `it IT` are refused as malformed, not silently trimmed."""
    path = _write(tmp_path, invalid_target_language_mxliff(value), "raw.mxliff")
    with pytest.raises(CatDomainError) as excinfo:
        _reconstruct(path, [], settings)

    diagnostics = _language_error(excinfo)  # asserts MXLIFF_TARGET_LANGUAGE_MISMATCH + HTTP 422
    assert diagnostics["reason"] == "target_language_malformed"
    assert diagnostics["bcp47_class"] == BCP47_INVALID_SYNTAX
    assert diagnostics["bcp47_violation"] == expected_violation

    # The raw declaration is what is reported, never a repaired version of it.
    rejected = diagnostics["rejected_target_languages"][0]
    assert rejected["target_language"] == value
    assert rejected["bcp47_violation"] == expected_violation
    assert diagnostics["files"][0]["target_language"] == value


@pytest.mark.parametrize(("value", "expected_violation"), UNTRIMMED_DECLARATIONS)
def test_export_gate_rejects_authoritative_locale_with_same_untrimmed_value(
    tmp_path: Path, settings: Settings, value: str, expected_violation: str
) -> None:
    """The project locale is held to the same raw-structure standard as the declaration."""
    path = _write(tmp_path, basic_mxliff())
    with pytest.raises(CatDomainError) as excinfo:
        _reconstruct(path, [], settings, target_locale=value)

    diagnostics = _language_error(excinfo)
    assert diagnostics["reason"] == "export_target_locale_malformed"
    assert diagnostics["bcp47_class"] == BCP47_INVALID_SYNTAX
    assert diagnostics["bcp47_violation"] == expected_violation
    assert diagnostics["export_target_locale"] == value


@pytest.mark.parametrize(
    ("value", "expected_violation", "canonical_is_usable"),
    [
        # `canonicalize_bcp47` trims the ends, so these two become genuinely usable tags. A gate
        # that validated only the canonical form accepted them — the defect these tests lock down.
        (" it-IT", "surrounding_whitespace", True),
        ("it-IT ", "surrounding_whitespace", True),
        # An interior space survives canonicalisation (`it it`), so it is refused either way; the
        # raw check is what names the defect precisely.
        ("it IT", "internal_whitespace", False),
    ],
)
def test_raw_check_is_what_refuses_a_padded_declaration(
    value: str, expected_violation: str, canonical_is_usable: bool
) -> None:
    """Documents *why* validation must run on the raw value.

    For the two padding cases the canonicalizer silently repairs the defect into a usable tag, so
    only the pre-normalisation raw check can refuse them. For the interior-space case the canonical
    form stays defective; either way the reported violation is the raw one.
    """
    assert is_usable_target_language_tag(canonicalize_bcp47(value)) is canonical_is_usable
    assert is_usable_target_language_tag(value) is False
    cls, violation, _detail = classify_bcp47_tag(value)
    assert cls == BCP47_INVALID_SYNTAX
    assert violation == expected_violation


@pytest.mark.parametrize("value", [" it-IT", "it-IT ", "it IT"])
def test_untrimmed_declaration_is_refused_on_the_no_op_path_too(
    tmp_path: Path, settings: Settings, value: str
) -> None:
    """A document with nothing to write still cannot bypass the gate with a padded declaration."""
    payload = basic_mxliff().replace(
        'target-language="it-it"', f'target-language="{value}"'
    )
    path = _write(tmp_path, payload, "raw_noop.mxliff")
    before = path.read_bytes()
    with pytest.raises(CatDomainError) as excinfo:
        _reconstruct(path, [], settings)
    assert _language_error(excinfo)["reason"] == "target_language_malformed"
    assert path.read_bytes() == before


def test_declared_file_languages_returns_the_exact_raw_value(tmp_path: Path) -> None:
    """Helper-level contract behind the fix (not export-path coverage on its own).

    `declared_file_languages()` is what the gate and the post-export verification both read, so it
    must hand over the attribute byte-for-byte.
    """
    root = etree.fromstring(
        basic_mxliff().replace('target-language="it-it"', 'target-language=" it-IT "').encode()
    )
    assert declared_file_languages(root)[0]["target_language"] == " it-IT "


# ── 3e. valid locales keep working through the export path ────────────────


@pytest.mark.parametrize("declared", ["it-IT", "it-it", "IT_it"])
def test_matching_valid_locale_exports_for_every_spelling(
    tmp_path: Path, settings: Settings, declared: str
) -> None:
    """Case/underscore conventions are normalised *by comparison*, never rewritten in the file."""
    payload = basic_mxliff().replace('target-language="it-it"', f'target-language="{declared}"')
    path = _write(tmp_path, payload, f"valid_{declared.replace('-', '_')}.mxliff")
    summary = _reconstruct(path, [], settings, target_locale="it-IT")
    assert summary.validation_report["target_language_validated"] is True
    # Declarations are preserved exactly as written — canonicalisation is not a rewrite.
    assert summary.validation_report["languages"][0]["target_language"] == declared
    exported = etree.fromstring(summary.output_bytes)
    assert [f.get("target-language") for f in exported.iter(f"{{{XLIFF_NS}}}file")] == [declared]


# ── 4. multi-file packages ───────────────────────────────────────────────


def test_multifile_package_with_consistent_languages_exports(tmp_path: Path, settings: Settings) -> None:
    path = _write(tmp_path, multifile_mxliff())
    summary = _reconstruct(path, [], settings)
    assert summary.validation_report["target_language_validated"] is True
    assert [item["part"] for item in summary.validation_report["languages"]] == [
        "doc_a.docx",
        "doc_b.docx",
    ]
    assert {item["target_language"] for item in summary.validation_report["languages"]} == {"it-it"}


def test_multifile_package_with_inconsistent_languages_is_rejected(
    tmp_path: Path, settings: Settings
) -> None:
    path = _write(tmp_path, mixed_language_files_mxliff())
    with pytest.raises(CatDomainError) as excinfo:
        _reconstruct(path, [], settings)
    diagnostics = _language_error(excinfo)
    assert diagnostics["reason"] == "mixed_target_languages"
    assert diagnostics["declared_target_languages"] == ["fr-FR", "it-IT"]
    assert "mixed-language package" in excinfo.value.message


# ── 5. declarations are never rewritten ──────────────────────────────────


def test_source_and_target_language_attributes_are_unchanged_after_export(
    tmp_path: Path, settings: Settings
) -> None:
    path = _write(tmp_path, basic_mxliff())
    result = _parse(path, settings)
    nodes = _nodes(result, target_for={str(result.nodes[0].structural_path): "Segmento nuovo."})
    summary = _reconstruct(path, nodes, settings)

    original = etree.fromstring(path.read_bytes())
    exported = etree.fromstring(summary.output_bytes)
    for attr in ("source-language", "target-language", "original"):
        assert [f.get(attr) for f in original.iter(f"{{{XLIFF_NS}}}file")] == [
            f.get(attr) for f in exported.iter(f"{{{XLIFF_NS}}}file")
        ]
    # Also true on the byte-identical no-op path.
    no_op = _reconstruct(path, [], settings)
    assert no_op.output_bytes == path.read_bytes()
    assert no_op.validation_report["no_op_byte_identical"] is True


# ── 6. parser behaviour for mismatched languages is unchanged ────────────


def test_parser_still_imports_no_targets_from_a_mismatched_file(
    tmp_path: Path, settings: Settings
) -> None:
    """Import-side behaviour is untouched: mismatch ⇒ warn, never carry over shipped targets."""
    path = _write(tmp_path, target_language_mismatch_mxliff())
    result = _parse(path, settings)
    codes = [warning["code"] for warning in result.warnings]
    assert "mxliff.target_language_mismatch_ignored" in codes
    assert "mxliff.targets_language_skipped" in codes
    mismatched_seg = result.nodes[0].segments[0]
    assert mismatched_seg.initial_target == ""
    assert mismatched_seg.initial_origin == ""

    # A matching file still carries its targets over (import behaviour unchanged).
    ok_path = _write(tmp_path, basic_mxliff(), "ok.mxliff")
    ok = _parse(ok_path, settings)
    carried = [seg for node in ok.nodes for seg in node.segments if seg.initial_target]
    assert carried
    assert all(seg.initial_origin == "import" for seg in carried)


# ── 7. API-level: export refuses, with a typed 4xx ───────────────────────


def test_api_export_refuses_mismatched_document_language(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "api.db")
    app = create_app(settings)
    with TestClient(app) as client:
        project = client.post(
            "/api/v1/projects",
            json={"name": "Lang", "source_locale": "en-US", "target_locale": IT_IT},
        )
        assert project.status_code in (200, 201), project.text
        project_id = project.json()["id"]

        upload = client.post(
            f"/api/v1/projects/{project_id}/documents",
            files={
                "file": (
                    "mismatch.mxliff",
                    target_language_mismatch_mxliff(),
                    MX_MEDIA,
                )
            },
        )
        assert upload.status_code == 201, upload.text
        document_id = upload.json()["id"]

        response = client.post(
            f"/api/v1/documents/{document_id}/export",
            json={"require_all_confirmed": False},
        )
        assert response.status_code == 422, response.text
        payload = response.json()
        assert payload["error_code"] == "MXLIFF_TARGET_LANGUAGE_MISMATCH"
        assert payload["diagnostics"]["reason"] == "target_language_mismatch"
        assert payload["diagnostics"]["export_target_locale"] == IT_IT
        assert payload["recovery_hint"]

        # No delivery was recorded for the refused export.
        listing = client.get(f"/api/v1/documents/{document_id}/deliveries")
        if listing.status_code == 200:
            items = listing.json().get("items", [])
            assert all(item.get("export_format") != "mxliff" for item in items)


def test_api_export_matching_language_succeeds_and_records_the_gate(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "api_ok.db")
    app = create_app(settings)
    with TestClient(app) as client:
        project = client.post(
            "/api/v1/projects",
            json={"name": "Lang OK", "source_locale": "en-US", "target_locale": IT_IT},
        )
        project_id = project.json()["id"]
        upload = client.post(
            f"/api/v1/projects/{project_id}/documents",
            files={
                "file": (
                    "ok.mxliff",
                    basic_mxliff().encode("utf-8"),
                    MX_MEDIA,
                )
            },
        )
        assert upload.status_code == 201, upload.text
        document_id = upload.json()["id"]

        response = client.post(
            f"/api/v1/documents/{document_id}/export",
            json={"require_all_confirmed": False},
        )
        assert response.status_code == 200, response.text
        validation = response.json()["validation"]
        assert validation["target_language_validated"] is True
        assert validation["languages"][0]["target_language"] == "it-it"


# ── 8. the language gate is platform-wide, not MXLIFF-only ───────────────


#: ``(detected_format, export_format, payload, filename, declared, error_code)``.
#: Every bilingual filter that keeps a target-language declaration in the skeleton must refuse
#: to write translations into a file that declares another language. Before the format-ecosystem
#: consolidation audit this was MXLIFF/TXLF-only, so XLIFF 1.2/2.x, SDLXLIFF and memoQ exported
#: ``*_fa-AF.*`` artifacts whose own declaration said something else.
LANGUAGE_GATE_CASES = [
    (
        "xliff",
        "xliff12",
        basic_xliff(),
        "basic.xlf",
        "fa-AF",
        DiagnosticErrorCode.XLIFF_TARGET_LANGUAGE_MISMATCH,
    ),
    (
        "mqxliff",
        "mqxliff",
        basic_mqxliff(),
        "basic.mqxliff",
        # memoQ fixtures declare the lowercase form; the raw value is what the gate reports.
        "it-it",
        DiagnosticErrorCode.MQXLIFF_TARGET_LANGUAGE_MISMATCH,
    ),
    (
        "sdlxliff",
        "sdlxliff",
        basic_sdlxliff(),
        "basic.sdlxliff",
        "fa-AF",
        DiagnosticErrorCode.SDLXLIFF_TARGET_LANGUAGE_MISMATCH,
    ),
    (
        "xliff2",
        "xliff2",
        basic_xliff2(),
        "basic2.xlf",
        "fa-AF",
        DiagnosticErrorCode.XLIFF2_TARGET_LANGUAGE_MISMATCH,
    ),
]


@pytest.mark.parametrize(
    ("fmt", "expected_format", "payload", "filename", "declared", "error_code"),
    LANGUAGE_GATE_CASES,
    ids=[case[0] for case in LANGUAGE_GATE_CASES],
)
def test_every_bilingual_dialect_refuses_a_contradicting_declaration(
    tmp_path: Path,
    settings: Settings,
    fmt: str,
    expected_format: str,
    payload: str | bytes,
    filename: str,
    declared: str,
    error_code: DiagnosticErrorCode,
) -> None:
    """A declaration that disagrees with the export locale is a typed refusal, even with no edits.

    The refusal is raised before the skeleton is modified, so the uploaded artifact cannot have
    been rewritten, and the diagnostic names the part and both language tags.
    """
    _ = expected_format
    path = _write(tmp_path, payload, filename)
    with pytest.raises(CatDomainError) as excinfo:
        reconstruct_document_package(
            path,
            [],
            detected_format=fmt,
            filename=filename,
            # Deliberately a locale no fixture declares.
            target_locale="de-DE",
            settings=settings,
        )
    err = excinfo.value
    assert err.code == error_code
    assert err.http_status == 422
    assert err.diagnostics["reason"] == "declared_target_language_mismatch"
    assert err.diagnostics["export_target_locale"] == "de-DE"
    assert err.diagnostics["declared_target_languages"][0]["declared"] == declared
    raw = payload.encode("utf-8") if isinstance(payload, str) else payload
    assert path.read_bytes() == raw


@pytest.mark.parametrize(
    ("fmt", "expected_format", "payload", "filename", "declared", "_error_code"),
    LANGUAGE_GATE_CASES,
    ids=[case[0] for case in LANGUAGE_GATE_CASES],
)
def test_bilingual_dialects_with_a_matching_declaration_still_export_byte_identical_no_op(
    tmp_path: Path,
    settings: Settings,
    fmt: str,
    expected_format: str,
    payload: str | bytes,
    filename: str,
    declared: str,
    _error_code: DiagnosticErrorCode,
) -> None:
    """Positive control: an agreeing declaration keeps the byte-identical zero-change export."""
    path = _write(tmp_path, payload, filename)
    summary = reconstruct_document_package(
        path,
        [],
        detected_format=fmt,
        filename=filename,
        target_locale=declared,
        settings=settings,
    )
    assert summary.export_format == expected_format
    assert summary.validation_report["no_op_byte_identical"] is True
    raw = payload.encode("utf-8") if isinstance(payload, str) else payload
    assert summary.output_bytes == raw
    gate = summary.validation_report["target_language_gate"]
    assert gate["result"] == "match"
    assert gate["export_target_locale"] == canonicalize_bcp47(declared)
    assert gate["declarations_checked"] >= 1
