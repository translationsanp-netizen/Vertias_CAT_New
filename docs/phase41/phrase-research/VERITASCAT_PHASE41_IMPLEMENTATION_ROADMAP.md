# VeritasCAT Phase 41 — Implementation Roadmap

**Status:** research and design proposal. No Phase 41 code has been written.  
**Baseline:** Phase 40 `e54a441`; branch `phase41/phrase-inspired-public-rebuild` created from it.  
**Gate:** owner approval of this research package and the blueprint before Stage 1 implementation.

---

## 1. The dependency chain

```
Research + design approval
        │
        ├─ A. Phase 24 CI harness correction (open /login, not /)
        │
        ├─ B. Design system + public shell + mega navigation + search
        │       │
        │       ├─ C. Route/metadata/content model
        │       │       │
        │       │       ├─ D. Homepage
        │       │       ├─ E. Platform hub + capability pages
        │       │       ├─ F. Solutions + industries + audiences
        │       │       ├─ G. Services + pricing + commercial
        │       │       ├─ H. Trust + resources + company + developers
        │       │       └─ I. Motion + responsive + RTL + accessibility
        │       │
        │       └─ J. Testing, browser review, screenshots
        │
        └─ K. Push, draft PR, Cloudflare preview only
```

The visual system and navigation must be built before the homepage, not after it. The page
templates must exist before the page content is migrated.

---

## 2. Stage 0 — Owner approval

**Deliverable:** this research package plus a visual direction presentation.  
**Decision:** approve the IA, navigation, visual specification and the list of new pages.  
**No implementation starts until this is approved.**

Questions for approval:

1. Approve the eight-part navigation: Platform, Solutions, Services, Trust, Resources, Developers,
   Pricing, Company.
2. Approve the new substantive pages: file formats, four use-case pages, developer page, capability
   register, product tour, FAQ.
3. Approve the 53-route canonical inventory, with legacy `/features/*` retained.
4. Approve the light footer, floating header capsule, 1,320px canvas, 92px hero and capability colour
   fields.
5. Confirm the LSP page must disclose TMU’s managed-services competition.
6. Confirm no form, trial, payment or registration is activated in Phase 41.

---

## 3. Stage 1 — Branch, baseline and CI harness

**Work**

1. Branch from `e54a441` (done: `phase41/phrase-inspired-public-rebuild`).
2. Fix the pre-existing Phase 24 browser harness: it opens `frontend/` at `/`, which since Phase 36.5
   is the public homepage, then waits for the login-only SSO input. The driver should open
   `/login`. This is a test-harness correction, not a weakening: the seven failed tests are all the
   same navigation error.
3. Confirm frontend and backend baseline tests; record any pre-existing failures.
4. Keep the Phase 40 PR #86 open; do not merge it. Phase 41 will supersede it on a new branch.

**Acceptance**

- The Phase 24 check passes on Phase 41 with 26 browser tests, 0 skipped.
- `main` remains at `6ec2204`.
- No application/auth code changed.

**Why this comes first:** an enterprise rebuild cannot ship on a red authentication check.

---

## 4. Stage 2 — Design system and public shell

**Work**

1. Create `phase41.css` (loaded after Phase 40) with tokens: canvas, navy, capability fields, type
   scale, spacing, radii, shadows, buttons, bands, footer.
2. Build the floating header capsule with eight groups and full mega panels.
3. Build the mobile full-screen accordion with a pinned CTA.
4. Build the client-side search/data index over public routes.
5. Build the light 5-column footer with legal strip.
6. Build the shared components: hero system, mechanism rail, product stage, evidence plate, tabbed
   proof set, capability rows, limitation block, FAQ accordion, resource card, closing CTA band,
   breadcrumbs.
7. Keep `.vc-public` scoping and all authenticated application selectors untouched.

**Acceptance**

- Component gallery route (internal, noindex) renders all primitives at 1440/768/390.
- No horizontal overflow at 1920/1440/1024/768/390/375/320.
- Keyboard navigation works for menu, tabs, accordions and search.
- One H1 per page; focus rings visible on light/dark.
- Search returns only real public pages.

---

## 5. Stage 3 — Route, metadata and content model

**Work**

1. Extend the route inventory to the 53 canonical paths and legacy aliases.
2. Add metadata for `/platform/file-formats`, `/solutions/document-translation`,
   `/solutions/software-localization`, `/solutions/official-documents`,
   `/solutions/quality-and-review`, `/developers`, `/library/capability-register`, `/library/faq`,
   `/product-tour`.
3. Keep `/roles/translators`, `/features/*`, `/commercial`, `/integrations` working.
4. Update the prerenderer, sitemap, `_redirects` expectations and route tests.
5. Build a content-to-evidence map and an automated claim guard: every capability claim names the
   register row/capture, and banned claims fail the test.

**Acceptance**

- Every navigation target is a real prerendered path (no soft 404s).
- 53+ pages prerender with unique title/description.
- No public route makes `/api/v1/auth/me`.
- Legacy `/features/*` URLs resolve in one hop (or render a substantive migrated page).
- No public path shadows an authenticated `/resources/*` route.

---

## 6. Stage 4 — Homepage

**Work**

1. Build the 12-movement homepage in the blueprint.
2. Hero with C05 at 1,180–1,300px, 88–92px headline, two actions.
3. Mechanism rail, tabbed pillars, record callout, audience tiles, Beyond-the-file cards, worked
   example, evidence band, absence statement, resource rail, cyan closing band.
4. All captures real; all captions and limitation statements present.
5. Add the product tour as an inline section and a `/product-tour` route.

**Acceptance**

- First viewport: category, approved headline, real product stage.
- Product images load with WebP and PNG fallback; total image transfer ≤ 900KB.
- No invented logos, testimonials, customer numbers, certifications or performance claims.
- 0 overflow at seven widths; 0 contrast failures; one H1.
- Reduced motion leaves every section visible.
- Hero LCP ≤ 2.5s on a simulated 4G connection (target; measure, do not assert without evidence).

---

## 7. Stage 5 — Platform hub and capability pages

**Work**

1. Rebuild `/platform` with the four-layer architecture map, capability index and proof rail.
2. Rebuild 9 existing capability pages on the new template.
3. Add `/platform/file-formats` with the 24-format matrix and honest boundaries.
4. Add `/developers` (API, scopes, webhooks, OIDC/SCIM configuration).
5. Add FAQ and mandatory limitation block to each capability page.

**Acceptance**

- Every capability page has: hero, real capture, tabs/evidence, mechanism band, capability rows,
  limitation block, FAQ, related links, closing CTA.
- Every claim maps to a class-1 register row or a visible limitation.
- C11/C14/C15/R04/R05 never appear.
- `/platform/file-formats` lists exactly 24 formats and does not claim OCR/render sidecars.
- `/developers` does not claim pre-built connectors or universal SSO.

---

## 8. Stage 6 — Solutions, audiences and industries

**Work**

1. Rebuild `/solutions` as a three-axis directory (team, content, industry).
2. Rebuild LSP, enterprise, institutions, translators.
3. Add the TMU competition disclosure to the LSP page.
4. Add four use-case pages: document translation, software localization, official documents,
   quality and review.
5. Redesign eight industry pages and the industries hub.
6. Add FAQ and limitation blocks where appropriate.

**Acceptance**

- LSP page clearly states TMU may bid for managed work.
- Translator page states invitation-only; no work/rate/volume promise.
- Use-case pages use only verified formats and capabilities; no repo/CMS connector claims.
- Industry pages have no invented clients, deployments or certifications.
- All pages route to at least one capability and one evidence capture.

---

## 9. Stage 7 — Services, pricing and commercial

**Work**

1. Rebuild `/services` and the six service pages with the warm institutional visual language.
2. Rebuild `/services/process` and `/services/inquiry`; no form, explicit status.
3. Rebuild `/enterprise-solutions`.
4. Rebuild `/pricing` as three engagement structures, no prices, no checkout, no trial.
5. Redesign `/commercial` as an overview of the three offerings.
6. Add the service/software boundary to shared navigation and footers.

**Acceptance**

- No product screenshots on managed-service pages.
- No prices, SLAs, capacity, legal acceptance or availability guarantees.
- No form, submission endpoint, payment, registration or trial.
- Three offerings remain visually and verbally distinct.

---

## 10. Stage 8 — Trust, resources, company and developers

**Work**

1. Rebuild `/security` as a text-first statement with enforced controls and named absences.
2. Rebuild `/verify` with the exact signed payload, conditional signing, fail-closed startup and
   immutability.
3. Add `/library/capability-register` as a public self-audit.
4. Add `/library/faq`.
5. Rebuild `/library` as a resource hub with real rails only.
6. Rebuild `/about` and `/contact`; no invented facts, no form.
7. Keep legal pages in their honest “not yet approved” state.

**Acceptance**

- `/security` and `/verify` survive a hostile procurement reader.
- Capability register is generated from one source, not hand-copied.
- Resource hub has no empty blog/news rails.
- Contact page states the channel status and routes by intent.
- No claim of certification, uptime, data residency or legal authority.

---

## 11. Stage 9 — Motion, responsive, RTL and accessibility

**Work**

1. Hero product reveal; tab transitions; accordion; capture pan (optional); hover states.
2. Scroll-reveal only if it does not gate content; no scroll-jacking.
3. Mobile and tablet recomposition; crop product captures; full-screen nav.
4. RTL pass with real Dari/Pashto specimens; logical properties and bidi isolation.
5. Focus, keyboard, skip link, 200% zoom, contrast.
6. Reduced-motion parity.

**Acceptance**

- 0 overflow at 1920/1440/1024/768/390/375/320 on all routes.
- 0 computed contrast failures; 0 missing alt.
- Keyboard-only operation of menus, search, tabs, FAQ and mobile nav.
- Reduced motion: all content visible, no perpetual animation.
- RTL: no overflow, correct alignment, no Arabic letter-spacing, LTR identifiers isolated.

---

## 12. Stage 10 — QA, screenshots, preview

**Work**

1. Run typecheck, full frontend suite, relevant backend regression suite, production build and
   prerender.
2. Run browser audit over every public route and all widths.
3. Run link, image, console and API-isolation checks.
4. Capture deployed screenshots from a Cloudflare Pages preview, not a local mock.
5. Compare the new site side-by-side with the Phrase reference pages.
6. Push the branch and open a draft PR; no merge, no production deployment.

**Acceptance**

- Build clean; 53+ pages prerendered; unique metadata; no public API calls.
- All tests green; document the one unrelated cold-start flake if it recurs.
- Preview screenshot gallery includes: homepage desktop/mobile, all product-tour tabs, platform,
  one capability page, one solution/audience page, services, pricing, verify, security, open/closed
  mega menu, RTL specimen, 768 tablet.
- A side-by-side review sheet is included in `docs/phase41/visual-review/`.
- Owner approval before merge.

---

## 13. Testing matrix

| Test | What it enforces | Stage |
|---|---|---|
| Route inventory test | Every nav/footer target is a real prerendered path | 3 |
| Metadata test | Unique title/description, canonical, noindex pre-launch | 3 |
| Public API isolation | No `/api/v1/auth/me` on public routes | 3, 10 |
| Capability-claim test | Every claim maps to a register row/capture | 3–8 |
| Format-count test | Exactly 24 formats; no 25/70+/100+ | 5 |
| Limitation-block test | Every capability page has one | 5 |
| Capture provenance test | Every figure has alt, caption and demo qualifier | 4–8 |
| Keyboard test | Nav, search, tabs, FAQ, mobile menu | 2, 9 |
| Reduced-motion test | No hidden content; no perpetual animation | 9 |
| Overflow test | 0 px at seven widths across all routes | 2–10 |
| Contrast test | ≥4.5 body / ≥3 large; all surfaces | 9 |
| RTL test | Logical properties, bidi isolation, no overflow | 9 |
| Link test | No broken internal links or images | 10 |
| Prerender test | Every path has a document/soft-404 guard | 3, 10 |
| Redirect test | `/features/*` and legacy aliases preserved | 3 |
| Build test | `tsc -b`, `vite build`, prerender | 10 |
| Browser screenshot review | Actual pages at 1440/768/390 | 10 |

---

## 14. Risks and mitigations

| Risk | Likelihood | Mitigation |
|---|---|---|
| Page count grows faster than content | High | Every route needs a proof source and a purpose; no placeholders. |
| Phrase imitation overwhelms VeritasCAT identity | High | Keep navy/cyan, Sora/Newsreader, evidence plates and limitation blocks; use Phrase’s scale, not its assets. |
| Invented customer/AI/certification claims re-enter | High | Automated claim guard + manual review; banned-claims list in every PR. |
| LSP page overpromises neutrality | High | State TMU competition explicitly; legal/owner review. |
| Accessibility regresses under motion | Medium | P40’s measured baseline is a hard gate. |
| Product screenshots become too small on mobile | High | Crop to a legible detail; link full capture; never shrink whole UI below legibility. |
| 8-group nav is too wide at 1024 | Medium | Collapse at 1080; tablet/mobile accordion before crowding. |
| File-format page overclaims OCR/rendering | Medium | State 24 formats and sidecar boundaries explicitly. |
| Services pages become confused with SaaS | High | Warm institutional palette; no product screenshots; boundary copy. |
| CI Phase 24 remains red | Medium | Fix the harness to open `/login` before any other work. |
| Preview form/conversion accidentally activated | Low | No endpoint, no form elements; explicit tests. |

---

## 15. Deliverables

1. Research package: this directory, CSV inventory and 39-screenshot gallery.
2. Design system and navigation shell.
3. 53+ prerendered public routes.
4. Rebuilt homepage and platform/capability system.
5. Rebuilt solutions, industries, audiences, services, pricing and trust pages.
6. New file-formats, developer, capability-register, FAQ and product-tour pages.
7. Full test suite and browser audit.
8. Deployed-preview screenshot gallery.
9. Side-by-side Phrase vs VeritasCAT visual review.
10. Draft PR and Cloudflare preview; no merge, no production.

---

## 16. Effort shape

| Stage | Relative effort |
|---|---|
| Research + approval | Large (complete) |
| Design system + shell | Large |
| Route/content model | Medium |
| Homepage | Large |
| Platform + 10 capability pages | Large |
| Solutions + industries + audiences | Large |
| Services + pricing + commercial | Medium |
| Trust + resources + company + developers | Medium |
| Motion/responsive/RTL/a11y | Medium |
| QA + screenshots + preview | Medium |

This is a full rebuild, not a polish pass. The correct measure of completion is not the number of
routes but whether a buyer can move from category → capability → use case → proof → verification →
conversation without hitting an empty page or an unsupported claim.
