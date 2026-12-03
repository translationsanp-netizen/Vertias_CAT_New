# 17 — Acceptance Criteria

**Date:** 2026-12-03. Two sets: **(A) acceptance of this documentation phase**, and **(B) acceptance criteria
for the implementation stages**. A criterion that cannot be measured is not listed.

## Part A — Acceptance of Phase 30 (this documentation set)

The twelve criteria from the brief, each mapped to where it is satisfied and how it is checked.

| # | Criterion | Satisfied by | How it is checked |
|---|---|---|---|
| 1 | **Distinctive, premium identity** — not a generic AI-startup aesthetic | `04` (tokens, type scale, restraint rules; explicit rejections of gradients/glass/oversized empty heroes) | Token list is complete and named; prohibited patterns listed; cyan-as-text rule is grep-verifiable |
| 2 | **Interaction quality benchmarked against leading enterprise sites** | `03` (8 competitors, observations vs assumptions separated), `08` (12 rules, technique verdicts) | Every motion pattern has a trigger, duration, easing, and a reduced-motion equivalent |
| 3 | **Complete homepage specification** | `06` — 14 sections, each with purpose, content, layout, motion, tablet, mobile, a11y | All 14 sections present; no section lacks a mobile composition |
| 4 | **Page-by-page plan** | `07` — 24 marketing routes + 2 legal, grouped A–E, launch status per page | Route count in `07` matches `05` matches the inventory table; no page exists solely to inflate count |
| 5 | **Coherent motion system** | `08` — thesis, rules, tokens, timings, reduced-motion mode | Durations/easings come from tokens, not literals; only `Reveal` animates entrances |
| 6 | **Evidence-based demos** | `09` — R/C/F classification; existing `ProductPreview` components reclassified as C | **No class F (future concept) is permitted on the site**; every demo has a class |
| 7 | **Equal SaaS / managed-services visibility** | `06` (hero dual CTA, §3 two offerings), `05` (nav structure) | Both journeys present in hero, nav, and footer on every page template |
| 8 | **Clear integrated offering** | `06` §10, `07` `/enterprise` | Third offering has its own route and nav slot |
| 9 | **Considered responsive behaviour** | `11` — 6 breakpoints, 10-viewport matrix, per-section mobile compositions | Hero dual CTA visible without scroll at every mobile viewport; no horizontal overflow |
| 10 | **Accessibility and performance standards** | `12` (WCAG 2.2 AA + test protocol), `13` (budgets + CWV) | Contrast computed per pair; budgets numeric; third-party count = 0 |
| 11 | **Authenticated/SSO architecture preserved** | `02`, `14` §1/§2 | No file proposes changing `main.tsx` split, `App.tsx`, `/login`, SSO, or `readLocation()` |
| 12 | **Actionable staged roadmap** | `16` — 7 stages with dependencies, exit criteria, risks | Each stage lists what it depends on and what it must not touch |

### A2. Documentation-integrity criteria

| # | Criterion | Check |
|---|---|---|
| 13 | Every internal `§` cross-reference resolves to a real file and section | Link check over `docs/phase30/` |
| 14 | Every competitor claim carries a URL and access date | `03`, `18` source tables |
| 15 | Visual observation and implementation inference are labelled separately | `03` per-site "observed" vs "inferred" |
| 16 | No invented logos, testimonials, awards, certifications, revenue, performance figures, customer counts | Search for the prohibited terms; zero hits outside prohibition statements |
| 17 | The 2,000+ figure appears only as owner-supplied and gated | `06` §8, `18` §3 |
| 18 | No price, no self-service promise, no unimplemented capability stated as available | `07` per-page claims discipline; `09` classification |
| 19 | No application code, workflow, config, DNS or hosting change | `git diff --stat` shows only `docs/phase30/**` |
| 20 | Phase 29 branches untouched | `git ls-remote` SHAs for #71/#72/#73 unchanged |

## Part B — Acceptance criteria for implementation

These apply per stage (`16` §8), and are the gate for merging any implementation PR.

### B1. Visual and interaction

1. Every colour, space, radius, shadow, duration and easing comes from a token — **zero literal hex values or
   ms values in component CSS**.
2. `--vc-cyan` (#06BEEF) is never used as text on a light surface.
3. No gradient backgrounds, no glassmorphism/backdrop-blur panels, no oversized empty hero, no repeating
   identical card grid across more than two consecutive sections.
4. All entrance motion goes through `Reveal`; no page-local animation code.
5. Maximum one sticky section per page; sticky disabled below 1024px and under reduced motion.
6. Animation affects only `transform` and `opacity`.

### B2. Content integrity

7. No customer logo, testimonial, award, certification, revenue figure, performance percentage, or customer
   count appears anywhere.
8. Every demo carries a class (R/C) and, where synthetic data is shown, an on-screen illustrative label.
9. Every platform page has a visible "limits" section.
10. `/pricing` contains no monetary figure and no self-service signup promise.
11. No form submission target is activated; no registration, subscription, payment or billing path exists.

### B3. Accessibility

12. axe-core: 0 violations on every route in scope.
13. Keyboard-only completion of every journey.
14. `focus-visible` on 100% of interactive elements; two-tone ring preserved.
15. One `h1` per page; no skipped heading levels; `<main>` landmark; skip link.
16. 200% zoom at 1280px: no clipping, no horizontal scroll. Reflow at 320px: single column.
17. Reduced-motion mode: no motion, no sticky, fully operable.
18. No content requires JS to become visible.

### B4. Performance

19. Homepage ≤ 950KB total; interior ≤ 700KB.
20. LCP ≤ 2.0s, INP ≤ 150ms, CLS ≤ 0.05 on `/home`, `/platform`, `/pricing`.
21. Zero third-party requests.
22. No raster image above the fold; no image is the LCP element.
23. Zero new runtime dependencies.

### B5. Architecture and routing

24. Public bundle contains no authenticated module (`src/api`, `src/auth`, `src/app`, `src/components`).
25. `main.tsx` public/app decision unchanged; `AuthProvider` not mounted on public routes.
26. `/login`, SSO flows, and `readLocation()` behaviour unchanged.
27. All routes pre-rendered from one inventory; sitemap generated from the same inventory.
28. Indexing remains fail-closed (both env flags required); preview noindex.
29. Old URLs resolve via host-level 301 (`05` §7); no client-side redirect.
30. Branded 404 renders for unknown paths; namespace rules preserved.

### B6. Process

31. Each stage is a separate PR touching only its routes.
32. Existing test gates preserved: `phase26_public_website_ui` (42) and `phase27_launch_readiness` (29) still
    pass, plus any added assertions. **Coverage may be added, never weakened.**
33. `backend/tests/browser/**` untouched, including the 7 Phase 24 SSO tests.
34. CI reported honestly: pending is never described as passed.

## Part C — What "done" does not mean

- **Not** "the website is launched." Phase 30 is design; launch requires hosting, DNS, indexing and legal
  decisions that are out of scope.
- **Not** "accessible certified" or "WCAG certified". Conformance is *designed to meet* and *tested*, never
  claimed as certification.
- **Not** "enterprise-ready". No SOC 2, ISO 27001, uptime SLA, or security certification is claimed.
- **Not** "pricing published". No figures exist in this phase.
- **Not** "forms live". Forms are specified only.

## Part D — Verification commands (documentation phase)

```bash
git status --porcelain                      # only docs/phase30/** appears
git diff --stat origin/main                 # documentation only
ls docs/phase30/                            # 00–18 present
grep -rn "SOC 2\|ISO 27001\|testimonial" docs/phase30/   # only prohibition contexts
grep -rn "2,000" docs/phase30/              # only owner-supplied/gated contexts
git ls-remote --heads origin 'refs/heads/phase29*'       # SHAs unchanged
```
