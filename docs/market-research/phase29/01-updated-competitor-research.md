# 01 — Updated Competitor Research and the Five-State Availability Taxonomy

**Phase 29 · research date 2026-10-27 · supersedes the capability *method* of Phase 28; does not supersede its history.**

---

## 1. What Phase 29 changed about how competitor capability is assessed

Phase 28 built a matrix (its doc `03`) using four marks: `Y` (available), `Y*` (available with caveat), `—` (not available), `?` (unknown). That matrix was assembled from **twelve vendor homepages fetched on a single day**.

Phase 29 treats that method as unsound for the question now being asked, for three reasons.

**(a) A homepage is the weakest available evidence class.** It is written to create an impression, it changes, and it omits far more than it states. A homepage that does not mention reviewer arbitration does not establish that arbitration is absent — the vendor may document it in a help centre, gate it to an enterprise tier, or ship it under a different name. Phase 28's `—` marks therefore conflated "we did not see it" with "it does not exist". Under the standing prohibition against treating marketing language as proof of implementation, the converse also holds: *absence from marketing is not proof of absence*.

**(b) The four marks do not separate "documented" from "tested".** That distinction is the whole basis on which Phase 29 is asked to judge whether a differentiator is real. `Y` covers both "I read the help centre page" and "I used the product", which are very different claims.

**(c) The specific differentiators Phase 29 must stress-test live in help centres and procurement documents, not on homepages.** Smartling's arbitration workflow, XTM's segregation-of-duties commitment and the Council of Europe's acceptance clause are all invisible from a homepage. Re-fetching the same twelve homepages would have restated Phase 28's blind spot with a newer date.

**What Phase 29 therefore did instead.** It shifted the retrieval budget from homepages to three evidence classes that can actually settle the question:

1. **Vendor product documentation** (S19–S24, S27) — documents the vendor maintains for its own customers, describing workflows and constraints. Stronger than marketing, weaker than testing.
2. **Primary procurement documents** (S15, S16) — the buyer's own published requirements, scoring model and penalty schedule. The strongest class in the register.
3. **Standards-audit advisory and professional practice literature** (S6–S11, S35–S37, S43–S44) — what the market *teaches* buyers and providers to expect.

**What that costs us.** We did not re-fetch the twelve homepages on 2026-10-27, so Phase 29 cannot state "as of this date, Trados' homepage leads with X". Any competitor homepage claim in this package is inherited from Phase 28's 2026-10-27 fetch and is marked as such. This is a real limitation and it is recorded in `09` as a residual risk. It is a deliberate trade: forty-eight weaker data points would not have answered the question that twelve stronger ones begin to.

---

## 2. The five-state availability taxonomy

Every capability judgement in Phase 29 uses exactly one of these five states. They replace `Y / Y* / — / ?` entirely; the old marks do not appear anywhere in this package.

| State | Definition | What would move it up | Typical evidence |
|---|---|---|---|
| **1. Confirmed available** | We directly observed the capability operating, whether in our own system or a third party's, under conditions we controlled. | — | Direct execution. **In Phase 29 this is used only for VeritasCAT itself, from code and tests.** No competitor reaches this state, because no competitor was tested. |
| **2. Documented but not independently tested** | The vendor publishes product documentation (help centre, admin guide, API reference, security programme) describing the behaviour concretely enough to be actionable, and we did not test it. | A trial, a demo, or a reference call. | S19–S24, S27. |
| **3. Advertised but insufficiently documented** | A marketing page, blog, listicle or sales claim asserts the capability; no product documentation or artefact we could find describes how it works. | Product documentation. | Homepages, category pages, SEO "questions" pages. |
| **4. Not found in reviewed public sources** | We searched and found nothing. **This is not a claim of absence.** | Anything in states 2 or 3. | Our search, recorded. |
| **5. Unknown** | The question cannot be answered from public sources at all, or is not well-posed (e.g. it depends on contract terms), or our coverage was too thin to search meaningfully. | Better sources or a narrower question. | — |

**Two disciplines that follow from this taxonomy, and are enforced throughout:**

- **State 4 never becomes "we do better".** "Not found in reviewed public sources" is a statement about our search, not about their product. It may support a *question* to a buyer ("ask them how they do X"), never a comparative claim on a website.
- **State 3 never becomes state 2 by repetition.** A claim repeated across a vendor's blog, its SEO pages and a third-party listicle is still one unverified claim. Several of the most confident-sounding statements in this register are state 3 (e.g. S34's characterisation of competitors' vendor scorecards).

---

## 3. The twelve named competitors: what Phase 29 can and cannot say

Phase 28 covered twelve mandated competitors. Phase 29's honest position on each is set out below. "Evidence class" refers to the taxonomy above.

| Competitor | What Phase 29 verified with a dated source | Evidence class | What we still cannot say |
|---|---|---|---|
| **RWS / Trados** | Nothing new. Phase 28 homepage observation stands (2026-10-27); pricing anchors Go £24/mo, Freelance £34/mo, Ultimate £45.72/mo, word-metered. Analyst framing (S32) places it in TMS/CAT with a large enterprise and freelance footprint. | 3 (pricing is a published price list — closer to 2) | Whether the enterprise tier supports reviewer agreement measurement, adjudication records or signed delivery. Not found in reviewed sources; **not** established as absent. |
| **Smartcat** | Nothing new on capability. Pricing "from $1,200/yr" (Phase 28) productises SLA per tier — i.e. **SLA is a commercial tier, not a differentiator**. | 3 | Its quality-evaluation depth. Its marketplace model (S32, S27-adjacent commentary) makes quality attribution to a *named* linguist structurally harder — an **inference**, not a finding. |
| **XTM International** | **Substantially new (S27).** Public security programme: ISO 27001 certified, annual external pen test, RBAC/least privilege, and **§7.5/§10.5 Segregation of Duties explicitly implemented as an organisational control**, with a customer regulatory-audit cooperation clause and 4th-party subcontractor risk assessment. | **2** for organisational SOD and audit cooperation. | Whether SOP is *enforced in product* (translator ≠ reviewer per job). Security programme covers XTM Group's own operations, not product behaviour. |
| **Phrase** | **Substantially new (S25, S26).** QPS scored 0–100 against **MQM 2.0**; configurable thresholds auto-approve/lock above threshold and route below it; "every decision is logged… which engine, which score, which rule, which reviewer"; "full audit trail and reporting"; ISO 27001 + SOC 2 Type 2 + GDPR, US/EU residency, SSO, 99.9% uptime; 200+ integrations. | **2** for MQM 2.0 scoring, thresholds, audit trail and reporting — product pages plus a dedicated QPS page describing mechanism. Certifications are verifiable claims (state 2). | Whether its "audit trail" is exportable to a client, cryptographically protected, or covers reviewer agreement. Nothing found on signed delivery. |
| **TransPerfect / GlobalLink** | Nothing new. Phase 28 homepage only. | 3 | Anything about quality-evidence features. Note TransPerfect acquired Wordbee (S30 comment) — vendor consolidation continuing; **unverified beyond a Reddit remark, treat as Low confidence**. |
| **memoQ** | Nothing new. Phase 28 homepage; S34 lists "from $252.08/mo". | 3 | Quality-evidence depth. S29/s30 community commentary consistently praises it for CAT depth and TM/TB, and complains about storage upsells — **supplementary only**. |
| **Smartling** | **Most substantially new (S19–S24).** MQM-compatible schemas with configurable severity weights and Acceptable Penalty Points; raw **and calibrated** quality scores; a **documented arbitration workflow** where translators dispute findings and reviewers/managers accept or reject, "tracked at the string level"; three reports including **Errors & Arbitration** and **Error Density** (the latter explicitly "useful for reviewing vendor agreements and SLAs"); automated checks for glossary/tag/placeholder/punctuation/number/length; automated sampling rules; an AI LQA agent that "tends to score more strictly" and which the vendor says should not be the sole method. | **2** across the board — product documentation, not marketing. | Whether arbitration is available on all tiers; whether calibration means inter-rater (κ) or scale transform (**it appears to mean the latter — a scale transform, not reviewer agreement — an inference from S19's definition and S3's terminology**); whether reports are client-facing or provider-facing. |
| **Crowdin** | Nothing new. Phase 28 homepage + "100+ formats". S29 remarks "not great on the terminology side… more as a traditional glossary than a true TB" (supplementary, Low confidence). | 3 | Any quality-evidence capability. |
| **Lokalise** | Nothing new. Phase 28: $149/$379/$1,049/mo with **SSO and audit logs Enterprise-only** — the commercially important detail: **audit logs are a paid tier feature, i.e. buyers already pay for evidence-adjacent capability.** | 3 (pricing published = stronger) | Quality evaluation depth. S34 claims Lokalise has "thinner" vendor scorecards/SLA tracking — competitor's assertion, **state 3, not adopted**. |
| **Wordfast** | Nothing new. | 3 | — |
| **Across** | Nothing new. | 3 | — |
| **Matecat** | Nothing new. Free. Note S2: Matecat's evaluation data already supports weighted error-point scoring (EPT) used in published research. | 3 | — |

### 3.1 The pattern that actually matters

Across the twelve, Phase 29 found **no competitor documented as offering client-side cryptographic verification of a delivered artefact (state 4 for all twelve)**, and **four independent commercial providers outside the twelve already marketing exactly that** (S41, S42 — hash/ledger verification shipped; S38, S39 — hash-per-stage chain-of-custody described as a service standard).

That combination is the key competitive finding of this document, and it is not the one Phase 28 expected. The pattern is:

> **The capability is not unique to VeritasCAT. It is being sold by small providers, in the most compliance-sensitive verticals, and — on the evidence available — it has not become a category, a purchase criterion, or something the twelve major platforms document.**

An inference follows, and it must be labelled as one: signed delivery verification appears to be a **niche differentiator for a small number of specialist providers serving legal/sworn translation**, not a mainstream platform capability and not (from S15/S16/S62) a procurement requirement. Whether that is an opportunity (unserved mainstream demand) or a warning (a feature that specialists adopt and buyers ignore) is the question `03` and `05` exist to answer. Phase 29 does not assume either.

---

## 4. Feature-by-feature availability: the eight proposed differentiators

The eight differentiators are Phase 28's, not ours. For each, this table records competitor availability using the five states, and — separately — the evidence for **whether buyers are asking for it**. The second column is the one that decides commercial value, and it is frequently the weaker of the two.

### 4.1 Signed delivery attestation + independent client verification

| Who | State | Basis |
|---|---|---|
| The twelve majors (RWS, Smartcat, XTM, Phrase, TransPerfect, memoQ, Smartling, Crowdin, Lokalise, Wordfast, Across, Matecat) | **4 — not found in reviewed public sources** | No product documentation among S19–S27 or Phase 28's homepage captures describes client-side verification of a delivered package against a published key. |
| Specialist legal/sworn providers | **3 — advertised, insufficiently documented** | S41 (QR + registry ID + hash validator; "INTEGRITY ALERT" on mismatch; white-labelled portal). S42 (hash on immutable ledger, online validation "in seconds"). |
| Regulated-vertical LSP service standards | **3** | S38 ("cryptographic hashes of source and target files at each stage"), S39 ("SHA-256 hash… log the hash, reviewer identities, timestamps, and approval chain in an immutable audit record"). |
| **Buyer demand evidence** | **Weak, and partly contrary** | S15 (Council of Europe) specifies buyer-operated acceptance against a form. S16 (DGT) specifies a buyer-computed quality rating and a buyer-run penalty curve. S62 records that neither procurement document mentions cryptographic verification. Conversely S56 documents the *problem* attestation solves (you cannot resolve a dispute unless you can prove the reviewed artefact is the delivered artefact), and S46/S48 describe the existing human mechanism (a signed certificate naming a reachable person). |

**Reading.** No competitor among the twelve is documented as doing this — state 4, which is *not* a uniqueness claim. Small specialists already ship a version of it. The buyer-side evidence is the problem: the two primary procurement documents in the register both put verification in the *buyer's* hands, computed by the *buyer*, with contractual penalties attached. That is an architecture in which a provider-issued cryptographic attestation is at best supplementary. This is stress-tested in `03` §4.

### 4.2 Deterministic QA gates that block export

| Who | State | Basis |
|---|---|---|
| Smartling | **2** | S23: automated checks for glossary violations, placeholder mismatch, HTML tags, punctuation, number formatting, length constraints, running "on every segment, at full volume"; S26-adjacent quality checks with "severity levels… high-severity check failures can block saving or submission, which helps prevent predictable issues from reaching late-stage review" (S24 context). |
| Phrase | **2** | S25: "Automated QA checks in the TMS editor… catch the objective errors a score should never have to debate: terminology that breaks the termbase, missing or broken tags and placeholders, length overruns in UI." |
| Crowdin, Lokalise, memoQ, Trados, XTM, Smartcat | **3** | Phase 28 homepages reference QA/quality checks; S29–S31 community commentary treats QA checks as expected. No documentation reviewed describing *hard-blocking* export. |
| Matecat, Wordfast, Across | **5** | Not investigated to a standard that permits a state-4 claim. |
| **Buyer demand evidence** | **Strong** | S12 (RFP should ask "which checks were run, which warnings were overridden, who approved the overrides, and whether the QA report covers the final exported file"), S9 ("show me the query log"), S7 (project file must show activities happened). Automated QA is universally expected; the *override log* is the part buyers ask for. |

**Reading.** Deterministic QA is **table stakes, not differentiation (High confidence)**. Phase 28's own matrix already showed most of the field with some QA. The defensible sliver is narrower than "we have QA gates": it is that **the gate is non-disableable for hard structural faults and the override is attributable** — which is a claim about *records*, not about checks. Note S34: "LQA sampling and reviewer sign-off" are being marketed as standard category features.

### 4.3 MQM scoring + adjudication

| Who | State | Basis |
|---|---|---|
| Smartling | **2 — and this is the critical finding** | S19: MQM-compatible schemas, four severity weights, configurable Acceptable Penalty Points, raw + calibrated scores, **and a documented arbitration workflow** (dispute → reviewer/manager accept or reject → tracked at string level → visible in the Errors & Arbitration report), plus three reports. S20: default weights 25/5/1/0, four schema templates, weight sum ≤100. |
| Phrase | **2** | S25: QPS 0–100 against **MQM 2.0**, per-segment, threshold-driven routing, "keep the audit trail". S26: "which score, which rule, which reviewer". |
| Ollang, Edukatesg, and the advisory corpus | **3** | S35, S36, S37 teach MQM, severity weighting and adjudication to buyers as ordinary practice. These are not platform competitors but they normalise the vocabulary. |
| **Buyer demand evidence** | **Strong for MQM; strong for adjudication as a concept; unclear for a *productised adjudication record*** | S16/S17 show DGT independently built a validation layer to reconcile reviewer marks. S36 gives worked examples of adjudication authority. S12 asks how errors are measured and reported. |

**Reading.** Phase 28's proposition that MQM + adjudication is a differentiator **does not survive**. Two named platforms document MQM-compatible scoring; one documents arbitration explicitly. What is *not* documented anywhere we reviewed is a **cross-provider, client-inspectable adjudication record** — i.e. evidence of adjudication that travels with the delivery. That is a narrower and more defensible claim, and it is only defensible if it exists in our code (see `04` §3).

### 4.4 Reviewer calibration and inter-rater agreement (Cohen's κ)

| Who | State | Basis |
|---|---|---|
| Smartling | **2 — but likely a different meaning** | S19 offers a "Calibrated Quality Score". Per S3, calibration in MQM 2.0 means a **scale transform** to make thresholds interpretable, not inter-rater agreement. Inference, Medium confidence: Smartling's "calibrated" is not κ. |
| Phrase | **4** | No mention of inter-rater agreement found in S25/S26. |
| Consultancy/practice literature | **3** | S35: Cohen's κ, Fleiss' κ, thresholds (>0.80 strong, <0.60 rework), quarterly recalibration, "reviewer drift is real". S37: "inter-annotator agreement measurement (commonly using Cohen's kappa or Krippendorff's alpha)". S36: calibration sets built from real disagreement cases, adjudication authority. |
| **Buyer demand evidence** | **Mixed — and this is the most interesting split in the package** | **Demand-side:** S6, S7, S43 all describe buyers asking for revision records and audit evidence, but none we reviewed asks for κ. S35/S37 are *supply-side* voices telling providers to measure it. Meanwhile S1/S2/S3/S4 establish the *problem* is real and severe (38% shared error annotation; a single reviewer's CI as wide as 25%; below ~200 sentences measurement is not meaningful). |
| | | **Interpretation (Medium):** κ is a **real methodological problem with a thin public demand signal**. It is being professionalised by consultants, not requested in tenders. |

**Reading.** Reviewer calibration is the differentiator with the **largest gap between problem severity and observed buyer demand**. Phase 28 positioned it as a lead differentiator. Phase 29's evidence supports it as a **credibility/technical-detail feature** — the thing that makes an "evidence" claim honest — rather than as a headline. Assessed further in `03` §5 and `05`.

### 4.5 Governed workflow with segregation of duties

| Who | State | Basis |
|---|---|---|
| XTM | **2 for organisational SOD; 5 for product enforcement** | S27 §7.5/§10.5 publicly commit to segregation of duties as a control with least privilege and a regulatory-audit clause. Whether the product prevents translator-acting-as-own-reviewer is not established. |
| Phrase | **2** | S26: "custom workflow configuration"; role-based access and permissions; SSO/JIT. |
| Smartling, Smartcat, Lokalise, Crowdin, memoQ, Trados | **3** | Workflow configuration is universal in the category (S32 defines TMS as including project management; S34 lists routing and sign-off). |
| **Buyer demand evidence** | **Strong and specific** | ISO 17100 revision must be by a person other than the translator (S6, S10, S11); S9's buyer test is literally "who revised this file, what are that person's credentials"; S43 wants to know "whether review was completed"; S44 warns auditors expand the sample if only hand-picked records are offered. |

**Reading.** Segregation of duties is **mandated by the standard the market buys against (High confidence)**, which makes it the most *demand-validated* of the eight. It is also the least differentiated: workflow role separation is what every TMS does, and XTM has publicly committed to the control in writing. The defensible increment is not "we segregate duties" but "**we can prove, per delivery, that the translator and reviser were different people, with their qualifications and the revision record attached**" — a records claim again, and one that maps directly onto ISO 17100's documented-information requirement (S6, S7).

### 4.6 Business-calendar SLA

| Who | State | Basis |
|---|---|---|
| Smartcat | **3** | Phase 28: SLA productised per pricing tier. |
| Phrase | **3** | S26 asserts "99.9% uptime" and reporting on throughput; operational SLA in the platform sense. |
| Others | **3/4** | No documentation reviewed describing business-calendar-aware due-date computation (holidays, working exceptions). |
| **Buyer demand evidence** | **Moderate, indirect** | S15: deliverable suspension "for a maximum of 45 calendar days"; 20-calendar-day notification window — *calendar arithmetic matters contractually*. S16: "deadline compliance" is a scored quality requirement. S16 also states "agreed deadline (date and time) scrupulously respected". S14: delivery-time standards per lot. |

**Reading.** Business-calendar SLA is **operationally valuable and commercially quiet (Medium confidence)**. Procurement documents treat deadline compliance as a measured quality dimension, which validates the *problem*; nothing in the register suggests a buyer selects on holiday-aware scheduling. It belongs in a demo and in the technical narrative, not the headline. Note the asymmetry with 4.1: a buyer can *see* a deadline score on their own form, so they do not need our arithmetic — they need our delivery not to be late.

### 4.7 Reproducible, client-safe reporting

| Who | State | Basis |
|---|---|---|
| Smartling | **2** | S19/S24: LQA Dashboard, Errors & Arbitration, Error Density — the last "useful for reviewing vendor agreements and SLAs". |
| Phrase | **2** | S26: "full audit trail and reporting"; "Executives get visibility across cost, quality, and throughput". |
| XTM | **3** | S34 (competitor's assertion) that XTM serves LSP networks where "audit trails, workflow configurability, and compliance documentation matter"; **state 3, not adopted**. |
| Lokalise | **2 (as a paid tier)** | Phase 28: audit logs Enterprise-only. |
| **Buyer demand evidence** | **Strong** | S12: "regular reporting on volume, spend, and quality"; "document which workflow was used for each deliverable". S15: the buyer's Standard Quality Control Form is the reporting artefact. S17: DGT's monthly performance assessment. S34: "vendor scorecards" and "cost and margin visibility" sold as category-standard. |

**Reading.** Reporting is **the most commercially validated of the eight and the least differentiated (High confidence)**. Every platform reports. The phrase that might be defensible is **"client-safe"** — a report a provider can hand to its own customer without leaking other clients' data or internal margin — because that is a *tenant-boundary* claim, and tenant isolation is a real architectural property (see `04`). "Reproducible" (a snapshot hashes identically) is a genuine engineering property with, on this evidence, **no buyer-side demand signal at all**; it is a feature for auditors and for disputes, which is a subset of 4.1's market.

### 4.8 Enterprise identity, API and webhooks

| Who | State | Basis |
|---|---|---|
| Phrase | **2 + verifiable certification** | S26: SSO, JIT provisioning, RBAC, IP allowlisting, 2FA, SOC 2 Type 2, ISO 27001, GDPR, US/EU residency, 99.9% uptime, API/MCP, 200+ integrations. |
| Lokalise | **2 (tier-gated)** | Phase 28: SSO + audit logs Enterprise-only. |
| Smartling, Crowdin, Smartcat, XTM, memoQ, Trados, TransPerfect | **3** | SSO/API are universal in enterprise tiers; S27 documents XTM's ISO 27001 and RBAC. |
| **Buyer demand evidence** | **Very strong, and expressed as procurement gates** | S14: bidders must document CAT workflow; S8: "security/privacy packs" asking for certificate number, scope and expiry; S13: PII/CUI handling and cleared linguists for US federal; S39: BAA, subprocessor lists, right-to-audit, AES-256, TLS 1.2+, RBAC. S26/S27 show buyers can obtain SOC 2 / ISO 27001 from the incumbents. |

**Reading.** Enterprise identity, API and webhooks are **a procurement gate, not a differentiator (High confidence)**. This is the harshest finding for VeritasCAT: the demand is enormous and the *available supply* is certification-backed in a way VeritasCAT's is not (no SOC 2, no ISO 27001 — see `09`). In this dimension VeritasCAT is not weakly differentiated; it is **behind**, and no amount of quality-evidence positioning compensates in a procurement that screens on ISO 27001 first.

---

## 5. Summary: which of the eight survive contact with competitor evidence

| # | Differentiator | Competitor availability | Buyer demand evidence | Phase 28 verdict | **Phase 29 verdict** |
|---|---|---|---|---|---|
| 1 | Signed delivery attestation | State 4 for all twelve; **state 3 for specialists already selling it** | **Weak/contrary** — buyers verify themselves (S15/S16) | Lead differentiator | **Investigate before leading** (`03` §4). Not supportable as a headline on this evidence. |
| 2 | Deterministic QA gates | State 2 (Smartling, Phrase) | Strong but generic | Differentiator | **Table stakes.** Only the attributable override is defensible. |
| 3 | MQM + adjudication | **State 2 for both, incl. documented arbitration** | Strong for MQM; unclear for a portable adjudication record | Differentiator | **Not differentiated.** Reframe to *portable adjudication evidence*. |
| 4 | Reviewer calibration / κ | State 4 in platforms; **state 3 widely taught** | **Thin** — problem is real (S1–S4), demand is not observed | Lead differentiator | **Technical-detail feature**, strong for credibility. |
| 5 | Governed workflow + SOP | State 2 (XTM public commitment) | **Strongest** — ISO 17100 mandated | Differentiator | **Most demand-validated, least differentiated.** Win on the *record*, not the workflow. |
| 6 | Business-calendar SLA | State 3/4 | Moderate (deadline is scored) | Differentiator | **Supporting detail.** Demo material. |
| 7 | Reproducible client-safe reporting | State 2 (all majors report) | Strong for reporting; **nil for reproducibility** | Differentiator | **Reporting is table stakes; "client-safe" tenant boundary is the only defensible edge.** |
| 8 | Enterprise identity/API/webhooks | State 2, certification-backed | **Very strong — a gate** | Differentiator | **A gate VeritasCAT does not currently pass.** Not a differentiator; a prerequisite. |

**Net.** Of eight proposed differentiators, **two are table stakes, one is a competitive liability, and one (the headline) is unvalidated and partly contradicted by procurement evidence.** Three retain a defensible core, and in each case the defensible core is the same thing: **a record that travels with the delivery** — attributable revision, portable adjudication, tenant-safe client reporting. That convergence is the most useful finding in Phase 29, and `05` tests whether it is a market position or merely a true description of the software.
