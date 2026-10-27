import React, { useEffect, useRef } from "react";
import { useVirtualizer } from "@tanstack/react-virtual";
import type {
  ConflictPayload,
  SaveUiState,
  SegmentDto,
  SegmentStatus,
  TextDirection,
  TmHitDto,
} from "../types/cat";
import { findMissingCanonicalTags, tokenizeTaggedText } from "../utils/tags";

interface Props {
  segments: SegmentDto[];
  activeSegmentId: string | null;
  sourceDirection: TextDirection;
  targetDirection: TextDirection;
  draftText: string;
  saveState: SaveUiState;
  saveErrorMessage: string | null;
  conflict: ConflictPayload | null;
  tmMatches: TmHitDto[];
  onSelectSegment: (segment: SegmentDto) => void;
  onChangeDraft: (newText: string) => void;
  onSaveSegment: (status: SegmentStatus, advanceNext: boolean, forceBaseRev?: number) => Promise<void>;
  onAcceptServerConflict: () => void;
}

const SAVE_LABELS: Record<SaveUiState, string> = {
  saved: "Saved",
  dirty: "Unsaved Draft",
  saving: "Saving…",
  error: "Save Failed",
  conflict: "Revision Conflict (409)",
  qa_blocked: "Blocked by QA",
};

export const SegmentGrid: React.FC<Props> = ({
  segments,
  activeSegmentId,
  sourceDirection,
  targetDirection,
  draftText,
  saveState,
  saveErrorMessage,
  conflict,
  tmMatches,
  onSelectSegment,
  onChangeDraft,
  onSaveSegment,
  onAcceptServerConflict,
}) => {
  const scrollParentRef = useRef<HTMLDivElement | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);

  const rowVirtualizer = useVirtualizer({
    count: segments.length,
    getScrollElement: () => scrollParentRef.current,
    estimateSize: (idx) => (segments[idx]?.id === activeSegmentId ? 210 : 108),
    overscan: 12,
    initialRect: { width: 960, height: 760 },
  });

  useEffect(() => {
    if (activeSegmentId && textareaRef.current) {
      textareaRef.current.focus();
    }
  }, [activeSegmentId]);

  const insertAtCursor = (snippet: string) => {
    const el = textareaRef.current;
    if (!el) {
      onChangeDraft(draftText + snippet);
      return;
    }
    const start = el.selectionStart ?? draftText.length;
    const end = el.selectionEnd ?? draftText.length;
    const updated = draftText.slice(0, start) + snippet + draftText.slice(end);
    onChangeDraft(updated);
    requestAnimationFrame(() => {
      el.focus();
      const pos = start + snippet.length;
      el.setSelectionRange(pos, pos);
    });
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>, seg: SegmentDto) => {
    const mod = e.ctrlKey || e.metaKey;
    if (mod && e.key === "Enter") {
      e.preventDefault();
      void onSaveSegment("confirmed", true);
      return;
    }
    if (mod && (e.key === "s" || e.key === "S")) {
      e.preventDefault();
      void onSaveSegment("draft", false);
      return;
    }
    if (e.altKey && e.key === "Insert") {
      e.preventDefault();
      onChangeDraft(seg.source_text);
      return;
    }
    if (e.altKey && e.key === "ArrowDown") {
      e.preventDefault();
      const idx = segments.findIndex((s) => s.id === seg.id);
      if (idx >= 0 && idx + 1 < segments.length) {
        onSelectSegment(segments[idx + 1]);
      }
      return;
    }
    if (e.altKey && e.key === "ArrowUp") {
      e.preventDefault();
      const idx = segments.findIndex((s) => s.id === seg.id);
      if (idx > 0) {
        onSelectSegment(segments[idx - 1]);
      }
      return;
    }
    if (mod && /^[1-5]$/.test(e.key)) {
      const hitIdx = Number(e.key) - 1;
      if (tmMatches[hitIdx]) {
        e.preventDefault();
        onChangeDraft(tmMatches[hitIdx].target_text);
      }
    }
  };

  if (segments.length === 0) {
    return (
      <div className="grid-scroll-container">
        <div className="card" style={{ textAlign: "center", color: "var(--text-muted)" }}>
          No segments match the current filter criteria.
        </div>
      </div>
    );
  }

  const virtualItems = rowVirtualizer.getVirtualItems();
  const renderedRows =
    virtualItems.length > 0
      ? virtualItems.map((vRow) => ({
          index: vRow.index,
          start: vRow.start,
          virtualized: true,
        }))
      : segments.slice(0, 50).map((_, idx) => ({
          index: idx,
          start: 0,
          virtualized: false,
        }));

  return (
    <div ref={scrollParentRef} className="grid-scroll-container" data-testid="segment-grid">
      <div
        style={
          virtualItems.length > 0
            ? {
                height: `${rowVirtualizer.getTotalSize()}px`,
                width: "100%",
                position: "relative",
              }
            : { width: "100%" }
        }
      >
        {renderedRows.map((rowMeta) => {
          const seg = segments[rowMeta.index];
          const isActive = seg.id === activeSegmentId;
          const tokens = tokenizeTaggedText(seg.source_text, seg.tags);
          const displayedTarget = isActive ? draftText : seg.target_text;
          const missingTags = isActive
            ? findMissingCanonicalTags(seg.tags, draftText)
            : [];
          const openFindings = seg.qa_findings.filter((f) => f.status === "open");

          return (
            <div
              key={seg.id}
              data-index={rowMeta.index}
              ref={rowMeta.virtualized ? rowVirtualizer.measureElement : undefined}
              style={
                rowMeta.virtualized
                  ? {
                      position: "absolute",
                      top: 0,
                      left: 0,
                      width: "100%",
                      transform: `translateY(${rowMeta.start}px)`,
                      paddingBottom: "6px",
                    }
                  : { paddingBottom: "6px" }
              }
            >
              <div
                className={`segment-row ${isActive ? "active" : ""} ${
                  seg.has_blocking_qa ? "qa-blocked" : ""
                }`}
                onClick={() => {
                  if (!isActive) onSelectSegment(seg);
                }}
                data-testid={`segment-row-${seg.ordinal}`}
              >
                <div className="segment-meta">
                  <div style={{ display: "flex", alignItems: "center", gap: "0.45rem" }}>
                    <strong>#{seg.ordinal}</strong>
                    <span className={`status-pill status-${seg.status}`}>{seg.status}</span>
                    <span>{seg.breadcrumb}</span>
                    {seg.is_repetition && (
                      <span className="tag-pill" title="Repeated source text in document">
                        REP
                      </span>
                    )}
                  </div>
                  <div style={{ display: "flex", alignItems: "center", gap: "0.45rem" }}>
                    <span>rev {seg.current_revision_no}</span>
                    {isActive && (
                      <span
                        className={`save-badge save-${saveState}`}
                        data-testid="active-save-state"
                      >
                        {SAVE_LABELS[saveState]}
                      </span>
                    )}
                  </div>
                </div>

                <div className="segment-cols">
                  {/* Source Column with BiDi + Clickable Tag Pills */}
                  <div
                    className="source-box"
                    dir={sourceDirection}
                    lang={sourceDirection === "rtl" ? "fa" : "en"}
                  >
                    {tokens.map((tok, idx) =>
                      tok.kind === "tag" ? (
                        <bdi key={idx} dir="ltr">
                          <button
                            type="button"
                            className={`tag-pill ${
                              tok.tagType === "placeholder" ? "placeholder" : ""
                            }`}
                            title={`Click to insert ${tok.value} (${tok.label})`}
                            onClick={(ev) => {
                              ev.stopPropagation();
                              if (!isActive) {
                                onSelectSegment(seg);
                              } else {
                                insertAtCursor(tok.value);
                              }
                            }}
                          >
                            {tok.value}
                          </button>
                        </bdi>
                      ) : (
                        <React.Fragment key={idx}>{tok.value}</React.Fragment>
                      )
                    )}
                  </div>

                  {/* Target Column */}
                  <div>
                    {isActive ? (
                      <>
                        <textarea
                          ref={textareaRef}
                          className="target-textarea"
                          dir={targetDirection}
                          value={draftText}
                          onChange={(e) => onChangeDraft(e.target.value)}
                          onKeyDown={(e) => handleKeyDown(e, seg)}
                          placeholder={
                            targetDirection === "rtl"
                              ? "ترجمه را اینجا وارد کنید… (Ctrl+Enter برای تایید)"
                              : "Enter translation… (Ctrl+Enter to Confirm, Ctrl+S for Draft)"
                          }
                          aria-label={`Target segment ${seg.ordinal}`}
                        />

                        {missingTags.length > 0 && (
                          <div
                            style={{
                              display: "flex",
                              alignItems: "center",
                              justifyContent: "space-between",
                              marginTop: "0.3rem",
                              padding: "0.25rem 0.45rem",
                              borderRadius: 4,
                              background: "var(--warning-bg)",
                              color: "var(--warning)",
                              fontSize: "0.75rem",
                            }}
                          >
                            <span>
                              Missing inline tags:{" "}
                              <bdi dir="ltr">
                                <code>{missingTags.join(" ")}</code>
                              </bdi>
                            </span>
                            <button
                              type="button"
                              className="btn btn-sm"
                              onClick={() => insertAtCursor(missingTags.join(""))}
                            >
                              Insert Missing Tags
                            </button>
                          </div>
                        )}

                        {saveErrorMessage && (
                          <div
                            className="alert alert-error"
                            style={{ marginTop: "0.35rem", marginBottom: 0, padding: "0.35rem 0.55rem" }}
                            role="alert"
                          >
                            {saveErrorMessage}
                          </div>
                        )}

                        {conflict && conflict.segment_id === seg.id && (
                          <div
                            className="alert alert-error"
                            style={{ marginTop: "0.4rem", marginBottom: 0 }}
                            data-testid="conflict-resolution-panel"
                          >
                            <strong>
                              Concurrent Edit Detected (Server is at rev{" "}
                              {conflict.current_revision_no}, your edit was based on rev{" "}
                              {conflict.based_on_revision_no}):
                            </strong>
                            <div style={{ marginTop: "0.3rem", fontSize: "0.78rem" }}>
                              <div>
                                <em>Server current text:</em>{" "}
                                <bdi dir={targetDirection}>
                                  {conflict.current_target_text || "(empty)"}
                                </bdi>
                              </div>
                            </div>
                            <div style={{ display: "flex", gap: "0.45rem", marginTop: "0.45rem" }}>
                              <button
                                type="button"
                                className="btn btn-sm"
                                onClick={onAcceptServerConflict}
                              >
                                Adopt Server Version
                              </button>
                              <button
                                type="button"
                                className="btn btn-sm btn-primary"
                                onClick={() =>
                                  void onSaveSegment(
                                    "translated",
                                    false,
                                    conflict.current_revision_no
                                  )
                                }
                              >
                                Overwrite Server with My Draft (rev{" "}
                                {conflict.current_revision_no + 1})
                              </button>
                            </div>
                          </div>
                        )}

                        <div
                          style={{
                            display: "flex",
                            flexWrap: "wrap",
                            gap: "0.38rem",
                            marginTop: "0.4rem",
                          }}
                        >
                          <button
                            type="button"
                            className="btn btn-sm btn-success"
                            onClick={() => void onSaveSegment("confirmed", true)}
                            disabled={saveState === "saving"}
                          >
                            Confirm & Next (Ctrl+Enter)
                          </button>
                          <button
                            type="button"
                            className="btn btn-sm"
                            onClick={() => void onSaveSegment("draft", false)}
                            disabled={saveState === "saving"}
                          >
                            Save Draft (Ctrl+S)
                          </button>
                          <button
                            type="button"
                            className="btn btn-sm"
                            onClick={() => onChangeDraft(seg.source_text)}
                          >
                            Copy Source
                          </button>
                        </div>
                      </>
                    ) : (
                      <div
                        className="source-box"
                        dir={targetDirection}
                        style={{
                          background: displayedTarget ? "#ffffff" : "#f8fafc",
                          color: displayedTarget ? "var(--text-main)" : "#94a3b8",
                          minHeight: 42,
                        }}
                      >
                        {displayedTarget || "— Click to translate —"}
                      </div>
                    )}

                    {openFindings.length > 0 && (
                      <div style={{ marginTop: "0.35rem", display: "flex", flexWrap: "wrap", gap: "0.3rem" }}>
                        {openFindings.map((f) => (
                          <span
                            key={f.id}
                            style={{
                              fontSize: "0.72rem",
                              padding: "0.1rem 0.4rem",
                              borderRadius: 4,
                              background:
                                f.severity === "error" ? "var(--danger-bg)" : "var(--warning-bg)",
                              color: f.severity === "error" ? "var(--danger)" : "var(--warning)",
                            }}
                          >
                            [{f.rule_id}] {f.message}
                          </span>
                        ))}
                      </div>
                    )}
                  </div>
                </div>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
};
