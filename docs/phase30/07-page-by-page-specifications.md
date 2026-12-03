# 07 — Page-by-Page Design Specifications

**Date:** 2026-12-03. Each entry: purpose · content · layout · motion · mobile · accessibility · claim
constraints. Shared specifications (type, tokens, motion primitives, breakpoints) live in `04`, `08`, `12`
and are not repeated.

**Launch status** refers to `05` §6.

---

## Group A — Platform (SaaS line)

### A1. `/platform` — Platform overview
- **Purpose:** the SaaS front door. Answer "what is this, what does it run on, what will it cost, how do I
  evaluate it."
- **Content:** h1 "A translation platform your organisation controls"; lede; the four pillars (production /
  control / governance / connectivity) as full sections rather than a grid; a capability table; link to
  `/pricing`; primary CTA → `/request-demo`.
- **Layout:** hero (white, no product frame) → pillar sections alternating split/left-anchored → capability
  table → CTA. **Deliberately calmer than the homepage**: a visitor here is already interested.
- **Motion:** standard reveals; one pillar section may use an annotated product frame.
- **Mobile:** pillars stack; capability table becomes definition lists (a 6-column table cannot scroll
  gracefully on mobile).
- **A11y:** table has `<th scope>`; alternating sections do not reorder DOM.
- **Claims:** "25 file formats" (verified AST), "5 report kinds / 3 formats" (verified), "SSO and SCIM"
  (verified, configured). **No** "multi-tenant SaaS platform" as a *commercial* claim — isolation is
  implemented, self-service subscription is not (`phase29-2/10`).
- **Launch:** yes.

### A2–A5. `/platform/editor`, `/platform/translation-memory`, `/platform/quality`, `/platform/workflow`
- **Purpose:** one page per capability cluster; these are the pages a technical evaluator reads.
- **Structure (each):** capability h1 → what it does → annotated product surface → the specific mechanisms
  (e.g. for quality: categories, thresholds, adjudication) → limits → CTA.
- **The "limits" section is mandatory on every one.** Example for quality: "Quality evaluation scores
  category-by-category; it does not replace a buyer's own acceptance testing."
- **Claims:** everything here is verifiable in code; the discipline is to state what it *is* and not what a
  buyer *requires*. Phase 29.1: 0/16 buyers named MQM — so quality is presented as **capability**, never as
  a procurement requirement.
- **Launch:** yes. `/platform/quality` is the strongest page on the SaaS side because it describes the one
  area where VeritasCAT's implementation depth exceeds what the market asks for.

### A6. `/platform/reporting` (new)
- **Content:** the 5 report kinds (`executive`, `project`, `quality`, `operational`, `client_delivery`) and
  3 formats (JSON, CSV, PDF); a report-structure diagram; the client-delivery report as the artefact a buyer
  receives.
- **Why justified:** Phase 29.1 found buyer acceptance is document-shaped. This page is where "reporting"
  becomes "the deliverable your client accepts."
- **Launch:** yes.

### A7. `/platform/integrations`
- **Content:** **protocols, not a connector wall.** API platform (Phase 25), signed webhook delivery,
  scoped credentials, SSO/SCIM.
- **Hard rule:** no logo grid of tools we do not integrate with. Phase 28 already established this and
  Phase 30 confirms it — a fake integration wall is the most common dishonesty on competitor sites
  (`03` §2, Smartcat's 18-logo grid).
- **Launch:** yes.

### A8. `/platform/security`
- **Content:** tenant isolation (real, tested), role scoping, separated duties, signed webhook delivery;
  then the **"what we do not claim"** panel — no ISO 27001, no SOC 2, no uptime SLA.
- **This page must carry the same disclaimer as homepage §12 (`06` §12).** It is the highest-risk page for an
  accidental certification implication.
- **Launch:** yes.

---

## Group B — Services (managed line)

**Shared constraints for all Group B pages:**
- **No product screenshots.** Process diagrams only (`09` §6).
- **No counts, no "verified", no "certified"** except with the legal qualifier.
- Every page ends with → `/request-quote`.
- Every page states **what determines the review stages** (scope, pair, service type).

### B1. `/services`
- **Purpose:** the managed-services front door, and the equal-weight counterweight to `/platform`.
- **Content:** h1 "Translation delivered, not managed"; the service catalogue (13 services grouped into 5
  links, `05` §3); the 4-beat process; CTA.
- **Layout:** hero without product frame → service catalogue as a **definition list**, not a card grid →
  process → CTA. The definition list is deliberate: 13 cards would be the "repetitive card grid" the brief
  forbids.
- **Launch:** yes.

### B2. `/services/translation`
Human translation; language-pair coverage caveat ("confirmed at quotation"); subject matter; what the
quotation states. **Launch:** yes.

### B3. `/services/legal-and-official`
- **The highest-risk page in the package.**
- Content: legal, notarial and certified/official translation; the process; jurisdiction limits.
- **Mandatory qualifier, verbatim, on every relevant mention:** *"Certified and official translation is
  available where legally authorised and applicable."*
- **Must state:** availability depends on jurisdiction and on the individual translator's status; it is not
  universally available. Owner decision **D5** (`14` §8 — launch-ready route list) governs whether this page launches at all.
- **Launch:** **conditional on D5.**

### B4. `/services/technical-and-medical`
Technical, engineering, procurement, safety; medical and regulatory subject matter. **Caveat:** specialist
availability varies by pair and domain; qualification claims are about individuals, not the organization.
**Launch:** yes, with caveats.

### B5. `/services/revision-and-qa`
- **The most evidence-backed service page in the package.** Phase 29.1: independent revision demanded by
  6/16 reviewed procurements; buyers evaluate quality themselves in 11/16.
- Content: independent revision (a different qualified person), editing, proofreading, LQA with named
  categories.
- **Do not overclaim universality:** one reviewed tender explicitly required one person to perform all
  stages. The page describes the **service offered**, not a market norm.
- **Launch:** yes.

### B6. `/services/interpretation-and-transcription`
**Conditionally required.** Omit unless TMU can genuinely resource it (`14` §8 **D10**). A page promising
capacity the network cannot supply is the fastest route to a failed first engagement.
- **Launch:** **only if capacity confirmed.** Otherwise the service is absent from the site and from the
  catalogue — not listed as "coming soon."

### B7. `/services/process`
- **Purpose:** the 8-step managed journey (`phase29-2/04` §4) compressed to a readable narrative.
- Content: enquiry → scoping → capacity check → quotation → agreement → delivery → acceptance → closure.
  States explicitly that **not every request is accepted** and **review stages vary by project**.
- **Launch:** yes. This page is what makes the services claim credible, because it shows the business knows
  what it cannot promise.

---

## Group C — Commercial

### C1. `/pricing`
- **Content:** the subscription **architecture** (`phase29-2/09` §2): Individual / Professional / Team /
  Business / Enterprise, described by *what varies* (seats, limits, SSO/API, support), with **no figures**.
  Enterprise = "contact us."
- **Required honesty element:** a short panel stating that published prices are not yet available and that
  licensing is discussed directly. This is unusual and it is the correct posture — the alternative is a
  "from $X" that nobody has agreed.
- **Must not:** show a billing toggle (monthly/annual), a currency selector, or a "start free trial"
  button. All three imply mechanisms that do not exist (`phase29-2/03` §5).
- **Layout:** comparison table with ≤4 columns at `lg`; at mobile becomes four stacked plan blocks.
- **Launch:** yes, in this form.

### C2. `/request-demo` (staged)
- **Staged version:** contact details + a short "what would you like to see" note, with a clearly stated
  response expectation **only if operationally true**.
- **Not launchable as a form** until a monitored channel exists. Interim: contact information and
  expectations, no submission.
- **Do not build:** a scheduling widget (introduces a third-party service, prohibited without owner
  approval).

### C3. `/request-quote` (staged)
- **Purpose:** the Line B conversion point.
- **Form fields (when permitted):** organization, contact, source→target languages, service type, word/page
  volume or file upload, deadline, subject matter, notes.
- **Critical:** the form **must not** promise a price or a turnaround. It collects scope for a human to
  quote.
- **Not launchable** until a monitored intake exists. A quotation form feeding an unmonitored inbox is worse
  than no form.
- **No file upload until storage, malware scanning and retention are decided** — an owner decision (`14` §8 **D11**).

---

## Group D — Enterprise and institutional

### D1. `/enterprise`
Integrated offering. Relationship-led; "discuss an arrangement"; platform scope + service scope; **no
package, no tier, no SLA** (`phase29-2/05` §3). **Launch:** yes.

### D2. `/industries`
Six sectors (`06` §10) as text-led tiles, each linking to relevant service/platform pages.
**Constraint:** no sector-specific performance claims, no named clients. **Launch:** yes.

### D3. `/about`
Two-column institutional story: what VeritasCAT is (platform), what TMU is (operating unit), what ANP is
(foundation). **No founding-year claim, no team-size claim, no mission-statement padding.**
**Launch:** yes.

### D4. `/professional-network`
Strictly limited (`phase29-2/12` §4): qualitative description of coordinated capacity, how TMU matches
specialists, and that the customer contracts TMU. **No number, no profiles, no browsing.**
**Launch:** yes, in qualitative form only.

### D5. `/contact`
A **router**, not a form: three blocks — evaluating the platform / need translation / enterprise
arrangement — each with its own destination. **Launch:** yes.

### D6. `/legal/privacy`, `/legal/terms`
Remain unpublished placeholders until legal review. **Do not invent legal text.** A privacy notice is
required before any SaaS subscriber's data is hosted (`14` §8 **D12**).

---

## Group E — Retained solution pages

`/solutions/lsp` and `/solutions/enterprise` become **sections within `/platform`**, with host-level 301
redirects (`05` §7). Their current content is retained as sections; nothing is lost.

---

## Cross-page patterns

| Pattern | Rule |
|---|---|
| **Page hero** | ≤ 480px tall on interior pages (only `/home` gets the full hero). h1, 1–2 line lede, optional single CTA. |
| **Breadcrumbs** | Platform and Services pages only; not on `/home`. |
| **CTA placement** | Every page ends with the dual-CTA block or a single context-appropriate CTA plus a cross-link to the other line. |
| **Cross-linking** | Every platform page links to `/services`; every services page links to `/platform`. **This is how the dual model stays legible without repeating it.** |
| **Section count** | Max 8 sections per interior page above the footer. |
| **Dark bands** | Max 1 per interior page (2 on `/home`). |

## Page count and effort

| Group | Pages | New | Rewrite | Retain |
|---|---|---|---|---|
| A — Platform | 8 | 1 (`/platform/reporting`) | 7 | 0 |
| B — Services | 7 | 7 | 0 | 0 |
| C — Commercial | 3 | 3 | 0 | 0 |
| D — Enterprise & institutional | 5 | 3 (`/enterprise`, `/industries`, `/professional-network`) | 2 (`/about`, `/contact`) | 0 |
| `/home` (specified in `06`, not repeated here) | 1 | 0 | 1 | 0 |
| E — Retired (not counted in 24) | 2 | — | — | 301 into `/platform`; content survives as sections |
| **Total marketing** | **24** | **14** | **10** | **0** |
| Legal (uncounted) | 2 | 0 | 0 | 2 placeholders retained |

**Arithmetic:** per `05` §2, **14 new + 10 rewritten = 24**. Rewritten are `/home`, `/platform`, the four
`/features/*` renamed to `/platform/*`, `/integrations`, `/security`, `/about`, `/contact`. No route is simply
retained unchanged — every one of the 14 existing routes either changes purpose or is redirected.
`/solutions/lsp` and `/solutions/enterprise` are **not** part of the 24 — they 301 into `/platform`.
`/legal/privacy` and `/legal/terms` are counted separately as placeholders.

**Honest note:** 14 new routes is a large content requirement, and content is the binding constraint, not
design. `16` sequences this so that no route ships before its copy is approved (`16` §7, risk table).
