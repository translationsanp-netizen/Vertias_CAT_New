# Phase 36.2 — Design System & Motion Architecture

**Branch:** `arena/8e97f853-vertias-cat-new` · **Base:** `cff12e8` · **Status:** foundation complete, homepage deliberately not rebuilt.

Approved direction: **A — Institutional Ledger**, incorporating **B — Evidence-document storytelling**.

---

## 1. What changed, in one table

| | Before | After |
|---|---|---|
| Stylesheets | **5** (`public.css` + four phase layers) | **1** (`site.css`, generated from `site.template.css`) |
| Stylesheet bytes | 79,497 | 102,587 raw / **20.3 KB gzipped** |
| Hard-coded colours in rules | **248** occurrences, 62 distinct | **0** — all 230 colour declarations reference tokens |
| Tokens | 29 (all `--vc-*`, plus a shadowed duplicate block) | **84** named tokens + 109 exact palette values |
| Webfonts | **none** (`"Inter"` declared, silently fell back to system fonts) | 5 self-hosted variable faces; **62 KB** on the critical path |
| Motion | 1 keyframe, 11 transitions, no reveal system | 5-layer system, 0 scroll listeners, reduced-motion contract |
| RTL | none | logical properties, `ltr` isolation for identifiers, mirrored affordances |
| Evidence components | none | 6 primitives (`DeliveryRecord`, `QaFinding`, `ReviewStages`, `ProgressFigure`, `EvidenceDocument`, `RecordMark`) |
| Tests | 425 pass / 3 skip | **447 pass / 3 skip** |

The stylesheet got *larger* because it gained the type system, the evidence components, the motion
layer and the RTL foundations. The gzipped cost is **+3.6 KB**, and that removes the single biggest
quality gap on the site.

---

## 2. Stylesheet architecture

```
src/public/
  site.template.css   ← authored file: tokens, base, evidence components, RTL
  site.css            ← GENERATED: template + consolidated Phase 26–34 rules
  fonts.css           ← @font-face declarations
  motion.css          ← the five motion layers
scripts/consolidate-css.py   ← the generator (reads docs/phase36/before/ as its input)
```

`site.css` is generated rather than hand-written so the migration is **repeatable and auditable**:
`scripts/consolidate-css.py` reads the five archived originals from `docs/phase36/before/`, merges
them in cascade order, rewrites every colour to a token, and writes `site.css`. Re-running it
reproduces the file byte-for-byte.

### Why a generator and not a rewrite

Hand-retyping 79 KB of CSS across 37 routes invites silent regressions. The generator let me
verify the result *mechanically*: 38 routes × 3 widths × 24 computed properties, compared against
the pre-change build. That harness found six real defects the eye would not have caught — see §6.

### Token model

```
--vc-c02719a        exact palette value (one per distinct colour)
--vc-navy           semantic alias  → var(--vc-c183852)
--vc-text-muted     semantic alias for body/UI text
--vc-status-ok-*    product-UI states (never the cyan signal)
```

Palette and semantics are separate on purpose. A component asks for `--vc-navy`; the exact value
lives once. That is what "single authoritative token system" means here — and it is why the 62
distinct colours are now a *declared* palette rather than an accumulation.

### The public / application boundary

The two experiences share one document and one bundle. The application's `app.css` opened with bare
element selectors (`a { color: var(--blue-600) }`, `body`, `input`), which competed with public
rules on source order alone — the public site could inherit the app's link colour.

**Fix:** `app.css` is now wrapped in `@layer base`. Every rule in it sits *below every unlayered
rule at any specificity*. No selector inside `app.css` changed; the public site simply cannot be
reached by it any more, and the application keeps its own styling intact.

This was chosen after implementing and measuring three alternatives — a `.vc-public ` prefix, a
`:where(.vc-public)` prefix, and `.vc-public :where(sel)` — each of which changed rendered output
(worst case: 137,085 computed-style differences). The reasoning is recorded in
`scripts/consolidate-css.py` so it is not relitigated.

---

## 3. Typography

| Role | Face | Weight | Use |
|---|---|---|---|
| Display | **Sora** | 600 | h1–h2, hero, figures |
| Editorial | **Newsreader** | 400, roman + italic | one emphasised phrase per heading |
| Body / UI | **Instrument Sans** | 400–650 | everything else |
| Arabic | **Noto Sans Arabic** | 100–900 | `unicode-range`-scoped |

**Loading.** `font-display: swap` everywhere, so text is readable in the fallback immediately.
Newsreader (120 KB) and Noto Sans Arabic (162 KB) are *not preloaded* and are not fetched unless a
page renders editorial or Arabic text — verified: `/home`, `/platform` and `/commercial` each fetch
exactly two files, 63,744 B.

The two above-the-fold faces are preloaded with `<link rel="preload" as="font">`. This required
emitting fonts under a stable filename (`/assets/fonts/[name].woff2`) instead of a content hash:
the prerendered documents cannot know a hash. Fonts change rarely, so a stable name is also the
better caching behaviour.

**Measured:** `sora-latin-wght-normal.woff2` 33,652 B + `instrument-sans-latin-wght-normal.woff2`
30,092 B = **62 KB**, both HTTP 200, nothing failed.

**Licensing.** All five faces are SIL Open Font License 1.1, obtained from Fontsource
(`@fontsource-variable/{sora,instrument-sans,newsreader,noto-sans-arabic}` 5.3.0). OFL permits
self-hosting and redistribution.

**Coverage.** Sora, Instrument Sans and Newsreader ship the Fontsource `latin` subset
(U+0000-00FF plus typographic punctuation, arrows and currency). Arabic coverage comes from Noto
Sans Arabic's `arabic` subset, which includes the Presentation Forms blocks needed for correct
joining. Verified in a browser that Arabic glyphs render from the web font and not a fallback
(measured advance width differs from `sans-serif` by 11px at 40px, and `document.fonts.check`
returns true).

---

## 4. Motion architecture

`motion.css` + `motion.ts` (48 lines). Five layers:

| Layer | Implementation | Cost |
|---|---|---|
| 1 Ambient | CSS `background-position` + `opacity` drift, 18–22 s, opt-in per section via `data-ambient` | 0 JS, disabled < 640px |
| 2 Entrance | `IntersectionObserver` → `.vc-revealed`; animates **from** a transform | 1 observer, one-shot |
| 3 Product | `data-sweep` editorial QA band, 900 ms, once | 0 JS |
| 4 Interaction | 160 ms background/border/colour transitions; 1 px lift only where `hover: hover` | 0 JS |
| 5 Storytelling | `data-meet` (two columns converge), `data-settle` (seal settles), `.vc-track` (scroll-snap, keyboard operable) | 0 JS |

**Guarantees, each verified rather than asserted:**

- **No scroll listener.** The reveal system is a single `IntersectionObserver`. A source-level test
  asserts `motion.ts` contains no `addEventListener('scroll')` and no `onscroll`.
- **No motion-gated content.** Nothing is `opacity: 0` in a rule; the entrance animates *from*
  transparency via a keyframe. With reduced motion, with JS broken, or with the observer absent, the
  page is fully readable. Verified: 0 transparent elements at 1440 px, both with and without
  reduced motion.
- **Reduced motion.** The observer is never constructed; a CSS block forces
  `animation-duration: 0.01ms` and `scroll-behavior: auto`. Verified: `getAnimations()` returns 0.
- **No endless loops.** Ambient motion is bounded to opt-in background layers and disabled on
  mobile; no element in a reading column animates continuously. Verified: **0 animations running**
  after the page settles.
- **One-shot reveals.** The observer unobserves on fire; a test asserts the entrance cannot replay.
- **Keyboard.** Focus rings are two-colour (visible on light and dark), never animated; the
  horizontal track is focusable with a visible outline.

Durations: `90 / 160 / 220 / 420 / 820 ms`, house easing `cubic-bezier(.16,.84,.28,1)`, stagger cap
110 ms × 4 items.

---

## 5. Multilingual & RTL

Loading an Arabic font is not RTL support. What was actually built:

- **Logical properties** for the list markers and inline padding (`padding-inline-start`, not
  `padding-left`), so markers follow the text direction.
- **Direction-aware alignment** for both cases `dir="rtl"` can appear in: on `<html>`, or on a
  subtree. `:is(html[dir="rtl"] .vc-public, .vc-public [dir="rtl"])` covers both.
- **Letter-spacing → 0 for Arabic.** Tracking breaks cursive joins and renders words incorrectly.
  This is correctness, not preference.
- **Line height 1.85 for Arabic** — the Latin 1.45 clips diacritics on some faces.
- **`unicode-bidi: isolate` and `direction: ltr`** for project references, finding IDs and segment
  numbers. A Latin identifier inside an Arabic sentence otherwise reorders the surrounding
  punctuation. This is the most common mixed-script defect and it is invisible to a non-reader.
- **Mirrored directional icons only** (`.vc-icon-directional`, `.vc-link__arrow`) — a check or a seal
  must not flip.
- **Table alignment** mirrored for `th`/`td`.

**Verified** in a real browser against the production stylesheet, at 390 px, with `lang="ar" dir="rtl"`:
right-aligned text, `ltr` isolation on `PRJ-2481`, logical padding (20px inline-start, 0 on
padding-left), Arabic rendered from Noto, **zero horizontal overflow**. Dari and Pashto text render
correctly in the same stack. Screenshot: `docs/phase36/screens/rtl-mobile.png`.

Not done, and not claimed: the site's UI strings are still English only. This phase makes the
*system* capable of RTL; translating the chrome is a separate, authorised piece of work.

---

## 6. Defects found and fixed during the migration

Each was caught by the computed-style harness, not by eye.

1. **Serialiser broke every pseudo-class.** Rebuilding selectors produced `: hover` and `: :before`,
   invalidating 58 rules — every button variant, the nav and the focus ring. Fixed by repairing
   pseudo-class whitespace in the transform.
2. **Token block shadowed itself.** The old `.vc-public` token block was tokenised into
   `--vc-navy: var(--vc-navy)`, redefining every token as empty. Fixed by removing the superseded
   block instead of transforming it.
3. **Scoping changed the cascade.** Three scoping strategies each changed rendered output. Resolved
   with a cascade layer on the application instead of selector rewriting.
4. **`Inter` still won.** The phase-26 block re-declared `--vc-font-display: "Inter"` *after* the new
   tokens, silently restoring the old stack. Fixed by deleting the superseded declarations.
5. **Fonts were never requested.** `url("/fonts/…")` cannot be resolved by Vite's asset pipeline and
   `file://` comparison builds never loaded the stylesheet at all — the first "0 differences" result
   was two unstyled renders being compared. Fixed by moving fonts into `src/` and serving the
   comparison over HTTP.
6. **Stage connector ran ahead of its dot in RTL.** Flex places generated boxes first in RTL. Fixed
   with `order: 3`.

---

## 7. Quality gates — measured

| Gate | Result |
|---|---|
| Typecheck | pass |
| Production build | pass, 37 pages prerendered, indexing **DISABLED** |
| Test suite | **447 passed / 3 skipped** (was 425 / 3) |
| Horizontal overflow | **0** at 114 route × width combinations (360/768/1440) |
| Console errors | **0** across the same 114 |
| Accessibility screening (axe, WCAG 2.0/2.1/2.2 A+AA) | **0 violations** on all 37 public routes at 360 and 1440 |
| Reduced motion | observer not constructed; 0 animations; 0 transparent elements |
| Motion after settle | 0 running animations |
| Arabic / RTL | verified in-browser, 0 overflow (see §5) |
| Font loading | 2 files / 62 KB on the critical path; Arabic and Newsreader not fetched on Latin pages |
| Colour literals in rules | **0** |
| Public routes / `/` / `/login` / SSO | unchanged; `/` still the login entry (see §8) |

**One axe violation exists on `/`, and it is pre-existing and out of scope.** It is
`.login-security-note > span` at 3.03:1 on the **login screen**, which belongs to the authenticated
application, not the public site. It is present *identically* in the pre-change build (verified), and
Phase 36 is a public-frontend phase. It is recorded here rather than quietly fixed or quietly ignored.

**This is not a WCAG 2.2 AA conformance claim.** Automated screening is not conformance, and no
assistive-technology session was run. Phase 36.7 owns that.

---

## 8. Boundaries preserved

- **No route changed.** 37 public paths, same content, same business meaning.
- **`/` still boots the application** and redirects to `/login`; `/login`, SSO/OIDC and the
  authenticated shell are untouched apart from the cascade-layer wrapper, which does not change how
  they render (verified: `/` renders identically before and after at every width tested).
- **No indexing change.** `robots.txt` still `Disallow: /`; indexing requires both the owner flag
  and a canonical origin.
- **No analytics, pixels, third-party requests or new network calls.** Fonts are self-hosted.
- **No backend, database, API, payment, registration or inquiry changes.** Frontend only.
- **No new runtime dependency.** The motion system is hand-written; fonts are files, not packages.

---

## 9. What Phase 36.3 inherits

- The token vocabulary, so the homepage composes rather than invents.
- `motion.css` primitives (`data-reveal`, `data-meet`, `data-settle`, `data-sweep`, `.vc-track`) —
  no new CSS is needed to build the eight-beat narrative.
- `Evidence.tsx`, so the "record" argument is a component, not a redrawn mock each time.
- A verified baseline: any visual regression from here is attributable to the homepage alone.

**Deliberately left for 36.3:** the direction's *composition*. The homepage still uses the Phase 31
layout; only its type, colour and motion foundations changed. The asymmetric split, the ledger
panel and the eight-beat rhythm are 36.3's work, per the owner's instruction not to rebuild the
homepage in this phase.
