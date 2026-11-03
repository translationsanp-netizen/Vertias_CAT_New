"""Unit tests for Release 2 QA profile presets, expanded linguistic/technical QA rules, and TM source diffs."""

from __future__ import annotations

from app.qa.engine import evaluate_segment_qa, normalize_qa_profile
from app.services.tm_service import compute_source_diff_tokens


def test_normalize_qa_profile_presets_and_overrides() -> None:
    std = normalize_qa_profile(None)
    assert std["preset"] == "standard"
    assert std["numbers_severity"] == "warning"
    assert std["forbidden_terms_severity"] == "error"

    strict = normalize_qa_profile({"preset": "strict"})
    assert strict["numbers_severity"] == "error"
    assert strict["urls_emails_severity"] == "error"
    assert strict["brackets_severity"] == "error"
    assert strict["max_length_expansion_pct"] == 200

    rapid = normalize_qa_profile({"preset": "rapid"})
    assert rapid["repeated_words_severity"] == "off"
    assert rapid["brackets_severity"] == "off"
    assert rapid["length_expansion_severity"] == "off"

    custom = normalize_qa_profile(
        {"preset": "standard", "numbers_severity": "error", "max_length_expansion_pct": 175}
    )
    assert custom["numbers_severity"] == "error"
    assert custom["max_length_expansion_pct"] == 175


def test_release2_qa_rules_url_repeated_words_brackets_trailing_space_and_length() -> None:
    src = "Submit report to support@tmu.gov.af via https://tmu.gov.af/intake today."
    findings = evaluate_segment_qa(
        source_text=src,
        source_plain=src,
        target_text="گزارش گزارش را به (support@wrong.org ارسال نمایید. ",
        source_tags=[],
        source_locale="en-US",
        target_locale="fa-AF",
        qa_settings={
            "preset": "custom",
            "urls_emails_severity": "error",
            "repeated_words_severity": "warning",
            "brackets_severity": "error",
            "whitespace_severity": "warning",
            "length_expansion_severity": "warning",
            "max_length_expansion_pct": 110,
        },
    )
    by_code = {f.rule_id: f for f in findings}
    assert "url_email.mismatch" in by_code
    assert by_code["url_email.mismatch"].severity == "error"
    assert "text.repeated_word" in by_code
    assert "punctuation.unbalanced_brackets" in by_code
    assert by_code["punctuation.unbalanced_brackets"].severity == "error"
    assert "whitespace.trailing_mismatch" in by_code


def test_length_expansion_rule_triggers_and_can_be_disabled() -> None:
    long_source = "Standard procurement compliance verification clause."
    bloated_target = " ".join(["ماده تطبیق تدارکات معیاری"] * 12) + "."

    warn_findings = evaluate_segment_qa(
        source_text=long_source,
        source_plain=long_source,
        target_text=bloated_target,
        source_tags=[],
        source_locale="en-US",
        target_locale="fa-AF",
        qa_settings={"preset": "standard", "max_length_expansion_pct": 180},
    )
    assert any(f.rule_id == "length.expansion_exceeded" for f in warn_findings)

    off_findings = evaluate_segment_qa(
        source_text=long_source,
        source_plain=long_source,
        target_text=bloated_target,
        source_tags=[],
        source_locale="en-US",
        target_locale="fa-AF",
        qa_settings={"preset": "rapid"},
    )
    assert not any(f.rule_id == "length.expansion_exceeded" for f in off_findings)


def test_compute_source_diff_tokens_highlights_word_edits() -> None:
    tokens = compute_source_diff_tokens(
        "The contractor must deliver monthly financial statements.",
        "The contractor must deliver annual financial statements.",
    )
    ops = [(t["op"], t["text"].strip()) for t in tokens if t["text"].strip()]
    assert ("delete", "annual") in ops
    assert ("insert", "monthly") in ops
    assert any(op == "equal" and "contractor" in txt for op, txt in ops)
