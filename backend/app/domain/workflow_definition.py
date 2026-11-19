"""Phase 17 — structured, validated workflow definitions.

A workflow template version is a **data structure**, never executable code: a list of stage
definitions with explicit types, ordering, responsible roles, predecessor edges, completion criteria,
skip rules and SLA targets. This module owns the schema, the validation rules and the deterministic
maths, so the API, the service layer and the tests all agree on what a legal definition is.

Design rules that matter for governance:

* **Published definitions are immutable.** A version stores a canonical ``definition_json`` snapshot
  plus its SHA-256. Editing produces a new draft version, never an in-place change, so a historical
  execution can always be re-read exactly as it was published.
* **Validation is total and explicit.** ``validate_definition`` returns *every* problem it finds
  (not just the first), because an operator fixing a six-stage template should see the whole list.
* **No floats.** Durations and percentages are integers, so the canonical form is byte-stable across
  Python versions and JSON writers.
* **Completion criteria are evidence predicates, not authority.** A criterion decides whether a
  stage *may* be completed; it never mints an approval, closes a QA finding or releases a delivery.
  Those remain the job of the existing review, QA and delivery gates.

This module imports only the standard library.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

# ── Stage types ───────────────────────────────────────────────────────────────

STAGE_TYPE_PREPARATION = "preparation"
STAGE_TYPE_TRANSLATION = "translation"
STAGE_TYPE_REVIEW = "review"
STAGE_TYPE_QA = "qa"
STAGE_TYPE_APPROVAL = "approval"
STAGE_TYPE_HANDOVER = "handover"
STAGE_TYPE_CUSTOM = "custom"

STAGE_TYPES: frozenset[str] = frozenset(
    {
        STAGE_TYPE_PREPARATION,
        STAGE_TYPE_TRANSLATION,
        STAGE_TYPE_REVIEW,
        STAGE_TYPE_QA,
        STAGE_TYPE_APPROVAL,
        STAGE_TYPE_HANDOVER,
        STAGE_TYPE_CUSTOM,
    }
)

#: Stage types whose completion depends on linguistic independence (separation of duties).
REVIEW_LIKE_STAGE_TYPES: frozenset[str] = frozenset(
    {STAGE_TYPE_REVIEW, STAGE_TYPE_APPROVAL}
)

#: Stage types that produce/consume translated content (the "author" side of separation of duties).
AUTHORING_STAGE_TYPES: frozenset[str] = frozenset({STAGE_TYPE_TRANSLATION})

#: Stage types that are themselves an authoritative control: independent review, QA resolution and
#: final approval. Skipping one of these is exactly the bypass the platform must refuse, so a
#: definition may not declare them skippable and the engine refuses at execution time as well.
PROTECTED_STAGE_TYPES: frozenset[str] = frozenset(
    {STAGE_TYPE_REVIEW, STAGE_TYPE_QA, STAGE_TYPE_APPROVAL}
)
#: Stage types that may declare ``allow_skip``. Preparation/custom/handover stages are ordinary
#: process steps; the delivery gate they might carry is still enforced by the evidence rule below.
SKIPPABLE_STAGE_TYPES: frozenset[str] = frozenset(STAGE_TYPES - PROTECTED_STAGE_TYPES)

# ── Completion criteria ───────────────────────────────────────────────────────

CRITERION_MANUAL = "manual"
CRITERION_ALL_SEGMENTS_TRANSLATED = "all_segments_translated"
CRITERION_ALL_SEGMENTS_REVIEWED = "all_segments_reviewed"
CRITERION_NO_BLOCKING_QA = "no_blocking_qa"
CRITERION_DOCUMENTS_APPROVED = "documents_approved"
CRITERION_DELIVERY_RELEASED = "delivery_released"

COMPLETION_CRITERIA: frozenset[str] = frozenset(
    {
        CRITERION_MANUAL,
        CRITERION_ALL_SEGMENTS_TRANSLATED,
        CRITERION_ALL_SEGMENTS_REVIEWED,
        CRITERION_NO_BLOCKING_QA,
        CRITERION_DOCUMENTS_APPROVED,
        CRITERION_DELIVERY_RELEASED,
    }
)

#: Criteria whose satisfaction lives outside the workflow (in the translation, review, QA, approval
#: or delivery subsystems). A stage carrying one of these may only be skipped once that evidence
#: already exists — a skip can never manufacture a gate result.
EVIDENCE_COMPLETION_CRITERIA: frozenset[str] = frozenset(
    COMPLETION_CRITERIA - {CRITERION_MANUAL}
)

#: Human-readable description shown in the UI so the criterion is never a mystery.
CRITERION_LABELS: dict[str, str] = {
    CRITERION_MANUAL: "Operator confirms completion",
    CRITERION_ALL_SEGMENTS_TRANSLATED: "Every segment has a confirmed or reviewed target",
    CRITERION_ALL_SEGMENTS_REVIEWED: "Every segment is reviewed or locked",
    CRITERION_NO_BLOCKING_QA: "No segment carries a blocking QA finding",
    CRITERION_DOCUMENTS_APPROVED: "Every document has an approved revision",
    CRITERION_DELIVERY_RELEASED: "At least one delivery package has been released",
}

# ── Instance / execution states ───────────────────────────────────────────────

INSTANCE_ACTIVE = "active"
INSTANCE_PAUSED = "paused"
INSTANCE_BLOCKED = "blocked"
INSTANCE_COMPLETED = "completed"
INSTANCE_CANCELLED = "cancelled"

INSTANCE_STATUSES: frozenset[str] = frozenset(
    {INSTANCE_ACTIVE, INSTANCE_PAUSED, INSTANCE_BLOCKED, INSTANCE_COMPLETED, INSTANCE_CANCELLED}
)
LIVE_INSTANCE_STATUSES: frozenset[str] = frozenset(
    {INSTANCE_ACTIVE, INSTANCE_PAUSED, INSTANCE_BLOCKED}
)

EXECUTION_PENDING = "pending"
EXECUTION_ACTIVE = "active"
EXECUTION_COMPLETED = "completed"
EXECUTION_SKIPPED = "skipped"
EXECUTION_RETURNED = "returned"

EXECUTION_STATUSES: frozenset[str] = frozenset(
    {EXECUTION_PENDING, EXECUTION_ACTIVE, EXECUTION_COMPLETED, EXECUTION_SKIPPED, EXECUTION_RETURNED}
)

# ── Transitions ───────────────────────────────────────────────────────────────

TRANSITION_ADVANCE = "advance"
TRANSITION_RETURN = "return"
TRANSITION_SKIP = "skip"
TRANSITION_PAUSE = "pause"
TRANSITION_RESUME = "resume"
TRANSITION_BLOCK = "block"
TRANSITION_CANCEL = "cancel"
TRANSITION_ASSIGN = "assign"
TRANSITION_REASSIGN = "reassign"
TRANSITION_UNASSIGN = "unassign"
TRANSITION_SOD_OVERRIDE = "sod_override"
TRANSITION_SLA_OVERRIDE = "sla_override"

TRANSITION_KINDS: frozenset[str] = frozenset(
    {
        TRANSITION_ADVANCE,
        TRANSITION_RETURN,
        TRANSITION_SKIP,
        TRANSITION_PAUSE,
        TRANSITION_RESUME,
        TRANSITION_BLOCK,
        TRANSITION_CANCEL,
        TRANSITION_ASSIGN,
        TRANSITION_REASSIGN,
        TRANSITION_UNASSIGN,
        TRANSITION_SOD_OVERRIDE,
        TRANSITION_SLA_OVERRIDE,
    }
)

# ── SLA states ────────────────────────────────────────────────────────────────

SLA_ON_TRACK = "on_track"
SLA_WARNING = "warning"
SLA_OVERDUE = "overdue"
SLA_MET = "met"
SLA_MISSED = "missed"
SLA_NOT_APPLICABLE = "not_applicable"

SLA_STATES: frozenset[str] = frozenset(
    {SLA_ON_TRACK, SLA_WARNING, SLA_OVERDUE, SLA_MET, SLA_MISSED, SLA_NOT_APPLICABLE}
)

# ── Roles ─────────────────────────────────────────────────────────────────────

#: Roles that may be made responsible for a stage. `client` is deliberately absent: clients never
#: participate in internal production workflow.
WORKFLOW_ROLE_NAMES: frozenset[str] = frozenset(
    {"platform_admin", "admin", "pm", "translator", "reviewer"}
)
#: Roles allowed to authorize a skip/override by default when a definition does not narrow it.
DEFAULT_OVERRIDE_ROLES: tuple[str, ...] = ("admin", "pm")
#: Separation-of-duties override is narrower than ordinary overrides: it re-enables a *prohibited*
#: assignment, so it stays with organisation administrators.
SOD_OVERRIDE_ROLES: frozenset[str] = frozenset({"admin"})

STAGE_KEY_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,63}$")

MAX_STAGES = 50
MAX_INSTRUCTIONS = 2000
MAX_DISPLAY_NAME = 120

# ── Errors ────────────────────────────────────────────────────────────────────


class WorkflowDefinitionError(ValueError):
    """A workflow definition is not publishable. Carries every problem found, not just the first."""

    def __init__(self, problems: Iterable[str]) -> None:
        self.problems: list[str] = list(problems)
        super().__init__("; ".join(self.problems))

    def to_dict(self) -> dict[str, Any]:
        return {"problems": list(self.problems), "problem_count": len(self.problems)}


# ── Stage definition ──────────────────────────────────────────────────────────


@dataclass(frozen=True)
class StageDefinition:
    """One immutable stage of a workflow definition."""

    stage_key: str
    display_name: str
    stage_type: str
    sequence: int
    responsible_roles: tuple[str, ...] = ()
    predecessor_keys: tuple[str, ...] = ()
    completion_criteria: str = CRITERION_MANUAL
    is_mandatory: bool = True
    allow_skip: bool = False
    skip_authorized_roles: tuple[str, ...] = ()
    sla_target_minutes: int | None = None
    sla_warning_pct: int = 75
    rework_target_key: str | None = None
    instructions: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Canonical, JSON-safe projection (int/bool/str/list only, stable key order)."""
        return {
            "allow_skip": bool(self.allow_skip),
            "completion_criteria": self.completion_criteria,
            "display_name": self.display_name,
            "instructions": self.instructions,
            "is_mandatory": bool(self.is_mandatory),
            "predecessor_keys": list(self.predecessor_keys),
            "responsible_roles": list(self.responsible_roles),
            "rework_target_key": self.rework_target_key,
            "sequence": int(self.sequence),
            "skip_authorized_roles": list(self.skip_authorized_roles),
            "sla_target_minutes": self.sla_target_minutes,
            "sla_warning_pct": int(self.sla_warning_pct),
            "stage_key": self.stage_key,
            "stage_type": self.stage_type,
        }

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> StageDefinition:
        def _str_tuple(value: Any) -> tuple[str, ...]:
            if not isinstance(value, (list, tuple)):
                return ()
            return tuple(str(item) for item in value)

        target = raw.get("sla_target_minutes")
        return cls(
            stage_key=str(raw.get("stage_key") or ""),
            display_name=str(raw.get("display_name") or ""),
            stage_type=str(raw.get("stage_type") or ""),
            sequence=int(raw.get("sequence") or 0),
            responsible_roles=_str_tuple(raw.get("responsible_roles")),
            predecessor_keys=_str_tuple(raw.get("predecessor_keys")),
            completion_criteria=str(raw.get("completion_criteria") or CRITERION_MANUAL),
            is_mandatory=bool(raw.get("is_mandatory", True)),
            allow_skip=bool(raw.get("allow_skip", False)),
            skip_authorized_roles=_str_tuple(raw.get("skip_authorized_roles")),
            sla_target_minutes=int(target) if isinstance(target, int) else None,
            sla_warning_pct=int(raw.get("sla_warning_pct") or 75),
            rework_target_key=(
                str(raw["rework_target_key"]) if raw.get("rework_target_key") else None
            ),
            instructions=str(raw.get("instructions") or ""),
        )


# ── Validation ────────────────────────────────────────────────────────────────


def validate_definition(stages: Sequence[StageDefinition]) -> None:
    """Raise :class:`WorkflowDefinitionError` listing every problem with ``stages``.

    The rules are intentionally strict; a workflow that cannot be reasoned about cannot be audited.
    """
    problems: list[str] = []
    if not stages:
        raise WorkflowDefinitionError(["A workflow definition must contain at least one stage."])
    if len(stages) > MAX_STAGES:
        problems.append(f"A workflow definition may contain at most {MAX_STAGES} stages.")

    keys: list[str] = []
    sequences: list[int] = []
    for index, stage in enumerate(stages):
        label = stage.stage_key or f"stage #{index + 1}"
        if not STAGE_KEY_PATTERN.fullmatch(stage.stage_key or ""):
            problems.append(
                f"Stage {label!r}: stage_key must match {STAGE_KEY_PATTERN.pattern} "
                "(lowercase letters, digits and underscores, starting with a letter)."
            )
        if not stage.display_name.strip():
            problems.append(f"Stage {label!r}: display_name is required.")
        elif len(stage.display_name) > MAX_DISPLAY_NAME:
            problems.append(
                f"Stage {label!r}: display_name must be at most {MAX_DISPLAY_NAME} characters."
            )
        if stage.stage_type not in STAGE_TYPES:
            problems.append(
                f"Stage {label!r}: unknown stage_type {stage.stage_type!r}; "
                f"expected one of {', '.join(sorted(STAGE_TYPES))}."
            )
        if stage.completion_criteria not in COMPLETION_CRITERIA:
            problems.append(
                f"Stage {label!r}: unknown completion_criteria {stage.completion_criteria!r}; "
                f"expected one of {', '.join(sorted(COMPLETION_CRITERIA))}."
            )
        if not stage.responsible_roles:
            problems.append(f"Stage {label!r}: at least one responsible role is required.")
        for role in stage.responsible_roles:
            if role not in WORKFLOW_ROLE_NAMES:
                problems.append(
                    f"Stage {label!r}: role {role!r} cannot be responsible for a production "
                    f"stage; expected one of {', '.join(sorted(WORKFLOW_ROLE_NAMES))}."
                )
        if not isinstance(stage.sequence, int) or stage.sequence < 1:
            problems.append(f"Stage {label!r}: sequence must be a positive integer.")
        if stage.sla_target_minutes is not None and not (
            1 <= stage.sla_target_minutes <= 525_600
        ):
            problems.append(
                f"Stage {label!r}: sla_target_minutes must be between 1 and 525600 "
                "(one year) when set."
            )
        if not (1 <= stage.sla_warning_pct <= 99):
            problems.append(f"Stage {label!r}: sla_warning_pct must be between 1 and 99.")
        if len(stage.instructions) > MAX_INSTRUCTIONS:
            problems.append(
                f"Stage {label!r}: instructions must be at most {MAX_INSTRUCTIONS} characters."
            )
        if stage.allow_skip:
            if stage.stage_type in PROTECTED_STAGE_TYPES:
                problems.append(
                    f"Stage {label!r}: a {stage.stage_type} stage is an authoritative control and "
                    "cannot be skippable; record the decision through the normal review, QA or "
                    "approval workflow instead."
                )
            if not stage.skip_authorized_roles:
                problems.append(
                    f"Stage {label!r}: allow_skip requires at least one role in "
                    "skip_authorized_roles."
                )
            for role in stage.skip_authorized_roles:
                if role not in WORKFLOW_ROLE_NAMES:
                    problems.append(
                        f"Stage {label!r}: skip_authorized_roles contains unknown role {role!r}."
                    )
        keys.append(stage.stage_key)
        sequences.append(stage.sequence)

    duplicates = sorted({key for key in keys if keys.count(key) > 1})
    if duplicates:
        problems.append(f"Duplicate stage keys: {', '.join(duplicates)}.")
    duplicate_sequences = sorted({seq for seq in sequences if sequences.count(seq) > 1})
    if duplicate_sequences:
        problems.append(
            "Duplicate stage sequence numbers: "
            + ", ".join(str(seq) for seq in duplicate_sequences)
            + "."
        )
    if sequences and sorted(sequences) != list(range(1, len(sequences) + 1)):
        problems.append(
            "Stage sequence numbers must be contiguous starting at 1 "
            f"(got {sorted(sequences)} for {len(sequences)} stage(s))."
        )

    by_key = {stage.stage_key: stage for stage in stages}
    ordered_by_sequence = sorted(stages, key=lambda item: item.sequence)
    if ordered_by_sequence and ordered_by_sequence[0].allow_skip:
        problems.append("The first stage cannot be skippable: nothing would have run.")

    for stage in stages:
        label = stage.stage_key or f"sequence {stage.sequence}"
        seen: set[str] = set()
        for predecessor in stage.predecessor_keys:
            if predecessor == stage.stage_key:
                problems.append(f"Stage {label!r}: a stage cannot list itself as a predecessor.")
                continue
            if predecessor in seen:
                problems.append(f"Stage {label!r}: predecessor {predecessor!r} is listed twice.")
            seen.add(predecessor)
            other = by_key.get(predecessor)
            if other is None:
                problems.append(
                    f"Stage {label!r}: predecessor {predecessor!r} does not exist in this "
                    "definition."
                )
                continue
            if other.sequence >= stage.sequence:
                problems.append(
                    f"Stage {label!r}: predecessor {predecessor!r} must come earlier in the "
                    "sequence; cycles and forward references are not allowed."
                )
        if stage.rework_target_key is not None:
            target = by_key.get(stage.rework_target_key)
            if target is None:
                problems.append(
                    f"Stage {label!r}: rework_target_key {stage.rework_target_key!r} does not "
                    "exist in this definition."
                )
            elif target.sequence >= stage.sequence:
                problems.append(
                    f"Stage {label!r}: rework_target_key {stage.rework_target_key!r} must be an "
                    "earlier stage."
                )

    if problems:
        raise WorkflowDefinitionError(problems)


# ── Canonical form ────────────────────────────────────────────────────────────


def canonical_definition_payload(stages: Sequence[StageDefinition]) -> list[dict[str, Any]]:
    """Stages in sequence order, canonicalised (this is what gets hashed and stored)."""
    ordered = sorted(stages, key=lambda item: item.sequence)
    return [stage.to_dict() for stage in ordered]


def canonical_json_bytes(payload: Any) -> bytes:
    """Deterministic UTF-8 JSON: sorted keys, compact separators, ``ensure_ascii=False``."""
    return json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode("utf-8")


def definition_sha256(stages: Sequence[StageDefinition]) -> str:
    return hashlib.sha256(canonical_json_bytes(canonical_definition_payload(stages))).hexdigest()


def stages_from_payload(payload: Any) -> list[StageDefinition]:
    """Parse a stored/serialized definition back into :class:`StageDefinition` objects."""
    if not isinstance(payload, list):
        raise WorkflowDefinitionError(["A workflow definition snapshot must be a JSON array."])
    stages = [StageDefinition.from_dict(item) for item in payload if isinstance(item, Mapping)]
    if len(stages) != len(payload):
        raise WorkflowDefinitionError(
            ["Every workflow definition entry must be a JSON object describing a stage."]
        )
    return stages


# ── Deterministic completion / SLA maths (pure) ───────────────────────────────


@dataclass(frozen=True)
class CompletionEvidence:
    """Counts gathered by the service; the criterion decides what they mean."""

    total_segments: int = 0
    translated_segments: int = 0
    reviewed_segments: int = 0
    blocking_qa_segments: int = 0
    total_documents: int = 0
    approved_documents: int = 0
    released_delivery_packages: int = 0

    def to_dict(self) -> dict[str, int]:
        return {
            "total_segments": self.total_segments,
            "translated_segments": self.translated_segments,
            "reviewed_segments": self.reviewed_segments,
            "blocking_qa_segments": self.blocking_qa_segments,
            "total_documents": self.total_documents,
            "approved_documents": self.approved_documents,
            "released_delivery_packages": self.released_delivery_packages,
        }


def evaluate_completion_criterion(
    criterion: str, evidence: CompletionEvidence
) -> tuple[bool, list[str]]:
    """Return ``(satisfied, reasons)`` for one criterion. ``reasons`` explains a refusal."""
    if criterion == CRITERION_MANUAL:
        return True, []
    if criterion == CRITERION_ALL_SEGMENTS_TRANSLATED:
        pending = evidence.total_segments - evidence.translated_segments
        if evidence.total_segments == 0:
            return False, ["The project has no translated segments yet."]
        if pending > 0:
            return False, [
                (
                    f"{pending} of {evidence.total_segments} segment(s) still have no confirmed "
                    "or reviewed target."
                )
            ]
        return True, []
    if criterion == CRITERION_ALL_SEGMENTS_REVIEWED:
        pending = evidence.total_segments - evidence.reviewed_segments
        if evidence.total_segments == 0:
            return False, ["The project has no segments yet."]
        if pending > 0:
            return False, [
                f"{pending} of {evidence.total_segments} segment(s) are not reviewed yet."
            ]
        return True, []
    if criterion == CRITERION_NO_BLOCKING_QA:
        if evidence.blocking_qa_segments > 0:
            return False, [
                (
                    f"{evidence.blocking_qa_segments} segment(s) carry a blocking QA finding; "
                    "resolve or override them through the QA workflow."
                )
            ]
        return True, []
    if criterion == CRITERION_DOCUMENTS_APPROVED:
        if evidence.total_documents == 0:
            return False, ["The project has no documents yet."]
        pending = evidence.total_documents - evidence.approved_documents
        if pending > 0:
            return False, [
                (
                    f"{pending} of {evidence.total_documents} document(s) have no approved revision; "
                    "approval must go through the review decision endpoint."
                )
            ]
        return True, []
    if criterion == CRITERION_DELIVERY_RELEASED:
        if evidence.released_delivery_packages == 0:
            return False, [
                (
                    "No delivery package has been released yet; release one through the delivery "
                    "workflow."
                )
            ]
        return True, []
    return False, [f"Unknown completion criterion {criterion!r}."]


def sla_deadline(
    entered_at: datetime, target_minutes: int, paused_seconds: int = 0
) -> datetime:
    from datetime import timedelta

    return entered_at + timedelta(minutes=target_minutes) + timedelta(seconds=paused_seconds)


def compute_sla_state(
    *,
    entered_at: datetime | None,
    completed_at: datetime | None,
    target_minutes: int | None,
    warning_pct: int,
    paused_seconds: int,
    now: datetime,
) -> str:
    """Deterministic SLA state for one stage execution.

    ``paused_seconds`` is subtracted from elapsed time, which is how a paused workflow stops its
    SLA clock. Calculation happens on read — there is no background scheduler, so nothing here
    claims automated escalation.
    """
    if target_minutes is None or entered_at is None:
        return SLA_NOT_APPLICABLE
    effective_end = completed_at or now
    elapsed_seconds = max(0.0, (effective_end - entered_at).total_seconds() - paused_seconds)
    budget_seconds = float(target_minutes) * 60.0
    if completed_at is not None:
        return SLA_MET if elapsed_seconds <= budget_seconds else SLA_MISSED
    if elapsed_seconds >= budget_seconds:
        return SLA_OVERDUE
    if budget_seconds > 0 and (elapsed_seconds / budget_seconds) * 100.0 >= warning_pct:
        return SLA_WARNING
    return SLA_ON_TRACK


def sla_elapsed_seconds(
    *,
    entered_at: datetime | None,
    completed_at: datetime | None,
    paused_seconds: int,
    now: datetime,
) -> int:
    if entered_at is None:
        return 0
    effective_end = completed_at or now
    return int(max(0.0, (effective_end - entered_at).total_seconds() - paused_seconds))


# ── Starter definition ────────────────────────────────────────────────────────

STARTER_TEMPLATE_KEY = "standard-linguistic-production"
STARTER_TEMPLATE_NAME = "Standard linguistic production"


def starter_stages() -> list[StageDefinition]:
    """The six-stage reference definition offered when creating a template.

    These are *examples*, not hard-coded mandatory stages: every field is editable and a template may
    contain any number of stages of any supported type. The starter exists so a PM does not have to
    author a correct definition from a blank page, and so the API has a well-tested reference shape.
    """
    return [
        StageDefinition(
            stage_key="project_preparation",
            display_name="Project preparation",
            stage_type=STAGE_TYPE_PREPARATION,
            sequence=1,
            responsible_roles=("pm", "admin"),
            predecessor_keys=(),
            completion_criteria=CRITERION_MANUAL,
            is_mandatory=True,
            sla_target_minutes=480,
            sla_warning_pct=75,
            instructions="Confirm locales, resources, terminology and delivery scope.",
        ),
        StageDefinition(
            stage_key="translation",
            display_name="Translation",
            stage_type=STAGE_TYPE_TRANSLATION,
            sequence=2,
            responsible_roles=("translator",),
            predecessor_keys=("project_preparation",),
            completion_criteria=CRITERION_ALL_SEGMENTS_TRANSLATED,
            is_mandatory=True,
            sla_target_minutes=2880,
            sla_warning_pct=80,
            rework_target_key=None,
        ),
        StageDefinition(
            stage_key="independent_review",
            display_name="Independent review",
            stage_type=STAGE_TYPE_REVIEW,
            sequence=3,
            responsible_roles=("reviewer",),
            predecessor_keys=("translation",),
            completion_criteria=CRITERION_ALL_SEGMENTS_REVIEWED,
            is_mandatory=True,
            sla_target_minutes=1440,
            sla_warning_pct=75,
            rework_target_key="translation",
        ),
        StageDefinition(
            stage_key="qa_resolution",
            display_name="QA resolution",
            stage_type=STAGE_TYPE_QA,
            sequence=4,
            responsible_roles=("translator", "reviewer", "pm"),
            predecessor_keys=("independent_review",),
            completion_criteria=CRITERION_NO_BLOCKING_QA,
            is_mandatory=True,
            sla_target_minutes=720,
            sla_warning_pct=75,
            rework_target_key="independent_review",
        ),
        StageDefinition(
            stage_key="final_approval",
            display_name="Final approval",
            stage_type=STAGE_TYPE_APPROVAL,
            sequence=5,
            responsible_roles=("reviewer", "pm"),
            predecessor_keys=("qa_resolution",),
            completion_criteria=CRITERION_DOCUMENTS_APPROVED,
            is_mandatory=True,
            sla_target_minutes=480,
            sla_warning_pct=75,
            rework_target_key="translation",
        ),
        StageDefinition(
            stage_key="client_handover",
            display_name="Client handover",
            stage_type=STAGE_TYPE_HANDOVER,
            sequence=6,
            responsible_roles=("pm", "admin"),
            predecessor_keys=("final_approval",),
            completion_criteria=CRITERION_DELIVERY_RELEASED,
            is_mandatory=True,
            allow_skip=True,
            skip_authorized_roles=("admin", "pm"),
            sla_target_minutes=240,
            sla_warning_pct=75,
        ),
    ]


__all__ = [
    "AUTHORING_STAGE_TYPES",
    "COMPLETION_CRITERIA",
    "CRITERION_ALL_SEGMENTS_REVIEWED",
    "CRITERION_ALL_SEGMENTS_TRANSLATED",
    "CRITERION_DELIVERY_RELEASED",
    "CRITERION_DOCUMENTS_APPROVED",
    "CRITERION_LABELS",
    "CRITERION_MANUAL",
    "CRITERION_NO_BLOCKING_QA",
    "DEFAULT_OVERRIDE_ROLES",
    "EXECUTION_ACTIVE",
    "EXECUTION_COMPLETED",
    "EXECUTION_PENDING",
    "EXECUTION_RETURNED",
    "EXECUTION_SKIPPED",
    "EXECUTION_STATUSES",
    "INSTANCE_ACTIVE",
    "INSTANCE_BLOCKED",
    "INSTANCE_CANCELLED",
    "INSTANCE_COMPLETED",
    "INSTANCE_PAUSED",
    "INSTANCE_STATUSES",
    "LIVE_INSTANCE_STATUSES",
    "MAX_STAGES",
    "REVIEW_LIKE_STAGE_TYPES",
    "SLA_MET",
    "SLA_MISSED",
    "SLA_NOT_APPLICABLE",
    "SLA_ON_TRACK",
    "SLA_OVERDUE",
    "SLA_STATES",
    "SLA_WARNING",
    "SOD_OVERRIDE_ROLES",
    "STAGE_TYPES",
    "STAGE_TYPE_APPROVAL",
    "STAGE_TYPE_CUSTOM",
    "STAGE_TYPE_HANDOVER",
    "STAGE_TYPE_PREPARATION",
    "STAGE_TYPE_QA",
    "STAGE_TYPE_REVIEW",
    "STAGE_TYPE_TRANSLATION",
    "STARTER_TEMPLATE_KEY",
    "STARTER_TEMPLATE_NAME",
    "TRANSITION_ADVANCE",
    "TRANSITION_ASSIGN",
    "TRANSITION_BLOCK",
    "TRANSITION_CANCEL",
    "TRANSITION_KINDS",
    "TRANSITION_PAUSE",
    "TRANSITION_REASSIGN",
    "TRANSITION_RESUME",
    "TRANSITION_RETURN",
    "TRANSITION_SKIP",
    "TRANSITION_SLA_OVERRIDE",
    "TRANSITION_SOD_OVERRIDE",
    "TRANSITION_UNASSIGN",
    "WORKFLOW_ROLE_NAMES",
    "CompletionEvidence",
    "StageDefinition",
    "WorkflowDefinitionError",
    "canonical_definition_payload",
    "canonical_json_bytes",
    "compute_sla_state",
    "definition_sha256",
    "evaluate_completion_criterion",
    "sla_deadline",
    "sla_elapsed_seconds",
    "stages_from_payload",
    "starter_stages",
    "validate_definition",
]
