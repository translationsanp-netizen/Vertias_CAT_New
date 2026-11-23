"""Phase 23 — weekly/monthly cadences, DST, clamping and the closed validation matrix.

Phase 23 extends ``app.domain.scheduling`` **in place** rather than adding a second scheduler, so the
properties Phase 20 already guarantees have to keep holding for the two new cadences:

* a window key is stable and unique per calendar unit, so DST cannot produce two runs for one week or one
  month, and cannot skip one;
* ``fold=0`` resolves an ambiguous local time to its **first** occurrence (a run happens once);
* a non-existent local time resolves forward, still under the same local-date key;
* every invalid definition is refused with the individual problems, never silently defaulted;
* a monthly rule on day 29–31 is **clamped** to the last day of a shorter month, and says so.

Nothing here touches a database or the clock: the ``now`` instants are literal and pinned.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest
from app.domain import scheduling


# ── Weekly ──────────────────────────────────────────────────────────────────
def test_weekly_requires_exactly_one_weekday() -> None:
    with pytest.raises(scheduling.ScheduleSpecError) as excinfo:
        scheduling.ScheduleSpec.from_values(
            cadence="weekly", timezone="UTC", daily_at="06:00", weekdays=[0, 2]
        )
    assert any("exactly one weekday" in problem for problem in excinfo.value.problems)

    with pytest.raises(scheduling.ScheduleSpecError):
        scheduling.ScheduleSpec.from_values(cadence="weekly", timezone="UTC", weekdays=[])


def test_weekly_window_key_is_the_iso_week_and_is_stable() -> None:
    spec = scheduling.ScheduleSpec.from_values(
        cadence="weekly", timezone="Europe/London", daily_at="09:00", weekdays=[4]
    )
    # Every instant within the same ISO week resolves to the same window key.
    keys = {
        scheduling.latest_window(spec, datetime(2026, 3, day, tzinfo=UTC)).key
        for day in range(9, 16)  # Mon 9 Mar .. Sun 15 Mar 2026, ISO week 11
    }
    keys.discard(None)
    assert keys <= {"w:2026-W10", "w:2026-W11"}
    window = scheduling.latest_window(spec, datetime(2026, 3, 15, 12, 0, tzinfo=UTC))
    assert window is not None
    assert window.key == "w:2026-W11"
    # 09:00 London on Friday 13 March 2026 is GMT (before the 29 March transition).
    assert window.start_at == datetime(2026, 3, 13, 9, 0, tzinfo=UTC)


def test_weekly_next_window_advances_exactly_seven_days() -> None:
    spec = scheduling.ScheduleSpec.from_values(
        cadence="weekly", timezone="UTC", daily_at="06:00", weekdays=[2]
    )
    first = scheduling.latest_window(spec, datetime(2026, 3, 18, 12, 0, tzinfo=UTC))
    assert first is not None
    upcoming = scheduling.next_window(spec, first.start_at)
    assert upcoming is not None
    assert upcoming.start_at - first.start_at == timedelta(days=7)
    # 18 March 2026 is itself a Wednesday (W12); the next run is Wednesday 25 March (W13).
    assert first.key == "w:2026-W12"
    assert upcoming.key == "w:2026-W13"


def test_weekly_survives_the_spring_forward_transition_with_one_run_and_one_key() -> None:
    """Europe/London, 29 March 2026: 01:00 GMT becomes 02:00 BST. A 01:30 rule has no 29 March instant."""
    spec = scheduling.ScheduleSpec.from_values(
        cadence="weekly", timezone="Europe/London", daily_at="01:30", weekdays=[6]
    )
    # Sunday 22 March (GMT) and Sunday 29 March (the DST gap day).
    before = scheduling.latest_window(spec, datetime(2026, 3, 22, 12, 0, tzinfo=UTC))
    gap_day = scheduling.latest_window(spec, datetime(2026, 3, 29, 12, 0, tzinfo=UTC))
    assert before is not None and gap_day is not None
    assert before.key == "w:2026-W12"
    assert gap_day.key == "w:2026-W13"
    # The non-existent 01:30 resolves forward to a real instant, still on 29 March local time.
    assert gap_day.start_at.astimezone(spec.zone).date() == date(2026, 3, 29)
    assert gap_day.start_at.astimezone(spec.zone).hour >= 2
    # Exactly one window in the whole affected week.
    enumerated = scheduling.windows_since(
        spec, datetime(2026, 3, 23, tzinfo=UTC), datetime(2026, 3, 30, tzinfo=UTC)
    )
    assert len(enumerated) == 1
    assert enumerated[0].key == "w:2026-W13"


def test_weekly_handles_the_fall_back_ambiguity_by_taking_the_first_instant() -> None:
    """Europe/London, 25 October 2026: 02:00 BST becomes 01:00 GMT, so 01:30 happens twice."""
    spec = scheduling.ScheduleSpec.from_values(
        cadence="weekly", timezone="Europe/London", daily_at="01:30", weekdays=[6]
    )
    window = scheduling.latest_window(spec, datetime(2026, 10, 25, 23, 0, tzinfo=UTC))
    assert window is not None
    assert window.key == "w:2026-W43"
    # ``fold=0`` = the *first* occurrence, i.e. the BST one (UTC+1) → 00:30 UTC.
    assert window.start_at == datetime(2026, 10, 25, 0, 30, tzinfo=UTC)
    # A second pass over the same week produces the same key and instant: no double run.
    again = scheduling.windows_since(
        spec, datetime(2026, 10, 19, tzinfo=UTC), datetime(2026, 10, 26, tzinfo=UTC)
    )
    assert [w.key for w in again] == ["w:2026-W43"]
    assert again[0].start_at == window.start_at


# ── Monthly ─────────────────────────────────────────────────────────────────
def test_monthly_clamps_a_31st_rule_into_february_and_says_so() -> None:
    spec = scheduling.ScheduleSpec.from_values(
        cadence="monthly", timezone="UTC", daily_at="06:00", day_of_month=31
    )
    february = scheduling.latest_window(spec, datetime(2026, 3, 15, tzinfo=UTC))
    assert february is not None
    assert february.key == "m:2026-02"
    assert february.start_at == datetime(2026, 2, 28, 6, 0, tzinfo=UTC)
    described = scheduling.describe_schedule_window(spec, datetime(2026, 3, 15, tzinfo=UTC))
    assert described["day_clamped"] is True
    assert described["effective_day"] == 28


def test_monthly_clamps_into_a_leap_february() -> None:
    spec = scheduling.ScheduleSpec.from_values(
        cadence="monthly", timezone="UTC", daily_at="06:00", day_of_month=30
    )
    leap = scheduling.latest_window(spec, datetime(2028, 3, 5, tzinfo=UTC))
    assert leap is not None
    assert leap.key == "m:2028-02"
    assert leap.start_at == datetime(2028, 2, 29, 6, 0, tzinfo=UTC)


def test_monthly_on_a_valid_day_is_not_flagged_as_clamped() -> None:
    spec = scheduling.ScheduleSpec.from_values(
        cadence="monthly", timezone="UTC", daily_at="06:00", day_of_month=15
    )
    described = scheduling.describe_schedule_window(spec, datetime(2026, 6, 20, tzinfo=UTC))
    assert described["day_clamped"] is False
    assert described["effective_day"] == 15


def test_monthly_produces_exactly_one_window_per_month_across_a_dst_month() -> None:
    """Europe/Berlin changes on 25 October 2026; a monthly rule must still yield one October window."""
    spec = scheduling.ScheduleSpec.from_values(
        cadence="monthly", timezone="Europe/Berlin", daily_at="02:30", day_of_month=25
    )
    october = scheduling.windows_since(
        spec, datetime(2026, 10, 1, tzinfo=UTC), datetime(2026, 10, 31, 23, 59, tzinfo=UTC)
    )
    assert len(october) == 1
    assert october[0].key == "m:2026-10"
    # 02:30 on the fall-back day is ambiguous; fold=0 takes the first (CEST, UTC+2) → 00:30 UTC.
    assert october[0].start_at == datetime(2026, 10, 25, 0, 30, tzinfo=UTC)


def test_monthly_windows_never_repeat_a_key_in_a_year_of_runs() -> None:
    spec = scheduling.ScheduleSpec.from_values(
        cadence="monthly", timezone="Asia/Kabul", daily_at="06:00", day_of_month=31
    )
    keys = [
        w.key
        for w in scheduling.windows_since(
            spec, datetime(2026, 1, 1, tzinfo=UTC), datetime(2026, 12, 31, 23, 0, tzinfo=UTC)
        )
    ]
    assert len(keys) == len(set(keys)), "a monthly window key must be unique per calendar month"
    assert keys == sorted(keys, reverse=True), "windows_since returns newest-first"
    assert len(keys) == 12


def test_monthly_cannot_also_select_weekdays() -> None:
    with pytest.raises(scheduling.ScheduleSpecError) as excinfo:
        scheduling.ScheduleSpec.from_values(
            cadence="monthly", timezone="UTC", day_of_month=1, weekdays=[0]
        )
    assert any("monthly cadence cannot also select weekdays" in p for p in excinfo.value.problems)


@pytest.mark.parametrize("day", [0, 32, -1])
def test_monthly_rejects_an_out_of_range_day(day: int) -> None:
    with pytest.raises(scheduling.ScheduleSpecError) as excinfo:
        scheduling.ScheduleSpec.from_values(cadence="monthly", timezone="UTC", day_of_month=day)
    assert any("day_of_month" in problem for problem in excinfo.value.problems)


# ── Closed vocabulary and validation matrix ─────────────────────────────────
def test_the_cadence_vocabulary_is_closed_and_stated() -> None:
    assert scheduling.CADENCES == ("interval", "daily", "weekly", "monthly")
    with pytest.raises(scheduling.ScheduleSpecError) as excinfo:
        scheduling.ScheduleSpec.from_values(cadence="quarterly", timezone="UTC")
    message = " ".join(excinfo.value.problems)
    assert "quarterly" in message
    for cadence in scheduling.CADENCES:
        assert cadence in message, "a 422 must list every allowed cadence, not just reject the input"


@pytest.mark.parametrize(
    ("kwargs", "fragment"),
    [
        ({"cadence": "weekly", "timezone": "Mars/Olympus", "weekdays": [1]}, "IANA timezone"),
        ({"cadence": "weekly", "timezone": "UTC", "weekdays": [9]}, "between 0 (Mon) and 6 (Sun)"),
        ({"cadence": "monthly", "timezone": "UTC", "daily_at": "25:00"}, "24-hour wall-clock time"),
        ({"cadence": "monthly", "timezone": "UTC", "daily_at": "6"}, "HH:MM"),
        ({"cadence": "interval", "timezone": "UTC", "interval_minutes": 0}, "interval_minutes"),
        ({"cadence": "interval", "timezone": "UTC", "interval_minutes": 1441}, "interval_minutes"),
    ],
)
def test_invalid_definitions_are_refused_with_their_reason(kwargs: dict, fragment: str) -> None:
    with pytest.raises(scheduling.ScheduleSpecError) as excinfo:
        scheduling.ScheduleSpec.from_values(anchor_at=datetime(2026, 1, 1, tzinfo=UTC), **kwargs)
    assert any(fragment in problem for problem in excinfo.value.problems), excinfo.value.problems


def test_every_problem_is_reported_at_once() -> None:
    """An administrator should not discover the second mistake after fixing the first."""
    with pytest.raises(scheduling.ScheduleSpecError) as excinfo:
        scheduling.ScheduleSpec.from_values(
            cadence="weekly", timezone="Nowhere/At_All", daily_at="99:99", weekdays=[0, 1]
        )
    assert len(excinfo.value.problems) >= 3


def test_the_phase20_cadences_are_unchanged() -> None:
    """Extending the vocabulary must not alter the two cadences Phase 20 already ships."""
    interval = scheduling.ScheduleSpec.from_values(
        cadence="interval",
        timezone="UTC",
        interval_minutes=15,
        anchor_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    assert scheduling.latest_window(interval, datetime(2026, 1, 1, 0, 45, tzinfo=UTC)).key.startswith(
        "i:"
    )
    daily = scheduling.ScheduleSpec.from_values(
        cadence="daily", timezone="Asia/Kabul", daily_at="06:00", weekdays=[0, 1, 2, 3, 4]
    )
    window = scheduling.latest_window(daily, datetime(2026, 3, 18, 12, 0, tzinfo=UTC))
    assert window is not None and window.key.startswith("d:")


def test_describe_cadence_reads_like_a_sentence_for_every_cadence() -> None:
    specs = [
        scheduling.ScheduleSpec.from_values(
            cadence="interval",
            timezone="UTC",
            interval_minutes=30,
            anchor_at=datetime(2026, 1, 1, tzinfo=UTC),
        ),
        scheduling.ScheduleSpec.from_values(cadence="daily", timezone="UTC", daily_at="06:00"),
        scheduling.ScheduleSpec.from_values(
            cadence="weekly", timezone="UTC", daily_at="07:30", weekdays=[4]
        ),
        scheduling.ScheduleSpec.from_values(
            cadence="monthly", timezone="UTC", daily_at="05:15", day_of_month=31
        ),
    ]
    for spec in specs:
        sentence = scheduling.describe_cadence(spec)
        assert spec.cadence not in {"Unsupported"}
        assert "Unsupported" not in sentence
        assert sentence.endswith(").") or sentence.endswith(").") or ")" in sentence


def test_monthly_anchor_is_reported_in_the_spec_payload() -> None:
    spec = scheduling.ScheduleSpec.from_values(
        cadence="monthly", timezone="Asia/Kabul", daily_at="06:00", day_of_month=3
    )
    payload = spec.to_dict()
    assert payload["day_of_month"] == 3
    assert payload["cadence"] == "monthly"
    # A non-monthly cadence does not claim a day of month.
    weekly = scheduling.ScheduleSpec.from_values(
        cadence="weekly", timezone="UTC", weekdays=[1]
    )
    assert weekly.to_dict()["day_of_month"] is None


def test_report_only_statuses_do_not_widen_the_phase20_execution_constraint() -> None:
    """Phase 20's ``schedule_executions`` CHECK is built from ``EXECUTION_STATUSES``; keep it exact."""
    assert scheduling.EXECUTION_STATUSES == (
        "claimed",
        "running",
        "succeeded",
        "failed",
        "abandoned",
        "skipped_overlap",
        "missed",
    )
    assert set(scheduling.REPORT_EXECUTION_STATUSES) - set(scheduling.EXECUTION_STATUSES) == {
        "withheld",
        "deferred",
    }


def test_heartbeat_modes_are_split_so_one_phase_cannot_claim_another_phase_ran() -> None:
    assert scheduling.OPERATIONAL_HEARTBEAT_MODES == {"once", "dry_run"}
    assert scheduling.REPORT_HEARTBEAT_MODES == {"report", "report_dry_run"}
    assert not (scheduling.OPERATIONAL_HEARTBEAT_MODES & scheduling.REPORT_HEARTBEAT_MODES)
