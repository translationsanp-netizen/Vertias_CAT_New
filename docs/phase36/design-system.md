# Phase 36.1 — Design System Proposal

A proposal for 36.2, not an implementation. Targets are chosen so that 36.2 is a **consolidation**
of five accretive stylesheets into one system, not a sixth layer.

---

## 1. The problem this must solve

Measured on the current build:

- 5 stylesheets · 636 selectors · **103 selectors defined in more than one file** (`.vc-grid--3` three times)
- 29 tokens defined, all used — but **62 hard-coded hex values** bypass them, `#02719a` alone 41 times
- 1 keyframe, 11 transitions, no motion layer
- 0 `@font-face` rules

So the deliverable for 36.2 is: **one token source, one type scale, one spacing scale, one radius
scale, one elevation scale, one motion scale** — and deletion of the per-phase overrides that
currently fight each other.

---

## 2. Colour

Cyan `#06BEEF` is a *fill and dark-ground accent*. It is **2.18:1 on white** and therefore illegal as
text on light backgrounds. This is the single most common way this brand will be broken.

| Token | Value | Use | Contrast note |
|---|---|---|---|
| `--vc-navy-900` | `#08161f` | Darkest band (hero, footer) | — |
| `--vc-navy-800` | `#0b2130` | Alternate dark band | — |
| `--vc-navy-700` | `#183852` | **Brand anchor**, panels | white on it = 12.16:1 |
| `--vc-ink-900` | `#0f2027` | Headings on light | 15.21:1 on `#f6f4ef` |
| `--vc-ink-700` | `#4b5f6a` | Body on light | 6.08:1 |
| `--vc-ink-600` | `#566a75` | **Subtle text on light (minimum)** | 5.14:1 |
| `--vc-accent` | `#06BEEF` | Fill, rule, glow, dark-ground text | 5.57:1 on navy · 7.55:1 on `#0b2130` |
| `--vc-accent-ink` | `#02719a` | **Accent text on light — cyan substitute** | 5.48:1 on white |
| `--vc-paper` | `#f6f4ef` | Warm light band | — |
| `--vc-paper-white` | `#ffffff` | Cards on paper | — |
| `--vc-line-light` | `#dfe2dc` | Rules on light | non-text |
| `--vc-line-dark` | `rgba(255,255,255,.14)` | Rules on dark | non-text |

**Rule:** a colour may not be written as a hex literal in a component. 36.2 adds a CI check
(`grep -rn '#[0-9a-fA-F]\{6\}' src/public --include=*.css | grep -v 'tokens.css'`) that fails the
build if a literal appears. That is how the 62→12 reduction is enforced rather than promised.

---

## 3. Typography

| Role | Family | Notes |
|---|---|---|
| Display | **Sora** (variable, 600) | Tracking −0.045em at hero sizes; −0.02em at section sizes. |
| Editorial accent | **Newsreader** italic (variable, 400) | Only for one phrase per headline. Never body. |
| Body / UI | **Instrument Sans** (variable, 400–650) | 18 px lede, 16 px body, 14.5 px UI. |
| Arabic | **Noto Sans Arabic** via `unicode-range` | Latin pages never download it. |
| Mono | retain current, for code/API snippets only | — |

**Loading:** self-hosted variable woff2, `font-display: swap`, `preload` only the two faces used above
the fold. Measured: **62 KB** for the critical path (Sora 33.7 KB + Instrument Sans 30.1 KB, latin
variable, all weights), **344 KB** for the full set on disk in `docs/phase36/fonts/`. Newsreader
(120 KB) and Arabic (162 KB) are deferred and `unicode-range`-scoped, so neither is on the Latin
critical path. 36.2 should subset further; 62 KB is already inside budget.

**Scale** (fluid, `clamp()`): 76/58/40/30/22/18/16/14.5/13. Nine steps only. The current site's
ad-hoc sizing is a large part of why it reads as a template.

---

## 4. Spacing, radius, elevation

- **Spacing:** 4 px base → 4, 8, 12, 16, 24, 32, 48, 64, 96, 128. Section padding is `96px` desktop /
  `56px` mobile. No arbitrary values.
- **Radius:** 2 px (stamp/label), 3 px (button), 8 px (panel), 10 px (hero card), 999 px (pill).
  Five steps. The current 24 `border-radius` declarations in `public.css` collapse into these.
- **Elevation:** two shadows only — `--vc-shadow-panel` and `--vc-shadow-float`. Light-ground shadows
  are warm-tinted (`rgba(20,38,47,.13)`), dark-ground shadows are black at higher blur. No drop
  shadows on flat cards.
- **Grid:** 12-column, `max-width: 1360px`, 48 px gutter desktop / 28 px tablet / 20 px mobile.
  Asymmetry is expressed by *column spans* (e.g. 7/5), not by magic margins.
- **Breakpoints:** 360, 640, 768, 1080, 1360. Test at 360 and 1440 as the outer bounds.

---

## 5. Components to define once

`SiteHeader` · `SectionHeader` (eyebrow + h2 + lede, replaces the repeated 3-card rhythm) ·
`Button` (primary/secondary/ghost) · `Panel` · `LedgerRow` · `EvidenceDoc` · `Stamp` ·
`Seal` · `ConsoleCluster` · `OfferingFeature` (three *different* layouts, not three cards) ·
`ProcessTrack` · `FoundationBadge` · `CTABand` · `Footer`.

**Anti-pattern to retire:** `.vc-card` used as the default container for everything. In the chosen
direction, cards survive only where they represent a real object (a document, a panel, a record) —
never as generic "three things in a row".

---

## 6. Icons & illustration

- One line-icon family, 1.5 px stroke at 24 px, rounded caps, single colour from the token set.
- Product visuals are **DOM/SVG built from real capability**, not stock imagery, each carrying a
  visible "Illustrative interface" label. This is both an accuracy requirement and a performance win
  (current homepage: 2 images, 36 inline SVGs, 40 KB HTML — that discipline is worth keeping).
- No decorative stock photography of "business people". It is the fastest route back to template.

---

## 7. Accessibility contract (binding on 36.2)

- Target **WCAG 2.2 AA**; conformance to be *evidenced*, never asserted. axe is a screening tool, not
  a certificate.
- All text ≥ 4.5:1; large text ≥ 3:1; `#06BEEF` never used for text on light.
- Visible 2 px focus ring on every interactive element at 2 px offset, never removed.
- Keyboard-operable horizontal tracks, tabs and menus; `Escape` closes overlays.
- Semantic landmarks; one `h1` per route (regression-tested by the existing Phase 35 suite).
- Motion respects `prefers-reduced-motion` (see storyboard).
- Touch targets ≥ 44 px at 360 px width.

---

## 8. Migration order for 36.2 (deliberately boring)

1. Land `tokens.css`; make every existing declaration reference it. No visual change expected —
   verify with screenshot diff.
2. Introduce the type scale and self-hosted fonts. Expect a large visual change; this is the step
   that buys most of the quality.
3. Introduce `components.css`; delete `phase31.css`–`phase34.css` overrides one section at a time,
   diffing each route.
4. Add `motion.css` + the observer helper last, so failures are isolated.
5. Re-run the full Phase 35 suite; it must stay green at every step.

**Sequencing note:** do this *after* direction approval but *before* the homepage rebuild, or the
homepage will be rebuilt twice.
