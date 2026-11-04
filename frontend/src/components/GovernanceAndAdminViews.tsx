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
import type {
  AdminDiagnosticsResponse,
  AuditEventItem,
  AuthMeResponse,
  ProjectSummary,
  QaOverviewResponse,
  ReportsSummaryResponse,
  UserProfile,
} from "../types/cat";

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

  useEffect(() => {
    if (auth) {
      setDisplayName(auth.user.display_name);
      setJobTitle(auth.user.job_title || "");
      setLocalePref(auth.user.locale_preference || "en-US");
      setAutoProp(auth.user.editor_preferences?.auto_propagate_repetitions ?? true);
    }
  }, [auth]);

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
    </div>
  );
};

/* ═══════════════════════════════════════════════════════════════════════════
   ENTERPRISE ADMINISTRATION & SYSTEM DIAGNOSTICS (/admin — DEF-003, Area K, M, O)
   ═══════════════════════════════════════════════════════════════════════════ */

export const AdminView: React.FC<{ currentRole: string }> = ({ currentRole }) => {
  const [tab, setTab] = useState<"users" | "diagnostics" | "audit" | "integration">("users");
  const [users, setUsers] = useState<UserProfile[]>([]);
  const [diagnostics, setDiagnostics] = useState<AdminDiagnosticsResponse | null>(null);
  const [audits, setAudits] = useState<AuditEventItem[]>([]);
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

  const isAdmin = currentRole === "admin";

  const load = useCallback(async () => {
    try {
      const [uRes, aRes, intRes] = await Promise.all([
        api.adminListUsers(),
        api.listActivity({ limit: 80 }),
        api.adminGetIntegrationReadiness(),
      ]);
      setUsers(uRes.items);
      setAudits(aRes.items);
      setIntegration(intRes);
      if (isAdmin) {
        const diag = await api.adminGetDiagnostics();
        setDiagnostics(diag);
      }
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Access restricted.");
    }
  }, [isAdmin]);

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
                    {isAdmin && <th>Governance</th>}
                  </tr>
                </thead>
                <tbody>
                  {users.map((u) => (
                    <tr key={u.id}>
                      <td>
                        <div style={{ fontWeight: 600 }}>{u.display_name}</div>
                        <div style={{ fontSize: 11.5, color: "var(--text-secondary)" }}>
                          {u.email}
                        </div>
                      </td>
                      <td>
                        {isAdmin ? (
                          <select
                            aria-label={`Role for ${u.display_name}`}
                            className="select"
                            style={{ width: 140, height: 28 }}
                            value={u.role}
                            onChange={async (e) => {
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
                      {isAdmin && (
                        <td>
                          <button
                            type="button"
                            className="btn btn-xs"
                            onClick={async () => {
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
                        </td>
                      )}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          {isAdmin && (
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
