import React, { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  ArrowLeft,
  BellRing,
  CheckCircle2,
  Clock,
  Inbox,
  Mail,
  RefreshCw,
  RotateCcw,
  Send,
  ShieldCheck,
  Smartphone,
  XCircle,
} from "lucide-react";
import { api } from "../api/client";
import { useRouter } from "../router";
import { ApiClientError } from "../types/cat";
import type {
  NotificationCatalogueResponse,
  NotificationCategoryDto,
  NotificationDeliveryHealthResponse,
  NotificationDeliveryAttempt,
  NotificationDeliveryOperationRow,
  NotificationDeliveryState,
  NotificationDeliveryStatus,
  NotificationDeliveryTopologyResponse,
  NotificationItem,
  NotificationPreferencesResponse,
  NotificationPreferencesUpdatePayload,
} from "../types/cat";

/* ── Shared presentation helpers (exported for tests) ─────────────────────── */

/**
 * The delivery state the *recipient* sees. It never claims more than the platform can prove: a queued
 * email is "Queued", not "Sent", and a preference-suppressed record is "Not sent — preference".
 */
export function deliveryStatusLabel(status: NotificationDeliveryStatus | string | undefined): string {
  switch (status) {
    case "pending":
      return "Queued";
    case "processing":
      return "Delivering";
    case "delivered":
      return "Delivered";
    case "retryable_failed":
      return "Retrying";
    case "failed":
      return "Failed";
    case "suppressed":
      return "Not sent — preference";
    case "unknown":
      return "Unconfirmed — needs review";
    default:
      return "Unknown";
  }
}

export function deliveryStatusBadgeClass(status: NotificationDeliveryStatus | string | undefined): string {
  switch (status) {
    case "delivered":
      return "badge badge-success";
    case "retryable_failed":
      return "badge badge-warning";
    case "failed":
    case "unknown":
      return "badge badge-danger";
    case "processing":
      return "badge badge-blue";
    case "suppressed":
      return "badge";
    case "pending":
    default:
      return "badge badge-blue";
  }
}

export function deliveryChannelIcon(channel: string): React.ReactNode {
  return channel === "email" ? (
    <Mail size={13} aria-hidden="true" />
  ) : (
    <Smartphone size={13} aria-hidden="true" />
  );
}

export function deliveryChannelLabel(channel: string): string {
  return channel === "email" ? "Email" : "In-app";
}

/** One-line, honest explanation of an email delivery state; never exposes provider internals. */
export function deliveryStatusDescription(
  delivery: NotificationDeliveryState | undefined
): string {
  if (!delivery) return "No delivery record.";
  switch (delivery.status) {
    case "pending":
      return "Waiting for the run-once delivery command. Nothing has been sent yet.";
    case "processing":
      return "A delivery run is currently attempting this message.";
    case "delivered":
      return delivery.channel === "email"
        ? "The mail server accepted the message."
        : "Shown in your notification centre.";
    case "retryable_failed":
      return "The last attempt failed and will be retried automatically.";
    case "failed":
      return "Delivery failed permanently. An administrator can review it.";
    case "suppressed":
      return "Not sent because of your notification preferences.";
    case "unknown":
      // Never claims the message arrived, and never claims it did not: the platform genuinely does not
      // know, and saying so is the only honest option.
      return "The mail server may have accepted this message, but the outcome was never recorded. It is not retried automatically; an administrator must confirm or re-queue it.";
    default:
      return "Delivery state unavailable.";
  }
}

export function formatDeliveryTimestamp(value: string | null | undefined): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return date.toLocaleString();
}

/** Worker health line. The platform never implies that installed code is a running worker. */
export function deliveryWorkerStatusLabel(
  health: NotificationDeliveryHealthResponse | null
): string {
  if (!health) return "Delivery worker status unavailable";
  if (!health.has_ever_run) return "No delivery run recorded yet";
  if (health.last_run?.status === "failed") {
    return `Last run failed (${health.last_run.error_class || "unknown error"})`;
  }
  return `Last run ${formatDeliveryTimestamp(health.last_run?.started_at)}`;
}

export function emailTransportSummary(
  health: NotificationDeliveryHealthResponse | null
): string {
  if (!health) return "Email configuration unavailable";
  if (health.email.configured) {
    return "Email provider configured (SMTP). Delivery still requires a completed run.";
  }
  return "Email is NOT configured. Queued emails are never reported as sent.";
}

function describeError(err: unknown): string {
  if (err instanceof ApiClientError) {
    return err.message;
  }
  return err instanceof Error ? err.message : "The request failed.";
}

const EMPTY_CATEGORY_OVERRIDES: Record<string, { in_app?: boolean; email?: boolean }> = {};

/* ── Notification centre ──────────────────────────────────────────────────── */

const NotificationRow: React.FC<{
  item: NotificationItem;
  onOpen: (item: NotificationItem) => void;
}> = ({ item, onOpen }) => {
  const emailDelivery = (item.deliveries || []).find((d) => d.channel === "email");
  return (
    <li className="stacked-list-item" data-testid={`notification-row-${item.id}`}>
      <button
        type="button"
        className="btn btn-ghost"
        style={{ width: "100%", textAlign: "left", display: "block", padding: "10px 12px" }}
        onClick={() => onOpen(item)}
        aria-label={`Open notification: ${item.title}`}
      >
        <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
          {!item.is_read && (
            <span className="badge badge-blue" aria-label="Unread">
              Unread
            </span>
          )}
          <span className="badge" data-testid="notification-category">
            {item.category_label || item.category || "Notification"}
          </span>
          {emailDelivery && (
            <span
              className={deliveryStatusBadgeClass(emailDelivery.status)}
              data-testid="notification-delivery-status"
            >
              {deliveryChannelIcon(emailDelivery.channel)} <span>{deliveryStatusLabel(emailDelivery.status)}</span>
            </span>
          )}
        </div>
        <div style={{ fontWeight: 600, fontSize: 13, marginTop: 6 }}>{item.title}</div>
        <div style={{ color: "var(--text-secondary)", fontSize: 12, marginTop: 2 }}>{item.body}</div>
        <div className="kpi-meta" style={{ marginTop: 4 }}>
          {formatDeliveryTimestamp(item.created_at)}
        </div>
      </button>
    </li>
  );
};

export const NotificationCenterView: React.FC = () => {
  const { navigate } = useRouter();
  const [items, setItems] = useState<NotificationItem[]>([]);
  const [unreadCount, setUnreadCount] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await api.listNotifications();
      setItems(res.items);
      setUnreadCount(res.unread_count);
    } catch (err) {
      setError(describeError(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const openItem = async (item: NotificationItem) => {
    if (!item.is_read) {
      try {
        await api.markNotificationRead(item.id);
        setItems((prev) => prev.map((row) => (row.id === item.id ? { ...row, is_read: true } : row)));
        setUnreadCount((count) => Math.max(0, count - 1));
      } catch (err) {
        setError(describeError(err));
        return;
      }
    }
    if (item.link_path) navigate(item.link_path);
  };

  const markAllRead = async () => {
    try {
      await api.markAllNotificationsRead();
      setItems((prev) => prev.map((row) => ({ ...row, is_read: true })));
      setUnreadCount(0);
    } catch (err) {
      setError(describeError(err));
    }
  };

  return (
    <div className="view-container" data-testid="notification-center">
      <div className="view-header">
        <div>
          <h1 className="view-title">
            <BellRing size={20} aria-hidden="true" /> Notification centre
          </h1>
          <p className="kpi-meta">
            {unreadCount > 0 ? `${unreadCount} unread` : "Nothing unread"} · delivery state is shown
            per message
          </p>
        </div>
        <div style={{ display: "flex", gap: 8 }}>
          <button type="button" className="btn" onClick={() => void load()} data-testid="notification-refresh">
            <RefreshCw size={14} aria-hidden="true" /> Refresh
          </button>
          {unreadCount > 0 && (
            <button type="button" className="btn" onClick={() => void markAllRead()}>
              <CheckCircle2 size={14} aria-hidden="true" /> Mark all read
            </button>
          )}
          <button
            type="button"
            className="btn"
            onClick={() => navigate("/settings/notifications")}
            data-testid="notification-preferences-link"
          >
            <ShieldCheck size={14} aria-hidden="true" /> Preferences
          </button>
        </div>
      </div>

      {error && (
        <div className="banner banner-error" role="alert" data-testid="notification-error">
          <AlertTriangle size={15} aria-hidden="true" /> {error}
        </div>
      )}

      <div className="banner banner-info" role="status" data-testid="notification-delivery-notice">
        In-app notifications appear immediately. Email is queued and is only sent when an operator
        invokes the run-once delivery command — a queued email is never shown as delivered.
      </div>

      {loading ? (
        <p className="kpi-meta">Loading notifications…</p>
      ) : items.length === 0 ? (
        <div className="empty-state" data-testid="notification-empty">
          <Inbox size={22} aria-hidden="true" />
          <p>No notifications yet.</p>
          <p className="kpi-meta">
            Workflow assignments, SLA warnings and escalations will appear here.
          </p>
        </div>
      ) : (
        <ul className="stacked-list">
          {items.map((item) => (
            <NotificationRow key={item.id} item={item} onOpen={(row) => void openItem(row)} />
          ))}
        </ul>
      )}
    </div>
  );
};

/* ── Preferences ──────────────────────────────────────────────────────────── */

export const NotificationPreferencesView: React.FC = () => {
  const [catalogue, setCatalogue] = useState<NotificationCatalogueResponse | null>(null);
  const [preferences, setPreferences] = useState<NotificationPreferencesResponse | null>(null);
  const [draft, setDraft] = useState<NotificationPreferencesUpdatePayload>({});
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [cat, prefs] = await Promise.all([
        api.getNotificationCatalogue(),
        api.getNotificationPreferences(),
      ]);
      setCatalogue(cat);
      setPreferences(prefs);
      setDraft({});
    } catch (err) {
      setError(describeError(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const draftOverrides = draft.category_overrides || EMPTY_CATEGORY_OVERRIDES;

  const effectiveFor = (category: NotificationCategoryDto): { in_app: boolean; email: boolean } => {
    const override = draftOverrides[category.key];
    const base = preferences?.effective?.[category.key];
    if (category.mandatory) {
      return { in_app: true, email: base ? base.email : true };
    }
    return {
      in_app: override?.in_app ?? base?.in_app ?? true,
      email: override?.email ?? base?.email ?? false,
    };
  };

  const toggleCategory = (category: NotificationCategoryDto, channel: "in_app" | "email") => {
    if (category.mandatory) return;
    const current = effectiveFor(category);
    const next = { ...current, [channel]: !current[channel] };
    setDraft((prev) => ({
      ...prev,
      category_overrides: {
        ...(prev.category_overrides || {}),
        [category.key]: { in_app: next.in_app, email: next.email },
      },
    }));
  };

  const save = async () => {
    if (!preferences) return;
    setSaving(true);
    setError(null);
    setNotice(null);
    try {
      const payload: NotificationPreferencesUpdatePayload = {
        in_app_enabled: draft.in_app_enabled ?? preferences.in_app_enabled,
        email_enabled: draft.email_enabled ?? preferences.email_enabled,
        email_frequency: draft.email_frequency ?? preferences.email_frequency,
        digest_window_seconds: draft.digest_window_seconds ?? preferences.digest_window_seconds,
        category_overrides: draft.category_overrides,
        reason: reason.trim(),
      };
      const updated = await api.updateNotificationPreferences(payload);
      setPreferences(updated);
      setDraft({});
      setReason("");
      setNotice("Notification preferences saved.");
    } catch (err) {
      setError(describeError(err));
    } finally {
      setSaving(false);
    }
  };

  const emailEnabled = draft.email_enabled ?? preferences?.email_enabled ?? false;
  const frequency = draft.email_frequency ?? preferences?.email_frequency ?? "immediate";

  return (
    <div className="view-container" data-testid="notification-preferences">
      <div className="view-header">
        <div>
          <h1 className="view-title">
            <ShieldCheck size={20} aria-hidden="true" /> Notification preferences
          </h1>
          <p className="kpi-meta">
            Applies to your own account in this organisation. Security and administrative notices
            cannot be disabled.
          </p>
        </div>
        <button
          type="button"
          className="btn btn-primary"
          onClick={() => void save()}
          disabled={saving || loading}
          data-testid="notification-preferences-save"
        >
          <Send size={14} aria-hidden="true" /> {saving ? "Saving…" : "Save preferences"}
        </button>
      </div>

      {error && (
        <div className="banner banner-error" role="alert" data-testid="notification-preferences-error">
          <AlertTriangle size={15} aria-hidden="true" /> {error}
        </div>
      )}
      {notice && (
        <div className="banner banner-success" role="status" data-testid="notification-preferences-notice">
          <CheckCircle2 size={15} aria-hidden="true" /> {notice}
        </div>
      )}

      {loading ? (
        <p className="kpi-meta">Loading preferences…</p>
      ) : (
        <>
          <div className="card">
            <div className="card-header">
              <h2 className="card-title">Channels</h2>
            </div>
            <div className="card-body">
              <label style={{ display: "flex", gap: 8, alignItems: "center" }}>
                <input
                  type="checkbox"
                  checked={draft.in_app_enabled ?? preferences?.in_app_enabled ?? true}
                  onChange={(event) =>
                    setDraft((prev) => ({ ...prev, in_app_enabled: event.target.checked }))
                  }
                  data-testid="toggle-in-app"
                />
                <span>
                  <strong>In-app notifications</strong>
                  <span className="kpi-meta"> Shown in the notification centre (always immediate).</span>
                </span>
              </label>
              <label style={{ display: "flex", gap: 8, alignItems: "center", marginTop: 10 }}>
                <input
                  type="checkbox"
                  checked={emailEnabled}
                  onChange={(event) =>
                    setDraft((prev) => ({ ...prev, email_enabled: event.target.checked }))
                  }
                  data-testid="toggle-email"
                />
                <span>
                  <strong>Email</strong>
                  <span className="kpi-meta">
                    {" "}
                    Off by default. Email is only sent once an operator has configured a provider and
                    invoked the delivery command.
                  </span>
                </span>
              </label>

              <div style={{ marginTop: 14 }}>
                <label htmlFor="email-frequency" className="kpi-label">
                  Email frequency
                </label>
                <select
                  id="email-frequency"
                  className="input"
                  value={frequency}
                  disabled={!emailEnabled}
                  onChange={(event) =>
                    setDraft((prev) => ({ ...prev, email_frequency: event.target.value }))
                  }
                  data-testid="select-email-frequency"
                >
                  <option value="immediate">Send immediately</option>
                  <option value="daily_digest">Daily digest (urgent alerts still immediate)</option>
                </select>
              </div>
            </div>
          </div>

          <div className="card">
            <div className="card-header">
              <h2 className="card-title">Categories</h2>
            </div>
            <div className="card-body">
              <p className="kpi-meta">
                Per category, choose the channels you want. Mandatory categories are locked on.
              </p>
              <table className="data-table" data-testid="notification-category-table">
                <thead>
                  <tr>
                    <th scope="col">Category</th>
                    <th scope="col">In-app</th>
                    <th scope="col">Email</th>
                  </tr>
                </thead>
                <tbody>
                  {(catalogue?.categories || []).map((category) => {
                    const state = effectiveFor(category);
                    return (
                      <tr key={category.key} data-testid={`category-row-${category.key}`}>
                        <td>
                          <strong>{category.label}</strong>
                          <div className="kpi-meta">{category.description}</div>
                          {category.mandatory && (
                            <span className="badge badge-blue" data-testid="category-mandatory">
                              Mandatory
                            </span>
                          )}
                          {category.urgent && !category.mandatory && (
                            <span className="badge badge-warning">Never digested</span>
                          )}
                        </td>
                        <td>
                          <input
                            type="checkbox"
                            checked={state.in_app}
                            disabled={category.mandatory}
                            aria-label={`${category.label} in-app`}
                            onChange={() => toggleCategory(category, "in_app")}
                          />
                        </td>
                        <td>
                          <input
                            type="checkbox"
                            checked={state.email}
                            disabled={category.mandatory}
                            aria-label={`${category.label} email`}
                            onChange={() => toggleCategory(category, "email")}
                          />
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>

          <div className="card">
            <div className="card-header">
              <h2 className="card-title">Change note</h2>
            </div>
            <div className="card-body">
              <label htmlFor="preference-reason" className="kpi-label">
                Reason (optional, recorded in the audit log)
              </label>
              <input
                id="preference-reason"
                className="input"
                value={reason}
                maxLength={500}
                onChange={(event) => setReason(event.target.value)}
                data-testid="preference-reason"
              />
              {(preferences?.notes || []).length > 0 && (
                <ul className="stacked-list" data-testid="notification-preferences-notes">
                  {preferences?.notes.map((note) => (
                    <li key={note}>
                      <span className="kpi-meta">{note}</span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </div>
        </>
      )}
    </div>
  );
};

/* ── Administrative delivery operations ───────────────────────────────────── */

const STATUS_FILTERS: { key: string; label: string }[] = [
  { key: "", label: "All states" },
  { key: "pending", label: "Queued" },
  { key: "retryable_failed", label: "Retrying" },
  { key: "failed", label: "Failed" },
  { key: "delivered", label: "Delivered" },
  { key: "suppressed", label: "Suppressed" },
  { key: "unknown", label: "Unconfirmed — needs review" },
];

export const NotificationDeliveryOperationsView: React.FC<{ currentRole: string }> = ({
  currentRole,
}) => {
  const [health, setHealth] = useState<NotificationDeliveryHealthResponse | null>(null);
  const [topology, setTopology] = useState<NotificationDeliveryTopologyResponse | null>(null);
  const [rows, setRows] = useState<NotificationDeliveryOperationRow[]>([]);
  const [total, setTotal] = useState(0);
  const [statusFilter, setStatusFilter] = useState("");
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState<NotificationDeliveryOperationRow | null>(null);
  const [attempts, setAttempts] = useState<NotificationDeliveryAttempt[] | null>(null);
  const [retryReason, setRetryReason] = useState("");
  const [resolution, setResolution] = useState<"confirm_delivered" | "requeue">("confirm_delivered");
  const [resolveReason, setResolveReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);

  const canRetry = currentRole === "admin" || currentRole === "platform_admin";

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [healthRes, topologyRes, deliveriesRes] = await Promise.all([
        api.getNotificationDeliveryHealth(),
        api.getNotificationDeliveryTopology(),
        api.listNotificationDeliveries({
          status: statusFilter || undefined,
          page,
          page_size: 25,
        }),
      ]);
      setHealth(healthRes);
      setTopology(topologyRes);
      setRows(deliveriesRes.items);
      setTotal(deliveriesRes.pagination.total);
    } catch (err) {
      setError(describeError(err));
    } finally {
      setLoading(false);
    }
  }, [statusFilter, page]);

  useEffect(() => {
    void load();
  }, [load]);

  const openDelivery = async (row: NotificationDeliveryOperationRow) => {
    setSelected(row);
    setAttempts(null);
    setRetryReason("");
    setResolveReason("");
    setResolution("confirm_delivered");
    try {
      const res = await api.getNotificationDeliveryAttempts(row.id);
      setAttempts(res.attempts);
    } catch (err) {
      setError(describeError(err));
    }
  };

  const retry = async () => {
    if (!selected) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await api.retryNotificationDelivery(selected.id, retryReason.trim());
      setNotice("Delivery re-queued. It will be attempted by the next delivery run.");
      setSelected(null);
      setAttempts(null);
      await load();
    } catch (err) {
      setError(describeError(err));
    } finally {
      setBusy(false);
    }
  };

  const resolve = async () => {
    if (!selected) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const res = await api.resolveNotificationDelivery(
        selected.id,
        resolution,
        resolveReason.trim()
      );
      setNotice(
        res.requeued
          ? "Delivery re-queued. This accepts that the original message may already have arrived — a duplicate is possible."
          : "Delivery recorded as delivered. Nothing was sent."
      );
      setSelected(null);
      setAttempts(null);
      await load();
    } catch (err) {
      setError(describeError(err));
    } finally {
      setBusy(false);
    }
  };

  const retryable = (row: NotificationDeliveryOperationRow) =>
    row.channel === "email" && (row.status === "failed" || row.status === "retryable_failed");

  /** A delivery whose acceptance could not be confirmed: never auto-retried, resolved by a person. */
  const unconfirmed = (row: NotificationDeliveryOperationRow) => row.status === "unknown";

  const totalPages = Math.max(1, Math.ceil(total / 25));

  return (
    <div className="view-container" data-testid="notification-delivery-operations">
      <div className="view-header">
        <div>
          <h1 className="view-title">
            <Mail size={20} aria-hidden="true" /> Notification delivery operations
          </h1>
          <p className="kpi-meta">
            Queued, retrying and failed deliveries for this organisation. Administrative view only.
          </p>
        </div>
        <button type="button" className="btn" onClick={() => void load()} data-testid="delivery-ops-refresh">
          <RefreshCw size={14} aria-hidden="true" /> Refresh
        </button>
      </div>

      {error && (
        <div className="banner banner-error" role="alert" data-testid="delivery-ops-error">
          <AlertTriangle size={15} aria-hidden="true" /> {error}
        </div>
      )}
      {notice && (
        <div className="banner banner-success" role="status" data-testid="delivery-ops-notice">
          <CheckCircle2 size={15} aria-hidden="true" /> {notice}
        </div>
      )}

      <div className="card" data-testid="delivery-health">
        <div className="card-header">
          <h2 className="card-title">
            <Clock size={18} aria-hidden="true" /> Delivery worker health
          </h2>
        </div>
        <div className="card-body">
          <p className="kpi-meta" data-testid="delivery-worker-status">
            {deliveryWorkerStatusLabel(health)}
          </p>
          <div
            className="banner banner-warning banner--prose"
            role="status"
            data-testid="delivery-scheduler-disclaimer"
          >
            This platform does not run a scheduler. Nothing leaves the queue unless an operator or an
            external scheduler invokes <code>{health?.invocation || "the delivery command"}</code>.
            Installed code is not a running worker.
          </div>
          <p className="kpi-meta" data-testid="delivery-email-transport">
            {emailTransportSummary(health)}
          </p>
          {health && (
            <dl className="kpi-grid">
              <div className="kpi-card">
                <dt className="kpi-label">Queued</dt>
                <dd className="kpi-value">{health.counts.queued ?? 0}</dd>
                <div className="kpi-meta">Waiting for a run</div>
              </div>
              <div className="kpi-card">
                <dt className="kpi-label">Retrying</dt>
                <dd className="kpi-value">{health.counts.retrying ?? 0}</dd>
                <div className="kpi-meta">Scheduled for another attempt</div>
              </div>
              <div className="kpi-card">
                <dt className="kpi-label">Failed</dt>
                <dd className="kpi-value">{health.counts.failed ?? 0}</dd>
                <div className="kpi-meta">Permanent; needs an administrator</div>
              </div>
              <div className="kpi-card">
                <dt className="kpi-label">Needs review</dt>
                <dd className="kpi-value">{health.counts.needs_reconciliation ?? 0}</dd>
                <div className="kpi-meta">Acceptance unconfirmed; never retried automatically</div>
              </div>
              <div className="kpi-card">
                <dt className="kpi-label">Last successful run</dt>
                <dd className="kpi-value">
                  {health.last_successful_run ? `${health.last_successful_run.delivered} delivered` : "Never"}
                </dd>
                <div className="kpi-meta">
                  {health.last_successful_run
                    ? formatDeliveryTimestamp(health.last_successful_run.finished_at)
                    : "No completed invocation"}
                </div>
              </div>
            </dl>
          )}
          <ul className="stacked-list">
            {(health?.limitations || []).map((limitation) => (
              <li key={limitation}>
                <span className="kpi-meta">{limitation}</span>
              </li>
            ))}
          </ul>
        </div>
      </div>

      <div className="card">
        <div className="card-header">
          <h2 className="card-title">Delivery ledger</h2>
          <label htmlFor="delivery-status-filter" className="kpi-meta">
            State filter
          </label>
        </div>
        <div className="card-body">
          <select
            id="delivery-status-filter"
            className="input"
            value={statusFilter}
            onChange={(event) => {
              setStatusFilter(event.target.value);
              setPage(1);
            }}
            data-testid="delivery-status-filter"
          >
            {STATUS_FILTERS.map((option) => (
              <option key={option.key} value={option.key}>
                {option.label}
              </option>
            ))}
          </select>

          {loading ? (
            <p className="kpi-meta">Loading deliveries…</p>
          ) : rows.length === 0 ? (
            <div className="empty-state" data-testid="delivery-ops-empty">
              <Inbox size={20} aria-hidden="true" />
              <p>No deliveries match this filter.</p>
              <p className="kpi-meta">
                A queued email appears here as soon as a notification is created.
              </p>
            </div>
          ) : (
            <table className="data-table" data-testid="delivery-ops-table">
              <caption className="sr-only">Notification deliveries</caption>
              <thead>
                <tr>
                  <th scope="col">Channel</th>
                  <th scope="col">Category</th>
                  <th scope="col">State</th>
                  <th scope="col">Attempts</th>
                  <th scope="col">Next attempt</th>
                  <th scope="col">Actions</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => (
                  <tr key={row.id} data-testid={`delivery-row-${row.id}`}>
                    <td>
                      {deliveryChannelIcon(row.channel)} {deliveryChannelLabel(row.channel)}
                    </td>
                    <td>{row.category}</td>
                    <td>
                      <span className={deliveryStatusBadgeClass(row.status)}>
                        {deliveryStatusLabel(row.status)}
                      </span>
                      {row.last_error_class && (
                        <div className="kpi-meta" data-testid="delivery-error-class">
                          {row.last_error_class}
                        </div>
                      )}
                    </td>
                    <td>
                      {row.attempt_count ?? 0} / {row.effective_max_attempts ?? row.max_attempts ?? "—"}
                    </td>
                    <td>{formatDeliveryTimestamp(row.next_attempt_at)}</td>
                    <td>
                      <button
                        type="button"
                        className="btn btn-xs"
                        onClick={() => void openDelivery(row)}
                        data-testid={`delivery-inspect-${row.id}`}
                      >
                        Inspect
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}

          <div style={{ display: "flex", gap: 8, alignItems: "center", marginTop: 10 }}>
            <button
              type="button"
              className="btn btn-xs"
              onClick={() => setPage((p) => Math.max(1, p - 1))}
              disabled={page <= 1}
            >
              <ArrowLeft size={12} aria-hidden="true" /> Previous
            </button>
            <span className="kpi-meta" data-testid="delivery-ops-pagination">
              Page {page} of {totalPages} · {total} records
            </span>
            <button
              type="button"
              className="btn btn-xs"
              onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
              disabled={page >= totalPages}
            >
              Next
            </button>
          </div>
        </div>
      </div>

      {selected && (
        <div className="card" data-testid="delivery-detail">
          <div className="card-header">
            <h2 className="card-title">Delivery {selected.id.slice(0, 8)}</h2>
            <button type="button" className="btn btn-xs" onClick={() => setSelected(null)}>
              <XCircle size={12} aria-hidden="true" /> Close
            </button>
          </div>
          <div className="card-body">
            <p className="kpi-meta">
              {deliveryChannelLabel(selected.channel)} · {deliveryStatusLabel(selected.status)} ·{" "}
              {deliveryStatusDescription(selected)}
            </p>
            <table className="data-table" data-testid="delivery-attempts">
              <caption className="sr-only">Attempt history</caption>
              <thead>
                <tr>
                  <th scope="col">#</th>
                  <th scope="col">Outcome</th>
                  <th scope="col">Error class</th>
                  <th scope="col">Retry delay</th>
                  <th scope="col">Started</th>
                </tr>
              </thead>
              <tbody>
                {(attempts || []).map((attempt) => (
                  <tr key={`${attempt.attempt_number}-${attempt.started_at}`}>
                    <td>{attempt.attempt_number}</td>
                    <td>{attempt.outcome}</td>
                    <td>{attempt.error_class || "—"}</td>
                    <td>{attempt.retry_delay_seconds ? `${attempt.retry_delay_seconds}s` : "—"}</td>
                    <td>{formatDeliveryTimestamp(attempt.started_at)}</td>
                  </tr>
                ))}
                {attempts !== null && attempts.length === 0 && (
                  <tr>
                    <td colSpan={5}>No attempts recorded yet.</td>
                  </tr>
                )}
              </tbody>
            </table>

            {canRetry && retryable(selected) && (
              <div style={{ marginTop: 12 }} data-testid="delivery-retry-form">
                <label htmlFor="retry-reason" className="kpi-label">
                  Reason for re-queueing (required, recorded in the audit log)
                </label>
                <input
                  id="retry-reason"
                  className="input"
                  value={retryReason}
                  onChange={(event) => setRetryReason(event.target.value)}
                  data-testid="delivery-retry-reason"
                />
                <button
                  type="button"
                  className="btn btn-primary"
                  style={{ marginTop: 8 }}
                  disabled={busy || retryReason.trim().length < 4}
                  onClick={() => void retry()}
                  data-testid="delivery-retry-submit"
                >
                  <RotateCcw size={14} aria-hidden="true" /> Re-queue delivery
                </button>
              </div>
            )}
            {!canRetry && retryable(selected) && (
              <p className="kpi-meta" data-testid="delivery-retry-readonly">
                Only an administrator can re-queue a failed delivery.
              </p>
            )}

            {unconfirmed(selected) && (
              <p className="kpi-meta" data-testid="delivery-unconfirmed-note">
                The message may have been accepted by the mail server before the outcome was stored.
                It will not be retried automatically.
              </p>
            )}
            {canRetry && unconfirmed(selected) && (
              <div style={{ marginTop: 12 }} data-testid="delivery-resolve-form">
                <label htmlFor="resolve-action" className="kpi-label">
                  Resolution (required, recorded in the audit log)
                </label>
                <select
                  id="resolve-action"
                  className="input"
                  value={resolution}
                  onChange={(event) =>
                    setResolution(event.target.value as "confirm_delivered" | "requeue")
                  }
                  data-testid="delivery-resolve-action"
                >
                  <option value="confirm_delivered">The message arrived — mark delivered</option>
                  <option value="requeue">The message did not arrive — re-queue (duplicate risk)</option>
                </select>
                <label htmlFor="resolve-reason" className="kpi-label">
                  Reason (at least 4 characters)
                </label>
                <input
                  id="resolve-reason"
                  className="input"
                  value={resolveReason}
                  maxLength={500}
                  onChange={(event) => setResolveReason(event.target.value)}
                  data-testid="delivery-resolve-reason"
                />
                <button
                  type="button"
                  className="btn btn-primary"
                  style={{ marginTop: 8 }}
                  disabled={busy || resolveReason.trim().length < 4}
                  onClick={() => void resolve()}
                  data-testid="delivery-resolve-submit"
                >
                  <CheckCircle2 size={14} aria-hidden="true" /> Record resolution
                </button>
              </div>
            )}
            {!canRetry && unconfirmed(selected) && (
              <p className="kpi-meta" data-testid="delivery-resolve-readonly">
                Only an administrator can resolve an unconfirmed delivery.
              </p>
            )}
          </div>
        </div>
      )}

      {topology && (
        <div className="card" data-testid="delivery-topology">
          <div className="card-header">
            <h2 className="card-title">Operational commands</h2>
          </div>
          <div className="card-body">
            <ul className="stacked-list">
              {topology.commands.map((command) => (
                <li key={command.name}>
                  <strong>{command.name}</strong>
                  <code style={{ marginLeft: 8 }}>{command.command}</code>
                  <div className="kpi-meta">{command.purpose}</div>
                </li>
              ))}
            </ul>
            <p className="kpi-meta">{topology.overlap_guard}</p>
            <p className="kpi-meta">{topology.installed_vs_invoked}</p>
          </div>
        </div>
      )}
    </div>
  );
};
