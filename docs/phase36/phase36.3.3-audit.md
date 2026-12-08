# Phase 36.3.3 — Implementation Audit

Written before any code was changed. This is the state of the homepage at
`bf2e967`, and the plan that follows from it.

---

## 1. What the homepage actually has

`HomePage.tsx` is 1,307 lines, 13 sections. Motion attributes, counted:

| Attribute | Count | Meaning |
|---|---|---|
| `data-reveal` | 44 | A generic 22 px rise + fade, armed by observer |
| `data-seq` | 7 | Hero entrance beats |
| `data-ambient` | 5 | Section-level glow intensity |
| `data-meet` | 6 | Two halves sliding together |
| `data-progress` | **0** | Scroll-linked values: **not used at all** |

### Section-by-section

| # | Section | Motion today | Verdict |
|---|---|---|---|
| 1 | `hp-hero` | 7 `data-seq` beats, self-drawing SVG lattice, 4 travelling packets, glow breathing | **Weak.** ~40 small reveals, no headline masking, panel pops rather than boots, no depth |
| 2 | `hp-rel` (institutional) | 4 reveals on the chain nodes | **Placeholder.** The connector line is static; nothing explains the relationship |
| 3 | `hp-offers` | 3 reveals, one per offering | **Placeholder.** Three rows appear; no interaction, no dialogue between them |
| 4 | `hp-show` (product) | 7 reveals | **Static.** One `CatEditorPreview` + two static asides. No state, no workflow, no demonstration |
| 5 | `hp-caps` | 3 reveals | **Static.** Objects exist but never animate or respond |
| 6 | `hp-flow` (workflow) | 2 reveals + 2 meets | **Static.** Five stages fade in; the path is a drawing, not a progression |
| 7 | `hp-qual` | 4 reveals | **Static.** Evidence document appears at once |
| 8 | `hp-lang` (RTL) | 5 reveals | **Static.** Specimens present, no demonstration of direction |
| 9 | `hp-svc` | 8 reveals | **Static** |
| 10 | `hp-ind` | 3 reveals | **Static** |
| 11 | `hp-found` | 2 reveals + 4 meets | **Placeholder** |
| 12 | `hp-res` | 3 reveals | **Static** |
| 13 | `hp-close` | 1 ambient | **Static.** No composed transition into it |

**The honest summary: `data-progress` is 0 everywhere.** The scroll-linked engine
built and verified in 36.3.2 (`progress.ts`) is wired to the prototype only. The
homepage has no scroll-linked behaviour whatsoever — every animation fires once, on
a fixed timer, regardless of where the reader is. That is precisely why it reads as
a static page with fades.

---

## 2. What the 36.3.2 prototype proved, and what to reuse

| Prototype asset | Reusable? | Decision |
|---|---|---|
| `MaskedLines` (line-mask type) | Yes — plain component, no coupling | **Reuse in the homepage hero** |
| `ShowcaseWindow` (booting workspace) | Yes | **Reuse as the hero's product panel** |
| `ShowcaseStage` (five labelled states) | Yes | **Reuse for the product showcase section** — this is the single biggest gap |
| `progress.ts` (`--vc-p`) | Yes, verified working | **Apply across the homepage** — currently applied nowhere |
| `.hp-hero2` / `.hp-stage` CSS | Yes | Keep the prototype route working; share the vocabulary |

`PrototypeHero.tsx` already contains both the masked hero and the five-state stage,
so promoting them is **reuse, not a rewrite**. The prototype route stays as it is.

---

## 3. What must not break

- `hp-hero__title` and `hp-hero__line--em` selectors are asserted by
  `phase36_3_homepage.test.tsx` (editorial italic on the emphasis line). The mask
  must be added **inside** those, not replace them.
- Section order, one `h1`, heading levels, the synthetic-note count (≥ 4), the
  network-figure disclaimer, `aria-hidden` decoration, and the 38-route inventory.
- `HomePage.tsx` must still attach **no scroll listener** (that test is file-scoped).
- Public/authenticated boundary: nothing outside `src/public/` changes.

---

## 4. Motion plan, section by section

Three levels, per the brief.

### Signature
| Section | Change | Mechanism |
|---|---|---|
| Hero | Headline becomes **masked lines** rising in order; the panel **boots** rather than appearing; **scroll-linked depth** on wash/panel/copy | `MaskedLines` + `--vc-p` |
| Product showcase | Replace the static preview with the **five-state stage** (Segment → Translate → Review → QA → Deliver), stoppable, autoplay gated on visibility | `ShowcaseStage` |
| Offerings | Each offering **activates** as it crosses the viewport; its object animates in | `--vc-p` + per-item progress |

### Storytelling
| Section | Change | Mechanism |
|---|---|---|
| Institutional | The connector rule **draws** between ANP → TMU → VeritasCAT as the chain crosses | `--vc-p` on the chain |
| Workflow | The five stages **fill in sequence** — the path is drawn by reading | `--vc-p` staggering each stage |
| Quality / evidence | The findings **resolve in order**, matching the document's own logic | staggered reveal, once |
| Languages | Specimens reveal with their own direction; the bidi run demonstrates isolation | `--vc-p` |
| Close | The section before it settles, then the close band arrives composed | settle + mask on the close heading |

### Micro
Hover/focus on offering rows, capability rows, stage tabs, and links. No new
pulsing, no floating objects.

### Explicitly not added
No new library (measured in 36.3.2: GSAP 45.4 kB gzip, Three 190.5 kB gzip; the
engine already exists). No particles. No new continuous animation — the page keeps
**one** perpetual animation (the hero wash) and it stops under reduced motion.

---

## 5. Risks identified in advance

| Risk | Mitigation |
|---|---|
| `--vc-p` needs a scroll listener, which the 36.2 rule forbids in `HomePage.tsx` | The listener lives in `progress.ts`, is passive, rAF-coalesced, and gated by an observer. `HomePage.tsx` attaches none; the file-scoped test still passes |
| Masking + wrapping = clipped text | Lines authored short enough for 320 px; the mobile rule keeps the mask (guarded by a test in 36.3.2) |
| Promoting prototype components could break the prototype route's tests | Both routes keep their own assertions; the shared components are additive |
| Scroll-linked values that never update look like "subtle success" | Every value is read back from computed style in the browser, not assumed |
