import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as apiClient from "../api/client";
import {
  can,
  deliveryStateBadgeClass,
  deliveryStateLabel,
  executionStatusLabel,
  lastInvocationLine,
  ReportSubscriptionsView,
  subscriptionConditionLine,
  subscriptionStatusBadgeClass,
} from "../components/ReportSubscriptionsView";
import type {
  ReportSubscriptionCatalogueResponse,
  ReportSubscriptionDto,
  ReportSubscriptionHealthResponse,
  ReportSubscriptionListResponse,
  ReportSubscriptionPreviewResponse,
} from "../types/cat";

const originalFetch = globalThis.fetch;

/* ── Fixtures ─────────────────────────────────────────────────────────────── */

function catalogue(
  overrides: Partial<ReportSubscriptionCatalogueResponse["authority"]> = {},
): ReportSubscriptionCatalogueResponse {
  return {
    report_kinds: [
      {
        key: "executive",
        label: "Executive portfolio",
        project_scoped: false,
        manager_audience: true,
        client_visible: false,
        default_sections: ["portfolio_health"],
        sections: ["portfolio_health", "sla_compliance"],
        authorable: true,
      },
      {
        key: "project",
        label: "Project",
        project_scoped: true,
        manager_audience: true,
        client_visible: false,
        default_sections: ["project_summary"],
        sections: ["project_summary"],
        authorable: true,
      },
      {
        key: "client_delivery",
        label: "Client delivery",
        project_scoped: true,
        manager_audience: false,
        client_visible: true,
        default_sections: ["delivery_summary"],
        sections: ["delivery_summary"],
        authorable: false,
      },
    ],
    cadences: ["daily", "weekly", "monthly"],
    window_presets: ["calendar_month", "relative", "last_30_days"],
    timezones: ["UTC"],
    channels: ["in_app", "email"],
    recipient_modes: ["explicit", "role"],
    role_tokens: [
      { key: "org_admins", label: "Organisation administrators" },
      { key: "project_managers", label: "Project managers" },
      { key: "project_clients", label: "Client portal members of this project" },
    ],
    catch_up_policies: ["skip", "run_once"],
    limits: {
      max_recipients: 50,
      max_sections: 12,
      max_name_length: 160,
      max_attempts: 50,
      max_catchup_hours: 720,
      min_reason_length: 8,
    },
    authority: {
      role: "admin",
      allowed_kinds: ["executive", "project"],
      can_manage_project_scoped: true,
      can_manage_organisation_wide: true,
      can_manually_run: true,
      can_pause_resume_revoke: true,
      can_read: true,
      ...overrides,
    },
    honesty: {
      scheduler: "The platform installs no scheduler; a tick must be invoked.",
      email: "Email is deferred when no transport is configured.",
      clients: "Only client-delivery reports may reach a client account.",
    },
  };
}

function health(
  overrides: Partial<ReportSubscriptionHealthResponse> = {},
): ReportSubscriptionHealthResponse {
  return {
    provider: null,
    provider_problem: "",
    invocation: "python -m app.workers.reporting --once",
    scheduler_running: false,
    scheduler_installed: false,
    last_tick: null,
    last_dry_run: null,
    last_invocation: null,
    verified: false,
    heartbeat_stale_after_seconds: 900,
    subscriptions: { active: 1, paused: 0, revoked: 0 },
    execution_counts: { succeeded: 2, failed: 0, missed: 1 },
    executions_total: 3,
    email_configured: false,
    email_channel_state: "deferred",
    email_channel_label: "Deferred — transport not configured",
    notes: [
      "The platform starts no scheduler of its own. A subscription runs only when this command is invoked: python -m app.workers.reporting --once",
      "No email transport is configured in this deployment, so email deliveries remain queued and are reported as deferred — never as sent.",
    ],
    ...overrides,
  };
}

function subscription(overrides: Partial<ReportSubscriptionDto> = {}): ReportSubscriptionDto {
  return {
    id: "sub-1",
    subscription_key: "monthly-exec",
    name: "Monthly executive pack",
    description: "Board pack.",
    status: "active",
    status_label: "Active",
    report_kind: "executive",
    report_label: "Executive portfolio",
    project_id: null,
    sections: ["portfolio_health"],
    period: {
      window_preset: "calendar_month",
      window_days: 30,
      window_end_offset_days: 0,
      description: "The whole previous calendar month (ending 0 day(s) before the run).",
    },
    cadence: "monthly",
    cadence_summary: "Monthly on day 1 at 06:00 (UTC).",
    timezone: "UTC",
    next_window: {
      window_key: "m:2026-04",
      window_start_at: "2026-04-01T06:00:00+00:00",
      scheduled_for: "2026-04-01T06:00:00+00:00",
    },
    next_window_at: "2026-04-01T06:00:00+00:00",
    latest_window: null,
    channels: ["in_app", "email"],
    email_configured: false,
    channels_detail: [
      { channel: "in_app", state: "delivered", label: "Delivered", counts: { delivered: 1 } },
      {
        channel: "email",
        state: "deferred",
        label: "Deferred — transport not configured",
        counts: { deferred: 1 },
      },
    ],
    recipient_mode: "explicit",
    recipients: ["user-1"],
    last_execution: null,
    delivery: {
      state: "deferred",
      label: "Deferred",
      channels: {
        in_app: { channel: "in_app", state: "delivered", label: "Delivered" },
        email: { channel: "email", state: "deferred", label: "Deferred" },
      },
    },
    running: false,
    retry: null,
    condition:
      "Active. In-app delivery will happen when the tick runs; email is deferred because this deployment has no email transport configured.",
    version: 1,
    paused_at: null,
    revoked_at: null,
    revoked_reason: "",
    created_by_id: "user-1",
    updated_by_id: "user-1",
    created_at: "2026-03-01T09:00:00+00:00",
    updated_at: "2026-03-01T09:00:00+00:00",
    ...overrides,
  };
}

function preview(): ReportSubscriptionPreviewResponse {
  return {
    draft: true,
    status: "active",
    definition: {},
    cadence_summary: "Monthly on day 31 at 06:00 (UTC); short months run on their last day.",
    windows: [
      {
        window_key: "m:2026-05",
        window_start_at: "2026-05-01T06:00:00+00:00",
        scheduled_for: "2026-05-01T06:00:00+00:00",
        report_period: {
          start_date: "2026-04-01",
          end_date: "2026-04-30",
          days: 30,
          timezone: "UTC",
          description: "The whole previous calendar month.",
        },
      },
    ],
    audience: {
      requested: 2,
      authorized: 1,
      denied: 1,
      verdict_counts: { authorized: 1, insufficient_role: 1 },
      denied_by_verdict: { insufficient_role: 1 },
      recipients: [{ user_id: "user-1", display_name: "Elena Rostova", email_eligible: true }],
    },
    audience_detail: [],
    channel_plan: [
      { channel: "in_app", state: "pending", label: "Queued" },
      { channel: "email", state: "deferred", label: "Deferred — transport not configured" },
    ],
    would_run: true,
    notes: ["Nothing is saved by a preview."],
  };
}

/* ── Stubs ────────────────────────────────────────────────────────────────── */

function stubWorkspace(
  options: {
    catalogue?: ReportSubscriptionCatalogueResponse;
    health?: ReportSubscriptionHealthResponse;
    items?: ReportSubscriptionDto[];
  } = {},
) {
  const rows = options.items ?? [subscription()];
  vi.spyOn(apiClient.api, "getReportSubscriptionCatalogue").mockResolvedValue(
    options.catalogue ?? catalogue(),
  );
  vi.spyOn(apiClient.api, "getReportSubscriptionHealth").mockResolvedValue(
    options.health ?? health(),
  );
  const listResponse: ReportSubscriptionListResponse = {
    items: rows,
    total: rows.length,
    offset: 0,
    limit: 100,
  };
  vi.spyOn(apiClient.api, "listReportSubscriptions").mockResolvedValue(listResponse);
  vi.spyOn(apiClient.api, "getReportSubscription").mockResolvedValue(rows[0]);
  vi.spyOn(apiClient.api, "listReportSubscriptionExecutions").mockResolvedValue({
    items: [],
    total: 0,
    offset: 0,
    limit: 25,
  });
  vi.spyOn(apiClient.api, "listReportSubscriptionEvents").mockResolvedValue({
    items: [
      {
        id: "evt-1",
        event: "subscription_created",
        summary: "Created subscription 'Monthly executive pack'.",
        actor_id: "user-1",
        execution_id: null,
        metadata: { reason: "Authored for the board." },
        created_at: "2026-03-01T09:00:00+00:00",
      },
    ],
    total: 1,
    offset: 0,
    limit: 25,
  });
}

function renderView(props: { currentRole?: string } = {}) {
  return render(<ReportSubscriptionsView currentRole={props.currentRole} />);
}

beforeEach(() => {
  globalThis.fetch = vi.fn() as unknown as typeof fetch;
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  globalThis.fetch = originalFetch;
});

/* ── Vocabulary ───────────────────────────────────────────────────────────── */

describe("Phase 23 delivery-state vocabulary", () => {
  it("never calls a queued or deferred channel 'Delivered'", () => {
    // The whole point: there is no word for "sent" that a disabled transport could borrow.
    expect(deliveryStateLabel("deferred")).toContain("Deferred");
    expect(deliveryStateLabel("pending")).toBe("Queued");
    expect(deliveryStateLabel("suppressed")).toContain("Not sent");
    expect(deliveryStateLabel("unknown")).toContain("Unconfirmed");
    expect(deliveryStateLabel("partial")).toBe("Partially delivered");
    expect(deliveryStateLabel("not_run")).toBe("Never executed");
    expect(deliveryStateLabel("delivered")).toBe("Delivered");
    for (const state of ["deferred", "pending", "suppressed", "unknown", "partial", "not_run"]) {
      expect(deliveryStateLabel(state).toLowerCase()).not.toBe("sent");
    }
  });

  it("gives every state an undefined-safe label", () => {
    expect(deliveryStateLabel(undefined)).toBe("Never executed");
    expect(deliveryStateBadgeClass(undefined)).toBe("badge");
  });

  it("marks only a genuine send as a success badge", () => {
    expect(deliveryStateBadgeClass("delivered")).toContain("badge-success");
    for (const state of ["deferred", "pending", "suppressed", "unknown"]) {
      expect(deliveryStateBadgeClass(state)).not.toContain("badge-success");
    }
  });

  it("distinguishes a missed window from a success and from an unknown status", () => {
    expect(executionStatusLabel("missed")).toContain("nothing invoked the tick");
    expect(executionStatusLabel("succeeded")).toBe("Succeeded");
    expect(executionStatusLabel("something_new")).toBe("something_new");
    expect(executionStatusLabel(undefined)).toBe("Unknown");
  });

  it("badges subscription status without implying health", () => {
    expect(subscriptionStatusBadgeClass("active")).toContain("badge-success");
    expect(subscriptionStatusBadgeClass("paused")).toContain("badge-warning");
    expect(subscriptionStatusBadgeClass("revoked")).toContain("badge-danger");
  });

  it("says a revoked subscription is terminal and a paused one records misses", () => {
    expect(subscriptionConditionLine(subscription({ status: "revoked" }))).toContain(
      "never run again",
    );
    expect(subscriptionConditionLine(subscription({ status: "paused" }))).toContain(
      "recorded as missed",
    );
    // An active subscription with an email channel on a transport-less deployment says exactly that.
    expect(subscriptionConditionLine(subscription())).toContain("email is deferred");
    // With no email channel at all, the sentence is the one about the tick nobody invokes.
    expect(
      subscriptionConditionLine(
        subscription({
          channels: ["in_app"],
          channels_detail: [
            { channel: "in_app", state: "delivered", label: "Delivered", counts: { delivered: 1 } },
          ],
          condition: "",
        }),
      ),
    ).toContain("no scheduler");
  });

  it("describes an invocation by what it actually did", () => {
    expect(lastInvocationLine(null)).toContain("No invocation evidence");
    const never = lastInvocationLine(health());
    expect(never).toContain("nothing has run");

    const dry = lastInvocationLine(
      health({
        last_dry_run: {
          id: "hb-1",
          mode: "report_dry_run",
          status: "succeeded",
          worker_id: "w",
          started_at: "2026-03-02T09:00:00+00:00",
          finished_at: "2026-03-02T09:00:00+00:00",
          age_seconds: 10,
          stale: false,
          executed: false,
          executions_claimed: 0,
          executions_completed: 0,
          executions_failed: 0,
          missed_windows: 0,
          error_class: "",
          is_dry_run: true,
          verified: false,
          verified_definition: "A non-dry-run pass succeeded recently.",
        },
        last_invocation: {
          id: "hb-1",
          mode: "report_dry_run",
          status: "succeeded",
          worker_id: "w",
          started_at: "2026-03-02T09:00:00+00:00",
          finished_at: "2026-03-02T09:00:00+00:00",
          age_seconds: 10,
          stale: false,
          executed: false,
          executions_claimed: 0,
          executions_completed: 0,
          executions_failed: 0,
          missed_windows: 0,
          error_class: "",
          is_dry_run: true,
          verified: false,
          verified_definition: "A non-dry-run pass succeeded recently.",
        },
      }),
    );
    expect(dry).toContain("dry run");
    expect(dry).toContain("not evidence");
  });

  it("derives every control from the API's authority declaration", () => {
    expect(can(null, "manage")).toBe(false);
    const admin = catalogue();
    expect(can(admin, "manage")).toBe(true);
    expect(can(admin, "organisationWide")).toBe(true);
    expect(can(admin, "manuallyRun")).toBe(true);

    const pm = catalogue({
      role: "pm",
      allowed_kinds: ["project", "client_delivery"],
      can_manage_organisation_wide: false,
      can_manually_run: false,
    });
    expect(can(pm, "manage")).toBe(true);
    expect(can(pm, "organisationWide")).toBe(false);
    expect(can(pm, "manuallyRun")).toBe(false);
  });
});

/* ── Rendering ────────────────────────────────────────────────────────────── */

describe("Phase 23 subscriptions workspace", () => {
  it("states on screen that no scheduler exists", async () => {
    stubWorkspace();
    renderView();

    const disclaimer = await screen.findByTestId("subscriptions-no-scheduler");
    expect(disclaimer).toHaveTextContent("installs no scheduler");
    expect(disclaimer).toHaveTextContent("python -m app.workers.reporting --once");
  });

  it("reports the email channel as deferred, never as sent", async () => {
    stubWorkspace();
    renderView();

    // The testid is present on the first render, before health has loaded, and the pre-load text is
    // "Never executed" — so finding the element does not mean the payload arrived. Wait for the payload.
    const line = await screen.findByTestId("subscriptions-email-state");
    await waitFor(() => expect(line).toHaveTextContent("Deferred"));
    expect(line).toHaveTextContent("no transport is configured");
    expect(line).not.toHaveTextContent("Delivered");
  });

  it("never reports the email channel as queued when no transport is configured", async () => {
    // The health payload's own invariant is `email_channel_state = pending if email_configured else deferred`
    // (report_subscription_service.py). This test pins the *screen* to that invariant even when the field
    // disagrees with `email_configured`: with no transport, "Queued" would claim a delivery that cannot
    // happen, and an operator reading only this line would go looking for a queue that will never drain.
    stubWorkspace({
      health: health({ email_configured: false, email_channel_state: "pending" }),
    });
    renderView();

    // Same lesson as the test above: the testid exists before health loads, and the pre-load text is
    // "Never executed" — so waiting for the element is not waiting for the payload.
    const line = await screen.findByTestId("subscriptions-email-state");
    await waitFor(() => expect(line).toHaveTextContent("Deferred"));
    expect(line).not.toHaveTextContent("Queued");
    expect(line).toHaveTextContent("no transport is configured");
  });

  it("shows the honest per-channel state for a subscription, not one blended badge", async () => {
    stubWorkspace();
    renderView();

    const chips = await screen.findByTestId("subscription-channel-states");
    const inApp = within(chips).getByTestId("subscription-channel-in_app");
    const email = within(chips).getByTestId("subscription-channel-email");
    expect(inApp).toHaveAttribute("data-state", "delivered");
    expect(email).toHaveAttribute("data-state", "deferred");
    expect(email).toHaveTextContent("Deferred");
  });

  it("renders the resolved period next to the row, not just its name", async () => {
    stubWorkspace();
    renderView();
    const row = await screen.findByTestId("subscription-row");
    expect(within(row).getByText(/previous calendar month/i)).toBeInTheDocument();
    expect(within(row).getByText("monthly")).toBeInTheDocument();
  });

  it("renders the subscription's condition in the detail view instead of a bare 'Active' chip", async () => {
    stubWorkspace();
    renderView();
    const row = await screen.findByTestId("subscription-row");
    await userEvent.click(row);
    const condition = await screen.findByTestId("subscription-condition");
    expect(condition).toHaveTextContent("email is deferred");
  });

  it("offers no control the catalogue says this actor may not use", async () => {
    stubWorkspace({
      catalogue: catalogue({
        role: "pm",
        allowed_kinds: ["project", "client_delivery"],
        can_manage_organisation_wide: false,
        can_manually_run: false,
      }),
      items: [
        subscription({
          id: "sub-pm",
          report_kind: "project",
          project_id: "project-1",
          report_label: "Project",
          cadence_summary: "Monthly on day 1 at 06:00 (UTC).",
        }),
      ],
    });
    renderView({ currentRole: "pm" });

    await waitFor(() => expect(screen.getByTestId("subscription-row")).toBeInTheDocument());
    await userEvent.click(screen.getByTestId("subscription-row"));

    await waitFor(() => expect(screen.getByTestId("subscription-detail")).toBeInTheDocument());
    // Run-by-hand is an admin capability: the button must not exist at all for a PM.
    expect(screen.queryByTestId("subscription-run")).not.toBeInTheDocument();
    expect(screen.getByTestId("subscription-pause")).toBeInTheDocument();
  });

  it("requires a reason before a governance change and says why", async () => {
    stubWorkspace();
    const pause = vi.spyOn(apiClient.api, "pauseReportSubscription");
    renderView();

    await waitFor(() => expect(screen.getByTestId("subscription-row")).toBeInTheDocument());
    await userEvent.click(screen.getByTestId("subscription-row"));
    await waitFor(() => expect(screen.getByTestId("subscription-pause")).toBeInTheDocument());

    await userEvent.type(screen.getByTestId("subscription-reason"), "short");
    await userEvent.click(screen.getByTestId("subscription-pause"));

    const error = await screen.findByTestId("subscriptions-error");
    expect(error).toHaveTextContent("at least 8 characters");
    // Nothing was sent: the missing reason stops the request before it leaves the browser.
    expect(pause).not.toHaveBeenCalled();
  });

  it("does not claim a manual run produced a report", async () => {
    stubWorkspace();
    vi.spyOn(apiClient.api, "runReportSubscription").mockResolvedValue({
      execution_id: "exec-1",
      subscription_id: "sub-1",
      report_window_key: "m:2026-03",
      trigger: "manual",
      status: "claimed",
      reused_execution: false,
      note: "Queued. The reporting tick will claim this window; nothing is generated by this request.",
    });
    renderView();

    await waitFor(() => expect(screen.getByTestId("subscription-row")).toBeInTheDocument());
    await userEvent.click(screen.getByTestId("subscription-row"));
    await waitFor(() => expect(screen.getByTestId("subscription-run")).toBeInTheDocument());

    await userEvent.type(
      screen.getByTestId("subscription-reason"),
      "Running the pack early for the audit committee.",
    );
    await userEvent.click(screen.getByTestId("subscription-run"));

    const notice = await screen.findByTestId("subscriptions-notice");
    expect(notice).toHaveTextContent("m:2026-03");
    expect(notice).toHaveTextContent("Nothing was generated by");
    expect(notice).not.toHaveTextContent("Report delivered");
  });

  it("marks a revoked subscription as terminal on screen", async () => {
    stubWorkspace({
      items: [
        subscription({
          id: "sub-revoked",
          status: "revoked",
          status_label: "Revoked",
          revoked_at: "2026-03-05T09:00:00+00:00",
          revoked_reason: "Superseded by the quarterly pack.",
        }),
      ],
    });
    renderView();

    await waitFor(() => expect(screen.getByTestId("subscription-row")).toBeInTheDocument());
    await userEvent.click(screen.getByTestId("subscription-row"));

    const banner = await screen.findByTestId("subscription-revoked-banner");
    expect(banner).toHaveTextContent("Superseded by the quarterly pack.");
    expect(banner).toHaveTextContent("terminal");
    expect(screen.queryByTestId("subscription-actions")).not.toBeInTheDocument();
  });

  it("shows the configuration preview with windows, audience and channel plan", async () => {
    stubWorkspace();
    vi.spyOn(apiClient.api, "previewReportSubscriptionDraft").mockResolvedValue(preview());
    renderView();

    await screen.findByTestId("subscription-form");
    await userEvent.click(screen.getByTestId("draft-preview"));

    const card = await screen.findByTestId("subscription-preview-card");
    expect(within(card).getByTestId("subscription-preview-windows")).toHaveTextContent("m:2026-05");
    expect(within(card).getByTestId("subscription-preview-audience")).toHaveTextContent(
      "1 of 2 recipient(s) authorised",
    );
    expect(within(card).getByTestId("subscription-preview-channels")).toHaveTextContent("Deferred");
    const notice = await screen.findByTestId("subscriptions-notice");
    expect(notice).toHaveTextContent("Nothing was saved");
  });

  it("does not render an execution history that implies health when nothing ran", async () => {
    stubWorkspace();
    renderView();

    await waitFor(() => expect(screen.getByTestId("subscription-row")).toBeInTheDocument());
    await userEvent.click(screen.getByTestId("subscription-row"));

    const empty = await screen.findByTestId("subscriptions-no-executions");
    expect(empty).toHaveTextContent("does not mean the subscription is healthy");
  });

  it("surfaces an API failure instead of silently showing an empty list", async () => {
    stubWorkspace();
    vi.spyOn(apiClient.api, "getReportSubscriptionCatalogue").mockRejectedValue(
      new Error("Reporting catalogue unavailable."),
    );
    renderView();

    const error = await screen.findByTestId("subscriptions-error");
    expect(error).toHaveTextContent("Reporting catalogue unavailable.");
  });

  it("shows the governance ledger with the actor distinction", async () => {
    stubWorkspace();
    renderView();

    await waitFor(() => expect(screen.getByTestId("subscription-row")).toBeInTheDocument());
    await userEvent.click(screen.getByTestId("subscription-row"));

    const events = await screen.findByTestId("subscription-events");
    expect(events).toHaveTextContent("subscription_created");
    expect(events).toHaveTextContent("actor user-1");
  });
});
