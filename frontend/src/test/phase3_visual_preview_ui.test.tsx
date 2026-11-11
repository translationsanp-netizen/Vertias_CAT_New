import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import * as apiClient from "../api/client";
import { DocumentPreviewView } from "../components/DocumentPreviewView";
import { RouterProvider } from "../router";
import type {
  DocumentVisualPreviewState,
  VerifiedDocumentPreview,
} from "../types/cat";

function makeTier1Preview(
  format: string,
  filename: string,
  supportStatus: "supported_native" | "supported_via_adapter" | "unsupported"
): VerifiedDocumentPreview {
  return {
    document_id: `doc-${format}`,
    source_file_version_id: `sfv-${format}`,
    version_number: 1,
    filename,
    format,
    workflow_status: "in_translation",
    source_locale: "en-US",
    target_locale: "fa-AF",
    source_rtl: false,
    target_rtl: true,
    fidelity_tier: 1,
    fidelity_label: `Tier 1 — Verified Structural Preview (.${format})`,
    visual_preview_capability: {
      format,
      support_status: supportStatus,
      supported: supportStatus !== "unsupported",
      adapter_id: format === "html" ? "html-offline-sanitized-v1" : null,
      fidelity_tier: supportStatus === "unsupported" ? null : 2,
      fidelity_label:
        supportStatus === "supported_via_adapter"
          ? "Tier 2 — Offline-Sanitized HTML Print Adapter Preview"
          : supportStatus === "supported_native"
            ? "Tier 2 — Visual Layout Preview (LibreOffice)"
            : "Unsupported for Tier-2 Visual Rendering (Tier-1 Structural Preview Active)",
      honest_explanation:
        supportStatus === "unsupported"
          ? "Structured data and plain-text Markdown lack authoritative page geometry; use Tier-1 Structural Preview."
          : format === "html"
            ? "Supported via offline-sanitized HTML print adapter (`html-offline-sanitized-v1`)."
            : "Rendered via headless LibreOffice into paginated PDF and page PNGs.",
    },
    artifact_verification: {
      verified: true,
      artifact_id: `art-${format}`,
      original_filename: filename,
      sha256: "abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789",
      size_bytes: 4096,
      media_type: "application/octet-stream",
      part_inventory: [{ part_name: filename, translatable: true }],
    },
    summary: {
      total_blocks: 1,
      total_segments: 2,
      translated_segments: 1,
      confirmed_segments: 1,
      blocking_qa_segments: 0,
      completion_pct: 50,
    },
    blocks: [
      {
        node_id: "node-1",
        story_kind: "body",
        part_name: filename,
        breadcrumb: "Body / P1",
        block_kind: "paragraph",
        style_name: "Normal",
        heading_level: null,
        table_coords: null,
        segments: [
          {
            segment_id: "seg-1",
            ordinal: 1,
            status: "confirmed",
            source_text: "National Customs Regulation",
            target_text: "مقرره ملی گمرکات",
            source_plain: "National Customs Regulation",
            target_plain: "مقرره ملی گمرکات",
            display_plain: "مقرره ملی گمرکات",
            display_tagged: "مقرره ملی گمرکات",
            is_translated: true,
            has_blocking_qa: false,
            qa_warning_count: 0,
            inline_tags: [],
          },
        ],
      },
    ],
  };
}

describe("Phase 3 — Tier-2 Visual Layout Preview UI, Telemetry, Polling & Non-Regression", () => {
  const originalCreateObjectURL = URL.createObjectURL;
  const originalRevokeObjectURL = URL.revokeObjectURL;

  beforeEach(() => {
    window.history.pushState({}, "", "/projects/proj-1/documents/doc-docx/preview");
    let seq = 0;
    URL.createObjectURL = vi.fn(() => {
      seq += 1;
      return `blob:mock-preview-page-${seq}`;
    });
    URL.revokeObjectURL = vi.fn();
  });

  afterEach(() => {
    vi.restoreAllMocks();
    URL.createObjectURL = originalCreateObjectURL;
    URL.revokeObjectURL = originalRevokeObjectURL;
  });

  it("polls queued -> succeeded renders, navigates multi-page PNGs, zooms, downloads PDF, and displays Font Telemetry", async () => {
    const user = userEvent.setup();
    vi.spyOn(apiClient.api, "getDocumentPreview").mockResolvedValue(
      makeTier1Preview("docx", "customs_policy.docx", "supported_native")
    );

    const baseState: Omit<DocumentVisualPreviewState, "latest_render"> = {
      document_id: "doc-docx",
      source_file_version_id: "sfv-docx",
      filename: "customs_policy.docx",
      format: "docx",
      source_locale: "en-US",
      target_locale: "fa-AF",
      source_rtl: false,
      target_rtl: true,
      mode: "target",
      tier1_preserved: true,
      sidecar_configured: true,
      capability: makeTier1Preview("docx", "customs_policy.docx", "supported_native")
        .visual_preview_capability!,
      current_content_watermark_sha256: "wm-current",
    };

    const succeededState: DocumentVisualPreviewState = {
      ...baseState,
      latest_render: {
        render_id: "rend-1",
        processing_job_id: "job-1234567890",
        processing_job_state: "succeeded",
        processing_stage: "completed",
        document_id: "doc-docx",
        source_file_version_id: "sfv-docx",
        render_mode: "target",
        source_format: "docx",
        support_status: "supported_native",
        adapter_id: null,
        status: "succeeded",
        is_stale: true,
        content_watermark_sha256: "wm-older",
        input_candidate_sha256: "cand-sha",
        dpi: 144,
        page_count: 2,
        duration_ms: 420,
        pdf_artifact_id: "art-pdf-1",
        pdf_download_url: "/api/v1/documents/doc-docx/visual-preview/renders/rend-1/pdf",
        pages: [
          {
            page_number: 1,
            artifact_id: "art-pg-1",
            width_px: 1224,
            height_px: 1584,
            sha256: "sha-pg-1",
            size_bytes: 18200,
            image_url: "/api/v1/documents/doc-docx/visual-preview/renders/rend-1/pages/1.png",
          },
          {
            page_number: 2,
            artifact_id: "art-pg-2",
            width_px: 1224,
            height_px: 1584,
            sha256: "sha-pg-2",
            size_bytes: 19400,
            image_url: "/api/v1/documents/doc-docx/visual-preview/renders/rend-1/pages/2.png",
          },
        ],
        warnings: [
          "Document references 1 unavailable font family/families (B Nazanin); LibreOffice substituted installed fallback metrics.",
        ],
        font_telemetry: {
          requested_document_fonts: ["DejaVu Sans", "B Nazanin"],
          available_document_fonts: ["DejaVu Sans"],
          missing_document_fonts: ["B Nazanin"],
          pdf_embedded_fonts: ["DejaVuSans", "NotoNaskhArabic"],
          substitution_likely: true,
          installed_families_count: 14,
          rtl_dari_pashto_font_available: true,
          rtl_dari_pashto_capable_families: ["Noto Naskh Arabic", "Amiri", "DejaVu Sans"],
          detection_limitations: [
            "LibreOffice headless conversion does not emit per-glyph fallback trace logs.",
          ],
        },
        environment: {
          libreoffice_version: "LibreOffice 7.4.7.2",
          pdf_rasterizer: "pypdfium2/5.15.2",
        },
        error_code: null,
        error_message: "",
        retryable: false,
        created_at: "2026-11-11T08:00:00Z",
        started_at: "2026-11-11T08:00:01Z",
        completed_at: "2026-11-11T08:00:02Z",
      },
    };

    const getVisualSpy = vi
      .spyOn(apiClient.api, "getDocumentVisualPreview")
      .mockResolvedValueOnce({ ...baseState, latest_render: null })
      .mockResolvedValue(succeededState);

    vi.spyOn(apiClient.api, "requestDocumentVisualPreview").mockResolvedValue({
      ...baseState,
      latest_render: {
        ...succeededState.latest_render!,
        status: "queued",
        processing_job_state: "queued",
        processing_stage: "visual_render_queued",
        pages: [],
      },
    });

    const blobSpy = vi
      .spyOn(apiClient, "fetchAuthenticatedBlob")
      .mockResolvedValue(new Blob(["png-binary"], { type: "image/png" }));
    const dlSpy = vi.spyOn(apiClient, "downloadAuthenticatedFile").mockResolvedValue({
      filename: "customs_policy_target_preview.pdf",
      contentType: "application/pdf",
      size: 2048,
      blob: new Blob(["%PDF-1.7"], { type: "application/pdf" }),
    });

    const { unmount } = render(
      <RouterProvider>
        <DocumentPreviewView projectId="proj-1" documentId="doc-docx" />
      </RouterProvider>
    );

    // Tier-1 loads first without regression
    expect(await screen.findByText("مقرره ملی گمرکات")).toBeInTheDocument();

    // Switch to Tier-2 Visual Layout Preview tab
    await user.click(screen.getByTestId("tab-tier2-visual-preview"));
    expect(await screen.findByTestId("tier2-fidelity-banner")).toBeInTheDocument();
    expect(await screen.findByTestId("visual-preview-empty-card")).toBeInTheDocument();

    // Trigger visual preview -> enters queued state -> auto-polls to succeeded!
    await user.click(screen.getByTestId("visual-preview-generate-btn"));
    expect(await screen.findByTestId("visual-preview-progress-card")).toBeInTheDocument();

    await waitFor(
      () => {
        expect(screen.getByTestId("visual-preview-viewer")).toBeInTheDocument();
      },
      { timeout: 3500 }
    );

    expect(getVisualSpy.mock.calls.length).toBeGreaterThanOrEqual(2);
    expect(screen.getByTestId("visual-preview-page-indicator")).toHaveTextContent("Page 1 of 2");
    expect(screen.getByTestId("visual-preview-stale-badge")).toBeInTheDocument();

    // Verify page 1 authenticated image loaded
    const img1 = await screen.findByTestId("visual-preview-page-img");
    expect(img1).toHaveAttribute("src", "blob:mock-preview-page-1");
    expect(blobSpy).toHaveBeenCalledWith(
      "/api/v1/documents/doc-docx/visual-preview/renders/rend-1/pages/1.png"
    );

    // Navigate to Page 2 & change zoom to 150%
    await user.click(screen.getByTestId("visual-preview-next-page"));
    expect(screen.getByTestId("visual-preview-page-indicator")).toHaveTextContent("Page 2 of 2");
    await waitFor(() => {
      expect(blobSpy).toHaveBeenCalledWith(
        "/api/v1/documents/doc-docx/visual-preview/renders/rend-1/pages/2.png"
      );
    });
    await user.click(screen.getByTestId("visual-zoom-150"));

    // Verify Font Telemetry & Limitations honesty panel
    const telemetry = screen.getByTestId("visual-preview-font-telemetry");
    expect(telemetry).toHaveTextContent("B Nazanin");
    expect(telemetry).toHaveTextContent("Noto Naskh Arabic");
    expect(screen.getByTestId("font-telemetry-limitations")).toHaveTextContent(
      "per-glyph fallback trace logs"
    );

    // Download Preview PDF with Bearer auth
    await user.click(screen.getByTestId("visual-preview-download-pdf"));
    expect(dlSpy).toHaveBeenCalledWith(
      "/api/v1/documents/doc-docx/visual-preview/renders/rend-1/pdf",
      expect.objectContaining({ expectedExtension: ".pdf" })
    );

    // Unmount revokes Blob URLs cleanly
    unmount();
    expect(URL.revokeObjectURL).toHaveBeenCalled();
  });

  it("explains unsupported formats (.json) honestly, preserves Tier-1 preview, and handles failed retry & unconfigured sidecar", async () => {
    const user = userEvent.setup();

    // 1. Unsupported format (.json)
    vi.spyOn(apiClient.api, "getDocumentPreview").mockResolvedValueOnce(
      makeTier1Preview("json", "locales.json", "unsupported")
    );
    vi.spyOn(apiClient.api, "getDocumentVisualPreview").mockResolvedValueOnce({
      document_id: "doc-json",
      source_file_version_id: "sfv-json",
      filename: "locales.json",
      format: "json",
      source_locale: "en-US",
      target_locale: "fa-AF",
      source_rtl: false,
      target_rtl: true,
      mode: "target",
      tier1_preserved: true,
      sidecar_configured: true,
      capability: makeTier1Preview("json", "locales.json", "unsupported")
        .visual_preview_capability!,
      current_content_watermark_sha256: "wm-json",
      latest_render: null,
    });

    const { unmount } = render(
      <RouterProvider>
        <DocumentPreviewView projectId="proj-1" documentId="doc-json" />
      </RouterProvider>
    );

    await screen.findByText("locales.json");
    await user.click(screen.getByTestId("tab-tier2-visual-preview"));
    const unsupCard = await screen.findByTestId("visual-preview-unsupported-card");
    expect(unsupCard).toHaveTextContent("Not Applicable");
    // One-click return to Tier-1 Structural Preview
    await user.click(screen.getByRole("button", { name: /View Tier-1 Reconstructed Target Flow/i }));
    expect(await screen.findByText("مقرره ملی گمرکات")).toBeInTheDocument();
    unmount();

    // 2. HTML adapter badge + failed render retry + unconfigured sidecar notice
    vi.spyOn(apiClient.api, "getDocumentPreview").mockResolvedValueOnce(
      makeTier1Preview("html", "landing.html", "supported_via_adapter")
    );
    vi.spyOn(apiClient.api, "getDocumentVisualPreview").mockResolvedValueOnce({
      document_id: "doc-html",
      source_file_version_id: "sfv-html",
      filename: "landing.html",
      format: "html",
      source_locale: "en-US",
      target_locale: "fa-AF",
      source_rtl: false,
      target_rtl: true,
      mode: "target",
      tier1_preserved: true,
      sidecar_configured: false,
      capability: makeTier1Preview("html", "landing.html", "supported_via_adapter")
        .visual_preview_capability!,
      current_content_watermark_sha256: "wm-html",
      latest_render: {
        render_id: "rend-fail",
        processing_job_id: "job-fail-1",
        processing_job_state: "failed_retryable",
        processing_stage: "visual_render_sidecar",
        document_id: "doc-html",
        source_file_version_id: "sfv-html",
        render_mode: "target",
        source_format: "html",
        support_status: "supported_via_adapter",
        adapter_id: "html-offline-sanitized-v1",
        status: "failed",
        is_stale: false,
        content_watermark_sha256: "wm-html",
        input_candidate_sha256: "",
        dpi: 144,
        page_count: 0,
        duration_ms: null,
        pdf_artifact_id: null,
        pdf_download_url: null,
        pages: [],
        warnings: [],
        font_telemetry: {},
        environment: {},
        error_code: "RENDER_TIMEOUT_EXCEEDED",
        error_message: "Document visual rendering exceeded execution timeout.",
        retryable: true,
        created_at: "2026-11-11T08:10:00Z",
        started_at: "2026-11-11T08:10:00Z",
        completed_at: "2026-11-11T08:10:25Z",
      },
    });
    const retrySpy = vi.spyOn(apiClient.api, "requestDocumentVisualPreview").mockResolvedValue({
      document_id: "doc-html",
      source_file_version_id: "sfv-html",
      filename: "landing.html",
      format: "html",
      source_locale: "en-US",
      target_locale: "fa-AF",
      source_rtl: false,
      target_rtl: true,
      mode: "target",
      tier1_preserved: true,
      sidecar_configured: true,
      capability: makeTier1Preview("html", "landing.html", "supported_via_adapter")
        .visual_preview_capability!,
      current_content_watermark_sha256: "wm-html",
      latest_render: null,
    });

    render(
      <RouterProvider>
        <DocumentPreviewView projectId="proj-1" documentId="doc-html" />
      </RouterProvider>
    );

    await screen.findByText("landing.html");
    await user.click(screen.getByTestId("tab-tier2-visual-preview"));
    expect(await screen.findByTestId("visual-preview-adapter-badge")).toHaveTextContent(
      "html-offline-sanitized-v1"
    );
    expect(screen.getByTestId("visual-preview-sidecar-unconfigured")).toBeInTheDocument();
    expect(screen.getByTestId("visual-preview-failed-card")).toHaveTextContent(
      "RENDER_TIMEOUT_EXCEEDED"
    );

    await user.click(screen.getByTestId("visual-preview-retry-btn"));
    expect(retrySpy).toHaveBeenCalledWith("doc-html", {
      mode: "target",
      dpi: undefined,
      force_refresh: true,
    });
  });
});
