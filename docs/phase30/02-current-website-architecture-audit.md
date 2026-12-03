# 02 — Current Website Architecture Audit

**Audit date:** 2026-12-03. Every figure below was read from the repository at `5bf808e`, not carried over
from a previous report.

## 1. Headline verification against prior claims

| Prior claim (Phases 26–29.2) | Verified? | Actual |
|---|---|---|
| 14 public routes | **Yes** | **14** routes in `PAGE_METADATA` |
| Public site separate from authenticated app | **Yes** | Split happens in `main.tsx` before `AuthProvider` mounts |
| Prerendering exists | **Yes** | `scripts/prerender-public.mjs` → per-route `index.html`, `home.html`, `404.html`, sitemap, robots |
| Branded 404 | **Yes** | `404.html` rendered from `renderNotFound` |
| Preview noindex by default | **Yes** | Fails closed: requires *both* `VITE_PUBLIC_SITE_ALLOW_INDEXING=true` **and** an origin |
| Design tokens exist | **Yes** | **30** custom properties in `public.css` |
| Zero animation libraries | **Yes** | `package.json` deps: `@tanstack/react-virtual`, `lucide-react`, `qrcode`, `react`, `react-dom` |
| No `/services`, `/pricing` | **Yes** | Confirmed absent — the site is still single-business |

**One correction to a prior report:** Phase 29.2 stated the public site has "no animation." More precisely:
there are **3** `transition:` declarations, **2** `animation` references, **0** `@keyframes`, and one
`prefers-reduced-motion` block. So the site is not animation-free — it is *almost* animation-free, with a
reduced-motion guard already in place. That guard is an asset to preserve.

## 2. Route inventory (14, verified)

| Route | Page component | Namespace |
|---|---|---|
| `/home` | `HomePage` | root (special-cased in prerender) |
| `/platform` | `PlatformPage` | `/platform` |
| `/features/cat-editor` | `FeaturePage` | `/features` |
| `/features/translation-memory` | `FeaturePage` | `/features` |
| `/features/quality` | `FeaturePage` | `/features` |
| `/features/workflow` | `FeaturePage` | `/features` |
| `/solutions/lsp` | `SolutionPage` | `/solutions` |
| `/solutions/enterprise` | `SolutionPage` | `/solutions` |
| `/integrations` | `IntegrationsPage` | `/integrations` |
| `/security` | `SecurityPage` | `/security` |
| `/about` | `AboutPage` | `/about` |
| `/contact` | `ContactPage` | `/contact` |
| `/legal/privacy` | `LegalPage` | `/legal` |
| `/legal/terms` | `LegalPage` | `/legal` |

**Public namespaces** (`PUBLIC_NAMESPACES`): `/platform`, `/solutions`, `/features`, `/integrations`,
`/security`, `/about`, `/contact`, `/legal`. A path under one of these that matches no page renders the
public 404; a path outside them is handed to the authenticated app.

## 3. Verified architecture that must be preserved

| Mechanism | Where | Why it matters to Phase 30 |
|---|---|---|
1. **Pre-mount public/app split** | `main.tsx` | The public bundle never mounts `AuthProvider`, so marketing pages make **no session request**. Any redesign must keep this: adding an auth-aware component to the public tree would reintroduce a session call on every marketing view. |
2. **Hand-written public router** | `PublicSite.tsx` | Deliberate — no second router dependency. Its own `pushState`/`popstate` handling, with a documented fallback that hands a non-public path back to the full app. **A redesign must not replace this with a router library** without re-verifying the fallback. |
3. **Scoped stylesheet** | `public.css` | Every selector namespaced under `.vc-public`, so public CSS cannot reach the app and app tokens cannot reach the public site. |
4. **Token layer** | `public.css` | 30 properties: brand, neutrals, text, focus rings, radius, shadow, max-width, gutter, font stacks. |
5. **Prerender pipeline** | `prerender-public.mjs` | Static HTML per route, `home.html`, `404.html`, sitemap **and robots generated from the same route inventory** so a page cannot be added to one and forgotten in the other. |
6. **Indexing fails closed** | `seo.ts` | `INDEXING_ENABLED` requires both flag and origin; unknown pages always `noindex, nofollow`. |
7. **Canonical from configuration** | `seo.ts` | Never a hardcoded domain — prevents a preview publishing production canonicals. |
8. **OG/Twitter metadata** | `seo.ts` | Full set including image dimensions and `summary_large_image`. |
9. **`/` and `/login` behavior** | `router.tsx`, `App.tsx` | `/` normalises to `/dashboard`; `/login` renders `LoginPage` and is the only public-app path. **Unchanged by this phase.** |
10. **71 UI tests** | `phase26_public_website_ui.test.tsx` (42), `phase27_launch_readiness.test.tsx` (29) | These are the regression gate for any redesign. |

## 4. Verified design limitations

| # | Limitation | Evidence | Severity for a "premium" bar |
|---|---|---|---|
| 1 | **Single-business site** | No `/services`, `/pricing`, `/network`, `/enterprise` (integrated) | **Critical** — the dual model is invisible |
| 2 | **No motion system** | 0 `@keyframes`; 3 transitions total | **High** — the brief requires a motion system |
| 3 | **Only 3 breakpoints** | 1080, 900, 640 | **Medium** — no large-desktop or small-mobile tier |
| 4 | **Type scale not tokenised** | No font-size custom properties; sizes live in 1,200+ lines of CSS rules | **High** — blocks a systematic redesign |
| 5 | **No spacing scale** | A gutter token exists but no `--space-*` ladder | **High** — spacing is ad hoc |
| 6 | **No z-index or motion tokens** | 0 `--z-*`, 0 `--duration-*`, 0 `--ease-*` | **Medium** |
| 7 | **Inline styles in page components** | e.g. `style={{ marginTop: 18 }}`, `style={{ background: "#f8fafc" }}` in `HomePage.tsx` | **Medium** — a hex literal in a component bypasses the token layer |
| 8 | **Homepage hero is single-outcome** | One CTA pair: "Talk to us about an evaluation" + "Explore the platform" | **Critical** — both are software; services have no path |
| 9 | **Hero geometry is static SVG** | Inline `<polygon>`/`<rect>`, `aria-hidden` | **Low** — good accessibility, no motion |
| 10 | **`ProductPreview` is mock UI** | Already labelled synthetic; `role="img"`, `aria-label` per frame | **Low** — the labelling is *good* practice and must survive redesign |
| 11 | **Focus-visible coverage is thin** | 2 occurrences in 1,493 lines | **High** — WCAG 2.2 AA risk |
| 12 | **No `main` landmark check** | `<header>`, `<nav>`, `<footer>` present; `main` not confirmed in shell | **Medium** — verify before claiming AA |

**On item 10, an important credit:** `ProductPreview.tsx` already does the hard thing correctly. It has a
visible "synthetic data" note, a `role="img"` with a descriptive `aria-label`, and a comment explaining
that a demo-workspace screenshot would imply "this is what you will see" in a way a labelled illustration
does not. **Phase 30 must not regress this.** It is the single best-evidenced component on the site.

## 5. Asset inventory

| Asset | Path | Size | Note |
|---|---|---|---|
| Logo | `public/brand/veritascat-logo.png` | 408 KB | Large; likely needs an SVG master |
| Logo (transparent) | `public/brand/veritascat-logo-transparent.png` | 456 KB | Large |
| Nav logo | `public/brand/veritascat-logo-nav.png` | 35 KB | The one actually sized for use |
| Icons 32/180/192/512 | `public/brand/` | — | PWA/favicon set, complete |
| OG image | `public/og/veritascat-og.png` | 79 KB | 1200×630 per `seo.ts` |

**No SVG logo master exists.** Both large logos are raster, at ~420 KB each. A premium redesign needs a
vector master (`03` §6).

## 6. Dependency position

`dependencies`: `react`, `react-dom`, `@tanstack/react-virtual`, `lucide-react`, `qrcode`.
**No animation library, no CSS framework, no component library, no icon set beyond lucide.**

Consequences for recommendations in `14`: any motion library is a **new dependency** and must be justified
per the governance rule. The strongest recommendation is therefore to build on CSS + IntersectionObserver
first and treat Framer Motion as an optional, staged addition (`08` §7).

## 7. What this audit changes about the Phase 30 brief's assumptions

The brief anticipated designing a *premium* experience for a *single* product site. The audit shows:

1. The foundation is **better than expected** — prerendering, fail-closed indexing, scoped CSS, token layer,
   a11y-conscious preview component, 71 tests. This is not a greenfield and should not be treated as one.
2. The *content architecture* is the defect, not the engineering: 14 routes, all software, two months after
   the business was found to have two lines.
3. The **cheapest high-impact work is architectural and editorial** (add services, pricing, two CTAs), not
   visual. A beautiful single-business site would be a well-executed mistake.
4. The motion system is genuinely absent and genuinely required, but it must be built **on a token layer
   that does not yet exist** — hence Stage 1 in `15` is tokens, not animation.

## 8. Verification commands used

Reproducible, so the next phase can re-check rather than trust this file:

- route count: `grep -c 'path:' frontend/src/public/content.ts` (filtered to `PAGE_METADATA`)
- tokens: `grep -cE '^\s+--[a-z0-9-]+:' frontend/src/public/public.css`
- breakpoints: `grep -oE '@media[^{]*' frontend/src/public/public.css | sort -u`
- animations: `grep -c '@keyframes' frontend/src/public/public.css`
- deps: `python3 -c "import json;print(list(json.load(open('frontend/package.json'))['dependencies']))"`
- tests: `grep -c 'it(\|test(' frontend/src/test/phase2{6,7}*.tsx`
