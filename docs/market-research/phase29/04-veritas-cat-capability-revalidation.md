# 04 — VeritasCAT Capability Revalidation

**Phase 29 · code inspected at base commit `5bf808e`, 2026-10-27**

**Purpose.** Re-establish what VeritasCAT actually does, from the repository, independently of Phase 28's capability register and independently of all prior phase documentation. Phase 29's standing rule (carried from Phase 27) is that **phase docs are not capability evidence** — they have previously cited a frontend path that does not exist and described `--once` CLIs as live workers.

**What changed from Phase 28.** Phase 28 classified capabilities as A–E. That register was substantially correct but it overstated two things (adjudication readiness and reporting maturity), omitted one central limitation (no competence records), and did not separate *implemented* from *operational*. This document replaces the A–E register for Phase 29 purposes. Phase 28's register is preserved as history.

---

## 1. Method

### 1.1 What was inspected

| Area | Path | Method |
|---|---|---|
| Format registry | `backend/app/filters/detector.py` | **AST parse** of `SUPPORTED_DOCUMENT_FORMATS` |
| QA rules | `backend/app/qa/engine.py` | Read; grep for enforcement points |
| MQM | `backend/app/mqm/{framework,scoring,agreement}.py` | AST + read; grep for adjudication across `backend/app/` |
| Adjudication persistence | `backend/app/db/models.py`, `backend/app/api/quality_routes.py`, `backend/app/services/quality_service.py` | Read constraints and routes |
| Separation of duties | `backend/app/services/review_service.py`, `backend/app/services/workflow_service.py` | Read enforcement function |
| SLA / calendars | `backend/app/db/models.py`, `backend/app/services/{sla,calendar}_service.py`, `backend/app/domain/business_time.py` | Read model list |
| Reporting | `backend/app/reporting/catalogue.py`, `backend/app/services/reporting_service.py` | Read closed sets; count tenant scoping |
| Delivery attestation | `backend/app/domain/delivery_attestation.py`, `backend/app/services/delivery_attestation_service.py`, `backend/app/api/delivery_routes.py`, `backend/app/config.py` | Read; grep for time source, key handling, HSM |
| Identity / API platform | `backend/app/identity/**`, `backend/app/api_platform/**` | Directory listing + grep |
| Workers / scheduling | `backend/app/workers/**`, `backend/app/main.py` lifespan | Read module docstrings and lifespan comments |
| Tests | `backend/tests/**` | Count test functions by regex over `def test_` |

### 1.2 Known failure modes, and how they were avoided

| Trap | Why it matters | Mitigation used |
|---|---|---|
| **Naive regex over multi-line Python tuples undercounts.** Phase 28's regex found 15 formats where AST found 25. | Would understate the format claim by 40%. | AST `literal_eval` only. |
| **Counting `grep -c "CategoryDefinition("` overcounts** if the same constructor appears in validation or test fixtures. | Inflates taxonomy size. | Counted by reading `BASE_CATEGORIES`; recorded only what is unambiguous (8 categories, 4 severities, weights 25/5/1/0). **Did not publish an error-type count** because `ErrorTypeDefinition(` does not appear in the source and the count could not be established confidently. |
| **A module existing is not a capability being reachable.** | Exactly the error that produced Phase 27/28 false positives. | For each claim, located the route or the enforcement call site, not just the module. |
| **`--once` CLIs are not scheduled jobs.** | Claiming "active scheduled jobs" is on the permanent prohibition list. | Confirmed in `main.py` lifespan comments that nothing is registered; see §10. |

---

## 2. Delivery attestation — verified in detail

Because this is the feature Phase 29 must judge commercially (`03` §4), it was revalidated most closely.

### 2.1 What is confirmed

**(a) There is a real cryptographic implementation, not a signature-shaped stub.**
- **Ed25519** (`ATTESTATION_ALGORITHM = "Ed25519"`, `delivery_attestation.py:61`), schema version `"1.0"` (`:57`).
- A **domain module** (`app/domain/delivery_attestation.py`) deliberately kept free of database and settings knowledge, *so an offline verifier can reuse it* — stated explicitly in the module docstring of `delivery_attestation_service.py`.
- A **detached verification path** with a documented public procedure, including the correct security instruction: *"Pin the public key out of band: a key that arrives only inside the attestation proves nothing."* (`delivery_attestation_service.py`, `_PUBLIC_VERIFICATION_STEPS`).
- A **CLI verifier** referenced in that procedure: `scripts/verify_delivery_attestation.py`.
- A published **public-key endpoint**: `GET /api/v1/handover/deliveries/{package_id}/attestation/public-key` (`api/delivery_routes.py:411`).
- **Four distinct client-visible signature states** — `verified`, `failed`, `untrusted_key`, `unavailable` — with an explicit design note that "the API never reports `verified` unless the signature actually verified against a trusted key."

**(b) The design is unusually honest about its own limits.**
- Unsigned delivery is a first-class, reportable outcome: with no key configured the system "delivers unsigned with an honest `unavailable` signature state" rather than failing or pretending.
- A **`required` policy** exists that fails closed (refuses to build a package that cannot be signed), but the **default is `optional`**.
- Server-side status is **not** a second opinion: "Server-side status is computed by running the same verification code the client runs, against the same signed bytes."
- Timestamp semantics are stated narrowly: the timestamp "identifies *when* the authority signed, not a precise instant."
- Private seeds are **environment-only** and "never enter the database, the ZIP, an API response, a log line or version control."

**(c) Key hygiene is better than expected.**
- Signing keys configured as `"<key_id>:<32-byte-seed>"`, comma-separated; **`key_id` validation** against a strict pattern; the envelope **repeats** `schema_version`/`algorithm`/`key_id` so a consumer can detect substitution; a mismatch between payload `key_id` and signing `key_id` is rejected.
- **Retired public keys are retained** in a separate registry "so historical attestations stay verifiable" — i.e. rotation does not invalidate history. This is precisely the rollover pattern S40 says is commonly botched.

### 2.2 What is *not* present — and must not be claimed

| Question a technical buyer will ask (per S40) | Status in this codebase | Consequence |
|---|---|---|
| **External trusted time (RFC 3161 / public ledger)?** | **Not found.** Timestamps come from `datetime.now(UTC)` inside `utc_timestamp()`. | The attestation proves *we signed these bytes*; it does **not** prove *when*. A party controlling the server clock controls the time claim. **This must be disclosed.** |
| **HSM / KMS-backed signing?** | **Not found.** No `hsm`, `kms` or `vault` references anywhere in `backend/app/`. Keys are raw env-var seeds held in process memory. | Key custody is an operational discipline, not a hardware guarantee. |
| **Anchoring to any external transparency log?** | **Not found.** | No third-party corroboration of existence. |
| **Does it prove the translation is correct?** | **No — and by design.** The attestation covers integrity of the delivered package. | Any copy implying it certifies quality or accuracy is prohibited. |

### 2.3 Verification verdict

**Confirmed available** (state 1) as a mechanism: signing, verification, key registry, honest failure states and public-key publication all exist and are coherent. **Implemented, not operational**: `delivery_attestation_policy` defaults to `optional`, no signing key is configured in any environment we can see, and no package has been delivered.

### 2.4 The commercial implication, stated plainly

S40 names clock trust and key rotation as the two things that separate a real tamper-evidence story from a demo. This implementation **gets rotation right and clock trust wrong**. That asymmetry is the exact reason the claim must be phrased as **integrity of the delivered artefact** and never as **proof of when or by whom in any legal sense** — and why the permanent prohibition on claiming "legal non-repudiation or qualified electronic signatures" is not a formality here, but the precise boundary of what the code supports.

---

## 3. Linguistic quality — MQM, adjudication, calibration

### 3.1 Framework and scoring

- **Four severities**: critical, major, minor, neutral (`framework.py`), with `DEFECT_SEVERITIES` excluding neutral from defect counts — a correct distinction.
- **Default severity weights 25 / 5 / 1 / 0** — matching the published MQM defaults (S20, S37). Not proprietary.
- **8 base categories**, each extensible: the base set includes accuracy, terminology, language, style, locale, and others; frameworks may add categories (cap 24) and subcategories (cap 24).
- **Closed, validated taxonomy.** `normalize_scoring_definition`, `validate_score_against_framework`, `empty_counts`, `tally_counts`, `compute_score`, `canonical_json_digest`, `meets_threshold`.
- The scoring module's docstring is the most commercially literate line of code in the repository: *"A score is a claim about a policy: 'this document is 12.4 penalty points per 1,000 words against a [named framework]'."* That framing — **a score is a claim about a policy, not a measurement of truth** — is exactly the epistemics Phase 29 is asking for, and it is already in the code.

### 3.2 Inter-rater agreement (κ)

`agreement.py` implements, with unusual care:
- `cohen_kappa_milli` — κ computed in integer milli-units to avoid float drift, clamped to [−1, 1].
- `compare_ratings` — pairwise comparison on `(category, severity)` keys.
- `agreement_between` — averages κ across reviewer pairs, and **returns a reason when κ is undefined** (e.g. degenerate marginals) rather than emitting a meaningless number.
- `calibrate_against_reference` — compares a reviewer against a reference standard.
- `detect_disagreement` — with the explicit note that "detection never mutates an evaluation: it produces the candidate list an adjudicator works from."

**Confirmation (state 1) for existence.** This is a genuine, defensible implementation and it is **state 4 in every competitor we could review** (`01` §4.4). It is also, on the demand evidence, **not something buyers currently ask for** (`02` §A2, `03` §2.4).

### 3.3 Adjudication — implemented, and better than Phase 28 described

Phase 29 initially suspected "adjudication" might be a docstring phrase. It is not. It is a persisted domain object:

- **Table `quality_adjudications`** with real database constraints:
  - `uq_quality_adjudication_canonical_pair` on `(pair_lo_id, pair_hi_id)`;
  - `ck_quality_adjudication_trigger` restricting `trigger IN ('disagreement','appeal','calibration')`;
  - `ck_quality_adjudication_decision` restricting the decision vocabulary;
  - `ck_quality_adjudication_distinct` (`evaluation_a_id <> evaluation_b_id`);
  - `ck_quality_adjudication_pair_order` (`pair_lo_id < pair_hi_id`) — canonical ordering enforced *in the database*, so the same pair cannot be adjudicated twice under two orderings;
  - indexes on `(document_id, created_at)` and `(organisation_id, created_at)`; an index on `merged_evaluation_id`.
- **An `adjudicator_id`**, explicitly "written by the service and enforced by `ck_quality_adjudication_pair_order`" — i.e. adjudication is *attributed*, not anonymous.
- **An evaluation status vocabulary** `('created','submitted','locked','reopened','adjudicated','superseded','merged')`, with a comment that "merged" means "the adjudicator combined two reviewers' findings", **not** "we picked A".
- **Routes**: `POST /api/v1/quality/adjudications` (201) and `GET /api/v1/quality/adjudications`.
- A schema field `override_separation_of_duties` on the adjudication/approval request path, meaning even the override of role separation is an explicit, recorded act.

**Verification verdict: Confirmed available (state 1).** This is a serious implementation — the constraints encode the exact failure modes the practice literature warns about (S36: forced unanimity, picking a winner, unauthored decisions).

**But it changes the positioning, not the verdict.** `03` §2.3 stands: Smartling documents an arbitration workflow too, so adjudication is not a differentiator. What is *still* unestablished is whether this record is **exportable to a client with the delivery**. The adjudication tables carry `document_id` and `organisation_id`; the *client-safe* report path (§7.2) is restricted to `client_delivery` reports, and no code reviewed wires adjudication records into a delivery package. **Inference (Medium): the adjudication record is currently internal, not portable.** That inference is the difference between "Support" and "Technical detail" in `03`, and it should be resolved before any copy claims portability.

---

## 4. QA gates

- `qa/engine.py` is described as a "pure, testable QA rules engine for segments, documents, and **export gates**", with a `scope` field valued `"segment" | "document" | "export"`.
- **Two hard, never-disableable structural rules** are marked as such in comments: illegal XML 1.0 characters ("hard structural block — never disableable") and inline tags / protected placeholders ("hard structural block — never corrupt export").
- The engine is pure (no I/O), which is the right design for a rule set that must produce identical results on re-run.

**Verification verdict: Confirmed** that a QA engine with export-scope rules and two non-disableable structural blocks exists. **Not established** by this review that the export *route* cannot bypass the gate — the enforcement point is in `domain/delivery_evidence.py` and `domain/diagnostics.py` and was not traced end-to-end. **State: Confirmed for the rules; Implemented-not-operational for enforcement.** Copy should say "the gate blocks export on structural faults", not "export is impossible".

---

## 5. Separation of duties — enforced in code, but incomplete against the standard

### 5.1 What is confirmed

`review_service.enforce_separation_of_duties` is a real enforcement function whose docstring states its purpose: *"Enforce ISO 17100 role separation: prevent users from approving their own translation work."* It:

- requires the actor to hold a review role;
- raises a 403 `CatDomainError` with `AUTHORIZATION_DENIED` if the actor is the **assigned translator** of the document under review ("Separation of duties violation: the assigned translator cannot approve their own assigned document"), with a recovery hint to assign an independent reviewer;
- performs a **segment-level** check by querying the latest `human` `SegmentRevision` and rejecting approval by that revision's author ("you cannot approve segment #N because you authored its translation");
- performs a **document-level** check across human revision authors.

It is also wired into the approval paths at multiple call sites (`workflow_service.py`, `enterprise_routes.py`, `review_service.py`), and an **explicit override path** exists (`override_separation_of_duties`) which appends `"separation_of_duties"` to `override_kinds` — i.e. overriding is itself recorded as an override. That is the right pattern: not a silent bypass.

### 5.2 What is missing — and it is material

Phase 29's inspection found **no competence, qualification or credential records anywhere in the backend** (`grep -i "competence|qualification|credential"` over `backend/app/` returns zero capability-related hits; the only matches are unrelated — token "credentials" for API auth, and comments about not storing secrets).

This matters more than any other finding in this document, because of what `02` established:

- ISO 17100 requires **documented translator and reviser competence** with defined qualification routes (S6, S10, S11).
- The buyer's actual test, per S9, is: *"who revised this file, **what are that person's credentials**, show me the query log."*
- S43: buyers need to see "**how linguistic competence was assessed**".
- S7: evidence must be "tied to a named process owner".

**VeritasCAT enforces *that* the translator and reviser are different people. It does not record *what qualifies* either of them.** So it can answer the first half of the ISO 17100 documented-information requirement (revision occurred, by someone other than the translator) and **cannot answer the second half** (the reviser was competent, evidenced).

### 5.3 Consequence for the "provable revision" claim, which is Phase 29's strongest survivor

`03` §5 ranks "provable revision" as the strongest surviving claim. This revalidation shows it is **half-built**:

| Element of "provable revision" | Status |
|---|---|
| The translator and reviser were different people, enforced | **Confirmed** (§5.1) |
| The check applies at segment and document level | **Confirmed** (§5.1) |
| Overrides are recorded as overrides | **Confirmed** (§5.1) |
| The revision record is attributable and timestamped | **Confirmed** (revision history with authors) |
| **Reviser competence / qualification is recorded** | **Not present** (§5.2) |
| **The whole record exports with the delivery, client-inspectable** | **Not established** (§3.3, §7.2) |

**Therefore the claim must be phrased with precision, or not at all.** The defensible sentence today is: *"VeritasCAT prevents the translator from approving their own work, and records who did."* It is **not** yet: *"VeritasCAT gives you the audit trail ISO 17100 asks for"* — that would overclaim on competence records, and it is precisely the kind of claim that dies when a buyer asks the S9 question. `10` treats competence records as a candidate roadmap item rather than presenting it as existing.

---

## 6. SLA and business calendars

Confirmed present, and more thorough than expected:

- **Models**: `WorkflowSlaPolicy`, `BusinessCalendar`, `BusinessCalendarVersion` (versioned calendars — calendars change, and historical due dates must remain interpretable), `BusinessCalendarInterval`, `BusinessCalendarHoliday`, `BusinessCalendarWorkingException`, `WorkflowTemplateCalendar`, `SlaEvaluationRun`, `SlaEvaluationLease` (a lease implies single-runner semantics to avoid duplicate evaluation), `SlaEscalationEvent`.
- **Services**: `calendar_service.py`, `sla_service.py`; pure logic in `domain/business_time.py`.
- **Routes**: `api/sla_routes.py`.

**Verdict: Confirmed available.** Versioned calendars plus a run lease plus escalation events is a genuinely considered design.

**Constraint, restated because it is commercially load-bearing:** this is **internal SLA tracking only**. There is **no contractual uptime SLA, no availability commitment, and no external guarantee**. The word "SLA" appearing in the product must never be paraphrased as a customer-facing commitment (`09` §5).

---

## 7. Reporting — precise, closed, and narrower than Phase 28 implied

### 7.1 What exists

From `reporting/catalogue.py` (read directly):

- **5 report kinds**: `executive`, `project`, `quality`, `operational`, `client_delivery`.
- **12 sections**, declared as data with which kinds may contain them: `portfolio_health`, `delivery_performance`, `sla_compliance`, `quality_trends`, `operational_health`, `progress`, `blockers`, `delivery_history`, `quality_detail`, `calibration`, `improvement`, `milestones`.
- **`SECTION_ORDER`** is declared "so two payloads with the same content hash identically" — reproducibility is designed in, not incidental.
- **Export formats: 3** — `json`, `csv`, `pdf`.
- **Snapshot statuses**: `final`, `revoked` — i.e. a published report can be revoked, which is the honest way to handle a wrong report.
- **`CLIENT_ALLOWED_KINDS = ("client_delivery",)`** — exactly one kind may ever reach a client portal account; enforced at `reporting_service.py:477` and mirrored in `subscriptions.py`.

### 7.2 Precision corrections to Phase 28

Phase 28 said "5 families / 14 reports". The code says **5 kinds and 12 sections**. The "14" could not be reproduced and should not be repeated. The correct, defensible statement is: **five report kinds composed from twelve declared sections, exportable as JSON, CSV or PDF**.

### 7.3 The client-safe property, assessed

The single-kind allowlist is a real architectural constraint, not a label: a client portal account can only ever be a recipient of `client_delivery`, which is composed of `delivery_performance`, `progress`, `delivery_history` and `milestones` — i.e. **no cost data, no margin, no other-client data, no portfolio health**. That is a genuine tenant- and audience-boundary design.

**Verdict on "client-safe": Confirmed at the level of report composition and recipient allowlisting.** **Not established**: that a PDF has ever been generated for a real client, or that the client delivery route is exercised. **Implemented, not operational.**

**Tenant scoping** is extensive (`organisation_id` appears 37 times in `reporting_service.py` alone), consistent with Phase 28's DB-level scoping claim.

---

## 8. Formats, MT and interchange

- **`SUPPORTED_DOCUMENT_FORMATS` = 25, confirmed by AST** (`filters/detector.py`): `docx, xlsx, pptx, html, xml, md, json, pdf, idml, xliff, yaml, po, pot, resx, android_resources, apple_strings, apple_stringsdict, xcstrings, sdlxliff, mqxliff, mxliff, txlf, xliff2, xliff21, xliff22`.
- **25 is the exact number and must be stated as 25.** Not "25+". Competitors publish "50+", "80+", "100+", 77 (Phase 28). **Format count is a losing comparison and should not appear in marketing copy** — the honest number is smaller than every major competitor's advertised number.
- **MT provider kinds: 4** — `argos`, `libretranslate`, `openai_compatible`, `mock`. No MT engine is bundled; all are external or self-hosted, and `mock` is a test double that must never be described as a provider.

---

## 9. Identity and API platform

Confirmed from directory listings and configuration:

- **Six fixed roles**: `platform_admin`, `admin`, `pm`, `translator`, `reviewer`, `client` (from a DB check constraint).
- **TOTP MFA**, **session revocation**, **scoped API credentials** with a closed scope vocabulary (explicitly "a closed vocabulary, enforced both here… so a typo is [rejected]"), **idempotency**, **HMAC-based rate limiting**, **envelope-encrypted secrets**, **signed webhooks** with dead-letter handling, an **OpenAPI contract** module.
- **OIDC SSO** (`identity/oidc.py`, `sso_service.py`, `sso_handoff.py`, `federation.py`) — **off by default**, with a documented break-glass role set (`platform_admin`, `admin`) for federation.
- **SCIM 2.0** (`identity/scim/{protocol,service}.py`).
- **DB-level tenant scoping**.

**Verdict: Confirmed for the mechanisms. Not operational** — SSO/SCIM have never been enabled against a real IdP; no webhook has been delivered to a real endpoint.

**Absolute constraint:** none of this constitutes a certification. **No SOC 2, no ISO 27001, no GDPR certification, no FIDO2/WebAuthn, no shipped Okta or Microsoft Entra integration.** `01` §4.8 and `06` treat this as the binding commercial constraint.

---

## 10. Operations: nothing is scheduled, nothing is delivered

Confirmed and important:

- `main.py` lifespan comments state explicitly that the SLA scheduler is run as `python -m app.workers.sla_scheduler --once` and that **"nothing is registered in this lifespan"**, and similarly for `app.workers.scheduler --once`: "deliberately not an HTTP endpoint, and nothing is [registered]".
- A further comment: "no scheduler, no worker, and the only write is a deliberate, audited snapshot or export."
- **7 worker modules**, each a `--once` CLI: `api_platform_cleanup`, `notification_delivery`, `operational_cycle`, `reporting`, `scheduler`, `sla_scheduler`.

**Therefore, permanently:** VeritasCAT must never be described as having "active scheduled jobs", "automatic report delivery", "SMTP delivery" or "automated operations". Every one of those requires an operator to run a command. This is not a temporary state to be glossed over — it is the current architecture, and it is the reason `07`'s website copy must describe capabilities in the present-descriptive tense ("records", "computes", "blocks") rather than the operational tense ("runs nightly", "delivers automatically").

---

## 11. Tests

- **2,489 test functions across 111 test modules** (regex over `def test_`; consistent with Phase 28's independent count).
- **`backend/tests/browser/**` is read-only** and contains the 26-test gate including the 7 Phase 24 SSO tests. Not modified by this work.

**Interpretation (Medium).** The test count is evidence of engineering seriousness and is a legitimate credibility asset when talking to a technical evaluator. It is **not** a quality or performance benchmark, must never be presented as coverage, and says nothing about whether any capability has been exercised against real client work.

---

## 12. Consolidated capability register (replacing Phase 28's A–E for Phase 29)

**Legend:** **C** = Confirmed available (state 1, code-verified) · **I** = Implemented, not operational · **O** = Operational (exercised end-to-end) · **N** = Not present.

| Capability | State | Verified detail | Safe to claim publicly? |
|---|---|---|---|
| 25 input formats | **C** | AST-verified exactly 25 | Yes, as "25 formats" — **not** "25+" |
| In-browser CAT editor | **C** | Present | Yes |
| TM / termbase | **I** | Models + services present | Yes, as designed-to |
| Deterministic QA gate | **C/I** | 2 non-disableable structural rules; export enforcement not traced end-to-end | Yes, phrased "blocks export on structural faults" |
| MQM frameworks + scoring | **C** | 4 severities, 8 base categories, weights 25/5/1/0, closed taxonomy | Yes |
| Inter-rater agreement (Cohen's κ) | **C** | Integer-milli κ, undefined-reason handling, drift detection | Yes, with methodological caveats |
| Adjudication (persisted) | **C** | Table + 5 check constraints + canonical pair ordering + attributed adjudicator + 2 routes | Yes — **but not as "portable"** (§3.3) |
| Separation of duties | **C** | Enforced at document and segment level; overrides recorded | Yes, precisely phrased (§5.3) |
| **Reviser competence records** | **N** | **No competence/qualification model exists** | **No — must not be implied** |
| Workflow orchestration | **C** | Present | Yes |
| Business calendars + internal SLA | **C** | Versioned calendars, holidays, working exceptions, run leases, escalation events | Yes — **never** as a contractual SLA |
| Reporting | **C** | 5 kinds / 12 sections / JSON+CSV+PDF / final+revoked | Yes — "five kinds, twelve sections" |
| Client-safe reporting | **C/I** | Client allowlist = exactly one kind; tenant scoping extensive | Yes, as designed-to |
| Reproducible snapshots | **C** | `SECTION_ORDER` guarantees identical hashing | Yes, as "snapshot-consistent" — **not** tamper-proof |
| Signed delivery attestation | **C/I** | Ed25519, offline verifier, 4 honest states, public-key endpoint, key rollover retained | Yes, with the §2.2 caveats |
| External trusted time for attestation | **N** | Server clock only | **Must be disclosed, never claimed** |
| HSM / KMS key custody | **N** | Env-var seeds | **Never claim** |
| API platform (scopes, idempotency, rate limit) | **C** | Closed scope vocabulary, HMAC buckets | Yes |
| Signed webhooks + dead letter | **C/I** | Present; never delivered to a real endpoint | Yes, as designed-to |
| OIDC SSO | **I (off by default)** | Present, disabled | Yes, as "available, disabled by default" |
| SCIM 2.0 | **I** | Present | Yes, as designed-to |
| 6 fixed roles, TOTP MFA, session revocation | **C** | DB constraint + identity modules | Yes |
| DB-level tenant scoping | **C** | Extensive `organisation_id` enforcement | Yes |
| Render sidecar | **I** | Configured, external, not running | Only as an architectural component |
| **SOC 2 / ISO 27001 / GDPR cert** | **N** | — | **Never** |
| **Contractual uptime SLA** | **N** | — | **Never** |
| **Legal non-repudiation / QES** | **N** | No trusted time; not a QES | **Never** |
| **Scheduled jobs / automatic delivery / SMTP** | **N** | `--once` CLIs only; lifespan registers nothing | **Never** |
| **Customer logos / testimonials / accuracy figures** | **N** | None exist | **Never** |

**Count: 22 capabilities C or I; 11 absolute prohibitions; 1 confirmed absence that constrains the lead claim (competence records).**

---

## 13. What this revalidation changes about Phase 28

| Phase 28 statement | Phase 29 finding | Effect |
|---|---|---|
| "5 report families / 14 reports" | **5 kinds, 12 sections** | Correct the number; "14" unreproducible |
| Adjudication listed among Phase 28 class-A capabilities | **Understated** — it is a persisted, constrained, attributed domain object with its own tables and routes | Upgrade; but portability to client is **not** established |
| Reviewer calibration/κ as differentiator | Implementation is genuinely good (§3.2) | Confirms the *capability*; the *demand* verdict in `03` is unchanged |
| Signed attestation as the headline | Implementation is strong **and** has a disclosed gap (no trusted time, no HSM) | Headline reassessed in `03` §4; caveats must be published |
| Capability register A–E | Superseded by §12 | Phase 28 register preserved as history, not cited as current |
| Nothing said about competence records | **The single most important absence** for the ISO 17100 story | Drives a roadmap item in `10` and a limitation in `05`, `07`, `09` |
| Implied operational readiness | **Nothing is operational**; all work is `--once` and default-off | Tense discipline imposed on all copy in `07` |
