# 03 — Competitive Differentiation Stress Test

**Phase 29 · research date 2026-10-27**

**Purpose.** Phase 29 was instructed to stress-test the eight proposed differentiators and specifically "to investigate whether signed delivery verification is a real commercial differentiator or a technically interesting feature with limited buyer demand." This document does that, in that order of importance: the eight are tested first (§2), then the attestation question is given the deep treatment it requires (§4).

**Standing rule applied throughout.** Technical sophistication is not commercial value. A capability earns "differentiator" status only if it passes **both** tests:

- **Differentiation test** — can a competent competitor say the same thing (or something the buyer treats as equivalent)? If yes, it is table stakes regardless of how well we do it.
- **Demand test** — does a *buyer*, in a document or statement we can cite, ask for it? If the only people asking are consultants and vendors, it is a hypothesis, not a demand.

Failing either test does not make a feature worthless. It removes it from the headline and puts it where it belongs — in a demo, in a technical appendix, or in a research plan.

---

## 1. Method and its limits

The verdict vocabulary used below is fixed and deliberately narrow:

| Verdict | Meaning |
|---|---|
| **Lead** | Passes both tests. Belongs in the headline proposition. |
| **Support** | Passes the demand test and is defensible, but a competitor can say something the buyer treats as equivalent, or the claim needs a caveat to be true. |
| **Technical detail** | Real, defensible, and *not* a reason to buy on this evidence. Belongs in demo scripts, technical documentation and due-diligence answers. |
| **Table stakes** | Competitors already have it; not mentioning it in a comparison is dishonest, not mentioning it as a differentiator is correct. |
| **Liability** | The demand is real and we are currently behind. Must be closed before the positioning can be used. |

Each differentiator is assessed on: the problem it addresses (with evidence strength from `02`), public competitor evidence (states from `01`), genuine differentiation, demonstrability today (from `04`), operational vs merely implemented, and limitations that must be disclosed.

---

## 2. The eight, assessed

### 2.1 Signed delivery attestation + independent client verification

> Given its own section — see **§4**. Summary verdict there: **Support at most, conditionally, and not on the evidence Phase 28 assumed.** Phase 28's "lead" status is **not retained**.

### 2.2 Deterministic QA gates that block export

**Problem addressed.** Objective, mechanically detectable defects (broken placeholders, tag corruption, termbase violations, number mismatch, illegal characters) reaching a client. Evidence: **A/B** — S12 asks buyers to request "which checks were run, which warnings were overridden, who approved the overrides, and whether the QA report covers the final exported file"; S9's buyer test is "show me the query log"; S7 requires the project file to show the activities happened.

**Competitor evidence.** Smartling documents automated checks for glossary, tags, placeholders, punctuation, number formatting and length, running "on every segment, at full volume," with severity levels that "can block saving or submission" (**state 2**, S23/S24). Phrase documents automated QA in the editor for termbase breaks, tags, placeholders and UI length (**state 2**, S25). The rest of the field advertises QA (**state 3**). Datasets like Matecat's already support weighted error scoring in published research (S2).

**Genuinely differentiated?** **No — table stakes.** Phase 28's own matrix already placed QA with most of the field. What is *not* documented anywhere in the register is a **non-disableable structural gate plus an attributable override log**; S12's request for "who approved the overrides" is evidence buyers want the override record, and Smartling's blocking behaviour is close to it.

**Demonstrable today?** Yes — the gate exists with two hard, never-disableable structural rules (`04` §4). Claim strength: **Confirmed**.

**Operational?** **Implemented, not operational.** No live deployment has run it against real client files.

**Limitations to disclose.** The gate covers rule-based defects only; it says nothing about meaning or style. Any copy implying QA gates "ensure quality" would be a prohibited accuracy claim.

**Verdict: Table stakes.** The defensible fragment — *attributable overrides, never-disableable structural faults* — is **Technical detail** and belongs in the override-log story, not the headline.

---

### 2.3 MQM scoring + adjudication

**Problem addressed.** Converting reviewer judgement into a comparable, defensible number, and resolving disagreements between reviewers rather than letting one opinion become the record. Evidence: **B** for the problem (S1 38% shared annotation; S2 strictness/consistency model; S36 "review quality becomes reviewer identity"); **A** for the institutional version of it (S17: DGT/EP introduced internal validation of all marks because severity boundaries drift across languages).

**Competitor evidence.** This is the finding that most damages Phase 28. **Smartling documents the complete pattern** — MQM-compatible schemas, four severity weights, configurable Acceptable Penalty Points, raw and calibrated scores, **and a named arbitration workflow** in which translators dispute findings and reviewers accept or reject, "tracked at the string level," surfaced in an *Errors & Arbitration* report plus an *Error Density* report explicitly "useful for reviewing vendor agreements and SLAs" (**state 2**, S19/S20/S24). **Phrase documents MQM 2.0 scoring** with threshold-driven auto-approval and "which score, which rule, which reviewer" logging (**state 2**, S25/S26). The advisory corpus is teaching MQM and adjudication as ordinary practice to any buyer who reads (S35, S36, S37 — **state 3**).

**Genuinely differentiated?** **No, not as stated.** "MQM + adjudication" is now a documented workflow of at least one major platform and public best-practice advice from several consultancies. Phase 28's claim does not survive.

**What might survive.** A **portable adjudication record**: evidence of who disputed what, how it was resolved, and by whose authority — travelling with the delivery rather than living inside a provider's dashboard. Smartling's arbitration is *in-platform* (which is what its report filters imply); nothing in the register suggests a client-facing, delivery-bound adjudication artefact. This is an **Inference (Medium)** and it is only sellable if the code supports it (`04` §3).

**Demonstrable today?** Yes, substantially stronger than Phase 28 knew: frameworks, scoring, κ, disagreement detection and a persisted adjudication object with database-level constraints all exist (`04` §3). Claim strength: **Confirmed** for existence; **not** for operational use.

**Operational?** **Implemented, not operational.**

**Limitations to disclose.** VeritasCAT ships **frameworks and scoring machinery, not validated quality benchmarks**. It must never publish an accuracy percentage, MQM score, or κ figure achieved on real work, because no such figure exists.

**Verdict: Table stakes as "MQM + adjudication". Reframe to *portable adjudication evidence* → Support (conditional on `04` confirming the record is exportable/client-inspectable).**

---

### 2.4 Reviewer calibration and inter-rater agreement (κ)

**Problem addressed.** Reviewers disagree so much that quality data is noise. Evidence for the problem is the strongest in the package: **A/B** (S1, S2, S3, S4 — including the finding that a single reviewer's confidence interval is as wide as 25%, and that below ~200 sentences the measurement is not meaningful).

**Demand evidence.** **C, and only from the supply side.** S35 ("track IRR continuously… reviewer drift is real… recalibrate at least quarterly"), S37 ("inter-annotator agreement measurement, commonly using Cohen's kappa or Krippendorff's alpha"), S36 (calibration sets, adjudication authority) are consultants and vendors telling providers to do this. **No tender, RFP guidance or buyer document in the register asks a supplier to evidence inter-rater agreement.** `01` §4.4 records this split; it is the sharpest problem-versus-demand gap in the package.

**Competitor evidence.** No platform in the register documents κ-based reviewer agreement (**state 4** — not found; *not* a claim of absence). Smartling's "Calibrated Quality Score" is, on the evidence of S19 and S3, a **scale transform for threshold interpretability, not inter-rater agreement** (**Inference, Medium**).

**Genuinely differentiated?** **Plausibly, yes** — state 4 across the field is the closest thing to an unoccupied capability Phase 29 found. But an unoccupied capability with no observable demand is a hypothesis, not a position.

**Demonstrable today?** Yes — Cohen's κ is implemented with explicit undefined-marginal reasons, plus drift/disagreement detection and calibration-against-reference (`04` §3). Claim strength: **Confirmed**.

**Operational?** **Implemented, not operational in the field.** The code computes κ; no provider has used it on a real bench.

**Limitations to disclose.** κ is unreliable on small samples, undefined when one rating category dominates, and meaningless without a stable, documented framework. Publishing a κ number from a small internal sample would misrepresent it. S3's warning — "do not mistake decimal precision for linguistic precision" — applies to us first.

**Verdict: Technical detail.** It is the feature that makes an "evidence" claim *honest*, and it is a genuinely interesting capability. On the available demand evidence it cannot lead. **Phase 28's promotion to lead differentiator is not retained.**

---

### 2.5 Governed workflow with segregation of duties

**Problem addressed.** The same person translating and approving their own work, and the impossibility of proving otherwise afterwards. Evidence: **A.** ISO 17100 requires revision by a person other than the translator (S6, S10, S11); S9's buyer test is literally "who revised this file, what are that person's credentials, show me the query log"; S43 asks "whether review was completed"; S44 warns auditors expand sampling when only curated records are shown.

**Competitor evidence.** **XTM publicly commits to segregation of duties as an organisational control** with least privilege, role-based access and a customer regulatory-audit cooperation clause (S27 §7.5/§10.5) — **state 2** for the control, **state 5** for product-level enforcement. Phrase documents custom workflows and RBAC (S26). Workflow configuration with review steps is definitional to the TMS category (S32) and sold as standard (S34).

**Genuinely differentiated?** **No as "segregation of duties" — every TMS separates roles.** Yes as **"provable per delivery"**: the finding that the translator and reviser were different people, with their qualifications and the revision record attached, in a form that survives an audit sample. That is a records claim, and S7's "authentic and attributable… tied to a named process owner" is the buyer-side articulation of it.

**Demonstrable today?** Yes, and it appears to be enforced in code rather than merely configured (`04` §5), including an explicit override path that is itself recorded. Claim strength: **Confirmed** for enforcement; the *qualification-attachment* half needs verification (`04` §5.3).

**Operational?** **Implemented, not operational.**

**Limitations to disclose.** VeritasCAT cannot claim ISO 17100 **certification** — it has none, and cannot claim it holds or issues it (`09` §5). It can only claim that its records are *shaped to* the documented-information requirement. That distinction must appear wherever the claim appears.

**Verdict: Support — the strongest of the eight on the demand test.** It must be phrased as *provable revision*, never as *certified compliance*.

---

### 2.6 Business-calendar SLA

**Problem addressed.** Due dates that ignore weekends, holidays and working exceptions, producing SLA breaches or disputes over whether a deadline was met. Evidence: **A** for deadline compliance mattering (S16 lists "deadline compliance" among scored quality requirements and requires the agreed deadline "scrupulously respected"; S15 allows suspension "for a maximum of 45 calendar days"; S14 sets delivery-time standards per lot); **D/C** for anyone selecting on holiday-aware arithmetic (nothing found).

**Competitor evidence.** Smartcat productises SLA per pricing tier (Phase 28). Phrase advertises platform uptime (99.9%) and throughput reporting (S26) — a *different* meaning of SLA. **State 3/4** for business-calendar-aware computation specifically.

**Genuinely differentiated?** **Weakly.** Calendar arithmetic is unglamorous and easy to under-build, so state 4 may reflect genuine rarity. But no buyer asks for it; they ask for the delivery to be on time.

**Demonstrable today?** Yes, and unusually thoroughly — versioned calendars, intervals, holidays, working exceptions, SLA policies, evaluation runs, leases and escalation events (`04` §6). Claim strength: **Confirmed**.

**Limitations to disclose.** Internal SLA tracking only. **No uptime SLA, no contractual SLA, no guarantee.** The word "SLA" in VeritasCAT means an internally computed target, and any copy that implies a contractual commitment is prohibited.

**Verdict: Technical detail / demo material.** Keep it; do not lead with it.

---

### 2.7 Reproducible, client-safe reporting

**Problem addressed.** Two things that Phase 28 bundled and Phase 29 must separate:
- **(a) Reporting** — showing a buyer what happened: volume, quality trend, SLA compliance, delivery history. Evidence: **A/B** (S12 "regular reporting on volume, spend, and quality"; S15's Standard Quality Control Form; S17's monthly performance assessment; S34's vendor scorecards).
- **(b) Reproducibility** — a stored snapshot that hashes identically later, so a report cannot silently change. Evidence: **E — nothing found.** No buyer document in the register asks for it.

**Competitor evidence.** Every major platform reports (**state 2** for Smartling and Phrase, S19/S24/S26; **state 3** for the rest). Lokalise gates audit logs to its Enterprise tier (Phase 28) — evidence that *evidence-adjacent features are already monetised as tier upgrades*. **Client-safe** specifically — a report a provider can hand to its own customer without leaking other clients' data or internal margin — is **state 4** across the field.

**Genuinely differentiated?** **Reporting: no.** **Client-safe: possibly**, and for an architectural reason: it depends on tenant isolation being real, which is a property no marketing page can assert credibly.

**Demonstrable today?** Reporting yes: five report kinds (executive, project, quality, operational, client_delivery), twelve sections, JSON/CSV/PDF export, a single client-allowed kind, and a **revocation** mechanism for finalised snapshots (`04` §7). Claim strength: **Confirmed**.

**Operational?** **Implemented, not operational.** No PDF has been generated for a real client; the delivery pipeline that would carry it does not exist.

**Limitations to disclose.** "Reproducible" must be described as *snapshot-consistent*, not as tamper-proof — tamper-evidence is the attestation feature and carries its own caveats (§4). No report should ever be presented as an audit opinion.

**Verdict: Reporting = Table stakes. Client-safe = Support. Reproducibility = Technical detail.**

---

### 2.8 Enterprise identity, API and webhooks

**Problem addressed.** A buyer's security and procurement function must be able to say yes. Evidence: **A, and it is a gate, not a preference** — S15 scores confidentiality measures inside the technical tender; S8 describes "security/privacy packs" demanding certificate number, scope and expiry; S13 requires PII/CUI handling and cleared linguists for US federal work; S39 expects BAA, subprocessor lists, right-to-audit, AES-256, TLS 1.2+, RBAC.

**Competitor evidence.** Phrase: SSO, JIT provisioning, RBAC, IP allowlisting, 2FA, **ISO 27001 + SOC 2 Type 2 + GDPR**, US/EU residency, 99.9% uptime, API/MCP, 200+ integrations (S26). XTM: **ISO 27001 certified**, annual external pen test, RBAC/POLP, regulatory-audit cooperation (S27). Lokalise: SSO and audit logs on Enterprise. **State 2, certification-backed.**

**Genuinely differentiated?** **No — this is a liability.** VeritasCAT has real engineering (scoped API credentials, idempotency, rate limiting, signed webhooks with dead-letter handling, OpenAPI contract, OIDC SSO off by default, SCIM 2.0, TOTP MFA, six fixed roles) but **no SOC 2, no ISO 27001, no published integration catalogue, and SSO disabled by default** (`04`, `09`). Against incumbents advertising audited certifications, this dimension is not a differentiator to be claimed — it is a gap to be closed before any enterprise CTA.

**Demonstrable today?** Partly. Claim strength: **Confirmed** for the mechanisms; **impossible** for the certifications.

**Operational?** No — SSO and SCIM are off by default and have never been enabled in a live environment; webhooks have never been delivered to a real endpoint.

**Limitations to disclose.** Everything in the prohibition list applies: no SOC 2, no ISO 27001, no GDPR certification, no uptime SLA, no FIDO2/WebAuthn, no out-of-the-box Okta/Entra integration claim. This is the single largest constraint on the whole commercial strategy and it is carried forward to `05`, `06` and `10`.

**Verdict: Liability.**

---

## 3. Scoreboard

| # | Differentiator | Differentiation test | Demand test | Demonstrable | Operational | **Verdict** |
|---|---|---|---|---|---|---|
| 1 | Signed delivery attestation | Partial | **Weak / partly contrary** | Yes | No | **Support at most — §4** |
| 2 | Deterministic QA gates | Fail (state 2 rivals) | Pass | Yes | No | **Table stakes** |
| 3 | MQM + adjudication | Fail as stated | Pass | Yes | No | **Table stakes → reframe to portable adjudication (Support)** |
| 4 | Reviewer calibration / κ | **Pass (state 4)** | **Fail (supply-side only)** | Yes | No | **Technical detail** |
| 5 | Governed workflow + SOP | Partial | **Pass (ISO 17100)** | Yes | No | **Support — strongest** |
| 6 | Business-calendar SLA | Partial | Fail | Yes | No | **Technical detail / demo** |
| 7 | Reporting (client-safe / reproducible) | Fail / Partial | Pass / **Fail** | Yes | No | **Table stakes + Support (client-safe)** |
| 8 | Enterprise identity/API/webhooks | Fail | **Pass (a gate)** | Partial | No | **Liability** |

**Two structural observations from the scoreboard.**

**(i) Nothing among the eight is operational.** Every row says "implemented, not operational". No capability has been exercised end-to-end by a real provider against a real client, in any environment we have access to. That is not a criticism of the engineering — the code is extensive and tested (`04`) — but it constrains every claim: the honest tense for the whole product is **"designed to" and "records"**, not **"has demonstrated"**. Phase 28's copy frequently used the latter.

**(ii) The survivors converge.** Three of the eight retain a defensible core, and all three reduce to the same underlying property: **a record that travels with the delivery and survives leaving the provider's system.**

- Provable revision (2.5) is a record that the right two people touched the work.
- Portable adjudication (2.3) is a record that a disagreement was resolved by an authority.
- Client-safe reporting (2.7) is a record a provider can hand over without leaking.

This convergence is the most useful analytical output of Phase 29. It is not a marketing position yet — it is a description of what the software actually accumulates. `05` tests whether it can be sold, and whether it is distinctive enough to build a category on.

---

## 4. The central question: is signed delivery verification a real commercial differentiator?

This is the question Phase 29 exists to answer. Phase 28 made it the lead differentiator and resolved the risk only by proposing ten buyer interviews — which cannot happen. It must now be answered from public evidence.

### 4.1 The case *for* commercial differentiation

| # | Evidence | Strength |
|---|---|---|
| 1 | **The integrity problem is real and documented.** S56: before resolving any dispute, a provider must establish "the version of the translation that the client has revised is the one that you delivered… It is not impossible for changes to have been made to your translation once it leaves you." S38 describes a legal-localization standard in which "cryptographic hashes of source and target files at each stage" prove "that content was not altered between steps", producible "if opposing counsel or a court challenges the authenticity". | **B** |
| 2 | **Buyers do pay for evidence-adjacent features.** Lokalise puts SSO and audit logs in Enterprise tiers; Smartling sells LQA/arbitration reporting; S15 makes confidentiality measures worth 20% of a quality score. | **A/B** |
| 3 | **The existing mechanism is visibly weak.** A certificate of accuracy verifies a *named signer's reachability* — S48: "an authority that doubts a sentence can call the signer and ask… a phone number that is answered." S45: "there is no federal or state licensing system for translators." S43: no certification "can make that promise" of error-free text. A cryptographic artefact is technically stronger than a phone number. | **A/B** |
| 4 | **Somebody is already selling it.** S41 (QR + registry ID + hash validator + "INTEGRITY ALERT" + white-label portal; "the world's only translation company using blockchain certification"). S42 (hash on immutable ledger, online validation "in seconds"). | **C (advertising)** |
| 5 | **VeritasCAT's implementation is more complete than the marketing suggests.** A real offline verifier, Ed25519, four client-visible states, a published-key endpoint, and an explicit refusal to report "verified" unless the signature actually verified (`04` §2). | **Confirmed (code)** |

Taken alone, that is a respectable case. It is also close to the case Phase 28 made.

### 4.2 The case *against*

| # | Evidence | Strength |
|---|---|---|
| 1 | **In the two primary procurement documents available, the buyer verifies and the provider submits.** S15: "Any translated text will be assessed for conformity with the Contract **by the Council** on the basis of a Standard Quality Control Form… The Council of Europe **shall supply evidence**." S16: the buyer computes the 0–100 quality rating, applies the price reductions and the escalation to termination. Neither document mentions cryptographic verification, signed manifests, hashes or client-side verification — **S62 records this negative finding explicitly.** | **A** |
| 2 | **The market's verification vocabulary is administrative, not cryptographic.** Across S6–S14 and S43–S44 the artefacts buyers ask for are: certificates of accuracy, revision records, competence files, query logs, QA reports with override logs, project specifications, complaint logs, past-performance references. **Not one buyer-facing source in the register asks for a cryptographic signature.** | **A (absence across many sources)** |
| 3 | **Two providers sell it and it has not become a category.** S41, S42 exist; neither appears in any competitor set, analyst taxonomy (S32), category listicle (S33, S34), or procurement document in the register. If signed verification were a purchase criterion, an established vendor *and* a category narrative would exist by now. | **Evidence-supported interpretation (Medium-High)** |
| 4 | **Independence, not integrity, is what the buyer distrusts.** S57: "arrange for an independent review. Hire a colleague." S36: a senior reviewer or SME decides. S15/S16: the buyer's own instrument. A provider's signature proves *we sent this*; it does not make *us* independent. The buyer's stated remedy for distrust is a third party, and an attestation is not a third party. | **Evidence-supported interpretation (High)** |
| 5 | **The buyer has already solved the adjacent problem administratively.** S17: sampling limits acknowledged, then met with internal validation of all marks. S16: a penalty curve with escalating price reductions and termination. Sophisticated buyers build governance, not cryptography. | **A/B** |
| 6 | **The technical claims would invite scrutiny the product cannot yet survive.** A technically literate buyer will ask the questions S40 raises: is there external timestamp anchoring (RFC 3161), or only a server clock an administrator could set? Is there key rotation with rollover? Is there an HSM? If the answers are "server clock, manual key, no HSM", the artefact is weaker than the buyer's imagination. See `04` §2.4 and `09` §6. | **Inference (High) — must be verified against code** |

### 4.3 Weighing the two

The for-case establishes that the **problem** is real: artefacts are altered in transit, disputes turn on which file is under review, and the current assurance mechanism is a human phone number. That is not nothing, and it is documented by sources that are not selling attestation.

The against-case establishes that the **purchase** is not observed. Two providers sell it; no buyer document requests it; the buyers with the most sophisticated quality regimes in the register have built *administrative* verification with contractual teeth instead. The gap between "a real problem" and "a thing buyers buy" is exactly where technology-led positioning fails, and Phase 28 treated the first as if it established the second.

There is also a subtler mismatch worth naming, because it is the kind of error that survives a positioning exercise and dies in a sales call:

> **The attestation solves an integrity problem for a party who is not in the room.** S41 and S42 both aim verification at the *receiving authority* — the consulate clerk, the court, the notary — not at the buyer. The buyer (the law firm, the LSP's client) is not the party who needs to check the hash; the institution receiving the document is. But VeritasCAT's buyer is the LSP or the translation unit. So the value proposition is: *pay for a capability that benefits your customer's counterparty.* That is a **hard sell** and it is a structural reason why signed verification, however well built, has not become a platform feature.

### 4.4 Verdict on signed delivery verification

**Not a lead commercial differentiator on the available public evidence. A genuine, well-implemented capability with demonstrated technical distinctiveness and unproven buyer demand.**

Stated precisely, in the terms the brief asked for:

| Question | Answer | Basis |
|---|---|---|
| Is it technically interesting? | **Yes** — unusually so; the offline verifier and four-state honesty are better than the market's marketing implies. | `04` §2 |
| Is it commercially differentiated? | **Partially.** No major platform documents it (state 4), but two specialist providers are already marketing it (state 3), so it is not novel. | §4.1 #4, §4.2 #3 |
| Is there demonstrated buyer demand? | **No.** No procurement document, RFP guidance, buyer statement or analyst taxonomy in the register asks for it. | §4.2 #1, #2, S62 |
| Is there demonstrated absence of demand? | **Also no.** Nobody says "we don't want this." Specialists sell into legal/sworn niches where it plausibly helps. | — |
| What is it, then? | **A credibility asset and a differentiator for a narrow, high-assurance use case** — not a category, and not a headline | §5 |

**Do not lead with it. Do not delete it.** It belongs in: the technical narrative, the "how it works" layer of the site, due-diligence answers, and a demo for the specific buyer who has been burned by an altered-delivery dispute. It is the strongest evidence that VeritasCAT is a serious system rather than a feature list — and that is a *credibility* function, which is real commercial value, just not the value Phase 28 assigned it.

### 4.5 The specific thing that would change this verdict

Phase 29 cannot run interviews. It can name the observation that would settle the question, so that whoever can run it knows exactly what to look for:

1. **A public RFP or framework contract that requires delivery-level cryptographic verification, signed manifests, or client-side artefact verification.** If one exists, the verdict moves to Lead immediately. Our searches found none; one strong negative (S62) is not a proof of absence across all procurement.
2. **A competitor product page, help-centre article or changelog adding delivery attestation.** That would mark the start of category formation. State 4 today would become state 2 overnight.
3. **Evidence that disputes over altered or misattributed deliverables are common rather than precautionary.** Every source in the register frames alteration as a *possibility to guard against* (S56: "it is not impossible"), never as a frequent event. Frequency is the missing variable, and it is the one that decides whether this is insurance or a gadget.

Until one of those three appears, the appropriate status is: **built, documented honestly, positioned as assurance rather than as the reason to buy.**

---

## 5. What the stress test leaves standing

Ranked by strength of the combination of differentiation and demand, which is the only ranking that matters commercially:

| Rank | Surviving claim | Why it survives |
|---|---|---|
| 1 | **Provable revision** — per delivery, the translator and reviser were different people, with their qualifications and the revision record attached | Demand is **A** (ISO 17100 documented information, audited by sampling); differentiation is in the *record*, not the workflow |
| 2 | **Client-safe reporting** — a provider can hand a report to its own customer without leaking other clients or margin | Relies on real tenant isolation; **state 4** across the field for the client-facing framing; demand **A/B** for reporting generally |
| 3 | **Portable adjudication evidence** — who disputed what, how it was resolved, by whose authority, travelling with the delivery | Problem is **B**; competitor arbitration is in-platform (**state 2**); portability is unoccupied (**state 4**) |
| 4 | **Reviewer calibration (κ) as the proof of seriousness** | Differentiated (**state 4**) but demand is supply-side only — credibility, not a lead |
| 5 | **Signed delivery attestation** | Technically strong, demand unproven, not novel — assurance and credibility layer |

**The unifying sentence that Phase 29 can defend:**

> *VeritasCAT produces records that survive leaving the provider's system: who revised the work, how disagreements were resolved, and a client-safe account of what was delivered.*

That is narrower than Phase 28's "Prove the translation was done to standard." It is also the only version of the claim that survived contact with the evidence — because it describes what the software *does* rather than what the market *wants*, and those turned out to be different things.

`05` tests that sentence as a positioning candidate. `06` tests whether anyone can be reached with it. `09` records everything still unproven.
