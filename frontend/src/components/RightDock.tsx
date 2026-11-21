import React, { useEffect, useState } from "react";
import {
  AtSign,
  Bot,
  Check,
  CheckCircle2,
  CornerDownRight,
  Database,
  Download,
  FileCheck2,
  GitCompare,
  GitPullRequest,
  History,
  MessageSquare,
  Plus,
  RefreshCw,
  RotateCcw,
  Search,
  Send,
  ShieldAlert,
  ShieldCheck,
  X,
} from "lucide-react";
import { api, downloadAuthenticatedFile } from "../api/client";
import { formatDeliverableActionLabel, resolveFormatExtension } from "../types/cat";
import type {
  ActorSummary,
  DocumentQaSummary,
  MtProviderDto,
  MtTranslateResponse,
  ProjectMtConfigDto,
  DocumentReviewDecisionDto,
  DocumentRevisionCompareDto,
  DocumentRevisionTimelineItem,
  ExportDeliveryItem,
  ExportDocxResponse,
  SegmentAssistanceResponse,
  SegmentCommentItem,
  SegmentDto,
  SegmentRevisionCompareDto,
  TrackedChangeDto,
  UserRole,
} from "../types/cat";
import { tokenizeTaggedText } from "../utils/tags";

export type DockTab =
  | "matches"
  | "mt"
  | "concordance"
  | "comments"
  | "qa_export"
  | "quality"
  | "history";

interface RightDockProps {
  activeTab: DockTab;
  onChangeTab: (tab: DockTab) => void;
  activeSegment: SegmentDto | null;
  assistance: SegmentAssistanceResponse | null;
  projectId?: string;
  primaryTmId: string | null;
  documentId: string;
  documentFormat?: string | null;
  documentFilename?: string | null;
  currentRole: UserRole;
  quickTermOpen?: boolean;
  onToggleQuickTerm?: (open: boolean) => void;
  onRefreshAssistance?: () => Promise<void>;
  onApplyTmTranslation: (targetText: string) => void;
  onApplyMtSuggestion: (targetText: string) => void;
  onInsertTermText: (termText: string) => void;
  onJumpToSegmentId: (segmentId: string) => void;
  onInspectPdfPage?: (pageNumber: number, segmentOrdinal: number) => void;
  /** Phase 21 — the human MQM panel, rendered next to (never merged with) the deterministic QA panel. */
  qualityPanel?: React.ReactNode;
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
  documentFormat,
  documentFilename,
  currentRole,
  quickTermOpen = false,
  onToggleQuickTerm,
  onRefreshAssistance,
  onApplyTmTranslation,
  onApplyMtSuggestion,
  onInsertTermText,
  onJumpToSegmentId,
  onInspectPdfPage,
  qualityPanel,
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

  // Phase 5 — MT/LLM gateway state
  const [mtProviders, setMtProviders] = useState<MtProviderDto[]>([]);
  const [mtProviderId, setMtProviderId] = useState<string>("");
  const [mtSuggestion, setMtSuggestion] = useState<MtTranslateResponse | null>(null);
  const [mtBusy, setMtBusy] = useState(false);
  const [mtError, setMtError] = useState<string | null>(null);
  const [mtBatchBusy, setMtBatchBusy] = useState(false);
  const [mtBatchFeedback, setMtBatchFeedback] = useState<string | null>(null);
  const [mtConfig, setMtConfig] = useState<ProjectMtConfigDto | null>(null);
  const [mtConfigProvider, setMtConfigProvider] = useState<string>("");
  const [mtConfigEnabled, setMtConfigEnabled] = useState(true);
  const [mtConfigBusy, setMtConfigBusy] = useState(false);
  const [mtConfigFeedback, setMtConfigFeedback] = useState<string | null>(null);

  // Segment & Document comments + @mentions state
  const [commentScope, setCommentScope] = useState<"segment" | "document">("segment");
  const [comments, setComments] = useState<SegmentCommentItem[]>([]);
  const [docComments, setDocComments] = useState<SegmentCommentItem[]>([]);
  const [commentBody, setCommentBody] = useState("");
  const [commentKind, setCommentKind] = useState<SegmentCommentItem["comment_kind"]>("comment");
  const [mentionedUserIds, setMentionedUserIds] = useState<string[]>([]);
  const [orgActors, setOrgActors] = useState<ActorSummary[]>([]);
  const [replyParentId, setReplyParentId] = useState<string | null>(null);
  const [replyBody, setReplyBody] = useState("");
  const [reopenReasonById, setReopenReasonById] = useState<Record<string, string>>({});

  // History, Revision Compare/Restore & Tracked Changes state
  const [historySubTab, setHistorySubTab] = useState<"revisions" | "tracked_changes" | "document">("revisions");
  const [fromRevNo, setFromRevNo] = useState<number>(1);
  const [toRevNo, setToRevNo] = useState<number>(1);
  const [revComparison, setRevComparison] = useState<SegmentRevisionCompareDto | null>(null);
  const [revCompareBusy, setRevCompareBusy] = useState(false);
  const [restoreReason, setRestoreReason] = useState("");
  const [historyFeedback, setHistoryFeedback] = useState<string | null>(null);
  const [docTrackedChanges, setDocTrackedChanges] = useState<TrackedChangeDto[]>([]);
  const [tcScope, setTcScope] = useState<"segment" | "document">("segment");
  const [docRevisions, setDocRevisions] = useState<DocumentRevisionTimelineItem[]>([]);
  const [docDecisions, setDocDecisions] = useState<DocumentReviewDecisionDto[]>([]);
  const [docBeforeTs, setDocBeforeTs] = useState<string>("");
  const [docCompareResult, setDocCompareResult] = useState<DocumentRevisionCompareDto | null>(null);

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

  const refreshComments = async () => {
    if (commentScope === "document") {
      const res = await api
        .listDocumentComments(documentId)
        .catch(() => ({ items: [] as SegmentCommentItem[] }));
      setDocComments(res.items || []);
    } else if (activeSegment) {
      const res = await api.listSegmentComments(activeSegment.id);
      setComments(res.items || []);
    }
  };

  useEffect(() => {
    if (activeTab !== "comments") return;
    void refreshComments();
    if (orgActors.length === 0) {
      void api
        .listActors()
        .then((r) => setOrgActors(r.items || []))
        .catch(() => setOrgActors([]));
    }
  }, [activeSegment, activeTab, commentScope, documentId]);

  useEffect(() => {
    setRevComparison(null);
    setHistoryFeedback(null);
  }, [activeSegment?.id]);

  useEffect(() => {
    if (assistance && assistance.revisions.length > 0) {
      const sorted = assistance.revisions.map((r) => r.revision_no).sort((a, b) => a - b);
      setToRevNo(sorted[sorted.length - 1]);
      setFromRevNo(sorted.length >= 2 ? sorted[sorted.length - 2] : sorted[0]);
    }
  }, [activeSegment?.id, assistance?.revisions.length]);

  useEffect(() => {
    if (activeTab !== "history") return;
    if (historySubTab === "tracked_changes" && tcScope === "document") {
      void api
        .listDocumentTrackedChanges(documentId)
        .then((r) => setDocTrackedChanges(r.items || []))
        .catch(() => setDocTrackedChanges([]));
    } else if (historySubTab === "document") {
      void api
        .listDocumentRevisions(documentId, 80)
        .then((r) => {
          setDocRevisions(r.items || []);
          setDocDecisions(r.review_decisions || []);
          if (!docBeforeTs && r.items && r.items.length >= 2) {
            const oldest = r.items[r.items.length - 1];
            if (oldest?.created_at) setDocBeforeTs(oldest.created_at);
          }
        })
        .catch(() => {
          setDocRevisions([]);
          setDocDecisions([]);
        });
    }
  }, [activeTab, historySubTab, tcScope, documentId]);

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

  const toggleMentionActor = (actor: ActorSummary) => {
    setMentionedUserIds((prev) => {
      const exists = prev.includes(actor.id);
      if (!exists && !commentBody.includes(`@${actor.display_name}`)) {
        setCommentBody((b) => `${b}${b && !b.endsWith(" ") ? " " : ""}@${actor.display_name} `);
      }
      return exists ? prev.filter((id) => id !== actor.id) : [...prev, actor.id];
    });
  };

  const handleAddComment = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!activeSegment || !commentBody.trim()) return;
    await api.addSegmentComment(activeSegment.id, commentKind, commentBody.trim(), {
      mentioned_user_ids: mentionedUserIds,
    });
    setCommentBody("");
    setMentionedUserIds([]);
    await refreshComments();
    await onDocumentMutated();
  };

  const handleAddReply = async (parentComment: SegmentCommentItem) => {
    if (!replyBody.trim()) return;
    await api.addSegmentComment(parentComment.segment_id, "comment", replyBody.trim(), {
      parent_comment_id: parentComment.id,
      mentioned_user_ids: mentionedUserIds,
    });
    setReplyBody("");
    setReplyParentId(null);
    setMentionedUserIds([]);
    await refreshComments();
    await onDocumentMutated();
  };

  const handleCompareRevisions = async () => {
    if (!activeSegment) return;
    setRevCompareBusy(true);
    setHistoryFeedback(null);
    try {
      const res = await api.compareSegmentRevisions(activeSegment.id, fromRevNo, toRevNo);
      setRevComparison(res);
    } catch (err) {
      setHistoryFeedback(err instanceof Error ? err.message : "Revision comparison failed.");
    } finally {
      setRevCompareBusy(false);
    }
  };

  const handleAuditedRestore = async (revisionNo: number) => {
    if (!activeSegment) return;
    setHistoryFeedback(null);
    try {
      const res = await api.restoreSegmentRevision(activeSegment.id, revisionNo, {
        based_on_revision_no: activeSegment.current_revision_no,
        reason: restoreReason.trim() || `Restored from revision r${revisionNo}`,
      });
      setRestoreReason("");
      setHistoryFeedback(
        `Restored r${res.restored_from_revision_no} as new audited revision r${res.new_revision_no}.`
      );
      onApplyTmTranslation(res.segment.target_text);
      await onDocumentMutated();
      if (onRefreshAssistance) await onRefreshAssistance();
    } catch (err) {
      setHistoryFeedback(err instanceof Error ? err.message : "Audited restore failed.");
    }
  };

  const handleCompareDocSnapshots = async () => {
    setHistoryFeedback(null);
    try {
      const res = await api.compareDocumentRevisions(documentId, docBeforeTs);
      setDocCompareResult(res);
    } catch (err) {
      setHistoryFeedback(err instanceof Error ? err.message : "Document comparison failed.");
    }
  };

  // Phase 5 — MT/LLM gateway effects & handlers
  useEffect(() => {
    if (activeTab !== "mt") return;
    let cancelled = false;
    (async () => {
      try {
        const res = await api.listMtProviders();
        if (cancelled) return;
        setMtProviders(res.providers);
        setMtProviderId((prev) => prev || res.default_provider);
        setMtError(null);
      } catch (err) {
        if (!cancelled) {
          setMtError(err instanceof Error ? err.message : "Failed to load MT providers.");
        }
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [activeTab]);

  const isMtManager = currentRole === "pm" || currentRole === "admin";
  useEffect(() => {
    if (activeTab !== "mt" || !projectId || !isMtManager) return;
    let cancelled = false;
    (async () => {
      try {
        const res = await api.getProjectMtConfig(projectId);
        if (cancelled) return;
        setMtConfig(res);
        setMtConfigProvider(res.provider_id || "");
        setMtConfigEnabled(res.enabled);
      } catch (err) {
        if (!cancelled) {
          setMtConfigFeedback(
            err instanceof Error ? err.message : "Failed to load project MT config."
          );
        }
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [activeTab, projectId, isMtManager]);

  const requestMtSuggestion = async () => {
    if (!activeSegment) return;
    setMtBusy(true);
    setMtError(null);
    setMtSuggestion(null);
    try {
      const res = await api.translateSegmentMt(
        activeSegment.id,
        mtProviderId ? { provider_id: mtProviderId } : {}
      );
      setMtSuggestion(res);
    } catch (err) {
      setMtError(err instanceof Error ? err.message : "MT request failed.");
    } finally {
      setMtBusy(false);
    }
  };

  const runMtBatchDrafts = async () => {
    setMtBatchBusy(true);
    setMtError(null);
    setMtBatchFeedback(null);
    try {
      const res = await api.batchTranslateMt(documentId, { mode: "apply_drafts" });
      const c = res.counts;
      setMtBatchFeedback(
        `Applied ${c.applied} MT draft(s); skipped ${c.skipped} (human/approved); failed ${c.failed}. Correlation ${res.correlation_id.slice(0, 8)}.`
      );
      await onDocumentMutated();
    } catch (err) {
      setMtError(err instanceof Error ? err.message : "Batch MT failed.");
    } finally {
      setMtBatchBusy(false);
    }
  };

  const saveMtProjectConfig = async () => {
    if (!projectId) return;
    setMtConfigBusy(true);
    setMtConfigFeedback(null);
    try {
      const res = await api.updateProjectMtConfig(projectId, {
        provider_id: mtConfigProvider || null,
        model_id: null,
        enabled: mtConfigEnabled,
      });
      setMtConfig(res);
      setMtConfigFeedback("Project MT configuration saved.");
    } catch (err) {
      setMtConfigFeedback(
        err instanceof Error ? err.message : "Failed to save MT configuration."
      );
    } finally {
      setMtConfigBusy(false);
    }
  };

  const renderFragmentTokens = (tagged: string) => {
    const tokens = tokenizeTaggedText(tagged, activeSegment?.inline_tags || []);
    return tokens.map((t, idx) =>
      t.kind === "tag" ? (
        <span
          key={idx}
          className={`tag-pill ${t.tagType === "placeholder" ? "placeholder" : ""}`}
        >
          {t.value}
        </span>
      ) : (
        <React.Fragment key={idx}>{t.value}</React.Fragment>
      )
    );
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
          aria-selected={activeTab === "mt"}
          className={`cat-dock-tab ${activeTab === "mt" ? "active" : ""}`}
          onClick={() => onChangeTab("mt")}
        >
          <Bot size={12} /> MT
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
          aria-selected={activeTab === "quality"}
          className={`cat-dock-tab ${activeTab === "quality" ? "active" : ""}`}
          onClick={() => onChangeTab("quality")}
        >
          <ShieldCheck size={12} /> MQM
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
        {/* Phase 5 — Machine Translation / LLM Gateway */}
        {activeTab === "mt" && (
          <>
            <div className="card">
              <div className="card-header" style={{ padding: "8px 12px" }}>
                <strong style={{ fontSize: 12 }}>Machine Translation (MT / LLM Gateway)</strong>
                {mtSuggestion && (
                  <span className="badge badge-info" data-testid="mt-suggestion-badge">
                    Suggestion Ready
                  </span>
                )}
              </div>
              <div style={{ padding: "8px 10px", display: "flex", flexDirection: "column", gap: 8 }}>
                <div style={{ display: "flex", gap: 6, alignItems: "center", flexWrap: "wrap" }}>
                  <label htmlFor="mt-provider-select" style={{ fontSize: 11.5 }}>
                    Provider
                  </label>
                  <select
                    id="mt-provider-select"
                    data-testid="mt-provider-select"
                    value={mtProviderId}
                    onChange={(e) => setMtProviderId(e.target.value)}
                    style={{ fontSize: 11.5, maxWidth: 190 }}
                  >
                    {mtProviders.map((p) => (
                      <option
                        key={p.provider_id}
                        value={p.provider_id}
                        disabled={!p.enabled || !p.configured}
                      >
                        {p.display_name}
                        {p.configured ? "" : " (not configured)"}
                      </option>
                    ))}
                  </select>
                  <button
                    type="button"
                    className="btn btn-primary btn-xs"
                    data-testid="mt-request-btn"
                    disabled={!activeSegment || mtBusy}
                    onClick={() => void requestMtSuggestion()}
                  >
                    {mtBusy ? "Requesting…" : "Request MT Suggestion"}
                  </button>
                </div>

                {!activeSegment && (
                  <div style={{ fontSize: 11, color: "var(--text-secondary)" }}>
                    Select a segment to request a machine-translation suggestion.
                  </div>
                )}

                {mtError && (
                  <div
                    role="alert"
                    data-testid="mt-error"
                    className="banner banner-error"
                    style={{ fontSize: 11.5 }}
                  >
                    {mtError}
                  </div>
                )}

                {mtSuggestion && (
                  <div
                    data-testid="mt-suggestion-card"
                    style={{
                      border: "1px solid var(--border)",
                      borderRadius: 6,
                      padding: "7px 8px",
                      background: "var(--bg-subtle)",
                    }}
                  >
                    <div
                      style={{
                        display: "flex",
                        gap: 4,
                        flexWrap: "wrap",
                        alignItems: "center",
                        marginBottom: 4,
                      }}
                    >
                      <span className="badge badge-info" data-testid="mt-suggestion-origin">
                        Machine ({mtSuggestion.suggestion.provider_id} /{" "}
                        {mtSuggestion.suggestion.model_id})
                      </span>
                      {mtSuggestion.cached && (
                        <span className="badge" style={{ fontSize: 10 }}>
                          cached
                        </span>
                      )}
                      {mtSuggestion.suggestion.fallback_from && (
                        <span className="badge badge-warning" style={{ fontSize: 10 }}>
                          fallback from {mtSuggestion.suggestion.fallback_from}
                        </span>
                      )}
                      <span className="badge" style={{ fontSize: 10 }}>
                        {mtSuggestion.usage.latency_ms} ms
                      </span>
                    </div>
                    <div
                      data-testid="mt-suggestion-text"
                      style={{ fontSize: 12, lineHeight: 1.45, whiteSpace: "pre-wrap" }}
                    >
                      {mtSuggestion.suggestion.text}
                    </div>
                    <div
                      style={{
                        fontSize: 10.5,
                        color: "var(--text-secondary)",
                        margin: "4px 0",
                      }}
                    >
                      Machine-generated suggestion — never overwrites approved human
                      translations. Review before accepting.
                    </div>
                    <div style={{ display: "flex", gap: 6 }}>
                      <button
                        type="button"
                        className="btn btn-primary btn-xs"
                        data-testid="mt-apply-btn"
                        onClick={() => {
                          onApplyMtSuggestion(mtSuggestion.suggestion.text);
                          setMtSuggestion(null);
                        }}
                      >
                        Apply to Target
                      </button>
                      <button
                        type="button"
                        className="btn btn-xs"
                        data-testid="mt-reject-btn"
                        onClick={() => setMtSuggestion(null)}
                      >
                        Reject
                      </button>
                    </div>
                  </div>
                )}
              </div>
            </div>

            <div className="card">
              <div className="card-header" style={{ padding: "8px 12px" }}>
                <strong style={{ fontSize: 12 }}>Batch MT (Drafts)</strong>
              </div>
              <div style={{ padding: "8px 10px", display: "flex", flexDirection: "column", gap: 6 }}>
                <button
                  type="button"
                  className="btn btn-xs"
                  data-testid="mt-batch-btn"
                  disabled={mtBatchBusy || !documentId}
                  onClick={() => void runMtBatchDrafts()}
                >
                  {mtBatchBusy
                    ? "Translating…"
                    : "Apply MT Drafts to Untranslated Segments"}
                </button>
                {mtBatchFeedback && (
                  <div
                    data-testid="mt-batch-feedback"
                    style={{ fontSize: 11, color: "var(--text-secondary)" }}
                  >
                    {mtBatchFeedback}
                  </div>
                )}
                <div style={{ fontSize: 10.5, color: "var(--text-secondary)" }}>
                  Skips translated, confirmed, reviewed and locked segments — human work
                  is never overwritten. Drafts are recorded with origin <code>mt</code>.
                </div>
              </div>
            </div>

            {isMtManager && projectId && (
              <div className="card">
                <div className="card-header" style={{ padding: "8px 12px" }}>
                  <strong style={{ fontSize: 12 }}>Project MT Configuration</strong>
                </div>
                <div
                  style={{ padding: "8px 10px", display: "flex", flexDirection: "column", gap: 6 }}
                >
                  <label htmlFor="mt-config-provider" style={{ fontSize: 11.5 }}>
                    Pinned provider
                  </label>
                  <select
                    id="mt-config-provider"
                    data-testid="mt-config-provider-select"
                    value={mtConfigProvider}
                    onChange={(e) => setMtConfigProvider(e.target.value)}
                    style={{ fontSize: 11.5 }}
                  >
                    <option value="">
                      Platform default ({mtConfig?.default_provider || "mock"})
                    </option>
                    {(mtConfig?.available_providers || []).map((pid) => (
                      <option key={pid} value={pid}>
                        {pid}
                      </option>
                    ))}
                  </select>
                  <label style={{ fontSize: 11.5, display: "flex", gap: 6, alignItems: "center" }}>
                    <input
                      type="checkbox"
                      data-testid="mt-config-enabled"
                      checked={mtConfigEnabled}
                      onChange={(e) => setMtConfigEnabled(e.target.checked)}
                    />
                    MT enabled for this project
                  </label>
                  <button
                    type="button"
                    className="btn btn-xs"
                    data-testid="mt-config-save-btn"
                    disabled={mtConfigBusy}
                    onClick={() => void saveMtProjectConfig()}
                  >
                    {mtConfigBusy ? "Saving…" : "Save MT Configuration"}
                  </button>
                  {mtConfigFeedback && (
                    <div
                      data-testid="mt-config-feedback"
                      style={{ fontSize: 11, color: "var(--text-secondary)" }}
                    >
                      {mtConfigFeedback}
                    </div>
                  )}
                </div>
              </div>
            )}
          </>
        )}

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

        {/* 3. SEGMENT & DOCUMENT THREADED COMMENTS + @MENTIONS */}
        {activeTab === "comments" && (
          <div className="card">
            <div className="card-header" style={{ padding: "8px 12px" }}>
              <strong style={{ fontSize: 12 }}>
                {commentScope === "segment"
                  ? `Segment ${activeSegment ? `#${activeSegment.ordinal}` : ""} Discussion`
                  : "Document Threads"}
              </strong>
              <div style={{ display: "inline-flex", gap: 4 }}>
                <button
                  type="button"
                  className={`btn btn-xs ${commentScope === "segment" ? "btn-secondary" : ""}`}
                  onClick={() => setCommentScope("segment")}
                >
                  Segment
                </button>
                <button
                  type="button"
                  className={`btn btn-xs ${commentScope === "document" ? "btn-secondary" : ""}`}
                  onClick={() => setCommentScope("document")}
                >
                  All Doc
                </button>
              </div>
            </div>
            <div className="card-body" style={{ padding: 10 }}>
              {commentScope === "segment" && !activeSegment ? (
                <div style={{ fontSize: 12, color: "var(--text-secondary)" }}>
                  Select a segment to view or add comments.
                </div>
              ) : (
                <>
                  {commentScope === "segment" && activeSegment && (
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
                        placeholder="Write comment or reviewer instruction… (@mention team members below)"
                        value={commentBody}
                        onChange={(e) => setCommentBody(e.target.value)}
                        required
                      />
                      {orgActors.length > 0 && (
                        <div
                          style={{
                            display: "flex",
                            gap: 4,
                            flexWrap: "wrap",
                            marginTop: 5,
                            alignItems: "center",
                          }}
                        >
                          <span style={{ fontSize: 10.5, color: "var(--text-muted)" }}>
                            <AtSign size={10} /> Notify:
                          </span>
                          {orgActors.slice(0, 6).map((act) => {
                            const selected = mentionedUserIds.includes(act.id);
                            return (
                              <button
                                key={act.id}
                                type="button"
                                data-testid={`mention-actor-${act.id}`}
                                className={`btn btn-xs ${selected ? "btn-secondary" : ""}`}
                                style={{ height: 20, fontSize: 10, padding: "0 6px" }}
                                onClick={() => toggleMentionActor(act)}
                              >
                                @{act.display_name}
                              </button>
                            );
                          })}
                        </div>
                      )}
                      <button
                        type="submit"
                        className="btn btn-primary btn-xs"
                        style={{ marginTop: 6 }}
                      >
                        <Send size={11} /> Post Comment
                      </button>
                    </form>
                  )}

                  {(commentScope === "segment" ? comments : docComments).length === 0 ? (
                    <div style={{ fontSize: 12, color: "var(--text-secondary)" }}>
                      No comments {commentScope === "segment" ? "on this segment" : "in this document"}.
                    </div>
                  ) : (
                    (commentScope === "segment" ? comments : docComments).map((c) => (
                      <div
                        key={c.id}
                        data-testid={`comment-thread-${c.id}`}
                        style={{
                          padding: 8,
                          borderRadius: 6,
                          border: "1px solid var(--border)",
                          marginBottom: 7,
                          background: c.resolved ? "var(--bg-subtle)" : "#fff",
                          opacity: c.resolved ? 0.8 : 1,
                        }}
                      >
                        <div
                          style={{
                            display: "flex",
                            justifyContent: "space-between",
                            alignItems: "flex-start",
                            gap: 4,
                            fontSize: 11,
                          }}
                        >
                          <div style={{ display: "flex", gap: 4, alignItems: "center", flexWrap: "wrap" }}>
                            {commentScope === "document" && c.segment_ordinal && (
                              <button
                                type="button"
                                className="btn btn-xs"
                                style={{ height: 19, fontSize: 10, padding: "0 5px" }}
                                onClick={() => onJumpToSegmentId(c.segment_id)}
                              >
                                Seg #{c.segment_ordinal}
                              </button>
                            )}
                            <strong>{c.author_name}</strong>
                            {c.author_role && (
                              <span className="badge" style={{ fontSize: 9 }}>
                                {c.author_role}
                              </span>
                            )}
                            <span className="badge" style={{ fontSize: 9.5 }}>
                              {c.comment_kind.replace(/_/g, " ")}
                            </span>
                            {((c.reopened_count ?? 0) > 0 || Boolean(c.reopened_at)) && (
                              <span className="badge badge-warning" style={{ fontSize: 9 }}>
                                Reopened ×{c.reopened_count || 1}
                              </span>
                            )}
                          </div>
                          <div style={{ display: "inline-flex", gap: 4 }}>
                            <button
                              type="button"
                              className="btn btn-xs"
                              style={{ height: 21, fontSize: 10.5 }}
                              onClick={() =>
                                setReplyParentId((cur) => (cur === c.id ? null : c.id))
                              }
                            >
                              <CornerDownRight size={10} /> Reply
                            </button>
                            <button
                              type="button"
                              className="btn btn-xs"
                              style={{ height: 21, fontSize: 10.5 }}
                              onClick={async () => {
                                await api.resolveSegmentComment(
                                  c.id,
                                  !c.resolved,
                                  c.resolved ? reopenReasonById[c.id] || "Follow-up needed" : ""
                                );
                                await refreshComments();
                                await onDocumentMutated();
                              }}
                            >
                              {c.resolved ? "Reopen" : "Resolve"}
                            </button>
                          </div>
                        </div>
                        <div style={{ fontSize: 12, marginTop: 4 }}>{c.body}</div>
                        <div style={{ fontSize: 10, color: "var(--text-muted)", marginTop: 3 }}>
                          {c.created_at ? new Date(c.created_at).toLocaleString() : ""}
                          {c.resolved && c.resolved_by_name
                            ? ` · Resolved by ${c.resolved_by_name}`
                            : ""}
                        </div>

                        {c.resolved && (
                          <input
                            className="input"
                            style={{ height: 22, fontSize: 10.5, marginTop: 4 }}
                            placeholder="Optional note before reopening…"
                            value={reopenReasonById[c.id] || ""}
                            onChange={(e) =>
                              setReopenReasonById((prev) => ({
                                ...prev,
                                [c.id]: e.target.value,
                              }))
                            }
                          />
                        )}

                        {c.replies && c.replies.length > 0 && (
                          <div className="comment-thread-replies">
                            {c.replies.map((rep) => (
                              <div key={rep.id} style={{ fontSize: 11.5 }}>
                                <div style={{ display: "flex", justifyContent: "space-between", gap: 4 }}>
                                  <span>
                                    <strong>{rep.author_name}</strong>{" "}
                                    {rep.author_role && (
                                      <span className="badge" style={{ fontSize: 9 }}>
                                        {rep.author_role}
                                      </span>
                                    )}
                                  </span>
                                  <span style={{ fontSize: 10, color: "var(--text-muted)" }}>
                                    {rep.created_at
                                      ? new Date(rep.created_at).toLocaleTimeString()
                                      : ""}
                                  </span>
                                </div>
                                <div style={{ marginTop: 2 }}>{rep.body}</div>
                              </div>
                            ))}
                          </div>
                        )}

                        {replyParentId === c.id && (
                          <div style={{ marginTop: 6, display: "flex", gap: 4 }}>
                            <input
                              aria-label="Reply to comment"
                              className="input"
                              style={{ height: 26, fontSize: 11.5 }}
                              placeholder="Write threaded reply…"
                              value={replyBody}
                              onChange={(e) => setReplyBody(e.target.value)}
                            />
                            <button
                              type="button"
                              className="btn btn-primary btn-xs"
                              onClick={() => void handleAddReply(c)}
                            >
                              Send
                            </button>
                          </div>
                        )}
                      </div>
                    ))
                  )}
                </>
              )}
            </div>
          </div>
        )}

        {/* Phase 21 — HUMAN LINGUISTIC QUALITY (MQM). Deliberately a separate tab from QA & Export:
            a human judgement and a machine rule are different kinds of claim. */}
        {activeTab === "quality" && (
          <div className="card" data-testid="cat-dock-quality">
            <div className="card-header" style={{ padding: "8px 12px" }}>
              <strong style={{ fontSize: 12 }}>Human linguistic quality (MQM)</strong>
            </div>
            <div className="card-body" style={{ padding: 10 }}>
              {qualityPanel ?? (
                <p className="kpi-meta" style={{ margin: 0 }}>
                  No quality panel is available for this document in your role.
                </p>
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

            {activeSegment && activeSegment.page_number != null && (
              <div className="card" data-testid="dock-pdf-provenance-card">
                <div className="card-header" style={{ padding: "8px 12px" }}>
                  <strong style={{ fontSize: 12 }}>PDF Segment Provenance</strong>
                  <span className="badge badge-blue">Page {activeSegment.page_number}</span>
                </div>
                <div className="card-body" style={{ padding: 10, fontSize: 11.5 }}>
                  <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                    <div>
                      <strong>Extraction Source:</strong>{" "}
                      {activeSegment.extraction_source === "ocr"
                        ? "Tier 2 Isolated OCR Worker"
                        : "Tier 1 Native Embedded PDF Text"}
                    </div>
                    <div>
                      <strong>OCR Confidence:</strong>{" "}
                      {activeSegment.extraction_source === "ocr"
                        ? activeSegment.ocr_confidence != null
                          ? `${activeSegment.ocr_confidence.toFixed(1)}%`
                          : "Reported without numeric score"
                        : "N/A — Native Embedded Text"}
                    </div>
                    {activeSegment.pdf_bbox && (
                      <div>
                        <strong>Bounding Box (pt):</strong>{" "}
                        <code>
                          [{activeSegment.pdf_bbox.map((v) => v.toFixed(1)).join(", ")}]
                        </code>
                      </div>
                    )}
                    {onInspectPdfPage && (
                      <button
                        type="button"
                        data-testid="dock-inspect-pdf-page-btn"
                        className="btn btn-xs"
                        style={{ marginTop: 4, alignSelf: "flex-start" }}
                        onClick={() =>
                          onInspectPdfPage(
                            activeSegment.page_number!,
                            activeSegment.ordinal
                          )
                        }
                      >
                        Inspect Source PDF Page {activeSegment.page_number}
                      </button>
                    )}
                  </div>
                </div>
              </div>
            )}

            <div className="card">
              <div className="card-header" style={{ padding: "8px 12px" }}>
                <strong style={{ fontSize: 12 }}>Validated Deliverable Export</strong>
              </div>
              <div className="card-body" style={{ padding: 10 }}>
                {exportError && <div className="banner banner-error">{exportError}</div>}

                {(documentFormat || "").toLowerCase() === "pdf" && (
                  <div
                    className="banner banner-info"
                    data-testid="dock-pdf-translated-docx-note"
                    style={{ marginBottom: 10, fontSize: 11.5 }}
                  >
                    <div>
                      <strong>Editable Reflowed Translated-DOCX Tier:</strong> The uploaded source PDF remains SHA-256 immutable. Export builds an editable WordprocessingML (<code>.docx</code>) preserving page breaks, headings, structurally evidenced tables, and RTL directionality — not a pixel-identical PDF layout replica.
                    </div>
                  </div>
                )}

                <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 12, marginBottom: 10 }}>
                  <input
                    type="checkbox"
                    checked={requireAllConfirmed}
                    onChange={(e) => setRequireAllConfirmed(e.target.checked)}
                  />
                  Require 100% of segments confirmed before deliverable export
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
                    {exporting
                      ? "Reconstructing…"
                      : formatDeliverableActionLabel(documentFormat, documentFilename)}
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
                      <CheckCircle2 size={13} /> Validated Deliverable Reconstructed (
                      {(exportResult.validation.xml_parts_checked ??
                        exportResult.validation.checked_xml_parts) !== undefined
                        ? `${
                            exportResult.validation.xml_parts_checked ??
                            exportResult.validation.checked_xml_parts
                          } XML parts verified`
                        : "structural integrity verified"}
                      )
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
                          resolveFormatExtension(
                            exportResult.export_format ?? documentFormat,
                            exportResult.export_filename || documentFilename
                          )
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
                              resolveFormatExtension(d.export_format, d.filename)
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

        {/* 5. SEGMENT & DOCUMENT REVISION LINEAGE, DIFFS & TRACKED CHANGES */}
        {activeTab === "history" && (
          <div className="card">
            <div className="card-header" style={{ padding: "8px 12px", flexWrap: "wrap", gap: 6 }}>
              <strong style={{ fontSize: 12 }}>Revisions & Changes</strong>
              <div style={{ display: "inline-flex", gap: 4 }}>
                <button
                  type="button"
                  data-testid="history-subtab-revisions"
                  className={`btn btn-xs ${historySubTab === "revisions" ? "btn-secondary" : ""}`}
                  onClick={() => setHistorySubTab("revisions")}
                >
                  Segment
                </button>
                <button
                  type="button"
                  data-testid="history-subtab-tc"
                  className={`btn btn-xs ${historySubTab === "tracked_changes" ? "btn-secondary" : ""}`}
                  onClick={() => setHistorySubTab("tracked_changes")}
                >
                  <GitPullRequest size={10} /> Changes
                </button>
                <button
                  type="button"
                  data-testid="history-subtab-doc"
                  className={`btn btn-xs ${historySubTab === "document" ? "btn-secondary" : ""}`}
                  onClick={() => setHistorySubTab("document")}
                >
                  Doc Log
                </button>
              </div>
            </div>
            <div className="card-body" style={{ padding: 10 }}>
              {historyFeedback && (
                <div
                  data-testid="history-feedback-banner"
                  style={{
                    fontSize: 11.5,
                    padding: "5px 8px",
                    borderRadius: 5,
                    background: "var(--blue-100)",
                    border: "1px solid var(--blue-200)",
                    marginBottom: 8,
                  }}
                >
                  {historyFeedback}
                </div>
              )}

              {historySubTab === "revisions" && (
                <>
                  {!assistance || assistance.revisions.length === 0 ? (
                    <div style={{ fontSize: 12, color: "var(--text-secondary)" }}>
                      No saved revisions for this segment yet.
                    </div>
                  ) : (
                    <>
                      {/* Compare Any Two Revisions */}
                      {assistance.revisions.length >= 2 && (
                        <div
                          style={{
                            padding: 8,
                            borderRadius: 6,
                            background: "var(--bg-subtle)",
                            border: "1px solid var(--border)",
                            marginBottom: 10,
                          }}
                        >
                          <div style={{ fontSize: 11, fontWeight: 600, marginBottom: 5 }}>
                            <GitCompare size={11} style={{ verticalAlign: "text-bottom", marginRight: 3 }} />
                            Compare Two Revisions (AST-Safe)
                          </div>
                          <div style={{ display: "flex", gap: 4, alignItems: "center", flexWrap: "wrap" }}>
                            <select
                              aria-label="Compare from revision"
                              className="select"
                              style={{ width: 84, height: 25, fontSize: 11.5 }}
                              value={fromRevNo}
                              onChange={(e) => setFromRevNo(Number(e.target.value))}
                            >
                              {assistance.revisions.map((r) => (
                                <option key={`from-${r.revision_no}`} value={r.revision_no}>
                                  From r{r.revision_no}
                                </option>
                              ))}
                            </select>
                            <select
                              aria-label="Compare to revision"
                              className="select"
                              style={{ width: 84, height: 25, fontSize: 11.5 }}
                              value={toRevNo}
                              onChange={(e) => setToRevNo(Number(e.target.value))}
                            >
                              {assistance.revisions.map((r) => (
                                <option key={`to-${r.revision_no}`} value={r.revision_no}>
                                  To r{r.revision_no}
                                </option>
                              ))}
                            </select>
                            <button
                              type="button"
                              data-testid="compare-revisions-btn"
                              className="btn btn-primary btn-xs"
                              disabled={revCompareBusy}
                              onClick={() => void handleCompareRevisions()}
                            >
                              Compare
                            </button>
                          </div>

                          {revComparison && (
                            <div
                              data-testid="revision-compare-result"
                              style={{
                                marginTop: 7,
                                padding: "6px 8px",
                                borderRadius: 4,
                                background: "var(--bg-surface)",
                                border: "1px solid var(--border)",
                                fontSize: 12,
                              }}
                            >
                              <div style={{ fontSize: 10.5, color: "var(--text-secondary)", marginBottom: 4 }}>
                                r{revComparison.from_revision.revision_no} ({revComparison.from_revision.author_name}) → r
                                {revComparison.to_revision.revision_no} ({revComparison.to_revision.author_name})
                              </div>
                              <div>
                                {revComparison.diff_hunks.map((h, hIdx) => (
                                  <React.Fragment key={hIdx}>
                                    {h.op === "equal" && renderFragmentTokens(h.after_fragment)}
                                    {(h.op === "delete" || h.op === "replace") && h.before_fragment && (
                                      <del className="tc-redline-del">
                                        {renderFragmentTokens(h.before_fragment)}
                                      </del>
                                    )}
                                    {(h.op === "insert" || h.op === "replace") && h.after_fragment && (
                                      <ins className="tc-redline-ins">
                                        {renderFragmentTokens(h.after_fragment)}
                                      </ins>
                                    )}
                                  </React.Fragment>
                                ))}
                              </div>
                            </div>
                          )}
                        </div>
                      )}

                      <input
                        className="input"
                        style={{ height: 25, fontSize: 11, marginBottom: 8 }}
                        placeholder="Optional audit note when restoring an earlier revision…"
                        value={restoreReason}
                        onChange={(e) => setRestoreReason(e.target.value)}
                      />

                      {assistance.revisions.map((r) => (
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
                          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 4, marginBottom: 3 }}>
                            <strong>
                              r{r.revision_no} · {r.status}
                            </strong>
                            <div style={{ display: "inline-flex", gap: 4 }}>
                              {activeSegment && r.revision_no !== activeSegment.current_revision_no && (
                                <button
                                  type="button"
                                  data-testid={`restore-revision-btn-${r.revision_no}`}
                                  className="btn btn-secondary btn-xs"
                                  title="Create a new audited revision restoring this exact version (non-destructive)"
                                  onClick={() => void handleAuditedRestore(r.revision_no)}
                                >
                                  <RotateCcw size={10} /> Restore
                                </button>
                              )}
                              <button
                                type="button"
                                className="btn btn-xs"
                                title="Copy this revision's text into the active target editor"
                                onClick={() => onApplyTmTranslation(r.target_text)}
                              >
                                Copy
                              </button>
                            </div>
                          </div>
                          <div>{renderFragmentTokens(r.target_text)}</div>
                          <div style={{ fontSize: 11, color: "var(--text-secondary)", marginTop: 3 }}>
                            {r.author_name || "System"} · {r.origin}
                            {r.created_at ? ` · ${new Date(r.created_at).toLocaleString()}` : ""}
                            {r.comment ? ` — ${r.comment}` : ""}
                          </div>
                        </div>
                      ))}
                    </>
                  )}
                </>
              )}

              {historySubTab === "tracked_changes" && (
                <>
                  <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 8 }}>
                    <div style={{ display: "inline-flex", gap: 4 }}>
                      <button
                        type="button"
                        className={`btn btn-xs ${tcScope === "segment" ? "btn-secondary" : ""}`}
                        onClick={() => setTcScope("segment")}
                      >
                        Active Segment
                      </button>
                      <button
                        type="button"
                        className={`btn btn-xs ${tcScope === "document" ? "btn-secondary" : ""}`}
                        onClick={() => setTcScope("document")}
                      >
                        All Document
                      </button>
                    </div>
                  </div>

                  {(() => {
                    const list =
                      tcScope === "segment"
                        ? assistance?.tracked_changes || activeSegment?.tracked_changes || []
                        : docTrackedChanges;
                    if (list.length === 0) {
                      return (
                        <div style={{ fontSize: 12, color: "var(--text-secondary)" }}>
                          No tracked changes recorded {tcScope === "segment" ? "on this segment" : "in this document"}.
                        </div>
                      );
                    }
                    return list.map((ch) => (
                      <div
                        key={ch.id}
                        className={`cat-tc-item ${ch.status !== "pending" ? "is-decided" : ""}`}
                        style={{ marginBottom: 6 }}
                      >
                        <div style={{ display: "flex", flexDirection: "column", gap: 2, minWidth: 0 }}>
                          <div style={{ display: "flex", gap: 4, alignItems: "center", flexWrap: "wrap" }}>
                            {tcScope === "document" && (
                              <button
                                type="button"
                                className="btn btn-xs"
                                style={{ height: 19, fontSize: 10, padding: "0 5px" }}
                                onClick={() => onJumpToSegmentId(ch.segment_id)}
                              >
                                Jump
                              </button>
                            )}
                            <span
                              className={`badge ${
                                ch.status === "pending"
                                  ? "tc-status-pending"
                                  : ch.status === "accepted"
                                    ? "tc-status-accepted"
                                    : "tc-status-rejected"
                              }`}
                              style={{ fontSize: 9.5 }}
                            >
                              {ch.status}
                            </span>
                            <span style={{ fontSize: 10.5, fontWeight: 600 }}>{ch.change_type}</span>
                            <span style={{ fontSize: 10, color: "var(--text-secondary)" }}>
                              {ch.author_name} · r{ch.proposed_revision_no}
                            </span>
                          </div>
                          <div style={{ fontSize: 12 }}>
                            {ch.before_fragment && (
                              <del className="tc-redline-del">
                                {renderFragmentTokens(ch.before_fragment)}
                              </del>
                            )}
                            {ch.after_fragment && (
                              <ins className="tc-redline-ins">
                                {renderFragmentTokens(ch.after_fragment)}
                              </ins>
                            )}
                          </div>
                        </div>
                        {ch.status === "pending" && canReview && (
                          <div style={{ display: "inline-flex", gap: 4 }}>
                            <button
                              type="button"
                              className="btn btn-xs"
                              onClick={async () => {
                                await api.decideTrackedChange(ch.id, { decision: "accept" });
                                await onDocumentMutated();
                                if (onRefreshAssistance) await onRefreshAssistance();
                                if (tcScope === "document") {
                                  const r = await api.listDocumentTrackedChanges(documentId);
                                  setDocTrackedChanges(r.items);
                                }
                              }}
                            >
                              <Check size={10} />
                            </button>
                            <button
                              type="button"
                              className="btn btn-xs"
                              onClick={async () => {
                                await api.decideTrackedChange(ch.id, { decision: "reject" });
                                await onDocumentMutated();
                                if (onRefreshAssistance) await onRefreshAssistance();
                                if (tcScope === "document") {
                                  const r = await api.listDocumentTrackedChanges(documentId);
                                  setDocTrackedChanges(r.items);
                                }
                              }}
                            >
                              <X size={10} />
                            </button>
                          </div>
                        )}
                      </div>
                    ));
                  })()}
                </>
              )}

              {historySubTab === "document" && (
                <>
                  {docDecisions.length > 0 && (
                    <div style={{ marginBottom: 10 }}>
                      <div style={{ fontSize: 11, fontWeight: 600, marginBottom: 4 }}>
                        Review Governance Ledger
                      </div>
                      {docDecisions.slice(0, 5).map((dec) => (
                        <div
                          key={dec.id}
                          style={{
                            padding: 6,
                            border: "1px solid var(--border)",
                            borderRadius: 5,
                            marginBottom: 4,
                            fontSize: 11,
                          }}
                        >
                          <div style={{ display: "flex", justifyContent: "space-between" }}>
                            <strong>{dec.reviewer_name}</strong>
                            <span
                              className={`badge ${
                                dec.decision === "approved"
                                  ? "badge-success"
                                  : dec.decision === "changes_requested"
                                    ? "badge-warning"
                                    : "badge-danger"
                              }`}
                            >
                              {dec.decision.replace(/_/g, " ")}
                            </span>
                          </div>
                          {dec.reason && <div style={{ marginTop: 2 }}>{dec.reason}</div>}
                        </div>
                      ))}
                    </div>
                  )}

                  {docRevisions.length >= 2 && (
                    <div
                      style={{
                        padding: 7,
                        borderRadius: 5,
                        background: "var(--bg-subtle)",
                        border: "1px solid var(--border)",
                        marginBottom: 8,
                      }}
                    >
                      <div style={{ fontSize: 11, fontWeight: 600, marginBottom: 4 }}>
                        Compare Document Since Snapshot
                      </div>
                      <div style={{ display: "flex", gap: 4 }}>
                        <select
                          aria-label="Document baseline revision timestamp"
                          className="select"
                          style={{ height: 25, fontSize: 11, flex: 1 }}
                          value={docBeforeTs}
                          onChange={(e) => setDocBeforeTs(e.target.value)}
                        >
                          {docRevisions
                            .filter((dr) => dr.created_at)
                            .slice(0, 25)
                            .map((dr) => (
                              <option key={dr.id} value={dr.created_at || ""}>
                                Seg #{dr.segment_ordinal} r{dr.revision_no} · {dr.author_name}
                              </option>
                            ))}
                        </select>
                        <button
                          type="button"
                          className="btn btn-primary btn-xs"
                          onClick={() => void handleCompareDocSnapshots()}
                        >
                          Diff
                        </button>
                      </div>
                      {docCompareResult && (
                        <div style={{ marginTop: 6, fontSize: 11.5 }}>
                          <strong>{docCompareResult.changed_segments_count}</strong> segment(s) changed since baseline:
                          {docCompareResult.items.slice(0, 8).map((it) => (
                            <div
                              key={it.segment_id}
                              style={{
                                marginTop: 4,
                                padding: 5,
                                borderRadius: 4,
                                background: "var(--bg-surface)",
                                border: "1px solid var(--border)",
                              }}
                            >
                              <button
                                type="button"
                                className="btn btn-xs"
                                style={{ height: 19, fontSize: 10, marginBottom: 2 }}
                                onClick={() => onJumpToSegmentId(it.segment_id)}
                              >
                                Seg #{it.ordinal} (r{it.before_revision_no} → r{it.after_revision_no})
                              </button>
                              <div>
                                {it.diff_hunks.map((h, idx) => (
                                  <React.Fragment key={idx}>
                                    {h.op === "equal" && renderFragmentTokens(h.after_fragment)}
                                    {(h.op === "delete" || h.op === "replace") && h.before_fragment && (
                                      <del className="tc-redline-del">
                                        {renderFragmentTokens(h.before_fragment)}
                                      </del>
                                    )}
                                    {(h.op === "insert" || h.op === "replace") && h.after_fragment && (
                                      <ins className="tc-redline-ins">
                                        {renderFragmentTokens(h.after_fragment)}
                                      </ins>
                                    )}
                                  </React.Fragment>
                                ))}
                              </div>
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  )}

                  {docRevisions.length === 0 ? (
                    <div style={{ fontSize: 12, color: "var(--text-secondary)" }}>
                      No document-wide revisions recorded yet.
                    </div>
                  ) : (
                    docRevisions.slice(0, 30).map((dr) => (
                      <div
                        key={dr.id}
                        style={{
                          padding: "6px 8px",
                          border: "1px solid var(--border)",
                          borderRadius: 5,
                          marginBottom: 5,
                          fontSize: 11.5,
                        }}
                      >
                        <div style={{ display: "flex", justifyContent: "space-between" }}>
                          <button
                            type="button"
                            className="btn btn-xs"
                            style={{ height: 20, fontSize: 10.5 }}
                            onClick={() => onJumpToSegmentId(dr.segment_id)}
                          >
                            Seg #{dr.segment_ordinal} · r{dr.revision_no}
                          </button>
                          <span style={{ fontSize: 10.5, color: "var(--text-secondary)" }}>
                            {dr.author_name} · {dr.origin}
                          </span>
                        </div>
                        <div style={{ marginTop: 3 }}>{dr.target_plain || "(Empty)"}</div>
                        {dr.comment && (
                          <div style={{ fontSize: 10.5, color: "var(--text-muted)", marginTop: 2 }}>
                            {dr.comment}
                          </div>
                        )}
                      </div>
                    ))
                  )}
                </>
              )}
            </div>
          </div>
        )}
      </div>
    </aside>
  );
};
