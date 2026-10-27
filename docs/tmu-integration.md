# Future TMU Integration Architecture & Contract Specification (Phase 2 — Gated)

> **Governance Gate:** Per explicit engineering constraints, **no live connection, database coupling, credential exchange, or deployment cutover to existing TMU or VeritasCAT infrastructure has been performed.** Integration begins only after standalone CAT acceptance sign-off and explicit authorization.

---

## 1. Integration Principles

1. **Zero Shared Database Tables:** TMU CAT Studio owns its relational schema (`18` CAT domain tables) and immutable OOXML artifact store. TMU Portal communicates exclusively through versioned HTTPS REST APIs and signed webhook events.
2. **Idempotent Job Handoffs:** Every assignment push and deliverable callback carries an `Idempotency-Key` header so network retries never create duplicate projects or duplicate document versions.
3. **Immutable Artifact Integrity:** Every file transferred between TMU Portal and CAT Studio is accompanied by its `sha256` digest; mismatches abort transfer immediately (`ARTIFACT_HASH_MISMATCH`).

---

## 2. Authentication & RBAC Mapping Boundary

Standalone mode resolves `ActorContext` from seeded workspace roles (`admin`, `pm`, `translator`, `reviewer`) via `backend/app/security/auth.py`.

In Phase 2 TMU SSO mode, only `resolve_actor()` in `backend/app/security/auth.py` needs an OIDC/JWT verifier adapter:
- **Inbound Token:** `Authorization: Bearer <TMU_OIDC_JWT>` (verified against TMU JWKS endpoint).
- **Claim Mapping:**
  - `sub` → `users.id` (provisioned JIT on first authenticated request)
  - `org_id` → `organisations.id` (enforces strict tenant isolation across projects, TMs, termbases, and artifacts)
  - `tmu_roles` → mapped to `admin | pm | translator | reviewer`

---

## 3. Proposed Phase 2 Handoff Contracts

### 3.1 Inbound Work-Order Provisioning (`TMU -> CAT Studio`)
`POST /api/v1/integrations/tmu/work-orders` (Phase 2 adapter wrapping `create_project` + `ingest_docx_into_project`):
- Creates/updates a CAT project linked to `external_work_order_id`.
- Attaches mandated domain Translation Memories (`is_writable=True` working TM + read-only reference TMs) and approved TMU Termbases.
- Streams source `.docx` package with expected `sha256` verification.

### 3.2 Outbound Verified Deliverable Callback (`CAT Studio -> TMU`)
Triggered only when:
1. All segments reach `reviewed` (or `confirmed` per workflow policy),
2. Document QA reports `0` open blocking errors (all policy overrides carry reviewer actor ID + audit reason), and
3. Post-export OOXML validation (`validate_reconstructed_docx`) passes all 7 OPC/XML/byte-identity checks.

Payload delivered to TMU callback URL:
- Reconstructed `.docx` artifact stream + `export_sha256`
- Bilingual `.xlf` (XLIFF 1.2) archival audit file
- Structured QA & Override Audit Certificate JSON

---

## 4. Pre-Cutover Authorization Checklist

Before enabling Phase 2 TMU integration:
- [ ] Standalone corpus evaluation signed off by TMU Lead Translators and Reviewers (including English ↔ Dari `fa-AF` and English ↔ Pashto `ps-AF` legal/procurement documents opened in Microsoft Word desktop).
- [ ] PostgreSQL 15+ staging instance and S3-compatible object storage provisioned in isolated VPC.
- [ ] Automated daily backup + restore drill verified on staging infrastructure.
- [ ] Written authorization from TMU Engineering Leadership to configure OIDC JWKS and staging webhook endpoints.
