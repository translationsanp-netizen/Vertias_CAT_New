# 09 — Commercial Positioning Implications

**Research date:** 2026-12-03.

**Status: provisional and internally derived. Not buyer-validated.** This file reassesses the
positioning question using procurement documents only. It contains **no claim about willingness to pay,
purchase intent, or market demand**, and **16 tenders cannot establish any of those** (brief §14).
Nothing here is approved for publication as a marketing claim.

## 1. The provisional positioning under test

Phase 29's provisional positioning was **"Translation workflow and evidence"** (31/45, 3 points over the
next option, explicitly "not decisive"). The question now: does public procurement evidence support it?

### Verdict: partially. It is directionally right and currently mis-weighted.

**What the evidence supports:**

- **Workflow** — strongly. Turnaround/SLA is the most specified requirement in the sample (15/16).
  Capacity is a qualification gate (10/16). Cascade ranking (T14) makes operational performance
  continuously consequential. "Workflow" is the right first word.
- **Evidence** — weakly, and not in the form the product implies. Buyers want evidence at
  **qualification** (describe your QA process: 12/16; name your people: 11) and at **acceptance**
  (buyer evaluates: 11/16). They do **not** ask for delivery-integrity evidence (0/16).

**Where the phrase misleads:** "evidence" in current usage points at the attestation capability, which is
the *least* requested thing in the sample. A buyer reading "translation workflow and evidence" would
reasonably expect signed delivery proofs — and then find no requirement for them in their own tender.

### The specific tension

The product's strongest engineering (`07` §4) sits on the two capabilities with the least stated demand.
The buyer's most repeated demand (people, qualifications, availability) has no product at all. The
positioning currently describes the former.

## 2. Which buyer problems does the evidence actually show?

Not "buyers lack evidence." That is the product's assumption, not a finding. What the documents show:

| Buyer problem | Evidence | Whose problem is it? |
|---|---|---|
| **Assembling and checking a qualified bench at speed** | T01 20 CVs at 3:1; T04 4–8 qualified linguists per lot; T10 three documented clients | **Shared** — buyer must verify, supplier must produce. This is the real problem. |
| **Getting translation fast enough** | G1 15/16; T11 4h/1,000 words | Supplier's operational problem |
| **Judging quality without in-house linguists** | T16: "leverage the industry's ability to determine a linguist's skill set when the government does not have internal resources"; T02 buyer-side evaluation; T06 inspections | Buyer's problem — and buyers solve it with **tests and their own evaluation**, not with supplier evidence |
| **Managing several suppliers and cascading work** | T14 cascade; G3 5/16 | Buyer's problem — procurement design, not tooling |
| **Terminology consistency across a large organisation** | T01 mandatory UNTERM; T16 government glossary; T11 glossaries | Shared — and **the most software-addressable requirement found** |
| **Trusting a supplier's claims about its people** | A9 only 2/16 commit to verifying | Buyer's problem, solved by reference checks and tests |

**The pattern is important for positioning:** where buyers have a quality problem, they solve it
**themselves**, with testing and post-delivery evaluation. They do not ask suppliers for evidence
ecosystems. The problem a supplier can *sell into* is not "prove your quality" but "**be verifiably
staffed and fast**."

## 3. Is "institutional buyers first or LSPs first"?

**Evidence supports institutional-buyers-first only weakly, and the sample cannot settle it.**

Arguments the sample does support for institutional-first:

- The largest, longest contracts are institutional: T01 (10M words/yr, 2+3 years), T02 (5-year
  framework), T04 (multi-lot FWC), T14 (50 lots, renewable). These are the buyers with the most
  demanding qualification stages, which is where competence capability pays off.
- Qualification-stage burden is highest here (T01, T04, T08), so a tool that assembles a bid pack has
  the clearest value.

Arguments against, drawn from the same sample:

- **Institutional buyers mostly buy translation as a service, not software.** Zero of 16 procures a
  translation-management system. The one tooling procurement encountered (WHO's CAT/terminology/TMS
  solicitation) was **rejected from the sample** as not a translation-service procurement — and is the
  only direct evidence that institutions buy tooling at all, which is thin.
- The buyers in this sample who *would* need software are the **LSPs bidding to them**, who are the
  actual users of a competence/workflow product. The buyer of the software and the buyer in the tender
  are different parties.
- Heavy international-organisation skew (8 of 16) inflates the apparent institutional opportunity.

**Honest conclusion:** the sample supports **LSPs-as-customers, institutions-as-the-requirement-source**.
Positioning should not claim institutions will buy software. It should claim institutions impose
requirements on LSPs that the software helps LSPs meet — which the documents do support.

## 4. Should competence management become a primary message?

**Yes — as a component of the message, not as the headline.**

Why it earns a place: it is the broadest stated demand (CVs 11, experience 11, degree 8, reviser
standard 10), it gates eligibility for the largest buyers (T01, T04, T10), and the gap is total.

Why it should not be *the* headline, on this evidence:

1. **Buyers satisfice it with PDFs.** T05 explicitly asked for a short summary and **not** a full CV.
   Nothing in 16 documents asks for a system.
2. **It is a bidding cost, not a delivery value.** It wins no work by itself; it prevents disqualification.
3. **Privacy exposure is real and unreciprocated.** The product would hold personal data about named
   individuals (qualifications, references, employment status) against a generic data-protection
   obligation (F2, 8/16) and **no buyer requirement for how to protect it** (`03` §3).
4. **It is the most commoditised claim available.** Every LSP has CVs. Differentiation must come from the
   *volume-in-domain-with-recency* modelling and the *export*, not from "we store qualifications."

**Recommended framing:** competence belongs in the message as **"verifiably staffed"** — an operational
capability answer to a qualification gate — not as a standalone "competence management platform."

## 5. Too broad? Yes.

"Translation workflow and evidence" spans: workflow orchestration, MQM, adjudication, signed attestation,
reporting, identity, API platform, and now competence. **A buyer cannot tell from that phrase what
problem is solved first.**

The sample suggests a narrower and more defensible formulation:

> **"Qualified people, fast delivery, and the paperwork to prove both."**

Each clause maps to a rank-1-or-2 requirement in the matrix: qualified people (A2/A4/A5, gating),
fast delivery (G1, 15/16), paperwork to prove both (C1 12/16 + E6 acceptance packs). Nothing in it
promises a verification mechanism that buyers have not asked for.

This is a **recommendation for owner review, not a published claim.**

## 6. Features that are supporting, not headline

| Feature | Role | Evidence basis |
|---|---|---|
| Signed delivery attestation | **Supporting, kept in reserve** | 0/16 asked. Do not lead. Re-open only on judicial/evidentiary demand (`05` §6) |
| MQM + adjudication | **Supporting mechanism** | 0/16 name MQM; supports the C1 process description and delivered quality |
| Reviewer calibration (κ) | **Internal only** | No buyer requirement; a technical detail, as Phase 29 found |
| Separation of duties | **Supporting** | Real control; the base for per-deliverable attribution (`08` P3) |
| Reporting / 3 export formats | **Headline-adjacent** | Directly serves the paperwork clause; cheapest route to visible value |
| Identity / SSO / SCIM | **Supporting** | F1 confidentiality 11/16, but no buyer requires SSO; enterprise hygiene |
| API platform | **Supporting** | No buyer requirement in sample; a distribution choice, not a demand finding |

## 7. What would falsify this positioning

Stated so it can be tested rather than defended:

1. A judicial or ministry-of-justice procurement requiring credential or integrity artefacts would move
   competence and attestation **up**, possibly to headline.
2. Evidence that LSPs lose bids for **record-keeping** rather than for staffing or price would move
   revision records up.
3. Evidence that institutions buy translation **software** (not services) at scale would support
   institutional-first positioning. The sample contains none.
4. Discovery that a competitor is winning on evidence presentation would change the differentiation
   argument. **No competitor product was tested in this research**, so nothing here speaks to it.

## 8. Prohibited uses of this file

Per the standing constraints, none of the following may be published without owner approval, and several
may not be published at all:

- No claim that 16 tenders demonstrate demand, market size, or willingness to pay.
- No claim that buyers "require" signed delivery verification, MQM, or audit trails.
- No ISO 17100 / ISO 27001 / SOC 2 capability claim, earned or implied.
- No customer logos, adoption statistics, or "used by" statements.
- No comparison to named competitors' features.
