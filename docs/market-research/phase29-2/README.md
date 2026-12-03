# Phase 29.2 — VeritasCAT Dual Business Model and Institutional Commercial Strategy

**Research date:** 2026-12-03 · **Documentation and strategy only** · **No code, migrations, deployment or website change** · **No PR merged**

## The correction this phase makes

Phases 28, 29 and 29.1 analysed VeritasCAT as a **single product in a single market**. That was wrong
because the organizational context had never been stated.

**The actual business is two businesses plus an integration:**

| | **Afghan Notary Public (ANP)** | institutional foundation |
|---|---|---|
| | **└ Translation Management Unit (TMU)** | operating language-services business |
| | **&nbsp;&nbsp;&nbsp;├ VeritasCAT** | technology platform — internal **and** sold commercially |
| | **&nbsp;&nbsp;&nbsp;└ Professional Network** | coordinated delivery capacity — **not** platform users |

| Line | What the customer buys | Revenue character |
|---|---|---|
| **A — VeritasCAT SaaS** | Subscription access; the customer runs its own operations | Recurring, deferred, product-funded |
| **B — TMU Managed Services** | Completed translation projects by professional people | Transactional, immediate, people-scaled |
| **C — Integrated Enterprise** | Platform subscription **plus** contracted service capacity | Mixed; highest value, highest delivery risk |

## The most important consequence

Phase 29.1 found that public buyers demand **named qualified linguists, independent revision, and their
own quality evaluation** — and that **0 of 16 requested cryptographic verification**.

Phase 29.1 read that as evidence the platform was building the wrong things.

**With the services business known, the same evidence means something else:** those 16 documents are
*procurement instruments for buying translation services*. They describe **Line B's market**, not the
SaaS market. They are the requirements **TMU must meet to win its own contracts** — and the same
requirements its LSP customers face from the same buyers.

> That makes competence records a **line-of-business necessity**, not a speculative feature. The
> investment case is materially stronger than Phase 29.1 could establish, from evidence that was already
> collected.

## The three priorities

1. **Managed-services commercial front end** — inquiry → scoping → quotation → acceptance.
   **None of it exists** (0 hits for inquiry/quotation/rfq/proposal). Line B can deliver but cannot quote
   or contract in-system. This is the only gap blocking revenue on the line with documented demand.
2. **Person and competence records** — distinct translator/reviser roles, language pairs, domains,
   qualification document references, volume-by-domain with recency, `declared` vs `buyer_confirmed`
   states, tender-ready export. **0 hits** for competence/qualification/reviser; no person model exists.
3. **Entitlements and tenant provisioning** — the isolation engineering is done and tested; plans,
   seats, provisioning and billing are absent. Must precede any published price or signup flow.

**Deferred, with reasons:** signed-attestation enhancements (0/16 asked), MQM productisation (0/16 named
it), audit-history infrastructure, usage-based pricing, marketplace features, enterprise SLA tooling.

## Recommended positioning

> ### VeritasCAT — Translation Technology. Professional Expertise. Complete Solutions.

One phrase per business, no repetition, no unearned claim. Supporting description in `07` §3 — written as
**two parallel sentences**, one per line, so the services business is not grammatically subordinate to
the software.

## Recommended website architecture

**Two equally weighted primary CTAs on every page**, neither relegated to a footer or submenu:

- **Use the VeritasCAT Platform** → capabilities, plans → demo request
- **Get Professional Translation Services** → services, industries → `/services/quote`

The current site is **14 routes and entirely software-only** — no `/services`, no `/pricing`, no
`/industries`, no `/network`. That is now its central defect: a government buyer looking for translation
has no entry point. Route plan in `08` (14 → 24, sequenced).

## Package contents

| # | File | Contents |
|---|---|---|
| 01 | [`01-executive-summary-and-business-model.md`](01-executive-summary-and-business-model.md) | Refined definitive business model, and the reinterpretation of Phase 29.1 |
| 02 | [`02-organizational-architecture.md`](02-organizational-architecture.md) | ANP/TMU/VeritasCAT/network, with **seven non-interchangeability rules** |
| 03 | [`03-saas-business-model.md`](03-saas-business-model.md) | Line A: segments, subscription models, self-service boundaries, channel conflict |
| 04 | [`04-managed-translation-services-model.md`](04-managed-translation-services-model.md) | Line B: 13-service catalogue, the 8-step journey, workflow variability rule |
| 05 | [`05-integrated-enterprise-offering.md`](05-integrated-enterprise-offering.md) | Line C: 9 components classified, one-master-two-schedules instrument |
| 06 | [`06-customer-segmentation-and-journeys.md`](06-customer-segmentation-and-journeys.md) | Three journeys compared; where they must diverge |
| 07 | [`07-commercial-positioning-and-messaging.md`](07-commercial-positioning-and-messaging.md) | Six options tested; recommended copy; prohibited language |
| 08 | [`08-public-website-information-architecture.md`](08-public-website-information-architecture.md) | Two-CTA rule, route map, conversion paths, `/network` content limits |
| 09 | [`09-pricing-and-revenue-model.md`](09-pricing-and-revenue-model.md) | Pricing **architecture**, no prices; validation requirements per line |
| 10 | [`10-product-and-technical-architecture.md`](10-product-and-technical-architecture.md) | 17 items classified against code; dependency graph; 3 priorities |
| 11 | [`11-current-versus-future-capability-matrix.md`](11-current-versus-future-capability-matrix.md) | Capability matrix with code evidence and a **Sellable?** column |
| 12 | [`12-evidence-and-public-claims-register.md`](12-evidence-and-public-claims-register.md) | Every public claim, evidence class, the 2,000+ publication gate |
| 13 | [`13-risk-assumptions-and-owner-decisions.md`](13-risk-assumptions-and-owner-decisions.md) | 10 risks, 7 assumptions, 8 owner decisions |
| 14 | [`14-recommendations-and-roadmap.md`](14-recommendations-and-roadmap.md) | 10 recommendations, 6-stage roadmap, Phase 30 inputs |
| 15 | [`15-sources-and-limitations.md`](15-sources-and-limitations.md) | Sources, code verification log, 8 limitations |

## Acceptance criteria — status

| # | Criterion | Where demonstrated |
|---|---|---|
| 1 | VeritasCAT is both internally used and externally commercialised | `01` §2, `02` §1, `11` |
| 2 | TMU also sells and delivers human translation on a project basis | `04` entire file |
| 3 | Customers can buy software, services, or both | `05`, `06` |
| 4 | ANP provides the institutional foundation | `02` §1 |
| 5 | TMU operates the professional language-services business | `02` §1, `04` |
| 6 | VeritasCAT provides the technology platform | `02` §1, `03` |
| 7 | The network supports delivery but is not equivalent to platform users | `02` Rule 1, `08` §6, `12` §5 |
| 8 | SaaS subscriptions and service contracts have distinct journeys | `06` §1 |
| 9 | The public website communicates both business lines | `08` entire file |
| 10 | Every current capability and public claim is evidence-classified | `11`, `12` |

## What this package does not do

- **No prices, tiers, revenue, customer counts, or market size.** `09` gives architecture only.
- **No claim that any planned capability exists.** `11` classifies 17 platform items: **13 current, 1
  partial, 4 absent**; commercial capability **0 current, 1 partial, 7 absent**.
- **No interviews, buyer conversations, competitor testing, or usability testing.** None claimed.
- **No certification, SLA, or accuracy claim.** `12` §5 lists the prohibitions in full.
- **No merged PR.** Open and unmerged for owner review.

## Owner decisions required before build

See `13` §2–5. The three that gate everything: **D1** which line the business optimises for, **D2** the
channel-conflict position (VeritasCAT sells to the LSPs TMU competes against), and **D3** which entity
contracts what.
