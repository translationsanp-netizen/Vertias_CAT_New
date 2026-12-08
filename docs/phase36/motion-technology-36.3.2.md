# Phase 36.3.2 — Animation Technology Evaluation

## Measured, not estimated

Bundled with `esbuild --bundle --minify --format=esm`, entry importing only the library:

| Candidate | Minified | Gzip | Method |
|---|---|---|---|
| Empty baseline | 22 B | 24 B | control |
| **GSAP + ScrollTrigger** | **115,759 B** | **45,435 B** | `import {gsap} from "gsap"; import {ScrollTrigger} from "gsap/ScrollTrigger"` |
| **Three.js core** | **749,428 B** | **190,509 B** | `import * as THREE from "three"` |
| Existing CSS system | 0 B JS | 0 B JS | `motion.css`, already shipped (9.8 kB, in the CSS bundle) |

Versions resolved from the registry at time of writing: GSAP 3.15.1, three 0.187.0,
`@react-three/fiber` 9.8.2, `@rive-app/react-canvas` 4.42.0, `motion` 15.0.2.

Rive was **not** bundled because its runtime is not a JS-only import — it ships a WASM
binary fetched at runtime. Published size for `@rive-app/canvas` is roughly a 200 kB+
runtime plus a `.riv` asset per state machine; it is not comparable on the same axis, and
that alone disqualifies it here (see below).

## Current architecture, as it stands

- React 18 SPA + a build-time prerender step (`scripts/prerender-public.mjs`) emitting
  static HTML for 37 public routes.
- Motion is hand-written: `motion.ts` (217 lines, three setup functions) and `motion.css`
  (324 lines of `@keyframes`), driven by **IntersectionObserver only** — no scroll
  listeners anywhere in `src/public`.
- Contract already enforced by tests: CSS animates only `[data-vc-armed]`; content is never
  hidden without JS; reveal is one-shot; `prefers-reduced-motion` opts out entirely.
- Bundle: CSS 176 kB (29.8 kB gzip); app chunk 785 kB (182 kB gzip).

## Candidate assessment

### GSAP + ScrollTrigger — 45.4 kB gzip

**Pros.** The strongest tool for exactly what the references do: timelines, staggers,
scroll-linked progress, `scrub`, pinning, and — critically — the ability to write one
coordinated sequence rather than 67 independent animations. It is framework-agnostic, so it
does not fight React's render cycle, and it degrades to a no-op if not initialised.

**Cons.**
- 45.4 kB gzip on top of an already 182 kB app chunk.
- It brings a licence question into a repo whose owner may dislike GreenSock's terms;
  GSAP's standard licence is now free including commercial use, but it is a dependency
  decision, not a neutral technical one.
- ScrollTrigger's `scrub` and `pin` are the two features most likely to produce
  scroll-jacking if misused, and the brief forbids it.
- Everything it would do here is *also* achievable with `IntersectionObserver` + CSS
  custom properties + `requestAnimationFrame`, which is already the established pattern in
  this codebase and already under test.

**Verdict: not adopted for this phase.** The two features I actually want from it are
(a) coordinated timelines and (b) scroll-linked progress. Both are implementable in ~120
lines against the primitives already present, and doing so keeps the bundle flat, keeps the
existing test contract intact, and avoids adding a dependency the owner has not approved.
This is a recommendation to defer, not a claim that GSAP is wrong — it is the right tool at
the moment this page needs multi-scene pinning, which it does not yet.

### Three.js / React Three Fiber — 190.5 kB gzip (core only)

**Cons.** R3F adds a reconciler on top of that; a real scene needs a WebGLRenderer at
runtime and, on the current devices, a fallback path for when WebGL is unavailable. The
visual benefit for this page is a 3D globe or a particle field — both of which are exactly
the "generic animated gradient / glowing particles" the owner banned, and neither of which
is *true* about a translation platform. It also introduces continuous rendering (a rAF loop
that never stops), which conflicts with the brief's "avoid unnecessary continuous rendering"
and drains mobile batteries.

**Verdict: rejected on visual-benefit grounds, not merely weight.** 190 kB of 3D to draw a
rotating sphere would be a worse expression of "global communication" than a 2D lattice
that *means* something — it is a graph of languages and documents, not a planet.

### Rive — WASM runtime + per-file assets

**Pros.** Designed for interactive state machines with designer-authored timing.

**Cons.** Requires a WASM fetch, a `.riv` authoring artefact committed to the repo, and an
authoring tool outside this environment. Nobody on this project can edit the asset, so the
motion would be unmaintainable here — a black box in a codebase that currently has zero.
It also cannot be audited by the existing tests at all.

**Verdict: rejected on maintainability.**

### CSS + IntersectionObserver + rAF (existing stack, extended)

**Pros.**
- 0 kB new JS. Extends a system that is already written, tested, and documented.
- Animations run on the compositor (`transform`, `opacity`, `clip-path`) — no main-thread
  scroll work.
- Reduced-motion handling already exists and is already verified.
- The prerendered HTML keeps content readable with no JS at all, which a canvas-based
  library cannot.

**Cons.** No timeline scrubber for free; scroll-linked values must be written by hand; no
pinning. Complex multi-scene choreography gets verbose past ~3 scenes.

**Verdict: adopted, extended with a small scroll-progress module.**

## Recommendation — the smallest suitable stack

Adopt nothing new. Extend the existing primitives with three additions, all hand-written:

1. **`useScrollProgress`** — one rAF-throttled pass that writes `--p` (0→1) on a section
   while it is in view, using `getBoundingClientRect()` inside the rAF callback rather than
   a scroll listener. Values are consumed by CSS. This is the mechanism that makes scroll
   *scrubbing* possible without ScrollTrigger.
2. **Line-mask typography** — headlines split into lines by CSS (`display:block` spans in
   the markup, so no JS measurement and no layout thrash), each line in an
   `overflow:hidden` parent, translating from `110%` to `0`.
3. **A workspace state machine** — a small React state machine stepping the product
   interface through Segment → Review → QA → Deliver on a timer *and* on user control,
   with every state reachable statically.

Total added JS: target **< 4 kB**, no dependency, no WASM, no canvas.

### Cost summary

| Axis | GSAP+ST | Three/R3F | Rive | Chosen |
|---|---|---|---|---|
| Bundle (gzip) | +45.4 kB | +190.5 kB core | +~200 kB + WASM + .riv | **+0 kB** |
| Render cost | compositor | continuous WebGL | continuous canvas | compositor, idle at rest |
| Accessibility | fine | needs fallback | needs fallback | existing contract holds |
| Maintenance | JS timelines | 3D scene code | external editor | same file the tests know |
| No-JS content | preserved | preserved | **lost** | preserved |

## What would change this recommendation

If a later phase needs **pinned, multi-scene, scrubbed storytelling** across a whole page
— the Fight or Flight pattern at full strength — hand-written scroll math stops being
honest and GSAP becomes the correct choice. That is a decision for Phase 36.4+, made
against a specific storyboard, not something to bolt on now.
