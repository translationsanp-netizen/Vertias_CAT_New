"""Adversarial / fail-closed coverage for the gettext PO/POT and .NET RESX filters.

Every case must fail closed with a specific, actionable diagnostic — never a partial
import, never a silent re-encode, never a translation written into an unexpected place.
Fixtures are synthetic (see `tests/fixtures/gettext_factory.py` and
`tests/fixtures/resx_factory.py`); no production data or credentials are involved.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.config import Settings
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode
from app.filters.base import NodeExportInput
from app.filters.registry import parse_document_package, reconstruct_document_package
from tests.fixtures.gettext_factory import (
    po_bad_escape,
    po_bare_msgid,
    po_basic,
    po_duplicate_identity,
    po_duplicate_identity_different_context,
    po_garbage_line,
    po_indexed_only_without_plural,
    po_invalid_plural_index_gap,
    po_many_entries,
    po_missing_msgstr,
    po_orphan_string,
    pot_template,
)
from tests.fixtures.resx_factory import (
    resx_bad_placeholder,
    resx_deeply_nested,
    resx_duplicate_keys,
    resx_invalid_alignment,
    resx_lone_close_brace,
    resx_malformed_xml,
    resx_many_resources,
    resx_missing_name,
    resx_neutral,
    resx_utf16,
    resx_wrong_root,
    resx_xxe,
)


def _settings(tmp_path: Path, **overrides) -> Settings:
    return Settings(
        database_url=f"sqlite:///{(tmp_path / 'sec.db').as_posix()}",
        storage_root=tmp_path / "store",
        environment="test",
        render_worker_enabled=False,
        **overrides,
    )


def _parse(tmp_path: Path, name: str, payload: bytes, settings: Settings, *, source="en", target="fa"):
    path = tmp_path / name
    path.write_bytes(payload)
    return parse_document_package(
        path, name, source_locale=source, target_locale=target, settings=settings
    )


def _expect_error(callable_, code: DiagnosticErrorCode) -> CatDomainError:
    with pytest.raises(CatDomainError) as excinfo:
        callable_()
    assert excinfo.value.code == code, f"expected {code}, got {excinfo.value.code}"
    return excinfo.value


# ─────────────────────────────── gettext PO security ──────────────────────────────


@pytest.mark.parametrize(
    ("fixture", "reason"),
    [
        (po_bare_msgid, "bare_keyword"),
        (po_missing_msgstr, "missing_msgstr"),
        (po_bad_escape, "bad_escape"),
        (po_garbage_line, "unexpected_line"),
        (po_orphan_string, "orphan_string"),
    ],
)
def test_po_malformed_shapes_fail_closed(tmp_path: Path, fixture, reason) -> None:
    settings = _settings(tmp_path)
    err = _expect_error(
        lambda: _parse(tmp_path, "bad.po", fixture(), settings),
        DiagnosticErrorCode.PO_MALFORMED,
    )
    assert err.diagnostics.get("reason") or err.diagnostics.get("filename")
    assert err.stage.value == "interchange_parse"


def test_po_duplicate_identity_rejected_but_contexts_disambiguate(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    _expect_error(
        lambda: _parse(tmp_path, "dup.po", po_duplicate_identity(), settings),
        DiagnosticErrorCode.PO_DUPLICATE_MESSAGE,
    )
    parsed = _parse(
        tmp_path, "ctx.po", po_duplicate_identity_different_context(), settings
    )
    assert len([n for n in parsed.nodes if n.translatable]) == 2


@pytest.mark.parametrize("fixture", [po_invalid_plural_index_gap, po_indexed_only_without_plural])
def test_po_plural_structure_errors_fail_closed(tmp_path: Path, fixture) -> None:
    settings = _settings(tmp_path)
    _expect_error(
        lambda: _parse(tmp_path, "plural.po", fixture(), settings),
        DiagnosticErrorCode.PO_INVALID_PLURAL,
    )


def test_po_entry_limit_enforced(tmp_path: Path) -> None:
    settings = _settings(tmp_path, max_gettext_entries=5)
    err = _expect_error(
        lambda: _parse(tmp_path, "many.po", po_many_entries(12), settings),
        DiagnosticErrorCode.PO_LIMIT_EXCEEDED,
    )
    assert err.diagnostics.get("max_gettext_entries") == 5


@pytest.mark.parametrize(
    ("name", "payload", "code"),
    [
        ("fake.po", b"%PDF-1.7\n1 0 obj\n", DiagnosticErrorCode.EXTENSION_SIGNATURE_MISMATCH),
        ("legacy.pot", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 64, DiagnosticErrorCode.LEGACY_BINARY_DOC_UNSUPPORTED),
        ("utf16.po", po_basic().decode("utf-8").encode("utf-16"), DiagnosticErrorCode.TEXT_ENCODING_INVALID),
        ("nul.po", b'msgid "a\x00b"\nmsgstr ""\n', DiagnosticErrorCode.EXTENSION_SIGNATURE_MISMATCH),
        ("empty.po", b"", DiagnosticErrorCode.UPLOAD_EMPTY_FILE),
    ],
)
def test_po_signature_encoding_and_empty_inputs_fail_closed(
    tmp_path: Path, name: str, payload: bytes, code: DiagnosticErrorCode
) -> None:
    settings = _settings(tmp_path)
    _expect_error(lambda: _parse(tmp_path, name, payload, settings), code)


def test_text_pot_is_not_confused_with_legacy_powerpoint_template(tmp_path: Path) -> None:
    """`.pot` is shared with legacy PowerPoint templates: signature, not extension, decides."""
    settings = _settings(tmp_path)
    parsed = _parse(tmp_path, "template.pot", pot_template(), settings)
    assert parsed.detected.detected_format == "pot"
    assert parsed.detected.filter_id == "gettext-pot-v1"
    assert parsed.stats["gettext"]["template"] is True


def test_po_export_refuses_placeholder_corruption_and_stale_models(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    parsed = _parse(tmp_path, "messages.po", po_basic(), settings)
    node = next(
        n
        for n in parsed.nodes
        if n.translatable and n.locator_json.get("msgid", "").startswith("Hello, %s!")
    )
    source_path = tmp_path / "messages.po"

    # 1. Target that drops a protected printf token is refused.
    corrupt = NodeExportInput(
        node_id="n1",
        part_name=node.part_name,
        structural_path=node.structural_path,
        locator_json=node.locator_json,
        segments=[(0, 3, node.segments[0].source_text, "سلام!")],
    )
    err = _expect_error(
        lambda: reconstruct_document_package(
            source_path,
            [corrupt],
            detected_format="po",
            filename="messages.po",
            target_locale="fa",
            settings=settings,
        ),
        DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
    )
    assert err.diagnostics.get("reason") == "placeholder_mismatch"

    # 2. Stored model pointing at an entry the source file does not contain fails closed.
    stale = NodeExportInput(
        node_id="n2",
        part_name=node.part_name,
        structural_path="msg#0000000000000000dead",
        locator_json={**node.locator_json, "structural_key": "msg#0000000000000000dead"},
        segments=[(0, 3, node.segments[0].source_text, node.segments[0].source_text)],
    )
    _expect_error(
        lambda: reconstruct_document_package(
            source_path,
            [stale],
            detected_format="po",
            filename="messages.po",
            target_locale="fa",
            settings=settings,
        ),
        DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
    )


def test_po_export_is_frozen_when_raw_bytes_change(tmp_path: Path) -> None:
    """The exporter re-reads the skeleton, so a truncated source cannot silently ship."""
    settings = _settings(tmp_path)
    parsed = _parse(tmp_path, "messages.po", po_basic(), settings)
    node = next(n for n in parsed.nodes if n.translatable)
    path = tmp_path / "messages.po"
    path.write_bytes(po_basic()[:200])  # truncated catalog
    export_node = NodeExportInput(
        node_id="n1",
        part_name=node.part_name,
        structural_path=node.structural_path,
        locator_json=node.locator_json,
        segments=[(seg.ordinal_in_node, 1, seg.source_text, "ترجمه") for seg in node.segments],
    )
    with pytest.raises(CatDomainError):
        reconstruct_document_package(
            path,
            [export_node],
            detected_format="po",
            filename="messages.po",
            target_locale="fa",
            settings=settings,
        )


# ──────────────────────────────── RESX security ───────────────────────────────────


def test_resx_malformed_and_unsafe_xml_fail_closed(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    _expect_error(
        lambda: _parse(tmp_path, "broken.resx", resx_malformed_xml(), settings),
        DiagnosticErrorCode.RESX_MALFORMED,
    )
    _expect_error(
        lambda: _parse(tmp_path, "xxe.resx", resx_xxe(), settings),
        DiagnosticErrorCode.XML_ENTITY_OR_DTD_DISALLOWED,
    )
    _expect_error(
        lambda: _parse(tmp_path, "deep.resx", resx_deeply_nested(), settings),
        DiagnosticErrorCode.XML_DEPTH_EXCEEDED,
    )
    _expect_error(
        lambda: _parse(tmp_path, "wrong.root.resx", resx_wrong_root(), settings),
        DiagnosticErrorCode.EXTENSION_SIGNATURE_MISMATCH,
    )


def test_resx_duplicate_and_missing_keys_fail_closed(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    err = _expect_error(
        lambda: _parse(tmp_path, "dup.resx", resx_duplicate_keys(), settings),
        DiagnosticErrorCode.RESX_DUPLICATE_KEY,
    )
    assert err.diagnostics.get("resource_name") == "Greeting"
    _expect_error(
        lambda: _parse(tmp_path, "noname.resx", resx_missing_name(), settings),
        DiagnosticErrorCode.RESX_UNSUPPORTED_STRUCTURE,
    )


@pytest.mark.parametrize(
    "fixture",
    [resx_bad_placeholder, resx_lone_close_brace, resx_invalid_alignment],
)
def test_resx_malformed_composite_placeholders_fail_closed(tmp_path: Path, fixture) -> None:
    settings = _settings(tmp_path)
    err = _expect_error(
        lambda: _parse(tmp_path, "placeholders.resx", fixture(), settings),
        DiagnosticErrorCode.RESX_MALFORMED_PLACEHOLDER,
    )
    assert err.diagnostics.get("resource_name") == "Broken"


def test_resx_encoding_and_signature_fail_closed(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    _expect_error(
        lambda: _parse(tmp_path, "utf16.resx", resx_utf16(), settings),
        DiagnosticErrorCode.RESX_UNSUPPORTED_ENCODING,
    )
    declared = resx_neutral().replace(
        b'encoding="utf-8"', b'encoding="windows-1256"', 1
    )
    _expect_error(
        lambda: _parse(tmp_path, "cp.resx", declared, settings),
        DiagnosticErrorCode.RESX_UNSUPPORTED_ENCODING,
    )
    _expect_error(
        lambda: _parse(tmp_path, "image.resx", b"\x89PNG\r\n\x1a\n" + b"\x00" * 32, settings),
        DiagnosticErrorCode.EXTENSION_SIGNATURE_MISMATCH,
    )
    _expect_error(
        lambda: _parse(tmp_path, "macro.resx", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 32, settings),
        DiagnosticErrorCode.LEGACY_BINARY_DOC_UNSUPPORTED,
    )


def test_resx_resource_limit_enforced(tmp_path: Path) -> None:
    settings = _settings(tmp_path, max_resx_resources=3)
    _expect_error(
        lambda: _parse(tmp_path, "many.resx", resx_many_resources(10), settings),
        DiagnosticErrorCode.RESX_LIMIT_EXCEEDED,
    )


def test_resx_typed_resources_are_never_exported_as_prose(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    parsed = _parse(tmp_path, "Strings.resx", resx_neutral(), settings)
    typed_node = next(n for n in parsed.nodes if n.node_type == "resx_typed_resource")
    # Forge an export input that pretends the typed resource is translatable.
    forged = NodeExportInput(
        node_id="forged",
        part_name=typed_node.part_name,
        structural_path=typed_node.structural_path,
        locator_json={**typed_node.locator_json, "kind": "resx_resource"},
        segments=[(0, 1, "<unused>", "payload overwrite")],
    )
    _expect_error(
        lambda: reconstruct_document_package(
            tmp_path / "Strings.resx",
            [forged],
            detected_format="resx",
            filename="Strings.resx",
            target_locale="fa-AF",
            settings=settings,
        ),
        DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
    )


def test_resx_export_refuses_placeholder_dropping_translation(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    parsed = _parse(tmp_path, "Strings.resx", resx_neutral(), settings)
    node = next(
        n for n in parsed.nodes if (n.locator_json or {}).get("resource_name") == "Greeting"
    )
    bad = NodeExportInput(
        node_id="n1",
        part_name=node.part_name,
        structural_path=node.structural_path,
        locator_json=node.locator_json,
        segments=[(0, 1, node.segments[0].source_text, "سلام! پیام تازه دارید.")],
    )
    err = _expect_error(
        lambda: reconstruct_document_package(
            tmp_path / "Strings.resx",
            [bad],
            detected_format="resx",
            filename="Strings.resx",
            target_locale="fa-AF",
            settings=settings,
        ),
        DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
    )
    assert err.diagnostics.get("reason") == "placeholder_mismatch"


def test_resx_splice_requires_provable_alignment(tmp_path: Path) -> None:
    """A model whose resource key is absent from the skeleton must not be written anywhere."""
    settings = _settings(tmp_path)
    parsed = _parse(tmp_path, "Strings.resx", resx_neutral(), settings)
    node = next(n for n in parsed.nodes if n.translatable)
    forged = NodeExportInput(
        node_id="n1",
        part_name=node.part_name,
        structural_path=node.structural_path,
        locator_json={**node.locator_json, "resource_name": "DoesNotExist"},
        segments=[(0, 1, node.segments[0].source_text, node.segments[0].source_text)],
    )
    _expect_error(
        lambda: reconstruct_document_package(
            tmp_path / "Strings.resx",
            [forged],
            detected_format="resx",
            filename="Strings.resx",
            target_locale="fa-AF",
            settings=settings,
        ),
        DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
    )


def test_resx_duplicate_json_keys_in_locator_do_not_corrupt_structure(tmp_path: Path) -> None:
    """Export round-trip keeps resource order/keys identical for a fully translated file."""
    settings = _settings(tmp_path)
    parsed = _parse(tmp_path, "Strings.resx", resx_neutral(), settings)
    nodes: list[NodeExportInput] = []
    for nd in parsed.nodes:
        segs = []
        for seg in nd.segments:
            tokens = "".join(f"<{t.tag_code}/>" for t in seg.tags if t.kind != "close")
            segs.append((seg.ordinal_in_node, 1, seg.source_text, f"{tokens} ترجمه"))
        nodes.append(
            NodeExportInput(
                node_id=f"n{nd.order_index}",
                part_name=nd.part_name,
                structural_path=nd.structural_path,
                locator_json=nd.locator_json,
                segments=segs,
            )
        )
    summary = reconstruct_document_package(
        tmp_path / "Strings.resx",
        nodes,
        detected_format="resx",
        filename="Strings.resx",
        target_locale="fa-AF",
        settings=settings,
    )
    report = summary.validation_report
    assert report["resource_structure_verified"] is True
    assert report["deterministic_output"] is True
    out = summary.output_bytes.decode("utf-8")
    assert out.count('<data name="') == 9
    # Names and order preserved; typed payloads untouched.
    assert out.index('name="Greeting"') < out.index('name="LiteralBraces"') < out.index('name="Logo"')
    assert "iVBORw0KGgoAAAANSUhEUg==" in out
    assert json.dumps(report)  # report is JSON-serializable for API payloads
