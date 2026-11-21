import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  ArrowLeft,
  BarChart3,
  CheckCircle2,
  ClipboardCheck,
  Eye,
  GitPullRequest,
  Keyboard,
  RefreshCw,
  Replace,
  Search,
  Send,
  Sparkles,
  X,
} from "lucide-react";
import { api } from "../api/client";
import { useRouter } from "../router";
import { ApiClientError, isOrgManagerRole } from "../types/cat";
import type {
  ConcurrencyConflictState,
  DocumentFindReplaceResponse,
  DocumentLeverageAnalysis,
  DocumentReviewDecisionDto,
  DocumentSummary,
  ProjectDetail,
  QualitySegmentFindingsResponse,
  SegmentAssistanceResponse,
  SegmentDto,
  UserRole,
} from "../types/cat";
import { findMissingCanonicalTags, makeIdempotencyKey } from "../utils/tags";
import { formatWorkflowLabel, workflowBadgeClass } from "./DashboardAndMyWork";
import { DockTab, RightDock } from "./RightDock";
import { ActiveSaveState, SegmentGrid } from "./SegmentGrid";
import { SegmentQualityFindingsPanel } from "./LinguisticQualityViews";

interface CatEditorViewProps {
  projectId: string;
  documentId: string;
  currentRole: UserRole;
  defaultAutoPropagate?: boolean;
}

interface StoredLocalDraft {
  target_text: string;
  based_on_revision_no: number;
  saved_at: string;
}

function localDraftStorageKey(docId: string, segId: string): string {
  return `tmu_cat_local_draft:${docId}:${segId}`;
}

function readLocalDraft(docId: string, segId: string): StoredLocalDraft | null {
  try {
    const raw = window.localStorage.getItem(localDraftStorageKey(docId, segId));
    if (!raw) return null;
    const parsed = JSON.parse(raw) as StoredLocalDraft;
    if (typeof parsed.target_text === "string") return parsed;
    return null;
  } catch {
    return null;
  }
}

function writeLocalDraft(docId: string, segId: string, draft: StoredLocalDraft | null): void {
  try {
    const key = localDraftStorageKey(docId, segId);
    if (!draft) {
      window.localStorage.removeItem(key);
    } else {
      window.localStorage.setItem(key, JSON.stringify(draft));
    }
  } catch {
    // Ignore storage quota errors safely
  }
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

  const canReview = currentRole === "reviewer" || currentRole === "pm" || currentRole === "admin";

  // Filters (with Reviewer Workspace URL query-param preselection)
  const [searchFilter, setSearchFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState(() => searchParams.get("status") || "all");
  const [storyFilter, setStoryFilter] = useState("all");
  const [pageFilter, setPageFilter] = useState(() => searchParams.get("page") || "all");
  const [qaFilter, setQaFilter] = useState(() => searchParams.get("qa") || "all");
  const [reprocessingOcr, setReprocessingOcr] = useState(false);
  const [originFilter, setOriginFilter] = useState("all");
  const [trackedChangeFilter, setTrackedChangeFilter] = useState<string>(
    () => searchParams.get("tc") || "all"
  );
  const [repetitionsOnly, setRepetitionsOnly] = useState(false);
  const [hasCommentsOnly, setHasCommentsOnly] = useState(
    () => searchParams.get("comments") === "1"
  );
  const [propagateReps, setPropagateReps] = useState(defaultAutoPropagate);
  const [autosaveEnabled, setAutosaveEnabled] = useState(true);
  const [trackChangesMode, setTrackChangesMode] = useState(
    () => searchParams.get("review") === "1" && canReview
  );

  // Active segment & editing state
  const [activeSegmentId, setActiveSegmentId] = useState<string | null>(null);
  const [draftText, setDraftText] = useState("");
  const [draftOrigin, setDraftOrigin] = useState<"human" | "mt">("human");
  const [saveState, setSaveState] = useState<ActiveSaveState>("saved");
  const [statusBanner, setStatusBanner] = useState<string | null>(null);
  const [infoBanner, setInfoBanner] = useState<string | null>(null);
  const [assistance, setAssistance] = useState<SegmentAssistanceResponse | null>(null);
  const [dockTab, setDockTab] = useState<DockTab>(() =>
    searchParams.get("comments") === "1"
      ? "comments"
      : searchParams.get("qa")
        ? "qa_export"
        : "matches"
  );
  const [quickTermOpen, setQuickTermOpen] = useState(false);
  const [shortcutsOpen, setShortcutsOpen] = useState(false);

  // Phase 21 — human linguistic quality (MQM) click-through. Kept in its own state and its own panel so
  // a human finding is never rendered as if it were a deterministic QA finding.
  const [qualityFindings, setQualityFindings] =
    useState<QualitySegmentFindingsResponse | null>(null);
  const [qualityFindingsFor, setQualityFindingsFor] = useState<string | null>(null);
  const [qualityFindingsLoading, setQualityFindingsLoading] = useState(false);
  const [qualityFindingsError, setQualityFindingsError] = useState<string | null>(null);

  // Review Governance & Sign-Off Modal state
  const [reviewModalOpen, setReviewModalOpen] = useState(false);
  const [reviewDecisionType, setReviewDecisionType] = useState<
    "approved" | "changes_requested" | "rejected"
  >("approved");
  const [reviewReason, setReviewReason] = useState("");
  const [markConfirmedReviewed, setMarkConfirmedReviewed] = useState(true);
  const [reviewSubmitting, setReviewSubmitting] = useState(false);
  const [reviewModalError, setReviewModalError] = useState<string | null>(null);
  const [decisionHistory, setDecisionHistory] = useState<DocumentReviewDecisionDto[]>([]);

  // Local crash/offline draft recovery & 3-way conflict state
  const [recoveredLocalDraft, setRecoveredLocalDraft] = useState<StoredLocalDraft | null>(null);
  const [conflictState, setConflictState] = useState<ConcurrencyConflictState | null>(null);

  // Jump-to-segment (#N) state
  const [jumpOpen, setJumpOpen] = useState(false);
  const [jumpOrdinalInput, setJumpOrdinalInput] = useState("");
  const jumpInputRef = useRef<HTMLInputElement | null>(null);

  // Find & Replace state
  const [findReplaceOpen, setFindReplaceOpen] = useState(false);
  const [findText, setFindText] = useState("");
  const [replaceText, setReplaceText] = useState("");
  const [replaceSide, setReplaceSide] = useState<"target" | "source">("target");
  const [matchCase, setMatchCase] = useState(false);
  const [wholeWord, setWholeWord] = useState(false);
  const [keepConfirmed, setKeepConfirmed] = useState(false);
  const [replacePreview, setReplacePreview] = useState<DocumentFindReplaceResponse | null>(null);
  const [replaceBusy, setReplaceBusy] = useState(false);
  const findInputRef = useRef<HTMLInputElement | null>(null);

  // TM Leverage Analysis & Pre-Translation modal state
  const [leverageOpen, setLeverageOpen] = useState(false);
  const [leverageData, setLeverageData] = useState<DocumentLeverageAnalysis | null>(null);
  const [leverageLoading, setLeverageLoading] = useState(false);
  const [pretransMinScore, setPretransMinScore] = useState(100);
  const [pretransConfirmExact, setPretransConfirmExact] = useState(true);
  const [pretransOverwriteDrafts, setPretransOverwriteDrafts] = useState(false);
  const [pretransBusy, setPretransBusy] = useState(false);

  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const concordanceInputRef = useRef<HTMLInputElement | null>(null);
  const lastAutosavedAttemptRef = useRef<string>("");

  const activeSegment = segments.find((s) => s.id === activeSegmentId) || null;
  // A new active segment always starts with a human-origin draft.
  useEffect(() => {
    setDraftOrigin("human");
  }, [activeSegmentId]);

  const inspectRecoverableDraft = useCallback(
    (seg: SegmentDto) => {
      const stored = readLocalDraft(documentId, seg.id);
      if (stored && stored.target_text !== seg.target_text && stored.target_text.trim() !== "") {
        setRecoveredLocalDraft(stored);
      } else {
        if (stored && stored.target_text === seg.target_text) {
          writeLocalDraft(documentId, seg.id, null);
        }
        setRecoveredLocalDraft(null);
      }
    },
    [documentId]
  );

  const loadWorkspace = useCallback(
    async (preserveSelection = true) => {
      const [proj, doc, segRes] = await Promise.all([
        api.getProject(projectId),
        api.getDocument(documentId),
        api.querySegments(documentId, {
          search: searchFilter,
          status: statusFilter,
          story: storyFilter,
          page: pageFilter !== "all" ? Number(pageFilter) : undefined,
          qa: qaFilter,
          origin: originFilter,
          repetitions_only: repetitionsOnly,
          has_comments: hasCommentsOnly,
          has_tracked_changes: trackedChangeFilter === "any",
          tracked_change_status:
            trackedChangeFilter !== "all" && trackedChangeFilter !== "any"
              ? trackedChangeFilter
              : undefined,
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
          lastAutosavedAttemptRef.current = targetSeg.target_text;
          setSaveState(targetSeg.status === "locked" ? "locked" : "saved");
          inspectRecoverableDraft(targetSeg);
        } else {
          const updatedActive = segRes.items.find((s) => s.id === activeSegmentId);
          if (updatedActive && saveState !== "dirty") {
            setDraftText(updatedActive.target_text);
            lastAutosavedAttemptRef.current = updatedActive.target_text;
            setSaveState(
              updatedActive.status === "locked"
                ? "locked"
                : updatedActive.has_blocking_qa
                  ? "qa_blocked"
                  : "saved"
            );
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
      pageFilter,
      qaFilter,
      originFilter,
      trackedChangeFilter,
      repetitionsOnly,
      hasCommentsOnly,
      activeSegmentId,
      saveState,
      searchParams,
      inspectRecoverableDraft,
    ]
  );

  useEffect(() => {
    void loadWorkspace(false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [
    projectId,
    documentId,
    searchFilter,
    statusFilter,
    storyFilter,
    pageFilter,
    qaFilter,
    originFilter,
    trackedChangeFilter,
    repetitionsOnly,
    hasCommentsOnly,
  ]);

  const refreshActiveAssistance = useCallback(async () => {
    if (!activeSegmentId) return;
    try {
      const res = await api.getSegmentAssistance(activeSegmentId);
      setAssistance(res);
    } catch {
      // Non-fatal
    }
  }, [activeSegmentId]);

  useEffect(() => {
    if (!activeSegmentId) {
      setAssistance(null);
      return;
    }
    void api.acquireLease(activeSegmentId).catch(() => undefined);
    void refreshActiveAssistance();
  }, [activeSegmentId, refreshActiveAssistance]);

  const selectSegment = useCallback(
    (seg: SegmentDto) => {
      setActiveSegmentId(seg.id);
      setDraftText(seg.target_text);
      lastAutosavedAttemptRef.current = seg.target_text;
      setSaveState(
        seg.status === "locked"
          ? "locked"
          : seg.has_blocking_qa
            ? "qa_blocked"
            : "saved"
      );
      setStatusBanner(null);
      inspectRecoverableDraft(seg);
    },
    [inspectRecoverableDraft]
  );

  const updateDraftWithLocalBackup = useCallback(
    (nextText: string) => {
      setDraftText(nextText);
      setDraftOrigin("human");
      setSaveState("dirty");
      if (activeSegment) {
        if (nextText === activeSegment.target_text) {
          writeLocalDraft(documentId, activeSegment.id, null);
        } else {
          writeLocalDraft(documentId, activeSegment.id, {
            target_text: nextText,
            based_on_revision_no: activeSegment.current_revision_no,
            saved_at: new Date().toISOString(),
          });
        }
      }
    },
    [activeSegment, documentId]
  );

  const updateDraftFromMt = useCallback(
    (nextText: string) => {
      updateDraftWithLocalBackup(nextText);
      // Overrides the human reset above: the pending draft came from an MT suggestion.
      setDraftOrigin("mt");
    },
    [updateDraftWithLocalBackup]
  );

  const persistActiveSegment = useCallback(
    async (
      requestedStatus: "draft" | "confirmed",
      advanceOnSuccess: boolean,
      overrideRevisionNo?: number,
      overrideTargetText?: string
    ) => {
      if (!activeSegment) return;
      const textToSave = overrideTargetText !== undefined ? overrideTargetText : draftText;
      const baseRevNo =
        overrideRevisionNo !== undefined ? overrideRevisionNo : activeSegment.current_revision_no;

      lastAutosavedAttemptRef.current = textToSave;
      setSaveState("saving");
      setStatusBanner(null);
      try {
        let savedSegment: SegmentDto;
        let propagatedIds: string[] = [];

        if (trackChangesMode && canReview) {
          const tcRes = await api.proposeSegmentTrackedChanges(activeSegment.id, {
            target_text: textToSave,
            based_on_revision_no: baseRevNo,
            idempotency_key: makeIdempotencyKey(activeSegment.id, baseRevNo),
          });
          savedSegment = tcRes.segment;
          setInfoBanner(
            `Recorded ${tcRes.tracked_changes.length} proposed tracked change(s) on Segment #${activeSegment.ordinal}.`
          );
        } else {
          const res = await api.saveSegmentTarget(activeSegment.id, {
            target_text: textToSave,
            status: requestedStatus,
            based_on_revision_no: baseRevNo,
            idempotency_key: makeIdempotencyKey(activeSegment.id, baseRevNo),
            origin: draftOrigin,
            propagate_repetitions: requestedStatus === "confirmed" && propagateReps,
          });
          savedSegment = res.segment;
          propagatedIds = res.propagated_segment_ids;
        }

        writeLocalDraft(documentId, activeSegment.id, null);
        setRecoveredLocalDraft(null);
        setConflictState(null);

        setSegments((prev) =>
          prev.map((s) => {
            if (s.id === savedSegment.id) return savedSegment;
            if (propagatedIds.includes(s.id)) {
              return {
                ...s,
                target_text: savedSegment.target_text,
                target_plain: savedSegment.target_plain,
                status: "translated",
                current_revision_no: s.current_revision_no + 1,
                last_origin: "tm",
              };
            }
            return s;
          })
        );

        const refreshedDoc = await api.getDocument(documentId);
        setDocMeta(refreshedDoc);
        setSaveState(savedSegment.has_blocking_qa ? "qa_blocked" : "saved");
        setDraftOrigin("human");
        void refreshActiveAssistance();

        if (advanceOnSuccess) {
          const curIdx = segments.findIndex((s) => s.id === activeSegment.id);
          const nextSeg =
            segments
              .slice(curIdx + 1)
              .find(
                (s) =>
                  s.status !== "confirmed" &&
                  s.status !== "reviewed" &&
                  s.status !== "locked"
              ) || segments[curIdx + 1];
          if (nextSeg) {
            selectSegment(nextSeg);
          }
        }
      } catch (err) {
        if (err instanceof ApiClientError) {
          if (err.status === 409) {
            setSaveState("conflict");
            const det = err.details || {};
            if (typeof det.current_revision_no === "number") {
              setConflictState({
                segment_id: String(det.segment_id || activeSegment.id),
                based_on_revision_no: Number(det.based_on_revision_no ?? baseRevNo),
                current_revision_no: Number(det.current_revision_no),
                base_target_text: String(det.base_target_text ?? ""),
                current_target_text: String(det.current_target_text ?? ""),
                current_status: String(det.current_status ?? "draft"),
                attempted_target_text: String(det.attempted_target_text ?? textToSave),
              });
            } else {
              setStatusBanner(
                `Revision conflict detected (${err.errorCode}): ${err.message}`
              );
            }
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
              origin: originFilter,
              repetitions_only: repetitionsOnly,
              has_comments: hasCommentsOnly,
              has_tracked_changes: trackedChangeFilter === "any",
              tracked_change_status:
                trackedChangeFilter !== "all" && trackedChangeFilter !== "any"
                  ? trackedChangeFilter
                  : undefined,
              limit: 1500,
            });
            setSegments(refreshed.items);
            return;
          }
          setStatusBanner(err.message);
        } else {
          setStatusBanner("Network error while saving segment. Your draft is safely preserved locally.");
        }
        setSaveState("dirty");
      }
    },
    [
      activeSegment,
      draftText,
      draftOrigin,
      trackChangesMode,
      canReview,
      propagateReps,
      documentId,
      segments,
      selectSegment,
      refreshActiveAssistance,
      searchFilter,
      statusFilter,
      storyFilter,
      qaFilter,
      originFilter,
      trackedChangeFilter,
      repetitionsOnly,
      hasCommentsOnly,
    ]
  );

  // Debounced Background Draft Autosave (1.8s idle; paused when Track Changes mode is ON so typing pauses never create partial-word tracked changes)
  useEffect(() => {
    if (
      !autosaveEnabled ||
      trackChangesMode ||
      !activeSegment ||
      saveState !== "dirty" ||
      conflictState !== null ||
      !draftText.trim() ||
      draftText === activeSegment.target_text ||
      draftText === lastAutosavedAttemptRef.current ||
      (activeSegment.status === "locked" && currentRole === "translator")
    ) {
      return;
    }

    const timer = window.setTimeout(() => {
      void persistActiveSegment("draft", false);
    }, 1800);

    return () => window.clearTimeout(timer);
  }, [
    autosaveEnabled,
    trackChangesMode,
    activeSegment,
    saveState,
    conflictState,
    draftText,
    currentRole,
    persistActiveSegment,
  ]);

  const insertAtCursor = useCallback(
    (snippet: string) => {
      const el = textareaRef.current;
      if (!el) {
        updateDraftWithLocalBackup(draftText + snippet);
        return;
      }
      const start = el.selectionStart ?? draftText.length;
      const end = el.selectionEnd ?? draftText.length;
      const next = draftText.slice(0, start) + snippet + draftText.slice(end);
      updateDraftWithLocalBackup(next);
      requestAnimationFrame(() => {
        el.focus();
        const pos = start + snippet.length;
        el.setSelectionRange(pos, pos);
      });
    },
    [draftText, updateDraftWithLocalBackup]
  );

  const handleInsertMissingTags = useCallback(() => {
    if (!activeSegment) return;
    const missing = findMissingCanonicalTags(activeSegment.inline_tags, draftText);
    if (missing.length === 0) return;
    insertAtCursor(missing.join(""));
  }, [activeSegment, draftText, insertAtCursor]);

  const handleCopySource = useCallback(() => {
    if (!activeSegment) return;
    updateDraftWithLocalBackup(activeSegment.source_text);
  }, [activeSegment, updateDraftWithLocalBackup]);

  const jumpToNextUnconfirmed = useCallback(() => {
    if (segments.length === 0) return;
    const curIdx = activeSegment ? segments.findIndex((s) => s.id === activeSegment.id) : -1;
    const ordered = [...segments.slice(curIdx + 1), ...segments.slice(0, Math.max(0, curIdx))];
    const nextUnconf = ordered.find(
      (s) => s.status !== "confirmed" && s.status !== "reviewed" && s.status !== "locked"
    );
    if (nextUnconf) selectSegment(nextUnconf);
  }, [segments, activeSegment, selectSegment]);

  const jumpToNextQaIssue = useCallback(() => {
    if (segments.length === 0) return;
    const curIdx = activeSegment ? segments.findIndex((s) => s.id === activeSegment.id) : -1;
    const ordered = [...segments.slice(curIdx + 1), ...segments.slice(0, Math.max(0, curIdx))];
    const nextIssue = ordered.find((s) => s.has_blocking_qa || s.qa_warning_count > 0);
    if (nextIssue) selectSegment(nextIssue);
  }, [segments, activeSegment, selectSegment]);

  const openQualityFindings = useCallback(async (segment: SegmentDto) => {
    setDockTab("quality");
    setQualityFindingsFor(segment.id);
    setQualityFindingsError(null);
    setQualityFindingsLoading(true);
    try {
      const res = await api.getSegmentQualityFindings(segment.id);
      setQualityFindings(res);
    } catch (err) {
      setQualityFindings(null);
      setQualityFindingsError(
        err instanceof Error ? err.message : "The human finding panel could not be loaded."
      );
    } finally {
      setQualityFindingsLoading(false);
    }
  }, []);

  const jumpToNextPendingChange = useCallback(() => {
    if (segments.length === 0) return;
    const curIdx = activeSegment ? segments.findIndex((s) => s.id === activeSegment.id) : -1;
    const ordered = [...segments.slice(curIdx + 1), ...segments.slice(0, Math.max(0, curIdx))];
    const nextPending = ordered.find((s) => (s.pending_tracked_changes_count ?? 0) > 0);
    if (nextPending) selectSegment(nextPending);
  }, [segments, activeSegment, selectSegment]);

  const handleDecideTrackedChange = useCallback(
    async (changeId: string, decision: "accept" | "reject") => {
      setStatusBanner(null);
      try {
        const res = await api.decideTrackedChange(changeId, {
          decision,
          based_on_revision_no: activeSegment?.current_revision_no,
        });
        setSegments((prev) => prev.map((s) => (s.id === res.segment.id ? res.segment : s)));
        if (activeSegment && activeSegment.id === res.segment.id) {
          setDraftText(res.segment.target_text);
          lastAutosavedAttemptRef.current = res.segment.target_text;
          setSaveState(res.segment.has_blocking_qa ? "qa_blocked" : "saved");
        }
        const refreshedDoc = await api.getDocument(documentId);
        setDocMeta(refreshedDoc);
        void refreshActiveAssistance();
      } catch (err) {
        setStatusBanner(err instanceof Error ? err.message : "Could not apply tracked-change decision.");
      }
    },
    [activeSegment, documentId, refreshActiveAssistance]
  );

  const handleDecideAllTrackedChanges = useCallback(
    async (segId: string, decision: "accept" | "reject") => {
      setStatusBanner(null);
      try {
        const seg = segments.find((s) => s.id === segId);
        const res = await api.decideAllSegmentTrackedChanges(segId, {
          decision,
          based_on_revision_no: seg?.current_revision_no,
        });
        setSegments((prev) => prev.map((s) => (s.id === res.segment.id ? res.segment : s)));
        if (activeSegment && activeSegment.id === res.segment.id) {
          setDraftText(res.segment.target_text);
          lastAutosavedAttemptRef.current = res.segment.target_text;
          setSaveState(res.segment.has_blocking_qa ? "qa_blocked" : "saved");
        }
        const refreshedDoc = await api.getDocument(documentId);
        setDocMeta(refreshedDoc);
        void refreshActiveAssistance();
      } catch (err) {
        setStatusBanner(err instanceof Error ? err.message : "Could not decide all tracked changes.");
      }
    },
    [segments, activeSegment, documentId, refreshActiveAssistance]
  );

  const openReviewGovernanceModal = async () => {
    setReviewModalOpen(true);
    setReviewModalError(null);
    void api
      .listDocumentReviewDecisions(documentId)
      .then((r) => setDecisionHistory(r.items || []))
      .catch(() => setDecisionHistory([]));
  };

  const handleSubmitReviewDecision = async (e: React.FormEvent) => {
    e.preventDefault();
    setReviewSubmitting(true);
    setReviewModalError(null);
    try {
      const res = await api.submitDocumentReviewDecision(documentId, {
        decision: reviewDecisionType,
        reason: reviewReason.trim(),
        mark_confirmed_as_reviewed: markConfirmedReviewed,
      });
      setDocMeta(res.document);
      setReviewModalOpen(false);
      setReviewReason("");
      setInfoBanner(
        `Review decision '${res.decision_record.decision.replace(/_/g, " ")}' recorded by ${res.decision_record.reviewer_name}.`
      );
      await loadWorkspace(true);
    } catch (err) {
      setReviewModalError(
        err instanceof Error ? err.message : "Review governance decision was blocked."
      );
    } finally {
      setReviewSubmitting(false);
    }
  };

  const openLeverageModal = async () => {
    setLeverageOpen(true);
    setLeverageLoading(true);
    try {
      const analysis = await api.analyzeDocumentLeverage(documentId);
      setLeverageData(analysis);
    } catch (err) {
      setStatusBanner(err instanceof Error ? err.message : "Leverage analysis failed.");
    } finally {
      setLeverageLoading(false);
    }
  };

  const handleRunPretranslate = async () => {
    setPretransBusy(true);
    setStatusBanner(null);
    try {
      const res = await api.pretranslateDocument(documentId, {
        min_score: pretransMinScore,
        confirm_exact: pretransConfirmExact,
        overwrite_drafts: pretransOverwriteDrafts,
        propagate_repetitions: true,
      });
      setInfoBanner(
        `Pre-translated ${res.segments_pretranslated} segment(s) (${res.confirmed_count} confirmed, ${res.draft_count} draft at >= ${res.min_score}%).`
      );
      setLeverageOpen(false);
      await loadWorkspace(true);
    } catch (err) {
      setStatusBanner(err instanceof Error ? err.message : "Pre-translation failed.");
    } finally {
      setPretransBusy(false);
    }
  };

  const handleFindReplaceAction = async (
    mode: "preview" | "replace_current" | "replace_all"
  ) => {
    if (!findText) return;
    setReplaceBusy(true);
    setStatusBanner(null);
    try {
      const res = await api.findAndReplaceDocument(documentId, {
        find_text: findText,
        replace_text: replaceText,
        search_in: mode === "preview" ? replaceSide : "target",
        match_case: matchCase,
        whole_word: wholeWord,
        segment_ids:
          mode === "replace_current" && activeSegment ? [activeSegment.id] : undefined,
        preview_only: mode === "preview",
        keep_confirmed: keepConfirmed,
      });
      setReplacePreview(res);
      if (mode !== "preview") {
        setInfoBanner(
          `Replaced ${res.replacements_made} occurrence(s) across ${res.affected_segments_count} segment(s)${
            res.skipped_locked_count > 0 ? ` (${res.skipped_locked_count} locked skipped)` : ""
          }.`
        );
        await loadWorkspace(true);
        if (mode === "replace_current" && activeSegment) {
          writeLocalDraft(documentId, activeSegment.id, null);
        }
      }
    } catch (err) {
      setStatusBanner(err instanceof Error ? err.message : "Find & Replace failed.");
    } finally {
      setReplaceBusy(false);
    }
  };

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
      if (mod && !e.shiftKey && e.key.toLowerCase() === "h") {
        e.preventDefault();
        setFindReplaceOpen((prev) => {
          const next = !prev;
          if (next) setTimeout(() => findInputRef.current?.focus(), 40);
          return next;
        });
        return;
      }
      if (mod && !e.shiftKey && e.key.toLowerCase() === "g") {
        e.preventDefault();
        setJumpOpen((prev) => {
          const next = !prev;
          if (next) setTimeout(() => jumpInputRef.current?.focus(), 40);
          return next;
        });
        return;
      }
      if (mod && e.shiftKey && e.key.toLowerCase() === "a") {
        e.preventDefault();
        setDockTab("matches");
        setQuickTermOpen(true);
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
      if (mod && e.altKey && e.key === "ArrowDown") {
        e.preventDefault();
        jumpToNextUnconfirmed();
        return;
      }
      if (e.key === "F8") {
        e.preventDefault();
        jumpToNextQaIssue();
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
          updateDraftWithLocalBackup(m.target_text);
        }
        return;
      }
      if (mod && e.shiftKey && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setDockTab("concordance");
        setTimeout(() => concordanceInputRef.current?.focus(), 40);
        return;
      }
      if (
        e.key === "F1" ||
        (e.key === "?" &&
          document.activeElement?.tagName !== "TEXTAREA" &&
          document.activeElement?.tagName !== "INPUT")
      ) {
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
    jumpToNextUnconfirmed,
    jumpToNextQaIssue,
    segments,
    selectSegment,
    assistance,
    updateDraftWithLocalBackup,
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

        <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
          {docMeta && (
            <span style={{ fontSize: 12, color: "var(--text-secondary)" }}>
              <strong>{docMeta.completion_pct}%</strong> ({docMeta.confirmed_words}/{docMeta.total_words} words)
            </span>
          )}

          <span data-testid="active-save-state" className={saveStateBadge[saveState]}>
            {saveStateLabel[saveState]}
          </span>

          <button
            type="button"
            data-testid="toggle-find-replace-btn"
            className={`btn btn-xs ${findReplaceOpen ? "btn-secondary" : ""}`}
            onClick={() => {
              setFindReplaceOpen((v) => !v);
              if (!findReplaceOpen) setTimeout(() => findInputRef.current?.focus(), 40);
            }}
            title="Find & Replace in document (Ctrl+H)"
          >
            <Replace size={12} /> Find & Replace
          </button>

          <button
            type="button"
            data-testid="open-leverage-modal-btn"
            className="btn btn-xs"
            onClick={() => void openLeverageModal()}
            title="Analyze TM Leverage & Run Batch Pre-Translation"
          >
            <Sparkles size={12} /> TM Pre-Translate
          </button>

          {canReview && (
            <button
              type="button"
              data-testid="toggle-track-changes-btn"
              className={`btn btn-xs ${trackChangesMode ? "btn-primary" : ""}`}
              onClick={() => setTrackChangesMode((v) => !v)}
              title="Toggle persistent AST-safe Track Changes mode during review"
            >
              <GitPullRequest size={12} />{" "}
              {trackChangesMode ? "Track Changes: ON" : "Track Changes"}
            </button>
          )}

          {(docMeta?.pending_tracked_changes_count ?? 0) > 0 && (
            <button
              type="button"
              data-testid="next-pending-change-btn"
              className="btn btn-xs"
              onClick={jumpToNextPendingChange}
              title="Jump to next segment with pending tracked changes"
            >
              Next Change ({docMeta?.pending_tracked_changes_count})
            </button>
          )}

          {docMeta && docMeta.workflow_status === "in_translation" && (
            <button
              type="button"
              data-testid="submit-for-review-btn"
              className="btn btn-xs"
              onClick={async () => {
                try {
                  await api.transitionDocumentWorkflow(documentId, "in_review");
                  await loadWorkspace(true);
                } catch (err) {
                  setStatusBanner(
                    err instanceof Error ? err.message : "Failed to submit document for review."
                  );
                }
              }}
            >
              <Send size={11} /> Submit for Review
            </button>
          )}

          {docMeta && canReview && (
            <button
              type="button"
              data-testid="open-review-governance-btn"
              className="btn btn-secondary btn-xs"
              onClick={() => void openReviewGovernanceModal()}
              title="Approve, return for revision, or reject document with governance checks"
            >
              <ClipboardCheck size={12} />{" "}
              {docMeta.workflow_status === "in_review" ? "Review Sign-Off" : "Review Governance"}
            </button>
          )}

          <button
            type="button"
            className="btn btn-xs"
            onClick={() => navigate(`/projects/${projectId}/documents/${documentId}/preview`)}
          >
            <Eye size={12} /> Document Preview
          </button>

          {docMeta &&
            (docMeta.format || "").toLowerCase() === "pdf" &&
            isOrgManagerRole(currentRole) && (
              <button
                type="button"
                data-testid="editor-pdf-reprocess-ocr-btn"
                className="btn btn-xs"
                disabled={reprocessingOcr}
                title="Re-extract this PDF via the isolated OCR worker as a new document version while preserving existing translations"
                onClick={async () => {
                  setReprocessingOcr(true);
                  setStatusBanner(null);
                  try {
                    const res = await api.reprocessDocumentPdfOcr(documentId, {
                      mode: "ocr",
                      carry_over_translations: true,
                    });
                    setInfoBanner(
                      `Reprocessed PDF with OCR into v${res.document.version_number} (${res.carried_over_segments ?? 0} translations carried over).`
                    );
                    navigate(`/projects/${projectId}/documents/${res.document.id}/editor`);
                  } catch (err) {
                    setStatusBanner(
                      err instanceof Error
                        ? err.message
                        : "OCR reprocessing could not be completed."
                    );
                  } finally {
                    setReprocessingOcr(false);
                  }
                }}
              >
                <RefreshCw size={11} /> {reprocessingOcr ? "Running OCR…" : "Retry with OCR"}
              </button>
            )}

          <button
            type="button"
            data-testid="editor-open-visual-preview-btn"
            className="btn btn-xs"
            onClick={() => {
              const isPdfDoc = (docMeta?.format || "").toLowerCase() === "pdf";
              const pParam =
                isPdfDoc && activeSegment?.page_number
                  ? `&page=${activeSegment.page_number}&seg=${activeSegment.ordinal}`
                  : "";
              navigate(
                `/projects/${projectId}/documents/${documentId}/preview?tab=visual${pParam}`
              );
            }}
            title={
              (docMeta?.format || "").toLowerCase() === "pdf"
                ? "Open PDF Source Page Context with bounding-box overlays"
                : "Open Tier-2 Visual Layout Preview (Headless LibreOffice Sidecar)"
            }
          >
            <Eye size={12} />{" "}
            {(docMeta?.format || "").toLowerCase() === "pdf"
              ? "PDF Source Pages"
              : "Visual Layout"}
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
          <div style={{ position: "relative", width: 195 }}>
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
            style={{ height: 27, width: 126, fontSize: 12 }}
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
          >
            <option value="all">All Statuses</option>
            <option value="untranslated">Untranslated</option>
            <option value="draft">Draft</option>
            <option value="translated">Translated</option>
            <option value="confirmed">Confirmed</option>
            <option value="reviewed">Reviewed</option>
            <option value="locked">Locked</option>
          </select>

          <select
            aria-label="Document structure filter"
            className="select"
            style={{ height: 27, width: 122, fontSize: 12 }}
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

          {docMeta?.pdf_meta && docMeta.pdf_meta.page_count >= 1 && (
            <select
              aria-label="PDF page filter"
              data-testid="editor-pdf-page-filter"
              className="select"
              style={{ height: 27, width: 122, fontSize: 12 }}
              value={pageFilter}
              onChange={(e) => setPageFilter(e.target.value)}
            >
              <option value="all">All Pages ({docMeta.pdf_meta.page_count})</option>
              {Array.from({ length: docMeta.pdf_meta.page_count }, (_, idx) => idx + 1).map(
                (pNo) => (
                  <option key={pNo} value={String(pNo)}>
                    Page {pNo}
                  </option>
                )
              )}
            </select>
          )}

          <select
            aria-label="QA issue filter"
            className="select"
            style={{ height: 27, width: 126, fontSize: 12 }}
            value={qaFilter}
            onChange={(e) => setQaFilter(e.target.value)}
          >
            <option value="all">All QA States</option>
            <option value="any_issue">Any QA Issue</option>
            <option value="errors">Blocking Errors</option>
            <option value="warnings">Warnings</option>
          </select>

          <select
            aria-label="Segment origin filter"
            className="select"
            style={{ height: 27, width: 126, fontSize: 12 }}
            value={originFilter}
            onChange={(e) => setOriginFilter(e.target.value)}
          >
            <option value="all">All Origins</option>
            <option value="tm">TM / Pre-trans</option>
            <option value="human">Human</option>
            <option value="leverage">Version Leverage</option>
            <option value="import">XLIFF Import</option>
            <option value="review_edit">Reviewer Edit</option>
          </select>

          <select
            aria-label="Tracked changes filter"
            className="select"
            style={{ height: 27, width: 142, fontSize: 12 }}
            value={trackedChangeFilter}
            onChange={(e) => setTrackedChangeFilter(e.target.value)}
          >
            <option value="all">All Changes</option>
            <option value="any">Has Any Change</option>
            <option value="pending">Pending Changes</option>
            <option value="accepted">Accepted Changes</option>
            <option value="rejected">Rejected Changes</option>
          </select>

          <label style={{ display: "inline-flex", alignItems: "center", gap: 4, fontSize: 11.5, color: "var(--text-secondary)" }}>
            <input
              type="checkbox"
              checked={repetitionsOnly}
              onChange={(e) => setRepetitionsOnly(e.target.checked)}
            />
            Repetitions
          </label>

          <label style={{ display: "inline-flex", alignItems: "center", gap: 4, fontSize: 11.5, color: "var(--text-secondary)" }}>
            <input
              type="checkbox"
              checked={hasCommentsOnly}
              onChange={(e) => setHasCommentsOnly(e.target.checked)}
            />
            Comments
          </label>

          <label style={{ display: "inline-flex", alignItems: "center", gap: 4, fontSize: 11.5, color: "var(--text-secondary)" }}>
            <input
              type="checkbox"
              checked={propagateReps}
              onChange={(e) => setPropagateReps(e.target.checked)}
            />
            Auto-propagate
          </label>

          <label style={{ display: "inline-flex", alignItems: "center", gap: 4, fontSize: 11.5, color: "var(--text-secondary)" }}>
            <input
              type="checkbox"
              checked={autosaveEnabled}
              onChange={(e) => setAutosaveEnabled(e.target.checked)}
            />
            Autosave
          </label>
        </div>

        <div style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 11.5, color: "var(--text-secondary)" }}>
          {jumpOpen ? (
            <form
              onSubmit={(e) => {
                e.preventDefault();
                const ord = Number(jumpOrdinalInput);
                const found = segments.find((s) => s.ordinal === ord);
                if (found) {
                  selectSegment(found);
                  setJumpOpen(false);
                  setJumpOrdinalInput("");
                }
              }}
              style={{ display: "inline-flex", gap: 4, alignItems: "center" }}
            >
              <input
                ref={jumpInputRef}
                aria-label="Jump to segment ordinal"
                className="input"
                style={{ width: 62, height: 24, fontSize: 11.5 }}
                placeholder="#Seg"
                value={jumpOrdinalInput}
                onChange={(e) => setJumpOrdinalInput(e.target.value)}
              />
              <button type="submit" className="btn btn-xs">
                Go
              </button>
            </form>
          ) : (
            <button
              type="button"
              className="btn btn-xs"
              onClick={() => {
                setJumpOpen(true);
                setTimeout(() => jumpInputRef.current?.focus(), 30);
              }}
              title="Jump to segment number (Ctrl+G)"
            >
              #Seg
            </button>
          )}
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

      {/* Collapsible Tag-Safe Find & Replace Bar (Ctrl+H) */}
      {findReplaceOpen && (
        <div className="cat-replace-bar" data-testid="find-replace-bar">
          <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
            <input
              ref={findInputRef}
              aria-label="Find text in document"
              className="input"
              style={{ width: 200, height: 28, fontSize: 12 }}
              placeholder="Find text…"
              value={findText}
              onChange={(e) => setFindText(e.target.value)}
            />
            <input
              aria-label="Replace text in target"
              className="input"
              style={{ width: 200, height: 28, fontSize: 12 }}
              placeholder="Replace in target with…"
              value={replaceText}
              disabled={replaceSide === "source"}
              onChange={(e) => setReplaceText(e.target.value)}
            />
            <select
              aria-label="Find scope"
              className="select"
              style={{ width: 124, height: 28, fontSize: 12 }}
              value={replaceSide}
              onChange={(e) => setReplaceSide(e.target.value as "target" | "source")}
            >
              <option value="target">In Target</option>
              <option value="source">In Source (Find)</option>
            </select>

            <label style={{ display: "inline-flex", alignItems: "center", gap: 4, fontSize: 11.5 }}>
              <input
                type="checkbox"
                checked={matchCase}
                onChange={(e) => setMatchCase(e.target.checked)}
              />
              Match case
            </label>
            <label style={{ display: "inline-flex", alignItems: "center", gap: 4, fontSize: 11.5 }}>
              <input
                type="checkbox"
                checked={wholeWord}
                onChange={(e) => setWholeWord(e.target.checked)}
              />
              Whole word
            </label>
            <label style={{ display: "inline-flex", alignItems: "center", gap: 4, fontSize: 11.5 }}>
              <input
                type="checkbox"
                checked={keepConfirmed}
                onChange={(e) => setKeepConfirmed(e.target.checked)}
              />
              Keep confirmed
            </label>

            <button
              type="button"
              className="btn btn-xs"
              disabled={!findText || replaceBusy}
              onClick={() => void handleFindReplaceAction("preview")}
            >
              Preview Matches
            </button>
            <button
              type="button"
              className="btn btn-secondary btn-xs"
              disabled={!findText || replaceSide !== "target" || !activeSegment || replaceBusy}
              onClick={() => void handleFindReplaceAction("replace_current")}
            >
              Replace Active
            </button>
            <button
              type="button"
              className="btn btn-primary btn-xs"
              disabled={!findText || replaceSide !== "target" || replaceBusy}
              onClick={() => void handleFindReplaceAction("replace_all")}
            >
              Replace All
            </button>
            <button
              type="button"
              className="btn btn-xs"
              onClick={() => {
                setFindReplaceOpen(false);
                setReplacePreview(null);
              }}
            >
              <X size={12} />
            </button>
          </div>

          {replacePreview && (
            <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap", fontSize: 11.5 }}>
              <span>
                Found <strong>{replacePreview.matches_found}</strong> match(es) across{" "}
                <strong>{replacePreview.items.length}</strong> segment(s) (inline tags protected):
              </span>
              {replacePreview.items.slice(0, 12).map((item) => (
                <button
                  key={item.segment_id}
                  type="button"
                  className="btn btn-xs"
                  onClick={() => {
                    const found = segments.find((s) => s.id === item.segment_id);
                    if (found) selectSegment(found);
                  }}
                >
                  #{item.ordinal} ({item.match_count})
                </button>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Local Crash / Offline Draft Recovery Banner */}
      {recoveredLocalDraft && activeSegment && (
        <div className="cat-recovery-bar" data-testid="local-draft-recovery-bar">
          <span>
            <AlertTriangle size={13} style={{ verticalAlign: "text-bottom", marginRight: 5, color: "var(--warning)" }} />
            Unsaved local draft recovered for Segment #{activeSegment.ordinal}:{" "}
            <code>{recoveredLocalDraft.target_text.slice(0, 90)}</code>
          </span>
          <div style={{ display: "inline-flex", gap: 6 }}>
            <button
              type="button"
              className="btn btn-primary btn-xs"
              onClick={() => {
                setDraftText(recoveredLocalDraft.target_text);
                setSaveState("dirty");
                setRecoveredLocalDraft(null);
              }}
            >
              Restore Draft
            </button>
            <button
              type="button"
              className="btn btn-xs"
              onClick={() => {
                writeLocalDraft(documentId, activeSegment.id, null);
                setRecoveredLocalDraft(null);
              }}
            >
              Discard
            </button>
          </div>
        </div>
      )}

      {docMeta && (docMeta.format || "").toLowerCase() === "pdf" && docMeta.pdf_meta && (
        <div
          className="banner banner-info"
          data-testid="editor-pdf-provenance-banner"
          style={{ margin: "6px 12px 0", padding: "6px 12px", fontSize: 12 }}
        >
          <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
            <strong>PDF Extraction ({String(docMeta.pdf_meta.overall_provenance).toUpperCase()}):</strong>
            <span>
              {docMeta.pdf_meta.page_count} page(s) · {docMeta.pdf_meta.native_pages_count} native ·{" "}
              {docMeta.pdf_meta.ocr_pages_count} OCR
              {docMeta.pdf_meta.ocr_confidence_mean != null
                ? ` (${docMeta.pdf_meta.ocr_confidence_mean.toFixed(1)}% mean confidence)`
                : ""}
            </span>
            <span className="badge badge-blue">Deliverable: Reflowed Translated-DOCX (.docx)</span>
            {docMeta.warnings.length > 0 && (
              <span style={{ color: "var(--warning)" }}>
                · {docMeta.warnings[0]}
              </span>
            )}
          </div>
        </div>
      )}

      {infoBanner && (
        <div className="banner banner-success" style={{ margin: "6px 12px 0", padding: "6px 12px" }}>
          <span>{infoBanner}</span>
          <button type="button" className="btn btn-xs" onClick={() => setInfoBanner(null)}>
            Dismiss
          </button>
        </div>
      )}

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
          activeTermHits={assistance?.term_hits}
          activeTrackedChanges={assistance?.tracked_changes}
          trackChangesMode={trackChangesMode}
          draftText={draftText}
          saveState={saveState}
          sourceLocale={docMeta?.source_locale || "en-US"}
          targetLocale={docMeta?.target_locale || "fa-AF"}
          sourceRtl={Boolean(docMeta?.source_rtl)}
          targetRtl={Boolean(docMeta?.target_rtl)}
          currentRole={currentRole}
          onSelectSegment={selectSegment}
          onChangeDraft={updateDraftWithLocalBackup}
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
          onDecideTrackedChange={(changeId, decision) =>
            void handleDecideTrackedChange(changeId, decision)
          }
          onDecideAllTrackedChanges={(segId, decision) =>
            void handleDecideAllTrackedChanges(segId, decision)
          }
          onInspectPdfPage={(pageNo, segOrd) =>
            navigate(
              `/projects/${projectId}/documents/${documentId}/preview?tab=visual&page=${pageNo}&seg=${segOrd}`
            )
          }
          onInspectQualityFindings={(seg) => void openQualityFindings(seg)}
          textareaRef={textareaRef}
        />

        <RightDock
          activeTab={dockTab}
          onChangeTab={setDockTab}
          activeSegment={activeSegment}
          assistance={assistance}
          projectId={projectId}
          primaryTmId={project?.primary_tm_id || null}
          documentId={documentId}
          documentFormat={docMeta?.format}
          documentFilename={docMeta?.filename}
          currentRole={currentRole}
          quickTermOpen={quickTermOpen}
          onToggleQuickTerm={setQuickTermOpen}
          onInspectPdfPage={(pageNo, segOrd) =>
            navigate(
              `/projects/${projectId}/documents/${documentId}/preview?tab=visual&page=${pageNo}&seg=${segOrd}`
            )
          }
          qualityPanel={
            qualityFindingsFor ? (
              <SegmentQualityFindingsPanel
                segmentId={qualityFindingsFor}
                findings={qualityFindings}
                loading={qualityFindingsLoading}
                error={qualityFindingsError}
              />
            ) : (
              <p className="kpi-meta" style={{ margin: 0 }}>
                Click an <strong>MQM</strong> badge on a segment to see the human findings recorded against
                it. Deterministic QA findings are a separate signal and stay in the QA &amp; Export tab.
              </p>
            )
          }
          onRefreshAssistance={refreshActiveAssistance}
          onApplyTmTranslation={updateDraftWithLocalBackup}
          onApplyMtSuggestion={updateDraftFromMt}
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

      {/* 3-Way Optimistic Concurrency Conflict Resolution Modal (Report §§20.2, 28.4) */}
      {conflictState && activeSegment && (
        <div className="modal-backdrop">
          <div
            className="modal-dialog"
            data-testid="conflict-resolution-modal"
            style={{ maxWidth: 740 }}
            onClick={(e) => e.stopPropagation()}
          >
            <div className="card-header">
              <h2 className="card-title">
                Resolve Concurrent Revision Conflict — Segment #{activeSegment.ordinal}
              </h2>
              <span className="badge badge-danger">
                Base r{conflictState.based_on_revision_no} → Server r{conflictState.current_revision_no}
              </span>
            </div>
            <div className="card-body">
              <p style={{ marginTop: 0, fontSize: 12.5, color: "var(--text-secondary)" }}>
                Another session saved revision <strong>r{conflictState.current_revision_no}</strong>{" "}
                ({conflictState.current_status}) while you were editing{" "}
                <strong>r{conflictState.based_on_revision_no}</strong>. Compare all three versions below so no translation work is lost:
              </p>

              <div className="conflict-grid">
                <div className="conflict-pane">
                  <strong style={{ fontSize: 12 }}>
                    1. Original Base (r{conflictState.based_on_revision_no})
                  </strong>
                  <pre dir={docMeta?.target_rtl ? "rtl" : "ltr"}>
                    {conflictState.base_target_text || "(Empty)"}
                  </pre>
                </div>

                <div className="conflict-pane">
                  <strong style={{ fontSize: 12 }}>
                    2. Server Version (r{conflictState.current_revision_no} · {conflictState.current_status})
                  </strong>
                  <pre dir={docMeta?.target_rtl ? "rtl" : "ltr"}>
                    {conflictState.current_target_text || "(Empty)"}
                  </pre>
                </div>

                <div className="conflict-pane">
                  <strong style={{ fontSize: 12 }}>3. Your Unsaved Draft</strong>
                  <pre dir={docMeta?.target_rtl ? "rtl" : "ltr"}>
                    {conflictState.attempted_target_text || "(Empty)"}
                  </pre>
                </div>
              </div>

              <div style={{ display: "flex", justifyContent: "flex-end", gap: 8, marginTop: 14, flexWrap: "wrap" }}>
                <button
                  type="button"
                  className="btn"
                  onClick={async () => {
                    writeLocalDraft(documentId, activeSegment.id, null);
                    setConflictState(null);
                    await loadWorkspace(false);
                  }}
                >
                  Accept Server Version (r{conflictState.current_revision_no})
                </button>
                <button
                  type="button"
                  className="btn btn-secondary"
                  onClick={async () => {
                    const keepText = conflictState.attempted_target_text;
                    const newRev = conflictState.current_revision_no;
                    setSegments((prev) =>
                      prev.map((s) =>
                        s.id === activeSegment.id ? { ...s, current_revision_no: newRev } : s
                      )
                    );
                    setDraftText(keepText);
                    setSaveState("dirty");
                    setConflictState(null);
                  }}
                >
                  Merge Manually in Editor
                </button>
                <button
                  type="button"
                  data-testid="conflict-keep-mine-btn"
                  className="btn btn-primary"
                  onClick={async () => {
                    const keepText = conflictState.attempted_target_text;
                    const latestRev = conflictState.current_revision_no;
                    setSegments((prev) =>
                      prev.map((s) =>
                        s.id === activeSegment.id ? { ...s, current_revision_no: latestRev } : s
                      )
                    );
                    await persistActiveSegment("draft", false, latestRev, keepText);
                  }}
                >
                  Keep Mine & Save (r{conflictState.current_revision_no + 1})
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* TM Leverage Analysis & Governed Batch Pre-Translation Modal */}
      {leverageOpen && (
        <div className="modal-backdrop" onClick={() => setLeverageOpen(false)}>
          <div
            className="modal-dialog"
            data-testid="leverage-pretranslate-modal"
            style={{ maxWidth: 640 }}
            onClick={(e) => e.stopPropagation()}
          >
            <div className="card-header">
              <h2 className="card-title" style={{ display: "flex", alignItems: "center", gap: 6 }}>
                <BarChart3 size={15} /> TM Leverage Analysis & Batch Pre-Translation
              </h2>
              <button type="button" className="btn btn-xs" onClick={() => setLeverageOpen(false)}>
                <X size={14} />
              </button>
            </div>
            <div className="card-body">
              {leverageLoading || !leverageData ? (
                <div>Evaluating multi-TM cascade leverage across segments…</div>
              ) : (
                <>
                  <div style={{ display: "flex", gap: 12, flexWrap: "wrap", marginBottom: 12, fontSize: 12.5 }}>
                    <span className="badge badge-blue">
                      TM Leverage: {leverageData.tm_leverage_pct}% ({leverageData.leveraged_words}/{leverageData.total_words} words)
                    </span>
                    <span className="badge">
                      Weighted Effort: {leverageData.weighted_effort_words} words
                    </span>
                    <span className="badge">
                      Bound TMs: {leverageData.tm_bindings_used.length}
                    </span>
                  </div>

                  <table className="data-table" style={{ marginBottom: 14 }}>
                    <thead>
                      <tr>
                        <th>Match Band</th>
                        <th>Segments</th>
                        <th>Words</th>
                        <th>Share</th>
                      </tr>
                    </thead>
                    <tbody>
                      {leverageData.bands.map((b) => (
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
                    }}
                  >
                    <div style={{ fontWeight: 600, marginBottom: 8, fontSize: 12.5 }}>
                      Governed Batch Pre-Translation (Inline Tags & QA Protected)
                    </div>
                    <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 10, marginBottom: 10 }}>
                      <div>
                        <label className="field-label" htmlFor="pretrans-min-score">
                          Minimum TM Match Threshold
                        </label>
                        <select
                          id="pretrans-min-score"
                          className="select"
                          value={pretransMinScore}
                          onChange={(e) => setPretransMinScore(Number(e.target.value))}
                        >
                          <option value={101}>101% Context Matches Only</option>
                          <option value={100}>100% Exact & 101% Context</option>
                          <option value={95}>95%+ High Fuzzy & Exact</option>
                          <option value={85}>85%+ Medium Fuzzy & Above</option>
                          <option value={75}>75%+ Low Fuzzy & Above</option>
                        </select>
                      </div>
                      <div style={{ display: "flex", flexDirection: "column", justifyContent: "center", gap: 6, fontSize: 12 }}>
                        <label style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
                          <input
                            type="checkbox"
                            checked={pretransConfirmExact}
                            onChange={(e) => setPretransConfirmExact(e.target.checked)}
                          />
                          Auto-confirm clean 100%/101% matches
                        </label>
                        <label style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
                          <input
                            type="checkbox"
                            checked={pretransOverwriteDrafts}
                            onChange={(e) => setPretransOverwriteDrafts(e.target.checked)}
                          />
                          Overwrite existing unconfirmed drafts
                        </label>
                      </div>
                    </div>
                    <div style={{ display: "flex", justifyContent: "flex-end", gap: 8 }}>
                      <button type="button" className="btn" onClick={() => setLeverageOpen(false)}>
                        Close
                      </button>
                      <button
                        type="button"
                        data-testid="execute-pretranslate-btn"
                        className="btn btn-primary"
                        disabled={pretransBusy || leverageData.tm_bindings_used.length === 0}
                        onClick={() => void handleRunPretranslate()}
                      >
                        <Sparkles size={13} />{" "}
                        {pretransBusy ? "Pre-translating…" : "Run Pre-Translation"}
                      </button>
                    </div>
                  </div>
                </>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Document Review Governance & Sign-Off Modal */}
      {reviewModalOpen && docMeta && (
        <div className="modal-backdrop" onClick={() => setReviewModalOpen(false)}>
          <div
            className="modal-dialog"
            data-testid="review-governance-modal"
            style={{ maxWidth: 620 }}
            onClick={(e) => e.stopPropagation()}
          >
            <div className="card-header">
              <h2 className="card-title">
                <ClipboardCheck size={15} style={{ verticalAlign: "text-bottom", marginRight: 6 }} />
                Review Governance & Sign-Off — {docMeta.filename}
              </h2>
              <button type="button" className="btn btn-xs" onClick={() => setReviewModalOpen(false)}>
                <X size={14} />
              </button>
            </div>
            <div className="card-body">
              <div
                style={{
                  display: "grid",
                  gridTemplateColumns: "repeat(3, minmax(0, 1fr))",
                  gap: 8,
                  marginBottom: 14,
                }}
              >
                <div
                  style={{
                    padding: 8,
                    borderRadius: 6,
                    background:
                      docMeta.open_qa_errors > 0 ? "var(--danger-bg)" : "var(--success-bg)",
                    border: `1px solid ${
                      docMeta.open_qa_errors > 0 ? "var(--danger-border)" : "var(--success-border)"
                    }`,
                    fontSize: 12,
                  }}
                >
                  <div style={{ fontSize: 10.5, color: "var(--text-secondary)" }}>
                    Blocking QA Errors
                  </div>
                  <strong>{docMeta.open_qa_errors}</strong>
                </div>
                <div
                  style={{
                    padding: 8,
                    borderRadius: 6,
                    background:
                      (docMeta.pending_tracked_changes_count ?? 0) > 0
                        ? "var(--warning-bg)"
                        : "var(--success-bg)",
                    border: `1px solid ${
                      (docMeta.pending_tracked_changes_count ?? 0) > 0
                        ? "var(--warning-border)"
                        : "var(--success-border)"
                    }`,
                    fontSize: 12,
                  }}
                >
                  <div style={{ fontSize: 10.5, color: "var(--text-secondary)" }}>
                    Pending Tracked Changes
                  </div>
                  <strong>{docMeta.pending_tracked_changes_count ?? 0}</strong>
                </div>
                <div
                  style={{
                    padding: 8,
                    borderRadius: 6,
                    background: "var(--bg-subtle)",
                    border: "1px solid var(--border)",
                    fontSize: 12,
                  }}
                >
                  <div style={{ fontSize: 10.5, color: "var(--text-secondary)" }}>
                    Open Comments
                  </div>
                  <strong>{docMeta.open_comments_count}</strong>
                </div>
              </div>

              {reviewModalError && (
                <div className="banner banner-error" data-testid="review-governance-error">
                  <span>{reviewModalError}</span>
                </div>
              )}

              <form onSubmit={handleSubmitReviewDecision}>
                <div style={{ marginBottom: 10 }}>
                  <label style={{ display: "block", fontSize: 12, fontWeight: 600, marginBottom: 4 }}>
                    Governance Decision
                  </label>
                  <select
                    aria-label="Review governance decision"
                    className="select"
                    value={reviewDecisionType}
                    onChange={(e) =>
                      setReviewDecisionType(
                        e.target.value as "approved" | "changes_requested" | "rejected"
                      )
                    }
                  >
                    <option value="approved">
                      Approve Document (Requires 0 blocking QA errors & 0 pending tracked changes)
                    </option>
                    <option value="changes_requested">
                      Return to Translation for Revision (Requires revision reason)
                    </option>
                    <option value="rejected">
                      Reject Translation (Requires rejection reason)
                    </option>
                  </select>
                </div>

                {reviewDecisionType === "approved" && (
                  <label
                    style={{
                      display: "flex",
                      alignItems: "center",
                      gap: 6,
                      fontSize: 12,
                      marginBottom: 10,
                    }}
                  >
                    <input
                      type="checkbox"
                      checked={markConfirmedReviewed}
                      onChange={(e) => setMarkConfirmedReviewed(e.target.checked)}
                    />
                    Mark all confirmed segments in this document as Reviewed
                  </label>
                )}

                <div style={{ marginBottom: 12 }}>
                  <label style={{ display: "block", fontSize: 12, fontWeight: 600, marginBottom: 4 }}>
                    {reviewDecisionType === "approved"
                      ? "Reviewer Sign-Off Note (Optional)"
                      : "Revision / Rejection Instructions (Required)"}
                  </label>
                  <textarea
                    aria-label="Review decision reason"
                    className="textarea"
                    rows={3}
                    placeholder={
                      reviewDecisionType === "approved"
                        ? "Optional approval note for audit trail…"
                        : "Explain what must be corrected by the translator…"
                    }
                    value={reviewReason}
                    onChange={(e) => setReviewReason(e.target.value)}
                    required={reviewDecisionType !== "approved"}
                  />
                </div>

                <div style={{ display: "flex", justifyContent: "flex-end", gap: 8 }}>
                  <button
                    type="button"
                    className="btn"
                    onClick={() => setReviewModalOpen(false)}
                  >
                    Cancel
                  </button>
                  <button
                    type="submit"
                    data-testid="submit-review-decision-btn"
                    className="btn btn-primary"
                    disabled={reviewSubmitting}
                  >
                    <CheckCircle2 size={13} />{" "}
                    {reviewSubmitting ? "Recording…" : "Submit Governance Decision"}
                  </button>
                </div>
              </form>

              {decisionHistory.length > 0 && (
                <div style={{ marginTop: 14, borderTop: "1px solid var(--border)", paddingTop: 10 }}>
                  <div style={{ fontSize: 11.5, fontWeight: 600, marginBottom: 6 }}>
                    Recorded Review Decisions ({decisionHistory.length})
                  </div>
                  {decisionHistory.slice(0, 5).map((d) => (
                    <div
                      key={d.id}
                      style={{
                        padding: "6px 8px",
                        borderRadius: 5,
                        border: "1px solid var(--border)",
                        background: "var(--bg-subtle)",
                        marginBottom: 5,
                        fontSize: 11.5,
                      }}
                    >
                      <div style={{ display: "flex", justifyContent: "space-between" }}>
                        <strong>
                          {d.reviewer_name} ({d.reviewer_role || "reviewer"})
                        </strong>
                        <span
                          className={`badge ${
                            d.decision === "approved"
                              ? "badge-success"
                              : d.decision === "changes_requested" ||
                                  d.decision === "returned_for_revision"
                                ? "badge-warning"
                                : "badge-danger"
                          }`}
                        >
                          {d.decision.replace(/_/g, " ")}
                        </span>
                      </div>
                      {d.reason && <div style={{ marginTop: 3 }}>{d.reason}</div>}
                      <div style={{ fontSize: 10.5, color: "var(--text-muted)", marginTop: 2 }}>
                        {d.created_at ? new Date(d.created_at).toLocaleString() : ""} · Overridden QA:{" "}
                        {d.overridden_qa_count} · Open comments: {d.unresolved_comments_count}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Keyboard Shortcut Reference Modal */}
      {shortcutsOpen && (
        <div className="modal-backdrop" onClick={() => setShortcutsOpen(false)}>
          <div className="modal-dialog" style={{ maxWidth: 540 }} onClick={(e) => e.stopPropagation()}>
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
                    ["Ctrl + Alt + Down", "Jump to next unconfirmed segment"],
                    ["F8", "Jump to next segment with QA issues"],
                    ["Ctrl + G", "Jump directly to segment #ordinal"],
                    ["Ctrl + H", "Toggle tag-safe Document Find & Replace"],
                    ["Ctrl + Shift + A", "Quickly add glossary term to Project Termbase"],
                    ["Ctrl + Insert", "Copy source text (including inline tags) to target"],
                    ["Ctrl + Shift + T", "Insert next missing inline tag at cursor"],
                    ["Ctrl + 1 .. 5", "Apply Translation Memory match #1 .. #5"],
                    ["Ctrl + Shift + K", "Open & focus Multi-TM Concordance search"],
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
