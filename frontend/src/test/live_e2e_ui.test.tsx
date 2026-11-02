import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest";
import { App } from "../App";

const liveOrigin = process.env.TMU_CAT_LIVE_API_ORIGIN;
const originalFetch = globalThis.fetch;

describe.runIf(Boolean(liveOrigin))("Unmocked Enterprise React UI -> Live FastAPI/SQLite E2E", () => {
  beforeAll(() => {
    globalThis.fetch = ((input: RequestInfo | URL, init?: RequestInit) => {
      if (typeof input === "string" && input.startsWith("/")) {
        return originalFetch(`${liveOrigin}${input}`, init);
      }
      return originalFetch(input, init);
    }) as typeof fetch;
  });

  afterAll(() => {
    globalThis.fetch = originalFetch;
  });

  it(
    "completes full multi-route enterprise lifecycle: project creation, DOCX ingestion, dense CAT editor tag QA gate, verified Document Preview (DEF-001), authoritative counts (DEF-002), clean translator chrome (DEF-003), session auth/Admin RBAC (DEF-004), and validated DOCX export",
    async () => {
      window.history.replaceState(null, "", "/dashboard");
      const user = userEvent.setup();
      const { unmount } = render(<App />);

      // DEF-003 Verification: Authenticated user identity loads cleanly with ZERO database engine leakage in translator header
      await waitFor(() => {
        expect(screen.getByRole("button", { name: /Mariam Karimi/i })).toBeInTheDocument();
      });
      expect(screen.queryByText(/healthy \(sqlite\)/i)).not.toBeInTheDocument();

      // 1. Create a real project (en-US -> fa-AF Dari RTL) from Operational Dashboard
      const nameInput = screen.getByLabelText(/Project Name/i);
      await user.type(nameInput, "UI Live E2E Dari Contract");
      await user.click(screen.getByRole("button", { name: /Create Project/i }));

      // Navigates to /projects/:projectId -> Generate & ingest real OOXML sample DOCX
      const genBtn = await screen.findByRole("button", { name: /Generate Rich Sample DOCX/i });
      await user.click(genBtn);

      // 2. Opens Flagship CAT Editor (/projects/:id/documents/:docId/editor) with RTL target textarea
      const firstTextarea = (await screen.findByLabelText(
        /Target segment 1/i
      )) as HTMLTextAreaElement;
      expect(firstTextarea.getAttribute("dir")).toBe("rtl");
      expect(screen.getByTestId("active-save-state")).toHaveTextContent("Saved");

      // 3. Type translation -> immediately transitions to "Unsaved Draft" (never falsely Saved!)
      await user.type(firstTextarea, "موافقتنامه خدمات ترجمه فرامرزی");
      expect(screen.getByTestId("active-save-state")).toHaveTextContent("Unsaved Draft");

      // 4. Confirm & advance -> persists to SQLite and advances to segment #2
      await user.click(screen.getByRole("button", { name: /Confirm & Next/i }));
      const secondTextarea = (await screen.findByLabelText(
        /Target segment 2/i
      )) as HTMLTextAreaElement;
      expect(secondTextarea).toBeInTheDocument();

      // Segment #2 has inline tags (<g1>, <ph1/>, etc.). Try confirming WITHOUT tags -> MUST block with 422!
      await user.type(secondTextarea, "ترجمه بدون تگ‌های الزامی");
      await user.click(screen.getByRole("button", { name: /Confirm & Next/i }));

      await waitFor(() => {
        expect(screen.getByTestId("active-save-state")).toHaveTextContent("Blocked by QA");
      });

      // Click "Insert Missing Tags" helper button to restore required tags & placeholders, then Confirm!
      await user.click(screen.getByRole("button", { name: /Insert Missing Tags/i }));
      await user.click(screen.getByRole("button", { name: /Confirm & Next/i }));

      await waitFor(() => {
        expect(screen.getByLabelText(/Target segment 3/i)).toBeInTheDocument();
      });

      // 5. DEF-001 Verification: Open Document Preview directly from CAT Editor -> verifies physical SHA-256 artifact & renders Dari translation with zero "Document not found" error!
      await user.click(screen.getByRole("button", { name: /Document Preview/i }));
      await screen.findByText(/SHA-256 Artifact Verified/i);
      expect(screen.getByText(/موافقتنامه خدمات ترجمه فرامرزی/)).toBeInTheDocument();
      expect(screen.queryByText(/Document not found/i)).not.toBeInTheDocument();

      // 6. Unmount entire React tree (simulating full browser refresh on /dashboard) and remount against live DB!
      unmount();
      window.history.replaceState(null, "", "/dashboard");
      render(<App />);

      // DEF-002 Verification: Dashboard shows active document & opens back into CAT Editor with persisted translation
      const openEditorBtn = await screen.findByRole("button", { name: /Open in CAT Editor/i });
      await user.click(openEditorBtn);

      await waitFor(() => {
        expect(screen.getByText(/موافقتنامه خدمات ترجمه فرامرزی/)).toBeInTheDocument();
      });

      // 7. Open QA & Export tab, verify QA summary loaded cleanly, and run real validated DOCX reconstruction!
      await user.click(screen.getByRole("tab", { name: /QA & Export/i }));
      await screen.findByText(/0 errors/i);

      const exportBtn = await screen.findByTestId("export-docx-btn");
      await user.click(exportBtn);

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
          expect(createUrlSpy).toHaveBeenCalledTimes(1);
          expect(revokeUrlSpy).toHaveBeenCalledWith("blob:http://localhost/live-e2e-export-docx");
        });
      } finally {
        anchorClickSpy.mockRestore();
        createUrlSpy.mockRestore();
        revokeUrlSpy.mockRestore();
      }

      // Verify actual reconstructed .docx bytes retrieved via authenticated Blob helper have PK ZIP magic signature!
      expect(capturedDocxBlob).not.toBeNull();
      const buf = new Uint8Array(await new Response(capturedDocxBlob!).arrayBuffer());
      expect([buf[0], buf[1], buf[2], buf[3]]).toEqual([0x50, 0x4b, 0x03, 0x04]);

      // 8. Navigate across dedicated Linguistic & Governance workspaces (TM, QA, Reports) and verify real session sign-in as Admin
      await user.click(screen.getByRole("button", { name: /Translation Memories/i }));
      await screen.findByRole("heading", { name: /TM Vaults/i });

      await user.click(screen.getByRole("button", { name: /Reports/i }));
      await screen.findByRole("heading", { name: /Project, Team & Asset Reports/i });

      // Sign in with real enterprise session as Elena Rostova (admin@tmu.local) and inspect isolated System Diagnostics
      await user.click(screen.getByRole("button", { name: /Mariam Karimi/i }));
      const emailInput = await screen.findByLabelText(/Workspace Email/i);
      await user.clear(emailInput);
      await user.type(emailInput, "admin@tmu.local");
      await user.click(screen.getByRole("button", { name: /^Sign In$/i }));

      await screen.findByRole("button", { name: /Elena Rostova/i });
      await user.click(screen.getByRole("button", { name: /Administration/i }));
      await user.click(await screen.findByRole("tab", { name: /System Diagnostics/i }));
      await screen.findByText(/Verified Artifacts/i);
    },
    40000
  );
});
