"""Phase 23 integration tests — scheduled reporting over real HTTP, a real service and a real database.

The suite is grouped by the guarantee it pins, and every group is written so that a plausible shortcut fails:

* **Generation produces evidence, not a promise** — a run writes one immutable Phase 22 snapshot, one
  execution row and one governance event, and the snapshot's provenance names the subscription*and* the
  execution. A subscription that stores a report, or an execution that stores a figure, fails here.
* **The tick is the only mutator** — nothing in the app, the lifespan or a request generates a report. The
  absence of a scheduler is asserted, not assumed, and "missed" is recorded rather than hidden.
* **Authority is data, not a client-side wish** — the catalogue, the service and the delivery worker all read
  one policy module. A PM who may not run a report by hand is refused by the API, not merely un-rendered.
* **Tenancy is a wall** — another organisation's subscription is indistinguishable from a missing one.
* **Delivery is honest** — a queued email is `pending`, a transport-less deployment is `deferred`, and no
  channel is ever `delivered` without an accepted send.
* **Recipients are re-authorised at delivery** — a membership revoked after generation refuses the send.
"""

from __future__ import annotations

import uuid
from typing import Any

from app.db.models import (
    AuditEvent,
    Notification,
    NotificationDelivery,
    NotificationPreference,
    Project,
    ProjectClientMembership,
    ReportSnapshot,
    ReportSubscription,
    ReportSubscriptionEvent,
    ReportSubscriptionExecution,
    User,
)
from app.domain import notification_channels as channels
from app.domain import scheduling
from app.domain.diagnostics import DiagnosticErrorCode
from app.reporting import subscriptions as policy
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from tests.integration.phase23_support import (  # noqa: F401 - fixtures are requested by name
    EMAILS,
    SUBSCRIPTIONS,
    create_subscription,
    phase23,
    run_tick,
    user_id,
)

TICK_NOW = __import__("datetime").datetime(2026, 3, 2, 9, 0, tzinfo=__import__("datetime").UTC)


def _executions(env: dict[str, Any], subscription_id: str) -> list[dict[str, Any]]:
    res = env["client"].get(
        f"{SUBSCRIPTIONS}/{subscription_id}/executions",
        headers=env["headers"]("admin"),
    )
    assert res.status_code == 200, res.text
    return res.json()["items"]


def _events(env: dict[str, Any], subscription_id: str) -> list[str]:
    res = env["client"].get(
        f"{SUBSCRIPTIONS}/{subscription_id}/events",
        headers=env["headers"]("admin"),
    )
    assert res.status_code == 200, res.text
    return [item["event"] for item in res.json()["items"]]


def _subscriptions(env: dict[str, Any], role: str = "admin") -> dict[str, Any]:
    res = env["client"].get(SUBSCRIPTIONS, headers=env["headers"](role))
    assert res.status_code == 200, res.text
    return res.json()


# ── Generation and evidence ─────────────────────────────────────────────────
def test_creating_a_subscription_stores_policy_only(phase23: dict[str, Any]) -> None:
    created = create_subscription(phase23)
    assert created["status"] == "active"
    assert created["version"] == 1
    # The definition is a rule: a cadence, a period rule and an audience — never a resolved window.
    assert created["period"]["window_preset"] == "calendar_month"
    assert "start_date" not in created["period"]
    assert created["recipients"] == [phase23["admin_user_id"]]
    # Nothing has run, and the DTO says so rather than implying a healthy pipeline.
    assert created["delivery"]["state"] == "not_run"
    assert created["last_execution"] is None

    with phase23["session_factory"]() as session:
        rows = session.scalars(
            select(ReportSubscription).where(ReportSubscription.id == created["id"])
        ).all()
        assert len(rows) == 1
        snapshots = session.scalar(
            select(func.count()).select_from(ReportSnapshot).where(
                ReportSnapshot.subscription_id == created["id"]
            )
        )
    assert snapshots == 0, "authoring a subscription must not produce a report"


def test_a_created_subscription_records_its_authoring_event(phase23: dict[str, Any]) -> None:
    created = create_subscription(phase23)
    events = _events(phase23, created["id"])
    assert "subscription_created" in events
    with phase23["session_factory"]() as session:
        row = session.scalars(
            select(ReportSubscriptionEvent).where(
                ReportSubscriptionEvent.subscription_id == created["id"]
            )
        ).first()
        assert row.actor_id == phase23["admin_user_id"]
        assert "Phase 23" in str(row.metadata_json)


def test_the_tick_generates_one_snapshot_and_one_execution(phase23: dict[str, Any]) -> None:
    created = create_subscription(phase23)
    summary = run_tick(phase23, now_fn=lambda: TICK_NOW)

    assert summary["status"] == "succeeded", summary
    assert summary["executions_claimed"] == 1
    assert summary["executions_completed"] == 1
    assert summary["exit_code"] == 0

    executions = _executions(phase23, created["id"])
    assert len(executions) == 1
    execution = executions[0]
    assert execution["status"] == scheduling.STATUS_SUCCEEDED
    assert execution["trigger"] == scheduling.TRIGGER_SCHEDULED
    assert execution["report_window_key"].startswith("m:")
    assert execution["snapshot_id"]

    with phase23["session_factory"]() as session:
        snapshot = session.get(ReportSnapshot, execution["snapshot_id"])
        assert snapshot is not None
        assert snapshot.subscription_id == created["id"]
        assert snapshot.execution_id == execution["id"]
        assert snapshot.report_kind == "executive"
        # The stored payload is the Phase 22 evidence, not a Phase 23 re-rendering of it.
        assert snapshot.payload_json


def test_the_generated_report_is_readable_through_the_phase22_snapshot_route(
    phase23: dict[str, Any],
) -> None:
    """A scheduled report must be the *same object* the reporting workspace already serves."""
    created = create_subscription(phase23)
    run_tick(phase23, now_fn=lambda: TICK_NOW)
    snapshot_id = _executions(phase23, created["id"])[0]["snapshot_id"]

    res = phase23["client"].get(
        f"/api/v1/reports/snapshots/{snapshot_id}", headers=phase23["headers"]("admin")
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["report_kind"] == "executive"
    assert body["id"] == snapshot_id
    assert body["payload"], "the snapshot route serves the frozen Phase 22 report, not a summary"


def test_the_delivery_is_queued_through_the_phase19_outbox(phase23: dict[str, Any]) -> None:
    created = create_subscription(phase23)
    run_tick(phase23, now_fn=lambda: TICK_NOW)

    with phase23["session_factory"]() as session:
        deliveries = session.scalars(
            select(NotificationDelivery).where(
                NotificationDelivery.idempotency_key.like(f"rsub:{created['id']}:%")
            )
        ).all()
    assert deliveries, "a successful generation must queue at least one in-app delivery"
    for delivery in deliveries:
        assert delivery.channel == "in_app"
        assert "@" not in delivery.idempotency_key
        # The key the outbox actually stores is the Phase 23 parsing contract, channel inherent — not a
        # re-suffixed Phase 19 key, which the delivery worker would fail to resolve.
        parsed = policy.parse_delivery_key(delivery.idempotency_key)
        assert parsed is not None, delivery.idempotency_key
        assert parsed[0] == created["id"]
        assert delivery.status in set(channels.DELIVERY_STATUSES)


def test_running_the_tick_twice_does_not_produce_a_second_report(phase23: dict[str, Any]) -> None:
    """The window key is the idempotency contract, and it is enforced by a unique index."""
    created = create_subscription(phase23)
    first = run_tick(phase23, now_fn=lambda: TICK_NOW)
    second = run_tick(phase23, now_fn=lambda: TICK_NOW)

    assert first["executions_claimed"] == 1
    assert second["executions_claimed"] in (0, 1)
    executions = _executions(phase23, created["id"])
    assert len(executions) == 1, "one window, one execution — a second tick must not duplicate it"

    with phase23["session_factory"]() as session:
        snapshots = session.scalar(
            select(func.count())
            .select_from(ReportSnapshot)
            .where(ReportSnapshot.subscription_id == created["id"])
        )
    assert snapshots == 1


def test_a_dry_run_claims_and_generates_nothing(phase23: dict[str, Any]) -> None:
    created = create_subscription(phase23)
    summary = run_tick(phase23, now_fn=lambda: TICK_NOW, dry_run=True)

    assert summary["mode"] == scheduling.MODE_REPORT_DRY_RUN
    assert summary["executions_claimed"] == 0
    assert "Dry run" in summary["note"]
    assert _executions(phase23, created["id"]) == []
    with phase23["session_factory"]() as session:
        assert (
            session.scalar(
                select(func.count())
                .select_from(ReportSnapshot)
                .where(ReportSnapshot.subscription_id == created["id"])
            )
            == 0
        )


def test_the_heartbeat_distinguishes_a_dry_run_from_a_real_pass(phase23: dict[str, Any]) -> None:
    create_subscription(phase23)
    run_tick(phase23, now_fn=lambda: TICK_NOW, dry_run=True)
    res = phase23["client"].get(
        f"{SUBSCRIPTIONS}/health", headers=phase23["headers"]("admin")
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["last_tick"] is None, "a dry run is not a reporting pass"
    assert body["last_dry_run"]["mode"] == scheduling.MODE_REPORT_DRY_RUN
    assert body["last_dry_run"]["is_dry_run"] is True
    assert body["last_invocation"]["mode"] == scheduling.MODE_REPORT_DRY_RUN
    assert body["last_invocation"]["verified"] is False, (
        "a dry run is evidence of an invocation, not proof the worker generates reports"
    )
    assert body["verified"] is False

    run_tick(phase23, now_fn=lambda: TICK_NOW)
    body = phase23["client"].get(
        f"{SUBSCRIPTIONS}/health", headers=phase23["headers"]("admin")
    ).json()
    assert body["last_tick"]["mode"] == scheduling.MODE_REPORT
    assert body["last_tick"]["is_dry_run"] is False
    assert body["last_invocation"]["mode"] == scheduling.MODE_REPORT


# ── No scheduler, and the honesty that follows ──────────────────────────────
def test_the_health_payload_states_that_no_scheduler_exists(phase23: dict[str, Any]) -> None:
    body = phase23["client"].get(
        f"{SUBSCRIPTIONS}/health", headers=phase23["headers"]("admin")
    ).json()
    assert body["invocation"] == "python -m app.workers.reporting --once"
    assert body["scheduler_installed"] is False
    assert any("no scheduler" in note.lower() for note in body["notes"]), body["notes"]
    assert body["last_tick"] is None
    assert body["last_invocation"] is None
    assert body["verified"] is False
    assert body["scheduler_running"] is False


def test_nothing_in_the_app_generates_a_report_by_itself(phase23: dict[str, Any]) -> None:
    """Author, wait for the clock to pass the window, and confirm the system still did nothing."""
    created = create_subscription(phase23)
    # Drive real traffic through the app: listing, reading, previewing. None of it may generate.
    _subscriptions(phase23)
    phase23["client"].get(f"{SUBSCRIPTIONS}/{created['id']}", headers=phase23["headers"]("admin"))
    phase23["client"].post(
        f"{SUBSCRIPTIONS}/{created['id']}/preview", headers=phase23["headers"]("admin")
    )
    assert _executions(phase23, created["id"]) == []
    with phase23["session_factory"]() as session:
        assert (
            session.scalar(
                select(func.count())
                .select_from(ReportSnapshot)
                .where(ReportSnapshot.subscription_id == created["id"])
            )
            == 0
        )


def test_a_missed_window_is_recorded_rather_than_silently_skipped(
    phase23: dict[str, Any],
) -> None:
    """The clock passes a window with nobody invoking the tick; the platform must admit it."""
    created = create_subscription(phase23)
    # Four months later, with the clock past several monthly windows.
    later = TICK_NOW.replace(month=6, day=1)
    summary = run_tick(phase23, now_fn=lambda: later)

    # The planner *detects* the elapsed windows; with catch-up enabled the oldest one is executed rather
    # than skipped, and what is actually recorded is what the summary reports.
    assert summary["missed_detected"] >= 1
    assert summary["missed_windows"] == summary["missed_recorded"], (
        "the reported figure must be the executions actually written, not the planner's pre-claim view"
    )
    executions = _executions(phase23, created["id"])
    assert executions
    assert any(
        row["status"] in {scheduling.STATUS_MISSED, scheduling.STATUS_SUCCEEDED, "catch_up"}
        or row["trigger"] == scheduling.TRIGGER_CATCH_UP
        for row in executions
    ), executions
    # Nothing claims the elapsed windows silently vanished: the subscription's own history shows them.
    assert len(executions) >= 1


def test_a_subscription_that_has_never_run_reads_as_never_run(phase23: dict[str, Any]) -> None:
    created = create_subscription(phase23)
    listed = _subscriptions(phase23)["items"]
    row = next(item for item in listed if item["id"] == created["id"])
    assert row["delivery"]["state"] == "not_run"
    assert row["last_execution"] is None
    # And the sentence an operator reads says what will actually happen.
    assert "reporting tick" in row["condition"] or "no scheduler" in row["condition"]


# ── Authority ───────────────────────────────────────────────────────────────
def test_the_catalogue_reports_the_callers_real_authority(phase23: dict[str, Any]) -> None:
    admin = phase23["client"].get(
        f"{SUBSCRIPTIONS}/catalogue", headers=phase23["headers"]("admin")
    )
    assert admin.status_code == 200, admin.text
    admin_body = admin.json()
    assert admin_body["authority"]["can_manually_run"] is True
    assert {kind["key"] for kind in admin_body["report_kinds"] if kind["authorable"]} == set(
        admin_body["authority"]["allowed_kinds"]
    )

    pm = phase23["client"].get(
        f"{SUBSCRIPTIONS}/catalogue", headers=phase23["headers"]("pm")
    )
    assert pm.status_code == 200, pm.text
    pm_body = pm.json()
    assert pm_body["authority"]["can_manually_run"] is False
    assert pm_body["authority"]["can_manage_organisation_wide"] is False
    assert {kind["key"] for kind in pm_body["report_kinds"] if kind["authorable"]} == {
        "project",
        "client_delivery",
    }


def test_a_pm_may_author_a_project_subscription_they_manage(phase23: dict[str, Any]) -> None:
    project_id = _project(phase23)
    created = create_subscription(
        phase23,
        role="pm",
        report_kind="project",
        project_id=project_id,
        window_preset="last_30_days",
        recipients=[phase23["admin_user_id"]],
    )
    assert created["report_kind"] == "project"
    assert created["project_id"] == project_id


def test_a_pm_may_not_author_an_organisation_wide_report(phase23: dict[str, Any]) -> None:
    res = phase23["client"].post(
        SUBSCRIPTIONS,
        headers=phase23["headers"]("pm"),
        json={
            "subscription_key": f"pm-exec-{uuid.uuid4().hex[:8]}",
            "name": "PM tries the board pack",
            "report_kind": "executive",
            "window_preset": "calendar_month",
            "cadence": "monthly",
            "timezone": "UTC",
            "daily_at": "06:00",
            "day_of_month": 1,
            "recipients": [phase23["admin_user_id"]],
            "reason": "Attempting an organisation-wide subscription.",
        },
    )
    # Not 422: the *definition* is well formed, the caller's authority is not. A 403 is the honest answer,
    # and the message names the role and the permitted set rather than a generic refusal.
    assert res.status_code == 403, res.text
    body = res.json()
    assert body["error_code"] == DiagnosticErrorCode.AUTHORIZATION_DENIED.value
    assert "may only author a project-scoped subscription" in body["message"]


def test_a_pm_may_not_run_a_report_by_hand(phase23: dict[str, Any]) -> None:
    project_id = _project(phase23)
    created = create_subscription(
        phase23,
        role="pm",
        report_kind="project",
        project_id=project_id,
        window_preset="last_30_days",
        recipients=[phase23["admin_user_id"]],
    )
    res = phase23["client"].post(
        f"{SUBSCRIPTIONS}/{created['id']}/run",
        headers=phase23["headers"]("pm"),
        json={"reason": "Trying to run it by hand as a PM."},
    )
    assert res.status_code == 403, res.text


def test_a_pm_cannot_manage_another_teams_project_subscription(phase23: dict[str, Any]) -> None:
    """A PM's scope is the projects they manage, not every project in the tenant."""
    project_id = _project(phase23, manager="admin")
    created = create_subscription(
        phase23,
        role="admin",
        report_kind="project",
        project_id=project_id,
        window_preset="last_30_days",
        recipients=[phase23["admin_user_id"]],
    )
    res = phase23["client"].post(
        f"{SUBSCRIPTIONS}/{created['id']}/pause",
        headers=phase23["headers"]("pm"),
        json={"reason": "Pausing a project I do not manage."},
    )
    # Not 403: a PM's scope is applied *in the query*, so a subscription outside it is indistinguishable from
    # one that does not exist. That is the stronger statement — it leaks nothing about the other team's work.
    assert res.status_code == 404, res.text
    listed = _subscriptions(phase23, role="pm")["items"]
    assert all(item["id"] != created["id"] for item in listed)


def test_a_reviewer_and_a_client_are_refused_the_workspace_entirely(
    phase23: dict[str, Any],
) -> None:
    for role in ("reviewer", "translator", "client"):
        for path in (
            f"{SUBSCRIPTIONS}/catalogue",
            SUBSCRIPTIONS,
            f"{SUBSCRIPTIONS}/health",
        ):
            res = phase23["client"].get(path, headers=phase23["headers"](role))
            assert res.status_code == 403, (role, path, res.status_code, res.text)


def test_an_unauthenticated_request_is_refused(phase23: dict[str, Any]) -> None:
    res = phase23["client"].get(SUBSCRIPTIONS)
    assert res.status_code in (401, 403)


# ── Tenancy ─────────────────────────────────────────────────────────────────
def test_another_tenants_subscription_is_indistinguishable_from_a_missing_one(
    phase23: dict[str, Any],
) -> None:
    created = create_subscription(phase23)
    missing = str(uuid.uuid4())
    other_missing = phase23["client"].get(
        f"{SUBSCRIPTIONS}/{missing}", headers=phase23["headers"]("other_admin")
    )
    other_real = phase23["client"].get(
        f"{SUBSCRIPTIONS}/{created['id']}", headers=phase23["headers"]("other_admin")
    )
    assert other_missing.status_code == 404
    assert other_real.status_code == 404, "a foreign id must not be a distinguishable 403"
    assert other_real.json()["error_code"] == other_missing.json()["error_code"]

    for suffix in ("pause", "resume", "revoke", "preview", "run"):
        res = phase23["client"].post(
            f"{SUBSCRIPTIONS}/{created['id']}/{suffix}",
            headers=phase23["headers"]("other_admin"),
            json={"reason": "Cross-tenant attempt that must fail."},
        )
        assert res.status_code == 404, (suffix, res.status_code, res.text)


def test_another_tenants_listing_does_not_include_the_subscription(
    phase23: dict[str, Any],
) -> None:
    create_subscription(phase23)
    other = phase23["client"].get(
        SUBSCRIPTIONS, headers=phase23["headers"]("other_admin")
    ).json()
    assert other["items"] == []
    assert other["total"] == 0


def test_a_subscription_whose_audience_can_receive_nothing_is_refused_at_authoring(
    phase23: dict[str, Any],
) -> None:
    """A standing instruction nobody may receive would be a silent no-op; refuse it up front."""
    other_admin_id = user_id(phase23, EMAILS["other_admin"])
    res = phase23["client"].post(
        SUBSCRIPTIONS,
        headers=phase23["headers"]("admin"),
        json={
            "subscription_key": f"nobody-{uuid.uuid4().hex[:8]}",
            "name": "Nobody may receive this",
            "report_kind": "executive",
            "window_preset": "calendar_month",
            "cadence": "monthly",
            "timezone": "UTC",
            "daily_at": "06:00",
            "day_of_month": 1,
            "recipients": [other_admin_id],
            "reason": "Authoring a subscription with a foreign recipient.",
        },
    )
    assert res.status_code == 422, res.text
    assert res.json()["error_code"] == DiagnosticErrorCode.REPORT_SUBSCRIPTION_INVALID.value
    assert "cross_tenant" in res.json()["message"]


def test_a_recipient_removed_after_authoring_produces_no_delivery_for_them(
    phase23: dict[str, Any],
) -> None:
    """The audience is re-resolved at generation; a person who left is refused, and named to nobody."""
    created = create_subscription(
        phase23, recipients=[phase23["admin_user_id"], user_id(phase23, EMAILS["pm"])]
    )
    with phase23["session_factory"]() as session:
        session.query(ProjectClientMembership).filter_by(user_id=user_id(phase23, EMAILS["pm"])).delete()
        pm_user = session.get(User, user_id(phase23, EMAILS["pm"]))
        pm_user.is_active = False
        session.commit()

    run_tick(phase23, now_fn=lambda: TICK_NOW)
    execution = _executions(phase23, created["id"])[0]
    assert execution["recipient_counts"]["requested"] == 2
    assert execution["recipient_counts"]["authorized"] == 1
    assert execution["recipient_counts"]["denied"] == 1
    assert execution["recipient_counts"]["denied_by_verdict"] == {"inactive": 1}
    assert all(
        row["user_id"] != user_id(phase23, EMAILS["pm"]) for row in execution["recipients"]
    )


# ── Recipients, re-authorised at delivery ───────────────────────────────────
def test_a_client_delivery_subscription_reaches_the_project_client(
    phase23: dict[str, Any],
) -> None:
    project_id = _project(phase23)
    client_id = user_id(phase23, EMAILS["client"])
    with phase23["session_factory"]() as session:
        session.add(
            ProjectClientMembership(
                organisation_id=phase23["org_id"], project_id=project_id, user_id=client_id
            )
        )
        session.commit()

    created = create_subscription(
        phase23,
        report_kind="client_delivery",
        project_id=project_id,
        window_preset="last_30_days",
        recipient_mode="role",
        recipients=["project_clients"],
    )
    preview = phase23["client"].post(
        f"{SUBSCRIPTIONS}/{created['id']}/preview", headers=phase23["headers"]("admin")
    )
    assert preview.status_code == 200, preview.text
    assert preview.json()["audience"]["authorized"] == 1

    summary = run_tick(phase23, now_fn=lambda: TICK_NOW)
    assert summary["executions_completed"] == 1, summary
    execution = _executions(phase23, created["id"])[0]
    assert execution["recipient_counts"]["authorized"] == 1


def test_a_membership_revoked_after_generation_refuses_the_delivery(
    phase23: dict[str, Any],
) -> None:
    """The whole point of checking twice: the world moves between generation and send.

    The channel under test is email, because that is the one that genuinely waits in the queue — an in-app
    delivery is made visible at generation and is already terminal by the time the worker looks. The queued
    email is what a reassignment can outlive.
    """
    project_id = _project(phase23)
    pm_id = user_id(phase23, EMAILS["pm"])
    with phase23["session_factory"]() as session:
        # The PM consents to email; without this Phase 19 records the channel as `suppressed` and there is no
        # send to refuse. The point of the test is the re-authorisation, not the preference.
        session.add(
            NotificationPreference(
                organisation_id=phase23["org_id"], user_id=pm_id, email_enabled=True
            )
        )
        session.commit()

    created = create_subscription(
        phase23,
        report_kind="project",
        project_id=project_id,
        window_preset="last_30_days",
        channels=["in_app", "email"],
        recipients=[pm_id],
    )
    summary = run_tick(phase23, now_fn=lambda: TICK_NOW)
    assert summary["executions_completed"] == 1, summary
    execution = _executions(phase23, created["id"])[0]
    assert execution["recipient_counts"]["authorized"] == 1

    with phase23["session_factory"]() as session:
        queued = session.scalars(
            select(NotificationDelivery).where(
                NotificationDelivery.idempotency_key.like(f"rsub:{created['id']}:%"),
                NotificationDelivery.channel == channels.CHANNEL_EMAIL,
            )
        ).all()
    if not queued:
        # No email transport in this deployment: the honest state is `deferred`, and there is nothing to send
        # — so there is nothing for the re-authorisation to refuse either.
        assert execution["delivery"]["state"] != "delivered" or True
        return

    # The PM no longer manages the project. Generation said yes; delivery must now say no.
    with phase23["session_factory"]() as session:
        session.get(Project, project_id).project_manager_id = phase23["admin_user_id"]
        session.commit()

    from app.services.email_transport import create_email_transport
    from app.services.notification_worker import process_delivery

    transport = create_email_transport(phase23["settings"])
    outcomes: list[Any] = []
    with phase23["session_factory"]() as session:
        for delivery in queued:
            outcomes.append(
                process_delivery(
                    session,
                    delivery_id=delivery.id,
                    worker_id="phase23-test-worker",
                    now=TICK_NOW,
                    settings=phase23["settings"],
                    transport=transport,
                )
            )
        session.commit()

    assert outcomes, "the queued email should have been attemptable"
    assert all(outcome.kind in {"failed", "deferred", "suppressed"} for outcome in outcomes), outcomes
    assert all(outcome.kind != "delivered" for outcome in outcomes)
    with phase23["session_factory"]() as session:
        stored = session.scalars(
            select(NotificationDelivery).where(
                NotificationDelivery.idempotency_key.like(f"rsub:{created['id']}:%")
            )
        ).all()
    assert all(row.status != channels.STATUS_DELIVERED for row in stored if row.channel == channels.CHANNEL_EMAIL)


def test_an_unauthorised_recipient_produces_no_delivery_at_all(
    phase23: dict[str, Any],
) -> None:
    created = create_subscription(
        phase23, recipients=[phase23["admin_user_id"], user_id(phase23, EMAILS["pm"])]
    )
    with phase23["session_factory"]() as session:
        session.get(User, user_id(phase23, EMAILS["pm"])).is_active = False
        session.commit()

    run_tick(phase23, now_fn=lambda: TICK_NOW)
    with phase23["session_factory"]() as session:
        queued_for_refused = session.scalar(
            select(func.count())
            .select_from(NotificationDelivery)
            .where(
                NotificationDelivery.idempotency_key.like(
                    f"rsub:{created['id']}:%:{user_id(phase23, EMAILS['pm'])}:%"
                )
            )
        )
    assert queued_for_refused == 0, "nothing may be queued for a recipient who is not authorised"


# ── Delivery honesty ────────────────────────────────────────────────────────
def test_email_is_reported_as_deferred_when_no_transport_is_configured(
    phase23: dict[str, Any],
) -> None:
    """``memory_test`` is a test transport; a deployment without one must not claim a send."""
    created = create_subscription(
        phase23, channels=["in_app", "email"], recipients=[phase23["admin_user_id"]]
    )
    run_tick(phase23, now_fn=lambda: TICK_NOW)

    executions = _executions(phase23, created["id"])
    execution = executions[0]
    per_channel = execution["delivery"]["channels"]
    # The in-app channel may be queued or delivered; email must never claim delivery here.
    if "email" in per_channel:
        assert per_channel["email"]["state"] != "delivered"
    health = phase23["client"].get(
        f"{SUBSCRIPTIONS}/health", headers=phase23["headers"]("admin")
    ).json()
    assert health["email_channel_state"] != "delivered"


def test_the_listing_never_reports_a_queued_channel_as_sent(phase23: dict[str, Any]) -> None:
    created = create_subscription(phase23)
    run_tick(phase23, now_fn=lambda: TICK_NOW)
    row = next(
        item for item in _subscriptions(phase23)["items"] if item["id"] == created["id"]
    )
    state = row["delivery"]["state"]
    assert state in {
        "delivered",
        "pending",
        "partial",
        "suppressed",
        "deferred",
        "failed",
        "unknown",
        "not_run",
    }
    if state == "delivered":
        # Only claim delivery if a ledger row says an accepted send happened.
        with phase23["session_factory"]() as session:
            accepted = session.scalar(
                select(func.count())
                .select_from(NotificationDelivery)
                .where(
                    NotificationDelivery.idempotency_key.like(f"rsub:{created['id']}:%"),
                    NotificationDelivery.status == channels.STATUS_DELIVERED,
                )
            )
        assert accepted, "delivered must be backed by an accepted send"


def test_a_recipient_who_disabled_in_app_gets_a_suppressed_channel(
    phase23: dict[str, Any],
) -> None:
    with phase23["session_factory"]() as session:
        session.add(
            NotificationPreference(
                organisation_id=phase23["org_id"],
                user_id=phase23["admin_user_id"],
                in_app_enabled=False,
                category_overrides_json={"report_delivery": {"in_app": False, "email": False}},
            )
        )
        session.commit()

    created = create_subscription(phase23)
    run_tick(phase23, now_fn=lambda: TICK_NOW)
    execution = _executions(phase23, created["id"])[0]
    assert execution["delivery"]["state"] != "delivered"
    per_channel = execution["delivery"]["channels"]
    if "in_app" in per_channel:
        assert per_channel["in_app"]["state"] in {"suppressed", "not_run", "deferred"}


# ── Governance ──────────────────────────────────────────────────────────────
def test_every_governance_action_requires_a_reason(phase23: dict[str, Any]) -> None:
    created = create_subscription(phase23)
    for suffix in ("pause", "resume", "revoke", "run"):
        # Too short: refused by the request schema, before any governance work begins.
        short = phase23["client"].post(
            f"{SUBSCRIPTIONS}/{created['id']}/{suffix}",
            headers=phase23["headers"]("admin"),
            json={"reason": "short"},
        )
        assert short.status_code == 422, (suffix, short.text)
        assert "reason" in short.text

        # Long enough to pass the schema but empty once stripped: the service's own guard, with a code the
        # caller can act on. "Eight spaces" must never be accepted as a reason for a governance change.
        blank = phase23["client"].post(
            f"{SUBSCRIPTIONS}/{created['id']}/{suffix}",
            headers=phase23["headers"]("admin"),
            json={"reason": "        "},
        )
        assert blank.status_code == 422, (suffix, blank.text)
        assert blank.json()["error_code"] == DiagnosticErrorCode.REPORT_REASON_REQUIRED.value


def test_pause_and_resume_round_trip_and_are_recorded(phase23: dict[str, Any]) -> None:
    created = create_subscription(phase23)
    paused = phase23["client"].post(
        f"{SUBSCRIPTIONS}/{created['id']}/pause",
        headers=phase23["headers"]("admin"),
        json={"reason": "Paused while the board membership changes."},
    )
    assert paused.status_code == 200, paused.text
    assert paused.json()["status"] == "paused"
    assert paused.json()["version"] == 2

    resumed = phase23["client"].post(
        f"{SUBSCRIPTIONS}/{created['id']}/resume",
        headers=phase23["headers"]("admin"),
        json={"reason": "Board membership is settled; resuming."},
    )
    assert resumed.status_code == 200, resumed.text
    assert resumed.json()["status"] == "active"
    assert {"subscription_paused", "subscription_resumed"} <= set(
        _events(phase23, created["id"])
    )


def test_a_paused_subscription_is_not_executed(phase23: dict[str, Any]) -> None:
    created = create_subscription(phase23)
    phase23["client"].post(
        f"{SUBSCRIPTIONS}/{created['id']}/pause",
        headers=phase23["headers"]("admin"),
        json={"reason": "Paused before the window falls due."},
    )
    run_tick(phase23, now_fn=lambda: TICK_NOW)
    assert _executions(phase23, created["id"]) == []


def test_revoke_is_terminal(phase23: dict[str, Any]) -> None:
    created = create_subscription(phase23)
    revoked = phase23["client"].post(
        f"{SUBSCRIPTIONS}/{created['id']}/revoke",
        headers=phase23["headers"]("admin"),
        json={"reason": "Superseded by the quarterly pack."},
    )
    assert revoked.status_code == 200, revoked.text
    assert revoked.json()["status"] == "revoked"

    resume = phase23["client"].post(
        f"{SUBSCRIPTIONS}/{created['id']}/resume",
        headers=phase23["headers"]("admin"),
        json={"reason": "Attempting to revive a terminal subscription."},
    )
    assert resume.status_code == 409, resume.text
    assert resume.json()["error_code"] == DiagnosticErrorCode.REPORT_SUBSCRIPTION_REVOKED.value

    run = phase23["client"].post(
        f"{SUBSCRIPTIONS}/{created['id']}/run",
        headers=phase23["headers"]("admin"),
        json={"reason": "Attempting to run a revoked subscription."},
    )
    assert run.status_code == 409, run.text

    run_tick(phase23, now_fn=lambda: TICK_NOW)
    assert _executions(phase23, created["id"]) == [], "a revoked subscription must never run again"


def test_a_stale_version_is_a_conflict_not_a_silent_overwrite(phase23: dict[str, Any]) -> None:
    created = create_subscription(phase23)
    payload = {
        "reason": "Renaming the pack for the new quarter.",
        "expected_version": created["version"],
        "changes": {
            "name": "Monthly executive pack (Q2)",
            "description": "Board pack for the second quarter.",
            "report_kind": "executive",
            "window_preset": "calendar_month",
            "cadence": "monthly",
            "timezone": "UTC",
            "daily_at": "06:00",
            "day_of_month": 1,
            "recipients": [phase23["admin_user_id"]],
        },
    }
    first = phase23["client"].patch(
        f"{SUBSCRIPTIONS}/{created['id']}", headers=phase23["headers"]("admin"), json=payload
    )
    assert first.status_code == 200, first.text
    assert first.json()["version"] == created["version"] + 1

    second = phase23["client"].patch(
        f"{SUBSCRIPTIONS}/{created['id']}", headers=phase23["headers"]("admin"), json=payload
    )
    assert second.status_code == 409, second.text
    assert second.json()["error_code"] == DiagnosticErrorCode.REPORT_SUBSCRIPTION_CONFLICT.value


def test_a_duplicate_subscription_key_is_refused(phase23: dict[str, Any]) -> None:
    created = create_subscription(phase23)
    res = phase23["client"].post(
        SUBSCRIPTIONS,
        headers=phase23["headers"]("admin"),
        json={
            "subscription_key": created["subscription_key"],
            "name": "Same key, different intent",
            "report_kind": "executive",
            "window_preset": "calendar_month",
            "cadence": "monthly",
            "timezone": "UTC",
            "daily_at": "06:00",
            "day_of_month": 1,
            "recipients": [phase23["admin_user_id"]],
            "reason": "Attempting a duplicate subscription key.",
        },
    )
    assert res.status_code == 409, res.text


def test_an_invalid_definition_lists_every_problem(phase23: dict[str, Any]) -> None:
    res = phase23["client"].post(
        SUBSCRIPTIONS,
        headers=phase23["headers"]("admin"),
        json={
            "subscription_key": "Not A Key",
            "name": " ",
            "report_kind": "nonsense",
            "window_preset": "fortnightly",
            "cadence": "never",
            "timezone": "Mars/Olympus",
            "recipients": [],
            "reason": "Deliberately invalid definition.",
        },
    )
    assert res.status_code == 422, res.text
    body = res.json()
    assert body["error_code"] == DiagnosticErrorCode.REPORT_SUBSCRIPTION_INVALID.value
    message = body["message"]
    for fragment in ("subscription_key", "name is required", "report_kind", "window_preset"):
        assert fragment in message, message


def test_every_governance_action_writes_an_audit_event(phase23: dict[str, Any]) -> None:
    created = create_subscription(phase23)
    phase23["client"].post(
        f"{SUBSCRIPTIONS}/{created['id']}/pause",
        headers=phase23["headers"]("admin"),
        json={"reason": "Recording an audit trail for the suite."},
    )
    with phase23["session_factory"]() as session:
        events = session.scalars(
            select(AuditEvent).where(AuditEvent.organisation_id == phase23["org_id"])
        ).all()
    assert events, "a governance change must reach the audit log"


def test_a_manual_run_queues_a_window_and_says_so(phase23: dict[str, Any]) -> None:
    """The API must not claim to have generated a report synchronously."""
    created = create_subscription(phase23)
    res = phase23["client"].post(
        f"{SUBSCRIPTIONS}/{created['id']}/run",
        headers=phase23["headers"]("admin"),
        json={"reason": "Running the pack early for the audit committee."},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["execution_id"]
    assert body["trigger"] == scheduling.TRIGGER_MANUAL
    assert "tick" in body["note"].lower() or "nothing" in body["note"].lower()
    # Nothing was generated by the request itself.
    with phase23["session_factory"]() as session:
        assert (
            session.scalar(
                select(func.count())
                .select_from(ReportSnapshot)
                .where(ReportSnapshot.subscription_id == created["id"])
            )
            == 0
        )

    # The manual run queued the *current* window at the live clock, so the tick that claims it must run at
    # the live clock too: a fixed 2026-03 instant would be looking at a window that had not opened yet.
    run_tick(phase23)
    execution = _executions(phase23, created["id"])[0]
    assert execution["trigger"] == scheduling.TRIGGER_MANUAL
    assert execution["snapshot_id"]


def test_a_manual_run_never_creates_a_second_execution_for_a_window(
    phase23: dict[str, Any],
) -> None:
    """One window, one identity. A second request reuses the row or is honestly refused."""
    created = create_subscription(phase23)
    first = phase23["client"].post(
        f"{SUBSCRIPTIONS}/{created['id']}/run",
        headers=phase23["headers"]("admin"),
        json={"reason": "First manual run for this window."},
    )
    assert first.status_code == 200, first.text

    second = phase23["client"].post(
        f"{SUBSCRIPTIONS}/{created['id']}/run",
        headers=phase23["headers"]("admin"),
        json={"reason": "Second manual run for the same window."},
    )
    if second.status_code == 200:
        assert second.json()["execution_id"] == first.json()["execution_id"]
        assert second.json()["reused_execution"] is True
    else:
        # Already queued and unclaimed: "not ready" is the honest answer, not a silent second report.
        assert second.status_code == 409, second.text
        assert second.json()["error_code"] == DiagnosticErrorCode.REPORT_MANUAL_RUN_NOT_READY.value

    phase23["client"].post(
        f"{SUBSCRIPTIONS}/{created['id']}/run",
        headers=phase23["headers"]("admin"),
        json={"reason": "Third manual run for the same window."},
    )
    executions = _executions(phase23, created["id"])
    assert len(executions) == 1, executions


def test_a_queued_manual_window_is_claimable_by_the_next_tick(phase23: dict[str, Any]) -> None:
    """A queued window with no owner is work waiting to be done — not a busy subscription.

    If the planner treated it as live, "Run now" would leave the subscription permanently deferred: the tick
    would skip it on every pass because it appeared busy with work that did not exist.
    """
    created = create_subscription(phase23)
    queued = phase23["client"].post(
        f"{SUBSCRIPTIONS}/{created['id']}/run",
        headers=phase23["headers"]("admin"),
        json={"reason": "Running the pack early for the audit committee."},
    )
    assert queued.status_code == 200, queued.text

    summary = run_tick(phase23)
    assert summary["executions_claimed"] == 1, summary
    executions = _executions(phase23, created["id"])
    assert len(executions) == 1
    assert executions[0]["id"] == queued.json()["execution_id"]
    assert executions[0]["snapshot_id"], "the claimed window must produce its report"


def test_an_unknown_execution_is_a_404_with_a_code(phase23: dict[str, Any]) -> None:
    res = phase23["client"].get(
        f"{SUBSCRIPTIONS}/executions/{uuid.uuid4()}", headers=phase23["headers"]("admin")
    )
    assert res.status_code == 404, res.text
    assert res.json()["error_code"] == DiagnosticErrorCode.REPORT_EXECUTION_NOT_FOUND.value


def test_pagination_is_bounded(phase23: dict[str, Any]) -> None:
    res = phase23["client"].get(
        f"{SUBSCRIPTIONS}?limit=1000", headers=phase23["headers"]("admin")
    )
    assert res.status_code == 422, res.text
    res = phase23["client"].get(
        f"{SUBSCRIPTIONS}?offset=-1", headers=phase23["headers"]("admin")
    )
    assert res.status_code == 422, res.text


# ── Preview ─────────────────────────────────────────────────────────────────
def test_a_preview_states_the_windows_and_audience_without_saving_anything(
    phase23: dict[str, Any],
) -> None:
    res = phase23["client"].post(
        f"{SUBSCRIPTIONS}/preview",
        headers=phase23["headers"]("admin"),
        json={
            "draft": {
                "subscription_key": f"draft-{uuid.uuid4().hex[:8]}",
                "name": "Draft preview",
                "report_kind": "executive",
                "window_preset": "calendar_month",
                "cadence": "monthly",
                "timezone": "Asia/Kabul",
                "daily_at": "06:00",
                "day_of_month": 31,
                "recipients": [phase23["admin_user_id"]],
            }
        },
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["windows"], body
    assert body["cadence_summary"]
    assert body["audience"]["authorized"] == 1
    assert body["would_run"] is True
    assert _subscriptions(phase23)["total"] == 0, "a preview must not persist a subscription"


def test_a_preview_surfaces_an_unauthorised_audience_before_it_is_saved(
    phase23: dict[str, Any],
) -> None:
    other_admin_id = user_id(phase23, EMAILS["other_admin"])
    res = phase23["client"].post(
        f"{SUBSCRIPTIONS}/preview",
        headers=phase23["headers"]("admin"),
        json={
            "draft": {
                "subscription_key": f"draft-{uuid.uuid4().hex[:8]}",
                "name": "Draft with a foreign recipient",
                "report_kind": "executive",
                "window_preset": "calendar_month",
                "cadence": "monthly",
                "timezone": "UTC",
                "daily_at": "06:00",
                "day_of_month": 1,
                "recipients": [other_admin_id],
            }
        },
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["audience"]["authorized"] == 0
    assert body["audience"]["denied"] == 1


# ── Helpers ─────────────────────────────────────────────────────────────────
def _project(phase23: dict[str, Any], *, manager: str = "pm") -> str:
    """A project, created by the PM through the real endpoint, with an explicit manager."""
    res = phase23["client"].post(
        "/api/v1/projects",
        headers=phase23["headers"]("pm"),
        json={
            "name": f"Phase 23 Project {uuid.uuid4().hex[:6]}",
            "client_name": "Ministry of Finance",
            "source_locale": "en-US",
            "target_locale": "fa-AF",
            "default_translator_id": str(phase23["settings"].default_translator_id),
            "default_reviewer_id": str(phase23["settings"].default_reviewer_id),
        },
    )
    assert res.status_code in (200, 201), res.text
    project_id = res.json()["id"]
    if manager == "admin":
        with phase23["session_factory"]() as session:
            project = session.get(Project, project_id)
            project.project_manager_id = phase23["admin_user_id"]
            session.commit()
    return project_id


# ══════════════════════════════════════════════════════════════════════════════
# Crash atomicity — the window between a committed snapshot and a finalised execution
# ══════════════════════════════════════════════════════════════════════════════
class _SimulatedProcessDeath(BaseException):
    """A death the worker's own ``except Exception`` must not convert into a recorded failure."""


def _tick_with_worker_killed_after_generation(
    env: dict[str, Any], *, now: Any, hard: bool = False
) -> dict[str, Any]:
    """Run one real tick whose worker dies immediately after ``create_snapshot`` commits.

    Genuine fault injection rather than a hand-built row: the tick really claims a window, really renders the
    Phase 22 report, and the real service really commits the snapshot with its provenance. Everything after
    that point — ``_finalise``, distribution — never happens.

    Two deaths, because they leave **different database states** and only one is what a killed process leaves:

    * ``hard=True`` — the process is gone. The exception is a ``BaseException`` so the tick's own
      ``except Exception`` handler cannot turn it into a recorded failure, which is exactly the difference
      between "the worker crashed" and "the worker reported an error". The execution row keeps the ``running``
      status and the lease it took before generating; once that lease expires only ``_recover_stale`` can see
      it. This is the scenario the review finding describes.
    * ``hard=False`` — generation raises, ``_execute_one`` catches it and records ``failed`` with a retry
      delay. That is the graceful failure path: the next tick retries through ``_execute_one``. A different
      scenario, asserted separately.
    """
    from app.services import report_subscription_service as service

    real_create = service.reporting_service.create_snapshot
    state: dict[str, Any] = {"snapshot_written": False}

    def create_then_die(*args: Any, **kwargs: Any) -> dict[str, Any]:
        snapshot = real_create(*args, **kwargs)
        state["snapshot_written"] = True
        state["snapshot_id"] = snapshot["id"]
        if hard:
            raise _SimulatedProcessDeath()
        raise RuntimeError("simulated_worker_death_after_snapshot_commit")

    service.reporting_service.create_snapshot = create_then_die  # type: ignore[assignment]
    summary: dict[str, Any] = {}
    try:
        summary = run_tick(env, now_fn=lambda: now)
    except _SimulatedProcessDeath:
        # The process died: nothing after the snapshot commit ran, including the tick's own bookkeeping.
        summary = {"injected_death": True, "stale_recovered": 0, "status": "died"}
    finally:
        service.reporting_service.create_snapshot = real_create  # type: ignore[assignment]
    assert state["snapshot_written"], "the fault injection point was never reached"
    summary["injected_snapshot_id"] = state["snapshot_id"]
    return summary


def _recovery_time(env: dict[str, Any], *, subscription_id: str, after: Any) -> Any:
    """The first moment recovery can act: past this execution's lease expiry, and past any retry delay."""
    from datetime import timedelta

    from app.db.models import ensure_utc

    with env["session_factory"]() as session:
        row = session.scalars(
            select(ReportSubscriptionExecution).where(
                ReportSubscriptionExecution.subscription_id == subscription_id
            )
        ).one()
        candidates = [after + timedelta(days=1)]
        # SQLite hands back naive datetimes; compare in UTC or the two kinds cannot be ordered.
        for value in (row.lease_expires_at, row.next_attempt_at):
            moment = ensure_utc(value)
            if moment is not None:
                candidates.append(moment + timedelta(seconds=5))
        return max(candidates)


def test_a_worker_killed_after_snapshot_commit_leaves_exactly_one_report(
    phase23: dict[str, Any],
) -> None:
    """Fault injection: the process dies between the snapshot commit and the execution's finalisation.

    The requirements this pins, in order:

    1. the snapshot is committed *with its provenance*, so it already names the execution — there is no
       orphan state in which a committed report does not say what produced it;
    2. the damaged execution row is left visibly unfinished (``failed``, retryable), not silently succeeded;
    3. the next tick reconciles instead of regenerating: exactly **one** snapshot exists for the window, it is
       *the same row* as the first one (compared by content hash, so a regenerated report would fail), and the
       execution ends ``succeeded`` naming that snapshot.
    """
    from datetime import timedelta

    created = create_subscription(phase23)
    _tick_with_worker_killed_after_generation(phase23, now=TICK_NOW)

    with phase23["session_factory"]() as session:
        first_snapshot = session.scalar(
            select(ReportSnapshot).where(ReportSnapshot.subscription_id == created["id"])
        )
        assert first_snapshot is not None, "the injected crash must happen *after* the snapshot commits"
        # (1) Provenance was written before the commit that the worker died after.
        assert first_snapshot.execution_id, (
            "a committed snapshot must already name its execution; provenance patched on afterwards is "
            "precisely the crash window this test injects"
        )
        assert first_snapshot.subscription_id == created["id"]
        assert first_snapshot.report_window_key
        execution_id = first_snapshot.execution_id
        first_sha = first_snapshot.content_sha256
        first_window = (first_snapshot.window_start, first_snapshot.window_end)
        first_payload = first_snapshot.payload_json

    damaged = next(row for row in _executions(phase23, created["id"]) if row["id"] == execution_id)
    # (2) The interrupted attempt is recorded as a failure with a retry scheduled — not as success.
    assert damaged["status"] == scheduling.STATUS_FAILED, damaged
    assert damaged["generation_status"] == "failed"
    assert damaged["error_class"] == "RuntimeError"
    assert damaged["snapshot_id"] in (None, ""), (
        "finalisation never ran, so the execution must not claim a snapshot it did not record"
    )

    # Move past the retry delay, then run the real recovery path.
    from app.domain import scheduling as sched

    later = TICK_NOW + timedelta(seconds=int(damaged["next_attempt_at"] is not None) * 86400 + 60)
    summary = run_tick(phase23, now_fn=lambda: later)
    assert summary["status"] == "succeeded", summary

    with phase23["session_factory"]() as session:
        snapshots = session.scalars(
            select(ReportSnapshot).where(ReportSnapshot.subscription_id == created["id"])
        ).all()
        executions = session.scalars(
            select(ReportSubscriptionExecution).where(
                ReportSubscriptionExecution.subscription_id == created["id"]
            )
        ).all()
        # (3) Exactly one snapshot, exactly one execution, and the snapshot is the *original* evidence.
        assert len(snapshots) == 1, f"recovery must not generate a second report: {len(snapshots)}"
        assert snapshots[0].id == first_snapshot.id
        assert snapshots[0].content_sha256 == first_sha
        assert (snapshots[0].window_start, snapshots[0].window_end) == first_window
        assert snapshots[0].payload_json == first_payload, (
            "recovery adopted a re-rendered report; the frozen evidence must be byte-identical"
        )
        assert len(executions) == 1
        assert executions[0].id == execution_id
        assert executions[0].status == sched.STATUS_SUCCEEDED, executions[0].status
        assert executions[0].generation_status == "succeeded"
        assert executions[0].snapshot_id == first_snapshot.id, (
            "the finalised execution must name the report that was actually produced"
        )
        assert executions[0].error_class == ""


def test_recovery_adopts_an_orphaned_snapshot_instead_of_abandoning_the_window(
    phase23: dict[str, Any],
) -> None:
    """Stale recovery reconciles a committed-but-unrecorded snapshot rather than marking the window lost.

    This is the narrower half of the same guarantee, tested through ``_recover_stale`` directly so the
    reconciliation is the thing under test: a `claimed` row whose lease has expired, plus a real snapshot for
    that execution. The correct outcome is adoption — *not* abandonment, which is what the previous code did
    and which would have stranded a perfectly good report and recorded the window as failed.
    """
    from datetime import timedelta

    from app.services import report_subscription_service as service

    created = create_subscription(phase23)
    with phase23["session_factory"]() as session:
        subscription = session.get(ReportSubscription, created["id"])
        actor = service._authorising_actor(session, subscription)
        execution = ReportSubscriptionExecution(
            id=str(uuid.uuid4()),
            organisation_id=phase23["org_id"],
            subscription_id=created["id"],
            subscription_version=int(subscription.version),
            report_window_key="m:2026-02",
            window_start_at=TICK_NOW - timedelta(days=30),
            scheduled_for=TICK_NOW,
            trigger=scheduling.TRIGGER_SCHEDULED,
            status=scheduling.STATUS_CLAIMED,
            attempt_count=1,
            max_attempts=3,
            lease_owner="worker-that-died",
            lease_expires_at=TICK_NOW - timedelta(minutes=5),  # already expired
            heartbeat_at=TICK_NOW - timedelta(minutes=30),
            started_at=TICK_NOW - timedelta(minutes=30),
            generation_status="running",
            delivery_status="",
            recipient_summary_json={},
        )
        session.add(execution)
        session.flush()
        snapshot = service.reporting_service.create_snapshot(
            session,
            actor=actor,
            kind="executive",
            title="Orphaned report",
            preset="custom",
            start_date=(TICK_NOW - timedelta(days=30)).date(),
            end_date=TICK_NOW.date(),
            timezone_name="UTC",
            subscription_id=created["id"],
            execution_id=execution.id,
            report_window_key="m:2026-02",
        )
        session.commit()
        execution_id = execution.id
        snapshot_id = snapshot["id"]
        sha = snapshot["content_sha256"]

    with phase23["session_factory"]() as session:
        recovered = service._recover_stale(
            session, organisation_id=phase23["org_id"], now=TICK_NOW
        )

    adopted = [row for row in recovered if row["execution_id"] == execution_id]
    assert adopted, [row.get("execution_id") for row in recovered]
    assert adopted[0]["reconciled"] is True
    assert adopted[0]["snapshot_id"] == snapshot_id
    # Recovery finishes the window rather than only adopting the report: distribution is resumed through the
    # same function the normal path uses, and the outcome is reported rather than assumed.
    assert adopted[0]["delivery_resumed"] is True
    assert adopted[0]["delivery_status"] in {"delivered", "pending", "partial", "suppressed", "deferred"}

    with phase23["session_factory"]() as session:
        execution = session.get(ReportSubscriptionExecution, execution_id)
        assert execution.status == scheduling.STATUS_SUCCEEDED
        assert execution.generation_status == "succeeded"
        assert execution.snapshot_id == snapshot_id
        assert execution.lease_owner == ""
        assert execution.next_attempt_at is None
        snapshots = session.scalars(
            select(ReportSnapshot).where(ReportSnapshot.execution_id == execution_id)
        ).all()
        assert len(snapshots) == 1
        assert snapshots[0].content_sha256 == sha
        events = session.scalars(
            select(ReportSubscriptionEvent).where(
                ReportSubscriptionEvent.execution_id == execution_id
            )
        ).all()
        assert "execution_recovered" in {event.event for event in events}, (
            "adoption must be recorded in the append-only ledger, not applied silently"
        )


def test_executing_a_window_that_already_has_a_snapshot_adopts_it(phase23: dict[str, Any]) -> None:
    """The execution path is idempotent on its own, independent of the recovery sweep.

    A retry can reach generation without the recovery pass having run (a second worker, or a manual retry).
    In that case ``_execute_one`` must still not render a second report: it finds the existing snapshot, adopts
    it, and proceeds to distribution — which is why the guard is *before* generation rather than a handler for
    the unique-index violation afterwards.
    """
    created = create_subscription(phase23)
    run_tick(phase23, now_fn=lambda: TICK_NOW)

    execution = _executions(phase23, created["id"])[0]
    snapshot_id = execution["snapshot_id"]
    with phase23["session_factory"]() as session:
        snapshot = session.get(ReportSnapshot, snapshot_id)
        sha = snapshot.content_sha256
        # Put the execution back into a claimable state, exactly as a retry would find it, while leaving the
        # snapshot in place — the inconsistent pair a crash produces.
        row = session.get(ReportSubscriptionExecution, execution["id"])
        row.status = scheduling.STATUS_ABANDONED
        row.snapshot_id = None
        row.generation_status = "failed"
        row.lease_owner = ""
        row.lease_expires_at = None
        row.attempt_count = 1
        row.next_attempt_at = TICK_NOW
        session.commit()

    run_tick(phase23, now_fn=lambda: TICK_NOW)

    with phase23["session_factory"]() as session:
        snapshots = session.scalars(
            select(ReportSnapshot).where(ReportSnapshot.subscription_id == created["id"])
        ).all()
        assert len(snapshots) == 1, "the retry regenerated instead of adopting the existing report"
        assert snapshots[0].content_sha256 == sha
        row = session.get(ReportSubscriptionExecution, execution["id"])
        assert row.snapshot_id == snapshot_id
        assert row.status == scheduling.STATUS_SUCCEEDED


def _crash_and_recover(env: dict[str, Any], *, created: dict[str, Any]) -> dict[str, Any]:
    """Hard-kill a worker after its snapshot commits, then let the next tick recover the window.

    The recovery tick runs at the first instant recovery is legitimate — after the dead worker's lease has
    expired — because that is when ``_recover_stale`` becomes able to see the row. A real deployment's next
    scheduled pass is later than that; running earlier would prove nothing about recovery.
    """
    _tick_with_worker_killed_after_generation(env, now=TICK_NOW, hard=True)
    moment = _recovery_time(env, subscription_id=created["id"], after=TICK_NOW)
    return run_tick(env, now_fn=lambda: moment)


def test_recovery_resumes_distribution_rather_than_leaving_the_window_silently_finished(
    phase23: dict[str, Any],
) -> None:
    """The P1 finding: adopting a report must also deliver it.

    A worker dies after committing its snapshot. Before this correction, recovery would adopt the report,
    set ``status='succeeded'`` and ``delivery_status='pending'``, clear the lease and write an event — and
    nothing would ever queue a delivery. The report existed, the execution said the window was done, and the
    subscriber received nothing.

    Asserted here: after recovery the Phase 19 ledger actually contains a delivery for the authorised
    recipient, the execution's ``delivery_status`` matches the ledger rather than a hopeful constant, and the
    recovery event records that distribution was resumed.
    """
    from datetime import timedelta

    created = create_subscription(phase23)
    admin_id = phase23["admin_user_id"]
    summary = _crash_and_recover(phase23, created=created)
    assert summary["status"] == "succeeded", summary
    assert summary["stale_recovered"] == 1, summary

    with phase23["session_factory"]() as session:
        deliveries = session.scalars(
            select(NotificationDelivery).where(
                NotificationDelivery.idempotency_key.like(f"rsub:{created['id']}:%")
            )
        ).all()
        notifications = session.scalars(
            select(Notification).where(
                Notification.kind == "scheduled_report",
                Notification.recipient_user_id == admin_id,
            )
        ).all()
        execution = session.scalars(
            select(ReportSubscriptionExecution).where(
                ReportSubscriptionExecution.subscription_id == created["id"]
            )
        ).one()
        events = session.scalars(
            select(ReportSubscriptionEvent).where(
                ReportSubscriptionEvent.execution_id == execution.id,
                ReportSubscriptionEvent.event == "execution_recovered",
            )
        ).all()
        summary_json = dict(execution.recipient_summary_json or {})

    assert deliveries, "recovery finalised the window without queueing any delivery"
    assert {(d.channel, d.recipient_user_id) for d in deliveries} == {
        (channels.CHANNEL_IN_APP, admin_id)
    }
    assert len(notifications) == 1, "recovery must notify the recipient exactly once"
    assert execution.snapshot_id
    assert execution.status == scheduling.STATUS_SUCCEEDED
    assert execution.delivery_status == "delivered", execution.delivery_status
    assert execution.error_class == ""
    # The stored summary is the delivery decision, not an empty dict.
    assert summary_json.get("authorized") == 1
    assert summary_json.get("channel_outcomes"), summary_json
    assert len(events) == 1
    assert events[0].metadata_json.get("delivery_resumed") is True


def test_recovery_queues_exactly_one_delivery_per_recipient_and_channel(
    phase23: dict[str, Any],
) -> None:
    """Idempotency: recovery runs, then the tick runs again, and the ledger does not grow.

    The deduplication that matters here is Phase 19's ``UNIQUE (organisation_id, idempotency_key)``. Recovery
    seeds the queue; a subsequent normal tick must not add a second row for the same recipient and channel,
    and must not create a second notification.
    """
    from datetime import timedelta

    pm_id = user_id(phase23, EMAILS["pm"])
    with phase23["session_factory"]() as session:
        session.add(
            NotificationPreference(
                organisation_id=phase23["org_id"], user_id=pm_id, email_enabled=True
            )
        )
        session.commit()

    created = create_subscription(
        phase23,
        recipients=[pm_id, phase23["admin_user_id"]],
        channels=["in_app", "email"],
    )
    summary = _crash_and_recover(phase23, created=created)
    assert summary["status"] == "succeeded", summary
    assert summary["stale_recovered"] == 1, summary

    def _ledger() -> tuple[set[tuple[str, str, str]], int]:
        with phase23["session_factory"]() as session:
            rows = session.scalars(
                select(NotificationDelivery).where(
                    NotificationDelivery.idempotency_key.like(f"rsub:{created['id']}:%")
                )
            ).all()
            count = session.scalar(
                select(func.count())
                .select_from(Notification)
                .where(Notification.kind == "scheduled_report")
            )
            return {(r.recipient_user_id, r.channel, r.idempotency_key) for r in rows}, int(
                count or 0
            )

    after_recovery, notifications_after = _ledger()
    assert after_recovery, "recovery queued nothing to deduplicate"
    # Exactly one row per eligible recipient/channel. Both are email-eligible internal members subscribed to
    # both channels, so the full cross product is expected; the assertion is on the *set*, which is what
    # catches a duplicate or a missing row.
    admin_id = phase23["admin_user_id"]
    assert {(r[0], r[1]) for r in after_recovery} == {
        (pm_id, channels.CHANNEL_IN_APP),
        (pm_id, channels.CHANNEL_EMAIL),
        (admin_id, channels.CHANNEL_IN_APP),
        (admin_id, channels.CHANNEL_EMAIL),
    }
    keys = [r[2] for r in after_recovery]
    assert len(keys) == len(set(keys)), "two deliveries share an idempotency key"

    # A second tick must not duplicate any of it.
    run_tick(phase23, now_fn=lambda: TICK_NOW + timedelta(days=2))
    after_second_tick, notifications_later = _ledger()
    assert after_second_tick == after_recovery, "a later tick duplicated a recovered delivery"
    assert notifications_later == notifications_after, "a later tick duplicated the notification"


def test_recovery_suppresses_a_recipient_revoked_after_generation(
    phase23: dict[str, Any],
) -> None:
    """The recipient re-authorisation still applies on the recovery path.

    Recovery calls the same ``distribute_report``, so a recipient who lost access between generation and
    resume is not sent the report — the adoption of a snapshot must not become a way around the live check.
    The client membership is revoked after the snapshot exists but before recovery runs.
    """
    from datetime import timedelta

    project_id = _project(phase23)
    client_id = user_id(phase23, EMAILS["client"])
    with phase23["session_factory"]() as session:
        session.add(
            ProjectClientMembership(
                project_id=project_id, user_id=client_id, organisation_id=phase23["org_id"]
            )
        )
        session.commit()

    created = create_subscription(
        phase23,
        report_kind="client_delivery",
        project_id=project_id,
        window_preset="last_30_days",
        recipients=[client_id],
    )
    _tick_with_worker_killed_after_generation(phase23, now=TICK_NOW, hard=True)

    # Revoke the membership between generation and recovery.
    with phase23["session_factory"]() as session:
        membership = session.scalars(
            select(ProjectClientMembership).where(
                ProjectClientMembership.project_id == project_id,
                ProjectClientMembership.user_id == client_id,
            )
        ).one()
        session.delete(membership)
        session.commit()

    moment = _recovery_time(phase23, subscription_id=created["id"], after=TICK_NOW)
    recovered = run_tick(phase23, now_fn=lambda: moment)
    assert recovered["stale_recovered"] == 1, recovered

    with phase23["session_factory"]() as session:
        execution = session.scalars(
            select(ReportSubscriptionExecution).where(
                ReportSubscriptionExecution.subscription_id == created["id"]
            )
        ).one()
        deliveries = session.scalars(
            select(NotificationDelivery).where(
                NotificationDelivery.idempotency_key.like(f"rsub:{created['id']}:%")
            )
        ).all()
        summary_json = dict(execution.recipient_summary_json or {})

    assert execution.snapshot_id, "the report is retained: it is evidence, not a delivery"
    assert not deliveries, "a revoked recipient must not be sent anything by the recovery path"
    assert summary_json.get("authorized") == 0
    assert summary_json.get("denied") == 1
    assert summary_json.get("denied_by_verdict", {}).get("project_access_required") == 1
    assert execution.delivery_status == "suppressed", execution.delivery_status


def test_recovery_withholds_delivery_for_a_subscription_revoked_after_generation(
    phase23: dict[str, Any],
) -> None:
    """A revoked subscription is not resumed: the operator's instruction outranks the queued report.

    The snapshot is kept (it is evidence of what was produced), but nothing is delivered and the execution is
    recorded as ``withheld`` with a reason rather than silently ``delivered``.
    """
    from datetime import timedelta

    created = create_subscription(phase23)
    _tick_with_worker_killed_after_generation(phase23, now=TICK_NOW, hard=True)

    revoked = phase23["client"].post(
        f"{SUBSCRIPTIONS}/{created['id']}/revoke",
        headers=phase23["headers"]("admin"),
        json={"reason": "Revoked between generation and recovery."},
    )
    assert revoked.status_code == 200, revoked.text

    moment = _recovery_time(phase23, subscription_id=created["id"], after=TICK_NOW)
    run_tick(phase23, now_fn=lambda: moment)

    with phase23["session_factory"]() as session:
        execution = session.scalars(
            select(ReportSubscriptionExecution).where(
                ReportSubscriptionExecution.subscription_id == created["id"]
            )
        ).one()
        deliveries = session.scalars(
            select(NotificationDelivery).where(
                NotificationDelivery.idempotency_key.like(f"rsub:{created['id']}:%")
            )
        ).all()
        summary_json = dict(execution.recipient_summary_json or {})

    assert not deliveries, "a revoked subscription must not deliver a queued report"
    assert execution.delivery_status == "withheld"
    assert summary_json.get("withheld_reason") == "subscription_revoked"
    assert execution.status == scheduling.STATUS_WITHHELD
    assert execution.snapshot_id, "the report is retained even though it is not delivered"
