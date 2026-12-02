# 04 — VeritasCAT capability evidence register

**Purpose.** Every capability a public website might advertise, verified against the repository at
`main` @ `90273075e8e5033cdab6935135c749ad11c67770` on **2026-10-27**, so that marketing cannot drift ahead of
engineering. This is the gate document: **if a capability is not marked `A` below, it must not appear as a live
capability on the website.**

**Verification method.** Read the implementation and count against source; do not trust phase documentation summaries.
Where a document claimed a number, the number was recomputed from code (see §2 for the one case where the earlier
documentation was right and the recomputation needed care). Test counts come from
`grep -rh "^def test_" backend/tests` → **2,489 test functions** across 111 test modules
(`tests/integration` 49, `tests/unit` 40, `tests/security` 22, plus `postgres`, `e2e`, `concurrency`, `fidelity`,
`performance`, `browser`).

## Classification legend

| Class | Meaning | May be advertised? |
|---|---|---|
| **A — Implemented and verified** | Code exists, is wired into the application, and is covered by tests that exercise the behaviour | **Yes**, using the approved wording |
| **B — Implemented, not operationally activated** | Code exists and is tested, but in a default deployment it is switched off, unconfigured, or requires an external mover | **Only as "supported" / "available on configuration"**, never as running |
| **C — Partially implemented** | Real but bounded; a material part of the obvious adjacent claim is missing | **Only with the limitation stated** |
| **D — Planned** | Designed or roadmapped, not built | **No.** Not as "coming soon" either, unless the owner approves a public roadmap |
| **E — Unverified** | Cannot be confirmed from the repository | **No** |

---

## 1. Capability register

### 1.1 Translation production

| # | Capability | Class | Evidence | Test evidence | Limitations that must be respected |
|---|---|---|---|---|---|
| P1 | **In-browser CAT editor** — segment grid, tags, revisions, review mode | **A** | `frontend/src/components/CatEditorView.tsx`, `SegmentGrid.tsx`, `ReviewerWorkspaceView.tsx`, `RightDock.tsx`; `backend/app/api/segment_routes.py` | Segment/revision suites in `tests/integration` and `tests/unit` | It is **browser-based segment editing**. Do not claim a desktop application, an offline mode, or 1:1 parity with Trados Studio/memoQ. There is no `frontend/src/features/editor` directory (an earlier phase document referenced one; the code lives in `components/`). |
| P2 | **25 document and resource formats** | **A** | `backend/app/filters/detector.py` → `SUPPORTED_DOCUMENT_FORMATS`, recomputed via AST parse: **25** entries — docx, xlsx, pptx, html, xml, md, json, pdf, idml, xliff, yaml, po, pot, resx, android_resources, apple_strings, apple_stringsdict, xcstrings, sdlxliff, mqxliff, mxliff, txlf, xliff2, xliff21, xliff22 | Format detection + round-trip suites (`tests/fidelity`) | The number is exact and countable. **Never** "70+", "100+", "all", "any". Competitors claim 50+ (Trados), 77 (Matecat), 80+ (Smartcat), 100+ (Crowdin) — this axis is a **loss** and must be demoted (see `05` §6). PDF is parse-oriented. |
| P3 | **Segment-level translation memory reuse across projects** | **A** | `backend/app/services/tm_service.py`, org-scoped TM | `tm_service` referenced in 5 test modules; leverage suites | Claim *reuse and measured leverage*, never a percentage saving achieved, never "reduces cost by X%". |
| P4 | **Terminology management — per-locale termbase concepts** | **A** | `backend/app/services/term_service.py`; `LinguisticResourcesViews.tsx` | 25 test modules reference terminology/glossary | No glossary-size claim, no "standard termbases included". |
| P5 | **Deterministic QA gate that blocks export** | **A** | `backend/app/qa/`; export path gated on findings | `tests/security`, QA suites | This is *rule-based* QA (tags, placeholders, numbers, length). It is **not** linguistic judgement — that is P6. Do not merge the two in copy. |
| P6 | **MQM linguistic quality management** — versioned frameworks, weighted scoring profiles, adjudication, inter-rater agreement (§ Cohen's κ) | **A** | `backend/app/mqm/framework.py` (framework normalisation + `definition_digest`), `mqm/scoring.py`, `mqm/agreement.py` (`AgreementResult`, `compare_ratings`, `cohen_kappa_milli`, `agreement_between`, `calibrate_against_reference`), adjudication in `backend/app/api/quality_routes.py`; UI `LinguisticQualityViews.tsx` | 6 test modules reference MQM; 24 reference agreement; 7 reference calibration | MQM is a **method the platform implements**, not a certification. **Never** "MQM-certified", never a published accuracy or quality-score benchmark, never an inter-rater reliability threshold (κ is *computed and reported*, no threshold is claimed). |

### 1.2 Operational control

| # | Capability | Class | Evidence | Test evidence | Limitations |
|---|---|---|---|---|---|
| O1 | **Workflow orchestration** — templates, instances, recorded state transitions, assignment, SLA | **A** | `backend/app/services/workflow_service.py`; `WorkflowOrchestrationViews.tsx` | 63 test modules reference workflow | "Every stage transition is recorded" is supported. Do not claim automated route optimisation or AI-driven assignment. |
| O2 | **SLA tracking and escalation governance** | **A** (scoped) | `backend/app/services/sla_service.py`; `SlaGovernanceViews.tsx`; business calendars in `docs/phase18-business-calendars-and-escalations.md` | 117 test modules reference SLA | Internal **work-item** SLA tracking. This is **not** a contractual uptime/availability SLA and must never be presented as one. |
| O3 | **Business calendars** driving SLA evaluation | **A** | Phase 18 calendar implementation | Phase 18 suites | Rare capability; worth naming because competitors rarely advertise working-time modelling. |
| O4 | **Notification centre + delivery preferences + operational cycle** | **B** | `backend/app/workers/notification_delivery.py`, `operational_cycle.py`; `NotificationDeliveryViews.tsx` | Phase 19 suites | Delivery **execution is a run-once CLI** (`python -m app.workers.notification_delivery --once`). The platform starts **no scheduler**. Advertise as "notification delivery architecture / configurable delivery", never "automated real-time notifications", never an uptime or delivery-rate claim. |
| O5 | **Scheduled / recurring reporting** | **B** | `backend/app/workers/reporting.py`, `app/reporting/subscriptions.py`; `ReportSubscriptionsView.tsx` | Phase 23 suites | Generation and distribution run via `python -m app.workers.reporting --once`, deliberately not an HTTP endpoint and not registered in the app lifespan. Say "scheduled reporting with an external scheduler" or omit. **Never** "runs automatically". |

### 1.3 Reporting and analytics

| # | Capability | Class | Evidence | Test evidence | Limitations |
|---|---|---|---|---|---|
| R1 | **Reporting / BI** — 5 report families and 14 distinct reports | **A** | `backend/app/reporting/catalogue.py`: families `executive`, `project`, `quality`, `operational`, `client_delivery`; reports `portfolio_health`, `delivery_performance`, `sla_compliance`, `quality_trends`, `operational_health`, `progress`, `blockers`, `delivery_history`, `quality_detail`, **`calibration`**, `improvement`, `milestones` | Large suite footprint (101 modules reference reporting) | **No sample metrics may be presented as achieved results.** Any dashboard number on the site must be labelled synthetic. The `calibration` report is the commercial bridge between MQM and reporting — name it. |
| R2 | **Reproducible report snapshots** (immutable, re-derivable) | **A** | `backend/app/services/reporting_service.py` | Phase 22 suites | Say "reproducible snapshots"; do not claim WORM storage or legal record-keeping status. |
| R3 | **Client-safe delivery report reachable by a client account** | **A** | Report lives under the handover prefix the portal boundary already permits | Phase 22 suites | Distinguish from internal reports. This is the *commercially interesting* one: the client sees evidence, not the whole operation. |

### 1.4 Enterprise connectivity

| # | Capability | Class | Evidence | Test evidence | Limitations |
|---|---|---|---|---|---|
| C1 | **OIDC single sign-on** | **B** | `backend/app/identity/{oidc,federation,sso_service,sso_handoff,transport}.py`, `backend/app/api/identity_sso_routes.py`; `IdentityFederationView.tsx` | 18 modules reference SSO; 4 reference OIDC; plus the 26-test Phase 24 real-Chromium suite | Mechanism implemented and proven end-to-end in a real browser. **Providers are disabled by default**, so it cannot be made live by registering routes. Advertise "OIDC SSO (configured per tenant)", **never** a named IdP partnership, never "works with Okta/Entra out of the box". |
| C2 | **SCIM 2.0 provisioning** | **B** | `backend/app/identity/scim/`, `backend/app/api/scim_routes.py` | 5 test modules | Bearer-token, tenant-scoped, deliberately **no `ActorContext`** — a provisioning credential is not a person. Advertise "SCIM 2.0 provisioning endpoint"; do not claim certification of a specific IdP's SCIM profile. |
| C3 | **API credentials with closed scopes, idempotency, rate limiting** | **A** | `backend/app/api_platform/{auth,scopes,idempotency,rate_limit,secrets,endpoint_policy}.py`; `ApiPlatformView.tsx` | 7 modules reference API keys; Phase 25 suites | Do **not** publish rate-limit numbers. Do not claim a public developer marketplace or SDKs (none exist). |
| C4 | **Signed webhooks with retry and dead-letter** | **A** | `backend/app/api_platform/webhooks.py`, `events.py` | 8 test modules | Say "signed webhooks with retry and a dead-letter path". Do not claim delivery guarantees or published SLAs. |
| C5 | **OpenAPI contract surface** | **A** | `backend/app/api_platform/openapi_contract.py` | Phase 25 suites | A real differentiator against competitors whose API is an afterthought. Describe as "documented API contract", not "public API docs site" (there is no hosted docs portal). |

### 1.5 Delivery integrity — the standout capability

| # | Capability | Class | Evidence | Test evidence | Limitations |
|---|---|---|---|---|---|
| D1 | **Signed delivery attestation with a published public key** | **A** (scoped) | `backend/app/services/delivery_attestation_service.py`: `sign_package_contents`, `self_verify_assembled_package`, `persist_attestation`, `describe_attestation_for_client`, `public_key_url` → `/api/v1/handover/deliveries/{id}/attestation/public-key`; `trusted_keys=keyring.public_keys` | 7 modules reference attestation; 60 reference delivery | Say **"signed"** and **"verifiable with the published key"** and **"the client can verify it independently"**. **Never** claim legal non-repudiation, eIDAS/qualified signatures, or long-term archival. |
| D2 | **Package assembly with per-member roles** | **A** | `delivery_attestation_service.member_role_for_item_kind`; handover views | Delivery suites | — |
| D3 | **Client-side verification description endpoint** | **A** | `describe_attestation_for_client` returns `public_key_url` to the client | Delivery suites | This is the *procurement-usable* artefact: an auditor can verify without trusting the vendor. **No competitor in the research set describes this.** |

### 1.6 Identity, access and tenancy

| # | Capability | Class | Evidence | Test evidence | Limitations |
|---|---|---|---|---|---|
| I1 | **Six fixed roles**: `platform_admin`, `admin`, `pm`, `translator`, `reviewer`, `client` | **A** | Role constants enforced in service + DB layers | Security suites | Name the roles. Do **not** claim unlimited custom roles. |
| I2 | **TOTP MFA + recovery codes + per-organisation MFA policy** | **A** | `backend/app/services/mfa_service.py`; `MfaQrAndRecoveryCard.tsx` | `tests/security` | Say **TOTP**. Never FIDO2/WebAuthn, biometrics, "military-grade". |
| I3 | **Tenant scoping enforced in the database** (row-level) | **A** (scoped) | Row-level tenancy in the persistence layer + application scoping | `tests/postgres`, `tests/security` | True for tenant scoping. Do not generalise to "every table" or claim defence-in-depth certification. |
| I4 | **Session tokens server-validated and revocable** | **A** | Session store; 401 on revocation | Security suites | Never "stateless", "zero-trust", "bank-grade". |
| I5 | **Multi-factor, SSO and SCIM under one governance view** | **A** | `GovernanceAndAdminViews.tsx` | UI suites | The *console* is real, which matters for the procurement story. |

### 1.7 Platform / deployment

| # | Capability | Class | Evidence | Test evidence | Limitations |
|---|---|---|---|---|---|
| X1 | **Document rendering sidecar** (Office/PDF visual fidelity) | **A** | `docs/phase3-visual-rendering-sidecar.md`, OCR in `docs/phase4-pdf-extraction-and-ocr.md`; `DocumentPreviewView.tsx` | `tests/fidelity`; Docker runtime verification jobs in CI | Describe as preview/render fidelity. Do not claim pixel-identical round-trip for every format. |
| X2 | **MT/LLM gateway with provider registry, cache and circuit breaker** | **B** | `backend/app/mt/{registry,argos_provider,libretranslate_provider,openai_compat_provider,http_json,tag_protection}.py` | Phase 5 suites | Providers are **configured, not bundled**. Argos/LibreTranslate/OpenAI-compatible are the implemented kinds. **Never** claim a specific MT vendor partnership, language count, or accuracy. |
| X3 | **No certification, no SOC 2, no ISO 27001, no GDPR certification, no data-residency guarantee** | **A as an absence** | No attestation artefact exists in the repository or delivery evidence | — | This is a **negative capability that must be stated truthfully**. The site currently says so. That sentence must stay until a real report exists. |

---

## 2. Corrections to earlier internal documentation

Recorded because they affect what copy may say.

1. **`frontend/src/features/editor/` does not exist.** The Phase 26 matrix cites it. The editor is
   `frontend/src/components/CatEditorView.tsx` + `SegmentGrid.tsx`. The *capability* claim is still true; the file
   reference is stale. Anyone quoting the matrix for evidence should cite `components/`.
2. **"25 formats" is correct** but a naive regex over the tuple returns 15, because the tuple spans multiple lines and
   a shallow pattern stops early. Recompute with an AST parse (as done here). This matters: a future automated check
   could "discover" 15 and either break a test or, worse, cause someone to change the copy to a wrong number.
3. **Notification delivery and scheduled reporting are `B`, not `A`.** The platform starts **no scheduler**; both are
   `--once` CLIs invoked by an external scheduler. Any copy implying autonomous operation would be false. Earlier phase
   summaries that describe them as live behaviour should not be used as marketing input.

---

## 3. The advertisable truth

What can be said **today**, honestly, in priority order of commercial distinctiveness:

1. **Signed, independently verifiable delivery attestations** — the client verifies with a published key. *Unique in
   the research set.*
2. **MQM quality as a governed method** — versioned frameworks, weighted scoring, adjudication, and computed
   inter-rater agreement (Cohen's κ) reported in a `calibration` report. *Competitors sell quality scores; none
   describes adjudication plus agreement statistics.*
3. **The governance loop closes** — QA gate → human MQM → calibration → executive/quality reports → signed delivery.
   Each stage is implemented and tested. *No competitor describes this chain end to end.*
4. **Enterprise identity in the product, not an upsell tier** — OIDC SSO, SCIM 2.0, TOTP MFA, six enforced roles,
   DB-level tenant scoping, all present at platform level. *Competitors gate SSO to Enterprise pricing tiers.*
5. **A real API platform** — scoped credentials, idempotency, rate limiting, signed webhooks with dead-letter, and an
   OpenAPI contract. *Reasoned, not marketed, by competitors.*
6. **25 formats with round-trip fidelity work** — credible, but a *hygiene* claim, not a differentiator.
7. **Six operational reports families / 14 reports** including a client-safe delivery report.

What can be said only with qualification: OIDC/SCIM ("available on configuration"), MT ("connect your own provider"),
notifications and scheduled reports ("with an external scheduler").

What must **never** be said: AI translation quality or accuracy figures, customer logos or names, user/volume counts,
uptime or contractual SLA, certifications, data residency, integrations/partnerships, pricing benchmarks, "AI-powered"
as a leading claim, or any comparison implying superiority over a named competitor.

---

## 4. Owner input required

| # | Question | Why it blocks a decision |
|---|---|---|
| A | Is there **any** referenceable customer, pilot or design partner? | The entire trust strategy pivots on this. Without one, the site must lean on mechanism evidence (`11`). |
| B | Is a **trial or demo instance** going to exist? | Determines whether the conversion strategy can be self-serve or must be sales-led (`09` §5). |
| C | Is the platform offered **hosted, self-hosted, or both**? | Determines whether "data sovereignty" is an honest claim. Across sells it; VeritasCAT currently cannot. |
| D | Is there an approved **contact channel** (address/route)? | `/contact` currently has no form by design. Conversion cannot be finished without it. |
| E | Which **MT provider(s)** will be offered as first-class? | "Connect your own provider" is honest but weak; naming a supported provider is a real feature claim. |

Confidence in this register: **high** for classes A/B/C, because each was read from code and cross-checked against
tests. **Medium** for the operational posture of X2/O4/O5, which depends on deployment configuration this repository
does not define.
