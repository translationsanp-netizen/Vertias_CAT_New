import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { setStoredSessionToken } from "../api/client";
import { CatEditorView } from "../components/CatEditorView";
import { ReviewerWorkspaceView } from "../components/ReviewerWorkspaceView";
import { SegmentGrid } from "../components/SegmentGrid";
import { RouterProvider } from "../router";
import type { SegmentDto, TrackedChangeDto } from "../types/cat";
import { buildPendingRedlineRuns, tokenizeAstUnits } from "../utils/tags";

const originalFetch = globalThis.fetch;

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("Release 2 Increment 2 — Professional Review, AST Tracked Changes, Revision Compare/Restore, Threaded Comments & Governance UI", () => {
  beforeEach(() => {
    window.localStorage.clear();
    setStoredSessionToken("test-bearer-inc2");
  });

  afterEach(() => {
    globalThis.fetch = originalFetch;
    window.localStorage.clear();
  });

  it("tokenizes canonical tagged text identically to backend AST units and builds inline redlines preserving atomic tags", () => {
    const tagged = "لطفا <g1>قرارداد رسمی</g1> را با <ph1/> تایید کنید.";
    const units = tokenizeAstUnits(tagged);
    expect(units).toContain("<g1>");
    expect(units).toContain("</g1>");
    expect(units).toContain("<ph1/>");

    const openIdx = units.indexOf("<g1>");
    const closeIdx = units.indexOf("</g1>");
    const pendingChange: TrackedChangeDto = {
      id: "tc-ast-1",
      segment_id: "seg-rtl-1",
      document_id: "doc-rtl-1",
      ordinal_in_batch: 1,
      change_type: "replace",
      before_fragment: "<g1>پیشنهاد اولیه</g1>",
      after_fragment: "<g1>قرارداد رسمی</g1>",
      before_plain: "پیشنهاد اولیه",
      after_plain: "قرارداد رسمی",
      token_start: openIdx,
      token_end: closeIdx + 1,
      status: "pending",
      based_on_revision_no: 1,
      proposed_revision_no: 2,
      decided_revision_no: null,
      author_id: "u-rev",
      author_name: "Senior Reviewer",
      author_role: "reviewer",
      decided_by_id: null,
      decided_by_name: null,
      decision_note: "",
      created_at: "2026-11-03T12:00:00Z",
      decided_at: null,
    };

    const runs = buildPendingRedlineRuns(tagged, [pendingChange]);
    expect(runs.map((r) => r.kind)).toEqual(["unchanged", "delete", "insert", "unchanged"]);
    expect(runs[1].taggedText).toBe("<g1>پیشنهاد اولیه</g1>");
    expect(runs[2].taggedText).toBe("<g1>قرارداد رسمی</g1>");
    expect(runs[3].taggedText).toContain("<ph1/>");
  });

  it("renders pending, accepted, and rejected tracked changes distinctly with RTL & atomic tags and triggers individual and bulk decisions", async () => {
    const user = userEvent.setup();
    const onDecideSingle = vi.fn();
    const onDecideAll = vi.fn();

    const trackedChanges: TrackedChangeDto[] = [
      {
        id: "tc-pend-1",
        segment_id: "seg-1",
        document_id: "doc-1",
        ordinal_in_batch: 1,
        change_type: "replace",
        before_fragment: "<g1>پیشنهاد</g1>",
        after_fragment: "<g1>قرارداد رسمی</g1>",
        before_plain: "پیشنهاد",
        after_plain: "قرارداد رسمی",
        token_start: 2,
        token_end: 7,
        status: "pending",
        based_on_revision_no: 1,
        proposed_revision_no: 2,
        decided_revision_no: null,
        author_id: "u-rev",
        author_name: "Ahmad Reviewer",
        author_role: "reviewer",
        decided_by_id: null,
        decided_by_name: null,
        decision_note: "",
        created_at: "2026-11-03T12:00:00Z",
        decided_at: null,
      },
      {
        id: "tc-acc-1",
        segment_id: "seg-1",
        document_id: "doc-1",
        ordinal_in_batch: 2,
        change_type: "insert",
        before_fragment: "",
        after_fragment: "نهایی ",
        before_plain: "",
        after_plain: "نهایی ",
        token_start: 8,
        token_end: 10,
        status: "accepted",
        based_on_revision_no: 1,
        proposed_revision_no: 2,
        decided_revision_no: 3,
        author_id: "u-rev",
        author_name: "Ahmad Reviewer",
        author_role: "reviewer",
        decided_by_id: "u-rev",
        decided_by_name: "Ahmad Reviewer",
        decision_note: "Approved term",
        created_at: "2026-11-03T12:00:00Z",
        decided_at: "2026-11-03T12:05:00Z",
      },
      {
        id: "tc-rej-1",
        segment_id: "seg-1",
        document_id: "doc-1",
        ordinal_in_batch: 3,
        change_type: "delete",
        before_fragment: "فوری",
        after_fragment: "",
        before_plain: "فوری",
        after_plain: "",
        token_start: 10,
        token_end: 10,
        status: "rejected",
        based_on_revision_no: 1,
        proposed_revision_no: 2,
        decided_revision_no: 3,
        author_id: "u-rev",
        author_name: "Ahmad Reviewer",
        author_role: "reviewer",
        decided_by_id: "u-pm",
        decided_by_name: "Maryam PM",
        decision_note: "Keep urgency modifier",
        created_at: "2026-11-03T12:00:00Z",
        decided_at: "2026-11-03T12:06:00Z",
      },
    ];

    const seg: SegmentDto = {
      id: "seg-1",
      document_id: "doc-1",
      node_id: "node-1",
      ordinal: 1,
      story_type: "body",
      context_path: "Table 1, R1C1",
      source_text: "Please sign the <g1>official contract</g1>.",
      source_plain: "Please sign the official contract.",
      target_text: "لطفا <g1>قرارداد رسمی</g1> نهایی فوری را امضا کنید.",
      target_plain: "لطفا قرارداد رسمی نهایی فوری را امضا کنید.",
      status: "translated",
      word_count: 6,
      char_count: 42,
      current_revision_no: 3,
      has_blocking_qa: false,
      qa_warning_count: 0,
      is_repetition: false,
      open_comments_count: 1,
      pending_tracked_changes_count: 1,
      accepted_tracked_changes_count: 1,
      rejected_tracked_changes_count: 1,
      tracked_changes: trackedChanges,
      last_origin: "review_edit",
      inline_tags: [
        { tag_id: "g1", tag_type: "open", pair_id: "g1", display_label: "bold", raw_placeholder: null },
        { tag_id: "g1", tag_type: "close", pair_id: "g1", display_label: "/bold", raw_placeholder: null },
      ],
      qa_findings: [],
      lease_holder_id: null,
      lease_expires_at: null,
      updated_at: null,
    };

    const textareaRef = { current: null as HTMLTextAreaElement | null };

    render(
      <SegmentGrid
        segments={[seg]}
        activeSegmentId="seg-1"
        activeTrackedChanges={trackedChanges}
        trackChangesMode={true}
        draftText={seg.target_text}
        saveState="saved"
        sourceLocale="en-US"
        targetLocale="fa-AF"
        sourceRtl={false}
        targetRtl={true}
        currentRole="reviewer"
        onSelectSegment={() => undefined}
        onChangeDraft={() => undefined}
        onInsertAtCursor={() => undefined}
        onConfirmAndNext={() => undefined}
        onSaveDraft={() => undefined}
        onCopySourceToTarget={() => undefined}
        onInsertMissingTags={() => undefined}
        onReviewerAction={() => undefined}
        onDecideTrackedChange={onDecideSingle}
        onDecideAllTrackedChanges={onDecideAll}
        textareaRef={textareaRef}
      />
    );

    const tcStrip = screen.getByTestId("active-segment-tracked-changes");
    expect(within(tcStrip).getByText("1 pending")).toBeInTheDocument();

    // Expand decided changes to verify distinct pending / accepted / rejected display
    await user.click(within(tcStrip).getByRole("button", { name: /Show Accepted\/Rejected \(2\)/i }));
    expect(screen.getByTestId("tracked-change-item-tc-pend-1")).toHaveTextContent("pending");
    expect(screen.getByTestId("tracked-change-item-tc-acc-1")).toHaveTextContent("accepted");
    expect(screen.getByTestId("tracked-change-item-tc-rej-1")).toHaveTextContent("rejected");

    // Atomic inline tags preserved inside redline preview
    const preview = screen.getByTestId("active-segment-redline-preview");
    expect(preview).toHaveAttribute("dir", "rtl");
    expect(preview.textContent).toContain("<g1>");
    expect(preview.textContent).toContain("</g1>");

    // Individual accept/reject & bulk accept-all/reject-all callbacks
    await user.click(screen.getByTestId("accept-tc-tc-pend-1"));
    expect(onDecideSingle).toHaveBeenCalledWith("tc-pend-1", "accept");

    await user.click(screen.getByTestId("reject-all-tc-btn"));
    expect(onDecideAll).toHaveBeenCalledWith("seg-1", "reject");
  });

  it("loads Reviewer Workspace queue, filters scopes, surfaces governance errors, and submits audited return-for-revision decisions", async () => {
    const user = userEvent.setup();
    const calls: Array<{ url: string; method: string; body?: unknown }> = [];

    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method || "GET").toUpperCase();
      const body = init?.body ? JSON.parse(String(init.body)) : undefined;
      calls.push({ url, method, body });

      if (url.includes("/api/v1/reviews/queue")) {
        return jsonResponse({
          summary: {
            assigned_to_me_in_review: 2,
            awaiting_review_total: 3,
            documents_with_pending_changes: 1,
            documents_with_blocking_qa: 1,
            recently_reviewed: 4,
          },
          scope: url.includes("scope=assigned_to_me") ? "assigned_to_me" : "awaiting_review",
          items: [
            {
              id: "doc-gov-1",
              source_file_version_id: "ver-1",
              project_id: "proj-1",
              project_name: "Ministry Procurement Charter",
              filename: "charter_dari.docx",
              version_number: 1,
              status: "ready",
              workflow_status: "in_review",
              assigned_translator_id: "u-tr",
              assigned_translator_name: "Zahra Translator",
              assigned_reviewer_id: "u-rv",
              assigned_reviewer_name: "Ahmad Reviewer",
              due_at: null,
              source_locale: "en-US",
              target_locale: "fa-AF",
              source_rtl: false,
              target_rtl: true,
              source_sha256: "abc",
              parser_version: "1.0",
              segmentation_version: "1.0",
              total_segments: 12,
              total_words: 140,
              confirmed_words: 140,
              status_counts: { confirmed: 10, reviewed: 2 },
              blocking_qa_segments: 1,
              open_qa_errors: 1,
              open_qa_warnings: 2,
              open_comments_count: 1,
              pending_tracked_changes_count: 2,
              accepted_tracked_changes_count: 1,
              rejected_tracked_changes_count: 0,
              latest_review_decision: null,
              completion_pct: 100,
              part_inventory: [],
              warnings: [],
              created_at: "2026-11-03T10:00:00Z",
              updated_at: "2026-11-03T12:00:00Z",
            },
          ],
        });
      }

      if (url.endsWith("/api/v1/documents/doc-gov-1/review-decision") && method === "POST") {
        if (body?.decision === "approved") {
          return jsonResponse(
            {
              error_code: "QA_BLOCKING_EXPORT",
              stage: "qa_check",
              message: "Cannot approve document while 1 mandatory QA error(s) remain unresolved.",
            },
            422
          );
        }
        return jsonResponse({
          document: {
            id: "doc-gov-1",
            filename: "charter_dari.docx",
            workflow_status: "changes_requested",
          },
          decision_record: {
            id: "dec-1",
            document_id: "doc-gov-1",
            source_file_version_id: "ver-1",
            decision: "changes_requested",
            reviewer_id: "u-rv",
            reviewer_name: "Ahmad Reviewer",
            reviewer_role: "reviewer",
            reason: "Please align clause 4 terminology and resolve numeric mismatch.",
            blocking_qa_count: 1,
            overridden_qa_count: 0,
            pending_tracked_changes_count: 2,
            unresolved_comments_count: 1,
            created_at: "2026-11-03T12:30:00Z",
          },
        });
      }

      return jsonResponse({});
    }) as typeof fetch;

    render(
      <RouterProvider>
        <ReviewerWorkspaceView currentRole="reviewer" />
      </RouterProvider>
    );

    await waitFor(() => {
      expect(screen.getByText("charter_dari.docx")).toBeInTheDocument();
    });
    expect(screen.getByText("2 pending")).toBeInTheDocument();
    expect(screen.getByText("1 QA err")).toBeInTheDocument();

    // Switch scope tab to Assigned to Me
    await user.click(screen.getByTestId("review-scope-assigned_to_me"));
    await waitFor(() => {
      expect(calls.some((c) => c.url.includes("scope=assigned_to_me"))).toBe(true);
    });

    // Open Sign-Off modal -> attempt blocked approval -> see QA governance error
    await user.click(screen.getByTestId("quick-signoff-doc-gov-1"));
    const modal = screen.getByTestId("workspace-signoff-modal");
    await user.click(within(modal).getByRole("button", { name: /Record Decision/i }));
    await waitFor(() => {
      expect(
        within(modal).getByText(/Cannot approve document while 1 mandatory QA error/i)
      ).toBeInTheDocument();
    });

    // Switch to Return for Revision with reason -> succeeds
    await user.selectOptions(
      within(modal).getByLabelText("Workspace review decision"),
      "changes_requested"
    );
    await user.type(
      within(modal).getByLabelText("Workspace review reason"),
      "Please align clause 4 terminology and resolve numeric mismatch."
    );
    await user.click(within(modal).getByRole("button", { name: /Record Decision/i }));

    await waitFor(() => {
      expect(screen.getByText(/Recorded 'changes requested' on charter_dari.docx/i)).toBeInTheDocument();
    });
  });

  it("supports proposing tracked changes, comparing revisions, non-destructive audited restore, threaded @mention comments, and review sign-off in CatEditorView", async () => {
    const user = userEvent.setup();
    let currentRevNo = 2;
    let currentTarget = "لطفا <g1>پیشنهاد</g1> را امضا کنید.";
    let pendingChanges: TrackedChangeDto[] = [];
    let commentsList = [
      {
        id: "c-root-1",
        segment_id: "seg-ed-1",
        document_id: "doc-ed-1",
        parent_comment_id: null,
        author_id: "u-rv",
        author_name: "Ahmad Reviewer",
        author_role: "reviewer",
        comment_kind: "review_feedback",
        body: "Use official contract term here.",
        mentioned_user_ids: [] as string[],
        resolved: false,
        reopened_count: 0,
        created_at: "2026-11-03T12:00:00Z",
        replies: [] as Array<Record<string, unknown>>,
      },
    ];

    const calls: Array<{ url: string; method: string; body?: Record<string, unknown> }> = [];

    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method || "GET").toUpperCase();
      const body = init?.body ? (JSON.parse(String(init.body)) as Record<string, unknown>) : undefined;
      calls.push({ url, method, body });

      if (url.endsWith("/api/v1/projects/proj-ed-1")) {
        return jsonResponse({
          id: "proj-ed-1",
          name: "Review Editor Test Project",
          description: "",
          domain: "legal",
          status: "active",
          source_locale: "en-US",
          target_locale: "fa-AF",
          source_rtl: false,
          target_rtl: true,
          primary_tm_id: "tm-1",
          primary_termbase_id: "tb-1",
          qa_settings: {},
          tm_entry_count: 5,
          termbase_concept_count: 3,
          document_count: 1,
          total_segments: 1,
          total_words: 6,
          confirmed_words: 6,
          completion_pct: 100,
          documents: [],
          version_history: [],
          recent_jobs: [],
          audit_events: [],
          created_at: "2026-11-03T10:00:00Z",
          updated_at: "2026-11-03T12:00:00Z",
        });
      }

      if (url.endsWith("/api/v1/documents/doc-ed-1")) {
        return jsonResponse({
          id: "doc-ed-1",
          source_file_version_id: "ver-ed-1",
          project_id: "proj-ed-1",
          filename: "agreement.docx",
          version_number: 1,
          status: "ready",
          workflow_status: "in_review",
          assigned_translator_id: "u-tr",
          assigned_translator_name: "Zahra Translator",
          assigned_reviewer_id: "u-rv",
          assigned_reviewer_name: "Ahmad Reviewer",
          due_at: null,
          source_locale: "en-US",
          target_locale: "fa-AF",
          source_rtl: false,
          target_rtl: true,
          source_sha256: "sha",
          parser_version: "1.0",
          segmentation_version: "1.0",
          total_segments: 1,
          total_words: 6,
          confirmed_words: 6,
          status_counts: { confirmed: 1 },
          blocking_qa_segments: 0,
          open_qa_errors: 0,
          open_qa_warnings: 0,
          open_comments_count: commentsList.filter((c) => !c.resolved).length,
          pending_tracked_changes_count: pendingChanges.filter((c) => c.status === "pending").length,
          completion_pct: 100,
          part_inventory: [],
          warnings: [],
          created_at: "2026-11-03T10:00:00Z",
          updated_at: "2026-11-03T12:00:00Z",
        });
      }

      if (url.includes("/api/v1/documents/doc-ed-1/segments")) {
        return jsonResponse({
          total_in_document: 1,
          total_matching: 1,
          status_counts: { confirmed: 1 },
          offset: 0,
          limit: 1500,
          items: [
            {
              id: "seg-ed-1",
              document_id: "doc-ed-1",
              node_id: "node-1",
              ordinal: 1,
              story_kind: "body",
              breadcrumb: "Body > P1",
              source_text: "Please sign the <g1>contract</g1>.",
              source_plain: "Please sign the contract.",
              target_text: currentTarget,
              target_plain: currentTarget.replace(/<\/?g1>/g, ""),
              status: "confirmed",
              word_count: 5,
              char_count: 27,
              current_revision_no: currentRevNo,
              has_blocking_qa: false,
              qa_warning_count: 0,
              is_repetition: false,
              open_comments_count: 1,
              pending_tracked_changes_count: pendingChanges.filter((c) => c.status === "pending").length,
              tracked_changes: pendingChanges,
              inline_tags: [
                { tag_code: "g1", kind: "open", pair_code: "g1", display_label: "bold" },
                { tag_code: "g1", kind: "close", pair_code: "g1", display_label: "/bold" },
              ],
              qa_findings: [],
            },
          ],
        });
      }

      if (url.endsWith("/api/v1/segments/seg-ed-1/lease")) {
        return jsonResponse({ segment_id: "seg-ed-1", lease_user_id: "u-rv", lease_expires_at: "2026-11-03T13:00:00Z" });
      }

      if (url.endsWith("/api/v1/segments/seg-ed-1/assistance")) {
        return jsonResponse({
          segment_id: "seg-ed-1",
          tm_matches: [],
          term_hits: [],
          tracked_changes: pendingChanges,
          revisions: [
            {
              revision_no: currentRevNo,
              based_on_revision_no: 1,
              target_text: currentTarget,
              target_plain: currentTarget.replace(/<\/?g1>/g, ""),
              status: "confirmed",
              origin: "review_edit",
              author_id: "u-rv",
              author_name: "Ahmad Reviewer",
              comment: "Reviewer revision",
              created_at: "2026-11-03T12:10:00Z",
            },
            {
              revision_no: 1,
              based_on_revision_no: 0,
              target_text: "لطفا <g1>پیشنهاد</g1> را امضا کنید.",
              target_plain: "لطفا پیشنهاد را امضا کنید.",
              status: "confirmed",
              origin: "human",
              author_id: "u-tr",
              author_name: "Zahra Translator",
              comment: "Initial translation",
              created_at: "2026-11-03T11:00:00Z",
            },
          ],
        });
      }

      if (url.endsWith("/api/v1/segments/seg-ed-1/tracked-changes") && method === "POST") {
        currentRevNo += 1;
        currentTarget = String(body?.target_text || currentTarget);
        pendingChanges = [
          {
            id: "tc-live-1",
            segment_id: "seg-ed-1",
            document_id: "doc-ed-1",
            ordinal_in_batch: 1,
            change_type: "replace",
            before_fragment: "<g1>پیشنهاد</g1>",
            after_fragment: "<g1>قرارداد رسمی</g1>",
            before_plain: "پیشنهاد",
            after_plain: "قرارداد رسمی",
            token_start: 2,
            token_end: 7,
            status: "pending",
            based_on_revision_no: currentRevNo - 1,
            proposed_revision_no: currentRevNo,
            decided_revision_no: null,
            author_id: "u-rv",
            author_name: "Ahmad Reviewer",
            author_role: "reviewer",
            decided_by_id: null,
            decided_by_name: null,
            decision_note: "",
            created_at: "2026-11-03T12:15:00Z",
            decided_at: null,
          },
        ];
        return jsonResponse({
          segment: {
            id: "seg-ed-1",
            document_id: "doc-ed-1",
            node_id: "node-1",
            ordinal: 1,
            story_kind: "body",
            breadcrumb: "Body > P1",
            source_text: "Please sign the <g1>contract</g1>.",
            source_plain: "Please sign the contract.",
            target_text: currentTarget,
            target_plain: "لطفا قرارداد رسمی را امضا کنید.",
            status: "translated",
            word_count: 5,
            char_count: 31,
            current_revision_no: currentRevNo,
            has_blocking_qa: false,
            qa_warning_count: 0,
            is_repetition: false,
            open_comments_count: 1,
            pending_tracked_changes_count: 1,
            tracked_changes: pendingChanges,
            inline_tags: [
              { tag_code: "g1", kind: "open", pair_code: "g1", display_label: "bold" },
              { tag_code: "g1", kind: "close", pair_code: "g1", display_label: "/bold" },
            ],
            qa_findings: [],
          },
          tracked_changes: pendingChanges,
          pending_count: 1,
          idempotent_replay: false,
        });
      }

      if (url.includes("/api/v1/segments/seg-ed-1/revisions/compare")) {
        return jsonResponse({
          segment_id: "seg-ed-1",
          ordinal: 1,
          source_text: "Please sign the <g1>contract</g1>.",
          source_plain: "Please sign the contract.",
          from_revision: {
            revision_no: 1,
            based_on_revision_no: 0,
            target_text: "لطفا <g1>پیشنهاد</g1> را امضا کنید.",
            target_plain: "لطفا پیشنهاد را امضا کنید.",
            status: "confirmed",
            origin: "human",
            author_id: "u-tr",
            author_name: "Zahra Translator",
            comment: "",
            created_at: "2026-11-03T11:00:00Z",
          },
          to_revision: {
            revision_no: currentRevNo,
            based_on_revision_no: 1,
            target_text: currentTarget,
            target_plain: "لطفا قرارداد رسمی را امضا کنید.",
            status: "translated",
            origin: "review_edit",
            author_id: "u-rv",
            author_name: "Ahmad Reviewer",
            comment: "",
            created_at: "2026-11-03T12:15:00Z",
          },
          identical: false,
          diff_hunks: [
            { op: "equal", before_fragment: "لطفا ", after_fragment: "لطفا ", before_plain: "لطفا ", after_plain: "لطفا " },
            {
              op: "replace",
              before_fragment: "<g1>پیشنهاد</g1>",
              after_fragment: "<g1>قرارداد رسمی</g1>",
              before_plain: "پیشنهاد",
              after_plain: "قرارداد رسمی",
            },
            { op: "equal", before_fragment: " را امضا کنید.", after_fragment: " را امضا کنید.", before_plain: " را امضا کنید.", after_plain: " را امضا کنید." },
          ],
        });
      }

      if (url.endsWith("/api/v1/segments/seg-ed-1/revisions/1/restore") && method === "POST") {
        currentRevNo += 1;
        currentTarget = "لطفا <g1>پیشنهاد</g1> را امضا کنید.";
        pendingChanges = [];
        return jsonResponse({
          segment: {
            id: "seg-ed-1",
            document_id: "doc-ed-1",
            node_id: "node-1",
            ordinal: 1,
            story_kind: "body",
            breadcrumb: "Body > P1",
            source_text: "Please sign the <g1>contract</g1>.",
            source_plain: "Please sign the contract.",
            target_text: currentTarget,
            target_plain: "لطفا پیشنهاد را امضا کنید.",
            status: "confirmed",
            word_count: 5,
            char_count: 27,
            current_revision_no: currentRevNo,
            has_blocking_qa: false,
            qa_warning_count: 0,
            is_repetition: false,
            open_comments_count: 1,
            pending_tracked_changes_count: 0,
            tracked_changes: [],
            inline_tags: [
              { tag_code: "g1", kind: "open", pair_code: "g1", display_label: "bold" },
              { tag_code: "g1", kind: "close", pair_code: "g1", display_label: "/bold" },
            ],
            qa_findings: [],
          },
          restored_from_revision_no: 1,
          new_revision_no: currentRevNo,
          tm_updated: true,
        });
      }

      if (url.endsWith("/api/v1/actors")) {
        return jsonResponse({
          dev_quick_switch_enabled: false,
          items: [
            { id: "u-tr", email: "tr@tmu.local", display_name: "Zahra Translator", role: "translator" },
          ],
        });
      }

      if (url.endsWith("/api/v1/segments/seg-ed-1/comments") && method === "GET") {
        return jsonResponse({ items: commentsList });
      }

      if (url.endsWith("/api/v1/segments/seg-ed-1/comments") && method === "POST") {
        if (body?.parent_comment_id) {
          commentsList[0].replies.push({
            id: "c-rep-1",
            segment_id: "seg-ed-1",
            document_id: "doc-ed-1",
            parent_comment_id: body.parent_comment_id,
            author_name: "Zahra Translator",
            author_role: "translator",
            comment_kind: "comment",
            body: body.body,
            resolved: false,
            created_at: "2026-11-03T12:20:00Z",
          });
          return jsonResponse({
            id: "c-rep-1",
            segment_id: "seg-ed-1",
            segment_status: "confirmed",
            current_revision_no: currentRevNo,
            body: body.body,
          });
        }
        commentsList.push({
          id: "c-root-2",
          segment_id: "seg-ed-1",
          document_id: "doc-ed-1",
          parent_comment_id: null,
          author_id: "u-rv",
          author_name: "Ahmad Reviewer",
          author_role: "reviewer",
          comment_kind: String(body?.comment_kind || "comment"),
          body: String(body?.body || ""),
          mentioned_user_ids: (body?.mentioned_user_ids as string[]) || [],
          resolved: false,
          reopened_count: 0,
          created_at: "2026-11-03T12:21:00Z",
          replies: [],
        });
        return jsonResponse({
          id: "c-root-2",
          segment_id: "seg-ed-1",
          segment_status: "confirmed",
          current_revision_no: currentRevNo,
          body: body?.body,
        });
      }

      if (url.endsWith("/api/v1/documents/doc-ed-1/review-decisions")) {
        return jsonResponse({ document_id: "doc-ed-1", items: [] });
      }

      if (url.endsWith("/api/v1/documents/doc-ed-1/review-decision") && method === "POST") {
        return jsonResponse({
          document: {
            id: "doc-ed-1",
            filename: "agreement.docx",
            workflow_status: "approved",
            open_qa_errors: 0,
            open_qa_warnings: 0,
            open_comments_count: 0,
            pending_tracked_changes_count: 0,
            source_locale: "en-US",
            target_locale: "fa-AF",
            target_rtl: true,
          },
          decision_record: {
            id: "dec-ed-1",
            document_id: "doc-ed-1",
            source_file_version_id: "ver-ed-1",
            decision: "approved",
            reviewer_id: "u-rv",
            reviewer_name: "Ahmad Reviewer",
            reviewer_role: "reviewer",
            reason: "All terminology and tags verified.",
            blocking_qa_count: 0,
            overridden_qa_count: 0,
            pending_tracked_changes_count: 0,
            unresolved_comments_count: 0,
            created_at: "2026-11-03T12:30:00Z",
          },
        });
      }

      return jsonResponse({});
    }) as typeof fetch;

    render(
      <RouterProvider>
        <CatEditorView projectId="proj-ed-1" documentId="doc-ed-1" currentRole="reviewer" />
      </RouterProvider>
    );

    await waitFor(() => {
      expect(screen.getByLabelText("Target segment 1")).toBeInTheDocument();
    });

    // 1. Enable Track Changes mode & propose an AST-safe tracked change
    await user.click(screen.getByTestId("toggle-track-changes-btn"));
    expect(screen.getByTestId("toggle-track-changes-btn")).toHaveTextContent("Track Changes: ON");

    const editor = screen.getByLabelText("Target segment 1");
    await user.clear(editor);
    await user.type(editor, "لطفا <g1>قرارداد رسمی</g1> را امضا کنید.");
    await user.click(screen.getByRole("button", { name: /Propose Change & Next/i }));

    await waitFor(() => {
      expect(
        calls.some((c) => c.url.endsWith("/api/v1/segments/seg-ed-1/tracked-changes") && c.method === "POST")
      ).toBe(true);
    });
    expect(screen.getByTestId("active-segment-tracked-changes")).toBeInTheDocument();

    // 2. Open History tab -> compare two revisions -> perform non-destructive audited restore
    await user.click(screen.getByRole("tab", { name: /History/i }));
    await waitFor(() => {
      expect(screen.getByTestId("compare-revisions-btn")).toBeInTheDocument();
    });
    await user.click(screen.getByTestId("compare-revisions-btn"));
    await waitFor(() => {
      expect(screen.getByTestId("revision-compare-result")).toHaveTextContent("قرارداد رسمی");
    });

    await user.click(screen.getByTestId("restore-revision-btn-1"));
    await waitFor(() => {
      expect(screen.getByTestId("history-feedback-banner")).toHaveTextContent(
        /Restored r1 as new audited revision r4/i
      );
    });

    // 3. Open Comments tab -> @mention translator & post threaded reply
    await user.click(screen.getByRole("tab", { name: /Comments/i }));
    await waitFor(() => {
      expect(screen.getByText("Use official contract term here.")).toBeInTheDocument();
    });
    await user.click(screen.getByTestId("mention-actor-u-tr"));
    await user.click(screen.getByRole("button", { name: /Post Comment/i }));
    await waitFor(() => {
      expect(
        calls.some(
          (c) =>
            c.url.endsWith("/api/v1/segments/seg-ed-1/comments") &&
            c.method === "POST" &&
            Array.isArray(c.body?.mentioned_user_ids) &&
            (c.body?.mentioned_user_ids as string[]).includes("u-tr")
        )
      ).toBe(true);
    });

    const firstThread = screen.getByTestId("comment-thread-c-root-1");
    await user.click(within(firstThread).getByRole("button", { name: /Reply/i }));
    await user.type(within(firstThread).getByLabelText("Reply to comment"), "Updated per glossary.");
    await user.click(within(firstThread).getByRole("button", { name: /^Send$/i }));
    await waitFor(() => {
      expect(screen.getByText("Updated per glossary.")).toBeInTheDocument();
    });

    // 4. Open Review Governance Modal & approve document
    await user.click(screen.getByTestId("open-review-governance-btn"));
    const govModal = screen.getByTestId("review-governance-modal");
    await user.type(within(govModal).getByLabelText("Review decision reason"), "All terminology and tags verified.");
    await user.click(screen.getByTestId("submit-review-decision-btn"));

    await waitFor(() => {
      expect(screen.getByText(/Review decision 'approved' recorded by Ahmad Reviewer/i)).toBeInTheDocument();
    });
  });
});
