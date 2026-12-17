# Phrase — Complete Sitemap and URL Inventory

**Research date:** 2026-12-17  
**Reference:** <https://phrase.com/>  
**Method:** live `robots.txt`, every XML sitemap, the public WordPress REST API, browser mega-menu inspection, footer inspection, and internal-link crawling from inspected pages.  
**Evidence:** 2,915 unique public URLs discovered; 31 pages inspected in Chromium with screenshots; the rest inventoried and classified.

The complete machine-readable inventory — every discovered URL with language, category, title where available, sitemap source, lastmod and inspection status — is:

**[`PHRASE_URL_INVENTORY.csv`](PHRASE_URL_INVENTORY.csv)**

This document records the discovery sources, the shape of the site, the navigation, and the main
marketing-site inventory. The CSV is the complete list; this document explains how to read it.

---

## 1. Discovery sources

`https://phrase.com/robots.txt` is a Yoast block with one sitemap directive:

```text
User-agent: *
Disallow: /*?query-
Disallow: /*&query-
Sitemap: https://phrase.com/sitemap_index.xml
```

The index references twelve sitemaps. All twelve were downloaded and parsed.

| # | Sitemap | URLs | Content |
|---|---|---:|---|
| 1 | `post-sitemap.xml` | 762 | Blog articles |
| 2 | `page-sitemap.xml` | 450 | Marketing pages, part 1 |
| 3 | `page-sitemap2.xml` | 873 | Marketing pages, part 2 |
| 4 | `page-sitemap3.xml` | 126 | Marketing pages, part 3 |
| 5 | `phrase_job-sitemap.xml` | 4 | Job posts |
| 6 | `newsroom-sitemap.xml` | 183 | Newsroom entries |
| 7 | `case-study-sitemap.xml` | 320 | Customer stories |
| 8 | `webinar-sitemap.xml` | 113 | Webinars |
| 9 | `resource-sitemap.xml` | 66 | Reports and guides |
| 10 | `featured-content-sitemap.xml` | 1 | Featured content |
| 11 | `series-sitemap.xml` | 1 | Content series |
| 12 | `author-sitemap.xml` | 22 | Author archives |
| **Unique URLs** | | **2,915** | 2,920 sitemap entries before de-duplication |

The WordPress REST API was also queried for pages and typed content. It reported 320 page objects,
547 posts, 61 customer stories, 61 newsroom entries, 44 resources, 66 webinars and 245 integration
objects. The sitemap counts are higher because translated page variants are represented as separate
URLs (for example `/de/...`, `/fr/...`, `/ja/...`) and some custom-post URLs are duplicated across
sitemaps.

---

## 2. Inventory counts

| Bucket | URLs |
|---|---:|
| English | **1,019** |
| German | 379 |
| French | 361 |
| Spanish | 357 |
| Japanese | 400 |
| Simplified Chinese | 399 |
| **Total unique** | **2,915** |

| English category | URLs |
|---|---:|
| Blog | 564 |
| Customer stories | 62 |
| Newsroom | 62 |
| Webinars | 66 |
| Resources / reports / guides | 112 |
| Platform and product pages | 22 |
| Solutions / use cases | 28 |
| Roles | 13 |
| Industries | 7 |
| Integrations | 23 |
| Ecosystem | 6 |
| Security | 2 |
| Pricing | 1 |
| Company | 2 |
| Careers | 6 |
| Conversion / demo / inquiries | 36 |
| Events | 17 |
| Legal / policy | 6 |
| Campaign / launch / ad landing pages | 18 |
| Other marketing / long-form landing pages | 31 |

The localized sites are translations of the same templates, with their own page inventory and
localized campaign URLs. They were inventoried but not analysed page-by-page; this phase is a study
of the English reference experience. The language switcher exposes English, Deutsch, Français,
Español, 日本語 and 简体中文.

---

## 3. The real navigation

The header has eight top-level groups plus utility destinations. Each group is a disclosure button
that opens a large white rounded mega-menu over the page. The top-level label is also a link to the
hub.

| Group | Hub | Menu structure |
|---|---|---|
| **Platform** | `/platform/` | Capability grid: Conversational AI, Content Adaptation, AI Capabilities, Intelligent Automation, Quality Evaluation, Multimedia Localization, Software Localization, Translation Portal, Tracking and Reporting, TMS, Managed Outcomes, MCP; plus “Explore the Phrase Platform” |
| **Role** | `/roles/` | Localization, Developers, Technology, Marketing, Executives; “Explore all roles” |
| **Solutions** | `/solutions/` | Three columns: **By use case** (machine translation, software localization, website localization, mobile app localization, game localization), **By industry** (technology, retail, gaming, manufacturing, automotive, non-profit), **By value** (speed to market, customer experience, revenue growth, cost efficiencies, risk and compliance) |
| **Ecosystem** | `/ecosystem/` | Build with us, Explore ecosystem, Partners and Integrations, Forward Deployed Engineering, Managed Outcomes, Integrations, GitHub, Figma, Contentful; “Explore all integrations” |
| **Pricing** | `/pricing/` | Business plans, Developer & designer plans, Freelancer & LSP plans; “Explore our plans” |
| **Resources** | `/resources/` | Resource Hub, Blog, Podcast, Webinars, Reports & guides; Explore the Resource Hub; Knowledge Hub, Phrase Academy, Help Center; Insights (Buy or Build) |
| **For Developers** | `developers.phrase.com` | External developer hub; not part of the marketing navigation tree |
| **About us** | `/about/` | About us, Customer stories, Careers, News, Featured stories, Events, Awards & reviews, Academic program |

**Utility destinations:** Login → `eu.phrase.com/idm-ui/signin`; Request a demo → `/demo/`; Search;
language switcher.

The header is a white rounded capsule floating over the hero, with a black primary demo pill. On
mobile it becomes a full-screen accordion with the demo pill at the bottom.

---

## 4. Footer

The footer is a light-grey band with five columns and a dark legal strip:

- **Contact us:** Get in touch, Pricing & plans, Request a demo, Technical support, Partners, Careers.
- **Products:** Language Intelligence Platform, TMS, Strings, Studio, Language AI, Custom AI,
  Auto Adapt, Quality Evaluation, Portal, Orchestrator, Data, Analytics, Integrations.
- **Solutions:** By role, By use case, For enterprises, For non-profits, For LSPs.
- **Resources:** Blog, Podcast, Webinars, Resource hub, Set up guides, Newsroom, Phrase Academy,
  Newsletter.
- **Legal strip:** Legal, Privacy, Sub-processors, Cookies, Security, Trust Center, AI,
  Whistleblowing, Status, Imprint, and five social platforms.

**Footer destinations outside the marketing site:** `support.phrase.com`, `trust.phrase.com`,
`status.phrase.com`, `training.phrase.academy`, `developers.phrase.com`, `eu.phrase.com` (login),
and social profiles on Facebook, LinkedIn, X, Instagram and YouTube.

---

## 5. English marketing-site inventory

This table covers the main marketing taxonomy: homepage, platform/products, solutions, roles,
industries, integrations, ecosystem, pricing, security, company and conversion pages. The complete
1,019-English-URL list, including every blog post, case study, news item, webinar and resource, is in
the CSV. “Inspected” means a Chromium session with a screenshot and DOM/structure extraction;
“Inventory only” means URL, title and category were recorded but the page was not opened for a full
visual analysis.

| Category | URL | Title | Inspection |
|---|---|---|---|
| Company | https://phrase.com/about/ | About Us | Inspected |
| Company | https://phrase.com/about/environmental-and-social-sustainability-statement/ | Environmental & Social Sustainability Statement | Inventory only |
| Conversion | https://phrase.com/contact/ | Contact | Inspected |
| Conversion | https://phrase.com/demo-kr/ | Book a demo – KO | Inventory only |
| Conversion | https://phrase.com/demo/ | Book a demo | Inspected |
| Conversion | https://phrase.com/general-inquiries/ | General inquiries | Inventory only |
| Conversion | https://phrase.com/partner-referrals/ | Partner referrals | Inventory only |
| Conversion | https://phrase.com/partners-inquiries/ | Partner inquiries | Inventory only |
| Conversion | https://phrase.com/partners__trashed/2m-language-services/ | 2M Language Services | Inventory only |
| Conversion | https://phrase.com/partners__trashed/acclaro/ | Acclaro | Inventory only |
| Conversion | https://phrase.com/partners__trashed/acolad/ | Acolad | Inventory only |
| Conversion | https://phrase.com/partners__trashed/actum-digital/ | ACTUM Digital | Inventory only |
| Conversion | https://phrase.com/partners__trashed/argos-multilingual/ | Argos Multilingual | Inventory only |
| Conversion | https://phrase.com/partners__trashed/attached-global/ | Attached Global | Inventory only |
| Conversion | https://phrase.com/partners__trashed/become-a-partner/ | Become a partner | Inventory only |
| Conversion | https://phrase.com/partners__trashed/belazy/ | BeLazy | Inventory only |
| Conversion | https://phrase.com/partners__trashed/berns-language-consulting/ | berns language consulting GmbH | Inventory only |
| Conversion | https://phrase.com/partners__trashed/cgc/ | Congrès Global Communications | Inventory only |
| Conversion | https://phrase.com/partners__trashed/clearly-local/ | Clearly Local | Inventory only |
| Conversion | https://phrase.com/partners__trashed/comactiva/ | Comactiva | Inventory only |
| Conversion | https://phrase.com/partners__trashed/ec-innovations/ | EC Innovations | Inventory only |
| Conversion | https://phrase.com/partners__trashed/intento/ | Intento | Inventory only |
| Conversion | https://phrase.com/partners__trashed/language-inspired/ | Language Inspired | Inventory only |
| Conversion | https://phrase.com/partners__trashed/lionbridge/ | Lionbridge | Inventory only |
| Conversion | https://phrase.com/partners__trashed/locverse/ | LocVerse | Inventory only |
| Conversion | https://phrase.com/partners__trashed/modelfront/ | ModelFront | Inventory only |
| Conversion | https://phrase.com/partners__trashed/paladini-digital-solutions/ | Paladini Digital Solutions + Global Sights Consulting | Inventory only |
| Conversion | https://phrase.com/partners__trashed/seprotec/ | Seprotec Multilingual Solutions | Inventory only |
| Conversion | https://phrase.com/partners__trashed/sinapi/ | Sinapi | Inventory only |
| Conversion | https://phrase.com/partners__trashed/textree/ | TEXTree | Inventory only |
| Conversion | https://phrase.com/partners__trashed/toppan-digital-language/ | TOPPAN Digital Language | Inventory only |
| Conversion | https://phrase.com/partners__trashed/traduno/ | Traduno | Inventory only |
| Conversion | https://phrase.com/partners__trashed/travod/ | Travod | Inventory only |
| Conversion | https://phrase.com/partners__trashed/uptempo-global/ | Uptempo Global | Inventory only |
| Conversion | https://phrase.com/partners__trashed/vistatec/ | Vistatec | Inventory only |
| Conversion | https://phrase.com/partners__trashed/welocalize/ | Welocalize | Inventory only |
| Conversion | https://phrase.com/partners__trashed/wise-st-global/ | Wise ST Global | Inventory only |
| Conversion | https://phrase.com/partners__trashed/wisetranslate/ | WiseTranslate | Inventory only |
| Ecosystem | https://phrase.com/ecosystem-welocalize-opal/ | Welocalize OPAL in Phrase Platform | Inventory only |
| Ecosystem | https://phrase.com/ecosystem/ | Phrase Ecosystem | Inspected |
| Ecosystem | https://phrase.com/ecosystem/aws/ | AWS | Inventory only |
| Ecosystem | https://phrase.com/ecosystem/snap-by-uber-ai-solutions/ | SNAP by UBER AI Solutions | Inventory only |
| Ecosystem | https://phrase.com/ecosystem/taus/ | Taus | Inventory only |
| Ecosystem | https://phrase.com/ecosystem/vistatecverifier/ | VistatecVerifier on Phrase Platform | Inventory only |
| Homepage | https://phrase.com/ | Home | Inspected |
| Industry | https://phrase.com/industries/ | Industries | Inventory only |
| Industry | https://phrase.com/industries/automotive/ | Phrase Automotive | Inventory only |
| Industry | https://phrase.com/industries/gaming/ | Phrase Gaming | Inventory only |
| Industry | https://phrase.com/industries/manufacturing-and-engineering/ | Phrase Manufacturing | Inventory only |
| Industry | https://phrase.com/industries/retail-and-ecommerce/ | Phrase Retail | Inventory only |
| Industry | https://phrase.com/industries/technology/ | Phrase Technology | Inspected |
| Industry | https://phrase.com/industries/travel/ | Phrase Travel | Inventory only |
| Integration | https://phrase.com/integrations/ | Integrations | Inspected |
| Integration | https://phrase.com/integrations/aem/ | AEM integration | Inventory only |
| Integration | https://phrase.com/integrations/braze/ | Braze | Inventory only |
| Integration | https://phrase.com/integrations/builder-io/ | Builder.io | Inventory only |
| Integration | https://phrase.com/integrations/captionhub/ | CaptionHub integration | Inventory only |
| Integration | https://phrase.com/integrations/contentful/ | Contentful | Inventory only |
| Integration | https://phrase.com/integrations/dyspatch/ | Dyspatch integration | Inventory only |
| Integration | https://phrase.com/integrations/figma/ | Figma Integration | Inspected |
| Integration | https://phrase.com/integrations/github/ | GitHub integration | Inspected |
| Integration | https://phrase.com/integrations/google-drive/ | Google Drive | Inventory only |
| Integration | https://phrase.com/integrations/hubspot/ | HubSpot integration | Inventory only |
| Integration | https://phrase.com/integrations/kontent-ai/ | Kontent.ai integration | Inventory only |
| Integration | https://phrase.com/integrations/marketo/ | Marketo integration | Inventory only |
| Integration | https://phrase.com/integrations/optimizely/ | Optimizely integration | Inventory only |
| Integration | https://phrase.com/integrations/paligo/ | Paligo integration | Inventory only |
| Integration | https://phrase.com/integrations/parta/ | Parta | Inventory only |
| Integration | https://phrase.com/integrations/salesforce/ | Salesforce integration | Inventory only |
| Integration | https://phrase.com/integrations/sanity-io/ | Sanity.io integration | Inventory only |
| Integration | https://phrase.com/integrations/storyblok/ | Storyblok | Inventory only |
| Integration | https://phrase.com/integrations/tridion/ | Tridion integration | Inventory only |
| Integration | https://phrase.com/integrations/unity/ | Unity Integration | Inventory only |
| Integration | https://phrase.com/integrations/wordpress-translation-plugin/ | WordPress translation plugin | Inventory only |
| Integration | https://phrase.com/integrations/zendesk/ | Zendesk Integration | Inventory only |
| Platform / product | https://phrase.com/platform/ | Products | Inspected |
| Platform / product | https://phrase.com/platform/ai-solutions/ | AI Solutions | Inspected |
| Platform / product | https://phrase.com/platform/ai-solutions/auto-adapt/ | Auto Adapt | Inventory only |
| Platform / product | https://phrase.com/platform/ai-solutions/content-groups/ | Content Groups | Inventory only |
| Platform / product | https://phrase.com/platform/ai-solutions/quality-performance-score/ | Unlock Quality at Scale with Phrase QPS | Inventory only |
| Platform / product | https://phrase.com/platform/ai/ | Phrase Language AI | Inspected |
| Platform / product | https://phrase.com/platform/ai/api/ | Phrase Language AI API | Inventory only |
| Platform / product | https://phrase.com/platform/analytics/ | Phrase Analytics | Inventory only |
| Platform / product | https://phrase.com/platform/atlas/ | Atlas | Inventory only |
| Platform / product | https://phrase.com/platform/custom-ai/ | Phrase Custom AI | Inventory only |
| Platform / product | https://phrase.com/platform/job-sync/ | Job sync | Inventory only |
| Platform / product | https://phrase.com/platform/managed-outcomes/ | Phrase Managed Outcomes | Inventory only |
| Platform / product | https://phrase.com/platform/mcp/ | MCP | Inventory only |
| Platform / product | https://phrase.com/platform/nextmt/ | Phrase NextMT | Inventory only |
| Platform / product | https://phrase.com/platform/orchestrator/ | Phrase Orchestrator | Inventory only |
| Platform / product | https://phrase.com/platform/phrase-studio/ | Phrase Studio | Inspected |
| Platform / product | https://phrase.com/platform/strings/ | Phrase Strings | Inspected |
| Platform / product | https://phrase.com/platform/strings/strings-editor/ | Strings editor | Inspected |
| Platform / product | https://phrase.com/platform/success-plans/ | Success Plans | Inventory only |
| Platform / product | https://phrase.com/platform/supported-mt-engines/ | Supported MT Engines | Inventory only |
| Platform / product | https://phrase.com/platform/tms/ | Phrase TMS | Inspected |
| Platform / product | https://phrase.com/platform/tms/cat-editor/ | CAT editor | Inspected |
| Pricing | https://phrase.com/pricing/ | Pricing | Inspected |
| Role | https://phrase.com/roles/ | Solutions by role | Inventory only |
| Role | https://phrase.com/roles/customer-support-agents/ | Customer Support Agents | Inventory only |
| Role | https://phrase.com/roles/designers/ | Designers | Inventory only |
| Role | https://phrase.com/roles/developers/ | Developers | Inspected |
| Role | https://phrase.com/roles/executives/ | Executives | Inventory only |
| Role | https://phrase.com/roles/learning-and-development-managers/ | Learning and Development managers | Inventory only |
| Role | https://phrase.com/roles/localization-managers/ | Localization managers | Inspected |
| Role | https://phrase.com/roles/marketers/ | Marketers | Inventory only |
| Role | https://phrase.com/roles/other-business-roles/ | Other business roles | Inventory only |
| Role | https://phrase.com/roles/product-managers/ | Product managers | Inventory only |
| Role | https://phrase.com/roles/tech-writers/ | Tech Writers | Inventory only |
| Role | https://phrase.com/roles/technology/ | Technology | Inventory only |
| Role | https://phrase.com/roles/translators/ | Translators | Inspected |
| Security | https://phrase.com/security/bug-bounty-program-scope/ | Phrase bug bounty program scope | Inventory only |
| Security | https://phrase.com/security/bug-bounty-program/ | Phrase bug bounty program terms and conditions | Inventory only |
| Solution / use case | https://phrase.com/solutions/ | Solutions by use case | Inspected |
| Solution / use case | https://phrase.com/solutions/ai-dubbing/ | AI dubbing | Inventory only |
| Solution / use case | https://phrase.com/solutions/ai-subtitles/ | AI subtitles | Inventory only |
| Solution / use case | https://phrase.com/solutions/app-localization/ | App localization | Inventory only |
| Solution / use case | https://phrase.com/solutions/collaborative-localization/ | Collaborative localization | Inventory only |
| Solution / use case | https://phrase.com/solutions/continuous-localization-releases/ | Continuous localization releases | Inventory only |
| Solution / use case | https://phrase.com/solutions/cost-efficiencies/ | Cost efficiencies | Inventory only |
| Solution / use case | https://phrase.com/solutions/customer-experience/ | Customer experience | Inventory only |
| Solution / use case | https://phrase.com/solutions/customer-support-content-localization/ | Customer support content localization | Inventory only |
| Solution / use case | https://phrase.com/solutions/document-translation/ | Document translation | Inspected |
| Solution / use case | https://phrase.com/solutions/enterprise/ | Enterprise | Inspected |
| Solution / use case | https://phrase.com/solutions/game-localization/ | Game localization | Inventory only |
| Solution / use case | https://phrase.com/solutions/language-accessibility/ | Language accessibility | Inventory only |
| Solution / use case | https://phrase.com/solutions/language-service-providers/ | Language service providers | Inspected |
| Solution / use case | https://phrase.com/solutions/machine-translation/ | Machine translation | Inventory only |
| Solution / use case | https://phrase.com/solutions/marketing-content-and-campaign-localization/ | Marketing content & campaign localization | Inventory only |
| Solution / use case | https://phrase.com/solutions/multilingual-ux/ | Multilingual UX | Inventory only |
| Solution / use case | https://phrase.com/solutions/non-profit/ | Non-profit organizations | Inventory only |
| Solution / use case | https://phrase.com/solutions/pro-translation-services/ | Professional translation services | Inventory only |
| Solution / use case | https://phrase.com/solutions/revenue-growth/ | Revenue growth | Inventory only |
| Solution / use case | https://phrase.com/solutions/risk-and-compliance/ | Risk and compliance | Inventory only |
| Solution / use case | https://phrase.com/solutions/software-localization/ | Software localization | Inventory only |
| Solution / use case | https://phrase.com/solutions/speed-to-market/ | Speed to market | Inventory only |
| Solution / use case | https://phrase.com/solutions/stakeholder-management/ | Stakeholder management | Inventory only |
| Solution / use case | https://phrase.com/solutions/technical-translation/ | Technical translation | Inventory only |
| Solution / use case | https://phrase.com/solutions/translation-quality-assurance/ | Translation quality assurance | Inventory only |
| Solution / use case | https://phrase.com/solutions/website-localization/ | Website localization | Inspected |
| Solution / use case | https://phrase.com/solutions/workflow-automation/ | Workflow automation | Inventory only |


---

## 6. Content types not listed individually above

These are complete in the CSV. They are intentionally treated as content archives rather than
unique page templates:

| Content type | Count | Hub / template | Inspection |
|---|---:|---|---|
| Blog posts | 564 | `/blog/` | Hub sampled; posts not individually analysed |
| Customer stories | 62 | `/customers/` | Hub inspected; Deliveroo story inspected as the template |
| Newsroom | 62 | `/news/` | Inventory only |
| Webinars | 66 | `/resources/webinars/` | Inventory only |
| Reports / guides | 112 | `/resources/` | Hub inspected; individual reports inventory only |
| Events | 17 | `/events/` | Inventory only |
| Careers | 6 | `/careers/` | Inventory only |
| Job posts | 4 | `/careers/` | Inventory only |
| Campaign / ad pages | 18 English | Various | Deliberately not analysed as IA |
| Localized variants | 1,896 | 5 languages | Inventory only |

**Training / help destinations** are external properties and were not inventoried page-by-page:
`developers.phrase.com`, `support.phrase.com`, `training.phrase.academy`, `trust.phrase.com`,
`status.phrase.com`, and the `eu.phrase.com` login.

---

## 7. Inspection status of the 31 inspected pages

Full-page captures: homepage; platform; TMS; CAT editor; Language AI; solutions hub; LSP; enterprise;
translators; pricing; demo; security; why Phrase; about; customers; Deliveroo case study; resources;
integrations; ecosystem.

Hero + DOM + full-page structure captures: Strings; Strings editor; Studio; AI Solutions;
localization managers; developers; website localization; document translation; industry technology;
Figma integration; GitHub integration; contact; blog hub.

Every inspected page is recorded in [`SCREENSHOT_REFERENCE_GALLERY.md`](SCREENSHOT_REFERENCE_GALLERY.md).
The remaining main marketing URLs are classified in the table above; the content archives are in the
CSV.

---

## 8. What the sitemap reveals about the operating model

Phrase’s public site is not a 15-page product brochure. It is a content and acquisition system:

- **22 platform pages** cover a multi-product suite, including products, AI layers, integrations and
  service offerings.
- **28 solution pages** are a search-facing taxonomy across use case, buyer, content type and value.
- **13 role pages** target the people who influence the purchase and the people who use the product.
- **23 integration pages** turn a partner ecosystem into indexable product proof.
- **62 customer stories** and **62 newsroom items** create peer and corporate evidence.
- **564 blog posts**, **66 webinars** and **112 reports** create a resource engine.
- **Six languages** multiply the indexable surface.

The hierarchy is deliberately shallower than the page count suggests: most commercial pages are two
or three clicks from the header, and every page ends in the same conversion band.

---

## 9. Method limits

- The public REST API exposes titles and hierarchy but not the full rendered navigation for every
  locale.
- The 1,896 localized URLs were not read individually; they reuse the English templates.
- The 564 blog posts, 62 case studies, 62 newsroom items, 66 webinars and 112 resources were
  inventoried by URL/title, not read individually. One story and the hub templates were inspected.
- Campaign, ad and launch pages were excluded from IA analysis because they are acquisition
  surfaces, not the navigation tree.
- External properties (developer hub, help center, trust center, academy, status, login) were
  recorded as destinations but not inspected.
