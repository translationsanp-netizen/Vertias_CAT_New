import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { clearStoredSession } from "../api/client";
import { App } from "../App";

const liveOrigin = process.env.TMU_CAT_LIVE_API_ORIGIN;
const e2eTranslatorEmail = process.env.TMU_CAT_E2E_TRANSLATOR_EMAIL || "";
const e2eAdminEmail = process.env.TMU_CAT_E2E_ADMIN_EMAIL || "";
const e2ePassword = process.env.TMU_CAT_E2E_PASSWORD || "";
const originalFetch = globalThis.fetch;

describe.runIf(Boolean(liveOrigin && e2ePassword))(
  "Unmocked Enterprise React UI -> Live FastAPI Hardened Session E2E",
  () => {
    beforeAll(() => {
      globalThis.fetch = ((input: RequestInfo | URL, init?: RequestInit) => {
        if (typeof input === "string" && input.startsWith("/")) {
          return originalFetch(`${liveOrigin}${input}`, init);
        }
        return originalFetch(input, init);
      }) as typeof fetch;
    });

    beforeEach(() => {
      clearStoredSession();
    });

    afterAll(() => {
      clearStoredSession();
      globalThis.fetch = originalFetch;
    });

    it(
      "enforces /login redirect for unauthenticated visitors, authenticates via POST /api/v1/auth/login, completes DOCX upload/editor/preview/export/download with Bearer session, preserves session on refresh, and enforces logout + Admin RBAC",
      async () => {
        window.history.replaceState(null, "", "/dashboard");
        const user = userEvent.setup();
        const { unmount } = render(<App />);

        // 1. Unauthenticated visitor at /dashboard MUST redirect to /login and never see dashboard first
        await screen.findByTestId("login-page");
        expect(window.location.pathname).toBe("/login");
        expect(
          screen.queryByRole("heading", { name: /Localization Operations Dashboard/i })
        ).not.toBeInTheDocument();

        // 2. Sign in as Translator via real /api/v1/auth/login
        await user.type(screen.getByLabelText(/Email Address/i), e2eTranslatorEmail);
        await user.type(screen.getByLabelText(/^Password$/i), e2ePassword);
        await user.click(screen.getByTestId("login-submit-btn"));

        // Reaches Operational Dashboard with authenticated Translator profile & zero DB leakage
        await waitFor(() => {
          expect(screen.getByTestId("active-user-profile-btn")).toHaveTextContent(
            /Mariam Karimi/i
          );
        });
        expect(window.location.pathname).toBe("/dashboard");
        expect(screen.queryByText(/healthy \(sqlite\)/i)).not.toBeInTheDocument();

        // 3. Create project & upload real multipart .docx with Bearer token
        const nameInput = screen.getByLabelText(/Project Name/i);
        await user.type(nameInput, "UI Live E2E Hardened Auth Dari");
        await user.click(screen.getByRole("button", { name: /Create Project/i }));

        const genBtn = await screen.findByRole("button", {
          name: /Generate Rich Sample DOCX/i,
        });
        await user.click(genBtn);

        // 4. Translate & confirm in CAT Editor
        const firstTextarea = (await screen.findByLabelText(
          /Target segment 1/i
        )) as HTMLTextAreaElement;
        expect(firstTextarea.getAttribute("dir")).toBe("rtl");
        await user.type(firstTextarea, "موافقتنامه خدمات ترجمه فرامرزی");
        await user.click(screen.getByRole("button", { name: /Confirm & Next/i }));

        const secondTextarea = (await screen.findByLabelText(
          /Target segment 2/i
        )) as HTMLTextAreaElement;
        await user.type(secondTextarea, "ترجمه بدون تگ‌های الزامی");
        await user.click(screen.getByRole("button", { name: /Confirm & Next/i }));
        await waitFor(() => {
          expect(screen.getByTestId("active-save-state")).toHaveTextContent("Blocked by QA");
        });

        await user.click(screen.getByRole("button", { name: /Insert Missing Tags/i }));
        await user.click(screen.getByRole("button", { name: /Confirm & Next/i }));
        await waitFor(() => {
          expect(screen.getByLabelText(/Target segment 3/i)).toBeInTheDocument();
        });

        // 5. Verified Document Preview
        await user.click(screen.getByRole("button", { name: /Document Preview/i }));
        await screen.findByText(/SHA-256 Artifact Verified/i);

        // 6. Browser refresh simulation: unmount & remount at /dashboard — preserves valid Bearer session!
        unmount();
        window.history.replaceState(null, "", "/dashboard");
        render(<App />);

        const openEditorBtn = await screen.findByRole("button", {
          name: /Open in CAT Editor/i,
        });
        await user.click(openEditorBtn);
        await waitFor(() => {
          expect(screen.getByText(/موافقتنامه خدمات ترجمه فرامرزی/)).toBeInTheDocument();
        });

        // 7. Export & authenticated Bearer download
        await user.click(screen.getByRole("tab", { name: /QA & Export/i }));
        await screen.findByText(/0 errors/i);
        await user.click(await screen.findByTestId("export-docx-btn"));

        const dlBtn = await screen.findByTestId("download-docx-link");
        let capturedDocxBlob: Blob | null = null;
        const createUrlSpy = vi
          .spyOn(URL, "createObjectURL")
          .mockImplementation((obj: Blob | MediaSource) => {
            capturedDocxBlob = obj as Blob;
            return "blob:http://localhost/live-e2e-export-docx";
          });
        const revokeUrlSpy = vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => {});
        const anchorClickSpy = vi
          .spyOn(HTMLAnchorElement.prototype, "click")
          .mockImplementation(() => {});

        try {
          await user.click(dlBtn);
          await waitFor(() => {
            expect(capturedDocxBlob).not.toBeNull();
            expect(revokeUrlSpy).toHaveBeenCalledWith(
              "blob:http://localhost/live-e2e-export-docx"
            );
          });
        } finally {
          createUrlSpy.mockRestore();
          revokeUrlSpy.mockRestore();
          anchorClickSpy.mockRestore();
        }

        const buf = new Uint8Array(await new Response(capturedDocxBlob!).arrayBuffer());
        expect([buf[0], buf[1], buf[2], buf[3]]).toEqual([0x50, 0x4b, 0x03, 0x04]);

        // 8. Sign out -> revokes session & redirects to /login; sign in as Admin -> inspect System Diagnostics
        await user.click(screen.getByTestId("logout-btn"));
        await screen.findByTestId("login-page");
        expect(window.location.pathname).toBe("/login");

        await user.type(screen.getByLabelText(/Email Address/i), e2eAdminEmail);
        await user.type(screen.getByLabelText(/^Password$/i), e2ePassword);
        await user.click(screen.getByTestId("login-submit-btn"));

        await waitFor(() => {
          expect(screen.getByTestId("active-user-profile-btn")).toHaveTextContent(
            /Elena Rostova/i
          );
        });
        await user.click(screen.getAllByRole("button", { name: /^Administration$/i })[0]);
        await user.click(await screen.findByRole("tab", { name: /System Diagnostics/i }));
        await screen.findByText(/Verified Artifacts/i);
      },
      45000
    );
  }
);
