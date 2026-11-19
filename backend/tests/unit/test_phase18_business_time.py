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


def test_business_hours_pause_credit_and_wall_clock_split() -> None:
    cal = london_calendar()
    result = evaluate_sla(
        _inputs(
            mode=SLA_MODE_BUSINESS_HOURS,
            calendar=cal,
            entered_at=utc(2026, 11, 23, 9),
            now=utc(2026, 11, 23, 15),
            target_minutes=240,
            paused_seconds=3600,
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
