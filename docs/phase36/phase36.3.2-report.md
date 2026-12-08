# Phase 36.3.2 — Real Motion Design and Interactive Prototype

The owner judged 36.3.1's motion insufficient: small floating elements, subtle
reveals, basic interface animation. This phase studies real motion-led sites,
evaluates the technology, and builds a working prototype of the two places that
matter — the hero and the product showcase.

**Not merged. Production unchanged. Phase 36.4 not started.**

| | |
|---|---|
| Branch | `arena/4edcb439-vertias-cat-new` |
| Base | `c3e057a` |
| Prototype route | `/home/prototype` (unlinked, `noindex`, prerendered) |

---

## 0. What I could and could not study — read this first

The brief asks for inspection of live behaviour. **I could not render any of the
four reference sites.** This sandbox reaches an allowlist of hosts; the three
motion-led domains return HTTP 000, and the fetch tool returns text only.

So: I inspected their **live DOM**, which is far more revealing than screenshots
for this purpose and is how the techniques below were actually identified. I did
**not** observe their motion timing, and I have not described it as though I had.
`motion-research-36.3.2.md` marks every claim as observed / inferred / not
established.

What the DOM proved is still decisive, and it is in §1.

---

## 1. Research findings (full detail: `motion-research-36.3.2.md`)

| Reference | What the DOM proves about its motion |
|---|---|
| **Aether1** | Headlines are built from masked line fragments separated by mid-phrase breaks — a **line-mask reveal**. A persistent bracketed HUD (`[ EQualifier ]`, `[ 014 ]`) is **interface-as-navigation**. Very few content nodes: the motion lives in type and one object. |
| **Fight or Flight** | **Per-character splitting** throughout (every letter in its own element, `<br/>`-separated), an explicit "S c r o l l d o w n" cue, **counters emitted as `0 (+)`** with the value injected later, and a client wall **duplicated five times** in the DOM — an infinite marquee. |
| **Dropbox Dash** | The product is demonstrated as **one interface with four labelled states** (`Find / Answer / Organize / Share`, each with its own `#w-tabs-…-pane` anchor and its own product visual). Plus a duplicated connector ribbon. |
| **RWS** | Dark hero, three product pillars, logo wall, proof mosaic. **Not animation-led** — it is proof-led, and its immediacy comes from named customers we cannot show. A structural reference only. |

### The diagnosis this produced

All three motion-led sites are sophisticated for the same reason: **one
coordinated sequence**, not many small independent ones. Aether1 holds one object
across a long scroll; Fight or Flight builds a hero timeline and then one
scroll-scoped timeline per section; Dash changes the state of a single workspace.

36.3.1 did the opposite — ~67 unrelated rises, one 6-beat hero entrance, and a
self-drawing decoration. That is why it read as static *despite* having animation.
**The owner's diagnosis was correct and the cause is architectural, not a matter
of turning the volume up.**

### Adopted, and rejected

| Adopted | From | Rejected | Why |
|---|---|---|---|
| Line-mask typography | Aether1, FoF | Per-character splitting | Fragments words for assistive tech and search; reads as playful |
| One workspace, labelled states | Dash | Duplicated client marquees | We have no customers to show; inventing them is banned |
| Count-ups on evidence figures | FoF | Sound, custom cursor | No functional gain; hostile to accessibility |
| Depth at ≤ 20 px | Aether1 | Bracketed sci-fi HUD | Fights the institutional identity |
| Section numbering | Aether1 | Pinning that traps the scroll | Brief forbids it; breaks back button and keyboard paging |

---

## 2. Technology evaluation (full detail: `motion-technology-36.3.2.md`)

Measured with `esbuild --bundle --minify`, not estimated:

| Candidate | Minified | **Gzip** |
|---|---|---|
| GSAP + ScrollTrigger | 115,759 B | **45,435 B** |
| Three.js core only | 749,428 B | **190,509 B** |
| Rive | WASM runtime + per-file `.riv` | not comparable |
| **Chosen: extend existing CSS + observer** | — | **0 B of new dependency** |

**Recommendation: add no animation library.** The two things this page needs from
GSAP — coordinated timelines and a scroll-linked value — are ~100 lines against
primitives the repo already has, already tests, and already gates on reduced
motion. Three.js was rejected on visual-benefit grounds rather than weight: 190 kB
to draw a rotating globe is both the "generic" imagery the owner banned and a
weaker metaphor than a document-and-language graph. Rive was rejected because
nothing on this project could edit a `.riv` file — it would be a black box in a
codebase that has none.

The report states the condition that would reverse this: **if a later phase needs
pinned multi-scene scrubbed storytelling across a whole page**, hand-written scroll
math stops being honest and GSAP becomes correct. That is a 36.4+ decision.

---

## 3. What was built

### 3.1 Hero — `PrototypeHero.tsx`, `.hp-hero2`

A single scheduled sequence, not thirty independent ones. 2.6 s, once.

| t | Beat |
|---|---|
| 0 → 700 ms | Eyebrow rule extends from the left |
| 700 ms | Line 1 "Bridging" rises 108 % from behind a clip edge, 1 s |
| 790 ms | Line 2 "languages." |
| 880 ms | Line 3 "Connecting the world." — the editorial italic, a different voice |
| 1050 ms | Lede + CTAs fade and rise 14 px |
| 1150 ms | Workspace panel arrives from 28 px below, settling from a 5° tilt |
| 1250 ms | Panel's three segment rows boot, 70 ms apart |

**Measured, not assumed** (`hero-trace.cjs`): line transform `+97.5 px → +3.6 → +0.2
→ 0`; panel opacity `0 → 0.60 → 0.91 → 0.98 → 1`; row opacity `0 → 0.74 → 1`.

**Depth** is one panel settle plus a scroll-linked `--vc-p`. Amplitudes are under
20 px on purpose: depth you can measure reads as parallax theatre, depth you can
only feel reads as space. No text moves relative to its own background.

**The wash** is a single radial drifting 1.2 % over 26 s — the only continuous
animation in the hero. This replaces the self-drawing lattice and four travelling
packets, which were exactly the "generic glowing particles" the owner rejected.

### 3.2 Product showcase — `ShowcaseStage`

One workspace, five labelled states in real workflow order: **Segment → Translate
→ Review → QA → Deliver**. Each state is a legible static frame; the transition is
420 ms and carries no information by itself.

Control model, all verified:

- Advances every 3.4 s **only while ≥ 35 % is on screen** (IntersectionObserver).
- Pauses on hover and on keyboard focus.
- A **permanent** Pause/Play control with `aria-pressed` — motion the reader cannot
  stop is the thing reduced motion protects against, so everyone gets the control.
- Reduced motion starts it paused; all five states remain selectable.
- A real tablist: `role="tab"`/`tabpanel`, `aria-selected`, `aria-controls`,
  labelled panels.

### 3.3 Scroll-linked engine — `progress.ts`

Publishes `--vc-p` (0 → 1) per section. Passive `scroll` listener + rAF coalescing,
gated by an IntersectionObserver so no per-frame work happens while no tracked
section is near.

**This is the one place the phase deviates from the 36.2 "no scroll listener" rule,
so it is stated rather than buried.** The first version used an observer alone and
produced a value that was set once and then **frozen** — an IntersectionObserver
fires on threshold crossings, not continuously. Measured: `--vc-p` stuck at 0.460
across 0–800 px of scroll. The listener is passive, coalesced to one measurement
per frame, and inactive out of range. The original rule still holds where it was
written: `HomePage.tsx` attaches no scroll listener.

---

## 4. Verification

All numbers from the **final build**, served by a static server that serves
prerendered HTML (see §6 for why that distinction matters).

| Gate | Result |
|---|---|
| `npx tsc --noEmit` | **0 errors** |
| Full vitest | **487 passed, 3 skipped** (490) — 37 files pass, 1 skipped |
| Production build | PASS — **38 pages** prerendered, indexing DISABLED |
| axe (reduced motion, cache bypassed) | **0 violations** at 1440 and 390 |
| Overflow | **0** at 320 / 375 / 390 / 768 / 1024 / 1440 / 1920 |
| Console errors | **0** |
| Reduced motion | **0 running animations**, **0 hidden content**, autoplay held at `segment` after 4 s |
| No JavaScript | **HTTP 200, 3,218 chars, h1 renders** |
| Mobile | 390 and 768: 3 authored lines, no overflow, tabs reachable |
| Autoplay | Reached 4 of 5 states in a 10 s sample (the 5th needs the full cycle); pause control **held** |
| Scroll-linked | `--vc-p` 0.460 → 0.572 → 0.683 → 0.795 → 0.906 across 0→800 px; reduced motion pins at 1 |

### Performance (measured in headless Chromium at 1440×900)

| Metric | Value |
|---|---|
| Long tasks during entrance | **0** |
| Cumulative layout shift | **0** |
| DOMContentLoaded / load | 70 ms / 111 ms |
| Script / layout / style (3 s window) | 36 ms / 38 ms / 30 ms |
| Animations running at rest | **1** (`hp-wash-drift`) |
| Transfer for the prototype document | 18 kB |
| CSS bundle | 193.8 kB (32.2 kB gzip) |
| **New JS dependency** | **none — 0 kB** |

---

## 5. Defects found and fixed during the work

These were found by measuring, not by looking, and each one looked like "working
but subtle" from the outside:

1. **The scroll-progress engine matched nothing.** `querySelectorAll` searches
   descendants only, and the hero was passed as the root. The value stayed at its
   CSS default, which is indistinguishable from a subtle effect. Found by reading
   the computed property, not by looking at the page.
2. **The progress value was frozen.** Observer-only design — see §3.3.
3. **The line mask collapsed on the first build.** The headline was in a half-width
   grid column, so the authored line wrapped inside its own clip box. Moved to full
   width and re-authored as three lines that each fit.
4. **"Fixing" that deleted the signature motion on mobile.** The ≤ 640 px rule
   released the mask entirely, removing the hero's choreography on the device where
   the hero *is* the experience. Re-authored as three short lines so the mask holds
   at 320 px, and a test now asserts the mask is not disabled at mobile.
5. **Nested `<main>` landmarks** — the prototype page wrapped content in a `<main>`
   inside the shell's `<main>`. Three axe violations, one cause.
6. **The confidence figure overlapped the translated text** at every width
   (absolutely positioned over it). Moved into flow on the badge row.
7. **A duplicated disclaimer** — `SYNTHETIC_NOTE` already ends in a full stop, so
   appending another sentence repeated "synthetic" twice in one line.
8. **Two of five states had no scene.** `Translate` and `Deliver` both fell
   through to the delivery record, so a tab the page advertised showed the wrong
   content. Nothing failed — it looked correct unless you clicked every tab. Found
   by reading the contact sheet, fixed with a real Translate scene, and guarded by
   a test that asserts five distinct scene titles.
9. **My own test was wrong** — it banned `/live (product|session|demo)/i` and then
   failed on the page's own *disclaimer* ("not a live session"). The ban was
   narrowed to affirmations. A test that fails on honesty is a bad test.

---

## 6. The prerender trap worth recording

`vite preview` served `/home/prototype` as the **909-byte SPA shell**, not the
18.5 kB prerendered document, because it applied SPA fallback to the directory
path. A first pass at the no-JS gate therefore reported **0 characters** and looked
like a catastrophic regression.

The page was fine. `dist/home/prototype/index.html` existed and contained the
headline; a plain static server returns it at 18,507 bytes. **Any prerender or
no-JS verification must be run against a server that serves directory paths
statically** — `vite preview` is not that server. This is the same class of error
as the cached-stylesheet problem in 36.3.1: the harness was measuring itself.

---

## 7. Status against the brief

| Requirement | Status |
|---|---|
| Motion reference research | **Done** — DOM-level, with evidence limits stated |
| Motion storyboard | **Done** — `motion-storyboard-36.3.2.md`, built vs specified marked |
| Technology evaluation | **Done** — measured bundle costs, recommendation with a reversal condition |
| Working animated hero prototype | **Done** — `/home/prototype` |
| Working product showcase prototype | **Done** — five states, stoppable |
| Motion evidence (not just static shots) | **Done** — 6-frame hero contact sheet, 4 state frames, dense timing trace |
| Desktop + mobile verification | **Done** — 1440 / 1024 / 768 / 390 / 320 |
| Reduced-motion verification | **Done** — 0 animations, 0 hidden, autoplay held |
| Performance measurements | **Done** — 0 long tasks, CLS 0, 18 kB, +0 kB dependency |
| Branch / commit / preview | §8 |

### Not built, and specified instead

Scroll-linked choreography across the *rest* of the page, section transitions
between the business offerings, and animated navigation. The storyboard specifies
each; none is claimed as done. The engine for them exists and is verified.

---

## 8. Branch, commit, preview

| | |
|---|---|
| Branch | `arena/4edcb439-vertias-cat-new` |
| Commit | `14b87ab811bed4d148a4623efc1cd92be6112e8f` |
| Base | `c3e057a` |
| Cloudflare Pages check | ✅ **Deploy successful** |
| Preview URL | `https://524f09e7.tmu-cat-staging-frontend.pages.dev` |
| Branch preview URL | `https://arena-4edcb439-vertias-cat-n.tmu-cat-staging-frontend.pages.dev` |
| **Prototype on the preview** | `…/home/prototype/` — **note the trailing path** |
| Merged | **No** |
| Production changed | **No** |

### The hosted prototype was not visually verified

Both preview URLs were requested from this sandbox and returned **HTTP 000**
(connection blocked — the sandbox reaches an allowlist of hosts only). No
screenshot, axe run, or timing trace in this document comes from the hosted
deployment. Every number in §4 is from a **local production build of `14b87ab`,
served by a static server**.

The deploy itself is confirmed by the Cloudflare check run, not by observation.
Treat the hosted rendering as unverified until someone opens it.

**If the hosted prototype appears blank or shows only a header**, that is almost
certainly the SPA-fallback issue from §6 rather than a rendering fault — open the
URL with the trailing slash, and if it still falls back, the host is not serving
`home/prototype/index.html` for that path.

## 9. Honest limitations

- **No reference site was viewed rendering.** Comparisons in §1 are from live DOM,
  and the report says so rather than implying a visual study.
- **axe is a screening tool, not WCAG conformance.** No screen-reader testing was
  performed (no NVDA/JAWS/VoiceOver). No formal audit.
- **The prototype is unlinked and `noindex`.** It is a review artefact; it is not
  part of the public information architecture and must be removed or promoted
  deliberately.
- **`/home/prototype` adds a 38th route** to an inventory that tests asserted at 37.
  Two tests were updated with the reason; that is a real change to the site's
  surface, made for review, and reversible.
- **The scroll listener is a deviation** from the 36.2 rule, argued in §3.3. If the
  owner prefers the original rule absolutely, the depth effect goes and the hero
  keeps its entrance choreography — that is a one-line change.
- **Two 3.4 s cycles were not observed end to end**; the autoplay test sampled 10 s
  and saw four of five states. The fifth is reachable and was verified by direct
  navigation, not by watching the loop return to it.
