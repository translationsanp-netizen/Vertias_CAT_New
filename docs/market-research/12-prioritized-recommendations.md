# 12 — Prioritised recommendations

## 1. Opportunity matrix

Scored 1–5 on each axis. **Readiness** and **evidence strength** are grounded in
[`04`](04-veritascat-capability-evidence.md); **customer value** and **competitive relevance** in
[`01`](01-competitive-landscape.md)/[`03`](03-competitive-feature-matrix.md). Effort is engineering + content effort to
get to a *shippable public claim*.

| # | Opportunity | Customer value | Competitive relevance | Product readiness | Evidence strength | Effort | Score* |
|---|---|---|---|---|---|---|---|
| O1 | **Verifiable delivery page + public verification procedure** | 5 | **5** | 5 | 5 | 2 | **24** |
| O2 | **MQM / calibration methodology page** | 5 | **5** | 5 | 5 | 2 | **24** |
| O3 | **Public capability register (`/evidence`)** | 4 | **5** | 5 | 5 | 2 | **23** |
| O4 | **Homepage rewrite around the evidentiary problem** | 5 | 4 | 5 | 4 | 3 | **22** |
| O5 | **Segment split: `/solutions/lsp` + `/solutions/institutional`** | 5 | 4 | 5 | 4 | 3 | **22** |
| O6 | Screenshot/authored product evidence set (real UI captures) | 4 | 4 | 5 | 4 | 3 | **21** |
| O7 | **Operational-control page foregrounding business-calendar SLA** | 4 | 4 | 5 | 4 | 2 | **20** |
| O8 | Security posture page + compliance statement + questionnaire pack | 4 | 3 | 5 | 5 | 3 | **20** |
| O9 | API/platform page with honest limits | 3 | 3 | 5 | 4 | 2 | **19** |
| O10 | Reporting page (5 families / 14 reports, client-safe boundary) | 4 | 3 | 5 | 4 | 2 | **18** |
| O11 | Content: 6 mechanism articles (`10` §4) | 3 | 4 | 5 | 3 | 4 | **17** |
| O12 | Monthly live walkthrough (needs environment) | 5 | 3 | 2 | 3 | 4 | **17** |
| O13 | Public verification tool (paste attestation → verdict) | 4 | **5** | 3 | 4 | 4 | **16** |
| O14 | Design-partner programme → first references | 5 | 5 | **1** | **1** | 5 | **13** |
| O15 | SOC 2 Type 1 | 3 | 3 | **1** | **1** | 5 | **10** |

\* Score = value + relevance + readiness + evidence − effort (max 25). A blunt instrument, used only to order work.

**Reading the matrix**: the top four opportunities are all **content and structure on capabilities that already
exist**. That is the most important finding of this section: *the highest-return work here is writing, not building.*
Nothing in the top ten requires new engineering.

---

## 2. Top ten recommendations

| # | Recommendation | Why | Confidence |
|---|---|---|---|
| **1** | **Build `/platform/verifiable-delivery` and publish the verification procedure.** | The only genuinely unoccupied position in the market (`01` §5, `03` §4). Costs a page. | **High** |
| **2** | **Reposition the homepage around "Prove the translation was done to standard."** | Current page leads with architecture; the buyer leads with a problem. Copy and structure only. | **High** |
| **3** | **Elevate MQM from a feature to a pillar page with the calibration methodology.** | Every competitor sells quality as AI inference; none sells adjudicated, calibrated judgement (`03` §3). | **High** |
| **4** | **Publish `/evidence`: capability register + dated "what we do not claim".** | The trust asset available without certification, logos or scale (`11` §2). | **High** |
| **5** | **Split solutions into LSP and Institutional; delete "enterprise" as a label.** | "Enterprise" is the emptiest word in this market; the two segments have different evidentiary obligations. | High |
| **6** | **Demote the 25-format claim; stop competing on breadth.** | 25 vs 50–100+ is a measurable loss (`03` §7). Keep the number, move it to the production page. | **High** |
| **7** | **Foreground business-calendar SLA as a named capability.** | Nobody else models working time (`03` §9). Low effort, real differentiation, and only an LSP PM knows it matters. | High |
| **8** | **Publish the compliance statement verbatim, and keep it unsoftened.** | The one place where overclaiming would destroy the entire positioning (`11` §4). | **High** |
| **9** | **Stage conversion: no form, no demo CTA, no trial until the channel and environment exist.** | A dead form is worse than no form for an evidence-led brand (`09` §3). | **High** |
| **10** | **Validate R1 before committing: talk to 10 LSPs and ask whether clients actually demand quality evidence.** | The entire strategy rests on this assumption, and it is *not* settled by desk research (`05` §12). | **Medium** |

**Note on #10**: it is ranked last by effort-to-execute, not by importance. It is the **single most important action**
in this document, because recommendations 1–9 are worth nothing if the buyer does not want what VeritasCAT can prove.
It costs ten conversations and should run *in parallel* with the writing.

---

## 3. Sequencing

### Phase A — Validate and write *(no engineering)*
1. Run the ten LSP/institutional conversations (**#10**). Stop and revisit positioning if the answer is "speed and
   cost, not evidence".
2. Write `/platform/verifiable-delivery` and the verification procedure (**#1**).
3. Write the MQM/calibration methodology page (**#3**).
4. Write `/evidence` (**#4**).
5. Draft the compliance statement and have it reviewed for accuracy against `04` (**#8**).

**Exit criterion**: the buyer in conversation 6 stops asking "who else uses this?" and starts asking "how does the
verification work?". That is the signal the positioning resonates.

### Phase B — Restructure the site *(frontend, one PR)*
6. Homepage rewrite (**#2**), segment split (**#5**), format demotion (**#6**), SLA foregrounding (**#7**).
7. Capture the real product screenshots (**O6**) with synthetic data, clearly labelled.
8. Extend the Phase 27 accessibility/contrast suite to the new pages **before** they ship.

**Exit criterion**: the site survives three readers — buyer, PM, technical evaluator — without a salesperson.

### Phase C — Operationalise conversion
9. Establish the monitored channel; then and only then add "Request a walkthrough" (**#9**).
10. Security questionnaire pack.
11. Environment + monthly live walkthrough (**O12**).

### Phase D — Compound
12. Six articles (`10` §4).
13. Public verification tool (**O13**) after hardening D1 for public exposure.
14. Design partners → first references (**O14**).
15. SOC 2 Type 1 when revenue supports it (**O15**) — *not before, and never promised on the site*.

---

## 4. Owner decisions required before Phase B

These block work and are not research questions.

| # | Decision | Why it blocks | Recommendation |
|---|---|---|---|
| D1 | **Is any referenceable customer, pilot or design partner available?** | Determines whether `/solutions` can show anything resembling proof, and whether `05` §10 T2 is real | Answer honestly; absence is survivable, invention is not |
| D2 | **Is there a monitored contact channel?** | Blocks the only conversion action (`09` §3) | Assign a named owner and address before Phase C |
| D3 | **Hosted, self-hosted, or both?** | Determines whether "data sovereignty" can ever be claimed (Across sells it; VeritasCAT cannot today) | Needed for the institutional page |
| D4 | **Will a demo/trial environment exist, and when?** | Determines whether the conversion model is sales-led or self-serve (`09` §2) | Even a synthetic-data demo unlocks the monthly walkthrough |
| D5 | **Packaging and price model** | Blocks `/pricing` and the "on request" framing (`09` §6) | Platform-priced, not word-metered, per `09` §6 |
| D6 | **Is `/` ever to become the public homepage?** | Carried over from Phase 27; still unresolved | Leave as `/home` until a deliberate decision with the Phase 24 test contract |
| D7 | **Approval to enable indexing** | No SEO benefit until then (`10` §0) | Only after the privacy notice exists |
| D8 | **Legal review of privacy and terms** | Blocks indexing and any form | Required before Phase C |
| D9 | **Approve or reject the "institutional" label and the `/evidence` concept** | Two naming choices that carry the positioning | Approve, reject, or A/B them |

---

## 5. What the research recommends *against*

| Not recommended | Evidence |
|---|---|
| Competing on AI, formats, connectors, price or speed | All five are measured losses (`03` §9) |
| Building comparison pages against named competitors | No brand trust; legally and reputationally risky (`10` §2D) |
| A free trial or demo CTA before an instance exists | Explicitly forbidden; also commercially self-harming (`09` §9) |
| Publishing customer logos or testimonials | There are none (`04` §3, `11`) |
| Claiming or implying certification | Would invert the entire trust strategy (`11` §4) |
| Leading with "governance" as the headline word | Phrase already owns it (`02` Phrase, `05` §5) |
| Programmatic/AI-generated SEO content | Damages credibility for negligible gain (`10` §6) |
| Redesigning the visual identity | The palette is measured, differentiated and passes AA (`08` §2–3) |
| Gating the capability register behind an email | Destroys the only trust asset (`09` §9) |

---

## 6. Risks the owner should accept knowingly

| Risk | Severity | Honest statement |
|---|---|---|
| **The position is unoccupied possibly because it is unwanted** | **High** | Speed and cost may beat evidence for most buyers. Validation (#10) must precede the site build. |
| **No certification will lose procurement-gated deals** | **High** | Unavoidable until an audit exists. Partially mitigated by mechanism evidence and a questionnaire pack. |
| **"Institutional" may read as slow/bureaucratic to LSPs** | Medium | A testable label; keep the promise operational. |
| **An incumbent may ship an attestation feature** | Medium | The moat is the closed chain (QA → MQM → calibration → report → signed delivery), not the signature alone. |
| **The candour strategy may read as weakness** | Medium | A/B test the limits section; it will not be neutral. |
| **Small team, long writing programme** | Medium | Phase A is ~4 documents. Sequence strictly, and do not start Phase C before D2/D8. |

---

## 7. The one-sentence answer to the central question

> **How should VeritasCAT present itself as a credible, differentiated, enterprise-grade CAT/TMS platform that
> customers will understand, trust, and want to evaluate?**

**As the language operations platform that can prove the work was done to standard — leading with an evidence chain
(signed, client-verifiable delivery; MQM adjudication with measured reviewer agreement; SLAs in working time) instead
of the AI and breadth claims it cannot win, and backing every statement with a published, dated capability register
that includes what it does not claim.**

Everything else in this package is the working-out of that sentence.
