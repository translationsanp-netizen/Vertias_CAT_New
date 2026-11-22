import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as apiClient from "../api/client";
import { clearStoredSession, setStoredSessionToken } from "../api/client";
import {
  DocumentQualityPanel,
  LinguisticQualityView,
  SegmentQualityFindingsPanel,
  agreementLabel,
  canConfigureQuality,
  canReviewQuality,
  defectTotal,
  evaluationStateBadgeClass,
  evaluationStateLabel,
  mayAdjudicate,
  normalisationLabel,
  outcomeBadgeClass,
  scoreLabel,
  thresholdVerdict,
} from "../components/LinguisticQualityViews";
import {
  SegmentGrid,
  linguisticQualityBadgeClass,
  linguisticQualityBadgeText,
  linguisticQualityTitle,
} from "../components/SegmentGrid";
import { RightDock } from "../components/RightDock";
import { RouterProvider } from "../router";
import type {
  QualityAnalyticsResponse,
  QualityCalibrationExerciseDto,
  QualityEvaluationDto,
  QualityFrameworkDto,
  QualityScoringProfileDto,
  QualitySegmentFindingsResponse,
  SegmentDto,
} from "../types/cat";

const originalFetch = globalThis.fetch;

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

/** The dock loads its QA/delivery panels on mount; stub them so the MQM tab test is not noise. */
function stubDockLoaders() {
  vi.spyOn(apiClient.api, "getDocumentQa").mockResolvedValue({
    document_id: "doc-1",
    total_open_errors: 0,
    total_open_warnings: 0,
    export_ready: true,
    findings: [],
  } as never);
  vi.spyOn(apiClient.api, "listDocumentDeliveries").mockResolvedValue({ items: [] } as never);
  vi.spyOn(apiClient.api, "listDocumentReviewDecisions").mockResolvedValue({
    document_id: "doc-1",
    items: [],
  } as never);
}

/* ── Fixtures ─────────────────────────────────────────────────────────────── */

const framework: QualityFrameworkDto = {
  id: "fw-1",
  framework_key: "tmu-mqm",
  name: "TMU MQM core",
  description: "",
  state: "active",
  created_at: "2026-10-01T00:00:00+00:00",
  updated_at: "2026-10-01T00:00:00+00:00",
  published_version: {
    id: "fwv-1",
    framework_id: "fw-1",
    version_number: 2,
    status: "published",
    definition: { categories: [] },
    definition_sha256: "a".repeat(64),
    category_count: 7,
    version_note: "",
    published_at: "2026-10-01T00:00:00+00:00",
    created_at: "2026-10-01T00:00:00+00:00",
  },
  versions: [],
};

const profile: QualityScoringProfileDto = {
  id: "prof-1",
  profile_key: "default",
  name: "Default MQM profile",
  description: "",
  state: "active",
  created_at: "2026-10-01T00:00:00+00:00",
  updated_at: "2026-10-01T00:00:00+00:00",
  published_version: {
    id: "profv-1",
    profile_id: "prof-1",
    framework_version_id: "fwv-1",
    version_number: 1,
    status: "published",
    normalisation: "per_1000_words",
    weights: { accuracy: { critical: 25, major: 5, minor: 1, neutral: 0 } },
    definition: {},
    definition_sha256: "b".repeat(64),
    fail_above_milli: 10_000,
    fail_above: 10,
    critical_limit: 0,
    major_limit: 2,
    version_note: "",
    published_at: "2026-10-01T00:00:00+00:00",
    created_at: "2026-10-01T00:00:00+00:00",
  },
  versions: [],
};

const evaluation: QualityEvaluationDto = {
  id: "eval-1",
  project_id: "proj-1",
  document_id: "doc-1",
  reviewer_id: "user-reviewer",
  reviewer_name: "Fatima Rahimi",
  framework_version_id: "fwv-1",
  framework_version_number: 2,
  framework_sha256: "a".repeat(64),
  scoring_profile_version_id: "profv-1",
  scoring_profile_version_number: 1,
  profile_sha256: "b".repeat(64),
  evaluation_unit: "document",
  segments_evaluated: 25,
  words_evaluated: 25,
  state: "submitted",
  final: false,
  version: 4,
  counts: { accuracy: { critical: 1, major: 0, minor: 1, neutral: 0 } },
  weighted_points: 26,
  normalised_score_milli: 1_040_000,
  normalised_score: 1040,
  threshold_milli: 10_000,
  threshold: 10,
  outcome: "fail",
  severity_totals: { critical: 1, major: 0, minor: 1, neutral: 0 },
  calculation: {},
  submitted_at: "2026-10-02T00:00:00+00:00",
  locked_at: null,
  locked_by_id: null,
  reopen_count: 0,
  reopened_at: null,
  reopened_by_id: null,
  reopen_reason: "",
  created_at: "2026-10-01T00:00:00+00:00",
  updated_at: "2026-10-02T00:00:00+00:00",
  permissions: { can_edit: false, can_submit: false, can_lock: true, can_reopen: false },
  findings: [],
};

const analytics: QualityAnalyticsResponse = {
  level: "project",
  generated_at: "2026-10-27T10:00:00+00:00",
  summary: {
    evaluations: 3,
    locked_evaluations: 1,
    passing_evaluations: 1,
    failing_evaluations: 2,
    threshold_breaches: 2,
    average_normalised_score_milli: 12_500,
    average_normalised_score: 12.5,
    severity_totals: { critical: 2, major: 3, minor: 4, neutral: 1 },
    scoped_projects: 1,
  },
  categories: {
    items: [
      {
        category: "accuracy",
        severities: { critical: 2, major: 1, minor: 0, neutral: 0 },
        defects: 3,
      },
      {
        category: "style",
        severities: { critical: 0, major: 0, minor: 4, neutral: 1 },
        defects: 4,
      },
    ],
    dominant: [],
  },
  trends: {
    bucket: "month",
    items: [
      {
        bucket: "2026-10",
        evaluations: 3,
        average_normalised_score_milli: 12_500,
        average_normalised_score: 12.5,
        threshold_breaches: 2,
      },
    ],
  },
  improvement: {
    items: [
      {
        document_id: "doc-1",
        evaluations: 2,
        comparable: true,
        first_score_milli: 20_000,
        last_score_milli: 12_000,
        delta_milli: -8_000,
        improved: true,
      },
      {
        document_id: "doc-2",
        evaluations: 1,
        comparable: false,
        first_score_milli: 5_000,
        last_score_milli: 5_000,
        delta_milli: null,
        improved: null,
      },
    ],
  },
  role_visible_identities: true,
  projects: [],
};

const calibration: QualityCalibrationExerciseDto = {
  id: "cal-1",
  project_id: "proj-1",
  document_id: "doc-1",
  name: "Round 1 — finance annex",
  instructions: "",
  state: "open",
  framework_version_id: "fwv-1",
  scoring_profile_version_id: "profv-1",
  reference_evaluation_id: null,
  participant_ids: ["user-reviewer"],
  closed_at: null,
  created_at: "2026-10-05T00:00:00+00:00",
  submissions: [
    {
      id: "sub-1",
      reviewer_id: "user-reviewer",
      reviewer_name: "Fatima Rahimi",
      evaluation_id: "eval-1",
      exact_agreement_milli: 750,
      adjacent_agreement_milli: 900,
      kappa_milli: null,
      unavailable_reason: "insufficient_observations",
      agreement: {},
      created_at: "2026-10-06T00:00:00+00:00",
    },
  ],
};

const segmentFindings: QualitySegmentFindingsResponse = {
  segment_id: "seg-1",
  ordinal: 2,
  source_text: "The Supplier shall indemnify the Authority.",
  target_text: "تامین‌کننده باید به مقام补偿",
  revision_no: 3,
  items: [
    {
      id: "finding-1",
      evaluation_id: "eval-1",
      document_id: "doc-1",
      segment_id: "seg-1",
      segment_ordinal: 2,
      revision_no: 3,
      category: "accuracy",
      subcategory: "mistranslation",
      severity: "critical",
      explanation: "The obligation is reversed: the Authority is indemnified, not the Supplier.",
      evidence_source_text: "The Supplier shall indemnify the Authority.",
      evidence_target_text: "تامین‌کننده باید به مقام补偿",
      resolution: "open",
      resolution_note: "",
      resolved_at: null,
      resolved_by_id: null,
      reviewer_id: "user-reviewer",
      created_at: "2026-10-02T00:00:00+00:00",
      updated_at: "2026-10-02T00:00:00+00:00",
      internal_note: "Escalated to the project manager.",
      reviewer_name: "Fatima Rahimi",
      evaluation_state: "submitted",
    },
  ],
  evidence: [],
  quality: {
    segments: { "seg-1": { open_findings: 1, critical: 1, major: 0, minor: 0, neutral: 0, max_severity: "critical" } },
    document: {
      evaluation_count: 1,
      states: { submitted: 1 },
      has_final: false,
      final_outcome: null,
      final_score: null,
      final_threshold: null,
      latest_state: "submitted",
      latest_outcome: "fail",
      latest_score: 1040,
      latest_threshold: 10,
      disagreement_possible: false,
    },
  },
};

function makeSegment(overrides: Partial<SegmentDto> = {}): SegmentDto {
  return {
    id: "seg-1",
    document_id: "doc-1",
    node_id: "node-1",
    ordinal: 1,
    story_type: "body",
    context_path: "Body / Clause 4",
    source_text: "The Supplier shall indemnify the Authority.",
    source_plain: "The Supplier shall indemnify the Authority.",
    target_text: "تامین‌کننده باید به مقام补偿",
    target_plain: "تامین‌کننده باید به مقام补偿",
    status: "translated",
    word_count: 7,
    char_count: 40,
    current_revision_no: 3,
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

beforeEach(() => {
  requestedUrls.length = 0;
  clearStoredSession();
  setStoredSessionToken("test-session-token", null);
  window.history.pushState({}, "", "/quality");
});

afterEach(() => {
  cleanup();
  globalThis.fetch = originalFetch;
  vi.restoreAllMocks();
});

/* ── Presentation helpers ─────────────────────────────────────────────────── */

describe("Phase 21 MQM presentation helpers", () => {
  it("describes a score as a penalty against a ceiling, never as a quality percentage", () => {
    expect(scoreLabel(null, 10_000)).toBe("Not scored yet");
    expect(scoreLabel(1_040_000, 10_000)).toBe("1040.000 / threshold 10.000");
    expect(scoreLabel(1_040_000, null)).toBe("1040.000");
    // Equal passes: the engine fails only when the score exceeds the threshold.
    expect(thresholdVerdict(10_000, 10_000)).toMatch(/Equal|equal/);
    expect(thresholdVerdict(10_000, 10_000)).toMatch(/passes/);
    expect(thresholdVerdict(1_040_000, 10_000)).toMatch(/Over the ceiling by 1030.000/);
    expect(thresholdVerdict(1_000, 10_000)).toMatch(/Under the ceiling by 9.000/);
    expect(thresholdVerdict(null, 10_000)).toBe("No threshold to compare");
  });

  it("never lets an unevaluated segment read as 'zero defects'", () => {
    expect(linguisticQualityBadgeText(undefined)).toBeNull();
    expect(
      linguisticQualityBadgeText({ open_findings: 0, critical: 0, major: 0, minor: 0, neutral: 0, max_severity: null })
    ).toBeNull();
    expect(
      linguisticQualityBadgeText({ open_findings: 2, critical: 1, major: 1, minor: 0, neutral: 0, max_severity: "critical" })
    ).toBe("MQM 2");
    expect(
      linguisticQualityBadgeClass({ open_findings: 1, critical: 1, major: 0, minor: 0, neutral: 0, max_severity: "critical" })
    ).toContain("mqm-critical");
    // Human badges never reuse the filled deterministic-QA classes.
    const classes = (
      ["critical", "major", "minor", "neutral"] as const
    ).map((severity) =>
      linguisticQualityBadgeClass({
        open_findings: 1,
        critical: severity === "critical" ? 1 : 0,
        major: severity === "major" ? 1 : 0,
        minor: severity === "minor" ? 1 : 0,
        neutral: severity === "neutral" ? 1 : 0,
        max_severity: severity,
      })
    );
    for (const cls of classes) {
      expect(cls).toContain("mqm-badge");
      expect(cls).not.toContain("badge-danger");
      expect(cls).not.toContain("badge-warning");
    }
    expect(
      linguisticQualityTitle({ open_findings: 3, critical: 1, major: 1, minor: 1, neutral: 0, max_severity: "critical" })
    ).toBe("Human MQM findings — 1 critical, 1 major, 1 minor. Click to open the finding panel.");
    expect(linguisticQualityTitle(undefined)).toBe("No human linguistic-quality findings");
  });

  it("reports agreement honestly and never fabricates a κ", () => {
    expect(agreementLabel(null, "insufficient_observations")).toBe(
      "Not computable — insufficient observations"
    );
    expect(agreementLabel(null, "")).toBe("Not computable from the submissions recorded");
    expect(agreementLabel(875, "")).toBe("0.875");
  });

  it("always states the normalisation a score is expressed in", () => {
    expect(normalisationLabel("per_1000_words")).toBe("Penalty points per 1 000 words");
    expect(normalisationLabel("per_segment")).toBe("Penalty points per segment");
    expect(normalisationLabel("raw")).toBe("Raw penalty points (not normalised)");
    expect(normalisationLabel(undefined)).toBe("Normalisation not declared");
    expect(normalisationLabel("something_new")).toBe("something_new");
  });

  it("labels states and outcomes without overstating them", () => {
    expect(evaluationStateLabel("draft")).toBe("Draft (not submitted)");
    expect(evaluationStateLabel("superseded")).toBe("Superseded evidence");
    expect(evaluationStateBadgeClass("locked")).toBe("badge badge-navy");
    expect(evaluationStateBadgeClass("submitted")).toBe("badge badge-blue");
    expect(evaluationStateBadgeClass("draft")).toBe("badge badge-warning");
    expect(outcomeBadgeClass("pass")).toBe("badge badge-success");
    expect(outcomeBadgeClass("fail")).toBe("badge badge-danger");
    expect(outcomeBadgeClass("pending")).toBe("badge badge-warning");
  });

  it("separates configuration rights from review rights", () => {
    expect(canConfigureQuality("admin")).toBe(true);
    expect(canConfigureQuality("pm")).toBe(true);
    expect(canConfigureQuality("reviewer")).toBe(false);
    expect(canConfigureQuality("translator")).toBe(false);
    expect(canReviewQuality("reviewer")).toBe(true);
    expect(canReviewQuality("translator")).toBe(false);
    expect(mayAdjudicate("reviewer")).toBe(false);
    expect(mayAdjudicate("pm")).toBe(true);
    // Neutrals are observations, not defects.
    expect(defectTotal({ category: "style", severities: { critical: 0, major: 1, minor: 2, neutral: 9 }, defects: 3 })).toBe(3);
  });
});

/* ── SegmentGrid badge ────────────────────────────────────────────────────── */

describe("Phase 21 CAT editor MQM badge", () => {
  function renderGrid(overrides: Partial<SegmentDto> = {}, onInspectQualityFindings = vi.fn()) {
    const segments = [makeSegment(overrides)];
    render(
      <SegmentGrid
        segments={segments}
        activeSegmentId={null}
        draftText=""
        saveState="saved"
        sourceLocale="en-US"
        targetLocale="fa-AF"
        sourceRtl={false}
        targetRtl={true}
        currentRole="reviewer"
        onSelectSegment={vi.fn()}
        onChangeDraft={vi.fn()}
        onInsertAtCursor={vi.fn()}
        onConfirmAndNext={vi.fn()}
        onSaveDraft={vi.fn()}
        onCopySourceToTarget={vi.fn()}
        onInsertMissingTags={vi.fn()}
        onReviewerAction={vi.fn()}
        onInspectQualityFindings={onInspectQualityFindings}
        textareaRef={{ current: null }}
      />
    );
    return { onInspectQualityFindings };
  }

  it("renders a distinct MQM badge beside — not instead of — the deterministic QA badge", () => {
    renderGrid({
      qa_warning_count: 2,
      linguistic_quality: {
        open_findings: 1,
        critical: 0,
        major: 1,
        minor: 0,
        neutral: 0,
        max_severity: "major",
      },
    });
    const mqm = screen.getByTestId("seg-mqm-badge-1");
    expect(mqm).toHaveTextContent("MQM 1");
    expect(mqm.className).toContain("mqm-major");
    expect(mqm.title).toMatch(/Human MQM findings/);
    // The machine warning is still rendered separately.
    expect(screen.getByText("2 warn")).toBeInTheDocument();
  });

  it("shows no badge when nothing has been evaluated", () => {
    renderGrid();
    expect(screen.queryByTestId("seg-mqm-badge-1")).not.toBeInTheDocument();
  });

  it("opens the finding panel when clicked, without selecting the segment row", async () => {
    const user = userEvent.setup();
    const { onInspectQualityFindings } = renderGrid({
      linguistic_quality: {
        open_findings: 1,
        critical: 1,
        major: 0,
        minor: 0,
        neutral: 0,
        max_severity: "critical",
      },
    });
    await user.click(screen.getByTestId("seg-mqm-badge-1"));
    expect(onInspectQualityFindings).toHaveBeenCalledTimes(1);
    expect(onInspectQualityFindings.mock.calls[0][0].id).toBe("seg-1");
  });
});

/* ── Segment finding panel ────────────────────────────────────────────────── */

describe("Phase 21 segment finding panel", () => {
  it("shows the preserved evidence, the resolution state and the internal note for internal roles", () => {
    render(<SegmentQualityFindingsPanel segmentId="seg-1" findings={segmentFindings} />);
    const panel = screen.getByTestId("segment-quality-findings");
    expect(within(panel).getByText(/Segment #2/)).toBeInTheDocument();
    expect(within(panel).getByText("critical")).toBeInTheDocument();
    expect(within(panel).getByText(/The obligation is reversed/)).toBeInTheDocument();
    expect(within(panel).getByText(/Source evidence/)).toBeInTheDocument();
    expect(screen.getByTestId("segment-quality-internal-note-finding-1")).toHaveTextContent(
      /never shared with a client/
    );
  });

  it("never claims a segment is certified clean when no finding exists", () => {
    render(
      <SegmentQualityFindingsPanel
        segmentId="seg-9"
        findings={{ ...segmentFindings, segment_id: "seg-9", items: [], evidence: [] }}
      />
    );
    expect(screen.getByText(/it is not a certification/)).toBeInTheDocument();
  });

  it("surfaces a load failure instead of an empty panel", () => {
    render(
      <SegmentQualityFindingsPanel segmentId="seg-1" findings={null} error="Document not found." />
    );
    expect(screen.getByTestId("segment-quality-error")).toHaveTextContent("Document not found.");
  });
});

/* ── RightDock MQM tab ────────────────────────────────────────────────────── */

describe("Phase 21 editor dock", () => {
  beforeEach(() => {
    stubDockLoaders();
  });

  it("offers MQM as its own tab, separate from QA & Export", async () => {
    const user = userEvent.setup();
    const onChangeTab = vi.fn();
    render(
      <RightDock
        activeTab="qa_export"
        onChangeTab={onChangeTab}
        activeSegment={makeSegment()}
        assistance={null}
        primaryTmId={null}
        documentId="doc-1"
        currentRole="reviewer"
        onApplyTmTranslation={vi.fn()}
        onApplyMtSuggestion={vi.fn()}
        onInsertTermText={vi.fn()}
        onJumpToSegmentId={vi.fn()}
        onDocumentMutated={async () => undefined}
        concordanceInputRef={{ current: null }}
        qualityPanel={<div data-testid="stub-quality-panel">human findings</div>}
      />
    );
    const tabs = screen.getAllByRole("tab");
    const labels = tabs.map((tab) => tab.textContent ?? "");
    expect(labels.some((label) => label.includes("MQM"))).toBe(true);
    expect(labels.some((label) => label.includes("QA & Export"))).toBe(true);
    const mqmTab = tabs.find((tab) => (tab.textContent ?? "").includes("MQM"))!;
    await user.click(mqmTab);
    expect(onChangeTab).toHaveBeenCalledWith("quality");
  });

  it("renders the supplied quality panel inside the MQM tab", () => {
    render(
      <RightDock
        activeTab="quality"
        onChangeTab={vi.fn()}
        activeSegment={makeSegment()}
        assistance={null}
        primaryTmId={null}
        documentId="doc-1"
        currentRole="reviewer"
        onApplyTmTranslation={vi.fn()}
        onApplyMtSuggestion={vi.fn()}
        onInsertTermText={vi.fn()}
        onJumpToSegmentId={vi.fn()}
        onDocumentMutated={async () => undefined}
        concordanceInputRef={{ current: null }}
        qualityPanel={<div data-testid="stub-quality-panel">human findings</div>}
      />
    );
    expect(screen.getByTestId("cat-dock-quality")).toBeInTheDocument();
    expect(screen.getByTestId("stub-quality-panel")).toBeInTheDocument();
  });
});

/* ── Document panel ───────────────────────────────────────────────────────── */

describe("Phase 21 document quality panel", () => {
  it("says so plainly when a document has no human evaluation", async () => {
    globalThis.fetch = vi.fn(async () =>
      jsonResponse({ items: [], total: 0, offset: 0, limit: 25 })
    ) as unknown as typeof fetch;
    render(
      <RouterProvider>
        <DocumentQualityPanel documentId="doc-1" currentRole="reviewer" />
      </RouterProvider>
    );
    await waitFor(() =>
      expect(screen.getByText(/no human quality evaluation/i)).toBeInTheDocument()
    );
    expect(screen.getByText(/nothing is inferred from the deterministic QA result/i)).toBeInTheDocument();
  });

  it("renders evaluations with their penalty, threshold and outcome", async () => {
    globalThis.fetch = vi.fn(async () =>
      jsonResponse({ items: [evaluation], total: 1, offset: 0, limit: 25 })
    ) as unknown as typeof fetch;
    render(
      <RouterProvider>
        <DocumentQualityPanel documentId="doc-1" currentRole="pm" />
      </RouterProvider>
    );
    await waitFor(() =>
      expect(screen.getByTestId("quality-evaluation-row-eval-1")).toBeInTheDocument()
    );
    const row = screen.getByTestId("quality-evaluation-row-eval-1");
    expect(within(row).getByText("Fatima Rahimi")).toBeInTheDocument();
    expect(within(row).getByText("Submitted")).toBeInTheDocument();
    expect(within(row).getByText("1040.000 / threshold 10.000")).toBeInTheDocument();
    expect(within(row).getByText("fail")).toBeInTheDocument();
  });
});

/* ── The console ──────────────────────────────────────────────────────────── */

const requestedUrls: string[] = [];

function mockQualityApi(roleVisibleIdentities = true) {
  return vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input);
    requestedUrls.push(url);
    if (url.endsWith("/api/v1/quality/frameworks")) {
      return jsonResponse({ items: [framework], severities: ["critical", "major", "minor", "neutral"], base_categories: [] });
    }
    if (url.endsWith("/api/v1/quality/scoring-profiles")) {
      return jsonResponse({
        items: [profile],
        normalisations: ["per_1000_words"],
        weight_defaults: { critical: 25, major: 5, minor: 1, neutral: 0 },
      });
    }
    if (url.includes("/api/v1/quality/analytics")) {
      return jsonResponse({ ...analytics, role_visible_identities: roleVisibleIdentities });
    }
    if (url.endsWith("/api/v1/quality/calibration-exercises")) {
      return jsonResponse({ items: [calibration] });
    }
    return jsonResponse({});
  }) as unknown as typeof fetch;
}

describe("Phase 21 linguistic quality console", () => {
  it("renders frameworks, profiles and analytics with the normalisation stated", async () => {
    globalThis.fetch = mockQualityApi();
    render(
      <RouterProvider>
        <LinguisticQualityView currentRole="pm" />
      </RouterProvider>
    );
    await waitFor(() => expect(screen.getByTestId("quality-frameworks")).toBeInTheDocument());

    const frameworkRow = screen.getByTestId("quality-framework-tmu-mqm");
    expect(within(frameworkRow).getByText("TMU MQM core")).toBeInTheDocument();
    expect(within(frameworkRow).getByText("v2 published")).toBeInTheDocument();

    const profileRow = screen.getByTestId("quality-profile-default");
    expect(within(profileRow).getByText("Penalty points per 1 000 words")).toBeInTheDocument();
    expect(within(profileRow).getByText("10.000")).toBeInTheDocument();

    const analyticsPanel = screen.getByTestId("quality-analytics");
    expect(within(analyticsPanel).getAllByText("12.500").length).toBeGreaterThan(0);
    expect(within(analyticsPanel).getByText("lower is better")).toBeInTheDocument();

    const categories = screen.getByTestId("quality-categories");
    expect(within(categories).getByText("accuracy")).toBeInTheDocument();
    // "not comparable" is stated instead of a fabricated delta of zero.
    const improvement = screen.getByTestId("quality-improvement");
    expect(within(improvement).getByText(/not comparable \(one evaluation\)/)).toBeInTheDocument();
    // A falling penalty is an improvement, and the label says so.
    expect(within(improvement).getByText("-8.000")).toBeInTheDocument();
  });

  it("reports calibration agreement only where it was computable", async () => {
    globalThis.fetch = mockQualityApi();
    render(
      <RouterProvider>
        <LinguisticQualityView currentRole="admin" />
      </RouterProvider>
    );
    await waitFor(() => expect(screen.getByTestId("quality-calibration")).toBeInTheDocument());
    expect(
      within(screen.getByTestId("quality-calibration")).getByText(
        "Not computable — insufficient observations"
      )
    ).toBeInTheDocument();
  });

  it("keeps calibration participant names hidden from non-managers and states the QA separation", async () => {
    globalThis.fetch = mockQualityApi(false);
    render(
      <RouterProvider>
        <LinguisticQualityView currentRole="translator" />
      </RouterProvider>
    );
    await waitFor(() => expect(screen.getByTestId("quality-calibration")).toBeInTheDocument());
    // Identities are a manager-only detail: a reviewer/translator sees anonymised rows.
    const panel = screen.getByTestId("quality-calibration");
    expect(within(panel).getByText("Anonymised reviewer")).toBeInTheDocument();
    expect(within(panel).queryByText("Fatima Rahimi")).not.toBeInTheDocument();
    expect(screen.getByTestId("quality-scope-note")).toHaveTextContent(
      /never clears a blocking QA error/
    );
  });

  it("never calls the quality API for a client account", async () => {
    globalThis.fetch = mockQualityApi();
    render(
      <RouterProvider>
        <LinguisticQualityView currentRole="client" />
      </RouterProvider>
    );
    await waitFor(() => expect(screen.getByTestId("quality-frameworks")).toBeInTheDocument());
    expect(requestedUrls.some((url) => url.includes("calibration-exercises"))).toBe(false);
  });

  it("offers calibration to a reviewer, reading it from the namespaced endpoint", async () => {
    globalThis.fetch = mockQualityApi();
    render(
      <RouterProvider>
        <LinguisticQualityView currentRole="reviewer" />
      </RouterProvider>
    );
    await waitFor(() => expect(screen.getByTestId("quality-calibration")).toBeInTheDocument());
    expect(requestedUrls.filter((url) => url.includes("calibration-exercises"))).toHaveLength(1);
  });

  it("surfaces a refused analytics call instead of rendering zeros", async () => {
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("/api/v1/quality/analytics")) {
        return jsonResponse(
          { error_code: "AUTHORIZATION_DENIED", message: "Role 'client' cannot read quality data." },
          403
        );
      }
      return jsonResponse({ items: [] });
    }) as unknown as typeof fetch;
    render(
      <RouterProvider>
        <LinguisticQualityView currentRole="reviewer" />
      </RouterProvider>
    );
    await waitFor(() => expect(screen.getByTestId("quality-error")).toBeInTheDocument());
    expect(screen.getByTestId("quality-error")).toHaveTextContent(
      "Role 'client' cannot read quality data."
    );
  });
});

/* ── Editor integration: a real API payload lands on the right row ─────────── */

describe("Phase 21 editor integration with the real segment API payload", () => {
  /**
   * These tests do not hand a component a convenient object. They capture the exact JSON body
   * `GET /api/v1/documents/{id}/segments` returns (the shape asserted by the backend integration tests,
   * including the zeroed object on every unevaluated segment) and feed it through `api.querySegments`, so
   * the association the user sees — badge on *this* row, nothing on the others — is proved end to end at
   * the browser boundary.
   */
  const apiPayload = {
    document_id: "doc-1",
    total_in_document: 4,
    total_matching: 4,
    matched_count: 4,
    status_counts: { translated: 4 },
    pending_tracked_changes_total: 0,
    tracked_changes_total: 0,
    offset: 0,
    limit: 1500,
    items: [
      makeSegment({ id: "seg-1", ordinal: 1 }),
      // The one segment a reviewer actually recorded a finding against.
      makeSegment({
        id: "seg-2",
        ordinal: 2,
        has_blocking_qa: true,
        linguistic_quality: {
          open_findings: 2,
          critical: 1,
          major: 1,
          minor: 0,
          neutral: 0,
          max_severity: "critical",
        },
      }),
      // A segment whose only findings were settled (resolved/accepted/rejected): evidence, not work.
      makeSegment({ id: "seg-3", ordinal: 3 }),
      // A segment with ordinary deterministic warnings and no human finding at all.
      makeSegment({ id: "seg-4", ordinal: 4, qa_warning_count: 3 }),
    ],
  };

  function renderFromApiPayload(items: SegmentDto[] = apiPayload.items) {
    const onInspect = vi.fn();
    render(
      <SegmentGrid
        segments={items}
        activeSegmentId={null}
        draftText=""
        saveState="saved"
        sourceLocale="en-US"
        targetLocale="fa-AF"
        sourceRtl={false}
        targetRtl={true}
        currentRole="reviewer"
        onSelectSegment={vi.fn()}
        onChangeDraft={vi.fn()}
        onInsertAtCursor={vi.fn()}
        onConfirmAndNext={vi.fn()}
        onSaveDraft={vi.fn()}
        onCopySourceToTarget={vi.fn()}
        onInsertMissingTags={vi.fn()}
        onReviewerAction={vi.fn()}
        onInspectQualityFindings={onInspect}
        textareaRef={{ current: null }}
      />
    );
    return onInspect;
  }

  it("serves the API payload through the client and badges only the segment that has findings", async () => {
    requestedUrls.length = 0;
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
      requestedUrls.push(String(input));
      return jsonResponse(apiPayload);
    }) as unknown as typeof fetch;

    const response = await apiClient.api.querySegments("doc-1", { limit: 1500 });
    expect(requestedUrls[0]).toContain("/api/v1/documents/doc-1/segments");
    // The client preserves the server's per-segment quality object untouched.
    expect(response.items[1].linguistic_quality?.open_findings).toBe(2);

    cleanup();
    renderFromApiPayload(response.items);

    // Exactly one MQM badge exists, and it is on ordinal 2.
    expect(screen.getByTestId("seg-mqm-badge-2")).toHaveTextContent("MQM 2");
    expect(screen.getByTestId("seg-mqm-badge-2").className).toContain("mqm-critical");
    for (const ordinal of [1, 3, 4]) {
      expect(screen.queryByTestId(`seg-mqm-badge-${ordinal}`)).not.toBeInTheDocument();
    }

    // The machine signal on the same row is a different element with a different class family.
    const mqm = screen.getByTestId("seg-mqm-badge-2");
    expect(mqm.className).not.toContain("badge-danger");
    expect(mqm.className).not.toContain("badge-warning");
    expect(screen.getByText("QA Error").className).toContain("badge-danger");
    // The unrelated warning-only row keeps its own machine badge and gains no human one.
    expect(screen.getByText("3 warn").className).toContain("badge-warning");
    expect(screen.queryByTestId("seg-mqm-badge-4")).not.toBeInTheDocument();

    // The tooltip counts the same numbers the server sent, per severity.
    expect(mqm.title).toBe("Human MQM findings — 1 critical, 1 major. Click to open the finding panel.");
  });

  it("opens the panel for the segment the badge belongs to, not the row above it", async () => {
    const user = userEvent.setup();
    const onInspect = renderFromApiPayload();
    await user.click(screen.getByTestId("seg-mqm-badge-2"));
    expect(onInspect).toHaveBeenCalledTimes(1);
    expect(onInspect.mock.calls[0][0].id).toBe("seg-2");
    expect(onInspect.mock.calls[0][0].ordinal).toBe(2);
  });

  it("renders no badge at all when the API returns only zeroed quality objects", () => {
    renderFromApiPayload(
      apiPayload.items.map((item) => ({
        ...item,
        linguistic_quality: {
          open_findings: 0,
          critical: 0,
          major: 0,
          minor: 0,
          neutral: 0,
          max_severity: null,
        },
      }))
    );
    for (const ordinal of [1, 2, 3, 4]) {
      expect(screen.queryByTestId(`seg-mqm-badge-${ordinal}`)).not.toBeInTheDocument();
    }
    expect(screen.getByText("QA Error")).toBeInTheDocument();
    expect(screen.getByText("3 warn")).toBeInTheDocument();
  });

  it("labels a settled finding as settled and never as outstanding in the panel", () => {
    const settled: QualitySegmentFindingsResponse = {
      ...segmentFindings,
      items: [{ ...segmentFindings.items[0], resolution: "resolved" }],
      quality: {
        ...segmentFindings.quality,
        segments: {
          "seg-1": { open_findings: 0, critical: 0, major: 0, minor: 0, neutral: 0, max_severity: null },
        },
      },
    };
    render(<SegmentQualityFindingsPanel segmentId="seg-1" findings={settled} />);
    const badge = screen.getByTestId("segment-quality-resolution-finding-1");
    expect(badge).toHaveTextContent("resolved");
    expect(badge.className).toContain("mqm-settled");
    expect(badge.title).toMatch(/Settled/);
    // The row is still shown: a resolved finding is evidence, so it is not hidden.
    expect(screen.getByTestId("segment-quality-finding-finding-1")).toBeInTheDocument();
  });

  it("distinguishes 'nothing was recorded' from 'everything was settled'", () => {
    const neverRecorded: QualitySegmentFindingsResponse = {
      ...segmentFindings,
      items: [],
      evidence: [],
    };
    render(<SegmentQualityFindingsPanel segmentId="seg-1" findings={neverRecorded} />);
    expect(screen.getByText(/No open human finding on this segment\. That means no reviewer recorded one/)).toBeInTheDocument();
    cleanup();

    const allSettled: QualitySegmentFindingsResponse = {
      ...segmentFindings,
      segment_id: "seg-1",
      items: [],
      evidence: [
        {
          ...segmentFindings.items[0],
          id: "evidence-1",
          evaluation_state: "superseded",
        },
      ],
    };
    render(<SegmentQualityFindingsPanel segmentId="seg-1" findings={allSettled} />);
    expect(
      screen.getByText(/1 finding\(s\) were recorded and are retained below as evidence/)
    ).toBeInTheDocument();
    expect(screen.queryByText(/That means no reviewer recorded one/)).not.toBeInTheDocument();
    expect(screen.getByTestId("segment-quality-evidence")).toBeInTheDocument();
  });
});
