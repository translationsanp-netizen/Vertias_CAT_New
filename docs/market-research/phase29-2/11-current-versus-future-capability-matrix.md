# 11 — Current-versus-Future Capability Matrix

**Research date:** 2026-12-03. Consolidated view across product, service and commercial capability.
Every "current" entry was verified against code; every "future" entry is a plan, **not** a capability.

## 1. How to read this

| Column | Meaning |
|---|---|
| **Status** | `Current` (works, evidenced) · `Partial` · `Absent` · `Planned` |
| **Evidence** | Code anchor or the document that establishes it |
| **Sellable?** | May this be described as available to a customer **today**? |

The **Sellable?** column is the one that matters for the website and for sales conversations. A
capability can be `Current` and still not be sellable (e.g. MQM exists but is not a productised customer
service), and it can be `Partial` and sellable with honest qualification.

## 2. Platform capability (Business Line A)

| Capability | Status | Evidence | Sellable? |
|---|---|---|---|
| CAT editor / translation workbench | **Current** | `backend/app/` translation services; `frontend/src` editor | **Yes** |
| Translation memory | **Current** | `TranslationMemory`, `ProjectTmBinding` | **Yes** |
| Terminology / termbases | **Current** | `ProjectTermbaseBinding` | **Yes** |
| XLIFF and 25+ format support | **Current** | `filters/detector.py`, AST-verified 25 formats | **Yes** |
| Workflow orchestration | **Current** | Phase 17; `workflow_service.py` | **Yes** |
| Separation of duties (blocks self-review) | **Current** | `review_service.py:1838`; tested (3 modules) | **Yes, as internal control** — not as a "buyer-verifiable attestation" |
| MQM framework (8 base categories) | **Current** | `mqm/framework.py` `BASE_CATEGORIES` | **Yes as internal quality**; **not** as a customer-facing MQM product |
| MQM adjudication & agreement (κ) | **Current** | `mqm/scoring.py`, `mqm/agreement.py`; persisted with constraints | **No** — internal detail |
| Reporting (5 kinds, 12 sections, 3 formats) | **Current** | `reporting/catalogue.py` (`client_delivery` included) | **Yes** |
| Signed delivery attestation (Ed25519, schema 1.0) | **Current but operationally inactive** | `delivery_attestation_service.py` (503 lines, 4 states); policy default `"optional"` | **No** — 0/16 procurements requested it; do not lead with it |
| SSO / identity federation | **Current** | Phase 24; `identity/`; 7 SSO browser tests (read-only) | **Yes, where configured** — per-tenant SSO is manual |
| SCIM provisioning | **Current** | `identity/scim/` | **Yes, as configured** |
| Scoped API credentials / API platform | **Current** | Phase 25; `api_platform/` | **Yes** |
| Multi-tenant data isolation | **Current** (engineering) | `Organisation`; SQL-scoped services; 5+ isolation tests | **Yes, as a property** |
| Self-service tenant provisioning | **Absent** | 0 hits | **No** |
| Subscription plans / entitlements | **Absent** | `subscription` hits are report subscriptions; `seat` 0 | **No** |
| Usage metering / billing | **Absent** | `billing` 1, `payment` 0 | **No** |
| Onboarding / training system | **Absent** | `onboarding` 0, `training` 0 | **No** |
| Support tiers / ticketing | **Absent** | — | **No** |

## 3. Service-delivery capability (Business Line B)

| Capability | Status | Evidence | Sellable? |
|---|---|---|---|
| Human translation delivery | **Partial** (operational, not systemised) | TMU capability is owner-supplied; platform supports in-platform production | **Yes, with honest scoping** |
| Independent revision as a distinct stage | **Partial** | `enforce_separation_of_duties` supports in-platform; no service-stage model | **Yes** — and strongly supported by procurement evidence (6/16) |
| Editing / proofreading | **Partial** | In-platform review capability | **Yes** |
| Linguistic QA as a service | **Partial** | MQM exists internally | **Yes, described as a process** — not as a software deliverable |
| Legal / notarial translation | **Partial** | Depends on ANP standing and jurisdiction | **Yes, with the "where legally authorised" qualifier — every time** |
| Certified translation | **Partial / conditional** | Jurisdiction- and translator-status-dependent | **Only with qualifier** |
| Technical translation | **Partial** | Domain coverage in network — unverified | **Yes, with coverage caveat** |
| Medical translation | **Partial** | Requires specialists; coverage unverified | **Yes, with coverage caveat** |
| Localization | **Partial** | — | **Yes** |
| Transcription | **Unverified** | No evidence of network capacity | **No, until confirmed** |
| Interpretation | **Unverified** | Distinct operation; no evidence of capacity | **No, until confirmed** |
| Specialist / SME translation | **Partial** | Depends on domain | **Yes, with coverage caveat** |
| Large multilingual programs | **Partial / aspirational** | Requires PM capacity; no capacity data | **Careful** — describe as an ambition only if credible |

## 4. Commercial capability

| Capability | Status | Evidence | Sellable? |
|---|---|---|---|
| Inquiry intake | **Absent** | `inquiry` 0 hits | **No** |
| Scope / feasibility assessment record | **Absent** | — | **No** |
| Quotation generation & tracking | **Absent** | `quotation` 0, `rfq` 0 | **No** |
| Contract / SOW instrument | **Absent** | `contract` hits are API contracts | **No** |
| Client acceptance record | **Partial** | In-platform client delivery reporting; no acceptance sign-off | **No** |
| CRM / pipeline | **Absent** | — | Out of scope for this phase |
| Services invoicing | **Absent** | `invoice` 1 hit (unrelated) | **No** |
| SaaS billing | **Absent** | — | **No** |

## 5. Workforce capability

| Capability | Status | Evidence | Sellable? |
|---|---|---|---|
| Professional network (coordinated capacity) | **Owner-supplied, unverified** | No records in system | **Only qualitatively** — no counts, no profiles |
| Linguist / specialist records | **Absent** | 0 hits competence/qualification; no `Linguist` model | **No** |
| Qualification / credential evidence | **Absent** | `credential` = API credentials only | **No** |
| Language-pair profiles | **Absent** | `language_pair` = MT provider checks | **No** |
| Subject-matter profiles | **Absent** | `subject_matter` 0 | **No** |
| Availability / eligibility | **Absent** | `availability` = SSO endpoints | **No** |
| Capacity planning | **Absent** | `capacity` 0 | **No** |
| Per-deliverable attribution | **Partial** | Separation of duties; `attribution` = MT provider only | **No** — internal only |

## 6. The four rows that determine what the business can honestly claim

1. **Tenant isolation is real; commercial tenancy is not.** The safest engineering claim the business can
   make is that customer data is isolated. It cannot claim that a customer can sign up and get an
   account.
2. **The platform is sellable as software; the subscription business is not yet sellable as a
   subscription.** Capability: yes. Commercial mechanism: no. Every website and sales line must respect
   this (`08` §5).
3. **TMU can deliver; TMU cannot yet quote or contract in-system.** The service is real; the commercial
   front end is absent.
4. **The network is a delivery asset, not a product feature and not a user base.** No records exist to
   substantiate any quantitative or qualitative claim about it beyond the owner's statement.

## 7. Summary counts

| Domain | Current | Partial | Absent |
|---|---|---|---|
| Platform (17 rows) | 13 | 1 | 4 |
| Services (13 rows) | 0 | 11 | 2 (unverified) |
| Commercial (8 rows) | 0 | 1 | 7 |
| Workforce (8 rows) | 0 | 1 | 7 |

**Reading the totals:** platform capability is **mature**; every other domain is **early or absent**. The
business has built the technology first and the commercial and workforce layers not at all. That is the
central fact this matrix establishes, and it is the basis for the priority ordering in `10`.
