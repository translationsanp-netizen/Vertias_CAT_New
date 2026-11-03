import React, { useEffect, useState } from "react";
import {
  CheckCircle2,
  Database,
  Download,
  FileCheck2,
  History,
  MessageSquare,
  Plus,
  RefreshCw,
  Search,
  Send,
  ShieldAlert,
} from "lucide-react";
import { api, downloadAuthenticatedFile } from "../api/client";
import type {
  DocumentQaSummary,
  ExportDeliveryItem,
  ExportDocxResponse,
  SegmentAssistanceResponse,
  SegmentCommentItem,
  SegmentDto,
  UserRole,
} from "../types/cat";

export type DockTab = "matches" | "concordance" | "comments" | "qa_export" | "history";

interface RightDockProps {
  activeTab: DockTab;
  onChangeTab: (tab: DockTab) => void;
  activeSegment: SegmentDto | null;
  assistance: SegmentAssistanceResponse | null;
  projectId?: string;
  primaryTmId: string | null;
  documentId: string;
  currentRole: UserRole;
  quickTermOpen?: boolean;
  onToggleQuickTerm?: (open: boolean) => void;
  onRefreshAssistance?: () => Promise<void>;
  onApplyTmTranslation: (targetText: string) => void;
  onInsertTermText: (termText: string) => void;
  onJumpToSegmentId: (segmentId: string) => void;
  onDocumentMutated: () => Promise<void>;
  concordanceInputRef: React.MutableRefObject<HTMLInputElement | null>;
}

export const RightDock: React.FC<RightDockProps> = ({
  activeTab,
  onChangeTab,
  activeSegment,
  assistance,
  projectId,
  primaryTmId,
  documentId,
  currentRole,
  quickTermOpen = false,
  onToggleQuickTerm,
  onRefreshAssistance,
  onApplyTmTranslation,
  onInsertTermText,
  onJumpToSegmentId,
  onDocumentMutated,
  concordanceInputRef,
}) => {
  // Concordance state
  const [concQuery, setConcQuery] = useState("");
  const [concSide, setConcSide] = useState<"source" | "target" | "both">("both");
  const [concHits, setConcHits] = useState<
    Array<{
      entry_id: string;
      tm_name?: string;
      matched_side?: string;
      source_plain: string;
      target_plain: string;
    }>
  >([]);
  const [concSearched, setConcSearched] = useState(false);

  // Quick Add Term state
  const [localQuickTermOpen, setLocalQuickTermOpen] = useState(false);
  const [qtSource, setQtSource] = useState("");
  const [qtTarget, setQtTarget] = useState("");
  const [qtStatus, setQtStatus] = useState<"preferred" | "admitted" | "forbidden">("preferred");
  const [qtNote, setQtNote] = useState("");
  const [qtSaving, setQtSaving] = useState(false);
  const [qtFeedback, setQtFeedback] = useState<string | null>(null);

  const isQuickTermVisible = onToggleQuickTerm ? quickTermOpen : localQuickTermOpen;
  const setQuickTermVisible = (v: boolean) => {
    if (onToggleQuickTerm) onToggleQuickTerm(v);
    else setLocalQuickTermOpen(v);
  };

  // Segment comments state
  const [comments, setComments] = useState<SegmentCommentItem[]>([]);
  const [commentBody, setCommentBody] = useState("");
  const [commentKind, setCommentKind] = useState<SegmentCommentItem["comment_kind"]>("comment");

  // Document QA & Export state
  const [qaSummary, setQaSummary] = useState<DocumentQaSummary | null>(null);
  const [deliveries, setDeliveries] = useState<ExportDeliveryItem[]>([]);
  const [overrideReasonById, setOverrideReasonById] = useState<Record<string, string>>({});
  const [requireAllConfirmed, setRequireAllConfirmed] = useState(false);
  const [exportResult, setExportResult] = useState<ExportDocxResponse | null>(null);
  const [xliffResult, setXliffResult] = useState<{
    export_filename: string;
    download_url: string;
  } | null>(null);
  const [exportError, setExportError] = useState<string | null>(null);
  const [exporting, setExporting] = useState(false);
  const [downloadingKey, setDownloadingKey] = useState<string | null>(null);

  const canReview = currentRole === "reviewer" || currentRole === "pm" || currentRole === "admin";

  useEffect(() => {
    if (!activeSegment || activeTab !== "comments") return;
    void api.listSegmentComments(activeSegment.id).then((r) => setComments(r.items));
  }, [activeSegment, activeTab]);

  const loadQaAndDeliveries = async () => {
    const [qa, deliv] = await Promise.all([
      api.getDocumentQa(documentId),
      api.listDocumentDeliveries(documentId),
    ]);
    setQaSummary(qa);
    setDeliveries(deliv.items);
  };

  useEffect(() => {
    if (activeTab === "qa_export") {
      void loadQaAndDeliveries();
    }
  }, [activeTab, documentId]);

  const handleConcordanceSearch = async (e: React.FormEvent) => {
    e.preventDefault();
    const q = concQuery.trim();
    if (!q) return;
    if (projectId) {
      const res = await api.searchProjectConcordance(projectId, q, concSide);
      setConcHits(res.items);
      setConcSearched(true);
    } else if (primaryTmId) {
      const res = await api.searchConcordance(primaryTmId, q, concSide);
      setConcHits(res.items);
      setConcSearched(true);
    }
  };

  const handleQuickAddTerm = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!projectId || !qtSource.trim() || !qtTarget.trim()) return;
    setQtSaving(true);
    setQtFeedback(null);
    try {
      const created = await api.quickAddProjectTerm(projectId, {
        source_term: qtSource.trim(),
        target_term: qtTarget.trim(),
        target_status: qtStatus,
        note: qtNote.trim(),
      });
      setQtSource("");
      setQtTarget("");
      setQtNote("");
      setQtFeedback(`Added '${created.source_term}' → '${created.target_term}'`);
      setQuickTermVisible(false);
      if (onRefreshAssistance) {
        await onRefreshAssistance();
      }
    } catch (err) {
      setQtFeedback(err instanceof Error ? err.message : "Could not add term.");
    } finally {
      setQtSaving(false);
    }
  };

  const renderHighlightedSubstring = (text: string, needle: string) => {
    const clean = needle.trim();
    if (!clean || !text) return text;
    const escaped = clean.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    const parts = text.split(new RegExp(`(${escaped})`, "gi"));
    if (parts.length <= 1) return text;
    return parts.map((p, idx) =>
      p.toLowerCase() === clean.toLowerCase() ? (
        <mark
          key={idx}
          style={{
            background: "var(--warning-bg)",
            color: "var(--text-primary)",
            padding: "0 2px",
            borderRadius: 2,
          }}
        >
          {p}
        </mark>
      ) : (
        <React.Fragment key={idx}>{p}</React.Fragment>
      )
    );
  };

  const handleAddComment = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!activeSegment || !commentBody.trim()) return;
    await api.addSegmentComment(activeSegment.id, commentKind, commentBody.trim());
    setCommentBody("");
    const updated = await api.listSegmentComments(activeSegment.id);
    setComments(updated.items);
    await onDocumentMutated();
  };

  const handleExportDocx = async () => {
    setExporting(true);
    setExportError(null);
    try {
      const res = await api.exportDocx(documentId, requireAllConfirmed);
      setExportResult(res);
      await loadQaAndDeliveries();
    } catch (err) {
      setExportError(err instanceof Error ? err.message : "DOCX reconstruction failed.");
    } finally {
      setExporting(false);
    }
  };

  const handleDownloadFile = async (
    key: string,
    downloadPath: string,
    fallbackFilename: string,
    expectedExtension: string
  ) => {
    setDownloadingKey(key);
    setExportError(null);
    try {
      await downloadAuthenticatedFile(downloadPath, {
        fallbackFilename,
        expectedExtension,
      });
    } catch (err) {
      setExportError(err instanceof Error ? err.message : "File download failed.");
    } finally {
      setDownloadingKey(null);
    }
  };

  const handleExportXliff = async () => {
    setExporting(true);
    setExportError(null);
    try {
      const res = await api.exportXliff(documentId);
      setXliffResult(res);
      await loadQaAndDeliveries();
    } catch (err) {
      setExportError(err instanceof Error ? err.message : "XLIFF export failed.");
    } finally {
      setExporting(false);
    }
  };

  return (
    <aside className="cat-dock" aria-label="Translation Assistance & QA Dock">
      <div className="cat-dock-tabs" role="tablist">
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === "matches"}
          className={`cat-dock-tab ${activeTab === "matches" ? "active" : ""}`}
          onClick={() => onChangeTab("matches")}
        >
          <Database size={12} /> Matches
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === "concordance"}
          className={`cat-dock-tab ${activeTab === "concordance" ? "active" : ""}`}
          onClick={() => onChangeTab("concordance")}
        >
          <Search size={12} /> Concordance
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === "comments"}
          className={`cat-dock-tab ${activeTab === "comments" ? "active" : ""}`}
          onClick={() => onChangeTab("comments")}
        >
          <MessageSquare size={12} /> Comments
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === "qa_export"}
          className={`cat-dock-tab ${activeTab === "qa_export" ? "active" : ""}`}
          onClick={() => onChangeTab("qa_export")}
        >
          <ShieldAlert size={12} /> QA & Export
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === "history"}
          className={`cat-dock-tab ${activeTab === "history" ? "active" : ""}`}
          onClick={() => onChangeTab("history")}
        >
          <History size={12} /> History
        </button>
      </div>

      <div className="cat-dock-body">
        {/* 1. TM MATCHES & TERMINOLOGY RECOGNITION */}
        {activeTab === "matches" && (
          <>
            <div className="card">
              <div className="card-header" style={{ padding: "8px 12px" }}>
                <strong style={{ fontSize: 12 }}>Translation Memory Matches</strong>
                <span style={{ fontSize: 11, color: "var(--text-secondary)" }}>Ctrl+1..5</span>
              </div>
              <div className="card-body" style={{ padding: 10 }}>
                {!assistance || assistance.tm_matches.length === 0 ? (
                  <div style={{ fontSize: 12, color: "var(--text-secondary)" }}>
                    No TM matches for this segment yet. Confirming segments automatically indexes them into the writable Project TM.
                  </div>
                ) : (
                  assistance.tm_matches.map((m, i) => {
                    const tierLabel =
                      m.match_Tier === "context_101"
                        ? "101% Context"
                        : m.match_Tier === "exact_100"
                          ? "100% Exact"
                          : m.match_Tier === "exact_tag_mismatch"
                            ? "99% Tag Diff"
                            : `${m.score}% Fuzzy`;
                    const hasDiff =
                      m.score < 100 && m.diff_tokens && m.diff_tokens.length > 0;
                    return (
                      <div
                        key={m.entry_id}
                        data-testid={`tm-match-card-${i}`}
                        style={{
                          padding: "7px 8px",
                          border: "1px solid var(--border)",
                          borderRadius: 6,
                          marginBottom: 6,
                          background: "var(--bg-subtle)",
                        }}
                      >
                        <div
                          style={{
                            display: "flex",
                            justifyContent: "space-between",
                            alignItems: "center",
                            gap: 4,
                            marginBottom: 4,
                            flexWrap: "wrap",
                          }}
                        >
                          <div style={{ display: "inline-flex", gap: 4, alignItems: "center", flexWrap: "wrap" }}>
                            <span
                              className={
                                m.score >= 100 ? "badge badge-success" : "badge badge-warning"
                              }
                            >
                              {tierLabel}
                            </span>
                            {m.tm_name && (
                              <span
                                className="badge"
                                style={{ fontSize: 10 }}
                                title={m.is_writable_tm ? "Writable Project TM" : "Reference Read-Only TM"}
                              >
                                {m.tm_name}
                                {(m.penalty_applied ?? 0) > 0 ? ` (-${m.penalty_applied}%)` : ""}
                              </span>
                            )}
                          </div>
                          <button
                            type="button"
                            className="btn btn-xs"
                            onClick={() => onApplyTmTranslation(m.target_text)}
                          >
                            Apply (Ctrl+{i + 1})
                          </button>
                        </div>
                        <div
                          data-testid={`tm-match-source-${i}`}
                          style={{ fontSize: 11.5, color: "var(--text-secondary)", lineHeight: 1.4 }}
                        >
                          {hasDiff
                            ? m.diff_tokens!.map((dt, dIdx) =>
                                dt.op === "delete" ? (
                                  <span key={dIdx} className="tm-diff-del" title="Removed from TM source">
                                    {dt.text}
                                  </span>
                                ) : dt.op === "insert" ? (
                                  <span key={dIdx} className="tm-diff-ins" title="Added in active segment">
                                    {dt.text}
                                  </span>
                                ) : (
                                  <React.Fragment key={dIdx}>{dt.text}</React.Fragment>
                                )
                              )
                            : m.source_plain}
                        </div>
                        <div style={{ fontSize: 12.5, fontWeight: 600, marginTop: 3 }}>
                          {m.target_text}
                        </div>
                        {m.explanations && m.explanations.length > 0 && (
                          <div style={{ display: "flex", gap: 4, flexWrap: "wrap", marginTop: 4 }}>
                            {m.explanations.map((ex, exIdx) => (
                              <span
                                key={exIdx}
                                style={{
                                  fontSize: 10,
                                  color: "var(--text-muted)",
                                  background: "var(--bg-surface)",
                                  border: "1px solid var(--border)",
                                  borderRadius: 3,
                                  padding: "0 5px",
                                }}
                              >
                                {ex}
                              </span>
                            ))}
                          </div>
                        )}
                      </div>
                    );
                  })
                )}
              </div>
            </div>

            <div className="card">
              <div className="card-header" style={{ padding: "8px 12px" }}>
                <strong style={{ fontSize: 12 }}>Recognized Terminology</strong>
                {projectId && (
                  <button
                    type="button"
                    data-testid="toggle-quick-term-btn"
                    className="btn btn-xs"
                    title="Quickly add a glossary concept to the Project Termbase (Ctrl+Shift+A)"
                    onClick={() => setQuickTermVisible(!isQuickTermVisible)}
                  >
                    <Plus size={11} /> Quick Term
                  </button>
                )}
              </div>
              <div className="card-body" style={{ padding: 10 }}>
                {qtFeedback && (
                  <div
                    style={{
                      fontSize: 11,
                      padding: "4px 7px",
                      marginBottom: 8,
                      borderRadius: 4,
                      background: "var(--success-bg)",
                      border: "1px solid var(--success-border)",
                    }}
                  >
                    {qtFeedback}
                  </div>
                )}

                {isQuickTermVisible && projectId && (
                  <form
                    data-testid="quick-add-term-form"
                    onSubmit={handleQuickAddTerm}
                    style={{
                      padding: 8,
                      marginBottom: 10,
                      borderRadius: 6,
                      border: "1px solid var(--border-strong)",
                      background: "var(--bg-subtle)",
                      display: "flex",
                      flexDirection: "column",
                      gap: 6,
                    }}
                  >
                    <div style={{ fontSize: 11, fontWeight: 600 }}>Add Concept to Project Termbase</div>
                    <input
                      aria-label="Quick term source"
                      className="input"
                      style={{ height: 27, fontSize: 12 }}
                      placeholder="Source term…"
                      value={qtSource}
                      onChange={(e) => setQtSource(e.target.value)}
                      required
                    />
                    <input
                      aria-label="Quick term target"
                      className="input"
                      style={{ height: 27, fontSize: 12 }}
                      placeholder="Target term…"
                      value={qtTarget}
                      onChange={(e) => setQtTarget(e.target.value)}
                      required
                    />
                    <div style={{ display: "flex", gap: 6 }}>
                      <select
                        aria-label="Quick term status"
                        className="select"
                        style={{ height: 27, fontSize: 11.5 }}
                        value={qtStatus}
                        onChange={(e) =>
                          setQtStatus(e.target.value as "preferred" | "admitted" | "forbidden")
                        }
                      >
                        <option value="preferred">Preferred</option>
                        <option value="admitted">Admitted</option>
                        <option value="forbidden">Forbidden (Do Not Use)</option>
                      </select>
                      <input
                        aria-label="Quick term note"
                        className="input"
                        style={{ height: 27, fontSize: 11.5 }}
                        placeholder="Usage note (optional)"
                        value={qtNote}
                        onChange={(e) => setQtNote(e.target.value)}
                      />
                    </div>
                    <div style={{ display: "flex", justifyContent: "flex-end", gap: 6 }}>
                      <button
                        type="button"
                        className="btn btn-xs"
                        onClick={() => setQuickTermVisible(false)}
                      >
                        Cancel
                      </button>
                      <button type="submit" className="btn btn-primary btn-xs" disabled={qtSaving}>
                        {qtSaving ? "Saving…" : "Save Term"}
                      </button>
                    </div>
                  </form>
                )}

                {!assistance || assistance.term_hits.length === 0 ? (
                  <div style={{ fontSize: 12, color: "var(--text-secondary)" }}>
                    No glossary terms matched in active source segment.
                  </div>
                ) : (
                  assistance.term_hits.map((hit) => (
                    <div
                      key={hit.concept_id}
                      data-testid={`recognized-term-card-${hit.concept_id}`}
                      style={{
                        padding: "7px 8px",
                        border: "1px solid var(--border)",
                        borderRadius: 6,
                        marginBottom: 6,
                      }}
                    >
                      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 4 }}>
                        <div style={{ fontSize: 12, fontWeight: 600 }}>{hit.source_term}</div>
                        {(hit.domain || hit.termbase_name) && (
                          <span className="badge" style={{ fontSize: 9.5 }}>
                            {hit.domain || hit.termbase_name}
                          </span>
                        )}
                      </div>
                      {hit.definition && (
                        <div style={{ fontSize: 11, color: "var(--text-secondary)", marginTop: 2 }}>
                          {hit.definition}
                        </div>
                      )}
                      <div style={{ display: "flex", flexWrap: "wrap", gap: 4, marginTop: 5 }}>
                        {hit.target_terms.map((tt, idx) => (
                          <button
                            key={`${hit.concept_id}-${idx}`}
                            type="button"
                            className={`btn btn-xs ${
                              tt.status === "forbidden" ? "btn-danger" : "btn-secondary"
                            }`}
                            disabled={tt.status === "forbidden"}
                            onClick={() => onInsertTermText(tt.term_text)}
                            title={
                              tt.status === "forbidden"
                                ? `Forbidden term — do not use${tt.note ? `: ${tt.note}` : ""}`
                                : `Click to insert target term at cursor${tt.note ? ` (${tt.note})` : ""}`
                            }
                          >
                            {tt.term_text} ({tt.status})
                          </button>
                        ))}
                      </div>
                    </div>
                  ))
                )}
              </div>
            </div>
          </>
        )}

        {/* 2. CONCORDANCE SEARCH */}
        {activeTab === "concordance" && (
          <div className="card">
            <div className="card-header" style={{ padding: "8px 12px" }}>
              <strong style={{ fontSize: 12 }}>TM Concordance Search</strong>
              <span style={{ fontSize: 10.5, color: "var(--text-secondary)" }}>Multi-TM</span>
            </div>
            <div className="card-body" style={{ padding: 10 }}>
              <form onSubmit={handleConcordanceSearch} style={{ display: "flex", flexDirection: "column", gap: 6, marginBottom: 10 }}>
                <input
                  ref={concordanceInputRef}
                  className="input"
                  placeholder="Phrase or term in source or target…"
                  value={concQuery}
                  onChange={(e) => setConcQuery(e.target.value)}
                />
                <div style={{ display: "flex", gap: 6 }}>
                  <select
                    aria-label="Concordance side"
                    className="select"
                    value={concSide}
                    onChange={(e) => setConcSide(e.target.value as "source" | "target" | "both")}
                  >
                    <option value="both">Source & Target</option>
                    <option value="source">Source Only</option>
                    <option value="target">Target Only</option>
                  </select>
                  <button type="submit" className="btn btn-primary">
                    Search
                  </button>
                </div>
              </form>

              {concSearched && concHits.length === 0 && (
                <div style={{ fontSize: 12, color: "var(--text-secondary)" }}>
                  No concordance hits found for "{concQuery.trim()}".
                </div>
              )}

              {concHits.map((h, cIdx) => (
                <div
                  key={h.entry_id || `conc-${cIdx}`}
                  style={{
                    padding: "7px 0",
                    borderBottom: "1px solid var(--border)",
                    fontSize: 12,
                  }}
                >
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 2 }}>
                    <span style={{ fontSize: 10.5, color: "var(--text-muted)" }}>
                      {h.tm_name || "Project TM"}
                      {h.matched_side ? ` · ${h.matched_side}` : ""}
                    </span>
                    <button
                      type="button"
                      className="btn btn-xs"
                      onClick={() => onInsertTermText(h.target_plain)}
                      title="Insert concordance target text at cursor"
                    >
                      Insert
                    </button>
                  </div>
                  <div style={{ color: "var(--text-secondary)" }}>
                    {renderHighlightedSubstring(h.source_plain, concQuery)}
                  </div>
                  <div style={{ fontWeight: 600, marginTop: 2 }}>
                    {renderHighlightedSubstring(h.target_plain, concQuery)}
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}

        {/* 3. SEGMENT COMMENTS & REVIEWER FEEDBACK */}
        {activeTab === "comments" && (
          <div className="card">
            <div className="card-header" style={{ padding: "8px 12px" }}>
              <strong style={{ fontSize: 12 }}>
                Segment {activeSegment ? `#${activeSegment.ordinal}` : ""} Comments
              </strong>
            </div>
            <div className="card-body" style={{ padding: 10 }}>
              {!activeSegment ? (
                <div style={{ fontSize: 12, color: "var(--text-secondary)" }}>
                  Select a segment to view or add comments.
                </div>
              ) : (
                <>
                  <form onSubmit={handleAddComment} style={{ marginBottom: 12 }}>
                    <select
                      className="select"
                      style={{ marginBottom: 6 }}
                      value={commentKind}
                      onChange={(e) =>
                        setCommentKind(e.target.value as SegmentCommentItem["comment_kind"])
                      }
                    >
                      <option value="comment">General Note / Query</option>
                      <option value="issue">Source / Terminology Issue</option>
                      {canReview && <option value="review_feedback">Reviewer Feedback</option>}
                      {canReview && (
                        <option value="return_for_correction">
                          Return Segment for Correction (Reopens to Draft)
                        </option>
                      )}
                    </select>
                    <textarea
                      className="textarea"
                      rows={2}
                      placeholder="Write comment or reviewer instruction…"
                      value={commentBody}
                      onChange={(e) => setCommentBody(e.target.value)}
                      required
                    />
                    <button
                      type="submit"
                      className="btn btn-primary btn-xs"
                      style={{ marginTop: 6 }}
                    >
                      <Send size={11} /> Post Comment
                    </button>
                  </form>

                  {comments.length === 0 ? (
                    <div style={{ fontSize: 12, color: "var(--text-secondary)" }}>
                      No comments on this segment.
                    </div>
                  ) : (
                    comments.map((c) => (
                      <div
                        key={c.id}
                        style={{
                          padding: 8,
                          borderRadius: 6,
                          border: "1px solid var(--border)",
                          marginBottom: 6,
                          background: c.resolved ? "var(--bg-subtle)" : "#fff",
                          opacity: c.resolved ? 0.72 : 1,
                        }}
                      >
                        <div style={{ display: "flex", justifyContent: "space-between", fontSize: 11 }}>
                          <strong>
                            {c.author_name}{" "}
                            <span className="badge" style={{ fontSize: 9.5 }}>
                              {c.comment_kind.replace(/_/g, " ")}
                            </span>
                          </strong>
                          <button
                            type="button"
                            className="btn btn-xs"
                            onClick={async () => {
                              await api.resolveSegmentComment(c.id, !c.resolved);
                              const refreshed = await api.listSegmentComments(activeSegment.id);
                              setComments(refreshed.items);
                              await onDocumentMutated();
                            }}
                          >
                            {c.resolved ? "Reopen" : "Resolve"}
                          </button>
                        </div>
                        <div style={{ fontSize: 12, marginTop: 4 }}>{c.body}</div>
                      </div>
                    ))
                  )}
                </>
              )}
            </div>
          </div>
        )}

        {/* 4. DOCUMENT QA GATES & RECONSTRUCTED EXPORT */}
        {activeTab === "qa_export" && (
          <>
            <div className="card">
              <div className="card-header" style={{ padding: "8px 12px" }}>
                <strong style={{ fontSize: 12 }}>Document QA Gate</strong>
                <button
                  type="button"
                  className="btn btn-xs"
                  onClick={async () => {
                    await api.rerunDocumentQa(documentId);
                    await loadQaAndDeliveries();
                    await onDocumentMutated();
                  }}
                >
                  <RefreshCw size={11} /> Rerun QA
                </button>
              </div>
              <div className="card-body" style={{ padding: 10 }}>
                {qaSummary ? (
                  <>
                    <div style={{ display: "flex", gap: 6, marginBottom: 8, flexWrap: "wrap" }}>
                      <span
                        className={
                          qaSummary.total_open_errors === 0
                            ? "badge badge-success"
                            : "badge badge-danger"
                        }
                      >
                        {qaSummary.total_open_errors} errors
                      </span>
                      <span className="badge badge-warning">
                        {qaSummary.total_open_warnings} warnings
                      </span>
                    </div>

                    {qaSummary.findings.filter((f) => f.status === "open").slice(0, 20).map((f) => (
                      <div
                        key={f.id}
                        style={{
                          padding: 7,
                          border: "1px solid var(--border)",
                          borderRadius: 6,
                          marginBottom: 6,
                          fontSize: 11.5,
                        }}
                      >
                        <div style={{ display: "flex", justifyContent: "space-between" }}>
                          <button
                            type="button"
                            className="btn btn-xs"
                            onClick={() => onJumpToSegmentId(f.segment_id)}
                          >
                            Seg #{f.segment_ordinal} · {f.rule_id}
                          </button>
                          <span
                            className={
                              f.severity === "error" ? "badge badge-danger" : "badge badge-warning"
                            }
                          >
                            {f.severity}
                          </span>
                        </div>
                        <div style={{ marginTop: 4 }}>{f.message}</div>
                        {f.can_override && (
                          <div style={{ display: "flex", gap: 4, marginTop: 6 }}>
                            <input
                              className="input"
                              style={{ height: 25, fontSize: 11 }}
                              placeholder="Audit reason to override…"
                              value={overrideReasonById[f.id] || ""}
                              onChange={(e) =>
                                setOverrideReasonById((prev) => ({
                                  ...prev,
                                  [f.id]: e.target.value,
                                }))
                              }
                            />
                            <button
                              type="button"
                              className="btn btn-xs"
                              onClick={async () => {
                                const reason = (overrideReasonById[f.id] || "").trim();
                                if (reason.length < 3) return;
                                await api.overrideQaFinding(f.id, reason);
                                await loadQaAndDeliveries();
                                await onDocumentMutated();
                              }}
                            >
                              Override
                            </button>
                          </div>
                        )}
                      </div>
                    ))}
                  </>
                ) : (
                  <div style={{ fontSize: 12 }}>Loading QA summary…</div>
                )}
              </div>
            </div>

            <div className="card">
              <div className="card-header" style={{ padding: "8px 12px" }}>
                <strong style={{ fontSize: 12 }}>Validated Deliverable Export</strong>
              </div>
              <div className="card-body" style={{ padding: 10 }}>
                {exportError && <div className="banner banner-error">{exportError}</div>}

                <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 12, marginBottom: 10 }}>
                  <input
                    type="checkbox"
                    checked={requireAllConfirmed}
                    onChange={(e) => setRequireAllConfirmed(e.target.checked)}
                  />
                  Require 100% of segments confirmed before DOCX export
                </label>

                <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                  <button
                    type="button"
                    data-testid="export-docx-btn"
                    className="btn btn-primary"
                    disabled={exporting}
                    onClick={handleExportDocx}
                  >
                    <FileCheck2 size={14} />{" "}
                    {exporting ? "Reconstructing…" : "Export Reconstructed .docx"}
                  </button>
                  <button
                    type="button"
                    className="btn"
                    disabled={exporting}
                    onClick={handleExportXliff}
                  >
                    <Download size={14} /> Export Bilingual XLIFF 1.2 (.xlf)
                  </button>
                </div>

                {exportResult && (
                  <div className="banner banner-success" style={{ marginTop: 10, marginBottom: 0, flexDirection: "column" }}>
                    <div style={{ fontWeight: 600 }}>
                      <CheckCircle2 size={13} /> Validated OOXML Reconstructed ({exportResult.validation.xml_parts_checked} XML parts verified)
                    </div>
                    <button
                      type="button"
                      data-testid="download-docx-link"
                      className="btn btn-primary btn-xs"
                      disabled={downloadingKey === `docx:${exportResult.download_url}`}
                      onClick={() =>
                        void handleDownloadFile(
                          `docx:${exportResult.download_url}`,
                          exportResult.download_url,
                          exportResult.export_filename,
                          ".docx"
                        )
                      }
                    >
                      <Download size={12} /> Download {exportResult.export_filename}
                    </button>
                  </div>
                )}

                {xliffResult && (
                  <div className="banner banner-info" style={{ marginTop: 8, marginBottom: 0 }}>
                    <button
                      type="button"
                      data-testid="download-xliff-link"
                      className="btn btn-xs"
                      disabled={downloadingKey === `xlf:${xliffResult.download_url}`}
                      onClick={() =>
                        void handleDownloadFile(
                          `xlf:${xliffResult.download_url}`,
                          xliffResult.download_url,
                          xliffResult.export_filename,
                          ".xlf"
                        )
                      }
                    >
                      <Download size={12} /> Download {xliffResult.export_filename}
                    </button>
                  </div>
                )}

                {deliveries.length > 0 && (
                  <div style={{ marginTop: 12, borderTop: "1px solid var(--border)", paddingTop: 8 }}>
                    <div style={{ fontSize: 11, fontWeight: 600, color: "var(--text-secondary)", marginBottom: 4 }}>
                      Delivery Ledger ({deliveries.length})
                    </div>
                    {deliveries.slice(0, 4).map((d) => (
                      <div key={d.id} style={{ display: "flex", justifyContent: "space-between", alignItems: "center", fontSize: 11.5, padding: "3px 0" }}>
                        <span>
                          {d.export_format.toUpperCase()} · {d.exported_by_name}
                        </span>
                        <button
                          type="button"
                          className="btn btn-xs"
                          disabled={downloadingKey === `ledger:${d.id}`}
                          onClick={() =>
                            void handleDownloadFile(
                              `ledger:${d.id}`,
                              d.download_url,
                              d.filename,
                              d.export_format === "docx" ? ".docx" : ".xlf"
                            )
                          }
                        >
                          <Download size={11} /> Download
                        </button>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          </>
        )}

        {/* 5. SEGMENT REVISION LINEAGE */}
        {activeTab === "history" && (
          <div className="card">
            <div className="card-header" style={{ padding: "8px 12px" }}>
              <strong style={{ fontSize: 12 }}>Segment Revision History</strong>
            </div>
            <div className="card-body" style={{ padding: 10 }}>
              {!assistance || assistance.revisions.length === 0 ? (
                <div style={{ fontSize: 12, color: "var(--text-secondary)" }}>
                  No saved revisions for this segment yet.
                </div>
              ) : (
                assistance.revisions.map((r) => (
                  <div
                    key={r.revision_no}
                    style={{
                      padding: "7px 8px",
                      border: "1px solid var(--border)",
                      borderRadius: 6,
                      marginBottom: 6,
                      fontSize: 12,
                    }}
                  >
                    <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 3 }}>
                      <strong>
                        r{r.revision_no} · {r.status}
                      </strong>
                      <button
                        type="button"
                        className="btn btn-xs"
                        onClick={() => onApplyTmTranslation(r.target_text)}
                      >
                        Restore
                      </button>
                    </div>
                    <div>{r.target_text}</div>
                    <div style={{ fontSize: 11, color: "var(--text-secondary)", marginTop: 3 }}>
                      {r.author_name || "System"} · {r.origin}
                      {r.comment ? ` — ${r.comment}` : ""}
                    </div>
                  </div>
                ))
              )}
            </div>
          </div>
        )}
      </div>
    </aside>
  );
};
