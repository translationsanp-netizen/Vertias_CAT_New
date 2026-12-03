# 05 — Information Architecture and Sitemap

**Date:** 2026-12-03. **No route is created by this phase.**

## 1. The IA principle

> **Two front doors, one institutional house.**

Every visitor arrives wanting one of two things: *software to run their own translation* or *translation
work done for them*. The website must let them answer that question in under five seconds, then never make
them wonder again.

A third, smaller audience wants both. They should find that route without it competing for attention with
the first two.

**Current state (verified):** 14 routes, all software. A buyer looking for translation services has **no
entry point at all**. This is not a design flaw; it is a missing business.

## 2. Recommended sitemap

**24 routes.** Grouped by offering. Routes marked ✚ are new; ♻ indicates an existing route that changes
purpose or is split; ✔ is existing and materially unchanged.

### Tier 1 — Entry

| # | Route | State | Purpose |
|---|---|---|---|
| 1 | `/home` | ♻ **rebuild** | Two offerings, two CTAs. Strongest page on the site. |
| 2 | `/services` | ✚ | Managed translation services front door |
| 3 | `/platform` | ♻ | Platform front door for SaaS buyers |
| 4 | `/enterprise` | ✚ | Integrated offering — relationship-led |

### Tier 2 — Platform (SaaS line)

| # | Route | State | Purpose |
|---|---|---|---|
| 5 | `/platform/editor` | ♻ (from `/features/cat-editor`) | CAT editor + interactive demo |
| 6 | `/platform/translation-memory` | ♻ (from `/features/translation-memory`) | TM + terminology |
| 7 | `/platform/quality` | ♻ (from `/features/quality`) | MQM, QA gates, evidence |
| 8 | `/platform/workflow` | ♻ (from `/features/workflow`) | Workflow, automation, SLA |
| 9 | `/platform/reporting` | ✚ | Reporting and analytics |
| 10 | `/platform/integrations` | ♻ (from `/integrations`) | API and integrations, honestly framed |
| 11 | `/platform/security` | ♻ (from `/security`) | Security and governance, with "what we do not claim" |

### Tier 3 — Services (managed line)

| # | Route | State | Purpose |
|---|---|---|---|
| 12 | `/services/translation` | ✚ | Human translation |
| 13 | `/services/legal-and-official` | ✚ | Legal/notarial/certified — **qualifier mandatory** |
| 14 | `/services/technical-and-medical` | ✚ | Regulated/technical subject matter |
| 15 | `/services/revision-and-qa` | ✚ | Revision, proofreading, LQA — **strongest evidence base** |
| 16 | `/services/interpretation-and-transcription` | ✚ **conditional** | Only if capacity is confirmed (`14` §8 D10) |
| 17 | `/services/process` | ✚ | How a managed project runs, end to end |
| 18 | `/industries` | ✚ | Industry index + sector routing |

### Tier 4 — Commercial

| # | Route | State | Purpose |
|---|---|---|---|
| 19 | `/pricing` | ✚ | Subscription architecture. **No prices.** |
| 20 | `/request-quote` | ✚ **staged** | Quotation request — form gated (`10` §3) |
| 21 | `/request-demo` | ✚ **staged** | Platform demo request |

### Tier 5 — Institutional

| # | Route | State | Purpose |
|---|---|---|---|
| 22 | `/about` | ♻ **expand** | VeritasCAT + TMU + ANP in one institutional story |
| 23 | `/professional-network` | ✚ | Network as delivery capacity — **strictly limited** (`06` §7) |
| 24 | `/contact` | ♻ **rebuild** | Router to the three journeys, not one form |

### Retained without a slot above
`/legal/privacy`, `/legal/terms` — still unpublished placeholders. Counted separately; they are not
marketing pages.

**Route count: 24 marketing routes + 2 legal placeholders = 26 total**, up from 14. Every addition earns its
place by serving a distinct buyer question; none exists to inflate the count.

## 3. Why this shape, and what was rejected

### Rejected: one page per service (13 services = 13 routes)
The brief lists 13 service types. Shipping 13 pages would create thin, near-duplicate content and a nav
that cannot hold it. **Grouped into 5 service routes** by buyer intent, with the catalogue listed on
`/services`:

| Service | Where it lives |
|---|---|
| Human translation | `/services/translation` |
| Certified / official | `/services/legal-and-official` (qualified) |
| Legal and notarial | `/services/legal-and-official` |
| Technical | `/services/technical-and-medical` |
| Medical | `/services/technical-and-medical` |
| Localization | `/services/translation` (section) |
| Editing and proofreading | `/services/revision-and-qa` |
| Independent revision | `/services/revision-and-qa` |
| Linguistic QA | `/services/revision-and-qa` |
| Transcription | `/services/interpretation-and-transcription` **conditional** |
| Interpretation | `/services/interpretation-and-transcription` **conditional** |
| SME translation | `/services/technical-and-medical` |
| Large multilingual programs | `/services/process` + `/enterprise` |

**Rationale:** a government buyer looking for certified legal translation and a software team looking for
localization are different people; but "technical" and "medical" are the same *procurement conversation*
(regulated subject matter, specialist qualification). Grouping follows the buying conversation, not the
service list.

### Rejected: `/solutions/lsp` and `/solutions/enterprise` as separate top-level sections
The existing two solution pages become **audience pages reached from `/platform`**, not their own nav
section. Evidence from `03`: every competitor studied puts segment routing inside a mega-menu column or a
tab set, not as a top-level heading. Keeping them as a top-level "Solutions" section would spend a scarce
nav slot on a weaker signal than `/services`.

**These URLs should be retained as redirects** to `/platform` (with the LSP/enterprise content folded in as
sections), so no external link 404s and the 71 UI tests need only URL updates, not behavioural changes.

### Rejected: a `/customers` or `/case-studies` route
No verified customers or case studies exist. A route that must be empty should not exist (`12` §5).

### Rejected: a `/blog` or `/resources` route
No content pipeline, no author, no publishing process. A blog with three posts is worse than no blog.

## 4. Navigation architecture

### Primary header (9 slots + utility)

| Slot | Type | Why |
|---|---|---|
| **Platform** | Mega (3 cols) | Col 1: overview, editor, TM/terminology. Col 2: quality, workflow. Col 3: reporting, integrations, security. Max 8 links. |
| **Services** | Mega (3 cols) | Col 1: overview, translation, revision & QA. Col 2: legal & official, technical & medical, interpretation (conditional). Col 3: process, industries. |
| **Industries** | Link | `/industries`; industries also appear as a Services column |
| **Pricing** | Link | **New.** A SaaS buyer hunting price in a submenu assumes none exists |
| **Enterprise** | Link | `/enterprise` |
| **About** | Dropdown | About VeritasCAT, About TMU, ANP, Professional network |
| **Contact** | Link | Journeys router |
| **Sign in** | Ghost utility | External to public site; must not initialize session |
| **Get translation services** | **Secondary CTA** | → `/request-quote` |
| **Use the platform** | **Primary CTA** | → `/request-demo` |

**Two CTAs in the header, side by side, always.** This is the single most important structural change on
the site. At ≤1024px the primary CTA remains visible and the secondary moves into the sheet — but both are
always reachable without opening a menu on desktop.

### Footer (4 columns + institutional band)

| Column | Contents |
|---|---|
| **Platform** | Overview, Editor, Quality, Workflow, Reporting, Integrations, Security |
| **Services** | Overview, Translation, Legal & official, Technical & medical, Revision & QA, Process |
| **Company** | About VeritasCAT, About TMU, ANP, Professional network, Contact |
| **Commercial** | Pricing, Request a demo, Request a quote, Industries |

**Institutional band** beneath: "VeritasCAT is developed by the Translation Management Unit of Afghan
Notary Public." + legal placeholders + copyright. **No certification badges, no partner logos, no awards.**

## 5. Mega-menu rules (hard caps)

1. **≤ 8 links per column, ≤ 24 per panel.** Justified by `03` §6: Lionbridge's ~35-link panel is the
   counter-example.
2. **≤ 3 columns.**
3. One optional promo slot per panel; **text or diagram only, no photography of people.**
4. Every column has a heading; every panel has a footer link to the section's index page.
5. Keyboard: Tab into panel, arrow keys within column, Escape closes, focus returns to trigger.
6. Touch: tap opens on first tap, navigates on second tap (no hover dependence).

## 6. Route-level content responsibility

| Route group | Evidence status | Can it launch now? |
|---|---|---|
| Platform (5–11) | Capabilities verified in code | **Yes** |
| Pricing (19) | Architecture only, no prices | **Yes**, with "no published prices yet" honesty |
| Services (12–17) | Delivery is owner-supplied, unverified | **Yes**, with qualified copy and no counts |
| Industries (18) | Generic sector framing | **Yes**, if it makes no sector-specific promises |
| `/request-quote` (20) | No intake system exists | **No** until a monitored channel exists (`10` §3) |
| `/request-demo` (21) | No scheduling system exists | **Staged**: contact-details version only |
| Professional network (23) | 2,000+ unverified | **Qualitative only** — no number (`06` §7) |
| Enterprise (4) | Line C not productised | **Yes**, as "discuss an arrangement" |

## 7. Redirect map (preserves existing links and tests)

| From | To | Status |
|---|---|---|
| `/features/cat-editor` | `/platform/editor` | 301 |
| `/features/translation-memory` | `/platform/translation-memory` | 301 |
| `/features/quality` | `/platform/quality` | 301 |
| `/features/workflow` | `/platform/workflow` | 301 |
| `/integrations` | `/platform/integrations` | 301 |
| `/security` | `/platform/security` | 301 |
| `/solutions/lsp` | `/platform` (section anchor) | 301 |
| `/solutions/enterprise` | `/platform` (section anchor) | 301 |

**Implementation note:** these are host-level redirects, not client redirects. A client-side redirect on a
prerendered site announces the move to nobody. This is a hosting change and is therefore **out of scope
for this phase** — it belongs to the Stage 2 implementation PR with owner approval.

## 8. What must not change

- `/` continues to normalise to `/dashboard` (`router.tsx`) — **untouched**.
- `/login` and `/login/*` continue to render `LoginPage` — **untouched**.
- SSO callback routes — **untouched**.
- Public paths outside `PUBLIC_NAMESPACES` still hand off to the authenticated app.
- The public 404 stays branded and stays `noindex`.

**Adding `/services`, `/pricing`, `/industries`, `/enterprise`, `/professional-network`, `/request-quote`,
`/request-demo` requires extending `PUBLIC_NAMESPACES`** — a one-line change per namespace, but it changes
which URLs the app hands to the public site. That change must be reviewed deliberately, not bundled into a
visual refresh (`14` §9, risk table).
