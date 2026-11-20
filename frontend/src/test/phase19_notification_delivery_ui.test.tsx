import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { clearStoredSession, setStoredSessionToken } from "../api/client";
import {
  NotificationCenterView,
  NotificationDeliveryOperationsView,
  NotificationPreferencesView,
  deliveryStatusBadgeClass,
  deliveryStatusDescription,
  deliveryStatusLabel,
  deliveryWorkerStatusLabel,
  emailTransportSummary,
  formatDeliveryTimestamp,
} from "../components/NotificationDeliveryViews";
import { RouterProvider } from "../router";
import type {
  NotificationCatalogueResponse,
  NotificationDeliveryHealthResponse,
  NotificationDeliveryOperationsResponse,
  NotificationDeliveryTopologyResponse,
  NotificationItem,
  NotificationPreferencesResponse,
} from "../types/cat";

const originalFetch = globalThis.fetch;

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function errorResponse(status: number, errorCode: string, message: string, diagnostics = {}): Response {
  return jsonResponse(
    { error_code: errorCode, message, diagnostics, retryable: status === 409 },
    status
  );
}

/* ── Fixtures (typed against the real unions) ─────────────────────────────── */

const catalogue: NotificationCatalogueResponse = {
  channels: [
    { key: "in_app", label: "In-app" },
    { key: "email", label: "Email" },
  ],
  statuses: [
    { key: "pending", label: "Queued" },
    { key: "processing", label: "Delivering" },
    { key: "delivered", label: "Delivered" },
    { key: "retryable_failed", label: "Retrying" },
    { key: "failed", label: "Failed" },
    { key: "suppressed", label: "Not sent (preference)" },
  ],
  categories: [
    {
      key: "workflow_assignment",
      label: "Workflow assignment",
      description: "A stage was assigned to you.",
      mandatory: false,
      urgent: false,
      email_capable: true,
    },
    {
      key: "sla_overdue",
      label: "SLA overdue",
      description: "A stage has passed its SLA target.",
      mandatory: false,
      urgent: true,
      email_capable: true,
    },
    {
      key: "security",
      label: "Security and administrative",
      description: "Account, session and administrative security events.",
      mandatory: true,
      urgent: true,
      email_capable: true,
    },
  ],
  mandatory_categories: ["security"],
  urgent_categories: ["security", "sla_overdue"],
  defaults: {
    in_app_enabled: true,
    email_enabled: false,
    email_frequency: "immediate",
    digest_window_seconds: 86400,
  },
  templates: [
    { template_key: "notification_workflow_assignment", version: 1, locales: ["en-US"], latest: true },
  ],
};

const preferences: NotificationPreferencesResponse = {
  in_app_enabled: true,
  email_enabled: false,
  email_frequency: "immediate",
  digest_window_seconds: 86400,
  category_overrides: {},
  is_default: true,
  mandatory_categories: ["security"],
  urgent_categories: ["security", "sla_overdue"],
  effective: {
    workflow_assignment: { in_app: true, email: false },
    sla_overdue: { in_app: true, email: false },
    security: { in_app: true, email: true },
  },
  updated_at: null,
  notes: [
    "Email is off by default. Turning it on only queues email; a message is delivered only after the operator has configured a provider and the run-once delivery worker has run.",
  ],
};

const notificationItems: NotificationItem[] = [
  {
    id: "note-1",
    kind: "workflow_stage_assigned",
    category: "workflow_assignment",
    category_label: "Workflow assignment",
    title: "Workflow stage: Translation",
    body: "'Charter' is now at 'Translation'.",
    link_path: "/workflows",
    is_read: false,
    created_at: "2026-11-27T09:00:00+00:00",
    deliveries: [
      {
        id: "d-1",
        notification_id: "note-1",
        channel: "in_app",
        channel_label: "In-app",
        category: "workflow_assignment",
        status: "delivered",
        status_label: "Delivered",
        delivered_at: "2026-11-27T09:00:00+00:00",
        created_at: "2026-11-27T09:00:00+00:00",
      },
      {
        id: "d-2",
        notification_id: "note-1",
        channel: "email",
        channel_label: "Email",
        category: "workflow_assignment",
        status: "pending",
        status_label: "Queued",
        delivered_at: null,
        created_at: "2026-11-27T09:00:00+00:00",
      },
    ],
  },
];

const health: NotificationDeliveryHealthResponse = {
  scheduler_provided_by_platform: false,
  invocation: "python -m app.workers.notification_delivery --once",
  orchestrated_invocation: "python -m app.workers.operational_cycle --once",
  last_run: {
    id: "run-1",
    worker_id: "worker-a",
    status: "succeeded",
    transport_backend: "disabled",
    email_configured: false,
    claimed: 3,
    delivered: 1,
    suppressed: 0,
    deferred: 2,
    retried: 0,
    failed: 0,
    skipped: 0,
    error_class: "",
    started_at: "2026-11-27T10:00:00+00:00",
    finished_at: "2026-11-27T10:00:01+00:00",
  },
  last_successful_run: {
    id: "run-1",
    worker_id: "worker-a",
    status: "succeeded",
    transport_backend: "disabled",
    email_configured: false,
    claimed: 3,
    delivered: 1,
    suppressed: 0,
    deferred: 2,
    retried: 0,
    failed: 0,
    skipped: 0,
    error_class: "",
    started_at: "2026-11-27T10:00:00+00:00",
    finished_at: "2026-11-27T10:00:01+00:00",
  },
  has_ever_run: true,
  email: {
    backend: "disabled",
    configured: false,
    available: false,
    tls: true,
    from_address_configured: false,
    note: "Email delivery is NOT configured; email deliveries stay queued and are never reported as sent.",
  },
  counts: {
    queued: 4,
    in_flight: 0,
    delivered: 9,
    retrying: 1,
    failed: 2,
    suppressed: 0,
    needs_reconciliation: 1,
    due_now: 4,
  },
  limitations: [
    "The platform does not run a scheduler. Queued notifications are delivered only when the run-once command above is invoked by an operator or an external scheduler.",
  ],
};

const topology: NotificationDeliveryTopologyResponse = {
  commands: [
    {
      name: "notification_delivery",
      command: "python -m app.workers.notification_delivery --once",
      purpose: "Deliver queued in-app/email notifications with leases and retries.",
    },
    {
      name: "operational_cycle",
      command: "python -m app.workers.operational_cycle --once",
      purpose: "Run both workers in one guarded cycle.",
    },
  ],
  ordering: "sla_evaluation -> notification_delivery",
  overlap_guard: "The operational cycle takes a database lock row.",
  exit_codes: { "0": "success", "1": "failure", "2": "misuse", "3": "locked" },
  scheduler_provided_by_platform: false,
  installed_vs_invoked:
    "Installed code is not a running worker. Nothing is delivered until an operator or an external scheduler invokes one of these commands.",
};

const failedDelivery = {
  id: "delivery-failed",
  notification_id: "note-2",
  channel: "email" as const,
  channel_label: "Email",
  category: "sla_overdue",
  status: "failed" as const,
  status_label: "Failed",
  delivered_at: null,
  created_at: "2026-11-27T08:00:00+00:00",
  attempt_count: 3,
  max_attempts: 0,
  effective_max_attempts: 3,
  next_attempt_at: null,
  last_error_class: "smtp_recipient_refused",
  suppressed_reason: "",
  lease_owner_active: false,
};

const unconfirmedDelivery = {
  id: "delivery-unconfirmed",
  notification_id: "note-4",
  channel: "email" as const,
  channel_label: "Email",
  category: "escalation",
  status: "unknown" as const,
  status_label: "Unconfirmed (needs review)",
  delivered_at: null,
  created_at: "2026-11-27T08:10:00+00:00",
  attempt_count: 1,
  max_attempts: 0,
  effective_max_attempts: 3,
  next_attempt_at: null,
  last_error_class: "acceptance_unconfirmed",
  suppressed_reason: "",
  lease_owner_active: false,
};

const deliveries: NotificationDeliveryOperationsResponse = {
  items: [
    failedDelivery,
    unconfirmedDelivery,
    {
      id: "delivery-queued",
      notification_id: "note-3",
      channel: "email",
      channel_label: "Email",
      category: "workflow_assignment",
      status: "pending",
      status_label: "Queued",
      delivered_at: null,
      created_at: "2026-11-27T09:30:00+00:00",
      attempt_count: 0,
      max_attempts: 0,
      effective_max_attempts: 5,
      next_attempt_at: "2026-11-27T09:30:00+00:00",
      last_error_class: "",
      suppressed_reason: "",
      lease_owner_active: false,
    },
  ],
  pagination: { page: 1, page_size: 25, total: 2, total_pages: 1 },
  scope: "organisation",
};

beforeEach(() => {
  clearStoredSession();
  setStoredSessionToken("test-session-token", null);
});

afterEach(() => {
  cleanup();
  globalThis.fetch = originalFetch;
  vi.restoreAllMocks();
});

/* ── Presentation helpers ─────────────────────────────────────────────────── */

describe("Phase 19 delivery presentation helpers", () => {
  it("never presents a queued email as delivered", () => {
    expect(deliveryStatusLabel("pending")).toBe("Queued");
    expect(deliveryStatusLabel("processing")).toBe("Delivering");
    expect(deliveryStatusLabel("delivered")).toBe("Delivered");
    expect(deliveryStatusLabel("retryable_failed")).toBe("Retrying");
    expect(deliveryStatusLabel("failed")).toBe("Failed");
    expect(deliveryStatusLabel("suppressed")).toBe("Not sent — preference");
    // An ambiguous acceptance is never presented as delivered, nor as failed.
    expect(deliveryStatusLabel("unknown")).toBe("Unconfirmed — needs review");
    expect(deliveryStatusDescription({ status: "pending" } as never)).toMatch(/Nothing has been sent yet/);
    expect(deliveryStatusDescription({ status: "delivered", channel: "email" } as never)).toMatch(
      /mail server accepted/i
    );
    expect(deliveryStatusDescription({ status: "suppressed" } as never)).toMatch(/preferences/i);
    const unconfirmed = deliveryStatusDescription({ status: "unknown", channel: "email" } as never);
    expect(unconfirmed).toMatch(/may have accepted/i);
    expect(unconfirmed).toMatch(/not retried automatically/i);
    expect(unconfirmed).not.toMatch(/^The mail server accepted/);
  });

  it("maps states onto distinct badge styles", () => {
    expect(deliveryStatusBadgeClass("delivered")).toContain("badge-success");
    expect(deliveryStatusBadgeClass("failed")).toContain("badge-danger");
    expect(deliveryStatusBadgeClass("retryable_failed")).toContain("badge-warning");
    expect(deliveryStatusBadgeClass("processing")).toContain("badge-blue");
    expect(deliveryStatusBadgeClass("unknown")).toContain("badge-danger");
  });

  it("states worker and transport truth instead of implying a running scheduler", () => {
    expect(deliveryWorkerStatusLabel(null)).toBe("Delivery worker status unavailable");
    expect(deliveryWorkerStatusLabel({ ...health, has_ever_run: false })).toBe(
      "No delivery run recorded yet"
    );
    expect(deliveryWorkerStatusLabel(health)).toMatch(/^Last run /);
    expect(emailTransportSummary(health)).toMatch(/NOT configured/);
    expect(
      emailTransportSummary({ ...health, email: { ...health.email, backend: "smtp", configured: true } })
    ).toMatch(/requires a completed run/i);
  });

  it("renders timestamps defensively", () => {
    expect(formatDeliveryTimestamp("not-a-date")).toBe("—");
    expect(formatDeliveryTimestamp(null)).toBe("—");
    expect(formatDeliveryTimestamp("2026-11-27T09:00:00+00:00")).not.toBe("—");
  });
});

/* ── Notification centre ──────────────────────────────────────────────────── */

describe("Phase 19 notification centre", () => {
  it("renders category and delivery state, and marks a notification read", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith("/api/v1/notifications") && (!init?.method || init.method === "GET")) {
        return jsonResponse({ unread_count: 1, items: notificationItems });
      }
      if (url.endsWith("/api/v1/notifications/note-1/read")) {
        return jsonResponse({ id: "note-1", is_read: true });
      }
      return jsonResponse({});
    });
    globalThis.fetch = fetchMock as never;

    render(
      <RouterProvider>
        <NotificationCenterView />
      </RouterProvider>
    );

    const row = await screen.findByTestId("notification-row-note-1");
    expect(within(row).getByTestId("notification-category")).toHaveTextContent(
      "Workflow assignment"
    );
    // The email channel is queued — the UI must not call it sent.
    expect(within(row).getByTestId("notification-delivery-status")).toHaveTextContent("Queued");
    expect(screen.getByTestId("notification-delivery-notice")).toHaveTextContent(
      /never shown as delivered/i
    );

    await userEvent.click(within(row).getByRole("button", { name: /open notification/i }));
    await waitFor(() =>
      expect(
        fetchMock.mock.calls.some(([url]) => String(url).endsWith("/api/v1/notifications/note-1/read"))
      ).toBe(true)
    );
  });

  it("shows an empty state when there are no notifications", async () => {
    globalThis.fetch = vi.fn(async () =>
      jsonResponse({ unread_count: 0, items: [] })
    ) as never;

    render(
      <RouterProvider>
        <NotificationCenterView />
      </RouterProvider>
    );

    expect(await screen.findByTestId("notification-empty")).toHaveTextContent(/No notifications yet/);
  });

  it("surfaces an error state instead of an empty list when the request fails", async () => {
    globalThis.fetch = vi.fn(async () =>
      errorResponse(403, "AUTHORIZATION_DENIED", "You are not allowed to read notifications.")
    ) as never;

    render(
      <RouterProvider>
        <NotificationCenterView />
      </RouterProvider>
    );

    expect(await screen.findByTestId("notification-error")).toHaveTextContent(
      /not allowed to read notifications/i
    );
  });
});

/* ── Preferences ──────────────────────────────────────────────────────────── */

describe("Phase 19 notification preferences", () => {
  it("renders defaults, locks mandatory categories, and saves a scoped change", async () => {
    const saved: unknown[] = [];
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith("/api/v1/notifications/catalogue")) return jsonResponse(catalogue);
      if (url.endsWith("/api/v1/notifications/preferences")) {
        if (init?.method === "PUT") {
          const body = JSON.parse(String(init.body));
          saved.push(body);
          return jsonResponse({
            ...preferences,
            email_enabled: true,
            is_default: false,
            notes: preferences.notes,
          });
        }
        return jsonResponse(preferences);
      }
      return jsonResponse({});
    }) as never;

    render(
      <RouterProvider>
        <NotificationPreferencesView />
      </RouterProvider>
    );

    expect(await screen.findByTestId("notification-preferences")).toBeInTheDocument();

    // Mandatory category checkboxes are disabled; ordinary ones are not.
    const securityRow = await screen.findByTestId("category-row-security");
    const securityCheckboxes = within(securityRow).getAllByRole("checkbox");
    expect(securityCheckboxes.every((box) => (box as HTMLInputElement).disabled)).toBe(true);
    expect(within(securityRow).getByTestId("category-mandatory")).toBeInTheDocument();

    const assignmentRow = screen.getByTestId("category-row-workflow_assignment");
    const assignmentEmail = within(assignmentRow).getByLabelText("Workflow assignment email");
    expect(assignmentEmail).not.toBeDisabled();

    await userEvent.click(screen.getByTestId("toggle-email"));
    await userEvent.click(assignmentEmail);
    await userEvent.click(screen.getByTestId("notification-preferences-save"));

    expect(await screen.findByTestId("notification-preferences-notice")).toHaveTextContent(
      /saved/i
    );
    expect(saved).toHaveLength(1);
    expect(saved[0]).toMatchObject({
      email_enabled: true,
      category_overrides: { workflow_assignment: { in_app: true, email: true } },
    });
  });

  it("shows the server's refusal of an invalid preference change", async () => {
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith("/api/v1/notifications/catalogue")) return jsonResponse(catalogue);
      if (url.endsWith("/api/v1/notifications/preferences")) {
        if (init?.method === "PUT") {
          return errorResponse(
            422,
            "NOTIFICATION_PREFERENCE_INVALID",
            "Category 'security' is mandatory and cannot be disabled or overridden."
          );
        }
        return jsonResponse(preferences);
      }
      return jsonResponse({});
    }) as never;

    render(
      <RouterProvider>
        <NotificationPreferencesView />
      </RouterProvider>
    );

    await screen.findByTestId("category-row-security");
    await userEvent.click(screen.getByTestId("notification-preferences-save"));

    expect(await screen.findByTestId("notification-preferences-error")).toHaveTextContent(
      /mandatory/i
    );
  });
});

/* ── Administrative delivery operations ───────────────────────────────────── */

function mockOps(overrides?: {
  retryResponse?: () => Response;
  deliveries?: NotificationDeliveryOperationsResponse;
}) {
  const calls: string[] = [];
  globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    calls.push(`${init?.method || "GET"} ${url}`);
    if (url.endsWith("/api/v1/notifications/operations/health")) return jsonResponse(health);
    if (url.endsWith("/api/v1/notifications/operations/topology")) return jsonResponse(topology);
    if (url.includes("/api/v1/notifications/operations/deliveries/delivery-failed/attempts")) {
      return jsonResponse({
        delivery: failedDelivery,
        attempts: [
          {
            attempt_number: 1,
            channel: "email",
            outcome: "terminal_failure",
            error_class: "smtp_recipient_refused",
            retry_delay_seconds: 0,
            started_at: "2026-11-27T08:00:00+00:00",
            finished_at: "2026-11-27T08:00:01+00:00",
          },
        ],
      });
    }
    if (url.includes("/api/v1/notifications/operations/deliveries/delivery-failed/retry")) {
      return overrides?.retryResponse
        ? overrides.retryResponse()
        : jsonResponse({ delivery: failedDelivery, requeued: true, granted_max_attempts: 4 });
    }
    if (url.includes("/api/v1/notifications/operations/deliveries/delivery-unconfirmed/resolve")) {
      return jsonResponse({
        delivery: unconfirmedDelivery,
        resolution: "confirm_delivered",
        requeued: false,
      });
    }
    if (url.includes("/api/v1/notifications/operations/deliveries/delivery-unconfirmed/attempts")) {
      return jsonResponse({
        delivery: unconfirmedDelivery,
        attempts: [
          {
            attempt_number: 1,
            channel: "email",
            outcome: "unknown",
            error_class: "acceptance_unconfirmed",
            retry_delay_seconds: 0,
            started_at: "2026-11-27T08:10:00+00:00",
            finished_at: "2026-11-27T08:20:00+00:00",
          },
        ],
      });
    }
    if (url.includes("/api/v1/notifications/operations/deliveries")) {
      return jsonResponse(overrides?.deliveries || deliveries);
    }
    return jsonResponse({});
  }) as never;
  return calls;
}

describe("Phase 19 delivery operations console", () => {
  it("shows queue truth, worker state and per-row attempts", async () => {
    mockOps();
    render(
      <RouterProvider>
        <NotificationDeliveryOperationsView currentRole="admin" />
      </RouterProvider>
    );

    await screen.findByTestId("delivery-ops-table");
    expect(screen.getByTestId("delivery-worker-status")).toHaveTextContent(/^Last run /);
    expect(screen.getByTestId("delivery-scheduler-disclaimer")).toHaveTextContent(
      /does not run a scheduler/i
    );
    expect(screen.getByTestId("delivery-email-transport")).toHaveTextContent(/NOT configured/);
    expect(screen.getByTestId("delivery-health")).toHaveTextContent("Queued");
    // Failed rows expose the sanitised error class to an administrator.
    const failedRow = screen.getByTestId("delivery-row-delivery-failed");
    expect(within(failedRow).getByTestId("delivery-error-class")).toHaveTextContent(
      "smtp_recipient_refused"
    );

    await userEvent.click(screen.getByTestId("delivery-inspect-delivery-failed"));
    const attempts = await screen.findByTestId("delivery-attempts");
    expect(within(attempts).getByText("terminal_failure")).toBeInTheDocument();
    expect(within(attempts).getByText("smtp_recipient_refused")).toBeInTheDocument();
  });

  it("requires a written reason before an administrator can re-queue", async () => {
    const calls = mockOps();
    render(
      <RouterProvider>
        <NotificationDeliveryOperationsView currentRole="admin" />
      </RouterProvider>
    );

    await screen.findByTestId("delivery-ops-table");
    await userEvent.click(screen.getByTestId("delivery-inspect-delivery-failed"));
    await screen.findByTestId("delivery-retry-form");

    const submit = screen.getByTestId("delivery-retry-submit");
    expect(submit).toBeDisabled();
    await userEvent.type(screen.getByTestId("delivery-retry-reason"), "Provider rejected the address");
    expect(submit).not.toBeDisabled();
    await userEvent.click(submit);

    expect(await screen.findByTestId("delivery-ops-notice")).toHaveTextContent(/re-queued/i);
    expect(calls.some((call) => call.includes("POST") && call.includes("/retry"))).toBe(true);
  });

  it("refuses to offer retry to a non-administrator", async () => {
    mockOps();
    render(
      <RouterProvider>
        <NotificationDeliveryOperationsView currentRole="pm" />
      </RouterProvider>
    );

    await screen.findByTestId("delivery-ops-table");
    await userEvent.click(screen.getByTestId("delivery-inspect-delivery-failed"));
    expect(await screen.findByTestId("delivery-retry-readonly")).toHaveTextContent(
      /Only an administrator/i
    );
    expect(screen.queryByTestId("delivery-retry-submit")).toBeNull();
  });

  it("surfaces a refused retry (e.g. already delivered) as an error", async () => {
    mockOps({
      retryResponse: () =>
        errorResponse(
          409,
          "NOTIFICATION_DELIVERY_RETRY_REFUSED",
          "Only a failed or retrying delivery can be re-queued; this delivery is 'delivered'."
        ),
    });
    render(
      <RouterProvider>
        <NotificationDeliveryOperationsView currentRole="admin" />
      </RouterProvider>
    );

    await screen.findByTestId("delivery-ops-table");
    await userEvent.click(screen.getByTestId("delivery-inspect-delivery-failed"));
    await userEvent.type(screen.getByTestId("delivery-retry-reason"), "Try sending it again");
    await userEvent.click(screen.getByTestId("delivery-retry-submit"));

    expect(await screen.findByTestId("delivery-ops-error")).toHaveTextContent(
      /Only a failed or retrying delivery/i
    );
  });

  it("never offers a plain retry for an unconfirmed delivery", async () => {
    mockOps();
    render(
      <RouterProvider>
        <NotificationDeliveryOperationsView currentRole="admin" />
      </RouterProvider>
    );

    await screen.findByTestId("delivery-ops-table");
    await userEvent.click(screen.getByTestId("delivery-inspect-delivery-unconfirmed"));
    expect(await screen.findByTestId("delivery-unconfirmed-note")).toHaveTextContent(
      /will not be retried automatically/i
    );
    // An ambiguous send is resolved, not re-queued blindly: the ordinary retry form is not offered.
    expect(screen.queryByTestId("delivery-retry-form")).toBeNull();
    expect(await screen.findByTestId("delivery-resolve-form")).toBeInTheDocument();
  });

  it("requires a written reason before an administrator can resolve a delivery", async () => {
    const calls = mockOps();
    render(
      <RouterProvider>
        <NotificationDeliveryOperationsView currentRole="admin" />
      </RouterProvider>
    );

    await screen.findByTestId("delivery-ops-table");
    await userEvent.click(screen.getByTestId("delivery-inspect-delivery-unconfirmed"));
    const submit = await screen.findByTestId("delivery-resolve-submit");
    expect(submit).toBeDisabled();
    await userEvent.type(
      screen.getByTestId("delivery-resolve-reason"),
      "Mail server log confirms delivery"
    );
    expect(submit).not.toBeDisabled();
    await userEvent.click(submit);

    expect(await screen.findByTestId("delivery-ops-notice")).toHaveTextContent(/recorded as delivered/i);
    expect(
      calls.some(
        (call) => call.includes("POST") && call.includes("/delivery-unconfirmed/resolve")
      )
    ).toBe(true);
  });

  it("does not let a non-administrator resolve an unconfirmed delivery", async () => {
    mockOps();
    render(
      <RouterProvider>
        <NotificationDeliveryOperationsView currentRole="pm" />
      </RouterProvider>
    );

    await screen.findByTestId("delivery-ops-table");
    await userEvent.click(screen.getByTestId("delivery-inspect-delivery-unconfirmed"));
    expect(await screen.findByTestId("delivery-resolve-readonly")).toHaveTextContent(
      /Only an administrator/i
    );
    expect(screen.queryByTestId("delivery-resolve-submit")).toBeNull();
  });

  it("shows an empty state for a filter with no matches", async () => {
    mockOps({
      deliveries: {
        items: [],
        pagination: { page: 1, page_size: 25, total: 0, total_pages: 0 },
        scope: "organisation",
      },
    });
    render(
      <RouterProvider>
        <NotificationDeliveryOperationsView currentRole="admin" />
      </RouterProvider>
    );

    expect(await screen.findByTestId("delivery-ops-empty")).toHaveTextContent(
      /No deliveries match this filter/
    );
    expect(screen.getByTestId("delivery-topology")).toHaveTextContent(
      /Installed code is not a running worker/
    );
  });
});
