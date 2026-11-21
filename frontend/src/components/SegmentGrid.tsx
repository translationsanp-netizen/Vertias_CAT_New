import React, { useEffect, useRef, useState } from "react";
import { useVirtualizer } from "@tanstack/react-virtual";
import {
  AlertTriangle,
  Check,
  CheckCheck,
  Copy,
  GitPullRequest,
  Lock,
  MessageSquare,
  Repeat,
  Save,
  Tag,
  Unlock,
  X,
  XCircle,
} from "lucide-react";
import type { SegmentDto, TermHitDto, TrackedChangeDto, UserRole } from "../types/cat";
import {
  buildPendingRedlineRuns,
  findMissingCanonicalTags,
  tokenizeTaggedText,
} from "../utils/tags";

export type ActiveSaveState =
  | "saved"
  | "dirty"
  | "saving"
  | "qa_blocked"
  | "conflict"
  | "locked";

interface SegmentGridProps {
  segments: SegmentDto[];
  activeSegmentId: string | null;
  activeTermHits?: TermHitDto[];
  activeTrackedChanges?: TrackedChangeDto[];
  trackChangesMode?: boolean;
  draftText: string;
  saveState: ActiveSaveState;
  sourceLocale: string;
  targetLocale: string;
  sourceRtl: boolean;
  targetRtl: boolean;
  currentRole: UserRole;
  onSelectSegment: (seg: SegmentDto) => void;
  onChangeDraft: (val: string) => void;
  onInsertAtCursor: (snippet: string) => void;
  onConfirmAndNext: () => void;
  onSaveDraft: () => void;
  onCopySourceToTarget: () => void;
  onInsertMissingTags: () => void;
  onReviewerAction: (
    segId: string,
    action: "approve" | "lock" | "unlock" | "return_for_correction"
  ) => void;
  onDecideTrackedChange?: (changeId: string, decision: "accept" | "reject") => void;
  onDecideAllTrackedChanges?: (segId: string, decision: "accept" | "reject") => void;
  onInspectPdfPage?: (pageNumber: number, segmentOrdinal: number) => void;
  /** Opens the human MQM finding panel for a segment. Omitted when the viewer cannot read MQM data. */
  onInspectQualityFindings?: (segment: SegmentDto) => void;
  textareaRef: React.MutableRefObject<HTMLTextAreaElement | null>;
}

/**
 * The human MQM badge text, e.g. ``MQM 2`` — the count of *open* human findings on the segment.
 *
 * Returns ``null`` when there is nothing to say, because a segment that has never been evaluated carries
 * zeros and an explicit "MQM 0" would read as "a human confirmed this is clean", which is a different
 * (and much stronger) claim than "nobody has looked at it yet".
 */
export function linguisticQualityBadgeText(
  quality: SegmentDto["linguistic_quality"]
): string | null {
  if (!quality || quality.open_findings <= 0) return null;
  return `MQM ${quality.open_findings}`;
}

/**
 * Badge class for the human signal. Deliberately a *distinct* family from the deterministic QA badges:
 * machine findings use filled warn/danger pills, human findings use an outlined severity pill, so the two
 * signals are never mistaken for each other at a glance.
 */
export function linguisticQualityBadgeClass(
  quality: SegmentDto["linguistic_quality"]
): string {
  switch (quality?.max_severity) {
    case "critical":
      return "badge mqm-badge mqm-critical";
    case "major":
      return "badge mqm-badge mqm-major";
    case "minor":
      return "badge mqm-badge mqm-minor";
    case "neutral":
      return "badge mqm-badge mqm-neutral";
    default:
      return "badge mqm-badge";
  }
}

/** Honest tooltip: counts per severity, plus the reminder that this is a human judgement. */
export function linguisticQualityTitle(quality: SegmentDto["linguistic_quality"]): string {
  if (!quality || quality.open_findings <= 0) return "No human linguistic-quality findings";
  const parts = (["critical", "major", "minor", "neutral"] as const)
    .filter((severity) => quality[severity] > 0)
    .map((severity) => `${quality[severity]} ${severity}`);
  return `Human MQM findings — ${parts.join(", ")}. Click to open the finding panel.`;
}

function statusPillClass(status: SegmentDto["status"], hasBlockingQa: boolean): string {
  if (hasBlockingQa) return "badge badge-danger";
  switch (status) {
    case "confirmed":
      return "badge badge-success";
    case "reviewed":
      return "badge badge-blue";
    case "locked":
      return "badge badge-navy";
    case "draft":
    case "translated":
      return "badge badge-warning";
    default:
      return "badge";
  }
}

export const SegmentGrid: React.FC<SegmentGridProps> = ({
  segments,
  activeSegmentId,
  activeTermHits,
  activeTrackedChanges,
  trackChangesMode = false,
  draftText,
  saveState,
  sourceLocale,
  targetLocale,
  sourceRtl,
  targetRtl,
  currentRole,
  onSelectSegment,
  onChangeDraft,
  onInsertAtCursor,
  onConfirmAndNext,
  onSaveDraft,
  onCopySourceToTarget,
  onInsertMissingTags,
  onReviewerAction,
  onDecideTrackedChange,
  onDecideAllTrackedChanges,
  onInspectPdfPage,
  onInspectQualityFindings,
  textareaRef,
}) => {
  const scrollParentRef = useRef<HTMLDivElement | null>(null);
  const [showDecidedChanges, setShowDecidedChanges] = useState(false);

  const rowVirtualizer = useVirtualizer({
    count: segments.length,
    getScrollElement: () => scrollParentRef.current,
    estimateSize: (idx) => (segments[idx]?.id === activeSegmentId ? 156 : 56),
    overscan: 14,
  });

  useEffect(() => {
    if (!activeSegmentId) return;
    const idx = segments.findIndex((s) => s.id === activeSegmentId);
    if (idx >= 0 && scrollParentRef.current && scrollParentRef.current.clientHeight > 0) {
      rowVirtualizer.scrollToIndex(idx, { align: "auto" });
    }
  }, [activeSegmentId, segments, rowVirtualizer]);

  useEffect(() => {
    if (textareaRef.current && document.activeElement !== textareaRef.current) {
      textareaRef.current.focus();
    }
  }, [activeSegmentId, textareaRef]);

  const virtualItems = rowVirtualizer.getVirtualItems();
  const useFallbackUnvirtualized = virtualItems.length === 0 && segments.length > 0;
  const canReview = currentRole === "reviewer" || currentRole === "pm" || currentRole === "admin";

  const renderTextWithTermHighlights = (
    segId: string,
    textChunk: string,
    chunkIdx: number,
    highlightTerms: boolean
  ) => {
    if (!highlightTerms || !activeTermHits || activeTermHits.length === 0 || !textChunk) {
      return <React.Fragment key={`${segId}-txt-${chunkIdx}`}>{textChunk}</React.Fragment>;
    }

    const candidates = activeTermHits
      .map((hit) => ({
        needle: (hit.matched_text || hit.source_term || "").trim(),
        hit,
      }))
      .filter((c) => c.needle.length > 0)
      .sort((a, b) => b.needle.length - a.needle.length);

    if (candidates.length === 0) {
      return <React.Fragment key={`${segId}-txt-${chunkIdx}`}>{textChunk}</React.Fragment>;
    }

    const escaped = candidates.map((c) =>
      c.needle.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")
    );
    const re = new RegExp(`(${escaped.join("|")})`, "gi");
    const parts = textChunk.split(re);
    if (parts.length <= 1) {
      return <React.Fragment key={`${segId}-txt-${chunkIdx}`}>{textChunk}</React.Fragment>;
    }

    return (
      <React.Fragment key={`${segId}-txt-${chunkIdx}`}>
        {parts.map((part, pIdx) => {
          if (!part) return null;
          const matchedEntry = candidates.find(
            (c) => c.needle.toLowerCase() === part.toLowerCase()
          );
          if (!matchedEntry) {
            return <React.Fragment key={`${segId}-txt-${chunkIdx}-${pIdx}`}>{part}</React.Fragment>;
          }
          const { hit } = matchedEntry;
          const preferred = hit.target_terms.find((t) => t.status === "preferred");
          const admitted = hit.target_terms.find((t) => t.status === "admitted");
          const forbidden = hit.target_terms.filter((t) => t.status === "forbidden");
          const insertTarget = preferred?.term_text || admitted?.term_text || "";
          const tipLines: string[] = [];
          if (preferred) tipLines.push(`Preferred: ${preferred.term_text}`);
          if (admitted && !preferred) tipLines.push(`Admitted: ${admitted.term_text}`);
          if (forbidden.length > 0) {
            tipLines.push(`Forbidden: ${forbidden.map((f) => f.term_text).join(", ")}`);
          }
          if (hit.definition) tipLines.push(hit.definition);
          if (insertTarget) tipLines.push("Click to insert target term");

          return (
            <span
              key={`${segId}-term-${chunkIdx}-${pIdx}`}
              data-testid={`source-term-highlight-${hit.concept_id}`}
              className={`source-term-highlight ${forbidden.length > 0 && !preferred ? "has-forbidden" : ""}`}
              title={tipLines.join(" · ") || hit.source_term}
              onClick={(e) => {
                if (insertTarget) {
                  e.stopPropagation();
                  onInsertAtCursor(insertTarget);
                }
              }}
            >
              {part}
            </span>
          );
        })}
      </React.Fragment>
    );
  };

  const renderTaggedInline = (
    seg: SegmentDto,
    tagged: string,
    clickableToInsert: boolean,
    highlightSourceTerms = false
  ) => {
    const tokens = tokenizeTaggedText(tagged, seg.inline_tags);
    return tokens.map((tok, i) => {
      if (tok.kind === "tag") {
        const isPh = tok.tagType === "placeholder";
        return (
          <span
            key={`${seg.id}-tok-${i}`}
            className={`tag-pill ${isPh ? "placeholder" : ""}`}
            title={
              clickableToInsert
                ? `Click to insert ${tok.value} (${tok.label || "inline tag"})`
                : tok.label || tok.value
            }
            onClick={(e) => {
              if (clickableToInsert) {
                e.stopPropagation();
                onInsertAtCursor(tok.value);
              }
            }}
          >
            {tok.value}
          </span>
        );
      }
      return renderTextWithTermHighlights(
        seg.id,
        tok.value,
        i,
        highlightSourceTerms && clickableToInsert
      );
    });
  };

  const renderTargetRedline = (
    seg: SegmentDto,
    targetText: string,
    changes: TrackedChangeDto[]
  ) => {
    const runs = buildPendingRedlineRuns(targetText, changes);
    return runs.map((run, idx) => {
      if (run.kind === "delete") {
        return (
          <del
            key={`${seg.id}-rd-del-${idx}`}
            className="tc-redline-del"
            data-testid={`redline-del-${run.change?.id || idx}`}
            title={`Proposed deletion by ${run.change?.author_name || "Reviewer"}`}
          >
            {renderTaggedInline(seg, run.taggedText, false)}
          </del>
        );
      }
      if (run.kind === "insert") {
        return (
          <ins
            key={`${seg.id}-rd-ins-${idx}`}
            className="tc-redline-ins"
            data-testid={`redline-ins-${run.change?.id || idx}`}
            title={`Proposed insertion by ${run.change?.author_name || "Reviewer"}`}
          >
            {renderTaggedInline(seg, run.taggedText, false)}
          </ins>
        );
      }
      return (
        <React.Fragment key={`${seg.id}-rd-eq-${idx}`}>
          {renderTaggedInline(seg, run.taggedText, false)}
        </React.Fragment>
      );
    });
  };

  const renderRowContent = (seg: SegmentDto) => {
    const isActive = seg.id === activeSegmentId;
    const isLockedForTranslator = seg.status === "locked" && currentRole === "translator";
    const currentTarget = isActive ? draftText : seg.target_text;
    const missingTags = isActive
      ? findMissingCanonicalTags(seg.inline_tags, draftText)
      : [];
    const openFindings = seg.qa_findings.filter((f) => f.status === "open");
    const segChanges =
      isActive && activeTrackedChanges && activeTrackedChanges.length > 0
        ? activeTrackedChanges
        : seg.tracked_changes || [];
    const pendingChanges = segChanges.filter((c) => c.status === "pending");
    const decidedChanges = segChanges.filter((c) => c.status !== "pending");
    const pendingCount =
      pendingChanges.length || Number(seg.pending_tracked_changes_count || 0);

    return (
      <>
        {/* Col 1: Canonical Segment Number & Metadata Icons */}
        <div className="cat-cell-num">
          <strong>{seg.ordinal}</strong>
          <div style={{ display: "flex", gap: 3, alignItems: "center", flexWrap: "wrap", justifyContent: "center" }}>
            {seg.status === "locked" && (
              <span title="Locked segment">
                <Lock size={11} style={{ color: "var(--navy-900)" }} />
              </span>
            )}
            {seg.is_repetition && (
              <span
                title={`Repeated source segment (${seg.repetition_count || 2} occurrences in document)`}
                style={{ display: "inline-flex", alignItems: "center", gap: 1, color: "var(--blue-600)" }}
              >
                <Repeat size={11} />
                {(seg.repetition_count ?? 1) > 1 && (
                  <span style={{ fontSize: 9.5 }}>×{seg.repetition_count}</span>
                )}
              </span>
            )}
            {pendingCount > 0 && (
              <span
                title={`${pendingCount} pending tracked change(s)`}
                style={{ display: "inline-flex", alignItems: "center", gap: 1, color: "var(--blue-600)" }}
                data-testid={`seg-pending-tc-badge-${seg.ordinal}`}
              >
                <GitPullRequest size={11} />
                <span style={{ fontSize: 10 }}>{pendingCount}</span>
              </span>
            )}
            {seg.open_comments_count > 0 && (
              <span
                title={`${seg.open_comments_count} open comment(s)`}
                style={{ display: "inline-flex", alignItems: "center", gap: 1, color: "var(--warning)" }}
              >
                <MessageSquare size={11} />
                <span style={{ fontSize: 10 }}>{seg.open_comments_count}</span>
              </span>
            )}
          </div>
        </div>

        {/* Col 2: Source Segment Cell */}
        <div className="cat-cell-source" dir={sourceRtl ? "rtl" : "ltr"}>
          <div>
            {renderTaggedInline(
              seg,
              seg.source_text,
              isActive && !isLockedForTranslator,
              isActive
            )}
          </div>
          {(isActive || seg.story_type !== "body" || seg.page_number != null) && (
            <div
              dir="ltr"
              style={{
                marginTop: 5,
                display: "flex",
                gap: 6,
                alignItems: "center",
                flexWrap: "wrap",
                fontSize: 10.5,
                color: "var(--text-muted)",
              }}
            >
              {seg.page_number != null &&
                (onInspectPdfPage ? (
                  <button
                    type="button"
                    data-testid={`seg-pdf-page-btn-${seg.ordinal}`}
                    className="badge badge-blue"
                    style={{
                      fontSize: 10,
                      padding: "0 5px",
                      cursor: "pointer",
                      border: "none",
                    }}
                    title={`Inspect PDF Source Page ${seg.page_number} (Segment #${seg.ordinal})`}
                    onClick={(e) => {
                      e.stopPropagation();
                      onInspectPdfPage(seg.page_number!, seg.ordinal);
                    }}
                  >
                    P.{seg.page_number}
                  </button>
                ) : (
                  <span
                    className="badge badge-blue"
                    style={{ fontSize: 10, padding: "0 5px" }}
                    data-testid={`seg-pdf-page-badge-${seg.ordinal}`}
                  >
                    P.{seg.page_number}
                  </span>
                ))}
              {seg.extraction_source === "ocr" && (
                <span
                  data-testid={`seg-pdf-provenance-${seg.ordinal}`}
                  className={
                    seg.ocr_confidence != null && seg.ocr_confidence < 75
                      ? "badge badge-danger"
                      : "badge badge-warning"
                  }
                  style={{ fontSize: 10, padding: "0 5px" }}
                  title={
                    seg.ocr_confidence != null
                      ? `Extracted via isolated OCR (${seg.ocr_confidence.toFixed(1)}% mean word confidence)`
                      : "Extracted via isolated OCR"
                  }
                >
                  OCR{seg.ocr_confidence != null ? ` ${Math.round(seg.ocr_confidence)}%` : ""}
                </span>
              )}
              {seg.extraction_source === "native" && (
                <span
                  data-testid={`seg-pdf-provenance-${seg.ordinal}`}
                  className="badge badge-success"
                  style={{ fontSize: 10, padding: "0 5px" }}
                  title="Extracted directly from embedded digital PDF text stream (native provenance)"
                >
                  NATIVE
                </span>
              )}
              <span className="badge" style={{ fontSize: 10, padding: "0 5px" }}>
                {seg.story_type}
              </span>
              {seg.context_path && <span>{seg.context_path}</span>}
              <span>· {seg.word_count}w</span>
            </div>
          )}
        </div>

        {/* Col 3: Target Segment Cell */}
        <div
          className="cat-cell-target"
          dir={targetRtl ? "rtl" : "ltr"}
          onClick={(e) => {
            if (isActive) e.stopPropagation();
          }}
        >
          {isActive ? (
            <>
              <textarea
                ref={textareaRef}
                aria-label={`Target segment ${seg.ordinal}`}
                dir={targetRtl ? "rtl" : "ltr"}
                className="cat-target-editor"
                value={draftText}
                disabled={isLockedForTranslator}
                placeholder={
                  isLockedForTranslator
                    ? "Segment is locked by reviewer"
                    : "Enter translation… (Ctrl+Enter to Confirm & Next)"
                }
                onChange={(e) => onChangeDraft(e.target.value)}
              />

              {/* Live Atomic Tag Preview when segment contains tags */}
              {seg.inline_tags.length > 0 && draftText.trim() !== "" && (
                <div
                  style={{
                    padding: "4px 7px",
                    borderRadius: 4,
                    background: "var(--bg-subtle)",
                    border: "1px solid var(--border)",
                    fontSize: 12,
                  }}
                >
                  {renderTaggedInline(seg, draftText, false)}
                </div>
              )}

              {/* Persistent Tracked Changes Strip (Pending + Optional Accepted/Rejected Audit) */}
              {segChanges.length > 0 && (
                <div
                  className="cat-tc-strip"
                  data-testid="active-segment-tracked-changes"
                  dir="ltr"
                >
                  <div
                    style={{
                      display: "flex",
                      justifyContent: "space-between",
                      alignItems: "center",
                      gap: 6,
                      flexWrap: "wrap",
                    }}
                  >
                    <div style={{ display: "inline-flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                      <strong style={{ color: "var(--navy-900)" }}>
                        <GitPullRequest size={11} style={{ verticalAlign: "text-bottom", marginRight: 3 }} />
                        Tracked Changes
                      </strong>
                      {pendingChanges.length > 0 && (
                        <span className="badge tc-status-pending" style={{ fontSize: 10 }}>
                          {pendingChanges.length} pending
                        </span>
                      )}
                      {decidedChanges.length > 0 && (
                        <button
                          type="button"
                          className="btn btn-xs"
                          style={{ height: 20, fontSize: 10, padding: "0 6px" }}
                          onClick={() => setShowDecidedChanges((v) => !v)}
                        >
                          {showDecidedChanges
                            ? `Hide Decided (${decidedChanges.length})`
                            : `Show Accepted/Rejected (${decidedChanges.length})`}
                        </button>
                      )}
                    </div>

                    {canReview && pendingChanges.length > 0 && onDecideAllTrackedChanges && (
                      <div style={{ display: "inline-flex", gap: 4 }}>
                        <button
                          type="button"
                          data-testid="accept-all-tc-btn"
                          className="btn btn-primary btn-xs"
                          style={{ height: 22, fontSize: 10.5 }}
                          onClick={() => onDecideAllTrackedChanges(seg.id, "accept")}
                          title="Accept all pending tracked changes in this segment"
                        >
                          <Check size={11} /> Accept All
                        </button>
                        <button
                          type="button"
                          data-testid="reject-all-tc-btn"
                          className="btn btn-xs"
                          style={{ height: 22, fontSize: 10.5 }}
                          onClick={() => onDecideAllTrackedChanges(seg.id, "reject")}
                          title="Reject all pending tracked changes in this segment"
                        >
                          <X size={11} /> Reject All
                        </button>
                      </div>
                    )}
                  </div>

                  {pendingChanges.length > 0 && seg.target_text.trim() !== "" && (
                    <div
                      dir={targetRtl ? "rtl" : "ltr"}
                      data-testid="active-segment-redline-preview"
                      style={{
                        padding: "4px 7px",
                        borderRadius: 4,
                        background: "var(--bg-surface)",
                        border: "1px dashed var(--border-strong)",
                        fontSize: 12,
                      }}
                    >
                      {renderTargetRedline(seg, seg.target_text, pendingChanges)}
                    </div>
                  )}

                  {(showDecidedChanges ? segChanges : pendingChanges).map((ch) => (
                    <div
                      key={ch.id}
                      data-testid={`tracked-change-item-${ch.id}`}
                      className={`cat-tc-item ${ch.status !== "pending" ? "is-decided" : ""}`}
                    >
                      <div style={{ display: "flex", flexDirection: "column", gap: 2, minWidth: 0 }}>
                        <div style={{ display: "flex", alignItems: "center", gap: 5, flexWrap: "wrap" }}>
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
                          <span style={{ fontSize: 10.5, fontWeight: 600 }}>
                            {ch.change_type}
                          </span>
                          <span style={{ fontSize: 10.5, color: "var(--text-secondary)" }}>
                            by {ch.author_name} · r{ch.proposed_revision_no}
                            {ch.decided_by_name
                              ? ` · ${ch.status} by ${ch.decided_by_name}`
                              : ""}
                          </span>
                        </div>
                        <div dir={targetRtl ? "rtl" : "ltr"} style={{ fontSize: 12 }}>
                          {ch.before_fragment && (
                            <del className="tc-redline-del">
                              {renderTaggedInline(seg, ch.before_fragment, false)}
                            </del>
                          )}
                          {ch.after_fragment && (
                            <ins className="tc-redline-ins">
                              {renderTaggedInline(seg, ch.after_fragment, false)}
                            </ins>
                          )}
                        </div>
                      </div>

                      {ch.status === "pending" && canReview && onDecideTrackedChange && (
                        <div style={{ display: "inline-flex", gap: 4, flexShrink: 0 }}>
                          <button
                            type="button"
                            data-testid={`accept-tc-${ch.id}`}
                            className="btn btn-xs"
                            style={{ height: 22, fontSize: 10.5 }}
                            onClick={() => onDecideTrackedChange(ch.id, "accept")}
                            title="Accept this tracked change"
                          >
                            <Check size={11} /> Accept
                          </button>
                          <button
                            type="button"
                            data-testid={`reject-tc-${ch.id}`}
                            className="btn btn-xs"
                            style={{ height: 22, fontSize: 10.5 }}
                            onClick={() => onDecideTrackedChange(ch.id, "reject")}
                            title="Reject this tracked change and revert its span"
                          >
                            <X size={11} /> Reject
                          </button>
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              )}

              {/* Inline QA Findings Banner */}
              {openFindings.length > 0 && (
                <div
                  dir="ltr"
                  style={{
                    padding: "5px 8px",
                    borderRadius: 4,
                    background: seg.has_blocking_qa ? "var(--danger-bg)" : "var(--warning-bg)",
                    border: `1px solid ${
                      seg.has_blocking_qa ? "var(--danger-border)" : "var(--warning-border)"
                    }`,
                    fontSize: 11.5,
                  }}
                >
                  {openFindings.map((f) => (
                    <div key={f.id} style={{ display: "flex", alignItems: "center", gap: 5 }}>
                      {f.severity === "error" ? (
                        <XCircle size={12} style={{ color: "var(--danger)", flexShrink: 0 }} />
                      ) : (
                        <AlertTriangle size={12} style={{ color: "var(--warning)", flexShrink: 0 }} />
                      )}
                      <span>
                        <strong>[{f.rule_id}]</strong> {f.message}
                      </span>
                    </div>
                  ))}
                </div>
              )}

              {/* Compact Professional Row Action Strip */}
              <div className="cat-row-actions" dir="ltr">
                <div style={{ display: "inline-flex", gap: 5, flexWrap: "wrap" }}>
                  <button
                    type="button"
                    className="btn btn-primary btn-xs"
                    disabled={saveState === "saving" || isLockedForTranslator}
                    onClick={onConfirmAndNext}
                    title={
                      trackChangesMode && canReview
                        ? "Record proposed edit as a persistent tracked change & advance (Ctrl+Enter)"
                        : "Confirm translation, update TM & advance (Ctrl+Enter)"
                    }
                  >
                    {trackChangesMode && canReview ? (
                      <>
                        <GitPullRequest size={12} /> Propose Change & Next
                      </>
                    ) : (
                      <>
                        <Check size={12} /> Confirm & Next
                      </>
                    )}
                  </button>
                  <button
                    type="button"
                    className="btn btn-xs"
                    disabled={saveState === "saving" || isLockedForTranslator}
                    onClick={onSaveDraft}
                    title={
                      trackChangesMode && canReview
                        ? "Record proposed edit as a persistent tracked change (Ctrl+S)"
                        : "Save as unconfirmed draft (Ctrl+S)"
                    }
                  >
                    <Save size={12} />{" "}
                    {trackChangesMode && canReview ? "Save Tracked Edit" : "Save Draft"}
                  </button>
                  <button
                    type="button"
                    className="btn btn-xs"
                    disabled={isLockedForTranslator}
                    onClick={onCopySourceToTarget}
                    title="Copy source text & inline tags to target (Ctrl+Insert)"
                  >
                    <Copy size={12} /> Copy Source
                  </button>
                  {missingTags.length > 0 && !isLockedForTranslator && (
                    <button
                      type="button"
                      className="btn btn-secondary btn-xs"
                      onClick={onInsertMissingTags}
                      title="Append missing required source tags/placeholders (Ctrl+Shift+T)"
                    >
                      <Tag size={12} /> Insert Missing Tags ({missingTags.length})
                    </button>
                  )}
                </div>

                {canReview && (
                  <div style={{ display: "inline-flex", gap: 4 }}>
                    <button
                      type="button"
                      className="btn btn-xs"
                      onClick={() => onReviewerAction(seg.id, "approve")}
                      title="Reviewer: mark segment as Reviewed"
                    >
                      <CheckCheck size={12} /> Approve
                    </button>
                    {seg.status !== "locked" ? (
                      <button
                        type="button"
                        className="btn btn-xs"
                        onClick={() => onReviewerAction(seg.id, "lock")}
                        title="Lock segment against translator edits"
                      >
                        <Lock size={12} /> Lock
                      </button>
                    ) : (
                      <button
                        type="button"
                        className="btn btn-xs"
                        onClick={() => onReviewerAction(seg.id, "unlock")}
                        title="Unlock segment"
                      >
                        <Unlock size={12} /> Unlock
                      </button>
                    )}
                  </div>
                )}
              </div>
            </>
          ) : currentTarget.trim() ? (
            <div>
              {pendingChanges.length > 0
                ? renderTargetRedline(seg, currentTarget, pendingChanges)
                : renderTaggedInline(seg, currentTarget, false)}
            </div>
          ) : (
            <span style={{ color: "var(--text-muted)", fontStyle: "italic", fontSize: 12.5 }}>
              Untranslated
            </span>
          )}
        </div>

        {/* Col 4: Status & QA Gate Cell */}
        <div className="cat-cell-status">
          <span className={statusPillClass(seg.status, seg.has_blocking_qa)}>
            {seg.status}
          </span>
          {pendingCount > 0 && (
            <span className="badge tc-status-pending" style={{ fontSize: 10 }}>
              {pendingCount} chg
            </span>
          )}
          {seg.has_blocking_qa && (
            <span className="badge badge-danger" style={{ fontSize: 10 }}>
              QA Error
            </span>
          )}
          {!seg.has_blocking_qa && seg.qa_warning_count > 0 && (
            <span className="badge badge-warning" style={{ fontSize: 10 }}>
              {seg.qa_warning_count} warn
            </span>
          )}
          {/* Phase 21 — the human signal sits *beside* the machine signal, never merged into it. */}
          {linguisticQualityBadgeText(seg.linguistic_quality) &&
            (onInspectQualityFindings ? (
              <button
                type="button"
                className={linguisticQualityBadgeClass(seg.linguistic_quality)}
                style={{ fontSize: 10, cursor: "pointer", border: "none" }}
                title={linguisticQualityTitle(seg.linguistic_quality)}
                data-testid={`seg-mqm-badge-${seg.ordinal}`}
                onClick={(e) => {
                  e.stopPropagation();
                  onInspectQualityFindings(seg);
                }}
              >
                {linguisticQualityBadgeText(seg.linguistic_quality)}
              </button>
            ) : (
              <span
                className={linguisticQualityBadgeClass(seg.linguistic_quality)}
                style={{ fontSize: 10 }}
                title={linguisticQualityTitle(seg.linguistic_quality)}
                data-testid={`seg-mqm-badge-${seg.ordinal}`}
              >
                {linguisticQualityBadgeText(seg.linguistic_quality)}
              </span>
            ))}
          <span style={{ fontSize: 10, color: "var(--text-muted)" }}>
            r{seg.current_revision_no}
            {seg.last_origin === "tm"
              ? " · TM"
              : seg.last_origin === "leverage"
                ? " · LEV"
                : seg.last_origin === "review_edit"
                  ? " · REV"
                  : ""}
          </span>
        </div>
      </>
    );
  };

  return (
    <div className="cat-grid-pane">
      <div className="cat-grid-header" role="row">
        <div>#</div>
        <div>Source ({sourceLocale})</div>
        <div>Target ({targetLocale}{targetRtl ? " · RTL" : ""})</div>
        <div>Status / QA</div>
      </div>

      <div ref={scrollParentRef} className="cat-grid-scroll" role="grid" aria-label="Bilingual Segment Grid">
        {segments.length === 0 ? (
          <div style={{ padding: 28, textAlign: "center", color: "var(--text-secondary)" }}>
            No segments match the active filter criteria.
          </div>
        ) : useFallbackUnvirtualized ? (
          segments.slice(0, 60).map((seg) => {
            const isActive = seg.id === activeSegmentId;
            return (
              <div
                key={seg.id}
                role="row"
                className={`cat-row ${isActive ? "active" : ""} ${seg.has_blocking_qa ? "has-error" : ""}`}
                onClick={() => !isActive && onSelectSegment(seg)}
              >
                {renderRowContent(seg)}
              </div>
            );
          })
        ) : (
          <div
            style={{
              height: `${rowVirtualizer.getTotalSize()}px`,
              width: "100%",
              position: "relative",
            }}
          >
            {virtualItems.map((vRow) => {
              const seg = segments[vRow.index];
              const isActive = seg.id === activeSegmentId;
              return (
                <div
                  key={seg.id}
                  data-index={vRow.index}
                  ref={rowVirtualizer.measureElement}
                  role="row"
                  className={`cat-row ${isActive ? "active" : ""} ${seg.has_blocking_qa ? "has-error" : ""}`}
                  style={{
                    position: "absolute",
                    top: 0,
                    left: 0,
                    width: "100%",
                    transform: `translateY(${vRow.start}px)`,
                  }}
                  onClick={() => !isActive && onSelectSegment(seg)}
                >
                  {renderRowContent(seg)}
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
};
