# 04 — Brand and Visual Design System

**Version:** 1.0 (specification) · **Date:** 2026-12-03 · **Not implemented**

This extends the existing token layer in `frontend/src/public/public.css` (30 properties) rather than
replacing it. Existing token **names are preserved** so the 71 UI tests and all current CSS keep working.

## 1. Brand foundation — retained, with measured contrast verified

| Token | Value | Role | Contrast check |
|---|---|---|---|
| `--vc-navy` | `#183852` | Primary brand, dark surfaces | — |
| `--vc-navy-deep` | `#10293d` | Darker surface, text on light | 13.9:1 on white ✓ AAA |
| `--vc-navy-ink` | `#0c1f2e` | Deepest ink | 16.8:1 on white ✓ AAA |
| `--vc-cyan` | `#06beef` | Accent, interactive highlight | **3.0:1 on white — NOT text-safe** |
| `--vc-cyan-deep` | `#02719a` | Accessible accent for text/links | 6.2:1 on white ✓ AA |
| `--vc-white` | `#ffffff` | — | — |

**The critical rule, stated as a hard constraint:** `--vc-cyan` is a **graphic accent only**. It may be
used for rules, dots, focus-adjacent decoration, and icon fills on dark. It **must never** be used for body
text, link text, or a button label on white. Text-safe cyan is `--vc-cyan-deep`. On navy, cyan text is
7.6:1 and passes.

## 2. Extended neutral ramp

The existing six neutrals are extended to a full 12-step ramp so surfaces, borders and text have
consistent options instead of ad-hoc hex values.

| Token | Hex | Use |
|---|---|---|
| `--vc-neutral-0` | `#ffffff` | Card surface |
| `--vc-neutral-25` | `#fbfcfd` | Page background, subtle |
| `--vc-neutral-50` | `#f5f8fa` | Section background (`= --vc-surface-subtle`) |
| `--vc-neutral-100` | `#eef4f8` | Tinted band (`= --vc-surface-tint`) |
| `--vc-neutral-200` | `#e2eaf1` | Divider |
| `--vc-neutral-300` | `#d8e2ea` | Border (`= --vc-border`) |
| `--vc-neutral-400` | `#b9c9d6` | Border strong (`= --vc-border-strong`) |
| `--vc-neutral-500` | `#8fa4b6` | Disabled text |
| `--vc-neutral-600` | `#596e83` | Muted text (`= --vc-text-muted`) |
| `--vc-neutral-700` | `#4a6176` | Secondary text (`= --vc-text-secondary`) |
| `--vc-neutral-800` | `#10293d` | Primary text (`= --vc-text`) |
| `--vc-neutral-900` | `#0c1f2e` | Maximum emphasis |

### Semantic tokens (new layer, sits above the ramp)

```
--vc-bg-page          = neutral-25
--vc-bg-surface       = neutral-0
--vc-bg-band          = neutral-50
--vc-bg-band-tint     = neutral-100
--vc-bg-inverse       = navy-deep
--vc-fg-primary       = neutral-800
--vc-fg-secondary     = neutral-700
--vc-fg-muted         = neutral-600
--vc-fg-inverse       = #f2f7fa
--vc-fg-inverse-muted = #b7cbd9
--vc-border-default   = neutral-300
--vc-border-subtle    = neutral-200
--vc-accent-graphic   = cyan          (never text)
--vc-accent-text      = cyan-deep
--vc-accent-hover     = #056b92
```

**Why a semantic layer:** the current CSS couples colour decisions to brand tokens directly
(`color: var(--vc-text)`), which means a dark-band section has to override each property inline — and
`HomePage.tsx` already contains `style={{ background: "#f8fafc" }}`. Semantic tokens plus a
`data-surface="dark|light"` scope (already used in the markup) eliminate those inline overrides.

## 3. Typography

### Family

**Recommendation: retain Inter; add a display face only if licensed assets exist.**

| Slot | Stack | Rationale |
|---|---|---|
| `--vc-font-sans` | `Inter, -apple-system, …, "Noto Sans Arabic", sans-serif` | Already in place. **`Noto Sans Arabic` in the fallback chain is not decorative** — the business serves RTL languages; Persian/Pashto/Arabic glyph coverage matters and is currently handled only by fallback. **Retain and treat as a requirement, not an accident.** |
| `--vc-font-display` | Same as sans | Do **not** add a second display family at this stage. A serif display face would raise the institutional register, but it is a licensing decision (owner decision D9, `14` §8) and cannot be specified without an available asset. |
| `--vc-font-mono` | `JetBrains Mono, SFMono-Regular, Consolas, monospace` | For segment keys, IDs, and file names in product previews. Already present. |

**Font loading policy:** `font-display: swap`; **self-host** Inter (`13` §4.2); preload **one** weight
(the heading weight used above the fold); do not load more than four weights total.

### Type scale (new — this is the largest gap in the current system)

The current CSS has no font-size tokens. Proposed 8-step scale, 1.25 ratio from a 16px base:

| Token | Size / line-height | Use |
|---|---|---|
| `--vc-text-2xs` | 11 / 16 | Eyebrow labels, table meta |
| `--vc-text-xs` | 12 / 18 | Captions, footnotes, legal |
| `--vc-text-sm` | 14 / 22 | UI labels, dense body |
| `--vc-text-base` | 16 / 26 | **Body default** |
| `--vc-text-md` | 18 / 30 | Lede paragraphs |
| `--vc-text-lg` | 22 / 32 | Card titles, h4 |
| `--vc-text-xl` | 28 / 38 | h3 |
| `--vc-text-2xl` | 36 / 46 | h2 |
| `--vc-text-3xl` | 48 / 56 | h1 desktop |
| `--vc-text-4xl` | 60 / 64 | Hero display (desktop only) |

**Fluid rule:** h1 and above use `clamp()`. e.g.
`font-size: clamp(2rem, 1.4rem + 2.6vw, 3.75rem)`. **Body text never uses `clamp()`** — fluid body text
produces inconsistent measure across viewports and hurts readability.

**Weight and tracking:** headings 600–650; body 400; eyebrow 600 uppercase at `0.08em` tracking;
display sizes ≥48px get `-0.02em` tracking. Never use 300-weight body text on a light background.

**Measure:** body text capped at `68ch`; lede at `60ch`; never full-container width.

## 4. Spacing scale

New 4px-based ladder (currently absent):

`--vc-space-0: 0` · `--vc-space-1: 4px` · `--vc-space-2: 8px` · `--vc-space-3: 12px` ·
`--vc-space-4: 16px` · `--vc-space-5: 24px` · `--vc-space-6: 32px` · `--vc-space-7: 40px` ·
`--vc-space-8: 48px` · `--vc-space-9: 64px` · `--vc-space-10: 80px` · `--vc-space-11: 96px` ·
`--vc-space-12: 128px`

**Section rhythm (vertical):** mobile `--vc-space-9` (64px) between sections; tablet `--vc-space-10`;
desktop `--vc-space-11` (96px). **Hero top padding** is larger: desktop `--vc-space-12`.

**The density rule that prevents the "oversized empty hero" failure:** a hero may not exceed
`min(88vh, 760px)`. The brief explicitly rejects oversized empty heroes; a max-height cap enforces it
structurally rather than by taste.

## 5. Layout grid and widths

| Token | Value | Purpose |
|---|---|---|
| `--vc-max-width` | **1180px** (retain) | Content container |
| `--vc-max-width-wide` | **1360px** | Full-bleed bands, product surfaces |
| `--vc-max-width-prose` | **720px** | Long-form reading |
| `--vc-gutter` | 24px (retain) | Horizontal padding |
| `--vc-grid-cols` | 12 | Desktop column count |
| `--vc-col-gap` | 24px (`--vc-space-5`) | Desktop gutter between columns |

**Breakpoints — expanded from 3 to 6:**

| Token | Min width | Target | Columns |
|---|---|---|---|
| `xs` | 0 | Small mobile | 4 |
| `sm` | 480px | Large mobile | 4 |
| `md` | 768px | Tablet portrait | 8 |
| `lg` | 1024px | Tablet landscape / small laptop | 12 |
| `xl` | 1280px | Standard desktop | 12 |
| `2xl` | 1536px | Large desktop | 12 (wider container, not wider text) |

**Preserve the existing 1080 / 900 / 640 breakpoints during Stage 1** (they are used by shipped CSS and
tests); migrate to the new scale in Stage 2 with visual regression checks.

## 6. Radius, borders, elevation

| Token | Value | Use |
|---|---|---|
| `--vc-radius-sm` | 4px (retain) | Inputs, tags, badges |
| `--vc-radius-md` | 8px (retain) | Buttons, cards |
| `--vc-radius-lg` | 14px (retain) | Feature panels, product frames |
| `--vc-radius-xl` | **20px** (new) | Hero product surface only |
| `--vc-radius-full` | 999px (new) | Pills, avatar chips |
| `--vc-border-hairline` | 1px solid `--vc-border-subtle` | Section dividers |

**Elevation — exactly three levels, no more.** Adding shadow levels is the most common route to the
"generic SaaS" look.

| Token | Value | Use |
|---|---|---|
| `--vc-shadow-sm` | `0 1px 2px rgba(16,41,61,.06)` (retain) | Resting cards |
| `--vc-shadow-md` | `0 8px 24px rgba(16,41,61,.08)` (retain) | Hover, dropdowns |
| `--vc-shadow-lg` | `0 24px 60px rgba(16,41,61,.14)` (retain) | Hero product surface, modals |

**No glassmorphism.** No `backdrop-filter`. No glow effects. The brief names glassmorphism as a thing to
avoid, and the benchmark (§3 of `03`) shows the most premium sites use flat surfaces and hairlines.

## 7. Iconography, illustration, photography

### Icons
- **Lucide** (already a dependency), **stroke width 1.75**, sizes 16 / 20 / 24 only.
- Icons are **labels' companions, never labels alone** — an icon-only card requires an accessible name and
  is discouraged for capability cards (Phase 28's "no icon-only cards" rule stands).
- **`aria-hidden="true"`** on decorative icons — already the pattern in the current code.

### Illustration
- **Preferred: none, or schematic.** VeritasCAT's subject matter is documents, segments and workflows;
  the honest illustration is a **diagram**, not a drawing of people.
- When a diagram is needed (workflow pipeline, tenant boundary, evidence chain), draw it in **SVG with the
  token palette**, stroke 1.5–2px, with a **reduced-motion static state**.

### Photography
- **Direction: documentary, not stock.** If photography is used at all, it should be of real ANP/TMU
  operations and real people **with consent and with a signed release**, or not used.
- **Prohibited:** generic office stock, handshakes, globes, circuit-board abstractions, AI-generated
  "business people."
- **Interim recommendation:** launch with **no photography**. Typography, product surfaces and diagrams
  carry the design. This is both cheaper and more honest than stock imagery, and it matches DeepL's
  restraint finding.

### Product screenshot treatment
- **Framed, not floating.** A 1px border (`--vc-border-subtle`) + `--vc-radius-lg` + `--vc-shadow-sm`.
- Optional browser-chrome band (`vc-preview__dots` exists today) — **keep it**, it signals "this is a
  product screen."
- **Every synthetic screen carries a visible label.** The existing `PreviewFrame` already does this;
  the rule is now mandatory (`09` §2).

## 8. Buttons and interactive states

| Variant | Default | Hover | Active | Focus | Disabled |
|---|---|---|---|---|---|
| **Primary** (on light) | navy bg, white text | navy-deep bg, `translateY(-1px)`, shadow-md | navy-ink, no transform | 2px `--vc-focus-ring-outer` + 2px white offset | neutral-500 bg, no shadow |
| **Primary** (on dark) | cyan bg, navy-ink text | lighter cyan `#3fd3f7` | — | 2px white ring + 2px navy offset | 40% opacity |
| **Secondary** | transparent, 1px `--vc-border-strong`, navy text | neutral-50 bg | neutral-100 bg | as primary | muted text |
| **Ghost / link-arrow** | text + arrow icon | arrow `translateX(3px)` | — | underline + ring | muted |
| **Destructive** (rare) | — | — | — | — | Not used on public site |

**Sizes:** `sm` 32px height, `md` 40px, `lg` 48px. **All touch targets ≥44×44px on mobile** — a `sm` button
in a mobile layout therefore gets padding to 44px minimum hit area.

**Focus is non-negotiable:** `:focus-visible` on **every** interactive element, 2px ring, 2px offset,
visible on both light and dark. The audit found only 2 `focus-visible` rules in 1,493 lines; this must
become systematic (`11` §2).

**Forbidden states:** no `outline: none` without a replacement; no hover-only affordances; no motion on
hover beyond 1px translate and colour/shadow.

## 9. Navigation patterns

**Header (desktop):** 72px height, white background with a 1px bottom hairline, **no transparency and no
blur**, logo left, primary nav centre, "Sign in" (ghost) + **two CTAs** right.

**The dual-CTA header is the defining structural decision of this design** (`05` §3):
`Get translation services` (secondary) and `Use the platform` (primary). Both visible from 1280px up; at
`lg` one collapses into a menu; at `md` and below, both live in the mobile sheet as full-width buttons.

**Mega-menu:** opens on hover **with 120ms intent delay** and on click/Enter; closes on Escape, on blur
outside, and on scroll of 80px. Panel is full-width, max 1360px, with a **maximum of 3 columns × 8 links**
(`03` §6). Panel contains one optional promo slot — **no images of people**.

**Mobile:** full-height sheet from the right (`prefers-reduced-motion` → instant), focus trapped, Escape
closes, body scroll locked, both primary CTAs pinned at the sheet's bottom.

## 10. Cards and content sections

| Component | Specification |
|---|---|
| **Capability card** | Title (lg) + one sentence (base, secondary) + one link. **No icon-only. No image.** Border hairline, radius-md, padding space-5. |
| **Offering card** | Used twice only (SaaS / Services). Eyebrow + h3 + 2–3 lines + bulleted "what's included" (max 4) + primary CTA. **These are the two most important cards on the site** and must not be visually identical to capability cards. |
| **Industry tile** | Name + one line + link. Text-led, no photo (see §7). |
| **Proof panel** | A labelled product surface or diagram. Always carries an evidence label. |
| **Stat block** | **Only for verifiable facts** (e.g. format count, ISO-less parameter counts). Never for outcomes. |
| **Dark band** | Used at most **twice** per page: hero and one mid-page emphasis (or the closing CTA). More than two and the page reads as striped. |

**Anti-pattern rules (from the brief, encoded as constraints):**
- No three-identical-card grids repeated more than once per page.
- No gradient backgrounds beyond a single subtle navy → navy-deep linear in the hero.
- No centred every-section layout — alternate left-anchored and split compositions.
- No section taller than 120vh except an intentional sticky story.
- Maximum **one** sticky/scroll-pinned section per page.

## 11. Motion tokens (bridging to `08`)

```
--vc-duration-instant: 90ms
--vc-duration-fast:    150ms
--vc-duration-base:    220ms
--vc-duration-slow:    380ms
--vc-duration-story:   600ms

--vc-ease-standard: cubic-bezier(.2, .6, .2, 1)
--vc-ease-enter:    cubic-bezier(.16, 1, .3, 1)
--vc-ease-exit:     cubic-bezier(.4, 0, 1, 1)
--vc-ease-emphasis: cubic-bezier(.2, .8, .2, 1)
```

Full sequencing rules in `08`.

## 12. Token implementation plan (Stage 1)

1. Create `frontend/src/public/tokens.css` containing **every token above**, imported by `public.css`.
2. **Do not rename** existing tokens — add aliases so current rules keep resolving.
3. Add the semantic layer and refactor `HomePage.tsx`'s inline `style={{...}}` overrides to classes.
4. Add a **token test** (a unit test asserting that no `#` hex literal exists in `frontend/src/public/pages/*.tsx`).
   This is the only way the token layer stays honest.

**Acceptance for Stage 1:** all 71 existing UI tests pass unchanged; zero hex literals in page components;
Lighthouse accessibility ≥ 98 on `/home` in preview.
