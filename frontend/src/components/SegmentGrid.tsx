import React, { useEffect, useRef } from "react";
import { useVirtualizer } from "@tanstack/react-virtual";
import {
  AlertTriangle,
  Check,
  CheckCheck,
  Copy,
  Lock,
  MessageSquare,
  Repeat,
  Save,
  Tag,
  Unlock,
  XCircle,
} from "lucide-react";
import type { SegmentDto, TermHitDto, UserRole } from "../types/cat";
import { findMissingCanonicalTags, tokenizeTaggedText } from "../utils/tags";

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
  textareaRef: React.MutableRefObject<HTMLTextAreaElement | null>;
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
  textareaRef,
}) => {
  const scrollParentRef = useRef<HTMLDivElement | null>(null);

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

  const renderRowContent = (seg: SegmentDto) => {
    const isActive = seg.id === activeSegmentId;
    const isLockedForTranslator = seg.status === "locked" && currentRole === "translator";
    const currentTarget = isActive ? draftText : seg.target_text;
    const missingTags = isActive
      ? findMissingCanonicalTags(seg.inline_tags, draftText)
      : [];
    const openFindings = seg.qa_findings.filter((f) => f.status === "open");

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
          {(isActive || seg.story_type !== "body") && (
            <div
              dir="ltr"
              style={{
                marginTop: 5,
                display: "flex",
                gap: 6,
                alignItems: "center",
                fontSize: 10.5,
                color: "var(--text-muted)",
              }}
            >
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
                    title="Confirm translation, update TM & advance (Ctrl+Enter)"
                  >
                    <Check size={12} /> Confirm & Next
                  </button>
                  <button
                    type="button"
                    className="btn btn-xs"
                    disabled={saveState === "saving" || isLockedForTranslator}
                    onClick={onSaveDraft}
                    title="Save as unconfirmed draft (Ctrl+S)"
                  >
                    <Save size={12} /> Save Draft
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
            <div>{renderTaggedInline(seg, currentTarget, false)}</div>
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
