import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { clearStoredSession, setStoredSessionToken } from "../api/client";
import {
  DeliveryEvidencePanel,
  attestationStatusBadgeClass,
  describeAttestationStatus,
  formatAttestationStatusLabel,
} from "../components/DeliveryAndHandoverViews";
import type {
  DeliveryAttestationBlock,
  DeliveryEvidenceBlock,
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

function binaryResponse(bytes: string, contentType: string, filename: string): Response {
  return new Response(bytes, {
    status: 200,
    headers: {
      "Content-Type": contentType,
      "Content-Disposition": `attachment; filename="${filename}"`,
    },
  });
}

function evidenceBlock(): DeliveryEvidenceBlock {
  const counts = {
    total: 1,
    passed: 1,
    failed: 0,
    warning: 0,
    skipped: 0,
    unavailable: 0,
  };
  return {
    evidence_schema_version: "1.1",
    status: "passed",
    available: true,
    reason_code: null,
    reason: null,
    counts,
    categories: [],
    checks: [
      {
        id: "structure",
        category: "structure",
        label: "Document structure",
        status: "passed",
        summary: "Structure preserved.",
      },
    ],
    characteristics: {},
    provenance: {
      source: "export_deliveries.validation_json",
      recorded_at: "2026-10-27T09:30:00+00:00",
      export_format: "docx",
    },
  } as unknown as DeliveryEvidenceBlock;
}

function signedAttestation(
  overrides: Partial<DeliveryAttestationBlock> = {}
): DeliveryAttestationBlock {
  return {
    available: true,
    signature_status: "verified",
    reason_code: "signature_verified",
    reason: "The attestation is authentic for signing authority TMU.",
    algorithm: "Ed25519",
    attestation_schema_version: "1.0",
    attestation_path: "delivery_attestation.json",
    issuer: "TMU VeritasCAT Delivery Authority",
    key_id: "delivery-authority-2026",
    attested_at: "2026-10-27T09:31:00Z",
    bound_delivery_ref: "DLV-2026-0031",
    bound_revision_number: 2,
    bound_package_id: "pkg-31",
    manifest_sha256: "c".repeat(64),
    manifest_schema_version: "1.1",
    signed_member_count: 4,
    signed_total_size_bytes: 51200,
    stored_attestation_sha256: "d".repeat(64),
    download_url: "/api/v1/handover/deliveries/pkg-31/attestation",
    public_key_url: "/api/v1/handover/deliveries/pkg-31/attestation/public-key",
    verification_steps: [
      "Download the delivery ZIP, its attestation JSON and the trusted public key.",
      "Run: python scripts/verify_delivery_attestation.py delivery.zip --attestation attestation.json --trusted-key authority.pub",
    ],
    ...overrides,
  };
}

function payload(attestation: DeliveryAttestationBlock): DeliveryEvidenceResponse {
  const evidence = evidenceBlock();
  return {
    delivery_ref: "DLV-2026-0031",
    revision_number: 2,
    title: "Signed handover",
    status: "delivered",
    project_name: "Dari Procurement Suite",
    source_locale: "en-US",
    target_locale: "fa-AF",
    delivered_at: "2026-10-27T09:30:00Z",
    acknowledged_at: null,
    manifest_schema_version: "1.1",
    evidence_schema_version: "1.1",
    overall_status: "passed" as EvidenceStatus,
    summary: {
      ...evidence.counts,
      evidence_schema_version: "1.1",
      overall_status: "passed" as EvidenceStatus,
      documents_total: 1,
      documents_with_evidence: 1,
      documents_without_evidence: 0,
    },
    package: {
      filename: "DLV-2026-0031_package.zip",
      sha256: "b".repeat(64),
      size_bytes: 4096,
      checks: [
        {
          id: "package_archive_verified",
          category: "package",
          label: "Handover archive integrity",
          status: "passed" as EvidenceStatus,
          summary: "Archive sealed with 1 verified deliverable(s).",
        },
      ],
    },
    documents: [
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
    ],
    notes: ["Evidence summarises recorded verification only."],
    attestation,
    read_only: true,
  };
}

function mockEvidenceResponse(response: DeliveryEvidenceResponse | null, status = 200) {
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

async function renderPanel(attestation: DeliveryAttestationBlock) {
  const calls = mockEvidenceResponse(payload(attestation));
  render(<DeliveryEvidencePanel packageId="pkg-31" deliveredAt="2026-10-27T09:30:00Z" />);
  await waitFor(() =>
    expect(screen.queryByText(/Loading verification evidence/i)).not.toBeInTheDocument()
  );
  return calls;
}

describe("Phase 16 — signed delivery attestation UI", () => {
  beforeEach(() => {
    clearStoredSession();
    window.localStorage.clear();
    setStoredSessionToken("client-bearer-phase16");
    vi.spyOn(URL, "createObjectURL").mockImplementation(() => "blob:http://localhost/att-1");
    vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => {});
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
  });

  afterEach(() => {
    cleanup();
    clearStoredSession();
    window.localStorage.clear();
    globalThis.fetch = originalFetch;
    vi.restoreAllMocks();
  });

  it("maps each signature state to truthful, distinct language", () => {
    expect(formatAttestationStatusLabel("verified")).toBe("Signed and verified");
    expect(formatAttestationStatusLabel("failed")).toBe("Verification failed");
    expect(formatAttestationStatusLabel("untrusted_key")).toBe("Signing-key untrusted");
    expect(formatAttestationStatusLabel("unavailable", "no_attestation")).toBe(
      "Legacy package without attestation"
    );
    expect(formatAttestationStatusLabel("unavailable", "no_signing_key_configured")).toBe(
      "Signature unavailable"
    );
    // An unknown state never reads as success.
    expect(formatAttestationStatusLabel("something-new")).toBe("Signature unavailable");

    expect(attestationStatusBadgeClass("verified")).toContain("badge-success");
    expect(attestationStatusBadgeClass("failed")).toContain("badge-danger");
    expect(attestationStatusBadgeClass("untrusted_key")).toContain("badge-warning");
    expect(attestationStatusBadgeClass("unavailable")).not.toContain("badge-success");
    expect(attestationStatusBadgeClass("something-new")).not.toContain("badge-success");
  });

  it("explains an unverifiable signature without implying the delivery is bad or good", () => {
    expect(describeAttestationStatus("verified")).toMatch(/re-verified that signature/i);
    expect(describeAttestationStatus("failed")).toMatch(/did not verify/i);
    expect(describeAttestationStatus("untrusted_key")).toMatch(/does not trust/i);
    expect(describeAttestationStatus("unavailable", "no_attestation")).toMatch(
      /no signature to check/i
    );
    expect(describeAttestationStatus("unavailable", "no_signing_key_configured")).toMatch(
      /unsigned/i
    );
  });

  it("renders a verified signature with its binding facts and an enabled download", async () => {
    await renderPanel(signedAttestation());

    const section = screen.getByTestId("delivery-attestation-section");
    expect(section).toHaveAttribute("data-status", "verified");
    const status = screen.getByTestId("attestation-status");
    expect(status).toHaveTextContent("Signed and verified");
    expect(status.className).toContain("badge-success");

    const facts = screen.getByTestId("attestation-facts");
    expect(within(facts).getByText("TMU VeritasCAT Delivery Authority")).toBeInTheDocument();
    expect(within(facts).getByText("delivery-authority-2026")).toBeInTheDocument();
    expect(within(facts).getByText("1.0")).toBeInTheDocument();
    expect(within(facts).getByText(new RegExp(`SHA-256 ${"c".repeat(64)}`))).toBeInTheDocument();
    expect(within(facts).getByText(/DLV-2026-0031 · revision 2/)).toBeInTheDocument();

    expect(screen.getByTestId("download-attestation")).toBeEnabled();
    expect(screen.getByTestId("download-public-key")).toBeEnabled();

    // Independent verification instructions are available to keyboard users via <details>.
    const steps = screen.getByTestId("attestation-verification-steps");
    expect(steps.tagName.toLowerCase()).toBe("details");
    expect(within(steps).getByText(/verify_delivery_attestation\.py/)).toBeInTheDocument();
  });

  it("never shows a green state for a legacy package that has no attestation", async () => {
    await renderPanel(
      signedAttestation({
        available: false,
        signature_status: "unavailable",
        reason_code: "no_attestation",
        issuer: undefined,
        key_id: undefined,
        attested_at: undefined,
        manifest_sha256: undefined,
        download_url: null,
        public_key_url: null,
      })
    );

    const status = screen.getByTestId("attestation-status");
    expect(status).toHaveTextContent("Legacy package without attestation");
    expect(status.className).not.toContain("badge-success");
    expect(screen.getByTestId("download-attestation")).toBeDisabled();
    expect(screen.getByTestId("download-public-key")).toBeDisabled();
    expect(screen.getByTestId("attestation-description")).toHaveTextContent(
      /no signature to check/i
    );
  });

  it("reports a failed verification in the danger tone and still allows downloading the evidence", async () => {
    await renderPanel(
      signedAttestation({
        signature_status: "failed",
        reason_code: "signature_invalid",
      })
    );
    const status = screen.getByTestId("attestation-status");
    expect(status).toHaveTextContent("Verification failed");
    expect(status.className).toContain("badge-danger");
    expect(screen.getByTestId("download-attestation")).toBeEnabled();
  });

  it("distinguishes an untrusted signing key from a plainly missing one", async () => {
    await renderPanel(
      signedAttestation({
        signature_status: "untrusted_key",
        reason_code: "untrusted_signing_key",
      })
    );
    const status = screen.getByTestId("attestation-status");
    expect(status).toHaveTextContent("Signing-key untrusted");
    expect(status.className).not.toContain("badge-success");
  });

  it("downloads the detached attestation and the public-key info from the handover endpoints", async () => {
    const user = userEvent.setup();
    const calls: string[] = [];
    const evidence = payload(signedAttestation());
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      calls.push(url);
      if (url.includes("/evidence")) return jsonResponse(evidence);
      if (url.endsWith("/attestation/public-key")) {
        return binaryResponse('{"keys":[]}', "application/json", "trusted_keys.json");
      }
      return binaryResponse('{"payload":{}}', "application/json", "attestation.json");
    }) as typeof fetch;

    render(<DeliveryEvidencePanel packageId="pkg-31" />);
    await waitFor(() =>
      expect(screen.queryByText(/Loading verification evidence/i)).not.toBeInTheDocument()
    );

    await user.click(screen.getByTestId("download-attestation"));
    await waitFor(() =>
      expect(calls.some((u) => u.endsWith("/api/v1/handover/deliveries/pkg-31/attestation"))).toBe(
        true
      )
    );

    await user.click(screen.getByTestId("download-public-key"));
    await waitFor(() =>
      expect(
        calls.some((u) => u.endsWith("/api/v1/handover/deliveries/pkg-31/attestation/public-key"))
      ).toBe(true)
    );
  });

  it("surfaces a download failure instead of silently doing nothing", async () => {
    const user = userEvent.setup();
    const evidence = payload(signedAttestation());
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("/evidence")) return jsonResponse(evidence);
      return jsonResponse({ error_code: "ARTIFACT_MISSING", message: "gone" }, 404);
    }) as typeof fetch;

    render(<DeliveryEvidencePanel packageId="pkg-31" />);
    await waitFor(() =>
      expect(screen.queryByText(/Loading verification evidence/i)).not.toBeInTheDocument()
    );
    await user.click(screen.getByTestId("download-attestation"));
    expect(await screen.findByTestId("attestation-download-error")).toBeInTheDocument();
  });

  it("keeps the attestation controls reachable by keyboard", async () => {
    const user = userEvent.setup();
    await renderPanel(signedAttestation());

    const downloadButton = screen.getByTestId("download-attestation");
    downloadButton.focus();
    expect(downloadButton).toHaveFocus();

    await user.tab();
    expect(screen.getByTestId("download-public-key")).toHaveFocus();
    await user.tab();
    // The <summary> of the instructions disclosure is the next tab stop.
    expect(document.activeElement?.tagName.toLowerCase()).toBe("summary");
  });

  it("leaves the Phase 14 evidence content intact alongside the new section", async () => {
    await renderPanel(signedAttestation());
    // Phase 14 headline and per-document block still render.
    expect(screen.getByTestId("evidence-overall-status")).toHaveAttribute("data-status", "passed");
    expect(screen.getByTestId("evidence-package-package_archive_verified")).toBeInTheDocument();
    expect(screen.getByText(/charter_fa-AF\.docx/)).toBeInTheDocument();
    // Phase 16 is additive, not a replacement.
    expect(screen.getByTestId("delivery-attestation-section")).toBeInTheDocument();
  });
});
