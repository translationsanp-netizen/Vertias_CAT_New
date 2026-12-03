# 09 — Assumptions, Risks and Unvalidated Hypotheses

**Phase 29 · research date 2026-10-27**

**Purpose.** Everything Phase 29 could not establish, recorded so that nothing downstream fills a gap by assumption. This document is deliberately uncomfortable to read. Its value is entirely in what it refuses to smooth over.

---

## 1. The evidence state of the whole package, in one table

| Document | Strongest claim it can make | Largest thing it cannot establish |
|---|---|---|
| `01` | Two named platforms document quality scoring + adjudication (state 2); no platform documents delivery attestation (state 4) | Whether any competitor's *undocumented* capability equals ours |
| `02` | Institutional buyers operate their own acceptance test with contractual penalties (**A**) | Whether anyone buys cryptographic verification |
| `03` | Signed attestation is technically distinctive and demand-unproven | Whether the demand exists at all |
| `04` | Attestation, adjudication, SOP enforcement and κ are real and constrained in code | Whether any of it has ever been used on real work |
| `05` | "Translation workflow and evidence" is the best of five, narrowly | Whether buyers understand or want it |
| `06` | No CTA is defensible yet; pilot scoped to a trigger is the credible motion | Price, cycle length, conversion, segment size |
| `07` | The site can be built honestly with no claims we cannot support | Whether anyone will read it |
| `08` | One content gap with real evidence of use exists | Whether that gap has any search volume |

**The pattern.** Phase 29 is confident about **what exists** (code, documents, published requirements) and systematically unable to establish **what sells**. That asymmetry is itself the finding, and it is the correct output of a research phase that was forbidden to talk to buyers.

---

## 2. The interview substitution problem — stated fully

Phase 28's central risk (**R1**: the evidence position may be unoccupied because it is unwanted) was to be resolved by **ten buyer conversations**. Phase 29 cannot conduct them. What follows is an exact account of what was substituted and what that substitution can and cannot do.

| Phase 28 needed | Phase 29 substituted | Substitution is adequate for | Substitution is **inadequate** for |
|---|---|---|---|
| Whether buyers feel the problem | Public complaint literature, LSP guidance, forum vocabulary (`02` §3–5) | Establishing the problem exists and its shape | Establishing **prevalence** or intensity |
| Whether buyers would pay | Published competitor pricing (`06` §5) | Establishing that a market exists with paid tiers | Establishing **willingness to pay for evidence specifically** |
| Which objections arise | RFP guidance, tender requirements, security questionnaires (S8, S12, S13, S39) | Predicting objections accurately | Knowing **which objection kills a deal first** |
| How decisions are made | Published procurement mechanics (S15, S16, S14) | Understanding formal gates | Understanding **informal** influence and champion dynamics |
| Whether the message lands | Nothing | — | **Everything.** No proxy exists. |

**Conclusion.** The substitution is good enough to **disqualify** positions (it did: `05` disqualified three of five) and **not good enough to select** one with confidence (`05` §3.1 records a three-point margin). Phase 29's recommendation should be read as *the least-bad hypothesis supported by public evidence*, not as validated strategy.

**What must not happen downstream.** No document in this repository may describe Phase 29's conclusions as "validated with customers," "confirmed by buyers," or "tested in the market." They were not.

---

## 3. Assumptions this package rests on

Each is load-bearing. If one is false, the dependent conclusions fail.

| # | Assumption | Where it is load-bearing | If false |
|:--:|---|---|---|
| A1 | A buyer for a tool like this exists at a size VeritasCAT could serve | Whole commercial strategy | No strategy is executable; `06` becomes moot |
| A2 | ISO 17100 (or its national equivalents) will remain the procurement vocabulary for translation quality | `05`'s recommended position, `08`'s content plan | Position loses its anchor. **Note: ISO/AWI 17100 is in revision (S5)** — the *concept* of documented process will survive, the clause structure may not |
| A3 | LSPs and institutional units access purchase decisions through a person who can be reached without a sales team | `06` §6 | Self-serve would become necessary — which the product cannot support |
| A4 | "Records that travel with the delivery" is a comprehensible idea to a non-technical buyer | `05`, `07` | The evidence page fails; position collapses to E (`05` §2E) |
| A5 | Public competitor documentation is a reasonable proxy for competitor capability | `01`, `03` | Differentiation scores shift; possibly upward for us (if competitors do less than documented) or downward |
| A6 | The repository inspected is the complete, current product | `04` entirely | Capability claims are wrong |
| A7 | The owner can supply legal/company/contact facts | `07` §6, `06` §6.1 | `/about` stays blocked; no CTA is possible at all |

---

## 4. Risks, ranked by severity

Severity combines likelihood and damage. The order is the order in which these should worry the owner.

### R1 — The evidence position may be unwanted (Phase 28's risk, **narrowed but not closed**)

- **Status change.** Phase 28 could not resolve it. Phase 29 **partially** resolves it: one class of evidence is clearly wanted (**ISO 17100 documented process — A-strength**, `02` rank 1), and a different class is unsupported (**cryptographic delivery verification — no demand document found**, `03` §4).
- **Residual risk (High severity, Medium likelihood).** The wanted class may be a *table stake* rather than a differentiator — something a buyer expects from any TMS, which Smartling's and Phrase's documented audit trails suggest (`03` §2.3). If so, "evidence" is not a position at all and the recommendation collapses to E.
- **Test.** `05` §4 item (1): read twenty public tenders and count how often evidence requirements appear and in what form.
- **Mitigation if it materialises.** The fallback is not a new category; it is a **capability** proposition (provable revision, client-safe reporting) sold without a category claim. That is less exciting and more honest.

### R2 — The certification gap blocks the better-funded segment

- **Severity: High. Likelihood: High** for Segment B; Medium for small LSPs.
- **Mechanism.** Published procurement requires ISO 17100 evidence from the *provider* and security certifications from the *vendor*; VeritasCAT holds none (`04` §12). A security questionnaire ends the conversation regardless of product quality (`06` §3, objections 1–2).
- **Consequence.** The segment with the **strongest** problem evidence (`02` §4) is the one hardest to sell into. This is the central strategic tension of the package.
- **Mitigation.** Do not fight it. Target A′ (LSPs bidding into frameworks) and small institutional units where the security screen is lighter; pursue readiness, not a claim; disclose in `/limitations`.
- **What must not happen.** Marketing that implies certification, or a sales conversation that defers the disclosure. Both convert a lost deal into a damaged reputation.

### R3 — No reference customers

- **Severity: High. Likelihood: Certain.**
- **Mechanism.** EU frameworks require three comparable references in three years (S14); ordinary diligence asks "who else uses it?" (`06` §3 objection 2).
- **Consequence.** Even a technically convinced buyer cannot champion a vendor with no references into a formal process.
- **Mitigation.** The pilot in `06` §6.3 exists to manufacture exactly one reference. It is the only honest route.

### R4 — Attestation is presented as more than it is

- **Severity: High (reputational). Likelihood: Medium** if copy discipline lapses.
- **Mechanism.** No external trusted time; no HSM; no competence records (`04` §2.2, §5.2). Adjacent to non-repudiation and qualified signatures, both permanently prohibited.
- **Consequence.** One careless clause ("legally verifiable", "proves when it was signed") creates a claim that a technical buyer can dismantle in a single question, in front of the whole evaluation panel.
- **Mitigation.** `07` §7 copy rules; the four-record table with its "does not prove" column (`07` §4.2); the `/limitations` page.

### R5 — The recommendation is not decisive

- **Severity: Medium. Likelihood: Certain.**
- **Mechanism.** D beats B by three points; D is one point above a disqualified option (`05` §3.1).
- **Consequence.** The owner may reasonably choose differently, and Phase 29 does not claim otherwise.
- **Mitigation.** Present both messages; ship the primary with the supporting message attached (`05` §3.3), so that a shift from D to B later is a copy change rather than a rebuild.

### R6 — Competitor capability is under-observed

- **Severity: Medium. Likelihood: Medium.**
- **Mechanism.** No competitor was tested. All competitor capability is state 2 at best (`01` §2). Homepages were not re-fetched (`01` §1).
- **Consequence.** Differentiation scores may be too generous. If Smartling's arbitration is client-exportable, or if Phrase's audit trail already travels with delivery, the surviving claims shrink materially.
- **Mitigation.** Before publishing any comparative implication, do a documentation pass on Smartling and Phrase specifically — the two vendors Phase 29 found most capable. That is cheap and high-value.

### R7 — The commercial plan has no owner for preconditions

- **Severity: High. Likelihood: High.**
- **Mechanism.** `06` §6.1 lists five preconditions for a CTA: monitored channel, demo capability, an offer, a defined engagement scope, and honest handling of the certification gap. **None is a research output.** They are business and engineering decisions.
- **Consequence.** The website workstream can complete and still be commercially inert.
- **Mitigation.** `10` assigns them explicitly as owner decisions with no default.

### R8 — ISO 17100 is being revised

- **Severity: Medium. Likelihood: Certain (revision in progress, S5).**
- **Mechanism.** ISO/AWI 17100 will replace ISO 17100:2015.
- **Consequence.** Content and copy anchored to specific clause structure (`§5.3.3`, `§7.5`) may date. Phase 29's own clause references are **Medium confidence** second-hand (`SOURCES.md` S5).
- **Mitigation.** Anchor copy to **requirement concepts** (documented process, second-person revision, retained records), never to clause numbers.

---

## 5. Permanent prohibitions, restated as operational rules

The standing prohibition list, converted into rules that a writer or designer can apply without re-reading the brief. **Any sentence that would breach one of these must be deleted, not softened.**

| Never claim | Because (`04` reference) | The honest alternative |
|---|---|---|
| SOC 2, ISO 27001, GDPR certification | None held (§12) | "Controls include RBAC, tenant scoping, MFA, signed webhooks" |
| "ISO 17100 compliant/certified" | None held; certification is organisational, externally audited (S5) | "Records shaped to ISO 17100's documented-information requirement" |
| Contractual or uptime SLA | Internal SLA only (§6) | "Internal SLA tracking with business calendars" |
| Legal non-repudiation, qualified electronic signature | No trusted time, no QES (§2.2) | "Integrity of the delivered package" |
| FIDO2 / WebAuthn | Not present (§9) | "TOTP MFA" |
| Out-of-the-box Okta / Microsoft Entra | Not present; OIDC present and off by default (§9) | "OIDC SSO, disabled by default" |
| SDK / marketplace / connector counts | None exist (§9) | "API, signed webhooks, OpenAPI contract" |
| Active scheduled jobs, SMTP delivery, automated operations | All workers `--once`; lifespan registers nothing (§10) | "Operators run the worker once per cycle" |
| Translation accuracy %, performance benchmarks, MQM scores, κ values | None produced on real work | "Method and framework are documented; no benchmark claimed" |
| Customer logos, testimonials, awards, adoption statistics | None exist | Disclose the absence (R3) |

**Two additional rules Phase 29 adds from its own findings:**

- **Never imply reviser competence is recorded.** No competence/qualification model exists in the backend (`04` §5.2). "Complete audit trail" is prohibited on this basis.
- **Never state a capability as operational.** Nothing has been exercised end-to-end. Use "records", "computes", "blocks" — not "delivers automatically", "runs nightly", "has been used on".

---

## 6. Hypotheses that remain unvalidated

Each is stated so that it can be tested and, if necessary, discarded. **None may be presented as a finding.**

| # | Hypothesis | Where it appears | How to test | If false |
|:--:|---|---|---|---|
| H1 | LSPs bidding into institutional frameworks feel acute pain assembling process evidence | `06` §1.2, §2 | Interview-free proxy: examine what bid teams publish about the process; then the pilot | A′ entry point weakens; B becomes the only entry |
| H2 | Buyers would accept a provider-issued attestation as evidence in place of their own test | `03` §4 | Twenty-tender review; then direct conversation | Attestation stays a technical detail permanently |
| H3 | Regulated corporate teams (B′) behave like institutional units | `02` §5 | Segment interviews / RFP review | Segment model reverts to Phase 28's two |
| H4 | Reviewer calibration (κ) has latent demand that will emerge as LQA matures | `03` §2.4 | Content performance on item 3 (`08` §3); consultant commentary over time | κ stays an internal credibility feature |
| H5 | Disputes over altered/misattributed deliverables are rare rather than common | `03` §4.5 | Any public dispute data; provider anecdotes in volume | **If common, the attestation verdict changes** — `03` §4 must be re-run |
| H6 | "Records that travel with the delivery" is comprehensible without prior knowledge | A4 | Comprehension testing with technical non-buyers (`05` §4 item 4) | The evidence page fails; message reverts to plain capability |
| H7 | Clients of LSPs (not the LSP itself) would value client-safe reporting | `03` §2.7 | Ask LSPs what they currently send to clients and what gets questioned | Client-safe framing weakens to ordinary reporting |
| H8 | The limitations page increases rather than decreases credibility | `07` §5 | Cannot be tested before traffic exists | Revert to conventional disclosure placement |

---

## 7. What Phase 29 would do differently with more access

Recorded because it defines the research debt Phase 29 is handing forward, in priority order:

1. **Twenty public tenders/requirements documents**, coded for evidence requirements. Resolves R1 and H1/H2 cheaply and without buyer contact.
2. **A documentation pass on Smartling and Phrase** specifically (not homepages — help centres), to check whether their arbitration and audit trail are client-exportable. Resolves R6.
3. **One competitor trial** on the two vendors above, to convert state 2 into state 1. Would be the first testing Phase 29 was forbidden to do.
4. **Keyword volume validation** on Tier 1 and Tier 3 lists (`08` §1). Cheap, immediately actionable.
5. **Comprehension testing** of the primary message with technical non-buyers. Partial substitute for interviews, and honest about being partial.
6. **Then, and only then**, buyer conversations — with a specific hypothesis to test (H1, H2, H5), not an open-ended discovery goal. Phase 28's "ten conversations" was the right *instinct* attached to the wrong *instrument*: ten unstructured interviews produce anecdotes; three targeted tests of named hypotheses produce evidence.

---

## 8. Final statement of confidence

| Conclusion | Confidence |
|---|---|
| Competitors document MQM scoring and adjudication; delivery attestation is not documented by any of the twelve | **High** |
| The strongest evidenced buyer problem is ISO 17100 documented-process evidence | **High** |
| Deterministic QA and reporting are table stakes, not differentiators | **High** |
| Reviewer calibration is differentiated but not yet demanded | **Medium-High** |
| Enterprise identity/certification is a gap, not a differentiator | **High** |
| Signed delivery attestation is technically distinctive and commercially unproven | **Medium-High** (verdict: do not lead) |
| "Translation workflow and evidence" is the best of five positions | **Medium** (narrow margin) |
| Phase 28's category and H1 should be withdrawn | **High** |
| Anything about price, conversion, market size, or buyer willingness to pay | **Unknown — and deliberately not estimated** |
