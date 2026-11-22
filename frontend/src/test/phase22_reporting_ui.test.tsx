import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as apiClient from "../api/client";
import { ReportingWorkspaceView } from "../components/ReportingWorkspaceView";
import { RouterProvider } from "../router";
import type {
  ReportPayload,
  ReportSnapshotDto,
  ReportingCatalogueResponse,
} from "../types/cat";

const originalFetch = globalThis.fetch;

/* ── Fixtures ─────────────────────────────────────────────────────────────── */

const catalogue: ReportingCatalogueResponse = {
  role: "pm",
  report_kinds: [
    {
      kind: "executive",
      label: "Executive portfolio",
      sections: [
        { name: "portfolio_health", label: "Portfolio Health" },
        { name: "sla_compliance", label: "Sla Compliance" },
      ],
      drill_down_sections: ["portfolio_health", "sla_compliance"],
    },
    {
      kind: "quality",
      label: "Linguistic quality",
      sections: [
        { name: "quality_trends", label: "Quality Trends" },
        { name: "quality_detail", label: "Quality Detail" },
      ],
      drill_down_sections: ["quality_trends", "quality_detail"],
    },
  ],
  window_presets: ["last_7_days", "last_30_days", "custom"],
  export_formats: ["csv", "pdf"],
  default_timezone: "UTC",
  max_window_days: 731,
  identities_visible: true,
  time_window_contract:
    "Half-open [start, end) UTC interval resolved from the requested preset or dates.",
};

function report(overrides: Partial<ReportPayload> = {}): ReportPayload {
  return {
    report_kind: "executive",
    report_label: "Executive portfolio",
    generated_at: "2026-03-10T09:00:00+00:00",
    generated_by: { user_id: "user-1", role: "pm" },
    scope: "organisation",
    project_id: null,
    window: {
      preset: "last_30_days",
      timezone: "UTC",
      start: "2026-02-09T00:00:00+00:00",
      end: "2026-03-11T00:00:00+00:00",
      start_date: "2026-02-09",
      end_date: "2026-03-10",
      days: 30,
      interval: "half_open",
    },
    sections_included: ["portfolio_health", "sla_compliance"],
    sections_available_for_kind: ["portfolio_health", "sla_compliance"],
    sections: {
      portfolio_health: {
        scope: "organisation",
        projects_visible: 2,
        projects_in_organisation: 3,
        active_projects: 1,
        completed_projects: 1,
        overdue_projects: 1,
        due_dates_inside_window: 2,
        words_total: 1000,
        words_completed: 250,
        completion_pct: 25,
        projects: [
          {
            project_id: "project-1",
            name: "Ministry charter",
            status: "active",
            words_total: 1000,
            words_completed: 250,
            completion_pct: 25,
            due_at: "2026-03-20T00:00:00+00:00",
            overdue: true,
          },
        ],
        projects_truncated: false,
      },
      sla_compliance: {
        stages_with_sla: 4,
        stages_without_sla: 2,
        completed_stages: 4,
        met: 3,
        breached: 1,
        open_overdue: 1,
        open_within_sla: 2,
        compliance_pct: 75,
        state_counts: { met: 3, breached: 1 },
        escalations_raised_in_window: 1,
        definition: "Completed stages with completed_at <= due_at over completed stages with a due date.",
      },
    },
    metric_definitions: {
      completion_pct: "Segments in a completed state as a share of the segments the actor may see.",
    },
    content_sha256: "a".repeat(64),
    ...overrides,
  };
}

function snapshot(overrides: Partial<ReportSnapshotDto> = {}): ReportSnapshotDto {
  return {
    id: "snap-1",
    organisation_id: "org-1",
    project_id: null,
    report_kind: "executive",
    title: "March board pack",
    note: "Prepared for the quarterly review.",
    status: "final",
    sections: ["portfolio_health"],
    window: {
      preset: "custom",
      timezone: "Asia/Kabul",
      start: "2026-02-28T19:30:00+00:00",
      end: "2026-03-31T19:30:00+00:00",
      days: 31,
      interval: "half_open",
    },
    content_sha256: "b".repeat(64),
    generated_at: "2026-03-01T06:15:00+00:00",
    generated_by: { user_id: "user-1", role: "pm" },
    revoked_at: null,
    revoked_reason: "",
    ...overrides,
  };
}

function stubWorkspace(overrides: {
  report?: ReportPayload;
  snapshots?: ReportSnapshotDto[];
  qualityTrends?: Record<string, unknown>;
} = {}) {
  vi.spyOn(apiClient.api, "getReportingCatalogue").mockResolvedValue(catalogue);
  vi.spyOn(apiClient.api, "getExecutiveReport").mockResolvedValue(
    overrides.report ?? report()
  );
  vi.spyOn(apiClient.api, "getQualityReport").mockResolvedValue(
    report({
      report_kind: "quality",
      report_label: "Linguistic quality",
      sections_included: ["quality_trends", "quality_detail"],
      sections_available_for_kind: ["quality_trends", "quality_detail"],
      sections: {
        quality_trends: overrides.qualityTrends ?? {
          bucket: "month",
          items: [
            { bucket: "2026-01", score: 12.5 },
            { bucket: "2026-02", score: null },
            { bucket: "2026-03", score: 9.75 },
          ],
          evaluations_in_window: 2,
          sufficient_for_trend: false,
          trend_threshold: 3,
          note: "Two evaluations is not a trend; at least three are required.",
          signal: "human_mqm",
          deterministic_qa_excluded: true,
        },
        quality_detail: {
          categories: [{ category: "accuracy", critical: 1, major: 0, minor: 2 }],
          severity_totals: { critical: 1, major: 0, minor: 2 },
          defects_total: 3,
          critical_total: 1,
          evaluations_in_window: 2,
          signal: "human_mqm",
          deterministic_qa: { findings_total: 5, blocking_total: 1, signal: "deterministic_qa" },
        },
      },
    })
  );
  vi.spyOn(apiClient.api, "listReportSnapshots").mockResolvedValue({
    items: overrides.snapshots ?? [],
    total: (overrides.snapshots ?? []).length,
    offset: 0,
    limit: 50,
  });
}

function renderWorkspace() {
  return render(
    <RouterProvider>
      <ReportingWorkspaceView />
    </RouterProvider>
  );
}

beforeEach(() => {
  globalThis.fetch = vi.fn() as unknown as typeof fetch;
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  globalThis.fetch = originalFetch;
});

/* ── Tests ────────────────────────────────────────────────────────────────── */

describe("Phase 22 reporting workspace", () => {
  it("renders only the report kinds the API says this role may generate", async () => {
    stubWorkspace();
    renderWorkspace();

    const executiveTab = await screen.findByTestId("report-tab-executive");
    expect(executiveTab).toHaveAttribute("aria-selected", "true");
    expect(screen.getByTestId("report-tab-quality")).toBeInTheDocument();
    // The catalogue drives the tabs: a kind it does not offer has no control at all.
    expect(screen.queryByTestId("report-tab-project")).not.toBeInTheDocument();
    expect(screen.queryByTestId("report-tab-client")).not.toBeInTheDocument();
  });

  it("states the resolved window and the scope next to the figures", async () => {
    stubWorkspace();
    renderWorkspace();

    const summary = await screen.findByTestId("report-window-summary");
    expect(summary).toHaveTextContent("2026-02-09");
    expect(summary).toHaveTextContent("2026-03-11");
    expect(summary).toHaveTextContent("scope: organisation");
    expect(await screen.findByTestId("report-meta")).toHaveTextContent("scope: organisation");
  });

  it("shows a percentage only when it is measurable", async () => {
    stubWorkspace({
      report: report({
        sections: {
          portfolio_health: { projects: [], completion_pct: null, words_total: 0, words_completed: 0 },
          sla_compliance: { compliance_pct: null, completed_stages: 0, stages_with_sla: 0 },
        },
      }),
    });
    renderWorkspace();

    const section = await screen.findByTestId("report-section-portfolio_health");
    expect(within(section).getByText("not measurable")).toBeInTheDocument();
    expect(within(section).queryByText("0.0%")).not.toBeInTheDocument();
  });

  it("separates human MQM from deterministic QA in the quality report", async () => {
    stubWorkspace();
    renderWorkspace();
    await screen.findByTestId("report-body");

    await userEvent.click(screen.getByTestId("report-tab-quality"));

    const separation = await screen.findByTestId("report-signal-separation");
    expect(separation).toHaveTextContent("human MQM");
    expect(separation).toHaveTextContent("never added to");
    // The thin-sample warning is shown rather than a trend implied from two observations.
    expect(await screen.findByTestId("report-trend-thin")).toHaveTextContent(
      "at least three are required"
    );
  });

  it("states the threshold the report served rather than one hard-coded in the view", async () => {
    stubWorkspace({
      qualityTrends: {
        bucket: "month",
        items: [
          { bucket: "2026-01", score: 12.5 },
          { bucket: "2026-02", score: 9.75 },
          { bucket: "2026-03", score: 8.5 },
        ],
        evaluations_in_window: 3,
        sufficient_for_trend: true,
        trend_threshold: 3,
        note: "Each point reports the number of evaluations behind it.",
        signal: "human_mqm",
        deterministic_qa_excluded: true,
      },
    });
    renderWorkspace();
    await screen.findByTestId("report-body");
    await userEvent.click(screen.getByTestId("report-tab-quality"));

    // A sufficient sample shows no thin-data banner…
    expect(screen.queryByTestId("report-trend-thin")).toBeNull();
    // …and the threshold in the copy comes from `trend_threshold` (3), matching the backend constant.
    expect(await screen.findByTestId("report-trend-threshold")).toHaveTextContent(
      "a trend needs at least 3"
    );
  });

  it("draws a period with no measurement as missing, not as zero", async () => {
    stubWorkspace();
    renderWorkspace();
    await screen.findByTestId("report-body");
    await userEvent.click(screen.getByTestId("report-tab-quality"));

    const chart = await screen.findByTestId("report-quality-trend-chart");
    const bars = chart.querySelectorAll(".report-chart-bar");
    const missing = chart.querySelectorAll(".report-chart-missing");
    expect(bars).toHaveLength(2);
    expect(missing).toHaveLength(1);
    expect(within(chart).getByText(/a grey tick marks a period with no measurement/)).toBeInTheDocument();
  });

  it("drills down into the authorised source rows and pages them", async () => {
    stubWorkspace();
    const drill = vi.spyOn(apiClient.api, "getReportDrillDown").mockResolvedValue({
      report_kind: "executive",
      section: "portfolio_health",
      items: [{ project_id: "project-1", name: "Ministry charter", status: "active" }],
      total: 1,
      offset: 0,
      limit: 25,
      scope: "organisation",
      window: {
        preset: "last_30_days",
        timezone: "UTC",
        start: "2026-02-09T00:00:00+00:00",
        end: "2026-03-11T00:00:00+00:00",
        interval: "half_open",
      },
    });
    renderWorkspace();

    await userEvent.click(await screen.findByTestId("report-drill-portfolio_health"));
    const panel = await screen.findByTestId("report-drilldown");
    expect(within(panel).getByText("Ministry charter")).toBeInTheDocument();
    expect(await screen.findByTestId("report-drilldown-total")).toHaveTextContent("1–1 of 1");
    expect(drill).toHaveBeenCalledWith(
      "portfolio_health",
      "executive",
      expect.objectContaining({ offset: 0, limit: 25 })
    );
  });

  it("issues a report as a frozen snapshot and lists it afterwards", async () => {
    stubWorkspace();
    const create = vi
      .spyOn(apiClient.api, "createReportSnapshot")
      .mockResolvedValue(snapshot());
    renderWorkspace();

    await screen.findByTestId("report-body");
    await userEvent.type(screen.getByTestId("report-issue-title"), "March board pack");
    await userEvent.click(screen.getByTestId("report-issue"));

    await waitFor(() => expect(create).toHaveBeenCalledTimes(1));
    expect(create).toHaveBeenCalledWith(
      expect.objectContaining({ report_kind: "executive", title: "March board pack" })
    );
    expect(await screen.findByTestId("report-notice")).toHaveTextContent(
      "Report issued as evidence"
    );
  });

  it("requires a real reason before revoking, and keeps the record visible", async () => {
    stubWorkspace({ snapshots: [snapshot()] });
    const revoke = vi
      .spyOn(apiClient.api, "revokeReportSnapshot")
      .mockResolvedValue(snapshot({ status: "revoked", revoked_reason: "Superseded figures." }));
    renderWorkspace();

    const row = await screen.findByTestId("report-snapshot-row-snap-1");
    const revokeButton = within(row).getByRole("button", { name: "Revoke" });
    expect(revokeButton).toBeDisabled();

    const reason = within(row).getByPlaceholderText("Reason (min 8 chars)");
    await userEvent.type(reason, "Superseded figures.");
    expect(revokeButton).toBeEnabled();
    await userEvent.click(revokeButton);

    await waitFor(() => expect(revoke).toHaveBeenCalledWith("snap-1", "Superseded figures."));
    expect(await screen.findByTestId("report-notice")).toHaveTextContent("revoked");
  });

  it("labels a revoked snapshot as revoked rather than hiding it", async () => {
    stubWorkspace({
      snapshots: [
        snapshot({ status: "revoked", revoked_reason: "Superseded by corrected figures." }),
      ],
    });
    renderWorkspace();

    const row = await screen.findByTestId("report-snapshot-row-snap-1");
    expect(within(row).getByText("revoked")).toBeInTheDocument();
    expect(within(row).getByText(/Superseded by corrected figures/)).toBeInTheDocument();
    // A revoked snapshot cannot be revoked again, and it is not offered the control.
    expect(within(row).queryByRole("button", { name: "Revoke" })).not.toBeInTheDocument();
  });

  it("explains a refusal instead of rendering an empty report", async () => {
    vi.spyOn(apiClient.api, "getReportingCatalogue").mockResolvedValue(catalogue);
    vi.spyOn(apiClient.api, "getExecutiveReport").mockRejectedValue(
      new Error("HTTP 403: The executive portfolio report is available to organisation managers only.")
    );
    vi.spyOn(apiClient.api, "listReportSnapshots").mockResolvedValue({
      items: [],
      total: 0,
      offset: 0,
      limit: 50,
    });
    renderWorkspace();

    const error = await screen.findByTestId("report-error");
    expect(error).toHaveTextContent("available to organisation managers only");
    expect(screen.queryByTestId("report-body")).not.toBeInTheDocument();
  });

  it("exports through the authenticated download path, not a bare link", async () => {
    stubWorkspace();
    const download = vi
      .spyOn(apiClient.api, "downloadReportExport")
      .mockResolvedValue({ filename: "executive_report.csv" } as never);
    renderWorkspace();

    await screen.findByTestId("report-body");
    await userEvent.click(screen.getByTestId("report-export-csv"));

    await waitFor(() => expect(download).toHaveBeenCalledTimes(1));
    expect(download).toHaveBeenCalledWith("executive", "csv", expect.any(Object));
  });

  it("says so when no report has been issued yet", async () => {
    stubWorkspace({ snapshots: [] });
    renderWorkspace();

    expect(await screen.findByTestId("report-snapshots-empty")).toHaveTextContent(
      "No report has been issued yet"
    );
  });

  it("states the time-window contract it is bound by", async () => {
    stubWorkspace();
    renderWorkspace();

    const filters = await screen.findByTestId("report-filters");
    expect(filters).toHaveTextContent("Half-open [start, end) UTC interval");
  });

  it("offers a custom range only when the custom preset is chosen", async () => {
    stubWorkspace();
    renderWorkspace();

    await screen.findByTestId("report-window-preset");
    expect(screen.queryByTestId("report-start-date")).not.toBeInTheDocument();

    await userEvent.selectOptions(screen.getByTestId("report-window-preset"), "custom");
    expect(await screen.findByTestId("report-start-date")).toBeInTheDocument();
    expect(screen.getByTestId("report-end-date")).toBeInTheDocument();
  });
});
