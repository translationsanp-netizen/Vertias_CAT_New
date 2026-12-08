# Phase 36.3.1 — Premium Enterprise Homepage

Owner rejected 36.3 as the final visual result: too restrained, text-heavy, static,
documentation-like. This phase rebuilds `/home` as a motion-rich premium enterprise
language-technology page, benchmarked in craft against RWS / Smartcat / Phrase, with a
hard constraint the benchmark sites do not have: **no fabricated proof layer**.

- Branch: `arena/4edcb439-vertias-cat-new`
- Base: `7098fbf`
- Scope: public homepage + original assets it needs; header language/pricing parity
- **Not merged. Not deployed to production. Phase 36.4 not started.**

---

## 1. What the owner saw, and what changed

The 36.3 page was structurally complete (13 sections, all required information
present) but read as an internal documentation page. The cause was not the content — it
was that almost every section arrived as an eyebrow, a heading, and a paragraph in the
same rhythm, with the product sitting in small static frames.

36.3.1 keeps the information architecture and replaces the *form* of every section:

| 36.3 failure | 36.3.1 response |
|---|---|
| Hero was text with a small panel | Full-bleed navy stage: 96 px display type, a deterministic SVG language lattice behind it, the workspace panel as a lit object, six-beat choreographed entrance |
| Sections repeated eyebrow → heading → paragraph | Each section gets a composition that matches its content: ledger rows, a product stage with satellites, a five-stage flow ribbon, an evidence sheet, specimen panels |
| Three identical offering cards | Three deliberately unlike compositions (see §3) |
| Motion was one reveal primitive | Three motion tiers plus a hero sequence, all IntersectionObserver-driven (see §4) |
| Synthetic surfaces labelled once | Four labelled synthetic surfaces, each carrying the shared sentence |
| Product shown, not explained | Capabilities are visual demos; workflow is a path; quality is a record |

---

## 2. Section inventory (13 sections, all 15 required items)

| # | Required | Rendered |
|---|---|---|
| 1 | Premium navigation | Header: Platform, Solutions, Professional Services, Industries, Resources, About, Sign in, Explore platform, Pricing, EN marker. Mobile menu carries the same plus Pricing/EN. |
| 2 | Cinematic hero | `.hp-hero` — headline, lattice field, workspace panel, two journey CTAs, three chips |
| 3 | Institutional strip | `.hp-rel` — ANP → TMU → VeritasCAT, a relationship, not a logo wall |
| 4 | Three offerings | `.hp-offers` — three unlike compositions |
| 5 | Product showcase | `.hp-show` — one coherent synthetic workspace + two satellites + labelled note |
| 6 | Capabilities | `.hp-caps` — 8 implemented capabilities as visual demos |
| 7 | Workflow | `.hp-flow` — Prepare → Translate → Review → QA → Deliver, animated path, readable static |
| 8 | Quality & evidence | `.hp-qual` — evidence-document language, record ≠ certification |
| 9 | Multilingual expertise | `.hp-lang` — EN / Dari / Pashto specimens + mixed-direction isolation |
| 10 | Professional services | `.hp-svc` — 6 services, certified subject to jurisdiction |
| 11 | Industries | `.hp-ind` — 8 industries, no customer claims |
| 12 | Institutional identity | `.hp-found` — network figure explicitly not users/verified linguists/capacity |
| 13 | Resources | `.hp-res` — links to real routes only, no invented articles |
| 14 | Closing CTA | `.hp-close` — no form, no payment, no registration |
| 15 | Footer | Premium enterprise footer |

---

## 3. The three offerings are genuinely different

The owner's brief bans repeated three-card grids. Enforced structurally, not by taste:

1. **Software platform** — a wide ledger row with an index numeral, a rule, and a
   product fragment bleeding from the row's inline end.
2. **Professional services** — an inverted (navy) panel with a stacked service list.
3. **Integrated enterprise** — a warm-paper panel with a connective diagram.

A test asserts the three rows do not share a composition class.

---

## 4. Motion (three tiers)

| Tier | Primitive | Where | Cost |
|---|---|---|---|
| Signature | `vc-net-draw` / `vc-net-node` / `vc-net-packet` | Hero lattice | SVG stroke/opacity, one packet loop |
| Hero choreography | `vc-seq-rise`, six `data-seq` beats, `data-vc-settled` at 2600 ms | Hero | CSS only, staggered via `--vc-seq-i` |
| Storytelling | `vc-rise` (+110 ms stagger), `vc-sweep`, `vc-meet-left/right`, `vc-settle` | Body sections | Transform/opacity |
| Micro | `vc-ambient-breathe`, `vc-ambient-drift`, ambient level dimming on focus | Glows, dark bands | `--vc-ambient-level` 1 → 0.45 |
| Micro | Chip/link/button hover | Throughout | Transition only |

Mechanism (unchanged from 36.2, extended not replaced):

- CSS animates **only** `[data-vc-armed]`. Nothing is hidden without JS.
- Two IntersectionObservers: a lead observer arms at `+25%` viewport bottom margin,
  a second reveals at `threshold 0.15`, `rootMargin 0px 0px -8%`.
- Elements above 92 % viewport height at load are never armed — they are already being
  read. **Fixed this phase:** the check now also skips elements whose rect has zero
  height, so an environment without layout (test runner, pre-layout paint) cannot
  silently exclude the whole page from the reveal system.
- One-shot: observers unobserve after firing. No re-animation on scroll-back.
- `prefers-reduced-motion: reduce` → all animations off, all content at rest (verified:
  0 running animations, 0 hidden content elements at 1440 and 390).

No scroll listeners. No scroll-jacking. No canvas/WebGL.

---

## 5. Accuracy fixes found during verification

These are correctness defects, not polish:

1. **Screen-reader language error (real).** The specimen bar tagged the *English* word
   "Dari" as `lang="fa"` / "Pashto" as `lang="ps"`, which makes a screen reader pronounce
   English text with Dari phonetics. Only the specimen body is in the language; the label
   is English chrome. Removed the attribute from the label.
2. **Synthetic labelling gap.** The rebuilt page had one labelled synthetic surface for
   five illustrative ones. Now four (`hero panel`, `capabilities`, `workflow`, `showcase`),
   each carrying `SYNTHETIC_NOTE`.
3. **The showcase note was unreadable.** The shared `.vc-synthetic-note` paints a white
   footnote strip, correct inside a light product frame but wrong directly on the navy
   band — it produced navy-on-white at 183,203,217 on white. It now takes the on-dark
   footnote treatment (label + small text, no panel). Caught by axe, fixed at the cause.
4. **Pricing carried an external-link arrow** (`↗`) while pointing at the internal route
   `/pricing`. Removed.
5. **Mobile had no route to `/pricing`.** The header hides Pricing below 1080 px and the
   mobile menu never had it. Added parity links to the mobile menu.
6. **RTL overflow of ~10,000 px (real bidi bug).** The shared skip link parks itself at
   `left: -9999px`. In a right-to-left document that is outside the scroll origin, so it
   manufactured 9,999 px of horizontal scroll. Replaced with direction-neutral clipping
   (`clip-path: inset(50%)`), which reveals on focus without moving. RTL scroll width went
   from 11,439 px to 1,440 px.

Items 4–6 touch shared chrome. They are documented corrections in
`site.template.css` and named in the stylesheet-hygiene allow-list.

---

## 6. Language selector — what was built and why

The required navigation includes a language selector. The public site is served in
English only; there is no i18n layer in `frontend/src`. A dropdown with one real option
would be a decorative control that looks interactive and does nothing — explicitly banned.

Built instead: a truthful **EN marker** in the header that is a link (44 px target) to the
languages section that genuinely exists (`/home#language`), with the same marker in the
mobile menu. This is recorded as a deliberate deviation, not an omission.

---

## 7. Verification results

All numbers from a local production build served on `:4191`, Chromium via
`playwright-core`. Every harness bypasses cache; the axe run uses
`reducedMotion: "reduce"` because sampling during a fade produces false contrast failures.

| Gate | Result |
|---|---|
| `npx tsc --noEmit` | 0 errors (re-verified after dependency reinstall) |
| Full vitest | **471 passed, 3 skipped** (474) — 36 files pass, 1 skipped |
| Production build | PASS — 37 pages prerendered, indexing DISABLED |
| axe (reduced motion, no cache) | **0 violations** at 1440, 390, 768 |
| axe with mobile menu open | 0 violations |
| Horizontal overflow | 0 at 375 / 390 / 768 / 1024 / 1366 / 1440 / 1920 |
| Console errors | 0 at 1440 / 1024 / 390 |
| Reduced motion | 0 running animations, 0 hidden content elements (1440, 390) |
| RTL document | 0 horizontal overflow at 1440 (`scrollW == clientW == 1440`) |
| No JavaScript | HTTP 200, 18,544 chars, 13 sections, h1 renders |
| Public routes | `/home`, `/login`, `/pricing`, `/platform` all 200 |
| Motion contract | 67 reveal targets; arms progressively, one-shot; hero all 6 beats settled |
| Settled contrast on reported nodes | 8.35:1 – 15.98:1 (see §8) |

CSS bundle 176.26 kB (29.82 kB gzip). Build assets unchanged in size class.

The one `scroll` listener in the `App` bundle is `@tanstack/virtual-core` for the
authenticated `SegmentGrid`; there is no scroll listener in `frontend/src/public`.

### Settled contrast on the nodes axe reports during normal-motion runs

The normal-motion audit still reports `.hp-hero__chip` and `.hp-wb__rail-meta` nodes.
These are sampling artifacts: computed from settled styles they measure 15.55:1 and
8.35:1 respectively. Recorded so the number is not left as an unexplained failure.

---

## 8. Honest comparison with RWS

RWS earns its immediacy from three things: a **customer-proof layer** (a logo wall and a
"trusted by 85 of the world's top 100 brands" claim), **very large display type**, and
**photography**. VeritasCAT has none of the proof layer available — no customers may be
named, no counts invented, no stock imagery used to imply scale. So the page cannot
compete on proof and must not pretend to.

Where this page is genuinely competitive: display-type scale, the quality of the product
illustration, and the motion choreography — the hero lattice and the workspace panel are
original compositions, not templates. Where RWS is ahead: the density of real evidence,
the confidence that comes from named clients, and editorial photography. That gap cannot
be closed by design work; it closes when there are customers who consent to be named.

**What this page does better than the benchmark on principle:** every product surface is
labelled synthetic, no figure is invented, and the institutional relationship (ANP → TMU →
VeritasCAT) is stated as a relationship rather than dressed as a customer roster.

---

## 9. Deployment

| Item | Value |
|---|---|
| Branch | `arena/4edcb439-vertias-cat-new` |
| Commit | `4f30eac2bbe26b5090d346458cd83c72105bb0d7` |
| Base | `7098fbf` |
| Cloudflare Pages check | ✅ Deploy successful (build in progress → success) |
| Preview URL | `https://f50c201b.tmu-cat-staging-frontend.pages.dev` |
| Branch preview URL | `https://arena-4edcb439-vertias-cat-n.tmu-cat-staging-frontend.pages.dev` |
| Merged | **No** |
| Production changed | **No** |

**The hosted preview was not opened and was not visually verified.** Both URLs were
requested from this sandbox and returned HTTP 000 (connection blocked — the sandbox can
reach only an allowlist of hosts). No screenshot, axe run, or browser result in this
document comes from the hosted deployment; every one is from a local production build of
the same commit. Treat the hosted rendering as unverified until someone opens it.

Vercel is connected to the repository and posts preview feedback check runs. It was not
used as a dependency and no Vercel configuration was added.

## 10. Known limitations

- **No hosted visual verification.** See §9. All visual review is of a local production
  build of `4f30eac`.
- axe is a screening tool, not WCAG conformance. **No screen-reader testing was performed**
  (NVDA/JAWS/VoiceOver). No formal WCAG audit.
- The public site is English-only; the page is not translated. The EN marker reflects that.
- No RWS screenshot or VeritasCAT mockup was ever supplied; the benchmark comparison in §8
  is from RWS's public site structure, fetched as text, not from imagery.
- `rgb()` values introduced by `consolidate-css.py` pass through untokenised; they are
  palette-derived and documented as such, not as free hex literals.
- Hero first-paint: the sequence settles at 2600 ms. First-viewport screenshots before
  ~3200 ms are invalid and were not used.

---

## 11. Screens

`docs/phase36/screens/36.3.1-final/`

- `fv-1440.png`, `fv-1024.png`, `fv-390.png` — first viewport
- `full-1440.png`, `full-1024.png`, `full-390.png` — full page
