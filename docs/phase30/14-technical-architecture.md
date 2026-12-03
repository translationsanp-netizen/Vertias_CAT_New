# 14 — Technical Architecture

**Date:** 2026-12-03. Constraint: **compatible with the existing React + Vite frontend. No migration, no
framework change, no new external service.**

## 1. What exists today (verified, see `02`)

| Concern | Current implementation | Must be preserved |
|---|---|---|
| Public/app split | `main.tsx` decides **before mount** using `experience` + `data-prerendered` | **Yes — the core contract** |
| Public route switch | Hand-written `switch` in `PublicSite.tsx` over `PUBLIC_ROUTE_PATHS` | Yes (extended, not replaced) |
| Route inventory | `content.ts`: `PAGE_METADATA`, `PUBLIC_NAMESPACES`, `PUBLIC_PATHS`, `PUBLIC_ROUTE_PATHS` | Yes — single source of truth |
| Unknown-path handling | Namespace-scoped → 404 for the 8 known namespaces | Yes |
| Metadata/SEO | `seo.ts`: canonical from env, **fail-closed noindex** unless two env flags | **Yes — no weakening** |
| Prerendering | `frontend/scripts/prerender-public.mjs` (esbuild + SSR) → `home.html`, `<route>/index.html`, `404.html`, sitemap, robots | Yes |
| Authenticated app | `App.tsx` + `AuthProvider` (line 425), `/login` (line 411), SSO untouched | **Yes — must keep working** |
| Hosting | `vercel.json`, `cloudflare/worker`, `render.yaml` | Not modified in Phase 30 |

**The single most important architectural fact:** public visitors never mount `AuthProvider`. Any proposal in
this document that would cause the public site to import the auth or API layer is rejected by definition.

## 2. Target component architecture

```
frontend/src/public/
  PublicShell.tsx          — shell: header/footer/announcement, unchanged role
  PublicSite.tsx           — route switch: extend to 24 routes + 2 legal
  content.ts               — PAGE_METADATA + route inventory (single source of truth)
  seo.ts                   — metadata writer (unchanged behaviour)
  public.css               — tokens + components (single stylesheet)
  components/
    layout/  Section.tsx, Band.tsx, Container.tsx, Grid.tsx, Breadcrumbs.tsx
    ui/      Button.tsx, Card.tsx, Pill.tsx, Eyebrow.tsx, Rule.tsx, Stat.tsx
    content/ SectionHeading.tsx, Lede.tsx, FeatureList.tsx, ComparisonList.tsx,
             DoDontPanel.tsx, LimitList.tsx
    product/ ProductPreview.tsx (existing), ShowcaseTabs.tsx, StageRail.tsx, WorkflowStory.tsx
    diagrams/ ServicesProcess.tsx, ProfessionalNetwork.tsx, IntegrationMap.tsx
    motion/  Reveal.tsx (one IntersectionObserver), useReducedMotion.ts
  pages/     HomePage, PlatformPages, ServicesPages, EnterprisePages,
             CommercialPages, InstitutionalPages, TrustPages, NotFound
```

**Rules:**
- `pages/` are composition only — no one-off CSS. All styling comes from tokens and shared components.
- No page imports from `src/app`, `src/api`, `src/auth`, `src/components` (authenticated tree).
- **Enforced by convention + a lint/check in Stage 1** (an import-boundary assertion in the existing test
  suite is the cheapest guard and costs no runtime bytes).

## 3. Routing

### 3.1 Approach: extend the existing switch, do not adopt a router library

| Option | Verdict |
|---|---|
| Extend `PublicSite.tsx` switch + `content.ts` inventory | **Adopt** |
| Adopt React Router for public pages | **Rejected** — ~12KB, two routing paradigms in one app, no user-facing benefit |
| File-system routing via Vite plugin | **Rejected** — extra build machinery for 24 static routes |

With 26 routes and a pre-rendered site, a data-driven switch is sufficient. The switch becomes:

```tsx
const page = PAGE_COMPONENTS[normalisedPath];  // from content.ts inventory
if (!page) return <NotFound />;                // namespace-scoped rules preserved
```

### 3.2 URL rules

- Trailing slashes normalised to no-slash (existing behaviour — preserve).
- 404 for unknown paths inside the 8 namespaces; a branded 404 for everything else.
- **Redirects** (`05` §7) implemented at the **host level** (301), not client-side, so they work for crawlers
  and pre-rendered HTML.
- `/` stays redirected to the app/dashboard per `readLocation()`. **`/home` stays the public homepage.**
  Changing this is out of scope and would break SSO entry expectations.

### 3.3 Adding a route — the checklist

1. Add `PAGE_METADATA` entry (title, description, canonical-eligible flag).
2. Add path to `PUBLIC_PATHS` / `PUBLIC_ROUTE_PATHS`; add namespace to `PUBLIC_NAMESPACES` only if the path
   root is new.
3. Add page component to the switch map.
4. Add node(s) to the sitemap inventory.
5. **The pre-renderer picks it up from the same inventory** — no second list to maintain.
6. Tests: route renders, metadata correct, noindex default in preview.

## 4. Rendering and delivery

| Layer | Approach |
|---|---|
| Build | Vite, unchanged |
| Pre-render | Existing esbuild+SSR script; extended to all 24 routes |
| Hydration | Public shell hydrates; **content must be correct without JS** |
| CSS | One stylesheet, linked in the pre-rendered HTML (never injected by JS) |
| Fonts | Self-hosted, `font-display: swap`, per-script loading |
| Images | Static assets, AVIF/WebP, explicit dimensions |
| Caching | Immutable hashed assets; short TTL on HTML (host-dependent) |

**No-JS requirement:** with JS disabled, every page must render its full text content, nav links, footer, and
breadcrumbs. Interactive components degrade to their first panel/card. This is already true today because the
site is pre-rendered — **Phase 30 must not break it** by making content depend on client state.

## 5. Dependencies

### 5.1 Recommended: zero new runtime dependencies

| Candidate | Decision |
|---|---|
| Animation library (Framer Motion / Motion One) | **Deferred.** Native CSS transitions + IntersectionObserver cover the whole `08` system. Revisit only with a measured need and owner approval. |
| GSAP | **Rejected** — no timeline complexity in this design |
| Lottie | **Rejected** — runtime + JSON payload for decorative motion |
| Icon library | **Rejected** — inline SVG, ~20 icons total |
| Carousel/slider library | **Rejected** — no carousel (`08` §1) |
| Form library | **Rejected** — 2 forms, native validation + a small helper |
| CSS framework | **Rejected** — tokens + hand-written CSS already exist |
| Router | **Rejected** (§3.1) |

### 5.2 Dev-only additions requiring approval

| Package | Purpose | Size impact on public bundle |
|---|---|---|
| `axe-core` (+ jest-axe) | Automated a11y gate (`12` §5) | **None** — test only |
| Lighthouse CI | Budget assertions (`13` §5) | None — CI only |

Both are **test-time** only. Approving them does not change the shipped page.

## 6. Metadata, SEO, and indexing

**Preserve exactly:**
- Fail-closed: `noindex, nofollow` unless `VITE_PUBLIC_SITE_ORIGIN` **and** `VITE_PUBLIC_SITE_ALLOW_INDEXING=true`.
- Preview environments noindex by default (`17` asserts this).
- Unknown/preview pages: noindex and no canonical.
- Canonical derived from env origin, never hard-coded.

**Add per route:** title, description, OG title/description/image, and — where a real page exists — a
breadcrumb trail matching the visible breadcrumb. **Do not add structured data that asserts unverified facts**
(no `AggregateRating`, no `Review`, no `FAQPage` for answers the company has not committed to, no fake
`Organization` founding date or address).

**Sitemap:** generated from the inventory, includes only routes marked launch-ready. Routes that are
specified but not built must **not** appear (`18` §4).

## 7. Hosting and deployment — not touched

`vercel.json`, `cloudflare/worker`, `render.yaml`, DNS, and hosting configuration are **out of scope** for
Phase 30. The redirect map is a *specification* here; implementing it is a hosting change that requires an
explicit, separate decision.

## 8. Owner decisions required by this file

| ID | Decision | Why it matters | Status |
|---|---|---|---|
| **D1** | Approve zero new runtime dependencies for Stages 1–4 | Determines whether motion stays native | Recommended: approve |
| **D2** | Approve `axe-core` + Lighthouse CI as dev-only | Enables the a11y/performance gates in `17` | Recommended: approve |
| **D3** | Approve host-level 301 redirects (`05` §7) | `07` and `05` both depend on the final URL set; without it, old `/features/*` URLs 404 | **Blocking for Stage 2** |
| **D4** | Confirm `/home` remains the public homepage | Avoids touching `/` and SSO entry | Recommended: confirm |
| **D5** | Confirm which routes are launch-ready (of the 24) | Sitemap + nav + "coming soon" behaviour depend on it | **Blocking for Stage 2 nav** |
| **D6** | Decide whether `/pricing` publishes architecture with no figures (`07`) | Legal/commercial, not design | Blocking for Stage 5 |
| **D7** | Approve the professional-network figure (owner-supplied, `06` §8) | Cannot publish until confirmed | Blocking for any page using it |
| **D8** | Approve any third-party service (analytics, CRM, chat) | Hard prohibition by default (`13` §4.5) | Not requested; listed for completeness |
| **D9** | Approve a second display typeface (serif) or keep one family | `04` type scale; licensing + asset required | Recommended: keep one family |
| **D10** | Confirm whether interpretation & transcription are genuinely resourced | `/services/interpretation-and-transcription` launch decision | **Blocking for that route only** |
| **D11** | Decide file upload for the quotation form (storage, scanning, retention) | `/request-quote` cannot accept files without it | Blocking for Stage 6 |
| **D12** | Legal review of `/legal/privacy` and `/legal/terms` | No SaaS data may be hosted before a privacy notice exists | **Blocking before any subscriber onboarding** |
| **D13** | Approve any response-time commitment ("within one working day") | `10` §7 — do not promise unstaffed service | Recommended: no commitment |

> **D3, D5, D6, D7 are the four that block page work.** D1, D2, D4, D9, D13 are recommendations with a clear
default. D10, D11, D12 block individual routes, not the whole programme.

## 9. Risks

| Risk | Effect | Mitigation |
|---|---|---|
| Route count grows faster than content quality | Thin pages, worse SEO than fewer good pages | `05` §2 caps the set; `07` marks conditional pages |
| New pages import authenticated modules | Public bundle bloat, possible auth side-effects | Import boundary check (§2) |
| Pre-render and client switch drift | SEO-visible content mismatch (Google may see one thing, users another) | Single inventory; test asserting pre-rendered HTML matches route |
| Motion added per-page instead of via `Reveal` | Inconsistent timings, multiple observers, perf drift | Only `Reveal` may animate entrances |
| Editing `public.css` without visual regression | Silent breakage of 14 existing routes | Stage 1 snapshot of existing routes before token changes |
| Redirects implemented client-side | Crawlers never see 301; duplicate content | Host-level only (§8 D3) |

## 10. Acceptance criteria

1. No change to `main.tsx`'s public/app decision, `App.tsx`, `AuthProvider`, `/login`, or SSO flows.
2. Public bundle contains no authenticated module (verified from build output).
3. All 26 routes pre-rendered from one inventory; sitemap generated from the same inventory.
4. Indexing remains fail-closed; preview stays noindex.
5. Full content available with JS disabled.
6. Zero new runtime dependencies; tests-only additions explicitly approved.
7. No hosting/DNS change in this phase.
8. All thirteen decisions in §8 recorded with status (D1–D13).
