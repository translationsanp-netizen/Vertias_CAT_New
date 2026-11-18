# Release 2 — Increment 3: Professional Delivery Management, Client Handover & Document Lifecycle

**Grounded Engineering Reference:** `docs/reference/VeritasCAT_CAT_Engineering_Research_Report.md` (§§18–20 Revision Lineage & Content Watermarks, §§24–27 Export Verification, Delivery Packaging, Client Handover & Lifecycle Governance).

---

## 1. Architectural Invariants

1. **Controlled Delivery Packages & Immutable History (`delivery_packages`, `delivery_package_items`, `delivery_lifecycle_events`):**
   - Implemented via forward-only Alembic migration `0007_delivery_packages_handover_and_lifecycle` (with clean rollback verified by `./scripts/verify_migrations.sh`).
   - Supports single-document and bulk multi-document packaging of formally approved project documents into deterministic ZIP archives stored through the existing `ArtifactStore` (Cloudflare R2 + Neon inline fallback / local immutable store) with zero new storage providers.
   - Enforces controlled state transitions across `prepared`, `ready`, `delivered`, `acknowledged`, and `revised`, recording `delivery_ref` (`DLV-YYYY-NNNN`), responsible PM/Admin user, client recipient metadata, client handover notes, internal confidential notes, SHA-256 checksums, and append-only `DeliveryLifecycleEvent` + `AuditEvent` audit trails.

2. **Exact Revision Watermarking & Approval Enforcement (`backend/app/domain/lifecycle.py`):**
   - Formal reviewer approval (`DocumentReviewDecision(decision='approved')`) computes and persists a deterministic SHA-256 content watermark (`compute_document_content_sha256`) across all ordered `(segment_id, ordinal, current_revision_no, status, target_tagged)` tuples on both `document_review_decisions` and `source_file_versions`.
   - Delivery packaging (`_verify_document_ready_for_delivery_packaging`) strictly rejects unapproved, superseded, blocking-QA, pending-tracked-change, or post-approval-modified documents (`422 DELIVERY_DOCUMENT_NOT_APPROVED` / `DELIVERY_REVISION_MISMATCH`), preserving Increment 2 Separation of Duties (`403`) intact.
   - Once delivered or acknowledged, segments are immutable against direct edits (`409 DELIVERY_IMMUTABILITY_VIOLATION`) unless reopened through an audited revision cycle (`POST /api/v1/documents/{id}/reopen-revision`), re-reviewed, and re-approved; delivering the superseding package `rN+1` atomically transitions the superseded package to `revised` (`superseded_by_package_id`).

3. **Verified Streaming Package Generation & Artifact Integrity (`backend/app/services/delivery_service.py`):**
   - Generates structured `delivery_manifest.json` and `DELIVERY_SUMMARY.txt` alongside verified `.docx` deliverables (`deliverables/*`), optional XLIFF 1.2 bilingual files (`interchange/*.xlf`), and supporting attachments (`supporting/*`).
   - Verifies SHA-256 digests and archive structure on assembly and download (`verify_and_open_stream`), streaming 64 KiB chunks (`StreamingResponse`) rather than buffering large archives solely in memory, and surfacing missing or tampered artifacts explicitly (`500 ARTIFACT_MISSING` / `ARTIFACT_HASH_MISMATCH`).

4. **Dedicated Client Handover Portal & Zero-Leakage Boundary (`backend/app/security/auth.py`):**
   - Extends existing bearer-session RBAC with `role = 'client'` (`client@tmu.local` seeded in demo/staging bootstrap) and `project_client_memberships` without introducing a separate auth stack.
   - `enforce_client_portal_boundary` restricts `client` sessions at the request chokepoint solely to `/api/v1/auth/*`, `/api/v1/notifications*`, `/api/v1/handover/*`, and authorized artifact/package downloads, blocking all internal CAT routes (`403 AUTHORIZATION_DENIED`) and stripping internal PM notes, reviewer comments, tracked changes, and QA telemetry from client responses.

5. **Batched Delivery Operations Reporting (`GET /api/v1/reports/deliveries`):**
   - Provides KPI summaries, turnaround metrics (approval-to-delivery and delivery-to-acknowledgement hours), project handover progress, filterable delivery history, and document audit trails using batched SQL queries while preserving all Release 1 query-count budgets.

---

## 2. REST API Surface Added

| Method & Path | Purpose |
|---|---|
| `GET /api/v1/delivery-packages` | Filterable internal delivery package ledger (`client`, `project`, `locale`, `status`, `date`, `search`) |
| `POST /api/v1/projects/{project_id}/delivery-packages` | Assemble single or bulk verified delivery package + manifest + `.zip` |
| `GET / PATCH /api/v1/delivery-packages/{package_id}` | Inspect or update delivery recipient/notes metadata (`prepared`/`ready`) |
| `POST /api/v1/delivery-packages/{package_id}/supporting-files` | Attach supporting reference files and rebuild verified `.zip` + manifest |
| `POST /api/v1/delivery-packages/{package_id}/transition` | Controlled transition (`ready`, `delivered`) + atomic superseding of prior deliveries |
| `POST /api/v1/delivery-packages/{package_id}/acknowledge` | Internal PM/Admin recording of client receipt/acceptance |
| `GET /api/v1/delivery-packages/{package_id}/{manifest,download}` | Authorized manifest retrieval and 64 KiB chunk-streamed `.zip` download |
| `GET / PUT /api/v1/projects/{project_id}/client-access` | Manage project-level client portal memberships & acknowledgement permissions |
| `GET /api/v1/handover/deliveries` / `GET .../{package_id}` | Strictly sanitized Client Handover Workspace list and package detail |
| `POST /api/v1/handover/deliveries/{package_id}/acknowledge` | Client-portal delivery receipt & acceptance sign-off |
| `GET /api/v1/documents/{document_id}/lifecycle` | Coherent 7-stage lifecycle status, revision watermarks, and audit trail |
| `POST /api/v1/documents/{document_id}/reopen-revision` | Controlled post-delivery revision reopening (`in_translation`) |
| `GET /api/v1/reports/deliveries` | Batched delivery operations, handover progress, and turnaround reporting |
| `GET /api/v1/handover/deliveries/{package_id}/evidence` | **Phase 14.** Read-only, sanitized verification evidence for one authorized delivery package |

---

## 3. Delivery manifest schema

The manifest is written twice — `delivery_manifest.json` inside the archive and the same document
served by `GET /api/v1/delivery-packages/{package_id}/manifest` — and persisted on
`delivery_packages.manifest_json`. It is immutable once the package leaves `prepared`/`ready`.

### 3.1 Version 1.0 (historical)

Members: `schema_version` (`"1.0"`), `delivery_ref`, `revision_number`, `supersedes_delivery_ref`,
`package_timestamp`, `organisation_name`, `project{id,name,client_name,domain,source_locale,target_locale}`,
`prepared_by{display_name}`, `recipient{name,email,organisation}`, `delivery_notes`,
`summary{document_count,deliverable_files_count,supporting_files_count,total_words}`,
`documents[]`, `supporting_files[]`.

Manifests stored by packages created before Phase 14 keep `schema_version: "1.0"` and are served
verbatim; they are never re-versioned on read.

### 3.2 Version 1.1 (current)

Adds two members and changes nothing else:

* `documents[].validation_evidence` — sanitized evidence for that deliverable, derived from the
  linked `export_deliveries.validation_json` row: `evidence_schema_version`, `status`
  (`passed`/`failed`/`warning`/`skipped`/`unavailable`), `available`, `reason_code`, `reason`,
  `counts{total,passed,failed,warning,skipped,unavailable}`, `categories[]`, `checks[]` (each with
  `id`, `category`, `label`, `status`, `summary`, optional `recorded_in`, optional `observations`),
  `characteristics` (sanitized export properties) and `provenance{source,recorded_at,export_format}`.
* `evidence_summary` — `schema_version`, `overall_status`, `documents_total`,
  `documents_with_evidence`, `documents_without_evidence`, aggregated `counts`, package-level
  `checks[]` (the archive re-verification) and `notes[]`.

`DELIVERY_SUMMARY.txt` gains a matching "Verification Evidence" section.

**Truth rules (normative):** a check that the export pipeline did not record is `unavailable` and
carries no `recorded_in`; a check that cannot apply to the format is `skipped` with a reason; neither
is ever counted as `passed`, and neither can lift a document or package to `passed`. No source or
target text, internal part path, identifier or raw report member is ever included.

**Quality evidence is a special case.** The `quality_gate` check is derived from the QA counters on
the export row plus the `qa_gate` record the exporter writes when it computes them. A zero counter
alone is *not* a pass — it is equally consistent with "evaluated, nothing found" and "never
evaluated" — so the check passes only when that record validates and covered at least one segment.
Recorded positive counts still report `warning` (advisory findings) or `failed` (blocking findings)
on their own.

Full specification, examples, provenance rules and the field-semantics table:
[`docs/phase14-delivery-evidence-and-handover.md`](phase14-delivery-evidence-and-handover.md).
