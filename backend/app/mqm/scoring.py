"""Weighted MQM scoring: pure arithmetic, deliberately transparent.

A score is a *claim about a policy*: "this document is 12.4 penalty points per 1,000 words against a
threshold of 10.0, under these category weights, with these severity weights, normalised per 1,000 source
words". If any of those ingredients can change after the fact, the historical number silently becomes a
claim about a policy that never existed. Phase 21 therefore:

* stores a **versioned, immutable** scoring profile (see :mod:`app.mqm.framework` for the versioning rule);
* snapshots the *resolved* weights, unit, counts and limits onto the evaluation row;
* returns the calculation step by step, so a project manager can audit why a document failed.

All money-like quantities are integers. A score is carried as ``*_milli`` (points × 1000) so that
comparisons are exact and identical on SQLite and PostgreSQL 16 — the platform does not pretend to
floating-point precision it cannot reproduce on both dialects.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.mqm.framework import (
    BASE_CATEGORY_KEYS,
    DEFECT_SEVERITIES,
    SEVERITIES,
    SEVERITY_CRITICAL,
    SEVERITY_MAJOR,
    SEVERITY_MINOR,
    SEVERITY_NEUTRAL,
    DEFAULT_SEVERITY_WEIGHTS,
    FrameworkDefinitionError,
    canonical_json,
)

NORM_PER_1000_WORDS = "per_1000_words"
NORM_PER_1000_SEGMENTS = "per_1000_segments"
NORM_PER_SEGMENT = "per_segment"
NORM_RAW = "raw"

NORMALISATIONS: tuple[str, ...] = (
    NORM_PER_1000_WORDS,
    NORM_PER_1000_SEGMENTS,
    NORM_PER_SEGMENT,
    NORM_RAW,
)

#: Multiplier applied to the weighted point total before dividing by the unit count.
_NORM_SCALE: dict[str, int] = {
    NORM_PER_1000_WORDS: 1000,
    NORM_PER_1000_SEGMENTS: 1000,
    NORM_PER_SEGMENT: 1,
    NORM_RAW: 1,
}

EVALUATION_UNIT_SEGMENT = "segment"
EVALUATION_UNIT_DOCUMENT = "document"
EVALUATION_UNITS: tuple[str, ...] = (EVALUATION_UNIT_SEGMENT, EVALUATION_UNIT_DOCUMENT)

OUTCOME_PASS = "pass"
OUTCOME_FAIL = "fail"
OUTCOME_PENDING = "pending"

MAX_WEIGHT = 1000
MAX_SCORE_MILLI = 1_000_000_000


class ScoringProfileError(ValueError):
    """A scoring profile is incoherent. Raised before anything is persisted or scored."""


@dataclass(frozen=True)
class ScoreResult:
    weighted_points: int
    normalised_milli: int
    threshold_milli: int
    outcome: str
    calculation: dict[str, Any]
    counts: dict[str, dict[str, int]]
    severity_totals: dict[str, int]

    def as_dict(self) -> dict[str, Any]:
        return {
            "weighted_points": self.weighted_points,
            "normalised_score_milli": self.normalised_milli,
            "normalised_score": self.normalised_milli / 1000.0,
            "threshold_milli": self.threshold_milli,
            "threshold": self.threshold_milli / 1000.0,
            "outcome": self.outcome,
            "calculation": self.calculation,
            "counts": self.counts,
            "severity_totals": self.severity_totals,
        }


def _as_int(value: Any, *, field: str) -> int:
    if isinstance(value, bool):
        raise ScoringProfileError(f"{field} must be an integer, not a boolean.")
    try:
        number = int(value)
    except (TypeError, ValueError) as exc:
        raise ScoringProfileError(f"{field} must be an integer.") from exc
    return number


def _clean_weight(value: Any, *, field: str) -> int:
    weight = _as_int(value, field=field)
    if weight < 0 or weight > MAX_WEIGHT:
        raise ScoringProfileError(f"{field} must be between 0 and {MAX_WEIGHT}.")
    return weight


def normalize_scoring_definition(
    raw: dict[str, Any] | None = None,
    *,
    framework_categories: list[str] | None = None,
) -> dict[str, Any]:
    """Validate and canonicalise a scoring profile definition.

    Rules that exist to stop a profile from being a lie:

    1. every declared category has a weight for every severity (no implicit zero — a category with no
       weight silently disappears from the score, which is worse than a refusal);
    2. ``neutral`` must weigh exactly ``0``: it is informational, and an informational finding that can
       fail a document is a contradiction;
    3. defect severities must be positive and must not invert: ``critical >= major >= minor >= 1``;
    4. the threshold is explicit, expressed in milli-points, and non-negative.
    """
    source = dict(raw or {})
    normalisation = str(source.get("normalisation") or NORM_PER_1000_WORDS).strip().lower()
    if normalisation not in NORMALISATIONS:
        raise ScoringProfileError(
            f"normalisation must be one of {', '.join(NORMALISATIONS)}; got '{normalisation}'."
        )

    supplied_weights = source.get("weights")
    if supplied_weights is not None and not isinstance(supplied_weights, dict):
        raise ScoringProfileError("weights must be an object of {category: {severity: weight}}.")

    categories = list(framework_categories) if framework_categories else sorted(BASE_CATEGORY_KEYS)
    weights: dict[str, dict[str, int]] = {}
    for category in categories:
        entry = (supplied_weights or {}).get(category) or {}
        if not isinstance(entry, dict):
            raise ScoringProfileError(f"Weights for category '{category}' must be an object.")
        row: dict[str, int] = {}
        for severity in SEVERITIES:
            raw_value = entry.get(severity, DEFAULT_SEVERITY_WEIGHTS[severity])
            row[severity] = _clean_weight(raw_value, field=f"weight {category}.{severity}")
        if row[SEVERITY_NEUTRAL] != 0:
            raise ScoringProfileError(
                f"Category '{category}': neutral-informational findings must weigh 0; they are recorded, "
                "not scored."
            )
        if row[SEVERITY_CRITICAL] < row[SEVERITY_MAJOR] or row[SEVERITY_MAJOR] < row[SEVERITY_MINOR]:
            raise ScoringProfileError(
                f"Category '{category}': weights must not invert — critical >= major >= minor. "
                f"Got critical={row[SEVERITY_CRITICAL]}, major={row[SEVERITY_MAJOR]}, "
                f"minor={row[SEVERITY_MINOR]}."
            )
        if row[SEVERITY_MINOR] < 1:
            raise ScoringProfileError(
                f"Category '{category}': a defect severity must weigh at least 1, otherwise a finding is "
                "recorded but never scored."
            )
        weights[category] = row

    unknown = sorted(set((supplied_weights or {}).keys()) - set(categories))
    if unknown:
        raise ScoringProfileError(
            "weights mention categories that the framework does not declare: " + ", ".join(unknown)
        )

    fail_above_milli = _as_int(source.get("fail_above_milli", 10_000), field="fail_above_milli")
    if fail_above_milli < 0 or fail_above_milli > MAX_SCORE_MILLI:
        raise ScoringProfileError(
            f"fail_above_milli must be between 0 and {MAX_SCORE_MILLI} (score × 1000)."
        )
    critical_limit = _as_int(source.get("critical_limit", 0), field="critical_limit")
    major_limit = _as_int(source.get("major_limit", 0), field="major_limit")
    for name, limit in (("critical_limit", critical_limit), ("major_limit", major_limit)):
        if limit < 0 or limit > 100_000:
            raise ScoringProfileError(f"{name} must be between 0 and 100000.")

    version_note = str(source.get("version_note") or "").strip()
    if len(version_note) > 2000:
        raise ScoringProfileError("version_note exceeds 2000 characters.")
    name = str(source.get("name") or "").strip()
    if len(name) > 160:
        raise ScoringProfileError("name exceeds 160 characters.")

    return {
        "schema": "mqm-scoring-v1",
        "name": name,
        "normalisation": normalisation,
        "weights": weights,
        "fail_above_milli": fail_above_milli,
        "critical_limit": critical_limit,
        "major_limit": major_limit,
        "version_note": version_note,
    }


def default_scoring_definition(
    *,
    framework_categories: list[str] | None = None,
    name: str = "Default MQM scoring (per 1,000 source words, threshold 10.0)",
    fail_above_milli: int = 10_000,
    critical_limit: int = 0,
) -> dict[str, Any]:
    return normalize_scoring_definition(
        {
            "name": name,
            "normalisation": NORM_PER_1000_WORDS,
            "fail_above_milli": fail_above_milli,
            "critical_limit": critical_limit,
            "weights": {},
            "version_note": (
                "Starter weights (critical 25 / major 5 / minor 1 / neutral 0). These are a starting "
                "point, not an industry standard: ratify your own weights before scoring contractual work."
            ),
        },
        framework_categories=framework_categories,
    )


def validate_score_against_framework(
    definition: dict[str, Any], framework_definition: dict[str, Any]
) -> None:
    """Refuse a profile whose categories and framework categories disagree."""
    framework_keys = {c["key"] for c in framework_definition.get("categories") or ()}
    profile_keys = set((definition.get("weights") or {}).keys())
    missing = sorted(framework_keys - profile_keys)
    extra = sorted(profile_keys - framework_keys)
    if missing:
        raise ScoringProfileError(
            "The scoring profile has no weights for framework categories: " + ", ".join(missing)
        )
    if extra:
        raise ScoringProfileError(
            "The scoring profile weights categories the framework does not declare: " + ", ".join(extra)
        )


def empty_counts(framework_definition: dict[str, Any] | None = None) -> dict[str, dict[str, int]]:
    categories = [c["key"] for c in (framework_definition or {}).get("categories") or ()]
    if not categories:
        categories = sorted(BASE_CATEGORY_KEYS)
    return {category: {severity: 0 for severity in SEVERITIES} for category in categories}


def tally_counts(
    findings: list[dict[str, Any]],
    *,
    framework_definition: dict[str, Any] | None = None,
) -> dict[str, dict[str, int]]:
    """Count findings by category × severity. Unknown keys are refused, never absorbed."""
    counts = empty_counts(framework_definition)
    for finding in findings:
        category = str(finding.get("category") or "")
        severity = str(finding.get("severity") or "")
        if category not in counts:
            raise FrameworkDefinitionError(f"Finding category '{category}' is not in the framework.")
        if severity not in SEVERITIES:
            raise FrameworkDefinitionError(f"Finding severity '{severity}' is not an MQM severity.")
        counts[category][severity] += 1
    return counts


def _normalise_milli(points: int, normalisation: str, units: int) -> int:
    scale = _NORM_SCALE[normalisation]
    if scale == 1 and normalisation == NORM_RAW:
        return points * 1000
    if units <= 0:
        raise ScoringProfileError(
            "Normalisation needs at least one unit (segment or word) to divide by; "
            f"'{normalisation}' cannot score an empty evaluation."
        )
    numerator = points * scale * 1000
    # Round half up on positive integers, identically on both dialects.
    return (numerator + units // 2) // units


def compute_score(
    *,
    counts: dict[str, dict[str, int]],
    weights: dict[str, dict[str, int]],
    normalisation: str,
    segments_evaluated: int,
    words_evaluated: int,
    fail_above_milli: int,
    critical_limit: int,
    major_limit: int,
) -> ScoreResult:
    """Compute the weighted, normalised score and the pass/fail outcome, with a full breakdown."""
    if normalisation not in NORMALISATIONS:
        raise ScoringProfileError(f"Unknown normalisation '{normalisation}'.")
    if segments_evaluated < 0 or words_evaluated < 0:
        raise ScoringProfileError("Evaluation unit counts cannot be negative.")
    units = words_evaluated if normalisation == NORM_PER_1000_WORDS else segments_evaluated

    severity_totals = {severity: 0 for severity in SEVERITIES}
    category_breakdown: list[dict[str, Any]] = []
    total_points = 0
    for category in sorted(counts):
        row = counts[category]
        category_weights = weights.get(category)
        if category_weights is None:
            raise ScoringProfileError(
                f"The scoring profile has no weights for category '{category}'. Publish a new profile "
                "version that covers it rather than scoring it as zero."
            )
        category_points = 0
        contributions: dict[str, dict[str, int]] = {}
        for severity in SEVERITIES:
            count = int(row.get(severity, 0))
            if count < 0:
                raise ScoringProfileError(f"Count for {category}.{severity} cannot be negative.")
            weight = int(category_weights.get(severity, 0))
            contribution = count * weight
            category_points += contribution
            severity_totals[severity] += count
            contributions[severity] = {"count": count, "weight": weight, "points": contribution}
        if category_points or any(c["count"] for c in contributions.values()):
            category_breakdown.append(
                {
                    "category": category,
                    "points": category_points,
                    "by_severity": contributions,
                }
            )
        total_points += category_points

    normalised_milli = _normalise_milli(total_points, normalisation, units)

    reasons: list[str] = []
    outcome = OUTCOME_PASS
    if normalised_milli > fail_above_milli:
        outcome = OUTCOME_FAIL
        reasons.append(
            f"normalised score {normalised_milli / 1000.0:.3f} exceeds the threshold "
            f"{fail_above_milli / 1000.0:.3f}"
        )
    if severity_totals[SEVERITY_CRITICAL] > critical_limit:
        outcome = OUTCOME_FAIL
        reasons.append(
            f"{severity_totals[SEVERITY_CRITICAL]} critical finding(s) exceed the limit of {critical_limit}"
        )
    if severity_totals[SEVERITY_MAJOR] > major_limit:
        outcome = OUTCOME_FAIL
        reasons.append(
            f"{severity_totals[SEVERITY_MAJOR]} major finding(s) exceed the limit of {major_limit}"
        )

    calculation = {
        "formula": (
            "points = Σ count[category][severity] × weight[category][severity]; "
            "normalised = points × scale / units (units = words for per_1000_words, else segments); "
            "fail when normalised > threshold OR critical > critical_limit OR major > major_limit"
        ),
        "normalisation": normalisation,
        "scale": _NORM_SCALE[normalisation],
        "units": units,
        "segments_evaluated": segments_evaluated,
        "words_evaluated": words_evaluated,
        "weighted_points": total_points,
        "normalised_milli": normalised_milli,
        "threshold_milli": fail_above_milli,
        "critical_limit": critical_limit,
        "major_limit": major_limit,
        "severity_totals": dict(severity_totals),
        "by_category": category_breakdown,
        "failure_reasons": reasons,
        "digest": "",
    }
    calculation["digest"] = canonical_json_digest(calculation)

    return ScoreResult(
        weighted_points=total_points,
        normalised_milli=normalised_milli,
        threshold_milli=fail_above_milli,
        outcome=outcome,
        calculation=calculation,
        counts={category: dict(row) for category, row in counts.items()},
        severity_totals=severity_totals,
    )


def canonical_json_digest(payload: Any) -> str:
    """Digest of a calculation snapshot, so a stored score can be proven unedited."""
    import hashlib

    return hashlib.sha256(
        canonical_json(payload).encode("utf-8")
    ).hexdigest()


def meets_threshold(outcome: str) -> bool:
    return outcome == OUTCOME_PASS


def dominant_categories(
    counts: dict[str, dict[str, int]], *, limit: int = 5
) -> list[dict[str, Any]]:
    """Rank categories by defect count, ignoring neutral-informational observations."""
    rows: list[dict[str, Any]] = []
    for category, by_severity in counts.items():
        defects = sum(int(by_severity.get(severity, 0)) for severity in DEFECT_SEVERITIES)
        if defects <= 0:
            continue
        rows.append(
            {
                "category": category,
                "defects": defects,
                "critical": int(by_severity.get(SEVERITY_CRITICAL, 0)),
                "major": int(by_severity.get(SEVERITY_MAJOR, 0)),
                "minor": int(by_severity.get(SEVERITY_MINOR, 0)),
            }
        )
    rows.sort(key=lambda r: (-r["defects"], -r["critical"], r["category"]))
    return rows[: max(1, limit)]
