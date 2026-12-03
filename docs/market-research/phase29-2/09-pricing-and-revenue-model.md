# 09 — Pricing and Revenue-Model Recommendations

**Research date:** 2026-12-03.

## 1. Binding constraint on this file

**No prices appear in this document.** Not a figure, not a range, not a "from £X", not a currency amount.

This is not excessive caution. The brief forbids inventing prices, and the evidence forbids it
independently: Phase 29.1 established that **the sample does not establish willingness to pay**, and no
cost-to-serve data exists in this repository. A price written today would be a guess formatted as
strategy, and once published it becomes an anchor that is difficult to raise.

What follows is a **pricing architecture** — the structure a price will eventually occupy, and the
specific validation each slot requires.

## 2. Line A — SaaS revenue architecture

### Recommended structure: seats × capability tier, with negotiated enterprise

| Tier | Buyer | Basis | What varies |
|---|---|---|---|
| **Individual** | Solo translator | 1 seat | Project count or TM/storage limits |
| **Professional** | High-volume solo | 1 seat | Higher limits, advanced quality/reporting |
| **Team** | Small LSP / department | Seats | Shared TM/termbase, roles, org administration |
| **Business** | Larger LSP / corporate | Seats | SSO, API access, higher limits, priority support |
| **Enterprise** | Institution / large enterprise | Negotiated | Custom terms, deployment scope, support arrangements |

**What does not vary by tier:** tenancy isolation. **Every** tier must be fully isolated. Isolation is a
safety property, not a premium feature; tiering it would create a "shared data" product that must never
exist.

**Billing cadence:** annual for Team and above (standard for B2B software); monthly-or-annual for
Individual and Professional. **Rationale:** annual reduces churn management overhead when there is no
dunning system.

**Seat definition must be decided before pricing** (owner decision, `13`): is a "seat" a named user, a
concurrent session, or a role-limited account? Translators, reviewers and clients are different roles
with different usage; a single seat definition will either overcharge reviewers or undercharge
translators.

### What must not be priced yet

- **Usage-based / per-word software charges.** Requires metering, which does not exist. Publishing a
  usage price before metering guarantees disputes about measurement.
- **Published enterprise price.** Enterprise is negotiated until cost-to-serve is known.
- **Any discount structure.** Discounts without a cost model give away margin permanently.

## 3. Line B — managed services revenue architecture

### Recommended structure: per-project quotation on defined bases

| Basis | Appropriate for | Notes |
|---|---|---|
| **Per word (source)** | Standard document translation | Industry-standard unit; requires a word-count method and a definition of what counts |
| **Per page (standard page)** | Where the buyer uses pages | Must define "standard page" explicitly (Phase 29.1 found buyers using 250-word standard pages) |
| **Per project (fixed)** | Well-scoped, bounded work | Best for institutions; requires accurate scoping |
| **Per hour / per day** | Revision, LQA, consulting, specialist review | Rate-per-man-day appears in public procurement (RB Rail, `phase29-1/02`) |
| **Retainer** | Predictable ongoing volume | Commit capacity against a periodic fee; requires capacity certainty |
| **Minimum project charge** | Small jobs | Essential: a 200-word certified translation has the same coordination cost as a 2,000-word one |

### Mandatory price-component architecture

Every quotation should itemise, because each is a genuine cost driver and because the Phase 29.1 evidence
shows buyers scrutinise stages:

1. **Translation** — per word/page.
2. **Independent revision** — separate line. **Not included silently.** Phase 29.1 found 6/16 buyers
   explicitly require a distinct reviser, so it is a purchasable stage; bundling it hides its value and
   invites its removal on price.
3. **Proofreading / editing** — separate where performed as a distinct stage.
4. **Specialist / subject-matter premium** — legal, medical, technical. Justified by the specialist's
   qualification, not by the document being difficult.
5. **Certified / notarial handling** — where lawfully applicable; a separate procedural cost.
6. **Project management** — for multi-language or multi-stage programs.
7. **Rush / out-of-hours** — explicit, never implicit.
8. **Formatting / DTP** — where the deliverable requires layout work.

**Why itemisation matters commercially:** it converts a single negotiable number into a scope the buyer
can adjust. It also protects TMU when a buyer later claims a stage was included.

### The one pricing practice to avoid

**Do not price services to match software subscription values or vice versa.** They are different
economics: software marginal cost approaches zero and scales by seat; services marginal cost is human
time and scales by capacity. A "discount the platform if you buy services" bundle (`05` §4) requires
margins on both lines that are currently unknown.

## 4. Line C — integrated architecture

**Recommended:** subscription for Schedule A + project or retainer fees for Schedule B, under one master
agreement (`05` §4). Three structures to evaluate once cost data exists:

| Structure | Condition for use |
|---|---|
| Separate subscription + project fees | Default; simplest, preserves both lines' economics |
| Subscription + annual service retainer | Institution with predictable volume and staffable capacity |
| Bundled volume commitment | Only with verified capacity and known margins |

**Do not offer a discounted integrated price before both lines' costs are known.**

## 5. What must be validated before any price is published

Listed by line, with the method required. None of these have been done in this research.

### Line A (SaaS)
1. **Competitor price research** — actual published prices for comparable CAT/TMS products. Method:
   review public pricing pages and trial terms. **Not done; no competitor product was tested.**
2. **Willingness-to-pay interviews** with translators and LSP owners. **Not done.**
3. **Cost-to-serve** — hosting, support, onboarding per seat. Method: operational cost accounting.
4. **Seat definition decision** (`13` §5).
5. **Trial/cohort evidence** — even a small design-partner cohort before publishing a ladder.

### Line B (services)
1. **Cost of delivery per language pair and domain** — translator and reviser rates, coordination time,
   QA time. Method: actual network rate data. **Not available in this repository.**
2. **Competitive rate intelligence** — what institutional buyers actually pay. Care is required: Phase
   29.1 found aggregator rate ranges unreliable and explicitly declined to cite them.
3. **Historical project data** — real quotes and outcomes. Does not exist yet if the business is early.
4. **Minimum-charge validation** — what coordination actually costs on a small job.

### Line C
1. Both of the above.
2. **Customer research** on whether institutions prefer one agreement or two.

## 6. The revenue-mix question this phase raises but cannot answer

With two lines, a decision is required about **which line the business is optimising for**. Three coherent
strategies exist, and they imply different investment:

| Strategy | Implication | Evidence posture |
|---|---|---|
| **Services-led** | Revenue from Line B; platform is a delivery advantage and a Line C door-opener | Matches the only demand evidence available (institutions buy services) |
| **Software-led** | Platform is the product; services are a credibility asset | Does not match current evidence, but the evidence is small and services-skewed |
| **Balanced** | Both built in parallel | Requires investment in both before either is proven |

**This document does not pick one.** It is the single most consequential commercial decision in the
package and it belongs to the owner (`13` §2). What can be said: **the evidence available favours
services-led sequencing**, because Line B's demand is documented and Line A's is not — while noting that
the documented demand is for *delivered translation*, which is exactly what Line B sells.

## 7. Financial-model inputs that do not exist

Recorded so no reader assumes they do: no revenue history, no customer count, no churn, no cost of
delivery, no margin, no CAC, no LTV, no market-size estimate. **Any figure in these categories would be
invented.** The prohibition list applies in full.
