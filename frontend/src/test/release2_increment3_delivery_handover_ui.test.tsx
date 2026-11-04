import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { clearStoredSession, setStoredSessionToken } from "../api/client";
import {
  DeliveryManagementView,
  DocumentLifecycleModal,
} from "../components/DeliveryAndHandoverViews";
import { RouterProvider } from "../router";
import type {
  ClientHandoverListResponse,
  ClientHandoverPackageDto,
  DeliveryOperationsReportResponse,
  DeliveryPackageDto,
  DocumentLifecycleResponse,
  ProjectDetail,
  ProjectSummary,
} from "../types/cat";

const originalFetch = globalThis.fetch;

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("Release 2 Increment 3 — Delivery Management, Client Handover Portal & Document Lifecycle UI", () => {
  beforeEach(() => {
    clearStoredSession();
    window.localStorage.clear();
    window.history.replaceState(null, "", "/");
    vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:tmucat-inc3-dl");
    vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => undefined);
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => undefined);
  });

  afterEach(() => {
    cleanup();
    clearStoredSession();
    window.localStorage.clear();
    globalThis.fetch = originalFetch;
    vi.restoreAllMocks();
  });

  it("manages single/bulk delivery packages, approved-only selection, transitions, ZIP/manifest downloads, and Delivery Reporting in DeliveryManagementView", async () => {
    const user = userEvent.setup();
    setStoredSessionToken("pm-bearer-inc3");

    const projects: ProjectSummary[] = [
      {
        id: "proj-1",
        name: "Dari Procurement Suite",
        client_name: "Ministry of Finance",
        domain: "legal",
        description: "",
        source_locale: "en-US",
        target_locale: "fa-AF",
        source_rtl: false,
        target_rtl: true,
        status: "active",
        due_at: null,
        is_overdue: false,
        default_translator_id: null,
        default_translator_name: null,
        default_reviewer_id: null,
        default_reviewer_name: null,
        primary_tm_id: null,
        primary_termbase_id: null,
        segmentation_profile_version: "1.0",
        active_documents_count: 2,
        superseded_versions_count: 0,
        total_versions_count: 2,
        failed_jobs_count: 0,
        total_segments: 12,
        confirmed_segments: 12,
        reviewed_segments: 8,
        total_words: 320,
        confirmed_words: 320,
        qa_open_errors: 0,
        qa_open_warnings: 0,
        completion_pct: 100,
        created_at: "2026-11-04T08:00:00Z",
        updated_at: "2026-11-04T08:00:00Z",
      },
    ];

    let pkgState: DeliveryPackageDto = {
      id: "pkg-1",
      project_id: "proj-1",
      project_name: "Dari Procurement Suite",
      delivery_ref: "DLV-2026-0001",
      revision_number: 1,
      title: "Phase 1 Charter Bundle",
      status: "prepared",
      source_locale: "en-US",
      target_locale: "fa-AF",
      client_name: "Ministry of Finance",
      recipient: {
        user_id: "client-1",
        name: "Nadia Wardak",
        email: "client@tmu.local",
        organisation: "Ministry of Finance",
      },
      delivery_notes: "Official Dari Charter translation.",
      internal_notes: "CONFIDENTIAL PM QA MARGIN NOTE",
      include_xliff: true,
      document_count: 1,
      total_words: 200,
      package_artifact_id: "art-zip-1",
      package_filename: "DLV-2026-0001_package.zip",
      package_sha256: "abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789",
      package_size_bytes: 18432,
      download_url: "/api/v1/delivery-packages/pkg-1/download",
      manifest_url: "/api/v1/delivery-packages/pkg-1/manifest",
      supersedes_package_id: null,
      superseded_by_package_id: null,
      revision_reason: "",
      created_by_id: "pm-1",
      created_by_name: "Tariq Mansoor",
      prepared_at: "2026-11-04T08:05:00Z",
      ready_at: null,
      ready_by_name: null,
      delivered_at: null,
      delivered_by_name: null,
      acknowledged_at: null,
      acknowledged_by_name: null,
      acknowledgement_note: "",
      revised_at: null,
      updated_at: "2026-11-04T08:05:00Z",
      items: [
        {
          id: "item-1",
          item_kind: "deliverable",
          document_id: "doc-approved",
          source_file_version_id: "sfv-1",
          approval_decision_id: "dec-1",
          artifact_id: "art-docx-1",
          logical_filename: "charter.docx",
          deliverable_filename: "charter_fa-AF.docx",
          archive_member_path: "deliverables/charter_fa-AF.docx",
          file_format: "docx",
          source_locale: "en-US",
          target_locale: "fa-AF",
          version_number: 1,
          approved_revision_no: 2,
          approved_content_sha256: "1122334455667788",
          approved_by_name: "Laila Ahmadi",
          approved_at: "2026-11-04T08:02:00Z",
          total_segments: 8,
          total_words: 200,
          sha256: "99887766554433221100",
          size_bytes: 12000,
          download_url: "/api/v1/artifacts/art-docx-1/download",
        },
      ],
      manifest: {
        schema_version: "1.0",
        delivery_ref: "DLV-2026-0001",
      },
      events: [
        {
          id: "ev-1",
          event_type: "package_prepared",
          from_state: "",
          to_state: "prepared",
          actor_name: "Tariq Mansoor",
          actor_role: "pm",
          summary: "Prepared delivery package DLV-2026-0001.",
          created_at: "2026-11-04T08:05:00Z",
        },
      ],
    };

    const projectDetail: ProjectDetail = {
      ...projects[0],
      qa_settings: { preset: "standard" },
      tm_entry_count: 10,
      termbase_concept_count: 4,
      documents: [
        {
          id: "doc-approved",
          source_file_version_id: "sfv-1",
          project_id: "proj-1",
          filename: "charter.docx",
          version_number: 1,
          version_state: "ready",
          workflow_status: "approved",
          assigned_translator_id: null,
          assigned_translator_name: "Translator",
          assigned_reviewer_id: null,
          assigned_reviewer_name: "Laila Ahmadi",
          due_at: null,
          source_locale: "en-US",
          target_locale: "fa-AF",
          source_rtl: false,
          target_rtl: true,
          source_sha256: "aaaabbbbcccc",
          parser_version: "1.0",
          segmentation_version: "1.0",
          total_segments: 8,
          total_words: 200,
          confirmed_words: 200,
          status_counts: { reviewed: 8 },
          blocking_qa_segments: 0,
          open_qa_errors: 0,
          open_qa_warnings: 0,
          open_comments_count: 0,
          pending_tracked_changes_count: 0,
          approved_revision_no: 2,
          completion_pct: 100,
          part_inventory: [],
          warnings: [],
          created_at: "2026-11-04T08:00:00Z",
          updated_at: "2026-11-04T08:02:00Z",
        },
        {
          id: "doc-draft",
          source_file_version_id: "sfv-2",
          project_id: "proj-1",
          filename: "unapproved_annex.docx",
          version_number: 1,
          version_state: "ready",
          workflow_status: "in_review",
          assigned_translator_id: null,
          assigned_translator_name: null,
          assigned_reviewer_id: null,
          assigned_reviewer_name: null,
          due_at: null,
          source_locale: "en-US",
          target_locale: "fa-AF",
          source_rtl: false,
          target_rtl: true,
          source_sha256: "ddddeeeeffff",
          parser_version: "1.0",
          segmentation_version: "1.0",
          total_segments: 4,
          total_words: 120,
          confirmed_words: 120,
          status_counts: { confirmed: 4 },
          blocking_qa_segments: 0,
          open_qa_errors: 0,
          open_qa_warnings: 0,
          open_comments_count: 0,
          pending_tracked_changes_count: 0,
          completion_pct: 100,
          part_inventory: [],
          warnings: [],
          created_at: "2026-11-04T08:00:00Z",
          updated_at: "2026-11-04T08:00:00Z",
        },
      ],
      version_history: [],
      recent_jobs: [],
      audit_events: [],
    };

    const reportPayload: DeliveryOperationsReportResponse = {
      kpis: {
        total_packages: 1,
        pending_deliveries: 0,
        completed_deliveries: 1,
        awaiting_acknowledgement: 1,
        acknowledged_deliveries: 0,
        revised_deliveries: 0,
        approved_undelivered_documents: 0,
        avg_upload_to_delivery_hours: 1.4,
        avg_delivery_to_ack_hours: null,
      },
      project_handover_progress: [
        {
          project_id: "proj-1",
          project_name: "Dari Procurement Suite",
          client_name: "Ministry of Finance",
          source_locale: "en-US",
          target_locale: "fa-AF",
          ready_documents: 2,
          approved_documents: 1,
          delivered_documents: 1,
          acknowledged_documents: 0,
          approved_undelivered_documents: 0,
          handover_completion_pct: 50,
        },
      ],
      packages: [],
      document_audit_trail: [
        {
          item_id: "item-1",
          package_id: "pkg-1",
          delivery_ref: "DLV-2026-0001",
          package_status: "delivered",
          project_id: "proj-1",
          project_name: "Dari Procurement Suite",
          client_name: "Ministry of Finance",
          document_id: "doc-approved",
          filename: "charter.docx",
          deliverable_filename: "charter_fa-AF.docx",
          source_locale: "en-US",
          target_locale: "fa-AF",
          version_number: 1,
          approved_revision_no: 2,
          approved_by_name: "Laila Ahmadi",
          approved_at: "2026-11-04T08:02:00Z",
          sha256: "99887766554433221100",
          total_words: 200,
          delivered_at: "2026-11-04T09:00:00Z",
          acknowledged_at: null,
          acknowledged_by_name: null,
        },
      ],
    };

    const seenAuthHeaders: string[] = [];

    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method || "GET").toUpperCase();
      const hdrs = new Headers(init?.headers);
      const auth = hdrs.get("Authorization");
      if (auth) seenAuthHeaders.push(auth);

      if (url.includes("/api/v1/delivery-packages/pkg-1/transition") && method === "POST") {
        const body = JSON.parse(String(init?.body || "{}"));
        pkgState = {
          ...pkgState,
          status: body.target_status,
          delivered_at: body.target_status === "delivered" ? "2026-11-04T09:00:00Z" : null,
        };
        return jsonResponse(pkgState);
      }
      if (url.includes("/api/v1/delivery-packages/pkg-1/download")) {
        return new Response(new Uint8Array([80, 75, 3, 4]), {
          status: 200,
          headers: {
            "Content-Type": "application/zip",
            "Content-Disposition": 'attachment; filename="DLV-2026-0001_package.zip"',
          },
        });
      }
      if (url.includes("/api/v1/delivery-packages/pkg-1")) {
        return jsonResponse(pkgState);
      }
      if (url.includes("/api/v1/delivery-packages")) {
        return jsonResponse({ total: 1, items: [pkgState] });
      }
      if (url.includes("/api/v1/projects/proj-1/client-access")) {
        return jsonResponse({
          project_id: "proj-1",
          memberships: [],
          available_client_users: [
            {
              id: "client-1",
              display_name: "Nadia Wardak",
              email: "client@tmu.local",
              job_title: "External Client Representative",
            },
          ],
        });
      }
      if (url.includes("/api/v1/projects/proj-1")) {
        return jsonResponse(projectDetail);
      }
      if (url.includes("/api/v1/projects")) {
        return jsonResponse({ items: projects });
      }
      if (url.includes("/api/v1/reports/deliveries")) {
        return jsonResponse(reportPayload);
      }
      return jsonResponse({});
    }) as typeof fetch;

    render(
      <RouterProvider>
        <DeliveryManagementView currentRole="pm" />
      </RouterProvider>
    );

    expect((await screen.findAllByText(/DLV-2026-0001/i)).length).toBeGreaterThan(0);
    expect(screen.getByText(/CONFIDENTIAL PM QA MARGIN NOTE/i)).toBeInTheDocument();

    // Open Create Delivery Package Modal & verify unapproved annex is excluded from selection
    await user.click(screen.getByRole("button", { name: /Prepare Delivery Package/i }));
    expect(await screen.findByText(/Excluded unapproved documents \(1\):/i)).toBeInTheDocument();
    expect(screen.getByText(/unapproved_annex\.docx \(in review\)/i)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Cancel" }));

    // Transition package to Delivered & download ZIP with Bearer token
    await user.click(screen.getByRole("button", { name: /Release & Deliver to Client/i }));
    await waitFor(() => {
      expect(screen.getByText(/released and delivered to client/i)).toBeInTheDocument();
    });

    await user.click(screen.getByRole("button", { name: /Download Package \(\.zip\)/i }));
    expect(seenAuthHeaders).toContain("Bearer pm-bearer-inc3");

    // Switch to Delivery Operations & Turnaround Report tab
    await user.click(screen.getByRole("tab", { name: /Delivery Operations & Turnaround Report/i }));
    expect(await screen.findByText("Project Handover Progress")).toBeInTheDocument();
    expect(screen.getByText("Document-Level Delivery Audit Trail")).toBeInTheDocument();
    expect(screen.getByText("1.4h")).toBeInTheDocument();
  });

  it("enforces dedicated Client Handover Portal routing, hides internal CAT tools/notes, and records client acknowledgement", async () => {
    const user = userEvent.setup();
    setStoredSessionToken("client-bearer-inc3");
    window.history.replaceState(null, "", "/");

    let clientPkg: ClientHandoverPackageDto = {
      id: "pkg-c1",
      delivery_ref: "DLV-2026-0009",
      revision_number: 1,
      title: "Official Dari Procurement Handover",
      status: "delivered",
      handover_category: "completed",
      project_id: "proj-1",
      project_name: "Dari Procurement Suite",
      client_name: "Ministry of Finance",
      source_locale: "en-US",
      target_locale: "fa-AF",
      recipient_name: "Nadia Wardak",
      recipient_organisation: "Ministry of Finance",
      delivery_notes: "Please review and acknowledge final signed deliverables.",
      document_count: 1,
      total_words: 200,
      package_filename: "DLV-2026-0009_package.zip",
      package_sha256: "1234567890abcdef1234567890abcdef1234567890abcdef1234567890abcdef",
      package_size_bytes: 15000,
      download_url: "/api/v1/delivery-packages/pkg-c1/download",
      manifest_url: "/api/v1/delivery-packages/pkg-c1/manifest",
      revision_reason: "",
      ready_at: "2026-11-04T08:30:00Z",
      delivered_at: "2026-11-04T09:00:00Z",
      acknowledged_at: null,
      acknowledged_by_name: null,
      acknowledgement_note: "",
      revised_at: null,
      can_acknowledge: true,
      deliverables: [
        {
          id: "item-c1",
          item_kind: "deliverable",
          original_filename: "charter.docx",
          deliverable_filename: "charter_fa-AF.docx",
          file_format: "docx",
          source_locale: "en-US",
          target_locale: "fa-AF",
          version_number: 1,
          approved_revision_no: 1,
          total_words: 200,
          sha256: "fedcba9876543210fedcba9876543210",
          size_bytes: 12000,
          download_url: "/api/v1/artifacts/art-c1/download",
        },
      ],
      supporting_files: [
        {
          id: "supp-c1",
          filename: "certificate.txt",
          file_format: "txt",
          sha256: "0011223344556677",
          size_bytes: 512,
          download_url: "/api/v1/artifacts/art-supp-1/download",
        },
      ],
      timeline: [
        {
          id: "tl-1",
          event_type: "package_delivered",
          to_state: "delivered",
          summary: "Delivered package DLV-2026-0009 to client.",
          created_at: "2026-11-04T09:00:00Z",
        },
      ],
    };

    const calledUrls: string[] = [];

    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      calledUrls.push(url);
      const method = (init?.method || "GET").toUpperCase();

      if (url.includes("/api/v1/auth/me")) {
        return jsonResponse({
          authenticated: true,
          auth_method: "session",
          session_expires_at: "2099-12-01T00:00:00Z",
          unread_notifications_count: 0,
          organisation: { id: "org-1", name: "TMU Org", slug: "tmu" },
          user: {
            id: "client-1",
            email: "client@tmu.local",
            display_name: "Nadia Wardak",
            role: "client",
            job_title: "External Client Representative",
            locale_preference: "en-US",
            is_active: true,
            editor_preferences: {},
          },
        });
      }
      if (url.includes("/api/v1/handover/deliveries/pkg-c1/acknowledge") && method === "POST") {
        const body = JSON.parse(String(init?.body || "{}"));
        clientPkg = {
          ...clientPkg,
          status: "acknowledged",
          acknowledged_at: "2026-11-04T09:15:00Z",
          acknowledged_by_name: "Nadia Wardak",
          acknowledgement_note: body.acknowledgement_note || "",
        };
        return jsonResponse(clientPkg);
      }
      if (url.includes("/api/v1/handover/deliveries/pkg-c1")) {
        return jsonResponse(clientPkg);
      }
      if (url.includes("/api/v1/handover/deliveries")) {
        const res: ClientHandoverListResponse = {
          summary: {
            total: 1,
            pending_handover: 0,
            awaiting_acknowledgement: clientPkg.status === "delivered" ? 1 : 0,
            acknowledged: clientPkg.status === "acknowledged" ? 1 : 0,
          },
          items: [clientPkg],
        };
        return jsonResponse(res);
      }
      return jsonResponse({});
    }) as typeof fetch;

    const { unmount } = render(<App />);

    expect(
      await screen.findByRole("heading", { name: /Client Handover & Deliverables Portal/i })
    ).toBeInTheDocument();

    // Verify client account NEVER calls /api/v1/actors or /api/v1/dashboard and NEVER sees internal CAT search
    expect(calledUrls.some((u) => u.includes("/api/v1/actors"))).toBe(false);
    expect(calledUrls.some((u) => u.includes("/api/v1/dashboard"))).toBe(false);
    expect(screen.queryByLabelText(/Global workspace search/i)).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Translation Memories" })).not.toBeInTheDocument();

    // Acknowledge & Accept Delivery
    await user.type(
      screen.getByLabelText("Client acceptance note"),
      "Accepted by MoF Legal Directorate"
    );
    await user.click(screen.getByRole("button", { name: /Acknowledge & Accept Delivery/i }));

    expect(
      await screen.findByText(/Thank you — receipt and acceptance recorded for DLV-2026-0009/i)
    ).toBeInTheDocument();
    expect(screen.getByText(/Accepted by MoF Legal Directorate/i)).toBeInTheDocument();

    unmount();

    // Direct attempt by client to visit internal /projects route is blocked
    window.history.replaceState(null, "", "/projects");
    render(<App />);
    expect(await screen.findByTestId("role-access-restricted")).toBeInTheDocument();
  });

  it("renders DocumentLifecycleModal 6-step lineage and executes controlled reopen-for-revision", async () => {
    const user = userEvent.setup();
    setStoredSessionToken("pm-bearer-lc");

    let lifecyclePayload: DocumentLifecycleResponse = {
      document: {
        id: "doc-lc-1",
        source_file_version_id: "sfv-lc-1",
        project_id: "proj-1",
        filename: "statute.docx",
        version_number: 1,
        version_state: "ready",
        workflow_status: "delivered",
        assigned_translator_id: null,
        assigned_translator_name: null,
        assigned_reviewer_id: null,
        assigned_reviewer_name: null,
        due_at: null,
        source_locale: "en-US",
        target_locale: "fa-AF",
        source_rtl: false,
        target_rtl: true,
        source_sha256: "aabbccddeeff",
        parser_version: "1.0",
        segmentation_version: "1.0",
        total_segments: 6,
        total_words: 150,
        confirmed_words: 150,
        status_counts: { reviewed: 6 },
        blocking_qa_segments: 0,
        open_qa_errors: 0,
        open_qa_warnings: 0,
        open_comments_count: 0,
        approved_revision_no: 1,
        delivered_revision_no: 1,
        lifecycle: {
          stage: "delivered",
          translation_completed: true,
          review_completed: true,
          is_approved: true,
          approved_revision_no: 1,
          approved_decision_id: "dec-1",
          approved_at: "2026-11-04T08:00:00Z",
          is_delivered: true,
          delivered_revision_no: 1,
          delivered_at: "2026-11-04T09:00:00Z",
          is_acknowledged: false,
          acknowledged_at: null,
          in_revision_cycle: false,
          eligible_for_delivery: true,
        },
        completion_pct: 100,
        part_inventory: [],
        warnings: [],
        created_at: "2026-11-04T07:00:00Z",
        updated_at: "2026-11-04T09:00:00Z",
      },
      current_content_sha256: "1234567890abcdef1234567890abcdef",
      segment_revision_summary: { segment_count: 6, head_revision_sum: 12 },
      approval_is_current: true,
      needs_reapproval: false,
      versions: [
        {
          source_file_version_id: "sfv-lc-1",
          document_id: "doc-lc-1",
          version_number: 1,
          state: "ready",
          workflow_status: "delivered",
          approved_revision_no: 1,
          approved_by_name: "Laila Ahmadi",
          approved_at: "2026-11-04T08:00:00Z",
          delivered_revision_no: 1,
          delivered_at: "2026-11-04T09:00:00Z",
          acknowledged_at: null,
          created_at: "2026-11-04T07:00:00Z",
        },
      ],
      approval_history: [
        {
          id: "dec-1",
          decision: "approved",
          from_workflow_status: "in_review",
          to_workflow_status: "approved",
          approved_revision_no: 1,
          content_sha256: "1234567890abcdef",
          reviewer_name: "Laila Ahmadi",
          reason: "Approved clean legal Dari",
          reviewed_segments: 6,
          total_segments: 6,
          created_at: "2026-11-04T08:00:00Z",
        },
      ],
      deliveries: [
        {
          package_id: "pkg-1",
          delivery_ref: "DLV-2026-0001",
          revision_number: 1,
          package_status: "delivered",
          version_number: 1,
          approved_revision_no: 1,
          approved_content_sha256: "1234567890abcdef",
          deliverable_filename: "statute_fa-AF.docx",
          sha256: "abcdef9876543210",
          prepared_at: "2026-11-04T08:30:00Z",
          delivered_at: "2026-11-04T09:00:00Z",
          acknowledged_at: null,
          acknowledged_by_name: null,
        },
      ],
      lifecycle_events: [],
    };

    const onChanged = vi.fn();

    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method || "GET").toUpperCase();
      if (url.includes("/reopen-revision") && method === "POST") {
        lifecyclePayload = {
          ...lifecyclePayload,
          approval_is_current: false,
          needs_reapproval: true,
          document: {
            ...lifecyclePayload.document,
            workflow_status: "in_translation",
            lifecycle: {
              ...lifecyclePayload.document.lifecycle!,
              stage: "revision",
              in_revision_cycle: true,
            },
          },
        };
        return jsonResponse(lifecyclePayload);
      }
      return jsonResponse(lifecyclePayload);
    }) as typeof fetch;

    render(
      <DocumentLifecycleModal
        documentId="doc-lc-1"
        currentRole="pm"
        onClose={() => undefined}
        onChanged={onChanged}
      />
    );

    expect(await screen.findByText(/Signed Off \(Rev r1\)/i)).toBeInTheDocument();
    expect(screen.getByText(/DLV-2026-0001 \(R1\)/i)).toBeInTheDocument();

    await user.type(
      screen.getByLabelText("Controlled revision reason"),
      "Client requested updated Article 2 terminology"
    );
    await user.click(screen.getByRole("button", { name: /Reopen for Controlled Revision/i }));

    expect(await screen.findByText(/Post-Delivery Revision Cycle Active/i)).toBeInTheDocument();
    expect(onChanged).toHaveBeenCalledTimes(1);
  });
});
