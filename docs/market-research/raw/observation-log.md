# Raw research notes — competitor observation log

**Research date: 2026-10-27.** Every observation below was read from the live page on that date, not recalled.
Quotes are the vendor's own words. Interpretations are separated into observations at the end of each entry.

This file is the evidence base for `01`–`12`. Each numbered document cites into it and into `SOURCES.md`.

---

## A. RWS / Trados — https://www.trados.com/

**Parent**: RWS. `trados.com` is the product-site for the Trados line.

**Homepage H1**: "Localization as a trusted, high-speed operation."
**Sub**: "Trados unifies AI efficiency, human expertise, and translation suppliers into a single, governed platform so
you can trust every translation is grounded to standards."

**Primary conversion device**: a single tri-branch trial entry, "Start your 14-day free trial as a…" →
[Freelance translator] / [Agency or LSP] / [Business or organisation]. Same three segments then structure the entire
page body: each gets its own H2 and three benefit blocks with identical CTAs.

**Segment H2s**: "Take on any job with Trados Studio" (translators) · "The platform built to grow with your agency"
(LSPs) · "Manage translation at scale, on your terms" (business).

**Segment-specific value claims** (all vendor claims, unattributed to independent testing):
- Translators: "Turn complexity into billable power"; "Handle 50+ file types"; "Connect your preferred model (Claude,
  Chat GPT, Deep Seek and more)".
- LSPs: "Centralize your network in a unified cloud environment"; "Keep every translation memory and termbase in sync".
- Business: "Bring vendors and quotes into the same workflow as your AI models and assets"; "Role-based access keeps
  translation activity secure and auditable".

**Capability blocks** ("Efficiency that compounds"): Connectors · AI translation · Translation memory & terminology ·
Translation editors (Studio desktop vs "Trados Go or our platform's online editor", "Work directly in-layout") ·
Translation management · **Confidence routing** ("Automatically assess the quality of AI-generated content to direct
next steps. Send verified output straight to publish, route standard edits for review, or escalate critical tasks").

**Trust devices**: "Proven at scale, checked independently" — counters rendered as `0+` / `0%` in the fetched DOM
(JS-animated figures; the actual numbers did not render to a static fetch). Customer logo strip (Best Buy, Kingfisher,
Canva, LearnUpon, Intel). Three named testimonials with role + company (ELOT, Kärcher, Kingfisher).

**Separate product suite**: "Find your Trados" — an interactive product-selector quiz ("What best describes you?").
Note the **data-sovereignty** pillar in the top nav, listed alongside Generative translation, Terminology & memory,
Content systems, Translation management.

### Observations (mine, not theirs)
- The tri-segment trial gate is the most efficient conversion pattern in this sample: one CTA, three qualified
  entry paths, no separate demo form to lose people in.
- "Confidence routing" is the clearest articulation of *automated disposition by quality score* in the set, and it is
  the closest analogue to what VeritasCAT can honestly claim with MQM adjudication — but Trados filters by AI confidence
  and VeritasCAT records human judgement, which is a different and arguably more defensible evidence chain.
- Trust is claimed via scale counters and logos. Those counters are exactly what VeritasCAT cannot produce.

---

## B. Smartcat — https://www.smartcat.com/

**Homepage H1**: "One AI translation platform for content in any language"
**Sub**: "Scale global content workflows across L&D, Marketing, and Sales — instantly."

**Compliance badges sit in the hero**, above the H1, as a trust strip: "GDPR-compliant organization · ISO 27001
certified organization · SOC II compliant organization".

**Conversion**: "Book a demo" (primary) + "Start free trial" ("Free translation without credit card"). Also a
**recurring live group demo**: "LIVE Weekly live demo … Wednesdays at 17:00 CET / 11:00 ET … 30 min · real product ·
open Q&A". This is a notable low-cost conversion device — no per-lead sales call required.

**Social proof**: "Trusted by 1,000+ enterprise brands to power global content". Sector tabs (L&D, Marketing,
Product & Engineering, Legal & Compliance, Ecommerce) each with its own benefit line and CTA.

**Quantified outcome cards** (vendor-attributed to named case studies):
- 70% cost savings — "Stanley Black & Decker saved 70% on global content costs when switching to Smartcat"
- 85% "AI language accuracy that's ever-improving" — Expondo
- 400% faster turnaround — Smith+Nephew
- In-line: "**50-70%** cut in translation costs. From $200–$300 per 1,000 words down to $1.20"

**Capability framing**: four AI tabs — AI Translation · AI content generation · AI human workflows · **AI procurement
platform** (i.e. they are a marketplace for translator supply, not only software). "280+ languages with near-human
accuracy" (unverifiable claim).

**Integrations**: a dense logo wall of ~18 named integrations (Google Docs, WordPress/WPML, Git/Bitbucket, Figma,
Contentful, Salsify, Google Sheets, Akeneo, Lokalise, Jira, Google Drive, Dropbox, Gmail, Slack, Salesforce, Drupal).

### Observations
- Smartcat is the most *commercially aggressive* of the set: hard cost numbers in the first screen, and a free tier
  that removes the demo gate entirely. The message is cost arbitrage, not governance.
- Their "AI procurement platform" is a two-sided marketplace. VeritasCAT has no supply side and must not imply one.
- Their cost-per-1000-words framing ($200–300 → $1.20) is the sharpest economic hook in the market. It is also the one
  VeritasCAT must be most careful to never imitate, since it would be a fabricated performance claim.

---

## C. XTM — https://xtm.ai/

**Positioning**: "A leading AI globalization platform" · "**One platform for every part of localization.**"
"XTM brings translation management, business management, software localization, and video localization into a single,
AI-powered system designed to scale with you."

**Architecture language — the most important observation**: "XTM's platform is **composable** … Choose only what you
need, when you need it." Four named modules: Enterprise translation management · Localization business operations ·
Software localization management (Transifex, post-acquisition) · **Business management for LSPs** (XTRF, post-
acquisition).

**Trust**: "Over 1,300 leading brands are empowered daily by XTM's end-to-end localization platform" + logo wall
(Amazon, GAP, Ticketmaster, Hasbro, HubSpot, Honda, Toshiba, Expedia, Strava, Cisco, Volvo).

**Scale counters**: rendered as `0%` / `0x` in static fetch (JS-animated): "Faster time-to-market", "less operational
overhead in localization", "more multilingual content for the same budget".

**AI product family — "XTM IQ"**, billed as "The agentic brain of XTM": AI Translate · AI Post-Edit ·
**Translation Quality Index (TQI)** · **TQI Routing** ("Routes content based on quality scores. High-confidence
translations move forward, while lower-scoring content is flagged for review before release") · XTM Agent (copilot) ·
**MCP Server** ("Connect AI assistants to your localization workflows").

**New product**: "XTM Go — a risk-aware translation gateway" for "translation [that] happens outside governed systems".
This is a *shadow-AI governance* play.

**Testimonials with named roles**: Acolad (CAT Tools Products Owner) · LexisNexis IP (Localization Manager) · Allround
Service (PM) · Global Textware.

### Observations
- XTM has executed the **roll-up** strategy: TMS + LSP business management (XTRF) + dev localization (Transifex). Their
  answer to "who is it for" is "both sides of the market", which is the opposite of a sharp positioning and is only
  available to a company that has bought the missing pieces.
- "TQI Routing" and Trados "Confidence routing" are the same idea arrived at independently — strong signal that
  **quality-scored routing is becoming table stakes**, not a differentiator by itself.
- "XTM Go" validates that *ungoverned translation* is the market's named fear. VeritasCAT's governance story speaks to
  the same anxiety from the opposite direction.

---

## D. Phrase — https://phrase.com/

**H1**: "The world's leading **Language Intelligence Platform**"
**Sub**: "Phrase automates, manages, and delivers multilingual content for deeper customer connections and faster
business growth."

**Single CTA**: "Request a demo" (repeated, no free-trial path on the homepage).

**Social proof**: a long auto-rotating logo carousel of ~20 brands (Uber, Lionbridge, Tripadvisor, Zendesk, AWS,
Snowflake, Footlocker, Deliveroo, Decathlon, Braze, Electrolux, Zoetis, What3Words, Puma, Vestiaire, Mazak, Publicis,
Pega, Škoda, KuCoin) with "Case Study" links on several.

**Architecture**: "The Phrase platform" defined by **five pillars**, presented as a tabbed carousel:
1. **AI and orchestration**
2. **Context and personalization**
3. **Control and governance**
4. **Composable and connected**
5. **Expertise and ecosystem**

**Governance copy (pillar 3) — worth quoting in full** because it is the closest competitor articulation to the
VeritasCAT hypothesis: "At scale, ungoverned AI output is a liability. Phrase turns governance into a competitive
advantage, giving enterprises complete visibility into cost, speed, and quality across every workflow, market, and
department. … Every output remains auditable and traceable against global regulatory standards."

**Orchestration copy**: "Intelligent orchestration removes the hardest decision in AI-led localization: which engine,
with what context, for which content. The platform selects from a broad range of engines and LLMs, or routes through
your own."

**Commercial model signals**: "Forward Deployed Engineers work directly in your environment"; "Verified Solutions
Programme"; Developer Hub at developers.phrase.com. This is enterprise-sales-led, services-heavy.

**Blog carries the industry's comparison traffic** (separate finding, see §H).

### Observations
- Phrase is the closest **positioning** competitor to the "Institutional Language Operations" hypothesis: they have
  already claimed "governance", "auditable", "traceable". VeritasCAT cannot win on the *word* governance; it must win
  on the *mechanism* (MQM adjudication + inter-rater agreement + signed delivery attestation), which Phrase does not
  describe at this level of specificity.
- Their five-pillar architecture is the cleanest IA pattern in the set for a broad platform: pillars, not features.
- No pricing, no trial — the highest-friction, highest-ACV motion in the sample.

---

## E. memoQ — https://www.memoq.com/

**H1**: "Centralized translation management for your team"
**Sub**: "memoQ TMS is a preferred translation management system for enterprises of all sizes worldwide. It provides
full control over translation projects, a secure working environment, and solutions tailored to your team."

**Trust**: "Trusted by 1,000+ enterprises worldwide" + named success-story logos (HubSpot, DHL Group, ASUS, Deutsche
Bahn, Gameloft, PSI CRO, Arte, Gamigo, Kraus & Naimer).

**Compliance block — the most explicit in the set**: "Built with security and compliance in mind … It complies with
internationally recognized standards such as ISO 27001 and SOC 2 Type 2". Presented as three cards: **ISO 27001
(certified)**, **SOC 2 Type 2 (certified)**, **GDPR (compliant)**. *(These are memoQ's claims about memoQ; they are
recorded here as attributed vendor claims, not verified by me.)*

**Problem-first section — notable structural choice**: an entire section devoted to "**Still managing translations in
Word and Excel?**" with six named pains: version conflicts · limited visibility into project status · inconsistent
terminology · no centralized system · constant delays · unnecessary overhead. Only *after* that pain enumeration does
the page present the product.

**Product framing**: three tabs — Project management / Analytics & analysis / Administration — under "One place to
manage all your translation work". "Real-time reports on project progress, team performance, and translation quality".

**Primary CTA**: "Get started" + "Connect with a memoQ expert".

### Observations
- The Word/Excel pain enumeration is the single best **problem-framing device** I found. It sells to the buyer's
  current reality before describing software. VeritasCAT should adopt this *structure* (not the copy) for its LSP page.
- memoQ is the closest analogue to VeritasCAT's buyer (LSP-first, TMS-centred, enterprise trust) and is therefore the
  most useful competitive benchmark of the whole set.
- Their trust stack is certification-led. VeritasCAT has none, so its trust story must be **evidence-led** instead —
  a genuinely different axis, not a weaker version of the same one.

---

## F. TransPerfect / GlobalLink — https://www.transperfect.com/

**Nature**: an LSP that also sells software. Not a pure product company — it is a *services* company with a platform.

**H1**: "Transforming Global Performance" · "AI acceleration, smart technology, and human precision that power the
world's leading organizations."

**IA**: Industry-first (Gaming, Finance & Banking, Legal, Media & Entertainment, Life Sciences, Travel & Hospitality,
Retail & E-Commerce, Manufacturing), then Technology, then Capabilities, then People. Own LLM ("TowerLLM"), AI training
data (DataForce), AI agents, and a BPO service line.

**Observations**
- The lesson is *organisational*, not communicational: TransPerfect wins by pairing software with a delivery
  organisation. VeritasCAT is software only. Any positioning that implies a services bench ("our experts", "we deliver")
  would be a lie, so VeritasCAT must sell *control over the customer's own team and vendors*, not *outsourced delivery*.
- Their "TowerLLM" and Smartcat's "AI procurement" confirm that model ownership and supply ownership are becoming
  competitive claims. VeritasCAT owns neither and should not enter that fight.

---

## G. Smartling — https://www.smartling.com/

**H1 (body)**: "Translate for every market, automatically"
**Sub**: "AI-powered translation software takes on the manual steps, and real language experts step in for the judgment
calls. **Up to 100% automation** keeps translation moving at the speed your business demands."

**Trust — award-led**: Forrester Wave Leader 2026 · "Top25 Rank 12" · TranslationManagement Leader badge · AI
Breakthrough Award 2026. Plus "TRUSTED BY" logo strip (DoorDash, IHG, Walgreens, Therabody).

**Buyer segmentation by function**, not by company size: MARKETING · LOCALIZATION · ENGINEERING, each with a distinct
promise ("Content that converts in every language" / "Automation that frees you for strategy" / "Ship your features, not
translation files").

**Competitive claim, explicit**: "**Retire the vendor pool you're managing today** (language service providers, project
managers, and outside reviewers) for a single solution". Also "Ranked #1 in G2's Grid for Translation Management for
five straight quarters."

**Proof devices**: product screenshots shown at two viewports (desktop + mobile asset pairs) — a responsive-evidence
pattern worth copying.

**Service guarantee**: "We stand behind every translation, with free revisions included as standard." A commercial
promise VeritasCAT cannot make.

### Observations
- Smartling's most aggressive move is positioning **against the LSP vendor pool** — i.e. it sells to enterprises by
  promising to remove the agencies. This is precisely the opposite of VeritasCAT's likely champion (the LSP itself).
  Important: do not accidentally borrow enterprise-only copy onto an LSP-facing page.
- Award badges are the cheapest available trust substitute for certification. VeritasCAT has neither and must not
  invent either.

---

## H. Crowdin — https://crowdin.com/

**H1**: "**The context layer for your translations**"
**Sub**: "The right translation is the one that fits your context. Crowdin is an AI-powered localization platform that
brings your company's knowledge, rules and technical checks into one place you control, ready for every translator and
AI agent."

**Two-sided entry, stated plainly**: "Start 30-Day Enterprise Trial" / "Book a Demo" for enterprises, and, in smaller
type beneath: "Indie developer or crowdsourcing project? **Try Crowdin.com**". Two products, two funnels, one page.

**Trust**: "Based on **771 reviews on G2**" — review-count social proof rather than logo wall.

**The 6-step pipeline explainer** is the best *product-mechanism* visual in the set: Connect your systems → Add context
→ Translate with AI → Review, if needed → Deliver translations → Reuse corrections. Each step has 3 bullet micro-states
("System connected / Sync rules set / New content received"). It teaches the product in ~20 words per step.

**Claimed capability specifics**: "100+ file formats" · "Hundreds of connectors" · "branch-based translation
management" · "BYO model: OpenAI, Anthropic, Azure AI or another one" · "Human review is optional."

### Observations
- Crowdin owns the *developer* narrative and does not pretend to be a translator's CAT tool. Their "context layer"
  framing is a surgical, ownable category — a good model for how narrow a positioning can be and still be credible.
- The 6-step explainer is directly reusable as a structural pattern (the mechanism, not the words).
- "Human review is optional" is the philosophical opposite of VeritasCAT's premise. That contrast is a real
  positioning wedge for buyers who cannot accept optional human review.

---

## I. Lokalise — https://lokalise.com/

**H1**: "Language quality. Turnaround speed. No compromise."
**Sub**: "Lokalise, the world-class AI localization platform. … You intelligently connect your entire content ecosystem,
translate in your voice, and deploy across all your markets continuously and at scale."

**Trust**: "Trusted by **1 million users** across 3,000+ companies. 10% of global Fortune 500 companies run localization
with Lokalise." + 13 logos (Life360, Pleo, CoachHub, Blockchain, HiBob, King, Telefónica, Whirlpool, HelloFresh, DHL,
Orange, Hyundai, Shell).

**Problem-first structure — a different pain model from memoQ**: "Localization often fails in one of two ways. Either
there's no real system behind it, or the system you have can't keep up." Two named situations with lived-experience
bullets ("Everything stops when one person isn't available", "The same content being paid to translate twice", "AI used
outside the system, not embedded in it"), each with its own exit CTA ("Simplify localization" / "Scale localization").

**Buyer personas given invented names**: "**Builders**" (developers, PMs, designers) and "**Shapers**" (marketing,
content, creative) — each with a "What matters" list. An unusually confident persona-naming device.

**Proof metrics presented as benefits**: "10x faster releases" · "Up to 90% lower costs" · "95% AI accuracy" ·
"100% on-brand". *(Vendor claims.)*

**Capability specifics**: "60+ integrations" · "30+ file formats, 33 webhooks, and 10 pre-built SDKs" · "95 API
endpoints". Note: they quantify exactly the things VeritasCAT also has (formats, webhooks, API) — which means the
number itself is not differentiating; the *governance* around it might be.

### Observations
- "Two ways localization fails" is a sharper problem framing than a four-quadrant diagram and costs one screen.
- Invented persona names (Builders/Shapers) create internal vocabulary the buyer can adopt. Worth testing, but risky
  for a conservative institutional buyer — a translated-away name can read as gimmicky.
- Their claim density (a number in nearly every card) is possible because they measure their own SaaS telemetry.
  VeritasCAT has no comparable telemetry and must not imitate this density.

---

## J. Competitive patterns — cross-cutting (my synthesis)

1. **Every single competitor leads with AI.** All nine. AI is therefore not a differentiator; it is the price of entry.
   Any VeritasCAT positioning built on "AI-powered" is invisible.
2. **Two conversion archetypes**: self-serve (Smartcat, Crowdin, Lokalise, Trados — free trial, no gate) vs
   sales-gated (Phrase, XTM, memoQ, Smartling, TransPerfect — demo request only). Segment correlates: SMB/developer →
   self-serve; enterprise/institutional → sales-gated.
3. **Trust-stack hierarchy**, strongest to weakest as used in market: certification badges (memoQ ISO/SOC2) > award/
   analyst badges (Smartling Forrester, Crowdin G2 count) > logo walls (everyone) > scale counters (everyone) > named
   testimonials (Trados, XTM). VeritasCAT currently has **none of the top two** and cannot get them quickly — see
   `11-trust-and-credibility-strategy.md`.
4. **Quality-scored routing is converging** (Trados Confidence routing ≈ XTM TQI Routing ≈ Phrase Auto Adapt/Quality
   Estimation ≈ Lokalise AI Scoring). The *idea* is commoditising; the *evidence standard behind the score* is not yet
   contested, and that is where VeritasCAT's MQM work is genuinely differentiated.
5. **Nobody in the set positions around signed, independently verifiable delivery evidence.** Trados says "auditable",
   Phrase says "auditable and traceable", memoQ says "compliance" — none of them publishes a verification key for a
   delivery artefact. This is the clearest unoccupied position found. See `05-market-positioning-strategy.md` §5.
6. **Pricing transparency is near-zero** across the enterprise set; only Trados and Smartcat publish any pricing at all
   (both entry-level). VeritasCAT's "we don't publish pricing" is therefore *market-normal*, not a deficiency.
7. **Segment-first homepage structure is the dominant pattern** for multi-buyer platforms (Trados 3-way, Smartling
   3-way by function, Lokalise 2-way personas, Smartcat 5-way by department). A single generic message is not used by
   any serious player.

---

## K. Pricing observations — the commercial floor of the market

**Research date 2026-10-27.**

### Trados — pricing published, per-seat, self-serve (https://www.trados.com/pricing/)
Currency shown GBP; USD/EUR/JPY/CAD selectable. Prices exclude VAT. All plans carry a **14-day free trial**.

| Plan | Price | Cloud throughput | Notes |
|---|---|---|---|
| **Trados Go** (browser CAT) | **£24/mo** (£288/yr) | 1m target words/yr | "works in any browser on any device, nothing to install" |
| **Trados Freelance** (desktop+browser) | **£34/mo** (£408/yr) | 1m/yr cloud + unlimited desktop | MultiTerm terminology included; QA included |
| **Trados Freelance Ultimate** | **£45.72/mo** (£548.64/yr) | same + Language Weaver Pro included | "12m characters yearly" of LW Pro |

Add-on: Language Weaver Pro (12m chars/yr). Claim: "ranked first in 31/32 languages in independent benchmarking" —
vendor claim, source not linked from the pricing page.

Note the **throughput-metered model**: price is per seat *and* per-million-words-per-year on cloud. This is the
dominant monetisation pattern for the individual tier and it is directly relevant to VeritasCAT's pricing debate
(see `09-commercial-conversion-strategy.md` §6).

### Lokalise — pricing published, 4 tiers, per-seat + usage allowances (https://lokalise.com/pricing/)
"All plans come with a **free 14-day trial, no credit card required**."

| Tier | Annual-billing price | Positioning line | Notable gates |
|---|---|---|---|
| Explorer | **$149/mo** | "essentials, done right and fast" | unlimited hosted words; 5 projects; 10 languages; 2 integrations; 240K standard AI words/yr |
| Growth | **$379/mo** | "scaling teams … automation and control" | unlimited projects/languages; 40k Pro AI words/yr; glossary + TM |
| Advanced | **$1,049/mo** | "complex, multi-product workflow" | 150k Pro AI words/yr; style guide; user groups; **2FA**; branching/versioning |
| Enterprise | "Get an estimate" | "bespoke security and support" | **SSO (SAML)**, **audit logs**, custom workflows, dedicated CSM |

**The critical observation**: **SSO and audit logs are Enterprise-only gates.** Every vendor in this set does the same
thing — identity federation and auditability are the features that define the enterprise tier. VeritasCAT shipping
OIDC SSO + SCIM at the platform level is therefore *commercially normal and necessary*, not a bonus. See
`03-competitive-feature-matrix.md`.

### Smartcat — pricing published, 4 tiers, AI-agent framing (https://www.smartcat.com/pricing/)
Radical reframing: the product is sold as **"AI coworkers"** (Chief of Staff, Content Translator Coworker, Content
Creator Coworker, Reviewer Coworker, Quality Assurance Coworker, Content Update Coworker) rather than as features.

| Tier | Price | Framing | Notable gates |
|---|---|---|---|
| Adapt | "Free to start" → **$1,200/yr** | "You direct the work" | unlimited users, linear workflows, **Standard SLA**, TM free/not charged, 100K smartwords |
| Accelerate | Custom | "a larger team, so the same work moves faster" | +Reviewer/Marketplace, **Priority SLA**, 1M smartwords |
| Anticipate | Custom | "coworkers that run on their own and wait for your sign-off" | **API access, SSO & 2FA**, preconfigured reporting + ROI dashboard, 2M smartwords |
| Autonomous | Custom | "a governed AI workforce across your whole organisation" | parallel workflows/branching/triggers, 7 workspaces, "Enterprise governance + Intelligence Fabric", on-site support, 6M smartwords |

Also: "All **80+ formats**" on every tier; "280+ languages"; marketplace "500K+ experts"; Capterra 4.6 / G2 4.6.
**SLA is a named, differentiated, per-tier feature** ("Standard" → "Priority" → "Enterprise SLA" → "Enterprise SLA +
named escalation"). This is the clearest example in the market of SLA being productised rather than promised.

### Sales-gated (no published pricing)
Phrase, XTM, memoQ, Smartling, TransPerfect/GlobalLink, Across, Crowdin Enterprise (30-day trial but no list price),
Matecat (free — no paid tier at all), Wordfast (published per-product licences, see its own pages).

### Synthesis
- The market has **two clean price anchors**: a self-serve individual CAT seat at **£24–46/month** (Trados) and a
  team platform at **$149–1,049/month** (Lokalise). Anything VeritasCAT prices must be reconcilable with these two
  poles or explain why not.
- **Free trial is the majority conversion device** for self-serve tiers (Trados, Lokalise, Crowdin, Smartcat).
- **SSO, audit logs, API access and custom workflows are the universal enterprise upsell gates.**
- Metering is **words/characters per year**, not seats, for AI-heavy tiers. VeritasCAT has no metered AI cost base of
  its own (it proxies a customer-configured provider), which makes word-metering commercially awkward — an important
  constraint for `09`.

---

## L. Matecat — https://www.matecat.com/

**H1**: "The CAT tool that works for you" — and the homepage *is the product*: a live "New project" form (project
name, template, team, from/to language, subject, TM & TB) sits above the marketing copy. "**Sign in to create a
project.** Start translating now!"

**Scale claim**: "Matecat supports **77 file formats**."

**Six "Why choose us" pillars**: AI-driven precision and speed · adaptive machine translation ("**free** adaptive
machine translation provided by ModernMT", 200+ languages) · "**Free to use** … completely free … unlimited access to
all its features, with no restrictions on the number of users or projects" · data security ("secure cloud storage with
advanced encryption … built-in redundancy") · user-friendly · "entirely web-based".

### Observations
- Matecat is the **free floor of the market** and it is credible about it: the product is genuinely free, funded by
  ModernMT. Any VeritasCAT messaging that implies "CAT tools are expensive" is contradicted by Matecat in the same
  search results.
- "77 file formats" vs VeritasCAT's verified **25**. Format count is a **loss-making axis** for VeritasCAT — it must
  be argued on fidelity and governance, never on breadth. This is a direct, evidence-backed reason to demote the
  format-count message (see `05-market-positioning-strategy.md`).
- Putting the product in the hero is the strongest "show, don't tell" pattern in the set — but it requires a free,
  instant-on product. VeritasCAT cannot do this without a real trial (see `09` §5).

---

## M. Wordfast — https://www.wordfast.com/

**Claim**: "the industry's #1 platform-independent, standalone TM tool for translators, LSPs and corporations."
Products: **Wordfast Pro** (desktop, Mac/Windows/Linux downloads offered directly from the homepage), **Wordfast
Classic** ("translation memory inside of an intuitive MS Word-based interface"), **Wordfast Server** ("Share TM assets
across your organization").

**Four-segment solution tree**: Translators · LSPs/Agencies · Corporations · **Educational Institutions**
("over 150 universities worldwide … free educational licenses").

### Observations
- Wordfast is the incumbent that competes purely on **desktop TM, price and platform independence**, with a
  deliberately thin web presence. It is the *anti-VertitasCAT*: no governance story, no AI orchestration, no enterprise
  reporting — and still viable because of file-format fidelity and price.
- The **education segment with free licences** is a real acquisition channel nobody else in this set uses well. A
  low-cost, high-credibility wedge worth considering for VeritasCAT (see `09` §7) — with the caveat that it requires an
  actual free tier.

---

## N. Across Systems — https://www.across.net/

**Language**: the site is German-first (no English homepage in the fetched DOM). Title: "Führend im
Übersetzungsmanagement (TMS)" — "leading in translation management".

**H1**: "Die Zukunft der Übersetzungstechnologie beginnt hier" · "Intelligente Technologie für effiziente
Übersetzungsprozesse."

**Product**: **Across Language Server** — "Translation Management System für Ihr Unternehmen … steuern
Übersetzungsprozesse zentral - mit integrierter Terminologie, Workflows und Qualitätssicherung." Also a **TM quality
check** ("Unsere KI analysiert Ihre TMs auf veraltete, inkonsistente oder doppelte Einträge" — AI analysis of a TM for
stale, inconsistent or duplicate entries) and consulting/project support.

**Six value pillars**: **Maximale Datensouveränität** ("Ihre Inhalte … von sensiblen Daten bis hin zur
unternehmensweiten Terminologie. Ideal für **regulierte Branchen** und Unternehmen mit hohen Sicherheitsanforderungen")
· KI trifft Sprachkompetenz · Modular & skalierbar · Terminologie & Qualität im Fokus · **25 Jahre Erfahrung** ·
Persönlicher Support & Beratung.

**CTAs**: "Demo vereinbaren" / "Jetzt Kontakt aufnehmen". Named testimonials with job titles (Head of Content, IT
Project Coordinator, Translation Manager …), including longevity claims ("seit über 15 Jahren", "seit 2008").

### Observations
- Across is the closest match to the **institutional / regulated-industry** positioning: data sovereignty, controlled
  terminology, 25-year heritage, German-market enterprise. It demonstrates that "governance + sovereignty +
  longevity" is a *proven, sellable* position in this market — VeritasCAT's problem is that it lacks the longevity
  evidence.
- The **TM quality check** ("find stale/inconsistent/duplicate TM entries with AI") is an interesting adjacent
  capability VeritasCAT does not have and should not claim.
- Longevity as a trust device ("25 years", "since 2008") is unavailable to a new platform. This is a structural
  disadvantage that must be compensated by *evidence* rather than *age*.

---

## O. Open questions this research could not answer (for the owner)

1. **No competitor's actual conversion rate, CAC, ACV or win/loss data is public.** Every commercial recommendation in
    `09` is therefore a reasoned hypothesis, not a benchmark.
2. **Keyword volumes and difficulty scores were not obtained.** Research was carried out without access to a keyword
   data provider (Ahrefs/Semrush/Google Keyword Planner). All SEO volume claims are marked qualitative
    in `10-seo-and-content-strategy.md`. **Do not present them as data.**
3. **Several trust counters render client-side** (Trados "0+ language specialists", XTM "0%"). The real figures exist but
    did not survive a static fetch, so they are recorded as unverified rather than guessed.
4. **Enterprise pricing for Phrase, XTM, memoQ, Smartling, TransPerfect and Crowdin Enterprise is not public** and was
    not obtainable without a sales conversation. Marked "not published" throughout rather than estimated.
