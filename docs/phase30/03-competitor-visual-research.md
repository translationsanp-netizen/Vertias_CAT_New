# 03 — Competitor Visual Research

**Observation date:** 2026-12-03. All pages fetched live on that date.

**Method and its limits.** Observations below come from **retrieved document structure and text**, not
from rendered pixels. I can see composition order, section sequence, copy hierarchy, navigation structure,
and what each site chooses to put first. I **cannot** reliably observe: exact type sizes, easing curves,
scroll-trigger implementations, hover states, or whether a given animation is CSS or JavaScript.

> **This distinction is load-bearing.** Every claim about *implementation* below is explicitly marked
> **inferred**. A design decision must not rest on an inference presented as an observation.

**Legal and ethical boundary.** RWS is a quality benchmark, not a template. Nothing here proposes copying
layout, wording, logos, imagery, or proprietary assets. The learnings are structural and behavioural.

---

## 1. RWS — the primary benchmark

**URLs:** `https://www.rws.com/` and `https://www.rws.com/localization/language-platforms/`

### Observed composition (homepage)

1. Hero: headline **"Enterprise AI that performs everywhere you grow."** Sub-line leads with proof
   numbers: *"Backed by 250,000 specialists and 45+ patents."*
2. Single primary CTA: "Get started" → `/contact/`.
3. A **second hero** for a named product ("Weava"): *"The world's first culturally intelligent content
   transformation platform"* — a dedicated product launch occupying hero space.
4. Logo wall: *"Trusted by 85 of the world's top 100 brands"* — 16 logos, **duplicated in a marquee loop**
   (the same set appears twice in the DOM, which is the signature of an infinite scroller).
5. A positioning section: *"AI is powerful. We make it perform."*
6. **Three-column solution triad**: Generate / Transform / Protect — each with a bold promise, a
   one-sentence explanation, and two sub-links. This is the clearest structural device on the page.
7. Case-study grid with client logos and "Solutions used" tags attached to each.
8. Platform page: three product cards (Trados, Language Weaver, Content Transformation Platform), then a
   four-item "Why RWS?" icon row, then a single closing CTA.

### What VeritasCAT should learn

| Learning | Why it transfers |
|---|---|
| **The triad** — three named outcomes, each with promise + explanation + links | VeritasCAT has exactly three offerings (SaaS / managed services / integrated). A triad maps perfectly and is **the single most transferable structural idea in this research.** |
| **Proof before persuasion** | RWS puts its numbers in the hero. VeritasCAT **cannot** — it has no verified numbers. The transferable part is *structure*, not content: put **substantiated facts** where they belong, and where none exist, put **mechanism** ("how it works") instead. |
| **Named product as hero** | RWS devotes hero space to a product. VeritasCAT's equivalent is the platform itself — which argues for a *live-looking product surface* in the hero rather than abstract geometry. |
| **Icon-row "why us"** | Cheap, scannable, four items. Works for VeritasCAT if each item is a **mechanism**, not a boast. |

### What must **not** be copied

- **The logo wall.** VeritasCAT has no verified customers, and the prohibition list forbids logos. RWS's
  most visually dominant element is unavailable to us — which means the homepage must earn trust through
  **product evidence and institutional association**, not social proof.
- **The marquee.** Two of RWS's sections rely on continuous motion. The brief forbids "autoplay
  backgrounds that harm performance"; an infinite logo strip for a company with no logos is doubly wrong.
- **Aspirational scale language** ("250,000 specialists", "45+ patents"). VeritasCAT's network figure is
  unverified and must not be published in this position (`06` §8).

**Inferred (not observed):** the marquee and reveal animations are probably CSS transforms on a duplicated
list; mega-menu is likely a JS disclosure with hover intent. Not verified.

---

## 2. Smartcat — the SaaS-conversion benchmark

**URL:** `https://www.smartcat.com/`

### Observed

1. **Announcement banner** above the header: a weekly live demo, specific day and time, with a "save your
   seat" action. Persistent, small, dismissible-looking.
2. **Compliance badge strip** above the hero: GDPR-compliant, ISO 27001 certified, SOC II compliant — the
   inverse of VeritasCAT's position (we hold none of these and are barred from claiming them).
3. Hero: one factual claim + a **dual CTA** — "Book a demo" (primary) and "Start free trial" (secondary,
   with "Free translation without credit card" as risk-reduction microcopy).
4. **Segment tabs**: L&D / Marketing / Product & Engineering / Legal & Compliance / Ecommerce.
5. **Interactive content-type widget**: "Any type of content" × "Into any language" — two selector rails,
   with the product image changing. This is a genuine interactive demo, not a video.
6. Outcome metrics with attributable quotes: "70% cost savings", "85% AI language accuracy", "400% faster
   turnaround", each tied to a named case study.
7. Integration logo grid — ~18 integrations with brand icons.
8. Named testimonials with photo, name, company, and a link to a full case study.

### What VeritasCAT should learn

| Learning | Why it transfers |
|---|---|
| **Dual CTA with differentiated risk** | "Book a demo" vs "Start free trial" gives two commitment levels. VeritasCAT's equivalents are **demo** vs **quotation** — different journeys (`10`), and the homepage must not collapse them into one button. |
| **The two-rail selector** | The content-type × language widget is the most instructive interactive pattern found: cheap to build, genuinely useful, and it *shows* rather than tells. VeritasCAT's equivalent is a **workflow-stage selector** (`09` §4). |
| **Microcopy under the CTA** | "Free translation without credit card" removes a specific fear in seven words. VeritasCAT's equivalent: "No account required" or "Response within one working day" — **only if true**. |

### What must **not** be copied

- **The compliance badge strip.** Barred. VeritasCAT holds no certifications and must not imply any.
- **Percentage outcome claims.** VeritasCAT has no measured outcomes. Even where a competitor's claim is
  specific and attributable, ours would be invented.
- **Testimonial block.** No verified testimonials exist.

**Inferred:** the content-type widget is likely a React component with local state and preloaded images;
the integration grid likely uses SVG brand assets in a responsive grid.

---

## 3. Phrase — the enterprise-depth benchmark

**URL:** `https://phrase.com/`

### Observed

1. Logo strip immediately after hero **without a headline claim**, each logo paired with a "Case Study"
   link.
2. Hero: "The world's leading **Language Intelligence Platform**" — with "Language Intelligence Platform"
   bolded, i.e. a **category claim** doing the positioning work.
3. Long-form platform narrative organised as **five named pillars**, each with a heading, an explanatory
   paragraph, and a distinct image: AI & orchestration, Context & personalization, Control & governance,
   Composable & connected, Expertise & ecosystem. The pillars are rendered as an interactive tab/accordion
   set (the same first pillar image repeats at the end, which is how a looping carousel presents in text).
4. Developer Hub as a first-class destination in the primary narrative — evidence that technical buyers are
   a named audience.

### What VeritasCAT should learn

| Learning | Why it transfers |
|---|---|
| **Named pillars instead of feature lists** | Five pillars with a paragraph each is far more premium than twelve feature cards. VeritasCAT's equivalent: four pillars for the platform (production / control / governance / connectivity — already the Phase 28 vocabulary) plus **two** for services. |
| **Category naming** | Phrase claims a category. VeritasCAT should **not** invent a category (Phase 29 withdrew "Institutional Language Operations" for good reason) — but "translation technology *and* language services" is a legitimate descriptive position and needs a consistent phrase (`06`). |
| **Developer destination** | VeritasCAT has a real API platform (Phase 25) and no developer page. Worth a route (`05`), not a headline. |

### What must **not** be copied

- **Category invention.** Phrase can assert a category; VeritasCAT cannot substantiate one and Phase 29
  already learned this lesson.

**Inferred:** the five-pillar set behaves like tabs with cross-fade; images are likely `<picture>` with
responsive sources.

---

## 4. TransPerfect — the services-plus-platform benchmark

**URL:** `https://www.transperfect.com/`

### Observed

1. Hero is **typographic only**: "Transforming Global Performance" with a two-line promise and a single
   "About" secondary link. No product image in the hero.
2. **Product cards** with named platforms (GlobalLink, TowerLLM, DataForce, Integrations & Partners) — each
   naming a distinct commercial product.
3. **Industry expertise grid** — 8 industries, each with a photograph and a one-line description. This is
   the most services-flavoured structural block found.
4. Technology section: four capability cards with screenshots.
5. **"Our people"** section — a deliberate human-intermediary block with a team CTA.
6. Capabilities list as a scannable index of services.

### What VeritasCAT should learn

| Learning | Why it transfers |
|---|---|
| **Industry grid for a services business** | This is the pattern VeritasCAT's Line B needs. A services buyer scans by *their industry*, not by *product module*. TransPerfect proves the pattern works at enterprise scale. |
| **"Our people" as a named section** | VeritasCAT's professional network is a real differentiator *if* claims are disciplined. A people section is legitimate — with **no numbers** until verified (`06` §8). |
| **Typographic hero for a services-primary brand** | Proof that a hero without a product screenshot can still read as premium. Useful fallback if the product surface is not yet polished enough to lead. |

### What must **not** be copied

- **Industry photography.** Stock imagery of offices and factories is exactly the "generic" register the
  brief asks VeritasCAT to avoid. See `04` §7 for the photography direction.

---

## 5. Welocalize — the workflow-visualisation benchmark

**URL:** `https://www.welocalize.com/`

### Observed

1. **Announcement bar** for an analyst recognition ("Forrester Wave Leader"), then a "Pause video" control —
   the hero is a **video with explicit user control**. The pause affordance is a genuine accessibility
   signal.
2. Hero headline is a **contrarian thesis**: "LLMs didn't disrupt localization. They exposed it."
3. **Two numbers as a sub-hero**: "#1 The engine linguists pick first" and "3x Fewer critical errors".
4. **Animated workflow diagram in the hero area**: "Localization Workflow" with live-looking counters
   (New strings 247, Human Review 12, AI Translation 100%), an AI-confidence donut, and a labelled
   pipeline. This is the closest analogue to what VeritasCAT needs for its workflow section.
5. **Content-analysis risk cards**: Annual report → High risk → Human Review Required; Knowledge Base →
   Medium → AI + QA; Help Center → Low → Fully Automated. A **risk-tiered routing** visual.
6. Old-way / new-way comparison in two columns with ✕ and ✓ icons.
7. Award logos near the footer.

### What VeritasCAT should learn

| Learning | Why it transfers |
|---|---|
| **The animated pipeline with counters** | **The single most valuable pattern for this brief.** VeritasCAT has a real, staged workflow (translation → revision → QA → delivery). A labelled pipeline with stage counters, animating on scroll, is honest, premium, and demonstrates a capability that exists. |
| **Risk-tiered routing cards** | VeritasCAT's MQM and QA-gate capability supports a comparable visual — but must be labelled illustrative (`09`). |
| **Explicit video pause** | If any motion is autoplaying, a visible pause control is the accessibility bar. This research recommends **no autoplay video at all** (`08` §9). |
| **Old-way / new-way** | Cheap, legible, and honest for VeritasCAT: "reconstructed afterwards" vs "recorded as it happens." |

### What must **not** be copied

- Autoplay hero video. The brief forbids performance-harmful autoplay, and the site must stay within
  performance budgets (`13`).

---

## 6. Lionbridge — the information-architecture benchmark

**URL:** `https://www.lionbridge.com/`

### Observed

1. **A very large mega-menu**: "What We Do" alone contains 5 groupings and ~35 links (AI Solutions, Language
   Quality, Machine Translation, Content Services, Translation Services, Interpretation Services, AI Data
   Services, QA & Testing, Managed Services, Games).
2. Mega-menu panels contain **promotional cards with images and a CTA** inside the dropdown ("Better Patient
   Outcomes with Epic Language Access Integration" → WATCH NOW).
3. Primary nav: What We Do / Industries / Aurora AI™ / Resources.
4. Industry list is long (13 industries) and lives in the mega-menu rather than on a page.

### What VeritasCAT should learn

| Learning | Why it transfers |
|---|---|
| **Industry navigation belongs in the mega-menu** | A services business needs industry routing available from any page. VeritasCAT should carry **industries as a mega-menu column**, not only a standalone page. |
| **This is also a warning** | 35 links in one dropdown is unusable on touch and hostile to keyboard users. The lesson is *where* industries live, not *how many* links to ship. |

### What must **not** be copied

- **The ~35-link menu.** `04` §5 sets a hard cap: **no more than 8 links per mega-menu column, 24 per
  panel.** Lionbridge is the counter-example that justifies the cap.

**Inferred:** mega-menu promotional cards are probably CMS-driven; not verified.

---

## 7. DeepL — the restraint benchmark

**URL:** `https://www.deepl.com/en/`

### Observed

1. Hero: short headline, one-sentence positioning, and a **working file-translation drop zone** directly in
   the hero ("Drag your file here to translate it"). The product *is* the hero.
2. A tabbed product switcher: files / text / speech / API / AI apps.
3. Logo cloud with a stated number ("Trusted by over 200,000 businesses globally").
4. **Product suite as five icon+title+description+image blocks**: Translator, Voice, Write, Documents, API —
   a consistent, calm, repeating unit.
5. Customer story carousel with named companies and outcome lines.

### What VeritasCAT should learn

| Learning | Why it transfers |
|---|---|
| **Product-in-hero** | The most confident move on any site studied. VeritasCAT has a real editor UI and an existing `ProductPreview` component. This is achievable **now** and is the recommended hero direction (`06` §4, `09` §4). |
| **Calm repetition** | Five identical units, generous whitespace, no gradients. This is the register the brief asks for ("institutional, premium, confident") and the direct antidote to "AI-startup aesthetics." |
| **Restraint as premium** | DeepL is the most visually restrained site studied and reads as the most premium. **The single most important aesthetic conclusion of this research.** |

### What must **not** be copied

- The interactive drop zone implies immediate free service — a product promise VeritasCAT cannot make and
  must not imply.

---

## 8. Cross-site synthesis

### What every site does (table stakes — VeritasCAT must have these)

1. A single, short hero promise with **one** dominant CTA.
2. A logo/social-proof band immediately after the hero. **VeritasCAT cannot use this** — see §9.
3. A three-or-five-part structural device (triad, pillars, suite) rather than a feature list.
4. Segment or industry routing (tabs or mega-menu).
5. Named products with dedicated cards.
6. A closing CTA section.
7. Deep, multi-level mega-menu navigation.

### What none of them does (VeritasCAT's opening)

1. **None sells software and human services with equal prominence.** RWS, Lionbridge, TransPerfect,
   Welocalize lead with services and treat technology as an enabler. Smartcat, Phrase, DeepL are software
   businesses that mention human networks secondarily. **The dual model is genuinely uncommon in this set**
   — which is both an opportunity and a caution: there is no proven pattern to copy for the two-CTA hero.
2. **None leads with evidence/governance as its central claim.** Phrase mentions governance as one pillar;
   nobody makes it the thesis. Phase 29.1 found buyers demand process evidence but do not buy software for
   it — so evidence should be a *supporting* pillar, not the headline.

### The aesthetic conclusion

Ranked by restraint, the sites order roughly: **DeepL > Phrase > RWS > TransPerfect > Smartcat >
Welocalize/Lionbridge**. Premium perception correlates with **restraint, whitespace, and consistent repeating
units** — not with motion, gradients, or density.

**This is the most important finding in this file, and it partially qualifies the brief's emphasis on
motion.** The brief asks for a dynamic, animated, "alive" site. The benchmark evidence says the *most*
premium of these sites is the *least* animated. Motion must therefore be **restrained, purposeful, and
subordinate to composition** (`08` §2 sets the policy).

### What VeritasCAT cannot use, and the consequence

| Unavailable device | Why | Consequence |
|---|---|---|
| Customer logo wall | No verified customers; prohibited | The hero must carry the credibility; the trust band becomes **institutional association + product evidence** |
| Testimonials / case studies | None exist | Replace with **mechanism explanation** and **capability demonstration** |
| Compliance badges | Barred | Trust section shows **what is implemented**, and what is **explicitly not claimed** |
| Outcome percentages | No measured data | Show **workflow and structure** instead of results |
| Specialist-count claim | 2,000+ unverified | Qualitative network description only |
| Category invention | Phase 29 withdrew the prior attempt | Descriptive positioning, consistently phrased |

**Net effect:** VeritasCAT must build a premium site on **composition, typography, motion discipline, and
product evidence** — because every conventional credibility shortcut is unavailable. That is a harder brief
than RWS's, and it is the honest one.

## 9. Sources and observation record

| Site | URL | Observed |
|---|---|---|
| RWS | `https://www.rws.com/` | Homepage |
| RWS | `https://www.rws.com/localization/language-platforms/` | Platform page |
| Smartcat | `https://www.smartcat.com/` | Homepage |
| Phrase | `https://phrase.com/` | Homepage |
| TransPerfect | `https://www.transperfect.com/` | Homepage |
| Welocalize | `https://www.welocalize.com/` | Homepage |
| Lionbridge | `https://www.lionbridge.com/` | Homepage + mega-menu structure |
| DeepL | `https://www.deepl.com/en/` | Homepage |

**Not studied, and why it matters:** no mobile viewport rendering was observed, no performance traces were
taken, no accessibility audits were run, and no interaction was driven. Statements about responsive
behaviour, animation implementation and Core Web Vitals in this package are **recommendations grounded in
general practice, not measurements of these sites.** `18` records this as a limitation.
