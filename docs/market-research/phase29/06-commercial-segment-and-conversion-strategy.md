# 06 — Commercial Segment and Conversion Strategy

**Phase 29 · research date 2026-10-27**

**Scope discipline for this document.** It contains **no** market size, no conversion rate, no sales-cycle length, no willingness-to-pay figure, no pricing recommendation, and no pipeline forecast. None of those can be established from public sources or from a repository, and Phase 29 is prohibited from inventing them. Everything below is either a public-source observation, a structural inference with its confidence stated, or an unvalidated hypothesis explicitly labelled as one.

**The uncomfortable framing, stated up front.** VeritasCAT has no customers, no certifications, no live deployment, and nothing operational (`04` §10). Any conversion strategy must therefore begin with what a buyer can *verify*, not with what we can *claim*. This is not modesty; it is the practical consequence of `01` §4.8, where the procurement gate is a certification VeritasCAT does not hold.

---

## 1. Who actually decides — and why the answer is uncomfortable

### 1.1 The buyer is not the user

Across every source in the register, the person who feels the quality problem and the person who authorises the spend are different:

- The **PM** feels the dispute (S54); the **quality lead** owns the LQA data (S35); the **owner/MD** signs.
- In institutions, the **translation unit head** has the problem; **procurement** runs the process and gates on certificates (S8, S13, S15).
- S15 makes this concrete: the tender requires a **technical tender detailing quality assurance measures** worth 20% of quality — a document written by a bid team, not by the person who will use the software.

**Implication.** The website's primary reader is a **practitioner evaluating whether this understands their problem**, while the purchase decision runs through a **procurement function reading a checklist**. A single-audience site will fail one of the two. `07` addresses this with a two-layer architecture.

### 1.2 Decision-maker map, by segment

| Segment | Economic decision-maker | The person who feels the pain | Who can block | Evidence |
|---|---|---|---|---|
| **A — LSP (5–200 staff)** | Owner / managing director | PM, quality lead, vendor manager | The owner's own finance instinct; no procurement function at this size | S54, S34, `02` §3 |
| **A′ — LSP bidding into frameworks** | Bid/tender lead + owner | Quality coordinator | **Procurement of the end client** — must hold ISO 17100 (S8, S14, S16) | **A** |
| **B — Institutional translation unit** | Head of the unit; **procurement** for anything above a threshold | Terminologist, reviser, PM | **Procurement and IT security** — certification and questionnaire (S8, S13, S15, S39) | **A** |
| **B′ — Regulated corporate (legal, life sciences, financial)** | Legal ops / regulatory affairs / quality | Compliance reviewer | Same as B, plus legal's view of data handling | S38, S39 — **supplier-side, unvalidated** |
| **C — Corporate localization team** | Head of localization / product | Localization manager | Security review; incumbent contract | **Excluded** (`02` §5) |

**Two facts worth extracting from that table.**

1. **In Segment B, the blocker outranks the buyer.** A technical champion who loves the product can be stopped by a security questionnaire that asks for an ISO 27001 certificate VeritasCAT does not hold. No amount of quality positioning survives that gate, which is why `10` ranks certification readiness above feature work.
2. **Segment A′ is the most interesting entry point.** An LSP bidding into institutional frameworks has a *deadline and a document* — they must evidence revision workflow, error management and complaint handling (S14). If VeritasCAT can generate that evidence package, the value is tied to a winnable contract, not to a diffuse belief in quality. **This is an Inference (Medium) and it is unvalidated.**

---

## 2. Buying triggers — what makes someone look, in their own words

A trigger is only useful if it is something a buyer would recognise. Each is tied to a source.

| Trigger | What happens | Source | Strength |
|---|---|---|---|
| **An audit or surveillance audit is scheduled** | Provider must produce revision records for sampled projects; commonly finds they were never kept | S6, S11, S44 | **A/B** |
| **A tender requires ISO 17100 or "equivalent evidence"** | Bid team must assemble process evidence under deadline | S8, S14, S43 | **A** |
| **A delivery dispute turns on which file was reviewed** | "Is this the version we sent?" — blackline comparison, argument, discount | S56, S57, S58 | **B** |
| **A client complains about terminology recurring across deliveries** | Same error reappears two months later; no mechanism to close the loop | S33, S50, S54 | **B** |
| **A quality programme cannot be defended internally** | Reviewer scores look precise but vary by reviewer; the number is challenged | S35, S36, S2, S4 | **B** |
| **A new vendor is being onboarded / a client is being onboarded** | "Mirror the client's QA process" becomes a requirement | S51 | **C** |
| **Losing a bid on quality evidence rather than price** | Rarely admitted publicly; no source found | — | **Unknown** |

**Which trigger to build the site around.** The two **A**-strength triggers — *audit scheduled* and *tender requires evidence* — are the only ones with a deadline attached. A deadline is what converts interest into a decision. The dispute trigger is real but reactive and irregular; the terminology trigger is chronic and never urgent.

**Therefore the highest-value entry content is not a feature page. It is a page that answers "what does an ISO 17100 auditor actually sample, and can you produce it?"** No competitor in the register addresses that question head-on (`01` §3), and it is asked by someone with a date in their calendar.

---

## 3. Objections and how the site must handle them

Objections are ordered by how often they will appear and how fatal they are. **None can be answered by rhetoric; each is answered by disclosure or by not claiming the thing.**

| # | Objection | Why it arises | Fatal? | Honest response |
|:--:|---|---|---|---|
| 1 | **"Do you have SOC 2 / ISO 27001?"** | Standard procurement questionnaire (S8, S39) | **Yes, in Segment B** | State plainly that we do not; describe the controls that exist (RBAC, tenant scoping, MFA, signed webhooks, session revocation — `04` §9) and put certification on the roadmap with no date promised. **Never imply compliance.** |
| 2 | **"Who else uses it?"** | Reference checking is standard; three comparable references are required in EU frameworks (S14) | **Yes, in Segment B and A′** | We have none. Disclose it and offer the alternative: a technical evaluation of the repository, a demonstration, and a paid pilot scoped to one bid. **Do not fabricate a pilot.** |
| 3 | **"How is this different from Phrase/Smartling?"** | They advertise governance, audit trail and MQM (S25, S26, S19) | No, if answered precisely | Do not claim superiority on quality scoring. Claim the narrower thing: **records that travel with the delivery**, provable revision, client-safe reporting. Concede that they have certifications and integrations we do not. |
| 4 | **"Does it integrate with our stack?"** | 200+ integrations at Phrase (S26); Crowdin claims 700+ | **Yes, in Segment C — excluded** | In A/B, integration depth matters less than in C, but a CMS/Git connector will be asked for. Currently: API + signed webhooks + OpenAPI contract, **not** a catalogue (`04` §9). Say so. |
| 5 | **"Can it handle our volume/languages?"** | Fair diligence | No, if unscoped | There is no volume or language-count claim to make. `04` establishes 25 formats and 4 MT provider kinds; it establishes nothing about throughput. **No performance claim.** |
| 6 | **"Is your quality score trustworthy?"** | The buyer may know the literature | No, if answered honestly | This is our strongest technical answer: κ, adjudication with attributable authority, drift detection, and the code's own framing that a score is *a claim about a policy* (`04` §3.1). Answer with method, never with a number. |
| 7 | **"What happens when we leave?"** | TM/termbase lock-in is a stated buyer concern (S12, S33) | No — **an opportunity** | Exportability and TM/TB ownership are things to lead on, because incumbents are criticised for exactly this (S33: "if the vendor owns the TM, switching later gets expensive"). |
| 8 | **"Is this AI?"** | Every competitor leads with AI (Phase 28: 12/12) | No | VeritasCAT has MT integration but is not an AI-translation company. Do not pretend otherwise, and do not deride AI either — the buyer is likely using it. Position as *the record layer around whatever produced the text*. |
| 9 | **"Who are you?"** | No company history, no brand | **Potentially** | No legal/company/contact details may be invented (standing constraint). This must be resolved by the owner before any CTA exists. |

**Structural observation.** Four of the nine objections (1, 2, 5, 9) cannot be answered by any copy, page or design. They are **facts about the business** that must be fixed or accepted. This is why `07` specifies a site with no CTA until they are addressed, and why `10` orders the roadmap around them rather than around features.

---

## 4. Switching costs and migration

What actually stops a buyer leaving an incumbent — used here to understand what we must overcome, not to plan an attack.

| Barrier | Mechanism | Source | Can we neutralise it? |
|---|---|---|---|
| **TM/TB lock-in** | The incumbent holds the language assets; export is possible but re-import and re-qualification are effortful | S12, S33 | **Partly** — by making import/export and asset ownership a first-class, documented promise. This is a *policy* commitment, not a feature. |
| **Institutional memory of the brand's voice** | "Most teams stay, because switching means rebuilding the institutional memory your vendor built" | S33 | No. Only time and a pilot overcome this. |
| **Linguist bench familiarity** | Freelancers know the incumbent's CAT tool; retraining is real cost | S29, S30 | Partly — 25 formats and standard XLIFF variants reduce friction (`04` §8) |
| **Procurement re-approval** | A new vendor restarts the security review | S8, S13 | No — and this is fatal without certifications |
| **Integration rework** | Connectors must be rebuilt | S26, S32 | No |
| **Contract term** | Framework contracts run ~4 years (S14) | **A** | No — this is why displacement selling is a poor strategy at the outset |

**Conclusion (Inference, High).** VeritasCAT cannot win by displacement. The realistic first buyer is an organisation that is **not currently served by a heavyweight TMS** — a small LSP running spreadsheets (S30) or an institutional unit with an internal tool — or one **adding a capability for a specific bid**. `10` reflects this.

---

## 5. Pricing: explicitly unvalidated

Phase 29 did **not** establish willingness to pay, and will not guess. What can be said is what the market *publishes*, which is a fact about competitors, not about acceptable price:

| Published anchor | Figure | Source | Caveat |
|---|---|---|---|
| Trados Go / Freelance / Ultimate | £24 / £34 / £45.72 per month, word-metered (1m words/yr) | Phase 28, 2026-10-27 | Individual/freelance tier; says nothing about LSP or institutional pricing |
| Lokalise | $149 / $379 / $1,049 per month | Phase 28 | **SSO and audit logs Enterprise-only** — evidence that evidence-features are monetised as tier gates |
| Smartcat | from $1,200 per year | Phase 28 | SLA productised per tier |
| memoQ | from $252.08 per month | S34 | Third-party listicle, **state 3** |
| Matecat | free | Phase 28 | Open-source-adjacent |
| Phrase, XTM, Smartling, TransPerfect, Across, Crowdin, Wordfast | **not published** | Phase 28 | Enterprise pricing is quotation-based — the normal pattern for the segments VeritasCAT targets |
| Per-word service rates (context only) | $0.09–$0.40/word human; $0.05–$0.15 MTPE; $30–$55/page certified | S5-adjacent trade source, `02` | **Service pricing, not software pricing. Do not conflate.** |

**What this does and does not tell us.** It tells us the market has an established per-seat/per-month band for individual and small-team tiers, and that enterprise pricing is opaque and negotiated. It tells us **nothing** about what an LSP would pay for evidence capability specifically. S34's claim that "best value shows up once you're managing multiple vendors at volume" is a vendor assertion (**state 3**).

### 5.1 Proposed pricing research method

Because Phase 29 cannot run interviews, the method must be designed for whoever *can*. It must avoid the standard traps (asking "what would you pay?" produces a number anchored on nothing).

**Method: value-anchored, decomposed, with a revealed-choice test.**

1. **Anchor to a real cost, not to a competitor's price.** The winnable anchor is the cost of the *trigger*, not the cost of software: the labour hours a bid team spends assembling process evidence, and the revenue at risk on a tender that requires it. Ask for those two numbers, not for a price.
2. **Decompose before pricing.** Show three capability layers separately and ask which they would pay for independently: (i) provable revision / audit evidence, (ii) quality measurement with adjudication and κ, (iii) signed delivery verification. `03` predicts (iii) is the weakest; the research should be able to falsify that.
3. **Use a revealed-choice instrument, not a stated-preference one.** Offer a scoped paid pilot for one tender or one audit cycle at a concrete price, with a refund condition. A "yes" to a real invoice is data; a "yes" to a survey is politeness.
4. **Test the packaging question that Phase 28 assumed.** Lokalise gates audit logs to Enterprise. Ask whether evidence features should be a **tier gate** (higher ACV, fewer buyers) or **included** (differentiation for everyone). This is a packaging decision, not a price decision, and it is cheaper to test.
5. **Segment the sample deliberately** — LSP owners, institutional translation heads, and regulated-corporate compliance leads are three different pricing conversations. Do not average them.
6. **Record refusals.** A refusal reason ("we would never buy this without ISO 27001") is worth more than a price point and should be logged verbatim.

**What Phase 29 recommends the owner NOT do:** publish a price on the website before (3) has been attempted. A published price creates a reference point that is then hard to move, and it invites a comparison against Lokalise's $149 entry tier that VeritasCAT would lose on breadth.

---

## 6. Conversion path, and why there must not be a CTA yet

Phase 28 proposed a staged conversion model (S1–S5) with hard gates. Phase 29 re-examined it and **endorses the staged discipline but rejects the implication that a CTA can be added once the site is polished**. The blockers are not design problems.

### 6.1 The five preconditions for any CTA

A CTA means asking a stranger to do something that creates an obligation on our side — a form submission that must be answered, a trial that must be supported, a demo that must be scheduled. Each requires a capability that does not currently exist.

| # | Precondition | Current status | Why it is blocking |
|:--:|---|---|---|
| 1 | **A monitored inbox or channel with a named human owner** | **Does not exist.** No contact details may be invented (standing constraint) | A form that nobody answers is worse than no form — it converts interest into a negative impression permanently |
| 2 | **A person who can actually run a demo** | Unknown/undecided | `04` confirms nothing is operational; a demo requires a running seeded environment |
| 3 | **Something to give in exchange** | Partial — the repository and documentation are real assets | With no customers and no certifications, the only credible offer is technical proof |
| 4 | **A defined scope for a first engagement** | **Proposed below** (§6.3) | Without it, "get in touch" invites an enterprise expectation we cannot meet |
| 5 | **Honest handling of the certification gap** | Not drafted | The first security questionnaire will surface it; it must be pre-empted in writing, not improvised |

**Phase 29's recommendation: no form, no "book a demo", no "start free trial", no pricing page CTA until (1)–(5) exist.** A public site may be published with a single low-friction, honest action — see §6.4 — but nothing that implies sales capacity.

### 6.2 Is a trial, walkthrough or sales-led motion credible?

Assessed against the evidence rather than against preference.

| Motion | Credible today? | Reasoning |
|---|---|---|
| **Self-serve free trial** | **No** | Requires a hosted multi-tenant operation, onboarding, and support. Nothing is operational (`04` §10); SSO is off by default; there is no billing. It also mis-sells the product: the value is in records accumulated over a job, which a 14-day unattended trial will not produce. |
| **Guided walkthrough (screen-share)** | **Yes, conditionally** | Feasible with a seeded environment and one competent presenter. This is the best fit: the capability is demonstrable in 20 minutes and the questions it invites (κ, adjudication constraints, attestation states) are exactly the questions we can answer well from code. **Requires precondition (2).** |
| **Sales-led / enterprise** | **No** | VeritasCAT cannot pass the procurement gate (no SOC 2 / ISO 27001), cannot supply references (none exist), and has no integration catalogue. A sales-led motion into Segment B would consume effort and end at the security questionnaire. |
| **Paid pilot scoped to one bid or one audit cycle** | **Yes — recommended** | Ties the purchase to the A-strength triggers (§2), produces a real reference if it succeeds, and creates the disclosure record that later replaces "who else uses it?". Requires a defined scope (§6.3). |
| **Technical evaluation of the repository** | **Yes — and unusual** | For a buyer with an engineering function, granting read access to a 2,489-test codebase with an offline verifier is stronger evidence than any marketing claim. It leans into the one thing VeritasCAT genuinely has. **Requires an explicit decision to allow it.** |

### 6.3 Proposed first-engagement scope

Not a price, a *shape*: one LSP bidding into one framework tender, or one institutional unit facing one surveillance audit. Deliverable: a record set for that single bid or audit — revision evidence, adjudication record, client-safe report — produced in VeritasCAT from real (or realistically anonymised) project data. Success criterion defined in advance by the buyer: **"the auditor/bid team accepted the evidence."**

This is deliberately narrow. It is the only scope in which the product's actual strengths (records, provenance, honest states) meet a real deadline, and it produces the two assets VeritasCAT most lacks: a reference and a case study. It also fails cheaply if the thesis is wrong (`09` §7).

### 6.4 What the site may do before a CTA exists

In order of increasing commitment, all defensible without sales capacity:

1. **Publish the documentation openly** — the capability register (`04` §12), the attestation design including its limitations, and the verification procedure. This is the strongest honest signal available.
2. **Publish a technical "how verification works" page** with the public-key pinning instruction, including the disclosure that timestamps are not externally anchored.
3. **Offer a downloadable, offline verifier** so a sceptical engineer can check a sample package without talking to anyone.
4. **A single "talk to us about a pilot" mail link — only once precondition (1) is genuinely met.**

Nothing above requires claiming a capability we lack, and none of it will embarrass the owner in a procurement review.

---

## 7. What would make this strategy wrong

Recorded so the strategy can be falsified rather than defended:

1. **If Segment A′ (LSPs bidding into frameworks) does not actually feel the evidence-assembly pain.** The inference rests on S14's list of required bid evidence and S8's characterisation of tender triggers — both secondary. **Unvalidated.**
2. **If certification is not actually a gate at the deal sizes VeritasCAT can serve.** EU frameworks specify turnover minimums of €200k–€1M (S14), which may mean the *small* LSPs who could buy us are not the ones bidding. **Unknown.**
3. **If the regulated-corporate segment (B′)** proves to be where the demand is, the whole strategy points at a buyer with the heaviest procurement requirements. **Unknown.**
4. **If buyers treat "evidence" as a table stake they expect from any TMS** — plausible, given Smartling's and Phrase's documented audit trails (S19, S26) — then D's differentiation score of 4 is wrong and the position collapses to E. **This is the most likely failure mode and `05` §4 item (1) is the test for it.**
5. **If the owner cannot supply the business facts** (contact, legal identity, support capacity) that §6.1 preconditions require, then no commercial strategy is executable regardless of positioning. **Unknown, and outside the scope of research.**

**No statement in this document should be read as a forecast.** There is no basis for a forecast. There is a basis for a narrow, falsifiable first experiment, which is what §6.3 proposes.
