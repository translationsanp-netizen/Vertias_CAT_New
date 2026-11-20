"""Phase 20 unit tests — cadence arithmetic, timezone/DST windows, backoff and the provider catalogue.

These are pure-domain tests: no database, no application, no clock. Everything that decides *when* work
runs is asserted here so the service layer only has to be tested for claiming and recording.

The DST cases use real IANA zones through ``zoneinfo`` rather than a mock, because the failure mode this
guards against (running a daily window twice, or never, on a transition day) only appears with real
transition rules.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from app.domain import scheduling


def _dt(*args: int) -> datetime:
    return datetime(*args, tzinfo=UTC)


# ══════════════════════════════════════════════════════════════════════════════
# Interval cadence
# ══════════════════════════════════════════════════════════════════════════════
def test_interval_windows_align_to_the_anchor_grid() -> None:
    spec = scheduling.ScheduleSpec.from_values(
        cadence="interval", interval_minutes=15, anchor_at=_dt(2026, 11, 20, 0, 0)
    )
    window = scheduling.latest_window(spec, _dt(2026, 11, 20, 7, 29, 59))
    assert window is not None
    assert window.start_at == _dt(2026, 11, 20, 7, 15)
    assert window.key == "i:20261120T0715Z"
    # The key is stable regardless of when inside the bucket it is computed.
    assert scheduling.latest_window(spec, _dt(2026, 11, 20, 7, 15)).key == window.key


def test_interval_grid_is_immune_to_dst() -> None:
    """An interval cadence is a UTC grid: 30-minute cadence stays 30 minutes across a transition."""
    spec = scheduling.ScheduleSpec.from_values(
        cadence="interval",
        interval_minutes=30,
        anchor_at=_dt(2026, 3, 29, 0, 0),
        timezone="Europe/Berlin",
    )
    keys = [
        scheduling.latest_window(spec, _dt(2026, 3, 29, hour, minute)).key
        for hour, minute in ((0, 0), (0, 30), (1, 0), (1, 30), (2, 0), (2, 30), (3, 0))
    ]
    assert keys == [
        "i:20260329T0000Z",
        "i:20260329T0030Z",
        "i:20260329T0100Z",
        "i:20260329T0130Z",
        "i:20260329T0200Z",
        "i:20260329T0230Z",
        "i:20260329T0300Z",
    ]


def test_next_window_for_an_interval_is_strictly_after() -> None:
    spec = scheduling.ScheduleSpec.from_values(
        cadence="interval", interval_minutes=60, anchor_at=_dt(2026, 11, 20, 0, 0)
    )
    boundary = scheduling.latest_window(spec, _dt(2026, 11, 20, 11, 0))
    assert boundary is not None
    nxt = scheduling.next_window(spec, boundary.start_at)
    assert nxt is not None and nxt.start_at == _dt(2026, 11, 20, 12, 0)
    # No window exists before the anchor.
    assert scheduling.latest_window(spec, _dt(2026, 11, 19, 23, 59)) is None


def test_windows_since_is_bounded_and_newest_first() -> None:
    spec = scheduling.ScheduleSpec.from_values(
        cadence="interval", interval_minutes=60, anchor_at=_dt(2026, 11, 20, 0, 0)
    )
    windows = scheduling.windows_since(spec, _dt(2026, 11, 20, 1, 0), _dt(2026, 11, 20, 4, 30))
    assert [w.key for w in windows] == [
        "i:20261120T0400Z",
        "i:20261120T0300Z",
        "i:20261120T0200Z",
    ]
    assert scheduling.windows_since(spec, _dt(2026, 11, 20, 5, 0), _dt(2026, 11, 20, 1, 0)) == []


# ══════════════════════════════════════════════════════════════════════════════
# Daily cadence and DST
# ══════════════════════════════════════════════════════════════════════════════
def test_daily_window_uses_the_local_wall_clock() -> None:
    spec = scheduling.ScheduleSpec.from_values(
        cadence="daily", timezone="Asia/Kabul", daily_at="06:00"
    )
    window = scheduling.latest_window(spec, _dt(2026, 11, 20, 3, 0))
    assert window is not None
    # Kabul is UTC+04:30, so 06:00 local is 01:30 UTC.
    assert window.start_at == _dt(2026, 11, 20, 1, 30)
    assert window.key == "d:2026-11-20"


def test_daily_window_before_the_local_time_belongs_to_the_previous_day() -> None:
    spec = scheduling.ScheduleSpec.from_values(cadence="daily", timezone="UTC", daily_at="09:00")
    window = scheduling.latest_window(spec, _dt(2026, 11, 20, 8, 59))
    assert window is not None
    assert window.key == "d:2026-11-19"
    assert window.start_at == _dt(2026, 11, 19, 9, 0)


def test_daily_spring_forward_runs_exactly_once_at_a_valid_instant() -> None:
    """Europe/Berlin 2026-03-29: 02:00→03:00 does not exist, and 02:30 has no wall clock.

    The occurrence must still happen exactly once, on the same local-date key, at an instant that is not
    before the nominal time. The failure this prevents is a daily schedule that silently skips a day (or
    runs twice) on the transition.
    """
    spec = scheduling.ScheduleSpec.from_values(
        cadence="daily", timezone="Europe/Berlin", daily_at="02:30"
    )
    window = scheduling.latest_window(spec, _dt(2026, 3, 29, 12, 0))
    assert window is not None
    assert window.key == "d:2026-03-29"
    local = window.start_at.astimezone(spec.zone)
    assert local.date().isoformat() == "2026-03-29"
    # 03:30 CEST is the first valid rendering of the skipped 02:30 wall clock.
    assert (local.hour, local.minute) == (3, 30)
    assert window.start_at == _dt(2026, 3, 29, 1, 30)

    # And exactly one window exists for that local date across the whole day.
    same_day = [
        w
        for w in scheduling.windows_since(
            spec, _dt(2026, 3, 28, 12, 0), _dt(2026, 3, 29, 23, 0)
        )
        if w.key == "d:2026-03-29"
    ]
    assert len(same_day) == 1


def test_daily_fall_back_runs_once_for_the_repeated_hour() -> None:
    """Europe/Berlin 2026-10-25: 02:30 happens twice locally; it must produce one run, not two."""
    spec = scheduling.ScheduleSpec.from_values(
        cadence="daily", timezone="Europe/Berlin", daily_at="02:30"
    )
    # 00:30 UTC is 02:30 CEST (the first occurrence). 01:30 UTC is 02:30 CET (the second).
    first = scheduling.latest_window(spec, _dt(2026, 10, 25, 0, 45))
    second = scheduling.latest_window(spec, _dt(2026, 10, 25, 1, 45))
    assert first is not None and second is not None
    assert first.key == second.key == "d:2026-10-25"
    assert first.start_at == second.start_at == _dt(2026, 10, 25, 0, 30)

    # The 24th's occurrence (00:30 UTC) is before the range start, so only the 25th qualifies — and it
    # qualifies exactly once.
    windows = scheduling.windows_since(spec, _dt(2026, 10, 24, 12, 0), _dt(2026, 10, 25, 23, 0))
    assert [w.key for w in windows] == ["d:2026-10-25"]


def test_weekday_mask_skips_unselected_days() -> None:
    spec = scheduling.ScheduleSpec.from_values(
        cadence="daily", timezone="UTC", daily_at="09:00", weekdays=[0, 1, 2, 3, 4]
    )
    # Saturday 2026-11-21: the most recent scheduled window is Friday the 20th.
    window = scheduling.latest_window(spec, _dt(2026, 11, 21, 12, 0))
    assert window is not None and window.key == "d:2026-11-20"
    # The next window after Friday close is Monday the 23rd.
    nxt = scheduling.next_window(spec, _dt(2026, 11, 20, 9, 0))
    assert nxt is not None and nxt.key == "d:2026-11-23"


def test_daily_windows_since_lists_only_scheduled_weekdays() -> None:
    spec = scheduling.ScheduleSpec.from_values(
        cadence="daily", timezone="UTC", daily_at="09:00", weekdays=[0, 1, 2, 3, 4]
    )
    keys = [
        w.key
        for w in scheduling.windows_since(
            spec, _dt(2026, 11, 13, 0, 0), _dt(2026, 11, 21, 12, 0)
        )
    ]
    assert keys == [
        "d:2026-11-20",
        "d:2026-11-19",
        "d:2026-11-18",
        "d:2026-11-17",
        "d:2026-11-16",
        "d:2026-11-13",
    ]


# ══════════════════════════════════════════════════════════════════════════════
# Validation
# ══════════════════════════════════════════════════════════════════════════════
@pytest.mark.parametrize(
    ("kwargs", "expected"),
    [
        ({"cadence": "hourly"}, "cadence must be one of"),
        ({"cadence": "daily", "timezone": "Mars/Olympus"}, "not a known IANA timezone"),
        ({"cadence": "interval", "interval_minutes": 0}, "interval_minutes must be between"),
        ({"cadence": "interval", "interval_minutes": 2000}, "interval_minutes must be between"),
        ({"cadence": "daily", "daily_at": "25:00"}, "24-hour wall-clock"),
        ({"cadence": "daily", "daily_at": "06-00"}, "'HH:MM'"),
        ({"cadence": "daily", "weekdays": [9]}, "between 0 (Mon) and 6"),
        ({"cadence": "interval"}, "anchor_at is required"),
    ],
)
def test_invalid_specs_are_refused_with_reasons(kwargs: dict, expected: str) -> None:
    with pytest.raises(scheduling.ScheduleSpecError) as excinfo:
        scheduling.ScheduleSpec.from_values(**kwargs)
    assert any(expected in problem for problem in excinfo.value.problems)


def test_valid_spec_normalises_case_and_deduplicates_weekdays() -> None:
    spec = scheduling.ScheduleSpec.from_values(
        cadence="DAILY", timezone="UTC", daily_at="6:5", weekdays=[4, 1, 1]
    )
    assert spec.cadence == "daily"
    assert spec.daily_at == "06:05"
    assert spec.weekdays == (1, 4)


# ══════════════════════════════════════════════════════════════════════════════
# Retry backoff
# ══════════════════════════════════════════════════════════════════════════════
def test_retry_backoff_grows_then_caps() -> None:
    delays = [
        scheduling.retry_delay_seconds(attempt, base_seconds=60, max_seconds=600)
        for attempt in range(1, 6)
    ]
    assert delays == [60, 120, 240, 480, 600]


def test_retry_jitter_is_deterministic_and_bounded() -> None:
    kwargs = {"base_seconds": 300, "max_seconds": 3600, "jitter_ratio": 0.5}
    first = scheduling.retry_delay_seconds(2, seed="s1:w1", **kwargs)
    again = scheduling.retry_delay_seconds(2, seed="s1:w1", **kwargs)
    other = scheduling.retry_delay_seconds(2, seed="s1:w2", **kwargs)
    assert first == again  # deterministic, so tests can assert exact values
    assert first != other  # but spread across windows, so retries do not herd
    assert 600 * 0.5 <= first <= 600
    assert first >= 1


def test_retry_delay_is_never_zero_or_negative() -> None:
    assert scheduling.retry_delay_seconds(0, base_seconds=0, max_seconds=0) >= 1
    assert scheduling.retry_delay_seconds(99, base_seconds=10, max_seconds=10) == 10


# ══════════════════════════════════════════════════════════════════════════════
# Provider catalogue
# ══════════════════════════════════════════════════════════════════════════════
def test_provider_catalogue_is_complete_and_honest() -> None:
    keys = set(scheduling.SCHEDULING_PROVIDERS)
    assert {"none", "manual", "external_cron", "systemd_timer", "platform_scheduler"} <= keys
    assert scheduling.DEFAULT_PROVIDER == "none"

    external = scheduling.SCHEDULING_PROVIDERS["external_cron"]
    # The current hosting is *not* assumed to provide cron, and nothing is silently purchased.
    assert external.available_on_current_hosting is False
    assert external.requires_external_service is True
    assert "not provisioned" in external.notes.lower()

    platform = scheduling.SCHEDULING_PROVIDERS["platform_scheduler"]
    assert platform.available_on_current_hosting is None
    assert "purchase" in platform.cost_assumption.lower()

    manual = scheduling.SCHEDULING_PROVIDERS["manual"]
    assert manual.available_on_current_hosting is True
    assert "app.workers.scheduler --once" in manual.invocation


def test_unknown_provider_fails_closed_instead_of_behaving_like_none() -> None:
    spec, problem = scheduling.resolve_provider("cron-magic")
    assert spec is None
    assert "unknown scheduling provider" in problem
    assert scheduling.resolve_provider("none")[0] is not None
    assert scheduling.resolve_provider(None)[0].key == "none"
    assert scheduling.resolve_provider("  External_Cron  ")[0].key == "external_cron"


def test_describe_schedule_window_reports_latest_and_next() -> None:
    spec = scheduling.ScheduleSpec.from_values(
        cadence="interval", interval_minutes=60, anchor_at=_dt(2026, 11, 20, 0, 0)
    )
    described = scheduling.describe_schedule_window(spec, _dt(2026, 11, 20, 10, 30))
    assert described["latest_window"]["window_key"] == "i:20261120T1000Z"
    assert described["next_window_at"] == "2026-11-20T11:00:00+00:00"
    assert described["next_window"]["window_key"] == "i:20261120T1100Z"


def test_window_keys_are_unique_within_a_day_for_daily_and_interval() -> None:
    daily = scheduling.ScheduleSpec.from_values(
        cadence="daily", timezone="Europe/Berlin", daily_at="02:30"
    )
    keys = [
        w.key
        for w in scheduling.windows_since(
            daily, _dt(2026, 10, 24, 0, 0), _dt(2026, 10, 26, 0, 0)
        )
    ]
    assert len(keys) == len(set(keys))

    interval = scheduling.ScheduleSpec.from_values(
        cadence="interval", interval_minutes=5, anchor_at=_dt(2026, 10, 25, 0, 0)
    )
    keys = [
        w.key
        for w in scheduling.windows_since(
            interval, _dt(2026, 10, 25, 0, 0), _dt(2026, 10, 25, 23, 0)
        )
    ]
    # 00:00 through 23:00 inclusive at a five-minute cadence.
    assert len(keys) == len(set(keys)) == 277
