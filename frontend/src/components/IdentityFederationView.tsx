import { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Copy,
  KeyRound,
  Link2,
  Link2Off,
  Loader2,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  Users,
  XCircle,
} from "lucide-react";
import { api } from "../api/client";
import { ApiClientError } from "../types/cat";
import type {
  IdentityLinkDto,
  IdentityProviderDiagnosisDto,
  IdentityProviderDto,
  IdentityProviderPayload,
  ScimGroupDto,
  ScimTokenDto,
  ScimTokenIssuedDto,
} from "../types/cat";

/* ═══════════════════════════════════════════════════════════════════════════
   PHASE 24 — Federated sign-in & directory provisioning (/admin/identity)

   Three rules shape this screen, and each of them is visible rather than implied:

   1. **A secret is shown once.** The client secret field is write-only, and an issued SCIM token is rendered
      in a one-time block that no list is allowed to reproduce. The provider table has no secret column at
      all, because the API has no secret field to put in one.
   2. **Enabling is a claim the server verifies.** The Enable button is a request to the server, which runs a
      live discovery check first; if that check fails the provider stays disabled and this screen shows the
      diagnosis. The UI never decides on its own that a provider is healthy.
   3. **Break-glass is stated, not hidden.** Local sign-in survives for `admin` and `platform_admin` while SSO
      is enforced, so a tenant whose identity provider is down can still be repaired. That is written on the
      page, since an administrator who does not know it will assume the opposite under pressure.
   ═══════════════════════════════════════════════════════════════════════════ */

/* ── Presentation helpers (exported so the UI tests can pin the wording) ──── */

/** How a provider's state reads to an operator. A disabled provider is not "off" — nobody can sign in with it. */
export function providerStatusLabel(status: string | undefined): string {
  switch (status) {
    case "active":
      return "Active — sign-in available";
    case "disabled":
      return "Disabled — sign-in refused";
    default:
      return status ? status : "Unknown";
  }
}

export function providerStatusBadgeClass(status: string | undefined): string {
  switch (status) {
    case "active":
      return "badge badge-success";
    case "disabled":
      return "badge badge-warning";
    default:
      return "badge";
  }
}

/**
 * What a link policy actually does to a person who arrives with a valid token.
 *
 * The distinction that matters most is `auto_provision`: it is the only policy that *creates* a user, and an
 * administrator choosing it should be able to see that sentence rather than infer it.
 */
export function linkPolicyLabel(policy: string | undefined): string {
  switch (policy) {
    case "disabled":
      return "No linking — SSO sign-in refused for everyone";
    case "existing_only":
      return "Existing accounts only — a first-time user is refused";
    case "verified_email":
      return "Link to an existing account when the e-mail is verified";
    case "auto_provision":
      return "Create an account on first sign-in";
    default:
      return policy ? policy : "Unknown";
  }
}

/** Whether a policy can create an account, which is the one that deserves an explicit warning. */
export function linkPolicyProvisions(policy: string | undefined): boolean {
  return policy === "auto_provision";
}

export function linkPolicyBadgeClass(policy: string | undefined): string {
  switch (policy) {
    case "disabled":
      return "badge badge-danger";
    case "existing_only":
      return "badge";
    case "verified_email":
      return "badge badge-blue";
    case "auto_provision":
      return "badge badge-warning";
    default:
      return "badge";
  }
}

/** The MFA posture a federated sign-in inherits or overrides. It can tighten federation, never loosen local MFA. */
export function mfaRequirementLabel(requirement: string | undefined): string {
  switch (requirement) {
    case "inherit":
      return "Inherit the organisation policy";
    case "require":
      return "Always require MFA, even if the provider asserts one";
    case "off":
      return "Do not add a platform MFA step for federated sign-in";
    default:
      return requirement ? requirement : "Unknown";
  }
}

/**
 * The one-line verdict of a connection check.
 *
 * A failed check names *which* precondition failed, because "SSO is broken" is not something an operator can
 * act on. A ready check says so without promising that anybody has actually signed in.
 */
export function diagnosisSummary(diagnosis: IdentityProviderDiagnosisDto | null | undefined): string {
  if (!diagnosis) return "Not checked yet.";
  if (diagnosis.ready) {
    return "Every precondition passed. This proves the configuration is usable, not that anyone has signed in.";
  }
  const failed = diagnosis.checks.filter((check) => check.status === "failed");
  if (failed.length === 0) {
    return diagnosis.blocking_problem || "The check did not complete.";
  }
  const first = failed[0];
  return `Blocked by '${first.name}': ${first.detail}`;
}

export function diagnosisCheckBadgeClass(status: string): string {
  switch (status) {
    case "ok":
      return "badge badge-success";
    case "failed":
      return "badge badge-danger";
    default:
      return "badge";
  }
}

/** A provisioning token's state, in the only vocabulary that matters: can a directory use it right now? */
export function scimTokenStatusLabel(token: ScimTokenDto): string {
  if (token.revoked_at) return "Revoked";
  if (token.expires_at && new Date(token.expires_at).getTime() <= Date.now()) return "Expired";
  return token.status === "active" ? "Active" : token.status;
}

export function scimTokenBadgeClass(token: ScimTokenDto): string {
  if (token.revoked_at) return "badge badge-danger";
  if (token.expires_at && new Date(token.expires_at).getTime() <= Date.now()) return "badge badge-warning";
  return token.status === "active" ? "badge badge-success" : "badge";
}

/**
 * The role a directory group may grant, or the reason none can be granted.
 *
 * `platform_admin` and `client` are absent from the assignable list on purpose: a directory group is tenant
 * data, and neither of those roles is tenant-scoped. This function is the only place that wording lives.
 */
export function groupRoleMappingLabel(mapping: string | null | undefined): string {
  return mapping ? `Grants '${mapping}'` : "No role granted — membership is informational";
}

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

function describeError(exc: unknown): string {
  if (exc instanceof ApiClientError) {
    const hint = exc.recoveryHint ? ` ${exc.recoveryHint}` : "";
    return `${exc.message}${hint}`;
  }
  return exc instanceof Error ? exc.message : "Unexpected error.";
}

/* ── Draft state ──────────────────────────────────────────────────────────── */

interface ProviderDraft {
  provider_key: string;
  display_name: string;
  issuer: string;
  client_id: string;
  client_secret: string;
  scopes: string;
  link_policy: string;
  email_claim: string;
  name_claim: string;
  subject_claim: string;
  mfa_requirement: string;
  allow_local_fallback: boolean;
  require_verified_email: boolean;
}

const EMPTY_DRAFT: ProviderDraft = {
  provider_key: "",
  display_name: "",
  issuer: "",
  client_id: "",
  client_secret: "",
  scopes: "openid email profile",
  link_policy: "disabled",
  email_claim: "email",
  name_claim: "name",
  subject_claim: "sub",
  mfa_requirement: "inherit",
  allow_local_fallback: false,
  require_verified_email: true,
};

const LINK_POLICIES = ["disabled", "existing_only", "verified_email", "auto_provision"];
const MFA_REQUIREMENTS = ["inherit", "require", "off"];

function draftFrom(provider: IdentityProviderDto): ProviderDraft {
  return {
    provider_key: provider.provider_key,
    display_name: provider.display_name,
    issuer: provider.issuer,
    client_id: provider.client_id,
    client_secret: "",
    scopes: provider.scopes,
    link_policy: provider.link_policy,
    email_claim: provider.email_claim,
    name_claim: provider.name_claim,
    subject_claim: provider.subject_claim,
    mfa_requirement: provider.mfa_requirement,
    allow_local_fallback: provider.allow_local_fallback,
    require_verified_email: provider.require_verified_email,
  };
}

/* ── Sub-views ────────────────────────────────────────────────────────────── */

const OneTimeToken: React.FC<{ issued: ScimTokenIssuedDto; onDismiss: () => void }> = ({
  issued,
  onDismiss,
}) => {
  const [copied, setCopied] = useState(false);
  return (
    <div className="banner banner-warning" role="status" data-testid="scim-token-issued">
      <div>
        <strong>Copy this token now — it is shown once.</strong>
        <div className="kpi-meta">{issued.warning}</div>
        <pre
          data-testid="scim-token-value"
          style={{
            margin: "8px 0",
            padding: "8px 10px",
            background: "var(--bg-subtle)",
            border: "1px solid var(--border)",
            borderRadius: "var(--radius-sm)",
            whiteSpace: "pre-wrap",
            wordBreak: "break-all",
            fontSize: 12,
          }}
        >
          {issued.token}
        </pre>
        <div className="inline-chips">
          <button
            type="button"
            className="btn btn-xs"
            onClick={() => {
              void navigator.clipboard?.writeText(issued.token);
              setCopied(true);
            }}
            data-testid="scim-token-copy"
          >
            <Copy size={12} aria-hidden="true" /> {copied ? "Copied" : "Copy token"}
          </button>
          <button
            type="button"
            className="btn btn-xs"
            onClick={onDismiss}
            data-testid="scim-token-dismiss"
          >
            <XCircle size={12} aria-hidden="true" /> I have stored it
          </button>
        </div>
      </div>
    </div>
  );
};

/* ── Main view ────────────────────────────────────────────────────────────── */

export function IdentityFederationView({
  currentRole,
}: {
  /** Shown for context only. The API is the authority: every write below is refused server-side for a role
   *  that may not perform it, and this component never widens that. */
  currentRole?: string;
}) {
  const [tab, setTab] = useState<"providers" | "links" | "scim">("providers");
  const [providers, setProviders] = useState<IdentityProviderDto[]>([]);
  const [links, setLinks] = useState<IdentityLinkDto[]>([]);
  const [tokens, setTokens] = useState<ScimTokenDto[]>([]);
  const [groups, setGroups] = useState<ScimGroupDto[]>([]);
  const [assignableRoles, setAssignableRoles] = useState<string[]>([]);
  const [reservedNote, setReservedNote] = useState<string>("");

  const [diagnoses, setDiagnoses] = useState<Record<string, IdentityProviderDiagnosisDto>>({});
  const [issued, setIssued] = useState<ScimTokenIssuedDto | null>(null);
  const [draft, setDraft] = useState<ProviderDraft>(EMPTY_DRAFT);
  const [editing, setEditing] = useState<IdentityProviderDto | null>(null);
  const [busy, setBusy] = useState<string>("");
  const [error, setError] = useState<string>("");
  const [notice, setNotice] = useState<string>("");
  const [reason, setReason] = useState<string>("");
  const [tokenDays, setTokenDays] = useState<string>("");
  const [tokenLabel, setTokenLabel] = useState<string>("");

  const loadProviders = useCallback(async () => {
    const response = await api.listIdentityProviders();
    setProviders(response.providers);
    return response.providers;
  }, []);

  const loadLinks = useCallback(async () => {
    const response = await api.listIdentityLinks();
    setLinks(response.links);
    return response.links;
  }, []);

  const loadScim = useCallback(async () => {
    const [tokenResponse, groupResponse] = await Promise.all([
      api.listScimTokens(),
      api.listScimGroups(),
    ]);
    setTokens(tokenResponse.tokens);
    setGroups(groupResponse.groups);
    setAssignableRoles(groupResponse.assignable_roles);
    setReservedNote(groupResponse.reserved_roles_note);
  }, []);

  const act = useCallback(async (label: string, action: () => Promise<void>) => {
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
  }, []);

  const refresh = useCallback(async () => {
    await act("refresh", async () => {
      await loadProviders();
      await loadLinks();
      await loadScim();
    });
  }, [act, loadProviders, loadLinks, loadScim]);

  useEffect(() => {
    void refresh();
    // Once on mount; every later refresh is explicit so a stale load cannot overwrite an edit in progress.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const payloadFrom = (source: ProviderDraft): IdentityProviderPayload => ({
    provider_key: source.provider_key.trim(),
    display_name: source.display_name.trim(),
    issuer: source.issuer.trim(),
    client_id: source.client_id.trim(),
    // An empty field means "leave the stored secret alone", which is why it is sent as null rather than "".
    client_secret: source.client_secret.trim() ? source.client_secret.trim() : null,
    scopes: source.scopes.trim(),
    link_policy: source.link_policy,
    email_claim: source.email_claim.trim(),
    name_claim: source.name_claim.trim(),
    subject_claim: source.subject_claim.trim(),
    mfa_requirement: source.mfa_requirement,
    allow_local_fallback: source.allow_local_fallback,
    require_verified_email: source.require_verified_email,
  });

  const handleSaveProvider = () =>
    act("save", async () => {
      if (editing) {
        const updated = await api.updateIdentityProvider(
          editing.id,
          payloadFrom(draft),
          editing.version,
        );
        setEditing(updated);
        setDraft(draftFrom(updated));
        setNotice("Provider saved. It stays disabled until a connection check passes and you enable it.");
      } else {
        const created = await api.createIdentityProvider(payloadFrom(draft));
        setEditing(created);
        setDraft(draftFrom(created));
        setNotice(
          "Provider created and left disabled. Run the connection check, then enable it — enabling alone cannot make a broken configuration work.",
        );
      }
      await loadProviders();
    });

  const handleCheck = (provider: IdentityProviderDto) =>
    act(`check:${provider.id}`, async () => {
      const diagnosis = await api.checkIdentityProvider(provider.id);
      setDiagnoses((previous) => ({ ...previous, [provider.id]: diagnosis }));
    });

  const handleToggleStatus = (provider: IdentityProviderDto) =>
    act(`status:${provider.id}`, async () => {
      const enabling = provider.status !== "active";
      const updated = await api.setIdentityProviderStatus(provider.id, {
        enabled: enabling,
        expected_version: provider.version,
      });
      await loadProviders();
      if (enabling) {
        setNotice(
          `'${updated.provider_key}' is active. Local sign-in still works for admin and platform_admin as break-glass.`,
        );
      } else {
        setNotice(`'${updated.provider_key}' is disabled: nobody can sign in through it.`);
      }
    });

  const handleUnlink = (link: IdentityLinkDto) =>
    act(`unlink:${link.id}`, async () => {
      if (reason.trim().length < 3) {
        setError("A reason of at least 3 characters is required to unlink an identity.");
        return;
      }
      const updated = await api.unlinkIdentity(link.id, {
        reason: reason.trim(),
        revoke_sessions: true,
      });
      setNotice(
        updated.revoked_at
          ? `Unlinked, and that person's sessions were revoked. They must sign in again; SSO will no longer match them to this account.`
          : "Unlinked.",
      );
      setReason("");
      await loadLinks();
    });

  const handleIssueToken = () =>
    act("issue-token", async () => {
      const days = tokenDays.trim() ? Number(tokenDays) : null;
      if (days !== null && (!Number.isFinite(days) || days < 1 || days > 730)) {
        setError("An expiry must be between 1 and 730 days, or left blank for no expiry.");
        return;
      }
      const created = await api.createScimToken({
        label: tokenLabel.trim(),
        expires_in_days: days,
      });
      setIssued(created);
      setTokenLabel("");
      setTokenDays("");
      await loadScim();
    });

  const handleRevokeToken = (token: ScimTokenDto) =>
    act(`revoke-token:${token.id}`, async () => {
      if (reason.trim().length < 3) {
        setError("A reason of at least 3 characters is required to revoke a provisioning token.");
        return;
      }
      await api.revokeScimToken(token.id, reason.trim());
      setReason("");
      setNotice("Token revoked. Any directory still presenting it now receives the same refusal as an unknown token.");
      await loadScim();
    });

  const handleRoleMapping = (group: ScimGroupDto, mapping: string) =>
    act(`mapping:${group.id}`, async () => {
      await api.setScimGroupRoleMapping(group.id, mapping || null);
      await loadScim();
    });

  const tabButton = (key: typeof tab, label: string, icon: React.ReactNode) => (
    <button
      type="button"
      role="tab"
      aria-selected={tab === key}
      className={`tab-btn ${tab === key ? "active" : ""}`}
      onClick={() => setTab(key)}
      data-testid={`identity-tab-${key}`}
    >
      {icon} {label}
    </button>
  );

  return (
    <div className="page-container" data-testid="identity-federation-view">
      <div className="page-header">
        <div>
          <h1 className="page-title">Identity federation, SSO &amp; SCIM</h1>
          <p className="page-subtitle">
            Connect an OpenID Connect provider so people sign in with their directory account, and let that
            directory provision and deprovision accounts over SCIM 2.0.
            {currentRole ? ` Signed in as ${currentRole}.` : ""}
          </p>
        </div>
        <button
          type="button"
          className="btn"
          onClick={() => void refresh()}
          disabled={Boolean(busy)}
          data-testid="identity-refresh"
        >
          {busy === "refresh" ? (
            <Loader2 size={14} className="spin" aria-hidden="true" />
          ) : (
            <RefreshCw size={14} aria-hidden="true" />
          )}{" "}
          Refresh
        </button>
      </div>

      <div className="banner banner-info" role="note" data-testid="identity-breakglass-note">
        <ShieldCheck size={16} aria-hidden="true" /> <strong>Break-glass.</strong>{" "}
        While SSO is enforced, local password sign-in remains available to <code>admin</code> and{" "}
        <code>platform_admin</code> only, so a tenant whose identity provider is unreachable can still be
        repaired. Every other role must sign in through the provider.
      </div>

      {error && (
        <div className="banner banner-error" role="alert" data-testid="identity-error">
          <AlertTriangle size={16} aria-hidden="true" /> {error}
        </div>
      )}
      {notice && (
        <div className="banner banner-success" role="status" data-testid="identity-notice">
          <CheckCircle2 size={16} aria-hidden="true" /> {notice}
        </div>
      )}

      <div className="tabs-bar" role="tablist">
        {tabButton("providers", "Providers", <ShieldCheck size={14} />)}
        {tabButton("links", "Linked identities", <Link2 size={14} />)}
        {tabButton("scim", "Provisioning (SCIM)", <KeyRound size={14} />)}
      </div>

      {/* ── Providers ─────────────────────────────────────────────────────── */}
      {tab === "providers" && (
        <div>
          <div className="card" style={{ marginBottom: 18 }}>
            <div className="card-header">
              <h2 className="card-title">Configured providers</h2>
              <span className="kpi-meta">{providers.length} configured</span>
            </div>
            <div className="card-body">
              {providers.length === 0 ? (
                <p className="empty-state" data-testid="identity-no-providers">
                  No provider is configured. Until one exists and is active, every person signs in with a local
                  password.
                </p>
              ) : (
                <div className="data-table-wrap">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>Provider</th>
                        <th>State</th>
                        <th>Linking</th>
                        <th>Secret</th>
                        <th>Actions</th>
                      </tr>
                    </thead>
                    <tbody>
                      {providers.map((provider) => (
                        <tr key={provider.id} data-testid="identity-provider-row">
                          <td>
                            <strong>{provider.display_name || provider.provider_key}</strong>
                            <div className="kpi-meta">
                              <code>{provider.provider_key}</code> · {provider.issuer}
                            </div>
                            <div className="kpi-meta">
                              Callback: <code>{provider.callback_path}</code>
                            </div>
                          </td>
                          <td>
                            <span className={providerStatusBadgeClass(provider.status)}>
                              {providerStatusLabel(provider.status)}
                            </span>
                            <div className="kpi-meta">version {provider.version}</div>
                            {provider.mfa_requirement !== "inherit" && (
                              <div className="kpi-meta">
                                MFA: {mfaRequirementLabel(provider.mfa_requirement)}
                              </div>
                            )}
                          </td>
                          <td>
                            <span className={linkPolicyBadgeClass(provider.link_policy)}>
                              {linkPolicyLabel(provider.link_policy)}
                            </span>
                            {linkPolicyProvisions(provider.link_policy) && (
                              <div className="kpi-meta">
                                Anyone the provider authenticates is created here.
                              </div>
                            )}
                          </td>
                          <td>
                            {provider.has_client_secret ? (
                              <span className="badge badge-success">Stored</span>
                            ) : (
                              <span className="badge badge-danger">Not set</span>
                            )}
                            {provider.secret_needs_rotation && (
                              <div className="kpi-meta">
                                <AlertTriangle size={11} aria-hidden="true" /> Key version{" "}
                                {provider.client_secret_key_version} needs rotation.
                              </div>
                            )}
                          </td>
                          <td>
                            <div className="inline-chips">
                              <button
                                type="button"
                                className="btn btn-xs"
                                disabled={Boolean(busy)}
                                onClick={() => {
                                  setEditing(provider);
                                  setDraft(draftFrom(provider));
                                  setNotice("");
                                }}
                                data-testid="identity-edit-provider"
                              >
                                Edit
                              </button>
                              <button
                                type="button"
                                className="btn btn-xs"
                                disabled={Boolean(busy)}
                                onClick={() => void handleCheck(provider)}
                                data-testid="identity-check-provider"
                              >
                                {busy === `check:${provider.id}` ? (
                                  <Loader2 size={12} className="spin" aria-hidden="true" />
                                ) : (
                                  <ShieldAlert size={12} aria-hidden="true" />
                                )}{" "}
                                Check
                              </button>
                              <button
                                type="button"
                                className={
                                  provider.status === "active" ? "btn btn-xs btn-danger" : "btn btn-xs btn-primary"
                                }
                                disabled={Boolean(busy)}
                                onClick={() => void handleToggleStatus(provider)}
                                data-testid="identity-toggle-provider"
                              >
                                {provider.status === "active" ? "Disable" : "Enable"}
                              </button>
                            </div>
                            {diagnoses[provider.id] && (
                              <div
                                className="kpi-meta"
                                data-testid="identity-diagnosis"
                                style={{ marginTop: 6 }}
                              >
                                <span
                                  className={
                                    diagnoses[provider.id].ready
                                      ? "badge badge-success"
                                      : "badge badge-danger"
                                  }
                                >
                                  {diagnoses[provider.id].ready ? "Ready" : "Blocked"}
                                </span>{" "}
                                {diagnosisSummary(diagnoses[provider.id])}
                                <div className="kpi-meta">
                                  Callback URL: <code>{diagnoses[provider.id].callback_url}</code>
                                </div>
                              </div>
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          </div>

          {tab === "providers" && (
            <div className="card" data-testid="identity-provider-form">
              <div className="card-header">
                <h2 className="card-title">
                  {editing ? `Edit '${editing.provider_key}'` : "Add a provider"}
                </h2>
                {editing && (
                  <button
                    type="button"
                    className="btn btn-xs"
                    onClick={() => {
                      setEditing(null);
                      setDraft(EMPTY_DRAFT);
                    }}
                    data-testid="identity-cancel-edit"
                  >
                    Cancel
                  </button>
                )}
              </div>
              <div className="card-body">
                <div className="kpi-grid">
                  <div>
                    <label className="field-label" htmlFor="provider-key">
                      Provider key
                    </label>
                    <input
                      id="provider-key"
                      className="input"
                      value={draft.provider_key}
                      disabled={Boolean(editing)}
                      onChange={(event) =>
                        setDraft((previous) => ({ ...previous, provider_key: event.target.value }))
                      }
                      data-testid="identity-provider-key"
                    />
                    <div className="kpi-meta">Appears in the callback path; it cannot be changed later.</div>
                  </div>
                  <div>
                    <label className="field-label" htmlFor="provider-display">
                      Display name
                    </label>
                    <input
                      id="provider-display"
                      className="input"
                      value={draft.display_name}
                      onChange={(event) =>
                        setDraft((previous) => ({ ...previous, display_name: event.target.value }))
                      }
                      data-testid="identity-provider-display"
                    />
                  </div>
                  <div>
                    <label className="field-label" htmlFor="provider-issuer">
                      Issuer URL
                    </label>
                    <input
                      id="provider-issuer"
                      className="input"
                      placeholder="https://login.example.com/tenant"
                      value={draft.issuer}
                      onChange={(event) =>
                        setDraft((previous) => ({ ...previous, issuer: event.target.value }))
                      }
                      data-testid="identity-provider-issuer"
                    />
                    <div className="kpi-meta">Must be https and must match the issuer in the discovery document.</div>
                  </div>
                  <div>
                    <label className="field-label" htmlFor="provider-client">
                      Client ID
                    </label>
                    <input
                      id="provider-client"
                      className="input"
                      value={draft.client_id}
                      onChange={(event) =>
                        setDraft((previous) => ({ ...previous, client_id: event.target.value }))
                      }
                      data-testid="identity-provider-client-id"
                    />
                  </div>
                  <div>
                    <label className="field-label" htmlFor="provider-secret">
                      Client secret
                    </label>
                    <input
                      id="provider-secret"
                      className="input"
                      type="password"
                      autoComplete="new-password"
                      placeholder={editing?.has_client_secret ? "Leave blank to keep the stored secret" : ""}
                      value={draft.client_secret}
                      onChange={(event) =>
                        setDraft((previous) => ({ ...previous, client_secret: event.target.value }))
                      }
                      data-testid="identity-provider-secret"
                    />
                    <div className="kpi-meta">
                      Write-only: it is never returned by the API, so it can never be displayed here.
                    </div>
                  </div>
                  <div>
                    <label className="field-label" htmlFor="provider-scopes">
                      Scopes
                    </label>
                    <input
                      id="provider-scopes"
                      className="input"
                      value={draft.scopes}
                      onChange={(event) =>
                        setDraft((previous) => ({ ...previous, scopes: event.target.value }))
                      }
                      data-testid="identity-provider-scopes"
                    />
                  </div>
                  <div>
                    <label className="field-label" htmlFor="provider-link-policy">
                      Linking policy
                    </label>
                    <select
                      id="provider-link-policy"
                      className="select"
                      value={draft.link_policy}
                      onChange={(event) =>
                        setDraft((previous) => ({ ...previous, link_policy: event.target.value }))
                      }
                      data-testid="identity-provider-link-policy"
                    >
                      {LINK_POLICIES.map((policy) => (
                        <option key={policy} value={policy}>
                          {linkPolicyLabel(policy)}
                        </option>
                      ))}
                    </select>
                    {linkPolicyProvisions(draft.link_policy) && (
                      <div className="kpi-meta">
                        <AlertTriangle size={11} aria-hidden="true" /> This policy creates accounts for people
                        this platform has never seen.
                      </div>
                    )}
                  </div>
                  <div>
                    <label className="field-label" htmlFor="provider-mfa">
                      MFA for federated sign-in
                    </label>
                    <select
                      id="provider-mfa"
                      className="select"
                      value={draft.mfa_requirement}
                      onChange={(event) =>
                        setDraft((previous) => ({ ...previous, mfa_requirement: event.target.value }))
                      }
                      data-testid="identity-provider-mfa"
                    >
                      {MFA_REQUIREMENTS.map((requirement) => (
                        <option key={requirement} value={requirement}>
                          {mfaRequirementLabel(requirement)}
                        </option>
                      ))}
                    </select>
                  </div>
                </div>

                <div className="inline-chips" style={{ marginTop: 12 }}>
                  <label className="kpi-meta">
                    <input
                      type="checkbox"
                      checked={draft.require_verified_email}
                      onChange={(event) =>
                        setDraft((previous) => ({
                          ...previous,
                          require_verified_email: event.target.checked,
                        }))
                      }
                      data-testid="identity-provider-verified-email"
                    />{" "}
                    Refuse a sign-in whose e-mail the provider has not verified
                  </label>
                  <label className="kpi-meta">
                    <input
                      type="checkbox"
                      checked={draft.allow_local_fallback}
                      onChange={(event) =>
                        setDraft((previous) => ({
                          ...previous,
                          allow_local_fallback: event.target.checked,
                        }))
                      }
                      data-testid="identity-provider-local-fallback"
                    />{" "}
                    Keep local password sign-in available for this tenant
                  </label>
                </div>

                <div className="inline-chips" style={{ marginTop: 12 }}>
                  <button
                    type="button"
                    className="btn btn-primary"
                    disabled={Boolean(busy)}
                    onClick={() => void handleSaveProvider()}
                    data-testid="identity-save-provider"
                  >
                    {editing ? "Save changes" : "Create provider"}
                  </button>
                  <span className="kpi-meta">
                    Saving never enables the provider. Enabling is a separate action the server verifies.
                  </span>
                </div>
              </div>
            </div>
          )}

          <div className="card" style={{ marginTop: 18 }}>
            <div className="card-header">
              <h2 className="card-title">Claim mapping</h2>
            </div>
            <div className="card-body">
              <div className="kpi-grid">
                <div>
                  <label className="field-label" htmlFor="provider-email-claim">
                    E-mail claim
                  </label>
                  <input
                    id="provider-email-claim"
                    className="input"
                    value={draft.email_claim}
                    onChange={(event) =>
                      setDraft((previous) => ({ ...previous, email_claim: event.target.value }))
                    }
                    data-testid="identity-provider-email-claim"
                  />
                </div>
                <div>
                  <label className="field-label" htmlFor="provider-name-claim">
                    Name claim
                  </label>
                  <input
                    id="provider-name-claim"
                    className="input"
                    value={draft.name_claim}
                    onChange={(event) =>
                      setDraft((previous) => ({ ...previous, name_claim: event.target.value }))
                    }
                    data-testid="identity-provider-name-claim"
                  />
                </div>
                <div>
                  <label className="field-label" htmlFor="provider-subject-claim">
                    Subject claim
                  </label>
                  <input
                    id="provider-subject-claim"
                    className="input"
                    value={draft.subject_claim}
                    onChange={(event) =>
                      setDraft((previous) => ({ ...previous, subject_claim: event.target.value }))
                    }
                    data-testid="identity-provider-subject-claim"
                  />
                  <div className="kpi-meta">
                    The subject is the only identity this platform treats as stable; the e-mail is a hint used
                    once, under policy.
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* ── Links ─────────────────────────────────────────────────────────── */}
      {tab === "links" && (
        <div className="card">
          <div className="card-header">
            <h2 className="card-title">
              <Users size={16} aria-hidden="true" /> Linked identities
            </h2>
            <span className="kpi-meta">{links.filter((link) => link.active).length} active of {links.length}</span>
          </div>
          <div className="card-body">
            {links.length === 0 ? (
              <p className="empty-state" data-testid="identity-no-links">
                Nobody has signed in through a provider yet. A link is created when a person signs in; it is not
                something an administrator authors in advance.
              </p>
            ) : (
              <div className="data-table-wrap">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Person</th>
                      <th>Provider</th>
                      <th>Subject</th>
                      <th>Last sign-in</th>
                      <th>State</th>
                      <th>Unlink</th>
                    </tr>
                  </thead>
                  <tbody>
                    {links.map((link) => (
                      <tr key={link.id} data-testid="identity-link-row">
                        <td>
                          <strong>{link.user_display_name || link.user_email}</strong>
                          <div className="kpi-meta">{link.user_email}</div>
                        </td>
                        <td>
                          <code>{link.provider_key}</code>
                          <div className="kpi-meta">{link.issuer}</div>
                        </td>
                        <td>
                          <code data-testid="identity-link-subject">{link.subject}</code>
                          <div className="kpi-meta">linked as {link.email_at_link || "—"}</div>
                        </td>
                        <td>{formatInstant(link.last_login_at)}</td>
                        <td>
                          <span className={link.active ? "badge badge-success" : "badge badge-danger"}>
                            {link.active ? "Active" : "Revoked"}
                          </span>
                          {link.revoked_reason && (
                            <div className="kpi-meta">{link.revoked_reason}</div>
                          )}
                        </td>
                        <td>
                          {link.active ? (
                            <button
                              type="button"
                              className="btn btn-xs btn-danger"
                              disabled={Boolean(busy)}
                              onClick={() => void handleUnlink(link)}
                              data-testid="identity-unlink"
                            >
                              <Link2Off size={12} aria-hidden="true" /> Unlink
                            </button>
                          ) : (
                            <span className="kpi-meta">—</span>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            <div className="inline-chips" style={{ marginTop: 12 }}>
              <input
                className="input"
                placeholder="Reason (required, at least 3 characters)"
                value={reason}
                onChange={(event) => setReason(event.target.value)}
                data-testid="identity-unlink-reason"
                aria-label="Reason for unlinking"
              />
              <span className="kpi-meta">
                Unlinking also revokes that person's sessions. It does not delete their account.
              </span>
            </div>
          </div>
        </div>
      )}

      {/* ── SCIM ──────────────────────────────────────────────────────────── */}
      {tab === "scim" && (
        <div>
          {issued && <OneTimeToken issued={issued} onDismiss={() => setIssued(null)} />}

          <div className="card" style={{ marginBottom: 18 }}>
            <div className="card-header">
              <h2 className="card-title">
                <KeyRound size={16} aria-hidden="true" /> Provisioning tokens
              </h2>
            </div>
            <div className="card-body">
              <div className="inline-chips">
                <input
                  className="input"
                  placeholder="Label (for example: Okta production)"
                  value={tokenLabel}
                  onChange={(event) => setTokenLabel(event.target.value)}
                  data-testid="scim-token-label"
                  aria-label="Provisioning token label"
                />
                <input
                  className="input"
                  placeholder="Expires in days (optional)"
                  value={tokenDays}
                  onChange={(event) => setTokenDays(event.target.value)}
                  data-testid="scim-token-days"
                  aria-label="Provisioning token expiry in days"
                />
                <button
                  type="button"
                  className="btn btn-primary"
                  disabled={Boolean(busy)}
                  onClick={() => void handleIssueToken()}
                  data-testid="scim-token-issue"
                >
                  Issue token
                </button>
              </div>
              <p className="kpi-meta">
                The token is shown once, in this page, at the moment it is issued. It is stored only as a hash,
                so a lost token is rotated rather than recovered.
              </p>

              {tokens.length === 0 ? (
                <p className="empty-state" data-testid="scim-no-tokens">
                  No provisioning token exists, so no directory can reach the SCIM endpoints.
                </p>
              ) : (
                <div className="data-table-wrap">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>Label</th>
                        <th>Prefix</th>
                        <th>State</th>
                        <th>Expires</th>
                        <th>Last used</th>
                        <th>Revoke</th>
                      </tr>
                    </thead>
                    <tbody>
                      {tokens.map((token) => (
                        <tr key={token.id} data-testid="scim-token-row">
                          <td>{token.label || "(unlabelled)"}</td>
                          <td>
                            <code>{token.token_prefix}…</code>
                          </td>
                          <td>
                            <span className={scimTokenBadgeClass(token)}>
                              {scimTokenStatusLabel(token)}
                            </span>
                            {token.revoked_reason && (
                              <div className="kpi-meta">{token.revoked_reason}</div>
                            )}
                          </td>
                          <td>{token.expires_at ? formatInstant(token.expires_at) : "No expiry"}</td>
                          <td>{formatInstant(token.last_used_at)}</td>
                          <td>
                            {token.revoked_at ? (
                              <span className="kpi-meta">—</span>
                            ) : (
                              <button
                                type="button"
                                className="btn btn-xs btn-danger"
                                disabled={Boolean(busy)}
                                onClick={() => void handleRevokeToken(token)}
                                data-testid="scim-token-revoke"
                              >
                                Revoke
                              </button>
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
              <div className="inline-chips" style={{ marginTop: 12 }}>
                <input
                  className="input"
                  placeholder="Reason (required, at least 3 characters)"
                  value={reason}
                  onChange={(event) => setReason(event.target.value)}
                  data-testid="scim-revoke-reason"
                  aria-label="Reason for revoking the token"
                />
                <span className="kpi-meta">Revoking is terminal for that token; issue a new one instead.</span>
              </div>
            </div>
          </div>

          <div className="card">
            <div className="card-header">
              <h2 className="card-title">Directory groups</h2>
              <span className="kpi-meta">{groups.length} provisioned</span>
            </div>
            <div className="card-body">
              {reservedNote && (
                <p className="kpi-meta" data-testid="scim-reserved-note">
                  {reservedNote}
                </p>
              )}
              {groups.length === 0 ? (
                <p className="empty-state" data-testid="scim-no-groups">
                  No group has been pushed by a directory. A group grants nothing until a role is mapped onto it
                  here.
                </p>
              ) : (
                <div className="data-table-wrap">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>Group</th>
                        <th>Members</th>
                        <th>Role granted</th>
                      </tr>
                    </thead>
                    <tbody>
                      {groups.map((group) => (
                        <tr key={group.id} data-testid="scim-group-row">
                          <td>
                            <strong>{group.display_name}</strong>
                            <div className="kpi-meta">
                              <code>{group.external_id || "no external id"}</code>
                            </div>
                          </td>
                          <td>{group.member_count}</td>
                          <td>
                            <span className={group.role_mapping ? "badge badge-blue" : "badge"}>
                              {groupRoleMappingLabel(group.role_mapping)}
                            </span>
                            <select
                              className="select"
                              aria-label={`Role for ${group.display_name}`}
                              value={group.role_mapping || ""}
                              disabled={Boolean(busy)}
                              onChange={(event) => void handleRoleMapping(group, event.target.value)}
                              data-testid="scim-group-role-select"
                              style={{ marginLeft: 8 }}
                            >
                              <option value="">No role</option>
                              {assignableRoles.map((role) => (
                                <option key={role} value={role}>
                                  {role}
                                </option>
                              ))}
                            </select>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

export default IdentityFederationView;
