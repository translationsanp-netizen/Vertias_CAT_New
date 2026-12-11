import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import frontendPackageJson from "../../package.json";
import frontendVercelConfig from "../../vercel.json";
import {
  AUTH_SESSION_EXPIRED_EVENT,
  downloadAuthenticatedFile,
  getStoredSessionToken,
  resolveDownloadFilename,
  setDevActorHeader,
  setStoredSessionToken,
} from "../api/client";
import { DocumentPreviewView } from "../components/DocumentPreviewView";
import {
  TermbaseManagementView,
  TmManagementView,
} from "../components/LinguisticResourcesViews";
import { ProjectDetailView } from "../components/ProjectsAndWorkspace";
import { RightDock } from "../components/RightDock";
import { RouterProvider } from "../router";
import { ApiClientError } from "../types/cat";
import type { ExportDeliveryItem, ProjectDetail, VerifiedDocumentPreview } from "../types/cat";

const SAMPLE_DOCX_BYTES = new Uint8Array([
  0x50, 0x4b, 0x03, 0x04, 0x14, 0x00, 0x06, 0x00, 0x08, 0x00, 0x21, 0x42, 0xaa, 0x55, 0xfe, 0x01,
]);
const SAMPLE_XLIFF_BYTES = new TextEncoder().encode(
  '<?xml version="1.0" encoding="UTF-8"?><xliff version="1.2"><file original="doc.docx"/></xliff>'
);
const SAMPLE_TMX_BYTES = new TextEncoder().encode(
  '<?xml version="1.0" encoding="UTF-8"?><tmx version="1.4"><body><tu/></body></tmx>'
);
const SAMPLE_TBX_BYTES = new TextEncoder().encode(
  '<?xml version="1.0" encoding="UTF-8"?><martif type="TBX"><text><body/></text></martif>'
);
const SAMPLE_CSV_BYTES = new TextEncoder().encode(
  "source_locale,source_term,target_locale,target_term,status\nen-US,Grant,fa-AF,کمک مالی,preferred\n"
);

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function binaryResponse(
  bytes: Uint8Array,
  contentType: string,
  contentDisposition?: string
): Response {
  const headers: Record<string, string> = { "Content-Type": contentType };
  if (contentDisposition) {
    headers["Content-Disposition"] = contentDisposition;
  }
  return new Response(bytes.slice().buffer, { status: 200, headers });
}

describe("DEF-010 Authenticated Browser Downloads & Vercel SPA Config", () => {
  const originalFetch = globalThis.fetch;
  let capturedDownloads: Array<{
    blob: Blob;
    objectUrl: string;
    downloadAttr: string;
    hrefAttr: string;
  }> = [];
  let createObjectUrlSpy: { mockRestore: () => void };
  let revokeObjectUrlSpy: { mockRestore: () => void };
  let anchorClickSpy: { mockRestore: () => void };

  beforeEach(() => {
    capturedDownloads = [];
    setStoredSessionToken("test_bearer_session_secret_987654");
    setDevActorHeader(null);

    let seq = 0;
    let latestBlob: Blob | null = null;
    createObjectUrlSpy = vi
      .spyOn(URL, "createObjectURL")
      .mockImplementation((obj: Blob | MediaSource) => {
        latestBlob = obj as Blob;
        return `blob:http://localhost/dl-${++seq}`;
      });
    revokeObjectUrlSpy = vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => {});
    anchorClickSpy = vi
      .spyOn(HTMLAnchorElement.prototype, "click")
      .mockImplementation(function (this: HTMLAnchorElement) {
        if (latestBlob) {
          capturedDownloads.push({
            blob: latestBlob,
            objectUrl: this.href,
            downloadAttr: this.download,
            hrefAttr: this.getAttribute("href") || "",
          });
        }
      });
  });

  afterEach(() => {
    globalThis.fetch = originalFetch;
    setStoredSessionToken(null);
    setDevActorHeader(null);
    vi.restoreAllMocks();
  });

  it("downloads binary Blob with Authorization header, preserves byte-for-byte integrity & filename, revokes temporary URL, and leaks zero tokens", async () => {
    const logSpy = vi.spyOn(console, "log").mockImplementation(() => {});
    const warnSpy = vi.spyOn(console, "warn").mockImplementation(() => {});
    const errorSpy = vi.spyOn(console, "error").mockImplementation(() => {});

    let seenUrl = "";
    let seenAuthHeader: string | null = null;

    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      seenUrl = String(input);
      seenAuthHeader = new Headers(init?.headers).get("Authorization");
      return binaryResponse(
        SAMPLE_DOCX_BYTES,
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        'attachment; filename="Contract_Validated_fa-AF.docx"'
      );
    }) as typeof fetch;

    const result = await downloadAuthenticatedFile("/api/v1/artifacts/art-docx-1/download", {
      fallbackFilename: "fallback.docx",
      expectedExtension: ".docx",
    });

    expect(seenUrl).toBe("/api/v1/artifacts/art-docx-1/download");
    expect(seenUrl).not.toContain("test_bearer_session_secret_987654");
    expect(seenAuthHeader).toBe("Bearer test_bearer_session_secret_987654");

    expect(result.filename).toBe("Contract_Validated_fa-AF.docx");
    expect(result.size).toBe(SAMPLE_DOCX_BYTES.byteLength);

    // Exact binary integrity check
    const roundTripBytes = new Uint8Array(await new Response(result.blob).arrayBuffer());
    expect(Array.from(roundTripBytes)).toEqual(Array.from(SAMPLE_DOCX_BYTES));

    // Anchor click + temporary URL lifecycle
    expect(anchorClickSpy).toHaveBeenCalledTimes(1);
    expect(capturedDownloads).toHaveLength(1);
    expect(capturedDownloads[0].downloadAttr).toBe("Contract_Validated_fa-AF.docx");
    expect(capturedDownloads[0].hrefAttr).toBe("blob:http://localhost/dl-1");
    expect(createObjectUrlSpy).toHaveBeenCalledTimes(1);
    expect(revokeObjectUrlSpy).toHaveBeenCalledWith("blob:http://localhost/dl-1");
    expect(document.querySelectorAll("a[download]")).toHaveLength(0);

    // Zero token leakage in console output
    const allConsoleCalls = [
      ...logSpy.mock.calls,
      ...warnSpy.mock.calls,
      ...errorSpy.mock.calls,
    ].flat();
    expect(JSON.stringify(allConsoleCalls)).not.toContain("test_bearer_session_secret_987654");
  });

  it("preserves filenames and required extensions across RFC 5987 headers, CORS-hidden headers, and untrusted paths", () => {
    expect(
      resolveDownloadFilename(
        "attachment; filename*=UTF-8''%D9%82%D8%B1%D8%A7%D8%B1%D8%AF%D8%A7%D8%AF_fa-AF.docx",
        "fallback.docx",
        ".docx"
      )
    ).toBe("قرارداد_fa-AF.docx");

    // Cross-origin fetch where Content-Disposition is null
    expect(resolveDownloadFilename(null, "Grant_Export_v2", ".docx")).toBe(
      "Grant_Export_v2.docx"
    );
    expect(resolveDownloadFilename(null, "Bilingual_Package.xliff", ".xlf")).toBe(
      "Bilingual_Package.xliff"
    );
    expect(resolveDownloadFilename(null, "tm_vault_export", ".tmx")).toBe("tm_vault_export.tmx");
    expect(resolveDownloadFilename(null, "procurement_terms", ".tbx")).toBe(
      "procurement_terms.tbx"
    );
    expect(resolveDownloadFilename(null, "procurement_terms", ".csv")).toBe(
      "procurement_terms.csv"
    );

    // Strips path traversal from untrusted header and appends missing extension
    expect(
      resolveDownloadFilename('attachment; filename="../../etc/evil_export"', "safe.csv", ".csv")
    ).toBe("evil_export.csv");
  });

  it("handles 401 unauthorized / expired sessions and non-401 HTTP errors without creating Blob downloads or leaking tokens", async () => {
    let expiredEvents = 0;
    const onExpired = () => {
      expiredEvents += 1;
    };
    window.addEventListener(AUTH_SESSION_EXPIRED_EVENT, onExpired);

    try {
      globalThis.fetch = vi.fn(async () =>
        jsonResponse(
          {
            error_code: "AUTHORIZATION_DENIED",
            stage: "auth",
            message: "Authentication required. Provide a valid Bearer session token.",
          },
          401
        )
      ) as typeof fetch;

      await expect(
        downloadAuthenticatedFile("/api/v1/artifacts/art-1/download", {
          fallbackFilename: "Contract.docx",
          expectedExtension: ".docx",
        })
      ).rejects.toMatchObject({
        name: "ApiClientError",
        status: 401,
        errorCode: "AUTHORIZATION_DENIED",
      });

      expect(getStoredSessionToken()).toBeNull();
      expect(expiredEvents).toBe(1);
      expect(createObjectUrlSpy).not.toHaveBeenCalled();
      expect(anchorClickSpy).not.toHaveBeenCalled();

      // Non-401 error (404) preserves active session token while surfacing ApiClientError
      setStoredSessionToken("still_valid_token_abc");
      globalThis.fetch = vi.fn(async () =>
        jsonResponse(
          {
            error_code: "RESOURCE_NOT_FOUND",
            stage: "storage",
            message: "Artifact not found.",
          },
          404
        )
      ) as typeof fetch;

      await expect(
        downloadAuthenticatedFile("/api/v1/artifacts/missing/download", {
          fallbackFilename: "Missing.docx",
          expectedExtension: ".docx",
        })
      ).rejects.toBeInstanceOf(ApiClientError);
      expect(getStoredSessionToken()).toBe("still_valid_token_abc");
      expect(createObjectUrlSpy).not.toHaveBeenCalled();
    } finally {
      window.removeEventListener(AUTH_SESSION_EXPIRED_EVENT, onExpired);
    }
  });

  it("covers RightDock DOCX, XLIFF, and Delivery Ledger downloads with Bearer auth + surfaces 401 errors", async () => {
    const user = userEvent.setup();
    const seenAuthCalls: Array<{ url: string; auth: string | null }> = [];
    let failNextDownload401 = false;

    const deliveryItem: ExportDeliveryItem = {
      id: "deliv-1",
      document_id: "doc-1",
      project_id: "proj-1",
      artifact_id: "art-ledger-1",
      export_format: "docx",
      filename: "Ledger_Delivery_fa-AF.docx",
      sha256: "abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789",
      size_bytes: SAMPLE_DOCX_BYTES.byteLength,
      exported_by_name: "Elena Rostova",
      qa_errors_count: 0,
      qa_warnings_count: 0,
      validation: {},
      notes: "",
      download_url: "/api/v1/artifacts/art-ledger-1/download",
      created_at: "2026-11-02T06:00:00Z",
    };

    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const auth = new Headers(init?.headers).get("Authorization");
      seenAuthCalls.push({ url, auth });

      if (url === "/api/v1/documents/doc-1/qa") {
        return jsonResponse({
          document_id: "doc-1",
          total_open_errors: 0,
          total_open_warnings: 0,
          export_ready: true,
          findings: [],
        });
      }
      if (url === "/api/v1/documents/doc-1/deliveries") {
        return jsonResponse({ items: [deliveryItem] });
      }
      if (url === "/api/v1/documents/doc-1/export") {
        return jsonResponse({
          export_artifact_id: "art-docx-2",
          export_filename: "Reconstructed_Dari.docx",
          sha256: "1111111111111111",
          download_url: "/api/v1/artifacts/art-docx-2/download",
          validation: {
            zip_valid: true,
            xml_parts_checked: 6,
            segments_reconstructed: 12,
            untranslated_fallback_segments: 0,
            warnings: [],
          },
        });
      }
      if (url === "/api/v1/documents/doc-1/export-xliff") {
        return jsonResponse({
          export_artifact_id: "art-xlf-2",
          export_filename: "Bilingual_Package.xlf",
          sha256: "2222222222222222",
          download_url: "/api/v1/artifacts/art-xlf-2/download",
        });
      }
      if (url.startsWith("/api/v1/artifacts/")) {
        if (failNextDownload401) {
          return jsonResponse(
            {
              error_code: "AUTHORIZATION_DENIED",
              message: "Session expired while downloading artifact.",
            },
            401
          );
        }
        if (url.includes("art-xlf-2")) {
          return binaryResponse(SAMPLE_XLIFF_BYTES, "application/xliff+xml");
        }
        return binaryResponse(
          SAMPLE_DOCX_BYTES,
          "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        );
      }
      throw new Error(`Unexpected URL: ${url}`);
    }) as typeof fetch;

    const concRef = { current: null as HTMLInputElement | null };
    render(
      <RightDock
        activeTab="qa_export"
        onChangeTab={vi.fn()}
        activeSegment={null}
        assistance={null}
        primaryTmId="tm-1"
        documentId="doc-1"
        currentRole="translator"
        onApplyTmTranslation={vi.fn()}
        onApplyMtSuggestion={vi.fn()}
        onInsertTermText={vi.fn()}
        onJumpToSegmentId={vi.fn()}
        onDocumentMutated={async () => {}}
        concordanceInputRef={concRef}
      />
    );

    // 1. Export & download DOCX
    await user.click(await screen.findByTestId("export-docx-btn"));
    await user.click(await screen.findByTestId("download-docx-link"));

    // 2. Export & download XLIFF 1.2
    await user.click(screen.getByRole("button", { name: /Export Bilingual XLIFF 1\.2/i }));
    await user.click(await screen.findByTestId("download-xliff-link"));

    // 3. Download from Delivery Ledger in RightDock
    await user.click(screen.getByRole("button", { name: /^Download$/i }));

    await waitFor(() => {
      expect(capturedDownloads).toHaveLength(3);
    });

    expect(capturedDownloads.map((d) => d.downloadAttr)).toEqual([
      "Reconstructed_Dari.docx",
      "Bilingual_Package.xlf",
      "Ledger_Delivery_fa-AF.docx",
    ]);

    const xliffBytes = new Uint8Array(await new Response(capturedDownloads[1].blob).arrayBuffer());
    expect(Array.from(xliffBytes)).toEqual(Array.from(SAMPLE_XLIFF_BYTES));
    expect(revokeObjectUrlSpy).toHaveBeenCalledTimes(3);

    const artifactCalls = seenAuthCalls.filter((c) => c.url.startsWith("/api/v1/artifacts/"));
    expect(artifactCalls).toHaveLength(3);
    for (const call of artifactCalls) {
      expect(call.auth).toBe("Bearer test_bearer_session_secret_987654");
    }

    // 4. Verify 401 unauthorized response surfaces banner without creating a 4th Blob download
    failNextDownload401 = true;
    await user.click(screen.getByTestId("download-docx-link"));
    await screen.findByText(/Session expired while downloading artifact\./i);
    expect(capturedDownloads).toHaveLength(3);
  });

  it("covers DocumentPreviewView DOCX download and keeps preview mounted on 401 download error", async () => {
    const user = userEvent.setup();
    let failDownload401 = false;

    const previewPayload: VerifiedDocumentPreview = {
      document_id: "doc-prev-1",
      source_file_version_id: "ver-1",
      version_number: 1,
      filename: "Ministry_Circular.docx",
      workflow_status: "in_translation",
      source_locale: "en-US",
      target_locale: "fa-AF",
      source_rtl: false,
      target_rtl: true,
      fidelity_tier: 1,
      fidelity_label: "Lossless Native OOXML",
      artifact_verification: {
        verified: true,
        artifact_id: "art-src-1",
        original_filename: "Ministry_Circular.docx",
        sha256: "aaaa1111",
        size_bytes: 2048,
        media_type: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        part_inventory: [{ part_name: "word/document.xml", translatable: true }],
      },
      summary: {
        total_blocks: 1,
        total_segments: 1,
        translated_segments: 1,
        confirmed_segments: 1,
        blocking_qa_segments: 0,
        completion_pct: 100,
      },
      blocks: [],
    };

    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url === "/api/v1/documents/doc-prev-1/preview") {
        return jsonResponse(previewPayload);
      }
      if (url === "/api/v1/documents/doc-prev-1/export") {
        return jsonResponse({
          export_artifact_id: "art-prev-exp",
          export_filename: "Ministry_Circular_fa-AF.docx",
          sha256: "bbbb2222",
          download_url: "/api/v1/artifacts/art-prev-exp/download",
          validation: {
            zip_valid: true,
            xml_parts_checked: 4,
            segments_reconstructed: 1,
            untranslated_fallback_segments: 0,
            warnings: [],
          },
        });
      }
      if (url === "/api/v1/artifacts/art-prev-exp/download") {
        if (failDownload401) {
          return jsonResponse({ message: "Authentication required for export download." }, 401);
        }
        return binaryResponse(
          SAMPLE_DOCX_BYTES,
          "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        );
      }
      throw new Error(`Unexpected URL: ${url}`);
    }) as typeof fetch;

    render(
      <RouterProvider>
        <DocumentPreviewView projectId="proj-1" documentId="doc-prev-1" />
      </RouterProvider>
    );

    await screen.findByText("Ministry_Circular.docx");
    await user.click(screen.getByRole("button", { name: /Export Validated \.docx/i }));
    const dlBtn = await screen.findByTestId("preview-download-docx-btn");
    await user.click(dlBtn);

    await waitFor(() => {
      expect(capturedDownloads).toHaveLength(1);
    });
    expect(capturedDownloads[0].downloadAttr).toBe("Ministry_Circular_fa-AF.docx");

    // Trigger 401 and verify preview remains mounted while displaying error banner
    failDownload401 = true;
    await user.click(dlBtn);
    await screen.findByText(/Authentication required for export download\./i);
    expect(screen.getByText("Ministry_Circular.docx")).toBeInTheDocument();
  });

  it("covers ProjectDetailView Linked TMX 1.4b export and Delivery Ledger table downloads", async () => {
    const user = userEvent.setup();
    const seenUrls: Array<{ url: string; auth: string | null }> = [];

    const projectFixture: ProjectDetail = {
      id: "proj-77",
      name: "Procurement Framework",
      description: "",
      client_name: "Ministry",
      domain: "legal",
      source_locale: "en-US",
      target_locale: "fa-AF",
      source_rtl: false,
      target_rtl: true,
      status: "active",
      segmentation_profile_version: "srx-2.0-default",
      primary_tm_id: "tm-linked-88889999",
      primary_termbase_id: "tb-linked-11112222",
      active_documents_count: 1,
      superseded_versions_count: 0,
      total_versions_count: 1,
      failed_jobs_count: 0,
      total_segments: 5,
      confirmed_segments: 5,
      reviewed_segments: 0,
      total_words: 40,
      confirmed_words: 40,
      qa_open_errors: 0,
      qa_open_warnings: 0,
      completion_pct: 100,
      created_at: "2026-11-02T05:00:00Z",
      updated_at: "2026-11-02T05:00:00Z",
      qa_settings: {},
      tm_entry_count: 14,
      termbase_concept_count: 3,
      documents: [],
      version_history: [],
      recent_jobs: [],
      audit_events: [],
    };

    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      seenUrls.push({ url, auth: new Headers(init?.headers).get("Authorization") });

      if (url === "/api/v1/projects/proj-77") {
        return jsonResponse(projectFixture);
      }
      if (url === "/api/v1/deliveries?project_id=proj-77") {
        return jsonResponse({
          items: [
            {
              id: "proj-deliv-1",
              document_id: "doc-1",
              project_id: "proj-77",
              artifact_id: "art-proj-deliv",
              export_format: "docx",
              filename: "Procurement_Final_fa-AF.docx",
              sha256: "9999aaaa8888bbbb7777cccc",
              size_bytes: SAMPLE_DOCX_BYTES.byteLength,
              exported_by_name: "Mariam Karimi",
              qa_errors_count: 0,
              qa_warnings_count: 0,
              validation: {},
              notes: "",
              download_url: "/api/v1/artifacts/art-proj-deliv/download",
              created_at: "2026-11-02T06:00:00Z",
            },
          ],
        });
      }
      if (url === "/api/v1/termbases/tb-linked-11112222/concepts") {
        return jsonResponse({ termbase_id: "tb-linked-11112222", name: "Glossary", items: [] });
      }
      if (url === "/api/v1/tms/tm-linked-88889999/export-tmx") {
        return binaryResponse(
          SAMPLE_TMX_BYTES,
          "application/x-tmx+xml",
          'attachment; filename="tm-linke_memory.tmx"'
        );
      }
      if (url === "/api/v1/artifacts/art-proj-deliv/download") {
        return binaryResponse(
          SAMPLE_DOCX_BYTES,
          "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        );
      }
      throw new Error(`Unexpected URL: ${url}`);
    }) as typeof fetch;

    render(
      <RouterProvider>
        <ProjectDetailView projectId="proj-77" actors={[]} currentRole="pm" />
      </RouterProvider>
    );

    await screen.findByText("Procurement Framework");

    // 5. Linguistic Resources tab -> Export TMX 1.4b
    await user.click(screen.getByRole("tab", { name: /Linguistic Resources/i }));
    await user.click(await screen.findByTestId("project-export-tmx-btn"));

    // 6. Deliveries & Exports tab -> Delivery Ledger Download
    await user.click(screen.getByRole("tab", { name: /Deliveries & Exports/i }));
    await user.click(await screen.findByRole("button", { name: /^Download$/i }));

    await waitFor(() => {
      expect(capturedDownloads).toHaveLength(2);
    });
    expect(capturedDownloads[0].downloadAttr).toBe("tm-linke_memory.tmx");
    expect(capturedDownloads[1].downloadAttr).toBe("Procurement_Final_fa-AF.docx");

    const tmxBytes = new Uint8Array(await new Response(capturedDownloads[0].blob).arrayBuffer());
    expect(Array.from(tmxBytes)).toEqual(Array.from(SAMPLE_TMX_BYTES));

    const downloadCalls = seenUrls.filter(
      (c) => c.url.endsWith("/export-tmx") || c.url.endsWith("/download")
    );
    expect(downloadCalls).toHaveLength(2);
    for (const c of downloadCalls) {
      expect(c.auth).toBe("Bearer test_bearer_session_secret_987654");
    }
  });

  it("covers LinguisticResourcesViews TMX, TBX, and CSV authenticated downloads and 401 error feedback", async () => {
    const user = userEvent.setup();
    let failCsv401 = false;

    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url === "/api/v1/tms") {
        return jsonResponse({
          items: [
            {
              id: "tm-vault-12345678",
              name: "Dari Legal Master",
              description: "",
              source_locale: "en-US",
              target_locale: "fa-AF",
              is_writable: true,
              entry_count: 8,
            },
          ],
        });
      }
      if (url.startsWith("/api/v1/tms/tm-vault-12345678/entries")) {
        return jsonResponse({ total: 0, items: [] });
      }
      if (url === "/api/v1/tms/tm-vault-12345678/export-tmx") {
        return binaryResponse(SAMPLE_TMX_BYTES, "application/x-tmx+xml");
      }
      if (url === "/api/v1/termbases") {
        return jsonResponse({
          items: [
            {
              id: "tb-glossary-87654321",
              name: "Official Procurement Glossary",
              description: "",
              concept_count: 4,
            },
          ],
        });
      }
      if (url === "/api/v1/termbases/tb-glossary-87654321/concepts") {
        return jsonResponse({ termbase_id: "tb-glossary-87654321", name: "Glossary", items: [] });
      }
      if (url === "/api/v1/termbases/tb-glossary-87654321/export-tbx") {
        return binaryResponse(SAMPLE_TBX_BYTES, "application/x-tbx+xml");
      }
      if (url === "/api/v1/termbases/tb-glossary-87654321/export-csv") {
        if (failCsv401) {
          return jsonResponse({ message: "Session expired before CSV export." }, 401);
        }
        return binaryResponse(SAMPLE_CSV_BYTES, "text/csv; charset=utf-8");
      }
      throw new Error(`Unexpected URL: ${url}`);
    }) as typeof fetch;

    const { unmount } = render(
      <RouterProvider>
        <TmManagementView currentRole="pm" />
      </RouterProvider>
    );

    // 7. TM Studio -> Export TMX
    await user.click(await screen.findByTestId("tm-export-tmx-btn"));
    await waitFor(() => {
      expect(capturedDownloads).toHaveLength(1);
    });
    expect(capturedDownloads[0].downloadAttr).toBe("tm-vault_memory.tmx");

    unmount();

    // 8 & 9. Termbase Studio -> Export TBX and Export CSV
    render(
      <RouterProvider>
        <TermbaseManagementView currentRole="pm" />
      </RouterProvider>
    );

    await user.click(await screen.findByTestId("tb-export-tbx-btn"));
    await user.click(await screen.findByTestId("tb-export-csv-btn"));

    await waitFor(() => {
      expect(capturedDownloads).toHaveLength(3);
    });

    expect(capturedDownloads[1].downloadAttr).toBe("tb-gloss_glossary.tbx");
    expect(capturedDownloads[2].downloadAttr).toBe("tb-gloss_glossary.csv");

    const tbxBytes = new Uint8Array(await new Response(capturedDownloads[1].blob).arrayBuffer());
    const csvText = await new Response(capturedDownloads[2].blob).text();
    expect(Array.from(tbxBytes)).toEqual(Array.from(SAMPLE_TBX_BYTES));
    expect(csvText).toContain("کمک مالی");

    // Verify 401 error feedback in TermbaseManagementView
    failCsv401 = true;
    await user.click(screen.getByTestId("tb-export-csv-btn"));
    await screen.findByText(/Session expired before CSV export\./i);
    expect(capturedDownloads).toHaveLength(3);
  });

  it("validates frontend/vercel.json SPA fallback configuration for all enterprise routes", () => {
    expect(frontendVercelConfig.framework).toBe("vite");
    expect(frontendVercelConfig.installCommand).toBe("npm ci");
    expect(frontendVercelConfig.buildCommand).toBe("npm run build");
    expect(frontendVercelConfig.outputDirectory).toBe("dist");
    // The build must still typecheck and still emit the Vite bundle. Phase 26 appends a prerender step for the
    // public marketing pages, which must run *after* `vite build` (it reads `dist/index.html` as its shell); pinning
    // the exact string would have meant deleting this assertion at the next change, so pin the chain instead.
    expect(frontendPackageJson.scripts.build).toMatch(/^tsc -b && vite build( && node \S+)?$/);
    // The authenticated application's own build stays available and unaware of the public site.
    expect(frontendPackageJson.scripts["build:app"]).toBe("tsc -b && vite build");

    /*
     * Phase 36.5 swapped which document the root serves. Vercel resolves the filesystem *before* rewrites, so the
     * only way to make `/` show the homepage is for `index.html` to BE the homepage. The application shell therefore
     * moved to `app.html`, and every application deep link is rewritten to it.
     *
     * Both properties are load-bearing:
     *   - no rewrite may claim `/`, or the root would stop being the homepage on a host that honours rewrites first;
     *   - the fallback must not target `index.html`, or a signed-in deep link would be served the marketing document.
     */
    expect(frontendVercelConfig.rewrites.some((r) => r.source === "/")).toBe(false);
    const spaRewrite = frontendVercelConfig.rewrites.find((r) => r.destination === "/app.html");
    expect(spaRewrite, "no rewrite targets the application shell").toBeDefined();
    if (!spaRewrite) throw new Error("unreachable: asserted above");
    expect(
      frontendVercelConfig.rewrites.some((r) => r.destination === "/index.html" && r.source !== "/home"),
      "a rewrite still sends application routes to the homepage document"
    ).toBe(false);
    expect(frontendVercelConfig.rewrites).toHaveLength(2);

    const routeRegex = new RegExp(`^${spaRewrite.source}$`);
    const spaDeepLinks = [
      "/login",
      "/dashboard",
      "/my-work",
      "/projects",
      "/projects/proj-123",
      "/projects/proj-123/documents/doc-456/editor",
      "/projects/proj-123/documents/doc-456/preview",
      "/resources/tm",
      "/resources/termbases",
      "/qa",
      "/reports",
      "/settings",
      "/admin",
    ];
    for (const path of spaDeepLinks) {
      expect(routeRegex.test(path)).toBe(true);
    }

    /*
     * The root is NOT on the fallback: it is `dist/index.html`, which the prerenderer writes as the homepage. A
     * catch-all that also matched `/` would be harmless on Vercel (the file wins) but wrong on any host that applies
     * rewrites first, and it would misdescribe the architecture either way.
     */
    expect(routeRegex.test("/")).toBe(false);

    // Static bundle paths, the favicon and both documents must NOT be rewritten onto the shell
    expect(routeRegex.test("/assets/index-D8x91a.js")).toBe(false);
    expect(routeRegex.test("/assets/index-B7c02f.css")).toBe(false);
    expect(routeRegex.test("/favicon.ico")).toBe(false);

    // Phase 26: the public marketing routes are served as prerendered directories, and a deep public route that has
    // no prerendered file must still fall back to the application shell rather than 404ing at the edge. Trailing
    // slashes are normalised so `/features/quality/` and `/features/quality` cannot diverge.
    const publicDeepLinks = [
      "/platform",
      "/solutions/lsp",
      "/solutions/enterprise",
      "/features/cat-editor",
      "/features/translation-memory",
      "/features/quality",
      "/features/workflow",
      "/integrations",
      "/security",
      "/about",
      "/contact",
      "/legal/privacy",
    ];
    for (const path of publicDeepLinks) {
      expect(routeRegex.test(path), `missing SPA fallback for ${path}`).toBe(true);
    }
    expect(frontendVercelConfig.trailingSlash).toBe(false);
    // Neither document may be rewritten onto the application shell.
    expect(routeRegex.test("/home.html")).toBe(false);
    expect(routeRegex.test("/index.html")).toBe(false);
    expect(routeRegex.test("/app.html")).toBe(false);

    // `/home` is the homepage alias: it must reach the homepage document, not the application.
    const alias = frontendVercelConfig.rewrites.find((r) => r.source === "/home");
    expect(alias?.destination).toBe("/index.html");
  });
});
