"""Pure, testable QA rules engine for segments, documents, and export gates.

Implements Report §19.1, §29.10, and Appendix A:
- Distinguishes hard blocking errors (corrupt/missing tags, placeholders, illegal XML chars)
  from policy errors (forbidden terms) and linguistic warnings (missing preferred term,
  number mismatch with Eastern Arabic digit awareness, untranslated copy, whitespace,
  terminal punctuation, inconsistent translations).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from app.domain.identifiers import normalize_for_matching
from app.domain.tags import TagSpec, render_plain_text, validate_target_tags

# XML 1.0 illegal control characters (excluding \t \n \r)
_ILLEGAL_XML_CHAR_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")

# Digits and numeric separators in Western, Arabic-Indic (٠-٩), and Extended Arabic-Indic /
# Persian / Dari / Pashto (۰-۹), including Arabic decimal separator (٫ U+066B) and
# Arabic thousands separator (٬ U+066C).
_DIGIT_TRANSLATION = str.maketrans(
    "٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹\u066b\u066c",
    "01234567890123456789.,",
)
_NUMBER_TOKEN_RE = re.compile(r"\d+(?:[.,]\d+)*")
_HAS_LETTERS_RE = re.compile(r"[^\W\d_]", re.UNICODE)


@dataclass(frozen=True)
class RecognizedConceptHit:
    concept_id: str
    source_term: str
    preferred_targets: list[str]
    admitted_targets: list[str]
    forbidden_targets: list[str]


@dataclass(frozen=True)
class QaIssueData:
    rule_id: str
    severity: str       # "error" | "warning" | "info"
    scope: str          # "segment" | "document" | "export"
    can_override: bool  # Hard structural tag/XML corruption = False; linguistic/term = True
    message: str
    details: dict[str, Any] = field(default_factory=dict)


def extract_canonical_numbers(plain_text: str) -> list[str]:
    """Extract normalized numeric value tokens across Western and Arabic/Persian/Pashto digits."""
    westernized = plain_text.translate(_DIGIT_TRANSLATION)
    tokens: list[str] = []
    for raw in _NUMBER_TOKEN_RE.findall(westernized):
        # Strip thousands separators while keeping decimal value comparable (e.g. 1,250.50 -> 1250.50)
        if "," in raw and "." in raw:
            cleaned = raw.replace(",", "")
        elif raw.count(",") == 1 and len(raw.split(",")[1]) != 3:
            # European decimal comma like 3,14 -> 3.14
            cleaned = raw.replace(",", ".")
        else:
            cleaned = raw.replace(",", "")
        tokens.append(cleaned)
    return sorted(tokens)


def evaluate_segment_qa(
    *,
    source_text: str,
    source_plain: str,
    target_text: str,
    source_tags: list[TagSpec],
    source_locale: str,
    target_locale: str,
    recognized_terms: list[RecognizedConceptHit] | None = None,
    require_non_empty: bool = False,
) -> list[QaIssueData]:
    """Run all segment-scoped QA checks deterministically."""
    issues: list[QaIssueData] = []
    tag_lookup = {t.tag_code: t for t in source_tags if t.kind != "close"}

    if not target_text.strip():
        if require_non_empty:
            issues.append(
                QaIssueData(
                    rule_id="target.empty",
                    severity="error",
                    scope="segment",
                    can_override=False,
                    message="Target translation is empty.",
                )
            )
        return issues

    # 1. Illegal XML 1.0 characters (hard block)
    bad_xml = _ILLEGAL_XML_CHAR_RE.search(target_text)
    if bad_xml:
        issues.append(
            QaIssueData(
                rule_id="xml.illegal_char",
                severity="error",
                scope="segment",
                can_override=False,
                message=f"Target contains illegal XML 1.0 control character (U+{ord(bad_xml.group(0)):04X}).",
                details={"codepoint": ord(bad_xml.group(0))},
            )
        )

    # 2. Inline tags & protected placeholders (hard block — never corrupt export)
    tag_issues = validate_target_tags(source_tags, target_text)
    for ti in tag_issues:
        issues.append(
            QaIssueData(
                rule_id=ti.rule_id,
                severity=ti.severity,
                scope="segment",
                can_override=False,
                message=ti.message,
                details={"tag_code": ti.tag_code} if ti.tag_code else {},
            )
        )

    target_plain = render_plain_text(target_text, tag_lookup)

    # 3. Check raw unexpanded literal placeholder tokens typed manually or altered
    src_raw_braces = sorted(re.findall(r"\{\{[A-Za-z0-9_.-]+\}\}|\{[A-Za-z_][A-Za-z0-9_.-]*\}", source_plain))
    tgt_raw_braces = sorted(re.findall(r"\{\{[A-Za-z0-9_.-]+\}\}|\{[A-Za-z_][A-Za-z0-9_.-]*\}", target_plain))
    if src_raw_braces != tgt_raw_braces and not any(i.rule_id == "placeholder.mismatch" for i in issues):
        issues.append(
            QaIssueData(
                rule_id="placeholder.mismatch",
                severity="error",
                scope="segment",
                can_override=False,
                message=f"Placeholder mismatch: source has {src_raw_braces}, target has {tgt_raw_braces}.",
                details={"source_placeholders": src_raw_braces, "target_placeholders": tgt_raw_braces},
            )
        )

    # 4. Number preservation check (warning, Eastern Arabic digit aware)
    src_nums = extract_canonical_numbers(source_plain)
    tgt_nums = extract_canonical_numbers(target_plain)
    if src_nums != tgt_nums:
        issues.append(
            QaIssueData(
                rule_id="number.mismatch",
                severity="warning",
                scope="segment",
                can_override=True,
                message=f"Numbers differ between source ({src_nums}) and target ({tgt_nums}).",
                details={"source_numbers": src_nums, "target_numbers": tgt_nums},
            )
        )

    # 5. Terminology enforcement (forbidden = policy error; missing preferred = warning)
    if recognized_terms:
        tgt_norm = normalize_for_matching(target_plain, target_locale)
        for hit in recognized_terms:
            for forbidden in hit.forbidden_targets:
                f_norm = normalize_for_matching(forbidden, target_locale)
                if f_norm and _contains_term_norm(tgt_norm, f_norm):
                    issues.append(
                        QaIssueData(
                            rule_id="term.forbidden",
                            severity="error",
                            scope="segment",
                            can_override=True,
                            message=(
                                f"Forbidden target term '{forbidden}' used for source term '{hit.source_term}'."
                            ),
                            details={
                                "concept_id": hit.concept_id,
                                "source_term": hit.source_term,
                                "forbidden_term": forbidden,
                                "preferred_terms": hit.preferred_targets,
                            },
                        )
                    )
            allowed_targets = hit.preferred_targets + hit.admitted_targets
            if hit.preferred_targets:
                found_allowed = any(
                    _contains_term_norm(tgt_norm, normalize_for_matching(cand, target_locale))
                    for cand in allowed_targets
                    if cand.strip()
                )
                if not found_allowed:
                    issues.append(
                        QaIssueData(
                            rule_id="term.missing_preferred",
                            severity="warning",
                            scope="segment",
                            can_override=True,
                            message=(
                                f"Preferred term ({', '.join(hit.preferred_targets)}) not found "
                                f"for source term '{hit.source_term}'."
                            ),
                            details={
                                "concept_id": hit.concept_id,
                                "source_term": hit.source_term,
                                "preferred_terms": hit.preferred_targets,
                            },
                        )
                    )

    # 6. Untranslated source copy check (warning when segment has >= 4 alphabetic chars)
    letters = _HAS_LETTERS_RE.findall(source_plain)
    if len(letters) >= 4 and source_plain.strip() == target_plain.strip() and source_locale != target_locale:
        issues.append(
            QaIssueData(
                rule_id="target.identical_to_source",
                severity="warning",
                scope="segment",
                can_override=True,
                message="Target text is identical to source text.",
            )
        )

    # 7. Whitespace anomalies (double space or unintended leading/trailing whitespace mismatch)
    if "  " in target_plain and "  " not in source_plain:
        issues.append(
            QaIssueData(
                rule_id="whitespace.double_space",
                severity="warning",
                scope="segment",
                can_override=True,
                message="Target contains consecutive spaces not present in source.",
            )
        )
    if bool(source_plain[:1].isspace()) != bool(target_plain[:1].isspace()):
        issues.append(
            QaIssueData(
                rule_id="whitespace.leading_mismatch",
                severity="warning",
                scope="segment",
                can_override=True,
                message="Leading whitespace in target differs from source run boundary.",
            )
        )

    # 8. Terminal question/exclamation mismatch
    src_end = source_plain.rstrip()[-1:]
    tgt_end = target_plain.rstrip()[-1:]
    q_marks = {"?", "؟", "？"}
    ex_marks = {"!", "¡", "！"}
    if (src_end in q_marks) != (tgt_end in q_marks) or (src_end in ex_marks) != (tgt_end in ex_marks):
        issues.append(
            QaIssueData(
                rule_id="punctuation.terminal_mismatch",
                severity="warning",
                scope="segment",
                can_override=True,
                message=f"Terminal punctuation differs between source ('{src_end}') and target ('{tgt_end}').",
            )
        )

    return issues


def evaluate_document_inconsistencies(
    segments_summary: list[tuple[str, int, str, str]],
) -> dict[str, QaIssueData]:
    """Check identical source_hash segments that have conflicting non-empty target_plain strings.

    Input tuples: (segment_id, ordinal, source_hash, target_plain_stripped)
    Returns mapping of segment_id -> QaIssueData.
    """
    by_hash: dict[str, list[tuple[str, int, str]]] = {}
    for seg_id, ordinal, shash, tgt_plain in segments_summary:
        if tgt_plain.strip():
            by_hash.setdefault(shash, []).append((seg_id, ordinal, tgt_plain.strip()))

    findings: dict[str, QaIssueData] = {}
    for _shash, entries in by_hash.items():
        distinct_targets = {t for _, _, t in entries}
        if len(distinct_targets) > 1:
            ordinals = [o for _, o, _ in entries]
            for seg_id, _, _ in entries:
                findings[seg_id] = QaIssueData(
                    rule_id="consistency.inconsistent_target",
                    severity="warning",
                    scope="document",
                    can_override=True,
                    message=(
                        f"Inconsistent translation across repeated source segments "
                        f"(segments #{', #'.join(str(o) for o in ordinals)})."
                    ),
                    details={"related_ordinals": ordinals, "distinct_target_count": len(distinct_targets)},
                )
    return findings


def _contains_term_norm(haystack_norm: str, needle_norm: str) -> bool:
    if not needle_norm or not haystack_norm:
        return False
    pattern = r"(?<![\w\u0600-\u06ff\u0750-\u077f])" + re.escape(needle_norm) + r"(?![\w\u0600-\u06ff\u0750-\u077f])"
    return bool(re.search(pattern, haystack_norm, flags=re.UNICODE))
