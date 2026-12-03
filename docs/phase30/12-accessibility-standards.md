# 11 — Accessibility Requirements

**Date:** 2026-12-03. Target: **WCAG 2.2 Level AA**, verified rather than asserted.

## 1. Why this is not a compliance checkbox

Three reasons specific to this business:

1. **The product is language infrastructure.** A company selling multilingual capability that ships an
   inaccessible site has an argument it cannot win.
2. **The RTL market is real.** Persian, Pashto and Arabic are in scope; the existing font stack already
   includes `Noto Sans Arabic`. Accessibility work overlaps directly with internationalisation.
3. **Certification claims are prohibited.** VeritasCAT cannot say "accessible certified" — so the only
   honest position is demonstrable conformance, tested and recorded.

## 2. Verified current state (from `02`)

| Item | Status | Action |
|---|---|---|
| Semantic landmarks (`header`, `nav`, `footer`) | **Present** | Add `<main>` if absent — **verify** |
| `aria-label` on navs | Present (`Primary`, `Breadcrumb`, footer column names) | Keep |
| Skip link | **Not confirmed** | Add |
| `focus-visible` rules | **2 in 1,493 lines** | **Systematise — highest-priority a11y gap** |
| `prefers-reduced-motion` | **Present** | Extend per `08` §8 |
| Product preview labelling | **Excellent** (`role="img"` + label + synthetic note) | Preserve exactly |
| Contrast tokens | Computed in `04` §1 | Enforce the cyan rule |
| Language of document | **Verify** `lang="en"` on `<html>` | Required |

## 3. WCAG 2.2 AA requirements — the ones that actually bite

### 3.1 Contrast (1.4.3, 1.4.11)

| Pair | Ratio | Verdict |
|---|---|---|
| `--vc-text` (#10293d) on white | 13.9:1 | AAA |
| `--vc-text-secondary` (#4a6176) on white | 7.4:1 | AAA |
| `--vc-text-muted` (#596e83) on white | 5.6:1 | AA |
| `--vc-text-muted` on `--vc-surface-subtle` (#f5f8fa) | 5.2:1 | AA |
| `--vc-cyan-deep` (#02719a) on white | 6.2:1 | AA |
| **`--vc-cyan` (#06beef) on white** | **3.0:1** | **FAILS for text — graphic only** |
| `--vc-text-on-dark` (#f2f7fa) on navy-deep | 13.9:1 | AAA |
| `--vc-text-on-dark-secondary` (#b7cbd9) on navy-deep | 8.1:1 | AA+ |
| White on navy (#183852) | 11.2:1 | AAA |

**Hard rules:** `--vc-cyan` never carries text on light. **Non-text contrast (1.4.11):** borders of inputs
and the focus ring must be ≥3:1 against their adjacent colour — the existing focus ring pair
(`#02719a` outer + white inner) satisfies this on both light and dark, which is why it works; **do not
simplify it to one colour.**

### 3.2 Keyboard (2.1.1, 2.1.2, 2.4.1, 2.4.3, 2.4.7, 2.4.11)

- Every interactive element reachable by Tab, in DOM order matching visual order.
- **No keyboard trap** in the mobile sheet or mega-menu.
- Mega-menu: Tab into panel; Escape closes and returns focus to trigger.
- Mobile sheet: focus trap while open; Escape closes; focus restored.
- **Focus not obscured (2.4.11)**: a sticky header must not cover a focused element —
  `scroll-padding-top: 88px` on `html`, and no full-width sticky element taller than 96px.
- **Visible focus**: 2px ring, 2px offset, **never removed**.

### 3.3 Target size (2.5.8 — new in 2.2)

Minimum **24×24 CSS px**, and this project's own standard is **44×44 for primary touch actions**. Target
size takes precedence over spacing tricks: do not solve a small target with `::after` padding that overlaps
another control.

### 3.4 Dragging movements (2.5.7 — new in 2.2)

Any drag interaction needs a single-pointer alternative. **This design has no drag interactions** — the
carousel is removed (`08` §1), and there is no slider. Recorded so that a future "drag to compare" widget is
recognised as a 2.5.7 obligation.

### 3.5 Consistent help (2.4.13 — new in 2.2)

Help/contact must appear in the **same relative position** on every page. Consequence: **Contact is a fixed
nav slot and the footer contact block is identical across all pages.** Do not experiment with
page-specific contact placement.

### 3.6 Focus appearance (2.4.13 / 2.4.7 interplay)

The focus indicator must have an area at least as large as a 2px perimeter and ≥3:1 contrast. The existing
two-tone ring satisfies this; a 1px `outline: auto` default would not be counted as sufficient on the navy
bands.

### 3.7 Forms (3.3.1, 3.3.2, 3.3.3, 1.3.5, 3.2.2)

- Every input has a **visible** `<label>` (placeholder is not a label).
- `autocomplete` on name, email, organisation, tel.
- Errors: inline, text (not colour alone), `aria-live="polite"`, focus moved to the first invalid field.
- **No input causes an unexpected context change** — no auto-submit on blur.
- Required-field indication in text, not just an asterisk.
- For the staged quote form: **do not collect more than is quoted on** — privacy minimisation is an
  accessibility-adjacent obligation (3.3.2 "redundant entry").

### 3.8 Motion (2.3.1, 2.3.3)

- No flashing content.
- **Interaction animation** (triggered by the user) must be disableable — satisfied by the global
  reduced-motion mode.
- Parallax and the sticky story are motion-triggered-by-scrolling; both disabled under reduced motion.

### 3.9 Text and zoom (1.4.4, 1.4.10, 1.4.12)

- 200% zoom at 1280px: no loss of content or function; no horizontal scroll.
- Reflow at 320px width (equivalent to 400% zoom): single column, no two-dimensional scrolling.
- No fixed `height` on text containers.

### 3.10 Semantic structure (1.3.1, 1.3.2, 2.4.6, 2.4.10)

- One `<h1>` per page; heading levels never skip.
- `<main>` landmark on every public page.
- Lists are `<ul>/<ol>`, not divs with bullets.
- The trust section (`06` §12) uses `<dl>` or a real two-column table with headers, **not** two divs.
- Breadcrumbs in a `<nav aria-label="Breadcrumb">` with an `<ol>`.

## 4. Screen-reader behaviour — the specific risks

| Risk | Where | Mitigation |
|---|---|---|
| **Product previews announce as meaningless** | Showcase | Already solved with `role="img"` + descriptive label. **Do not regress.** |
| **Tab panel content unreachable** | Showcase | Standard tabs pattern with `aria-controls`; panel `tabindex="0"` if scrollable |
| **Decorative SVG read aloud** | Hero, diagrams | `aria-hidden="true"` on all decorative SVG (already the pattern) |
| **Reveal animations hide content from AT** | All sections | Content is in the DOM and only `opacity`/`transform` change — **never** `display:none` / `visibility:hidden` awaiting JS |
| **Synthetic-data label skipped** | Showcase | Label is real text inside the labelled element, not a `title` |
| **Mobile sheet announced as page change** | Nav | Sheet is a `dialog` with `aria-modal="true"` and a labelled heading |
| **Heading order broken by visual design** | Homepage | Section headings are `h2`; card titles `h3`; **no `h4` before `h3`** |

## 5. Testing protocol (must be executed, not assumed)

| Test | Method | Pass criterion |
|---|---|---|
| Automated audit | axe-core in the existing vitest setup | 0 violations on all 24 routes |
| Keyboard-only | Manual, Chrome + Firefox | Complete every journey with Tab/Enter/Escape only |
| Screen reader | Manual, one of NVDA (Windows) or VoiceOver (macOS) | Homepage + services + pricing comprehensible |
| Zoom | Browser zoom 200% at 1280px | No clipping, no horizontal scroll |
| Reflow | 320px viewport | Single column, no 2D scroll |
| Contrast | Token-level check + computed audit | All text pairs ≥4.5:1, non-text ≥3:1 |
| Reduced motion | OS setting | No motion, no sticky, fully readable |
| Forced colours | Windows high-contrast | Content visible; focus visible |

**Adding axe-core is a dev-dependency** — it must be approved as such (`14` §5), and it runs in tests, never
in the public bundle.

## 6. Acceptance criteria

1. WCAG 2.2 AA conformance demonstrated by the tests in §5, with results recorded.
2. Zero axe-core violations on all routes.
3. `focus-visible` on 100% of interactive elements.
4. Two-tone focus ring preserved on both light and dark surfaces.
5. No `--vc-cyan` text on light backgrounds (grep-verifiable).
6. Skip link present and functioning.
7. `<main>` landmark on every page; one `h1`; no skipped levels.
8. Reduced-motion mode: no motion, no sticky, no parallax, fully operable.
9. No content depends on JS to become visible.
10. **No accessibility certification is claimed anywhere** — conformance is described as "designed to meet
    WCAG 2.2 AA and tested accordingly", never as a certification.
