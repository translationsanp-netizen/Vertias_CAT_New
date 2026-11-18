import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { clearStoredSession, setStoredSessionToken } from "../api/client";
import {
  DeliveryEvidencePanel,
  describeEvidenceOverall,
  evidenceStatusBadgeClass,
  formatEvidenceStatusLabel,
} from "../components/DeliveryAndHandoverViews";
import type {
  DeliveryAttestationBlock,
  DeliveryEvidenceBlock,
  DeliveryEvidenceCheck,
  DeliveryEvidenceResponse,
  EvidenceStatus,
} from "../types/cat";

const originalFetch = globalThis.fetch;

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function check(
  id: string,
  status: EvidenceStatus,
  overrides: Partial<DeliveryEvidenceCheck> = {}
): DeliveryEvidenceCheck {
  return {
    id,
    category: overrides.category ?? "structure",
    label: overrides.label ?? id.replace(/_/g, " "),
    status,
    summary: overrides.summary ?? `Summary for ${id}`,
    recorded_in: overrides.recorded_in,
    observations: overrides.observations,
  };
}

function block(
  checks: DeliveryEvidenceCheck[],
  overrides: Partial<DeliveryEvidenceBlock> = {}
): DeliveryEvidenceBlock {
  const counts = {
    total: checks.length,
    passed: checks.filter((c) => c.status === "passed").length,
    failed: checks.filter((c) => c.status === "failed").length,
    warning: checks.filter((c) => c.status === "warning").length,
    skipped: checks.filter((c) => c.status === "skipped").length,
    unavailable: checks.filter((c) => c.status === "unavailable").length,
  };
  const status: EvidenceStatus = counts.failed
    ? "failed"
    : counts.warning
      ? "warning"
      : counts.passed
        ? "passed"
        : counts.skipped
          ? "skipped"
          : "unavailable";
  return {
    evidence_schema_version: "1.1",
    status: overrides.status ?? status,
    available: overrides.available ?? true,
    reason_code: overrides.reason_code ?? null,
    reason: overrides.reason ?? null,
    counts,
    categories: [],
    checks,
    characteristics: {},
    provenance: overrides.provenance ?? {
      source: "export_deliveries.validation_json",
      recorded_at: "2026-10-27T09:30:00+00:00",
      export_format: "docx",
    },
  };
}

function unsignedAttestation(): DeliveryAttestationBlock {
  return {
    available: false,
    signature_status: "unavailable",
    reason_code: "no_attestation",
    reason:
      "This delivery was issued before signed attestations were enabled, so there is no signature to check.",
    algorithm: "Ed25519",
    attestation_schema_version: "1.0",
    attestation_path: "delivery_attestation.json",
    download_url: null,
    public_key_url: null,
    verification_steps: [],
  };
}

function payload(
  evidence: DeliveryEvidenceBlock,
  overrides: Partial<DeliveryEvidenceResponse> = {}
): DeliveryEvidenceResponse {
  const documents = [
    {
      deliverable_id: "item-1",
      document_name: "charter.docx",
      deliverable_filename: "charter_fa-AF.docx",
      file_format: "docx",
      source_locale: "en-US",
      target_locale: "fa-AF",
      sha256: "a".repeat(64),
      size_bytes: 2048,
      approved_revision_no: 1,
      evidence,
    },
  ];
  return {
    delivery_ref: "DLV-2026-0014",
    revision_number: 1,
    title: "Phase 14 Handover",
    status: "delivered",
    project_name: "Dari Procurement Suite",
    source_locale: "en-US",
    target_locale: "fa-AF",
    delivered_at: "2026-10-27T10:00:00Z",
    acknowledged_at: null,
    manifest_schema_version: "1.1",
    evidence_schema_version: "1.1",
    overall_status: evidence.status,
    summary: {
      ...evidence.counts,
      evidence_schema_version: "1.1",
      overall_status: evidence.status,
      documents_total: 1,
      documents_with_evidence: evidence.available ? 1 : 0,
      documents_without_evidence: evidence.available ? 0 : 1,
    },
    package: {
      filename: "DLV-2026-0014_package.zip",
      sha256: "b".repeat(64),
      size_bytes: 4096,
      checks: [
        {
          id: "package_archive_verified",
          category: "package",
          label: "Handover archive integrity",
          status: "passed",
          summary: "Archive sealed with 1 verified deliverable(s).",
        },
      ],
    },
    documents,
    notes: [
      "Evidence summarises the verification the export pipeline performed and recorded for each deliverable. A check that was not recorded is reported as unavailable — never as passed.",
    ],
    attestation: unsignedAttestation(),
    read_only: true,
    ...overrides,
  };
}

function mockEvidence(response: DeliveryEvidenceResponse | null, status = 200) {
  const calls: string[] = [];
  globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
    calls.push(String(input));
    if (response === null) {
      return jsonResponse({ error_code: "AUTHORIZATION_DENIED", message: "denied" }, status);
    }
    return jsonResponse(response);
  }) as typeof fetch;
  return calls;
}

/**
 * Wait until the panel has finished loading.
 *
 * The panel element itself renders immediately (with its loading state and an `unavailable`
 * headline), so `findByTestId("delivery-evidence-panel")` resolves before the fetch settles.
 * Querying post-fetch nodes straight after that await is a race that only shows up on a slow
 * runner — it failed CI on PR #53 while passing locally. Wait for the invariant instead.
 */
async function waitForEvidenceLoaded() {
  await waitFor(() =>
    expect(screen.queryByText(/Loading verification evidence/i)).not.toBeInTheDocument()
  );
}

describe("Phase 14 — Delivery verification evidence UI", () => {
  beforeEach(() => {
    clearStoredSession();
    window.localStorage.clear();
    setStoredSessionToken("client-bearer-phase14");
  });

  afterEach(() => {
    cleanup();
    clearStoredSession();
    window.localStorage.clear();
    globalThis.fetch = originalFetch;
    vi.restoreAllMocks();
  });

  it("labels every evidence status without implying success for unrecorded or inapplicable checks", () => {
    expect(formatEvidenceStatusLabel("passed")).toBe("Verified");
    expect(formatEvidenceStatusLabel("failed")).toBe("Failed");
    expect(formatEvidenceStatusLabel("warning")).toBe("Advisory");
    expect(formatEvidenceStatusLabel("skipped")).toBe("Not applicable");
    expect(formatEvidenceStatusLabel("unavailable")).toBe("Not recorded");

    // Only a recorded pass may use the success badge.
    expect(evidenceStatusBadgeClass("passed")).toContain("badge-success");
    expect(evidenceStatusBadgeClass("failed")).toContain("badge-danger");
    expect(evidenceStatusBadgeClass("warning")).toContain("badge-warning");
    expect(evidenceStatusBadgeClass("skipped")).not.toContain("badge-success");
    expect(evidenceStatusBadgeClass("unavailable")).not.toContain("badge-success");

    for (const status of ["passed", "failed", "warning", "skipped", "unavailable"] as const) {
      expect(describeEvidenceOverall(status)).toBeTruthy();
    }
    expect(describeEvidenceOverall("unavailable")).toContain("does not mean the delivery failed");
    expect(describeEvidenceOverall("passed")).toContain("not counted as passed");
  });

  it("renders passed, advisory, failed, skipped and unavailable checks distinctly", async () => {
    mockEvidence(
      payload(
        block([
          check("structure_validated", "passed", { label: "Export validation" }),
          check("quality_gate", "warning", { label: "Release quality gate", category: "quality" }),
          check("placeholders_verified", "failed", {
            label: "Placeholders and inline tags",
            category: "placeholders",
          }),
          check("protected_units", "skipped", {
            label: "Protected and locked units",
            category: "protected_content",
          }),
          check("source_unchanged", "unavailable", {
            label: "Source document unmodified",
            category: "source_integrity",
          }),
        ])
      )
    );

    render(<DeliveryEvidencePanel packageId="pkg-14" manifestSchemaVersion="1.1" />);
    await waitForEvidenceLoaded();

    const panel = await screen.findByTestId("delivery-evidence-panel");
    expect(within(panel).getByRole("heading", { name: /Verification & Integrity Evidence/i })).toBeInTheDocument();
    expect(await screen.findByTestId("evidence-overall-status")).toHaveAttribute(
      "data-status",
      "failed"
    );

    const passed = screen.getByTestId("evidence-check-structure_validated");
    expect(passed).toHaveAttribute("data-status", "passed");
    expect(within(passed).getByText("Verified")).toBeInTheDocument();

    const warning = screen.getByTestId("evidence-check-quality_gate");
    expect(warning).toHaveAttribute("data-status", "warning");
    expect(within(warning).getByText("Advisory")).toBeInTheDocument();

    const failed = screen.getByTestId("evidence-check-placeholders_verified");
    expect(failed).toHaveAttribute("data-status", "failed");
    expect(within(failed).getByText("Failed")).toBeInTheDocument();

    // Skipped/unavailable are collapsed into a clearly-labelled secondary group.
    const notPerformed = screen.getByLabelText(/Checks not performed for charter_fa-AF.docx/i);
    const skipped = within(notPerformed).getByTestId("evidence-check-protected_units");
    expect(skipped).toHaveAttribute("data-status", "skipped");
    expect(within(skipped).getByText("Not applicable")).toBeInTheDocument();
    const unavailable = within(notPerformed).getByTestId("evidence-check-source_unchanged");
    expect(unavailable).toHaveAttribute("data-status", "unavailable");
    expect(within(unavailable).getByText("Not recorded")).toBeInTheDocument();

    // The failure must not be silently presented as green anywhere in the panel.
    expect(within(panel).getAllByText("Verified").length).toBe(1);
  });

  it("never renders an unrecorded quality check as verified", async () => {
    // A delivery whose export stored no quality-gate record: the counters are zero, but that is
    // not evidence that a quality check ran, so the UI must not show green.
    mockEvidence(
      payload(
        block([
          check("structure_validated", "passed", { label: "Export validation" }),
          check("quality_gate", "unavailable", {
            label: "Release quality gate",
            category: "quality",
            summary:
              "The delivery stores no quality-gate record, so the recorded count of zero cannot be read as a passed quality check.",
          }),
        ])
      )
    );

    render(<DeliveryEvidencePanel packageId="pkg-14" manifestSchemaVersion="1.1" />);
    await waitForEvidenceLoaded();

    await screen.findByTestId("delivery-evidence-panel");
    const passed = screen.getByTestId("evidence-check-structure_validated");
    expect(within(passed).getByText("Verified")).toBeInTheDocument();

    const notPerformed = screen.getByLabelText(/Checks not performed for charter_fa-AF.docx/i);
    const quality = within(notPerformed).getByTestId("evidence-check-quality_gate");
    expect(quality).toHaveAttribute("data-status", "unavailable");
    expect(within(quality).getByText("Not recorded")).toBeInTheDocument();
    expect(
      within(quality).getByText(/no quality-gate record/i)
    ).toBeInTheDocument();
  });

  it("shows the pass state, manifest version, delivery timestamp and package check", async () => {
    mockEvidence(payload(block([check("structure_validated", "passed")])));
    render(<DeliveryEvidencePanel packageId="pkg-14" deliveredAt="2026-10-27T10:00:00Z" />);
    await waitForEvidenceLoaded();

    expect(await screen.findByTestId("evidence-overall-status")).toHaveAttribute(
      "data-status",
      "passed"
    );
    const panel = screen.getByTestId("delivery-evidence-panel");
    expect(within(panel).getByText(/Manifest schema\s*1\.1/i)).toBeInTheDocument();
    expect(within(panel).getByText(/Evidence schema\s*1\.1/i)).toBeInTheDocument();
    expect(within(panel).getByTestId("evidence-package-package_archive_verified")).toHaveTextContent(
      /Handover archive integrity: Verified/i
    );
    expect(
      within(panel).getByText(/Evidence summarises the verification the export pipeline/i)
    ).toBeInTheDocument();
  });

  it("renders partial evidence: some checks recorded, others not", async () => {
    mockEvidence(
      payload(
        block([
          check("structure_validated", "passed"),
          check("structure_components", "passed"),
          check("translation_applied", "unavailable", { category: "translation_applied" }),
          check("target_language_declared", "skipped", { category: "target_language" }),
        ])
      )
    );
    render(<DeliveryEvidencePanel packageId="pkg-14" />);
    await waitForEvidenceLoaded();

    expect(await screen.findByTestId("evidence-overall-status")).toHaveAttribute(
      "data-status",
      "passed"
    );
    const notPerformed = screen.getByLabelText(/Checks not performed/i);
    expect(within(notPerformed).getAllByRole("listitem")).toHaveLength(2);
    expect(screen.getByText(/2 verified · 0 advisory · 0 failed · 1 not applicable · 1 not recorded/i)).toBeInTheDocument();
  });

  it("states clearly when no evidence was recorded instead of implying success", async () => {
    mockEvidence(
      payload(
        block([], {
          available: false,
          status: "unavailable",
          counts: { total: 0, passed: 0, failed: 0, warning: 0, skipped: 0, unavailable: 0 },
          reason_code: "no_export_record",
          reason: "This deliverable has no linked export validation record, so no verification evidence is available for it.",
          provenance: undefined,
        })
      )
    );
    render(<DeliveryEvidencePanel packageId="pkg-14" />);
    await waitForEvidenceLoaded();

    expect(await screen.findByTestId("evidence-overall-status")).toHaveAttribute(
      "data-status",
      "unavailable"
    );
    expect(screen.getByTestId("evidence-unavailable")).toHaveTextContent(
      /no linked export validation record/i
    );
    const panel = screen.getByTestId("delivery-evidence-panel");
    expect(within(panel).queryByText("Verified")).not.toBeInTheDocument();
    // Both the package-level badge and the deliverable badge say "Not recorded".
    expect(within(panel).getAllByText("Not recorded").length).toBeGreaterThanOrEqual(1);
  });

  it("explains that a legacy schema-1.0 package has no stored evidence summary", async () => {
    mockEvidence(
      payload(block([check("structure_validated", "passed")]), { manifest_schema_version: "1.0" })
    );
    render(<DeliveryEvidencePanel packageId="pkg-14" manifestSchemaVersion="1.0" evidenceAvailable={false} />);
    await waitForEvidenceLoaded();

    expect(
      await screen.findByText(/This package predates manifest schema 1\.1/i)
    ).toBeInTheDocument();
    expect(screen.getByText(/Manifest schema 1\.0/i)).toBeInTheDocument();
  });

  it("surfaces a load failure as 'not available' rather than as a passing state", async () => {
    mockEvidence(null, 403);
    render(<DeliveryEvidencePanel packageId="pkg-14" />);
    await waitForEvidenceLoaded();

    const banner = await screen.findByTestId("evidence-error");
    expect(banner).toHaveTextContent(/Verification evidence not available/i);
    expect(screen.getByTestId("evidence-overall-status")).toHaveAttribute(
      "data-status",
      "unavailable"
    );
    expect(screen.queryByText("Verified")).not.toBeInTheDocument();
  });

  it("calls the read-only evidence endpoint for the selected package and re-reads on change", async () => {
    const calls: string[] = [];
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      calls.push(url);
      const isSecond = url.includes("pkg-second");
      return jsonResponse(
        payload(block([check("structure_validated", "passed")]), {
          delivery_ref: isSecond ? "DLV-2026-0015" : "DLV-2026-0014",
        })
      );
    }) as typeof fetch;

    const { rerender } = render(<DeliveryEvidencePanel packageId="pkg-first" />);
    await screen.findByTestId("delivery-evidence-panel");
    expect(calls.some((url) => url.includes("/api/v1/handover/deliveries/pkg-first/evidence"))).toBe(
      true
    );

    rerender(<DeliveryEvidencePanel packageId="pkg-second" />);
    await waitFor(() =>
      expect(
        calls.some((url) => url.includes("/api/v1/handover/deliveries/pkg-second/evidence"))
      ).toBe(true)
    );
    expect(await screen.findByTestId("delivery-evidence-panel")).toBeInTheDocument();
    // Read-only: the panel never issues a mutating request.
    const init = (globalThis.fetch as unknown as { mock: { calls: Array<[unknown, RequestInit?]> } })
      .mock.calls;
    for (const [, requestInit] of init) {
      expect((requestInit?.method || "GET").toUpperCase()).toBe("GET");
    }
  });

  it("is keyboard-accessible and exposes semantic status text for assistive technology", async () => {
    const user = userEvent.setup();
    mockEvidence(
      payload(
        block([
          check("structure_validated", "passed"),
          check("deterministic_output", "unavailable", { category: "determinism" }),
        ])
      )
    );
    render(<DeliveryEvidencePanel packageId="pkg-14" />);
    await waitForEvidenceLoaded();

    const region = await screen.findByRole("region", { name: /Verification & Integrity Evidence/i });
    expect(region).toBeInTheDocument();

    const summary = screen.getByText(/Checks not performed for this file type \(1\)/i);
    const details = summary.closest("details");
    expect(details).not.toBeNull();
    expect(details?.open).toBe(false);
    await user.click(summary);
    expect(details?.open).toBe(true);
    expect(
      within(screen.getByLabelText(/Checks not performed for charter_fa-AF.docx/i)).getByTestId(
        "evidence-check-deterministic_output"
      )
    ).toHaveAttribute("data-status", "unavailable");

    // Status is conveyed in text, not by colour alone.
    const overall = screen.getByTestId("evidence-overall-status");
    expect(overall).toHaveTextContent(/Verified|Advisory|Failed|Not applicable|Not recorded/);
  });
});
