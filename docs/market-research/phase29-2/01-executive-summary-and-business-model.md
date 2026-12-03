# Phase 29.2 — VeritasCAT Dual Business Model and Institutional Commercial Strategy

**Research date:** 2026-12-03 · **Documentation and strategy only** · **No code, no migrations, no deployment** · **No PR merged**

## 1. What this phase changes

Phase 28, 29 and 29.1 all analysed VeritasCAT as though it were a **single product competing in a single
market** — a CAT/TMS platform sold to LSPs and institutional translation departments. That framing is
wrong, and it was wrong because the organizational context was never stated in a research brief.

The correct picture, supplied by the owner:

> **Afghan Notary Public (ANP)** is the institutional foundation. **The Translation Management Unit
> (TMU)** is its operating language-services business: it sells and delivers **human translation
> projects**. **VeritasCAT** is the technology platform TMU built, uses internally, and now offers
> commercially as subscription software. A **professional network** of linguists and specialists
> supports service delivery; it is not a user base.

That is **two businesses plus an integration**, not one product.

**This is not a cosmetic relabelling.** It changes which prior conclusions are load-bearing and which
are answers to the wrong question. The most consequential example is in §4.

## 2. The three offerings, stated plainly

| Offering | What the customer buys | Who operates it | Revenue character |
|---|---|---|---|
| **A — VeritasCAT SaaS** | Subscription access to the platform; the customer runs its own translation operations | Customer, on its own data | Recurring, deferred, capital-intensive to build |
| **B — TMU Managed Language Services** | Completed translation projects delivered by professional people | TMU, through the professional network | Transactional/project, immediate, people-scaled |
| **C — Integrated Enterprise** | Platform subscription **plus** contracted service capacity | Both, under one agreement | Mixed; highest contract value, highest delivery risk |

The brief's acceptance criteria require six facts to be unmistakable. They are:

1. VeritasCAT is **both** internally used **and** externally sold.
2. TMU **sells and delivers human translation services** on a project basis.
3. A customer may buy **software, services, or both**.
4. **ANP** is the institutional foundation.
5. **TMU** operates the language-services business.
6. **VeritasCAT** is the technology platform.

And two distinctions that the entire document set rests on:

7. The **professional network is not the platform user base.** Its members are not "VeritasCAT users";
   subscriptions are not service contracts.
8. **SaaS subscriptions and managed-service contracts have different buyers, buying processes, pricing
   logics, contracting instruments and delivery obligations.**

## 3. Refined business model — recommended definitive statement

> **ANP/TMU operates a dual-revenue language business: it licenses VeritasCAT as subscription software to
> organizations that run their own translation operations, and it delivers managed human translation
> projects to organizations that want the work done rather than the tool. For larger institutions the two
> combine into a single enterprise offering: platform, configuration, and contracted professional
> capacity.**

Three properties make this model coherent rather than merely additive:

- **Shared substrate, different products.** Both lines draw on the same technology and the same
  professional network, but neither is a marketing wrapper for the other. The software is genuinely
  usable without TMU; TMU genuinely delivers without the customer touching the platform.
- **The product is dogfooded under real commercial pressure.** TMU must win managed-service contracts.
  Those contracts impose qualification, revision and evidence requirements on TMU. VeritasCAT's most
  valuable capabilities are therefore the ones TMU itself needs to survive its own tenders — a
  validation path most SaaS vendors do not have. See §4.
- **Sequenced capital.** Managed services generate revenue against people and process now; SaaS defers
  revenue against product investment. Neither has to fund the other entirely.

## 4. The single most important reinterpretation of Phase 29.1

Phase 29.1 studied 16 public procurements and found:

- named linguists/CVs required by 11/16; numeric experience thresholds 11/16; a separate reviser
  qualification standard in 10/16;
- independent revision required by 6/16 (contradicted by 1/16);
- buyers evaluate quality themselves (11/16) and deduct payment (7/16);
- **cryptographic delivery verification: 0/16**;
- turnaround/SLA the most-specified requirement (15/16);
- the sample does **not** establish willingness to pay.

Phase 29.1 read these as evidence about *the software market*, and concluded — correctly, on that
reading — that the product was building the wrong things.

**With the true business model, that reading is wrong, and the same evidence becomes far more useful.**

Those 16 documents are **procurement instruments for buying translation *services*.** They are evidence
about **Business Line B's market** — TMU's market — not about the SaaS market. They tell us:

| Phase 29.1 finding | What it actually means now |
|---|---|
| Buyers demand CVs, degrees, page volumes, reviser standards | **TMU must be able to produce this evidence to win contracts.** This is TMU's bid cost, today. |
| Buyers evaluate quality themselves and deduct payment | TMU is paid on delivered quality, not on process description. Quality capability is revenue-protecting. |
| Turnaround/SLA most specified (15/16) | TMU's operations must meet turnaround commitments. Workflow capability is commercially load-bearing. |
| No buyer asked for cryptographic verification (0/16) | Correct conclusion stands: **do not sell signed attestation as a buyer requirement.** It may still serve internal delivery discipline. |
| No willingness to pay established | Still true — and now it is clear *which* willingness to pay is unknown: both the SaaS subscription price **and** TMU's service pricing. |

**The strategic consequence is the strongest finding in this phase:**

> VeritasCAT's competence and qualification capability is not a speculative SaaS feature. It is the
> instrument TMU needs to answer its own tender qualification stages. Building it is justified by TMU's
> own procurement exposure, and selling it to LSPs is justified because **those LSPs face the identical
> requirements from the identical buyers.**

That is a materially stronger investment case than Phase 29.1 could make, and it comes from the same
evidence — recontextualised, not re-collected. It also explains why Phase 29.1's Priority 1 survives
unchanged while its reasoning improves.

**What does *not* survive:** any implication that tender evidence demonstrates demand for SaaS. It does
not. It demonstrates demand for **delivered translation meeting those requirements**, which is a service
demand. The SaaS demand question remains open and is listed as an owner decision in `13`.

## 5. Brand architecture and the recommended positioning

**Hierarchy (do not collapse these):**

```
Afghan Notary Public (ANP)
  └── institutional foundation, legal and organizational standing
        └── Translation Management Unit (TMU)
              ├── operating language-services business  → Business Line B
              ├── builds and operates VeritasCAT        → Business Line A
              └── coordinates the professional network  → delivery capacity for B
```

**Recommended positioning** (evaluated against the brief's alternative in `07`):

> **VeritasCAT — Translation Technology. Professional Expertise. Complete Solutions.**

with the supporting description:

> "VeritasCAT is an enterprise translation technology and language-services platform developed by the
> Translation Management Unit of Afghan Notary Public. It provides subscription-based CAT and
> translation-management software for translators, agencies, and organizations, while also connecting
> customers with professionally managed human translation projects through TMU's specialist network."

**Verdict: adopt it, with one structural correction.** The line "Translation Technology. Professional
Expertise. Complete Solutions." is the strongest of the candidates tested because each phrase maps to a
distinct offering rather than repeating the others. The correction is that the supporting description
must not let "developed by TMU" imply the software is only for TMU's clients — and must not let the
services clause read as an upsell appended to software. `07` specifies the wording.

## 6. The three commercial priorities

Detailed reasoning in `10` and `14`. In order, with dependencies:

1. **TMU service-delivery operating capability** — inquiry → scoping → quotation → contracting →
   delivery → acceptance. Not implemented in any form (0 hits for inquiry/quotation/contract models).
   **This is Line B's revenue path and it does not exist yet.** Everything else depends on TMU being
   able to quote and deliver.
2. **Competence and qualification records** — justified twice over (§4), and TMU's own tender exposure
   is the forcing function. Carried forward from Phase 29.1 Priority 1, with unchanged scope and
   unchanged guardrail (provider-declared ≠ verified).
3. **SaaS tenancy hardening and entitlements** — the multi-tenant foundation is real and tested, but
   there is no plan, entitlement, metering or billing layer at all. Required before any paid SaaS
   subscription can be sold honestly.

## 7. Two risks this phase surfaces that the brief did not anticipate

**(a) Channel conflict.** VeritasCAT's target SaaS customers are LSPs. TMU competes with those same LSPs
for managed-service contracts from the same institutional buyers. Selling a competitor's operating
system to your rival, while bidding against them, is a genuine strategic tension — not a fatal one, but
it requires an owner decision about disclosure and positioning. `13` §3.

**(b) The network claim is unverified and load-bearing.** "More than 2,000 linguists" is owner-supplied,
and the acceptance criteria require that it not imply every person is active, available, registered,
verified, or engaged. Because it is the single most prominent number in the managed-services pitch, it
carries disproportionate credibility risk. `12` sets out the evidence standard that must be met before
public use.

## 8. What this package is not

- Not a commitment to prices, tiers, revenue, customer counts, or market size. `09` recommends an
  *architecture* and lists what must be validated.
- Not a claim that any future capability exists. `11` classifies every item as implemented, partial, not
  implemented, or requiring discovery — with code evidence.
- Not approval to publish. Every public-facing line is registered in `12` with an evidence class.
- Not a merged change. **The PR stays open and unmerged for owner review.**

## 9. Package contents

| # | File | Contents |
|---|---|---|
| 01 | this file | Executive summary and refined business model |
| 02 | [`02-organizational-architecture.md`](02-organizational-architecture.md) | ANP / TMU / VeritasCAT / network relationship, with the non-interchangeability rules |
| 03 | [`03-saas-business-model.md`](03-saas-business-model.md) | Line A: segments, tiers, tenancy, self-service boundaries |
| 04 | [`04-managed-translation-services-model.md`](04-managed-translation-services-model.md) | Line B: service catalogue, delivery model, the 8-step journey |
| 05 | [`05-integrated-enterprise-offering.md`](05-integrated-enterprise-offering.md) | Line C: bundles, what is current vs future |
| 06 | [`06-customer-segmentation-and-journeys.md`](06-customer-segmentation-and-journeys.md) | Three journeys, compared side by side |
| 07 | [`07-commercial-positioning-and-messaging.md`](07-commercial-positioning-and-messaging.md) | Positioning alternatives tested; recommended copy; claim boundaries |
| 08 | [`08-public-website-information-architecture.md`](08-public-website-information-architecture.md) | Two-CTA architecture, route map, conversion paths |
| 09 | [`09-pricing-and-revenue-model.md`](09-pricing-and-revenue-model.md) | Pricing **architecture**, no prices; validation requirements |
| 10 | [`10-product-and-technical-architecture.md`](10-product-and-technical-architecture.md) | 17-item classification against code; dependencies |
| 11 | [`11-current-versus-future-capability-matrix.md`](11-current-versus-future-capability-matrix.md) | Full matrix with evidence anchors |
| 12 | [`12-evidence-and-public-claims-register.md`](12-evidence-and-public-claims-register.md) | Every public claim, evidence class, permitted wording |
| 13 | [`13-risk-assumptions-and-owner-decisions.md`](13-risk-assumptions-and-owner-decisions.md) | Risks, assumptions, the decisions only the owner can take |
| 14 | [`14-recommendations-and-roadmap.md`](14-recommendations-and-roadmap.md) | Roadmap, phase sequencing, what to build and what not to |
| 15 | [`15-sources-and-limitations.md`](15-sources-and-limitations.md) | Sources, and what this phase cannot establish |

**Preserved, not overwritten:** `docs/market-research/phase29/` and `phase29-1/` remain the record of
what was concluded before the organizational context was known. `15` §4 explains which of their
conclusions this phase changes and which it confirms.
