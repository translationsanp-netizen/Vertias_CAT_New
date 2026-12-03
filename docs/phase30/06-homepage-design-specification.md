# 06 — Homepage Design Specification

**Date:** 2026-12-03. **Specification only.** This is the most detailed file in the package.

The homepage is the strongest page on the site, and the only page most visitors will read. Its job:

> In five seconds: what this is, who builds it, and that there are **two ways to buy it**.

---

## Section map

| # | Section | Height (desktop) | Background | Purpose |
|---|---|---|---|---|
| 1 | Hero | ≤ 760px | navy-deep | What + who + two doors |
| 2 | Institutional band | 120px | navy | ANP / TMU provenance |
| 3 | Two offerings | ~640px | white | The choice, made explicit |
| 4 | Product surface | ~720px | neutral-50 | Proof the platform is real |
| 5 | Platform pillars | ~560px | white | Four capabilities |
| 6 | Workflow story | ~900px (sticky) | navy-deep | How work actually flows |
| 7 | Managed services | ~680px | white | The service business |
| 8 | Professional network | ~480px | neutral-50 | Who does the work |
| 9 | Integrated enterprise | ~520px | white | Both, together |
| 10 | Industries | ~440px | neutral-50 | Routing by sector |
| 11 | Quality & governance | ~560px | white | Evidence without overclaiming |
| 12 | Trust: what we do and don't claim | ~520px | navy-deep | Honest security posture |
| 13 | Closing conversion | ~420px | white | Two CTAs, final |
| 14 | Footer | ~420px | navy-ink | Institutional close |

**Total scroll:** ~7,600px desktop. Long, but every section answers a distinct question. The anti-pattern
to avoid is a 14,000px page of alternating card grids.

---

## Section 1 — Hero

**Purpose:** identity, provenance, and the two-door decision, above the fold.

**Layout (desktop ≥1280px):** two columns, `1.05fr / 0.95fr`, 64px gap, container 1360px.
- Left: eyebrow, h1, lede, dual CTA row, three-fact strip.
- Right: **the product surface** (`ProductPreview` frame, live region), slightly rotated? **No — no
  rotation.** Flat, framed, shadow-lg, bleeding 40px past the container edge to the right.

**Copy (proposed — owner approval required):**

```
Eyebrow:  TRANSLATION TECHNOLOGY · PROFESSIONAL LANGUAGE SERVICES

H1:       Translation technology your teams control.
          Language services your organization can rely on.

Lede:     VeritasCAT is an enterprise translation platform built by the Translation
          Management Unit of Afghan Notary Public. Run your own translation operations
          with it, or have TMU deliver the translation for you.

CTA 1 (primary):    Use the VeritasCAT platform      → /request-demo
CTA 2 (secondary):  Get professional translation services → /request-quote

Fact strip:  Role-scoped access · OIDC single sign-on and SCIM · 25 file formats
```

**Why this copy works:** the H1 is two clauses — one per business — with equal grammatical weight. That
mirrors the positioning decision in `phase29-2/07` (two parallel sentences, neither subordinate). The
current H1 ("Translation production that an enterprise can actually govern") describes only the software.

**Visual direction:** solid `--vc-navy-deep` background. One subtle radial gradient (navy-deep → navy-ink)
at 8% opacity, static. Existing inline SVG geometry (the parallelogram + cyan hairline) is **retained but
refined**: the cyan rule becomes a 1px full-width hairline at the section base, and the polygon is removed —
it currently competes with the product frame for attention.

**Animation (see `08` §3):**
- t=0ms: eyebrow fades up (opacity 0→1, y 8→0, 380ms, `--vc-ease-enter`)
- t=60ms: H1 line 1, then line 2 staggered 90ms
- t=200ms: lede
- t=320ms: CTA row (both buttons together — **never stagger the two CTAs**; they must read as equal)
- t=420ms: fact strip
- t=300ms: product frame — `scale(.98)→1` + opacity, 600ms, `--vc-ease-emphasis`
- **Nothing loops. Nothing autoplays after entry.**

**Interaction:** product frame has a subtle 2px lift on hover (`translateY(-2px)`, shadow-lg→shadow-md) and
is **not** clickable — it is evidence, not a link. Clicking the frame is a dead end that feels broken.

**Tablet (768–1279px):** single column. Copy block first, product frame below at 100% width with 24px
vertical margin. Fact strip wraps to two rows. Hero max-height cap lifted (`min(88vh,760px)` → auto).

**Mobile (<768px):** single column; h1 clamps to 32–40px; lede 17px; **CTAs stack full-width, primary
first**; fact strip becomes a single line of 3 items with 12px gaps, wrapping to 2 rows at ≤380px; product
frame shows the **editor preview only** (not the full multi-panel mock) to stay under 320px height.

**Accessibility:**
- `<h1>` is the only h1 on the page.
- Product frame keeps `role="img"` + `aria-label` + visible synthetic-data label (`02` §4, item 10).
- Both CTAs are `<a>` elements with 44px min height on touch.
- Contrast: white on navy-deep = 13.9:1; `--vc-text-on-dark-secondary` (#b7cbd9) on navy-deep = 8.1:1 ✓.
- **The hero must be fully readable with CSS animations disabled** — all animation is `opacity`/`transform`
  from a visible base state, never `visibility:hidden` awaiting JS.

---

## Section 2 — Institutional band

**Purpose:** answer "who is behind this?" immediately after the promise. This is VeritasCAT's substitute
for the competitor logo wall that it cannot have (`03` §8).

**Layout:** full-width navy band, 120px tall, centred single line + a small mark.

```
[ANP mark]  Developed and operated by the Translation Management Unit
            of Afghan Notary Public.
```

**Copy rules:** state the institutional relationship, nothing more. **No** "trusted by", **no** years of
experience, **no** awards, **no** "leading".

**Animation:** none. It is a statement, not a moment. Appears with the section reveal on scroll at
`y 12→0`, 380ms.

**Mobile:** two lines, 14px, mark above text.

**Accessibility:** the mark is decorative (`aria-hidden`) if the text names the institution; otherwise it
needs a label.

---

## Section 3 — Two offerings (the decision section)

**Purpose:** the commercial heart of the page. Make the two businesses legible and equally weighted.

**Layout (desktop):** two columns `1fr / 1fr`, 32px gap, inside 1180px. **Cards of equal height**, but
**not** identical treatment — differentiated by accent, not by weight.

**Left card — Platform (SaaS)**

```
Eyebrow:  SOFTWARE SUBSCRIPTION
H3:       Run translation operations yourself
Body:     Subscription access to the VeritasCAT platform. Your organization,
          your users, your projects, your terminology and translation memory —
          isolated from every other customer.
Bullets:  · Role-scoped access and separated duties
          · Translation memory, terminology and quality evaluation
          · Workflow, escalation and delivery evidence
CTA:      Use the VeritasCAT platform →   (primary)
Micro:    Evaluation and licensing discussed directly.
```

**Right card — Services (managed)**

```
Eyebrow:  MANAGED LANGUAGE SERVICES
H3:       Have the translation delivered
Body:     Contract TMU to deliver finished translation. Professional linguists,
          revisers and quality assurance coordinated by TMU — no software to
          operate on your side.
Bullets:  · Human translation and independent revision
          · Legal, official and technical subject matter
          · Scoped per project, quoted before work begins
CTA:      Get professional translation services →   (primary)
Micro:    Every request is scoped and quoted individually.
```

**Why "not identical":** identical cards would signal "two SKUs of the same thing." The left card is about
**control**, the right about **outcome**. The eyebrows carry that distinction before any body text is read.

**Visual direction:** white background; cards on `--vc-neutral-0` with a 1px hairline and `radius-lg`;
`--vc-shadow-sm` at rest. The **left card gets a 3px top accent in `--vc-cyan`**; the right in
`--vc-navy`. That is the only colour differentiation — no fills, no gradients.

**Animation:** cards reveal together (not staggered opposite each other — staggering implies a ranking).
`opacity 0→1, y 20→0`, 480ms, `--vc-ease-enter`, triggered at 15% visibility. On hover, `shadow-sm→md` and
`translateY(-2px)`, 150ms.

**Tablet:** two columns become one; cards stack **platform first** (matches the header's primary CTA
order), with 24px gap.

**Mobile:** stacked, full-width, bullets retained (they carry the substance), micro-copy retained.
**Both CTAs must be visible without scrolling past the first card** — so on mobile the card order is:
Platform (condensed, 3 lines max) → CTA → Services → CTA, rather than two tall blocks.

**Accessibility:** each card is an `<article>` with an `<h3>`; CTAs are real links; the two cards are
**not** a single link-wrapped region (that breaks screen-reader link lists).

---

## Section 4 — Product surface (interactive demonstration)

**Purpose:** prove the platform exists and is real. This is the section that must carry credibility
because there is no logo wall (`03` §8).

**Layout:** full-width `--vc-bg-band` (neutral-50), 720px. Centred heading + lede (max 720px), then a
**large framed product surface** at 1180px with a **stage selector** above it.

```
Eyebrow:  THE PLATFORM
H2:       A working environment, not a diagram
Lede:     Every screen below reflects capability implemented in the product.
          Sample data is synthetic and labelled as such.

[ Stage selector: Translation · Revision · Quality · Delivery ]   (4 pills, real buttons)

[ Product surface — 1180 × 560, framed ]
```

**Interaction:** the four pills swap the preview (`aria-selected`, `role="tablist"`). Each panel is one of
the existing `ProductPreview` components, **reused as-is** (`CatEditorPreview`, `WorkflowPreview`,
`QualityPreview`, `IntegrationPreview`). This is a genuine demo of implemented capability, not a mockup
(`09` §3 classifies each).

**Animation:** cross-fade 220ms + 8px rise on the incoming panel. **No slide, no 3D, no tilt.** The
selector pill has an animated underline (`scaleX 0→1`, 220ms).

**Mobile:** selector becomes a horizontally scrollable pill row (with `overflow-x:auto`, no page overflow);
product surface scales to viewport width and shows a **cropped, legible detail** rather than a shrunken
full panel — a 1180px mock at 375px is unreadable. Recommended: show only the editor's segment column.

**Accessibility:** `role="tablist"`, arrow-key navigation, `aria-controls`, panel `tabindex="0"` if
scrollable. Each product frame keeps its `role="img"` + label. Reduced motion → instant swap.

---

## Section 5 — Platform pillars

**Purpose:** the four capability clusters, at a glance, without a 12-card grid.

**Layout:** 2×2 grid at `lg`+, single column at `md` and below. Each item: number (`01`–`04`), title, one
paragraph, one link. **No icons** — numbers are more institutional and avoid the icon-card cliché.

| # | Pillar | Copy direction |
|---|---|---|
| 01 | **Production** | Editor, translation memory, terminology, 25 file formats |
| 02 | **Control** | Roles, separated duties, workflow and escalation |
| 03 | **Governance** | Quality evaluation, adjudication, reporting |
| 04 | **Connectivity** | API, signed webhook delivery, SSO and SCIM |

*(Vocabulary carried from Phase 28's four pillars — retained because it is already used in `platform`
copy and reduces churn.)*

**Animation:** items reveal in sequence with 80ms stagger, 420ms each, `y 16→0`. One-time only.

---

## Section 6 — Workflow story (the sticky section)

**Purpose:** the most persuasive section. Show the actual pipeline VeritasCAT implements, and let it
demonstrate itself. **This is the one sticky section permitted on the page.**

**Layout (desktop):** `position: sticky` left column (40%) holding a stage label + description; right
column (60%) scrolling through five stages, each ~180px tall. As each stage enters the viewport centre, the
left label changes and the right stage highlights.

Stages (each maps to something implemented):

1. **Import** — a file is parsed into segments
2. **Translate** — a translator works with TM and terminology suggestions
3. **Revise** — a different qualified person reviews; self-review is blocked
4. **Evaluate** — quality is scored against named categories
5. **Deliver** — evidence accompanies the delivery; reporting is produced

**Animation:** the left column's text cross-fades on stage change (180ms). The right column's active stage
lifts (`translateY(-2px)`, border → cyan, 200ms). A vertical progress rail fills as stages complete
(`scaleY`, transform-only, no layout thrash).

**Reduced motion / mobile:** sticky is **disabled entirely below 1024px and under `prefers-reduced-
motion`**. The section becomes five stacked cards with the same content, revealed on scroll. This is the
one place where the mobile design is deliberately a *different composition*, not a shrink (`12` §4).

**Performance note:** the sticky implementation must use `position: sticky` + one `IntersectionObserver`
per stage — **no scroll-event listener, no `getBoundingClientRect` in a scroll handler.** A scroll listener
here is the most likely source of jank on the whole page (`13` §4).

**Accessibility:** the rail is decorative (`aria-hidden`). Stage content is in the DOM as an ordered list,
fully readable without JS. Focus order follows DOM order, not visual position.

---

## Section 7 — Managed services

**Purpose:** give Line B equal conceptual weight — deliberately **after** the platform proof, so it reads
as a peer with substance behind it rather than an upsell.

**Layout:** split, `0.55fr / 0.45fr`. Left: copy. Right: a **process diagram** (SVG) of the 8-step journey
compressed to 4 visual beats: *Enquire → Scoped → Quoted → Delivered*.

```
Eyebrow:  MANAGED LANGUAGE SERVICES
H2:       When the work needs to be delivered, not managed
Body:     Not every organization wants to operate a translation platform.
          TMU delivers completed translation projects: scoped, quoted,
          executed by qualified linguists, and accepted by you.
Bullets:  · Every project is scoped and quoted before work begins
          · Independent revision available on request
          · Legal, official and technical subject matter
          · Delivery stages stated in the quotation
CTA:      Request a quotation →
Micro:    Requests are reviewed individually; not every request is accepted.
```

**The micro-copy matters.** The Phase 29.2 brief requires that the site not imply every request is
accepted. Saying so pre-empts a credibility problem rather than creating one.

**Animation:** diagram draws in via `stroke-dashoffset` (600ms) when 30% visible, once. Copy fades up.
**Mobile:** copy first, diagram below at 100%, reduced to vertical flow.

---

## Section 8 — Professional network

**Purpose:** remove the institutional buyer's doubt about *who does the work*, without becoming a directory.

**Layout:** navy? No — `--vc-bg-band` (neutral-50), 480px. Left text, right a **schematic radial diagram**:
TMU at centre, four unlabelled role clusters around it (translate / revise / QA / subject-matter). No
individual names, no counts, no photos.

```
Eyebrow:  DELIVERY CAPACITY
H2:       Coordinated by TMU, not assembled per project
Body:     TMU coordinates a professional network of translators, revisers,
          proofreaders, quality-assurance professionals and subject-matter
          specialists. TMU selects and coordinates; you contract TMU.
CTA:      How delivery works →   (/services/process)
```

**Hard prohibition:** no "2,000+". No "verified", "vetted", "certified". No individual profiles. No
browsing. (`phase29-2/12` §4 — the figure is owner-supplied and unverified.)

**Gated variant:** if the owner confirms the figure and authorises its publication (`14` §8 **D7**), it may
appear as a single statistic *below* this section, attributed as approximate and current-as-at a stated date.
It never appears in the hero, never in the H2, and never as an animation counter. **The section as designed
above works with or without it** — that is deliberate, so that D7 does not block Stage 2.

**Animation:** diagram nodes fade in radially, 60ms stagger, once.

---

## Section 9 — Integrated enterprise

**Purpose:** name the third offering without competing with the first two.

**Layout:** single centred panel on white, max 980px, with a **two-column "you get" split** inside:
Platform scope | Service scope, joined by a "+" glyph.

```
Eyebrow:  INTEGRATED ENTERPRISE
H2:       Platform and delivery capacity under one engagement
Body:     Some organizations need both: controlled internal translation
          operations and professional capacity for what they cannot staff.
          ANP/TMU can combine a VeritasCAT deployment with contracted
          translation services under a single engagement.

[ Platform: configuration, workflow, quality governance ]
                                    +
[ Services: professional capacity, project management, QA ]

CTA:      Discuss an enterprise arrangement →   (/enterprise)
Micro:    Scope, configuration and service levels are agreed individually.
```

**No package, no tier name, no SLA** — Line C is not productised (`phase29-2/05` §2).

---

## Section 10 — Industries

**Purpose:** let a sector buyer self-identify fast.

**Layout:** 6 tiles in a 3×2 grid at `lg`, 2×3 at `md`, single column at mobile. **Text-led, no photos**
(`04` §7).

Legal & notarial · Government & public sector · Technical & engineering · Healthcare & life sciences ·
Corporate & enterprise · Agencies & LSPs

Each tile: name, one line, link to `/industries#anchor` or the relevant service page.

**Animation:** 60ms stagger fade-up, once.

---

## Section 11 — Quality and governance

**Purpose:** the differentiator that is *actually* supported by evidence — Phase 29.1 found buyers demand
process evidence and evaluate quality themselves (11/16).

**Layout:** split. Left: heading + 3 short paragraphs. Right: a **quality ledger** visual — a table-styled
panel showing categories, thresholds, and adjudication state, using the existing `QualityPreview`.

```
H2:       Quality that is evaluated, not asserted
Body:     Translation quality is scored against named categories, with
          adjudication when evaluators disagree. Delivery carries its
          evidence with it.
```

**Careful wording:** do **not** claim buyers require this (Phase 29.1: 0/16 asked for MQM). Say what it
*is*, not who *demands* it.

---

## Section 12 — Trust: what we do and do not claim

**Purpose:** convert honesty into credibility. This section exists because VeritasCAT cannot show badges.

**Layout:** `--vc-bg-inverse` (navy-deep). Two columns: "What is implemented" / "What we do not claim".

| What is implemented | What we do not claim |
|---|---|
| Role-scoped access and separated duties | No ISO 27001, ISO 17100 or SOC 2 certification |
| Organisation-isolated customer data | No uptime SLA |
| OIDC single sign-on and SCIM provisioning | No "certified" translation service |
| Signed webhook delivery | No measured accuracy percentages |
| Reporting in JSON, CSV and PDF | No customer counts or testimonials |

**This is the boldest section on the page**, and the most defensible. No competitor studied does it
(`03` §8). It converts the absence of badges into evidence of discipline.

**Animation:** none beyond the standard reveal. A section this blunt should not feel playful.

**Accessibility:** the two columns are a real `<dl>` or a two-column table with headers — not two divs of
text, so screen readers get the pairing.

---

## Section 13 — Closing conversion

**Purpose:** final dual CTA.

**Layout:** white, 420px, centred. H2 + two buttons side by side + micro-copy line.

```
H2:       Two ways to start
CTA 1:    Use the VeritasCAT platform →   /request-demo
CTA 2:    Get professional translation services →   /request-quote
Micro:    Evaluation and licensing discussed directly. Quotations scoped individually.
```

**No form here.** Both CTAs route to the staged destinations (`05` §6).

---

## Section 14 — Footer

Full institutional close. Per `05` §4: four columns + institutional band. Includes the ANP/TMU statement,
legal placeholders, and **no badges**.

---

## Content and claims discipline for the whole page

| Claim type | Rule |
|---|---|
| Capability statements | Must be implemented in code (`09` classification) |
| Institutional statements | ANP/TMU relationship only, as stated in `phase29-2/02` |
| Network size | **No number.** Qualitative only |
| Certifications | **None.** Explicitly disclaimed in §12 |
| Customers / logos / testimonials | **None** |
| Accuracy percentages | **None** |
| Prices | **None** |
| Response times | Only if operationally true |
| "Certified translation" | Only with "where legally authorised and applicable" |

## What makes this page premium (the design thesis)

1. **Restraint over decoration.** No gradients beyond one, no glass, no glow, three shadow levels.
2. **Two doors, equally weighted, everywhere.** Header, hero, offerings, closing.
3. **Product evidence in place of social proof.** Because social proof does not exist.
4. **One sticky moment, not five.** Motion is rationed and therefore meaningful.
5. **Type does the work.** Large, tight-tracked headings; generous line-height body; 68ch measure.
6. **Honesty as a design element** (§12), which no competitor can copy without giving up their badge wall.
