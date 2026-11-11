import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  Archive,
  ArchiveRestore,
  BarChart3,
  BookOpen,
  CheckCircle2,
  Database,
  Download,
  Eye,
  FilePlus2,
  FileSpreadsheet,
  FileText,
  GitBranch,
  History,
  Package,
  Plus,
  Search,
  Send,
  Settings,
  ShieldCheck,
  Sparkles,
  Trash2,
  Upload,
  Users,
  X,
} from "lucide-react";
import { api, downloadAuthenticatedFile } from "../api/client";
import { useRouter } from "../router";
import {
  CreateDeliveryPackageModal,
  deliveryStatusBadgeClass,
  DocumentLifecycleModal,
  formatDeliveryStatusLabel,
  formatLifecycleStageLabel,
} from "./DeliveryAndHandoverViews";
import {
  SUPPORTED_SOURCE_ACCEPT,
  formatExportFormatLabel,
  isOrgAdminRole,
  isOrgManagerRole,
  resolveFormatExtension,
} from "../types/cat";
import type {
  ActorSummary,
  DeliveryPackageDto,
  DocumentLeverageAnalysis,
  ExportDeliveryItem,
  PdfExtractionMode,
  ProjectClientAccessResponse,
  ProjectDetail,
  ProjectSummary,
  ProjectTermbaseBindingDto,
  ProjectTmBindingDto,
  QaProfileSettings,
  QaRuleSeveritySetting,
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

  const canManageProjects = isOrgManagerRole(currentRole);

  return (
    <div className="page-container">
      <div className="page-header">
        <div>
          <h1 className="page-title">Projects Portfolio</h1>
          <p className="page-subtitle">
            {canManageProjects
              ? "Manage localization projects, language pairs, linguistic resource bindings, assignments, and retention lifecycle."
              : "View assigned localization projects, open CAT workspaces, and track translation and review progress."}
          </p>
        </div>
        {canManageProjects && (
          <button type="button" className="btn btn-primary" onClick={() => setCreateOpen(true)}>
            <Plus size={14} /> Create Project
          </button>
        )}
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
      {canManageProjects && createOpen && (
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
                    {actors
                      .filter((a) => a.role !== "client")
                      .map((a) => (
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
                      .filter((a) => a.role !== "translator" && a.role !== "client")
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
  const [pdfExtractionMode, setPdfExtractionMode] = useState<PdfExtractionMode>("auto");
  const [pdfOcrLanguages, setPdfOcrLanguages] = useState<string>("");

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

  // Release 2: Multi-Resource Cascade & Configurable QA Profile state
  const [orgTms, setOrgTms] = useState<TmResource[]>([]);
  const [orgTbs, setOrgTbs] = useState<TermbaseResource[]>([]);
  const [tmBindingsDraft, setTmBindingsDraft] = useState<ProjectTmBindingDto[]>([]);
  const [tbBindingsDraft, setTbBindingsDraft] = useState<ProjectTermbaseBindingDto[]>([]);
  const [selectedAddTmId, setSelectedAddTmId] = useState("");
  const [selectedAddTbId, setSelectedAddTbId] = useState("");
  const [qaProfileDraft, setQaProfileDraft] = useState<QaProfileSettings>({
    preset: "standard",
    numbers_severity: "warning",
    forbidden_terms_severity: "error",
    preferred_terms_severity: "warning",
    urls_emails_severity: "warning",
    repeated_words_severity: "warning",
    brackets_severity: "warning",
    whitespace_severity: "warning",
    punctuation_severity: "warning",
    unchanged_source_severity: "warning",
    inconsistency_severity: "warning",
    length_expansion_severity: "warning",
    max_length_expansion_pct: 250,
  });

  // Document Leverage Analysis & Pre-Translation modal state
  const [analysisModalDocId, setAnalysisModalDocId] = useState<string | null>(null);
  const [analysisData, setAnalysisData] = useState<DocumentLeverageAnalysis | null>(null);
  const [analysisLoading, setAnalysisLoading] = useState(false);
  const [pretransMinScore, setPretransMinScore] = useState(100);
  const [pretransConfirmExact, setPretransConfirmExact] = useState(true);
  const [pretransBusy, setPretransBusy] = useState(false);

  // Release 2 Increment 3: Lazy-loaded Delivery Packages, Client Access & Document Lifecycle
  const [deliveryPackages, setDeliveryPackages] = useState<DeliveryPackageDto[]>([]);
  const [clientAccess, setClientAccess] = useState<ProjectClientAccessResponse | null>(null);
  const [showCreatePkgModal, setShowCreatePkgModal] = useState(false);
  const [lifecycleModalDocId, setLifecycleModalDocId] = useState<string | null>(null);
  const [selectedClientUserId, setSelectedClientUserId] = useState("");
  const [selectedClientCanAck, setSelectedClientCanAck] = useState(true);

  const loadDeliveryGovernance = useCallback(async () => {
    if (!isOrgManagerRole(currentRole)) {
      return;
    }
    const pkgRes = await api
      .listDeliveryPackages({ project_id: projectId })
      .catch(() => null);
    if (pkgRes && Array.isArray(pkgRes.items)) {
      setDeliveryPackages(pkgRes.items);
    }
    const accessRes = await api.getProjectClientAccess(projectId).catch(() => null);
    if (accessRes && Array.isArray(accessRes.memberships)) {
      setClientAccess(accessRes);
    }
  }, [projectId, currentRole]);

  useEffect(() => {
    if (activeTab === "deliveries") {
      void loadDeliveryGovernance();
    }
  }, [activeTab, loadDeliveryGovernance]);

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
      if (detail.resource_bindings) {
        setTmBindingsDraft(detail.resource_bindings.tm_bindings);
        setTbBindingsDraft(detail.resource_bindings.termbase_bindings);
      }
      if (detail.qa_settings) {
        setQaProfileDraft((prev) => ({
          ...prev,
          ...(detail.qa_settings as QaProfileSettings),
        }));
      }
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
    if (activeTab !== "resources" || !isOrgManagerRole(currentRole)) {
      return;
    }
    void Promise.all([
      api.listTms().catch(() => ({ items: [] as TmResource[] })),
      api.listTermbases().catch(() => ({ items: [] as TermbaseResource[] })),
    ]).then(([allTms, allTbs]) => {
      setOrgTms(allTms.items);
      setOrgTbs(allTbs.items);
    });
  }, [activeTab, currentRole]);

  useEffect(() => {
    void load();
  }, [load]);

  const handleUploadFile = async (file: File) => {
    setBusyMessage(`Ingesting & validating '${file.name}'…`);
    setError(null);
    try {
      const isPdf = file.name.toLowerCase().endsWith(".pdf");
      const doc = await api.uploadDocument(projectId, file, {
        translate_headers_footers: extractHeaders,
        translate_footnotes: extractFootnotes,
        translate_comments: extractComments,
        pdf_extraction_mode: isPdf ? pdfExtractionMode : undefined,
        ocr_languages:
          isPdf && pdfOcrLanguages.trim()
            ? pdfOcrLanguages
                .split(",")
                .map((s) => s.trim().toLowerCase())
                .filter(Boolean)
            : undefined,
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
    await api.quickAddProjectTerm(project.id, {
      termbase_id: project.primary_termbase_id,
      source_term: srcTerm.trim(),
      target_term: tgtTerm.trim(),
      target_status: termStatus,
      domain: project.domain || "general",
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

  const canManage = isOrgManagerRole(currentRole);
  const canAssign = canManage;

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

        {canManage && (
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
              <Upload size={14} /> Upload Document
            </button>
            <input
              ref={fileInputRef}
              type="file"
              accept={SUPPORTED_SOURCE_ACCEPT}
              style={{ display: "none" }}
              onChange={(e) => {
                const f = e.target.files?.[0];
                if (f) void handleUploadFile(f);
                e.target.value = "";
              }}
            />
          </div>
        )}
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
        {canManage && (
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === "activity"}
            className={`tab-btn ${activeTab === "activity" ? "active" : ""}`}
            onClick={() => setActiveTab("activity")}
          >
            <History size={14} /> Audit History ({project.audit_events.length})
          </button>
        )}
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
          {/* Drag-and-drop OOXML Upload Card (Managers only) */}
          {canManage && (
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
                Drop a source document (<code>.docx</code>, <code>.xlsx</code>, <code>.pptx</code>, <code>.html</code>, <code>.xml</code>, <code>.md</code>, <code>.json</code>, or <code>.pdf</code>) here to parse &amp; segment, or re-upload an updated version to auto-leverage confirmed segments
              </div>
              <div style={{ fontSize: 12, color: "var(--text-secondary)", marginBottom: 10 }}>
                Lossless multi-format preservation (OOXML, HTML5, XML, Markdown, JSON) plus Tiered PDF Extraction (Native embedded text, isolated OCR, or per-page Hybrid) delivering an editable Reflowed Translated-DOCX while keeping the source PDF immutable.
              </div>
              <div style={{ display: "inline-flex", gap: 14, flexWrap: "wrap", fontSize: 12, alignItems: "center" }}>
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
                <label style={{ display: "inline-flex", alignItems: "center", gap: 5 }}>
                  <span>PDF Tier:</span>
                  <select
                    aria-label="PDF extraction tier"
                    data-testid="upload-pdf-extraction-mode"
                    className="select"
                    style={{ height: 26, fontSize: 11.5, width: 175 }}
                    value={pdfExtractionMode}
                    onChange={(e) => setPdfExtractionMode(e.target.value as PdfExtractionMode)}
                  >
                    <option value="auto">Auto (Native → OCR Hybrid)</option>
                    <option value="native">Tier 1: Native Text Only</option>
                    <option value="hybrid">Tier 3: Hybrid Per-Page</option>
                    <option value="ocr">Tier 2: Force Isolated OCR</option>
                  </select>
                </label>
                <label style={{ display: "inline-flex", alignItems: "center", gap: 5 }}>
                  <span>OCR Langs:</span>
                  <input
                    aria-label="OCR language packs"
                    data-testid="upload-pdf-ocr-languages"
                    className="input"
                    style={{ height: 26, fontSize: 11.5, width: 125 }}
                    placeholder="auto (eng,fas,pus)"
                    value={pdfOcrLanguages}
                    onChange={(e) => setPdfOcrLanguages(e.target.value)}
                  />
                </label>
              </div>
            </div>
          )}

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
                  No active documents in this project yet. Upload a supported source file (<code>.docx</code>, <code>.xlsx</code>, <code>.pptx</code>, <code>.html</code>, <code>.xml</code>, <code>.md</code>, <code>.json</code>, <code>.pdf</code>) or click{" "}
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
                          <div style={{ display: "flex", alignItems: "center", gap: 6, fontWeight: 600, flexWrap: "wrap" }}>
                            <FileText size={14} style={{ color: "var(--blue-600)" }} />
                            <span>{doc.filename}</span>
                            {doc.format && (
                              <span className="badge" style={{ textTransform: "uppercase" }}>
                                {doc.format}
                              </span>
                            )}
                            {doc.pdf_meta && (
                              <span
                                className={
                                  doc.pdf_meta.overall_provenance === "ocr" ||
                                  doc.pdf_meta.overall_provenance === "hybrid"
                                    ? "badge badge-warning"
                                    : "badge badge-success"
                                }
                                data-testid={`doc-pdf-provenance-${doc.id}`}
                                title="PDF extraction provenance and deliverable tier"
                              >
                                {doc.pdf_meta.page_count}p ·{" "}
                                {String(doc.pdf_meta.overall_provenance).toUpperCase()}
                                {doc.pdf_meta.ocr_confidence_mean != null
                                  ? ` (${Math.round(doc.pdf_meta.ocr_confidence_mean)}% OCR)`
                                  : ""}{" "}
                                → DOCX
                              </span>
                            )}
                            <span className="badge badge-blue">v{doc.version_number}</span>
                          </div>
                          <div style={{ fontSize: 11, color: "var(--text-secondary)", marginTop: 2 }}>
                            {doc.total_segments} segments · {doc.total_words} words · SHA-256{" "}
                            <code>{(doc.source_sha256 || "").slice(0, 10)}</code>
                          </div>
                        </td>
                        <td>
                          <select
                            aria-label={`Workflow stage for ${doc.filename}`}
                            className="select"
                            style={{ width: 148, height: 28, fontSize: 12 }}
                            value={doc.workflow_status}
                            disabled={
                              doc.workflow_status === "delivered" ||
                              doc.workflow_status === "acknowledged"
                            }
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
                            {doc.workflow_status === "delivered" && (
                              <option value="delivered">Delivered</option>
                            )}
                            {doc.workflow_status === "acknowledged" && (
                              <option value="acknowledged">Acknowledged</option>
                            )}
                          </select>
                          {doc.lifecycle && (
                            <div style={{ fontSize: 10.5, color: "var(--text-secondary)", marginTop: 3 }}>
                              {formatLifecycleStageLabel(doc.lifecycle.stage)}
                              {doc.lifecycle.approved_revision_no > 0
                                ? ` · Rev r${doc.lifecycle.approved_revision_no}`
                                : ""}
                            </div>
                          )}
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
                                {actors
                                  .filter((a) => a.role !== "client")
                                  .map((a) => (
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
                                  .filter((a) => a.role !== "translator" && a.role !== "client")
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
                          <div style={{ display: "inline-flex", gap: 6, flexWrap: "wrap", justifyContent: "flex-end" }}>
                            <button
                              type="button"
                              data-testid={`lifecycle-doc-btn-${doc.id}`}
                              className="btn btn-xs"
                              onClick={() => setLifecycleModalDocId(doc.id)}
                              title="Inspect document lifecycle, revision watermarks & delivery lineage"
                            >
                              <GitBranch size={12} /> Lifecycle
                            </button>
                            <button
                              type="button"
                              data-testid={`analyze-doc-btn-${doc.id}`}
                              className="btn btn-xs"
                              onClick={async () => {
                                setAnalysisModalDocId(doc.id);
                                setAnalysisLoading(true);
                                try {
                                  const res = await api.analyzeDocumentLeverage(doc.id);
                                  setAnalysisData(res);
                                } catch (err) {
                                  setError(err instanceof Error ? err.message : "Analysis failed.");
                                  setAnalysisModalDocId(null);
                                } finally {
                                  setAnalysisLoading(false);
                                }
                              }}
                              title="Analyze TM match-band leverage & run batch pre-translation"
                            >
                              <BarChart3 size={12} /> Analyze
                            </button>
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
          {(project.version_history || []).length > 0 && (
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
          {(project.recent_jobs || []).length > 0 && (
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

      {/* TAB 2: LINGUISTIC RESOURCES (MULTI-TM & MULTI-TERMBASE CASCADE) */}
      {activeTab === "resources" && (
        <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 16 }}>
          <div className="card">
            <div className="card-header">
              <h2 className="card-title" style={{ display: "flex", alignItems: "center", gap: 6 }}>
                <Database size={15} /> Translation Memory Cascade ({tmBindingsDraft.length})
              </h2>
              <div style={{ display: "inline-flex", gap: 6 }}>
                {canManage && project.primary_tm_id && (() => {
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
            </div>
            <div className="card-body">
              <p style={{ marginTop: 0, fontSize: 12.5, color: "var(--text-secondary)" }}>
                <strong>{project.tm_entry_count}</strong> translation unit(s) indexed across bound TMs. Attach reference TMs with optional score penalties (<code>0–30%</code>) for cascade lookup and batch pre-translation.
              </p>

              {tmBindingsDraft.length === 0 ? (
                <div style={{ fontSize: 12, color: "var(--text-secondary)", marginBottom: 10 }}>
                  No Translation Memories bound to this project.
                </div>
              ) : (
                <table className="data-table" style={{ marginBottom: 10 }}>
                  <thead>
                    <tr>
                      <th>#</th>
                      <th>Translation Memory</th>
                      <th>Writable</th>
                      <th>Penalty</th>
                      <th />
                    </tr>
                  </thead>
                  <tbody>
                    {tmBindingsDraft.map((b, idx) => (
                      <tr key={b.tm_id}>
                        <td>{idx + 1}</td>
                        <td>
                          <div style={{ fontWeight: 600 }}>{b.name}</div>
                          <div style={{ fontSize: 11, color: "var(--text-secondary)" }}>
                            {b.entry_count} entries · {b.source_locale} → {b.target_locale}
                          </div>
                        </td>
                        <td>
                          <input
                            type="checkbox"
                            aria-label={`Writable TM ${b.name}`}
                            checked={b.is_writable}
                            disabled={!canManage || b.tm_allows_writes === false}
                            onChange={(e) =>
                              setTmBindingsDraft((prev) =>
                                prev.map((item) =>
                                  item.tm_id === b.tm_id
                                    ? { ...item, is_writable: e.target.checked }
                                    : item
                                )
                              )
                            }
                          />
                        </td>
                        <td>
                          <input
                            type="number"
                            aria-label={`Penalty for ${b.name}`}
                            className="input"
                            style={{ width: 64, height: 26, fontSize: 12 }}
                            min={0}
                            max={30}
                            disabled={!canManage}
                            value={b.penalty}
                            onChange={(e) =>
                              setTmBindingsDraft((prev) =>
                                prev.map((item) =>
                                  item.tm_id === b.tm_id
                                    ? {
                                        ...item,
                                        penalty: Math.max(0, Math.min(30, Number(e.target.value) || 0)),
                                      }
                                    : item
                                )
                              )
                            }
                          />
                        </td>
                        <td style={{ textAlign: "right" }}>
                          {canManage && (
                            <button
                              type="button"
                              className="btn btn-xs"
                              onClick={() =>
                                setTmBindingsDraft((prev) =>
                                  prev.filter((item) => item.tm_id !== b.tm_id)
                                )
                              }
                            >
                              <X size={11} />
                            </button>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}

              {canManage && (
                <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
                  <select
                    aria-label="Attach reference TM"
                    className="select"
                    style={{ flex: 1, minWidth: 180 }}
                    value={selectedAddTmId}
                    onChange={(e) => setSelectedAddTmId(e.target.value)}
                  >
                    <option value="">Attach additional TM to cascade…</option>
                    {orgTms
                      .filter((tm) => !tmBindingsDraft.some((b) => b.tm_id === tm.id))
                      .map((tm) => (
                        <option key={tm.id} value={tm.id}>
                          {tm.name} ({tm.source_locale} → {tm.target_locale})
                        </option>
                      ))}
                  </select>
                  <button
                    type="button"
                    className="btn btn-xs"
                    disabled={!selectedAddTmId}
                    onClick={() => {
                      const found = orgTms.find((t) => t.id === selectedAddTmId);
                      if (!found) return;
                      setTmBindingsDraft((prev) => [
                        ...prev,
                        {
                          tm_id: found.id,
                          name: found.name,
                          source_locale: found.source_locale,
                          target_locale: found.target_locale,
                          priority: prev.length + 1,
                          is_writable: false,
                          tm_allows_writes: found.is_writable,
                          penalty: prev.length === 0 ? 0 : 2,
                          entry_count: found.entry_count,
                        },
                      ]);
                      setSelectedAddTmId("");
                    }}
                  >
                    <Plus size={12} /> Attach TM
                  </button>
                  <button
                    type="button"
                    data-testid="save-tm-cascade-btn"
                    className="btn btn-primary btn-xs"
                    onClick={async () => {
                      try {
                        await api.updateProjectResources(project.id, {
                          tm_bindings: tmBindingsDraft.map((b, i) => ({
                            tm_id: b.tm_id,
                            priority: i + 1,
                            is_writable: b.is_writable,
                            penalty: b.penalty,
                          })),
                          termbase_bindings: tbBindingsDraft.map((tb, i) => ({
                            termbase_id: tb.termbase_id,
                            priority: i + 1,
                          })),
                        });
                        await load();
                      } catch (err) {
                        setError(err instanceof Error ? err.message : "Failed to save cascade.");
                      }
                    }}
                  >
                    Save Cascade
                  </button>
                </div>
              )}
            </div>
          </div>

          <div className="card">
            <div className="card-header">
              <h2 className="card-title" style={{ display: "flex", alignItems: "center", gap: 6 }}>
                <BookOpen size={15} /> Project Termbase Cascade ({project.termbase_concept_count} concepts)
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
              {tbBindingsDraft.length > 0 && (
                <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginBottom: 10 }}>
                  {tbBindingsDraft.map((tb, idx) => (
                    <span key={tb.termbase_id} className="badge badge-blue" style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
                      #{idx + 1} {tb.name} ({tb.concept_count})
                      {canManage && tbBindingsDraft.length > 1 && (
                        <button
                          type="button"
                          style={{ border: "none", background: "none", cursor: "pointer", padding: 0, color: "inherit" }}
                          onClick={() =>
                            setTbBindingsDraft((prev) =>
                              prev.filter((x) => x.termbase_id !== tb.termbase_id)
                            )
                          }
                        >
                          ×
                        </button>
                      )}
                    </span>
                  ))}
                </div>
              )}

              {canManage && (
                <div style={{ display: "flex", gap: 6, marginBottom: 12 }}>
                  <select
                    aria-label="Attach secondary termbase"
                    className="select"
                    value={selectedAddTbId}
                    onChange={(e) => setSelectedAddTbId(e.target.value)}
                  >
                    <option value="">Attach secondary Termbase…</option>
                    {orgTbs
                      .filter((tb) => !tbBindingsDraft.some((b) => b.termbase_id === tb.id))
                      .map((tb) => (
                        <option key={tb.id} value={tb.id}>
                          {tb.name} ({tb.concept_count} concepts)
                        </option>
                      ))}
                  </select>
                  <button
                    type="button"
                    className="btn btn-xs"
                    disabled={!selectedAddTbId}
                    onClick={async () => {
                      const found = orgTbs.find((t) => t.id === selectedAddTbId);
                      if (!found) return;
                      const nextList = [
                        ...tbBindingsDraft,
                        {
                          termbase_id: found.id,
                          name: found.name,
                          priority: tbBindingsDraft.length + 1,
                          concept_count: found.concept_count,
                        },
                      ];
                      setTbBindingsDraft(nextList);
                      setSelectedAddTbId("");
                      await api.updateProjectResources(project.id, {
                        termbase_bindings: nextList.map((b, i) => ({
                          termbase_id: b.termbase_id,
                          priority: i + 1,
                        })),
                      });
                      await load();
                    }}
                  >
                    <Plus size={12} /> Attach
                  </button>
                </div>
              )}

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
        <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
          {/* Controlled Client Delivery Packages */}
          <div className="card">
            <div className="card-header" style={{ flexWrap: "wrap", gap: 8 }}>
              <div>
                <h2 className="card-title" style={{ display: "flex", alignItems: "center", gap: 6 }}>
                  <Package size={15} /> Controlled Client Delivery Packages ({deliveryPackages.length})
                </h2>
                <span style={{ fontSize: 12, color: "var(--text-secondary)" }}>
                  Governed single &amp; bulk handover packages with SHA-256 manifests and exact approved-revision
                  traceability
                </span>
              </div>
              <div style={{ display: "flex", gap: 6 }}>
                <button
                  type="button"
                  className="btn btn-xs"
                  onClick={() => navigate("/deliveries")}
                >
                  Open Delivery Console
                </button>
                {canManage && (
                  <button
                    type="button"
                    className="btn btn-primary btn-xs"
                    onClick={() => setShowCreatePkgModal(true)}
                  >
                    <Plus size={12} /> Prepare Delivery Package
                  </button>
                )}
              </div>
            </div>
            <div className="data-table-wrap">
              {deliveryPackages.length === 0 ? (
                <div className="card-body" style={{ color: "var(--text-secondary)", fontSize: 12.5 }}>
                  No controlled client delivery packages prepared yet for this project. Approve completed
                  documents and click <strong>Prepare Delivery Package</strong> to assemble a verified handover
                  bundle.
                </div>
              ) : (
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Delivery Ref</th>
                      <th>Package Title</th>
                      <th>Status</th>
                      <th>Documents</th>
                      <th>Recipient</th>
                      <th style={{ textAlign: "right" }}>Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {deliveryPackages.map((pkg) => (
                      <tr key={pkg.id}>
                        <td style={{ fontWeight: 700 }}>
                          {pkg.delivery_ref}
                          {pkg.revision_number > 1 ? ` (R${pkg.revision_number})` : ""}
                        </td>
                        <td>{pkg.title}</td>
                        <td>
                          <span className={deliveryStatusBadgeClass(pkg.status)}>
                            {formatDeliveryStatusLabel(pkg.status)}
                          </span>
                        </td>
                        <td>
                          {pkg.document_count} doc(s) · {pkg.total_words.toLocaleString()} words
                        </td>
                        <td>{pkg.recipient.name || pkg.recipient.email || "—"}</td>
                        <td style={{ textAlign: "right" }}>
                          <div style={{ display: "inline-flex", gap: 6 }}>
                            {canManage && pkg.status === "prepared" && (
                              <button
                                type="button"
                                className="btn btn-xs"
                                onClick={async () => {
                                  await api.transitionDeliveryPackage(pkg.id, "ready");
                                  await loadDeliveryGovernance();
                                  await load();
                                }}
                              >
                                Mark Ready
                              </button>
                            )}
                            {canManage && (pkg.status === "prepared" || pkg.status === "ready") && (
                              <button
                                type="button"
                                className="btn btn-secondary btn-xs"
                                onClick={async () => {
                                  await api.transitionDeliveryPackage(pkg.id, "delivered");
                                  await loadDeliveryGovernance();
                                  await load();
                                }}
                              >
                                <Send size={11} /> Deliver
                              </button>
                            )}
                            {pkg.package_artifact_id && (
                              <button
                                type="button"
                                className="btn btn-primary btn-xs"
                                disabled={downloadingKey === `dlvpkg:${pkg.id}`}
                                onClick={() =>
                                  void handleDownloadResourceOrDelivery(
                                    `dlvpkg:${pkg.id}`,
                                    `/api/v1/delivery-packages/${pkg.id}/download`,
                                    pkg.package_filename,
                                    ".zip"
                                  )
                                }
                              >
                                <Download size={11} /> Package (.zip)
                              </button>
                            )}
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          </div>

          {/* Client Portal Access Grants (PM / Admin) */}
          {canManage && clientAccess && (
            <div className="card">
              <div className="card-header">
                <h2 className="card-title" style={{ display: "flex", alignItems: "center", gap: 6 }}>
                  <Users size={15} /> Client Handover Portal Access ({clientAccess.memberships.length})
                </h2>
                <span style={{ fontSize: 12, color: "var(--text-secondary)" }}>
                  Restrict which client accounts can view and acknowledge deliveries for this project
                </span>
              </div>
              <div className="card-body" style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
                  <select
                    aria-label="Grant client portal access"
                    className="select"
                    style={{ maxWidth: 320 }}
                    value={selectedClientUserId}
                    onChange={(e) => setSelectedClientUserId(e.target.value)}
                  >
                    <option value="">Select client representative account…</option>
                    {clientAccess.available_client_users
                      .filter((cu) => !clientAccess.memberships.some((m) => m.user_id === cu.id))
                      .map((cu) => (
                        <option key={cu.id} value={cu.id}>
                          {cu.display_name} ({cu.email})
                        </option>
                      ))}
                  </select>
                  <label style={{ display: "inline-flex", alignItems: "center", gap: 5, fontSize: 12 }}>
                    <input
                      type="checkbox"
                      checked={selectedClientCanAck}
                      onChange={(e) => setSelectedClientCanAck(e.target.checked)}
                    />
                    Permit delivery acknowledgement
                  </label>
                  <button
                    type="button"
                    className="btn btn-primary btn-xs"
                    disabled={!selectedClientUserId}
                    onClick={async () => {
                      const nextGrants = [
                        ...clientAccess.memberships.map((m) => ({
                          user_id: m.user_id,
                          can_acknowledge: m.can_acknowledge,
                        })),
                        {
                          user_id: selectedClientUserId,
                          can_acknowledge: selectedClientCanAck,
                        },
                      ];
                      const updated = await api.updateProjectClientAccess(project.id, nextGrants);
                      setClientAccess(updated);
                      setSelectedClientUserId("");
                    }}
                  >
                    <Plus size={12} /> Grant Access
                  </button>
                </div>

                {clientAccess.memberships.length > 0 && (
                  <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
                    {clientAccess.memberships.map((m) => (
                      <span
                        key={m.user_id}
                        className="badge badge-blue"
                        style={{ display: "inline-flex", alignItems: "center", gap: 6, padding: "4px 8px" }}
                      >
                        {m.display_name} ({m.email}){m.can_acknowledge ? " · Can Acknowledge" : " · Read-Only"}
                        <button
                          type="button"
                          style={{
                            border: "none",
                            background: "transparent",
                            cursor: "pointer",
                            fontWeight: 700,
                            padding: 0,
                          }}
                          aria-label={`Revoke client access for ${m.display_name}`}
                          onClick={async () => {
                            const remaining = clientAccess.memberships
                              .filter((x) => x.user_id !== m.user_id)
                              .map((x) => ({
                                user_id: x.user_id,
                                can_acknowledge: x.can_acknowledge,
                              }));
                            const updated = await api.updateProjectClientAccess(project.id, remaining);
                            setClientAccess(updated);
                          }}
                        >
                          ×
                        </button>
                      </span>
                    ))}
                  </div>
                )}
              </div>
            </div>
          )}

          {/* Individual Export Ledger */}
          <div className="card">
            <div className="card-header">
              <h2 className="card-title">Verified Export & Delivery Packages</h2>
              <span style={{ fontSize: 12, color: "var(--text-secondary)" }}>
                Distinguishes native reconstructed deliverables (<code>.docx</code>, <code>.xlsx</code>, <code>.pptx</code>, <code>.html</code>, <code>.xml</code>, <code>.md</code>, <code>.json</code>) from OASIS XLIFF 1.2 interchange packages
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
                              d.export_format !== "xliff12" ? "badge badge-blue" : "badge"
                            }
                          >
                            <FileSpreadsheet size={11} />{" "}
                            {formatExportFormatLabel(d.export_format)}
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
                                resolveFormatExtension(d.export_format, d.filename)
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

      {/* TAB 5: PROJECT SETTINGS, QA PROFILE GOVERNANCE & CONTROLLED RETENTION */}
      {activeTab === "settings" && canManage && (
        <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
          <div className="card" data-testid="project-qa-profile-card">
            <div className="card-header">
              <h2 className="card-title" style={{ display: "flex", alignItems: "center", gap: 6 }}>
                <ShieldCheck size={15} /> Quality Assurance Profile & Rule Severities
              </h2>
              <span style={{ fontSize: 11.5, color: "var(--text-secondary)" }}>
                XML/inline-tag/placeholder structural rules remain unconditionally enforced as blocking errors
              </span>
            </div>
            <form
              className="card-body"
              onSubmit={async (e) => {
                e.preventDefault();
                setBusyMessage("Saving Project QA Profile & re-evaluating active documents…");
                try {
                  await api.updateProject(project.id, { qa_settings: qaProfileDraft });
                  await Promise.all(project.documents.map((d) => api.rerunDocumentQa(d.id)));
                  await load();
                } catch (err) {
                  setError(err instanceof Error ? err.message : "Failed to update QA profile.");
                } finally {
                  setBusyMessage(null);
                }
              }}
            >
              <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(210px, 1fr))", gap: 10, marginBottom: 12 }}>
                <div>
                  <label className="field-label" htmlFor="qa-preset-select">
                    QA Profile Preset
                  </label>
                  <select
                    id="qa-preset-select"
                    className="select"
                    value={qaProfileDraft.preset || "standard"}
                    onChange={(e) => {
                      const nextPreset = e.target.value;
                      if (nextPreset === "strict") {
                        setQaProfileDraft({
                          preset: "strict",
                          numbers_severity: "error",
                          forbidden_terms_severity: "error",
                          preferred_terms_severity: "error",
                          urls_emails_severity: "error",
                          repeated_words_severity: "warning",
                          brackets_severity: "error",
                          whitespace_severity: "warning",
                          punctuation_severity: "warning",
                          unchanged_source_severity: "error",
                          inconsistency_severity: "error",
                          length_expansion_severity: "warning",
                          max_length_expansion_pct: 200,
                        });
                      } else if (nextPreset === "rapid") {
                        setQaProfileDraft({
                          preset: "rapid",
                          numbers_severity: "warning",
                          forbidden_terms_severity: "error",
                          preferred_terms_severity: "warning",
                          urls_emails_severity: "warning",
                          repeated_words_severity: "off",
                          brackets_severity: "off",
                          whitespace_severity: "off",
                          punctuation_severity: "off",
                          unchanged_source_severity: "off",
                          inconsistency_severity: "warning",
                          length_expansion_severity: "off",
                          max_length_expansion_pct: 300,
                        });
                      } else if (nextPreset === "standard") {
                        setQaProfileDraft({
                          preset: "standard",
                          numbers_severity: "warning",
                          forbidden_terms_severity: "error",
                          preferred_terms_severity: "warning",
                          urls_emails_severity: "warning",
                          repeated_words_severity: "warning",
                          brackets_severity: "warning",
                          whitespace_severity: "warning",
                          punctuation_severity: "warning",
                          unchanged_source_severity: "warning",
                          inconsistency_severity: "warning",
                          length_expansion_severity: "warning",
                          max_length_expansion_pct: 250,
                        });
                      } else {
                        setQaProfileDraft((prev) => ({ ...prev, preset: "custom" }));
                      }
                    }}
                  >
                    <option value="standard">Standard Enterprise</option>
                    <option value="strict">Strict Legal / Regulatory</option>
                    <option value="rapid">Rapid Draft</option>
                    <option value="custom">Custom Rule Matrix</option>
                  </select>
                </div>

                {(
                  [
                    ["numbers_severity", "Numbers Parity (Western & Dari/Arabic)"],
                    ["forbidden_terms_severity", "Forbidden Terminology"],
                    ["preferred_terms_severity", "Missing Preferred Terminology"],
                    ["urls_emails_severity", "Protected URLs & Email Addresses"],
                    ["repeated_words_severity", "Consecutive Repeated Words"],
                    ["brackets_severity", "Paired Brackets / Guillemets"],
                    ["whitespace_severity", "Double & Boundary Whitespace"],
                    ["punctuation_severity", "Terminal Punctuation (? / !)"],
                    ["unchanged_source_severity", "Unchanged Source Copy"],
                    ["inconsistency_severity", "Repetition Target Inconsistency"],
                    ["length_expansion_severity", "Target Length Expansion"],
                  ] as Array<[keyof QaProfileSettings, string]>
                ).map(([fieldKey, label]) => (
                  <div key={fieldKey}>
                    <label className="field-label" htmlFor={`qa-${fieldKey}`}>
                      {label}
                    </label>
                    <select
                      id={`qa-${fieldKey}`}
                      className="select"
                      value={(qaProfileDraft[fieldKey] as string) || "warning"}
                      onChange={(e) =>
                        setQaProfileDraft((prev) => ({
                          ...prev,
                          preset: "custom",
                          [fieldKey]: e.target.value as QaRuleSeveritySetting,
                        }))
                      }
                    >
                      <option value="error">Blocking Error</option>
                      <option value="warning">Warning</option>
                      <option value="off">Disabled (Off)</option>
                    </select>
                  </div>
                ))}

                <div>
                  <label className="field-label" htmlFor="qa-max-expansion">
                    Max Length Expansion (%)
                  </label>
                  <input
                    id="qa-max-expansion"
                    type="number"
                    min={110}
                    max={500}
                    className="input"
                    value={qaProfileDraft.max_length_expansion_pct ?? 250}
                    onChange={(e) =>
                      setQaProfileDraft((prev) => ({
                        ...prev,
                        preset: "custom",
                        max_length_expansion_pct: Number(e.target.value) || 250,
                      }))
                    }
                  />
                </div>
              </div>

              <button type="submit" data-testid="save-qa-profile-btn" className="btn btn-primary">
                Save QA Profile & Re-run Project QA
              </button>
            </form>
          </div>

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

                {isOrgAdminRole(currentRole) && (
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
        </div>
      )}

      {/* Document TM Leverage Analysis & Batch Pre-Translation Modal */}
      {analysisModalDocId && (
        <div className="modal-backdrop" onClick={() => setAnalysisModalDocId(null)}>
          <div
            className="modal-dialog"
            data-testid="workspace-leverage-modal"
            style={{ maxWidth: 640 }}
            onClick={(e) => e.stopPropagation()}
          >
            <div className="card-header">
              <h2 className="card-title" style={{ display: "flex", alignItems: "center", gap: 6 }}>
                <BarChart3 size={15} /> Document TM Leverage Analysis & Pre-Translation
              </h2>
              <button type="button" className="btn btn-xs" onClick={() => setAnalysisModalDocId(null)}>
                <X size={14} />
              </button>
            </div>
            <div className="card-body">
              {analysisLoading || !analysisData ? (
                <div>Analyzing document segments against Project TM cascade…</div>
              ) : (
                <>
                  <div style={{ display: "flex", gap: 10, flexWrap: "wrap", marginBottom: 12 }}>
                    <span className="badge badge-blue">
                      File: {analysisData.filename}
                    </span>
                    <span className="badge badge-success">
                      TM Leverage: {analysisData.tm_leverage_pct}% ({analysisData.leveraged_words}/{analysisData.total_words} words)
                    </span>
                    <span className="badge">
                      Weighted Effort: {analysisData.weighted_effort_words} words
                    </span>
                  </div>

                  <table className="data-table" style={{ marginBottom: 14 }}>
                    <thead>
                      <tr>
                        <th>Match Band</th>
                        <th>Segments</th>
                        <th>Words</th>
                        <th>Word Share</th>
                      </tr>
                    </thead>
                    <tbody>
                      {analysisData.bands.map((b) => (
                        <tr key={b.band}>
                          <td style={{ fontWeight: 500 }}>{b.label}</td>
                          <td>{b.segments}</td>
                          <td>{b.words}</td>
                          <td>{b.pct_words}%</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>

                  <div
                    style={{
                      padding: 12,
                      borderRadius: 6,
                      border: "1px solid var(--border)",
                      background: "var(--bg-subtle)",
                      display: "flex",
                      justifyContent: "space-between",
                      alignItems: "center",
                      gap: 10,
                      flexWrap: "wrap",
                    }}
                  >
                    <div style={{ display: "inline-flex", gap: 10, alignItems: "center", flexWrap: "wrap" }}>
                      <select
                        aria-label="Workspace pretranslate threshold"
                        className="select"
                        style={{ width: 205 }}
                        value={pretransMinScore}
                        onChange={(e) => setPretransMinScore(Number(e.target.value))}
                      >
                        <option value={100}>100%+ Exact & Context</option>
                        <option value={95}>95%+ High Fuzzy & Above</option>
                        <option value={85}>85%+ Medium Fuzzy & Above</option>
                        <option value={75}>75%+ Low Fuzzy & Above</option>
                      </select>
                      <label style={{ display: "inline-flex", alignItems: "center", gap: 5, fontSize: 12 }}>
                        <input
                          type="checkbox"
                          checked={pretransConfirmExact}
                          onChange={(e) => setPretransConfirmExact(e.target.checked)}
                        />
                        Confirm clean 100%/101%
                      </label>
                    </div>
                    <button
                      type="button"
                      data-testid="workspace-run-pretranslate-btn"
                      className="btn btn-primary btn-xs"
                      disabled={pretransBusy}
                      onClick={async () => {
                        setPretransBusy(true);
                        try {
                          await api.pretranslateDocument(analysisModalDocId, {
                            min_score: pretransMinScore,
                            confirm_exact: pretransConfirmExact,
                            overwrite_drafts: false,
                            propagate_repetitions: true,
                          });
                          setAnalysisModalDocId(null);
                          await load();
                        } catch (err) {
                          setError(err instanceof Error ? err.message : "Pre-translation failed.");
                        } finally {
                          setPretransBusy(false);
                        }
                      }}
                    >
                      <Sparkles size={12} />{" "}
                      {pretransBusy ? "Pre-translating…" : "Run Pre-Translation"}
                    </button>
                  </div>
                </>
              )}
            </div>
          </div>
        </div>
      )}

      {showCreatePkgModal && (
        <CreateDeliveryPackageModal
          initialProjectId={project.id}
          onClose={() => setShowCreatePkgModal(false)}
          onCreated={async () => {
            setShowCreatePkgModal(false);
            await loadDeliveryGovernance();
            await load();
          }}
        />
      )}

      {lifecycleModalDocId && (
        <DocumentLifecycleModal
          documentId={lifecycleModalDocId}
          currentRole={currentRole}
          onClose={() => setLifecycleModalDocId(null)}
          onChanged={() => void load()}
        />
      )}
    </div>
  );
};
