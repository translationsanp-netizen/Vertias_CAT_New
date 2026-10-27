"""Unit tests for inline tag AST validation and configurable QA rules."""

from __future__ import annotations

from app.domain.tags import TagSpec, parse_tagged_text_to_ast, validate_target_tags
from app.qa.engine import (
    RecognizedConceptHit,
    evaluate_document_inconsistencies,
    evaluate_segment_qa,
    extract_canonical_numbers,
)


def _sample_tags() -> list[TagSpec]:
    return [
        TagSpec("g1", "open", "g1", "bold", {"slot_kind": "formatted_span"}),
        TagSpec("ph1", "placeholder", None, "{amount}", {"slot_kind": "placeholder"}, "{amount}"),
        TagSpec("g1", "close", "g1", "bold", {"slot_kind": "formatted_span"}),
        TagSpec("g2", "open", "g2", "link", {"slot_kind": "formatted_span"}),
        TagSpec("g2", "close", "g2", "link", {"slot_kind": "formatted_span"}),
        TagSpec("x1", "standalone", None, "footnote:2", {"slot_kind": "inline_xml_in_run"}),
    ]


def test_tag_ast_catches_crossed_nesting_unclosed_and_malformed_tags() -> None:
    ast_crossed, iss_crossed = parse_tagged_text_to_ast("<g1>bold <g2>both</g1> link</g2>")
    assert ast_crossed is None
    assert any(i.rule_id == "tag.crossed_nesting" for i in iss_crossed)

    ast_unclosed, iss_unclosed = parse_tagged_text_to_ast("<g1>missing close")
    assert ast_unclosed is None
    assert any(i.rule_id == "tag.unclosed_open" for i in iss_unclosed)

    ast_bad_sa, iss_bad_sa = parse_tagged_text_to_ast("<x1>not self closing")
    assert ast_bad_sa is None
    assert any(i.rule_id == "tag.malformed_syntax" for i in iss_bad_sa)


def test_validate_target_tags_allows_reordering_and_catches_missing_or_extra() -> None:
    specs = _sample_tags()
    # Reordered <g2> before <g1><ph1/></g1> + <x1/> is 100% legal!
    ok_issues = validate_target_tags(specs, "Via <g2>portail</g2> payez <g1><ph1/></g1><x1/>.")
    assert ok_issues == []

    # Missing <ph1/> and <x1/> + extra <g9>
    bad_issues = validate_target_tags(specs, "Via <g2>portail</g2> payez <g1>montant</g1> <g9>oops</g9>.")
    rule_ids = {i.rule_id for i in bad_issues}
    assert "placeholder.mismatch" in rule_ids
    assert "tag.missing" in rule_ids
    assert "tag.extra" in rule_ids


def test_number_extraction_equates_eastern_arabic_and_western_digits() -> None:
    assert extract_canonical_numbers("Payment of 1,250.50 within 30 days") == ["1250.50", "30"]
    assert extract_canonical_numbers("پرداخت ۱۲۵۰.۵۰ در ظرف ۳۰ روز") == ["1250.50", "30"]


def test_qa_engine_evaluates_terms_numbers_illegal_xml_and_inconsistencies() -> None:
    specs = [TagSpec("g1", "open", "g1", "bold", {}), TagSpec("g1", "close", "g1", "bold", {})]
    terms = [
        RecognizedConceptHit(
            concept_id="c1",
            source_term="statutory law",
            preferred_targets=["قانون موضوعه"],
            admitted_targets=[],
            forbidden_targets=["قانون عرفی"],
        )
    ]

    # Forbidden term + wrong number + illegal control char \x07
    issues = evaluate_segment_qa(
        source_text="Governed by <g1>statutory law</g1> within 30 days.",
        source_plain="Governed by statutory law within 30 days.",
        target_text="تابع <g1>قانون عرفی</g1> در ظرف ۴۵ روز\x07.",
        source_tags=specs,
        source_locale="en-US",
        target_locale="fa-AF",
        recognized_terms=terms,
        require_non_empty=True,
    )
    by_rule = {i.rule_id: i for i in issues}
    assert "xml.illegal_char" in by_rule and by_rule["xml.illegal_char"].can_override is False
    assert "term.forbidden" in by_rule and by_rule["term.forbidden"].severity == "error"
    assert "term.missing_preferred" in by_rule and by_rule["term.missing_preferred"].severity == "warning"
    assert "number.mismatch" in by_rule and by_rule["number.mismatch"].severity == "warning"

    # Document-level repetition inconsistency check
    inc = evaluate_document_inconsistencies(
        [
            ("s1", 1, "hashA", "کیفیت تضمین شده"),
            ("s2", 5, "hashA", "کنترول کیفیت"),
        ]
    )
    assert set(inc.keys()) == {"s1", "s2"}
    assert inc["s1"].rule_id == "consistency.inconsistent_target"
