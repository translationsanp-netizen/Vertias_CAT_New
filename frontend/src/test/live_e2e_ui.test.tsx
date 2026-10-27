import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { App } from "../App";

const liveOrigin = process.env.TMU_CAT_LIVE_API_ORIGIN;
const originalFetch = globalThis.fetch;

describe.runIf(Boolean(liveOrigin))("Unmocked React UI -> Live FastAPI/SQLite E2E", () => {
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
    "creates RTL Dari project, ingests DOCX, blocks broken tags, persists confirmed edit across remount, and exports validated DOCX",
    async () => {
      const user = userEvent.setup();
      const { unmount } = render(<App />);

      // Wait for live API health check
      await waitFor(() => {
        expect(screen.getByText(/healthy \(sqlite\)/i)).toBeInTheDocument();
      });

      // 1. Create a real project (en-US -> fa-AF Dari RTL)
      const nameInput = screen.getByLabelText(/Project Name/i);
      await user.type(nameInput, "UI Live E2E Dari Contract");
      await user.click(screen.getByRole("button", { name: /Create Project/i }));

      // 2. Generate and ingest real OOXML sample DOCX
      const genBtn = await screen.findByRole("button", { name: /Generate Rich Sample DOCX/i });
      await user.click(genBtn);

      // 3. Wait for CAT Editor Grid to open and verify RTL target textarea direction
      const firstTextarea = (await screen.findByLabelText(
        /Target segment 1/i
      )) as HTMLTextAreaElement;
      expect(firstTextarea.getAttribute("dir")).toBe("rtl");
      expect(screen.getByTestId("active-save-state")).toHaveTextContent("Saved");

      // 4. Type translation -> verify UI immediately marks "Unsaved Draft" (never falsely Saved!)
      await user.type(firstTextarea, "موافقتنامه خدمات ترجمه فرامرزی");
      expect(screen.getByTestId("active-save-state")).toHaveTextContent("Unsaved Draft");

      // 5. Confirm & advance -> persists to SQLite and advances to segment #2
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

      // Click "Insert Missing Tags" helper button to restore all required inline tags & placeholders, then Confirm!
      await user.click(screen.getByRole("button", { name: /Insert Missing Tags/i }));
      await user.click(screen.getByRole("button", { name: /Confirm & Next/i }));

      await waitFor(() => {
        expect(screen.getByLabelText(/Target segment 3/i)).toBeInTheDocument();
      });

      // 6. Unmount entire React tree (simulating full browser refresh) and remount against live DB!
      unmount();
      render(<App />);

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

      const dlLink = await screen.findByTestId("download-docx-link");
      const href = dlLink.getAttribute("href")!;
      expect(href).toMatch(/^\/api\/v1\/artifacts\//);

      // Fetch actual reconstructed .docx bytes from the live server and verify PK ZIP magic signature!
      const docxRes = await fetch(href);
      expect(docxRes.status).toBe(200);
      const buf = new Uint8Array(await docxRes.arrayBuffer());
      expect([buf[0], buf[1], buf[2], buf[3]]).toEqual([0x50, 0x4b, 0x03, 0x04]);
    },
    30000
  );
});
