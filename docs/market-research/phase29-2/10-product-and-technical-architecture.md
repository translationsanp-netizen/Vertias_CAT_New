# 10 — Product and Technical Architecture Implications

**Research date:** 2026-12-03. Every classification below was checked against code in this repository.
**Nothing was implemented.**

## 1. Classification of the 17 items in the brief

Legend: **1** = implemented and evidenced · **2** = partially implemented · **3** = not implemented ·
**4** = requires additional discovery.

| # | Item | Class | Evidence |
|---|---|---|---|
| 1 | **Independent SaaS organizations and tenant isolation** | **2** | `Organisation` model exists (`backend/app/db/models.py`); `organisation_id` foreign keys on tenant-scoped entities; role constraint `platform_admin/admin/pm/translator/reviewer/client`. Service-layer queries scope by organisation in SQL; isolation tested (`test_tenant_and_client_isolation`, `test_cross_tenant_client_cannot_reach_the_signed_evidence`, `test_evidence_requires_an_authorized_client_and_respects_tenant_isolation`). **Not implemented:** self-service tenant provisioning, per-tenant configuration/branding, tenant lifecycle (create/suspend/delete), cross-tenant admin views. The isolation is real; the *commercial* tenancy is not. |
| 2 | **Subscription plans and entitlements** | **3** | 0 hits for plan/subscription records tied to billing. `subscription` appears in 17 files / 737 occurrences, and all are **report subscriptions** (Phase 23 scheduled reporting) or API endpoint subscriptions — unrelated to commercial plans. `entitlement` appears 3 times, all in authorisation prose, not a billing entity. No `Plan`, `Entitlement`, `Seat` model (`seat` 0 hits). |
| 3 | **Usage metering and billing** | **3** | `billing` 1 hit, `invoice` 1 hit, `payment` 0, `licensing` 0, `quota` 2 (unrelated). No metering subsystem. Phase 5 MT/LLM usage accounting exists for provider cost attribution, but it is not customer billing metering. |
| 4 | **Enterprise licensing** | **3** | No licence instrument, licence key, or entitlement enforcement. |
| 5 | **Customer inquiries and service quotations** | **3** | `inquiry` 0, `quotation` 0, `rfq` 0, `service_request` 0, `proposal` 0 hits in `backend/app`. No public form endpoint. **The Line B commercial front end does not exist.** |
| 6 | **Managed translation projects** | **2** | `Project` model, project membership (`ProjectClientMembership`), workflow phases 17/18, review service, MQM. **Not implemented:** a project type for externally-contracted managed services, client-facing project records for non-platform customers, or a services project lifecycle distinct from platform work. |
| 7 | **Service agreements and project contracts** | **3** | No contract entity. 45 `contract` hits are all type/API-contract concepts (`openapi_contract`, interface contracts), not commercial agreements. |
| 8 | **TMU project-management workflows** | **2** | Platform PM workflows exist (role `pm`, assignment, workflow orchestration). **Not implemented:** capacity-aware assignment, quoting-to-project handoff, external-client project management. |
| 9 | **Professional capacity and assignment management** | **3** | `capacity` 0 hits. No capacity model, no assignment pool, no availability scheduling for network members. |
| 10 | **Linguist and specialist records** | **3** | **0 hits** for `competence`, `competency`, `qualification`, `reviser`. No `Linguist` or `Person` model. (`linguist` appears 56 times as prose and in "linguistic quality" naming.) Carried forward and re-confirmed from Phase 29.1. |
| 11 | **Qualification and credential evidence** | **3** | No credential entity for people. The 391 `credential` occurrences (39 files) are **API credentials** (`ApiCredential`, `credential_id`, `API_CREDENTIAL_SCOPES`) — machine authentication, not human qualifications. This distinction is the most easily-misread grep result in the codebase. |
| 12 | **Language-pair and subject-matter profiles** | **3** | `language_pair` hits (8) are all MT-provider capability checks (`unsupported_language_pair` in Argos/LibreTranslate). `subject_matter` 0 hits. **No linguist language-pair or domain profile exists.** |
| 13 | **Availability and eligibility** | **3** | `availability` hits (9) are all SSO availability endpoints. `eligibility` absent. No notion of a person being available for or eligible to take work. |
| 14 | **Translator/reviser/QA attribution** | **2** | **Partially, and narrower than the name suggests.** `enforce_separation_of_duties` (`review_service.py:1838`) blocks self-review and is tested. Review/QA assignment records exist within projects. **Not implemented:** per-deliverable attribution of *who* approved a specific deliverable in a form a customer could be handed; `attribution` hits (7) are all **MT provider attribution** in the gateway, unrelated. |
| 15 | **Customer-specific delivery and acceptance** | **2** | Deliverable generation and `client_delivery` report kind exist (5 `REPORT_KINDS` incl. `client_delivery`; 3 `EXPORT_FORMATS`: json/csv/pdf). Client-scoped access is tested. **Not implemented:** customer acceptance sign-off artefact, correction-request cycle for external customers, acceptance record. |
| 16 | **Separate SaaS billing and professional-services invoicing** | **3** | No billing or invoicing of either kind. Requires 2, 3, 4 and 7 first. |
| 17 | **Integrated enterprise account management** | **3** | No account entity spanning subscription + services. Requires 2 and 7. |

**Tally: 0 implemented-and-evidenced · 5 partially implemented · 12 not implemented · 0 requiring
discovery (all 17 are already classifiable).**

That tally is uncomfortable and it is the honest result. The application is a capable, well-tested
**single-tenant-purpose translation system used by one organization**; the *business* capabilities that
would make it a commercial platform — plans, billing, provisioning, quoting, contracts, people records —
are almost entirely absent.

## 2. The one item worth re-examining before accepting its classification

**Item 1 (tenant isolation) is genuinely stronger than "partial" as an engineering property.** The
isolation is enforced in SQL, tested across five+ test modules, and there is explicit design reasoning
about cross-tenant 404s and absent administrator escapes. **If the question were "is the data safely
isolated?" the answer would be yes, and evidenced.**

It is classified **partial** only because the *item as the brief frames it* is "independent SaaS
organizations" — which requires provisioning, lifecycle and self-service that do not exist. The
distinction matters: the hard engineering is done; the commercial scaffolding around it is not.

## 3. Dependencies

```
        ┌──────────────────────────────────────────────┐
        │ 1. Commercial front end (item 5)             │  ← Line B cannot earn without this
        │    inquiry → scoping → quotation → contract  │
        └───────────────┬──────────────────────────────┘
                        │ needs
        ┌───────────────▼──────────────────────────────┐
        │ 2. Person & competence records (10,11,12,13) │  ← qualification requirement
        └───────────────┬──────────────────────────────┘
                        │ needs
        ┌───────────────▼──────────────────────────────┐
        │ 3. Capacity & assignment (9)                 │  ← can we staff this quote?
        └───────────────┬──────────────────────────────┘
                        │ enables
        ┌───────────────▼──────────────────────────────┐
        │ 4. Entitlements & billing (2,3,4,16)         │  ← Line A cannot charge without this
        └───────────────┬──────────────────────────────┘
                        │ enables
        ┌───────────────▼──────────────────────────────┐
        │ 5. Integrated accounts (7,17)                │  ← Line C productisation
        └──────────────────────────────────────────────┘
```

**Two independent chains, not one:**
- **Services chain:** 5 → 10/11/12 → 9 (quote, then staff, then deliver)
- **Software chain:** 2/3/4 → 16 (plan, then meter, then bill)

They meet only at item 7/17 (integrated accounts). **This matters for sequencing: the two chains can be
built in parallel without blocking each other, and neither requires the other to start.**

## 4. The three priorities

Recommended with dependencies respected, and deliberately **not** the three largest items.

### Priority 1 — Commercial front end for managed services (item 5)

**What:** inquiry intake → scoping record → quotation artefact → quotation acceptance, as a minimal,
auditable path. Not a CRM. A record of what was asked, what was quoted, what was accepted.

**Why first:** it is the only item on either chain that **directly gates revenue** for the line with the
only documented demand. Line B can currently deliver work but cannot quote or contract it in-system, so
every engagement runs on email and produces no reusable record. Building anything else first means
improving a business that cannot yet transact.

**Feasibility:** highest of the three. It is document-and-record modelling, not distributed systems.
**Risk if skipped:** TMU remains a hand-operated agency with a sophisticated platform behind it.

### Priority 2 — Person, qualification and competence records (items 10, 11, 12, 13)

**What:** a person entity with role (translator/reviser distinct), language pairs, subject domains,
qualification records with document references, accumulated volume by domain with recency, and
eligibility/availability state.

**Why second, though it was Phase 29.1's first priority:** it is **no longer speculative** — `01` §4
established it is the instrument TMU needs for its own tender qualification stages, where 11 of 16
reviewed procurements demanded named linguists and CVs, and 10 of 16 demanded a separate reviser
standard. It is also the requirement LSP customers face from the same buyers. But it does not gate
revenue on its own: without a way to quote, a bench of documented linguists still cannot be sold.

**Scope discipline (carried unchanged from Phase 29.1):** build the record and the export; **do not**
build certificate authenticity validation, and never present a stored document as verified. Only 2 of 16
buyers commit to verifying; none asks the supplier to prove authenticity. The data model needs
`declared` vs `buyer_confirmed` as distinct states from the outset.

### Priority 3 — Entitlements and tenant provisioning (items 1 completion, 2, 3 minimally)

**What:** plan definition, entitlement resolution, seat counting, and self-service or admin-driven tenant
provisioning. **Metering and payment can follow** — but nothing can be sold as a subscription without
entitlements and provisioning, because there is no way to give a customer a bounded, isolated, correctly
limited account.

**Why third:** the isolation engineering is already done and tested, so this is the thinner remaining
half. But it must precede any published price or signup flow (`06` §3): a "Buy now" button with no
provisioning is a broken promise.

**Explicitly not in this priority:** payment processing, invoicing, dunning, usage-based metering. Those
depend on a plan model existing first, and usage pricing is deferred (`09` §2).

## 5. What should not be built, and why

| Tempting build | Why not now |
|---|---|
| **Signed attestation enhancements** | 0 of 16 reviewed procurements asked for cryptographic verification. Already built and tested; keep, do not extend (`phase29-1/05`). |
| **MQM expansion as a customer-facing product** | 0 of 16 named MQM; buyers bring their own rubrics. Keep as internal quality mechanism. |
| **Usage metering before plans** | Metering without a plan definition measures nothing chargeable. |
| **Marketplace / directory features** | Explicitly barred by the business model (`02` Rule 1, `08` §6). |
| **Enterprise support/SLA tooling** | The bar on contractual uptime SLAs is absolute; do not build toward a promise that cannot be made. |
| **Competitor-matching feature lists** | No competitor product was tested; matching features against unverified lists is not evidence-based. |

## 6. What this means for the Phase 30 plan

Phase 30 planning should treat the two chains as **separate workstreams with separate success criteria**:

- **Services chain** succeeds when TMU can quote, contract, staff and deliver a managed project with a
  complete record.
- **Software chain** succeeds when a customer can be provisioned, entitled, and (later) billed without
  manual intervention.

Merging them into one "commercial platform" epic would obscure that the first is a records problem and
the second is a tenancy-and-billing problem, with different skills and different risks.
