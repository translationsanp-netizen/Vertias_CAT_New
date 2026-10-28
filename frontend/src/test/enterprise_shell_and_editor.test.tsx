import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { SegmentGrid } from "../components/SegmentGrid";
import { matchPath } from "../router";
import type { SegmentDto } from "../types/cat";

describe("Enterprise Router & Tabular CAT Editor Component Contracts", () => {
  it("matches all canonical enterprise deep-link routes accurately", () => {
    expect(matchPath("/projects/:projectId", "/projects/proj-123")).toEqual({
      projectId: "proj-123",
    });
    expect(
      matchPath(
        "/projects/:projectId/documents/:documentId/editor",
        "/projects/p1/documents/d99/editor"
      )
    ).toEqual({
      projectId: "p1",
      documentId: "d99",
    });
    expect(
      matchPath(
        "/projects/:projectId/documents/:documentId/preview",
        "/projects/p1/documents/d99/preview"
      )
    ).toEqual({
      projectId: "p1",
      documentId: "d99",
    });
    expect(matchPath("/projects/:projectId", "/projects/p1/extra")).toBeNull();
  });

  it("renders dense tabular CAT grid with canonical ordinals, atomic tag pills, RTL support, and zero emoji", async () => {
    const user = userEvent.setup();
    const onInsertAtCursor = vi.fn();
    const segments: SegmentDto[] = [
      {
        id: "seg-10",
        document_id: "doc-1",
        node_id: "node-1",
        ordinal: 10,
        story_type: "body",
        context_path: "Table 1 / Row 2 / Cell 1",
        source_text: "Pay <g1>{AMOUNT}</g1> within <ph1/> days.",
        source_plain: "Pay {AMOUNT} within {DAYS} days.",
        target_text: "",
        target_plain: "",
        status: "untranslated",
        word_count: 5,
        char_count: 32,
        current_revision_no: 0,
        has_blocking_qa: false,
        qa_warning_count: 0,
        is_repetition: true,
        open_comments_count: 2,
        inline_tags: [
          {
            tag_id: "g1",
            tag_type: "open",
            pair_id: "g1",
            display_label: "bold",
            raw_placeholder: null,
          },
          {
            tag_id: "g1",
            tag_type: "close",
            pair_id: "g1",
            display_label: "/bold",
            raw_placeholder: null,
          },
          {
            tag_id: "ph1",
            tag_type: "placeholder",
            pair_id: null,
            display_label: "{DAYS}",
            raw_placeholder: "{DAYS}",
          },
        ],
        qa_findings: [],
        lease_holder_id: null,
        lease_expires_at: null,
        updated_at: null,
      },
    ];

    const textareaRef = { current: null as HTMLTextAreaElement | null };

    const { container } = render(
      <SegmentGrid
        segments={segments}
        activeSegmentId="seg-10"
        draftText="مبلغ را پرداخت نمایید"
        saveState="dirty"
        sourceLocale="en-US"
        targetLocale="fa-AF"
        sourceRtl={false}
        targetRtl={true}
        currentRole="reviewer"
        onSelectSegment={vi.fn()}
        onChangeDraft={vi.fn()}
        onInsertAtCursor={onInsertAtCursor}
        onConfirmAndNext={vi.fn()}
        onSaveDraft={vi.fn()}
        onCopySourceToTarget={vi.fn()}
        onInsertMissingTags={vi.fn()}
        onReviewerAction={vi.fn()}
        textareaRef={textareaRef}
      />
    );

    // Preserves canonical #10 ordinal even when filtered to 1 item
    expect(screen.getByText("10")).toBeInTheDocument();

    // Target textarea enforces RTL
    const editor = screen.getByLabelText("Target segment 10");
    expect(editor.getAttribute("dir")).toBe("rtl");

    // Clicking atomic source tag chip inserts canonical tag token
    await user.click(screen.getByText("<g1>"));
    expect(onInsertAtCursor).toHaveBeenCalledWith("<g1>");

    // Missing tags helper shows exact count (3 missing tags)
    expect(
      screen.getByRole("button", { name: /Insert Missing Tags \(3\)/i })
    ).toBeInTheDocument();

    // Reviewer sees Approve & Lock actions
    expect(screen.getByRole("button", { name: /Approve/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Lock/i })).toBeInTheDocument();

    // Enforce zero emoji in professional interface markup
    const emojiRe = /[\p{Extended_Pictographic}]/u;
    expect(emojiRe.test(container.textContent || "")).toBe(false);
  });
});
