# 16 — Phased Implementation Roadmap

**Date:** 2026-12-03. **Seven stages. Each stage is one reviewable change.** No stage ships all pages.

## 1. Sequencing logic

Three constraints determine the order:

1. **Tokens before pages.** Changing a token after 24 pages exist means re-reviewing 24 pages.
2. **Homepage before interior pages.** The homepage establishes the visual and motion vocabulary; interior
   pages reuse it. Building them first guarantees divergence.
3. **Behaviour before content volume.** Motion, accessibility and performance primitives are cheapest to add
   once, at the start, and most expensive to retrofit across 26 routes.

**Anti-pattern explicitly rejected:** one "website redesign" branch touching every page, which *cannot* be
reviewed, and where a single regression forces a full revert.

## 2. Stage overview

| Stage | Scope | Depends on | Deliverable of this doc set | Risk if skipped |
|---|---|---|---|---|
| **1** | Design system, tokens, shared components | — | `04`, `11`, `12`, `14` §2 | Every later page invents its own styles |
| **2** | Homepage | 1, **D3, D5** | `06`, `08` §5, `09` §4 | No visual anchor for other pages |
| **3** | Platform pages + interactive showcase | 1, 2 | `07` Group A/B, `09` | Product story stays generic |
| **4** | Managed services pages | 1, 2 | `07` Group C | Two-offering promise half-built |
| **5** | Enterprise & institutional pages | 1, 2 | `07` Groups D/E | Credibility gap for enterprise buyers |
| **6** | Pricing, demo & quotation | 1, **D6, D7** | `07`, `10` §3 | **No conversion path at all** |
| **7** | Motion, a11y, performance, SEO hardening | 1–6 | `08`, `11`, `12`, `13` | Debt compounding across 26 routes |

## 3. Per-stage detail

### Stage 1 — Design system and shared components
**Scope:** token layer (neutral ramp, semantic layer, type scale, spacing, radii, shadows, motion tokens);
`Container`/`Section`/`Band`/`Grid`; `Button` (all states), `Card`, `Pill`, `Eyebrow`, `Rule`, `Stat`;
`Reveal` + `useReducedMotion`; `SectionHeading`, `Lede`, `FeatureList`, `ComparisonList`, `DoDontPanel`,
`LimitList`; focus-visible systemisation; skip link; `<main>` landmark.
**Not in scope:** any page content, any new route.
**Verification:** the **14 existing routes render byte-identically or with reviewed diffs**; Lighthouse on
`/home` unchanged; axe 0 violations on existing routes.
**Exit criteria:** token names from `04` §1 all present; no page-specific CSS added; a snapshot of the 14
existing routes captured before and after.

### Stage 2 — Homepage
**Scope:** all 14 sections (`06`), hero sequence (`08` §5), showcase with 4 tabs (`09` §4), sticky workflow
story + fallback, trust section, final conversion, footer.
**Blocked by:** **D3** (redirects — because nav/footer link targets change), **D5** (which routes are
launch-ready — because every CTA points somewhere).
**Verification:** budgets on `/home` (`13`), full responsive matrix (`11` §7), a11y protocol (`12` §5),
reduced-motion review, no-JS render check.
**Risk:** the hero is where scope creep lives. Freeze the 14 sections at review entry.

### Stage 3 — Platform pages and showcase reuse
**Scope:** `/platform` + CAT editor, translation memory, terminology, projects, QA, workflow, reporting,
integrations, security/governance; showcase component reused with per-page tab presets.
**Depends on:** Stage 2 (showcase component proven).
**Verification:** every page carries a **"limits"** section (`07` §A rule); no capability claimed that `09`
classification does not support.
**Risk:** 10 pages of similar shape drift into ten different layouts. Enforce one template with slots.

### Stage 4 — Managed services
**Scope:** `/services` + translation, revision/QA, interpretation & transcription *(conditional)*, legal &
official *(conditional)*, technical/medical/localisation, plus `/professional-network`.
**Depends on:** Stage 2; **D7** for the network figure.
**Verification:** service pages describe a **process**, not a product feature list; every page states what is
*not* offered or not yet operational.
**Risk:** promising capacity (languages, turnaround, coverage) that operations cannot support. `07` Group C
forbids figures not supplied by the owner.

### Stage 5 — Enterprise and institutional
**Scope:** `/enterprise`, `/industries`, `/about`, `/about-tmu`, `/about-anp`, `/contact`, legal pages,
branded 404.
**Depends on:** Stages 3–4 (these pages link into both offerings); **ANP/TMU co-branding decision** (`15` §9).
**Verification:** no invented company facts, addresses, founding dates, headcount or certifications.
**Risk:** `/about-anp` describes a third party's relationship — requires owner-supplied wording.

### Stage 6 — Pricing, demo, quotation
**Scope:** `/pricing` (architecture, **no figures**), `/request-demo`, `/request-quote` (staged form),
individual/team/agency/enterprise licensing sections.
**Blocked by:** **D6** (pricing publication model), plus a decision on where submissions go.
**Hard constraint:** **no registration, subscription, payment, billing, or quotation submission is
activated.** Forms are specified, not wired (`10` §3).
**Verification:** form is keyboard-complete, has no third-party script, and submits nowhere until approved.
**Risk:** shipping a form that silently discards submissions is worse than shipping none. If it cannot be
wired to an approved destination, it ships as `mailto:` or is not shipped.

### Stage 7 — Motion, accessibility, performance, SEO hardening
**Scope:** audit every route against `08`, `11`, `12`, `13`; fix drift; finalise sitemap/robots/canonicals;
verify fail-closed indexing; per-route OG; 404; redirect verification.
**Why last but not optional:** this is where the acceptance criteria in `17` are actually measured.
**Risk:** treated as a "polish pass" and skipped. It is a stage with exit criteria, not a nice-to-have.

## 4. Independence and parallelism

- Stages 3 and 4 are **independent of each other** and may be reviewed in parallel **after** Stage 2.
- Stage 5 depends on both (its pages link into each offering) but its `/about` and legal pages are independent
  and may be pulled forward.
- Stage 6 depends on commercial decisions, not on design work — it can be specified now and built when D6/D7
  resolve.
- Stage 7 cannot start before 3–6 land, but the **budgets and a11y gates are established in Stage 1**, so
  drift is caught continuously rather than at the end.

## 5. Dependencies table (blocking vs non-blocking)

| Decision | Blocks | Consequence of delay |
|---|---|---|
| **D3** redirects approved | Stage 2 | Nav links point at old `/features/*` URLs |
| **D5** launch-ready route list | Stage 2 | CTAs and nav cannot be finalised |
| **D6** pricing publication | Stage 6 | `/pricing` cannot ship |
| **D7** network figure | Stage 4 | `/professional-network` and `06` §8 cannot use it |
| **D1** zero new runtime deps | Stage 1 | Motion approach re-opens mid-project |
| **D2** axe + Lighthouse CI | Stage 1 | Gates in `17` unmeasurable |
| **D4** `/home` stays public home | Stage 2 | Routing risk to `/` and SSO entry |
| **D8** third-party services | none now | Any addition re-opens perf and privacy review |
| **D9** single typeface | Stage 1 | Type scale re-opens if a serif is added |
| **D10** interpretation/transcription resourcing | Stage 4 | That route ships or is dropped |
| **D11** quotation file upload | Stage 6 | `/request-quote` limited to text fields |
| **D12** legal review of privacy/terms | before any subscriber onboarding | No SaaS data hosted without a notice |
| **D13** response-time commitment | Stage 6 | Contact copy cannot promise a deadline |

## 6. Effort shape (relative, not a schedule commitment)

| Stage | Relative effort | Reusability created |
|---|---|---|
| 1 | Medium | High — everything after reuses it |
| 2 | High | Medium — patterns, not components |
| 3 | High | High — one template, 10 pages |
| 4 | Medium-high | Medium |
| 5 | Medium | Low |
| 6 | Medium | Low (but highest commercial value) |
| 7 | Medium | None (it is verification) |

**No calendar estimates.** Velocity depends on review capacity and owner-decision latency, neither of which
is known. Anyone producing a date from this table is inventing one.

## 7. Risks across the whole roadmap

| Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|
| Route count grows beyond 24 during implementation | Medium | Thin content, longer delivery | `05` §2 caps it; additions require removing one |
| Token changes after pages exist | Medium | Re-review of many pages | Stage 1 gate + snapshots |
| Motion implemented per page | High | Inconsistency, perf drift | Only `Reveal` animates; Stage 7 audit |
| Content written by engineers instead of owners | High | Invented claims | `06` claims table; `18` limitations |
| Commercial decisions (D3/D5/D6/D7) delayed | High | Stages 2, 4, 6 stall | Surface early; stages 1, 3 can proceed |
| Accessibility deferred to Stage 7 | Medium | Retrofit cost | Gates in Stage 1; axe in CI from the start |
| Redirects forgotten | Medium | Broken inbound links from 14 existing URLs | `05` §7 + Stage 7 verification |
| Public bundle imports app code | Low-medium | Perf + auth side-effects | Import boundary check (`14` §2) |

## 8. Stage exit criteria (all stages)

1. Only the routes in scope are touched.
2. No authenticated module imported into the public bundle.
3. axe: 0 violations on touched routes.
4. Budgets in `13` met on touched routes.
5. Responsive matrix (`11` §7) checked on touched routes.
6. Reduced-motion verified on touched routes.
7. No new runtime dependency.
8. Owner decisions outstanding for the **next** stage listed explicitly in the PR description.
