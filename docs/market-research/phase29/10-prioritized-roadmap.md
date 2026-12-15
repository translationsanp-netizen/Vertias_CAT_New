# 10 — Prioritised Roadmap

**Phase 29 · research date 2026-10-27**

**What this roadmap is not.** It is not a development plan, and it authorises no code. It is a sequencing of **prerequisites** — the things that must exist for the recommendations in `05`–`08` to be executable rather than theoretical. Several of the highest-priority items are not software at all.

**Ordering principle.** Phase 29 inherited a Phase 28 opportunity matrix (O1–O15) built on the assumption that features drive progress. The evidence in `01`–`04` says otherwise: **nothing is operational, nothing is certified, and no buyer has been spoken to.** The binding constraints are therefore business and evidence constraints. The roadmap is ordered by **what unblocks the most downstream work**, not by effort or excitement.

---

## 1. Ordering rationale in one paragraph

Three facts dominate. First, **every capability is implemented but none is operational** (`04` §12) — so any claim written today is a claim about code, not about use. Second, **the procurement gate is a certification VeritasCAT does not hold** (`01` §4.8, `09` R2), which caps the addressable buyer regardless of product quality. Third, **the one conclusion Phase 29 could not reach is the one that matters most** — whether buyers pay for the evidence position (`09` §2). Items 1–3 below attack that third fact directly, because it is cheap to attack and everything else is wasted if it fails.

---

## 2. Tier 0 — Decisions the owner must make (no engineering, blocks everything)

These are not tasks to delegate. Each has **no default**, and doing nothing is itself a decision with consequences.

| # | Decision | Why it blocks | Default if unmade | Recommended by |
|:--:|---|---|---|---|
| **D1** | **Is there a monitored channel and a named human who will answer enquiries?** | `06` §6.1 precondition 1. A form nobody answers is worse than no form | Site carries no CTA; the workstream is commercially inert | `06` §6 |
| **D2** | **Will legal/company/contact facts be supplied?** | `/about` cannot be built; footer cannot carry an entity; no Schema.org markup | `/about` stays blocked; site looks anonymous, which reads as untrustworthy | `07` §6 |
| **D3** | **Is the certification gap accepted (sell around it) or pursued (become certifiable)?** | Determines whether Segment B is in scope at all | Implicit acceptance; Segment B is unreachable | `09` R2 |
| **D4** | **Is repository access offered as an evaluation mechanism?** | The strongest honest credibility asset available (`06` §6.2) | Unused; the only differentiator we have unclaimed | `06` §6.2 |
| **D5** | **Which buyer is being pursued first — a small LSP (A), a bid-active LSP (A′), or an institutional unit (B)?** | `07`'s page work, `08`'s content plan and `06`'s pilot scope all depend on it | Effort spreads across three audiences and serves none | `06` §1.2, `09` H1 |

**Phase 29's view on D5.** A′ is the most defensible entry point: the pain is tied to a deadline and a document rather than a belief, and the security screen is lighter than for a public body. This is an **Inference (Medium)** resting on secondary sources (S8, S14) and is exactly what the Tier-1 research below should test.

---

## 3. Tier 1 — Cheap research that de-risks the whole package

All four are achievable without buyer contact and without code.

| # | Action | Resolves | Why it is first |
|:--:|---|---|---|
| **R1.1** | **Review 20 current public tenders/requirements documents**; code frequency of (a) documented revision records, (b) competence/qualification evidence, (c) any form of delivery integrity | `09` R1, H1, H2; validates or overturns `05`'s recommendation | Directly tests the package's weakest point for a few days' work. `05` §4 item (1) names it as the highest-value action. |
| **R1.2** | **Documentation pass on Smartling and Phrase** — help centres, not homepages — to determine whether arbitration/audit records are client-exportable | `09` R6; `03` §2.3, §5 | If their records already travel with delivery, our surviving claims shrink to near zero. Cheap to check, expensive to be wrong about. |
| **R1.3** | **Keyword volume validation** on `08` Tier 1 and Tier 3 | `08` §1 Tier 3 entirely | `08` is unactionable until this exists; it is a single tool run |
| **R1.4** | **Comprehension test of the primary message** with technical non-buyers | `09` H6, A4 | Tests whether the position is legible before designing a site around it. Not a demand test — `05` §4 item 4 is explicit about that limit |

**Gate:** if R1.1 shows buyers require provider-side delivery-integrity evidence, `03` §4 must be re-run and B may become primary. If R1.2 shows competitors already export evidence records, the recommendation reverts toward E and `05` must be revisited.

---

## 4. Tier 2 — Documentation the design agent needs (no code, no blockers)

Phase 29 has produced most of this. What remains is packaging it for a design brief.

| # | Item | Status | Depends on |
|:--:|---|---|---|
| 2.1 | **Phase 29 brief for the design agent** — extract `05` §3.3, `07` §1–§8 into a single design brief | Derived, not new | Tier 0 D2 for `/about`, D5 for segment pages |
| 2.2 | **The four-record table** (`07` §4.2) as the site's core artefact, with its "does not prove" column | Specified | Nothing |
| 2.3 | **The limitations page content** (`07` §5) drafted in full prose | Specified, not drafted | Nothing |
| 2.4 | **Attestation disclosure wording** — the two gaps (trusted time, HSM) stated near the claim, not in a footnote | Specified | Nothing |
| 2.5 | **Public capability register** (`04` §12) prepared for publication, including "not present" rows | Content verified | Nothing |

**Why this tier is cheap and valuable.** Items 2.2–2.5 are *publication of work already done*. They require no engineering and no business decisions, and they are the assets most likely to be genuinely useful to a reader (`08` §4.1).

---

## 5. Tier 3 — Product work, if and only if Tier 1 supports it

Ranked by the strength of the demand evidence in `02`, not by implementation appeal. **Every item here is a candidate, not a commitment.** Items are stated as capability deltas from `04` §12.

| # | Candidate | Demand evidence | Cost | Why it ranks here |
|:--:|---|---|---|---|
| **P1** | **Reviser competence / qualification records** — attach evidenced qualification to the person who revised, so the record answers S9's "what are that person's credentials" | **A** — ISO 17100 documented information; the buyer's own test | Medium (model + UI + report wiring) | **The single largest gap between what the product records and what the standard asks for** (`04` §5.2). Without it, "provable revision" is half a claim and "audit trail" is prohibited. |
| **P2** | **Evidence export with the delivery** — adjudication record, revision record and client-safe report attachable to a delivered package | **A/B** — S12 wants workflow documented per deliverable; S19 shows competitor records are in-platform | Medium | Converts the three surviving claims (`03` §5) into one artefact. Without it, all three stay internal and the position is unprovable. |
| **P3** | **Operational readiness of one end-to-end flow** — a job translated, reviewed, adjudicated, gate-checked, attested and reported, in a seeded environment | Not a buyer demand; a **credibility prerequisite** | Medium | Nothing can be demoed, piloted or referenced without it (`04` §12, `06` §6.1 precondition 2) |
| **P4** | **External trusted time for attestation** (RFC 3161 or equivalent) | **None found** | Low–Medium | Would close the most obvious technical objection (`04` §2.2), but no buyer has raised it. Rank below P1–P3 because it serves a claim Phase 29 has already demoted. |
| **P5** | **Attach competence + adjudication to the attestation payload** | **None found** | Low once P1/P2 exist | Makes the attestation more meaningful; depends entirely on P1/P2 |
| **P6** | **Certification readiness pack** — mapping of existing controls to ISO 27001 / SOC 2 controls | **A** for the gate (S8, S13, S39) | High (external audit) | Highest *commercial* value in this tier; deliberately ranked here because it is an owner decision (D3), not a research recommendation |
| **P7** | **Integration catalogue** (CMS/Git connectors) | **C** — asked for mainly in excluded Segment C | High | Only if D5 selects C, which `02` §5 recommends against |

**Explicitly not on the roadmap:** delivery attestation as a headline feature (demoted, `03` §4); reviewer calibration UI polish (capability already strong, demand absent, `03` §2.4); business-calendar SLA enhancements (already thorough, `03` §2.6); additional report kinds (reporting is table stake, `03` §2.7).

---

## 6. Tier 4 — Commercial sequence, once Tier 0/1 complete

| Stage | Action | Gate to advance |
|:--:|---|---|
| C1 | Publish documentation openly (capability register, limitations, verification procedure, offline verifier) | D1 (monitored channel) exists |
| C2 | Offer a **paid pilot scoped to one bid or one audit cycle** (`06` §6.3) | P3 (something demoable) exists; P1/P2 exist for the ISO story |
| C3 | Use the pilot's outcome as the first reference — **including if it fails**, stated honestly | Pilot completed |
| C4 | Revisit pricing using the decomposed, revealed-choice method (`06` §5.1) | One pilot has actually been priced |
| C5 | Re-score positioning with real buyer exposure (`05` §4) | ≥1 pilot; any of `09` H1/H2/H5 tested |

**No stage may skip a gate.** In particular C2 without P3 repeats Phase 28's error of building a proposition around software nobody has run.

---

## 7. What Phase 28's owner decisions (D1–D9) become

Phase 28 left nine owner decisions. Phase 29 re-examined them rather than inheriting them. Five survive, two are absorbed, two are withdrawn.

| Phase 28 | Phase 29 disposition |
|---|---|
| Category: Institutional Language Operations | **Withdrawn** — fails four of nine dimensions (`05` §2A) |
| H1: "Prove the translation was done to standard." | **Withdrawn as H1**; retained as the idea behind `/evidence` and the mechanism pages |
| Run ten buyer interviews to resolve R1 | **Replaced** — impossible. Substituted by Tier 1 research (`09` §2, §7) |
| Build three attestation-centric pages | **Reduced** — one mechanism page plus honest disclosure (`07` §3) |
| Nav with CTA | **CTA withdrawn** until D1–D5 resolved (`06` §6.1) |
| Segments: LSP + institutional | **Retained**; A′ and B′ added (`02` §5) |
| Gain-of-function: win on verification mechanism | **Corrected** — win on *records that travel*, not on cryptographic attestation (`03` §5) |
| Rejected axes (formats, connectors, AI quality, price, speed) | **Retained and reinforced** (`04` §8) |
| Staged conversion S1–S5 | **Absorbed** into C1–C5 with harder gates |

---

## 8. What Phase 29 does not schedule

Named so their absence is a decision rather than an oversight:

- **No website implementation.** That is the implementation agent's PR, after design mockups, after Tier 0/1.
- **No source code changes.** `04` describes; it does not modify.
- **No certification pursuit.** D3 decides; Phase 29 recommends only that it be decided.
- **No pricing published.** `06` §5.1 explains why publishing now is a one-way door.
- **No buyer conversations.** Impossible for Phase 29; required before C5.
- **No market sizing, forecasting or revenue modelling.** No basis exists and none will be invented.

---

## 9. The one-paragraph summary for the owner

The product is further along than Phase 28 knew — adjudication, κ, separation of duties, versioned SLA calendars and a genuinely careful cryptographic attestation all exist in code (`04`). None of it has been used on real work, and the market-facing constraints are not technical: no certification, no reference customers, no monitored channel, and a headline (signed delivery verification) that is technically distinctive but for which **no public evidence of buyer demand exists** (`03` §4). The recommended position is **translation workflow and evidence** (`05` §3.3), a narrow but defensible claim built on records that leave the building. Before spending anything on a website or new features, spend a week on the twenty-tender review (`10` §3, R1.1) — because if buyers already treat evidence as a table stake, the position is wrong and everything downstream of it is wasted.
