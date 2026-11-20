import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  CalendarClock,
  CheckCircle2,
  Clock,
  History,
  PlayCircle,
  PlusCircle,
  RefreshCw,
  RotateCcw,
  ShieldCheck,
  Timer,
  XCircle,
} from "lucide-react";
import { api } from "../api/client";
import { ApiClientError } from "../types/cat";
import type {
  SchedulingEventDto,
  SchedulingExecutionDto,
  SchedulingHealthResponse,
  SchedulingProviderCatalogueResponse,
  SchedulingScheduleDto,
} from "../types/cat";

/* ── Shared presentation helpers (exported for tests) ─────────────────────── */

export const WEEKDAY_LABELS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"] as const;

/**
 * The schedule state the operator sees. "Never run" and "Missed" are deliberately their own states: a
 * configured schedule that has never been invoked is not "idle", and a window nobody ran is not a success.
 */
export function scheduleStateLabel(state: string | undefined): string {
  switch (state) {
    case "never_run":
      return "Never run";
    case "idle":
      return "Idle — last window completed";
    case "due":
      return "Due";
    case "running":
      return "Running";
    case "failing":
      return "Failing";
    case "missed":
      return "Missed windows";
    case "disabled":
      return "Disabled";
    default:
      return "Unknown";
  }
}

export function scheduleStateBadgeClass(state: string | undefined): string {
  switch (state) {
    case "idle":
      return "badge badge-success";
    case "running":
    case "due":
      return "badge badge-blue";
    case "failing":
    case "missed":
      return "badge badge-danger";
    case "never_run":
      return "badge badge-warning";
    case "disabled":
    default:
      return "badge";
  }
}

export function executionStatusLabel(status: string | undefined): string {
  switch (status) {
    case "claimed":
      return "Claimed";
    case "running":
      return "Running";
    case "succeeded":
      return "Succeeded";
    case "failed":
      return "Failed";
    case "abandoned":
      return "Abandoned by its worker";
    case "skipped_overlap":
      return "Skipped — already running";
    case "missed":
      return "Missed";
    default:
      return "Unknown";
  }
}

export function executionStatusBadgeClass(status: string | undefined): string {
  switch (status) {
    case "succeeded":
      return "badge badge-success";
    case "claimed":
    case "running":
      return "badge badge-blue";
    case "failed":
    case "abandoned":
      return "badge badge-danger";
    case "missed":
      return "badge badge-warning";
    default:
      return "badge";
  }
}

/** "06:00 Asia/Kabul, Mon–Fri" or "Every 60 minutes, anchored 2026-11-20 10:26 UTC". */
export function scheduleCadenceLabel(schedule: SchedulingScheduleDto): string {
  if (schedule.cadence === "daily") {
    const days = schedule.weekdays.length
      ? schedule.weekdays.map((index) => WEEKDAY_LABELS[index] ?? String(index)).join(", ")
      : "Every day";
    return `${schedule.daily_at ?? "06:00"} ${schedule.timezone} · ${days}`;
  }
  return `Every ${schedule.interval_minutes ?? 15} minute(s) · grid anchored at creation`;
}

/**
 * One honest line about the declared provider. It never says "scheduled" or "enabled", because declaring
 * a provider installs nothing — this platform ships no scheduler and no cron entry.
 */
export function providerHonestyLine(health: SchedulingHealthResponse | null): string {
  if (!health) return "Provider state unavailable.";
  const { provider } = health;
  if (provider.problem) {
    return `The configured provider "${provider.key ?? "unknown"}" is not recognised. Nothing is assumed about it, and no tick can run until it is corrected.`;
  }
  if (!provider.configured) {
    return "No scheduling provider is configured. Windows exist, but nothing invokes the tick — a schedule does not run itself.";
  }
  const availability =
    provider.available_on_current_hosting === false
      ? " This provider is not available on the current hosting plan; it must be provisioned externally."
      : "";
  return `Declared provider: ${provider.label ?? provider.key ?? "unknown"}. Declaring it does not install it.${availability}`;
}

/** The heartbeat is the only proof anything actually ran; configuration proves nothing. */
export function heartbeatSummary(health: SchedulingHealthResponse | null): string {
  if (!health) return "No scheduler heartbeat data.";
  const { heartbeat } = health;
  if (!heartbeat.has_ever_run) {
    return "No scheduler tick has ever been recorded for this organisation.";
  }
  const last = heartbeat.last;
  const age = heartbeat.age_seconds ?? 0;
  const freshness = heartbeat.is_fresh
    ? `fresh (threshold ${heartbeat.stale_after_seconds}s)`
    : "STALE — nothing has invoked the tick recently";
  const invocation = `Last invocation ${formatSchedulingTimestamp(
    last?.finished_at ?? last?.started_at
  )} · mode=${heartbeat.mode ?? "unknown"} · ${age}s ago · ${freshness}`;
  if (heartbeat.is_dry_run) {
    // A dry run proves the command was invoked and nothing else. Saying so is the whole point.
    return `${invocation} · a dry run: it claimed and executed nothing, so it does not establish worker health.`;
  }
  return `${invocation} · claimed ${last?.executions_claimed ?? 0}, completed ${
    last?.executions_completed ?? 0
  }, failed ${last?.executions_failed ?? 0}.`;
}

/**
 * Whether an operator may believe the scheduler is working. Only a recent, non-dry-run, successful tick
 * counts — "the command ran" and "work happened" are different claims.
 */
export function verifiedTickLabel(health: SchedulingHealthResponse | null): string {
  if (!health) return "Worker health unavailable.";
  const { heartbeat } = health;
  if (heartbeat.verified) {
    const tick = heartbeat.last_operational_tick;
    return `Verified: a real tick (mode=${tick?.mode ?? "once"}) succeeded ${heartbeat.operational_age_seconds ?? 0}s ago.`;
  }
  if (heartbeat.has_operational_tick) {
    return "Not verified: the last real tick is older than the freshness threshold.";
  }
  if (heartbeat.is_dry_run) {
    return "Not verified: only a dry run has been recorded, and a dry run proves nothing ran.";
  }
  return "Not verified: no real scheduler tick has been recorded.";
}

export function formatSchedulingTimestamp(value: string | null | undefined): string {
  if (!value) return "—";
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return value;
  return parsed.toISOString().replace("T", " ").replace(".000Z", "Z");
}

/** A window is identified by its UTC instant (interval) or local date (daily); show it verbatim. */
export function windowLabel(windowKey: string | null | undefined): string {
  if (!windowKey) return "—";
  const match = /^i:(\d{8})T(\d{4})Z$/.exec(windowKey);
  if (match) {
    const [, date, time] = match;
    return `${date.slice(0, 4)}-${date.slice(4, 6)}-${date.slice(6, 8)} ${time.slice(0, 2)}:${time.slice(2)} UTC`;
  }
  const daily = /^d:(\d{4}-\d{2}-\d{2})$/.exec(windowKey);
  if (daily) return `${daily[1]} (local date)`;
  return windowKey;
}

function describeError(err: unknown): string {
  if (err instanceof ApiClientError) return err.message;
  return err instanceof Error ? err.message : "The request failed.";
}

interface ScheduleDraft {
  schedule_key: string;
  name: string;
  reason: string;
  cadence: "interval" | "daily";
  timezone: string;
  interval_minutes: string;
  daily_at: string;
  weekdays: number[];
  grace_seconds: string;
  max_catchup_hours: string;
  catch_up_policy: "skip" | "run_once";
  max_attempts: string;
}

const EMPTY_DRAFT: ScheduleDraft = {
  schedule_key: "",
  name: "",
  reason: "",
  cadence: "interval",
  timezone: "UTC",
  interval_minutes: "60",
  daily_at: "06:00",
  weekdays: [],
  grace_seconds: "0",
  max_catchup_hours: "24",
  catch_up_policy: "skip",
  max_attempts: "3",
};

/* ── View ─────────────────────────────────────────────────────────────────── */

export const OperationsSchedulingView: React.FC<{ currentRole: string }> = ({ currentRole }) => {
  const [health, setHealth] = useState<SchedulingHealthResponse | null>(null);
  const [providers, setProviders] = useState<SchedulingProviderCatalogueResponse | null>(null);
  const [schedules, setSchedules] = useState<SchedulingScheduleDto[]>([]);
  const [executions, setExecutions] = useState<SchedulingExecutionDto[]>([]);
  const [events, setEvents] = useState<SchedulingEventDto[]>([]);
  const [statusFilter, setStatusFilter] = useState("");
  const [draft, setDraft] = useState<ScheduleDraft>(EMPTY_DRAFT);
  const [showCreate, setShowCreate] = useState(false);
  const [changeReason, setChangeReason] = useState("");
  const [retryTarget, setRetryTarget] = useState<SchedulingExecutionDto | null>(null);
  const [retryReason, setRetryReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);

  const canWrite = currentRole === "admin" || currentRole === "platform_admin";

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [healthRes, providerRes, scheduleRes, executionRes, eventRes] = await Promise.all([
        api.getSchedulingHealth(),
        api.getSchedulingProviders(),
        api.listSchedules(),
        api.listScheduleExecutions({ status: statusFilter || undefined, limit: 25 }),
        api.listScheduleEvents(25),
      ]);
      setHealth(healthRes);
      setProviders(providerRes);
      setSchedules(scheduleRes.items);
      setExecutions(executionRes.items);
      setEvents(eventRes.items);
    } catch (err) {
      setError(describeError(err));
    } finally {
      setLoading(false);
    }
  }, [statusFilter]);

  useEffect(() => {
    void load();
  }, [load]);

  const create = async () => {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await api.createSchedule({
        schedule_key: draft.schedule_key.trim(),
        name: draft.name.trim(),
        reason: draft.reason.trim(),
        cadence: draft.cadence,
        timezone: draft.timezone.trim(),
        interval_minutes: draft.cadence === "interval" ? Number(draft.interval_minutes) : null,
        daily_at: draft.cadence === "daily" ? draft.daily_at.trim() : null,
        weekdays: draft.cadence === "daily" ? draft.weekdays : null,
        grace_seconds: Number(draft.grace_seconds),
        max_catchup_hours: Number(draft.max_catchup_hours),
        catch_up_policy: draft.catch_up_policy,
        max_attempts: draft.max_attempts ? Number(draft.max_attempts) : null,
      });
      setNotice(
        "Schedule created. Windows will be claimed by the next tick — creating a schedule does not start one."
      );
      setDraft(EMPTY_DRAFT);
      setShowCreate(false);
      await load();
    } catch (err) {
      setError(describeError(err));
    } finally {
      setBusy(false);
    }
  };

  const setEnabled = async (schedule: SchedulingScheduleDto, enabled: boolean) => {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await api.updateSchedule(schedule.id, {
        reason: changeReason.trim() || (enabled ? "Re-enable schedule" : "Pause schedule"),
        enabled,
      });
      setNotice(
        enabled
          ? "Schedule enabled. It runs at its next window, invoked by whatever calls the tick."
          : "Schedule disabled. No new windows will be claimed; existing history is untouched."
      );
      setChangeReason("");
      await load();
    } catch (err) {
      setError(describeError(err));
    } finally {
      setBusy(false);
    }
  };

  const retry = async () => {
    if (!retryTarget) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await api.retryScheduleExecution(retryTarget.id, retryReason.trim());
      setNotice(
        "Retry requested for this window. The next tick will attempt the same window again — a second window is never created."
      );
      setRetryTarget(null);
      setRetryReason("");
      await load();
    } catch (err) {
      setError(describeError(err));
    } finally {
      setBusy(false);
    }
  };

  const retryable = (row: SchedulingExecutionDto) =>
    row.status === "failed" || row.status === "abandoned";

  const totals = useMemo(() => health?.executions_last_24h ?? {}, [health]);

  return (
    <div className="view-container" data-testid="operations-scheduling">
      <div className="view-header">
        <div>
          <h1 className="view-title">
            <CalendarClock size={20} aria-hidden="true" /> Operations scheduling &amp; run governance
          </h1>
          <p className="kpi-meta">
            Cadence definitions, claimed windows, retries and missed-window evidence for this organisation.
          </p>
        </div>
        <button
          type="button"
          className="btn"
          onClick={() => void load()}
          data-testid="scheduling-refresh"
        >
          <RefreshCw size={14} aria-hidden="true" /> Refresh
        </button>
      </div>

      {error && (
        <div className="banner banner-error" role="alert" data-testid="scheduling-error">
          <AlertTriangle size={15} aria-hidden="true" /> {error}
        </div>
      )}
      {notice && (
        <div className="banner banner-success" role="status" data-testid="scheduling-notice">
          <CheckCircle2 size={15} aria-hidden="true" /> {notice}
        </div>
      )}

      {/* ── Honest invocation state ─────────────────────────────────────── */}
      <div className="card" data-testid="scheduling-health">
        <div className="card-header">
          <h2 className="card-title">
            <ShieldCheck size={18} aria-hidden="true" /> Is anything actually running this?
          </h2>
        </div>
        <div className="card-body">
          <div
            className="banner banner-warning"
            role="status"
            data-testid="scheduling-no-scheduler-disclaimer"
          >
            This platform installs no scheduler and runs no background loop. Windows are claimed only when
            an operator or an external scheduler invokes{" "}
            <code>{health?.invocation.command ?? "python -m app.workers.scheduler --once"}</code>. A
            configured provider is a declaration, not an installation.
          </div>
          <p className="kpi-meta" data-testid="scheduling-provider-line">
            {providerHonestyLine(health)}
          </p>
          <p className="kpi-meta" data-testid="scheduling-heartbeat-line">
            {heartbeatSummary(health)}
          </p>
          <p className="kpi-meta" data-testid="scheduling-verified-line">
            {verifiedTickLabel(health)}
          </p>
          {health?.heartbeat.is_dry_run && (
            <div
              className="banner banner-warning"
              role="status"
              data-testid="scheduling-dry-run-banner"
            >
              The most recent invocation was a <strong>dry run</strong> (mode=dry_run). It listed what would
              be claimed and claimed nothing, so it is not evidence that the scheduler is working.
            </div>
          )}
          <p className="kpi-meta">
            Cycle order: {health?.invocation.ordering.join(" → ") ?? "sla_evaluation → notification_delivery"}
            . SLA evaluation always precedes delivery.
          </p>
          {(health?.guidance ?? []).length > 0 && (
            <ul className="stacked-list" data-testid="scheduling-guidance">
              {(health?.guidance ?? []).map((line) => (
                <li key={line}>{line}</li>
              ))}
            </ul>
          )}
          <dl className="kpi-grid">
            <div className="kpi-card">
              <dt className="kpi-label">Succeeded (24h)</dt>
              <dd className="kpi-value">{totals.succeeded ?? 0}</dd>
              <div className="kpi-meta">Cycles that completed both steps</div>
            </div>
            <div className="kpi-card">
              <dt className="kpi-label">Failed (24h)</dt>
              <dd className="kpi-value">{totals.failed ?? 0}</dd>
              <div className="kpi-meta">Recorded in the window&apos;s row; retried within its budget</div>
            </div>
            <div className="kpi-card">
              <dt className="kpi-label">Abandoned (24h)</dt>
              <dd className="kpi-value">{totals.abandoned ?? 0}</dd>
              <div className="kpi-meta">A worker died holding the window</div>
            </div>
            <div className="kpi-card">
              <dt className="kpi-label">Queued deliveries</dt>
              <dd className="kpi-value">{health?.backlog.pending_notification_deliveries ?? 0}</dd>
              <div className="kpi-meta">What the next cycle would deliver</div>
            </div>
          </dl>
        </div>
      </div>

      {/* ── Schedules ───────────────────────────────────────────────────── */}
      <div className="card" data-testid="scheduling-schedules">
        <div className="card-header">
          <h2 className="card-title">
            <Timer size={18} aria-hidden="true" /> Schedules
          </h2>
          {canWrite && (
            <button
              type="button"
              className="btn"
              onClick={() => setShowCreate((value) => !value)}
              data-testid="scheduling-create-toggle"
            >
              <PlusCircle size={14} aria-hidden="true" /> New schedule
            </button>
          )}
        </div>
        <div className="card-body">
          {showCreate && canWrite && (
            <div className="form-grid" data-testid="scheduling-create-form">
              <label>
                Key
                <input
                  value={draft.schedule_key}
                  onChange={(event) => setDraft({ ...draft, schedule_key: event.target.value })}
                  data-testid="scheduling-create-key"
                />
              </label>
              <label>
                Name
                <input
                  value={draft.name}
                  onChange={(event) => setDraft({ ...draft, name: event.target.value })}
                  data-testid="scheduling-create-name"
                />
              </label>
              <label>
                Cadence
                <select
                  value={draft.cadence}
                  onChange={(event) =>
                    setDraft({ ...draft, cadence: event.target.value as "interval" | "daily" })
                  }
                  data-testid="scheduling-create-cadence"
                >
                  <option value="interval">Interval</option>
                  <option value="daily">Daily at a local time</option>
                </select>
              </label>
              <label>
                Timezone (IANA)
                <input
                  value={draft.timezone}
                  onChange={(event) => setDraft({ ...draft, timezone: event.target.value })}
                  data-testid="scheduling-create-timezone"
                />
              </label>
              {draft.cadence === "interval" ? (
                <label>
                  Interval (minutes)
                  <input
                    value={draft.interval_minutes}
                    onChange={(event) => setDraft({ ...draft, interval_minutes: event.target.value })}
                    data-testid="scheduling-create-interval"
                  />
                </label>
              ) : (
                <>
                  <label>
                    Local time (HH:MM)
                    <input
                      value={draft.daily_at}
                      onChange={(event) => setDraft({ ...draft, daily_at: event.target.value })}
                      data-testid="scheduling-create-daily-at"
                    />
                  </label>
                  <fieldset data-testid="scheduling-create-weekdays">
                    <legend>Days</legend>
                    {WEEKDAY_LABELS.map((label, index) => (
                      <label key={label}>
                        <input
                          type="checkbox"
                          checked={draft.weekdays.includes(index)}
                          onChange={(event) =>
                            setDraft({
                              ...draft,
                              weekdays: event.target.checked
                                ? [...draft.weekdays, index].sort()
                                : draft.weekdays.filter((day) => day !== index),
                            })
                          }
                        />
                        {label}
                      </label>
                    ))}
                  </fieldset>
                </>
              )}
              <label>
                Catch-up policy
                <select
                  value={draft.catch_up_policy}
                  onChange={(event) =>
                    setDraft({
                      ...draft,
                      catch_up_policy: event.target.value as "skip" | "run_once",
                    })
                  }
                  data-testid="scheduling-create-catchup"
                >
                  <option value="skip">Report missed windows, do not run them</option>
                  <option value="run_once">Run one missed window per tick</option>
                </select>
              </label>
              <label>
                Grace (seconds after the window opens)
                <input
                  value={draft.grace_seconds}
                  onChange={(event) => setDraft({ ...draft, grace_seconds: event.target.value })}
                />
              </label>
              <label>
                Max catch-up hours
                <input
                  value={draft.max_catchup_hours}
                  onChange={(event) => setDraft({ ...draft, max_catchup_hours: event.target.value })}
                />
              </label>
              <label>
                Max attempts per window
                <input
                  value={draft.max_attempts}
                  onChange={(event) => setDraft({ ...draft, max_attempts: event.target.value })}
                />
              </label>
              <label>
                Reason (recorded in the audit trail, 8+ characters)
                <input
                  value={draft.reason}
                  onChange={(event) => setDraft({ ...draft, reason: event.target.value })}
                  data-testid="scheduling-create-reason"
                />
              </label>
              <button
                type="button"
                className="btn btn-primary"
                disabled={busy}
                onClick={() => void create()}
                data-testid="scheduling-create-submit"
              >
                Create schedule
              </button>
            </div>
          )}

          {schedules.length === 0 ? (
            <p className="empty-state" data-testid="scheduling-empty">
              No schedules yet. Creating one records a cadence; it still needs something to invoke the
              tick before any window runs.
            </p>
          ) : (
            <table className="data-table" data-testid="scheduling-schedule-table">
              <thead>
                <tr>
                  <th>Schedule</th>
                  <th>State</th>
                  <th>Cadence</th>
                  <th>Latest window</th>
                  <th>Next window</th>
                  <th>Missed</th>
                  <th>Last execution</th>
                  {canWrite && <th>Change</th>}
                </tr>
              </thead>
              <tbody>
                {schedules.map((schedule) => (
                  <tr key={schedule.id} data-testid={`scheduling-row-${schedule.schedule_key}`}>
                    <td>
                      <strong>{schedule.name}</strong>
                      <div className="kpi-meta">
                        {schedule.schedule_key} · v{schedule.version}
                      </div>
                    </td>
                    <td>
                      <span className={scheduleStateBadgeClass(schedule.state)}>
                        {scheduleStateLabel(schedule.state)}
                      </span>
                    </td>
                    <td>{scheduleCadenceLabel(schedule)}</td>
                    <td>{windowLabel(schedule.latest_window?.window_key)}</td>
                    <td>{windowLabel(schedule.next_window?.window_key)}</td>
                    <td>
                      {schedule.missed_windows > 0 ? (
                        <span className="badge badge-warning" title="Reported, not invented as runs">
                          {schedule.missed_windows} window(s)
                        </span>
                      ) : (
                        "0"
                      )}
                    </td>
                    <td>
                      {schedule.last_execution ? (
                        <>
                          <span className={executionStatusBadgeClass(schedule.last_execution.status)}>
                            {executionStatusLabel(schedule.last_execution.status)}
                          </span>
                          <div className="kpi-meta">
                            {formatSchedulingTimestamp(schedule.last_execution.finished_at)} · attempt{" "}
                            {schedule.last_execution.attempt_count}/{schedule.last_execution.max_attempts}
                          </div>
                        </>
                      ) : (
                        <span className="kpi-meta">Never executed</span>
                      )}
                    </td>
                    {canWrite && (
                      <td>
                        <button
                          type="button"
                          className="btn"
                          disabled={busy}
                          onClick={() => void setEnabled(schedule, !schedule.enabled)}
                          data-testid={`scheduling-toggle-${schedule.schedule_key}`}
                        >
                          {schedule.enabled ? "Disable" : "Enable"}
                        </button>
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {canWrite && schedules.length > 0 && (
            <label className="form-grid" style={{ marginTop: 12 }}>
              Reason for enabling/disabling (8+ characters)
              <input
                value={changeReason}
                onChange={(event) => setChangeReason(event.target.value)}
                data-testid="scheduling-change-reason"
              />
            </label>
          )}
        </div>
      </div>

      {/* ── Executions ──────────────────────────────────────────────────── */}
      <div className="card" data-testid="scheduling-executions">
        <div className="card-header">
          <h2 className="card-title">
            <History size={18} aria-hidden="true" /> Window executions
          </h2>
          <label>
            Status
            <select
              value={statusFilter}
              onChange={(event) => setStatusFilter(event.target.value)}
              data-testid="scheduling-status-filter"
            >
              <option value="">All</option>
              <option value="claimed">Claimed</option>
              <option value="running">Running</option>
              <option value="succeeded">Succeeded</option>
              <option value="failed">Failed</option>
              <option value="abandoned">Abandoned</option>
              <option value="missed">Missed</option>
            </select>
          </label>
        </div>
        <div className="card-body">
          {executions.length === 0 ? (
            <p className="empty-state" data-testid="scheduling-executions-empty">
              No executions recorded. Nothing has claimed a window yet.
            </p>
          ) : (
            <table className="data-table" data-testid="scheduling-execution-table">
              <thead>
                <tr>
                  <th>Window</th>
                  <th>Status</th>
                  <th>Trigger</th>
                  <th>Attempt</th>
                  <th>SLA step</th>
                  <th>Delivery step</th>
                  <th>Next attempt</th>
                  <th>Detail</th>
                </tr>
              </thead>
              <tbody>
                {executions.map((row) => (
                  <tr key={row.id} data-testid={`scheduling-execution-${row.id}`}>
                    <td>{windowLabel(row.window_key)}</td>
                    <td>
                      <span className={executionStatusBadgeClass(row.status)}>
                        {executionStatusLabel(row.status)}
                      </span>
                    </td>
                    <td>{row.trigger}</td>
                    <td>
                      {row.attempt_count}/{row.max_attempts}
                    </td>
                    <td>{row.sla_status || "—"}</td>
                    <td>{row.delivery_status || "—"}</td>
                    <td>{formatSchedulingTimestamp(row.next_attempt_at)}</td>
                    <td>
                      {row.error_class ? (
                        <span className="kpi-meta">{row.error_class}</span>
                      ) : (
                        <span className="kpi-meta">
                          {formatSchedulingTimestamp(row.finished_at)}
                        </span>
                      )}
                      {canWrite && retryable(row) && (
                        <button
                          type="button"
                          className="btn"
                          disabled={busy}
                          onClick={() => {
                            setRetryTarget(row);
                            setRetryReason("");
                          }}
                          data-testid={`scheduling-retry-${row.id}`}
                        >
                          <RotateCcw size={13} aria-hidden="true" /> Retry
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}

          {retryTarget && canWrite && (
            <div className="form-grid" data-testid="scheduling-retry-form" style={{ marginTop: 12 }}>
              <p className="kpi-meta">
                Retrying {windowLabel(retryTarget.window_key)} re-uses the same row: the exactly-one-
                execution-per-window guarantee is unchanged.
              </p>
              <label>
                Reason (8+ characters)
                <input
                  value={retryReason}
                  onChange={(event) => setRetryReason(event.target.value)}
                  data-testid="scheduling-retry-reason"
                />
              </label>
              <button
                type="button"
                className="btn btn-primary"
                disabled={busy || retryReason.trim().length < 8}
                onClick={() => void retry()}
                data-testid="scheduling-retry-submit"
              >
                Request retry
              </button>
              <button type="button" className="btn" onClick={() => setRetryTarget(null)}>
                Cancel
              </button>
            </div>
          )}
        </div>
      </div>

      {/* ── Evidence and providers ──────────────────────────────────────── */}
      <div className="card" data-testid="scheduling-events">
        <div className="card-header">
          <h2 className="card-title">
            <Clock size={18} aria-hidden="true" /> Lifecycle evidence (append-only)
          </h2>
        </div>
        <div className="card-body">
          {events.length === 0 ? (
            <p className="empty-state">No scheduling events recorded.</p>
          ) : (
            <ul className="stacked-list">
              {events.map((event) => (
                <li key={event.id}>
                  <strong>{event.event_type}</strong> · {event.actor_role} ·{" "}
                  {formatSchedulingTimestamp(event.created_at)}
                  <div className="kpi-meta">{event.summary}</div>
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>

      <div className="card" data-testid="scheduling-providers">
        <div className="card-header">
          <h2 className="card-title">
            <PlayCircle size={18} aria-hidden="true" /> Scheduling providers
          </h2>
        </div>
        <div className="card-body">
          <p className="kpi-meta">{providers?.note}</p>
          <ul className="stacked-list">
            {(providers?.items ?? []).map((provider) => (
              <li key={provider.key} data-testid={`scheduling-provider-${provider.key}`}>
                <strong>{provider.label}</strong>{" "}
                {provider.key === providers?.default && <span className="badge">default</span>}{" "}
                {provider.available_on_current_hosting === false && (
                  <span className="badge badge-warning">not available on this hosting</span>
                )}
                <div className="kpi-meta">{provider.notes}</div>
                <div className="kpi-meta">Cost assumption: {provider.cost_assumption}</div>
                <div className="kpi-meta">
                  Invocation: <code>{provider.invocation}</code>
                </div>
              </li>
            ))}
          </ul>
        </div>
      </div>

      {loading && (
        <p className="kpi-meta" data-testid="scheduling-loading">
          Loading scheduling state…
        </p>
      )}
      {health && !health.provider.configured && (
        <div className="banner banner-warning" role="status" data-testid="scheduling-not-configured">
          <XCircle size={15} aria-hidden="true" /> No provider configured: windows will be reported as
          missed until something invokes the tick.
        </div>
      )}
    </div>
  );
};
