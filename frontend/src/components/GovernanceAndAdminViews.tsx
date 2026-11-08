import React, { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  ArrowUpRight,
  BarChart3,
  CheckCircle2,
  Cpu,
  History,
  Link2,
  Package,
  Plus,
  ShieldAlert,
  ShieldCheck,
  UserPlus,
  Users,
} from "lucide-react";
import { api } from "../api/client";
import { useRouter } from "../router";
import { DeliveryReportingPanel } from "./DeliveryAndHandoverViews";
import { isOrgAdminRole } from "../types/cat";
import type {
  AdminDiagnosticsResponse,
  AuditEventItem,
  AuthMeResponse,
  MfaEnrollmentStartResponse,
  MfaStatusResponse,
  OrgMfaPolicyResponse,
  ProjectSummary,
  QaOverviewResponse,
  ReportsSummaryResponse,
  SecurityAuditEventItem,
  UserProfile,
  UserRole,
  UserSessionItem,
} from "../types/cat";
import {
  LocalMfaQrSetupPanel,
  OneTimeRecoveryCodesPanel,
} from "./MfaQrAndRecoveryCard";

/* ═══════════════════════════════════════════════════════════════════════════
   CROSS-PROJECT QUALITY ASSURANCE CENTER (/qa — Area H)
   ═══════════════════════════════════════════════════════════════════════════ */

export const QaCenterView: React.FC = () => {
  const { navigate } = useRouter();
  const [projects, setProjects] = useState<ProjectSummary[]>([]);
  const [projectId, setProjectId] = useState("");
  const [severity, setSeverity] = useState("all");
  const [status, setStatus] = useState("open");
  const [data, setData] = useState<QaOverviewResponse | null>(null);
  const [overrideReason, setOverrideReason] = useState<Record<string, string>>({});

  const load = useCallback(async () => {
    const [qaRes, projRes] = await Promise.all([
      api.getQaOverview({
        project_id: projectId || undefined,
        severity: severity === "all" ? undefined : severity,
        status,
      }),
      api.listProjects(),
    ]);
    setData(qaRes);
    setProjects(projRes.items);
  }, [projectId, severity, status]);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <div className="page-container">
      <div className="page-header">
        <div>
          <h1 className="page-title">Quality Assurance Center</h1>
          <p className="page-subtitle">
            Deterministic tag, placeholder, numeric, terminology, whitespace, XML safety, and cross-segment consistency checks.
          </p>
        </div>
      </div>

      {data && (
        <div className="kpi-grid">
          <div className="kpi-card">
            <div className="kpi-label">
              <span>Blocking QA Errors</span>
              <ShieldAlert size={14} style={{ color: "var(--danger)" }} />
            </div>
            <div className="kpi-value">{data.summary.open_errors}</div>
            <div className="kpi-meta">Must be resolved before approval/export</div>
          </div>
          <div className="kpi-card">
            <div className="kpi-label">
              <span>Open Warnings</span>
              <AlertTriangle size={14} style={{ color: "var(--warning)" }} />
            </div>
            <div className="kpi-value">{data.summary.open_warnings}</div>
            <div className="kpi-meta">Overridable with mandatory audit reason</div>
          </div>
          <div className="kpi-card">
            <div className="kpi-label">
              <span>Audited Overrides</span>
              <CheckCircle2 size={14} style={{ color: "var(--success)" }} />
            </div>
            <div className="kpi-value">{data.summary.overridden_count}</div>
            <div className="kpi-meta">Recorded in project audit trail</div>
          </div>
        </div>
      )}

      <div className="card">
        <div className="card-header">
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
            <select
              aria-label="Filter QA by project"
              className="select"
              style={{ width: 220 }}
              value={projectId}
              onChange={(e) => setProjectId(e.target.value)}
            >
              <option value="">All Active Projects</option>
              {projects.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
            <select
              aria-label="Filter QA by severity"
              className="select"
              style={{ width: 150 }}
              value={severity}
              onChange={(e) => setSeverity(e.target.value)}
            >
              <option value="all">All Severities</option>
              <option value="error">Errors Only</option>
              <option value="warning">Warnings Only</option>
            </select>
            <select
              aria-label="Filter QA by state"
              className="select"
              style={{ width: 150 }}
              value={status}
              onChange={(e) => setStatus(e.target.value)}
            >
              <option value="open">Open Issues</option>
              <option value="overridden">Overridden</option>
              <option value="all">All States</option>
            </select>
          </div>
        </div>

        <div className="data-table-wrap">
          {!data || data.findings.length === 0 ? (
            <div className="card-body" style={{ color: "var(--text-secondary)" }}>
              Zero QA findings match the selected filter.
            </div>
          ) : (
            <table className="data-table">
              <thead>
                <tr>
                  <th>Document / Segment</th>
                  <th>Rule & Severity</th>
                  <th>Diagnostic Message</th>
                  <th>Override / Open</th>
                </tr>
              </thead>
              <tbody>
                {data.findings.map((f) => (
                  <tr key={f.id}>
                    <td>
                      <div style={{ fontWeight: 600 }}>
                        {f.filename} · Seg #{f.segment_ordinal}
                      </div>
                      <div style={{ fontSize: 11.5, color: "var(--text-secondary)" }}>
                        {f.project_name}
                      </div>
                    </td>
                    <td>
                      <span
                        className={
                          f.severity === "error" ? "badge badge-danger" : "badge badge-warning"
                        }
                      >
                        {f.severity}
                      </span>{" "}
                      <code>{f.rule_id}</code>
                    </td>
                    <td>
                      <div>{f.message}</div>
                      {f.overridden_reason && (
                        <div style={{ fontSize: 11, color: "var(--text-secondary)" }}>
                          Override reason: {f.overridden_reason}
                        </div>
                      )}
                    </td>
                    <td>
                      <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
                        {f.status === "open" && f.can_override && (
                          <>
                            <input
                              className="input"
                              style={{ width: 150, height: 26, fontSize: 11.5 }}
                              placeholder="Override reason…"
                              value={overrideReason[f.id] || ""}
                              onChange={(e) =>
                                setOverrideReason((prev) => ({
                                  ...prev,
                                  [f.id]: e.target.value,
                                }))
                              }
                            />
                            <button
                              type="button"
                              className="btn btn-xs"
                              onClick={async () => {
                                const r = (overrideReason[f.id] || "").trim();
                                if (r.length < 3) return;
                                await api.overrideQaFinding(f.id, r);
                                await load();
                              }}
                            >
                              Override
                            </button>
                          </>
                        )}
                        <button
                          type="button"
                          className="btn btn-primary btn-xs"
                          onClick={() =>
                            navigate(
                              `/projects/${f.project_id}/documents/${f.document_id}/editor?seg=${f.segment_ordinal}`
                            )
                          }
                        >
                          Jump <ArrowUpRight size={11} />
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </div>
    </div>
  );
};

/* ═══════════════════════════════════════════════════════════════════════════
   EXPLAINABLE RESOURCE & PROJECT REPORTING (/reports — Area L)
   ═══════════════════════════════════════════════════════════════════════════ */

export const ReportsView: React.FC = () => {
  const [report, setReport] = useState<ReportsSummaryResponse | null>(null);
  const [reportTab, setReportTab] = useState<"summary" | "deliveries">("summary");
  const [projects, setProjects] = useState<ProjectSummary[]>([]);

  useEffect(() => {
    void api.getReportsSummary().then(setReport);
  }, []);

  useEffect(() => {
    if (reportTab === "deliveries" && projects.length === 0) {
      void api
        .listProjects()
        .then((res) => setProjects(res.items))
        .catch(() => undefined);
    }
  }, [reportTab, projects.length]);

  if (!report && reportTab === "summary") {
    return <div className="page-container">Loading operational reports…</div>;
  }

  return (
    <div className="page-container">
      <div className="page-header">
        <div>
          <h1 className="page-title">Project, Team & Asset Reports</h1>
          <p className="page-subtitle">
            Explainable operational metrics derived directly from active database records — zero fabricated estimates.
          </p>
        </div>
      </div>

      <div className="tabs-bar" role="tablist">
        <button
          type="button"
          role="tab"
          aria-selected={reportTab === "summary"}
          className={`tab-btn ${reportTab === "summary" ? "active" : ""}`}
          onClick={() => setReportTab("summary")}
        >
          <BarChart3 size={14} /> Project, Team &amp; Asset Summary
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={reportTab === "deliveries"}
          className={`tab-btn ${reportTab === "deliveries" ? "active" : ""}`}
          onClick={() => setReportTab("deliveries")}
        >
          <Package size={14} /> Delivery &amp; Handover Operations
        </button>
      </div>

      {reportTab === "deliveries" ? (
        <DeliveryReportingPanel projects={projects} />
      ) : report ? (
      <>
      <div className="kpi-grid">
        <div className="kpi-card">
          <div className="kpi-label">
            <span>Translation Memories</span>
            <BarChart3 size={14} />
          </div>
          <div className="kpi-value">{report.resources.translation_memories}</div>
          <div className="kpi-meta">{report.resources.tm_entries} total indexed TUs</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">
            <span>Termbases</span>
          </div>
          <div className="kpi-value">{report.resources.termbases}</div>
          <div className="kpi-meta">{report.resources.terms} active glossary terms</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">
            <span>Verified Deliverables</span>
          </div>
          <div className="kpi-value">{report.resources.exported_deliverables}</div>
          <div className="kpi-meta">Exported .docx & XLIFF packages</div>
        </div>
      </div>

      <div className="banner banner-info">
        <div>
          <strong>Metric Definitions:</strong> Word count: {report.metric_definitions.word_count_method}{" "}
          Completion: {report.metric_definitions.completion_pct_method}
        </div>
      </div>

      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 16 }}>
        <div className="card">
          <div className="card-header">
            <h2 className="card-title">Project Progress & Word Volume</h2>
          </div>
          <div className="data-table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Project</th>
                  <th>Pair</th>
                  <th>Words</th>
                  <th>Completion</th>
                </tr>
              </thead>
              <tbody>
                {report.projects.map((p) => (
                  <tr key={p.id}>
                    <td style={{ fontWeight: 600 }}>{p.name}</td>
                    <td>
                      {p.source_locale} → {p.target_locale}
                    </td>
                    <td>
                      {p.confirmed_words} / {p.total_words}
                    </td>
                    <td>{p.completion_pct}%</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>

        <div className="card">
          <div className="card-header">
            <h2 className="card-title">Team Assignment & Revision Activity</h2>
          </div>
          <div className="data-table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Member</th>
                  <th>Role</th>
                  <th>Assigned Words</th>
                  <th>Revisions Authored</th>
                </tr>
              </thead>
              <tbody>
                {report.team_workload.map((u) => (
                  <tr key={u.user_id}>
                    <td style={{ fontWeight: 600 }}>{u.display_name}</td>
                    <td style={{ textTransform: "uppercase", fontSize: 11 }}>{u.role}</td>
                    <td>{u.assigned_words}</td>
                    <td>{u.revisions_authored}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </div>
      </>
      ) : null}
    </div>
  );
};

/* ═══════════════════════════════════════════════════════════════════════════
   PERSONAL WORKSPACE & EDITOR PREFERENCES (/settings — Area M1)
   ═══════════════════════════════════════════════════════════════════════════ */

export const SettingsView: React.FC<{
  auth: AuthMeResponse | null;
  onProfileSaved: () => Promise<void>;
}> = ({ auth, onProfileSaved }) => {
  const [displayName, setDisplayName] = useState(auth?.user.display_name || "");
  const [jobTitle, setJobTitle] = useState(auth?.user.job_title || "");
  const [localePref, setLocalePref] = useState(auth?.user.locale_preference || "en-US");
  const [autoProp, setAutoProp] = useState(
    auth?.user.editor_preferences?.auto_propagate_repetitions ?? true
  );
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [savedMsg, setSavedMsg] = useState<string | null>(null);
  const [errMsg, setErrMsg] = useState<string | null>(null);
  const [sessions, setSessions] = useState<UserSessionItem[]>([]);
  const [idleTimeoutSeconds, setIdleTimeoutSeconds] = useState<number>(12 * 3600);
  const [sessionsBusy, setSessionsBusy] = useState<boolean>(false);

  // Ephemeral React-only MFA management state (never persisted to localStorage)
  const [mfaStatus, setMfaStatus] = useState<MfaStatusResponse | null>(null);
  const [mfaActionMode, setMfaActionMode] = useState<
    null | "enable_stepup" | "enable_qr" | "regenerate_stepup" | "disable_stepup"
  >(null);
  const [mfaStepUpSecretInput, setMfaStepUpSecretInput] = useState("");
  const [mfaStepUpToken, setMfaStepUpToken] = useState<string | null>(null);
  const [mfaEnrollSetup, setMfaEnrollSetup] = useState<MfaEnrollmentStartResponse | null>(null);
  const [mfaEnrollCode, setMfaEnrollCode] = useState("");
  const [mfaOneTimeRecoveryCodes, setMfaOneTimeRecoveryCodes] = useState<string[] | null>(null);
  const [mfaBusy, setMfaBusy] = useState(false);

  const loadMfaStatus = useCallback(async () => {
    try {
      const st = await api.getMfaStatus();
      if (st && typeof st.mfa_enabled === "boolean") {
        setMfaStatus(st);
      }
    } catch {
      // Degrade cleanly in partial test mocks without `/api/v1/auth/mfa/status`
    }
  }, []);

  const loadSessions = useCallback(async () => {
    try {
      const res = await api.listMySessions();
      if (res && Array.isArray(res.items)) {
        setSessions(res.items);
        if (typeof res.idle_timeout_seconds === "number" && res.idle_timeout_seconds > 0) {
          setIdleTimeoutSeconds(res.idle_timeout_seconds);
        }
      }
    } catch {
      // Non-fatal in standalone/mock environments without session listing
    }
  }, []);

  useEffect(() => {
    if (auth) {
      setDisplayName(auth.user.display_name);
      setJobTitle(auth.user.job_title || "");
      setLocalePref(auth.user.locale_preference || "en-US");
      setAutoProp(auth.user.editor_preferences?.auto_propagate_repetitions ?? true);
    }
  }, [auth]);

  useEffect(() => {
    void loadSessions();
    void loadMfaStatus();
  }, [loadSessions, loadMfaStatus]);

  return (
    <div className="page-container">
      <div className="page-header">
        <div>
          <h1 className="page-title">Personal & Editor Preferences</h1>
          <p className="page-subtitle">
            Configure your linguist identity, CAT editor defaults, and account credentials.
          </p>
        </div>
      </div>

      {savedMsg && <div className="banner banner-success">{savedMsg}</div>}
      {errMsg && <div className="banner banner-error">{errMsg}</div>}

      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 16 }}>
        <div className="card">
          <div className="card-header">
            <h2 className="card-title">Profile & CAT Editor Behavior</h2>
          </div>
          <form
            className="card-body"
            onSubmit={async (e) => {
              e.preventDefault();
              setSavedMsg(null);
              setErrMsg(null);
              try {
                await api.updateProfile({
                  display_name: displayName,
                  job_title: jobTitle,
                  locale_preference: localePref,
                  editor_preferences: {
                    auto_propagate_repetitions: autoProp,
                  },
                  ...(newPassword
                    ? { current_password: currentPassword, new_password: newPassword }
                    : {}),
                });
                setCurrentPassword("");
                setNewPassword("");
                setSavedMsg("Profile and editor preferences saved.");
                await onProfileSaved();
                await loadSessions();
              } catch (err) {
                setErrMsg(err instanceof Error ? err.message : "Could not update profile.");
              }
            }}
          >
            <div style={{ marginBottom: 10 }}>
              <label className="field-label">Display Name</label>
              <input
                className="input"
                value={displayName}
                onChange={(e) => setDisplayName(e.target.value)}
                required
              />
            </div>
            <div style={{ marginBottom: 10 }}>
              <label className="field-label">Title / Specialization</label>
              <input
                className="input"
                value={jobTitle}
                onChange={(e) => setJobTitle(e.target.value)}
                placeholder="e.g., Senior Legal Linguist"
              />
            </div>
            <div style={{ marginBottom: 12 }}>
              <label style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
                <input
                  type="checkbox"
                  checked={autoProp}
                  onChange={(e) => setAutoProp(e.target.checked)}
                />
                Enable repetition auto-propagation by default in CAT Editor
              </label>
            </div>

            <div style={{ borderTop: "1px solid var(--border)", paddingTop: 12, marginBottom: 12 }}>
              <div style={{ fontWeight: 600, marginBottom: 8 }}>Change Password (Optional)</div>
              <input
                type="password"
                className="input"
                style={{ marginBottom: 8 }}
                placeholder="Current password"
                value={currentPassword}
                onChange={(e) => setCurrentPassword(e.target.value)}
              />
              <input
                type="password"
                className="input"
                placeholder="New password (min 8 chars)"
                value={newPassword}
                onChange={(e) => setNewPassword(e.target.value)}
              />
            </div>

            <button type="submit" className="btn btn-primary">
              Save Preferences
            </button>
          </form>
        </div>

        <div className="card">
          <div className="card-header">
            <h2 className="card-title">Standard CAT Editor Shortcut Map</h2>
          </div>
          <div className="card-body">
            <table className="data-table">
              <tbody>
                {[
                  ["Ctrl + Enter", "Confirm segment & move to next"],
                  ["Ctrl + S", "Save segment as Draft"],
                  ["Alt + Down / Alt + Up", "Next / Previous segment"],
                  ["Ctrl + Insert", "Copy source to target"],
                  ["Ctrl + Shift + T", "Insert next missing inline tag"],
                  ["Ctrl + 1 .. 5", "Apply TM match #1 .. #5"],
                  ["Ctrl + Shift + K", "Concordance search"],
                ].map(([k, d]) => (
                  <tr key={k}>
                    <td>
                      <span className="kbd">{k}</span>
                    </td>
                    <td>{d}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </div>

      {/* P0-B WP-4: Enterprise Multi-Factor Authentication (RFC 6238 TOTP) */}
      <div className="card" style={{ marginTop: 16 }} data-testid="settings-mfa-card">
        <div
          className="card-header"
          style={{
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            gap: 12,
            flexWrap: "wrap",
          }}
        >
          <div>
            <h2 className="card-title" style={{ display: "flex", alignItems: "center", gap: 6 }}>
              <ShieldCheck size={15} /> Multi-Factor Authentication (RFC 6238 TOTP)
            </h2>
            <div style={{ fontSize: 12, color: "var(--text-secondary)", marginTop: 2 }}>
              Protect your workspace account with a 6-digit authenticator app and 10 single-use
              recovery codes.
            </div>
          </div>
          <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
            <span
              className={
                (mfaStatus?.mfa_enabled ?? auth?.user.mfa_enabled)
                  ? "badge badge-success"
                  : "badge badge-warning"
              }
              data-testid="settings-mfa-status-badge"
            >
              {(mfaStatus?.mfa_enabled ?? auth?.user.mfa_enabled) ? "MFA Enabled" : "MFA Disabled"}
            </span>
            {(mfaStatus?.mfa_required_by_org ?? auth?.user.mfa_required_by_org) && (
              <span className="badge badge-blue" data-testid="settings-mfa-required-badge">
                Required by Organization Policy
              </span>
            )}
          </div>
        </div>

        <div className="card-body" style={{ display: "flex", flexDirection: "column", gap: 12 }}>
          {mfaOneTimeRecoveryCodes ? (
            <OneTimeRecoveryCodesPanel
              codes={mfaOneTimeRecoveryCodes}
              onAcknowledge={() => {
                setMfaOneTimeRecoveryCodes(null);
              }}
            />
          ) : mfaActionMode === "enable_qr" && mfaEnrollSetup ? (
            <LocalMfaQrSetupPanel
              otpauthUri={mfaEnrollSetup.otpauth_uri}
              secret={mfaEnrollSetup.secret}
              accountName={mfaEnrollSetup.account_name}
              issuer={mfaEnrollSetup.issuer}
              code={mfaEnrollCode}
              onCodeChange={setMfaEnrollCode}
              busy={mfaBusy}
              onCancel={() => {
                setMfaActionMode(null);
                setMfaEnrollSetup(null);
                setMfaEnrollCode("");
                setMfaStepUpToken(null);
              }}
              onConfirm={async (e) => {
                e.preventDefault();
                if (!mfaStepUpToken || mfaEnrollCode.length !== 6) return;
                setMfaBusy(true);
                setErrMsg(null);
                setSavedMsg(null);
                try {
                  const confirmed = await api.confirmMfaEnrollment({
                    step_up_token: mfaStepUpToken,
                    code: mfaEnrollCode,
                  });
                  setMfaActionMode(null);
                  setMfaEnrollSetup(null);
                  setMfaEnrollCode("");
                  setMfaStepUpToken(null);
                  setMfaOneTimeRecoveryCodes(confirmed.recovery_codes);
                  setSavedMsg(
                    `Multi-Factor Authentication enabled. Revoked ${confirmed.revoked_other_sessions_count} other active session(s).`
                  );
                  await Promise.all([loadMfaStatus(), loadSessions(), onProfileSaved()]);
                } catch (err) {
                  setErrMsg(
                    err instanceof Error
                      ? err.message
                      : "Invalid 6-digit authenticator code. Please verify and try again."
                  );
                } finally {
                  setMfaBusy(false);
                }
              }}
            />
          ) : mfaActionMode === "enable_stepup" ? (
            <form
              data-testid="settings-mfa-stepup-form"
              style={{ display: "flex", gap: 8, alignItems: "flex-end", flexWrap: "wrap" }}
              onSubmit={async (e) => {
                e.preventDefault();
                if (!mfaStepUpSecretInput) return;
                setMfaBusy(true);
                setErrMsg(null);
                setSavedMsg(null);
                try {
                  const su = await api.verifyMfaStepUp({
                    current_password: mfaStepUpSecretInput,
                    scope: "mfa_enroll",
                  });
                  setMfaStepUpSecretInput("");
                  const setup = await api.startMfaEnrollment({
                    step_up_token: su.step_up_token,
                  });
                  setMfaStepUpToken(su.step_up_token);
                  setMfaEnrollSetup(setup);
                  setMfaEnrollCode("");
                  setMfaActionMode("enable_qr");
                } catch (err) {
                  setErrMsg(
                    err instanceof Error
                      ? err.message
                      : "Could not verify password for MFA enrollment."
                  );
                } finally {
                  setMfaBusy(false);
                }
              }}
            >
              <div>
                <label className="field-label" htmlFor="settings-mfa-stepup-password">
                  Confirm Current Password to Begin MFA Setup
                </label>
                <input
                  id="settings-mfa-stepup-password"
                  data-testid="settings-mfa-stepup-input"
                  type="password"
                  className="input"
                  style={{ width: 260 }}
                  placeholder="Enter current password"
                  value={mfaStepUpSecretInput}
                  onChange={(e) => setMfaStepUpSecretInput(e.target.value)}
                  disabled={mfaBusy}
                  required
                />
              </div>
              <button type="submit" className="btn btn-primary" disabled={mfaBusy}>
                {mfaBusy ? "Verifying…" : "Continue to QR Setup"}
              </button>
              <button
                type="button"
                className="btn"
                onClick={() => {
                  setMfaActionMode(null);
                  setMfaStepUpSecretInput("");
                }}
                disabled={mfaBusy}
              >
                Cancel
              </button>
            </form>
          ) : mfaActionMode === "regenerate_stepup" || mfaActionMode === "disable_stepup" ? (
            <form
              data-testid="settings-mfa-stepup-form"
              style={{ display: "flex", gap: 8, alignItems: "flex-end", flexWrap: "wrap" }}
              onSubmit={async (e) => {
                e.preventDefault();
                const code = mfaStepUpSecretInput.trim();
                if (!code) return;
                setMfaBusy(true);
                setErrMsg(null);
                setSavedMsg(null);
                try {
                  const scope =
                    mfaActionMode === "regenerate_stepup"
                      ? "mfa_recovery_regenerate"
                      : "mfa_disable";
                  const su = await api.verifyMfaStepUp({ code, scope });
                  setMfaStepUpSecretInput("");
                  if (mfaActionMode === "regenerate_stepup") {
                    const regen = await api.regenerateMfaRecoveryCodes(su.step_up_token);
                    setMfaActionMode(null);
                    setMfaOneTimeRecoveryCodes(regen.recovery_codes);
                    setSavedMsg(
                      "Generated 10 new single-use recovery codes. All prior recovery codes were invalidated."
                    );
                    await loadMfaStatus();
                  } else {
                    const dis = await api.disableMfa(su.step_up_token);
                    setMfaActionMode(null);
                    setSavedMsg(
                      `Multi-Factor Authentication disabled. Revoked ${dis.revoked_other_sessions_count} other active session(s).`
                    );
                    await Promise.all([loadMfaStatus(), loadSessions(), onProfileSaved()]);
                  }
                } catch (err) {
                  setErrMsg(
                    err instanceof Error
                      ? err.message
                      : "Step-up verification failed. Enter a valid 6-digit code or recovery code."
                  );
                } finally {
                  setMfaBusy(false);
                }
              }}
            >
              <div>
                <label className="field-label" htmlFor="settings-mfa-stepup-code">
                  {mfaActionMode === "regenerate_stepup"
                    ? "Enter 6-Digit Authenticator Code (or Recovery Code) to Regenerate Recovery Codes"
                    : "Enter 6-Digit Authenticator Code (or Recovery Code) to Disable MFA"}
                </label>
                <input
                  id="settings-mfa-stepup-code"
                  data-testid="settings-mfa-stepup-input"
                  type="text"
                  className="input"
                  style={{ width: 260, fontFamily: "monospace" }}
                  placeholder="6-digit code or XXXX-XXXX-XXXX"
                  value={mfaStepUpSecretInput}
                  onChange={(e) => setMfaStepUpSecretInput(e.target.value)}
                  disabled={mfaBusy}
                  required
                />
              </div>
              <button
                type="submit"
                className="btn btn-primary"
                data-testid="settings-mfa-stepup-submit-btn"
                disabled={mfaBusy}
              >
                {mfaBusy
                  ? "Verifying…"
                  : mfaActionMode === "regenerate_stepup"
                    ? "Confirm & Regenerate Codes"
                    : "Confirm & Disable MFA"}
              </button>
              <button
                type="button"
                className="btn"
                onClick={() => {
                  setMfaActionMode(null);
                  setMfaStepUpSecretInput("");
                }}
                disabled={mfaBusy}
              >
                Cancel
              </button>
            </form>
          ) : (mfaStatus?.mfa_enabled ?? auth?.user.mfa_enabled) ? (
            <div
              style={{
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
                gap: 12,
                flexWrap: "wrap",
              }}
            >
              <div style={{ fontSize: 13 }}>
                <div>
                  <strong>Remaining Single-Use Recovery Codes:</strong>{" "}
                  <span data-testid="settings-mfa-remaining-codes">
                    {mfaStatus?.remaining_recovery_codes ?? "—"}
                  </span>{" "}
                  / 10
                  {typeof mfaStatus?.remaining_recovery_codes === "number" &&
                    mfaStatus.remaining_recovery_codes <= 2 && (
                      <span className="badge badge-danger" style={{ marginLeft: 8 }}>
                        Low — Regenerate Soon
                      </span>
                    )}
                </div>
                {mfaStatus?.enrolled_at && (
                  <div style={{ fontSize: 12, color: "var(--text-secondary)", marginTop: 2 }}>
                    Enrolled on {new Date(mfaStatus.enrolled_at).toLocaleString()}
                  </div>
                )}
              </div>
              <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                <button
                  type="button"
                  className="btn btn-xs"
                  data-testid="settings-mfa-regenerate-btn"
                  onClick={() => {
                    setErrMsg(null);
                    setSavedMsg(null);
                    setMfaStepUpSecretInput("");
                    setMfaActionMode("regenerate_stepup");
                  }}
                >
                  Regenerate Recovery Codes
                </button>
                <button
                  type="button"
                  className="btn btn-xs"
                  data-testid="settings-mfa-disable-btn"
                  disabled={Boolean(mfaStatus?.mfa_required_by_org ?? auth?.user.mfa_required_by_org)}
                  title={
                    (mfaStatus?.mfa_required_by_org ?? auth?.user.mfa_required_by_org)
                      ? "Your organization requires MFA for your role."
                      : "Disable Multi-Factor Authentication"
                  }
                  onClick={() => {
                    setErrMsg(null);
                    setSavedMsg(null);
                    setMfaStepUpSecretInput("");
                    setMfaActionMode("disable_stepup");
                  }}
                >
                  Disable MFA
                </button>
              </div>
            </div>
          ) : (
            <div
              style={{
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
                gap: 12,
                flexWrap: "wrap",
              }}
            >
              <div style={{ fontSize: 13, color: "var(--text-secondary)" }}>
                Authenticator MFA is not currently enabled on your account.
              </div>
              <button
                type="button"
                className="btn btn-primary"
                data-testid="settings-mfa-enable-btn"
                onClick={() => {
                  setErrMsg(null);
                  setSavedMsg(null);
                  setMfaStepUpSecretInput("");
                  setMfaActionMode("enable_stepup");
                }}
              >
                Enable Authenticator MFA
              </button>
            </div>
          )}
        </div>
      </div>

      <div className="card" style={{ marginTop: 16 }} data-testid="settings-active-sessions-card">
        <div
          className="card-header"
          style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 12 }}
        >
          <div>
            <h2 className="card-title">Active Authenticated Sessions ({sessions.length})</h2>
            <div style={{ fontSize: 12, color: "var(--text-secondary)", marginTop: 2 }}>
              Idle sessions expire automatically after {Math.max(1, Math.round(idleTimeoutSeconds / 60))} minutes of inactivity.
            </div>
          </div>
          {sessions.some((s) => !s.is_current) && (
            <button
              type="button"
              className="btn btn-xs"
              disabled={sessionsBusy}
              onClick={async () => {
                setSessionsBusy(true);
                setErrMsg(null);
                setSavedMsg(null);
                try {
                  const res = await api.revokeOtherSessions();
                  setSavedMsg(`Revoked ${res.revoked_count} other active session(s).`);
                  await loadSessions();
                } catch (err) {
                  setErrMsg(
                    err instanceof Error ? err.message : "Could not revoke other sessions."
                  );
                } finally {
                  setSessionsBusy(false);
                }
              }}
            >
              Sign Out Other Sessions
            </button>
          )}
        </div>
        <div className="data-table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>Session</th>
                <th>Network</th>
                <th>Client / Browser</th>
                <th>Last Active</th>
                <th>Expires</th>
                <th>Action</th>
              </tr>
            </thead>
            <tbody>
              {sessions.length === 0 ? (
                <tr>
                  <td colSpan={6} style={{ color: "var(--text-secondary)", fontSize: 12.5 }}>
                    No active Bearer sessions recorded for this account.
                  </td>
                </tr>
              ) : (
                sessions.map((s) => (
                  <tr key={s.id}>
                    <td>
                      <code>{s.id.slice(0, 8)}</code>{" "}
                      {s.is_current && (
                        <span className="badge badge-success" style={{ marginLeft: 6 }}>
                          Current
                        </span>
                      )}
                    </td>
                    <td>{s.ip_masked || "Local / Unmasked"}</td>
                    <td style={{ maxWidth: 280, overflow: "hidden", textOverflow: "ellipsis" }}>
                      {s.user_agent_summary || "—"}
                    </td>
                    <td>{s.last_active_at ? new Date(s.last_active_at).toLocaleString() : "—"}</td>
                    <td>{s.expires_at ? new Date(s.expires_at).toLocaleString() : "—"}</td>
                    <td>
                      {s.is_current ? (
                        <span style={{ fontSize: 11.5, color: "var(--text-secondary)" }}>
                          This device
                        </span>
                      ) : (
                        <button
                          type="button"
                          className="btn btn-xs"
                          disabled={sessionsBusy}
                          aria-label={`Revoke session ${s.id.slice(0, 8)}`}
                          onClick={async () => {
                            setSessionsBusy(true);
                            setErrMsg(null);
                            setSavedMsg(null);
                            try {
                              await api.revokeMySession(s.id);
                              setSavedMsg("Selected session revoked.");
                              await loadSessions();
                            } catch (err) {
                              setErrMsg(
                                err instanceof Error ? err.message : "Session revocation failed."
                              );
                            } finally {
                              setSessionsBusy(false);
                            }
                          }}
                        >
                          Revoke
                        </button>
                      )}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
};

/* ═══════════════════════════════════════════════════════════════════════════
   ENTERPRISE ADMINISTRATION & SYSTEM DIAGNOSTICS (/admin — DEF-003, Area K, M, O, P0-B WP-1)
   ═══════════════════════════════════════════════════════════════════════════ */

export const AdminView: React.FC<{ currentRole: string }> = ({ currentRole }) => {
  const [tab, setTab] = useState<
    "users" | "diagnostics" | "security_audit" | "audit" | "integration"
  >("users");
  const [users, setUsers] = useState<UserProfile[]>([]);
  const [diagnostics, setDiagnostics] = useState<AdminDiagnosticsResponse | null>(null);
  const [audits, setAudits] = useState<AuditEventItem[]>([]);
  const [securityEvents, setSecurityEvents] = useState<SecurityAuditEventItem[]>([]);
  const [securityOutcomeFilter, setSecurityOutcomeFilter] = useState<string>("");
  const [adminBanner, setAdminBanner] = useState<string | null>(null);
  const [integration, setIntegration] = useState<{
    isolation_status: string;
    production_tmu_connected: boolean;
    legacy_veritascat_untouched: boolean;
    contracts: Array<{ domain: string; interface: string; status: string }>;
  } | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Create user form
  const [uEmail, setUEmail] = useState("");
  const [uName, setUName] = useState("");
  const [uRole, setURole] = useState("translator");
  const [uPassword, setUPassword] = useState("");

  // Ephemeral React-only Organization MFA Policy & Admin MFA Reset state
  const [orgMfaPolicy, setOrgMfaPolicy] = useState<OrgMfaPolicyResponse | null>(null);
  const [draftRequiredMfaRoles, setDraftRequiredMfaRoles] = useState<UserRole[]>([]);
  const [adminSelfMfaEnabled, setAdminSelfMfaEnabled] = useState<boolean>(false);
  const [policyStepUpPromptOpen, setPolicyStepUpOpen] = useState<boolean>(false);
  const [policyStepUpCredential, setPolicyStepUpCredential] = useState<string>("");
  const [policyBusy, setPolicyBusy] = useState<boolean>(false);

  const [resetMfaTarget, setResetMfaTarget] = useState<UserProfile | null>(null);
  const [resetMfaReason, setResetMfaReason] = useState<string>("");
  const [resetMfaStepUpCredential, setResetMfaStepUpCredential] = useState<string>("");
  const [resetMfaBusy, setResetMfaBusy] = useState<boolean>(false);

  const isAdmin = isOrgAdminRole(currentRole);
  const isPlatformOperator = currentRole === "platform_admin";

  const loadSecurityAudit = useCallback(
    async (outcomeOverride?: string) => {
      if (!isAdmin) return;
      try {
        const effectiveOutcome =
          outcomeOverride !== undefined ? outcomeOverride : securityOutcomeFilter;
        const secRes = await api.adminListSecurityAudit({
          outcome: effectiveOutcome || undefined,
          limit: 80,
        });
        if (secRes && Array.isArray(secRes.items)) {
          setSecurityEvents(secRes.items);
        }
      } catch {
        // Degrade safely when mocked in non-security-audit tests
      }
    },
    [isAdmin, securityOutcomeFilter]
  );

  const load = useCallback(async () => {
    try {
      const [uRes, aRes, intRes] = await Promise.all([
        api.adminListUsers(),
        api.listActivity({ limit: 80 }),
        api.adminGetIntegrationReadiness(),
      ]);
      setUsers(Array.isArray(uRes?.items) ? uRes.items : []);
      setAudits(Array.isArray(aRes?.items) ? aRes.items : []);
      setIntegration(intRes);
      if (isAdmin) {
        const [diag, pol, selfMfa] = await Promise.all([
          api.adminGetDiagnostics(),
          api.adminGetMfaPolicy().catch(() => null),
          api.getMfaStatus().catch(() => null),
          loadSecurityAudit(),
        ]);
        setDiagnostics(diag);
        if (pol && Array.isArray(pol.require_mfa_roles)) {
          setOrgMfaPolicy(pol);
          setDraftRequiredMfaRoles(pol.require_mfa_roles);
        }
        if (selfMfa && typeof selfMfa.mfa_enabled === "boolean") {
          setAdminSelfMfaEnabled(selfMfa.mfa_enabled);
        }
      }
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Access restricted.");
    }
  }, [isAdmin, loadSecurityAudit]);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <div className="page-container">
      <div className="page-header">
        <div>
          <h1 className="page-title">Enterprise Administration</h1>
          <p className="page-subtitle">
            Team & RBAC governance, isolated infrastructure diagnostics, immutable audit trail, and TMU integration boundaries.
          </p>
        </div>
      </div>

      {adminBanner && <div className="banner banner-success">{adminBanner}</div>}
      {error && <div className="banner banner-error">{error}</div>}

      <div className="tabs-bar" role="tablist">
        <button
          type="button"
          role="tab"
          aria-selected={tab === "users"}
          className={`tab-btn ${tab === "users" ? "active" : ""}`}
          onClick={() => setTab("users")}
        >
          <Users size={14} /> Users & Roles ({users.length})
        </button>
        {isAdmin && (
          <button
            type="button"
            role="tab"
            aria-selected={tab === "diagnostics"}
            className={`tab-btn ${tab === "diagnostics" ? "active" : ""}`}
            onClick={() => setTab("diagnostics")}
          >
            <Cpu size={14} /> System Diagnostics
          </button>
        )}
        {isAdmin && (
          <button
            type="button"
            role="tab"
            aria-selected={tab === "security_audit"}
            className={`tab-btn ${tab === "security_audit" ? "active" : ""}`}
            onClick={() => setTab("security_audit")}
          >
            <ShieldAlert size={14} /> Security Audit ({securityEvents.length})
          </button>
        )}
        <button
          type="button"
          role="tab"
          aria-selected={tab === "audit"}
          className={`tab-btn ${tab === "audit" ? "active" : ""}`}
          onClick={() => setTab("audit")}
        >
          <History size={14} /> Organisation Audit Log
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === "integration"}
          className={`tab-btn ${tab === "integration" ? "active" : ""}`}
          onClick={() => setTab("integration")}
        >
          <Link2 size={14} /> TMU Integration Readiness
        </button>
      </div>

      {tab === "users" && (
        <div style={{ display: "grid", gridTemplateColumns: isAdmin ? "1fr 340px" : "1fr", gap: 16 }}>
          <div className="card">
            <div className="card-header">
              <h2 className="card-title">Workspace Team Directory</h2>
            </div>
            <div className="data-table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Name & Email</th>
                    <th>Role</th>
                    <th>Status</th>
                    <th>MFA</th>
                    {isAdmin && <th>Governance</th>}
                  </tr>
                </thead>
                <tbody>
                  {users.map((u) => {
                    const canGovernTarget =
                      isAdmin && (u.role !== "platform_admin" || isPlatformOperator);
                    return (
                      <tr key={u.id}>
                        <td>
                          <div style={{ fontWeight: 600 }}>{u.display_name}</div>
                          <div style={{ fontSize: 11.5, color: "var(--text-secondary)" }}>
                            {u.email}
                          </div>
                        </td>
                        <td>
                          {canGovernTarget ? (
                            <select
                              aria-label={`Role for ${u.display_name}`}
                              className="select"
                              style={{ width: 150, height: 28 }}
                              value={u.role}
                              onChange={async (e) => {
                                setAdminBanner(null);
                                try {
                                  await api.adminUpdateUser(u.id, { role: e.target.value });
                                  await load();
                                } catch (err) {
                                  setError(err instanceof Error ? err.message : "Update denied.");
                                }
                              }}
                            >
                              <option value="translator">translator</option>
                              <option value="reviewer">reviewer</option>
                              <option value="pm">pm</option>
                              <option value="admin">admin</option>
                              {isPlatformOperator && (
                                <option value="platform_admin">platform_admin</option>
                              )}
                              <option value="client">client</option>
                            </select>
                          ) : (
                            <span className="badge badge-blue">{u.role}</span>
                          )}
                        </td>
                        <td>
                          <span className={u.is_active ? "badge badge-success" : "badge badge-danger"}>
                            {u.is_active ? "Active" : "Deactivated"}
                          </span>
                        </td>
                        <td>
                          {u.mfa_enabled ? (
                            <span className="badge badge-success">MFA Enabled</span>
                          ) : u.mfa_required_by_org ? (
                            <span className="badge badge-warning">Required (Unenrolled)</span>
                          ) : (
                            <span style={{ fontSize: 11.5, color: "var(--text-secondary)" }}>
                              Not Enabled
                            </span>
                          )}
                        </td>
                        {isAdmin && (
                          <td>
                            {canGovernTarget ? (
                              <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                                <button
                                  type="button"
                                  className="btn btn-xs"
                                  onClick={async () => {
                                    setAdminBanner(null);
                                    try {
                                      await api.adminUpdateUser(u.id, { is_active: !u.is_active });
                                      await load();
                                    } catch (err) {
                                      setError(err instanceof Error ? err.message : "Action denied.");
                                    }
                                  }}
                                >
                                  {u.is_active ? "Deactivate" : "Reactivate"}
                                </button>
                                <button
                                  type="button"
                                  className="btn btn-xs"
                                  aria-label={`Revoke sessions for ${u.display_name}`}
                                  onClick={async () => {
                                    setAdminBanner(null);
                                    setError(null);
                                    try {
                                      const res = await api.adminRevokeUserSessions(u.id);
                                      setAdminBanner(
                                        `Revoked ${res.revoked_count} active session(s) for ${u.display_name}.`
                                      );
                                      await loadSecurityAudit();
                                    } catch (err) {
                                      setError(
                                        err instanceof Error ? err.message : "Session revocation denied."
                                      );
                                    }
                                  }}
                                >
                                  Revoke Sessions
                                </button>
                                {u.mfa_enabled && (
                                  <button
                                    type="button"
                                    className="btn btn-xs"
                                    data-testid={`admin-reset-mfa-btn-${u.id}`}
                                    aria-label={`Reset MFA for ${u.display_name}`}
                                    onClick={() => {
                                      setAdminBanner(null);
                                      setError(null);
                                      setResetMfaTarget(u);
                                      setResetMfaReason("");
                                      setResetMfaStepUpCredential("");
                                    }}
                                  >
                                    Reset MFA
                                  </button>
                                )}
                              </div>
                            ) : (
                              <span style={{ fontSize: 11.5, color: "var(--text-secondary)" }}>
                                Protected operator
                              </span>
                            )}
                          </td>
                        )}
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
            {resetMfaTarget && isAdmin && (
              <div
                data-testid="admin-reset-mfa-dialog"
                style={{
                  borderTop: "1px solid var(--border)",
                  padding: 16,
                  background: "#fffbeb",
                }}
              >
                <div style={{ fontWeight: 700, fontSize: 13.5, marginBottom: 4 }}>
                  Reset Multi-Factor Authentication for {resetMfaTarget.display_name} (
                  {resetMfaTarget.email})
                </div>
                <p style={{ fontSize: 12, color: "#92400e", margin: "0 0 10px 0" }}>
                  This immediately invalidates their TOTP authenticator, recovery codes, pending
                  challenges, and revokes all active sessions.
                </p>
                <form
                  style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "flex-end" }}
                  onSubmit={async (e) => {
                    e.preventDefault();
                    if (resetMfaReason.trim().length < 5 || !resetMfaStepUpCredential.trim()) {
                      setError(
                        "Provide a verification reason (min 5 chars) and your step-up credential."
                      );
                      return;
                    }
                    setResetMfaBusy(true);
                    setError(null);
                    setAdminBanner(null);
                    try {
                      const su = await api.verifyMfaStepUp(
                        adminSelfMfaEnabled
                          ? { code: resetMfaStepUpCredential.trim(), scope: "admin_mfa_reset" }
                          : {
                              current_password: resetMfaStepUpCredential,
                              scope: "admin_mfa_reset",
                            }
                      );
                      const res = await api.adminResetUserMfa(
                        resetMfaTarget.id,
                        resetMfaReason.trim(),
                        su.step_up_token
                      );
                      const targetName = resetMfaTarget.display_name;
                      setResetMfaTarget(null);
                      setResetMfaReason("");
                      setResetMfaStepUpCredential("");
                      setAdminBanner(
                        `Reset MFA for ${targetName} and revoked ${res.revoked_sessions_count} active session(s).`
                      );
                      await load();
                    } catch (err) {
                      setError(err instanceof Error ? err.message : "MFA reset denied.");
                    } finally {
                      setResetMfaBusy(false);
                    }
                  }}
                >
                  <div style={{ flex: 1, minWidth: 220 }}>
                    <label className="field-label" htmlFor="admin-reset-mfa-reason">
                      Verified Recovery Reason (min 5 chars)
                    </label>
                    <input
                      id="admin-reset-mfa-reason"
                      data-testid="admin-reset-mfa-reason-input"
                      className="input"
                      placeholder="e.g., Lost device verified via helpdesk ticket #481"
                      value={resetMfaReason}
                      onChange={(e) => setResetMfaReason(e.target.value)}
                      disabled={resetMfaBusy}
                      required
                    />
                  </div>
                  <div style={{ minWidth: 200 }}>
                    <label className="field-label" htmlFor="admin-reset-mfa-stepup">
                      {adminSelfMfaEnabled
                        ? "Your 6-Digit MFA Code"
                        : "Your Current Admin Password"}
                    </label>
                    <input
                      id="admin-reset-mfa-stepup"
                      data-testid="admin-reset-mfa-stepup-input"
                      type={adminSelfMfaEnabled ? "text" : "password"}
                      className="input"
                      placeholder={adminSelfMfaEnabled ? "000000" : "Admin password"}
                      value={resetMfaStepUpCredential}
                      onChange={(e) => setResetMfaStepUpCredential(e.target.value)}
                      disabled={resetMfaBusy}
                      required
                    />
                  </div>
                  <button
                    type="submit"
                    className="btn btn-primary"
                    data-testid="admin-reset-mfa-confirm-btn"
                    disabled={resetMfaBusy}
                  >
                    {resetMfaBusy ? "Resetting…" : "Confirm MFA Reset"}
                  </button>
                  <button
                    type="button"
                    className="btn"
                    onClick={() => {
                      setResetMfaTarget(null);
                      setResetMfaReason("");
                      setResetMfaStepUpCredential("");
                    }}
                    disabled={resetMfaBusy}
                  >
                    Cancel
                  </button>
                </form>
              </div>
            )}
          </div>

          {isAdmin && (
            <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
              <div className="card" data-testid="admin-mfa-policy-card">
                <div className="card-header">
                  <h2 className="card-title" style={{ display: "flex", alignItems: "center", gap: 6 }}>
                    <ShieldCheck size={15} /> Organization MFA Policy
                  </h2>
                </div>
                <div className="card-body">
                  <p style={{ fontSize: 12, color: "var(--text-secondary)", margin: "0 0 10px 0" }}>
                    Select workspace roles that must enroll and verify RFC 6238 MFA before obtaining
                    an authenticated workspace session.
                  </p>
                  <div style={{ display: "flex", flexDirection: "column", gap: 6, marginBottom: 12 }}>
                    {(
                      [
                        ...(isPlatformOperator
                          ? (["platform_admin"] as UserRole[])
                          : ([] as UserRole[])),
                        "admin",
                        "pm",
                        "reviewer",
                        "translator",
                        "client",
                      ] as UserRole[]
                    ).map((roleItem) => {
                      const checked = draftRequiredMfaRoles.includes(roleItem);
                      return (
                        <label
                          key={roleItem}
                          style={{
                            display: "inline-flex",
                            alignItems: "center",
                            gap: 8,
                            fontSize: 13,
                          }}
                        >
                          <input
                            type="checkbox"
                            data-testid={`admin-mfa-role-checkbox-${roleItem}`}
                            checked={checked}
                            onChange={(e) => {
                              setDraftRequiredMfaRoles((prev) =>
                                e.target.checked
                                  ? Array.from(new Set([...prev, roleItem]))
                                  : prev.filter((r) => r !== roleItem)
                              );
                            }}
                          />
                          <span>
                            Require MFA for <code>{roleItem}</code>
                          </span>
                        </label>
                      );
                    })}
                  </div>

                  {!policyStepUpPromptOpen ? (
                    <button
                      type="button"
                      className="btn btn-primary"
                      data-testid="admin-mfa-policy-save-btn"
                      style={{ width: "100%" }}
                      onClick={() => {
                        setError(null);
                        setAdminBanner(null);
                        setPolicyStepUpCredential("");
                        setPolicyStepUpOpen(true);
                      }}
                    >
                      Save MFA Policy…
                    </button>
                  ) : (
                    <form
                      data-testid="admin-mfa-policy-stepup-form"
                      onSubmit={async (e) => {
                        e.preventDefault();
                        if (!policyStepUpCredential.trim()) return;
                        setPolicyBusy(true);
                        setError(null);
                        setAdminBanner(null);
                        try {
                          const su = await api.verifyMfaStepUp(
                            adminSelfMfaEnabled
                              ? {
                                  code: policyStepUpCredential.trim(),
                                  scope: "admin_mfa_policy",
                                }
                              : {
                                  current_password: policyStepUpCredential,
                                  scope: "admin_mfa_policy",
                                }
                          );
                          const updated = await api.adminUpdateMfaPolicy(
                            draftRequiredMfaRoles,
                            su.step_up_token
                          );
                          setOrgMfaPolicy(updated);
                          setDraftRequiredMfaRoles(updated.require_mfa_roles);
                          setPolicyStepUpOpen(false);
                          setPolicyStepUpCredential("");
                          setAdminBanner(
                            updated.require_mfa_roles.length > 0
                              ? `Organization MFA policy updated (required roles: ${updated.require_mfa_roles.join(", ")}).`
                              : "Organization MFA policy updated (optional for all roles)."
                          );
                          await load();
                        } catch (err) {
                          setError(
                            err instanceof Error ? err.message : "Could not update MFA policy."
                          );
                        } finally {
                          setPolicyBusy(false);
                        }
                      }}
                    >
                      <label className="field-label" htmlFor="admin-mfa-policy-stepup-input">
                        {adminSelfMfaEnabled
                          ? "Enter Your 6-Digit MFA Code to Confirm Policy"
                          : "Enter Your Admin Password to Confirm Policy"}
                      </label>
                      <input
                        id="admin-mfa-policy-stepup-input"
                        data-testid="admin-mfa-policy-stepup-input"
                        type={adminSelfMfaEnabled ? "text" : "password"}
                        className="input"
                        style={{ marginBottom: 8 }}
                        placeholder={adminSelfMfaEnabled ? "000000" : "Admin password"}
                        value={policyStepUpCredential}
                        onChange={(e) => setPolicyStepUpCredential(e.target.value)}
                        disabled={policyBusy}
                        required
                      />
                      <div style={{ display: "flex", gap: 6 }}>
                        <button
                          type="submit"
                          className="btn btn-primary"
                          data-testid="admin-mfa-policy-confirm-btn"
                          style={{ flex: 1 }}
                          disabled={policyBusy}
                        >
                          {policyBusy ? "Saving…" : "Confirm"}
                        </button>
                        <button
                          type="button"
                          className="btn"
                          onClick={() => {
                            setPolicyStepUpOpen(false);
                            setPolicyStepUpCredential("");
                          }}
                          disabled={policyBusy}
                        >
                          Cancel
                        </button>
                      </div>
                    </form>
                  )}
                  {orgMfaPolicy?.updated_at && (
                    <div style={{ fontSize: 11, color: "var(--text-secondary)", marginTop: 8 }}>
                      Last updated {new Date(orgMfaPolicy.updated_at).toLocaleString()}
                    </div>
                  )}
                </div>
              </div>

            <div className="card">
              <div className="card-header">
                <h2 className="card-title" style={{ display: "flex", alignItems: "center", gap: 6 }}>
                  <UserPlus size={15} /> Provision Team Member
                </h2>
              </div>
              <form
                className="card-body"
                onSubmit={async (e) => {
                  e.preventDefault();
                  try {
                    await api.adminCreateUser({
                      email: uEmail,
                      display_name: uName,
                      role: uRole,
                      password: uPassword,
                    });
                    setUEmail("");
                    setUName("");
                    setUPassword("");
                    await load();
                  } catch (err) {
                    setError(err instanceof Error ? err.message : "User creation failed.");
                  }
                }}
              >
                <div style={{ marginBottom: 8 }}>
                  <label className="field-label">Full Name</label>
                  <input
                    className="input"
                    value={uName}
                    onChange={(e) => setUName(e.target.value)}
                    required
                  />
                </div>
                <div style={{ marginBottom: 8 }}>
                  <label className="field-label">Email Address</label>
                  <input
                    type="email"
                    className="input"
                    value={uEmail}
                    onChange={(e) => setUEmail(e.target.value)}
                    required
                  />
                </div>
                <div style={{ marginBottom: 8 }}>
                  <label className="field-label">Assigned Role</label>
                  <select
                    className="select"
                    value={uRole}
                    onChange={(e) => setURole(e.target.value)}
                  >
                    <option value="translator">Translator</option>
                    <option value="reviewer">Reviewer</option>
                    <option value="pm">Project Manager</option>
                    <option value="admin">Administrator</option>
                    {isPlatformOperator && (
                      <option value="platform_admin">Platform Operator</option>
                    )}
                    <option value="client">Client Representative</option>
                  </select>
                </div>
                <div style={{ marginBottom: 12 }}>
                  <label className="field-label">Initial Password</label>
                  <input
                    type="password"
                    className="input"
                    placeholder="Minimum 8 characters"
                    minLength={8}
                    autoComplete="new-password"
                    value={uPassword}
                    onChange={(e) => setUPassword(e.target.value)}
                    required
                  />
                </div>
                <button type="submit" className="btn btn-primary" style={{ width: "100%" }}>
                  <Plus size={14} /> Create Account
                </button>
              </form>
            </div>
            </div>
          )}
        </div>
      )}

      {tab === "diagnostics" && isAdmin && diagnostics && (
        <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
          {diagnostics.operational_warnings.map((w, idx) => (
            <div key={idx} className="banner banner-warning">
              {w}
            </div>
          ))}
          <div className="kpi-grid">
            <div className="kpi-card">
              <div className="kpi-label">Database Dialect</div>
              <div className="kpi-value" style={{ textTransform: "uppercase" }}>
                {diagnostics.database_dialect}
              </div>
              <div className="kpi-meta">Environment: {diagnostics.environment}</div>
            </div>
            <div className="kpi-card">
              <div className="kpi-label">Artifact Store</div>
              <div className="kpi-value" style={{ textTransform: "uppercase" }}>
                {diagnostics.storage_backend || "local"}
              </div>
              <div className="kpi-meta">
                {diagnostics.storage_backend === "r2"
                  ? "Cloudflare R2 (SigV4 + SHA-256)"
                  : "Local content-addressed objects"}
              </div>
            </div>
            <div className="kpi-card">
              <div className="kpi-label">Verified Artifacts</div>
              <div className="kpi-value">
                {diagnostics.artifact_integrity.verified_sha256_ok +
                  (diagnostics.artifact_integrity.remote_head_ok ?? 0)}{" "}
                / {diagnostics.artifact_integrity.total_registered}
              </div>
              <div className="kpi-meta">
                {diagnostics.storage_backend === "r2"
                  ? `${diagnostics.artifact_integrity.verified_sha256_ok} cached SHA-256 + ${diagnostics.artifact_integrity.remote_head_ok ?? 0} R2 HEAD spot-checks`
                  : "SHA-256 content-addressed sample"}
              </div>
            </div>
            <div className="kpi-card">
              <div className="kpi-label">Max Upload Guard</div>
              <div className="kpi-value">
                {Math.round(diagnostics.security_limits.max_upload_bytes / (1024 * 1024))} MB
              </div>
              <div className="kpi-meta">
                Max ZIP ratio {diagnostics.security_limits.max_compression_ratio}:1
              </div>
            </div>
          </div>
        </div>
      )}

      {tab === "security_audit" && isAdmin && (
        <div className="card" data-testid="admin-security-audit-panel">
          <div
            className="card-header"
            style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 12 }}
          >
            <div>
              <h2 className="card-title">Authentication & Session Security Audit</h2>
              <div style={{ fontSize: 12, color: "var(--text-secondary)", marginTop: 2 }}>
                Same-organisation authentication, session revocation, credential, and role governance events (secrets redacted).
              </div>
            </div>
            <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
              <select
                aria-label="Filter security audit outcome"
                className="select"
                style={{ width: 150, height: 30 }}
                value={securityOutcomeFilter}
                onChange={async (e) => {
                  const next = e.target.value;
                  setSecurityOutcomeFilter(next);
                  await loadSecurityAudit(next);
                }}
              >
                <option value="">All outcomes</option>
                <option value="success">success</option>
                <option value="revoked">revoked</option>
                <option value="failure">failure</option>
                <option value="denied">denied</option>
              </select>
            </div>
          </div>
          <div className="data-table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Event</th>
                  <th>Outcome</th>
                  <th>Subject</th>
                  <th>Actor</th>
                  <th>Masked IP / Client</th>
                  <th>Timestamp</th>
                </tr>
              </thead>
              <tbody>
                {securityEvents.length === 0 ? (
                  <tr>
                    <td colSpan={6} style={{ color: "var(--text-secondary)", fontSize: 12.5 }}>
                      No authentication security audit events match the selected filter.
                    </td>
                  </tr>
                ) : (
                  securityEvents.map((ev) => (
                    <tr key={ev.id}>
                      <td>
                        <code>{ev.event_type}</code>
                      </td>
                      <td>
                        <span
                          className={
                            ev.outcome === "success"
                              ? "badge badge-success"
                              : ev.outcome === "revoked"
                                ? "badge badge-blue"
                                : "badge badge-danger"
                          }
                        >
                          {ev.outcome}
                        </span>
                      </td>
                      <td>{ev.user_display_name || ev.user_email || "Pseudonymous HMAC"}</td>
                      <td>{ev.actor_display_name || "Self / Unauthenticated"}</td>
                      <td style={{ fontSize: 12 }}>
                        <div>{ev.ip_masked || "—"}</div>
                        {ev.user_agent_summary && (
                          <div style={{ color: "var(--text-secondary)", fontSize: 11 }}>
                            {ev.user_agent_summary}
                          </div>
                        )}
                      </td>
                      <td>{ev.created_at ? new Date(ev.created_at).toLocaleString() : "—"}</td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {tab === "audit" && (
        <div className="card">
          <div className="data-table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Action</th>
                  <th>Actor</th>
                  <th>Project</th>
                  <th>Summary</th>
                  <th>Timestamp</th>
                </tr>
              </thead>
              <tbody>
                {audits.map((a) => (
                  <tr key={a.id}>
                    <td>
                      <code>{a.action}</code>
                    </td>
                    <td>{a.actor_name || "System"}</td>
                    <td>{a.project_name || "Workspace"}</td>
                    <td>{a.summary}</td>
                    <td>{a.created_at ? new Date(a.created_at).toLocaleString() : "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {tab === "integration" && integration && (
        <div className="card">
          <div className="card-header">
            <h2 className="card-title">TMU Ecosystem Integration Boundary</h2>
            <span className="badge badge-success">
              <ShieldCheck size={12} /> Standalone Isolated — Production TMU Untouched
            </span>
          </div>
          <div className="data-table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Boundary Domain</th>
                  <th>Contract Specification</th>
                  <th>Readiness</th>
                </tr>
              </thead>
              <tbody>
                {integration.contracts.map((c) => (
                  <tr key={c.domain}>
                    <td style={{ fontWeight: 600 }}>{c.domain}</td>
                    <td>{c.interface}</td>
                    <td>
                      <span className="badge badge-blue">{c.status}</span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
};
