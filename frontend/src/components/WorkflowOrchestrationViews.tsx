import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  ArrowLeft,
  ArrowRight,
  CalendarClock,
  CheckCircle2,
  Circle,
  Clock,
  Copy,
  FileStack,
  GitBranch,
  Layers,
  Pause,
  Play,
  Plus,
  RefreshCw,
  ShieldCheck,
  SkipForward,
  UserCheck,
  XCircle,
} from "lucide-react";
import { api } from "../api/client";
import { useRouter } from "../router";
import {
  formatBusinessMinutes,
  severityBadgeClass,
  severityLabel,
  slaModeLabel,
} from "./SlaGovernanceViews";
import { ApiClientError } from "../types/cat";
import type {
  WorkflowDashboardResponse,
  WorkflowEligibleAssignee,
  WorkflowExecutionDto,
  WorkflowHistoryEntry,
  WorkflowHistoryResponse,
  WorkflowInstanceDto,
  WorkflowMyTasksResponse,
  WorkflowProjectResponse,
  SlaEvaluationDto,
  WorkflowSlaPolicyDto,
  WorkflowSlaState,
  WorkflowStageDefinitionDto,
  WorkflowTemplateDetailResponse,
  WorkflowTemplateSummary,
  WorkflowTemplateVersionSummary,
  WorkflowTransitionAction,
} from "../types/cat";

/* ── Presentation helpers (exported for tests) ─────────────────────────────── */

export function formatDuration(seconds: number | null | undefined): string {
  const total = Math.max(0, Math.round(Number(seconds || 0)));
  if (total < 60) return `${total}s`;
  const minutes = Math.floor(total / 60);
  if (minutes < 60) return `${minutes}m`;
  const hours = Math.floor(minutes / 60);
  const restMinutes = minutes % 60;
  if (hours < 24) return restMinutes ? `${hours}h ${restMinutes}m` : `${hours}h`;
  const days = Math.floor(hours / 24);
  const restHours = hours % 24;
  return restHours ? `${days}d ${restHours}h` : `${days}d`;
}

export function formatSlaTarget(minutes: number | null | undefined): string {
  if (minutes === null || minutes === undefined) return "No target";
  if (minutes < 60) return `${minutes} min`;
  if (minutes < 60 * 24) {
    const hours = minutes / 60;
    return Number.isInteger(hours) ? `${hours} h` : `${hours.toFixed(1)} h`;
  }
  const days = minutes / (60 * 24);
  return Number.isInteger(days) ? `${days} d` : `${days.toFixed(1)} d`;
}

export function slaLabel(state: WorkflowSlaState | string | undefined): string {
  switch (state) {
    case "on_track":
      return "On track";
    case "warning":
      return "Due soon";
    case "overdue":
      return "Overdue";
    case "met":
      return "Met";
    case "missed":
      return "Missed";
    default:
      return "No SLA";
  }
}

export function slaBadgeClass(state: WorkflowSlaState | string | undefined): string {
  switch (state) {
    case "on_track":
      return "badge badge-success";
    case "met":
      return "badge badge-success";
    case "warning":
      return "badge badge-warning";
    case "overdue":
      return "badge badge-danger";
    case "missed":
      return "badge badge-danger";
    default:
      return "badge";
  }
}

export function workflowStatusLabel(status: string | undefined): string {
  switch (status) {
    case "active":
      return "Active";
    case "paused":
      return "Paused";
    case "blocked":
      return "Blocked";
    case "completed":
      return "Completed";
    case "cancelled":
      return "Cancelled";
    case "not_started":
      return "Not started";
    case "skipped":
      return "Skipped";
    case "returned":
      return "Returned for rework";
    default:
      return status ? status.replace(/_/g, " ") : "—";
  }
}

export function workflowStatusBadgeClass(status: string | undefined): string {
  switch (status) {
    case "completed":
      return "badge badge-success";
    case "active":
      return "badge badge-blue";
    case "paused":
      return "badge badge-warning";
    case "blocked":
      return "badge badge-danger";
    case "cancelled":
      return "badge badge-navy";
    case "returned":
      return "badge badge-warning";
    default:
      return "badge";
  }
}

export function transitionLabel(action: string): string {
  switch (action) {
    case "advance":
      return "Stage completed";
    case "return":
      return "Returned for rework";
    case "skip":
      return "Stage skipped";
    case "pause":
      return "Workflow paused";
    case "resume":
      return "Workflow resumed";
    case "block":
      return "Workflow blocked";
    case "cancel":
      return "Workflow cancelled";
    case "assign":
      return "Stage assigned";
    case "reassign":
      return "Stage reassigned";
    case "unassign":
      return "Stage unassigned";
    case "sod_override":
      return "Independence override";
    case "sla_override":
      return "Due-date override";
    default:
      return action.replace(/_/g, " ");
  }
}

function describeError(err: unknown): string {
  if (err instanceof ApiClientError) {
    const message = err.message;
    const diagnostics = err.details || {};
    const problems = diagnostics.problems;
    if (Array.isArray(problems) && problems.length) {
      return `${message} — ${problems.join("; ")}`;
    }
    const reasons = diagnostics.reasons;
    if (Array.isArray(reasons) && reasons.length) {
      return `${message} — ${reasons.join(" ")}`;
    }
    return message;
  }
  return err instanceof Error ? err.message : "The request failed.";
}

function isConcurrencyConflict(err: unknown): boolean {
  return err instanceof ApiClientError && err.errorCode === "WORKFLOW_CONCURRENCY_CONFLICT";
}

/* ── Operations dashboard ──────────────────────────────────────────────────── */

const SCOPES: Array<{ value: string; label: string }> = [
  { value: "all", label: "All live" },
  { value: "unassigned", label: "Unassigned" },
  { value: "overdue", label: "Overdue" },
  { value: "warning", label: "Due soon" },
  { value: "blocked", label: "Blocked" },
  { value: "paused", label: "Paused" },
  { value: "mine", label: "Assigned to me" },
];

export const WorkflowOperationsView: React.FC<{ currentRole?: string }> = () => {
  const { navigate } = useRouter();
  const [scope, setScope] = useState("all");
  const [page, setPage] = useState(1);
  const [data, setData] = useState<WorkflowDashboardResponse | null>(null);
  const [myTasks, setMyTasks] = useState<WorkflowMyTasksResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [dashboard, tasks] = await Promise.all([
        api.getWorkflowDashboard({ scope, page, page_size: 25 }),
        api.getMyWorkflowTasks({ page_size: 10 }),
      ]);
      setData(dashboard);
      setMyTasks(tasks);
    } catch (err) {
      setError(describeError(err));
    } finally {
      setLoading(false);
    }
  }, [scope, page]);

  useEffect(() => {
    void load();
  }, [load]);

  const kpis = data?.kpis;

  return (
    <div className="page-container">
      <div className="page-header">
        <div>
          <h1 className="page-title">Workflow Operations</h1>
          <p className="page-subtitle">
            Live production processes, stage queues, deadlines and workload. SLA states are
            calculated when this page loads — no background escalation is implied.
          </p>
        </div>
        <div className="page-actions">
          <button type="button" className="btn" onClick={() => navigate("/workflows/templates")}>
            <FileStack size={16} aria-hidden="true" /> Process templates
          </button>
          <button type="button" className="btn" onClick={() => void load()} disabled={loading}>
            <RefreshCw size={16} aria-hidden="true" /> Refresh
          </button>
        </div>
      </div>

      {error && (
        <div className="banner banner-error" role="alert">
          {error}
        </div>
      )}

      <div className="kpi-grid">
        <div className="kpi-card">
          <div className="kpi-label">Live workflows</div>
          <div className="kpi-value">{kpis ? kpis.live_instance_count : "—"}</div>
          <div className="kpi-meta">{kpis ? `${kpis.active_count} active` : "Loading"}</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Overdue stages</div>
          <div className="kpi-value">{kpis ? kpis.overdue_count : "—"}</div>
          <div className="kpi-meta">{kpis ? `${kpis.warning_count} due soon` : "Loading"}</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Unassigned</div>
          <div className="kpi-value">{kpis ? kpis.unassigned_count : "—"}</div>
          <div className="kpi-meta">Stages with no named owner</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Blocked</div>
          <div className="kpi-value">{kpis ? kpis.blocked_count : "—"}</div>
          <div className="kpi-meta">{kpis ? `${kpis.paused_count} paused` : "Loading"}</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Rework returns</div>
          <div className="kpi-value">{kpis ? kpis.rework_total : "—"}</div>
          <div className="kpi-meta">Times work was sent back</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Business-hours stages</div>
          <div className="kpi-value">{kpis ? (kpis.business_hours_sla_count ?? 0) : "—"}</div>
          <div className="kpi-meta">
            {kpis
              ? `${kpis.wall_clock_sla_count ?? 0} measured in wall-clock time`
              : "Loading"}
          </div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Open escalations</div>
          <div className="kpi-value">{kpis ? (kpis.escalations_open ?? 0) : "—"}</div>
          <div className="kpi-meta">
            {kpis ? `${kpis.escalations_unacknowledged ?? 0} unacknowledged` : "Loading"}
          </div>
        </div>
      </div>

      {data?.sla && (
        <div className="card" data-testid="sla-operations-summary">
          <div className="card-header">
            <h2 className="card-title">SLA escalation and scheduler status</h2>
            <div className="page-actions">
              <button type="button" className="btn btn-xs" onClick={() => navigate("/workflows/escalations")}>
                Escalation console
              </button>
              <button
                type="button"
                className="btn btn-xs"
                onClick={() => navigate("/workflows/calendars")}
              >
                Business calendars
              </button>
            </div>
          </div>
          <div className="card-body">
            <div className="kpi-grid">
              <div className="kpi-card">
                <div className="kpi-label">Open escalations</div>
                <div className="kpi-value">{data.sla.escalations_open}</div>
                <div className="kpi-meta">
                  {data.sla.escalations_unacknowledged} not yet acknowledged
                </div>
              </div>
              <div className="kpi-card">
                <div className="kpi-label">Highest severity</div>
                <div className="kpi-value">
                  {data.sla.severity_ceiling ? (
                    <span className={severityBadgeClass(data.sla.severity_ceiling)}>
                      {severityLabel(data.sla.severity_ceiling)}
                    </span>
                  ) : (
                    "None open"
                  )}
                </div>
                <div className="kpi-meta">Across all live stages</div>
              </div>
              <div className="kpi-card">
                <div className="kpi-label">Scheduler last run</div>
                <div className="kpi-value">
                  {data.sla.scheduler.has_ever_run
                    ? data.sla.scheduler.last_run_status === "succeeded"
                      ? "Succeeded"
                      : data.sla.scheduler.last_run_status
                    : "Never run"}
                </div>
                <div className="kpi-meta">
                  {data.sla.scheduler.last_run_at
                    ? new Date(data.sla.scheduler.last_run_at).toLocaleString()
                    : "No invocation recorded"}
                </div>
              </div>
              <div className="kpi-card">
                <div className="kpi-label">Scheduler</div>
                <div className="kpi-value">
                  {data.sla.scheduler.provided_by_platform ? "Platform" : "External"}
                </div>
                <div className="kpi-meta">
                  {data.sla.scheduler.stalled
                    ? "Stages are due but no recent run — escalations are not being raised"
                    : "Invoked with the run-once command"}
                </div>
              </div>
            </div>
            {(!data.sla.scheduler.has_ever_run || data.sla.scheduler.stalled) && (
              <div className="banner banner-warning" role="status">
                {data.sla.scheduler.stalled
                  ? "Stages have reached their warning or due threshold but the SLA worker has no recent successful run. Nothing has been escalated yet."
                  : "The SLA worker has never run for this organisation. Deadlines are evaluated when pages load, but no escalation notification has been sent."}{" "}
                Run <code>{data.sla.scheduler.invocation}</code> on a schedule to enable escalation.
              </div>
            )}
            {Object.keys(data.sla.escalations_by_severity).length > 0 && (
              <ul className="stacked-list">
                {Object.entries(data.sla.escalations_by_severity)
                  .sort((a, b) => b[1] - a[1])
                  .map(([severity, count]) => (
                    <li key={severity}>
                      <span className={severityBadgeClass(severity)}>{severityLabel(severity)}</span>
                      <span>
                        {count} open escalation{count === 1 ? "" : "s"}
                      </span>
                    </li>
                  ))}
              </ul>
            )}
            <ul className="stacked-list">
              {data.sla.limitations.map((limitation) => (
                <li key={limitation}>
                  <span>{limitation}</span>
                </li>
              ))}
            </ul>
          </div>
        </div>
      )}

      <div className="card">
        <div className="card-header">
          <h2 className="card-title">Live stages</h2>
          <div className="page-actions" role="group" aria-label="Workflow scope filters">
            {SCOPES.map((option) => (
              <button
                key={option.value}
                type="button"
                className={`btn btn-xs${scope === option.value ? " btn-primary" : ""}`}
                aria-pressed={scope === option.value}
                onClick={() => {
                  setScope(option.value);
                  setPage(1);
                }}
              >
                {option.label}
              </button>
            ))}
          </div>
        </div>
        <div className="card-body">
          {data && data.items.length === 0 && (
            <p className="empty-state">
              No live workflow stages match this filter. Start one from a project&rsquo;s workflow
              configuration.
            </p>
          )}
          {data && data.items.length > 0 && (
            <div className="data-table-wrap">
              <table className="data-table">
                <caption className="sr-only">Live workflow stages</caption>
                <thead>
                  <tr>
                    <th scope="col">Project</th>
                    <th scope="col">Stage</th>
                    <th scope="col">Status</th>
                    <th scope="col">Assignee</th>
                    <th scope="col">Deadline</th>
                    <th scope="col">Elapsed</th>
                    <th scope="col">Rework</th>
                    <th scope="col">Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {data.items.map((item) => (
                    <tr key={item.instance_id}>
                      <td>
                        <button
                          type="button"
                          className="link-button"
                          onClick={() => navigate(`/workflows/instances/${item.instance_id}`)}
                        >
                          {item.project_name || item.project_id.slice(0, 8)}
                        </button>
                        <div className="kpi-meta">
                          {item.template_name} v{item.template_version_number}
                        </div>
                      </td>
                      <td>
                        {item.stage_name}
                        <div className="kpi-meta">{item.stage_key}</div>
                      </td>
                      <td>
                        <span className={workflowStatusBadgeClass(item.status)}>
                          {workflowStatusLabel(item.status)}
                        </span>
                        {item.status === "blocked" && item.blocked_reason && (
                          <div className="kpi-meta">{item.blocked_reason}</div>
                        )}
                        {item.status === "paused" && item.paused_reason && (
                          <div className="kpi-meta">{item.paused_reason}</div>
                        )}
                      </td>
                      <td>
                        {item.is_unassigned ? (
                          <span className="badge badge-warning">Unassigned</span>
                        ) : (
                          item.assignee_name || "—"
                        )}
                      </td>
                      <td>
                        <span className={slaBadgeClass(item.sla_state)}>
                          {slaLabel(item.sla_state)}
                        </span>
                        <div className="kpi-meta">
                          {item.due_at
                            ? `${new Date(item.due_at).toLocaleString()}${
                                item.sla_timezone ? ` (${item.sla_timezone})` : ""
                              }`
                            : "—"}
                        </div>
                        <div className="kpi-meta">
                          {slaModeLabel(item.sla_mode)}
                          {item.sla_mode === "business_hours" &&
                          item.sla_remaining_business_minutes !== null &&
                          item.sla_remaining_business_minutes !== undefined
                            ? ` · ${formatBusinessMinutes(
                                item.sla_remaining_business_minutes
                              )} remaining`
                            : ""}
                        </div>
                      </td>
                      <td>{formatDuration(item.elapsed_seconds)}</td>
                      <td>{item.rework_count}</td>
                      <td>
                        <button
                          type="button"
                          className="btn btn-xs"
                          onClick={() => navigate(`/workflows/instances/${item.instance_id}`)}
                        >
                          Open
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {data && (
            <div className="pagination-bar">
              <span className="kpi-meta">
                Page {data.pagination.page} of {Math.max(1, data.pagination.total_pages)} ·{" "}
                {data.pagination.total} matching stage(s)
              </span>
              <div className="page-actions">
                <button
                  type="button"
                  className="btn btn-xs"
                  onClick={() => setPage((p) => Math.max(1, p - 1))}
                  disabled={data.pagination.page <= 1}
                >
                  <ArrowLeft size={14} aria-hidden="true" /> Previous
                </button>
                <button
                  type="button"
                  className="btn btn-xs"
                  onClick={() => setPage((p) => p + 1)}
                  disabled={data.pagination.page >= data.pagination.total_pages}
                >
                  Next <ArrowRight size={14} aria-hidden="true" />
                </button>
              </div>
            </div>
          )}
          {data?.truncated && (
            <div className="banner banner-warning">
              This organisation has more live workflows than one dashboard pass evaluates; the most
              recently updated are shown. Narrow the filters to see the rest.
            </div>
          )}
        </div>
      </div>

      <div className="two-column-grid">
        <div className="card">
          <div className="card-header">
            <h2 className="card-title">My workflow tasks</h2>
          </div>
          <div className="card-body">
            {myTasks && myTasks.items.length === 0 && (
              <p className="empty-state">No workflow stage is currently assigned to you.</p>
            )}
            <ul className="stacked-list">
              {myTasks?.items.map((task) => (
                <li key={`${task.instance_id}-${task.stage_key}`}>
                  <div>
                    <strong>{task.stage_name}</strong>
                    <div className="kpi-meta">
                      {task.project_name} · {workflowStatusLabel(task.instance_status)}
                    </div>
                  </div>
                  <div className="page-actions">
                    <span className={slaBadgeClass(task.sla_state)}>
                      {slaLabel(task.sla_state)}
                    </span>
                    <button
                      type="button"
                      className="btn btn-xs"
                      onClick={() => navigate(`/workflows/instances/${task.instance_id}`)}
                    >
                      Open
                    </button>
                  </div>
                </li>
              ))}
            </ul>
          </div>
        </div>

        <div className="card">
          <div className="card-header">
            <h2 className="card-title">Workload by assignee</h2>
          </div>
          <div className="card-body">
            {data && data.workload.length === 0 && (
              <p className="empty-state">No assigned stages in the current filter.</p>
            )}
            <ul className="stacked-list">
              {data?.workload.map((bucket) => (
                <li key={bucket.assignee_id || "unassigned"}>
                  <div>
                    <strong>{bucket.assignee_name}</strong>
                    <div className="kpi-meta">
                      {bucket.active_count} stage(s) · {bucket.overdue_count} overdue ·{" "}
                      {bucket.warning_count} due soon
                    </div>
                  </div>
                </li>
              ))}
            </ul>
            <p className="kpi-meta">
              Counts only. This view deliberately does not rank people by output or speed.
            </p>
          </div>
        </div>
      </div>

      <div className="card">
        <div className="card-header">
          <h2 className="card-title">
            Stage throughput (last {data?.throughput_window_days ?? 90} days)
          </h2>
        </div>
        <div className="card-body">
          {data && data.stage_throughput.length === 0 && (
            <p className="empty-state">No stage has completed in the reporting window yet.</p>
          )}
          {data && data.stage_throughput.length > 0 && (
            <div className="data-table-wrap">
              <table className="data-table">
                <caption className="sr-only">Stage throughput</caption>
                <thead>
                  <tr>
                    <th scope="col">Stage</th>
                    <th scope="col">Completed</th>
                    <th scope="col">Average elapsed</th>
                    <th scope="col">Missed SLA</th>
                  </tr>
                </thead>
                <tbody>
                  {data.stage_throughput.map((row) => (
                    <tr key={row.stage_key}>
                      <td>{row.stage_key}</td>
                      <td>{row.completed_count}</td>
                      <td>{formatDuration(row.average_elapsed_seconds)}</td>
                      <td>{row.missed_count}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {data?.limitations.map((limitation) => (
            <p key={limitation} className="kpi-meta">
              <AlertTriangle size={12} aria-hidden="true" /> {limitation}
            </p>
          ))}
        </div>
      </div>
    </div>
  );
};

/* ── Template management ───────────────────────────────────────────────────── */

export const WorkflowTemplatesView: React.FC<{ currentRole?: string }> = ({ currentRole }) => {
  const [templates, setTemplates] = useState<WorkflowTemplateSummary[] | null>(null);
  const [includeArchived, setIncludeArchived] = useState(false);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [detail, setDetail] = useState<WorkflowTemplateDetailResponse | null>(null);
  const [slaPolicies, setSlaPolicies] = useState<WorkflowSlaPolicyDto[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [key, setKey] = useState("");
  const [name, setName] = useState("");
  const [useStarter, setUseStarter] = useState(true);
  const [publishNow, setPublishNow] = useState(true);
  const canManage = ["platform_admin", "admin", "pm"].includes(currentRole || "");

  const loadTemplates = useCallback(async () => {
    try {
      const res = await api.listWorkflowTemplates({
        include_archived: includeArchived,
        page_size: 100,
      });
      setTemplates(res.items);
      if (!selectedId && res.items.length) {
        setSelectedId(res.items[0].id);
      }
    } catch (err) {
      setError(describeError(err));
    }
  }, [includeArchived, selectedId]);

  const loadDetail = useCallback(async (templateId: string) => {
    try {
      setDetail(await api.getWorkflowTemplate(templateId));
    } catch (err) {
      setError(describeError(err));
      setDetail(null);
    }
  }, []);

  useEffect(() => {
    void loadTemplates();
  }, [loadTemplates]);

  useEffect(() => {
    if (selectedId) void loadDetail(selectedId);
  }, [selectedId, loadDetail]);

  useEffect(() => {
    api
      .listWorkflowSlaPolicies()
      .then((res) => setSlaPolicies(res.items))
      .catch(() => setSlaPolicies([]));
  }, []);

  const selectedVersion = useMemo(() => {
    if (!detail) return null;
    const versions = detail.versions ?? [];
    return (
      versions.find((v) => v.status === "draft") ||
      versions.find((v) => v.status === "published") ||
      versions[0] ||
      null
    );
  }, [detail]);

  const run = async (action: () => Promise<unknown>, success: string) => {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await action();
      setNotice(success);
      await loadTemplates();
      if (selectedId) await loadDetail(selectedId);
    } catch (err) {
      setError(describeError(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="page-container">
      <div className="page-header">
        <div>
          <h1 className="page-title">Process Templates</h1>
          <p className="page-subtitle">
            Versioned production processes. A published version is immutable: projects that started
            on it keep running it, and a change always creates a new draft.
          </p>
        </div>
      </div>

      {error && (
        <div className="banner banner-error" role="alert">
          {error}
        </div>
      )}
      {notice && (
        <div className="banner banner-success" role="status">
          {notice}
        </div>
      )}

      {canManage && (
        <div className="card">
          <div className="card-header">
            <h2 className="card-title">Create a template</h2>
          </div>
          <div className="card-body">
            <div className="form-grid">
              <label className="field-label" htmlFor="wf-template-key">
                Key
                <input
                  id="wf-template-key"
                  className="input"
                  value={key}
                  onChange={(e) => setKey(e.target.value)}
                  placeholder="legal-review-2026"
                  pattern="[a-z0-9_-]+"
                />
              </label>
              <label className="field-label" htmlFor="wf-template-name">
                Name
                <input
                  id="wf-template-name"
                  className="input"
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder="Legal review process"
                />
              </label>
              <label className="field-label" htmlFor="wf-template-starter">
                Starting point
                <select
                  id="wf-template-starter"
                  className="select"
                  value={useStarter ? "starter" : "single"}
                  onChange={(e) => setUseStarter(e.target.value === "starter")}
                >
                  <option value="starter">Standard six-stage production</option>
                  <option value="single">Single manual stage</option>
                </select>
              </label>
              <label className="field-label" htmlFor="wf-template-publish">
                Publish immediately
                <select
                  id="wf-template-publish"
                  className="select"
                  value={publishNow ? "yes" : "no"}
                  onChange={(e) => setPublishNow(e.target.value === "yes")}
                >
                  <option value="yes">Yes — publish version 1</option>
                  <option value="no">No — keep version 1 as a draft</option>
                </select>
              </label>
            </div>
            <button
              type="button"
              className="btn btn-primary"
              disabled={busy || !key.trim() || !name.trim()}
              onClick={() =>
                void run(async () => {
                  const payload = useStarter
                    ? { use_starter_template: true }
                    : {
                        stages: [
                          {
                            stage_key: "preparation",
                            display_name: "Preparation",
                            stage_type: "preparation" as const,
                            sequence: 1,
                            responsible_roles: ["pm", "admin"],
                          },
                        ],
                      };
                  const res = await api.createWorkflowTemplate({
                    template_key: key.trim(),
                    name: name.trim(),
                    publish: publishNow,
                    ...payload,
                  });
                  setSelectedId(res.template.id);
                  setKey("");
                  setName("");
                }, "Template created.")
              }
            >
              <Plus size={16} aria-hidden="true" /> Create template
            </button>
          </div>
        </div>
      )}

      <div className="two-column-grid">
        <div className="card">
          <div className="card-header">
            <h2 className="card-title">Templates</h2>
            <label className="kpi-meta" htmlFor="wf-include-archived">
              <input
                id="wf-include-archived"
                type="checkbox"
                checked={includeArchived}
                onChange={(e) => setIncludeArchived(e.target.checked)}
              />{" "}
              Include archived
            </label>
          </div>
          <div className="card-body">
            {templates && templates.length === 0 && (
              <p className="empty-state">No templates yet. Create one above to get started.</p>
            )}
            <ul className="stacked-list">
              {templates?.map((template) => (
                <li key={template.id}>
                  <div>
                    <button
                      type="button"
                      className="link-button"
                      aria-current={selectedId === template.id}
                      onClick={() => setSelectedId(template.id)}
                    >
                      {template.name}
                    </button>
                    <div className="kpi-meta">
                      {template.template_key} · {template.published_version_count} published ·{" "}
                      {template.live_instance_count} live
                    </div>
                  </div>
                  <div className="page-actions">
                    {template.is_default && <span className="badge badge-blue">Default</span>}
                    <span
                      className={
                        template.state === "archived" ? "badge badge-navy" : "badge badge-success"
                      }
                    >
                      {template.state}
                    </span>
                  </div>
                </li>
              ))}
            </ul>
          </div>
        </div>

        <div className="card">
          <div className="card-header">
            <h2 className="card-title">Definition</h2>
            {detail && (
              <div className="page-actions">
                {canManage && detail.template.state === "active" && (
                  <>
                    <button
                      type="button"
                      className="btn btn-xs"
                      disabled={busy}
                      onClick={() =>
                        void run(
                          () =>
                            api.updateWorkflowTemplate(detail.template.id, {
                              is_default: !detail.template.is_default,
                            }),
                          detail.template.is_default
                            ? "Default template cleared."
                            : "Default template updated."
                        )
                      }
                    >
                      <ShieldCheck size={14} aria-hidden="true" />
                      {detail.template.is_default ? "Clear default" : "Make default"}
                    </button>
                    <button
                      type="button"
                      className="btn btn-xs"
                      disabled={busy}
                      onClick={() =>
                        void run(
                          () =>
                            api.duplicateWorkflowTemplate(detail.template.id, {
                              template_key: `${detail.template.template_key}-copy-${Date.now()
                                .toString()
                                .slice(-5)}`,
                              name: `${detail.template.name} (copy)`,
                            }),
                          "Template duplicated as a new draft."
                        )
                      }
                    >
                      <Copy size={14} aria-hidden="true" /> Duplicate
                    </button>
                  </>
                )}
                {canManage && detail.template.state === "active" && (
                  <button
                    type="button"
                    className="btn btn-xs btn-danger"
                    disabled={busy}
                    onClick={() =>
                      void run(
                        () =>
                          api.setWorkflowTemplateState(detail.template.id, {
                            archived: true,
                            reason: "Archived from the process template screen",
                          }),
                        "Template archived."
                      )
                    }
                  >
                    <XCircle size={14} aria-hidden="true" /> Archive
                  </button>
                )}
              </div>
            )}
          </div>
          <div className="card-body">
            {!detail && <p className="empty-state">Select a template to inspect its stages.</p>}
            {detail && (
              <>
                <p className="kpi-meta">{detail.template.description || "No description."}</p>
                <div className="data-table-wrap">
                  <table className="data-table">
                    <caption className="sr-only">Template versions</caption>
                    <thead>
                      <tr>
                        <th scope="col">Version</th>
                        <th scope="col">Status</th>
                        <th scope="col">Stages</th>
                        <th scope="col">Published</th>
                        <th scope="col">Digest</th>
                      </tr>
                    </thead>
                    <tbody>
                      {detail.versions.map((version) => (
                        <tr key={version.id}>
                          <td>v{version.version_number}</td>
                          <td>
                            <span
                              className={
                                version.status === "published"
                                  ? "badge badge-success"
                                  : version.status === "draft"
                                    ? "badge badge-warning"
                                    : "badge badge-navy"
                              }
                            >
                              {version.status}
                            </span>
                          </td>
                          <td>{version.stage_count}</td>
                          <td>
                            {version.published_at
                              ? new Date(version.published_at).toLocaleString()
                              : "—"}
                          </td>
                          <td>
                            <code title={version.definition_sha256}>
                              {version.definition_sha256.slice(0, 12)}…
                            </code>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>

                {selectedVersion && (
                  <VersionEditor
                    version={selectedVersion}
                    canManage={canManage}
                    busy={busy}
                    onPublish={async () => {
                      await run(
                        () => api.publishWorkflowVersion(selectedVersion.id, "Published"),
                        "Version published."
                      );
                    }}
                    onNewDraft={async () => {
                      await run(
                        () =>
                          api.createWorkflowVersion(detail.template.id, {
                            change_note: "New draft from the current definition",
                          }),
                        "Draft version created."
                      );
                    }}
                  />
                )}

                {slaPolicies.length > 0 && (
                  <p className="kpi-meta">
                    Shared SLA targets available for authoring:{" "}
                    {slaPolicies.map((p) => `${p.name} (${formatSlaTarget(p.target_minutes)})`).join(", ")}
                    . A published stage keeps the target it was authored with.
                  </p>
                )}
              </>
            )}
          </div>
        </div>
      </div>
    </div>
  );
};

const VersionEditor: React.FC<{
  version: WorkflowTemplateVersionSummary;
  canManage: boolean;
  busy: boolean;
  onPublish: () => Promise<void>;
  onNewDraft: () => Promise<void>;
}> = ({ version, canManage, busy, onPublish, onNewDraft }) => (
  <div className="card-body">
    <h3 className="card-title">
      Version {version.version_number} stages ({version.stage_count})
    </h3>
    {version.validation_problems.length > 0 && (
      <div className="banner banner-error" role="alert">
        <ul>
          {version.validation_problems.map((problem) => (
            <li key={problem}>{problem}</li>
          ))}
        </ul>
      </div>
    )}
    <ol className="stacked-list">
      {(version.definition || []).map((stage) => (
        <li key={stage.stage_key}>
          <div>
            <strong>
              {stage.sequence}. {stage.display_name}
            </strong>
            <div className="kpi-meta">
              {stage.stage_type} · roles: {stage.responsible_roles.join(", ") || "—"} ·{" "}
              {stage.completion_criteria_label || stage.completion_criteria} ·{" "}
              SLA {formatSlaTarget(stage.sla_target_minutes)}
              {stage.rework_target_key ? ` · rework → ${stage.rework_target_key}` : ""}
              {stage.allow_skip ? " · skippable" : ""}
            </div>
          </div>
          <span className="badge">{stage.stage_key}</span>
        </li>
      ))}
    </ol>
    {canManage && version.status === "draft" && (
      <button type="button" className="btn btn-primary" disabled={busy} onClick={() => void onPublish()}>
        <CheckCircle2 size={16} aria-hidden="true" /> Publish version {version.version_number}
      </button>
    )}
    {canManage && version.status === "published" && (
      <button type="button" className="btn" disabled={busy} onClick={() => void onNewDraft()}>
        <Plus size={16} aria-hidden="true" /> Create next draft
      </button>
    )}
  </div>
);

/**
 * Pause credit shown next to the stage SLA. Business-hours stages only credit the working-time overlap
 * of a pause, so the raw wall-clock "paused" figure would overstate the extension — this renders the
 * credit the evaluation actually applied, including an ongoing (not yet resumed) pause.
 */
export const PauseCreditMeta: React.FC<{ explanation?: SlaEvaluationDto | null }> = ({
  explanation,
}) => {
  const credit = explanation?.pause_credit;
  if (!credit || (!credit.is_paused && credit.credited_seconds <= 0)) {
    return null;
  }
  const mode = credit.mode === "business_seconds" ? "working" : "wall-clock";
  const ongoing = credit.is_paused
    ? ` · paused now (${formatDuration(
        credit.mode === "business_seconds"
          ? credit.ongoing_business_seconds
          : credit.ongoing_wall_clock_seconds
      )} so far)`
    : "";
  return (
    <div className="kpi-meta">
      Pause credit {formatDuration(credit.credited_seconds)} {mode} time{ongoing}
    </div>
  );
};

/* ── Project workflow configuration ────────────────────────────────────────── */

export const ProjectWorkflowView: React.FC<{
  projectId: string;
  currentRole?: string;
}> = ({ projectId, currentRole }) => {
  const { navigate } = useRouter();
  const [data, setData] = useState<WorkflowProjectResponse | null>(null);
  const [templates, setTemplates] = useState<WorkflowTemplateSummary[]>([]);
  const [versionOptions, setVersionOptions] = useState<WorkflowTemplateVersionSummary[]>([]);
  const [versionId, setVersionId] = useState("");
  const [startNow, setStartNow] = useState(true);
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const canManage = ["platform_admin", "admin", "pm"].includes(currentRole || "");

  const load = useCallback(async () => {
    try {
      setData(await api.getProjectWorkflow(projectId));
    } catch (err) {
      setError(describeError(err));
    }
  }, [projectId]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    api
      .listWorkflowTemplates({ page_size: 100 })
      .then((res) => setTemplates(res.items.filter((t) => t.state === "active")))
      .catch(() => setTemplates([]));
  }, []);

  const loadVersions = useCallback(async (templateId: string) => {
    if (!templateId) {
      setVersionOptions([]);
      setVersionId("");
      return;
    }
    try {
      const detail = await api.getWorkflowTemplate(templateId);
      const published = detail.versions.filter((v) => v.status === "published");
      setVersionOptions(published);
      setVersionId(published[0]?.id || "");
    } catch (err) {
      setError(describeError(err));
    }
  }, []);

  const configure = async () => {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await api.configureProjectWorkflow(projectId, {
        template_version_id: versionId,
        start: startNow,
        reason,
      });
      setNotice("Workflow configured.");
      await load();
    } catch (err) {
      setError(describeError(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="page-container">
      <div className="page-header">
        <div>
          <h1 className="page-title">Project workflow</h1>
          <p className="page-subtitle">
            {data ? data.project_name : "Loading project…"} — the process, stage ownership and
            deadlines this project runs under.
          </p>
        </div>
        <div className="page-actions">
          <button type="button" className="btn" onClick={() => navigate(`/projects/${projectId}`)}>
            <ArrowLeft size={16} aria-hidden="true" /> Back to project
          </button>
          <button
            type="button"
            className="btn"
            onClick={() => navigate("/workflows")}
          >
            <GitBranch size={16} aria-hidden="true" /> All workflows
          </button>
        </div>
      </div>

      {error && (
        <div className="banner banner-error" role="alert">
          {error}
        </div>
      )}
      {notice && (
        <div className="banner banner-success" role="status">
          {notice}
        </div>
      )}

      {data && data.live_instance && (
        <div className="card">
          <div className="card-header">
            <h2 className="card-title">Live run</h2>
            <button
              type="button"
              className="btn btn-xs btn-primary"
              onClick={() => navigate(`/workflows/instances/${data.live_instance?.id}`)}
            >
              Open workflow
            </button>
          </div>
          <div className="card-body">
            <p className="kpi-meta">
              {data.live_instance.template_name} v
              {data.live_instance.template_version_number} ·{" "}
              {workflowStatusLabel(data.live_instance.status)} · stage{" "}
              {data.live_instance.current_stage.display_name}
            </p>
          </div>
        </div>
      )}

      {canManage && !(data && data.live_instance) && (
        <div className="card">
          <div className="card-header">
            <h2 className="card-title">Start a workflow</h2>
          </div>
          <div className="card-body">
            <div className="form-grid">
              <label className="field-label" htmlFor="wf-project-template">
                Template
                <select
                  id="wf-project-template"
                  className="select"
                  defaultValue=""
                  onChange={(e) => void loadVersions(e.target.value)}
                >
                  <option value="">Select a template…</option>
                  {templates.map((template) => (
                    <option key={template.id} value={template.id}>
                      {template.name}
                    </option>
                  ))}
                </select>
              </label>
              <label className="field-label" htmlFor="wf-project-version">
                Published version
                <select
                  id="wf-project-version"
                  className="select"
                  value={versionId}
                  onChange={(e) => setVersionId(e.target.value)}
                >
                  <option value="">Select a published version…</option>
                  {versionOptions.map((version) => (
                    <option key={version.id} value={version.id}>
                      v{version.version_number} ({version.stage_count} stage
                      {version.stage_count === 1 ? "" : "s"})
                    </option>
                  ))}
                </select>
              </label>
              <label className="field-label" htmlFor="wf-project-start">
                Start
                <select
                  id="wf-project-start"
                  className="select"
                  value={startNow ? "now" : "paused"}
                  onChange={(e) => setStartNow(e.target.value === "now")}
                >
                  <option value="now">Start immediately</option>
                  <option value="paused">Create it paused</option>
                </select>
              </label>
              <label className="field-label" htmlFor="wf-project-reason">
                Note (optional)
                <input
                  id="wf-project-reason"
                  className="input"
                  value={reason}
                  onChange={(e) => setReason(e.target.value)}
                />
              </label>
            </div>
            <p className="kpi-meta">
              Only a published version can be executed: the definition is frozen and every stage
              keeps the SLA target it was authored with.
            </p>
            <button
              type="button"
              className="btn btn-primary"
              disabled={busy || !versionId}
              onClick={() => void configure()}
            >
              <Play size={16} aria-hidden="true" /> Configure workflow
            </button>
          </div>
        </div>
      )}

      <div className="card">
        <div className="card-header">
          <h2 className="card-title">Previous runs</h2>
        </div>
        <div className="card-body">
          {data && data.history.length === 0 && (
            <p className="empty-state">This project has no workflow history yet.</p>
          )}
          <ul className="stacked-list">
            {data?.history.map((run) => (
              <li key={run.id}>
                <div>
                  <button
                    type="button"
                    className="link-button"
                    onClick={() => navigate(`/workflows/instances/${run.id}`)}
                  >
                    v{run.template_version_number} · {workflowStatusLabel(run.status)}
                  </button>
                  <div className="kpi-meta">
                    Started {run.started_at ? new Date(run.started_at).toLocaleString() : "—"} ·
                    rework {run.rework_count}
                  </div>
                </div>
                <span className={workflowStatusBadgeClass(run.status)}>
                  {workflowStatusLabel(run.status)}
                </span>
              </li>
            ))}
          </ul>
        </div>
      </div>
    </div>
  );
};

/* ── Instance detail / stage progression ───────────────────────────────────── */

export const WorkflowInstanceView: React.FC<{
  instanceId: string;
  currentRole?: string;
}> = ({ instanceId, currentRole }) => {
  const { navigate } = useRouter();
  const [instance, setInstance] = useState<WorkflowInstanceDto | null>(null);
  const [history, setHistory] = useState<WorkflowHistoryResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [reason, setReason] = useState("");
  const [returnTarget, setReturnTarget] = useState("");
  const [overrideSod, setOverrideSod] = useState(false);
  const [overrideReason, setOverrideReason] = useState("");
  const [assigneeId, setAssigneeId] = useState("");
  const [assigneeOptions, setAssigneeOptions] = useState<WorkflowEligibleAssignee[]>([]);
  const [conflict, setConflict] = useState(false);
  const isManager = ["platform_admin", "admin", "pm"].includes(currentRole || "");

  const load = useCallback(async () => {
    try {
      const [detail, hist] = await Promise.all([
        api.getWorkflowInstance(instanceId),
        api.getWorkflowInstanceHistory(instanceId),
      ]);
      setInstance(detail);
      setHistory(hist);
      setConflict(false);
    } catch (err) {
      setError(describeError(err));
    }
  }, [instanceId]);

  useEffect(() => {
    void load();
  }, [load]);

  const currentStageRoles = instance?.current_stage.responsible_roles || [];
  useEffect(() => {
    if (!isManager) return;
    api
      .listWorkflowEligibleAssignees(currentStageRoles)
      .then((res) => setAssigneeOptions(res.items))
      .catch(() => setAssigneeOptions([]));
  }, [isManager, currentStageRoles]);

  const act = async (
    action: WorkflowTransitionAction,
    extra: Record<string, unknown> = {}
  ) => {
    if (!instance) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const updated = await api.transitionWorkflowInstance(instanceId, {
        action,
        expected_revision: instance.revision,
        reason,
        ...extra,
      } as Parameters<typeof api.transitionWorkflowInstance>[1]);
      setInstance(updated);
      setNotice(`${transitionLabel(action)}.`);
      setReason("");
      setOverrideSod(false);
      setOverrideReason("");
      setReturnTarget("");
      setHistory(await api.getWorkflowInstanceHistory(instanceId));
    } catch (err) {
      setConflict(isConcurrencyConflict(err));
      setError(describeError(err));
    } finally {
      setBusy(false);
    }
  };

  const assign = async () => {
    if (!instance) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const updated = await api.assignWorkflowStage(instanceId, {
        assignee_id: assigneeId || null,
        reason,
        // The revision the operator is looking at: a stale value is a 409, never a silent overwrite.
        expected_revision: instance.revision,
      });
      setInstance(updated);
      setNotice("Assignment updated.");
      setReason("");
      setHistory(await api.getWorkflowInstanceHistory(instanceId));
    } catch (err) {
      setConflict(isConcurrencyConflict(err));
      setError(describeError(err));
    } finally {
      setBusy(false);
    }
  };

  // The server decides whether a skip is permitted; the UI mirrors that decision so an operator is
  // never invited to attempt a skip that would trade away review, QA, approval or delivery evidence.
  const evidenceCriterion =
    instance?.current_stage.completion_criteria &&
    instance.current_stage.completion_criteria !== "manual";
  const skipBlocked = Boolean(
    instance &&
      instance.current_stage.allow_skip &&
      evidenceCriterion &&
      !instance.completion_gate.satisfied
  );
  const skipBlockedReason = skipBlocked
    ? "This stage's completion evidence is unmet, so it cannot be skipped. " +
      (instance?.completion_gate.reasons.join(" ") || "")
    : "";

  const terminal = instance
    ? ["completed", "cancelled"].includes(instance.status)
    : false;
  const canAct = !terminal && !["paused", "blocked"].includes(instance?.status || "");

  return (
    <div className="page-container">
      <div className="page-header">
        <div>
          <h1 className="page-title">
            {instance ? instance.project_name || "Workflow" : "Workflow"}
          </h1>
          <p className="page-subtitle">
            {instance
              ? `${instance.template_name} v${instance.template_version_number} · definition ${instance.definition_sha256.slice(0, 12)}…`
              : "Loading workflow…"}
          </p>
        </div>
        <div className="page-actions">
          {instance && (
            <button
              type="button"
              className="btn"
              onClick={() => navigate(`/projects/${instance.project_id}/workflow`)}
            >
              <ArrowLeft size={16} aria-hidden="true" /> Project workflow
            </button>
          )}
          <button type="button" className="btn" onClick={() => void load()} disabled={busy}>
            <RefreshCw size={16} aria-hidden="true" /> Reload
          </button>
        </div>
      </div>

      {error && (
        <div className="banner banner-error" role="alert">
          {error}
          {conflict && (
            <button type="button" className="btn btn-xs" onClick={() => void load()}>
              Load the latest state
            </button>
          )}
        </div>
      )}
      {notice && (
        <div className="banner banner-success" role="status">
          {notice}
        </div>
      )}

      {instance && (
        <>
          <div className="kpi-grid">
            <div className="kpi-card">
              <div className="kpi-label">Status</div>
              <div className="kpi-value">
                <span className={workflowStatusBadgeClass(instance.status)}>
                  {workflowStatusLabel(instance.status)}
                </span>
              </div>
              <div className="kpi-meta">Revision {instance.revision}</div>
            </div>
            <div className="kpi-card">
              <div className="kpi-label">Current stage</div>
              <div className="kpi-value">{instance.current_stage.display_name}</div>
              <div className="kpi-meta">
                {instance.current_stage.assignee_name || "Unassigned"}
              </div>
            </div>
            <div className="kpi-card">
              <div className="kpi-label">Stage SLA</div>
              <div className="kpi-value">
                <span className={slaBadgeClass(instance.current_stage.sla_state)}>
                  {slaLabel(instance.current_stage.sla_state)}
                </span>
              </div>
              <div className="kpi-meta">
                {instance.current_stage.due_at
                  ? `Due ${new Date(instance.current_stage.due_at).toLocaleString()}`
                  : "No deadline set"}
              </div>
              <PauseCreditMeta explanation={instance.current_stage.sla_explanation} />
            </div>
            <div className="kpi-card">
              <div className="kpi-label">Rework returns</div>
              <div className="kpi-value">{instance.rework_count}</div>
              <div className="kpi-meta">
                Paused {formatDuration(instance.paused_total_seconds)} in total
              </div>
            </div>
          </div>

          {(instance.blocked_reason || instance.paused_reason || instance.cancelled_reason) && (
            <div className="banner banner-warning" role="status">
              {instance.status === "blocked" && <>Blocked: {instance.blocked_reason}</>}
              {instance.status === "paused" && <>Paused: {instance.paused_reason}</>}
              {instance.status === "cancelled" && <>Cancelled: {instance.cancelled_reason}</>}
            </div>
          )}

          <div className="card">
            <div className="card-header">
              <h2 className="card-title">Stages</h2>
            </div>
            <div className="card-body">
              <ol className="workflow-stage-timeline">
                {instance.stages.map((stage) => {
                  const executions = instance.executions.filter(
                    (e) => e.stage_key === stage.stage_key
                  );
                  const latest = executions.length
                    ? executions[executions.length - 1]
                    : null;
                  const state = instance.completion_gate.criterion
                    ? stage.stage_key === instance.current_stage_key
                      ? latest?.status || "pending"
                      : latest?.status || "pending"
                    : latest?.status || "pending";
                  return (
                    <li key={stage.stage_key} data-testid={`stage-${stage.stage_key}`}>
                      <div>
                        <strong>
                          {stage.sequence}. {stage.display_name}{" "}
                          <span className={workflowStatusBadgeClass(state)}>
                            {workflowStatusLabel(state)}
                          </span>
                        </strong>
                        <div className="kpi-meta">
                          {stage.stage_type} ·{" "}
                          {stage.completion_criteria_label || stage.completion_criteria} · SLA{" "}
                          {formatSlaTarget(stage.sla_target_minutes)}
                          {latest?.assignee_name ? ` · ${latest.assignee_name}` : ""}
                          {executions.length > 1 ? ` · ${executions.length} attempts` : ""}
                        </div>
                        {latest?.return_reason && (
                          <div className="kpi-meta">Returned: {latest.return_reason}</div>
                        )}
                        {latest?.skip_reason && (
                          <div className="kpi-meta">Skipped: {latest.skip_reason}</div>
                        )}
                        {stage.stage_key === instance.current_stage_key &&
                          instance.completion_gate.reasons.length > 0 && (
                            <div className="kpi-meta" data-testid="completion-gate">
                              <AlertTriangle size={12} aria-hidden="true" />{" "}
                              {instance.completion_gate.reasons.join(" ")}
                            </div>
                          )}
                      </div>
                      {latest && (
                        <span className={slaBadgeClass(latest.sla_state)}>
                          {slaLabel(latest.sla_state)}
                        </span>
                      )}
                    </li>
                  );
                })}
              </ol>
            </div>
          </div>

          <div className="two-column-grid">
            <div className="card">
              <div className="card-header">
                <h2 className="card-title">Actions</h2>
              </div>
              <div className="card-body">
                <label className="field-label" htmlFor="wf-action-reason">
                  Reason (required for returns, skips, pauses, blocks, cancellations and overrides)
                  <textarea
                    id="wf-action-reason"
                    className="input"
                    rows={3}
                    value={reason}
                    onChange={(e) => setReason(e.target.value)}
                  />
                </label>
                <div className="form-grid">
                  <label className="field-label" htmlFor="wf-return-target">
                    Return to stage
                    <select
                      id="wf-return-target"
                      className="select"
                      value={returnTarget}
                      onChange={(e) => setReturnTarget(e.target.value)}
                    >
                      <option value="">Declared rework target</option>
                      {instance.stages
                        .filter(
                          (s) =>
                            s.sequence <
                            (instance.stages.find(
                              (candidate) => candidate.stage_key === instance.current_stage_key
                            )?.sequence || 1)
                        )
                        .map((stage) => (
                          <option key={stage.stage_key} value={stage.stage_key}>
                            {stage.display_name}
                          </option>
                        ))}
                    </select>
                  </label>
                  {isManager && (
                    <>
                      <label className="field-label" htmlFor="wf-override-sod">
                        Administrator override
                        <select
                          id="wf-override-sod"
                          className="select"
                          value={overrideSod ? "yes" : "no"}
                          onChange={(e) => setOverrideSod(e.target.value === "yes")}
                        >
                          <option value="no">No</option>
                          <option value="yes">
                            Yes — act on another user&apos;s stage / own review
                          </option>
                        </select>
                      </label>
                      {overrideSod && (
                        <label className="field-label" htmlFor="wf-override-reason">
                          Override justification (at least 10 characters)
                          <input
                            id="wf-override-reason"
                            className="input"
                            value={overrideReason}
                            onChange={(e) => setOverrideReason(e.target.value)}
                          />
                        </label>
                      )}
                    </>
                  )}
                </div>
                <div className="page-actions">
                  <button
                    type="button"
                    className="btn btn-primary"
                    disabled={busy || !canAct}
                    onClick={() =>
                      void act("advance", {
                        override_separation_of_duties: overrideSod,
                        override_reason: overrideReason || undefined,
                      })
                    }
                  >
                    <CheckCircle2 size={16} aria-hidden="true" /> Complete stage
                  </button>
                  <button
                    type="button"
                    className="btn"
                    disabled={busy || !canAct}
                    onClick={() =>
                      void act("return", { target_stage_key: returnTarget || undefined })
                    }
                  >
                    <ArrowLeft size={16} aria-hidden="true" /> Return for rework
                  </button>
                  <button
                    type="button"
                    className="btn"
                    disabled={busy || !canAct || !instance.current_stage.allow_skip || skipBlocked}
                    title={skipBlockedReason || undefined}
                    onClick={() => void act("skip")}
                  >
                    <SkipForward size={16} aria-hidden="true" /> Skip stage
                  </button>
                </div>
                {isManager && (
                  <div className="page-actions">
                    <button
                      type="button"
                      className="btn btn-xs"
                      disabled={busy || instance.status !== "active"}
                      onClick={() => void act("pause")}
                    >
                      <Pause size={14} aria-hidden="true" /> Pause
                    </button>
                    <button
                      type="button"
                      className="btn btn-xs"
                      disabled={busy || !["paused", "blocked"].includes(instance.status)}
                      onClick={() => void act("resume")}
                    >
                      <Play size={14} aria-hidden="true" /> Resume
                    </button>
                    <button
                      type="button"
                      className="btn btn-xs"
                      disabled={busy || !["active", "paused"].includes(instance.status)}
                      onClick={() => void act("block")}
                    >
                      <AlertTriangle size={14} aria-hidden="true" /> Block
                    </button>
                    <button
                      type="button"
                      className="btn btn-xs btn-danger"
                      disabled={busy || terminal}
                      onClick={() => void act("cancel")}
                    >
                      <XCircle size={14} aria-hidden="true" /> Cancel workflow
                    </button>
                  </div>
                )}
              </div>
            </div>

            <div className="card">
              <div className="card-header">
                <h2 className="card-title">Assignment</h2>
              </div>
              <div className="card-body">
                <p className="kpi-meta">
                  Current assignee: {instance.current_stage.assignee_name || "Unassigned"} · eligible
                  roles: {currentStageRoles.join(", ") || "—"}
                </p>
                {isManager ? (
                  <>
                    <label className="field-label" htmlFor="wf-assignee">
                      Assignee
                      <select
                        id="wf-assignee"
                        className="select"
                        value={assigneeId}
                        onChange={(e) => setAssigneeId(e.target.value)}
                      >
                        <option value="">Leave unassigned</option>
                        {assigneeOptions.map((option) => (
                          <option key={option.id} value={option.id}>
                            {option.display_name} ({option.role})
                          </option>
                        ))}
                      </select>
                    </label>
                    <button
                      type="button"
                      className="btn"
                      disabled={busy || terminal}
                      onClick={() => void assign()}
                    >
                      <UserCheck size={16} aria-hidden="true" /> Update assignment
                    </button>
                  </>
                ) : (
                  <p className="kpi-meta">
                    Only a PM or administrator can change stage assignments.
                  </p>
                )}
              </div>
            </div>
          </div>

          <div className="card">
            <div className="card-header">
              <h2 className="card-title">Transition history</h2>
            </div>
            <div className="card-body">
              {history && history.items.length === 0 && (
                <p className="empty-state">No transitions recorded yet.</p>
              )}
              {history && history.items.length > 0 && (
                <div className="data-table-wrap">
                  <table className="data-table">
                    <caption className="sr-only">Workflow transition history</caption>
                    <thead>
                      <tr>
                        <th scope="col">When</th>
                        <th scope="col">Action</th>
                        <th scope="col">Stage</th>
                        <th scope="col">Actor</th>
                        <th scope="col">Reason</th>
                      </tr>
                    </thead>
                    <tbody>
                      {history.items.map((entry: WorkflowHistoryEntry) => (
                        <tr key={`${entry.kind}-${entry.id}`}>
                          <td>
                            {entry.created_at
                              ? new Date(entry.created_at).toLocaleString()
                              : "—"}
                          </td>
                          <td>{transitionLabel(entry.action)}</td>
                          <td>
                            {entry.kind === "assignment"
                              ? `${entry.stage_key} → ${entry.assignee_name || "unassigned"}`
                              : `${entry.from_stage_key || "—"} → ${entry.to_stage_key || "—"}`}
                          </td>
                          <td>
                            {entry.actor_name || "System"}
                            {entry.actor_role ? ` (${entry.actor_role})` : ""}
                          </td>
                          <td>{entry.reason || "—"}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          </div>
        </>
      )}
    </div>
  );
};

export const WorkflowStageStatusIcon: React.FC<{ status: string }> = ({ status }) => {
  if (status === "completed") return <CheckCircle2 size={16} aria-hidden="true" />;
  if (status === "returned") return <ArrowLeft size={16} aria-hidden="true" />;
  if (status === "skipped") return <SkipForward size={16} aria-hidden="true" />;
  if (status === "active") return <Clock size={16} aria-hidden="true" />;
  return <Circle size={16} aria-hidden="true" />;
};

export const WorkflowStageTypeIcon: React.FC<{ stageType: string }> = ({ stageType }) => {
  switch (stageType) {
    case "preparation":
      return <Layers size={16} aria-hidden="true" />;
    case "translation":
      return <FileStack size={16} aria-hidden="true" />;
    case "review":
    case "qa":
      return <ShieldCheck size={16} aria-hidden="true" />;
    case "approval":
      return <CheckCircle2 size={16} aria-hidden="true" />;
    case "handover":
      return <CalendarClock size={16} aria-hidden="true" />;
    default:
      return <GitBranch size={16} aria-hidden="true" />;
  }
};

export type { WorkflowExecutionDto, WorkflowStageDefinitionDto };
