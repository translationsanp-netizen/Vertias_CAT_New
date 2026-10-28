import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  ArrowLeft,
  CheckCircle2,
  Eye,
  Keyboard,
  RefreshCw,
  Search,
  Send,
  X,
} from "lucide-react";
import { api } from "../api/client";
import { useRouter } from "../router";
import { ApiClientError } from "../types/cat";
import type {
  DocumentSummary,
  ProjectDetail,
  SegmentAssistanceResponse,
  SegmentDto,
  UserRole,
} from "../types/cat";
import { findMissingCanonicalTags, makeIdempotencyKey } from "../utils/tags";
import { formatWorkflowLabel, workflowBadgeClass } from "./DashboardAndMyWork";
import { DockTab, RightDock } from "./RightDock";
import { ActiveSaveState, SegmentGrid } from "./SegmentGrid";

interface CatEditorViewProps {
  projectId: string;
  documentId: string;
  currentRole: UserRole;
  defaultAutoPropagate?: boolean;
}

export const CatEditorView: React.FC<CatEditorViewProps> = ({
  projectId,
  documentId,
  currentRole,
  defaultAutoPropagate = true,
}) => {
  const { navigate, searchParams } = useRouter();
  const [project, setProject] = useState<ProjectDetail | null>(null);
  const [docMeta, setDocMeta] = useState<DocumentSummary | null>(null);
  const [segments, setSegments] = useState<SegmentDto[]>([]);
  const [totalInDoc, setTotalInDoc] = useState(0);
  const [matchedCount, setMatchedCount] = useState(0);

  // Filters
  const [searchFilter, setSearchFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState("all");
  const [storyFilter, setStoryFilter] = useState("all");
  const [qaFilter, setQaFilter] = useState("all");
  const [propagateReps, setPropagateReps] = useState(defaultAutoPropagate);

  // Active segment & editing state
  const [activeSegmentId, setActiveSegmentId] = useState<string | null>(null);
  const [draftText, setDraftText] = useState("");
  const [saveState, setSaveState] = useState<ActiveSaveState>("saved");
  const [statusBanner, setStatusBanner] = useState<string | null>(null);
  const [assistance, setAssistance] = useState<SegmentAssistanceResponse | null>(null);
  const [dockTab, setDockTab] = useState<DockTab>("matches");
  const [shortcutsOpen, setShortcutsOpen] = useState(false);

  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const concordanceInputRef = useRef<HTMLInputElement | null>(null);

  const activeSegment = segments.find((s) => s.id === activeSegmentId) || null;

  const loadWorkspace = useCallback(
    async (preserveSelection = true) => {
      const [proj, doc, segRes] = await Promise.all([
        api.getProject(projectId),
        api.getDocument(documentId),
        api.querySegments(documentId, {
          search: searchFilter,
          status: statusFilter,
          story: storyFilter,
          qa: qaFilter,
          limit: 1500,
        }),
      ]);
      setProject(proj);
      setDocMeta(doc);
      setSegments(segRes.items);
      setTotalInDoc(segRes.total_in_document);
      setMatchedCount(segRes.matched_count);

      if (segRes.items.length > 0) {
        const requestedOrd = Number(searchParams.get("seg") || "0");
        const requestedSeg = requestedOrd
          ? segRes.items.find((s) => s.ordinal === requestedOrd)
          : null;

        if (!preserveSelection || !activeSegmentId) {
          const targetSeg = requestedSeg || segRes.items[0];
          setActiveSegmentId(targetSeg.id);
          setDraftText(targetSeg.target_text);
          setSaveState(targetSeg.status === "locked" ? "locked" : "saved");
        } else {
          const updatedActive = segRes.items.find((s) => s.id === activeSegmentId);
          if (updatedActive && saveState !== "dirty") {
            setDraftText(updatedActive.target_text);
            setSaveState(updatedActive.status === "locked" ? "locked" : "saved");
          }
        }
      }
    },
    [
      projectId,
      documentId,
      searchFilter,
      statusFilter,
      storyFilter,
      qaFilter,
      activeSegmentId,
      saveState,
      searchParams,
    ]
  );

  useEffect(() => {
    void loadWorkspace(false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectId, documentId, searchFilter, statusFilter, storyFilter, qaFilter]);

  useEffect(() => {
    if (!activeSegmentId) {
      setAssistance(null);
      return;
    }
    void api.acquireLease(activeSegmentId).catch(() => undefined);
    void api
      .getSegmentAssistance(activeSegmentId)
      .then((res) => setAssistance(res))
      .catch(() => undefined);
  }, [activeSegmentId]);

  const selectSegment = useCallback((seg: SegmentDto) => {
    setActiveSegmentId(seg.id);
    setDraftText(seg.target_text);
    setSaveState(
      seg.status === "locked"
        ? "locked"
        : seg.has_blocking_qa
          ? "qa_blocked"
          : "saved"
    );
    setStatusBanner(null);
  }, []);

  const persistActiveSegment = useCallback(
    async (requestedStatus: "draft" | "confirmed", advanceOnSuccess: boolean) => {
      if (!activeSegment) return;
      setSaveState("saving");
      setStatusBanner(null);
      try {
        const res = await api.saveSegmentTarget(activeSegment.id, {
          target_text: draftText,
          status: requestedStatus,
          based_on_revision_no: activeSegment.current_revision_no,
          idempotency_key: makeIdempotencyKey(
            activeSegment.id,
            activeSegment.current_revision_no
          ),
          origin: "human",
          propagate_repetitions: requestedStatus === "confirmed" && propagateReps,
        });

        setSegments((prev) =>
          prev.map((s) => {
            if (s.id === res.segment.id) return res.segment;
            if (res.propagated_segment_ids.includes(s.id)) {
              return {
                ...s,
                target_text: res.segment.target_text,
                target_plain: res.segment.target_plain,
                status: "confirmed",
                current_revision_no: s.current_revision_no + 1,
              };
            }
            return s;
          })
        );

        const refreshedDoc = await api.getDocument(documentId);
        setDocMeta(refreshedDoc);
        setSaveState(res.segment.has_blocking_qa ? "qa_blocked" : "saved");

        if (advanceOnSuccess) {
          const curIdx = segments.findIndex((s) => s.id === activeSegment.id);
          const nextSeg =
            segments
              .slice(curIdx + 1)
              .find((s) => s.status !== "confirmed" && s.status !== "reviewed" && s.status !== "locked") ||
            segments[curIdx + 1];
          if (nextSeg) {
            selectSegment(nextSeg);
          }
        }
      } catch (err) {
        if (err instanceof ApiClientError) {
          if (err.status === 409) {
            setSaveState("conflict");
            setStatusBanner(
              `Revision conflict detected (${err.errorCode}): ${err.message} Reloading latest server state safely.`
            );
            return;
          }
          if (err.status === 422) {
            setSaveState("qa_blocked");
            setStatusBanner(err.message);
            const refreshed = await api.querySegments(documentId, {
              search: searchFilter,
              status: statusFilter,
              story: storyFilter,
              qa: qaFilter,
              limit: 1500,
            });
            setSegments(refreshed.items);
            return;
          }
          setStatusBanner(err.message);
        } else {
          setStatusBanner("Network error while saving segment.");
        }
        setSaveState("dirty");
      }
    },
    [
      activeSegment,
      draftText,
      propagateReps,
      documentId,
      segments,
      selectSegment,
      searchFilter,
      statusFilter,
      storyFilter,
      qaFilter,
    ]
  );

  const insertAtCursor = useCallback(
    (snippet: string) => {
      const el = textareaRef.current;
      if (!el) {
        setDraftText((prev) => prev + snippet);
        setSaveState("dirty");
        return;
      }
      const start = el.selectionStart ?? draftText.length;
      const end = el.selectionEnd ?? draftText.length;
      const next = draftText.slice(0, start) + snippet + draftText.slice(end);
      setDraftText(next);
      setSaveState("dirty");
      requestAnimationFrame(() => {
        el.focus();
        const pos = start + snippet.length;
        el.setSelectionRange(pos, pos);
      });
    },
    [draftText]
  );

  const handleInsertMissingTags = useCallback(() => {
    if (!activeSegment) return;
    const missing = findMissingCanonicalTags(activeSegment.inline_tags, draftText);
    if (missing.length === 0) return;
    insertAtCursor(missing.join(""));
  }, [activeSegment, draftText, insertAtCursor]);

  const handleCopySource = useCallback(() => {
    if (!activeSegment) return;
    setDraftText(activeSegment.source_text);
    setSaveState("dirty");
  }, [activeSegment]);

  // Professional CAT Keyboard Shortcuts
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      const mod = e.ctrlKey || e.metaKey;
      if (mod && e.key === "Enter") {
        e.preventDefault();
        void persistActiveSegment("confirmed", true);
        return;
      }
      if (mod && e.key.toLowerCase() === "s") {
        e.preventDefault();
        void persistActiveSegment("draft", false);
        return;
      }
      if (mod && e.shiftKey && e.key.toLowerCase() === "t") {
        e.preventDefault();
        if (activeSegment) {
          const missing = findMissingCanonicalTags(activeSegment.inline_tags, draftText);
          if (missing.length > 0) insertAtCursor(missing[0]);
        }
        return;
      }
      if (e.ctrlKey && e.key === "Insert") {
        e.preventDefault();
        handleCopySource();
        return;
      }
      if (e.altKey && (e.key === "ArrowDown" || e.key === "ArrowUp")) {
        e.preventDefault();
        if (!activeSegment) return;
        const idx = segments.findIndex((s) => s.id === activeSegment.id);
        const targetIdx = e.key === "ArrowDown" ? idx + 1 : idx - 1;
        if (targetIdx >= 0 && targetIdx < segments.length) {
          selectSegment(segments[targetIdx]);
        }
        return;
      }
      if (mod && ["1", "2", "3", "4", "5"].includes(e.key)) {
        const matchIdx = Number(e.key) - 1;
        const m = assistance?.tm_matches[matchIdx];
        if (m) {
          e.preventDefault();
          setDraftText(m.target_text);
          setSaveState("dirty");
        }
        return;
      }
      if (mod && e.shiftKey && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setDockTab("concordance");
        setTimeout(() => concordanceInputRef.current?.focus(), 40);
        return;
      }
      if (e.key === "F1" || (e.key === "?" && document.activeElement?.tagName !== "TEXTAREA" && document.activeElement?.tagName !== "INPUT")) {
        e.preventDefault();
        setShortcutsOpen((v) => !v);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [
    persistActiveSegment,
    activeSegment,
    draftText,
    insertAtCursor,
    handleCopySource,
    segments,
    selectSegment,
    assistance,
  ]);

  const saveStateLabel: Record<ActiveSaveState, string> = {
    saved: "Saved",
    dirty: "Unsaved Draft",
    saving: "Saving…",
    qa_blocked: "Blocked by QA",
    conflict: "Revision Conflict",
    locked: "Locked",
  };

  const saveStateBadge: Record<ActiveSaveState, string> = {
    saved: "badge badge-success",
    dirty: "badge badge-warning",
    saving: "badge badge-blue",
    qa_blocked: "badge badge-danger",
    conflict: "badge badge-danger",
    locked: "badge badge-navy",
  };

  return (
    <div className="cat-workbench">
      {/* Compact Single-Row CAT Toolbar */}
      <div className="cat-toolbar">
        <div style={{ display: "flex", alignItems: "center", gap: 8, minWidth: 0 }}>
          <button
            type="button"
            className="btn btn-xs"
            onClick={() => navigate(`/projects/${projectId}`)}
          >
            <ArrowLeft size={12} /> Project
          </button>
          <strong style={{ whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>
            {docMeta?.filename || "Loading document…"}
          </strong>
          {docMeta && <span className="badge">v{docMeta.version_number}</span>}
          {docMeta && (
            <span className="badge badge-blue">
              {docMeta.source_locale} → {docMeta.target_locale}
              {docMeta.target_rtl ? " (RTL)" : ""}
            </span>
          )}
          {docMeta && (
            <span className={workflowBadgeClass(docMeta.workflow_status)}>
              {formatWorkflowLabel(docMeta.workflow_status)}
            </span>
          )}
        </div>

        <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
          {docMeta && (
            <span style={{ fontSize: 12, color: "var(--text-secondary)" }}>
              <strong>{docMeta.completion_pct}%</strong> ({docMeta.confirmed_words}/{docMeta.total_words} words)
            </span>
          )}

          <span data-testid="active-save-state" className={saveStateBadge[saveState]}>
            {saveStateLabel[saveState]}
          </span>

          {docMeta && docMeta.workflow_status === "in_translation" && (
            <button
              type="button"
              className="btn btn-xs"
              onClick={async () => {
                await api.transitionDocumentWorkflow(documentId, "in_review");
                await loadWorkspace(true);
              }}
            >
              <Send size={11} /> Submit for Review
            </button>
          )}

          {docMeta &&
            docMeta.workflow_status === "in_review" &&
            (currentRole === "reviewer" || currentRole === "pm" || currentRole === "admin") && (
              <button
                type="button"
                className="btn btn-secondary btn-xs"
                onClick={async () => {
                  try {
                    await api.transitionDocumentWorkflow(documentId, "approved");
                    await loadWorkspace(true);
                  } catch (err) {
                    setStatusBanner(err instanceof Error ? err.message : "Approval blocked by QA.");
                  }
                }}
              >
                <CheckCircle2 size={12} /> Approve Document
              </button>
            )}

          <button
            type="button"
            className="btn btn-xs"
            onClick={() => navigate(`/projects/${projectId}/documents/${documentId}/preview`)}
          >
            <Eye size={12} /> Document Preview
          </button>

          <button
            type="button"
            className="btn btn-xs"
            onClick={() => setShortcutsOpen(true)}
            title="Keyboard shortcuts reference (?)"
          >
            <Keyboard size={12} /> Shortcuts
          </button>
        </div>
      </div>

      {/* Compact Filter & Dual-Counter Bar */}
      <div className="cat-filter-strip">
        <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
          <div style={{ position: "relative", width: 210 }}>
            <Search size={12} style={{ position: "absolute", left: 8, top: 8, color: "var(--text-muted)" }} />
            <input
              className="input"
              style={{ height: 27, paddingLeft: 25, fontSize: 12 }}
              placeholder="Filter source or target…"
              value={searchFilter}
              onChange={(e) => setSearchFilter(e.target.value)}
            />
          </div>

          <select
            aria-label="Segment status filter"
            className="select"
            style={{ height: 27, width: 132, fontSize: 12 }}
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
          >
            <option value="all">All Statuses</option>
            <option value="untranslated">Untranslated</option>
            <option value="draft">Draft</option>
            <option value="confirmed">Confirmed</option>
            <option value="reviewed">Reviewed</option>
            <option value="locked">Locked</option>
          </select>

          <select
            aria-label="Document structure filter"
            className="select"
            style={{ height: 27, width: 132, fontSize: 12 }}
            value={storyFilter}
            onChange={(e) => setStoryFilter(e.target.value)}
          >
            <option value="all">All Parts</option>
            <option value="body">Main Body</option>
            <option value="header">Headers</option>
            <option value="footer">Footers</option>
            <option value="footnotes">Footnotes</option>
            <option value="comments">Comments</option>
          </select>

          <select
            aria-label="QA issue filter"
            className="select"
            style={{ height: 27, width: 132, fontSize: 12 }}
            value={qaFilter}
            onChange={(e) => setQaFilter(e.target.value)}
          >
            <option value="all">All QA States</option>
            <option value="errors">Blocking Errors</option>
            <option value="warnings">Warnings</option>
          </select>

          <label style={{ display: "inline-flex", alignItems: "center", gap: 4, fontSize: 11.5, color: "var(--text-secondary)" }}>
            <input
              type="checkbox"
              checked={propagateReps}
              onChange={(e) => setPropagateReps(e.target.checked)}
            />
            Auto-propagate repetitions
          </label>
        </div>

        <div style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 11.5, color: "var(--text-secondary)" }}>
          <span>
            Showing <strong>{matchedCount}</strong> of <strong>{totalInDoc}</strong> segments
          </span>
          <button
            type="button"
            className="btn btn-xs"
            onClick={() => void loadWorkspace(true)}
            title="Refresh segments"
          >
            <RefreshCw size={11} />
          </button>
        </div>
      </div>

      {statusBanner && (
        <div className="banner banner-error" style={{ margin: "6px 12px 0", padding: "6px 12px" }}>
          <span>{statusBanner}</span>
          <button type="button" className="btn btn-xs" onClick={() => setStatusBanner(null)}>
            Dismiss
          </button>
        </div>
      )}

      {/* Main Split Workbench: Dense Tabular Grid + Context Assistance Dock */}
      <div className="cat-split-pane">
        <SegmentGrid
          segments={segments}
          activeSegmentId={activeSegmentId}
          draftText={draftText}
          saveState={saveState}
          sourceLocale={docMeta?.source_locale || "en-US"}
          targetLocale={docMeta?.target_locale || "fa-AF"}
          sourceRtl={Boolean(docMeta?.source_rtl)}
          targetRtl={Boolean(docMeta?.target_rtl)}
          currentRole={currentRole}
          onSelectSegment={selectSegment}
          onChangeDraft={(val) => {
            setDraftText(val);
            setSaveState("dirty");
          }}
          onInsertAtCursor={insertAtCursor}
          onConfirmAndNext={() => void persistActiveSegment("confirmed", true)}
          onSaveDraft={() => void persistActiveSegment("draft", false)}
          onCopySourceToTarget={handleCopySource}
          onInsertMissingTags={handleInsertMissingTags}
          onReviewerAction={async (segId, action) => {
            try {
              await api.reviewSegmentAction(segId, action);
              await loadWorkspace(true);
            } catch (err) {
              setStatusBanner(err instanceof Error ? err.message : "Review action failed.");
            }
          }}
          textareaRef={textareaRef}
        />

        <RightDock
          activeTab={dockTab}
          onChangeTab={setDockTab}
          activeSegment={activeSegment}
          assistance={assistance}
          primaryTmId={project?.primary_tm_id || null}
          documentId={documentId}
          currentRole={currentRole}
          onApplyTmTranslation={(txt) => {
            setDraftText(txt);
            setSaveState("dirty");
          }}
          onInsertTermText={insertAtCursor}
          onJumpToSegmentId={(segId) => {
            const found = segments.find((s) => s.id === segId);
            if (found) selectSegment(found);
          }}
          onDocumentMutated={async () => {
            await loadWorkspace(true);
          }}
          concordanceInputRef={concordanceInputRef}
        />
      </div>

      {/* Keyboard Shortcut Reference Modal */}
      {shortcutsOpen && (
        <div className="modal-backdrop" onClick={() => setShortcutsOpen(false)}>
          <div className="modal-dialog" style={{ maxWidth: 500 }} onClick={(e) => e.stopPropagation()}>
            <div className="card-header">
              <h2 className="card-title">CAT Editor Keyboard Shortcuts</h2>
              <button type="button" className="btn btn-xs" onClick={() => setShortcutsOpen(false)}>
                <X size={14} />
              </button>
            </div>
            <div className="card-body">
              <table className="data-table">
                <tbody>
                  {[
                    ["Ctrl + Enter", "Confirm segment, update TM & advance to next"],
                    ["Ctrl + S", "Save active segment as unconfirmed Draft"],
                    ["Alt + Down / Alt + Up", "Navigate to next / previous segment"],
                    ["Ctrl + Insert", "Copy source text (including inline tags) to target"],
                    ["Ctrl + Shift + T", "Insert next missing inline tag at cursor"],
                    ["Ctrl + 1 .. 5", "Apply Translation Memory match #1 .. #5"],
                    ["Ctrl + Shift + K", "Open & focus TM Concordance search"],
                    ["Ctrl + K", "Global workspace search"],
                    ["F1 / ?", "Open Keyboard Shortcut Reference"],
                  ].map(([keys, desc]) => (
                    <tr key={keys}>
                      <td>
                        <span className="kbd">{keys}</span>
                      </td>
                      <td>{desc}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
