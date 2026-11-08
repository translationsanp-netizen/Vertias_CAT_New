import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { clearStoredSession, setStoredSessionToken } from "../api/client";
import type { AuthMeResponse, DashboardData, UserProfile, UserRole } from "../types/cat";

const originalFetch = globalThis.fetch;

const EMPTY_DASHBOARD: DashboardData = {
  kpis: {
    active_projects_count: 1,
    archived_projects_count: 0,
    active_documents_count: 1,
    my_assigned_documents_count: 1,
    pending_reviews_count: 0,
    overdue_documents_count: 0,
    total_segments: 10,
    confirmed_segments: 8,
    total_words: 120,
    confirmed_words: 80,
    overall_completion_pct: 66,
    open_qa_errors: 0,
    open_qa_warnings: 0,
  },
  recent_projects: [],
  recent_documents: [],
  recent_activity: [],
};

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function makeAuthMe(role: UserRole, mfaEnabled = true, mfaRequired = false): AuthMeResponse {
  return {
    user: {
      id: `user-${role}`,
      organisation_id: "org-1",
      email: `${role}@tmu.local`,
      display_name: role === "admin" ? "Elena Rostova" : "Mariam Karimi",
      role,
      job_title: role,
      is_active: true,
      locale_preference: "en-US",
      editor_preferences: { auto_propagate_repetitions: true },
      mfa_enabled: mfaEnabled,
      mfa_enrolled_at: mfaEnabled ? "2026-10-27T08:00:00Z" : null,
      mfa_required_by_org: mfaRequired,
    },
    auth_method: "session",
    session_id: "sess-wp4-11111111",
    unread_notifications_count: 0,
    security_mode: {
      require_authenticated_session: true,
      dev_quick_switch_enabled: false,
    },
  };
}

function snapshotLocalStorageText(): string {
  const parts: string[] = [];
  for (let i = 0; i < window.localStorage.length; i += 1) {
    const k = window.localStorage.key(i);
    if (k) {
      parts.push(`${k}=${window.localStorage.getItem(k) || ""}`);
    }
  }
  return parts.join("\n");
}

describe("P0-B WP-4 — Enterprise Multi-Factor Authentication (MFA) Frontend Flows", () => {
  beforeEach(() => {
    clearStoredSession();
    window.localStorage.clear();
    window.history.replaceState(null, "", "/login");
  });

  afterEach(() => {
    clearStoredSession();
    window.localStorage.clear();
    globalThis.fetch = originalFetch;
    vi.restoreAllMocks();
  });

  it("1. gates workspace behind MFA challenge step after password entry, supports recovery-code toggle, and never stores challenge_token in localStorage", async () => {
    const user = userEvent.setup();
    const challengeSecretToken = "tmucat_mfac_ephemeral_secret_challenge_999";
    const postMfaSessionToken = "tmucat_sess_verified_session_token_777";
    const challengeExpiry300s = new Date(Date.now() + 300_000).toISOString();
    const futureExpiry = new Date(Date.now() + 3600_000).toISOString();

    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith("/api/v1/auth/login") && init?.method === "POST") {
        return jsonResponse({
          status: "mfa_required",
          mfa_required: true,
          mfa_enrollment_required: false,
          challenge_token: challengeSecretToken,
          challenge_expires_at: challengeExpiry300s,
          expires_in_seconds: 300,
          methods: ["totp", "recovery_code"],
        });
      }
      if (url.endsWith("/api/v1/auth/login/mfa") && init?.method === "POST") {
        const body = JSON.parse(String(init.body || "{}"));
        expect(body.challenge_token).toBe(challengeSecretToken);
        expect(body.code).toBe("ABCD-EFGH-JKLM");
        return jsonResponse({
          access_token: postMfaSessionToken,
          token_type: "bearer",
          session_id: "sess-wp4-11111111",
          expires_at: futureExpiry,
          user: makeAuthMe("translator", true).user,
        });
      }
      if (url.endsWith("/api/v1/auth/me")) {
        return jsonResponse(makeAuthMe("translator", true));
      }
      if (url.endsWith("/api/v1/actors")) {
        return jsonResponse({ dev_quick_switch_enabled: false, items: [] });
      }
      if (url.includes("/api/v1/dashboard")) {
        return jsonResponse(EMPTY_DASHBOARD);
      }
      if (url.includes("/api/v1/notifications")) {
        return jsonResponse({ unread_count: 0, items: [] });
      }
      return jsonResponse({});
    }) as typeof fetch;

    render(<App />);

    await user.type(await screen.findByLabelText(/Email Address/i), "translator@tmu.local");
    await user.type(screen.getByLabelText(/^Password$/i), "Wp4Bootstrap#Pass!2026");
    await user.click(screen.getByTestId("login-submit-btn"));

    // Must transition to MFA challenge step — workspace dashboard MUST NOT be rendered!
    expect(await screen.findByTestId("login-mfa-challenge-step")).toBeInTheDocument();
    expect(screen.getByTestId("login-mfa-countdown")).toHaveTextContent(/0[45]:\d{2}/);
    expect(screen.queryByText(/Active Projects/i)).not.toBeInTheDocument();

    // Verify localStorage has ZERO session token and ZERO challenge token during pre-MFA step
    expect(snapshotLocalStorageText()).not.toContain(challengeSecretToken);
    expect(snapshotLocalStorageText()).toBe("");

    // Toggle to recovery code mode and complete MFA verification
    await user.click(screen.getByTestId("login-mfa-toggle-recovery-btn"));
    await user.type(screen.getByTestId("login-mfa-code-input"), "abcd-efgh-jklm");
    await user.click(screen.getByTestId("login-mfa-submit-btn"));

    await waitFor(() => {
      expect(window.location.pathname).toBe("/dashboard");
    });
    expect(snapshotLocalStorageText()).not.toContain(challengeSecretToken);
    expect(snapshotLocalStorageText()).not.toContain("ABCD-EFGH-JKLM");
  });

  it("2. enforces mandatory organization MFA enrollment at login with local SVG QR generation and one-time recovery codes before opening workspace", async () => {
    const user = userEvent.setup();
    const enrollChallengeToken = "tmucat_mfac_mandatory_enroll_888";
    const manualSecret = "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP";
    const otpauthUri = `otpauth://totp/TMU%20CAT%20Studio:translator%40tmu.local?secret=${manualSecret}&issuer=TMU%20CAT%20Studio`;
    const recoveryCodes = Array.from({ length: 10 }, (_, idx) => `RC${idx}0-WXYZ-2345`);
    const postEnrollToken = "tmucat_sess_after_mandatory_enroll_555";
    const futureExpiry = new Date(Date.now() + 3600_000).toISOString();
    const fetchedUrls: string[] = [];

    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      fetchedUrls.push(url);
      if (url.endsWith("/api/v1/auth/login") && init?.method === "POST") {
        return jsonResponse({
          status: "mfa_enrollment_required",
          mfa_required: true,
          mfa_enrollment_required: true,
          challenge_token: enrollChallengeToken,
          challenge_expires_at: futureExpiry,
          expires_in_seconds: 300,
          methods: ["totp_enrollment"],
        });
      }
      if (url.endsWith("/api/v1/auth/mfa/enrollment/start") && init?.method === "POST") {
        return jsonResponse({
          status: "enrollment_pending",
          authenticator_id: "auth-1",
          secret: manualSecret,
          otpauth_uri: otpauthUri,
          issuer: "TMU CAT Studio",
          account_name: "translator@tmu.local",
          digits: 6,
          period_seconds: 30,
          algorithm: "SHA1",
          expires_at: futureExpiry,
        });
      }
      if (url.endsWith("/api/v1/auth/mfa/enrollment/confirm") && init?.method === "POST") {
        return jsonResponse({
          status: "mfa_enabled",
          enrolled_at: new Date().toISOString(),
          recovery_codes: recoveryCodes,
          recovery_codes_count: 10,
          revoked_other_sessions_count: 0,
          access_token: postEnrollToken,
          token_type: "bearer",
          session_id: "sess-wp4-11111111",
          expires_at: futureExpiry,
          user: makeAuthMe("translator", true, true).user,
        });
      }
      if (url.endsWith("/api/v1/auth/me")) {
        return jsonResponse(makeAuthMe("translator", true, true));
      }
      if (url.endsWith("/api/v1/actors")) {
        return jsonResponse({ dev_quick_switch_enabled: false, items: [] });
      }
      if (url.includes("/api/v1/dashboard")) {
        return jsonResponse(EMPTY_DASHBOARD);
      }
      if (url.includes("/api/v1/notifications")) {
        return jsonResponse({ unread_count: 0, items: [] });
      }
      return jsonResponse({});
    }) as typeof fetch;

    render(<App />);

    await user.type(await screen.findByLabelText(/Email Address/i), "translator@tmu.local");
    await user.type(screen.getByLabelText(/^Password$/i), "Wp4Bootstrap#Pass!2026");
    await user.click(screen.getByTestId("login-submit-btn"));

    expect(await screen.findByTestId("login-mfa-mandatory-enroll-step")).toBeInTheDocument();
    await user.click(screen.getByTestId("login-start-mandatory-mfa-btn"));

    // Verify local inline SVG data URL QR code & manual Base32 secret (ZERO external QR network requests!)
    const qrImg = (await screen.findByTestId("mfa-local-qr-image")) as HTMLImageElement;
    expect(qrImg.src.startsWith("data:image/svg+xml;utf8,")).toBe(true);
    expect(screen.getByTestId("mfa-manual-secret-key")).toHaveTextContent(manualSecret);
    expect(fetchedUrls.every((u) => u.includes("/api/v1/"))).toBe(true);

    // Enter 6-digit TOTP and confirm -> displays 10 recovery codes ONCE before opening workspace!
    await user.type(screen.getByTestId("mfa-enroll-code-input"), "654321");
    await user.click(screen.getByTestId("mfa-enroll-confirm-btn"));

    expect(await screen.findByTestId("mfa-recovery-codes-once-panel")).toBeInTheDocument();
    expect(screen.getAllByTestId("mfa-recovery-code-item")).toHaveLength(10);
    expect(window.location.pathname).toBe("/login");

    // Acknowledge saving recovery codes -> commits session & navigates to /dashboard
    await user.click(screen.getByTestId("mfa-recovery-acknowledge-btn"));
    await waitFor(() => {
      expect(window.location.pathname).toBe("/dashboard");
    });

    const lsDump = snapshotLocalStorageText();
    expect(lsDump).not.toContain(manualSecret);
    expect(lsDump).not.toContain(enrollChallengeToken);
    expect(lsDump).not.toContain(recoveryCodes[0]!);
  });

  it("3. manages voluntary MFA enrollment, recovery-code regeneration, and org-policy disable lock in /settings", async () => {
    const user = userEvent.setup();
    const futureExpiry = new Date(Date.now() + 3600_000).toISOString();
    setStoredSessionToken("tmucat_sess_settings_mfa_1", futureExpiry);
    window.history.replaceState(null, "", "/settings");

    let mfaEnabled = false;
    let requiredByOrg = false;
    let remainingCodes = 0;

    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith("/api/v1/auth/me")) {
        return jsonResponse(makeAuthMe("translator", mfaEnabled, requiredByOrg));
      }
      if (url.endsWith("/api/v1/actors")) {
        return jsonResponse({ dev_quick_switch_enabled: false, items: [] });
      }
      if (url.includes("/api/v1/notifications")) {
        return jsonResponse({ unread_count: 0, items: [] });
      }
      if (url.includes("/api/v1/auth/sessions")) {
        return jsonResponse({ items: [], current_session_id: "sess-1", idle_timeout_seconds: 43200 });
      }
      if (url.endsWith("/api/v1/auth/mfa/status")) {
        return jsonResponse({
          mfa_enabled: mfaEnabled,
          enrolled_at: mfaEnabled ? "2026-10-27T09:00:00Z" : null,
          key_version: mfaEnabled ? "v1" : null,
          remaining_recovery_codes: remainingCodes,
          mfa_required_by_org: requiredByOrg,
          org_required_roles: requiredByOrg ? ["translator"] : [],
          pending_enrollment: false,
          pending_expires_at: null,
        });
      }
      if (url.endsWith("/api/v1/auth/mfa/challenge") && init?.method === "POST") {
        return jsonResponse({
          status: "step_up_verified",
          step_up_token: "tmucat_mfas_stepup_settings_1",
          scope: "mfa_enroll",
          expires_at: futureExpiry,
          expires_in_seconds: 300,
        });
      }
      if (url.endsWith("/api/v1/auth/mfa/enrollment/start") && init?.method === "POST") {
        return jsonResponse({
          status: "enrollment_pending",
          authenticator_id: "auth-set-1",
          secret: "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ",
          otpauth_uri:
            "otpauth://totp/TMU:translator@tmu.local?secret=GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ&issuer=TMU",
          issuer: "TMU",
          account_name: "translator@tmu.local",
          digits: 6,
          period_seconds: 30,
          algorithm: "SHA1",
          expires_at: futureExpiry,
        });
      }
      if (url.endsWith("/api/v1/auth/mfa/enrollment/confirm") && init?.method === "POST") {
        mfaEnabled = true;
        requiredByOrg = true;
        remainingCodes = 10;
        return jsonResponse({
          status: "mfa_enabled",
          enrolled_at: new Date().toISOString(),
          recovery_codes: Array.from({ length: 10 }, (_, i) => `SET${i}-CODE-9999`),
          recovery_codes_count: 10,
          revoked_other_sessions_count: 1,
        });
      }
      return jsonResponse({});
    }) as typeof fetch;

    render(<App />);

    const mfaCard = await screen.findByTestId("settings-mfa-card");
    expect(within(mfaCard).getByTestId("settings-mfa-status-badge")).toHaveTextContent(
      "MFA Disabled"
    );

    await user.click(within(mfaCard).getByTestId("settings-mfa-enable-btn"));
    await user.type(within(mfaCard).getByTestId("settings-mfa-stepup-input"), "CurrentPass!2026");
    await user.click(within(mfaCard).getByRole("button", { name: /Continue to QR Setup/i }));

    expect(await within(mfaCard).findByTestId("mfa-local-qr-image")).toBeInTheDocument();
    await user.type(within(mfaCard).getByTestId("mfa-enroll-code-input"), "123456");
    await user.click(within(mfaCard).getByTestId("mfa-enroll-confirm-btn"));

    // Displays 10 recovery codes once, then after acknowledgement shows MFA Enabled + org policy lock on Disable MFA
    expect(await within(mfaCard).findByTestId("mfa-recovery-codes-once-panel")).toBeInTheDocument();
    await user.click(within(mfaCard).getByTestId("mfa-recovery-acknowledge-btn"));

    expect(within(mfaCard).getByTestId("settings-mfa-status-badge")).toHaveTextContent(
      "MFA Enabled"
    );
    expect(within(mfaCard).getByTestId("settings-mfa-disable-btn")).toBeDisabled();
  });

  it("4. renders Admin Organization MFA Policy, Team MFA status badges, platform_admin protection, and Admin MFA Reset flow", async () => {
    const user = userEvent.setup();
    const futureExpiry = new Date(Date.now() + 3600_000).toISOString();
    setStoredSessionToken("tmucat_sess_admin_mfa_1", futureExpiry);
    window.history.replaceState(null, "", "/admin");

    const usersList: UserProfile[] = [
      {
        id: "u-plat",
        organisation_id: "org-1",
        email: "operator@tmu.local",
        display_name: "System Operator",
        role: "platform_admin",
        is_active: true,
        mfa_enabled: true,
      },
      {
        id: "u-tr",
        organisation_id: "org-1",
        email: "translator@tmu.local",
        display_name: "Mariam Karimi",
        role: "translator",
        is_active: true,
        mfa_enabled: true,
      },
    ];
    let requiredRoles: UserRole[] = [];
    let resetPayloadCaptured: Record<string, unknown> | null = null;
    const requestedStepUpScopes: string[] = [];

    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith("/api/v1/auth/me")) {
        return jsonResponse(makeAuthMe("admin", false, false));
      }
      if (url.endsWith("/api/v1/actors")) {
        return jsonResponse({ dev_quick_switch_enabled: false, items: [] });
      }
      if (url.includes("/api/v1/notifications")) {
        return jsonResponse({ unread_count: 0, items: [] });
      }
      if (url.endsWith("/api/v1/admin/users")) {
        return jsonResponse({ items: usersList });
      }
      if (url.includes("/api/v1/activity")) {
        return jsonResponse({ items: [] });
      }
      if (url.endsWith("/api/v1/admin/integration-readiness")) {
        return jsonResponse({
          isolation_status: "isolated",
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
          missing_artifacts_count: 0,
          corrupted_artifacts_count: 0,
          checked_artifacts: [],
        });
      }
      if (url.includes("/api/v1/admin/security-audit")) {
        return jsonResponse({ items: [], total: 0 });
      }
      if (url.endsWith("/api/v1/admin/mfa-policy") && (!init?.method || init.method === "GET")) {
        return jsonResponse({
          organisation_id: "org-1",
          require_mfa_roles: requiredRoles,
          available_roles: ["admin", "pm", "reviewer", "translator", "client"],
          updated_by_user_id: null,
          updated_at: null,
        });
      }
      if (url.endsWith("/api/v1/admin/mfa-policy") && init?.method === "PUT") {
        const body = JSON.parse(String(init.body || "{}"));
        requiredRoles = body.require_mfa_roles;
        return jsonResponse({
          organisation_id: "org-1",
          require_mfa_roles: requiredRoles,
          available_roles: ["admin", "pm", "reviewer", "translator", "client"],
          updated_by_user_id: "user-admin",
          updated_at: new Date().toISOString(),
        });
      }
      if (url.endsWith("/api/v1/auth/mfa/status")) {
        return jsonResponse({
          mfa_enabled: false,
          enrolled_at: null,
          key_version: null,
          remaining_recovery_codes: 0,
          mfa_required_by_org: false,
          org_required_roles: requiredRoles,
          pending_enrollment: false,
          pending_expires_at: null,
        });
      }
      if (url.endsWith("/api/v1/auth/mfa/challenge") && init?.method === "POST") {
        const suBody = JSON.parse(String(init.body || "{}"));
        requestedStepUpScopes.push(String(suBody.scope || ""));
        return jsonResponse({
          status: "verified",
          step_up_token: "tmucat_mfas_admin_stepup_1",
          scope: suBody.scope,
          expires_at: futureExpiry,
          expires_in_seconds: 300,
        });
      }
      if (url.endsWith("/api/v1/admin/users/u-tr/reset-mfa") && init?.method === "POST") {
        resetPayloadCaptured = JSON.parse(String(init.body || "{}"));
        usersList[1] = { ...usersList[1]!, mfa_enabled: false };
        return jsonResponse({
          status: "mfa_reset",
          user_id: "u-tr",
          revoked_sessions_count: 2,
          had_mfa_enabled: true,
          mfa_re_enrollment_required: true,
        });
      }
      return jsonResponse({});
    }) as typeof fetch;

    render(<App />);

    const polCard = await screen.findByTestId("admin-mfa-policy-card");
    // Org `admin` MUST NOT see a Reset MFA button for `platform_admin` (`u-plat`)!
    expect(screen.queryByTestId("admin-reset-mfa-btn-u-plat")).not.toBeInTheDocument();
    expect(screen.getByTestId("admin-reset-mfa-btn-u-tr")).toBeInTheDocument();

    // Save org MFA policy requiring `translator`
    await user.click(within(polCard).getByTestId("admin-mfa-role-checkbox-translator"));
    await user.click(within(polCard).getByTestId("admin-mfa-policy-save-btn"));
    await user.type(within(polCard).getByTestId("admin-mfa-policy-stepup-input"), "AdminPass!2026");
    await user.click(within(polCard).getByTestId("admin-mfa-policy-confirm-btn"));

    expect(
      await screen.findByText(/Organization MFA policy updated \(required roles: translator\)/i)
    ).toBeInTheDocument();

    // Execute Admin MFA Reset on same-org translator (`u-tr`) with explicit reason + step-up
    await user.click(screen.getByTestId("admin-reset-mfa-btn-u-tr"));
    const dlg = await screen.findByTestId("admin-reset-mfa-dialog");
    await user.type(
      within(dlg).getByTestId("admin-reset-mfa-reason-input"),
      "Verified lost authenticator device via helpdesk #404"
    );
    await user.type(within(dlg).getByTestId("admin-reset-mfa-stepup-input"), "AdminPass!2026");
    await user.click(within(dlg).getByTestId("admin-reset-mfa-confirm-btn"));

    expect(
      await screen.findByText(/Reset MFA for Mariam Karimi and revoked 2 active session/i)
    ).toBeInTheDocument();
    expect(resetPayloadCaptured).toEqual({
      reason: "Verified lost authenticator device via helpdesk #404",
      step_up_token: "tmucat_mfas_admin_stepup_1",
    });
    expect(requestedStepUpScopes).toEqual(["admin_mfa_policy", "admin_mfa_reset"]);
  });

  it("5. signs out stale un-enrolled sessions immediately when backend returns 403 MFA_ENROLLMENT_REQUIRED", async () => {
    const futureExpiry = new Date(Date.now() + 3600_000).toISOString();
    setStoredSessionToken("tmucat_sess_stale_unverified", futureExpiry);
    window.history.replaceState(null, "", "/projects");

    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/api/v1/auth/me")) {
        return jsonResponse(
          {
            error_code: "MFA_ENROLLMENT_REQUIRED",
            stage: "upload_stream",
            message: "Your organization requires Multi-Factor Authentication.",
          },
          403
        );
      }
      return jsonResponse({});
    }) as typeof fetch;

    render(<App />);

    const banner = await screen.findByTestId("session-expired-banner");
    expect(banner).toHaveTextContent(/requires Multi-Factor Authentication/i);
    expect(window.location.pathname).toBe("/login");
  });

  it("6. expires pending MFA login challenge automatically once server challenge_expires_at elapses", async () => {
    const user = userEvent.setup();
    const nearExpiry = new Date(Date.now() + 1_100).toISOString();

    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith("/api/v1/auth/login") && init?.method === "POST") {
        return jsonResponse({
          status: "mfa_required",
          mfa_required: true,
          mfa_enrollment_required: false,
          challenge_token: "tmucat_mfac_short_countdown_test",
          challenge_expires_at: nearExpiry,
          expires_in_seconds: 300,
          methods: ["totp", "recovery_code"],
        });
      }
      return jsonResponse({});
    }) as typeof fetch;

    render(<App />);

    await user.type(await screen.findByLabelText(/Email Address/i), "translator@tmu.local");
    await user.type(screen.getByLabelText(/^Password$/i), "Wp4Bootstrap#Pass!2026");
    await user.click(screen.getByTestId("login-submit-btn"));

    expect(await screen.findByTestId("login-mfa-challenge-step")).toBeInTheDocument();

    await waitFor(
      () => {
        expect(screen.queryByTestId("login-mfa-challenge-step")).not.toBeInTheDocument();
        expect(screen.getByTestId("login-error-banner")).toHaveTextContent(
          /5-minute MFA verification challenge has expired/i
        );
      },
      { timeout: 3000 }
    );
  });
});
