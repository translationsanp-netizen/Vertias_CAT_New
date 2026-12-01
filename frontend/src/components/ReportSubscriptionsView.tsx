import { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  CalendarClock,
  CheckCircle2,
  Clock,
  Eye,
  History,
  PauseCircle,
  PlayCircle,
  PlusCircle,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  Timer,
  XCircle,
} from "lucide-react";
import { api } from "../api/client";
import { ApiClientError } from "../types/cat";
import type {
  ReportDeliveryState,
  ReportSubscriptionCatalogueResponse,
  ReportSubscriptionDefinitionPayload,
  ReportSubscriptionDto,
  ReportSubscriptionEventDto,
  ReportSubscriptionExecutionDto,
  ReportSubscriptionHealthResponse,
  ReportSubscriptionPreviewResponse,
  ReportSubscriptionStatus,
} from "../types/cat";

/* ── Presentation helpers (exported so the UI tests can pin the wording) ──── */

/**
 * The label for a delivery state.
 *
 * The whole point of this function is that **there is no `Sent` for a queued or disabled channel**. A
 * deployment with no email transport produces `deferred`, and the UI says so in words rather than showing a
 * green tick over a message that was never accepted by anything.
 */
export function deliveryStateLabel(state: ReportDeliveryState | string | undefined): string {
  switch (state) {
    case "delivered":
      return "Delivered";
    case "pending":
      return "Queued";
    case "processing":
      return "Delivering";
    case "retryable_failed":
      return "Retrying";
    case "failed":
      return "Failed";
    case "suppressed":
      return "Not sent (preference)";
    case "unknown":
      return "Unconfirmed — needs review";
    case "deferred":
      return "Deferred — no transport configured";
    case "disabled":
      return "Disabled";
    case "withheld":
      return "Withheld";
    case "partial":
      return "Partially delivered";
    case "not_run":
    default:
      return "Never executed";
  }
}

export function deliveryStateBadgeClass(state: ReportDeliveryState | string | undefined): string {
  switch (state) {
    case "delivered":
      return "badge badge-success";
    case "pending":
    case "processing":
    case "partial":
      return "badge badge-blue";
    case "failed":
    case "unknown":
      return "badge badge-danger";
    case "deferred":
    case "retryable_failed":
      return "badge badge-warning";
    case "suppressed":
    case "disabled":
    case "withheld":
    case "not_run":
    default:
      return "badge";
  }
}

export function subscriptionStatusBadgeClass(status: ReportSubscriptionStatus | string): string {
  switch (status) {
    case "active":
      return "badge badge-success";
    case "paused":
      return "badge badge-warning";
    case "revoked":
      return "badge badge-danger";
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
      return "Abandoned (worker died)";
    case "skipped_overlap":
      return "Skipped (overlap)";
    case "missed":
      return "Missed — nothing invoked the tick";
    case "withheld":
      return "Withheld (report revoked)";
    case "deferred":
      return "Deferred";
    default:
      return status ? status : "Unknown";
  }
}

/**
 * The one-line truth about whether a subscription will actually run.
 *
 * "Active" alone is not the answer: the platform starts no scheduler, so an active subscription on a
 * deployment nobody invokes produces missed windows. This line states that, and it is what the UI shows in
 * the list rather than a bare status chip.
 */
/**
 * What actually last happened, in one sentence.
 *
 * The trap this avoids: a **dry run** succeeds, writes a heartbeat, and would otherwise read as "the worker
 * ran". It claimed nothing and generated nothing, so this line says exactly that — and when nothing has ever
 * run, it says so instead of showing an empty space that looks like health.
 */
export function lastInvocationLine(
  health: ReportSubscriptionHealthResponse | null,
): string {
  if (!health) return "No invocation evidence loaded.";
  const real = health.last_tick;
  const newest = health.last_invocation;
  if (!newest) {
    return "No invocation of the reporting tick has been recorded. This is not a healthy silence: nothing has run.";
  }
  if (newest.is_dry_run) {
    return (
      `The most recent invocation was a dry run (${newest.mode}) at ${formatInstant(newest.started_at)}: ` +
      "it claimed and generated nothing, so it is not evidence that reporting works."
    );
  }
  const when = formatInstant(newest.finished_at || newest.started_at);
  const outcome = newest.status === "succeeded" ? "succeeded" : `ended ${newest.status}`;
  return (
    `The most recent reporting pass ${outcome} at ${when}: ` +
    `${newest.executions_completed} report(s) produced, ${newest.missed_windows} window(s) missed.` +
    (real && real.verified ? " Verified within the freshness window." : " Not verified as fresh.")
  );
}

export function subscriptionConditionLine(subscription: ReportSubscriptionDto): string {
  if (subscription.status === "revoked") {
    return "Revoked. This subscription will never run again and cannot be resumed.";
  }
  if (subscription.status === "paused") {
    return "Paused. Windows that fall while paused are recorded as missed, not queued.";
  }
  return (
    subscription.condition ||
    "Active. Runs only when the reporting tick is invoked; the platform starts no scheduler of its own."
  );
}

/** Whether a control should be offered. Derived from the API's declared authority, never guessed. */
export function can(
  catalogue: ReportSubscriptionCatalogueResponse | null,
  capability:
    | "manage"
    | "manuallyRun"
    | "pauseResumeRevoke"
    | "organisationWide"
    | "projectScoped",
): boolean {
  if (!catalogue) return false;
  const authority = catalogue.authority;
  switch (capability) {
    case "manage":
      return authority.can_manage_project_scoped || authority.can_manage_organisation_wide;
    case "manuallyRun":
      return authority.can_manually_run;
    case "pauseResumeRevoke":
      return authority.can_pause_resume_revoke;
    case "organisationWide":
      return authority.can_manage_organisation_wide;
    case "projectScoped":
      return authority.can_manage_project_scoped;
    default:
      return false;
  }
}

const CHANNEL_LABELS: Record<string, string> = { in_app: "In-app", email: "Email" };

function formatInstant(value: string | null | undefined): string {
  if (!value) return "—";
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return value;
  return parsed.toLocaleString(undefined, {
    year: "numeric",
    month: "short",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

/* ── Draft state for the create/edit form ─────────────────────────────────── */

interface DraftState {
  subscriptionKey: string;
  name: string;
  description: string;
  reportKind: string;
  projectId: string;
  sections: string[];
  windowPreset: string;
  windowDays: number;
  windowEndOffsetDays: number;
  cadence: string;
  timezone: string;
  dailyAt: string;
  weekdays: number[];
  dayOfMonth: number;
  channels: string[];
  recipientMode: string;
  recipients: string;
  recipientsRole: string[];
}

const EMPTY_DRAFT: DraftState = {
  subscriptionKey: "",
  name: "",
  description: "",
  reportKind: "executive",
  projectId: "",
  sections: [],
  windowPreset: "calendar_month",
  windowDays: 30,
  windowEndOffsetDays: 0,
  cadence: "monthly",
  timezone: "UTC",
  dailyAt: "06:00",
  weekdays: [0],
  dayOfMonth: 1,
  channels: ["in_app"],
  recipientMode: "explicit",
  recipients: "",
  recipientsRole: [],
};

function draftToPayload(draft: DraftState): ReportSubscriptionDefinitionPayload {
  return {
    subscription_key: draft.subscriptionKey.trim(),
    name: draft.name.trim(),
    description: draft.description.trim(),
    report_kind: draft.reportKind,
    project_id: draft.projectId.trim() || null,
    sections: draft.sections.length ? draft.sections : null,
    window_preset: draft.windowPreset,
    window_days: draft.windowDays,
    window_end_offset_days: draft.windowEndOffsetDays,
    cadence: draft.cadence,
    timezone: draft.timezone,
    daily_at: draft.dailyAt,
    weekdays: draft.cadence === "weekly" ? draft.weekdays : null,
    day_of_month: draft.cadence === "monthly" ? draft.dayOfMonth : null,
    channels: draft.channels,
    recipient_mode: draft.recipientMode,
    recipients:
      draft.recipientMode === "explicit"
        ? draft.recipients
            .split(/[\s,]+/)
            .map((entry) => entry.trim())
            .filter(Boolean)
        : draft.recipientsRole,
  };
}

function draftFromSubscription(subscription: ReportSubscriptionDto): DraftState {
  return {
    ...EMPTY_DRAFT,
    subscriptionKey: subscription.subscription_key,
    name: subscription.name,
    description: subscription.description,
    reportKind: subscription.report_kind,
    projectId: subscription.project_id ?? "",
    sections: subscription.sections,
    windowPreset: subscription.period.window_preset,
    windowDays: subscription.period.window_days,
    windowEndOffsetDays: subscription.period.window_end_offset_days,
    cadence: subscription.cadence,
    timezone: subscription.timezone,
    channels: subscription.channels,
    recipientMode: subscription.recipient_mode,
    recipients: subscription.recipient_mode === "explicit" ? subscription.recipients.join(", ") : "",
    recipientsRole: subscription.recipient_mode === "role" ? subscription.recipients : [],
  };
}

/* ── Sub-components ───────────────────────────────────────────────────────── */

function ChannelStateChips({ detail }: { detail: ReportSubscriptionDto["channels_detail"] }) {
  if (!detail.length) return null;
  return (
    <span className="inline-chips" data-testid="subscription-channel-states">
      {detail.map((entry) => (
        <span
          key={entry.channel}
          className={deliveryStateBadgeClass(entry.state)}
          title={entry.label}
          data-testid={`subscription-channel-${entry.channel}`}
          data-state={entry.state}
        >
          {CHANNEL_LABELS[entry.channel] ?? entry.channel}: {deliveryStateLabel(entry.state)}
        </span>
      ))}
    </span>
  );
}

function ExecutionRow({ execution }: { execution: ReportSubscriptionExecutionDto }) {
  return (
    <tr data-testid="subscription-execution-row">
      <td>
        <code>{execution.report_window_key}</code>
        <div className="kpi-meta">{execution.trigger}</div>
      </td>
      <td>{formatInstant(execution.window_start_at)}</td>
      <td>
        <span className={execution.status === "succeeded" ? "badge badge-success" : "badge"}>
          {executionStatusLabel(execution.status)}
        </span>
        {execution.error_class && <div className="kpi-meta">error: {execution.error_class}</div>}
      </td>
      <td>
        <span className={deliveryStateBadgeClass(execution.delivery.state)}>
          {deliveryStateLabel(execution.delivery.state)}
        </span>
        <div className="kpi-meta">
          {execution.recipient_counts.authorized}/{execution.recipient_counts.requested} recipient(s)
          authorised
          {execution.recipient_counts.denied > 0 && (
            <> · {execution.recipient_counts.denied} refused</>
          )}
        </div>
      </td>
      <td>
        {execution.attempt_count}/{execution.max_attempts}
        {execution.next_attempt_at && (
          <div className="kpi-meta">next retry {formatInstant(execution.next_attempt_at)}</div>
        )}
      </td>
      <td>
        {execution.snapshot_id ? (
          <a href="/reports" className="link" data-testid="execution-snapshot-link">
            Open report
          </a>
        ) : (
          <span className="kpi-meta">no report produced</span>
        )}
      </td>
    </tr>
  );
}

/* ── Main view ────────────────────────────────────────────────────────────── */

export function ReportSubscriptionsView({
  currentRole,
}: {
  /** The signed-in role, shown for context only. It never gates a control: the API catalogue does, so a
   *  control the service would refuse cannot be rendered from a stale client-side role. */
  currentRole?: string;
}) {
  const [catalogue, setCatalogue] = useState<ReportSubscriptionCatalogueResponse | null>(null);
  const [health, setHealth] = useState<ReportSubscriptionHealthResponse | null>(null);
  const [items, setItems] = useState<ReportSubscriptionDto[]>([]);
  const [selected, setSelected] = useState<ReportSubscriptionDto | null>(null);
  const [executions, setExecutions] = useState<ReportSubscriptionExecutionDto[]>([]);
  const [events, setEvents] = useState<ReportSubscriptionEventDto[]>([]);
  const [preview, setPreview] = useState<ReportSubscriptionPreviewResponse | null>(null);
  const [draft, setDraft] = useState<DraftState>(EMPTY_DRAFT);
  const [editing, setEditing] = useState<ReportSubscriptionDto | null>(null);
  const [busy, setBusy] = useState<string>("");
  const [error, setError] = useState<string>("");
  const [notice, setNotice] = useState<string>("");
  const [reason, setReason] = useState<string>("");

  const describeError = useCallback((exc: unknown): string => {
    if (exc instanceof ApiClientError) {
      const detail = (exc as unknown as { detail?: string }).detail;
      return detail || exc.message;
    }
    return exc instanceof Error ? exc.message : "Unexpected error.";
  }, []);

  const loadList = useCallback(async () => {
    const response = await api.listReportSubscriptions({ limit: 100 });
    setItems(response.items);
    return response.items;
  }, []);

  const loadDetail = useCallback(async (subscriptionId: string) => {
    const [detail, executionPage, eventPage] = await Promise.all([
      api.getReportSubscription(subscriptionId),
      api.listReportSubscriptionExecutions(subscriptionId, { limit: 25 }),
      api.listReportSubscriptionEvents(subscriptionId, { limit: 25 }),
    ]);
    setSelected(detail);
    setExecutions(executionPage.items);
    setEvents(eventPage.items);
  }, []);

  const refreshAll = useCallback(async () => {
    setError("");
    try {
      const [catalogueResponse, healthResponse] = await Promise.all([
        api.getReportSubscriptionCatalogue(),
        api.getReportSubscriptionHealth(),
      ]);
      setCatalogue(catalogueResponse);
      setHealth(healthResponse);
      const rows = await loadList();
      if (selected) {
        const stillThere = rows.find((row) => row.id === selected.id);
        if (stillThere) await loadDetail(selected.id);
        else setSelected(null);
      }
    } catch (exc) {
      setError(describeError(exc));
    }
  }, [describeError, loadDetail, loadList, selected]);

  useEffect(() => {
    void refreshAll();
    // Intentionally once on mount; every later refresh is explicit so a stale poll cannot overwrite an edit.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const act = useCallback(
    async (label: string, action: () => Promise<void>) => {
      setBusy(label);
      setError("");
      setNotice("");
      try {
        await action();
      } catch (exc) {
        setError(describeError(exc));
      } finally {
        setBusy("");
      }
    },
    [describeError],
  );

  const handlePreviewDraft = useCallback(async () => {
    await act("preview", async () => {
      const response = await api.previewReportSubscriptionDraft(draftToPayload(draft));
      setPreview(response);
      setNotice("Preview computed. Nothing was saved or scheduled.");
    });
  }, [act, draft]);

  const handleSave = useCallback(async () => {
    await act("save", async () => {
      if (reason.trim().length < 8) {
        throw new Error("A reason of at least 8 characters is required for every change.");
      }
      if (editing) {
        const payload = draftToPayload(draft);
        const { subscription_key: _ignored, ...changes } = payload;
        const updated = await api.updateReportSubscription(editing.id, {
          reason: reason.trim(),
          expected_version: editing.version,
          changes,
        });
        setSelected(updated);
        setNotice(`Saved. The subscription is now version ${updated.version}.`);
      } else {
        const created = await api.createReportSubscription({
          ...draftToPayload(draft),
          reason: reason.trim(),
        });
        setSelected(created);
        setNotice(
          "Created. It will run when the reporting tick is invoked — this platform starts no scheduler of its own.",
        );
      }
      setEditing(null);
      setReason("");
      setPreview(null);
      await refreshAll();
      if (selected?.id) await loadDetail(selected.id);
    });
  }, [act, draft, editing, loadDetail, reason, refreshAll, selected?.id]);

  const handleTransition = useCallback(
    async (target: "pause" | "resume" | "revoke" | "run") => {
      if (!selected) return;
      await act(target, async () => {
        if (reason.trim().length < 8) {
          throw new Error("A reason of at least 8 characters is required for this action.");
        }
        if (target === "pause") await api.pauseReportSubscription(selected.id, reason.trim());
        if (target === "resume") await api.resumeReportSubscription(selected.id, reason.trim());
        if (target === "revoke") await api.revokeReportSubscription(selected.id, reason.trim());
        if (target === "run") {
          const queued = await api.runReportSubscription(selected.id, reason.trim());
          setNotice(
            `Queued window ${queued.report_window_key} for the reporting tick. Nothing was generated by ` +
              `this request; the execution history will record the outcome.`,
          );
        }
        if (target !== "run") setNotice(`Recorded: ${target}. The change is attributed to you in the ledger.`);
        setReason("");
        await refreshAll();
        await loadDetail(selected.id);
      });
    },
    [act, loadDetail, reason, refreshAll, selected],
  );

  const allowedKinds = useMemo(
    () => (catalogue?.report_kinds ?? []).filter((kind) => kind.authorable),
    [catalogue],
  );
  const selectedKind = useMemo(
    () => catalogue?.report_kinds.find((kind) => kind.key === draft.reportKind) ?? null,
    [catalogue, draft.reportKind],
  );
  const manage = can(catalogue, "manage");

  return (
    <div className="page-stack" data-testid="report-subscriptions-view">
      <div className="page-header">
        <div>
          <h1 className="page-title">
            <CalendarClock size={20} aria-hidden="true" /> Scheduled reporting
          </h1>
          <p className="page-subtitle">
            Subscriptions are governance, not a data store: every report they produce is a frozen Phase 22
            snapshot, and every delivery goes through the platform&apos;s own outbox.
            {currentRole && (
              <>
                {" "}
                Signed in as <strong>{currentRole}</strong>; the controls below come from the service&apos;s
                own authority declaration, not from this page.
              </>
            )}
          </p>
        </div>
        <div className="inline-chips">
          <button
            type="button"
            className="btn"
            onClick={() => void refreshAll()}
            disabled={Boolean(busy)}
            data-testid="subscriptions-refresh"
          >
            <RefreshCw size={14} aria-hidden="true" /> Refresh
          </button>
          {manage && (
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => {
                setEditing(null);
                setDraft(EMPTY_DRAFT);
                setPreview(null);
                setSelected(null);
                setNotice("");
                setError("");
              }}
              data-testid="subscriptions-new"
            >
              <PlusCircle size={14} aria-hidden="true" /> New subscription
            </button>
          )}
        </div>
      </div>

      {error && (
        <div className="banner banner-danger" role="alert" data-testid="subscriptions-error">
          <AlertTriangle size={15} aria-hidden="true" /> {error}
        </div>
      )}
      {notice && (
        <div className="banner banner-success" role="status" data-testid="subscriptions-notice">
          <CheckCircle2 size={15} aria-hidden="true" /> {notice}
        </div>
      )}

      {/* ── Honest execution state ──────────────────────────────────────── */}
      <div className="card" data-testid="subscriptions-health">
        <div className="card-header">
          <h2 className="card-title">
            <ShieldCheck size={18} aria-hidden="true" /> Is anything actually running this?
          </h2>
        </div>
        <div className="card-body">
          <div className="banner banner-warning" role="status" data-testid="subscriptions-no-scheduler">
            This platform installs no scheduler and runs no background loop. A subscription produces a report
            only when an operator or an external scheduler invokes{" "}
            <code>{health?.invocation ?? "python -m app.workers.reporting --once"}</code>.
          </div>
          <p className="kpi-meta" data-testid="subscriptions-email-state">
            Email channel: <strong>{deliveryStateLabel(health && !health.email_configured ? "deferred" : health?.email_channel_state)}</strong>
            {health && !health.email_configured && (
              <>
                {" "}
                — no transport is configured in this deployment, so email deliveries stay queued and are
                never reported as sent.
              </>
            )}
          </p>
          <p className="kpi-meta" data-testid="subscriptions-last-invocation">
            {lastInvocationLine(health)}
          </p>
          <dl className="kpi-grid">
            <div className="kpi-card">
              <dt className="kpi-label">Active subscriptions</dt>
              <dd className="kpi-value">{health?.subscriptions.active ?? 0}</dd>
              <div className="kpi-meta">Paused and revoked are counted separately</div>
            </div>
            <div className="kpi-card">
              <dt className="kpi-label">Reports produced</dt>
              <dd className="kpi-value">{health?.execution_counts.succeeded ?? 0}</dd>
              <div className="kpi-meta">Executions that generated a stored report</div>
            </div>
            <div className="kpi-card">
              <dt className="kpi-label">Missed windows</dt>
              <dd className="kpi-value">{health?.execution_counts.missed ?? 0}</dd>
              <div className="kpi-meta">Windows that elapsed with no invocation — recorded, not hidden</div>
            </div>
            <div className="kpi-card">
              <dt className="kpi-label">Failed</dt>
              <dd className="kpi-value">{health?.execution_counts.failed ?? 0}</dd>
              <div className="kpi-meta">Retried within each subscription&apos;s budget</div>
            </div>
          </dl>
          {(health?.notes ?? []).length > 0 && (
            <ul className="stacked-list" data-testid="subscriptions-health-notes">
              {(health?.notes ?? []).map((line) => (
                <li key={line}>{line}</li>
              ))}
            </ul>
          )}
        </div>
      </div>

      {/* ── List ─────────────────────────────────────────────────────────── */}
      <div className="card" data-testid="subscriptions-list">
        <div className="card-header">
          <h2 className="card-title">
            <History size={18} aria-hidden="true" /> Subscriptions
          </h2>
        </div>
        <div className="card-body">
          {items.length === 0 ? (
            <p className="empty-state" data-testid="subscriptions-empty">
              No subscriptions yet. A subscription is a standing instruction: it needs an explicit report
              kind, period, cadence and authorised audience before it can be enabled.
            </p>
          ) : (
            <table className="data-table">
              <thead>
                <tr>
                  <th>Name</th>
                  <th>Report</th>
                  <th>Cadence</th>
                  <th>Next run</th>
                  <th>Last delivery</th>
                  <th>State</th>
                </tr>
              </thead>
              <tbody>
                {items.map((row) => (
                  <tr
                    key={row.id}
                    onClick={() => void loadDetail(row.id)}
                    data-testid="subscription-row"
                    style={{ cursor: "pointer" }}
                  >
                    <td>
                      <strong>{row.name}</strong>
                      <div className="kpi-meta">
                        <code>{row.subscription_key}</code>
                      </div>
                    </td>
                    <td>
                      {row.report_label}
                      <div className="kpi-meta">{row.period.description}</div>
                    </td>
                    <td>
                      {row.cadence}
                      <div className="kpi-meta">{row.timezone}</div>
                    </td>
                    <td>{formatInstant(row.next_window_at)}</td>
                    <td>
                      <span className={deliveryStateBadgeClass(row.delivery.state)}>
                        {deliveryStateLabel(row.delivery.state)}
                      </span>
                      <div className="kpi-meta">
                        <ChannelStateChips detail={row.channels_detail} />
                      </div>
                    </td>
                    <td>
                      <span className={subscriptionStatusBadgeClass(row.status)}>
                        {row.status_label}
                      </span>
                      {row.retry && (
                        <div className="kpi-meta" data-testid="subscription-retry-note">
                          Retry {row.retry.attempt_count}/{row.retry.max_attempts} at{" "}
                          {formatInstant(row.retry.next_attempt_at)}
                        </div>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </div>

      {/* ── Detail ───────────────────────────────────────────────────────── */}
      {selected && (
        <div className="card" data-testid="subscription-detail">
          <div className="card-header">
            <h2 className="card-title">
              <Timer size={18} aria-hidden="true" /> {selected.name}
            </h2>
            <span className={subscriptionStatusBadgeClass(selected.status)}>
              {selected.status_label}
            </span>
          </div>
          <div className="card-body">
            <p className="kpi-meta" data-testid="subscription-condition">
              {subscriptionConditionLine(selected)}
            </p>
            <dl className="kpi-grid">
              <div className="kpi-card">
                <dt className="kpi-label">Report</dt>
                <dd className="kpi-value">{selected.report_label}</dd>
                <div className="kpi-meta">{selected.period.description}</div>
              </div>
              <div className="kpi-card">
                <dt className="kpi-label">Cadence</dt>
                <dd className="kpi-value">{selected.cadence}</dd>
                <div className="kpi-meta">{selected.cadence_summary ?? selected.timezone}</div>
              </div>
              <div className="kpi-card">
                <dt className="kpi-label">Next window</dt>
                <dd className="kpi-value">{formatInstant(selected.next_window_at)}</dd>
                <div className="kpi-meta">{selected.next_window?.window_key ?? "—"}</div>
              </div>
              <div className="kpi-card">
                <dt className="kpi-label">Last delivery</dt>
                <dd className="kpi-value">{deliveryStateLabel(selected.delivery.state)}</dd>
                <div className="kpi-meta">
                  <ChannelStateChips detail={selected.channels_detail} />
                </div>
              </div>
            </dl>

            {selected.audience_detail && selected.audience_detail.length > 0 && (
              <div data-testid="subscription-audience">
                <h3 className="card-subtitle">Audience, checked now</h3>
                <p className="kpi-meta">
                  {selected.audience?.authorized ?? 0} of {selected.audience?.requested ?? 0} recipient(s)
                  are authorised right now. Authorisation is re-checked when the report is generated and
                  again when each delivery is attempted.
                </p>
                <ul className="stacked-list">
                  {selected.audience_detail.map((verdict) => (
                    <li key={verdict.user_id} data-testid="subscription-audience-row">
                      <span className={verdict.authorized ? "badge badge-success" : "badge badge-warning"}>
                        {verdict.verdict_label}
                      </span>{" "}
                      {verdict.display_name || verdict.user_id} ({verdict.role || "unknown"})
                      {verdict.authorized && !verdict.email_eligible && (
                        <span className="kpi-meta"> — in-app only (email is not enabled for this role)</span>
                      )}
                    </li>
                  ))}
                </ul>
              </div>
            )}

            {(manage || can(catalogue, "manuallyRun")) && selected.status !== "revoked" && (
              <div className="inline-chips" data-testid="subscription-actions">
                <input
                  className="input"
                  placeholder="Reason (required, at least 8 characters)"
                  value={reason}
                  onChange={(event) => setReason(event.target.value)}
                  data-testid="subscription-reason"
                  aria-label="Reason for this change"
                />
                {can(catalogue, "pauseResumeRevoke") && selected.status === "active" && (
                  <button
                    type="button"
                    className="btn"
                    disabled={Boolean(busy)}
                    onClick={() => void handleTransition("pause")}
                    data-testid="subscription-pause"
                  >
                    <PauseCircle size={14} aria-hidden="true" /> Pause
                  </button>
                )}
                {can(catalogue, "pauseResumeRevoke") && selected.status === "paused" && (
                  <button
                    type="button"
                    className="btn"
                    disabled={Boolean(busy)}
                    onClick={() => void handleTransition("resume")}
                    data-testid="subscription-resume"
                  >
                    <PlayCircle size={14} aria-hidden="true" /> Resume
                  </button>
                )}
                {can(catalogue, "manuallyRun") && (
                  <button
                    type="button"
                    className="btn"
                    disabled={Boolean(busy)}
                    onClick={() => void handleTransition("run")}
                    data-testid="subscription-run"
                  >
                    <PlayCircle size={14} aria-hidden="true" /> Run now (queues a window)
                  </button>
                )}
                {can(catalogue, "pauseResumeRevoke") && (
                  <button
                    type="button"
                    className="btn btn-danger"
                    disabled={Boolean(busy)}
                    onClick={() => void handleTransition("revoke")}
                    data-testid="subscription-revoke"
                  >
                    <XCircle size={14} aria-hidden="true" /> Revoke
                  </button>
                )}
              </div>
            )}
            {selected.status === "revoked" && (
              <div className="banner banner-danger" role="status" data-testid="subscription-revoked-banner">
                Revoked {formatInstant(selected.revoked_at)}: {selected.revoked_reason || "no reason recorded"}
                . A revoked subscription is terminal; author a new one instead.
              </div>
            )}

            <h3 className="card-subtitle">Execution history</h3>
            {executions.length === 0 ? (
              <p className="empty-state" data-testid="subscriptions-no-executions">
                No executions recorded. This does not mean the subscription is healthy: it means nothing has
                invoked the tick for one of its windows yet.
              </p>
            ) : (
              <table className="data-table" data-testid="subscription-executions">
                <thead>
                  <tr>
                    <th>Window</th>
                    <th>Scheduled for</th>
                    <th>Status</th>
                    <th>Delivery</th>
                    <th>Attempts</th>
                    <th>Report</th>
                  </tr>
                </thead>
                <tbody>
                  {executions.map((execution) => (
                    <ExecutionRow key={execution.id} execution={execution} />
                  ))}
                </tbody>
              </table>
            )}

            <h3 className="card-subtitle">Governance ledger</h3>
            {events.length === 0 ? (
              <p className="empty-state" data-testid="subscriptions-no-events">
                No events recorded yet.
              </p>
            ) : (
              <ul className="stacked-list" data-testid="subscription-events">
                {events.map((event) => (
                  <li key={event.id}>
                    <code>{event.event}</code> — {event.summary}
                    <div className="kpi-meta">
                      {formatInstant(event.created_at)}
                      {" · "}
                      {event.actor_id ? `actor ${event.actor_id.slice(0, 8)}` : "system (no human actor)"}
                    </div>
                  </li>
                ))}
              </ul>
            )}

            <div className="inline-chips">
              <button
                type="button"
                className="btn"
                disabled={Boolean(busy)}
                onClick={() =>
                  void act("preview", async () => {
                    const response = await api.previewReportSubscription(selected.id);
                    setPreview(response);
                    setNotice("Preview computed. Nothing was claimed or generated.");
                  })
                }
                data-testid="subscription-preview"
              >
                <Eye size={14} aria-hidden="true" /> Preview next windows
              </button>
              {manage && (
                <button
                  type="button"
                  className="btn"
                  onClick={() => {
                    setEditing(selected);
                    setDraft(draftFromSubscription(selected));
                    setPreview(null);
                    setNotice("");
                  }}
                  data-testid="subscription-edit"
                >
                  Edit
                </button>
              )}
            </div>
          </div>
        </div>
      )}

      {/* ── Create / edit with configuration preview ─────────────────────── */}
      {(manage || editing) && (
        <div className="card" data-testid="subscription-form">
          <div className="card-header">
            <h2 className="card-title">
              <Clock size={18} aria-hidden="true" />
              {editing ? `Edit ${editing.name}` : "New subscription"}
            </h2>
          </div>
          <div className="card-body">
            <div className="form-grid">
              <label className="field">
                <span className="field-label">Key</span>
                <input
                  className="input"
                  value={draft.subscriptionKey}
                  onChange={(event) => setDraft({ ...draft, subscriptionKey: event.target.value })}
                  disabled={Boolean(editing)}
                  data-testid="draft-key"
                  placeholder="monthly-exec"
                />
              </label>
              <label className="field">
                <span className="field-label">Name</span>
                <input
                  className="input"
                  value={draft.name}
                  onChange={(event) => setDraft({ ...draft, name: event.target.value })}
                  data-testid="draft-name"
                />
              </label>
              <label className="field">
                <span className="field-label">Report kind</span>
                <select
                  className="input"
                  value={draft.reportKind}
                  onChange={(event) =>
                    setDraft({ ...draft, reportKind: event.target.value, sections: [] })
                  }
                  data-testid="draft-kind"
                >
                  {allowedKinds.map((kind) => (
                    <option key={kind.key} value={kind.key}>
                      {kind.label}
                    </option>
                  ))}
                </select>
                {selectedKind?.project_scoped && (
                  <span className="field-hint">This kind is project-scoped: a project id is required.</span>
                )}
              </label>
              <label className="field">
                <span className="field-label">Project id {selectedKind?.project_scoped ? "" : "(optional)"}</span>
                <input
                  className="input"
                  value={draft.projectId}
                  onChange={(event) => setDraft({ ...draft, projectId: event.target.value })}
                  data-testid="draft-project"
                />
              </label>
              <label className="field">
                <span className="field-label">Reporting period</span>
                <select
                  className="input"
                  value={draft.windowPreset}
                  onChange={(event) => setDraft({ ...draft, windowPreset: event.target.value })}
                  data-testid="draft-period"
                >
                  {(catalogue?.window_presets ?? ["calendar_month", "relative"]).map((preset) => (
                    <option key={preset} value={preset}>
                      {preset}
                    </option>
                  ))}
                </select>
              </label>
              <label className="field">
                <span className="field-label">Cadence</span>
                <select
                  className="input"
                  value={draft.cadence}
                  onChange={(event) => setDraft({ ...draft, cadence: event.target.value })}
                  data-testid="draft-cadence"
                >
                  {(catalogue?.cadences ?? ["daily", "weekly", "monthly"]).map((cadence) => (
                    <option key={cadence} value={cadence}>
                      {cadence}
                    </option>
                  ))}
                </select>
              </label>
              <label className="field">
                <span className="field-label">Timezone</span>
                <input
                  className="input"
                  value={draft.timezone}
                  onChange={(event) => setDraft({ ...draft, timezone: event.target.value })}
                  data-testid="draft-timezone"
                />
              </label>
              <label className="field">
                <span className="field-label">Run at (HH:MM)</span>
                <input
                  className="input"
                  value={draft.dailyAt}
                  onChange={(event) => setDraft({ ...draft, dailyAt: event.target.value })}
                  data-testid="draft-daily-at"
                />
              </label>
              {draft.cadence === "monthly" && (
                <label className="field">
                  <span className="field-label">Day of month</span>
                  <input
                    className="input"
                    type="number"
                    min={1}
                    max={31}
                    value={draft.dayOfMonth}
                    onChange={(event) =>
                      setDraft({ ...draft, dayOfMonth: Number(event.target.value) || 1 })
                    }
                    data-testid="draft-day-of-month"
                  />
                  <span className="field-hint">
                    A day that does not exist in a shorter month runs on that month&apos;s last day.
                  </span>
                </label>
              )}
              <label className="field">
                <span className="field-label">Channels</span>
                <select
                  className="input"
                  multiple
                  value={draft.channels}
                  onChange={(event) =>
                    setDraft({
                      ...draft,
                      channels: Array.from(event.target.selectedOptions, (option) => option.value),
                    })
                  }
                  data-testid="draft-channels"
                >
                  {(catalogue?.channels ?? ["in_app", "email"]).map((channel) => (
                    <option key={channel} value={channel}>
                      {CHANNEL_LABELS[channel] ?? channel}
                    </option>
                  ))}
                </select>
                {!catalogue?.authority.role && null}
              </label>
              <label className="field">
                <span className="field-label">Recipient mode</span>
                <select
                  className="input"
                  value={draft.recipientMode}
                  onChange={(event) => setDraft({ ...draft, recipientMode: event.target.value })}
                  data-testid="draft-recipient-mode"
                >
                  {(catalogue?.recipient_modes ?? ["explicit", "role"]).map((mode) => (
                    <option key={mode} value={mode}>
                      {mode}
                    </option>
                  ))}
                </select>
              </label>
              {draft.recipientMode === "explicit" ? (
                <label className="field">
                  <span className="field-label">Recipient user ids (comma separated)</span>
                  <input
                    className="input"
                    value={draft.recipients}
                    onChange={(event) => setDraft({ ...draft, recipients: event.target.value })}
                    data-testid="draft-recipients"
                  />
                </label>
              ) : (
                <label className="field">
                  <span className="field-label">Role audiences</span>
                  <select
                    className="input"
                    multiple
                    value={draft.recipientsRole}
                    onChange={(event) =>
                      setDraft({
                        ...draft,
                        recipientsRole: Array.from(
                          event.target.selectedOptions,
                          (option) => option.value,
                        ),
                      })
                    }
                    data-testid="draft-recipients-role"
                  >
                    {(catalogue?.role_tokens ?? []).map((token) => (
                      <option key={token.key} value={token.key}>
                        {token.label}
                      </option>
                    ))}
                  </select>
                </label>
              )}
              <label className="field">
                <span className="field-label">Reason (required, recorded)</span>
                <input
                  className="input"
                  value={reason}
                  onChange={(event) => setReason(event.target.value)}
                  data-testid="draft-reason"
                />
              </label>
            </div>

            <div className="inline-chips">
              <button
                type="button"
                className="btn"
                disabled={Boolean(busy)}
                onClick={() => void handlePreviewDraft()}
                data-testid="draft-preview"
              >
                <Eye size={14} aria-hidden="true" /> Preview before enabling
              </button>
              <button
                type="button"
                className="btn btn-primary"
                disabled={Boolean(busy)}
                onClick={() => void handleSave()}
                data-testid="draft-save"
              >
                {editing ? "Save changes" : "Create subscription"}
              </button>
              {editing && (
                <button
                  type="button"
                  className="btn"
                  onClick={() => {
                    setEditing(null);
                    setReason("");
                    setPreview(null);
                  }}
                  data-testid="draft-cancel"
                >
                  Cancel
                </button>
              )}
            </div>
          </div>
        </div>
      )}

      {/* ── Preview ──────────────────────────────────────────────────────── */}
      {preview && (
        <div className="card" data-testid="subscription-preview-card">
          <div className="card-header">
            <h2 className="card-title">
              <ShieldAlert size={18} aria-hidden="true" /> Configuration preview
            </h2>
            <span className={preview.would_run ? "badge badge-blue" : "badge badge-warning"}>
              {preview.would_run ? "Would run when invoked" : "Would not run"}
            </span>
          </div>
          <div className="card-body">
            <p data-testid="subscription-preview-cadence">{preview.cadence_summary}</p>
            <ul className="stacked-list" data-testid="subscription-preview-windows">
              {preview.windows.map((window) => (
                <li key={window.window_key}>
                  <code>{window.window_key}</code> — runs {formatInstant(window.scheduled_for)}; covers{" "}
                  {window.report_period.start_date} to {window.report_period.end_date} (
                  {window.report_period.days} days, {window.report_period.timezone})
                </li>
              ))}
            </ul>
            <p className="kpi-meta" data-testid="subscription-preview-audience">
              {preview.audience.authorized} of {preview.audience.requested} recipient(s) authorised now
              {preview.audience.denied > 0 && <>, {preview.audience.denied} refused</>}.
            </p>
            <ul className="stacked-list" data-testid="subscription-preview-channels">
              {preview.channel_plan.map((channel) => (
                <li key={channel.channel}>
                  {CHANNEL_LABELS[channel.channel] ?? channel.channel}:{" "}
                  <span className={deliveryStateBadgeClass(channel.state)}>{channel.label}</span>
                </li>
              ))}
            </ul>
            <ul className="stacked-list" data-testid="subscription-preview-notes">
              {preview.notes.map((line) => (
                <li key={line}>{line}</li>
              ))}
            </ul>
          </div>
        </div>
      )}
    </div>
  );
}

export default ReportSubscriptionsView;
