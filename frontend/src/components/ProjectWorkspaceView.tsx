import React, { useState } from "react";
import { ApiClientError, catApi } from "../api/client";
import type { DocumentSummary, ProjectDetail, ProjectSummary } from "../types/cat";

const LOCALE_PRESETS = [
  { code: "en-US", label: "English (United States) — en-US [LTR]" },
  { code: "fa-AF", label: "Dari / Persian (Afghanistan) — fa-AF [RTL]" },
  { code: "ps-AF", label: "Pashto (Afghanistan) — ps-AF [RTL]" },
  { code: "ar-SA", label: "Arabic — ar-SA [RTL]" },
  { code: "fr-FR", label: "French (France) — fr-FR [LTR]" },
  { code: "de-DE", label: "German (Germany) — de-DE [LTR]" },
  { code: "es-ES", label: "Spanish (Spain) — es-ES [LTR]" },
  { code: "ru-RU", label: "Russian — ru-RU [LTR]" },
  { code: "zh-CN", label: "Chinese (Simplified) — zh-CN [LTR]" },
];

interface Props {
  projects: ProjectSummary[];
  selectedProject: ProjectDetail | null;
  onRefreshProjects: () => Promise<void>;
  onSelectProject: (projectId: string) => Promise<void>;
  onOpenDocument: (doc: DocumentSummary) => void;
}

export const ProjectWorkspaceView: React.FC<Props> = ({
  projects,
  selectedProject,
  onRefreshProjects,
  onSelectProject,
  onOpenDocument,
}) => {
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [sourceLocale, setSourceLocale] = useState("en-US");
  const [targetLocale, setTargetLocale] = useState("fa-AF");
  const [busy, setBusy] = useState(false);
  const [errorBanner, setErrorBanner] = useState<{
    message: string;
    code?: string;
    stage?: string;
    hint?: string | null;
  } | null>(null);

  const handleCreateProject = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim()) return;
    setBusy(true);
    setErrorBanner(null);
    try {
      const created = await catApi.createProject({
        name: name.trim(),
        description: description.trim() || undefined,
        source_locale: sourceLocale,
        target_locale: targetLocale,
      });
      setName("");
      setDescription("");
      await onRefreshProjects();
      await onSelectProject(created.id);
    } catch (err) {
      if (err instanceof ApiClientError) {
        setErrorBanner({
          message: err.message,
          code: err.errorCode,
          stage: err.stage,
          hint: err.recoveryHint,
        });
      } else {
        setErrorBanner({ message: String(err) });
      }
    } finally {
      setBusy(false);
    }
  };

  const handleFileUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file || !selectedProject) return;
    setBusy(true);
    setErrorBanner(null);
    try {
      const doc = await catApi.uploadDocument(selectedProject.id, file);
      await onSelectProject(selectedProject.id);
      onOpenDocument(doc);
    } catch (err) {
      if (err instanceof ApiClientError) {
        setErrorBanner({
          message: err.message,
          code: err.errorCode,
          stage: err.stage,
          hint: err.recoveryHint,
        });
        await onSelectProject(selectedProject.id);
      } else {
        setErrorBanner({ message: String(err) });
      }
    } finally {
      setBusy(false);
    }
  };

  const handleGenerateSample = async () => {
    if (!selectedProject) return;
    setBusy(true);
    setErrorBanner(null);
    try {
      const doc = await catApi.generateSampleDocx(selectedProject.id);
      await onSelectProject(selectedProject.id);
      onOpenDocument(doc);
    } catch (err) {
      setErrorBanner({ message: err instanceof Error ? err.message : String(err) });
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="container-page">
      {errorBanner && (
        <div className="alert alert-error" role="alert">
          <div>
            <strong>{errorBanner.code ? `[${errorBanner.code}] ` : ""}</strong>
            {errorBanner.message}
          </div>
          {errorBanner.stage && (
            <div style={{ fontSize: "0.78rem", marginTop: "0.2rem" }}>
              Stage: <code>{errorBanner.stage}</code>
              {errorBanner.hint ? ` — Recovery: ${errorBanner.hint}` : ""}
            </div>
          )}
        </div>
      )}

      <div className="grid-2">
        {/* Left: Create & Select Project */}
        <div>
          <div className="card">
            <h2 style={{ marginTop: 0, fontSize: "1.02rem" }}>Create Translation Project</h2>
            <form onSubmit={handleCreateProject}>
              <div className="form-row">
                <label htmlFor="proj-name">Project Name</label>
                <input
                  id="proj-name"
                  className="input"
                  placeholder="e.g. Ministry Procurement Agreement Q4"
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  required
                />
              </div>
              <div className="form-row">
                <label htmlFor="proj-src">Source Locale (BCP 47)</label>
                <select
                  id="proj-src"
                  className="input"
                  value={sourceLocale}
                  onChange={(e) => setSourceLocale(e.target.value)}
                >
                  {LOCALE_PRESETS.map((l) => (
                    <option key={l.code} value={l.code}>
                      {l.label}
                    </option>
                  ))}
                </select>
              </div>
              <div className="form-row">
                <label htmlFor="proj-tgt">Target Locale (BCP 47)</label>
                <select
                  id="proj-tgt"
                  className="input"
                  value={targetLocale}
                  onChange={(e) => setTargetLocale(e.target.value)}
                >
                  {LOCALE_PRESETS.map((l) => (
                    <option key={l.code} value={l.code}>
                      {l.label}
                    </option>
                  ))}
                </select>
              </div>
              <div className="form-row">
                <label htmlFor="proj-desc">Notes / Domain (optional)</label>
                <input
                  id="proj-desc"
                  className="input"
                  placeholder="Legal, technical, regulatory..."
                  value={description}
                  onChange={(e) => setDescription(e.target.value)}
                />
              </div>
              <button type="submit" className="btn btn-primary" disabled={busy || !name.trim()}>
                Create Project
              </button>
            </form>
          </div>

          <div className="card">
            <h2 style={{ marginTop: 0, fontSize: "1.02rem" }}>
              Projects ({projects.length})
            </h2>
            {projects.length === 0 ? (
              <p style={{ color: "var(--text-muted)", margin: 0 }}>
                No projects yet. Create one above to begin translating DOCX documents.
              </p>
            ) : (
              <div style={{ display: "flex", flexDirection: "column", gap: "0.45rem" }}>
                {projects.map((p) => {
                  const isSelected = selectedProject?.id === p.id;
                  return (
                    <button
                      key={p.id}
                      type="button"
                      onClick={() => onSelectProject(p.id)}
                      className="btn"
                      style={{
                        justifyContent: "space-between",
                        textAlign: "left",
                        borderColor: isSelected ? "var(--primary)" : undefined,
                        background: isSelected ? "var(--bg-active)" : undefined,
                      }}
                    >
                      <span>
                        <strong>{p.name}</strong>
                        <span style={{ display: "block", fontSize: "0.75rem", color: "var(--text-muted)" }}>
                          {p.source_locale} ({p.source_direction.toUpperCase()}) →{" "}
                          {p.target_locale} ({p.target_direction.toUpperCase()})
                        </span>
                      </span>
                      <span className="status-pill status-translated">
                        {p.document_count} doc{p.document_count === 1 ? "" : "s"}
                      </span>
                    </button>
                  );
                })}
              </div>
            )}
          </div>
        </div>

        {/* Right: Selected Project Documents & Diagnostics */}
        <div>
          {!selectedProject ? (
            <div className="card">
              <h2 style={{ marginTop: 0, fontSize: "1.02rem" }}>Document Workspace</h2>
              <p style={{ color: "var(--text-muted)" }}>
                Select or create a project to upload <code>.docx</code> files, inspect ingestion
                diagnostics, or open the bilingual CAT Studio editor.
              </p>
            </div>
          ) : (
            <>
              <div className="card">
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start" }}>
                  <div>
                    <h2 style={{ margin: 0, fontSize: "1.1rem" }}>{selectedProject.name}</h2>
                    <div style={{ fontSize: "0.8rem", color: "var(--text-muted)", marginTop: "0.2rem" }}>
                      Pair: <strong>{selectedProject.source_locale}</strong> →{" "}
                      <strong>{selectedProject.target_locale}</strong> | Supported Tier-A Format:{" "}
                      <code>.docx</code> (OOXML Strict/Transitional)
                    </div>
                  </div>
                  <div style={{ display: "flex", gap: "0.5rem" }}>
                    <label className="btn btn-primary" style={{ cursor: busy ? "not-allowed" : "pointer" }}>
                      Upload .docx
                      <input
                        type="file"
                        accept=".docx,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
                        onChange={handleFileUpload}
                        disabled={busy}
                        style={{ display: "none" }}
                        data-testid="docx-file-input"
                      />
                    </label>
                    <button
                      type="button"
                      className="btn"
                      onClick={handleGenerateSample}
                      disabled={busy}
                    >
                      Generate Rich Sample DOCX
                    </button>
                  </div>
                </div>

                <hr style={{ border: "none", borderTop: "1px solid var(--border)", margin: "0.9rem 0" }} />

                <h3 style={{ margin: "0 0 0.6rem 0", fontSize: "0.92rem" }}>
                  Project Documents ({selectedProject.documents.length})
                </h3>

                {selectedProject.documents.length === 0 ? (
                  <p style={{ color: "var(--text-muted)", margin: 0 }}>
                    Upload a real <code>.docx</code> file (re-uploading the same filename creates
                    version v2+ and carries over confirmed translations) or generate the built-in
                    sample agreement.
                  </p>
                ) : (
                  <div style={{ display: "flex", flexDirection: "column", gap: "0.6rem" }}>
                    {selectedProject.documents.map((doc) => {
                      const pct =
                        doc.progress.total_segments > 0
                          ? Math.round(
                              (doc.progress.confirmed_segments / doc.progress.total_segments) * 100
                            )
                          : 0;
                      return (
                        <div
                          key={doc.id}
                          style={{
                            border: "1px solid var(--border)",
                            borderRadius: 7,
                            padding: "0.65rem 0.8rem",
                          }}
                        >
                          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                            <div>
                              <strong>{doc.filename}</strong>{" "}
                              <span className="status-pill status-translated">v{doc.version_number}</span>
                              <div style={{ fontSize: "0.76rem", color: "var(--text-muted)", marginTop: "0.2rem" }}>
                                Confirmed: {doc.progress.confirmed_segments} / {doc.progress.total_segments} ({pct}%)
                                {doc.progress.blocking_qa_segments > 0 && (
                                  <span style={{ color: "var(--danger)", marginLeft: "0.5rem", fontWeight: 600 }}>
                                    • {doc.progress.blocking_qa_segments} QA Error(s)
                                  </span>
                                )}
                              </div>
                            </div>
                            <button
                              type="button"
                              className="btn btn-primary"
                              onClick={() => onOpenDocument(doc)}
                            >
                              Open in CAT Editor
                            </button>
                          </div>

                          {doc.warnings.length > 0 && (
                            <div className="alert alert-warning" style={{ marginTop: "0.5rem", marginBottom: 0 }}>
                              <strong>Extraction Fidelity Warnings:</strong>
                              <ul style={{ margin: "0.25rem 0 0 1.1rem", padding: 0 }}>
                                {doc.warnings.map((w, idx) => (
                                  <li key={idx}>
                                    <code>{w.code}</code>: {w.message}
                                  </li>
                                ))}
                              </ul>
                            </div>
                          )}
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>

              {selectedProject.recent_jobs.length > 0 && (
                <div className="card">
                  <h3 style={{ marginTop: 0, fontSize: "0.92rem" }}>
                    Stage-Specific Processing & Security Diagnostics
                  </h3>
                  <div style={{ display: "flex", flexDirection: "column", gap: "0.4rem", fontSize: "0.79rem" }}>
                    {selectedProject.recent_jobs.slice(0, 6).map((job) => (
                      <div
                        key={job.id}
                        style={{
                          padding: "0.4rem 0.6rem",
                          borderRadius: 5,
                          background: job.state === "succeeded" ? "#f8fafc" : "var(--danger-bg)",
                          border: "1px solid var(--border)",
                        }}
                      >
                        <strong>{job.job_type}</strong> — <code>{job.state}</code> at stage{" "}
                        <code>{job.stage}</code>
                        {job.error_code && (
                          <div style={{ color: "var(--danger)", marginTop: "0.15rem" }}>
                            [{job.error_code}] {job.error_message}
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
};
