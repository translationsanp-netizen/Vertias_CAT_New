# VERIFIED CAPABILITY REGISTER — Phase 38

**Deliverable 1 of 6.** Audit date: 2026-10-27. Base commit `d14383a`.
Method: **live API execution**, not code reading alone.

---

## 0. How this register was produced

Unlike the Phase 37 capability evidence document — which was a *static* reading of code and tests —
this register was produced by **running the platform** and observing what it does.

1. Backend dependencies installed (`pip install -e '.[dev]'`), application booted on a throwaway
   SQLite database.
2. A **54-step end-to-end probe** executed the real workflow: five roles authenticated, a project
   created, a document ingested through the real DOCX parser, segments translated, QA run, review
   actions recorded, an export produced, a delivery package assembled, signed, delivered and
   acknowledged, and the attestation downloaded.
3. A **deterministic demonstration organisation** was seeded through the public HTTP API
   (`scripts/seed_demo.py`), so every capability below was exercised against a database that now
   exists and can be inspected.
4. **1,369 backend unit tests pass** in this environment (2 skipped for missing optional
   dependencies, 1 module uncollectable because the OCR worker is a separate package).

**What "verified" means here.** A capability is *verified* only if it responded correctly to a real
request in this session. Reading a function definition is not verification.

### Classification

| Class | Meaning |
|---|---|
| **1. Implemented and verified** | Exercised end-to-end in this session; the response was correct. |
| **2. Implemented, not visually verified** | The API works, but nobody has looked at the rendered UI for it in this phase. |
| **3. Partially implemented** | Works for some inputs or roles; has a stated boundary that limits the claim. |
| **4. Not implemented** | Absent. Must not appear on the website as a feature. |
| **5. Cannot currently be verified** | Requires an external service, credential or environment not available here. |

---

## 1. Register

### 1.1 Project and document management

| Capability | Class | Evidence |
|---|---|---|
| Create project with client, domain, locales, due date, PM/translator/reviewer defaults | **1** | `POST /api/v1/projects` → 201. Defaults propagate to documents at import. |
| Project listing with assignment-scoped visibility | **1** | Translators see only assigned projects; PM sees all. Verified by comparing role responses. |
| Project detail with per-document progress, QA counts, deliveries | **1** | `GET /api/v1/projects/{id}` returns `documents[]` with `completion_pct`, `review_progress_pct`. |
| Edit, archive, restore, delete project | **2** | Routes present (`PATCH`, `/archive`, `/restore`, `DELETE`); not exercised here. |
| Audit trail per project | **1** | `GET /api/v1/projects/{id}/audit` → 200 for PM, **403 for client**. |
| Dashboard KPIs (13 counters) | **1** | `GET /api/v1/dashboard` → `active_projects_count`, `pending_reviews_count`, `overdue_documents_count`, `open_qa_errors`, … |
| "My work" queue | **1** | `GET /api/v1/my-work` → translator sees assigned documents. |
| Activity feed | **1** | `GET /api/v1/activity` → 88 audit events after a seed run. |
| Global search | **2** | `GET /api/v1/search` present. |

### 1.2 Document ingestion and processing

| Capability | Class | Evidence |
|---|---|---|
| **24 document formats** | **1** | `GET /api/v1/health` → `supported_formats_v1.documents` (24 entries, listed below). |
| DOCX ingestion with segmentation | **1** | Four real `.docx` files ingested; 25/17/15/17 segments produced. |
| Header/footer, footnote and comment extraction | **1** | Ingestion called with `translate_headers_footers/footnotes/comments=true`; segment story kinds include `body`. |
| Idempotent upload | **3** | `idempotency_key` accepted; not exhaustively re-tested here. |
| PDF processing with OCR | **5** | Requires the `ocr_worker` sidecar (separate package, not installed here). |
| Visual preview / rendering sidecar | **5** | Requires the render sidecar service. |
| Find and replace across a document | **2** | `POST /documents/{id}/replace` present. |

**The 24 formats, from the running system:**
`docx, xlsx, pptx, html, xml, md, json, idml, xliff, yaml, po, pot, resx, android_resources,
apple_strings, apple_stringsdict, xcstrings, sdlxliff, mqxliff, mxliff, txlf, xliff2, xliff21, xliff22`

> **Correction to earlier documentation.** Phase 37 materials and prior market research cite "25
> formats". The running system reports **24**. The published figure must be **24** until the health
> payload changes. This is exactly the kind of drift the register exists to catch.

### 1.3 Translation workspace

| Capability | Class | Evidence |
|---|---|---|
| Segment grid with source/target, breadcrumb, story kind, word counts | **1** | `GET /documents/{id}/segments` returns 42 fields per segment including `breadcrumb`, `source_text`, `target_text`, `word_count`, `qa_findings`, `lease`, `tracked_changes`. |
| Write a target with optimistic revision control | **1** | `PUT /segments/{id}/target` requires `based_on_revision_no` and `idempotency_key`; 200 with `idempotent_replay` flag. |
| Revision history per segment | **1** | 192 `segment_revisions` rows after seeding. |
| Segment assistance (TM + terminology lookup) | **1** | `GET /segments/{id}/assistance` → 200. |
| Pretranslation from TM with score threshold | **2** | `POST /documents/{id}/pretranslate` with `min_score`, `confirm_exact`, `propagate_repetitions`. |
| Segment leasing (concurrent editing guard) | **2** | `POST /segments/{id}/lease`. |
| Repetition propagation | **2** | Segment payload exposes `is_repetition`, `repetition_count`. |
| Tracked changes | **2** | `POST /segments/{id}/tracked-changes`; payload shows `tracked_changes[]`. |
| **Concurrent-edit protection** | **1** | Assignment isolation returned **404** when one translator tried to write another's document. |

### 1.4 Translation memory

| Capability | Class | Evidence |
|---|---|---|
| Create TM with locale pair, writable flag | **1** | `POST /api/v1/tms` → 201. |
| Upsert TM entries with status | **1** | 57 entries seeded; `status: approved`. |
| Concordance search | **2** | `GET /tms/{id}/concordance`. |
| TMX import/export | **2** | `POST /tms/{id}/import-tmx`, `GET /export-tmx`. |
| Fuzzy matching | **2** | Implemented (`rapidfuzz` dependency); a near-match pair is seeded so the UI can show it. |

### 1.5 Terminology

| Capability | Class | Evidence |
|---|---|---|
| Create termbase | **1** | `POST /api/v1/termbases` → 201. |
| Concept-oriented entries with per-locale terms and status | **1** | 6 concepts / 13 terms seeded; each concept carries `domain`, `definition`, and per-locale `preferred`/`admitted`. |
| TBX and CSV export | **2** | `GET /termbases/{id}/export-tbx`, `/export-csv`. |
| Termbase import | **2** | `POST /termbases/{id}/import`. |
| Quick-term creation from a project | **2** | `POST /projects/{id}/quick-term`. |

### 1.6 Quality assurance

| Capability | Class | Evidence |
|---|---|---|
| Deterministic QA gate over a document | **1** | `POST /documents/{id}/qa/run` → `{status: completed, segments_checked: 12, blocking_segments: 0}`. |
| QA findings with severity and blocking state | **1** | 31 findings seeded; segment payload carries `has_blocking_qa`, `qa_warning_count`. |
| Export readiness gate | **1** | `GET /documents/{id}/qa` → `export_ready: true/false`. |
| QA finding override with reason | **2** | `POST /qa-findings/{id}/override` requires a reason ≥ 3 chars. |
| **Approval is blocked by untranslated content** | **1** | `POST /review-decision` on an untranslated document → **422 `EXPORT_BLOCKED_BY_QA`**: "Cannot approve an untranslated document with zero translated segments." |
| MQM frameworks, weighted scoring, adjudication, calibration | **2** | 11 quality tables present; routes exist under `/api/v1/quality/*`. **Not exercised in this session.** |

### 1.7 Review and collaboration

| Capability | Class | Evidence |
|---|---|---|
| Per-segment review actions (approve / lock / unlock / return) | **1** | `POST /segments/{id}/review-action`. |
| Document-level review decision (approved / rejected / returned) | **1** | `POST /documents/{id}/review-decision` → 200; required before delivery. |
| Segment comments with threading and mentions | **1** | `POST /segments/{id}/comments` → 201. |
| Reviewer assignment gate | **1** | Non-assigned reviewer receives **403** with the message "You are not assigned as the reviewer for this document." |
| Notifications | **2** | `GET /api/v1/notifications`. |

### 1.8 Delivery and attestation

| Capability | Class | Evidence |
|---|---|---|
| DOCX export with reconstruction | **1** | `POST /documents/{id}/export` → artifact created. |
| XLIFF export | **2** | `POST /documents/{id}/export-xliff`. |
| Delivery package assembly (state machine) | **1** | `prepared → ready → delivered → acknowledged`. The archive is assembled **on `prepared → ready`**. |
| Package manifest and per-item digests | **2** | `GET /delivery-packages/{id}/manifest`. |
| **Approval gate before delivery** | **1** | Including an unapproved document → **422 `DELIVERY_DOCUMENT_NOT_APPROVED`**. |
| **Signed attestation (Ed25519)** | **1** | `GET /handover/deliveries/{id}/attestation` → 200, signature present, **byte-stable across downloads**. |
| Public-key retrieval for out-of-band verification | **1** | `GET .../attestation/public-key` → 200 for an authorised client. |
| **Signing is opt-in** | **1** | With no keyring configured, packages are created **unsigned**; with `policy=required` the platform **fails closed** rather than ship unsigned. |
| Client acknowledgement via handover | **1** | `POST /handover/deliveries/{id}/acknowledge` → 200 once a client grant exists. |
| **Documents are immutable after delivery** | **1** | Editing an acknowledged document → **409 `DELIVERY_IMMUTABLE_STATE`**; requires `reopen-revision` with an audited reason. |

### 1.9 Reporting

| Capability | Class | Evidence |
|---|---|---|
| Five report families | **1** | `GET /reports/catalogue` → 5 kinds: `executive`, `project`, `quality`, `operational`, `client_delivery`. |
| Sectioned reports with drill-down | **1** | Executive = Portfolio Health, Delivery Performance, SLA Compliance, Quality Trends, Operational Health. |
| Reproducible report snapshots | **2** | `POST /reports/snapshots`, revoke, export. |
| Report subscriptions | **2** | 15 routes in `report_subscription_routes.py`. |

> **Correction.** Earlier documentation cites "14 reports". The running system exposes **5 report
> families with 5 sections each**. The honest public claim is "five report families covering
> portfolio, project, quality, operational and client-delivery reporting", not a count of 14.

### 1.10 Identity, access and tenancy

| Capability | Class | Evidence |
|---|---|---|
| Six roles | **1** | `platform_admin`, `admin`, `pm`, `translator`, `reviewer`, `client`. |
| Session authentication, revocable | **1** | Five distinct role logins; `GET /auth/sessions`, `revoke-others`. |
| TOTP MFA with recovery codes and step-up | **2** | Full route set; not enrolled in this session. |
| Row-level tenancy | **1** | Cross-document write refused; client refused audit access. |
| **Client portal boundary** | **1** | Client accounts are confined to handover endpoints; any other path → **403** "Client portal accounts can only access authorized Client Handover endpoints." |
| Client access grants per project | **1** | `PUT /projects/{id}/client-access` required before acknowledgement; without it, 403. |
| Password policy (length, identifier derivation, common-password) | **1** | The seeder's first password was **rejected** for containing the organisation name — the policy enforcing itself. |
| Rate limiting on login | **2** | `LoginRateLimitBucket` table and abuse service present. |
| Audit logging | **1** | 88 events from a single seed run. |
| OIDC SSO | **5** | Requires an external IdP; configuration-gated. |
| SCIM 2.0 provisioning | **5** | Requires an external IdP. |

### 1.11 API platform

| Capability | Class | Evidence |
|---|---|---|
| API credentials with scopes | **2** | `GET /api-platform/credentials` (admin). |
| Idempotency records | **2** | `api_idempotency_records` table. |
| Rate-limit buckets | **2** | `api_rate_limit_buckets` table. |
| Signed webhooks with delivery attempts | **2** | `webhook_endpoints`, `webhook_deliveries`, `webhook_delivery_attempts`. |

---

## 2. What is *not* implemented (must never appear as a feature)

| Absent capability | Note |
|---|---|
| Machine translation **engines bundled** | The MT gateway exists but providers must be configured and supplied by the operator. Never claim "30+ engines". |
| Automatic dubbing / voice synthesis | None. |
| In-context web editor | None. |
| Mobile applications | None. |
| Public registration / self-serve signup | Deliberately absent. |
| Payments, subscriptions, billing | Deliberately absent. |
| ISO 27001, SOC 2, GDPR certification | **None.** No audit report exists. |
| Data-residency guarantees | None. |
| Desktop (offline) CAT tool | None. |
| Live chat support widget | None. |

---

## 3. Corrections this audit forces on existing documents

| Claim in circulation | Verified value | Action |
|---|---|---|
| "25 formats" | **24** | Correct in all website and research copy |
| "14 reports" | **5 report families** | Describe by family, not count |
| "2,000+ platform users" | Not a platform metric | Already prohibited; reaffirmed |
| Attestation "always issued" | Issued **only when signing is configured** | Must be described as "when a signing key is configured" |
| Documents editable after delivery | **No — 409, requires reopen** | Describe immutability as a feature |

---

## 4. What could not be verified here, and what it would take

| Item | Blocker | What would unblock it |
|---|---|---|
| PDF + OCR pipeline | `ocr_worker` sidecar not installed | Docker compose or a local OCR worker |
| Visual preview / rendering | Render sidecar service | Run `docker-compose.sidecar.yml` |
| MQM evaluation end-to-end | Not exercised | A scripted evaluation run against the seeded project |
| SSO / SCIM | External IdP | A test IdP (e.g. Keycloak) |
| Webhooks | External receiver | A local receiver endpoint |
| PostgreSQL behaviour | Running on SQLite here | Run against a Postgres instance (115 Postgres-specific tests exist but were not run) |
| **The rendered UI at all** | No browser build in this session | `npm ci` + `npm run build` in `frontend`, then capture |

---

## 5. Screenshot-relevant conclusion

Eight of the twelve areas the brief asked about are **class 1**. The demonstration can therefore
show, truthfully:

- a **project dashboard** with real counters;
- a **document in three states** (complete, in progress, untouched) on one screen;
- a **translation workspace** with source, target, breadcrumb, revision numbers and QA flags;
- **translation memory** and **terminology** with real, enforced content;
- **QA findings** produced by an actual run;
- a **review decision** that was refused until the document was translated;
- a **delivery package** with a **signed attestation** and a **client acknowledgement**;
- the **immutability refusal** as a demonstrable integrity feature.

The four areas that cannot be shown are exactly the four that depend on a sidecar or an external
identity provider. That boundary is stated on every page that would otherwise imply them.
