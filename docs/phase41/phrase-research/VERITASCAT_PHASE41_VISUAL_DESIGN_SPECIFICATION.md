# VeritasCAT Phase 41 — Visual Design Specification

**Direction name:** **Institutional Signal**  
**Reference posture:** Phrase’s scale, confidence and product-marketing rhythm; VeritasCAT’s navy/cyan
identity, evidence discipline and institutional provenance.

**One-sentence brief:** a dark, cinematic product stage; a wide, quiet reading canvas; real software
in the centre; an honest evidence system where Phrase would put logos and badges.

---

## 1. What changes from Phase 40

| Dimension | Phase 40 | Phase 41 |
|---|---|---|
| Canvas | 1,240 px | **1,320 px wide, 760 px reading measure** |
| Hero | 74 px max, split copy/product | **88–96 px display, product stage below/beside at 1,300 px** |
| Surface | Hairline editorial, 10 px radii | **24–40 px bands, 12–20 px media/cards, rounded pills** |
| Colour | Mostly white + navy, cyan accent | **Near-black hero, saturated capability fields, pale blue panels, cyan CTA** |
| Navigation | 5 groups, small drop panel | **8 groups, full mega panels, floating capsule, search** |
| Product presence | One static capture per section | **Large product stages, tabbed demonstrations, screen sequences** |
| Page template | Evidence record | **Hero → proof → tabs → product → mechanism band → FAQ → CTA**, capability field per page |
| Conversion | Closing section | **Repeated closing bands, persistent primary CTA** |
| Footer | Dark editorial | **Light-grey 5-column directory with rounded top, dark legal strip** |
| Motion | One-shot entrance + tabs | **Hero stage reveal, tab transitions, accordion, scroll-linked stage subtlety, hover** |

The typography and evidence components survive. The composition, scale and navigation change
substantially.

---

## 2. Colour system

All values are new semantic tokens; existing Phase 36 tokens remain available underneath.

### 2.1 Core

| Token | Value | Use |
|---|---|---|
| `--p41-ink` | `#071018` | Darkest hero/console ground |
| `--p41-navy` | `#0B2433` | Deep navy panel |
| `--p41-navy-brand` | `#183852` | Brand navy |
| `--p41-cyan` | `#06BEEF` | Signal, primary CTA, active state |
| `--p41-cyan-deep` | `#02719A` | Accent text on light |
| `--p41-cyan-soft` | `#8EE6FA` | Accent on dark |
| `--p41-canvas` | `#F6F7F4` | Warm off-white page ground |
| `--p41-white` | `#FFFFFF` | Cards and reading surfaces |
| `--p41-mist` | `#EEF2F3` | Pale section band |
| `--p41-blue-10` | `#EAF2FF` | Pale blue editorial/architecture panel |
| `--p41-line` | `#D7E0E4` | Hairline borders |
| `--p41-text` | `#101820` | Primary text |
| `--p41-body` | `#425563` | Body copy |
| `--p41-muted` | `#5B7080` | Metadata, captions, limits |
| `--p41-rule-dark` | `rgb(255 255 255 / 14%)` | Rules on dark |

### 2.2 Capability fields

Each capability can set a field class on its hero and selected bands. The field changes the ground
and the accent, not the whole page.

| Field | Ground | Accent | Used by |
|---|---|---|---|
| **Production** | `#062D3B` deep teal | `#06BEEF` | Translation production, file formats |
| **Assets** | `#07372F` deep green | `#47D7B0` | Translation memory, terminology |
| **Control** | `#0C2340` deep blue | `#6BA8FF` | Quality, review, workflow |
| **Evidence** | `#30220B` deep bronze | `#E0A63A` | Reporting, delivery |
| **Assurance** | `#251733` deep plum | `#C6A6FF` | Security, API, identity |
| **Institution** | `#F1EADF` warm paper | `#183852` | Services, About, legal |

These are deliberately not Phrase’s exact greens/oranges/violets. They are darker, institutional
fields that still give each capability a recognisable world.

### 2.3 Contrast rules

- Body text ≥ 4.5:1; large text ≥ 3:1.
- Cyan is not body text on white; use `--p41-cyan-deep`.
- On dark fields, body copy uses `rgb(230 241 246 / 72%)` or an explicit light token, never a
  translucent colour without a computed check.
- The saturated cyan closing band uses **navy text**, not white, for contrast.
- Every photographic/product capture has a caption with a dark text ground; no text over UI pixels
  without a solid chip.

---

## 3. Typography

Keep the existing faces; they are already licensed and loaded.

| Role | Face | Size | Weight | Line | Notes |
|---|---|---|---:|---:|---|
| Hero display | **Sora** | `clamp(52px, 6.8vw, 92px)` | 560–600 | 0.96 | tight tracking −0.045em |
| Hero emphasis | **Newsreader italic** | same | 400 | 1.0 | one phrase only, cyan-soft |
| Section H2 | Sora | `clamp(36px, 4vw, 54px)` | 580–620 | 1.04 | max 20ch |
| Subsection H3 | Sora | 22–28px | 600 | 1.15 | |
| Lede | Instrument Sans | 18–20px | 400 | 1.6 | max 64ch |
| Body | Instrument Sans | 16px | 400 | 1.65 | max 72ch |
| Small body | Instrument Sans | 14px | 400 | 1.6 | |
| Eyebrow | Instrument Sans | 11px | 700 | 1.4 | 0.14em tracking, uppercase |
| Button | Instrument Sans | 14–15px | 650 | 1.0 | |
| Metadata | mono | 9–11px | 500 | 1.4 | routes, evidence IDs, manifest |
| Arabic | Noto Sans Arabic | inherit | 400 | 1.85 | no tracking |

**Type rules**

- One italic/editorial phrase per heading. Do not italicise whole sentences.
- No all-caps long sentences.
- Use sentence case in headings; uppercase only for eyebrows and 2–4 word labels.
- Body copy is 16 px minimum. Captions may be 12 px, metadata 10–11 px, but not core prose.
- Arabic text must never receive letter-spacing. Latin identifiers inside RTL use `<bdi>`.

---

## 4. Layout

| Token | Value |
|---|---|
| Max wide | **1,320px** |
| Reading measure | **760px** |
| Gutter | 28px desktop / 20px mobile |
| Section padding | `clamp(72px, 8vw, 124px)` |
| Hero top padding | 48–72px under a 78px header |
| Large band radius | 28px (full-bleed sectional band) |
| Card radius | 12px |
| Media radius | 18px |
| Button radius | 999px |
| Grid | 12 columns; 3-column card sets; 2-column splits; 4-column mechanism rail; 2/3 asymmetric editorial splits |

The page should alternate:

```
dark hero
→ light reading band
→ pale blue product band
→ white card/sequence band
→ saturated evidence band
→ light resource band
→ cyan closing band
→ light footer
```

Do not use the same background for three consecutive sections. Do not turn every section into a
3-card grid.

---

## 5. Header and navigation

**Desktop**

- Sticky **floating white capsule** inside a 1,360px shell, 12–16 px from the top, radius 16px,
  subtle shadow. The page scrolls behind it.
- Brand logo at left; 8 menu triggers at 13.5px/650; right utilities: Search, Pricing, Sign in,
  primary “Explore platform”.
- On dark pages the capsule is white; on service pages it remains white.
- Panels are full-width white rounded 20px, anchored under the capsule, with 2–3 columns:
  - Platform: 2 columns of capability entries with line icons and 1–2 line descriptions, plus an
    “Architecture” card.
  - Solutions: three columns (team, content, industry) + a featured “real product evidence” card.
  - Services: two columns (managed services, process/integrated) + a boundary note.
  - Trust: 2 columns (security, verification, register) + absence statement.
  - Resources: 2 columns + a “product tour” card.
  - Company: about, contact, commercial, legal.
- Search opens a full-width command panel with client-side route search. No external search service.
- Keyboard: Escape closes; focus returns; arrow keys move within menu (proposal).

**Mobile**

- White top bar, logo, search, menu toggle.
- Full-screen accordion with each group’s links; primary CTA pinned at bottom.
- Accordion sections open without navigating; the group label link is secondary.
- No horizontal scrolling in nav.

---

## 6. Hero system

### 6.1 Homepage hero

- Full-bleed near-black/navy `--p41-ink` field with a subtle cyan grid/orb and a fine noise or
  gradient. No stock video.
- 88–92px headline left, 3–5 lines, with one Newsreader italic phrase in cyan.
- 18px lede, max 56ch.
- Two actions: cyan “Explore the platform”, ghost “See the product tour”.
- A small “TMU · ANF” provenance line.
- On the right or below: a **product stage** 1,180–1,300px wide, with a real C05 screenshot at a
  legible scale, rounded 18px, a hairline frame and two explanatory labels.
- Optional: a slim announcement strip for the product tour / resource library, not a fake product
  launch.

At 1440 the first viewport should show the headline, actions, and the top half of the product stage.

### 6.2 Product page hero

- Capability field ground (deep teal/blue/bronze/plum) with a large H1 at 64–76px, one-sentence
  lede, one CTA, and a large C02/C05/C09/C10/C17 capture or a product stage.
- A breadcrumb and a small evidence line.
- No logo carousel or awards.

### 6.3 Service hero

- Warm paper field with navy type, an institutional “protocol” panel at right; no product screenshot.
- 56–64px H1; a clear boundary note.

---

## 7. Components

### 7.1 Mechanism rail (substitute for logo carousel)

Four items on white after the hero:

```
24 formats           5 report families       6 roles              Conditional Ed25519
Documents and strings Reports computed      Access boundaries    Verified when configured
```

Each item is a link to the page that proves it. No logos. This is the single most important
"Phrase-like" trust rail adapted to VeritasCAT.

### 7.2 Product stage

- One large real capture.
- Solid dark frame, 18px radius, 1px light inner border, 0 24px 80px shadow.
- Optional tab rail above or beside it.
- A solid caption strip below with title, route, role, what it is and synthetic-data qualifier.
- Annotation chips are allowed only when pointing to a real element; max 2 per capture.
- No fake browser chrome unless the chrome itself is part of the product experience. A thin app
  window bar is acceptable; no invented operating system or device mockup.

### 7.3 Tabbed proof set

- Vertical tab list (desktop) / horizontal scroll or accordion (mobile).
- Each tab has: index, label, one-line promise.
- Active tab has a dark filled row; content panel has a white ground and a large capture or diagram.
- 250ms cross-fade/translate; no auto-advance.
- Keyboard: arrow, Home/End.

### 7.4 Evidence band

- Saturated cyan/blue or deep teal full-bleed band with navy/white text.
- A short statement, four mechanisms, and a CTA.
- No logo wall, no badges, no testimonial carousel.
- For VeritasCAT: “What can be checked” — package digest, manifest fingerprint, conditional
  signature, immutable state.

### 7.5 Capability rows

- Two-column ledger or a 3-column card set.
- Each row: capability, one-sentence meaning, evidence ID/link.
- Border top/bottom, no box shadow.
- On mobile a single column.

### 7.6 Limitation block

- Light paper/white, 1px rule, left accent navy.
- Title: **What this page does not claim.**
- 3–6 specific limits.
- This is the signature component. It must appear on every capability page and on the platform hub.

### 7.7 FAQ accordion

- Full-width rows, no card.
- 3–8 questions, 1–3 paragraph answers, a link at the end.
- Keyboard-operable `<button>` with `aria-expanded` and a visible focus ring.
- Answers always in the DOM, not fetched on click.

### 7.8 Resource cards

- Three cards per rail, image/visual on top, category label, title, 2-line description, link.
- Images may be real captures or original abstract plates; no stock photography.
- The library hub uses 2–3 rails: Start with the product, Trust documentation, Understand the
  platform.
- No empty blog rails.

### 7.9 Closing CTA band

- Full-width **cyan** rounded band (radius 28) with navy text.
- Headline 32–44px; one line of support; two actions (navy filled, ghost).
- On every commercial page, not only the homepage.
- On service pages, use warm paper/navy instead of cyan to preserve the offering boundary.

### 7.10 Footer

- Light grey `#F1F2EF` with a 40px top radius.
- Five columns: Brand/statement; Platform; Solutions; Services/Trust; Company/Resources.
- 13–14px links; dark legal strip.
- No newsletter form.
- Social links not needed until real accounts are approved.

---

## 8. Page templates

| Template | Pages | Shape |
|---|---|---|
| **Home** | `/` | 12 movements, alternating dark/light/cyan |
| **Platform hub** | `/platform` | architecture map, capability index, FAQ |
| **Capability** | 9 existing + file formats | hero field, product stage, tabs, mechanism band, rows, limits, FAQ |
| **Audience** | LSP, enterprise, institutions, translators | hero, problem, product evidence, boundary, limits |
| **Use case / industry** | 4 new + 8 industry | context, capability fit, evidence, availability caveat |
| **Service** | 10 service pages | warm paper/navy, process, scope, roles, boundary, inquiry status |
| **Trust document** | security, verify, capability register | dark documentary hero, sticky contents, factual sections, no cards |
| **Resource library** | library, product tour, FAQ | rails of evidence, interactive tour, no fake articles |
| **Pricing** | pricing, commercial | three engagement structures, comparison, FAQ, no prices |
| **Company** | about, contact | institutional narrative, no invented facts |

---

## 9. Product capture treatment

- C05 is the lead hero capture on the homepage and translation production.
- C09 review, C10 quality, C17 delivery are the three proof chapters.
- C01 platform control and C03 project states support the platform story.
- C06 / C08 / C12 / E01 / E02 support audience, terminology, reporting and verification pages.
- Never use C11, C14, C15, R04 or R05.
- Every image is served as WebP with PNG fallback; captions and provenance are text.
- At 1440, a full product stage is 1,180–1,300px wide; do not shrink a 1440 capture below 900px in
  a desktop reading context. On mobile, use a tall, legible crop plus a link to the full capture,
  not a 390px-wide whole screenshot.

---

## 10. Responsive behaviour

| Breakpoint | Rules |
|---|---|
| ≥1,280 | 1,320px canvas; 4-col mechanism rail; mega menus; 92px hero |
| 1,080–1,279 | 1,200px canvas; 3-col cards; header switches to mobile at 1,080 |
| 900–1,079 | 2-col splits; 2-col cards; large captures crop to the relevant region |
| 720–899 | single-column; 2-col mechanism rail; tabs become accordion |
| 520–719 | 1-col; 56px hero; buttons full width; 5-column footer becomes 2 |
| 320–519 | 1-col; 40–48px hero; 20px gutter; no fixed-width table; FAQ rows |

Zero horizontal overflow at 1920, 1440, 1024, 768, 390, 375 and 320. Product images do not become
unreadably small; use crops.

---

## 11. Motion

| Where | Motion | Time | Constraint |
|---|---|---|---|
| Homepage hero | Headline/riser and product stage settle | 500–700ms once | Transform only; no opacity-zero at rest |
| Hero stage | 1% scale/4px pan | 700ms | No looping when off-screen |
| Product tabs | Cross-fade/translate | 250ms | Focus moves; no auto-advance |
| FAQ | Height/opacity of answer | 200ms | ARIA state, keyboard |
| Evidence band | A line draws once when in view | 500ms | Reduced motion renders final state |
| Cards | 1px lift + border/colour | 160ms | Hover only |
| Capture reveal | 6px rise | 300ms | Content visible at rest |

No scroll-jacking, no auto-playing video with sound, no particle systems, no perpetual animation, no
content hidden behind motion. `prefers-reduced-motion: reduce` removes all transform/transition
duration and leaves the final state.

---

## 12. Accessibility and RTL

- One H1 per page.
- Skip link, landmarks, focus-visible, 2px ring with light/dark variants.
- Tabs, accordions and mega menus keyboard-operable.
- Alt text describes the screen; captions are text.
- Contrast checked at every surface before sign-off.
- Body text 16px; labels may be smaller but must meet contrast.
- No text over busy screenshots without a solid chip.
- Logical properties throughout; RTL mirrored affordances; Latin identifiers isolated with `<bdi>`.
- Arabic/Dari/Pashto text: no letter-spacing, line-height 1.85, Noto Sans Arabic.
- Public UI remains English until approved translations exist; the system supports RTL and displays
  real Arabic-script specimens.

---

## 13. What makes it look premium without copying Phrase

1. **Scale**, not decoration: a 92px hero and 1,300px product stage.
2. **One large object per section**, not five small cards.
3. **Wide negative space** around the product.
4. **A small number of saturated bands**: hero, evidence band, closing CTA.
5. **A consistent type system** with a single editorial italic accent.
6. **Real product imagery** and honest labels.
7. **Capability colour fields** instead of one flat navy.
8. **A mega navigation that behaves like a product catalogue**, not a sitemap dump.
9. **A trust band built from mechanisms**, not logos.
10. **A clear next action on every page**, without pretending a blocked workflow exists.

The distinguishing move is the **evidence-first enterprise site**: Phrase proves itself with
customers; VeritasCAT proves itself with the product, the record and explicit limits. The visual
language should make that difference feel deliberate, not apologetic.
