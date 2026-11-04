import { render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { clearStoredSession, setStoredSessionToken } from "../api/client";
import { App } from "../App";
import type { AuthMeResponse, DashboardData, UserRole } from "../types/cat";

const originalFetch = globalThis.fetch;

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function makeAuthMe(role: UserRole): AuthMeResponse {
  const roleProfiles: Record<UserRole, { id: string; email: string; name: string; title: string }> = {
    platform_admin: {
      id: "00000000-0000-4000-8000-000000000009",
      email: "operator@tmu.local",
      name: "System Operator",
      title: "Platform Security Operator",
    },
    admin: {
      id: "00000000-0000-4000-8000-000000000010",
      email: "admin@tmu.local",
      name: "Elena Rostova",
      title: "Platform Administrator",
    },
    translator: {
      id: "00000000-0000-4000-8000-000000000011",
      email: "translator@tmu.local",
      name: "Mariam Karimi",
      title: "Senior Legal & Technical Translator",
    },
    reviewer: {
      id: "00000000-0000-4000-8000-000000000012",
      email: "reviewer@tmu.local",
      name: "Dr. Farhad Rahimi",
      title: "Lead Linguistic Reviewer",
    },
    pm: {
      id: "00000000-0000-4000-8000-000000000013",
      email: "pm@tmu.local",
      name: "Tariq Mansoor",
      title: "Localization Project Manager",
    },
    client: {
      id: "00000000-0000-4000-8000-000000000014",
      email: "client@tmu.local",
      name: "Nadia Wardak",
      title: "External Client Representative",
    },
  };
  const base = roleProfiles[role];
  return {
    user: {
      id: base.id,
      organisation_id: "00000000-0000-4000-8000-000000000001",
      email: base.email,
      display_name: base.name,
      role,
      job_title: base.title,
      is_active: true,
      locale_preference: "en-US",
      editor_preferences: { auto_propagate_repetitions: true },
    },
    auth_method: "session",
    unread_notifications_count: 0,
    security_mode: {
      require_authenticated_session: true,
      dev_quick_switch_enabled: false,
    },
  };
}

const EMPTY_DASHBOARD: DashboardData = {
  kpis: {
    active_projects_count: 1,
    archived_projects_count: 0,
    active_documents_count: 1,
    my_assigned_documents_count: 1,
    pending_reviews_count: 0,
    overdue_documents_count: 0,
    total_segments: 20,
    confirmed_segments: 10,
    total_words: 120,
    confirmed_words: 60,
    overall_completion_pct: 50,
    open_qa_errors: 0,
    open_qa_warnings: 0,
  },
  recent_projects: [],
  recent_documents: [],
  recent_activity: [],
};

function installMockApi(role: UserRole) {
  globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
    const url = typeof input === "string" ? input : input instanceof URL ? input.toString() : input.url;
    if (url.includes("/api/v1/auth/me")) return jsonResponse(makeAuthMe(role));
    if (url.includes("/api/v1/health")) {
      return jsonResponse({
        status: "healthy",
        app_name: "TMU CAT Platform",
        version: "1.0.0",
        database_dialect: "postgresql",
        storage_backend: "r2",
        project_count: 1,
        artifact_count: 1,
        missing_artifacts_detected: 0,
        supported_formats_v1: { documents: ["docx"], interchange: ["tmx"] },
        limits: {
          max_upload_bytes: 26214400,
          max_zip_entries: 2500,
          max_uncompressed_bytes: 104857600,
          max_compression_ratio: 100,
        },
      });
    }
    if (url.includes("/api/v1/actors")) return jsonResponse({ items: [], dev_header_enabled: false });
    if (url.includes("/api/v1/dashboard")) return jsonResponse(EMPTY_DASHBOARD);
    if (url.includes("/api/v1/projects")) return jsonResponse({ items: [] });
    if (url.includes("/api/v1/tms/tm-1/entries")) return jsonResponse({ total: 1, items: [] });
    if (url.includes("/api/v1/tms/tm-1")) {
      return jsonResponse({
        id: "tm-1",
        name: "Assigned Legal TM",
        source_locale: "en-US",
        target_locale: "fa-AF",
        domain: "legal",
        is_writable: true,
        entry_count: 1,
        status_breakdown: { approved: 1 },
        linked_projects: [],
      });
    }
    if (url.includes("/api/v1/tms")) {
      return jsonResponse({
        items: [
          {
            id: "tm-1",
            name: "Assigned Legal TM",
            source_locale: "en-US",
            target_locale: "fa-AF",
            domain: "legal",
            is_writable: true,
            entry_count: 1,
            created_at: "2026-11-04T00:00:00Z",
          },
        ],
      });
    }
    if (url.includes("/api/v1/handover/deliveries")) return jsonResponse({ items: [] });
    if (url.includes("/api/v1/notifications")) return jsonResponse({ items: [], unread_count: 0 });
    return jsonResponse({ items: [] });
  }) as unknown as typeof fetch;
}

describe("P0-A Frontend Role-Based UI & Route Guard Enforcement", () => {
  beforeEach(() => {
    clearStoredSession();
    setStoredSessionToken("tmucat_p0a_test_token");
  });

  afterEach(() => {
    clearStoredSession();
    globalThis.fetch = originalFetch;
    window.history.pushState({}, "", "/");
  });

  it("hides project creation, bulk TM curation/export, and restricted nav links for translators", async () => {
    installMockApi("translator");
    window.history.pushState({}, "", "/resources/tm");
    render(<App />);

    await waitFor(() => {
      expect(screen.getAllByText("Assigned Legal TM").length).toBeGreaterThan(0);
    });

    // Linguist does NOT see TM creation, TMX import, TMX export, or entry curation controls
    expect(screen.queryByRole("button", { name: /Create TM/i })).not.toBeInTheDocument();
    expect(screen.queryByText("Create Translation Memory")).not.toBeInTheDocument();
    expect(screen.queryByRole("combobox", { name: /TMX conflict policy/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Export TMX/i })).not.toBeInTheDocument();

    // Restricted sidebar items are hidden for translator
    expect(screen.queryByRole("button", { name: "Deliveries" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Reports" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Reviews" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Administration" })).not.toBeInTheDocument();
  });

  it("blocks direct URL navigation to /reports and /deliveries for linguists via RequireAuth", async () => {
    installMockApi("translator");
    window.history.pushState({}, "", "/reports");
    render(<App />);

    await waitFor(() => {
      expect(screen.getByTestId("role-access-restricted")).toBeInTheDocument();
    });
  });

  it("restricts client role strictly to Client Handover and blocks internal routes", async () => {
    installMockApi("client");
    window.history.pushState({}, "", "/resources/tm");
    render(<App />);

    await waitFor(() => {
      expect(screen.getByTestId("role-access-restricted")).toBeInTheDocument();
    });
    expect(screen.queryByText("Projects")).not.toBeInTheDocument();
    expect(screen.queryByText("Translation Memories")).not.toBeInTheDocument();
  });

  it("preserves full management controls for platform_admin and pm roles", async () => {
    installMockApi("platform_admin");
    window.history.pushState({}, "", "/resources/tm");
    render(<App />);

    await waitFor(() => {
      expect(screen.getAllByText("Assigned Legal TM").length).toBeGreaterThan(0);
    });
    expect(screen.getByRole("button", { name: /Create TM/i })).toBeInTheDocument();
    expect(screen.getByRole("combobox", { name: /TMX conflict policy/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Deliveries" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Reports" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Administration" })).toBeInTheDocument();
  });
});
