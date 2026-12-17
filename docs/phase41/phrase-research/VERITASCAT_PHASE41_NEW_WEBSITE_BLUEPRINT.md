# VeritasCAT Phase 41 — New Website Blueprint

**Status:** proposal for owner approval before implementation.  
**Baseline:** Phase 40 at `e54a441` (52 routes).  
**Goal:** a Phrase-calibre public experience that is defensible from the VeritasCAT capability
register, with no invented proof and no activated commercial workflow.

---

## 1. Positioning and rules

**Approved headline:** *Translation management, built for accountable delivery.*  
**Category:** Enterprise CAT and translation management platform.  
**Three separate offerings:** VeritasCAT SaaS, TMU managed translation services, integrated
enterprise engagement.

**Rules that every page inherits**

1. Real product capture or no image.
2. A limitation statement on every capability page.
3. No customer logos, testimonials, certifications, uptime, prices, SLA, platform-user counts or
   AI/MT engine claims.
4. TMU’s professional network is not a platform-user count.
5. Signing is conditional; no page says every delivery is signed.
6. No public registration, payment, trial or inquiry form.
7. Every page is a real, prerendered route; no empty placeholders.
8. Public and authenticated route separation is preserved.

---

## 2. Main navigation

A Phrase-like eight-part navigation, but only with pages that will exist.

```
Platform ▾
  Overview
  Translation production / CAT editor
  Translation memory
  Terminology
  Quality assurance
  Review and approval
  Workflow and lifecycle
  Reporting
  Delivery integrity
  File formats and document processing

Solutions ▾
  Overview
  By team: LSPs · Enterprises · Institutions · Translators
  By content: Document translation · Software resources · Official documents · Quality and review
  By industry: Legal · Government · Engineering · Healthcare · All industries

Services ▾
  TMU managed translation
  How a project runs
  Translation · Certified/official · Interpretation · Editing/proofreading · Localization · Transcription
  Integrated enterprise solutions

Trust ▾
  Security and access
  Delivery verification
  Capability register

Resources ▾
  Resource library
  Product tour
  Capability register
  FAQ
  File formats (link)
  Platform architecture (link to /platform#architecture)

Developers   → /developers
Pricing      → /pricing
Company ▾
  About ANP and TMU
  Contact
  Commercial overview
  Legal
```

The header uses a floating white capsule, eight triggers, Login, Pricing and a primary
**Explore the platform** action. On mobile it becomes a full-screen accordion with the primary CTA
pinned at the bottom.

**Why this differs from Phrase:** no “Ecosystem” group (there is no partner ecosystem to show), no
“Customers” group (there are no customer stories to show), no “Role” group separate from Solutions
(only four real audiences), and no AI group (MT is a configured provider, not a bundled capability).
This is the Phrase taxonomy reduced to what VeritasCAT can actually fill.

---

## 3. Sitemap

```
/                                      Home
/home                                  alias
/home/prototype                        internal motion prototype (noindex)

/platform                              Platform hub
/platform/translation-production       CAT editor / translation production
/platform/translation-memory
/platform/terminology
/platform/quality
/platform/review
/platform/workflow
/platform/reporting
/platform/delivery
/platform/file-formats                 new

/solutions                             Solutions hub
/solutions/lsp
/solutions/enterprise
/solutions/institutions
/roles/translators                     preserved URL
/solutions/document-translation        new
/solutions/software-localization       new
/solutions/official-documents          new
/solutions/quality-and-review          new

/industries                            Industries hub
/industries/legal-justice
/industries/government-institutions
/industries/international-organizations
/industries/healthcare-medical
/industries/engineering-infrastructure
/industries/finance-business
/industries/education-research
/industries/technology-digital

/services                              TMU managed services hub
/services/process
/services/inquiry
/services/translation
/services/certified-official
/services/interpretation
/services/localization
/services/editing-proofreading
/services/transcription
/enterprise-solutions                  integrated offering

/security                              security and boundaries
/verify                                delivery verification
/library                               resource library
/library/capability-register           new
/library/faq                           new
/product-tour                          new
/developers                            new API / identity / integration page
/pricing                               commercial structure, no prices
/commercial                            commercial overview (preserved)

/about                                 ANP → TMU → VeritasCAT
/contact                               contact routing, no form
/legal/privacy
/legal/terms

/features/*                            legacy URLs preserved/redirected to /platform/*
/integrations                          existing integration/API page (reframed)
```

**Canonical page count:** 53 content pages, plus aliases and legacy URLs.

---

## 4. Page-by-page specification

### 4.1 Homepage — `/`

**Purpose:** state the category, show the product, prove the record, route to the right next step.  
**Audience:** LSP owner, enterprise localisation lead, institutional translation manager; secondary
translator.  
**Key message:** “Translation management, built for accountable delivery.”

**Structure (12 movements)**

1. **Hero** — near-black/navy field, 88 px headline, one sentence, Explore platform + See product tour.
   A large C05 product stage at 1,300 px wide, with one or two real annotations.
2. **Mechanism rail** — four verifiable facts: 24 formats · 5 report families · 6 roles · conditional
   Ed25519. Each links to the page that proves it.
3. **Platform statement** — a wide paragraph and “Explore the platform”; the category explained in
   plain language.
4. **Product pillars (tabbed)** — five tabs: Production, Linguistic assets, Control, Delivery,
   Assurance. Each swaps a large product capture and a 2–3 sentence explanation.
5. **The record callout** — a pale panel with C17 signed attestation and a link to `/verify`; “not
   every delivery is signed” stated in the same block.
6. **“Built for the people accountable for the work”** — four audience tiles (LSP, enterprise,
   institution, translator), each a typographic/product-crop card, not stock people.
7. **Beyond the file** — four editorial cards: recorded production, governed terminology, computed
   quality, verifiable delivery. Each links to a capability page.
8. **Worked example** — C03/C09/C10 three-screen sequence from the fictional Meridian tenant,
   captioned; “one project, three documents, three stages”.
9. **Evidence band** — a saturated cyan/blue band with the capability register, verification, security
   and limitation statements. No badges, no logos.
10. **“What we do not claim”** — a compact, confident block: no certifications, no customer logos,
    no uptime, no platform-user count, signing conditional. Link to `/library/capability-register`.
11. **From the resource library** — four cards: Product tour, Capability register, Delivery
    verification, Security.
12. **Closing CTA** — saturated cyan band: Explore platform / Talk to TMU. Institutional line below.

**Visuals:** C05 (hero), C01 or C03 (pilars), C09 (review), C10 (quality), C17 (delivery), C08
(terminology), C06 (translator). All real, all labelled.

**CTA:** Explore the platform (primary), See product tour / Talk to TMU (secondary).

**No:** customer logos, testimonials, awards, certifications, customer numbers, trial, form.

---

### 4.2 Platform hub — `/platform`

**Purpose:** explain the architecture and route to 10 capabilities.  
**Audience:** evaluator, technical buyer, procurement.

**Structure**

1. Dark navy/cyan hero with C01 and the line “One environment from the first segment to the signed delivery.”
2. **Four-layer architecture map:** Production, Linguistic assets, Quality & review, Delivery & evidence, with Access & assurance as a cross-cutting band. MT shown inside Production as “configured provider”.
3. **Capability index** — 10 rows, each with the problem it solves, the capture ID and a link.
4. **One record** — C03 and a short explanation of shared segment/review/quality/delivery state.
5. **Delivery integrity** — C17 and link to `/verify`.
6. **Who operates it** — LSP / enterprise / translator / institution routes.
7. **FAQ** — 6 procurement questions.
8. **Limitation block** and closing CTA.

**Key proof:** C01, C03, C17.

---

### 4.3 Capability pages

Every capability page uses the same skeleton but a distinct capability field colour and media set:

1. **Hero** — breadcrumb, eyebrow, H1, lede, one limitation sentence, large capture or product stage.
2. **What this screen is** — 2–3 paragraphs tied to the visible UI.
3. **Tabbed benefit set** — 3 tabs, each with a real capture/detail and 2 sentences (where evidence exists).
4. **Mechanism band** — real facts from the register (no invented numbers).
5. **What it covers** — capability rows with evidence IDs.
6. **Where it sits in the record** — a small input/output diagram.
7. **Limitation block** — mandatory.
8. **FAQ** — 3–5 real questions.
9. **Related capabilities** and closing CTA.

| Route | H1 direction | Primary evidence | Distinct content |
|---|---|---|---|
| `/platform/translation-production` | “Translate inside the document, not beside it.” | C05, C06 | Segment grid, revisions, document structure, TM/term assistance, formats. |
| `/platform/translation-memory` | “Leverage you can inspect.” | C05, C07 (if added) | Match scoring, concordance, project binding, boundaries. |
| `/platform/terminology` | “The standard quality is measured against.” | C08, C10 | Concept model, per-locale preferred/admitted/forbidden, project binding. |
| `/platform/quality` | “Findings are computed, located and attributable.” | C10 | Rule IDs, severity, blocking/advisory, export gate; MQM as separate human record with limits. |
| `/platform/review` | “Review produces a decision, not a comment.” | C09 | Queue, tracked changes, attributed decisions, delivery gate. |
| `/platform/workflow` | “Lifecycle is a model, so transitions can be checked.” | C03, C04 | Per-document state, valid/invalid transitions, business calendars; no empty templates. |
| `/platform/reporting` | “Figures derived from records, with their definitions attached.” | C12, C13 | Five report families, period/scope, definitions, snapshots; no benchmarks. |
| `/platform/delivery` | “A package the recipient can verify.” | C17, C16, E01, E02 | Manifest, hashes, conditional signing, immutable delivery, reopening. |
| `/platform/file-formats` | “The formats a language operation actually receives.” | C01/C03 | 24-format matrix, extraction options, round-trip boundaries, no unsupported format claims. |
| `/platform/api` or `/developers` | “Credential-authenticated access, scoped and revocable.” | C20 if available; otherwise no screenshot | Scopes, idempotency, rate limits, signed webhooks, OIDC/SCIM config-gated. |

**New capability pages:** `file-formats` and `developers` (or `platform/api`) are justified by the
capability register. They are not SEO filler.

---

### 4.4 Solutions hub — `/solutions`

**Purpose:** show the buyer/user taxonomy and route to real pages.  
**Structure:** dark hero with C01; three directory columns:

- **By team:** LSP, enterprise, institution, translator.
- **By content:** document translation, software resources, official documents, quality/review.
- **By industry:** legal, government, engineering, healthcare, all industries.

Each card has a title, two-line outcome, evidence or limitation and a link. No invented customer
logos.

**Audience pages**

| Route | Purpose | Key content | Evidence |
|---|---|---|---|
| `/solutions/lsp` | Sell to translation companies, with the TMU competition disclosure | Project ops, assignment, terminology, quality, delivery; explicit statement that TMU also bids for managed work | C01, C09, C17 |
| `/solutions/enterprise` | Sell governed production to enterprise teams | Roles/tenancy, identity (config-gated), reporting, API, delivery | C01, C12, C03 |
| `/solutions/institutions` | Sell accountable delivery | approval, hashes, verification, immutability; no legal certification claim | C17, C09, E02 |
| `/roles/translators` | Describe the scoped individual experience | queue, editor, review; invitation-only; no work/rate promise | C06, C05 |

**Use-case pages**

| Route | Purpose | Content | Gate |
|---|---|---|---|
| `/solutions/document-translation` | Content-type use case | 24 formats, document structure, segmentation, round-trip; no OCR claim | 24-format register |
| `/solutions/software-localization` | Software resources | XLIFF, Android, Apple, PO, JSON/YAML, placeholders, RTL; no repo connectors | format register |
| `/solutions/official-documents` | Institutional documents | revision, approval, package, verification; not legal certification | C09, C17, E02 |
| `/solutions/quality-and-review` | Quality programme | deterministic QA, review decisions, terminology, reporting; MQM limits | C10, C09, C08 |

---

### 4.5 Industries — `/industries` and eight pages

Existing eight industry pages are retained and redesigned:

- legal-justice
- government-institutions
- international-organizations
- healthcare-medical
- engineering-infrastructure
- finance-business
- education-research
- technology-digital

Each page has: industry context, document/language challenges, a product-fit section (not a claimed
deployment), related capabilities, a clear availability/authority caveat, and a CTA. No customer
names, sector logos or “trusted by” claims.

**Hub:** a three-column directory with short context and a direct link. No card wall of invented
statistics.

---

### 4.6 Services — `/services` and service pages

**Design boundary:** managed services are human work, not software. They use a warm paper/navy
institutional visual language and **no product screenshots**.

| Route | Purpose |
|---|---|
| `/services` | TMU managed translation hub; six service areas; relationship to the software. |
| `/services/process` | Eight-step project journey, explicitly illustrative. |
| `/services/inquiry` | Preparation checklist; states no form/submission is connected. |
| `/services/translation` | General/specialist translation scope. |
| `/services/certified-official` | Requirements, authority and acceptance caveats. |
| `/services/interpretation` | Modes/availability caveats. |
| `/services/localization` | Content adaptation, RTL, technical delivery. |
| `/services/editing-proofreading` | Review and refinement scope. |
| `/services/transcription` | Audio/video/document support, availability caveats. |
| `/enterprise-solutions` | Integrated software + human services; separate economics and responsibilities. |

Every service page carries: what it is, scope considerations, roles, availability caveat, no
guarantee of acceptance, no invented capacity, and the inquiry-status note.

---

### 4.7 Trust — `/security`, `/verify`, `/library/capability-register`

**`/security`** — a Phrase-style text-first statement, but truthful:
- access control and tenancy, authentication, secret handling, audit, delivery evidence, outbound
  policy, disclosure route.
- a named absence block: no SOC 2, no ISO 27001, no certification, no uptime, no data-residency
  guarantee.
- configuration-gated SSO/SCIM language.
- no Trust Center badge wall.

**`/verify`** — a documentation page:
- what a package contains;
- four verification steps;
- exactly what is signed;
- conditional signing and startup fail-closed behaviour;
- immutability and audited reopening;
- what verification does not prove.

**`/library/capability-register`** — a public self-audit:
- capability table with evidence status and limitations;
- 24 formats, 5 report families, 6 roles, signing conditional;
- no competitor comparison;
- no empty states presented as features.

---

### 4.8 Resources — `/library`, `/product-tour`, `/library/faq`

**`/library`** — a resource hub in the Phrase mould, but only with real artefacts:
- Product tour
- Capability register
- Delivery verification
- Security
- File formats
- Platform architecture
Three-card rails of substantive resources, not invented blog posts.

**`/product-tour`** — the five-chapter interactive product tour on its own route:
Project control → Translate → Review → Quality → Deliver. Real captures, keyboard tabs, captions.

**`/library/faq`** — procurement objections:
“Is this a CAT tool or a TMS?”, “Can it handle our formats?”, “Does it sign every delivery?”,
“Can we self-host?”, “Do you have SSO?”, “Can we use our own MT?”, “What happens after delivery?”,
“Do you have certifications?”. Every answer links to evidence and states a limit.

---

### 4.9 Developers — `/developers`

**Purpose:** a technical buyer page with a dark console aesthetic.  
**Content:** API scopes, credentials, idempotency, rate limits, signed webhooks, OIDC/SCIM
configuration, client portal boundary. No pre-built connectors claimed. No 200+ integrations.  
**Evidence:** API implementation docs; C20 if available (not currently in public assets). If no
capture, use code/terminal-style composition built from real scope names, clearly not a fake UI.

---

### 4.10 Company and commercial

| Route | Purpose |
|---|---|
| `/about` | ANP → TMU → VeritasCAT; why the product exists; no invented leadership/photos/offices. |
| `/contact` | Route by intent: platform evaluation, managed services, security, technical question. No form; state approved channel status. |
| `/pricing` | Three commercial structures (subscription, managed quote, integrated) with no prices; explanation of scope factors; no checkout. |
| `/commercial` | Preserved overview of the three offerings; link to pricing and services. |
| `/legal/privacy` | Approved-text status; no dummy policy. |
| `/legal/terms` | Approved-text status. |

---

## 5. Cross-page components

1. **Header + mega menus** — eight groups, keyboard-operable, full-width panels.
2. **Hero system** — black/navy field, optional abstract band, 88 px headline, one large product stage
   or institutional type composition.
3. **Mechanism rail** — four real facts, each linked to evidence.
4. **Product stage** — one large real capture with labels; optional tabs.
5. **Evidence plate** — capture + route/role/caption + synthetic-data qualifier.
6. **Tabbed benefit set** — vertical tabs, large media, copy, deep link.
7. **Capability grid/rows** — title, meaning, evidence ID.
8. **Limitation block** — the VeritasCAT signature, mandatory.
9. **FAQ accordion** — real procurement questions.
10. **Resource cards** — evidence library only.
11. **Trust band** — the capability register, verification and absences; never fake logos.
12. **Closing CTA band** — saturated cyan, two actions.
13. **Footer** — five columns, legal strip, no newsletter form.

---

## 6. Proof system (the substitute for Phrase’s evidence)

| Phrase proof | VeritasCAT page / component |
|---|---|
| Customer logos | **Mechanism rail** with 24 formats, 5 report families, 6 roles, conditional Ed25519 |
| Analyst / awards | **Capability register** with verified/limited status |
| Certifications | **Absence statement** on security and capability pages |
| Customer stories | **Worked example** from the demonstration tenant, clearly labelled |
| Testimonials | **Review decision record** and delivery evidence |
| Uptime | **No claim**; fail-closed signing startup behaviour |
| LSP no-competition claim | **Explicit TMU competition disclosure** |
| 300-page SEO surface | **Substantive 53-page taxonomy** |

---

## 7. Conversion paths

```
Discovery → Platform / Solutions / Industries / Services
          → Product tour / Capability register / Verify
          → Explore platform
          → Talk to TMU (contact, no form)
          → (blocked) scoping conversation / account / first project / delivery
```

- Primary persistent: **Explore the platform**.
- Secondary persistent: **Talk to TMU**.
- Contextual: **See product tour**, **Verify a delivery**, **Read the capability register**.
- Closing band on every commercial page.
- No demo promise, trial, price, checkout or form.

---

## 8. What is explicitly not proposed

- No customer logos or case studies.
- No AI/MT engine counts or AI leadership.
- No partner ecosystem.
- No Trust Center or certification badges.
- No 300-page SEO surface.
- No competitor grading table.
- No public registration, trial, payment, subscription or inquiry form.
- No empty pages for future content.
- No stock photography of people or offices.
- No copy of Phrase’s copy, visual assets or brand identity.

---

## 9. Baseline preservation

- Keep `/`, `/login`, `/dashboard`, `/projects`, `/handover`, `/admin`, `/workflows`, `/reports`,
  `/resources/*`, `/my-work`, `/reviews`, `/qa`, `/quality`, `/notifications`, `/sso/*` and all
  authenticated behaviour.
- Keep `/roles/translators`, `/solutions/*`, `/services/*`, `/industries/*`, `/pricing`,
  `/commercial`, `/features/*`, `/integrations`, `/security`, `/verify`, `/about`, `/contact`,
  `/legal/*` working.
- Add only real routes. Update the prerenderer, metadata, sitemap and route tests together.
- Preserve the Phase 38 evidence set: C01, C03, C05, C06, C08, C09, C10, C12, C17, E01, E02.
- Withhold C11, C14, C15, R04 and R05.
