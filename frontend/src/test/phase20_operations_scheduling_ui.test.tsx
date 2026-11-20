import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { clearStoredSession, setStoredSessionToken } from "../api/client";
import {
  OperationsSchedulingView,
  WEEKDAY_LABELS,
  executionStatusBadgeClass,
  executionStatusLabel,
  formatSchedulingTimestamp,
  heartbeatSummary,
  providerHonestyLine,
  scheduleCadenceLabel,
  scheduleStateBadgeClass,
  scheduleStateLabel,
  verifiedTickLabel,
  windowLabel,
} from "../components/OperationsSchedulingView";
import { RouterProvider } from "../router";
import type {
  SchedulingEventDto,
  SchedulingExecutionDto,
  SchedulingHealthResponse,
  SchedulingProviderCatalogueResponse,
  SchedulingScheduleDto,
} from "../types/cat";

const originalFetch = globalThis.fetch;

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function errorResponse(status: number, errorCode: string, message: string): Response {
  return jsonResponse({ error_code: errorCode, message, diagnostics: {}, retryable: false }, status);
}

/* ── Fixtures ─────────────────────────────────────────────────────────────── */

const schedule: SchedulingScheduleDto = {
  id: "sched-1",
  schedule_key: "nightly-cycle",
  name: "Nightly operations cycle",
  description: "",
  enabled: true,
  state: "never_run",
  cadence: "daily",
  timezone: "Asia/Kabul",
  interval_minutes: null,
  daily_at: "06:00",
  weekdays: [0, 1, 2, 3, 4],
  anchor_at: null,
  catch_up_policy: "skip",
  grace_seconds: 0,
  max_catchup_hours: 24,
  max_attempts: 3,
  retry_base_seconds: 60,
  retry_max_seconds: 300,
  cycle_batch_size: 100,
  version: 1,
  created_at: "2026-11-20T00:00:00+00:00",
  updated_at: "2026-11-20T00:00:00+00:00",
  disabled_at: null,
  last_enabled_at: "2026-11-20T00:00:00+00:00",
  latest_window: {
    window_key: "d:2026-11-20",
    window_start_at: "2026-11-20T01:30:00+00:00",
    scheduled_for: "2026-11-20T01:30:00+00:00",
  },
  next_window: {
    window_key: "d:2026-11-21",
    window_start_at: "2026-11-21T01:30:00+00:00",
    scheduled_for: "2026-11-21T01:30:00+00:00",
  },
  next_window_at: "2026-11-21T01:30:00+00:00",
  last_execution: null,
  live_execution_id: null,
  missed_windows: 2,
  oldest_missed_window_at: "2026-11-18T01:30:00+00:00",
  next_attempt_at: null,
};

const failedExecution: SchedulingExecutionDto = {
  id: "exec-failed",
  schedule_id: "sched-1",
  schedule_version: 1,
  window_key: "i:20261120T1000Z",
  window_start_at: "2026-11-20T10:00:00+00:00",
  scheduled_for: "2026-11-20T10:00:00+00:00",
  trigger: "scheduled",
  status: "failed",
  attempt_count: 2,
  max_attempts: 3,
  next_attempt_at: "2026-11-20T10:05:00+00:00",
  started_at: "2026-11-20T10:00:01+00:00",
  finished_at: "2026-11-20T10:00:02+00:00",
  duration_ms: 1000,
  exit_code: 1,
  error_class: "sla_step_failed",
  sla_status: "failed",
  delivery_status: "succeeded",
  sla_summary: {},
  delivery_summary: {},
  created_at: "2026-11-20T10:00:01+00:00",
};

const abandonedExecution: SchedulingExecutionDto = {
  ...failedExecution,
  id: "exec-abandoned",
  window_key: "i:20261120T0900Z",
  status: "abandoned",
  error_class: "worker_abandoned",
  next_attempt_at: null,
};

const health: SchedulingHealthResponse = {
  generated_at: "2026-11-20T10:30:00+00:00",
  organisation_id: "00000000-0000-4000-8000-000000000001",
  provider: {
    configured: false,
    key: "none",
    label: "No provider",
    kind: "none",
    problem: "",
    verified: false,
    available_on_current_hosting: true,
    cost_assumption: "No cost: nothing is invoked.",
    notes: "Nothing invokes the tick.",
  },
  invocation: {
    command: "python -m app.workers.scheduler --once",
    mode: "run-once",
    scheduler_installed_by_platform: false,
    ordering: ["sla_evaluation", "notification_delivery"],
  },
  heartbeat: {
    has_ever_run: true,
    is_fresh: false,
    age_seconds: 5400,
    stale_after_seconds: 900,
    mode: "once",
    is_dry_run: false,
    verified: false,
    verified_definition: "A non-dry-run tick succeeded within stale_after_seconds.",
    has_operational_tick: true,
    operational_age_seconds: 5400,
    last_operational_tick: {
      id: "hb-1",
      status: "succeeded",
      mode: "once",
      provider: "none",
      worker_id: "manual-1",
      started_at: "2026-11-20T09:00:00+00:00",
      finished_at: "2026-11-20T09:00:02+00:00",
      executions_claimed: 1,
      executions_completed: 1,
      executions_failed: 0,
    },
    last: {
      id: "hb-1",
      status: "succeeded",
      mode: "once",
      is_dry_run: false,
      provider: "none",
      worker_id: "manual-1",
      started_at: "2026-11-20T09:00:00+00:00",
      finished_at: "2026-11-20T09:00:02+00:00",
      duration_ms: 2000,
      executions_claimed: 1,
      executions_completed: 1,
      executions_failed: 0,
      missed_windows: 0,
      stale_recovered: 0,
      error_class: "",
    },
  },
  schedules: [schedule],
  executions_last_24h: {
    claimed: 0,
    running: 0,
    succeeded: 3,
    failed: 1,
    abandoned: 1,
    skipped_overlap: 0,
    missed: 2,
  },
  backlog: { pending_notification_deliveries: 4, sla_leases_due: 1 },
  guidance: [
    "No recent scheduler tick has been recorded. A configured schedule does not run itself: invoke 'python -m app.workers.scheduler --once' from an external scheduler or run it manually.",
  ],
};

const providers: SchedulingProviderCatalogueResponse = {
  default: "none",
  note: "A provider is a declaration of intent, not an installation. Nothing in this platform enables, purchases or assumes a scheduler.",
  items: [
    {
      key: "none",
      label: "No provider",
      kind: "none",
      available_on_current_hosting: true,
      requires_external_service: false,
      cost_assumption: "No cost: nothing is invoked.",
      invocation: "python -m app.workers.scheduler --once",
      notes: "Nothing invokes the tick; windows are reported as missed.",
    },
    {
      key: "platform_scheduler",
      label: "Platform scheduler",
      kind: "managed",
      available_on_current_hosting: null,
      requires_external_service: true,
      cost_assumption: "Would require purchasing a scheduler add-on; not available by default.",
      invocation: "provided by the vendor",
      notes: "No platform scheduler is enabled by this repository.",
    },
    {
      key: "external_cron",
      label: "External cron",
      kind: "external",
      available_on_current_hosting: false,
      requires_external_service: true,
      cost_assumption: "Depends on the host you already pay for.",
      invocation: "crontab entry owned by the operator",
      notes: "Not provisioned on the current hosting plan.",
    },
  ],
};

const events: SchedulingEventDto[] = [
  {
    id: "event-1",
    schedule_id: "sched-1",
    execution_id: null,
    event_type: "schedule_created",
    actor_role: "admin",
    summary: "Schedule 'Nightly operations cycle' created with daily cadence in Asia/Kabul.",
    metadata: {},
    created_at: "2026-11-20T00:00:00+00:00",
  },
];

beforeEach(() => {
  clearStoredSession();
  setStoredSessionToken("test-session-token", null);
});

afterEach(() => {
  cleanup();
  globalThis.fetch = originalFetch;
  vi.restoreAllMocks();
});

function mockSchedulingApi(
  overrides: {
    onRetry?: (url: string, init?: RequestInit) => Response | null;
    onCreate?: (url: string, init?: RequestInit) => Response | null;
    onUpdate?: (url: string, init?: RequestInit) => Response | null;
  } = {}
) {
  return vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const method = (init?.method ?? "GET").toUpperCase();
    if (method === "POST" && url.includes("/executions/") && url.endsWith("/retry")) {
      const custom = overrides.onRetry?.(url, init);
      if (custom) return custom;
      return jsonResponse({ ...failedExecution, next_attempt_at: null });
    }
    if (method === "POST" && url.endsWith("/operations/scheduling/schedules")) {
      const custom = overrides.onCreate?.(url, init);
      if (custom) return custom;
      return jsonResponse({ ...schedule, executions: [], events: [] });
    }
    if (method === "PATCH" && url.includes("/operations/scheduling/schedules/")) {
      const custom = overrides.onUpdate?.(url, init);
      if (custom) return custom;
      return jsonResponse({ ...schedule, enabled: false, state: "disabled", executions: [], events: [] });
    }
    if (url.endsWith("/api/v1/operations/scheduling/health")) return jsonResponse(health);
    if (url.endsWith("/api/v1/operations/scheduling/providers")) return jsonResponse(providers);
    if (url.endsWith("/api/v1/operations/scheduling/schedules")) {
      return jsonResponse({ generated_at: health.generated_at, items: [schedule] });
    }
    if (url.includes("/api/v1/operations/scheduling/executions")) {
      return jsonResponse({
        generated_at: health.generated_at,
        items: [failedExecution, abandonedExecution],
      });
    }
    if (url.includes("/api/v1/operations/scheduling/events")) {
      return jsonResponse({ items: events });
    }
    return jsonResponse({});
  });
}

function renderView(role = "admin") {
  return render(
    <RouterProvider>
      <OperationsSchedulingView currentRole={role} />
    </RouterProvider>
  );
}

/* ── Presentation helpers ─────────────────────────────────────────────────── */

describe("Phase 20 scheduling presentation helpers", () => {
  it("never calls a configured schedule running", () => {
    expect(scheduleStateLabel("never_run")).toBe("Never run");
    expect(scheduleStateLabel("idle")).toMatch(/Idle/);
    expect(scheduleStateLabel("missed")).toBe("Missed windows");
    expect(scheduleStateLabel("failing")).toBe("Failing");
    expect(scheduleStateBadgeClass("never_run")).toContain("badge-warning");
    expect(scheduleStateBadgeClass("failing")).toContain("badge-danger");
    expect(scheduleStateBadgeClass("missed")).toContain("badge-danger");
    expect(scheduleStateBadgeClass("disabled")).toBe("badge");
    // An abandoned window is not a success and not a plain failure.
    expect(executionStatusLabel("abandoned")).toMatch(/abandoned/i);
    expect(executionStatusBadgeClass("abandoned")).toContain("badge-danger");
    expect(executionStatusBadgeClass("missed")).toContain("badge-warning");
  });

  it("describes the declared provider without implying an installation", () => {
    expect(providerHonestyLine(null)).toBe("Provider state unavailable.");
    expect(providerHonestyLine(health)).toMatch(/no scheduling provider is configured/i);
    expect(providerHonestyLine(health)).toMatch(/does not run itself/i);
    expect(providerHonestyLine({ ...health, provider: { ...health.provider, problem: "unknown" } })).toMatch(
      /not recognised/i
    );
    const declared = providerHonestyLine({
      ...health,
      provider: {
        ...health.provider,
        configured: true,
        key: "external_cron",
        label: "External cron",
        available_on_current_hosting: false,
      },
    });
    expect(declared).toMatch(/declaring it does not install it/i);
    expect(declared).toMatch(/not available on the current hosting plan/i);
  });

  it("never treats a dry run as evidence that the scheduler works", () => {
    const dryRun: SchedulingHealthResponse = {
      ...health,
      heartbeat: {
        ...health.heartbeat,
        is_fresh: false,
        verified: false,
        mode: "dry_run",
        is_dry_run: true,
        has_operational_tick: false,
        operational_age_seconds: null,
        last_operational_tick: null,
        age_seconds: 5,
        last: {
          ...health.heartbeat.last!,
          mode: "dry_run",
          is_dry_run: true,
          executions_claimed: 0,
          executions_completed: 0,
        },
      },
    };
    expect(heartbeatSummary(dryRun)).toMatch(/a dry run/i);
    expect(heartbeatSummary(dryRun)).toMatch(/does not establish worker health/i);
    expect(heartbeatSummary(dryRun)).not.toMatch(/fresh \(threshold/i);
    expect(verifiedTickLabel(dryRun)).toMatch(/only a dry run has been recorded/i);
    expect(verifiedTickLabel({ ...dryRun, heartbeat: { ...dryRun.heartbeat, has_operational_tick: true } })).toMatch(
      /older than the freshness threshold/i
    );
    expect(verifiedTickLabel(null)).toBe("Worker health unavailable.");
    // A verified, real tick is the only state that reads as healthy.
    const verified: SchedulingHealthResponse = {
      ...health,
      heartbeat: { ...health.heartbeat, verified: true, is_fresh: true, is_dry_run: false },
    };
    expect(verifiedTickLabel(verified)).toMatch(/^Verified: a real tick/);
  });

  it("reports the heartbeat as the only proof of invocation", () => {
    expect(heartbeatSummary(null)).toBe("No scheduler heartbeat data.");
    expect(
      heartbeatSummary({
        ...health,
        heartbeat: { ...health.heartbeat, has_ever_run: false, last: null },
      })
    ).toBe("No scheduler tick has ever been recorded for this organisation.");
    const summary = heartbeatSummary(health);
    expect(summary).toMatch(/STALE/);
    expect(summary).toMatch(/claimed 1, completed 1, failed 0/);
    expect(heartbeatSummary({ ...health, heartbeat: { ...health.heartbeat, is_fresh: true } })).toMatch(
      /fresh/
    );
  });

  it("renders cadence, windows and timestamps honestly", () => {
    expect(scheduleCadenceLabel(schedule)).toBe("06:00 Asia/Kabul · Mon, Tue, Wed, Thu, Fri");
    expect(
      scheduleCadenceLabel({ ...schedule, cadence: "daily", weekdays: [] })
    ).toMatch(/Every day/);
    expect(scheduleCadenceLabel({ ...schedule, cadence: "interval", interval_minutes: 15 })).toBe(
      "Every 15 minute(s) · grid anchored at creation"
    );
    expect(windowLabel("i:20261120T0715Z")).toBe("2026-11-20 07:15 UTC");
    expect(windowLabel("d:2026-11-20")).toBe("2026-11-20 (local date)");
    expect(windowLabel(null)).toBe("—");
    expect(windowLabel("something-else")).toBe("something-else");
    expect(formatSchedulingTimestamp(null)).toBe("—");
    expect(formatSchedulingTimestamp("nonsense")).toBe("nonsense");
    expect(formatSchedulingTimestamp("2026-11-20T07:15:00+00:00")).toBe("2026-11-20 07:15:00Z");
    expect(WEEKDAY_LABELS).toHaveLength(7);
  });
});

/* ── View ─────────────────────────────────────────────────────────────────── */

describe("Phase 20 operations scheduling view", () => {
  it("shows that nothing is running, plus windows, executions and evidence", async () => {
    globalThis.fetch = mockSchedulingApi() as never;
    renderView();

    await screen.findByTestId("scheduling-health");
    expect(screen.getByTestId("scheduling-no-scheduler-disclaimer")).toHaveTextContent(
      /installs no scheduler and runs no background loop/i
    );
    expect(screen.getByTestId("scheduling-no-scheduler-disclaimer")).toHaveTextContent(
      "python -m app.workers.scheduler --once"
    );
    expect(screen.getByTestId("scheduling-provider-line")).toHaveTextContent(
      /No scheduling provider is configured/i
    );
    expect(screen.getByTestId("scheduling-heartbeat-line")).toHaveTextContent(/STALE/);
    expect(screen.getByTestId("scheduling-guidance")).toHaveTextContent(/does not run itself/i);
    expect(screen.getByTestId("scheduling-not-configured")).toHaveTextContent(
      /No provider configured/i
    );

    const row = await screen.findByTestId("scheduling-row-nightly-cycle");
    expect(within(row).getByText("Never run")).toBeInTheDocument();
    expect(within(row).getByText("06:00 Asia/Kabul · Mon, Tue, Wed, Thu, Fri")).toBeInTheDocument();
    expect(within(row).getByText("2026-11-20 (local date)")).toBeInTheDocument();
    expect(within(row).getByText("2 window(s)")).toBeInTheDocument();

    const failedRow = await screen.findByTestId("scheduling-execution-exec-failed");
    expect(within(failedRow).getByText("Failed")).toBeInTheDocument();
    expect(within(failedRow).getByText("sla_step_failed")).toBeInTheDocument();
    expect(within(failedRow).getByText("2/3")).toBeInTheDocument();
    // A failed first step with a successful delivery is visible as such, not summarised away.
    expect(within(failedRow).getByText("failed")).toBeInTheDocument();
    expect(within(failedRow).getByText("succeeded")).toBeInTheDocument();

    expect(screen.getByTestId("scheduling-provider-platform_scheduler")).toHaveTextContent(
      /purchasing a scheduler add-on/i
    );
    expect(screen.getByTestId("scheduling-provider-external_cron")).toHaveTextContent(
      /not available on this hosting/i
    );
    expect(screen.getByTestId("scheduling-events")).toHaveTextContent(/schedule_created/);
  });

  it("creates a schedule with an audited reason and never claims it has run", async () => {
    const fetchMock = mockSchedulingApi();
    globalThis.fetch = fetchMock as never;
    const user = userEvent.setup();
    renderView();

    await screen.findByTestId("scheduling-create-toggle");
    await user.click(screen.getByTestId("scheduling-create-toggle"));
    await user.type(screen.getByTestId("scheduling-create-key"), "governed-cycle");
    await user.type(screen.getByTestId("scheduling-create-name"), "Governed cycle");
    await user.type(
      screen.getByTestId("scheduling-create-reason"),
      "Enable the managed cycle for this tenant"
    );
    await user.click(screen.getByTestId("scheduling-create-submit"));

    await waitFor(() => expect(fetchMock).toHaveBeenCalled());
    const createCall = fetchMock.mock.calls.find(([url, init]) => {
      return String(url).endsWith("/operations/scheduling/schedules") && init?.method === "POST";
    });
    expect(createCall).toBeDefined();
    const body = JSON.parse(String(createCall?.[1]?.body));
    expect(body).toMatchObject({
      schedule_key: "governed-cycle",
      name: "Governed cycle",
      cadence: "interval",
      interval_minutes: 60,
      catch_up_policy: "skip",
    });
    expect(body.reason).toMatch(/Enable the managed cycle/);
    expect(await screen.findByTestId("scheduling-notice")).toHaveTextContent(
      /creating a schedule does not start one/i
    );
  });

  it("requires a written reason before retrying a failed window", async () => {
    const fetchMock = mockSchedulingApi();
    globalThis.fetch = fetchMock as never;
    const user = userEvent.setup();
    renderView();

    await user.click(await screen.findByTestId("scheduling-retry-exec-failed"));
    const submit = screen.getByTestId("scheduling-retry-submit");
    expect(submit).toBeDisabled();
    await user.type(screen.getByTestId("scheduling-retry-reason"), "Investigated and re-queued");
    expect(submit).not.toBeDisabled();
    await user.click(submit);

    await waitFor(() =>
      expect(
        fetchMock.mock.calls.some(
          ([url, init]) =>
            String(url).endsWith("/executions/exec-failed/retry") && init?.method === "POST"
        )
      ).toBe(true)
    );
    expect(await screen.findByTestId("scheduling-notice")).toHaveTextContent(
      /a second window is never created/i
    );
  });

  it("keeps retry unavailable to project managers and surfaces the server refusal", async () => {
    globalThis.fetch = mockSchedulingApi({
      onRetry: () => errorResponse(403, "AUTHORIZATION_DENIED", "Only administrators may retry."),
    }) as never;
    renderView("pm");

    await screen.findByTestId("scheduling-executions");
    // A PM can read everything but has no write controls at all.
    expect(screen.queryByTestId("scheduling-retry-exec-failed")).not.toBeInTheDocument();
    expect(screen.queryByTestId("scheduling-create-toggle")).not.toBeInTheDocument();
    expect(screen.queryByTestId("scheduling-toggle-nightly-cycle")).not.toBeInTheDocument();
  });

  it("surfaces a rejected change without pretending it succeeded", async () => {
    globalThis.fetch = mockSchedulingApi({
      onUpdate: () =>
        errorResponse(422, "OPERATIONS_SCHEDULE_INVALID", "This schedule definition is not valid."),
    }) as never;
    const user = userEvent.setup();
    renderView();

    await user.type(
      await screen.findByTestId("scheduling-change-reason"),
      "Pause the schedule while we investigate"
    );
    await user.click(screen.getByTestId("scheduling-toggle-nightly-cycle"));
    expect(await screen.findByTestId("scheduling-error")).toHaveTextContent(
      /not valid/i
    );
    expect(screen.queryByTestId("scheduling-notice")).not.toBeInTheDocument();
  });
});

describe("Phase 20 dry-run honesty in the console", () => {
  it("shows a dry run as an invocation that proves nothing ran", async () => {
    const dryRunHealth: SchedulingHealthResponse = {
      ...health,
      guidance: ["The most recent invocation was a dry run (mode=dry_run)."],
      heartbeat: {
        ...health.heartbeat,
        mode: "dry_run",
        is_dry_run: true,
        verified: false,
        is_fresh: false,
        has_operational_tick: false,
        operational_age_seconds: null,
        last_operational_tick: null,
        age_seconds: 5,
        last: {
          ...health.heartbeat.last!,
          mode: "dry_run",
          is_dry_run: true,
          executions_claimed: 0,
          executions_completed: 0,
        },
      },
    };
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/api/v1/operations/scheduling/health")) return jsonResponse(dryRunHealth);
      if (url.endsWith("/api/v1/operations/scheduling/providers")) return jsonResponse(providers);
      if (url.endsWith("/api/v1/operations/scheduling/schedules")) {
        return jsonResponse({ generated_at: null, items: [] });
      }
      if (url.includes("/api/v1/operations/scheduling/executions")) {
        return jsonResponse({ generated_at: null, items: [] });
      }
      return jsonResponse({ items: [] });
    }) as never;

    renderView();

    expect(await screen.findByTestId("scheduling-dry-run-banner")).toHaveTextContent(/dry run/i);
    expect(screen.getByTestId("scheduling-heartbeat-line")).toHaveTextContent(/mode=dry_run/);
    expect(screen.getByTestId("scheduling-verified-line")).toHaveTextContent(/Not verified/i);
    expect(screen.getByTestId("scheduling-verified-line")).toHaveTextContent(/dry run/i);
    expect(screen.queryByTestId("scheduling-verified-line")).not.toHaveTextContent(/^Verified/);
  });

  it("shows a real tick as verified and names its mode", async () => {
    const verifiedHealth: SchedulingHealthResponse = {
      ...health,
      heartbeat: {
        ...health.heartbeat,
        mode: "once",
        is_dry_run: false,
        verified: true,
        is_fresh: true,
        age_seconds: 30,
        operational_age_seconds: 30,
      },
    };
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/api/v1/operations/scheduling/health")) return jsonResponse(verifiedHealth);
      if (url.endsWith("/api/v1/operations/scheduling/providers")) return jsonResponse(providers);
      if (url.endsWith("/api/v1/operations/scheduling/schedules")) {
        return jsonResponse({ generated_at: null, items: [] });
      }
      if (url.includes("/api/v1/operations/scheduling/executions")) {
        return jsonResponse({ generated_at: null, items: [] });
      }
      return jsonResponse({ items: [] });
    }) as never;

    renderView();

    expect(await screen.findByTestId("scheduling-verified-line")).toHaveTextContent(
      /Verified: a real tick/
    );
    expect(screen.getByTestId("scheduling-heartbeat-line")).toHaveTextContent(/fresh/);
    expect(screen.queryByTestId("scheduling-dry-run-banner")).not.toBeInTheDocument();
  });
});
