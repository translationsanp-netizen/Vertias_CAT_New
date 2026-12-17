# VeritasCAT Phase 40 — Baseline Audit for Phase 41

**Date:** 2026-12-17  
**Branch audited:** `phase40/product-first-rebuild` @ `e54a441` (pushed; draft PR #86)  
**Phase 41 branch:** `phase41/phrase-inspired-public-rebuild`, created from the same commit.  
**Main:** `6ec2204` (Phase 39 merge), unchanged.

This audit records what exists, what must be preserved, and what Phase 41 should replace. It is the
bridge between the Phrase research and the implementation roadmap.

---

## 1. Repository and build

| Item | State |
|---|---|
| Frontend | React 18, Vite 5, TypeScript 5 |
| Public routing | Hand-written switch in `frontend/src/public/PublicSite.tsx`; path inventory in `content.ts` |
| Public prerender | `scripts/prerender-public.mjs`; 52 pages; indexing disabled without origin/flag |
| Public CSS | `site.css` (12k lines), `site.template.css`, `site.archive.css`, `product.css`, `homepage.css`, `phase40.css` (5,691 lines) |
| Public components | `PublicShell`, `PublicSite`, `product/Evidence`, `ProductPlate`, `home/ProductTour`, `home/ArchitectureMap` |
| Auth boot | `main.tsx` chooses public vs app by pathname; `App` is dynamically imported; no `AuthProvider` on public pages |
| Tests | 545 passed / 3 skipped in the Phase 40 full run; Phase 40 specific `phase40_public_experience.test.tsx` 16 tests |
| Build | clean; 52 prerendered pages |
| Deployment | Cloudflare preview live at `https://712a8b3f.tmu-cat-staging-frontend.pages.dev`; no merge/production |

**Important CI finding:** the Phase 24 real-browser job on PR #86 failed 7 of 26 tests. All seven use
the same driver, which opens `frontend_origin + '/'` and waits for the login-only
`sso-organisation-input`. Since Phase 36.5, `/` is the public homepage, not the login page. The
correct test entry is `/login`. This is a **test-harness navigation defect**, not an auth product
regression; the job log shows the same selector timeout for all seven. It should be fixed before
Phase 41 implementation and then the full 26-test browser suite must pass.

---

## 2. Current public route inventory (52)

| Group | Routes |
|---|---|
| Home | `/`, `/home` alias, `/home/prototype` (internal) |
| Platform | `/platform` + 9 capability pages: translation-production, review, quality, translation-memory, terminology, delivery, reporting, workflow |
| Solutions | `/solutions`, `/solutions/lsp`, `/solutions/enterprise`, `/solutions/institutions` |
| Audience | `/roles/translators` |
| Industries | `/industries` + 8 industry pages |
| Services | `/services`, `/services/process`, `/services/inquiry`, six service pages, `/enterprise-solutions` |
| Commercial | `/pricing`, `/commercial` |
| Trust | `/security`, `/verify`, `/library` |
| Company | `/about`, `/contact` |
| Integrations | `/integrations` |
| Legacy | six `/features/*` pages |
| Legal | `/legal/privacy`, `/legal/terms` |

**Conclusion:** the foundation is sound, but the IA is a Phase 40 compromise: five navigation groups,
one role page, no developer page, no file-format page, no use-case pages, no capability-register
route, and no FAQ page. Phase 41 will extend, not discard.

---

## 3. Existing public implementation by page type

| Page type | Implementation | Strength | Phase 41 disposition |
|---|---|---|---|
| Homepage | 10 sections; C05 hero; proof ledger; product tour; architecture; review; quality; delivery; language; offerings; close | Real product, strong honesty, good mobile | Rebuild composition; keep content/evidence |
| Platform hub | Dark hero + C01; architecture map; 9-row capability index; record/delivery sections | Clear architecture | Rebuild to Phrase-calibre: larger hero, 10 capabilities, FAQ, proof rail |
| Capability pages | Dark record header, sticky TOC, sections, capability rows, limitation | Honest, well-structured | Extend with product stage, tabs, mechanism band, FAQ, stronger CTA |
| Audience pages | LSP/enterprise (old ContentPage); translators/institutions (custom) | Content is careful | Rebuild all four on one audience template; add LSP disclosure |
| Solutions hub | New 4-audience page | Clear audiences | Expand to three-axis taxonomy + use cases |
| Industry pages | 8 perspective pages | Honest caveats | Redesign, link to capabilities, keep caveats |
| Services pages | Warm institutional pages, six service types | Distinct from SaaS | Rebuild visual system; no product screenshots |
| Pricing | No prices; scope factors; no form | Correctly non-commercial | Add structure/comparison, no prices; Phrase-like plan rhythm |
| Verify | Documentation page; 4 steps; conditional signing; immutability | Strong differentiator | Preserve copy and evidence; new trust-document template |
| Security | Text/ledger page; absence statement | Honest | Rebuild as Phrase-like security statement with sticky contents |
| Library | Resource hub with 3 demos + register | Good start | Expand to rails + capability-register/FAQ routes |
| About/contact | Institutional narrative; no form | Honest | Rebuild with stronger institutional composition and routing |
| Feature legacy | Real-capture feature pages | Preserve URLs | Redirect or migrate; do not leave disconnected |

---

## 4. Design tokens and visual assets

**Current tokens:** navy `#183852`, cyan `#06BEEF`, cyan-deep `#02719A`, warm paper, white, cool
neutral surfaces; Sora display, Newsreader italic, Instrument Sans, Noto Sans Arabic. Phase 40 adds
a large `phase40.css` with p40 classes.

**Current use:** 1,240 px container, 74 px hero, 10 px cards, hairline rules, dark/paper sections,
light/dark alternating. It reads editorial and institutional, not campaign-scale.

**Assets:**

- Captures: C01, C03, C05, C06, C08, C09, C10, C12, C17, E01, E02 (PNG + WebP in `public/product`).
- Original art: six `/art` plates (hero script field, institutional ledger, etc.), not used heavily in P40.
- Brand: nav logo, transparent logo, icons, OG image.
- Withheld: C11, C14, C15, R04, R05.

**Phase 41 plan:** keep the brand and type stack; add capability colour fields, 1,320 px canvas, 92 px
hero, 24–40 px bands, light footer, larger product stage. Reuse the existing captures and art,
not replace them.

---

## 5. Public/authenticated boundary

`main.tsx`:

- imports `PublicSite` and `normalizePath`/`resolveExperience`;
- chooses `public` only for public namespaces;
- dynamically imports `App` only on application routes;
- public pages never mount `AuthProvider` or call `/api/v1/auth/me`;
- `/login`, `/dashboard`, `/projects`, `/admin`, `/workflows`, `/reports`, `/resources/*`,
  `/my-work`, `/reviews`, `/qa`, `/quality`, `/notifications`, `/sso/*` remain application routes.

**Phase 41 must not touch:** AuthContext, RequireAuth, LoginPage, router, API client, protected
views, SSO, session/cookie handling, `_redirects` app rules, Cloudflare configuration.

---

## 6. Current claims and gates

Phase 40’s honesty rules:

- 24 formats, 5 report families, 6 roles, conditional Ed25519.
- No customer logos, testimonials, certifications, uptime, prices, SLAs, user counts.
- C05 lead, C09 review, C10 quality, C17 delivery.
- C11/C14/C15 withheld.
- Every capture says “Screenshot of the running application · fictional demonstration data.”
- The 2,000+ professional network is not a platform-user count; the page avoids it.
- Limitation block on every capability page.
- No forms, registration, payment, inquiry.

**Phase 41 must preserve all of these gates**, even while increasing page count and visual
confidence.

---

## 7. Test coverage and quality baseline

- 545 passed / 3 skipped in the final full run.
- Phase 40 tests: tour keyboard, one H1, nav targets, 52 routes, no API on public, metadata,
  capability register rows, RTL/motion checks.
- Existing tests cover public route rendering, no API calls, layout/SEO, old feature pages,
  public/application separation, auth/RBAC and many backend behaviors.
- Browser audit in Phase 40: 0 overflow at 1920/1440/1024/768/390/375/320; 0 contrast failures;
  0 console errors; 0 missing alt; image transfer 492KB; 52 pages.

**Phase 41 must keep these as gates, not relax them because the new design is larger.** The only
known red check is the Phase 24 harness navigation described in §1.

---

## 8. Technical debt to address

| Debt | Impact | Phase 41 action |
|---|---|---|
| `phase40.css` is 5,691 lines and was appended in phases | Hard to maintain | Replace with a scoped `phase41.css` built from tokens/components; leave Phase 40 CSS as fallback until cutover |
| `site.css` 12k lines + archive/template | Duplicate/legacy rules | Continue using as base; avoid adding more; plan a later consolidation |
| 5 top-level nav groups with 1-level panels | Too narrow | 8 groups, full mega panels |
| 9 capability pages, no file formats/developer page | Not Phrase depth | Add 2 substantive pages, richer templates |
| 6 legacy `/features/*` pages | Duplicate/old visual | Redirect to platform pages or migrate content; test one-hop redirects |
| No search | Large site harder to navigate | Client-side public-route search |
| No FAQ route | Objection handling spread thin | `/library/faq`, plus per-page FAQs |
| No capability register route | Register exists only as a library section | `/library/capability-register` |
| No product tour route | Tour is homepage-only | `/product-tour` |
| No localisation manager/developer page | Missing buyer roles | Add `/developers`; enterprise page covers loc managers |
| Six industry pages are generic | Weak search/route value | Redesign with capability links and availability caveats |
| No closing CTA consistency | Some pages end weakly | Shared closing band on commercial pages |
| Light/dark footer inconsistency | P40 dark footer vs Phrase light | Use light footer for Phase 41 |
| Phase 24 test entry `/` | 7 red checks | Fix test driver to `/login` |
| Docs screenshots 9.7MB | Repo weight | Keep but do not duplicate; new Phase 41 screenshots compressed |

---

## 9. What Phase 41 can reuse without redesign

- All Phase 40 evidence assets and captions.
- The brand tokens, type stack, WebP fallback pattern and OG image.
- The `CaptureBlock`, `ProductPlate`, `LimitationBlock` component ideas.
- The product tour data and interaction model.
- The architecture-map data and link inventory.
- The route metadata/prerender pipeline.
- The claim guard and test suite.
- The no-form/no-payment boundaries.
- The public/authenticated boot split.

## 10. What Phase 41 should replace

- Navigation and information architecture.
- Homepage composition and scale.
- Platform/capability page template.
- Solutions taxonomy and audience pages.
- Services visual language.
- Pricing/commercial page structure.
- Security/verify page templates.
- Footer and CTA rhythm.
- Overall CSS system (new scoped stylesheet).

---

## 11. Baseline acceptance for Phase 41

Before any visual work:

- `git status` clean; branch from `e54a441`.
- `npm run build` 52 pages; tests 545/3; Phase 24 26/0 after harness fix.
- No Phase 40 work deleted; PR #86 left open.
- `main` untouched at `6ec2204`.
- Cloudflare preview is review-only; no production.

---

## 12. Baseline evidence

- Phase 40 branch: `https://github.com/translationsanp-netizen/Vertias_CAT_New/tree/phase40/product-first-rebuild`
- Draft PR #86: `https://github.com/translationsanp-netizen/Vertias_CAT_New/pull/86`
- Live preview: `https://712a8b3f.tmu-cat-staging-frontend.pages.dev`
- Published commit: `e54a44111f6cbe8401ddc03ede8d31b7fcba9b70`
- Phase 40 screenshots: `docs/phase40/screens/`
