# Phase 36.1 — Motion Storyboard

Written against the owner's five-layer motion brief. Every rule here is constrained by two
non-negotiables: **no scroll hijacking** and **no content delayed behind animation**.

---

## Layer 1 — Ambient (always running, never noticed)

| Property | Spec |
|---|---|
| Purpose | Give dark bands a sense of depth so a large navy field doesn't read as a flat block. |
| Mechanics | CSS-only. Grid/aurora layer at 3–5% opacity drifting at 0.05 px/frame; radial glow breathing between 55% and 100% opacity. |
| Duration | 18–22 s, `ease-in-out` (glow) / `linear` (grid drift). |
| Cost | Zero JS. Two compositor-only properties (`background-position`, `opacity`). |
| Kill switches | Stops entirely under `prefers-reduced-motion: reduce`; pauses when the tab is hidden; disabled automatically on `@media (max-width: 640px)` to protect battery. |
| Never | No continuous scale/parallax on text. No ambient motion in any reading column. |

## Layer 2 — Entrance (once, on first view)

| Property | Spec |
|---|---|
| Trigger | `IntersectionObserver` at `threshold 0.15`, `rootMargin: 0px 0px -8%`. Not scroll position math. |
| Sequence | Content rises 20 px over 820 ms, `cubic-bezier(.16,.84,.28,1)`. Stagger 110 ms, **maximum 4 items**. |
| Guard rail | Text is *visible in the HTML and visible by default*; the observer only adds a class that removes a pre-set transform. If JS fails, everything renders — no invisible content. |
| Once only | Observer unobserves after firing. Scrolling back up never re-animates. |
| Above the fold | Hero animates on load, not on scroll — no waiting. |
| Reduced motion | Element renders at final state immediately. |

## Layer 3 — Product (the UI demonstrates itself)

This is the layer that carries the "platform" story, and where most sites overreach.

| Property | Spec |
|---|---|
| Editorial sweep | On entering a product band, a translucent cyan band sweeps once across the segment list (900 ms) to mimic a QA pass — the *only* product motion allowed to imply activity. |
| Segment highlight | Static. Highlighted QA findings are styled, not animated, so a screenshot-equivalent is always readable. |
| Counter restraint | Numbers do **not** count up. Counting is a decorative lie about live data; we present synthetic figures as static and labelled. |
| Progress bars | Render at final width. One 600 ms width transition on first entrance only. |
| Forbidden | No fake typing, no blinking cursors, no live-updating dashboards, no auto-rotating carousels. Fabricating live activity is both an accuracy problem and a performance problem. |

## Layer 4 — Interaction (feedback, under 200 ms)

| Element | Behaviour |
|---|---|
| Buttons | Background/border shift 160 ms `ease-out`; 1 px lift on hover only where a pointer exists (`@media (hover:hover)`). |
| Links | Underline grows from left, 180 ms. |
| Cards | Border and shadow shift 200 ms. **No scale** — scaling card grids is the template tell the brief asks us to remove. |
| Nav | Dropdown 180 ms opacity + 6 px translate; closes on `Escape` and on focus-out. |
| Focus | 2 px `#06BEEF` outline with 2 px offset, always visible, never animated. |
| Press | 90 ms background darken. No bounce, no spring. |

## Layer 5 — Scroll storytelling (the narrative spine)

The homepage's eight beats get **one** signature transition each, not a uniform reveal. Variation is
what makes a long page feel authored.

| Beat | Section | Signature motion |
|---|---|---|
| 1 | Cinematic hero | Load-time stagger (L2). Background glow drifts (L1). No scroll effect at all — the hero must not move under the pointer. |
| 2 | Three offerings | Three columns enter with a 110 ms stagger, then **hold**. They never move again. |
| 3 | Platform experience | Editorial sweep (L3) once on entry; sticky sub-headline for one viewport height (`position: sticky`, no JS) so the copy stays with the visual. |
| 4 | Professional operations | **Horizontal scroll-snap track** for the operating model, with visible arrow controls and keyboard support — deliberate, user-driven, not hijacked. |
| 5 | Connected tech + expertise | Two-column split: the tech side slides in from the left, expertise from the right, 60 ms apart — the only "meeting" metaphor on the page. |
| 6 | Enterprise applications | Light band. Static grid, minimal motion, so the reader rests before the proof section. |
| 7 | Institutional foundation | The seal/ledger element gets a single 700 ms fade-and-settle. Gravity, not spin. |
| 8 | Closing conversion | Everything static. Nothing moves near the CTA. |

**Hard rule:** every signature effect is bounded to the section's own entrance. There is **no global
scroll listener**, no `scrollY` reading, no parallax, no pinning, and no scroll-progress bar.

---

## Reduced motion contract

```css
@media (prefers-reduced-motion: reduce) {
  *, *::before, *::after { animation-duration: .01ms !important; animation-iteration-count: 1 !important;
    transition-duration: .01ms !important; scroll-behavior: auto !important; }
}
```
Plus: the observer script bails out entirely (`matchMedia('(prefers-reduced-motion: reduce)')`), so no
classes are added and no listeners are attached. The horizontal track degrades to a normal vertical
list. This contract is verified at 36.2 and re-verified at 36.7.

---

## Performance budget

| Item | Budget | Rationale |
|---|---|---|
| Animation JS | **0 KB** — CSS + one ~40-line IntersectionObserver helper | Current site ships ~0 KB of motion JS; we should not regress. |
| Simultaneous animations | ≤ 3 | Prevents compositor contention on low-end Android. |
| Animated properties | `opacity`, `transform`, `background-position` only | Never `width`, `height`, `top`, `box-shadow`, `filter` in a loop. |
| Main-thread scroll work | 0 listeners | Mechanical guarantee against jank. |
| CLS contribution | 0 | Nothing animates layout-affecting properties. |
| Mobile | Ambient layer off; entrance stagger capped at 3; no sticky sections | 360 px devices are the constraint, not the exception. |

---

## Verification plan (36.2 / 36.7)

1. Chrome DevTools Performance trace at 4× CPU throttle on the homepage — confirm no long tasks from motion during scroll.
2. `prefers-reduced-motion` emulation — confirm final states render and no observers attach.
3. Keyboard-only pass over the horizontal track and nav.
4. Re-run axe at 360/390/768/1440.
5. Confirm no `scroll` event listener exists in the shipped bundle (`grep -c addEventListener.*scroll`).
