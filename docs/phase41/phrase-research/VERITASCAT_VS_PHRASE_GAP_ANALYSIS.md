# VeritasCAT Phase 40 vs Phrase — Gap Analysis

**Date:** 2026-12-17  
**Baseline:** `phase40/product-first-rebuild` at `e54a441` (52 prerendered public routes).  
**Reference:** Phrase live site, 1,019 English URLs, 31 pages inspected, 2,915 total URLs.

This is a critique of the *website*, not the product. A missing page is not a missing capability. The
question is whether the website gives a buyer the depth, evidence, navigation and visual confidence
needed to evaluate the product.

---

## 1. The headline judgement

Phase 40 is a credible **evidence-led product site**. Phrase is a **global enterprise marketing
system**. The distance is not one hero or one colour; it is the difference between a site that
explains a product and a site that can carry a buyer from category to use case, role, integration,
proof, commercial model and conversation without leaving the ecosystem.

Phase 40 is stronger than Phrase on honesty, accessibility discipline and the limitation-block idea.
It is substantially weaker on **breadth, navigation, product-page depth, visual scale and conversion
architecture**.

The rebuild should keep Phase 40’s evidence rules and its real screenshots. It should replace the
page inventory, navigation, page templates and visual system around them.

---

## 2. Quantitative gap

| Dimension | Phase 40 | Phrase | Gap |
|---|---:|---:|---|
| Public routes | **52** | **2,915** total; **1,019** English | Massive breadth gap, but most Phrase URLs are content/case/localized |
| Platform/product pages | **9 capability pages + hub** | **22 platform pages** | Missing architecture, TMS overview, file formats, API, identity, workflow, formats, several capabilities |
| Solution pages | **1 hub + 4 audience + 8 industry** | **28 solution pages + 13 role pages + 7 industry pages** | No use-case pages, no developer/marketing/executive roles, no value-based pages |
| Audience pages | **4** (LSP, enterprise, translator, institution) | **13 role pages** plus LSP/enterprise/non-profit | No role-specific page for localisation managers or developers |
| Integration pages | **1 hub** | **23 integration pages + ecosystem** | No integration-level pages; no ecosystem |
| Customer evidence | **None, by design** | **62 case studies + 15+ logos + analyst/awards** | Cannot fabricate; requires a different proof system |
| Resource hub | **1 library page** | **112 resources + 66 webinars + 564 posts + podcast** | No editorial/content engine; only a library |
| Conversion pages | **Contact, no form** | **Demo form, trials, pricing CTA, contact routing** | Conversion is blocked by owner policy; must still design the journey honestly |
| Pricing | **1 approach page** | **1 detailed pricing page + plan cards + 12 comparison accordions** | No commercial structure beyond “scope assessed” |
| Security | **1 page** | **1 long statement + Trust Center + sub-pages** | Missing subpages, but content depth is already good |
| Languages | **English UI + RTL capabilities** | **6 localized sites** | No approved translated marketing content |
| Navigation depth | **5 groups, one-level descriptions** | **8 groups, multi-column mega menus, 3-axis Solutions** | IA is materially narrower |
| Page template variety | **Strong evidence template; similar composition across capability pages** | **Repeatable but visually distinct per product** | Need capability-specific colour/media and richer page rhythm |
| Homepage length | **11,081 px @1440** | **8,349 px @1440** | Longer, but with fewer distinct proof types and smaller visual objects |
| Hero scale | **74 px max, 1240 px container** | **88 px, 1334 px container** | Phrase is wider and more cinematic |
| Closing CTA | **One closing section** | **Repeated yellow conversion band on nearly every page** | CTA rhythm is inconsistent across VeritasCAT pages |

The route count is not the goal. The point is that Phrase has a *page for every buying question*;
Phase 40 has a page for every capability it can currently evidence.

---

## 3. Navigation and IA

### What Phase 40 has

`Platform · Solutions · Services · Resources · Company`, plus Pricing and Sign in utilities. The
Platform menu has nine children in a 608–860 px panel. Solutions has six children. Resources has six.
The menu is a description list, not an icon-led capability grid.

### What Phrase does

Eight top-level groups: Platform, Role, Solutions, Ecosystem, Pricing, Resources, For Developers,
About us. The menus are large white rounded panels:

- Platform: 12 capability entries with icons, name, 2-line description, plus one Explore link.
- Solutions: 3 columns (use case, industry, value), 21 links.
- Resources: 2 columns plus an Insights card.
- Role: six audience entries.
- Ecosystem: seven links and three integration logos.
- About: eight corporate/evidence links.

The top-level links are both labels and hubs. The menus use the taxonomy as the navigation, not as a
list of pages that happen to exist.

### Gap

1. VeritasCAT has no role index; the only role page is translators.
2. It has no industry index in the top navigation; industries are buried under Solutions.
3. It has no Developers/API group.
4. It has no ecosystem/integrations group beyond one page.
5. Its Resources group is a small utility, not a credibility library.
6. Its Solutions group mixes audiences and industries without a visible taxonomy.
7. Pricing is a utility, not an explicit commercial page.
8. No search.
9. No localized navigation.

**Required:** a 6–8 group IA with mega panels and a clear taxonomy. Do not copy Phrase’s exact labels
where the content does not exist; use `Platform`, `Solutions`, `Industries`, `Services`, `Resources`,
`Company`, `Pricing`, `Developers`.

---

## 4. Product-page depth

Phase 40 capability pages follow a good template:

```
dark record header → sticky contents → overview → how it works → capability rows → limitations → related
```

This is honest and scannable. But compared with Phrase’s TMS/CAT editor pages it is under-built as
marketing:

| Phrase product page | Phase 40 capability page | Gap |
|---|---|---|
| Hero claim + one CTA | Hero claim + “Read the evidence” | Similar, but P40 hero is text-heavy and lacks a product visual |
| Logo wall / proof rail | Metadata block | No proof rail; correct not to use logos, but no substitute |
| Benefit tab set with image per tab | Numbered sections with a capture | Less interactive, less visual; no tabbed benefit set on most pages |
| Large product screenshot sequence | One primary capture + one secondary | Fewer screens, less demonstration |
| Numbers band | Capability rows | P40 has no visual numbers/mechanisms band |
| Content-type cards | Not present | No “what you can translate” cards |
| Integrations band | Related capabilities only | No integration/supporting-tool story |
| Trust band | Limitation block | P40’s honesty is stronger; no positive proof band |
| FAQ | No FAQ | Missing objection handling |
| Closing CTA | Related links + CTA | Weaker |

**Required:** rebuild all capability pages on a richer Phrase-inspired template while keeping the
limitation block. Each page should have:
- a product-led hero with a capability field colour,
- a large capture or tabbed product demo,
- a mechanism band (real facts, not invented numbers),
- “what this capability covers” in a visual grid/table,
- a limitation block,
- FAQ,
- related capabilities,
- a strong closing CTA.

---

## 5. Product visuals and demonstrations

**Phase 40 strengths:** real C05/C09/C10/C17 captures; the product tour; every image labelled; no
mockups. This is excellent and must be preserved.

**Weaknesses against Phrase:**

1. C05 is cropped into a narrow hero window at 1440; Phrase gives product images the full 1,334 px
   canvas.
2. The homepage uses four captures; Phrase uses product media in almost every section and product
   page.
3. P40 has no full-bleed product stage that changes with a tab; the tour is a small left-sidebar
   panel, not a hero-scale demonstration.
4. P40 has no dark product-console page for developers/API, even though the API is real.
5. P40 has no recording; Phrase uses video in the hero and media throughout. VeritasCAT’s recordings
   are incomplete, so the substitute must be large stills, tabs and scroll-driven transitions.
6. P40 has no visual number/mechanism band. Its numbers (24 formats, 6 roles, etc.) sit in prose.
7. P40 uses the same evidence plate treatment on every page; Phrase varies composition: full-bleed,
   split, tab, carousel, card grid.

**Required:** make the product the dominant object. Use C05 at hero scale, create a large tabbed
product stage, vary capture compositions, and turn real capabilities into a visual mechanism rail.

---

## 6. Homepage composition

Phase 40’s homepage has 10 sections: hero, proof ledger, product tour, architecture, review, quality,
delivery, language, offerings, close. It is coherent and evidence-first.

Phrase’s homepage has 15 sections: hero, logo carousel, platform statement, pillar tabs, Atlas,
role tiles, Beyond Translation, trust band, Forrester, testimonial, security, latest content, CTA,
footer. It is a campaign: more proof systems and more visual variety, less continuous prose.

**Gaps in P40 homepage:**

- No equivalent of the logo/proof rail (cannot use logos; needs a mechanism rail).
- No tabbed “pillars” section; the architecture map is a static timeline.
- No strong product-stage hero with a background/field; the current hero is strong but static.
- No role tiles; the offerings are commercial shapes, not audience routes.
- No visual “Beyond translation” argument; only product sections.
- No security band; security is only a link.
- No trust substitute band (capability register) on the homepage.
- No resource cards; no “latest from the record” rail.
- No saturated closing CTA band with two actions; the close is a long institutional section.
- Homepage is 11,081 px, but a large portion is long prose. Phrase is 8,349 px with more distinct
  components.

**Required:** restructure to roughly 11–12 movements, with a mechanism rail, tabbed pillars, role
routing, a capability-register band, security band, evidence/resource rails and a large closing CTA.
Keep the limitation statement, but make it a compact band rather than the dominant closing content.

---

## 7. Solutions and audience pages

Phase 40 has a new `/solutions` hub and four audience pages. The pages are honest and well-written.
But:

- The LSP page does not clearly state that TMU also bids for managed work. It should; Phrase’s
  strongest LSP paragraph is unavailable to us, and the honest alternative is missing.
- There is no localisation-manager page, even though enterprise translation teams are the primary
  buyer.
- There is no developer/API audience page, even though the API is real.
- There is no reviewer page; review is represented inside a capability page.
- Industry pages are generic perspectives; they do not connect to actual evidence or product pages.
- Solutions hub is four audience rows, not a taxonomy of audience × use case × value.

**Required:** build 4 buyer pages + 5–6 use-case pages + a role/industry index. Do not create 28 near-
duplicates. Each page should link to a product capability, a capture and a limitation.

---

## 8. Trust and evidence

**Where P40 is better:** the limitation block, the capability register, the verification documentation
and the absence statement are genuinely stronger than Phrase’s trust theatre. Do not lose them.

**Where P40 is weaker:**

- The limitation block appears at the end of capability pages; it is not a repeated trust component.
- Security is a single page and a footer link; there is no security band on commercial pages.
- There is no visible proof of “what we can verify” on the homepage except C17.
- There is no “evidence library” rail of product tour, capability register, verification and security
  cards.
- The institutional story is a closing section, not a trust system throughout.
- The trust pages do not use the same page skeleton, so they feel separate from the product marketing.

**Required:** treat evidence as a component. Put a compact “record” band on platform, solution,
industry and about pages; link to the capability register and verification. Keep the named absences.
No invented logos, badges or customer quotes.

---

## 9. Conversion

Phase 40’s CTAs are honest but thin:

- Hero: Explore platform, See product tour, delivery verification, TMU services.
- Closing: Explore platform, Talk to TMU.
- Most capability pages end with related links and a bland CTA pair.
- Contact has no form and no approved mailbox.

Phrase’s conversion system is persistent and repeated: demo in header, hero, trust band, each
product page, pricing, and a dedicated form page. Every page ends in a yellow CTA.

**Required:** design a conversion system without activating blocked workflows:

1. Primary persistent CTA: **Explore the platform**.
2. Secondary: **Talk to TMU** (contact route; no form).
3. Contextual CTAs: **Verify a delivery**, **Read the capability register**, **See the product tour**.
4. Every commercial page ends with a strong closing band with two actions.
5. Contact page routes by intent and clearly states the channel status.
6. No fake “Book a demo” promise, no trial, no pricing checkout.

The visual conversion pattern can match Phrase; the functional promise cannot.

---

## 10. Visual design gap

Phase 40 is a restrained editorial system: 1,240 px container, 74 px hero, 10 px radii, hairline
rules, navy/cyan, paper bands. Phrase is a campaign system: 1,334 px container, 88 px hero, 40 px
bands, 25 px pill buttons, saturated fields, product-specific colours, large media.

Specific P40 weaknesses:

- Hero product visual is constrained to a window; it should be a stage.
- Too many text-led sections; too few large product/media objects.
- Cards and evidence plates are all hairline/paper; the page lacks the 40 px rounded bands and
  saturated proof moments that make Phrase feel substantial.
- Page template is consistent but not varied enough.
- Typography is strong but smaller and more editorial; the display scale needs a hero step.
- Closing section is a long institutional statement, not a high-energy conversion band.
- No use of a wide 1,334 px canvas; product screenshots are smaller than the reference.
- Footer is good but less information-dense than Phrase’s five-column directory.

**Required:** keep the editorial identity and navy/cyan, but add:
- 1,334 px wide canvas;
- an 88 px hero scale;
- a large product stage;
- 24–40 px panel radii for feature bands;
- per-capability colour families within the brand;
- one saturated proof/CTA band, not many;
- larger product media in every product section.

---

## 11. Responsive and accessibility comparison

Phase 40 is strong: 0 overflow at six widths, contrast audit 0, reduced motion, RTL, keyboard tabs.
Phrase could not be fully audited (no axe/screen-reader run). Do not regress Phase 40’s measurable
accessibility to copy Phrase’s photography or motion.

**Required:** keep the P40 accessibility baseline as a hard gate. Add Phrase-like motion only where
it is content-preserving and reduced-motion safe.

---

## 12. What must be built, in priority order

1. **New IA and navigation** — eight groups, full mega panels, role/solution/industry taxonomy.
2. **New design system** — 1,334 px canvas, 88 px hero, large product stage, capability colour fields,
   pill buttons, 24–40 px bands, consistent CTA rhythm.
3. **Homepage rebuild** — mechanism rail, tabbed pillars, proof/product sections, role routing,
   security/evidence band, resource rail, saturated closing CTA.
4. **Platform hub + 10–12 capability pages** — richer template, each with tabs, large captures,
   mechanism band, FAQ and limitation block.
5. **Solutions hub + 4 audience pages + 5 use-case pages** — LSP competition disclosure, localisation
   manager page, developer/API page.
6. **Services and integrated offering** — distinct, complete, no product screenshots.
7. **Trust system** — `/verify`, `/security`, `/resources/capability-register`, `/resources/file-formats`.
8. **Resource library** — product tour, register, verification, security, formats, architecture.
9. **FAQ and comparison-without-competitors** — procurement objections, self-audit.
10. **Conversion system** — persistent CTAs, closing bands, contact routing, no form.

---

## 13. The risk if the gap is not closed

If Phase 40 is merely polished, the result will still read as a well-made 50-page product site. It
will not have the depth to answer a procurement question about file formats, roles, integration,
security, commercial model or industry fit. It will not give a buyer the feeling that VeritasCAT is
a complete platform rather than an editor with a delivery feature.

The rebuild must add **breadth with substance**, not page count. A 45-page VeritasCAT site with real
capability pages, real evidence and an honest trust system is a better outcome than a 300-page
imitation of Phrase with invented claims.
