# 05 — Positioning Alternatives and Recommendation

**Phase 29 · research date 2026-10-27**

**Instruction followed:** score five positioning alternatives; recommend one primary and one supporting message; **do not retain Phase 28's position by default**; if no clear winner exists, say so.

**Result in one line.** There is no clear winner. One alternative is the best of five and is recommended, with a stated modification and a stated weakness. **Phase 28's category and headline are both withdrawn.**

---

## 1. The scoring model, and a warning about how to read it

Nine dimensions, each scored 1–5 against the evidence in `01`–`04`. For **overclaim risk the scale is inverted** (5 = lowest risk), so that every column reads the same way: higher is better.

| Dimension | What a 5 means |
|---|---|
| **Comprehension** | A buyer understands the claim on first reading, without a glossary. |
| **Differentiation** | A competent competitor cannot say the same thing and be believed. |
| **Capability alignment** | The claim is true of the software today, at the precision `04` allows. |
| **Public problem evidence** | `02` contains **A**-strength evidence that buyers have this problem. |
| **Competitor defensibility** | Hard for an incumbent to neutralise by shipping a feature or rewriting a page. |
| **Commercial credibility** | Believable from a vendor with no customers, no certifications and no live deployments. |
| **Search discoverability** | The words are ones buyers actually use when looking for software. |
| **Overclaim risk (inverted)** | The claim survives a hostile technical or procurement reader. |
| **Future-proofing** | The claim gets *more* valuable over the next three years, not less. |

### 1.1 Why the raw sum is misleading, and the gating rule applied

A naive sum rewards safety. The safest possible position — "we are a translation management system" — scores well on comprehension, credibility, discoverability and overclaim risk while being **worth nothing**, because it gives no reason to choose us. Ranking by total would therefore select the least useful option.

**Phase 29 applies a gating rule before ranking:** *an alternative scoring ≤2 on **both** Differentiation and Competitor defensibility is disqualified regardless of its total*, because a position that cannot be defended is a description, not a position. Gating dimensions are marked **⛩**.

This rule is a judgement, not a measurement. It is stated openly so it can be argued with, and the ungated totals are shown alongside so nothing is hidden.

---

## 2. The five alternatives, scored

### A — Institutional Language Operations

| Dim | Score | Reasoning |
|---|:--:|---|
| Comprehension | **2** | "Language operations" is diffuse and already means something specific to others. "Institutional" is ambiguous between *public institution* and *enterprise-grade*. |
| Differentiation ⛩ | **2** | **Unbabel positions as a "language operations platform"** (S32, and its G2 category text names it as such). Practitioners already use "LangOps" as a wish-phrase (S30). We would be joining a phrase, not owning one. |
| Capability alignment | **2** | LangOps connotes orchestration across a stack — connectors, hubs, automation. VeritasCAT is a CAT/TMS with strong evidence features, not an orchestration layer. |
| Public problem evidence | **3** | "Institutional" is well supported (**A**, S15/S16/S17). "Language operations" adds no evidence at all. |
| Competitor defensibility | **2** | Any incumbent can adopt the phrase in a launch post. Unbabel already has. |
| Commercial credibility | **2** | Claiming an operations category with zero customers and no certifications invites a comparison we lose immediately. |
| Search discoverability | **1** | No one searches "institutional language operations". It is a phrase invented inside vendor marketing. |
| Overclaim risk | **2** | High — implicitly promises orchestration breadth we do not have. |
| Future-proofing | **3** | The category may grow; we would not own it. |
| **Total** | **19/45** | **Disqualified** (Differentiation and Defensibility both ≤2). |

**Verdict: withdraw.** Phase 28's chosen category fails the two tests that matter most. It fails on comprehension, it is already occupied, and it is unsearchable.

---

### B — Verifiable Translation Delivery

| Dim | Score | Reasoning |
|---|:--:|---|
| Comprehension | **4** | "Verifiable" is a real word buyers understand, though it needs one sentence of explanation ("anyone can check that the file is the one we signed"). |
| Differentiation ⛩ | **4** | Among the twelve platforms, **state 4** — nothing documented (`01` §4.1). Two small specialists sell a version of it, so not novel, but no platform claims it. |
| Capability alignment | **4** | Attestation is genuinely well built (`04` §2). Marked down because **trusted time is absent, competence records are absent, and portability is unproven**. |
| Public problem evidence | **2** | **The weakest column in the whole exercise.** No procurement document, RFP guidance or buyer statement in the register asks for cryptographic verification; S62 records the negative finding; the buyers with the most sophisticated regimes built *administrative* verification instead (S15/S16/S17). |
| Competitor defensibility | **4** | Genuinely hard to copy — offline verifier, key registry, rollover discipline. Easy to *claim*, hard to *do*. |
| Commercial credibility | **2** | Claiming verifiability while unable to pass an ISO 27001 / SOC 2 procurement screen (`01` §4.8) is an awkward juxtaposition. Worse, "verifiable" invites the question "proven when, by whom?" — and the honest answer exposes the trusted-time gap. |
| Search discoverability | **1** | Nobody searches this. It is a category we would have to teach. |
| Overclaim risk | **2** | Very high. Adjacent to legal non-repudiation and qualified electronic signatures, both permanently prohibited. One careless clause ("legally verifiable") would breach the prohibition list. |
| Future-proofing | **4** | Integrity of AI-mediated output becomes more valuable as volume rises. |
| **Total** | **28/45** | Passes gating. |

**Verdict: strong as a *supporting* message and as the mechanism story. Not the umbrella.** Its demand evidence is the weakest of any option while its differentiation is the highest — which is precisely the profile of a feature that impresses engineers and does not close deals (`03` §4).

---

### C — Translation Quality and Governance Platform

| Dim | Score | Reasoning |
|---|:--:|---|
| Comprehension | **5** | Instantly understood. No teaching required. |
| Differentiation ⛩ | **1** | The most crowded phrase in the category. Phrase runs a repeated, certification-backed "governance / audit trail / auditable" narrative (S26) plus MQM 2.0 scoring (S25); Smartling owns documented LQA with arbitration (S19). |
| Capability alignment | **4** | Genuinely strong — quality is the deepest part of the codebase (`04` §3). |
| Public problem evidence | **5** | **The best-evidenced option.** ISO 17100 documented information (**A**), quality disputes (**B**), reviewer inconsistency (**A/B**) — `02` ranks these 1 and 3. |
| Competitor defensibility | **1** | Cannot be defended at all. This is a frontal assault on two better-resourced incumbents on their home ground. |
| Commercial credibility | **3** | The claim is credible; the *vendor* is not yet, against Phrase and Smartling. |
| Search discoverability | **2** | Enormous volume, zero winnability — S22 shows Smartling building SEO-shaped pages for exactly this vocabulary with a far larger domain. |
| Overclaim risk | **3** | "Quality" implies outcomes we cannot demonstrate and are forbidden from quantifying. |
| Future-proofing | **2** | Will be absorbed into AI-vendor marketing, which is already happening (S25/S26). |
| **Total** | **26/45** | **Disqualified** (Differentiation and Defensibility both ≤2). |

**Verdict: withdraw as a position.** It has the best problem evidence and the worst competitive position. This is the classic error of choosing a position because the problem is real rather than because the position is winnable.

---

### D — Translation Workflow and Evidence Platform

| Dim | Score | Reasoning |
|---|:--:|---|
| Comprehension | **3** | Compound. "Workflow" is clear; "evidence" needs one clarifying clause. Acceptable, not effortless. |
| Differentiation ⛩ | **4** | "Workflow" is generic, but **"evidence" as the organising idea is distinctive** — no platform in the register organises its proposition around records that travel with the delivery. |
| Capability alignment | **5** | **The best alignment of the five.** Workflow orchestration, SOP enforcement, QA gates, MQM/adjudication, internal SLA, reporting and attestation are all evidence-producing (`04` §12). The claim describes what the code *is*. |
| Public problem evidence | **4** | Evidence demand is **A** (ISO 17100 documented information, audited by sampling — `02` rank 1); workflow demand is universal. S7's "the project file must show that required activities happened" is close to a product brief. |
| Competitor defensibility | **3** | Contestable in part — incumbents can ship "evidence" pages. Harder to ship the *record semantics* (attributed adjudication, per-delivery revision proof, client-safe composition). |
| Commercial credibility | **3** | Plausible and modest. Marked down because "platform" is a strong word for a system with no live deployment, and because **competence records are missing** (`04` §5.3), which weakens the ISO 17100 half of the story. |
| Search discoverability | **2** | "Translation workflow" has real demand; "evidence platform" has none. Partial. |
| Overclaim risk | **3** | "Evidence" is defensible *if* phrased as records. It becomes an overclaim the moment it implies certification or assurance. |
| Future-proofing | **4** | Evidence value rises with AI volume and with explainability expectations (S61, **Low confidence**). |
| **Total** | **31/45** | Passes gating. **Highest of the four that pass.** |

**Verdict: recommended primary — with two modifications (§3.2).**

---

### E — Enterprise CAT/TMS for LSPs and Institutional Translation Units

| Dim | Score | Reasoning |
|---|:--:|---|
| Comprehension | **5** | Perfectly clear. It is a category descriptor. |
| Differentiation ⛩ | **1** | Zero. Every competitor in the register is this. |
| Capability alignment | **5** | Perfectly accurate. It *is* a CAT/TMS for LSPs. |
| Public problem evidence | **4** | Both segments demonstrably buy CAT/TMS. |
| Competitor defensibility | **1** | The worst possible position: head-on competition with Trados, memoQ, Phrase and Smartcat on their turf, with **25 formats against advertised 50+, 80+, 100+ and 77** (`04` §8). |
| Commercial credibility | **4** | Highly credible. Nothing overstated. |
| Search discoverability | **4** | "TMS for LSPs" has genuine search demand. |
| Overclaim risk | **5** | Lowest of all five. |
| Future-proofing | **3** | Stable category; brutal competition. |
| **Total** | **32/45** | **Disqualified** (Differentiation and Defensibility both ≤2). |

**Verdict: this is the honest description of the product, and it is not a position.** It scores highest on the raw total precisely because it risks nothing and claims nothing — which is the flaw in additive scoring that §1.1 exists to correct. It answers "what is it?" and leaves "why you?" completely unanswered.

---

## 3. Recommendation

### 3.1 The ranked result

| Rank | Alternative | Total | Gated? | Outcome |
|:--:|---|:--:|---|---|
| 1 | **D — Translation Workflow and Evidence** | 31 | Pass | **Recommended primary** |
| 2 | B — Verifiable Translation Delivery | 28 | Pass | **Recommended supporting** |
| 3 | E — Enterprise CAT/TMS for LSPs | 32 | **Fail** | Accurate description, not a position |
| 4 | C — Quality and Governance Platform | 26 | **Fail** | Best problem, worst defence |
| 5 | A — Institutional Language Operations | 19 | **Fail** | Withdraw |

**Honest caveat, stated as instructed:** D wins by three points over B and is only one point above the disqualified E. **This is not a decisive result.** D is chosen because it is the only alternative that passes gating *and* has strong capability alignment *and* has **A**-strength problem evidence. If the evidence for signed-verification demand changes (`03` §4.5), B should be re-scored and may overtake D.

### 3.2 The two modifications required before D can be used

D as written contains one word we cannot defend and one gap we must not paper over.

**Modification 1 — drop "Enterprise".** The word invites a procurement screen that VeritasCAT currently fails (`01` §4.8: no SOC 2, no ISO 27001, no integration catalogue). The target buyers in `06` are LSPs and institutional units of modest size; "enterprise" promises a tier of customer we cannot yet serve. Use **"Translation Workflow and Evidence"**, or describe the buyer rather than the tier.

**Modification 2 — define "evidence" as *records*, never as *assurance*.** `04` §5.3 establishes that competence records do not exist, so the ISO 17100 story is half-built. "Evidence" must mean: **the system produces records of what happened** — not "we prove your quality". The moment the word implies certification or guarantee, it enters the prohibition list.

### 3.3 Recommended messaging hierarchy

**Primary message (category + claim):**

> **Translation workflow and evidence.**
> VeritasCAT is a translation management system for LSPs and institutional translation units that keeps a record of who did what — so a delivered job can be explained afterwards.

**Supporting message (mechanism, used on a dedicated page and in demos):**

> **Delivery you can verify.**
> Every delivered package can be signed, and anyone holding the public key can check that the file they received is the file that was sent.

**The single sentence that ought to appear, in some form, on the homepage:**

> *Records that survive leaving the provider's system: who revised the work, how disagreements were resolved, and a client-safe account of what was delivered.*

That sentence is `03` §5's survivor. It is narrower than Phase 28's headline, it is defensible against every piece of evidence in `01`–`04`, and it describes the software rather than a market thesis.

### 3.4 What Phase 28 said, and what replaces it

| Phase 28 | Phase 29 | Reason |
|---|---|---|
| Category: *Institutional Language Operations* | **Withdrawn.** "Translation workflow and evidence" | Fails comprehension (2), differentiation (2), defensibility (2), discoverability (1); Unbabel already uses the phrase (S32) |
| H1: *"Prove the translation was done to standard."* | **Withdrawn as H1**, kept as an idea for a mechanism page | Leans on the unvalidated attestation demand (`03` §4); "to standard" implies a certification relationship we do not have (`04` §5.3) |
| Trust gap: rank 6 "mechanism evidence" is unoccupied | **Partly confirmed, partly narrowed.** Mechanism evidence is unoccupied *as a category*, but the specific mechanism Phase 28 nominated has no observed demand | `01` §4, `03` §4 |
| Win on verification mechanism, not on governance | **Confirmed in direction, corrected in content.** The winnable mechanism is *records that travel*, not *cryptographic attestation* | `03` §5 |
| Rejected axes: formats, connectors, AI quality, price, speed | **Retained and reinforced.** 25 formats vs 50–100+ advertised makes formats a losing axis (`04` §8) | `04` |
| Segments: LSPs + institutional units | **Retained**, with a B-adjacent regulated-corporate addition flagged as unvalidated | `02` §5, `06` |

### 3.5 What must never appear in any version of the message

Drawn from `04` §12 and the standing prohibitions, because a positioning exercise is where overclaims are usually introduced:

- No "certified", "compliant", "ISO 17100 compliant", "SOC 2", "GDPR certified".
- No "prove compliance", "guarantee", "assure quality", "verifiable" without the integrity qualifier.
- No "legally binding", "non-repudiation", "qualified signature", "court-admissible".
- No "enterprise-grade", "trusted by", "used by", logos.
- No accuracy percentages, MQM scores, κ values or benchmarks.
- No "automated", "scheduled", "delivered automatically" — every worker is `--once` (`04` §10).
- No "complete audit trail" — there is no competence record (`04` §5.2).

---

## 4. How this recommendation should be tested, given that interviews are impossible

Phase 28's answer to uncertainty was ten interviews. That is unavailable and Phase 29 will not simulate it. The following are the substitutes, in descending order of value, and each is achievable without a buyer conversation:

1. **Read twenty current public tenders and requirements documents** in the target segments and count how often each of the three message elements appears: (a) documented revision records, (b) competence/qualification evidence, (c) any form of delivery integrity. Phase 29 found one authority (**S15**) with a clear pattern; twenty would establish it. **This is the single highest-value next research action** and it directly tests D versus B.
2. **Instrument the site before writing copy at volume.** Publish the primary message and measure which clarifying clause readers click through to. Behavioural evidence is weaker than interviews and far stronger than internal debate — but it requires traffic, which does not exist yet (`06` §6).
3. **Watch competitors for the signal in `03` §4.5**: a help-centre article or product page adding delivery attestation would move B's differentiation score and change the recommendation.
4. **Test comprehension with the one audience available without a sales conversation**: technical evaluators (engineers, security reviewers) who read the site and the repository. They are not buyers, and their reaction tests *comprehension and overclaim risk* only — **not** demand.
5. **Do not** treat internal agreement, a well-argued document, or this recommendation as validation. All five alternatives were scored from public evidence and code. **None of them has been seen by a buyer.**

**What would falsify D quickly:** if the twenty-tender review in (1) shows that buyers routinely require *provider-side delivery integrity evidence*, D's advantage over B collapses and B becomes primary. If the review shows buyers only ever require revision records, D is confirmed and B is demoted to a technical page — which is where Phase 29 has provisionally placed it.
