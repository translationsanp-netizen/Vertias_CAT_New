# Phase 26 — Public website architecture

## 1. The problem this had to solve

The repository is a single Vite application whose `AuthProvider` calls `/api/v1/auth/me` on mount and whose
`RequireAuth` guard redirects to `/login` when that call fails. Rendering marketing pages inside that tree produces one
of two failures on every page view:

- the visitor is bounced to a sign-in form they have no credentials for, or
- the page makes a protected API call it should never make.

Rendering *outside* it, but sharing `index.html`, produces a third: a prerendered storefront inside the document that
every authenticated deep link falls back to, flashing marketing at a signed-in user.

So the site is built as **two React roots against one build**, chosen before anything mounts.

## 2. Route isolation

```
                     ┌─ resolveExperience(pathname, hasStoredSession) ─┐
                     │                                                 │
              "public"                                            "app"
                     │                                                 │
        <PublicSite/> (new root)                            <App/> (unchanged root)
        no AuthProvider, no session read,                    AuthProvider → /auth/me →
        no API request, no cookie                            RequireAuth → workspace
```

`frontend/src/main.tsx` decides; nothing else does.

| Path | Experience | Session required |
|---|---|---|
| `/home` | public (the website's front page) | no |
| `/platform`, `/solutions/*`, `/features/*`, `/integrations`, `/security`, `/about`, `/contact`, `/legal/*` | public | no |
| unknown path under a public namespace, e.g. `/features/nope` | public 404 page | no |
| `/` | app — redirects an unauthenticated visitor to `/login` | yes, unchanged |
| `/login`, `/dashboard`, `/projects/*`, `/resources/*`, `/qa`, `/reports`, `/settings`, `/admin`, `/my-work` | app | yes, unchanged |
| any other unknown path | app (unchanged) | yes, unchanged |

### Why `/` stays with the application

This was implemented differently first, and reverted. Serving the website at `/` to a visitor with no session looked
like the right tie-break, but it broke the authenticated platform's entry contract: an unauthenticated visitor to `/`
is redirected to `/login` by `RequireAuth`, and **that URL is where the Phase 24 real-Chromium SSO suite begins its
sign-in journey**. Seven browser tests in that suite load `spec.frontend + '/'` and wait for the SSO organisation
input, so moving marketing copy onto `/` failed them in CI.

Two constraints ruled out the alternatives: this phase must not change the authenticated platform's behaviour, and it
must not weaken or edit tests to make new work pass. So `/` keeps its existing behaviour, and the website's front page
is `/home`.

Making `/` the marketing homepage is a legitimate future change, but it has to move the application's entry point and
the browser suite's entry contract together, deliberately, with the SSO journey re-verified at its new URL. That is an
owner decision and is recorded on the launch checklist.

### Static hosting

`dist/index.html` remains the untouched application shell. The homepage is emitted as `dist/home.html` and reached at
`/` by a rewrite, so no authenticated deep link ever serves marketing markup:

```json
{ "rewrites": [
    { "source": "/((?!assets/|favicon\\.ico|home\\.html|index\\.html).*)", "destination": "/index.html" }
] }
```

There is deliberately **no rewrite for `/`**: the bare root must reach the application shell, which is what redirects an
unauthenticated visitor to `/login`. The home page is reached at `/home`, resolved by the ordinary SPA fallback.

If the bundle clears a prerendered document to mount the application, it removes the `data-prerendered="public"`
marker and empties the container **before** `createRoot`, so no marketing content is painted behind the workspace. On a
host with no rewrite rule the home document arrives as `/home.html`; the entry point rewrites the address bar to
`/home`.

`/home.html` also normalises to `/home` in `normalizePath`, so `isPublicPath`, `metadataFor` and the router agree with
what the address bar shows.

## 3. Design system

`frontend/src/public/public.css` — every selector is scoped under `.vc-public`, so the public site cannot restyle the
application. Tokens: navy `#183852`, cyan `#06BEEF`, white, and an accessible neutral ramp. Components: header with
disclosure dropdowns, mobile menu, footer, section and section-head rhythms, buttons (primary / secondary / ghost /
dark), cards, notices (including a `--pending` variant used for every pre-launch statement), prose, bullets, grids, and
the synthetic product previews.

`ProductPreview.tsx` renders four **illustrative** mock-ups (`role="img"` + `aria-label` + a visible synthetic-data
note). All content in them is invented and labelled as such; no screenshot of unfinished UI is used.

## 4. Rendering and SEO

`scripts/prerender-public.mjs` runs after `vite build`, bundles `PublicSiteForPath` with esbuild, and writes 14 static
documents plus `robots.txt` and, conditionally, `sitemap.xml`.

**Indexing is fail-closed.** It requires *both* `VITE_PUBLIC_SITE_ORIGIN` and `VITE_PUBLIC_SITE_ALLOW_INDEXING=true`.
Otherwise every page emits `<meta name="robots" content="noindex, nofollow">`, `robots.txt` is `Disallow: /`, and there
is no canonical, no `og:url` and no sitemap. Production indexing stays off until the owner approves it.

`applyHead` owns the entire public head and clears it before writing, so a prerendered document does not end up with
two descriptions, two robots directives and two favicons after hydration.

## 5. What this phase did not touch

No backend change. No change to authentication, SSO, SCIM, API credentials, tenant authorization or session
behaviour. No new framework, no second backend, no database, no CRM, no analytics, no third-party script, no external
integration, no DNS or deployment change.
