# Phase 27 — Launch readiness and operational hardening

Audit of the public website merged in Phase 26 (PR #67). Nine defects found and fixed — two of them only visible after the first fix. Every finding below
was reproduced in a real browser before it was changed, and re-checked after.

**Not launched.** No DNS, no deployment, no indexing, no staging writes. The authenticated platform is unchanged.

---

## 1. What was audited, and how

| Area | Method | Scope |
|---|---|---|
| Responsive presentation | Chromium 158 via `playwright-core`, layout measured from the DOM | 14 routes × 3 breakpoints (390, 768, 1440) = 42 combinations |
| Accessibility | DOM inspection of landmarks, headings, names, focus rings, reduced motion | All routes; keyboard walk on mobile and desktop |
| Colour contrast | WCAG 2.1 relative-luminance computation over rendered computed styles | 155 text/background pairs on the homepage |
| Metadata and SEO | Parsed `<title>`, description, robots, canonical, OG from each rendered document | All routes, both indexing modes |
| Prerendering | Inspected the emitted static documents and the head-management code path | 14 documents + `robots.txt` + `sitemap.xml` |
| 404 behaviour | Requested unknown paths against two host emulations | 4 unknown paths, 1 trailing-slash path |
| Bundle size | Built the public site in isolation to establish the floor, then compared with the shipped graph | `vite build` output + per-route network capture |
| Content claims | Re-read the evidence matrix and re-verified counts against backend source | 14 claims + the deliberately-absent list |

Tooling note: `playwright-core` was installed with `--no-save` and driven by a Chromium 158 binary extracted from the
`@sparticuz/chromium` npm package, linked against NSS/NSPR built from source. It is not a project dependency and does
not affect the build.

---

## 2. Findings

Ordered by severity. Each entry states what was wrong, how it was found, and what it costs a user.

### F1 — CRITICAL: every public page shipped the entire authenticated application

**Found by:** building the public site alone and comparing.

`main.tsx` imported `App` statically alongside `PublicSite`, so a single 1,021 kB chunk (251 kB gzipped) was emitted
and downloaded by every page. Measured in isolation, the public site needs **234 kB raw / 70 kB gzipped**. A visitor
reading a marketing page was downloading roughly **790 kB of code that page never executes** — the editor, the
document pipeline, the admin views, the whole product.

**Fixed.** The application is now behind a dynamic `import()`, and React is split into a stable vendor chunk.

### F2 — HIGH: dark body text on navy surfaces (1.9:1)

**Found by:** contrast computation over rendered styles.

Light-on-dark text rules existed only for `.vc-section--navy`. The site has **four** navy surfaces, and three of them
did not carry that class: the hero, the dark pathway card and the closing call to action. Body copy on them rendered at
**1.89:1** and eyebrows at **2.22:1**, against a 4.5:1 requirement. On a phone the hero paragraph was very close to
unreadable.

**Fixed.** A `data-surface="dark"` marker now drives every light-on-dark rule, and every navy surface declares it.
`Section` sets it automatically for `variant="navy"`, so a new navy block cannot be added without the text rules.

### F3 — HIGH: the accent colour failed contrast on white (3.41:1)

**Found by:** the same computation.

`--vc-cyan-deep` was used for eyebrows and inline links at 12–13px. It measured **3.41:1** on white and **3.11:1** on
the subtle surface — both below AA. The muted text token was also failing: **4.08:1** on white and **3.72:1** on the
subtle surface.

**Fixed** by darkening both tokens (`#0396c4` → `#02719a`, `#6b8095` → `#596e83`). The brand cyan `#06BEEF` is
unchanged and still used on navy, where it measures 5.57:1.

### F4 — HIGH: an unknown path could end at a sign-in form

**Found by:** requesting unknown paths against a host that applies the SPA fallback.

The build emitted no `404.html`. On a host that rewrites every unmatched path to the shell, an unknown path was handed
to the application, which redirected an unauthenticated visitor to `/login`. A broken marketing link therefore ended on
a login screen with no explanation, and returned HTTP 200 — so a crawler would index it.

**Fixed.** The prerenderer now emits `dist/404.html` from the same component the site uses, and the entry point
recognises that document (via a marker present only in that file) so the bundle renders the site's 404 rather than the
application. Verified: HTTP 404 with the branded page.

### F5 — MEDIUM: the focus ring inherited `currentColor`

**Found by:** inspecting computed `outline-color` per focused element.

The ring was `3px solid currentColor` in practice, because the declaration was `outline: 3px solid var(--vc-cyan-deep)`
but outline colour resolves from `color` on several controls. A keyboard user on the navy hero got a navy ring on navy.

**Fixed** with an explicit two-tone ring: a dark outer outline plus a light inner shadow, so at least one is visible on
white, on `#f1f5f9` and on `#183852`. This is still visible under `prefers-reduced-motion`, where all motion is off.

### F6 — MEDIUM: a hand-built preview lost its accessibility and colour boundary

**Found by:** the contrast computation, after the dark-surface change.

One preview on the homepage was composed inline instead of using the shared frame, so it had no `data-surface`,
`role="img"` or `aria-label`, and inherited light-on-dark text at **1.53:1** on its white background.

**Fixed** by exporting `PreviewFrame` and using it there, so the shared component is the only way to build a preview.

### F7 — HIGH: the 404 document would have been indexed after launch

**Found by:** building with the indexing switch enabled and reading the emitted 404 head.

`404.html` was rendered through the same head pipeline as a real page, so it inherited `index, follow` **and a
canonical URL** as soon as launch approval was switched on. That is the worst combination for a not-found document: it
tells a crawler the page is real and canonical, so a mistyped URL could be indexed as content.

**Fixed.** `headTagsFor` now decides indexability from the route inventory: a path that is not in `PAGE_METADATA` is
always `noindex, nofollow` and never canonicalised, whatever the launch switch says. Verified in both build modes; the
sitemap contains exactly the 14 real routes and never the 404.

### F8 — HIGH: lazy-loading the application put it behind an extra round trip

**Found by:** CI. The Phase 24 browser suite failed with 25 of 26 passing, and the one failure was not a sign-in
defect — it was that rig's own guard:

> ```
> assert "/assets/" + chunk.name in index
> ```

The suite fetches the shipped `index.html` and serves a mutated copy of the chunk containing the API client, to prove
that removing `credentials: "include"` really breaks the journey. Once `App` became a dynamic import, that chunk was no
longer reachable from `index.html`, so the mutation would have had nothing to mutate. The guard was right to fail —
relaxing it would have made the assertion vacuous, which is the one thing this phase forbids.

The same fact is a real cost, not only a test problem: a signed-in visitor's browser could not start fetching the
application until it had parsed the entry module, adding a round trip to every workspace load. The split traded a
public visitor's 790 kB for a signed-in user's latency, which is a bad trade if it is left unpriced.

**First attempt, and why it was wrong.** The preload was added by `scripts/prerender-public.mjs`, using Vite's manifest
for the hashed filename. That still failed, for a reason worth recording: the Phase 24 rig builds the bundle with a
**bare `vite build`**, deliberately, so that it tests the artefact a deployment ships rather than the output of a
custom script. A step that only runs under `npm run build` therefore did not exist in the build under test. The
mechanism was in the wrong place, not the wrong idea.

**Final fix.** A Vite plugin, `tmu-preload-application-chunk`, declares the application chunk in `index.html` during
the build itself — so it holds for any production build. It runs with `enforce: "post"`, because Vite's HTML plugin
emits `index.html` late and the document is not in the bundle before that. The chunk is located in the finished bundle
(`isDynamicEntry` plus its facade module), never guessed from a glob, so the hashed name is always the one just
written.

**Second-order defect caught while verifying.** Public documents are generated *from* `index.html`, so they inherited
the preload — every marketing page would have preloaded ~785 kB it never executes. That would have passed a naive
check, because a `modulepreload` is not a `<script>`, and the per-route byte count only notices scripts that run. The
build now tags its link with `data-application-preload` and the prerenderer strips that exact tag, so a public document
cannot carry it by construction.

Verified across all 16 emitted documents: `index.html` references the application chunk once; `home.html`, all 14
route pages and `404.html` reference it zero times:

| Document | References to the app chunk |
|---|---|
| `index.html` (application) | **1** |
| `home.html`, 14 route pages, `404.html` (public) | **0** |

### F9 — LOW: the bundle warning threshold did not describe the bundle

The 500 kB warning fired on the application chunk, which is behind a sign-in. Raised to 900 kB with a comment
explaining what the remaining chunk is, so a real regression in the public bundle is not hidden by routine noise.

---

## 3. Performance: before and after

### Payload per page (JavaScript, measured from the network in a real browser)

| Page | Before | After | Change |
|---|---|---|---|
| `/home` (public) | 999 kB | **232 kB** | **−77%** |
| `/platform` (public) | 999 kB | **232 kB** | **−77%** |
| `/security` (public) | 999 kB | **232 kB** | **−77%** |
| `/` and `/dashboard` (application) | 999 kB | 999 kB | unchanged, just split |

The application chunk is **never requested** by a public page — asserted in the measurement and by the fact that
`appChunkLoaded` is false for all three public routes.

### Build output

| | Before | After |
|---|---|---|
| chunks | 1 × 1,021 kB JS (251 kB gz) | 94.8 kB entry (25 kB gz) + 141.8 kB React vendor (45 kB gz) + 785 kB app (182 kB gz, lazy) |
| CSS | 49.6 kB (9.9 kB gz) | 49.6 kB (9.9 kB gz) |

### Load timing (median of 5 runs, cold context, local static server)

| Page | Before | After | Change |
|---|---|---|---|
| `/home` | 50 ms | **26 ms** | −48% |
| `/platform` | 62 ms | **47 ms** | −24% |
| `/security` | 63 ms | **39 ms** | −38% |

These are local, warm-server numbers: they measure parse and execute cost, not network latency, so they understate the
benefit on a real connection where 767 kB is transferred. The payload figure is the honest one to quote; the timing
figure demonstrates the change is real rather than theoretical.

### What was deliberately not done

- **No second framework, no SSR server.** The site is statically prerendered, which is what the design reference
  asked for; splitting the client bundle was the justified change.
- **No CSS split.** 9.9 kB gzipped for the whole site is not worth a request waterfall.
- **No image optimisation work.** The only raster assets are the logo and one OG image.
- The application's own bundle was not optimised. It is behind a sign-in, it was not the problem, and touching the
  product to speed up a marketing page would be the wrong trade.

---

## 4. Accessibility and responsive evidence

### Responsive — 42 route×breakpoint combinations

| Check | Result |
|---|---|
| Horizontal overflow (`scrollWidth > clientWidth`) | 0 of 42 |
| Exactly one `<h1>` per page | 42 of 42 |
| Heading hierarchy without skipped levels | 42 of 42 |
| `<main>` landmark present | 42 of 42 |
| Skip link present | 42 of 42 |
| `lang` attribute | 42 of 42 |
| Images inside `<main>` with `alt` | 42 of 42 |
| Controls with an accessible name (incl. image-only links) | 42 of 42 |

### Colour contrast — 155 text/background pairs

| | Before | After |
|---|---|---|
| Below WCAG AA | **27** | **0** |
| Worst ratio | 1.53:1 | n/a (minimum now 4.61:1 for body text) |

### Keyboard operation (real browser)

| Interaction | Result |
|---|---|
| Tab order from the top of the mobile page | skip link → brand → menu toggle → hero CTAs → sign-in → capability cards |
| Mobile menu via Enter | `aria-expanded` false → true, panel unhidden |
| Mobile menu via Escape | `aria-expanded` true → false, panel hidden |
| Solutions dropdown via click | `aria-expanded` false → true |
| Solutions dropdown via Enter | `aria-expanded` false → true |
| Solutions dropdown via Escape | `aria-expanded` true → false |
| Focus ring on 10 consecutive tab stops | all resolved to a visible 3px ring, two-tone after this phase |

### Reduced motion

`prefers-reduced-motion: reduce` → **0** elements with a running transition or animation. Content is static and nothing
depends on motion to be readable.

### Metadata — every route

| Check | Result |
|---|---|
| `<title>` present and unique | 14 of 14 |
| Description, exactly one | 14 of 14 |
| Robots directive, exactly one, non-empty | 14 of 14 |
| Favicon, exactly one | 14 of 14 |
| Client-side navigation keeps exactly one of each | verified across 5 navigations |

---

## 5. Content claims

The evidence matrix was re-read in full. `content.ts` is **byte-identical to the version merged in Phase 26** — this
phase changed no marketing copy, only colour tokens and markup attributes.

The one claim that is countable was re-verified against source rather than trusted:

```
backend/app/filters/detector.py → SUPPORTED_DOCUMENT_FORMATS → 25 entries
```

Matching the "25 document and resource formats" claim.

A keyword scan of the content and pages for invented credibility (customer counts, `trusted by`, SOC 2 / ISO 27001
assertions, uptime percentages, awards, Gartner, testimonials) returned **no new instances**. The only match is the
honest disclaimer on `/security`, which states that no certification is claimed.

**No new company, customer, compliance, pricing or performance claim was introduced.**

---

## 6. Prioritised fixes applied

| # | Severity | Fix | Verified by |
|---|---|---|---|
| 1 | Critical | Lazy-load the application so public pages never fetch it | Network capture: 999 → 232 kB, app chunk absent |
| 2 | High | `data-surface="dark"` drives all light-on-dark text | 0 contrast failures; 4 dark surfaces asserted by test |
| 3 | High | Darkened `--vc-cyan-deep` and `--vc-text-muted` to clear AA | Contrast computed in a test from the tokens |
| 4 | High | Emit `404.html`; entry point renders the site's 404 for it | HTTP 404 with branded page |
| 5 | Medium | Explicit two-tone focus ring | Ring inspected on light and dark surfaces |
| 6 | Medium | Export `PreviewFrame`; use it for the inline preview | All previews carry `role`, `aria-label`, synthetic note |
| 7 | High | 404 stays `noindex` and uncanonicalised once indexing is enabled | Both build modes checked; sitemap has 14 entries |
| 8 | High | Build plugin preloads the app chunk in `index.html`; public documents strip it | 1 reference in `index.html`, 0 in all 15 public documents |
| 9 | Low | Raise the chunk warning threshold with a comment | Build is warning-free |

---

## 7. Remaining owner decisions

Unchanged by this phase, now each with an acceptance criterion in
[`launch-checklist.md`](./launch-checklist.md):

1. **Indexing approval** (A1) — remains disabled and fail-closed.
2. **Canonical origin** (A2) — unset, so no sitemap or canonical URL.
3. **Privacy notice** (A3) — placeholder, marked unpublished.
4. **Terms of use** (A4) — placeholder, marked unpublished.
5. **Contact channel** (A5) — no form, no endpoint, nothing invented.
6. **Whether the site should own `/`** (A6) — currently `/home`; `/` redirects to `/login`.

## 8. Known limitations

- **`/home` is not the root.** A visitor arriving at the bare domain reaches a sign-in form. This is deliberate and
  reversible only by the owner decision in A6.
- **Vercel needs one extra setting** for a real 404 status (a filesystem route plus a rewrite to `404.html`). The
  repository's `vercel.json` does not include it because it depends on the project; Cloudflare Pages, Netlify and
  GitHub Pages handle `404.html` automatically.
- **Prerendered pages hydrate rather than server-render.** Content is visible without JavaScript; interaction needs it.
- **The measurements above are from a local static server** with a locally built Chromium, not from a deployment.
- **No production DNS, deployment or indexing was configured**, and no staging migration or write was performed.
