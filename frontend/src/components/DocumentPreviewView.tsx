import React, { useCallback, useEffect, useState } from "react";
import {
  ArrowLeft,
  CheckCircle2,
  Columns2,
  Download,
  Edit3,
  FileCheck2,
  FileText,
  Layers,
  ShieldCheck,
} from "lucide-react";
import { api, downloadAuthenticatedFile } from "../api/client";
import { useRouter } from "../router";
import { resolveFormatExtension } from "../types/cat";
import type { ExportDocxResponse, VerifiedDocumentPreview } from "../types/cat";

interface DocumentPreviewViewProps {
  projectId: string;
  documentId: string;
}

export const DocumentPreviewView: React.FC<DocumentPreviewViewProps> = ({
  projectId,
  documentId,
}) => {
  const { navigate } = useRouter();
  const [preview, setPreview] = useState<VerifiedDocumentPreview | null>(null);
  const [mode, setMode] = useState<"target_flow" | "comparison" | "structure">("target_flow");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [exporting, setExporting] = useState(false);
  const [downloading, setDownloading] = useState(false);
  const [exportRes, setExportRes] = useState<ExportDocxResponse | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      // Single atomic verified preview call (DEF-001 root-cause fix)
      const data = await api.getDocumentPreview(documentId);
      setPreview(data);
      setError(null);
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Document preview could not be loaded or artifact verification failed."
      );
    } finally {
      setLoading(false);
    }
  }, [documentId]);

  useEffect(() => {
    void load();
  }, [load]);

  const handleExport = async () => {
    setExporting(true);
    setActionError(null);
    try {
      const res = await api.exportDocx(documentId, false);
      setExportRes(res);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Export failed.");
    } finally {
      setExporting(false);
    }
  };

  const docExt = resolveFormatExtension(preview?.format, preview?.filename);

  const handleDownloadExport = async () => {
    if (!exportRes) return;
    setDownloading(true);
    setActionError(null);
    try {
      await downloadAuthenticatedFile(exportRes.download_url, {
        fallbackFilename: exportRes.export_filename,
        expectedExtension: resolveFormatExtension(
          exportRes.export_format ?? preview?.format,
          exportRes.export_filename || preview?.filename
        ),
      });
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Download failed.");
    } finally {
      setDownloading(false);
    }
  };

  if (loading) {
    return (
      <div className="page-container">
        Verifying source OOXML artifact & constructing structural preview…
      </div>
    );
  }

  if (error || !preview) {
    return (
      <div className="page-container">
        <div className="banner banner-error">
          <div>
            <strong>Preview Diagnostic:</strong> {error || "Preview unavailable."}
          </div>
          <button
            type="button"
            className="btn btn-xs"
            onClick={() => navigate(`/projects/${projectId}`)}
          >
            Back to Project
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="page-container">
      <div className="page-header">
        <div>
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <button
              type="button"
              className="btn btn-xs"
              onClick={() => navigate(`/projects/${projectId}`)}
            >
              <ArrowLeft size={12} /> Project
            </button>
            <h1 className="page-title">{preview.filename}</h1>
            <span className="badge badge-blue">v{preview.version_number}</span>
            <span className="badge badge-success">
              <ShieldCheck size={12} /> SHA-256 Artifact Verified
            </span>
          </div>
          <p className="page-subtitle">
            {preview.source_locale} → {preview.target_locale} · {preview.summary.translated_segments} /{" "}
            {preview.summary.total_segments} segments translated ({preview.summary.completion_pct}% confirmed)
          </p>
        </div>

        <div style={{ display: "flex", gap: 8 }}>
          <button
            type="button"
            className="btn"
            onClick={() =>
              navigate(`/projects/${projectId}/documents/${preview.document_id}/editor`)
            }
          >
            <Edit3 size={14} /> Open in CAT Editor
          </button>
          <button
            type="button"
            className="btn btn-primary"
            disabled={exporting}
            onClick={handleExport}
          >
            <FileCheck2 size={14} />{" "}
            {exporting ? "Reconstructing…" : `Export Validated ${docExt}`}
          </button>
        </div>
      </div>

      {actionError && <div className="banner banner-error">{actionError}</div>}

      {exportRes && (
        <div className="banner banner-success">
          <span>
            <CheckCircle2 size={14} /> Validated <code>{exportRes.export_filename}</code> (
            {(exportRes.validation.xml_parts_checked ??
              exportRes.validation.checked_xml_parts) !== undefined
              ? `${
                  exportRes.validation.xml_parts_checked ??
                  exportRes.validation.checked_xml_parts
                } XML parts verified`
              : "structural integrity verified"}
            ).
          </span>
          <button
            type="button"
            data-testid="preview-download-docx-btn"
            className="btn btn-primary btn-xs"
            disabled={downloading}
            onClick={() => void handleDownloadExport()}
          >
            <Download size={12} /> Download {docExt}
          </button>
        </div>
      )}

      {/* Mode Switcher */}
      <div className="tabs-bar" role="tablist">
        <button
          type="button"
          role="tab"
          aria-selected={mode === "target_flow"}
          className={`tab-btn ${mode === "target_flow" ? "active" : ""}`}
          onClick={() => setMode("target_flow")}
        >
          <FileText size={14} /> Reconstructed Target Flow
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={mode === "comparison"}
          className={`tab-btn ${mode === "comparison" ? "active" : ""}`}
          onClick={() => setMode("comparison")}
        >
          <Columns2 size={14} /> Side-by-Side Source / Target Comparison
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={mode === "structure"}
          className={`tab-btn ${mode === "structure" ? "active" : ""}`}
          onClick={() => setMode("structure")}
        >
          <Layers size={14} />{" "}
          {["docx", "xlsx", "pptx"].includes((preview.format || "docx").toLowerCase())
            ? `OOXML Package & Part Integrity (${preview.artifact_verification.part_inventory.length})`
            : `Source Artifact & Structure Integrity (${preview.artifact_verification.part_inventory.length})`}
        </button>
      </div>

      {/* MODE 1: FORMATTED TARGET RECONSTRUCTION SHEET */}
      {mode === "target_flow" && (
        <div className="preview-paper" dir={preview.target_rtl ? "rtl" : "ltr"}>
          {preview.blocks.map((block) => {
            const textContent = block.segments.map((seg) => (
              <span
                key={seg.segment_id}
                onClick={() =>
                  navigate(
                    `/projects/${projectId}/documents/${preview.document_id}/editor?seg=${seg.ordinal}`
                  )
                }
                title={`Segment #${seg.ordinal} (${seg.status}) — Click to edit in CAT Editor`}
                style={{
                  cursor: "pointer",
                  padding: "1px 2px",
                  borderRadius: 3,
                  background: seg.has_blocking_qa
                    ? "var(--danger-bg)"
                    : !seg.is_translated
                      ? "var(--warning-bg)"
                      : "transparent",
                }}
              >
                {seg.display_plain}{" "}
              </span>
            ));

            const isPrimaryFlow = [
              "body",
              "markdown",
              "xml_body",
              "slide",
              "worksheet",
              "json",
              "table",
            ].includes(block.story_kind);

            if (!isPrimaryFlow) {
              return (
                <div
                  key={block.node_id}
                  style={{
                    margin: "8px 0",
                    padding: "6px 10px",
                    borderLeft: "3px solid var(--blue-600)",
                    background: "var(--bg-subtle)",
                    fontSize: 12.5,
                  }}
                >
                  <span className="badge" style={{ marginRight: 6 }}>
                    {block.story_kind}
                  </span>
                  {textContent}
                </div>
              );
            }

            if (block.block_kind === "heading") {
              const lvl = block.heading_level || 1;
              const fontSize = lvl === 1 ? 21 : lvl === 2 ? 17 : 15;
              return (
                <div
                  key={block.node_id}
                  style={{
                    fontSize,
                    fontWeight: 700,
                    margin: "16px 0 8px",
                    color: "var(--navy-900)",
                  }}
                >
                  {textContent}
                </div>
              );
            }

            if (block.block_kind === "table_cell" && block.table_coords) {
              return (
                <div
                  key={block.node_id}
                  style={{
                    padding: "7px 10px",
                    border: "1px solid var(--border-strong)",
                    background: "#fafbfd",
                    marginBottom: 4,
                    fontSize: 13,
                  }}
                >
                  <span
                    dir="ltr"
                    style={{
                      fontSize: 10,
                      color: "var(--text-muted)",
                      marginRight: 8,
                      fontFamily: "var(--font-mono)",
                    }}
                  >
                    [Table {block.table_coords.table_index + 1} · R{block.table_coords.row_index + 1}C
                    {block.table_coords.cell_index + 1}]
                  </span>
                  {textContent}
                </div>
              );
            }

            if (block.block_kind === "list_item") {
              return (
                <div
                  key={block.node_id}
                  style={{ margin: "4px 0", paddingInlineStart: 18, fontSize: 13.5 }}
                >
                  • {textContent}
                </div>
              );
            }

            return (
              <p key={block.node_id} style={{ margin: "0 0 10px", fontSize: 13.5, lineHeight: 1.65 }}>
                {textContent}
              </p>
            );
          })}
        </div>
      )}

      {/* MODE 2: SIDE-BY-SIDE SOURCE / TARGET STRUCTURAL COMPARISON */}
      {mode === "comparison" && (
        <div className="card">
          <div className="data-table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th style={{ width: 64 }}>Seg #</th>
                  <th style={{ width: 110 }}>Structure</th>
                  <th>Source ({preview.source_locale})</th>
                  <th>Target ({preview.target_locale})</th>
                  <th style={{ width: 100 }}>Status</th>
                </tr>
              </thead>
              <tbody>
                {preview.blocks.flatMap((b) =>
                  b.segments.map((seg) => (
                    <tr
                      key={seg.segment_id}
                      style={{ cursor: "pointer" }}
                      onClick={() =>
                        navigate(
                          `/projects/${projectId}/documents/${preview.document_id}/editor?seg=${seg.ordinal}`
                        )
                      }
                    >
                      <td style={{ fontFamily: "var(--font-mono)" }}>#{seg.ordinal}</td>
                      <td>
                        <span className="badge">{b.block_kind}</span>
                      </td>
                      <td dir={preview.source_rtl ? "rtl" : "ltr"}>{seg.source_plain}</td>
                      <td
                        dir={preview.target_rtl ? "rtl" : "ltr"}
                        style={{
                          color: seg.is_translated ? "var(--text-primary)" : "var(--text-muted)",
                          fontStyle: seg.is_translated ? "normal" : "italic",
                        }}
                      >
                        {seg.is_translated ? seg.target_plain : "Untranslated (falls back to source)"}
                      </td>
                      <td>
                        <span
                          className={
                            seg.status === "confirmed" || seg.status === "reviewed" || seg.status === "locked"
                              ? "badge badge-success"
                              : "badge"
                          }
                        >
                          {seg.status}
                        </span>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* MODE 3: PACKAGE & ARTIFACT VERIFICATION */}
      {mode === "structure" && (
        <div className="card">
          <div className="card-header">
            <h2 className="card-title">
              {["docx", "xlsx", "pptx"].includes((preview.format || "docx").toLowerCase())
                ? "Verified Source OOXML Package Inventory"
                : "Verified Source Artifact Inventory"}
            </h2>
            <span className="badge badge-success">
              SHA-256: {preview.artifact_verification.sha256.slice(0, 16)}… (
              {preview.artifact_verification.size_bytes.toLocaleString()} bytes)
            </span>
          </div>
          <div className="data-table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Part / File Path</th>
                  <th>Content Type / Role</th>
                  <th>Preservation Policy</th>
                </tr>
              </thead>
              <tbody>
                {preview.artifact_verification.part_inventory.map((part, idx) => (
                  <tr key={`${part.part_name}-${idx}`}>
                    <td>
                      <code>{part.part_name}</code>
                    </td>
                    <td>
                      {part.content_type ||
                        part.role ||
                        (["docx", "xlsx", "pptx"].includes((preview.format || "docx").toLowerCase())
                          ? "OOXML Package Part"
                          : preview.artifact_verification.media_type)}
                    </td>
                    <td>
                      {part.translatable ? (
                        <span className="badge badge-blue">Segmented & Reconstructed</span>
                      ) : (
                        <span className="badge badge-success">Preserved Byte-Identical</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
};
