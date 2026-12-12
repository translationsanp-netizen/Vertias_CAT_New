# Static-host requirements

The built site is a directory of static files. It is not self-describing: five rules must be implemented by whatever
serves it, and getting any of them wrong produces a failure that is easy to misdiagnose as an application bug.

This document states the rules, then shows the exact configuration for the hosts in play, then records what was
actually tested.

---

## 1. The five rules

### Rule 1 — Serve the prerendered directory as the page

The build writes one static document per route:

```
dist/index.html                  ← the PUBLIC HOMEPAGE, served at /   (Phase 36.5)
dist/home.html                   ← the same bytes, kept as the homepage alias
dist/platform/index.html          ← /platform
dist/solutions/lsp/index.html     ← /solutions/lsp
dist/features/quality/index.html  ← /features/quality
dist/404.html                     ← the not-found document
dist/app.html                     ← the application shell (NOT a page; see Rule 3)
dist/assets/*                     ← content-hashed JS and CSS
dist/robots.txt · dist/sitemap.xml (when an origin is configured)
```

A request for `/platform` must resolve to `dist/platform/index.html`, and `/features/quality/` (trailing slash) must
resolve to the same file. This is the default behaviour of every sensible static host, which is why it usually works
without being configured — and why it is not obvious when it does not.

### Rule 2 — Fall back to the application shell for everything else that is not a file

The application is a single-page app. `/login`, `/dashboard`, `/projects/abc/documents/def/editor` and every other
application deep link must be served `dist/app.html`, or a signed-in user reloading the page gets a 404 from the host.

```json
{ "source": "/((?!assets/|favicon\\.ico|app\\.html|home\\.html|index\\.html).+)", "destination": "/app.html" }
```

The negative lookahead matters: without it the rewrite also swallows the hashed bundles and the documents. It matches
one-or-more characters after the slash, so `/` itself is never part of the fallback.

### Rule 3 — The root is the homepage document, and the shell is a separate file

**Phase 36.5 replaced the earlier rule.** `/` now belongs to the public site, and the decisive constraint is not a
preference but the host's resolution order: **Vercel checks the filesystem before it applies rewrites**, so a rewrite
from `/` to a homepage file can never fire while `dist/index.html` exists. Two consequences follow, and both are
requirements rather than style:

1. `dist/index.html` **is** the homepage. It is prerendered, crawlable, and contains no application code.
2. The application shell is a **different file**, `dist/app.html`, reached only through the Rule 2 rewrite.

An implementation that creates the homepage as `home.html` and rewrites `/` to it looks correct in configuration and
serves the application shell on a real deployment. It was written during this phase, tested, and rejected for exactly
that reason.

`/home` is a compatibility alias: it is a real prerendered route (`dist/home/index.html`) as well as a rewrite target,
and both it and `/home.html` canonicalise to `/`.

### Rule 4 — Return a real 404 with the site's own document

`dist/404.html` is generated from the same React component the site uses, so it cannot drift from the live route. A
request that matches neither a file nor the application must return **HTTP 404** with that document's body.

Without this, hosts either return an unbranded error page or — worse — apply the SPA fallback, which hands the request
to the application, which then redirects an unauthenticated visitor to a sign-in form that has nothing to do with the
link they followed.

Netlify, Cloudflare Pages and GitHub Pages all pick up `404.html` automatically. Vercel does not, and needs the extra
filesystem route shown below.

### Rule 5 — Normalise trailing slashes

`trailingSlash: false` (or the host's equivalent) so `/features/quality` and `/features/quality/` cannot diverge into
two indexable URLs. The application itself also normalises the pathname, so a trailing slash never reaches the route
table as a 404.

---

## 2. Configuration per host

### Vercel — `frontend/vercel.json` (committed)

```json
{
  "framework": "vite",
  "installCommand": "npm ci",
  "buildCommand": "npm run build",
  "outputDirectory": "dist",
  "rewrites": [
    { "source": "/home", "destination": "/index.html" },
    { "source": "/((?!assets/|favicon\\.ico|app\\.html|home\\.html|index\\.html).+)", "destination": "/app.html" }
  ],
  "trailingSlash": false
}
```

Rule 4 needs one addition that is **not** committed, because it depends on the project: a filesystem route plus a
rewrite to `404.html`. Without it Vercel returns its own error page for unknown paths.

### Netlify — `frontend/netlify.toml` (not committed; for reference)

```toml
[build]
  command = "npm run build"
  publish = "dist"

# Rule 2: SPA fallback to the application shell. Rule 4: Netlify serves 404.html automatically.
#
# Phase 36.6: the target is `/app`, not `/app.html`. Netlify canonicalises a document
# name the same way Cloudflare does, so `/* → /app.html` answers `/login` with a
# redirect to `/app`, which the catch-all then rewrites again — a redirect loop.
#
# A catch-all is survivable on Netlify ONLY because it is applied after the filesystem,
# and `/app` is a real file. It is still written explicitly below for parity with
# `_redirects`, so the two hosts cannot describe the routing differently.
[[redirects]]
  from = "/login"
  to = "/app"
  status = 200

[[redirects]]
  from = "/dashboard/*"
  to = "/app"
  status = 200

[[headers]]
  for = "/assets/*"
  [headers.values]
    Cache-Control = "public, max-age=31536000, immutable"

[[headers]]
  for = "/*.html"
  [headers.values]
    Cache-Control = "no-cache"
```

### Cloudflare Pages — `frontend/public/_redirects` (committed)

Pages serves prerendered directories and `404.html` automatically, so Rules 1, 4 and 5 need no
configuration. Rule 2 does, and **Pages is the one host where the obvious rule is wrong**.

Two documented behaviours combine:

1. Pages redirects an HTML file name to its extensionless form — `/app.html` → 301 → `/app`.
2. Pages applies `_redirects` **before** it matches static assets, and does not re-apply the
   rules to a proxy's result.

So `/*  /app.html  200` cannot work: `/login` proxies to `/app.html`, Pages redirects that to
`/app`, the catch-all matches `/app` and proxies to `/app.html` again. The loop is in the
destination's **canonical form**, not in the destination string. The same file previously
carried `/*  /index.html  200`, which is worse — it removes the loop by serving the marketing
homepage on every application route.

The committed rule set therefore:

* targets `/app`, the form Pages actually serves;
* lists the application's paths explicitly, exact paths before splats, because a catch-all that
  matched `/app` would re-enter the rewrite;
* leaves public paths entirely unconfigured — they are prerendered files, and a rule would
  replace the document;
* is checked by `src/test/_redirects.test.ts`, which reads `App.tsx` and fails if a route has no
  rule, and asserts that no rule can match `/app`.

---

## 3. What was tested, and how

The build was served two ways and audited with a real browser (Chromium 158 via `playwright-core`).

**Test A — plain filesystem server (no rewrites).** `python3 -m http.server` in `dist/`.
Result: the 14 prerendered routes served correctly, including `/features/quality/`. An unknown path returned the
server's own unbranded 404. **This proves the prerendered output is correct and that Rules 1 and 5 hold without any
host configuration.**

**Test B — a host emulating Rules 2–4.** A small server that rewrites known application routes to the shell and
otherwise serves `404.html` with a real 404 status. Result:

| Request | HTTP | Document served | Correct |
|---|---|---|---|
| `/home` | 200 | site front page | yes |
| `/platform` | 200 | prerendered page | yes |
| `/features/quality/` | 200 | prerendered page (trailing slash) | yes |
| `/features/does-not-exist` | 200 | site 404 page | yes |
| `/solutions/nope` | 200 | site 404 page | yes |
| `/nonsense` | **404** | site 404 page | yes |
| `/dashboard` | 200 | application shell → `/login` | yes |
| `/login` | 200 | application shell → sign-in form | yes |
| `/` | 200 | **prerendered homepage** | yes (Phase 36.5; was the application shell) |
| `/home` | 200 | prerendered homepage, address bar canonicalised to `/` | yes |

Client-side navigation across five pages was checked separately: title, description, robots and canonical update, and
no head tag is duplicated.

---

## 4. Failure modes worth recognising

| Symptom | Cause | Rule |
|---|---|---|
| Deep link 404s after a reload | no SPA fallback | 2 |
| Application shell served at `/` | a homepage that is not `index.html` | 3 |
| Homepage markup behind a workspace deep link | fallback rewrite still targets `/index.html` | 2 |
| Unknown path lands on a sign-in form | SPA fallback applied before the 404 handler | 4 |
| Hashed bundles return HTML / MIME errors | fallback rewrite missing its asset exclusion | 2 |
| `/features/quality/` 404s but `/features/quality` works | directory serving disabled | 1, 5 |
| Two indexed URLs for one page | trailing slashes not normalised | 5 |
| Old copy after a deploy | HTML cached | C2 in the checklist |
| `ERR_TOO_MANY_REDIRECTS` on `/login`, `/` or `/dashboard` | a catch-all proxying to a document name the host canonicalises (`app.html`) | 2 |
| Application routes render the homepage | a catch-all rewrote to `index.html` | 2, 3 |
