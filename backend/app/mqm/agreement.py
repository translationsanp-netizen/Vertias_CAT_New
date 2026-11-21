"""Reviewer agreement and calibration statistics.

The honesty rule of this module is simple and non-negotiable: **a statistic that cannot be computed is
reported as unavailable, with a reason, never as a number that looks good.** A single rater's agreement
with themselves is ``null`` (``insufficient_raters``), not ``1.0``. Cohen's κ with no variance in the
rating marginals is ``null`` (``undefined_marginals``), not ``0.0`` and not ``1.0``. Calibration is the
process of improving a shared understanding of the taxonomy, and it can only do that if the numbers are
real.

Agreement is measured on the **severity assigned per (segment, category)** pair. That is the level at which
two reviewers of the same document can meaningfully agree or disagree; comparing whole-document scores is
also reported (``score_delta_milli``) but it is a summary, not the agreement measure.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable

from app.mqm.framework import SEVERITIES, SEVERITY_RANK

REASON_INSUFFICIENT_RATERS = "insufficient_raters"
REASON_INSUFFICIENT_OBSERVATIONS = "insufficient_observations"
REASON_UNDEFINED_MARGINALS = "undefined_marginals"
REASON_NO_OVERLAP = "no_overlap"


@dataclass(frozen=True)
class AgreementResult:
    exact_agreement_milli: int | None
    adjacent_agreement_milli: int | None
    kappa_milli: int | None
    compared_pairs: int
    exact_matches: int
    adjacent_matches: int
    reason: str | None = None
    distribution: dict[str, int] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "exact_agreement_milli": self.exact_agreement_milli,
            "exact_agreement": (
                self.exact_agreement_milli / 1000.0 if self.exact_agreement_milli is not None else None
            ),
            "adjacent_agreement_milli": self.adjacent_agreement_milli,
            "adjacent_agreement": (
                self.adjacent_agreement_milli / 1000.0
                if self.adjacent_agreement_milli is not None
                else None
            ),
            "kappa_milli": self.kappa_milli,
            "kappa": self.kappa_milli / 1000.0 if self.kappa_milli is not None else None,
            "compared_pairs": self.compared_pairs,
            "exact_matches": self.exact_matches,
            "adjacent_matches": self.adjacent_matches,
            "reason": self.reason,
            "distribution": dict(self.distribution),
        }


@dataclass(frozen=True)
class Rating:
    """One reviewer's severity for one (segment, category) pair."""

    reviewer_id: str
    segment_id: str
    category: str
    severity: str


def _rating_key(rating: Rating) -> tuple[str, str]:
    return (rating.segment_id, rating.category)


def _index(ratings: Iterable[Rating]) -> dict[str, dict[tuple[str, str], str]]:
    index: dict[str, dict[tuple[str, str], str]] = {}
    for rating in ratings:
        if rating.severity not in SEVERITY_RANK:
            raise ValueError(f"Unknown severity '{rating.severity}' in agreement ratings.")
        index.setdefault(rating.reviewer_id, {})[_rating_key(rating)] = rating.severity
    return index


def _milli(numerator: int, denominator: int) -> int:
    if denominator <= 0:
        raise ValueError("denominator must be positive")
    return (numerator * 1000 + denominator // 2) // denominator


def compare_ratings(first: dict[tuple[str, str], str], second: dict[tuple[str, str], str]) -> dict[str, Any]:
    """Compare two reviewers' ratings on the keys they both rated."""
    shared = sorted(set(first) & set(second))
    exact = 0
    adjacent = 0
    distribution: dict[str, int] = {}
    for key in shared:
        a = first[key]
        b = second[key]
        delta = abs(SEVERITY_RANK[a] - SEVERITY_RANK[b])
        if delta == 0:
            exact += 1
        if delta <= 1:
            adjacent += 1
        bucket = f"{a}->{b}"
        distribution[bucket] = distribution.get(bucket, 0) + 1
    return {
        "compared_pairs": len(shared),
        "exact_matches": exact,
        "adjacent_matches": adjacent,
        "distribution": distribution,
    }


def cohen_kappa_milli(
    first: dict[tuple[str, str], str], second: dict[tuple[str, str], str]
) -> tuple[int | None, str | None]:
    """Cohen's κ × 1000 over the shared rating keys, or ``(None, reason)`` when it is undefined."""
    shared = sorted(set(first) & set(second))
    n = len(shared)
    if n == 0:
        return None, REASON_NO_OVERLAP
    if n < 2:
        return None, REASON_INSUFFICIENT_OBSERVATIONS

    observed = sum(1 for key in shared if first[key] == second[key])
    p_observed = observed / n

    def _marginals(ratings: dict[tuple[str, str], str]) -> dict[str, float]:
        counts = {severity: 0 for severity in SEVERITIES}
        for key in shared:
            counts[ratings[key]] += 1
        return {severity: count / n for severity, count in counts.items()}

    m1 = _marginals(first)
    m2 = _marginals(second)
    p_expected = sum(m1[severity] * m2[severity] for severity in SEVERITIES)
    if abs(1.0 - p_expected) < 1e-12:
        # Every rating is one class and both raters used the same one: κ is mathematically undefined.
        return None, REASON_UNDEFINED_MARGINALS
    kappa = (p_observed - p_expected) / (1.0 - p_expected)
    # Clamp to the mathematically possible range for κ given the marginals; floating point noise on a
    # perfectly agreeing pair must not surface as 1.0000000000002.
    kappa = max(-1.0, min(1.0, kappa))
    return int(round(kappa * 1000)), None


def agreement_between(ratings: Iterable[Rating]) -> tuple[AgreementResult, dict[str, Any]]:
    """Pairwise agreement for two or more reviewers.

    Returns the aggregate result (mean of the pairwise statistics, with the pair count) and a per-pair
    breakdown, because "the reviewers agreed 72%" is not actionable until you know *which* two disagreed.
    """
    index = _index(ratings)
    reviewer_ids = sorted(index)
    if len(reviewer_ids) < 2:
        return (
            AgreementResult(
                exact_agreement_milli=None,
                adjacent_agreement_milli=None,
                kappa_milli=None,
                compared_pairs=0,
                exact_matches=0,
                adjacent_matches=0,
                reason=REASON_INSUFFICIENT_RATERS,
            ),
            {"pairs": [], "reviewers": reviewer_ids},
        )

    pairs: list[dict[str, Any]] = []
    total_pairs = 0
    exact_total = 0
    adjacent_total = 0
    exact_milli_sum = 0
    adjacent_milli_sum = 0
    kappa_values: list[int] = []
    kappa_reasons: list[str] = []
    for i, left in enumerate(reviewer_ids):
        for right in reviewer_ids[i + 1 :]:
            comparison = compare_ratings(index[left], index[right])
            kappa, reason = cohen_kappa_milli(index[left], index[right])
            pair = {
                "reviewer_a": left,
                "reviewer_b": right,
                **comparison,
                "kappa_milli": kappa,
                "reason": reason,
            }
            if comparison["compared_pairs"] > 0:
                pair["exact_agreement_milli"] = _milli(
                    comparison["exact_matches"], comparison["compared_pairs"]
                )
                pair["adjacent_agreement_milli"] = _milli(
                    comparison["adjacent_matches"], comparison["compared_pairs"]
                )
            else:
                pair["exact_agreement_milli"] = None
                pair["adjacent_agreement_milli"] = None
            pairs.append(pair)
            if comparison["compared_pairs"] > 0:
                total_pairs += 1
                exact_total += comparison["exact_matches"]
                adjacent_total += comparison["adjacent_matches"]
                exact_milli_sum += pair["exact_agreement_milli"] or 0
                adjacent_milli_sum += pair["adjacent_agreement_milli"] or 0
            if kappa is not None:
                kappa_values.append(kappa)
            elif reason:
                kappa_reasons.append(reason)

    if total_pairs == 0:
        return (
            AgreementResult(
                exact_agreement_milli=None,
                adjacent_agreement_milli=None,
                kappa_milli=None,
                compared_pairs=0,
                exact_matches=0,
                adjacent_matches=0,
                reason=REASON_NO_OVERLAP,
            ),
            {"pairs": pairs, "reviewers": reviewer_ids},
        )

    reason: str | None = None
    if not kappa_values:
        reason = kappa_reasons[0] if kappa_reasons else REASON_UNDEFINED_MARGINALS
    elif kappa_reasons:
        # Some pairs produced κ and some did not: say so instead of quietly averaging fewer numbers.
        reason = kappa_reasons[0]

    return (
        AgreementResult(
            exact_agreement_milli=exact_milli_sum // total_pairs,
            adjacent_agreement_milli=adjacent_milli_sum // total_pairs,
            kappa_milli=(sum(kappa_values) // len(kappa_values)) if kappa_values else None,
            compared_pairs=total_pairs,
            exact_matches=exact_total,
            adjacent_matches=adjacent_total,
            reason=reason,
        ),
        {"pairs": pairs, "reviewers": reviewer_ids},
    )


def calibrate_against_reference(
    reference: Iterable[Rating], submission: Iterable[Rating]
) -> dict[str, Any]:
    """Compare one reviewer's calibration submission with a reference evaluation."""
    reference_index = _index(reference)
    submission_index = _index(submission)
    if not reference_index or not submission_index:
        return {
            "exact_agreement_milli": None,
            "adjacent_agreement_milli": None,
            "kappa_milli": None,
            "compared_pairs": 0,
            "reason": REASON_INSUFFICIENT_OBSERVATIONS,
            "pairs": [],
        }
    # The reference is a single named evaluation, so there is exactly one pair to compare.
    reference_reviewer = sorted(reference_index)[0]
    submission_reviewer = sorted(submission_index)[0]
    comparison = compare_ratings(reference_index[reference_reviewer], submission_index[submission_reviewer])
    kappa, reason = cohen_kappa_milli(
        reference_index[reference_reviewer], submission_index[submission_reviewer]
    )
    if comparison["compared_pairs"] == 0:
        return {
            "exact_agreement_milli": None,
            "adjacent_agreement_milli": None,
            "kappa_milli": None,
            "compared_pairs": 0,
            "reason": REASON_NO_OVERLAP,
            "pairs": [],
        }
    return {
        "exact_agreement_milli": _milli(comparison["exact_matches"], comparison["compared_pairs"]),
        "adjacent_agreement_milli": _milli(
            comparison["adjacent_matches"], comparison["compared_pairs"]
        ),
        "kappa_milli": kappa,
        "compared_pairs": comparison["compared_pairs"],
        "reason": reason,
        "distribution": comparison["distribution"],
        "pairs": [
            {
                "reference_reviewer": reference_reviewer,
                "submission_reviewer": submission_reviewer,
                **comparison,
                "kappa_milli": kappa,
                "reason": reason,
            }
        ],
    }


def detect_disagreement(
    evaluations: list[dict[str, Any]],
    *,
    score_tolerance_milli: int = 2_000,
) -> list[dict[str, Any]]:
    """Structural disagreement detection between submitted evaluations of one document.

    Two independent triggers, both explainable to a human:

    * **score divergence** — the normalised scores differ by more than the tolerance;
    * **severity disagreement** — the same (segment, category) has a different severity in two evaluations.

    Detection never mutates an evaluation: it produces the candidate list an adjudicator works from.
    """
    candidates: list[dict[str, Any]] = []
    usable = [e for e in evaluations if e.get("state") in {"submitted", "locked"}]
    for i, left in enumerate(usable):
        for right in usable[i + 1 :]:
            left_reviewer = left.get("reviewer_id")
            right_reviewer = right.get("reviewer_id")
            if left_reviewer == right_reviewer:
                continue
            left_score = int(left.get("normalised_score_milli") or 0)
            right_score = int(right.get("normalised_score_milli") or 0)
            delta = abs(left_score - right_score)
            triggers: list[str] = []
            severity_conflicts: list[dict[str, Any]] = []

            left_ratings = {
                (r["segment_id"], r["category"]): r["severity"] for r in left.get("ratings") or ()
            }
            right_ratings = {
                (r["segment_id"], r["category"]): r["severity"] for r in right.get("ratings") or ()
            }
            for key in sorted(set(left_ratings) & set(right_ratings)):
                if left_ratings[key] != right_ratings[key]:
                    severity_conflicts.append(
                        {
                            "segment_id": key[0],
                            "category": key[1],
                            "severity_a": left_ratings[key],
                            "severity_b": right_ratings[key],
                        }
                    )

            if delta > score_tolerance_milli:
                triggers.append("score_divergence")
            if severity_conflicts:
                triggers.append("severity_disagreement")
            if left.get("outcome") != right.get("outcome"):
                triggers.append("outcome_mismatch")

            if not triggers:
                continue

            candidates.append(
                {
                    "evaluation_a_id": left.get("id"),
                    "evaluation_b_id": right.get("id"),
                    "reviewer_a_id": left_reviewer,
                    "reviewer_b_id": right_reviewer,
                    "score_a_milli": left_score,
                    "score_b_milli": right_score,
                    "score_delta_milli": delta,
                    "score_tolerance_milli": score_tolerance_milli,
                    "triggers": triggers,
                    "severity_conflicts": severity_conflicts[:50],
                    "severity_conflict_count": len(severity_conflicts),
                }
            )
    return candidates
