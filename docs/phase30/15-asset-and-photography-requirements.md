# 15 — Asset & Photography Requirements

**Date:** 2026-12-03.

## 1. Governing principles

1. **We have no rights to any competitor imagery and will not acquire any.** No competitor screenshot,
   logo, illustration or photograph appears anywhere in this design.
2. **We do not own stock photography yet, and we do not invent company imagery.** No fake office, no fake
   team, no fake "our people in Berlin". A stock photo of a generic office implies a facility the company may
   not have.
3. **Type and structure carry the design.** `03` concluded that the most restrained competitor (DeepL) reads
   as the most premium; VeritasCAT's identity is typography, space, and product evidence — not photography.
4. **Every visual must be producible.** An asset that cannot be produced without inventing something is
   specified as *not required* rather than aspirational.

## 2. Current assets (verified inventory)

| Asset | Location | Use |
|---|---|---|
| Nav logo | `frontend/public/brand/logo-nav.*` | Header |
| Transparent logo | `frontend/public/brand/logo-transparent.*` | Dark bands, footer |
| Icon 32 / 180 / 192 / 512 | `frontend/public/brand/icon-*` | Favicon, touch icon, manifest |
| OG image | `frontend/public/og/veritascat-og.png` | Social cards |
| Product previews | `ProductPreview.tsx` (inline SVG/HTML, 4 components) | Showcase, platform pages |

**Gap that matters:** the OG image is a single PNG. Phase 30 needs per-route OG images (or one templated
image) — otherwise every shared link shows the same card. Recommended: **one templated OG generator**
(route title + section over the brand ground) producing static PNGs at build time. No runtime service, no
external API.

**Also check:** icon `192`/`512` exist but a **maskable** variant and a proper `manifest` may be missing —
required for a credible installable/PWA-adjacent surface and cheap to add.

## 3. Photography direction — when photography is permitted at all

**Permitted uses (all below the fold):**

| Use | Constraint |
|---|---|
| Section background on one band | Abstract, low-detail, dark-tinted; must not compete with text |
| "Ways of working" / client-context section | **Anonymised, non-identifying**: documents, screens, hands, desks — no faces, no logos, no identifiable offices |
| Editorial accent on `/about` | Only if the imagery is genuinely the company's own |

**Not permitted:**

- Stock photos implying VeritasCAT offices, staff, or scale.
- Faces presented as "our team" or "our customers".
- Any image containing a third-party logo, product UI, or trademark.
- AI-generated photorealistic people (implies real staff).
- Hero photography as the LCP element (`13` §4.1).

**Ratio and treatment:** 16:9 for band imagery, 4:3 for editorial. Muted, slightly desaturated, navy-tinted
duotone overlay at 15–25% so photos sit within the palette rather than fighting it. No vignettes, no grain
filters, no light leaks.

## 4. Illustration and diagram strategy

**Diagrams are the primary visual language, not illustration.** They are cheaper, crisper, on-brand, and
they explain the product.

| Diagram | Purpose | Format | Where |
|---|---|---|---|
| Translation/revision workflow | Shows the real staged process and why revision is separate | SVG | `/home` §5, `/services/translation` |
| Platform architecture | CAT core → TM → terminology → QA → workflow | SVG | `/platform` |
| Professional-network model | How the network is structured (roles, not headcount) | SVG | `/professional-network` |
| Services process | Inquiry → scoping → assignment → revision → QA → delivery | SVG | `/services` |
| Integration map | Categories, not invented connector counts | SVG | `/platform/integrations` |
| Segment/QA detail | Cropped detail of the real product preview | HTML/SVG | Showcase mobile |
| Enterprise engagement shape | How integrated engagements are structured | SVG | `/enterprise` |

**Illustration rules:** 1.5–2px strokes, `--vc-border-strong` or navy at 40–60% opacity, accent in
`--vc-cyan` **only for emphasis on 1–2 elements**, no gradients in illustrations, no isometric complexity, no
character illustration. Labels are real HTML text where possible (searchable, translatable, accessible) —
**not paths converted to text**.

**Rejected:** abstract 3D shapes, floating glass panels, gradient mesh backgrounds, "AI brain" imagery, and
the current-generation stock illustration style.

## 5. Screenshot and product-image policy

| Rule | Detail |
|---|---|
| Source of truth | **Live components (`ProductPreview`), not screenshots** (`09` §2) |
| Data shown | Synthetic, clearly labelled as illustrative — the existing pattern must be preserved |
| Never screenshot | Anything from an authenticated session, real customer data, or an environment with real content |
| If a raster mockup is unavoidable | Retina 2×, AVIF+WebP, ≤120KB, explicit dimensions, `alt` describing the *content* of the mock |

## 6. Iconography

- **Inline SVG only.** One icon set, 20–24px grid, 1.5px stroke, `currentColor`, `aria-hidden` when
  decorative.
- Total icon count for the whole site: **≤ 24**. If a 25th is needed, it is probably a diagram, not an icon.
- No icon-only buttons in the public site except the mobile menu trigger and the accordion chevron — both with
  accessible names.

## 7. Asset production checklist (per asset)

| Field | Required |
|---|---|
| Path | `frontend/public/<section>/<name>.<ext>` |
| Dimensions | Exact pixel dimensions, and responsive variants if >640px wide |
| Format | AVIF + WebP (+ SVG where vector) |
| Weight | Within the per-asset budget in `13` §2 |
| Alt text | Written, or explicit `alt=""` with a documented reason |
| Source/rights | **Origin and licence recorded** — required for any photograph |
| Synthetic flag | Required if the asset depicts product data |

**Any asset without a recorded origin/rights line does not ship.** This is the operational form of "no
invented imagery".

## 8. What we explicitly are not commissioning in Phase 30

| Not doing | Why |
|---|---|
| Photography shoot | No photos exist; commissioning implies facilities/people we cannot verify |
| Custom illustration set | Diagrams cover the need |
| 3D renders / motion graphics | Violates `08`; costly; decorative |
| Video (product or brand) | Rejected in `08` §7; bandwidth and a11y cost |
| Stock library subscription | Temptation to imply scale; no budget approval |
| AI-generated brand imagery | Risk of fabricated people/places; prohibited (§3) |

## 9. Open items

| Item | Owner decision | Blocking |
|---|---|---|
| Per-route OG image generation at build time | **Yes** — touches build script | Stage 2 |
| Maskable icon + manifest completeness | No (technical hygiene) | Stage 1 |
| Any photography at all, and its source/rights | **Yes** — rights and representation risk | None (design works without it) |
| Whether ANP/TMU relationship permits co-branded assets | **Yes** — legal/brand | `/about-tmu`, `/about-anp` |

## 10. Acceptance criteria

1. Every shipped asset has a recorded path, dimensions, format, weight, alt text, and origin/rights.
2. Zero competitor imagery, logos, or screenshots.
3. Zero stock photography implying VeritasCAT offices, staff, or customers.
4. Zero AI-generated photorealistic people.
5. All diagrams are SVG with HTML labels; accent used on ≤2 elements each.
6. Product visuals come from existing `ProductPreview` components, labelled illustrative.
7. No raster image above the fold; no image is the LCP element.
8. OG image strategy decided and per-route cards produced at build time.
