# Phase 28 Amendment Register

**Phase 29 · research date 2026-10-27**

**Why this file exists instead of edits.** The brief required Phase 29 to "update Phase 28 docs only where evidence supports change, **preserving original history rather than silently rewriting**." Editing Phase 28's documents in place would destroy the audit trail that shows what was believed on 2026-10-27 and why it changed. This register is therefore an **amendments layer**: Phase 28 files are untouched, and each correction below names the file, the statement, the correction, and the evidence.

**How to read Phase 28 after this.** Read it as a historical document. Where a statement appears below, this register governs. Where it does not, Phase 28 stands.

---

## 1. Summary of amendments

| Amendment | Phase 28 file | Type | Severity |
|:--:|---|---|---|
| A1 | `05-market-positioning-strategy.md` | **Category withdrawn** | Critical |
| A2 | `05-market-positioning-strategy.md` | **H1 withdrawn** | Critical |
| A3 | `03-competitive-feature-matrix.md` | **Method replaced** (Y/Y\*/—/? → five-state) | Critical |
| A4 | `03-competitive-feature-matrix.md` | Matrix values superseded for four competitors | High |
| A5 | `04-veritascat-capability-evidence.md` | Report count corrected (14 → 12 sections) | Medium |
| A6 | `04-veritascat-capability-evidence.md` | Adjudication upgraded; competence-record absence **added** | High |
| A7 | `04-veritascat-capability-evidence.md` | Operational states clarified | High |
| A8 | `05-market-positioning-strategy.md` | "Sampling vs assurance" gap **withdrawn** | High |
| A9 | `05-market-positioning-strategy.md` | Reviewer calibration demoted | High |
| A10 | `12-prioritized-recommendations.md` | Opportunity matrix superseded | High |
| A11 | `12-prioritized-recommendations.md` | "Ten interviews" **replaced** | Critical |
| A12 | `SOURCES.md` | Access-date discipline | Medium |
| A13 | `raw/observation-log.md` | Retained as-is; superseded for competitor claims | Low |
| A14 | `docs/veritascat-public-website-commercial-strategy.md` | Executive report superseded by `phase29/05` | High |

---

## 2. A1 — Category *Institutional Language Operations* is withdrawn

**File:** `05-market-positioning-strategy.md`
**Phase 28 position:** propose *Institutional Language Operations* as the category VeritasCAT creates and owns.
**Correction: withdrawn.**

**Evidence and reasoning** (`phase29/05` §2A, `phase29/01` §3):

| Dimension | Score /5 | Why |
|---|:--:|---|
| Comprehension | 2 | "Language operations" is diffuse; "institutional" is ambiguous between public-body and enterprise-grade |
| Differentiation | **2** | Unbabel positions as a "language operations platform"; Nimdzi records tools that "may label themselves as language operations (LangOps) platforms" (S32); practitioners already use "LangOps" as a wish-phrase (S30) |
| Competitor defensibility | **2** | Any incumbent can adopt the phrase in a launch post, and one already has |
| Search discoverability | **1** | No evidence anyone searches it; it is vendor-internal vocabulary |

**Replacement:** *Translation workflow and evidence* (`phase29/05` §3.3), which scores 4 on differentiation and 5 on capability alignment.

**Why Phase 28 was wrong in a way worth recording:** it reasoned from the *absence of a category label* in competitors' copy to the *availability of a category*. Those are different claims. An unlabelled position may be unlabelled because it is unexploited — or because it has been tried and does not sell. S30 and S32 show the vocabulary is already in circulation, which makes the first explanation less likely than Phase 28 assumed.

---

## 3. A2 — H1 *"Prove the translation was done to standard."* is withdrawn as the headline

**File:** `05-market-positioning-strategy.md`
**Correction: withdrawn as H1.** Retained as the idea behind the `/evidence` page and the mechanism pages (`phase29/07` §4.2–4.3).

**Two independent reasons:**

1. **It rests on a demand that no evidence supports.** The headline is a claim about *proof*, and Phase 29 found no procurement document, RFP guidance or buyer statement asking for proof of delivery (`phase29/03` §4, S62). It found the opposite architecture: buyers verify (`phase29/SOURCES.md` S15, S16).
2. **"To standard" implies a certification relationship VeritasCAT does not have.** VeritasCAT holds no ISO 17100 certification and, per `phase29/04` §5.2, does not even record the competence evidence the standard requires. Saying "to standard" invites a question the product cannot currently answer.

**Replacement:** *"Records that survive leaving the provider's system: who revised the work, how disagreements were resolved, and a client-safe account of what was delivered."*

**Note on what is preserved.** The *insight* behind Phase 28's H1 — that trust claims (certifications, awards, logos, scale, testimonials) are all unavailable to VeritasCAT, and that mechanism evidence is the remaining axis — **survives and is reinforced** (`phase29/05` §3.4). What does not survive is the specific mechanism Phase 28 nominated.

---

## 4. A3 — The four-mark matrix method is replaced

**File:** `03-competitive-feature-matrix.md`
**Phase 28 method:** `Y` / `Y*` / `—` / `?`, assembled from twelve vendor homepages fetched on one day.
**Correction: the method is superseded by the five-state taxonomy** (`phase29/01` §2). The Y/Y\*/—/? marks must not be used in any downstream work.

**Why** (`phase29/01` §1):
- A homepage is the weakest evidence class; **absence from marketing is not proof of absence** (a standing prohibition).
- The four marks do not separate *documented* from *tested*, which is the distinction Phase 29 had to judge.
- The differentiators under test live in help centres and procurement documents, invisible from a homepage. Re-fetching the same twelve pages would have reproduced Phase 28's blind spot with a newer date.

**Replacement states:** Confirmed available · Documented but not independently tested · Advertised but insufficiently documented · Not found in reviewed public sources · Unknown.

**Migration rule for anyone reading the old matrix:** every `—` becomes **state 4 (not found)**, never "absent". Every `Y` becomes state 2 or 3 depending on whether product documentation exists.

---

## 5. A4 — Four matrix values are superseded

**File:** `03-competitive-feature-matrix.md`
**Correction: specific cells superseded by documented evidence.** Phase 28's marks understated two competitors and could not have known about two documented workflows.

| Competitor | Phase 28 mark | Phase 29 state | Evidence |
|---|---|---|---|
| **Smartling** — MQM scoring | `Y*` | **State 2**, with far more depth than assumed: four severity weights, configurable Acceptable Penalty Points, raw **and calibrated** scores, three reports | S19, S20, S22, S23 |
| **Smartling** — adjudication | `—` or `?` | **State 2.** A named **arbitration** workflow: translator disputes → reviewer/manager accepts or rejects → tracked at string level → visible in an *Errors & Arbitration* report | S19, S24 |
| **Phrase** — quality scoring | `Y*` | **State 2.** QPS scored 0–100 against **MQM 2.0**, threshold-driven auto-approval, "which engine, which score, which rule, which reviewer" logging | S25, S26 |
| **XTM** — segregation of duties | not recorded | **State 2 for the organisational control.** Publicly documented §7.5/§10.5 SOD, least privilege, RBAC, regulatory-audit cooperation clause | S27 |
| Lokalise — audit logs | `Y*` | **Confirmed as a paid tier gate** (Enterprise-only), which is itself commercially significant | Phase 28 pricing capture |

**The most consequential correction is Smartling's arbitration.** Phase 28 proposed MQM + adjudication as a differentiator. A competitor documents both, plus the report. That single finding moved "MQM + adjudication" from differentiator to table stakes (`phase29/03` §2.3).

---

## 6. A5 — Report count corrected

**File:** `04-veritascat-capability-evidence.md`
**Phase 28 statement:** "5 report families / 14 reports".
**Correction:** **5 report kinds, composed from 12 declared sections**, exportable as JSON, CSV and PDF; snapshot statuses `final` and `revoked`; exactly one kind (`client_delivery`) permitted to a client portal account.

**Verification:** `backend/app/reporting/catalogue.py`, read directly — `REPORT_KINDS` (5), `REPORT_SECTIONS` (12), `EXPORT_FORMATS` (3), `SNAPSHOT_STATUSES` (2), `CLIENT_ALLOWED_KINDS` (1). The figure 14 could not be reproduced by any reading of the file.

**Action:** the number 14 must not appear in any downstream document or website copy. Correct phrasing: *"five report kinds, twelve sections."*

---

## 7. A6 — Adjudication upgraded; competence-record absence added

**File:** `04-veritascat-capability-evidence.md`

### A6.1 Adjudication was understated

**Phase 28:** listed adjudication among class-A capabilities.
**Correction: upgraded.** It is a persisted domain object, not a phrase: a `quality_adjudications` table with five check constraints (canonical pair ordering enforced in the database, distinct evaluations, constrained trigger vocabulary `disagreement|appeal|calibration`, constrained decision vocabulary), an attributed `adjudicator_id`, an evaluation status vocabulary that distinguishes `merged` (two reviewers' findings combined) from `adjudicated` (one designated authoritative), and two API routes.

**Caveat added:** the record's **portability to a client is not established**. The adjudication tables carry `document_id` and `organisation_id`; the client-safe path is restricted to `client_delivery` reports; no code reviewed wires adjudication into a delivery package. So "portable adjudication evidence" is a **candidate**, not a current capability (`phase29/03` §5).

### A6.2 A material absence was never recorded — this is the important one

**Phase 28 statement:** nothing.
**Correction: added.** **No competence, qualification or credential records exist anywhere in `backend/app/`.** A targeted search returns only unrelated hits (API-auth token "credentials", and comments about not storing secrets).

**Why it matters more than any other gap:**

- ISO 17100 requires documented translator and reviser competence with defined qualification routes (S6, S10, S11).
- The buyer's actual test is *"who revised this file, **what are that person's credentials**, show me the query log"* (S9).
- S43: buyers need to see "how linguistic competence was assessed".

VeritasCAT enforces **that** the translator and reviser are different people. It does not record **what qualifies** either of them. It can therefore answer half of ISO 17100's documented-information requirement and not the half buyers ask about.

**Consequences, carried into the rest of Phase 29:**
- "Complete audit trail" is a **prohibited** claim (`phase29/04` §12, `phase29/09` §5).
- "Provable revision" — Phase 29's strongest surviving claim — is **half-built** and must be phrased as *"prevents the translator approving their own work, and records who did"* (`phase29/04` §5.3).
- Reviser competence records become the **top product recommendation** (`phase29/10` P1).

---

## 8. A7 — Operational state clarified everywhere

**File:** `04-veritascat-capability-evidence.md`
**Phase 28 implication:** capabilities presented as available, in places reading as usable.
**Correction: every capability is either "implemented, not operational" or "confirmed in code"; none is operational.**

Verified facts behind that:
- `main.py` lifespan registers **no scheduler**; comments state explicitly that "nothing is registered in this lifespan" for both `sla_scheduler --once` and `scheduler --once`, and that there is "no scheduler, no worker".
- All **7 workers** are `--once` CLIs.
- `delivery_attestation_policy` defaults to **`optional`**; no signing key is configured.
- OIDC SSO and SCIM are **off by default**; never enabled against a real IdP.
- No webhook has been delivered to a real endpoint; no PDF generated for a real client; no package delivered.

**Consequence for copy:** present-descriptive tense only — "records", "computes", "blocks". Never "runs nightly", "delivers automatically", "has been used on". Enforced as a copy rule in `phase29/07` §7.

---

## 9. A8 — The "sampling vs assurance" gap is withdrawn

**File:** `05-market-positioning-strategy.md`
**Phase 28 position:** buyers sample and therefore cannot be assured; this is an unaddressed gap VeritasCAT can fill.
**Correction: withdrawn. The gap is not unaddressed — the buyer addressed it.**

**Evidence:**

- S17 documents that the European Parliament/DGT **knows** its 10% spot check "does not guarantee the intrinsic quality of the entire text", and responded by introducing "systematic *validation* of all marks… with a limited number of validators checking all evaluation results for consistency."
- S16 shows the Commission's response to sampling limits: a quality rating with **price reductions escalating 15% → 30% → 50% + termination**.
- S15 shows the Council of Europe's response: acceptance suspended, penalties to 100% of payment refused, contract termination for persisting failure.

**Why this matters beyond the withdrawal.** A claim that "spot checks don't prove quality" argues against a problem sophisticated buyers have already solved **administratively**, and implicitly criticises the buyer's own competence. That is a poor sales posture and it was going to be the centrepiece of Phase 28's differentiation story. It also explains something Phase 28 could not: **why the evidence position is unoccupied.** The buyers who care most about evidence built their own instrument, and the buyers who would buy one are the ones who do not have one — a smaller, less obvious market.

---

## 10. A9 — Reviewer calibration demoted from lead differentiator

**File:** `05-market-positioning-strategy.md`
**Phase 28 position:** reviewer calibration and κ as a lead differentiator.
**Correction: technical detail** — a credibility feature, not a reason to buy.

**The split that forces it** (`phase29/02` §A2):

| | Evidence | Strength |
|---|---|---|
| **The problem is real and severe** | 38% shared error annotation between two expert reviewers (S1); a single reviewer's confidence interval as wide as 25% (S4); below ~200 sentences measurement is not meaningful (S3); reviewer strictness and consistency vary measurably (S2) | **A/B** |
| **The demand is absent** | S35, S36, S37 are consultants and vendors **telling providers** to track κ. **No tender, RFP guidance or buyer document in the register asks a supplier to evidence inter-rater agreement.** | **C (supply-side only)** |

**What is preserved.** The implementation is genuinely good (`phase29/04` §3.2: integer-milli κ, explicit handling of undefined marginals, drift detection, calibration against reference) and it is **state 4 across every competitor reviewed** — the closest thing to an unoccupied capability Phase 29 found. It belongs in the technical narrative and in demo scripts, where a knowledgeable buyer will be impressed. It does not belong in the headline, because nobody is asking.

---

## 11. A10 — The opportunity matrix (O1–O15) is superseded

**File:** `12-prioritized-recommendations.md`
**Phase 28:** fifteen opportunities ranked by expected value.
**Correction: superseded by `phase29/10`**, which ranks by *what unblocks the most downstream work* rather than by attractiveness.

**The structural reason the old matrix fails:** it ranked **features** on the assumption that features drive progress. The evidence says the binding constraints are not features at all — **nothing is operational, nothing is certified, no channel is monitored, and no buyer has been consulted** (`phase29/09` R1–R3, R7). A ranking of features against an unreachable buyer is a ranking of nothing.

**Replacement tiers:**

| Tier | Content | Why first |
|---|---|---|
| **0** | Five owner decisions (channel, legal facts, certification stance, repository access, target buyer) | No default exists; each blocks the rest |
| **1** | Four cheap research actions (twenty-tender review, Smartling/Phrase doc pass, keyword validation, comprehension test) | Tests the package's weakest conclusion without buyer contact |
| **2** | Documentation packaging for the design brief | Publication of work already done |
| **3** | Seven product candidates, ranked by demand evidence — P1 = **reviser competence records** | Closes the gap that makes "audit trail" unclaimable |
| **4** | Commercial sequence C1–C5 with hard gates | No stage may skip a gate; no CTA before Tier 0 |

---

## 12. A11 — "Run ten buyer interviews" is replaced

**File:** `12-prioritized-recommendations.md`
**Phase 28 recommendation:** resolve risk R1 with ten buyer conversations.
**Correction: replaced.** The conversations cannot happen, and Phase 29 **did not simulate them**.

**Substitution, and its exact limits** (`phase29/09` §2):

| Phase 28 needed | Substituted by | Adequate for | **Not** adequate for |
|---|---|---|---|
| Do buyers feel the problem? | Public complaint literature, LSP guidance, forum vocabulary | Establishing the problem exists and its shape | **Prevalence or intensity** |
| Would they pay? | Published competitor pricing | Establishing a paid market exists | **Willingness to pay for evidence** |
| Which objections? | RFP guidance, tenders, security questionnaires | Predicting objections | Knowing **which one kills a deal** |
| How decisions are made | Published procurement mechanics | Understanding formal gates | Understanding **informal influence** |
| Does the message land? | **Nothing** | — | **Everything** |

**Honest conclusion carried forward:** the substitution was good enough to **disqualify** three of five positioning alternatives and **not good enough to select** one confidently — the margin is three points (`phase29/05` §3.1). Phase 29's recommendation is *the least-bad hypothesis supported by public evidence*, not validated strategy.

**Prohibition this creates:** no document may describe Phase 29's conclusions as "validated with customers", "confirmed by buyers" or "market-tested". They were not.

---

## 13. A12 — Source access dates

**File:** `SOURCES.md`
**Phase 28:** all sources accessed 2026-10-27, quotations preserved in `raw/observation-log.md`.
**Correction: none to the existing entries — they remain accurate for that date.** Phase 29 adds a new register (`phase29/SOURCES.md`) with its own access dates and explicitly does not present Phase 28's fetches as current.

**Two additions Phase 28 could not have made:**
- **Phase 27–28 baseline carries forward:** homepage observations are inherited, not refreshed (`phase29/01` §1). Any Phase 29 statement about a homepage is a Phase 28 observation.
- **A negative finding is now on record (S62):** neither primary procurement document mentions cryptographic verification, signed manifests, hash-based integrity, or client-side verification. Absence of a mention across many sources is evidence; it is not proof.

---

## 14. A13 — Observation log retained unchanged

**File:** `raw/observation-log.md`
**Correction: none.** It is a verbatim record of what was observed on 2026-10-27 and remains accurate as such. It must not be extended by Phase 29 — Phase 29's quotations live in `phase29/SOURCES.md`, because mixing access dates in one log is how a document starts implying that a 2026 observation is a current one.

---

## 15. A14 — Executive report superseded

**File:** `docs/veritascat-public-website-commercial-strategy.md`
**Phase 28:** executive synthesis of the strategy.
**Correction: superseded for positioning, messaging and conversion by `phase29/05`, `06` and `07`.** Retained as history.

**What remains valid from it:** the competitive reconnaissance, the pricing anchors (as 2026-10-27 observations), the 12/12 AI-lead finding, the trust-rank analysis, and the rejected axes (formats, connectors, AI quality, price-per-word, speed) — all of which Phase 29 re-examined and **retained** (`phase29/05` §3.4).

**What must not be reused:** the category, the H1, the nav structure, the CTA staging, and the attestation-led page plan.

---

## 16. Net effect

Of Phase 28's eight proposed differentiators, **three survive as support claims**, **three are table stakes**, **one is technical detail**, and **one is a competitive liability** (`phase29/03` §3). The recommended position is narrower and less exciting than Phase 28's, and it is the only one that survived contact with the evidence.

The most useful thing Phase 28 contributed is the thing it could not resolve: **R1**. Phase 29 narrowed it rather than closing it — one class of evidence is demonstrably wanted (ISO 17100 documented process, evidence strength **A**), another is demonstrably unsupported (cryptographic delivery verification, no demand document found). That is progress, and it is not an answer. The twenty-tender review in `phase29/10` §3 is what would make it one.
