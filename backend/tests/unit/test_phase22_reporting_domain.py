"""Phase 22 unit tests — time windows, the report catalogue, canonical hashing and rendering.

These are the parts of reporting that are pure functions, and they are exactly the parts where a quiet bug
is most expensive: a window off by one day, a section list that silently accepts a name it does not
implement, or a hash that changes between two identical payloads. Each group below pins one of those.
"""

from __future__ import annotations

import csv
import io
import json
from datetime import date, datetime, timezone

import pytest
from app.reporting import windows
from app.reporting.catalogue import (
    CLIENT_ALLOWED_KINDS,
    REPORT_KINDS,
    REPORT_SECTIONS,
    SECTION_ORDER,
    sections_for,
    validate_sections,
)
from app.reporting.windows import MAX_WINDOW_DAYS, WINDOW_PRESETS, WindowError, resolve_window
from app.services.reporting_service import (
    CLIENT_FORBIDDEN_FIELDS,
    canonical_json,
    content_sha256,
    render_csv,
)

# ── Windows ─────────────────────────────────────────────────────────────────


def test_a_window_is_half_open_so_consecutive_windows_never_double_count() -> None:
    """The single most important property: ``[start, end)``, and the two ends meet exactly."""
    # "Last 7 days" ending 10 March covers the local calendar days 4..10 March inclusive, and its exclusive
    # end is therefore the first instant of 11 March — which is exactly where the next window begins.
    first = resolve_window(preset="last_7_days", timezone_name="UTC", today=date(2026, 3, 10))
    second = resolve_window(
        preset="custom", start_date="2026-03-11", end_date="2026-03-17", timezone_name="UTC"
    )
    assert (first.start_date, first.end_date) == (date(2026, 3, 4), date(2026, 3, 10))
    assert first.end == second.start, "an event at the boundary belongs to exactly one window"
    # An event at exactly `end` is *not* in the window; the same instant is in the next one.
    assert not first.contains(first.end)
    assert second.contains(first.end)
    assert first.contains(first.start)
    assert not first.contains(None), "an unknown time is never 'inside' a window"


def test_window_uses_the_named_zone_not_the_server_zone() -> None:
    """Kabul is UTC+04:30 with no DST: the same local day starts at a different instant than UTC."""
    kabul = resolve_window(
        preset="custom", start_date="2026-03-01", end_date="2026-03-01", timezone_name="Asia/Kabul"
    )
    utc = resolve_window(
        preset="custom", start_date="2026-03-01", end_date="2026-03-01", timezone_name="UTC"
    )
    assert kabul.start == datetime(2026, 2, 28, 19, 30, tzinfo=timezone.utc)
    assert utc.start == datetime(2026, 3, 1, 0, 0, tzinfo=timezone.utc)
    # A one-day window is one day in *both* zones: the offset shifts the boundary, not the length.
    assert kabul.end - kabul.start == utc.end - utc.start


def test_window_handles_a_dst_transition() -> None:
    """Europe/London spans a clock change inside this window; the interval is still exact in UTC.

    The 2026 spring transition is 29 March. A 29 March local midnight is UTC, and 30 March local midnight is
    23:00 UTC on the 29th, so the 24-hour local day is 23 hours long — proving the resolution goes through
    ``zoneinfo`` rather than adding fixed offsets.
    """
    window = resolve_window(
        preset="custom", start_date="2026-03-29", end_date="2026-03-29", timezone_name="Europe/London"
    )
    assert window.start == datetime(2026, 3, 29, 0, 0, tzinfo=timezone.utc)
    assert window.end == datetime(2026, 3, 29, 23, 0, tzinfo=timezone.utc)
    assert window.end - window.start == windows.timedelta(hours=23)


def test_presets_resolve_to_the_documented_calendar_days() -> None:
    today = date(2026, 5, 15)
    assert resolve_window(preset="last_7_days", today=today).days == 7
    assert resolve_window(preset="last_30_days", today=today).days == 30
    assert resolve_window(preset="last_90_days", today=today).days == 90
    assert resolve_window(preset="last_7_days", today=today).start_date == date(2026, 5, 9)
    month = resolve_window(preset="month_to_date", today=today)
    assert (month.start_date, month.end_date) == (date(2026, 5, 1), date(2026, 5, 15))
    quarter = resolve_window(preset="quarter_to_date", today=today)
    assert quarter.start_date == date(2026, 4, 1)
    year = resolve_window(preset="year_to_date", today=today)
    assert year.start_date == date(2026, 1, 1)
    assert set(WINDOW_PRESETS) >= {"last_7_days", "last_30_days", "last_90_days", "custom"}


def test_a_default_window_is_applied_and_labelled() -> None:
    window = resolve_window(today=date(2026, 5, 15))
    assert window.days == windows.DEFAULT_WINDOW_DAYS
    assert window.preset == "last_30_days", "the payload must say which window was actually used"


@pytest.mark.parametrize(
    "kwargs, message_fragment",
    [
        ({"preset": "last_forever"}, "Unknown window preset"),
        ({"preset": "custom"}, "needs both"),
        ({"preset": "custom", "start_date": "2026-05-10", "end_date": "2026-05-01"}, "before"),
        ({"preset": "custom", "start_date": "not-a-date", "end_date": "2026-05-01"}, "ISO date"),
        ({"timezone_name": "Mars/Olympus"}, "Unknown timezone"),
        (
            {"preset": "custom", "start_date": "2020-01-01", "end_date": "2026-01-01"},
            "maximum",
        ),
    ],
)
def test_an_unresolvable_window_is_refused_with_a_useful_message(
    kwargs: dict[str, object], message_fragment: str
) -> None:
    with pytest.raises(WindowError, match=message_fragment):
        resolve_window(today=date(2026, 5, 15), **kwargs)  # type: ignore[arg-type]


def test_the_window_ceiling_is_large_but_finite() -> None:
    assert MAX_WINDOW_DAYS >= 365, "a year must be reportable"
    assert MAX_WINDOW_DAYS < 3650, "an unbounded window would be a table scan in disguise"
    with pytest.raises(WindowError, match="maximum"):
        resolve_window(
            preset="custom",
            start_date=date(2026, 1, 1),
            end_date=date(2026, 1, 1) + windows.timedelta(days=MAX_WINDOW_DAYS),
        )


def test_the_window_payload_states_the_interval_convention() -> None:
    payload = resolve_window(preset="last_30_days", today=date(2026, 5, 15)).as_payload()
    assert payload["interval"] == "half_open"
    assert payload["timezone"] == "UTC"
    assert payload["days"] == 30
    assert payload["start"] < payload["end"]


def test_a_naive_stored_timestamp_is_treated_as_utc_not_as_local() -> None:
    """The platform's convention (``ensure_utc``) is that a naive column value is UTC; the window agrees."""
    window = resolve_window(
        preset="custom", start_date="2026-03-01", end_date="2026-03-01", timezone_name="UTC"
    )
    naive = datetime(2026, 3, 1, 12, 0)  # no tzinfo
    assert window.contains(naive)


# ── Catalogue ───────────────────────────────────────────────────────────────


def test_every_section_belongs_to_at_least_one_kind_and_the_order_is_closed() -> None:
    assert set(REPORT_SECTIONS) == set(SECTION_ORDER), "a declared section must be renderable, in order"
    for name, kinds in REPORT_SECTIONS.items():
        assert kinds, f"section '{name}' belongs to no report kind"
        assert set(kinds) <= set(REPORT_KINDS), f"section '{name}' names an unknown kind"


def test_default_sections_per_kind_are_non_empty_and_in_canonical_order() -> None:
    for kind in REPORT_KINDS:
        chosen = sections_for(kind)
        assert chosen, f"a '{kind}' report with no sections answers nothing"
        assert list(chosen) == [name for name in SECTION_ORDER if name in chosen]


def test_requested_sections_are_canonicalised_not_trusted() -> None:
    # Order in the request never leaks into the payload, so two identical reports hash identically.
    assert validate_sections("quality", ["improvement", "quality_detail"]) == (
        "quality_detail",
        "improvement",
    )
    # Narrowing is allowed…
    assert validate_sections("executive", ["sla_compliance"]) == ("sla_compliance",)
    # …widening is not.
    with pytest.raises(ValueError, match="do not belong"):
        validate_sections("quality", ["portfolio_health"])
    with pytest.raises(ValueError, match="Unknown report section"):
        validate_sections("quality", ["not_a_section"])


def test_a_client_may_only_ever_request_the_client_report() -> None:
    assert CLIENT_ALLOWED_KINDS == ("client_delivery",)


# ── Hashing and rendering ───────────────────────────────────────────────────


def test_the_content_hash_is_independent_of_key_order_and_formatting() -> None:
    left = {"b": 2, "a": [1, {"z": None, "y": "x"}]}
    right = {"a": [1, {"y": "x", "z": None}], "b": 2}
    assert canonical_json(left) == canonical_json(right)
    assert content_sha256(left) == content_sha256(right)
    # A different value is a different hash.
    assert content_sha256({"a": 1}) != content_sha256({"a": 2})


def test_nan_is_refused_rather_than_hashed() -> None:
    with pytest.raises(ValueError):
        canonical_json({"x": float("nan")})


def test_csv_export_is_formula_injection_safe_and_preserves_unicode() -> None:
    report = {
        "report_kind": "project",
        "title": "=HYPERLINK(\"http://evil\")",  # a cell that would execute in a spreadsheet
        "persian": "گزارش پروژه",
        "window": {"start_date": "2026-03-01", "end_date": "2026-03-31"},
    }
    raw = render_csv(report)
    assert raw.startswith("\ufeff".encode("utf-8")), "a BOM keeps Excel from mangling Persian text"
    text = raw.decode("utf-8-sig")
    rows = list(csv.reader(io.StringIO(text)))
    assert rows[0] == ["path", "value"]
    values = dict(rows[1:])
    assert values["title"].startswith("'="), "the formula prefix must be defused"
    assert values["persian"] == "گزارش پروژه"
    assert values["window.start_date"] == "2026-03-01"


def test_csv_export_flattens_nested_lists_with_indexed_paths() -> None:
    report = {"items": [{"name": "a"}, {"name": "b"}]}
    values = dict(csv.reader(io.StringIO(render_csv(report).decode("utf-8-sig"))))
    assert values["items[0].name"] == "a"
    assert values["items[1].name"] == "b"


def test_the_client_forbidden_field_list_is_not_empty_and_names_real_levers() -> None:
    """The privacy test iterates this set, so it must actually contain the dangerous names."""
    for name in ("internal_notes", "reviewer_name", "explanation", "assignee_id", "sla_calendar_id"):
        assert name in CLIENT_FORBIDDEN_FIELDS


def test_json_round_trips_through_the_canonical_form() -> None:
    payload = {"a": [1, 2, 3], "b": {"c": "d"}}
    assert json.loads(canonical_json(payload)) == payload


# ---------------------------------------------------------------------------
# Phase 38.1 — completion can never exceed 100%
# ---------------------------------------------------------------------------
#
# Found by capturing the running application: the executive portfolio report showed
# "110.4%" for a project of 77 source / 85 target words and "173.0%" for 215 / 372.
# The per-project row called `_pct(*words[pid])` where `words` stores `(total, done)`
# but `_pct` takes `(numerator, denominator)`, so it computed total/done. The
# aggregate above it used the same `_pct` correctly with `(done_words, total_words)`,
# which is why the headline read 63.9% while the rows around it were impossible.


def test_pct_takes_numerator_first_so_completion_is_done_over_total() -> None:
    from app.services.reporting_service import _pct

    assert _pct(77, 85) == 90.59  # done=77 of total=85
    assert _pct(85, 77) == 110.39  # the inverted order that produced the defect


def test_completion_never_exceeds_one_hundred_percent() -> None:
    """A translation cannot be more than fully translated.

    ``_pct`` is a bare ratio and will happily return 110.4 for a numerator larger
    than its denominator, so the guard has to be the caller passing them in the
    documented order. This pins the contract for the two real seeded projects.
    """
    from app.services.reporting_service import _pct

    # (total, done) as stored by the grouped word query. These are the two real seeded
    # projects: Atteridge 85 total / 77 done, Northbridge 372 total / 215 done.
    for total, done in ((85, 77), (372, 215), (85, 85), (0, 0)):
        if total <= 0:
            assert _pct(done, total) is None  # an empty scope is None, never 0.0
            continue
        value = _pct(done, total)
        assert value is not None
        assert 0.0 <= value <= 100.0, f"{done}/{total} produced {value}%"


def test_pct_returns_none_for_an_empty_denominator() -> None:
    """'No documents' and 'zero percent done' are different facts."""
    from app.services.reporting_service import _pct

    assert _pct(0, 0) is None
    assert _pct(5, 0) is None
