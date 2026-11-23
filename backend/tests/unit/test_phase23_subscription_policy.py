"""Phase 23 — the subscription policy module, without a database.

This suite owns the *authority matrix* and the *definition boundary*. Both are security-relevant, so the
tests are written as pinning tests: each one states the rule in words and then fails if the implementation
drifts from it. Nothing here needs a session, a tenant or a clock.
"""

from __future__ import annotations

from datetime import UTC as UTC_REF
from datetime import date, datetime, timedelta

import pytest
from app.reporting import subscriptions as subs
from app.reporting.subscriptions import (
    DefinitionInput,
    SubscriptionPolicyError,
    authority_for,
    build_definition,
    build_recipient_plan,
    delivery_idempotency_key,
    notification_idempotency_key,
    parse_delivery_key,
    require_authoring,
)

ADMIN = authority_for("admin")
PLATFORM_ADMIN = authority_for("platform_admin")
PM = authority_for("pm")


def _definition(authority=ADMIN, **overrides) -> object:
    values = dict(
        subscription_key="monthly-exec",
        name="Monthly executive pack",
        description="The board pack.",
        report_kind="executive",
        window_preset="calendar_month",
        cadence="monthly",
        timezone="UTC",
        daily_at="06:00",
        day_of_month=1,
        channels=["in_app"],
        recipient_mode="explicit",
        recipients=["11111111-1111-1111-1111-111111111111"],
    )
    values.update(overrides)
    return build_definition(DefinitionInput(**values), authority=authority)


# ── The authority matrix ────────────────────────────────────────────────────
def test_admins_may_author_every_subscribable_kind_organisation_wide() -> None:
    for authority in (ADMIN, PLATFORM_ADMIN):
        assert authority.allowed_kinds == frozenset(subs.SUBSCRIBABLE_KINDS)
        assert authority.can_manage_organisation_wide
        assert authority.can_manually_run
        assert authority.can_pause_resume_revoke
        assert authority.can_read


def test_a_pm_may_author_project_shaped_kinds_only_and_may_not_run_by_hand() -> None:
    assert PM.allowed_kinds == frozenset({"project", "client_delivery"})
    assert PM.can_manage_project_scoped
    assert not PM.can_manage_organisation_wide
    assert not PM.can_manually_run, "a manual run writes evidence and distributes it; that is admin work"
    assert PM.can_pause_resume_revoke


@pytest.mark.parametrize("role", ["reviewer", "translator", "client", "", "Admin", "root"])
def test_every_other_role_carries_no_authoring_authority(role: str) -> None:
    authority = authority_for(role)
    assert authority.allowed_kinds == frozenset()
    assert not (
        authority.can_read
        or authority.can_manage_project_scoped
        or authority.can_manage_organisation_wide
        or authority.can_manually_run
        or authority.can_pause_resume_revoke
    )


def test_a_pm_cannot_subscribe_the_organisation_to_an_executive_report() -> None:
    with pytest.raises(SubscriptionPolicyError) as excinfo:
        require_authoring(PM, kind="executive", project_id=None)
    assert "may not subscribe to a 'executive' report" in " ".join(excinfo.value.problems)


def test_a_pm_cannot_smuggle_a_project_id_into_an_organisation_wide_kind() -> None:
    with pytest.raises(SubscriptionPolicyError) as excinfo:
        require_authoring(ADMIN, kind="quality", project_id="22222222-2222-2222-2222-222222222222")
    assert any("must not name a project" in problem for problem in excinfo.value.problems)


def test_project_scoped_kinds_require_a_project() -> None:
    for kind in sorted(subs.PROJECT_SCOPED_KINDS):
        with pytest.raises(SubscriptionPolicyError) as excinfo:
            require_authoring(ADMIN, kind=kind, project_id=None)
        assert any("requires a project_id" in problem for problem in excinfo.value.problems)


def test_only_client_delivery_is_client_receivable() -> None:
    assert subs.CLIENT_AUDIENCE_KINDS == frozenset({"client_delivery"})
    for kind in subs.SUBSCRIBABLE_KINDS:
        allowed = kind in subs.CLIENT_AUDIENCE_KINDS
        assert (subs.ROLE_TOKEN_PROJECT_CLIENTS in subs._ROLE_TOKEN_KINDS) is True  # token exists
        assert allowed == (kind in subs._ROLE_TOKEN_KINDS[subs.ROLE_TOKEN_PROJECT_CLIENTS])


def test_the_operational_kind_exists_and_is_admin_only() -> None:
    assert "operational" in subs.SUBSCRIBABLE_KINDS
    assert "operational" in subs.ADMIN_ONLY_AUTHORING_KINDS
    assert "operational" not in PM.allowed_kinds


def test_the_catalogue_never_offers_a_kind_the_actor_cannot_author() -> None:
    admin_view = subs.catalogue(ADMIN)
    pm_view = subs.catalogue(PM)
    assert {k["key"] for k in admin_view["report_kinds"] if k["authorable"]} == set(
        subs.SUBSCRIBABLE_KINDS
    )
    pm_authorable = {k["key"] for k in pm_view["report_kinds"] if k["authorable"]}
    assert pm_authorable == set(PM.allowed_kinds)
    # Kinds the actor cannot author are still listed, so the UI can explain why rather than hide the gap.
    assert {k["key"] for k in pm_view["report_kinds"]} == set(subs.SUBSCRIBABLE_KINDS)
    assert pm_view["authority"]["can_manually_run"] is False
    assert admin_view["authority"]["can_manually_run"] is True


# ── The definition boundary ─────────────────────────────────────────────────
def test_a_valid_definition_builds_and_projects_its_cadence() -> None:
    definition = _definition()
    assert definition.report_kind == "executive"
    assert definition.channels == ("in_app",)
    assert definition.recipient_plan.mode == "explicit"
    assert definition.period.preset == "calendar_month"
    assert definition.spec.cadence == "monthly"


def test_in_app_is_implied_even_when_only_email_is_requested() -> None:
    definition = _definition(channels=["email"])
    assert definition.channels == ("in_app", "email")


def test_channels_are_normalised_into_a_stable_order() -> None:
    assert _definition(channels=["email", "in_app"]).channels == ("in_app", "email")


@pytest.mark.parametrize(
    ("overrides", "fragment"),
    [
        ({"subscription_key": ""}, "subscription_key is required"),
        ({"subscription_key": "Not A Slug"}, "lowercase letters"),
        ({"name": "   "}, "name is required"),
        ({"channels": ["carrier_pigeon"]}, "unknown channel"),
        ({"window_preset": "fortnightly"}, "window_preset must be one of"),
        ({"window_days": 0, "window_preset": "relative"}, "window_days must be between"),
        ({"window_days": 10_000, "window_preset": "relative"}, "window_days must be between"),
        ({"window_end_offset_days": 99_999}, "window_end_offset_days"),
        ({"recipient_mode": "everyone"}, "recipient_mode must be one of"),
        ({"recipients": []}, "at least one recipient"),
        ({"recipients": ["org_admins"]}, "role tokens are only valid with recipient_mode='role'"),
        ({"catch_up_policy": "imagine"}, "catch_up_policy"),
        ({"max_attempts": 0}, "max_attempts"),
        ({"max_attempts": 10_000}, "max_attempts"),
        ({"max_catchup_hours": 10_000}, "max_catchup_hours"),
        ({"retry_base_seconds": 5_000}, "retry_base_seconds"),
        ({"daily_at": "07:75"}, "24-hour wall-clock time"),
    ],
)
def test_the_definition_boundary_refuses_bad_input_with_its_reason(
    overrides: dict, fragment: str
) -> None:
    with pytest.raises(SubscriptionPolicyError) as excinfo:
        _definition(**overrides)
    joined = " ".join(excinfo.value.problems)
    assert fragment in joined, joined


def test_a_missing_definition_reports_every_problem_at_once() -> None:
    with pytest.raises(SubscriptionPolicyError) as excinfo:
        build_definition(DefinitionInput(), authority=ADMIN)
    joined = " ".join(excinfo.value.problems)
    for fragment in (
        "subscription_key is required",
        "name is required",
        "report_kind must be one of",
    ):
        assert fragment in joined


def test_the_definition_is_bounded() -> None:
    assert subs.MAX_RECIPIENTS == 50
    assert subs.MAX_SECTIONS == 12
    assert subs.MAX_SUBSCRIPTION_KEY_LENGTH == 64
    with pytest.raises(SubscriptionPolicyError) as excinfo:
        _definition(recipients=[f"user-{index}" for index in range(subs.MAX_RECIPIENTS + 1)])
    assert any("at most 50 recipients" in problem for problem in excinfo.value.problems)


def test_duplicate_recipients_are_collapsed_not_counted_twice() -> None:
    plan = build_recipient_plan(
        mode="explicit",
        recipients=["a", "a", " b ", "b", ""],
        kind="executive",
        project_id=None,
        problems=[],
    )
    assert plan.entries == ("a", "b")


def test_a_client_delivery_subscription_cannot_be_authored_without_a_project() -> None:
    problems: list[str] = []
    build_recipient_plan(
        mode="role",
        recipients=[subs.ROLE_TOKEN_PROJECT_CLIENTS],
        kind="client_delivery",
        project_id=None,
        problems=problems,
    )
    assert any("requires a project_id" in problem for problem in problems)


def test_role_tokens_cannot_cross_audiences() -> None:
    problems: list[str] = []
    build_recipient_plan(
        mode="role",
        recipients=[subs.ROLE_TOKEN_PROJECT_CLIENTS],
        kind="quality",
        project_id=None,
        problems=problems,
    )
    assert any("cannot receive a 'quality' report" in problem for problem in problems)


def test_unknown_role_tokens_are_refused_with_the_allowed_set() -> None:
    problems: list[str] = []
    build_recipient_plan(
        mode="role", recipients=["board"], kind="executive", project_id=None, problems=problems
    )
    joined = " ".join(problems)
    assert "unknown recipient role token(s): board" in joined
    for token in subs.ROLE_TOKENS:
        assert token in joined


# ── Reporting periods ───────────────────────────────────────────────────────
def test_calendar_month_resolves_to_the_previous_month() -> None:
    period = subs.ReportingPeriod(preset="calendar_month")
    assert period.resolve(run_date=date(2026, 3, 1), timezone_name="UTC") == (
        date(2026, 2, 1),
        date(2026, 2, 28),
    )


def test_calendar_month_wraps_across_a_year_boundary() -> None:
    period = subs.ReportingPeriod(preset="calendar_month")
    assert period.resolve(run_date=date(2027, 1, 1), timezone_name="UTC") == (
        date(2026, 12, 1),
        date(2026, 12, 31),
    )


def test_calendar_month_respects_an_end_offset() -> None:
    period = subs.ReportingPeriod(preset="calendar_month", window_end_offset_days=5)
    # Run on 5 April, minus 5 days = 31 March. March ended only 5 days ago, so it is *inside* the offset
    # and the report covers February. Off-by-one here would silently ship a month that had not closed yet.
    assert period.resolve(run_date=date(2026, 4, 5), timezone_name="UTC") == (
        date(2026, 2, 1),
        date(2026, 2, 28),
    )
    # An offset of 4 leaves March eligible again, which pins the boundary from the other side.
    assert subs.ReportingPeriod(
        preset="calendar_month", window_end_offset_days=4
    ).resolve(run_date=date(2026, 4, 5), timezone_name="UTC") == (
        date(2026, 3, 1),
        date(2026, 3, 31),
    )


def test_the_relative_period_is_inclusive_and_deterministic() -> None:
    period = subs.ReportingPeriod(preset="relative", window_days=30)
    start, end = period.resolve(run_date=date(2026, 4, 1), timezone_name="UTC")
    assert (end - start).days + 1 == 30
    assert end == date(2026, 4, 1)
    assert period.resolve(run_date=date(2026, 4, 1), timezone_name="Asia/Kabul") == (start, end)


def test_the_period_rule_is_stored_as_a_rule_not_as_dates() -> None:
    payload = subs.ReportingPeriod(preset="relative", window_days=7).to_dict()
    assert "start_date" not in payload and "end_date" not in payload
    assert payload["window_preset"] == "relative"
    assert "7 days" in payload["description"]


# ── Idempotency keys ────────────────────────────────────────────────────────
def test_the_delivery_key_round_trips_through_the_parser() -> None:
    key = delivery_idempotency_key(
        subscription_id="sub-1", execution_id="exec-1", user_id="user-1", channel="email"
    )
    assert key == "rsub:sub-1:exec-1:user-1:email"
    assert parse_delivery_key(key) == ("sub-1", "exec-1", "user-1", "email")


def test_the_delivery_key_is_stable_for_an_execution_and_changes_with_the_channel() -> None:
    base = dict(subscription_id="sub-1", execution_id="exec-1", user_id="user-1")
    first = delivery_idempotency_key(**base, channel="in_app")
    assert delivery_idempotency_key(**base, channel="in_app") == first
    assert delivery_idempotency_key(**base, channel="email") != first
    # A new execution is a new key, which is what makes a retry safe and a new window distinct.
    assert delivery_idempotency_key(**{**base, "execution_id": "exec-2"}, channel="in_app") != first


def test_the_notification_key_is_distinct_from_the_delivery_keys() -> None:
    notification = notification_idempotency_key(
        subscription_id="sub-1", execution_id="exec-1", user_id="user-1"
    )
    assert notification == "rsubn:sub-1:exec-1:user-1"
    assert notification != delivery_idempotency_key(
        subscription_id="sub-1", execution_id="exec-1", user_id="user-1", channel="in_app"
    )
    assert parse_delivery_key(notification) is None


def test_a_key_carries_no_address_and_no_content() -> None:
    key = delivery_idempotency_key(
        subscription_id="sub-1", execution_id="exec-1", user_id="user-1", channel="email"
    )
    for secret in ("@", "example.com", "Subject", "Executive summary"):
        assert secret not in key


def test_an_over_long_key_falls_back_to_a_hash_and_is_then_unparseable() -> None:
    key = delivery_idempotency_key(
        subscription_id="s" * 60, execution_id="e" * 60, user_id="u" * 60, channel="email"
    )
    assert len(key) <= subs.MAX_IDEMPOTENCY_KEY_LENGTH
    assert key.startswith("rsubd:")
    # Deliberate: a truncated or re-parsed hash could point at the wrong execution, so the worker treats it
    # as "not a scheduled-report delivery" and falls back to its ordinary checks.
    assert parse_delivery_key(key) is None


@pytest.mark.parametrize(
    "key",
    [
        "",
        "not-a-key",
        "rsub:too:few",
        "rsub:has:too:many:parts:here",
        "other:sub:exec:user:email",
        "rsub:sub:exec:user:carrier_pigeon",
        "rsub::exec:user:email",
        "rsub:sub::user:email",
        "rsub:sub:exec::email",
        "notification:sub:exec:user",
    ],
)
def test_the_parser_rejects_everything_that_is_not_a_phase23_key(key: str) -> None:
    assert parse_delivery_key(key) is None


def test_the_outbox_rewrites_a_phase23_notification_key_into_a_parsable_delivery_key() -> None:
    """The key the outbox stores is the one the delivery worker parses back — nothing else will do.

    Phase 19 scopes a delivery key by appending ``:{channel}``. A Phase 23 notification key is already
    per-recipient and its *delivery* key is the parsing contract the delivery-time re-authorisation depends
    on, so the outbox must rewrite ``rsubn:`` to ``rsub:…:{channel}`` rather than suffix the whole thing.
    Suffixing would leave every scheduled report unparseable, silently disabling the second authorisation
    check while every test that only looked at statuses still passed.
    """
    from app.services import notification_outbox

    notification_key = notification_idempotency_key(
        subscription_id="sub-1", execution_id="exec-1", user_id="user-1"
    )
    for channel in ("in_app", "email"):
        stored = notification_outbox._scoped_idempotency_key(notification_key, channel)
        assert stored == delivery_idempotency_key(
            subscription_id="sub-1", execution_id="exec-1", user_id="user-1", channel=channel
        ), stored
        assert parse_delivery_key(stored) == ("sub-1", "exec-1", "user-1", channel)

    # An already-scoped Phase 23 delivery key is not suffixed a second time.
    delivery_key = delivery_idempotency_key(
        subscription_id="sub-1", execution_id="exec-1", user_id="user-1", channel="in_app"
    )
    assert notification_outbox._scoped_idempotency_key(delivery_key, "in_app") == delivery_key

    # An ordinary Phase 19 key keeps its existing behaviour.
    plain = notification_outbox._scoped_idempotency_key("notification:abc", "in_app")
    assert plain == "notification:abc:in_app"


def test_delivery_keys_are_bounded_and_unique_across_a_realistic_run() -> None:
    keys = {
        delivery_idempotency_key(
            subscription_id=f"sub-{index % 3}",
            execution_id=f"exec-{index}",
            user_id=f"user-{index % 7}",
            channel="in_app",
        )
        for index in range(200)
    }
    assert len(keys) == 200
    assert all(len(key) <= subs.MAX_IDEMPOTENCY_KEY_LENGTH for key in keys)


# ── Status vocabulary and condition wording ─────────────────────────────────
def test_only_active_is_plannable() -> None:
    assert subs.PLANNABLE_STATUSES == frozenset({subs.STATUS_ACTIVE})
    assert set(subs.SUBSCRIPTION_STATUSES) == {"active", "paused", "revoked"}


def test_condition_label_tells_the_truth_about_email() -> None:
    deferred = subs.condition_label(status="active", email_configured=False, has_email_channel=True)
    assert "email is deferred" in deferred
    in_app_only = subs.condition_label(
        status="active", email_configured=False, has_email_channel=False
    )
    assert "runs only when the reporting tick is invoked" in in_app_only
    assert "no scheduler" in in_app_only


def test_condition_label_marks_revoked_as_terminal() -> None:
    assert "never run again" in subs.condition_label(
        status="revoked", email_configured=True, has_email_channel=True
    )
    assert "recorded as missed" in subs.condition_label(
        status="paused", email_configured=True, has_email_channel=True
    )


# ── Catch-up bounds ─────────────────────────────────────────────────────────
def test_catch_up_defaults_are_bounded_and_stated() -> None:
    definition = _definition()
    assert 0 <= definition.max_catchup_hours <= subs.MAX_CATCHUP_HOURS
    assert 1 <= definition.max_attempts <= subs.MAX_ATTEMPTS_CEILING


def test_a_catch_up_window_cannot_exceed_the_stated_ceiling() -> None:
    with pytest.raises(SubscriptionPolicyError) as excinfo:
        _definition(max_catchup_hours=subs.MAX_CATCHUP_HOURS + 1)
    assert any("max_catchup_hours" in problem for problem in excinfo.value.problems)
    # The ceiling itself is permitted: the bound is inclusive, as the 422 message states.
    assert _definition(max_catchup_hours=subs.MAX_CATCHUP_HOURS).max_catchup_hours == (
        subs.MAX_CATCHUP_HOURS
    )


def test_retry_backoff_never_exceeds_its_maximum() -> None:
    definition = _definition()
    assert 1 <= definition.retry_base_seconds <= definition.retry_max_seconds
    with pytest.raises(SubscriptionPolicyError) as excinfo:
        _definition(retry_base_seconds=60, retry_max_seconds=30)
    assert any("retry_max_seconds" in problem for problem in excinfo.value.problems)


ANCHOR = datetime(2026, 1, 1, tzinfo=UTC_REF)


def test_an_interval_cadence_requires_an_explicit_anchor() -> None:
    """No hidden ``now()``: an interval without a stored anchor would mean something different every run."""
    with pytest.raises(SubscriptionPolicyError) as excinfo:
        _definition(cadence="interval", interval_minutes=60, day_of_month=None)
    assert any("anchor_at is required" in problem for problem in excinfo.value.problems)


def test_the_anchor_is_stable_across_identical_definitions() -> None:
    def build():
        return _definition(
            cadence="interval",
            interval_minutes=60,
            day_of_month=None,
            anchor_at=ANCHOR,
        )

    assert build().spec.to_dict() == build().spec.to_dict()
    assert build().anchor_at == ANCHOR


def test_a_definition_is_immutable_once_built() -> None:
    definition = _definition()
    with pytest.raises(Exception):
        definition.name = "changed"  # type: ignore[misc]


def test_window_presets_include_the_phase22_set() -> None:
    for preset in ("last_7_days", "last_30_days", "month_to_date", "year_to_date"):
        assert preset in subs.WINDOW_PRESETS
    assert subs.DEFAULT_WINDOW_PRESET == "calendar_month"


def test_a_phase22_preset_resolves_to_dates_for_the_preview_only() -> None:
    period = subs.ReportingPeriod(preset="last_7_days")
    start, end = period.resolve(run_date=date(2026, 5, 10), timezone_name="UTC")
    assert (end - start) == timedelta(days=6)
    assert end == date(2026, 5, 10)
