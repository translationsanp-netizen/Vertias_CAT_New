import React, { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  ClipboardCheck,
  ExternalLink,
  GitPullRequest,
  MessageSquare,
  RefreshCw,
  Search,
  ShieldAlert,
  X,
} from "lucide-react";
import { api } from "../api/client";
import { segmentsFor } from "../types/statusCounts";
import { useRouter } from "../router";
import { isOrgManagerRole } from "../types/cat";
import type { DocumentSummary, ReviewerQueueSummaryResponse, UserRole } from "../types/cat";
import { formatWorkflowLabel, workflowBadgeClass } from "./DashboardAndMyWork";

interface ReviewerWorkspaceViewProps {
  currentRole: UserRole;
}

const SCOPE_TABS: Array<{ key: string; label: string }> = [
  { key: "awaiting_review", label: "Awaiting Review" },
  { key: "assigned_to_me", label: "Assigned to Me" },
  { key: "has_pending_changes", label: "Pending Tracked Changes" },
  { key: "needs_attention", label: "QA / Comments Attention" },
  { key: "recently_reviewed", label: "Recently Reviewed" },
  { key: "all", label: "All Documents" },
];

export const ReviewerWorkspaceView: React.FC<ReviewerWorkspaceViewProps> = ({
  currentRole,
}) => {
  const { navigate } = useRouter();
  const [scope, setScope] = useState<string>("awaiting_review");
  const [search, setSearch] = useState<string>("");
  const [data, setData] = useState<ReviewerQueueSummaryResponse | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [errorBanner, setErrorBanner] = useState<string | null>(null);
  const [infoBanner, setInfoBanner] = useState<string | null>(null);

  // Quick Governance Decision Modal state
  const [decisionDoc, setDecisionDoc] = useState<DocumentSummary | null>(null);
  const [decisionType, setDecisionType] = useState<
    "approved" | "changes_requested" | "rejected"
  >("approved");
  const [decisionReason, setDecisionReason] = useState<string>("");
  const [markConfirmedReviewed, setMarkConfirmedReviewed] = useState<boolean>(true);
  const [decisionBusy, setDecisionBusy] = useState<boolean>(false);
  const [decisionError, setDecisionError] = useState<string | null>(null);

  const canReview =
    currentRole === "reviewer" || isOrgManagerRole(currentRole);

  const loadQueue = useCallback(async () => {
    setLoading(true);
    setErrorBanner(null);
    try {
      const res = await api.getReviewerQueue(scope, search);
      setData(res);
    } catch (err) {
      setErrorBanner(
        err instanceof Error ? err.message : "Failed to load Reviewer Workspace."
      );
    } finally {
      setLoading(false);
    }
  }, [scope, search]);

  useEffect(() => {
    void loadQueue();
  }, [loadQueue]);

  const handleSubmitDecision = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!decisionDoc) return;
    setDecisionBusy(true);
    setDecisionError(null);
    try {
      const res = await api.submitDocumentReviewDecision(decisionDoc.id, {
        decision: decisionType,
        reason: decisionReason.trim(),
        mark_confirmed_as_reviewed: markConfirmedReviewed,
      });
      setDecisionDoc(null);
      setDecisionReason("");
      setInfoBanner(
        `Recorded '${res.decision_record.decision.replace(/_/g, " ")}' on ${res.document.filename}.`
      );
      await loadQueue();
    } catch (err) {
      setDecisionError(
        err instanceof Error ? err.message : "Governance decision was rejected."
      );
    } finally {
      setDecisionBusy(false);
    }
  };

  const summary = data?.summary || {
    assigned_to_me_in_review: 0,
    awaiting_review_total: 0,
    documents_with_pending_changes: 0,
    documents_with_blocking_qa: 0,
    recently_reviewed: 0,
  };

  return (
    <div data-testid="reviewer-workspace-view">
      <div className="page-header">
        <div>
          <h1 className="page-title">Reviewer Workspace & Revision Governance</h1>
          <p className="page-subtitle">
            Inspect documents awaiting review, resolve AST-preserving tracked changes, verify QA & terminology compliance, and record audited sign-off decisions.
          </p>
        </div>
        <button type="button" className="btn btn-sm" onClick={() => void loadQueue()}>
          <RefreshCw size={13} /> Refresh Queue
        </button>
      </div>

      {infoBanner && (
        <div className="banner banner-success">
          <span>{infoBanner}</span>
          <button type="button" className="btn btn-xs" onClick={() => setInfoBanner(null)}>
            Dismiss
          </button>
        </div>
      )}

      {errorBanner && (
        <div className="banner banner-error">
          <span>{errorBanner}</span>
          <button type="button" className="btn btn-xs" onClick={() => setErrorBanner(null)}>
            Dismiss
          </button>
        </div>
      )}

      {/* KPI Summary Strip */}
      <div className="kpi-grid" style={{ marginBottom: 18 }}>
        <div className="kpi-card">
          <span className="kpi-label">Assigned to Me (In Review)</span>
          <div className="kpi-value">{summary.assigned_to_me_in_review}</div>
        </div>
        <div className="kpi-card">
          <span className="kpi-label">Awaiting Review Total</span>
          <div className="kpi-value">{summary.awaiting_review_total}</div>
        </div>
        <div className="kpi-card">
          <span className="kpi-label">Docs w/ Pending Changes</span>
          <div className="kpi-value">{summary.documents_with_pending_changes}</div>
        </div>
        <div className="kpi-card">
          <span className="kpi-label">Docs w/ Blocking QA</span>
          <div className="kpi-value">{summary.documents_with_blocking_qa}</div>
        </div>
      </div>

      {/* Scope Tabs & Search Filter */}
      <div className="card">
        <div
          className="card-header"
          style={{ flexWrap: "wrap", gap: 10, justifyContent: "space-between" }}
        >
          <div style={{ display: "flex", gap: 4, flexWrap: "wrap" }} role="tablist">
            {SCOPE_TABS.map((t) => (
              <button
                key={t.key}
                type="button"
                role="tab"
                aria-selected={scope === t.key}
                data-testid={`review-scope-${t.key}`}
                className={`btn btn-xs ${scope === t.key ? "btn-primary" : ""}`}
                onClick={() => setScope(t.key)}
              >
                {t.label}
              </button>
            ))}
          </div>

          <div style={{ position: "relative", width: 250 }}>
            <Search
              size={13}
              style={{ position: "absolute", left: 9, top: 9, color: "var(--text-muted)" }}
            />
            <input
              aria-label="Search review queue"
              className="input"
              style={{ height: 30, paddingLeft: 28, fontSize: 12.5 }}
              placeholder="Filter filename or project…"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
          </div>
        </div>

        <div className="card-body" style={{ padding: 0 }}>
          {loading ? (
            <div style={{ padding: 28, textAlign: "center", color: "var(--text-secondary)" }}>
              Loading review queue…
            </div>
          ) : !data || data.items.length === 0 ? (
            <div style={{ padding: 28, textAlign: "center", color: "var(--text-secondary)" }}>
              No documents match the selected review filter.
            </div>
          ) : (
            <table className="data-table">
              <thead>
                <tr>
                  <th>Document & Project</th>
                  <th>Workflow & Team</th>
                  <th>Progress</th>
                  <th>Tracked Changes / QA / Comments</th>
                  <th>Latest Decision</th>
                  <th style={{ textAlign: "right" }}>Reviewer Actions</th>
                </tr>
              </thead>
              <tbody>
                {data.items.map((doc) => {
                  const pendingTc = doc.pending_tracked_changes_count ?? 0;
                  const acceptedTc = doc.accepted_tracked_changes_count ?? 0;
                  const rejectedTc = doc.rejected_tracked_changes_count ?? 0;
                  const reviewedSegs = segmentsFor(doc.status_counts, "reviewed");
                  const latestDec = doc.latest_review_decision;
                  const baseEditorUrl = `/projects/${doc.project_id}/documents/${doc.id}/editor`;

                  return (
                    <tr key={doc.id} data-testid={`review-doc-row-${doc.id}`}>
                      <td>
                        <div style={{ fontWeight: 600 }}>
                          {doc.filename}{" "}
                          <span className="badge" style={{ fontSize: 10 }}>
                            v{doc.version_number}
                          </span>
                        </div>
                        <div style={{ fontSize: 11.5, color: "var(--text-secondary)", marginTop: 2 }}>
                          {doc.project_name || "Project"} · {doc.source_locale} → {doc.target_locale}
                          {doc.target_rtl ? " (RTL)" : ""}
                        </div>
                      </td>

                      <td>
                        <span className={workflowBadgeClass(doc.workflow_status)}>
                          {formatWorkflowLabel(doc.workflow_status)}
                        </span>
                        <div style={{ fontSize: 11, color: "var(--text-secondary)", marginTop: 4 }}>
                          Translator: {doc.assigned_translator_name || "Unassigned"}
                          <br />
                          Reviewer: {doc.assigned_reviewer_name || "Unassigned"}
                        </div>
                      </td>

                      <td>
                        <div style={{ fontSize: 12, fontWeight: 600 }}>
                          {doc.completion_pct}% ({doc.confirmed_words}/{doc.total_words}w)
                        </div>
                        <div style={{ fontSize: 11, color: "var(--text-secondary)", marginTop: 2 }}>
                          {reviewedSegs}/{doc.total_segments} segments reviewed
                        </div>
                      </td>

                      <td>
                        <div style={{ display: "flex", gap: 4, flexWrap: "wrap" }}>
                          {pendingTc > 0 ? (
                            <button
                              type="button"
                              className="btn btn-xs"
                              style={{ height: 21, fontSize: 10.5 }}
                              onClick={() => navigate(`${baseEditorUrl}?review=1&tc=pending`)}
                              title="Open editor filtered to pending tracked changes"
                            >
                              <GitPullRequest size={10} /> {pendingTc} pending
                            </button>
                          ) : (
                            <span className="badge" style={{ fontSize: 10 }}>
                              0 pending ({acceptedTc} acc / {rejectedTc} rej)
                            </span>
                          )}

                          {doc.open_qa_errors > 0 && (
                            <button
                              type="button"
                              className="btn btn-xs"
                              style={{ height: 21, fontSize: 10.5, color: "var(--danger)" }}
                              onClick={() => navigate(`${baseEditorUrl}?review=1&qa=errors`)}
                            >
                              <ShieldAlert size={10} /> {doc.open_qa_errors} QA err
                            </button>
                          )}

                          {doc.open_qa_warnings > 0 && (
                            <button
                              type="button"
                              className="btn btn-xs"
                              style={{ height: 21, fontSize: 10.5 }}
                              onClick={() => navigate(`${baseEditorUrl}?review=1&qa=warnings`)}
                            >
                              <AlertTriangle size={10} /> {doc.open_qa_warnings} warn
                            </button>
                          )}

                          {doc.open_comments_count > 0 && (
                            <button
                              type="button"
                              className="btn btn-xs"
                              style={{ height: 21, fontSize: 10.5 }}
                              onClick={() => navigate(`${baseEditorUrl}?review=1&comments=1`)}
                            >
                              <MessageSquare size={10} /> {doc.open_comments_count} open
                            </button>
                          )}
                        </div>
                      </td>

                      <td>
                        {latestDec ? (
                          <div>
                            <span
                              className={`badge ${
                                latestDec.decision === "approved"
                                  ? "badge-success"
                                  : latestDec.decision === "changes_requested" ||
                                      latestDec.decision === "returned_for_revision"
                                    ? "badge-warning"
                                    : "badge-danger"
                              }`}
                            >
                              {latestDec.decision.replace(/_/g, " ")}
                            </span>
                            <div
                              style={{ fontSize: 10.5, color: "var(--text-secondary)", marginTop: 2 }}
                              title={latestDec.reason || ""}
                            >
                              by {latestDec.reviewer_name}
                              {latestDec.reason ? ` — ${latestDec.reason.slice(0, 48)}` : ""}
                            </div>
                          </div>
                        ) : (
                          <span style={{ fontSize: 11.5, color: "var(--text-muted)" }}>
                            Awaiting sign-off
                          </span>
                        )}
                      </td>

                      <td style={{ textAlign: "right" }}>
                        <div style={{ display: "inline-flex", gap: 6, justifyContent: "flex-end" }}>
                          <button
                            type="button"
                            data-testid={`open-review-editor-${doc.id}`}
                            className="btn btn-primary btn-xs"
                            onClick={() => navigate(`${baseEditorUrl}?review=1`)}
                          >
                            <ExternalLink size={11} /> Review in Editor
                          </button>
                          {canReview && (
                            <button
                              type="button"
                              data-testid={`quick-signoff-${doc.id}`}
                              className="btn btn-secondary btn-xs"
                              onClick={() => {
                                setDecisionDoc(doc);
                                setDecisionError(null);
                                setDecisionType("approved");
                                setDecisionReason("");
                              }}
                            >
                              <ClipboardCheck size={11} /> Sign-Off
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
        </div>
      </div>

      {/* Inline Governance Sign-Off Modal */}
      {decisionDoc && (
        <div className="modal-backdrop" onClick={() => setDecisionDoc(null)}>
          <div
            className="modal-dialog"
            data-testid="workspace-signoff-modal"
            style={{ maxWidth: 560 }}
            onClick={(e) => e.stopPropagation()}
          >
            <div className="card-header">
              <h2 className="card-title">
                Governance Decision — {decisionDoc.filename}
              </h2>
              <button type="button" className="btn btn-xs" onClick={() => setDecisionDoc(null)}>
                <X size={14} />
              </button>
            </div>
            <div className="card-body">
              {decisionError && (
                <div className="banner banner-error">
                  <span>{decisionError}</span>
                </div>
              )}

              <form onSubmit={handleSubmitDecision}>
                <div style={{ marginBottom: 10 }}>
                  <label style={{ display: "block", fontSize: 12, fontWeight: 600, marginBottom: 4 }}>
                    Decision
                  </label>
                  <select
                    aria-label="Workspace review decision"
                    className="select"
                    value={decisionType}
                    onChange={(e) =>
                      setDecisionType(
                        e.target.value as "approved" | "changes_requested" | "rejected"
                      )
                    }
                  >
                    <option value="approved">Approve Document</option>
                    <option value="changes_requested">Return to Translation for Revision</option>
                    <option value="rejected">Reject Document</option>
                  </select>
                </div>

                {decisionType === "approved" && (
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
                    Mark all confirmed segments as Reviewed
                  </label>
                )}

                <div style={{ marginBottom: 12 }}>
                  <label style={{ display: "block", fontSize: 12, fontWeight: 600, marginBottom: 4 }}>
                    {decisionType === "approved"
                      ? "Reviewer Sign-Off Note (Optional)"
                      : "Revision / Rejection Reason (Required)"}
                  </label>
                  <textarea
                    aria-label="Workspace review reason"
                    className="textarea"
                    rows={3}
                    placeholder="Provide clear instructions or sign-off notes…"
                    value={decisionReason}
                    onChange={(e) => setDecisionReason(e.target.value)}
                    required={decisionType !== "approved"}
                  />
                </div>

                <div style={{ display: "flex", justifyContent: "flex-end", gap: 8 }}>
                  <button type="button" className="btn" onClick={() => setDecisionDoc(null)}>
                    Cancel
                  </button>
                  <button type="submit" className="btn btn-primary" disabled={decisionBusy}>
                    <CheckCircle2 size={13} />{" "}
                    {decisionBusy ? "Submitting…" : "Record Decision"}
                  </button>
                </div>
              </form>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
