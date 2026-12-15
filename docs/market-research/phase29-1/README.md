# Phase 29.1 — Public Procurement Evidence Study: 20-Tender Validation

**Research date:** 2026-12-03 · **Documentation only** · **Nothing implemented** · **No PR merged**

## Headline

**16 of a targeted 20 public procurements validated** to evidence class A or B. The sample falls four
short, and **was not padded to reach 20**.

The study's most consequential findings, in one line each:

1. **Buyers require independent revision — but not universally.** 6 of 16 explicitly require a reviser
   who is a different person; **1 (T10) explicitly requires the same translator to do everything.**
2. **Buyers require named, qualified people.** 11 of 16 name linguists or require CVs; 11 set numeric
   experience thresholds; 10 require a **separate reviser qualification standard**.
3. **Buyers rarely verify what suppliers claim about those people.** Only **2 of 16** commit to
   independent verification. The CV is a submission, not a checked fact.
4. **No buyer asked for cryptographic delivery verification. Zero of 16.** No hash, no signature, no
   manifest, no verifiable receipt.
5. **Turnaround/SLA is the most-specified requirement in the entire study (15/16)** — ahead of revision,
   QA and confidentiality.
6. **The product's two strongest capabilities (signed attestation, MQM) are the two with the least
   stated demand.** The requirement buyers state most — qualified people — has no data model at all.

## The three-stage distinction this study is built on

Buyers demand different things at three different moments, and collapsing them is the error the brief
forbids:

| Stage | What it is | Where the weight sits in this sample |
|---|---|---|
| **S1 Qualification** | Prove the capability exists, before any work | **Heavy** — CVs, degrees, page volumes, tests, samples |
| **S2 Execution** | Operate the process and leave traces | **Thin** — records must exist, but form is almost never specified |
| **S3 Acceptance** | Buyer independently judges and may reject or deduct | **Heavy** — buyer evaluates (11/16), inspects (11/16), deducts (7/16) |

**The middle is the thin part.** That finding runs against the instinct of an evidence-focused product
and is the basis of `08`'s recommendations.

## Package contents

| File | What it contains |
|---|---|
| **[`01-tender-sample-register.md`](01-tender-sample-register.md)** | The 16 tenders, buyer groups, dates, evidence class, completeness, the shortfall from 20, the judicial/legal gap, and the international-organisation skew |
| **[`02-tender-requirements-matrix.md`](02-tender-requirements-matrix.md)** | **The evidence backbone.** 55 requirements × 16 tenders across 7 dimensions, strong/weak split, mechanically verified counts |
| **[`03-competence-and-qualification-findings.md`](03-competence-and-qualification-findings.md)** | The ten competence questions answered; the 17-element capability assessed element by element; the "uploaded certificate ≠ verified" risk |
| **[`04-quality-revision-and-audit-evidence.md`](04-quality-revision-and-audit-evidence.md)** | Revision and independence, including the counter-example; error categories; why MQM terminology ≠ MQM software |
| **[`05-delivery-acceptance-and-verification.md`](05-delivery-acceptance-and-verification.md)** | **Is cryptographic verification requested? No.** The four-way distinction between accuracy certificate, named declaration, sworn stamp and integrity attestation |
| **[`06-security-and-operational-requirements.md`](06-security-and-operational-requirements.md)** | Confidentiality dominates; no data residency, no security certification; turnaround and capacity are the real gates |
| **[`07-veritascat-capability-gap-analysis.md`](07-veritascat-capability-gap-analysis.md)** | Every capability checked against code. **Two corrections to Phase 29 premises.** The capability/demand inversion |
| **[`08-product-investment-priorities.md`](08-product-investment-priorities.md)** | 7 candidates ranked; **3 immediate priorities**; what is explicitly deferred and why |
| **[`09-commercial-positioning-implications.md`](09-commercial-positioning-implications.md)** | Reassessment of "translation workflow and evidence"; recommended narrower formulation; what is supporting, not headline |
| **[`10-limitations-and-unvalidated-hypotheses.md`](10-limitations-and-unvalidated-hypotheses.md)** | **Read before acting.** The 16-not-20 shortfall, the judicial gap, confidence ratings, 6 unvalidated hypotheses |
| **[`SOURCES.md`](SOURCES.md)** | Every document, its class, what was retrieved, what was gated, what was rejected and why |
| `tender-requirements-matrix.csv` | 880 rows (16 tenders × 55 requirements), long format |
| `tender-requirements-matrix.json` | Same data, machine-readable, with exclusions |

## The three priorities, stated once

1. **Competence and qualification records**, scoped to: person entity, distinct translator/reviser roles,
   **volume in standard pages by domain with a recency window**, floor-vs-scored two-state evaluation,
   and tender-ready export. **Never present a stored document as verified** — only 2 of 16 buyers verify,
   and none asks the supplier to prove authenticity.
2. **Bid- and acceptance-ready evidence export.** The artefact buyers accept is a document. The codebase
   already has the material (5 report kinds, 3 formats); the gap is packaging. **Priority 1 without this
   is a database nobody sees.**
3. **Per-deliverable reviser attribution**, built on the existing, tested separation-of-duties control —
   from "was this permitted?" to "who approved this, and were they a different qualified person?"

**Deferred, with reasons:** signed attestation enhancements (0/16 asked), MQM as a product (0/16 name it),
audit-history completeness (0 strong, 1 weak), security certification (0/16, and already prohibited).

## Corrections to premises carried from Phase 29

Both found by checking code rather than trusting a summary:

- **"0 hits for competence/qualification/credential in `backend/app/`"** — true for
  `competence`/`qualification`/`competency`/`reviser` (all **0**), but `credential` has **391** occurrences
  that are **API credentials**, not linguist credentials. The correct conclusion is stronger: there is no
  linguist-credential model at all, and there is **no person entity** for the people who translate.
- **`enforce_separation_of_duties` is real and tested** (`review_service.py:1838`) — but it enforces
  **permission**, not **eligibility**. It cannot express T01's 3:1 ratio or T04's "person other than the
  translator." That gap is the precise shape of the missing capability.

## What this research does not establish

- **Not** demand, market size, or willingness to pay. 16 documents establish what buyers require **in
  writing**, not what they will buy.
- **Not** anything about judicial buyers — **zero** court or ministry-of-justice procurements validated.
- **Not** competitiveness. **No competitor product was tested.**
- **Not** buyer validation. **No interviews, no buyer conversations, no supplier conversations** — none are
  claimed anywhere in this package.

## Governance

Documentation only: no source code, schema, migration, deployment, DNS, or integration was changed. No
certification, compliance, or uptime claim is made or implied. Nothing here is approved for publication as
a marketing claim without owner approval. **No PR was merged.**
