# Phase 36.3.2 — Motion Reference Research

## What this document is, and what it is not

I inspected the four references the owner named. **What I could and could not observe
must be stated before any conclusion, because a motion review that overstates its own
evidence is worthless.**

| Reference | What I actually inspected | What I could not inspect |
|---|---|---|
| Aether1 (`aether1.ai`) | Live site, pre-rendered DOM: section sequence, headline set, control labels, `[014]` index marker | No rendered frames. Motion timing, scroll behaviour and transitions are **not** observed. |
| Fight or Flight (`fightorflight.com`) | Live site, full DOM including per-letter splitting, counters, logo wall, case-study grid | No rendered frames. |
| Dropbox Dash (`dash.dropbox.com`) | Live site, full DOM including tabbed feature panels and connector marquees | No rendered frames. |
| RWS (`rws.com`) | Homepage structure: dark hero, three product pillars, logo wall, mosaic proof grid | No rendered frames. |

**Why no rendered frames:** this sandbox reaches an allowlist of hosts (GitHub, npm,
PyPI). A headless browser was available for local work, but the four reference domains
return HTTP 000 from here, and the page-fetch tool returns text only. So every motion
claim below is marked with how strong its evidence is.

This matters for the owner's own brief, which says "study actual live behavior wherever
possible". Where it was not possible I am not going to describe a choreography I did not
see. What follows separates **observed structure** from **inferred technique** from
**not established**.

---

## 1. Aether1 — Webflow Awards finalist, Best Animated Experience

**Observed (DOM):** An extraordinary amount of structure exists purely to carry motion.

- Headline blocks are interrupted by double line breaks mid-phrase:
  `# Sound Without   Boundaries`, `# Unrivalled   audio quality`,
  `# Intuitive   Controls`. Each of those gaps is a separate inline element — the standard
  signature of a **line-by-line mask reveal**, where each line is wrapped and translated up
  from behind a clipping parent.
- A persistent corner HUD of bracketed controls: `[ EQualizer ] [ noise control ]
  [ AI assistant ]`, and a bare `[ close ]` — monospaced, bracketed, low-chrome. This is an
  **interface-as-navigation** motif.
- Section index markers: `[ 014 ]` linking to `/specs`, plus `View Specs`, `Preorder`,
  `Ask Aether`, `Contact OFF+BRAND.` — the site is built like a product console, not a
  brochure.
- Content is almost entirely typography plus a single product render; there is no
  photography and no illustration system.

**Inferred (medium confidence, from structure alone):** line-mask type reveals; a HUD
layer that persists across scroll; a small number of very large, slow, scroll-linked
transforms on one hero object rather than many small animations. The DOM has far too few
discrete article/card nodes to support per-section entrance animations — the motion has to
live in type and in one object.

**Suitable for VeritasCAT:**
- Yes — **line-mask typography** for the hero headline. Cheap (`clip-path` + `translate`),
  enormously more sophisticated than a fade, and it makes the headline itself the
  animation. This is the single highest-value technique in the whole review.
- Yes — **index markers** (`[ 014 ]`). We already have a ledger vocabulary in Direction A;
  numbering sections as an instrument panel suits an institutional product.
- No — the bracketed HUD chrome. It reads as consumer-electronics futurism and would fight
  the institutional navy. Our equivalent is the evidence/record language we already have.
- No — the sound interactions. Out of scope for an enterprise page and hostile to
  accessibility expectations.

---

## 2. Fight or Flight — GSAP-powered B2B storytelling

**Observed (DOM):** This is the most instructive reference for *scale of craft* in a B2B
context, and its DOM shows exactly how the effects are built.

1. **Per-character text splitting.** Headlines and even inline words are emitted one
   character per element, separated by `<br/>`. The hero stacks:
   `B2B / campaigns / that / turn / heads / and / make / headlines`, and the clock reads
   `London 01:24PM New York 08:24AM` — also split per letter. The word
   `View all` in "Featured work" is split character-by-character, and the label
   `Let's talk` likewise.
   This is the SplitText pattern: each character is its own inline-block so GSAP can
   stagger them individually.
2. **"Scroll down" as an explicit cue.** A literal `S c r o l l d o w n` string, split per
   character, sits beside the hero. The site tells you the scroll *is* the narrative.
3. **Counters that start at `0`.** Every statistic is emitted as `0` followed by a `(+)`
   or `(continents)` suffix: `0 (+) Specialist…`, `0 (+) Awards…`, `0 (%) Multi-market
   clients…`, `0 (continents) Reach…`. The real value is injected later. This is a
   **count-up on entry**, and the parenthetical unit is separated so digits and label can
   animate independently.
4. **Rotating word list.** `Our services` section is a dense run of service words split
   per word — `Earned / Media / Media / Relations / Media / Strategy / Message /
   Development…` — i.e. a long list of words each individually addressable, which is what
   a scroll-driven word-cycle or a staggered word wall needs.
5. **Continuous logo marquee.** The client wall is emitted **five times over** in the DOM
   (`nokia, salesforce, expedia, oracle, …` repeated). A duplicated track is the signature
   of an infinite CSS/JS marquee. Trust is expressed as *movement*.
6. **Editorial case-study grid** with dedicated `work/…` routes and a large image per tile.

**Inferred (medium-high confidence):** GSAP timeline for the hero (char stagger → subline →
CTA), ScrollTrigger for section-scoped timelines, a count-up tween per statistic, a
marquee, and possibly a pinned transition into "Featured work".

**Suitable for VeritasCAT:**
- Yes — **per-line (not per-character) mask reveals.** Character splitting is wrong for us:
  it fragments words for screen readers and search, needs `aria-label` repair, and reads as
  playful. Line masks get 80 % of the sophistication with none of the semantics cost.
- Yes — **a count-up on the evidence figures** (`1,204` segments, `38 %` leverage). This is
  the *right* place for motion: it animates a number the product actually reasons about,
  and it is defensible because the numbers are labelled synthetic.
- Yes — **a scrolling credibility strip** — but ours is the institutional relationship
  (ANP → TMU → VeritasCAT), not a fabricated client wall. A slow horizontal drift on the
  lattice is the honest equivalent.
- Cautiously — **scroll-cue affordance**. A quiet "scroll" cue is legitimate when the page
  is long and the hero fills the viewport. Keep it unanimated and `aria-hidden`.
- No — duplicated-logo marquees of customers. We have none, and inventing them is banned.
- No — per-character splitting anywhere.

---

## 3. Dropbox Dash — premium product-focused experience

**Observed (DOM):** The product is demonstrated by **one workspace that changes state**,
not by a gallery of screenshots.

- A connector ribbon listing ~20 integrations (Smartsheet, Notion, Jira, Canva, Dropbox,
  Google Calendar, Teams, Asana, Gmail, Salesforce, Lucid, OneDrive, Confluence, Slack,
  Zoom, GitHub, Miro, Drive, Outlook, Airtable…) which is emitted **repeatedly** — the same
  duplicated-track marquee pattern, used to signify reach.
- A tabbed feature demonstrator with explicit anchor panes:
  `Find / Answer / Organize / Share` → `#w-tabs-0-data-w-pane-0…3`. Four verbs, four
  panes, each with its own SVG product visual (`ai search.svg`) and its own heading
  (`Search once, see it all`). **The demo is a state machine with labelled states.**
- The copy is a single concrete promise per pane, then a "More about…" link.

**Inferred (medium confidence):** tab switching with a cross-fade/slide on the pane and a
matching transition on the product art; the connector ribbon scrolls continuously.

**Suitable for VeritasCAT:**
- Yes, strongly — **one workspace that transitions between labelled states** is precisely
  the correct way to show a CAT tool. It is the opposite of "five unrelated screenshots",
  and it is honest: the same window, changing.
- Yes — an explicit **verb set** for the showcases (Segment → Review → QA → Deliver)
  matching our real workflow, so the interface demonstration *is* the storyboard.
- No — the integration ribbon. We integrate with nothing external, and implying we do
  would be a fabricated capability.

---

## 4. RWS — enterprise language-technology IA

**Observed (from the homepage structure, previously fetched):** dark cinematic hero with
very large display type and a bold primary CTA; a full-width client-logo wall with a
"trusted by N of the world's top 100 brands" claim; an editorial "AI is powerful. We make
it perform." block; **three product pillars (Generate / Transform / Protect)** each as a
large link-block; a "Trusted by the best" mosaic mixing logos with case-study cards; and a
long alternating rhythm of full-bleed dark and light bands.

**Assessment for VeritasCAT:** RWS's page is *not* animation-led — it is proof-led. Its
immediacy comes from scale of type, photography, and a client roster. We have none of the
proof layer and must not fake it. So RWS is a **structural** reference (rhythm, band
alternation, three-pillar clarity), not a motion one. Copying its motion would be copying
the part of it that is least distinctive.

---

## Synthesis — the actual gap in our current page

Across all three motion-led references, the sophistication comes from **one continuous,
coordinated sequence**, not from many small independent animations:

| Reference | What carries the experience |
|---|---|
| Aether1 | One giant object + masked type, held for a long scroll |
| Fight or Flight | One hero timeline, then scroll-scoped timelines that each own a section |
| Dropbox Dash | One workspace that visibly changes state |

Our 36.3.1 page does the opposite: ~67 independent elements each doing a small rise, one
6-beat hero entrance, and a decorative network that self-draws. Nothing is *coordinated*,
nothing is *scroll-linked*, and no interface ever changes state. That is exactly why it
reads as static despite having animation. The owner's diagnosis is correct, and the cause
is architectural rather than a matter of turning up the volume.

## Technique shortlist for VeritasCAT

Adopt:
1. Line-mask headline reveals (Aether1, Fight or Flight).
2. Scroll-linked section progress with a readable static resting state (Fight or Flight).
3. A single workspace that transitions between labelled states (Dropbox Dash).
4. Meaningful count-ups on evidence figures only (Fight or Flight, scoped).
5. Spatial depth from layered parallax at *small* amplitudes, on the hero only.
6. Instrument/ledger numbering as a persistent orientation device (Aether1 `[014]`).

Reject:
- Per-character splitting, sound, custom cursors, duplicated client marquees, bracketed
  sci-fi HUD, pinning that traps the reader, and any continuous animation on a control.
