import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { clearStoredSession, setStoredSessionToken } from "../api/client";
import { canRoleAccessPath, resolvePostLoginDestination } from "../auth/AuthContext";
import { isOrgAdminRole, isOrgManagerRole } from "../types/cat";
import type { AuthMeResponse, UserProfile, UserRole } from "../types/cat";

const originalFetch = globalThis.fetch;

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function makeAuthMe(role: UserRole): AuthMeResponse {
  const names: Record<UserRole, string> = {
    platform_admin: "System Operator",
    admin: "Elena Rostova",
    pm: "Tariq Mansoor",
    reviewer: "Dr. Farhad Rahimi",
    translator: "Mariam Karimi",
    client: "Nadia Wardak",
  };
  return {
    user: {
      id: `user-${role}`,
      organisation_id: "org-1",
      email: `${role}@tmu.local`,
      display_name: names[role],
      role,
      job_title: role,
      is_active: true,
      locale_preference: "en-US",
      editor_preferences: { auto_propagate_repetitions: true },
    },
    auth_method: "session",
    session_id: "sess-current-11111111",
    unread_notifications_count: 0,
    security_mode: {
      require_authenticated_session: true,
      dev_quick_switch_enabled: false,
    },
  };
}

const DIRECTORY_USERS: UserProfile[] = [
  {
    id: "u-op",
    organisation_id: "org-1",
    email: "operator@tmu.local",
    display_name: "System Operator",
    role: "platform_admin",
    is_active: true,
  },
  {
    id: "u-ad",
    organisation_id: "org-1",
    email: "admin@tmu.local",
    display_name: "Elena Rostova",
    role: "admin",
    is_active: true,
  },
  {
    id: "u-tr",
    organisation_id: "org-1",
    email: "translator@tmu.local",
    display_name: "Mariam Karimi",
    role: "translator",
    is_active: true,
  },
];

describe("P0-B WP-1 — Platform Admin UI Parity, Session Management & Security Audit UI", () => {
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

  it("grants platform_admin route-access parity with admin across /admin, /handover, /deliveries, /reports, and /reviews", () => {
    expect(isOrgAdminRole("platform_admin")).toBe(true);
    expect(isOrgAdminRole("admin")).toBe(true);
    expect(isOrgAdminRole("pm")).toBe(false);
    expect(isOrgManagerRole("platform_admin")).toBe(true);

    for (const path of ["/admin", "/handover", "/deliveries", "/reports", "/reviews"]) {
      expect(canRoleAccessPath(path, "platform_admin")).toBe(true);
      expect(canRoleAccessPath(path, "admin")).toBe(true);
      expect(resolvePostLoginDestination(path, "platform_admin")).toBe(path);
    }

    expect(canRoleAccessPath("/admin", "translator")).toBe(false);
    expect(canRoleAccessPath("/admin", "client")).toBe(false);
    expect(resolvePostLoginDestination("/admin", "translator")).toBe("/dashboard");
    expect(resolvePostLoginDestination("/admin", "client")).toBe("/handover");
  });

  it("renders full same-org Admin governance, System Diagnostics, Session Revocation, and Security Audit tabs for platform_admin", async () => {
    const user = userEvent.setup();
    setStoredSessionToken("tmucat_op_session", "2099-12-31T23:59:59+00:00");
    window.history.replaceState(null, "", "/admin");

    const revokedTargets: string[] = [];

    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith("/api/v1/auth/me")) return jsonResponse(makeAuthMe("platform_admin"));
      if (url.endsWith("/api/v1/actors")) {
        return jsonResponse({ dev_quick_switch_enabled: false, items: [] });
      }
      if (url.endsWith("/api/v1/admin/users")) {
        return jsonResponse({ items: DIRECTORY_USERS });
      }
      if (url.includes("/api/v1/activity")) {
        return jsonResponse({ items: [] });
      }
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
          operational_warnings: [],
          artifact_integrity: {
            total_registered: 4,
            verified_sha256_ok: 4,
            remote_head_ok: 0,
            missing_files: [],
            corrupted_files: [],
          },
          security_limits: {
            max_upload_bytes: 26214400,
            max_zip_entries: 2500,
            max_uncompressed_bytes: 104857600,
            max_compression_ratio: 100,
          },
        });
      }
      if (url.includes("/api/v1/admin/security-audit")) {
        return jsonResponse({
          items: [
            {
              id: "sec-ev-1",
              organisation_id: "org-1",
              event_type: "auth.login.succeeded",
              outcome: "success",
              user_id: "u-tr",
              user_display_name: "Mariam Karimi",
              user_email: "translator@tmu.local",
              actor_id: "u-tr",
              actor_display_name: "Mariam Karimi",
              actor_role: "translator",
              session_id: "sess-1",
              email_hmac: "aaaa",
              ip_hmac: "bbbb",
              ip_masked: "203.0.113.0/24",
              user_agent_summary: "Mozilla/5.0",
              metadata: {},
              created_at: "2026-11-05T08:00:00Z",
            },
          ],
          total: 1,
          limit: 80,
          offset: 0,
        });
      }
      if (url.endsWith("/api/v1/admin/users/u-tr/revoke-sessions") && init?.method === "POST") {
        revokedTargets.push("u-tr");
        return jsonResponse({
          status: "revoked",
          user_id: "u-tr",
          revoked_count: 2,
          revoked_reason: "admin_revoked_sessions",
        });
      }
      return jsonResponse({});
    }) as typeof fetch;

    render(<App />);

    await screen.findByRole("heading", { name: /Enterprise Administration/i });

    // `platform_admin` sees Provision Team Member, System Diagnostics tab, and Security Audit tab
    expect(screen.getByText(/Provision Team Member/i)).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: /System Diagnostics/i })).toBeInTheDocument();
    const secTab = screen.getByRole("tab", { name: /Security Audit/i });
    expect(secTab).toBeInTheDocument();

    // `platform_admin` can govern all same-org users including `platform_admin` role option
    const opSelect = (await screen.findByLabelText(
      "Role for System Operator"
    )) as HTMLSelectElement;
    expect(within(opSelect).getByRole("option", { name: "platform_admin" })).toBeInTheDocument();

    // Admin session revocation button invokes `POST /api/v1/admin/users/{id}/revoke-sessions`
    await user.click(screen.getByLabelText("Revoke sessions for Mariam Karimi"));
    await waitFor(() => expect(revokedTargets).toEqual(["u-tr"]));
    expect(
      await screen.findByText(/Revoked 2 active session\(s\) for Mariam Karimi/i)
    ).toBeInTheDocument();

    // Security Audit tab displays same-org security events with masked IP
    await user.click(secTab);
    const panel = await screen.findByTestId("admin-security-audit-panel");
    expect(within(panel).getByText("auth.login.succeeded")).toBeInTheDocument();
    expect(within(panel).getByText("203.0.113.0/24")).toBeInTheDocument();
  });

  it("protects platform_admin rows from tenant admin mutation and hides Security Audit / Diagnostics tabs from pm", async () => {
    setStoredSessionToken("tmucat_ad_session", "2099-12-31T23:59:59+00:00");
    window.history.replaceState(null, "", "/admin");

    let activeRole: UserRole = "admin";
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/api/v1/auth/me")) return jsonResponse(makeAuthMe(activeRole));
      if (url.endsWith("/api/v1/actors")) {
        return jsonResponse({ dev_quick_switch_enabled: false, items: [] });
      }
      if (url.endsWith("/api/v1/admin/users")) {
        return jsonResponse({ items: DIRECTORY_USERS });
      }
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
          storage_backend: "local",
          operational_warnings: [],
          artifact_integrity: {
            total_registered: 0,
            verified_sha256_ok: 0,
            missing_files: [],
            corrupted_files: [],
          },
          security_limits: {
            max_upload_bytes: 26214400,
            max_zip_entries: 2500,
            max_uncompressed_bytes: 104857600,
            max_compression_ratio: 100,
          },
        });
      }
      if (url.includes("/api/v1/admin/security-audit")) {
        return jsonResponse({ items: [], total: 0, limit: 80, offset: 0 });
      }
      return jsonResponse({});
    }) as typeof fetch;

    const { unmount } = render(<App />);
    await screen.findByRole("heading", { name: /Enterprise Administration/i });

    // Tenant `admin` can govern `Mariam Karimi` (`translator`), but `System Operator` (`platform_admin`) is read-only
    expect(await screen.findByText(/Protected operator/i)).toBeInTheDocument();
    expect(screen.queryByLabelText("Role for System Operator")).not.toBeInTheDocument();
    expect(screen.getByLabelText("Role for Mariam Karimi")).toBeInTheDocument();
    unmount();

    // Now render `/admin` as `pm`: neither `System Diagnostics` nor `Security Audit` tabs are exposed
    activeRole = "pm";
    window.history.replaceState(null, "", "/admin");
    render(<App />);
    await screen.findByRole("heading", { name: /Enterprise Administration/i });
    expect(screen.queryByRole("tab", { name: /Security Audit/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("tab", { name: /System Diagnostics/i })).not.toBeInTheDocument();
  });

  it("allows users in /settings to inspect active sessions, revoke one session, and revoke all other sessions", async () => {
    const user = userEvent.setup();
    setStoredSessionToken("tmucat_tr_session", "2099-12-31T23:59:59+00:00");
    window.history.replaceState(null, "", "/settings");

    let mockSessions = [
      {
        id: "sess-current-11111111",
        user_id: "user-translator",
        organisation_id: "org-1",
        is_current: true,
        status: "active",
        ip_masked: "203.0.113.0/24",
        user_agent_summary: "Firefox/132.0 Workstation",
        created_at: "2026-11-05T07:00:00Z",
        last_active_at: "2026-11-05T08:00:00Z",
        idle_expires_at: "2026-11-05T20:00:00Z",
        expires_at: "2026-11-12T07:00:00Z",
        revoked_at: null,
        revoked_reason: null,
      },
      {
        id: "sess-tablet-22222222",
        user_id: "user-translator",
        organisation_id: "org-1",
        is_current: false,
        status: "active",
        ip_masked: "198.51.100.0/24",
        user_agent_summary: "MobileSafari/18.0",
        created_at: "2026-11-05T06:00:00Z",
        last_active_at: "2026-11-05T07:30:00Z",
        idle_expires_at: "2026-11-05T19:30:00Z",
        expires_at: "2026-11-12T06:00:00Z",
        revoked_at: null,
        revoked_reason: null,
      },
      {
        id: "sess-laptop-33333333",
        user_id: "user-translator",
        organisation_id: "org-1",
        is_current: false,
        status: "active",
        ip_masked: "192.0.2.0/24",
        user_agent_summary: "Chrome/131.0 Laptop",
        created_at: "2026-11-05T05:00:00Z",
        last_active_at: "2026-11-05T07:10:00Z",
        idle_expires_at: "2026-11-05T19:10:00Z",
        expires_at: "2026-11-12T05:00:00Z",
        revoked_at: null,
        revoked_reason: null,
      },
    ];

    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith("/api/v1/auth/me")) return jsonResponse(makeAuthMe("translator"));
      if (url.endsWith("/api/v1/actors")) {
        return jsonResponse({ dev_quick_switch_enabled: false, items: [] });
      }
      if (url.endsWith("/api/v1/auth/sessions")) {
        return jsonResponse({
          items: mockSessions,
          current_session_id: "sess-current-11111111",
          idle_timeout_seconds: 43200,
        });
      }
      if (
        url.endsWith("/api/v1/auth/sessions/sess-tablet-22222222") &&
        init?.method === "DELETE"
      ) {
        mockSessions = mockSessions.filter((s) => s.id !== "sess-tablet-22222222");
        return jsonResponse({
          status: "revoked",
          session_id: "sess-tablet-22222222",
          session_revoked: true,
          is_current: false,
        });
      }
      if (url.endsWith("/api/v1/auth/sessions/revoke-others") && init?.method === "POST") {
        const before = mockSessions.length;
        mockSessions = mockSessions.filter((s) => s.is_current);
        return jsonResponse({
          status: "revoked_others",
          revoked_count: before - mockSessions.length,
          current_session_id: "sess-current-11111111",
        });
      }
      return jsonResponse({});
    }) as typeof fetch;

    render(<App />);
    const card = await screen.findByTestId("settings-active-sessions-card");
    expect(
      await within(card).findByText(/Active Authenticated Sessions \(3\)/i)
    ).toBeInTheDocument();
    expect(within(card).getByText("MobileSafari/18.0")).toBeInTheDocument();
    expect(within(card).getByText("Current")).toBeInTheDocument();

    // Revoke single tablet session
    await user.click(within(card).getByLabelText("Revoke session sess-tab"));
    await waitFor(() =>
      expect(within(card).getByText(/Active Authenticated Sessions \(2\)/i)).toBeInTheDocument()
    );
    expect(within(card).queryByText("MobileSafari/18.0")).not.toBeInTheDocument();

    // Sign out all remaining other sessions while keeping current session
    await user.click(within(card).getByRole("button", { name: /Sign Out Other Sessions/i }));
    await waitFor(() =>
      expect(within(card).getByText(/Active Authenticated Sessions \(1\)/i)).toBeInTheDocument()
    );
    expect(within(card).getByText("Firefox/132.0 Workstation")).toBeInTheDocument();
  });
});
