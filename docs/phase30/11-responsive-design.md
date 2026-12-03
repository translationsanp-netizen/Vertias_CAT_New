# 12 — Responsive Behaviour Specification

**Date:** 2026-12-03.

## 1. The governing rule

> **Mobile is a different composition, not a smaller one.**

The failure this file exists to prevent: taking a 1180px product mock and scaling it to 375px, where it
becomes an illegible grey rectangle that costs bandwidth and communicates nothing.

## 2. Breakpoints

| Token | Min width | Columns | Container | Notes |
|---|---|---|---|---|
| `xs` | 0 | 4 | 100% − 2×20px | **New tier.** Small phones (320–479px) |
| `sm` | 480px | 4 | 100% − 2×20px | Large phones |
| `md` | 768px | 8 | 100% − 2×32px | Tablet portrait |
| `lg` | 1024px | 12 | 100% − 2×40px | Tablet landscape / small laptop |
| `xl` | 1280px | 12 | 1180px | Standard desktop |
| `2xl` | 1536px | 12 | 1360px (bands only) | Large desktop |

**Migration note:** current CSS uses 1080 / 900 / 640. Stage 1 **adds** the new tokens; Stage 2 migrates
rules with visual regression checks. Do not change all three breakpoints in one commit.

**Gutter:** 20px at `xs`/`sm`, 32px at `md`, 40px at `lg`, 24px fixed gutter inside the 1180px container at
`xl`+.

## 3. Type behaviour by breakpoint

| Element | xs (320–479) | sm–md | lg–xl | 2xl |
|---|---|---|---|---|
| Hero h1 | 30px / 1.15 | 36–44px | 48px | 56–60px |
| Interior h1 | 28px | 32–36px | 40px | 44px |
| Section h2 | 24px | 28–32px | 36px | 40px |
| h3 / card title | 19px | 20–22px | 22px | 24px |
| Body | 16px / 1.6 | 16px | 16–17px | 17px |
| Lede | 17px | 18px | 18px | 20px |
| Eyebrow | 11px, 0.08em | 11px | 11px | 12px |

**Rules:** body never below 16px (iOS input zoom + readability). Measure never exceeds **68ch** at any
breakpoint. Headings use `clamp()`; body does not (`04` §3).

## 4. Section-by-section mobile compositions

### 4.1 Hero
- **Desktop** two-column with product frame right → **mobile single column, product frame removed from the
  hero.** The frame appears after the institutional band as its own section.
- Why: a 560px-tall product mock above the fold on a 375×667 viewport pushes both CTAs off-screen. **The
  two CTAs are the entire point of the hero and must be visible without scrolling.**
- CTA stack: primary full-width (48px), 12px gap, secondary full-width.
- Fact strip: 3 items, `flex-wrap`, 12px gaps; at `xs` becomes 2 rows.
- Hero max-height: `auto` (the 760px cap is desktop-only).

### 4.2 Navigation
- **≤1023px:** hamburger → full-height sheet from the right.
- Sheet order: **both primary CTAs pinned at the bottom** (always visible while scrolling the menu), nav
  sections scrollable above.
- Accordion sub-items use `grid-template-rows: 0fr → 1fr` (no JS measurement).
- **Both CTAs remain accessible at all times** — on `xs`, as two 48px stacked buttons in a sticky footer
  inside the sheet.

### 4.3 Product showcase (`/home` §4)
- **Desktop:** 4 pills + 1180×560 panel.
- **Tablet:** pills wrap to 2×2; panel 100% width.
- **Mobile:** pills become a **horizontally scrollable row** (`overflow-x:auto`, `-webkit-overflow-
  scrolling: touch`, scroll-snap). Panel shows a **cropped, legible detail** — the segment column only —
  **not** the full mock scaled down.
- **`xs`:** panel switches to a **static annotated detail**: one segment, large type, with 2 callout labels.
  A 3-panel mock at 320px is unreadable and should not be shipped.

### 4.4 Feature / pillar sections
- 2×2 grid → single column at `md` and below.
- Left/right alternating split → **always text-first** on mobile (visual order must not put an image above
  the heading; DOM order text-then-visual, and no CSS `order` reversal that breaks reading order).

### 4.5 Sticky workflow story
- **Sticky is disabled below 1024px** and under reduced motion (`08` §6).
- Becomes five stacked cards; each card is a `<li>` in an `<ol>` (the sequence matters).
- The stage rail becomes a horizontal progress bar above the list, `aria-hidden`.

### 4.6 Pricing comparison
- **Desktop:** 4-column table.
- **`md`:** 2×2.
- **`lg` and below:** **stacked plan blocks with their own feature lists** — a horizontally scrolling table
  is a known usability failure, and a 4-column table at 375px is unreadable.
- Enterprise block last, visually distinct (hairline border, no fill).
- **Do not** use a "show differences only" toggle on mobile — it hides information from the visitor least
  able to hunt for it.

### 4.7 Quotation request (staged)
- Single column, labels above inputs, 48px input height, `inputmode` and `autocomplete` set correctly.
- **No side-by-side fields below `md`.** Two fields per row at 375px produce sub-44px targets.
- Errors inline, announced via `aria-live="polite"`, focus moved to the first invalid field.

### 4.8 Footer
- 4 columns → 2 columns at `md` → **accordion at `xs`/`sm`** (8+ links per column as a flat list makes the
  footer longer than the page).
- Institutional band and legal links always visible, never collapsed.

## 5. Overflow, touch, and layout integrity

| Requirement | Test |
|---|---|
| **Zero horizontal page scroll** at 320/375/414/768/1024/1280/1536 | `document.documentElement.scrollWidth <= clientWidth` at each width |
| **Touch targets ≥44×44px** | All interactive elements, including inline links inside paragraphs where practical (exemption: prose links) |
| **No fixed-width elements** wider than container | Grep for `width: NNNpx` in public CSS; only `max-width` allowed on layout elements |
| **No negative-margin overflow** | Any bleed (hero frame) clipped with `overflow-x: clip` on the section, not `hidden` on body (which breaks sticky) |
| **Text never clipped** | 200% zoom at 1280px must not clip; no `overflow:hidden` on text containers |
| **Landscape phone** (667×375) | Hero CTAs still reachable; sticky disabled |
| **Safe areas** | `env(safe-area-inset-*)` padding on the mobile sheet and sticky CTA bar |

## 6. Reduced-motion and reduced-data modes

| Mode | Behaviour |
|---|---|
| `prefers-reduced-motion: reduce` | No entrance sequence, no sticky, no parallax, no SVG draw, instant menu (`08` §8) |
| `prefers-reduced-transparency` | No semi-transparent surfaces except the mobile sheet backdrop (which becomes opaque) |
| `prefers-contrast: more` | Borders darken one step; focus ring doubles to 3px |
| `Save-Data` header / `connection.effectiveType` slow | Skip the hero sequence; load no non-critical images; no lazy-load skeleton shimmer |

**Note:** the professional-network diagram and services process diagram are **SVG, not raster** — they
remain crisp and cheap at every breakpoint, which is why diagrams rather than images are recommended in
`04` §7.

## 7. Responsive testing matrix (minimum)

| Viewport | Device class | Must verify |
|---|---|---|
| 320×568 | iPhone SE (1st gen) | No overflow; hero CTAs visible; nav sheet usable |
| 360×640 | Small Android | Same |
| 375×667 | iPhone 8 | Same |
| 390×844 | iPhone 14 | Same |
| 414×896 | Large phone | Same |
| 768×1024 | iPad portrait | 2-col grids, footer 2-col |
| 1024×768 | iPad landscape | Sticky enabled at ≥1024 — verify boundary |
| 1280×800 | Laptop | Full nav + dual header CTAs |
| 1536×960 | Desktop | Wide bands |
| 667×375 | Landscape phone | Hero CTAs reachable |

**Boundary rule:** every breakpoint transition must be tested **at the breakpoint and at breakpoint − 1px**.
Off-by-one at `1024px` is the most common responsive defect in this kind of layout, because it is where the
dual header CTA, the sticky section and the 12-column grid all change at once.

## 8. Acceptance criteria

1. No horizontal overflow at any of the ten viewports above.
2. All touch targets ≥44px except prose links.
3. Hero dual CTAs visible without scrolling on every mobile viewport.
4. Sticky disabled below 1024px and under reduced motion.
5. Pricing readable as stacked blocks below `lg`.
6. Product showcase legible at 320px (cropped detail or annotated static, not a scaled mock).
7. Footer collapses at `xs`/`sm`.
8. No `width:` on layout containers — `max-width` only.
