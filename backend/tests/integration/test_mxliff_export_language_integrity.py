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
from app.filters.mxliff.language import check_bcp47_tag, is_valid_bcp47_tag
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
    it_a_target_language_mxliff,
    it_abc_target_language_mxliff,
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
    for locale in ("it-IT", "IT_it", "it-it", " it-IT "):
        summary = _reconstruct(
            path, _nodes(_parse(path, settings)), settings, target_locale=locale
        )
        assert summary.validation_report["target_language_validated"] is True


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
    assert diagnostics["reason"] == "target_language_invalid"
    assert diagnostics["invalid_target_languages"][0]["target_language"] == "it IT!!"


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
    assert diagnostics["reason"] == "export_target_locale_invalid"


# ── 3b. strict BCP 47 grammar (not just a permissive pattern) ────────────

# Tags that a naive `language[-chunk]*` pattern accepts but that are *not* well-formed BCP 47.
MALFORMED_BUT_REGEX_ACCEPTED = [
    ("it-a", "singleton with no extension content"),
    ("it-abc", "unexpected three-letter subtag after a two-letter language (extlang)"),
    ("it-12", "two-digit subtag (a region is 2 alpha or 3 digits)"),
    ("it-", "trailing empty subtag"),
    ("-it", "leading empty subtag"),
    ("it--IT", "empty subtag between separators"),
    ("en-US-a", "extension singleton without extension subtags"),
    ("en-US-x", "private-use marker without private-use subtags"),
    ("de-DE-1901-1901", "duplicate variant subtag"),
    ("en-a-foo-a-bar", "duplicate extension singleton"),
    ("it-123456789", "nine-character subtag (variants are 5-8)"),
    ("zh-cmn-Hans", "unverifiable extlang subtag"),
    ("i-klingon", "single-letter language subtag"),
    ("x-private", "private use without a language subtag"),
]


@pytest.mark.parametrize(
    "tag", ["it-IT", "it-it", "IT_it", "en-US", "es-419", "zh-Hans-CN", "sr-Latn-RS",
            "de-CH-1901", "ca-valencia", "fa-AF", "prs", "en-US-x-private", "fil-PH", "yue"],
)
def test_well_formed_bcp47_tags_are_accepted(tag: str) -> None:
    assert is_valid_bcp47_tag(canonicalize_bcp47(tag)) is True


@pytest.mark.parametrize(
    ("tag", "why"), MALFORMED_BUT_REGEX_ACCEPTED, ids=[item[0] for item in MALFORMED_BUT_REGEX_ACCEPTED]
)
def test_malformed_but_regex_accepted_tags_are_rejected(tag: str, why: str) -> None:
    """A permissive pattern (`^[A-Za-z]{2,8}(-[A-Za-z0-9]{1,8})*$`) lets these through; the
    grammar walker must not."""
    ok, reason, detail = check_bcp47_tag(tag)
    assert ok is False, f"{tag!r} ({why}) must not be accepted"
    assert reason
    assert isinstance(detail, dict)


# `und` is *syntactically* a legal BCP 47 tag (the undetermined language), so it is rejected one
# layer up — as a declaration that cannot establish a target language — rather than as malformed.
def test_undetermined_language_is_refused_as_unusable(
    tmp_path: Path, settings: Settings
) -> None:
    assert check_bcp47_tag("und")[0] is True  # grammar-valid …
    path = _write(tmp_path, invalid_target_language_mxliff("und"), "und.mxliff")
    with pytest.raises(CatDomainError) as excinfo:
        _reconstruct(path, [], settings)
    diagnostics = _language_error(excinfo)
    assert diagnostics["reason"] == "target_language_invalid"
    assert diagnostics["invalid_target_languages"][0]["bcp47_violation"] == "unusable_und"


@pytest.mark.parametrize(
    ("name", "payload"),
    [
        ("singleton.mxliff", it_a_target_language_mxliff()),
        ("extlang.mxliff", it_abc_target_language_mxliff()),
    ],
    ids=["it-a", "it-abc"],
)
def test_exports_refuse_malformed_but_regex_accepted_file_declarations(
    tmp_path: Path, settings: Settings, name: str, payload: str
) -> None:
    """Regression for the reviewer finding: `it-a` / `it-abc` must be refused, not exported."""
    path = _write(tmp_path, payload, name)
    with pytest.raises(CatDomainError) as excinfo:
        _reconstruct(path, [], settings)
    diagnostics = _language_error(excinfo)
    assert diagnostics["reason"] == "target_language_invalid"
    entry = diagnostics["invalid_target_languages"][0]
    assert entry["target_language"] in {"it-a", "it-abc"}
    assert entry["bcp47_violation"] in {
        "empty_extension",
        "unexpected_subtag",
        "unverifiable_extlang",
    }
    assert "BCP 47" in excinfo.value.message


@pytest.mark.parametrize("tag", ["it-a", "it-abc", "und"])
def test_exports_refuse_malformed_authoritative_project_locale(
    tmp_path: Path, settings: Settings, tag: str
) -> None:
    path = _write(tmp_path, basic_mxliff())
    with pytest.raises(CatDomainError) as excinfo:
        _reconstruct(path, [], settings, target_locale=tag)
    diagnostics = _language_error(excinfo)
    assert diagnostics["reason"] == "export_target_locale_invalid"
    assert diagnostics["bcp47_violation"] in {
        "empty_extension",
        "unexpected_subtag",
        "unusable_und",
    }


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


# ── 8. other dialects are untouched by the MXLIFF gate ───────────────────


@pytest.mark.parametrize(
    ("fmt", "expected_format", "payload", "filename"),
    [
        ("xliff", "xliff12", basic_xliff(), "basic.xlf"),
        ("mqxliff", "mqxliff", basic_mqxliff(), "basic.mqxliff"),
        ("sdlxliff", "sdlxliff", basic_sdlxliff(), "basic.sdlxliff"),
        ("xliff2", "xliff2", basic_xliff2(), "basic2.xlf"),
    ],
    ids=["xliff12", "mqxliff", "sdlxliff", "xliff2"],
)
def test_other_dialect_exports_are_unaffected_by_the_mxliff_language_gate(
    tmp_path: Path,
    settings: Settings,
    fmt: str,
    expected_format: str,
    payload: str,
    filename: str,
) -> None:
    """The gate lives in the MXLIFF filter; no other dialect's export behaviour changes."""
    path = _write(tmp_path, payload, filename)
    summary = reconstruct_document_package(
        path,
        [],
        detected_format=fmt,
        filename=filename,
        # Deliberately a locale no fixture declares: other filters must behave exactly as before.
        target_locale="de-DE",
        settings=settings,
    )
    assert summary.export_format == expected_format
    assert "target_language_validated" not in summary.validation_report
