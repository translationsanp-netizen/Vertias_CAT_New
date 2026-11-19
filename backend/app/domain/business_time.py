"""Phase 18 — deterministic business-time arithmetic and SLA evaluation.

This module is the *only* place where an SLA state is decided. The Phase 17 wall-clock formula is
kept bit-for-bit as one of two modes, so historical executions keep their exact numbers.

Design rules
------------
* Everything is stored and compared in UTC (timezone-aware). Local time exists only *inside* calendar
  arithmetic, and only through :mod:`zoneinfo` — never through naive ``datetime`` arithmetic.
* Every function takes an explicit ``now``; nothing reads a clock from a module global.
* A calendar is *data* (a validated :class:`CalendarDefinition`), never code. Its canonical JSON has a
  SHA-256 digest, which is what makes a published version reproducible and safe to pin.
* Business time is measured as **real elapsed seconds inside working windows**, derived by converting
  each local window boundary to a UTC instant. Daylight-saving transitions therefore need no special
  casing: a spring-forward day simply has one fewer real hour inside the same local window, and a
  fall-back day has one more.

Daylight-saving policy (documented, deliberate)
-----------------------------------------------
* Interval boundaries that fall in a **gap** (a local time that does not exist) are resolved by PEP
  495 ``fold=0`` semantics: the boundary maps to the first representable instant at/after the gap, so
  the window shrinks by exactly the missing hour rather than double-counting it.
* Interval boundaries that fall in a **repeated** hour are materialised from their **first**
  occurrence (``fold=0``). The repeated second occurrence is never counted twice.
* Both choices are deterministic across machines because :mod:`zoneinfo` uses the system/OS tz
  database, and the digest of a calendar pins the *definition*, not the tz database. A tz-database
  update can therefore legitimately change arithmetic for a *future* deadline — that is recorded as a
  known limitation rather than papered over.

Overnight intervals are rejected at validation time (see
``docs/phase18-business-calendars-and-escalations.md``): a window that would wrap midnight must be
expressed as two windows on adjacent weekdays, which keeps every window inside one local date and
makes the DST behaviour above unambiguous.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from itertools import pairwise
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.domain.workflow_definition import (
    SLA_MET,
    SLA_MISSED,
    SLA_NOT_APPLICABLE,
    SLA_ON_TRACK,
    SLA_OVERDUE,
    SLA_WARNING,
)

# ── Modes ────────────────────────────────────────────────────────────────────

SLA_MODE_WALL_CLOCK = "wall_clock"
SLA_MODE_BUSINESS_HOURS = "business_hours"
SLA_MODES: frozenset[str] = frozenset({SLA_MODE_WALL_CLOCK, SLA_MODE_BUSINESS_HOURS})

# ── Calendar shape ───────────────────────────────────────────────────────────

MINUTES_PER_DAY = 24 * 60
WEEKDAY_KEYS: tuple[int, ...] = (0, 1, 2, 3, 4, 5, 6)  # Monday = 0 … Sunday = 6
WEEKDAY_LABELS: dict[int, str] = {
    0: "Monday",
    1: "Tuesday",
    2: "Wednesday",
    3: "Thursday",
    4: "Friday",
    5: "Saturday",
    6: "Sunday",
}
#: Upper bound for forward search, so a calendar with no reachable working time fails loudly instead
#: of looping. Two years of calendar days is far beyond any supported SLA target (one year).
MAX_DEADLINE_HORIZON_DAYS = 800
MAX_INTERVALS_PER_DAY = 12
MAX_HOLIDAYS = 2000
MAX_WORKING_EXCEPTIONS = 2000
MAX_TIMEZONE_LENGTH = 64
MAX_CALENDAR_NAME = 120
MAX_HOLIDAY_NAME = 120

CALENDAR_STATE_DRAFT = "draft"
CALENDAR_STATE_PUBLISHED = "published"
CALENDAR_STATE_ARCHIVED = "archived"
CALENDAR_VERSION_STATES: frozenset[str] = frozenset(
    {CALENDAR_STATE_DRAFT, CALENDAR_STATE_PUBLISHED, CALENDAR_STATE_ARCHIVED}
)


class CalendarDefinitionError(ValueError):
    """Aggregated calendar validation failure (every problem is reported, not just the first)."""

    def __init__(self, problems: Sequence[str]) -> None:
        self.problems: list[str] = [str(problem) for problem in problems] or [
            "The calendar definition is invalid."
        ]
        super().__init__("; ".join(self.problems))

    def to_dict(self) -> dict[str, Any]:
        return {"problems": list(self.problems), "problem_count": len(self.problems)}


@dataclass(frozen=True)
class WorkingInterval:
    """Half-open local minute range ``[start_minute, end_minute)`` within one calendar date."""

    start_minute: int
    end_minute: int

    def to_dict(self) -> dict[str, int]:
        return {"start_minute": self.start_minute, "end_minute": self.end_minute}

    @property
    def minutes(self) -> int:
        return self.end_minute - self.start_minute


@dataclass(frozen=True)
class CalendarDefinition:
    """A validated, immutable business calendar definition.

    ``weekday_intervals`` maps Monday=0 … Sunday=6 to the local working windows for that weekday.
    ``holidays`` are full non-working dates. ``working_exceptions`` add (or replace) working windows
    on a specific date, including dates that would otherwise be a weekend or a holiday.
    """

    timezone: str
    weekday_intervals: Mapping[int, tuple[WorkingInterval, ...]] = field(default_factory=dict)
    holidays: tuple[date, ...] = ()
    working_exceptions: Mapping[date, tuple[WorkingInterval, ...]] = field(default_factory=dict)

    # ── serialisation ───────────────────────────────────────────────────────

    def to_dict(self) -> dict[str, Any]:
        return {
            "timezone": self.timezone,
            "weekdays": {
                str(day): [interval.to_dict() for interval in self.weekday_intervals.get(day, ())]
                for day in WEEKDAY_KEYS
            },
            "holidays": [day.isoformat() for day in sorted(self.holidays)],
            "working_exceptions": {
                day.isoformat(): [interval.to_dict() for interval in intervals]
                for day, intervals in sorted(self.working_exceptions.items())
            },
        }

    def canonical_json(self) -> list[dict[str, Any]]:
        """A JSON-safe payload with numbers as numbers (what gets hashed and stored)."""
        return [
            {
                "timezone": self.timezone,
                "weekdays": {
                    str(day): [
                        [interval.start_minute, interval.end_minute]
                        for interval in self.weekday_intervals.get(day, ())
                    ]
                    for day in WEEKDAY_KEYS
                },
                "holidays": [day.isoformat() for day in sorted(self.holidays)],
                "working_exceptions": [
                    [day.isoformat(), [[iv.start_minute, iv.end_minute] for iv in intervals]]
                    for day, intervals in sorted(self.working_exceptions.items())
                ],
            }
        ]

    def sha256(self) -> str:
        payload = json.dumps(
            canonical_calendar_payload(self),
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        ).encode("utf-8")
        return hashlib.sha256(payload).hexdigest()

    # ── parsing / validation ────────────────────────────────────────────────

    @classmethod
    def from_payload(cls, payload: Any) -> CalendarDefinition:
        """Parse and validate a stored/serialised definition. Raises :class:`CalendarDefinitionError`."""
        problems: list[str] = []
        if not isinstance(payload, Mapping):
            raise CalendarDefinitionError(["The calendar definition must be a JSON object."])

        timezone = str(payload.get("timezone") or "").strip()
        if not timezone:
            problems.append("timezone is required (an IANA identifier such as Asia/Kabul).")
        elif len(timezone) > MAX_TIMEZONE_LENGTH:
            problems.append(f"timezone must be at most {MAX_TIMEZONE_LENGTH} characters.")
        elif not _is_valid_timezone(timezone):
            problems.append(
                f"timezone {timezone!r} is not a known IANA timezone identifier "
                "(for example Asia/Kabul or Europe/London)."
            )

        weekday_intervals: dict[int, tuple[WorkingInterval, ...]] = {}
        raw_weekdays = payload.get("weekdays") or {}
        if not isinstance(raw_weekdays, Mapping):
            problems.append("weekdays must be an object keyed by 0 (Monday) to 6 (Sunday).")
            raw_weekdays = {}
        for raw_day, raw_intervals in raw_weekdays.items():
            day = _coerce_weekday(raw_day, problems)
            if day is None:
                continue
            intervals = _parse_intervals(raw_intervals, f"{WEEKDAY_LABELS[day]}", problems)
            if intervals:
                weekday_intervals[day] = intervals

        holidays: list[date] = []
        raw_holidays = payload.get("holidays") or []
        if not isinstance(raw_holidays, Sequence) or isinstance(raw_holidays, (str, bytes)):
            problems.append("holidays must be a list of ISO dates.")
            raw_holidays = []
        if len(raw_holidays) > MAX_HOLIDAYS:
            problems.append(f"At most {MAX_HOLIDAYS} holidays may be declared.")
        seen_holidays: set[date] = set()
        for raw in raw_holidays:
            parsed = _parse_date(raw, "holiday", problems)
            if parsed is None:
                continue
            if parsed in seen_holidays:
                problems.append(f"Holiday {parsed.isoformat()} is declared more than once.")
                continue
            seen_holidays.add(parsed)
            holidays.append(parsed)

        working_exceptions: dict[date, tuple[WorkingInterval, ...]] = {}
        raw_exceptions = payload.get("working_exceptions") or {}
        if isinstance(raw_exceptions, Mapping):
            items: Iterable[tuple[Any, Any]] = raw_exceptions.items()
        elif isinstance(raw_exceptions, Sequence) and not isinstance(raw_exceptions, (str, bytes)):
            items = [
                (entry[0], entry[1])
                for entry in raw_exceptions
                if isinstance(entry, Sequence) and len(entry) == 2
            ]
            if len(list(raw_exceptions)) != len(list(items)):
                problems.append(
                    "working_exceptions must be an object, or a list of [date, intervals] pairs."
                )
        else:
            items = []
            problems.append("working_exceptions must be an object keyed by ISO date.")
        if len(working_exceptions) > MAX_WORKING_EXCEPTIONS:
            problems.append(f"At most {MAX_WORKING_EXCEPTIONS} working exceptions may be declared.")
        for raw_day, raw_intervals in items:
            parsed_day = _parse_date(raw_day, "working exception", problems)
            if parsed_day is None:
                continue
            if parsed_day in seen_holidays:
                problems.append(
                    f"{parsed_day.isoformat()} is declared as both a holiday and a working exception."
                )
                continue
            if parsed_day in working_exceptions:
                problems.append(
                    f"Working exception {parsed_day.isoformat()} is declared more than once."
                )
                continue
            intervals = _parse_intervals(
                raw_intervals, f"working exception {parsed_day.isoformat()}", problems
            )
            if not intervals:
                problems.append(
                    f"Working exception {parsed_day.isoformat()} must declare at least one interval."
                )
                continue
            working_exceptions[parsed_day] = intervals

        if not any(weekday_intervals.get(day) for day in WEEKDAY_KEYS) and not working_exceptions:
            problems.append(
                "The calendar declares no working time: at least one weekday interval or working "
                "exception is required, otherwise no deadline could ever be reached."
            )
            problems.append(
                "Add at least one working interval, for example Monday 09:00-17:00."
            )

        if problems:
            raise CalendarDefinitionError(problems)
        return cls(
            timezone=timezone,
            weekday_intervals=weekday_intervals,
            holidays=tuple(sorted(holidays)),
            working_exceptions=working_exceptions,
        )

    # ── introspection used by the API/UI ────────────────────────────────────

    def weekly_working_minutes(self) -> int:
        return sum(
            sum(interval.minutes for interval in self.weekday_intervals.get(day, ()))
            for day in WEEKDAY_KEYS
        )

    def describe(self) -> dict[str, Any]:
        return {
            "timezone": self.timezone,
            "weekly_working_minutes": self.weekly_working_minutes(),
            "working_weekdays": [
                WEEKDAY_LABELS[day]
                for day in WEEKDAY_KEYS
                if self.weekday_intervals.get(day)
            ],
            "holiday_count": len(self.holidays),
            "working_exception_count": len(self.working_exceptions),
        }


def canonical_calendar_payload(definition: CalendarDefinition) -> dict[str, Any]:
    """Stable JSON shape used for storage and hashing (numbers stay numbers)."""
    return {
        "timezone": definition.timezone,
        "weekdays": {
            str(day): [
                [interval.start_minute, interval.end_minute]
                for interval in definition.weekday_intervals.get(day, ())
            ]
            for day in WEEKDAY_KEYS
        },
        "holidays": [day.isoformat() for day in sorted(definition.holidays)],
        "working_exceptions": {
            day.isoformat(): [
                [interval.start_minute, interval.end_minute]
                for interval in intervals
            ]
            for day, intervals in sorted(definition.working_exceptions.items())
        },
    }


def calendar_sha256(definition: CalendarDefinition) -> str:
    payload = json.dumps(
        canonical_calendar_payload(definition),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _is_valid_timezone(value: str) -> bool:
    if not value or value.strip() != value:
        return False
    if value.startswith(("+", "-")) or "/" not in value and value.upper() in {"UTC", "GMT"}:
        # "UTC"/"GMT" are accepted; raw offsets are not (they cannot express DST rules).
        return value.upper() in {"UTC", "GMT"}
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError):
        return False
    return True


def _coerce_weekday(raw: Any, problems: list[str]) -> int | None:
    try:
        day = int(str(raw).strip())
    except (TypeError, ValueError):
        problems.append(f"Weekday key {raw!r} is not an integer between 0 and 6.")
        return None
    if day not in WEEKDAY_KEYS:
        problems.append(f"Weekday key {raw!r} is out of range; expected 0 (Monday) to 6 (Sunday).")
        return None
    return day


def _parse_intervals(raw: Any, label: str, problems: list[str]) -> tuple[WorkingInterval, ...]:
    if raw is None:
        return ()
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)):
        problems.append(f"{label}: working intervals must be a list.")
        return ()
    if len(raw) > MAX_INTERVALS_PER_DAY:
        problems.append(f"{label}: at most {MAX_INTERVALS_PER_DAY} intervals per day are supported.")
    intervals: list[WorkingInterval] = []
    for entry in raw:
        if isinstance(entry, Mapping):
            start_raw, end_raw = entry.get("start_minute"), entry.get("end_minute")
        elif isinstance(entry, Sequence) and not isinstance(entry, (str, bytes)) and len(entry) == 2:
            start_raw, end_raw = entry[0], entry[1]
        else:
            problems.append(
                f"{label}: an interval must be [start_minute, end_minute] "
                "(minutes from local midnight)."
            )
            continue
        try:
            start = int(start_raw)
            end = int(end_raw)
        except (TypeError, ValueError):
            problems.append(f"{label}: interval bounds must be whole minutes from local midnight.")
            continue
        if not (0 <= start < MINUTES_PER_DAY) or not (0 <= end <= MINUTES_PER_DAY):
            problems.append(
                f"{label}: interval {start}-{end} is outside 0-{MINUTES_PER_DAY} minutes "
                "(local midnight to midnight)."
            )
            continue
        if end <= start:
            problems.append(
                f"{label}: interval {start}-{end} does not end after it starts. "
                "Overnight intervals that wrap midnight are not supported; declare "
                f"{start//60:02d}:{start%60:02d}-24:00 on this weekday and "
                f"00:00-{end//60:02d}:{end%60:02d} on the following weekday instead."
            )
            continue
        intervals.append(WorkingInterval(start_minute=start, end_minute=end))
    ordered = sorted(intervals, key=lambda item: (item.start_minute, item.end_minute))
    for previous, current in pairwise(ordered):
        if current.start_minute < previous.end_minute:
            problems.append(
                f"{label}: intervals {previous.start_minute}-{previous.end_minute} and "
                f"{current.start_minute}-{current.end_minute} overlap."
            )
    return tuple(ordered)


def _parse_date(raw: Any, label: str, problems: list[str]) -> date | None:
    if isinstance(raw, date) and not isinstance(raw, datetime):
        return raw
    text = str(raw or "").strip()
    if not text:
        problems.append(f"A {label} date is empty.")
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        problems.append(f"{label} date {text!r} is not a valid ISO date (YYYY-MM-DD).")
        return None


# ── Business-time arithmetic ─────────────────────────────────────────────────


def _zone(definition: CalendarDefinition) -> ZoneInfo:
    return ZoneInfo(definition.timezone)


def _local_midnight(day: date, zone: ZoneInfo) -> datetime:
    return datetime.combine(day, time(0, 0), tzinfo=zone)


def _interval_bounds(day: date, interval: WorkingInterval, zone: ZoneInfo) -> tuple[datetime, datetime]:
    """The UTC instants of one local interval on one local date (PEP 495 ``fold=0``)."""
    start_local = datetime.combine(
        day, time(interval.start_minute // 60, interval.start_minute % 60), tzinfo=zone
    )
    if interval.end_minute >= MINUTES_PER_DAY:
        end_local = _local_midnight(day + timedelta(days=1), zone)
    else:
        end_local = datetime.combine(
            day, time(interval.end_minute // 60, interval.end_minute % 60), tzinfo=zone
        )
    return start_local.astimezone(UTC), end_local.astimezone(UTC)


def working_windows_for_date(
    definition: CalendarDefinition, day: date
) -> list[tuple[datetime, datetime]]:
    """Working windows (UTC instants) for one local calendar date.

    Holidays win over weekday rules; a declared working exception replaces them entirely.
    """
    zone = _zone(definition)
    if day in set(definition.holidays):
        return []
    exception = definition.working_exceptions.get(day)
    if exception is not None:
        intervals: Sequence[WorkingInterval] = exception
    else:
        intervals = definition.weekday_intervals.get(day.weekday(), ())
    windows: list[tuple[datetime, datetime]] = []
    for interval in intervals:
        start_utc, end_utc = _interval_bounds(day, interval, zone)
        if end_utc > start_utc:
            windows.append((start_utc, end_utc))
    return windows


def business_seconds_between(
    definition: CalendarDefinition, start: datetime | None, end: datetime | None
) -> float:
    """Real elapsed seconds that fall inside the calendar's working windows."""
    if start is None or end is None:
        return 0.0
    start_utc = _as_utc(start)
    end_utc = _as_utc(end)
    if end_utc <= start_utc:
        return 0.0
    zone = _zone(definition)
    first_day = start_utc.astimezone(zone).date() - timedelta(days=1)
    last_day = end_utc.astimezone(zone).date() + timedelta(days=1)
    total = 0.0
    day = first_day
    while day <= last_day:
        for window_start, window_end in working_windows_for_date(definition, day):
            lower = max(window_start, start_utc)
            upper = min(window_end, end_utc)
            if upper > lower:
                total += (upper - lower).total_seconds()
        day += timedelta(days=1)
    return total


def business_minutes_between(
    definition: CalendarDefinition, start: datetime | None, end: datetime | None
) -> float:
    return business_seconds_between(definition, start, end) / 60.0


def add_business_minutes(
    definition: CalendarDefinition, start: datetime, minutes: float
) -> datetime | None:
    """The UTC instant at which ``minutes`` of business time have elapsed after ``start``.

    Returns ``None`` when the horizon is exhausted (a calendar with no reachable working time), so a
    caller can report an explicit refusal instead of inventing a deadline.
    """
    if minutes <= 0:
        return _as_utc(start)
    cursor = _as_utc(start)
    remaining = float(minutes) * 60.0
    zone = _zone(definition)
    day = cursor.astimezone(zone).date() - timedelta(days=1)
    for _ in range(MAX_DEADLINE_HORIZON_DAYS):
        for window_start, window_end in working_windows_for_date(definition, day):
            if window_end <= cursor:
                continue
            lower = max(window_start, cursor)
            available = (window_end - lower).total_seconds()
            if available >= remaining:
                return lower + timedelta(seconds=remaining)
            remaining -= available
        day += timedelta(days=1)
    return None


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


# ── SLA evaluation ──────────────────────────────────────────────────────────


@dataclass(frozen=True)
class SlaInputs:
    """Everything needed to decide one stage attempt's SLA state — all of it snapshotted."""

    entered_at: datetime | None
    completed_at: datetime | None
    target_minutes: int | None
    warning_pct: int
    paused_seconds: int
    now: datetime
    mode: str = SLA_MODE_WALL_CLOCK
    due_at: datetime | None = None
    calendar: CalendarDefinition | None = None
    calendar_id: str | None = None
    calendar_version_id: str | None = None
    calendar_sha256: str | None = None


def _wall_clock_state(
    *, entered_at: datetime | None, completed_at: datetime | None, target_minutes: int | None,
    warning_pct: int, paused_seconds: int, now: datetime,
) -> tuple[str, float]:
    """The Phase 17 formula, unchanged. Returns ``(state, elapsed_seconds)``."""
    if target_minutes is None or entered_at is None:
        return SLA_NOT_APPLICABLE, 0.0
    effective_end = completed_at or now
    elapsed_seconds = max(0.0, (effective_end - entered_at).total_seconds() - paused_seconds)
    budget_seconds = float(target_minutes) * 60.0
    if completed_at is not None:
        return (SLA_MET if elapsed_seconds <= budget_seconds else SLA_MISSED), elapsed_seconds
    if elapsed_seconds >= budget_seconds:
        return SLA_OVERDUE, elapsed_seconds
    if budget_seconds > 0 and (elapsed_seconds / budget_seconds) * 100.0 >= warning_pct:
        return SLA_WARNING, elapsed_seconds
    return SLA_ON_TRACK, elapsed_seconds


def evaluate_sla(inputs: SlaInputs) -> dict[str, Any]:
    """One explainable SLA evaluation. Pure: same inputs ⇒ same output, on any machine."""
    now = _as_utc(inputs.now)
    entered_at = _as_utc(inputs.entered_at) if inputs.entered_at is not None else None
    completed_at = _as_utc(inputs.completed_at) if inputs.completed_at is not None else None
    mode = inputs.mode if inputs.mode in SLA_MODES else SLA_MODE_WALL_CLOCK
    degrade_reason: str | None = None
    if mode == SLA_MODE_BUSINESS_HOURS and inputs.calendar is None:
        # Never silently pretend business hours were applied. The snapshotted due date is still
        # authoritative, so the state stays meaningful while the degradation is reported.
        degrade_reason = "calendar_version_unavailable"
        if inputs.due_at is None and inputs.target_minutes is None:
            mode = SLA_MODE_WALL_CLOCK
            degrade_reason = None

    calendar_meta: dict[str, Any] | None = None
    if inputs.calendar is not None:
        calendar_meta = {
            "id": inputs.calendar_id,
            "version_id": inputs.calendar_version_id,
            "definition_sha256": inputs.calendar_sha256 or calendar_sha256(inputs.calendar),
            "timezone": inputs.calendar.timezone,
        }
    elif inputs.calendar_id or inputs.calendar_version_id:
        calendar_meta = {
            "id": inputs.calendar_id,
            "version_id": inputs.calendar_version_id,
            "definition_sha256": inputs.calendar_sha256,
            "timezone": None,
        }

    base: dict[str, Any] = {
        "mode": mode,
        "requested_mode": inputs.mode,
        "degraded": degrade_reason is not None,
        "degraded_reason": degrade_reason,
        "target_minutes": inputs.target_minutes,
        "warning_pct": inputs.warning_pct,
        "paused_adjustment_seconds": int(inputs.paused_seconds or 0),
        "paused_adjustment_mode": "wall_clock_seconds",
        "calendar": calendar_meta,
        "evaluated_at": now.isoformat(),
    }

    if inputs.target_minutes is None or entered_at is None:
        base.update(
            {
                "state": SLA_NOT_APPLICABLE,
                "elapsed_seconds": 0,
                "elapsed_business_minutes": 0.0,
                "remaining_business_minutes": None,
                "budget_business_minutes": None,
                "overdue_business_minutes": 0.0,
                "due_at": _iso(inputs.due_at),
                "warning_at": None,
                "explain": "The stage has no SLA target or has not been entered yet.",
            }
        )
        return base

    budget_seconds = float(inputs.target_minutes) * 60.0

    if mode == SLA_MODE_BUSINESS_HOURS and inputs.calendar is not None:
        calendar = inputs.calendar
        effective_end = completed_at or now
        gross_business_seconds = business_seconds_between(calendar, entered_at, effective_end)
        elapsed_seconds = max(0.0, gross_business_seconds - float(inputs.paused_seconds or 0))
        due_at = add_business_minutes(calendar, entered_at, inputs.target_minutes)
        if due_at is not None:
            due_at = due_at + timedelta(seconds=int(inputs.paused_seconds or 0))
        else:
            due_at = inputs.due_at
            degrade_reason = "deadline_horizon_exhausted"
        warning_at = add_business_minutes(
            calendar, entered_at, inputs.target_minutes * (inputs.warning_pct / 100.0)
        )
        if warning_at is not None:
            warning_at = warning_at + timedelta(seconds=int(inputs.paused_seconds or 0))
        if completed_at is not None:
            state = SLA_MET if elapsed_seconds <= budget_seconds else SLA_MISSED
        elif elapsed_seconds >= budget_seconds:
            state = SLA_OVERDUE
        elif budget_seconds > 0 and (elapsed_seconds / budget_seconds) * 100.0 >= inputs.warning_pct:
            state = SLA_WARNING
        else:
            state = SLA_ON_TRACK
        remaining_business_minutes = max(0.0, (budget_seconds - elapsed_seconds) / 60.0)
        overdue_business_minutes = max(0.0, (elapsed_seconds - budget_seconds) / 60.0)
        elapsed_business_minutes = elapsed_seconds / 60.0
        wall_elapsed = max(
            0.0, (effective_end - entered_at).total_seconds() - float(inputs.paused_seconds or 0)
        )
        base.update(
            {
                "state": state,
                "degraded": degrade_reason is not None,
                "degraded_reason": degrade_reason,
                "elapsed_seconds": int(wall_elapsed),
                "elapsed_business_minutes": round(elapsed_business_minutes, 3),
                "remaining_business_minutes": round(remaining_business_minutes, 3),
                "budget_business_minutes": round(budget_seconds / 60.0, 3),
                "overdue_business_minutes": round(overdue_business_minutes, 3),
                "due_at": _iso(due_at),
                "warning_at": _iso(warning_at),
                "explain": (
                    f"{round(elapsed_business_minutes, 1)} of {inputs.target_minutes} business "
                    f"minutes used in calendar {calendar.timezone}"
                    f" (paused {int(inputs.paused_seconds or 0)}s credited)."
                ),
            }
        )
        return base

    # ── wall clock (Phase 17 behaviour, including the degraded business-hours fallback) ──
    if mode == SLA_MODE_BUSINESS_HOURS and inputs.due_at is not None:
        effective_end = completed_at or now
        if completed_at is not None:
            state = SLA_MET if completed_at <= inputs.due_at else SLA_MISSED
        else:
            state = SLA_OVERDUE if now > inputs.due_at else (
                SLA_WARNING
                if inputs.due_at - now
                <= timedelta(seconds=budget_seconds * (100 - inputs.warning_pct) / 100.0)
                else SLA_ON_TRACK
            )
        wall_elapsed = max(
            0.0, (effective_end - entered_at).total_seconds() - float(inputs.paused_seconds or 0)
        )
    else:
        state, wall_elapsed = _wall_clock_state(
            entered_at=entered_at,
            completed_at=completed_at,
            target_minutes=inputs.target_minutes,
            warning_pct=inputs.warning_pct,
            paused_seconds=int(inputs.paused_seconds or 0),
            now=now,
        )
    due = inputs.due_at or (
        entered_at
        + timedelta(minutes=inputs.target_minutes)
        + timedelta(seconds=int(inputs.paused_seconds or 0))
    )
    warning_at = entered_at + timedelta(
        minutes=inputs.target_minutes * (inputs.warning_pct / 100.0)
    ) + timedelta(seconds=int(inputs.paused_seconds or 0))
    base.update(
        {
            "state": state,
            "elapsed_seconds": int(wall_elapsed),
            "elapsed_business_minutes": round(wall_elapsed / 60.0, 3),
            "remaining_business_minutes": round(
                max(0.0, (budget_seconds - wall_elapsed) / 60.0), 3
            ),
            "budget_business_minutes": round(budget_seconds / 60.0, 3),
            "overdue_business_minutes": round(
                max(0.0, (wall_elapsed - budget_seconds) / 60.0), 3
            ),
            "due_at": _iso(due),
            "warning_at": _iso(warning_at),
            "explain": (
                f"{round(wall_elapsed / 60.0, 1)} of {inputs.target_minutes} wall-clock minutes "
                f"used (paused {int(inputs.paused_seconds or 0)}s credited)."
            ),
        }
    )
    return base


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    return _as_utc(value).isoformat()


__all__ = [
    "CALENDAR_STATE_ARCHIVED",
    "CALENDAR_STATE_DRAFT",
    "CALENDAR_STATE_PUBLISHED",
    "CALENDAR_VERSION_STATES",
    "MAX_DEADLINE_HORIZON_DAYS",
    "MINUTES_PER_DAY",
    "SLA_MODES",
    "SLA_MODE_BUSINESS_HOURS",
    "SLA_MODE_WALL_CLOCK",
    "WEEKDAY_KEYS",
    "WEEKDAY_LABELS",
    "CalendarDefinition",
    "CalendarDefinitionError",
    "SlaInputs",
    "WorkingInterval",
    "add_business_minutes",
    "business_minutes_between",
    "business_seconds_between",
    "calendar_sha256",
    "canonical_calendar_payload",
    "evaluate_sla",
    "working_windows_for_date",
]
