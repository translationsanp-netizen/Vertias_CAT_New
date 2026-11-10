# Phase 6 — Revision 9 Operator Acceptance & Evidence Reconciliation

**Recorded:** 2026-11-10  
**Purpose:** Current status addendum to the historical Phase 6 isolated-staging acceptance report.

## 1. Current decision

**STAGING FUNCTIONAL ACCEPTANCE: OPERATOR-ACCEPTED, WITH EXPLICIT EVIDENCE QUALIFICATIONS.**

On 2026-11-10, the operator confirmed that the deployed CAT application and its workflows have been manually tested and work correctly, and explicitly instructed that no further verification cycle is wanted. This is recorded as operator acceptance, not as a generated test report or independent proof of every control.

**This is not production-readiness approval.** It does not authorize production cutover, real client data, production credentials, or live TMU/ANP traffic. Staging remains isolated.

## 2. Superseded hold and authorization statements

The earlier Revision 7 report and Revision 8 PR description said SEC-HOLD-01 was unresolved, G0-06 was blocked, Part B was unauthorized, and Phase 13 was unauthorized. Those statements were historically accurate but are superseded by later operator actions and authorizations:

- **SEC-HOLD-01 — credential rotation:** operator subsequently confirmed the exposed Neon staging credential was rotated, Render TMU_CAT_DATABASE_URL updated, and the service recovered successfully. No secret is reproduced here.
- **G0-06 — MFA keyring enforcement:** operator subsequently confirmed the MFA keyring and active version v1 were configured, TMU_CAT_MFA_REQUIRE_ENCRYPTION_KEY=true was set, and Render startup succeeded. This records configuration/startup enforcement only; it does not claim independent end-to-end MFA enrollment, recovery-code or step-up evidence.
- **Part B:** operator explicitly authorized synthetic staging write testing. The earlier unauthorized status is no longer current.
- **Phase 13:** operator explicitly authorized Phase 13 engineering on 2026-11-10. This authorizes engineering in roadmap sequence, not production cutover.

## 3. Manual acceptance versus automated evidence

The operator's manual acceptance covers the deployed application's functional workflows, including authentication/session handling and role access; projects and CAT resources; document upload/extraction; segments, tags and QA; persistence; translation-memory and termbase operations; preview/export including RTL/DOCX; and frontend-to-backend access.

The captured automated smoke-runner transcript is **partial, not a full pass**:
- Checks 1–3 passed: health/runtime, CORS/origin protection, and unauthenticated/forged-actor rejection.
- The captured run stopped at the login assertion with HTTP 401, “Invalid email address or password”.
- The operator clarified that a local PowerShell environment variable does not change the frontend or server-side account password, and separately confirmed frontend login and CAT functionality work.
- No captured output establishes checks 4–11 as automated PASS. This report does not claim the runner passed 11/11 and does not request a rerun.

The later manual acceptance is recorded independently from the partial automated transcript.

## 4. Phase 6 gate reconciliation

| Area | Current disposition | Qualification |
|---|---|---|
| Gate 0 infrastructure/readiness | PASS with bounded qualifications | Retain PS-RO-01–05 and G0-01–07 evidence in the historical report, plus later credential/MFA operator confirmations. R2 usage is a dated dashboard snapshot, not a billing-period audit. |
| Deployment health and frontend/backend connectivity | Operator-accepted; prior health/CORS evidence retained | Health returned HTTP 200; canonical Pages origin and untrusted-origin rejection were recorded. |
| Database migrations and persistence | Operator-accepted; migration evidence retained | Dedicated staging Neon DB and Alembic revision 0012 were recorded. Migration/runtime DB-role separation remains mandatory before production. |
| Authentication, RBAC and sessions | Operator-accepted manually | Automated unauthenticated/forged-actor checks 1–3 passed; broader manual acceptance is operator-reported. |
| Synthetic CAT workflow | Operator-accepted manually | Do not represent the incomplete automated runner as a complete automated workflow pass. |
| Dari/Pashto DOCX and RTL | Operator-accepted manually | Existing generated samples and XML checks are supporting evidence; Word desktop visual sign-off is not independently recorded here. |
| Private R2 artifact storage | Configuration/read-only isolation PASS; workflow operator-accepted | Private bucket, disabled public endpoint, staging prefix and signed read-only listing were recorded. R2 usage remains a point-in-time, account-scope-limited snapshot. |
| Performance/security hardening | Partially evidenced | No quantified load benchmark or independent penetration assessment is claimed. |
| Monitoring, audit and operational runbook | Production-readiness item | Monitoring ownership, alert response, backup/recovery objectives and incident procedures must be documented before production approval. |

## 5. Staging-only risk boundary

The following are accepted only as staging qualifications and remain production blockers:

1. **Database privileges:** staging runtime currently uses an elevated Neon role (reported as neondb_owner). Production requires distinct least-privilege migration and runtime roles; runtime DDL, CREATEROLE and BYPASSRLS privileges must be removed as appropriate.
2. **MFA operations:** keyring configuration and fail-closed startup enforcement are recorded. Production still requires operational proof and documented enrollment, recovery-code, step-up, key-rotation and loss procedures.
3. **Password-reset delivery:** staging delivery remains disabled/fail-closed. Production requires an approved delivery provider, verified templates/domain, abuse controls and end-to-end delivery/recovery evidence.
4. **R2 usage:** 2026-11-09 dashboard values are a snapshot only. Monitor account-wide usage before expanded workloads.
5. **Observability and recovery:** production requires documented alerts, audit-review ownership, backup/restore objectives, incident escalation and recovery drills.
6. **Performance assurance:** no production capacity or load claim is made.

## 6. Scope and authorization

- Staging remains Cloudflare Pages + Render + dedicated Neon + private Cloudflare R2 under the tmu-cat-staging/ prefix.
- No production/ANP/TMU customer records, documents, credentials or endpoints were used or modified by this documentation change.
- Phase 13 engineering is authorized but must follow the approved roadmap sequence and remain isolated until production controls and a separate cutover approval are satisfied.
- PR #25 is an architecture proposal only, not implementation or production approval.

## 7. Required next work

1. Retain the earlier report as historical evidence and use this addendum as the current Phase 6 status.
2. Do not reopen completed manual staging tests solely to produce another run.
3. Continue with the next phase in the original roadmap sequence; do not jump directly to production cutover.
4. Before production authorization, complete least-privilege DB role separation, production MFA/password-reset operations, observability/recovery, and measured capacity/security assurance.

**Final disposition:** Phase 6 staging functionality is operator-accepted. Evidence is reconciled with the operator's latest status. Production readiness remains **NOT APPROVED**.
