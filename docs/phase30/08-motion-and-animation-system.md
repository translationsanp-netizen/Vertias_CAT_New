# 08 — Motion and Animation System

**Date:** 2026-12-03. **Specification only. No animation libraries added, no code changed.**

## 1. The motion thesis, and a qualification of the brief

The brief asks for a site that feels "smooth, dynamic, refined and alive." The competitor research (`03` §8)
found something that must be said plainly before any specification:

> **The most premium site studied (DeepL) is the least animated.** Premium perception tracked restraint,
> whitespace and consistent repeating units — not motion.

So this system is built on a rule that resolves the tension:

> **Motion explains change. It never decorates a static thing.**

Every animation below exists because something *changed* (content entered, a state switched, a stage
advanced) or because motion *carries information* (a pipeline filling, a stage advancing). There is **no
ambient motion** anywhere: no floating shapes, no looping gradients, no auto-rotating carousels, no
parallax on decorative layers.

**If an animation were removed, would the visitor lose information?** If no, it does not ship.

## 2. Motion policy — the twelve rules

1. **Animate `transform` and `opacity` only.** No `width`, `height`, `top`, `left`, `margin`, or `filter`
   animation on scroll. These cause layout and paint, and are the main source of jank.
2. **One-time reveals.** Every entrance animation plays once per page load. Nothing re-animates on
   scroll-back.
3. **Maximum one sticky section per page** (homepage §6 only).
4. **No autoplaying video.** Not on the hero, not anywhere. Justification in §9.
5. **No infinite loops** except a single, explicitly-justified case: none currently approved.
6. **No cursor effects, no custom cursors, no tilt-on-hover, no 3D card rotation.**
7. **Distance is small.** Entrance offsets are **8–24px**, never 80px+. Large travel reads as a template.
8. **Duration scales with distance, not importance.** Micro-interactions 90–220ms; entrances 380–600ms;
   nothing over 600ms except a single 900ms hero composition.
9. **Interruptible.** Any hover/focus transition must be interruptible at any point (CSS transitions are,
   by default; JS-driven sequences must not queue).
10. **`prefers-reduced-motion` is a first-class mode, not a fallback** (§8).
11. **Nothing animates before it is visible.** No `visibility:hidden` awaiting JS — a failed script must not
    produce a blank page.
12. **No animation on the critical path to reading.** The h1 and body text are readable at first paint.

## 3. Technique decision — what to use and what to refuse

| Technique | Verdict | Justification |
|---|---|---|
| **CSS transitions** | **Adopt — primary tool** | Zero dependencies, interruptible, GPU-friendly. Covers all hover/focus/state changes. |
| **CSS `@keyframes`** | **Adopt — selective** | For entrance sequences and the one-time hero composition. Currently **0** exist; this is net-new. |
| **IntersectionObserver reveals** | **Adopt — primary scroll mechanism** | One observer, `rootMargin: "0px 0px -15% 0px"`, `threshold: 0.15`. Fires once, then `unobserve()`. |
| **Native CSS scroll-driven animations** (`animation-timeline: view()`) | **Consider in Stage 7** | Excellent where supported; must ship with an IntersectionObserver fallback. Not a Stage 1 dependency. |
| **React state + CSS class toggle** | **Adopt** | The simplest correct primitive for the sticky workflow story. |
| **Framer Motion** | **Defer — Stage 3, optional** | ~35–45 kb gzipped. Justified **only** if the tab/panel swaps (`layoutId`) and exit animations prove painful in CSS. **Not needed for anything in this specification.** |
| **GSAP** | **Reject** | ~50+ kb, and nothing here needs scroll-scrubbed timelines. The brief permits GSAP "where justified"; it is not justified by this design. |
| **Lottie** | **Reject** | No designer, no `.json` assets, and the JSON runtime is large. Any Lottie content would be an illustration we do not have. |
| **SVG line-drawing animation** | **Adopt — limited** | One use: the services process diagram (`06` §7). `stroke-dashoffset`, once. |
| **Video** | **Reject for launch** | See §9. |
| **Web Animations API** | **Consider** | For the stage-advance sequence if CSS keyframes become unmanageable. No dependency. |

**New dependencies proposed: zero.** This is a deliberate outcome, not a limitation. If Framer Motion is
added later it must be lazy-loaded and must not enter the public first-paint bundle.

## 4. Navigation motion

| Interaction | Spec |
|---|---|
| **Mega-menu open** | 220ms, `--vc-ease-enter`, `opacity 0→1` + `translateY(-6px→0)`. Panel is `visibility:hidden` → visible at t=0 (not `display:none`, so it can transition). |
| **Mega-menu close** | 150ms, `--vc-ease-exit`, reverse. **Close must be faster than open** — a slow close feels laggy. |
| **Hover intent** | 120ms delay before opening; **instant** close on `mouseleave` of both trigger and panel. |
| **Active page indicator** | Static underline (`2px`, `--vc-accent-text`). **No slide-between-items animation** — with 9 nav items a sliding indicator is a distraction. |
| **Header on scroll** | Height 72px → 64px over 200ms, plus `shadow-sm`. **No background blur, no transparency.** Triggered at `scrollY > 8` via a single passive listener. |
| **Mobile sheet** | `translateX(100%→0)`, 280ms `--vc-ease-enter`. Backdrop `opacity 0→1` 220ms. **Focus trap on open, focus restored to trigger on close.** |
| **Mobile submenu expand** | Height auto via `grid-template-rows: 0fr→1fr` (220ms) — avoids JS measurement. |
| **Skip link** | Appears on focus, 90ms. |

**Reduced motion:** menu opens/closes instantly (opacity only, 1ms); sheet is instant; scroll header
resize is instant.

## 5. Hero motion (the one composition)

Sequenced on mount, **total 900ms**, then permanently still.

| t | Element | Motion |
|---|---|---|
| 0ms | Eyebrow | `opacity 0→1`, `translateY(8px→0)`, 380ms `--vc-ease-enter` |
| 60ms | H1 line 1 | same, 420ms |
| 150ms | H1 line 2 | same, 420ms |
| 240ms | Lede | same, 400ms |
| 340ms | CTA row (both) | same, 380ms — **both together, never staggered** |
| 420ms | Fact strip | same, 360ms |
| 300ms | Product frame | `opacity 0→1`, `scale(.98→1)`, 600ms `--vc-ease-emphasis` |

**What is explicitly excluded:** background gradient drift, floating particles, animated SVG morphs,
text-shimmer effects, typewriter headings, and any looping motion. The existing static parallelogram SVG is
removed in favour of a single hairline (per `06` §1).

**Reduced motion:** no sequence. Everything renders at final state on first paint. This is also the
**no-JS state**, which is the fail-safe.

**Mobile:** identical sequence, distances halved (`4px` instead of `8px`), product frame omitted from the
sequence and appearing with section scroll instead — because on mobile it sits below the fold.

## 6. Scroll reveal system

**One observer, one class.** Elements carry `data-reveal` (and optional `data-reveal-delay="1..5"`).

```css
[data-reveal] { opacity: 0; transform: translateY(16px); }
[data-reveal].is-revealed {
  opacity: 1; transform: none;
  transition: opacity 420ms var(--vc-ease-enter), transform 420ms var(--vc-ease-enter);
  transition-delay: calc(var(--reveal-i, 0) * 70ms);
}
```

**Rules:**
- Trigger: `threshold: 0.15`, `rootMargin: "0px 0px -15% 0px"`.
- On reveal: add class, then `unobserve()` — **never re-hide**.
- Stagger: max **5 items** (350ms total). Longer staggers make the page feel slow.
- Max **8 revealed elements per viewport**; more than that and the section should be static.
- **Fallback:** if `IntersectionObserver` is unavailable, a single line of script adds `.is-revealed` to
  everything. If JS fails entirely, a `<noscript>` stylesheet resets `opacity:1; transform:none`.

**Parallax:** permitted in **one** place — the hero product frame may translate `0 → -24px` over the first
400px of scroll. Transform-only, rAF-throttled, **disabled below 1024px and under reduced motion.** No
background-layer parallax anywhere.

## 7. Product demonstration motion

| Element | Motion | Notes |
|---|---|---|
| Tab/pill switch | Panel cross-fade 220ms + `translateY(8px→0)`; underline `scaleX` 220ms | No slide. Content is not spatially arranged. |
| Segment highlight (editor preview) | `background-color` transition 180ms on the active row | Only colour; no movement |
| TM match appears | `opacity 0→1` 180ms, 8px rise | Illustrative only (`09`) |
| Quality score count-up | **Rejected** | Count-up numbers imply real computation. The preview shows static labelled scores. |
| Workflow stage advance | Text cross-fade 180ms; active stage lift 200ms; rail `scaleY` 200ms | Transform/opacity only |
| Delivery evidence appear | `opacity 0→1` 300ms | |

**Hard rule:** no animation may imply a computation that is not happening. A count-up, a progress bar that
fills to a fake percentage, or a "processing…" state would all cross from demonstration into
misrepresentation. This is the animation equivalent of the synthetic-data labelling rule.

## 8. `prefers-reduced-motion` — a real mode

The existing `public.css` already has a reduced-motion block that collapses durations to `0.001ms`. That is
a good start but it is **not sufficient**, because instantly-completing transitions can still cause a
visible jump.

**Specification for the reduced-motion mode:**

| Original | Reduced-motion behaviour |
|---|---|
| Hero sequence | Render final state immediately; no transition |
| Section reveals | Elements start visible; no transform; no observer needed |
| Mega-menu | Opacity only, 1ms (still a discrete state change, so no jump) |
| Sticky workflow | **Disabled** — becomes stacked cards |
| Parallax | Disabled |
| SVG line draw | Rendered complete (no `stroke-dashoffset` animation) |
| Hover lifts | Colour/shadow only; no `translateY` |
| Header resize on scroll | Instant, no transition |

**Implementation:** both a `@media (prefers-reduced-motion: reduce)` block **and** a user-facing toggle is
**not** recommended (no preference storage exists and it is not asked for). The media query plus a
JS-visible check for `matchMedia("(prefers-reduced-motion: reduce)")` before starting the hero sequence is
sufficient.

## 9. Why no video, and what replaces it

**Recommendation: no video at launch.**

| Reason | Detail |
|---|---|
| Performance | A hero video is typically 3–8 MB and dominates LCP on mobile. The performance budget (`13`) cannot absorb it. |
| Production cost | No video assets exist, no one to produce them, and a stock-tech video would violate the anti-generic rule. |
| Accessibility | Autoplay video needs pause controls, captions, and reduced-motion handling — three failure modes for one decorative element. |
| Honesty | A "product demo" video of a product with no recorded sessions would be fabricated. |
| Evidence | Welocalize ships an autoplaying hero **with** an explicit pause control (`03` §5) — the responsible version. Even so, it is the heaviest element on their page. |

**Replacement:** the interactive product surface (`06` §4) with real components. It is lighter, more
honest, and more informative than footage. If a video is ever added, it must be: click-to-play, under 60s,
captioned, with a poster image, and never in the hero.

## 10. Performance constraints on motion

| Constraint | Value |
|---|---|
| Animated properties | Only `transform`, `opacity` (and `background-color` for hover) |
| Elements animated simultaneously | ≤ 6 |
| Scroll listeners | **0** in the reveal system (IO only); at most 1 passive listener for the header |
| `will-change` | Used on at most 3 elements, applied on interaction start and **removed after** — never persistent |
| Compositor layers | Keep under ~8; excessive `will-change`/`translateZ` causes memory pressure on mobile |
| Frame budget | Any animation must sustain 60fps on a mid-range Android; measured in Stage 7 |
| Long tasks | No animation may trigger a task > 50ms |

## 11. Acceptance criteria for the motion system

1. Every animated property is `transform`/`opacity`/`background-color` — verifiable by grep of the final CSS.
2. Zero `@scroll` / `onscroll` handlers other than one passive header listener.
3. Zero infinite animations.
4. `prefers-reduced-motion: reduce` produces a fully usable, fully readable page with no motion and no
   sticky behaviour — verified manually, not assumed.
5. With JavaScript disabled, all content is visible and readable (the `<noscript>` fallback).
6. No animation implies a computation that is not real (§7).
7. Lighthouse "Avoid non-composited animations" audit: zero findings.
8. All entrance animations complete within 600ms of trigger.
