import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertCircle,
  AlertTriangle,
  BarChart3,
  CheckCircle2,
  Clock,
  Download,
  FileCheck2,
  FileSpreadsheet,
  FileText,
  GitBranch,
  History,
  Lock,
  MinusCircle,
  Package,
  Paperclip,
  Plus,
  RefreshCw,
  RotateCcw,
  Search,
  Send,
  ShieldCheck,
  ShieldQuestion,
  X,
} from "lucide-react";
import { api } from "../api/client";
import { isOrgManagerRole } from "../types/cat";
import { segmentsForAny } from "../types/statusCounts";
import type {
  ClientHandoverListResponse,
  DeliveryAttestationBlock,
  DeliveryAttestationStatus,
  ClientHandoverPackageDto,
  DeliveryEvidenceBlock,
  DeliveryEvidenceCheck,
  DeliveryEvidenceResponse,
  DeliveryOperationsReportResponse,
  DeliveryPackageDto,
  DeliveryPackageStatus,
  DocumentLifecycleResponse,
  DocumentSummary,
  EvidenceStatus,
  ProjectClientAccessResponse,
  ProjectDetail,
  ProjectSummary,
  UserRole,
} from "../types/cat";

export function formatDeliveryStatusLabel(status: DeliveryPackageStatus | string): string {
  switch (status) {
    case "prepared":
      return "Prepared";
    case "ready":
      return "Ready for Handover";
    case "delivered":
      return "Delivered";
    case "acknowledged":
      return "Acknowledged";
    case "revised":
      return "Revised (Superseded)";
    default:
      return status;
  }
}

export function deliveryStatusBadgeClass(status: DeliveryPackageStatus | string): string {
  switch (status) {
    case "acknowledged":
      return "badge badge-success";
    case "delivered":
      return "badge badge-blue";
    case "ready":
      return "badge badge-warning";
    case "revised":
      return "badge";
    case "prepared":
    default:
      return "badge";
  }
}

export function formatLifecycleStageLabel(stage: string): string {
  switch (stage) {
    case "uploaded":
      return "Uploaded";
    case "in_translation":
      return "In Translation";
    case "translation_complete":
      return "Translation Complete";
    case "in_review":
      return "In Review";
    case "review_complete":
      return "Review Complete";
    case "approved":
      return "Approved";
    case "delivered":
      return "Delivered";
    case "acknowledged":
      return "Client Acknowledged";
    case "revision":
      return "Controlled Revision";
    case "superseded":
      return "Superseded Version";
    default:
      return stage;
  }
}

function formatBytes(bytes: number): string {
  if (!bytes || bytes <= 0) return "0 B";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function formatShortDateTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString(undefined, {
    year: "numeric",
    month: "short",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

/* ═══════════════════════════════════════════════════════════════════════════
   DOCUMENT LIFECYCLE & CONTROLLED REVISION MODAL
   Upload -> Translation -> Review -> Approval -> Delivery -> Acknowledgement -> Revision
   ═══════════════════════════════════════════════════════════════════════════ */

export const DocumentLifecycleModal: React.FC<{
  documentId: string;
  currentRole: UserRole;
  onClose: () => void;
  onChanged?: () => void;
}> = ({ documentId, currentRole, onClose, onChanged }) => {
  const [data, setData] = useState<DocumentLifecycleResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [reopenReason, setReopenReason] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const res = await api.getDocumentLifecycle(documentId);
      setData(res);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to load document lifecycle.");
    } finally {
      setLoading(false);
    }
  }, [documentId]);

  useEffect(() => {
    void load();
  }, [load]);

  const canGovernLifecycle =
    isOrgManagerRole(currentRole) || currentRole === "reviewer";

  const handleReopenRevision = async (e: React.FormEvent) => {
    e.preventDefault();
    if (reopenReason.trim().length < 3) {
      setError("Please enter a clear revision reason (at least 3 characters).");
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      const updated = await api.reopenDocumentRevision(documentId, reopenReason.trim());
      setData(updated);
      setReopenReason("");
      onChanged?.();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to reopen document for revision.");
    } finally {
      setSubmitting(false);
    }
  };

  const doc = data?.document;
  const lc = doc?.lifecycle;

  const steps = [
    { key: "upload", label: "Upload", done: Boolean(doc) },
    { key: "translation", label: "Translation", done: Boolean(lc?.translation_completed || lc?.is_approved) },
    { key: "review", label: "Review", done: Boolean(lc?.review_completed || lc?.is_approved) },
    { key: "approval", label: "Approval", done: Boolean(lc?.is_approved && data?.approval_is_current) },
    { key: "delivery", label: "Delivery", done: Boolean(lc?.is_delivered) },
    { key: "acknowledgement", label: "Acknowledgement", done: Boolean(lc?.is_acknowledged) },
  ];

  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label="Document Lifecycle & Delivery Lineage"
    >
      <div className="modal-panel" style={{ maxWidth: 860, width: "95vw", maxHeight: "90vh", overflowY: "auto" }}>
        <div className="modal-header">
          <div>
            <h3 className="modal-title" style={{ display: "flex", alignItems: "center", gap: 8 }}>
              <GitBranch size={17} /> Document Lifecycle &amp; Delivery Lineage
            </h3>
            {doc && (
              <div style={{ fontSize: 12, color: "var(--text-secondary)", marginTop: 2 }}>
                <strong>{doc.filename}</strong> · v{doc.version_number} · {doc.source_locale} →{" "}
                {doc.target_locale}
              </div>
            )}
          </div>
          <button type="button" className="btn btn-xs" onClick={onClose} aria-label="Close lifecycle modal">
            <X size={14} />
          </button>
        </div>

        <div className="modal-body" style={{ display: "flex", flexDirection: "column", gap: 16 }}>
          {error && (
            <div className="banner banner-error">
              <AlertCircle size={15} />
              <div>{error}</div>
            </div>
          )}

          {loading || !data || !doc ? (
            <div style={{ padding: 24, color: "var(--text-secondary)" }}>
              Loading document lifecycle and revision lineage…
            </div>
          ) : (
            <>
              {/* Coherent Stage Stepper */}
              <div
                style={{
                  display: "grid",
                  gridTemplateColumns: "repeat(auto-fit, minmax(115px, 1fr))",
                  gap: 8,
                  padding: 12,
                  background: "var(--surface-subtle, #f8fafc)",
                  border: "1px solid var(--border-color)",
                  borderRadius: 8,
                }}
              >
                {steps.map((st, idx) => (
                  <div
                    key={st.key}
                    style={{
                      padding: "8px 10px",
                      borderRadius: 6,
                      background: st.done ? "rgba(16, 185, 129, 0.08)" : "#ffffff",
                      border: `1px solid ${st.done ? "rgba(16, 185, 129, 0.35)" : "var(--border-color)"}`,
                    }}
                  >
                    <div style={{ fontSize: 10.5, color: "var(--text-muted)", fontWeight: 600 }}>
                      STEP {idx + 1}
                    </div>
                    <div
                      style={{
                        fontSize: 12.5,
                        fontWeight: 600,
                        display: "flex",
                        alignItems: "center",
                        gap: 5,
                        marginTop: 2,
                      }}
                    >
                      {st.done ? (
                        <CheckCircle2 size={13} style={{ color: "#059669" }} />
                      ) : (
                        <Clock size={13} style={{ color: "var(--text-muted)" }} />
                      )}
                      {st.label}
                    </div>
                  </div>
                ))}
              </div>

              {/* Distinct Lifecycle Completion vs Approval vs Delivery Badges */}
              <div style={{ display: "flex", flexWrap: "wrap", gap: 8, alignItems: "center" }}>
                <span className="badge badge-blue">
                  Current Stage: {formatLifecycleStageLabel(lc?.stage || doc.workflow_status)}
                </span>
                <span className={lc?.translation_completed ? "badge badge-success" : "badge"}>
                  Translation: {lc?.translation_completed ? "Completed" : `${doc.completion_pct}%`}
                </span>
                <span className={lc?.review_completed ? "badge badge-success" : "badge"}>
                  Review:{" "}
                  {lc?.review_completed
                    ? "Completed"
                    : `${
                        doc.total_segments > 0
                          ? Math.round(
                              (segmentsForAny(doc.status_counts, ["reviewed", "locked"]) /
                                doc.total_segments) *
                                100
                            )
                          : 0
                      }%`}
                </span>
                <span className={data.approval_is_current ? "badge badge-success" : "badge badge-warning"}>
                  Approval:{" "}
                  {data.approval_is_current
                    ? `Signed Off (Rev r${doc.approved_revision_no || 1})`
                    : "Awaiting Sign-Off"}
                </span>
                <span className={lc?.is_delivered ? "badge badge-blue" : "badge"}>
                  Delivered:{" "}
                  {lc?.is_delivered ? `Rev r${doc.delivered_revision_no || 1}` : "Not Yet Delivered"}
                </span>
                {lc?.in_revision_cycle && (
                  <span className="badge badge-warning">Post-Delivery Revision Cycle Active</span>
                )}
                <span style={{ fontSize: 11.5, color: "var(--text-secondary)", marginLeft: "auto" }}>
                  Content Digest: <code>{data.current_content_sha256.slice(0, 14)}</code>
                </span>
              </div>

              {/* Controlled Reopen for Revision Action */}
              {canGovernLifecycle &&
                (doc.workflow_status === "approved" ||
                  doc.workflow_status === "delivered" ||
                  doc.workflow_status === "acknowledged") && (
                  <form
                    onSubmit={handleReopenRevision}
                    style={{
                      padding: 12,
                      borderRadius: 8,
                      border: "1px solid var(--border-color)",
                      background: "#fffbeb",
                      display: "flex",
                      flexDirection: "column",
                      gap: 8,
                    }}
                  >
                    <div style={{ fontWeight: 600, fontSize: 12.5, display: "flex", alignItems: "center", gap: 6 }}>
                      <RotateCcw size={14} /> Initiate Controlled Revision Cycle
                    </div>
                    <div style={{ fontSize: 12, color: "var(--text-secondary)" }}>
                      Delivered and approved documents are protected from accidental edits. Reopening returns the
                      document to <code>in_translation</code> and requires review and formal re-approval before
                      re-delivery.
                    </div>
                    <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                      <input
                        className="input"
                        style={{ flex: 1, minWidth: 240 }}
                        placeholder="Enter client feedback or revision reason (required)…"
                        aria-label="Controlled revision reason"
                        value={reopenReason}
                        onChange={(e) => setReopenReason(e.target.value)}
                      />
                      <button type="submit" className="btn btn-secondary btn-sm" disabled={submitting}>
                        <RotateCcw size={13} />{" "}
                        {submitting ? "Reopening…" : "Reopen for Controlled Revision"}
                      </button>
                    </div>
                  </form>
                )}

              {/* Packaged Delivery Appearances */}
              <div>
                <h4 style={{ fontSize: 13, fontWeight: 600, marginBottom: 6 }}>
                  Exact Revision-to-Delivery Traceability ({data.deliveries.length})
                </h4>
                {data.deliveries.length === 0 ? (
                  <div style={{ fontSize: 12.5, color: "var(--text-secondary)" }}>
                    This document has not been included in a client delivery package yet.
                  </div>
                ) : (
                  <div className="data-table-wrap">
                    <table className="data-table">
                      <thead>
                        <tr>
                          <th>Delivery Ref</th>
                          <th>Status</th>
                          <th>Packaged Revision</th>
                          <th>Deliverable Checksum</th>
                          <th>Delivered</th>
                          <th>Acknowledged</th>
                        </tr>
                      </thead>
                      <tbody>
                        {data.deliveries.map((dlv) => (
                          <tr key={`${dlv.package_id}-${dlv.version_number}`}>
                            <td style={{ fontWeight: 600 }}>
                              {dlv.delivery_ref} (R{dlv.revision_number})
                            </td>
                            <td>
                              <span className={deliveryStatusBadgeClass(dlv.package_status)}>
                                {formatDeliveryStatusLabel(dlv.package_status)}
                              </span>
                            </td>
                            <td>
                              v{dlv.version_number} · Approved Rev <strong>r{dlv.approved_revision_no}</strong>
                            </td>
                            <td>
                              <code>{dlv.sha256.slice(0, 12)}</code>
                            </td>
                            <td>{formatShortDateTime(dlv.delivered_at)}</td>
                            <td>
                              {dlv.acknowledged_at
                                ? `${formatShortDateTime(dlv.acknowledged_at)} (${dlv.acknowledged_by_name || "Client"})`
                                : "—"}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>

              {/* File Version Lineage & Approval History */}
              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}>
                <div className="card">
                  <div className="card-header">
                    <h4 className="card-title" style={{ fontSize: 12.5 }}>
                      Source Version Chain ({data.versions.length})
                    </h4>
                  </div>
                  <div className="card-body" style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                    {data.versions.map((v) => (
                      <div
                        key={v.source_file_version_id}
                        style={{
                          fontSize: 12,
                          display: "flex",
                          justifyContent: "space-between",
                          paddingBottom: 6,
                          borderBottom: "1px solid var(--border-color)",
                        }}
                      >
                        <div>
                          <strong>v{v.version_number}</strong> ·{" "}
                          <span className={v.state === "ready" ? "badge badge-success" : "badge"}>
                            {v.state}
                          </span>{" "}
                          · {v.workflow_status}
                        </div>
                        <div style={{ color: "var(--text-secondary)" }}>
                          Rev r{v.approved_revision_no} · Deliv r{v.delivered_revision_no}
                        </div>
                      </div>
                    ))}
                  </div>
                </div>

                <div className="card">
                  <div className="card-header">
                    <h4 className="card-title" style={{ fontSize: 12.5 }}>
                      Review &amp; Approval Ledger ({data.approval_history.length})
                    </h4>
                  </div>
                  <div
                    className="card-body"
                    style={{ display: "flex", flexDirection: "column", gap: 6, maxHeight: 180, overflowY: "auto" }}
                  >
                    {data.approval_history.length === 0 ? (
                      <span style={{ fontSize: 12, color: "var(--text-secondary)" }}>
                        No review decisions recorded yet.
                      </span>
                    ) : (
                      data.approval_history.map((dec) => (
                        <div
                          key={dec.id}
                          style={{
                            fontSize: 12,
                            paddingBottom: 6,
                            borderBottom: "1px solid var(--border-color)",
                          }}
                        >
                          <div style={{ display: "flex", justifyContent: "space-between" }}>
                            <strong>
                              {dec.decision}
                              {dec.approved_revision_no > 0 ? ` (Rev r${dec.approved_revision_no})` : ""}
                            </strong>
                            <span style={{ color: "var(--text-muted)" }}>
                              {formatShortDateTime(dec.created_at)}
                            </span>
                          </div>
                          <div style={{ color: "var(--text-secondary)" }}>
                            By {dec.reviewer_name}
                            {dec.reason ? ` — ${dec.reason}` : ""}
                          </div>
                        </div>
                      ))
                    )}
                  </div>
                </div>
              </div>

              {/* Immutable Lifecycle Events */}
              {data.lifecycle_events.length > 0 && (
                <div>
                  <h4 style={{ fontSize: 13, fontWeight: 600, marginBottom: 6 }}>
                    Immutable Lifecycle Audit Trail
                  </h4>
                  <div
                    style={{
                      display: "flex",
                      flexDirection: "column",
                      gap: 6,
                      maxHeight: 180,
                      overflowY: "auto",
                      padding: 10,
                      borderRadius: 6,
                      border: "1px solid var(--border-color)",
                    }}
                  >
                    {data.lifecycle_events.map((ev) => (
                      <div key={ev.id} style={{ fontSize: 12, display: "flex", justifyContent: "space-between", gap: 12 }}>
                        <div>
                          <strong>{ev.actor_name || "System"}</strong>: {ev.summary}
                        </div>
                        <span style={{ color: "var(--text-muted)", whiteSpace: "nowrap" }}>
                          {formatShortDateTime(ev.created_at)}
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
};

/* ═══════════════════════════════════════════════════════════════════════════
   CREATE SINGLE OR BULK DELIVERY PACKAGE MODAL
   ═══════════════════════════════════════════════════════════════════════════ */

export const CreateDeliveryPackageModal: React.FC<{
  initialProjectId?: string;
  projects?: ProjectSummary[];
  supersedesPackage?: DeliveryPackageDto | null;
  onClose: () => void;
  onCreated: (pkg: DeliveryPackageDto) => void;
}> = ({ initialProjectId, projects = [], supersedesPackage = null, onClose, onCreated }) => {
  const [selectedProjectId, setSelectedProjectId] = useState(
    supersedesPackage?.project_id || initialProjectId || projects[0]?.id || ""
  );
  const [projectDetail, setProjectDetail] = useState<ProjectDetail | null>(null);
  const [clientAccess, setClientAccess] = useState<ProjectClientAccessResponse | null>(null);
  const [selectedDocIds, setSelectedDocIds] = useState<string[]>([]);
  const [title, setTitle] = useState(
    supersedesPackage ? `${supersedesPackage.title} (Revised)` : ""
  );
  const [recipientUserId, setRecipientUserId] = useState(
    supersedesPackage?.recipient.user_id || ""
  );
  const [recipientName, setRecipientName] = useState(supersedesPackage?.recipient.name || "");
  const [recipientEmail, setRecipientEmail] = useState(supersedesPackage?.recipient.email || "");
  const [recipientOrg, setRecipientOrg] = useState(
    supersedesPackage?.recipient.organisation || ""
  );
  const [deliveryNotes, setDeliveryNotes] = useState(supersedesPackage?.delivery_notes || "");
  const [internalNotes, setInternalNotes] = useState("");
  const [includeXliff, setIncludeXliff] = useState(Boolean(supersedesPackage?.include_xliff));
  const [autoMarkReady, setAutoMarkReady] = useState(false);
  const [revisionReason, setRevisionReason] = useState("");
  const [loadingProject, setLoadingProject] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!selectedProjectId) return;
    let cancelled = false;
    setLoadingProject(true);
    Promise.all([
      api.getProject(selectedProjectId),
      api.getProjectClientAccess(selectedProjectId).catch(() => null),
    ])
      .then(([detail, access]) => {
        if (cancelled) return;
        setProjectDetail(detail);
        setClientAccess(access);
        if (!supersedesPackage && !recipientOrg && detail.client_name) {
          setRecipientOrg(detail.client_name);
        }
        const approvedIds = detail.documents
          .filter(
            (d) =>
              d.version_state === "ready" &&
              (d.workflow_status === "approved" ||
                d.workflow_status === "delivered" ||
                d.workflow_status === "acknowledged") &&
              d.open_qa_errors === 0 &&
              (d.pending_tracked_changes_count ?? 0) === 0
          )
          .map((d) => d.id);
        setSelectedDocIds(approvedIds);
      })
      .catch((err) => {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : "Could not load project documents.");
        }
      })
      .finally(() => {
        if (!cancelled) setLoadingProject(false);
      });
    return () => {
      cancelled = true;
    };
  }, [selectedProjectId, supersedesPackage]);

  const allDocs: DocumentSummary[] = projectDetail?.documents || [];
  const eligibleDocs = allDocs.filter(
    (d) =>
      d.version_state === "ready" &&
      (d.workflow_status === "approved" ||
        d.workflow_status === "delivered" ||
        d.workflow_status === "acknowledged") &&
      d.open_qa_errors === 0 &&
      (d.pending_tracked_changes_count ?? 0) === 0
  );
  const ineligibleDocs = allDocs.filter((d) => !eligibleDocs.some((ed) => ed.id === d.id));

  const toggleDoc = (docId: string) => {
    setSelectedDocIds((prev) =>
      prev.includes(docId) ? prev.filter((id) => id !== docId) : [...prev, docId]
    );
  };

  const handleRecipientAccountChange = (uid: string) => {
    setRecipientUserId(uid);
    const found = clientAccess?.available_client_users.find((u) => u.id === uid);
    if (found) {
      setRecipientName(found.display_name);
      setRecipientEmail(found.email);
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedProjectId) {
      setError("Please select a project.");
      return;
    }
    if (selectedDocIds.length === 0) {
      setError("Select at least one approved document to assemble a delivery package.");
      return;
    }
    if (supersedesPackage && revisionReason.trim().length < 3) {
      setError("Enter a clear revision reason (at least 3 characters) for controlled re-delivery.");
      return;
    }

    setSubmitting(true);
    setError(null);
    try {
      const created = await api.createDeliveryPackage(selectedProjectId, {
        document_ids: selectedDocIds,
        title: title.trim(),
        recipient_user_id: recipientUserId || null,
        recipient_name: recipientName.trim(),
        recipient_email: recipientEmail.trim(),
        recipient_organisation: recipientOrg.trim(),
        delivery_notes: deliveryNotes.trim(),
        internal_notes: internalNotes.trim(),
        include_xliff: includeXliff,
        supersedes_package_id: supersedesPackage?.id || null,
        revision_reason: revisionReason.trim(),
        auto_mark_ready: autoMarkReady,
      });
      onCreated(created);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Delivery package creation failed.");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label={supersedesPackage ? "Prepare Controlled Re-Delivery" : "Prepare Delivery Package"}
    >
      <div className="modal-panel" style={{ maxWidth: 740, width: "95vw", maxHeight: "90vh", overflowY: "auto" }}>
        <div className="modal-header">
          <div>
            <h3 className="modal-title" style={{ display: "flex", alignItems: "center", gap: 8 }}>
              <Package size={17} />{" "}
              {supersedesPackage
                ? `Controlled Re-Delivery (Superseding ${supersedesPackage.delivery_ref})`
                : "Prepare Verified Delivery Package"}
            </h3>
            <div style={{ fontSize: 12, color: "var(--text-secondary)", marginTop: 2 }}>
              Assembles SHA-256 verified deliverables and a structured manifest exclusively from approved revisions.
            </div>
          </div>
          <button type="button" className="btn btn-xs" onClick={onClose} aria-label="Close package modal">
            <X size={14} />
          </button>
        </div>

        <form className="modal-body" onSubmit={handleSubmit} style={{ display: "flex", flexDirection: "column", gap: 14 }}>
          {error && (
            <div className="banner banner-error">
              <AlertCircle size={15} />
              <div>{error}</div>
            </div>
          )}

          {!initialProjectId && !supersedesPackage && projects.length > 0 && (
            <div>
              <label className="field-label" htmlFor="dlv-project-select">
                Project
              </label>
              <select
                id="dlv-project-select"
                className="select"
                value={selectedProjectId}
                onChange={(e) => setSelectedProjectId(e.target.value)}
              >
                {projects.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name} ({p.source_locale} → {p.target_locale})
                  </option>
                ))}
              </select>
            </div>
          )}

          {supersedesPackage && (
            <div>
              <label className="field-label" htmlFor="dlv-revision-reason">
                Controlled Revision Reason (Required)
              </label>
              <input
                id="dlv-revision-reason"
                className="input"
                placeholder="Explain what was updated and re-approved since the previous delivery…"
                value={revisionReason}
                onChange={(e) => setRevisionReason(e.target.value)}
                required
              />
            </div>
          )}

          <div>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 6 }}>
              <label className="field-label" style={{ marginBottom: 0 }}>
                Approved Project Documents ({selectedDocIds.length} of {eligibleDocs.length} selected)
              </label>
              {eligibleDocs.length > 1 && (
                <button
                  type="button"
                  className="btn btn-xs"
                  onClick={() =>
                    setSelectedDocIds(
                      selectedDocIds.length === eligibleDocs.length
                        ? []
                        : eligibleDocs.map((d) => d.id)
                    )
                  }
                >
                  {selectedDocIds.length === eligibleDocs.length ? "Clear Selection" : "Select All Approved"}
                </button>
              )}
            </div>

            {loadingProject ? (
              <div style={{ fontSize: 12.5, color: "var(--text-secondary)", padding: 10 }}>
                Inspecting document approval watermarks…
              </div>
            ) : eligibleDocs.length === 0 ? (
              <div className="banner banner-info">
                <div>
                  No approved documents are currently eligible for packaging in this project. Complete review and
                  record formal document approval first.
                </div>
              </div>
            ) : (
              <div
                style={{
                  border: "1px solid var(--border-color)",
                  borderRadius: 6,
                  maxHeight: 180,
                  overflowY: "auto",
                }}
              >
                {eligibleDocs.map((doc) => (
                  <label
                    key={doc.id}
                    style={{
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "space-between",
                      gap: 10,
                      padding: "8px 12px",
                      borderBottom: "1px solid var(--border-color)",
                      cursor: "pointer",
                      fontSize: 12.5,
                    }}
                  >
                    <span style={{ display: "flex", alignItems: "center", gap: 8 }}>
                      <input
                        type="checkbox"
                        checked={selectedDocIds.includes(doc.id)}
                        onChange={() => toggleDoc(doc.id)}
                      />
                      <strong>{doc.filename}</strong>
                      <span className="badge badge-success">
                        v{doc.version_number} · Approved Rev r{doc.approved_revision_no || 1}
                      </span>
                    </span>
                    <span style={{ color: "var(--text-secondary)", fontSize: 11.5 }}>
                      {doc.total_words.toLocaleString()} words
                    </span>
                  </label>
                ))}
              </div>
            )}

            {ineligibleDocs.length > 0 && (
              <div style={{ marginTop: 8, fontSize: 11.5, color: "var(--text-secondary)" }}>
                <strong>Excluded unapproved documents ({ineligibleDocs.length}):</strong>{" "}
                {ineligibleDocs
                  .map((d) => `${d.filename} (${d.workflow_status.replace(/_/g, " ")})`)
                  .join(", ")}
              </div>
            )}
          </div>

          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 10 }}>
            <div>
              <label className="field-label" htmlFor="dlv-title">
                Delivery Package Title
              </label>
              <input
                id="dlv-title"
                className="input"
                placeholder="Optional custom handover title…"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
              />
            </div>
            <div>
              <label className="field-label" htmlFor="dlv-recipient-account">
                Client Portal Recipient Account
              </label>
              <select
                id="dlv-recipient-account"
                className="select"
                value={recipientUserId}
                onChange={(e) => handleRecipientAccountChange(e.target.value)}
              >
                <option value="">External / Unbound Recipient</option>
                {(clientAccess?.available_client_users || []).map((cu) => (
                  <option key={cu.id} value={cu.id}>
                    {cu.display_name} ({cu.email})
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1fr", gap: 10 }}>
            <div>
              <label className="field-label" htmlFor="dlv-recip-name">
                Recipient Name
              </label>
              <input
                id="dlv-recip-name"
                className="input"
                value={recipientName}
                onChange={(e) => setRecipientName(e.target.value)}
                placeholder="e.g. Nadia Wardak"
              />
            </div>
            <div>
              <label className="field-label" htmlFor="dlv-recip-email">
                Recipient Email
              </label>
              <input
                id="dlv-recip-email"
                className="input"
                type="email"
                value={recipientEmail}
                onChange={(e) => setRecipientEmail(e.target.value)}
                placeholder="client@organisation.org"
              />
            </div>
            <div>
              <label className="field-label" htmlFor="dlv-recip-org">
                Client Organisation
              </label>
              <input
                id="dlv-recip-org"
                className="input"
                value={recipientOrg}
                onChange={(e) => setRecipientOrg(e.target.value)}
              />
            </div>
          </div>

          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 10 }}>
            <div>
              <label className="field-label" htmlFor="dlv-client-notes">
                Client Handover Notes &amp; Instructions
              </label>
              <textarea
                id="dlv-client-notes"
                className="input"
                rows={3}
                style={{ height: "auto", padding: 8 }}
                placeholder="Visible to client in Handover Workspace and included in package manifest…"
                value={deliveryNotes}
                onChange={(e) => setDeliveryNotes(e.target.value)}
              />
            </div>
            <div>
              <label className="field-label" htmlFor="dlv-internal-notes">
                Internal Delivery Notes{" "}
                <span style={{ fontSize: 10.5, color: "#b45309" }}>(Hidden from Clients)</span>
              </label>
              <textarea
                id="dlv-internal-notes"
                className="input"
                rows={3}
                style={{ height: "auto", padding: 8 }}
                placeholder="Strictly internal PM/QA operational notes — never exposed to clients…"
                value={internalNotes}
                onChange={(e) => setInternalNotes(e.target.value)}
              />
            </div>
          </div>

          <div style={{ display: "flex", gap: 18, flexWrap: "wrap", fontSize: 12.5 }}>
            <label style={{ display: "flex", alignItems: "center", gap: 6, cursor: "pointer" }}>
              <input
                type="checkbox"
                checked={includeXliff}
                onChange={(e) => setIncludeXliff(e.target.checked)}
              />
              Include bilingual OASIS XLIFF 1.2 (<code>.xlf</code>) alongside native reconstructed deliverables
            </label>
            <label style={{ display: "flex", alignItems: "center", gap: 6, cursor: "pointer" }}>
              <input
                type="checkbox"
                checked={autoMarkReady}
                onChange={(e) => setAutoMarkReady(e.target.checked)}
              />
              Mark <strong>Ready for Handover</strong> immediately upon verification
            </label>
          </div>

          <div style={{ display: "flex", justifyContent: "flex-end", gap: 8, marginTop: 4 }}>
            <button type="button" className="btn" onClick={onClose}>
              Cancel
            </button>
            <button
              type="submit"
              className="btn btn-primary"
              disabled={submitting || selectedDocIds.length === 0}
            >
              <Package size={14} />{" "}
              {submitting ? "Assembling Verified Package…" : "Assemble Delivery Package"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};

/* ═══════════════════════════════════════════════════════════════════════════
   OPERATIONAL DELIVERY & HANDOVER REPORTING PANEL
   ═══════════════════════════════════════════════════════════════════════════ */

export const DeliveryReportingPanel: React.FC<{
  projects?: ProjectSummary[];
}> = ({ projects = [] }) => {
  const [report, setReport] = useState<DeliveryOperationsReportResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [clientFilter, setClientFilter] = useState("");
  const [projectFilter, setProjectFilter] = useState("");
  const [sourceLocaleFilter, setSourceLocaleFilter] = useState("");
  const [targetLocaleFilter, setTargetLocaleFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState("all");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [search, setSearch] = useState("");

  const loadReport = useCallback(async () => {
    setLoading(true);
    try {
      const res = await api.getDeliveryOperationsReport({
        client: clientFilter || undefined,
        project_id: projectFilter || undefined,
        source_locale: sourceLocaleFilter || undefined,
        target_locale: targetLocaleFilter || undefined,
        status: statusFilter,
        date_from: dateFrom || undefined,
        date_to: dateTo || undefined,
        search: search || undefined,
      });
      setReport(res);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load delivery operations report.");
    } finally {
      setLoading(false);
    }
  }, [clientFilter, projectFilter, sourceLocaleFilter, targetLocaleFilter, statusFilter, dateFrom, dateTo, search]);

  useEffect(() => {
    void loadReport();
  }, [loadReport]);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      {/* Multi-Facet Search & Filter Bar */}
      <div className="card">
        <div
          className="card-body"
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fit, minmax(150px, 1fr))",
            gap: 10,
            alignItems: "end",
          }}
        >
          <div>
            <label className="field-label">Search Reference / Title</label>
            <input
              className="input"
              placeholder="DLV-2026-…"
              aria-label="Filter report by search"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
          </div>
          <div>
            <label className="field-label">Client</label>
            <input
              className="input"
              placeholder="Client name…"
              aria-label="Filter report by client"
              value={clientFilter}
              onChange={(e) => setClientFilter(e.target.value)}
            />
          </div>
          {projects.length > 0 && (
            <div>
              <label className="field-label">Project</label>
              <select
                className="select"
                aria-label="Filter report by project"
                value={projectFilter}
                onChange={(e) => setProjectFilter(e.target.value)}
              >
                <option value="">All Projects</option>
                {projects.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </select>
            </div>
          )}
          <div>
            <label className="field-label">Source Locale</label>
            <input
              className="input"
              placeholder="e.g. en-US"
              aria-label="Filter report by source locale"
              value={sourceLocaleFilter}
              onChange={(e) => setSourceLocaleFilter(e.target.value)}
            />
          </div>
          <div>
            <label className="field-label">Target Locale</label>
            <input
              className="input"
              placeholder="e.g. fa-AF"
              aria-label="Filter report by target locale"
              value={targetLocaleFilter}
              onChange={(e) => setTargetLocaleFilter(e.target.value)}
            />
          </div>
          <div>
            <label className="field-label">Delivery Status</label>
            <select
              className="select"
              aria-label="Filter report by status"
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
            >
              <option value="all">All States</option>
              <option value="prepared">Prepared</option>
              <option value="ready">Ready for Handover</option>
              <option value="delivered">Delivered</option>
              <option value="acknowledged">Acknowledged</option>
              <option value="revised">Revised</option>
            </select>
          </div>
          <div>
            <label className="field-label">From Date</label>
            <input
              type="date"
              className="input"
              aria-label="Filter report from date"
              value={dateFrom}
              onChange={(e) => setDateFrom(e.target.value)}
            />
          </div>
          <div>
            <label className="field-label">To Date</label>
            <input
              type="date"
              className="input"
              aria-label="Filter report to date"
              value={dateTo}
              onChange={(e) => setDateTo(e.target.value)}
            />
          </div>
        </div>
      </div>

      {error && (
        <div className="banner banner-error">
          <AlertCircle size={15} />
          <div>{error}</div>
        </div>
      )}

      {loading || !report ? (
        <div className="card">
          <div className="card-body" style={{ color: "var(--text-secondary)" }}>
            Loading delivery turnaround &amp; handover telemetry…
          </div>
        </div>
      ) : (
        <>
          <div className="kpi-grid">
            <div className="kpi-card">
              <div className="kpi-label">
                <span>Pending Deliveries</span>
                <Clock size={14} />
              </div>
              <div className="kpi-value">{report.kpis.pending_deliveries}</div>
              <div className="kpi-meta">
                {report.kpis.approved_undelivered_documents} approved doc(s) awaiting handover
              </div>
            </div>
            <div className="kpi-card">
              <div className="kpi-label">
                <span>Completed Deliveries</span>
                <Send size={14} />
              </div>
              <div className="kpi-value">{report.kpis.completed_deliveries}</div>
              <div className="kpi-meta">
                {report.kpis.awaiting_acknowledgement} awaiting client sign-off
              </div>
            </div>
            <div className="kpi-card">
              <div className="kpi-label">
                <span>Client Acknowledged</span>
                <CheckCircle2 size={14} />
              </div>
              <div className="kpi-value">{report.kpis.acknowledged_deliveries}</div>
              <div className="kpi-meta">{report.kpis.revised_deliveries} superseded revision(s)</div>
            </div>
            <div className="kpi-card">
              <div className="kpi-label">
                <span>Turnaround Metrics</span>
                <BarChart3 size={14} />
              </div>
              <div className="kpi-value">
                {report.kpis.avg_upload_to_delivery_hours !== null
                  ? `${report.kpis.avg_upload_to_delivery_hours}h`
                  : "—"}
              </div>
              <div className="kpi-meta">
                Upload → Delivery · Ack:{" "}
                {report.kpis.avg_delivery_to_ack_hours !== null
                  ? `${report.kpis.avg_delivery_to_ack_hours}h`
                  : "—"}
              </div>
            </div>
          </div>

          {/* Project Handover Progress */}
          <div className="card">
            <div className="card-header">
              <h2 className="card-title">Project Handover Progress</h2>
            </div>
            <div className="data-table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Project</th>
                    <th>Client</th>
                    <th>Language Pair</th>
                    <th>Approved / Total</th>
                    <th>Delivered</th>
                    <th>Acknowledged</th>
                    <th>Handover Progress</th>
                  </tr>
                </thead>
                <tbody>
                  {report.project_handover_progress.length === 0 ? (
                    <tr>
                      <td colSpan={7} style={{ color: "var(--text-secondary)" }}>
                        No matching active projects.
                      </td>
                    </tr>
                  ) : (
                    report.project_handover_progress.map((p) => (
                      <tr key={p.project_id}>
                        <td style={{ fontWeight: 600 }}>{p.project_name}</td>
                        <td>{p.client_name || "—"}</td>
                        <td>
                          {p.source_locale} → {p.target_locale}
                        </td>
                        <td>
                          {p.approved_documents} / {p.ready_documents}
                        </td>
                        <td>{p.delivered_documents}</td>
                        <td>{p.acknowledged_documents}</td>
                        <td>
                          <strong>{p.handover_completion_pct}%</strong>
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </div>

          {/* Document-Level Delivery Audit Trail */}
          <div className="card">
            <div className="card-header">
              <h2 className="card-title">Document-Level Delivery Audit Trail</h2>
            </div>
            <div className="data-table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Document</th>
                    <th>Project &amp; Pair</th>
                    <th>Approved Revision</th>
                    <th>Delivery Ref</th>
                    <th>Status</th>
                    <th>SHA-256</th>
                    <th>Delivered / Acknowledged</th>
                  </tr>
                </thead>
                <tbody>
                  {report.document_audit_trail.length === 0 ? (
                    <tr>
                      <td colSpan={7} style={{ color: "var(--text-secondary)" }}>
                        No packaged document deliveries match the selected filters.
                      </td>
                    </tr>
                  ) : (
                    report.document_audit_trail.map((row) => (
                      <tr key={row.item_id}>
                        <td style={{ fontWeight: 600 }}>{row.filename}</td>
                        <td>
                          <div>{row.project_name}</div>
                          <div style={{ fontSize: 11.5, color: "var(--text-secondary)" }}>
                            {row.source_locale} → {row.target_locale}
                          </div>
                        </td>
                        <td>
                          v{row.version_number} · Rev <strong>r{row.approved_revision_no}</strong>
                          <div style={{ fontSize: 11, color: "var(--text-muted)" }}>
                            By {row.approved_by_name}
                          </div>
                        </td>
                        <td style={{ fontWeight: 600 }}>{row.delivery_ref}</td>
                        <td>
                          <span className={deliveryStatusBadgeClass(row.package_status)}>
                            {formatDeliveryStatusLabel(row.package_status)}
                          </span>
                        </td>
                        <td>
                          <code>{row.sha256.slice(0, 12)}</code>
                        </td>
                        <td style={{ fontSize: 11.5 }}>
                          <div>Deliv: {formatShortDateTime(row.delivered_at)}</div>
                          {row.acknowledged_at && (
                            <div style={{ color: "#059669" }}>
                              Ack: {formatShortDateTime(row.acknowledged_at)} ({row.acknowledged_by_name})
                            </div>
                          )}
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </>
      )}
    </div>
  );
};

/* ═══════════════════════════════════════════════════════════════════════════
   INTERNAL DELIVERY MANAGEMENT CONSOLE (/deliveries)
   ═══════════════════════════════════════════════════════════════════════════ */

export const DeliveryManagementView: React.FC<{ currentRole: UserRole }> = ({ currentRole }) => {
  const [tab, setTab] = useState<"packages" | "reporting">("packages");
  const [packages, setPackages] = useState<DeliveryPackageDto[]>([]);
  const [projects, setProjects] = useState<ProjectSummary[]>([]);
  const [selectedPkg, setSelectedPkg] = useState<DeliveryPackageDto | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busyAction, setBusyAction] = useState<string | null>(null);

  // Filters
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("all");
  const [projectFilter, setProjectFilter] = useState("");
  const [clientFilter, setClientFilter] = useState("");

  // Modals
  const [showCreateModal, setShowCreateModal] = useState(false);
  const [supersedeTarget, setSupersedeTarget] = useState<DeliveryPackageDto | null>(null);
  const [lifecycleDocId, setLifecycleDocId] = useState<string | null>(null);
  const [showManifestJson, setShowManifestJson] = useState(false);

  // Acknowledgement / Note edit state
  const [ackName, setAckName] = useState("");
  const [ackNote, setAckNote] = useState("");
  const [editNotesOpen, setEditNotesOpen] = useState(false);
  const [draftDeliveryNotes, setDraftDeliveryNotes] = useState("");
  const [draftInternalNotes, setDraftInternalNotes] = useState("");
  const supportFileInputRef = useRef<HTMLInputElement | null>(null);

  const canManage = isOrgManagerRole(currentRole);

  const loadPackages = useCallback(
    async (preferredSelectId?: string) => {
      setLoading(true);
      try {
        const [pkgRes, projRes] = await Promise.all([
          api.listDeliveryPackages({
            project_id: projectFilter || undefined,
            client: clientFilter || undefined,
            status: statusFilter,
            search: search || undefined,
          }),
          api.listProjects().catch(() => ({ items: [] as ProjectSummary[] })),
        ]);
        setPackages(pkgRes.items);
        setProjects(projRes.items);
        const targetId = preferredSelectId || selectedPkg?.id || pkgRes.items[0]?.id;
        if (targetId) {
          const detail = await api.getDeliveryPackage(targetId).catch(() => null);
          if (detail) {
            setSelectedPkg(detail);
            setDraftDeliveryNotes(detail.delivery_notes);
            setDraftInternalNotes(detail.internal_notes);
          } else {
            setSelectedPkg(null);
          }
        } else {
          setSelectedPkg(null);
        }
        setError(null);
      } catch (err) {
        setError(err instanceof Error ? err.message : "Could not load delivery packages.");
      } finally {
        setLoading(false);
      }
    },
    [projectFilter, clientFilter, statusFilter, search, selectedPkg?.id]
  );

  useEffect(() => {
    void loadPackages();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectFilter, clientFilter, statusFilter, search]);

  const handleSelectPackage = async (pkgId: string) => {
    try {
      const detail = await api.getDeliveryPackage(pkgId);
      setSelectedPkg(detail);
      setDraftDeliveryNotes(detail.delivery_notes);
      setDraftInternalNotes(detail.internal_notes);
      setEditNotesOpen(false);
      setShowManifestJson(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not inspect package.");
    }
  };

  const handleTransition = async (targetStatus: "ready" | "delivered") => {
    if (!selectedPkg) return;
    setBusyAction(targetStatus);
    setError(null);
    setNotice(null);
    try {
      const updated = await api.transitionDeliveryPackage(selectedPkg.id, targetStatus);
      setSelectedPkg(updated);
      setNotice(
        targetStatus === "delivered"
          ? `Package ${updated.delivery_ref} released and delivered to client.`
          : `Package ${updated.delivery_ref} marked Ready for Handover.`
      );
      await loadPackages(updated.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "State transition failed.");
    } finally {
      setBusyAction(null);
    }
  };

  const handleSaveNotes = async () => {
    if (!selectedPkg) return;
    setBusyAction("save-notes");
    setError(null);
    try {
      const updated = await api.updateDeliveryPackage(selectedPkg.id, {
        delivery_notes: draftDeliveryNotes,
        internal_notes: draftInternalNotes,
      });
      setSelectedPkg(updated);
      setEditNotesOpen(false);
      setNotice(`Updated notes and regenerated verified manifest for ${updated.delivery_ref}.`);
      await loadPackages(updated.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not update package notes.");
    } finally {
      setBusyAction(null);
    }
  };

  const handleAttachSupporting = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file || !selectedPkg) return;
    setBusyAction("attach-file");
    setError(null);
    try {
      const updated = await api.attachDeliverySupportingFile(selectedPkg.id, file);
      setSelectedPkg(updated);
      setNotice(`Attached '${file.name}' and updated verified package archive.`);
      await loadPackages(updated.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed attaching supporting file.");
    } finally {
      setBusyAction(null);
    }
  };

  const handleRecordAcknowledgement = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedPkg) return;
    setBusyAction("ack");
    setError(null);
    try {
      const updated = await api.acknowledgeDeliveryPackage(selectedPkg.id, {
        acknowledged_by_name: ackName.trim() || selectedPkg.recipient.name,
        acknowledgement_note: ackNote.trim(),
      });
      setSelectedPkg(updated);
      setAckName("");
      setAckNote("");
      setNotice(`Recorded client acknowledgement for ${updated.delivery_ref}.`);
      await loadPackages(updated.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Acknowledgement failed.");
    } finally {
      setBusyAction(null);
    }
  };

  const handleDownloadZip = async (pkg: DeliveryPackageDto) => {
    setBusyAction(`zip:${pkg.id}`);
    setError(null);
    try {
      await api.downloadDeliveryPackageZip(pkg.id, pkg.package_filename);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Package download failed.");
    } finally {
      setBusyAction(null);
    }
  };

  const handleDownloadManifest = async (pkg: DeliveryPackageDto) => {
    setBusyAction(`man:${pkg.id}`);
    setError(null);
    try {
      await api.downloadDeliveryManifest(pkg.id, pkg.delivery_ref);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Manifest download failed.");
    } finally {
      setBusyAction(null);
    }
  };

  return (
    <div className="page-container" data-testid="delivery-management-view">
      <div className="page-header">
        <div>
          <h1 className="page-title">Delivery Management &amp; Handover Governance</h1>
          <p className="page-subtitle">
            Controlled single and multi-document client delivery packaging, exact revision watermarking, and
            immutable handover audit trails.
          </p>
        </div>
        <div style={{ display: "flex", gap: 8 }}>
          <button
            type="button"
            className="btn"
            onClick={() => void loadPackages()}
            aria-label="Refresh deliveries"
          >
            <RefreshCw size={14} /> Refresh
          </button>
          {canManage && (
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => {
                setSupersedeTarget(null);
                setShowCreateModal(true);
              }}
            >
              <Plus size={14} /> Prepare Delivery Package
            </button>
          )}
        </div>
      </div>

      <div className="tabs-bar" role="tablist">
        <button
          type="button"
          role="tab"
          aria-selected={tab === "packages"}
          className={`tab-btn ${tab === "packages" ? "active" : ""}`}
          onClick={() => setTab("packages")}
        >
          <Package size={14} /> Controlled Delivery Packages ({packages.length})
        </button>
        {currentRole !== "translator" && (
          <button
            type="button"
            role="tab"
            aria-selected={tab === "reporting"}
            className={`tab-btn ${tab === "reporting" ? "active" : ""}`}
            onClick={() => setTab("reporting")}
          >
            <BarChart3 size={14} /> Delivery Operations &amp; Turnaround Report
          </button>
        )}
      </div>

      {error && (
        <div className="banner banner-error">
          <AlertCircle size={15} />
          <div>{error}</div>
        </div>
      )}
      {notice && (
        <div className="banner banner-info">
          <CheckCircle2 size={15} />
          <div>{notice}</div>
        </div>
      )}

      {tab === "reporting" ? (
        <DeliveryReportingPanel projects={projects} />
      ) : (
        <>
          {/* Filter Bar */}
          <div className="card" style={{ marginBottom: 14 }}>
            <div
              className="card-body"
              style={{
                display: "grid",
                gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))",
                gap: 10,
              }}
            >
              <div style={{ position: "relative" }}>
                <Search
                  size={14}
                  style={{ position: "absolute", left: 10, top: 10, color: "var(--text-muted)" }}
                />
                <input
                  className="input"
                  style={{ paddingLeft: 30 }}
                  placeholder="Search DLV ref, title, recipient…"
                  aria-label="Search delivery packages"
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                />
              </div>
              <input
                className="input"
                placeholder="Filter by client…"
                aria-label="Filter packages by client"
                value={clientFilter}
                onChange={(e) => setClientFilter(e.target.value)}
              />
              <select
                className="select"
                aria-label="Filter packages by project"
                value={projectFilter}
                onChange={(e) => setProjectFilter(e.target.value)}
              >
                <option value="">All Projects</option>
                {projects.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </select>
              <select
                className="select"
                aria-label="Filter packages by status"
                value={statusFilter}
                onChange={(e) => setStatusFilter(e.target.value)}
              >
                <option value="all">All Delivery States</option>
                <option value="prepared">Prepared</option>
                <option value="ready">Ready for Handover</option>
                <option value="delivered">Delivered</option>
                <option value="acknowledged">Acknowledged</option>
                <option value="revised">Revised (Superseded)</option>
              </select>
            </div>
          </div>

          {loading ? (
            <div className="card">
              <div className="card-body" style={{ color: "var(--text-secondary)" }}>
                Loading controlled delivery packages…
              </div>
            </div>
          ) : packages.length === 0 ? (
            <div className="card">
              <div className="card-body" style={{ padding: 28, textAlign: "center" }}>
                <Package size={28} style={{ color: "var(--text-muted)", marginBottom: 8 }} />
                <div style={{ fontWeight: 600, marginBottom: 4 }}>No Delivery Packages Found</div>
                <div style={{ fontSize: 12.5, color: "var(--text-secondary)", marginBottom: 12 }}>
                  Approve completed project documents and assemble a single-document or bulk delivery package.
                </div>
                {canManage && (
                  <button
                    type="button"
                    className="btn btn-primary btn-sm"
                    onClick={() => setShowCreateModal(true)}
                  >
                    <Plus size={13} /> Prepare First Delivery Package
                  </button>
                )}
              </div>
            </div>
          ) : (
            <div
              style={{
                display: "grid",
                gridTemplateColumns: selectedPkg ? "minmax(340px, 420px) 1fr" : "1fr",
                gap: 16,
                alignItems: "start",
              }}
            >
              {/* Left Master List */}
              <div className="card">
                <div className="card-header">
                  <h2 className="card-title">Packages ({packages.length})</h2>
                </div>
                <div style={{ display: "flex", flexDirection: "column" }}>
                  {packages.map((pkg) => {
                    const isSelected = selectedPkg?.id === pkg.id;
                    return (
                      <button
                        key={pkg.id}
                        type="button"
                        onClick={() => void handleSelectPackage(pkg.id)}
                        style={{
                          textAlign: "left",
                          padding: "12px 14px",
                          background: isSelected ? "rgba(37, 99, 235, 0.06)" : "transparent",
                          border: "none",
                          borderLeft: isSelected
                            ? "3px solid var(--brand-primary, #2563eb)"
                            : "3px solid transparent",
                          borderBottom: "1px solid var(--border-color)",
                          cursor: "pointer",
                        }}
                      >
                        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
                          <span style={{ fontWeight: 700, fontSize: 13 }}>
                            {pkg.delivery_ref}{" "}
                            {pkg.revision_number > 1 && (
                              <span style={{ fontSize: 11, color: "var(--text-secondary)" }}>
                                (R{pkg.revision_number})
                              </span>
                            )}
                          </span>
                          <span className={deliveryStatusBadgeClass(pkg.status)}>
                            {formatDeliveryStatusLabel(pkg.status)}
                          </span>
                        </div>
                        <div style={{ fontSize: 12.5, fontWeight: 500, marginTop: 3 }}>{pkg.title}</div>
                        <div style={{ fontSize: 11.5, color: "var(--text-secondary)", marginTop: 3 }}>
                          {pkg.project_name} · {pkg.source_locale} → {pkg.target_locale} ·{" "}
                          {pkg.document_count} doc(s)
                        </div>
                      </button>
                    );
                  })}
                </div>
              </div>

              {/* Right Package Inspector */}
              {selectedPkg && (
                <div className="card" data-testid="delivery-package-inspector">
                  <div className="card-header" style={{ flexWrap: "wrap", gap: 10 }}>
                    <div>
                      <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                        <h2 className="card-title" style={{ margin: 0 }}>
                          {selectedPkg.delivery_ref} — {selectedPkg.title}
                        </h2>
                        <span className={deliveryStatusBadgeClass(selectedPkg.status)}>
                          {formatDeliveryStatusLabel(selectedPkg.status)}
                        </span>
                      </div>
                      <div style={{ fontSize: 12, color: "var(--text-secondary)", marginTop: 3 }}>
                        Project: <strong>{selectedPkg.project_name}</strong> · Client:{" "}
                        <strong>{selectedPkg.client_name || "—"}</strong> ·{" "}
                        {selectedPkg.source_locale} → {selectedPkg.target_locale} · Prepared by{" "}
                        {selectedPkg.created_by_name} on {formatShortDateTime(selectedPkg.prepared_at)}
                      </div>
                    </div>

                    <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                      {selectedPkg.package_artifact_id && (
                        <button
                          type="button"
                          className="btn btn-xs"
                          disabled={busyAction === `zip:${selectedPkg.id}`}
                          onClick={() => void handleDownloadZip(selectedPkg)}
                        >
                          <Download size={12} /> Download Package (.zip)
                        </button>
                      )}
                      <button
                        type="button"
                        className="btn btn-xs"
                        disabled={busyAction === `man:${selectedPkg.id}`}
                        onClick={() => void handleDownloadManifest(selectedPkg)}
                      >
                        <FileText size={12} /> Manifest (.json)
                      </button>
                      <button
                        type="button"
                        className="btn btn-xs"
                        onClick={() => setShowManifestJson((v) => !v)}
                      >
                        {showManifestJson ? "Hide Manifest" : "Inspect Manifest"}
                      </button>
                    </div>
                  </div>

                  <div className="card-body" style={{ display: "flex", flexDirection: "column", gap: 14 }}>
                    {/* Lineage Banner */}
                    {(selectedPkg.supersedes_delivery_ref || selectedPkg.superseded_by_delivery_ref) && (
                      <div className="banner banner-info">
                        <GitBranch size={15} />
                        <div>
                          {selectedPkg.supersedes_delivery_ref && (
                            <div>
                              <strong>Controlled Revision:</strong> Supersedes{" "}
                              <code>{selectedPkg.supersedes_delivery_ref}</code>
                              {selectedPkg.revision_reason ? ` — ${selectedPkg.revision_reason}` : ""}
                            </div>
                          )}
                          {selectedPkg.superseded_by_delivery_ref && (
                            <div>
                              <strong>Superseded:</strong> Replaced by{" "}
                              <code>{selectedPkg.superseded_by_delivery_ref}</code> on{" "}
                              {formatShortDateTime(selectedPkg.revised_at)}
                            </div>
                          )}
                        </div>
                      </div>
                    )}

                    {/* Governed State Actions Bar */}
                    {canManage && (
                      <div
                        style={{
                          display: "flex",
                          flexWrap: "wrap",
                          gap: 8,
                          padding: 10,
                          borderRadius: 8,
                          background: "var(--surface-subtle, #f8fafc)",
                          border: "1px solid var(--border-color)",
                          alignItems: "center",
                        }}
                      >
                        {selectedPkg.status === "prepared" && (
                          <button
                            type="button"
                            className="btn btn-secondary btn-sm"
                            disabled={busyAction === "ready"}
                            onClick={() => void handleTransition("ready")}
                          >
                            <FileCheck2 size={13} /> Mark Ready for Handover
                          </button>
                        )}
                        {(selectedPkg.status === "prepared" || selectedPkg.status === "ready") && (
                          <>
                            <button
                              type="button"
                              className="btn btn-primary btn-sm"
                              disabled={busyAction === "delivered"}
                              onClick={() => void handleTransition("delivered")}
                            >
                              <Send size={13} /> Release &amp; Deliver to Client
                            </button>
                            <input
                              ref={supportFileInputRef}
                              type="file"
                              style={{ display: "none" }}
                              accept=".pdf,.txt,.md,.markdown,.html,.htm,.xml,.csv,.json,.docx,.xlsx,.pptx"
                              onChange={handleAttachSupporting}
                            />
                            <button
                              type="button"
                              className="btn btn-sm"
                              disabled={busyAction === "attach-file"}
                              onClick={() => supportFileInputRef.current?.click()}
                            >
                              <Paperclip size={13} /> Attach Supporting File
                            </button>
                            <button
                              type="button"
                              className="btn btn-sm"
                              onClick={() => setEditNotesOpen((v) => !v)}
                            >
                              Edit Notes
                            </button>
                          </>
                        )}
                        {(selectedPkg.status === "delivered" ||
                          selectedPkg.status === "acknowledged") &&
                          !selectedPkg.superseded_by_package_id && (
                            <button
                              type="button"
                              className="btn btn-secondary btn-sm"
                              onClick={() => {
                                setSupersedeTarget(selectedPkg);
                                setShowCreateModal(true);
                              }}
                            >
                              <RotateCcw size={13} /> Create Controlled Re-Delivery
                            </button>
                          )}
                        <span style={{ marginLeft: "auto", fontSize: 11.5, color: "var(--text-secondary)" }}>
                          Archive SHA-256: <code>{selectedPkg.package_sha256.slice(0, 14)}</code> ·{" "}
                          {formatBytes(selectedPkg.package_size_bytes)}
                        </span>
                      </div>
                    )}

                    {/* Recipient & Client vs Internal Notes */}
                    <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}>
                      <div
                        style={{
                          padding: 10,
                          borderRadius: 6,
                          border: "1px solid var(--border-color)",
                          fontSize: 12.5,
                        }}
                      >
                        <div style={{ fontWeight: 600, marginBottom: 4 }}>Client Handover Instructions</div>
                        <div style={{ fontSize: 11.5, color: "var(--text-secondary)", marginBottom: 6 }}>
                          Recipient: {selectedPkg.recipient.name || "—"}
                          {selectedPkg.recipient.email ? ` <${selectedPkg.recipient.email}>` : ""}
                        </div>
                        {editNotesOpen ? (
                          <textarea
                            className="input"
                            rows={3}
                            style={{ height: "auto", padding: 8 }}
                            value={draftDeliveryNotes}
                            onChange={(e) => setDraftDeliveryNotes(e.target.value)}
                          />
                        ) : (
                          <div style={{ whiteSpace: "pre-wrap" }}>
                            {selectedPkg.delivery_notes || "No client handover notes specified."}
                          </div>
                        )}
                      </div>

                      <div
                        style={{
                          padding: 10,
                          borderRadius: 6,
                          border: "1px solid rgba(245, 158, 11, 0.4)",
                          background: "#fffbeb",
                          fontSize: 12.5,
                        }}
                      >
                        <div
                          style={{
                            fontWeight: 600,
                            marginBottom: 4,
                            display: "flex",
                            alignItems: "center",
                            gap: 5,
                          }}
                        >
                          <Lock size={12} /> Internal Operational Notes (Confidential)
                        </div>
                        {editNotesOpen ? (
                          <textarea
                            className="input"
                            rows={3}
                            style={{ height: "auto", padding: 8 }}
                            value={draftInternalNotes}
                            onChange={(e) => setDraftInternalNotes(e.target.value)}
                          />
                        ) : (
                          <div style={{ whiteSpace: "pre-wrap", color: "var(--text-secondary)" }}>
                            {selectedPkg.internal_notes || "No internal notes."}
                          </div>
                        )}
                      </div>
                    </div>

                    {editNotesOpen && (
                      <div style={{ display: "flex", justifyContent: "flex-end", gap: 8 }}>
                        <button type="button" className="btn btn-xs" onClick={() => setEditNotesOpen(false)}>
                          Cancel
                        </button>
                        <button
                          type="button"
                          className="btn btn-primary btn-xs"
                          disabled={busyAction === "save-notes"}
                          onClick={() => void handleSaveNotes()}
                        >
                          Save &amp; Rebuild Manifest
                        </button>
                      </div>
                    )}

                    {/* Manifest Preview */}
                    {showManifestJson && selectedPkg.manifest && (
                      <pre
                        style={{
                          padding: 12,
                          borderRadius: 6,
                          background: "#0f172a",
                          color: "#e2e8f0",
                          fontSize: 11.5,
                          maxHeight: 240,
                          overflow: "auto",
                        }}
                      >
                        {JSON.stringify(selectedPkg.manifest, null, 2)}
                      </pre>
                    )}

                    {/* Packaged Deliverables & Supporting Files */}
                    <div>
                      <h3 style={{ fontSize: 13, fontWeight: 600, marginBottom: 6 }}>
                        Packaged Contents ({selectedPkg.items.length})
                      </h3>
                      <div className="data-table-wrap">
                        <table className="data-table">
                          <thead>
                            <tr>
                              <th>Deliverable / File</th>
                              <th>Type</th>
                              <th>Approved Revision</th>
                              <th>SHA-256</th>
                              <th style={{ textAlign: "right" }}>Actions</th>
                            </tr>
                          </thead>
                          <tbody>
                            {selectedPkg.items.map((it) => (
                              <tr key={it.id}>
                                <td>
                                  <div style={{ fontWeight: 600 }}>{it.deliverable_filename}</div>
                                  {it.item_kind !== "supporting" && (
                                    <div style={{ fontSize: 11.5, color: "var(--text-secondary)" }}>
                                      Source: {it.logical_filename} · {it.total_words.toLocaleString()} words
                                    </div>
                                  )}
                                </td>
                                <td>
                                  <span className={it.item_kind === "deliverable" ? "badge badge-blue" : "badge"}>
                                    <FileSpreadsheet size={11} /> {it.file_format.toUpperCase()}
                                  </span>
                                </td>
                                <td>
                                  {it.item_kind === "supporting" ? (
                                    "Supporting Attachment"
                                  ) : (
                                    <>
                                      v{it.version_number} · Rev <strong>r{it.approved_revision_no}</strong>
                                      <div style={{ fontSize: 11, color: "var(--text-muted)" }}>
                                        Approved by {it.approved_by_name}
                                      </div>
                                    </>
                                  )}
                                </td>
                                <td>
                                  <code>{it.sha256.slice(0, 12)}</code>
                                </td>
                                <td style={{ textAlign: "right" }}>
                                  <div style={{ display: "inline-flex", gap: 6 }}>
                                    {it.document_id && (
                                      <button
                                        type="button"
                                        className="btn btn-xs"
                                        onClick={() => setLifecycleDocId(it.document_id!)}
                                      >
                                        Lifecycle
                                      </button>
                                    )}
                                    <button
                                      type="button"
                                      className="btn btn-primary btn-xs"
                                      onClick={() =>
                                        void api.downloadArtifact(
                                          it.download_url,
                                          it.deliverable_filename
                                        )
                                      }
                                    >
                                      <Download size={11} /> Download
                                    </button>
                                  </div>
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </div>

                    {/* Acknowledgement Status or PM Record Form */}
                    {selectedPkg.status === "acknowledged" && (
                      <div className="banner banner-info">
                        <CheckCircle2 size={15} />
                        <div>
                          <strong>Client Acknowledged &amp; Accepted:</strong>{" "}
                          {selectedPkg.acknowledged_by_name} on{" "}
                          {formatShortDateTime(selectedPkg.acknowledged_at)}
                          {selectedPkg.acknowledgement_note
                            ? ` — “${selectedPkg.acknowledgement_note}”`
                            : ""}
                        </div>
                      </div>
                    )}

                    {canManage && selectedPkg.status === "delivered" && (
                      <form
                        onSubmit={handleRecordAcknowledgement}
                        style={{
                          padding: 12,
                          borderRadius: 8,
                          border: "1px solid var(--border-color)",
                          display: "flex",
                          flexDirection: "column",
                          gap: 8,
                        }}
                      >
                        <div style={{ fontWeight: 600, fontSize: 12.5 }}>
                          Record Verified Client Acceptance (or Await Client Portal Sign-Off)
                        </div>
                        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                          <input
                            className="input"
                            style={{ width: 200 }}
                            placeholder="Client signer name…"
                            value={ackName}
                            onChange={(e) => setAckName(e.target.value)}
                          />
                          <input
                            className="input"
                            style={{ flex: 1, minWidth: 220 }}
                            placeholder="Optional acceptance reference or note…"
                            value={ackNote}
                            onChange={(e) => setAckNote(e.target.value)}
                          />
                          <button
                            type="submit"
                            className="btn btn-primary btn-sm"
                            disabled={busyAction === "ack"}
                          >
                            <CheckCircle2 size={13} /> Confirm Acknowledgement
                          </button>
                        </div>
                      </form>
                    )}

                    {/* Immutable Delivery History */}
                    {selectedPkg.events && selectedPkg.events.length > 0 && (
                      <div>
                        <h3
                          style={{
                            fontSize: 13,
                            fontWeight: 600,
                            marginBottom: 6,
                            display: "flex",
                            alignItems: "center",
                            gap: 6,
                          }}
                        >
                          <History size={14} /> Immutable Delivery History ({selectedPkg.events.length})
                        </h3>
                        <div
                          style={{
                            border: "1px solid var(--border-color)",
                            borderRadius: 6,
                            padding: 10,
                            display: "flex",
                            flexDirection: "column",
                            gap: 6,
                            maxHeight: 200,
                            overflowY: "auto",
                          }}
                        >
                          {selectedPkg.events.map((ev) => (
                            <div
                              key={ev.id}
                              style={{
                                fontSize: 12,
                                display: "flex",
                                justifyContent: "space-between",
                                gap: 12,
                                paddingBottom: 6,
                                borderBottom: "1px solid var(--border-color)",
                              }}
                            >
                              <div>
                                <strong>{ev.actor_name || "System"}</strong>: {ev.summary}
                              </div>
                              <span style={{ color: "var(--text-muted)", whiteSpace: "nowrap" }}>
                                {formatShortDateTime(ev.created_at)}
                              </span>
                            </div>
                          ))}
                        </div>
                      </div>
                    )}
                  </div>
                </div>
              )}
            </div>
          )}
        </>
      )}

      {showCreateModal && (
        <CreateDeliveryPackageModal
          projects={projects}
          supersedesPackage={supersedeTarget}
          onClose={() => {
            setShowCreateModal(false);
            setSupersedeTarget(null);
          }}
          onCreated={(created) => {
            setShowCreateModal(false);
            setSupersedeTarget(null);
            setNotice(`Prepared verified delivery package ${created.delivery_ref}.`);
            void loadPackages(created.id);
          }}
        />
      )}

      {lifecycleDocId && (
        <DocumentLifecycleModal
          documentId={lifecycleDocId}
          currentRole={currentRole}
          onClose={() => setLifecycleDocId(null)}
          onChanged={() => void loadPackages()}
        />
      )}
    </div>
  );
};

/* ═══════════════════════════════════════════════════════════════════════════
   PHASE 14 — DELIVERY VERIFICATION EVIDENCE (read-only, sanitized)
   Nothing here is derived in the browser: every status comes from the persisted
   export validation record, and "not recorded" is never rendered as success.
   ═══════════════════════════════════════════════════════════════════════════ */

export function formatEvidenceStatusLabel(status: EvidenceStatus | string): string {
  switch (status) {
    case "passed":
      return "Verified";
    case "failed":
      return "Failed";
    case "warning":
      return "Advisory";
    case "skipped":
      return "Not applicable";
    case "unavailable":
      return "Not recorded";
    default:
      return "Unknown";
  }
}

export function evidenceStatusBadgeClass(status: EvidenceStatus | string): string {
  switch (status) {
    case "passed":
      return "badge badge-success";
    case "failed":
      return "badge badge-danger";
    case "warning":
      return "badge badge-warning";
    case "skipped":
      return "badge";
    case "unavailable":
      return "badge";
    default:
      return "badge";
  }
}

const EvidenceStatusIcon: React.FC<{ status: EvidenceStatus | string }> = ({ status }) => {
  switch (status) {
    case "passed":
      return <CheckCircle2 size={13} style={{ color: "var(--success, #059669)" }} aria-hidden />;
    case "failed":
      return <AlertCircle size={13} style={{ color: "var(--danger, #dc2626)" }} aria-hidden />;
    case "warning":
      return <AlertTriangle size={13} style={{ color: "var(--warning, #b45309)" }} aria-hidden />;
    case "skipped":
      return <MinusCircle size={13} style={{ color: "var(--text-muted)" }} aria-hidden />;
    default:
      return <ShieldQuestion size={13} style={{ color: "var(--text-muted)" }} aria-hidden />;
  }
};

/** Plain-language explanation shown under the headline; never implies more than was recorded. */
export function describeEvidenceOverall(status: EvidenceStatus | string): string {
  switch (status) {
    case "passed":
      return "All checks recorded for this delivery were satisfied. Checks the export pipeline did not record are listed separately and are not counted as passed.";
    case "warning":
      return "All blocking checks were satisfied. Some advisory quality findings were open when the deliverable was produced; review them below.";
    case "failed":
      return "A recorded check did not pass. Contact your project manager before accepting this delivery.";
    case "skipped":
      return "No verification check applies to the deliverables in this package.";
    default:
      return "No verification evidence was recorded for this delivery. This does not mean the delivery failed — it means the platform cannot certify the checks for it.";
  }
}

/* ── Phase 16: signed delivery attestation (Ed25519) ─────────────────────── */

/**
 * Client-facing label for the signed-attestation state.
 *
 * Deliberately a pure function of the *server-derived* status: the platform re-verifies the
 * stored bytes on request, so a present-but-unverifiable attestation can never render as success.
 * A distinction is also kept between "this package predates signing" and "this workspace has no
 * signing authority at all" — both are unsigned, but only the first is a historical artifact.
 */
export function formatAttestationStatusLabel(
  status: DeliveryAttestationStatus | string,
  reasonCode?: string | null
): string {
  if (status === "verified") return "Signed and verified";
  if (status === "failed") return "Verification failed";
  if (status === "untrusted_key") return "Signing-key untrusted";
  if (status === "unavailable") {
    return reasonCode === "no_attestation"
      ? "Legacy package without attestation"
      : "Signature unavailable";
  }
  return "Signature unavailable";
}

export function attestationStatusBadgeClass(status: DeliveryAttestationStatus | string): string {
  if (status === "verified") return "badge badge-success";
  if (status === "failed") return "badge badge-danger";
  if (status === "untrusted_key") return "badge badge-warning";
  return "badge";
}

export function describeAttestationStatus(
  status: DeliveryAttestationStatus | string,
  reasonCode?: string | null
): string {
  if (status === "verified") {
    return "The delivery authority signed this package with Ed25519, and this platform re-verified that signature against its own trusted key for the same bytes you can download.";
  }
  if (status === "failed") {
    return "An attestation is present, but its signature did not verify. Treat the package as unauthenticated and contact the issuing project manager before relying on it.";
  }
  if (status === "untrusted_key") {
    return "The attestation names a signing key this installation does not trust, so its signature cannot be accepted. Ask the issuing authority to confirm the key id and public key out of band.";
  }
  if (reasonCode === "no_attestation") {
    return "This delivery was issued before signed attestations were enabled, so there is no signature to check. The platform does not create one retroactively.";
  }
  return "This workspace has no delivery signing authority configured, so this delivery is unsigned. Verify the archive through another channel you already trust.";
}

const SignedAttestationSection: React.FC<{
  attestation: DeliveryAttestationBlock;
  deliveryRef?: string;
}> = ({ attestation, deliveryRef }) => {
  const [downloading, setDownloading] = useState<"attestation" | "keys" | null>(null);
  const [downloadError, setDownloadError] = useState<string | null>(null);
  const packageIdForLinks = attestation.bound_package_id ?? "";

  const download = useCallback(
    async (which: "attestation" | "keys") => {
      if (!packageIdForLinks) {
        setDownloadError("This package reference is missing, so the file cannot be downloaded.");
        return;
      }
      setDownloading(which);
      setDownloadError(null);
      try {
        if (which === "attestation") {
          await api.downloadDeliveryAttestation(packageIdForLinks, deliveryRef);
        } else {
          await api.downloadDeliveryAttestationPublicKey(packageIdForLinks, deliveryRef);
        }
      } catch (err: unknown) {
        setDownloadError(
          err instanceof Error ? err.message : "The file could not be downloaded."
        );
      } finally {
        setDownloading(null);
      }
    },
    [deliveryRef, packageIdForLinks]
  );

  const label = formatAttestationStatusLabel(
    attestation.signature_status,
    attestation.reason_code
  );
  const canDownload = attestation.available && Boolean(attestation.download_url);

  return (
    <section
      data-testid="delivery-attestation-section"
      data-status={attestation.signature_status}
      aria-labelledby="delivery-attestation-heading"
      style={{
        border: "1px solid var(--border-color)",
        borderRadius: 8,
        padding: 12,
        display: "flex",
        flexDirection: "column",
        gap: 8,
        background: "var(--surface-subtle, transparent)",
      }}
    >
      <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
        <Lock size={14} aria-hidden />
        <h4 id="delivery-attestation-heading" style={{ fontSize: 12.5, fontWeight: 700, margin: 0 }}>
          Signed delivery attestation
        </h4>
        <span
          data-testid="attestation-status"
          data-status={attestation.signature_status}
          className={attestationStatusBadgeClass(attestation.signature_status)}
        >
          {label}
        </span>
        {attestation.algorithm && (
          <span style={{ fontSize: 11, color: "var(--text-muted)" }}>{attestation.algorithm}</span>
        )}
      </div>

      <p
        data-testid="attestation-description"
        style={{ margin: 0, fontSize: 11.5, color: "var(--text-secondary)" }}
      >
        {describeAttestationStatus(attestation.signature_status, attestation.reason_code)}
      </p>

      <dl
        data-testid="attestation-facts"
        style={{
          display: "grid",
          gridTemplateColumns: "max-content 1fr",
          gap: "2px 10px",
          margin: 0,
          fontSize: 11.5,
        }}
      >
        <dt style={{ color: "var(--text-muted)" }}>Signing authority</dt>
        <dd style={{ margin: 0 }}>{attestation.issuer ?? "—"}</dd>
        <dt style={{ color: "var(--text-muted)" }}>Key id</dt>
        <dd style={{ margin: 0 }}>{attestation.key_id ?? "—"}</dd>
        <dt style={{ color: "var(--text-muted)" }}>Schema version</dt>
        <dd style={{ margin: 0 }}>{attestation.attestation_schema_version}</dd>
        <dt style={{ color: "var(--text-muted)" }}>Signed at (UTC)</dt>
        <dd style={{ margin: 0 }}>
          {attestation.attested_at ? formatShortDateTime(attestation.attested_at) : "—"}
        </dd>
        <dt style={{ color: "var(--text-muted)" }}>Package reference</dt>
        <dd style={{ margin: 0 }}>
          {attestation.bound_delivery_ref ?? deliveryRef ?? "—"} · revision{" "}
          {attestation.bound_revision_number ?? "—"}
        </dd>
        <dt style={{ color: "var(--text-muted)" }}>Manifest fingerprint</dt>
        <dd style={{ margin: 0, wordBreak: "break-all" }}>
          {attestation.manifest_sha256 ? `SHA-256 ${attestation.manifest_sha256}` : "—"}
        </dd>
      </dl>

      <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
        <button
          type="button"
          className="btn btn-secondary btn-sm"
          onClick={() => void download("attestation")}
          disabled={!canDownload || downloading !== null}
          data-testid="download-attestation"
          title={
            canDownload
              ? "Download the signed attestation JSON for independent verification"
              : "No signed attestation is available for this delivery"
          }
        >
          <Download size={13} aria-hidden />{" "}
          {downloading === "attestation" ? "Preparing…" : "Download attestation"}
        </button>
        <button
          type="button"
          className="btn btn-secondary btn-sm"
          onClick={() => void download("keys")}
          disabled={!attestation.public_key_url || downloading !== null}
          data-testid="download-public-key"
          title="Download the trusted public key material for this signing authority"
        >
          <Download size={13} aria-hidden />{" "}
          {downloading === "keys" ? "Preparing…" : "Download public key info"}
        </button>
      </div>

      {downloadError && (
        <div
          data-testid="attestation-download-error"
          className="banner banner-warning"
          style={{ margin: 0 }}
          role="alert"
        >
          <AlertTriangle size={14} aria-hidden />
          <div>{downloadError}</div>
        </div>
      )}

      <details data-testid="attestation-verification-steps">
        <summary style={{ cursor: "pointer", fontSize: 11.5, fontWeight: 600 }}>
          Verify this delivery independently
        </summary>
        <ol
          style={{
            margin: "6px 0 0",
            paddingLeft: 18,
            fontSize: 11.5,
            color: "var(--text-secondary)",
            display: "flex",
            flexDirection: "column",
            gap: 3,
          }}
        >
          {attestation.verification_steps.map((step) => (
            <li key={step}>{step}</li>
          ))}
          <li>
            The verifier checks the signature, the manifest fingerprint and every archive member
            without contacting this platform, and exits non-zero if any of them disagree.
          </li>
        </ol>
      </details>
    </section>
  );
};

const EvidenceCheckRow: React.FC<{ check: DeliveryEvidenceCheck }> = ({ check }) => (
  <li
    data-testid={`evidence-check-${check.id}`}
    data-status={check.status}
    style={{
      display: "flex",
      gap: 8,
      alignItems: "flex-start",
      padding: "6px 0",
      borderBottom: "1px solid var(--border-color)",
    }}
  >
    <span style={{ marginTop: 2 }}>
      <EvidenceStatusIcon status={check.status} />
    </span>
    <span style={{ flex: 1, minWidth: 0 }}>
      <span style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
        <strong style={{ fontSize: 12.5 }}>{check.label}</strong>
        <span className={evidenceStatusBadgeClass(check.status)}>
          {formatEvidenceStatusLabel(check.status)}
        </span>
      </span>
      <span style={{ display: "block", fontSize: 11.5, color: "var(--text-secondary)" }}>
        {check.summary}
      </span>
    </span>
  </li>
);

const EvidenceDocumentBlock: React.FC<{ document: DeliveryEvidenceResponse["documents"][number] }> = ({
  document,
}) => {
  const evidence: DeliveryEvidenceBlock = document.evidence;
  const performed = evidence.checks.filter(
    (check) => check.status !== "skipped" && check.status !== "unavailable"
  );
  const notPerformed = evidence.checks.filter(
    (check) => check.status === "skipped" || check.status === "unavailable"
  );

  return (
    <div
      data-testid={`evidence-document-${document.deliverable_id}`}
      style={{ border: "1px solid var(--border-color)", borderRadius: 6, padding: 12 }}
    >
      <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
        <strong style={{ fontSize: 13 }}>{document.deliverable_filename}</strong>
        <span className="badge badge-blue">{document.file_format.toUpperCase()}</span>
        <span className={evidenceStatusBadgeClass(evidence.status)}>
          {formatEvidenceStatusLabel(evidence.status)}
        </span>
        <span style={{ fontSize: 11.5, color: "var(--text-muted)" }}>
          {document.source_locale} → {document.target_locale} · Rev r{document.approved_revision_no}
        </span>
      </div>

      {!evidence.available ? (
        <div
          data-testid="evidence-unavailable"
          style={{ marginTop: 8, fontSize: 12, color: "var(--text-secondary)" }}
        >
          <ShieldQuestion size={13} aria-hidden /> {evidence.reason || "No verification evidence is available for this deliverable."}
        </div>
      ) : (
        <>
          <div style={{ marginTop: 6, fontSize: 11.5, color: "var(--text-secondary)" }}>
            {evidence.counts.passed} verified · {evidence.counts.warning} advisory ·{" "}
            {evidence.counts.failed} failed · {evidence.counts.skipped} not applicable ·{" "}
            {evidence.counts.unavailable} not recorded
            {evidence.provenance?.recorded_at ? (
              <>
                {" "}
                · recorded {formatShortDateTime(evidence.provenance.recorded_at)}
              </>
            ) : null}
          </div>

          {performed.length > 0 && (
            <ul
              aria-label={`Recorded checks for ${document.deliverable_filename}`}
              style={{ listStyle: "none", margin: "8px 0 0", padding: 0 }}
            >
              {performed.map((check) => (
                <EvidenceCheckRow key={check.id} check={check} />
              ))}
            </ul>
          )}

          {notPerformed.length > 0 && (
            <details style={{ marginTop: 8 }}>
              <summary style={{ fontSize: 12, cursor: "pointer", color: "var(--text-secondary)" }}>
                Checks not performed for this file type ({notPerformed.length})
              </summary>
              <ul
                aria-label={`Checks not performed for ${document.deliverable_filename}`}
                style={{ listStyle: "none", margin: "6px 0 0", padding: 0 }}
              >
                {notPerformed.map((check) => (
                  <EvidenceCheckRow key={check.id} check={check} />
                ))}
              </ul>
            </details>
          )}
        </>
      )}
    </div>
  );
};

export const DeliveryEvidencePanel: React.FC<{
  packageId: string;
  /** Timestamp of the delivery, shown next to the manifest version. */
  deliveredAt?: string | null;
  /** Manifest version advertised by the handover detail (works for pre-1.1 packages). */
  manifestSchemaVersion?: string;
  /** False when the stored manifest predates schema 1.1. */
  evidenceAvailable?: boolean | null;
}> = ({ packageId, deliveredAt, manifestSchemaVersion, evidenceAvailable }) => {
  const [evidence, setEvidence] = useState<DeliveryEvidenceResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    api
      .getClientHandoverDeliveryEvidence(packageId)
      .then((payload) => {
        if (cancelled) return;
        // Defensive shape check: never render a half-valid payload as evidence.
        if (!payload || !Array.isArray((payload as DeliveryEvidenceResponse).documents)) {
          setError("Verification evidence is unavailable for this delivery.");
          setEvidence(null);
          return;
        }
        setEvidence(payload);
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        setEvidence(null);
        setError(
          err instanceof Error
            ? err.message
            : "Verification evidence could not be loaded for this delivery."
        );
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [packageId]);

  const overall = evidence?.overall_status ?? "unavailable";
  const schemaVersion = evidence?.manifest_schema_version ?? manifestSchemaVersion ?? "1.0";

  return (
    <section
      data-testid="delivery-evidence-panel"
      aria-labelledby="delivery-evidence-heading"
      style={{
        border: "1px solid var(--border-color)",
        borderRadius: 8,
        padding: 14,
        display: "flex",
        flexDirection: "column",
        gap: 10,
      }}
    >
      <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
        <ShieldCheck size={15} aria-hidden />
        <h3 id="delivery-evidence-heading" style={{ fontSize: 13, fontWeight: 700, margin: 0 }}>
          Verification &amp; Integrity Evidence
        </h3>
        <span
          data-testid="evidence-overall-status"
          data-status={overall}
          className={evidenceStatusBadgeClass(overall)}
        >
          <EvidenceStatusIcon status={overall} /> {formatEvidenceStatusLabel(overall)}
        </span>
      </div>

      <div style={{ fontSize: 11.5, color: "var(--text-secondary)" }}>
        Manifest schema {schemaVersion} · Evidence schema{" "}
        {evidence?.evidence_schema_version ?? "—"} · Delivered{" "}
        {formatShortDateTime(evidence?.delivered_at || deliveredAt || null)}
      </div>

      {loading && (
        <div style={{ fontSize: 12, color: "var(--text-secondary)" }}>
          Loading verification evidence…
        </div>
      )}

      {!loading && error && (
        <div
          data-testid="evidence-error"
          className="banner banner-info"
          style={{ margin: 0, alignItems: "flex-start" }}
        >
          <ShieldQuestion size={15} aria-hidden />
          <div>
            <strong>Verification evidence not available.</strong> {error}
          </div>
        </div>
      )}

      {!loading && !error && evidence && (
        <>
          <p
            data-testid="evidence-overall-description"
            style={{ margin: 0, fontSize: 12, color: "var(--text-secondary)" }}
          >
            {describeEvidenceOverall(evidence.overall_status)}
          </p>

          {evidence.attestation && (
            <SignedAttestationSection
              attestation={evidence.attestation}
              deliveryRef={evidence.delivery_ref}
            />
          )}

          {evidenceAvailable === false && (
            <div className="banner banner-info" style={{ margin: 0 }}>
              <ShieldQuestion size={15} aria-hidden />
              <div>
                This package predates manifest schema 1.1, so its stored manifest has no evidence
                summary. The evidence below is read from the delivery&apos;s recorded export
                validation.
              </div>
            </div>
          )}

          <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            {evidence.documents.map((document) => (
              <EvidenceDocumentBlock key={document.deliverable_id} document={document} />
            ))}
          </div>

          <div style={{ fontSize: 11.5, color: "var(--text-secondary)" }}>
            {evidence.summary.documents_with_evidence} of {evidence.summary.documents_total}{" "}
            deliverable(s) carry recorded evidence ·{" "}
            {evidence.package.checks.map((check) => (
              <span key={check.id} data-testid={`evidence-package-${check.id}`}>
                {check.label}: {formatEvidenceStatusLabel(check.status)}.{" "}
              </span>
            ))}
          </div>

          {evidence.notes.length > 0 && (
            <ul
              aria-label="Evidence notes"
              style={{
                margin: 0,
                paddingLeft: 16,
                fontSize: 11,
                color: "var(--text-muted)",
                display: "flex",
                flexDirection: "column",
                gap: 2,
              }}
            >
              {evidence.notes.map((note) => (
                <li key={note}>{note}</li>
              ))}
            </ul>
          )}
        </>
      )}
    </section>
  );
};

/* ═══════════════════════════════════════════════════════════════════════════
   DEDICATED CLIENT HANDOVER WORKSPACE (/handover)
   Strictly sanitized client experience — zero internal notes/comments/discussions
   ═══════════════════════════════════════════════════════════════════════════ */

export const ClientHandoverView: React.FC<{
  currentRole: UserRole;
  userDisplayName: string;
}> = ({ currentRole, userDisplayName }) => {
  const [listData, setListData] = useState<ClientHandoverListResponse | null>(null);
  const [selected, setSelected] = useState<ClientHandoverPackageDto | null>(null);
  const [statusFilter, setStatusFilter] = useState<"all" | "completed" | "pending" | "acknowledged">(
    "all"
  );
  const [search, setSearch] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [ackNote, setAckNote] = useState("");
  const [ackSubmitting, setAckSubmitting] = useState(false);
  const [downloadingKey, setDownloadingKey] = useState<string | null>(null);

  const loadHandovers = useCallback(
    async (preferredId?: string) => {
      setLoading(true);
      try {
        const res = await api.listClientHandoverDeliveries({
          status: statusFilter,
          search: search || undefined,
        });
        setListData(res);
        const targetId = preferredId || selected?.id || res.items[0]?.id;
        if (targetId && res.items.some((i) => i.id === targetId)) {
          const detail = await api.getClientHandoverDelivery(targetId);
          setSelected(detail);
        } else if (res.items[0]) {
          const detail = await api.getClientHandoverDelivery(res.items[0].id);
          setSelected(detail);
        } else {
          setSelected(null);
        }
        setError(null);
      } catch (err) {
        setError(err instanceof Error ? err.message : "Unable to load client deliveries.");
      } finally {
        setLoading(false);
      }
    },
    [statusFilter, search, selected?.id]
  );

  useEffect(() => {
    void loadHandovers();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [statusFilter, search]);

  const handleSelect = async (pkgId: string) => {
    try {
      const detail = await api.getClientHandoverDelivery(pkgId);
      setSelected(detail);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load delivery details.");
    }
  };

  const handleAcknowledge = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selected) return;
    setAckSubmitting(true);
    setError(null);
    setNotice(null);
    try {
      const updated = await api.clientAcknowledgeDelivery(selected.id, {
        acknowledged_by_name: userDisplayName,
        acknowledgement_note: ackNote.trim(),
      });
      setSelected(updated);
      setAckNote("");
      setNotice(`Thank you — receipt and acceptance recorded for ${updated.delivery_ref}.`);
      await loadHandovers(updated.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not record acknowledgement.");
    } finally {
      setAckSubmitting(false);
    }
  };

  const handleDownload = async (key: string, fn: () => Promise<unknown>) => {
    setDownloadingKey(key);
    setError(null);
    try {
      await fn();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Download failed.");
    } finally {
      setDownloadingKey(null);
    }
  };

  const items = listData?.items || [];

  return (
    <div className="page-container" data-testid="client-handover-view">
      <div className="page-header">
        <div>
          <h1 className="page-title">Client Handover &amp; Deliverables Portal</h1>
          <p className="page-subtitle">
            Verified translation deliverables, structured handover manifests, and formal delivery acceptance.
          </p>
        </div>
      </div>

      {currentRole !== "client" && (
        <div className="banner banner-info">
          <ShieldCheck size={15} />
          <div>
            <strong>Client Portal View ({currentRole.toUpperCase()} Preview):</strong> Displaying strictly
            client-authorized handover fields. Internal reviewer discussions, tracked changes, and internal PM
            notes are never exposed here.
          </div>
        </div>
      )}

      {error && (
        <div className="banner banner-error">
          <AlertCircle size={15} />
          <div>{error}</div>
        </div>
      )}
      {notice && (
        <div className="banner banner-info">
          <CheckCircle2 size={15} />
          <div>{notice}</div>
        </div>
      )}

      {listData && (
        <div className="kpi-grid">
          <div className="kpi-card">
            <div className="kpi-label">
              <span>Authorized Packages</span>
              <Package size={14} />
            </div>
            <div className="kpi-value">{listData.summary.total}</div>
            <div className="kpi-meta">Total completed &amp; scheduled handovers</div>
          </div>
          <div className="kpi-card">
            <div className="kpi-label">
              <span>Awaiting Acceptance</span>
              <Send size={14} />
            </div>
            <div className="kpi-value">{listData.summary.awaiting_acknowledgement}</div>
            <div className="kpi-meta">Ready for download &amp; sign-off</div>
          </div>
          <div className="kpi-card">
            <div className="kpi-label">
              <span>Accepted &amp; Acknowledged</span>
              <CheckCircle2 size={14} />
            </div>
            <div className="kpi-value">{listData.summary.acknowledged}</div>
            <div className="kpi-meta">Confirmed handover receipts</div>
          </div>
          <div className="kpi-card">
            <div className="kpi-label">
              <span>Scheduled / Pending</span>
              <Clock size={14} />
            </div>
            <div className="kpi-value">{listData.summary.pending_handover}</div>
            <div className="kpi-meta">Queued for final release</div>
          </div>
        </div>
      )}

      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          gap: 12,
          flexWrap: "wrap",
          marginBottom: 14,
        }}
      >
        <div className="tabs-bar" role="tablist" style={{ marginBottom: 0 }}>
          {(
            [
              ["all", "All Deliveries"],
              ["completed", "Completed Deliveries"],
              ["pending", "Pending Handovers"],
              ["acknowledged", "Acknowledged"],
            ] as const
          ).map(([val, label]) => (
            <button
              key={val}
              type="button"
              role="tab"
              aria-selected={statusFilter === val}
              className={`tab-btn ${statusFilter === val ? "active" : ""}`}
              onClick={() => setStatusFilter(val)}
            >
              {label}
            </button>
          ))}
        </div>
        <div style={{ position: "relative", minWidth: 240 }}>
          <Search
            size={14}
            style={{ position: "absolute", left: 10, top: 10, color: "var(--text-muted)" }}
          />
          <input
            className="input"
            style={{ paddingLeft: 30 }}
            placeholder="Search reference or project…"
            aria-label="Search client deliveries"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        </div>
      </div>

      {loading ? (
        <div className="card">
          <div className="card-body" style={{ color: "var(--text-secondary)" }}>
            Loading authorized client deliveries…
          </div>
        </div>
      ) : items.length === 0 ? (
        <div className="card">
          <div className="card-body" style={{ padding: 28, textAlign: "center" }}>
            <Package size={28} style={{ color: "var(--text-muted)", marginBottom: 8 }} />
            <div style={{ fontWeight: 600, marginBottom: 4 }}>No Authorized Deliveries</div>
            <div style={{ fontSize: 12.5, color: "var(--text-secondary)" }}>
              Completed and scheduled delivery packages assigned to your organisation and projects will appear here.
            </div>
          </div>
        </div>
      ) : (
        <div
          style={{
            display: "grid",
            gridTemplateColumns: selected ? "minmax(320px, 400px) 1fr" : "1fr",
            gap: 16,
            alignItems: "start",
          }}
        >
          <div className="card">
            <div className="card-header">
              <h2 className="card-title">Deliveries ({items.length})</h2>
            </div>
            <div style={{ display: "flex", flexDirection: "column" }}>
              {items.map((item) => {
                const active = selected?.id === item.id;
                return (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => void handleSelect(item.id)}
                    style={{
                      textAlign: "left",
                      padding: "12px 14px",
                      background: active ? "rgba(37, 99, 235, 0.06)" : "transparent",
                      border: "none",
                      borderLeft: active
                        ? "3px solid var(--brand-primary, #2563eb)"
                        : "3px solid transparent",
                      borderBottom: "1px solid var(--border-color)",
                      cursor: "pointer",
                    }}
                  >
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                      <strong style={{ fontSize: 13 }}>
                        {item.delivery_ref}
                        {item.revision_number > 1 ? ` (R${item.revision_number})` : ""}
                      </strong>
                      <span className={deliveryStatusBadgeClass(item.status)}>
                        {formatDeliveryStatusLabel(item.status)}
                      </span>
                    </div>
                    <div style={{ fontSize: 12.5, fontWeight: 500, marginTop: 3 }}>{item.title}</div>
                    <div style={{ fontSize: 11.5, color: "var(--text-secondary)", marginTop: 3 }}>
                      {item.project_name} · {item.source_locale} → {item.target_locale} ·{" "}
                      {item.document_count} file(s)
                    </div>
                  </button>
                );
              })}
            </div>
          </div>

          {selected && (
            <div className="card" data-testid="client-handover-detail">
              <div className="card-header" style={{ flexWrap: "wrap", gap: 10 }}>
                <div>
                  <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                    <h2 className="card-title" style={{ margin: 0 }}>
                      {selected.delivery_ref} — {selected.title}
                    </h2>
                    <span className={deliveryStatusBadgeClass(selected.status)}>
                      {formatDeliveryStatusLabel(selected.status)}
                    </span>
                  </div>
                  <div style={{ fontSize: 12, color: "var(--text-secondary)", marginTop: 3 }}>
                    Project: <strong>{selected.project_name}</strong> · Language Pair:{" "}
                    <strong>
                      {selected.source_locale} → {selected.target_locale}
                    </strong>{" "}
                    · Delivered: {formatShortDateTime(selected.delivered_at || selected.ready_at)}
                  </div>
                </div>

                {selected.download_url && (
                  <div style={{ display: "flex", gap: 6 }}>
                    <button
                      type="button"
                      className="btn btn-primary btn-xs"
                      disabled={downloadingKey === `pkg:${selected.id}`}
                      onClick={() =>
                        void handleDownload(`pkg:${selected.id}`, () =>
                          api.downloadDeliveryPackageZip(
                            selected.id,
                            selected.package_filename || undefined
                          )
                        )
                      }
                    >
                      <Download size={12} /> Download Complete Package (.zip)
                    </button>
                    {selected.manifest_url && (
                      <button
                        type="button"
                        className="btn btn-xs"
                        disabled={downloadingKey === `man:${selected.id}`}
                        onClick={() =>
                          void handleDownload(`man:${selected.id}`, () =>
                            api.downloadDeliveryManifest(selected.id, selected.delivery_ref)
                          )
                        }
                      >
                        <FileText size={12} /> Manifest
                      </button>
                    )}
                  </div>
                )}
              </div>

              <div className="card-body" style={{ display: "flex", flexDirection: "column", gap: 14 }}>
                {(selected.supersedes_delivery_ref || selected.superseded_by_delivery_ref) && (
                  <div className="banner banner-info">
                    <GitBranch size={15} />
                    <div>
                      {selected.supersedes_delivery_ref && (
                        <div>
                          Updated delivery superseding <code>{selected.supersedes_delivery_ref}</code>
                          {selected.revision_reason ? ` — ${selected.revision_reason}` : ""}
                        </div>
                      )}
                      {selected.superseded_by_delivery_ref && (
                        <div>
                          Note: A newer revision package (<code>{selected.superseded_by_delivery_ref}</code>) is
                          available.
                        </div>
                      )}
                    </div>
                  </div>
                )}

                {selected.status === "ready" && (
                  <div className="banner banner-info">
                    <Clock size={15} />
                    <div>
                      <strong>Scheduled Handover:</strong> This package has passed internal verification and is
                      queued for final release. Downloads will unlock automatically once marked Delivered.
                    </div>
                  </div>
                )}

                {selected.delivery_notes && (
                  <div
                    style={{
                      padding: 12,
                      borderRadius: 6,
                      background: "var(--surface-subtle, #f8fafc)",
                      border: "1px solid var(--border-color)",
                      fontSize: 12.5,
                    }}
                  >
                    <div style={{ fontWeight: 600, marginBottom: 4 }}>
                      Delivery Notes &amp; Handover Instructions
                    </div>
                    <div style={{ whiteSpace: "pre-wrap" }}>{selected.delivery_notes}</div>
                  </div>
                )}

                {/* Phase 14 — Verification & Integrity Evidence (read-only) */}
                <DeliveryEvidencePanel
                  packageId={selected.id}
                  deliveredAt={selected.delivered_at || selected.ready_at}
                  manifestSchemaVersion={selected.manifest_schema_version}
                  evidenceAvailable={selected.evidence_available}
                />

                {/* Deliverables Table */}
                <div>
                  <h3 style={{ fontSize: 13, fontWeight: 600, marginBottom: 6 }}>
                    Deliverable Documents ({selected.deliverables.length})
                  </h3>
                  <div className="data-table-wrap">
                    <table className="data-table">
                      <thead>
                        <tr>
                          <th>Document Name</th>
                          <th>Languages</th>
                          <th>Format &amp; Revision</th>
                          <th>SHA-256 Checksum</th>
                          <th style={{ textAlign: "right" }}>Download</th>
                        </tr>
                      </thead>
                      <tbody>
                        {selected.deliverables.map((d) => (
                          <tr key={d.id}>
                            <td>
                              <div style={{ fontWeight: 600 }}>{d.deliverable_filename}</div>
                              <div style={{ fontSize: 11.5, color: "var(--text-secondary)" }}>
                                Source: {d.original_filename} · {d.total_words.toLocaleString()} words
                              </div>
                            </td>
                            <td>
                              {d.source_locale} → {d.target_locale}
                            </td>
                            <td>
                              <span className="badge badge-blue">{d.file_format.toUpperCase()}</span> · v
                              {d.version_number} (Rev r{d.approved_revision_no})
                            </td>
                            <td>
                              <code>{d.sha256.slice(0, 12)}</code>
                            </td>
                            <td style={{ textAlign: "right" }}>
                              {d.download_url ? (
                                <button
                                  type="button"
                                  className="btn btn-primary btn-xs"
                                  disabled={downloadingKey === `item:${d.id}`}
                                  onClick={() =>
                                    void handleDownload(`item:${d.id}`, () =>
                                      api.downloadArtifact(d.download_url!, d.deliverable_filename)
                                    )
                                  }
                                >
                                  <Download size={11} /> Download
                                </button>
                              ) : (
                                <span style={{ fontSize: 11.5, color: "var(--text-muted)" }}>
                                  Pending Release
                                </span>
                              )}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>

                {/* Supporting Files */}
                {selected.supporting_files.length > 0 && (
                  <div>
                    <h3 style={{ fontSize: 13, fontWeight: 600, marginBottom: 6 }}>
                      Supporting Handover Files ({selected.supporting_files.length})
                    </h3>
                    <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                      {selected.supporting_files.map((sf) => (
                        <div
                          key={sf.id}
                          style={{
                            display: "flex",
                            justifyContent: "space-between",
                            alignItems: "center",
                            padding: "8px 12px",
                            border: "1px solid var(--border-color)",
                            borderRadius: 6,
                            fontSize: 12.5,
                          }}
                        >
                          <span>
                            <strong>{sf.filename}</strong> ({formatBytes(sf.size_bytes)})
                          </span>
                          {sf.download_url && (
                            <button
                              type="button"
                              className="btn btn-xs"
                              onClick={() =>
                                void handleDownload(`supp:${sf.id}`, () =>
                                  api.downloadArtifact(sf.download_url!, sf.filename)
                                )
                              }
                            >
                              <Download size={11} /> Download
                            </button>
                          )}
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                {/* Client Acceptance & Acknowledgement */}
                {selected.status === "acknowledged" && (
                  <div className="banner banner-info">
                    <CheckCircle2 size={15} />
                    <div>
                      <strong>Accepted &amp; Acknowledged:</strong> Confirmed by{" "}
                      {selected.acknowledged_by_name} on {formatShortDateTime(selected.acknowledged_at)}
                      {selected.acknowledgement_note ? ` — “${selected.acknowledgement_note}”` : ""}
                    </div>
                  </div>
                )}

                {selected.can_acknowledge && selected.status === "delivered" && (
                  <form
                    onSubmit={handleAcknowledge}
                    style={{
                      padding: 14,
                      borderRadius: 8,
                      border: "1px solid rgba(16, 185, 129, 0.45)",
                      background: "rgba(16, 185, 129, 0.05)",
                      display: "flex",
                      flexDirection: "column",
                      gap: 8,
                    }}
                  >
                    <div style={{ fontWeight: 700, fontSize: 13, display: "flex", alignItems: "center", gap: 6 }}>
                      <CheckCircle2 size={15} style={{ color: "#059669" }} /> Acknowledge &amp; Accept Delivery
                    </div>
                    <div style={{ fontSize: 12, color: "var(--text-secondary)" }}>
                      Confirm receipt and acceptance of verified deliverables in{" "}
                      <strong>{selected.delivery_ref}</strong> as <strong>{userDisplayName}</strong>.
                    </div>
                    <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                      <input
                        className="input"
                        style={{ flex: 1, minWidth: 240 }}
                        placeholder="Optional acceptance note or reference…"
                        aria-label="Client acceptance note"
                        value={ackNote}
                        onChange={(e) => setAckNote(e.target.value)}
                      />
                      <button type="submit" className="btn btn-primary btn-sm" disabled={ackSubmitting}>
                        <CheckCircle2 size={13} />{" "}
                        {ackSubmitting ? "Recording Acceptance…" : "Acknowledge & Accept Delivery"}
                      </button>
                    </div>
                  </form>
                )}

                {/* Client-Visible Handover Timeline */}
                {selected.timeline && selected.timeline.length > 0 && (
                  <div>
                    <h3 style={{ fontSize: 13, fontWeight: 600, marginBottom: 6 }}>Handover Timeline</h3>
                    <div
                      style={{
                        border: "1px solid var(--border-color)",
                        borderRadius: 6,
                        padding: 10,
                        display: "flex",
                        flexDirection: "column",
                        gap: 6,
                      }}
                    >
                      {selected.timeline.map((ev) => (
                        <div
                          key={ev.id}
                          style={{ fontSize: 12, display: "flex", justifyContent: "space-between", gap: 12 }}
                        >
                          <span>{ev.summary}</span>
                          <span style={{ color: "var(--text-muted)", whiteSpace: "nowrap" }}>
                            {formatShortDateTime(ev.created_at)}
                          </span>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
};
