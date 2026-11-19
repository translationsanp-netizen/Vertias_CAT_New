import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { clearStoredSession, setStoredSessionToken } from "../api/client";
import {
  BusinessCalendarsView,
  SlaEscalationsView,
  formatBusinessMinutes,
  formatWithTimezone,
  escalationTriggerLabel,
  recipientStrategyLabel,
  schedulerStatusLabel,
  severityBadgeClass,
  severityLabel,
  slaModeDescription,
  slaModeLabel,
} from "../components/SlaGovernanceViews";
import { PauseCreditMeta, WorkflowOperationsView } from "../components/WorkflowOrchestrationViews";
import { RouterProvider } from "../router";
import type {
  BusinessCalendarListResponse,
  EscalationPolicyListResponse,
  SlaEscalationListResponse,
  SlaWorkerHealthDto,
  WorkflowDashboardResponse,
  WorkflowTemplateListResponse,
} from "../types/cat";

const originalFetch = globalThis.fetch;

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function errorResponse(
  status: number,
  errorCode: string,
  message: string,
  diagnostics: Record<string, unknown> = {}
): Response {
  return jsonResponse(
    { error_code: errorCode, message, diagnostics, retryable: status === 409 },
    status
  );
}

const emptyPagination = { page: 1, page_size: 50, total: 0, total_pages: 0 };

const slaSummary = {
  escalations_by_severity: { high: 1, medium: 2 },
  escalations_open: 3,
  escalations_unacknowledged: 2,
  severity_ceiling: "high" as const,
  scheduler: {
    provided_by_platform: false as const,
    invocation: "python -m app.workers.sla_scheduler --once",
    last_run_at: null,
    last_run_status: "none",
    last_successful_run_at: null,
    has_ever_run: false,
    stalled: true,
  },
  limitations: [
    "Scheduled evaluation requires an external invoker; this platform runs no scheduler.",
  ],
};

const dashboardPayload: WorkflowDashboardResponse = {
  generated_at: "2026-11-27T12:00:00+00:00",
  scope: "all",
  kpis: {
    live_instance_count: 2,
    active_count: 1,
    paused_count: 0,
    blocked_count: 1,
    overdue_count: 1,
    warning_count: 1,
    unassigned_count: 1,
    rework_total: 2,
    completed_stage_count: 4,
    business_hours_sla_count: 1,
    wall_clock_sla_count: 1,
    escalations_open: 3,
    escalations_unacknowledged: 2,
  },
  sla: slaSummary,
  by_status: { active: 1, blocked: 1 },
  by_stage: { translation: 1, preparation: 1 },
  by_stage_type: { translation: 1, preparation: 1 },
  items: [
    {
      instance_id: "inst-1",
      project_id: "proj-1",
      project_name: "Charter translation",
      template_name: "Legal review process",
      template_version_number: 1,
      status: "active",
      stage_key: "translation",
      stage_name: "Translation",
      stage_type: "translation",
      stage_status: "active",
      assignee_id: "u-tr",
      assignee_name: "Tara Translator",
      is_unassigned: false,
      sla_state: "warning",
      due_at: "2026-11-27T09:00:00+00:00",
      entered_at: "2026-11-25T09:00:00+00:00",
      elapsed_seconds: 7200,
      rework_count: 0,
      blocked_reason: "",
      paused_reason: "",
      revision: 3,
      updated_at: "2026-11-26T09:00:00+00:00",
      sla_mode: "business_hours",
      sla_timezone: "Asia/Kabul",
      sla_calendar_id: "cal-1",
      sla_warning_at: "2026-11-27T07:00:00+00:00",
      sla_elapsed_business_minutes: 240,
      sla_remaining_business_minutes: 120,
    },
    {
      instance_id: "inst-2",
      project_id: "proj-2",
      project_name: "Annex review",
      template_name: "Legal review process",
      template_version_number: 1,
      status: "blocked",
      stage_key: "preparation",
      stage_name: "Project preparation",
      stage_type: "preparation",
      stage_status: "active",
      assignee_id: null,
      assignee_name: null,
      is_unassigned: true,
      sla_state: "overdue",
      due_at: "2026-11-20T09:00:00+00:00",
      entered_at: "2026-11-18T09:00:00+00:00",
      elapsed_seconds: 300000,
      rework_count: 1,
      blocked_reason: "Client has not supplied the glossary",
      paused_reason: "",
      revision: 8,
      updated_at: "2026-11-26T10:00:00+00:00",
      sla_mode: "wall_clock",
      sla_timezone: null,
      sla_calendar_id: null,
      sla_warning_at: null,
      sla_elapsed_business_minutes: null,
      sla_remaining_business_minutes: null,
    },
  ],
  workload: [],
  stage_throughput: [],
  throughput_window_days: 90,
  truncated: false,
  pagination: { page: 1, page_size: 25, total: 2, total_pages: 1 },
  limitations: ["SLA states are computed on read."],
};

const calendarList: BusinessCalendarListResponse = {
  items: [
    {
      id: "cal-1",
      calendar_key: "kabul-office",
      name: "Kabul office hours",
      description: "Sunday to Thursday office hours",
      state: "active",
      is_org_default: true,
      revision: 2,
      current_published_version_id: "calv-2",
      timezone: "Asia/Kabul",
      published_version_number: 2,
      draft_version_id: "calv-3",
      has_unpublished_changes: true,
      summary: {
        timezone: "Asia/Kabul",
        weekly_working_minutes: 2400,
        working_weekdays: ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday"],
        holiday_count: 2,
        working_exception_count: 1,
      },
      created_at: "2026-11-01T09:00:00+00:00",
      updated_at: "2026-11-02T09:00:00+00:00",
    },
  ],
  pagination: { page: 1, page_size: 50, total: 1, total_pages: 1 },
};

const calendarDetail = {
  ...calendarList.items[0],
  versions: [
    {
      id: "calv-2",
      calendar_id: "cal-1",
      version_number: 2,
      status: "published" as const,
      timezone: "Asia/Kabul",
      definition_sha256: "abcdef0123456789abcdef0123456789",
      change_note: "Added Eid holidays",
      validation_problems: [],
      summary: calendarList.items[0].summary,
      published_at: "2026-11-02T09:00:00+00:00",
      created_at: "2026-11-02T08:00:00+00:00",
    },
  ],
  assignments: [
    {
      template_id: "tpl-1",
      template_name: "Legal review process",
      calendar_version_id: "calv-2",
      calendar_version_number: 2,
      reason: "Kabul delivery team",
      created_at: "2026-11-02T10:00:00+00:00",
    },
  ],
};

const templateList: WorkflowTemplateListResponse = {
  items: [
    {
      id: "tpl-1",
      template_key: "legal-review",
      name: "Legal review process",
      description: "",
      state: "active" as const,
      is_default: true,
      archived_at: null,
      created_at: "2026-11-01T09:00:00+00:00",
      updated_at: "2026-11-02T09:00:00+00:00",
      version_count: 1,
      draft_version_count: 0,
      published_version_count: 1,
      latest_published_version_id: "ver-1",
      latest_published_version_number: 1,
      latest_version_id: "ver-1",
      latest_version_status: "published" as const,
      live_instance_count: 1,
      total_instance_count: 1,
    },
  ],
  pagination: { page: 1, page_size: 100, total: 1, total_pages: 1 },
};

const workerHealth: SlaWorkerHealthDto = {
  scheduler_provided_by_platform: false,
  invocation: "python -m app.workers.sla_scheduler --once",
  last_run: null,
  last_successful_run: null,
  has_ever_run: false,
  failed_leases: 0,
  due_leases: 4,
  open_escalations: 3,
  limitations: [
    "No scheduler is bundled: warning and overdue escalations occur only when the run-once command is invoked.",
  ],
};

const escalationList: SlaEscalationListResponse = {
  items: [
    {
      id: "esc-1",
      instance_id: "inst-1",
      project_id: "proj-1",
      project_name: "Charter translation",
      stage_execution_id: "exec-1",
      stage_key: "translation",
      trigger: "overdue",
      level: 2,
      severity: "high",
      state: "open",
      recipient_strategy: "project_manager",
      recipients: [{ user_id: "u-pm", display_name: "Pia Manager" }],
      policy_id: "pol-1",
      policy_version_id: "polv-1",
      calendar_version_id: "calv-2",
      snapshot: { sla_mode: "business_hours" },
      detected_at: "2026-11-27T10:00:00+00:00",
      threshold_at: "2026-11-27T09:00:00+00:00",
      detection_lag_seconds: 3600,
      acknowledged_at: null,
      acknowledged_by_name: "",
      acknowledgement_note: "",
      resolved_at: null,
      resolved_by_name: "",
      resolution_note: "",
      created_at: "2026-11-27T10:00:00+00:00",
      evaluation_run_id: "run-1",
      lease_attempt: 1,
    },
    {
      id: "esc-2",
      instance_id: "inst-1",
      project_id: "proj-1",
      project_name: "Charter translation",
      stage_execution_id: "exec-1",
      stage_key: "translation",
      trigger: "warning",
      level: 1,
      severity: "medium",
      state: "acknowledged",
      recipient_strategy: "assignee",
      recipients: [{ user_id: "u-tr", display_name: "Tara Translator" }],
      policy_id: "pol-1",
      policy_version_id: "polv-1",
      calendar_version_id: "calv-2",
      snapshot: { sla_mode: "business_hours" },
      detected_at: "2026-11-26T10:00:00+00:00",
      threshold_at: "2026-11-26T09:00:00+00:00",
      detection_lag_seconds: 60,
      acknowledged_at: "2026-11-26T11:00:00+00:00",
      acknowledged_by_name: "Pia Manager",
      acknowledgement_note: "Chased the translator",
      resolved_at: null,
      resolved_by_name: "",
      resolution_note: "",
      created_at: "2026-11-26T10:00:00+00:00",
      evaluation_run_id: "run-1",
      lease_attempt: 1,
    },
  ],
  pagination: { page: 1, page_size: 50, total: 2, total_pages: 1 },
};

const policyList: EscalationPolicyListResponse = {
  items: [
    {
      id: "pol-1",
      policy_key: "operations-default",
      name: "Operations escalation policy",
      description: "",
      state: "active",
      is_org_default: true,
      revision: 1,
      current_published_version_id: "polv-1",
      published_version_number: 1,
      draft_version_id: null,
      has_unpublished_changes: false,
      rule_count: 3,
      created_at: "2026-11-01T09:00:00+00:00",
      updated_at: "2026-11-01T09:00:00+00:00",
    },
  ],
  pagination: { page: 1, page_size: 50, total: 1, total_pages: 1 },
};

beforeEach(() => {
  clearStoredSession();
  setStoredSessionToken("test-session-token", null);
});

afterEach(() => {
  cleanup();
  globalThis.fetch = originalFetch;
  vi.restoreAllMocks();
});

describe("Phase 18 SLA presentation helpers", () => {
  it("distinguishes business-hours from wall-clock measurement", () => {
    expect(slaModeLabel("business_hours")).toBe("Business hours");
    expect(slaModeLabel("wall_clock")).toBe("Wall clock");
    expect(slaModeLabel(null)).toBe("Wall clock");
    expect(slaModeDescription("business_hours")).toMatch(/calendar version pinned/i);
    expect(slaModeDescription(undefined)).toMatch(/continuous elapsed time/i);
  });

  it("formats business minutes without pretending they are wall-clock minutes", () => {
    expect(formatBusinessMinutes(null)).toBe("—");
    expect(formatBusinessMinutes(45)).toBe("45 business min");
    expect(formatBusinessMinutes(120)).toBe("2h business");
    expect(formatBusinessMinutes(150)).toBe("2h 30m business");
  });

  it("labels severities and escalation triggers", () => {
    expect(severityLabel("critical")).toBe("Critical");
    expect(severityLabel(undefined)).toBe("Info");
    expect(severityBadgeClass("high")).toContain("badge-danger");
    expect(severityBadgeClass("medium")).toContain("badge-warning");
    expect(escalationTriggerLabel("overdue_extension")).toBe("Further overdue");
    expect(recipientStrategyLabel("org_admins")).toBe("Organisation administrators");
  });

  it("never reports the scheduler as healthy when it has not run", () => {
    expect(schedulerStatusLabel(null)).toBe("Scheduler status unavailable");
    expect(schedulerStatusLabel(workerHealth)).toBe("No evaluation run recorded yet");
    expect(
      schedulerStatusLabel({
        ...workerHealth,
        has_ever_run: true,
        last_run: {
          id: "run-1",
          worker_id: "cli",
          mode: "once",
          status: "failed",
          scanned: 4,
          discovered: 4,
          claimed: 2,
          processed: 1,
          skipped: 0,
          escalated: 0,
          retried: 1,
          failed: 1,
          closed: 0,
          error_class: "OperationalError",
          started_at: "2026-11-27T10:00:00+00:00",
          finished_at: "2026-11-27T10:00:05+00:00",
          duration_ms: 5000,
        },
      })
    ).toMatch(/failed \(OperationalError\)/);
  });

  it("renders timestamps in the calendar time zone", () => {
    const rendered = formatWithTimezone("2026-11-27T09:00:00+00:00", "Asia/Kabul");
    expect(rendered).toContain("(Asia/Kabul)");
  });
});

describe("Phase 18 workflow operations SLA widgets", () => {
  it("shows business-hours split, escalation counts and an honest scheduler warning", async () => {
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("/api/v1/workflows/dashboard")) return jsonResponse(dashboardPayload);
      if (url.includes("/api/v1/workflows/my-tasks")) {
        return jsonResponse({ items: [], pagination: emptyPagination });
      }
      return jsonResponse({}, 404);
    }) as unknown as typeof fetch;

    render(
      <RouterProvider>
        <WorkflowOperationsView currentRole="pm" />
      </RouterProvider>
    );

    expect(await screen.findByText("Workflow Operations")).toBeInTheDocument();
    const summary = await screen.findByTestId("sla-operations-summary");
    expect(screen.getByText("Business-hours stages")).toBeInTheDocument();
    expect(screen.getByText("1 measured in wall-clock time")).toBeInTheDocument();
    // The KPI strip and the summary card both report open escalations.
    expect(screen.getAllByText("Open escalations").length).toBe(2);
    expect(within(summary).getByText("3")).toBeInTheDocument();
    expect(within(summary).getByText(/2 not yet acknowledged/)).toBeInTheDocument();
    expect(within(summary).getByText("Never run")).toBeInTheDocument();
    expect(
      within(summary).getByText(/have reached their warning or due threshold/i)
    ).toBeInTheDocument();
    expect(within(summary).getByText("External")).toBeInTheDocument();
    // Per-row SLA mode and business-time remaining are both explicit.
    expect(screen.getByText(/Business hours · 2h business remaining/)).toBeInTheDocument();
    expect(screen.getByText("Wall clock")).toBeInTheDocument();
    expect(screen.getByText(/\(Asia\/Kabul\)/)).toBeInTheDocument();
  });

  it("renders the worker-health disclaimer without claiming automation", async () => {
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("/api/v1/sla/escalations")) return jsonResponse(escalationList);
      if (url.includes("/api/v1/sla/worker/health")) return jsonResponse(workerHealth);
      if (url.includes("/api/v1/sla/escalation-policies")) return jsonResponse(policyList);
      return jsonResponse({}, 404);
    }) as unknown as typeof fetch;

    render(
      <RouterProvider>
        <SlaEscalationsView currentRole="pm" />
      </RouterProvider>
    );

    expect(await screen.findByText("SLA Escalations")).toBeInTheDocument();
    await waitFor(() =>
      expect(screen.getByTestId("sla-scheduler-status")).toHaveTextContent(
        "No evaluation run recorded yet"
      )
    );
    expect(screen.getByTestId("sla-scheduler-disclaimer").textContent).toMatch(
      /does not run a scheduler/i
    );
    expect(screen.getByText(/python -m app.workers.sla_scheduler --once/)).toBeInTheDocument();
    // The escalation table is rendered from the API payload, not inferred from health.
    expect((await screen.findAllByText("Charter translation")).length).toBeGreaterThan(0);
  });

  it("renders escalations, filters by severity and acknowledges one", async () => {
    const user = userEvent.setup();
    const posts: Array<{ url: string; body: string }> = [];
    let acknowledged = false;
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes("/acknowledge") && init?.method === "POST") {
        posts.push({ url, body: String(init.body ?? "") });
        acknowledged = true;
        return jsonResponse({
          ...escalationList.items[0],
          state: "acknowledged",
          acknowledged_by_name: "Pia Manager",
        });
      }
      if (url.includes("/api/v1/sla/escalations")) {
        return jsonResponse({
          ...escalationList,
          items: escalationList.items.filter(
            (item) => !acknowledged || item.id !== "esc-1" || item.state !== "open"
          ),
        });
      }
      if (url.includes("/api/v1/sla/worker/health")) return jsonResponse(workerHealth);
      if (url.includes("/api/v1/sla/escalation-policies")) return jsonResponse(policyList);
      return jsonResponse({}, 404);
    }) as unknown as typeof fetch;

    render(
      <RouterProvider>
        <SlaEscalationsView currentRole="pm" />
      </RouterProvider>
    );

    expect((await screen.findAllByText("Charter translation")).length).toBeGreaterThan(0);
    expect(screen.getAllByText("High").length).toBeGreaterThan(0);
    expect(screen.getAllByText("Overdue").length).toBeGreaterThan(0);
    expect(screen.getByText("Pia Manager")).toBeInTheDocument();
    expect(screen.getByText("Operations escalation policy")).toBeInTheDocument();

    await user.selectOptions(screen.getByLabelText("Severity"), "high");
    await waitFor(() =>
      expect(
        (globalThis.fetch as unknown as { mock: { calls: unknown[][] } }).mock.calls.some((call) =>
          String(call[0]).includes("severity=high")
        )
      ).toBe(true)
    );

    await user.click(screen.getByRole("button", { name: "Acknowledge" }));
    await waitFor(() => expect(posts.length).toBe(1));
    expect(posts[0].url).toContain("/api/v1/sla/escalations/esc-1/acknowledge");
    expect(JSON.parse(posts[0].body)).toMatchObject({
      note: "Acknowledged from the SLA escalation console.",
    });
    expect(await screen.findByText(/Acknowledging never advances the workflow/i)).toBeInTheDocument();
  });

  it("reports a server error instead of inventing escalations", async () => {
    globalThis.fetch = vi.fn(async () =>
      errorResponse(403, "AUTHORIZATION_DENIED", "Role 'reviewer' is not permitted.", {
        problems: ["Escalation history is restricted to PMs and administrators."],
      })
    ) as unknown as typeof fetch;

    render(
      <RouterProvider>
        <SlaEscalationsView currentRole="reviewer" />
      </RouterProvider>
    );

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("Role 'reviewer' is not permitted.");
    expect(alert.textContent).toContain("Escalation history is restricted");
    expect(screen.queryByText("Charter translation")).not.toBeInTheDocument();
  });
});

describe("Phase 18 business calendar console", () => {
  it("lists calendars with their time zone and published summary", async () => {
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("/api/v1/workflows/templates")) return jsonResponse(templateList);
      if (url.includes("/api/v1/sla/calendars/cal-1")) return jsonResponse(calendarDetail);
      if (url.includes("/api/v1/sla/calendars")) return jsonResponse(calendarList);
      return jsonResponse({}, 404);
    }) as unknown as typeof fetch;

    render(
      <RouterProvider>
        <BusinessCalendarsView />
      </RouterProvider>
    );

    expect(await screen.findByText("Business Calendars")).toBeInTheDocument();
    expect(await screen.findByText("Kabul office hours")).toBeInTheDocument();
    expect(screen.getByText(/kabul-office · Asia\/Kabul · organisation default/)).toBeInTheDocument();

    await userEvent.setup().click(screen.getByRole("button", { name: /Open calendar Kabul/ }));
    const detail = await screen.findByTestId("calendar-detail");
    expect(within(detail).getAllByText("Asia/Kabul").length).toBeGreaterThan(0);
    expect(within(detail).getByText("40h business")).toBeInTheDocument();
    expect(within(detail).getByText("2 / 1")).toBeInTheDocument();
    expect(within(detail).getByText("Added Eid holidays")).toBeInTheDocument();
    expect(within(detail).getAllByText(/Legal review process/).length).toBeGreaterThan(0);
    expect(
      within(detail).getByText(/can never move an active deadline/i)
    ).toBeInTheDocument();
  });

  it("creates a calendar with the chosen time zone and working days", async () => {
    const user = userEvent.setup();
    const created: Array<Record<string, unknown>> = [];
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes("/api/v1/workflows/templates")) return jsonResponse(templateList);
      if (url === "/api/v1/sla/calendars" && init?.method === "POST") {
        const body = JSON.parse(String(init.body)) as Record<string, unknown>;
        created.push(body);
        return jsonResponse({ calendar: calendarDetail, version: calendarDetail.versions[0] }, 201);
      }
      if (url.includes("/api/v1/sla/calendars/cal-1")) return jsonResponse(calendarDetail);
      if (url.includes("/api/v1/sla/calendars")) return jsonResponse(calendarList);
      return jsonResponse({}, 404);
    }) as unknown as typeof fetch;

    render(
      <RouterProvider>
        <BusinessCalendarsView />
      </RouterProvider>
    );

    await screen.findByText("Kabul office hours");
    await user.type(screen.getByLabelText("Key"), "kabul-office");
    await user.type(screen.getByLabelText("Name"), "Kabul office hours");
    await user.clear(screen.getByLabelText("IANA time zone"));
    await user.type(screen.getByLabelText("IANA time zone"), "Asia/Kabul");
    // Friday is unticked, Sunday is added: the definition must follow the checkboxes.
    await user.click(screen.getByRole("checkbox", { name: "Friday" }));
    await user.click(screen.getByRole("checkbox", { name: "Sunday" }));
    await user.click(screen.getByRole("button", { name: /Create calendar/i }));

    await waitFor(() => expect(created.length).toBe(1));
    const definition = created[0].definition as {
      timezone: string;
      weekdays: Record<string, { intervals: Array<{ start: string; end: string }> }>;
    };
    expect(created[0]).toMatchObject({
      calendar_key: "kabul-office",
      name: "Kabul office hours",
      publish: true,
    });
    expect(definition.timezone).toBe("Asia/Kabul");
    expect(Object.keys(definition.weekdays).sort()).toEqual(["mon", "sun", "thu", "tue", "wed"]);
    expect(definition.weekdays.sun.intervals).toEqual([{ start: "09:00", end: "17:00" }]);
    expect(
      await screen.findByText(/Calendar 'Kabul office hours' created and published/i)
    ).toBeInTheDocument();
  });
});

describe("Phase 18 review correction — pause credit presentation (P1-A / P1-B)", () => {
  afterEach(() => cleanup());

  it("shows the business-time credit actually applied, not the raw wall-clock pause", () => {
    render(
      <PauseCreditMeta
        explanation={{
          state: "warning",
          mode: "business_hours",
          requested_mode: "business_hours",
          is_business_hours: true,
          degraded: false,
          warning_pct: 75,
          elapsed_seconds: 14400,
          paused_adjustment_seconds: 3600,
          paused_adjustment_mode: "business_seconds",
          evaluated_at: "2026-11-23T15:00:00Z",
          explain: "evaluated on the pinned calendar version",
          pause_credit: {
            is_paused: false,
            mode: "business_seconds",
            completed_wall_clock_seconds: 3600,
            completed_business_seconds: 3600,
            ongoing_wall_clock_seconds: 0,
            ongoing_business_seconds: 0,
            credited_seconds: 3600,
            credited_business_minutes: 60,
            applied_to: "elapsed_and_deadline",
            explain: "one hour of the pause overlapped working hours",
          },
        }}
      />
    );

    expect(screen.getByText(/Pause credit 1h working time/i)).toBeInTheDocument();
    // A weekend/closed-hours pause must never be presented as the whole wall-clock interval.
    expect(screen.queryByText(/wall-clock time/)).not.toBeInTheDocument();
  });

  it("reports an ongoing pause with the credit accrued so far", () => {
    render(
      <PauseCreditMeta
        explanation={{
          state: "on_track",
          mode: "business_hours",
          requested_mode: "business_hours",
          is_business_hours: true,
          degraded: false,
          warning_pct: 75,
          elapsed_seconds: 10800,
          paused_adjustment_seconds: 10800,
          paused_adjustment_mode: "business_seconds",
          evaluated_at: "2026-11-23T15:00:00Z",
          explain: "ongoing pause credited up to the evaluation instant",
          pause_credit: {
            is_paused: true,
            started_at: "2026-11-23T12:00:00Z",
            mode: "business_seconds",
            completed_wall_clock_seconds: 0,
            completed_business_seconds: 0,
            ongoing_wall_clock_seconds: 10800,
            ongoing_business_seconds: 10800,
            credited_seconds: 10800,
            credited_business_minutes: 180,
            applied_to: "elapsed_and_deadline",
            explain: "the pause is still open at the evaluation instant",
          },
        }}
      />
    );

    expect(screen.getByText(/Pause credit 3h working time · paused now \(3h so far\)/i)).toBeInTheDocument();
  });

  it("renders nothing when the stage carries no pause credit", () => {
    const { container } = render(<PauseCreditMeta explanation={null} />);
    expect(container).toBeEmptyDOMElement();
  });
});
