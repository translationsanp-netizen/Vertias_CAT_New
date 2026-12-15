# PHRASE_COMPLETE_WEBSITE_INVENTORY.md

**Deliverable 1 of 6 — Phase 37**
Research date: **27 October 2026** · Reference site: `https://phrase.com/`
Status: research only. Nothing in this document has been implemented, and no VeritasCAT
application code was touched.

---

## 0. Method, and the limits of the method

### How the inventory was built

The site is WordPress (WP REST API is public at `/wp-json/wp/v2/`). That is the single most
important research finding, because it turned a screenshot exercise into an inventory exercise:
the page hierarchy, titles and parent relationships are **published as data**, not inferred from
menus.

| Source | What it gave | URL |
|---|---|---|
| Sitemap index | 12 child sitemaps: pages, posts, case studies, newsroom, webinars, resources, series, jobs, authors | `https://phrase.com/sitemap_index.xml` |
| WP REST `pages` | Full page list **with `parent` IDs** → the real IA tree | `/wp-json/wp/v2/pages?per_page=100&page=1..3` |
| WP REST `pages?parent=<id>` | Exact child lists per section (platform, solutions, industries, roles, integrations, security, ecosystem, resources, about) | e.g. `/wp-json/wp/v2/pages?parent=944` |
| WP REST `types` | The custom post types: `case-study`, `newsroom`, `phrase_job`, `testimonial`, `team-member`, `phrase_pricing`, `pp_video_block` | `/wp-json/wp/v2/types` |
| WP REST `case-study` | 100+ customer stories with titles | `/wp-json/wp/v2/case-study?per_page=100` |
| Rendered pages | Actual content, structure, alt text, CTA wording | one fetch per page |

### Limitations — stated plainly

1. **No shell network access.** `curl https://phrase.com` fails (`SSL_ERROR_SYSCALL`) because the
   sandbox allowlist does not include `phrase.com`. All page content was retrieved through a
   read-only page fetcher that returns **markdown with tags stripped**. Consequence: **no DOM, no
   CSS, no computed styles, no viewport behaviour, no JavaScript.** Every statement about *visual
   design* below is therefore an inference from structure, alt text, image filenames, section
   ordering and repeated patterns — not a measurement. Where I could not verify, I say so.
2. **Navigation menus are not exposed.** `/wp-json/wp/v2/menus` and `/menu-items` return errors.
   The navigation hierarchy in §2 is reconstructed from (a) the `parent` relationships and (b) the
   breadcrumb trail each page renders (`Home | Phrase Localization Platform | Phrase TMS |
   CAT editor`). It is reliable for hierarchy, but **I cannot confirm which items are in the
   visible mega-menu versus only in the footer.**
3. **Cookie/consent and AB-test variants** are invisible to the fetcher; duplicate CTA labels
   (`?button_id=footer`, `?button_id=pricing_page_direct_team`) prove the site tracks button
   identity for conversion analysis, but the variants themselves are not observable.
4. **Authenticated surfaces are out of scope.** `app.phrase.com`, `eu.phrase.com`, the Academy,
   the Developer Hub (`developers.phrase.com`), the Help Center (`support.phrase.com`) and the
   Trust Center (`trust.phrase.com`) are separate properties. Their *entry points* are inventoried;
   their contents are **not inspected** and are marked as such.
5. **Localised variants exist** (`/de/`, `/fr/`, `/es/`, `/ja/`, `/zh/`) and are not separately
   analysed — they are translations of the same templates, which is itself a finding (§3).
6. **No keyword, traffic or conversion data.** No analytics access, no keyword tool. Any statement
   about *why* a page performs is reasoning, not measurement.

### Status vocabulary used throughout

| Status | Meaning |
|---|---|
| **Inspected** | Content read and recorded in Deliverable 2 |
| **Sampled** | One representative page of a repeated template was inspected; siblings share the template |
| **Inventory only** | URL and title recorded; content not read |
| **Out of scope** | Separate property or authenticated surface |

---

## 1. Counts

| Bucket | Count | Inspection |
|---|---|---|
| Marketing **pages** (WP `pages`) | 300+ across 3 REST pages | 12 Inspected, rest Sampled/inventory |
| **Case studies** | 100+ (REST page 1 returns 100, with more) | 1 Inspected, template Sampled |
| **Integrations** (individual pages) | 22 | 0 Inspected; hub Sampled |
| **Solutions** (use case) | 27 | 2 Inspected |
| **Industries** | 6 | 0 Inspected; hub Sampled |
| **Roles** | 12 | 1 Inspected |
| **Platform** (product + capability) | 15 | 3 Inspected |
| **Security/legal** | 9 | 1 Inspected |
| **Resources** (blog/newsroom/webinars/reports/podcast) | Very large; blog is a separate content engine | Hub Sampled |
| **Paid-landing / campaign pages** (`/campaign/*`, `/ad-*`, `/phraseportal/`, …) | 30+ | **Inventory only — deliberately not analysed.** They are not the public IA |

---

## 2. The navigation hierarchy (reconstructed from `parent` + breadcrumbs)

```
phrase.com/
├── Platform ─────────────────────────── parent 944
│   ├── Phrase TMS ................ /platform/tms/
│   │   └── CAT editor ............ /platform/tms/cat-editor/
│   ├── Phrase Strings ............ /platform/strings/
│   │   └── Strings editor ........ /platform/strings/strings-editor/
│   ├── Phrase Studio ............. /platform/phrase-studio/
│   ├── Phrase Portal ............. /phrase-portal/         (note: NOT under /platform/)
│   ├── Phrase Language AI ........ /platform/ai/
│   │   └── Phrase Language AI API  /platform/ai/api/
│   ├── AI Solutions .............. /platform/ai-solutions/
│   │   ├── Auto Adapt ............ /platform/ai-solutions/auto-adapt/
│   │   ├── Content Groups ........ /platform/ai-solutions/content-groups/
│   │   └── Quality Performance Score  /platform/ai-solutions/quality-performance-score/
│   ├── Phrase Custom AI .......... /platform/custom-ai/
│   ├── Phrase Orchestrator ....... /platform/orchestrator/
│   ├── Phrase Analytics .......... /platform/analytics/
│   ├── Phrase NextMT ............. /platform/nextmt/
│   ├── Job sync .................. /platform/job-sync/
│   ├── Managed Outcomes .......... /platform/managed-outcomes/
│   ├── Success Plans ............. /platform/success-plans/
│   ├── Supported MT Engines ...... /platform/supported-mt-engines/
│   ├── MCP ....................... /platform/mcp/
│   └── Atlas ..................... /platform/atlas/
├── Solutions ────────────────────────── parent 2021  ("Solutions by use case")
│   ├── By outcome (6) .... speed-to-market, cost-efficiencies, revenue-growth,
│   │                       risk-and-compliance, customer-experience, stakeholder-management
│   ├── By content type .. document-translation, technical-translation, marketing-content-and-
│   │                       campaign-localization, customer-support-content-localization,
│   │                       multilingual-ux, collaborative-localization, language-accessibility
│   ├── By format/medium . ai-dubbing, ai-subtitles, game-localization, app-localization,
│   │                       website-localization, software-localization
│   ├── By buyer ......... enterprise, language-service-providers, non-profit, pro-translation-services
│   └── By mechanism ..... machine-translation, workflow-automation, continuous-localization-releases,
│                           translation-quality-assurance
├── Industries ───────────────────────── parent 85890
│   └── travel, automotive, technology, manufacturing-and-engineering, retail-and-ecommerce, gaming
├── Roles ────────────────────────────── parent 1575  ("Solutions by role")
│   └── localization-managers, developers, technology, marketers, executives, translators,
│       product-managers, designers, tech-writers, customer-support-agents,
│       learning-and-development-managers, other-business-roles
├── Integrations ─────────────────────── parent 1328
│   └── 22 pages: figma, github, gitlab, contentful, aem, salesforce, zendesk, braze, hubspot,
│       marketo, storyblok, sanity-io, kontent-ai, builder-io, paligo, tridion, optima-ai,
│       google-drive, dyspatch, captionhub, parta, unity, wordpress-translation-plugin, …
├── Ecosystem ────────────────────────── parent 135712
│   └── aws, taus, snap-by-uber-ai-solutions, vistatecverifier
├── Customers .......................... /customers/   (custom post type `case-study`)
│   └── 100+ stories: /customers/<slug>/
├── Resources ────────────────────────── parent 2635
│   ├── /resources/ ............... hub
│   ├── /resources/reports/ ....... parent 2635
│   ├── /resources/webinars/ ...... parent 2635
│   ├── /blog/ .................... separate engine, thousands of posts
│   ├── /events/ .................. parent 41011, conference landings
│   └── /newsroom/, /podcast/, /awards-reviews/, /featured-stories/
├── Company
│   ├── /about/ ................... inspected
│   ├── /why-phrase/ .............. inspected
│   ├── /security/ ................ inspected
│   │   ├── /security/bug-bounty-program/
│   │   └── /security/bug-bounty-program-scope/
│   ├── /careers/, /contact/, /brand/, /imprint/, /legal/, /privacy/, /cookies/,
│   │   /subprocessor-overview/, /whistleblowing/, /acknowledgements/
│   └── /about/environmental-and-social-sustainability-statement/
├── Trust / comparison
│   ├── /phrase-vs-smartling/, /phrase-vs-crowdin/, /phrase-vs-lokalise/,
│   │   /phrase-vs-xtm/, /phrase-vs-smartling/
│   └── /buy-or-build/, /localization-audit/, /phrase-tei-report/
└── Conversion
    ├── /demo/ .................... inspected (form + field list)
    ├── /pricing/ ................. inspected
    ├── /pricing-demo/, /product-demo/, /thank-you-demo/
    └── trial → app.phrase.com (separate property, out of scope)
```

`/phrase-portal/` sits at the root while `/platform/phrase-studio/` sits under Platform — an
inconsistency in their own IA, not a parsing error. Worth noting because **the same mistake is
easy to make** when a product is added late.

---

## 3. Page register with inspection status

### 3.1 Platform hub and products

| URL | Title | Category | Status |
|---|---|---|---|
| `/platform/` | Phrase Localization Platform \| AI Translation | Product hub | **Inspected** |
| `/platform/tms/` | Phrase Translation Management Software | Product | **Inspected** |
| `/platform/tms/cat-editor/` | The world's most powerful CAT editor | Feature | **Inspected** |
| `/platform/strings/` | Phrase Strings | Product | Sampled |
| `/platform/strings/strings-editor/` | Strings editor | Feature | Inventory only |
| `/platform/phrase-studio/` | Phrase Studio | Product | Inventory only |
| `/phrase-portal/` | Phrase Portal | Product | Inventory only |
| `/platform/ai/` | Phrase Language AI | Product | Inventory only |
| `/platform/ai/api/` | Phrase Language AI API | Capability | Inventory only |
| `/platform/ai-solutions/` | AI Solutions | Capability | Inventory only |
| `/platform/ai-solutions/auto-adapt/` | Auto Adapt | Capability | Inventory only |
| `/platform/ai-solutions/content-groups/` | Content Groups | Capability | Inventory only |
| `/platform/ai-solutions/quality-performance-score/` | QPS | Capability | Inventory only |
| `/platform/custom-ai/` | Phrase Custom AI | Capability | Inventory only |
| `/platform/orchestrator/` | Phrase Orchestrator | Capability | Inventory only |
| `/platform/analytics/` | Phrase Analytics | Capability | Inventory only |
| `/platform/nextmt/` | Phrase NextMT | Capability | Inventory only |
| `/platform/job-sync/` | Job sync | Capability | Inventory only |
| `/platform/managed-outcomes/` | Phrase Managed Outcomes | **Service** | Inventory only |
| `/platform/success-plans/` | Success Plans | Commercial | Inventory only |
| `/platform/supported-mt-engines/` | Supported MT Engines | Reference | Inventory only |
| `/platform/mcp/` | MCP | Developer | Inventory only |
| `/platform/atlas/` | Atlas | Product (new) | Inventory only |
| `/quality-evaluation/` | Quality Evaluation | Capability (root-level) | Inventory only |

### 3.2 Solutions — 27 pages, all `parent 2021`

| URL | Primary message | Status |
|---|---|---|
| `/solutions/language-service-providers/` | "Collaborate with your clients and translators in a unified, secure online platform" + **no competing services business** | **Inspected** |
| `/solutions/enterprise/` | "Centralize your localization resources, processes, and vendors in a secure online location" | **Inspected** |
| `/solutions/` (hub) | Solutions by use case | Sampled via children |
| `/solutions/speed-to-market/` · `cost-efficiencies` · `revenue-growth` · `risk-and-compliance` · `customer-experience` · `stakeholder-management` | **Outcome-framed** — each maps to a CFO/COO concern | Inventory only |
| `/solutions/document-translation` · `technical-translation` · `marketing-content-and-campaign-localization` · `customer-support-content-localization` · `multilingual-ux` · `collaborative-localization` · `language-accessibility` | Content-type framed | Inventory only |
| `/solutions/ai-dubbing` · `ai-subtitles` · `game-localization` · `app-localization` · `website-localization` · `software-localization` | Format framed | Inventory only |
| `/solutions/non-profit` · `pro-translation-services` | Buyer framed | Inventory only |
| `/solutions/machine-translation` · `workflow-automation` · `continuous-localization-releases` · `translation-quality-assurance` | Mechanism framed | Inventory only |

**This is the most important structural finding in the document.** Phrase does not have one
"solutions" axis; it has **five overlapping axes**. A visitor can arrive at the same underlying
product through outcome, content type, format, buyer or mechanism. That is a deliberate
search-traffic strategy, and it is why the sitemap has 27 near-siblings that no human navigates —
but each of which matches a distinct query.

### 3.3 Industries — 6 pages, `parent 85890`

| URL | Title | Status |
|---|---|---|
| `/industries/travel/` | Phrase Travel | Inventory only |
| `/industries/automotive/` | Phrase Automotive | Inventory only |
| `/industries/technology/` | Phrase Technology | Inventory only |
| `/industries/manufacturing-and-engineering/` | Phrase Manufacturing | Inventory only |
| `/industries/retail-and-ecommerce/` | Phrase Retail | Inventory only |
| `/industries/gaming/` | Phrase Gaming | Inventory only |

### 3.4 Roles — 12 pages, `parent 1575`

| URL | Title | Status |
|---|---|---|
| `/roles/translators/` | Translation Tools for Linguists & Translators | **Inspected** |
| `/roles/localization-managers/` | Localization managers | Inventory only |
| `/roles/developers/` | Developers | Inventory only |
| `/roles/technology/` | Technology | Inventory only |
| `/roles/marketers/` | Marketers | Inventory only |
| `/roles/executives/` | Executives | Inventory only |
| `/roles/product-managers/` · `designers/` · `tech-writers/` · `customer-support-agents/` · `learning-and-development-managers/` · `other-business-roles/` | | Inventory only |

### 3.5 Integrations — 22 pages, `parent 1328`

figma · github · gitlab · bitbucket (in nav) · contentful · aem · salesforce · zendesk · braze ·
hubspot · marketo · storyblok · sanity-io · kontent-ai · builder-io · paligo · tridion · optimizely ·
google-drive · dyspatch · captionhub · parta · unity · wordpress-translation-plugin

Hub `/integrations/` **Sampled**: faceted filter by **Product** (TMS / Strings / Studio),
**Integration type** (16 categories: game engine, terminology, code repositories, CMS, customer
support, design tools, developer tools, notifications, marketing automation, multimedia, project
management, PIM, translation ordering, storage, third-party-built) and **Partner type**
(technology / services). "Phrase Verified" badge on partner cards.

### 3.6 Case studies — custom post type, 100+

`/customers/` hub **Inspected** (12 category filters: academia, life sciences, manufacturing,
retail, technology, translation, food delivery, professional services, travel, mobility, gaming,
humanitarian). `/customers/deliveroo/` **Inspected**.
Others inventory only, e.g. `zendesk`, `pega`, `kucoin`, `braze`, `what3words`, `blablacar`,
`mercari`, `37games`, `carnegie-mellon-university`, `cleveland-clinic`, `cochrane`,
`stockholm-university`, `toyota-technical-development-corporation`, `yamazaki-mazak-corporation`,
`fujifilm-business-innovation-corp`, `honyaku-center`, `translingo`, `clearly-local`,
`randstad-risesmart`, `wellhub`, `premium-sportswear-brand`, `game-developer-phrase-ec-innovations-collaboration`.

### 3.7 Trust, security, legal

| URL | Status |
|---|---|
| `/security/` | **Inspected** — a full security statement, not a landing page |
| `/security/bug-bounty-program/` + `-scope/` | Inventory only |
| `/why-phrase/` | **Inspected** — includes a **10-vendor comparison table** |
| `/phrase-vs-smartling/` · `-crowdin` · `-lokalise` · `-xtm` | Inventory only |
| `/buy-or-build/` · `/localization-audit/` · `/phrase-tei-report/` | Inventory only |
| `/privacy/` · `/cookies/` · `/legal/` · `/subprocessor-overview/` · `/whistleblowing/` · `/imprint/` · `/acknowledgements/` | Inventory only |
| `trust.phrase.com` | **Out of scope** — separate property |

### 3.8 Company and resources

`/about/` **Inspected** · `/resources/` **Inspected** · `/blog/`, `/newsroom/`, `/events/`,
`/podcast/`, `/awards-reviews/`, `/featured-stories/`, `/resources/webinars/`,
`/resources/reports/` — hub Sampled, individual items inventory only.
`careers`, `contact`, `brand`, `phrase-newsletter`, `research-program`, `partner-referrals`,
`vsp-*` (Verified Solutions Programme) — inventory only.

### 3.9 Deliberately excluded from analysis

`/campaign/*` (30+ paid-landing variants), `/ad-*`, `/demo-kr/`, `/demo-adoption/`, `/mt/`,
`/phraseportal/`, `/product-launch-*/` (quarterly release round-ups), `/partners__trashed/*`,
`/old-terms/`, `/thank-you-demo/`, `/book-a-demo-clone/`. These exist for paid acquisition and
email capture. They are **not** the public information architecture and analysing them would
distort the blueprint. Recorded here so the omission is explicit rather than silent.

---

## 4. What "every page accounted for" does and does not mean here

The register above accounts for **every page type and every section of the IA**, and for every
individual page in the categories that matter to the blueprint (platform, solutions, industries,
roles, integrations, security). It does **not** contain 100+ rows of individual case-study URLs or
thousands of blog post URLs — those are a taxonomy with a shared template, and the template is what
transfers. Deliverable 2 states which template governs which bucket.

**Pages I could not inspect, stated once:** all localised variants; the Developer Hub; the Help
Center; the Trust Center; `app.phrase.com`; the Academy; every page behind the demo form
(`/thank-you-demo/`); and every `/campaign/` variant. None of their content is described.
