import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as apiClient from "../api/client";
import { ApiClientError } from "../types/cat";
import {
  ApiPlatformView,
  WEBHOOK_CONTRACT_NOTES,
  credentialStatusBadgeClass,
  credentialStatusLabel,
  deliveryStatusBadgeClass,
  deliveryStatusLabel,
  scopeLabel,
} from "../components/ApiPlatformView";
import type {
  ApiCredentialDto,
  WebhookDeliveryAttemptsDto,
  WebhookDeliveryDto,
  WebhookEndpointDto,
} from "../types/cat";

/* ── Fixtures ─────────────────────────────────────────────────────────────── */

function credential(overrides: Partial<ApiCredentialDto> = {}): ApiCredentialDto {
  return {
    id: "cred-1",
    label: "CAT connector",
    token_prefix: "tmucat_ak_9mTAV7HL",
    scopes: ["tm:read", "tm:write"],
    status: "active",
    expires_at: null,
    last_used_at: null,
    created_at: "2027-07-01T09:00:00Z",
    revoked_at: null,
    revoked_reason: "",
    ...overrides,
  };
}

function endpoint(overrides: Partial<WebhookEndpointDto> = {}): WebhookEndpointDto {
  return {
    id: "ep-1",
    url: "https://receiver.example.org/hooks/vertias",
    description: "test receiver",
    event_types: ["document.approved"],
    status: "active",
    secret_prefix: "tmucat_whsec_B_N2zE",
    created_at: "2027-07-01T09:00:00Z",
    disabled_at: null,
    delivery_semantics: {
      delivery: "at-least-once",
      ordering: "not guaranteed",
      signature: "HMAC-SHA256 over '{timestamp}.{body}', header X-Vertias-Signature: v1=<hex>",
      timestamp_header: "X-Vertias-Timestamp",
      dedupe_on: "X-Vertias-Event-Id",
    },
    delivery_counts: { pending: 0, delivered: 3 },
    ...overrides,
  };
}

function delivery(overrides: Partial<WebhookDeliveryDto> = {}): WebhookDeliveryDto {
  return {
    id: "del-1",
    endpoint_id: "ep-1",
    event_id: "evt-1",
    event_type: "document.approved",
    status: "delivered",
    attempt_count: 1,
    next_attempt_at: null,
    last_error: "",
    created_at: "2027-07-01T09:00:00Z",
    delivered_at: "2027-07-01T09:00:05Z",
    is_terminal: true,
    ...overrides,
  };
}

const AVAILABLE_SCOPES = [
  "projects:read",
  "projects:write",
  "documents:read",
  "documents:write",
  "tm:read",
  "tm:write",
  "glossary:read",
  "glossary:write",
  "quality:read",
  "reports:read",
  "webhooks:read",
  "webhooks:write",
];

const AVAILABLE_EVENTS = [
  "document.created",
  "document.approved",
  "document.exported",
  "project.created",
  "glossary.updated",
  "quality.evaluation_completed",
  "delivery.published",
  "workflow.transition_completed",
];

interface StubOptions {
  credentials?: ApiCredentialDto[];
  endpoints?: WebhookEndpointDto[];
  deliveries?: WebhookDeliveryDto[];
  attempts?: WebhookDeliveryAttemptsDto["attempts"];
}

function stubApi(options: StubOptions = {}) {
  vi.spyOn(apiClient.api, "listApiCredentials").mockResolvedValue({
    credentials: options.credentials ?? [],
    available_scopes: AVAILABLE_SCOPES,
  });
  vi.spyOn(apiClient.api, "listWebhookEndpoints").mockResolvedValue({
    endpoints: options.endpoints ?? [],
    available_event_types: AVAILABLE_EVENTS,
  });
  vi.spyOn(apiClient.api, "listWebhookDeliveries").mockResolvedValue({
    deliveries: options.deliveries ?? [],
    statuses: ["pending", "delivering", "delivered", "retryable_failed", "dead_letter"],
  });
  vi.spyOn(apiClient.api, "listWebhookDeliveryAttempts").mockResolvedValue({
    delivery_id: "del-1",
    status: "dead_letter",
    attempts: options.attempts ?? [],
  });
}

beforeEach(() => {
  vi.restoreAllMocks();
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

/* ── Presentation helpers ─────────────────────────────────────────────────── */

describe("status wording", () => {
  it("states that revocation is permanent", () => {
    expect(credentialStatusLabel("revoked")).toContain("permanently");
    expect(credentialStatusBadgeClass("revoked")).toContain("danger");
  });

  it("distinguishes an active credential from a revoked one", () => {
    expect(credentialStatusLabel("active")).toContain("can authenticate");
    expect(credentialStatusBadgeClass("active")).toContain("success");
  });

  it("marks a dead letter as terminal rather than pending", () => {
    expect(deliveryStatusLabel("dead_letter")).toContain("no further attempts");
    expect(deliveryStatusBadgeClass("dead_letter")).toContain("danger");
    expect(deliveryStatusLabel("delivered")).toContain("receiver accepted");
  });

  it("labels a retrying delivery as still being attempted", () => {
    expect(deliveryStatusLabel("retryable_failed")).toContain("will attempt again");
  });

  it("gives each scope a human label and falls back to the raw value", () => {
    expect(scopeLabel("tm:write")).toBe("Write translation memory");
    expect(scopeLabel("some:unknown")).toBe("some:unknown");
  });
});

describe("the delivery contract is stated on the page", () => {
  it("names at-least-once and the absence of ordering", () => {
    const joined = WEBHOOK_CONTRACT_NOTES.join(" ");
    expect(joined).toContain("at-least-once");
    expect(joined).toContain("Ordering is not guaranteed");
    expect(joined).toContain("HMAC-SHA256");
    expect(joined).toContain("X-Vertias-Event-Id");
    expect(joined).toContain("tolerance window");
  });

  it("renders the contract as a visible section", async () => {
    stubApi();
    render(<ApiPlatformView currentRole="admin" />);
    const section = await screen.findByTestId("webhook-contract");
    expect(within(section).getByText(/at-least-once/i)).toBeTruthy();
    expect(within(section).getByText(/Ordering is not guaranteed/i)).toBeTruthy();
  });
});

/* ── Rendering and role boundaries ───────────────────────────────────────── */

describe("ApiPlatformView", () => {
  it("refuses a non-administrator before calling the API", () => {
    const listSpy = vi.spyOn(apiClient.api, "listApiCredentials");
    render(<ApiPlatformView currentRole="pm" />);
    expect(screen.getByText(/administered by an organisation administrator/i)).toBeTruthy();
    expect(listSpy).not.toHaveBeenCalled();
  });

  it("lists credentials with their prefix and never a token", async () => {
    stubApi({ credentials: [credential()] });
    render(<ApiPlatformView currentRole="admin" />);
    const table = await screen.findByTestId("credential-table");
    expect(within(table).getByText("CAT connector")).toBeTruthy();
    expect(within(table).getByText("tmucat_ak_9mTAV7HL…")).toBeTruthy();
    // The full prefix alone is not a credential, but no token-shaped value may appear.
    expect(table.textContent).not.toMatch(/tmucat_ak_[A-Za-z0-9_-]{30,}/);
  });

  it("shows a revoked credential as permanently unusable with no revoke button", async () => {
    stubApi({
      credentials: [credential({ status: "revoked", revoked_at: "2027-07-02T10:00:00Z", revoked_reason: "rotated" })],
    });
    render(<ApiPlatformView currentRole="admin" />);
    const table = await screen.findByTestId("credential-table");
    expect(within(table).getByText(/permanently unusable/i)).toBeTruthy();
    expect(within(table).getByText("rotated")).toBeTruthy();
    expect(within(table).queryByText(/Revoke permanently/i)).toBeNull();
  });

  it("lists endpoints with the secret prefix and never the secret", async () => {
    stubApi({ endpoints: [endpoint()] });
    render(<ApiPlatformView currentRole="admin" />);
    const table = await screen.findByTestId("endpoint-table");
    expect(within(table).getByText("https://receiver.example.org/hooks/vertias")).toBeTruthy();
    expect(within(table).getByText("tmucat_whsec_B_N2zE…")).toBeTruthy();
    expect(table.textContent).not.toMatch(/tmucat_whsec_[A-Za-z0-9_-]{30,}/);
  });

  it("shows the delivery counts per endpoint", async () => {
    stubApi({ endpoints: [endpoint()] });
    render(<ApiPlatformView currentRole="admin" />);
    const table = await screen.findByTestId("endpoint-table");
    expect(within(table).getByText(/delivered: 3/)).toBeTruthy();
  });

  it("shows a dead-lettered delivery with its last error", async () => {
    stubApi({
      deliveries: [
        delivery({ status: "dead_letter", last_error: "max attempts reached: receiver_error_500", attempt_count: 3 }),
      ],
    });
    render(<ApiPlatformView currentRole="admin" />);
    const table = await screen.findByTestId("delivery-table");
    expect(within(table).getByText(/no further attempts/i)).toBeTruthy();
    expect(within(table).getByText(/receiver_error_500/)).toBeTruthy();
  });

  it("never claims an empty platform while the load is still in flight", async () => {
    // A real defect, found by CI rather than locally: the endpoint and delivery tables rendered their *empty*
    // states ("No endpoints…", "No deliveries yet.") while the request was outstanding. On screen that tells an
    // operator nothing is configured; in tests it made every "wait for the table, then look for a row" assertion
    // a race that passed on a fast runner and failed on a slow one. Delaying the mocks is what makes that visible.
    const slow = <T,>(value: T) => new Promise<T>((r) => setTimeout(() => r(value), 50));
    vi.spyOn(apiClient.api, "listApiCredentials").mockImplementation(() => slow({ credentials: [], available_scopes: [] }) as never);
    vi.spyOn(apiClient.api, "listWebhookEndpoints").mockImplementation(
      () => slow({ endpoints: [], available_event_types: AVAILABLE_EVENTS }) as never,
    );
    vi.spyOn(apiClient.api, "listWebhookDeliveries").mockImplementation(
      () => slow({ deliveries: [], statuses: [] }) as never,
    );
    render(<ApiPlatformView currentRole="admin" />);

    expect(screen.queryByText(/No endpoints\. Events are not sent anywhere/)).toBeNull();
    expect(screen.queryByText("No deliveries yet.")).toBeNull();

    await screen.findByTestId("endpoint-table");
    await screen.findByTestId("delivery-table");
    // Once loaded, the honest empty states are exactly what is shown.
    expect(screen.getByText(/No endpoints\. Events are not sent anywhere/)).toBeTruthy();
    expect(screen.getByText("No deliveries yet.")).toBeTruthy();
  });

  it("renders the append-only attempt history", async () => {
    stubApi({
      deliveries: [delivery({ status: "dead_letter" })],
      attempts: [
        { attempt_number: 1, outcome: "retryable_failure", response_status: 500, error: "receiver_error_500", attempted_at: "2027-07-01T09:00:00Z" },
        { attempt_number: 2, outcome: "terminal_failure", response_status: 400, error: "receiver_rejected_400", attempted_at: "2027-07-01T09:05:00Z" },
      ],
    });
    const user = userEvent.setup();
    render(<ApiPlatformView currentRole="admin" />);
    // Wait for the *row*, not the table, and then for the button itself. Querying synchronously after a container
    // that renders before the load made this pass locally and fail on a slower runner.
    await user.click(await screen.findByRole("button", { name: /History/i }));
    const history = await screen.findByTestId("attempt-history");
    // The panel exists before its request settles (and says so), so wait for the content the test is about.
    await waitFor(() => expect(within(history).getByText("retryable_failure")).toBeTruthy());
    expect(within(history).getByText("terminal_failure")).toBeTruthy();
    expect(within(history).getByText(/Append-only/i)).toBeTruthy();
  });

  it("surfaces a load failure rather than rendering an empty page", async () => {
    vi.spyOn(apiClient.api, "listApiCredentials").mockRejectedValue(
      new ApiClientError(503, { message: "API platform unavailable" }, "Request failed")
    );
    vi.spyOn(apiClient.api, "listWebhookEndpoints").mockResolvedValue({
      endpoints: [],
      available_event_types: AVAILABLE_EVENTS,
    });
    vi.spyOn(apiClient.api, "listWebhookDeliveries").mockResolvedValue({ deliveries: [], statuses: [] });
    render(<ApiPlatformView currentRole="admin" />);
    await waitFor(() => expect(screen.getByRole("alert")).toBeTruthy());
    expect(screen.getByRole("alert").textContent).toContain("API platform unavailable");
  });
});

/* ── Issuing a credential reveals a token exactly once ───────────────────── */

describe("issuing a credential", () => {
  it("requires at least one scope", async () => {
    stubApi();
    const createSpy = vi.spyOn(apiClient.api, "createApiCredential");
    const user = userEvent.setup();
    render(<ApiPlatformView currentRole="admin" />);
    await screen.findByTestId("credential-table");
    await user.click(screen.getByRole("button", { name: /Issue credential/i }));
    expect(screen.getByRole("alert").textContent).toMatch(/at least one scope/i);
    expect(createSpy).not.toHaveBeenCalled();
  });

  it("reveals the new token once and hides it behind a reveal control", async () => {
    stubApi();
    const token = "tmucat_ak_ABCDEFGH_secretbody_that_must_not_be_in_the_table";
    vi.spyOn(apiClient.api, "createApiCredential").mockResolvedValue({
      credential: credential(),
      token,
      token_notice: "Store this now. It cannot be retrieved again.",
    });
    const user = userEvent.setup();
    render(<ApiPlatformView currentRole="admin" />);
    await screen.findByTestId("credential-table");

    await user.click(screen.getByRole("checkbox", { name: /Read translation memory/i }));
    await user.type(screen.getByPlaceholderText(/Label — what will use this/i), "Nightly exporter");
    await user.click(screen.getByRole("button", { name: /Issue credential/i }));

    const block = await screen.findByTestId("one-time-secret");
    // Masked by default: the full value is not on screen until the operator asks for it.
    expect(block.textContent).not.toContain(token);
    expect(block.textContent).toContain("•");

    await user.click(screen.getByRole("button", { name: /^Reveal$/i }));
    expect(block.textContent).toContain(token);

    // The notice is stated, and dismissing removes the only copy from the view.
    expect(screen.getByText(/cannot be retrieved again/i)).toBeTruthy();
    await user.click(screen.getByRole("button", { name: /I have stored it/i }));
    expect(screen.queryByTestId("one-time-secret")).toBeNull();
  });

  it("sends the selected scopes and the label", async () => {
    stubApi();
    const createSpy = vi.spyOn(apiClient.api, "createApiCredential").mockResolvedValue({
      credential: credential(),
      token: "tmucat_ak_x",
      token_notice: "once",
    });
    const user = userEvent.setup();
    render(<ApiPlatformView currentRole="admin" />);
    await screen.findByTestId("credential-table");
    await user.click(screen.getByRole("checkbox", { name: /Read projects/i }));
    await user.click(screen.getByRole("checkbox", { name: /Write translation memory/i }));
    await user.type(screen.getByPlaceholderText(/Label — what will use this/i), "Connector");
    await user.click(screen.getByRole("button", { name: /Issue credential/i }));

    await waitFor(() => expect(createSpy).toHaveBeenCalled());
    expect(createSpy.mock.calls[0][0]).toEqual({
      label: "Connector",
      scopes: ["projects:read", "tm:write"],
    });
  });
});

/* ── Revocation requires a reason and is described as terminal ───────────── */

describe("revoking a credential", () => {
  it("requires a written reason before calling the API", async () => {
    stubApi({ credentials: [credential()] });
    const revokeSpy = vi.spyOn(apiClient.api, "revokeApiCredential").mockResolvedValue({ credential: credential() });
    const promptSpy = vi.spyOn(window, "prompt").mockReturnValue("");
    const user = userEvent.setup();
    render(<ApiPlatformView currentRole="admin" />);
    await screen.findByTestId("credential-table");
    await user.click(screen.getByRole("button", { name: /Revoke permanently/i }));
    expect(promptSpy).toHaveBeenCalled();
    expect(promptSpy.mock.calls[0][0]).toMatch(/cannot be undone/i);
    expect(revokeSpy).not.toHaveBeenCalled();
  });

  it("revokes with the reason the operator typed", async () => {
    stubApi({ credentials: [credential()] });
    const revokeSpy = vi
      .spyOn(apiClient.api, "revokeApiCredential")
      .mockResolvedValue({ credential: credential({ status: "revoked" }) });
    vi.spyOn(window, "prompt").mockReturnValue("rotation complete");
    const user = userEvent.setup();
    render(<ApiPlatformView currentRole="admin" />);
    await screen.findByTestId("credential-table");
    await user.click(screen.getByRole("button", { name: /Revoke permanently/i }));
    await waitFor(() => expect(revokeSpy).toHaveBeenCalledWith("cred-1", "rotation complete"));
    expect(await screen.findByRole("status")).toBeTruthy();
  });
});

/* ── Endpoint creation reveals a secret exactly once ─────────────────────── */

describe("creating a webhook endpoint", () => {
  it("requires a URL and at least one event", async () => {
    stubApi();
    const createSpy = vi.spyOn(apiClient.api, "createWebhookEndpoint");
    const user = userEvent.setup();
    render(<ApiPlatformView currentRole="admin" />);
    await screen.findByTestId("endpoint-table");
    await user.click(screen.getByRole("button", { name: /Add endpoint/i }));
    expect(screen.getByRole("alert").textContent).toMatch(/URL and at least one event/i);
    expect(createSpy).not.toHaveBeenCalled();
  });

  it("reveals the signing secret once with its notice", async () => {
    stubApi();
    const secret = "tmucat_whsec_ABCDEF_secretbody_that_must_not_be_in_the_table";
    vi.spyOn(apiClient.api, "createWebhookEndpoint").mockResolvedValue({
      endpoint: endpoint(),
      secret,
      secret_notice: "Store this now. It is not retrievable; rotate it if it is lost.",
    });
    const user = userEvent.setup();
    render(<ApiPlatformView currentRole="admin" />);
    await screen.findByTestId("endpoint-table");

    await user.type(
      screen.getByPlaceholderText(/your-service.example.com/i),
      "https://receiver.example.org/hooks/vertias"
    );
    await user.click(screen.getByRole("checkbox", { name: /document\.approved/i }));
    await user.click(screen.getByRole("button", { name: /Add endpoint/i }));

    const block = await screen.findByTestId("one-time-secret");
    expect(block.textContent).not.toContain(secret);
    await user.click(screen.getByRole("button", { name: /^Reveal$/i }));
    expect(block.textContent).toContain(secret);
    expect(screen.getByText(/not retrievable/i)).toBeTruthy();
  });

  it("states the URL policy so an operator is not surprised by a refusal", async () => {
    stubApi();
    render(<ApiPlatformView currentRole="admin" />);
    await screen.findByTestId("endpoint-table");
    expect(screen.getByText(/must be public HTTPS/i)).toBeTruthy();
    expect(screen.getByText(/Private, loopback and link-local/i)).toBeTruthy();
  });
});

/* ── Rotation ────────────────────────────────────────────────────────────── */

describe("rotating a signing secret", () => {
  it("asks for confirmation and then reveals the new secret once", async () => {
    stubApi({ endpoints: [endpoint()] });
    const rotateSpy = vi.spyOn(apiClient.api, "rotateWebhookSecret").mockResolvedValue({
      endpoint: endpoint(),
      secret: "tmucat_whsec_NEWVALUE_rotated",
      secret_notice: "Store this now. The previous secret is no longer used for new deliveries.",
    });
    vi.spyOn(window, "confirm").mockReturnValue(true);
    const user = userEvent.setup();
    render(<ApiPlatformView currentRole="admin" />);
    await screen.findByTestId("endpoint-table");
    await user.click(screen.getByRole("button", { name: /Rotate secret/i }));
    await waitFor(() => expect(rotateSpy).toHaveBeenCalledWith("ep-1"));
    const block = await screen.findByTestId("one-time-secret");
    await user.click(screen.getByRole("button", { name: /^Reveal$/i }));
    expect(block.textContent).toContain("tmucat_whsec_NEWVALUE_rotated");
    expect(screen.getByText(/previous secret is no longer used/i)).toBeTruthy();
  });

  it("does nothing when the operator cancels", async () => {
    stubApi({ endpoints: [endpoint()] });
    const rotateSpy = vi.spyOn(apiClient.api, "rotateWebhookSecret");
    vi.spyOn(window, "confirm").mockReturnValue(false);
    const user = userEvent.setup();
    render(<ApiPlatformView currentRole="admin" />);
    await screen.findByTestId("endpoint-table");
    await user.click(screen.getByRole("button", { name: /Rotate secret/i }));
    expect(rotateSpy).not.toHaveBeenCalled();
  });
});

/* ── Enabling / disabling ────────────────────────────────────────────────── */

describe("toggling an endpoint", () => {
  it("offers Enable for a disabled endpoint and sends the inverse", async () => {
    stubApi({ endpoints: [endpoint({ status: "disabled", disabled_at: "2027-07-02T09:00:00Z" })] });
    const updateSpy = vi
      .spyOn(apiClient.api, "updateWebhookEndpoint")
      .mockResolvedValue({ endpoint: endpoint({ status: "active" }) });
    const user = userEvent.setup();
    render(<ApiPlatformView currentRole="admin" />);
    await screen.findByTestId("endpoint-table");
    await user.click(screen.getByRole("button", { name: /^Enable$/i }));
    await waitFor(() => expect(updateSpy).toHaveBeenCalledWith("ep-1", { enabled: true }));
  });

  it("offers Disable for an active endpoint and sends the inverse", async () => {
    stubApi({ endpoints: [endpoint()] });
    const updateSpy = vi
      .spyOn(apiClient.api, "updateWebhookEndpoint")
      .mockResolvedValue({ endpoint: endpoint({ status: "disabled" }) });
    const user = userEvent.setup();
    render(<ApiPlatformView currentRole="admin" />);
    await screen.findByTestId("endpoint-table");
    await user.click(screen.getByRole("button", { name: /^Disable$/i }));
    await waitFor(() => expect(updateSpy).toHaveBeenCalledWith("ep-1", { enabled: false }));
  });
});
