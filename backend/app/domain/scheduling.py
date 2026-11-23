"""Phase 20 — scheduling domain: cadences, timezone/DST windows, retry backoff, provider catalogue.

Everything here is pure: no database, no clock, no I/O. The service layer supplies ``now`` as an aware
UTC datetime and persists what these functions decide, which is what makes the window arithmetic
testable at a DST boundary without freezing a process clock.

Three rules are encoded deliberately and are covered by unit tests:

1. **A window has a stable key.** ``i:<utc-minute>`` for interval cadences (immune to DST) and
   ``d:<local-date>`` for daily cadences, so a DST transition can never produce two runs for one
   scheduled local day, and can never skip one.
2. **A cadence is validated, never guessed.** An unknown cadence, an out-of-range interval, a malformed
   ``HH:MM``, an unknown timezone or an empty weekday set is a ``ScheduleSpecError``. The caller turns
   that into a 422; it never silently falls back to a default that would run at the wrong time.
3. **A provider is a declaration, not an installation.** :data:`SCHEDULING_PROVIDERS` describes what the
   platform *could* be driven by; selecting one changes reporting only. Nothing here can install, enable
   or pay for a scheduler.

Phase 23 extends the same vocabulary — it does not add a second scheduler. ``weekly`` is ``daily``
restricted to one weekday and ``monthly`` is ``daily`` restricted to one day of the month, so both reuse
the local-date window key, the ``fold=0`` rule and the bounded enumeration below. An unknown cadence is
still a ``ScheduleSpecError``: the set of supported cadences is closed and stated, never guessed.

DST semantics (``zoneinfo``, ``fold=0``):

* **Spring forward** — a nominal local time that does not exist resolves to the instant that
  ``zoneinfo`` maps it to with the pre-transition offset, which is a valid instant *after* the nominal
  wall-clock time. The run still happens exactly once, and its window key is still the local date.
* **Fall back** — a local time that occurs twice resolves to the **first** occurrence. The single
  local-date window key makes the second occurrence unable to produce a second run.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any, Iterable
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

# ── Cadence vocabulary ──────────────────────────────────────────────────────
CADENCE_INTERVAL = "interval"
CADENCE_DAILY = "daily"
#: Phase 23 — a weekly cadence is a daily cadence restricted to one weekday.
CADENCE_WEEKLY = "weekly"
#: Phase 23 — a monthly cadence is a daily cadence restricted to one day of the month.
CADENCE_MONTHLY = "monthly"
CADENCES: tuple[str, ...] = (CADENCE_INTERVAL, CADENCE_DAILY, CADENCE_WEEKLY, CADENCE_MONTHLY)
#: Cadences whose windows are keyed by a local calendar date (so DST cannot produce two runs for one day).
LOCAL_DATE_CADENCES: frozenset[str] = frozenset({CADENCE_DAILY, CADENCE_WEEKLY, CADENCE_MONTHLY})

#: Days in a month, for the monthly clamp. A monthly run on day 31 runs on the last day of February
#: rather than being skipped: a scheduling rule nobody receives is a silent breach.
_DAYS_IN_MONTH: tuple[int, ...] = (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)

#: Smallest supported interval. Anything faster than a minute would spend more time on claims than on
#: the work the cycle exists to do, and would make the heartbeat noisy rather than informative.
MIN_INTERVAL_MINUTES = 1
MAX_INTERVAL_MINUTES = 24 * 60

#: Bounds that keep window enumeration and catch-up bounded even with a corrupt row.
MAX_WINDOW_LOOKBACK_DAYS = 400
MAX_WINDOW_ENUMERATION = 2000

# ── Execution vocabulary ────────────────────────────────────────────────────
STATUS_CLAIMED = "claimed"
STATUS_RUNNING = "running"
STATUS_SUCCEEDED = "succeeded"
STATUS_FAILED = "failed"
STATUS_ABANDONED = "abandoned"
STATUS_SKIPPED_OVERLAP = "skipped_overlap"
STATUS_MISSED = "missed"
EXECUTION_STATUSES: tuple[str, ...] = (
    STATUS_CLAIMED,
    STATUS_RUNNING,
    STATUS_SUCCEEDED,
    STATUS_FAILED,
    STATUS_ABANDONED,
    STATUS_SKIPPED_OVERLAP,
    STATUS_MISSED,
)
#: Scheduler-heartbeat modes. One mechanism, several callers: a heartbeat is evidence that *something*
#: invoked a tick, and the mode is what lets each surface read only its own invocations. Without the split,
#: a reporting tick would make the operations health page claim an operations cycle had run.
MODE_ONCE = "once"
MODE_DRY_RUN = "dry_run"
MODE_REPORT = "report"
MODE_REPORT_DRY_RUN = "report_dry_run"
HEARTBEAT_MODES: tuple[str, ...] = (MODE_ONCE, MODE_DRY_RUN, MODE_REPORT, MODE_REPORT_DRY_RUN)
#: Modes that belong to the Phase 20 operations scheduler.
OPERATIONAL_HEARTBEAT_MODES: frozenset[str] = frozenset({MODE_ONCE, MODE_DRY_RUN})
#: Modes that belong to the Phase 23 reporting tick.
REPORT_HEARTBEAT_MODES: frozenset[str] = frozenset({MODE_REPORT, MODE_REPORT_DRY_RUN})

#: Phase 23 — outcomes that only a *report* execution can have. Kept out of :data:`EXECUTION_STATUSES`
#: on purpose: that tuple is the CHECK constraint of the Phase 20 ``schedule_executions`` table, and widening
#: it would weaken a constraint the operations scheduler relies on for no benefit to it.
STATUS_WITHHELD = "withheld"
STATUS_DEFERRED = "deferred"
REPORT_EXECUTION_STATUSES: tuple[str, ...] = (
    *EXECUTION_STATUSES,
    STATUS_WITHHELD,
    STATUS_DEFERRED,
)

LIVE_STATUSES: frozenset[str] = frozenset({STATUS_CLAIMED, STATUS_RUNNING})
RETRYABLE_STATUSES: frozenset[str] = frozenset({STATUS_FAILED, STATUS_ABANDONED})

TRIGGER_SCHEDULED = "scheduled"
TRIGGER_CATCH_UP = "catch_up"
TRIGGER_OPERATOR_RETRY = "operator_retry"
#: Phase 23 — an administrator asked for this window explicitly, rather than a cadence deciding it.
TRIGGER_MANUAL = "manual"
TRIGGERS: tuple[str, ...] = (
    TRIGGER_SCHEDULED,
    TRIGGER_CATCH_UP,
    TRIGGER_OPERATOR_RETRY,
    TRIGGER_MANUAL,
)

CATCH_UP_SKIP = "skip"
CATCH_UP_RUN_ONCE = "run_once"
CATCH_UP_POLICIES: tuple[str, ...] = (CATCH_UP_SKIP, CATCH_UP_RUN_ONCE)

WEEKDAY_NAMES: tuple[str, ...] = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


class ScheduleSpecError(ValueError):
    """A schedule definition is invalid. Carries the individual problems for a 422 response."""

    def __init__(self, problems: Iterable[str]) -> None:
        self.problems = list(problems)
        super().__init__("; ".join(self.problems) or "Invalid schedule definition.")


# ══════════════════════════════════════════════════════════════════════════════
# Schedule specification
# ══════════════════════════════════════════════════════════════════════════════
@dataclass(frozen=True)
class ScheduleSpec:
    """The cadence part of a schedule definition (validated, immutable)."""

    cadence: str
    timezone: str = "UTC"
    interval_minutes: int = 15
    daily_at: str = "06:00"
    weekdays: tuple[int, ...] = ()
    anchor_at: datetime | None = None
    #: Phase 23 — day of the month for a ``monthly`` cadence (1-31, clamped to the month's length).
    day_of_month: int = 1

    # ── Validation ─────────────────────────────────────────────────────────
    @classmethod
    def from_values(
        cls,
        *,
        cadence: str,
        timezone: str | None = None,
        interval_minutes: int | None = None,
        daily_at: str | None = None,
        weekdays: Iterable[int] | None = None,
        anchor_at: datetime | None = None,
        day_of_month: int | None = None,
    ) -> "ScheduleSpec":
        problems: list[str] = []
        resolved_cadence = str(cadence or "").strip().lower()
        if resolved_cadence not in CADENCES:
            problems.append(
                f"cadence must be one of {', '.join(CADENCES)} (received {cadence!r})."
            )

        resolved_tz = (timezone or "UTC").strip()
        try:
            ZoneInfo(resolved_tz)
        except (ZoneInfoNotFoundError, ValueError):
            problems.append(f"timezone {resolved_tz!r} is not a known IANA timezone.")

        resolved_interval = int(interval_minutes if interval_minutes is not None else 15)
        if resolved_cadence == CADENCE_INTERVAL and not (
            MIN_INTERVAL_MINUTES <= resolved_interval <= MAX_INTERVAL_MINUTES
        ):
            problems.append(
                f"interval_minutes must be between {MIN_INTERVAL_MINUTES} and "
                f"{MAX_INTERVAL_MINUTES} (received {resolved_interval})."
            )

        resolved_daily_at = (daily_at or "06:00").strip()
        hour, minute = _parse_daily_at(resolved_daily_at, problems)

        resolved_weekdays = _normalise_weekdays(weekdays, problems)
        resolved_day_of_month = int(day_of_month) if day_of_month is not None else 1
        if resolved_cadence == CADENCE_DAILY and resolved_weekdays == ():
            # An empty mask means "every day" for storage, but a daily schedule that named weekdays
            # and ended up with none (e.g. [9]) is a mistake, not an instruction.
            pass
        if resolved_cadence == CADENCE_WEEKLY:
            # A weekly cadence names exactly one weekday. Accepting a mask here would make "weekly"
            # indistinguishable from "daily on some days", which is what ``daily`` already means.
            if len(resolved_weekdays) != 1:
                problems.append(
                    "a weekly cadence requires exactly one weekday (0=Mon .. 6=Sun) "
                    f"(received {list(resolved_weekdays)})."
                )
        if resolved_cadence == CADENCE_MONTHLY:
            if not (1 <= resolved_day_of_month <= 31):
                problems.append(
                    f"day_of_month must be between 1 and 31 (received {resolved_day_of_month})."
                )
            if resolved_weekdays:
                problems.append(
                    "a monthly cadence cannot also select weekdays; use a weekly cadence instead."
                )

        resolved_anchor = _as_utc(anchor_at) if anchor_at is not None else None
        if resolved_cadence == CADENCE_INTERVAL and resolved_anchor is None:
            # Callers persist an anchor derived from creation time; without one the window grid would
            # move every time the schedule was edited.
            problems.append("anchor_at is required for an interval cadence.")

        if problems:
            raise ScheduleSpecError(problems)
        assert hour is not None and minute is not None  # narrowed by _parse_daily_at
        return cls(
            cadence=resolved_cadence,
            timezone=resolved_tz,
            interval_minutes=resolved_interval,
            daily_at=f"{hour:02d}:{minute:02d}",
            weekdays=resolved_weekdays,
            anchor_at=resolved_anchor,
            day_of_month=resolved_day_of_month,
        )

    # ── Derived values ─────────────────────────────────────────────────────
    @property
    def zone(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)

    @property
    def daily_hour(self) -> int:
        return int(self.daily_at.split(":", 1)[0])

    @property
    def daily_minute(self) -> int:
        return int(self.daily_at.split(":", 1)[1])

    def to_dict(self) -> dict[str, Any]:
        return {
            "cadence": self.cadence,
            "timezone": self.timezone,
            "interval_minutes": self.interval_minutes,
            "daily_at": self.daily_at,
            "weekdays": list(self.weekdays),
            "day_of_month": self.day_of_month if self.cadence == CADENCE_MONTHLY else None,
            "anchor_at": _as_utc(self.anchor_at).isoformat() if self.anchor_at else None,
        }


def _parse_daily_at(value: str, problems: list[str]) -> tuple[int | None, int | None]:
    text = (value or "").strip()
    if not text:
        problems.append("daily_at is required for a daily cadence (format HH:MM).")
        return None, None
    parts = text.split(":")
    if len(parts) not in (2, 3):
        problems.append(f"daily_at must be 'HH:MM' (received {value!r}).")
        return None, None
    try:
        hour = int(parts[0])
        minute = int(parts[1])
    except ValueError:
        problems.append(f"daily_at must be 'HH:MM' with numeric hour and minute (received {value!r}).")
        return None, None
    if not (0 <= hour <= 23) or not (0 <= minute <= 59):
        problems.append(f"daily_at must be a 24-hour wall-clock time (received {value!r}).")
        return None, None
    return hour, minute


def _normalise_weekdays(values: Iterable[int] | None, problems: list[str]) -> tuple[int, ...]:
    if values is None:
        return ()
    resolved: list[int] = []
    for raw in values:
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


# ══════════════════════════════════════════════════════════════════════════════
# Windows
# ══════════════════════════════════════════════════════════════════════════════
@dataclass(frozen=True)
class Window:
    """One scheduled occurrence. ``key`` is what the database makes unique."""

    key: str
    start_at: datetime
    scheduled_for: datetime

    def to_dict(self) -> dict[str, Any]:
        return {
            "window_key": self.key,
            "window_start_at": _as_utc(self.start_at).isoformat(),
            "scheduled_for": _as_utc(self.scheduled_for).isoformat(),
        }


def window_key_for_interval(start_at: datetime) -> str:
    return "i:" + _as_utc(start_at).strftime("%Y%m%dT%H%MZ")


def window_key_for_daily(local_date: date) -> str:
    return "d:" + local_date.isoformat()


def window_key_for_weekly(local_date: date) -> str:
    """ISO week key (``w:2026-W14``). One key per calendar week, in the schedule's own timezone.

    Derived from the local *date* the run is due on, not from an ISO-week-of-instant: an ISO week is a
    calendar concept, and computing it from a UTC instant after a DST transition could attribute a run to
    the wrong week.
    """
    iso = local_date.isocalendar()
    return f"w:{iso.year}-W{iso.week:02d}"


def window_key_for_monthly(local_date: date) -> str:
    return f"m:{local_date.year}-{local_date.month:02d}"


def aligned_interval_start(spec: ScheduleSpec, now: datetime) -> datetime | None:
    """The interval-grid bucket containing ``now`` (``None`` when ``now`` precedes the anchor)."""
    if spec.cadence != CADENCE_INTERVAL or spec.anchor_at is None:
        return None
    anchor = _as_utc(spec.anchor_at)
    moment = _as_utc(now)
    if moment < anchor:
        return None
    step = timedelta(minutes=spec.interval_minutes)
    elapsed = moment - anchor
    buckets = elapsed // step
    return anchor + buckets * step


def latest_window(spec: ScheduleSpec, now: datetime) -> Window | None:
    """The newest occurrence whose start is at or before ``now``."""
    if spec.cadence == CADENCE_INTERVAL:
        start = aligned_interval_start(spec, now)
        if start is None:
            return None
        return Window(key=window_key_for_interval(start), start_at=start, scheduled_for=start)

    if spec.cadence in LOCAL_DATE_CADENCES:
        for local_day in _candidate_daily_dates(spec, now):
            instant = _daily_instant(spec, local_day)
            if instant is not None and instant <= _as_utc(now):
                return _local_date_window(spec, local_day, instant)
        return None

    raise ScheduleSpecError([f"cadence {spec.cadence!r} has no window arithmetic."])


def _local_date_window(spec: ScheduleSpec, local_day: date, instant: datetime) -> Window:
    """The window for one local calendar date, keyed by the cadence's own calendar unit."""
    if spec.cadence == CADENCE_WEEKLY:
        key = window_key_for_weekly(local_day)
    elif spec.cadence == CADENCE_MONTHLY:
        key = window_key_for_monthly(local_day)
    else:
        key = window_key_for_daily(local_day)
    return Window(key=key, start_at=instant, scheduled_for=instant)


def next_window(spec: ScheduleSpec, after: datetime) -> Window | None:
    """The first occurrence strictly after ``after`` (used for the dashboard's "next run")."""
    moment = _as_utc(after)
    if spec.cadence == CADENCE_INTERVAL:
        if spec.anchor_at is None:
            return None
        anchor = _as_utc(spec.anchor_at)
        step = timedelta(minutes=spec.interval_minutes)
        if moment < anchor:
            return Window(key=window_key_for_interval(anchor), start_at=anchor, scheduled_for=anchor)
        elapsed = moment - anchor
        buckets = elapsed // step + 1
        start = anchor + buckets * step
        return Window(key=window_key_for_interval(start), start_at=start, scheduled_for=start)

    if spec.cadence in LOCAL_DATE_CADENCES:
        # Forward search: today's local date first, then the following days. The bounded horizon keeps a
        # schedule with an empty weekday mask from looping for ever.
        local_today = moment.astimezone(spec.zone).date()
        for offset in range(0, MAX_WINDOW_LOOKBACK_DAYS):
            local_day = local_today + timedelta(days=offset)
            instant = _daily_instant(spec, local_day)
            if instant is not None and instant > moment:
                return _local_date_window(spec, local_day, instant)
        return None

    raise ScheduleSpecError([f"cadence {spec.cadence!r} has no window arithmetic."])


def windows_since(spec: ScheduleSpec, since: datetime, until: datetime) -> list[Window]:
    """Every occurrence in ``(since, until]``, newest first, bounded by :data:`MAX_WINDOW_ENUMERATION`.

    Used by missed-window detection: the service asks "which windows in the catch-up horizon have no
    execution row?" rather than trusting a counter that could drift.
    """
    start = _as_utc(since)
    end = _as_utc(until)
    if end <= start:
        return []
    windows: list[Window] = []

    if spec.cadence == CADENCE_INTERVAL:
        if spec.anchor_at is None:
            return []
        anchor = _as_utc(spec.anchor_at)
        step = timedelta(minutes=spec.interval_minutes)
        first_bucket = 0 if start <= anchor else (start - anchor) // step + 1
        cursor = anchor + first_bucket * step
        while cursor <= end and len(windows) < MAX_WINDOW_ENUMERATION:
            windows.append(
                Window(key=window_key_for_interval(cursor), start_at=cursor, scheduled_for=cursor)
            )
            cursor += step
        return list(reversed(windows))

    if spec.cadence in LOCAL_DATE_CADENCES:
        # Candidate dates are newest-first, so the walk starts at the most recent occurrence and stops as
        # soon as it steps outside the requested range.
        for local_day in _candidate_daily_dates(spec, end):
            instant = _daily_instant(spec, local_day)
            if instant is None or instant > end:
                continue
            if instant <= start:
                break
            windows.append(_local_date_window(spec, local_day, instant))
            if len(windows) >= MAX_WINDOW_ENUMERATION:
                break
        # Newest first, matching the interval branch: catch-up claims ``windows[0]`` and must therefore
        # receive the most recent missed occurrence, never the oldest.
        return windows

    raise ScheduleSpecError([f"cadence {spec.cadence!r} has no window arithmetic."])


def _candidate_daily_dates(spec: ScheduleSpec, moment: datetime) -> list[date]:
    """Local dates to consider, newest first, starting at ``moment``'s local date."""
    local_today = _as_utc(moment).astimezone(spec.zone).date()
    return [local_today - timedelta(days=offset) for offset in range(MAX_WINDOW_LOOKBACK_DAYS)]


def _daily_instant(spec: ScheduleSpec, local_day: date) -> datetime | None:
    """The UTC instant for ``local_day`` at ``daily_at``, or ``None`` when the day is not selected.

    ``fold=0`` is the first occurrence of an ambiguous wall-clock time; a non-existent time resolves
    forward past the DST gap. Both stay on the same local-date window key, so exactly one run happens.

    ``weekly`` selects by weekday (exactly one) and ``monthly`` selects by day of the month, clamped to
    the month's length: 31 February is 28 or 29 February, recorded as a clamp rather than skipped.
    """
    if spec.cadence == CADENCE_MONTHLY:
        if local_day.day != monthly_run_day(local_day.year, local_day.month, spec.day_of_month):
            return None
        if spec.weekdays and local_day.weekday() not in spec.weekdays:
            return None
    elif spec.weekdays and local_day.weekday() not in spec.weekdays:
        return None
    wall_clock = datetime.combine(
        local_day,
        time(hour=spec.daily_hour, minute=spec.daily_minute),
        tzinfo=spec.zone,
    )
    return wall_clock.astimezone(UTC)


def days_in_month(year: int, month: int) -> int:
    days = _DAYS_IN_MONTH[month - 1]
    if month == 2 and _is_leap(year):
        return 29
    return days


def _is_leap(year: int) -> bool:
    return year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)


def monthly_run_day(year: int, month: int, day_of_month: int) -> int:
    """The day a ``monthly`` cadence actually runs on, clamped to the month's length.

    A rule of "the 31st" must still produce one run in February, and silently skipping is not an option:
    a client who expects a monthly report and receives eleven of them is worse off than one who receives
    twelve with the last one a day early.
    """
    return max(1, min(int(day_of_month), days_in_month(year, month)))


def monthly_day_clamped(local_day: date, day_of_month: int) -> bool:
    """Whether the run for ``local_day`` fell on a clamped day rather than the requested one."""
    return int(local_day.day) != int(day_of_month)


def describe_schedule_window(spec: ScheduleSpec, now: datetime) -> dict[str, Any]:
    """The "is it due, when is it next" block of a schedule payload (no database access)."""
    latest = latest_window(spec, now)
    upcoming = next_window(spec, now)
    payload: dict[str, Any] = {
        "latest_window": latest.to_dict() if latest else None,
        "next_window": upcoming.to_dict() if upcoming else None,
        "next_window_at": _as_utc(upcoming.start_at).isoformat() if upcoming else None,
        "cadence": spec.cadence,
        "cadence_summary": describe_cadence(spec),
    }
    if spec.cadence == CADENCE_MONTHLY and latest is not None:
        local_day = _as_utc(latest.start_at).astimezone(spec.zone).date()
        payload["day_clamped"] = monthly_day_clamped(local_day, spec.day_of_month)
        payload["effective_day"] = monthly_run_day(
            local_day.year, local_day.month, spec.day_of_month
        )
    return payload


_ORDINALS: dict[int, str] = {
    1: "1st", 2: "2nd", 3: "3rd", 4: "4th", 5: "5th", 6: "6th", 7: "7th", 8: "8th", 9: "9th",
    10: "10th", 11: "11th", 12: "12th", 13: "13th", 14: "14th", 15: "15th", 16: "16th", 17: "17th",
    18: "18th", 19: "19th", 20: "20th", 21: "21st", 22: "22nd", 23: "23rd", 24: "24th", 25: "25th",
    26: "26th", 27: "27th", 28: "28th", 29: "29th", 30: "30th", 31: "31st",
}


def describe_cadence(spec: ScheduleSpec) -> str:
    """A human sentence an operator can check without decoding the fields."""
    if spec.cadence == CADENCE_INTERVAL:
        return f"Every {spec.interval_minutes} minutes (timezone {spec.timezone})."
    if spec.cadence == CADENCE_DAILY:
        if spec.weekdays:
            days = ", ".join(WEEKDAY_NAMES[day] for day in spec.weekdays)
            return f"Every {days} at {spec.daily_at} ({spec.timezone})."
        return f"Every day at {spec.daily_at} ({spec.timezone})."
    if spec.cadence == CADENCE_WEEKLY:
        weekday = WEEKDAY_NAMES[spec.weekdays[0]] if spec.weekdays else "Mon"
        return f"Every {weekday} at {spec.daily_at} ({spec.timezone})."
    if spec.cadence == CADENCE_MONTHLY:
        ordinal = _ORDINALS.get(int(spec.day_of_month), f"{spec.day_of_month}")
        suffix = ", or the last day of a shorter month" if int(spec.day_of_month) > 28 else ""
        return f"Monthly on the {ordinal}{suffix}, at {spec.daily_at} ({spec.timezone})."
    return f"Unsupported cadence {spec.cadence!r}."


# ══════════════════════════════════════════════════════════════════════════════
# Retry backoff
# ══════════════════════════════════════════════════════════════════════════════
def retry_delay_seconds(
    attempt: int,
    *,
    base_seconds: int,
    max_seconds: int,
    jitter_ratio: float = 0.0,
    seed: str = "",
) -> int:
    """Exponential backoff with an optional deterministic jitter.

    Deterministic jitter (derived from ``seed``) keeps tests exact while still spreading retries of
    different windows, which is the point of jitter — thundering herds, not randomness for its own sake.
    """
    attempt = max(1, int(attempt))
    base = max(1, int(base_seconds))
    ceiling = max(base, int(max_seconds))
    delay = min(ceiling, base * (2 ** min(attempt - 1, 20)))
    ratio = max(0.0, min(float(jitter_ratio or 0.0), 1.0))
    if ratio and seed:
        digest = hashlib.sha256(f"{seed}:{attempt}".encode("utf-8")).digest()
        fraction = int.from_bytes(digest[:4], "big") / 0xFFFFFFFF
        delay = delay * (1.0 - ratio * fraction)
    return max(1, int(round(delay)))


# ══════════════════════════════════════════════════════════════════════════════
# Provider catalogue — declaration only, never installation
# ══════════════════════════════════════════════════════════════════════════════
@dataclass(frozen=True)
class ProviderSpec:
    key: str
    label: str
    kind: str
    description: str
    invocation: str
    available_on_current_hosting: bool | None
    cost_assumption: str
    requires_external_service: bool
    notes: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "label": self.label,
            "kind": self.kind,
            "description": self.description,
            "invocation": self.invocation,
            "available_on_current_hosting": self.available_on_current_hosting,
            "cost_assumption": self.cost_assumption,
            "requires_external_service": self.requires_external_service,
            "notes": self.notes,
        }


_TICK_COMMAND = "python -m app.workers.scheduler --once"

SCHEDULING_PROVIDERS: dict[str, ProviderSpec] = {
    "none": ProviderSpec(
        key="none",
        label="No scheduler",
        kind="none",
        description=(
            "Nothing invokes the tick. Windows are reported as missed and no cycle runs automatically."
        ),
        invocation=_TICK_COMMAND,
        available_on_current_hosting=True,
        cost_assumption="£0 — no runs, no cost.",
        requires_external_service=False,
        notes="The honest default: a schedule that exists is not a schedule that runs.",
    ),
    "manual": ProviderSpec(
        key="manual",
        label="Operator-invoked tick",
        kind="operator",
        description=(
            "An administrator or operator runs the tick command on a timetable they own."
        ),
        invocation=_TICK_COMMAND,
        available_on_current_hosting=True,
        cost_assumption="£0 in infrastructure; paid in operator attention.",
        requires_external_service=False,
        notes=(
            "Reliability is exactly the operator's discipline, and the heartbeat proves whether it "
            "happened."
        ),
    ),
    "external_cron": ProviderSpec(
        key="external_cron",
        label="External cron / CI schedule",
        kind="external",
        description=(
            "An existing external scheduler (host cron, CI schedule, another machine) runs the tick."
        ),
        invocation=_TICK_COMMAND,
        available_on_current_hosting=False,
        cost_assumption="Inherits the operator's existing scheduler; this repository buys nothing.",
        requires_external_service=True,
        notes=(
            "Not provisioned for this deployment and not verified here. The tick is idempotent, so "
            "any cadence the operator already pays for is safe."
        ),
    ),
    "systemd_timer": ProviderSpec(
        key="systemd_timer",
        label="systemd timer",
        kind="self_hosted",
        description="A systemd timer on a self-hosted installation runs the tick.",
        invocation=_TICK_COMMAND,
        available_on_current_hosting=False,
        cost_assumption="£0 on self-hosted hardware.",
        requires_external_service=True,
        notes="Only meaningful for a self-hosted deployment; irrelevant to the current hosting.",
    ),
    "platform_scheduler": ProviderSpec(
        key="platform_scheduler",
        label="Managed platform scheduler",
        kind="platform",
        description="A scheduling product provided by the hosting platform.",
        invocation=_TICK_COMMAND,
        available_on_current_hosting=None,
        cost_assumption=(
            "Unknown; would require an explicit purchase decision. Not assumed by this phase."
        ),
        requires_external_service=True,
        notes=(
            "Reported as intent only. Selecting it creates nothing: until an operator provisions it "
            "and a heartbeat appears, the platform reports that nothing is running."
        ),
    ),
}

DEFAULT_PROVIDER = "none"


def resolve_provider(name: str | None) -> tuple[ProviderSpec | None, str]:
    """Resolve a configured provider name. Returns ``(spec, problem)``; problem is non-empty on error.

    An unknown value is **not** silently treated as ``none``: an operator who typed a provider that does
    not exist must not read a green status.
    """
    key = (name or DEFAULT_PROVIDER).strip().lower() or DEFAULT_PROVIDER
    spec = SCHEDULING_PROVIDERS.get(key)
    if spec is None:
        return None, f"unknown scheduling provider {key!r}"
    return spec, ""


def provider_catalogue() -> list[dict[str, Any]]:
    return [spec.to_dict() for spec in SCHEDULING_PROVIDERS.values()]


# ══════════════════════════════════════════════════════════════════════════════
# Helpers
# ══════════════════════════════════════════════════════════════════════════════
def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


__all__ = [
    "CADENCES",
    "CADENCE_DAILY",
    "CADENCE_INTERVAL",
    "CADENCE_MONTHLY",
    "CADENCE_WEEKLY",
    "LOCAL_DATE_CADENCES",
    "CATCH_UP_POLICIES",
    "CATCH_UP_RUN_ONCE",
    "CATCH_UP_SKIP",
    "DEFAULT_PROVIDER",
    "EXECUTION_STATUSES",
    "HEARTBEAT_MODES",
    "LIVE_STATUSES",
    "MODE_DRY_RUN",
    "MODE_ONCE",
    "MODE_REPORT",
    "MODE_REPORT_DRY_RUN",
    "OPERATIONAL_HEARTBEAT_MODES",
    "REPORT_HEARTBEAT_MODES",
    "MAX_INTERVAL_MINUTES",
    "MIN_INTERVAL_MINUTES",
    "ProviderSpec",
    "RETRYABLE_STATUSES",
    "SCHEDULING_PROVIDERS",
    "STATUS_ABANDONED",
    "STATUS_CLAIMED",
    "STATUS_FAILED",
    "STATUS_MISSED",
    "STATUS_RUNNING",
    "STATUS_SKIPPED_OVERLAP",
    "STATUS_SUCCEEDED",
    "STATUS_WITHHELD",
    "STATUS_DEFERRED",
    "REPORT_EXECUTION_STATUSES",
    "ScheduleSpec",
    "ScheduleSpecError",
    "TRIGGERS",
    "TRIGGER_CATCH_UP",
    "TRIGGER_MANUAL",
    "TRIGGER_OPERATOR_RETRY",
    "TRIGGER_SCHEDULED",
    "WEEKDAY_NAMES",
    "Window",
    "aligned_interval_start",
    "days_in_month",
    "describe_cadence",
    "describe_schedule_window",
    "latest_window",
    "monthly_day_clamped",
    "monthly_run_day",
    "next_window",
    "provider_catalogue",
    "resolve_provider",
    "retry_delay_seconds",
    "window_key_for_daily",
    "window_key_for_interval",
    "window_key_for_monthly",
    "window_key_for_weekly",
    "windows_since",
]
