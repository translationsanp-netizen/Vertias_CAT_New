import React, { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  ArrowRight,
  Briefcase,
  CheckCircle2,
  Clock,
  Eye,
  FileText,
  FolderPlus,
  Languages,
  Plus,
  Search,
  ShieldAlert,
  ShieldCheck,
} from "lucide-react";
import { api } from "../api/client";
import { useRouter } from "../router";
import { formatUserRoleLabel, isOrgManagerRole } from "../types/cat";
import type { DashboardData, DocumentSummary, UserProfile } from "../types/cat";

export function formatWorkflowLabel(wf: string): string {
  switch (wf) {
    case "in_translation":
      return "In Translation";
    case "in_review":
      return "In Review";
    case "qa_check":
      return "QA Verification";
    case "approved":
      return "Approved";
    case "delivered":
      return "Delivered";
    default:
      return wf;
  }
}

export function workflowBadgeClass(wf: string): string {
  if (wf === "approved" || wf === "delivered") return "badge badge-success";
  if (wf === "in_review" || wf === "qa_check") return "badge badge-warning";
  return "badge badge-blue";
}

export const DashboardView: React.FC<{ currentUser?: UserProfile | null }> = ({
  currentUser = null,
}) => {
  const { navigate } = useRouter();
  const [data, setData] = useState<DashboardData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Quick Create Project panel (always accessible for rapid project creation)
  const [name, setName] = useState("");
  const [sourceLocale, setSourceLocale] = useState("en-US");
  const [targetLocale, setTargetLocale] = useState("fa-AF");
  const [clientName, setClientName] = useState("");
  const [creating, setCreating] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const res = await api.getDashboard();
      setData(res);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load operational dashboard.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const handleQuickCreateProject = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim()) return;
    setCreating(true);
    try {
      const created = await api.createProject({
        name: name.trim(),
        client_name: clientName.trim(),
        source_locale: sourceLocale,
        target_locale: targetLocale,
        create_default_resources: true,
      });
      navigate(`/projects/${created.id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not create project.");
    } finally {
      setCreating(false);
    }
  };

  const k = data?.kpis;
  const canCreateProjects = !currentUser || isOrgManagerRole(currentUser.role);

  return (
    <div className="page-container">
      <div className="page-header">
        <div>
          <h1 className="page-title">Localization Operations Dashboard</h1>
          <p className="page-subtitle">
            {currentUser ? (
              <>
                Signed in as <strong>{currentUser.display_name}</strong> (
                <span data-testid="dashboard-role-label">
                  {formatUserRoleLabel(currentUser.role)}
                </span>
                ) — authoritative translation progress, review queues, QA gates, and deliverables.
              </>
            ) : (
              "Authoritative real-time translation progress, review queues, QA gates, and active deliverables."
            )}
          </p>
        </div>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          {currentUser && isOrgManagerRole(currentUser.role) && (
            <button type="button" className="btn" onClick={() => navigate("/admin")}>
              <ShieldCheck size={14} /> Administration
            </button>
          )}
          {currentUser?.role === "reviewer" && (
            <button type="button" className="btn" onClick={() => navigate("/qa")}>
              <ShieldAlert size={14} /> QA Center
            </button>
          )}
          <button type="button" className="btn" onClick={() => navigate("/my-work")}>
            <Briefcase size={14} /> My Work Queue
          </button>
          {canCreateProjects && (
            <button type="button" className="btn btn-primary" onClick={() => navigate("/projects?create=1")}>
              <Plus size={14} /> New Project
            </button>
          )}
        </div>
      </div>

      {error && <div className="banner banner-error">{error}</div>}

      {/* Authoritative KPI Strip */}
      <div className="kpi-grid">
        <div className="kpi-card">
          <div className="kpi-label">
            <span>Active Projects</span>
            <Languages size={14} />
          </div>
          <div className="kpi-value">{k ? k.active_projects_count : "—"}</div>
          <div className="kpi-meta">
            {k ? `${k.active_documents_count} active source document(s)` : "Loading…"}
          </div>
        </div>

        <div className="kpi-card">
          <div className="kpi-label">
            <span>My Assigned Files</span>
            <Briefcase size={14} />
          </div>
          <div className="kpi-value">{k ? k.my_assigned_documents_count : "—"}</div>
          <div className="kpi-meta">
            {k ? `${k.pending_reviews_count} awaiting linguistic review` : "Loading…"}
          </div>
        </div>

        <div className="kpi-card">
          <div className="kpi-label">
            <span>Segment Progress</span>
            <CheckCircle2 size={14} style={{ color: "var(--success)" }} />
          </div>
          <div className="kpi-value">{k ? `${k.overall_completion_pct}%` : "—"}</div>
          <div className="kpi-meta">
            {k ? `${k.confirmed_segments} / ${k.total_segments} confirmed (${k.confirmed_words} words)` : "Loading…"}
          </div>
        </div>

        <div className="kpi-card">
          <div className="kpi-label">
            <span>Open QA Gates</span>
            <AlertTriangle
              size={14}
              style={{ color: k && k.open_qa_errors > 0 ? "var(--danger)" : "var(--text-muted)" }}
            />
          </div>
          <div className="kpi-value">{k ? k.open_qa_errors : "—"}</div>
          <div className="kpi-meta">
            {k ? `${k.open_qa_warnings} active warning(s) · ${k.overdue_documents_count} overdue` : "Loading…"}
          </div>
        </div>
      </div>

      <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 2fr) minmax(300px, 1fr)", gap: 16, alignItems: "start" }}>
        <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
          {/* Continue Working — Active Documents */}
          <div className="card">
            <div className="card-header">
              <h2 className="card-title">Active Translation & Review Documents</h2>
              <button type="button" className="btn btn-xs" onClick={() => navigate("/projects")}>
                All Projects <ArrowRight size={12} />
              </button>
            </div>
            <div className="data-table-wrap">
              {loading ? (
                <div className="card-body" style={{ color: "var(--text-secondary)" }}>
                  Loading active workspace documents…
                </div>
              ) : !data || data.recent_documents.length === 0 ? (
                <div className="card-body" style={{ color: "var(--text-secondary)" }}>
                  No documents uploaded yet. Create a project on the right and upload a <code>.docx</code> file to open the CAT Editor.
                </div>
              ) : (
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Document</th>
                      <th>Locales</th>
                      <th>Stage</th>
                      <th>Progress</th>
                      <th>QA</th>
                      <th style={{ textAlign: "right" }}>Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.recent_documents.map((doc) => (
                      <tr key={doc.id}>
                        <td>
                          <div style={{ fontWeight: 600 }}>{doc.filename}</div>
                          <div style={{ fontSize: 11.5, color: "var(--text-secondary)" }}>
                            {doc.project_name} · v{doc.version_number}
                          </div>
                        </td>
                        <td>
                          <span className="badge">
                            {doc.source_locale} → {doc.target_locale}
                          </span>
                        </td>
                        <td>
                          <span className={workflowBadgeClass(doc.workflow_status)}>
                            {formatWorkflowLabel(doc.workflow_status)}
                          </span>
                        </td>
                        <td style={{ minWidth: 120 }}>
                          <div style={{ fontSize: 11.5, marginBottom: 3 }}>
                            {doc.completion_pct}% ({doc.total_segments} segs)
                          </div>
                          <div className="progress-track">
                            <div
                              className={`progress-fill ${doc.completion_pct >= 100 ? "complete" : ""}`}
                              style={{ width: `${Math.min(100, doc.completion_pct)}%` }}
                            />
                          </div>
                        </td>
                        <td>
                          {doc.open_qa_errors > 0 ? (
                            <span className="badge badge-danger">{doc.open_qa_errors} errors</span>
                          ) : doc.open_qa_warnings > 0 ? (
                            <span className="badge badge-warning">{doc.open_qa_warnings} warn</span>
                          ) : (
                            <span className="badge badge-success">Clean</span>
                          )}
                        </td>
                        <td style={{ textAlign: "right" }}>
                          <div style={{ display: "inline-flex", gap: 6 }}>
                            <button
                              type="button"
                              className="btn btn-xs"
                              onClick={() =>
                                navigate(`/projects/${doc.project_id}/documents/${doc.id}/preview`)
                              }
                            >
                              <Eye size={12} /> Preview
                            </button>
                            <button
                              type="button"
                              className="btn btn-primary btn-xs"
                              onClick={() =>
                                navigate(`/projects/${doc.project_id}/documents/${doc.id}/editor`)
                              }
                            >
                              Open in CAT Editor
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

          {/* Active Projects Summary */}
          <div className="card">
            <div className="card-header">
              <h2 className="card-title">Recent Active Projects</h2>
              <button type="button" className="btn btn-xs" onClick={() => navigate("/projects")}>
                Manage Portfolio
              </button>
            </div>
            <div className="data-table-wrap">
              {!data || data.recent_projects.length === 0 ? (
                <div className="card-body" style={{ color: "var(--text-secondary)" }}>
                  No projects created yet.
                </div>
              ) : (
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Project</th>
                      <th>Pair</th>
                      <th>Active Files</th>
                      <th>Completion</th>
                      <th style={{ textAlign: "right" }}>Workspace</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.recent_projects.map((p) => (
                      <tr key={p.id}>
                        <td>
                          <div style={{ fontWeight: 600 }}>{p.name}</div>
                          {p.client_name && (
                            <div style={{ fontSize: 11.5, color: "var(--text-secondary)" }}>
                              Client: {p.client_name}
                            </div>
                          )}
                        </td>
                        <td>
                          <span className="badge">
                            {p.source_locale} → {p.target_locale}
                            {p.target_rtl ? " (RTL)" : ""}
                          </span>
                        </td>
                        <td>{p.active_documents_count}</td>
                        <td>
                          {p.confirmed_segments} / {p.total_segments} ({p.completion_pct}%)
                        </td>
                        <td style={{ textAlign: "right" }}>
                          <button
                            type="button"
                            className="btn btn-xs"
                            onClick={() => navigate(`/projects/${p.id}`)}
                          >
                            Open Project
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          </div>
        </div>

        {/* Right Column: Quick Create Project (Managers only) & Live Audit Stream */}
        <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
          {canCreateProjects && (
            <div className="card">
              <div className="card-header">
                <h2 className="card-title" style={{ display: "flex", alignItems: "center", gap: 6 }}>
                  <FolderPlus size={15} /> Quick Create Project
                </h2>
              </div>
              <form className="card-body" onSubmit={handleQuickCreateProject}>
                <div style={{ marginBottom: 10 }}>
                  <label className="field-label" htmlFor="quick-project-name">
                    Project Name
                  </label>
                  <input
                    id="quick-project-name"
                    className="input"
                    placeholder="e.g., Ministry Procurement Agreement"
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                    required
                  />
                </div>
                <div style={{ marginBottom: 10 }}>
                  <label className="field-label" htmlFor="quick-client-name">
                    Client / Department (Optional)
                  </label>
                  <input
                    id="quick-client-name"
                    className="input"
                    placeholder="e.g., Legal Affairs Division"
                    value={clientName}
                    onChange={(e) => setClientName(e.target.value)}
                  />
                </div>
                <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8, marginBottom: 12 }}>
                  <div>
                    <label className="field-label" htmlFor="quick-src-locale">
                      Source Locale
                    </label>
                    <select
                      id="quick-src-locale"
                      className="select"
                      value={sourceLocale}
                      onChange={(e) => setSourceLocale(e.target.value)}
                    >
                      <option value="en-US">en-US (English)</option>
                      <option value="fr-FR">fr-FR (French)</option>
                      <option value="de-DE">de-DE (German)</option>
                      <option value="ar-SA">ar-SA (Arabic RTL)</option>
                      <option value="fa-AF">fa-AF (Dari RTL)</option>
                    </select>
                  </div>
                  <div>
                    <label className="field-label" htmlFor="quick-tgt-locale">
                      Target Locale
                    </label>
                    <select
                      id="quick-tgt-locale"
                      className="select"
                      value={targetLocale}
                      onChange={(e) => setTargetLocale(e.target.value)}
                    >
                      <option value="fa-AF">fa-AF (Dari RTL)</option>
                      <option value="ps-AF">ps-AF (Pashto RTL)</option>
                      <option value="ar-SA">ar-SA (Arabic RTL)</option>
                      <option value="fr-FR">fr-FR (French)</option>
                      <option value="de-DE">de-DE (German)</option>
                      <option value="es-ES">es-ES (Spanish)</option>
                      <option value="en-US">en-US (English)</option>
                    </select>
                  </div>
                </div>
                <button type="submit" className="btn btn-primary" style={{ width: "100%" }} disabled={creating}>
                  <Plus size={14} /> {creating ? "Creating…" : "Create Project"}
                </button>
              </form>
            </div>
          )}

          <div className="card">
            <div className="card-header">
              <h2 className="card-title">Recent Workspace Activity</h2>
            </div>
            <div className="card-body" style={{ padding: "8px 14px" }}>
              {!data || data.recent_activity.length === 0 ? (
                <div style={{ padding: "8px 0", color: "var(--text-secondary)", fontSize: 12.5 }}>
                  No audit events recorded yet.
                </div>
              ) : (
                data.recent_activity.slice(0, 8).map((ev) => (
                  <div
                    key={ev.id}
                    style={{
                      padding: "8px 0",
                      borderBottom: "1px solid var(--border)",
                      fontSize: 12,
                    }}
                  >
                    <div style={{ fontWeight: 500 }}>{ev.summary}</div>
                    <div style={{ fontSize: 11, color: "var(--text-secondary)", marginTop: 2 }}>
                      {ev.actor_name || "System"}
                      {ev.project_name ? ` · ${ev.project_name}` : ""}
                    </div>
                  </div>
                ))
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};

export const MyWorkView: React.FC = () => {
  const { navigate } = useRouter();
  const [scope, setScope] = useState<"assigned_or_open" | "assigned_to_me" | "review_queue">(
    "assigned_or_open"
  );
  const [workflowFilter, setWorkflowFilter] = useState("all");
  const [search, setSearch] = useState("");
  const [items, setItems] = useState<DocumentSummary[]>([]);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const res = await api.getMyWork({
        scope,
        workflow_status: workflowFilter,
        search,
      });
      setItems(res.items);
    } finally {
      setLoading(false);
    }
  }, [scope, workflowFilter, search]);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <div className="page-container">
      <div className="page-header">
        <div>
          <h1 className="page-title">My Translation & Review Queue</h1>
          <p className="page-subtitle">
            Personal task workbench filtered by assignment role, workflow stage, and delivery deadlines.
          </p>
        </div>
      </div>

      <div className="tabs-bar" role="tablist">
        <button
          type="button"
          role="tab"
          aria-selected={scope === "assigned_or_open"}
          className={`tab-btn ${scope === "assigned_or_open" ? "active" : ""}`}
          onClick={() => setScope("assigned_or_open")}
        >
          Assigned & Open Queue
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={scope === "assigned_to_me"}
          className={`tab-btn ${scope === "assigned_to_me" ? "active" : ""}`}
          onClick={() => setScope("assigned_to_me")}
        >
          Strictly Assigned to Me
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={scope === "review_queue"}
          className={`tab-btn ${scope === "review_queue" ? "active" : ""}`}
          onClick={() => setScope("review_queue")}
        >
          Linguistic Review Queue
        </button>
      </div>

      <div className="card">
        <div className="card-header">
          <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
            <div style={{ position: "relative", width: 250 }}>
              <Search size={13} style={{ position: "absolute", left: 9, top: 9, color: "var(--text-muted)" }} />
              <input
                className="input"
                style={{ paddingLeft: 28 }}
                placeholder="Filter by filename or project…"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
              />
            </div>
            <select
              aria-label="Filter by workflow stage"
              className="select"
              style={{ width: 170 }}
              value={workflowFilter}
              onChange={(e) => setWorkflowFilter(e.target.value)}
            >
              <option value="all">All Workflow Stages</option>
              <option value="in_translation">In Translation</option>
              <option value="in_review">In Review</option>
              <option value="qa_check">QA Verification</option>
              <option value="approved">Approved</option>
              <option value="delivered">Delivered</option>
            </select>
          </div>
          <span className="badge">{items.length} document(s)</span>
        </div>

        <div className="data-table-wrap">
          {loading ? (
            <div className="card-body">Loading queue…</div>
          ) : items.length === 0 ? (
            <div className="card-body" style={{ color: "var(--text-secondary)" }}>
              No documents match the selected queue filter.
            </div>
          ) : (
            <table className="data-table">
              <thead>
                <tr>
                  <th>Document</th>
                  <th>Project</th>
                  <th>Role</th>
                  <th>Stage</th>
                  <th>Words / Progress</th>
                  <th>Due Date</th>
                  <th style={{ textAlign: "right" }}>Actions</th>
                </tr>
              </thead>
              <tbody>
                {items.map((doc) => (
                  <tr key={doc.id}>
                    <td>
                      <div style={{ display: "flex", alignItems: "center", gap: 6, fontWeight: 600 }}>
                        <FileText size={14} style={{ color: "var(--blue-600)" }} />
                        {doc.filename}
                        <span className="badge">v{doc.version_number}</span>
                      </div>
                      <div style={{ fontSize: 11.5, color: "var(--text-secondary)" }}>
                        {doc.source_locale} → {doc.target_locale}
                      </div>
                    </td>
                    <td>{doc.project_name}</td>
                    <td>
                      <span className="badge" style={{ textTransform: "capitalize" }}>
                        {doc.assignment_role || "open"}
                      </span>
                    </td>
                    <td>
                      <span className={workflowBadgeClass(doc.workflow_status)}>
                        {formatWorkflowLabel(doc.workflow_status)}
                      </span>
                    </td>
                    <td>
                      <div>
                        {doc.confirmed_words} / {doc.total_words} words ({doc.completion_pct}%)
                      </div>
                    </td>
                    <td>
                      {doc.due_at ? (
                        <span className={doc.is_overdue ? "badge badge-danger" : "badge"}>
                          <Clock size={11} /> {new Date(doc.due_at).toLocaleDateString()}
                        </span>
                      ) : (
                        <span style={{ color: "var(--text-muted)" }}>—</span>
                      )}
                    </td>
                    <td style={{ textAlign: "right" }}>
                      <div style={{ display: "inline-flex", gap: 6 }}>
                        <button
                          type="button"
                          className="btn btn-xs"
                          onClick={() =>
                            navigate(`/projects/${doc.project_id}/documents/${doc.id}/preview`)
                          }
                        >
                          <Eye size={12} /> Preview
                        </button>
                        <button
                          type="button"
                          className="btn btn-primary btn-xs"
                          onClick={() =>
                            navigate(`/projects/${doc.project_id}/documents/${doc.id}/editor`)
                          }
                        >
                          Open in CAT Editor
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
