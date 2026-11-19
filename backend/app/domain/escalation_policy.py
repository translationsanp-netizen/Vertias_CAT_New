"""Phase 18 — escalation policy rules as validated data.

An escalation policy is a *versioned, validated document*: it can notify people and record history,
and it can never grant authority. Nothing in this module can advance a stage, approve a document or
override separation of duties — the rules only describe who to tell, when, and how loudly.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

# ── Triggers ────────────────────────────────────────────────────────────────

TRIGGER_WARNING = "warning"
TRIGGER_OVERDUE = "overdue"
TRIGGER_OVERDUE_EXTENSION = "overdue_extension"
TRIGGERS: frozenset[str] = frozenset(
    {TRIGGER_WARNING, TRIGGER_OVERDUE, TRIGGER_OVERDUE_EXTENSION}
)
TRIGGER_LABELS: dict[str, str] = {
    TRIGGER_WARNING: "Warning threshold reached",
    TRIGGER_OVERDUE: "SLA overdue",
    TRIGGER_OVERDUE_EXTENSION: "Still overdue after an additional interval",
}

# ── Severity ────────────────────────────────────────────────────────────────

SEVERITY_INFO = "info"
SEVERITY_LOW = "low"
SEVERITY_MEDIUM = "medium"
SEVERITY_HIGH = "high"
SEVERITY_CRITICAL = "critical"
SEVERITIES: tuple[str, ...] = (
    SEVERITY_INFO,
    SEVERITY_LOW,
    SEVERITY_MEDIUM,
    SEVERITY_HIGH,
    SEVERITY_CRITICAL,
)
SEVERITY_RANK: dict[str, int] = {name: index for index, name in enumerate(SEVERITIES)}

# ── Recipient strategies ────────────────────────────────────────────────────

RECIPIENT_ASSIGNEE = "assignee"
RECIPIENT_PROJECT_MANAGER = "project_manager"
RECIPIENT_ORG_ADMINS = "org_admins"
RECIPIENT_ROLES = "roles"
RECIPIENT_USERS = "users"
RECIPIENT_STRATEGIES: frozenset[str] = frozenset(
    {
        RECIPIENT_ASSIGNEE,
        RECIPIENT_PROJECT_MANAGER,
        RECIPIENT_ORG_ADMINS,
        RECIPIENT_ROLES,
        RECIPIENT_USERS,
    }
)
RECIPIENT_STRATEGY_LABELS: dict[str, str] = {
    RECIPIENT_ASSIGNEE: "The stage assignee",
    RECIPIENT_PROJECT_MANAGER: "The project manager",
    RECIPIENT_ORG_ADMINS: "Organisation administrators",
    RECIPIENT_ROLES: "Everyone holding a configured role",
    RECIPIENT_USERS: "An explicit list of users",
}

#: Escalation is internal: a client account is never a recipient, whatever the policy says.
FORBIDDEN_RECIPIENT_ROLES: frozenset[str] = frozenset({"client"})
#: Internal roles that may be targeted by a role-based rule.
ESCALATION_ROLE_NAMES: frozenset[str] = frozenset({"admin", "pm", "reviewer", "translator"})

MAX_RULES = 25
MAX_USERS_PER_RULE = 50
MAX_ROLES_PER_RULE = 4
MAX_LEVEL = 10
MAX_OFFSET_MINUTES = 525_600
MAX_POLICY_NAME = 120


class EscalationPolicyError(ValueError):
    """Aggregated policy validation failure (every problem is reported)."""

    def __init__(self, problems: Sequence[str]) -> None:
        self.problems: list[str] = [str(problem) for problem in problems] or [
            "The escalation policy is invalid."
        ]
        super().__init__("; ".join(self.problems))

    def to_dict(self) -> dict[str, Any]:
        return {"problems": list(self.problems), "problem_count": len(self.problems)}


def _int_field(raw: Mapping[str, Any], key: str, default: int) -> int:
    """Read an integer, defaulting only when the key is absent — never when it is 0."""
    value = raw.get(key)
    if value is None or value == "":
        return default
    return int(value)


@dataclass(frozen=True)
class EscalationRule:
    """One rule: when ``trigger`` fires at ``level``, notify ``recipient_strategy`` with ``severity``."""

    trigger: str
    level: int = 1
    severity: str = SEVERITY_MEDIUM
    recipient_strategy: str = RECIPIENT_ASSIGNEE
    offset_minutes: int = 0
    roles: tuple[str, ...] = ()
    user_ids: tuple[str, ...] = ()
    is_active: bool = True
    label: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "trigger": self.trigger,
            "level": self.level,
            "severity": self.severity,
            "recipient_strategy": self.recipient_strategy,
            "offset_minutes": self.offset_minutes,
            "roles": list(self.roles),
            "user_ids": list(self.user_ids),
            "is_active": bool(self.is_active),
            "label": self.label,
        }

    @classmethod
    def from_payload(cls, raw: Mapping[str, Any]) -> EscalationRule:
        return cls(
            trigger=str(raw.get("trigger") or "").strip(),
            # `x or default` would silently turn an explicit 0 into 1, so an out-of-range level would
            # be accepted as level 1 instead of being rejected. Only a missing/None value defaults.
            level=_int_field(raw, "level", 1),
            severity=str(raw.get("severity") or SEVERITY_MEDIUM).strip(),
            recipient_strategy=str(raw.get("recipient_strategy") or RECIPIENT_ASSIGNEE).strip(),
            offset_minutes=_int_field(raw, "offset_minutes", 0),
            roles=tuple(str(role).strip() for role in raw.get("roles") or () if str(role).strip()),
            user_ids=tuple(
                str(user_id).strip() for user_id in raw.get("user_ids") or () if str(user_id).strip()
            ),
            is_active=bool(raw.get("is_active", True)),
            label=str(raw.get("label") or "").strip()[:120],
        )


@dataclass(frozen=True)
class EscalationPolicyDefinition:
    rules: tuple[EscalationRule, ...] = ()
    notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "rules": [rule.to_dict() for rule in self.rules],
            "notes": self.notes,
        }

    def sha256(self) -> str:
        payload = json.dumps(
            canonical_policy_payload(self),
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        ).encode("utf-8")
        return hashlib.sha256(payload).hexdigest()

    @classmethod
    def from_payload(cls, payload: Any) -> EscalationPolicyDefinition:
        problems: list[str] = []
        if not isinstance(payload, Mapping):
            raise EscalationPolicyError(["The escalation policy must be a JSON object."])
        raw_rules = payload.get("rules") or []
        if not isinstance(raw_rules, Sequence) or isinstance(raw_rules, (str, bytes)):
            raise EscalationPolicyError(["rules must be a list of escalation rules."])
        if len(raw_rules) > MAX_RULES:
            problems.append(f"At most {MAX_RULES} rules may be declared.")
        rules: list[EscalationRule] = []
        seen: set[tuple[str, int]] = set()
        for index, raw in enumerate(raw_rules):
            label = f"Rule #{index + 1}"
            if not isinstance(raw, Mapping):
                problems.append(f"{label}: must be an object.")
                continue
            try:
                rule = EscalationRule.from_payload(raw)
            except (TypeError, ValueError):
                problems.append(f"{label}: level and offset_minutes must be whole numbers.")
                continue
            if rule.trigger not in TRIGGERS:
                problems.append(
                    f"{label}: unknown trigger {rule.trigger!r}; expected one of "
                    f"{', '.join(sorted(TRIGGERS))}."
                )
            if not (1 <= rule.level <= MAX_LEVEL):
                problems.append(f"{label}: level must be between 1 and {MAX_LEVEL}.")
            if rule.severity not in SEVERITIES:
                problems.append(
                    f"{label}: unknown severity {rule.severity!r}; expected one of "
                    f"{', '.join(SEVERITIES)}."
                )
            if rule.recipient_strategy not in RECIPIENT_STRATEGIES:
                problems.append(
                    f"{label}: unknown recipient_strategy {rule.recipient_strategy!r}; expected one "
                    f"of {', '.join(sorted(RECIPIENT_STRATEGIES))}."
                )
            if rule.offset_minutes < 0 or rule.offset_minutes > MAX_OFFSET_MINUTES:
                problems.append(
                    f"{label}: offset_minutes must be between 0 and {MAX_OFFSET_MINUTES}."
                )
            if rule.trigger == TRIGGER_OVERDUE_EXTENSION and rule.offset_minutes <= 0:
                problems.append(
                    f"{label}: an overdue_extension rule needs a positive offset_minutes "
                    "(how long after the deadline the rule fires)."
                )
            for role in rule.roles:
                if role in FORBIDDEN_RECIPIENT_ROLES:
                    problems.append(
                        f"{label}: client accounts are never notified of internal workflow "
                        "escalations; remove the 'client' role."
                    )
                elif role not in ESCALATION_ROLE_NAMES:
                    problems.append(
                        f"{label}: unknown role {role!r}; expected one of "
                        f"{', '.join(sorted(ESCALATION_ROLE_NAMES))}."
                    )
            if len(rule.roles) > MAX_ROLES_PER_RULE:
                problems.append(f"{label}: at most {MAX_ROLES_PER_RULE} roles per rule.")
            if len(rule.user_ids) > MAX_USERS_PER_RULE:
                problems.append(f"{label}: at most {MAX_USERS_PER_RULE} users per rule.")
            if rule.recipient_strategy == RECIPIENT_ROLES and not rule.roles:
                problems.append(f"{label}: recipient_strategy 'roles' requires at least one role.")
            if rule.recipient_strategy == RECIPIENT_USERS and not rule.user_ids:
                problems.append(f"{label}: recipient_strategy 'users' requires at least one user.")
            key = (rule.trigger, rule.level)
            if key in seen:
                problems.append(
                    f"{label}: trigger {rule.trigger!r} at level {rule.level} is declared twice; "
                    "the escalation identity (trigger, level) must be unique."
                )
            seen.add(key)
            rules.append(rule)
        if not rules:
            problems.append(
                "At least one rule is required, otherwise the policy would never escalate anything."
            )
        if problems:
            raise EscalationPolicyError(problems)
        notes = str(payload.get("notes") or "")[:2000]
        return cls(rules=tuple(sorted(rules, key=lambda item: (item.level, item.trigger))), notes=notes)


def canonical_policy_payload(definition: EscalationPolicyDefinition) -> dict[str, Any]:
    return {
        "rules": [
            {
                "trigger": rule.trigger,
                "level": rule.level,
                "severity": rule.severity,
                "recipient_strategy": rule.recipient_strategy,
                "offset_minutes": rule.offset_minutes,
                "roles": sorted(rule.roles),
                "user_ids": sorted(rule.user_ids),
                "is_active": bool(rule.is_active),
                "label": rule.label,
            }
            for rule in sorted(definition.rules, key=lambda item: (item.level, item.trigger))
        ],
        "notes": definition.notes,
    }


def policy_sha256(definition: EscalationPolicyDefinition) -> str:
    payload = json.dumps(
        canonical_policy_payload(definition),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def default_policy_definition() -> EscalationPolicyDefinition:
    """The starter policy offered when an organisation enables escalation for the first time.

    Deliberately conservative: it notifies people, and it never widens authority. Warning goes to the
    assignee, overdue goes to the project manager, and a day-late overdue goes to administrators.
    """
    return EscalationPolicyDefinition(
        rules=(
            EscalationRule(
                trigger=TRIGGER_WARNING,
                level=1,
                severity=SEVERITY_LOW,
                recipient_strategy=RECIPIENT_ASSIGNEE,
                label="Warn the assignee",
            ),
            EscalationRule(
                trigger=TRIGGER_OVERDUE,
                level=2,
                severity=SEVERITY_MEDIUM,
                recipient_strategy=RECIPIENT_PROJECT_MANAGER,
                label="Tell the project manager",
            ),
            EscalationRule(
                trigger=TRIGGER_OVERDUE_EXTENSION,
                level=3,
                severity=SEVERITY_HIGH,
                recipient_strategy=RECIPIENT_ORG_ADMINS,
                offset_minutes=1440,
                label="Escalate to administrators after a day",
            ),
        ),
        notes=(
            "Reference policy: warn the assignee, tell the project manager when the stage is overdue, "
            "and escalate to administrators once it is a day late. Escalation notifies only; it never "
            "advances, approves or completes anything."
        ),
    )


@dataclass(frozen=True)
class RecipientResolution:
    """Who a rule resolved to, and who it deliberately skipped."""

    user_ids: tuple[str, ...] = ()
    skipped: tuple[dict[str, str], ...] = field(default_factory=tuple)


__all__ = [
    "ESCALATION_ROLE_NAMES",
    "FORBIDDEN_RECIPIENT_ROLES",
    "MAX_LEVEL",
    "RECIPIENT_ASSIGNEE",
    "RECIPIENT_ORG_ADMINS",
    "RECIPIENT_PROJECT_MANAGER",
    "RECIPIENT_ROLES",
    "RECIPIENT_STRATEGIES",
    "RECIPIENT_STRATEGY_LABELS",
    "RECIPIENT_USERS",
    "SEVERITIES",
    "SEVERITY_CRITICAL",
    "SEVERITY_HIGH",
    "SEVERITY_INFO",
    "SEVERITY_LOW",
    "SEVERITY_MEDIUM",
    "SEVERITY_RANK",
    "TRIGGERS",
    "TRIGGER_LABELS",
    "TRIGGER_OVERDUE",
    "TRIGGER_OVERDUE_EXTENSION",
    "TRIGGER_WARNING",
    "EscalationPolicyDefinition",
    "EscalationPolicyError",
    "EscalationRule",
    "canonical_policy_payload",
    "default_policy_definition",
    "policy_sha256",
]
