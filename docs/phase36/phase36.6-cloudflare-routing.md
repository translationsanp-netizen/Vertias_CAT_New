# Phase 36.6 — Cloudflare Pages routing correction

A routing-only change. No redesign, no authentication change, no backend, DNS or Cloudflare
project settings touched.

| | |
|---|---|
| **Branch** | `arena/fc2b0953-vertias-cat-new` (based on `ebacb92`) |
| **Files changed** | `frontend/public/_redirects`, two tests, `docs/phase27/hosting.md`, and a new `frontend/scripts/serve-pages.mjs` |
| **Vercel config** | **untouched** — `vercel.json` still carries the catch-all, which is correct there |

---

## 1. Root cause

Cloudflare Pages does two things that, in combination, make the previous rule set loop. Both
are documented, and the interaction between them is what the ticket describes.

1. **Pages redirects a document name to its extensionless form.** From *Serving Pages*:
   "Pages will also redirect HTML pages to their extension-less counterparts: for instance,
   `/contact.html` will be redirected to `/contact`." So **`/app.html` → 301 → `/app`.**

2. **Pages applies `_redirects` before it consults the filesystem.** From *Redirects*:
   "Redirects are always followed, regardless of whether or not an asset matches the incoming
   request", and only the first matching rule applies.

The old file carried:

```
/*           /app.html     200
```

Trace `/login`:

```
GET /login        → matches /*          → proxy → /app.html
                  → Pages 301s the document to /app
GET /app          → matches /* again    → proxy → /app.html → 301 → /app → …
```

It never terminates. The loop is **not** in the destination string — it is in the destination's
**canonical form**. That distinction is the whole fix: `/app.html` is a redirect target, `/app`
is the document.

The same file had earlier carried `/*  /index.html  200`, which is the other tempting repair and
is worse: it removes the loop by serving the marketing homepage to every application route.

---

## 2. The rule set

`frontend/public/_redirects`, replacing the catch-all with an explicit inventory:

```
# exact paths — the application's own routes
/login  /dashboard  /projects  /admin  /workflows  /handover  /deliveries
/settings  /reports  /resources  /my-work  /reviews  /qa  /quality
/notifications  /sso/callback  /sso/default/callback        → /app   200

# nested paths — exact rules first, then splats
/dashboard/*  /projects/*  /admin/*  /workflows/*  /handover/*  /deliveries/*
/settings/*  /reports/*  /resources/*  /login/*  /sso/*     → /app   200
```

Four properties hold, and each is asserted by a test:

| Property | Why |
|---|---|
| **No rule targets `/app.html`** | That name is 301'd to `/app`; proxying to it is a redirect into the loop |
| **No rule matches `/app`** | `/app` is served from the `app.html` asset by Pages' own canonicalisation — no rule involved, so nothing to loop through |
| **No catch-all at all** | A catch-all is the only construct that could match `/app` |
| **Every rule is `200`** | A non-200 is a redirect, which would appear in the address bar and (on `/app`) re-enter the rule set |

Public namespaces are **not configured at all** — `/platform`, `/services`, `/features`, `/about`,
`/industries`, `/commercial`, `/pricing`, `/integrations`, `/security`, `/legal`, `/solutions`,
`/enterprise-solutions`, `/contact`. They are prerendered files (`dist/platform/index.html`), and
Pages serves a file before anything else. A rule would *replace* the document, which is exactly
what the ticket asks not to happen.

### `/home`

`/home` still works, and now works better. It is its own prerendered page
(`dist/home/index.html`), so Pages serves it directly with **no rule**. The previous file proxied
it to `/index.html`, which on Pages costs an extra hop — that document is itself canonicalised to
`/`. The rule was removed; `main.tsx` still canonicalises the address bar to `/` after load.

### `/app`

Handled by **absence**, which is stronger than a rule. `/app` is where Pages canonicalises
`app.html` to, so it is the file itself. A request for `/app.html` gets Pages' standard
`301 → /app`, which terminates.

### SSO

Two different things are called "the SSO path", and conflating them is a trap:

* The **OIDC redirect URI** is `https://<api-origin>/api/v1/auth/sso/<provider>/callback`, on the
  API origin. This file never sees it.
* The **browser handoff** lands on the frontend origin as `/login?sso=complete` (or
  `sso_error=<code>`), which the `/login` rule already serves — query strings are not part of
  matching.

`/sso/callback`, `/sso/default/callback` and `/sso/*` are kept as the defensive case for a
provider configured with a frontend return path. They must reach the shell, which mounts the
login page and redeems the one-shot HttpOnly handoff cookie. Verified below.

---

## 3. How this was verified, and why not with a normal static server

`vite preview` and `python -m http.server` cannot reproduce the bug: neither canonicalises
`/app.html`, and both consult the filesystem before rules. A Pages-only routing bug passes on a
generic server — which is exactly how this one shipped.

So the verification ran the real `dist/` through **`frontend/scripts/serve-pages.mjs`**, a
committed emulator that implements the six documented Pages decisions in the documented order,
including rule 3a (a rewrite to a document name inherits canonicalisation) — the step that makes
the old rule set loop.

**It reproduces the reported failure.** With the old `/* /app.html 200` rule, a browser gets:

```
page.goto: net::ERR_TOO_MANY_REDIRECTS at http://127.0.0.1:4404/
```

With the committed rule set, all 35 probes below return in **zero hops**.

### Byte-level results (`scripts/serve-pages.mjs`, real production build)

| Path | Status | Hops | Document |
|---|---|---|---|
| `/` | 200 | 0 | homepage |
| `/home` | 200 | 0 | homepage |
| `/platform` `/services` `/features/quality` `/about` `/industries` `/commercial` `/pricing` `/integrations` `/security` `/legal/privacy` | 200 | 0 | each its own prerendered page |
| `/login` | 200 | 0 | application shell |
| `/dashboard` `/projects` `/admin` `/workflows/templates` `/handover` `/deliveries` `/settings` `/reports/subscriptions` `/resources/tm` `/my-work` `/reviews` `/qa` `/quality` `/notifications` | 200 | 0 | application shell |
| `/projects/PRJ-0417/documents/doc-3/editor` | 200 | 0 | application shell |
| `/admin/identity` | 200 | 0 | application shell |
| `/sso/callback` `/sso/default/callback` | 200 | 0 | application shell |
| `/app` | 200 | 0 | application shell |
| `/app.html` | 301 | 1 | → `/app` (Pages' own canonicalisation, terminates) |
| `/nonsense-page` | 404 | 0 | branded 404 document |

### Browser results (Chromium 158, against the emulator)

Each route was loaded, every network request recorded, and every navigation counted.

```
PUBLIC ROUTES   authMe=0  api=0  appChunk=0  hostRedirects=0
  /  /home  /platform  /services  /features/quality  /about  /legal/privacy

APPLICATION     status=200  appChunk=1  hostRedirects=0  homepageMarkup=false
  /login  /dashboard  /projects  /admin  /sso/callback  /handover  /my-work  /app
```

* **No `AuthProvider` on a public route.** `AuthProvider` is what calls `GET /api/v1/auth/me`, so
  the property reduces to a request count: **zero**, on every public route.
* **No application code on a public route.** The `App` chunk is fetched only on application
  routes.
* **No host redirect anywhere.** The only navigations are client-side and intended:
  `/home` → `/` (canonicalisation in `main.tsx`), and a protected route → `/login`
  (`RequireAuth` working).
* **`/app` reaches the sign-in form**, and an unmatched path returns the branded 404 with a real
  404 status — not the SPA fallback, because `dist/404.html` disables it.

### SSO handoff

```
/login?sso=complete                        200  appChunk=1  hops=0
/login?sso_error=sso_failed                200  appChunk=1  hops=0
/login?sso=complete&return_path=%2Fprojects 200  appChunk=1  hops=0
/sso/callback?sso=complete                 200  appChunk=1  hops=0
```

---

## 4. Tests

Two suites were added or corrected; both are new assertions, not weakened ones.

**`src/test/_redirects.test.ts` — 15 cases, new.** It parses `_redirects` the way Pages does and
checks the rule set as a whole:

* no rule targets `/app.html`, `/index.html`, `/`, or matches `/app`; no catch-all; all rules are
  `200`
* **the inventory is read out of `src/App.tsx`** — every `pathname === "…"` and
  `pathname.startsWith("…/")` must have a rule. A route added to the app without a rule here
  fails the suite rather than 404ing in production on an authenticated reload.
* deep links (`/projects/PRJ-0417/documents/doc-3/editor`, `/workflows/instances/inst-3`, …),
  both SSO entry points, and `/sso/*`
* **all 38 non-alias public paths from `PUBLIC_PATHS` are matched by no rule**, and the 13 namespaces
  the ticket names are not shadowed — including `<namespace>/deeper/page`
* ordering (exact before splats), duplicate sources, and that `_redirects` reaches `dist/`

**`phase36.5_root_routing.test.tsx`** — the case that asserted the old catch-all was rewritten to
the contract that replaced it: no rule may target `app.html` or `index.html`, no wildcard may
swallow `/app`, `/` and `/home` need no rule.

| Gate | Result |
|---|---|
| `tsc --noEmit` | 0 errors |
| `vitest run` | **518 passed, 3 skipped (521)** across 39 files (was 503 before this change) |
| Prerender | 39 pages, `robots.txt`, indexing disabled |
| `npm run build` | clean |

Two pre-existing failures surfaced and were fixed rather than skipped: the previous commit's
`.vc-synthetic-note` reset was unscoped (it could reach other public pages — now `.hp2`-scoped), and
my own new ordering assertion caught `/sso/*` sitting above the exact rules.

---

## 5. Vercel is unchanged, and must stay that way

`vercel.json` still has its catch-all to `/app.html`. That is **correct on Vercel**, which resolves
the filesystem *before* rewrites and does not canonicalise `/app.html` to `/app`. The two hosts
need different rules for the same reason they need different rule files: they resolve in opposite
orders. `_redirects` is not read by Vercel.

`docs/phase27/hosting.md` now states this explicitly, replaces its incorrect
"Cloudflare Pages: `/*  /index.html  200`" section, corrects the Netlify example (which had the
same `/app.html` loop), and adds both failure modes to the symptom table.

---

## 6. What I could not do, and what to check

**I could not inspect a Cloudflare Pages preview.** Outbound network access in this environment
is restricted to an allowlist that does not include `*.pages.dev`, and the connected app in this
session is **Vercel**, which cannot read Cloudflare deployment state. So "check the Cloudflare
Pages preview, not only a local Vite server" is **not** satisfied by me, and I am not going to
claim it is.

What was done instead, and what remains:

1. ✅ The verification ran against a committed emulator of Pages' documented semantics, not a Vite
   server — including reproducing `ERR_TOO_MANY_REDIRECTS` on the old rule, so the harness is known
   to detect this class of bug.
2. ⬜ **Owner action:** open the Pages preview for this branch and confirm:
   * `/` renders the homepage
   * `/login` renders sign-in with no redirect warning
   * `/platform` renders its own page
   * `/dashboard` reaches sign-in (client-side, no loop)
   * `/app` renders sign-in
   * `curl -sI https://<preview>/login | grep -i x` shows **200, no `Location`**
3. ⬜ Confirm the Pages project builds `frontend/` with output `dist` and that `_redirects` appears
   in the deployment's file listing. If the build root is the repository root, `dist/_redirects`
   will be missing and Pages will fall back to its default SPA behaviour — the homepage on every
   application route.

---

## 7. Deploy note

No Cloudflare project settings, environment variables, DNS or production configuration were
changed. Merging this changes what the *next* Pages build deploys; it does not deploy anything.
