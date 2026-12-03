# 02 — Public Buyer-Problem Evidence, Segment by Segment

**Phase 29 · research date 2026-10-27**

**What this document is.** A register of buyer problems for which *public* evidence exists, organised by Phase 28's three segments, with the evidence strength stated honestly. It is the factual base for `03` (differentiation) and `05` (positioning).

**What this document is not.** It contains no interviews, no buyer quotes, no survey we ran, and no estimate of how common any problem is. Where a source says "the most common complaint is X", that is recorded as *a claim by an interested party*, with the interest named. Nothing here establishes prevalence, and nothing here measures willingness to pay.

---

## 1. How to read the evidence strength column

| Strength | Criteria |
|---|---|
| **A — Primary** | A buyer's own published contractual or operational document. The buyer is the authority and the mechanism is specified. |
| **B — Corroborated** | ≥2 independent sources describe the same problem, at least one of which is not selling a remedy for it. |
| **C — Single interested source** | One source, and that source profits from the problem existing (an LSP selling better process, a tool selling a fix, a consultant selling readiness). |
| **D — Anecdotal** | Forum post, practitioner essay, undated or unverifiable. Illustrates vocabulary and complaint shape; establishes nothing. |
| **E — Contradicted / caution** | Something in the register points the other way, or a widely repeated figure is unsourced. |

A problem can be **A** for "the requirement exists" and **D** for "buyers feel pain about it". Do not blend the two.

---

## 2. The buyer's structural problem (applies to all three segments)

Before the segment detail, one finding sits underneath almost every problem below and is unusually well evidenced.

> **The buyer frequently cannot independently judge the quality of what they bought, and the provider frequently cannot independently prove it.**

**Evidence:**

- S53 (LSP, 2021): "assessing translation quality is often a tricky problem for customers because **they don't know whether a translation is right or not**." **C**
- S55 (practitioner, 2011): "very often a translated text is reviewed at the end client's office by someone **who does not understand the source language**." **D** (historical, but the identical observation appears in S53, 2021).
- S53: complaints cluster on **style** and **terminology**, where "it can be a straightforward case of it being wrong, or it can be a **preferential choice**." **C**
- S53: a "surprisingly common third issue… is that the person reading the translation has issues with **the content in its original language**." **C**
- S45 (ATA): notarisation "only confirms the identity of the translator who signed the certificate" and "**doesn't check or review the accuracy**". **B** (corroborated by S47, S49).
- S49: "a sworn translator's stamp or a notarized certificate… **does not inherently guarantee the linguistic quality** of the translation." **B**
- S43 (advisory, sells certification readiness): "**The standard does not certify that every translated text is error-free. No credible certification can make that promise.**" **B** — and note the interest runs *against* the claim, which strengthens it.
- S1/S2/S4 (academic): trained reviewers disagree substantially on the same text (S1: 38% shared error annotation; S4: a single reviewer's CI as wide as 25%), so **even the buyer's own expert review is a noisy instrument.** **A/B** (primary research, though S1 is reached second-hand).

**Why this is the crux.** Everything Phase 28 proposed to sell — attestation, QA gates, MQM, κ, SOP records, SLA, reporting — is an answer to this problem. But the problem has a property that strongly shapes which answer is buyable: **the buyer does not trust the provider's own instrument, because the provider is a party to the dispute.** That is why the remedies actually observed in the market are:
- a **buyer-operated** acceptance test (S15, S16);
- an **independent third party** (S57: "arrange for an independent review. Hire a colleague"; S36: senior reviewer or SME decides);
- a **named, reachable human** who carries personal accountability (S46, S48 — "a phone number that is answered");
- a **recognised certification** of the provider (S8, S10, S43).

A provider-issued, cryptographically signed attestation is a fifth kind of answer: it is strong on **integrity** (this is the file we sent, unaltered) and weak on **independence** (we are still the one asserting it). That distinction is developed in `03` §4 and is the single most important analytical point in this package.

---

## 3. Segment A — Language Service Providers (LSPs)

**Who.** Translation companies and agency-side localization teams: 5–200 staff, managing freelance benches, bidding on tenders, delivering to end clients. They buy tools; they also *are* the supplier whose evidence is being questioned.

### A1. Quality disputes the provider cannot resolve on evidence
- **Evidence strength: B.** S56 (guidance): on a disputed delivery, the provider must first "make sure the version of the translation that the client has revised is the one that you delivered… run a blackline… It is not impossible for changes to have been made to your translation **once it leaves you** before the client starts the review process." Corroborated by S57 (vague complaints, no revised file supplied) and S58 (defects alleged "only after delivery… after the translation has been put to use").
- **The problem, stated precisely:** the dispute is about **which artefact is under review** and **whose standard applies**, not primarily about whether the translation is good. The first is an integrity question; the second is a governance question.
- **What the market does today:** blackline comparison of the returned file against the delivered file (S56); demand a fully revised file or disregard the complaint (S57); commission an independent reviewer (S57); offer a discount and a promise (S55).
- **Caution (E):** S58 and S57 frame this partly as client bad faith over payment. That framing is a freelancer grievance; it is real to the people experiencing it and it is not evidence about buyers generally.

### A2. Reviewer inconsistency / calibration
- **Evidence strength: B for the problem; C for the demand.**
- **Problem:** S1 (38% shared error annotation between two expert reviewers), S2 (reviewer strictness and consistency measurable and variable; expertise itself biases peer review), S3 (small samples make annotation unreliable; "Do not mistake decimal precision for linguistic precision"), S4 (single-reviewer CI ~25%).
- **Demand (weaker):** S35 and S37 tell providers to track κ; S36 describes calibration sessions and adjudication authority. These are **supply-side** sources — consultants and vendors telling LSPs to do this. **We found no procurement document, RFP guidance, or buyer statement in the register that asks an LSP to demonstrate inter-rater agreement.** That absence is a finding (`01` §4.4).
- **What the market does today:** calibration sessions, double-blind sampling, adjudication by a senior reviewer or SME (S36); "systematic validation of all marks… with a limited number of validators checking all evaluation results for consistency" (S17 — the European Parliament doing exactly this internally).
- **Interpretation (Medium):** calibration is becoming **professional hygiene** rather than a differentiator. Providers who cannot show it will increasingly look amateur; providers who can show it will not thereby win work, because buyers are not asking yet.

### A3. Traceability and the inability to prove quality compliance to a buyer or auditor
- **Evidence strength: A (for the requirement) / B (for the failure).**
- **Requirement:** ISO 17100 requires documented information for in-scope processes; auditors sample project files (S6, S7, S11, S43, S44). S7's formulation is the sharpest available statement of the commercial gap: "The project file must show that required activities happened, **not simply that they were supposed to happen**", and evidence must be "authentic and attributable — an undated spreadsheet with unclear authorship is weaker than a controlled record tied to a named process owner."
- **Failure:** S6 lists as a *common audit finding* that "revision records are not maintained… the organisation cannot demonstrate that revision was completed for a given project because no record was kept." S44 notes auditors expand the sample when "only exceptional or hand-picked records are provided." S33 (LSP competitor): "a certification is an audit that happened at a point in time. **The gap between the system on paper and the execution in practice is where quality drifts.**"
- **What the market does today:** competence files, job assignment records, revision sign-off in the engagement file (S11); project cards holding glossaries, workflows and vendor lists (S54); spreadsheets (S30: "running spreadsheets alongside their CAT tool just to track basic project info").
- **This is Phase 29's strongest single demand signal.** It is mandated, it is auditable, and the observed failure mode is *record-keeping*, which is precisely a software problem.

### A4. TM and termbase governance across a freelance bench
- **Evidence strength: B.**
- **Problem:** S50 (LSP): "inappropriate use of translation technology… where significant volumes of translation have been undertaken previously — if the new translation uses different terminology… **this can be perceived as poor quality even if there is nothing grammatically wrong**." S33: "The same terminology error showing up across multiple deliveries. The same feedback being given, acknowledged, and then appearing again two months later." S29 (practitioner): "Crowdin isn't great on the terminology side… works more as a traditional glossary than a true TB."
- **Ownership angle:** S12 (RFP guidance): TM and glossaries "should belong to your company and be delivered in standard formats on request"; S33: "If the vendor owns the TM, switching later gets expensive." **This is a lock-in mechanism working against incumbents, and it is a buyer-stated concern (B, one interested source, corroborated by S12).**
- **What the market does today:** TB sharing across vendors, vendor scorecards, automated term enforcement (S34, S23, S25).

### A5. Subcontractor / vendor oversight
- **Evidence strength: B.**
- **Problem:** S54 (LSP operations): "**An incomplete picture of the quality of work of vendors is the reason for mistakes in workflows and recommended vendor lists**"; vendor statuses (main/backup/candidate/reject) maintained per content type; quality calls held after "new and dramatic client complaints." S34: "Vendor scorecards that track turnaround time, error rate, and rework requests per vendor" sold as a category feature. S27 shows XTM assessing "**4th Party Subcontractor**" risk contractually.
- **Caution (E):** S34 is a vendor listicle selling exactly this feature set, which tells us it is *sold*, not that it is *bought*. Independent buyer-side confirmation is absent from the register.

### A6. Procurement/tender readiness
- **Evidence strength: A.**
- **Problem:** LSPs sell into procurement that gates on certifications and documented process. S14 (tender summary): agencies must evidence ISO 17100, three comparable references in three years, minimum turnover €200k–€1M, documented CAT workflow, "quality control process evidence including revision workflow, error management, and client complaint handling procedure." S16 shows the buyer's quality coordinator must hold ISO 17100 + degree + QA experience.
- **Implication for VeritasCAT:** the LSP's binding constraint in procurement is **the LSP's own certification**, not its tooling. No tender in the register asks a bidder to supply machine-verifiable delivery evidence. **This is the decisive negative finding for the attestation thesis** (`03` §4.1).

---

## 4. Segment B — Institutional translation units

**Who.** In-house language services of public bodies, EU institutions and national administrations; university and hospital translation units; ministries; courts and registries.

### B1. Proving quality compliance upward, on the buyer's own instrument
- **Evidence strength: A — the highest in this package.**
- **S15 (Council of Europe, published call for tenders, 2023):**
  - Deliverables must be usable "**as they stand, upon delivery, without any further revision, review and/or correction by the Council**".
  - The tenderer submits "a Technical tender detailing quality assurance and confidentiality measures" — **20% of a 70%-quality / 30%-price evaluation**.
  - "**Acceptance of the deliverables** — Any translated text will be assessed for conformity with the Contract by the Council **on the basis of a Standard Quality Control Form**. If a translation is sent back… the formal acceptance of the deliverable(s) will be suspended."
  - Penalties: unusable = **100% of payment refused**; partly unusable = up to 50%; inadequate terminology = penalised.
  - "**The Council of Europe shall supply evidence** that the quality of the translation service provided is unsatisfactory."
  - "Any failure to comply with the declared methods and quality level **found by the Council**… may be considered a breach… and may lead to termination."
- **S16 (European Commission DGT, TRAD23 briefing):**
  - Quality rating 0–100%; 100% = "usable as it stands on delivery… ready for publication without any further intervention."
  - "**Quality rating < 20.0%: price reduction of 80%.**"
  - Pass page = ≥70%. "**Share of PASS pages < 85.0%: price reduction — 1st time 15%; 2nd time within 9 months 30%; 3rd time within 9 months 50% + termination.**"
  - Award formula **(NQ × 0.7) + (NP × 0.3)**; linguistic test ~4 pages (pass 56/80); project-management test (pass 14/20).
- **Reading (High confidence).** In institutional procurement the **buyer owns the instrument, computes the score, applies the penalty, and controls the remedy.** The provider's role is to *submit to* verification, not to *issue* it. A provider-signed attestation is therefore, at best, an input to a process the buyer has already built. This does not make attestation worthless — it makes it **supplementary**, and it means the commercial framing "prove it to your client" is aimed at the wrong party in this segment.

### B2. Sampling is not assurance — the buyer knows
- **Evidence strength: A/B.**
- **S17:** DGT revises "a **10 per cent sample**… its result which is based on a 10 per cent spot check **does not guarantee the intrinsic quality of the entire text**." S16's own scheme is sample-based (evaluated pages vs pages delivered).
- **Consequence:** the institutional buyer has already reasoned about this and responded with **statistical and administrative** machinery (monthly performance assessment, dynamic ranking, penalty escalation), not with cryptographic machinery. Any product claim that "spot-checks don't prove quality, we do" is arguing against a problem the buyer has already solved to their own satisfaction — **and would be a claim about the buyer's incompetence, which is a poor sales posture.**
- **This is a significant correction to Phase 28**, which treated sampling-vs-assurance as an unaddressed market gap.

### B3. Severity boundaries drift; the buyer built adjudication internally
- **Evidence strength: A/B.**
- **S17:** evaluation challenges include "sharing practices across languages on **where to draw the line between the two severity levels**"; as a result the institution introduced "systematic *validation* of all marks… with a limited number of validators checking all evaluation results for consistency (but not re-doing the evaluations)."
- **Reading (Medium-High).** A large institutional buyer independently invented the adjudication/validation function Phase 28 proposed to sell. They built it because they needed it. That is **proof the problem is real and proof the buyer is capable of solving it without a vendor**. Selling adjudication to such a buyer requires a reason their internal validators are insufficient — Phase 29 found none in the register.

### B4. Identity, security and confidentiality as preconditions
- **Evidence strength: A.**
- **S15:** confidentiality measures are part of the 20% scored technical tender; subcontractor disclosure is required ("specifically if the Provider intends to resort to [subcontractors]"). **S8:** "security/privacy packs." **S13:** PII/CUI handling, cleared linguists, background checks for US federal work. **S39:** BAA, subprocessor list, right-to-audit, AES-256, TLS 1.2+, RBAC, "request scanned certificate copies with the auditor's name and audit date."
- **Reading (High).** Before a conversation about evidence of quality can begin, the vendor must clear an identity/security screen. VeritasCAT's position here is weak (`01` §4.8, `09`).

### B5. Audit and reporting obligations
- **Evidence strength: B.**
- **S12:** "regular reporting on volume, spend, and quality"; "what happens when a translation does not meet the agreed standard". **S17/S16:** monthly performance assessment is the reporting cadence. **S44:** internal audit sampling and traceability.
- **Reading.** Reporting demand is real and **boringly conventional**. Nothing in the register suggests a market for cryptographically reproducible reports.

---

## 5. Segment C — Corporate localization teams

Phase 28 excluded this segment. Phase 29 re-examined that exclusion rather than inheriting it.

### C1. What the evidence says about their problems
- **Evidence strength: C/D, and structurally different from A and B.**
- S33 (LSP selling against large vendors): their "most common complaint" from clients leaving larger vendors is "**inconsistency**" — the same terminology error across deliveries, "the same feedback being given, acknowledged, and then appearing again two months later."
- S29/S30/S31 (forums): complaints are **cost, licence models, bugginess, fragmentation, integrations** — "separate tools for CAT work, project management, invoicing, client comms, quality assurance"; "running spreadsheets alongside their CAT tool."
- S32 (analyst): corporate demand is framed as **orchestration** and end-to-end integration, not verification.
- S26/S25 (Phrase, Smartling): the corporate-facing pitch is **AI velocity with governance guardrails** — automate more, log every decision, publish faster. Not "prove delivery".
- S60 (consumer research via trade press): **65% of consumers prefer content in their language "even when the translation is imperfect"** — i.e. the corporate buyer's *end customer* tolerates imperfection, which weakens a premium-assurance business case aimed at mass market content.
- S61 (aggregator; **Low confidence**): Zendesk CX Trends 2026 — "95% expect an explanation when AI makes decisions that affect them." Relevant to explainability, not to delivery attestation.

### C2. Phase 29's judgement on excluding Segment C
**Phase 28's exclusion was directionally right, and Phase 29 strengthens the reasoning — but for a different reason than Phase 28 gave.**

Phase 28 excluded corporate teams because their problems (velocity, integrations, cost) are not evidence problems. Phase 29's evidence supports that, and adds two sharper reasons:

1. **Their evaluation standard is their own market's**, not a contract. A corporate localization lead is judged on launch time, cost per word and whether the German site reads well — not on whether a revision record exists. S51 makes this explicit from the provider side: "If the client has their own QA process, it will be important that their QA assessment is **mirrored**." The buyer's instrument is commercial outcome.
2. **Competitive reality.** The corporate segment is where Phrase, Smartling, Lokalise, Crowdin and Smartcat are all spending their marketing, with certifications VeritasCAT lacks and integrations VeritasCAT does not have (`01` §4.8). Entering it is a frontal assault with no asymmetric advantage.

**However — one corporate sub-segment is not excluded, and Phase 28 missed it.** Companies in **regulated content** (legal, life sciences, financial disclosures, medical devices) face the *same* ISO 17100 / audit-evidence problem as Segment B, because their own regulators and auditors ask them to demonstrate controlled translation. S38 and S39 describe this demand from the supplier side in detail (hash per stage, QA records with reviewer identity and disposition, "producible on demand if opposing counsel or a court challenges"). This is best treated as **Segment B-adjacent** (an institutional-style unit inside a commercial entity), not as Segment C. It is named here, flagged as **Unvalidated hypothesis** with respect to size and buying behaviour, and it is the segment most likely to want what VeritasCAT actually records — which is why it appears in `05` and `06` rather than being discarded.

---

## 6. Cross-segment problem ranking (by evidence strength, not by opportunity size)

Ordered by how well the *problem* is evidenced. **This is not a priority order for the product** — priority is decided in `10`, and commercial attractiveness is assessed in `06`.

| Rank | Problem | Evidence strength | Why it ranks here |
|---|---|---|---|
| 1 | Cannot demonstrate that required process steps happened, to an auditor or a client | **A** | Mandated by ISO 17100; sampled by auditors; the *failure mode is record-keeping*; and it is a software problem. |
| 2 | Procurement gates: certification, security posture, identity | **A** | Specified in published tenders; binary pass/fail; currently unfavourable to VeritasCAT. |
| 3 | Reviewer inconsistency undermining quality data | **B (problem) / C (demand)** | Severe and well researched; demand signal is supply-side only. |
| 4 | Disputes about which artefact was delivered / which standard applies | **B** | Real, documented, and *partly* an integrity problem — the only one attestation partly addresses. |
| 5 | TM/termbase governance and lock-in across vendors | **B** | Buyer-stated (via RFP guidance); a switching barrier that helps incumbents. |
| 6 | Subcontractor oversight | **B/C** | Sold as a category feature; buyer-side confirmation thin. |
| 7 | Deadline compliance under contract | **A** | Scored in tenders (S16); problem clearly real; already solved by buyers' own scoring. |
| 8 | Reproducible/cryptographic reporting | **E (nil found)** | No demand signal in any source reviewed. |
| 9 | Signed delivery attestation as a *purchase criterion* | **4/Unknown** | Two providers sell it (S41, S42); no buyer document in the register asks for it. |

**Read ranks 1 and 4 together.** They are adjacent but not the same, and the difference is the whole of `03`: rank 1 asks *"did we do the right things, and can you show it?"*; rank 4 asks *"is the thing you are holding the thing I sent?"* VeritasCAT answers both. The market demonstrably pays for the first (**A**). Nothing in the register shows it pays for the second as a distinct purchase (**state 4/Unknown**).

---

## 7. What remains genuinely unknown after this research

Stated so that no later document fills these by assumption:

1. **Whether any buyer has ever asked for, or paid for, cryptographic delivery verification.** Two suppliers offer it; no demand document mentions it. **Unknown.**
2. **How frequently quality disputes are actually about artefact integrity versus preference.** Sources describe the integrity problem as a *precaution* ("it is not impossible for changes to have been made"), never as a common occurrence. **Unknown**, and the precaution framing suggests it is rare.
3. **Whether institutional buyers would accept a provider-issued attestation as evidence in place of their own test.** S15 and S16 suggest not. **Unknown, leaning negative (Inference).**
4. **Whether LSPs would pay for calibration tooling.** No willingness-to-pay evidence exists in any source we reviewed. See `06` §5 and `09` §4. **Unknown.**
5. **The size, budget and buying process of any of these segments for a tool of this kind.** No usable public data. **Unknown — and Phase 29 will not estimate it.**

---

## 8. Direct corrections to Phase 28 arising from this document

| Phase 28 position | Phase 29 finding | Effect |
|---|---|---|
| R1 risk: "'evidence' may be unoccupied because it is unwanted" — to be resolved by 10 interviews. | Interviews are not available. Public evidence partially resolves it: **one class of evidence is clearly wanted (ISO 17100 compliance records, A), and a different class is unsupported (cryptographic delivery proof, state 4/Unknown).** | R1 is **narrowed, not closed.** See `03` §4 and `09` §2. |
| "Sampling vs assurance" is an unaddressed gap. | **Contradicted.** S15/S16/S17 show buyers own the sampling instrument and have already reasoned about its limits. | Gap claim withdrawn. |
| Institutional buyers have no adjudication mechanism. | **Contradicted.** S17 documents DGT/EP running internal validation of all marks. | "Adjudication" is not a greenfield opportunity in Segment B. |
| Phrase owns "governance/auditable". | **Confirmed and understated.** S25/S26 show governance, audit trail, MQM 2.0 scoring, certifications and 200+ integrations as a repeated, certification-backed narrative. | Win condition must be narrower than "governance". |
| Reviewer calibration/κ is a lead differentiator. | Problem is severe (A/B); **demand signal is absent (C)**. | Demote to technical-detail / credibility feature. |
| Segments = LSPs + institutional units; corporate excluded. | Exclusion holds, **with one addition**: regulated-content corporate teams behave like institutional units and are the likeliest fit. **Unvalidated hypothesis.** | Segment model refined, not overturned. |
