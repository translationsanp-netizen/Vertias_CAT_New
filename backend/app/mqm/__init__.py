"""Phase 21 — enterprise linguistic quality management (MQM evaluation, scoring, calibration).

Two deliberate separations define this package:

1. **From the deterministic QA engine.** :mod:`app.qa.engine` reports rule violations the software can
   check (tags, placeholders, digits, terminology, punctuation). Its severities are *machine
   actionability* (``error``/``warning``/``info``) and one of them blocks export. This package reports
   *human linguistic judgement* against a versioned MQM taxonomy with its own severities
   (``critical``/``major``/``minor``/``neutral``). They are joined only in the editor, where they are
   rendered as visually distinct signals.

2. **From mutable configuration.** A score is only meaningful relative to the weights, unit and threshold
   that produced it, so frameworks and scoring profiles are immutable once published and every evaluation
   snapshots the exact versions, digests and resolved weights it was scored under.

Modules: :mod:`framework` (taxonomy), :mod:`scoring` (arithmetic), :mod:`agreement` (calibration).
This ``__init__`` re-exports only; it has no side effects and performs no I/O.
"""

from __future__ import annotations

from app.mqm.agreement import (
    AgreementResult,
    Rating,
    agreement_between,
    calibrate_against_reference,
    cohen_kappa_milli,
    detect_disagreement,
)
from app.mqm.framework import (
    BASE_CATEGORIES,
    BASE_CATEGORY_KEYS,
    DEFECT_SEVERITIES,
    SEVERITIES,
    SEVERITY_CRITICAL,
    SEVERITY_MAJOR,
    SEVERITY_MINOR,
    SEVERITY_NEUTRAL,
    SEVERITY_RANK,
    CategoryDefinition,
    FrameworkDefinitionError,
    canonical_json,
    default_framework_definition,
    definition_digest,
    normalize_framework_definition,
    validate_finding_taxonomy,
)
from app.mqm.scoring import (
    EVALUATION_UNIT_DOCUMENT,
    EVALUATION_UNIT_SEGMENT,
    EVALUATION_UNITS,
    NORMALISATIONS,
    OUTCOME_FAIL,
    OUTCOME_PASS,
    OUTCOME_PENDING,
    ScoringProfileError,
    ScoreResult,
    compute_score,
    default_scoring_definition,
    dominant_categories,
    normalize_scoring_definition,
    tally_counts,
    validate_score_against_framework,
)

__all__ = [
    "AgreementResult",
    "BASE_CATEGORIES",
    "BASE_CATEGORY_KEYS",
    "CategoryDefinition",
    "DEFECT_SEVERITIES",
    "EVALUATION_UNITS",
    "EVALUATION_UNIT_DOCUMENT",
    "EVALUATION_UNIT_SEGMENT",
    "FrameworkDefinitionError",
    "NORMALISATIONS",
    "OUTCOME_FAIL",
    "OUTCOME_PASS",
    "OUTCOME_PENDING",
    "Rating",
    "SEVERITIES",
    "SEVERITY_CRITICAL",
    "SEVERITY_MAJOR",
    "SEVERITY_MINOR",
    "SEVERITY_NEUTRAL",
    "SEVERITY_RANK",
    "ScoreResult",
    "ScoringProfileError",
    "agreement_between",
    "calibrate_against_reference",
    "canonical_json",
    "cohen_kappa_milli",
    "compute_score",
    "default_framework_definition",
    "default_scoring_definition",
    "definition_digest",
    "detect_disagreement",
    "dominant_categories",
    "normalize_framework_definition",
    "normalize_scoring_definition",
    "tally_counts",
    "validate_finding_taxonomy",
    "validate_score_against_framework",
]
