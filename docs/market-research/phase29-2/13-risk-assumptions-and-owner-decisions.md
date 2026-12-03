# 13 — Risk, Assumptions and Owner Decisions

**Research date:** 2026-12-03.

## 1. Risks introduced by the dual business model

| # | Risk | Severity | Why it matters | Mitigation |
|---|---|---|---|---|
| R1 | **Channel conflict** — selling software to the LSPs TMU competes against | **High** | Discovery of the conflict after a sale damages trust; silence is not a strategy | Owner position required (§3). Disclosure commitment in enterprise agreements. |
| R2 | **Brand confusion** — visitors cannot tell whether the business is software or an agency | **High** | `08` §1: the current site is software-only; adding services without a two-CTA discipline produces a muddle | Enforce the two-CTA rule; equal navigation weight; separate pricing and quotation paths |
| R3 | **The network claim outruns the evidence** | **High** | "2,000+" is the most prominent number in the services pitch and is unverified; a customer asking for the list is a credibility event | `12` §4 publication gate; interim wording without a number |
| R4 | **Selling a subscription that cannot be provisioned** | **High** | No plans, entitlements or provisioning exist; a "Buy now" would be a broken promise | Do not publish a signup flow (`08` §5); manual design-partner agreements only |
| R5 | **Service promises exceeding capacity** | **Medium-high** | Committing to a pair/domain/deadline that cannot be staffed produces the exact failure buyers deduct payment for (7/16 in Phase 29.1) | Capacity check before quotation — which requires capability that does not exist (`10` item 9) |
| R6 | **Certified-translation overclaim** | **Medium-high** | Legal consequence; jurisdiction-dependent; individual translator status matters | Mandatory qualifier everywhere (`02` Rule 6, `12` §3) |
| R7 | **Two entities, one implied guarantee** | **Medium** | If software and services are contracted by different entities, a Line C customer may assume single-party liability | Resolve contracting structure before marketing Line C (`§4`) |
| R8 | **Investment spread too thin** | **Medium** | Two lines plus an integration, with 12 of 17 platform items unimplemented | Sequencing in `10` §3: two chains, built in parallel but with separate success criteria |
| R9 | **Internal-use evidence mistaken for SaaS readiness** | **Medium** | "It runs our business" is not "it can run yours" | `02` Rule 7; capability matrix in `11` |
| R10 | **Marketplace drift** | **Medium** | Competitive pressure or customer requests push toward profile browsing | Absolute prohibition (`02` Rule 1, `08` §6) |

## 2. The decision that shapes everything else: revenue mix

**Owner decision D1.** Which line is the business optimising for?

| Option | Consequence |
|---|---|
| **Services-led** | Revenue from Line B; platform is a delivery advantage and a Line C door-opener. Matches the only demand evidence available. |
| **Software-led** | Platform is the product; services provide credibility. Does not match current evidence, but the evidence is a 16-tender sample skewed to institutions. |
| **Balanced** | Both built in parallel; requires investment in both before either is proven. |

**Analyst position, offered as input rather than a decision:** the documented demand favours
services-led *sequencing* (`09` §6, `01` §4). This does not mean the software line is unimportant — it
means the services line has evidence and the software line has not yet.

## 3. Owner decision D2: channel-conflict position

Three options (`03` §6): open disclosure; segment separation; integrated preference.

**Required regardless of choice:** a written position, because sales staff and website copy must be
consistent, and because the first LSP customer who asks "do you compete with me?" needs a truthful
answer.

## 4. Owner decisions on legal and organizational structure

**D3 — Contracting entities.** Which entity licenses the SaaS; which delivers services; whether Line C
is one agreement with two schedules or two agreements (`02` §4, `05` §4). Requires legal advice, not
research.

**D4 — Certified-translation authority.** In which jurisdictions, and on what basis, may "certified" or
"official" translation be offered? Determines whether `/services/legal-and-notarial` can launch at all
and what it may say.

**D5 — Data protection posture for SaaS.** A DPA, privacy notice and data-handling position are required
before any external subscriber's data is hosted. `/legal/*` currently holds unpublished placeholders.

## 5. Owner decisions on product scope

**D6 — Seat definition.** Named user, concurrent session, or role-limited account? Must be decided before
pricing (`09` §2).

**D7 — Whether to publish the network figure.** Governed by `12` §4; requires definition, records,
snapshot date, qualifier and sign-off.

**D8 — Which services to publish.** Interpretation and transcription should be omitted unless TMU can
genuinely resource them (`04` §2).

## 6. Assumptions underlying this package

Stated so they can be challenged. Each is believed but not proven here.

| # | Assumption | If false |
|---|---|---|
| A1 | TMU genuinely delivers managed translation projects today, at some scale | Line B is a plan, not a business; the priority ordering in `10` changes entirely |
| A2 | The professional network is real and can be mobilised for quoted work | Line B cannot be sold; Line C has no service component |
| A3 | ANP's institutional standing is usable in the markets TMU targets | The credibility argument in `07` weakens substantially |
| A4 | VeritasCAT is intended to be sold to external customers, not only used internally | Line A is not a business; the website needs only one CTA |
| A5 | TMU is willing to operate as a commercial service provider with contractual obligations | Managed services need contracts, liability and correction obligations, not just delivery |
| A6 | The platform's existing capability is sufficient to run an LSP's operations | SaaS value proposition is weaker than `11` suggests |
| A7 | Institutional buyers in target markets resemble the 16 reviewed | Phase 29.1's findings do not transfer |

**A1 and A2 are the most load-bearing.** If either is false, Business Line B — the line with the only
documented demand — is not yet a business.

## 7. Risks *not* introduced by this phase

For clarity, and to avoid alarm:

- The platform's engineering quality is **not** in question. `11` shows 13 current platform capabilities
  with code evidence.
- The multi-tenant isolation work is **sound and tested** (`10` §2).
- Nothing here suggests the software cannot be sold — only that the *commercial machinery* around it is
  absent.

## 8. What would change this analysis

1. **Evidence that institutions buy translation software** would move Line A up materially. The current
   sample shows the opposite (16 service procurements, 0 software).
2. **A signed design-partner SaaS customer** would validate Line A faster than any research.
3. **Actual delivery data from TMU** (projects, pairs, volumes, outcomes) would replace assumption A1
   with evidence and make the services roadmap empirical.
4. **A decision on D1** would let the website, roadmap and pricing converge instead of hedging.

## 9. Status of the three blocking decisions — unresolved, and deliberately so

Recorded explicitly because a reader may otherwise assume this package resolved them. **It did not, and
it must not be read as having done so.**

| Decision | Question | Status | Analyst position |
|---|---|---|---|
| **D1** | Which line is the business optimising for — services-led, software-led, or balanced? | **UNRESOLVED** | Input offered in §2 (evidence favours services-led *sequencing*). **No decision made.** |
| **D2** | What is the channel-conflict position — open disclosure, segment separation, or integrated preference? | **UNRESOLVED** | Three options set out in §3. **No recommendation of one.** |
| **D3** | Which entity contracts what — SaaS licensor, service provider, and how Line C is papered? | **UNRESOLVED** | Requires legal advice (§4). **No answer offered.** |

**These are business-owner decisions, not research findings.** They depend on facts this research cannot
observe: the owner's appetite for channel conflict, the legal structure of ANP, and the capital available
to fund each line. Nothing in this package should be presented to a customer, an investor, or an employee
as though one of these had been settled.

**Consequence of leaving them open, stated honestly:** the website architecture in `08`, the pricing
architecture in `09`, and the roadmap in `14` are all written to remain valid under any of the three D1
answers. That is deliberate hedging, and it costs precision — a business that has chosen its revenue mix
can make sharper website, pricing and sequencing decisions than one that has not.

## 10. Baseline preservation statement

This file is part of the **Phase 29.2 strategic baseline**. The following are treated as settled
organizational facts and must not be re-opened or diluted by later research without owner direction:

1. VeritasCAT is **internally used and externally commercialised** as subscription SaaS.
2. **TMU sells and delivers managed human translation services** on a project basis.
3. Customers may purchase **SaaS, managed services, or an integrated enterprise combination**.
4. **ANP** is the institutional foundation.
5. **TMU** is the operating language-services unit.
6. **VeritasCAT** is the technology platform.
7. The **professional network is delivery capacity, not platform users**.
8. SaaS subscriptions and translation-service contracts require **separate customer journeys and
   separate commercial structures**.

The channel-conflict analysis (§1 R1, §3) and decisions **D1–D3** (§3, §4, §9) are part of that baseline.
Later research may add evidence about them; it may not silently drop them.
