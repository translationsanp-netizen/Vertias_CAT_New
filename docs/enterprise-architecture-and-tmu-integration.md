# TMU CAT Studio — Enterprise Architecture, RBAC Matrix & TMU Integration Readiness

## 1. Platform Overview & Isolation Guarantee

**TMU CAT Studio** is a standalone, enterprise-grade Computer-Assisted Translation (CAT) platform engineered from first principles around the 33-section *Real-World Engineering of Professional CAT Tools* specification.

- **Strict Standalone Isolation:** Zero runtime, network, or database coupling to production TMU systems or legacy VeritasCAT repositories (`production_tmu_connected: false`, `legacy_veritascat_untouched: true`).
- **22-Table Relational Schema (`0001` → `0002` → `0003`):** Reversible Alembic migrations running cleanly on both SQLite (local/standalone with WAL + FTS5) and PostgreSQL (`Neon` / `Supabase` / managed Postgres).
- **Content-Addressed Artifact Store:** Every uploaded `.docx`, reconstructed `.docx`, and exported `.xlf` deliverable is hashed with SHA-256, verified on every preview and download via `LocalImmutableArtifactStore.resolve_verified_path`, and optionally mirrored inline (`inline_blob`) for serverless multi-instance safety.

---

## 2. Enterprise Navigation & Route Architecture

| Route | Product Area | Primary Capabilities |
|---|---|---|
| `/dashboard` | **Area A1 — Operational Dashboard** | Authoritative KPIs, Active Documents quick-launch, Active Projects summary, Quick Create Project, Live Audit Stream |
| `/my-work` | **Area A2 — My Work Queue** | Personal task queue (`Assigned to Me`, `Assigned & Open`, `Linguistic Review Queue`), workflow stage filter, overdue badges |
| `/projects` | **Area B1, B2, B5 — Projects Portfolio** | Search, status/archive filter, sort, structured Create Project modal (client, domain, locales, team, deadline, TM/TB bindings), Archive/Restore |
| `/projects/:projectId` | **Area B3, B4, C, J, K — Project Workspace** | Drag-and-drop `.docx` upload, active ready documents (`DEF-002` 1:1 count parity), explicit `version_history`, workflow transitions, assignments, delivery ledger, audit trail, retention settings |
| `/projects/:projectId/documents/:documentId/editor` | **Area D, F, G, H, I — Flagship CAT Editor** | Compact toolbar, dual filter counter (`Showing X of Y`), virtualized dense tabular bilingual grid (`# \| Source \| Target \| Status/QA`), atomic tag chips, full keyboard workflow, 5-tab Right Dock (`Matches`, `Concordance`, `Comments`, `QA & Export`, `History`) |
| `/projects/:projectId/documents/:documentId/preview` | **Area E — Verified Document Preview** | Single-request SHA-256-verified preview (`DEF-001` resolved): Reconstructed Target Flow, Side-by-Side Source/Target Comparison, and OOXML Package Part Inventory |
| `/resources/tm` | **Area F — Translation Memories** | TM vaults, TMX 1.4b import (conflict policy) & export, paginated/searchable TU explorer, manual TU CRUD |
| `/resources/termbases` | **Area G — Terminology & Glossaries** | Concept-oriented glossaries, Preferred/Admitted/Forbidden status enforcement, TBX & CSV import/export, concept CRUD |
| `/qa` | **Area H — Quality Assurance Center** | Organisation-wide deterministic QA dashboard, filter by project/severity/state, audited override, one-click jump to segment |
| `/reports` | **Area L — Resource & Project Reports** | Explainable progress, word completion, team workload & revision counts, resource utilization, explicit methodology definitions |
| `/settings` | **Area M1 — Personal Preferences** | Display name, title, locale preference, CAT editor repetition defaults, password change, shortcut reference |
| `/admin` | **Area K, M2, N, O — Enterprise Admin** | Users & Roles provisioning, isolated System Diagnostics (`DEF-003` resolved), Organisation Audit Log, TMU Integration Contracts |

---

## 3. Enterprise Authentication & Backend RBAC Matrix

### 3.1 Authentication Modes (`backend/app/security/auth.py`)
1. **Authenticated Bearer Sessions (`Authorization: Bearer <token>`):**
   - Passwords hashed with `hashlib.scrypt` (`n=16384, r=8, p=1`) + random 16-byte salt + constant-time `hmac.compare_digest`.
   - Raw session tokens hashed with `HMAC-SHA256` before persistence in `user_sessions`, supporting immediate server-side revocation (`POST /api/v1/auth/logout`) and configurable TTL (`TMU_CAT_SESSION_TTL_HOURS`).
2. **Production Enforcement vs. Isolated Dev Switcher:**
   - When `TMU_CAT_ENVIRONMENT=production` (with `allow_dev_actor_header=False`) or `TMU_CAT_REQUIRE_AUTHENTICATED_SESSION=true`, unauthenticated requests and `X-TMU-Actor-Id` headers are rejected with `401 AUTHORIZATION_DENIED`.
   - Seeded standalone accounts (`TmuCat!2026` in dev): `translator@tmu.local`, `reviewer@tmu.local`, `pm@tmu.local`, `admin@tmu.local`.

### 3.2 Backend-Enforced Role Permissions (`require_roles`)

| Operation | Translator | Reviewer | Project Manager (`pm`) | Administrator (`admin`) |
|---|:---:|:---:|:---:|:---:|
| Translate, save draft, confirm unlocked segments | Allowed | Allowed | Allowed | Allowed |
| Submit document `in_translation` → `in_review` | Allowed | Allowed | Allowed | Allowed |
| Add segment comments / queries | Allowed | Allowed | Allowed | Allowed |
| Return segment for correction (`draft` reopen) | `403` | Allowed | Allowed | Allowed |
| Mark segment `reviewed` / `locked` / `unlock` | `403` | Allowed | Allowed | Allowed |
| Edit a `locked` segment | `403` | Allowed | Allowed | Allowed |
| Transition document to `approved` / `delivered` | `403` | Allowed | Allowed | Allowed |
| Curate / edit / delete TM units & Term concepts | Add only | Allowed | Allowed | Allowed |
| Update project settings, archive / restore, delete TM/TB | `403` | `403` | Allowed | Allowed |
| Permanently delete archived project (name-confirmed) | `403` | `403` | `403` | Allowed |
| Provision users, modify roles, view `/admin/diagnostics` | `403` | `403` | `403` | Allowed |

---

## 4. TMU Integration Readiness Contracts (Area O)

When authorized in a future milestone to connect TMU CAT Studio to the broader TMU platform, integration occurs strictly across four documented boundaries:

1. **Identity & OIDC Federation (`ActorContext`):** Map upstream TMU OIDC/JWT claims (`sub`, `org_id`, `email`, `roles`) directly into `ActorContext` in `backend/app/security/auth.py` without schema changes.
2. **Project & Assignment Lifecycle (`/api/v1/projects`):** Idempotency-keyed REST endpoints (`POST /api/v1/projects`, `POST /api/v1/projects/{id}/documents`, `GET /api/v1/deliveries`) enable upstream TMU workflow engines to dispatch source `.docx` packages and retrieve SHA-256-verified `.docx` / `.xlf` deliverables.
3. **Object Storage Adapter (`ArtifactStore`):** `Artifact.object_key` + `sha256` cleanly decouple relational metadata from byte storage so `LocalImmutableArtifactStore` can be swapped for an S3 / Cloudflare R2 / Supabase Storage adapter behind the same `resolve_verified_path` contract.
4. **Standards-Compliant Linguistic Interchange:** Verified OASIS XLIFF 1.2 (`.xlf`), LISA OSCAR TMX 1.4b (`.tmx`), ISO 30042 TBX (`.tbx`), UTF-8 CSV glossaries, and validated OOXML `.docx`.

---

## 5. Honest Residual Scope & Operational Notes

- **Document Formats:** Native structural round-trip reconstruction in v1 targets Microsoft Word OOXML (`.docx`) plus XLIFF 1.2 / TMX 1.4b / TBX / CSV interchange. Legacy binary `.doc`, `.pptx`, `.xlsx`, `.idml`, and scanned PDF OCR are intentionally out of v1 scope rather than partially faked.
- **Preview Fidelity Tier:** Document Preview implements **Tier 1 Verified Structural & Formatting Preview** (exact reading order, headings, table coordinates, lists, headers/footers, footnotes, comments, inline tags, and side-by-side comparison backed by SHA-256 artifact verification). Exact page-break pagination is computed by Word/LibreOffice when opening the reconstructed `.docx`.
- **Serverless Database Persistence:** On multi-instance serverless platforms (such as Vercel), set `TMU_CAT_DATABASE_URL` (or `POSTGRES_URL`) to managed PostgreSQL so state is shared across instances; `/admin` System Diagnostics automatically warns administrators if ephemeral `/tmp` SQLite is detected.
