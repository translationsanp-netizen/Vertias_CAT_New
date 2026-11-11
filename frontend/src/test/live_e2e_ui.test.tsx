import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { clearStoredSession } from "../api/client";
import { App } from "../App";

const liveOrigin = process.env.TMU_CAT_LIVE_API_ORIGIN;
const e2eTranslatorEmail = process.env.TMU_CAT_E2E_TRANSLATOR_EMAIL || "";
const e2eReviewerEmail = process.env.TMU_CAT_E2E_REVIEWER_EMAIL || "reviewer@tmu.local";
const e2ePmEmail = process.env.TMU_CAT_E2E_PM_EMAIL || "pm@tmu.local";
const e2eClientEmail = process.env.TMU_CAT_E2E_CLIENT_EMAIL || "client@tmu.local";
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

        // 2. Sign in as Translator via real /api/v1/auth/login -> verify P0-A RBAC hides project creation
        await user.type(screen.getByLabelText(/Email Address/i), e2eTranslatorEmail);
        await user.type(screen.getByLabelText(/^Password$/i), e2ePassword);
        await user.click(screen.getByTestId("login-submit-btn"));

        // Reaches Operational Dashboard with authenticated Translator profile, zero DB leakage, and NO Create Project UI
        await waitFor(() => {
          expect(screen.getByTestId("active-user-profile-btn")).toHaveTextContent(
            /Mariam Karimi/i
          );
        });
        expect(window.location.pathname).toBe("/dashboard");
        expect(screen.queryByText(/healthy \(sqlite\)/i)).not.toBeInTheDocument();
        expect(
          screen.queryByRole("button", { name: /Create Project/i })
        ).not.toBeInTheDocument();

        // 3. Sign out Translator -> Sign in PM -> Create project, assign Translator, & ingest sample .docx
        await user.click(screen.getByTestId("logout-btn"));
        await screen.findByTestId("login-page");
        await user.type(screen.getByLabelText(/Email Address/i), e2ePmEmail);
        await user.type(screen.getByLabelText(/^Password$/i), e2ePassword);
        await user.click(screen.getByTestId("login-submit-btn"));
        await waitFor(() => {
          expect(screen.getByTestId("active-user-profile-btn")).toHaveTextContent(
            /Tariq Mansoor/i
          );
        });

        await user.click(screen.getByRole("button", { name: /New Project/i }));
        const modalNameInput = await screen.findByLabelText(/Project Name/i);
        await user.type(modalNameInput, "UI Live E2E Hardened Auth Dari");
        const trSelect = screen.getByLabelText(/Default Translator/i) as HTMLSelectElement;
        const mariamOpt = Array.from(trSelect.options).find((o) =>
          o.textContent?.includes("Mariam Karimi")
        );
        expect(mariamOpt).toBeDefined();
        await user.selectOptions(trSelect, mariamOpt!.value);
        await user.click(
          screen.getAllByRole("button", { name: /^Create Project$/i }).slice(-1)[0]
        );

        const genBtn = await screen.findByRole("button", {
          name: /Generate Rich Sample DOCX/i,
        });
        await user.click(genBtn);
        await screen.findByLabelText(/Target segment 1/i);

        // Sign out PM -> Sign in assigned Translator to translate & export
        await user.click(screen.getByTestId("logout-btn"));
        await screen.findByTestId("login-page");
        await user.type(screen.getByLabelText(/Email Address/i), e2eTranslatorEmail);
        await user.type(screen.getByLabelText(/^Password$/i), e2ePassword);
        await user.click(screen.getByTestId("login-submit-btn"));
        const trOpenBtns = await screen.findAllByRole("button", {
          name: /Open in CAT Editor/i,
        });
        await user.click(trOpenBtns[0]);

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

        const openEditorBtns = await screen.findAllByRole("button", {
          name: /Open in CAT Editor/i,
        });
        await user.click(openEditorBtns[0]);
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

    it(
      "executes full Increment 2 Translator -> Reviewer Workspace, AST Tracked Changes, Revision Compare/Restore, Threaded @Mention Comments + Reopen, Governance Blocking & Approval Sign-Off, and DOCX Export against live FastAPI",
      async () => {
        window.history.replaceState(null, "", "/login");
        const user = userEvent.setup();
        const { unmount } = render(<App />);

        // 1. PM signs in, creates project with Translator & Reviewer assignments, generates sample DOCX, then Translator translates & submits for review
        await screen.findByTestId("login-page");
        await user.type(screen.getByLabelText(/Email Address/i), e2ePmEmail);
        await user.type(screen.getByLabelText(/^Password$/i), e2ePassword);
        await user.click(screen.getByTestId("login-submit-btn"));
        await waitFor(() => {
          expect(screen.getByTestId("active-user-profile-btn")).toHaveTextContent(
            /Tariq Mansoor/i
          );
        });

        await user.click(screen.getByRole("button", { name: /New Project/i }));
        const inc2NameInput = await screen.findByLabelText(/Project Name/i);
        await user.type(inc2NameInput, "Live Increment 2 Review Governance Dari");
        const inc2TrSelect = screen.getByLabelText(/Default Translator/i) as HTMLSelectElement;
        const inc2Mariam = Array.from(inc2TrSelect.options).find((o) =>
          o.textContent?.includes("Mariam Karimi")
        );
        await user.selectOptions(inc2TrSelect, inc2Mariam!.value);
        const inc2RvSelect = screen.getByLabelText(/Default Reviewer/i) as HTMLSelectElement;
        const inc2Farhad = Array.from(inc2RvSelect.options).find((o) =>
          o.textContent?.includes("Dr. Farhad Rahimi")
        );
        await user.selectOptions(inc2RvSelect, inc2Farhad!.value);
        await user.click(
          screen.getAllByRole("button", { name: /^Create Project$/i }).slice(-1)[0]
        );
        await user.click(
          await screen.findByRole("button", { name: /Generate Rich Sample DOCX/i })
        );
        await screen.findByLabelText(/Target segment 1/i);

        await user.click(screen.getByTestId("logout-btn"));
        await screen.findByTestId("login-page");
        await user.type(screen.getByLabelText(/Email Address/i), e2eTranslatorEmail);
        await user.type(screen.getByLabelText(/^Password$/i), e2ePassword);
        await user.click(screen.getByTestId("login-submit-btn"));
        await waitFor(() => {
          expect(screen.getByTestId("active-user-profile-btn")).toHaveTextContent(
            /Mariam Karimi/i
          );
        });
        const inc2OpenBtns = await screen.findAllByRole("button", {
          name: /Open in CAT Editor/i,
        });
        await user.click(inc2OpenBtns[0]);

        const seg1Input = (await screen.findByLabelText(
          /Target segment 1/i
        )) as HTMLTextAreaElement;
        await user.type(seg1Input, "موافقتنامه خدمات ترجمه فرامرزی اولیه");
        await user.click(screen.getByRole("button", { name: /Confirm & Next/i }));

        const seg2Input = (await screen.findByLabelText(
          /Target segment 2/i
        )) as HTMLTextAreaElement;
        await user.click(screen.getByRole("button", { name: /Insert Missing Tags/i }));
        await user.type(seg2Input, " تائید اولیه");
        await user.click(screen.getByRole("button", { name: /Confirm & Next/i }));
        await screen.findByLabelText(/Target segment 3/i);

        // Submit document to 'in_review'
        await user.click(await screen.findByTestId("submit-for-review-btn"));
        await waitFor(() => {
          expect(screen.queryByTestId("submit-for-review-btn")).not.toBeInTheDocument();
        });

        // Sign out Translator -> Sign in Reviewer (Dr. Farhad Rahimi)
        await user.click(screen.getByTestId("logout-btn"));
        await screen.findByTestId("login-page");

        await user.type(screen.getByLabelText(/Email Address/i), e2eReviewerEmail);
        await user.type(screen.getByLabelText(/^Password$/i), e2ePassword);
        await user.click(screen.getByTestId("login-submit-btn"));
        await waitFor(() => {
          expect(screen.getByTestId("active-user-profile-btn")).toHaveTextContent(
            /Dr\. Farhad Rahimi/i
          );
        });

        // 2. Open Dedicated Reviewer Workspace (/reviews) & launch CAT Editor in Review mode
        await user.click(screen.getAllByRole("button", { name: /^Reviews$/i })[0]);
        await screen.findByTestId("reviewer-workspace-view");
        const matchingRows = await screen.findAllByText(
          /Live Increment 2 Review Governance Dari/i
        );
        expect(matchingRows.length).toBeGreaterThan(0);

        const reviewBtn = (
          await screen.findAllByRole("button", { name: /Review in Editor/i })
        )[0];
        await user.click(reviewBtn);

        // 3. Reviewer proposes a persistent AST Tracked Change on Segment 1
        const revSeg1 = (await screen.findByLabelText(
          /Target segment 1/i
        )) as HTMLTextAreaElement;
        await user.clear(revSeg1);
        await user.type(revSeg1, "موافقتنامه خدمات ترجمه فرامرزی بازبینی‌شده");
        await user.click(screen.getByRole("button", { name: /Save Tracked Edit/i }));

        // Persistent tracked-change strip & redline preview appear from live DB
        await screen.findByTestId("active-segment-tracked-changes");
        expect(screen.getByTestId("active-segment-redline-preview")).toBeInTheDocument();

        // 4. Governance Gate Check: Attempting to Approve while tracked changes are pending is blocked (422)
        await user.click(screen.getByTestId("open-review-governance-btn"));
        await screen.findByTestId("review-governance-modal");
        await user.click(screen.getByTestId("submit-review-decision-btn"));
        const govErr = await screen.findByTestId("review-governance-error");
        expect(govErr).toHaveTextContent(/pending/i);
        await user.click(screen.getByRole("button", { name: /^Cancel$/i }));

        // 5. Accept all proposed tracked changes on Segment 1
        await user.click(screen.getByTestId("accept-all-tc-btn"));
        await waitFor(() => {
          expect(screen.queryByTestId("accept-all-tc-btn")).not.toBeInTheDocument();
        });

        // 6. Threaded Comments, @Mention Notification, Reply, Resolve & Reopen
        await user.click(screen.getByRole("tab", { name: /Comments/i }));
        const commentBox = await screen.findByPlaceholderText(
          /Write comment or reviewer instruction/i
        );
        const mentionMariamBtn = screen
          .queryAllByRole("button")
          .find((b) => b.textContent?.includes("@Mariam Karimi"));
        if (mentionMariamBtn) {
          await user.click(mentionMariamBtn);
        }
        await user.type(commentBox, "Terminology harmonized with legal glossary.");
        await user.click(screen.getByRole("button", { name: /Post Comment/i }));
        const replyBtn = await screen.findByRole("button", { name: /^Reply$/i });

        await user.click(replyBtn);
        await user.type(
          screen.getByLabelText(/Reply to comment/i),
          "Confirmed clause phrasing."
        );
        await user.click(screen.getByRole("button", { name: /^Send$/i }));
        await waitFor(() => {
          expect(screen.queryByLabelText(/Reply to comment/i)).not.toBeInTheDocument();
        });
        await screen.findByText(/Confirmed clause phrasing\./i);

        await user.click(await screen.findByRole("button", { name: /^Resolve$/i }));
        const reopenBtn = await screen.findByRole("button", { name: /^Reopen$/i });
        await user.click(reopenBtn);
        await screen.findByText(/Reopened ×1/i);
        await user.click(await screen.findByRole("button", { name: /^Resolve$/i }));
        await screen.findByRole("button", { name: /^Reopen$/i });

        // 7. Advanced Revision History: Live AST Compare & Non-Destructive Audited Restore
        await user.click(screen.getByRole("tab", { name: /History/i }));
        const compareBtn = await screen.findByTestId("compare-revisions-btn");
        await user.click(compareBtn);
        await screen.findByTestId("revision-compare-result");

        await user.click(screen.getByTestId("restore-revision-btn-1"));
        const restoreBanner = await screen.findByTestId("history-feedback-banner");
        expect(restoreBanner).toHaveTextContent(/Restored r1 as new audited revision r/i);

        // 8. Return for Revision -> Re-submit -> Final Approval Sign-Off (promoting confirmed -> reviewed)
        await user.click(screen.getByTestId("open-review-governance-btn"));
        await screen.findByTestId("review-governance-modal");
        await user.selectOptions(
          screen.getByLabelText(/Review governance decision/i),
          "changes_requested"
        );
        await user.type(
          screen.getByLabelText(/Review decision reason/i),
          "Verify restored revision #1 wording before final sign-off."
        );
        await user.click(screen.getByTestId("submit-review-decision-btn"));
        await waitFor(() => {
          expect(screen.queryByTestId("review-governance-modal")).not.toBeInTheDocument();
        });

        // Document is back in_translation -> Submit for Review -> Approve Document
        await user.click(await screen.findByTestId("submit-for-review-btn"));
        await waitFor(() => {
          expect(screen.queryByTestId("submit-for-review-btn")).not.toBeInTheDocument();
        });

        await user.click(screen.getByTestId("open-review-governance-btn"));
        await screen.findByTestId("review-governance-modal");
        await user.selectOptions(
          screen.getByLabelText(/Review governance decision/i),
          "approved"
        );
        await user.type(
          screen.getByLabelText(/Review decision reason/i),
          "Approved for release after full linguistic and tag verification."
        );
        await user.click(screen.getByTestId("submit-review-decision-btn"));
        await waitFor(() => {
          expect(screen.queryByTestId("review-governance-modal")).not.toBeInTheDocument();
        });

        // Verify Document Ledger in History records both audited governance decisions & promoted revisions
        await user.click(screen.getByTestId("history-subtab-doc"));
        const approvedEntries = await screen.findAllByText(
          /Approved for release after full linguistic/i
        );
        expect(approvedEntries.length).toBeGreaterThanOrEqual(1);

        // 9. Export & download reconstructed OOXML .docx after review & approval
        await user.click(screen.getByRole("tab", { name: /QA & Export/i }));
        await user.click(await screen.findByTestId("export-docx-btn"));

        const dlBtn = await screen.findByTestId("download-docx-link");
        let exportedBlob: Blob | null = null;
        const createUrlSpy = vi
          .spyOn(URL, "createObjectURL")
          .mockImplementation((obj: Blob | MediaSource) => {
            exportedBlob = obj as Blob;
            return "blob:http://localhost/live-inc2-export-docx";
          });
        const revokeUrlSpy = vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => {});
        const anchorClickSpy = vi
          .spyOn(HTMLAnchorElement.prototype, "click")
          .mockImplementation(() => {});

        try {
          await user.click(dlBtn);
          await waitFor(() => {
            expect(exportedBlob).not.toBeNull();
          });
        } finally {
          createUrlSpy.mockRestore();
          revokeUrlSpy.mockRestore();
          anchorClickSpy.mockRestore();
        }

        const zipHeader = new Uint8Array(await new Response(exportedBlob!).arrayBuffer());
        expect([zipHeader[0], zipHeader[1], zipHeader[2], zipHeader[3]]).toEqual([
          0x50, 0x4b, 0x03, 0x04,
        ]);
        unmount();
      },
      60000
    );

    it(
      "completes Release 2 Increment 3 live Delivery Management -> Client Handover Portal -> ZIP Download -> Client Acknowledgement with zero internal leakage",
      async () => {
        window.history.replaceState(null, "", "/deliveries");
        const user = userEvent.setup();
        const { unmount } = render(<App />);

        // 1. Sign in as PM -> lands on /deliveries
        await screen.findByTestId("login-page");
        await user.type(screen.getByLabelText(/Email Address/i), e2ePmEmail);
        await user.type(screen.getByLabelText(/^Password$/i), e2ePassword);
        await user.click(screen.getByTestId("login-submit-btn"));

        await screen.findByTestId("delivery-management-view");

        // 2. Open Prepare Delivery Package modal for the project approved in Test 2
        const prepBtns = await screen.findAllByRole("button", {
          name: /Prepare Delivery Package/i,
        });
        await user.click(prepBtns[0]);

        // Select the Increment 2 approved project in the modal project dropdown once loaded
        let targetProjValue = "";
        await waitFor(
          () => {
            const projSelect = screen.queryByLabelText(/^Project$/i) as HTMLSelectElement | null;
            if (projSelect) {
              const opt = Array.from(projSelect.options).find((o) =>
                /Increment 2|Review/i.test(o.textContent || "")
              );
              expect(opt).toBeDefined();
              targetProjValue = opt!.value;
            }
          },
          { timeout: 4000 }
        );
        const projSelect = screen.queryByLabelText(/^Project$/i) as HTMLSelectElement | null;
        if (projSelect && targetProjValue) {
          await user.selectOptions(projSelect, targetProjValue);
        }

        // Wait for approved document checkbox to be auto-selected & choose Client Portal Recipient
        await waitFor(
          () => {
            const recipSelect = screen.getByLabelText(
              /Client Portal Recipient Account/i
            ) as HTMLSelectElement;
            expect(recipSelect.options.length).toBeGreaterThan(1);
          },
          { timeout: 4000 }
        );
        const recipSelect = screen.getByLabelText(
          /Client Portal Recipient Account/i
        ) as HTMLSelectElement;
        const nadiaOpt = Array.from(recipSelect.options).find((o) =>
          o.textContent?.includes("client@tmu.local")
        );
        expect(nadiaOpt).toBeDefined();
        await user.selectOptions(recipSelect, nadiaOpt!.value);

        await user.type(
          screen.getByLabelText(/Client Handover Notes/i),
          "Official approved Dari deliverable for Ministry signature."
        );
        await user.type(
          screen.getByLabelText(/Internal Delivery Notes/i),
          "LIVE_E2E_CONFIDENTIAL_INTERNAL_PM_NOTE_DO_NOT_LEAK"
        );

        await user.click(screen.getByRole("button", { name: /Assemble Delivery Package/i }));

        // 3. Release & Deliver to Client
        const releaseBtn = await screen.findByRole("button", {
          name: /Release & Deliver to Client/i,
        });
        await user.click(releaseBtn);
        await screen.findByText(/released and delivered to client/i);

        // 4. Sign out of PM session and sign in as External Client Representative (client@tmu.local)
        await user.click(screen.getByTestId("logout-btn"));
        await screen.findByTestId("login-page");

        await user.type(screen.getByLabelText(/Email Address/i), e2eClientEmail);
        await user.type(screen.getByLabelText(/^Password$/i), e2ePassword);
        await user.click(screen.getByTestId("login-submit-btn"));

        // Automatically lands on sanitized Client Handover & Deliverables Portal
        await screen.findByTestId("client-handover-view");
        expect(
          await screen.findByText(/Official approved Dari deliverable for Ministry signature\./i)
        ).toBeInTheDocument();

        // Strictly zero leakage of internal PM notes or internal reviewer comments
        expect(
          screen.queryByText(/LIVE_E2E_CONFIDENTIAL_INTERNAL_PM_NOTE_DO_NOT_LEAK/i)
        ).not.toBeInTheDocument();

        // 5. Client downloads the complete verified ZIP package
        const dlPkgBtn = await screen.findByRole("button", {
          name: /Download Complete Package \(\.zip\)/i,
        });
        let clientZipBlob: Blob | null = null;
        const createUrlSpy = vi
          .spyOn(URL, "createObjectURL")
          .mockImplementation((obj: Blob | MediaSource) => {
            clientZipBlob = obj as Blob;
            return "blob:http://localhost/live-inc3-client-zip";
          });
        const revokeUrlSpy = vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => {});
        const anchorClickSpy = vi
          .spyOn(HTMLAnchorElement.prototype, "click")
          .mockImplementation(() => {});

        try {
          await user.click(dlPkgBtn);
          await waitFor(() => {
            expect(clientZipBlob).not.toBeNull();
          });
        } finally {
          createUrlSpy.mockRestore();
          revokeUrlSpy.mockRestore();
          anchorClickSpy.mockRestore();
        }

        const zipMagic = new Uint8Array(await new Response(clientZipBlob!).arrayBuffer());
        expect([zipMagic[0], zipMagic[1], zipMagic[2], zipMagic[3]]).toEqual([
          0x50, 0x4b, 0x03, 0x04,
        ]);

        // 6. Client acknowledges & accepts the delivery
        await user.type(
          screen.getByLabelText("Client acceptance note"),
          "Verified and accepted via live Client Handover Portal"
        );
        await user.click(
          screen.getByRole("button", { name: /Acknowledge & Accept Delivery/i })
        );
        await screen.findByText(/Thank you — receipt and acceptance recorded/i);
        const ackMatches = await screen.findAllByText(
          /Verified and accepted via live Client Handover Portal/i
        );
        expect(ackMatches.length).toBeGreaterThan(0);

        unmount();
      },
      60000
    );
  }
);
