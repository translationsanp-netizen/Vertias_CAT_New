import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import * as apiClient from "../api/client";
import { DocumentPreviewView } from "../components/DocumentPreviewView";
import { RightDock } from "../components/RightDock";
import { SegmentGrid } from "../components/SegmentGrid";
import { RouterProvider } from "../router";
import { formatDeliverableActionLabel } from "../types/cat";
import type {
  DocumentVisualPreviewState,
  PdfDocumentStateResponse,
  SegmentDto,
  VerifiedDocumentPreview,
} from "../types/cat";

function makePdfSegment(overrides: Partial<SegmentDto> = {}): SegmentDto {
  return {
    id: "seg-pdf-1",
    document_id: "doc-pdf-1",
    node_id: "node-p1",
    ordinal: 1,
    story_type: "pdf_page",
    context_path: "Page 1 / Heading 1",
    page_number: 1,
    pdf_bbox: [56.0, 64.0, 480.0, 96.0],
    extraction_source: "native",
    ocr_confidence: null,
    source_text: "PROCUREMENT FRAMEWORK AGREEMENT",
    source_plain: "PROCUREMENT FRAMEWORK AGREEMENT",
    target_text: "موافقت‌نامه چارچوب تدارکات",
    target_plain: "موافقت‌نامه چارچوب تدارکات",
    status: "confirmed",
    word_count: 3,
    char_count: 31,
    current_revision_no: 2,
    has_blocking_qa: false,
    qa_warning_count: 0,
    is_repetition: false,
    open_comments_count: 0,
    inline_tags: [],
    qa_findings: [],
    lease_holder_id: null,
    lease_expires_at: null,
    updated_at: "2026-10-27T12:00:00Z",
    ...overrides,
  };
}

describe("Phase 4 — Tiered PDF Extraction, Honest OCR Provenance, Bbox Overlay & Translated-DOCX UI", () => {
  const originalCreateObjectURL = URL.createObjectURL;
  const originalRevokeObjectURL = URL.revokeObjectURL;

  beforeEach(() => {
    window.history.pushState({}, "", "/projects/proj-1/documents/doc-pdf-1/preview?tab=visual&page=1&seg=1");
    let seq = 0;
    URL.createObjectURL = vi.fn(() => {
      seq += 1;
      return `blob:mock-pdf-source-page-${seq}`;
    });
    URL.revokeObjectURL = vi.fn();
  });

  afterEach(() => {
    vi.restoreAllMocks();
    URL.createObjectURL = originalCreateObjectURL;
    URL.revokeObjectURL = originalRevokeObjectURL;
  });

  it("distinguishes native lossless format labels from PDF Reflowed Translated-DOCX deliverables", () => {
    expect(formatDeliverableActionLabel("docx")).toBe("Export Reconstructed .docx");
    expect(formatDeliverableActionLabel("json")).toBe("Export Reconstructed .json");
    expect(formatDeliverableActionLabel("pdf")).toBe("Export Reflowed Translated-DOCX (.docx)");
    expect(formatDeliverableActionLabel("pdf_translated_docx")).toBe("Export Reflowed Translated-DOCX (.docx)");
  });

  it("renders SegmentGrid page jump badges, honest NATIVE vs OCR confidence pills, and logical RTL order", async () => {
    const user = userEvent.setup();
    const onInspectPdfPage = vi.fn();
    const textareaRef = { current: null as HTMLTextAreaElement | null };

    const segments: SegmentDto[] = [
      makePdfSegment({
        id: "seg-native-1",
        ordinal: 1,
        page_number: 1,
        extraction_source: "native",
        ocr_confidence: null,
      }),
      makePdfSegment({
        id: "seg-ocr-2",
        ordinal: 2,
        page_number: 2,
        extraction_source: "ocr",
        ocr_confidence: 93.4,
        source_text: "Scanned Annex Verification Clause",
        source_plain: "Scanned Annex Verification Clause",
        target_text: "ماده تایید ضمیمه اسکن‌شده",
        target_plain: "ماده تایید ضمیمه اسکن‌شده",
      }),
      makePdfSegment({
        id: "seg-ocr-low-3",
        ordinal: 3,
        page_number: 2,
        extraction_source: "ocr",
        ocr_confidence: 68.2,
        source_text: "Faint Stamp Serial 2026-AF",
        source_plain: "Faint Stamp Serial 2026-AF",
        target_text: "شماره مهر کمرنگ 2026-AF",
        target_plain: "شماره مهر کمرنگ 2026-AF",
      }),
    ];

    render(
      <SegmentGrid
        segments={segments}
        activeSegmentId="seg-native-1"
        draftText="موافقت‌نامه چارچوب تدارکات"
        saveState="saved"
        sourceLocale="en-US"
        targetLocale="fa-AF"
        sourceRtl={false}
        targetRtl={true}
        currentRole="translator"
        onSelectSegment={vi.fn()}
        onChangeDraft={vi.fn()}
        onInsertAtCursor={vi.fn()}
        onConfirmAndNext={vi.fn()}
        onSaveDraft={vi.fn()}
        onCopySourceToTarget={vi.fn()}
        onInsertMissingTags={vi.fn()}
        onReviewerAction={vi.fn()}
        onInspectPdfPage={onInspectPdfPage}
        textareaRef={textareaRef}
      />
    );

    // Honest NATIVE badge (no fabricated 100% OCR confidence) + honest OCR % badges
    expect(screen.getByText("NATIVE")).toBeInTheDocument();
    expect(screen.getByText("OCR 93%")).toBeInTheDocument();
    expect(screen.getByText("OCR 68%")).toBeInTheDocument();

    // Logical Unicode order preserved without string reversal in RTL textarea
    const editorBox = screen.getByDisplayValue("موافقت‌نامه چارچوب تدارکات");
    expect(editorBox).toHaveAttribute("dir", "rtl");

    // Clicking P.1 triggers jump to source PDF page preview
    await user.click(screen.getByRole("button", { name: "P.1" }));
    expect(onInspectPdfPage).toHaveBeenCalledWith(1, 1);
  });

  it("frames Translated-DOCX honestly in RightDock and displays PDF provenance + source-page jump", async () => {
    const user = userEvent.setup();
    const onInspectPdfPage = vi.fn();
    const concordanceInputRef = { current: null as HTMLInputElement | null };

    vi.spyOn(apiClient.api, "getDocumentQa").mockResolvedValue({
      document_id: "doc-pdf-1",
      total_open_errors: 0,
      total_open_warnings: 0,
      export_ready: true,
      findings: [],
    });
    vi.spyOn(apiClient.api, "listDocumentDeliveries").mockResolvedValue({ items: [] });
    vi.spyOn(apiClient.api, "listDocumentReviewDecisions").mockResolvedValue({
      document_id: "doc-pdf-1",
      items: [],
    });

    const ocrSeg = makePdfSegment({
      id: "seg-ocr-2",
      ordinal: 2,
      page_number: 2,
      pdf_bbox: [48.5, 112.0, 512.0, 148.5],
      extraction_source: "ocr",
      ocr_confidence: 93.4,
    });

    render(
      <RouterProvider>
        <RightDock
          activeTab="qa_export"
          onChangeTab={vi.fn()}
          activeSegment={ocrSeg}
          assistance={null}
          projectId="proj-1"
          primaryTmId={null}
          documentId="doc-pdf-1"
          documentFormat="pdf"
          documentFilename="Hybrid_Packet.pdf"
          currentRole="pm"
          onApplyTmTranslation={vi.fn()}
          onApplyMtSuggestion={vi.fn()}
          onInsertTermText={vi.fn()}
          onJumpToSegmentId={vi.fn()}
          onInspectPdfPage={onInspectPdfPage}
          onDocumentMutated={vi.fn().mockResolvedValue(undefined)}
          concordanceInputRef={concordanceInputRef}
        />
      </RouterProvider>
    );

    await waitFor(() => {
      expect(screen.getByTestId("dock-pdf-translated-docx-note")).toBeInTheDocument();
    });
    expect(screen.getByText(/Editable Reflowed Translated-DOCX Tier:/i)).toBeInTheDocument();
    expect(screen.getByText(/not a pixel-identical PDF layout replica/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Export Reflowed Translated-DOCX \(\.docx\)/i })).toBeInTheDocument();
    expect(screen.getByTestId("dock-pdf-provenance-card")).toHaveTextContent("Tier 2 Isolated OCR Worker");
    expect(screen.getByTestId("dock-pdf-provenance-card")).toHaveTextContent("93.4%");

    await user.click(screen.getByTestId("dock-inspect-pdf-page-btn"));
    expect(onInspectPdfPage).toHaveBeenCalledWith(2, 2);
  });

  it("renders PDF Source Page Context PNG + SVG bbox overlays, switches pages, and runs Retry with OCR", async () => {
    const user = userEvent.setup();

    const pdfPreview: VerifiedDocumentPreview = {
      document_id: "doc-pdf-1",
      source_file_version_id: "sfv-pdf-1",
      version_number: 1,
      filename: "Hybrid_Contract.pdf",
      format: "pdf",
      workflow_status: "in_translation",
      source_locale: "en-US",
      target_locale: "fa-AF",
      source_rtl: false,
      target_rtl: true,
      fidelity_tier: 1,
      fidelity_label: "Tier 1 — Verified Structural Preview (PDF -> Reflowed Translated-DOCX)",
      visual_preview_capability: {
        format: "pdf",
        support_status: "unsupported",
        supported: false,
        adapter_id: null,
        fidelity_tier: null,
        fidelity_label: "Direct PDF Source Page Context Active (Deliverable: Reflowed Translated-DOCX)",
        honest_explanation:
          "PDF source pages are rendered directly in the PDF Source Page Context viewer via bounded PDFium rasterization with bounding-box overlays.",
      },
      artifact_verification: {
        verified: true,
        artifact_id: "art-pdf-1",
        original_filename: "Hybrid_Contract.pdf",
        sha256: "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
        size_bytes: 16384,
        media_type: "application/pdf",
        part_inventory: [{ part_name: "pdf/page-0001", translatable: true }],
      },
      summary: {
        total_blocks: 2,
        total_segments: 2,
        translated_segments: 2,
        confirmed_segments: 2,
        blocking_qa_segments: 0,
        completion_pct: 100,
      },
      blocks: [
        {
          node_id: "node-p1",
          story_kind: "pdf_page",
          part_name: "pdf/page-0001",
          breadcrumb: "Page 1 / Heading 1",
          block_kind: "heading",
          style_name: "Heading 1",
          heading_level: 1,
          table_coords: null,
          segments: [
            {
              segment_id: "seg-pdf-1",
              ordinal: 1,
              status: "confirmed",
              source_text: "PROCUREMENT FRAMEWORK AGREEMENT",
              target_text: "موافقت‌نامه چارچوب تدارکات",
              source_plain: "PROCUREMENT FRAMEWORK AGREEMENT",
              target_plain: "موافقت‌نامه چارچوب تدارکات",
              display_plain: "موافقت‌نامه چارچوب تدارکات",
              display_tagged: "موافقت‌نامه چارچوب تدارکات",
              is_translated: true,
              has_blocking_qa: false,
              qa_warning_count: 0,
              inline_tags: [],
            },
          ],
        },
      ],
    };

    const visualState: DocumentVisualPreviewState = {
      document_id: "doc-pdf-1",
      source_file_version_id: "sfv-pdf-1",
      filename: "Hybrid_Contract.pdf",
      format: "pdf",
      source_locale: "en-US",
      target_locale: "fa-AF",
      source_rtl: false,
      target_rtl: true,
      mode: "source",
      tier1_preserved: true,
      sidecar_configured: false,
      capability: pdfPreview.visual_preview_capability!,
      current_content_watermark_sha256: "aaaa",
      latest_render: null,
    };

    const pdfState: PdfDocumentStateResponse = {
      document_id: "doc-pdf-1",
      source_file_version_id: "sfv-pdf-1",
      version_number: 1,
      filename: "Hybrid_Contract.pdf",
      format: "pdf",
      source_locale: "en-US",
      target_locale: "fa-AF",
      source_rtl: false,
      target_rtl: true,
      workflow_status: "in_translation",
      source_artifact_id: "art-pdf-1",
      source_sha256: "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
      source_verified: true,
      bbox_coordinate_space: "pdf_top_left_pt",
      warnings: [],
      output_tier: {
        export_format: "pdf_translated_docx",
        canonical_extension: ".docx",
        label: "Translated DOCX from PDF (Editable Reflowed Deliverable)",
        honest_framing:
          "Exports an editable, reflowed Word (.docx) document preserving headings, paragraphs, evidenced tables, and RTL directionality while keeping the source PDF immutable.",
      },
      extraction_summary: {
        extraction_mode: "hybrid",
        page_count: 2,
        overall_provenance: "hybrid",
        native_pages_count: 1,
        ocr_pages_count: 1,
        hybrid_pages_count: 0,
        unreadable_pages_count: 0,
        duplicate_suppressed_pages_count: 1,
        ocr_confidence_mean: 91.8,
        total_segments: 2,
        total_words: 67,
      },
      ocr_capabilities: {
        configured: true,
        available: true,
        engine_name: "tesseract",
        engine_version: "5.3.0",
        installed_languages: ["ara", "eng", "fas", "pus"],
        unavailable_reason: null,
      },
      pages: [
        {
          page_index: 0,
          page_number: 1,
          width_pt: 595.28,
          height_pt: 841.89,
          rotation_deg: 0,
          extraction_method: "native",
          native_char_count: 245,
          ocr_char_count: 0,
          word_count: 38,
          image_count: 0,
          has_invisible_text_layer: false,
          duplicate_layer_suppressed: false,
          ocr_engine: null,
          ocr_engine_version: null,
          ocr_languages: [],
          ocr_dpi: null,
          ocr_confidence_mean: null,
          ocr_confidence_min: null,
          preview_image_url: "/api/v1/documents/doc-pdf-1/pdf/pages/1.png",
          preview_cached: false,
          warnings: [],
          diagnostics: {},
          regions: [
            {
              node_id: "node-p1",
              block_kind: "heading",
              bbox: [56.0, 64.0, 480.0, 96.0],
              extraction_source: "native",
              ocr_confidence: null,
              segment_ids: ["seg-pdf-1"],
              segment_ordinals: [1],
              first_segment_ordinal: 1,
            },
          ],
        },
        {
          page_index: 1,
          page_number: 2,
          width_pt: 595.28,
          height_pt: 841.89,
          rotation_deg: 0,
          extraction_method: "ocr",
          native_char_count: 0,
          ocr_char_count: 190,
          word_count: 29,
          image_count: 1,
          has_invisible_text_layer: true,
          duplicate_layer_suppressed: true,
          ocr_engine: "tesseract",
          ocr_engine_version: "5.3.0",
          ocr_languages: ["eng", "fas"],
          ocr_dpi: 220,
          ocr_confidence_mean: 91.8,
          ocr_confidence_min: 84.0,
          preview_image_url: "/api/v1/documents/doc-pdf-1/pdf/pages/2.png",
          preview_cached: false,
          warnings: [],
          diagnostics: {},
          regions: [
            {
              node_id: "node-p2",
              block_kind: "paragraph",
              bbox: [52.0, 110.0, 510.0, 160.0],
              extraction_source: "ocr",
              ocr_confidence: 91.8,
              segment_ids: ["seg-pdf-2"],
              segment_ordinals: [2],
              first_segment_ordinal: 2,
            },
          ],
        },
      ],
    };

    vi.spyOn(apiClient.api, "getDocumentPreview").mockResolvedValue(pdfPreview);
    vi.spyOn(apiClient.api, "getDocumentVisualPreview").mockResolvedValue(visualState);
    vi.spyOn(apiClient.api, "getDocumentPdfState").mockResolvedValue(pdfState);
    vi.spyOn(apiClient, "fetchAuthenticatedBlob").mockResolvedValue(
      new Blob(["fake-png-bytes"], { type: "image/png" })
    );
    const reprocessSpy = vi.spyOn(apiClient.api, "reprocessDocumentPdfOcr").mockResolvedValue({
      status: "reprocessed",
      previous_document_id: "doc-pdf-1",
      previous_version_number: 1,
      carried_over_segments: 2,
      carried_over_confirmed: 2,
      document: {
        id: "doc-pdf-v2",
        source_file_version_id: "sfv-pdf-2",
        version_number: 2,
        version_state: "active",
        project_id: "proj-1",
        filename: "Hybrid_Contract.pdf",
        format: "pdf",
        workflow_status: "in_translation",
        assigned_translator_id: null,
        assigned_translator_name: null,
        assigned_reviewer_id: null,
        assigned_reviewer_name: null,
        due_at: null,
        source_locale: "en-US",
        target_locale: "fa-AF",
        source_rtl: false,
        target_rtl: true,
        source_sha256: "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
        parser_version: "pdf-tiered-v1",
        segmentation_version: "v1.0",
        total_segments: 2,
        total_words: 67,
        confirmed_words: 67,
        status_counts: { confirmed: 2 },
        blocking_qa_segments: 0,
        open_qa_errors: 0,
        open_qa_warnings: 0,
        open_comments_count: 0,
        completion_pct: 100,
        part_inventory: [],
        warnings: [],
        created_at: "2026-10-27T12:00:00Z",
        updated_at: "2026-10-27T12:05:00Z",
      },
    });

    const { container } = render(
      <RouterProvider>
        <DocumentPreviewView projectId="proj-1" documentId="doc-pdf-1" />
      </RouterProvider>
    );

    const viewer = await screen.findByTestId("pdf-source-context-viewer");
    expect(viewer).toBeInTheDocument();
    expect(screen.getByText(/1 Native \/ 1 OCR Pages/i)).toBeInTheDocument();
    expect(screen.getByText(/Mean OCR: 91\.8%/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Export Reflowed Translated-DOCX \(\.docx\)/i })).toBeInTheDocument();

    // Verify SVG bounding-box `<rect>` overlay rendered over the rasterized PNG page
    await waitFor(() => {
      expect(container.querySelectorAll("svg rect").length).toBeGreaterThanOrEqual(1);
    });

    // Switch to Page 2 and inspect OCR + Duplicate Layer Suppressed telemetry
    await user.click(screen.getByTestId("pdf-page-next-btn"));
    await waitFor(() => {
      expect(screen.getByText(/Duplicate Layer Suppressed:/i)).toBeInTheDocument();
    });
    expect(screen.getByText(/Installed traineddata: ara, eng, fas, pus/i)).toBeInTheDocument();
    expect(screen.getByText(/eng\+fas/i)).toBeInTheDocument();

    // Trigger Retry with OCR -> calls reprocessDocumentPdfOcr and routes to new v2 document
    await user.click(screen.getByTestId("pdf-reprocess-ocr-btn"));
    await waitFor(() => {
      expect(reprocessSpy).toHaveBeenCalledTimes(1);
    });
    expect(window.location.pathname).toContain("/projects/proj-1/documents/doc-pdf-v2/preview");
  });
});
