# 01 — Executive Summary

**Date:** 2026-12-03 · Full detail in `00-readme.md` and files `02`–`18`.

## 1. The situation

VeritasCAT operates three connected offerings and its public website currently communicates none of them
distinctly:

1. **Enterprise CAT/TMS SaaS** — the VeritasCAT platform.
2. **TMU managed human translation services** — professional translation, revision and QA.
3. **Integrated enterprise solutions** — technology and services delivered together.

The existing public site is **better engineered than it looks**. Verified: 14 pre-rendered routes, a real
design-token layer (30 tokens, consistent naming), correct semantic labels on product visuals, a
`prefers-reduced-motion` block, and a **fail-closed SEO posture** that only permits indexing behind two
explicit environment flags.

What it lacks is a visual language: **3 CSS transitions, 2 animation references, 0 keyframes, 0 motion
tokens**, and no shared component vocabulary. Every page is competently typeset and visually anonymous.

## 2. The strategy

### 2.1 A structural differentiator, not a decorative one

Eight competitors were examined (RWS, Smartcat, Phrase, TransPerfect, Welocalize, Lionbridge, DeepL, and RWS's
platform page). **Seven lead with a claim headline, a logo wall, and one primary demo CTA. None presents two
equally prominent commercial paths.**

VeritasCAT genuinely has both a software product and a human services organisation. That is the site's spine:

> **"Use the VeritasCAT Platform"** and **"Get Professional Translation Services"** — equally prominent, on
> every page template, from the hero down.

The third offering (integrated enterprise solutions) gets its own route and nav slot, positioned where an
enterprise buyer expects it: after both offerings are understood, not before.

### 2.2 Restraint as a premium signal

The clearest finding from the competitor set: **DeepL — the most visually restrained — reads as the most
premium.** No badges, no logo carousel, no metric cards. One tool, generous space, strong type.

Correspondingly, the design rejects the generic AI-startup vocabulary that would immediately age: gradient
meshes, glassmorphism, oversized empty heroes, floating 3D objects, and repeating identical card grids.

**Identity comes from:** a 12-step neutral ramp under the existing navy/cyan; a 10-step type scale with
`clamp()` headings and a 68ch measure; a 13-step spacing ladder built on a 4px base; hairline rules instead of
card borders; and product visuals as evidence rather than decoration.

### 2.3 One hard colour rule

`--vc-cyan #06BEEF` is **3.0:1 against white** — it fails AA for text and must never carry it. The text-safe
cyan is `--vc-cyan-deep #02719a` at 6.2:1. The brand colour is kept for fills, bars, diagrams and 1–2
emphasis elements per composition. This single rule prevents the most common regression in a brand refresh.

## 3. What gets built

| Area | Outcome |
|---|---|
| **Routes** | **14 → 24 marketing routes + 2 legal placeholders.** 14 new, 10 rewritten, 2 retired into redirects |
| **Homepage** | 14 sections specified in full, from a type-led dual-CTA hero to an institutional footer |
| **Platform** | 10 pages, each with a mandatory **limits** section |
| **Managed services** | `/services` + 6 sub-pages, 2 flagged conditional |
| **Commercial** | `/pricing` (architecture, **no figures**), demo and staged quotation request |
| **Institutional** | `/about`, `/about-tmu`, `/about-anp`, `/professional-network`, contact, legal, branded 404 |
| **Motion** | 12 rules, 8 tokens, **zero new dependencies** |
| **Docs** | 19 files, 12 acceptance criteria, 34 implementation gates |

## 4. Motion and interaction

**Thesis: motion explains change, never decorates.**

| Technique | Decision |
|---|---|
| CSS transitions + IntersectionObserver reveals + selective keyframes | **Adopt** |
| Sticky workflow story (one per site) | **Adopt**, disabled under reduced motion |
| Framer Motion / Motion One | **Deferred** — optional, needs approval and measured justification |
| GSAP | **Rejected** — no timeline complexity exists |
| Lottie | **Rejected** — runtime cost for decoration |
| Video, scroll-jacking, cursor effects, parallax layers | **Rejected** |

Hero sequence total: **900 ms, once per session**. That is the ceiling. `prefers-reduced-motion` is treated as
a **real mode**, not a courtesy: no entrance, no sticky, no parallax.

**Product showcase is classified, not embellished.** Four tab panels reuse the **existing** `ProductPreview`
components (class C — real capability, illustrative data, labelled as such). **Class F (future concept) is
barred from the site entirely.**

## 5. Technical position

- **Extend, do not migrate.** The hand-written route switch plus the `content.ts` inventory is sufficient for
  26 static, pre-rendered routes. No router library.
- **Preserve the public/app split in `main.tsx`.** Public visitors must never mount `AuthProvider`, and no
  public page may import the auth, API or authenticated component trees.
- **Preserve fail-closed indexing.** Both environment flags still required. Preview stays `noindex`.
- **`/` stays redirected to the app; `/home` stays the public homepage.** SSO entry is untouched.
- **Zero new runtime dependencies.** Dev-only: `axe-core` and Lighthouse CI (test time only, no shipped bytes).

## 6. Performance and accessibility targets

| Measure | Target |
|---|---|
| Homepage weight (mobile 4G) | **≤ 950 KB** |
| Interior page weight | ≤ 700 KB |
| LCP / INP / CLS | **≤ 2.0 s / ≤ 150 ms / ≤ 0.05** |
| Third-party requests | **0** |
| Raster images above the fold | **0** |
| Accessibility | **WCAG 2.2 AA**, axe 0 violations, keyboard-complete, 200% zoom clean |

Architecture choice makes these achievable: pre-rendered HTML, a separate public bundle, inline SVG product
visuals instead of screenshots, and no third-party scripts. **The main risk to these budgets is photography** —
a photo-led hero would add hundreds of kilobytes to the element that decides LCP, which is why the hero is
type-led by design.

## 7. Roadmap

Seven stages, each independently reviewable:

1. **Design system & shared components** — tokens, primitives, focus system
2. **Homepage** — all 14 sections *(blocked by D3, D5)*
3. **Platform pages + showcase reuse**
4. **Managed services** *(blocked by D7)*
5. **Enterprise & institutional**
6. **Pricing, demo, quotation** *(blocked by D6, and a destination decision)*
7. **Motion, a11y, performance, SEO hardening**

Stages 3 and 4 are independent after Stage 2. No stage ships all pages at once.

## 8. Honesty posture — the part that is not negotiable

Every competitor builds trust from **unsupported logo volume and compliance badges**. Smartcat puts GDPR,
ISO 27001 and SOC II badges above its headline; four competitors show customer logos with case-study quotes
and percentages.

VeritasCAT cannot do any of that. It holds no evidenced certifications, has no logo permissions, and has no
internal quality benchmark to cite. So the design **substitutes**:

| Instead of | The site does |
|---|---|
| Logo wall | "What we do and what we do not claim" section on the homepage |
| Testimonials | Product evidence — real screens, labelled illustrative data |
| Badges | Per-page **limits** sections describing what is not offered or not yet operational |
| Percentages | Process description: revision by someone other than the translator, QA at defined stages |
| Pricing claims | `/pricing` publishes the **architecture** with no figures |

**This is a design decision, not a compliance patch.** An enterprise buyer reading "here is exactly what this
platform does, and here is what it does not do yet" is more persuaded than by a fifth logo carousel.

Two facts remain explicitly **gated**: the **"2,000+" professional network figure** (owner-supplied,
unconfirmed — the section is designed to work with or without it) and **any price** (no route publishes one).

## 9. What this phase does not do

No code. No website change. No deploy, DNS or hosting change. No indexing enabled. No registrations,
subscriptions, payments or quotation submissions activated. No live ANP/TMU operations. No new external
service. **No merge without explicit owner authorization.**

## 10. Decisions needed to proceed

| ID | Decision | Blocks |
|---|---|---|
| **D3** | Approve the host-level 301 redirect map | Stage 2 |
| **D5** | Confirm which of the 24 routes are launch-ready | Stage 2 |
| **D6** | Decide whether `/pricing` publishes architecture without figures | Stage 6 |
| **D7** | Confirm the professional-network figure, or approve shipping without it | Stages 4, 6 |
| D1 | Approve zero new runtime dependencies | Stage 1 |
| D2 | Approve `axe-core` + Lighthouse CI as dev-only | Stage 1 |
| D4 | Confirm `/home` remains the public homepage | Stage 2 |
| D8 | Any third-party service — currently prohibited | none yet |

## 11. Bottom line

The website does not need to look like RWS. It needs to look like **a company that builds language
infrastructure and knows it** — and to say, on the first screen and on every page after it, that VeritasCAT
sells both a platform and the professionals who use it.

The engineering base is already there. What is missing is a vocabulary of type, space, rule and restraint —
and the discipline to keep motion subordinate to it. That is what files `04` through `17` specify.
