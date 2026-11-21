"""Phase 21 unit tests — the MQM taxonomy, the weighted arithmetic and the agreement statistics.

These are pure-function tests: no database, no HTTP. They pin the properties that make a *score* a
reproducible claim rather than a number:

* an unknown category or severity is refused, never coerced to "other";
* ``neutral`` (informational) findings can never contribute points or fail a document;
* the same counts and weights always produce the same milli-score, and the calculation breakdown explains
  it line by line;
* the digest of a definition is stable, so a published version can be proven unedited;
* agreement statistics report ``null`` with a reason when they are mathematically unavailable instead of
  inventing 1.0 or 0.0.
"""

from __future__ import annotations

import pytest
from app.mqm import agreement, framework, scoring


# ══════════════════════════════════════════════════════════════════════════════
# Taxonomy
# ══════════════════════════════════════════════════════════════════════════════
def test_default_framework_declares_every_base_category_and_severity() -> None:
    definition = framework.default_framework_definition()
    keys = [c["key"] for c in definition["categories"]]
    assert keys[: len(framework.BASE_CATEGORIES)] == [c.key for c in framework.BASE_CATEGORIES]
    assert definition["severities"] == list(framework.SEVERITIES)
    assert definition["schema"] == "mqm-framework-v1"
    # The starter taxonomy names the defect classes the brief calls out, so a reviewer is not left to
    # invent vocabulary on their first evaluation.
    accuracy = next(c for c in definition["categories"] if c["key"] == "accuracy")
    assert {"mistranslation", "omission", "addition"} <= set(accuracy["subcategories"])


def test_custom_categories_are_additive_and_cannot_shadow_base_keys() -> None:
    definition = framework.normalize_framework_definition(
        {
            "categories": [
                {"key": "legal", "label": "Legal convention", "subcategories": ["citation_format"]},
                {"key": "accuracy", "label": "Accuracy (refined)", "subcategories": ["harmonisation"]},
            ]
        }
    )
    by_key = framework.category_map(definition)
    assert "legal" in by_key and by_key["legal"]["custom"] is True
    # Refining a base category keeps its identity and unions its subcategories.
    assert by_key["accuracy"]["custom"] is False
    assert by_key["accuracy"]["label"] == "Accuracy (refined)"
    assert {"mistranslation", "harmonisation"} <= set(by_key["accuracy"]["subcategories"])


def test_a_category_key_must_be_a_stable_identifier() -> None:
    with pytest.raises(framework.FrameworkDefinitionError, match="lower-case letters"):
        framework.normalize_framework_definition(
            {"categories": [{"key": "Legal Convention", "label": "Legal"}]}
        )
    with pytest.raises(framework.FrameworkDefinitionError, match="must not be empty"):
        framework.normalize_framework_definition({"categories": [{"key": "legal"}]})


def test_the_digest_is_stable_and_changes_with_the_definition() -> None:
    first = framework.default_framework_definition()
    second = framework.default_framework_definition()
    assert framework.definition_digest(first) == framework.definition_digest(second)

    changed = framework.normalize_framework_definition(
        {"categories": [{"key": "legal", "label": "Legal convention"}]}
    )
    assert framework.definition_digest(changed) != framework.definition_digest(first)
    # JSON key order must not influence the digest, otherwise an equivalent policy would look altered.
    assert framework.canonical_json({"b": 1, "a": 2}) == framework.canonical_json({"a": 2, "b": 1})


@pytest.mark.parametrize(
    ("category", "severity", "subcategory", "fragment"),
    [
        ("nonexistent", "major", None, "not part of this quality framework"),
        ("accuracy", "blocker", None, "not an MQM severity"),
        ("accuracy", "major", "not_a_subcategory", "not declared for category 'accuracy'"),
    ],
)
def test_finding_validation_refuses_unknown_taxonomy_terms(
    category: str, severity: str, subcategory: str | None, fragment: str
) -> None:
    definition = framework.default_framework_definition()
    with pytest.raises(framework.FrameworkDefinitionError, match=fragment):
        framework.validate_finding_taxonomy(
            definition, category=category, severity=severity, subcategory=subcategory
        )


def test_finding_validation_normalises_case_and_accepts_declared_subcategories() -> None:
    definition = framework.default_framework_definition()
    assert framework.validate_finding_taxonomy(
        definition, category="Accuracy", severity="MAJOR", subcategory="Omission"
    ) == ("accuracy", "major", "omission")


def test_severity_order_is_worst_to_least() -> None:
    assert framework.SEVERITIES == ("critical", "major", "minor", "neutral")
    assert framework.SEVERITY_RANK["critical"] < framework.SEVERITY_RANK["neutral"]
    assert "neutral" not in framework.DEFECT_SEVERITIES


# ══════════════════════════════════════════════════════════════════════════════
# Scoring profiles
# ══════════════════════════════════════════════════════════════════════════════
def _categories() -> list[str]:
    return [c["key"] for c in framework.default_framework_definition()["categories"]]


def test_default_profile_covers_every_category_and_forbids_non_zero_neutral() -> None:
    definition = scoring.default_scoring_definition(framework_categories=_categories())
    assert set(definition["weights"]) == set(_categories())
    assert all(row["neutral"] == 0 for row in definition["weights"].values())
    assert definition["normalisation"] == scoring.NORM_PER_1000_WORDS

    with pytest.raises(scoring.ScoringProfileError, match="neutral-informational findings must weigh 0"):
        scoring.normalize_scoring_definition(
            {
                "weights": {
                    "accuracy": {"critical": 25, "major": 5, "minor": 1, "neutral": 3},
                }
            },
            framework_categories=["accuracy"],
        )


def test_weights_must_not_invert_and_a_defect_must_score() -> None:
    with pytest.raises(scoring.ScoringProfileError, match="must not invert"):
        scoring.normalize_scoring_definition(
            {"weights": {"accuracy": {"critical": 1, "major": 5, "minor": 1, "neutral": 0}}},
            framework_categories=["accuracy"],
        )
    with pytest.raises(scoring.ScoringProfileError, match="at least 1"):
        scoring.normalize_scoring_definition(
            {"weights": {"accuracy": {"critical": 0, "major": 0, "minor": 0, "neutral": 0}}},
            framework_categories=["accuracy"],
        )


def test_a_profile_that_omits_a_framework_category_is_refused() -> None:
    framework_definition = framework.default_framework_definition()
    profile = scoring.normalize_scoring_definition(
        {"weights": {"accuracy": {"critical": 25, "major": 5, "minor": 1, "neutral": 0}}},
        framework_categories=["accuracy"],
    )
    with pytest.raises(scoring.ScoringProfileError, match="no weights for framework categories"):
        scoring.validate_score_against_framework(profile, framework_definition)


def test_unknown_weight_categories_are_refused() -> None:
    with pytest.raises(scoring.ScoringProfileError, match="does not declare"):
        scoring.normalize_scoring_definition(
            {"weights": {"invented": {"critical": 25, "major": 5, "minor": 1, "neutral": 0}}},
            framework_categories=["accuracy"],
        )


# ══════════════════════════════════════════════════════════════════════════════
# Weighted score + normalisation
# ══════════════════════════════════════════════════════════════════════════════
def _weights(**overrides: dict[str, int]) -> dict[str, dict[str, int]]:
    base = {
        category: {"critical": 25, "major": 5, "minor": 1, "neutral": 0}
        for category in _categories()
    }
    base.update(overrides)
    return base


def _counts(**by_category: dict[str, int]) -> dict[str, dict[str, int]]:
    counts = {category: {s: 0 for s in framework.SEVERITIES} for category in _categories()}
    for category, severities in by_category.items():
        counts[category].update(severities)
    return counts


def test_weighted_points_and_per_1000_word_normalisation_are_exact() -> None:
    # 2 critical (2×25 = 50) + 3 major (3×5 = 15) + 4 minor (4×1 = 4) = 69 points over 1,000 words.
    result = scoring.compute_score(
        counts=_counts(accuracy={"critical": 2}, terminology={"major": 3}, language={"minor": 4}),
        weights=_weights(),
        normalisation=scoring.NORM_PER_1000_WORDS,
        segments_evaluated=100,
        words_evaluated=1_000,
        fail_above_milli=100_000,
        critical_limit=5,
        major_limit=20,
    )
    assert result.weighted_points == 69
    assert result.normalised_milli == 69_000  # 69 points per 1,000 words → 69.000
    assert result.outcome == scoring.OUTCOME_PASS
    assert result.severity_totals == {"critical": 2, "major": 3, "minor": 4, "neutral": 0}
    calc = result.calculation
    assert calc["units"] == 1_000 and calc["scale"] == 1000
    assert calc["by_category"][0]["category"] == "accuracy"
    assert calc["by_category"][0]["points"] == 50
    assert calc["digest"] and len(calc["digest"]) == 64


def test_normalisation_units_change_the_score_but_not_the_points() -> None:
    counts = _counts(style={"major": 4})
    base = dict(
        counts=counts,
        weights=_weights(),
        fail_above_milli=10_000,
        critical_limit=0,
        major_limit=100,
        segments_evaluated=200,
        words_evaluated=2_000,
    )
    per_words = scoring.compute_score(
        normalisation=scoring.NORM_PER_1000_WORDS, **base
    )
    per_segments = scoring.compute_score(
        normalisation=scoring.NORM_PER_1000_SEGMENTS, **base
    )
    per_segment = scoring.compute_score(normalisation=scoring.NORM_PER_SEGMENT, **base)
    raw = scoring.compute_score(normalisation=scoring.NORM_RAW, **base)

    assert {r.weighted_points for r in (per_words, per_segments, per_segment, raw)} == {20}
    assert per_words.normalised_milli == 10_000  # 20 × 1000 / 2000 words
    assert per_segments.normalised_milli == 100_000  # 20 × 1000 / 200 segments
    assert per_segment.normalised_milli == 100  # 20 / 200 segments → 0.100
    assert raw.normalised_milli == 20_000  # 20.000, unnormalised


def test_threshold_breach_fails_the_document() -> None:
    result = scoring.compute_score(
        counts=_counts(accuracy={"critical": 1}),
        weights=_weights(),
        normalisation=scoring.NORM_PER_1000_WORDS,
        segments_evaluated=10,
        words_evaluated=100,
        fail_above_milli=10_000,
        critical_limit=5,
        major_limit=20,
    )
    # 25 points over 100 words = 250.000 per 1,000 words, far above the 10.000 threshold.
    assert result.normalised_milli == 250_000
    assert result.outcome == scoring.OUTCOME_FAIL
    assert any("exceeds the threshold" in reason for reason in result.calculation["failure_reasons"])


def test_severity_limits_fail_a_document_even_below_the_score_threshold() -> None:
    result = scoring.compute_score(
        counts=_counts(accuracy={"critical": 3}),
        weights=_weights(),
        normalisation=scoring.NORM_PER_1000_WORDS,
        segments_evaluated=100,
        words_evaluated=100_000,  # 0.750 per 1,000 words: well under a 10.000 threshold
        fail_above_milli=10_000,
        critical_limit=2,
        major_limit=20,
    )
    assert result.normalised_milli < 10_000
    assert result.outcome == scoring.OUTCOME_FAIL
    assert any("critical finding(s) exceed" in r for r in result.calculation["failure_reasons"])


def test_neutral_findings_are_counted_reported_and_never_scored() -> None:
    result = scoring.compute_score(
        counts=_counts(style={"neutral": 1_000}),
        weights=_weights(),
        normalisation=scoring.NORM_PER_1000_WORDS,
        segments_evaluated=100,
        words_evaluated=1_000,
        fail_above_milli=0,
        critical_limit=0,
        major_limit=0,
    )
    assert result.weighted_points == 0
    assert result.normalised_milli == 0
    assert result.outcome == scoring.OUTCOME_PASS
    assert result.severity_totals["neutral"] == 1_000
    assert result.calculation["by_category"][0]["points"] == 0


def test_normalising_with_no_units_is_refused_rather_than_divided_by_zero() -> None:
    with pytest.raises(scoring.ScoringProfileError, match="at least one unit"):
        scoring.compute_score(
            counts=_counts(accuracy={"minor": 1}),
            weights=_weights(),
            normalisation=scoring.NORM_PER_1000_WORDS,
            segments_evaluated=0,
            words_evaluated=0,
            fail_above_milli=10_000,
            critical_limit=0,
            major_limit=0,
        )


def test_scoring_a_category_without_weights_is_refused() -> None:
    weights = _weights()
    weights.pop("domain")
    with pytest.raises(scoring.ScoringProfileError, match="Publish a new profile version"):
        scoring.compute_score(
            counts=_counts(domain={"minor": 1}),
            weights=weights,
            normalisation=scoring.NORM_PER_1000_WORDS,
            segments_evaluated=10,
            words_evaluated=100,
            fail_above_milli=10_000,
            critical_limit=0,
            major_limit=0,
        )


def test_scores_are_reproducible_from_the_stored_breakdown() -> None:
    counts = _counts(accuracy={"critical": 1}, locale={"minor": 2})
    first = scoring.compute_score(
        counts=counts,
        weights=_weights(),
        normalisation=scoring.NORM_PER_1000_SEGMENTS,
        segments_evaluated=250,
        words_evaluated=4_321,
        fail_above_milli=12_500,
        critical_limit=1,
        major_limit=10,
    )
    second = scoring.compute_score(
        counts=counts,
        weights=_weights(),
        normalisation=scoring.NORM_PER_1000_SEGMENTS,
        segments_evaluated=250,
        words_evaluated=4_321,
        fail_above_milli=12_500,
        critical_limit=1,
        major_limit=10,
    )
    assert first.as_dict() == second.as_dict()
    # Recomputing from the *breakdown* alone reproduces the number, which is the auditability claim.
    breakdown_points = sum(row["points"] for row in first.calculation["by_category"])
    assert breakdown_points == first.weighted_points


def test_dominant_categories_rank_defects_and_ignore_neutral_noise() -> None:
    counts = _counts(
        accuracy={"critical": 1},
        style={"neutral": 50, "minor": 2},
        formatting={"major": 3},
    )
    ranked = scoring.dominant_categories(counts, limit=3)
    assert [row["category"] for row in ranked][:2] == ["formatting", "style"]
    assert all(row["defects"] > 0 for row in ranked)


# ══════════════════════════════════════════════════════════════════════════════
# Agreement and calibration
# ══════════════════════════════════════════════════════════════════════════════
def _ratings(reviewer: str, pairs: list[tuple[str, str, str]]) -> list[agreement.Rating]:
    return [
        agreement.Rating(reviewer_id=reviewer, segment_id=seg, category=cat, severity=sev)
        for seg, cat, sev in pairs
    ]


def test_one_rater_reports_unavailable_not_perfect_agreement() -> None:
    result, detail = agreement.agreement_between(_ratings("r1", [("s1", "accuracy", "major")]))
    assert result.exact_agreement_milli is None
    assert result.kappa_milli is None
    assert result.reason == agreement.REASON_INSUFFICIENT_RATERS
    assert detail["reviewers"] == ["r1"]


def test_two_raters_agreeing_exactly_report_full_agreement_and_kappa() -> None:
    pairs = [("s1", "accuracy", "major"), ("s2", "style", "minor"), ("s3", "accuracy", "critical")]
    result, detail = agreement.agreement_between(
        _ratings("r1", pairs) + _ratings("r2", pairs)
    )
    assert result.exact_agreement_milli == 1_000
    assert result.adjacent_agreement_milli == 1_000
    assert result.compared_pairs == 1
    # Perfect agreement with varied severity use is κ = 1, and that is a real, computed number.
    assert result.kappa_milli == 1_000
    assert result.reason is None
    assert detail["pairs"][0]["exact_matches"] == 3


def test_kappa_is_reported_as_undefined_when_every_rating_is_one_class() -> None:
    # Both reviewers used exactly one severity for every observation: expected agreement is 1, so κ has a
    # zero denominator. Reporting 1.0 (or 0.0) here would be an invented statistic.
    pairs = [("s1", "accuracy", "major"), ("s2", "style", "major")]
    result, _detail = agreement.agreement_between(_ratings("r1", pairs) + _ratings("r2", pairs))
    assert result.exact_agreement_milli == 1_000
    assert result.kappa_milli is None
    assert result.reason == agreement.REASON_UNDEFINED_MARGINALS


def test_adjacent_severity_counts_as_partial_agreement_and_kappa_is_computed() -> None:
    left = _ratings(
        "r1",
        [("s1", "accuracy", "critical"), ("s2", "accuracy", "minor"), ("s3", "style", "major")],
    )
    right = _ratings(
        "r2",
        [("s1", "accuracy", "major"), ("s2", "accuracy", "minor"), ("s3", "style", "minor")],
    )
    result, detail = agreement.agreement_between(left + right)
    assert result.exact_agreement_milli == 333  # 1 of 3 exact
    assert result.adjacent_agreement_milli == 1_000  # every pair is one step or exact
    assert result.kappa_milli is not None
    assert -1_000 <= result.kappa_milli <= 1_000
    assert detail["pairs"][0]["distribution"]


def test_no_overlap_between_reviewers_is_reported_as_such() -> None:
    result, _ = agreement.agreement_between(
        _ratings("r1", [("s1", "accuracy", "major")])
        + _ratings("r2", [("s2", "accuracy", "major")])
    )
    assert result.compared_pairs == 0
    assert result.reason == agreement.REASON_NO_OVERLAP


def test_calibration_against_a_reference_reports_real_numbers() -> None:
    reference = _ratings(
        "ref",
        [
            ("s1", "accuracy", "critical"),
            ("s2", "accuracy", "minor"),
            ("s3", "style", "major"),
            ("s4", "terminology", "minor"),
        ],
    )
    submission = _ratings(
        "rev",
        [
            ("s1", "accuracy", "critical"),
            ("s2", "accuracy", "major"),
            ("s3", "style", "major"),
            ("s4", "terminology", "neutral"),
        ],
    )
    stats = agreement.calibrate_against_reference(reference, submission)
    assert stats["compared_pairs"] == 4
    assert stats["exact_agreement_milli"] == 500  # s1 and s3 exact
    assert stats["adjacent_agreement_milli"] == 1_000  # s2 and s4 are one step away
    assert stats["pairs"][0]["submission_reviewer"] == "rev"


def test_calibration_without_an_overlapping_finding_reports_unavailable() -> None:
    stats = agreement.calibrate_against_reference(
        _ratings("ref", [("s1", "accuracy", "major")]),
        _ratings("rev", [("s9", "accuracy", "major")]),
    )
    assert stats["compared_pairs"] == 0
    assert stats["exact_agreement_milli"] is None
    assert stats["reason"] == agreement.REASON_NO_OVERLAP


def test_disagreement_detection_is_structural_and_never_merges_evaluations() -> None:
    evaluations = [
        {
            "id": "e1",
            "reviewer_id": "r1",
            "state": "submitted",
            "outcome": "pass",
            "normalised_score_milli": 2_000,
            "ratings": [{"segment_id": "s1", "category": "accuracy", "severity": "minor"}],
        },
        {
            "id": "e2",
            "reviewer_id": "r2",
            "state": "submitted",
            "outcome": "fail",
            "normalised_score_milli": 12_000,
            "ratings": [{"segment_id": "s1", "category": "accuracy", "severity": "critical"}],
        },
    ]
    candidates = agreement.detect_disagreement(evaluations, score_tolerance_milli=2_000)
    assert len(candidates) == 1
    candidate = candidates[0]
    assert candidate["triggers"] == [
        "score_divergence",
        "severity_disagreement",
        "outcome_mismatch",
    ]
    assert candidate["score_delta_milli"] == 10_000
    assert candidate["severity_conflict_count"] == 1
    # Detection is read-only: the input evaluations are untouched.
    assert evaluations[0]["normalised_score_milli"] == 2_000


def test_agreeing_evaluations_raise_no_disagreement() -> None:
    ratings = [{"segment_id": "s1", "category": "accuracy", "severity": "major"}]
    evaluations = [
        {
            "id": "e1",
            "reviewer_id": "r1",
            "state": "submitted",
            "outcome": "pass",
            "normalised_score_milli": 5_000,
            "ratings": ratings,
        },
        {
            "id": "e2",
            "reviewer_id": "r2",
            "state": "submitted",
            "outcome": "pass",
            "normalised_score_milli": 6_000,
            "ratings": ratings,
        },
    ]
    assert agreement.detect_disagreement(evaluations, score_tolerance_milli=2_000) == []


def test_draft_evaluations_are_never_compared() -> None:
    evaluations = [
        {
            "id": "e1",
            "reviewer_id": "r1",
            "state": "draft",
            "outcome": "pending",
            "normalised_score_milli": 0,
            "ratings": [],
        },
        {
            "id": "e2",
            "reviewer_id": "r2",
            "state": "submitted",
            "outcome": "pass",
            "normalised_score_milli": 9_000,
            "ratings": [],
        },
    ]
    assert agreement.detect_disagreement(evaluations) == []


def test_unknown_severity_in_agreement_input_is_rejected() -> None:
    with pytest.raises(ValueError, match="Unknown severity"):
        agreement.agreement_between(
            _ratings("r1", [("s1", "accuracy", "blocker")])
            + _ratings("r2", [("s1", "accuracy", "blocker")])
        )
