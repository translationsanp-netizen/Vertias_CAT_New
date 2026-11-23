"""Phase 23 — subscription policy: the *rules*, with no database, no clock and no I/O.

Everything in this module is a total function over plain values, which is what makes the governance
questions testable without a fixture: who may author which subscription, which recipients are acceptable,
which channels are honest, what a window means, and what an idempotency key is.

Design rules encoded here
-------------------------
1. **Authority is a function of role *and* scope.** A subscription to a company-wide report is an
   organisation-level decision (``admin``/``platform_admin``). A PM may subscribe a *project-scoped* report
   for a project they manage, and nobody else. Widening either dimension is refused, not merely discouraged.
2. **A recipient list is a declaration, not a grant.** ``validate_recipients`` checks the *shape* of the
   request against the report kind; the service then resolves each candidate against live membership and
   role, and re-resolves them again at delivery. This module states the rule; the service enforces it.
3. **Kinds have different audiences.** ``executive``, ``quality`` and ``operational`` aggregate people or the
   whole portfolio, so their recipients must be internal managers. ``client_delivery`` is the only kind a
   client account may ever appear on. ``project`` may include contributors, scoped to their own documents.
4. **Channels are declared, never assumed.** A channel list is a subset of ``in_app``/``email``; ``email``
   is only attempted when an operator configured a transport, and this module never claims it will be
   delivered.
5. **Everything is bounded.** Recipients, sections, name lengths, retry budgets and catch-up horizons all
   have explicit ceilings so a subscription cannot turn one tick into unbounded work.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any, Final, Iterable, Mapping, Sequence
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.domain.notification_channels import (
    CHANNEL_EMAIL,
    CHANNEL_IN_APP,
    CHANNELS,
)
from app.reporting.catalogue import (
    DEFAULT_SECTIONS,
    REPORT_KINDS,
    REPORT_KIND_LABELS,
    REPORT_SECTIONS,
    SECTION_ORDER,
    SUBSCRIBABLE_KINDS,
    sections_for,
    validate_sections,
)

# ── Vocabulary ──────────────────────────────────────────────────────────────
STATUS_ACTIVE = "active"
STATUS_PAUSED = "paused"
STATUS_REVOKED = "revoked"
SUBSCRIPTION_STATUSES: Final[tuple[str, ...]] = (STATUS_ACTIVE, STATUS_PAUSED, STATUS_REVOKED)
#: Statuses a tick may plan. ``revoked`` is terminal and ``paused`` is an explicit instruction to stop.
PLANNABLE_STATUSES: Final[frozenset[str]] = frozenset({STATUS_ACTIVE})

RECIPIENT_MODE_EXPLICIT = "explicit"
RECIPIENT_MODE_ROLE = "role"
RECIPIENT_MODES: Final[tuple[str, ...]] = (RECIPIENT_MODE_EXPLICIT, RECIPIENT_MODE_ROLE)

#: Role tokens usable with ``recipient_mode='role'``. Deliberately coarse: a token names an audience the
#: tenant's own membership already defines, and the service resolves it to live, active users at generation
#: time (never at subscription time), so a person who joins later is included and a person who leaves is not.
ROLE_TOKEN_ORG_ADMINS = "org_admins"
ROLE_TOKEN_PROJECT_MANAGERS = "project_managers"
ROLE_TOKEN_PROJECT_CLIENTS = "project_clients"
ROLE_TOKENS: Final[tuple[str, ...]] = (
    ROLE_TOKEN_ORG_ADMINS,
    ROLE_TOKEN_PROJECT_MANAGERS,
    ROLE_TOKEN_PROJECT_CLIENTS,
)
_ROLE_TOKEN_KINDS: Final[dict[str, frozenset[str]]] = {
    # Company-wide audiences: the same people Phase 22 already lets read these kinds.
    ROLE_TOKEN_ORG_ADMINS: frozenset({"executive", "quality", "operational", "project", "client_delivery"}),
    ROLE_TOKEN_PROJECT_MANAGERS: frozenset({"project", "client_delivery", "operational"}),
    # Client membership is only ever resolved onto the client-visible kind.
    ROLE_TOKEN_PROJECT_CLIENTS: frozenset({"client_delivery"}),
}

# ── Reporting period ────────────────────────────────────────────────────────
#: ``relative`` is Phase 23's own preset: "the ``window_days`` days ending ``window_end_offset_days`` days
#: before the run date", which is how a monthly report covers the month that has just finished.
WINDOW_PRESET_RELATIVE = "relative"
#: ``calendar_month`` covers the whole previous calendar month in the subscription's timezone.
WINDOW_PRESET_CALENDAR_MONTH = "calendar_month"
#: The Phase 22 presets are accepted verbatim, so a subscription can say exactly what the workspace says.
PHASE22_PRESETS: Final[tuple[str, ...]] = (
    "last_7_days",
    "last_30_days",
    "last_90_days",
    "month_to_date",
    "quarter_to_date",
    "year_to_date",
)
WINDOW_PRESETS: Final[tuple[str, ...]] = (
    WINDOW_PRESET_CALENDAR_MONTH,
    WINDOW_PRESET_RELATIVE,
    *PHASE22_PRESETS,
)
DEFAULT_WINDOW_PRESET: Final[str] = WINDOW_PRESET_CALENDAR_MONTH
MIN_WINDOW_DAYS: Final[int] = 1
MAX_WINDOW_DAYS: Final[int] = 731
MAX_WINDOW_END_OFFSET_DAYS: Final[int] = 400

# ── Bounds ──────────────────────────────────────────────────────────────────
MAX_RECIPIENTS: Final[int] = 50
MAX_SECTIONS: Final[int] = 12
MAX_NAME_LENGTH: Final[int] = 160
MAX_DESCRIPTION_LENGTH: Final[int] = 2000
MAX_SUBSCRIPTION_KEY_LENGTH: Final[int] = 64
MIN_REASON_LENGTH: Final[int] = 8
MAX_REASON_LENGTH: Final[int] = 500
MAX_CHANNELS: Final[int] = len(CHANNELS)
MAX_ATTEMPTS_CEILING: Final[int] = 50
MAX_CATCHUP_HOURS: Final[int] = 720

#: Kinds whose audience must be internal managers, because the report aggregates people or the portfolio.
MANAGER_AUDIENCE_KINDS: Final[frozenset[str]] = frozenset(
    {"executive", "quality", "operational"}
)
#: Kinds a client portal account may ever be a recipient of. Exactly Phase 22's ``CLIENT_ALLOWED_KINDS``.
CLIENT_AUDIENCE_KINDS: Final[frozenset[str]] = frozenset({"client_delivery"})
#: Kinds that require a ``project_id``.
PROJECT_SCOPED_KINDS: Final[frozenset[str]] = frozenset({"project", "client_delivery"})
#: Kinds only an organisation administrator may author a subscription for.
ADMIN_ONLY_AUTHORING_KINDS: Final[frozenset[str]] = frozenset({"executive", "quality", "operational"})


class SubscriptionPolicyError(ValueError):
    """A subscription definition or change that policy refuses. Carries the individual problems."""

    def __init__(self, problems: Iterable[str], *, kind: str = "invalid") -> None:
        self.problems = [str(problem) for problem in problems if str(problem).strip()]
        self.kind = kind
        super().__init__("; ".join(self.problems) or "Invalid subscription definition.")


def _clean(value: Any, *, limit: int) -> str:
    return str(value or "").strip()[:limit]


# ══════════════════════════════════════════════════════════════════════════════
# Authoring authority
# ══════════════════════════════════════════════════════════════════════════════
@dataclass(frozen=True)
class AuthoringAuthority:
    """What one actor may author, derived once and reused by the API catalogue, the service and the tests."""

    role: str
    allowed_kinds: frozenset[str]
    can_manage_project_scoped: bool
    can_manage_organisation_wide: bool
    can_manually_run: bool
    can_pause_resume_revoke: bool
    can_read: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "role": self.role,
            "allowed_kinds": sorted(self.allowed_kinds),
            "can_manage_project_scoped": self.can_manage_project_scoped,
            "can_manage_organisation_wide": self.can_manage_organisation_wide,
            "can_manually_run": self.can_manually_run,
            "can_pause_resume_revoke": self.can_pause_resume_revoke,
            "can_read": self.can_read,
        }


_ADMIN_ROLES: Final[frozenset[str]] = frozenset({"platform_admin", "admin"})
_READ_ROLES: Final[frozenset[str]] = frozenset({"platform_admin", "admin", "pm"})
#: PMs may author a subscription only for a project they manage, and only for the two project-shaped kinds.
_PM_KINDS: Final[frozenset[str]] = frozenset({"project", "client_delivery"})


def authority_for(role: str) -> AuthoringAuthority:
    """The authoring authority a role carries. Closed and total: an unknown role has none."""
    clean = (role or "").strip()
    if clean in _ADMIN_ROLES:
        return AuthoringAuthority(
            role=clean,
            allowed_kinds=frozenset(SUBSCRIBABLE_KINDS),
            can_manage_project_scoped=True,
            can_manage_organisation_wide=True,
            # Running a report by hand writes evidence and may distribute it, so it stays with the
            # roles that already own organisation-wide reporting.
            can_manually_run=clean in _ADMIN_ROLES,
            can_pause_resume_revoke=True,
            can_read=True,
        )
    if clean == "pm":
        return AuthoringAuthority(
            role=clean,
            allowed_kinds=_PM_KINDS,
            can_manage_project_scoped=True,
            # A PM cannot subscribe the organisation to a portfolio report: that is a scope decision above
            # their authority, and a subscription is standing, not a one-off view they could not otherwise
            # open.
            can_manage_organisation_wide=False,
            can_manually_run=False,
            can_pause_resume_revoke=True,
            can_read=True,
        )
    return AuthoringAuthority(
        role=clean,
        allowed_kinds=frozenset(),
        can_manage_project_scoped=False,
        can_manage_organisation_wide=False,
        can_manually_run=False,
        can_pause_resume_revoke=False,
        can_read=False,
    )


def require_authoring(authority: AuthoringAuthority, *, kind: str, project_id: str | None) -> None:
    """Refuse a subscription (or a kind/scope change) this actor could not author from scratch."""
    problems: list[str] = []
    if kind not in SUBSCRIBABLE_KINDS:
        problems.append(f"report_kind must be one of {', '.join(SUBSCRIBABLE_KINDS)} (received {kind!r}).")
    elif kind not in authority.allowed_kinds:
        problems.append(
            f"role '{authority.role}' may not subscribe to a '{kind}' report "
            f"(allowed: {', '.join(sorted(authority.allowed_kinds)) or 'none'})."
        )
    if kind in PROJECT_SCOPED_KINDS:
        if not project_id:
            problems.append(f"a '{kind}' subscription requires a project_id.")
        elif not authority.can_manage_project_scoped:
            problems.append(f"role '{authority.role}' may not author a project-scoped subscription.")
    elif project_id:
        problems.append(f"a '{kind}' subscription is organisation-wide and must not name a project.")
    if problems:
        raise SubscriptionPolicyError(problems, kind="forbidden")


# ══════════════════════════════════════════════════════════════════════════════
# Reporting period
# ══════════════════════════════════════════════════════════════════════════════
@dataclass(frozen=True)
class ReportingPeriod:
    """The *period rule* of a subscription, resolved against a run date into concrete dates.

    The rule is stored; the dates are not. A stored "March 2026" would be right once and wrong for every
    later run, and a stored "last 30 days" beside a stored March window would disagree with itself.
    """

    preset: str = DEFAULT_WINDOW_PRESET
    window_days: int = 30
    window_end_offset_days: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "window_preset": self.preset,
            "window_days": self.window_days,
            "window_end_offset_days": self.window_end_offset_days,
            "description": self.describe(),
        }

    def describe(self) -> str:
        if self.preset == WINDOW_PRESET_CALENDAR_MONTH:
            return f"The whole previous calendar month (ending {self.window_end_offset_days} day(s) before the run)."
        if self.preset == WINDOW_PRESET_RELATIVE:
            return (
                f"The {self.window_days} days ending {self.window_end_offset_days} day(s) "
                "before the run date (inclusive)."
            )
        return f"Phase 22 preset '{self.preset}' as at the run date."

    def resolve(self, *, run_date: date, timezone_name: str) -> tuple[date, date]:
        """Resolve to inclusive ``(start_date, end_date)`` local calendar dates.

        Deterministic and total: the same ``run_date`` and rule always produce the same period, on every
        worker, in every timezone, which is what makes the window key stable.
        """
        if self.preset == WINDOW_PRESET_CALENDAR_MONTH:
            last_day = run_date - timedelta(days=max(0, int(self.window_end_offset_days)))
            first_of_this_month = last_day.replace(day=1)
            end = first_of_this_month - timedelta(days=1)
            start = end.replace(day=1)
            return start, end
        if self.preset == WINDOW_PRESET_RELATIVE:
            end = run_date - timedelta(days=max(0, int(self.window_end_offset_days)))
            span = max(MIN_WINDOW_DAYS, int(self.window_days))
            return end - timedelta(days=span - 1), end
        # A Phase 22 preset is resolved by the Phase 22 resolver at generation time; this function only
        # needs to state the *dates* a preview shows, so it mirrors that resolver's definition for the
        # presets whose meaning is a calendar span. The authoritative resolution still happens in
        # ``reporting_service.create_snapshot``.
        end = run_date - timedelta(days=max(0, int(self.window_end_offset_days)))
        if self.preset == "last_7_days":
            return end - timedelta(days=6), end
        if self.preset == "last_30_days":
            return end - timedelta(days=29), end
        if self.preset == "last_90_days":
            return end - timedelta(days=89), end
        if self.preset == "month_to_date":
            return end.replace(day=1), end
        if self.preset == "quarter_to_date":
            first_month = ((end.month - 1) // 3) * 3 + 1
            return end.replace(month=first_month, day=1), end
        if self.preset == "year_to_date":
            return end.replace(month=1, day=1), end
        return end - timedelta(days=29), end


def build_reporting_period(
    *,
    preset: str | None,
    window_days: int | None,
    window_end_offset_days: int | None,
    problems: list[str],
) -> ReportingPeriod:
    resolved = _clean(preset, limit=32) or DEFAULT_WINDOW_PRESET
    if resolved not in WINDOW_PRESETS:
        problems.append(
            f"window_preset must be one of {', '.join(WINDOW_PRESETS)} (received {resolved!r})."
        )
    days = int(window_days if window_days is not None else 30)
    if resolved == WINDOW_PRESET_RELATIVE and not (MIN_WINDOW_DAYS <= days <= MAX_WINDOW_DAYS):
        problems.append(f"window_days must be between {MIN_WINDOW_DAYS} and {MAX_WINDOW_DAYS}.")
    offset = int(window_end_offset_days if window_end_offset_days is not None else 0)
    if not (0 <= offset <= MAX_WINDOW_END_OFFSET_DAYS):
        problems.append(f"window_end_offset_days must be between 0 and {MAX_WINDOW_END_OFFSET_DAYS}.")
    return ReportingPeriod(
        preset=resolved,
        window_days=max(MIN_WINDOW_DAYS, min(days, MAX_WINDOW_DAYS)),
        window_end_offset_days=max(0, min(offset, MAX_WINDOW_END_OFFSET_DAYS)),
    )


# ══════════════════════════════════════════════════════════════════════════════
# Recipients
# ══════════════════════════════════════════════════════════════════════════════
@dataclass(frozen=True)
class RecipientPlan:
    """The requested audience, as *declaration*: ids or role tokens, with the rule that governs them."""

    mode: str
    entries: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {"recipient_mode": self.mode, "recipients": list(self.entries)}

    def describe(self) -> str:
        if self.mode == RECIPIENT_MODE_ROLE:
            return "Roles: " + ", ".join(ROLE_LABELS.get(token, token) for token in self.entries)
        return f"{len(self.entries)} named recipient(s)"


ROLE_LABELS: Final[dict[str, str]] = {
    ROLE_TOKEN_ORG_ADMINS: "Organisation administrators",
    ROLE_TOKEN_PROJECT_MANAGERS: "Project managers",
    ROLE_TOKEN_PROJECT_CLIENTS: "Client portal members of this project",
}


def build_recipient_plan(
    *,
    mode: str | None,
    recipients: Sequence[str] | None,
    kind: str,
    project_id: str | None,
    problems: list[str],
) -> RecipientPlan:
    """Validate the *shape* of the audience request. Live authorisation happens in the service."""
    resolved_mode = _clean(mode, limit=16) or RECIPIENT_MODE_EXPLICIT
    if resolved_mode not in RECIPIENT_MODES:
        problems.append(
            f"recipient_mode must be one of {', '.join(RECIPIENT_MODES)} (received {resolved_mode!r})."
        )
    raw = [str(item).strip() for item in (recipients or []) if str(item or "").strip()]
    deduped: list[str] = []
    for item in raw:
        if item not in deduped:
            deduped.append(item)

    if resolved_mode == RECIPIENT_MODE_ROLE:
        unknown = [token for token in deduped if token not in ROLE_TOKENS]
        if unknown:
            problems.append(
                f"unknown recipient role token(s): {', '.join(sorted(unknown))}. "
                f"Allowed: {', '.join(ROLE_TOKENS)}."
            )
        for token in deduped:
            if token in ROLE_TOKENS and kind in SUBSCRIBABLE_KINDS:
                if kind not in _ROLE_TOKEN_KINDS[token]:
                    problems.append(
                        f"role audience '{token}' cannot receive a '{kind}' report."
                    )
        if not deduped:
            problems.append("a role-based subscription needs at least one role token.")
    else:
        if not deduped:
            problems.append("an explicit subscription needs at least one recipient user id.")
        if any(token in ROLE_TOKENS for token in deduped):
            problems.append(
                "role tokens are only valid with recipient_mode='role'; explicit mode takes user ids."
            )

    if len(deduped) > MAX_RECIPIENTS:
        problems.append(
            f"at most {MAX_RECIPIENTS} recipients are supported (received {len(deduped)})."
        )
    if kind in CLIENT_AUDIENCE_KINDS and project_id is None:
        # A client-delivery subscription without a project would resolve client memberships across the
        # whole tenant, which is precisely the cross-scope disclosure this phase must not permit.
        problems.append("a 'client_delivery' subscription requires a project_id.")
    return RecipientPlan(mode=resolved_mode, entries=tuple(deduped[:MAX_RECIPIENTS]))


# ══════════════════════════════════════════════════════════════════════════════
# Channels
# ══════════════════════════════════════════════════════════════════════════════
def build_channel_plan(*, channels: Sequence[str] | None, problems: list[str]) -> tuple[str, ...]:
    """Validate the requested channels. ``in_app`` is always implied: it is the channel that cannot fail."""
    requested = [str(item).strip() for item in (channels or []) if str(item or "").strip()]
    unknown = [item for item in requested if item not in CHANNELS]
    if unknown:
        problems.append(
            f"unknown channel(s): {', '.join(sorted(set(unknown)))}. Allowed: {', '.join(CHANNELS)}."
        )
    resolved = tuple(item for item in CHANNELS if item in set(requested) or item == CHANNEL_IN_APP)
    if len(resolved) > MAX_CHANNELS:  # pragma: no cover - defensive, the set is closed above
        problems.append(f"at most {MAX_CHANNELS} channels are supported.")
    return resolved


# ══════════════════════════════════════════════════════════════════════════════
# Sections
# ══════════════════════════════════════════════════════════════════════════════
def build_section_plan(
    *, kind: str, sections: Sequence[str] | None, problems: list[str]
) -> tuple[str, ...]:
    """Validate a section list against the Phase 22 catalogue for ``kind``.

    "The catalogue" means the reporting service's own ``validate_sections``: a subscription cannot name a
    section Phase 22 would refuse, so a stored subscription can never become generatable-later-but-not-now.
    """
    requested = [str(item).strip() for item in (sections or []) if str(item or "").strip()]
    if not requested:
        return tuple(sections_for(kind)) if kind in REPORT_KINDS else ()
    if len(requested) > MAX_SECTIONS:
        problems.append(f"at most {MAX_SECTIONS} sections are supported (received {len(requested)}).")
        return ()
    try:
        return tuple(validate_sections(kind, requested))
    except ValueError as exc:
        problems.append(str(exc))
        return ()


# ══════════════════════════════════════════════════════════════════════════════
# Cadence
# ══════════════════════════════════════════════════════════════════════════════
def build_cadence(
    *,
    cadence: str | None,
    timezone_name: str | None,
    interval_minutes: int | None,
    daily_at: str | None,
    weekdays: Sequence[int] | None,
    day_of_month: int | None,
    anchor_at: datetime | None,
    problems: list[str],
):
    """Validate the cadence through Phase 20's own ``ScheduleSpec`` (no second implementation).

    Returning the Phase 20 spec rather than a local copy is the point: window arithmetic, DST handling and
    monthly clamping all come from the primitive the operations scheduler is already tested against.
    """
    from app.domain import scheduling

    resolved_cadence = _clean(cadence, limit=16).lower() or "monthly"
    resolved_tz = _clean(timezone_name, limit=64) or "UTC"
    try:
        ZoneInfo(resolved_tz)
    except (ZoneInfoNotFoundError, ValueError):
        problems.append(f"timezone {resolved_tz!r} is not a known IANA timezone.")
    if resolved_cadence not in scheduling.CADENCES:
        problems.append(
            f"cadence must be one of {', '.join(scheduling.CADENCES)} (received {resolved_cadence!r})."
        )
        return None
    try:
        return scheduling.ScheduleSpec.from_values(
            cadence=resolved_cadence,
            timezone=resolved_tz,
            interval_minutes=interval_minutes,
            daily_at=daily_at or "06:00",
            weekdays=weekdays,
            anchor_at=anchor_at,
            day_of_month=day_of_month,
        )
    except scheduling.ScheduleSpecError as exc:
        problems.extend(exc.problems)
        return None


# ══════════════════════════════════════════════════════════════════════════════
# Idempotency
# ══════════════════════════════════════════════════════════════════════════════
#: Phase 19's column is ``String(160)`` and its unique key is ``(organisation_id, idempotency_key)``. A
#: derived key longer than that is replaced by a stable digest rather than truncated, so two different
#: deliveries cannot collapse onto one row by sharing a 160-character prefix.
MAX_IDEMPOTENCY_KEY_LENGTH: Final[int] = 160


#: Prefix that makes a Phase 19 delivery key self-describing, so the delivery worker can resolve the
#: execution (and therefore re-authorise the recipient) without a second schema column. A key is written and
#: parsed by the functions in this module and nowhere else, which is the contract a unit test pins.
DELIVERY_KEY_PREFIX: Final[str] = "rsub"
_NOTIFICATION_KEY_PREFIX: Final[str] = "rsubn"


def delivery_idempotency_key(
    *, subscription_id: str, execution_id: str, user_id: str, channel: str
) -> str:
    """The stable Phase 19 key for "this report execution, this recipient, this channel".

    Keyed on the **execution**, not the window string, for one reason: the Phase 19 delivery worker must be
    able to resolve back to the exact execution in order to re-authorise the recipient at send time, and an
    opaque execution id is a far safer thing to parse than a window key that itself contains a date. A retry
    reuses the execution row, so the key is stable across attempts; a new window is a new execution and
    therefore a new key.

    It contains **no address and no content** — only opaque ids.
    """
    base = f"{DELIVERY_KEY_PREFIX}:{subscription_id}:{execution_id}:{user_id}:{channel}"
    if len(base) <= MAX_IDEMPOTENCY_KEY_LENGTH:
        return base
    return f"{DELIVERY_KEY_PREFIX}d:{hashlib.sha256(base.encode('utf-8')).hexdigest()}"


def notification_idempotency_key(*, subscription_id: str, execution_id: str, user_id: str) -> str:
    """The stable key for the in-app notification row (its own per-channel ledger keys derive from it)."""
    base = f"{_NOTIFICATION_KEY_PREFIX}:{subscription_id}:{execution_id}:{user_id}"
    if len(base) <= MAX_IDEMPOTENCY_KEY_LENGTH:
        return base
    return f"{_NOTIFICATION_KEY_PREFIX}d:{hashlib.sha256(base.encode('utf-8')).hexdigest()}"


def parse_delivery_key(
    key: str,
) -> tuple[str, str, str, str] | None:
    """Parse a delivery key back to ``(subscription_id, execution_id, user_id, channel)``.

    Returns ``None`` for anything that is not a Phase 23 key — including a hashed overflow key, which is
    deliberately unparseable because a key that long is not something the worker can safely act on. The
    worker treats ``None`` as "this is not a scheduled-report delivery" and applies its ordinary checks.
    """
    parts = (key or "").split(":")
    if len(parts) != 5 or parts[0] != DELIVERY_KEY_PREFIX:
        return None
    _, subscription_id, execution_id, user_id, channel = parts
    if not all((subscription_id, execution_id, user_id, channel)):
        return None
    if channel not in CHANNELS:
        return None
    return subscription_id, execution_id, user_id, channel


# ══════════════════════════════════════════════════════════════════════════════
# Definition
# ══════════════════════════════════════════════════════════════════════════════
@dataclass(frozen=True)
class SubscriptionDefinition:
    """A validated, complete subscription definition — the thing the service persists and the plan uses."""

    subscription_key: str
    name: str
    description: str
    report_kind: str
    project_id: str | None
    sections: tuple[str, ...]
    period: ReportingPeriod
    cadence: str
    timezone: str
    spec: Any  # scheduling.ScheduleSpec — kept untyped to avoid a cycle at import time
    weekdays: tuple[int, ...]
    day_of_month: int
    channels: tuple[str, ...]
    recipient_plan: RecipientPlan
    catch_up_policy: str
    grace_seconds: int
    max_catchup_hours: int
    max_attempts: int
    retry_base_seconds: int
    retry_max_seconds: int
    anchor_at: datetime | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "subscription_key": self.subscription_key,
            "name": self.name,
            "description": self.description,
            "report_kind": self.report_kind,
            "report_label": REPORT_KIND_LABELS.get(self.report_kind, self.report_kind),
            "project_id": self.project_id,
            "sections": list(self.sections),
            "period": self.period.to_dict(),
            "cadence": self.cadence,
            "timezone": self.timezone,
            "cadence_detail": self.spec.to_dict() if self.spec is not None else None,
            "cadence_summary": (
                self.spec and _describe_cadence(self.spec)
            ) or "",
            "channels": list(self.channels),
            **self.recipient_plan.to_dict(),
            "catch_up_policy": self.catch_up_policy,
            "grace_seconds": self.grace_seconds,
            "max_catchup_hours": self.max_catchup_hours,
            "max_attempts": self.max_attempts,
            "retry_base_seconds": self.retry_base_seconds,
            "retry_max_seconds": self.retry_max_seconds,
        }


def _describe_cadence(spec: Any) -> str:
    from app.domain.scheduling import describe_cadence

    return describe_cadence(spec)


def _weekdays_from_values(values: Sequence[int] | None, problems: list[str]) -> tuple[int, ...]:
    resolved: list[int] = []
    for raw in values or []:
        try:
            day = int(raw)
        except (TypeError, ValueError):
            problems.append(f"weekdays must contain integers 0-6 (received {raw!r}).")
            continue
        if not 0 <= day <= 6:
            problems.append(f"weekdays must be between 0 (Mon) and 6 (Sun) (received {day}).")
            continue
        if day not in resolved:
            resolved.append(day)
    return tuple(sorted(resolved))


@dataclass(frozen=True)
class DefinitionInput:
    """The raw, untrusted request shape. Kept separate so validation has one entry point."""

    subscription_key: str = ""
    name: str = ""
    description: str = ""
    report_kind: str = ""
    project_id: str | None = None
    sections: Sequence[str] | None = None
    window_preset: str | None = None
    window_days: int | None = None
    window_end_offset_days: int | None = None
    cadence: str | None = None
    timezone: str | None = None
    interval_minutes: int | None = None
    daily_at: str | None = None
    weekdays: Sequence[int] | None = None
    day_of_month: int | None = None
    anchor_at: datetime | None = None
    channels: Sequence[str] | None = None
    recipient_mode: str | None = None
    recipients: Sequence[str] | None = None
    catch_up_policy: str | None = None
    grace_seconds: int | None = None
    max_catchup_hours: int | None = None
    max_attempts: int | None = None
    retry_base_seconds: int | None = None
    retry_max_seconds: int | None = None


def build_definition(
    values: DefinitionInput, *, authority: AuthoringAuthority
) -> SubscriptionDefinition:
    """Validate a complete definition and refuse anything the policy does not permit.

    One entry point, one problem list: the API answers 422 with every problem at once rather than making an
    administrator discover the second mistake after fixing the first.
    """
    from app.domain import scheduling

    problems: list[str] = []
    key = _clean(values.subscription_key, limit=MAX_SUBSCRIPTION_KEY_LENGTH)
    if not key:
        problems.append("subscription_key is required.")
    elif not _is_slug(key):
        problems.append(
            "subscription_key must be lowercase letters, digits, '-', '_' or '.' "
            f"(received {key!r})."
        )
    name = _clean(values.name, limit=MAX_NAME_LENGTH)
    if not name:
        problems.append("name is required.")
    description = _clean(values.description, limit=MAX_DESCRIPTION_LENGTH)
    kind = _clean(values.report_kind, limit=32)
    project_id = _clean(values.project_id, limit=36) or None
    try:
        require_authoring(authority, kind=kind, project_id=project_id)
    except SubscriptionPolicyError as exc:
        problems.extend(exc.problems)

    sections = build_section_plan(kind=kind, sections=values.sections, problems=problems)
    period = build_reporting_period(
        preset=values.window_preset,
        window_days=values.window_days,
        window_end_offset_days=values.window_end_offset_days,
        problems=problems,
    )
    weekdays = _weekdays_from_values(values.weekdays, problems)
    spec = build_cadence(
        cadence=values.cadence,
        timezone_name=values.timezone,
        interval_minutes=values.interval_minutes,
        daily_at=values.daily_at,
        weekdays=weekdays,
        day_of_month=values.day_of_month,
        anchor_at=values.anchor_at,
        problems=problems,
    )
    if spec is not None and spec.cadence == scheduling.CADENCE_MONTHLY:
        weekdays = ()
    channels = build_channel_plan(channels=values.channels, problems=problems)
    recipients = build_recipient_plan(
        mode=values.recipient_mode,
        recipients=values.recipients,
        kind=kind,
        project_id=project_id,
        problems=problems,
    )

    catch_up = _clean(values.catch_up_policy, limit=16) or scheduling.CATCH_UP_SKIP
    if catch_up not in scheduling.CATCH_UP_POLICIES:
        problems.append(
            f"catch_up_policy must be one of {', '.join(scheduling.CATCH_UP_POLICIES)}."
        )
    grace = int(values.grace_seconds if values.grace_seconds is not None else 300)
    if not (0 <= grace <= 86400):
        problems.append("grace_seconds must be between 0 and 86400.")
    catchup_hours = int(
        values.max_catchup_hours if values.max_catchup_hours is not None else 72
    )
    if not (0 <= catchup_hours <= MAX_CATCHUP_HOURS):
        problems.append(f"max_catchup_hours must be between 0 and {MAX_CATCHUP_HOURS}.")
    attempts = int(values.max_attempts if values.max_attempts is not None else 3)
    if not (1 <= attempts <= MAX_ATTEMPTS_CEILING):
        problems.append(f"max_attempts must be between 1 and {MAX_ATTEMPTS_CEILING}.")
    retry_base = int(values.retry_base_seconds if values.retry_base_seconds is not None else 600)
    retry_max = int(values.retry_max_seconds if values.retry_max_seconds is not None else 3600)
    if retry_base < 1 or retry_max < retry_base:
        problems.append("retry_max_seconds must be at least retry_base_seconds, and both positive.")

    if problems:
        raise SubscriptionPolicyError(problems)

    assert spec is not None  # narrowed by the absence of problems
    anchor = values.anchor_at
    if spec.cadence == scheduling.CADENCE_INTERVAL and anchor is None:  # pragma: no cover
        # ``ScheduleSpec`` already refuses this; kept as a defensive assertion with a real message.
        raise SubscriptionPolicyError(["anchor_at is required for an interval cadence."])
    return SubscriptionDefinition(
        subscription_key=key,
        name=name,
        description=description,
        report_kind=kind,
        project_id=project_id,
        sections=sections,
        period=period,
        cadence=spec.cadence,
        timezone=spec.timezone,
        spec=spec,
        weekdays=weekdays if spec.cadence == scheduling.CADENCE_WEEKLY else spec.weekdays,
        day_of_month=int(spec.day_of_month),
        channels=channels,
        recipient_plan=recipients,
        catch_up_policy=catch_up,
        grace_seconds=grace,
        max_catchup_hours=catchup_hours,
        max_attempts=attempts,
        retry_base_seconds=retry_base,
        retry_max_seconds=retry_max,
        anchor_at=anchor,
    )


def _is_slug(value: str) -> bool:
    if not value or len(value) > MAX_SUBSCRIPTION_KEY_LENGTH:
        return False
    return all(char.isalnum() or char in "-_." for char in value) and value[0].isalnum()


# ══════════════════════════════════════════════════════════════════════════════
# Catalogue (drives the UI, so no unreachable control is rendered)
# ══════════════════════════════════════════════════════════════════════════════
def catalogue(authority: AuthoringAuthority) -> dict[str, Any]:
    """Everything the subscription workspace needs, restricted to what this actor may actually do."""
    from app.domain import scheduling

    return {
        "report_kinds": [
            {
                "key": kind,
                "label": REPORT_KIND_LABELS[kind],
                "project_scoped": kind in PROJECT_SCOPED_KINDS,
                "manager_audience": kind in MANAGER_AUDIENCE_KINDS,
                "client_visible": kind in CLIENT_AUDIENCE_KINDS,
                "default_sections": list(DEFAULT_SECTIONS.get(kind, ())),
                "sections": [
                    name for name in SECTION_ORDER if kind in REPORT_SECTIONS.get(name, ())
                ],
                "authorable": kind in authority.allowed_kinds,
            }
            for kind in SUBSCRIBABLE_KINDS
        ],
        "cadences": list(scheduling.CADENCES),
        "window_presets": list(WINDOW_PRESETS),
        "timezones": ["UTC", "Asia/Kabul", "Asia/Dubai", "Europe/London", "Europe/Berlin", "America/New_York"],
        "channels": list(CHANNELS),
        "recipient_modes": list(RECIPIENT_MODES),
        "role_tokens": [
            {"key": token, "label": ROLE_LABELS[token]} for token in ROLE_TOKENS
        ],
        "catch_up_policies": list(scheduling.CATCH_UP_POLICIES),
        "limits": {
            "max_recipients": MAX_RECIPIENTS,
            "max_sections": MAX_SECTIONS,
            "max_name_length": MAX_NAME_LENGTH,
            "max_attempts": MAX_ATTEMPTS_CEILING,
            "max_catchup_hours": MAX_CATCHUP_HOURS,
            "min_reason_length": MIN_REASON_LENGTH,
        },
        "authority": authority.to_dict(),
        "honesty": {
            "scheduler": (
                "The platform starts no scheduler of its own. A subscription runs when an operator (or an "
                "external scheduler they own) invokes the reporting tick. If nothing invokes it, the "
                "workspace reports missed executions by name and count."
            ),
            "email": (
                "Email is attempted only when the deployment has configured a transport. Until then, an "
                "email channel is recorded as 'deferred' and is never reported as sent."
            ),
            "clients": (
                "Client portal accounts receive in-app notifications only; email is not enabled for client "
                "accounts in this release."
            ),
        },
    }


def status_label(status: str) -> str:
    return {
        STATUS_ACTIVE: "Active",
        STATUS_PAUSED: "Paused",
        STATUS_REVOKED: "Revoked",
    }.get(status, status or "Unknown")


def condition_label(*, status: str, email_configured: bool, has_email_channel: bool) -> str:
    """One sentence an operator can trust about a subscription's current real state.

    The wording distinguishes "will run" from "will be recorded as missed": a subscription can be perfectly
    configured and still never run, and conflating the two is the failure this phase exists to prevent.
    """
    if status == STATUS_REVOKED:
        return "Revoked. This subscription will never run again and cannot be resumed."
    if status == STATUS_PAUSED:
        return "Paused. Windows that fall while paused are recorded as missed, not queued."
    if has_email_channel and not email_configured:
        return (
            "Active. In-app delivery will happen when the tick runs; email is deferred because this "
            "deployment has no email transport configured."
        )
    return (
        "Active. This subscription runs only when the reporting tick is invoked; the platform starts no "
        "scheduler of its own."
    )


__all__ = [
    "ADMIN_ONLY_AUTHORING_KINDS",
    "AuthoringAuthority",
    "CLIENT_AUDIENCE_KINDS",
    "DEFAULT_WINDOW_PRESET",
    "DELIVERY_KEY_PREFIX",
    "DefinitionInput",
    "MANAGER_AUDIENCE_KINDS",
    "MAX_IDEMPOTENCY_KEY_LENGTH",
    "MAX_RECIPIENTS",
    "MIN_REASON_LENGTH",
    "PHASE22_PRESETS",
    "PLANNABLE_STATUSES",
    "PROJECT_SCOPED_KINDS",
    "ROLE_TOKENS",
    "ROLE_TOKEN_ORG_ADMINS",
    "ROLE_TOKEN_PROJECT_CLIENTS",
    "ROLE_TOKEN_PROJECT_MANAGERS",
    "ROLE_LABELS",
    "RECIPIENT_MODES",
    "RECIPIENT_MODE_EXPLICIT",
    "RECIPIENT_MODE_ROLE",
    "RecipientPlan",
    "ReportingPeriod",
    "STATUS_ACTIVE",
    "STATUS_PAUSED",
    "STATUS_REVOKED",
    "SUBSCRIPTION_STATUSES",
    "SubscriptionDefinition",
    "SubscriptionPolicyError",
    "WINDOW_PRESETS",
    "WINDOW_PRESET_CALENDAR_MONTH",
    "WINDOW_PRESET_RELATIVE",
    "authority_for",
    "build_cadence",
    "build_channel_plan",
    "build_definition",
    "build_recipient_plan",
    "build_reporting_period",
    "build_section_plan",
    "catalogue",
    "condition_label",
    "delivery_idempotency_key",
    "parse_delivery_key",
    "notification_idempotency_key",
    "require_authoring",
    "status_label",
]
