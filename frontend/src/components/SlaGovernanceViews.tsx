import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  Bell,
  CalendarDays,
  CheckCircle2,
  Clock,
  Database,
  Plus,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  XCircle,
} from "lucide-react";
import { api } from "../api/client";
import { useRouter } from "../router";
import { ApiClientError } from "../types/cat";
import type {
  BusinessCalendarDefinitionInput,
  BusinessCalendarDto,
  EscalationPolicyDto,
  EscalationRuleInput,
  EscalationSeverity,
  EscalationTrigger,
  SlaEscalationDto,
  SlaWorkerHealthDto,
  WorkflowTemplateSummary,
} from "../types/cat";

/* ── Shared presentation helpers (exported for tests) ─────────────────────── */

export function slaModeLabel(mode: string | null | undefined): string {
  return mode === "business_hours" ? "Business hours" : "Wall clock";
}

export function slaModeDescription(mode: string | null | undefined): string {
  return mode === "business_hours"
    ? "Measured against the calendar version pinned when the stage was entered."
    : "Measured in continuous elapsed time (Phase 17 behaviour).";
}

export function formatBusinessMinutes(minutes: number | null | undefined): string {
  if (minutes === null || minutes === undefined || Number.isNaN(minutes)) return "—";
  const total = Math.max(0, Math.round(minutes));
  if (total < 60) return `${total} business min`;
  const hours = Math.floor(total / 60);
  const rest = total % 60;
  return rest ? `${hours}h ${rest}m business` : `${hours}h business`;
}

export function formatWithTimezone(value: string | null | undefined, timezone: string | null | undefined): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  try {
    return `${date.toLocaleString(undefined, { timeZone: timezone || undefined })}${timezone ? ` (${timezone})` : ""}`;
  } catch {
    return `${date.toLocaleString()} (${timezone || "UTC"})`;
  }
}

export function severityLabel(severity: string | undefined): string {
  switch (severity) {
    case "critical":
      return "Critical";
    case "high":
      return "High";
    case "medium":
      return "Medium";
    case "low":
      return "Low";
    default:
      return "Info";
  }
}

export function severityBadgeClass(severity: string | undefined): string {
  switch (severity) {
    case "critical":
    case "high":
      return "badge badge-danger";
    case "medium":
      return "badge badge-warning";
    case "low":
      return "badge badge-blue";
    default:
      return "badge";
  }
}

export function escalationTriggerLabel(trigger: string | undefined): string {
  switch (trigger) {
    case "warning":
      return "Approaching deadline";
    case "overdue":
      return "Overdue";
    case "overdue_extension":
      return "Further overdue";
    default:
      return trigger || "—";
  }
}

export function recipientStrategyLabel(strategy: string | undefined): string {
  switch (strategy) {
    case "assignee":
      return "Stage assignee";
    case "project_manager":
      return "Project manager";
    case "org_admins":
      return "Organisation administrators";
    case "roles":
      return "Specific roles";
    case "users":
      return "Specific people";
    default:
      return strategy || "—";
  }
}

/** The scheduler is *not* provided by this platform; the UI must never imply otherwise. */
export function schedulerStatusLabel(health: SlaWorkerHealthDto | null): string {
  if (!health) return "Scheduler status unavailable";
  if (!health.has_ever_run) return "No evaluation run recorded yet";
  return health.last_run?.status === "succeeded"
    ? `Last run ${formatWithTimezone(health.last_run?.started_at, "UTC")}`
    : `Last run failed (${health.last_run?.error_class || "unknown error"})`;
}

function describeError(err: unknown): string {
  if (err instanceof ApiClientError) {
    const diagnostics = err.details || {};
    const problems = diagnostics.problems;
    if (Array.isArray(problems) && problems.length) {
      return `${err.message} — ${problems.join("; ")}`;
    }
    return err.message;
  }
  return err instanceof Error ? err.message : "The request failed.";
}

const WEEKDAYS = [
  { key: "mon", label: "Monday" },
  { key: "tue", label: "Tuesday" },
  { key: "wed", label: "Wednesday" },
  { key: "thu", label: "Thursday" },
  { key: "fri", label: "Friday" },
  { key: "sat", label: "Saturday" },
  { key: "sun", label: "Sunday" },
] as const;

type WeekdayKey = (typeof WEEKDAYS)[number]["key"];

const DEFAULT_WORKING_DAYS: WeekdayKey[] = ["mon", "tue", "wed", "thu", "fri"];

/** Weekdays with no entry are non-working, so a short list is a complete definition. */
function defaultWeekdayHours(days: WeekdayKey[] = DEFAULT_WORKING_DAYS): BusinessCalendarDefinitionInput {
  const weekdays: BusinessCalendarDefinitionInput["weekdays"] = {};
  for (const day of days) {
    weekdays[day] = { intervals: [{ start: "09:00", end: "17:00" }] };
  }
  return { timezone: "UTC", weekdays, holidays: [], exceptions: [] };
}

/* ── Worker health card (shared) ──────────────────────────────────────────── */

export const SlaWorkerHealthCard: React.FC<{ health: SlaWorkerHealthDto | null }> = ({ health }) => (
  <div className="card" data-testid="sla-worker-health">
    <div className="card-header">
      <h2 className="card-title">
        <Clock size={18} aria-hidden="true" /> SLA evaluation worker
      </h2>
    </div>
    <div className="card-body">
      <p className="kpi-meta" data-testid="sla-scheduler-status">
        {schedulerStatusLabel(health)}
      </p>
      {health && (
        <>
          <div className="banner banner-warning banner--prose" role="status" data-testid="sla-scheduler-disclaimer">
            This platform does not run a scheduler. Warning and overdue escalations are raised only
            when an operator or an external scheduler invokes{" "}
            <code>{health.invocation}</code>. SLA states shown on screen are always computed on read
            and are current even if that command has never run.
          </div>
          <dl className="kpi-grid">
            <div className="kpi-card">
              <dt className="kpi-label">Failed monitors</dt>
              <dd className="kpi-value">{health.failed_leases}</dd>
              <div className="kpi-meta">Retries exhausted; needs attention</div>
            </div>
            <div className="kpi-card">
              <dt className="kpi-label">Due monitors</dt>
              <dd className="kpi-value">{health.due_leases}</dd>
              <div className="kpi-meta">Waiting for the next invocation</div>
            </div>
            <div className="kpi-card">
              <dt className="kpi-label">Open escalations</dt>
              <dd className="kpi-value">{health.open_escalations}</dd>
              <div className="kpi-meta">Not yet acknowledged</div>
            </div>
            <div className="kpi-card">
              <dt className="kpi-label">Last successful run</dt>
              <dd className="kpi-value">
                {health.last_successful_run
                  ? `${health.last_successful_run.processed} processed`
                  : "Never"}
              </dd>
              <div className="kpi-meta">
                {health.last_successful_run
                  ? formatWithTimezone(health.last_successful_run.finished_at, "UTC")
                  : "No completed invocation"}
              </div>
            </div>
          </dl>
          <ul className="stacked-list">
            {health.limitations.map((limitation) => (
              <li key={limitation}>
                <span>{limitation}</span>
              </li>
            ))}
          </ul>
        </>
      )}
    </div>
  </div>
);

/* ── Business calendars (PM/admin) ────────────────────────────────────────── */

export const BusinessCalendarsView: React.FC = () => {
  const [calendars, setCalendars] = useState<BusinessCalendarDto[]>([]);
  const [templates, setTemplates] = useState<WorkflowTemplateSummary[]>([]);
  const [selected, setSelected] = useState<BusinessCalendarDto | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [showArchived, setShowArchived] = useState(false);

  const [newKey, setNewKey] = useState("");
  const [newName, setNewName] = useState("");
  const [newTimezone, setNewTimezone] = useState("UTC");
  const [newWorkingDays, setNewWorkingDays] = useState<WeekdayKey[]>([...DEFAULT_WORKING_DAYS]);
  const [publishOnCreate, setPublishOnCreate] = useState(true);
  const [makeDefault, setMakeDefault] = useState(false);

  const [assignTemplateId, setAssignTemplateId] = useState("");
  const [assignReason, setAssignReason] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [list, templateList] = await Promise.all([
        api.listBusinessCalendars({ include_archived: showArchived }),
        api.listWorkflowTemplates({ page_size: 100 }),
      ]);
      setCalendars(list.items);
      setTemplates(templateList.items);
      if (selected) {
        const refreshed = list.items.find((item) => item.id === selected.id) || null;
        setSelected(refreshed ? await api.getBusinessCalendar(refreshed.id) : null);
      }
    } catch (err) {
      setError(describeError(err));
    } finally {
      setLoading(false);
    }
  }, [showArchived, selected]);

  useEffect(() => {
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [showArchived]);

  const openDetail = async (calendarId: string) => {
    setError(null);
    try {
      setSelected(await api.getBusinessCalendar(calendarId));
    } catch (err) {
      setError(describeError(err));
    }
  };

  const createCalendar = async (event: React.FormEvent) => {
    event.preventDefault();
    setError(null);
    setNotice(null);
    try {
      const definition = defaultWeekdayHours(newWorkingDays);
      definition.timezone = newTimezone.trim() || "UTC";
      const created = await api.createBusinessCalendar({
        calendar_key: newKey.trim(),
        name: newName.trim(),
        definition,
        publish: publishOnCreate,
        make_default: makeDefault,
        change_note: "Initial definition from the calendar console.",
      });
      setNotice(
        `Calendar '${created.calendar.name}' created${
          created.version.status === "published" ? " and published" : " as a draft"
        }.`
      );
      setNewKey("");
      setNewName("");
      await load();
      await openDetail(created.calendar.id);
    } catch (err) {
      setError(describeError(err));
    }
  };

  const createVersionAndPublish = async () => {
    if (!selected) return;
    setError(null);
    setNotice(null);
    try {
      const publishedDays = (selected.summary?.working_weekdays || [])
        .map((label) => label.slice(0, 3).toLowerCase())
        .filter((value): value is WeekdayKey => WEEKDAYS.some((day) => day.key === value));
      const definition = defaultWeekdayHours(
        publishedDays.length ? publishedDays : DEFAULT_WORKING_DAYS
      );
      definition.timezone = selected.timezone || "UTC";
      const created = await api.createBusinessCalendarVersion(selected.id, {
        definition,
        change_note: "New version from the calendar console.",
        publish: false,
      });
      await api.publishBusinessCalendarVersion(selected.id, created.version.id);
      setNotice(
        `Version ${created.version.version_number} published. Existing stages keep the calendar version they were started with.`
      );
      await load();
      await openDetail(selected.id);
    } catch (err) {
      setError(describeError(err));
    }
  };

  const archiveOrRestore = async () => {
    if (!selected) return;
    const nextState = selected.state === "active" ? "archived" : "active";
    setError(null);
    setNotice(null);
    try {
      await api.setBusinessCalendarState(selected.id, {
        state: nextState,
        reason:
          nextState === "archived"
            ? "Archived from the calendar console."
            : "Restored from the calendar console.",
      });
      setNotice(`Calendar ${nextState}.`);
      await load();
      await openDetail(selected.id);
    } catch (err) {
      setError(describeError(err));
    }
  };

  const makeOrgDefault = async () => {
    if (!selected) return;
    setError(null);
    try {
      await api.setDefaultBusinessCalendar(selected.id);
      setNotice("This calendar is now the organisation default for new stage entries.");
      await load();
      await openDetail(selected.id);
    } catch (err) {
      setError(describeError(err));
    }
  };

  const assign = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!selected) return;
    setError(null);
    setNotice(null);
    try {
      await api.assignBusinessCalendar(selected.id, {
        template_id: assignTemplateId,
        reason: assignReason,
      });
      setNotice("Calendar assigned. It applies to future stage entries only.");
      setAssignReason("");
      await load();
      await openDetail(selected.id);
    } catch (err) {
      setError(describeError(err));
    }
  };

  const publishedVersion = useMemo(
    () => selected?.versions?.find((version) => version.status === "published") || null,
    [selected]
  );

  return (
    <div className="page-container">
      <div className="page-header">
        <div>
          <h1 className="page-title">Business Calendars</h1>
          <p className="page-subtitle">
            Working hours, holidays and time zones used for business-hours SLA deadlines. Publishing a
            new version never moves a deadline that is already running — existing stages keep the
            version they were entered with.
          </p>
        </div>
        <div className="page-actions">
          <label className="field-inline">
            <input
              type="checkbox"
              checked={showArchived}
              onChange={(event) => setShowArchived(event.target.checked)}
            />
            <span>Show archived</span>
          </label>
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
      {notice && (
        <div className="banner banner-success" role="status">
          {notice}
        </div>
      )}

      <div className="two-column-grid">
        <div className="card">
          <div className="card-header">
            <h2 className="card-title">
              <Database size={18} aria-hidden="true" /> Calendars
            </h2>
          </div>
          <div className="card-body">
            {calendars.length === 0 && !loading && (
              <p className="empty-state">
                No business calendar yet. Organisations without one keep wall-clock SLA deadlines.
              </p>
            )}
            <ul className="stacked-list">
              {calendars.map((calendar) => (
                <li key={calendar.id}>
                  <div>
                    <strong>{calendar.name}</strong>
                    <div className="kpi-meta">
                      {calendar.calendar_key} · {calendar.timezone || "not published"}
                      {calendar.is_org_default ? " · organisation default" : ""}
                      {calendar.has_unpublished_changes ? " · draft pending" : ""}
                    </div>
                  </div>
                  <div className="page-actions">
                    {calendar.state === "archived" && <span className="badge">Archived</span>}
                    <button
                      type="button"
                      className="btn btn-xs"
                      onClick={() => void openDetail(calendar.id)}
                      aria-label={`Open calendar ${calendar.name}`}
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
            <h2 className="card-title">
              <Plus size={18} aria-hidden="true" /> New calendar
            </h2>
          </div>
          <div className="card-body">
            <form onSubmit={createCalendar} className="stacked-form">
              <label>
                <span>Key</span>
                <input
                  type="text"
                  value={newKey}
                  onChange={(event) => setNewKey(event.target.value)}
                  placeholder="kabul-office"
                  required
                  pattern="[A-Za-z][A-Za-z0-9_-]*"
                />
              </label>
              <label>
                <span>Name</span>
                <input
                  type="text"
                  value={newName}
                  onChange={(event) => setNewName(event.target.value)}
                  placeholder="Kabul office hours"
                  required
                />
              </label>
              <label>
                <span>IANA time zone</span>
                <input
                  type="text"
                  value={newTimezone}
                  onChange={(event) => setNewTimezone(event.target.value)}
                  placeholder="Asia/Kabul"
                  required
                />
              </label>
              <fieldset>
                <legend>Working days (09:00&ndash;17:00 local)</legend>
                <div className="checkbox-row">
                  {WEEKDAYS.map((day) => (
                    <label key={day.key} className="field-inline">
                      <input
                        type="checkbox"
                        checked={newWorkingDays.includes(day.key)}
                        onChange={(event) =>
                          setNewWorkingDays((days) =>
                            event.target.checked
                              ? [...days, day.key]
                              : days.filter((value) => value !== day.key)
                          )
                        }
                      />
                      <span>{day.label}</span>
                    </label>
                  ))}
                </div>
              </fieldset>
              <p className="kpi-meta">
                Days left unticked are non-working. Add holidays, partial days and &mdash; where the
                policy allows it &mdash; overnight intervals on the calendar afterwards.
              </p>
              <label className="field-inline">
                <input
                  type="checkbox"
                  checked={publishOnCreate}
                  onChange={(event) => setPublishOnCreate(event.target.checked)}
                />
                <span>Publish immediately</span>
              </label>
              <label className="field-inline">
                <input
                  type="checkbox"
                  checked={makeDefault}
                  onChange={(event) => setMakeDefault(event.target.checked)}
                />
                <span>Make it the organisation default</span>
              </label>
              <button type="submit" className="btn btn-primary">
                <CalendarDays size={16} aria-hidden="true" /> Create calendar
              </button>
            </form>
          </div>
        </div>
      </div>

      {selected && (
        <div className="card" data-testid="calendar-detail">
          <div className="card-header">
            <h2 className="card-title">{selected.name}</h2>
            <div className="page-actions">
              <button type="button" className="btn btn-xs" onClick={() => void createVersionAndPublish()}>
                New version &amp; publish
              </button>
              <button type="button" className="btn btn-xs" onClick={() => void makeOrgDefault()}>
                Make default
              </button>
              <button type="button" className="btn btn-xs" onClick={() => void archiveOrRestore()}>
                {selected.state === "active" ? "Archive" : "Restore"}
              </button>
            </div>
          </div>
          <div className="card-body">
            <dl className="kpi-grid">
              <div className="kpi-card">
                <dt className="kpi-label">State</dt>
                <dd className="kpi-value">{selected.state}</dd>
                <div className="kpi-meta">Revision {selected.revision}</div>
              </div>
              <div className="kpi-card">
                <dt className="kpi-label">Time zone</dt>
                <dd className="kpi-value">{selected.timezone || "—"}</dd>
                <div className="kpi-meta">Applied to local working hours</div>
              </div>
              <div className="kpi-card">
                <dt className="kpi-label">Weekly business time</dt>
                <dd className="kpi-value">
                  {selected.summary ? formatBusinessMinutes(selected.summary.weekly_working_minutes) : "—"}
                </dd>
                <div className="kpi-meta">
                  {selected.summary?.working_weekdays?.length
                    ? selected.summary.working_weekdays.join(", ")
                    : "No published version"}
                </div>
              </div>
              <div className="kpi-card">
                <dt className="kpi-label">Holidays / exceptions</dt>
                <dd className="kpi-value">
                  {selected.summary
                    ? `${selected.summary.holiday_count} / ${selected.summary.working_exception_count}`
                    : "—"}
                </dd>
                <div className="kpi-meta">Full-day closures and partial days</div>
              </div>
            </dl>

            {publishedVersion && (
              <p className="kpi-meta">
                Published version {publishedVersion.version_number} · digest{" "}
                <code>{publishedVersion.definition_sha256.slice(0, 16)}…</code> ·{" "}
                {publishedVersion.timezone}
              </p>
            )}

            <table className="data-table">
              <caption className="sr-only">Calendar versions</caption>
              <thead>
                <tr>
                  <th scope="col">Version</th>
                  <th scope="col">Status</th>
                  <th scope="col">Time zone</th>
                  <th scope="col">Change note</th>
                  <th scope="col">Published</th>
                </tr>
              </thead>
              <tbody>
                {(selected.versions || []).map((version) => (
                  <tr key={version.id}>
                    <td>{version.version_number}</td>
                    <td>
                      <span
                        className={
                          version.status === "published"
                            ? "badge badge-success"
                            : version.status === "draft"
                              ? "badge badge-warning"
                              : "badge"
                        }
                      >
                        {version.status}
                      </span>
                    </td>
                    <td>{version.timezone}</td>
                    <td>{version.change_note || "—"}</td>
                    <td>{formatWithTimezone(version.published_at, "UTC")}</td>
                  </tr>
                ))}
              </tbody>
            </table>

            <h3 className="card-title">Assign to a process template</h3>
            <p className="kpi-meta">
              Assignment applies to future stage entries only. Stages already running keep their
              pinned calendar version, so a calendar change can never move an active deadline.
            </p>
            <form onSubmit={assign} className="stacked-form">
              <label>
                <span>Template</span>
                <select
                  value={assignTemplateId}
                  onChange={(event) => setAssignTemplateId(event.target.value)}
                  required
                >
                  <option value="">Select a template…</option>
                  {templates.map((template) => (
                    <option key={template.id} value={template.id}>
                      {template.name} ({template.template_key})
                    </option>
                  ))}
                </select>
              </label>
              <label>
                <span>Reason (recorded in the audit trail)</span>
                <textarea
                  value={assignReason}
                  onChange={(event) => setAssignReason(event.target.value)}
                  rows={2}
                  placeholder="Why this calendar applies to this process"
                />
              </label>
              <button type="submit" className="btn" disabled={!assignTemplateId}>
                Assign calendar
              </button>
            </form>

            {selected.assignments && selected.assignments.length > 0 && (
              <ul className="stacked-list">
                {selected.assignments.map((assignment) => (
                  <li key={assignment.template_id}>
                    <div>
                      <strong>{assignment.template_name || assignment.template_id}</strong>
                      <div className="kpi-meta">
                        Version {assignment.calendar_version_number ?? "—"} ·{" "}
                        {assignment.reason || "no reason recorded"}
                      </div>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
      )}
    </div>
  );
};

/* ── Escalations, policies and worker health ──────────────────────────────── */

const SEVERITIES: EscalationSeverity[] = ["info", "low", "medium", "high", "critical"];
const TRIGGERS: EscalationTrigger[] = ["warning", "overdue", "overdue_extension"];

function referenceRuleDraft(trigger: EscalationTrigger, level: number): EscalationRuleInput {
  return {
    trigger,
    level,
    severity: level >= 3 ? "high" : level === 2 ? "medium" : "low",
    recipient_strategy:
      trigger === "warning" ? "assignee" : level >= 3 ? "org_admins" : "project_manager",
    offset_minutes: trigger === "overdue_extension" ? 1440 : 0,
    is_active: true,
    label: "",
  };
}

export const SlaEscalationsView: React.FC<{ currentRole?: string }> = ({ currentRole }) => {
  const { navigate } = useRouter();
  const [escalations, setEscalations] = useState<SlaEscalationDto[]>([]);
  const [health, setHealth] = useState<SlaWorkerHealthDto | null>(null);
  const [policies, setPolicies] = useState<EscalationPolicyDto[]>([]);
  const [unacknowledgedOnly, setUnacknowledgedOnly] = useState(true);
  const [severity, setSeverity] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const [policyKey, setPolicyKey] = useState("");
  const [policyName, setPolicyName] = useState("");
  const [policyRules, setPolicyRules] = useState<EscalationRuleInput[]>([
    referenceRuleDraft("warning", 1),
    referenceRuleDraft("overdue", 2),
    referenceRuleDraft("overdue_extension", 3),
  ]);

  const canManage = currentRole === "admin" || currentRole === "pm";

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [list, healthPayload, policyList] = await Promise.all([
        api.listSlaEscalations({
          unacknowledged_only: unacknowledgedOnly,
          severity: severity || undefined,
          page_size: 50,
        }),
        api.getSlaWorkerHealth(),
        api.listEscalationPolicies(),
      ]);
      setEscalations(list.items);
      setHealth(healthPayload);
      setPolicies(policyList.items);
    } catch (err) {
      setError(describeError(err));
    } finally {
      setLoading(false);
    }
  }, [unacknowledgedOnly, severity]);

  useEffect(() => {
    void load();
  }, [load]);

  const acknowledge = async (escalation: SlaEscalationDto) => {
    setError(null);
    setNotice(null);
    try {
      await api.acknowledgeSlaEscalation(
        escalation.id,
        "Acknowledged from the SLA escalation console."
      );
      setNotice("Escalation acknowledged. Acknowledging never advances the workflow.");
      await load();
    } catch (err) {
      setError(describeError(err));
    }
  };

  const resolve = async (escalation: SlaEscalationDto) => {
    setError(null);
    setNotice(null);
    const note = "Resolved from the SLA escalation console after review.";
    try {
      await api.resolveSlaEscalation(escalation.id, note);
      setNotice("Escalation resolved.");
      await load();
    } catch (err) {
      setError(describeError(err));
    }
  };

  const createPolicy = async (event: React.FormEvent) => {
    event.preventDefault();
    setError(null);
    setNotice(null);
    try {
      await api.createEscalationPolicy({
        policy_key: policyKey.trim(),
        name: policyName.trim(),
        definition: { rules: policyRules, notes: "Created from the escalation console." },
        publish: true,
        make_default: policies.every((policy) => !policy.is_org_default),
        change_note: "Initial escalation policy.",
      });
      setNotice("Escalation policy created and published.");
      setPolicyKey("");
      setPolicyName("");
      await load();
    } catch (err) {
      setError(describeError(err));
    }
  };

  return (
    <div className="page-container">
      <div className="page-header">
        <div>
          <h1 className="page-title">SLA Escalations</h1>
          <p className="page-subtitle">
            Approaching-deadline and overdue escalations raised by the run-once SLA worker.
            Escalation notifies people; it never advances, approves, skips or completes a stage.
          </p>
        </div>
        <div className="page-actions">
          <button type="button" className="btn" onClick={() => navigate("/workflows")}>
            Workflow operations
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
      {notice && (
        <div className="banner banner-success" role="status">
          {notice}
        </div>
      )}

      <SlaWorkerHealthCard health={health} />

      <div className="card">
        <div className="card-header">
          <h2 className="card-title">
            <Bell size={18} aria-hidden="true" /> Escalation history
          </h2>
          <div className="page-actions" role="group" aria-label="Escalation filters">
            <button
              type="button"
              className={`btn btn-xs${unacknowledgedOnly ? " btn-primary" : ""}`}
              aria-pressed={unacknowledgedOnly}
              onClick={() => setUnacknowledgedOnly(true)}
            >
              Unacknowledged
            </button>
            <button
              type="button"
              className={`btn btn-xs${!unacknowledgedOnly ? " btn-primary" : ""}`}
              aria-pressed={!unacknowledgedOnly}
              onClick={() => setUnacknowledgedOnly(false)}
            >
              All
            </button>
            <label className="field-inline">
              <span>Severity</span>
              <select value={severity} onChange={(event) => setSeverity(event.target.value)}>
                <option value="">Any</option>
                {SEVERITIES.map((value) => (
                  <option key={value} value={value}>
                    {severityLabel(value)}
                  </option>
                ))}
              </select>
            </label>
          </div>
        </div>
        <div className="card-body">
          {escalations.length === 0 && !loading && (
            <p className="empty-state">
              No escalation matches this filter. Escalations appear only after the run-once worker
              has been invoked.
            </p>
          )}
          {escalations.length > 0 && (
            <div className="data-table-wrap">
              <table className="data-table">
                <caption className="sr-only">SLA escalations</caption>
                <thead>
                  <tr>
                    <th scope="col">Severity</th>
                    <th scope="col">Trigger</th>
                    <th scope="col">Project / stage</th>
                    <th scope="col">Recipients</th>
                    <th scope="col">Detected</th>
                    <th scope="col">State</th>
                    <th scope="col">Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {escalations.map((escalation) => (
                    <tr key={escalation.id}>
                      <td>
                        <span className={severityBadgeClass(escalation.severity)}>
                          {severityLabel(escalation.severity)}
                        </span>
                        <div className="kpi-meta">Level {escalation.level}</div>
                      </td>
                      <td>
                        {escalationTriggerLabel(escalation.trigger)}
                        <div className="kpi-meta">
                          {recipientStrategyLabel(escalation.recipient_strategy)}
                        </div>
                      </td>
                      <td>
                        <button
                          type="button"
                          className="link-button"
                          onClick={() => navigate(`/workflows/instances/${escalation.instance_id}`)}
                        >
                          {escalation.project_name || escalation.project_id.slice(0, 8)}
                        </button>
                        <div className="kpi-meta">{escalation.stage_key}</div>
                      </td>
                      <td>
                        {escalation.recipients.length === 0
                          ? "No eligible recipient"
                          : escalation.recipients.map((recipient) => recipient.display_name).join(", ")}
                      </td>
                      <td>
                        {formatWithTimezone(escalation.detected_at, "UTC")}
                        <div className="kpi-meta">
                          threshold {formatWithTimezone(escalation.threshold_at, "UTC")}
                        </div>
                      </td>
                      <td>
                        <span
                          className={
                            escalation.state === "open"
                              ? "badge badge-warning"
                              : escalation.state === "resolved"
                                ? "badge badge-success"
                                : "badge badge-blue"
                          }
                        >
                          {escalation.state}
                        </span>
                        {escalation.acknowledged_by_name && (
                          <div className="kpi-meta">by {escalation.acknowledged_by_name}</div>
                        )}
                      </td>
                      <td>
                        <div className="page-actions">
                          {escalation.state === "open" && (
                            <button
                              type="button"
                              className="btn btn-xs"
                              onClick={() => void acknowledge(escalation)}
                            >
                              <CheckCircle2 size={14} aria-hidden="true" /> Acknowledge
                            </button>
                          )}
                          {escalation.state !== "resolved" && (
                            <button
                              type="button"
                              className="btn btn-xs"
                              onClick={() => void resolve(escalation)}
                            >
                              <ShieldCheck size={14} aria-hidden="true" /> Resolve
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>

      <div className="two-column-grid">
        <div className="card">
          <div className="card-header">
            <h2 className="card-title">
              <ShieldAlert size={18} aria-hidden="true" /> Escalation policies
            </h2>
          </div>
          <div className="card-body">
            {policies.length === 0 && (
              <p className="empty-state">
                No escalation policy. Without one the worker records evaluations but raises nothing.
              </p>
            )}
            <ul className="stacked-list">
              {policies.map((policy) => (
                <li key={policy.id}>
                  <div>
                    <strong>{policy.name}</strong>
                    <div className="kpi-meta">
                      {policy.policy_key} · {policy.rule_count ?? 0} rule(s)
                      {policy.is_org_default ? " · organisation default" : ""}
                      {policy.state === "archived" ? " · archived" : ""}
                    </div>
                  </div>
                </li>
              ))}
            </ul>
            <p className="kpi-meta">
              Policies are versioned and immutable once published. Publishing a new version preserves
              the escalation history raised under the previous one.
            </p>
          </div>
        </div>

        <div className="card">
          <div className="card-header">
            <h2 className="card-title">
              <Plus size={18} aria-hidden="true" /> New escalation policy
            </h2>
          </div>
          <div className="card-body">
            <form onSubmit={createPolicy} className="stacked-form">
              <label>
                <span>Key</span>
                <input
                  type="text"
                  value={policyKey}
                  onChange={(event) => setPolicyKey(event.target.value)}
                  placeholder="operations-default"
                  required
                  pattern="[A-Za-z][A-Za-z0-9_-]*"
                />
              </label>
              <label>
                <span>Name</span>
                <input
                  type="text"
                  value={policyName}
                  onChange={(event) => setPolicyName(event.target.value)}
                  placeholder="Operations escalation policy"
                  required
                />
              </label>
              <table className="data-table">
                <caption className="sr-only">Escalation rules</caption>
                <thead>
                  <tr>
                    <th scope="col">Trigger</th>
                    <th scope="col">Level</th>
                    <th scope="col">Severity</th>
                    <th scope="col">Recipients</th>
                  </tr>
                </thead>
                <tbody>
                  {policyRules.map((rule, index) => (
                    <tr key={`${rule.trigger}-${index}`}>
                      <td>{escalationTriggerLabel(rule.trigger)}</td>
                      <td>
                        <input
                          type="number"
                          min={1}
                          max={10}
                          value={rule.level}
                          aria-label={`Level for rule ${index + 1}`}
                          onChange={(event) =>
                            setPolicyRules((rules) =>
                              rules.map((item, itemIndex) =>
                                itemIndex === index
                                  ? { ...item, level: Number(event.target.value) }
                                  : item
                              )
                            )
                          }
                        />
                      </td>
                      <td>
                        <select
                          value={rule.severity}
                          aria-label={`Severity for rule ${index + 1}`}
                          onChange={(event) =>
                            setPolicyRules((rules) =>
                              rules.map((item, itemIndex) =>
                                itemIndex === index
                                  ? { ...item, severity: event.target.value as EscalationSeverity }
                                  : item
                              )
                            )
                          }
                        >
                          {SEVERITIES.map((value) => (
                            <option key={value} value={value}>
                              {severityLabel(value)}
                            </option>
                          ))}
                        </select>
                      </td>
                      <td>{recipientStrategyLabel(rule.recipient_strategy)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <p className="kpi-meta">
                Triggers: {TRIGGERS.map((trigger) => escalationTriggerLabel(trigger)).join(", ")}.
                Client accounts are never escalation recipients.
              </p>
              <button type="submit" className="btn btn-primary" disabled={!canManage}>
                <AlertTriangle size={16} aria-hidden="true" /> Create &amp; publish policy
              </button>
              {!canManage && (
                <p className="kpi-meta">
                  <XCircle size={14} aria-hidden="true" /> Only PMs and administrators can author
                  escalation policies.
                </p>
              )}
            </form>
          </div>
        </div>
      </div>
    </div>
  );
};
