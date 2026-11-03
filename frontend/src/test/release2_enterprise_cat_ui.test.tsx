import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { setStoredSessionToken } from "../api/client";
import { CatEditorView } from "../components/CatEditorView";
import { ProjectDetailView } from "../components/ProjectsAndWorkspace";
import { SegmentGrid } from "../components/SegmentGrid";
import { RouterProvider } from "../router";
import type { SegmentDto, TermHitDto } from "../types/cat";

const originalFetch = globalThis.fetch;

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("Release 2 Enterprise CAT UI — Glossary Spans, TM Diffs, Quick Term, Find/Replace, 3-Way Conflict, Cascade & QA Profiles", () => {
  beforeEach(() => {
    window.localStorage.clear();
    setStoredSessionToken("test-bearer-r2");
  });

  afterEach(() => {
    globalThis.fetch = originalFetch;
    window.localStorage.clear();
  });

  it("highlights recognized glossary spans inline in active source segment and inserts preferred target on click", async () => {
    const user = userEvent.setup();
    const onInsertAtCursor = vi.fn();
    const segments: SegmentDto[] = [
      {
        id: "seg-1",
        document_id: "doc-1",
        node_id: "node-1",
        ordinal: 1,
        story_type: "body",
        context_path: "Heading 1",
        source_text: "Cross-Border Procurement Agreement",
        source_plain: "Cross-Border Procurement Agreement",
        target_text: "",
        target_plain: "",
        status: "draft",
        word_count: 4,
        char_count: 34,
        current_revision_no: 1,
        has_blocking_qa: false,
        qa_warning_count: 0,
        is_repetition: true,
        repetition_count: 3,
        last_origin: "tm",
        open_comments_count: 0,
        inline_tags: [],
        qa_findings: [],
        lease_holder_id: null,
        lease_expires_at: null,
        updated_at: null,
      },
    ];

    const termHits: TermHitDto[] = [
      {
        concept_id: "c-1",
        termbase_id: "tb-1",
        termbase_name: "Legal Termbase",
        domain: "legal",
        definition: "Public sector purchasing",
        source_term: "Procurement",
        matched_text: "Procurement",
        spans: [[13, 24]],
        source_status: "preferred",
        target_terms: [
          {
            term_text: "تدارکات",
            status: "preferred",
            part_of_speech: "noun",
            note: "Official ministry term",
          },
        ],
      },
    ];

    const textareaRef = { current: null as HTMLTextAreaElement | null };

    render(
      <SegmentGrid
        segments={segments}
        activeSegmentId="seg-1"
        activeTermHits={termHits}
        draftText=""
        saveState="saved"
        sourceLocale="en-US"
        targetLocale="fa-AF"
        sourceRtl={false}
        targetRtl={true}
        currentRole="translator"
        onSelectSegment={() => undefined}
        onChangeDraft={() => undefined}
        onInsertAtCursor={onInsertAtCursor}
        onConfirmAndNext={() => undefined}
        onSaveDraft={() => undefined}
        onCopySourceToTarget={() => undefined}
        onInsertMissingTags={() => undefined}
        onReviewerAction={async () => undefined}
        textareaRef={textareaRef}
      />
    );

    expect(screen.getByText("×3")).toBeInTheDocument();
    expect(screen.getByText(/r1 · TM/i)).toBeInTheDocument();

    const highlightMark = screen.getByTestId("source-term-highlight-c-1");
    expect(highlightMark).toHaveTextContent("Procurement");
    expect(highlightMark).toHaveClass("source-term-highlight");

    await user.click(highlightMark);
    expect(onInsertAtCursor).toHaveBeenCalledWith("تدارکات");
  });

  it("supports TM word diffs, Quick Add Term, bidirectional Concordance, Find & Replace, local draft recovery, and 3-way 409 conflict resolution in CatEditorView", async () => {
    const user = userEvent.setup();
    window.history.replaceState(null, "", "/projects/proj-1/documents/doc-1/editor");

    // Seed an unsaved local recovery draft for seg-1
    window.localStorage.setItem(
      "tmu_cat_local_draft:doc-1:seg-1",
      JSON.stringify({
        target_text: "پیش‌نویس بازیابی‌شده محلی",
        based_on_revision_no: 1,
        saved_at: "2026-11-03T10:00:00Z",
      })
    );

    const recordedCalls: Array<{ url: string; method: string; body: unknown }> = [];
    let simulateConflictOnce = true;

    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString();
      const method = (init?.method || "GET").toUpperCase();
      const parsedBody =
        typeof init?.body === "string" ? JSON.parse(init.body) : undefined;
      recordedCalls.push({ url, method, body: parsedBody });

      if (url.endsWith("/api/v1/projects/proj-1") && method === "GET") {
        return jsonResponse({
          id: "proj-1",
          name: "Procurement Suite",
          source_locale: "en-US",
          target_locale: "fa-AF",
          target_rtl: true,
          status: "active",
          primary_tm_id: "tm-1",
          primary_termbase_id: "tb-1",
          tm_entry_count: 12,
          termbase_concept_count: 4,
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
          status_counts: { draft: 1 },
          items: [
            {
              id: "seg-1",
              document_id: "doc-1",
              node_id: "node-1",
              ordinal: 1,
              story_kind: "body",
              breadcrumb: "Body / Paragraph 1",
              source_text: "Deliver monthly financial statements.",
              source_plain: "Deliver monthly financial statements.",
              target_text: "صورت‌های مالی را تسلیم نمایید.",
              target_plain: "صورت‌های مالی را تسلیم نمایید.",
              status: "draft",
              word_count: 4,
              char_count: 37,
              current_revision_no: 1,
              has_blocking_qa: false,
              qa_warning_count: 0,
              is_repetition: false,
              repetition_count: 1,
              last_origin: "human",
              open_comments_count: 0,
              inline_tags: [],
              qa_findings: [],
            },
          ],
        });
      }

      if (url.endsWith("/api/v1/segments/seg-1/lease") && method === "POST") {
        return jsonResponse({
          segment_id: "seg-1",
          lease_user_id: "usr-pm-1",
          lease_expires_at: "2030-01-01T00:05:00Z",
        });
      }

      if (url.endsWith("/api/v1/segments/seg-1/assistance") && method === "GET") {
        return jsonResponse({
          segment_id: "seg-1",
          tm_matches: [
            {
              entry_id: "tme-1",
              tm_id: "tm-ref",
              tm_name: "Ministry Legacy TM",
              penalty_applied: 4,
              is_writable_tm: false,
              score: 91,
              match_band: "fuzzy",
              source_text: "Deliver annual financial statements.",
              target_text: "صورت‌های مالی سالانه را تسلیم نمایید.",
              source_plain: "Deliver annual financial statements.",
              target_plain: "صورت‌های مالی سالانه را تسلیم نمایید.",
              origin: "import",
              explanations: ["Fuzzy similarity 95%", "TM penalty -4%"],
              diff_tokens: [
                { op: "equal", text: "Deliver " },
                { op: "delete", text: "annual" },
                { op: "insert", text: "monthly" },
                { op: "equal", text: " financial statements." },
              ],
            },
          ],
          term_hits: [],
          revisions: [],
        });
      }

      if (url.endsWith("/api/v1/projects/proj-1/quick-term") && method === "POST") {
        return jsonResponse(
          { concept_id: "c-new", termbase_id: "tb-1", termbase_name: "Project TB" },
          201
        );
      }

      if (url.includes("/api/v1/projects/proj-1/concordance") && method === "GET") {
        return jsonResponse({
          project_id: "proj-1",
          query: "تسلیم",
          side: "target",
          count: 1,
          items: [
            {
              id: "tme-99",
              tm_id: "tm-1",
              tm_name: "Primary Legal TM",
              source_plain: "Submit statements promptly.",
              target_plain: "صورت‌حساب‌ها را فوراً تسلیم نمایید.",
              origin: "human",
            },
          ],
        });
      }

      if (url.endsWith("/api/v1/documents/doc-1/replace") && method === "POST") {
        return jsonResponse({
          document_id: "doc-1",
          preview_only: Boolean((parsedBody as Record<string, unknown>)?.preview_only),
          search_in: "target",
          matches_found: 1,
          replacements_made: 1,
          affected_segments_count: 1,
          skipped_locked_count: 0,
          items: [
            {
              segment_id: "seg-1",
              ordinal: 1,
              match_count: 1,
              status: "draft",
              skipped_locked: false,
              preview_before: "صورت‌های مالی را تسلیم نمایید.",
              preview_after: "صورت‌های مالی ماهانه را تسلیم نمایید.",
            },
          ],
        });
      }

      if (url.endsWith("/api/v1/segments/seg-1/target") && method === "PUT") {
        if (simulateConflictOnce) {
          simulateConflictOnce = false;
          return jsonResponse(
            {
              error_code: "CONCURRENCY_REVISION_CONFLICT",
              stage: "persist_model",
              message: "Segment #1 is at revision 2, expected 1.",
              diagnostics: {
                segment_id: "seg-1",
                based_on_revision_no: 1,
                current_revision_no: 2,
                base_target_text: "صورت‌های مالی را تسلیم نمایید.",
                current_target_text: "ترجمه همکار در سرور (r2)",
                current_status: "translated",
                attempted_target_text: (parsedBody as Record<string, unknown>)?.target_text,
              },
            },
            409
          );
        }
        return jsonResponse({
          idempotent_replay: false,
          tm_updated: false,
          propagated_segment_ids: [],
          segment: {
            id: "seg-1",
            document_id: "doc-1",
            node_id: "node-1",
            ordinal: 1,
            story_kind: "body",
            breadcrumb: "Body / Paragraph 1",
            source_text: "Deliver monthly financial statements.",
            source_plain: "Deliver monthly financial statements.",
            target_text: String((parsedBody as Record<string, unknown>)?.target_text || ""),
            target_plain: String((parsedBody as Record<string, unknown>)?.target_text || ""),
            status: "draft",
            word_count: 4,
            char_count: 37,
            current_revision_no: 3,
            has_blocking_qa: false,
            qa_warning_count: 0,
            inline_tags: [],
            qa_findings: [],
          },
        });
      }

      throw new Error(`Unhandled mock URL: ${method} ${url}`);
    }) as typeof fetch;

    render(
      <RouterProvider>
        <CatEditorView projectId="proj-1" documentId="doc-1" currentRole="translator" />
      </RouterProvider>
    );

    // 1. Local Draft Recovery bar appears and restores draft
    const recoveryBar = await screen.findByTestId("local-draft-recovery-bar");
    expect(recoveryBar).toHaveTextContent("پیش‌نویس بازیابی‌شده محلی");
    await user.click(within(recoveryBar).getByRole("button", { name: /Restore Draft/i }));
    const targetBox = screen.getByLabelText(/Target segment 1/i) as HTMLTextAreaElement;
    expect(targetBox.value).toBe("پیش‌نویس بازیابی‌شده محلی");

    // 2. TM Match card renders word-level diff tokens & provenance/penalty badges
    await screen.findByText(/Ministry Legacy TM \(-4%\)/i);
    expect(screen.getByText("annual")).toHaveClass("tm-diff-del");
    expect(screen.getByText("monthly")).toHaveClass("tm-diff-ins");

    // 3. Quick Add Term directly from RightDock
    await user.click(screen.getByRole("button", { name: /Quick Term/i }));
    await user.type(screen.getByLabelText("Quick term source"), "statements");
    await user.type(screen.getByLabelText("Quick term target"), "صورت‌های مالی");
    await user.click(screen.getByRole("button", { name: /Save Term/i }));
    await waitFor(() => {
      expect(
        recordedCalls.some((c) => c.url.endsWith("/projects/proj-1/quick-term") && c.method === "POST")
      ).toBe(true);
    });

    // 4. Multi-TM Bidirectional Concordance search on Target
    await user.click(screen.getByRole("tab", { name: /Concordance/i }));
    await user.selectOptions(screen.getByLabelText("Concordance side"), "target");
    await user.type(
      screen.getByPlaceholderText(/Phrase or term in source or target/i),
      "تسلیم"
    );
    await user.click(screen.getByRole("button", { name: /^Search$/i }));
    await screen.findByText(/Primary Legal TM/i);
    expect(
      recordedCalls.some((c) => c.url.includes("/projects/proj-1/concordance") && c.url.includes("side=target"))
    ).toBe(true);

    // 5. Find & Replace bar (Preview + Replace All)
    await user.click(screen.getByTestId("toggle-find-replace-btn"));
    await user.type(screen.getByLabelText("Find text in document"), "مالی");
    await user.type(screen.getByLabelText("Replace text in target"), "مالی ماهانه");
    await user.click(screen.getByRole("button", { name: /Replace All/i }));
    await waitFor(() => {
      expect(
        recordedCalls.some((c) => c.url.endsWith("/documents/doc-1/replace") && c.method === "POST")
      ).toBe(true);
    });

    // 6. Save Draft triggers 409 -> 3-Way Conflict Resolution Modal -> Keep Mine & Save rebases onto r2!
    await user.clear(targetBox);
    await user.type(targetBox, "نسخه نهایی مترجم");
    await user.click(screen.getByRole("button", { name: /Save Draft/i }));

    const conflictModal = await screen.findByTestId("conflict-resolution-modal");
    expect(conflictModal).toHaveTextContent("ترجمه همکار در سرور (r2)");
    expect(conflictModal).toHaveTextContent("نسخه نهایی مترجم");

    await user.click(screen.getByTestId("conflict-keep-mine-btn"));
    await waitFor(() => {
      expect(screen.queryByTestId("conflict-resolution-modal")).not.toBeInTheDocument();
    });

    const savePuts = recordedCalls.filter(
      (c) => c.url.endsWith("/segments/seg-1/target") && c.method === "PUT"
    );
    expect(savePuts.length).toBeGreaterThanOrEqual(2);
    expect((savePuts[savePuts.length - 1].body as Record<string, unknown>).based_on_revision_no).toBe(2);
  });

  it("manages Multi-TM Cascade, Configurable QA Profiles, and Document Leverage Pre-Translation in ProjectDetailView", async () => {
    const user = userEvent.setup();
    window.history.replaceState(null, "", "/projects/proj-1");

    const recordedCalls: Array<{ url: string; method: string; body: unknown }> = [];

    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString();
      const method = (init?.method || "GET").toUpperCase();
      const parsedBody =
        typeof init?.body === "string" ? JSON.parse(init.body) : undefined;
      recordedCalls.push({ url, method, body: parsedBody });

      if (url.endsWith("/api/v1/projects/proj-1") && method === "GET") {
        return jsonResponse({
          id: "proj-1",
          name: "Ministry Governance Workspace",
          source_locale: "en-US",
          target_locale: "fa-AF",
          target_rtl: true,
          status: "active",
          domain: "legal",
          primary_tm_id: "tm-1",
          primary_termbase_id: "tb-1",
          tm_entry_count: 25,
          termbase_concept_count: 8,
          active_documents_count: 1,
          total_segments: 10,
          confirmed_segments: 4,
          completion_pct: 40,
          qa_settings: {
            preset: "standard",
            numbers_severity: "warning",
            forbidden_terms_severity: "error",
            urls_emails_severity: "warning",
          },
          resource_bindings: {
            tm_bindings: [
              {
                tm_id: "tm-1",
                name: "Primary Legal TM",
                source_locale: "en-US",
                target_locale: "fa-AF",
                priority: 1,
                is_writable: true,
                tm_allows_writes: true,
                penalty: 0,
                entry_count: 25,
              },
            ],
            termbase_bindings: [
              {
                termbase_id: "tb-1",
                name: "Primary Legal TB",
                priority: 1,
                concept_count: 8,
              },
            ],
          },
          documents: [
            {
              id: "doc-1",
              source_file_version_id: "sfv-1",
              version_number: 1,
              filename: "decree.docx",
              state: "ready",
              workflow_status: "in_translation",
              source_locale: "en-US",
              target_locale: "fa-AF",
              source_rtl: false,
              target_rtl: true,
              segment_count: 10,
              confirmed_segments: 4,
              total_words: 120,
              confirmed_words: 48,
              qa_open_errors: 0,
              qa_open_warnings: 1,
              completion_pct: 40,
            },
          ],
          superseded_documents: [],
          audit_events: [],
        });
      }

      if (url.includes("/api/v1/deliveries") && method === "GET") {
        return jsonResponse({ items: [] });
      }
      if (url.endsWith("/api/v1/termbases/tb-1/concepts") && method === "GET") {
        return jsonResponse({ items: [] });
      }
      if (url.endsWith("/api/v1/tms") && method === "GET") {
        return jsonResponse({
          items: [
            {
              id: "tm-1",
              name: "Primary Legal TM",
              source_locale: "en-US",
              target_locale: "fa-AF",
              domain: "legal",
              is_writable: true,
              entry_count: 25,
            },
            {
              id: "tm-2",
              name: "Historical Archive TM",
              source_locale: "en-US",
              target_locale: "fa-AF",
              domain: "legal",
              is_writable: true,
              entry_count: 140,
            },
          ],
        });
      }
      if (url.endsWith("/api/v1/termbases") && method === "GET") {
        return jsonResponse({ items: [] });
      }
      if (url.endsWith("/api/v1/documents/doc-1/analysis") && method === "GET") {
        return jsonResponse({
          document_id: "doc-1",
          source_file_version_id: "sfv-1",
          filename: "decree.docx",
          source_locale: "en-US",
          target_locale: "fa-AF",
          total_segments: 10,
          total_words: 120,
          confirmed_segments: 4,
          confirmed_words: 48,
          leveraged_words: 84,
          tm_leverage_pct: 70.0,
          weighted_effort_words: 52.5,
          tm_bindings_used: [
            { tm_id: "tm-1", name: "Primary Legal TM", priority: 1, penalty: 0, is_writable: true },
          ],
          bands: [
            { band: "exact_100", label: "100% Exact Match", weight: 0.1, segments: 5, words: 60, pct_words: 50 },
            { band: "fuzzy_85_94", label: "85–94% Fuzzy", weight: 0.5, segments: 2, words: 24, pct_words: 20 },
            { band: "no_match", label: "No Match (<75%)", weight: 1.0, segments: 3, words: 36, pct_words: 30 },
          ],
        });
      }
      if (url.endsWith("/api/v1/documents/doc-1/pretranslate") && method === "POST") {
        return jsonResponse({
          document_id: "doc-1",
          min_score: 100,
          segments_examined: 6,
          segments_pretranslated: 5,
          confirmed_count: 5,
          draft_count: 0,
          skipped_locked_or_confirmed: 4,
        });
      }
      if (url.endsWith("/api/v1/projects/proj-1/resources") && method === "PUT") {
        return jsonResponse({ tm_bindings: [], termbase_bindings: [] });
      }
      if (url.endsWith("/api/v1/projects/proj-1") && method === "PATCH") {
        return jsonResponse({ id: "proj-1" });
      }
      if (url.endsWith("/api/v1/documents/doc-1/qa/run") && method === "POST") {
        return jsonResponse({ document_id: "doc-1", total_open_errors: 0, total_open_warnings: 0, export_ready: true, findings: [] });
      }

      throw new Error(`Unhandled URL in workspace test: ${method} ${url}`);
    }) as typeof fetch;

    render(
      <RouterProvider>
        <ProjectDetailView projectId="proj-1" currentRole="pm" actors={[]} />
      </RouterProvider>
    );

    await screen.findByText("Ministry Governance Workspace");

    // 1. Open Document Leverage Analysis & Run Pre-Translation
    await user.click(screen.getByTestId("analyze-doc-btn-doc-1"));
    const levModal = await screen.findByTestId("workspace-leverage-modal");
    expect(levModal).toHaveTextContent("TM Leverage: 70%");
    expect(levModal).toHaveTextContent("100% Exact Match");
    await user.click(screen.getByTestId("workspace-run-pretranslate-btn"));
    await waitFor(() => {
      expect(
        recordedCalls.some((c) => c.url.endsWith("/documents/doc-1/pretranslate") && c.method === "POST")
      ).toBe(true);
    });

    // 2. Open Linguistic Resources tab, attach Historical Archive TM & save cascade
    await user.click(screen.getByRole("tab", { name: /Linguistic Resources/i }));
    const attachSelect = await screen.findByLabelText("Attach reference TM");
    await waitFor(() => {
      expect(within(attachSelect).getByText(/Historical Archive TM/i)).toBeInTheDocument();
    });
    await user.selectOptions(attachSelect, "tm-2");
    await user.click(screen.getByRole("button", { name: /Attach TM/i }));
    await user.click(screen.getByTestId("save-tm-cascade-btn"));
    await waitFor(() => {
      const putCall = recordedCalls.find(
        (c) => c.url.endsWith("/projects/proj-1/resources") && c.method === "PUT"
      );
      expect(putCall).toBeDefined();
      expect(((putCall?.body as Record<string, unknown>).tm_bindings as unknown[]).length).toBe(2);
    });

    // 3. Open Project Settings tab, switch QA Preset to Strict & Save QA Profile
    await user.click(screen.getByRole("tab", { name: /Project Settings/i }));
    await user.selectOptions(screen.getByLabelText(/QA Profile Preset/i), "strict");
    await user.click(screen.getByTestId("save-qa-profile-btn"));
    await waitFor(() => {
      const patchCall = recordedCalls.find(
        (c) => c.url.endsWith("/projects/proj-1") && c.method === "PATCH"
      );
      expect(patchCall).toBeDefined();
      expect(
        ((patchCall?.body as Record<string, unknown>).qa_settings as Record<string, unknown>).preset
      ).toBe("strict");
    });
  });
});
