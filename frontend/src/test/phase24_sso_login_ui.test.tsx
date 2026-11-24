import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as apiClient from "../api/client";
import { AuthProvider } from "../auth/AuthContext";
import { LoginPage } from "../components/LoginPage";
import { RouterProvider } from "../router";
import { ApiClientError } from "../types/cat";
import type { SsoAvailabilityDto, SsoCallbackResponse, SsoStartResponse } from "../types/cat";

/* ═══════════════════════════════════════════════════════════════════════════
   PHASE 24 — the SSO browser journey

   The backend pieces are covered by the integration suite. What these tests pin is the *journey*: that a person
   can actually reach single sign-on from the sign-in page, that the platform leaves for the provider, that the
   callback is completed by redeeming a one-shot handoff rather than by trusting a token in a URL, and that an
   MFA challenge raised by a federated sign-in is completed through the ordinary second-factor form.
   ═══════════════════════════════════════════════════════════════════════════ */

const originalFetch = globalThis.fetch;

/** An ISO instant `hours` from now. Fixtures must never hard-code a date: a fixed one eventually becomes the
 *  past, and the session store then (correctly) treats the token as expired. */
function expiresAt(hours: number): string {
  return new Date(Date.now() + hours * 3600_000).toISOString();
}
const originalLocation = window.location;

function stubLocation(url: string, assigned: string[] = []) {
  // jsdom's `location` is not writable and its `search`/`pathname` are prototype getters, so a spread of it
  // yields an object with neither. The stub is built from the parsed URL instead.
  const parsed = new URL(url, "https://cat.test");
  Object.defineProperty(window, "location", {
    configurable: true,
    writable: true,
    value: {
      href: parsed.href,
      origin: parsed.origin,
      protocol: parsed.protocol,
      host: parsed.host,
      hostname: parsed.hostname,
      port: parsed.port,
      pathname: parsed.pathname,
      search: parsed.search,
      hash: parsed.hash,
      assign: (target: string) => assigned.push(target),
      replace: (target: string) => assigned.push(target),
      reload: () => undefined,
    },
  });
  return assigned;
}

function setUrl(url: string) {
  stubLocation(url);
}

function renderLogin() {
  return render(
    <RouterProvider>
      <AuthProvider>
        <LoginPage />
      </AuthProvider>
    </RouterProvider>
  );
}

beforeEach(() => {
  globalThis.fetch = vi.fn() as unknown as typeof fetch;
  window.localStorage.clear();
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  globalThis.fetch = originalFetch;
  Object.defineProperty(window, "location", {
    configurable: true,
    writable: true,
    value: originalLocation,
  });
  window.localStorage.clear();
});

describe("Phase 24 — reaching single sign-on", () => {
  it("offers the federated option and the password form side by side", async () => {
    vi.spyOn(apiClient.api, "getAuthMe").mockRejectedValue(
      new ApiClientError(401, {}, "no session")
    );
    setUrl("/login");
    renderLogin();

    // Both are present, and the SSO path is not hidden behind a disclosure.
    expect(await screen.findByTestId("sso-form")).toBeInTheDocument();
    expect(screen.getByTestId("sso-organisation-input")).toBeInTheDocument();
    expect(screen.getByLabelText("Email Address")).toBeInTheDocument();
    expect(screen.getByLabelText("Password")).toBeInTheDocument();

    // Break-glass is stated on the form itself, where an administrator under pressure will look.
    expect(screen.getByTestId("sso-breakglass-note")).toHaveTextContent("password");
  });

  it("will not start a federated sign-in without a workspace slug", async () => {
    vi.spyOn(apiClient.api, "getAuthMe").mockRejectedValue(
      new ApiClientError(401, {}, "no session")
    );
    const startSpy = vi.spyOn(apiClient.api, "startSso");
    setUrl("/login");
    renderLogin();

    const submit = await screen.findByTestId("sso-submit-btn");
    // Disabled until a slug is given: an empty request would be a round trip that can only fail.
    expect(submit).toBeDisabled();
    await userEvent.setup().type(screen.getByTestId("sso-organisation-input"), "acme");
    expect(submit).toBeEnabled();
    expect(startSpy).not.toHaveBeenCalled();
  });

  it("sends the browser to the provider, never handing it a token", async () => {
    vi.spyOn(apiClient.api, "getAuthMe").mockRejectedValue(
      new ApiClientError(401, {}, "no session")
    );
    const assigned = stubLocation("/login");
    const start: SsoStartResponse = {
      authorization_url: "https://idp.example.com/authorize?state=abc&code_challenge=xyz",
      state: "abc",
      expires_at: expiresAt(1),
      display_name: "Acme Okta",
    };
    const startSpy = vi.spyOn(apiClient.api, "startSso").mockResolvedValue(start);

    renderLogin();
    const user = userEvent.setup();
    await user.type(await screen.findByTestId("sso-organisation-input"), "acme");
    await user.click(screen.getByTestId("sso-submit-btn"));

    await waitFor(() => expect(startSpy).toHaveBeenCalledTimes(1));
    expect(startSpy.mock.calls[0][0].organisation_slug).toBe("acme");
    // A full navigation to the provider's origin — the only correct way to leave for another site.
    expect(assigned).toEqual([start.authorization_url]);
    // The browser was given a URL and nothing else: no code, no verifier, no secret.
    expect(assigned[0]).not.toContain("client_secret");
    expect(assigned[0]).not.toContain("code_verifier");
  });

  it("shows a start failure without losing the password option", async () => {
    vi.spyOn(apiClient.api, "getAuthMe").mockRejectedValue(
      new ApiClientError(401, {}, "no session")
    );
    vi.spyOn(apiClient.api, "startSso").mockRejectedValue(
      new ApiClientError(
        409,
        { message: "This identity provider is disabled." },
        "conflict"
      )
    );
    setUrl("/login");
    renderLogin();

    const user = userEvent.setup();
    await user.type(await screen.findByTestId("sso-organisation-input"), "acme");
    await user.click(screen.getByTestId("sso-submit-btn"));

    expect(await screen.findByTestId("sso-error-banner")).toHaveTextContent(
      "This identity provider is disabled."
    );
    // The password form is untouched: a broken provider must never be a locked door.
    expect(screen.getByLabelText("Password")).toBeInTheDocument();
  });

  it("tells the person their workspace uses SSO once the slug is recognised", async () => {
    vi.spyOn(apiClient.api, "getAuthMe").mockRejectedValue(
      new ApiClientError(401, {}, "no session")
    );
    const availability: SsoAvailabilityDto = {
      available: true,
      provider_key: "acme-okta",
      display_name: "Acme Okta",
      requires_provider_key: false,
    };
    vi.spyOn(apiClient.api, "getSsoAvailability").mockResolvedValue(availability);
    setUrl("/login");
    renderLogin();

    await userEvent.setup().type(screen.getByTestId("sso-organisation-input"), "acme");
    await waitFor(() =>
      expect(screen.getByTestId("sso-availability")).toHaveTextContent("Acme Okta")
    );
  });
});

describe("Phase 24 — completing the callback", () => {
  const authenticated: SsoCallbackResponse = {
    status: "authenticated",
    mfa_required: false,
    mfa_enrollment_required: false,
    access_token: "session-token-from-the-handoff",
    token_type: "bearer",
    session_id: "session-1",
    expires_at: expiresAt(18),
    idle_expires_at: expiresAt(2),
    return_path: "/projects/abc",
    user_created: false,
    linked_existing: true,
  };

  it("redeems the handoff once and establishes the session from a response body", async () => {
    vi.spyOn(apiClient.api, "getAuthMe").mockRejectedValue(
      new ApiClientError(401, {}, "no session")
    );
    setUrl("/login?sso=complete");
    const redeemSpy = vi
      .spyOn(apiClient.api, "redeemSsoHandoff")
      .mockResolvedValue(authenticated);
    vi.spyOn(apiClient.api, "getAuthMe").mockResolvedValue({
      auth_method: "session",
      user: {
        id: "user-1",
        email: "linked@tmu.local",
        display_name: "Linked User",
        role: "translator",
      },
    } as never);

    renderLogin();

    await waitFor(() => expect(redeemSpy).toHaveBeenCalledTimes(1));
    // No argument: the handoff is an HttpOnly cookie this module cannot read, and nothing about it is in the URL.
    expect(redeemSpy).toHaveBeenCalledWith();
    // The session token is stored from the response body — it was never in the URL.
    await waitFor(() =>
      expect(window.localStorage.getItem(apiClient.SESSION_STORAGE_KEY)).toBe(
        "session-token-from-the-handoff"
      )
    );
  });

  it("redeems only for the complete marker, and never when the URL carries a handoff value", async () => {
    vi.spyOn(apiClient.api, "getAuthMe").mockRejectedValue(
      new ApiClientError(401, {}, "no session")
    );
    const redeemSpy = vi.spyOn(apiClient.api, "redeemSsoHandoff");
    // A legacy-shaped URL — the value the review rejected — must not even be treated as a completion: the app
    // has no mechanism to redeem one, and silently ignoring it is safer than honouring it.
    setUrl("/login?sso_handoff=one-shot-value");
    renderLogin();
    await new Promise((resolve) => setTimeout(resolve, 30));
    expect(redeemSpy).not.toHaveBeenCalled();
  });

  it("does not redeem the same handoff twice on a re-render", async () => {
    vi.spyOn(apiClient.api, "getAuthMe").mockRejectedValue(
      new ApiClientError(401, {}, "no session")
    );
    setUrl("/login?sso=complete");
    const redeemSpy = vi
      .spyOn(apiClient.api, "redeemSsoHandoff")
      .mockRejectedValue(new ApiClientError(410, { message: "used" }, "gone"));

    const view = renderLogin();
    await waitFor(() => expect(redeemSpy).toHaveBeenCalledTimes(1));
    view.rerender(
      <RouterProvider>
        <AuthProvider>
          <LoginPage />
        </AuthProvider>
      </RouterProvider>
    );
    // Still one: a handoff is single-use, so an accidental second redemption would burn a valid sign-in.
    expect(redeemSpy).toHaveBeenCalledTimes(1);
  });

  it("explains an already-used link instead of showing a blank error", async () => {
    vi.spyOn(apiClient.api, "getAuthMe").mockRejectedValue(
      new ApiClientError(401, {}, "no session")
    );
    setUrl("/login?sso=complete");
    vi.spyOn(apiClient.api, "redeemSsoHandoff").mockRejectedValue(
      new ApiClientError(410, { message: "gone" }, "gone")
    );
    renderLogin();

    const banner = await screen.findByTestId("sso-error-banner");
    expect(banner).toHaveTextContent("already been used");
  });

  it("surfaces a refusal code from the redirect without disclosing the internal reason", async () => {
    vi.spyOn(apiClient.api, "getAuthMe").mockRejectedValue(
      new ApiClientError(401, {}, "no session")
    );
    setUrl("/login?sso_error=sso_failed");
    renderLogin();

    const banner = await screen.findByTestId("sso-error-banner");
    expect(banner).toHaveTextContent("Single sign-on did not complete");
    // The backend records `browser_binding_mismatch` on the ledger; the browser is not told which check failed.
    expect(banner).not.toHaveTextContent("browser_binding");
    expect(banner).not.toHaveTextContent("state_");
  });

  it("completes a federated sign-in that requires MFA through the ordinary second-factor form", async () => {
    vi.spyOn(apiClient.api, "getAuthMe").mockRejectedValue(
      new ApiClientError(401, {}, "no session")
    );
    setUrl("/login?sso=complete");
    vi.spyOn(apiClient.api, "redeemSsoHandoff").mockResolvedValue({
      status: "mfa_required",
      mfa_required: true,
      mfa_enrollment_required: false,
      challenge_token: "challenge-from-the-handoff",
      challenge_expires_at: expiresAt(1),
      expires_in_seconds: 300,
      methods: ["totp", "recovery_code"],
      return_path: "/dashboard",
      user_created: false,
      linked_existing: true,
    });
    const mfaSpy = vi.spyOn(apiClient.api, "completeMfaLogin").mockImplementation(
      async () => {
        // `completeMfaLogin` normally persists the token itself; a mock must do the same or the test would be
        // asserting on a store nothing wrote to.
        apiClient.setStoredSessionToken("token-after-mfa", expiresAt(18));
        return {
          status: "authenticated",
          access_token: "token-after-mfa",
          token_type: "bearer",
          expires_at: expiresAt(18),
          user: {
            id: "user-1",
            email: "linked@tmu.local",
            display_name: "Linked User",
            role: "translator",
          },
        } as never;
      }
    );
    vi.spyOn(apiClient.api, "getAuthMe").mockResolvedValue({
      auth_method: "session",
      user: {
        id: "user-1",
        email: "linked@tmu.local",
        display_name: "Linked User",
        role: "translator",
      },
    } as never);

    renderLogin();

    // The ordinary MFA form appears — no parallel SSO-specific second factor.
    const codeInput = await screen.findByTestId("login-mfa-code-input");
    await userEvent.setup().type(codeInput, "123456");
    await userEvent.setup().click(screen.getByTestId("login-mfa-submit-btn"));

    await waitFor(() => expect(mfaSpy).toHaveBeenCalledTimes(1));
    // The challenge that came out of the handoff is the one submitted to the shared endpoint.
    expect(mfaSpy.mock.calls[0][0]).toBe("challenge-from-the-handoff");
    await waitFor(() =>
      expect(window.localStorage.getItem(apiClient.SESSION_STORAGE_KEY)).toBe("token-after-mfa")
    );
  });
});
