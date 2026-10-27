import React, { useCallback, useEffect, useState } from "react";
import { ApiClientError, catApi } from "../api/client";
import type {
  ConflictPayload,
  DocumentSummary,
  ProgressStats,
  ProjectDetail,
  SaveUiState,
  SegmentAssistanceResponse,
  SegmentDto,
  SegmentStatus,
  TextDirection,
} from "../types/cat";
import { makeIdempotencyKey } from "../utils/tags";
import { RightDock } from "./RightDock";
import { SegmentGrid } from "./SegmentGrid";

interface Props {
  project: ProjectDetail;
  documentSummary: DocumentSummary;
  onBackToProject: () => void;
}

function draftStorageKey(segId: string, revNo: number): string {
  return `tmu_cat_draft:${segId}:r${revNo}`;
}

export const CatEditorView: React.FC<Props> = ({
  project,
  documentSummary,
  onBackToProject,
}) => {
  const [segments, setSegments] = useState<SegmentDto[]>([]);
  const [progress, setProgress] = useState<ProgressStats>(documentSummary.progress);
  const [sourceDir, setSourceDir] = useState<TextDirection>(project.source_direction);
  const [targetDir, setTargetDir] = useState<TextDirection>(project.target_direction);

  // Filters
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("all");
  const [onlyQaIssues, setOnlyQaIssues] = useState(false);

  // Active segment & save state machine
  const [activeSegmentId, setActiveSegmentId] = useState<string | null>(null);
  const [draftText, setDraftText] = useState("");
  const [saveState, setSaveState] = useState<SaveUiState>("saved");
  const [saveErrorMessage, setSaveErrorMessage] = useState<string | null>(null);
  const [conflict, setConflict] = useState<ConflictPayload | null>(null);
  const [assistance, setAssistance] = useState<SegmentAssistanceResponse | null>(null);

  const activeSegment = segments.find((s) => s.id === activeSegmentId) || null;

  const loadSegments = useCallback(async () => {
    const res = await catApi.listSegments(documentSummary.id, {
      search: search.trim() || undefined,
      status: statusFilter,
      only_qa_issues: onlyQaIssues,
      limit: 1000,
    });
    setSegments(res.items);
    setProgress(res.progress);
    setSourceDir(res.source_direction);
    setTargetDir(res.target_direction);
    return res.items;
  }, [documentSummary.id, search, statusFilter, onlyQaIssues]);

  const activateSegment = useCallback(async (seg: SegmentDto) => {
    setActiveSegmentId(seg.id);
    setSaveErrorMessage(null);
    setConflict(null);

    // Check if an uncommitted local draft exists for this exact base revision
    let recovered: string | null = null;
    try {
      recovered = window.localStorage.getItem(draftStorageKey(seg.id, seg.current_revision_no));
    } catch {
      recovered = null;
    }

    if (recovered !== null && recovered !== seg.target_text) {
      setDraftText(recovered);
      setSaveState("dirty");
    } else {
      setDraftText(seg.target_text);
      setSaveState("saved");
    }

    try {
      void catApi.acquireLease(seg.id);
      const assist = await catApi.getSegmentAssistance(seg.id);
      setAssistance(assist);
    } catch {
      setAssistance(null);
    }
  }, []);

  useEffect(() => {
    void loadSegments().then((items) => {
      if (items.length > 0 && !activeSegmentId) {
        void activateSegment(items[0]);
      }
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [loadSegments]);

  // Warn before closing browser tab if there is an unsaved draft
  useEffect(() => {
    const handler = (ev: BeforeUnloadEvent) => {
      if (saveState === "dirty") {
        ev.preventDefault();
        ev.returnValue = "";
      }
    };
    window.addEventListener("beforeunload", handler);
    return () => window.removeEventListener("beforeunload", handler);
  }, [saveState]);

  const handleChangeDraft = (newText: string) => {
    setDraftText(newText);
    setSaveErrorMessage(null);
    if (!activeSegment) return;
    if (newText !== activeSegment.target_text) {
      setSaveState("dirty");
      try {
        window.localStorage.setItem(
          draftStorageKey(activeSegment.id, activeSegment.current_revision_no),
          newText
        );
      } catch {
        // Ignore storage quota errors
      }
    } else {
      setSaveState("saved");
    }
  };

  const handleSaveSegment = async (
    desiredStatus: SegmentStatus,
    advanceNext: boolean,
    forceBaseRev?: number
  ) => {
    if (!activeSegment) return;
    const baseRev = forceBaseRev ?? activeSegment.current_revision_no;
    setSaveState("saving");
    setSaveErrorMessage(null);

    try {
      const result = await catApi.saveSegmentTarget(activeSegment.id, {
        target_text: draftText,
        status: desiredStatus,
        based_on_revision_no: baseRev,
        idempotency_key: makeIdempotencyKey(activeSegment.id, baseRev),
        propagate_repetitions: true,
      });

      try {
        window.localStorage.removeItem(
          draftStorageKey(activeSegment.id, activeSegment.current_revision_no)
        );
      } catch {
        // Ignore
      }

      setConflict(null);
      setSaveState("saved");
      setProgress(result.progress);

      let updatedList: SegmentDto[];
      if (result.propagated_segment_ids.length > 0) {
        updatedList = await loadSegments();
      } else {
        updatedList = segments.map((s) => (s.id === result.segment.id ? result.segment : s));
        setSegments(updatedList);
      }

      if (advanceNext) {
        const curIdx = updatedList.findIndex((s) => s.id === activeSegment.id);
        const nextSeg =
          updatedList.slice(curIdx + 1).find((s) => s.status !== "confirmed") ||
          updatedList[curIdx + 1];
        if (nextSeg) {
          await activateSegment(nextSeg);
          return;
        }
      }
      const assist = await catApi.getSegmentAssistance(result.segment.id);
      setAssistance(assist);
    } catch (err) {
      if (err instanceof ApiClientError && err.status === 409) {
        const d = err.diagnostics;
        setConflict({
          segment_id: String(d.segment_id || activeSegment.id),
          based_on_revision_no: Number(d.based_on_revision_no ?? baseRev),
          current_revision_no: Number(d.current_revision_no ?? baseRev + 1),
          base_target_text: String(d.base_target_text ?? ""),
          current_target_text: String(d.current_target_text ?? ""),
          current_status: (d.current_status as SegmentStatus) || "translated",
          attempted_target_text: draftText,
        });
        setSaveState("conflict");
        setSaveErrorMessage(err.message);
      } else if (err instanceof ApiClientError && err.status === 422) {
        setSaveState("qa_blocked");
        setSaveErrorMessage(
          `${err.message}${err.recoveryHint ? ` (${err.recoveryHint})` : ""}`
        );
      } else {
        setSaveState("error");
        setSaveErrorMessage(err instanceof Error ? err.message : String(err));
      }
    }
  };

  const handleAcceptServerConflict = async () => {
    if (!conflict || !activeSegment) return;
    try {
      window.localStorage.removeItem(
        draftStorageKey(activeSegment.id, activeSegment.current_revision_no)
      );
    } catch {
      // Ignore
    }
    const items = await loadSegments();
    const fresh = items.find((s) => s.id === activeSegment.id);
    if (fresh) {
      await activateSegment(fresh);
    }
  };

  const confirmedPct =
    progress.total_segments > 0
      ? Math.round((progress.confirmed_segments / progress.total_segments) * 100)
      : 0;

  return (
    <div className="studio-shell">
      <div className="studio-toolbar">
        <div style={{ display: "flex", alignItems: "center", gap: "0.65rem" }}>
          <button type="button" className="btn btn-sm" onClick={onBackToProject}>
            ← Back to Project
          </button>
          <div>
            <strong>{documentSummary.filename}</strong>{" "}
            <span className="status-pill status-translated">v{documentSummary.version_number}</span>
            <span style={{ marginLeft: "0.5rem", fontSize: "0.78rem", color: "var(--text-muted)" }}>
              {project.source_locale} ({sourceDir.toUpperCase()}) → {project.target_locale} (
              {targetDir.toUpperCase()})
            </span>
          </div>
        </div>

        <div style={{ display: "flex", alignItems: "center", gap: "0.55rem", flexWrap: "wrap" }}>
          <input
            className="input"
            style={{ width: 185, padding: "0.28rem 0.5rem", fontSize: "0.8rem" }}
            placeholder="Search source or target…"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
          <select
            className="input"
            style={{ padding: "0.28rem 0.45rem", fontSize: "0.8rem" }}
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            aria-label="Filter by segment status"
          >
            <option value="all">All Statuses</option>
            <option value="untranslated">Untranslated</option>
            <option value="draft">Draft</option>
            <option value="translated">Translated</option>
            <option value="confirmed">Confirmed</option>
            <option value="reviewed">Reviewed</option>
          </select>
          <label style={{ display: "flex", alignItems: "center", gap: "0.25rem", fontSize: "0.79rem" }}>
            <input
              type="checkbox"
              checked={onlyQaIssues}
              onChange={(e) => setOnlyQaIssues(e.target.checked)}
            />
            QA Issues Only
          </label>

          <div style={{ display: "flex", alignItems: "center", gap: "0.45rem", marginLeft: "0.4rem" }}>
            <div className="progress-bar-track" title={`${confirmedPct}% confirmed`}>
              <div className="progress-bar-fill" style={{ width: `${confirmedPct}%` }} />
            </div>
            <span style={{ fontSize: "0.77rem", fontWeight: 600 }} data-testid="progress-counter">
              {progress.confirmed_segments}/{progress.total_segments} ({confirmedPct}%)
            </span>
          </div>
        </div>
      </div>

      <div className="studio-main">
        <SegmentGrid
          segments={segments}
          activeSegmentId={activeSegmentId}
          sourceDirection={sourceDir}
          targetDirection={targetDir}
          draftText={draftText}
          saveState={saveState}
          saveErrorMessage={saveErrorMessage}
          conflict={conflict}
          tmMatches={assistance?.tm_matches ?? []}
          onSelectSegment={(seg) => void activateSegment(seg)}
          onChangeDraft={handleChangeDraft}
          onSaveSegment={handleSaveSegment}
          onAcceptServerConflict={() => void handleAcceptServerConflict()}
        />

        <RightDock
          project={project}
          documentId={documentSummary.id}
          activeSegment={activeSegment}
          assistance={assistance}
          onApplyTextToActive={(text, append) => {
            if (append) {
              handleChangeDraft(draftText ? `${draftText} ${text}` : text);
            } else {
              handleChangeDraft(text);
            }
          }}
          onJumpToSegmentId={(segId) => {
            const target = segments.find((s) => s.id === segId);
            if (target) void activateSegment(target);
          }}
          onRefreshSegmentsAndQa={async () => {
            await loadSegments();
            if (activeSegmentId) {
              setAssistance(await catApi.getSegmentAssistance(activeSegmentId));
            }
          }}
        />
      </div>
    </div>
  );
};
