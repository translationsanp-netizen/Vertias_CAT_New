import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as apiClient from "../api/client";
import { ApiClientError } from "../types/cat";
import {
  diagnosisCheckBadgeClass,
  diagnosisSummary,
  groupRoleMappingLabel,
  IdentityFederationView,
  linkPolicyBadgeClass,
  linkPolicyLabel,
  linkPolicyProvisions,
  mfaRequirementLabel,
  providerStatusBadgeClass,
  providerStatusLabel,
  scimTokenBadgeClass,
  scimTokenStatusLabel,
} from "../components/IdentityFederationView";
import type {
  IdentityLinkDto,
  IdentityProviderDiagnosisDto,
  IdentityProviderDto,
  ScimGroupListResponse,
  ScimTokenDto,
  ScimTokenIssuedDto,
} from "../types/cat";

const originalFetch = globalThis.fetch;

/* ── Fixtures ─────────────────────────────────────────────────────────────── */

function provider(overrides: Partial<IdentityProviderDto> = {}): IdentityProviderDto {
  return {
    id: "prov-1",
    provider_key: "okta",
    display_name: "Okta",
    issuer: "https://tmu.okta.com",
    client_id: "client-abc",
    scopes: "openid email profile",
    status: "disabled",
    link_policy: "disabled",
    email_claim: "email",
    name_claim: "name",
    subject_claim: "sub",
    require_verified_email: true,
    mfa_requirement: "inherit",
    allow_local_fallback: false,
    version: 1,
    has_client_secret: true,
    client_secret_key_version: 1,
    secret_needs_rotation: false,
    disabled_at: "2026-09-01T09:00:00+00:00",
    created_at: "2026-09-01T08:00:00+00:00",
    updated_at: "2026-09-01T09:00:00+00:00",
    callback_path: "/api/v1/auth/sso/okta/callback",
    ...overrides,
  };
}

function diagnosis(
  overrides: Partial<IdentityProviderDiagnosisDto> = {},
): IdentityProviderDiagnosisDto {
  return {
    provider_id: "prov-1",
    provider_key: "okta",
    issuer: "https://tmu.okta.com",
    ready: true,
    blocking_problem: null,
    callback_url: "https://cat.example.com/api/v1/auth/sso/okta/callback",
    authorization_endpoint: "https://tmu.okta.com/authorize",
    token_endpoint: "https://tmu.okta.com/token",
    jwks_uri: "https://tmu.okta.com/jwks",
    signing_algorithms: ["RS256"],
    jwks_key_count: 2,
    checked_at: "2026-09-01T10:00:00+00:00",
    checks: [
      { name: "client_secret", status: "ok", detail: "Decrypts with the current keyring." },
      { name: "discovery", status: "ok", detail: "Reachable; issuer matches." },
      { name: "flow_support", status: "ok", detail: "code + PKCE S256." },
      { name: "signing_key", status: "ok", detail: "One RS256 key." },
      { name: "callback_url", status: "ok", detail: "Derivable from configuration." },
    ],
    ...overrides,
  };
}

function link(overrides: Partial<IdentityLinkDto> = {}): IdentityLinkDto {
  return {
    id: "link-1",
    provider_id: "prov-1",
    provider_key: "okta",
    user_id: "user-1",
    user_email: "translator@tmu.local",
    user_display_name: "Tara Translator",
    issuer: "https://tmu.okta.com",
    subject: "00u-subject-1",
    email_at_link: "translator@tmu.local",
    created_at: "2026-09-02T09:00:00+00:00",
    last_login_at: "2026-09-10T09:00:00+00:00",
    revoked_at: null,
    revoked_reason: null,
    active: true,
    ...overrides,
  };
}

function token(overrides: Partial<ScimTokenDto> = {}): ScimTokenDto {
  return {
    id: "tok-1",
    label: "Okta production",
    token_prefix: "tmucat_scim_abcd",
    status: "active",
    expires_at: null,
    last_used_at: null,
    created_at: "2026-09-01T09:00:00+00:00",
    revoked_at: null,
    revoked_reason: null,
    ...overrides,
  };
}

function groups(overrides: Partial<ScimGroupListResponse> = {}): ScimGroupListResponse {
  return {
    groups: [
      {
        id: "grp-1",
        display_name: "Translators",
        external_id: "dir-grp-1",
        role_mapping: null,
        member_count: 4,
        updated_at: "2026-09-01T09:00:00+00:00",
      },
    ],
    assignable_roles: ["admin", "pm", "reviewer", "translator"],
    reserved_roles_note:
      "Directory groups can never grant platform_admin (a platform-level role) or client (the client portal boundary).",
    ...overrides,
  };
}

function mockApi(options: {
  providers?: IdentityProviderDto[];
  links?: IdentityLinkDto[];
  tokens?: ScimTokenDto[];
} = {}) {
  vi.spyOn(apiClient.api, "listIdentityProviders").mockResolvedValue({
    providers: options.providers ?? [provider()],
    sso_available: false,
  });
  vi.spyOn(apiClient.api, "listIdentityLinks").mockResolvedValue({
    links: options.links ?? [],
  });
  vi.spyOn(apiClient.api, "listScimTokens").mockResolvedValue({
    tokens: options.tokens ?? [],
  });
  vi.spyOn(apiClient.api, "listScimGroups").mockResolvedValue(groups());
}

function renderView() {
  return render(<IdentityFederationView currentRole="admin" />);
}

beforeEach(() => {
  globalThis.fetch = vi.fn() as unknown as typeof fetch;
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  globalThis.fetch = originalFetch;
});

/* ── Vocabulary ───────────────────────────────────────────────────────────── */

describe("Phase 24 federation vocabulary", () => {
  it("never says a disabled provider is simply 'off'", () => {
    // "Disabled" must read as "nobody can sign in with this", because that is what it means operationally.
    expect(providerStatusLabel("disabled")).toContain("sign-in refused");
    expect(providerStatusLabel("active")).toContain("sign-in available");
    expect(providerStatusLabel(undefined)).toBe("Unknown");
    expect(providerStatusBadgeClass("active")).toContain("badge-success");
    expect(providerStatusBadgeClass("disabled")).toContain("badge-warning");
    expect(providerStatusBadgeClass(undefined)).toBe("badge");
  });

  it("states that auto_provision creates accounts, and that only it does", () => {
    expect(linkPolicyLabel("auto_provision")).toContain("Create an account");
    expect(linkPolicyProvisions("auto_provision")).toBe(true);
    for (const policy of ["disabled", "existing_only", "verified_email"]) {
      expect(linkPolicyProvisions(policy)).toBe(false);
    }
    expect(linkPolicyLabel("existing_only")).toContain("first-time user is refused");
    expect(linkPolicyLabel("disabled")).toContain("refused for everyone");
    expect(linkPolicyBadgeClass("auto_provision")).toContain("badge-warning");
    expect(linkPolicyBadgeClass("disabled")).toContain("badge-danger");
  });

  it("describes the MFA override without implying federation weakens local MFA", () => {
    expect(mfaRequirementLabel("inherit")).toContain("organisation policy");
    expect(mfaRequirementLabel("require")).toContain("Always require MFA");
    expect(mfaRequirementLabel("off")).toContain("Do not add a platform MFA step");
    expect(mfaRequirementLabel(undefined)).toBe("Unknown");
  });

  it("names the first blocking check instead of saying 'SSO is broken'", () => {
    expect(diagnosisSummary(null)).toBe("Not checked yet.");
    expect(diagnosisSummary(diagnosis())).toContain("Every precondition passed");
    // A ready diagnosis is a statement about configuration, never about usage.
    expect(diagnosisSummary(diagnosis())).toContain("not that anyone has signed in");

    const blocked = diagnosis({
      ready: false,
      checks: [
        { name: "client_secret", status: "ok", detail: "ok" },
        { name: "discovery", status: "failed", detail: "The issuer does not match the document." },
      ],
    });
    const summary = diagnosisSummary(blocked);
    expect(summary).toContain("discovery");
    expect(summary).toContain("does not match");
  });

  it("badges a diagnosis check by its own outcome", () => {
    expect(diagnosisCheckBadgeClass("ok")).toContain("badge-success");
    expect(diagnosisCheckBadgeClass("failed")).toContain("badge-danger");
    expect(diagnosisCheckBadgeClass("skipped")).toBe("badge");
  });

  it("calls a token with a revoke timestamp revoked, whatever its status column says", () => {
    expect(scimTokenStatusLabel(token())).toBe("Active");
    expect(scimTokenStatusLabel(token({ status: "active", revoked_at: "2026-09-05T09:00:00+00:00" }))).toBe(
      "Revoked",
    );
    expect(scimTokenBadgeClass(token({ revoked_at: "2026-09-05T09:00:00+00:00" }))).toContain(
      "badge-danger",
    );
    // An expiry in the past is an expired token even before anything tries to use it.
    expect(scimTokenStatusLabel(token({ expires_at: "2020-01-01T00:00:00+00:00" }))).toBe("Expired");
    expect(scimTokenBadgeClass(token({ expires_at: "2020-01-01T00:00:00+00:00" }))).toContain(
      "badge-warning",
    );
  });

  it("says an unmapped group grants nothing", () => {
    expect(groupRoleMappingLabel(null)).toContain("No role granted");
    expect(groupRoleMappingLabel(undefined)).toContain("No role granted");
    expect(groupRoleMappingLabel("translator")).toBe("Grants 'translator'");
  });
});

/* ── Rendering ────────────────────────────────────────────────────────────── */

describe("Phase 24 federation console", () => {
  it("states the break-glass exemption on the page itself", async () => {
    mockApi({ providers: [] });
    renderView();
    const note = await screen.findByTestId("identity-breakglass-note");
    expect(note).toHaveTextContent("admin");
    expect(note).toHaveTextContent("platform_admin");
    expect(note).toHaveTextContent("Break-glass");
  });

  it("shows a provider with its callback path and no secret anywhere", async () => {
    mockApi({ providers: [provider({ link_policy: "verified_email", status: "active", disabled_at: null })] });
    renderView();
    const row = await screen.findByTestId("identity-provider-row");
    expect(row).toHaveTextContent("Okta");
    expect(row).toHaveTextContent("/api/v1/auth/sso/okta/callback");
    expect(row).toHaveTextContent("sign-in available");
    expect(row).toHaveTextContent("verified");
    expect(row).toHaveTextContent("Stored");
    // There is no field for a client secret on the provider DTO, so a rendered secret cannot exist.
    expect(screen.queryByTestId("identity-provider-secret")).toHaveValue("");
  });

  it("warns in the form when the chosen policy would create accounts", async () => {
    mockApi({ providers: [] });
    const user = userEvent.setup();
    renderView();
    await screen.findByTestId("identity-no-providers");
    const select = screen.getByTestId("identity-provider-link-policy");
    expect(select).toHaveDisplayValue(/No linking/);
    await user.selectOptions(select, "auto_provision");
    expect(screen.getByTestId("identity-provider-form")).toHaveTextContent(
      "creates accounts for people",
    );
  });

  it("creates a provider disabled and says so", async () => {
    mockApi({ providers: [] });
    const created = provider({ version: 1 });
    const createSpy = vi
      .spyOn(apiClient.api, "createIdentityProvider")
      .mockResolvedValue(created);
    const user = userEvent.setup();
    renderView();
    await screen.findByTestId("identity-no-providers");

    await user.type(screen.getByTestId("identity-provider-key"), "okta");
    await user.type(screen.getByTestId("identity-provider-issuer"), "https://tmu.okta.com");
    await user.type(screen.getByTestId("identity-provider-client-id"), "client-abc");
    await user.type(screen.getByTestId("identity-provider-secret"), "s3cret");
    await user.click(screen.getByTestId("identity-save-provider"));

    await waitFor(() => expect(createSpy).toHaveBeenCalledTimes(1));
    const payload = createSpy.mock.calls[0][0];
    expect(payload.provider_key).toBe("okta");
    expect(payload.client_secret).toBe("s3cret");
    expect(payload.link_policy).toBe("disabled");
    const notice = await screen.findByTestId("identity-notice");
    expect(notice).toHaveTextContent("left disabled");
  });

  it("sends the provider version in the update so two administrators cannot overwrite each other", async () => {
    mockApi({ providers: [provider({ version: 7 })] });
    const updateSpy = vi
      .spyOn(apiClient.api, "updateIdentityProvider")
      .mockResolvedValue(provider({ version: 8 }));
    const user = userEvent.setup();
    renderView();

    await user.click(await screen.findByTestId("identity-edit-provider"));
    await user.click(screen.getByTestId("identity-save-provider"));

    await waitFor(() => expect(updateSpy).toHaveBeenCalledTimes(1));
    expect(updateSpy.mock.calls[0][0]).toBe("prov-1");
    expect(updateSpy.mock.calls[0][2]).toBe(7);
    // A blank secret field must mean "keep what is stored", never "clear it".
    expect((updateSpy.mock.calls[0][1] as { client_secret: string | null }).client_secret).toBeNull();
  });

  it("runs the check and reports the blocking precondition", async () => {
    mockApi({ providers: [provider()] });
    const blocked = diagnosis({
      ready: false,
      checks: [{ name: "discovery", status: "failed", detail: "The discovery document is unreachable." }],
    });
    vi.spyOn(apiClient.api, "checkIdentityProvider").mockResolvedValue(blocked);
    const user = userEvent.setup();
    renderView();

    await user.click(await screen.findByTestId("identity-check-provider"));
    const panel = await screen.findByTestId("identity-diagnosis");
    expect(panel).toHaveTextContent("Blocked");
    expect(panel).toHaveTextContent("The discovery document is unreachable.");
    // The callback URL is the single value an operator must paste into the provider, so it is shown.
    expect(panel).toHaveTextContent("https://cat.example.com/api/v1/auth/sso/okta/callback");
  });

  it("enables through the server, which is what decides the provider is usable", async () => {
    mockApi({ providers: [provider({ version: 3 })] });
    const statusSpy = vi
      .spyOn(apiClient.api, "setIdentityProviderStatus")
      .mockResolvedValue(provider({ status: "active", version: 4, disabled_at: null }));
    const user = userEvent.setup();
    renderView();

    const toggle = await screen.findByTestId("identity-toggle-provider");
    expect(toggle).toHaveTextContent("Enable");
    await user.click(toggle);

    await waitFor(() => expect(statusSpy).toHaveBeenCalledTimes(1));
    expect(statusSpy).toHaveBeenCalledWith("prov-1", { enabled: true, expected_version: 3 });
    const notice = await screen.findByTestId("identity-notice");
    expect(notice).toHaveTextContent("break-glass");
  });

  it("shows a link's subject, which is the only stable identity, and unlinks with a reason", async () => {
    mockApi({ links: [link()] });
    const unlinkSpy = vi
      .spyOn(apiClient.api, "unlinkIdentity")
      .mockResolvedValue(link({ revoked_at: "2026-09-11T09:00:00+00:00", revoked_reason: "left", active: false }));
    const user = userEvent.setup();
    renderView();

    await user.click(await screen.findByTestId("identity-tab-links"));
    const row = await screen.findByTestId("identity-link-row");
    expect(row).toHaveTextContent("00u-subject-1");
    expect(row).toHaveTextContent("translator@tmu.local");

    // A reason shorter than the schema minimum is refused before anything is sent.
    await user.type(screen.getByTestId("identity-unlink-reason"), "ab");
    await user.click(within(row).getByTestId("identity-unlink"));
    expect(unlinkSpy).not.toHaveBeenCalled();
    expect(await screen.findByTestId("identity-error")).toHaveTextContent("at least 3 characters");

    await user.type(screen.getByTestId("identity-unlink-reason"), "c");
    await user.click(within(row).getByTestId("identity-unlink"));
    await waitFor(() => expect(unlinkSpy).toHaveBeenCalledTimes(1));
    expect(unlinkSpy).toHaveBeenCalledWith("link-1", { reason: "abc", revoke_sessions: true });
  });

  it("issues a provisioning token once and never lists the raw value", async () => {
    mockApi({ tokens: [] });
    const issued: ScimTokenIssuedDto = {
      ...token(),
      token: "tmucat_scim_raw_value_only_here",
      warning: "This value is shown once.",
    };
    const createSpy = vi.spyOn(apiClient.api, "createScimToken").mockResolvedValue(issued);
    const listSpy = vi.spyOn(apiClient.api, "listScimTokens");
    // The mount load sees an empty list; the reload after issuing sees the row (prefix only, by construction).
    listSpy.mockResolvedValueOnce({ tokens: [] });
    listSpy.mockResolvedValue({ tokens: [token()] });
    const user = userEvent.setup();
    renderView();

    await user.click(await screen.findByTestId("identity-tab-scim"));
    await screen.findByTestId("scim-no-tokens");
    await user.type(screen.getByTestId("scim-token-label"), "Okta production");
    await user.type(screen.getByTestId("scim-token-days"), "90");
    await user.click(screen.getByTestId("scim-token-issue"));

    await waitFor(() => expect(createSpy).toHaveBeenCalledTimes(1));
    expect(createSpy).toHaveBeenCalledWith({ label: "Okta production", expires_in_days: 90 });
    expect(await screen.findByTestId("scim-token-value")).toHaveTextContent(
      "tmucat_scim_raw_value_only_here",
    );

    // Once dismissed it is gone, and the list it was added to carries only the prefix.
    await user.click(screen.getByTestId("scim-token-dismiss"));
    expect(screen.queryByTestId("scim-token-issued")).toBeNull();
    const rows = await screen.findAllByTestId("scim-token-row");
    expect(rows[0]).toHaveTextContent("tmucat_scim_abcd");
    expect(rows[0]).not.toHaveTextContent("tmucat_scim_raw_value_only_here");
  });

  it("refuses an out-of-range expiry before calling the API", async () => {
    mockApi({ tokens: [] });
    const createSpy = vi.spyOn(apiClient.api, "createScimToken");
    const user = userEvent.setup();
    renderView();

    await user.click(await screen.findByTestId("identity-tab-scim"));
    await user.type(screen.getByTestId("scim-token-days"), "800");
    await user.click(screen.getByTestId("scim-token-issue"));

    expect(createSpy).not.toHaveBeenCalled();
    expect(await screen.findByTestId("identity-error")).toHaveTextContent("between 1 and 730");
  });

  it("revokes a token with a reason and shows it as terminal", async () => {
    mockApi({ tokens: [token()] });
    const revokeSpy = vi.spyOn(apiClient.api, "revokeScimToken").mockResolvedValue(
      token({ status: "revoked", revoked_at: "2026-09-12T09:00:00+00:00", revoked_reason: "rotated" }),
    );
    const listSpy = vi.spyOn(apiClient.api, "listScimTokens");
    listSpy.mockResolvedValueOnce({ tokens: [token()] });
    listSpy.mockResolvedValue({
      tokens: [
        token({ status: "revoked", revoked_at: "2026-09-12T09:00:00+00:00", revoked_reason: "rotated" }),
      ],
    });
    const user = userEvent.setup();
    renderView();

    await user.click(await screen.findByTestId("identity-tab-scim"));
    await user.type(screen.getByTestId("scim-revoke-reason"), "rotated out");
    await user.click(await screen.findByTestId("scim-token-revoke"));

    await waitFor(() => expect(revokeSpy).toHaveBeenCalledWith("tok-1", "rotated out"));
    const row = await screen.findByTestId("scim-token-row");
    expect(row).toHaveTextContent("Revoked");
    // A revoked token offers no further revoke control.
    expect(within(row).queryByTestId("scim-token-revoke")).toBeNull();
  });

  it("offers only the assignable roles, so platform_admin and client cannot be mapped", async () => {
    mockApi({ tokens: [] });
    const mappingSpy = vi
      .spyOn(apiClient.api, "setScimGroupRoleMapping")
      .mockResolvedValue({});
    const user = userEvent.setup();
    renderView();

    await user.click(await screen.findByTestId("identity-tab-scim"));
    const row = await screen.findByTestId("scim-group-row");
    expect(row).toHaveTextContent("No role granted");

    const select = within(row).getByTestId("scim-group-role-select");
    const options = within(select)
      .getAllByRole("option")
      .map((option) => (option as HTMLOptionElement).value);
    expect(options).toContain("translator");
    expect(options).not.toContain("platform_admin");
    expect(options).not.toContain("client");

    await user.selectOptions(select, "translator");
    await waitFor(() => expect(mappingSpy).toHaveBeenCalledWith("grp-1", "translator"));
  });

  it("surfaces a conflict from the API rather than pretending the save worked", async () => {
    mockApi({ providers: [provider({ version: 2 })] });
    vi.spyOn(apiClient.api, "updateIdentityProvider").mockRejectedValue(
      new ApiClientError(409, { message: "This provider was changed by someone else." }, "conflict"),
    );
    const user = userEvent.setup();
    renderView();

    await user.click(await screen.findByTestId("identity-edit-provider"));
    await user.click(screen.getByTestId("identity-save-provider"));

    expect(await screen.findByTestId("identity-error")).toHaveTextContent(
      "changed by someone else",
    );
  });
});
