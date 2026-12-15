# 08 — Public Website Information Architecture

**Research date:** 2026-12-03. **No website code was changed.** This file revises the Phase 26/27 plan
(`docs/market-research/06-public-website-information-architecture.md`) to serve two business lines.

## 1. Verdict on the current site

The live Phase 26 site has **14 routes**: `/home`, `/platform`, `/features/{cat-editor, translation-memory,
quality, workflow}`, `/solutions/{lsp, enterprise}`, `/integrations`, `/security`, `/about`, `/contact`,
`/legal/{privacy, terms}`.

**It is a single-business site.** Every route assumes the visitor wants software:
`/platform`, `/features/*`, `/solutions/*`, `/integrations`, `/security`. There is **no `/services`, no
`/industries`, no `/network`, no `/pricing`**, and `/contact` is a single undifferentiated terminus.

**This is now the site's central defect**, and it is more serious than any of the individually-listed
issues Phase 26/27 raised. A government buyer looking for translation has no entry point and no signal
that the organization delivers services at all.

## 2. The two-CTA rule

> **Every page must present two equally weighted primary actions. Neither may appear only in the footer,
> only in a submenu, or as a secondary text link.**

**CTA 1 — "Use the VeritasCAT Platform"**
→ capabilities, plans, enterprise licensing. Terminus: `/pricing` → demo request.

**CTA 2 — "Get Professional Translation Services"**
→ services, industries, credentials, quotation. Terminus: `/services/quote`.

**CTA 3 (secondary, integrated) — "Discuss an Enterprise Solution"**
→ `/enterprise`, relationship-led (`05` §6), not a product page.

**Placement:** both primary CTAs in the header (visible at all widths), both in a hero block on `/home`,
both repeated at the end of every content page. The integrated route sits in navigation and on `/home`,
not as a co-equal header button — it applies to a minority of visitors and must not dilute the two.

## 3. Recommended navigation

| Primary nav item | Type | Notes |
|---|---|---|
| **Platform** | Dropdown | Overview, CAT editor, translation memory, quality, workflow |
| **Features** | *Folded into Platform* | Phase 26/27 kept them separate; with two business lines, navigation slots are scarce. Keep the `/features/*` URLs, surface them under Platform. |
| **Solutions** | Dropdown | LSPs, enterprise localization, corporate teams |
| **Pricing** | Link | **New. Essential** — the software line needs a price architecture (`09`) |
| **Translation Services** | Dropdown | **New. Essential** — services overview, revision & QA, legal/notarial, technical, certified, industries |
| **Industries** | Dropdown or child of Services | Legal, government, technical, medical, corporate |
| **Professional Network** | Link | **New.** Strictly limited content (`02` Rule 1) |
| **Enterprise Solutions** | Link | Integrated offering, relationship-led |
| **About ANP / TMU** | Dropdown | Who we are, the institutional foundation, the unit, the platform's origin |
| **Contact** | Link | Routes to the two funnels, not one generic form |
| **Sign In** | Utility | Authenticated portal entry — separate from public site |

**Slots used: 9 primary + Sign In.** The brief's proposed list had 11; `Features` is folded into
`Platform` to keep the bar legible and because two business lines need the room.

**Why "Pricing" must be a top-level item:** a software buyer hunting for price in a submenu assumes
there is no transparent pricing and often leaves. Publishing an *architecture* (`09`) with "contact us
for enterprise" is honest and satisfies the intent.

**Why "Professional Network" is top-level but minimal:** it answers the institutional buyer's implicit
question ("who will actually do this?") without becoming a directory. Content limits in §6.

## 4. Route map

### Keep (with revision)

| Route | Action |
|---|---|
| `/home` | **Rebuild as a two-business page.** Hero must state both offerings and both CTAs. |
| `/platform` | Keep. Becomes platform overview. |
| `/features/*` (4) | Keep URLs. Re-parent under Platform in nav. Remove any implication that quality features are services. |
| `/solutions/lsp` | Keep. Primary software segment. |
| `/solutions/enterprise` | Keep as software-for-enterprise; do **not** conflate with `/enterprise` (integrated). Rename label to "Corporate teams" to avoid collision. |
| `/integrations` | Keep. Honest protocols-not-connectors framing. |
| `/security` | Keep. Must include the "what we do not claim" section. |
| `/about` | **Expand** to `/about` (overview), `/about/anp` (institution), `/about/tmu` (operating unit), `/about/veritascat` (platform origin). |
| `/contact` | Keep as a router: two paths, not one form. |
| `/legal/*` | Keep as unpublished placeholders. |

### Add

| Route | Purpose | Content owner |
|---|---|---|
| `/pricing` | Subscription architecture, plan comparison, enterprise contact | Line A (`09`) |
| `/services` | Managed translation services overview, catalogue, process | Line B (`04`) |
| `/services/revision-and-qa` | Independent revision, editing, proofreading, LQA | Line B — **the most evidence-backed service page** (`01` §4) |
| `/services/legal-and-notarial` | Legal/notarial and certified translation, with jurisdiction caveat | Line B (`04` §2) |
| `/services/technical` | Technical and procurement documentation | Line B |
| `/services/localization` | Software/web localization | Line B |
| `/services/quote` | **Quotation request** — the Line B conversion point | Line B |
| `/industries` | Index: legal, government, technical, medical, corporate | Shared |
| `/network` | Professional network, qualitative only (§6) | TMU |
| `/enterprise` | Integrated offering, relationship-led | Line C (`05`) |
| `/trust` | Consolidated credibility: process, quality approach, honest limits | Shared |

**Route count: 14 → 24.** That is a large expansion. **Recommended sequencing:** ship `/services`,
`/services/quote`, `/pricing`, `/industries` and the `/home` rebuild first (the minimum viable
two-business site); then `/network`, `/enterprise`, `/trust` and the remaining service detail pages.

## 5. Conversion paths

**Path A — software:**
`/home` → Platform or Pricing → plan/feature comparison → **demo request** → sales conversation.
*Do not add "Buy now" or "Start free trial"* until entitlements and provisioning exist (`10` items 2–4).
A demo request is the honest terminus today.

**Path B — services:**
`/home` → Translation Services → service or industry page → **`/services/quote`** → TMU scoping →
quotation (offline) → contract.
*The quote form must not go live until a monitored channel exists* — the Phase 26/27 constraint, unchanged
by this phase. Until then `/services/quote` should present contact details and expectations, not a form.

**Path C — integrated:**
`/home` or `/enterprise` → **"Discuss an enterprise solution"** → conversation.
No form, no package, no price. This path is deliberately low-friction-to-nowhere: it exists to qualify, not
to transact.

**Cross-path rule:** a visitor on a services page who actually wants software must have a visible route
to `/pricing`, and vice versa. Cross-links at page foot, never as competing hero CTAs.

## 6. The `/network` page — strict content limits

This page is the highest-risk page on the site. It must convey capability without implying a marketplace
or a verified roster.

**Permitted:**
- A qualitative description of the professional network: translators, revisers, proofreaders, QA
  professionals and subject-matter specialists coordinated by TMU.
- How TMU matches specialists to projects (process description).
- That TMU selects and coordinates; the customer contracts TMU, not individuals.
- Language-family and domain *categories*, only if TMU can substantiate coverage.

**Prohibited:**
- Any individual profile, photo, name, rating, or availability indicator.
- Any browsing, filtering or "find a translator" interaction.
- Any implication that members are VeritasCAT users or can be contacted directly.
- The 2,000+ figure, until `12` §4 conditions are met.
- Any "verified", "vetted", "certified" descriptor applied to network members as a class.

**Design note:** the page should read as a **delivery-capability page**, not a roster page. Its job is to
remove the institutional buyer's doubt about who does the work, not to display the workforce.

## 7. Separation from authenticated portals

The public site must remain entirely separate from the translator, reviewer, project-manager,
administrator and client portals. Concretely:

- "Sign In" is a single utility link to the existing authentication entry, not a mega-menu of roles.
- **No public registration.** No self-service account creation until provisioning and entitlements exist.
- No public page may reference internal project data, internal users, or ANP/TMU personnel records.
- The client portal is not the services quotation process; the two must not share a funnel.

## 8. What this architecture must never look like

| Failure mode | Test |
|---|---|
| A freelance marketplace | Can a visitor browse and select an individual? **Must be no.** |
| An agency with a software side project | Does `/pricing` exist and is it navigable from the header? **Must be yes.** |
| A software company that also does services | Does `/services` have equal navigation weight to `/platform`? **Must be yes.** |
| A single-funnel lead-gen site | Are there two distinct termini with different artefacts? **Must be yes.** |

## 9. Revision of Phase 26/27 conclusions

| Phase 26/27 position | Status now |
|---|---|
| `/features/translation-memory` demote to a section | **Retain the demotion.** Unchanged and still correct. |
| `/solutions/enterprise` → `/solutions/institutional` | **Superseded.** The word "institutional" now collides with the services business. Use "Corporate teams" for the software segment, keep `/enterprise` for Line C. |
| `/contact` as single conversion terminus | **Superseded.** Two termini required. |
| No form until a monitored channel exists | **Confirmed and extended** to `/services/quote`. |
| `/security` as trust backbone with "what we do not claim" | **Confirmed.** Extend the same discipline to `/trust` and `/network`. |
| Positioning built on "evidence" | **Superseded** (`07` §7). |
