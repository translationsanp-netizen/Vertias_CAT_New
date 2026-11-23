"""Phase 19 — notification channels, delivery categories and delivery lifecycle.

Why a separate domain module
----------------------------
The category catalogue is *policy*, not persistence: which categories exist, whether a user may
suppress them, whether they bypass a digest, and which template renders them. Putting that in a pure
module keeps it testable without a database and keeps the worker, the API and the frontend contract
pointing at one list instead of three copies.

Categories
----------
The eight delivery categories required by the Phase 19 directive, plus ``security``, which is
**mandatory**: a user cannot disable it on any channel, because it carries account and administrative
security events that the platform must be able to deliver regardless of preference.

Mapping from the Phase 17/18 ``notifications.kind`` values keeps every existing notification
meaningful without a backfill. ``NULL``/unknown kinds fall back to ``system`` rather than guessing a
more specific category, so no historical row is reinterpreted as something it was not.

Channels and statuses
---------------------
``in_app`` and ``email`` are the two initial channels. ``in_app`` is delivered by definition once the
notification row commits (the notification *is* the in-app delivery); ``email`` is delivered only when
a transport actually accepts the message. The status vocabulary distinguishes "queued" from
"delivered" so a queued message can never be reported as sent.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

CHANNEL_IN_APP = "in_app"
CHANNEL_EMAIL = "email"
CHANNELS: tuple[str, ...] = (CHANNEL_IN_APP, CHANNEL_EMAIL)

CHANNEL_LABELS: dict[str, str] = {
    CHANNEL_IN_APP: "In-app",
    CHANNEL_EMAIL: "Email",
}

# ── Delivery statuses ────────────────────────────────────────────────────────
STATUS_PENDING = "pending"
STATUS_PROCESSING = "processing"
STATUS_DELIVERED = "delivered"
STATUS_RETRYABLE_FAILED = "retryable_failed"
STATUS_FAILED = "failed"
STATUS_SUPPRESSED = "suppressed"
#: The attempt's fate could not be established (a send was started and its outcome was never
#: persisted). SMTP has no transaction to roll back, so the message *may* have been accepted.
#: This state is **never retried automatically**: re-sending could duplicate a message that was in
#: fact delivered. It is resolved by an authorised operator, with an audit trail.
STATUS_UNKNOWN = "unknown"

DELIVERY_STATUSES: tuple[str, ...] = (
    STATUS_PENDING,
    STATUS_PROCESSING,
    STATUS_DELIVERED,
    STATUS_RETRYABLE_FAILED,
    STATUS_FAILED,
    STATUS_SUPPRESSED,
    STATUS_UNKNOWN,
)

#: Statuses a worker may still claim. ``delivered``, ``failed``, ``suppressed`` and ``unknown`` are
#: terminal: this is the invariant that makes "a successful delivery can never be sent again"
#: structural instead of a promise, and keeps an ambiguous send from being blindly retried.
CLAIMABLE_STATUSES: frozenset[str] = frozenset(
    {STATUS_PENDING, STATUS_RETRYABLE_FAILED, STATUS_PROCESSING}
)
TERMINAL_STATUSES: frozenset[str] = frozenset(
    {STATUS_DELIVERED, STATUS_FAILED, STATUS_SUPPRESSED, STATUS_UNKNOWN}
)
#: Terminal states an operator may resolve explicitly (ambiguous acceptance only).
RESOLVABLE_STATUSES: frozenset[str] = frozenset({STATUS_UNKNOWN})

STATUS_LABELS: dict[str, str] = {
    STATUS_PENDING: "Queued",
    STATUS_PROCESSING: "Delivering",
    STATUS_DELIVERED: "Delivered",
    STATUS_RETRYABLE_FAILED: "Retrying",
    STATUS_FAILED: "Failed",
    STATUS_SUPPRESSED: "Not sent (preference)",
    STATUS_UNKNOWN: "Unconfirmed (needs review)",
}

#: Attempt outcomes recorded in the attempt history. ``started`` is a **write-ahead** marker: it is
#: persisted before the external send so a process that dies mid-send leaves evidence that an attempt
#: was in flight. It is finalised exactly once; ``unknown`` records an attempt whose acceptance could
#: not be established.
OUTCOME_ACCEPTED = "accepted"
OUTCOME_RETRYABLE_FAILURE = "retryable_failure"
OUTCOME_TERMINAL_FAILURE = "terminal_failure"
OUTCOME_SUPPRESSED = "suppressed"
OUTCOME_STARTED = "started"
OUTCOME_UNKNOWN = "unknown"
ATTEMPT_OUTCOMES: tuple[str, ...] = (
    OUTCOME_ACCEPTED,
    OUTCOME_RETRYABLE_FAILURE,
    OUTCOME_TERMINAL_FAILURE,
    OUTCOME_SUPPRESSED,
    OUTCOME_STARTED,
    OUTCOME_UNKNOWN,
)


# ── Category catalogue ───────────────────────────────────────────────────────
@dataclass(frozen=True)
class CategorySpec:
    key: str
    label: str
    description: str
    #: A mandatory category cannot be disabled by a user on any channel and is never digested away.
    mandatory: bool = False
    #: Urgent categories are always sent immediately, even for a ``daily_digest`` user.
    urgent: bool = False
    #: Whether email is allowed for this category *when the recipient is an internal staff member*.
    #: Clients never receive email in this release (see ``EMAIL_ELIGIBLE_ROLES``).
    email_capable: bool = True
    template_key: str = "notification_generic"


CATEGORY_SPECS: tuple[CategorySpec, ...] = (
    CategorySpec(
        key="workflow_assignment",
        label="Workflow assignment",
        description="A stage was assigned to you.",
        template_key="notification_workflow_assignment",
    ),
    CategorySpec(
        key="workflow_reassignment",
        label="Workflow reassignment",
        description="A stage was reassigned to or away from you.",
        template_key="notification_workflow_reassignment",
    ),
    CategorySpec(
        key="workflow_returned",
        label="Workflow return or blocked",
        description="A stage was returned to you or the workflow was blocked.",
        template_key="notification_workflow_returned",
    ),
    CategorySpec(
        key="sla_warning",
        label="SLA warning",
        description="A stage is approaching its SLA target.",
        urgent=True,
        template_key="notification_sla_warning",
    ),
    CategorySpec(
        key="sla_overdue",
        label="SLA overdue",
        description="A stage has passed its SLA target.",
        urgent=True,
        template_key="notification_sla_overdue",
    ),
    CategorySpec(
        key="escalation",
        label="Escalation",
        description="An escalation was raised for a stage you are responsible for.",
        urgent=True,
        template_key="notification_escalation",
    ),
    CategorySpec(
        key="escalation_update",
        label="Escalation acknowledgement or resolution",
        description="An escalation you raised or received was acknowledged or resolved.",
        urgent=True,
        template_key="notification_escalation_update",
    ),
    CategorySpec(
        key="delivery_available",
        label="Delivery availability",
        description="A delivery package is available in the authenticated handover workspace.",
        template_key="notification_delivery_available",
    ),
    CategorySpec(
        key="report_delivery",
        label="Scheduled report",
        description="A report you are subscribed to was generated and is available.",
        template_key="notification_report_delivery",
    ),
    CategorySpec(
        key="security",
        label="Security and administrative",
        description=(
            "Account, session and administrative security events. These cannot be disabled."
        ),
        mandatory=True,
        urgent=True,
        template_key="notification_security",
        # Security email is the one category an operator may need to reach a user about even when the
        # user has turned general email off; it is still gated by the operator's SMTP configuration.
        email_capable=True,
    ),
    CategorySpec(
        key="system",
        label="Platform notices",
        description="Other platform messages (fallback for uncategorised kinds).",
        template_key="notification_generic",
    ),
)

CATEGORY_BY_KEY: dict[str, CategorySpec] = {spec.key: spec for spec in CATEGORY_SPECS}
CATEGORY_KEYS: tuple[str, ...] = tuple(spec.key for spec in CATEGORY_SPECS)

MANDATORY_CATEGORIES: frozenset[str] = frozenset(
    spec.key for spec in CATEGORY_SPECS if spec.mandatory
)
URGENT_CATEGORIES: frozenset[str] = frozenset(spec.key for spec in CATEGORY_SPECS if spec.urgent)

DEFAULT_CATEGORY = "system"

#: Roles that may receive email. Client portal accounts are deliberately excluded: email must never
#: become an alternate route around the handover/download authorisation checks, and their in-app
#: notification already links to the authenticated workspace.
#:
#: Phase 23 depends on this set and deliberately does **not** widen it: a scheduled client-delivery
#: report reaches a client through the in-app notification, which links to the authenticated handover
#: surface. Widening it would make a standing subscription an email route around that boundary.
EMAIL_ELIGIBLE_ROLES: frozenset[str] = frozenset(
    {"platform_admin", "admin", "pm", "reviewer", "translator"}
)


def in_app_visible(category: str, *, preferences: Any) -> bool:
    """Whether an in-app notification in ``category`` may be shown to its recipient.

    In-app is not "delivered by definition": the user can turn the channel off globally or per
    category, so the read path has to ask the same effective-preferences resolver the worker uses.
    Mandatory categories (security/administrative) are always visible — ``allows`` already forces
    them on, and this helper adds an explicit belt-and-braces check so a future change to the
    resolver cannot silently hide a security notice.
    """
    if category in MANDATORY_CATEGORIES:
        return True
    return bool(preferences.allows(category, CHANNEL_IN_APP))


# Mapping of the Phase 17/18 ``notifications.kind`` values onto delivery categories. This is a
# *derivation* for rows written before the additive `category` column existed — no row is rewritten.
_KIND_TO_CATEGORY: dict[str, str] = {
    "workflow_stage_assigned": "workflow_assignment",
    "workflow_stage_entered": "workflow_assignment",
    "workflow_completed": "workflow_returned",
    "returned": "workflow_returned",
    "segment_returned": "workflow_returned",
    "sla_escalation": "escalation",
    "delivery_released": "delivery_available",
    "delivery_acknowledged": "delivery_available",
    "revision_opened": "delivery_available",
    "scheduled_report": "report_delivery",
    "scheduled_report_failed": "report_delivery",
    "security": "security",
    "account_security": "security",
}


def kinds_for_categories(categories: frozenset[str] | set[str]) -> tuple[str, ...]:
    """Legacy ``kind`` values that derive into ``categories`` (used to filter pre-Phase-19 rows)."""
    return tuple(
        sorted(kind for kind, category in _KIND_TO_CATEGORY.items() if category in categories)
    )


def category_for_kind(kind: str | None) -> str:
    """Map a legacy notification ``kind`` onto a delivery category (never invents a specific one)."""
    return _KIND_TO_CATEGORY.get((kind or "").strip(), DEFAULT_CATEGORY)


def resolve_category(category: str | None, kind: str | None) -> str:
    """Stored category wins; otherwise derive from ``kind``; otherwise ``system``."""
    clean = (category or "").strip()
    if clean in CATEGORY_BY_KEY:
        return clean
    return category_for_kind(kind)


def is_mandatory(category: str) -> bool:
    return category in MANDATORY_CATEGORIES


def is_urgent(category: str) -> bool:
    return category in URGENT_CATEGORIES


def category_spec(category: str) -> CategorySpec:
    return CATEGORY_BY_KEY.get(category, CATEGORY_BY_KEY[DEFAULT_CATEGORY])


def category_catalogue() -> list[dict[str, Any]]:
    """The catalogue the UI renders — one source of truth for the preference matrix."""
    return [
        {
            "key": spec.key,
            "label": spec.label,
            "description": spec.description,
            "mandatory": spec.mandatory,
            "urgent": spec.urgent,
            "email_capable": spec.email_capable,
        }
        for spec in CATEGORY_SPECS
    ]


def template_key_for_category(
    category: str, *, kind: str | None = None, channel: str = CHANNEL_EMAIL
) -> str:
    """Template key used to render a delivery in this category.

    ``security`` keeps its own template; everything else uses the category's template. In-app rows do
    not render a template at all (the notification body already exists), so callers only use this for
    email.
    """
    del kind, channel
    return category_spec(category).template_key


__all__ = [
    "CATEGORY_BY_KEY",
    "CATEGORY_KEYS",
    "CATEGORY_SPECS",
    "CHANNELS",
    "CHANNEL_EMAIL",
    "CHANNEL_IN_APP",
    "CHANNEL_LABELS",
    "CLAIMABLE_STATUSES",
    "DEFAULT_CATEGORY",
    "DELIVERY_STATUSES",
    "EMAIL_ELIGIBLE_ROLES",
    "MANDATORY_CATEGORIES",
    "ATTEMPT_OUTCOMES",
    "OUTCOME_ACCEPTED",
    "OUTCOME_RETRYABLE_FAILURE",
    "OUTCOME_STARTED",
    "OUTCOME_SUPPRESSED",
    "OUTCOME_TERMINAL_FAILURE",
    "OUTCOME_UNKNOWN",
    "RESOLVABLE_STATUSES",
    "STATUS_DELIVERED",
    "STATUS_FAILED",
    "STATUS_LABELS",
    "STATUS_PENDING",
    "STATUS_PROCESSING",
    "STATUS_RETRYABLE_FAILED",
    "STATUS_SUPPRESSED",
    "STATUS_UNKNOWN",
    "TERMINAL_STATUSES",
    "URGENT_CATEGORIES",
    "CategorySpec",
    "category_catalogue",
    "category_for_kind",
    "category_spec",
    "is_mandatory",
    "is_urgent",
    "kinds_for_categories",
    "resolve_category",
    "template_key_for_category",
]
