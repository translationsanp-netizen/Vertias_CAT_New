# Phase 36.3.2 — Motion Storyboard

Written against the owner's brief and the reference research
(`motion-research-36.3.2.md`). This describes the intended experience end to
end, and separates **what the prototype demonstrates today** from **what a full
implementation would add**.

---

## Principle

The page should feel like an instrument: deliberate, quiet at rest, and precise
when it moves. Motion carries meaning — a state change, a spatial relationship, a
sequence in a process. Motion that carries no meaning is removed, not slowed
down.

Three rules, inherited from the existing contract and not negotiable:

1. **The resting state is the complete state.** Every animation draws *from* an
   offset inside `@media (prefers-reduced-motion: no-preference)`. If the script
   never runs, the CSS never loads, or the reader prefers reduced motion, the page
   is finished and readable. Nothing is gated behind a scroll position.
2. **No scroll hijacking.** Scroll-linked values are *read*, never *written* to
   the scroll position. No pinning, no snapping, no `scroll-behavior: smooth` on
   the document. The reader's scroll is theirs.
3. **Motion is stoppable.** Anything that advances on its own has a visible
   control, pauses while the reader is reading it, and stops when off screen.

---

## Act 1 — The hero (prototype: built)

The entrance is one sequence, not thirty small ones. Total 2.6 s, once.

| t | Beat | What the reader sees |
|---|---|---|
| 0 → 700 ms | Eyebrow rule | A 44 px cyan rule extends from the left; the kicker text is already legible |
| 700 → 1150 ms | Line 1 — "Bridging" | Rises 108 % from behind a clipping edge, 1 s, `cubic-bezier(.16,.84,.28,1)` |
| 790 → 1240 ms | Line 2 — "languages." | Same, 90 ms later |
| 880 → 1330 ms | Line 3 — "Connecting the world." | Same, in the editorial italic; the serif gives the last line a different weight of voice |
| 1050 → 1600 ms | Lede + CTAs | Fade and rise 14 px |
| 1150 → 2330 ms | Workspace panel | Arrives from 28 px below, settling from a 5° X / 3° Z tilt — the only depth cue in the hero |
| 1250 → 1900 ms | Panel contents | Three segment rows boot one at a time, 70 ms apart |
| 2600 ms | Settled | Everything at rest. Only the ambient wash continues |

**Why this order.** Type first, product second. The headline is the argument; the
panel is the evidence. A reader who leaves after one second has still read the
claim.

**The wash.** A single radial gradient drifts 1.2 % over 26 s, alternating. It is
`aria-hidden`, one compositor layer, and the *only* continuous motion in the hero.
The previous version had a self-drawing lattice plus four travelling packets —
precisely the "generic glowing particles" the owner asked us to stop doing.

---

## Act 2 — The product showcase (prototype: built)

One workspace, five labelled states, in the real workflow order. This is the
Dropbox Dash lesson applied honestly: the product is demonstrated by *one
interface that changes*, with the change named on screen.

| State | Demonstrates | Why it is in the story |
|---|---|---|
| **Segment** | Source file broken into segments, each matched to TM and term base | Establishes that the tool understands a document, not a sentence |
| **Translate** | Target text appearing against a matched source | The core act |
| **Review** | A term-base match held in review, with the term that produced it shown | Shows the *judgement* boundary — a machine match is not an approval |
| **QA** | Findings listed as pass/warn across the assembled document | Shows that quality is checked at document level, where real failures live |
| **Deliver** | A delivery record: package, reviewer, QA pass, window | Ends on evidence, not on a celebration |

**Control model**

- Advances every 3.4 s, **only while at least 35 % of the stage is on screen**.
- Pauses on hover and on keyboard focus, so reading is never interrupted.
- A permanent Pause/Play control — not hover-revealed. Everyone gets the control;
  reduced-motion users are not a special case to be handled separately.
- Under `prefers-reduced-motion` it starts paused, and the stage stays fully
  navigable by keyboard. Verified: 0 running animations, 0 hidden content.

**Transition.** The incoming scene rises 10 px and fades over 420 ms. Short and
small, because the *content change* is the message; the movement is only the
connective tissue.

---

## Act 3 — The full page (not built; specified)

The prototype covers the hero and the showcase. A full implementation extends the
same vocabulary across the page. This is what it would add.

### Scroll-linked section progress

Each major section publishes `--vc-p` (0 → 1) for its own pass across the
viewport, written by `progress.ts` — already written and in the repo, using rAF
inside an IntersectionObserver rather than a scroll listener, so no main-thread
scroll work happens between sections.

What that value would drive, per section:

| Section | Scroll-linked behaviour |
|---|---|
| Relationship strip (ANP → TMU → VeritasCAT) | The connecting rule between the three institutions draws as the strip crosses the viewport — a line, not a particle effect |
| Three offerings | Each offering's index numeral and rule arrive as it enters; the ledger rows do not stagger against each other, because they are not a sequence |
| Capabilities | The illustrated capability currently in view gains emphasis; the others recede. One at a time, never all pulsing |
| Workflow | The five stages fill in order as the reader scrolls, so the path is *drawn* by reading |
| Quality & evidence | The evidence sheet is static. It is a document; documents do not animate |
| Languages | The Dari and Pashto specimens reveal with their own direction, so the reader sees the bidi behaviour rather than being told about it |

### Spatial depth

Depth comes from **scale and translation of layered planes at small amplitude**
(≤ 24 px, ≤ 4 % scale), applied to the hero only. No parallax on text, ever — text
that moves at a different rate from its own background is a legibility problem.

A 3D scene was evaluated and rejected: 190.5 kB gzip for the core alone
(measured), continuous rendering, a WebGL fallback path, and the only visual it
would buy is a rotating globe — which is both the "generic" imagery we were told
to avoid and a weaker metaphor than a document-and-language graph.

### Typography choreography

Line masks (built) at section headings, but **only** at the three moments that
deserve them: hero, the two-product close, and one editorial interruption. If
every heading masks, the technique becomes the page's texture instead of its
punctuation.

### Navigation

The header stays static. A header that animates on every scroll direction is
movement without meaning, and it competes with the hero for the first second. The
one allowed behaviour: the current section's name appears in the header once the
hero has left, then leaves again — a quiet orientation aid, not a bar to watch.

---

## What is deliberately not here

| Rejected | Why |
|---|---|
| Scroll hijacking / pinned scenes | The brief forbids it; it also breaks the back button, keyboard paging and screen-reader navigation |
| Per-character text splitting | Fragments words for assistive tech and search; needs `aria-label` repair; reads as playful |
| Sound | Out of scope for an enterprise page; hostile to accessibility expectations |
| Custom cursor | No functional gain; hides the OS affordance |
| Infinite marquees of logos | We have no customers to show and inventing them is banned |
| Bouncing / pulsing controls | Nothing on the page should demand attention twice |
| Animated gradients as a substitute for design | A gradient is only allowed as light on a surface, never as the composition |
| Canvas / WebGL | See the technology evaluation |

---

## Timing and easing vocabulary

| Token | Value | Used for |
|---|---|---|
| `--vc-ease-out` | `cubic-bezier(.16,.84,.28,1)` | Everything that enters. Decelerating; arrives and stops |
| `--vc-ease-in-out` | `cubic-bezier(.4,0,.2,1)` | Ambient drift and colour transitions only |
| Line rise | 1000 ms | The slowest thing on the page, because it is the largest |
| Copy in | 820 ms | |
| Panel arrive | 1180 ms | |
| Row boot | 440 ms | |
| Scene transition | 420 ms | |
| Micro (hover, focus) | 160 ms | |

Nothing on the page is faster than 160 ms or slower than 1 s except the line rise
and the ambient wash. A uniform, slow-ish tempo is what reads as "considered";
mixed fast-and-slow is what reads as busy.

---

## Accessibility contract

1. `prefers-reduced-motion: reduce` → no running animations, no autoplay, no
   hidden content. Measured, not assumed: `document.getAnimations()` returns 0
   running at 1440 and 390.
2. Every animated surface is legible at rest — the mask's clipping box contains a
   line that has already been sized to fit, and at ≤ 640 px the headline is
   authored as three lines so no clipping box ever holds a wrapping line.
3. The showcase is a real tablist: arrow-key navigable, `aria-selected`,
   `aria-controls`, and each panel is labelled by its tab.
4. The Pause control is `aria-pressed` and permanently visible.
5. No animation conveys information that is not also present as text.

---

## Performance contract

| Item | Budget | Prototype actual |
|---|---|---|
| New JS dependency | none | none — 0 kB |
| Animated properties | `transform`, `opacity`, `clip-path` | as listed; the mask is `transform`, the wash is `transform` + one gradient |
| Continuous animations | ≤ 1 per section, ≤ 1 page-wide | 1 (the hero wash) |
| Scroll listeners | 0 | 0 (rAF inside an observer) |
| Off-screen work | none | autoplay and progress stop when out of view |
| CLS | 0 | nothing animates layout |

---

## Status against the owner's requirements

| Requirement | Status |
|---|---|
| Cinematic hero animation | **Built** — masked type, panel arrival, boot sequence |
| Coordinated product demonstration | **Built** — five states, one workspace |
| Scroll-driven visual storytelling | **Engine written** (`progress.ts`), applied to no section yet |
| Spatial depth / layered transitions | **Built** at hero scale; no full-page parallax |
| Choreographed typography | **Built** for the hero only |
| Meaningful interface state changes | **Built** |
| Sophisticated navigation | **Not built** — specified above |
| Transitions between business offerings | **Not built** — specified above |
