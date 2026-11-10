# Stage G — Cloud Backup, Recovery & Operational Readiness Runbook

**Status:** Engineering runbook / readiness definition; not evidence of a completed backup or restore drill.  
**Recorded:** 2026-11-10  
**Deployment scope:** Isolated TMU CAT staging architecture only.

## 1. Purpose and current boundary

The original implementation roadmap defines Stage G as hardening, performance, backup/recovery, and full acceptance. The deployed cloud topology is Cloudflare Pages + Render + Neon PostgreSQL + Cloudflare R2. The older `app.storage.backup` utility is a **SQLite + local filesystem** backup tool. It is not a backup solution for the live Neon PostgreSQL database or R2 object bucket and must not be run against the deployed staging service as if it were one.

This runbook establishes the correct recovery boundary and the work required before Stage G can be declared complete. It does not initiate backups, change cloud configuration, create additional buckets, alter credentials, or perform restores.

## 2. Data and recovery boundaries

| Component | Authoritative state | Recovery boundary |
|---|---|---|
| Neon PostgreSQL | CAT relational records, identities, projects, segments, revisions, QA, TM/TB, audit and artifact metadata | Neon history/PITR plus independent logical database exports |
| Cloudflare R2 | Original source documents, generated deliverables and other immutable artifact objects | Independent object copy/export; Neon restore does not restore R2 |
| Render container | Application process and ephemeral cache/quarantine only | Rebuild/redeploy from source and configuration; local container files are not backups |
| Cloudflare Pages | Built frontend assets | Rebuild from the source branch and deployment configuration |

**Consistency rule:** a database backup without the referenced R2 objects is incomplete; an R2 object copy without the database's artifact registry is not a usable application recovery point. Recovery evidence must identify both sides of the same backup checkpoint and verify each restored artifact against its registered SHA-256.

## 3. Neon Free plan constraints

The current staging plan is Neon Free. Current Neon documentation states:

- Instant restore/history window on Free is limited to **6 hours**, capped at **1 GB of change history**.
- Free allows **one manual snapshot**; scheduled backup schedules are not available on Free.
- Instant restore is supported only for root branches. Restoring a branch overwrites its database timeline; it is not a merge. Neon creates a backup branch containing the pre-restore state, but the operation temporarily interrupts connections.
- A Neon database restore does **not** roll back Cloudflare R2 objects.

References:
- Neon history window and plan limits: https://neon.com/docs/postgres/backup-restore/history-window
- Neon instant restore behavior and limitations: https://neon.com/docs/postgres/backup-restore/branch-restore
- Neon plan limits and snapshot scheduling: https://neon.com/docs/introduction/plans

**Required operator action before any restore:** confirm the current Neon plan, project, branch identity, root/child status, history window, and snapshot state in the Console. Do not assume that a branch label such as `production` proves it is a root branch. Do not execute an in-place restore without a separately approved incident/change decision.

**Important limitation:** a six-hour history window is not an adequate standalone disaster-recovery strategy for production business data. Production requires an approved recovery-point objective and independent logical exports or a plan with an appropriate retention window.

## 4. Cloudflare R2 recovery boundary

R2 is the authoritative artifact store for the current staging service. Neon PITR does not include R2. R2 object listing and read-after-write consistency do not constitute a backup.

Cloudflare's S3 compatibility documentation currently marks `PutBucketVersioning` unsupported. Do not assume S3 object versioning is available on R2 or rely on versioning-based rollback. R2 bucket-lock rules are a separate retention control; they can prevent overwrite/deletion for configured prefixes and periods, but they are not an independent backup and can constrain cleanup.

References:
- R2 S3 API compatibility matrix: https://developers.cloudflare.com/r2/api/s3/api/
- R2 bucket locks: https://developers.cloudflare.com/r2/buckets/bucket-locks/
- R2 object consistency: https://developers.cloudflare.com/r2/reference/consistency/

**Required recovery design:**
1. Maintain an object inventory for the exact application prefix `tmu-cat-staging/`, including key, byte size, and expected SHA-256 from the CAT artifact registry.
2. Copy objects to a separate backup destination that is independently administered from the primary R2 bucket/account. Use copy semantics, not destructive mirror/sync semantics, until a retention policy is approved.
3. Preserve object keys or maintain a signed, deterministic key mapping so restored artifact rows resolve to the correct objects.
4. Verify copied bytes against the CAT registry SHA-256 before declaring a checkpoint recoverable.
5. Keep backup credentials separate, least-privileged, and outside the application runtime. Never paste secrets into chat, source control, or command history.
6. Define retention, encryption, access review, deletion protection and restore ownership before enabling any recurring process.

No secondary backup bucket or offsite destination is currently recorded as provisioned. The approved zero-cost interim destination is the operator's Windows computer. This is not offsite protection, and no R2 replication or versioning is active.

## 5. PostgreSQL logical backup and isolated restore procedure

The SQLite utility in `backend/app/storage/backup.py` must not be used for Neon. The Windows operator implementation is prepared in `scripts/backup_cloud_staging.ps1` with instructions in `docs/windows-local-cloud-backup-guide.md`. It uses PostgreSQL-native tooling (`pg_dump` custom format + `pg_restore --list`) and AWS CLI read-only copy/list operations against the R2 S3-compatible endpoint. The script is reviewable but has **not yet been executed**; implementation availability is not backup evidence.

Approved procedure to implement and rehearse in an isolated recovery target:

1. Record a UTC checkpoint identifier and establish a write-consistent backup window. If application writes cannot be paused, record the database snapshot timestamp and R2 inventory boundary, then reconcile any artifact rows/objects created during the window.
2. Create a logical PostgreSQL dump from the dedicated staging database using a masked secret source (never a literal password in command arguments or shell history). Store the archive outside the Render container.
3. Validate the dump archive structure (for example, `pg_restore --list`) and record SHA-256, byte size, database identity, schema revision, and checkpoint timestamp in a manifest.
4. Export/copy the corresponding R2 object prefix to the independent backup destination. Generate and verify a manifest of object keys, sizes and hashes.
5. Restore the database dump only into a **new isolated recovery database/branch**, never over the live staging branch during rehearsal. Restore the matching R2 objects into an isolated recovery bucket/prefix and configure only the recovery instance to use them.
6. Run schema/migration compatibility checks and read-only application-level reconciliation: every artifact row required by the recovery sample must resolve to an object with the registered SHA-256; no production/TMU endpoints may be configured.
7. Record exact commands, tool versions, checkpoint identifiers, hashes, elapsed times, errors and operator sign-off. Destroy temporary recovery resources only after preserving the evidence and confirming the primary staging service was not changed.

This is a required implementation/rehearsal, not a statement that the procedure has already been executed.

## 6. Recovery ordering and incident safety

For an actual incident, the recovery coordinator must:

1. Declare the incident and stop or restrict writes to prevent further divergence.
2. Preserve current database and object-store state before attempting a rollback.
3. Identify the last mutually consistent database + object checkpoint.
4. Restore/copy R2 artifacts to a recovery target and verify their hashes.
5. Restore PostgreSQL to an isolated recovery target and reconcile artifact metadata.
6. Validate application health, authentication, tenant boundaries, representative project/document reads, and verified artifact retrieval in the isolated target.
7. Obtain explicit approval before changing Render environment variables, database endpoints, R2 bucket/prefix settings, or routing. Such changes trigger application startup/migration behavior and must be treated as a controlled deployment.
8. Record the cutover decision, recovery point, data-loss window, and rollback plan.

Never restore Neon and R2 independently to arbitrary timestamps and then assume they represent one consistent application state.

## 7. Stage G gate register

| Gate | Required outcome | Current status |
|---|---|---|
| G-OPS-01: Backup scope | PostgreSQL + R2 + metadata checkpoint defined | **Documented; implementation pending** |
| G-OPS-02: PostgreSQL export | Repeatable Neon logical backup with integrity manifest | **Windows script prepared; execution and evidence pending** |
| G-OPS-03: R2 copy | Local R2 prefix export with key inventory and per-object SHA-256; independent offsite copy remains required | **Windows script prepared; execution pending; not offsite** |
| G-OPS-04: Isolated restore | Restore DB and objects together into isolated recovery target | **Not evidenced; no drill claimed** |
| G-OPS-05: Recovery objectives | Operator-approved RPO/RTO, retention, ownership and escalation | **Not set** |
| G-OPS-06: Monitoring and audit | Defined alerts, ownership, retention and incident review | **Partially documented; production sign-off pending** |
| G-OPS-07: Performance assurance | Representative 1,500+ segment workload, documented latency/resource thresholds and results | **No current staging benchmark claimed** |
| G-OPS-08: Final acceptance | Evidence-based closure of Stage G gates with critical/high defect disposition | **Open** |

The operator's manual staging acceptance recorded in the Phase 6 Revision 9 addendum remains valid and is not being reopened. These Stage G gates concern recovery, operational resilience and performance evidence, not a request to repeat the CAT functional test cycle.

## 8. Production blockers

Before production authorization, the project must have:
- a separately administered, encrypted backup destination for R2 objects;
- repeatable PostgreSQL logical backups with verified manifests;
- a successful isolated restore drill proving database/artifact consistency;
- approved RPO/RTO, retention and restore ownership;
- least-privilege migration/runtime DB roles;
- production MFA and password-reset operational procedures;
- monitoring, alert response, audit review and incident runbooks;
- measured performance/capacity evidence and documented security assessment;
- a separate written production cutover authorization.

**Current decision:** Stage G remains in progress. Phase 6 staging functional acceptance is not revoked. Production readiness remains **NOT APPROVED**.
