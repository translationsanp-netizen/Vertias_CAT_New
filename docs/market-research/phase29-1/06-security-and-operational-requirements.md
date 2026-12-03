# 06 — Security and Operational Requirements

**Research date:** 2026-12-03. Counts over the **16** validated tenders.

## 1. Security: confidentiality dominates, certification is absent

| Row | Requirement | Strong + weak | Reading |
|---|---|---|---|
| F1 | Confidentiality / NDA obligation | 4 + 7 (11) | The only security requirement with real spread |
| F2 | Data protection / GDPR-type | 3 + 5 (8) | Present, especially EU and institutional buyers |
| F3 | Secure transmission or storage | 0 + 5 (5) | Always unspecified as to mechanism |
| F4 | Data residency / hosting location | **0 + 0** | Absent |
| F6 | Security certification (ISO 27001) | **0 + 0** | Absent |

**Confidentiality is the security requirement that matters to these buyers**, and it is a *contractual
obligation on people*, not a technical control. The pattern — confidentiality clause, data-protection
clause, no mechanism — is consistent across EU institutions (T03, T14, T17), international
organisations (T02, T07) and national buyers (T10, T11, T12).

**Absence of F4 and F6 is a finding, not a gap in the data.** These are 16 documents including a
December-2025 government-wide ordering guide and a 2026 national agency notice. If data residency or
ISO 27001 certification were becoming a standard gate, this sample would be an odd place for both to
be invisible.

**Consequence for product and marketing:** security certification cannot be justified as a
procurement-driven priority on this evidence. It remains barred by the permanent prohibition list as an
*unearned* claim; this research adds that it is also **not what these buyers asked for**, so pursuing
it would consume effort against no identified requirement. Confidentiality capability, by contrast, is
asked for by two-thirds of the sample.

### The "secure delivery" warning, applied

Five documents use security language about transmission or storage (F3). **Not one specifies a
mechanism.** No TLS, no encryption standard, no key management, no signature, no audit of the channel.

The brief's instruction not to infer cryptographic manifests from "secure delivery" is therefore not
merely a caution — it describes the only correct reading of these clauses. A doc that says "the
provider shall ensure secure transmission of deliverables" has said nothing that a signed manifest
answers, and nothing that would justify claiming a buyer requirement for one.

## 2. SLA and turnaround: the most universal operational requirement

| Row | Requirement | Strong + weak |
|---|---|---|
| G1 | Turnaround time / SLA specified | **6 + 9 (15)** |
| G2 | Capacity / volume commitment evidenced | 5 + 5 (10) |
| G4 | Buyer monitors vendor performance | 4 + 7 (11) |
| G3 | Ranking / cascade among suppliers | 2 + 3 (5) |
| G6 | Named project manager / SPOC | 0 + 6 (6) |
| G5 | Business continuity / disaster recovery | 0 + 5 (5) |

**Turnaround is the single most frequently specified requirement in the entire matrix — 15 of 16.**
It outranks revision (13 total), QA procedure (12) and confidentiality (11). This is worth pausing on:
the thing public buyers most reliably specify about translation is *how fast*, and the second most
reliable is *how much volume you can absorb*.

Concrete forms found:

- **T11 NEGD (India):** 4 hours per 1,000 words.
- **T10 IIM Nagpur:** 24 hours per 1,000 words.
- **T01 UNPD:** ~10,000,000 words/year, described as the annual requirement.
- **T04 RB Rail:** 200 man-days of terminology / native-editor / final-eye capacity as an additional
  bid requirement, on top of the 1,000-page translation capacity.

**Implication for positioning:** any product narrative that leads with quality evidence while the
market's most reliable stated requirement is throughput and turnaround is leading with the second-order
concern. Workflow capability is therefore *commercially relevant* — not because buyers ask for
"workflow software," but because G1 and G2 are the requirements most likely to eliminate a bidder.

## 3. Vendor performance monitoring and cascade

**G4 — 4 explicit + 7 weak (11/16).** Buyers monitor suppliers during the contract. T14's cascade
mechanism is the most consequential form: ranking determines assignment order, and refusal passes the
work down. That converts quality and responsiveness into **continuous commercial consequence** rather
than annual review.

This is the mechanism that makes *operational* capability matter more than *evidentiary* capability.
A supplier ranked first who cannot absorb the volume loses the work to the second-ranked supplier
immediately.

## 4. Capacity is a first-class qualification requirement

Ten of sixteen require evidence of capacity (G2), and the evidence is quantitative:

- **T01:** 10M words/year, "at least 3 years of historical text."
- **T04:** 4–8 linguists per lot, 1,000 standard pages each, plus 200 man-days of language services.
- **T02:** 5 years of institutional experience as an eligibility condition.
- **T08:** technical threshold of 85% before financial evaluation.

**This is the strongest argument in the study for workflow/operations capability**, and it is an
argument that does *not* run through quality evidence at all. Capacity is proven by history, bench size,
and continuity of supply — the things a workflow system helps a supplier *operate* but does not itself
*demonstrate*.

## 5. Business continuity

**G5 — 0 strong + 5 weak.** Present but never specified with rigour: no RTO, RPO, tested failover, or
alternate-site requirement. Institutional buyers (T02, T03, T07, T14, T16) mention continuity as an
expectation, not a measurable obligation.

**Consequence:** BCP is not a differentiator and not a gate in this sample. There is no evidence to
support building or marketing continuity features on procurement grounds.

## 6. Technology requirements: almost none, and one important exception

| Row | Requirement | Strong + weak |
|---|---|---|
| F5 | Named software platform / tool mandated | 0 + 4 |
| B5 | Machine translation use governed | 1 + 2 |
| B6 | Terminology resource mandated | 2 + 5 |

**Only 3 documents govern machine translation at all**, and only 1 strongly. This is lower than
industry commentary would suggest. Where MT is addressed, it is addressed as a *disclosure or
permission* question, not a tooling question.

**Terminology is the exception with real teeth** — 2 strong + 5 weak, and the two strong cases are
unambiguous:

- **T01 UNPD:** "Established United Nations terminology must be consistently and strictly adhered to
  through use of UNTERM, the official United Nations terminology database." Mandatory use of a named
  external database.
- **T16 GSA:** "A plan to use and maintain the Government's glossary, word bank, or index of commonly
  used terms."

Plus T11's glossary obligations. **Terminology compliance is a genuine, named, buyer-imposed
requirement appearing across buyer groups** — and unlike quality evidence, it is something a software
system can directly enforce at the point of translation.

## 7. What this file implies for the priority ranking in `08`

Three operational facts change the ranking:

1. **Turnaround (15/16) outranks every quality-evidence requirement.** Operational throughput is the
   market's most reliably stated need.
2. **Capacity (10/16) is a qualification gate**, set numerically, and cannot be met by better
   evidence — only by a bigger, continuously available bench.
3. **Terminology compliance (7/16, 2 strong and named)** is the one technology-adjacent requirement
   buyers state explicitly and enforce by reference to a specific database.

Meanwhile, the security posture buyers want is **confidentiality** (11/16), which is a contractual and
procedural matter, and the certifications they do not want are the ones the prohibition list already
forbids claiming.

**Net:** the operational dimensions (G) are stronger, more frequent, and more concrete than the
evidence dimensions (D). That is the reverse of what an evidence-platform product would hope, and it is
what the documents say.
