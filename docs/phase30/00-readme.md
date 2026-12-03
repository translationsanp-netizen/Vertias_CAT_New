# Phase 30 — Premium Public Website Experience, Visual Identity & Interactive Design Strategy

**Repository:** `translationsanp-netizen/Vertias_CAT_New`
**Branch:** `arena/647d5234-vertias-cat-new` (from `main` @ `5bf808e`) · **PR #70** · head `b84931e`
**Date of research and authorship:** 2026-12-03
**Status:** design specification only — **no application code, no website change, no deployment**

---

## 1. What this is

A complete visual, interaction, motion and technical specification for the public VeritasCAT marketing
website: how it should look, how it should move, what it must say, what it must never claim, and how it gets
built in seven reviewable stages.

It exists because the current public site is **structurally sound and visually underdeveloped**: 14
pre-rendered, accessible-by-default routes with a genuine design token layer, and almost no visual language —
3 CSS transitions, 2 animation references, 0 keyframes and no motion system at all.

## 2. What this is not

| Not this | Because |
|---|---|
| A rebrand | The existing palette (`#183852` navy, `#06BEEF` cyan, white, neutrals) is kept; the work is systemic |
| A homepage demo | Every route is specified, not just the first screen |
| A CMS or platform decision | No CMS, analytics, CRM, tracker or third party is introduced |
| A launch | DNS, hosting, indexing and legal/privacy decisions are explicitly out of scope |
| A capability announcement | Nothing is claimed that is not evidenced in the repository or supplied by the owner |
| A competitor imitation | Competitors were read as quality references; no layout, wording, logo or asset is copied |

## 3. Document map

| File | Deliverable | Read it if you want |
|---|---|---|
| `00-readme.md` | **1a.** README | Orientation, index, status |
| `01-executive-summary.md` | **1b.** Executive summary | The whole thing in three pages |
| `02-current-website-architecture-audit.md` | 2 | The verified baseline: 14 routes, 30 tokens, 12 limitations |
| `03-competitor-visual-research.md` | 3 | Eight competitor pages, observation vs inference, what to learn and what not to copy |
| `04-brand-and-visual-design-system.md` | 4 | Tokens, type scale, spacing, radii, shadows, components, the cyan-as-text rule |
| `05-information-architecture-and-sitemap.md` | 5 | 24 marketing routes + 2 legal, nav, footer, redirects |
| `06-homepage-design-specification.md` | 6 | All 14 sections in detail, copy proposals, motion, mobile, a11y |
| `07-page-by-page-specifications.md` | 7 | Every route: purpose, layout, claims discipline, launch status |
| `08-motion-and-animation-system.md` | 8 | Thesis, 12 rules, technique verdicts, timings, reduced-motion mode |
| `09-interactive-product-showcase.md` | 9 | What may be shown, how, and what is barred |
| `10-customer-journey-designs.md` | 10 | Journeys A/B/C, readiness, the honesty boundary |
| `11-responsive-design.md` | 11 | Six breakpoints, ten viewports, per-section mobile compositions |
| `12-accessibility-standards.md` | 12 | WCAG 2.2 AA requirements, the specific risks, the test protocol |
| `13-performance-budgets.md` | 13 | Numeric budgets, CWV targets, the rules that produce them |
| `14-technical-architecture.md` | 14 | Components, routing, dependencies, metadata, owner decisions |
| `15-asset-and-photography-requirements.md` | 15 | Assets, diagrams, iconography, what we are not commissioning |
| `16-phased-roadmap.md` | 16 | Seven stages, dependencies, exit criteria, risks |
| `17-acceptance-criteria.md` | 17 | Twelve brief criteria + 34 implementation gates, all measurable |
| `18-sources-and-limitations.md` | 18 | Sources, access dates, method limits, gated facts, refusals |

> Deliverable 1 (README + executive summary) is split across `00` and `01` for readability. Numbering is
> therefore contiguous `00`–`18`, with `00`/`01` counted as one deliverable.

## 4. The five conclusions that matter

1. **The differentiator is structural, not decorative.** None of the eight competitors present two equally
   prominent commercial paths — platform and human services. VeritasCAT has both genuinely. That is the
   homepage's spine, not a visual effect.
2. **Restraint reads as premium.** The most restrained competitor (DeepL: one tool, minimal colour, no
   badges) presents as the most modern. VeritasCAT's identity is typography, space and product evidence —
   **not** gradients, glass, or motion.
3. **Colour has a hard constraint.** Brand cyan `#06BEEF` is 3.0:1 on white and **must never carry text**.
   `#02719a` (6.2:1) is the text-safe cyan. This rule alone prevents most of the contrast failures a brand
   refresh normally introduces.
4. **Motion must explain change, never decorate.** Zero new dependencies: CSS transitions, one shared
   IntersectionObserver, `prefers-reduced-motion` as a real mode. Hero sequence is 900 ms, once, and that is
   the most animation anywhere on the site.
5. **Trust is the place this site must be braver than competitors.** Every competitor builds trust from
   unsupported logo volume and badges. VeritasCAT cannot — so it substitutes a "what we do and what we do not
   claim" section, per-page limits, and product evidence. **An honest limits section is a conversion asset
   for an enterprise buyer, not an admission.**

## 5. Governance status

| Item | Status |
|---|---|
| Application code changed | **No** |
| Public website changed | **No** |
| Deploy / DNS / hosting | **Not touched** |
| SEO indexing | **Not enabled** — remains fail-closed behind two env flags |
| Registrations / subscriptions / payments / quotation submission | **Not activated** |
| New external services (CMS, analytics, CRM, payment) | **None proposed** |
| Phase 29 branches | **Untouched** — used as attributed strategic inputs (`18` §1.3) |
| Merge | **Awaiting explicit owner authorization** |

## 6. Open owner decisions

Thirteen decisions (D1–D13) are recorded in `14` §8. Four block page work:

| ID | Decision | Blocks |
|---|---|---|
| **D3** | Host-level 301 redirect map (`05` §7) | Stage 2 |
| **D5** | Which of the 24 routes are launch-ready | Stage 2 |
| **D6** | Whether `/pricing` publishes architecture with no figures | Stage 6 |
| **D7** | Confirmation of the owner-supplied "2,000+" figure | Stages 4, 6 |

## 7. How to review this

A reviewer with limited time should read, in order: `01` (three pages), then `04` §1 (the token table),
`05` §2 (the route table), `06` §1 (the 14-section map), `08` §1 (the motion thesis) and `17` Part A (are the
twelve criteria met).

A reviewer checking for overreach should read `17` Part C ("what done does not mean") and `18` §4
("claims the documentation deliberately refuses to make"). Those two sections are the contract.
