# Phase 35 — final website integration and launch readiness

**Status:** implementation complete on a feature branch; review PR open and **unmerged**.
**Base:** merged Phase 34 commit `e5c2c3be3ca3aaf16191ae8c0ab099dba014e46f` on `main`.
**Attribution:** owner-approved AI-assisted implementation, using the repository owner's configured Git identity.

## 1. What this phase did

Phase 35 is an integration and readiness audit, not a redesign. The public site already carried Phases 31–34. This
phase:

1. inventoried the routes that the merged router and the production build actually produce;
2. exercised every route, link, menu, breadcrumb, fragment and 404;
3. ran accessibility checks in a real browser across desktop and mobile on a wide route sample;
4. audited metadata, canonical behaviour, robots, sitemap gating, images, prerender output and page weight;
5. **found and fixed three genuine defects** and added regression tests for each;
6. verified the deployed Cloudflare feature-branch preview, not only a local build.

No backend, authentication, database, infrastructure or migration file was touched.

## 2. Actual public route inventory

Taken from the built `dist/` output, not from an older plan: **37 prerendered public pages** plus the public 404
document. `/` is deliberately *not* a public page — it is the authenticated application entry that redirects an
unauthenticated visitor to `/login`.

| Group | Routes |
|---|---|
| Home and platform | `/home`, `/platform` |
| Feature pages | `/features/{cat-editor,translation-memory,terminology,quality,workflow,delivery-reporting}` |
| Solutions | `/solutions/lsp`, `/solutions/enterprise` |
| Commercial | `/commercial`, `/pricing` |
| Professional services | `/services`, `/services/{translation,certified-official,interpretation,localization,editing-proofreading,transcription}`, `/services/process`, `/services/inquiry` |
| Industries | `/industries` and eight `/industries/*` sector pages |
| Integrated | `/enterprise-solutions` |
| Trust and legal | `/integrations`, `/security`, `/about`, `/contact`, `/legal/privacy`, `/legal/terms` |

Verified properties of that inventory:

- Every route is reachable from `/home` by following internal links; there are no orphans (a graph walk over the
  built HTML reached all 37).
- Every route renders exactly one `<h1>`, at both desktop and mobile widths.
- Every link target resolves to a real public route, `/login`, or an application path. No dead fragments.
- All 37 appear in `PAGE_METADATA`, so prerendering, metadata and the future sitemap are all driven by one list.
- The three commercial offerings are consistently distinguished across `/home`, `/commercial`, `/pricing`,
  `/services`, `/services/process`, `/enterprise-solutions` and `/contact`.

## 3. Defects found and corrected

### D1 — `/home` dark-hero link colour leaked onto a white section (serious contrast failure)

The Phase 34 change added "Read the commercial overview" using the hero's inline-link class inside the light
`.p31-offerings` section. That class paints `#d2ebf3`, giving **1.24:1** against white — effectively invisible, and
reported by axe as a serious violation at both 1440 px and 390 px.

*Fix:* removed the misplaced inline link from the paragraph and used the existing card-link treatment, which is
`#02719a` on white and meets AA. The hero keeps its own pale treatment where the surface is dark.

### D2 — Synthetic webhook payload was a scrollable region no keyboard user could reach (serious)

`IntegrationPreview` on `/integrations` renders a long `<pre>` with `overflow-x:auto`. On narrow viewports it
overflows horizontally, and a scroll container with no focusable content cannot be scrolled by keyboard — axe flags
`scrollable-region-focusable`. This was pre-existing, not introduced by Phase 34.

*Fix:* the `<pre>` is now a focusable, named region (`tabIndex={0}`, `role="region"`, descriptive `aria-label`). It
carries no new interactive behaviour and no data changes.

### D3 — The footer logo was the heaviest asset on the site

`/brand/veritascat-logo-transparent.png` was a **455 KB, 1700×366** image displayed at 161×34, and it is merely
filtered to white. It alone outweighed all JavaScript and CSS combined; every page view paid for it before the footer
was reached. Page weight measured 602 KB gzipped, of which 455 KB was this one image.

*Fix:* the logo was re-encoded at 320×69 (2× the rendered box) with metadata stripped, preserving the aspect ratio
(4.638 vs the declared 4.647); the header logo was re-encoded with metadata stripped. The footer image now has
intrinsic `width`/`height`, `loading="lazy"` and `decoding="async"`.

Measured effect (local production build, cold cache, same harness):

| Metric | Before | After |
|---|---|---|
| Footer logo | 455,707 B | 27,750 B |
| Total bytes per page view | ~930 KB | ~502 KB |
| Total gzipped | ~602 KB | ~174 KB |
| Footer logo start time | ~15 ms (blocking the first paint budget) | ~127 ms, after main content |

No other images were altered.

### Not a defect

The CI harness originally reported `/not-a-real-namespace` as "unknown". That path is outside the public namespaces,
so the real host serves the application shell (which redirects to `/login`); the harness was serving it `index.html`
without a rewrite rule. Confirmed separately: `/` renders the application and redirects to `/login`, and `/login`
shows the sign-in screen. No change was made.

## 4. Test and build evidence

Run in `frontend/` on the feature branch:

| Command | Result |
|---|---|
| `npm run typecheck` | Passed. |
| `npm test -- --run` | **425 passed, 3 skipped** across 33 passed files (+1 skipped). The 3 skips need a live backend. |
| `npm run build` | Passed. 37 public pages prerendered, `robots.txt` written, `sitemap.xml` skipped (no origin), indexing disabled. |

Phase 35 adds `src/test/phase35_launch_readiness.test.tsx` (7 tests) pinning: the 37-route inventory, unique and
bounded titles/descriptions, one `h1` per page, brand-asset size ceilings, the footer logo's layout-stability
attributes, the focusable webhook region, and the absence of the pale hero link colour outside the hero.

Existing jsdom `window.scrollTo` warnings remain non-failing.

## 5. Browser verification

Local Chromium against the production build served from intercepted files:

- **All 37 routes at 390 px**: HTTP 200, exactly one `h1`, zero horizontal overflow, zero forms or fields, zero
  `/api/` requests, zero console errors.
- **Nine representative routes at 375, 390, 768, 1024, 1440 and 1920 px**: no document-level horizontal overflow at
  any width.
- **Header mode** at 1359 / 1360 / 1361 px: exactly one of desktop nav or mobile toggle is shown, never both, no
  overflow.
- **Keyboard:** skip link is the first Tab stop, is visible and moves focus to `#vc-main`; all 45 links and buttons on
  `/commercial` show a non-`none` outline or shadow when focused; the Solutions disclosure opens with Enter, its first
  item is `/commercial`, Escape closes it and returns focus to the trigger; the comparison table region is focusable
  with a 3 px outline; the mobile menu navigates and closes.
- **History and fragments:** client-side navigation updates the title; back and forward restore the correct path and
  heading; `#integrated`, `#offerings` and a direct `#integrated` landing all resolve; a trailing-slash deep link
  renders the right page.
- **Reduced motion:** no element under `main` retains a transition over 0.05 s and no visible element is hidden on
  `/home`, `/commercial`, `/services` or `/pricing`.
- **No JavaScript:** all 37 routes retain exactly one `h1` and full body content; `/commercial` renders 1,318 words
  and 9.8 KB of text without scripts.
- **Public 404:** `/services/nope`, `/commercial/nope` and `/platform/nope/deeper` return HTTP 404 with the site's own
  not-found document and its own links.

Axe (WCAG 2.0/2.1/2.2 A and AA rules) on **19 routes at 1440 px and again at 390 px** — `/home`, `/platform`,
`/commercial`, `/pricing`, `/services`, `/services/process`, `/services/inquiry`, `/industries`, one sector page,
`/enterprise-solutions`, both `/solutions/*`, `/features/quality`, `/integrations`, `/security`, `/about`, `/contact`
and both legal pages — reports **zero violations** after the fixes.

## 6. SEO and technical readiness

- **Titles:** unique across all 37, 16–59 characters. **Descriptions:** unique, 86–171 characters. No duplicates.
- **Headings:** one `h1` per page; no skipped heading levels in the built HTML.
- **Canonical:** no canonical is emitted in the default build, because no origin is configured — the site does not
  invent a production domain. All internal links are root-relative, so no preview host is baked in.
- **Robots:** every public document carries `noindex, nofollow`; `robots.txt` is `User-agent: * / Disallow: /`.
  The application shell deliberately carries no public robots meta.
- **Sitemap:** absent in the default build.
- **Launch switch verified without changing the default:** a scratch build with
  `VITE_PUBLIC_SITE_ORIGIN=https://example.test` and `VITE_PUBLIC_SITE_ALLOW_INDEXING=true` produced 37 absolute
  canonical URLs, `Allow: /`, a `Sitemap:` line and a 37-entry `sitemap.xml`. The default build was then rebuilt and
  confirmed back to `Disallow: /` with no sitemap. **Indexing stays off.**
- **Images:** all `<img>` elements have descriptive `alt`, intrinsic dimensions, and existing files. Only the two logo
  assets changed; the favicon and icons were untouched.
- **Structured data:** the metadata layer supports JSON-LD per page, but none is emitted for pages whose claims are
  not yet owner-approved, which is the correct conservative state.
- **Prerender output:** 37 HTML files plus `404.html`; `/` keeps the application document and `/home` keeps
  `home.html`.

## 7. Performance

Local production build, cold cache, same request interceptor, Chromium:

| Route | FCP | LCP | Largest element |
|---|---|---|---|
| `/home` | 400 ms | 408 ms | `h1` |
| `/commercial` | 268 ms | 272 ms | `h1` |
| `/pricing` | 96 ms | 112 ms | `h1` |

These are **local harness timings, not field or lab Core Web Vitals**; there is no Lighthouse/CrUX measurement here and
no claim of passing any Core Web Vitals threshold. The meaningful result is structural: the largest contentful paint
is prerendered text, not an image, and the page's gzipped transfer is now ~174 KB.

The authenticated application chunk (~785 KB raw) is still statically referenced by the shared entry HTML. It is
unchanged by this phase and is not fetched by a visitor who stays on public pages; splitting it further would touch
the application's loading contract, which this phase is not authorised to change.

## 8. Hosted Cloudflare preview verification

Verified directly against the owner-approved feature-branch preview for the Phase 34 merge
(`https://b9ce0c22.tmu-cat-staging-frontend.pages.dev`, alias
`https://arena-3dc96551-vertias-cat-n.tmu-cat-staging-frontend.pages.dev`):

| Check | Result |
|---|---|
| `/commercial` | 200, prerendered content, correct title, all three offerings and the comparison table present |
| `/pricing/` (trailing slash) | 200, correct title, "Scoped to the organisation" heading |
| `/services/process` | 200, both the eight-stage delivery journey and the six-step commercial sequence |
| `/industries/legal-justice` | 200, jurisdiction caveat present |
| `/home`, `/about/` | 200, prerendered content |
| `/robots.txt` | Served as `User-agent: *` / `Disallow: /` |
| `/login` | 200, sign-in screen (application, not a public page) |
| `/services/not-a-real-page` | Not served as a page — the host returns an error document for the unknown path |

Deep-link and trailing-slash behaviour is therefore confirmed on the real host, not only through local interception.

**Not verified on the host:** console errors, network waterfall and keyboard interaction under the CDN, because the
sandbox has no general outbound browser network. Those were verified locally against the same build. The Phase 35
build will receive its own preview when this branch is pushed; that URL is reported in the PR.

## 9. Boundaries and explicit confirmations

- **No production deployment.** No production settings, Cloudflare project settings, production branch, domain, DNS
  or build configuration were changed.
- **Indexing remains disabled.** `robots.txt` still disallows `/` and every page is `noindex, nofollow`. The
  indexing-enabled experiment was a scratch build with a placeholder origin (`example.test`), immediately replaced by
  the default build.
- **No commercial integration activated.** No payment, billing, subscription, registration, inquiry submission, email,
  CRM, analytics, tracking, file upload or visitor-data storage was added.
- **No live TMU/ANP system connection** and no new external integration.
- **No backend, authentication, SSO, database, infrastructure or migration change.** The only non-CSS frontend code
  changes are the two accessibility fixes, the footer image attributes, and one link class.
- **Owner decisions remain unresolved:** D1 (revenue priority), D2 (LSP channel conflict), D3 (contracting entity) and
  D5 (packaging and pricing) are presented on the site as open and were not decided here.

## 10. Remaining limitations and owner decisions

1. **Not launch-ready for public indexing.** Indexing must stay off until the owner approves launch and the following
   are resolved: a canonical production origin, approved privacy notice and terms of use, an approved monitored
   contact/inquiry channel, and commercial decisions D1–D3/D5.
2. **Legal pages are still placeholders.** `/legal/privacy` and `/legal/terms` say they are unpublished, which is
   accurate but blocks a public launch.
3. **No functional conversion channel.** Every journey terminates in information; this is intentional and must not be
   presented as ready to capture leads.
4. **Automated accessibility checks are not conformance.** Zero axe violations across 19 routes is a strong signal, not
   a WCAG 2.2 AA certificate; no screen-reader or assistive-technology session was performed.
5. **Performance is local-only.** No field data, CDN caching profile or mobile-network measurement exists.
6. **Recommended for a later phase:** a Lighthouse/CrUX baseline against the hosted preview, an assistive-technology
   pass, a privacy/legal review of final copy, and a decision on whether the authenticated application chunk should be
   split away from the public entry document.
