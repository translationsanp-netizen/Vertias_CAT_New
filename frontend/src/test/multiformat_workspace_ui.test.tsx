import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { setDevActorHeader, setStoredSessionToken } from "../api/client";
import { DocumentPreviewView } from "../components/DocumentPreviewView";
import { ProjectDetailView } from "../components/ProjectsAndWorkspace";
import { RightDock } from "../components/RightDock";
import { RouterProvider } from "../router";
import {
  SUPPORTED_SOURCE_ACCEPT,
  formatExportFormatLabel,
  resolveFormatExtension,
} from "../types/cat";
import type { ProjectDetail, VerifiedDocumentPreview } from "../types/cat";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function binaryResponse(bytes: Uint8Array, contentType: string): Response {
  return new Response(bytes.slice().buffer, {
    status: 200,
    headers: { "Content-Type": contentType },
  });
}

describe("Multi-Format Workspace, Preview, and Export UI", () => {
  const originalFetch = globalThis.fetch;
  let capturedDownloads: Array<{ downloadAttr: string }> = [];
  let createObjectUrlSpy: { mockRestore: () => void };
  let revokeObjectUrlSpy: { mockRestore: () => void };
  let anchorClickSpy: { mockRestore: () => void };

  beforeEach(() => {
    capturedDownloads = [];
    setStoredSessionToken("tok-multiformat-test");
    setDevActorHeader(null);

    if (typeof URL.createObjectURL !== "function") {
      Object.defineProperty(URL, "createObjectURL", {
        configurable: true,
        writable: true,
        value: () => "blob:init",
      });
    }
    if (typeof URL.revokeObjectURL !== "function") {
      Object.defineProperty(URL, "revokeObjectURL", {
        configurable: true,
        writable: true,
        value: () => undefined,
      });
    }

    createObjectUrlSpy = vi.spyOn(URL, "createObjectURL").mockImplementation(() => "blob:mf-1");
    revokeObjectUrlSpy = vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => undefined);
    anchorClickSpy = vi
      .spyOn(HTMLAnchorElement.prototype, "click")
      .mockImplementation(function mockClick(this: HTMLAnchorElement) {
        capturedDownloads.push({ downloadAttr: this.download });
      });
  });

  afterEach(() => {
    globalThis.fetch = originalFetch;
    setStoredSessionToken(null);
    createObjectUrlSpy.mockRestore();
    revokeObjectUrlSpy.mockRestore();
    anchorClickSpy.mockRestore();
    vi.restoreAllMocks();
  });

  it("maps format extensions and export labels across native formats, XLIFF, YAML, gettext and RESX", () => {
    expect(SUPPORTED_SOURCE_ACCEPT).toContain(".docx");
    expect(SUPPORTED_SOURCE_ACCEPT).toContain(".xlsx");
    expect(SUPPORTED_SOURCE_ACCEPT).toContain(".pptx");
    expect(SUPPORTED_SOURCE_ACCEPT).toContain(".html");
    expect(SUPPORTED_SOURCE_ACCEPT).toContain(".xml");
    expect(SUPPORTED_SOURCE_ACCEPT).toContain(".md");
    expect(SUPPORTED_SOURCE_ACCEPT).toContain(".json");
    expect(SUPPORTED_SOURCE_ACCEPT).toContain(".idml");
    expect(resolveFormatExtension("idml")).toBe(".idml");
    expect(resolveFormatExtension(null, "dossier.idml")).toBe(".idml");
    expect(formatExportFormatLabel("idml")).toBe("InDesign IDML (.idml)");
    expect(SUPPORTED_SOURCE_ACCEPT).toContain(".xlf");
    expect(SUPPORTED_SOURCE_ACCEPT).toContain(".xliff");
    expect(resolveFormatExtension("xliff")).toBe(".xlf");
    expect(resolveFormatExtension(null, "bilingual.xlf")).toBe(".xlf");
    expect(formatExportFormatLabel("xliff")).toBe("XLIFF 1.2 (.xlf)");
    expect(SUPPORTED_SOURCE_ACCEPT).toContain(".yaml");
    expect(SUPPORTED_SOURCE_ACCEPT).toContain(".yml");
    expect(resolveFormatExtension("yaml")).toBe(".yaml");
    expect(resolveFormatExtension(null, "messages.yml")).toBe(".yml");
    expect(formatExportFormatLabel("yaml")).toBe("YAML Localization (.yaml)");
    expect(SUPPORTED_SOURCE_ACCEPT).toContain(".po");
    expect(SUPPORTED_SOURCE_ACCEPT).toContain(".pot");
    expect(SUPPORTED_SOURCE_ACCEPT).toContain(".resx");
    expect(resolveFormatExtension("po")).toBe(".po");
    expect(resolveFormatExtension(null, "messages.po")).toBe(".po");
    expect(resolveFormatExtension(null, "messages.pot")).toBe(".pot");
    expect(resolveFormatExtension("resx")).toBe(".resx");
    expect(resolveFormatExtension(null, "Strings.resx")).toBe(".resx");
    expect(formatExportFormatLabel("po")).toBe("GNU gettext Catalog (.po)");
    expect(formatExportFormatLabel("pot")).toBe("Gettext Template (.pot)");
    expect(formatExportFormatLabel("resx")).toBe(".NET RESX Resources (.resx)");
    // Android res/values files keep the .xml extension but are their own specialist
    // resource workflow: the label and extension must not alias generic XML.
    expect(SUPPORTED_SOURCE_ACCEPT).toContain(".xml");
    expect(resolveFormatExtension("android_resources")).toBe(".xml");
    expect(resolveFormatExtension(null, "strings.xml")).toBe(".xml");
    expect(formatExportFormatLabel("android_resources")).toBe("Android Resources (.xml)");
    expect(formatExportFormatLabel("android_resources")).not.toBe(
      formatExportFormatLabel("xml")
    );
    // Apple localization resources are three separate specialist workflows: their own
    // extensions, their own labels, never aliased to generic JSON/XML/text.
    expect(SUPPORTED_SOURCE_ACCEPT).toContain(".strings");
    expect(SUPPORTED_SOURCE_ACCEPT).toContain(".stringsdict");
    expect(SUPPORTED_SOURCE_ACCEPT).toContain(".xcstrings");
    expect(resolveFormatExtension("apple_strings")).toBe(".strings");
    expect(resolveFormatExtension("apple_stringsdict")).toBe(".stringsdict");
    expect(resolveFormatExtension("xcstrings")).toBe(".xcstrings");
    expect(resolveFormatExtension(null, "Localizable.strings")).toBe(".strings");
    expect(resolveFormatExtension(null, "Localizable.stringsdict")).toBe(".stringsdict");
    expect(resolveFormatExtension(null, "Localizable.xcstrings")).toBe(".xcstrings");
    expect(formatExportFormatLabel("apple_strings")).toBe("Apple Strings (.strings)");
    expect(formatExportFormatLabel("apple_stringsdict")).toBe(
      "Apple Stringsdict (.stringsdict)"
    );
    expect(formatExportFormatLabel("xcstrings")).toBe("Xcode String Catalog (.xcstrings)");
    expect(formatExportFormatLabel("xcstrings")).not.toBe(formatExportFormatLabel("json"));
    expect(SUPPORTED_SOURCE_ACCEPT).toContain(".sdlxliff");
    expect(resolveFormatExtension("sdlxliff")).toBe(".sdlxliff");
    expect(resolveFormatExtension(null, "sample.sdlxliff")).toBe(".sdlxliff");
    expect(formatExportFormatLabel("sdlxliff")).toBe(
      "SDL Trados Studio Bilingual (.sdlxliff)"
    );
    // memoQ bilingual documents are a distinct vendor dialect with their own extension.
    expect(SUPPORTED_SOURCE_ACCEPT).toContain(".mqxliff");
    expect(resolveFormatExtension("mqxliff")).toBe(".mqxliff");
    expect(resolveFormatExtension(null, "sample.mqxliff")).toBe(".mqxliff");
    expect(formatExportFormatLabel("mqxliff")).toBe("memoQ Bilingual (.mqxliff)");
    expect(formatExportFormatLabel("mqxliff")).not.toBe(formatExportFormatLabel("xliff12"));
    // Phrase/Memsource MXLIFF is its own vendor dialect, not a memoQ or generic XLIFF alias.
    expect(SUPPORTED_SOURCE_ACCEPT).toContain(".mxliff");
    expect(resolveFormatExtension("mxliff")).toBe(".mxliff");
    expect(resolveFormatExtension(null, "sample.mxliff")).toBe(".mxliff");
    expect(formatExportFormatLabel("mxliff")).toBe(
      "Phrase/Memsource Bilingual (.mxliff)"
    );
    expect(formatExportFormatLabel("mxliff")).not.toBe(
      formatExportFormatLabel("mqxliff")
    );
    expect(formatExportFormatLabel("mxliff")).not.toBe(formatExportFormatLabel("xliff12"));
    // Wordfast TXLF is its own vendor dialect (XLIFF 1.2 + gs4tr extension), not an alias.
    expect(SUPPORTED_SOURCE_ACCEPT).toContain(".txlf");
    expect(resolveFormatExtension("txlf")).toBe(".txlf");
    expect(resolveFormatExtension(null, "sample.txlf")).toBe(".txlf");
    expect(formatExportFormatLabel("txlf")).toBe("Wordfast TXLF (.txlf)");
    expect(formatExportFormatLabel("txlf")).not.toBe(formatExportFormatLabel("xliff12"));
    expect(formatExportFormatLabel("txlf")).not.toBe(formatExportFormatLabel("mxliff"));
    // OASIS XLIFF 2.0 shares the .xlf extension with 1.2 but is labelled honestly.
    expect(SUPPORTED_SOURCE_ACCEPT).toContain(".xlf");
    expect(resolveFormatExtension("xliff2")).toBe(".xlf");
    expect(resolveFormatExtension(null, "bilingual_2.xlf")).toBe(".xlf");
    expect(formatExportFormatLabel("xliff2")).toBe("XLIFF 2.0 (.xlf)");
    expect(formatExportFormatLabel("xliff2")).not.toBe(formatExportFormatLabel("xliff12"));
    // OASIS XLIFF 2.1 reuses .xlf *and* the 2.0 core namespace, so only the label keeps the
    // declared version explicit — it must never collapse into the 2.0 or 1.2 label.
    expect(SUPPORTED_SOURCE_ACCEPT).toContain(".xlf");
    expect(resolveFormatExtension("xliff21")).toBe(".xlf");
    expect(resolveFormatExtension(null, "bilingual_21.xlf")).toBe(".xlf");
    expect(formatExportFormatLabel("xliff21")).toBe("XLIFF 2.1 (.xlf)");
    expect(formatExportFormatLabel("xliff21")).not.toBe(
      formatExportFormatLabel("xliff2")
    );
    expect(formatExportFormatLabel("xliff21")).not.toBe(
      formatExportFormatLabel("xliff12")
    );
    // OASIS XLIFF 2.2 reuses .xlf again but moved to *its own* core namespace, and it is a
    // Committee Specification (13 March 2025), not an OASIS Standard: the label says 2.2 and
    // never collapses into the 2.0 or 2.1 label.
    expect(SUPPORTED_SOURCE_ACCEPT).toContain(".xlf");
    expect(resolveFormatExtension("xliff22")).toBe(".xlf");
    expect(resolveFormatExtension(null, "bilingual_22.xlf")).toBe(".xlf");
    expect(formatExportFormatLabel("xliff22")).toBe("XLIFF 2.2 (.xlf)");
    expect(formatExportFormatLabel("xliff22")).not.toBe(
      formatExportFormatLabel("xliff21")
    );
    expect(formatExportFormatLabel("xliff22")).not.toBe(
      formatExportFormatLabel("xliff2")
    );
    expect(formatExportFormatLabel("xliff22")).not.toBe(
      formatExportFormatLabel("xliff12")
    );

    expect(resolveFormatExtension("docx")).toBe(".docx");
    expect(resolveFormatExtension("xlsx")).toBe(".xlsx");
    expect(resolveFormatExtension("pptx")).toBe(".pptx");
    expect(resolveFormatExtension("html", "index.htm")).toBe(".htm");
    expect(resolveFormatExtension("html", "portal.html")).toBe(".html");
    expect(resolveFormatExtension("xml")).toBe(".xml");
    expect(resolveFormatExtension("md", "README.markdown")).toBe(".markdown");
    expect(resolveFormatExtension("md", "guide.md")).toBe(".md");
    expect(resolveFormatExtension("json")).toBe(".json");
    expect(resolveFormatExtension("xliff12")).toBe(".xlf");

    expect(formatExportFormatLabel("xlsx")).toBe("Native Excel (.xlsx)");
    expect(formatExportFormatLabel("pptx")).toBe("Native PowerPoint (.pptx)");
    expect(formatExportFormatLabel("json")).toBe("Native JSON (.json)");
    expect(formatExportFormatLabel("xliff12")).toBe("XLIFF 1.2 (.xlf)");
  });

  it("renders format-accurate preview export & structural verification for .json and .xlsx", async () => {
    const user = userEvent.setup();
    const jsonPreview: VerifiedDocumentPreview = {
      document_id: "doc-json-1",
      source_file_version_id: "sfv-json-1",
      version_number: 1,
      filename: "messages.json",
      format: "json",
      workflow_status: "in_translation",
      source_locale: "en-US",
      target_locale: "fa-AF",
      source_rtl: false,
      target_rtl: true,
      fidelity_tier: 1,
      fidelity_label: "Verified Structural Preview (.json)",
      artifact_verification: {
        verified: true,
        artifact_id: "art-json-1",
        original_filename: "messages.json",
        sha256: "1111aaaa",
        size_bytes: 128,
        media_type: "application/json",
        part_inventory: [{ part_name: "messages.json" }],
      },
      summary: {
        total_blocks: 1,
        total_segments: 1,
        translated_segments: 1,
        confirmed_segments: 1,
        blocking_qa_segments: 0,
        completion_pct: 100,
      },
      blocks: [
        {
          node_id: "n-1",
          story_kind: "json",
          part_name: "messages.json",
          breadcrumb: "welcome (Shown on dashboard)",
          style_name: "json_string",
          heading_level: null,
          table_coords: null,
          block_kind: "key_value",
          segments: [
            {
              segment_id: "seg-j-1",
              ordinal: 1,
              status: "confirmed",
              source_text: "Welcome <ph1/>",
              target_text: "خوش آمدید <ph1/>",
              source_plain: "Welcome {{user}}",
              target_plain: "خوش آمدید {{user}}",
              display_plain: "خوش آمدید {{user}}",
              display_tagged: "خوش آمدید <ph1/>",
              is_translated: true,
              has_blocking_qa: false,
              qa_warning_count: 0,
              inline_tags: [
                {
                  tag_code: "ph1",
                  kind: "placeholder",
                  pair_code: null,
                  display_label: "{{user}}",
                  protected_text: "{{user}}",
                },
              ],
            },
          ],
        },
      ],
    };

    const jsonBytes = new TextEncoder().encode('{"welcome": "خوش آمدید {{user}}"}\n');

    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url === "/api/v1/documents/doc-json-1/preview") {
        return jsonResponse(jsonPreview);
      }
      if (url === "/api/v1/documents/doc-json-1/export") {
        return jsonResponse({
          export_artifact_id: "art-json-exp",
          export_filename: "messages_fa-AF.json",
          export_format: "json",
          media_type: "application/json",
          sha256: "2222bbbb",
          download_url: "/api/v1/artifacts/art-json-exp/download",
          validation: {
            valid: true,
            format: ".json",
          },
        });
      }
      if (url === "/api/v1/artifacts/art-json-exp/download") {
        return binaryResponse(jsonBytes, "application/json");
      }
      throw new Error(`Unexpected URL: ${url}`);
    }) as typeof fetch;

    render(
      <RouterProvider>
        <DocumentPreviewView projectId="proj-1" documentId="doc-json-1" />
      </RouterProvider>
    );

    await screen.findByText("messages.json");
    const exportBtn = screen.getByRole("button", { name: /Export Validated \.json/i });
    await user.click(exportBtn);

    await screen.findByText(/structural integrity verified/i);
    const dlBtn = await screen.findByRole("button", { name: /Download \.json/i });
    await user.click(dlBtn);

    await waitFor(() => {
      expect(capturedDownloads).toHaveLength(1);
    });
    expect(capturedDownloads[0].downloadAttr).toBe("messages_fa-AF.json");
  });

  it("renders RightDock multi-format native export (.xlsx) and ProjectDetailView multi-format ledger", async () => {
    const user = userEvent.setup();
    const xlsxBytes = new Uint8Array([0x50, 0x4b, 0x03, 0x04]);

    const projectFixture: ProjectDetail = {
      id: "proj-mf",
      name: "Multi-Format Release",
      description: "",
      client_name: "MoF",
      domain: "finance",
      source_locale: "en-US",
      target_locale: "fa-AF",
      source_rtl: false,
      target_rtl: true,
      status: "active",
      segmentation_profile_version: "srx-default-v1",
      primary_tm_id: null,
      primary_termbase_id: null,
      active_documents_count: 1,
      superseded_versions_count: 0,
      total_versions_count: 1,
      failed_jobs_count: 0,
      total_segments: 2,
      confirmed_segments: 2,
      reviewed_segments: 2,
      total_words: 12,
      confirmed_words: 12,
      qa_open_errors: 0,
      qa_open_warnings: 0,
      completion_pct: 100,
      created_at: "2026-11-11T00:00:00Z",
      updated_at: "2026-11-11T00:00:00Z",
      qa_settings: {},
      tm_entry_count: 0,
      termbase_concept_count: 0,
      documents: [],
      version_history: [],
      recent_jobs: [],
      audit_events: [],
    };

    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url === "/api/v1/documents/doc-xlsx-1/deliveries") {
        return jsonResponse({ items: [] });
      }
      if (url.includes("/api/v1/documents/doc-xlsx-1/qa")) {
        return jsonResponse({
          document_id: "doc-xlsx-1",
          total_open_errors: 0,
          total_open_warnings: 0,
          export_ready: true,
          findings: [],
        });
      }
      if (url === "/api/v1/documents/doc-xlsx-1/export") {
        return jsonResponse({
          export_artifact_id: "art-xlsx-exp",
          export_filename: "budget_fa-AF.xlsx",
          export_format: "xlsx",
          sha256: "3333cccc",
          download_url: "/api/v1/artifacts/art-xlsx-exp/download",
          validation: {
            valid: true,
            checked_xml_parts: 5,
          },
        });
      }
      if (url === "/api/v1/artifacts/art-xlsx-exp/download") {
        return binaryResponse(
          xlsxBytes,
          "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        );
      }
      if (url === "/api/v1/projects/proj-mf") {
        return jsonResponse(projectFixture);
      }
      if (url === "/api/v1/deliveries?project_id=proj-mf") {
        return jsonResponse({
          items: [
            {
              id: "deliv-xlsx-1",
              document_id: "doc-xlsx-1",
              project_id: "proj-mf",
              artifact_id: "art-xlsx-exp",
              export_format: "xlsx",
              filename: "budget_fa-AF.xlsx",
              sha256: "3333cccc",
              size_bytes: 4096,
              exported_by_name: "Mariam Karimi",
              qa_errors_count: 0,
              qa_warnings_count: 0,
              validation: {},
              notes: "",
              download_url: "/api/v1/artifacts/art-xlsx-exp/download",
              created_at: "2026-11-11T01:00:00Z",
            },
          ],
        });
      }
      if (url.startsWith("/api/v1/projects/proj-mf/delivery-packages")) {
        return jsonResponse({ items: [] });
      }
      if (url.startsWith("/api/v1/projects/proj-mf/client-access")) {
        return jsonResponse({ memberships: [] });
      }
      if (url.startsWith("/api/v1/projects/proj-mf/resources")) {
        return jsonResponse({ tm_bindings: [], termbase_bindings: [] });
      }
      return jsonResponse({ items: [] });
    }) as typeof fetch;

    const concRef = { current: null as HTMLInputElement | null };
    render(
      <RightDock
        activeTab="qa_export"
        onChangeTab={() => undefined}
        activeSegment={null}
        assistance={null}
        projectId="proj-mf"
        primaryTmId={null}
        documentId="doc-xlsx-1"
        documentFormat="xlsx"
        documentFilename="budget.xlsx"
        currentRole="translator"
        onApplyTmTranslation={() => undefined}
          onApplyMtSuggestion={() => undefined}
        onInsertTermText={() => undefined}
        onJumpToSegmentId={() => undefined}
        onDocumentMutated={async () => undefined}
        concordanceInputRef={concRef}
      />
    );

    const exportBtn = await screen.findByRole("button", { name: /Export Reconstructed \.xlsx/i });
    await user.click(exportBtn);
    await screen.findByText(/5 XML parts verified/i);
    const dlLink = await screen.findByTestId("download-docx-link");
    await user.click(dlLink);

    await waitFor(() => {
      expect(capturedDownloads).toHaveLength(1);
    });
    expect(capturedDownloads[0].downloadAttr).toBe("budget_fa-AF.xlsx");

    render(
      <RouterProvider>
        <ProjectDetailView projectId="proj-mf" currentRole="pm" actors={[]} />
      </RouterProvider>
    );

    await screen.findByText("Multi-Format Release");
    const fileInput = document.querySelector('input[type="file"]') as HTMLInputElement;
    expect(fileInput.accept).toBe(SUPPORTED_SOURCE_ACCEPT);
  });

  it("renders multi-format Markdown heading typography and accurate non-OOXML structure inventory", async () => {
    const user = userEvent.setup();
    const mdPreviewFixture: VerifiedDocumentPreview = {
      document_id: "doc-md-1",
      source_file_version_id: "sfv-md-1",
      version_number: 1,
      filename: "guide.md",
      format: "md",
      workflow_status: "in_translation",
      source_locale: "en-US",
      target_locale: "fa-AF",
      source_rtl: false,
      target_rtl: true,
      fidelity_tier: 1,
      fidelity_label: "Verified Structural Preview (.md)",
      artifact_verification: {
        verified: true,
        artifact_id: "art-md-1",
        original_filename: "guide.md",
        sha256: "99887766554433221100ffeeddccbbaa",
        size_bytes: 512,
        media_type: "text/markdown",
        part_inventory: [
          {
            part_name: "guide.md",
            content_type: "text/markdown",
            translatable: true,
          },
        ],
      },
      summary: {
        total_blocks: 1,
        total_segments: 1,
        translated_segments: 1,
        confirmed_segments: 1,
        blocking_qa_segments: 0,
        completion_pct: 100,
      },
      blocks: [
        {
          node_id: "node-md-h1",
          story_kind: "markdown",
          part_name: "guide.md",
          breadcrumb: "Markdown > H1",
          style_name: "Heading 1",
          heading_level: 1,
          table_coords: null,
          block_kind: "heading",
          segments: [
            {
              segment_id: "seg-md-1",
              ordinal: 1,
              status: "confirmed",
              source_text: "Registration Guide",
              target_text: "رهنمای ثبت‌نام",
              source_plain: "Registration Guide",
              target_plain: "رهنمای ثبت‌نام",
              display_plain: "رهنمای ثبت‌نام",
              display_tagged: "رهنمای ثبت‌نام",
              is_translated: true,
              has_blocking_qa: false,
              qa_warning_count: 0,
              inline_tags: [],
            },
          ],
        },
      ],
    };

    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url === "/api/v1/documents/doc-md-1/preview") {
        return jsonResponse(mdPreviewFixture);
      }
      if (url === "/api/v1/documents/doc-md-1/deliveries") {
        return jsonResponse({ items: [] });
      }
      throw new Error(`Unexpected URL: ${url}`);
    }) as typeof fetch;

    render(
      <RouterProvider>
        <DocumentPreviewView projectId="proj-1" documentId="doc-md-1" />
      </RouterProvider>
    );

    const headingEl = await screen.findByText(/رهنمای ثبت‌نام/i);
    expect(headingEl.parentElement?.style.fontWeight).toBe("700");
    expect(headingEl.parentElement?.style.fontSize).toBe("21px");
    expect(screen.queryByText("markdown")).toBeNull();

    const structureTab = screen.getByRole("tab", {
      name: /Source Artifact & Structure Integrity \(1\)/i,
    });
    await user.click(structureTab);

    await screen.findByText("Verified Source Artifact Inventory");
    expect(screen.getByText("text/markdown")).toBeTruthy();
    expect(screen.getByText("Segmented & Reconstructed")).toBeTruthy();
  });
});

