# Phase 36.4 — Enterprise Visual Repositioning and Homepage Redesign

**Branch** `arena/c1e70c06-vertias-cat-new` · **Base** `97f4ed0efa7edcfd14a2325fca56da99660367b6` (`main`)
**Status** complete on branch, **not merged**, **no production deployment** (owner decision).

---

## 0. Evidence limits — read this first

Everything below was measured in a headless Chromium (Playwright + Chromium 158) against the
**built, prerendered** output served by `python3 -m http.server` from `frontend/dist`.

- **Verified by measurement or by looking at a capture:** every number in §3–§7 and every
  screenshot in `docs/phase36/screens/36.4/`.
- **NOT verified:** any hosted preview. No deployment was made in this phase, so there is no
  deployed rendering to speak of. All evidence is local production-build evidence.
- **Motion is proven by sampled values and multi-frame stills, not by a video.** There is no
  GIF or screen recording in this phase.
- **`/` and `/login` were not touched.** They remain protected routes. Both carry one
  pre-existing axe contrast finding (`.login-security-note > span`, 3.03:1, and the root
  page's equivalent); this phase neither introduced nor fixed them, because changing those
  routes is out of scope. Verified by diffing `site.template.css` against `97f4ed0` for any
  `login` rule — zero hits.

---

## 1. The diagnosis, and what was actually wrong

The owner's reading was that the homepage "reads more like a collection of product-documentation
sections than a confident enterprise technology website." The 36.4 audit measured that at `97f4ed0`:

| Property | Value at `97f4ed0` |
|---|---|
| Page height @1440 | **17,291 px = 19.2 viewports** |
| Sections | **13** |
| Dark coverage | **25.4%**, in 4 disconnected bands |
| Prose at 9–12 px | **306 elements** |
| Prose at 17 px+ | **29 elements** |
| Sections that are a 2-col split | **7 of 13** |

The response was **not** another motion pass. 36.3.3 had already added masked type, a scroll
engine and a five-state stage, and the page still read as documentation, because the problem was
**structure and surface**, not animation. 36.4 therefore replaces the hero outright, folds five
sections into the movements around them, and gives the page deliberate surface zones.

Concept preceded implementation: [`phase36.4-concept.md`](./phase36.4-concept.md) (§1–§7),
approved before any component was written.

---

## 2. What changed

### 2.1 Hero — complete replacement

`HeroWorkbench.tsx` (new, ~250 lines) replaces the network-particle hero and the floating
miniature cards. It is **one substantial bilingual workspace**, not a set of decorative objects:
a document rail with the real chapter list, three segments with genuine French targets, TM match
percentages, a termbase dock, a completion meter and a delivery stamp. The anatomy mirrors
`CatEditorView.tsx` (the real 2,103-line editor): version badge, locale pair, workflow status,
completion/confirmed-words figures, save state.

**One signature sequence, five beats, plays once and stops:**

| Beat | What changes | ms |
|---|---|---|
| 0 | opening frame | 0 |
| 1 | source document row enters the rail | 520 |
| 2 | three segments populate, staggered 110 ms | 1,180 |
| 3 | segment 043 review resolves | 2,140 |
| 4 | terminology flag → `QA clear` | 2,820 |
| 5 | completion 100% + delivery record stamped | 3,480 |

It does not loop, so it needs no pause control, and reduced motion renders beat 5 directly.

Left column: the institutional line (`TRANSLATION MANAGEMENT UNIT · AFGHAN NOTARY PUBLIC`), the
h1 **"Translation operations, built for professional control."** in `MaskedLines`, a lede that
names the Translation Management Unit of Afghan Notary Public explicitly, two CTAs, and the two
route links. Banned from the hero: drifting cards, bouncing elements, pulsing circles, particles,
headline animations. `NetworkField` was removed from both the hero and the close.

### 2.2 Architecture — 13 DOM sections, 8 editorial movements

| # | Movement | Sections |
|---|---|---|
| 1 | Opening | `.hp-hero` |
| 2 | Institutional foundation | `.hp-rel` |
| 3 | Three ways to work | `#offerings` |
| 4 | Inside VeritasCAT | `#platform-showcase`, `#capabilities` |
| 5 | Source to delivery | `#workflow`, `#quality` |
| 6 | Expertise and script | `#language`, `#managed-services` |
| 7 | Sectors and institution | `#industries`, `#foundation` |
| 8 | Close | `#resources`, `.hp-close` |

Industries, Operating Model and Resources were **folded, not deleted**: their anchors, content and
internal links are all intact. A movement is an editorial chapter, not a container, which is why
the page still renders 13 `<section>` elements. The narrative-order test now asserts the movement
order explicitly and documents the mapping.

### 2.3 Visual system — surface zones, not a stripe

Four section weights replace one uniform band:

```
--vc-w-minor:    clamp(38px, 5vw, 76px)
--vc-w-standard: clamp(52px, 7vw, 108px)
--vc-w-major:    clamp(64px, 9.6vw, 152px)
--vc-w-monument: clamp(76px, 11.5vw, 184px)
```

The largest previous defect was that **five consecutive sections were the same warm paper**, which
merely relocated the flatness. Each now has its own character:

- **Capabilities** — plain paper, so the sticky board reads as an object on it.
- **Services** — a **contained dark navy inset** (`border-radius: 14px`) inside the paper zone,
  rather than a fifth full-bleed dark band. The shell recolours only the text that sits directly
  on it; its children are white/cream panels that keep their own light-ground colours.
- **Industries** — white, with top and bottom rules, so the accordion reads as a table.
- **Operating model** — a ruled strip at minor weight; it is a footnote, not a destination.
- **Resources** — the quietest section, immediately before the close.

Dark coverage rose from **25.4% → 31.5%** (measured section-wise plus the inset's painted area,
which the old `rhythm.cjs` metric scored as 3.7% because gradient sections report
`rgba(0,0,0,0)`). The bands are now **contiguous** — hero + institutional chain form one zone,
showcase + languages form another — rather than four isolated dark islands.

Type floors: lede 16–18 px, section h2 `clamp(30px, 3.5vw, 52px)`, card copy 15 px.

---

## 3. Defects found and fixed during this phase

These are recorded because each one was a real regression introduced by the rebuild, caught by
measurement rather than by eye.

**1. The workbench was invisible without JavaScript.** It started at beat 0, so segments, the
file row and the delivery stamp were all `opacity: 0` until timers fired. The prerendered HTML
shipped an **empty panel** — `home.html` contained 3 hidden rows and no stamp. Fixed twice over:
the initial state is now *delivered* (a `typeof window` guard makes prerendering emit the
completed panel), and the resting styles no longer hide anything — rows are always laid out and
only their opacity is staged. The project's own `never hides content` test was correct and this
component violated it.

**2. Layout shift of 0.0248.** Mounting rows changed the panel's height mid-sequence (656 → 679 →
721 px), pushing the page. Fixed by laying the rows out permanently instead of mounting them, so
height is constant from the first frame. **CLS is now exactly 0.0000.**

**3. 34 contrast failures from putting the institutional chain on navy.** `.hp-rel__index` and
`.hp-journey__index` used `--vc-cyan-deep` (2.72:1 on navy); a blanket
`.hp-svc__shell h3 { color: light }` produced **white-on-white at 1.07:1** across 20 nodes,
because the shell's children are themselves white panels. Fixed by scoping the dark treatment to
text sitting **directly** on the shell and switching the index numerals to `--vc-cyan-soft`
(8.1:1). Axe is clean at both widths.

**4. The scrollable rail was not keyboard-reachable** (WCAG 2.1.1), and later **became a dead tab
stop**. The rail is now a wrapping, non-scrolling labelled group at every width, so it is neither
unreachable nor a pointless stop.

**5. The rail ellipsised `manual_pump_v4.docx` forty-four pixels short.** The filename is the one
identifier in the panel a reader has to be able to read; at 9.5 px mono in a 208 px rail it now
fits exactly, at 1440/1280/1120 (measured `scrollWidth === clientWidth`). On mobile the rail
wraps to two rows rather than clipping "4. Disposal" at the fold.

**6. The hero's two CTAs wrapped into a ragged pair.** "Explore the platform" and "Professional
translation services" measure 223 px and 278 px; with the gap they need 501 px and the claim
column is 460 px, so side-by-side was arithmetically impossible and produced two unequal buttons
on two lines. They are now a deliberate equal-width stack capped at 340 px. This is a measured
compromise, not the concept's "side by side" — recorded here rather than hidden.

**7. Two underlined tertiary links, centre-aligned, read as an accident.** Consolidated to one
left-aligned route line, and the enterprise route restored to the hero (it had been dropped,
leaving the hero offering two of the three ways to work).

---

## 4. Verification performed

Built with `tsc -b && vite build && node scripts/prerender-public.mjs`, served with
`python3 -m http.server` from `dist/`.

| Gate | Result |
|---|---|
| `tsc --noEmit` | **0 errors** |
| `vitest run` | **487 passed / 3 skipped** (38 files) |
| Prerender | **38 pages** |
| axe WCAG 2.0/2.1 A+AA @1440 and @390 | **0 violations** |
| Horizontal overflow @1920/1440/768/390/375/320 | **0** at every width |
| Console errors (full-page scroll) | **0** |
| CLS | **0.0000** |
| Reduced motion @1440/@390 | **0 running, 0 hidden, beat 5** |
| Focus visibility, 12 tab stops | visible 3 px outline on every stop |
| No-JS `home.html` | 84,244 B, 1 h1, 13 sections, delivered workbench |
| Other public routes (10 sampled) | clean except pre-existing `/` + `/login` findings |

Screenshots: `before-full-1440.png`, `after-full-1440.png`, `after-full-390.png`,
`hero-final-1440.png`, `hero-390.png`, `svc-1440.png`, `svc-390.png`,
`probe-workbench.png`, `probe-specimen.png`, `probe-language.png`.

**RTL.** The public site ships English-only by design; the header language marker is a *link* to
`#language`, not a switcher, so there is no RTL document mode to test and none was simulated.
What was verified is the genuine right-to-left content: the Dari (`fa-AF`) and Pashto (`ps`)
specimen panels render true Arabic script on Noto Sans Arabic, right-aligned, with raised line
height (26.6 px at 14 px) and Latin identifiers isolated in `<bdi dir="ltr">`. Inspected in
`probe-specimen.png`.

---

## 5. What is not done, and what is not claimed

- **Mobile page height is 25,122 px** against the concept's 22,000 px target (it was 24,790 px at
  `97f4ed0`). Band padding was tightened at the mobile floor, recovering ~400 px; the remainder is
  preserved content — folding sections removed their padding, not their copy — and the owner's
  instruction was explicitly to fold rather than delete. **This target is not met.**
- **Dark coverage is 31.5%**, against a concept target of ≈45%. The two dark movements added in
  this pass (the institutional chain, the services inset) moved the number and made the bands
  contiguous; reaching 45% would require darkening another major section's *internals*, which is
  what broke `.hp-flow` and was reverted. Not attempted.
- **The premium showcase and three-offerings redesign were not rebuilt** in this pass. The
  showcase and offerings still carry their 36.3 structure with the new surface and type treatment.
- **Industry accordion bodies, operating-model and resource copy were left unchanged**, since the
  instruction was to preserve that content.
- No animation library was added; no 3D, WebGL, scroll hijacking, or fabricated proof. The
  banned-phrase test (including `/2,000/`) passes. Every illustration carries its synthetic-data
  label.

## 6. Files

```
frontend/src/public/home/HeroWorkbench.tsx        new — the hero workbench
frontend/src/public/pages/HomePage.tsx            hero replaced, services inset shell, routes
frontend/src/public/site.template.css             +1,139 lines: hero, workbench, surfaces, rhythm
frontend/src/public/site.css                      regenerated (never hand-edited)
frontend/src/public/motion.ts                     prefersReducedMotion exported
frontend/src/test/phase36_3_homepage.test.tsx     8-movement order; hiding guard now enforced
frontend/src/test/phase31_homepage.test.tsx       new headline
frontend/src/test/phase26_public_website_ui.test.tsx  new headline
.gitignore                                        .harness/ (304 MB local Chromium)
docs/phase36/phase36.4-concept.md                 approved concept
docs/phase36/screens/36.4/                        captures
```
