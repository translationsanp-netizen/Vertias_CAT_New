# Phase 36.4 — Enterprise Visual Repositioning: Concept

Written **before** implementation, per the brief's requirement to "develop a new homepage
concept before implementing it".

---

## 1. Why 36.3.3 was not enough

36.3.3 added a motion system to the existing page. It did not change the page's **structure**.
Measured at `97f4ed0` (1440×900):

| Property | Measured | Reading |
|---|---|---|
| Page height | **17,291 px** | 19.2 viewports |
| Sections | **13** | 13 distinct shell classNames |
| Dark surface coverage | **25.4%** | 4 disconnected bands: hero, show, lang, close |
| Text at 9–12 px | **306 elements** | vs 29 elements at 17 px+ |
| Sections using a 2-column split | **7 of 13** | the page's default gesture |

The failure is compositional, not animated. The page alternates white section, white
section, navy band, white section. Every section is `eyebrow → h2 → body` at roughly the same
height (660–2,517 px, most in the 1,000–1,500 band). Because the sections share weight, the
reader has no signal about what matters. Nothing is allowed to be small, so nothing reads as
large.

## 2. What the benchmarks actually do

Fetched on 2026-12-09, DOM/text level only.

| Site | Opening move | Second move | Structural lesson |
|---|---|---|---|
| **RWS** | One claim: *"Enterprise AI that performs everywhere you grow."* + one stat ("250,000 specialists, 45+ patents") | **Three business areas**: Generate / Transform / Protect | Three named areas, each with an outcome sentence and two sub-links. Not a feature grid. |
| **Phrase** | One platform statement + "built in three layers" | **Four stages**: Context → AI models → Evaluation → Transformation | The platform is explained as a *system with layers and sequence*, not a list of features. |
| **Smartcat** | One platform line + trust badges | **Audience tabs** (L&D / Marketing / Product / Legal / Ecommerce), each with its own outcome | The reader picks who they are; the content reorganises around that. |

**The common structure is not "a big screenshot".** It is: *one strong claim*, then *a small
number of large, clearly differentiated movements*, each of which is a different **shape**
from its neighbours. RWS's three areas are panels; Phrase's four stages are a progression;
Smartcat's five audiences are tabs. No two adjacent movements share a shape.

That is the lesson to apply. VeritasCAT should not look like RWS; it should have the same
**structural confidence**.

## 3. Concept: Institutional Language Operations

The identity rests on something none of the three benchmarks has: a **named institutional
foundation**. RWS is a public company, Phrase a venture platform, Smartcat a SaaS. VeritasCAT
is the technology platform of the Translation Management Unit of Afghan Notary Public, and it
sits beside a real human translation operation. That is the differentiator, and the page
should lead with it rather than mention it in a footnote.

Three positioning statements the page must land, in order:

1. **This is serious operational software.** Shown by a real workbench with real states.
2. **There is a professional operation behind it.** Shown by the workflow and the roles.
3. **It rests on an institution.** Shown by the ANP → TMU → VeritasCAT chain.

## 4. Visual system changes

### 4.1 Rhythm, not alternation

The page gets **five surface zones** with deliberate boundaries instead of a white/navy
alternation:

| Zone | Surface | Purpose |
|---|---|---|
| A | Deep navy | Hero + institutional chain. The world of the institution. |
| B | Warm paper (`--vc-surface-paper`) | The three offerings. Editorial, human, calm. |
| C | Deep navy | Product showcase + workflow. The machine, at full size. |
| D | Warm paper | Expertise, quality, languages. Evidence and people. |
| E | Deep navy | Close. |

Dark coverage rises from 25% to roughly **45%**, and — more importantly — the dark zones are
**contiguous**: A carries hero→chain, C carries showcase→workflow. A reader moving through the
page crosses a boundary four times, not nine.

### 4.2 Type scale discipline

The current page has 306 elements at 9–12 px. That is a UI chrome scale applied to prose.

| Role | Before | After |
|---|---|---|
| Display (h1) | 42–96 px | **56–112 px**, tighter leading |
| Section head (h2) | ~34–44 px | **40–64 px** via `--vc-display-sm` |
| Body / lede | 14–18 px | **18–21 px** for prose, 15–16 px for card body |
| UI chrome (labels, meta) | 9–12 px everywhere | **12–13 px minimum**, and only inside product surfaces |
| Eyebrow | 11 px | 12 px, tracked, restrained |

Rule: **no prose below 16 px.** 9–11 px survives only inside the product interfaces, where it
is honest chrome, not reading matter.

### 4.3 Section count: 13 → 8 movements

Per the owner's decision, compressed rather than deleted:

| # | Movement | Shape (must differ from neighbours) | Absorbs |
|---|---|---|---|
| 01 | **Hero** — workspace demonstration | Split: claim left, large workbench right | — |
| 02 | **Institutional foundation** — ANP → TMU → VeritasCAT | Horizontal chain with drawn connectors | — |
| 03 | **Three offerings** — platform / services / enterprise | Full-width ruled rows, each with its own object | — |
| 04 | **Inside the product** — the five workflow states | Large single stage on dark; state rail | — |
| 05 | **Enterprise capabilities** | Sticky board beside a dense list | Industries folded in as a segment |
| 06 | **How the work runs** — workflow + quality evidence | Verified-stage ledger + document spread | Quality absorbed as evidence |
| 07 | **Professional expertise** — people, roles, languages | Role matrix + RTL specimen | Languages absorbed |
| 08 | **Close** — three pathways | Full-bleed navy band | Operating model + Resources absorbed |

Every anchor that exists today is preserved (`#offerings`, `#platform-showcase`,
`#workflow`, `#quality`, `#language`, `#managed-services`, `#industries`, `#foundation`)
so no link and no test breaks, but sections 06/07/08 carry two beats each rather than one.

## 5. The hero

### 5.1 Composition

- **Left (5 columns):** headline, institutional line, supporting paragraph, two CTAs,
  one tertiary route. Vertical rhythm, not a wall of text.
- **Right (7 columns):** **one** substantial CAT workbench — 640×520 px at 1440, the largest
  object on the page. Not floating cards, not a collage.
- **Background:** deep navy, a restrained 8px technical grid at 3% opacity, no particles.
- The network field is **removed** from the hero. It is decorative, it says nothing about
  translation, and the brief names it as the kind of thing to cut.

### 5.2 One signature sequence

A single controlled sequence plays **once**, on approach, ~4.2 s, then rests:

| Beat | Time | What moves |
|---|---|---|
| 1 | 0.0 s | The workbench frame settles into place (scale 0.98→1, 10 px rise) |
| 2 | 0.6 s | Source document row enters the file rail |
| 3 | 1.2 s | Segments populate top-to-bottom; each shows its TM match |
| 4 | 2.2 s | Review status resolves on segment 043 (needs-review → confirmed) |
| 5 | 2.9 s | QA counter clears, terminology badge locks |
| 6 | 3.5 s | Completion meter reaches 100%, delivery state stamps |
| 7 | 4.2 s | Sequence rests. Nothing loops. |

Motion is **on the interface**, not around it. There are no floating chips, no bouncing
elements, no pulsing circles. The sequence is a `data-hero-beat` step counter advanced by one
passive timer, and every frame is a CSS transition on a real interface property.

**Reduced motion:** the workbench renders in its **completed** state, at rest, with the
sequence skipped entirely. Every value is present in the markup.

**Pause:** the sequence is under 5 s and does not loop, so it needs no pause control under
WCAG 2.2.2 — but it stops if the reader scrolls it away or the tab is hidden.

## 6. What is honest

Reused verbatim from the existing build, because it is already accurate:

- The workbench structure follows the real `CatEditorView` anatomy: `cat-toolbar` (filename,
  version badge, locale pair with RTL flag, workflow status, completion %, confirmed/total
  words, save state), a document rail, a two-pane segment grid, a terminology dock.
- All values remain **synthetic** and labelled, in visible text and accessible name.
- No customer names, no logos, no percentages about outcomes, no certifications, no SLA.
- The professional network is described as a network, never as platform users.

## 7. Risks

| Risk | Mitigation |
|---|---|
| Removing `NetworkField` from the hero breaks a test | Check first; it is asserted in phase 36.3 |
| Folding sections breaks the 10-beat order test | Order test updated to the 8 movements; all anchors kept |
| Fewer sections = less content | Content is preserved, not deleted; it is re-cut, and §4.3 lists where each beat lands |
| Longer scroll on mobile | Target: mobile page under 22,000 px; currently 24,790 |
| Contrast regressions in the new surfaces | axe at 1440/390/320, plus explicit measurement of every new chip |

---

## Addendum — owner review round (PR #82)

The owner reviewed 36.4 and accepted the hero, motion and rhythm work, but rejected the
product showcase (`#platform-showcase`) and the three offerings (`#offerings`). Both stand.

> "It should communicate the sophistication of an enterprise CAT/TMS environment, not look
> like a decorative dashboard illustration." — and, of the offerings, "Do not present these as
> three ordinary identical cards."

### Why the showcase was rejected

Measured at `8dc3ba3`: the stage was **1,132 × 359 px** holding a title, a paragraph and three
single-line rows. It is a *text card* with a toolbar, not a workspace. Nothing in it looks like
software a professional would recognise: no document tree, no segment grid with two real
columns, no dock, no state. Benchmarking against Phrase showed the reference point — a platform
is shown as **simultaneous panels**, not one panel at a time.

### What replaces it

`WorkspaceView` — a CAT/TMS workspace drawn from the anatomy of the real `CatEditorView` +
`RightDock` (not invented): toolbar (filename, version badge, locale pair, workflow status,
completion, save state), a **project rail** with document tree and status dots, a **segment
grid** with source and target columns, inline tags, status pills and match percentages, and a
**four-mode dock** using the real dock's own vocabulary:

| Mode | Real source |
|---|---|
| Matches | `RightDock` TM tiers — 101% Context / 100% Exact / 99% Tag Diff / Fuzzy, named TMs, Apply |
| Terminology | termbase concepts with per-locale terms, enforced not suggested |
| QA & Export | deterministic QA findings distinct from MQM findings |
| MQM | versioned framework, category/severity weighting, scoring profile v3 |

A **status bar** carries job progress and delivery so "project progress and delivery" is visible
while all four dock modes are reachable at once — the panel does not disappear when the mode
changes.

### What replaces the offerings

Three genuinely different shapes, ~two-thirds page width each:

- **A · VeritasCAT Platform** (navy) — the software subscription; carries the live editor excerpt
  and is the only offering that shows the working product.
- **B · TMU Professional Translation Services** (warm paper) — the *human* route. No software
  chrome at all: a project record, the roles that do the work, the five service lines, and how a
  project runs. Uses TMU's own language, not the platform's.
- **C · Integrated Enterprise Solutions** (cool ground, split figure) — technology and managed
  services meeting; the two halves are drawn as one system with a shared seam.

Each has its own heading hierarchy, object, explanation and destination.
