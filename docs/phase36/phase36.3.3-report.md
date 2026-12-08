# Phase 36.3.3 — Full Homepage Motion Experience

**Branch** `arena/4edcb439-vertias-cat-new` · **Base** `7098fbfcbdb1350b6ba529162080dd1368ed7a18` (`main`)
**Status** complete on branch, **not merged**, no production deployment.

---

## 0. Evidence limits — read this first

Everything below was measured in a headless Chromium against the **built, prerendered**
output served by `python3 -m http.server` from `frontend/dist` (the only server that
resolves the prerendered `dist/home.html` correctly; `vite preview` and `serve -s` both
return the 909-byte SPA shell and would have made the no-JS checks meaningless).

- **Verified by measurement or by looking at a capture:** every number in §5, §6 and §7,
  and every screenshot in `docs/phase36/screens/36.3.3/`.
- **NOT verified:** the hosted Cloudflare preview. The deploy **succeeded** —
  Cloudflare Pages check on `9535b44` is `completed / success` — but both preview hostnames
  return **HTTP 000** from this sandbox (no outbound route to them), so the **deployed
  rendering of this branch is not visually confirmed**. The local production build is what
  every number and capture here reflects.

  Preview: `https://3b65b48a.tmu-cat-staging-frontend.pages.dev`
  Branch preview: `https://arena-4edcb439-vertias-cat-n.tmu-cat-staging-frontend.pages.dev`
  Homepage path on both: `/home`
- Recordings: no animated capture (GIF/video) was produced. The mask entrance was instead
  verified by **sampling computed transforms over time** (§4.1), which is a stronger
  artefact than a GIF but is not the same as watching it. Motion is proven by sampled
  values and multi-frame stills, not by a video file.

---

## 1. What the audit found

Full audit and the section-by-section plan are in
[`phase36.3.3-audit.md`](./phase36.3.3-audit.md). Summary of the starting state at `bf2e967`:

| Property | Count |
|---|---|
| `HomePage.tsx` | 1,307 lines, 13 sections |
| `data-reveal` | 44 |
| `data-seq` | 7 |
| `data-ambient` | 5 |
| `data-meet` | 6 |
| **`data-progress`** | **0** |

The 36.3.2 scroll engine (`progress.ts`) worked, but was wired to the **prototype route only**.
The homepage did not import `PrototypeHero`, `ShowcaseWindow` or `MaskedLines` at all
(grep: zero hits). Its motion was the 36.3 reveal system — fade-and-rise on approach —
repeated 44 times, plus ambient drift. That is precisely the "static marketing sections
with occasional fade-ins" the brief rules out.

The single largest gap was `hp-show`: one **static** product preview plus two static asides,
with no state machine and no demonstration of the five workflow activities.

---

## 2. Technology decision — no library added

| Candidate | Measured cost | Verdict |
|---|---|---|
| GSAP + ScrollTrigger | 45,435 B gzip | rejected — see below |
| Three.js (core) | 190,509 B gzip | rejected |
| Rive / Framer Motion | not installed | rejected |

The page needed exactly one capability the platform already had: **a 0→1 value tracking how
far a section has travelled**, plus CSS that maps it. `progress.ts` already did this
correctly (passive `scroll` + `resize`, rAF-coalesced, gated by an `IntersectionObserver`,
self-matching root, 3-decimal `--vc-p`, `prefersReducedMotion` returning a no-op). Adding
GSAP would have cost **+45 kB gzip** to replace ~40 lines that were already shipped, tested
and measured. **New JavaScript dependencies: 0.** `package.json` dependencies are unchanged
(5, all pre-existing).

**CSS cost:** 202,628 B / **33,443 B gzip**, against 193,818 B / 32,222 B at 36.3.2 —
**+8,810 B raw, +1,221 B gzip**.

---

## 3. Architectural decisions

1. **Reuse over rewrite.** `MaskedLines` and `ShowcaseStage` were promoted from the verified
   36.3.2 prototype into the homepage. Nothing that worked was replaced to look busy.
2. **One engine, many sections.** Every scroll-linked section attaches `setupScrollProgress`
   to its own root and publishes `--vc-p`. CSS consumes it. No section gets its own timer,
   its own listener, or its own animation loop.
3. **`HomePage.tsx` attaches no scroll listener.** The listener lives in `progress.ts`. The
   existing file-scoped contract test for this still passes.
4. **Default to complete.** `--vc-p` falls back to `1` in CSS, so reduced motion, no JS, or
   an engine failure all render the finished state rather than a blank one.
5. **Off-screen animation is parked, not just dimmed.** `motion.ts` already lowered
   `--vc-ambient-level` for off-screen sections; it now also sets
   `data-anim-state="paused"`, and CSS parks `animation-play-state` on the page's own
   ambient sections. No new observer.

---

## 4. Section-by-section

### 4.1 Hero — masked type and the booting workspace *(signature)*

The headline now rises **inside per-line clipping boxes** (`MaskedLines`), replacing a
static two-line `h1`. The `hp-hero__title` / `hp-hero__line--em` selectors are preserved and
the mask sits *inside* them, so the typography contract still holds.

Measured entrance (1440×900, sampled from `getComputedStyle`):

```
 266ms  lines at y=99, 99, 110   animation running @0ms
 626ms  lines at y=40, 66, 110   @167ms
 854ms  lines at y=12, 19,  33   @400ms
1435ms  lines at y= 0,  0,   1   @967ms
1548ms  finished
```

Stagger is 0 / 167 / 283 ms. The panel sits 18 px low and 1 % small and settles as the
reader scrolls (`translate` 10.5 px → 3.3 px as `--vc-p` goes 0.413 → 0.814), and the wash
drifts −14 px. All under 20 px: depth you can measure reads as parallax theatre.

**A defect fixed here:** at 1440 the whole hero was 1,096 px tall and the workspace panel
settled 9 px past the fold, reading as clipped — the exact fault 36.3 had fixed and this
change reintroduced by raising the type scale. Padding was retuned; the panel now ends at
877 px against a 900 px viewport.

### 4.2 Institutional chain — the connector draws *(storytelling)*

ANP → TMU → VeritasCAT. Each connector rule scales from its origin and its terminal dot
fades in behind it, second node lagging the first. Measured:

| `--vc-p` | link 1 | link 2 | dot 1 | dot 2 |
|---|---|---|---|---|
| 0.154 | 0 | 0 | 0 | 0 |
| 0.513 | 0.50 | 0.25 | 0.40 | 0.15 |
| 1.000 | 1.00 | 0.98 | 1.00 | 0.88 |

Two visual faults found by looking at the capture and then fixed by measurement:
the connector was **outside the captured column** and, worse, sat **25 px above the index
baseline**, so the chain read as a loose rule floating over prose rather than a link
between nodes. Position is now measured (25 px, on the index baseline), the rule runs the
full gutter at 2 px with a cyan lead-in, and the dot has a surface ring.

### 4.3 Three offerings — one system, three tempos *(signature)*

Not three pricing cards: they remain full-width ruled **rows**, each with its own object.
What changed is that each object now moves in the manner of the thing it depicts, driven
off the section's `--vc-p`:

- **console** — segment bars fill in sequence (streaming workspace)
- **paper** — project-sheet rows type in, then the stamp lands oversized and settles
- **split** — the seam closes outward (two halves meeting)

### 4.4 Showcase — five states, one workspace *(signature)*

The static preview was replaced with `ShowcaseStage`. All five states are real and distinct;
a regression test asserts five distinct scene titles:

```
Segment the source document
Translate with the memory in front of you
Review against the term base
Automated QA findings
Delivery record
```

The Translate scene did not exist in the prototype until the late 36.3.2 fix; it now shows a
populated source/target pair with memory provenance. The stage has a **pause control**,
pauses on hover and focus, stops off-screen, and advances regardless of JS.

### 4.5 Workflow — the spine fills *(storytelling)*

A fill is drawn **on the existing 1 px spine** rather than as a second track, so progress
reads as the same line charging. Each marker is stamped with a cyan ring as the fill passes
it, staggered one at a time. Still no scroll hijacking: the reader scrolls, the record
catches up.

### 4.6 Quality — findings resolve in order *(storytelling)*

Critical → major → minor, the order a review handles them. Rows rise and their rule draws;
the evaluation bars measure out against the same value.

**A defect fixed here:** the first implementation animated the rows with `opacity: 0.35`.
axe flagged it serious on both viewports — the text the section exists to make authoritative
was the hardest text on the page to read, for exactly as long as it was being read.
Contrast is now constant; only position animates.

### 4.7 Language and direction — a real RTL control *(storytelling)*

The three script specimens were already genuine (real Dari and Pashto, `dir="rtl"`,
`bdi` isolation, Noto Sans Arabic via `unicode-range`). What was missing was direction as a
*demonstration*: a new **Direction** control flips one real Dari sentence between RTL and LTR.
The window uses logical properties only, so changing `dir` is the entire interaction.

Verified by geometry, not by eye: the direction tag moves from x=1043 to x=1224, alignment
goes `right` → `start`, `aria-pressed` swaps, and the Noto Arabic file is actually fetched
(`noto-sans-arabic-arabic-wght-normal.woff2` in the response log).

**Two bidi defects found and fixed here:** the readout reordered to
`segments · 38% leverage 412 · fa-AF`, and a `←` between an LTR chip and an RTL sentence is
directionally ambiguous. The readout is now one isolated Latin run; the arrow is gone.

### 4.8 Close — composed arrival *(signature)*

The field rises 40 px, the headline settles 0.96 → 1, the two primary pathways arrive
together and the lighter third route follows once they have landed. Pathway clarity is
untouched: platform and services remain the two primary actions.

### 4.9 Sections left alone, deliberately

`hp-caps`, `hp-svc`, `hp-ind`, `hp-found`, `hp-res` already carry the reveal system and, in
Capabilities' case, a sticky board. They were not given scroll-linked motion because that
motion would explain nothing — the brief's rule is that every motion must explain, reveal,
connect, demonstrate or guide. Their reveal counts are recorded in §7.

---

## 5. Results

| Gate | Result |
|---|---|
| `tsc --noEmit` | **0 errors** |
| vitest | **487 passed / 3 skipped (490)** |
| Production build | success, **38 pages** prerendered |
| axe (wcag2a/aa, wcag21a/aa) @1440 | **0 violations** |
| axe @390 | **0 violations** |
| Horizontal overflow @1440/1920/768/390/375/320 | **0** at every width |
| Console errors (full scroll) | **0** |
| Reduced motion @1440 and @390 | **0 running, 0 hidden**, masks released |
| Keyboard | tab reaches the direction control, focus ring `solid 2px`, `Enter` flips direction |
| Touch | stage tabs and pause control operable; verified at 390 with `hasTouch` |
| No-JS prerender | 101,029 B, `<h1>` present, text contains "Bridging languages. Connecting the world." |
| `HomePage.tsx` scroll listeners | **none** (contract test) |
| CSS | 202,628 B / **33,443 B gzip** (+8,810 B / +1,221 B gzip vs 36.3.2) |
| New JS dependencies | **0** |
| CLS | **0** |
| Long tasks (full-page scroll) | **0**, max 0 ms |
| Animations running off-screen | **0** (was 9) |

### Contrast work

Three real contrast failures were introduced by this phase and fixed by measurement:

| Element | Before | Cause | After |
|---|---|---|---|
| Stage tabs (inactive) | **1.57:1** | dark-surface text cascade claimed a light panel | 4.94 / 6.03:1 |
| Quality findings | ~3:1 | opacity 0.35 during reveal | unchanged text, position-only reveal |
| Direction tag | **1.6:1** | slate ink on cyan fill | outlined chip, ~6.5:1 |

The stage and the direction window now declare their surface boundary correctly, which is
what the design system's cascade expects; the two cases where the surface was genuinely dark
were fixed by using the darker surface's own established pattern (outline + light ink)
instead of escalating specificity against a global rule.

---

## 6. Defects found during verification

1. **Hero masked no-whitespace text.** The mask rendered each line as its own clipped block
   with no separator, so text content, the prerender and screen readers all received
   `"Bridginglanguages.Connecting the world."` Fixed in `MaskedLines` with a load-bearing
   trailing space. A prototype test had **encoded the broken string as expected behaviour**;
   that expectation was corrected.
2. **Hero cropped at the fold** at 1440 (panel ended at 899 px, read as clipped). Retuned.
3. **`--vc-blue-bright` does not exist** in the design system. The workflow fill gradient
   silently resolved to `none`. A CSS variable audit now fails loudly on invented tokens;
   two more (`--vc-amber-soft`, `--vc-text-on-dark-faint`) were caught the same way.
4. **Nested `clamp()` inside `color-mix()`** invalidates the whole declaration silently —
   this is how the workflow markers rendered with **no background at all**. Replaced with
   opacity-only layers.
5. **Workflow markers washed out** (the visible symptom of 3 and 4).
6. **Axe: inactive stage tabs at 1.57:1** — invisible text.
7. **Axe: findings dimmed to ~3:1** by this phase's own reveal.
8. **Axe: direction tag at 1.6:1.**
9. **Perpetual off-screen animation** — 8 network packets + 1 ambient breath kept running
   after the reader scrolled a full page past the hero. Now 0.
10. **Institutional connector off its baseline** and nearly invisible at page scale.
11. **Bidi reordering** in the direction demo readout, and an ambiguous arrow glyph.
12. **`.hp-show__frame` → `.hp-show__stage`** broke a composition guard; the guard was
    re-anchored on the new primitive rather than deleted.

---

## 7. Motion inventory after this phase

| Section | Mechanism |
|---|---|
| `.hp-hero` | `data-progress` + mask + `data-seq` (6) + ambient |
| `.hp-rel` | `data-progress` + reveal (5) + ambient |
| `#offerings` | `data-progress` + reveal (4) |
| `.hp-show` | five-state stage + reveal (8) + ambient |
| `#capabilities` | reveal (9), sticky board |
| `#workflow` | `data-progress` + `data-meet` + reveal (2) |
| `#quality` | `data-progress` + reveal (4) |
| `#language` | reveal (7) + ambient + direction control |
| `#managed-services` | reveal (12) |
| `#industries` | reveal (9) |
| `#foundation` | `data-meet` + reveal (2) |
| `.hp-res` | reveal (4) |
| `.hp-close` | `data-progress` + ambient |

Every one of the 13 sections carries intended motion; none of it is a repeating fade-up.

---

## 8. Files changed

| File | Change |
|---|---|
| `frontend/src/public/pages/HomePage.tsx` | hero mask + progress, stage, offers/flow/quality/close progress, direction demo, synthetic-note classes |
| `frontend/src/public/home/PrototypeHero.tsx` | mask whitespace fix, `STAGE_LABELS`, labelled scene frame, synthetic stamp, light-surface boundary |
| `frontend/src/public/motion.ts` | parks ambient animation for off-screen sections |
| `frontend/src/public/site.template.css` | 543 lines: hero, chain, offerings, flow, quality, direction demo, close, parking |
| `frontend/src/public/site.css` | regenerated by `scripts/consolidate-css.py` (never hand-edited) |
| `frontend/src/test/phase31_homepage.test.tsx` | prerender contract now asserts rendered text |
| `frontend/src/test/phase36_3_homepage.test.tsx` | primitive re-anchored; labelling guard on the scene frame + stamp |
| `frontend/src/test/phase36_4_prototype.test.tsx` | mask text contract corrected to require real spaces |
| `docs/phase36/phase36.3.3-audit.md` | new — audit and plan |
| `docs/phase36/phase36.3.3-report.md` | this report |
| `docs/phase36/screens/36.3.3/` | 27 captures, 9.2 MB |

**No changes** to backend, APIs, DB, auth, SSO, authenticated workflows, environment
variables, Cloudflare settings, DNS, or any payment/registration/inquiry path. `/`, `/login`
and SSO behaviour are untouched; the homepage is still `/home`.

---

## 9. Known limitations

- **Hosted preview unverified** (HTTP 000 from the sandbox). Local production build only.
- **No video capture.** Entrance and scroll values are proven by sampled measurements and
  multi-frame stills, not a recording.
- **The direction demo is a control, not an autoplay.** Copyable text is the point, so it
  does not animate by itself; a reader who never clicks it sees only the RTL state.
- **Capabilities, Services, Industries, Foundation and Resources keep reveal-only motion.**
  This is a deliberate scope decision, not an oversight — see §4.9.
- **`--vc-p` is a read of scroll position, not a scrubbed timeline.** It is continuous and
  passive, but a reader who jumps (anchor link, find-in-page) sees sections at their correct
  value rather than animating to it.
- The mask is not released at narrow widths (per the 36.3.2 finding that releasing it deletes
  the signature motion on phones); the headline is authored in three short lines instead.

---

## 10. Delivery

| | |
|---|---|
| Branch | `arena/4edcb439-vertias-cat-new` |
| Starting commit | `7098fbfcbdb1350b6ba529162080dd1368ed7a18` |
| Previous HEAD | `bf2e967` |
| **Final commit** | **`9535b44`** (implementation + audit + report + evidence) |
| Pushed | yes, to the branch only |
| Cloudflare Pages | `completed / success` for `9535b44` |
| Merged | **no** |
| Production deployment | **none** |

## 11. Next step

Stop here for owner review. **Not merged. No production deployment. Phase 36.4 not started.**
