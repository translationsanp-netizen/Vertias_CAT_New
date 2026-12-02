# Phase 26 — VeritasCAT public website

Implementation notes for the public marketing site. Design reference: PR #66 (`docs/phase26-public-website-design.md`
on `phase26-public-website-design`), kept open as the IA/spec source and **not** merged or overwritten.

| Document | Purpose |
|---|---|
| [`architecture.md`](./architecture.md) | Two-root route isolation, the `/` decision, static hosting, SEO posture |
| [`content-to-evidence-matrix.md`](./content-to-evidence-matrix.md) | Every published capability claim → the code that supports it → status and wording limits |
| [`launch-checklist.md`](./launch-checklist.md) | What must be true before this site is publicly reachable, and who decides it |
| `screenshots/` | Desktop and mobile captures, locally built, synthetic data only |

## Route inventory (14)

`/home` · `/platform` · `/solutions/lsp` · `/solutions/enterprise` · `/features/cat-editor` ·
`/features/translation-memory` · `/features/quality` · `/features/workflow` · `/integrations` · `/security` ·
`/about` · `/contact` · `/legal/privacy` · `/legal/terms`

Trailing slashes are normalised (`/features/quality/` === `/features/quality`). An unknown path under a public
namespace renders the site's own 404 page.

**`/` is not a website route.** The bare root belongs to the application and redirects an unauthenticated visitor to
`/login` — which is also where the Phase 24 SSO browser suite enters. The website's front page is `/home`. See
`architecture.md` for why, and the launch checklist for the owner decision that would change it.

## Where the code lives

```
frontend/src/public/
├── content.ts          # single source of truth: nav, footer, capabilities, page metadata, route helpers
├── seo.ts              # head tags, sitemap, robots, canonical origin, indexing switch
├── public.css          # the design system, every selector scoped under .vc-public
├── PublicShell.tsx     # header, mobile nav, dropdowns, footer, section primitives, breadcrumbs
├── ProductPreview.tsx  # synthetic-data product illustrations
├── PublicSite.tsx      # route switch, history handling, head management
└── pages/              # HomePage, ContentPages, TrustPages
frontend/scripts/prerender-public.mjs   # esbuild SSR → 14 static documents + robots + sitemap
frontend/src/main.tsx                   # the two-root split
```

## Commands

```bash
cd frontend
npm run build      # tsc -b && vite build && prerender
npm run typecheck
npx vitest run
```

## Status

Implementation complete, tests green, **not merged and not deployed**. Indexing is disabled; `/contact` has no form
and both legal pages are marked unpublished. See the launch checklist before treating any of this as live.
