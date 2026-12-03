# Phase 29 — Source Register

**Research window:** all public sources below were retrieved on **2026-10-27** (the Phase 29 research date), unless a different access date is stated inline.

**Supersedes nothing.** This register is additive to `docs/market-research/SOURCES.md` (Phase 28). Where the same source appears in both, Phase 29 records a *new* access date and states explicitly whether the earlier characterisation still holds. Phase 28's register is preserved unedited as history.

---

## 0. Method and evidence rules

### 0.1 Finding labels

Every finding in Phase 29 carries exactly one label. The labels are not decorative; they describe how much epistemic weight the claim can bear.

| Label | Meaning | May be used to… |
|---|---|---|
| **Verified fact** | Established by direct inspection of the repository (source, tests, schema, migrations) or by a primary document whose text we quote. | Assert capability, assert a requirement exists. |
| **Public-source observation** | Something a named source says, quoted or closely paraphrased, with date. We assert *that they say it*, not that it is true. | Describe competitor/vendor/market language. |
| **Evidence-supported interpretation** | Our reading of ≥2 independent sources pointing the same way. Reasoning is shown. | Recommend, prioritise. Must state confidence. |
| **Inference** | Our reasoning from one source or from general market structure without corroboration. | Provisional conclusions only. Must be labelled as such wherever it influences a recommendation. |
| **Unvalidated hypothesis** | Plausible, commercially consequential, and *not* supported by public evidence we could find. | Propose research. Never present as a fact or as a reason to build. |
| **Unknown** | We looked and found nothing usable, or the question is not publicly answerable. | State the gap explicitly. Never fill it by assumption. |

### 0.2 Confidence levels

- **High** — primary document quoted directly, or repository code read directly, and no contrary evidence found.
- **Medium** — consistent across ≥2 secondary sources, or direct code evidence of *existence* but not of *operational use*.
- **Low** — single secondary source, vendor marketing, or reasoning only.

### 0.3 Deliberate exclusions (research-governance constraints)

Phase 29 was conducted under a documentation-only mandate. The following are **not** sources for this work, and their absence is a limitation to be read into every conclusion in this package:

- **No buyer interviews, no customer conversations, no sales-call notes.** None were conducted. None are simulated. No quote in this package is attributed to a real or composite buyer. Where Phase 28 recommended "10 interviews," Phase 29 does not pretend they happened — see `09-assumptions-risks-and-unvalidated-hypotheses.md` §2.
- **No competitor product testing.** We did not open a trial account, run a competitor's product, or verify any behaviour by experiment. Every competitor claim below is a statement about what the vendor *publishes*, not about what the software *does*. This is why the taxonomy (§1) has five states and not two.
- **No paywalled or membership-only research.** CSA Research, Nimdzi and similar syndicated reports are referenced only where a free summary states the finding. Their headline figures are treated as **Public-source observation** with the publisher's own bias noted, never as neutral market statistics.
- **No self-reported traffic, keyword volume, difficulty, or rank data.** No SEO tool was used. See `08-seo-and-content-opportunity.md` §1 for how keywords are therefore classified.
- **No access to live TMU/ANP or legacy VeritasCAT systems.** Capability statements rest solely on this repository.

### 0.4 Repository evidence

Code-level claims (labelled **Verified fact**) were produced by reading this checkout at base commit `5bf808e` on branch `arena/647d5234-vertias-cat-new`. Methods used and their known failure modes are recorded in `04-veritas-cat-capability-revalidation.md` §1.2 — notably that naive regex counting undercounts Python tuple constants and that AST parsing is required.

---

## 1. Peer-reviewed / preprint research

### S1 — Daems, Vandepitte, Hartsuiker & Macken (2013/2015), error-annotation agreement study
- **Title:** as reported in S2's literature review: a TQA study in which two expert translators annotated the same texts and only **38% of annotated errors were shared** between the two evaluations, requiring reconciliation.
- **Publisher:** reported second-hand in *A Bayesian approach to translators' reliability assessment* (S2).
- **URL:** https://arxiv.org/html/2203.07135.pdf
- **Publication date:** S2 posted 2022-03-30 (v2 2022-04-12); the underlying Daems study is 2013.
- **Accessed:** 2026-10-27.
- **Category:** academic research (secondary report of a primary study).
- **Claim supported:** Trained professional reviewers, annotating the same text against a defined metric, can agree on fewer than half of the errors they record. Reviewer disagreement is not a training defect at the margin; it is a structural property of error annotation on small samples.
- **Bias/limitations:** We did **not** read the Daems primary paper; the 38% figure reaches us via S2's summary. The sample is one study on one language pair. Do not generalise the exact percentage. **Treat the direction as High confidence aggregate, the figure as Low confidence.**

### S2 — *A Bayesian approach to translators' reliability assessment*
- **Publisher:** arXiv (Translated SRL dataset).
- **URL:** https://arxiv.org/html/2203.07135.pdf · abs: https://arxiv.org/abs/2203.07135v2
- **Publication date:** 2022-03-30 (v2 2022-04-12).
- **Accessed:** 2026-10-27.
- **Category:** preprint; authors affiliated with a commercial LSP (Translated SRL) whose production data is the corpus.
- **Claim supported:** Reviewer behaviour decomposes into a **strictness** offset (β_r) and a **consistency** variance (σ_r). Reviewer reliability "cannot be taken for granted even in the case of expert translators"; expertise can itself induce cognitive bias when reviewing a peer's work. Also documents that error-weighted scores (EPT) are computed from `MateCat` evaluation data — i.e. a mainstream CAT tool already produces this scoring.
- **Bias/limitations:** Commercial interest in a reviewer-analytics product; single LSP's data; MateCat-specific scoring. Its *model* is not a market-demand claim.

### S3 — *The Multi-Range Theory of Translation Quality Measurement* (MQM scoring models & SQC)
- **Publisher:** arXiv.
- **URLs:** https://arxiv.org/html/2405.16969v3 · https://arxiv.org/pdf/2405.16969 · https://arxiv.org/html/2405.16969v5
- **Publication date:** 2024-05-27 (v3 2024-05-31; v5 2025-12-26).
- **Accessed:** 2026-10-27.
- **Category:** preprint by an MQM-adjacent practitioner (Gladkoff).
- **Claim supported:** (a) Human TQE on small samples has **low inter-rater reliability**; below ~15–17 sentences quality "cannot be measured" by analytic methods; a credible sample is >200 sentences (~3,400 words). (b) Different tolerance thresholds and non-intuitive scales mean raw scores are "non-comparable" across content types; calibration exists to fix interpretation, not to fix agreement. (c) **The MQM Council published an extended MQM 2.0 scoring model in April 2024**, including a Linear Scoring Model with Calibration and the Acceptable Penalty Points (APP) construct. (d) "Do not mistake decimal precision for linguistic precision."
- **Bias/limitations:** Author is commercially invested in LQA methodology and consulting. The mathematics is checkable; the market claims are not.

### S4 — *Student's t-Distribution: On Measuring the Inter-Rater Reliability*
- **Publisher:** arXiv.
- **URL:** https://arxiv.org/pdf/2303.04526
- **Publication date:** 2023-03.
- **Accessed:** 2026-10-27.
- **Category:** preprint.
- **Claim supported:** A **single** reviewer measurement has a confidence interval "as wide as 25%"; a second independent measurement halves it to ~10%. In production, "there is no time or budget to validate the translation quality measurement even with the second reviewer." Automatic metrics repeat identically, which "creates an illusion of precision."
- **Bias/limitations:** Small experiment; author-affiliated methodology. Highly relevant to the commercial question because it describes the *actual production constraint* rather than best practice.

---

## 2. Standards and normative documents

### S5 — ISO 17100:2015, *Translation services — Requirements for translation services*
- **Publisher:** ISO (TC 37).
- **URL:** https://www.iso.org/standard/59149.html (superseding draft: https://www.iso.org/standard/89761.html — **ISO/AWI 17100**, i.e. a revision is in development)
- **Publication date:** 2015-05-01. Accessed: 2026-10-27.
- **Category:** primary standard (abstract only; full text is paywalled and was **not** read).
- **Claim supported (from ISO's own abstract):** the standard sets requirements for "core processes, resources, and other aspects necessary for the delivery of a quality translation service"; applying it lets a TSP "**demonstrate conformity**"; raw MT+post-editing is **out of scope** (covered by ISO 18587); interpreting is out of scope.
- **Bias/limitations:** **We read the abstract, not the standard.** All clause-level claims below (S6–S11) are second-hand from consultancies and LSPs, several of which sell ISO 17100 readiness services. Clause numbering cited by those sources (§5.3.3 revision, §7.5 documented information) should be treated as **Medium confidence**. The existence of an active revision (ISO/AWI 17100) is itself a finding: the 2015 text is being redrafted, so building a public claim on its clause structure carries forward risk.

### S6 — Audit Workshop, "What Is ISO 17100?"
- **URL:** https://auditworkshop.com/blog/what-is-iso-17100-translation-services-standard
- **Publication date:** 2026-07-08. Accessed: 2026-10-27.
- **Category:** consultant/blog (sells audit and ISO readiness services → bias toward emphasising auditability).
- **Claim supported:** Four production steps are mandatory-ish (translation, check, revision, verification); revision must be by a second person; **documented information** is required for every in-scope process; **common audit findings include "revision records are not maintained… the organisation cannot demonstrate that revision was completed for a given project because no record was kept."** Also: pre-production agreements are commonly informal (email) rather than documented specifications.
- **Bias/limitations:** Sells remediation. The *finding* that records are commonly missing is self-interested but corroborated by S7, S9 and S11.

### S7 — Translation Standards, "Guide to Translation Audit Evidence"
- **URL:** https://translationstandards.net/guide-to-translation-audit-evidence/13147/
- **Publication date:** 2026-05-09. Accessed: 2026-10-27.
- **Category:** specialist advisory site.
- **Claim supported:** "The project file must show that required activities happened, **not simply that they were supposed to happen**." Evidence must be "objective, traceable… **authentic and attributable**. An undated spreadsheet with unclear authorship is weaker than a controlled record tied to a named process owner." A final delivered file alone does not prove qualification review, revision or approval. A recurring failure is "inconsistency between procedure and practice."
- **Bias/limitations:** Advisory content. Extremely close in substance to what an evidence product would claim to provide — which is the central tension examined in `03`.

### S8 — SecureSlate, "ISO 17100 Certification: Who Needs It and When"
- **URL:** https://getsecureslate.com/blog/who-needs-iso-17100-certification
- **Publication date:** 2026-07-23. Accessed: 2026-10-27.
- **Category:** vendor blog (sells a compliance/security platform).
- **Claim supported:** "Enterprise or public **procurement** lists ISO 17100 as required or preferred"; common procurement triggers are "**RFP mandatory criteria: 'Must hold ISO 17100 certification'**", preferred criteria awarding "extra points", "supplier questionnaires asking for certificate number, scope, and expiry", and "security/privacy packs that also ask how confidential source files are handled." Clients "demand proof of mandatory revision, competence records, and confidentiality controls."
- **Bias/limitations:** Vendor with an interest in certification mattering. The *procurement* claim is independently corroborated by S12/S13/S14 and by the Council of Europe tender (S15).

### S9 — Techniwords, "ISO Standards for Translation: 17100, 18587 & More"
- **URL:** https://techniwords.us/resources/iso-standards-for-translation/
- **Publication date:** 2026-08-17. Accessed: 2026-10-27.
- **Category:** small LSP's buyer-education page. Notable because the LSP **states it is not certified** and distinguishes "following" from "certified".
- **Claim supported:** The single most useful passage in the whole register for our purposes: a buyer "can test it by asking process questions: **who revised this file, what are that person's credentials, show me the query log**." Also: "A standard can require that a second qualified linguist revises the file. It cannot require that the reviser knows what a torque converter does…"
- **Bias/limitations:** An LSP explaining why certification is not a guarantee — a position that happens to serve an uncertified LSP. Read as market *language*, which is what Phase 29 needs, rather than as fact about ISO.

### S10 — Tomedes, "What is ISO 17100 – and why does it matter"
- **URL:** https://www.tomedes.com/translator-hub/what-is-iso-17100-translation-standard
- **Publication date:** 2026-04-10. Accessed: 2026-10-27.
- **Category:** LSP marketing/education (bias: sells certified translation).
- **Claim supported:** Revision is "mandatory… not optional, not available as an upgrade, and **not waivable by the client**." Certification is verifiable: "ask the provider for their certificate, the issuing body, and the certification scope." Certified translation (a signed statement) is a different thing from ISO 17100 (a provider standard).
- **Bias/limitations:** Marketing, but the "ask for the certificate and the scope" pattern reflects a real, buyer-usable verification ritual — relevant to whether a *new* verification mechanism is needed.

### S11 — Othello International, "ISO 17100:2015 Certified Translation"
- **URL:** https://www.othellointernational.com/certifications/iso-17100/
- **Publication date:** 2026-07-25. Accessed: 2026-10-27.
- **Category:** LSP certification page (maximal incentive to describe auditable rigour).
- **Claim supported:** Describes the standard's production stages and the audit trail an auditor samples: "**translator competence records, supplier evaluation, internal-audit reports, management-review minutes, customer-feedback logs**"; surveillance audits annually, recertification every three years; "absence of documentation is itself a non-conformance."
- **Bias/limitations:** Marketing for a certification the firm holds. Do not treat as clause-accurate.

### S12 — Trusted Translations, "How to Write a Translation Services RFP for 2027"
- **URL:** https://www.trustedtranslations.com/blog/how-to-write-a-translation-services-rfp
- **Publication date:** 2026 (page states "for 2027"). Accessed: 2026-10-27.
- **Category:** LSP buyer-education (bias: an LSP teaching buyers to buy).
- **Claim supported:** An RFP "should ask for evidence": certifications (ISO 17100 / 9001 / 18587), process description (second-linguist review), linguist qualifications, **quality metrics — "how the vendor measures and reports errors, and what happens when a translation does not meet the agreed standard"**, terminology management, references. Also: **"Whether they can document which workflow was used for each deliverable"**; **ownership of TM and glossaries "should belong to your company"**; "quality remedies: how errors are reported and corrected, and at whose cost"; "regular reporting on volume, spend, and quality."
- **Bias/limitations:** One LSP's view of a good RFP. The specific asks are corroborated by the actual public tender in S15, which is what gives them weight.

### S13 — Trusted Translations, "GSA Schedule for Government Translation Services"
- **URL:** https://www.trustedtranslations.com/blog/gsa-schedule-translation-buyers-guide
- **Publication date:** 2026-07-20. Accessed: 2026-10-27.
- **Category:** LSP buyer-education.
- **Claim supported:** US federal buying runs through GSA Schedule SINs and task orders; agencies require "active GSA Schedule contract number and applicable SIN, verifiable on GSA eLibrary"; "ISO 17100 (translation services) or ISO 9001 are common benchmarks, **though not GSA requirements themselves**"; security vetting for PII/CUI; CPARS past-performance history.
- **Bias/limitations:** Secondary. The **negative** finding is the useful one: for US federal work the *gate* is the Schedule vehicle, not a quality-evidence artefact.

### S14 — Tendermetric, "Translation and Interpretation Tenders EU 2026"
- **URL:** https://tendermetric.com/insights/translation-interpretation-tenders-eu
- **Publication date:** 2026-06-13. Accessed: 2026-10-27.
- **Category:** tender-intelligence vendor (bias: sells tender monitoring, so over-states the volume and formality of tenders).
- **Claim supported:** EU institutional demand is procured as **framework contracts** (typically 4 years) with call-offs; per lot they define "quality control requirements (revision process, error classification)", delivery standards, pricing structure and format/CAT compatibility. Mandatory qualifications for agencies typically include "evidence of ISO 17100:2015 certification", references from 3 comparable contracts in 3 years, minimum turnover €200k–€1M, and documented CAT workflow.
- **Bias/limitations:** Secondary summarisation; no single named tender. Treated as **Medium confidence** because S15 is a primary example of the same pattern.

### S15 — Council of Europe, "Call for Tenders for the Provision of Translation Services 2023/AO/01"
- **URL:** https://rm.coe.int/finland-international-call-tor-fc-translators/1680a9bf5c
- **Publication date:** 2023-02-10 (page metadata). Accessed: 2026-10-27.
- **Category:** **primary procurement document** (contracting authority's own terms of reference). This is the strongest single source in the register.
- **Claim supported (verbatim from the document):**
  - Deliverables must be usable "as they stand, upon delivery, without any further revision, review and/or correction by the Council."
  - The tenderer must submit a **Technical tender detailing quality assurance and confidentiality measures** (worth **20%** of the quality score; quality is **70%** of award, price 30%).
  - **"5. Acceptance of the deliverables — Any translated text will be assessed for conformity with the Contract by the Council on the basis of a Standard Quality Control Form."** If sent back, "the formal acceptance of the deliverable(s) will be suspended."
  - Penalty schedule by defect class: unusable = 100% of payment refused; partly unusable = up to 50%; inadequate terminology = penalty.
  - "The Council of Europe shall supply evidence that the quality of the translation service provided is unsatisfactory."
  - "Any failure to comply with the declared methods and quality level found by the Council… may be considered a breach of the contract and may lead to the termination of the contract."
  - Further checks: provider notified within 20 calendar days; contract may be suspended up to 45 calendar days pending decision.
- **Bias/limitations:** One authority, one call, 2023 (not current-cycle). But it is a *published contractual instrument*, and it establishes the mechanism precisely: **the buyer operates the acceptance test, the buyer supplies the evidence, and the remedy is a contractual penalty keyed to the buyer's own form.**

### S16 — European Commission DGT, "TRAD23" info session (slides)
- **URL:** https://commission.europa.eu/system/files/2023-03/TRAD23-Info%20Session_0.pdf
- **Publication date:** 2023-03. Accessed: 2026-10-27.
- **Category:** **primary procurement/operational document** (the buyer's own briefing on its framework contract).
- **Claim supported (verbatim):** Quality rating 0–100%; 100% = "usable as it stands on delivery… ready for publication without any further intervention by DG Translation"; **"Quality rating < 20.0%: price reduction of 80%"**; a "pass page" is ≥70.0%; **"Share of PASS pages < 85.0%: price reduction — 1st time: 15%… 2nd time within 9 months: 30%… 3rd time within 9 months: 50% + termination."** Award = **(NQ × 0.7) + (NP × 0.3)**; linguistic test ca. 4 pages, pass score 56/80, project-management test 14/20. Quality coordinator must have ISO 17100 + degree + QA experience.
- **Bias/limitations:** Slides, 2023 — a previous generation of the framework (a newer TRAD cycle will exist). But this is the buyer publishing its own scoring model, penalty curve and ranking formula. Nothing in the register is more directly on point for the "who owns verification?" question.

### S17 — *Translating for EU institutions* (book chapter, ResearchGate copy)
- **URL:** https://www.researchgate.net/publication/365271546_Translating_for_EU_institutions
- **Publication date:** 2022-11-09. Accessed: 2026-10-27.
- **Category:** academic/secondary description of EU procurement.
- **Claim supported:** DGT revises "a **10 per cent sample** of each translation… assessed and marked using a five-grade scale"; the mark drives dynamic ranking and hence future assignment volume; **"its result which is based on a 10 per cent spot check does not guarantee the intrinsic quality of the entire text."** Evaluation challenges include "**sharing practices across languages on where to draw the line between the two severity levels**" and, consequently, the introduction of "systematic *validation* of all marks… with a limited number of validators checking all evaluation results for consistency."
- **Bias/limitations:** Secondary; describes the OMNIBUS-15 generation. **Extremely important**: it documents a large institutional buyer independently discovering (a) sampling ≠ assurance and (b) cross-reviewer severity drift requiring a validation layer — i.e. the buyer already built the adjudication function internally.

### S18 — LangSci Press, "Chapter 7: Evaluation of outsourced translations. State of play in the European Parliament"
- **URL:** https://langsci-press.org/catalog/view/181/1089/932-1
- **Publication date:** not stated on page. Accessed: 2026-10-27.
- **Category:** academic, open access.
- **Claim supported:** Confirms the 10% spot-check + five-grade marking + dynamic ranking mechanism, and the distinction between "low-relevance" and "high-relevance" errors, plus assessment of whether "the product delivery (including translation memories, etc.) is complete" and whether instructions, formatting and deadlines were met.
- **Bias/limitations:** Descriptive of a specific institution and period.

---

## 3. Vendor documentation (competitor capability — Phase 29 re-verification)

> **Standing caveat for this entire section:** Phase 27–29 governance forbids treating marketing language as proof of implementation. Everything here is **Public-source observation**: *the vendor publishes this*. It raises a feature to "Documented but not independently tested" at best. No vendor product was tested (§0.3).

### S19 — Smartling Help Center, "LQA: Overview"
- **URL:** https://help.smartling.com/hc/en-us/articles/1260806295070-Overview-of-Linguistic-Quality-Assurance-LQA (canonical: https://help.smartling.com/en-us/articles/16966088-lqa-overview)
- **Publication date:** page dated **2026-10-16** (Phase 28 did not access this page). Accessed: 2026-10-27.
- **Category:** **vendor product documentation** — the strongest class of competitor evidence available to us short of testing.
- **Claim supported, verbatim:**
  - LQA evaluates "against a defined schema of objective errors"; schemas are "MQM-compatible," with severity "neutral, minor, major, or critical."
  - **"After errors are recorded, translators can dispute them through a process called arbitration. Arbitration allows translators to provide context or justification for their translation choices, and reviewers or managers can then accept or reject the dispute. This back-and-forth is tracked at the string level and is visible in the LQA Errors & Arbitration report."**
  - Reports: **LQA Dashboard**, **LQA Errors & Arbitration Report**, **LQA Error Density Report** ("Useful for reviewing vendor agreements and SLAs").
  - Both a **Raw Quality Score** and a **Calibrated Quality Score** exist; default Acceptable Penalty Points 20 → raw threshold 98, calibrated threshold 80.
- **Bias/limitations:** Vendor help centre. Feature may be tier-gated or deprecated without notice. But this is *documentation of a shipped workflow*, which is a materially stronger claim class than a homepage.

### S20 — Smartling Help Center, "LQA: MQM Schema Templates"
- **URL:** https://help.smartling.com/hc/en-us/articles/19601042280731 (also /hc/en-us/articles/19601042280731-MQM-Schema-Templates-for-LQA)
- **Publication date:** page undated in retrieval; surrounding docs 2026-09. Accessed: 2026-10-27.
- **Category:** vendor product documentation.
- **Claim supported:** Default MQM weights **Critical 25 / Major 5 / Minor 1 / Neutral 0**; four named schema templates including "Simplified MQM" and "Full MQM"; **Acceptable Penalty Points** is configurable; "the sum of all weights cannot exceed 100"; neutralising an error type removes it from the score but keeps it in the report.
- **Bias/limitations:** Weights are lifted from MQM practice, not proprietary. Note this is *not* MQM 2.0 calibration (S3) — "Calibrated Quality Score" here is a scale transform, not inter-rater calibration.

### S21 — Smartling Help Center, "LQA Agent: AI-Powered Quality Assurance"
- **URL:** https://help.smartling.com/en-us/articles/16966200-lqa-agent-ai-powered-quality-assurance
- **Publication date:** page dated **2026-11-06** in retrieval metadata (ahead of our access date; treat date as unreliable). Accessed: 2026-10-27.
- **Category:** vendor product documentation.
- **Claim supported:** AI reviewer "at **90% of the accuracy of a human reviewer**", "**tends to score more strictly** than a human evaluator," "does not support additional custom error categories", recommends "**sampling 2–8% of your translations monthly**", and says *"Do not use LQA Agent as your sole evaluation method."* LQA Memory stores validated results.
- **Bias/limitations:** Vendor self-assessment of its own model's accuracy — an unverifiable benchmark and exactly the kind of number Phase 29 must not repeat as fact. Quoted only to show that the *market leader in LQA automation publicly warns against sole reliance on automation*, which supports a human-in-the-loop position and undercuts "automation is the answer".

### S22 — Smartling, "How Translation Quality Scoring Works: MQM Explained"
- **URL:** https://www.smartling.com/questions/translation-quality-scoring
- **Publication date:** "Last reviewed: 2026-09-03". Accessed: 2026-10-27.
- **Category:** vendor content marketing (SEO-shaped; built around the query "translation quality scoring").
- **Claim supported:** Sequence: select sample → reviewer logs error by category/severity → severity weights applied → Error Rate and Quality Score computed; dashboard trends by language pair/content type/vendor. Also states the *problem* framing used later in `02`: "Without a shared severity framework, one reviewer's minor issue is another reviewer's major one, and scores stop being comparable."
- **Bias/limitations:** Marketing that has been SEO-optimised for exactly the vocabulary Phase 29 might target. This matters for `08`: **the competitive SEO surface for "quality scoring" is already occupied by a vendor with a large domain footprint.**

### S23 — Smartling, "How Do Enterprises Automate Linguistic Quality Assurance?"
- **URL:** https://www.smartling.com/questions/how-enterprises-automate-linguistic-quality-assurance
- **Publication date:** not stated (retrieved content dated 2026-10). Accessed: 2026-10-27.
- **Category:** vendor content marketing.
- **Claim supported:** Automated checks (glossary violations, placeholder mismatch, tag errors, punctuation, number formatting, length constraints) run on every segment pre-human-review; **automated sampling rules** ("10,000 words from each target locale quarterly"); MQM scoring aggregated to a program dashboard.
- **Bias/limitations:** Claims without product screenshots. The **list of automated checks** corresponds closely to VeritasCAT's deterministic QA gate — a direct overlap finding for `03`.

### S24 — Smartling, "LQA Errors & Arbitration" report documentation
- **URL:** https://help.smartling.com/hc/en-us/articles/4428933063579-Linguistic-Quality-Assurance-Errors-Arbitration
- **Publication date:** not stated. Accessed: 2026-10-27.
- **Category:** vendor product documentation.
- **Claim supported:** Filters by project, language, error type, date range; arbitration comments counted per error; errors can be added or arbitrated from the report itself.
- **Bias/limitations:** Confirms the report is a real artefact, not a marketing bullet.

### S25 — Phrase, "Quality Evaluation" (QPS)
- **URL:** https://phrase.com/quality-evaluation/
- **Publication date:** retrieved content dated 2026-08-27. Accessed: 2026-10-27.
- **Category:** vendor marketing (product page).
- **Claim supported:** **Quality Performance Score (QPS)**: "rates every segment from 0 to 100 against the **MQM 2.0** framework"; thresholds set per company/content type/language; segments above threshold "are approved and locked; only segments below it go to human or AI post-editing"; "you keep the audit trail that regulated and brand-sensitive content depends on"; automated QA checks in editor for termbase breaks, tags/placeholders, UI length overruns.
- **Bias/limitations:** Marketing. Notable that Phrase cites **MQM 2.0** (the 2024 model from S3) while Smartling's templates predate it — evidence that the MQM vocabulary is now actively competed over, not merely available.

### S26 — Phrase, "Why Phrase?" / enterprise & executives pages
- **URLs:** https://phrase.com/why-phrase/ · https://phrase.com/roles/executives/ · https://phrase.com/roles/technology/
- **Publication date:** retrieved content dated 2026-11-04 / 2026-08-13 / 2026-11-19. Accessed: 2026-10-27.
- **Category:** vendor marketing.
- **Claim supported:** "**Every decision is logged, giving compliance and legal a full audit trail**"; "Every decision is logged: which engine, which score, which rule, which reviewer"; "Everything your people and your AI agents do in Phrase sits in the same audit trail"; "Every output remains **auditable and traceable** against global regulatory standards"; ISO 27001 + SOC 2 Type 2 + GDPR, US/EU data residency, SSO, 99.9% uptime; "**custom workflow configuration and full audit trail and reporting**"; 200+ integrations; Deliveroo "40% reduction in translation time" case claim.
- **Bias/limitations:** Marketing, with certifications that VeritasCAT cannot match (see `09`). Phase 28 treated "governance/auditable" as Phrase's owned territory; the re-verification shows it is not one phrase but a **complete, repeatedly stated, certification-backed narrative**.

### S27 — XTM Group, "Security Program and Policy" (public redacted version)
- **URL:** https://xtm.cloud/legal/xtm-security-program-and-policy.pdf
- **Publication date:** undated; references audits from 2019 onward. Accessed: 2026-10-27.
- **Category:** **vendor security documentation** (a published artefact, not a marketing page).
- **Claim supported:** ISO 27001 **certified**, annual certification audit + annual third-party penetration test; RBAC with least privilege; **"7.5 Segregation of Duties (SOD) — XTM Group implements a Segregation of Duties approach… disperses the critical functions of a process to more than one person or department"**; **"10.5 Segregation of Duties — XTM Group segregates duties and areas of responsibility so that no one person has sole access to Customer Confidential Information or processes which could lead to unauthorised modification or misuse"**; regulatory audit cooperation clause; third-party/4th-party (subcontractor) risk assessment.
- **Bias/limitations:** Describes XTM's *organisational* controls, not a product feature. Important distinction for `03`: **XTM has publicly committed to segregation of duties as a control and can already answer a security questionnaire on it.** Whether the product *enforces* translator≠reviewer is a separate, unverified question (and Phase 28's matrix marked XTM positively here).

### S28 — XTM Cloud / TransPerfect / RWS / memoQ / Smartcat / Lokalise / Crowdin / Matecat / Across / Wordfast homepages
- **Status:** Phase 28 retrieved all twelve on 2026-10-27 and recorded quotations in `docs/market-research/raw/observation-log.md`.
- **Phase 29 action:** **not re-fetched in full.** Rather than re-cite a single day's homepage snapshots (which say little about capability), Phase 29 shifted effort to the documentation/procurement classes above — the sources that actually answer the Phase 29 question. This is a **methodological change, and a stated limitation**: `01-updated-competitor-research.md` §1 explains what that costs us.
- **Bias/limitations:** Homepages are the weakest possible capability evidence (see `01` §3).

---

## 4. Market commentary, professional community and trade press

> **Standing caveat:** Professional-community posts are **supplementary qualitative** evidence only. They are not statistics, not representative samples, and several are written by vendors or by people with commercial interests in the discussion. Where a post is quoted, it is quoted to illustrate *vocabulary and complaint shape*, never to establish prevalence.

### S29 — r/TranslationStudies, "What's your favorite TMS and why?"
- **URL:** https://www.reddit.com/r/TranslationStudies/comments/1kwtc0d/whats_your_favorite_tms_and_why/
- **Publication date:** 2025-05-27. Accessed: 2026-10-27.
- **Category:** anonymous professional forum (self-selected; enterprise users and freelancers mixed; several vendor-adjacent participants).
- **Claim supported:** The complaints that recur are **cost, licence model, bugginess, storage upsells, vendor support quality and TMS/CAT fragmentation** — not evidence of quality. Illustrative quotes (attributed to pseudonymous users, **not verified identities**): "XTRF is very expensive and they charge you EUR 450 per quarter for an API we don't use"; "MemoQ wants to sell you their online storage option for EUR 250 per month"; "Crowdin isn't great on the terminology side… works more as a traditional glossary than a true TB"; "Phrase… unable to manage their own buggy quota system… acknowledge the technical issue, but refuse to pay a refund"; "Translation Business Management Systems… are strong at Vendor Management, invoicing."
- **Bias/limitations:** Anecdata from a small, self-selected, often freelance population. Includes at least one account of a €25,000/yr dispute that cannot be verified. **Use for vocabulary and complaint taxonomy only.**

### S30 — r/TranslationStudies, "TMS for SME(s)?"
- **URL:** https://www.reddit.com/r/TranslationStudies/comments/1ney2ip/tms_translation_managent_system_for_smes/
- **Publication date:** 2025-09-12. Accessed: 2026-10-27.
- **Category:** anonymous professional forum.
- **Claim supported:** Pain points named by practitioners: cost barriers, complexity, integration fragmentation ("separate tools for CAT work, project management, invoicing, client comms, quality assurance"), file-format chaos, and "running spreadsheets alongside their CAT tool just to track basic project info." **Notably, this post uses the term "LangOps — language operations, like DevOps but for translation workflows"** as a *practitioner-coined wish*, not a vendor category.
- **Bias/limitations:** One thread, small-LSP context. The LangOps usage is relevant to `05`: Phase 28's *Institutional Language Operations* leans on a term that practitioners already use loosely and vendors already market (Unbabel, S31/S32).

### S31 — r/translationTechnology, "What's the best translation management system right now? (2026)"
- **URL:** https://www.reddit.com/r/translationTechnology/comments/1s3w44j/whats_the_best_translation_management_system/
- **Publication date:** 2026-03-29. Accessed: 2026-10-27.
- **Category:** anonymous forum thread containing **explicit vendor participation and self-disclosure** (Tolgee founder; Smartling employee; WordBeam).
- **Claim supported:** Buyers/teams "stitch together a TMS, a CAT tool, a vendor management layer, and a project tracker, **and that's where quality gaps and missed deadlines happen**"; G2 ratings quoted (Phrase 4.5/1,370; Lokalise 4.7/787; Crowdin 4.4/762; Smartling 4.4/730; memoQ 4.5/132). One participant warns "Many marketing teams optimize for high scores on G2."
- **Bias/limitations:** **Heavily vendor-contaminated thread.** G2 figures are second-hand and self-selected. Do not treat as market share. The useful finding is the *fragmentation* complaint, which is corroborated by S30 and by S33.

### S32 — Nimdzi, *Language Technology Radar Report 2024* (public summary)
- **URL:** https://www.nimdzi.com/nimdzi-language-technology-radar-report-2024/
- **Publication date:** page updated 2024-09-01 (report 2024). Accessed: 2026-10-27.
- **Category:** analyst summary (paywalled full report; **bias: sells syndicated research and consulting**).
- **Claim supported:** Defines the **TMS** category (bilingual environment + TM + TB + optional MT + project management + built-in QA) and distinguishes it from **TBMS** (translation business management: quoting, invoicing, vendor management). Reports that "the buzzword now is **orchestration**… shifting towards end-to-end integrations"; names middleware (BeLazy, Blackbird.io) as filling the connector gap; notes some tools "may label themselves as **language operations (LangOps) platforms**."
- **Bias/limitations:** Free summary of a paid report; the category definitions are the analyst's, and competing analysts draw them differently. **The definitional point matters a great deal for `05` and `08`:** an established analyst taxonomy already assigns the words VeritasCAT might want to own.

### S33 — Native Localization, "What Your Software Localization Vendor Won't Tell You (But Should)"
- **URL:** https://www.nativelocalization.com/blog/what-your-software-localization-vendor-wont-tell-you/
- **Publication date:** 2026-03-04. Accessed: 2026-10-27.
- **Category:** **LSP marketing written as buyer-education** — i.e. an interested party describing competitors' failures. Treat the diagnosis as marketing; treat the *vocabulary* as market evidence.
- **Claim supported:** "The most common complaint from clients who come to us from larger software localization vendors is **inconsistency**. The same terminology error showing up across multiple deliveries. The same feedback being given, acknowledged, and then appearing again two months later." Distinguishes the paper-vs-practice gap: "ISO 17100 and ISO 9001 require documented processes… **But a certification is an audit that happened at a point in time. The gap between the system on paper and the execution in practice is where quality drifts.**" Recommends buyers ask: "**How do you track and resolve corrections between deliveries?**"; "If the vendor owns the TM, switching later gets expensive."
- **Bias/limitations:** Direct competitor of the large LSPs it criticises. Strong evidence that the *complaint* is a recognised sales wedge — **not** evidence of how often it occurs. This source is central to `02` §B and `03` §5.

### S34 — Wxrks, "Best Translation Vendor Management Software (2026)"
- **URL:** https://wxrks.com/blog/best-translation-vendor-management-software-in
- **Publication date:** 2026-09-21. Accessed: 2026-10-27.
- **Category:** **vendor listicle about its own category** (Wxrks appears in its own list; explicit self-interest).
- **Claim supported:** The features buyers are told to want: "**Vendor scorecards** that track turnaround time, error rate, and rework requests per vendor"; cost/margin visibility per vendor and language; automated routing by past performance; "**Quality management workflows including LQA sampling and reviewer sign-off, not just spell-check**"; TM/glossary sharing across vendors. Also characterises XTM as for "organizations working with large, formal LSP networks where **audit trails, workflow configurability, and compliance documentation** matter as much as translation speed" and Lokalise as having "**thinner** vendor cost tracking… less depth on formal vendor scorecards and SLA tracking".
- **Bias/limitations:** Self-promoting listicle. But it demonstrates that **vendor scorecards, LQA sampling and reviewer sign-off are being sold as category-standard features in 2026** — directly relevant to whether VeritasCAT's quality features are differentiated.

### S35 — Ollang, "Text Localization Quality: LQA Rubrics, QE Models, and Metrics"
- **URL:** https://ollang.com/partners/text-localization-quality-lqa-rubrics-qe-models-and-metrics
- **Publication date:** 2026-07-29. Accessed: 2026-10-27.
- **Category:** vendor content marketing (sells localization services).
- **Claim supported:** Explicitly prescribes inter-rater reliability tracking: Cohen's κ for two reviewers, Fleiss' κ for more; "A kappa score above 0.80 indicates strong agreement… Below 0.60, the rubric or training process needs significant rework"; "**Track IRR continuously, not just during onboarding. Reviewer drift is real**"; recalibrate "at least quarterly"; and **"When a translator disputes an LQA finding, a senior reviewer or subject matter expert evaluates the segment independently. The outcome is documented."** Also: "You set the quality thresholds…"; "**Do not let the scoring model become more important than the evidence.**"
- **Bias/limitations:** Vendor marketing. **Critical for `03`**: κ-based reviewer calibration and documented adjudication are being *taught to buyers as ordinary practice* in public content. Phase 28 treated reviewer calibration/κ as a differentiator; that claim does not survive this source intact.

### S36 — Edukatesg, "Translate Like a Pro | Calibrate Translation Reviewers" and "…| Translation Quality Metrics"
- **URLs:** https://edukatesg.com/2026/09/18/translate-like-a-pro-calibrate-translation-reviewers-quality-rubric-severity-evidence/ · https://edukatesg.com/2026/09/18/translate-like-a-pro-measure-translation-quality-metrics-without-distorting-work/
- **Publication date:** 2026-09-18. Accessed: 2026-10-27.
- **Category:** practitioner/consultancy blog.
- **Claim supported:** "Without calibration, **review quality becomes reviewer identity**: the same translation can receive radically different feedback depending on who opens the file"; "A change is an error correction only when the reviewer can identify a violated source meaning, target-language norm, approved terminology, style rule, project instruction or functional requirement"; "**Review system quality is part of translation quality. An unreliable reviewer process cannot produce reliable translator evaluation**"; "Two reviewers evaluate the same sample. One marks 18 major errors; the other marks 5… Comparing translator scores before resolving this disagreement would be misleading"; define "who decides: language lead, subject specialist, client owner, legal reviewer" for adjudication; use "**real anonymised cases that generated disagreement**" as calibration sets; "Some disagreements cannot be resolved by the rubric alone."
- **Bias/limitations:** Consulting content. But it is unambiguous evidence that the *conceptual* package Phase 28 proposed to differentiate on — calibration, adjudication authority, evidence-based corrections, drift — is **publicly circulating best-practice advice in 2026**.

### S37 — Ollang, "Translation Quality in AI: MQM, LLM Evaluation and Human QA"
- **URL:** https://ollang.com/partners/translation-quality-in-ai-mqm-llm-evaluation-and-human-qa
- **Publication date:** 2026-08-26. Accessed: 2026-10-27.
- **Category:** vendor content marketing.
- **Claim supported:** MQM penalty defaults (25/5/1) and the requirement for "**inter-annotator agreement measurement (commonly using Cohen's kappa or Krippendorff's alpha)**"; "Organizations that skip this calibration step often find that their MQM scores are noisy and unreliable, reflecting reviewer variation more than actual quality differences"; automated metrics are "less reliable for absolute quality certification, determining whether a specific translation is 'good enough' to publish"; LLM-judge biases (fluency, position, self-preference, inconsistency).
- **Bias/limitations:** Marketing. The phrase "absolute quality **certification**" is the tell: the industry already frames certification of a specific translation as something automated metrics cannot do — which is the gap an attestation product would claim. See `03` §4.

### S38 — Ollang, "Secure Legal Document Localization: Privacy and Proofs"
- **URL:** https://ollang.com/partners/secure-legal-document-localization-privacy-and-proofs
- **Publication date:** 2026-07-29. Accessed: 2026-10-27.
- **Category:** vendor content marketing.
- **Claim supported:** Describes a chain-of-custody standard for legal translation: identity and qualifications of every handler, timestamps per step, **"cryptographic hashes of source and target files at each stage, proving that content was not altered between steps"**, WORM/immutable storage, "QA records… with the reviewer's identity, timestamp, and disposition (pass, fail with correction, escalation to legal counsel)"; "These records must be producible on demand if opposing counsel or a court challenges the authenticity or accuracy of a translated document." Also: "A SOC 2 Type II report… provides independent verification that a localization provider maintains effective controls."
- **Bias/limitations:** Marketing; the vendor is describing an aspirational service standard. **This is the strongest counter-evidence to a "signed attestation is novel" claim:** a commercial provider is publicly describing hash-per-stage custody and producible records as a *legal-localization* requirement.

### S39 — Ollang, "Secure Medical Document Localization: A Compliance Guide"
- **URL:** https://www.adverbum.com/post/guide-to-secure-medical-document-localization
- **Publication date:** 2026-08-01. Accessed: 2026-10-27.
- **Category:** vendor content marketing (Ad Verbum).
- **Claim supported:** "**Provenance capture.** Generate a cryptographic hash (SHA-256 or equivalent) of the final approved document. Log the hash, reviewer identities, timestamps, and approval chain in an immutable audit record"; "Confirm receipt and integrity against the stored hash"; ISO 17100 / 18587 / 27001 / 13485 certificate requests with "auditor name and date"; contractual checklists (BAA, subprocessor list, right-to-audit).
- **Bias/limitations:** Marketing for a regulated-vertical LSP. Again: the *concept* of hash-based delivery integrity is already being marketed in the most compliance-sensitive niche.

### S40 — FinQub, "Tamper-Evident Audit Logs: What Examiners Accept"
- **URL:** https://finqub.io/learn/tamper-evident-audit-trail/
- **Publication date:** 2026-06-29. Accessed: 2026-10-27.
- **Category:** vendor content marketing (compliance SaaS, fintech).
- **Claim supported:** Defines the accepted primitives: **hash chains**, **cryptographic signatures** ("signature proves authenticity… and integrity… verified with the public key, which can be published or notarized"; "Common: HSM-backed signing… RSA-PSS or **Ed25519**"), **WORM storage**, external timestamp anchoring (RFC 3161 / public ledger). Also the operational failure modes: broken chain on dropped write; key rotation without rollover; **clock drift** — "A local clock that drifts (or worse, that can be set by an administrator) is not [trustworthy]. The remedy is to anchor the chain to an external time source."
- **Bias/limitations:** Adjacent-industry marketing. Included because it is the **standard against which a technically literate buyer will judge a signed attestation** — and because it names the two things VeritasCAT's design must be able to answer (trusted time; key rotation) that we must check in `04`.

### S41 — Idiomatic Affiliates, "Tamper-Proof, Blockchain-Verified Translations"
- **URL:** https://idiomaticaffiliates.com/blog/huge-tech-upgrade-introducing-tamper-proof-blockchain-verified-translations/
- **Publication date:** 2026-08-19. Accessed: 2026-10-27.
- **Category:** **LSP marketing for a shipping commercial product** — i.e. the single most direct evidence on our central question.
- **Claim supported:** A translation company states it is "the world's only translation company using blockchain certification"; every certified delivery package carries a **QR code + Registry Index ID**; any consulate officer, court clerk or notary can "instantly scan or verify this marker to confirm that the document in their hands is 100% original, complete, and untampered"; a hash mismatch raises an "INTEGRITY ALERT"; the verification portal can be white-labelled with the LSP's branding.
- **Bias/limitations:** Vendor marketing, "world's only" is unverifiable and almost certainly false (see S42). **But it exists**: someone is selling signed delivery verification in this market today, and aiming it at the receiving authority rather than at the buyer.

### S42 — ATLS Global, "ATLS Global incorporates blockchain into its certified translations"
- **URL:** https://www.atls-global.com/en/noticia/atls-blockchain-traduccion-jurada/
- **Publication date:** 2025-09-26. Accessed: 2026-10-27.
- **Category:** sworn-translation provider announcement (**Spanish market**; sworn translator system).
- **Claim supported:** A second provider independently shipping hash-on-ledger verification for sworn translations: hash of final document recorded on an immutable ledger; recipient "can validate the translation online in seconds, without intermediaries"; "Blockchain does not replace signatures, but rather adds an additional technological layer." Verification link delivered with the translation.
- **Bias/limitations:** Marketing; small provider; sworn-translation niche where the *legal* mechanism (ministry-appointed translator's stamp) is what actually carries weight. **Together with S41 this falsifies any claim that signed/ledgered delivery verification is novel or unoccupied** — two small providers are already selling it, and neither appears to have become a market force, which is itself the interesting datum (see `03` §4).

### S43 — Translation Standards, "Who Needs ISO 17100 Certification for Tenders?"
- **URL:** https://translationstandards.net/who-needs-iso-17100-certification/13268/
- **Publication date:** 2026-08-07. Accessed: 2026-10-27.
- **Category:** advisory.
- **Claim supported:** "Public-sector tenders, institutional procurement exercises, and multinational framework agreements **frequently specify ISO 17100 certification or equivalent evidence of conformity**"; a certificate "may be a **mandatory selection requirement**, a scored quality criterion, or a condition for contract award"; buyers need "confidence that the provider can show **who performed the work, what requirements applied, how linguistic competence was assessed, whether review was completed, and how a complaint or correction was handled**." Crucially: "**The standard does not certify that every translated text is error-free. No credible certification can make that promise.**"
- **Bias/limitations:** Advisory site selling readiness. The final sentence is the most commercially consequential sentence in the register for Phase 29, and it comes from a source that *benefits* from certification mattering — which strengthens rather than weakens it.

### S44 — Translation Standards, "How to Conduct an Internal ISO Audit Properly"
- **URL:** https://translationstandards.net/conduct-an-internal-iso-audit/13296/
- **Publication date:** 2026-09-02. Accessed: 2026-10-27.
- **Category:** advisory.
- **Claim supported:** Auditors sample completed projects and ask "whether sampled project files show that personnel were selected against defined competence criteria"; "**If only exceptional or hand-picked records are provided, expand the sample**"; "A client-approved deviation or justified exception must be documented and controlled, not explained after the fact"; findings must be traceable and evidence-based.
- **Bias/limitations:** Advisory. Relevant because it describes an adversarial, sampling auditor — the buyer of an evidence product is not the auditor but the provider being sampled.

### S45 — ATA, "Certified Translation vs. Certified Translator"
- **URL:** https://www.atanet.org/client-assistance/certified-translation-vs-certified-translator/
- **Publication date:** 2026-11-18 (retrieval metadata; treat as unreliable). Accessed: 2026-10-27.
- **Category:** **professional association** (authoritative on US practice; bias: promotes its own certification).
- **Claim supported:** In the US a "certified translation" is the original + translation + a **Certificate of Accuracy** signed by translator or authorised company representative; "**there is no federal or state licensing system for translators**"; notarization "only confirms the identity of the translator who signed the certificate" and the notary "doesn't check or review the accuracy"; anyone competent may certify.
- **Bias/limitations:** Association position; US-specific.

### S46 — Kaplan Interpreting, "Certificate of Accuracy: What Attorneys Should Check"
- **URL:** https://www.kaplaninterpreting.com/2026/07/23/certificate-of-accuracy-what-attorneys-should-check-translated-document/
- **Publication date:** 2026-07-23. Accessed: 2026-10-27.
- **Category:** LSP marketing aimed at attorneys (bias: sells the ritual it describes).
- **Claim supported:** "It is a **signed statement the translator will defend under oath**. It is not a stamp"; six required elements (name, date, language pair, source identification, accuracy statement, competence statement); "**One certificate per translated document**"; "If the certificate does not reference the source, it is not certifying anything a judge can verify"; an agency letter "is not the same thing" — USCIS and most courts want the individual translator's attestation.
- **Bias/limitations:** Marketing but legally literate and consistent with S45/S47/S48.

### S47 — Translators USA, "Translation Certificate of Accuracy Guide for 2026"
- **URL:** https://translators-usa.com/translation-certificate-of-accuracy/
- **Publication date:** 2026-09-23. Accessed: 2026-10-27.
- **Category:** LSP marketing.
- **Claim supported:** The certificate "connects a particular translation to a particular source document"; "**A machine-only output has no individual translator who can truthfully attest**"; notarization ≠ accuracy; requirements vary by receiving authority and the buyer should "ask the clerk's office".
- **Bias/limitations:** Marketing.

### S48 — TransLationAZ, "When do you need a certified legal translation?"
- **URL:** https://translationaz.com/certified-vs-non-certified-legal-translations-what-authorities-require/
- **Publication date:** 2026-11-21 (retrieval metadata; unreliable). Accessed: 2026-10-27.
- **Category:** LSP marketing/guide.
- **Claim supported:** "What it adds is **accountability: an authority that doubts a sentence can call the signer and ask**"; authorities check "that the signer is identified and competent"; "**The signer should also have no stake in the outcome and a phone number that is answered**"; states the USCIS regulation (**8 CFR 103.2(b)(3)**) and GOV.UK guidance; distinguishes certified / sworn / notarized / apostilled.
- **Bias/limitations:** Marketing. The "phone number that is answered" framing is the most useful single sentence: **the existing verification mechanism is human reachability, not cryptographic proof.**

### S49 — Bluente, "7 Requirements for Legally Valid Court Judgment Translations"
- **URL:** https://www.bluente.com/blog/court-judgment-translation-requirements
- **Publication date:** 2026-05-07. Accessed: 2026-10-27.
- **Category:** vendor marketing.
- **Claim supported:** "A company's 'in-house certification' is not the same as a formal Certificate of Accuracy"; certification "speaks to the accuracy of the translation"; notarization "speaks to the identity of the person signing"; "**a sworn translator's stamp or a notarized certificate… does not inherently guarantee the linguistic quality of the translation**."
- **Bias/limitations:** Marketing.

### S50 — The Translation People, "6 reasons why your translation quality might be poor"
- **URL:** https://www.thetranslationpeople.com/2019/06/6-reasons-why-your-translation-quality-might-be-poor/
- **Publication date:** 2020-06-11. Accessed: 2026-10-27.
- **Category:** LSP marketing (bias: explains quality failures to sell against them).
- **Claim supported:** Enumerates buyer-visible causes: wrong translator for the domain; misunderstanding of positioning; **time pressure**; one-size-fits-all workflow; **"inappropriate use of translation technology… where significant volumes of translation have been undertaken previously — if the new translation uses different terminology… this can be perceived as poor quality"** (TM/TB governance); and price pressure.
- **Bias/limitations:** Marketing, undated claims. But an LSP publicly conceding the failure modes is useful **Public-source observation** of what buyers complain about.

### S51 — Lion People Global, "Translation Quality Assurance: A Guide"
- **URL:** https://lionpeopleglobal.com/translation-quality-assurance-a-guide/
- **Publication date:** 2022-12-23. Accessed: 2026-10-27.
- **Category:** LSP marketing/guide.
- **Claim supported:** "**A big part of quality assurance is measurement. Meeting clients' standards and the criteria they set for their reviews is a very tricky part of the QA process**"; "**If the client has their own QA process, it will be important that their QA assessment is mirrored**"; "Communication with client reviewers can be delicate… If the reviewers' standards are not met, then it can be a very bumpy road for the service provider"; ISO 17100 "doesn't directly assess the quality of translation itself but sets the translation steps."
- **Bias/limitations:** Marketing. The "mirror the client's QA" instruction is important: it implies the *client's* evaluation, not the provider's, is the operative standard — a structural obstacle for any provider-issued attestation.

### S52 — Zelenka Translations, "Why Complaints About Translation Quality Happen"
- **URL:** https://www.zelenka-translations.com/blog/why-complaints-about-translation-quality-happen-and-how-to-avoid-them
- **Publication date:** 2012-11-12. Accessed: 2026-10-27.
- **Category:** small LSP blog (**dated** — 14 years old; included for the durability of the complaint pattern, not as current evidence).
- **Claim supported:** "Around **90% of complaints** are caused by the fact that there was no stylistic proofreading"; a complaint about work that was never ordered (e.g. proofreading) is invalid; terminology complaints must be assessed against whether a glossary was supplied.
- **Bias/limitations:** **The 90% figure is unsourced and must not be repeated as a statistic.** It is cited here only as an example of how long-standing and structural the complaint taxonomy is. Explicitly flagged as **Low confidence, do not cite**.

### S53 — Meanwhile/PureFluent, "Translation Quality – how do you know what you're getting?"
- **URL:** https://www.purefluent.com/how-should-should-customers-assess-translation-quality/
- **Publication date:** 2021-07-26. Accessed: 2026-10-27.
- **Category:** LSP interview/marketing.
- **Claim supported:** "**Overall, assessing translation quality is often a tricky problem for customers because they don't know whether a translation is right or not**"; the most common complaint type "has to do with **style**"; second is **terminology** — "it can be a straightforward case of it being wrong, or it can be a **preferential choice**"; "A surprisingly common third issue… is that the person reading the translation has issues with **the content in its original language**"; "**many of them also go through a fourth step of Client Review**… A lot of clients however don't have access to the resource to put translated content through a client review stage."
- **Bias/limitations:** Marketing interview, 2021. **This is the best available statement of the core buyer problem** in `02`: the customer cannot independently judge, so the complaint is often about preference or source text, and the provider is asked to prove something that the customer's own reviewer may be wrong about.

### S54 — Palex Group, "Translation quality assurance: who is responsible for it at an LSP"
- **URL:** https://palexgroup.com/blog/translation-quality-assurance/
- **Publication date:** 2022-09-30. Accessed: 2026-10-27.
- **Category:** LSP operations blog — unusually candid about internal process failure.
- **Claim supported:** Responsibility for quality shifted translator → PM → linguistic lead because "**feedback processing stopped at the project manager**"; "If a client complains about semantic errors… we need to change the editor. If there are too many typos… the proofreading step should be added"; "**An incomplete picture of the quality of work of vendors is the reason for mistakes in workflows and recommended vendor lists**"; introduces "project cards" holding glossaries, style guides, workflow and vendor lists.
- **Bias/limitations:** Marketing, but describes a real operational loop. Directly supports the *subcontractor-oversight* and *TM/termbase governance* problem statements in `02`.

### S55 — Training for Translators, "When a client is dissatisfied"
- **URL:** https://www.trainingfortranslators.com/2011/10/10/when-a-client-is-dissatisfied/
- **Publication date:** 2011-10-10 (**15 years old — historical only**). Accessed: 2026-10-27.
- **Category:** practitioner blog + comments.
- **Claim supported:** "Always ask for specific examples of quality issues. It's really hard to know how to make it better with a client who says 'The tone isn't what we wanted'"; "Very often a translated text is reviewed at the end client's office by someone who does not understand the source language. That person may have objections to the **CONTENT** of the source text."
- **Bias/limitations:** **Historical.** Included because the *shape* of the complaint — unactionable, subjective, sometimes about the source — is identical to 2026 sources, which is weak evidence that the problem is structural rather than fashion.

### S56 — The Language Shop, "Translator's Guide to Handling Client Complaints"
- **URL:** https://thelanguageshop.org/translators-guide-to-handling-client-complaints/
- **Publication date:** 2021-07-05. Accessed: 2026-10-27.
- **Category:** LSP guidance.
- **Claim supported:** On a disputed delivery, "**make sure the version of the translation that the client has revised is the one that you delivered**… run a blackline of the file the client has sent back against the version that you delivered… It is not impossible for changes to have been made to your translation once it leaves you before the client starts the review process."
- **Bias/limitations:** Guidance, marketing-adjacent. **This is the single most on-point published statement of the *integrity* problem** that a signed attestation addresses: you cannot resolve a dispute without establishing that the artefact under review is the artefact delivered.

### S57 — Medium/Translation Times, "How to Handle Client Complaints"
- **URL:** https://medium.com/translation-times/how-to-handle-client-complaints-32c0635fca82
- **Publication date:** 2020-08-11. Accessed: 2026-10-27.
- **Category:** practitioner essay.
- **Claim supported:** "Some (agency) clients have been known for trying to avoid payment by inventing quality claims… very often, they will only make vague statements"; if the client refuses to supply a revised file, "you can disregard their complaint"; "**If the client does not accept your explanations and insists that your translation is faulty, arrange for an independent review. Hire a colleague to check the translation and give their unbiassed view.**"
- **Bias/limitations:** Anecdotal, freelancer perspective. Note the **"independent review"** remedy — again, a human mechanism already in use, not a cryptographic one.

### S58 — "Can a dissatisfied client keep a translation he refuses to pay for?"
- **URL:** https://www.linkedin.com/pulse/can-dissatisfied-client-keep-translation-he-refuses-pay-gizarovski
- **Publication date:** undated. Accessed: 2026-10-27.
- **Category:** practitioner post (LinkedIn).
- **Claim supported:** "Alleged deficiencies in a translation… can be an inviting reason for some clients to refuse to pay. Even worse, there are clients that point out alleged defects **only after delivery… after the translation has been put to use**." A translation "is deemed to be accepted if the invoice has been received or fully paid and the defect was not reported within the 'reasonable' follow-up period."
- **Bias/limitations:** Undated, unverifiable authorship, freelancer grievance framing. **Low confidence.** Included only because the *payment-dispute* dimension of the quality problem is otherwise unrepresented in the register.

### S59 — CSA Research, "The Future of Pricing Models…" (press release)
- **URL:** https://csa-research.com/l/media/future-translation-pricing-models
- **Publication date:** undated page; references 2021 report set. Accessed: 2026-10-27.
- **Category:** analyst press release (bias: sells syndicated reports).
- **Claim supported:** Based on "interviews and surveys with **563 buyers of language services from 27 countries** and with **430 LSPs in 63 countries**"; "**most buyers of language services view translation and interpreting as commodities**, they still invest time and effort when choosing vendors and negotiating fair rates"; per-word pricing is "under review"; report list includes *How to Win the High-Stakes RFP Game* and *Managing Multiple LSPs for Global Brand Support*.
- **Bias/limitations:** Press release summarising paywalled research. We did **not** read the reports. The "commodity" characterisation is an analyst interpretation, not a measured statistic we can quote. **Use with explicit Low confidence; do not build a thesis on it.**

### S60 — "Quality Pays" (trade article reporting CSA consumer research)
- **URL:** https://www.abcmoney.co.uk/2026/08/quality-pays-an-industry-report-on-how-translation-quality-impacts-revenue-investment-and-global-growth
- **Publication date:** 2026-08-04. Accessed: 2026-10-27.
- **Category:** trade/press coverage of CSA consumer research.
- **Claim supported:** 8,709 consumers / 29 countries; 76% prefer buying in own language; 40% would never buy from a non-localised site; **65% prefer content in their own language "even when the translation is imperfect"**; Fortune 500 firms increasing translation investment 2.04× more likely to report profit rises.
- **Bias/limitations:** Consumer (B2C) research being applied by an LSP-adjacent publication to B2B reasoning. **The 65% figure is the one that matters for Phase 29 and it cuts against a premium-quality thesis** — a majority of consumers tolerate imperfect translation. Do not over-extrapolate to institutional procurement, where S15/S16 show the opposite; the two findings are about different buyers and must not be blended.

### S61 — Stealth Agents, "Multilingual Customer Support Outsourcing Statistics 2026" / "Customer Support Language Coverage Statistics 2026"
- **URLs:** https://stealthagents.com/research/multilingual-customer-support-outsourcing-statistics-2026 · https://stealthagents.com/research/customer-support-language-coverage-statistics-2026
- **Publication date:** 2026-07-31 / 2026-08-02. Accessed: 2026-10-27.
- **Category:** content-marketing statistics round-ups (bias: BPO selling multilingual support).
- **Claim supported:** Restates CSA consumer figures; adds "**66% of consumers use online machine translation**" and Zendesk CX Trends 2026 (11,000+ respondents, 22 countries): "**95% expect an explanation when AI makes decisions that affect them**"; "79% say plain-language reasoning for AI decisions matters."
- **Bias/limitations:** Aggregator content; several figures are re-citations of re-citations. **Do not cite these as primary.** The Zendesk "expect an explanation" finding is the only one worth carrying forward, and only as **Low confidence** — it is about consumers and AI, not about translation buyers.

### S62 — GSA Schedule guidance (see S13) and EU tender guidance (S14) — negative findings
- Recorded here as a single entry to make the **negative** result visible: neither the GSA guidance (S13) nor the EU tender summary (S14) nor the two primary procurement documents (S15, S16) mention cryptographic delivery verification, signed manifests, hash-based integrity, or independent client-side verification of a delivered translation. The verification mechanism they specify is **human review against a form, on a sample, by the buyer**.
- **This is a finding, not a gap.** It is the strongest evidence in the register against the primary Phase 28 differentiator. See `03` §4.

---

## 5. What is missing from this register (deliberate, stated)

| Missing | Why it matters | Consequence |
|---|---|---|
| Buyer interviews / discovery calls | The only way to test willingness to pay and objection structure | `06` and `09` mark pricing and conversion as **Unvalidated hypothesis** |
| Competitor product trials | Proves/refutes "Documented but not independently tested" states | `01` §3 and `03` carry residual uncertainty on every vendor claim |
| ISO 17100 / 18587 full texts | Clause-level accuracy of the audit-trail requirement | Clause references carry **Medium confidence** |
| Current-cycle EU framework (post-TRAD23) | S16 is 2023 | Trend direction asserted, current requirement set not |
| Search volume / SERP data | `08` cannot rank opportunities by demand | Keyword tiers are **hypothesised**, volume explicitly unvalidated |
| Actual public RFP text beyond one authority (S15) | Generalisability of procurement wording | Treated as one strong example + corroborating secondary guidance |
| Any VeritasCAT customer, pilot or deployment | Whether the flow has ever been operated end-to-end by a real provider | `04` distinguishes **implemented** from **operational** throughout |
