# Phase 6 — Revision 9 Operator Acceptance & Evidence Reconciliation

**Recorded:** 2026-11-10  
**Supersedes:** The interim hold / Part B unauthorized wording in the Revision 7 report and Revision 8 PR description. Historical observations remain preserved below; they are not the current operational state.

## 1. Current decision

**STAGING FUNCTIONAL ACCEPTANCE: OPERATOR-ACCEPTED, WITH EXPLICIT EVIDENCE QUALIFICATIONS.**

The operator explicitly confirmed on 2026-11-10 that the deployed CAT application and its workflows have been manually tested and work correctly, and instructed that no further verification cycle is wanted. This is an operator acceptance statement, not a generated test report or independent proof of every control.

**Phase 6 is not a production-readiness approval.** It does not authorize production cutover, real client data, production credentials, or live TMU/ANP traffic. Staging remains isolated.

## 2. Superseded security and authorization state

The Revision 7 report said SEC-HOLD-01 was unresolved, G0-06 was blocked, Part B was unauthorized, and Phase 13 was unauthorized. Those statements were accurate when recorded but are superseded by later operator actions and authorizations:

- **SEC-HOLD-01 — staging credential rotation:** operator subsequently confirmed the exposed Neon staging credential was rotated, the Render TMU_CAT_DATABASE_URL was updated, and the service recovered successfully. No credential or secret value is reproduced here.
- **G0-06 — MFA keyring startup enforcement:** operator subsequently confirmed the MFA keyring was configured, active key version v1 selected, and TMU_CAT_MFA_REQUIRE_ENCRYPTION_KEY=true set; Render startup succeeded. This establishes configuration/startup enforcement only. It does not claim end-to-end authenticator enrollment, recovery-code, or step-up flows were separately evidenced by an automated run.
- **Part B:** operator explicitly authorized synthetic staging write testing. The earlier “strictly unauthorized” instruction is no longer current.
- **Phase 13:** operator explicitly authorized Phase 13 engineering on 2026-11-10. This is permission to design and implement the integration work in sequence, not permission for production cutover.

## 3. Manual acceptance versus automated evidence

The operator's manual acceptance covers the deployed application's functional workflows. The known workflow surface includes authentication/session handling and role access; project and CAT resource workflows; document upload and extraction; segment/tag and QA handling; persistence; translation-memory and termbase operations; preview and export, including RTL/DOCX behavior; and frontend-to-backend access.

The available automated smoke-runner transcript is **partial, not a full pass**:
- Checks 1–3 were recorded as passing (health/runtime, CORS/origin protection, unauthenticated/forged-actor rejection).
- The captured run stopped at the login assertion with HTTP 401 “Invalid email address or password”.
- The user subsequently clarified that the local PowerShell environment variable did not change the frontend or server-side account password, and separately confirmed that frontend login and the CAT application work.
- No captured output establishes checks 4–11 as automated PASS. This addendum does not claim otherwise and does not request rerunning the runner.

The operator's later manual acceptance is recorded independently from the partial automated transcript. Do not label the runner 11/11.

## 4. Phase 6 gate reconciliation

| Area | Current recorded disposition | Evidence qualification |
|---|---|---|
| Gate 0 infrastructure/readiness | PASS with bounded qualifications | Retain PS-RO-01–05 and G0-01–07 evidence from the underlying report, plus later credential/MFA operator confirmations. R2 usage is a dated dashboard snapshot, not a billing-period audit. |
| Deployment health and frontend/backend connectivity | Operator-accepted; earlier health/CORS evidence retained | Health returned 200; canonical Pages origin and untrusted-origin rejection were recorded. |
| Database migrations and persistence | Operator-accepted; migration evidence retained | Dedicated staging Neon DB and Alembic revision 0012 were recorded. Runtime/migration DB-role separation remains mandatory before production. |
| Authentication, RBAC and session security | Operator-accepted manually | Automated unauthenticated/forged-actor checks 1–3 passed in the captured run; broader manual acceptance is operator-reported. |
| Synthetic CAT workflow | Operator-accepted manually | Do not represent the incomplete automated runner as a complete synthetic workflow pass. |
| Dari/Pashto DOCX and RTL | Operator-accepted manually | Existing generated samples and earlier XML-level checks remain supporting evidence; Word desktop visual sign-off is not independently recorded in this report. |
| Private R2 artifact storage | Configuration/read-only isolation evidence PASS; workflow operator-accepted | Private bucket, disabled public endpoint, staging prefix and signed read-only listing were recorded. R2 dashboard figures remain a point-in-time, account-scope-limited snapshot. |
| Performance/security hardening | Partially evidenced; no formal load/penetration benchmark claimed | Security controls and operator functional acceptance are recorded, but no quantified load test or independent penetration assessment is asserted. |
| Monitoring, audit and operational runbook | Documentation/operational closure item | Ensure monitoring ownership, alert response, backup/recovery objectives and incident procedures are documented before production approval. |

## 5. Explicit staging-only risk boundary

The following qualifications remain open for production readiness and must not be silently treated as passed:

1. **Database privileges:** the staging runtime currently uses an elevated Neon role (reported as neondb_owner). This is accepted only as an isolated staging exception. Production requires distinct least-privilege migration and runtime roles, with runtime DDL/CREATEROLE/BYPASSRLS privileges removed as appropriate.
2. **MFA operations:** keyring configuration and fail-closed startup enforcement are recorded. Production still requires operational proof and documented recovery/rotation procedures for authenticator enrollment, recovery codes, step-up, key rotation and loss scenarios.
3. **Password-reset delivery:** staging delivery remains disabled/fail-closed. Production requires an approved delivery provider, verified templates/domain, abuse controls and end-to-end delivery/recovery evidence.
4. **R2 usage:** the 2026-11-09 dashboard values are a snapshot only. Monitor account-wide usage and budget before any expanded workload.
5. **Observability and recovery:** production requires documented alerts, audit review ownership, backup/restore objectives, incident escalation and recovery drills.
6. **Performance assurance:** no formal production capacity or load claim is made.

## 6. Scope and authorization

- Staging remains Cloudflare Pages + Render + dedicated Neon + private Cloudflare R2 under the tmu-cat-staging/ prefix.
- No production/ANP/TMU customer records, documents, credentials or endpoints were used or modified by this evidence reconciliation.
- Phase 13 engineering is authorized, but must follow the approved roadmap sequence and remain isolated until production controls and a separate cutover approval are satisfied.
- PR #25 is an architecture proposal only; it is not implementation or production approval.

## 7. Required next work

1. Accept this addendum as the current Phase 6 operator-acceptance record and retain Revision 7 as historical evidence.
2. Keep the remaining production controls in the production-readiness register; do not reopen completed manual staging tests merely to produce another run.
3. Continue with the next phase in the original roadmap sequence. Do not jump directly into production cutover or assume Phase 13 implementation replaces intervening phases.
4. Before production authorization, complete least-privilege DB role separation, production MFA/password-reset operations, observability/recovery, and measured capacity/security assurance.

**Final disposition:** Phase 6 staging functionality is operator-accepted. Documentary evidence is reconciled with the operator's latest status. Production readiness remains **NOT APPROVED**.
