"""Regression tests: gettext plural slot validation and plural source-form fidelity.

Two independent invariants are covered here.

1. **Slot validation** (`app.filters.gettext.catalog`): a plural entry must declare
   exactly the index set `0 .. nplurals-1` promised by the catalog's own ``Plural-Forms``
   header. Missing, duplicate, malformed and out-of-range indices are rejected with a
   ``PO_INVALID_PLURAL`` diagnostic that names the entry and reports the expected vs.
   actual indices. A slot that is *present but empty* is legal and is never confused with
   a missing slot.

2. **Source-form fidelity** (`app.filters.gettext.parser` -> segment model -> exporter):
   ``msgid`` (singular source form) and ``msgid_plural`` (plural source form) are two
   separate source forms and both survive parse -> model -> export. Every ``msgstr[n]`` is
   an independently addressable translation slot whose source is the plural source form;
   no grammatical meaning is inferred from the numeric index. Catalogs declaring 2, 3 and
   6 forms are exercised end to end.

All fixtures are synthetic (`tests/fixtures/gettext_factory.py`).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode
from app.filters.base import NodeExportInput
from app.filters.gettext.catalog import load_catalog
from app.filters.registry import parse_document_package, reconstruct_document_package
from app.main import create_app
from tests.fixtures.gettext_factory import (
    po_plural_duplicate_index,
    po_plural_explicitly_empty_slots,
    po_plural_forms_count_exceeded,
    po_plural_malformed_index,
    po_plural_missing_final_slot,
    po_plural_missing_middle_slot,
    po_plural_negative_forms,
    po_plural_out_of_range_slot,
    po_plural_six_forms,
    po_plural_three_forms,
    po_plural_two_forms,
    po_plural_undeclared_count,
    po_plural_zero_forms,
    pot_template,
)

PO_MEDIA_TYPE = "text/x-gettext-translation"

FORMS_BY_COUNT = {
    2: po_plural_two_forms,
    3: po_plural_three_forms,
    6: po_plural_six_forms,
}


def _settings(tmp_path: Path, name: str) -> Settings:
    return Settings(
        database_url=f"sqlite:///{(tmp_path / name).as_posix()}",
        storage_root=tmp_path / f"store_{name}",
        environment="test",
        render_worker_enabled=False,
    )


def _write(tmp_path: Path, payload: bytes, name: str) -> Path:
    path = tmp_path / name
    path.write_bytes(payload)
    return path


def _parse(tmp_path: Path, settings: Settings, payload: bytes, name: str):
    path = _write(tmp_path, payload, name)
    return parse_document_package(
        path, name, source_locale="en-US", target_locale="fa", settings=settings
    )


def node_locator(segments: list[dict[str, Any]]) -> dict[str, Any]:
    """Decode the `locator_json` of the node an API segment belongs to (SQLite: JSON text)."""
    raw = segments[0].get("locator_json") or segments[0].get("node_locator_json")
    if raw is None:  # not exposed by the segment API: fall back to the stored row
        return {}
    if isinstance(raw, str):
        return json.loads(raw)
    return dict(raw)


def _plural_node(parsed: Any):
    nodes = [
        n
        for n in parsed.nodes
        if n.translatable and (n.locator_json or {}).get("plural")
    ]
    assert len(nodes) == 1, f"expected exactly one plural node, got {len(nodes)}"
    return nodes[0]


# ---------------------------------------------------------------------------
# 1. Slot validation
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("forms", [2, 3, 6])
def test_plural_slot_validation_accepts_declared_index_set(forms: int) -> None:
    catalog = load_catalog(FORMS_BY_COUNT[forms]().decode("utf-8"), f"{forms}.po")

    assert catalog.declared_nplurals == forms
    entry = next(e for e in catalog.entries if not e.is_header)
    indices = [f.index for f in entry.fields if f.keyword == "msgstr"]
    assert indices == list(range(forms))
    # Every slot keeps its own value; no slot is treated as a synonym of another.
    values = [f.value for f in entry.msgstr_slots()]
    assert len(set(values)) == forms


def test_plural_slot_explicitly_empty_is_present_not_missing() -> None:
    """Three empty `msgstr[n]` fields are valid: present-but-empty != missing."""
    catalog = load_catalog(
        po_plural_explicitly_empty_slots().decode("utf-8"), "empty.po"
    )
    entry = next(e for e in catalog.entries if not e.is_header)
    assert [f.index for f in entry.fields if f.keyword == "msgstr"] == [0, 1, 2]
    assert [f.value for f in entry.msgstr_slots()] == ["", "", ""]


@pytest.mark.parametrize(
    ("fixture", "missing"),
    [
        (po_plural_missing_middle_slot, [1]),
        (po_plural_missing_final_slot, [2]),
    ],
)
def test_plural_slot_missing_index_is_rejected(
    fixture: Any, missing: list[int]
) -> None:
    with pytest.raises(CatDomainError) as excinfo:
        load_catalog(fixture().decode("utf-8"), "missing.po")

    err = excinfo.value
    assert err.code == DiagnosticErrorCode.PO_INVALID_PLURAL
    diag = err.diagnostics or {}
    assert diag["reason"] == "plural_missing_slots"
    assert diag["missing_indices"] == missing
    assert diag["expected_indices"] == [0, 1, 2]
    assert diag["declared_nplurals"] == 3
    # The diagnostic names the offending entry so a translator can find it.
    assert diag["msgid"] == "item"
    assert diag["msgid_plural"] == "items"


def test_plural_slot_out_of_range_index_is_rejected() -> None:
    with pytest.raises(CatDomainError) as excinfo:
        load_catalog(po_plural_out_of_range_slot().decode("utf-8"), "range.po")

    err = excinfo.value
    assert err.code == DiagnosticErrorCode.PO_INVALID_PLURAL
    diag = err.diagnostics or {}
    assert diag["reason"] == "plural_index_out_of_range"
    assert diag["out_of_range_indices"] == [2, 3]
    assert diag["declared_nplurals"] == 2
    assert diag["expected_indices"] == [0, 1]
    assert diag["actual_indices"] == [0, 1, 2, 3]


def test_plural_slot_duplicate_index_is_rejected() -> None:
    with pytest.raises(CatDomainError) as excinfo:
        load_catalog(po_plural_duplicate_index().decode("utf-8"), "dup.po")

    err = excinfo.value
    assert err.code == DiagnosticErrorCode.PO_INVALID_PLURAL
    diag = err.diagnostics or {}
    assert diag["reason"] == "duplicate_plural_index"
    assert diag["duplicate_index"] == 1
    assert diag["actual_indices"] == [0, 1, 1]


def test_plural_slot_malformed_index_is_rejected() -> None:
    with pytest.raises(CatDomainError) as excinfo:
        load_catalog(po_plural_malformed_index().decode("utf-8"), "malformed.po")

    err = excinfo.value
    assert err.code == DiagnosticErrorCode.PO_INVALID_PLURAL
    diag = err.diagnostics or {}
    assert diag["reason"] == "malformed_plural_index"
    assert isinstance(diag["line"], int)


@pytest.mark.parametrize(
    ("fixture", "declared"),
    [(po_plural_zero_forms, 0), (po_plural_negative_forms, -1)],
)
def test_invalid_declared_nplurals_is_rejected_not_treated_as_undeclared(
    fixture: Any, declared: int
) -> None:
    """`nplurals=0` (or negative) is an invalid declaration, never a missing one."""
    with pytest.raises(CatDomainError) as excinfo:
        load_catalog(fixture().decode(), "invalid.po")

    err = excinfo.value
    assert err.code == DiagnosticErrorCode.PO_INVALID_PLURAL
    diag = err.diagnostics or {}
    # Rejected as invalid — not silently reported as "no numeric declaration".
    assert diag["reason"] == "plural_forms_count_invalid"
    assert diag["declared_nplurals"] == declared
    assert diag["min_nplurals"] == 1
    assert diag["max_nplurals"] == 32


def test_declared_nplurals_helper_reports_zero_verbatim() -> None:
    """The header helper reports 0 as a declaration; rejection happens at load time."""
    from app.filters.gettext.catalog import _declared_nplurals

    assert _declared_nplurals({"plural-forms": "nplurals=0; plural=(n != 1);"}) == 0
    # A templated count is still genuinely undeclared.
    assert _declared_nplurals({"plural-forms": "nplurals=INTEGER; plural=x"}) is None
    assert _declared_nplurals({}) is None


def test_plural_forms_count_exceeded_is_rejected() -> None:
    """An absurd `nplurals` is rejected, never downgraded to "undeclared"."""
    with pytest.raises(CatDomainError) as excinfo:
        load_catalog(po_plural_forms_count_exceeded().decode(), "big.po")

    err = excinfo.value
    assert err.code == DiagnosticErrorCode.PO_INVALID_PLURAL
    diag = err.diagnostics or {}
    assert diag["reason"] == "plural_forms_count_exceeded"
    assert diag["declared_nplurals"] == 64
    assert diag["max_nplurals"] == 32


def test_plural_undeclared_count_requires_contiguous_indices() -> None:
    """Without a numeric `nplurals`, only entry-local contiguity is enforced."""
    catalog = load_catalog(po_plural_undeclared_count().decode(), "templated.po")
    assert catalog.declared_nplurals is None
    entry = next(e for e in catalog.entries if not e.is_header)
    assert [f.index for f in entry.msgstr_slots()] == [0, 1]

    gapped = (
        'msgid ""\nmsgstr ""\n"Plural-Forms: nplurals=INTEGER; plural=EXPRESSION;\\n"\n\n'
        'msgid "item"\nmsgid_plural "items"\nmsgstr[0] "a"\nmsgstr[2] "c"\n'
    )
    with pytest.raises(CatDomainError) as excinfo:
        load_catalog(gapped, "gapped.po")
    diag = excinfo.value.diagnostics or {}
    assert diag["reason"] == "plural_index_gap"
    assert diag["missing_indices"] == [1]


def test_plural_without_declared_count_does_not_invent_one() -> None:
    """A `.pot` declares `nplurals=INTEGER`: no count is assumed or written back."""
    catalog = load_catalog(pot_template().decode("utf-8"), "template.pot")
    assert catalog.declared_nplurals is None


# ---------------------------------------------------------------------------
# 2. Parse -> model fidelity of both source forms and every indexed slot
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("forms", [2, 3, 6])
def test_plural_parse_preserves_both_source_forms_and_every_index(
    tmp_path: Path, forms: int
) -> None:
    settings = _settings(tmp_path, f"parse{forms}.db")
    parsed = _parse(tmp_path, settings, FORMS_BY_COUNT[forms](), f"forms{forms}.po")
    node = _plural_node(parsed)
    loc = node.locator_json

    # Both gettext source forms survive verbatim as separate fields.
    assert loc["source_forms"] == {"singular": "item", "plural": "items"}
    assert loc["msgid"] == "item"
    assert loc["msgid_plural"] == "items"
    # The catalog's own count and physical index set are recorded as declared.
    assert loc["nplurals"] == forms
    assert loc["plural_indices"] == list(range(forms))
    assert loc["slot_indices"] == list(range(forms))
    assert loc["slot_count"] == forms
    # Plural entries carry a structural context key so singular/plural entries with the
    # same `msgid` can never collide.
    assert loc["context_key"]

    segments = list(node.segments)
    assert [s.ordinal_in_node for s in segments] == list(range(forms))
    # Every indexed slot is sourced from the plural source form; the singular form is
    # never silently mapped onto slot 0.
    assert {s.source_plain for s in segments} == {"items"}
    assert len({s.natural_key for s in segments}) == forms


def test_plural_singular_and_plural_forms_are_not_merged(tmp_path: Path) -> None:
    """Singular and plural entries keep their own source forms and translation slots."""
    settings = _settings(tmp_path, "collide.db")
    payload = (
        'msgid ""\nmsgstr ""\n"Language: fa\\n"\n'
        '"Plural-Forms: nplurals=2; plural=(n != 1);\\n"\n\n'
        'msgctxt "single"\nmsgid "item"\nmsgstr "کالا"\n\n'
        'msgctxt "many"\nmsgid "item"\nmsgid_plural "items"\n'
        'msgstr[0] "یک"\nmsgstr[1] "چند"\n'
    ).encode()
    parsed = _parse(tmp_path, settings, payload, "collide.po")

    singular = [
        n
        for n in parsed.nodes
        if n.translatable and not (n.locator_json or {}).get("plural")
    ]
    plural = [_plural_node(parsed)]
    assert len(singular) == 1
    assert singular[0].locator_json["source_forms"] == {
        "singular": "item",
        "plural": None,
    }
    assert singular[0].locator_json["plural_indices"] == []
    assert singular[0].locator_json["slot_indices"] == [0]
    assert singular[0].locator_json["nplurals"] == 2
    assert plural[0].locator_json["source_forms"] == {
        "singular": "item",
        "plural": "items",
    }
    # Only plural entries carry the distinguishing context key (singular entries keep the
    # existing `msgctxt`+`msgid` identity), so the two units can never collapse into one.
    assert plural[0].locator_json["context_key"]
    assert "context_key" not in singular[0].locator_json
    assert {s.natural_key for s in singular[0].segments}.isdisjoint(
        {s.natural_key for s in plural[0].segments}
    )


# ---------------------------------------------------------------------------
# 3. Export: original plural structure is reconstructed, index by index
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("forms", [2, 3, 6])
def test_plural_export_round_trips_both_forms_and_every_index(
    tmp_path: Path, forms: int
) -> None:
    settings = _settings(tmp_path, f"export{forms}.db")
    payload = FORMS_BY_COUNT[forms]()
    src = _write(tmp_path, payload, f"rt{forms}.po")
    parsed = parse_document_package(
        src,
        f"rt{forms}.po",
        source_locale="en-US",
        target_locale="fa",
        settings=settings,
    )
    node = _plural_node(parsed)
    targets = {ordinal: f"ترجمه {ordinal}" for ordinal in range(forms)}

    result = reconstruct_document_package(
        src,
        [
            NodeExportInput(
                node_id="n1",
                part_name=node.part_name,
                structural_path=node.structural_path,
                locator_json=node.locator_json,
                segments=[
                    (s.ordinal_in_node, 1, s.source_text, targets[s.ordinal_in_node])
                    for s in node.segments
                ],
            )
        ],
        detected_format="po",
        filename=f"rt{forms}.po",
        target_locale="fa",
        settings=settings,
    )

    text = result.output_bytes.decode("utf-8")

    # Both source forms are preserved verbatim.
    assert 'msgid "item"' in text
    assert 'msgid_plural "items"' in text
    # Each translation lands in exactly its own declared index.
    for ordinal in range(forms):
        assert f'msgstr[{ordinal}] "{targets[ordinal]}"' in text
    assert text.count("msgstr[") == forms
    # Header metadata (including the declared plural rule) is untouched.
    assert f'"Plural-Forms: nplurals={forms};' in text

    # Re-parsing the export recovers the same index set and values in the right slots.
    reparsed = load_catalog(text, f"rt{forms}.po")
    entry = next(e for e in reparsed.entries if not e.is_header)
    assert reparsed.declared_nplurals == forms
    assert {f.index: f.value for f in entry.msgstr_slots()} == targets


@pytest.mark.parametrize("forms", [2, 3, 6])
def test_plural_noop_export_is_byte_identical(tmp_path: Path, forms: int) -> None:
    settings = _settings(tmp_path, f"noop{forms}.db")
    payload = FORMS_BY_COUNT[forms]()
    src = _write(tmp_path, payload, f"noop{forms}.po")
    parsed = parse_document_package(
        src,
        f"noop{forms}.po",
        source_locale="en-US",
        target_locale="fa",
        settings=settings,
    )
    node = _plural_node(parsed)

    result = reconstruct_document_package(
        src,
        [],
        detected_format="po",
        filename=f"noop{forms}.po",
        target_locale="fa",
        settings=settings,
    )
    assert result.output_bytes == payload
    assert node.locator_json["nplurals"] == forms


def test_plural_export_refuses_out_of_range_ordinal(tmp_path: Path) -> None:
    """A target aimed at an undeclared index fails closed instead of inventing a form."""
    settings = _settings(tmp_path, "bad_slot.db")
    src = _write(tmp_path, po_plural_two_forms(), "two.po")
    parsed = parse_document_package(
        src, "two.po", source_locale="en-US", target_locale="fa", settings=settings
    )
    node = _plural_node(parsed)

    with pytest.raises(CatDomainError) as excinfo:
        reconstruct_document_package(
            src,
            [
                NodeExportInput(
                    node_id="n1",
                    part_name=node.part_name,
                    structural_path=node.structural_path,
                    locator_json=node.locator_json,
                    segments=[(3, 1, node.segments[0].source_text, "خارج از محدوده")],
                )
            ],
            detected_format="po",
            filename="two.po",
            target_locale="fa",
            settings=settings,
        )
    assert excinfo.value.code == DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED


# ---------------------------------------------------------------------------
# 4. Full API round trip for a 6-form catalog
# ---------------------------------------------------------------------------


def test_plural_six_form_api_round_trip(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "api6.db")
    app = create_app(settings)

    with TestClient(app) as client:
        res = client.post(
            "/api/v1/projects",
            json={
                "name": "Plural Six",
                "source_locale": "en-US",
                "target_locale": "fa",
            },
        )
        assert res.status_code in (200, 201), res.text
        project_id = res.json()["id"]

        res = client.post(
            f"/api/v1/projects/{project_id}/documents",
            files={"file": ("six.po", po_plural_six_forms(), PO_MEDIA_TYPE)},
        )
        assert res.status_code == 201, res.text
        document_id = res.json()["id"]

        res = client.get(f"/api/v1/documents/{document_id}/segments")
        assert res.status_code == 200, res.text
        segments = res.json()["items"]
        assert len(segments) == 6
        assert [s["source_plain"] for s in segments] == ["items"] * 6
        # The breadcrumb exposes both source forms; the form count is never guessed.
        assert (
            segments[0]["breadcrumb"] == "six.po / cart: item ⇄ items (plural, 6 forms)"
        )

        for ordinal, segment in enumerate(segments):
            res = client.put(
                f"/api/v1/segments/{segment['id']}/target",
                json={
                    "target_text": f"صورت {ordinal}",
                    "status": "translated",
                    "based_on_revision_no": segment["current_revision_no"],
                    "idempotency_key": f"six-save-{ordinal}",
                    "origin": "human",
                },
            )
            assert res.status_code == 200, res.text

        res = client.post(
            f"/api/v1/documents/{document_id}/export",
            json={"require_all_confirmed": False},
        )
        assert res.status_code == 200, res.text
        report = res.json()
        out = client.get(
            f"/api/v1/artifacts/{report['export_artifact_id']}/download"
        ).content
        text = out.decode("utf-8")

        assert 'msgid "item"' in text
        assert 'msgid_plural "items"' in text
        for ordinal in range(6):
            assert f'msgstr[{ordinal}] "صورت {ordinal}"' in text
        assert text.count("msgstr[") == 6

        # The exported catalog is still a valid 6-form catalog when re-parsed.
        catalog = load_catalog(text, "six.po")
        assert catalog.declared_nplurals == 6
        entry = next(e for e in catalog.entries if not e.is_header)
        assert {f.index: f.value for f in entry.msgstr_slots()} == {
            ordinal: f"صورت {ordinal}" for ordinal in range(6)
        }

        assert json.dumps({"nplurals": 6}, ensure_ascii=False) == '{"nplurals": 6}'
