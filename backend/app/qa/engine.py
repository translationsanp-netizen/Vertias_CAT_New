"""Pure, testable QA rules engine for segments, documents, and export gates.

Implements Report §19.1–19.4, §29.10, and Appendix A:
- Distinguishes hard non-disableable structural errors (corrupt/missing tags, placeholders,
  illegal XML chars, empty confirmed target) from configurable linguistic and technical checks
  governed by project `qa_settings_json` profiles (`standard`, `strict`, `rapid`, `custom`).
- Supports Eastern Arabic / Persian / Pashto digit parity, concept terminology enforcement,
  protected URL & email preservation, consecutive repeated-word detection, paired bracket/quote
  balance, whitespace boundary checks, terminal punctuation parity, target length expansion,
  and document-wide repetition consistency checks.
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

# Protected URL and email patterns (Report §19.1)
_URL_RE = re.compile(r"https?://[^\s<>()\"'«»،؛\]]+", re.IGNORECASE)
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")

# Word tokens for repeated-word detection across Latin and Arabic/Dari/Pashto scripts
_REPEATED_WORD_RE = re.compile(
    r"(?<![\w\u0600-\u06ff\u0750-\u077f])"
    r"([^\W\d_][\w\u0600-\u06ff\u0750-\u077f\u200c]{1,})"
    r"[ \t]+"
    r"\1"
    r"(?![\w\u0600-\u06ff\u0750-\u077f])",
    re.IGNORECASE | re.UNICODE,
)

_BRACKET_PAIRS: tuple[tuple[str, str, str], ...] = (
    ("(", ")", "parentheses ()"),
    ("[", "]", "square brackets []"),
    ("«", "»", "guillemets «»"),
)

VALID_RULE_SEVERITIES = {"error", "warning", "off"}

QA_PRESET_DEFAULTS: dict[str, dict[str, Any]] = {
    "standard": {
        "preset": "standard",
        "numbers_severity": "warning",
        "forbidden_terms_severity": "error",
        "preferred_terms_severity": "warning",
        "urls_emails_severity": "warning",
        "repeated_words_severity": "warning",
        "brackets_severity": "warning",
        "whitespace_severity": "warning",
        "punctuation_severity": "warning",
        "unchanged_source_severity": "warning",
        "inconsistency_severity": "warning",
        "length_expansion_severity": "warning",
        "max_length_expansion_pct": 250,
    },
    "strict": {
        "preset": "strict",
        "numbers_severity": "error",
        "forbidden_terms_severity": "error",
        "preferred_terms_severity": "error",
        "urls_emails_severity": "error",
        "repeated_words_severity": "warning",
        "brackets_severity": "error",
        "whitespace_severity": "warning",
        "punctuation_severity": "warning",
        "unchanged_source_severity": "error",
        "inconsistency_severity": "error",
        "length_expansion_severity": "warning",
        "max_length_expansion_pct": 200,
    },
    "rapid": {
        "preset": "rapid",
        "numbers_severity": "warning",
        "forbidden_terms_severity": "error",
        "preferred_terms_severity": "warning",
        "urls_emails_severity": "warning",
        "repeated_words_severity": "off",
        "brackets_severity": "off",
        "whitespace_severity": "off",
        "punctuation_severity": "off",
        "unchanged_source_severity": "off",
        "inconsistency_severity": "warning",
        "length_expansion_severity": "off",
        "max_length_expansion_pct": 300,
    },
}

_SEVERITY_KEYS = (
    "numbers_severity",
    "forbidden_terms_severity",
    "preferred_terms_severity",
    "urls_emails_severity",
    "repeated_words_severity",
    "brackets_severity",
    "whitespace_severity",
    "punctuation_severity",
    "unchanged_source_severity",
    "inconsistency_severity",
    "length_expansion_severity",
)


def normalize_qa_profile(qa_settings: dict[str, Any] | None = None) -> dict[str, Any]:
    """Resolve and validate a project's QA profile settings against preset defaults."""
    raw = dict(qa_settings or {})
    preset_raw = str(raw.get("preset") or "standard").strip().lower()
    if preset_raw not in {"standard", "strict", "rapid", "custom"}:
        preset_raw = "standard"

    base_key = preset_raw if preset_raw in QA_PRESET_DEFAULTS else "standard"
    resolved: dict[str, Any] = dict(QA_PRESET_DEFAULTS[base_key])
    resolved["preset"] = preset_raw

    for key in _SEVERITY_KEYS:
        if key in raw and str(raw[key]).strip().lower() in VALID_RULE_SEVERITIES:
            resolved[key] = str(raw[key]).strip().lower()

    if "max_length_expansion_pct" in raw:
        try:
            pct = int(raw["max_length_expansion_pct"])
            resolved["max_length_expansion_pct"] = max(110, min(500, pct))
        except (TypeError, ValueError):
            pass

    return resolved


@dataclass(frozen=True)
class RecognizedConceptHit:
    concept_id: str
    source_term: str
    preferred_targets: list[str]
    admitted_targets: list[str]
    forbidden_targets: list[str]
    termbase_id: str = ""
    termbase_name: str = ""
    domain: str = ""
    definition: str = ""
    matched_text: str = ""
    spans: list[tuple[int, int]] = field(default_factory=list)
    target_terms_detail: list[dict[str, str]] = field(default_factory=list)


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
        if "," in raw and "." in raw:
            cleaned = raw.replace(",", "")
        elif raw.count(",") == 1 and len(raw.split(",")[1]) != 3:
            cleaned = raw.replace(",", ".")
        else:
            cleaned = raw.replace(",", "")
        tokens.append(cleaned)
    return sorted(tokens)


def extract_protected_urls_and_emails(plain_text: str) -> list[str]:
    """Extract canonical URLs and email tokens from plain text."""
    found: list[str] = []
    for m in _URL_RE.finditer(plain_text):
        cleaned = m.group(0).rstrip(".,;:!?)")
        if cleaned:
            found.append(cleaned.lower())
    for m in _EMAIL_RE.finditer(plain_text):
        found.append(m.group(0).lower())
    return sorted(set(found))


def find_repeated_words(plain_text: str) -> list[str]:
    """Detect consecutive identical alphabetic/script words (excluding digits)."""
    dups: list[str] = []
    for m in _REPEATED_WORD_RE.finditer(plain_text):
        word = m.group(1)
        if _HAS_LETTERS_RE.search(word):
            norm_word = word.lower()
            if norm_word not in dups:
                dups.append(norm_word)
    return dups


def _is_pair_balanced(text: str, open_ch: str, close_ch: str) -> bool:
    depth = 0
    for ch in text:
        if ch == open_ch:
            depth += 1
        elif ch == close_ch:
            depth -= 1
            if depth < 0:
                return False
    return depth == 0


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
    qa_settings: dict[str, Any] | None = None,
) -> list[QaIssueData]:
    """Run all segment-scoped structural, terminology, and linguistic QA checks."""
    profile = normalize_qa_profile(qa_settings)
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

    # 1. Illegal XML 1.0 characters (hard structural block — never disableable)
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

    # 2. Inline tags & protected placeholders (hard structural block — never corrupt export)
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

    # 3. Raw unexpanded literal placeholder tokens typed manually or altered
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

    # 4. Number preservation check (Eastern Arabic digit aware)
    num_sev = profile["numbers_severity"]
    if num_sev != "off":
        src_nums = extract_canonical_numbers(source_plain)
        tgt_nums = extract_canonical_numbers(target_plain)
        if src_nums != tgt_nums:
            issues.append(
                QaIssueData(
                    rule_id="number.mismatch",
                    severity=num_sev,
                    scope="segment",
                    can_override=True,
                    message=f"Numbers differ between source ({src_nums}) and target ({tgt_nums}).",
                    details={"source_numbers": src_nums, "target_numbers": tgt_nums},
                )
            )

    # 5. Terminology enforcement (forbidden terms & preferred terms)
    forb_sev = profile["forbidden_terms_severity"]
    pref_sev = profile["preferred_terms_severity"]
    if recognized_terms and (forb_sev != "off" or pref_sev != "off"):
        tgt_norm = normalize_for_matching(target_plain, target_locale)
        for hit in recognized_terms:
            if forb_sev != "off":
                for forbidden in hit.forbidden_targets:
                    f_norm = normalize_for_matching(forbidden, target_locale)
                    if f_norm and _contains_term_norm(tgt_norm, f_norm):
                        issues.append(
                            QaIssueData(
                                rule_id="term.forbidden",
                                severity=forb_sev,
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
            if pref_sev != "off":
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
                                severity=pref_sev,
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

    # 6. Protected URLs & email addresses check (Report §19.1)
    url_sev = profile["urls_emails_severity"]
    if url_sev != "off":
        src_urls = extract_protected_urls_and_emails(source_plain)
        if src_urls:
            tgt_urls = extract_protected_urls_and_emails(target_plain)
            missing_urls = [u for u in src_urls if u not in tgt_urls]
            if missing_urls:
                issues.append(
                    QaIssueData(
                        rule_id="url_email.mismatch",
                        severity=url_sev,
                        scope="segment",
                        can_override=True,
                        message=f"Protected URL/email missing or altered in target: {', '.join(missing_urls)}.",
                        details={"source_tokens": src_urls, "target_tokens": tgt_urls, "missing": missing_urls},
                    )
                )

    # 7. Untranslated source copy check
    unchanged_sev = profile["unchanged_source_severity"]
    if unchanged_sev != "off":
        letters = _HAS_LETTERS_RE.findall(source_plain)
        if len(letters) >= 4 and source_plain.strip() == target_plain.strip() and source_locale != target_locale:
            issues.append(
                QaIssueData(
                    rule_id="target.identical_to_source",
                    severity=unchanged_sev,
                    scope="segment",
                    can_override=True,
                    message="Target text is identical to source text.",
                )
            )

    # 8. Consecutive repeated words in target (Report §19.1)
    rep_sev = profile["repeated_words_severity"]
    if rep_sev != "off":
        tgt_dups = find_repeated_words(target_plain)
        if tgt_dups:
            src_dups = set(find_repeated_words(source_plain))
            unexpected_dups = [w for w in tgt_dups if w not in src_dups]
            if unexpected_dups:
                issues.append(
                    QaIssueData(
                        rule_id="text.repeated_word",
                        severity=rep_sev,
                        scope="segment",
                        can_override=True,
                        message=f"Target contains consecutive repeated word(s): {', '.join(unexpected_dups)}.",
                        details={"repeated_words": unexpected_dups},
                    )
                )

    # 9. Paired brackets / parentheses / guillemets balance (Report §19.1)
    brk_sev = profile["brackets_severity"]
    if brk_sev != "off":
        unbalanced_labels: list[str] = []
        for open_ch, close_ch, label in _BRACKET_PAIRS:
            if (open_ch in target_plain or close_ch in target_plain) and _is_pair_balanced(
                source_plain, open_ch, close_ch
            ):
                if not _is_pair_balanced(target_plain, open_ch, close_ch):
                    unbalanced_labels.append(label)
        if unbalanced_labels:
            issues.append(
                QaIssueData(
                    rule_id="punctuation.unbalanced_brackets",
                    severity=brk_sev,
                    scope="segment",
                    can_override=True,
                    message=f"Unbalanced {', '.join(unbalanced_labels)} in target translation.",
                    details={"unbalanced": unbalanced_labels},
                )
            )

    # 10. Whitespace anomalies (double space & leading/trailing run-boundary whitespace)
    ws_sev = profile["whitespace_severity"]
    if ws_sev != "off":
        if "  " in target_plain and "  " not in source_plain:
            issues.append(
                QaIssueData(
                    rule_id="whitespace.double_space",
                    severity=ws_sev,
                    scope="segment",
                    can_override=True,
                    message="Target contains consecutive spaces not present in source.",
                )
            )
        if bool(source_plain[:1].isspace()) != bool(target_plain[:1].isspace()):
            issues.append(
                QaIssueData(
                    rule_id="whitespace.leading_mismatch",
                    severity=ws_sev,
                    scope="segment",
                    can_override=True,
                    message="Leading whitespace in target differs from source run boundary.",
                )
            )
        if bool(source_plain[-1:].isspace()) != bool(target_plain[-1:].isspace()):
            issues.append(
                QaIssueData(
                    rule_id="whitespace.trailing_mismatch",
                    severity=ws_sev,
                    scope="segment",
                    can_override=True,
                    message="Trailing whitespace in target differs from source run boundary.",
                )
            )

    # 11. Terminal question/exclamation mismatch
    punct_sev = profile["punctuation_severity"]
    if punct_sev != "off":
        src_end = source_plain.rstrip()[-1:]
        tgt_end = target_plain.rstrip()[-1:]
        q_marks = {"?", "؟", "？"}
        ex_marks = {"!", "¡", "！"}
        if (src_end in q_marks) != (tgt_end in q_marks) or (src_end in ex_marks) != (tgt_end in ex_marks):
            issues.append(
                QaIssueData(
                    rule_id="punctuation.terminal_mismatch",
                    severity=punct_sev,
                    scope="segment",
                    can_override=True,
                    message=f"Terminal punctuation differs between source ('{src_end}') and target ('{tgt_end}').",
                )
            )

    # 12. Target length expansion ratio check (Report §19.1)
    len_sev = profile["length_expansion_severity"]
    if len_sev != "off":
        src_len = len(source_plain.strip())
        tgt_len = len(target_plain.strip())
        max_pct = int(profile["max_length_expansion_pct"])
        if src_len >= 20 and tgt_len > int(src_len * (max_pct / 100.0)):
            actual_pct = int(round((tgt_len / src_len) * 100))
            issues.append(
                QaIssueData(
                    rule_id="length.expansion_exceeded",
                    severity=len_sev,
                    scope="segment",
                    can_override=True,
                    message=(
                        f"Target length ({tgt_len} chars, {actual_pct}% of source) exceeds "
                        f"configured {max_pct}% threshold."
                    ),
                    details={
                        "source_chars": src_len,
                        "target_chars": tgt_len,
                        "expansion_pct": actual_pct,
                        "max_length_expansion_pct": max_pct,
                    },
                )
            )

    return issues


def evaluate_document_inconsistencies(
    segments_summary: list[tuple[str, int, str, str]],
    *,
    qa_settings: dict[str, Any] | None = None,
) -> dict[str, QaIssueData]:
    """Check identical source_hash segments that have conflicting non-empty target_plain strings.

    Input tuples: (segment_id, ordinal, source_hash, target_plain_stripped)
    Returns mapping of segment_id -> QaIssueData.
    """
    profile = normalize_qa_profile(qa_settings)
    inc_sev = profile["inconsistency_severity"]
    if inc_sev == "off":
        return {}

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
                    severity=inc_sev,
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
