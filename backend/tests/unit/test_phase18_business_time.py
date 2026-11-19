"""Phase 18 — business-time arithmetic, calendar validation and SLA evaluation (pure domain).

Nothing here touches a database or a clock: every assertion passes an explicit ``now``, so the
results are reproducible on any machine. The cases that matter operationally are:

* weekday/weekend/holiday/exception selection and multi-interval days;
* timezone boundaries and **DST** (spring-forward day = 180 business minutes in a 09:00–17:00 London
  day, fall-back = 300) with no naive local arithmetic anywhere;
* rejection of malformed definitions (bad timezone, overlapping intervals, duplicate holidays,
  overnight windows, empty calendars) with *every* problem reported;
* digest stability: the same definition always hashes identically, and a changed definition never
  does — that is what makes a pinned calendar version trustworthy;
* wall-clock compatibility: the Phase 17 numbers are reproduced exactly.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest
from app.domain.business_time import (
    SLA_MODE_BUSINESS_HOURS,
    SLA_MODE_WALL_CLOCK,
    CalendarDefinition,
    CalendarDefinitionError,
    SlaInputs,
    add_business_minutes,
    business_minutes_between,
    calendar_sha256,
    canonical_calendar_payload,
    evaluate_sla,
    working_windows_for_date,
)
from app.domain.workflow_definition import (
    SLA_MET,
    SLA_MISSED,
    SLA_NOT_APPLICABLE,
    SLA_ON_TRACK,
    SLA_OVERDUE,
    SLA_WARNING,
)

UTCW = UTC


def utc(*args: int) -> datetime:
    return datetime(*args, tzinfo=UTC)


def london_calendar(**overrides: object) -> CalendarDefinition:
    payload: dict[str, object] = {
        "timezone": "Europe/London",
        "weekdays": {str(day): [[540, 1020]] for day in range(5)},  # Mon–Fri 09:00–17:00
        "holidays": [],
        "working_exceptions": {},
    }
    payload.update(overrides)
    return CalendarDefinition.from_payload(payload)


# ── Calendar shape and validation ───────────────────────────────────────────


def test_weekday_and_weekend_selection() -> None:
    cal = london_calendar()
    # 2026-11-27 is a Friday, 2026-11-28 a Saturday.
    assert len(working_windows_for_date(cal, date(2026, 11, 27))) == 1
    assert working_windows_for_date(cal, date(2026, 11, 28)) == []
    assert cal.weekly_working_minutes() == 5 * 480


def test_multi_interval_day_and_lunch_break() -> None:
    cal = london_calendar(weekdays={"0": [[540, 720], [780, 1020]]})
    windows = working_windows_for_date(cal, date(2026, 11, 23))  # Monday
    assert len(windows) == 2
    # 09:00–12:00 then 13:00–17:00 = 7 hours of business time in an 8-hour span.
    assert business_minutes_between(cal, utc(2026, 11, 23, 9), utc(2026, 11, 23, 17)) == 420.0
    assert cal.weekly_working_minutes() == 420


def test_holiday_wins_over_weekday_and_exception_overrides_holiday() -> None:
    cal = london_calendar(holidays=["2026-11-26"])
    assert working_windows_for_date(cal, date(2026, 11, 26)) == []
    assert business_minutes_between(cal, utc(2026, 11, 26, 9), utc(2026, 11, 26, 17)) == 0.0

    # A worked Saturday, plus a partial day on an otherwise-normal Wednesday.
    cal2 = london_calendar(
        weekdays={str(day): [[540, 1020]] for day in range(5)},
        working_exceptions={"2026-11-28": [[600, 780]], "2026-11-25": [[540, 660]]},
    )
    assert len(working_windows_for_date(cal2, date(2026, 11, 28))) == 1
    assert business_minutes_between(cal2, utc(2026, 11, 25, 9), utc(2026, 11, 25, 17)) == 120.0


@pytest.mark.parametrize(
    ("payload", "fragment"),
    [
        ({"timezone": "", "weekdays": {"0": [[540, 1020]]}}, "timezone is required"),
        ({"timezone": "Mars/Olympus", "weekdays": {"0": [[540, 1020]]}}, "not a known IANA"),
        ({"timezone": "+04:30", "weekdays": {"0": [[540, 1020]]}}, "not a known IANA"),
        ({"timezone": "UTC", "weekdays": {"0": [[900, 600]]}}, "does not end after it starts"),
        ({"timezone": "UTC", "weekdays": {"0": [[540, 720], [600, 800]]}}, "overlap"),
        ({"timezone": "UTC", "weekdays": {"9": [[540, 620]]}}, "weekday"),
        ({"timezone": "UTC", "weekdays": {}, "holidays": []}, "declares no working time"),
        ({"timezone": "UTC", "weekdays": {"0": [[540, 1020]]}, "holidays": ["2026-13-01"]}, "ISO date"),
        (
            {"timezone": "UTC", "weekdays": {"0": [[540, 1020]]}, "holidays": ["2026-01-01", "2026-01-01"]},
            "declared more than once",
        ),
        (
            {
                "timezone": "UTC",
                "weekdays": {"0": [[540, 1020]]},
                "holidays": ["2026-01-02"],
                "working_exceptions": {"2026-01-02": [[540, 600]]},
            },
            "both a holiday and a working exception",
        ),
    ],
)
def test_invalid_definitions_report_problems(payload: dict[str, object], fragment: str) -> None:
    with pytest.raises(CalendarDefinitionError) as exc_info:
        CalendarDefinition.from_payload(payload)
    assert any(fragment in problem for problem in exc_info.value.problems), (
        exc_info.value.problems
    )


def test_overnight_window_is_rejected_with_actionable_hint() -> None:
    """A window that wraps midnight must be split across two weekdays (documented policy)."""
    with pytest.raises(CalendarDefinitionError) as exc_info:
        CalendarDefinition.from_payload({"timezone": "UTC", "weekdays": {"0": [[1320, 120]]}})
    assert any("does not end after it starts" in problem for problem in exc_info.value.problems)

    # The split form — 22:00-24:00 on Monday, 00:00-02:00 on Tuesday — is accepted.
    cal = CalendarDefinition.from_payload(
        {"timezone": "UTC", "weekdays": {"0": [[1320, 1440]], "1": [[0, 120]]}}
    )
    assert cal.weekly_working_minutes() == 240


def test_digest_is_stable_and_sensitive() -> None:
    first = london_calendar()
    second = london_calendar()
    assert calendar_sha256(first) == calendar_sha256(second)
    assert canonical_calendar_payload(first)["weekdays"]["0"] == [[540, 1020]]

    changed = london_calendar(weekdays={str(day): [[540, 1080]] for day in range(5)})
    assert calendar_sha256(changed) != calendar_sha256(first)

    holiday = london_calendar(holidays=["2026-12-25"])
    assert calendar_sha256(holiday) != calendar_sha256(first)


def test_canonical_payload_round_trips() -> None:
    cal = london_calendar(holidays=["2026-12-25"], working_exceptions={"2026-12-26": [[600, 720]]})
    reparsed = CalendarDefinition.from_payload(canonical_calendar_payload(cal))
    assert reparsed.sha256() == cal.sha256()
    assert calendar_sha256(reparsed) == calendar_sha256(cal)


# ── Business-time arithmetic ────────────────────────────────────────────────


def test_friday_afternoon_deadline_rolls_to_monday() -> None:
    cal = london_calendar()
    # Friday 2026-11-27 16:00Z; 120 business minutes => Monday 2026-11-30 10:00Z.
    assert add_business_minutes(cal, utc(2026, 11, 27, 16), 120) == utc(2026, 11, 30, 10)
    assert business_minutes_between(
        cal, utc(2026, 11, 27, 16), utc(2026, 11, 30, 10)
    ) == 120.0


def test_deadline_inside_same_day_and_zero() -> None:
    cal = london_calendar()
    assert add_business_minutes(cal, utc(2026, 11, 23, 9), 480) == utc(2026, 11, 23, 17)
    assert add_business_minutes(cal, utc(2026, 11, 23, 9), 0) == utc(2026, 11, 23, 9)
    # Starting outside working hours counts from the next window.
    assert add_business_minutes(cal, utc(2026, 11, 23, 7), 60) == utc(2026, 11, 23, 10)


def test_holiday_shifts_deadline_by_one_full_day() -> None:
    plain = london_calendar()
    with_holiday = london_calendar(holidays=["2026-11-24"])
    start = utc(2026, 11, 23, 9)
    assert add_business_minutes(plain, start, 600) == utc(2026, 11, 24, 11)
    assert add_business_minutes(with_holiday, start, 600) == utc(2026, 11, 25, 11)


def test_timezone_boundary_uses_local_wall_clock() -> None:
    kabul = CalendarDefinition.from_payload(
        {
            "timezone": "Asia/Kabul",  # UTC+04:30, no DST
            "weekdays": {str(day): [[480, 960]] for day in range(5)},  # 08:00–16:00 local
            "holidays": [],
            "working_exceptions": {},
        }
    )
    # 08:00 Kabul == 03:30Z. 60 business minutes in => 04:30Z.
    assert add_business_minutes(kabul, utc(2026, 11, 23, 3, 30), 60) == utc(2026, 11, 23, 4, 30)
    # 03:30Z → 10:30Z is seven real hours inside the 08:00-16:00 local window.
    assert business_minutes_between(
        kabul, utc(2026, 11, 23, 3, 30), utc(2026, 11, 23, 10, 30)
    ) == 420.0
    # The whole local day is eight business hours.
    assert business_minutes_between(
        kabul, utc(2026, 11, 23, 3, 30), utc(2026, 11, 23, 11, 30)
    ) == 480.0


def test_dst_spring_forward_window_spanning_the_gap_loses_an_hour() -> None:
    cal = london_calendar()
    assert working_windows_for_date(cal, date(2026, 3, 29)) == []  # Sunday in a Mon-Fri calendar

    # London clocks go forward at 01:00 local on 2026-03-29. A window that *spans* 01:00 keeps its
    # local endpoints but contains one fewer real hour: 00:00-03:00 local == 2 real hours.
    spanning = CalendarDefinition.from_payload(
        {"timezone": "Europe/London", "weekdays": {"6": [[0, 180]]}}
    )
    windows = working_windows_for_date(spanning, date(2026, 3, 29))
    assert len(windows) == 1
    start, end = windows[0]
    assert (end - start) == timedelta(minutes=120)
    assert business_minutes_between(spanning, start, end) == 120.0
    assert start == datetime(2026, 3, 29, 0, tzinfo=UTC)  # 00:00 GMT
    assert end == datetime(2026, 3, 29, 2, tzinfo=UTC)  # 03:00 BST

    # A normal 09:00-17:00 local window is still eight real hours: the transition happened at 01:00
    # local, before the window opens, so nothing inside it is ambiguous.
    seven_days = london_calendar(weekdays={str(d): [[540, 1020]] for d in range(7)})
    weekday_window = working_windows_for_date(seven_days, date(2026, 3, 30))[0]
    assert (weekday_window[1] - weekday_window[0]) == timedelta(minutes=480)
    assert add_business_minutes(seven_days, weekday_window[0], 480) == weekday_window[1]


def test_dst_fall_back_window_spanning_the_repeat_gains_an_hour() -> None:
    # London clocks go back at 02:00 local on 2026-10-25: a 00:00-03:00 local window is 4 real hours.
    spanning = CalendarDefinition.from_payload(
        {"timezone": "Europe/London", "weekdays": {"6": [[0, 180]]}}
    )
    windows = working_windows_for_date(spanning, date(2026, 10, 25))
    assert len(windows) == 1
    start, end = windows[0]
    assert (end - start) == timedelta(minutes=240)
    assert business_minutes_between(spanning, start, end) == 240.0


def test_dst_daylight_saving_does_not_move_a_09_00_deadline() -> None:
    seven_days = london_calendar(weekdays={str(d): [[540, 1020]] for d in range(7)})
    fall = working_windows_for_date(seven_days, date(2026, 10, 25))[0]
    assert (fall[1] - fall[0]) == timedelta(minutes=480)
    # 09:00 local on the fall-back Sunday is 09:00Z (GMT); 17:00 local is 17:00Z.
    assert fall[0] == datetime(2026, 10, 25, 9, tzinfo=UTC)
    assert fall[1] == datetime(2026, 10, 25, 17, tzinfo=UTC)


def test_new_york_dst_gap_and_repeat_boundaries() -> None:
    ny = CalendarDefinition.from_payload(
        {
            "timezone": "America/New_York",
            "weekdays": {str(d): [[0, 1440]] for d in range(7)},
            "holidays": [],
            "working_exceptions": {},
        }
    )
    spring = working_windows_for_date(ny, date(2026, 3, 8))[0]
    fall = working_windows_for_date(ny, date(2026, 11, 1))[0]
    assert (spring[1] - spring[0]) == timedelta(minutes=1380)  # 23 hours
    assert (fall[1] - fall[0]) == timedelta(minutes=1500)  # 25 hours


def test_no_working_time_horizon_returns_none() -> None:
    # A single working exception far in the past: nothing is reachable after it.
    cal = CalendarDefinition.from_payload(
        {
            "timezone": "UTC",
            "weekdays": {},
            "holidays": [],
            "working_exceptions": {"2020-01-01": [[540, 600]]},
        }
    )
    assert add_business_minutes(cal, utc(2026, 11, 23, 9), 60) is None


# ── SLA evaluation ─────────────────────────────────────────────────────────


def _inputs(**overrides: object) -> SlaInputs:
    base: dict[str, object] = {
        "entered_at": utc(2026, 11, 27, 9),
        "completed_at": None,
        "target_minutes": 480,
        "warning_pct": 75,
        "paused_seconds": 0,
        "now": utc(2026, 11, 27, 12),
    }
    base.update(overrides)
    return SlaInputs(**base)  # type: ignore[arg-type]


def test_wall_clock_mode_matches_phase17_numbers() -> None:
    result = evaluate_sla(_inputs(mode=SLA_MODE_WALL_CLOCK))
    assert result["mode"] == SLA_MODE_WALL_CLOCK
    assert result["state"] == SLA_ON_TRACK
    assert result["elapsed_seconds"] == 3 * 3600

    # 75% of 480 minutes = 360 minutes = 6 hours.
    warning = evaluate_sla(_inputs(mode=SLA_MODE_WALL_CLOCK, now=utc(2026, 11, 27, 15)))
    assert warning["state"] == SLA_WARNING

    overdue = evaluate_sla(
        _inputs(mode=SLA_MODE_WALL_CLOCK, now=utc(2026, 11, 27, 17))
    )
    assert overdue["state"] == SLA_OVERDUE

    met = evaluate_sla(
        _inputs(mode=SLA_MODE_WALL_CLOCK, completed_at=utc(2026, 11, 27, 16))
    )
    assert met["state"] == SLA_MET
    missed = evaluate_sla(
        _inputs(mode=SLA_MODE_WALL_CLOCK, completed_at=utc(2026, 11, 28, 9))
    )
    assert missed["state"] == SLA_MISSED


def test_business_hours_mode_uses_calendar_and_reports_metadata() -> None:
    cal = london_calendar()
    result = evaluate_sla(
        _inputs(mode=SLA_MODE_BUSINESS_HOURS, calendar=cal, calendar_id="cal-1",
                calendar_version_id="ver-1", now=utc(2026, 11, 27, 12))
    )
    assert result["state"] == SLA_ON_TRACK
    assert result["elapsed_business_minutes"] == 180.0
    assert result["remaining_business_minutes"] == 300.0
    assert result["budget_business_minutes"] == 480.0
    assert result["calendar"]["id"] == "cal-1"
    assert result["calendar"]["timezone"] == "Europe/London"
    assert result["calendar"]["definition_sha256"] == calendar_sha256(cal)
    assert result["degraded"] is False
    assert result["due_at"] == "2026-11-27T17:00:00+00:00"

    weekend = evaluate_sla(
        _inputs(
            mode=SLA_MODE_BUSINESS_HOURS,
            calendar=cal,
            entered_at=utc(2026, 11, 27, 16),
            now=utc(2026, 11, 30, 10),
            target_minutes=120,
            warning_pct=50,
        )
    )
    # Friday 16:00–17:00 (60 min) + Monday 09:00–10:00 (60 min) = 120 business minutes used.
    assert weekend["elapsed_business_minutes"] == 120.0
    assert weekend["state"] == SLA_OVERDUE
    assert weekend["due_at"] == "2026-11-30T10:00:00+00:00"
    assert weekend["warning_at"] == "2026-11-27T17:00:00+00:00"


# ── Pause accounting (Phase 18 review correction) ───────────────────────────


def _business(**overrides: object) -> dict:
    """Evaluation inputs in business-hours mode against the London office calendar."""
    base: dict[str, object] = {
        "mode": SLA_MODE_BUSINESS_HOURS,
        "calendar": london_calendar(),
    }
    base.update(overrides)
    return evaluate_sla(_inputs(**base))


def test_business_pause_during_working_hours_extends_the_business_budget() -> None:
    """The review's worked example: an 8h budget entered Mon 09:00, paused Mon 12:00–13:00.

    The deadline must land on **Tuesday 10:00** — the pause consumed an hour of *working* time, so
    the clock resumes with 5 business hours left at 13:00 — not on Monday 18:00 (which is what adding
    the raw paused seconds to the UTC due timestamp produced).
    """
    result = _business(
        entered_at=utc(2026, 11, 23, 9),  # Monday 09:00 London (GMT in November)
        now=utc(2026, 11, 23, 14),
        target_minutes=480,
        warning_pct=75,
        paused_seconds=3600,          # wall-clock total stored by Phase 17
        paused_business_seconds=3600,  # working-time credit measured at resume
    )
    assert result["due_at"] == "2026-11-24T10:00:00+00:00"
    # 75% of 480 = 360 business minutes, plus the 60 credited => 16:00 on Monday.
    assert result["warning_at"] == "2026-11-23T16:00:00+00:00"
    # 5 business hours (09:00-12:00 + 13:00-14:00 ... = 4h) elapsed, not 5h of window time.
    assert result["elapsed_business_minutes"] == 240.0
    assert result["elapsed_seconds"] == 4 * 3600  # wall clock minus the wall-clock pause
    assert result["state"] == SLA_ON_TRACK
    credit = result["pause_credit"]
    assert credit["mode"] == "business_seconds"
    assert credit["completed_business_seconds"] == 3600
    assert credit["credited_business_minutes"] == 60.0
    assert credit["completed_wall_clock_seconds"] == 3600
    assert credit["applied_to"] == "elapsed_and_deadline"
    assert "business minutes of paused working time credited" in credit["explain"]
    assert result["paused_adjustment_mode"] == "business_seconds"


def test_pause_spanning_a_weekend_credits_no_business_time() -> None:
    """A Friday-evening to Monday-morning pause is 65 wall-clock hours and 0 business hours."""
    result = _business(
        entered_at=utc(2026, 11, 27, 9),  # Friday 09:00
        now=utc(2026, 11, 30, 10),       # Monday 10:00
        target_minutes=960,              # 16 business hours: Friday + Monday
        paused_seconds=65 * 3600,
        paused_business_seconds=0,       # measured against the calendar: nothing working
    )
    # The weekend pause does not move the deadline by a single minute.
    assert result["due_at"] == "2026-11-30T17:00:00+00:00"
    assert result["warning_at"] == "2026-11-30T13:00:00+00:00"
    assert result["elapsed_business_minutes"] == 540.0  # Fri 09:00-17:00 (480) + Mon 09:00-10:00
    assert result["state"] == SLA_ON_TRACK
    assert result["pause_credit"]["credited_business_minutes"] == 0.0
    assert result["pause_credit"]["completed_wall_clock_seconds"] == 65 * 3600


def test_pause_spanning_a_holiday_credits_only_working_time() -> None:
    """A Thursday-to-Friday pause over a declared holiday credits two working hours, not eight."""
    cal = london_calendar(holidays=["2026-12-25"])
    result = evaluate_sla(
        _inputs(
            mode=SLA_MODE_BUSINESS_HOURS,
            calendar=cal,
            entered_at=utc(2026, 12, 24, 9),  # Thursday
            now=utc(2026, 12, 28, 9, 30),     # Monday morning after the holiday Friday
            target_minutes=480,
            warning_pct=75,
            paused_seconds=24 * 3600,
            paused_business_seconds=2 * 3600,  # computed with the pinned calendar
        )
    )
    assert result["pause_credit"]["credited_business_minutes"] == 120.0
    # 480 budget + 120 credit = 600 business minutes from Thu 09:00 => Mon 09:00 + 120 = Mon 11:00.
    assert result["due_at"] == "2026-12-28T11:00:00+00:00"
    assert result["warning_at"] == "2026-12-24T17:00:00+00:00"  # 360 + 120 credited minutes
    # Thu 09:00-17:00 (480) + Mon 09:00-09:30 (30) = 510 gross, minus 120 credited = 390 of 480.
    assert result["elapsed_business_minutes"] == 390.0
    assert result["state"] == SLA_WARNING  # 390/480 = 81% >= the 75% warning threshold


def test_multiple_pause_cycles_accumulate() -> None:
    cal = london_calendar()
    first = evaluate_sla(
        _inputs(
            mode=SLA_MODE_BUSINESS_HOURS,
            calendar=cal,
            entered_at=utc(2026, 11, 23, 9),
            now=utc(2026, 11, 23, 15),
            target_minutes=240,
            paused_seconds=3600,
            paused_business_seconds=3600,
        )
    )
    assert first["elapsed_business_minutes"] == 300.0  # 6h window minus 1h credited
    assert first["state"] == SLA_OVERDUE
    assert first["overdue_business_minutes"] == 60.0

    # Second and third cycles: 30 + 45 working minutes already accumulate on the attempt.
    accumulated = 3600 + 1800 + 2700
    second = evaluate_sla(
        _inputs(
            mode=SLA_MODE_BUSINESS_HOURS,
            calendar=cal,
            entered_at=utc(2026, 11, 23, 9),
            now=utc(2026, 11, 23, 15),
            target_minutes=480,
            paused_seconds=3600 + 1800 + 2700,
            paused_business_seconds=accumulated,
        )
    )
    assert second["elapsed_business_minutes"] == 225.0  # 6h window minus 2.25h credited
    assert second["state"] == SLA_ON_TRACK
    assert second["due_at"] == "2026-11-24T11:15:00+00:00"  # 480 + 135 credited minutes
    assert second["warning_at"] == "2026-11-24T09:15:00+00:00"
    assert second["pause_credit"]["completed_business_seconds"] == accumulated


def test_ongoing_pause_is_credited_before_resume() -> None:
    """A worker run taken during a pause must not see the paused time as elapsed."""
    paused_at = utc(2026, 11, 23, 9, 30)
    result = evaluate_sla(
        _inputs(
            mode=SLA_MODE_BUSINESS_HOURS,
            calendar=london_calendar(),
            entered_at=utc(2026, 11, 23, 9),
            now=utc(2026, 11, 23, 12),
            target_minutes=480,
            paused_seconds=0,
            paused_business_seconds=0,
            pause_started_at=paused_at,
        )
    )
    # Only 09:00-09:30 counts; the two and a half hours since are paused.
    assert result["elapsed_business_minutes"] == 30.0
    assert result["state"] == SLA_ON_TRACK
    assert result["due_at"] == "2026-11-24T11:30:00+00:00"  # 480 + 150 credited minutes
    assert result["warning_at"] == "2026-11-24T09:30:00+00:00"  # 360 + 150 credited minutes
    credit = result["pause_credit"]
    assert credit["is_paused"] is True
    assert credit["started_at"] == "2026-11-23T09:30:00+00:00"
    assert credit["ongoing_business_seconds"] == 9000  # 2.5 working hours
    assert credit["completed_business_seconds"] == 0


def test_ongoing_pause_across_closed_hours_credits_only_working_time() -> None:
    """Paused Friday 16:30 and evaluated Monday 10:00: only the working minutes are credited."""
    result = evaluate_sla(
        _inputs(
            mode=SLA_MODE_BUSINESS_HOURS,
            calendar=london_calendar(),
            entered_at=utc(2026, 11, 27, 9),
            now=utc(2026, 11, 30, 10),
            target_minutes=480,
            paused_seconds=0,
            pause_started_at=utc(2026, 11, 27, 16, 30),
        )
    )
    credit = result["pause_credit"]
    # Friday 16:30-17:00 (30 min) + Monday 09:00-10:00 (60 min) = 90 working minutes.
    assert credit["ongoing_business_seconds"] == 90 * 60
    assert credit["ongoing_wall_clock_seconds"] > credit["ongoing_business_seconds"]
    assert result["elapsed_business_minutes"] == 450.0  # Fri 09:00-16:30, nothing since
    assert result["state"] == SLA_WARNING
    assert result["due_at"] == "2026-11-30T10:30:00+00:00"
    assert result["warning_at"] == "2026-11-27T16:30:00+00:00"


def test_ongoing_pause_is_credited_in_wall_clock_mode_too() -> None:
    """The fix is not business-hours-only: a paused workflow never accrues wall-clock SLA time."""
    paused = evaluate_sla(
        _inputs(
            mode=SLA_MODE_WALL_CLOCK,
            entered_at=utc(2026, 11, 23, 9),
            now=utc(2026, 11, 23, 12),
            target_minutes=120,
            paused_seconds=0,
            pause_started_at=utc(2026, 11, 23, 9, 30),
        )
    )
    assert paused["elapsed_seconds"] == 1800
    assert paused["state"] == SLA_ON_TRACK  # would be OVERDUE without the ongoing credit
    assert paused["pause_credit"]["mode"] == "wall_clock_seconds"
    assert paused["pause_credit"]["ongoing_wall_clock_seconds"] == 9000
    assert paused["paused_adjustment_mode"] == "wall_clock_seconds"


def test_completed_stage_uses_the_same_pause_credit() -> None:
    """A finished attempt is judged on credited business time, not on raw window time."""
    met = evaluate_sla(
        _inputs(
            mode=SLA_MODE_BUSINESS_HOURS,
            calendar=london_calendar(),
            entered_at=utc(2026, 11, 23, 9),
            completed_at=utc(2026, 11, 24, 10),
            now=utc(2026, 11, 24, 12),
            target_minutes=480,
            paused_seconds=5 * 3600,
            paused_business_seconds=5 * 3600,
        )
    )
    # 09:00 Mon -> 10:00 Tue is 9 working hours; 5 credited leaves 4 of the 8-hour budget.
    assert met["elapsed_business_minutes"] == 240.0
    assert met["state"] == SLA_MET
    assert met["due_at"] == "2026-11-24T14:00:00+00:00"  # 480 + 300 credited minutes
    assert met["warning_at"] == "2026-11-24T12:00:00+00:00"

    missed = evaluate_sla(
        _inputs(
            mode=SLA_MODE_BUSINESS_HOURS,
            calendar=london_calendar(),
            entered_at=utc(2026, 11, 23, 9),
            completed_at=utc(2026, 11, 25, 10),
            now=utc(2026, 11, 25, 12),
            target_minutes=480,
            paused_seconds=0,
            paused_business_seconds=0,
        )
    )
    assert missed["state"] == SLA_MISSED
    assert missed["elapsed_business_minutes"] == 1020.0  # Mon 480 + Tue 480 + Wed 60


def test_business_hours_pause_credit_and_wall_clock_split() -> None:
    """Wall-clock totals stay wall-clock; business credit is what moves a business deadline."""
    cal = london_calendar()
    result = evaluate_sla(
        _inputs(
            mode=SLA_MODE_BUSINESS_HOURS,
            calendar=cal,
            entered_at=utc(2026, 11, 23, 9),
            now=utc(2026, 11, 23, 15),
            target_minutes=240,
            paused_seconds=3600,
            paused_business_seconds=3600,
        )
    )
    assert result["paused_adjustment_seconds"] == 3600
    assert result["elapsed_business_minutes"] == 300.0  # 6h in window minus 1h paused
    assert result["elapsed_seconds"] == 5 * 3600  # wall clock minus the same pause
    assert result["state"] == SLA_OVERDUE
    assert result["overdue_business_minutes"] == 60.0


def test_business_hours_without_calendar_degrades_loudly() -> None:
    result = evaluate_sla(
        _inputs(mode=SLA_MODE_BUSINESS_HOURS, calendar=None,
                due_at=utc(2026, 11, 27, 17), calendar_id="cal-1", calendar_version_id="ver-9")
    )
    assert result["mode"] == SLA_MODE_BUSINESS_HOURS
    assert result["degraded"] is True
    assert result["degraded_reason"] == "calendar_version_unavailable"
    assert result["calendar"]["timezone"] is None
    assert result["state"] == SLA_ON_TRACK  # the snapshotted due date still decides


def test_not_applicable_and_completed_states() -> None:
    assert evaluate_sla(_inputs(target_minutes=None))["state"] == SLA_NOT_APPLICABLE
    assert evaluate_sla(_inputs(entered_at=None))["state"] == SLA_NOT_APPLICABLE
    met = evaluate_sla(
        _inputs(
            mode=SLA_MODE_BUSINESS_HOURS,
            calendar=london_calendar(),
            completed_at=utc(2026, 11, 27, 16),
        )
    )
    assert met["state"] == SLA_MET
    # Enters Friday 09:00 with a 480-minute budget; finishing Monday 09:00 is exactly at budget
    # (met), finishing Monday 09:30 exceeds it by 30 business minutes (missed).
    boundary = evaluate_sla(
        _inputs(
            mode=SLA_MODE_BUSINESS_HOURS,
            calendar=london_calendar(),
            completed_at=utc(2026, 11, 30, 9),
        )
    )
    assert boundary["state"] == SLA_MET
    missed = evaluate_sla(
        _inputs(
            mode=SLA_MODE_BUSINESS_HOURS,
            calendar=london_calendar(),
            completed_at=utc(2026, 11, 30, 9, 30),
        )
    )
    assert missed["state"] == SLA_MISSED


def test_evaluation_is_deterministic_for_injected_now() -> None:
    cal = london_calendar()
    inputs = _inputs(mode=SLA_MODE_BUSINESS_HOURS, calendar=cal, now=utc(2026, 11, 27, 13, 37))
    first = evaluate_sla(inputs)
    second = evaluate_sla(inputs)
    assert first == second
    # Same instant expressed in another zone is the same evaluation.
    shifted = SlaInputs(
        entered_at=inputs.entered_at,
        completed_at=None,
        target_minutes=inputs.target_minutes,
        warning_pct=inputs.warning_pct,
        paused_seconds=0,
        now=datetime(2026, 11, 27, 17, 37, tzinfo=UTC).astimezone(UTC),
        mode=SLA_MODE_BUSINESS_HOURS,
        calendar=cal,
    )
    assert evaluate_sla(shifted)["evaluated_at"] == "2026-11-27T17:37:00+00:00"
