# PHRASE_PAGE_BY_PAGE_ANALYSIS.md

**Deliverable 2 of 6 — Phase 37**
Companion to `PHRASE_COMPLETE_WEBSITE_INVENTORY.md`. Every claim here is traceable to a page read
on 27 October 2026. Visual observations are inferences from structure and alt text, not CSS
measurements — see Deliverable 1 §0.

---

## 1. The homepage, section by section

This is the page that sets the template for everything else, so it is analysed in full.

| # | Section | Content | Function |
|---|---|---|---|
| 1 | **Announcement banner** | "New Release Alert! … Quality Gate tells you which jobs are ready to publish … See all eight updates from this quarter." → `/product-launch-december-2026/` | Signals a shipping cadence. The *number* ("eight updates") is the proof, not the feature. |
| 2 | **Hero** | H1: **"The world's leading Language Intelligence Platform"** (the words "Language Intelligence Platform" are the styled half). Sub: "Phrase automates, manages, and delivers multilingual content for deeper customer connections and faster business growth." One CTA: **Request a demo**. | A category created by the vendor, not a product name. One CTA only — the homepage never asks the visitor to choose a plan. |
| 3 | **Logo wall** | ~15 logos, 6 with "Case Study" links (Zendesk, Deliveroo, Braze, what3words, Mazak, Pega, KuCoin) | Immediately after the hero. Not a carousel of 100 — a *curated* set where the clickable ones go somewhere. |
| 4 | **Platform statement** | "The Phrase platform … intelligence to automate workflows, the freedom to connect any tool or engine, and the control to govern global content at scale." → `/platform/` | One paragraph defining the platform before listing products. |
| 5 | **Five pillars (tabbed)** | AI and orchestration · Context and personalization · Control and governance · Composable and connected · Expertise and ecosystem — each a tab with image + paragraph + link | The tab set *is* the enterprise argument. Note "Expertise and ecosystem" is one of five: they sell **people and partners** as a product dimension. |
| 6 | **Atlas callout** | "Phrase Atlas is live … talk to Phrase in your own words, and Atlas sets up projects, builds workflows and pulls reports for you." | Newest capability gets its own band above the fold-line, not a nav item only. |
| 7 | **Phrase for… (roles)** | 5 image tiles: Loc Teams, Developers, Technology, Marketing, Executives → `/roles/*` | Role routing as **imagery**, not a list. Each tile is a photo-real workspace scene. |
| 8 | **"Beyond Translation" — 4 cards** | Expanding the scope · A foundation to build on · Connecting the enterprise · Transforming to value driver | This is where the *economic* argument lives, moving from tool → platform → business outcome. |
| 9 | **Analyst quote** | Forrester TEI quote | Third-party validation, not self-assertion. |
| 10 | **Awards strip** | G2, Nimdzi, TrustRadius 9.1/10, G2 4.5/5 | Five badges, each a *specific number*. |
| 11 | **Forrester Wave** | "Leader … top marks in 21 of 26 criteria" | The single strongest trust asset on the page, given its own band. |
| 12 | **Testimonial carousel** | 5 quotes with photo, name, title, company logo | Carousel, not grid. Each quote is about a *business outcome*, not how nice the UI is. |
| 13 | **Security band** | ISO 27001, SOC 2 Type 2, GDPR, AWS Partner, PCI DSS → "Ready for your security review … 99.9% uptime … same audit trail" → Trust Center | Repeated on almost every page in the site (§3). |
| 14 | **"Latest from Phrase"** | 6 cards: Case Study, News, Blog post, Podcast | Content marketing as a live feed. |
| 15 | **Final CTA** | "Ready to get started?" → Request a demo / Get in touch | Two paths only. |
| 16 | **Mega footer** | Product, Solutions, Resources, Company, Legal + newsletter | |

### What the homepage actually does

- **One conversion action.** "Request a demo" appears 4 times; nothing else competes. There is no
  "Start free trial" on the homepage — the trial lives on `/pricing/`.
- **Proof density is the design.** Logos → analyst quote → awards → Wave → testimonials → certs.
  Five separate trust systems, in a specific order that escalates from peer evidence to
  institutional evidence.
- **The product is barely shown.** One section (§5) contains product imagery. The homepage sells
  *credibility and category*, then hands the visitor to `/platform/` or `/roles/*` to see software.
  **This is the opposite of what a product with weak brand recognition should do** — see
  Deliverable 4.
- **Roles are a first-class axis** with photo tiles, as prominent as products.

---

## 2. `/platform/` — the architecture page

The most instructive page on the site, because it explains a 10-product suite in one scroll.

**Structure:** breadcrumb → H1 "The Phrase Platform" + manifesto ("The only platform where every
language decision is shaped by context, orchestrated for quality, and transformed with AI") →
Book a demo → logo wall → **"One platform. Every team. Every agent."** with a **three-layer
diagram** (intelligence layer / composable technical foundation / interfaces) → Atlas callout →
**"Four stages. Built to compound."** → **"Built to connect, built to extend"** (7 capability
blocks) → **"One platform. Every use case"** (4 products) → **"One platform, every stakeholder"**
(5 role tiles) → **FAQ (7 questions)**.

Three devices are worth copying outright:

1. **The three-layer diagram** — "intelligence layer", "composable technical foundation",
   "interfaces: TMS, Strings, Studio, Portal". A reader can hold the whole product suite in their
   head after one image. Every product on the site then says which layer it belongs to.
2. **"Four stages. Built to compound."** — Context → AI models → Evaluation → Transformation. Each
   stage has a one-paragraph explanation and 3–5 deep links. The last sentence is always a claim of
   *compounding* ("each one sharpening the next"). This converts a feature list into a system.
3. **The FAQ as objection handling** — seven questions, each a real procurement objection: *"How is
   Phrase different from a translation management system?"*, *"Is it safe to use AI and LLMs for
   translation?"*, *"Can I bring my own translation engine?"*. Each answer is 4–6 sentences and
   **ends with a linked capability**, so the FAQ is also internal navigation.

---

## 3. `/platform/tms/` — the product page template

This is the template VeritasCAT's platform pages should follow. Order:

1. **Breadcrumb** `Home | Phrase Localization Platform | Phrase TMS`
2. **H1** "Phrase TMS" + subtitle stating the category ("The leading translation management
   software that automates, translates, and manages content with intelligence and at scale")
3. **Book a demo** — single CTA, repeated at hero and footer
4. **Logo wall** (identical component to homepage)
5. **"Why Phrase TMS?"** — a **tab set of 4 benefits**: *Dedicated workspace for management and
   control / Built for scale with machine translation and AI / Protect your brand and TOV /
   Genuinely vendor agnostic*
6. **Four benefit blocks**, each: **large product screenshot + H3 + 2–3 sentences + a link into a
   deeper capability page**
7. **Security band** (identical component)
8. **CTA**

### The screenshot discipline — the single most important observation

Every benefit image on this page is a **real product screenshot**, and every one carries
**descriptive alt text that names the UI regions visible in it**. Examples verbatim:

> "A user interface highlights Phrase TMS features that ensure brand consistency and tone of voice
> (TOV), including terminology management, quality checks, and reviewer feedback"

> "A user interface displays multiple vendor options and integration settings, showcasing the
> platform's vendor-agnostic approach that allows users to work with diverse LSPs and MT providers
> seamlessly within a unified localization workflow."

> "A visual workflow builder in Phrase Orchestrator showcases codeless automation with connected
> steps, triggers, and actions"

**Interpretation, stated as inference:** the alt text reads as if written to describe a screenshot
that genuinely contains those elements. But the prose is *marketing-shaped* — a description of the
screenshot and a description of the benefit are the same sentence. I cannot verify from outside
whether each screenshot is a live production capture or a curated demo state. **What is verifiable
is that these are screenshots of the product's own UI, not illustrations, and that they are never
presented without a caption that explains what the reader is looking at.** That discipline is the
mechanism by which a 10-product suite stays legible.

**One caveat I will not smooth over:** several images are `.webp` conversions of 2024-era captures
(`Protect-your-brand-and-TOV-with-Phrase-TMS.png.webp`), and the same image is reused across TMS,
LSP and Enterprise pages. The site tolerates screenshot staleness; it does not tolerate *missing*
screenshots.

---

## 4. `/platform/tms/cat-editor/` — the feature page template

The narrowest page type, and the one VeritasCAT most needs.

1. **H1 as a claim**: "The world's most powerful CAT editor" + "Deliver the highest-quality
   translations in the shortest time possible."
2. **CTA**: *Flexible pricing* — note: **not** demo. Feature pages route to pricing, because the
   reader is evaluating, not yet buying.
3. **Logo wall.**
4. **"How our CAT editor can help"** — 3 tabs: *Boost quality and productivity / Drive
   collaboration with our intuitive editor / Work with your preferred settings*.
5. **Three benefit blocks**, each **screenshot + H2 + 2 sentences + one contextual link**:
   - *Drive collaboration* → comments + LQA
   - *Work with your preferred settings* → **dark mode + 10 UI languages**
   - *Boost quality and productivity* → TM, term bases, MT, quality estimation
6. **"CAT editor by the numbers"** — **99.9%** uptime · **24-7** support · **200k+** translators
7. **"CAT editor benefits"** — 4 small icon cards (MT integration 30+ engines · comments and
   notifications · translation resources · …)
8. **Security band**
9. **Accessibility statement** (about the *company*, not the page)
10. **CTA**

**The pattern in one line:** *claim → screenshot → three benefits → three numbers → four icon
cards → trust → CTA.* The numbers block is doing a lot of work: it converts a feature page into a
credibility page without adding copy.

Note what the numbers are: **uptime, support, user count**. Not accuracy. Not speed. Phrase's
feature pages do not publish performance benchmarks — they publish availability and adoption. That
is the honest thing to do when your differentiator is scale, and it is a warning for us: we have no
uptime figure, no support SLA, and no user count we may publish.

---

## 5. `/pricing/` — the commercial page

**Structure:** H1 "Phrase pricing plans" → "All pricing plans come with a **14-day free trial** …
24/7 customer support across all plans" → **three segment tabs** (Business plans / Developer &
Designer plans / Freelancer & LSP plans) → **four currency toggles** (USD/EUR/GBP/CZK) → plan cards
→ **six comparison tables** → FAQ → CTA.

**Plan shape** (Business tab):

| | Team | Business | Enterprise |
|---|---|---|---|
| Price | **1,245 per month** billed annually (shown as a bare number; currency follows the toggle) | **Custom** | **Custom** |
| Seats | Unlimited TMS, 20 Strings | Unlimited TMS, 150 Strings | Unlimited TMS, 150+ Strings |
| Capacities | 1.2M Strings words · 2.5M TMS words/yr · 12M MTUs · 25k AIUs | 3M / 12M / 50M / 100k | Custom |
| CTA | **Get in touch** | **Get in touch** | **Get in touch** |

**Three decisions that matter:**

1. **Only one of three plans shows a price.** Even the priced plan's CTA is "Get in touch", not
   "Buy". There is no self-serve checkout anywhere in the public pricing page — the trial is a
   separate property.
2. **The comparison tables are the real pricing page** — six of them (Capacity, Customer Success,
   Integrations, AI-powered MT, CAT Features, Multimedia), with feature rows annotated by *which
   product* provides them ("Translation memory — Phrase TMS / Phrase Strings"). This is how a
   ten-product suite is priced without ten price lists: **the plan is the bundle, the table is the
   product.**
3. **Support and success are priced features**, not footnotes: "Premium Success Plan", "Tailored
   onboarding", "Workflow audits", "Regular business reviews" appear as Enterprise rows.

**Currency toggles and annual billing** are the only self-service commercial affordances. No
calculator, no ROI tool, no savings estimator on the pricing page (the TEI study lives elsewhere).

---

## 6. `/demo/` — the conversion page

A single-purpose page: one form, no navigation distraction.

**Fields:** first name, last name, **work email**, **role in the team** (13 options incl.
Localization project manager, Software developer, Translator, Legal, Finance, HR, IT, Procurement,
Leadership, Sales, Customer success, Marketer, Designer, Professor, Student, Other), company name,
**company size** (6 bands incl. "Only myself"), country (full ISO list). Optional: "Interested in
something in particular?", free text. **Hidden analytics fields:** UTM source/medium/campaign/
content/term, Button ID, Org ID.

**Three things this form does:**

1. **"Work email"** — the only anti-freeloader gate. Company size and role scope the lead on the
   way in, so sales arrives at the call already knowing which template answers which objection.
2. **UTM + Button ID** — every CTA on the site carries `?button_id=…`. That means the site is
   instrumented to answer *which placement converts*, not just *which page*. Copying the CTA is
   easy; copying the measurement is the real lesson.
3. **"Immediately book a demo at a time that suits you"** — the promise is scheduling, not a
   callback. The CTA sets a time expectation in the same sentence as the ask.

The page also carries three G2 badges above the form ("Based on the authentic reviews of more than
one thousand verified G2 users") and a Trust Center link *inside the form area*, before submission.
**Trust is placed at the moment of highest hesitation.**

---

## 7. `/solutions/language-service-providers/` — the LSP page

The closest analogue to VeritasCAT's own market. Structure: H1 "Localization solutions for
translation companies" → "Collaborate with your clients and translators in a unified, secure online
platform" → logo wall → **"Why Phrase?" tabs (5)**: Elevate your translations · A powerful CAT
editor wherever you need it · Integrate into your workflow · Manage translation progress ·
Collaborate on projects → five blocks with screenshots and deep links → **icon-card grid** (Track
keys · Ensure consistent quality · …) → security band → CTA.

**The competitive move on this page is a single paragraph, and it is worth quoting in full:**

> "Unlike platforms such as Smartling, which run their own in-house translation network, Phrase has
> no competing services business, so LSPs never end up bidding against their own platform provider.
> [See how Phrase compares to Smartling]"

This is the most commercially sophisticated sentence on the entire site. It identifies the LSP's
**structural fear** — *my software vendor is also my competitor* — and answers it by giving up a
revenue line. It is a positioning decision expressed on a solution page, and it tells us something
uncomfortable about VeritasCAT: **we do run a services business (TMU), so we cannot make this
promise to LSPs.** Deliverable 4 and 5 must deal with that honestly rather than borrowing the
sentence.

---

## 8. `/solutions/enterprise/` and `/roles/translators/`

**Enterprise** follows the same skeleton with a different value axis: *connect and collaborate*,
*translate at scale*, *automate workflows*, each a screenshot + bullets, then security band, then
**Success Plans** (paid consulting), then competitor callouts against Lokalise and Smartling, then a
customer-story rail. It also states infrastructure claims — "zero downtime deployments and a 99.9%
uptime" — which is the kind of claim that must be substantiated internally.

**Translators** is the one page written *to an individual* rather than a buyer: "Work in our
intuitive interface built by translators, for translators." Tabs: Collaboration / Quality / Context
/ Customizability. Blocks include **dark mode and 10 UI languages** — features that matter to a
daily user and not at all to a procurement committee. Then "Phrase by the numbers" (200K+
translators, 99.9% uptime, 24-7 support), testimonials **from a freelance translator** as well as a
company UX writer, and a final CTA asking translators to get in touch.

**This page exists to capture individual professionals**, who are not the buyer but are the
influencer and the supply side. VeritasCAT has a genuine advantage here — our product is designed
for institutional work, but TMU's 2,000+ linguist network means individual translators are a real
audience, not a marketing fiction.

---

## 9. `/why-phrase/` — the competitive page

Contains the most reusable artefact on the site: a **10-vendor comparison table** with columns
*Vendor · Best for · Platform breadth · AI depth · Developer Support · Vendor neutral · Enterprise
scale*, grading Phrase and nine rivals (Smartling, XTM, RWS, Lokalise, Crowdin, TransPerfect,
Translated, Smartcat, Intento). Phrase's own row is factual; rivals are characterised with phrases
like "Limited AI capabilities", "Moderate", "Often bundled with services".

Below it: **"Supported content types and use cases"** as six tabs, each a *scene photograph* plus
paragraph plus deep link — a different visual strategy from the product-heavy pages, because the
subject is the customer's content, not our software. Then onboarding ("Dedicated Customer Success
Manager, Custom training and setup, Priority support, Implementation guidance"), then the security
band.

**Note on the comparison table:** it is a marketing asset with no external citation for its claims
about competitors. VeritasCAT must not copy this format unless every rival cell is defensible —
and a small institutional vendor has no business grading RWS in a public table. The *structural*
lesson is that a self-audit table (what we do / do not claim) can be published safely;
a competitor-grading table cannot.

---

## 10. `/customers/deliveroo/` — the case-study template

The template is fixed and worth following exactly:

1. **H1 as a headline, not a client name**: "Delivering localization excellence: How Deliveroo took
   its 30-minute promise global"
2. **Share bar** (Facebook/LinkedIn/X)
3. **Executive summary paragraph with numbers up front** — "Project timelines were reduced by up to
   four days and management time by 40 percent"
4. **Hero image** + client background ("From a London lunch break to an international delivery
   business…")
5. **CHALLENGE** (all-caps section label) — the broken process, described concretely
6. **PULL QUOTE** with attribution and photo — *"…it became unsustainable to work without a proper
   Translation Management System."*
7. **SOLUTION** — names the specific products used (Strings, Figma plugin, TMS) and *in what order
   they were adopted*, which is honest about the upsell path
8. **WHY PHRASE** — why they chose it, including that they evaluated others
9. **STATS & FACTS** — 3–4 numeric outcomes with units ("3-4 day reduction in project timelines")
10. CTA

The ordering is the lesson: **problem → quote → solution → why → numbers.** The numbers appear
*last*, after the reader believes the story, and each number has a unit. VeritasCAT currently has
**no customer evidence of this kind and may not invent any** — Deliverable 5 proposes what to put
in its place.

---

## 11. `/security/` — the trust page

Not a landing page. A **full security statement** with ~17 headed sections: governance, certifications,
hosting and data residency, encryption in transit/at rest, retention (60 days after expiry),
account security (RBAC, SAML 2.0 SSO, 2FA, scoped API tokens, audit logging), secure development
(peer review, SAST, secret scanning, OWASP Top 10, monthly pen tests against OWASP ASVS),
vulnerability management, **responsible AI** (prompt-injection and vendor review), internal access,
logging (12-month retention), business continuity (**RTO 8h / RPO 6h**, tested annually), incident
response, sub-processors.

Four properties make it credible rather than decorative:

- **Named standards**: ISO/IEC 27001, SOC 2 Type II (Security, Availability, Confidentiality),
  OWASP ASVS, TLS 1.2+, AES-256, SAML 2.0.
- **Numbers with units**: 60-day deletion, 12-month log retention, 8h/6h RTO/RPO, monthly pen tests.
- **Scoped claims**: "Some documents require acceptance of an NDA"; "Phrase does not store full card
  numbers."
- **Separation of evidence**: the *statement* is public; the *certificates* are in the Trust Center,
  behind NDA. That is how you publish trust without leaking audit reports.

**VeritasCAT cannot publish any of this.** It has no ISO 27001, no SOC 2, no data-residency option,
no published RTO/RPO, no pen-test programme. The correct response is not to write a thinner version
of this page — it is to write a *truthful capability page* about what the product actually enforces
(six roles, DB-level tenant scoping, TOTP MFA, revocable sessions, signed delivery attestations) and
state the absences explicitly. Deliverable 5 §Security.

---

## 12. `/about/` — the company page

Mission ("when you unlock language, you unlock opportunity"), story (2010 Memsource → 2021 Phrase
acquisition → 2022 brand unification), values (3), **leadership (7 named executives with photos and
LinkedIn links)**, **offices (4 cities with addresses and photos)**, sustainability, careers, then
security band and CTA.

**Why this works for enterprise buyers:** a procurement team evaluating a vendor needs a legal
entity, named accountable officers, and physical addresses. Phrase publishes all three. The page is
not decoration; it is due diligence.

**VeritasCAT's equivalent asset is stronger and currently wasted:** ANP is an *institution* with a
notarial function, and TMU is an operating unit with an accountable management chain. That is a more
serious institutional story than a 2010 startup's acquisition history. It has never been told
properly.

---

## 13. `/resources/` — the content hub

Four labelled rails (Blogs, Webinars, Reports & Guides), each showing 3 items with image, category
label, headline, 2-line excerpt, "Read more". Plus an "Insights" hero for a flagship asset (Buy or
Build) and links to the Help Center and newsletter.

**The mechanism:** each rail shows exactly **three** items and a "View more" — enough to prove the
library exists, never enough to browse away. The homepage's "Latest from Phrase" is the same
component. Content marketing here is a *credibility signal on marketing pages*, not a destination
competing with the product.

---

## 14. Cross-page findings

1. **The security band appears on at least 8 of the 12 pages inspected** — hero, platform, TMS, CAT
   editor, LSP, Enterprise, Translators, About. Identical copy: "ISO 27001 and SOC 2 Type 2
   certified and GDPR compliant, with US and EU data residency, SSO and 99.9% uptime." It is the
   most repeated paragraph on the site. Trust is not a page; it is a **component**.
2. **Every page ends with the same CTA block** (Request a demo / Get in touch). No page terminates
   without a next action.
3. **Breadcrumbs everywhere** — three levels deep on feature pages. The site is never more than two
   clicks from a hub.
4. **FAQ appears on platform pages**, not just pricing. Objection handling is distributed.
5. **Numbers are always specific and unit-bearing**: "21 of 26 criteria", "30+ engines", "200+
   integrations", "10 supported UI languages", "1,200,000 Strings words". Never "many" or "lots".
6. **Competitor naming is routine** (Smartling, Lokalise, Crowdin, XTM, RWS). Phrase is confident
   enough to name rivals in body copy, not just in comparison pages.
