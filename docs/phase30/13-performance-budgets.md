# 13 — Performance Budgets

**Date:** 2026-12-03. Scope: the public marketing site only.

## 1. The starting advantage

The public site is already the cheapest possible architecture:

- **Pre-rendered HTML** per route (`dist/home.html`, `dist/<route>/index.html`) — content is in the initial
  response, not dependent on JS.
- **Separate bundle from the authenticated app** — `main.tsx` decides before mount, so public visitors never
  download the dashboard, auth, or data layer.
- **No animation library, no chart library, no CMS client, no analytics.** Zero third-party JS.
- **Inline SVG mockups, not screenshots** (`ProductPreview`) — a product visual that costs bytes of markup
  rather than hundreds of kilobytes of image.

**Consequence: this design must not spend that advantage.** The dominant risk in Phase 30 is not code, it is
imagery — a photography-driven enterprise homepage is exactly how a 40KB HTML page becomes a 3MB page.

## 2. Budgets (per route, production, cold cache, mobile-emulated 4G)

| Metric | Budget | Hard fail | Rationale |
|---|---|---|---|
| **HTML (compressed)** | ≤ 45KB | 70KB | Pre-rendered homepage will be the largest |
| **CSS (compressed, all)** | ≤ 30KB | 45KB | One stylesheet; no CSS-in-JS |
| **JS initial (compressed)** | ≤ 60KB | 90KB | React + router + public shell only |
| **JS total (load)** | ≤ 90KB | 130KB | No code-split need yet; one chunk |
| **Fonts** | ≤ 2 families, ≤ 4 files, ≤ 120KB total | 180KB | Inter (variable) + Arabic fallback on demand only |
| **Images above the fold** | ≤ 120KB total | 200KB | Likely 0–2 images after the `04` direction |
| **All images, homepage, full scroll** | ≤ 600KB | 900KB | Diagrams are SVG; photos are few and small |
| **Total page weight, homepage** | **≤ 950KB** | 1.4MB | |
| **Total page weight, interior page** | ≤ 700KB | 1.0MB | |
| **Requests** | ≤ 30 | 45 | |
| **Third-party requests** | **0** | 0 | Hard prohibition |

## 3. Core Web Vitals targets (field-oriented, measured on a mid-tier Android over 4G)

| Metric | Target ("good") | Hard fail | Note |
|---|---|---|---|
| **LCP** | ≤ 2.0s | 2.5s | Must be text or an SVG, not a hero photo |
| **INP** | ≤ 150ms | 200ms | Reveal observers must not do layout work on scroll |
| **CLS** | ≤ 0.05 | 0.1 | Hero must reserve height; no late-loading font reflow |
| **TTFB** | ≤ 600ms | 800ms | Static host dependent |
| **FCP** | ≤ 1.5s | 1.8s | |

**Lab tooling:** Lighthouse CI (or `lighthouse` locally) on 3 representative routes: `/home`, `/platform`,
`/pricing`. Thresholds as above; LCP/CLS/INP as assertions where the tool supports them.

## 4. The rules that produce these numbers

### 4.1 Images
1. **Photos are decorative or illustrative only — never the LCP element** above the fold.
2. Every `<img>` has explicit `width`/`height` (CLS).
3. `loading="lazy"` + `decoding="async"` for everything below the first viewport.
4. **`fetchpriority="high"` at most once per page.**
5. AVIF with WebP fallback and a JPEG last resort; **no PNG for photographs**.
6. `srcset` with at most 3 widths (e.g. 480 / 960 / 1440) — more variants waste build time and give no
   measurable benefit here.
7. **Diagrams, process flows, the professional-network graphic and product mockups are SVG or HTML** — never
   raster. This is the single biggest saving available in this design.

### 4.2 Fonts
1. **Self-hosted, `font-display: swap`, preload only the weight actually used above the fold.**
2. Inter: variable font if the subset is small enough, otherwise 2 weights (400, 600). **Do not load 5
   weights.**
3. Arabic/other scripts load **only on pages that contain that script** — this is why the font strategy must
   be per-route, not global.
4. `size-adjust` on the fallback to reduce swap shift (CLS).

### 4.3 CSS
1. One stylesheet, no CSS-in-JS, no utility framework added.
2. Motion is `transform`/`opacity` only — no `top`/`left`/`width`/`height` animation, no `filter: blur()`
   animation on large surfaces (repaints).
3. No `will-change` unless measured necessary — permanent `will-change` costs GPU memory on mobile.
4. Grid and flex for layout; no JS layout measurement.

### 4.4 JavaScript
1. **No new runtime dependency for animation** (`08` §3). IntersectionObserver is native.
2. The public shell must not import the authenticated app's modules, auth providers, API clients or chart
   libraries. Any import that crosses that boundary is a defect, not a trade-off.
3. If a reveal system is added, it is **one** `IntersectionObserver` shared across all observed nodes, not
   one per section.
4. No `scroll` listeners that read layout (`getBoundingClientRect`) per frame; if a scroll effect is ever
   needed, it uses `IntersectionObserver` or a `rAF`-throttled handler with cached values.
5. Tab panels: content rendered in the DOM (hidden panels are `hidden` attribute), so switching costs no
   network or parse.

### 4.5 Third parties — hard prohibition
**Zero** analytics, tag manager, chat widget, heatmap, A/B testing script, font CDN, icon CDN, or embedded
video. Any proposal to add one goes to the owner as a decision (`14` §8, D-series). This is both a
performance and a governance constraint.

## 5. Measurement plan

| When | What | Where recorded |
|---|---|---|
| Every PR touching `frontend/src/public/**` or `public.css` | Lighthouse on `/home` at mobile preset | PR comment / CI |
| Stage 1 (design system) | CSS size + token count before/after | Roadmap checkpoint |
| Stage 2 (homepage) | Full budget table on `/home` | This file, updated with actuals |
| Stage 3–6 | Budget on each new route as it lands | Per-page row in `07` |
| Pre-merge gate | Budgets as assertions where tooling allows | `17` acceptance criteria |

**Recording rule:** write **measured** numbers, never intended ones. If a budget is missed, record the miss
and the reason; do not delete the budget.

## 6. Known risks to these budgets

| Risk | Impact | Mitigation |
|---|---|---|
| Photography added to hero "for premium feel" | LCP + 300–800KB | Design direction says typography-led hero; photos are supporting, below the fold (`15`) |
| Framer Motion added later | +35–50KB | Deferred; requires measured justification (`08` §3) |
| Screenshot-based product images replace SVG mockups | 1–2MB | Prohibited; `09` §2 lists existing components to reuse |
| Arabic font loaded globally | +100–300KB | Per-route loading only |
| Analytics requested by owner | +45KB typical | Explicit decision; if approved, must be measured against these budgets |
| Prerendered HTML growth with 24 routes | HTML size per page | Each page is its own file — no shared growth. Only nav/footer markup is repeated |

## 7. Acceptance criteria

1. Homepage total weight ≤ 950KB on mobile 4G; interior pages ≤ 700KB.
2. LCP ≤ 2.0s, INP ≤ 150ms, CLS ≤ 0.05 on `/home`, `/platform`, `/pricing`.
3. Zero third-party requests.
4. Zero raster images above the fold on any route.
5. No new runtime dependencies for motion or interaction.
6. Public bundle contains no authenticated-app module (verified by inspecting the built chunk list).
7. Every `<img>` has dimensions and lazy loading below the fold.
8. Budgets recorded with measured values, misses documented.
