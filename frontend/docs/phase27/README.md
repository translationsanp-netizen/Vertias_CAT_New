# Phase 27 — Launch readiness and operational hardening

Hardening pass over the public website merged in Phase 26 (PR #67). No new routes, no new content, no change to the
authenticated platform.

| Document | Purpose |
|---|---|
| [`audit-report.md`](./audit-report.md) | What was audited, the eight findings, before/after performance evidence |
| [`hosting.md`](./hosting.md) | The five static-host rules, per-host configuration, tested behaviour, failure modes |
| [`environments.md`](./environments.md) | Preview vs staging vs production, and the indexing switch |
| [`launch-checklist.md`](./launch-checklist.md) | Every outstanding decision with an explicit acceptance criterion |
| [`../phase26/architecture.md`](../phase26/architecture.md) | Route isolation and the two-root design (unchanged) |
| [`../phase26/content-to-evidence-matrix.md`](../phase26/content-to-evidence-matrix.md) | Claim → code mapping (re-verified, unchanged) |
| `screenshots/` | Desktop, tablet and mobile captures of the audited build |

## Headline results

| Measure | Before | After |
|---|---|---|
| JavaScript per public page | 999 kB | **232 kB** |
| Contrast failures (WCAG AA) | 27 | **0** |
| Unknown path | HTTP 200, sign-in form | **HTTP 404, site's own page** |
| 404 document when indexing is on | `index, follow` + canonical | **`noindex`, no canonical** |
| Routes × breakpoints with a layout/a11y finding | — | **0 of 42** |

Full detail in the audit report.

## Commands

```bash
cd frontend
npm run build      # tsc -b && vite build && prerender (14 pages + 404.html + robots)
npm run typecheck
npx vitest run     # 354 passed | 3 skipped
```

## Status

Audited and hardened. **Not launched:** indexing is disabled, both legal pages are unpublished placeholders, the
contact channel is not live, and the site's front page is `/home` rather than `/`. Every remaining item is an owner
decision recorded in the launch checklist.
