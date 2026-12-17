# Phrase — Design System and Visual Analysis

**Date:** 2026-12-17  
**Basis:** computed styles and screenshots from the live English site at 1440, 768 and 390 CSS px.
All values below are measurements, not marketing descriptions.

---

## 1. The design thesis

Phrase’s visual system is **enterprise campaign design**, not editorial publishing. It combines:

1. A very large, light-weight display face on a near-black hero.
2. A single rounded white header capsule floating above the page.
3. Huge saturated colour fields, one per product or campaign.
4. Large, uncluttered product/media panels with 24–40 px radii.
5. A wide 1,334 px canvas with a 778 px reading measure.
6. A repeated rhythm of statement → proof → product → trust → FAQ → CTA.
7. A persistent “Request a demo” action on every commercial page.

The result feels expensive because the type is oversized, the spacing is generous, the imagery is
large, and the page does not fill every row with small cards. It is not complex CSS. It is a
disciplined scale and a large asset budget.

---

## 2. Typography

**Family:** Inter throughout. No display/body pairing. The same face carries 88 px headlines,
16 px body and 14 px navigation. The identity comes from weight and scale, not from a second face.

| Role | Size | Weight | Line height | Letter spacing |
|---|---:|---:|---:|---:|
| Homepage H1 | **88 px** | 400 | 88 px (1.0) | −3 px |
| Product H1/H2 | 56–72 px (observed) | 400–500 | 1.0–1.1 | tight |
| Section H2 | **40 px** | 700 | 48 px (1.2) | normal |
| Section H3 | 20–24 px | 600–700 | 1.3 | normal |
| Body | **16 px** | 400 | 24 px (1.5) | normal |
| Navigation | **14 px** | 700 | 21 px | normal |
| Buttons | **14 px** | 600 | 16.8 px | normal |
| Small labels | 12–14 px | 600–700 | 1.4 | normal |

**Why this works:** the huge 88 px headline has a low 400 weight, so it reads as a statement rather
than shouting. Section headings are much smaller but bold, which creates a clear second level.
Body copy is a conventional 16/24.

**Measure:** 778 px maximum for body copy; 1,334 px wide content band. On a 1,440 px viewport this
leaves 53 px side margins and a 1,334 px canvas. That is much wider than a classic 1,180 px
marketing container. The wide canvas is essential to the product screenshot scale.

---

## 3. Colour

Phrase’s palette is a brand-neutral near-black plus a bright campaign palette. Measured values:

| Role | Value | Use |
|---|---|---|
| Ink / near-black | `#181818` | Body text, header wordmark, dark CTA pill |
| White | `#FFFFFF` | Page ground, floating header capsule, cards |
| Light grey | `#F4F4F4` | Logo wall, resource/footer bands |
| Hero black | near-black / video overlay | Homepage hero |
| Phrase blue | `#1080FC` | Trust band, integrations accents |
| Action teal | `#03EAB3` gradient to translucent teal | Hero CTA |
| Warning yellow | `#FFE300` | Closing conversion band |
| Pale blue | `#E9F0FF` / pale blue surfaces | Platform summary, Atlas cards |
| Pale grey-blue | `#F3F4F7` | Cards and panels |

**Product colour worlds** (measured from page assets, not necessarily exact CSS tokens):

| Product / page | Dominant field |
|---|---|
| TMS | Deep green → mint |
| CAT editor | Emerald / teal |
| Strings | Bright blue |
| Studio | Dark violet / black |
| Language AI | Burnt orange |
| AI Solutions | Purple / dark navy |
| Website localization | Teal green |
| Document translation | Violet |
| Enterprise | Red-orange |
| Integrations | Dark red-orange |
| Solutions hub | Deep blue |

The product palette changes at the page level, not through small accent chips. A TMS page is
unmistakably green; a Studio page is unmistakably dark violet. This creates a suite of distinct
products without fragmenting the navigation.

**For VeritasCAT:** adopt a single navy/cyan brand field with **capability colour families** drawn
from that brand (cyan, teal, blue, amber, green) rather than importing Phrase’s exact colours. A
capability should be recognisable by its page field, not by a different logo.

---

## 4. Layout and spacing

| Property | Measurement |
|---|---|
| Max wide width | **1,334 px** |
| Max reading measure | **778 px** |
| Side margin at 1440 | 53 px |
| Header height | **~103 px** (floating capsule) |
| Large section padding | 56–80 px vertical; up to 120 px internal horizontal for trust panels |
| Hero height | ~710 px on homepage, product hero ~430–520 px |
| Card radius | 12–24 px; large bands 40 px |
| Button radius | **25 px** (pill) |
| Button height | **49 px** |
| Grid | 3 columns for solution/integration cards; 4 columns for “Beyond” cards; 2 columns for feature splits |
| Section rhythm | Black hero → white/light band → pale colour panel → white band → saturated trust band → white → yellow CTA → grey footer |

The page alternates full-bleed bands with contained 1,334 px groups. Not every section is the same
width: some bands are full-bleed, some are wide rounded cards inside the band. That alternation is
the visual rhythm.

---

## 5. Components

### 5.1 Header

- Floating white capsule, rounded bottom corners, fixed at top with a small shadow.
- Black wordmark at left.
- Eight 14 px/700 text triggers with chevrons.
- Right: Login, black demo pill, search icon, globe.
- On scroll, the capsule remains white over dark and light sections.
- On mobile: full-screen white accordion; demo pill pinned at bottom.

### 5.2 Mega-menu

- White rounded panel, 994 px wide on Platform, 816 px on Solutions, 1,334 px on Resources.
- Platform: two columns of icon + label + two-line description, plus one “Explore” link.
- Solutions: three columns (use case, industry, value) with simple icon + label links.
- Resources: two columns plus a pale Insights card.
- The panel overlays the hero rather than pushing content.
- No dark backgrounds, no nested submenus in the first level.

### 5.3 Hero

- Full-bleed black/colour field with background video or a large 3D render.
- Floating announcement card (160–720 px wide) at top left on the homepage.
- H1 at 88 px; body at 16–18 px; one CTA.
- No complex card stack. The hero is mostly empty space, type and one visual.
- Product pages use a bright page-specific field and a single product screenshot or render.

### 5.4 Logo carousel

- White/light band immediately after the hero.
- 7–8 logos visible, 246 × 80 asset boxes, 300 px gaps.
- Some logos carry a “Case Study” chip.
- Arrow controls; the carousel is a confidence rail, not a feature.
- On mobile it becomes a horizontally scrollable strip.

**VeritasCAT substitute:** a **mechanism rail** — four verifiable facts (24 formats, 5 report
families, 6 roles, conditional Ed25519) with short captions, not fake logos.

### 5.5 Pillar tabs

- Vertical tab list on the left (white text or dark text depending on panel).
- Right: a 2-column split with a large illustration and copy.
- The active tab is indicated by a dark pill/underline.
- The panel is pale blue with a 24–40 px radius.
- On mobile the tabs become a stacked accordion.

### 5.6 Product screenshot / media panel

- Large, often 1,300 px wide.
- Framed by a rounded container, not a heavy browser chrome.
- Background is removed or blurred behind it; the image is the object.
- Images are accompanied by 2–4 sentences and one CTA.
- No small screenshot galleries on the homepage; one large screen per argument.

### 5.7 Number / proof band

- Large 48–64 px numbers, one line of label, 3–4 items.
- Often on white or pale blue with no cards.
- Phrase can use 99.9%, 200k+, 3,600+, 500+, 2B+.
- **VeritasCAT cannot use these.** The equivalent is a **mechanism band**: “24 formats · 5 report
  families · 6 roles · Ed25519 when configured”. Each item links to the page that proves it.

### 5.8 Trust / customer logos

- Logo wall or a bright blue band with quote, badges, award seals and a link.
- Repeats on product, solution, role, about and security pages.

**VeritasCAT substitute:** the capability register, the delivery-attestation record, the
institutional provenance line and a direct “what we do not claim” block. No logos or badges.

### 5.9 Cards

- White or light grey, 12–16 px radius, 1 px border.
- Icon at top-left; title 20–24 px; body 14–16 px; text link at bottom.
- Solution cards are a 3-column grid with 1:1 spacing.
- Customer cards are image-led, 3 columns.
- Integration cards are logo-led, 3 columns.
- Phrase avoids repeating the same card grid in consecutive sections; it alternates card grid,
  split, tabs, numbers and full-bleed band.

### 5.10 Accordion FAQ

- Full-width rows, 1 px rules, black circular plus/arrow affordance at right.
- The answer expands inline; no card background.
- Used on platform, product, solution, pricing, why and industry pages.
- Questions are genuine procurement objections, not SEO filler.

### 5.11 Conversion band

- Full-width yellow (#FFE300) rounded rectangle.
- Large black heading; two pill actions: black primary, white secondary.
- Repeated at the end of nearly every commercial page.
- Very high contrast; impossible to miss.

**For VeritasCAT**, a saturated cyan band can perform this role, but the page must not become a
collection of coloured bands. Use one yellow/cyan closing band, not five.

### 5.12 Footer

- Light grey, 40 px top radius, five columns, small 13–14 px links.
- Legal strip separated by a rule; social icons at far right.
- No newsletter form on the footer capture; newsletter is a separate page.

---

## 6. Product visuals

Phrase uses four visual classes:

1. **UI screenshots** — large, high-resolution, presented as the product itself.
2. **Product renders / abstract 3D** — ribbons, waves, translucent shapes in the page’s colour.
3. **People photography** — testimonial portraits, role tiles, about pages. Frequently stock-style.
4. **Customer imagery** — client logos, case-study photos.

**VeritasCAT constraints:** no customer logos, no testimonials, no stock people, no fabricated
product UI. Its visual classes must be:

1. **Real UI captures** — C01, C03, C05, C06, C08, C09, C10, C12, C17, E01, E02.
2. **Original abstract institutional artwork** — existing `/art` plates, used sparingly.
3. **Typographic / ledger compositions** — institutional provenance, capability registers,
   verification records.
4. **Product-derived diagrams** — architecture, workflow, verification chain, file-format matrix.

The product capture must remain the largest visual object on product pages. Abstract art may carry
institutional/editorial moments but must never occupy a position where a reader expects the product.

---

## 7. Interaction and motion

Observed:

- Background video in the homepage hero, darkened and cropped.
- Tab transitions inside platform/product pages (vertical tab list).
- Logo and testimonial carousels with arrows.
- Accordion FAQ.
- Sticky floating header.
- Hover on cards: subtle lift/colour, link underline.
- Scroll reveal: sections fade/translate in; product images scale slightly.
- Mobile: full-screen menu accordion, stacked cards, horizontal logo strip.

No scroll-jacking, no perpetual particle systems, no long cinematic sequences. Motion is functional:
tabs, carousel, accordion, reveal, hover. The most expensive motion asset is the hero video.

**VeritasCAT motion plan:** hero product reveal (one-shot), tabbed product tour, accordion FAQ,
carousel of evidence plates (only if controls present), hover lifts, and a verification-chain draw.
No video unless a real approved recording is available. Reduced motion must render all content
without animation.

---

## 8. Responsive rules

| Breakpoint | Behaviour |
|---|---|
| ≥1,280 | 1,334 px wide canvas; 3–4 column grids; mega menu; 88 px hero |
| 1,024–1,279 | 3-column grids tighten; header collapses to mobile at ~1,024; hero type reduces |
| 768–1,023 | 2-column feature splits; cards 2-up; logo rail scrolls; product image crops |
| 390–767 | Single column; 40–48 px hero; full-screen accordion menu; cards full width; tables become accordions |
| 320–389 | same as mobile; 16 px gutters; no horizontal overflow |

The mobile page is not a compressed desktop. It removes decorative media, stacks everything, keeps
the product image large, and turns tab sets/tables into accordions.

---

## 9. Accessibility observations

Phrase’s site has descriptive alt text on product images and a visible accessibility statement on the
CAT editor page. It uses high-contrast black/white and very large type. But this research did not
run axe or a screen-reader session, and Phrase does not claim WCAG conformance on the pages read.
The visual system is not sufficient evidence of accessibility. VeritasCAT’s own standard remains the
Phase 36/40 audited baseline: one H1, visible focus, keyboard menus, reduced motion, contrast and
zero overflow.

---

## 10. What creates the “mature enterprise” feel

1. **A wide canvas with enormous product images.**
2. **One hero action, repeated everywhere.**
3. **A consistent 40 px section heading and 88 px homepage headline.**
4. **A single font with a very wide weight/scale range.**
5. **A product-specific colour field per product page.**
6. **A trust component that repeats across the commercial pages.**
7. **A closing band that is impossible to miss.**
8. **A consistent page skeleton: hero → proof → benefit tab → product image → numbers → integrations →
   trust → FAQ → CTA.**
9. **Enough page depth to answer a procurement question without leaving the site.**
10. **A resource hub that signals expertise, not a blog placeholder.**

The lesson is not “use more sections”. It is “use a small number of large, confident components and
give them enough space.”
