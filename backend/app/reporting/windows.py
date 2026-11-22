"""Time windows: one place where "last 30 days" becomes an exact, reproducible interval.

Every report answers a question about a period, and the period is the thing most likely to be quietly
wrong. Three rules therefore apply everywhere in Phase 22, and they are enforced here rather than left to
each aggregation:

1. **Half-open intervals.** A window is ``[start, end)``. A delivery at exactly ``end`` belongs to the next
   window, so two consecutive windows tile the timeline with no double-counted event and no gap.
2. **Calendar days in a named zone.** A ``start_date``/``end_date`` pair is interpreted as *local* calendar
   days in the requested timezone and converted to UTC instants. "The last day of the month" is a different
   instant in ``Asia/Kabul`` than in ``UTC``, and a report that silently used the server's zone would be
   wrong for exactly the organisation that asked for it. DST is handled by :mod:`zoneinfo`; no naive
   arithmetic and no fixed offsets.
3. **Bounded.** A window may not exceed :data:`MAX_WINDOW_DAYS`, because an unbounded window is an
   unbounded table scan dressed up as a filter.

The resolved window is stored on every snapshot as both the raw request and the resolved UTC instants, so
re-running a stored report later reproduces the same period even if "last 30 days" has moved on.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

#: Default window when a caller supplies nothing: the last 30 local days (inclusive of today).
DEFAULT_WINDOW_DAYS = 30

#: Hard ceiling on a window. Two years is far beyond any real reporting period and still bounded.
MAX_WINDOW_DAYS = 731

#: Presets the API and the frontend both understand. ``custom`` requires explicit dates.
WINDOW_PRESETS: tuple[str, ...] = (
    "last_7_days",
    "last_30_days",
    "last_90_days",
    "month_to_date",
    "quarter_to_date",
    "year_to_date",
    "custom",
)

DEFAULT_TIMEZONE = "UTC"

_PRESET_DAYS = {"last_7_days": 7, "last_30_days": 30, "last_90_days": 90}


class WindowError(ValueError):
    """A window request that cannot be resolved. The message is safe to show a caller."""


@dataclass(frozen=True)
class ResolvedWindow:
    """A validated, half-open UTC interval plus the request that produced it."""

    #: Inclusive UTC instant.
    start: datetime
    #: Exclusive UTC instant.
    end: datetime
    preset: str
    timezone: str
    #: Local calendar dates, as the caller asked for them (or as derived from the preset).
    start_date: date
    end_date: date

    @property
    def days(self) -> int:
        return (self.end_date - self.start_date).days + 1

    def contains(self, moment: datetime | None) -> bool:
        """Half-open membership test; ``None`` is never inside a window (an unknown time is not "on time")."""
        if moment is None:
            return False
        if moment.tzinfo is None:
            # A naive stored timestamp is UTC by construction in this platform (``ensure_utc`` defines the
            # same rule); we normalise here rather than guess a local zone.
            moment = moment.replace(tzinfo=timezone.utc)
        return self.start <= moment < self.end

    def as_payload(self) -> dict[str, object]:
        return {
            "preset": self.preset,
            "timezone": self.timezone,
            "start": self.start.isoformat(),
            "end": self.end.isoformat(),
            "start_date": self.start_date.isoformat(),
            "end_date": self.end_date.isoformat(),
            "days": self.days,
            "interval": "half_open",
        }


def _zone(name: str | None) -> ZoneInfo:
    candidate = (name or DEFAULT_TIMEZONE).strip() or DEFAULT_TIMEZONE
    try:
        return ZoneInfo(candidate)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise WindowError(
            f"Unknown timezone '{candidate}'. Use an IANA name such as 'Asia/Kabul' or 'UTC'."
        ) from exc


def _coerce_date(value: date | datetime | str | None, label: str) -> date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text[:10])
    except ValueError as exc:
        raise WindowError(f"'{label}' must be an ISO date (YYYY-MM-DD); got '{text}'.") from exc


def resolve_window(
    *,
    preset: str | None = None,
    start_date: date | datetime | str | None = None,
    end_date: date | datetime | str | None = None,
    timezone_name: str | None = None,
    today: date | None = None,
) -> ResolvedWindow:
    """Resolve a requested period into a half-open UTC interval.

    ``today`` exists so tests (and a snapshot rebuild) can pin "now" instead of depending on the wall clock.
    """
    zone = _zone(timezone_name)
    zone_name = (timezone_name or DEFAULT_TIMEZONE).strip() or DEFAULT_TIMEZONE
    chosen = (preset or "").strip() or None
    if chosen is not None and chosen not in WINDOW_PRESETS:
        raise WindowError(
            f"Unknown window preset '{chosen}'. Allowed: {', '.join(WINDOW_PRESETS)}."
        )

    today_local = today or datetime.now(zone).date()

    explicit_start = _coerce_date(start_date, "start_date")
    explicit_end = _coerce_date(end_date, "end_date")

    if chosen == "custom" or (chosen is None and (explicit_start or explicit_end)):
        if explicit_start is None or explicit_end is None:
            raise WindowError("A custom window needs both 'start_date' and 'end_date'.")
        chosen = "custom"
        first, last = explicit_start, explicit_end
    elif chosen in _PRESET_DAYS:
        # "Last 7 days" includes today, so it spans 7 calendar days ending today inclusive.
        last = explicit_end or today_local
        first = last - timedelta(days=_PRESET_DAYS[chosen] - 1)
    elif chosen == "month_to_date":
        last = explicit_end or today_local
        first = last.replace(day=1)
    elif chosen == "quarter_to_date":
        last = explicit_end or today_local
        first = last.replace(month=((last.month - 1) // 3) * 3 + 1, day=1)
    elif chosen == "year_to_date":
        last = explicit_end or today_local
        first = last.replace(month=1, day=1)
    else:
        last = explicit_end or today_local
        first = explicit_start or (last - timedelta(days=DEFAULT_WINDOW_DAYS - 1))
        chosen = "custom" if explicit_start or explicit_end else "last_30_days"

    if last < first:
        raise WindowError(
            f"'end_date' ({last.isoformat()}) is before 'start_date' ({first.isoformat()})."
        )
    span = (last - first).days + 1
    if span > MAX_WINDOW_DAYS:
        raise WindowError(
            f"The requested window spans {span} days; the maximum is {MAX_WINDOW_DAYS}. "
            "Narrow the period or run two reports."
        )

    try:
        start_local = datetime.combine(first, time.min, tzinfo=zone)
        end_local = datetime.combine(last + timedelta(days=1), time.min, tzinfo=zone)
    except (OverflowError, ValueError) as exc:  # pragma: no cover - defensive
        raise WindowError(f"The window {first}..{last} cannot be resolved in {zone_name}.") from exc

    return ResolvedWindow(
        start=start_local.astimezone(timezone.utc),
        end=end_local.astimezone(timezone.utc),
        preset=chosen,
        timezone=zone_name,
        start_date=first,
        end_date=last,
    )


__all__ = [
    "DEFAULT_TIMEZONE",
    "DEFAULT_WINDOW_DAYS",
    "MAX_WINDOW_DAYS",
    "WINDOW_PRESETS",
    "ResolvedWindow",
    "WindowError",
    "resolve_window",
]
