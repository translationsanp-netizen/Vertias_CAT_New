# Phase 13 — Live TMU Integration & Production Readiness

**Status:** Authorized to begin by the project owner on 2026-11-10  
**Repository:** `translationsanp-netizen/Vertias_CAT_New`  
**Target integration system:** Existing TMU / Afghan Notary platform  
**Decision boundary:** Integration engineering is authorized. Production cutover, customer-data migration, and enabling production traffic remain controlled release decisions; they are not implied by this architecture document.

## 1. System boundary and ownership

VeritasCAT remains an independently deployable CAT service. TMU remains the system of record for its existing clients, linguists/agencies, and TMU-side project administration.

Do **not** merge the TMU and VeritasCAT databases, share database credentials, or make VeritasCAT depend directly on TMU's Supabase tables. Integration must occur through authenticated, versioned APIs and explicit data contracts.

| Concern | System of record | VeritasCAT responsibility |
|---|---|---|
| TMU client, agency, linguist and TMU administrator identities | TMU / Supabase Auth | Maintain a mapped external subject and a separate CAT account/role; never trust client-supplied role claims |
| TMU customer/project request | TMU | Receive a validated CAT job representation and preserve the TMU external ID |
| CAT workspace, documents, segments, TM/TB, assignments, QA and review state | VeritasCAT / Neon | Own CAT execution and its internal authorization |
| Source and delivered files | Originating system owns its original; each system owns its stored copy | Exchange files through private, scoped, expiring transfer grants; retain hashes and provenance |
| CAT progress and delivery status | VeritasCAT for CAT workflow state; TMU for TMU-facing request state | Publish idempotent status events and final delivery metadata |
| Audit | Both systems for their own actions | Correlate events with a shared integration/correlation ID without sharing raw secrets |

## 2. Target integration topology

```text
TMU web application
  ├─ Existing Supabase Auth / TMU identity
  ├─ Existing TMU project and client records
  └─ TMU Integration Adapter (server-side / Edge Function)
         │
         │ authenticated, versioned HTTPS API
         ▼
VeritasCAT Integration API
  ├─ External identity mapping + tenant/role resolution
  ├─ Job dispatch + idempotency + durable event/outbox handling
  ├─ File-transfer authorization + integrity verification
  └─ Status and delivery callbacks
         │
         ▼
VeritasCAT application services
  ├─ Neon PostgreSQL (CAT-owned records)
  └─ Private Cloudflare R2 (CAT-owned artifacts)
```

The integration adapter belongs on the server side of TMU. Browser clients must never receive service credentials, integration signing keys, or unrestricted R2 credentials.

## 3. Integration contracts

### 3.1 Identity federation

- Treat the TMU Supabase user ID as an external subject, not as a VeritasCAT primary key.
- Define a server-to-server trust contract with issuer, audience, allowed signing algorithms, key rotation, short token lifetime, clock-skew policy, and explicit subject/organization mapping.
- Validate token signature and claims server-side. Do not accept a raw user ID, email address, role, organization ID, or `X-TMU-Actor-Id` header as proof of identity.
- Map only explicitly approved TMU roles to CAT roles. CAT authorization remains enforced by VeritasCAT's existing tenant and resource checks.
- Support deprovisioning and role-change propagation with revocation or bounded token lifetime.
- SSO protocol choice (OIDC federation/token exchange versus SAML-backed broker) must be based on the actual TMU auth capabilities; do not assume that a browser Supabase access token is automatically a valid CAT API credential.

### 3.2 Job dispatch

Define a versioned request contract with, at minimum:

- TMU job ID and organization/customer correlation identifiers;
- source and target BCP-47 locale identifiers;
- document manifest, byte sizes, media types and SHA-256 hashes;
- service/workflow type, instructions, due date and priority;
- approved TMU-side requester and authorized CAT recipient/organization;
- idempotency key and schema version.

The CAT API must validate the caller, tenant mapping, supported locale/workflow, file limits and manifest integrity before creating a CAT project. Repeated dispatches with the same idempotency key must not create duplicate projects.

### 3.3 File and artifact exchange

- Keep both R2 buckets private. Do not enable public object URLs.
- Use narrowly scoped, short-lived, single-purpose transfer grants or server-mediated streaming. Never expose bucket credentials.
- Verify size, media type, SHA-256, object key prefix and authorization at both ends.
- Preserve original source files as immutable inputs. CAT-generated deliverables must be immutable/versioned and linked to the job and document revision.
- Record artifact hashes, source/destination system, transfer time, actor/service identity and correlation ID.

### 3.4 Status, review and delivery synchronization

- Define a finite state mapping between TMU and CAT; do not mirror internal CAT states blindly.
- Use signed callbacks or authenticated polling, durable outbox delivery, idempotent event IDs, retry with bounded backoff, and dead-letter visibility.
- Publish only approved external milestones (accepted, in progress, review, returned for correction, approved, delivered, blocked).
- Final delivery must include immutable artifact references, hashes, locale, revision, approval state and delivery timestamp.
- A callback failure must not silently mark a CAT job as delivered.

### 3.5 Audit and privacy

- Maintain separate audit trails in each system and correlate them with a non-secret integration ID.
- Redact credentials, access tokens, document contents and personal data from application logs.
- Apply least privilege, tenant isolation, data minimization, retention limits and explicit deletion/retention ownership.
- Do not transfer TMU client records, unrelated user profiles, or historical documents merely to establish integration.

## 4. Implementation work packages

| Work package | Deliverable | Completion condition |
|---|---|---|
| P13-01 — Integration contract | Versioned OpenAPI schemas, role mapping, state mapping, error model and idempotency rules | Both systems' contracts are explicit and reviewed |
| P13-02 — CAT trust boundary | External subject mapping, service authentication, token validation, tenant/role enforcement and revocation behavior | No user/role/tenant spoofing path; CAT RBAC remains authoritative |
| P13-03 — Job dispatch | Authenticated create/accept/cancel operations with idempotency and durable processing | One TMU request creates at most one CAT job |
| P13-04 — Secure file exchange | Private transfer grants, manifest validation, hash verification and immutable artifact references | Authorized files move in both directions without public buckets or leaked credentials |
| P13-05 — Status and delivery | Signed/authenticated callbacks, outbox, retries, delivery receipt and reconciliation | Retries do not duplicate or regress state; final artifact provenance is retained |
| P13-06 — Production hardening | Least-privilege DB roles, secret/key management, MFA policy, email delivery, backups/recovery, observability, incident and rollback runbooks | Production controls are configured and evidence-backed |
| P13-07 — Controlled live pilot | Limited organization/user cohort, explicit data scope, support owner, rollback switch and success criteria | Pilot is approved, monitored and reversible before broader cutover |

## 5. Production-readiness blockers carried forward

These are implementation/configuration work items, not a request to repeat completed CAT feature tests.

1. **Database privilege separation.** Staging currently uses an elevated Neon role accepted only as a bounded staging exception. Production must use a migration/owner role for Alembic and a separate least-privilege runtime role. The runtime application must not execute schema DDL or create indexes at service startup. Bootstrap identity provisioning must be a controlled one-off operation rather than a recurring startup write.
2. **MFA operational proof and policy.** The MFA keyring is configured and startup fail-closed enforcement is enabled in staging. Production must use independently managed secrets and an approved enrollment/recovery/step-up policy. Preserve the distinction between configuration validation and end-to-end MFA behavior.
3. **Password-reset delivery.** Staging reset delivery is disabled because no production SMTP/provider is configured. Select and configure an approved transactional email provider, sender domain, delivery monitoring and secret rotation before enabling production password reset.
4. **Production isolation.** Provision production-specific database, R2 bucket/prefix, secrets, domains, CORS allowlist, service identities and deployment environment. Staging credentials and artifacts must never be reused.
5. **Recovery and operations.** Define database backup/PITR and restore ownership, artifact recovery, retention/deletion, monitoring/alerting, security incident response, audit access and rollback procedures.
6. **Legal and data governance.** Approve data-processing purpose, residency/retention, confidentiality classification, access roles and cross-system deletion responsibilities before transferring live client documents.

## 6. Explicit non-goals

- No database merge or direct cross-database access.
- No replacement of TMU's Supabase Auth or existing TMU identity records.
- No broad replication of TMU users, clients or historical files into CAT.
- No public R2 bucket, permanent signed URL, browser-held service secret or shared production database credential.
- No production cutover, bulk migration, or unbounded live pilot without scoped release approval and rollback ownership.
- No changes to already working CAT translation, TM/TB, QA, review or DOCX workflows unless an integration contract requires a narrowly scoped adapter.

## 7. Immediate engineering sequence

1. Freeze the integration boundary and publish the API/data contract (P13-01).
2. Refactor CAT startup so production runtime does not perform migrations, schema creation, index DDL or bootstrap account writes; separate migration and runtime database credentials (P13-06 prerequisite).
3. Implement external identity mapping and server-to-server trust in CAT (P13-02).
4. Implement idempotent job dispatch and secure artifact exchange (P13-03/P13-04).
5. Implement status/delivery events and operational reconciliation (P13-05).
6. Complete production controls and a limited, reversible pilot plan (P13-06/P13-07).

**Current decision:** Phase 13 engineering is authorized. This document does not assert that production is ready or that a production connection/cutover has occurred.
