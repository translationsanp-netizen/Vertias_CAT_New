import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { setStoredSessionToken } from "../api/client";
import { CatEditorView } from "../components/CatEditorView";
import { RightDock } from "../components/RightDock";
import { RouterProvider } from "../router";
import type { SegmentAssistanceResponse, SegmentDto } from "../types/cat";

const originalFetch = globalThis.fetch;

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function makeSegment(overrides: Partial<SegmentDto> = {}): SegmentDto {
  return {
    id: "seg-1",
    document_id: "doc-1",
    node_id: "node-1",
    ordinal: 1,
    story_type: "body",
    context_path: "Body / Paragraph 1",
    source_text: "Deliver the signed contract to the ministry.",
    source_plain: "Deliver the signed contract to the ministry.",
    target_text: "",
    target_plain: "",
    status: "untranslated",
    word_count: 7,
    char_count: 43,
    current_revision_no: 0,
    has_blocking_qa: false,
    qa_warning_count: 0,
    is_repetition: false,
    open_comments_count: 0,
    inline_tags: [],
    qa_findings: [],
    last_origin: "",
    lease_holder_id: null,
    lease_expires_at: null,
    updated_at: null,
    ...overrides,
  };
}

const emptyAssistance: SegmentAssistanceResponse = {
  segment_id: "seg-1",
  tm_matches: [],
  term_hits: [],
  revisions: [],
};

const providerCatalog = {
  default_provider: "mock",
  fallback_providers: [],
  rate_limit_per_minute: 120,
  max_batch_segments: 100,
  max_text_chars: 10000,
  providers: [
    {
      provider_id: "mock",
      display_name: "Deterministic Mock (offline)",
      kind: "mock",
      models: ["mock-v1"],
      supported_pairs: "any",
      supports_batch: true,
      supports_usage_metadata: false,
      requires_network: false,
      enabled: true,
      configured: true,
      detail: "Offline identity provider for development, CI and staging.",
      health: {
        provider_id: "mock",
        status: "healthy",
        detail: "Offline mock provider is always available.",
        latency_ms: 0,
        checked_at: "2026-01-01T00:00:00+00:00",
      },
    },
    {
      provider_id: "openai-compatible",
      display_name: "OpenAI-compatible chat completions",
      kind: "openai_compatible",
      models: [""],
      supported_pairs: "any",
      supports_batch: false,
      supports_usage_metadata: true,
      requires_network: true,
      enabled: false,
      configured: false,
      detail: "Not configured (TMU_CAT_MT_OPENAI_BASE_URL is empty).",
      health: {
        provider_id: "openai-compatible",
        status: "not_probed",
        detail: "Live probe available via POST /api/v1/mt/providers/{id}/health.",
        latency_ms: 0,
        checked_at: null,
      },
    },
  ],
};

const mtSuggestionResponse = {
  segment_id: "seg-1",
  correlation_id: "abc123def456abc123def456abc123de",
  cached: false,
  suggestion: {
    text: "قرارداد امضاشده را به وزارت تحویل دهید.",
    origin: "mt",
    provider_id: "mock",
    model_id: "mock-v1",
    fallback_from: null,
    source_locale: "en-US",
    target_locale: "fa-AF",
  },
  usage: {
    latency_ms: 2,
    input_tokens: null,
    output_tokens: null,
    char_count: 43,
    protected_tags: 0,
    protected_placeholders: 0,
  },
};

const dockBaseProps = {
  activeSegment: makeSegment(),
  assistance: emptyAssistance,
  projectId: "proj-1",
  primaryTmId: "tm-1",
  documentId: "doc-1",
  documentFormat: "docx",
  documentFilename: "contract.docx",
  currentRole: "translator" as const,
  onRefreshAssistance: async () => undefined,
  onApplyTmTranslation: vi.fn(),
  onInsertTermText: vi.fn(),
  onJumpToSegmentId: vi.fn(),
  onDocumentMutated: vi.fn(async () => undefined),
  concordanceInputRef: { current: null },
};

describe("Phase 5 — Enterprise MT/LLM Gateway UI", () => {
  beforeEach(() => {
    window.localStorage.clear();
    setStoredSessionToken("test-bearer-phase5");
  });

  afterEach(() => {
    globalThis.fetch = originalFetch;
    window.localStorage.clear();
  });

  it("lists providers, requests/applies/rejects a suggestion, batches drafts, and saves PM config", async () => {
    const user = userEvent.setup();
    const recordedCalls: Array<{ url: string; method: string; body?: unknown }> = [];
    const onApplyMtSuggestion = vi.fn();
    const onDocumentMutated = vi.fn(async () => undefined);

    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString();
      const method = (init?.method || "GET").toUpperCase();
      const parsedBody =
        typeof init?.body === "string" ? JSON.parse(init.body) : undefined;
      recordedCalls.push({ url, method, body: parsedBody });

      if (url.endsWith("/api/v1/mt/providers") && method === "GET") {
        return jsonResponse(providerCatalog);
      }
      if (url.endsWith("/api/v1/segments/seg-1/mt/translate") && method === "POST") {
        return jsonResponse(mtSuggestionResponse);
      }
      if (url.endsWith("/api/v1/documents/doc-1/mt/batch") && method === "POST") {
        return jsonResponse({
          correlation_id: "batchcorr001",
          document_id: "doc-1",
          mode: "apply_drafts",
          provider_id: "mock",
          model_id: null,
          counts: {
            selected: 6,
            examined: 4,
            succeeded: 4,
            applied: 2,
            suggested: 2,
            skipped: 2,
            failed: 0,
          },
          items: [],
          usage: {
            segments: 4,
            char_count: 180,
            latency_ms_total: 9,
            input_tokens: null,
            output_tokens: null,
          },
        });
      }
      if (url.endsWith("/api/v1/projects/proj-1/mt-config") && method === "GET") {
        return jsonResponse({
          project_id: "proj-1",
          provider_id: null,
          model_id: null,
          enabled: true,
          default_provider: "mock",
          available_providers: ["mock"],
        });
      }
      if (url.endsWith("/api/v1/projects/proj-1/mt-config") && method === "PUT") {
        return jsonResponse({
          project_id: "proj-1",
          provider_id: parsedBody?.provider_id ?? null,
          model_id: parsedBody?.model_id ?? null,
          enabled: Boolean(parsedBody?.enabled),
          default_provider: "mock",
          available_providers: ["mock"],
        });
      }
      throw new Error(`Unhandled MT dock mock URL: ${method} ${url}`);
    }) as typeof fetch;

    render(
      <RightDock
        {...dockBaseProps}
        activeTab="mt"
        onChangeTab={vi.fn()}
        currentRole="pm"
        onApplyMtSuggestion={onApplyMtSuggestion}
        onDocumentMutated={onDocumentMutated}
      />
    );

    // Provider catalog renders honestly (configured vs not configured).
    const providerSelect = await screen.findByTestId("mt-provider-select");
    await waitFor(() => {
      expect(
        (providerSelect as HTMLSelectElement).options.length
      ).toBeGreaterThanOrEqual(2);
    });
    const openaiOption = Array.from(
      (providerSelect as HTMLSelectElement).options
    ).find((o) => o.value === "openai-compatible");
    expect(openaiOption).toBeTruthy();
    expect(openaiOption!.disabled).toBe(true);
    expect(openaiOption!.textContent).toContain("(not configured)");

    // Request -> suggestion card with machine provenance.
    await user.click(screen.getByTestId("mt-request-btn"));
    const card = await screen.findByTestId("mt-suggestion-card");
    expect(card).toHaveTextContent("mock / mock-v1");
    expect(screen.getByTestId("mt-suggestion-text")).toHaveTextContent(
      "قرارداد امضاشده را به وزارت تحویل دهید."
    );
    expect(screen.getByTestId("mt-suggestion-origin")).toHaveTextContent("Machine");

    // Apply hands the text to the editor callback and clears the card.
    await user.click(screen.getByTestId("mt-apply-btn"));
    expect(onApplyMtSuggestion).toHaveBeenCalledTimes(1);
    expect(onApplyMtSuggestion).toHaveBeenCalledWith(
      "قرارداد امضاشده را به وزارت تحویل دهید."
    );
    expect(screen.queryByTestId("mt-suggestion-card")).toBeNull();

    // Reject path: request again, then discard without applying.
    await user.click(screen.getByTestId("mt-request-btn"));
    await screen.findByTestId("mt-suggestion-card");
    await user.click(screen.getByTestId("mt-reject-btn"));
    expect(screen.queryByTestId("mt-suggestion-card")).toBeNull();
    expect(onApplyMtSuggestion).toHaveBeenCalledTimes(1);

    // Batch apply drafts -> feedback + document reload.
    await user.click(screen.getByTestId("mt-batch-btn"));
    await waitFor(() => {
      expect(onDocumentMutated).toHaveBeenCalled();
    });
    expect(screen.getByTestId("mt-batch-feedback")).toHaveTextContent(
      "Applied 2 MT draft(s); skipped 2"
    );
    const batchCall = recordedCalls.find((c) =>
      c.url.endsWith("/api/v1/documents/doc-1/mt/batch")
    );
    expect(batchCall?.method).toBe("POST");
    expect((batchCall?.body as Record<string, unknown>).mode).toBe("apply_drafts");

    // PM project configuration round-trip (no secrets involved).
    const configSelect = await screen.findByTestId("mt-config-provider-select");
    await user.selectOptions(configSelect, "mock");
    await user.click(screen.getByTestId("mt-config-enabled"));
    await user.click(screen.getByTestId("mt-config-save-btn"));
    await waitFor(() => {
      expect(screen.getByTestId("mt-config-feedback")).toHaveTextContent(
        "Project MT configuration saved."
      );
    });
    const putCall = recordedCalls.find(
      (c) =>
        c.url.endsWith("/api/v1/projects/proj-1/mt-config") && c.method === "PUT"
    );
    expect(putCall).toBeTruthy();
    expect((putCall!.body as Record<string, unknown>).provider_id).toBe("mock");
    expect((putCall!.body as Record<string, unknown>).enabled).toBe(false);
  });

  it("surfaces provider failures as an error state without fabricating a suggestion", async () => {
    const user = userEvent.setup();
    const onApplyMtSuggestion = vi.fn();

    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString();
      const method = (init?.method || "GET").toUpperCase();
      if (url.endsWith("/api/v1/mt/providers") && method === "GET") {
        return jsonResponse(providerCatalog);
      }
      if (url.endsWith("/api/v1/segments/seg-1/mt/translate") && method === "POST") {
        return jsonResponse(
          {
            error_code: "MT_PROVIDER_TIMEOUT",
            stage: "mt_provider_call",
            message: "MT provider request timed out.",
            recovery_hint: "Retry later or select another configured MT provider.",
            retryable: true,
            diagnostics: { correlation_id: "corr-timeout" },
          },
          504
        );
      }
      throw new Error(`Unhandled MT error mock URL: ${method} ${url}`);
    }) as typeof fetch;

    render(
      <RightDock
        {...dockBaseProps}
        activeTab="mt"
        onChangeTab={vi.fn()}
        onApplyMtSuggestion={onApplyMtSuggestion}
      />
    );

    await screen.findByTestId("mt-provider-select");
    await user.click(screen.getByTestId("mt-request-btn"));

    const errorBanner = await screen.findByTestId("mt-error");
    expect(errorBanner).toBeInTheDocument();
    expect(errorBanner.textContent).toMatch(/timed out/i);
    expect(screen.queryByTestId("mt-suggestion-card")).toBeNull();
    expect(onApplyMtSuggestion).not.toHaveBeenCalled();
  });

  it("CatEditorView: applying an MT suggestion saves with origin=mt, manual edits reset to human", async () => {
    const user = userEvent.setup();
    const recordedCalls: Array<{ url: string; method: string; body?: unknown }> = [];

    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString();
      const method = (init?.method || "GET").toUpperCase();
      const parsedBody =
        typeof init?.body === "string" ? JSON.parse(init.body) : undefined;
      recordedCalls.push({ url, method, body: parsedBody });

      if (url.endsWith("/api/v1/projects/proj-1") && method === "GET") {
        return jsonResponse({
          id: "proj-1",
          name: "MT Origin Project",
          source_locale: "en-US",
          target_locale: "fa-AF",
          target_rtl: true,
          status: "active",
          primary_tm_id: "tm-1",
          primary_termbase_id: "tb-1",
          tm_entry_count: 0,
          termbase_concept_count: 0,
          active_documents_count: 1,
          total_segments: 1,
          confirmed_segments: 0,
          completion_pct: 0,
          documents: [],
          superseded_documents: [],
          audit_events: [],
        });
      }
      if (url.endsWith("/api/v1/documents/doc-1") && method === "GET") {
        return jsonResponse({
          id: "doc-1",
          source_file_version_id: "sfv-1",
          version_number: 1,
          filename: "contract.docx",
          state: "ready",
          workflow_status: "in_translation",
          source_locale: "en-US",
          target_locale: "fa-AF",
          source_rtl: false,
          target_rtl: true,
          segment_count: 1,
          confirmed_segments: 0,
          total_words: 7,
          confirmed_words: 0,
          qa_open_errors: 0,
          qa_open_warnings: 0,
          completion_pct: 0,
        });
      }
      if (url.includes("/api/v1/documents/doc-1/segments") && method === "GET") {
        return jsonResponse({
          document_id: "doc-1",
          total_in_document: 1,
          total_matching: 1,
          matched_count: 1,
          status_counts: { untranslated: 1 },
          items: [makeSegment()],
        });
      }
      if (url.endsWith("/api/v1/segments/seg-1/lease") && method === "POST") {
        return jsonResponse({
          segment_id: "seg-1",
          lease_user_id: "usr-translator-1",
          lease_expires_at: "2030-01-01T00:05:00Z",
          current_revision_no: 0,
        });
      }
      if (url.endsWith("/api/v1/segments/seg-1/assistance") && method === "GET") {
        return jsonResponse(emptyAssistance);
      }
      if (url.endsWith("/api/v1/mt/providers") && method === "GET") {
        return jsonResponse(providerCatalog);
      }
      if (url.endsWith("/api/v1/segments/seg-1/mt/translate") && method === "POST") {
        return jsonResponse(mtSuggestionResponse);
      }
      if (url.endsWith("/api/v1/segments/seg-1/target") && method === "PUT") {
        const body = parsedBody as Record<string, unknown>;
        return jsonResponse({
          idempotent_replay: false,
          tm_updated: false,
          propagated_segment_ids: [],
          segment: {
            ...makeSegment({
              target_text: String(body.target_text || ""),
              target_plain: String(body.target_text || ""),
              status: String(body.status || "draft") as SegmentDto["status"],
              current_revision_no: 2,
              last_origin: String(body.origin || "human"),
            }),
          },
        });
      }
      throw new Error(`Unhandled Phase 5 editor mock URL: ${method} ${url}`);
    }) as typeof fetch;

    render(
      <RouterProvider>
        <CatEditorView projectId="proj-1" documentId="doc-1" currentRole="translator" />
      </RouterProvider>
    );

    const targetBox = (await screen.findByLabelText(
      /Target segment 1/i
    )) as HTMLTextAreaElement;
    expect(targetBox.value).toBe("");

    // Request + apply an MT suggestion in the MT dock tab.
    await user.click(screen.getByRole("tab", { name: "MT" }));
    await screen.findByTestId("mt-provider-select");
    await user.click(screen.getByTestId("mt-request-btn"));
    await screen.findByTestId("mt-suggestion-card");
    await user.click(screen.getByTestId("mt-apply-btn"));
    await waitFor(() => {
      expect(targetBox.value).toBe("قرارداد امضاشده را به وزارت تحویل دهید.");
    });

    // Save the applied suggestion -> origin must be 'mt'.
    await user.click(screen.getByRole("button", { name: /Save Draft/i }));
    await waitFor(() => {
      const put = recordedCalls.find(
        (c) => c.url.endsWith("/api/v1/segments/seg-1/target") && c.method === "PUT"
      );
      expect(put).toBeTruthy();
      expect((put!.body as Record<string, unknown>).origin).toBe("mt");
      expect((put!.body as Record<string, unknown>).target_text).toBe(
        "قرارداد امضاشده را به وزارت تحویل دهید."
      );
    });

    // A subsequent human edit must save with origin='human' (never sticky 'mt').
    const targetBox2 = screen.getByLabelText(
      /Target segment 1/i
    ) as HTMLTextAreaElement;
    await user.clear(targetBox2);
    await user.type(targetBox2, "ویرایش انسانی مترجم");
    await user.click(screen.getByRole("button", { name: /Save Draft/i }));
    await waitFor(() => {
      const puts = recordedCalls.filter(
        (c) => c.url.endsWith("/api/v1/segments/seg-1/target") && c.method === "PUT"
      );
      expect(puts.length).toBeGreaterThanOrEqual(2);
      expect((puts[puts.length - 1].body as Record<string, unknown>).origin).toBe(
        "human"
      );
    });
  });

  it("lists the optional offline Argos provider honestly (disabled vs configured)", async () => {
    const baseProvider = {
      supports_batch: false,
      supports_usage_metadata: false,
      requires_network: false,
      health: {
        provider_id: "argos",
        status: "unavailable",
        detail: "argostranslate is not installed (ModuleNotFoundError).",
        latency_ms: 0,
        checked_at: null,
      },
    };

    const catalogWithArgos = {
      ...providerCatalog,
      providers: [
        ...providerCatalog.providers,
        {
          ...baseProvider,
          provider_id: "argos",
          display_name: "Argos Translate (offline, local models)",
          kind: "argos",
          models: [],
          supported_pairs: [],
          enabled: false,
          configured: false,
          detail: "argostranslate is not installed (ModuleNotFoundError).",
        },
      ],
    };

    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.endsWith("/api/v1/mt/providers")) {
        return jsonResponse(catalogWithArgos);
      }
      throw new Error(`Unhandled Argos catalog mock URL: ${url}`);
    }) as typeof fetch;

    const { unmount } = render(
      <RightDock
        {...dockBaseProps}
        activeTab="mt"
        onChangeTab={vi.fn()}
        currentRole="pm"
        onApplyMtSuggestion={vi.fn()}
        onDocumentMutated={vi.fn(async () => undefined)}
      />
    );

    const select = (await screen.findByTestId("mt-provider-select")) as HTMLSelectElement;
    await waitFor(() => {
      expect(select.options.length).toBeGreaterThanOrEqual(3);
    });
    const disabledOption = Array.from(select.options).find((o) => o.value === "argos");
    // An unavailable offline provider is visible but not selectable, and never
    // silently substituted for the configured default.
    expect(disabledOption).toBeTruthy();
    expect(disabledOption!.disabled).toBe(true);
    expect(disabledOption!.textContent).toContain("Argos Translate");
    expect(disabledOption!.textContent).toContain("(not configured)");
    expect(select.value).toBe("mock");
    unmount();

    // Configured (models present): the same entry becomes selectable and selectable
    // labels stay free of internal directory/model details.
    const configuredCatalog = {
      ...catalogWithArgos,
      providers: catalogWithArgos.providers.map((p) =>
        p.provider_id === "argos"
          ? {
              ...p,
              models: ["argos:en->fa"],
              supported_pairs: [{ source: "en", target: "fa" }],
              enabled: true,
              configured: true,
              detail: "1 local Argos translation model(s) discovered (offline).",
              health: { ...p.health, status: "healthy" },
            }
          : p
      ),
    };
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.endsWith("/api/v1/mt/providers")) {
        return jsonResponse(configuredCatalog);
      }
      throw new Error(`Unhandled Argos catalog mock URL: ${url}`);
    }) as typeof fetch;

    render(
      <RightDock
        {...dockBaseProps}
        activeTab="mt"
        onChangeTab={vi.fn()}
        currentRole="pm"
        onApplyMtSuggestion={vi.fn()}
        onDocumentMutated={vi.fn(async () => undefined)}
      />
    );
    const select2 = (await screen.findByTestId("mt-provider-select")) as HTMLSelectElement;
    await waitFor(() => {
      const option = Array.from(select2.options).find((o) => o.value === "argos");
      expect(option).toBeTruthy();
      expect(option!.disabled).toBe(false);
      expect(option!.textContent).not.toContain("(not configured)");
    });
  });
});
