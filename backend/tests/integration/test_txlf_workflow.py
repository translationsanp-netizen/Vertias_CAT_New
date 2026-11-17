"""Wordfast TXLF specialist workflow — import, state, inline codes and export guarantees.

Everything here runs through the platform entry points (``parse_document_package`` /
``reconstruct_document_package``), i.e. the same code ``export_document_native`` uses. Fixtures
are synthetic reproductions of the verified genuine-file shapes (see
``tests/fixtures/txlf_factory.py`` and ``docs/txlf-wordfast-workflow.md`` §0); no live Wordfast
installation, no Wordfast account and no vendor API is involved.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from app.config import Settings
from app.db.models import ExportDelivery, ProcessingJob
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode
from app.filters.base import NodeExportInput
from app.filters.registry import parse_document_package, reconstruct_document_package
from app.filters.txlf.dialect import TXLF_NS, txlf_evidence
from app.filters.txlf.segments import (
    ADAPTATION_STATES,
    IMPORTABLE_STATES,
    KNOWN_STATES,
    NON_IMPORTABLE_STATES,
    PLATFORM_STATUS_TO_TXLF_STATE,
    SPEC_STATES,
)
from app.main import create_app
from fastapi.testclient import TestClient
from lxml import etree
from sqlalchemy import select, text
from sqlalchemy.orm import Session
from tests.fixtures.mqxliff_factory import basic_mqxliff
from tests.fixtures.mxliff_factory import basic_mxliff
from tests.fixtures.sdlxliff_factory import basic_sdlxliff
from tests.fixtures.txlf_factory import (
    GS4TR_NS,
    XLIFF_NS,
    basic_txlf,
    duplicate_unit_id_txlf,
    inline_codes_txlf,
    invalid_target_language_txlf,
    many_units_txlf,
    memoq_named_txlf,
    missing_target_language_txlf,
    missing_unit_id_txlf,
    mixed_language_files_txlf,
    plain_xliff_txlf,
    seg_source_txlf,
    state_variant_txlf,
    unknown_state_txlf,
    xliff2_named_txlf,
)
from tests.fixtures.xliff_factory import basic_xliff

IT_IT = "it-IT"
TXLF_MEDIA = "application/x-txlf+xml"


def _settings(tmp_path: Path) -> Settings:
    return Settings(
        database_url=f"sqlite:///{(tmp_path / 'txlf.db').as_posix()}",
        storage_root=tmp_path / "store",
        environment="test",
        render_worker_enabled=False,
    )


def _write(tmp_path: Path, payload: str, name: str = "fixture.txlf") -> Path:
    path = tmp_path / name
    path.write_text(payload, encoding="utf-8")
    return path


def _parse(path: Path, settings: Settings, *, target: str | None = IT_IT):
    return parse_document_package(
        path,
        path.name,
        source_locale="en-US",
        target_locale=target,
        settings=settings,
    )


def _nodes(result, *, append: str = " NUOVO", skip_first: bool = False):
    out: list[NodeExportInput] = []
    for index, node in enumerate(result.nodes):
        if not node.translatable or not node.segments:
            continue
        segments = []
        for seg in node.segments:
            text = "" if (skip_first and index == 0) else (seg.initial_target or "") + append
            segments.append((seg.ordinal_in_node, 1 if text else 0, seg.source_text, text))
        out.append(
            NodeExportInput(
                node_id=str(node.order_index),
                part_name=node.part_name,
                structural_path=node.structural_path,
                locator_json=node.locator_json,
                segments=segments,
                statuses=["translated"] * len(segments),
            )
        )
    return out


def _export(path: Path, nodes, settings: Settings, *, target_locale: str = IT_IT):
    return reconstruct_document_package(
        path,
        nodes,
        detected_format="txlf",
        filename=path.name,
        target_locale=target_locale,
        settings=settings,
    )


# ── 1. dialect detection ─────────────────────────────────────────────────


def test_txlf_is_detected_from_gs4tr_usage(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, basic_txlf())
    detected = _parse(path, settings).detected
    assert detected.detected_format == "txlf"
    assert detected.filter_id == "txlf-wordfast-v1"
    assert detected.canonical_extension == ".txlf"
    warnings = [w["code"] for w in detected.package_warnings]
    assert "txlf.dialect_detected" in warnings


def test_gs4tr_evidence_is_usage_based(tmp_path: Path) -> None:
    root = etree.fromstring(basic_txlf().encode())
    evidence = txlf_evidence(root)
    assert evidence
    assert any("uuid" in item or "wordcount" in item for item in evidence)
    # A bare namespace declaration is not evidence.
    bare = etree.fromstring(
        f'<xliff version="1.2" xmlns="{XLIFF_NS}" xmlns:gs4tr="{TXLF_NS}">'
        '<file original="a" source-language="en-US" target-language="it-IT">'
        "<body><trans-unit id=\"1\"><source>x</source></trans-unit></body></file></xliff>".encode()
    )
    assert txlf_evidence(bare) == []


def test_genuine_txlf_renamed_to_xlf_is_still_detected(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, basic_txlf(), "renamed.xlf")
    assert _parse(path, settings).detected.detected_format == "txlf"


def test_plain_xliff_renamed_to_txlf_is_refused(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, plain_xliff_txlf())
    with pytest.raises(CatDomainError) as excinfo:
        parse_document_package(
            path, path.name, source_locale="en-US", target_locale=IT_IT, settings=settings
        )
    error = excinfo.value
    assert error.code is DiagnosticErrorCode.TXLF_DIALECT_UNRECOGNIZED
    assert error.diagnostics["reason"] == "no_gs4tr_usage"
    assert "generic XLIFF filter" in (error.recovery_hint or "")


@pytest.mark.parametrize(
    ("payload_factory", "expected_format"),
    [(memoq_named_txlf, "memoQ"), (xliff2_named_txlf, "XLIFF")],
)
def test_sibling_dialects_are_never_misread_as_txlf(
    tmp_path: Path, payload_factory, expected_format: str
) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, payload_factory())
    with pytest.raises(CatDomainError) as excinfo:
        parse_document_package(
            path, path.name, source_locale="en-US", target_locale=IT_IT, settings=settings
        )
    assert excinfo.value.code in {
        DiagnosticErrorCode.TXLF_DIALECT_UNRECOGNIZED,
        DiagnosticErrorCode.TXLF_UNSUPPORTED_VERSION,
    }


# ── 2. structure and identity ────────────────────────────────────────────


def test_units_and_segments_are_modelled_with_stable_identity(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, basic_txlf())
    result = _parse(path, settings)
    keys = [node.structural_path for node in result.nodes]
    assert keys == [
        "guide.html::1-1-1",
        "guide.html::1-1-2",
        "guide.html::1-1-3",
        "guide.html::1-1-4",
    ]
    translatable = [node for node in result.nodes if node.translatable]
    assert [node.structural_path for node in translatable] == [
        "guide.html::1-1-1",
        "guide.html::1-1-2",
    ]
    # Re-parsing yields the same identities (deterministic, not document-order-free).
    assert [n.structural_path for n in _parse(path, settings).nodes] == keys


def test_protected_units_are_not_offered_for_translation(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, basic_txlf())
    result = _parse(path, settings)
    protected = {n.structural_path: n for n in result.nodes if not n.translatable}
    assert set(protected) == {"guide.html::1-1-3", "guide.html::1-1-4"}
    assert protected["guide.html::1-1-3"].locator_json["reason"] == "gs4tr_locked"
    assert protected["guide.html::1-1-4"].locator_json["reason"] == "translate_no"


def test_group_hierarchy_is_reported_as_context(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, basic_txlf())
    result = _parse(path, settings)
    primary = result.nodes[0]
    assert primary.breadcrumb.startswith("guide.html / trans-unit 1-1-1")


def test_seg_source_units_become_one_segment_per_mark(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, seg_source_txlf())
    result = _parse(path, settings)
    first = result.nodes[0]
    assert len(first.segments) == 2
    assert first.locator_json["segment_mids"] == {"0": "1", "1": "2"}
    assert [seg.initial_target for seg in first.segments] == ["Uno.", "Due tre."]
    # The second unit has marks but no target: two empty segments, no invented text.
    second = result.nodes[1]
    assert [seg.initial_target for seg in second.segments] == ["", ""]


def test_missing_unit_id_is_refused(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, missing_unit_id_txlf())
    with pytest.raises(CatDomainError) as excinfo:
        _parse(path, settings)
    assert excinfo.value.code is DiagnosticErrorCode.TXLF_MISSING_UNIT_ID


def test_duplicate_unit_id_is_refused(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, duplicate_unit_id_txlf())
    with pytest.raises(CatDomainError) as excinfo:
        _parse(path, settings)
    assert excinfo.value.code is DiagnosticErrorCode.TXLF_DUPLICATE_UNIT_ID


# ── 3. state model ───────────────────────────────────────────────────────


def test_state_vocabulary_is_explicit() -> None:
    # The OASIS XLIFF 1.2 §3.3.1 state domain: all ten documented values, `translated` included.
    assert SPEC_STATES == {
        "final",
        "needs-adaptation",
        "needs-l10n",
        "needs-review-adaptation",
        "needs-review-l10n",
        "needs-review-translation",
        "needs-translation",
        "new",
        "signed-off",
        "translated",
    }
    assert len(SPEC_STATES) == 10
    # No vendor-specific state is assumed to carry translatable content.
    assert KNOWN_STATES == SPEC_STATES
    assert IMPORTABLE_STATES <= KNOWN_STATES
    # Importable and non-importable states partition the known domain exactly: no state is
    # silently dropped, and no unknown value can become importable.
    assert IMPORTABLE_STATES | NON_IMPORTABLE_STATES == KNOWN_STATES
    assert IMPORTABLE_STATES & NON_IMPORTABLE_STATES == set()
    # Only `new` / `needs-translation` assert "there is no translation to carry over".
    assert NON_IMPORTABLE_STATES == {"new", "needs-translation"}
    # States the spec describes as outstanding work *on an existing translation* are importable.
    assert {
        "needs-adaptation",
        "needs-l10n",
        "needs-review-adaptation",
        "needs-review-l10n",
        "needs-review-translation",
    } <= IMPORTABLE_STATES
    assert PLATFORM_STATUS_TO_TXLF_STATE == {
        "draft": "needs-translation",
        "translated": "translated",
        "confirmed": "final",
        "reviewed": "signed-off",
    }


def test_imported_targets_carry_their_state(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, basic_txlf())
    result = _parse(path, settings)
    by_key = {node.structural_path: node for node in result.nodes}
    assert by_key["guide.html::1-1-1"].segments[0].initial_status == "translated"
    assert by_key["guide.html::1-1-2"].segments[0].initial_status == "reviewed"
    assert result.stats["txlf"]["targets_imported"] == 2


IMPORTED_STATUS_BY_STATE = {
    # The target text exists; `final`/`signed-off` are the reviewed/approved states.
    "final": "reviewed",
    "needs-adaptation": "translated",
    "needs-l10n": "translated",
    "needs-review-adaptation": "translated",
    "needs-review-l10n": "translated",
    "needs-review-translation": "translated",
    "signed-off": "reviewed",
    "translated": "translated",
}


@pytest.mark.parametrize(
    ("state", "expected_status"),
    sorted(IMPORTED_STATUS_BY_STATE.items()),
    ids=sorted(IMPORTED_STATUS_BY_STATE),
)
def test_every_translation_bearing_state_is_imported(
    tmp_path: Path, state: str, expected_status: str
) -> None:
    """Target content shipped under any documented "translation exists" state is imported."""
    settings = _settings(tmp_path)
    path = _write(tmp_path, state_variant_txlf(state))
    result = _parse(path, settings)
    segment = result.nodes[0].segments[0]
    # The text is carried over verbatim (not blanked, not replaced with the source).
    assert segment.initial_target == "Apri il menu delle impostazioni."
    assert segment.initial_origin == "import"
    # Outstanding adaptation/review work is never promoted to a confirmed platform status.
    assert segment.initial_status == expected_status
    assert result.stats["txlf"]["targets_imported"] == 2
    assert result.stats["txlf"]["targets_state_skipped"] == 0
    codes = {w["code"] for w in result.warnings}
    assert "txlf.target_state_not_imported" not in codes
    # Outstanding adaptation work is reported rather than silently presented as finished.
    if state in ADAPTATION_STATES:
        assert "txlf.adaptation_state_imported" in codes
        assert result.stats["txlf"]["adaptation_state_targets"] == 1
    else:
        assert "txlf.adaptation_state_imported" not in codes
        assert result.stats["txlf"]["adaptation_state_targets"] == 0


@pytest.mark.parametrize("state", sorted(NON_IMPORTABLE_STATES))
def test_states_without_a_translation_are_not_imported(tmp_path: Path, state: str) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, state_variant_txlf(state))
    result = _parse(path, settings)
    segment = result.nodes[0].segments[0]
    assert segment.initial_target == ""
    assert segment.initial_status == ""
    assert result.stats["txlf"]["targets_state_skipped"] == 1
    assert "txlf.target_state_not_imported" in {w["code"] for w in result.warnings}
    # These are known OASIS states, so they are not reported as unknown values.
    assert result.stats["txlf"]["unknown_state_units"] == 0
    assert "txlf.unknown_state_preserved" not in {w["code"] for w in result.warnings}


def test_adaptation_states_survive_a_no_op_export(tmp_path: Path) -> None:
    """Importing an adaptation-state target never rewrites the document on a no-op export."""
    settings = _settings(tmp_path)
    for state in ("needs-adaptation", "needs-l10n", "needs-review-adaptation"):
        path = _write(tmp_path, state_variant_txlf(state), f"{state}.txlf")
        assert _parse(path, settings).stats["txlf"]["targets_imported"] == 2
        summary = _export(path, [], settings)
        assert summary.output_bytes == path.read_bytes()
        assert f'state="{state}"'.encode() in summary.output_bytes


def test_unknown_state_is_not_imported_and_preserved(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, unknown_state_txlf())
    result = _parse(path, settings)
    first = result.nodes[0]
    assert first.segments[0].initial_target == ""
    assert result.stats["txlf"]["unknown_state_units"] == 1
    assert "txlf.unknown_state_preserved" in {w["code"] for w in result.warnings}
    # The unknown value is never "corrected" on a no-op export.
    summary = _export(path, [], settings)
    assert summary.output_bytes == path.read_bytes()
    assert b'translated-by-robot' in summary.output_bytes


def test_needs_translation_target_is_not_imported(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    payload = basic_txlf().replace('state="translated"', 'state="needs-translation"', 1)
    path = _write(tmp_path, payload)
    result = _parse(path, settings)
    assert result.nodes[0].segments[0].initial_target == ""
    assert "txlf.target_state_not_imported" in {w["code"] for w in result.warnings}


# ── 4. inline codes ──────────────────────────────────────────────────────


def test_inline_vocabulary_is_extracted_and_matched(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, inline_codes_txlf())
    result = _parse(path, settings)
    tagged = [node.segments[0].initial_target for node in result.nodes]
    assert tagged[0] == "Apri il menu <g1>Impostazioni</g1>."
    assert tagged[1] == "Premi <g1>Salva</g1> ora."
    assert tagged[2] == "Totale <ph1/> elementi <x1/> qui."


def test_inline_codes_survive_export_verbatim(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, inline_codes_txlf())
    result = _parse(path, settings)

    summary = _export(path, _nodes(result, append=" OK"), settings)
    exported = etree.fromstring(summary.output_bytes)
    targets = exported.findall(f".//{{{XLIFF_NS}}}target")
    # `bpt`/`ept` ids, ctype and payload are re-emitted as they were.
    assert targets[1].find(f"{{{XLIFF_NS}}}bpt").get("ctype") == "x-bold"
    assert targets[1].find(f"{{{XLIFF_NS}}}bpt").text == "<b>"
    assert targets[1].find(f"{{{XLIFF_NS}}}ept").text == "</b>"
    assert targets[2].find(f"{{{XLIFF_NS}}}ph").text == "{0}"


def test_tag_losing_translation_is_refused(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, inline_codes_txlf())
    result = _parse(path, settings)
    nodes = _nodes(result, append="")
    # Drop the inline code from the first segment (a classic tag-loss defect).
    ordinal, rev, src, _dropped = nodes[0].segments[0]
    nodes[0] = NodeExportInput(
        node_id=nodes[0].node_id,
        part_name=nodes[0].part_name,
        structural_path=nodes[0].structural_path,
        locator_json=nodes[0].locator_json,
        segments=[(ordinal, rev, src, "Apri il menu Impostazioni.")],
        statuses=["translated"],
    )
    with pytest.raises(CatDomainError) as excinfo:
        _export(path, nodes, settings)
    error = excinfo.value
    assert error.code is DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED
    assert "inline codes" in error.message


# ── 5. export guarantees ─────────────────────────────────────────────────


def test_zero_change_export_is_byte_identical(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, basic_txlf())
    before = path.read_bytes()
    summary = _export(path, [], settings)
    assert summary.output_bytes == before
    assert summary.validation_report["no_op"] is True
    assert summary.validation_report["byte_identical"] is True
    assert summary.validation_report["target_language_validated"] is True
    assert path.read_bytes() == before  # the source file is never modified


def test_zero_change_export_keeps_a_utf8_bom(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = tmp_path / "bom.txlf"
    path.write_bytes(b"\xef\xbb\xbf" + basic_txlf().encode())
    summary = _export(path, [], settings)
    assert summary.output_bytes == path.read_bytes()
    assert summary.output_bytes.startswith(b"\xef\xbb\xbf")


def test_changed_export_rewrites_only_the_changed_target(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, basic_txlf())
    result = _parse(path, settings)
    summary = _export(path, _nodes(result, append=" NUOVO"), settings)
    assert summary.validation_report["no_op"] is False
    assert summary.export_format == "txlf"
    assert summary.media_type == "application/x-txlf+xml; charset=utf-8"
    assert summary.canonical_extension == ".txlf"
    assert summary.validation_report["units_rewritten"] == 2

    original = etree.fromstring(path.read_bytes())
    exported = etree.fromstring(summary.output_bytes)
    # <source> is byte-stable for every unit.
    assert [el.text for el in original.iter(f"{{{XLIFF_NS}}}source")] == [
        el.text for el in exported.iter(f"{{{XLIFF_NS}}}source")
    ]
    # The header/skeleton, phase and tool blocks survive untouched.
    for tag in ("skl", "internal-file", "phase", "tool", "note", "alt-trans"):
        assert etree.tostring(original.find(f".//{{{XLIFF_NS}}}{tag}")) == etree.tostring(
            exported.find(f".//{{{XLIFF_NS}}}{tag}")
        ), tag
    # The gs4tr whitespace element and every file attribute survive.
    assert exported.find(f".//{{{GS4TR_NS}}}ws") is not None
    assert exported.find(f"{{{XLIFF_NS}}}file").get(f"{{{GS4TR_NS}}}uuid") == (
        original.find(f"{{{XLIFF_NS}}}file").get(f"{{{GS4TR_NS}}}uuid")
    )


def test_locked_and_translate_no_units_stay_byte_identical(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, basic_txlf())
    result = _parse(path, settings)
    summary = _export(path, _nodes(result), settings)
    original = etree.fromstring(path.read_bytes())
    exported = etree.fromstring(summary.output_bytes)

    def _unit(root, unit_id):
        for tu in root.iter(f"{{{XLIFF_NS}}}trans-unit"):
            if tu.get("id") == unit_id:
                return tu
        raise AssertionError(unit_id)

    for unit_id in ("1-1-3", "1-1-4"):
        assert etree.tostring(_unit(original, unit_id)) == etree.tostring(
            _unit(exported, unit_id)
        )


def test_protected_unit_cannot_be_exported(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, basic_txlf())
    result = _parse(path, settings)
    protected = next(node for node in result.nodes if not node.translatable)
    with pytest.raises(CatDomainError) as excinfo:
        _export(
            path,
            [
                NodeExportInput(
                    node_id="x",
                    part_name=protected.part_name,
                    structural_path=protected.structural_path,
                    locator_json=protected.locator_json,
                    segments=[(0, 1, "Locked legal notice.", "Avviso")],
                    statuses=["translated"],
                )
            ],
            settings,
        )
    assert excinfo.value.code is DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED
    assert excinfo.value.diagnostics["reason"] == "protected_unit_has_node"


def test_changed_export_reimports_cleanly(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, basic_txlf())
    result = _parse(path, settings)
    summary = _export(path, _nodes(result, append=" NUOVO"), settings)
    out_path = tmp_path / "deliverable.txlf"
    out_path.write_bytes(summary.output_bytes)
    reparsed = _parse(out_path, settings)
    first = reparsed.nodes[0]
    assert first.segments[0].initial_target.endswith("NUOVO")
    assert first.segments[0].initial_origin == "import"


def test_export_is_deterministic(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, basic_txlf())
    result = _parse(path, settings)
    first = _export(path, _nodes(result, append=" NUOVO"), settings)
    second = _export(path, _nodes(result, append=" NUOVO"), settings)
    assert first.output_bytes == second.output_bytes


def test_multi_segment_targets_are_written_per_mark(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, seg_source_txlf())
    result = _parse(path, settings)
    summary = _export(path, _nodes(result, append=" OK"), settings)
    exported = etree.fromstring(summary.output_bytes)
    units = {tu.get("id"): tu for tu in exported.iter(f"{{{XLIFF_NS}}}trans-unit")}
    first_marks = {
        str(m.get("mid")): m
        for m in units["1-1-1"].iter(f"{{{XLIFF_NS}}}mrk")
        if str(m.get("mtype")) == "seg"
    }
    assert "".join(first_marks["1"].itertext()) == "Uno. OK"
    assert "".join(first_marks["2"].itertext()) == "Due tre. OK"
    # The second unit had no target: marks are created in source order, once.
    targets = [t for t in exported.iter(f"{{{XLIFF_NS}}}target")]
    assert len(targets) == 2
    assert [
        str(m.get("mid")) for m in targets[1] if str(m.get("mtype")) == "seg"
    ] == ["1", "2"]


def test_status_maps_to_xliff_state(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, basic_txlf())
    result = _parse(path, settings)
    nodes = _nodes(result, append=" NUOVO")
    nodes[0] = NodeExportInput(
        node_id=nodes[0].node_id,
        part_name=nodes[0].part_name,
        structural_path=nodes[0].structural_path,
        locator_json=nodes[0].locator_json,
        segments=nodes[0].segments,
        statuses=["reviewed"],
    )
    summary = _export(path, nodes, settings)
    exported = etree.fromstring(summary.output_bytes)
    state = exported.find(f".//{{{XLIFF_NS}}}target").get("state")
    assert state == "signed-off"


def test_unsupported_status_is_refused(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, basic_txlf())
    result = _parse(path, settings)
    nodes = _nodes(result, append=" NUOVO")
    nodes[0] = NodeExportInput(
        node_id=nodes[0].node_id,
        part_name=nodes[0].part_name,
        structural_path=nodes[0].structural_path,
        locator_json=nodes[0].locator_json,
        segments=nodes[0].segments,
        statuses=["signed-off-by-someone"],
    )
    with pytest.raises(CatDomainError) as excinfo:
        _export(path, nodes, settings)
    assert excinfo.value.code is DiagnosticErrorCode.TXLF_STATE_NOT_REPRESENTABLE


def test_stale_match_attributes_are_removed_only_on_rewritten_targets(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, basic_txlf())
    result = _parse(path, settings)
    summary = _export(path, _nodes(result, append=" NUOVO", skip_first=True), settings)
    exported = etree.fromstring(summary.output_bytes)
    units = {tu.get("id"): tu for tu in exported.iter(f"{{{XLIFF_NS}}}trans-unit")}
    # Unit 1-1-1 is untouched (no translation supplied): its match provenance is intact.
    untouched = units["1-1-1"].find(f"{{{XLIFF_NS}}}target")
    assert untouched.get("state-qualifier") == "x-no-match"
    assert untouched.get(f"{{{GS4TR_NS}}}score") == "-1"
    # Unit 1-1-2 was rewritten: the exact-match provenance of the replaced text is gone.
    rewritten = units["1-1-2"].find(f"{{{XLIFF_NS}}}target")
    assert rewritten.get("state-qualifier") is None
    assert rewritten.get(f"{{{GS4TR_NS}}}score") is None
    assert rewritten.get(f"{{{GS4TR_NS}}}repscore") is None


# ── 6. language integrity ────────────────────────────────────────────────


@pytest.mark.parametrize("declared", ["it-IT", "it-it", "IT_it"])
def test_matching_language_declarations_export(tmp_path: Path, declared: str) -> None:
    settings = _settings(tmp_path)
    payload = basic_txlf().replace('target-language="it-IT"', f'target-language="{declared}"')
    path = _write(tmp_path, payload)
    summary = _export(path, [], settings)
    assert summary.validation_report["target_language_validated"] is True
    assert summary.validation_report["languages"][0]["target_language"] == declared


@pytest.mark.parametrize("value", ["it-", "-it", "it--IT", "it IT", " it-IT", "it-IT "])
def test_malformed_declaration_is_refused(tmp_path: Path, value: str) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, invalid_target_language_txlf(value))
    with pytest.raises(CatDomainError) as excinfo:
        _export(path, [], settings)
    error = excinfo.value
    assert error.code is DiagnosticErrorCode.TXLF_TARGET_LANGUAGE_MISMATCH
    assert error.http_status == 422
    diagnostics = error.diagnostics
    assert diagnostics["reason"] == "target_language_malformed"
    assert diagnostics["bcp47_class"] == "invalid_syntax"
    assert diagnostics["rejected_target_languages"][0]["target_language"] == value


@pytest.mark.parametrize("value", ["und", "x-private", "i-klingon"])
def test_unusable_or_unsupported_declaration_is_refused_with_its_class(
    tmp_path: Path, value: str
) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, invalid_target_language_txlf(value))
    with pytest.raises(CatDomainError) as excinfo:
        _export(path, [], settings)
    assert excinfo.value.diagnostics["reason"] in {
        "target_language_unsupported",
        "target_language_unusable",
    }
    assert excinfo.value.diagnostics["bcp47_class"] in {
        "unsupported_form",
        "unusable_target",
    }


def test_missing_declaration_is_refused(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, missing_target_language_txlf())
    with pytest.raises(CatDomainError) as excinfo:
        _export(path, [], settings)
    assert excinfo.value.diagnostics["reason"] == "target_language_missing"


def test_mismatched_declaration_is_refused(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, basic_txlf(target="fr-FR"))
    with pytest.raises(CatDomainError) as excinfo:
        _export(path, [], settings)
    assert excinfo.value.diagnostics["reason"] == "target_language_mismatch"


def test_mixed_language_package_is_refused(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, mixed_language_files_txlf())
    with pytest.raises(CatDomainError) as excinfo:
        _export(path, [], settings)
    assert excinfo.value.diagnostics["reason"] == "mixed_target_languages"


def test_malformed_authoritative_locale_is_refused(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, basic_txlf())
    with pytest.raises(CatDomainError) as excinfo:
        _export(path, [], settings, target_locale="it-")
    assert excinfo.value.diagnostics["reason"] == "export_target_locale_malformed"
    assert excinfo.value.http_status == 422


def test_language_gate_runs_on_the_no_op_path(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, basic_txlf(target="fr-FR"))
    before = path.read_bytes()
    with pytest.raises(CatDomainError):
        _export(path, [], settings)
    assert path.read_bytes() == before


def test_declarations_are_never_rewritten(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, basic_txlf())
    result = _parse(path, settings)
    summary = _export(path, _nodes(result), settings)
    original = etree.fromstring(path.read_bytes())
    exported = etree.fromstring(summary.output_bytes)
    for attr in ("source-language", "target-language", "original", "datatype"):
        assert original.find(f"{{{XLIFF_NS}}}file").get(attr) == exported.find(
            f"{{{XLIFF_NS}}}file"
        ).get(attr)


# ── 7. limits ────────────────────────────────────────────────────────────


def test_trans_unit_limit_fails_closed(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    settings = settings.model_copy(update={"max_txlf_trans_units": 3})
    path = _write(tmp_path, many_units_txlf(5))
    with pytest.raises(CatDomainError) as excinfo:
        _parse(path, settings)
    assert excinfo.value.code is DiagnosticErrorCode.TXLF_LIMIT_EXCEEDED


# ── 8. platform integration (API, delivery record, capability reporting) ─


def _create_project(client: TestClient, name: str) -> str:
    res = client.post(
        "/api/v1/projects",
        json={"name": name, "source_locale": "en-US", "target_locale": IT_IT},
    )
    assert res.status_code in (200, 201), res.text
    return res.json()["id"]


def test_txlf_api_upload_translate_export_delivery_and_reimport(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    app = create_app(settings)
    with TestClient(app) as client:
        project_id = _create_project(client, "TXLF Export")
        res = client.post(
            f"/api/v1/projects/{project_id}/documents",
            files={"file": ("guide.txlf", basic_txlf().encode(), TXLF_MEDIA)},
        )
        assert res.status_code == 201, res.text
        doc = res.json()

        segments = client.get(f"/api/v1/documents/{doc['id']}/segments").json()["items"]
        # Two translatable units; the locked and translate="no" units are not offered.
        assert len(segments) == 2
        for index, segment in enumerate(segments):
            res = client.put(
                f"/api/v1/segments/{segment['id']}/target",
                json={
                    "target_text": f"Tradotto {index} — {segment['source_plain']}",
                    "status": "translated",
                    "based_on_revision_no": segment["current_revision_no"],
                    "idempotency_key": f"txlf-{index}",
                    "origin": "human",
                },
            )
            assert res.status_code == 200, res.text

        res = client.post(
            f"/api/v1/documents/{doc['id']}/export",
            json={"require_all_confirmed": False},
        )
        assert res.status_code == 200, res.text
        report = res.json()
        assert report["export_format"] == "txlf"
        assert report["export_filename"].endswith(".txlf")
        validation = report["validation"]
        assert validation["no_op"] is False
        assert validation["byte_identical"] is False
        assert validation["units_total"] == 4
        assert validation["protected_units"] == 2
        assert validation["units_rewritten"] == 2
        assert validation["segments_rewritten"] == 2
        assert validation["target_language_validated"] is True
        assert [f["target_language"] for f in validation["languages"]] == [IT_IT]

        out = client.get(
            f"/api/v1/artifacts/{report['export_artifact_id']}/download"
        ).content
        exported = etree.fromstring(out)
        targets = {
            tu.get("id"): tu.find(f"{{{XLIFF_NS}}}target")
            for tu in exported.iter(f"{{{XLIFF_NS}}}trans-unit")
        }
        assert "Tradotto 0" in "".join(targets["1-1-1"].itertext())
        # A 'translated' platform status maps to the XLIFF state TXLF actually ships.
        assert targets["1-1-1"].get("state") == "translated"
        # Protected units are untouched byte for byte.
        assert "".join(targets["1-1-3"].itertext()) == "Avviso legale bloccato."
        units = {tu.get("id"): tu for tu in exported.iter(f"{{{XLIFF_NS}}}trans-unit")}
        assert units["1-1-3"].get(f"{{{GS4TR_NS}}}locked") == "true"
        assert units["1-1-4"].get("translate") == "no"
        # Wordfast's own file-level counters/vendor attributes survive the rewrite.
        assert exported.find(f"{{{XLIFF_NS}}}file").get(f"{{{GS4TR_NS}}}uuid")

        with Session(app.state.db_manager.engine) as db:
            delivery = db.scalar(
                select(ExportDelivery).where(ExportDelivery.document_id == doc["id"])
            )
            assert delivery is not None
            assert delivery.export_format == "txlf"
            assert delivery.filename.endswith(".txlf")
            jobs = db.scalars(
                select(ProcessingJob).where(
                    ProcessingJob.source_file_version_id == doc["source_file_version_id"]
                )
            ).all()
            assert any(job.job_type == "export_document" for job in jobs)
            assert all(job.job_type != "export_txlf" for job in jobs)

        # Re-import the deliverable: identity is stable and the translations come back.
        project2 = _create_project(client, "TXLF Export Reimport")
        res = client.post(
            f"/api/v1/projects/{project2}/documents",
            files={"file": ("guide.txlf", out, TXLF_MEDIA)},
        )
        assert res.status_code == 201, res.text
        doc2 = res.json()
        reimported = client.get(f"/api/v1/documents/{doc2['id']}/segments").json()["items"]
        assert len(reimported) == 2
        assert all(
            (segment["target_text"] or "").startswith("Tradotto") for segment in reimported
        )
        with Session(app.state.db_manager.engine) as db:
            keys_a = {
                row[0]
                for row in db.execute(
                    text("SELECT natural_key FROM segments WHERE document_id = :d"),
                    {"d": doc["id"]},
                ).all()
            }
            keys_b = {
                row[0]
                for row in db.execute(
                    text("SELECT natural_key FROM segments WHERE document_id = :d"),
                    {"d": doc2["id"]},
                ).all()
            }
        assert keys_a == keys_b


def test_txlf_capability_reporting_is_honest(tmp_path: Path) -> None:
    from app.services.visual_preview_service import get_backend_visual_format_capability

    visual = get_backend_visual_format_capability("txlf")
    # Tier 2 (page-accurate visual rendering) is genuinely unsupported and says so.
    assert visual["support_status"] == "unsupported"
    assert visual["supported"] is False
    assert visual["canonical_extension"] == ".txlf"
    assert "Tier-1" in visual["fidelity_label"]

    # Tier 1 structural preview is real and names the honest limitations.
    settings = _settings(tmp_path)
    app = create_app(settings)
    with TestClient(app) as client:
        project_id = _create_project(client, "TXLF Preview")
        doc = client.post(
            f"/api/v1/projects/{project_id}/documents",
            files={"file": ("guide.txlf", basic_txlf().encode(), TXLF_MEDIA)},
        ).json()
        preview = client.get(f"/api/v1/documents/{doc['id']}/preview")
        assert preview.status_code == 200, preview.text
        body = preview.json()
        label = str(body.get("fidelity_label", ""))
        assert "Tier 1" in label and "TXLF" in label
        # A bilingual working file has no page geometry: no page preview is claimed.
        assert "no page" in label.lower() or "not a page-layout" in label.lower()


def test_txlf_does_not_change_sibling_bilingual_formats(tmp_path: Path) -> None:
    """Vendor files keep their own filters: adding TXLF is additive only."""
    settings = _settings(tmp_path)
    app = create_app(settings)
    cases = [
        ("plain.xlf", basic_xliff(), "application/x-xliff+xml", "xliff"),
        ("studio.sdlxliff", basic_sdlxliff(), "application/x-sdlxliff+xml", "sdlxliff"),
        ("memoq.mqxliff", basic_mqxliff(), "application/x-mqxliff+xml", "mqxliff"),
        ("phrase.mxliff", basic_mxliff(), "application/x-mxliff+xml", "mxliff"),
    ]
    with TestClient(app) as client:
        project_id = _create_project(client, "Sibling Formats")
        for name, payload, media, expected in cases:
            body = payload.encode("utf-8") if isinstance(payload, str) else payload
            res = client.post(
                f"/api/v1/projects/{project_id}/documents",
                files={"file": (name, body, media)},
            )
            assert res.status_code == 201, (name, res.text)
            detail = res.json()
            assert detail["format"] == expected, (name, detail)
            assert detail["filter_id"] != "txlf-wordfast-v1", name
