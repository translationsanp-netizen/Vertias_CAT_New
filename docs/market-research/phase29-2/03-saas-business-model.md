# 03 — SaaS Business Model (Business Line A)

**Research date:** 2026-12-03. **No prices, tiers, revenue or customer counts are asserted in this file.**
Pricing structure is in `09`; validation requirements are listed at the end.

## 1. What Line A sells

Subscription access to VeritasCAT. The customer's own organization, users, projects, terminology,
translation memories, workflows and permissions — on the customer's data, for the customer's work.

**The customer operates the platform. TMU does not translate for them.** This is the definitional
boundary between Line A and Line B, and it must hold on the website, in the contract, and in the
product.

## 2. Target segments

The brief lists six. They are not equally attractive as SaaS customers, and the differences matter for
sequencing rather than for exclusion.

| Segment | Why they buy software | Fit with current platform | Notes |
|---|---|---|---|
| **Individual translators / language professionals** | Replace desktop CAT tooling; add TM and terminology | **High** — the core CAT editor, TM and terminology are the most mature capabilities | Lowest price tolerance; highest volume; self-service essential; support cost per euro is worst. |
| **Translation agencies / LSPs** | Run multiple client projects with workflow, quality and reporting | **High** — projects, workflow, MQM, reporting, client delivery reports exist | **The natural first segment.** Also the segment where channel conflict with TMU is sharpest (`02` Rule 5). |
| **Corporate localization departments** | Internal control of terminology, TM, vendor quality | **Medium** — capability fit good; procurement fit harder (security review, DPA, SSO) | SSO/SCIM and scoped API credentials genuinely help here (`11`). |
| **Government institutions** | Controlled terminology, auditability, internal teams | **Medium** — workflow and evidence fit; but procurement favours *services* in this segment (§4) | See the tender evidence in §4: public buyers usually buy delivered work, not tools. |
| **NGOs and international organizations** | Multilingual output across many languages | **Medium** — capability fit; but same services-first tendency | Likely the strongest **Line C** prospects rather than pure Line A. |
| **Enterprise with internal translation teams** | Governance, workflow, quality at scale | **Medium-high** | Longest sales cycle; requires enterprise support and contracting maturity not yet evidenced. |

**Recommended initial focus: LSPs and individual professionals.** Both are served by capability that
already exists and are reachable without enterprise procurement machinery. Institutional and enterprise
segments are better approached through Line C, where TMU's delivery relationship does the qualifying.

## 3. Subscription model architecture

Six commercial models were proposed for evaluation. Assessed on fit with an early-stage platform:

| Model | Assessment |
|---|---|
| **Individual subscription** | **Recommended.** Simplest to sell, price and support; matches the translator segment; low entitlement complexity. |
| **Professional subscription** | **Recommended.** Same shape as individual with higher limits and more projects; no new billing machinery. |
| **Team subscription** | **Recommended, second wave.** Requires seat management and org administration — partially present (`Organisation` + roles) but no seat counting or plan binding exists. |
| **Business subscription** | **Recommended, second wave.** Adds SSO/API expectations; the platform has genuine strength here (`11`). |
| **Enterprise subscription** | **Recommended as contract, not price list.** Negotiated licensing with custom terms. Do not publish a price for it — publish "contact us". |
| **Usage-based / volume plans** | **Defer.** Requires metering, which does not exist (`10` item 3). Offering usage pricing before metering exists creates billing disputes. |
| **Custom enterprise licensing** | **Recommended, but only with a contract instrument that does not yet exist.** |

**Structural recommendation:** sell on **seats plus capability tier**, not on usage. Usage-based billing
is attractive commercially and premature operationally — there is no metering infrastructure, and
metering must precede pricing, never follow it.

## 4. The segment-specific warning that comes from Phase 29.1

The 16 validated procurements in `phase29-1/` are **translation-service procurements**. Not one buys
software. That is a small sample and it is not a market-wide statement, but it carries a specific,
practical warning for Line A:

> **Public institutions in the reviewed sample buy completed translation work, not translation
> tooling.** Government and international-organization demand, as observed, is overwhelmingly Line B
> demand.

Consequences:

1. Do not build a SaaS go-to-market that treats public procurement as the primary channel. The channel
   observed buys services.
2. Where a public body does buy software, expect a procurement process (security review, DPA, possibly
   a framework) that an early-stage vendor may not yet satisfy.
3. Therefore **government/NGO demand routes through Line B and Line C**, not through self-service
   subscription. This is a sequencing conclusion, not an exclusion.

The one tooling procurement encountered during Phase 29.1 research (a terminology/TMS acquisition by an
international organization) was **excluded from that study as out of scope**, and remains a single
unverified lead. It is not evidence of a software market.

## 5. Self-service boundaries — what a subscriber must and must not get

**Must get, independently:**

- its own organization(s), users, roles and permissions
- its own projects, translation memories, termbases, workflows
- its own quality configuration and reporting
- isolation from every other customer, enforced in SQL and tested

**Must not get, structurally:**

- access to ANP/TMU internal projects or personnel records
- access to any other customer's data, projects or terminology
- the professional network as a directory or hiring pool
- any implication that TMU translation capacity is included in the subscription

**What exists today to enforce this** (verified in code, `11` for detail): an `Organisation` model,
`organisation_id` on tenant-scoped entities, role constraints
(`platform_admin`, `admin`, `pm`, `translator`, `reviewer`, `client`), organisation-scoped query
authorisation in services, and tests including
`test_tenant_and_client_isolation`, `test_cross_tenant_client_cannot_reach_the_signed_evidence`, and
`test_evidence_requires_an_authorized_client_and_respects_tenant_isolation`.

**What does not exist:** plan entitlements, seat counting, subscription records, usage metering,
invoicing, payment, dunning, trial management, self-service signup, and tenant provisioning. Those are
`10` items 2–4 and they are **not implemented**.

**The honest current status of Line A as a commercial product:** the *application* is multi-tenant and
tested; the *business* is not. A customer cannot currently subscribe, pay, or be provisioned
self-service. Selling a paid subscription today would require manual contracting and manual tenancy
setup — which is a legitimate early model ("design partner" accounts), but it is not a SaaS business.

## 6. Channel conflict, stated for the record

VeritasCAT's best SaaS segment (LSPs) overlaps directly with TMU's competitors for managed-service
contracts. Three positions are available and the owner must choose (`13` §3):

1. **Open disclosure** — position TMU as a service provider and VeritasCAT as neutral infrastructure,
   disclose the relationship, and compete on the merits.
2. **Segment separation** — target SaaS at LSPs operating in markets/language pairs where TMU does not
   bid.
3. **Integrated preference** — deliberately sell Line C to institutions and treat LSP SaaS as secondary.

This document does **not** recommend one; it records that the choice is unavoidable and has pricing,
positioning and website consequences.

## 7. What must be validated before Line A pricing is published

No price is recommended in this package. These are the inputs required to set one:

1. **Competitor price research** — actual published prices for comparable CAT/TMS products, current at
   time of pricing. **No competitor product was tested in this research.**
2. **Willingness-to-pay interviews** with translators and LSP owners. **No interviews were conducted.**
3. **Cost-to-serve data** — hosting, support, onboarding per seat per tier. Derived from real operations,
   not estimated here.
4. **Trial-to-paid evidence** — even a small cohort, before committing to a tier ladder.
5. **A decision on the channel-conflict position** (§6), because it changes which segments can be sold
   to and therefore the shape of the ladder.

Until 1–5 exist, any published price would be a guess presented as a strategy. `09` gives the
architecture that a price will eventually slot into.
