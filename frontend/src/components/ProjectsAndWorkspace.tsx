import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  Archive,
  ArchiveRestore,
  BookOpen,
  CheckCircle2,
  Database,
  Download,
  Eye,
  FilePlus2,
  FileSpreadsheet,
  FileText,
  History,
  Plus,
  Search,
  Settings,
  Trash2,
  Upload,
  X,
} from "lucide-react";
import { api, downloadAuthenticatedFile } from "../api/client";
import { useRouter } from "../router";
import type {
  ActorSummary,
  ExportDeliveryItem,
  ProjectDetail,
  ProjectSummary,
  TermConceptItem,
  TermbaseResource,
  TmResource,
  UserRole,
} from "../types/cat";

/* ═══════════════════════════════════════════════════════════════════════════
   PROJECT PORTFOLIO LIST VIEW (/projects)
   ═══════════════════════════════════════════════════════════════════════════ */

export const ProjectsListView: React.FC<{
  actors: ActorSummary[];
  currentRole: UserRole;
}> = ({ actors, currentRole }) => {
  const { navigate, searchParams } = useRouter();
  const [projects, setProjects] = useState<ProjectSummary[]>([]);
  const [tms, setTms] = useState<TmResource[]>([]);
  const [tbs, setTbs] = useState<TermbaseResource[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("active");
  const [sortBy, setSortBy] = useState("updated_desc");
  const [createOpen, setCreateOpen] = useState(() => searchParams.get("create") === "1");

  // Structured Create Project state
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [clientName, setClientName] = useState("");
  const [domain, setDomain] = useState("legal");
  const [sourceLocale, setSourceLocale] = useState("en-US");
  const [targetLocale, setTargetLocale] = useState("fa-AF");
  const [translatorId, setTranslatorId] = useState("");
  const [reviewerId, setReviewerId] = useState("");
  const [dueAt, setDueAt] = useState("");
  const [primaryTmId, setPrimaryTmId] = useState("");
  const [primaryTbId, setPrimaryTbId] = useState("");
  const [autoResources, setAutoResources] = useState(true);
  const [submitting, setSubmitting] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [projRes, tmRes, tbRes] = await Promise.all([
        api.listProjects({
          search,
          status: statusFilter === "active" ? undefined : statusFilter,
          include_archived: statusFilter === "archived" || statusFilter === "all",
          sort_by: sortBy,
        }),
        api.listTms(),
        api.listTermbases(),
      ]);
      setProjects(projRes.items);
      setTms(tmRes.items);
      setTbs(tbRes.items);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load projects.");
    } finally {
      setLoading(false);
    }
  }, [search, statusFilter, sortBy]);

  useEffect(() => {
    void load();
  }, [load]);

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim()) return;
    setSubmitting(true);
    try {
      const created = await api.createProject({
        name: name.trim(),
        description: description.trim(),
        client_name: clientName.trim(),
        domain,
        source_locale: sourceLocale,
        target_locale: targetLocale,
        default_translator_id: translatorId || null,
        default_reviewer_id: reviewerId || null,
        due_at: dueAt ? new Date(dueAt).toISOString() : null,
        create_default_resources: autoResources,
        primary_tm_id: primaryTmId || null,
        primary_termbase_id: primaryTbId || null,
      });
      setCreateOpen(false);
      navigate(`/projects/${created.id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Project creation failed.");
    } finally {
      setSubmitting(false);
    }
  };

  const canManageProjects = currentRole === "admin" || currentRole === "pm";

  return (
    <div className="page-container">
      <div className="page-header">
        <div>
          <h1 className="page-title">Projects Portfolio</h1>
          <p className="page-subtitle">
            Manage localization projects, language pairs, linguistic resource bindings, assignments, and retention lifecycle.
          </p>
        </div>
        <button type="button" className="btn btn-primary" onClick={() => setCreateOpen(true)}>
          <Plus size={14} /> Create Project
        </button>
      </div>

      {error && <div className="banner banner-error">{error}</div>}

      <div className="card">
        <div className="card-header">
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
            <div style={{ position: "relative", width: 240 }}>
              <Search size={13} style={{ position: "absolute", left: 9, top: 9, color: "var(--text-muted)" }} />
              <input
                className="input"
                style={{ paddingLeft: 28 }}
                placeholder="Search projects, clients, domains…"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
              />
            </div>
            <select
              aria-label="Project status filter"
              className="select"
              style={{ width: 155 }}
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
            >
              <option value="active">Active Workspace</option>
              <option value="archived">Archived Only</option>
              <option value="all">All Projects</option>
            </select>
            <select
              aria-label="Sort projects"
              className="select"
              style={{ width: 170 }}
              value={sortBy}
              onChange={(e) => setSortBy(e.target.value)}
            >
              <option value="updated_desc">Recently Updated</option>
              <option value="name_asc">Name (A → Z)</option>
              <option value="due_asc">Earliest Deadline</option>
              <option value="progress_desc">Highest Completion</option>
            </select>
          </div>
          <span className="badge">{projects.length} project(s)</span>
        </div>

        <div className="data-table-wrap">
          {loading ? (
            <div className="card-body">Loading projects…</div>
          ) : projects.length === 0 ? (
            <div className="card-body" style={{ color: "var(--text-secondary)" }}>
              No projects match the current filter. Click <strong>Create Project</strong> to start a new localization workflow.
            </div>
          ) : (
            <table className="data-table">
              <thead>
                <tr>
                  <th>Project / Client</th>
                  <th>Language Pair</th>
                  <th>Active Files</th>
                  <th>Words</th>
                  <th>Completion</th>
                  <th>QA Gate</th>
                  <th>Team</th>
                  <th style={{ textAlign: "right" }}>Actions</th>
                </tr>
              </thead>
              <tbody>
                {projects.map((p) => (
                  <tr key={p.id}>
                    <td>
                      <div style={{ display: "flex", alignItems: "center", gap: 6, fontWeight: 600 }}>
                        <span>{p.name}</span>
                        {p.status === "archived" && <span className="badge badge-warning">Archived</span>}
                      </div>
                      <div style={{ fontSize: 11.5, color: "var(--text-secondary)" }}>
                        {p.client_name ? `${p.client_name} · ` : ""}
                        Domain: {p.domain || "general"}
                      </div>
                    </td>
                    <td>
                      <span className="badge">
                        {p.source_locale} → {p.target_locale}
                        {p.target_rtl ? " (RTL)" : ""}
                      </span>
                    </td>
                    <td>
                      <strong>{p.active_documents_count}</strong>
                      {p.superseded_versions_count > 0 && (
                        <span style={{ fontSize: 11, color: "var(--text-secondary)", marginLeft: 4 }}>
                          (+{p.superseded_versions_count} prior ver)
                        </span>
                      )}
                    </td>
                    <td>
                      {p.confirmed_words} / {p.total_words}
                    </td>
                    <td style={{ minWidth: 135 }}>
                      <div style={{ fontSize: 11.5, marginBottom: 3 }}>
                        {p.completion_pct}% ({p.confirmed_segments}/{p.total_segments})
                      </div>
                      <div className="progress-track">
                        <div
                          className={`progress-fill ${p.completion_pct >= 100 ? "complete" : ""}`}
                          style={{ width: `${Math.min(100, p.completion_pct)}%` }}
                        />
                      </div>
                    </td>
                    <td>
                      {p.qa_open_errors > 0 ? (
                        <span className="badge badge-danger">{p.qa_open_errors} errors</span>
                      ) : p.qa_open_warnings > 0 ? (
                        <span className="badge badge-warning">{p.qa_open_warnings} warn</span>
                      ) : (
                        <span className="badge badge-success">Ready</span>
                      )}
                    </td>
                    <td style={{ fontSize: 11.5, color: "var(--text-secondary)" }}>
                      <div>T: {p.default_translator_name || "Unassigned"}</div>
                      <div>R: {p.default_reviewer_name || "Unassigned"}</div>
                    </td>
                    <td style={{ textAlign: "right" }}>
                      <div style={{ display: "inline-flex", gap: 6 }}>
                        {canManageProjects && p.status !== "archived" && (
                          <button
                            type="button"
                            className="btn btn-xs"
                            title="Archive project"
                            onClick={async () => {
                              await api.archiveProject(p.id);
                              await load();
                            }}
                          >
                            <Archive size={12} />
                          </button>
                        )}
                        {canManageProjects && p.status === "archived" && (
                          <button
                            type="button"
                            className="btn btn-xs"
                            title="Restore project"
                            onClick={async () => {
                              await api.restoreProject(p.id);
                              await load();
                            }}
                          >
                            <ArchiveRestore size={12} />
                          </button>
                        )}
                        <button
                          type="button"
                          className="btn btn-primary btn-xs"
                          onClick={() => navigate(`/projects/${p.id}`)}
                        >
                          Open Workspace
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

      {/* Structured Create Project Modal */}
      {createOpen && (
        <div className="modal-backdrop" onClick={() => setCreateOpen(false)}>
          <div className="modal-dialog" onClick={(e) => e.stopPropagation()}>
            <div className="card-header">
              <h2 className="card-title">Create Localization Project</h2>
              <button type="button" className="btn btn-xs" onClick={() => setCreateOpen(false)}>
                <X size={14} />
              </button>
            </div>
            <form className="card-body" onSubmit={handleCreate}>
              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12, marginBottom: 12 }}>
                <div style={{ gridColumn: "1 / -1" }}>
                  <label className="field-label" htmlFor="modal-proj-name">
                    Project Name
                  </label>
                  <input
                    id="modal-proj-name"
                    className="input"
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                    placeholder="e.g., Central Bank Regulatory Framework 2026"
                    required
                  />
                </div>
                <div>
                  <label className="field-label" htmlFor="modal-client">
                    Client / Organization
                  </label>
                  <input
                    id="modal-client"
                    className="input"
                    value={clientName}
                    onChange={(e) => setClientName(e.target.value)}
                    placeholder="e.g., Ministry of Commerce"
                  />
                </div>
                <div>
                  <label className="field-label" htmlFor="modal-domain">
                    Subject Domain
                  </label>
                  <select
                    id="modal-domain"
                    className="select"
                    value={domain}
                    onChange={(e) => setDomain(e.target.value)}
                  >
                    <option value="legal">Legal & Contracts</option>
                    <option value="financial">Finance & Banking</option>
                    <option value="medical">Medical & Life Sciences</option>
                    <option value="technical">Engineering & Technical</option>
                    <option value="government">Public Sector & Policy</option>
                    <option value="general">General</option>
                  </select>
                </div>
                <div>
                  <label className="field-label" htmlFor="modal-src-loc">
                    Source Locale (BCP-47)
                  </label>
                  <select
                    id="modal-src-loc"
                    className="select"
                    value={sourceLocale}
                    onChange={(e) => setSourceLocale(e.target.value)}
                  >
                    <option value="en-US">en-US — English (United States)</option>
                    <option value="en-GB">en-GB — English (United Kingdom)</option>
                    <option value="fr-FR">fr-FR — French</option>
                    <option value="de-DE">de-DE — German</option>
                    <option value="fa-AF">fa-AF — Dari (RTL)</option>
                    <option value="ar-SA">ar-SA — Arabic (RTL)</option>
                  </select>
                </div>
                <div>
                  <label className="field-label" htmlFor="modal-tgt-loc">
                    Target Locale (BCP-47)
                  </label>
                  <select
                    id="modal-tgt-loc"
                    className="select"
                    value={targetLocale}
                    onChange={(e) => setTargetLocale(e.target.value)}
                  >
                    <option value="fa-AF">fa-AF — Dari (RTL)</option>
                    <option value="ps-AF">ps-AF — Pashto (RTL)</option>
                    <option value="ar-SA">ar-SA — Arabic (RTL)</option>
                    <option value="fr-FR">fr-FR — French</option>
                    <option value="de-DE">de-DE — German</option>
                    <option value="es-ES">es-ES — Spanish</option>
                    <option value="en-US">en-US — English</option>
                  </select>
                </div>
                <div>
                  <label className="field-label" htmlFor="modal-translator">
                    Default Translator
                  </label>
                  <select
                    id="modal-translator"
                    className="select"
                    value={translatorId}
                    onChange={(e) => setTranslatorId(e.target.value)}
                  >
                    <option value="">Unassigned (Open Queue)</option>
                    {actors.map((a) => (
                      <option key={a.id} value={a.id}>
                        {a.display_name} ({a.role})
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="field-label" htmlFor="modal-reviewer">
                    Default Reviewer
                  </label>
                  <select
                    id="modal-reviewer"
                    className="select"
                    value={reviewerId}
                    onChange={(e) => setReviewerId(e.target.value)}
                  >
                    <option value="">Unassigned</option>
                    {actors
                      .filter((a) => a.role !== "translator")
                      .map((a) => (
                        <option key={a.id} value={a.id}>
                          {a.display_name} ({a.role})
                        </option>
                      ))}
                  </select>
                </div>
                <div>
                  <label className="field-label" htmlFor="modal-due">
                    Delivery Deadline
                  </label>
                  <input
                    id="modal-due"
                    type="date"
                    className="input"
                    value={dueAt}
                    onChange={(e) => setDueAt(e.target.value)}
                  />
                </div>
                <div>
                  <label className="field-label" htmlFor="modal-tm">
                    Primary Translation Memory
                  </label>
                  <select
                    id="modal-tm"
                    className="select"
                    value={primaryTmId}
                    onChange={(e) => setPrimaryTmId(e.target.value)}
                  >
                    <option value="">Auto-create dedicated Project TM</option>
                    {tms.map((tm) => (
                      <option key={tm.id} value={tm.id}>
                        {tm.name} ({tm.source_locale} → {tm.target_locale})
                      </option>
                    ))}
                  </select>
                </div>
                <div style={{ gridColumn: "1 / -1" }}>
                  <label className="field-label" htmlFor="modal-tb">
                    Primary Termbase
                  </label>
                  <select
                    id="modal-tb"
                    className="select"
                    value={primaryTbId}
                    onChange={(e) => setPrimaryTbId(e.target.value)}
                  >
                    <option value="">Auto-create dedicated Project Termbase</option>
                    {tbs.map((tb) => (
                      <option key={tb.id} value={tb.id}>
                        {tb.name}
                      </option>
                    ))}
                  </select>
                </div>
                <div style={{ gridColumn: "1 / -1" }}>
                  <label className="field-label" htmlFor="modal-desc">
                    Instructions & Scope Notes
                  </label>
                  <textarea
                    id="modal-desc"
                    className="textarea"
                    rows={2}
                    value={description}
                    onChange={(e) => setDescription(e.target.value)}
                    placeholder="Terminology instructions, style guide notes, or client delivery expectations…"
                  />
                </div>
                <div style={{ gridColumn: "1 / -1" }}>
                  <label style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: 12.5 }}>
                    <input
                      type="checkbox"
                      checked={autoResources}
                      onChange={(e) => setAutoResources(e.target.checked)}
                    />
                    Automatically provision writable Project TM & Termbase when none selected
                  </label>
                </div>
              </div>
              <div style={{ display: "flex", justifyContent: "flex-end", gap: 8 }}>
                <button type="button" className="btn" onClick={() => setCreateOpen(false)}>
                  Cancel
                </button>
                <button type="submit" className="btn btn-primary" disabled={submitting}>
                  {submitting ? "Creating Project…" : "Create Project"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
};

/* ═══════════════════════════════════════════════════════════════════════════
   PROJECT WORKSPACE DETAIL VIEW (/projects/:projectId)
   ═══════════════════════════════════════════════════════════════════════════ */

export const ProjectDetailView: React.FC<{
  projectId: string;
  actors: ActorSummary[];
  currentRole: UserRole;
}> = ({ projectId, actors, currentRole }) => {
  const { navigate } = useRouter();
  const [project, setProject] = useState<ProjectDetail | null>(null);
  const [concepts, setConcepts] = useState<TermConceptItem[]>([]);
  const [deliveries, setDeliveries] = useState<ExportDeliveryItem[]>([]);
  const [activeTab, setActiveTab] = useState<
    "documents" | "resources" | "deliveries" | "activity" | "settings"
  >("documents");
  const [loading, setLoading] = useState(true);
  const [busyMessage, setBusyMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);

  // Ingestion options
  const [extractHeaders, setExtractHeaders] = useState(true);
  const [extractFootnotes, setExtractFootnotes] = useState(true);
  const [extractComments, setExtractComments] = useState(true);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  // Quick terminology form
  const [srcTerm, setSrcTerm] = useState("");
  const [tgtTerm, setTgtTerm] = useState("");
  const [termStatus, setTermStatus] = useState<"preferred" | "admitted" | "forbidden">("preferred");

  // Settings form
  const [editName, setEditName] = useState("");
  const [editClient, setEditClient] = useState("");
  const [editDomain, setEditDomain] = useState("general");
  const [editDesc, setEditDesc] = useState("");
  const [deleteConfirmName, setDeleteConfirmName] = useState("");
  const [downloadingKey, setDownloadingKey] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [detail, delivRes] = await Promise.all([
        api.getProject(projectId),
        api.listDeliveries(projectId),
      ]);
      setProject(detail);
      setDeliveries(delivRes.items);
      setEditName(detail.name);
      setEditClient(detail.client_name || "");
      setEditDomain(detail.domain || "general");
      setEditDesc(detail.description || "");
      if (detail.primary_termbase_id) {
        const c = await api.listConcepts(detail.primary_termbase_id);
        setConcepts(c.items);
      }
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load project workspace.");
    } finally {
      setLoading(false);
    }
  }, [projectId]);

  useEffect(() => {
    void load();
  }, [load]);

  const handleUploadFile = async (file: File) => {
    setBusyMessage(`Ingesting & validating '${file.name}'…`);
    setError(null);
    try {
      const doc = await api.uploadDocument(projectId, file, {
        translate_headers_footers: extractHeaders,
        translate_footnotes: extractFootnotes,
        translate_comments: extractComments,
      });
      await load();
      navigate(`/projects/${projectId}/documents/${doc.id}/editor`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Document upload failed.");
      await load();
    } finally {
      setBusyMessage(null);
    }
  };

  const handleGenerateSampleDocx = async () => {
    setBusyMessage("Generating & ingesting rich OOXML sample document…");
    setError(null);
    try {
      const doc = await api.ingestSampleDocx(projectId);
      await load();
      navigate(`/projects/${projectId}/documents/${doc.id}/editor`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Sample ingestion failed.");
    } finally {
      setBusyMessage(null);
    }
  };

  const handleDownloadResourceOrDelivery = async (
    key: string,
    downloadPath: string,
    fallbackFilename: string,
    expectedExtension: string
  ) => {
    setDownloadingKey(key);
    setError(null);
    try {
      await downloadAuthenticatedFile(downloadPath, {
        fallbackFilename,
        expectedExtension,
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : "File download failed.");
    } finally {
      setDownloadingKey(null);
    }
  };

  const handleAddTerm = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!project?.primary_termbase_id || !srcTerm.trim() || !tgtTerm.trim()) return;
    await api.addConcept(project.primary_termbase_id, {
      domain: project.domain || "general",
      definition: "",
      terms: [
        { locale: project.source_locale, term_text: srcTerm.trim(), status: "preferred" },
        { locale: project.target_locale, term_text: tgtTerm.trim(), status: termStatus },
      ],
    });
    setSrcTerm("");
    setTgtTerm("");
    await load();
  };

  if (loading && !project) {
    return <div className="page-container">Loading project workspace…</div>;
  }

  if (!project) {
    return (
      <div className="page-container">
        <div className="banner banner-error">{error || "Project not found."}</div>
      </div>
    );
  }

  const canManage = currentRole === "admin" || currentRole === "pm";
  const canAssign = currentRole === "admin" || currentRole === "pm" || currentRole === "reviewer";

  return (
    <div className="page-container">
      {/* Authoritative Project Header */}
      <div className="page-header">
        <div>
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <h1 className="page-title">{project.name}</h1>
            <span className="badge badge-blue">
              {project.source_locale} → {project.target_locale}
              {project.target_rtl ? " (RTL)" : ""}
            </span>
            {project.status === "archived" && <span className="badge badge-warning">Archived</span>}
          </div>
          <p className="page-subtitle">
            {project.client_name ? `Client: ${project.client_name} · ` : ""}
            Domain: {project.domain || "general"} · Active Documents:{" "}
            <strong>{project.active_documents_count}</strong> · Confirmed:{" "}
            <strong>
              {project.confirmed_segments} / {project.total_segments} segments ({project.completion_pct}%)
            </strong>
          </p>
        </div>

        <div style={{ display: "flex", gap: 8 }}>
          <button
            type="button"
            className="btn btn-secondary"
            onClick={handleGenerateSampleDocx}
            disabled={Boolean(busyMessage) || project.status === "archived"}
          >
            <FilePlus2 size={14} /> Generate Rich Sample DOCX
          </button>
          <button
            type="button"
            className="btn btn-primary"
            onClick={() => fileInputRef.current?.click()}
            disabled={Boolean(busyMessage) || project.status === "archived"}
          >
            <Upload size={14} /> Upload .docx
          </button>
          <input
            ref={fileInputRef}
            type="file"
            accept=".docx"
            style={{ display: "none" }}
            onChange={(e) => {
              const f = e.target.files?.[0];
              if (f) void handleUploadFile(f);
              e.target.value = "";
            }}
          />
        </div>
      </div>

      {busyMessage && <div className="banner banner-info">{busyMessage}</div>}
      {error && <div className="banner banner-error">{error}</div>}

      {/* Project Workspace Navigation Tabs */}
      <div className="tabs-bar" role="tablist">
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === "documents"}
          className={`tab-btn ${activeTab === "documents" ? "active" : ""}`}
          onClick={() => setActiveTab("documents")}
        >
          <FileText size={14} /> Documents ({project.active_documents_count})
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === "resources"}
          className={`tab-btn ${activeTab === "resources" ? "active" : ""}`}
          onClick={() => setActiveTab("resources")}
        >
          <BookOpen size={14} /> Linguistic Resources ({project.tm_entry_count} TM · {project.termbase_concept_count} Terms)
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === "deliveries"}
          className={`tab-btn ${activeTab === "deliveries" ? "active" : ""}`}
          onClick={() => setActiveTab("deliveries")}
        >
          <Download size={14} /> Deliveries & Exports ({deliveries.length})
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === "activity"}
          className={`tab-btn ${activeTab === "activity" ? "active" : ""}`}
          onClick={() => setActiveTab("activity")}
        >
          <History size={14} /> Audit History ({project.audit_events.length})
        </button>
        {canManage && (
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === "settings"}
            className={`tab-btn ${activeTab === "settings" ? "active" : ""}`}
            onClick={() => setActiveTab("settings")}
          >
            <Settings size={14} /> Project Settings
          </button>
        )}
      </div>

      {/* TAB 1: DOCUMENTS, INGESTION & VERSION LINEAGE */}
      {activeTab === "documents" && (
        <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
          {/* Drag-and-drop OOXML Upload Card */}
          <div
            className={`dropzone ${dragging ? "dragging" : ""}`}
            onDragOver={(e) => {
              e.preventDefault();
              setDragging(true);
            }}
            onDragLeave={() => setDragging(false)}
            onDrop={(e) => {
              e.preventDefault();
              setDragging(false);
              const f = e.dataTransfer.files?.[0];
              if (f) void handleUploadFile(f);
            }}
          >
            <div style={{ fontWeight: 600, marginBottom: 4 }}>
              Drop a Microsoft Word <code>.docx</code> file here to parse & segment, or re-upload an updated version to auto-leverage confirmed segments
            </div>
            <div style={{ fontSize: 12, color: "var(--text-secondary)", marginBottom: 10 }}>
              Full OOXML structural preservation: headings, tables, merged cells, lists, inline formatting tags, headers/footers, footnotes, and comments.{" "}
              <span>
                (v1 native format: <code>.docx</code> only; <code>.pptx</code>, <code>.xlsx</code>, <code>.idml</code>, and scanned PDF OCR require future format filters.)
              </span>
            </div>
            <div style={{ display: "inline-flex", gap: 14, flexWrap: "wrap", fontSize: 12 }}>
              <label style={{ display: "inline-flex", alignItems: "center", gap: 5 }}>
                <input
                  type="checkbox"
                  checked={extractHeaders}
                  onChange={(e) => setExtractHeaders(e.target.checked)}
                />
                Extract Headers & Footers
              </label>
              <label style={{ display: "inline-flex", alignItems: "center", gap: 5 }}>
                <input
                  type="checkbox"
                  checked={extractFootnotes}
                  onChange={(e) => setExtractFootnotes(e.target.checked)}
                />
                Extract Footnotes & Endnotes
              </label>
              <label style={{ display: "inline-flex", alignItems: "center", gap: 5 }}>
                <input
                  type="checkbox"
                  checked={extractComments}
                  onChange={(e) => setExtractComments(e.target.checked)}
                />
                Extract Document Comments
              </label>
            </div>
          </div>

          {/* Active Ready Documents Table (len === active_documents_count guaranteed!) */}
          <div className="card">
            <div className="card-header">
              <h2 className="card-title">Active Project Documents ({project.documents.length})</h2>
              <span style={{ fontSize: 12, color: "var(--text-secondary)" }}>
                Authoritative active source versions
              </span>
            </div>
            <div className="data-table-wrap">
              {project.documents.length === 0 ? (
                <div className="card-body" style={{ color: "var(--text-secondary)" }}>
                  No active documents in this project yet. Upload a <code>.docx</code> or click{" "}
                  <strong>Generate Rich Sample DOCX</strong> above.
                </div>
              ) : (
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Document</th>
                      <th>Workflow Stage</th>
                      <th>Assignments</th>
                      <th>Progress</th>
                      <th>QA Gate</th>
                      <th style={{ textAlign: "right" }}>Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {project.documents.map((doc) => (
                      <tr key={doc.id}>
                        <td>
                          <div style={{ display: "flex", alignItems: "center", gap: 6, fontWeight: 600 }}>
                            <FileText size={14} style={{ color: "var(--blue-600)" }} />
                            <span>{doc.filename}</span>
                            <span className="badge badge-blue">v{doc.version_number}</span>
                          </div>
                          <div style={{ fontSize: 11, color: "var(--text-secondary)", marginTop: 2 }}>
                            {doc.total_segments} segments · {doc.total_words} words · SHA-256{" "}
                            <code>{doc.source_sha256.slice(0, 10)}</code>
                          </div>
                        </td>
                        <td>
                          <select
                            aria-label={`Workflow stage for ${doc.filename}`}
                            className="select"
                            style={{ width: 148, height: 28, fontSize: 12 }}
                            value={doc.workflow_status}
                            onChange={async (e) => {
                              try {
                                await api.transitionDocumentWorkflow(doc.id, e.target.value);
                                await load();
                              } catch (err) {
                                setError(
                                  err instanceof Error ? err.message : "Workflow transition denied."
                                );
                              }
                            }}
                          >
                            <option value="in_translation">In Translation</option>
                            <option value="in_review">In Review</option>
                            <option value="qa_check">QA Verification</option>
                            <option value="approved">Approved</option>
                            <option value="delivered">Delivered</option>
                          </select>
                        </td>
                        <td style={{ fontSize: 11.5 }}>
                          {canAssign ? (
                            <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                              <select
                                aria-label={`Translator for ${doc.filename}`}
                                className="select"
                                style={{ height: 26, fontSize: 11.5, width: 175 }}
                                value={doc.assigned_translator_id || ""}
                                onChange={async (e) => {
                                  await api.updateDocumentAssignment(doc.id, {
                                    assigned_translator_id: e.target.value || "",
                                  });
                                  await load();
                                }}
                              >
                                <option value="">Translator: Unassigned</option>
                                {actors.map((a) => (
                                  <option key={a.id} value={a.id}>
                                    T: {a.display_name}
                                  </option>
                                ))}
                              </select>
                              <select
                                aria-label={`Reviewer for ${doc.filename}`}
                                className="select"
                                style={{ height: 26, fontSize: 11.5, width: 175 }}
                                value={doc.assigned_reviewer_id || ""}
                                onChange={async (e) => {
                                  await api.updateDocumentAssignment(doc.id, {
                                    assigned_reviewer_id: e.target.value || "",
                                  });
                                  await load();
                                }}
                              >
                                <option value="">Reviewer: Unassigned</option>
                                {actors
                                  .filter((a) => a.role !== "translator")
                                  .map((a) => (
                                    <option key={a.id} value={a.id}>
                                      R: {a.display_name}
                                    </option>
                                  ))}
                              </select>
                            </div>
                          ) : (
                            <>
                              <div>T: {doc.assigned_translator_name || "Unassigned"}</div>
                              <div>R: {doc.assigned_reviewer_name || "Unassigned"}</div>
                            </>
                          )}
                        </td>
                        <td style={{ minWidth: 135 }}>
                          <div style={{ fontSize: 11.5, marginBottom: 3 }}>
                            {doc.completion_pct}% ({doc.confirmed_words}/{doc.total_words} words)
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
                            <span className="badge badge-success">
                              <CheckCircle2 size={11} /> Clean
                            </span>
                          )}
                        </td>
                        <td style={{ textAlign: "right" }}>
                          <div style={{ display: "inline-flex", gap: 6 }}>
                            <button
                              type="button"
                              className="btn btn-xs"
                              onClick={() =>
                                navigate(`/projects/${project.id}/documents/${doc.id}/preview`)
                              }
                            >
                              <Eye size={12} /> Preview
                            </button>
                            <button
                              type="button"
                              className="btn btn-primary btn-xs"
                              onClick={() =>
                                navigate(`/projects/${project.id}/documents/${doc.id}/editor`)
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

          {/* Explicit Superseded Version History (DEF-002 transparency) */}
          {project.version_history.length > 0 && (
            <div className="card">
              <div className="card-header">
                <h2 className="card-title">
                  Superseded Source Versions ({project.version_history.length})
                </h2>
                <span style={{ fontSize: 11.5, color: "var(--text-secondary)" }}>
                  Historical versions excluded from active totals to prevent double-counting
                </span>
              </div>
              <div className="data-table-wrap">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Filename</th>
                      <th>Version</th>
                      <th>Segments</th>
                      <th>SHA-256</th>
                      <th style={{ textAlign: "right" }}>Inspect</th>
                    </tr>
                  </thead>
                  <tbody>
                    {project.version_history.map((vh) => (
                      <tr key={vh.id}>
                        <td>{vh.filename}</td>
                        <td>
                          <span className="badge">v{vh.version_number} (Superseded)</span>
                        </td>
                        <td>{vh.total_segments}</td>
                        <td>
                          <code>{vh.source_sha256.slice(0, 12)}</code>
                        </td>
                        <td style={{ textAlign: "right" }}>
                          <button
                            type="button"
                            className="btn btn-xs"
                            onClick={() =>
                              navigate(`/projects/${project.id}/documents/${vh.id}/preview`)
                            }
                          >
                            <Eye size={12} /> View Snapshot
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {/* Ingestion & Reconstruction Job Diagnostics */}
          {project.recent_jobs.length > 0 && (
            <div className="card">
              <div className="card-header">
                <h2 className="card-title">Processing & Ingestion Pipeline Jobs</h2>
              </div>
              <div className="data-table-wrap">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Type</th>
                      <th>Stage</th>
                      <th>State</th>
                      <th>Diagnostic Summary</th>
                    </tr>
                  </thead>
                  <tbody>
                    {project.recent_jobs.slice(0, 8).map((job) => (
                      <tr key={job.id}>
                        <td style={{ textTransform: "uppercase", fontWeight: 600 }}>{job.job_type}</td>
                        <td>
                          <code>{job.current_stage}</code>
                        </td>
                        <td>
                          <span
                            className={
                              job.state === "succeeded" ? "badge badge-success" : "badge badge-danger"
                            }
                          >
                            {job.state}
                          </span>
                        </td>
                        <td>
                          {job.error_code ? <code>[{job.error_code}] </code> : null}
                          {job.user_message}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>
      )}

      {/* TAB 2: LINGUISTIC RESOURCES */}
      {activeTab === "resources" && (
        <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 16 }}>
          <div className="card">
            <div className="card-header">
              <h2 className="card-title" style={{ display: "flex", alignItems: "center", gap: 6 }}>
                <Database size={15} /> Linked Translation Memory
              </h2>
              {project.primary_tm_id && (
                <button
                  type="button"
                  className="btn btn-xs"
                  onClick={() => navigate(`/resources/tm?tmId=${project.primary_tm_id}`)}
                >
                  Open TM Studio
                </button>
              )}
            </div>
            <div className="card-body">
              <p style={{ marginTop: 0 }}>
                <strong>{project.tm_entry_count}</strong> translation unit(s) indexed for exact (100%), context (101%), fuzzy, and FTS5 concordance lookup.
              </p>
              {project.primary_tm_id && (() => {
                const linkedTmId = project.primary_tm_id;
                return (
                  <button
                    type="button"
                    data-testid="project-export-tmx-btn"
                    className="btn btn-xs"
                    disabled={downloadingKey === `tmx:${linkedTmId}`}
                    onClick={() =>
                      void handleDownloadResourceOrDelivery(
                        `tmx:${linkedTmId}`,
                        `/api/v1/tms/${linkedTmId}/export-tmx`,
                        `${linkedTmId.slice(0, 8)}_memory.tmx`,
                        ".tmx"
                      )
                    }
                  >
                    <Download size={12} /> Export TMX 1.4b
                  </button>
                );
              })()}
            </div>
          </div>

          <div className="card">
            <div className="card-header">
              <h2 className="card-title" style={{ display: "flex", alignItems: "center", gap: 6 }}>
                <BookOpen size={15} /> Project Termbase ({concepts.length} concepts)
              </h2>
              {project.primary_termbase_id && (
                <button
                  type="button"
                  className="btn btn-xs"
                  onClick={() =>
                    navigate(`/resources/termbases?tbId=${project.primary_termbase_id}`)
                  }
                >
                  Open Termbase Studio
                </button>
              )}
            </div>
            <div className="card-body">
              <form
                onSubmit={handleAddTerm}
                style={{ display: "grid", gridTemplateColumns: "1fr 1fr auto auto", gap: 8, marginBottom: 12 }}
              >
                <input
                  className="input"
                  placeholder={`Source (${project.source_locale})`}
                  value={srcTerm}
                  onChange={(e) => setSrcTerm(e.target.value)}
                  required
                />
                <input
                  className="input"
                  placeholder={`Target (${project.target_locale})`}
                  value={tgtTerm}
                  onChange={(e) => setTgtTerm(e.target.value)}
                  required
                />
                <select
                  className="select"
                  value={termStatus}
                  onChange={(e) =>
                    setTermStatus(e.target.value as "preferred" | "admitted" | "forbidden")
                  }
                >
                  <option value="preferred">Preferred</option>
                  <option value="admitted">Admitted</option>
                  <option value="forbidden">Forbidden</option>
                </select>
                <button type="submit" className="btn btn-primary">
                  Add Term
                </button>
              </form>

              {concepts.slice(0, 8).map((c) => (
                <div
                  key={c.id}
                  style={{
                    padding: "6px 0",
                    borderBottom: "1px solid var(--border)",
                    display: "flex",
                    justifyContent: "space-between",
                    fontSize: 12.5,
                  }}
                >
                  <div>
                    {c.terms.map((t) => (
                      <span key={t.id} style={{ marginRight: 10 }}>
                        <strong>{t.term_text}</strong>{" "}
                        <span
                          className={
                            t.status === "forbidden" ? "badge badge-danger" : "badge badge-success"
                          }
                        >
                          {t.locale} · {t.status}
                        </span>
                      </span>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      {/* TAB 3: DELIVERIES & EXPORTS LEDGER */}
      {activeTab === "deliveries" && (
        <div className="card">
          <div className="card-header">
            <h2 className="card-title">Verified Export & Delivery Packages</h2>
            <span style={{ fontSize: 12, color: "var(--text-secondary)" }}>
              Distinguishes native reconstructed <code>.docx</code> deliverables from OASIS XLIFF 1.2 interchange packages
            </span>
          </div>
          <div className="data-table-wrap">
            {deliveries.length === 0 ? (
              <div className="card-body" style={{ color: "var(--text-secondary)" }}>
                No exports generated yet. Export a document from the CAT Editor or Document Preview to record a verified delivery package.
              </div>
            ) : (
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Deliverable Filename</th>
                    <th>Format</th>
                    <th>QA Gate at Export</th>
                    <th>SHA-256 Checksum</th>
                    <th>Exported By</th>
                    <th style={{ textAlign: "right" }}>Download</th>
                  </tr>
                </thead>
                <tbody>
                  {deliveries.map((d) => (
                    <tr key={d.id}>
                      <td style={{ fontWeight: 600 }}>{d.filename}</td>
                      <td>
                        <span
                          className={
                            d.export_format === "docx" ? "badge badge-blue" : "badge"
                          }
                        >
                          <FileSpreadsheet size={11} />{" "}
                          {d.export_format === "docx"
                            ? "Native Word (.docx)"
                            : "XLIFF 1.2 (.xlf)"}
                        </span>
                      </td>
                      <td>
                        {d.qa_errors_count} errors · {d.qa_warnings_count} warnings
                      </td>
                      <td>
                        <code>{d.sha256.slice(0, 14)}</code>
                      </td>
                      <td>{d.exported_by_name}</td>
                      <td style={{ textAlign: "right" }}>
                        <button
                          type="button"
                          className="btn btn-primary btn-xs"
                          disabled={downloadingKey === `delivery:${d.id}`}
                          onClick={() =>
                            void handleDownloadResourceOrDelivery(
                              `delivery:${d.id}`,
                              d.download_url,
                              d.filename,
                              d.export_format === "docx" ? ".docx" : ".xlf"
                            )
                          }
                        >
                          <Download size={12} /> Download
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </div>
      )}

      {/* TAB 4: PROJECT AUDIT TRAIL */}
      {activeTab === "activity" && (
        <div className="card">
          <div className="card-header">
            <h2 className="card-title">Immutable Project Audit Log</h2>
          </div>
          <div className="data-table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Action</th>
                  <th>Summary</th>
                  <th>Timestamp</th>
                </tr>
              </thead>
              <tbody>
                {project.audit_events.map((ev) => (
                  <tr key={ev.id}>
                    <td>
                      <code>{ev.action}</code>
                    </td>
                    <td>{ev.summary}</td>
                    <td style={{ color: "var(--text-secondary)" }}>
                      {ev.created_at ? new Date(ev.created_at).toLocaleString() : "—"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* TAB 5: PROJECT SETTINGS, ARCHIVAL & CONTROLLED RETENTION */}
      {activeTab === "settings" && canManage && (
        <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 16 }}>
          <div className="card">
            <div className="card-header">
              <h2 className="card-title">Project Metadata & Scope</h2>
            </div>
            <form
              className="card-body"
              onSubmit={async (e) => {
                e.preventDefault();
                await api.updateProject(project.id, {
                  name: editName,
                  client_name: editClient,
                  domain: editDomain,
                  description: editDesc,
                });
                await load();
              }}
            >
              <div style={{ marginBottom: 10 }}>
                <label className="field-label">Project Name</label>
                <input
                  className="input"
                  value={editName}
                  onChange={(e) => setEditName(e.target.value)}
                  required
                />
              </div>
              <div style={{ marginBottom: 10 }}>
                <label className="field-label">Client Name</label>
                <input
                  className="input"
                  value={editClient}
                  onChange={(e) => setEditClient(e.target.value)}
                />
              </div>
              <div style={{ marginBottom: 10 }}>
                <label className="field-label">Domain</label>
                <input
                  className="input"
                  value={editDomain}
                  onChange={(e) => setEditDomain(e.target.value)}
                />
              </div>
              <div style={{ marginBottom: 12 }}>
                <label className="field-label">Scope & Instructions</label>
                <textarea
                  className="textarea"
                  rows={3}
                  value={editDesc}
                  onChange={(e) => setEditDesc(e.target.value)}
                />
              </div>
              <button type="submit" className="btn btn-primary">
                Save Project Settings
              </button>
            </form>
          </div>

          <div className="card">
            <div className="card-header">
              <h2 className="card-title">Retention, Archive & Controlled Deletion</h2>
            </div>
            <div className="card-body" style={{ display: "flex", flexDirection: "column", gap: 14 }}>
              <div>
                <div style={{ fontWeight: 600, marginBottom: 4 }}>Archive / Restore Project</div>
                <p style={{ margin: "0 0 8px", fontSize: 12, color: "var(--text-secondary)" }}>
                  Archiving removes the project from active translation queues while preserving 100% of segments, revisions, TM entries, and SHA-256 artifacts.
                </p>
                {project.status !== "archived" ? (
                  <button
                    type="button"
                    className="btn"
                    onClick={async () => {
                      await api.archiveProject(project.id);
                      await load();
                    }}
                  >
                    <Archive size={14} /> Archive Project
                  </button>
                ) : (
                  <button
                    type="button"
                    className="btn btn-secondary"
                    onClick={async () => {
                      await api.restoreProject(project.id);
                      await load();
                    }}
                  >
                    <ArchiveRestore size={14} /> Restore Project to Active Workspace
                  </button>
                )}
              </div>

              {currentRole === "admin" && (
                <div style={{ borderTop: "1px solid var(--border)", paddingTop: 12 }}>
                  <div style={{ fontWeight: 600, color: "var(--danger)", marginBottom: 4 }}>
                    Permanent Deletion (Administrator Only)
                  </div>
                  <p style={{ margin: "0 0 8px", fontSize: 12, color: "var(--text-secondary)" }}>
                    Project must be archived first. Type <code>{project.name}</code> below to permanently delete project documents and segment records.
                  </p>
                  <div style={{ display: "flex", gap: 8 }}>
                    <input
                      className="input"
                      placeholder={project.name}
                      value={deleteConfirmName}
                      onChange={(e) => setDeleteConfirmName(e.target.value)}
                    />
                    <button
                      type="button"
                      className="btn btn-danger"
                      disabled={project.status !== "archived" || deleteConfirmName !== project.name}
                      onClick={async () => {
                        await api.deleteProject(project.id, deleteConfirmName);
                        navigate("/projects");
                      }}
                    >
                      <Trash2 size={14} /> Delete
                    </button>
                  </div>
                </div>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
