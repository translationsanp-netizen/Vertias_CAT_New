# Phase 36.5 — Public domain launch and enterprise homepage redesign

Two coupled problems, delivered as two commits on `arena/cc9b0e8e-vertias-cat-new`:

| | Commit | What it does |
|---|---|---|
| **Part A** | `4c5a6db` | `veritascat.com/` opens the public homepage; `/login` is the sign-in entry |
| **Part B–D** | *(this commit)* | The homepage rebuilt as seven editorial movements, verified in a real browser |

Owner decisions applied: **original abstract artwork** (not stock photography, not
documentary imagery of staff or offices) and **routing first, then redesign**, so a
routing regression could not hide behind a visual one.

---

## 1. Routing architecture

### The constraint that decided the design

The obvious implementation is a rewrite: create `dist/home.html`, add
`{ "source": "/", "destination": "/home.html" }`, done. That implementation was
written, and it does not work.

**Vercel resolves the filesystem *before* it applies rewrites.** While
`dist/index.html` exists, `/` is served from that file and the rewrite never fires.
The configuration reads correctly and serves the application shell — a sign-in form
on the domain root, which is the exact defect this phase exists to remove.

So the fix is a **document swap**, not a rule:

```
dist/index.html        ← `/`   the PUBLIC HOMEPAGE, prerendered (crawlable, no app code)
dist/home.html         ←        identical bytes, the alias document
dist/app.html          ←        the APPLICATION SHELL, reached only through rewrites
dist/<route>/index.html ←       every other public page, served directly
dist/404.html          ←        the branded not-found document
```

`index.html` had to become the homepage because it is the only file a host will
serve for `/` without help. The application shell therefore moved to `app.html`,
and every application path is rewritten to it.

### Route map

| Route | Experience | Document | Notes |
|---|---|---|---|
| `/` | **public** | `index.html` | The homepage. No `AuthProvider`, no `/api/v1/auth/me` |
| `/home` | public | `index.html` | Alias; the address bar is canonicalised to `/` |
| `/home.html` | public | `home.html` | Alias document; `normalizePath` folds it into `/` |
| `/platform`, `/services`, … (39 public paths) | public | `<route>/index.html` | Prerendered |
| `/login` | **app** | `app.html` | Sign-in. Unchanged |
| `/dashboard`, `/projects/…`, `/admin/…` | app | `app.html` | `RequireAuth` unchanged |
| `/sso/callback`, `/handover` | app | `app.html` | Federation unchanged; Phase 24 suite enters at `/login` |

Code: `resolveExperience("/")` is now `public`; `canonicalPublicPath` folds the
aliases onto `/`; `main.tsx` rewrites `/home` and `/home.html` to `/` with
`replaceState` **before** deciding which root to mount, and `App` stays a dynamic
import so a marketing visitor never downloads the workspace bundle.

### Why the sign-in journey is still safe

Three properties, all pre-existing, none weakened:

1. A successful login navigates to `resolvePostLoginDestination` — `/dashboard`, or
   `/handover` for a client — **never** `/`.
2. `router.tsx` maps a stray `/` to `/dashboard` internally.
3. The host serves `/` from the homepage document, so the application never sees it.

SSO was not touched. `backend/tests/browser/test_phase24_sso_browser_flow.py` enters
at `/login` and no assertion was relaxed; `phase36.5_root_routing` now pins that.

### Static host configuration

`frontend/vercel.json` (Vercel is the deploy target):

```json
{ "source": "/home", "destination": "/index.html" },
{ "source": "/((?!assets/|favicon\\.ico|app\\.html|home\\.html|index\\.html).+)", "destination": "/app.html" }
```

The catch-all matches one-or-more characters, so `/` is never part of the fallback.
`frontend/public/_redirects` mirrors it for Cloudflare/Netlify previews. `_redirects`
is **not** read by Vercel, which is why the same rules exist in `vercel.json`.

---

## 2. The redesign (Part B)

The 36.4 page was accurate and dense: thirteen sections, four built from dashboard
fragments. It read as a product tour. The rebuild is **seven movements**, each with
its own composition, ground and scale.

| # | Movement | Composition | Ground |
|---|---|---|---|
| 1 | Hero | Claim over original artwork; ONE cropped product moment; ruled spec band | navy ink |
| 2 | Institution | Asymmetric: art plate sticky left, ANP → TMU → VeritasCAT as a ruled ledger | warm paper |
| 3 | Platform | The ONE interface, shown large, with a four-panel tablist; four proof notes | navy deep |
| 4 | Offerings | Three *different* spreads: navy software, paper service sheet, split integrated | mixed |
| 5 | Workflow | Four numbered columns on a drawn line that fills with scroll | navy ink + art |
| 6 | Language | Copy left, type specimen right, RTL sentence, working-languages index | warm paper |
| 7 | Close | Full-bleed statement over artwork, routes out, three documents | navy ink |

**Component count reduced**, not raised: the interface appears in two stage instances
(hero crop + platform) instead of four sections; eleven card grids became ruled
lists, ledgers and tracks.

### Artwork — original, abstract, labelled

Six compositions generated for this site, in `frontend/public/art/`, each with
1000 px and 640 px variants (2.0 MB total):

| File | Subject |
|---|---|
| `hero-script-field` | Interwoven Arabic-script and Latin letterforms on a navy press sheet |
| `institutional-ledger` | Archival ledger page with an abstract embossed seal |
| `platform-document-field` | Layered document sheets with paired source/target marks |
| `workflow-pressure` | Four paper bands crossed by one cyan line |
| `language-specimen` | Bilingual type-foundry proof sheet |
| `closing-mark` | A single calligraphic stroke on near-black |

They are **abstract and clearly branded as originals**. None depicts a person, an
office, a client or an institutional record, and each carries a visible note saying
what it is not. No stock photography, no globe/network illustrations, no AI-generated
corporate people.

---

## 3. Verification (Part D)

Served the **real production build** with a host that reproduces Vercel's resolution
order (filesystem first, then rewrites; `404.html` with a real 404), and drove it with
**Chromium 158** via a bundled `@sparticuz/chromium` + `playwright-core`.

### Routing

| Request | Served | Public markup | App preload |
|---|---|---|---|
| `/` | `index.html` | yes | **0** |
| `/home` | `index.html` | yes | 0 |
| `/home.html` | `home.html` | yes | 0 |
| `/login` | `app.html` via rewrite | no | 1 |
| `/dashboard` | `app.html` via rewrite | no | 1 |
| `/sso/callback` | `app.html` via rewrite | no | 1 |
| `/platform` | `platform/index.html` | yes | 0 |

### No authentication on public routes

Measured in the browser by listening to every network request:

```
/            authMe=0 api=0 appChunk=0  publicPage=true
/platform    authMe=0 api=0 appChunk=0  publicPage=true (own page)
/login       authMe=0 api=0 appChunk=1  renders "Sign in to TMU CAT Studio"
/dashboard   authMe=0 api=0 appChunk=1  renders "Sign in to TMU CAT Studio"
                 ^ redirects to sign-in; no /auth/me because no session is stored
```

The application chunk is fetched **only** on application routes.

### Responsive, overflow and console

Zero horizontal overflow at **1920 / 1440 / 768 / 390 / 375 / 320**, on `/`, `/login`
and `/platform`; zero console errors; exactly one `h1` everywhere.

| Width | Page height |
|---|---|
| 1920 | 9,601 px |
| 1440 | 9,552 px |
| 768 | 11,319 px |
| 390 | 14,575 px |
| 375 | 14,809 px |
| 320 | 15,833 px |

### Accessibility

* **Contrast:** computed foreground/background for every `h1`–`h3`, `p`, `dt`, `dd` and
  list label on the page — **0 failures** at 1440 and 390. (The build caught one real
  defect: the segment qualifier sat on a white `.vc-synthetic-note` strip inside a navy
  spread at 1.67:1. Fixed with an on-dark reset for that shared class, not by deleting
  the qualifier.)
* **Structure:** one `main`, one `header`, one `footer`; every image has `alt`
  (decorative art uses `alt=""`); every link and button has an accessible name.
* **Keyboard:** skip link → brand → nav; all stops show a ≥2 px focus ring. The product
  panel is a real tablist — arrow keys, Home and End move selection and focus, and
  `aria-selected`/`aria-controls` track it.
* **Reduced motion:** 0 elements hidden at rest, full document height, all ten sections
  present. Nothing is revealed by animation.
* **RTL:** the page uses logical properties throughout; the one physical value is a
  documented mirroring rule for the workflow line.

### Tests and build

| Gate | Result |
|---|---|
| `tsc --noEmit` | 0 errors |
| `vitest run` | **503 passed, 3 skipped (506)** across 38 files |
| Prerender | **39 pages**, `robots.txt`, `sitemap.xml` (origin-dependent) |
| `consolidate-css.py --check` | `site.css` matches the template |

`phase36.5_root_routing` covers the seven required properties: root renders the
homepage without `AuthProvider`; `/` makes no `/api/v1/auth/me` request; `/login` is the
application; `/dashboard` stays protected; authenticated deep links resolve to the app;
SSO callbacks/handoffs unchanged; public routes carry no application code.

---

## 4. Stylesheet pipeline (new)

`site.css` is the file the browser loads, but its 60 `--vc-c......` palette tokens are
generated. It is now built from three inputs:

```
src/public/site.template.css   rules a person authors (+ two placeholders)
src/public/site.archive.css    the pre-36.3 rule body, carried forward verbatim
scripts/consolidate-css.py     regenerates site.css; --check fails on drift
```

Verified **byte-identical** to the previous `site.css` before any change, so adopting
the pipeline altered no rule. The homepage's 1,479 new lines live in the template
above the archive marker and are `.hp2-*`-scoped.

---

## 5. What was not done

* **No merge, no manual deploy.** The branch is pushed for review only.
* **No change** to DNS, Cloudflare, backend, database, authentication policy or the
  Phase 24 suites' assertions.
* **No commercial workflow activated** — no form, no registration, no payment, no
  inquiry endpoint. The closing band says so explicitly.
* **No invented proof.** No customers, logos, certifications, prices, testimonials or
  guarantees; `2,000+` remains absent and is still asserted against.

## 6. Screens

`docs/phase36/screens/36.5/`

| File | What it shows |
|---|---|
| `after-full-1440.png` | The whole page, desktop (9,514 px) |
| `after-full-390.png` | The whole page, mobile (14,474 px) |
| `hero-1440.png` / `hero-390.png` | Hero close-up |
| `section-institution-1440.png` | ANP → TMU → VeritasCAT ledger |
| `section-platform-1440.png` | The product showcase |
| `section-offerings-1440.png` | Three offerings (first spread visible) |
| `section-workflow-1440.png` | Translate → review → quality → deliver |
| `section-language-1440.png` | Script as a specification |
| `section-close-1440.png` | Closing statement, routes and documents |

Before/after: `docs/phase36/screens/36.4/after-full-1440.png` (18,941 px, thirteen
sections, four dashboard fragments) against `after-full-1440.png` here (9,514 px,
seven movements, one interface).
