import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  ArrowLeft,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Columns2,
  Cpu,
  Download,
  Edit3,
  Eye,
  FileCheck2,
  FileText,
  Info,
  Layers,
  Loader2,
  RefreshCw,
  ShieldCheck,
  Type,
  ZoomIn,
  ZoomOut,
} from "lucide-react";
import { api, downloadAuthenticatedFile, fetchAuthenticatedBlob } from "../api/client";
import { useRouter } from "../router";
import {
  formatDeliverableActionLabel,
  resolveFormatExtension,
} from "../types/cat";
import type {
  DocumentVisualPreviewState,
  ExportDocxResponse,
  PdfDocumentStateResponse,
  VerifiedDocumentPreview,
  VisualFormatCapabilityDto,
} from "../types/cat";

interface DocumentPreviewViewProps {
  projectId: string;
  documentId: string;
}

type PreviewTabMode = "target_flow" | "comparison" | "structure" | "visual_layout";

const ZOOM_PRESETS = [75, 100, 125, 150, 200] as const;

const FALLBACK_UNSUPPORTED_FORMATS = new Set(["xml", "md", "markdown", "json"]);

function resolveInitialCapability(
  preview: VerifiedDocumentPreview | null,
  visualState: DocumentVisualPreviewState | null
): VisualFormatCapabilityDto | null {
  if (visualState?.capability) return visualState.capability;
  if (preview?.visual_preview_capability) return preview.visual_preview_capability;
  if (!preview) return null;
  const fmt = (preview.format || "docx").toLowerCase();
  if (fmt === "pdf") {
    return {
      format: "pdf",
      support_status: "unsupported",
      supported: false,
      adapter_id: null,
      fidelity_tier: 1,
      fidelity_label: "Direct PDF Source Page Context Active (Deliverable: Reflowed Translated-DOCX)",
      honest_explanation:
        "PDF source pages render directly via bounded PDFium rasterization with bounding-box overlays. Translated deliverable exports as an editable reflowed WordprocessingML (.docx).",
    };
  }
  if (FALLBACK_UNSUPPORTED_FORMATS.has(fmt)) {
    return {
      format: fmt,
      support_status: "unsupported",
      supported: false,
      adapter_id: null,
      fidelity_tier: 1,
      fidelity_label: "Unsupported for Tier-2 Visual Rendering (Tier-1 Structural Preview Active)",
      honest_explanation:
        "This structured/plain-text format has no authoritative visual page geometry for LibreOffice rendering; use the verified Tier-1 Structural Preview.",
    };
  }
  return {
    format: fmt,
    support_status: fmt === "html" ? "supported_via_adapter" : "supported_native",
    supported: true,
    adapter_id: fmt === "html" ? "html-offline-sanitized-v1" : null,
    fidelity_tier: 2,
    fidelity_label:
      fmt === "html"
        ? "Tier 2 — Sanitized Offline Print Adapter"
        : "Tier 2 — Visual Layout Preview (Headless LibreOffice)",
    honest_explanation:
      "Rendered via isolated headless LibreOffice worker into PDF and rasterized page PNGs.",
  };
}

export const DocumentPreviewView: React.FC<DocumentPreviewViewProps> = ({
  projectId,
  documentId,
}) => {
  const { navigate, searchParams } = useRouter();
  const initialTab: PreviewTabMode =
    searchParams.get("tab") === "visual" ? "visual_layout" : "target_flow";

  const [preview, setPreview] = useState<VerifiedDocumentPreview | null>(null);
  const [mode, setMode] = useState<PreviewTabMode>(initialTab);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [exporting, setExporting] = useState(false);
  const [downloading, setDownloading] = useState(false);
  const [exportRes, setExportRes] = useState<ExportDocxResponse | null>(null);

  // Tier-2 Visual Preview state
  const [visualMode, setVisualMode] = useState<"target" | "source">("target");
  const [visualState, setVisualState] = useState<DocumentVisualPreviewState | null>(null);
  const [visualLoading, setVisualLoading] = useState(false);
  const [visualTriggering, setVisualTriggering] = useState(false);
  const [visualError, setVisualError] = useState<string | null>(null);
  const [activePage, setActivePage] = useState<number>(() => {
    const p = Number(searchParams.get("page") || "1");
    return Number.isFinite(p) && p >= 1 ? p : 1;
  });
  const highlightedSegOrd = Number(searchParams.get("seg") || "0") || null;
  const [zoomPct, setZoomPct] = useState<number | "fit">("fit");
  const [pageBlobUrls, setPageBlobUrls] = useState<Record<string, string>>({});
  const [pageImageLoading, setPageImageLoading] = useState(false);
  const [downloadingPdf, setDownloadingPdf] = useState(false);
  const [pdfState, setPdfState] = useState<PdfDocumentStateResponse | null>(null);
  const [pdfStateLoading, setPdfStateLoading] = useState(false);
  const [showPdfOverlays, setShowPdfOverlays] = useState(true);
  const [reprocessMode, setReprocessMode] = useState<"ocr" | "hybrid">("ocr");
  const [reprocessLangs, setReprocessLangs] = useState("");
  const [reprocessingPdf, setReprocessingPdf] = useState(false);
  const createdObjectUrlsRef = useRef<Record<string, string>>({});

  // Revoke any created Blob object URLs on unmount to avoid browser memory leaks
  useEffect(() => {
    const refMap = createdObjectUrlsRef;
    return () => {
      Object.values(refMap.current).forEach((url) => {
        if (typeof URL.revokeObjectURL === "function") {
          URL.revokeObjectURL(url);
        }
      });
      refMap.current = {};
    };
  }, []);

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

  const loadVisualState = useCallback(
    async (targetMode: "target" | "source", silent = false) => {
      if (!silent) {
        setVisualLoading(true);
      }
      try {
        const state = await api.getDocumentVisualPreview(documentId, targetMode);
        setVisualState(state);
        setVisualError(null);
        const pageTotal = state.latest_render?.pages?.length || 0;
        if (pageTotal > 0) {
          setActivePage((prev) => (prev >= 1 && prev <= pageTotal ? prev : 1));
        } else {
          setActivePage(1);
        }
      } catch (err) {
        setVisualError(
          err instanceof Error ? err.message : "Could not load Tier-2 visual preview status."
        );
      } finally {
        if (!silent) {
          setVisualLoading(false);
        }
      }
    },
    [documentId]
  );

  const isPdfDocument = (preview?.format || "").toLowerCase() === "pdf";

  const loadPdfContextState = useCallback(async () => {
    setPdfStateLoading(true);
    try {
      const state = await api.getDocumentPdfState(documentId);
      setPdfState(state);
      setVisualError(null);
      const total = state.pages.length || 1;
      setActivePage((prev) => (prev >= 1 && prev <= total ? prev : 1));
    } catch (err) {
      setVisualError(
        err instanceof Error ? err.message : "Could not load PDF extraction state."
      );
    } finally {
      setPdfStateLoading(false);
    }
  }, [documentId]);

  useEffect(() => {
    if (mode === "visual_layout" && preview) {
      if (isPdfDocument) {
        void loadPdfContextState();
      } else {
        void loadVisualState(visualMode);
      }
    }
  }, [mode, preview, isPdfDocument, visualMode, loadVisualState, loadPdfContextState]);

  const activePdfPageMeta =
    isPdfDocument && pdfState
      ? pdfState.pages.find((p) => p.page_number === activePage) ?? pdfState.pages[0] ?? null
      : null;

  useEffect(() => {
    if (mode !== "visual_layout" || !isPdfDocument || !activePdfPageMeta) return;
    const cacheKey = `pdfsrc:${documentId}:${activePdfPageMeta.page_number}:${pdfState?.source_sha256 || ""}`;
    if (createdObjectUrlsRef.current[cacheKey]) {
      setPageBlobUrls((prev) =>
        prev[cacheKey] ? prev : { ...prev, [cacheKey]: createdObjectUrlsRef.current[cacheKey] }
      );
      return;
    }

    let cancelled = false;
    setPageImageLoading(true);
    void (async () => {
      try {
        const blob = await fetchAuthenticatedBlob(activePdfPageMeta.preview_image_url);
        if (cancelled) return;
        const objUrl = URL.createObjectURL(blob);
        createdObjectUrlsRef.current[cacheKey] = objUrl;
        setPageBlobUrls((prev) => ({ ...prev, [cacheKey]: objUrl }));
      } catch (err) {
        if (!cancelled) {
          setVisualError(
            err instanceof Error ? err.message : "Failed to load PDF source page image."
          );
        }
      } finally {
        if (!cancelled) {
          setPageImageLoading(false);
        }
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [mode, isPdfDocument, documentId, activePdfPageMeta, pdfState?.source_sha256]);

  // Poll while a visual render job is queued or running
  const renderStatus = visualState?.latest_render?.status;
  useEffect(() => {
    if (mode !== "visual_layout") return;
    if (renderStatus !== "queued" && renderStatus !== "running") return;

    const timer = window.setInterval(() => {
      void loadVisualState(visualMode, true);
    }, 1200);
    return () => window.clearInterval(timer);
  }, [mode, visualMode, renderStatus, loadVisualState]);

  // Load authenticated PNG blob for active page (and prefetch thumbnails if small)
  const latestRender = visualState?.latest_render ?? null;
  const activePageMeta =
    latestRender?.status === "succeeded"
      ? latestRender.pages.find((p) => p.page_number === activePage) ?? latestRender.pages[0] ?? null
      : null;

  useEffect(() => {
    if (mode !== "visual_layout" || !activePageMeta) return;
    const cacheKey = `${latestRender?.render_id}:${activePageMeta.page_number}:${activePageMeta.sha256}`;
    if (createdObjectUrlsRef.current[cacheKey]) {
      setPageBlobUrls((prev) =>
        prev[cacheKey] ? prev : { ...prev, [cacheKey]: createdObjectUrlsRef.current[cacheKey] }
      );
      return;
    }

    let cancelled = false;
    setPageImageLoading(true);
    void (async () => {
      try {
        const blob = await fetchAuthenticatedBlob(activePageMeta.image_url);
        if (cancelled) return;
        const objUrl = URL.createObjectURL(blob);
        createdObjectUrlsRef.current[cacheKey] = objUrl;
        setPageBlobUrls((prev) => ({ ...prev, [cacheKey]: objUrl }));
      } catch (err) {
        if (!cancelled) {
          setVisualError(
            err instanceof Error ? err.message : "Failed to load rendered page image."
          );
        }
      } finally {
        if (!cancelled) {
          setPageImageLoading(false);
        }
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [mode, latestRender?.render_id, activePageMeta]);

  const handleRequestVisualRender = async (forceRefresh = false) => {
    setVisualTriggering(true);
    setVisualError(null);
    try {
      const next = await api.requestDocumentVisualPreview(documentId, {
        mode: visualMode,
        force_refresh: forceRefresh,
      });
      setVisualState(next);
      setActivePage(1);
    } catch (err) {
      setVisualError(
        err instanceof Error ? err.message : "Failed to enqueue Tier-2 visual preview render."
      );
    } finally {
      setVisualTriggering(false);
    }
  };

  const handleDownloadPreviewPdf = async () => {
    if (!latestRender?.pdf_download_url || !preview) return;
    setDownloadingPdf(true);
    setVisualError(null);
    try {
      const stem = preview.filename.replace(/\.[^.]+$/, "");
      await downloadAuthenticatedFile(latestRender.pdf_download_url, {
        fallbackFilename: `${stem}_${visualMode}_preview.pdf`,
        expectedExtension: ".pdf",
      });
    } catch (err) {
      setVisualError(err instanceof Error ? err.message : "PDF download failed.");
    } finally {
      setDownloadingPdf(false);
    }
  };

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

  const resolvedCap = resolveInitialCapability(preview, visualState);
  const activePageCacheKey =
    latestRender && activePageMeta
      ? `${latestRender.render_id}:${activePageMeta.page_number}:${activePageMeta.sha256}`
      : "";
  const activePageSrc = activePageCacheKey ? pageBlobUrls[activePageCacheKey] : undefined;
  const fontTelemetry = latestRender?.font_telemetry;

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
            {exporting
              ? "Reconstructing…"
              : isPdfDocument
                ? formatDeliverableActionLabel(preview.format, preview.filename)
                : `Export Validated ${docExt}`}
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

      {/* Mode Switcher — Preserves all 3 Tier-1 Structural tabs + adds Tier-2 Visual Layout tab */}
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
        <button
          type="button"
          role="tab"
          data-testid="tab-tier2-visual-preview"
          aria-selected={mode === "visual_layout"}
          className={`tab-btn ${mode === "visual_layout" ? "active" : ""}`}
          onClick={() => setMode("visual_layout")}
        >
          <Eye size={14} />{" "}
          {isPdfDocument ? "PDF Source Page Context" : "Tier-2 Visual Layout Preview"}{" "}
          {isPdfDocument ? (
            <span className="badge badge-blue" style={{ marginLeft: 4, fontSize: 10 }}>
              Source PDF
            </span>
          ) : (
            resolvedCap && (
              <span
                className={
                  resolvedCap.support_status === "supported_native"
                    ? "badge badge-blue"
                    : resolvedCap.support_status === "supported_via_adapter"
                      ? "badge"
                      : "badge"
                }
                style={{ marginLeft: 4, fontSize: 10 }}
              >
                {resolvedCap.support_status === "supported_native"
                  ? "Native"
                  : resolvedCap.support_status === "supported_via_adapter"
                    ? "Adapter"
                    : "Tier-1 Only"}
              </span>
            )
          )}
        </button>
      </div>

      {/* MODE 1: FORMATTED TARGET RECONSTRUCTION SHEET (TIER-1) */}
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

      {/* MODE 2: SIDE-BY-SIDE SOURCE / TARGET STRUCTURAL COMPARISON (TIER-1) */}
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

      {/* MODE 3: PACKAGE & ARTIFACT VERIFICATION (TIER-1) */}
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

      {/* MODE 4: TIER-2 HEADLESS LIBREOFFICE VISUAL LAYOUT PREVIEW */}
      {mode === "visual_layout" && (
        <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
          {/* Tier-1 vs Tier-2 Honest Fidelity Distinction Banner */}
          <div
            className="card"
            data-testid="tier2-fidelity-banner"
            style={{
              padding: "12px 16px",
              borderLeft: "4px solid var(--blue-600)",
              background: "var(--bg-subtle)",
            }}
          >
            <div style={{ display: "flex", justifyContent: "space-between", gap: 12, flexWrap: "wrap" }}>
              <div>
                <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 4 }}>
                  <strong style={{ fontSize: 13.5 }}>
                    {resolvedCap?.fidelity_label || "Tier 2 — Visual Layout Preview"}
                  </strong>
                  {resolvedCap?.support_status === "supported_via_adapter" && resolvedCap.adapter_id && (
                    <span className="badge" data-testid="visual-preview-adapter-badge">
                      Adapter: {resolvedCap.adapter_id}
                    </span>
                  )}
                </div>
                <p style={{ margin: 0, fontSize: 12.5, color: "var(--text-secondary)", lineHeight: 1.5 }}>
                  {resolvedCap?.honest_explanation}{" "}
                  <strong>Tier-1 Structural Preview</strong> remains authoritative for segment boundaries,
                  inline tags, and QA verification.
                </p>
              </div>
            </div>
          </div>

          {visualError && (
            <div className="banner banner-error" data-testid="visual-preview-error-banner">
              <span>{visualError}</span>
            </div>
          )}

          {/* PDF Source Page Context & Bounding-Box Overlay Viewer */}
          {isPdfDocument ? (
            <div
              data-testid="pdf-source-context-viewer"
              style={{ display: "flex", flexDirection: "column", gap: 12 }}
            >
              {pdfStateLoading && !pdfState ? (
                <div className="card" style={{ padding: 20 }}>
                  <Loader2 size={16} className="spin" /> Loading PDF page provenance &amp; source coordinates…
                </div>
              ) : pdfState ? (
                <>
                  <div
                    className="card"
                    data-testid="pdf-source-context-banner"
                    style={{ padding: "12px 16px", background: "var(--bg-subtle)" }}
                  >
                    <div
                      style={{
                        display: "flex",
                        justifyContent: "space-between",
                        alignItems: "flex-start",
                        gap: 12,
                        flexWrap: "wrap",
                      }}
                    >
                      <div style={{ maxWidth: 720 }}>
                        <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap", marginBottom: 4 }}>
                          <strong>{pdfState.output_tier.label}</strong>
                          <span className="badge badge-blue">
                            Provenance: {String(pdfState.extraction_summary.overall_provenance).toUpperCase()}
                          </span>
                          <span className="badge">
                            {pdfState.extraction_summary.native_pages_count} Native /{" "}
                            {pdfState.extraction_summary.ocr_pages_count} OCR Pages
                          </span>
                          {pdfState.extraction_summary.ocr_confidence_mean != null && (
                            <span className="badge badge-warning">
                              Mean OCR: {pdfState.extraction_summary.ocr_confidence_mean.toFixed(1)}%
                            </span>
                          )}
                          {pdfState.extraction_summary.duplicate_suppressed_pages_count > 0 && (
                            <span className="badge badge-success">
                              Duplicate Text Layer Suppressed (
                              {pdfState.extraction_summary.duplicate_suppressed_pages_count}p)
                            </span>
                          )}
                        </div>
                        <p style={{ margin: 0, fontSize: 12, color: "var(--text-secondary)", lineHeight: 1.5 }}>
                          {pdfState.output_tier.honest_framing}
                        </p>
                      </div>

                      <div style={{ display: "flex", gap: 6, alignItems: "center", flexWrap: "wrap" }}>
                        <select
                          aria-label="OCR reprocess mode"
                          data-testid="pdf-reprocess-mode-select"
                          className="select"
                          style={{ height: 28, fontSize: 12, width: 135 }}
                          value={reprocessMode}
                          onChange={(e) => setReprocessMode(e.target.value as "ocr" | "hybrid")}
                        >
                          <option value="ocr">Force Full OCR</option>
                          <option value="hybrid">Hybrid Per-Page</option>
                        </select>
                        <input
                          aria-label="OCR reprocess languages"
                          data-testid="pdf-reprocess-langs-input"
                          className="input"
                          style={{ height: 28, fontSize: 12, width: 120 }}
                          placeholder="Langs (eng,fas)"
                          value={reprocessLangs}
                          onChange={(e) => setReprocessLangs(e.target.value)}
                        />
                        <button
                          type="button"
                          data-testid="pdf-reprocess-ocr-btn"
                          className="btn btn-primary btn-xs"
                          disabled={reprocessingPdf}
                          onClick={async () => {
                            setReprocessingPdf(true);
                            setVisualError(null);
                            try {
                              const langs = reprocessLangs
                                .split(",")
                                .map((s) => s.trim().toLowerCase())
                                .filter(Boolean);
                              const res = await api.reprocessDocumentPdfOcr(documentId, {
                                mode: reprocessMode,
                                ocr_languages: langs.length > 0 ? langs : undefined,
                                carry_over_translations: true,
                              });
                              navigate(
                                `/projects/${projectId}/documents/${res.document.id}/preview?tab=visual`
                              );
                            } catch (err) {
                              setVisualError(
                                err instanceof Error
                                  ? err.message
                                  : "OCR reprocessing failed."
                              );
                            } finally {
                              setReprocessingPdf(false);
                            }
                          }}
                        >
                          <RefreshCw size={12} />{" "}
                          {reprocessingPdf ? "Reprocessing…" : "Retry with OCR"}
                        </button>
                      </div>
                    </div>

                    <div style={{ marginTop: 8, fontSize: 11.5, color: "var(--text-secondary)" }}>
                      <strong>Isolated OCR Worker:</strong>{" "}
                      {pdfState.ocr_capabilities.available
                        ? `${pdfState.ocr_capabilities.engine_name || "tesseract"} (${pdfState.ocr_capabilities.engine_version || "ready"}) · Installed traineddata: ${pdfState.ocr_capabilities.installed_languages.join(", ") || "none"}`
                        : pdfState.ocr_capabilities.unavailable_reason || "Not configured"}
                    </div>
                  </div>

                  {/* Page Controls + Overlay Toggle */}
                  <div
                    className="card"
                    style={{
                      padding: "8px 14px",
                      display: "flex",
                      justifyContent: "space-between",
                      alignItems: "center",
                      flexWrap: "wrap",
                      gap: 10,
                    }}
                  >
                    <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
                      <button
                        type="button"
                        data-testid="pdf-page-prev-btn"
                        className="btn btn-xs"
                        disabled={activePage <= 1}
                        onClick={() => setActivePage((p) => Math.max(1, p - 1))}
                      >
                        <ChevronLeft size={12} /> Prev
                      </button>
                      <span style={{ fontSize: 12.5, fontWeight: 600 }}>
                        Page {activePage} of {pdfState.pages.length}
                      </span>
                      <button
                        type="button"
                        data-testid="pdf-page-next-btn"
                        className="btn btn-xs"
                        disabled={activePage >= pdfState.pages.length}
                        onClick={() =>
                          setActivePage((p) => Math.min(pdfState.pages.length, p + 1))
                        }
                      >
                        Next <ChevronRight size={12} />
                      </button>
                    </div>

                    <div style={{ display: "flex", gap: 10, alignItems: "center" }}>
                      <label style={{ display: "inline-flex", alignItems: "center", gap: 5, fontSize: 12 }}>
                        <input
                          type="checkbox"
                          checked={showPdfOverlays}
                          onChange={(e) => setShowPdfOverlays(e.target.checked)}
                        />
                        Show Segment Bounding Boxes
                      </label>
                      <select
                        aria-label="Zoom PDF page"
                        className="select"
                        style={{ height: 27, width: 95, fontSize: 12 }}
                        value={String(zoomPct)}
                        onChange={(e) =>
                          setZoomPct(e.target.value === "fit" ? "fit" : Number(e.target.value))
                        }
                      >
                        <option value="fit">Fit Width</option>
                        {ZOOM_PRESETS.map((z) => (
                          <option key={z} value={String(z)}>
                            {z}%
                          </option>
                        ))}
                      </select>
                    </div>
                  </div>

                  {/* Main Split: Source Page Image + SVG Bounding-Box Overlays | Page Provenance Inspector */}
                  {activePdfPageMeta && (
                    <div
                      style={{
                        display: "grid",
                        gridTemplateColumns: "minmax(0, 1fr) 310px",
                        gap: 14,
                        alignItems: "start",
                      }}
                    >
                      <div
                        className="card"
                        style={{
                          padding: 16,
                          overflow: "auto",
                          background: "#e9edf3",
                          display: "flex",
                          justifyContent: "center",
                        }}
                      >
                        {(() => {
                          const pdfImgKey = `pdfsrc:${documentId}:${activePdfPageMeta.page_number}:${pdfState.source_sha256}`;
                          const pdfImgSrc = pageBlobUrls[pdfImgKey];
                          if (pageImageLoading && !pdfImgSrc) {
                            return (
                              <div style={{ padding: 40, fontSize: 13 }}>
                                <Loader2 size={16} className="spin" /> Rendering source PDF page{" "}
                                {activePdfPageMeta.page_number}…
                              </div>
                            );
                          }
                          if (!pdfImgSrc) {
                            return (
                              <div style={{ padding: 40, fontSize: 13, color: "var(--text-secondary)" }}>
                                Source PDF page image unavailable.
                              </div>
                            );
                          }
                          return (
                            <div
                              style={{
                                position: "relative",
                                width: zoomPct === "fit" ? "100%" : `${zoomPct}%`,
                                maxWidth: zoomPct === "fit" ? 820 : undefined,
                                boxShadow: "0 4px 16px rgba(15, 23, 42, 0.16)",
                                background: "#fff",
                              }}
                            >
                              <img
                                data-testid={`pdf-source-page-img-${activePdfPageMeta.page_number}`}
                                src={pdfImgSrc}
                                alt={`Source PDF page ${activePdfPageMeta.page_number}`}
                                style={{ display: "block", width: "100%", height: "auto" }}
                              />
                              {showPdfOverlays &&
                                activePdfPageMeta.width_pt > 0 &&
                                activePdfPageMeta.height_pt > 0 && (
                                  <svg
                                    data-testid={`pdf-source-page-overlay-${activePdfPageMeta.page_number}`}
                                    viewBox={`0 0 ${activePdfPageMeta.width_pt} ${activePdfPageMeta.height_pt}`}
                                    style={{
                                      position: "absolute",
                                      inset: 0,
                                      width: "100%",
                                      height: "100%",
                                    }}
                                  >
                                    {activePdfPageMeta.regions.map((reg) => {
                                      const [x0, y0, x1, y1] = reg.bbox;
                                      const isHighlighted = Boolean(
                                        highlightedSegOrd &&
                                          reg.segment_ordinals.includes(highlightedSegOrd)
                                      );
                                      const strokeColor = isHighlighted
                                        ? "#dc2626"
                                        : reg.extraction_source === "ocr"
                                          ? "#d97706"
                                          : "#2563eb";
                                      return (
                                        <rect
                                          key={reg.node_id}
                                          data-testid={`pdf-bbox-region-${reg.first_segment_ordinal || reg.node_id}`}
                                          x={x0}
                                          y={y0}
                                          width={Math.max(2, x1 - x0)}
                                          height={Math.max(2, y1 - y0)}
                                          fill={
                                            isHighlighted
                                              ? "rgba(220, 38, 38, 0.16)"
                                              : reg.extraction_source === "ocr"
                                                ? "rgba(217, 119, 6, 0.10)"
                                                : "rgba(37, 99, 235, 0.08)"
                                          }
                                          stroke={strokeColor}
                                          strokeWidth={isHighlighted ? 2.2 : 1.1}
                                          style={{ cursor: reg.first_segment_ordinal ? "pointer" : "default" }}
                                          onClick={() => {
                                            if (reg.first_segment_ordinal) {
                                              navigate(
                                                `/projects/${projectId}/documents/${preview.document_id}/editor?seg=${reg.first_segment_ordinal}`
                                              );
                                            }
                                          }}
                                        >
                                          <title>
                                            {`Segments #${reg.segment_ordinals.join(", #")} (${reg.extraction_source.toUpperCase()}${reg.ocr_confidence != null ? ` ${reg.ocr_confidence.toFixed(1)}%` : ""}) — Click to open in CAT Editor`}
                                          </title>
                                        </rect>
                                      );
                                    })}
                                  </svg>
                                )}
                            </div>
                          );
                        })()}
                      </div>

                      {/* Right-hand Page Provenance & Diagnostics Card */}
                      <div className="card" data-testid="pdf-page-inspector-card" style={{ padding: 14 }}>
                        <h3 style={{ margin: "0 0 8px", fontSize: 13.5 }}>
                          Page {activePdfPageMeta.page_number} Provenance
                        </h3>
                        <div style={{ display: "flex", flexDirection: "column", gap: 6, fontSize: 12 }}>
                          <div>
                            <strong>Extraction Method:</strong>{" "}
                            <span className="badge badge-blue">
                              {String(activePdfPageMeta.extraction_method).toUpperCase()}
                            </span>
                          </div>
                          <div>
                            <strong>Geometry:</strong>{" "}
                            {activePdfPageMeta.width_pt.toFixed(1)} ×{" "}
                            {activePdfPageMeta.height_pt.toFixed(1)} pt (rot{" "}
                            {activePdfPageMeta.rotation_deg}°)
                          </div>
                          <div>
                            <strong>Characters:</strong> {activePdfPageMeta.native_char_count} native ·{" "}
                            {activePdfPageMeta.ocr_char_count} OCR ({activePdfPageMeta.word_count} words)
                          </div>
                          <div>
                            <strong>OCR Confidence:</strong>{" "}
                            {activePdfPageMeta.ocr_confidence_mean != null
                              ? `${activePdfPageMeta.ocr_confidence_mean.toFixed(1)}% mean`
                              : "N/A — Native Embedded Text"}
                          </div>
                          {activePdfPageMeta.ocr_engine && (
                            <div>
                              <strong>OCR Engine:</strong> {activePdfPageMeta.ocr_engine} (
                              {activePdfPageMeta.ocr_languages.join("+") || "default"})
                            </div>
                          )}
                          {activePdfPageMeta.duplicate_layer_suppressed && (
                            <div style={{ color: "var(--success)" }}>
                              <strong>Duplicate Layer Suppressed:</strong> Embedded invisible OCR layer was skipped in favor of fresh OCR.
                            </div>
                          )}
                          {activePdfPageMeta.warnings.length > 0 && (
                            <div style={{ marginTop: 4 }}>
                              <strong>Page Warnings:</strong>
                              <ul style={{ margin: "4px 0 0", paddingLeft: 16 }}>
                                {activePdfPageMeta.warnings.map((w, idx) => (
                                  <li key={idx} style={{ color: "var(--warning)" }}>
                                    {w}
                                  </li>
                                ))}
                              </ul>
                            </div>
                          )}
                          <div style={{ marginTop: 6 }}>
                            <strong>Extracted Blocks ({activePdfPageMeta.regions.length}):</strong>
                            <div style={{ display: "flex", flexWrap: "wrap", gap: 4, marginTop: 6 }}>
                              {activePdfPageMeta.regions.map((r) =>
                                r.first_segment_ordinal ? (
                                  <button
                                    key={r.node_id}
                                    type="button"
                                    className="btn btn-xs"
                                    onClick={() =>
                                      navigate(
                                        `/projects/${projectId}/documents/${preview.document_id}/editor?seg=${r.first_segment_ordinal}`
                                      )
                                    }
                                  >
                                    Seg #{r.first_segment_ordinal}
                                  </button>
                                ) : null
                              )}
                            </div>
                          </div>
                        </div>
                      </div>
                    </div>
                  )}
                </>
              ) : null}
            </div>
          ) : resolvedCap && !resolvedCap.supported ? (
            <div className="card" data-testid="visual-preview-unsupported-card" style={{ padding: 20 }}>
              <div style={{ display: "flex", alignItems: "flex-start", gap: 12 }}>
                <Info size={20} style={{ color: "var(--blue-600)", flexShrink: 0, marginTop: 2 }} />
                <div>
                  <h3 style={{ margin: "0 0 6px", fontSize: 15 }}>
                    Tier-2 Paginated Visual Rendering Not Applicable for{" "}
                    <code>.{(resolvedCap.format || "").toUpperCase()}</code>
                  </h3>
                  <p style={{ margin: "0 0 12px", fontSize: 13, color: "var(--text-secondary)", lineHeight: 1.6 }}>
                    {resolvedCap.honest_explanation}
                  </p>
                  <button
                    type="button"
                    className="btn btn-primary btn-xs"
                    onClick={() => setMode("target_flow")}
                  >
                    <FileText size={12} /> View Tier-1 Reconstructed Target Flow
                  </button>
                </div>
              </div>
            </div>
          ) : (
            <>
              {/* Controls Bar: Candidate Target vs Source, Status, Generate / Refresh, PDF Download */}
              <div
                className="card"
                style={{
                  padding: "10px 14px",
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  gap: 10,
                  flexWrap: "wrap",
                }}
              >
                <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                  <div style={{ display: "inline-flex", gap: 4 }} role="group" aria-label="Visual render target mode">
                    <button
                      type="button"
                      data-testid="visual-mode-target"
                      className={`btn btn-xs ${visualMode === "target" ? "btn-primary" : ""}`}
                      onClick={() => setVisualMode("target")}
                    >
                      Candidate Target ({preview.target_locale})
                    </button>
                    <button
                      type="button"
                      data-testid="visual-mode-source"
                      className={`btn btn-xs ${visualMode === "source" ? "btn-primary" : ""}`}
                      onClick={() => setVisualMode("source")}
                    >
                      Original Source ({preview.source_locale})
                    </button>
                  </div>

                  {latestRender && (
                    <span
                      data-testid="visual-preview-status-badge"
                      className={
                        latestRender.status === "succeeded"
                          ? "badge badge-success"
                          : latestRender.status === "failed"
                            ? "badge badge-danger"
                            : "badge badge-blue"
                      }
                    >
                      {latestRender.status === "queued"
                        ? "Queued"
                        : latestRender.status === "running"
                          ? `Rendering (${latestRender.processing_stage})`
                          : latestRender.status === "succeeded"
                            ? `Completed · ${latestRender.page_count} page${latestRender.page_count === 1 ? "" : "s"}`
                            : "Render Failed"}
                    </span>
                  )}

                  {latestRender?.is_stale && latestRender.status === "succeeded" && (
                    <span
                      className="badge"
                      data-testid="visual-preview-stale-badge"
                      style={{ background: "var(--warning-bg)", color: "var(--text-primary)" }}
                    >
                      <AlertTriangle size={11} /> Outdated — segments edited since render
                    </span>
                  )}
                </div>

                <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                  {latestRender?.status === "succeeded" && latestRender.pdf_download_url && (
                    <button
                      type="button"
                      data-testid="visual-preview-download-pdf"
                      className="btn btn-xs"
                      disabled={downloadingPdf}
                      onClick={() => void handleDownloadPreviewPdf()}
                    >
                      <Download size={12} /> {downloadingPdf ? "Downloading…" : "Download Preview PDF"}
                    </button>
                  )}

                  <button
                    type="button"
                    data-testid="visual-preview-generate-btn"
                    className="btn btn-primary btn-xs"
                    disabled={
                      visualTriggering ||
                      visualState?.sidecar_configured === false ||
                      latestRender?.status === "queued" ||
                      latestRender?.status === "running"
                    }
                    onClick={() =>
                      void handleRequestVisualRender(
                        Boolean(latestRender && (latestRender.status === "succeeded" || latestRender.status === "failed"))
                      )
                    }
                  >
                    <RefreshCw size={12} />{" "}
                    {visualTriggering
                      ? "Submitting…"
                      : latestRender?.status === "succeeded"
                        ? latestRender.is_stale
                          ? "Re-render Updated Target"
                          : "Re-render Preview"
                        : latestRender?.status === "failed"
                          ? "Retry Visual Render"
                          : "Generate Tier-2 Visual Preview"}
                  </button>
                </div>
              </div>

              {/* Sidecar Unconfigured Honest Operational Notice */}
              {visualState && !visualState.sidecar_configured && (
                <div
                  className="card"
                  data-testid="visual-preview-sidecar-unconfigured"
                  style={{ padding: 18, borderLeft: "4px solid var(--warning-border, #d97706)" }}
                >
                  <div style={{ display: "flex", alignItems: "flex-start", gap: 10 }}>
                    <AlertTriangle size={18} style={{ flexShrink: 0, marginTop: 2 }} />
                    <div>
                      <strong style={{ display: "block", marginBottom: 4 }}>
                        Headless LibreOffice Sidecar Worker Not Configured in This Runtime
                      </strong>
                      <p style={{ margin: 0, fontSize: 12.5, color: "var(--text-secondary)", lineHeight: 1.55 }}>
                        Headless LibreOffice requires an isolated container with ≥1.5 GiB RAM and never runs inside
                        the 512 MiB CAT API process. Start the local sidecar stack (
                        <code>docker compose -f docker-compose.sidecar.yml up</code>) and set{" "}
                        <code>TMU_CAT_RENDER_SIDECAR_URL</code> to enable Tier-2 page rendering. Tier-1 Structural
                        Preview remains 100% active.
                      </p>
                    </div>
                  </div>
                </div>
              )}

              {/* Loading / Queued / Running State */}
              {(visualLoading ||
                latestRender?.status === "queued" ||
                latestRender?.status === "running") && (
                <div
                  className="card"
                  data-testid="visual-preview-progress-card"
                  style={{ padding: 24, textAlign: "center" }}
                >
                  <Loader2 size={22} style={{ marginBottom: 8 }} />
                  <div style={{ fontWeight: 600, fontSize: 14, marginBottom: 4 }}>
                    {visualLoading
                      ? "Checking Tier-2 visual preview status…"
                      : latestRender?.status === "queued"
                        ? "Queued for Sandboxed Headless LibreOffice Conversion…"
                        : "Rendering PDF & Rasterizing Page PNGs in Isolated Sidecar…"}
                  </div>
                  {latestRender && (
                    <div style={{ fontSize: 12, color: "var(--text-muted)" }}>
                      Job <code>{latestRender.processing_job_id.slice(0, 8)}</code> · Stage:{" "}
                      <code>{latestRender.processing_stage}</code>
                    </div>
                  )}
                </div>
              )}

              {/* Failed Render Diagnostic + Retry */}
              {latestRender?.status === "failed" && (
                <div
                  className="card"
                  data-testid="visual-preview-failed-card"
                  style={{ padding: 18, borderLeft: "4px solid var(--danger, #dc2626)" }}
                >
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 12 }}>
                    <div>
                      <strong style={{ display: "block", marginBottom: 4 }}>
                        Visual Render Failed ({latestRender.error_code || "RENDER_ERROR"})
                      </strong>
                      <p style={{ margin: 0, fontSize: 13, color: "var(--text-secondary)" }}>
                        {latestRender.error_message || "The rendering worker rejected or could not convert this document."}
                      </p>
                    </div>
                    <button
                      type="button"
                      data-testid="visual-preview-retry-btn"
                      className="btn btn-primary btn-xs"
                      disabled={visualTriggering}
                      onClick={() => void handleRequestVisualRender(true)}
                    >
                      <RefreshCw size={12} /> Retry Render
                    </button>
                  </div>
                </div>
              )}

              {/* Empty Initial Prompt when Sidecar is Configured */}
              {!visualLoading && visualState?.sidecar_configured && !latestRender && (
                <div className="card" data-testid="visual-preview-empty-card" style={{ padding: 24, textAlign: "center" }}>
                  <p style={{ margin: "0 0 12px", fontSize: 13.5, color: "var(--text-secondary)" }}>
                    No Tier-2 visual layout render has been generated for{" "}
                    <strong>{visualMode === "target" ? "Candidate Target" : "Original Source"}</strong> yet.
                  </p>
                  <button
                    type="button"
                    className="btn btn-primary btn-sm"
                    disabled={visualTriggering}
                    onClick={() => void handleRequestVisualRender(false)}
                  >
                    <Eye size={14} /> Generate Tier-2 Visual Preview
                  </button>
                </div>
              )}

              {/* Succeeded Multi-Page PNG Viewer + Navigation + Zoom */}
              {latestRender?.status === "succeeded" && latestRender.pages.length > 0 && (
                <div className="card" data-testid="visual-preview-viewer" style={{ padding: 14 }}>
                  {/* Page & Zoom Toolbar */}
                  <div
                    style={{
                      display: "flex",
                      justifyContent: "space-between",
                      alignItems: "center",
                      gap: 12,
                      flexWrap: "wrap",
                      paddingBottom: 12,
                      marginBottom: 12,
                      borderBottom: "1px solid var(--border-subtle, #e5e7eb)",
                    }}
                  >
                    <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                      <button
                        type="button"
                        data-testid="visual-preview-prev-page"
                        className="btn btn-xs"
                        disabled={activePage <= 1}
                        onClick={() => setActivePage((p) => Math.max(1, p - 1))}
                      >
                        <ChevronLeft size={13} /> Prev
                      </button>
                      <span
                        data-testid="visual-preview-page-indicator"
                        style={{ fontSize: 12.5, fontWeight: 600, padding: "0 6px" }}
                      >
                        Page {activePage} of {latestRender.pages.length}
                      </span>
                      <button
                        type="button"
                        data-testid="visual-preview-next-page"
                        className="btn btn-xs"
                        disabled={activePage >= latestRender.pages.length}
                        onClick={() =>
                          setActivePage((p) => Math.min(latestRender.pages.length, p + 1))
                        }
                      >
                        Next <ChevronRight size={13} />
                      </button>

                      {latestRender.pages.length > 1 && (
                        <div style={{ display: "inline-flex", gap: 4, marginLeft: 8, flexWrap: "wrap" }}>
                          {latestRender.pages.map((pg) => (
                            <button
                              key={pg.page_number}
                              type="button"
                              data-testid={`visual-preview-page-btn-${pg.page_number}`}
                              className={`btn btn-xs ${pg.page_number === activePage ? "btn-primary" : ""}`}
                              onClick={() => setActivePage(pg.page_number)}
                            >
                              {pg.page_number}
                            </button>
                          ))}
                        </div>
                      )}
                    </div>

                    <div style={{ display: "flex", alignItems: "center", gap: 4 }}>
                      <ZoomOut size={13} style={{ color: "var(--text-muted)" }} />
                      <button
                        type="button"
                        data-testid="visual-zoom-fit"
                        className={`btn btn-xs ${zoomPct === "fit" ? "btn-primary" : ""}`}
                        onClick={() => setZoomPct("fit")}
                      >
                        Fit
                      </button>
                      {ZOOM_PRESETS.map((z) => (
                        <button
                          key={z}
                          type="button"
                          data-testid={`visual-zoom-${z}`}
                          className={`btn btn-xs ${zoomPct === z ? "btn-primary" : ""}`}
                          onClick={() => setZoomPct(z)}
                        >
                          {z}%
                        </button>
                      ))}
                      <ZoomIn size={13} style={{ color: "var(--text-muted)" }} />
                    </div>
                  </div>

                  {/*Warnings emitted during sanitization or font substitution*/}
                  {latestRender.warnings.length > 0 && (
                    <div
                      data-testid="visual-preview-warnings"
                      style={{
                        marginBottom: 12,
                        padding: "8px 12px",
                        borderRadius: 6,
                        background: "var(--warning-bg, #fef3c7)",
                        fontSize: 12,
                      }}
                    >
                      <strong style={{ display: "block", marginBottom: 4 }}>
                        Rendering & Sanitization Notices ({latestRender.warnings.length}):
                      </strong>
                      <ul style={{ margin: 0, paddingInlineStart: 18 }}>
                        {latestRender.warnings.map((w, idx) => (
                          <li key={idx}>{w}</li>
                        ))}
                      </ul>
                    </div>
                  )}

                  {/* Rendered Page Canvas */}
                  <div
                    style={{
                      background: "#e2e8f0",
                      padding: 20,
                      borderRadius: 6,
                      overflowX: "auto",
                      display: "flex",
                      justifyContent: "center",
                      minHeight: 320,
                    }}
                  >
                    {pageImageLoading && !activePageSrc ? (
                      <div style={{ alignSelf: "center", fontSize: 13 }}>
                        Verifying SHA-256 & loading page {activePage} PNG…
                      </div>
                    ) : activePageSrc && activePageMeta ? (
                      <img
                        data-testid="visual-preview-page-img"
                        src={activePageSrc}
                        alt={`Rendered visual preview page ${activePageMeta.page_number} of ${latestRender.pages.length}`}
                        style={{
                          display: "block",
                          background: "#ffffff",
                          boxShadow: "0 4px 16px rgba(15, 23, 42, 0.18)",
                          maxWidth: zoomPct === "fit" ? "100%" : "none",
                          width:
                            zoomPct === "fit"
                              ? "auto"
                              : `${Math.round((activePageMeta.width_px * zoomPct) / 150)}px`,
                          height: "auto",
                        }}
                      />
                    ) : (
                      <div style={{ alignSelf: "center", fontSize: 13, color: "var(--text-muted)" }}>
                        Rendered image unavailable.
                      </div>
                    )}
                  </div>
                </div>
              )}

              {/* Font Availability & Rendering Environment Telemetry Panel (§3.E) */}
              {latestRender?.status === "succeeded" && fontTelemetry && (
                <div className="card" data-testid="visual-preview-font-telemetry" style={{ padding: 16 }}>
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 10 }}>
                    <h3 style={{ margin: 0, fontSize: 14, display: "flex", alignItems: "center", gap: 6 }}>
                      <Type size={15} /> Font Availability & Rendering Environment Telemetry
                    </h3>
                    <span className="badge" style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
                      <Cpu size={11} />{" "}
                      {latestRender.environment?.libreoffice_version || "Headless LibreOffice"} ·{" "}
                      {latestRender.dpi} DPI · {latestRender.duration_ms ?? 0} ms
                    </span>
                  </div>

                  <div
                    style={{
                      display: "grid",
                      gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))",
                      gap: 12,
                      fontSize: 12.5,
                    }}
                  >
                    <div>
                      <strong>Requested Document Fonts:</strong>
                      <div style={{ marginTop: 4, color: "var(--text-secondary)" }}>
                        {fontTelemetry.requested_document_fonts?.length
                          ? fontTelemetry.requested_document_fonts.join(", ")
                          : "None explicitly declared (uses default style fonts)"}
                      </div>
                    </div>

                    <div>
                      <strong>Unavailable / Likely Substituted Fonts:</strong>
                      <div
                        data-testid="font-telemetry-missing"
                        style={{
                          marginTop: 4,
                          color: fontTelemetry.missing_document_fonts?.length
                            ? "var(--danger, #b91c1c)"
                            : "var(--text-secondary)",
                          fontWeight: fontTelemetry.missing_document_fonts?.length ? 600 : 400,
                        }}
                      >
                        {fontTelemetry.missing_document_fonts?.length
                          ? fontTelemetry.missing_document_fonts.join(", ")
                          : "None detected"}
                      </div>
                    </div>

                    <div>
                      <strong>PDF Embedded Font Subsets:</strong>
                      <div style={{ marginTop: 4, color: "var(--text-secondary)" }}>
                        {fontTelemetry.pdf_embedded_fonts?.length
                          ? fontTelemetry.pdf_embedded_fonts.join(", ")
                          : "Standard PDF fonts"}
                      </div>
                    </div>

                    <div>
                      <strong>Dari / Pashto Open Fonts Available ({fontTelemetry.installed_families_count ?? 0} total):</strong>
                      <div style={{ marginTop: 4, color: "var(--text-secondary)" }}>
                        {fontTelemetry.rtl_dari_pashto_capable_families?.length
                          ? fontTelemetry.rtl_dari_pashto_capable_families.join(", ")
                          : "None detected in worker font directories"}
                      </div>
                    </div>
                  </div>

                  {fontTelemetry.detection_limitations && fontTelemetry.detection_limitations.length > 0 && (
                    <div
                      data-testid="font-telemetry-limitations"
                      style={{
                        margin: "12px 0 0",
                        paddingTop: 8,
                        borderTop: "1px solid var(--border-subtle, #e5e7eb)",
                        fontSize: 11.5,
                        color: "var(--text-muted)",
                        lineHeight: 1.5,
                      }}
                    >
                      <strong>Telemetry Honesty Notes:</strong>{" "}
                      {fontTelemetry.detection_limitations.join(" ")}
                    </div>
                  )}
                </div>
              )}
            </>
          )}
        </div>
      )}
    </div>
  );
};
