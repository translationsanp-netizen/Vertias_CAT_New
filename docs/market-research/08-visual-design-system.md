# 08 — Visual design system

The brief asks whether the existing palette should stay. This document answers that first, with measurements, then
specifies the system the new positioning needs.

---

## 1. What the competitors look like (observed, 2026-10-27)

| Platform | Dominant treatment | Hero composition | Imagery |
|---|---|---|---|
| Trados / RWS | Light, blue-grey | Split: copy left, illustration right | Product illustrations, not screenshots |
| Smartcat | Light, bright, heavy colour | Centred, compliance badges above H1 | Large product hero image + interactive demo embeds |
| XTM | Light with violet accent | Centred, logo wall immediately below | Animated GIF of the platform |
| Phrase | Light, warm neutral | Centred, logo carousel | Tabbed pillar carousel with abstract shapes |
| memoQ | Light, near-white | Copy left, product screenshot right | Real UI screenshots |
| Smartling | Light, purple | Centred | Product screenshots in desktop + mobile pairs |
| Crowdin | Light, astro/illustrated | Centred | Real UI screenshots, light/dark pairs |
| Lokalise | Light, vivid | Centred, hard metrics | WebP product imagery + orbit diagram |
| TransPerfect | Light, editorial | Centred, brand-led | Photography (people, industries) |
| Matecat | Light, utilitarian | **The product itself** | None — the tool is the hero |
| Wordfast | Dated, light | Carousel | Legacy icons |
| Across | Light, corporate German | Copy left | Product renders, no stock people |

**Observed pattern**: all twelve are light-surfaced. Seven use a bright or saturated accent (Smartcat, XTM violet,
Smartling purple, Lokalise, Crowdin, TransPerfect, Matecat); the remaining five are neutral corporate blue-grey. **Not one
uses a dark, institutional surface.** The dark-navy treatment is a genuine visual outlier in this market — the closest
anything comes is Across, which is still a light corporate page.

---

## 2. Palette verdict: **keep, with one refinement**

The brief's proposed palette — deep navy `#183852`, cyan `#06BEEF`, white and accessible neutrals — should be
**retained**. Reasoning, in order of strength:

1. **It is differentiated.** Against eleven light competitors (`§1`), a dark navy system reads as institutional and
   document-like rather than promotional. This is a free, defensible brand position that happens to match the
   positioning in `05`.
2. **It already passes accessibility measurement** — every one of the 14 text/background pairs in the live token set
   meets WCAG AA for normal text, and all but one exceed 5:1 (measured 2026-10-27, see `§3`). A redesign would
   reopen contrast work that Phase 27 closed.
3. **Cyan on navy is a specific, ownable combination** (5.57:1 on `--vc-navy`) that reads as technical rather than
   marketing — appropriate for an evidence-led brand.
4. **It matches the audience.** An institutional buyer trusts restraint; the palette already signals "software that
   will not embarrass us in a procurement review".

**The one refinement recommended**: the palette currently has **no accent reserved for "verified"**. The
differentiation is verification, so the system needs a semantic colour that means *verified* and is used consistently
and only for that. Proposed: a restrained **verdigris/teal `#0f7a6b`** for verified states on light surfaces, and its
lighter companion **`#4fd1bd`** on navy (contrast to be verified before shipping). Rationale: green in this market is
universally "success" and would read as a generic status chip; verdigris reads as an *imprint* or *seal*, which is the
correct metaphor for a signed artefact.

> **Do not ship the verdigris pair without measuring it.** The values above are a proposal, not a verified token;
> every pair must clear 4.5:1 for text and 3:1 for UI before use. Phase 27's contrast test
> (`frontend/src/test/phase27_launch_readiness.test.tsx`) is the gate that should enforce this.

---

## 3. Measured contrast of the current tokens (verified 2026-10-27)

| Pair | Ratio | AA text (4.5) | AA large/UI (3.0) |
|---|---|---|---|
| `--vc-text` #10293d on white | **14.93** | pass | pass |
| `--vc-text-secondary` #4a6176 on white | **6.44** | pass | pass |
| `--vc-text-muted` #596e83 on white | **5.27** | pass | pass |
| `--vc-text-muted` on `--vc-surface-subtle` #f5f8fa | **4.94** | pass | pass |
| `--vc-text-muted` on `--vc-surface-tint` #eef4f8 | **4.75** | pass | pass |
| `--vc-cyan-deep` #02719a on white | **5.48** | pass | pass |
| `--vc-cyan-deep` on surface-subtle | **5.14** | pass | pass |
| `--vc-text-on-dark` #f2f7fa on `--vc-navy` #183852 | **11.27** | pass | pass |
| `--vc-text-on-dark-secondary` #b7cbd9 on navy | **7.27** | pass | pass |
| `--vc-cyan` #06beef on navy | **5.57** | pass | pass |
| `--vc-cyan` on `--vc-navy-deep` #10293d | **6.84** | pass | pass |
| `--vc-cyan` on `--vc-navy-ink` #0c1f2e | **7.69** | pass | pass |
| `--vc-text-on-dark` on navy-deep | **13.83** | pass | pass |
| white on `--vc-cyan-deep` (button) | **5.48** | pass | pass |

**Conclusion: the palette is not merely acceptable, it is better measured than most of the competitor set is likely to
be.** Keep it. Guard it with tests.

---

## 4. Typography

| Role | Recommendation | Reasoning |
|---|---|---|
| **Headings** | A grotesque with tight apertures and a slightly condensed feel — e.g. Inter Display / Söhne / Suisse Int'l class | Institutional but modern; avoids the geometric-startup look (no Poppins/Circular) |
| **Body** | The same family at text optical size | One family, two optical sizes is the current institutional default and halves the loading budget |
| **Mono** | A true monospace for artefacts — keys, digests, κ values, versions, verification output | **This is a design decision with strategic content**: the differentiation is technical evidence, and monospace *looks* like evidence |
| **Scale** | 1.250 (major third), base 17px, line-height 1.55 body / 1.15 display | 17px because the copy is dense; 16px at this density is tiring |
| **Weights** | 400 body, 500 UI, 600 headings only. **No 700+** | Heavy weights read as startup shouting |
| **Measure** | 66–72 characters | Long copy must remain readable at document density |

**The mono-for-evidence rule** is the single most important typographic decision: any artefact identifier (attestation
ID, framework digest, κ value, key fingerprint) is set in mono and never in body text. It makes the page look like it
was made by engineers, which — for this positioning — it should.

---

## 5. Spacing and layout

| Token | Value | Use |
|---|---|---|
| Base unit | 4px | All spacing is a multiple |
| Section rhythm | 96px desktop / 64px tablet / 48px mobile vertical | Generous, document-like |
| Grid | 12 columns, 1200px max content, 1440px full-bleed | Standard |
| Gutter | 24px | — |
| Density rule | **Tables and specification lists may go to 12px UI text** (with ≥4.5:1); prose may not | Institutional sites need dense tables; this makes them legitimate rather than sloppy |

**Layout principle: "specification sheet, not landing page."** Where a competitor uses a card grid of three icons,
VeritasCAT should prefer a two-column definition list or a table. Cards signal "marketing"; tables signal "spec".

---

## 6. Navigation and mega-menu behaviour

- **Five top-level items + one CTA** (`06` §2). Two mega-menus (Platform, Solutions), two plain links (Evidence,
  About).
- **Mega-menu structure**: single column of items with a one-line description each — not a multi-column billboard.
  The Phrase pillar pattern, reduced.
- **Every menu item links to a real page.** No "coming soon" items, no disabled states.
- **Keyboard contract** (already implemented in Phase 27 and must be preserved): `Enter`/`Space` opens, `Escape`
  closes, `aria-expanded` tracks state, focus returns to the trigger, panel is reachable by `Tab`.
- **The Evidence item is a deliberate curiosity device**: it is the only nav item in the entire competitive set that
  offers the vendor's own limitations. It should look slightly different — set in mono, or with a small square
  glyph — so it is noticed.

---

## 7. Hero composition

**Rules** (derived from what works and what VeritasCAT can honestly afford):

1. **Left-aligned type block, 55% width; right 45% is one real artefact capture.** No centred hero (centred heroes
   with no strong image read as empty at this palette).
2. **No stock photography of people.** Every competitor with people-photography (TransPerfect) is selling services.
   VeritasCAT sells software.
3. **No abstract 3D, no gradient mesh, no floating glass cards.** These are the visual grammar of the AI-startup
   category VeritasCAT is positioning away from.
4. **The artefact capture must be real.** A signed attestation, a calibration report, a QA-gate block. Synthetic data
   is acceptable **only** if labelled; fabricated UI is not.
5. **One primary CTA, one secondary.** No third.
6. **The evidence-chain strip sits immediately below** (`07` S2) so credibility arrives with the value proposition.

---

## 8. Product screenshot presentation

| Rule | Detail |
|---|---|
| Real UI only | Captured from the running application, not redesigned for marketing |
| Synthetic data, labelled | Use a consistent fictional organisation; add a small caption "illustrative data" |
| Frameless on navy | Screenshots on `--vc-navy` sit without device frames — they read as documents |
| One screen, one claim | Each screenshot proves exactly one thing; annotate with a single callout, not five |
| Desktop + mobile pairs | Where the claim is responsive, show both (Smartling's pattern) |
| Never crop the chrome that proves it | If the claim is "the QA gate blocks export", show the block |

---

## 9. Component patterns

| Component | Specification | Anti-pattern to avoid |
|---|---|---|
| **Feature card** | Title + one sentence + one link. No icon-only cards. | Three-column icon grid with 4-word labels |
| **Architecture diagram** | Orthogonal lines, mono labels, navy on light; the evidence chain is the canonical diagram | Rounded isometric "cloud" diagrams |
| **Comparison table** | Real `<table>`, sticky header, AA contrast, no colour-only encoding | Checkmark/cross matrices with competitor names |
| **CTA button** | Primary: `--vc-cyan-deep` fill, white text, 5.48:1. Secondary: 2px outline. Both ≥44px tall | Gradient buttons, pill-shaped "Get started" |
| **Verified badge** | Verdigris seal + mono artefact id | Generic green checkmark |
| **Footer** | Four columns, plus the status line | Newsletter capture, social wall |
| **Callout / limit note** | Left border 3px `--vc-border-strong`, no fill, body size | Warning-yellow alert boxes for non-warnings |

---

## 10. Responsive behaviour

- **Breakpoints**: 1440 / 1200 / 900 / 600. Test at 390, 768, 1440 (the Phase 27 matrix).
- **Hero**: type block stacks above the artefact; the artefact may crop but must not shrink below legibility — crop
  and let the reader click to open.
- **Tables**: horizontal scroll with a visible affordance, never a card-transform that destroys column meaning.
  (Specification tables are the point; converting them to stacked cards loses the comparison.)
- **Mega-menu**: becomes a disclosure list at ≤900px; the Phase 27 mobile menu behaviour is preserved.
- **Type**: no fluid `clamp()` on body copy — it makes dense text inconsistent across devices. Step the scale at
  breakpoints instead.

---

## 11. Accessibility requirements

Non-negotiable, and already largely satisfied by Phase 27's work:

| Requirement | Standard |
|---|---|
| Text contrast | ≥4.5:1 normal, ≥3:1 large |
| UI/graphic contrast | ≥3:1 (borders, focus rings, chart lines) |
| Focus visible | Two-tone ring, never `currentColor`-derived (Phase 27 fix) |
| Keyboard | Full menu, dropdown, form and table navigation; no traps |
| Motion | `prefers-reduced-motion` → no transforms/transitions |
| Semantics | One H1, no skipped levels, real landmarks, tables with `<th scope>` |
| Images | Meaningful `alt`; decorative `alt=""`; no text baked into images |
| Labels | Every control has an accessible name |
| Zoom | Usable at 200% without loss of function |

**Enforcement**: extend the existing Phase 27 audit (42 route×breakpoint combinations, 155 contrast pairs, 0 failures)
to the new pages before any of them ships. The measurement harness already exists; do not build a second one.

---

## 12. What must change in the current site, visually

| Element | Change | Why |
|---|---|---|
| Palette | **No change** | Measured and differentiated (`§2`, `§3`) |
| Add verified-state colour | **New token pair** (verdígrís) | The differentiator needs a visual language |
| Card-heavy sections | **Convert to specification lists/tables** | Density signals seriousness; cards signal marketing |
| Icon decoration | **Reduce** | Icons on every heading are the most common AI-startup tell |
| Screenshot treatment | **Frameless on navy, annotated with one callout** | Reads as document rather than device mockup |
| Hero | **Typographic, left-aligned, one real artefact** | No image available that can carry the claim honestly |
| Type family | **Keep, if it is a grotesque; otherwise move to Inter-class** | Verify current family before changing — a font swap reopens the whole contrast and metrics suite |

**Confidence**: high on keeping the palette (measured), high on type/density principles. Medium on the verdigris token
— it is a proposal pending measurement, and the correct behaviour if it fails contrast is to choose a different
semantic colour, not to lower the standard.
