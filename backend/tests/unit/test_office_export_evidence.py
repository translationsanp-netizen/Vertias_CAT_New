"""Phase 15 office-export evidence tests.

The DOCX/XLSX/PPTX exporters now record the checks they genuinely perform (package integrity,
relationship targets, content types, untouched bytes, source immutability, re-inserted
placeholders) so the Phase 14 projection can surface them instead of reporting "not recorded".

These tests pin the properties that make that evidence trustworthy:

* every recorded flag corresponds to a check the exporter really executed, on a real export;
* a check that never ran leaves no key, and the projection reports ``unavailable``;
* a recorded zero is a *verified* zero, not an unexecuted check (``passed`` with zero items);
* a failed outcome can never be projected as ``passed``;
* nothing confidential (source text, target text, internal paths, digests) reaches the report;
* the Phase 14 projection/manifest contract is unchanged for reports that predate Phase 15.
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import zipfile
from pathlib import Path
from typing import Any

import docx
import openpyxl
import pytest
from app.config import Settings
from app.domain.delivery_evidence import CHECK_RULES, build_document_evidence
from app.domain.diagnostics import CatDomainError
from app.filters.base import NodeExportInput
from app.filters.office_evidence import (
    assert_source_unchanged,
    capture_source_fingerprint,
    collect_placeholder_texts,
    merge_placeholder_counts,
    verify_placeholder_integrity,
)
from app.filters.registry import parse_document_package, reconstruct_document_package
from pptx import Presentation

# ── helpers ────────────────────────────────────────────────────────────────

_EN_SOURCE_TEXT = "Grant disbursement requires Finance approval."
_TRANSLATED_TEXT = "پرداخت کمک مالی به تایید مالی نیاز دارد."


#: One node carrying the *same* protected placeholder twice. The parser gives each occurrence
#: its own tag code, so the exporter must expect two occurrences in the delivered part.
_DUPLICATED_PLACEHOLDER_TEXT = "Pay {amount} then {amount} again"


def _build_duplicate_xlsx(path: Path) -> Path:
    wb = openpyxl.Workbook()
    wb.active["A1"] = _DUPLICATED_PLACEHOLDER_TEXT
    wb.save(path)
    return path


def _build_duplicate_pptx(path: Path) -> Path:
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[1])
    slide.shapes.title.text = _DUPLICATED_PLACEHOLDER_TEXT
    prs.save(path)
    return path


def _build_duplicate_docx(path: Path) -> Path:
    document = docx.Document()
    document.add_paragraph(_DUPLICATED_PLACEHOLDER_TEXT)
    document.save(path)
    return path


def _export_inputs_dropping_second_occurrence(parsed: Any) -> list[NodeExportInput]:
    """Translate every segment while dropping its *second* `<ph2/>` occurrence.

    This is the real-world shape of the defect: a translation that keeps `{amount}` once where
    the source carried it twice. With set-membership verification the dropped occurrence went
    unnoticed; with occurrence counting the export must fail.
    """
    out: list[NodeExportInput] = []
    for nd in parsed.nodes:
        segs: list[tuple[int, int, str, str]] = []
        for seg in nd.segments:
            if seg.source_plain.strip() and "<ph2/>" in seg.source_text:
                segs.append(
                    (
                        seg.ordinal_in_node,
                        1,
                        seg.source_text,
                        seg.source_text.replace("<ph2/>", ""),
                    )
                )
            else:
                segs.append((seg.ordinal_in_node, 0, seg.source_text, ""))
        out.append(
            NodeExportInput(
                node_id=f"node-{nd.order_index}",
                part_name=nd.part_name,
                structural_path=nd.structural_path,
                locator_json=nd.locator_json,
                segments=segs,
            )
        )
    return out


def _export_inputs(parsed: Any, translated: bool) -> list[NodeExportInput]:
    """Build export inputs, keeping every inline tag intact in the "translation"."""
    out: list[NodeExportInput] = []
    for nd in parsed.nodes:
        segs: list[tuple[int, int, str, str]] = []
        for seg in nd.segments:
            if translated and seg.source_plain.strip():
                # Prefixing the tagged source preserves <phN/>/<gN> pairs while proving the
                # translated text was written, which is what ``verified_targets`` counts.
                segs.append((seg.ordinal_in_node, 1, seg.source_text, seg.source_text + " AFL"))
            else:
                segs.append((seg.ordinal_in_node, 0, seg.source_text, ""))
        out.append(
            NodeExportInput(
                node_id=f"node-{nd.order_index}",
                part_name=nd.part_name,
                structural_path=nd.structural_path,
                locator_json=nd.locator_json,
                segments=segs,
            )
        )
    return out


def _build_xlsx(path: Path) -> Path:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Budget"
    ws["A1"] = _EN_SOURCE_TEXT
    ws["B1"] = "Fiscal year {{fy}} allocation"
    wb.save(path)
    return path


def _build_pptx(path: Path) -> Path:
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[1])
    slide.shapes.title.text = _EN_SOURCE_TEXT
    slide.placeholders[1].text = "Report for {{year}}"
    prs.save(path)
    return path


def _build_docx(path: Path) -> Path:
    document = docx.Document()
    document.add_paragraph(_EN_SOURCE_TEXT)
    document.add_paragraph("Amount requested: {amount} USD")
    document.save(path)
    return path


def _export(
    source: Path,
    *,
    fmt: str,
    settings: Settings,
    translated: bool,
    locale: str = "fa-AF",
) -> Any:
    parsed = parse_document_package(source, source.name, source_locale="en-US", settings=settings)
    return reconstruct_document_package(
        source,
        _export_inputs(parsed, translated),
        detected_format=fmt,
        filename=source.name,
        target_locale=locale,
        settings=settings,
    )


def _check(block: dict[str, Any], check_id: str) -> dict[str, Any]:
    return next(item for item in block["checks"] if item["id"] == check_id)


# ── source-integrity primitive ─────────────────────────────────────────────


def test_unchanged_source_passes_and_records_no_digest(tmp_path: Path) -> None:
    source = tmp_path / "artifact.xlsx"
    source.write_bytes(b"immutable export input")

    fingerprint = capture_source_fingerprint(source)
    # Editing the fingerprint's own copy is impossible (frozen dataclass), and the check is a
    # plain hash comparison of the file it was taken from.
    assert_source_unchanged(fingerprint, source, format_label=".xlsx")
    assert fingerprint.sha256 == hashlib.sha256(b"immutable export input").hexdigest()
    assert fingerprint.size_bytes == len(b"immutable export input")


def test_mutated_source_raises_hash_mismatch(tmp_path: Path) -> None:
    source = tmp_path / "artifact.xlsx"
    source.write_bytes(b"original bytes")
    fingerprint = capture_source_fingerprint(source)
    source.write_bytes(b"tampered bytes")

    with pytest.raises(CatDomainError) as exc:
        assert_source_unchanged(fingerprint, source, format_label=".xlsx")
    assert exc.value.code.value == "ARTIFACT_HASH_MISMATCH"


def test_missing_source_raises_artifact_missing(tmp_path: Path) -> None:
    source = tmp_path / "artifact.docx"
    source.write_bytes(b"bytes")
    fingerprint = capture_source_fingerprint(source)
    source.unlink()

    with pytest.raises(CatDomainError) as exc:
        assert_source_unchanged(fingerprint, source, format_label=".docx")
    assert exc.value.code.value == "ARTIFACT_MISSING"


# ── placeholder primitive ──────────────────────────────────────────────────


def test_collect_placeholder_texts_reads_both_registry_dialects_as_counts() -> None:
    registry = {
        "ph1": {  # DOCX parser dialect
            "native_ref": {"slot_kind": "placeholder", "protected_text": "{amount}"},
            "protected_text": "{amount}",
        },
        "ph2": {  # shared filter helper dialect (XLSX / PPTX)
            "native_ref": {"kind": "placeholder", "raw": "{{year}}"},
            "protected_text": "{{year}}",
        },
        # The same literal placeholder appearing twice in one node gets two tag codes; the
        # collector must report *two* occurrences, not one membership flag.
        "ph3": {
            "native_ref": {"slot_kind": "placeholder", "protected_text": "{amount}"},
            "protected_text": "{amount}",
        },
        "xml1": {  # structural slot: internal markup, must NOT be treated as a placeholder
            "native_ref": {"slot_kind": "inline_xml_in_run", "element_xml": "<w:br/>"},
            "protected_text": "<w:br/>",
        },
    }
    assert collect_placeholder_texts(registry) == {"{amount}": 2, "{{year}}": 1}
    assert collect_placeholder_texts({}) == {}
    assert collect_placeholder_texts(None) == {}


def test_merge_placeholder_counts_accumulates_across_nodes() -> None:
    """Two paragraphs that each carry `{amount}` add up to two expected occurrences."""
    per_part: dict[str, int] = {}
    merge_placeholder_counts(per_part, {"{amount}": 1})
    merge_placeholder_counts(per_part, {"{amount}": 1, "{{name}}": 1})
    assert per_part == {"{amount}": 2, "{{name}}": 1}


def _package_with(parts: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, content in parts.items():
            zf.writestr(name, content)
    return buf.getvalue()


def test_placeholder_integrity_counts_occurrences_not_membership() -> None:
    """Two expected, one delivered must fail — the previous set-based check passed silently."""
    package = _package_with(
        {
            "word/document.xml": "<document>Amount {amount} due</document>",
            "word/header1.xml": "<hdr>Header {{name}}</hdr>",
        }
    )
    settings = Settings(storage_root=Path("/tmp/unused-store"))

    assert verify_placeholder_integrity(
        package, {"word/document.xml": {"{amount}": 1}}, settings=settings
    ) == (True, 1)
    # Present, but only once where twice was expected → failure, not silence.
    assert verify_placeholder_integrity(
        package, {"word/document.xml": {"{amount}": 2}}, settings=settings
    ) == (False, 2)
    # Repeated occurrences that really are there all pass.
    assert verify_placeholder_integrity(
        package,
        {"word/document.xml": {"{amount}": 1}, "word/header1.xml": {"{{name}}": 1}},
        settings=settings,
    ) == (True, 2)
    # Part absent from the package → failure.
    assert verify_placeholder_integrity(
        package, {"word/missing.xml": {"{amount}": 1}}, settings=settings
    ) == (False, 0)
    # Nothing to check is a verified zero, and it is still reported as such.
    assert verify_placeholder_integrity(
        package, {"word/document.xml": {}}, settings=settings
    ) == (True, 0)


def test_placeholder_integrity_tolerates_untouched_copies() -> None:
    """More occurrences than expected is not a defect: untouched paragraphs keep their own."""
    package = _package_with({"word/document.xml": "<document>{x} and {x} and {x}</document>"})
    settings = Settings(storage_root=Path("/tmp/unused-store"))
    assert verify_placeholder_integrity(
        package, {"word/document.xml": {"{x}": 2}}, settings=settings
    ) == (True, 2)


def test_placeholder_integrity_uses_the_hardened_xml_path() -> None:
    """Placeholder verification must not become a weaker second parser.

    The shared hardened path raises typed domain errors for a DOCTYPE/ENTITY payload, an
    oversized part and excessive nesting. Each must propagate instead of the check quietly
    reading the part with a permissive parser (or reporting a plain ``False``).
    """
    settings = Settings(storage_root=Path("/tmp/unused-store"), max_xml_depth=4)

    dtd_package = _package_with(
        {
            "word/document.xml": (
                '<!DOCTYPE document [<!ENTITY x "{amount}">]>'
                "<document>&x; {amount}</document>"
            )
        }
    )
    with pytest.raises(CatDomainError) as dtd_exc:
        verify_placeholder_integrity(
            dtd_package, {"word/document.xml": {"{amount}": 1}}, settings=settings
        )
    assert dtd_exc.value.code.value == "XML_ENTITY_OR_DTD_DISALLOWED"

    deep_package = _package_with(
        {"word/document.xml": "<a>" * 8 + "{amount}" + "</a>" * 8}
    )
    with pytest.raises(CatDomainError) as depth_exc:
        verify_placeholder_integrity(
            deep_package, {"word/document.xml": {"{amount}": 1}}, settings=settings
        )
    assert depth_exc.value.code.value == "XML_DEPTH_EXCEEDED"

    oversized = Settings(storage_root=Path("/tmp/unused-store"), max_single_xml_bytes=32)
    size_package = _package_with({"word/document.xml": "<d>{amount}</d>" + " " * 64})
    with pytest.raises(CatDomainError) as size_exc:
        verify_placeholder_integrity(
            size_package, {"word/document.xml": {"{amount}": 1}}, settings=oversized
        )
    assert size_exc.value.code.value == "XML_PART_TOO_LARGE"


# ── exporter-side evidence: real exports ───────────────────────────────────


@pytest.mark.parametrize(
    ("fmt", "builder", "locale"),
    [
        ("docx", _build_docx, "fa-AF"),
        ("xlsx", _build_xlsx, "fa-AF"),
        ("pptx", _build_pptx, "ps-AF"),
    ],
)
def test_noop_export_records_verified_zeroes(
    tmp_path: Path, fmt: str, builder: Any, locale: str
) -> None:
    settings = Settings(storage_root=tmp_path / "store")
    source = builder(tmp_path / f"source.{fmt}")

    summary = _export(source, fmt=fmt, settings=settings, translated=False, locale=locale)
    report = summary.validation_report

    # Zero-change export: bytes are the source bytes, so nothing was re-written.
    assert summary.output_bytes == source.read_bytes()
    assert summary.modified_parts == []
    assert report["valid"] is True
    # Package-integrity layers really ran.
    assert report["archive_integrity_verified"] is True
    assert report["structure_inventory_equal"] is True
    assert report["relationship_targets_verified"] is True
    assert report["content_types_verified"] is True
    assert report["untouched_bytes_verified"] is True
    assert report["source_sha256_unchanged"] is True
    # Verified zeroes, recorded rather than omitted: no translated target, no inserted slot.
    assert report["verified_targets"] == 0
    assert report["placeholders_intact"] is True
    assert report["verified_placeholders"] == 0
    assert report["modified_parts"] == []


@pytest.mark.parametrize(
    ("fmt", "builder", "locale"),
    [
        ("docx", _build_docx, "fa-AF"),
        ("xlsx", _build_xlsx, "fa-AF"),
        ("pptx", _build_pptx, "ps-AF"),
    ],
)
def test_translated_export_records_counted_evidence(
    tmp_path: Path, fmt: str, builder: Any, locale: str
) -> None:
    settings = Settings(storage_root=tmp_path / "store")
    source = builder(tmp_path / f"source.{fmt}")

    summary = _export(source, fmt=fmt, settings=settings, translated=True, locale=locale)
    report = summary.validation_report

    assert report["valid"] is True
    assert summary.modified_parts, "the fixture must produce a real modification"
    # Each modified part is excluded from the byte-identical count, so the counter must drop.
    assert report["verified_byte_identical_parts"] >= 1
    # A real translation was written, so the counter is positive (not a vacuous pass).
    assert report["verified_targets"] >= 1
    # The fixture carries a protected placeholder re-inserted into the delivered part.
    assert report["placeholders_intact"] is True
    assert report["verified_placeholders"] >= 1
    assert report["source_sha256_unchanged"] is True
    assert report["modified_parts"] == sorted(summary.modified_parts)


def test_counters_match_the_package_that_was_written(tmp_path: Path) -> None:
    """The recorded counts are checkable against the bytes, not self-reported numbers."""
    settings = Settings(storage_root=tmp_path / "store")
    source = _build_xlsx(tmp_path / "bytes.xlsx")
    summary = _export(source, fmt="xlsx", settings=settings, translated=True)
    report = summary.validation_report

    with zipfile.ZipFile(io.BytesIO(summary.output_bytes)) as zf_out, zipfile.ZipFile(source) as zf_src:
        names_out = {n for n in zf_out.namelist() if not n.endswith("/")}
        names_src = {n for n in zf_src.namelist() if not n.endswith("/")}
        identical = sum(1 for n in names_src if zf_src.read(n) == zf_out.read(n))

    assert names_out == names_src
    assert report["checked_entries"] == len(names_out)
    assert report["verified_byte_identical_parts"] == identical
    assert report["verified_byte_identical_parts"] + len(summary.modified_parts) == len(names_src)


def test_source_mutation_during_export_fails_closed(tmp_path: Path, monkeypatch: Any) -> None:
    """A source that changes mid-export cannot yield a green delivery."""
    settings = Settings(storage_root=tmp_path / "store")
    source = _build_xlsx(tmp_path / "mutating.xlsx")

    import app.filters.xlsx.exporter as xlsx_exporter

    real_validate = xlsx_exporter.validate_reconstructed_opc_package

    def _validate_then_mutate(**kwargs: Any) -> dict[str, Any]:
        report = real_validate(**kwargs)
        source.write_bytes(source.read_bytes() + b"\x00")
        return report

    monkeypatch.setattr(xlsx_exporter, "validate_reconstructed_opc_package", _validate_then_mutate)

    with pytest.raises(CatDomainError) as exc:
        _export(source, fmt="xlsx", settings=settings, translated=True)
    assert exc.value.code.value == "ARTIFACT_HASH_MISMATCH"


def test_placeholder_check_fails_the_export_when_a_slot_is_lost(
    tmp_path: Path, monkeypatch: Any
) -> None:
    """A recorded failure must abort the export, never be persisted as evidence of success."""
    settings = Settings(storage_root=tmp_path / "store")
    source = _build_docx(tmp_path / "lost.docx")

    import app.filters.docx.validator as docx_validator

    monkeypatch.setattr(
        docx_validator,
        "verify_placeholder_integrity",
        lambda *_a, **_k: (False, 1),
    )

    with pytest.raises(CatDomainError) as exc:
        _export(source, fmt="docx", settings=settings, translated=True)
    assert exc.value.code.value == "EXPORT_PACKAGE_VALIDATION_FAILED"


# ── duplicate placeholders (review finding: multiplicity) ──────────────────

_DUPLICATE_CASES = [
    ("docx", _build_duplicate_docx, "fa-AF"),
    ("xlsx", _build_duplicate_xlsx, "fa-AF"),
    ("pptx", _build_duplicate_pptx, "ps-AF"),
]


@pytest.mark.parametrize(("fmt", "builder", "locale"), _DUPLICATE_CASES)
def test_duplicate_placeholders_are_counted_and_verified(
    tmp_path: Path, fmt: str, builder: Any, locale: str
) -> None:
    """A slot that appears twice in the source must be counted twice and verified twice."""
    settings = Settings(storage_root=tmp_path / "store")
    source = builder(tmp_path / f"duplicate.{fmt}")

    summary = _export(source, fmt=fmt, settings=settings, translated=True, locale=locale)
    report = summary.validation_report

    assert report["placeholders_intact"] is True
    assert report["verified_placeholders"] == 2, report["verified_placeholders"]
    # The repeated occurrences really are in the delivered bytes, not just in the report.
    with zipfile.ZipFile(io.BytesIO(summary.output_bytes)) as zf:
        delivered = "".join(zf.read(n).decode("utf-8") for n in zf.namelist() if n.endswith(".xml"))
    assert delivered.count("{amount}") == 2


@pytest.mark.parametrize(("fmt", "builder", "locale"), _DUPLICATE_CASES)
def test_valid_repeated_placeholders_keep_the_export_green(
    tmp_path: Path, fmt: str, builder: Any, locale: str
) -> None:
    """Repetition is not a defect: preserving both occurrences must still pass every check."""
    settings = Settings(storage_root=tmp_path / "store")
    source = builder(tmp_path / f"repeated.{fmt}")

    summary = _export(source, fmt=fmt, settings=settings, translated=True, locale=locale)

    block = _block(summary.validation_report, fmt)
    assert _check(block, "placeholders_verified")["status"] == "passed"
    assert block["counts"]["failed"] == 0
    assert summary.validation_report["valid"] is True


@pytest.mark.parametrize(("fmt", "builder", "locale"), _DUPLICATE_CASES)
def test_dropping_one_of_two_identical_placeholders_fails_the_export(
    tmp_path: Path, fmt: str, builder: Any, locale: str
) -> None:
    """Regression: set membership used to pass here because `{amount}` was still present once."""
    settings = Settings(storage_root=tmp_path / "store")
    source = builder(tmp_path / f"dropped.{fmt}")
    parsed = parse_document_package(source, source.name, source_locale="en-US", settings=settings)

    with pytest.raises(CatDomainError) as exc:
        reconstruct_document_package(
            source,
            _export_inputs_dropping_second_occurrence(parsed),
            detected_format=fmt,
            filename=source.name,
            target_locale=locale,
            settings=settings,
        )
    # Fails at the placeholder-integrity layer specifically, not somewhere incidental.
    assert exc.value.code.value == "EXPORT_PACKAGE_VALIDATION_FAILED"
    assert "placeholder" in str(getattr(exc.value, "message", exc.value)).lower()


# ── report confidentiality ─────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("fmt", "builder"),
    [("docx", _build_docx), ("xlsx", _build_xlsx), ("pptx", _build_pptx)],
)
def test_report_leaks_no_text_paths_or_digests(tmp_path: Path, fmt: str, builder: Any) -> None:
    settings = Settings(storage_root=tmp_path / "store")
    source = builder(tmp_path / f"confidential.{fmt}")
    summary = _export(source, fmt=fmt, settings=settings, translated=True)

    serialized = json.dumps(summary.validation_report, ensure_ascii=False)

    assert _EN_SOURCE_TEXT not in serialized
    assert _TRANSLATED_TEXT not in serialized
    assert "AFL" not in serialized
    # No filesystem paths, no digest-shaped values.
    assert str(tmp_path) not in serialized
    assert not re.search(r"\b[0-9a-f]{64}\b", serialized)
    # Only booleans, bounded counters and part names are stored.
    for key, value in summary.validation_report.items():
        assert isinstance(value, (bool, int, str, list)), (key, type(value))
        if isinstance(value, str):
            assert "/" in value or key in {"format"}, (key, value)


# ── Phase 14 projection over the new evidence ──────────────────────────────


def _block(report: dict[str, Any], fmt: str = "docx") -> dict[str, Any]:
    return build_document_evidence(
        validation_report=report,
        file_format=fmt,
        export_format=fmt,
        recorded_at=None,
    )


@pytest.mark.parametrize(
    ("fmt", "builder"),
    [("docx", _build_docx), ("xlsx", _build_xlsx), ("pptx", _build_pptx)],
)
def test_projection_exposes_the_new_evidence_as_passed(
    tmp_path: Path, fmt: str, builder: Any
) -> None:
    settings = Settings(storage_root=tmp_path / "store")
    source = builder(tmp_path / f"projection.{fmt}")
    summary = _export(source, fmt=fmt, settings=settings, translated=True)

    block = _block(summary.validation_report, fmt)

    for check_id in (
        "structure_validated",
        "structure_reparse",
        "structure_components",
        "structure_untouched_bytes",
        "placeholders_verified",
        "translation_applied",
        "source_unchanged",
    ):
        assert _check(block, check_id)["status"] == "passed", check_id
    assert block["counts"]["failed"] == 0
    assert block["counts"]["warning"] == 0


def test_missing_field_is_unavailable_and_never_passed() -> None:
    """A pre-Phase-15 report must not gain a passed check it never recorded."""
    legacy = {
        "valid": True,
        "checked_xml_parts": 16,
        "checked_relationships": 19,
        "verified_byte_identical_parts": 15,
        "modified_parts": ["word/document.xml"],
    }
    block = _block(legacy, "docx")

    assert _check(block, "structure_validated")["status"] == "passed"  # legacy key present
    for check_id in (
        "structure_reparse",
        "structure_untouched_bytes",
        "placeholders_verified",
        "translation_applied",
        "source_unchanged",
    ):
        assert _check(block, check_id)["status"] == "unavailable", check_id


def test_recorded_failure_can_never_project_as_passed() -> None:
    block = _block(
        {
            "valid": True,
            "archive_integrity_verified": False,
            "relationship_targets_verified": False,
            "content_types_verified": True,
            "placeholders_intact": False,
            "source_sha256_unchanged": False,
        },
        "xlsx",
    )
    assert _check(block, "structure_validated")["status"] == "failed"
    assert _check(block, "placeholders_verified")["status"] == "failed"
    assert _check(block, "source_unchanged")["status"] == "failed"
    assert block["status"] == "failed"
    assert block["counts"]["passed"] == 0


def test_zero_count_is_distinct_from_unexecuted() -> None:
    verified_zero = _block({"valid": True, "verified_targets": 0}, "docx")
    never_ran = _block({"valid": True}, "docx")

    zero_check = _check(verified_zero, "translation_applied")
    assert zero_check["status"] == "passed"
    assert "zero affected items" in zero_check["summary"]
    assert zero_check["observations"] == {"verified_targets": 0}

    missing_check = _check(never_ran, "translation_applied")
    assert missing_check["status"] == "unavailable"
    # No observations at all: an unexecuted check produces no evidence values.
    assert "observations" not in missing_check
    assert "recorded_in" not in missing_check


def test_projection_contract_keys_are_unchanged() -> None:
    """Phase 15 adds evidence values, not schema: the block shape is Phase 14's."""
    legacy = _block({"valid": True}, "docx")
    enriched = _block(
        {"valid": True, "verified_targets": 3, "source_sha256_unchanged": True}, "docx"
    )

    assert set(enriched) == set(legacy)
    assert enriched["evidence_schema_version"] == legacy["evidence_schema_version"]
    assert [c["id"] for c in enriched["checks"]] == [c["id"] for c in legacy["checks"]]
    allowed_keys = {key for rule in CHECK_RULES for key in rule.keys}
    for check in enriched["checks"]:
        assert set(check) <= {
            "id",
            "category",
            "label",
            "status",
            "summary",
            "recorded_in",
            "observations",
        }
        # Only allowlisted report keys are referenced, never raw values from the report.
        for key in check.get("recorded_in") or []:
            assert key in allowed_keys, key
        for value in (check.get("observations") or {}).values():
            assert isinstance(value, (bool, int)), value
