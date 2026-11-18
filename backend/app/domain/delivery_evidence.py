"""Sanitized delivery validation-evidence model (Phase 14).

Every native exporter already runs a post-reconstruction verification pass and persists its
findings in ``export_deliveries.validation_json``. Those reports are *internal*: the field
vocabulary is per-family (``no_op_byte_identical`` vs ``byte_identical_noop`` vs
``byte_identical``), some fields are counters, some are properties of the export strategy rather
than check outcomes, and several are only emitted on one of the two export paths. Dumping them
to a client would leak internals and — worse — would be misread.

This module is the single, explicit projection from those reports to a small, stable,
client-safe evidence model. It is a *reader*: it never re-runs validation, never writes to the
report, and never consults a filter. Everything it states is derived from a persisted row.

Truth rules (enforced by construction and asserted in the regression suite):

1. **Absence is never success.** A check whose report field is missing is ``unavailable``
   ("not recorded"), never ``passed``.
2. **Only allowlisted fields are read.** No raw ``validation_json`` is ever passed through, so
   an exporter cannot leak a new field by adding one.
3. **A ``False`` is only a failure when the field means "check outcome = False".** Several
   fields are properties (``changed_export_byte_identical`` is documented as "never claimed"),
   conditional (``utf8_bom_preserved`` when the file has no BOM, ``raw_compressed_streams_preserved``
   on the rewrite path) or inapplicable (``catalog_structure_verified`` is only evaluated for
   ``.xcstrings``). Those are reported as ``skipped`` or as attributes, never as failures.
4. **Failed checks are rare by design.** Most exporters raise a typed error instead of
   persisting a failing report, so a persisted delivery is normally all-pass. The ``failed``
   state exists because QA counters, the target-language gate and package integrity can
   legitimately record failures.
5. **No confidential content.** Only booleans, bounded integers, allowlisted tokens and a
   whitelisted projection of the target-language gate are exposed — never source or target
   text, file paths, message ids, stack traces or free-form notes.
6. **A zero counter is not a passed check.** ``qa_errors_count``/``qa_warnings_count`` are
   *findings counts*, not a record that a quality check ran: an export that never evaluated
   quality leaves both at ``0``. The quality check therefore passes only when the delivery
   carries the export-time quality-gate record the exporter writes alongside those counts
   (``validation_json["qa_gate"]``). Without that record a zero pair is ``unavailable`` — a
   recorded *positive* count on the other hand is real evidence and is reported as ``warning``
   or ``failed`` whatever its provenance.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

#: Delivery manifest schema emitted by this platform. ``1.0`` manifests remain readable: the
#: evidence block is strictly additive, and pre-1.1 packages keep their stored 1.0 manifest.
MANIFEST_SCHEMA_VERSION = "1.1"
SUPPORTED_MANIFEST_SCHEMA_VERSIONS: tuple[str, ...] = ("1.0", "1.1")

#: Version of the evidence block itself (independent of the manifest document version).
EVIDENCE_SCHEMA_VERSION = "1.1"


class EvidenceStatus(str, Enum):
    """Outcome vocabulary. Ordered by severity in :func:`worst_status`."""

    PASSED = "passed"
    FAILED = "failed"
    WARNING = "warning"
    SKIPPED = "skipped"
    UNAVAILABLE = "unavailable"


#: Category order used for rendering; also the client-facing grouping.
EVIDENCE_CATEGORIES: tuple[tuple[str, str], ...] = (
    ("structure", "Document structure and formatting"),
    ("source_integrity", "Source document integrity"),
    ("target_language", "Target language of the deliverable"),
    ("protected_content", "Protected content and metadata"),
    ("placeholders", "Placeholders and inline tags"),
    ("translation_applied", "Translated content"),
    ("determinism", "Output stability"),
    ("quality", "Quality checks"),
)
_CATEGORY_LABELS = dict(EVIDENCE_CATEGORIES)

#: Human-readable descriptions of what each category means. Deliberately jargon-free.
CATEGORY_DESCRIPTIONS: dict[str, str] = {
    "structure": "The reconstructed file opens correctly and keeps its original structure.",
    "source_integrity": "The source document was not modified while the translation was produced.",
    "target_language": "The delivered file is labelled with the target language it actually contains.",
    "protected_content": "Protected, locked and tool-specific content was carried over unchanged.",
    "placeholders": "Variables, placeholders and inline formatting tags survived translation.",
    "translation_applied": "The translated content is present in the deliverable.",
    "determinism": "Re-exporting the same approved revision produces the same result.",
    "quality": "Quality checks performed before the document was released for delivery.",
}

#: Notes that accompany every evidence block. Stable strings (asserted in tests).
EVIDENCE_NOTES: tuple[str, ...] = (
    (
        "Evidence summarises the verification the export pipeline performed and recorded for "
        "each deliverable. A check that was not recorded is reported as unavailable — never as "
        "passed."
    ),
    (
        "Protected content, placeholder and structure checks are executed by the format "
        "specialist for each file type; a check that does not apply to a format is reported as "
        "not applicable."
    ),
    (
        "Deliverable SHA-256 checksums are re-verified against the stored file every time a "
        "package is downloaded."
    ),
)


# ── Sanitization primitives ───────────────────────────────────────────────────
_MAX_TEXT_LEN = 120
#: Rejected characters: angle brackets (tag/placeholder-shaped), control chars, quotes.
_UNSAFE_TEXT_RE = re.compile(r"[<>\x00-\x1f\x7f\"'`]")
_SAFE_TOKEN_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._:+/-]{0,118}$")

#: Allowlisted normalization-note tokens (closed vocabulary produced by the exporters).
_SAFE_NOTE_TOKENS = frozenset(
    {"untouched_bytes_preserved_verbatim", "value_spans_only_modified", "bom_preserved"}
)
_SAFE_NOTE_PREFIXES = ("encoding_preserved:",)

#: Target-language gate projection: only these sub-keys ever leave the server.
_GATE_SUBKEYS = ("result", "export_target_locale", "declarations_checked")

#: Export-time quality-gate record, written by ``document_service`` next to the QA counters.
#: Its presence is what distinguishes "the export evaluated quality and recorded nothing" from
#: "nobody recorded anything", which the bare counters cannot express.
QA_GATE_KEY = "qa_gate"
#: The only accepted value of the record's ``source`` field.
QA_GATE_SOURCE = "export_qa_gate"
_QA_GATE_SOURCES = frozenset({QA_GATE_SOURCE})


def _safe_text(value: Any) -> str | None:
    """Return ``value`` only when it is a short, plain, non-markup token; else ``None``."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text or len(text) > _MAX_TEXT_LEN:
        return None
    if _UNSAFE_TEXT_RE.search(text) or not _SAFE_TOKEN_RE.match(text):
        return None
    return text


def _safe_int(value: Any) -> int | None:
    """Bounded integer projection. Booleans are rejected (``bool`` is an ``int`` subclass)."""
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    if value < 0 or value > 1_000_000_000:
        return None
    return value


def _safe_bool(value: Any) -> bool | None:
    return value if isinstance(value, bool) else None


def _safe_notes(value: Any) -> list[str]:
    """Allowlisted, coded normalization notes only (never free-form exporter prose)."""
    if not isinstance(value, list):
        return []
    out: list[str] = []
    for raw in value:
        if not isinstance(raw, str):
            continue
        token = raw.strip()
        if (
            token in _SAFE_NOTE_TOKENS or token.startswith(_SAFE_NOTE_PREFIXES)
        ) and len(token) <= _MAX_TEXT_LEN:
            out.append(token)
    return sorted(set(out))


def sanitize_target_language_gate(gate: Any) -> dict[str, Any] | None:
    """Whitelisted projection of ``validation_report["target_language_gate"]``.

    The raw gate also carries per-part filenames; those stay server-side because they name
    internal skeleton parts. Only the outcome, the expected locale and the declarations are
    surfaced, and only when a declaration value is a safe locale-looking token.
    """
    if not isinstance(gate, Mapping):
        return None
    out: dict[str, Any] = {}
    for key in _GATE_SUBKEYS:
        if key == "declarations_checked":
            value = _safe_int(gate.get(key))
        else:
            value = _safe_text(gate.get(key))
        if value is not None:
            out[key] = value
    declarations = gate.get("declared_target_languages")
    if isinstance(declarations, list):
        cleaned: list[dict[str, str]] = []
        for entry in declarations:
            if not isinstance(entry, Mapping):
                continue
            declared = _safe_text(entry.get("declared"))
            canonical = _safe_text(entry.get("canonical"))
            if declared is None and canonical is None:
                continue
            item: dict[str, str] = {}
            if declared is not None:
                item["declared"] = declared
            if canonical is not None:
                item["canonical"] = canonical
            cleaned.append(item)
        if cleaned:
            out["declared_target_languages"] = cleaned[:4]
    return out or None


# ── Check definitions ────────────────────────────────────────────────────────
#: Check semantics.
#: ``all_flags`` — every *present* field must be a truthy outcome; any ``False`` is a failure.
#: ``count``     — presence proves the check ran; the value is a count of verified items.
#: ``flag_or_not_applicable`` — ``True`` passes, ``False`` means the check does not apply.
#: ``target_language`` — special projection of the target-language gate.
#: Delivery-format groups used to declare where a check can possibly apply. They mirror the
#: delivery-format constraint values in ``ck_deliveries_format``; membership was established from
#: the exporters' own report code, not assumed.
_OFFICE = frozenset({"docx", "xlsx", "pptx"})
_BILINGUAL = frozenset(
    {"xliff12", "xliff2", "xliff21", "xliff22", "sdlxliff", "mqxliff", "mxliff", "txlf"}
)
_RESOURCE = frozenset(
    {
        "po",
        "pot",
        "resx",
        "android_resources",
        "yaml",
        "json",
        "apple_strings",
        "apple_stringsdict",
        "xcstrings",
    }
)
_APPLE = frozenset({"apple_strings", "apple_stringsdict", "xcstrings"})
_XLIFF2 = frozenset({"xliff2", "xliff21", "xliff22"})


@dataclass(frozen=True)
class CheckRule:
    check_id: str
    category: str
    label: str
    keys: tuple[str, ...]
    semantics: str
    not_applicable_reason: str = ""
    description: str = ""
    #: Delivery formats the check can apply to. ``None`` means every format — the platform
    #: concept exists for any deliverable, so a missing record is a transparency gap rather
    #: than "not applicable".
    formats: frozenset[str] | None = None


CHECK_RULES: tuple[CheckRule, ...] = (
    # Structure ───────────────────────────────────────────────────────────────
    CheckRule(
        "structure_validated",
        "structure",
        "Export validation",
        (
            "valid",
            # Office package-integrity layers (Phase 15). Absent for other families, so their
            # verdict is unchanged; when present they are genuine outcomes of the OPC validator
            # and a recorded ``False`` fails the check.
            "archive_integrity_verified",
            "content_types_verified",
            "relationship_targets_verified",
        ),
        "all_flags",
        description="The exporter's own post-reconstruction validation verdict.",
    ),
    CheckRule(
        "structure_reparse",
        "structure",
        "Deliverable re-opens correctly",
        ("reparse_ok", "stories_reparse_ok", "python_docx_roundtrip_ok"),
        "all_flags",
        description="The written file was re-opened and re-parsed after export.",
    ),
    CheckRule(
        "structure_skeleton",
        "structure",
        "Format skeleton preserved",
        (
            "skeleton_verified",
            "structure_inventory_equal",
            "resource_structure_verified",
            "resource_inventory_verified",
            "unit_inventory_verified",
            "attributes_and_structure_verified",
            "plural_structure_verified",
        ),
        "all_flags",
    ),
    CheckRule(
        "structure_catalog",
        "structure",
        "String catalog structure",
        ("catalog_structure_verified",),
        "flag_or_not_applicable",
        not_applicable_reason=(
            "Catalog-key hierarchy validation only applies to JSON string catalogs; this "
            "deliverable is not one."
        ),
        formats=_APPLE,
    ),
    CheckRule(
        "structure_metadata",
        "structure",
        "Comments, styles and metadata preserved",
        (
            "preserved_metadata_verified",
            "comments_and_metadata_preserved",
            "comments_and_styles_preserved",
            "comments_and_unknown_elements_preserved",
            "typed_resources_preserved",
            "splice_only_modified_values",
            "translated_paths_isolated",
            "module_and_vendor_content_preserved",
        ),
        "all_flags",
    ),
    CheckRule(
        "structure_package_layout",
        "structure",
        "Package layout integrity",
        (
            "mimetype_first_and_stored",
            "all_designmap_hrefs_resolve",
            "unchanged_entry_payloads_and_metadata_match",
        ),
        "all_flags",
        description="Package-level rules (uncompressed mimetype entry, resolvable manifests, "
        "byte-identical unchanged entries).",
        formats=frozenset({"idml"}),
    ),
    CheckRule(
        "structure_untouched_bytes",
        "structure",
        "Untouched content left byte-identical",
        ("untouched_bytes_verified",),
        "all_flags",
    ),
    CheckRule(
        "structure_components",
        "structure",
        "Structural components verified",
        ("checked_xml_parts", "checked_entries", "verified_byte_identical_parts"),
        "count",
        formats=_OFFICE | {"pdf_translated_docx"},
    ),
    # Source integrity ────────────────────────────────────────────────────────
    CheckRule(
        "source_unchanged",
        "source_integrity",
        "Source document unmodified",
        (
            "source_sha256_unchanged",
            "source_texts_unchanged",
            "source_pdf_immutable_verified",
        ),
        "all_flags",
        description="The exporter compared the source before and after reconstruction.",
    ),
    # Target language ─────────────────────────────────────────────────────────
    CheckRule(
        "target_language_declared",
        "target_language",
        "Deliverable language declaration",
        ("target_language_gate", "target_language_validated"),
        "target_language",
        formats=_BILINGUAL | {"po", "pot"},
        description="The file's own target-language declaration matches the delivered language.",
    ),
    # Protected content ───────────────────────────────────────────────────────
    CheckRule(
        "protected_units",
        "protected_content",
        "Protected and locked units",
        ("protected_units_untouched", "locked_segments_untouched", "protected_units"),
        "count",
        formats=_BILINGUAL,
    ),
    CheckRule(
        "protected_metadata",
        "protected_content",
        "Tool-specific metadata",
        (
            "mq_elements_preserved",
            "mq_attributes_preserved",
            "mx_elements_preserved",
            "mx_attributes_preserved",
        ),
        "count",
        formats=frozenset({"mqxliff", "mxliff"}),
    ),
    CheckRule(
        "protected_skeleton_tampering",
        "protected_content",
        "Skeleton tampering check",
        ("skeleton_tampering_checked",),
        "all_flags",
        formats=_APPLE,
    ),
    CheckRule(
        "protected_ignorables",
        "protected_content",
        "Non-translatable content",
        ("ignorables_untouched",),
        "count",
        formats=_XLIFF2,
    ),
    # Placeholders ────────────────────────────────────────────────────────────
    CheckRule(
        "placeholders_verified",
        "placeholders",
        "Placeholders and inline tags",
        (
            "placeholders_verified",
            # DOCX/XLSX/PPTX (Phase 15): the validator confirms every protected placeholder the
            # export re-inserted is still present in the delivered part. Recorded as a boolean
            # outcome plus a bounded count, so a file without placeholders reports a verified
            # zero rather than a silent gap.
            "placeholders_intact",
        ),
        "all_flags",
        description="Variables, printf/ICU placeholders and inline tags were re-verified in the "
        "written file.",
    ),
    # Translated content ──────────────────────────────────────────────────────
    CheckRule(
        "translation_applied",
        "translation_applied",
        "Translated units written",
        (
            "translated_values_verified",
            "translated_slots_verified",
            "reconstructed_units",
            "reconstructed_keys",
            "reconstructed_resources",
            "reconstructed_elements",
            "reconstructed_spans",
            "rewritten_contents",
            "segments_rewritten",
            "trans_units_rewritten",
            "units_rewritten",
            "segments_verified",
            "verified_targets",
        ),
        "count",
    ),
    # Output stability ────────────────────────────────────────────────────────
    CheckRule(
        "deterministic_output",
        "determinism",
        "Repeatable output",
        (
            "deterministic_output",
            "deterministic_repeat_export",
            "deterministic_reserialization",
        ),
        "all_flags",
        description="The exporter produced and compared a second output, or reports a "
        "deterministic serialization strategy.",
    ),
)


@dataclass(frozen=True)
class _Observed:
    """A single check outcome plus the persisted fields it was derived from."""

    check_id: str
    category: str
    label: str
    status: EvidenceStatus
    summary: str
    report_keys: tuple[str, ...] = ()
    observations: Mapping[str, Any] = field(default_factory=dict)


def _observed_to_dict(observed: _Observed) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": observed.check_id,
        "category": observed.category,
        "label": observed.label,
        "status": observed.status.value,
        "summary": observed.summary,
    }
    if observed.report_keys:
        out["recorded_in"] = list(observed.report_keys)
    if observed.observations:
        out["observations"] = dict(observed.observations)
    return out


_ORDER = {
    EvidenceStatus.FAILED: 0,
    EvidenceStatus.WARNING: 1,
    EvidenceStatus.PASSED: 2,
    EvidenceStatus.SKIPPED: 3,
    EvidenceStatus.UNAVAILABLE: 4,
}


def worst_status(statuses: Iterable[EvidenceStatus]) -> EvidenceStatus:
    """Aggregate statuses: ``failed`` > ``warning`` > ``passed`` > ``skipped`` > ``unavailable``."""
    materialized = list(statuses)
    if not materialized:
        return EvidenceStatus.UNAVAILABLE
    return min(materialized, key=lambda status: _ORDER[status])


def _evaluate_rule(rule: CheckRule, report: Mapping[str, Any]) -> _Observed:
    report_keys: list[str] = []
    observations: dict[str, Any] = {}

    # ── target-language gate ────────────────────────────────────────────────
    if rule.semantics == "target_language":
        gate = report.get("target_language_gate")
        cleaned_gate = sanitize_target_language_gate(gate)
        declared = _safe_bool(report.get("target_language_validated"))
        if cleaned_gate is not None:
            report_keys.append("target_language_gate")
            result = str(cleaned_gate.get("result") or "")
            observations["gate_result"] = result
            expected = cleaned_gate.get("export_target_locale")
            if expected:
                observations["expected_target_locale"] = expected
            declarations = cleaned_gate.get("declared_target_languages") or []
            if declarations:
                observations["declared_target_languages"] = declarations
            if result == "match":
                declared_text = ", ".join(
                    sorted(
                        {
                            d.get("declared", "")
                            for d in declarations
                            if d.get("declared")
                        }
                    )
                )
                return _Observed(
                    rule.check_id,
                    rule.category,
                    rule.label,
                    EvidenceStatus.PASSED,
                    (
                        f"The file declares {declared_text}, matching the delivered language."
                        if declared_text
                        else "The file's language declaration matches the delivered language."
                    ),
                    tuple(report_keys),
                    observations,
                )
            if result in {"mismatch", "refused"}:
                return _Observed(
                    rule.check_id,
                    rule.category,
                    rule.label,
                    EvidenceStatus.FAILED,
                    "The file's language declaration does not match the delivered language.",
                    tuple(report_keys),
                    observations,
                )
            return _Observed(
                rule.check_id,
                rule.category,
                rule.label,
                EvidenceStatus.SKIPPED,
                "No target-language declaration was present in the file to verify.",
                tuple(report_keys),
                observations,
            )
        if declared is not None:
            report_keys.append("target_language_validated")
            observations["declaration_validated"] = declared
            return _Observed(
                rule.check_id,
                rule.category,
                rule.label,
                EvidenceStatus.PASSED if declared else EvidenceStatus.FAILED,
                (
                    "The file's language declaration matches the delivered language."
                    if declared
                    else "The file's language declaration does not match the delivered language."
                ),
                tuple(report_keys),
                observations,
            )
        return _Observed(
            rule.check_id,
            rule.category,
            rule.label,
            EvidenceStatus.UNAVAILABLE,
            "This file does not declare a target language, so no declaration check was recorded.",
        )

    # ── flag / count semantics ──────────────────────────────────────────────
    failing: list[str] = []
    for key in rule.keys:
        if key not in report:
            continue
        value = report[key]
        if rule.semantics == "count":
            number = _safe_int(value)
            if number is None:
                continue
            report_keys.append(key)
            observations[key] = number
            continue
        flag = _safe_bool(value)
        if flag is None:
            continue
        report_keys.append(key)
        observations[key] = flag
        if not flag:
            failing.append(key)

    if not report_keys:
        return _Observed(
            rule.check_id,
            rule.category,
            rule.label,
            EvidenceStatus.UNAVAILABLE,
            "The export pipeline did not record this check for this format.",
        )

    if rule.semantics == "flag_or_not_applicable":
        if failing:
            return _Observed(
                rule.check_id,
                rule.category,
                rule.label,
                EvidenceStatus.SKIPPED,
                rule.not_applicable_reason
                or "This check does not apply to this format.",
                tuple(report_keys),
                observations,
            )
        return _Observed(
            rule.check_id,
            rule.category,
            rule.label,
            EvidenceStatus.PASSED,
            "Verified by the format specialist and recorded on the delivery.",
            tuple(report_keys),
            observations,
        )

    if rule.semantics == "count":
        total = sum(value for value in observations.values() if isinstance(value, int))
        if total == 0:
            return _Observed(
                rule.check_id,
                rule.category,
                rule.label,
                EvidenceStatus.PASSED,
                "Verified with zero affected items (nothing of this kind was present or changed).",
                tuple(report_keys),
                observations,
            )
        return _Observed(
            rule.check_id,
            rule.category,
            rule.label,
            EvidenceStatus.PASSED,
            f"Verified for {total:,} item(s) in the deliverable.",
            tuple(report_keys),
            observations,
        )

    # ``all_flags``
    if failing:
        return _Observed(
            rule.check_id,
            rule.category,
            rule.label,
            EvidenceStatus.FAILED,
            "The exporter recorded a failed verification: "
            + ", ".join(sorted(failing))
            + ".",
            tuple(report_keys),
            observations,
        )
    return _Observed(
        rule.check_id,
        rule.category,
        rule.label,
        EvidenceStatus.PASSED,
        "Verified by the format specialist and recorded on the delivery.",
        tuple(report_keys),
        observations,
    )


# ── Export characteristics (properties, never check outcomes) ────────────────
_ZERO_CHANGE_KEYS = ("no_op_byte_identical", "byte_identical_noop", "byte_identical")
_SPEC_VERSION_KEYS = (
    "xliff_version",
    "xliff_profile",
    "sdl_version",
    "mx_version",
    "dialect",
)
_UNIT_TOTAL_KEYS = (
    "entry_count",
    "files",
    "files_total",
    "units_total",
    "trans_units_total",
    "segments_total",
)


def _export_characteristics(report: Mapping[str, Any]) -> dict[str, Any]:
    """Sanitized *properties* of the export. Never interpreted as pass/fail.

    ``zero_change_export=False`` on a translated export means "the deliverable is not a
    byte-for-byte copy of the source" — the expected outcome, not a failure — which is exactly
    why this lives here instead of in the check list.
    """
    out: dict[str, Any] = {}
    for key in _ZERO_CHANGE_KEYS:
        flag = _safe_bool(report.get(key))
        if flag is not None:
            out["zero_change_export"] = flag
            break
    for key in _SPEC_VERSION_KEYS:
        text = _safe_text(report.get(key))
        if text is not None:
            out.setdefault("spec_version", text)
    for key in _UNIT_TOTAL_KEYS:
        number = _safe_int(report.get(key))
        if number is not None:
            out.setdefault("units_in_file", number)
    encoding = _safe_text(report.get("codec"))
    if encoding is not None:
        out["text_encoding"] = encoding
    had_bom = _safe_bool(report.get("had_bom"))
    if had_bom is not None:
        out["byte_order_mark"] = had_bom
    rtl = _safe_bool(report.get("rtl_applied"))
    if rtl is not None:
        out["rtl_layout_applied"] = rtl
    full_doc = _safe_bool(report.get("is_full_document"))
    if full_doc is not None:
        out["complete_document"] = full_doc
    created = _safe_int(report.get("created_target_localizations"))
    if created is not None:
        out["target_localizations_created"] = created
    equal_to_source = _safe_int(report.get("translations_equal_to_source"))
    if equal_to_source is not None:
        out["untranslated_identical_to_source"] = equal_to_source
    notes = _safe_notes(report.get("normalization_notes"))
    if notes:
        out["normalization_notes"] = notes
    mimetype = _safe_text(report.get("mimetype"))
    if mimetype is not None:
        out["media_type"] = mimetype
    return out


def _quality_provenance(report: Mapping[str, Any]) -> dict[str, Any] | None:
    """Validate the export-time quality-gate record, or ``None`` when it is absent/unusable.

    The record is written by the exporter and is the *only* persisted statement that a quality
    evaluation happened at export time. It is validated field by field rather than trusted: an
    unknown source, a non-boolean ``executed`` or a malformed counter rejects the whole record,
    which degrades to ``unavailable`` rather than to a guess.
    """
    raw = report.get(QA_GATE_KEY)
    if not isinstance(raw, Mapping):
        return None
    if _safe_text(raw.get("source")) not in _QA_GATE_SOURCES:
        return None
    executed = _safe_bool(raw.get("executed"))
    if executed is not True:
        return None
    blocking = _safe_int(raw.get("blocking_errors"))
    advisory = _safe_int(raw.get("advisory_warnings"))
    evaluated = _safe_int(raw.get("evaluated_segments"))
    if blocking is None or advisory is None or evaluated is None:
        return None
    return {
        "blocking_errors": blocking,
        "advisory_warnings": advisory,
        "evaluated_segments": evaluated,
    }


# ── Public builders ──────────────────────────────────────────────────────────
def _no_evidence_block(reason: str, *, reason_code: str) -> dict[str, Any]:
    return {
        "evidence_schema_version": EVIDENCE_SCHEMA_VERSION,
        "status": EvidenceStatus.UNAVAILABLE.value,
        "available": False,
        "reason_code": reason_code,
        "reason": reason,
        "checks": [],
        "categories": [],
        "counts": _empty_counts(),
        "characteristics": {},
    }


def _overall_status(checks: list[dict[str, Any]]) -> EvidenceStatus:
    """Aggregate a block: ``failed`` > ``warning`` > ``passed``; else ``skipped``/``unavailable``.

    ``skipped`` ("does not apply") and ``unavailable`` ("not recorded") are *not* outcomes, so
    they can never lift a block to ``passed``; a block with nothing recorded is ``unavailable``.
    """
    statuses = [EvidenceStatus(check["status"]) for check in checks]
    outcome_statuses = [
        status
        for status in statuses
        if status
        in (EvidenceStatus.FAILED, EvidenceStatus.WARNING, EvidenceStatus.PASSED)
    ]
    if outcome_statuses:
        return worst_status(outcome_statuses)
    if any(status is EvidenceStatus.SKIPPED for status in statuses):
        return EvidenceStatus.SKIPPED
    return EvidenceStatus.UNAVAILABLE


def _empty_counts() -> dict[str, int]:
    return {
        "total": 0,
        "passed": 0,
        "failed": 0,
        "warning": 0,
        "skipped": 0,
        "unavailable": 0,
    }


def _counts(checks: list[dict[str, Any]]) -> dict[str, int]:
    counts = _empty_counts()
    counts["total"] = len(checks)
    for check in checks:
        counts[str(check["status"])] += 1
    return counts


def build_document_evidence(
    *,
    validation_report: Mapping[str, Any] | None,
    quality_errors: int = 0,
    quality_warnings: int = 0,
    recorded_at: Any = None,
    export_format: str | None = None,
    file_format: str | None = None,
    has_linked_export: bool = True,
) -> dict[str, Any]:
    """Project one deliverable's persisted export validation into sanitized evidence.

    ``validation_report`` is the row's ``validation_json`` (or ``None`` when the deliverable has
    no linked export validation record at all — legacy packages, or XLIFF sidecars).
    """
    if not has_linked_export:
        return _no_evidence_block(
            "This deliverable has no linked export validation record, so no verification "
            "evidence is available for it.",
            reason_code="no_export_record",
        )
    if not isinstance(validation_report, Mapping) or not validation_report:
        return _no_evidence_block(
            "The export pipeline recorded no verification evidence for this deliverable.",
            reason_code="empty_validation_report",
        )

    checks: list[dict[str, Any]] = []
    normalised_format = (file_format or "").strip().lower()
    for rule in CHECK_RULES:
        if rule.formats is not None and normalised_format not in rule.formats:
            checks.append(
                _observed_to_dict(
                    _Observed(
                        rule.check_id,
                        rule.category,
                        rule.label,
                        EvidenceStatus.SKIPPED,
                        (
                            f"This check is not applicable to {normalised_format or 'this file type'} "
                            "deliverables."
                        ),
                    )
                )
            )
            continue
        observed = _evaluate_rule(rule, validation_report)
        checks.append(_observed_to_dict(observed))

    # Quality counters live on the delivery row, not in the exporter report. They are *finding
    # counts*, and a finding count of zero is ambiguous: it means either "quality was evaluated
    # and nothing was found" or "quality was never evaluated for this content". The counters
    # alone therefore cannot support a `passed` claim. Positive counts are genuine evidence in
    # the other direction — a recorded blocking finding is a failure and a recorded advisory
    # finding is a warning, whatever their provenance.
    row_errors = _safe_int(quality_errors) or 0
    row_warnings = _safe_int(quality_warnings) or 0
    gate = _quality_provenance(validation_report)
    blocking = max(row_errors, gate["blocking_errors"]) if gate else row_errors
    advisory = max(row_warnings, gate["advisory_warnings"]) if gate else row_warnings
    # Name only the fields that actually carried the verdict: the gate record when present, and
    # any row counter that itself recorded a finding. A zero counter that merely sat next to the
    # gate record is not credited as a source.
    quality_recorded_in: list[str] = []
    if gate is not None:
        quality_recorded_in.append(QA_GATE_KEY)
        if row_errors > 0:
            quality_recorded_in.append("qa_errors_count")
        if row_warnings > 0:
            quality_recorded_in.append("qa_warnings_count")
    else:
        quality_recorded_in.extend(["qa_errors_count", "qa_warnings_count"])

    if blocking > 0:
        quality_status = EvidenceStatus.FAILED
        quality_summary = f"{blocking} blocking quality issue(s) were recorded at export."
    elif advisory > 0:
        quality_status = EvidenceStatus.WARNING
        quality_summary = (
            f"No blocking quality issue was outstanding; {advisory} advisory finding(s) were "
            "open at export time."
        )
    elif gate is not None and gate["evaluated_segments"] > 0:
        quality_status = EvidenceStatus.PASSED
        quality_summary = (
            "The export quality gate evaluated all "
            f"{gate['evaluated_segments']} segment(s) of this deliverable and recorded no "
            "blocking quality issue and no open advisory finding."
        )
    else:
        quality_status = EvidenceStatus.UNAVAILABLE
        quality_summary = (
            "The delivery stores no quality-gate record, so the recorded count of zero cannot "
            "be read as a passed quality check."
            if gate is None
            else "The recorded quality gate evaluated no segments, so it cannot support a "
            "passed quality check for this deliverable."
        )
        quality_recorded_in = []
    quality_check: dict[str, Any] = {
        "id": "quality_gate",
        "category": "quality",
        "label": "Release quality gate",
        "status": quality_status.value,
        "summary": quality_summary,
    }
    if quality_recorded_in:
        quality_check["recorded_in"] = quality_recorded_in
    if quality_status is not EvidenceStatus.UNAVAILABLE:
        quality_check["observations"] = {
            "blocking_issues": blocking,
            "advisory_findings": advisory,
        }
        if gate is not None:
            quality_check["observations"]["segments_evaluated"] = gate["evaluated_segments"]
    checks.append(quality_check)

    counts = _counts(checks)
    overall = _overall_status(checks)

    categories = [
        {
            "id": category_id,
            "label": _CATEGORY_LABELS[category_id],
            "description": CATEGORY_DESCRIPTIONS[category_id],
            "status": worst_status(
                EvidenceStatus(check["status"])
                for check in checks
                if check["category"] == category_id
            ).value,
            "checks": [
                check["id"] for check in checks if check["category"] == category_id
            ],
            "counts": _counts(
                [check for check in checks if check["category"] == category_id]
            ),
        }
        for category_id, _label in EVIDENCE_CATEGORIES
        if any(check["category"] == category_id for check in checks)
    ]

    block: dict[str, Any] = {
        "evidence_schema_version": EVIDENCE_SCHEMA_VERSION,
        "status": overall.value,
        "available": True,
        "reason_code": None,
        "reason": None,
        "counts": counts,
        "categories": categories,
        "checks": checks,
        "characteristics": _export_characteristics(validation_report),
    }
    recorded = _iso_or_none(recorded_at)
    if recorded is not None or export_format:
        block["provenance"] = {
            "source": "export_deliveries.validation_json",
            "recorded_at": recorded,
            "export_format": export_format,
        }
    return block


def build_package_check(
    *,
    package_sha256: str | None,
    package_size_bytes: int | None,
    deliverable_count: int,
) -> dict[str, Any]:
    """Package-level integrity check.

    The handover archive is only assembled after every member artifact is re-hashed against its
    persisted SHA-256 (``pinned_verified_path``), so a recorded ``package_sha256`` is evidence
    that this verification ran and passed.
    """
    sha = _safe_text(package_sha256)
    if not sha:
        return {
            "id": "package_archive_verified",
            "category": "package",
            "label": "Handover archive integrity",
            "status": EvidenceStatus.UNAVAILABLE.value,
            "summary": "The handover archive has not been built for this delivery yet.",
            "observations": {},
        }
    return {
        "id": "package_archive_verified",
        "category": "package",
        "label": "Handover archive integrity",
        "status": EvidenceStatus.PASSED.value,
        "summary": (
            f"Archive sealed with {deliverable_count} verified deliverable(s); their checksums "
            "are re-verified on every download."
        ),
        "observations": {
            "package_sha256": sha,
            "package_size_bytes": _safe_int(package_size_bytes) or 0,
            "deliverables": max(0, int(deliverable_count)),
        },
    }


def build_assembly_check(
    *, deliverable_count: int, verified_artifacts: int
) -> dict[str, Any]:
    """Evidence that packaging re-verified every member artifact's stored SHA-256.

    ``ArtifactStore.pinned_verified_path`` hashes each member before it is streamed into the
    archive and raises ``ARTIFACT_HASH_MISMATCH`` otherwise, so reaching the manifest write is
    proof the check ran and passed for every packaged deliverable.
    """
    return {
        "id": "package_artifacts_verified",
        "category": "package",
        "label": "Packaged files re-verified",
        "status": EvidenceStatus.PASSED.value,
        "summary": (
            f"All {verified_artifacts} packaged file(s) were re-hashed against their recorded "
            "checksums while the archive was assembled."
        ),
        "observations": {
            "deliverables": max(0, int(deliverable_count)),
            "artifacts_verified": max(0, int(verified_artifacts)),
        },
    }


def summarize(
    *,
    documents: list[dict[str, Any]],
    package_checks: list[dict[str, Any]],
) -> dict[str, Any]:
    """Aggregate block summary for the manifest and the client evidence payload."""
    statuses: list[EvidenceStatus] = []
    counts = _empty_counts()
    with_evidence = 0
    for entry in documents:
        block = entry.get("validation_evidence") or entry.get("evidence") or {}
        if block.get("available"):
            with_evidence += 1
        status = block.get("status")
        if isinstance(status, str):
            statuses.append(EvidenceStatus(status))
        for key, value in (block.get("counts") or {}).items():
            if key in counts and isinstance(value, int):
                counts[key] += value
    for check in package_checks:
        statuses.append(EvidenceStatus(check["status"]))
        counts["total"] += 1
        counts[str(check["status"])] = counts.get(str(check["status"]), 0) + 1
    return {
        "evidence_schema_version": EVIDENCE_SCHEMA_VERSION,
        "overall_status": worst_status(statuses).value,
        "documents_total": len(documents),
        "documents_with_evidence": with_evidence,
        "documents_without_evidence": len(documents) - with_evidence,
        "counts": counts,
    }


def _iso_or_none(value: Any) -> str | None:
    if value is None:
        return None
    try:
        from app.db.models import ensure_utc

        return ensure_utc(value).isoformat()
    except (AttributeError, TypeError, ValueError, OverflowError):  # pragma: no cover
        # Defensive: a malformed stored timestamp must never break a delivery read.
        return None


__all__ = [
    "CATEGORY_DESCRIPTIONS",
    "CHECK_RULES",
    "EVIDENCE_CATEGORIES",
    "EVIDENCE_NOTES",
    "EVIDENCE_SCHEMA_VERSION",
    "MANIFEST_SCHEMA_VERSION",
    "SUPPORTED_MANIFEST_SCHEMA_VERSIONS",
    "EvidenceStatus",
    "build_assembly_check",
    "build_document_evidence",
    "build_package_check",
    "sanitize_target_language_gate",
    "summarize",
    "worst_status",
]
