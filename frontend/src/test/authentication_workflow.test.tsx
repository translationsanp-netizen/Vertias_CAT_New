import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  api,
  clearStoredSession,
  getStoredSessionToken,
  normalizeApiBaseUrl,
  SESSION_STORAGE_KEY,
  setStoredSessionToken,
} from "../api/client";
import { App } from "../App";
import { formatSafeAuthError } from "../auth/AuthContext";
import { ApiClientError, type AuthMeResponse, type DashboardData, type UserRole } from "../types/cat";

const originalFetch = globalThis.fetch;

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function makeAuthMe(role: UserRole, overrides: Partial<AuthMeResponse["user"]> = {}): AuthMeResponse {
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
      ...overrides,
    },
    auth_method: "session",
    unread_notifications_count: 2,
    security_mode: {
      require_authenticated_session: true,
      dev_quick_switch_enabled: false,
    },
  };
}

const EMPTY_DASHBOARD: DashboardData = {
  kpis: {
    active_projects_count: 3,
    archived_projects_count: 0,
    active_documents_count: 5,
    my_assigned_documents_count: 2,
    pending_reviews_count: 1,
    overdue_documents_count: 0,
    total_segments: 120,
    confirmed_segments: 90,
    total_words: 1450,
    confirmed_words: 1020,
    overall_completion_pct: 75,
    open_qa_errors: 0,
    open_qa_warnings: 1,
  },
  recent_projects: [],
  recent_documents: [],
  recent_activity: [],
};

describe("Enterprise Authentication, Route Guard, RBAC & Upload Bearer Security", () => {
  beforeEach(() => {
    clearStoredSession();
    window.localStorage.clear();
    window.history.replaceState(null, "", "/");
  });

  afterEach(() => {
    clearStoredSession();
    window.localStorage.clear();
    globalThis.fetch = originalFetch;
    vi.restoreAllMocks();
  });

  it("preserves the existing authenticated app fallback for an unmatched workspace URL", async () => {
    window.history.replaceState(null, "", "/unknown-workspace-page");
    setStoredSessionToken("test_app_fallback", "2099-12-31T23:59:59+00:00");
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/api/v1/auth/me")) return jsonResponse(makeAuthMe("translator"));
      if (url.endsWith("/api/v1/dashboard")) return jsonResponse(EMPTY_DASHBOARD);
      if (url.endsWith("/api/v1/actors")) return jsonResponse({ dev_quick_switch_enabled: false, items: [] });
      return jsonResponse({});
    }) as typeof fetch;

    render(<App />);
    await screen.findByRole("heading", { name: /Localization Operations Dashboard/i });
    expect(window.location.pathname).toBe("/unknown-workspace-page");
    expect(screen.queryByText("That page does not exist")).not.toBeInTheDocument();
  });

  it("1. redirects unauthenticated visitors opening / or /dashboard to /login without flashing dashboard content", async () => {
    const requestedPaths: string[] = [];
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
      requestedPaths.push(String(input));
      return jsonResponse({ error_code: "AUTHORIZATION_DENIED" }, 401);
    }) as typeof fetch;

    render(<App />);

    await screen.findByTestId("login-page");
    expect(window.location.pathname).toBe("/login");
    expect(
      screen.queryByRole("heading", { name: /Localization Operations Dashboard/i })
    ).not.toBeInTheDocument();
    // Never fires protected /api/v1/dashboard or /api/v1/projects when unauthenticated
    expect(requestedPaths.some((p) => p.includes("/api/v1/dashboard"))).toBe(false);

    // Ensure login inputs contain zero hardcoded demo credentials
    const emailInput = screen.getByLabelText(/Email Address/i) as HTMLInputElement;
    const passwordInput = screen.getByLabelText(/^Password$/i) as HTMLInputElement;
    expect(emailInput.value).toBe("");
    expect(passwordInput.value).toBe("");
  });

  it("2 & 4. authenticates valid credentials via POST /api/v1/auth/login, fetches /api/v1/auth/me with Bearer token, and opens the dashboard", async () => {
    const user = userEvent.setup();
    const seenAuthHeaders: Record<string, string | null> = {};

    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const authHeader = new Headers(init?.headers).get("Authorization");
      seenAuthHeaders[url] = authHeader;

      if (url.endsWith("/api/v1/auth/login")) {
        const payload = JSON.parse(String(init?.body || "{}"));
        expect(payload).toEqual({
          email: "translator@tmu.local",
          password: "ValidStagingPassword!2026",
        });
        return jsonResponse({
          access_token: "tmucat_valid_bearer_token_abc123",
          token_type: "bearer",
          expires_at: "2099-12-31T23:59:59+00:00",
          user: makeAuthMe("translator").user,
        });
      }
      if (url.endsWith("/api/v1/auth/me")) {
        if (authHeader === "Bearer tmucat_valid_bearer_token_abc123") {
          return jsonResponse(makeAuthMe("translator"));
        }
        return jsonResponse({ message: "Unauthorized" }, 401);
      }
      if (url.endsWith("/api/v1/actors")) {
        return jsonResponse({ dev_quick_switch_enabled: false, items: [] });
      }
      if (url.endsWith("/api/v1/dashboard")) {
        return jsonResponse(EMPTY_DASHBOARD);
      }
      return jsonResponse({});
    }) as typeof fetch;

    render(<App />);
    await screen.findByTestId("login-page");

    // Verify show/hide password toggle works cleanly
    const pwInput = screen.getByLabelText(/^Password$/i) as HTMLInputElement;
    const toggleBtn = screen.getByTestId("toggle-password-visibility");
    expect(pwInput.type).toBe("password");
    await user.click(toggleBtn);
    expect(pwInput.type).toBe("text");
    await user.click(toggleBtn);
    expect(pwInput.type).toBe("password");

    await user.type(screen.getByLabelText(/Email Address/i), "translator@tmu.local");
    await user.type(pwInput, "ValidStagingPassword!2026");
    await user.click(screen.getByTestId("login-submit-btn"));

    await screen.findByRole("heading", { name: /Localization Operations Dashboard/i });
    expect(window.location.pathname).toBe("/dashboard");
    expect(getStoredSessionToken()).toBe("tmucat_valid_bearer_token_abc123");
    expect(seenAuthHeaders["/api/v1/auth/me"]).toBe(
      "Bearer tmucat_valid_bearer_token_abc123"
    );
    expect(seenAuthHeaders["/api/v1/dashboard"]).toBe(
      "Bearer tmucat_valid_bearer_token_abc123"
    );
    expect(screen.getByTestId("active-user-profile-btn")).toHaveTextContent(
      "Mariam Karimi"
    );
    expect(screen.getByTestId("dashboard-role-label")).toHaveTextContent("Translator");
  });

  it("3. displays a clear, sanitized error message on invalid credentials and stays on /login", async () => {
    const user = userEvent.setup();

    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
      if (String(input).endsWith("/api/v1/auth/login")) {
        return jsonResponse(
          {
            error_code: "AUTHORIZATION_DENIED",
            stage: "upload_stream",
            message: "Invalid email address or password.",
          },
          401
        );
      }
      return jsonResponse({}, 401);
    }) as typeof fetch;

    window.history.replaceState(null, "", "/login");
    render(<App />);
    await screen.findByTestId("login-page");

    await user.type(screen.getByLabelText(/Email Address/i), "translator@tmu.local");
    await user.type(screen.getByLabelText(/^Password$/i), "WrongPass123");
    await user.click(screen.getByTestId("login-submit-btn"));

    const alert = await screen.findByTestId("login-error-banner");
    expect(alert).toHaveTextContent(/Invalid email address or password/i);
    expect(window.location.pathname).toBe("/login");
    expect(getStoredSessionToken()).toBeNull();
  });

  it("5 & 12. blocks direct URL access to every protected module when unauthenticated, then redirects to the intended deep link after sign-in", async () => {
    const user = userEvent.setup();
    const protectedPaths = [
      "/dashboard",
      "/my-work",
      "/projects",
      "/projects/proj-99",
      "/projects/proj-99/documents/doc-42/editor",
      "/projects/proj-99/documents/doc-42/preview",
      "/resources/tm",
      "/resources/termbases",
      "/qa",
      "/reports",
      "/settings",
      "/admin",
    ];

    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const auth = new Headers(init?.headers).get("Authorization");
      if (url.endsWith("/api/v1/auth/login")) {
        return jsonResponse({
          access_token: "tmucat_deeplink_token",
          token_type: "bearer",
          expires_at: "2099-12-31T23:59:59+00:00",
          user: makeAuthMe("pm").user,
        });
      }
      if (auth !== "Bearer tmucat_deeplink_token") {
        return jsonResponse({ error_code: "AUTHORIZATION_DENIED" }, 401);
      }
      if (url.endsWith("/api/v1/auth/me")) return jsonResponse(makeAuthMe("pm"));
      if (url.endsWith("/api/v1/actors")) {
        return jsonResponse({ dev_quick_switch_enabled: false, items: [] });
      }
      if (url.includes("/api/v1/tms")) return jsonResponse({ items: [] });
      return jsonResponse({ items: [], total: 0 });
    }) as typeof fetch;

    for (const targetPath of protectedPaths) {
      clearStoredSession();
      window.history.replaceState(null, "", targetPath);
      const { unmount } = render(<App />);
      await screen.findByTestId("login-page");
      expect(window.location.pathname).toBe("/login");
      expect(screen.queryByLabelText("Primary Navigation")).not.toBeInTheDocument();
      unmount();
    }

    // Now deep-link directly to /resources/tm, sign in, and confirm redirect back to /resources/tm!
    window.history.replaceState(null, "", "/resources/tm");
    render(<App />);
    await screen.findByTestId("login-page");

    await user.type(screen.getByLabelText(/Email Address/i), "pm@tmu.local");
    await user.type(screen.getByLabelText(/^Password$/i), "ValidStagingPassword!2026");
    await user.click(screen.getByTestId("login-submit-btn"));

    await screen.findByRole("heading", { name: /TM Vaults/i });
    expect(window.location.pathname).toBe("/resources/tm");
  });

  it("6. displays a loading verification screen during session check and preserves a valid session across browser refresh", async () => {
    setStoredSessionToken("tmucat_persisted_refresh_token", "2099-12-31T23:59:59+00:00");
    window.history.replaceState(null, "", "/projects");

    let resolveMe!: (res: Response) => void;
    const meGate = new Promise<Response>((resolve) => {
      resolveMe = resolve;
    });

    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const auth = new Headers(init?.headers).get("Authorization");
      expect(auth).toBe("Bearer tmucat_persisted_refresh_token");
      if (url.endsWith("/api/v1/auth/me")) {
        return meGate;
      }
      if (url.endsWith("/api/v1/actors")) {
        return jsonResponse({ dev_quick_switch_enabled: false, items: [] });
      }
      if (url.includes("/api/v1/projects")) {
        return jsonResponse({ total: 0, items: [] });
      }
      return jsonResponse({});
    }) as typeof fetch;

    const { unmount } = render(<App />);

    // While /api/v1/auth/me is in flight, loading screen is shown and protected content is NOT rendered
    expect(screen.getByTestId("auth-loading-screen")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: /Projects Portfolio/i })).not.toBeInTheDocument();

    resolveMe(jsonResponse(makeAuthMe("pm")));

    await screen.findByRole("heading", { name: /Projects Portfolio/i });
    expect(window.location.pathname).toBe("/projects");

    // Simulate full browser F5 refresh: unmount and remount with new immediate 200 response
    unmount();
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/api/v1/auth/me")) return jsonResponse(makeAuthMe("pm"));
      if (url.endsWith("/api/v1/actors")) {
        return jsonResponse({ dev_quick_switch_enabled: false, items: [] });
      }
      if (url.includes("/api/v1/projects")) {
        return jsonResponse({ total: 0, items: [] });
      }
      return jsonResponse({});
    }) as typeof fetch;

    render(<App />);
    await screen.findByRole("heading", { name: /Projects Portfolio/i });
    expect(window.location.pathname).toBe("/projects");
    expect(screen.getByTestId("active-user-profile-btn")).toHaveTextContent(
      "Tariq Mansoor"
    );
  });

  it("7. clears invalid/expired sessions, redirects to /login, and displays a session-expired message", async () => {
    setStoredSessionToken("tmucat_expired_server_token", "2099-12-31T23:59:59+00:00");
    window.history.replaceState(null, "", "/dashboard");

    globalThis.fetch = vi.fn(async () =>
      jsonResponse(
        {
          error_code: "AUTHORIZATION_DENIED",
          message: "Session token is invalid, expired, or revoked.",
        },
        401
      )
    ) as typeof fetch;

    render(<App />);

    await screen.findByTestId("login-page");
    expect(window.location.pathname).toBe("/login");
    expect(getStoredSessionToken()).toBeNull();
    expect(screen.getByTestId("session-expired-banner")).toHaveTextContent(
      /session has expired/i
    );
  });

  it("8. invalidates session via POST /api/v1/auth/logout, clears storage, redirects to /login, and blocks browser Back navigation", async () => {
    const user = userEvent.setup();
    setStoredSessionToken("tmucat_active_logout_token", "2099-12-31T23:59:59+00:00");
    window.history.pushState(null, "", "/projects");
    window.history.pushState(null, "", "/dashboard");

    let logoutCalledWithHeader: string | null = null;
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const auth = new Headers(init?.headers).get("Authorization");
      if (url.endsWith("/api/v1/auth/me")) return jsonResponse(makeAuthMe("translator"));
      if (url.endsWith("/api/v1/actors")) {
        return jsonResponse({ dev_quick_switch_enabled: false, items: [] });
      }
      if (url.endsWith("/api/v1/dashboard")) return jsonResponse(EMPTY_DASHBOARD);
      if (url.endsWith("/api/v1/auth/logout")) {
        logoutCalledWithHeader = auth;
        return jsonResponse({ status: "signed_out", session_revoked: true });
      }
      return jsonResponse({});
    }) as typeof fetch;

    render(<App />);
    await screen.findByRole("heading", { name: /Localization Operations Dashboard/i });

    await user.click(screen.getByTestId("logout-btn"));

    await screen.findByTestId("login-page");
    expect(logoutCalledWithHeader).toBe("Bearer tmucat_active_logout_token");
    expect(getStoredSessionToken()).toBeNull();
    expect(window.location.pathname).toBe("/login");
    // Explicit logout must NOT show a scary session-expired banner
    expect(screen.queryByTestId("session-expired-banner")).not.toBeInTheDocument();

    // Simulate user pressing Browser Back button to return to /projects
    act(() => {
      window.history.pushState(null, "", "/projects");
      window.dispatchEvent(new PopStateEvent("popstate"));
    });

    await waitFor(() => {
      expect(window.location.pathname).toBe("/login");
    });
    expect(screen.getByTestId("login-page")).toBeInTheDocument();
    expect(
      screen.queryByRole("heading", { name: /Projects Portfolio/i })
    ).not.toBeInTheDocument();
  });

  it("9 & 10. attaches Authorization Bearer header to multipart document uploads without breaking FormData Content-Type boundary, and redirects to /login on 401 upload rejection", async () => {
    setStoredSessionToken("tmucat_upload_bearer_999", "2099-12-31T23:59:59+00:00");

    let capturedHeaders: Headers | null = null;
    let capturedBody: BodyInit | null | undefined = null;

    globalThis.fetch = vi.fn(async (_input: RequestInfo | URL, init?: RequestInit) => {
      capturedHeaders = new Headers(init?.headers);
      capturedBody = init?.body;
      return jsonResponse(
        {
          id: "doc-uploaded-1",
          project_id: "proj-1",
          source_file_version_id: "sfv-1",
          filename: "Synthetic_Dari_Contract.docx",
          version_number: 1,
          version_state: "ready",
          workflow_status: "in_translation",
          assigned_translator_id: null,
          assigned_translator_name: null,
          assigned_reviewer_id: null,
          assigned_reviewer_name: null,
          due_at: null,
          total_segments: 12,
          total_words: 140,
          confirmed_words: 0,
          completion_pct: 0,
        },
        201
      );
    }) as typeof fetch;

    const sampleFile = new File(
      [new Uint8Array([0x50, 0x4b, 0x03, 0x04])],
      "Synthetic_Dari_Contract.docx",
      {
        type: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
      }
    );

    const uploaded = await api.uploadDocument("proj-1", sampleFile, {
      translate_headers_footers: true,
      translate_footnotes: true,
      translate_comments: false,
    });

    expect(uploaded.id).toBe("doc-uploaded-1");
    expect(capturedHeaders!.get("Authorization")).toBe("Bearer tmucat_upload_bearer_999");
    // CRITICAL: manual Content-Type MUST be absent so browser fetch sets multipart/form-data; boundary=...
    expect(capturedHeaders!.get("Content-Type")).toBeNull();
    expect(capturedBody).toBeInstanceOf(FormData);
    expect(((capturedBody as unknown as FormData).get("file") as File).name).toBe(
      "Synthetic_Dari_Contract.docx"
    );

    // Scenario 10: Expired/unauthenticated upload returns 401 -> clears token & redirects open app to /login
    window.history.replaceState(null, "", "/projects/proj-1");
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/api/v1/auth/me")) return jsonResponse(makeAuthMe("translator"));
      if (url.endsWith("/api/v1/actors")) {
        return jsonResponse({ dev_quick_switch_enabled: false, items: [] });
      }
      if (url.endsWith("/api/v1/projects/proj-1")) {
        return jsonResponse({
          id: "proj-1",
          name: "Dari Legal Project",
          description: "",
          source_locale: "en-US",
          target_locale: "fa-AF",
          source_rtl: false,
          target_rtl: true,
          status: "active",
          segmentation_profile_version: "srx-default-v1",
          primary_tm_id: null,
          primary_termbase_id: null,
          active_documents_count: 0,
          superseded_versions_count: 0,
          total_versions_count: 0,
          failed_jobs_count: 0,
          total_segments: 0,
          confirmed_segments: 0,
          reviewed_segments: 0,
          total_words: 0,
          confirmed_words: 0,
          qa_open_errors: 0,
          qa_open_warnings: 0,
          completion_pct: 0,
          created_at: null,
          updated_at: null,
          qa_settings: {},
          tm_entry_count: 0,
          termbase_concept_count: 0,
          documents: [],
          version_history: [],
          recent_jobs: [],
          audit_events: [],
        });
      }
      if (url.includes("/api/v1/deliveries")) return jsonResponse({ items: [] });
      if (url.endsWith("/api/v1/projects/proj-1/documents")) {
        return jsonResponse(
          {
            error_code: "AUTHORIZATION_DENIED",
            stage: "upload_stream",
            message: "Authentication required. Provide a valid Bearer session token.",
          },
          401
        );
      }
      return jsonResponse({});
    }) as typeof fetch;

    render(<App />);
    await screen.findByText("Dari Legal Project");

    await act(async () => {
      await expect(api.uploadDocument("proj-1", sampleFile)).rejects.toThrow(
        /Authentication required/i
      );
    });

    await screen.findByTestId("login-page");
    expect(getStoredSessionToken()).toBeNull();
    expect(window.location.pathname).toBe("/login");
    expect(screen.getByTestId("session-expired-banner")).toBeInTheDocument();
  });

  it("11. enforces Role-Based Access Control in navigation and routes across Admin, PM, Translator, and Reviewer", async () => {
    const cases: Array<{
      role: UserRole;
      expectedLabel: string;
      seesAdminNav: boolean;
      canOpenAdminRoute: boolean;
    }> = [
      {
        role: "admin",
        expectedLabel: "Administrator",
        seesAdminNav: true,
        canOpenAdminRoute: true,
      },
      {
        role: "pm",
        expectedLabel: "Project Manager",
        seesAdminNav: true,
        canOpenAdminRoute: true,
      },
      {
        role: "translator",
        expectedLabel: "Translator",
        seesAdminNav: false,
        canOpenAdminRoute: false,
      },
      {
        role: "reviewer",
        expectedLabel: "Reviewer / QA",
        seesAdminNav: false,
        canOpenAdminRoute: false,
      },
    ];

    for (const c of cases) {
      setStoredSessionToken(`tmucat_role_${c.role}`, "2099-12-31T23:59:59+00:00");
      window.history.replaceState(null, "", "/dashboard");

      globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.endsWith("/api/v1/auth/me")) return jsonResponse(makeAuthMe(c.role));
        if (url.endsWith("/api/v1/actors")) {
          return jsonResponse({ dev_quick_switch_enabled: false, items: [] });
        }
        if (url.endsWith("/api/v1/dashboard")) return jsonResponse(EMPTY_DASHBOARD);
        if (url.endsWith("/api/v1/admin/users")) return jsonResponse({ items: [] });
        if (url.includes("/api/v1/activity")) return jsonResponse({ items: [] });
        if (url.endsWith("/api/v1/admin/integration-readiness")) {
          return jsonResponse({
            isolation_status: "strictly_isolated",
            production_tmu_connected: false,
            legacy_veritascat_untouched: true,
            contracts: [],
          });
        }
        if (url.endsWith("/api/v1/admin/diagnostics")) {
          return jsonResponse({
            environment: "staging",
            database_dialect: "postgresql",
            storage_backend: "r2",
            counts: {
              users: 4,
              projects: 0,
              documents: 0,
              segments: 0,
              artifacts: 0,
              missing_artifacts: 0,
              tm_entries: 0,
              terms: 0,
              failed_jobs: 0,
            },
            limits: {
              max_upload_bytes: 26214400,
              max_zip_entries: 2500,
              max_uncompressed_bytes: 104857600,
            },
          });
        }
        return jsonResponse({});
      }) as typeof fetch;

      const { unmount } = render(<App />);
      await screen.findByRole("heading", {
        name: /Localization Operations Dashboard/i,
      });
      expect(screen.getByTestId("dashboard-role-label")).toHaveTextContent(
        c.expectedLabel
      );

      const nav = screen.getByLabelText("Primary Navigation");
      if (c.seesAdminNav) {
        expect(nav).toHaveTextContent("Administration");
      } else {
        expect(nav).not.toHaveTextContent("Administration");
      }

      // Navigate directly to /admin and verify role guard
      act(() => {
        window.history.pushState(null, "", "/admin");
        window.dispatchEvent(new PopStateEvent("popstate"));
      });

      if (c.canOpenAdminRoute) {
        await screen.findByRole("heading", { name: /Enterprise Administration/i });
        if (c.role === "admin") {
          expect(
            screen.getByRole("tab", { name: /System Diagnostics/i })
          ).toBeInTheDocument();
        } else {
          expect(
            screen.queryByRole("tab", { name: /System Diagnostics/i })
          ).not.toBeInTheDocument();
        }
      } else {
        await screen.findByTestId("role-access-restricted");
        expect(
          screen.queryByRole("heading", { name: /Enterprise Administration/i })
        ).not.toBeInTheDocument();
      }

      unmount();
    }
  });

  it("13. normalizes split-domain API base URLs and attaches Bearer tokens without manual Content-Type on TMX and Glossary multipart imports", async () => {
    expect(normalizeApiBaseUrl("https://vertias-cat-staging-api.onrender.com")).toBe(
      "https://vertias-cat-staging-api.onrender.com"
    );
    expect(normalizeApiBaseUrl("https://vertias-cat-staging-api.onrender.com/")).toBe(
      "https://vertias-cat-staging-api.onrender.com"
    );
    expect(normalizeApiBaseUrl("https://vertias-cat-staging-api.onrender.com/api/v1")).toBe(
      "https://vertias-cat-staging-api.onrender.com"
    );
    expect(normalizeApiBaseUrl("https://vertias-cat-staging-api.onrender.com/api/v1/")).toBe(
      "https://vertias-cat-staging-api.onrender.com"
    );

    setStoredSessionToken("tmucat_interchange_upload_token", "2099-12-31T23:59:59+00:00");

    const seenCalls: Array<{
      url: string;
      auth: string | null;
      contentType: string | null;
      isFormData: boolean;
      conflictPolicy: FormDataEntryValue | null;
    }> = [];

    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const headers = new Headers(init?.headers);
      const fd = init?.body instanceof FormData ? init.body : null;
      seenCalls.push({
        url: String(input),
        auth: headers.get("Authorization"),
        contentType: headers.get("Content-Type"),
        isFormData: fd !== null,
        conflictPolicy: fd ? fd.get("conflict_policy") : null,
      });
      if (String(input).includes("/import-tmx")) {
        return jsonResponse({
          inserted: 4,
          updated: 1,
          exact_duplicates_skipped: 2,
          conflicts_detected: 0,
        });
      }
      return jsonResponse({ concepts_imported: 3, terms_imported: 6 });
    }) as typeof fetch;

    const tmxFile = new File(["<tmx version='1.4'><body></body></tmx>"], "memory.tmx", {
      type: "application/xml",
    });
    const csvFile = new File(["source_term,target_term\ngrant,کمک مالی\n"], "glossary.csv", {
      type: "text/csv",
    });

    const tmxReport = await api.importTmx("tm-101", tmxFile, "keep_newest");
    const glossReport = await api.importGlossary("tb-202", csvFile, "en-US", "fa-AF");

    expect(tmxReport).toEqual({
      entries_imported: 4,
      entries_updated: 1,
      duplicates_skipped: 2,
      conflicts_detected: 0,
    });
    expect(glossReport).toEqual({ concepts_imported: 3, terms_imported: 6 });

    expect(seenCalls).toHaveLength(2);
    expect(seenCalls[0]).toEqual({
      url: "/api/v1/tms/tm-101/import-tmx",
      auth: "Bearer tmucat_interchange_upload_token",
      contentType: null,
      isFormData: true,
      conflictPolicy: "overwrite_with_imported",
    });
    expect(seenCalls[1]).toEqual({
      url: "/api/v1/termbases/tb-202/import",
      auth: "Bearer tmucat_interchange_upload_token",
      contentType: null,
      isFormData: true,
      conflictPolicy: null,
    });
  });

  it("14. enforces client-side expires_at timestamp checks and synchronizes cross-tab logout (removeItem and clear)", async () => {
    // Part A: Already-expired local timestamp is purged immediately on startup
    setStoredSessionToken("tmucat_past_expiry_token", "2020-01-01T00:00:00+00:00");
    expect(getStoredSessionToken()).toBeNull();

    window.history.replaceState(null, "", "/dashboard");
    const { unmount } = render(<App />);
    await screen.findByTestId("login-page");
    expect(window.location.pathname).toBe("/login");
    expect(screen.getByTestId("session-expired-banner")).toHaveTextContent(
      /session has expired/i
    );
    unmount();

    // Part B: Active Tab A receives cross-tab logout StorageEvent from Tab B (removeItem and clear)
    setStoredSessionToken("tmucat_tab_sync_token", "2099-12-31T23:59:59+00:00");
    window.history.replaceState(null, "", "/dashboard");

    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/api/v1/auth/me")) return jsonResponse(makeAuthMe("admin"));
      if (url.endsWith("/api/v1/actors")) {
        return jsonResponse({ dev_quick_switch_enabled: false, items: [] });
      }
      if (url.endsWith("/api/v1/dashboard")) return jsonResponse(EMPTY_DASHBOARD);
      return jsonResponse({});
    }) as typeof fetch;

    const tabA = render(<App />);
    await screen.findByRole("heading", { name: /Localization Operations Dashboard/i });
    expect(getStoredSessionToken()).toBe("tmucat_tab_sync_token");

    // Simulate Tab B removing the session token in localStorage
    act(() => {
      window.localStorage.removeItem(SESSION_STORAGE_KEY);
      window.dispatchEvent(
        new StorageEvent("storage", {
          key: SESSION_STORAGE_KEY,
          oldValue: "tmucat_tab_sync_token",
          newValue: null,
        })
      );
    });

    await screen.findByTestId("login-page");
    expect(window.location.pathname).toBe("/login");
    expect(getStoredSessionToken()).toBeNull();
    tabA.unmount();

    // Part C: Simulate Tab B calling window.localStorage.clear() (key === null)
    setStoredSessionToken("tmucat_tab_clear_token", "2099-12-31T23:59:59+00:00");
    window.history.replaceState(null, "", "/dashboard");
    render(<App />);
    await screen.findByRole("heading", { name: /Localization Operations Dashboard/i });

    act(() => {
      window.localStorage.clear();
      window.dispatchEvent(new StorageEvent("storage", { key: null }));
    });

    await screen.findByTestId("login-page");
    expect(window.location.pathname).toBe("/login");
    expect(getStoredSessionToken()).toBeNull();
  });

  it("WP-2: formatSafeAuthError maps 401/403/429 uniformly without disclosing account or lockout state", () => {
    const err401 = new ApiClientError(401, {}, "Invalid email address or password.");
    const err403 = new ApiClientError(403, {}, "Deactivated");
    const err429 = new ApiClientError(429, {}, "Too many requests");
    const err503 = new ApiClientError(503, {}, "Authentication service is temporarily unavailable.");

    const msg401 = formatSafeAuthError(err401);
    expect(msg401).toBe(
      "Invalid email address or password. Please verify your credentials and try again."
    );
    expect(formatSafeAuthError(err403)).toBe(msg401);
    expect(formatSafeAuthError(err429)).toBe(msg401);
    expect(formatSafeAuthError(err503)).toBe(
      "Unable to reach the authentication service. Please try again in a moment."
    );
  });
});
