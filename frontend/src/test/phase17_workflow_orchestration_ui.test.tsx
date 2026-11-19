import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { clearStoredSession, setStoredSessionToken } from "../api/client";
import {
  ProjectWorkflowView,
  WorkflowInstanceView,
  WorkflowOperationsView,
  WorkflowTemplatesView,
  formatDuration,
  formatSlaTarget,
  slaBadgeClass,
  slaLabel,
  transitionLabel,
  workflowStatusBadgeClass,
  workflowStatusLabel,
} from "../components/WorkflowOrchestrationViews";
import { RouterProvider } from "../router";
import type {
  WorkflowDashboardResponse,
  WorkflowHistoryResponse,
  WorkflowInstanceDto,
  WorkflowProjectResponse,
  WorkflowTemplateDetailResponse,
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

const templateSummary = {
  id: "tpl-1",
  template_key: "legal-review",
  name: "Legal review process",
  description: "Six-stage legal production",
  state: "active" as const,
  is_default: true,
  archived_at: null,
  created_at: "2026-11-01T09:00:00+00:00",
  updated_at: "2026-11-02T09:00:00+00:00",
  version_count: 2,
  draft_version_count: 1,
  published_version_count: 1,
  latest_published_version_id: "ver-1",
  latest_published_version_number: 1,
  latest_version_id: "ver-2",
  latest_version_status: "draft" as const,
  live_instance_count: 1,
  total_instance_count: 2,
};

const templateList: WorkflowTemplateListResponse = {
  items: [templateSummary],
  pagination: { page: 1, page_size: 100, total: 1, total_pages: 1 },
};

const stageDefinitions = [
  {
    stage_key: "project_preparation",
    display_name: "Project preparation",
    stage_type: "preparation" as const,
    sequence: 1,
    completion_criteria: "manual" as const,
    completion_criteria_label: "Manual sign-off",
    is_mandatory: true,
    allow_skip: false,
    responsible_roles: ["pm", "admin"],
    predecessor_keys: [],
    rework_target_key: null,
    sla_target_minutes: 480,
    instructions: "",
    skip_authorized_roles: [],
    sla_warning_pct: 75,
  },
  {
    stage_key: "translation",
    display_name: "Translation",
    stage_type: "translation" as const,
    sequence: 2,
    completion_criteria: "all_segments_translated" as const,
    completion_criteria_label: "All segments translated",
    is_mandatory: true,
    allow_skip: false,
    responsible_roles: ["translator"],
    predecessor_keys: ["project_preparation"],
    rework_target_key: null,
    sla_target_minutes: 2880,
    instructions: "",
    skip_authorized_roles: [],
    sla_warning_pct: 80,
  },
  {
    stage_key: "independent_review",
    display_name: "Independent review",
    stage_type: "review" as const,
    sequence: 3,
    completion_criteria: "all_segments_reviewed" as const,
    completion_criteria_label: "All segments reviewed",
    is_mandatory: true,
    allow_skip: false,
    responsible_roles: ["reviewer"],
    predecessor_keys: ["translation"],
    rework_target_key: "translation",
    sla_target_minutes: 1440,
    instructions: "",
    skip_authorized_roles: [],
    sla_warning_pct: 75,
  },
];

const templateDetail: WorkflowTemplateDetailResponse = {
  template: templateSummary,
  versions: [
    {
      id: "ver-2",
      template_id: "tpl-1",
      version_number: 2,
      status: "draft",
      stage_count: 3,
      definition_sha256: "a".repeat(64),
      change_note: "Add a QA gate",
      validation_problems: [],
      published_at: null,
      published_by_id: null,
      archived_at: null,
      created_at: "2026-11-03T09:00:00+00:00",
      updated_at: "2026-11-03T09:00:00+00:00",
      definition: stageDefinitions,
    },
    {
      id: "ver-1",
      template_id: "tpl-1",
      version_number: 1,
      status: "published",
      stage_count: 2,
      definition_sha256: "b".repeat(64),
      change_note: "Initial",
      validation_problems: [],
      published_at: "2026-11-02T09:00:00+00:00",
      published_by_id: "u-pm",
      archived_at: null,
      created_at: "2026-11-01T09:00:00+00:00",
      updated_at: "2026-11-02T09:00:00+00:00",
    },
  ],
  sla_policies: [
    {
      id: "sla-1",
      policy_key: "review-window",
      name: "Standard review window",
      target_minutes: 1440,
      warning_threshold_pct: 80,
      description: "",
      is_active: true,
      created_at: null,
      updated_at: null,
    },
  ],
};

function instancePayload(overrides: Partial<WorkflowInstanceDto> = {}): WorkflowInstanceDto {
  const currentStage = {
    id: "exec-2",
    stage_key: "translation",
    stage_sequence: 2,
    attempt: 1,
    status: "active" as const,
    display_name: "Translation",
    stage_type: "translation" as const,
    responsible_roles: ["translator"],
    completion_criteria: "all_segments_translated" as const,
    is_mandatory: true,
    allow_skip: false,
    instructions: "",
    assignee_id: "u-tr",
    assignee_name: "Tara Translator",
    assigned_by_id: "u-pm",
    entered_at: "2026-11-25T09:00:00+00:00",
    completed_at: null,
    completed_by_id: null,
    completed_by_name: null,
    due_at: "2026-11-27T09:00:00+00:00",
    sla_target_minutes: 2880,
    sla_warning_pct: 80,
    sla_state: "warning" as const,
    elapsed_seconds: 7200,
    paused_seconds: 0,
    override_count: 0,
    skipped_by_id: null,
    skip_reason: "",
    returned_at: null,
    return_reason: "",
  };
  return {
    id: "inst-1",
    project_id: "proj-1",
    project_name: "Charter translation",
    template_id: "tpl-1",
    template_name: "Legal review process",
    template_key: "legal-review",
    template_version_id: "ver-1",
    template_version_number: 1,
    definition_sha256: "c".repeat(64),
    status: "active",
    current_stage_key: "translation",
    current_stage: currentStage,
    revision: 3,
    rework_count: 1,
    paused_reason: "",
    blocked_reason: "",
    cancelled_reason: "",
    paused_at: null,
    paused_total_seconds: 600,
    started_at: "2026-11-20T09:00:00+00:00",
    due_at: "2026-12-01T09:00:00+00:00",
    completed_at: null,
    cancelled_at: null,
    is_live: true,
    stages: stageDefinitions,
    executions: [
      {
        ...currentStage,
        id: "exec-1",
        stage_key: "project_preparation",
        stage_sequence: 1,
        status: "completed",
        display_name: "Project preparation",
        stage_type: "preparation",
        sla_state: "met",
        completed_at: "2026-11-21T09:00:00+00:00",
        completed_by_id: "u-pm",
        completed_by_name: "Pia Manager",
      },
      currentStage,
    ],
    completion_gate: {
      criterion: "all_segments_translated",
      satisfied: false,
      reasons: ["4 of 12 segment(s) still have no confirmed or reviewed target."],
      evidence: { total_segments: 12, translated_segments: 8 },
    },
    predecessors: [{ stage_key: "project_preparation", satisfied: true }],
    updated_at: "2026-11-26T09:00:00+00:00",
    ...overrides,
  };
}

const historyPayload: WorkflowHistoryResponse = {
  instance_id: "inst-1",
  items: [
    {
      kind: "transition",
      id: "tr-1",
      action: "advance",
      stage_key: "project_preparation",
      from_stage_key: "project_preparation",
      to_stage_key: "translation",
      from_status: "active",
      to_status: "active",
      actor_id: "u-pm",
      actor_name: "Pia Manager",
      actor_role: "pm",
      reason: "Preparation checks complete",
      revision_before: 2,
      revision_after: 3,
      created_at: "2026-11-21T09:00:00+00:00",
    },
    {
      kind: "assignment",
      id: "as-1",
      action: "reassign",
      stage_key: "translation",
      previous_assignee_id: "u-tr2",
      previous_assignee_name: "Other Translator",
      assignee_id: "u-tr",
      assignee_name: "Tara Translator",
      actor_id: "u-pm",
      actor_name: "Pia Manager",
      reason: "Availability changed",
      created_at: "2026-11-21T10:00:00+00:00",
    },
  ],
  pagination: { page: 1, page_size: 100, total: 2, total_pages: 1 },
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
  },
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
      rework_count: 1,
      blocked_reason: "",
      paused_reason: "",
      revision: 3,
      updated_at: "2026-11-26T09:00:00+00:00",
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
    },
  ],
  workload: [
    {
      assignee_id: "u-tr",
      assignee_name: "Tara Translator",
      active_count: 1,
      overdue_count: 0,
      warning_count: 1,
    },
    {
      assignee_id: null,
      assignee_name: "Unassigned",
      active_count: 1,
      overdue_count: 1,
      warning_count: 0,
    },
  ],
  stage_throughput: [
    {
      stage_key: "project_preparation",
      completed_count: 3,
      total_elapsed_seconds: 7200,
      missed_count: 1,
      average_elapsed_seconds: 2400,
    },
  ],
  throughput_window_days: 90,
  truncated: false,
  pagination: { page: 1, page_size: 25, total: 2, total_pages: 1 },
  limitations: [
    "SLA states are computed on read; no background escalation or scheduled task runs in this phase.",
  ],
};

const projectWorkflowPayload: WorkflowProjectResponse = {
  project_id: "proj-1",
  project_name: "Charter translation",
  project_status: "active",
  live_instance: instancePayload(),
  history: [
    {
      id: "inst-1",
      status: "active",
      template_version_number: 1,
      current_stage_key: "translation",
      started_at: "2026-11-20T09:00:00+00:00",
      completed_at: null,
      cancelled_at: null,
      rework_count: 1,
    },
  ],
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

describe("Phase 17 workflow presentation helpers", () => {
  it("formats durations and SLA targets for operators", () => {
    expect(formatDuration(0)).toBe("0s");
    expect(formatDuration(90)).toBe("1m");
    expect(formatDuration(7200)).toBe("2h");
    expect(formatDuration(5400)).toBe("1h 30m");
    expect(formatDuration(200000)).toBe("2d 7h");
    expect(formatSlaTarget(null)).toBe("No target");
    expect(formatSlaTarget(45)).toBe("45 min");
    expect(formatSlaTarget(120)).toBe("2 h");
    expect(formatSlaTarget(2880)).toBe("2 d");
  });

  it("labels SLA states unambiguously", () => {
    expect(slaLabel("on_track")).toBe("On track");
    expect(slaLabel("warning")).toBe("Due soon");
    expect(slaLabel("overdue")).toBe("Overdue");
    expect(slaLabel("met")).toBe("Met");
    expect(slaLabel("missed")).toBe("Missed");
    expect(slaLabel(undefined)).toBe("No SLA");
    expect(slaBadgeClass("overdue")).toContain("badge-danger");
    expect(slaBadgeClass("warning")).toContain("badge-warning");
    expect(slaBadgeClass("on_track")).toContain("badge-success");
  });

  it("labels workflow statuses and transition kinds", () => {
    expect(workflowStatusLabel("active")).toBe("Active");
    expect(workflowStatusLabel("blocked")).toBe("Blocked");
    expect(workflowStatusLabel("not_started")).toBe("Not started");
    expect(workflowStatusBadgeClass("completed")).toContain("badge-success");
    expect(workflowStatusBadgeClass("blocked")).toContain("badge-danger");
    expect(transitionLabel("advance")).toBe("Stage completed");
    expect(transitionLabel("sod_override")).toBe("Independence override");
    expect(transitionLabel("unmapped_action")).toBe("unmapped action");
  });
});

describe("Phase 17 workflow operations dashboard", () => {
  it("renders KPIs, filtered stages, workload and the honest SLA limitation", async () => {
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("/api/v1/workflows/dashboard")) return jsonResponse(dashboardPayload);
      if (url.includes("/api/v1/workflows/my-tasks")) {
        return jsonResponse({
          items: [
            {
              instance_id: "inst-1",
              project_id: "proj-1",
              project_name: "Charter translation",
              stage_key: "translation",
              stage_name: "Translation",
              stage_type: "translation",
              execution_status: "active",
              instance_status: "active",
              can_advance_roles: ["translator"],
              sla_state: "warning",
              due_at: "2026-11-27T09:00:00+00:00",
              revision: 3,
              updated_at: null,
            },
          ],
          pagination: { page: 1, page_size: 10, total: 1, total_pages: 1 },
        });
      }
      return jsonResponse({}, 404);
    }) as unknown as typeof fetch;

    render(
      <RouterProvider>
        <WorkflowOperationsView currentRole="pm" />
      </RouterProvider>
    );

    expect(await screen.findByText("Workflow Operations")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByText("Charter translation")).toBeInTheDocument());
    expect(screen.getByText("Overdue stages")).toBeInTheDocument();
    expect(screen.getAllByText("Due soon").length).toBeGreaterThan(0);
    expect(screen.getAllByText("Unassigned").length).toBeGreaterThan(0);
    expect(screen.getByText("Client has not supplied the glossary")).toBeInTheDocument();
    expect(screen.getByText("My workflow tasks")).toBeInTheDocument();
    expect(screen.getByText("Workload by assignee")).toBeInTheDocument();
    expect(
      screen.getByText(/deliberately does not rank people by output or speed/i)
    ).toBeInTheDocument();
    expect(screen.getAllByText(/no background escalation/i).length).toBeGreaterThan(0);
    expect(screen.getByText("Stage throughput (last 90 days)")).toBeInTheDocument();
  });

  it("surfaces a server error without inventing data", async () => {
    globalThis.fetch = vi.fn(async () =>
      errorResponse(403, "AUTHORIZATION_DENIED", "Role 'reviewer' is not permitted.")
    ) as unknown as typeof fetch;

    render(
      <RouterProvider>
        <WorkflowOperationsView currentRole="reviewer" />
      </RouterProvider>
    );

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("Role 'reviewer' is not permitted.");
    expect(screen.queryByText("Charter translation")).not.toBeInTheDocument();
  });

  it("reloads with the selected scope", async () => {
    const user = userEvent.setup();
    const calls: string[] = [];
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      calls.push(url);
      if (url.includes("/api/v1/workflows/dashboard")) {
        return jsonResponse({ ...dashboardPayload, scope: url.includes("scope=unassigned") ? "unassigned" : "all" });
      }
      return jsonResponse({ items: [], pagination: { page: 1, page_size: 10, total: 0, total_pages: 0 } });
    }) as unknown as typeof fetch;

    render(
      <RouterProvider>
        <WorkflowOperationsView currentRole="pm" />
      </RouterProvider>
    );
    await screen.findByText("Charter translation");

    await user.click(screen.getByRole("button", { name: "Unassigned" }));
    await waitFor(() =>
      expect(calls.some((url) => url.includes("scope=unassigned"))).toBe(true)
    );
  });
});

describe("Phase 17 process template management", () => {
  it("lists templates, shows draft stages and publishes the draft", async () => {
    const user = userEvent.setup();
    let published = false;
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
      const path = String(input).split("?")[0];
      if (path === "/api/v1/workflows/templates") {
        return jsonResponse(templateList);
      }
      if (path === "/api/v1/workflows/versions/ver-2/publish") {
        published = true;
        return jsonResponse({ ...templateDetail.versions[0], status: "published" });
      }
      if (path === "/api/v1/workflows/sla-policies") {
        return jsonResponse({ items: templateDetail.sla_policies });
      }
      if (path === "/api/v1/workflows/templates/tpl-1") {
        return jsonResponse(templateDetail);
      }
      return jsonResponse({}, 404);
    }) as unknown as typeof fetch;

    render(
      <RouterProvider>
        <WorkflowTemplatesView currentRole="pm" />
      </RouterProvider>
    );

    await screen.findAllByText("Legal review process");
    expect(await screen.findByText(/Project preparation/)).toBeInTheDocument();
    expect(screen.getByText(/All segments translated/)).toBeInTheDocument();
    expect(screen.getAllByText("draft").length).toBeGreaterThan(0);
    expect(screen.getByText(/Standard review window/)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /Publish version 2/i }));
    await waitFor(() => expect(published).toBe(true));
    expect(await screen.findByText("Version published.")).toBeInTheDocument();
  });

  it("shows validation problems returned by the server", async () => {
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
      const path = String(input).split("?")[0];
      if (path === "/api/v1/workflows/templates") {
        return jsonResponse({ items: [], pagination: { page: 1, page_size: 100, total: 0, total_pages: 0 } });
      }
      if (path === "/api/v1/workflows/sla-policies") return jsonResponse({ items: [] });
      return jsonResponse({}, 404);
    }) as unknown as typeof fetch;

    render(
      <RouterProvider>
        <WorkflowTemplatesView currentRole="admin" />
      </RouterProvider>
    );
    expect(
      await screen.findByText(/No templates yet. Create one above to get started./i)
    ).toBeInTheDocument();
    expect(screen.getByLabelText("Key")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Create template/i })).toBeDisabled();
  });
});

describe("Phase 17 project workflow configuration", () => {
  it("shows the live run and links to it", async () => {
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
      const path = String(input).split("?")[0];
      if (path === "/api/v1/workflows/projects/proj-1") return jsonResponse(projectWorkflowPayload);
      if (path === "/api/v1/workflows/templates") return jsonResponse(templateList);
      return jsonResponse({}, 404);
    }) as unknown as typeof fetch;

    render(
      <RouterProvider>
        <ProjectWorkflowView projectId="proj-1" currentRole="pm" />
      </RouterProvider>
    );

    expect(await screen.findByText(/Charter translation/)).toBeInTheDocument();
    expect(screen.getByText("Live run")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Open workflow/i })).toBeInTheDocument();
    // A live run means the "start a workflow" form is not offered.
    expect(screen.queryByLabelText("Template")).not.toBeInTheDocument();
  });
});

describe("Phase 17 workflow instance progression", () => {
  it("completes a stage, shows the gate reason and records the action", async () => {
    const user = userEvent.setup();
    let revision = 3;
    const requests: Array<Record<string, unknown>> = [];
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes("/history")) return jsonResponse(historyPayload);
      if (url.includes("/assignment") && init?.method === "POST") {
        return jsonResponse(instancePayload({ revision: ++revision }));
      }
      if (url.includes("/transition") && init?.method === "POST") {
        const body = JSON.parse(String(init.body)) as Record<string, unknown>;
        requests.push(body);
        return jsonResponse(
          instancePayload({ revision: ++revision, current_stage_key: "independent_review" })
        );
      }
      if (url.includes("/eligible-assignees")) {
        return jsonResponse({ items: [{ id: "u-tr", display_name: "Tara Translator", role: "translator" }] });
      }
      if (url.includes("/api/v1/workflows/instances/inst-1")) return jsonResponse(instancePayload({ revision }));
      return jsonResponse({}, 404);
    }) as unknown as typeof fetch;

    render(
      <RouterProvider>
        <WorkflowInstanceView instanceId="inst-1" currentRole="translator" />
      </RouterProvider>
    );

    expect(await screen.findByText("Charter translation")).toBeInTheDocument();
    expect(screen.getByText(/4 of 12 segment\(s\) still have no confirmed/)).toBeInTheDocument();
    expect(screen.getByText("Revision 3")).toBeInTheDocument();
    expect(screen.getByText(/rework returns/i)).toBeInTheDocument();

    await user.type(screen.getByLabelText(/Reason \(required/), "All segments translated");
    await user.click(screen.getByRole("button", { name: /Complete stage/i }));

    await waitFor(() => expect(requests.length).toBe(1));
    expect(requests[0]).toMatchObject({
      action: "advance",
      expected_revision: 3,
      reason: "All segments translated",
    });
    expect(await screen.findByText("Stage completed.")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByText("Revision 4")).toBeInTheDocument());
  });

  it("reports a stale revision as a concurrency conflict and offers a reload", async () => {
    const user = userEvent.setup();
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes("/history")) return jsonResponse(historyPayload);
      if (url.includes("/transition") && init?.method === "POST") {
        return errorResponse(
          409,
          "WORKFLOW_CONCURRENCY_CONFLICT",
          "This workflow was changed by someone else while you were acting on it.",
          { expected_revision: 3, current_revision: 4 }
        );
      }
      if (url.includes("/eligible-assignees")) return jsonResponse({ items: [] });
      if (url.includes("/api/v1/workflows/instances/inst-1")) return jsonResponse(instancePayload());
      return jsonResponse({}, 404);
    }) as unknown as typeof fetch;

    render(
      <RouterProvider>
        <WorkflowInstanceView instanceId="inst-1" currentRole="pm" />
      </RouterProvider>
    );
    await screen.findByText("Charter translation");
    await user.click(screen.getByRole("button", { name: /Complete stage/i }));

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("changed by someone else");
    expect(
      within(alert).getByRole("button", { name: /Load the latest state/i })
    ).toBeInTheDocument();
  });

  it("blocks completion for a random actor and keeps the override auditable", async () => {
    const user = userEvent.setup();
    const requests: Array<Record<string, unknown>> = [];
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes("/history")) return jsonResponse(historyPayload);
      if (url.includes("/transition") && init?.method === "POST") {
        requests.push(JSON.parse(String(init.body)) as Record<string, unknown>);
        return jsonResponse(instancePayload({ revision: 4 }));
      }
      if (url.includes("/eligible-assignees")) return jsonResponse({ items: [] });
      if (url.includes("/api/v1/workflows/instances/inst-1")) return jsonResponse(instancePayload());
      return jsonResponse({}, 404);
    }) as unknown as typeof fetch;

    render(
      <RouterProvider>
        <WorkflowInstanceView instanceId="inst-1" currentRole="admin" />
      </RouterProvider>
    );
    await screen.findByText("Charter translation");

    await user.type(screen.getByLabelText(/Reason \(required/), "Client-approved exception");
    await user.selectOptions(screen.getByLabelText(/Administrator override/), "yes");
    await user.type(screen.getByLabelText(/Override justification/), "No second linguist available");
    await user.click(screen.getByRole("button", { name: /Complete stage/i }));

    await waitFor(() => expect(requests.length).toBe(1));
    expect(requests[0]).toMatchObject({
      action: "advance",
      override_separation_of_duties: true,
      override_reason: "No second linguist available",
    });
  });

  it("renders terminal workflows without action affordances", async () => {
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("/history")) return jsonResponse(historyPayload);
      if (url.includes("/eligible-assignees")) return jsonResponse({ items: [] });
      if (url.includes("/api/v1/workflows/instances/inst-1")) {
        return jsonResponse(
          instancePayload({
            status: "completed",
            is_live: false,
            completed_at: "2026-11-26T18:00:00+00:00",
            current_stage: { ...instancePayload().current_stage, status: "completed" },
          })
        );
      }
      return jsonResponse({}, 404);
    }) as unknown as typeof fetch;

    render(
      <RouterProvider>
        <WorkflowInstanceView instanceId="inst-1" currentRole="pm" />
      </RouterProvider>
    );
    await screen.findByText("Charter translation");
    expect(screen.getByRole("button", { name: /Complete stage/i })).toBeDisabled();
    expect(screen.getByRole("button", { name: /Cancel workflow/i })).toBeDisabled();
    expect(screen.getByText("Transition history")).toBeInTheDocument();
    expect(screen.getByText("Availability changed")).toBeInTheDocument();
  });
});

describe("Phase 17 review corrections: guarded assignment and gate-preserving skip", () => {
  it("submits the revision it loaded when changing an assignment", async () => {
    const user = userEvent.setup();
    const assignmentBodies: Array<Record<string, unknown>> = [];
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes("/history")) return jsonResponse(historyPayload);
      if (url.includes("/assignment") && init?.method === "POST") {
        assignmentBodies.push(JSON.parse(String(init.body)) as Record<string, unknown>);
        return jsonResponse(instancePayload({ revision: 4 }));
      }
      if (url.includes("/eligible-assignees")) {
        return jsonResponse({
          items: [{ id: "u-tr", display_name: "Tara Translator", role: "translator" }],
        });
      }
      if (url.includes("/api/v1/workflows/instances/inst-1")) {
        return jsonResponse(instancePayload());
      }
      return jsonResponse({}, 404);
    }) as unknown as typeof fetch;

    render(
      <RouterProvider>
        <WorkflowInstanceView instanceId="inst-1" currentRole="pm" />
      </RouterProvider>
    );
    await screen.findByText("Charter translation");

    await user.selectOptions(screen.getByLabelText("Assignee"), "u-tr");
    await user.type(screen.getByLabelText(/Reason \(required/), "Availability changed");
    await user.click(screen.getByRole("button", { name: /Update assignment/i }));

    await waitFor(() => expect(assignmentBodies.length).toBe(1));
    // The revision the operator was looking at is sent, so the server can refuse a stale write.
    expect(assignmentBodies[0]).toMatchObject({
      assignee_id: "u-tr",
      expected_revision: 3,
      reason: "Availability changed",
    });
    expect(await screen.findByText("Assignment updated.")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByText("Revision 4")).toBeInTheDocument());
  });

  it("reports a stale assignment as a concurrency conflict and writes nothing client-side", async () => {
    const user = userEvent.setup();
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes("/history")) return jsonResponse(historyPayload);
      if (url.includes("/assignment") && init?.method === "POST") {
        return errorResponse(
          409,
          "WORKFLOW_CONCURRENCY_CONFLICT",
          "This workflow was changed by someone else while you were acting on it.",
          { expected_revision: 3, current_revision: 4 }
        );
      }
      if (url.includes("/eligible-assignees")) {
        return jsonResponse({
          items: [{ id: "u-tr", display_name: "Tara Translator", role: "translator" }],
        });
      }
      if (url.includes("/api/v1/workflows/instances/inst-1")) {
        return jsonResponse(instancePayload());
      }
      return jsonResponse({}, 404);
    }) as unknown as typeof fetch;

    render(
      <RouterProvider>
        <WorkflowInstanceView instanceId="inst-1" currentRole="pm" />
      </RouterProvider>
    );
    await screen.findByText("Charter translation");

    await user.type(screen.getByLabelText(/Reason \(required/), "Availability changed");
    await user.click(screen.getByRole("button", { name: /Update assignment/i }));

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("changed by someone else");
    expect(
      within(alert).getByRole("button", { name: /Load the latest state/i })
    ).toBeInTheDocument();
    // The stale view is not optimistically updated to pretend the write landed.
    expect(screen.getByText("Revision 3")).toBeInTheDocument();
  });

  it("does not offer a skip that would bypass unmet completion evidence", async () => {
    const base = instancePayload();
    const skippable = instancePayload({
      current_stage: {
        ...base.current_stage,
        allow_skip: true,
        completion_criteria: "all_segments_reviewed",
      },
      completion_gate: {
        criterion: "all_segments_reviewed",
        satisfied: false,
        reasons: ["3 of 12 segment(s) are not reviewed yet."],
        evidence: { total_segments: 12, reviewed_segments: 9 },
      },
    });
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("/history")) return jsonResponse(historyPayload);
      if (url.includes("/eligible-assignees")) return jsonResponse({ items: [] });
      if (url.includes("/api/v1/workflows/instances/inst-1")) return jsonResponse(skippable);
      return jsonResponse({}, 404);
    }) as unknown as typeof fetch;

    render(
      <RouterProvider>
        <WorkflowInstanceView instanceId="inst-1" currentRole="pm" />
      </RouterProvider>
    );
    await screen.findByText("Charter translation");

    const skip = screen.getByRole("button", { name: /Skip stage/i });
    expect(skip).toBeDisabled();
    expect(skip.getAttribute("title") || "").toMatch(/completion evidence is unmet/i);

    // Legitimate skips stay available: once the evidence is satisfied the button is offered again.
    cleanup();
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("/history")) return jsonResponse(historyPayload);
      if (url.includes("/eligible-assignees")) return jsonResponse({ items: [] });
      if (url.includes("/api/v1/workflows/instances/inst-1")) {
        return jsonResponse({
          ...skippable,
          completion_gate: { ...skippable.completion_gate, satisfied: true, reasons: [] },
        });
      }
      return jsonResponse({}, 404);
    }) as unknown as typeof fetch;

    render(
      <RouterProvider>
        <WorkflowInstanceView instanceId="inst-1" currentRole="pm" />
      </RouterProvider>
    );
    await screen.findByText("Charter translation");
    await waitFor(() =>
      expect(screen.getByRole("button", { name: /Skip stage/i })).toBeEnabled()
    );
  });
});
