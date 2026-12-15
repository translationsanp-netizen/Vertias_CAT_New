# Phase 29 — Evidence-Based Market Validation and Commercial Positioning Stress Test

**Research date:** 2026-10-27
**Base commit:** `5bf808e` (Phase 28 merge)
**Status:** complete as research; conclusions are provisional and the dependencies are stated in every document
**Scope:** documentation only. No application source, database, deployment, integration or public claim was changed.

---

## 1. What Phase 29 was for

Phase 28 produced a commercial strategy on the strength of twelve competitor homepages and three pricing pages. It ended with a declared risk — **R1, "the evidence position may be unoccupied because it is unwanted"** — and proposed to resolve it by interviewing ten buyers.

That resolution is unavailable: **no interviews were conducted, none were simulated, and no buyer statement appears anywhere in this package.** Phase 29 instead re-argued the whole strategy from evidence that exists in public and in this repository: vendor product documentation, **primary procurement documents**, standards-audit literature, professional-community discussion (supplementary only), academic work on reviewer agreement, and the source code itself.

The instruction was explicit: **stress-test Phase 28, do not confirm it.** The instruction was followed. Four of Phase 28's central claims did not survive.

---

## 2. The five findings that matter

### 2.1 Signed delivery verification is technically distinctive and commercially unproven — do not lead with it

Phase 28 made it the headline. Phase 29's verdict (`03` §4) is **not a lead commercial differentiator**, for three reasons:

- **No platform documents it** — a negative finding across all twelve named competitors (state 4). But **two specialist providers already sell it** (S41, S42), so it is not novel either.
- **No buyer asks for it.** Neither primary procurement document mentions cryptographic verification, hashes or client-side artefact verification (S15, S16; negative recorded as S62). Across the entire register, the artefacts buyers request are certificates, revision records, competence files, query logs, QA override logs and references.
- **The buyers with the most sophisticated quality regimes built the opposite architecture.** The Council of Europe specifies that *it* assesses deliverables against *its* Standard Quality Control Form (S15). The European Commission computes its own 0–100 quality rating, applies price reductions of up to 80%, and escalates to 50% plus termination (S16). Verification is a **buyer-side instrument with contractual teeth**, not a provider-side artefact.

It remains genuinely good engineering (`04` §2) — Ed25519, an offline verifier, four honest signature states, and key rollover retained so history stays verifiable. **Keep it, disclose its two gaps, and sell it as assurance and credibility, not as the reason to buy.**

### 2.2 The strongest evidenced buyer problem is ISO 17100 documented process

This is what the market actually pays to be assured about (`02` rank 1, evidence strength **A**):

- ISO 17100 requires documented information for in-scope processes, sampled by auditors (S6, S7, S11, S43, S44).
- The observed audit failure is **record-keeping**: "revision records are not maintained… the organisation cannot demonstrate that revision was completed for a given project because no record was kept" (S6).
- The buyer's own test is concrete: *"who revised this file, what are that person's credentials, show me the query log"* (S9).
- Advisory guidance states the requirement in almost product terms: "the project file must show that required activities happened, **not simply that they were supposed to happen**" (S7).

**That is a software problem, and it is the best-aligned problem VeritasCAT has.**

### 2.3 Three of the eight differentiators are table stakes, one is a liability

| Phase 28 differentiator | Phase 29 verdict | Decisive evidence |
|---|---|---|
| Deterministic QA gates | **Table stakes** | Smartling and Phrase document automated QA with blocking severity (state 2) |
| MQM + adjudication | **Table stakes as stated** | Smartling documents a full **arbitration** workflow with an Errors & Arbitration report (S19, S20, S24); Phrase documents MQM 2.0 scoring (S25) |
| Reporting | **Table stakes** | Every platform reports; Lokalise already gates audit logs to Enterprise |
| Reviewer calibration / κ | **Technical detail** | Genuinely unoccupied (state 4) but the demand signal is **supply-side only** — consultants tell providers to do it; no tender asks for it |
| Business-calendar SLA | **Technical detail / demo** | Thoroughly built, no buyer selects on it |
| Enterprise identity / API | **Liability** | A procurement **gate** with certification-backed incumbents; VeritasCAT has no SOC 2 or ISO 27001 |
| Governed workflow + SOP | **Support — strongest** | ISO 17100 mandates it; the defensible part is the *record*, not the workflow |
| Signed delivery attestation | **Support at most** | §2.1 above |

### 2.4 The survivors all reduce to one property

Three claims survive contact with the evidence, and they are the same claim (`03` §5):

> **Records that survive leaving the provider's system.**

- **Provable revision** — the translator and reviser were different people, and it is recorded
- **Portable adjudication** — who disputed what, and by whose authority it was resolved
- **Client-safe reporting** — a report a provider can hand to its own customer without leaking other clients or margin

### 2.5 Phase 28's category and headline are withdrawn

| Phase 28 | Phase 29 |
|---|---|
| Category: *Institutional Language Operations* | **Withdrawn.** Fails comprehension (2/5), differentiation (2/5 — Unbabel already uses the phrase), defensibility (2/5) and discoverability (1/5) |
| H1: *"Prove the translation was done to standard."* | **Withdrawn.** Leans on a demand that does not exist, and "to standard" implies a certification relationship VeritasCAT does not have |

**Replacement (recommended, three-point margin, not decisive — `05` §3.1):**

> **Translation workflow and evidence.**
> VeritasCAT is a translation management system for LSPs and institutional translation units that keeps a record of who did what — so a delivered job can be explained afterwards.

Supporting message, for a mechanism page: **"Delivery you can verify"** — any delivered package can be signed, and anyone holding the public key can check that the file received is the file that was sent.

---

## 3. What the code revalidation changed

`04` re-established capability from the repository rather than from phase documents. Three corrections:

1. **Adjudication is real and better than described.** Not a docstring: a `quality_adjudications` table with five check constraints, canonical pair ordering enforced in the database, an attributed `adjudicator_id`, an evaluation status vocabulary distinguishing `adjudicated` from `merged`, and two API routes.
2. **Reporting is narrower than claimed.** Phase 28 said "5 families / 14 reports"; the code has **5 kinds and 12 sections**. The 14 could not be reproduced.
3. **The most important absence was never noted: there are no competence or qualification records anywhere in the backend.** VeritasCAT enforces *that* the translator and reviser are different people. It does not record *what qualifies* either of them — so it can answer half of ISO 17100's documented-information requirement and cannot answer the half the buyer asks about (S9). **"Complete audit trail" is therefore prohibited**, and closing this gap is the top product recommendation (`10` P1).

Also confirmed and load-bearing: **nothing is operational.** Every worker is a `--once` CLI, the lifespan registers no scheduler, SSO is off by default, the attestation policy defaults to `optional`, and no package has been delivered. Every claim in this package is a claim about code.

---

## 4. How to read this package

| Document | Read it for |
|---|---|
| [`SOURCES.md`](SOURCES.md) | 62 sources with publisher, URL, date, access date, category, claim and **bias named**; the finding-label taxonomy; the deliberate exclusions |
| [`01-updated-competitor-research.md`](01-updated-competitor-research.md) | The **five-state availability taxonomy** replacing Phase 28's Y/Y*/—/?; the twelve competitors, honestly bounded; the eight differentiators by competitor state |
| [`02-public-buyer-problem-evidence.md`](02-public-buyer-problem-evidence.md) | Buyer problems by segment with **A–E evidence strength**; the structural problem (buyers cannot judge, providers cannot prove); a problem ranking; what remains unknown |
| [`03-competitive-differentiation-stress-test.md`](03-competitive-differentiation-stress-test.md) | All eight differentiators tested against differentiation **and** demand; **§4 is the attestation investigation**; §5 what survives |
| [`04-veritas-cat-capability-revalidation.md`](04-veritas-cat-capability-revalidation.md) | What the code actually does, method and traps, the §12 register, and 11 absolute prohibitions |
| [`05-positioning-alternatives-and-recommendation.md`](05-positioning-alternatives-and-recommendation.md) | Five alternatives scored on nine dimensions with a **gating rule** and ungated totals shown; the recommendation and its two required modifications; how to test without interviews |
| [`06-commercial-segment-and-conversion-strategy.md`](06-commercial-segment-and-conversion-strategy.md) | Decision-makers, triggers, nine objections, switching barriers, **pricing explicitly unvalidated** with a research method, and the five preconditions for any CTA |
| [`07-website-architecture-and-content-recommendations.md`](07-website-architecture-and-content-recommendations.md) | Design brief: palette tokens, two-layer architecture, page inventory, the four-record claim table, the **limitations page**, copy rules |
| [`08-seo-and-content-opportunity.md`](08-seo-and-content-opportunity.md) | Three-tier keyword model with **no fabricated volumes**; the competitive content position; the one genuine gap |
| [`09-assumptions-risks-and-unvalidated-hypotheses.md`](09-assumptions-risks-and-unvalidated-hypotheses.md) | The interview-substitution account; 7 assumptions; 8 ranked risks; prohibitions as operational rules; 8 unvalidated hypotheses |
| [`10-prioritized-roadmap.md`](10-prioritized-roadmap.md) | Tier 0 owner decisions, Tier 1 cheap research, Tier 3 product candidates ranked by demand evidence, Tier 4 commercial gates |

---

## 5. What Phase 29 could not do

Stated here because every conclusion inherits it:

| Not done | Consequence |
|---|---|
| **No buyer interviews, no simulated buyers, no invented quotes** | Willingness to pay, conversion, sales cycle and segment size are **Unknown and deliberately not estimated** |
| **No competitor product testing** | Every competitor claim is state 2 (documented) at best; **absence from marketing is never treated as absence of capability** |
| **No homepage re-fetch** | Phase 28's 2026-10-27 homepage observations are inherited and marked as such (`01` §1). Effort went to documentation and procurement instead |
| **No keyword tool** | No volume, difficulty, ranking or CPC figures anywhere in `08` |
| **No full ISO 17100 / 18587 text** | Clause-level references are **Medium confidence**, reached second-hand from sources that sell readiness services |
| **No access to live TMU/ANP or legacy VeritasCAT** | Capability rests solely on this repository |
| **Only one primary procurement document** | S15 is strong; generalisability across authorities is an **Inference** |

---

## 6. The single most useful next action

Not a page, not a feature, not a mockup.

> **Read twenty current public tenders and requirements documents and count how often they require (a) documented revision records, (b) competence/qualification evidence, (c) any form of delivery integrity.**

It requires no buyer contact, no code and no budget. It tests the one thing Phase 29 could not settle — whether "evidence" is a differentiator or a table stake (`09` R1) — and it decides between the primary and supporting messages. If buyers already treat evidence as a table stake, **the position in `05` is wrong and everything downstream of it is wasted.**

---

## 7. Standing constraints observed

- Documentation only: no source changes, no migrations, no deployment, no DNS, no indexing, no SMTP, no schedulers, no identity providers, no external integrations, no public claims.
- `/` and SSO entry untouched; homepage stays `/home`; indexing remains disabled.
- `backend/tests/browser/**` read-only; the 26-test gate untouched.
- No invented legal, company or contact details — which is why `/about` is specified but **blocked** (`07` §6).
- Phase 28's documents are preserved in full as history. Corrections are recorded in `phase28-amendments.md`, not applied by rewriting.
