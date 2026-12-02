import { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Copy,
  KeyRound,
  Loader2,
  Plus,
  RefreshCw,
  RotateCcw,
  ShieldAlert,
  Webhook,
  XCircle,
} from "lucide-react";
import { api } from "../api/client";
import { ApiClientError } from "../types/cat";
import type {
  ApiCredentialDto,
  ApiCredentialIssuedDto,
  WebhookDeliveryAttemptDto,
  WebhookDeliveryDto,
  WebhookEndpointDto,
  WebhookSecretIssuedDto,
} from "../types/cat";

/* ═══════════════════════════════════════════════════════════════════════════
   PHASE 25 — Enterprise API platform (/admin/api-platform)

   Four rules shape this screen, and each is visible rather than implied:

   1. **A secret is shown once, and only once.** An issued credential and a signing secret are rendered in a
      one-time block that no table is allowed to reproduce. The credential table has no token column and the
      endpoint table no secret column, because the API has no field to put in one — the DTOs in `types/cat.ts`
      have no such property either.
   2. **Revocation is terminal and is stated as such.** The button says "Revoke permanently"; the confirm copy
      says the credential cannot be reactivated. An administrator who thinks revocation is a toggle will
      eventually toggle it.
   3. **The delivery contract is printed on the page.** At-least-once, no ordering guarantee, the exact signed
      string and the dedupe header. An integrator who reads only this screen must still build a correct receiver.
   4. **A dead letter is a failure, not a pending item.** Dead-lettered deliveries are shown as terminal with
      the last error, and the attempt history is presented as the append-only evidence it is.
   ═══════════════════════════════════════════════════════════════════════════ */

/* ── Presentation helpers (exported so the UI tests can pin the wording) ──── */

export function credentialStatusLabel(status: string | undefined): string {
  switch (status) {
    case "active":
      return "Active — can authenticate";
    case "revoked":
      return "Revoked — permanently unusable";
    default:
      return status ? status : "Unknown";
  }
}

export function credentialStatusBadgeClass(status: string | undefined): string {
  switch (status) {
    case "active":
      return "badge badge-success";
    case "revoked":
      return "badge badge-danger";
    default:
      return "badge";
  }
}

export function deliveryStatusLabel(status: string | undefined): string {
  switch (status) {
    case "pending":
      return "Pending — queued";
    case "delivering":
      return "Delivering — in flight";
    case "delivered":
      return "Delivered — receiver accepted";
    case "retryable_failed":
      return "Retrying — will attempt again";
    case "dead_letter":
      return "Dead letter — no further attempts";
    default:
      return status ? status : "Unknown";
  }
}

export function deliveryStatusBadgeClass(status: string | undefined): string {
  switch (status) {
    case "delivered":
      return "badge badge-success";
    case "dead_letter":
      return "badge badge-danger";
    case "retryable_failed":
      return "badge badge-warning";
    default:
      return "badge";
  }
}

/** The immutable contract an integrator must build against, in one sentence each. */
export const WEBHOOK_CONTRACT_NOTES: string[] = [
  "Delivery is at-least-once: a receiver may see the same event twice, so dedupe on X-Vertias-Event-Id.",
  "Ordering is not guaranteed: a retry of an older event can arrive after a newer one.",
  "Verify with HMAC-SHA256 over '{timestamp}.{body}' using the endpoint secret, compared in constant time.",
  "Reject a timestamp outside your tolerance window (5 minutes is recommended) to stop replays.",
  "Answer 2xx to accept. A 4xx other than 408/429 stops retrying immediately and dead-letters the delivery.",
];

function formatTimestamp(value: string | null | undefined): string {
  if (!value) return "—";
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return value;
  return parsed.toLocaleString();
}

const ALL_SCOPE_LABELS: Record<string, string> = {
  "projects:read": "Read projects",
  "projects:write": "Write projects",
  "documents:read": "Read documents",
  "documents:write": "Write documents",
  "tm:read": "Read translation memory",
  "tm:write": "Write translation memory",
  "glossary:read": "Read glossary",
  "glossary:write": "Write glossary",
  "quality:read": "Read quality evaluations",
  "reports:read": "Read reports",
  "webhooks:read": "Read webhook configuration",
  "webhooks:write": "Manage webhooks",
};

export function scopeLabel(scope: string): string {
  return ALL_SCOPE_LABELS[scope] ?? scope;
}

/** A secret must be copied deliberately; this keeps the value out of a screen-share by rendering it masked. */
function OneTimeSecret({
  label,
  value,
  notice,
  onDismiss,
}: {
  label: string;
  value: string;
  notice: string;
  onDismiss: () => void;
}) {
  const [copied, setCopied] = useState(false);
  const [revealed, setRevealed] = useState(false);

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(value);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2000);
    } catch {
      // Clipboard access can be refused; revealing the value is the fallback, not a failure to report.
      setRevealed(true);
    }
  };

  return (
    <div className="card" style={{ borderColor: "var(--color-warning, #b45309)" }}>
      <div className="card-header" style={{ display: "flex", alignItems: "center", gap: 8 }}>
        <AlertTriangle size={18} />
        <strong>{label}</strong>
      </div>
      <div className="card-body" style={{ display: "grid", gap: 12 }}>
        <p style={{ margin: 0 }}>{notice}</p>
        <code
          data-testid="one-time-secret"
          style={{
            display: "block",
            padding: "10px 12px",
            background: "var(--color-surface-muted, #f3f4f6)",
            borderRadius: 6,
            wordBreak: "break-all",
          }}
        >
          {revealed ? value : `${value.slice(0, 12)}${"•".repeat(24)}`}
        </code>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          <button type="button" className="btn btn-secondary" onClick={() => setRevealed((v) => !v)}>
            {revealed ? "Hide" : "Reveal"}
          </button>
          <button type="button" className="btn btn-secondary" onClick={copy}>
            <Copy size={14} /> {copied ? "Copied" : "Copy"}
          </button>
          <button type="button" className="btn btn-primary" onClick={onDismiss}>
            I have stored it
          </button>
        </div>
      </div>
    </div>
  );
}

export function ApiPlatformView({ currentRole }: { currentRole: string }) {
  const [credentials, setCredentials] = useState<ApiCredentialDto[]>([]);
  const [availableScopes, setAvailableScopes] = useState<string[]>([]);
  const [endpoints, setEndpoints] = useState<WebhookEndpointDto[]>([]);
  const [availableEvents, setAvailableEvents] = useState<string[]>([]);
  const [deliveries, setDeliveries] = useState<WebhookDeliveryDto[]>([]);
  const [selectedDelivery, setSelectedDelivery] = useState<string | null>(null);
  const [attempts, setAttempts] = useState<WebhookDeliveryAttemptDto[]>([]);
  // Distinguishing "not loaded yet" from "loaded, and genuinely empty" matters: the empty state below asserts
  // that no attempt was ever recorded, which is evidence an operator may act on.
  const [attemptsLoading, setAttemptsLoading] = useState(false);

  const [issuedCredential, setIssuedCredential] = useState<ApiCredentialIssuedDto | null>(null);
  const [issuedSecret, setIssuedSecret] = useState<WebhookSecretIssuedDto | null>(null);

  const [label, setLabel] = useState("");
  const [selectedScopes, setSelectedScopes] = useState<string[]>([]);
  const [endpointUrl, setEndpointUrl] = useState("");
  const [endpointDescription, setEndpointDescription] = useState("");
  const [selectedEvents, setSelectedEvents] = useState<string[]>([]);

  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);

  const isAdmin = currentRole === "admin";

  const load = useCallback(async () => {
    if (!isAdmin) {
      // Do not even ask. The API would refuse, but a refused request still appears in the network log and in the
      // server's access records, and a screen that shows "denied" should not have tried.
      setLoading(false);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const [credentialList, endpointList, deliveryList] = await Promise.all([
        api.listApiCredentials(),
        api.listWebhookEndpoints(),
        api.listWebhookDeliveries({ limit: 50 }),
      ]);
      setCredentials(credentialList.credentials);
      setAvailableScopes(credentialList.available_scopes);
      setEndpoints(endpointList.endpoints);
      setAvailableEvents(endpointList.available_event_types);
      setDeliveries(deliveryList.deliveries);
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : "Could not load the API platform configuration.");
    } finally {
      setLoading(false);
    }
  }, [isAdmin]);

  useEffect(() => {
    if (isAdmin) {
      void load();
    } else {
      setLoading(false);
    }
  }, [isAdmin, load]);

  const createCredential = async () => {
    if (!selectedScopes.length) {
      setError("Choose at least one scope. A credential with no scopes could do nothing.");
      return;
    }
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      const issued = await api.createApiCredential({ label: label.trim(), scopes: selectedScopes });
      setIssuedCredential(issued);
      setLabel("");
      setSelectedScopes([]);
      await load();
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : "Could not issue the credential.");
    } finally {
      setBusy(false);
    }
  };

  const revokeCredential = async (credential: ApiCredentialDto) => {
    const reason = window.prompt(
      `Revoke "${credential.label || credential.token_prefix}" permanently?\n\n` +
        "This cannot be undone: the credential is not reactivated later. A written reason is required.",
      ""
    );
    if (!reason || reason.trim().length < 4) return;
    setBusy(true);
    setError(null);
    try {
      await api.revokeApiCredential(credential.id, reason.trim());
      setMessage("Credential revoked. It can no longer authenticate.");
      await load();
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : "Could not revoke the credential.");
    } finally {
      setBusy(false);
    }
  };

  const createEndpoint = async () => {
    if (!endpointUrl.trim() || !selectedEvents.length) {
      setError("A URL and at least one event type are required.");
      return;
    }
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      const issued = await api.createWebhookEndpoint({
        url: endpointUrl.trim(),
        description: endpointDescription.trim(),
        event_types: selectedEvents,
      });
      setIssuedSecret(issued);
      setEndpointUrl("");
      setEndpointDescription("");
      setSelectedEvents([]);
      await load();
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : "Could not create the endpoint.");
    } finally {
      setBusy(false);
    }
  };

  const rotateSecret = async (endpoint: WebhookEndpointDto) => {
    const confirmed = window.confirm(
      `Rotate the signing secret for ${endpoint.url}?\n\n` +
        "Deliveries queued from now on are signed with the new secret. The old one stops working immediately."
    );
    if (!confirmed) return;
    setBusy(true);
    setError(null);
    try {
      const issued = await api.rotateWebhookSecret(endpoint.id);
      setIssuedSecret(issued);
      await load();
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : "Could not rotate the secret.");
    } finally {
      setBusy(false);
    }
  };

  const toggleEndpoint = async (endpoint: WebhookEndpointDto) => {
    setBusy(true);
    setError(null);
    try {
      await api.updateWebhookEndpoint(endpoint.id, { enabled: endpoint.status !== "active" });
      await load();
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : "Could not update the endpoint.");
    } finally {
      setBusy(false);
    }
  };

  const openAttempts = async (delivery: WebhookDeliveryDto) => {
    setSelectedDelivery(delivery.id);
    setAttempts([]);
    setAttemptsLoading(true);
    try {
      const response = await api.listWebhookDeliveryAttempts(delivery.id);
      setAttempts(response.attempts);
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : "Could not load the attempt history.");
    } finally {
      setAttemptsLoading(false);
    }
  };

  if (!isAdmin) {
    return (
      <div className="card">
        <div className="card-body">
          <ShieldAlert size={20} />
          <p style={{ marginTop: 8 }}>
            API credentials and webhook endpoints are administered by an organisation administrator. The API
            refuses this page for any other role regardless of what the navigation shows.
          </p>
        </div>
      </div>
    );
  }

  return (
    <div style={{ display: "grid", gap: 20 }}>
      <header>
        <h1 style={{ display: "flex", alignItems: "center", gap: 8 }}>
          <KeyRound size={22} /> Enterprise API platform
        </h1>
        <p style={{ marginTop: 4 }}>
          Machine credentials scoped to this organisation, and the webhook subscriptions that carry its events
          out. Every credential is stored as a hash; a token is shown once, when it is issued.
        </p>
      </header>

      {error && (
        <div className="card" role="alert" style={{ borderColor: "var(--color-danger, #b91c1c)" }}>
          <div className="card-body" style={{ display: "flex", gap: 8 }}>
            <XCircle size={18} /> <span>{error}</span>
          </div>
        </div>
      )}
      {message && (
        <div className="card" role="status">
          <div className="card-body" style={{ display: "flex", gap: 8 }}>
            <CheckCircle2 size={18} /> <span>{message}</span>
          </div>
        </div>
      )}

      {issuedCredential && (
        <OneTimeSecret
          label="New API credential"
          value={issuedCredential.token}
          notice={issuedCredential.token_notice}
          onDismiss={() => setIssuedCredential(null)}
        />
      )}
      {issuedSecret && (
        <OneTimeSecret
          label="Webhook signing secret"
          value={issuedSecret.secret}
          notice={issuedSecret.secret_notice}
          onDismiss={() => setIssuedSecret(null)}
        />
      )}

      {/* ── Credentials ─────────────────────────────────────────────────── */}
      <section className="card">
        <div className="card-header" style={{ display: "flex", justifyContent: "space-between", gap: 8 }}>
          <strong>API credentials</strong>
          <button type="button" className="btn btn-secondary" onClick={() => void load()} disabled={loading}>
            <RefreshCw size={14} /> Refresh
          </button>
        </div>
        <div className="card-body" style={{ display: "grid", gap: 16 }}>
          {loading ? (
            <p style={{ display: "flex", gap: 8, alignItems: "center" }}>
              <Loader2 size={16} className="spin" /> Loading…
            </p>
          ) : (
            <table className="table" data-testid="credential-table">
              <thead>
                <tr>
                  <th>Label</th>
                  <th>Prefix</th>
                  <th>Scopes</th>
                  <th>Status</th>
                  <th>Last used</th>
                  <th>Expires</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {credentials.length === 0 && (
                  <tr>
                    <td colSpan={7}>No credentials yet. Issue one below; the token is shown once.</td>
                  </tr>
                )}
                {credentials.map((credential) => (
                  <tr key={credential.id}>
                    <td>{credential.label || "—"}</td>
                    <td>
                      <code>{credential.token_prefix}…</code>
                    </td>
                    <td>{credential.scopes.map(scopeLabel).join(", ") || "—"}</td>
                    <td>
                      <span className={credentialStatusBadgeClass(credential.status)}>
                        {credentialStatusLabel(credential.status)}
                      </span>
                      {credential.revoked_reason && (
                        <div style={{ fontSize: 12 }}>{credential.revoked_reason}</div>
                      )}
                    </td>
                    <td>{formatTimestamp(credential.last_used_at)}</td>
                    <td>{formatTimestamp(credential.expires_at)}</td>
                    <td>
                      {credential.status === "active" ? (
                        <button
                          type="button"
                          className="btn btn-danger"
                          disabled={busy}
                          onClick={() => void revokeCredential(credential)}
                        >
                          Revoke permanently
                        </button>
                      ) : (
                        <span style={{ fontSize: 12 }}>No further action</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}

          <div style={{ display: "grid", gap: 10, borderTop: "1px solid var(--color-border, #e5e7eb)", paddingTop: 12 }}>
            <strong>Issue a credential</strong>
            <input
              className="input"
              placeholder="Label — what will use this? (e.g. CAT connector)"
              value={label}
              maxLength={120}
              onChange={(event) => setLabel(event.target.value)}
            />
            <div style={{ display: "flex", flexWrap: "wrap", gap: 12 }}>
              {availableScopes.map((scope) => (
                <label key={scope} style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 13 }}>
                  <input
                    type="checkbox"
                    checked={selectedScopes.includes(scope)}
                    onChange={(event) =>
                      setSelectedScopes((current) =>
                        event.target.checked ? [...current, scope] : current.filter((item) => item !== scope)
                      )
                    }
                  />
                  {scopeLabel(scope)}
                </label>
              ))}
            </div>
            <p style={{ margin: 0, fontSize: 12 }}>
              A write scope also grants the matching read scope. There is no wildcard: a new permission is never
              granted to an existing credential by accident.
            </p>
            <button type="button" className="btn btn-primary" disabled={busy} onClick={() => void createCredential()}>
              <Plus size={14} /> Issue credential
            </button>
          </div>
        </div>
      </section>

      {/* ── Webhook endpoints ────────────────────────────────────────────── */}
      <section className="card">
        <div className="card-header" style={{ display: "flex", alignItems: "center", gap: 8 }}>
          <Webhook size={18} /> <strong>Webhook endpoints</strong>
        </div>
        <div className="card-body" style={{ display: "grid", gap: 16 }}>
          {loading ? (
            <p style={{ display: "flex", gap: 8, alignItems: "center" }}>
              <Loader2 size={16} className="spin" /> Loading…
            </p>
          ) : (
              <table className="table" data-testid="endpoint-table">
                <thead>
                  <tr>
                    <th>URL</th>
                    <th>Events</th>
                    <th>Status</th>
                    <th>Secret</th>
                    <th>Deliveries</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {endpoints.length === 0 && (
                    <tr>
                      <td colSpan={6}>No endpoints. Events are not sent anywhere until you add one.</td>
                    </tr>
                  )}
                  {endpoints.map((endpoint) => (
                    <tr key={endpoint.id}>
                      <td style={{ wordBreak: "break-all" }}>{endpoint.url}</td>
                      <td>{endpoint.event_types.join(", ") || "—"}</td>
                      <td>
                        <span className="badge">{endpoint.status}</span>
                      </td>
                      <td>
                        <code>{endpoint.secret_prefix}…</code>
                      </td>
                      <td style={{ fontSize: 12 }}>
                        {endpoint.delivery_counts
                          ? Object.entries(endpoint.delivery_counts)
                              .filter(([, count]) => count > 0)
                              .map(([status, count]) => `${status}: ${count}`)
                              .join(" · ") || "none"
                          : "—"}
                      </td>
                      <td style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                        <button
                          type="button"
                          className="btn btn-secondary"
                          disabled={busy}
                          onClick={() => void rotateSecret(endpoint)}
                        >
                          <RotateCcw size={14} /> Rotate secret
                        </button>
                        <button
                          type="button"
                          className="btn btn-secondary"
                          disabled={busy}
                          onClick={() => void toggleEndpoint(endpoint)}
                        >
                          {endpoint.status === "active" ? "Disable" : "Enable"}
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
          )}

          <div style={{ display: "grid", gap: 10, borderTop: "1px solid var(--color-border, #e5e7eb)", paddingTop: 12 }}>
            <strong>Add an endpoint</strong>
            <input
              className="input"
              placeholder="https://your-service.example.com/hooks/vertias"
              value={endpointUrl}
              maxLength={2048}
              onChange={(event) => setEndpointUrl(event.target.value)}
            />
            <input
              className="input"
              placeholder="Description (optional)"
              value={endpointDescription}
              maxLength={255}
              onChange={(event) => setEndpointDescription(event.target.value)}
            />
            <div style={{ display: "flex", flexWrap: "wrap", gap: 12 }}>
              {availableEvents.map((eventType) => (
                <label key={eventType} style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 13 }}>
                  <input
                    type="checkbox"
                    checked={selectedEvents.includes(eventType)}
                    onChange={(event) =>
                      setSelectedEvents((current) =>
                        event.target.checked
                          ? [...current, eventType]
                          : current.filter((item) => item !== eventType)
                      )
                    }
                  />
                  {eventType}
                </label>
              ))}
            </div>
            <p style={{ margin: 0, fontSize: 12 }}>
              The URL must be public HTTPS on port 443, 8443 or 9443. Private, loopback and link-local addresses
              are refused, so an endpoint cannot point the platform at its own network.
            </p>
            <button type="button" className="btn btn-primary" disabled={busy} onClick={() => void createEndpoint()}>
              <Plus size={14} /> Add endpoint
            </button>
          </div>
        </div>
      </section>

      {/* ── The contract ─────────────────────────────────────────────────── */}
      <section className="card" data-testid="webhook-contract">
        <div className="card-header">
          <strong>What a receiver must handle</strong>
        </div>
        <div className="card-body">
          <ul style={{ margin: 0, paddingLeft: 20 }}>
            {WEBHOOK_CONTRACT_NOTES.map((note) => (
              <li key={note} style={{ marginBottom: 6 }}>
                {note}
              </li>
            ))}
          </ul>
        </div>
      </section>

      {/* ── Deliveries ───────────────────────────────────────────────────── */}
      <section className="card">
        <div className="card-header">
          <strong>Recent deliveries</strong>
        </div>
        <div className="card-body">
          {loading ? (
            <p style={{ display: "flex", gap: 8, alignItems: "center" }}>
              <Loader2 size={16} className="spin" /> Loading…
            </p>
          ) : (
              <table className="table" data-testid="delivery-table">
                <thead>
                  <tr>
                    <th>Event</th>
                    <th>Status</th>
                    <th>Attempts</th>
                    <th>Next attempt</th>
                    <th>Last error</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {deliveries.length === 0 && (
                    <tr>
                      <td colSpan={6}>No deliveries yet.</td>
                    </tr>
                  )}
                  {deliveries.map((delivery) => (
                    <tr key={delivery.id}>
                      <td>{delivery.event_type}</td>
                      <td>
                        <span className={deliveryStatusBadgeClass(delivery.status)}>
                          {deliveryStatusLabel(delivery.status)}
                        </span>
                      </td>
                      <td>{delivery.attempt_count}</td>
                      <td>{formatTimestamp(delivery.next_attempt_at)}</td>
                      <td style={{ fontSize: 12, wordBreak: "break-word" }}>{delivery.last_error || "—"}</td>
                      <td>
                        <button
                          type="button"
                          className="btn btn-secondary"
                          onClick={() => void openAttempts(delivery)}
                        >
                          History
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
          )}

          {selectedDelivery && (
            <div style={{ marginTop: 12 }} data-testid="attempt-history">
              <strong>Attempt history</strong>
              <p style={{ fontSize: 12, margin: "4px 0 8px" }}>
                Append-only: one row per attempt, kept as evidence. A duplicate here is not a bug — delivery is
                at-least-once.
              </p>
              <table className="table">
                <thead>
                  <tr>
                    <th>#</th>
                    <th>Outcome</th>
                    <th>HTTP</th>
                    <th>Error</th>
                    <th>When</th>
                  </tr>
                </thead>
                <tbody>
                  {attemptsLoading && (
                    <tr>
                      <td colSpan={5}>Loading attempt history…</td>
                    </tr>
                  )}
                  {!attemptsLoading && attempts.length === 0 && (
                    <tr>
                      <td colSpan={5}>No attempts recorded for this delivery yet.</td>
                    </tr>
                  )}
                  {attempts.map((attempt) => (
                    <tr key={attempt.attempt_number}>
                      <td>{attempt.attempt_number}</td>
                      <td>{attempt.outcome}</td>
                      <td>{attempt.response_status ?? "—"}</td>
                      <td>{attempt.error || "—"}</td>
                      <td>{formatTimestamp(attempt.attempted_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </section>
    </div>
  );
}

export default ApiPlatformView;
