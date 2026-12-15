# PHRASE_PRODUCT_ECOSYSTEM_AND_DESIGN_SYSTEM.md

**Deliverable 3 of 6 — Phase 37**
Two subjects: (A) what Phrase sells and how the site explains it; (B) the reusable design system
that makes it feel like an enterprise software company.

**Evidence standard.** Capability claims are classified on the same scale used by the existing
VeritasCAT capability register (`docs/market-research/04-veritascat-capability-evidence.md`):
**Demonstrated** (a screenshot or interactive element shows it), **Described** (prose states it),
**Claimed** (asserted in marketing language with no supporting artefact), **Unverified** (cannot be
confirmed from the public site). This document never asserts Phrase's *product* capabilities as
fact — only what the *website* does.

---

# PART A — The product ecosystem

## A1. The portfolio, as the website presents it

| Product | Category the site assigns it | One-line proposition (site's own words) | Evidence class |
|---|---|---|---|
| **Phrase TMS** | Translation management | "Automates, translates, and manages content with intelligence and at scale" | Described |
| **Phrase Strings** | Software/string localization | "Keeps product copy and translations aligned as teams iterate, so localization isn't a separate end-of-cycle task" | Described |
| **Phrase Studio** | Audio/video localization | "Upload any recording and Phrase Studio instantly generates high-accuracy transcripts, subtitles, and natural-sounding voiceovers in over 100 languages" | Claimed |
| **Phrase Portal** | Self-service translation for employees | "Provide AI translation to every employee … using your glossaries, memories, and brand standards" | Described |
| **Phrase Language AI** | MT/LLM layer | Routing "across 30+ engines and LLMs", BYO engine | Claimed (count) / Described (mechanism) |
| **Phrase NextMT / Next GenMT** | Own MT engine | Named as the in-house engine | Claimed |
| **Phrase Custom AI** | Fine-tuned/private models | "Deployed Models" is a *priced line item* | Described via pricing table |
| **Phrase Orchestrator** | Visual workflow builder | "Route content by type, trigger quality gates, and manage handoffs between human and AI, all from a visual builder. No code required." | **Demonstrated** (workflow-builder screenshot) |
| **Phrase Analytics** | Reporting | "Track quality, throughput, cost, and time-to-market" | Described |
| **Phrase Atlas** | Conversational layer | "Describe what you need in plain language, and Atlas configures projects, builds workflows, and pulls reports" | Described |
| **MCP server** | Agent integration | Agents "request translations, check quality, and pull terminology" via Model Context Protocol | Described (links to a public GitHub repo) |
| **Managed Outcomes** | **Service** | Listed under `/platform/` | Unverified |
| **Success Plans** | **Paid support tiers** | "Personalized consulting", "dedicated solution architect" | Described |

**Note the two non-software entries under `/platform/`:** `managed-outcomes` and `success-plans`.
Phrase's platform page sells *services* alongside software — the same three-way structure
(software / services / combined) that VeritasCAT already uses. That is a useful confirmation, not a
coincidence: enterprise language buyers do not want software-without-people.

## A2. The architecture the site claims

The `/platform/` page states a **three-layer model**, and every product page positions itself
inside it:

```
┌─ INTERFACES ──────────────────────────────────────────────────┐
│  Phrase TMS · Phrase Strings · Phrase Studio · Phrase Portal  │
├─ COMPOSABLE TECHNICAL FOUNDATION ─────────────────────────────┤
│  Orchestrator · MCP · APIs & CLI · 200+ integrations ·        │
│  Analytics · Ecosystem & deployment                           │
├─ INTELLIGENCE LAYER ──────────────────────────────────────────┤
│  Context → AI models → Evaluation → Transformation            │
│  (style guides, TMs, term bases, quality profiles)            │
└───────────────────────────────────────────────────────────────┘
```

And a second, orthogonal model — **four stages, "built to compound"**:

1. **Context** — style guides, TMs, term bases, MT glossaries, quality profiles, intent
2. **AI models** — routing across 30+ engines/LLMs, BYO engine, NextMT, Custom AI
3. **Evaluation** — quality profiles, AI checks, rule-based checks, QPS
4. **Transformation** — Auto Adapt, MT Optimize, BYO AI post-editing

**Why two models?** The layer diagram answers *"what am I buying?"*; the stages answer *"what does it
do to my content?"*. Both are needed: one is procurement, one is comprehension. VeritasCAT currently
has neither, and this is the single largest structural gap in our product story.

## A3. Capability map — what is demonstrable vs asserted

| Capability | Site evidence | Class |
|---|---|---|
| Segment-level CAT editing | Screenshot on `/platform/tms/`, `/platform/tms/cat-editor/` | **Demonstrated** |
| Terminology / term base management | Screenshot + pricing-table row | **Demonstrated** |
| Translation memory | Pricing-table row + prose across pages | **Described** |
| Quality assurance (rule-based) | Pricing row "Quality assurance"; prose on CAT editor | **Described** |
| LQA / MQM-style evaluation | "Manual LQA", `Quality Evaluation` page, QPS | **Described** |
| Visual workflow builder | Orchestrator screenshot | **Demonstrated** |
| Vendor management / multi-vendor bidding | Screenshot + prose on TMS and LSP pages | **Demonstrated** |
| Dark mode, 10 UI languages | Named explicitly on CAT editor + Translators | **Described** |
| In-context (website) editor | Prose on LSP page | **Described** |
| MT engine routing (30+) | Prose, no engine list on the marketing site (a `supported-mt-engines` page exists) | **Claimed** |
| 200+ integrations | Faceted hub; 22 individual pages published | **Described** (22 verifiable pages) |
| SSO / SAML 2.0 | Security page | **Described** |
| RBAC, audit logging, scoped API tokens | Security page | **Described** |
| SOC 2 Type II / ISO 27001 | Security page + badges + Trust Center behind NDA | **Claimed with external artefact** |
| 99.9% uptime | Repeated band, links to `status.phrase.com` | **Claimed, publicly checkable** |
| RTO 8h / RPO 6h | Security page | **Described** |
| MCP server | Links to a public GitHub repository | **Demonstrated** (code is public) |
| Atlas conversational setup | Screenshot + announcement | **Demonstrated** (UI) / **Unverified** (behaviour) |
| Multimedia dubbing/subtitles | Studio screenshots, dedicated solutions pages | **Described** |

**The key asymmetry:** Phrase can *demonstrate* only about a third of its capability set on the
marketing site, and it leans on **pricing tables and security statements** to carry the rest. The
comparison tables on `/pricing/` are effectively a second, denser feature catalogue — 6 tables,
~60 rows — doing work that feature pages cannot do at scale.

## A4. How the site expresses "one ecosystem"

Five recurring devices, in order of effectiveness:

1. **A shared component repeated everywhere** — the logo wall, the security band, the demo CTA.
   Consistency itself signals a single product.
2. **Explicit cross-links between products** — the Deliveroo story names Strings → Figma → TMS in
   adoption order. The customer's own journey becomes the ecosystem argument.
3. **The "one platform, every use case" block** on `/platform/` — four products, one sentence each,
   all saying "on the same intelligence layer".
4. **Pricing that bundles**: "All Phrase Products" is a line on every plan. You cannot buy TMS
   without Strings at the plan level.
5. **Language**: "platform", not "suite" or "products". The word choice is deliberate and appears
   in the H1 category name itself ("Language Intelligence Platform").

---

# PART B — The design system

**Method caveat:** without CSS I cannot measure type scales, spacing units, radii or colour values.
What follows is the *structural* system — the components, their order, and the rules that govern
them — which is what actually transfers to a rebuild. Where a visual judgement is inferred from
alt text or image filenames, it is marked *(inferred)*.

## B1. Global navigation

Reconstructable from breadcrumbs and page hierarchy:

- **Primary nav** (inferred from section hubs): Platform · Solutions · Industries · Integrations ·
  Resources · Company, plus a persistent **"Request a demo"** button.
- **Persistent CTA in the header** on every page including legal pages — visible in the fetched
  text of `/security/` and `/about/`, where "Request a demo" appears before the H1.
- **Breadcrumbs on every sub-page**, three levels deep (`Home | Platform | TMS | CAT editor`),
  rendered as part of the page content, not only in a nav bar.
- **Mega-menu structure** (inferred from the `parent` tree): each top-level item is a hub with 4–27
  children, so the menu must be a multi-column mega-menu. The `parent` grouping is the menu
  grouping — `/platform` has 15 children, `/solutions` 27, `/roles` 12, `/integrations` 22.

## B2. Typography *(inferred)*

- **Very large H1s** with a **two-tone treatment**: a plain half and an emphasised half. Seen in
  "The world's leading **Language Intelligence Platform**", "The world's most **powerful CAT**
  **editor**", "**Four stages. Built to compound.**". The split is used to put the category claim in
  a different weight, not for decoration.
- **Sub-headline as prose**, 1–2 sentences, never a bullet list at the top of a page.
- **All-caps section labels** in customer stories (`CHALLENGE`, `SOLUTION`, `WHY PHRASE?`,
  `STATS & FACTS`) — a functional device that makes a long narrative scannable.
- **Body copy is short**: benefit blocks are 2–3 sentences. The longest prose on any page is the
  security statement, which is *reference material* and is allowed to be long.
- **Numbers are typographically promoted** ("99.9%", "200K+", "1,245", "21 of 26 criteria") — set as
  the visual anchor of their block, with the label beneath in small text.

## B3. Colour *(inferred)*

Evidence is indirect but consistent: a dark navy/purple gradient family in hero imagery
(`P1424-*.jpg`, `Phrase-*-cosmic`, "dark blue cosmic background", "glowing blue and purple radial
light beams"), and **white/light content surfaces**. The security band and logo walls are on light
grounds. Accent is a saturated blue/violet. Imagery is heavily **brand-coloured abstract 3D** in the
"Beyond Translation" cards and **scene photography** in role tiles and content-type tabs.

## B4. Layout and grid *(inferred)*

- **Wide content column** — the platform page holds a three-layer diagram, a four-stage sequence and
  a 7-block capability grid, which requires a 12-column grid and wide measure.
- **Alternating rhythm**: full-bleed hero → contained content → full-bleed band (logo wall, security,
  CTA) → contained. The full-bleed bands are the rhythm markers.
- **Two-column split** is the default for benefit blocks: text one side, screenshot the other.
- **Six-tab sets** are common (platform pillars=5, CAT editor=3, solutions content types=6,
  integrations facets=3). Tabs are used **whenever more than three benefits exist**, which keeps
  page length constant while increasing capability density.

## B5. Buttons and CTA hierarchy

| Rank | Label | Style | Where |
|---|---|---|---|
| 1 | **Request a demo** / **Book a demo** | primary, filled | Global header, hero, closing band |
| 2 | **Get in touch** | primary/secondary | Pricing cards, enterprise pages, footer |
| 3 | **Explore <capability>** / **Discover …** | text link with arrow | End of every content block |
| 4 | **Read more** | text link | Cards, resources |
| 5 | **Flexible pricing** | variation | Feature pages (routes evaluators to price) |

**Rule:** exactly one **rank-1** CTA per screenful, repeated down the page; every content block ends
with a **rank-3** link that goes *deeper into the same subject*, never back to the homepage. The
site is a tree that always descends.

**Instrumentation:** every CTA carries a `button_id` query parameter. CTA identity is a tracked
object, not a style.

## B6. Product visual language — the core of the system

This is the part most worth copying, and it is measurable from alt text.

**The screenshot is a component with fixed properties:**

1. **It is a real UI capture**, not a mockup and not an illustration. Every product image describes
   regions of the actual interface ("a dedicated workspace … with organized project tiles, language
   pairs, and collaboration tools").
2. **It is framed as a device/window** *(inferred from filenames and repeated composition)*, sitting
   on a coloured ground rather than bleeding to the edge.
3. **It is annotated by its caption**, never left unexplained: the alt text names what to look at.
4. **It is paired with a claim**, one screenshot per benefit, never a gallery.
5. **It is reused deliberately** — the same TMS workspace image appears on the TMS, LSP and
   Enterprise pages, because it illustrates the same true thing.
6. **It is never a dashboard-of-numbers as the first image.** Product numbers are text
   ("99.9%"), not screenshots of charts.

**Beyond screenshots**, three supporting visual classes:

- **Abstract brand imagery** (3D gradient forms) for emotional/strategic sections —
  "Beyond Translation", Atlas, product launches.
- **Scene photography** for role tiles and content-type tabs — a person at a desk, a production
  crew, a laptop showing a localized site. These are *stock-style* and are the weakest part of the
  system: they are generic, and the ones I can see are clearly art-directed library images.
- **Editorial illustration** where a concept must be explained (the "connecting the enterprise" and
  "foundation to build on" cards).

**Explicitly absent:** floating UI cards collaged over gradients, abstract "network" globe
illustrations, and fake dashboards. The restraint is the design.

## B7. Section patterns (the reusable vocabulary)

Eleven components, used in combination, account for every page inspected:

| Component | Structure | Reused on |
|---|---|---|
| **Announcement bar** | dated product news + link | homepage |
| **Hero** | breadcrumb + two-tone H1 + sub + 1 CTA + logo wall | all |
| **Logo carousel** | ~15 logos, some clickable to case studies | all marketing pages |
| **Tabbed benefit set** | 3–6 tabs, each image + H2 + 2–3 sentences + link | platform, TMS, CAT editor, LSP, Translators, Why |
| **Benefit block** | screenshot + H3 + prose + deep link | TMS, LSP, Enterprise |
| **Numbers band** | 3–4 big numbers with unit labels | CAT editor, Translators |
| **Icon-card grid** | 4–8 small icon + title + 1 sentence | CAT editor, LSP, Enterprise |
| **Trust band** | 5 certification badges + shared sentence + Trust Center link | 8+ pages |
| **Case-study rail** | 3 cards, image + label + headline + excerpt | homepage, resources, solutions |
| **FAQ accordion** | 5–7 procurement objections, each ending in a link | platform pages |
| **Closing CTA** | heading + 2 buttons | all |

## B8. Motion *(largely unobservable)*

The fetched markup shows **carousels** (logo wall "PreviousNext", testimonial carousel) and
**tab sets**, so interactive state changes exist. No scroll-driven animation, parallax or video
autoplay is visible in the retrieved content, and no `<video>` elements appear in the marketing
pages I read. **Conclusion, with stated uncertainty: Phrase's motion is functional (carousel, tabs,
accordions, hover) rather than cinematic.** That is a deliberate choice at this scale — the
credibility comes from density, not from animation.

## B9. Responsive design *(inferred only)*

Not observable without a browser. What can be said: every page is built from stacked blocks with
single-column mobile equivalents by construction; the screenshot-plus-prose pattern is the standard
mobile collapse; the tab sets are the main responsive risk (5–6 tabs do not fit 375 px) and are the
most likely place a mobile-specific accordion replacement is used. **This must be verified in a
browser before any rebuild copies it — see Deliverable 6, risk R4.**

## B10. Accessibility

`/platform/tms/cat-editor/` carries a company **accessibility statement** ("Integrating
accessibility best practices into product design and development… Making accessibility a core part
of our QA and release processes"). All product images carry long descriptive alt text, which is
strong evidence of an alt-text policy. No formal WCAG conformance level is claimed on the pages
read. **No axe/Lighthouse audit was possible.**

## B11. Which patterns are global vs local

| Global (every page) | Local (specific page types) |
|---|---|
| Header with demo CTA | Two-tone H1 split — marketing pages only |
| Breadcrumb | Logo wall — marketing pages only (absent on security/legal/about) |
| Trust band | Comparison table — `/why-phrase/`, `/pricing/` only |
| Closing CTA | Pricing comparison tables — `/pricing/` only |
| Screenshot + prose block | Faceted filter — `/integrations/` and `/customers/` only |
| Deep-link-at-end-of-block | Case-study CHALLENGE/SOLUTION/WHY/STATS labels |
| Descriptive alt text | Announcement bar — homepage only |

## B12. The five decisions that create "mature enterprise company"

1. **Density over spectacle.** Every screenful carries either a screenshot, a number, a logo or a
   certification. Nothing is decorative-only.
2. **One action, everywhere.** A single conversion verb ("demo") repeated in five positions beats
   five different verbs.
3. **Trust as a component, not a page.** The same evidence band on every page.
4. **Screenshots with captions.** The product is always shown, always explained, never left as
   mystery-meat UI.
5. **A category the vendor defines.** "Language Intelligence Platform" is not a product name; it is
   a position that makes the product suite inevitable. VeritasCAT has no equivalent phrase yet —
   this is the highest-leverage copy decision in the entire rebuild.
