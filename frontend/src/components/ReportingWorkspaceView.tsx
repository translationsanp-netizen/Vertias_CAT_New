import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  ArrowRight,
  BarChart3,
  CheckCircle2,
  Clock,
  Download,
  FileText,
  Lock,
  RefreshCw,
  ShieldAlert,
  TrendingDown,
  TrendingUp,
  XCircle,
} from "lucide-react";
import { api } from "../api/client";
import type {
  ReportDrillDownResponse,
  ReportKindCatalogueEntry,
  ReportPayload,
  ReportQueryParams,
  ReportSnapshotDto,
  ReportingCatalogueResponse,
  ReportWindowDto,
} from "../types/cat";

/* ═══════════════════════════════════════════════════════════════════════════
   PHASE 22 — ENTERPRISE REPORTING WORKSPACE (/reports)
   ───────────────────────────────────────────────────────────────────────────
   Three rules shape this view, and each is visible in the markup:

   1. **No number without its scope.** Every report states who it covers
      ("organisation", "assigned_documents", "client") and which period it
      covers. A reviewer never sees a figure that silently includes a
      colleague's document.
   2. **No control the backend would refuse.** The tabs are built from
      `GET /reports/catalogue`, which is computed from the same role rules the
      endpoints enforce. There is no client-side role table to drift.
   3. **No aggregate without its source.** Every figure that can be expanded
      offers a drill-down, which re-applies the caller's scope in SQL.
   ═══════════════════════════════════════════════════════════════════════════ */

const PRESET_LABELS: Record<string, string> = {
  last_7_days: "Last 7 days",
  last_30_days: "Last 30 days",
  last_90_days: "Last 90 days",
  month_to_date: "Month to date",
  quarter_to_date: "Quarter to date",
  year_to_date: "Year to date",
  custom: "Custom range",
};

const KIND_TESTIDS: Record<string, string> = {
  executive: "report-tab-executive",
  project: "report-tab-project",
  quality: "report-tab-quality",
  client_delivery: "report-tab-client",
};

interface Filters {
  preset: string;
  startDate: string;
  endDate: string;
  timezone: string;
  projectId: string;
  bucket: string;
}

const DEFAULT_FILTERS: Filters = {
  preset: "last_30_days",
  startDate: "",
  endDate: "",
  timezone: "",
  projectId: "",
  bucket: "month",
};

function toQuery(filters: Filters): ReportQueryParams {
  const custom = filters.preset === "custom";
  return {
    projectId: filters.projectId || null,
    windowPreset: filters.preset,
    startDate: custom ? filters.startDate || null : null,
    endDate: custom ? filters.endDate || null : null,
    timezone: filters.timezone || null,
    bucket: filters.bucket,
  };
}

function describeError(err: unknown): string {
  const message = err instanceof Error ? err.message : String(err);
  return message.replace(/^HTTP \d+:\s*/, "");
}

/** A figure that is genuinely unmeasurable must read as such — never as 0% or 100%. */
function pct(value: unknown): string {
  if (value === null || value === undefined || value === "") return "not measurable";
  const numeric = typeof value === "number" ? value : Number(value);
  if (Number.isNaN(numeric)) return "not measurable";
  return `${numeric.toFixed(1)}%`;
}

function count(value: unknown): string {
  if (value === null || value === undefined) return "0";
  const numeric = typeof value === "number" ? value : Number(value);
  return Number.isNaN(numeric) ? String(value) : numeric.toLocaleString();
}

const Card: React.FC<{ title: string; subtitle?: React.ReactNode; children: React.ReactNode; testId?: string }> = ({
  title,
  subtitle,
  children,
  testId,
}) => (
  <section className="card" data-testid={testId}>
    <div className="card-header">
      <h2 className="card-title">{title}</h2>
      {subtitle && <span className="kpi-meta">{subtitle}</span>}
    </div>
    <div className="card-body">{children}</div>
  </section>
);

/* ── Charts ────────────────────────────────────────────────────────────────
   Inline SVG, no chart dependency. Both charts state their units and label the
   empty case, because a chart of nothing must not look like a flat zero trend. */

const BarSeries: React.FC<{
  points: Array<{ label: string; value: number | null }>;
  unit: string;
  testId: string;
}> = ({ points, unit, testId }) => {
  if (points.length === 0) {
    return (
      <p className="kpi-meta" data-testid={`${testId}-empty`}>
        No observations in this period. An absent trend is not a flat one.
      </p>
    );
  }
  const measured = points.filter((point) => point.value !== null) as Array<{
    label: string;
    value: number;
  }>;
  const max = Math.max(1, ...measured.map((point) => point.value));
  const width = 640;
  const height = 160;
  const slot = width / points.length;
  return (
    <figure className="report-chart" data-testid={testId}>
      <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label={`${unit} per period`}>
        <line x1={0} y1={height - 1} x2={width} y2={height - 1} className="report-chart-axis" />
        {points.map((point, index) => {
          const barHeight =
            point.value === null ? 0 : Math.max(1, Math.round((point.value / max) * (height - 24)));
          return (
            <g key={`${point.label}-${index}`}>
              {point.value === null ? (
                <rect
                  x={index * slot + 3}
                  y={height - 4}
                  width={Math.max(2, slot - 6)}
                  height={3}
                  className="report-chart-missing"
                >
                  <title>{`${point.label}: not measured`}</title>
                </rect>
              ) : (
                <rect
                  x={index * slot + 3}
                  y={height - barHeight}
                  width={Math.max(2, slot - 6)}
                  height={barHeight}
                  className="report-chart-bar"
                >
                  <title>{`${point.label}: ${point.value} ${unit}`}</title>
                </rect>
              )}
            </g>
          );
        })}
      </svg>
      <figcaption className="kpi-meta">
        {unit} per period · {points.length} period(s) · a grey tick marks a period with no measurement
      </figcaption>
    </figure>
  );
};

/* ── Section renderers ─────────────────────────────────────────────────── */

const PortfolioHealthSection: React.FC<{ body: Record<string, unknown> }> = ({ body }) => {
  const projects = (body.projects as Array<Record<string, unknown>>) ?? [];
  return (
    <>
      <div className="kpi-grid">
        <div className="kpi-card">
          <div className="kpi-label">Projects visible</div>
          <div className="kpi-value">{count(body.projects_visible)}</div>
          <div className="kpi-meta">
            of {count(body.projects_in_organisation)} in the organisation
          </div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Word completion</div>
          <div className="kpi-value">{pct(body.completion_pct)}</div>
          <div className="kpi-meta">
            {count(body.words_completed)} of {count(body.words_total)} words
          </div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Active</div>
          <div className="kpi-value">{count(body.active_projects)}</div>
          <div className="kpi-meta">{count(body.completed_projects)} completed</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Overdue</div>
          <div className="kpi-value">{count(body.overdue_projects)}</div>
          <div className="kpi-meta">{count(body.due_dates_inside_window)} due in this period</div>
        </div>
      </div>
      {projects.length === 0 ? (
        <p className="kpi-meta">No project is visible to you in this period.</p>
      ) : (
        <div className="data-table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>Project</th>
                <th>Status</th>
                <th>Words</th>
                <th>Completion</th>
                <th>Due</th>
              </tr>
            </thead>
            <tbody>
              {projects.map((row) => (
                <tr key={String(row.project_id)}>
                  <td>{String(row.name ?? "")}</td>
                  <td>{String(row.status ?? "")}</td>
                  <td>{count(row.words_total)}</td>
                  <td>{pct(row.completion_pct)}</td>
                  <td>
                    {row.due_at ? String(row.due_at).slice(0, 10) : "—"}
                    {row.overdue ? <span className="badge badge-warning">overdue</span> : null}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {body.projects_truncated ? (
        <p className="kpi-meta">The table shows the first 100 projects; the totals above cover all of them.</p>
      ) : null}
    </>
  );
};

const DeliveryPerformanceSection: React.FC<{ body: Record<string, unknown> }> = ({ body }) => (
  <>
    <div className="kpi-grid">
      <div className="kpi-card">
        <div className="kpi-label">On time</div>
        <div className="kpi-value">{pct(body.on_time_pct)}</div>
        <div className="kpi-meta">
          {count(body.on_time)} on time · {count(body.late)} late ·{" "}
          {count(body.unmeasurable_no_due_date)} without a due date
        </div>
      </div>
      <div className="kpi-card">
        <div className="kpi-label">Delivered</div>
        <div className="kpi-value">{count(body.packages_delivered)}</div>
        <div className="kpi-meta">
          {count(body.packages_total)} package(s) · {count(body.packages_pending)} still pending
        </div>
      </div>
      <div className="kpi-card">
        <div className="kpi-label">Measurable</div>
        <div className="kpi-value">{count(body.measurable_deliveries)}</div>
        <div className="kpi-meta">
          mean {body.mean_days_late === null ? "—" : `${body.mean_days_late} days`} late · worst{" "}
          {body.max_days_late === null ? "—" : `${body.max_days_late} days`}
        </div>
      </div>
    </div>
    <p className="kpi-meta">{String(body.definition ?? "")}</p>
  </>
);

const SlaComplianceSection: React.FC<{ body: Record<string, unknown> }> = ({ body }) => {
  const stateCounts = (body.state_counts as Record<string, number>) ?? {};
  return (
    <>
      <div className="kpi-grid">
        <div className="kpi-card">
          <div className="kpi-label">Compliance</div>
          <div className="kpi-value">{pct(body.compliance_pct)}</div>
          <div className="kpi-meta">
            {count(body.met)} met · {count(body.breached)} breached
          </div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Open overdue</div>
          <div className="kpi-value">{count(body.open_overdue)}</div>
          <div className="kpi-meta">{count(body.open_within_sla)} open within target</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Stages without an SLA</div>
          <div className="kpi-value">{count(body.stages_without_sla)}</div>
          <div className="kpi-meta">
            excluded from the percentage — {count(body.stages_with_sla)} carry a target
          </div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Escalations raised</div>
          <div className="kpi-value">{count(body.escalations_raised_in_window)}</div>
          <div className="kpi-meta">inside this period</div>
        </div>
      </div>
      <div className="report-chip-row">
        {Object.entries(stateCounts).map(([state, value]) => (
          <span key={state} className={`badge ${state === "breached" ? "badge-warning" : "badge-success"}`}>
            {state}: {value}
          </span>
        ))}
      </div>
      <p className="kpi-meta">{String(body.definition ?? "")}</p>
    </>
  );
};

const ProgressSection: React.FC<{ body: Record<string, unknown> }> = ({ body }) => {
  const documents = (body.documents as Array<Record<string, unknown>>) ?? [];
  const stageTotals = (body.workflow_stage_status_totals as Record<string, number>) ?? {};
  return (
    <>
      <div className="kpi-grid">
        <div className="kpi-card">
          <div className="kpi-label">Documents</div>
          <div className="kpi-value">{count(body.documents_total)}</div>
          <div className="kpi-meta">{count(body.segments_total)} segment(s) in total</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Segment completion</div>
          <div className="kpi-value">{pct(body.completion_pct)}</div>
          <div className="kpi-meta">
            {count(body.segments_completed)} of {count(body.segments_total)} completed
          </div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Language pairs</div>
          <div className="kpi-value">
            {Array.isArray(body.language_pairs) ? body.language_pairs.length : 0}
          </div>
          <div className="kpi-meta">covered by this report</div>
        </div>
      </div>
      {Object.keys(stageTotals).length > 0 && (
        <div className="report-chip-row">
          {Object.entries(stageTotals).map(([state, value]) => (
            <span key={state} className="badge badge-success">
              {state}: {value}
            </span>
          ))}
        </div>
      )}
      {documents.length === 0 ? (
        <p className="kpi-meta">No document is visible to you in this period.</p>
      ) : (
        <div className="data-table-wrap">
          <table className="data-table" data-testid="report-progress-table">
            <thead>
              <tr>
                <th>Document</th>
                <th>Language pair</th>
                <th>Workflow</th>
                <th>Segments</th>
                <th>Completion</th>
                <th>Words</th>
                <th>Due</th>
              </tr>
            </thead>
            <tbody>
              {documents.slice(0, 50).map((row) => (
                <tr key={String(row.document_id)} data-testid={`report-progress-row-${row.document_id}`}>
                  <td>{String(row.filename ?? "")}</td>
                  <td>{String(row.language_pair ?? "")}</td>
                  <td>{String(row.workflow_status ?? "")}</td>
                  <td>
                    {count(row.segments_completed)} / {count(row.segments_total)}
                  </td>
                  <td>{pct(row.completion_pct)}</td>
                  <td>{count(row.words_total)}</td>
                  <td>{row.due_at ? String(row.due_at).slice(0, 10) : "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {body.documents_truncated ? (
        <p className="kpi-meta">
          The table shows the first 50 of {count(body.documents_total)} documents. Use the drill-down to
          page through all of them.
        </p>
      ) : null}
    </>
  );
};

const BlockersSection: React.FC<{ body: Record<string, unknown> }> = ({ body }) => {
  const blockedKeys = (body.blocked_stage_keys as string[]) ?? [];
  const overdueKeys = (body.overdue_stage_keys as string[]) ?? [];
  return (
    <>
      <div className="kpi-grid">
        <div className="kpi-card">
          <div className="kpi-label">Blocked workflows</div>
          <div className="kpi-value">{count(body.blocked_instances)}</div>
          <div className="kpi-meta">{blockedKeys.length} distinct blocked stage(s)</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Overdue open stages</div>
          <div className="kpi-value">{count(body.overdue_open_stages)}</div>
          <div className="kpi-meta">{count(body.overdue_documents)} document(s) affected</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Ready but not delivered</div>
          <div className="kpi-value">{count(body.packages_ready_not_delivered)}</div>
          <div className="kpi-meta">package(s) waiting at the handover gate</div>
        </div>
      </div>
      {blockedKeys.length > 0 && (
        <div className="report-chip-row">
          {blockedKeys.map((key) => (
            <span key={key} className="badge badge-warning">
              blocked: {key}
            </span>
          ))}
        </div>
      )}
      {overdueKeys.length > 0 && (
        <div className="report-chip-row">
          {overdueKeys.map((key) => (
            <span key={key} className="badge badge-error">
              overdue: {key}
            </span>
          ))}
        </div>
      )}
      {blockedKeys.length === 0 && overdueKeys.length === 0 && (
        <p className="kpi-meta">Nothing is blocked or overdue in the documents you may see.</p>
      )}
      <p className="kpi-meta">{String(body.note ?? "")}</p>
    </>
  );
};

const DeliveryHistorySection: React.FC<{ body: Record<string, unknown> }> = ({ body }) => {
  const items = (body.items as Array<Record<string, unknown>>) ?? [];
  if (items.length === 0) {
    return <p className="kpi-meta">No delivery package was issued in this period.</p>;
  }
  return (
    <>
      <div className="data-table-wrap">
        <table className="data-table" data-testid="report-delivery-history">
          <thead>
            <tr>
              <th>Reference</th>
              <th>Title</th>
              <th>Status</th>
              <th>Rev</th>
              <th>Documents</th>
              <th>Delivered</th>
              <th>Evidence</th>
            </tr>
          </thead>
          <tbody>
            {items.map((row) => (
              <tr key={String(row.package_id ?? row.delivery_ref)}>
                <td style={{ fontFamily: "var(--font-mono)", fontSize: 11 }}>
                  {String(row.delivery_ref ?? "")}
                </td>
                <td>{String(row.title ?? "")}</td>
                <td>{String(row.status ?? "")}</td>
                <td>{count(row.revision_number)}</td>
                <td>{count(row.document_count)}</td>
                <td>{row.delivered_at ? String(row.delivered_at).slice(0, 10) : "—"}</td>
                <td>
                  <span className="badge badge-success">
                    {String(row.attestation_state ?? "unsigned")}
                  </span>
                  <span className="kpi-meta" style={{ display: "block", fontSize: 10 }}>
                    {String(row.package_sha256 ?? "").slice(0, 12)}…
                  </span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="kpi-meta">
        {count(body.count)} package(s) in this period. Every digest above is the package's own recorded
        hash — the report reads it, it does not recompute it.
      </p>
    </>
  );
};

const MilestonesSection: React.FC<{ body: Record<string, unknown> }> = ({ body }) => {
  const items = (body.items as Array<Record<string, unknown>>) ?? [];
  if (items.length === 0) {
    return <p className="kpi-meta">No milestone falls inside this period.</p>;
  }
  return (
    <ul className="report-milestones" data-testid="report-milestones">
      {items.map((row, index) => (
        <li key={`${String(row.document_id ?? index)}-${index}`}>
          <Clock size={13} aria-hidden="true" />
          <span>{String(row.label ?? row.filename ?? row.milestone ?? "milestone")}</span>
          <span className="kpi-meta">{String(row.at ?? row.due_at ?? "").slice(0, 10)}</span>
        </li>
      ))}
    </ul>
  );
};

const QualityTrendsSection: React.FC<{ body: Record<string, unknown> }> = ({ body }) => {
  const rawItems = Array.isArray(body.items) ? (body.items as Array<Record<string, unknown>>) : [];
  const points = rawItems.map((row) => ({
    label: String(row.bucket ?? row.period ?? ""),
    value:
      row.score === null || row.score === undefined
        ? null
        : Number(row.score as number) * (row.score_unit === "milli" ? 1 : 1),
  }));
  /* The threshold is served by the report, not hard-coded here: the service already publishes
     `trend_threshold`, and a second copy in the view is how the copy and the boolean drifted apart. */
  const threshold = Number(body.trend_threshold ?? 0);
  return (
    <>
      {body.sufficient_for_trend === false ? (
        <div className="banner banner-warning" role="status" data-testid="report-trend-thin">
          <AlertTriangle size={14} aria-hidden="true" />
          {String(body.note ?? "Too few evaluations to describe a trend.")}
        </div>
      ) : null}
      <BarSeries points={points} unit="MQM penalty points" testId="report-quality-trend-chart" />
      <p className="kpi-meta" data-testid="report-trend-threshold">
        {count(body.evaluations_in_window)} human evaluation(s) in this period
        {threshold > 0 ? `; a trend needs at least ${threshold}` : ""}. Deterministic QA findings are
        reported separately and never merged into this figure.
      </p>
    </>
  );
};

const QualityDetailSection: React.FC<{ body: Record<string, unknown> }> = ({ body }) => {
  const severity = (body.severity_totals as Record<string, number>) ?? {};
  const categories = (body.categories as Array<Record<string, unknown>>) ?? [];
  const qa = (body.deterministic_qa as Record<string, unknown>) ?? {};
  return (
    <>
      <div className="kpi-grid">
        <div className="kpi-card">
          <div className="kpi-label">Human MQM defects</div>
          <div className="kpi-value">{count(body.defects_total)}</div>
          <div className="kpi-meta">{count(body.critical_total)} critical</div>
        </div>
        {Object.entries(severity).map(([name, value]) => (
          <div className="kpi-card" key={name}>
            <div className="kpi-label">{name}</div>
            <div className="kpi-value">{count(value)}</div>
            <div className="kpi-meta">human-identified</div>
          </div>
        ))}
      </div>
      <div className="banner banner-info" data-testid="report-signal-separation">
        <ShieldAlert size={14} aria-hidden="true" />
        <div>
          <strong>Two separate signals.</strong> The figures above are human MQM judgements. The
          deterministic QA gate is counted separately ({count(qa.findings_total)} finding(s),{" "}
          {count(qa.blocking_total)} blocking) and is never added to — or averaged with — human quality.
        </div>
      </div>
      {categories.length > 0 && (
        <div className="data-table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>Category</th>
                <th>Critical</th>
                <th>Major</th>
                <th>Minor</th>
              </tr>
            </thead>
            <tbody>
              {categories.map((row) => (
                <tr key={String(row.category)}>
                  <td>{String(row.category ?? "")}</td>
                  <td>{count(row.critical)}</td>
                  <td>{count(row.major)}</td>
                  <td>{count(row.minor)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
};

const ImprovementSection: React.FC<{ body: Record<string, unknown> }> = ({ body }) => {
  const delta = body.delta_milli === null || body.delta_milli === undefined
    ? null
    : Number(body.delta_milli) / 1000;
  const direction = String(body.direction ?? "flat");
  const Icon = direction === "improved" ? TrendingDown : direction === "worsened" ? TrendingUp : ArrowRight;
  return (
    <>
      <div className="kpi-grid">
        <div className="kpi-card">
          <div className="kpi-label">Current period</div>
          <div className="kpi-value">
            {body.current === null || body.current === undefined ? "not measurable" : String(body.current)}
          </div>
          <div className="kpi-meta">penalty points per 1000 words — lower is better</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Previous period</div>
          <div className="kpi-value">
            {body.previous === null || body.previous === undefined
              ? "not measurable"
              : String(body.previous)}
          </div>
          <div className="kpi-meta">{String(body.comparable ?? "").replace(/_/g, " ")}</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Change</div>
          <div className="kpi-value">
            <Icon size={18} aria-hidden="true" />{" "}
            {delta === null ? "not comparable" : `${delta > 0 ? "+" : ""}${delta.toFixed(3)}`}
          </div>
          <div className="kpi-meta">{direction.replace(/_/g, " ")}</div>
        </div>
      </div>
      <p className="kpi-meta">{String(body.note ?? "")}</p>
    </>
  );
};

const CalibrationSection: React.FC<{ body: Record<string, unknown> }> = ({ body }) => {
  const decisions = (body.adjudication_decisions as Record<string, number>) ?? {};
  return (
    <>
      <div className="kpi-grid">
        <div className="kpi-card">
          <div className="kpi-label">Calibration exercises</div>
          <div className="kpi-value">{count(body.exercises)}</div>
          <div className="kpi-meta">closed exercises in this period</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Adjudications</div>
          <div className="kpi-value">{count(body.adjudications_in_window)}</div>
          <div className="kpi-meta">reviewer disagreements resolved</div>
        </div>
      </div>
      {Object.keys(decisions).length > 0 && (
        <div className="report-chip-row">
          {Object.entries(decisions).map(([decision, value]) => (
            <span key={decision} className="badge badge-info">
              {decision}: {value}
            </span>
          ))}
        </div>
      )}
      <p className="kpi-meta">{String(body.note ?? "")}</p>
    </>
  );
};

const OperationalHealthSection: React.FC<{ body: Record<string, unknown> }> = ({ body }) => {
  const byStatus = (body.execution_counts_by_status as Record<string, number>) ?? {};
  return (
    <>
      <div className="kpi-grid">
        <div className="kpi-card">
          <div className="kpi-label">Schedules enabled</div>
          <div className="kpi-value">{count(body.schedules_enabled)}</div>
          <div className="kpi-meta">of {count(body.schedules_defined)} defined</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Executions</div>
          <div className="kpi-value">{count(body.executions_total)}</div>
          <div className="kpi-meta">{count(body.worker_runs_in_window)} worker run(s) in this period</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Scheduler events</div>
          <div className="kpi-value">{count(body.events_in_window)}</div>
          <div className="kpi-meta">recorded operational evidence</div>
        </div>
      </div>
      {Object.keys(byStatus).length > 0 && (
        <div className="report-chip-row">
          {Object.entries(byStatus).map(([status, value]) => (
            <span
              key={status}
              className={`badge ${status === "failed" ? "badge-warning" : "badge-success"}`}
            >
              {status}: {value}
            </span>
          ))}
        </div>
      )}
      <p className="kpi-meta">{String(body.note ?? "")}</p>
    </>
  );
};

const SECTION_RENDERERS: Record<
  string,
  React.FC<{ body: Record<string, unknown>; payload: ReportPayload }>
> = {
  portfolio_health: ({ body }) => <PortfolioHealthSection body={body} />,
  delivery_performance: ({ body }) => <DeliveryPerformanceSection body={body} />,
  sla_compliance: ({ body }) => <SlaComplianceSection body={body} />,
  progress: ({ body }) => <ProgressSection body={body} />,
  blockers: ({ body }) => <BlockersSection body={body} />,
  delivery_history: ({ body }) => <DeliveryHistorySection body={body} />,
  quality_trends: ({ body }) => <QualityTrendsSection body={body} />,
  quality_detail: ({ body }) => <QualityDetailSection body={body} />,
  improvement: ({ body }) => <ImprovementSection body={body} />,
  calibration: ({ body }) => <CalibrationSection body={body} />,
  operational_health: ({ body }) => <OperationalHealthSection body={body} />,
  milestones: ({ body }) => <MilestonesSection body={body} />,
};

const SECTION_TITLES: Record<string, string> = {
  portfolio_health: "Portfolio health",
  delivery_performance: "Delivery performance",
  sla_compliance: "SLA compliance",
  progress: "Progress",
  blockers: "Blockers and overdue work",
  delivery_history: "Delivery history and evidence",
  quality_trends: "Quality trend",
  quality_detail: "Linguistic quality detail",
  improvement: "Quality improvement",
  calibration: "Calibration and adjudication",
  operational_health: "Operational execution",
  milestones: "Milestones",
};

/* ── Drill-down drawer ─────────────────────────────────────────────────── */

const DrillDownPanel: React.FC<{
  kind: string;
  section: string;
  query: ReportQueryParams;
  onClose: () => void;
}> = ({ kind, section, query, onClose }) => {
  const [page, setPage] = useState<ReportDrillDownResponse | null>(null);
  const [offset, setOffset] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const limit = 25;

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    api
      .getReportDrillDown(section, kind, { ...query, offset, limit })
      .then((res) => {
        if (!cancelled) setPage(res);
      })
      .catch((err) => {
        if (!cancelled) setError(describeError(err));
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [kind, section, offset, query]);

  const columns = useMemo(() => {
    const first = page?.items?.[0];
    return first ? Object.keys(first).slice(0, 8) : [];
  }, [page]);

  return (
    <div className="report-drilldown" data-testid="report-drilldown">
      <div className="report-drilldown-head">
        <h3>
          <FileText size={15} aria-hidden="true" /> Source records — {SECTION_TITLES[section] ?? section}
        </h3>
        <button type="button" className="btn" onClick={onClose}>
          <XCircle size={14} aria-hidden="true" /> Close
        </button>
      </div>
      <p className="kpi-meta">
        These are the authorised source rows behind the aggregate. The scope is re-applied in SQL, so a
        drill-down can never be wider than the report it belongs to.
      </p>
      {error && (
        <div className="banner banner-error" role="alert">
          <AlertTriangle size={14} aria-hidden="true" /> {error}
        </div>
      )}
      {loading && <p className="kpi-meta">Loading source records…</p>}
      {page && !loading && (
        <>
          <p className="kpi-meta" data-testid="report-drilldown-total">
            {page.total === 0
              ? "No source record matches this figure."
              : `${page.offset + 1}–${Math.min(page.offset + limit, page.total)} of ${page.total}`}
          </p>
          {columns.length > 0 && (
            <div className="data-table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    {columns.map((column) => (
                      <th key={column}>{column.replace(/_/g, " ")}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {page.items.map((row, index) => (
                    <tr key={index}>
                      {columns.map((column) => (
                        <td key={column}>
                          {row[column] === null || row[column] === undefined
                            ? "—"
                            : typeof row[column] === "object"
                              ? JSON.stringify(row[column])
                              : String(row[column]).slice(0, 60)}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <div className="report-drilldown-actions">
            <button
              type="button"
              className="btn"
              disabled={page.offset === 0}
              onClick={() => setOffset(Math.max(0, page.offset - limit))}
            >
              Previous
            </button>
            <button
              type="button"
              className="btn"
              disabled={page.offset + limit >= page.total}
              onClick={() => setOffset(page.offset + limit)}
            >
              Next
            </button>
          </div>
        </>
      )}
    </div>
  );
};

/* ── Snapshot ledger ───────────────────────────────────────────────────── */

const SnapshotLedger: React.FC<{
  snapshots: ReportSnapshotDto[];
  loading: boolean;
  createdByMe: boolean;
  onRefresh: () => void;
  onOpen: (snapshot: ReportSnapshotDto) => void;
  onRevoke: (snapshot: ReportSnapshotDto, reason: string) => Promise<void>;
  onExport: (snapshot: ReportSnapshotDto, format: "csv" | "pdf") => void;
  error: string | null;
}> = ({ snapshots, loading, createdByMe, onRefresh, onOpen, onRevoke, onExport, error }) => {
  const [reasonById, setReasonById] = useState<Record<string, string>>({});
  const [busyId, setBusyId] = useState<string | null>(null);

  return (
    <Card
      title="Issued reports"
      subtitle={`${snapshots.length} stored snapshot(s) — frozen evidence, never recomputed`}
      testId="report-snapshots"
    >
      <div className="report-snapshot-toolbar">
        <button type="button" className="btn" onClick={onRefresh} data-testid="report-snapshots-refresh">
          <RefreshCw size={14} aria-hidden="true" /> Refresh
        </button>
        <span className="kpi-meta">
          A snapshot stores the payload it rendered, the resolved window and a SHA-256 of its content. It is
          the only way a figure shown last month can be shown again unchanged.
        </span>
      </div>
      {error && (
        <div className="banner banner-error" role="alert">
          <AlertTriangle size={14} aria-hidden="true" /> {error}
        </div>
      )}
      {loading ? (
        <p className="kpi-meta">Loading issued reports…</p>
      ) : snapshots.length === 0 ? (
        <p className="kpi-meta" data-testid="report-snapshots-empty">
          No report has been issued yet. Generate one and choose “Issue this report” to keep it as
          evidence.
        </p>
      ) : (
        <div className="data-table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>Title</th>
                <th>Kind</th>
                <th>Period</th>
                <th>Issued</th>
                <th>Status</th>
                <th>Digest</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {snapshots.map((snapshot) => (
                <tr key={snapshot.id} data-testid={`report-snapshot-row-${snapshot.id}`}>
                  <td>{snapshot.title}</td>
                  <td>{snapshot.report_kind}</td>
                  <td className="kpi-meta">
                    {snapshot.window.start.slice(0, 10)} → {snapshot.window.end.slice(0, 10)}
                    {snapshot.window.timezone !== "UTC" ? ` (${snapshot.window.timezone})` : ""}
                  </td>
                  <td>{snapshot.generated_at.slice(0, 16).replace("T", " ")}</td>
                  <td>
                    <span
                      className={`badge ${snapshot.status === "final" ? "badge-success" : "badge-warning"}`}
                    >
                      {snapshot.status}
                    </span>
                    {snapshot.status === "revoked" && snapshot.revoked_reason ? (
                      <span className="kpi-meta" style={{ display: "block", fontSize: 10 }}>
                        {snapshot.revoked_reason.slice(0, 60)}
                      </span>
                    ) : null}
                  </td>
                  <td style={{ fontFamily: "var(--font-mono)", fontSize: 10 }}>
                    {snapshot.content_sha256.slice(0, 12)}…
                  </td>
                  <td>
                    <div className="report-row-actions">
                      <button type="button" className="btn" onClick={() => onOpen(snapshot)}>
                        Open
                      </button>
                      <button type="button" className="btn" onClick={() => onExport(snapshot, "csv")}>
                        CSV
                      </button>
                      <button type="button" className="btn" onClick={() => onExport(snapshot, "pdf")}>
                        PDF
                      </button>
                      {snapshot.status === "final" && createdByMe && (
                        <>
                          <input
                            className="input"
                            placeholder="Reason (min 8 chars)"
                            value={reasonById[snapshot.id] ?? ""}
                            onChange={(event) =>
                              setReasonById((current) => ({
                                ...current,
                                [snapshot.id]: event.target.value,
                              }))
                            }
                            style={{ width: 150 }}
                          />
                          <button
                            type="button"
                            className="btn"
                            disabled={
                              busyId === snapshot.id || (reasonById[snapshot.id] ?? "").trim().length < 8
                            }
                            onClick={async () => {
                              setBusyId(snapshot.id);
                              try {
                                await onRevoke(snapshot, (reasonById[snapshot.id] ?? "").trim());
                              } finally {
                                setBusyId(null);
                              }
                            }}
                          >
                            Revoke
                          </button>
                        </>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
};

/* ── The workspace ─────────────────────────────────────────────────────── */

export const ReportingWorkspaceView: React.FC = () => {
  const [catalogue, setCatalogue] = useState<ReportingCatalogueResponse | null>(null);
  const [activeKind, setActiveKind] = useState<string>("executive");
  const [filters, setFilters] = useState<Filters>(DEFAULT_FILTERS);
  const [payload, setPayload] = useState<ReportPayload | null>(null);
  const [snapshots, setSnapshots] = useState<ReportSnapshotDto[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [drill, setDrill] = useState<string | null>(null);
  const [issueTitle, setIssueTitle] = useState("");
  const [issueNote, setIssueNote] = useState("");
  const [snapshotError, setSnapshotError] = useState<string | null>(null);
  const [snapshotLoading, setSnapshotLoading] = useState(true);

  const query = useMemo(() => toQuery(filters), [filters]);
  // Defensive on purpose: this view is mounted inside the app shell, so a malformed catalogue must render
  // an honest empty state rather than throw and take the navigation down with it.
  const kinds: ReportKindCatalogueEntry[] = Array.isArray(catalogue?.report_kinds)
    ? catalogue.report_kinds
    : [];
  const activeEntry = kinds.find((entry) => entry.kind === activeKind) ?? kinds[0] ?? null;

  const loadCatalogue = useCallback(async () => {
    try {
      const res = await api.getReportingCatalogue();
      const offered = Array.isArray(res?.report_kinds) ? res.report_kinds : [];
      setCatalogue({ ...res, report_kinds: offered });
      setActiveKind((current) => {
        const allowed = offered.map((entry) => entry.kind);
        return allowed.includes(current) ? current : allowed[0] ?? current;
      });
    } catch (err) {
      setError(describeError(err));
    }
  }, []);

  useEffect(() => {
    void loadCatalogue();
  }, [loadCatalogue]);

  const loadSnapshots = useCallback(async () => {
    setSnapshotLoading(true);
    setSnapshotError(null);
    try {
      const res = await api.listReportSnapshots({ limit: 50 });
      setSnapshots(res.items);
    } catch (err) {
      setSnapshotError(describeError(err));
    } finally {
      setSnapshotLoading(false);
    }
  }, []);

  const loadReport = useCallback(
    async (kind: string, nextQuery: ReportQueryParams) => {
      setLoading(true);
      setError(null);
      setNotice(null);
      try {
        const fetcher =
          kind === "executive"
            ? api.getExecutiveReport
            : kind === "quality"
              ? api.getQualityReport
              : kind === "client_delivery"
                ? api.getClientDeliveryReport
                : api.getProjectReport;
        setPayload(await fetcher(nextQuery));
      } catch (err) {
        setPayload(null);
        setError(describeError(err));
      } finally {
        setLoading(false);
      }
    },
    []
  );

  useEffect(() => {
    if (!activeEntry) return;
    void loadReport(activeEntry.kind, query);
    setDrill(null);
  }, [activeEntry, query, loadReport]);

  useEffect(() => {
    void loadSnapshots();
  }, [loadSnapshots]);

  const issue = useCallback(async () => {
    if (!payload || !activeEntry) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const snapshot = await api.createReportSnapshot({
        report_kind: payload.report_kind,
        title: issueTitle || payload.report_label,
        note: issueNote,
        window_preset: filters.preset,
        start_date: filters.preset === "custom" ? filters.startDate : null,
        end_date: filters.preset === "custom" ? filters.endDate : null,
        timezone: filters.timezone || null,
        project_id: filters.projectId || null,
        bucket: filters.bucket,
      });
      setNotice(`Report issued as evidence (digest ${snapshot.content_sha256.slice(0, 12)}…).`);
      setIssueTitle("");
      setIssueNote("");
      await loadSnapshots();
    } catch (err) {
      setError(describeError(err));
    } finally {
      setBusy(false);
    }
  }, [payload, activeEntry, filters, issueTitle, issueNote, loadSnapshots]);

  const exportReport = useCallback(
    async (format: "csv" | "pdf") => {
      if (!payload) return;
      setError(null);
      try {
        await api.downloadReportExport(payload.report_kind, format, query);
        setNotice(`Exported ${payload.report_label} as ${format.toUpperCase()}.`);
      } catch (err) {
        setError(describeError(err));
      }
    },
    [payload, query]
  );

  const openSnapshot = useCallback(async (snapshot: ReportSnapshotDto) => {
    setError(null);
    setNotice(null);
    try {
      const full = await api.getReportSnapshot(snapshot.id);
      if (!full.payload) {
        setError("This snapshot returned no payload.");
        return;
      }
      setPayload(full.payload);
      setActiveKind(full.payload.report_kind);
      setNotice(
        `Viewing stored snapshot “${full.title}” (integrity ${full.integrity ?? "unknown"}). The figures are the frozen ones, not today's.`
      );
    } catch (err) {
      setError(describeError(err));
    }
  }, []);

  const revokeSnapshot = useCallback(
    async (snapshot: ReportSnapshotDto, reason: string) => {
      setSnapshotError(null);
      try {
        await api.revokeReportSnapshot(snapshot.id, reason);
        await loadSnapshots();
        setNotice(`Snapshot “${snapshot.title}” revoked. The record is kept and labelled.`);
      } catch (err) {
        setSnapshotError(describeError(err));
      }
    },
    [loadSnapshots]
  );

  const exportSnapshot = useCallback(async (snapshot: ReportSnapshotDto, format: "csv" | "pdf") => {
    setSnapshotError(null);
    try {
      await api.downloadReportExport(snapshot.report_kind, format, {}, snapshot.id);
    } catch (err) {
      setSnapshotError(describeError(err));
    }
  }, []);

  const canIssue = kinds.some((entry) => entry.kind === payload?.report_kind);
  const window: ReportWindowDto | undefined = payload?.window;

  return (
    <div className="view-container" data-testid="reporting-workspace">
      <div className="view-header">
        <div>
          <h1 className="view-title">
            <BarChart3 size={20} aria-hidden="true" /> Enterprise reporting
          </h1>
          <p className="kpi-meta">
            Every figure below is a grouped query over the records that own it — projects, segments,
            workflow stages, delivery packages and human MQM evaluations. Nothing is estimated, cached or
            stored twice.
          </p>
        </div>
        <button
          type="button"
          className="btn"
          onClick={() => {
            if (activeEntry) void loadReport(activeEntry.kind, query);
            void loadSnapshots();
          }}
          data-testid="report-refresh"
        >
          <RefreshCw size={14} aria-hidden="true" /> Refresh
        </button>
      </div>

      {error && (
        <div className="banner banner-error" role="alert" data-testid="report-error">
          <AlertTriangle size={15} aria-hidden="true" /> {error}
        </div>
      )}
      {notice && (
        <div className="banner banner-info" role="status" data-testid="report-notice">
          <CheckCircle2 size={15} aria-hidden="true" /> {notice}
        </div>
      )}

      {catalogue ? (
        <div className="tabs-bar" role="tablist" aria-label="Report kinds">
          {kinds.map((entry) => (
            <button
              key={entry.kind}
              type="button"
              role="tab"
              aria-selected={entry.kind === activeKind}
              className={`tab-btn ${entry.kind === activeKind ? "active" : ""}`}
              onClick={() => setActiveKind(entry.kind)}
              data-testid={KIND_TESTIDS[entry.kind] ?? `report-tab-${entry.kind}`}
            >
              {entry.label}
            </button>
          ))}
        </div>
      ) : null}

      <Card
        title="Period and scope"
        subtitle={catalogue ? `window presets from the API · max ${catalogue.max_window_days} days` : undefined}
        testId="report-filters"
      >
        <div className="report-filter-grid">
          <label>
            <span className="kpi-label">Window</span>
            <select
              className="input"
              value={filters.preset}
              onChange={(event) =>
                setFilters((current) => ({ ...current, preset: event.target.value }))
              }
              data-testid="report-window-preset"
            >
              {(catalogue?.window_presets ?? Object.keys(PRESET_LABELS)).map((preset) => (
                <option key={preset} value={preset}>
                  {PRESET_LABELS[preset] ?? preset}
                </option>
              ))}
            </select>
          </label>
          {filters.preset === "custom" && (
            <>
              <label>
                <span className="kpi-label">Start (inclusive)</span>
                <input
                  className="input"
                  type="date"
                  value={filters.startDate}
                  onChange={(event) =>
                    setFilters((current) => ({ ...current, startDate: event.target.value }))
                  }
                  data-testid="report-start-date"
                />
              </label>
              <label>
                <span className="kpi-label">End (inclusive)</span>
                <input
                  className="input"
                  type="date"
                  value={filters.endDate}
                  onChange={(event) =>
                    setFilters((current) => ({ ...current, endDate: event.target.value }))
                  }
                  data-testid="report-end-date"
                />
              </label>
            </>
          )}
          <label>
            <span className="kpi-label">Timezone</span>
            <input
              className="input"
              placeholder={catalogue?.default_timezone ?? "UTC"}
              value={filters.timezone}
              onChange={(event) =>
                setFilters((current) => ({ ...current, timezone: event.target.value }))
              }
              data-testid="report-timezone"
            />
          </label>
          <label>
            <span className="kpi-label">Project id (optional)</span>
            <input
              className="input"
              placeholder="all visible projects"
              value={filters.projectId}
              onChange={(event) =>
                setFilters((current) => ({ ...current, projectId: event.target.value }))
              }
              data-testid="report-project-filter"
            />
          </label>
        </div>
        <p className="kpi-meta">
          {catalogue?.time_window_contract ??
            "A period is a half-open [start, end) interval in UTC, resolved from the requested zone."}
        </p>
        {window && (
          <p className="kpi-meta" data-testid="report-window-summary">
            Resolved period: {window.start.slice(0, 10)} → {window.end.slice(0, 10)} ·{" "}
            {window.days ?? "—"} day(s) · {window.timezone} · scope: {payload?.scope}
          </p>
        )}
      </Card>

      {catalogue && kinds.length === 0 && (
        <div className="banner banner-warning" role="status" data-testid="report-no-kinds">
          <AlertTriangle size={14} aria-hidden="true" />
          No report kind is available to your role. Reporting is scoped: an organisation manager receives the
          portfolio, quality and client reports, and an assigned contributor receives the project report.
        </div>
      )}

      {loading && <p className="kpi-meta">Building the report…</p>}

      {payload && !loading && (
        <>
          <Card
            title={payload.report_label}
            subtitle={
              <span data-testid="report-meta">
                scope: {payload.scope} · digest {payload.content_sha256.slice(0, 12)}… · generated{" "}
                {payload.generated_at.slice(0, 16).replace("T", " ")} UTC
              </span>
            }
            testId="report-body"
          >
            <div className="report-actions">
              <button type="button" className="btn" onClick={() => void exportReport("csv")} data-testid="report-export-csv">
                <Download size={14} aria-hidden="true" /> CSV
              </button>
              <button type="button" className="btn" onClick={() => void exportReport("pdf")} data-testid="report-export-pdf">
                <Download size={14} aria-hidden="true" /> PDF
              </button>
              {canIssue && (
                <div className="report-issue">
                  <input
                    className="input"
                    placeholder="Title for the issued report"
                    value={issueTitle}
                    onChange={(event) => setIssueTitle(event.target.value)}
                    data-testid="report-issue-title"
                  />
                  <input
                    className="input"
                    placeholder="Note (optional)"
                    value={issueNote}
                    onChange={(event) => setIssueNote(event.target.value)}
                    data-testid="report-issue-note"
                  />
                  <button
                    type="button"
                    className="btn"
                    onClick={() => void issue()}
                    disabled={busy}
                    data-testid="report-issue"
                  >
                    <Lock size={14} aria-hidden="true" /> Issue this report
                  </button>
                </div>
              )}
            </div>
            {payload.sections_included.map((section) => {
              const Renderer = SECTION_RENDERERS[section];
              const body = payload.sections[section] ?? {};
              const drillable = activeEntry?.drill_down_sections.includes(section) ?? false;
              return (
                <div key={section} data-testid={`report-section-${section}`}>
                  <div className="report-section-head">
                    <h3>{SECTION_TITLES[section] ?? section.replace(/_/g, " ")}</h3>
                    {drillable && (
                      <button
                        type="button"
                        className="btn"
                        onClick={() => setDrill(section === drill ? null : section)}
                        data-testid={`report-drill-${section}`}
                      >
                        {section === drill ? "Hide source records" : "View source records"}
                      </button>
                    )}
                  </div>
                  {Renderer ? (
                    <Renderer body={body} payload={payload} />
                  ) : (
                    <pre className="report-raw">{JSON.stringify(body, null, 2)}</pre>
                  )}
                  {drill === section && (
                    <DrillDownPanel
                      kind={payload.report_kind}
                      section={section}
                      query={query}
                      onClose={() => setDrill(null)}
                    />
                  )}
                </div>
              );
            })}
            <details className="report-definitions">
              <summary>Metric definitions ({Object.keys(payload.metric_definitions).length})</summary>
              <dl>
                {Object.entries(payload.metric_definitions).map(([key, value]) => (
                  <div key={key}>
                    <dt>{key.replace(/_/g, " ")}</dt>
                    <dd className="kpi-meta">{value}</dd>
                  </div>
                ))}
              </dl>
            </details>
          </Card>
        </>
      )}

      <SnapshotLedger
        snapshots={snapshots}
        loading={snapshotLoading}
        createdByMe={catalogue?.role === "admin" || catalogue?.role === "pm" || catalogue?.role === "platform_admin"}
        onRefresh={() => void loadSnapshots()}
        onOpen={(snapshot) => void openSnapshot(snapshot)}
        onRevoke={revokeSnapshot}
        onExport={(snapshot, format) => void exportSnapshot(snapshot, format)}
        error={snapshotError}
      />

      {catalogue && !catalogue.identities_visible && (
        <Card title="Why some names are missing" testId="report-identity-note">
          <p className="kpi-meta">
            Reviewer and translator names are shown only to organisation managers. A quality report is a
            judgement about a colleague; a report you receive is scoped to your own documents instead, and
            reports the figures without attributing them to people.
          </p>
        </Card>
      )}
    </div>
  );
};

export default ReportingWorkspaceView;
