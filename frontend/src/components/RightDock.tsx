import React, { useState } from "react";
import { ApiClientError, catApi, resolveApiUrl } from "../api/client";
import type {
  ExportResult,
  PreviewResponse,
  ProjectDetail,
  SegmentAssistanceResponse,
  SegmentDto,
  TmHitDto,
} from "../types/cat";

type DockTab = "assist" | "qa_export" | "tm_glossary" | "preview" | "audit";

interface Props {
  project: ProjectDetail;
  documentId: string;
  activeSegment: SegmentDto | null;
  assistance: SegmentAssistanceResponse | null;
  onApplyTextToActive: (text: string, append?: boolean) => void;
  onJumpToSegmentId: (segmentId: string) => void;
  onRefreshSegmentsAndQa: () => Promise<void>;
}

export const RightDock: React.FC<Props> = ({
  project,
  documentId,
  activeSegment,
  assistance,
  onApplyTextToActive,
  onJumpToSegmentId,
  onRefreshSegmentsAndQa,
}) => {
  const [tab, setTab] = useState<DockTab>("assist");

  // Concordance state
  const [concQuery, setConcQuery] = useState("");
  const [concResults, setConcResults] = useState<TmHitDto[]>([]);

  // QA & Export state
  const [docQa, setDocQa] = useState<{
    total_open_errors: number;
    total_open_warnings: number;
    export_ready: boolean;
    findings: Array<{
      id: string;
      segment_id: string;
      segment_ordinal: number;
      rule_id: string;
      severity: string;
      message: string;
      status: string;
      can_override: boolean;
      overridden_reason: string | null;
    }>;
  } | null>(null);
  const [overrideReasons, setOverrideReasons] = useState<Record<string, string>>({});
  const [exportResult, setExportResult] = useState<ExportResult | null>(null);
  const [xliffResult, setXliffResult] = useState<ExportResult | null>(null);
  const [dockMessage, setDockMessage] = useState<{ kind: "ok" | "err"; text: string } | null>(null);

  // Glossary & TMX state
  const [srcTerm, setSrcTerm] = useState("");
  const [prefTerm, setPrefTerm] = useState("");
  const [forbTerm, setForbTerm] = useState("");
  const [tmxPolicy, setTmxPolicy] = useState("keep_existing");

  // Preview & Audit state
  const [preview, setPreview] = useState<PreviewResponse | null>(null);
  const [auditEntries, setAuditEntries] = useState<
    Array<{ id: string; action: string; entity_type: string; created_at: string; details: Record<string, unknown> }>
  >([]);

  const switchTab = async (next: DockTab) => {
    setTab(next);
    setDockMessage(null);
    try {
      if (next === "qa_export") {
        setDocQa(await catApi.getDocumentQa(documentId));
      } else if (next === "preview") {
        setPreview(await catApi.getDocumentPreview(documentId));
      } else if (next === "audit") {
        setAuditEntries(await catApi.getAuditLog(project.id));
      }
    } catch (err) {
      setDockMessage({ kind: "err", text: err instanceof Error ? err.message : String(err) });
    }
  };

  const handleConcordance = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!project.primary_tm_id || !concQuery.trim()) return;
    try {
      setConcResults(await catApi.searchConcordance(project.primary_tm_id, concQuery.trim()));
    } catch (err) {
      setDockMessage({ kind: "err", text: err instanceof Error ? err.message : String(err) });
    }
  };

  const handleOverride = async (findingId: string) => {
    const reason = (overrideReasons[findingId] || "").trim();
    if (reason.length < 3) {
      setDockMessage({ kind: "err", text: "Provide an override reason (min 3 chars) for audit." });
      return;
    }
    try {
      await catApi.overrideQaFinding(findingId, reason);
      setDocQa(await catApi.getDocumentQa(documentId));
      await onRefreshSegmentsAndQa();
      setDockMessage({ kind: "ok", text: "QA finding overridden and recorded in audit trail." });
    } catch (err) {
      setDockMessage({ kind: "err", text: err instanceof Error ? err.message : String(err) });
    }
  };

  const handleExportDocx = async () => {
    setDockMessage(null);
    setExportResult(null);
    try {
      const res = await catApi.exportDocx(documentId, false);
      setExportResult(res);
      setDockMessage({
        kind: "ok",
        text: `Validated DOCX exported (${res.validation?.untouched_parts_verified ?? 0} untouched parts byte-identical).`,
      });
    } catch (err) {
      if (err instanceof ApiClientError) {
        setDockMessage({ kind: "err", text: `[${err.errorCode}] ${err.message}` });
        setDocQa(await catApi.getDocumentQa(documentId));
      } else {
        setDockMessage({ kind: "err", text: String(err) });
      }
    }
  };

  const handleExportXliff = async () => {
    setDockMessage(null);
    try {
      const res = await catApi.exportXliff(documentId);
      setXliffResult(res);
      setDockMessage({ kind: "ok", text: "OASIS XLIFF 1.2 bilingual file exported." });
    } catch (err) {
      setDockMessage({ kind: "err", text: err instanceof Error ? err.message : String(err) });
    }
  };

  const handleAddTerm = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!project.primary_termbase_id || !srcTerm.trim() || !prefTerm.trim()) return;
    try {
      const terms: Array<{ locale: string; term_text: string; status: string }> = [
        { locale: project.source_locale, term_text: srcTerm.trim(), status: "preferred" },
        { locale: project.target_locale, term_text: prefTerm.trim(), status: "preferred" },
      ];
      if (forbTerm.trim()) {
        terms.push({ locale: project.target_locale, term_text: forbTerm.trim(), status: "forbidden" });
      }
      await catApi.addConcept(project.primary_termbase_id, { domain: "project", terms });
      setSrcTerm("");
      setPrefTerm("");
      setForbTerm("");
      await onRefreshSegmentsAndQa();
      setDockMessage({ kind: "ok", text: "Terminology concept added to project termbase." });
    } catch (err) {
      setDockMessage({ kind: "err", text: err instanceof Error ? err.message : String(err) });
    }
  };

  const handleTmxUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file || !project.primary_tm_id) return;
    try {
      const rep = await catApi.importTmx(project.primary_tm_id, file, tmxPolicy);
      await onRefreshSegmentsAndQa();
      setDockMessage({
        kind: "ok",
        text: `TMX Imported: ${rep.inserted} inserted, ${rep.exact_duplicates_skipped} duplicates skipped, ${rep.conflicts_detected} conflicts (${tmxPolicy}).`,
      });
    } catch (err) {
      setDockMessage({ kind: "err", text: err instanceof Error ? err.message : String(err) });
    }
  };

  const handleGlossaryUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file || !project.primary_termbase_id) return;
    try {
      const rep = await catApi.importTermbase(
        project.primary_termbase_id,
        file,
        project.source_locale,
        project.target_locale
      );
      await onRefreshSegmentsAndQa();
      setDockMessage({
        kind: "ok",
        text: `Glossary Imported: ${rep.concepts_imported} concepts (${rep.terms_imported} terms).`,
      });
    } catch (err) {
      setDockMessage({ kind: "err", text: err instanceof Error ? err.message : String(err) });
    }
  };

  return (
    <aside className="right-dock">
      <div className="dock-tabs" role="tablist">
        <button
          type="button"
          role="tab"
          aria-selected={tab === "assist"}
          className={`dock-tab ${tab === "assist" ? "active" : ""}`}
          onClick={() => void switchTab("assist")}
        >
          TM & Terms
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === "qa_export"}
          className={`dock-tab ${tab === "qa_export" ? "active" : ""}`}
          onClick={() => void switchTab("qa_export")}
        >
          QA & Export
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === "tm_glossary"}
          className={`dock-tab ${tab === "tm_glossary" ? "active" : ""}`}
          onClick={() => void switchTab("tm_glossary")}
        >
          Manage TM/TB
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === "preview"}
          className={`dock-tab ${tab === "preview" ? "active" : ""}`}
          onClick={() => void switchTab("preview")}
        >
          Preview
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === "audit"}
          className={`dock-tab ${tab === "audit" ? "active" : ""}`}
          onClick={() => void switchTab("audit")}
        >
          Audit
        </button>
      </div>

      <div className="dock-body">
        {dockMessage && (
          <div className={`alert ${dockMessage.kind === "ok" ? "alert-success" : "alert-error"}`}>
            {dockMessage.text}
          </div>
        )}

        {/* TAB 1: TM MATCHES, TERMINOLOGY & REVISIONS */}
        {tab === "assist" && (
          <div>
            <h4 style={{ margin: "0 0 0.45rem 0" }}>
              Translation Memory Matches ({assistance?.tm_matches.length ?? 0})
            </h4>
            {!assistance || assistance.tm_matches.length === 0 ? (
              <p style={{ fontSize: "0.8rem", color: "var(--text-muted)" }}>
                No TM matches for active segment yet. Confirmed segments automatically populate the
                project TM.
              </p>
            ) : (
              assistance.tm_matches.map((hit, idx) => (
                <div key={hit.entry_id} className="assist-card">
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                    <span className="status-pill status-confirmed">
                      {hit.score}% ({hit.match_band})
                    </span>
                    <button
                      type="button"
                      className="btn btn-sm"
                      onClick={() => onApplyTextToActive(hit.target_text, false)}
                      title={`Shortcut: Ctrl+${idx + 1}`}
                    >
                      Apply (Ctrl+{idx + 1})
                    </button>
                  </div>
                  <div style={{ fontSize: "0.78rem", marginTop: "0.3rem", color: "var(--text-muted)" }}>
                    {hit.source_text}
                  </div>
                  <div
                    style={{ fontSize: "0.83rem", marginTop: "0.2rem", fontWeight: 500 }}
                    dir={project.target_direction}
                  >
                    {hit.target_text}
                  </div>
                  {hit.explanations.length > 0 && (
                    <div style={{ fontSize: "0.72rem", color: "var(--warning)", marginTop: "0.2rem" }}>
                      {hit.explanations.join(" • ")}
                    </div>
                  )}
                </div>
              ))
            )}

            <h4 style={{ margin: "0.9rem 0 0.45rem 0" }}>
              Recognized Terminology ({assistance?.recognized_terms.length ?? 0})
            </h4>
            {!assistance || assistance.recognized_terms.length === 0 ? (
              <p style={{ fontSize: "0.8rem", color: "var(--text-muted)" }}>
                No glossary terms recognized in this segment.
              </p>
            ) : (
              assistance.recognized_terms.map((t) => (
                <div key={t.concept_id} className="assist-card">
                  <div>
                    <strong>{t.source_term}</strong>
                  </div>
                  {t.preferred_targets.map((pt, i) => (
                    <button
                      key={i}
                      type="button"
                      className="btn btn-sm"
                      style={{ marginTop: "0.25rem", marginRight: "0.3rem", borderColor: "var(--success)", color: "var(--success)" }}
                      onClick={() => onApplyTextToActive(pt, true)}
                    >
                      + Preferred: {pt}
                    </button>
                  ))}
                  {t.forbidden_targets.length > 0 && (
                    <div style={{ fontSize: "0.75rem", color: "var(--danger)", marginTop: "0.25rem" }}>
                      Forbidden: {t.forbidden_targets.join(", ")}
                    </div>
                  )}
                </div>
              ))
            )}

            <h4 style={{ margin: "0.9rem 0 0.45rem 0" }}>Concordance Search</h4>
            <form onSubmit={handleConcordance} style={{ display: "flex", gap: "0.35rem", marginBottom: "0.5rem" }}>
              <input
                className="input"
                style={{ flex: 1 }}
                placeholder="Search phrase in TM…"
                value={concQuery}
                onChange={(e) => setConcQuery(e.target.value)}
              />
              <button type="submit" className="btn btn-sm">
                Search
              </button>
            </form>
            {concResults.map((c) => (
              <div key={c.entry_id} className="assist-card" style={{ fontSize: "0.78rem" }}>
                <div>{c.source_plain}</div>
                <div dir={project.target_direction} style={{ fontWeight: 600, marginTop: "0.15rem" }}>
                  {c.target_plain}
                </div>
              </div>
            ))}

            {activeSegment && assistance && assistance.revisions.length > 0 && (
              <>
                <h4 style={{ margin: "0.9rem 0 0.45rem 0" }}>
                  Segment #{activeSegment.ordinal} Revision History
                </h4>
                {assistance.revisions.map((r) => (
                  <div key={r.revision_no} className="assist-card" style={{ fontSize: "0.76rem" }}>
                    <strong>rev {r.revision_no}</strong> ({r.status} • {r.change_kind})
                    <div dir={project.target_direction} style={{ marginTop: "0.15rem" }}>
                      {r.target_text || "(empty)"}
                    </div>
                  </div>
                ))}
              </>
            )}
          </div>
        )}

        {/* TAB 2: DOCUMENT QA GATES & RECONSTRUCTED DOCX EXPORT */}
        {tab === "qa_export" && (
          <div>
            <div className="assist-card">
              <h4 style={{ margin: "0 0 0.4rem 0" }}>Reconstruction & Export Gate</h4>
              <p style={{ fontSize: "0.78rem", color: "var(--text-muted)", margin: "0 0 0.55rem 0" }}>
                Exports preserve original OOXML package parts byte-for-byte unless modified, and
                validate ZIP, XML, relationships, and inline tags before download.
              </p>
              <div style={{ display: "flex", flexWrap: "wrap", gap: "0.45rem" }}>
                <button
                  type="button"
                  className="btn btn-primary"
                  onClick={() => void handleExportDocx()}
                  data-testid="export-docx-btn"
                >
                  Export Validated .docx
                </button>
                <button
                  type="button"
                  className="btn"
                  onClick={() => void handleExportXliff()}
                >
                  Export XLIFF 1.2 (.xlf)
                </button>
              </div>

              {exportResult && (
                <div className="alert alert-success" style={{ marginTop: "0.55rem", marginBottom: 0 }}>
                  <div>
                    <strong>Ready:</strong> {exportResult.filename} ({exportResult.size_bytes} B)
                  </div>
                  <div style={{ fontSize: "0.74rem" }}>
                    SHA-256: <code>{exportResult.sha256.slice(0, 16)}…</code>
                  </div>
                  <a
                    href={exportResult.download_url}
                    download={exportResult.filename}
                    className="btn btn-sm btn-success"
                    style={{ marginTop: "0.35rem", textDecoration: "none" }}
                    data-testid="download-docx-link"
                  >
                    Download Reconstructed .docx
                  </a>
                </div>
              )}

              {xliffResult && (
                <div style={{ marginTop: "0.45rem" }}>
                  <a
                    href={xliffResult.download_url}
                    download={xliffResult.filename}
                    className="btn btn-sm"
                    style={{ textDecoration: "none" }}
                  >
                    Download {xliffResult.filename}
                  </a>
                </div>
              )}
            </div>

            <h4 style={{ margin: "0.8rem 0 0.4rem 0" }}>
              Document QA Findings (
              {docQa ? `${docQa.total_open_errors} errors, ${docQa.total_open_warnings} warnings` : "…"}
              )
            </h4>
            {docQa && docQa.findings.length === 0 && (
              <p style={{ fontSize: "0.8rem", color: "var(--success)" }}>
                Zero QA findings — document passes all structural and linguistic checks!
              </p>
            )}
            {docQa?.findings.map((f) => (
              <div key={f.id} className="assist-card" style={{ fontSize: "0.78rem" }}>
                <div style={{ display: "flex", justifyContent: "space-between" }}>
                  <strong>
                    Seg #{f.segment_ordinal} • [{f.rule_id}] ({f.status})
                  </strong>
                  <button
                    type="button"
                    className="btn btn-sm"
                    onClick={() => onJumpToSegmentId(f.segment_id)}
                  >
                    Jump
                  </button>
                </div>
                <div style={{ marginTop: "0.2rem" }}>{f.message}</div>
                {f.status === "open" && f.can_override && (
                  <div style={{ display: "flex", gap: "0.3rem", marginTop: "0.35rem" }}>
                    <input
                      className="input"
                      style={{ flex: 1, fontSize: "0.75rem", padding: "0.2rem 0.4rem" }}
                      placeholder="Audit reason for override…"
                      value={overrideReasons[f.id] || ""}
                      onChange={(e) =>
                        setOverrideReasons((prev) => ({ ...prev, [f.id]: e.target.value }))
                      }
                    />
                    <button
                      type="button"
                      className="btn btn-sm"
                      onClick={() => void handleOverride(f.id)}
                    >
                      Override
                    </button>
                  </div>
                )}
                {!f.can_override && f.status === "open" && (
                  <div style={{ fontSize: "0.72rem", color: "var(--danger)", marginTop: "0.2rem" }}>
                    Structural integrity error — must be fixed in segment editor before export.
                  </div>
                )}
              </div>
            ))}
          </div>
        )}

        {/* TAB 3: GLOSARY & TMX IMPORT/EXPORT */}
        {tab === "tm_glossary" && (
          <div>
            <div className="assist-card">
              <h4 style={{ margin: "0 0 0.4rem 0" }}>Add Terminology Rule</h4>
              <form onSubmit={handleAddTerm}>
                <div className="form-row">
                  <label>Source Term ({project.source_locale})</label>
                  <input
                    className="input"
                    value={srcTerm}
                    onChange={(e) => setSrcTerm(e.target.value)}
                    placeholder="e.g. quality assurance"
                    required
                  />
                </div>
                <div className="form-row">
                  <label>Preferred Target ({project.target_locale})</label>
                  <input
                    className="input"
                    dir={project.target_direction}
                    value={prefTerm}
                    onChange={(e) => setPrefTerm(e.target.value)}
                    placeholder="Preferred translation"
                    required
                  />
                </div>
                <div className="form-row">
                  <label>Forbidden Target (optional)</label>
                  <input
                    className="input"
                    dir={project.target_direction}
                    value={forbTerm}
                    onChange={(e) => setForbTerm(e.target.value)}
                    placeholder="Triggers QA error if used"
                  />
                </div>
                <button type="submit" className="btn btn-sm btn-primary">
                  Save Term Concept
                </button>
              </form>
            </div>

            {project.primary_tm_id && (
              <div className="assist-card">
                <h4 style={{ margin: "0 0 0.4rem 0" }}>TMX 1.4b Memory Interchange</h4>
                <div className="form-row">
                  <label>Conflict Governance Policy</label>
                  <select
                    className="input"
                    value={tmxPolicy}
                    onChange={(e) => setTmxPolicy(e.target.value)}
                  >
                    <option value="keep_existing">Keep Existing Approved Translation</option>
                    <option value="overwrite_with_imported">Overwrite with Imported TU</option>
                    <option value="keep_both_unapproved">Keep Both (Imported Unapproved)</option>
                  </select>
                </div>
                <div style={{ display: "flex", gap: "0.4rem", flexWrap: "wrap" }}>
                  <label className="btn btn-sm" style={{ cursor: "pointer" }}>
                    Import .tmx
                    <input
                      type="file"
                      accept=".tmx,.xml"
                      onChange={handleTmxUpload}
                      style={{ display: "none" }}
                    />
                  </label>
                  <a
                    href={resolveApiUrl(`/api/v1/tms/${project.primary_tm_id}/export-tmx`)}
                    className="btn btn-sm"
                    style={{ textDecoration: "none" }}
                  >
                    Export .tmx
                  </a>
                </div>
              </div>
            )}

            {project.primary_termbase_id && (
              <div className="assist-card">
                <h4 style={{ margin: "0 0 0.4rem 0" }}>TBX / CSV Glossary Interchange</h4>
                <div style={{ display: "flex", gap: "0.4rem", flexWrap: "wrap" }}>
                  <label className="btn btn-sm" style={{ cursor: "pointer" }}>
                    Import .tbx / .csv
                    <input
                      type="file"
                      accept=".tbx,.csv,.xml"
                      onChange={handleGlossaryUpload}
                      style={{ display: "none" }}
                    />
                  </label>
                  <a
                    href={resolveApiUrl(`/api/v1/termbases/${project.primary_termbase_id}/export-tbx`)}
                    className="btn btn-sm"
                    style={{ textDecoration: "none" }}
                  >
                    Export .tbx
                  </a>
                  <a
                    href={resolveApiUrl(`/api/v1/termbases/${project.primary_termbase_id}/export-csv`)}
                    className="btn btn-sm"
                    style={{ textDecoration: "none" }}
                  >
                    Export .csv
                  </a>
                </div>
              </div>
            )}
          </div>
        )}

        {/* TAB 4: SYNCHRONIZED TIER-1 STRUCTURAL PREVIEW */}
        {tab === "preview" && preview && (
          <div>
            <div className="alert alert-warning" style={{ fontSize: "0.75rem" }}>
              <strong>Fidelity Notice:</strong> {preview.fidelity_label}
            </div>
            {preview.blocks.map((blk) => (
              <div
                key={blk.node_id}
                style={{
                  padding: "0.45rem 0.55rem",
                  marginBottom: "0.4rem",
                  borderRadius: 5,
                  border: "1px solid var(--border)",
                  background: blk.story_kind === "body" ? "#fff" : "#f8fafc",
                }}
                dir={preview.target_direction}
              >
                <div style={{ fontSize: "0.68rem", color: "var(--text-muted)", direction: "ltr" }}>
                  {blk.breadcrumb} {blk.style_name ? `(${blk.style_name})` : ""}
                </div>
                <div style={{ marginTop: "0.2rem" }}>
                  {blk.segments.map((ps) => (
                    <span
                      key={ps.segment_id}
                      onClick={() => onJumpToSegmentId(ps.segment_id)}
                      style={{
                        cursor: "pointer",
                        padding: "0.05rem 0.2rem",
                        borderRadius: 3,
                        background:
                          ps.segment_id === activeSegment?.id ? "#dbeafe" : "transparent",
                        fontWeight: blk.style_name?.startsWith("Heading") ? 700 : 400,
                      }}
                    >
                      {ps.display_text}{" "}
                    </span>
                  ))}
                </div>
              </div>
            ))}
          </div>
        )}

        {/* TAB 5: IMMUTABLE AUDIT LOG */}
        {tab === "audit" && (
          <div>
            <h4 style={{ margin: "0 0 0.45rem 0" }}>Project Audit Trail ({auditEntries.length})</h4>
            {auditEntries.map((a) => (
              <div key={a.id} className="assist-card" style={{ fontSize: "0.75rem" }}>
                <strong>{a.action}</strong> • {a.entity_type}
                <div style={{ color: "var(--text-muted)" }}>{a.created_at}</div>
              </div>
            ))}
          </div>
        )}
      </div>
    </aside>
  );
};
