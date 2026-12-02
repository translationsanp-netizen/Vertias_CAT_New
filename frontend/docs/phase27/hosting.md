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
dist/home.html                    ← the front page, served at /home
dist/platform/index.html          ← /platform
dist/solutions/lsp/index.html     ← /solutions/lsp
dist/features/quality/index.html  ← /features/quality
dist/404.html                     ← the not-found document
dist/index.html                   ← the application shell (NOT a page; see Rule 3)
dist/assets/*                     ← content-hashed JS and CSS
dist/robots.txt · dist/sitemap.xml (when an origin is configured)
```

A request for `/platform` must resolve to `dist/platform/index.html`, and `/features/quality/` (trailing slash) must
resolve to the same file. This is the default behaviour of every sensible static host, which is why it usually works
without being configured — and why it is not obvious when it does not.

### Rule 2 — Fall back to the application shell for everything else that is not a file

The application is a single-page app. `/dashboard`, `/projects/abc/documents/def/editor` and every other authenticated
deep link must be served `dist/index.html`, or a signed-in user reloading the page gets a 404 from the host.

```json
{ "source": "/((?!assets/|favicon\\.ico|home\\.html|index\\.html).*)", "destination": "/index.html" }
```

The negative lookahead matters: without it the rewrite also swallows the hashed bundles and the shell itself.

### Rule 3 — Do NOT rewrite `/`

`/` must reach `dist/index.html` directly, because that is the application's entry point: an unauthenticated visitor
is redirected to `/login` by `RequireAuth`, and the Phase 24 SSO browser suite begins its sign-in journey there. A
rewrite from `/` to `home.html` would put marketing copy on the root and break sign-in. **This is the rule most likely
to be "helpfully" added by someone who assumes a marketing site owns its root.**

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
    { "source": "/((?!assets/|favicon\\.ico|home\\.html|index\\.html).*)", "destination": "/index.html" }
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

# Rule 2: SPA fallback. Rule 4: Netlify serves 404.html automatically.
[[redirects]]
  from = "/*"
  to = "/index.html"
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

### Cloudflare Pages

Pages serves prerendered directories and `404.html` automatically. Rule 2 needs a `_redirects` file:

```
/*  /index.html  200
```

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
| `/` | 200 | application shell → `/login` + SSO form | yes |

Client-side navigation across five pages was checked separately: title, description, robots and canonical update, and
no head tag is duplicated.

---

## 4. Failure modes worth recognising

| Symptom | Cause | Rule |
|---|---|---|
| Deep link 404s after a reload | no SPA fallback | 2 |
| Marketing copy appears at `/`, sign-in redirect gone | a rewrite from `/` to `home.html` | 3 |
| Unknown path lands on a sign-in form | SPA fallback applied before the 404 handler | 4 |
| Hashed bundles return HTML / MIME errors | fallback rewrite missing its asset exclusion | 2 |
| `/features/quality/` 404s but `/features/quality` works | directory serving disabled | 1, 5 |
| Two indexed URLs for one page | trailing slashes not normalised | 5 |
| Old copy after a deploy | HTML cached | C2 in the checklist |
