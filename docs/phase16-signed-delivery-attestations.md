# Phase 16 — Cryptographically Signed Delivery Evidence & Independent Client Verification

**Status:** **merged into `main` on 2026-11-19** (PR #56, squash merge commit
`7085a7607f8158915cb01a5a1ca9dba6889ad589`); **not deployed to staging or production**. The branch
named below (`arena/92401d76-vertias-cat-new`) is the implementation branch this report was written
on and is retained for provenance only.
**Migration:** `0029_delivery_attestation` (one artifact kind + one nullable FK).
**Dependencies:** none added — Ed25519 comes from the already-pinned `cryptography` package.
**Contract changes:** the handover evidence response gains one additive top-level member
(`attestation`); two read-only handover endpoints are added. Manifest schema (`1.1`), evidence
schema (`1.1`) and the Phase 14 projection are untouched.

This document is the Phase 16 engineering report: what was audited, the architecture and threat
model, the exact schema and canonicalization contract, key provisioning and rotation, the verifier
and its trust model, the API contract, the frontend states, the database change, backward
compatibility, executed test results (with the commands), and the remaining limitations.

## 0. Post-review corrections (this revision)

A security review of the first revision found three defects. All three are fixed in this revision,
with adversarial regression tests; §6.4–§6.7 describe the resulting contract and §13.2 / §13.7 record
the evidence, including runs of the pre-correction verifier against the same packages.

| # | Finding | Fix |
| --- | --- | --- |
| 1 | A detached attestation made a ZIP **without** `delivery_attestation.json` report as a verified package. | The archive's own attestation member is now mandatory: its absence returns `attestation_member_missing` (exit 6) naming the member and stating that a detached copy cannot substitute. Signature-only mode still exists but is reported as `package_verified: false`, `signature_only: true`, and is never described as package verification. |
| 2 | Embedded vs detached comparison covered only `signed_bytes`, so an edited embedded `signature`, `public_key_b64` or an added envelope field still verified. | Complete-document comparison in canonical form — every serialized field, including additions and removals — with `differing_fields` in the failure details. Adversarial tests cover signature, key id, public key, algorithm, encoding, schema version, payload, an extra field and a removed field. |
| 3 | The CLI read the whole ZIP with `Path.read_bytes()` before any limit applied, and verification inflated the archive twice (`testzip()` plus one pass per member). | Path/file-like input (never whole-file bytes), 1 MiB chunked hashing, limits enforced on bytes actually produced, and one decompression **per signed member** whose CRC check replaces `testzip()`; the embedded attestation is read once with a detached file and twice in bootstrap mode (§6.6). Verified end-to-end: a 133.8 MiB package verifies with a 29.0 MiB peak RSS (the pre-correction tool needed 162.8 MiB). |

Nothing else changed: no new dependency, no migration change (head stays
`0029_delivery_attestation`), no API or frontend contract change, and no existing test was weakened.
The two expectations that did change are named in §13.7.

---

## 1. Why this phase exists

Phase 14 gave clients read-only *verification evidence*: what the export pipeline checked, drawn
from `export_deliveries.validation_json`. Phase 15 made the Office exporters record the checks they
already performed. Both phases are, deliberately, **self-reported** evidence: they describe what the
issuing platform says it did.

That leaves three gaps a client cannot close with a checksum file:

1. **Authenticity.** A JSON evidence bundle living inside the same ZIP it describes can be rewritten
   by anyone who can rewrite the ZIP. A checksum shipped alongside the archive proves internal
   consistency, not authorship — whoever changed the file can recompute the checksum.
2. **Portability.** Independent verification must not require our database, our API session, our
   tenant, or our workspace. Evidence that can only be checked by asking the issuer is not
   independent evidence.
3. **Post-hoc modification.** A client who archives a delivery for two years needs to prove, later,
   that the bytes on their disk are the bytes we issued.

Phase 16 closes those gaps with a real asymmetric signature: every eligible delivery carries an
Ed25519 attestation over the manifest fingerprint and a complete inventory of expected archive
members, plus a standalone verifier the recipient runs on their own machine with a public key they
pinned themselves.

**What this is not.** It is not a notarization service, not a timestamp authority, and not a
statement about translation quality. It says one thing precisely: *this authority signed this
inventory at this time*. The inventory is what the verifier then checks the archive against.

## 2. Audit of the existing system (before implementation)

| Question | Answer found in `main` @ `14fc005` |
| --- | --- |
| Where is a package assembled? | `backend/app/services/delivery_service.py::_assemble_streaming_delivery_zip_and_manifest` writes `delivery_manifest.json` and `DELIVERY_SUMMARY.txt` into a `zipfile.ZipFile`, then promotes the bytes to an immutable artifact. |
| What identifies a delivery? | `DeliveryPackage.delivery_ref` (`DLV-YYYY-NNNN`), `revision_number`, `id`; items reference `ExportDelivery` rows. |
| How is integrity already established? | `ArtifactStore.promote_staged_blob` stores content-addressed, `chmod 0444` objects; `read_verified_bytes` re-hashes on every read. Package items carry per-deliverable SHA-256. |
| Where do clients see evidence? | `GET /api/v1/handover/deliveries/{id}/evidence` (Phase 14) — sanitized projection; `DeliveryEvidencePanel` in the frontend. |
| Authorization model? | `require_roles({"client","admin","pm"})` + package status gate + `is_client_authorized_for_package` (org match, org-manager bypass, recipient match or `ProjectClientMembership`). |
| Available crypto? | `cryptography>=42,<47` already a hard dependency (Ed25519 supported). |
| Persistence options? | `artifacts` table with a `ck_artifacts_kind` CHECK and immutable content-addressed storage. |

The audit produced the five placement decisions this implementation follows:

1. **Generated** inside package assembly, immediately after the manifest and summary bytes exist and
   before the ZIP is written (the attestation is a member of the ZIP it describes).
2. **Persisted** as a new artifact kind, `delivery_attestation`, linked by
   `delivery_packages.attestation_artifact_id`. Reusing `delivery_package` (the ZIP), `delivery_manifest`
   (the signed-against bytes), or `delivery_support` (customer attachments that are themselves
   signed members) would each misrepresent the row.
3. **Exposed** through the existing handover surface — an additive member on the evidence response
   plus two read-only downloads. No parallel portal, no second authorization path.
4. **Public-key distribution** through the same authenticated surface *and* documented out-of-band
   pinning, because a key served by the issuer is a convenience, never a root of trust.
5. **Verification** is DB-free: `scripts/verify_delivery_attestation.py` imports only the standard
   library, `cryptography`, and one dependency-light domain module.

## 3. Architecture

```
assembly (delivery_service)
  ├─ build deliverables + manifest bytes + summary bytes
  ├─ build_member_inventory(...)          → manifest, summary, each deliverable/supporting file
  ├─ build_attestation_payload(...)       → canonical, integer-only, path-sorted inventory
  ├─ build_attestation_document(seed)     → Ed25519 sign over canonical JSON bytes
  ├─ zf.writestr("delivery_attestation.json", …)
  ├─ self_verify_assembled_package(...)   → re-read the finished ZIP, verify it like a client would
  └─ persist_attestation(...)             → immutable artifact + FK on the package

client handover (read-only)
  ├─ GET /evidence                        → … + "attestation" state block (sanitized)
  ├─ GET /attestation                     → detached JSON, byte-identical to the embedded copy
  └─ GET /attestation/public-key          → public halves only + registry + trust notice

recipient machine (no DB, no API, no session)
  └─ scripts/verify_delivery_attestation.py <zip> --attestation <json> --trusted-key <pinned>
```

### 3.1 One implementation, two sides

`backend/app/domain/delivery_attestation.py` is imported by both the signer
(`delivery_attestation_service`) and the verifier script. It imports the standard library and
`cryptography` only — no settings, no ORM, no FastAPI. There is therefore no second opinion about
what "verified" means: the server-side status a client sees in the UI is computed by running the
same code that the client runs offline.

### 3.2 Self-verification at assembly

Before the package is reported as created, the assembled ZIP is re-opened from bytes and verified
against its own attestation and the in-memory keyring (`self_verify_assembled_package`). A signing
or assembly defect therefore fails the release, rather than shipping a package whose evidence does
not verify. This is also what makes the two surfaces (embedded and detached) provably identical.

## 4. Threat model

| # | Threat | Mitigation | Residual risk |
| --- | --- | --- | --- |
| T1 | Attacker edits a deliverable inside the ZIP | Every member's SHA-256 and size are signed; the verifier hashes the delivered bytes | None for detection |
| T2 | Attacker edits the manifest | Manifest digest is bound twice (own member entry + `manifest.sha256`) | None for detection |
| T3 | Attacker removes a file | Verifier reports `missing_member` (exit 6) | None |
| T4 | Attacker adds a file | Verifier reports `unexpected_member` (exit 7) unless it is the attestation member itself | None |
| T5 | Attacker re-signs with their own key | The `key_id` is not in the client's pinned registry (`untrusted_key`, exit 3) or the embedded key disagrees with the pinned one (`key_mismatch`, exit 2) | Only if the client pins the attacker's key |
| T6 | Attacker swaps a valid attestation from another delivery | Inventory and `delivery_ref`/revision/package id no longer match this archive | None |
| T7 | Attacker edits the readable payload but leaves the signature | Payload no longer equals `signed_payload_b64` → `payload_tampered` (exit 2) | None |
| T8 | Attacker edits payload *and* re-encodes signed bytes | Signature no longer verifies → `signature_invalid` (exit 2) | None |
| T9 | ZIP bomb / hostile archive | Member count, per-member size, total uncompressed size limits; duplicate names, symlinks, encrypted entries, directory entries and unsafe paths all rejected before hashing | Resource limits are configurable via CLI flags |
| T10 | Downgrade: serve a package as "unsigned" after the fact | Attestation is an immutable 0444 artifact; status is derived by re-verifying the stored bytes, not from a flag | An operator with database **and** object-store access can delete evidence (see §12) |
| T11 | Private key disclosure | Seeds live only in environment configuration; never written to the DB, ZIP, API, logs or fixtures; config rejects placeholder/low-entropy/reused secrets; the artifact store only ever sees the *public* document | Host/env compromise (see §12) |
| T12 | Misleading UI: green because a file exists | The frontend's green state requires `signature_status == "verified"`, which the backend derives by verifying the stored bytes against its own trusted key | None by construction |
| T13 | Silent downgrade under a policy that promised signatures | `policy=required` refuses startup without a key and fails the release if signing cannot happen (`DELIVERY_SIGNING_FAILED`) | None |

Explicitly **out of scope**: proving *when* the signature was made to a third party (no RFC 3161
timestamp authority), protecting against an attacker who already controls the issuing host's
environment, and revocation (see §12).

## 5. Cryptographic design

* **Algorithm:** Ed25519 only, via the existing `cryptography` dependency. No second crypto library,
  no RSA, no HMAC fallback, no `hashlib`-based "signature".
* **Keys:** 32-byte seeds from a CSPRNG (`secrets.token_bytes(32)` in tests;
  `openssl rand -base64 32` operationally). Public keys are raw 32-byte Ed25519 values.
* **Signature scope:** the exact UTF-8 bytes of the canonical payload, carried in the document as
  `signed_payload_b64`. The envelope repeats the schema version, algorithm and `key_id` so a consumer
  can reject an unsupported document before touching the signature; the verifier additionally
  requires the envelope copies to agree with the signed copies (disagreement is tampering, not a
  formatting quirk).
* **Encodings:** standard Base64 (not URL-safe) for signature and key material; lowercase hex for
  SHA-256; UTC ISO-8601 with `Z` and no microseconds for timestamps.
* **Non-circularity:** the attestation is a member of the ZIP it describes, so the ZIP's own digest is
  never signed. What is signed is the manifest digest plus the complete expected member inventory,
  excluding the attestation file itself.
* **Uniqueness:** no key, nonce or timestamp is reused *within* a document; each package gets its own
  attestation and its own `attested_at`.

### 5.1 Algorithm and schema identifiers

| Constant | Value | Meaning |
| --- | --- | --- |
| `ATTESTATION_SCHEMA_VERSION` | `"1.0"` | Document contract version. Bump only for an incompatible change. |
| `ATTESTATION_ALGORITHM` | `"Ed25519"` | Only accepted signature algorithm. |
| `ATTESTATION_BINARY_ENCODING` | `"base64"` | Only accepted `signature_encoding`. |
| `ATTESTATION_ARCHIVE_PATH` | `"delivery_attestation.json"` | Stable archive path of the embedded copy. |
| `MANIFEST_ARCHIVE_PATH` | `"delivery_manifest.json"` | Signed manifest member. |
| `SUMMARY_ARCHIVE_PATH` | `"DELIVERY_SUMMARY.txt"` | Signed human-readable summary member. |

## 6. Attestation document and canonicalization

### 6.1 Envelope

```json
{
  "attestation_schema_version": "1.0",
  "algorithm": "Ed25519",
  "signature_encoding": "base64",
  "key_id": "delivery-authority-2026",
  "public_key_b64": "…32 raw bytes, base64…",
  "signed_payload_b64": "…the exact bytes the signature covers…",
  "signature": "…64-byte Ed25519 signature, base64…",
  "payload": { "…": "mirror of the signed payload for human reading…" }
}
```

`public_key_b64` is a **convenience**, never a trust anchor. The verifier requires an independently
supplied key and rejects a document whose embedded key disagrees with it.

### 6.2 Signed payload

```json
{
  "attestation_schema_version": "1.0",
  "algorithm": "Ed25519",
  "attested_at": "2026-02-03T04:05:06Z",
  "issuer": "TMU VeritasCAT Delivery Authority",
  "key_id": "delivery-authority-2026",
  "delivery": {
    "delivery_ref": "DLV-2026-0007",
    "revision_number": 1,
    "package_id": "6f2c1f9e-…-000000000001",
    "supersedes_delivery_ref": null,
    "source_locale": "en-US",
    "target_locale": "fa-AF",
    "document_count": 1
  },
  "manifest": {
    "archive_path": "delivery_manifest.json",
    "schema_version": "1.1",
    "sha256": "…64 hex…"
  },
  "package": {
    "attestation_path": "delivery_attestation.json",
    "member_count": 4,
    "total_size_bytes": 66067,
    "members": [
      {"path": "DELIVERY_SUMMARY.txt", "sha256": "…", "size_bytes": 812, "role": "summary"},
      {"path": "deliverables/charter_fa-AF.docx", "sha256": "…", "size_bytes": 64000, "role": "deliverable"},
      {"path": "delivery_manifest.json", "sha256": "…", "size_bytes": 1255, "role": "manifest"}
    ]
  }
}
```

Members are sorted by path and roles are restricted to `manifest | summary | deliverable |
supporting`.

Deliberately absent: internal notes, reviewer comments, recipient contact details, source or target
text, file system paths, credentials, key material, and any review discussion. The attestation leaks
nothing beyond what the client already receives.

### 6.3 Canonicalization (precise enough to reimplement)

`signed_payload_b64` is `canonical_json_bytes(payload)`:

1. UTF-8 encoding.
2. JSON object keys sorted by Unicode code point, ascending; no `sort_keys` locale dependence.
3. No insignificant whitespace: separators are `,` and `:` (compact).
4. **Integers only.** Floats are rejected outright (no `1.0` vs `1` ambiguity, no exponent forms), as
   are non-JSON scalars (sets, tuples, datetimes) and strings containing lone surrogates.
5. Strings are emitted with `ensure_ascii=False`, so non-ASCII text appears as UTF-8 bytes; JSON
   escapes are limited to what `json.dumps` produces for control characters and `"`/`\`.
6. `null` is a legal value (`supersedes_delivery_ref`), never omitted.

A verifier in another language does **not** have to reproduce this algorithm to check authenticity:
it can verify the Ed25519 signature directly over the received `signed_payload_b64`. Reimplementing
the canonical form is only needed to cross-check that the readable `payload` object is the same
document (which the shipped verifier does, and which reports `payload_tampered` on disagreement).

### 6.4 Verification order (part of the contract)

1. Structure, schema version, algorithm, encoding, envelope/payload agreement →
   `unsupported_attestation` / `payload_tampered`.
2. Trusted key identity → `untrusted_key`.
3. Embedded-vs-trusted key agreement → `key_mismatch`.
4. Signature over the exact signed bytes → `signature_invalid`.
5. Archive safety, from the central directory only (no decompression yet): open, member count,
   declared per-member and total size limits, directory/symlink/encrypted entries, unsafe paths,
   duplicate names → `malformed_package`.
6. **The archive's own attestation member is required** → `attestation_member_missing` (exit 6).
   A detached attestation never substitutes for it (see §6.6).
7. Missing members → `missing_member`; unexpected members → `unexpected_member`.
8. Per-member size, SHA-256 and CRC-32, computed from the bytes actually delivered in one bounded
   streaming pass → `member_mismatch`; manifest role → `manifest_mismatch`.
9. The embedded attestation must be **identical to the verified one as a whole document**, compared
   in canonical form — signature, key id, embedded public key, algorithm, encoding, schema version,
   the readable payload, and any added or missing field → `payload_tampered` with
   `differing_fields` (see §6.7).

A package is never reported as verified on the strength of the signature alone: the signature proves
the *inventory* is authentic, and the inventory is what must match the delivered bytes.

### 6.5 Archive safety limits

| Limit | Default | Constant |
| --- | --- | --- |
| Members per archive | 512 | `DEFAULT_MAX_MEMBERS` |
| Bytes per member (declared) | 512 MiB | `DEFAULT_MAX_MEMBER_BYTES` |
| Total declared bytes | 2 GiB | `DEFAULT_MAX_TOTAL_BYTES` |

All three are overridable on the CLI (`--max-members`, `--max-member-bytes`, `--max-total-bytes`) so a
legitimately larger delivery can still be verified, deliberately and visibly.

Declared sizes are treated as untrusted hints. While a member is read, the counter that advances is
the number of bytes **actually produced**, and crossing a limit aborts the read mid-stream
(`BoundedReadError` → `malformed_package`) instead of trusting the directory entry that a hostile
archive controls.

### 6.6 Memory-bounded verification (bounded streaming, one decompression per signed member)

Verification is designed to run on a recipient's laptop against multi-gigabyte deliveries:

| Property | Implementation |
| --- | --- |
| No whole-archive read | The verifier accepts a filesystem path (`str`/`Path`) or a seekable binary stream and hands it straight to `zipfile`; only a caller that already holds bytes (the assembly self-check) passes `bytes`. `scripts/verify_delivery_attestation.py` always passes `args.package` — the *path*. |
| Bounded chunking | Members are hashed in `READ_CHUNK_BYTES` = 1 MiB reads; SHA-256 and CRC-32 are updated from the same buffer. Peak extra memory is one chunk regardless of package size. |
| Limits enforced during reads | `_stream_member_digest` counts produced bytes against `max_member_bytes` and the running total against `max_total_bytes`; exceeding either raises mid-read. |
| One decompression **per signed member** | `ZipFile.testzip()` (which inflates the whole archive, then each member again) is gone. The CRC-32 stored in the archive is compared with the CRC computed during hashing, so corruption is still caught during the verification pass that computes the digest. The domain-verification regression test asserts `testzip` is never called and that its pass opens each member exactly once; the CLI's bootstrap mode adds one separate, bounded read of the embedded attestation (table below). |
| Bounded attestation read | The embedded `delivery_attestation.json` is read through `_read_member_bytes_bounded` capped at `MAX_ATTESTATION_MEMBER_BYTES` = 8 MiB, so a "small" embedded member cannot be inflated into memory. The CLI applies the same 8 MiB cap (`_read_small_file`) to the detached attestation and trusted-key files. |

#### What "single pass" means here — and what it does not

The claim is **one decompression per signed member**, not one open of the archive. The domain
verification pass opens each member exactly once. The CLI can open the ZIP twice, because the embedded
attestation has to be *located* before it can be *compared*; its own member is read once with a detached
attestation and twice in bootstrap mode. Measured profile of the shipped CLI (counting `ZipFile.__init__`,
`ZipFile.open` and `ZipFile.read` on a four-member package):

| CLI invocation | ZIP opens | Signed-member reads | `delivery_attestation.json` reads | `ZipFile.read()` calls |
| --- | --- | --- | --- | --- |
| `pkg.zip --attestation attestation.json` (recommended) | 1 | 4, one each | 1 | 0 |
| `pkg.zip` (bootstrap from the embedded copy) | 2 | 4, one each | **2** | 0 |

In both modes no signed member is decompressed twice and no member is read with an unbounded
`ZipFile.read()`. The bootstrap mode's second read is deliberate: the first read obtains the document
whose signature is checked (nothing can be verified before it exists), and the second is the
independent read of the archive's own copy that the whole-document comparison of §6.7 requires —
comparing a buffer with itself would defeat that check. It is bounded (8 MiB cap, 1 MiB chunks) and
covers one small member.

Both counts are pinned by regression tests
(`test_cli_with_a_detached_attestation_reads_each_member_exactly_once`,
`test_cli_bootstrap_reads_only_the_embedded_attestation_twice`), so a future change that starts
re-reading members — or silently drops the comparison read — fails the suite.

### 6.7 The detached and embedded attestation must be the same document

Byte-identical means *the whole serialized document*, not only `signed_payload_b64`: the signature
bytes, `key_id`, `public_key_b64`, `algorithm`, `signature_encoding`, `attestation_schema_version`
and the readable `payload` are all part of what a client is asked to trust. Verification therefore
compares `canonical_json_bytes(embedded)` with `canonical_json_bytes(detached)` — canonical form, so
whitespace/indentation differences (which carry no information) are tolerated, while any field
change, addition or removal is rejected with `payload_tampered` (exit 2) and a `differing_fields`
list naming the changed top-level fields.

This closes a real bypass: before the correction the check compared signed payload bytes only, and an
archive whose embedded `signature`, `public_key_b64` or an extra envelope field had been rewritten
still printed `VERIFIED` (see §13.2).

## 7. Key management

### 7.1 Configuration (environment only)

```dotenv
TMU_CAT_DELIVERY_ATTESTATION_SIGNING_KEYS="delivery-authority-2026:<32-byte-seed base64-or-hex>"
TMU_CAT_DELIVERY_ATTESTATION_ACTIVE_KEY_ID="delivery-authority-2026"
TMU_CAT_DELIVERY_ATTESTATION_PUBLIC_KEYS="delivery-authority-2025:<32-byte raw public key base64>"
TMU_CAT_DELIVERY_ATTESTATION_ISSUER="TMU VeritasCAT Delivery Authority"
TMU_CAT_DELIVERY_ATTESTATION_POLICY=optional
```

Also documented in `.env.staging.example`. Defaults (`""`, `optional`) reproduce the pre-Phase-16
behaviour exactly: nothing is signed and every client state is honestly "unsigned".

### 7.2 Fail-closed validation

Configuration is validated twice — by a pydantic field validator (fails at import/startup) and by
`validate_delivery_attestation_configuration()` (eager deployment check):

* `key_id` must match `^[A-Za-z0-9_.\-]{1,64}$`; duplicates are rejected.
* Seeds must decode to exactly 32 bytes (hex or Base64).
* Placeholder/weak values are rejected, **and so is a low-entropy seed** (fewer than 8 distinct byte
  values) — an all-zero seed is structurally valid Ed25519, so only an entropy check catches a
  forgotten placeholder.
* Seeds that equal the session secret, audit HMAC, MFA secret, password-reset secret, sidecar token,
  OCR token or dev default are rejected: the delivery authority must not share a root of trust with
  unrelated platform secrets.
* A declared public key must equal the public key derived from its seed.
* `ACTIVE_KEY_ID` is required when signing keys exist and must name one of them; it is rejected when
  no signing key exists.
* `POLICY` must be `optional` or `required`; `required` without any signing key refuses startup
  rather than leaving an installation where every delivery would fail closed.

### 7.3 Rotation

1. Generate a new seed; add it to `SIGNING_KEYS` alongside the old one.
2. Point `ACTIVE_KEY_ID` at the new key id.
3. Keep the old key's public half in `PUBLIC_KEYS` (or keep its seed) so already-issued attestations
   still verify.
4. After the retention period, delete the old seed from `SIGNING_KEYS`; leave the public half in
   `PUBLIC_KEYS`.

The public registry is the union of every signing key's derived public key and every retained public
key, so a rotated-in key verifies immediately and a retired key stops signing while remaining a valid
verifier (`test_rotation_keeps_historical_attestations_verifiable`).

### 7.4 Provisioning and retirement rules

* Never commit a seed. `.env*` files in this repository contain placeholders only.
* Provision through the platform's secret store, per environment; never reuse staging keys in
  production (and never provision real production keys from a development session — this milestone
  did not).
* Back up seeds in the same escrow as other signing material; losing a seed is not recoverable for
  new deliveries, but already-issued attestations remain verifiable through the retained public key.
* Retire by moving the public half to `PUBLIC_KEYS` and removing the seed; do **not** simply delete
  both, or historical deliveries become unverifiable through this platform (clients holding their own
  pinned key are unaffected).
* The database never stores a seed. `public_key_document_for_package` reads only
  `keyring.public_keys`.

## 8. Persistence (migration `0029_delivery_attestation`)

| Change | Detail |
| --- | --- |
| `artifacts.ck_artifacts_kind` | Extended with `'delivery_attestation'` (drop + recreate with the superset list). |
| `delivery_packages.attestation_artifact_id` | New **nullable** `VARCHAR(36)` FK → `artifacts.id`, `ON DELETE SET NULL`, constraint `fk_delivery_pkg_attestation_artifact`. |
| Tables created | None. |
| Data rewritten | None. No backfill — signing a historical package now would claim an issuance time that never happened. |

Why a migration was genuinely needed: byte-stable retrieval forbids re-signing per request, and no
existing artifact kind can hold the attestation without misrepresenting what that row is (see §2).

Artifacts stay immutable: `promote_staged_blob` writes a content-addressed object, `chmod 0444`, and
`read_verified_bytes` re-hashes on read — so a tampered object is detected before it is served.

**Downgrade fails closed.** `0029 → 0028` raises `RuntimeError` while any package is linked or any
`delivery_attestation` artifact exists, because dropping the link would present a signed delivery as
unsigned and destroy evidence a client may already hold. Once an operator has explicitly removed
those records, the downgrade restores the exact 0028 shape.

## 9. API contract (additive)

All three endpoints sit on the existing handover router and reuse its authorization helpers.

| Method | Path | Roles | Behaviour |
| --- | --- | --- | --- |
| GET | `/api/v1/handover/deliveries/{id}/evidence` | client, pm, admin | Adds an `attestation` block (below). Everything Phase 14 defined is unchanged. |
| GET | `/api/v1/handover/deliveries/{id}/attestation` | client, pm, admin | `application/json`, `Content-Disposition: attachment`, `ETag` = stored SHA-256, `Cache-Control: no-store`. Byte-identical on every request. `404` when the package has no attestation. |
| GET | `/api/v1/handover/deliveries/{id}/attestation/public-key` | client, pm, admin | Public halves only, `registry` in verifier-ready form, plus a `trust_notice` stating that a key obtained here is not proof of identity. |

Authorization: package must be in the actor's organisation and in `ready | delivered | acknowledged |
revised` (else `404`, no existence leak), then `is_client_authorized_for_package` (recipient or project
membership; org managers bypass) — else `403 AUTHORIZATION_DENIED`. Reads only: `POST/PUT/PATCH/
DELETE` on these paths are not routed.

`attestation` block members:

```
available, signature_status (verified|failed|untrusted_key|unavailable), reason_code, reason,
algorithm, attestation_schema_version, attestation_path,
issuer, key_id, attested_at, bound_delivery_ref, bound_revision_number, bound_package_id,
manifest_sha256, manifest_schema_version, signed_member_count, signed_total_size_bytes,
stored_attestation_sha256, stored_attestation_size_bytes,
download_url, public_key_url, verification_steps[]
```

The verified shape additionally carries `server_verification` (the same projection the CLI emits).
`reason_code` values: `signature_verified`, `signature_invalid`, `untrusted_signing_key`,
`no_attestation`, `no_signing_key_configured`, `attestation_unreadable`,
`attestation_package_mismatch`. The status is **derived by verifying the stored bytes on each
request** — never read from a column, never inferred from the presence of a file.

## 10. Standalone verifier

```
python scripts/verify_delivery_attestation.py delivery.zip \
    --attestation delivery_attestation.json \
    --trusted-key delivery-authority-2026.pub
```

* Omit `--attestation` to use the copy embedded at `delivery_attestation.json`.
* Omit the ZIP (with `--attestation`) to check only the signature — the tool then says explicitly
  that archive contents were **not** verified: `verified: true, package_supplied: false,
  package_verified: false, details.signature_only: true`, and the prose line `SIGNATURE ONLY: …`.
  That mode is *not* package verification and is never labelled as such in any output mode.
* The ZIP argument is streamed from disk; it is never loaded whole (§6.6), so the required memory
  does not grow with the delivery size.
* "Single pass" means **one decompression per member**, not one open of the archive. With
  `--attestation` the ZIP is opened once; without it, the tool first reads the embedded
  `delivery_attestation.json` to obtain a document to verify (a second, bounded open) and then
  re-reads that member to compare the archive's own copy against it. Signed members are decompressed
  exactly once in either mode. §6.6 has the measured counts and why the second read cannot be
  removed.
* `--trusted-key` accepts a bare Base64 32-byte key (pins one key regardless of `key_id`) or a JSON
  registry `{"keys": [{"key_id", "algorithm", "public_key_b64"}]}` (pins a set, which is what survives
  a rotation).
* `--json` emits `{status, verified, exit_code, messages, details, package_supplied, package_verified}`.
* No FastAPI, no database, no auth, no workspace, no network.

| Exit | Status | Meaning |
| --- | --- | --- |
| 0 | `verified` | Signature authentic for the pinned key **and** every archive member matches (or signature-only, stated as such). |
| 1 | `usage_error` | Bad arguments, unreadable file, limits ≤ 0. |
| 2 | `signature_invalid` / `key_mismatch` / `payload_tampered` | Authenticity failed. |
| 3 | `untrusted_key` | No trusted key supplied, or the `key_id` is not in the pinned set. |
| 4 | `manifest_mismatch` | Manifest bytes do not match the signed digest. |
| 5 | `member_mismatch` | A member's size or SHA-256 differs. |
| 6 | `missing_member` / `attestation_member_missing` | A signed member is absent, or the archive does not carry its own `delivery_attestation.json` (a detached copy cannot substitute). |
| 7 | `unexpected_member` | The archive contains an unsigned member. |
| 8 | `unsupported_attestation` | Malformed/unsupported document. |
| 9 | `malformed_package` | Corrupt, unsafe, duplicated or oversized archive. |

### 10.1 Trust model and key pinning

The attestation carries a public key, and **that key is not evidence**: anyone who can rewrite the
ZIP can mint a fresh key pair and sign a fresh document. Trust comes only from the `--trusted-key`
file the recipient obtained through a channel they already trust — a published fingerprint, a signed
handover receipt, a contract annex, a phone call to the issuing authority. Practical guidance:

* Publish the authority key id and SHA-256 fingerprint of the public key in the delivery cover note.
* Pin the *registry*, not a bare key, if you want historical deliveries to keep verifying across our
  rotations.
* A key downloaded from `/attestation/public-key` is a convenience for comparison, not a root of
  trust; the endpoint says so in `trust_notice`.

## 11. Frontend (`DeliveryEvidencePanel`)

The Phase 14 panel gains a **Signed delivery attestation** section. Its label is a pure function of
the server-derived status:

| Server status | Reason code | Label | Tone |
| --- | --- | --- | --- |
| `verified` | `signature_verified` | Signed and verified | success (green) |
| `failed` | `signature_invalid` / `attestation_unreadable` / `attestation_package_mismatch` | Verification failed | danger |
| `untrusted_key` | `untrusted_signing_key` | Signing-key untrusted | warning |
| `unavailable` | `no_attestation` | Legacy package without attestation | neutral |
| `unavailable` | `no_signing_key_configured` | Signature unavailable | neutral |
| anything else | — | Signature unavailable | neutral |

Shown: status, algorithm, signing authority, key id, schema version, signing timestamp (UTC),
package reference + revision, manifest fingerprint, *Download attestation*, *Download public key
info*, and a collapsible "Verify this delivery independently" list of instructions.

Nothing is green because a file exists: the panel renders `verified` only when the backend says the
signature verified against its own trusted key. Downloads are disabled when no attestation is
available; failures surface in an `role="alert"` banner; the buttons are native `<button>`s, so they
are keyboard reachable in order, followed by the `<summary>` of the instructions disclosure. Phase 14
content (overall status, per-document evidence, package checks, notes) is untouched and still
renders.

## 12. Backward compatibility

* **Historical unsigned packages.** `attestation_artifact_id` stays `NULL`; the evidence block reports
  `unavailable` with `no_attestation` (issued before signing) or `no_signing_key_configured` (this
  workspace has no signing authority). No attestation is fabricated, no package is retro-signed.
  Such an archive also cannot be package-verified by the standalone tool (there is neither an embedded
  nor a detached attestation), and since this correction a detached attestation alone is no longer
  enough either: the archive must carry its own `delivery_attestation.json` (§6.4 step 6).
* **Manifest 1.0 and 1.1** remain fully readable; the signed payload records whichever version was
  actually assembled.
* **Phase 14/15 evidence** is unchanged apart from the additive `attestation` member. The Phase 14
  contract test that enumerates the response's top-level keys was extended by exactly that one key —
  the only existing test edited by this phase, and it was edited to describe a genuinely wider
  contract, not to hide a regression.
* **Policy modes.** `optional` (default) delivers unsigned when no key is configured.
  `required` refuses startup without a key and fails the release if signing fails — never a silent
  downgrade.
* **Repeated retrieval** is byte-identical: the detached download is the persisted artifact, and the
  `ETag` is its SHA-256.

## 13. Executed test results

All commands were run in this workspace at the commit this report describes. Python 3.11,
`backend/.venv`, `cryptography` from the existing pin.

### 13.1 Focused suites

```
$ PYTHONPATH=backend:sidecar:ocr_worker backend/.venv/bin/python -m pytest \
    backend/tests/unit/test_delivery_attestation_crypto.py -o addopts="" -q
52 passed in 0.26s

$ PYTHONPATH=backend:sidecar:ocr_worker backend/.venv/bin/python -m pytest \
    backend/tests/unit/test_delivery_attestation_package_verification.py -o addopts="" -q
30 passed in 0.19s

$ PYTHONPATH=backend:sidecar:ocr_worker backend/.venv/bin/python -m pytest \
    backend/tests/integration/test_phase16_signed_delivery_attestations.py -o addopts="" -q
36 passed, 2 warnings in 7.54s
```

The 30 package-verification cases are the review-correction suite: path / seekable-stream / raw-bytes
input, an archive stripped of its attestation member (exit 6), signature-only honesty, the nine
envelope alterations of finding 2, an attestation swapped in from another package, a non-JSON embedded
member, whitespace-only reformatting tolerated, per-member and total limits exceeded *while reading*,
a multi-chunk member hashed correctly, an oversized declared member / archive / embedded attestation,
a member corrupted in a `ZIP_STORED` archive (CRC caught during the verification pass), the assertion
that `testzip` is never called and that the verification pass opens each member exactly once (the
CLI's bootstrap mode adds one bounded read of the attestation member — §6.6), empty/missing archives,
missing/unexpected-member ordering, and the two CLI I/O-profile cases described in §6.6 (one archive
open with `--attestation`; two opens but still one read per signed member in bootstrap mode).

Coverage in the other 88 cases: canonical form (determinism, float/surrogate rejection), valid/invalid
signature, modified payload / modified signature / payload+bytes re-encoded, wrong key, unknown key id,
embedded-vs-pinned mismatch, envelope/payload disagreement, malformed and unsupported documents,
unsafe archive paths, key decoding, rotation with retained public keys, and every keyring
misconfiguration path; plus — through the real API and the verifier executed as a **separate
process** — embedded + detached identity, persisted artifact immutability, byte-identical repeated
downloads, recipient access, cross-tenant 404, same-org no-grant 403, project-grant access, translator
refusal, read-only enforcement, modified manifest/deliverable, missing member, added member, duplicate
name, unsafe path, corrupt ZIP, attestation substituted from another package, modified revision,
unsigned historical package, `policy=required`, manifest 1.0/1.1 readability, and Phase 14/15
non-regression.

### 13.2 Verifier against real generated packages

Packages were assembled with the application's own builders using an ephemeral key, and the verifier
was executed as a **separate process** for each case (`/tmp/demo16_demo.py`), never as an in-process
call.

```
$ python scripts/verify_delivery_attestation.py valid.zip \
      --attestation attestation.json --trusted-key trusted-keys.json
Result: VERIFIED
  - Signature is authentic (Ed25519, key_id 'demo-authority', issuer 'TMU VeritasCAT Delivery Authority').
  - All 4 signed members are present with matching SHA-256 and size.
  - No unexpected, duplicate, unsafe or corrupt archive members.
  - The attestation embedded in the archive is identical, field for field, to the verified attestation.
[exit 0]

$ python scripts/verify_delivery_attestation.py tampered-member.zip …   # member bytes + 1 byte
Result: MEMBER DIGEST/SIZE MISMATCH
  - Member 'deliverables/charter_fa-AF.docx' is 1221 bytes; the signed size is 1220.
[exit 5]

$ python scripts/verify_delivery_attestation.py stripped.zip …          # member removed from the ZIP only
Result: ATTESTATION MEMBER MISSING
  - The archive does not contain its own attestation member 'delivery_attestation.json'. A detached
    attestation cannot substitute for it, so the package is not verified.
[exit 6]

$ python scripts/verify_delivery_attestation.py tampered-envelope.zip … # embedded key_id rewritten
Result: ATTESTATION TAMPERED
  - The attestation embedded in the archive is not the attestation that was verified; differing
    field(s): key_id.
[exit 2]

$ python scripts/verify_delivery_attestation.py --attestation attestation.json … # no ZIP
Result: VERIFIED
  - Attestation signature is authentic for the supplied trusted key.
  - SIGNATURE ONLY: no package archive was supplied, so archive contents (members, digests, sizes and
    the embedded attestation) were NOT verified.
[exit 0]   (--json: verified=true, package_supplied=false, package_verified=false,
            details.signature_only=true, details.attestation_member_present=null)
```

#### Before/after on identical bytes

The pre-correction verifier (`scripts/verify_delivery_attestation.py` at `2c49611`, run from a
detached worktree against the *same* ZIP files) is the direct evidence for findings 1 and 2:

| Package (only the archive changed) | Pre-correction | Corrected |
| --- | --- | --- |
| valid | `VERIFIED`, exit 0 | `VERIFIED`, exit 0 |
| embedded attestation member removed, valid detached `--attestation` supplied | **`VERIFIED`, exit 0** | `ATTESTATION MEMBER MISSING`, exit 6 |
| embedded `signature` bytes flipped | **`VERIFIED`, exit 0** | `ATTESTATION TAMPERED` (`signature`), exit 2 |
| embedded `public_key_b64` replaced with another key | **`VERIFIED`, exit 0** | `ATTESTATION TAMPERED` (`public_key_b64`), exit 2 |
| extra envelope field `operator_note` added | **`VERIFIED`, exit 0** | `ATTESTATION TAMPERED` (`operator_note`), exit 2 |
| `signature_encoding` changed | `UNSUPPORTED ATTESTATION`, exit 8 | `ATTESTATION TAMPERED` (`signature_encoding`), exit 2 |
| `algorithm` changed | `UNSUPPORTED ATTESTATION`, exit 8 | `ATTESTATION TAMPERED` (`algorithm`), exit 2 |
| `key_id` changed | `UNSUPPORTED ATTESTATION`, exit 8 | `ATTESTATION TAMPERED` (`key_id`), exit 2 |
| `deliverables/charter_fa-AF.docx` extended by one byte | `MEMBER DIGEST/SIZE MISMATCH`, exit 5 | unchanged, exit 5 |

The exit-8 cases were the old tool refusing the document for an unrelated reason; they are listed for
completeness, not as a detection. The three bold rows are documents the old tool called verified.

#### Memory behaviour (finding 3)

A 133.8 MiB delivery (one 128 MiB member, stored uncompressed so the package size is real) was
verified through the CLI; peak child RSS measured with `resource.getrusage(RUSAGE_CHILDREN)`:

| Verifier | Peak RSS | Wall clock |
| --- | --- | --- |
| pre-correction (`Path.read_bytes()` on the whole package) | 162.8 MiB | 0.4 s |
| corrected (path input, 1 MiB chunks, one decompression per signed member) | **29.0 MiB** | 0.3 s |

The corrected figure is essentially the interpreter plus one chunk, i.e. independent of package size.

### 13.3 Migrations

```
$ TMU_CAT_DATABASE_URL=sqlite:////tmp/mig29/m.db python -m alembic -c alembic.ini upgrade head
… Running upgrade 0028_apple_localization_format -> 0029_delivery_attestation
$ … downgrade -1        # empty database: allowed, restores 0028 exactly
$ … upgrade head        # re-applies cleanly
```

PostgreSQL 16, executed against an ephemeral `pgserver` instance:

```
$ PYTHONPATH=backend:sidecar:ocr_worker backend/.venv/bin/python -m pytest \
    backend/tests/postgres/test_postgresql16_security_and_migrations.py -o addopts="" -q \
    -k "0029_delivery_attestation"
1 passed
$ … -k "alembic_reversible"
1 passed
```

The new PG test proves on a live server: the kind is rejected at 0028 and accepted at 0029, all earlier
kinds survive, the column is nullable, the FK is `ON DELETE SET NULL` (`confdeltype = 'n'`), the
downgrade guard fires while a delivery is linked and mutates nothing, and after the link is cleared the
downgrade succeeds and the kind is rejected again.

Whole live-PostgreSQL-16 suite plus the JUnit checker (`scripts/verify_pg16_migrations.py`, which fails
on any skipped or missing case):

```
$ cd backend && … pytest tests/postgres/test_postgresql16_security_and_migrations.py \
      -o addopts="" -q --junitxml=/tmp/pg16.xml
23 passed
$ python3 scripts/verify_pg16_migrations.py /tmp/pg16.xml
PostgreSQL 16 suite: tests=23 failed=0 skipped=0
… 0028_apple_localization_format and 0029_delivery_attestation migration evidence:
   present, executed and passing.
```

The reversible SQLite chain (`scripts/verify_migrations.sh`, base → head → base → head) also passes
with the new head, which exercises the `0029 → 0028` downgrade guard on an empty database.

Because a new revision shifts the head, the pinned expectations were bumped — the same maintenance
every previous revision needed: `.github/workflows/idml-format-verify.yml`,
`.github/workflows/phase5-mt-gateway-ci.yml` (`EXPECTED_HEAD`), `scripts/verify_migrations.sh`
(default + comments) and `scripts/verify_pg16_migrations.py` (required-case list). The first CI run of
this branch failed exactly there (`Verify reversible migration chain (0028…)`, job `134995340237`)
because the workflow still pinned 0028; that is fixed in the follow-up commit. The table count is
unchanged (0029 adds no table).

### 13.4 Full backend suite

```
$ PYTHONPATH=backend:sidecar:ocr_worker backend/.venv/bin/python -m pytest backend/tests -o addopts="" -q
1867 passed, 1 skipped, 2 warnings in 357.51s (0:05:57)
```

Baseline on `main` was 1748 passed, 1 skipped. The +119 are exactly 52 crypto unit + 30 package
verification unit + 36 integration + 1 PostgreSQL case (31 of the 119 arrived with the review
correction; the last 2 are its CLI I/O-profile cases).

### 13.5 Frontend

```
$ npx tsc --noEmit        # clean
$ npx vitest run
Test Files  16 passed | 1 skipped (17)
     Tests  82 passed | 3 skipped (85)
$ npm run build           # ✓ built in 4.21s, dist/assets/index-C8PL4q83.js 665.18 kB
                          # (pre-existing >500 kB chunk warning)
```

10 of those cases are new (`frontend/src/test/phase16_signed_attestation_ui.test.tsx`); the Phase 14
suite (10 cases) still passes unchanged apart from its fixture gaining an unsigned
`attestation` block.

### 13.6 Not executed here

* CI is reported in the PR conversation against the exact head SHA, not here: the first run on
  `4dc3eae` failed only the migration-head step described in §13.3, and the workflow is fixed in the
  follow-up commit. Job logs are not readable from the authoring sandbox, so results are cited from the
  check-run API (conclusion, job/run ids, annotations) rather than from log text.
* No staging/production deployment, no real key provisioning, no live TMU/ANP integration — per the
  milestone's constraints.

### 13.7 Expectations changed by this correction (and nothing else)

Two existing assertions were genuinely superseded; the diff is small and named here on purpose:

1. `backend/tests/unit/test_delivery_attestation_package_verification.py`
   `test_verification_pass_opens_each_member_once` — the fixture package holds **four** signed members
   (manifest, summary, deliverable, supporting file) plus the embedded attestation, so the domain
   verification pass correctly makes 5 `ZipFile.open` calls, not 4. The assertion itself (each member
   opened exactly once in that pass, `testzip` never called) is stricter than before, not weaker. The
   CLI's bootstrap mode has a separate, bounded second read of the embedded attestation (§6.6).
2. `backend/tests/integration/test_phase16_signed_delivery_attestations.py` — three cases were added
   (stripped archive → exit 6, embedded envelope edit → exit 2, signature-only JSON honesty); no
   existing case was relaxed.

Everything else in this revision is additive: `backend/app/domain/delivery_attestation.py` and
`scripts/verify_delivery_attestation.py` gained the checks described in §6.4–§6.7, and the failure
details no longer carry `package_verified` on a failed result (only a successful package verification
sets it, so a failed run cannot be misread as verified).

### 13.8 One canonical Phase 14/15 regression set (count reconciliation)

Earlier revisions of this report and of the PR description quoted **54** and **64** Phase 14/15
regression cases. Both numbers were real measurements, but of *different file sets* — neither included
all four relevant modules, so neither is the number to quote:

```
$ PYTHONPATH=backend:sidecar:ocr_worker backend/.venv/bin/python -m pytest \
    backend/tests/integration/test_phase14_delivery_evidence_and_handover.py \
    backend/tests/integration/test_release2_increment3_delivery_and_handover.py \
    backend/tests/unit/test_delivery_evidence_projection.py \
    backend/tests/unit/test_office_export_evidence.py -o addopts="" -q
100 passed, 1 warning in 21.48s
```

| Module | Cases |
| --- | --- |
| `backend/tests/integration/test_phase14_delivery_evidence_and_handover.py` | 14 |
| `backend/tests/integration/test_release2_increment3_delivery_and_handover.py` | 5 |
| `backend/tests/unit/test_delivery_evidence_projection.py` | 45 |
| `backend/tests/unit/test_office_export_evidence.py` | 36 |
| **Total (canonical)** | **100** |

`100` is the figure this report and the PR description now use. The two earlier values are superseded,
and neither can be reproduced as stated:

* `64` was a correct count for the set *phase14 + release2-increment3 + delivery-evidence-projection*
  (14 + 5 + 45). It was a subset, quoted as if it were the whole regression set.
* `54` was a **wrong count** for the set *phase14 + release2-increment3 + office-export-evidence*:
  that set collects 55 cases, and none of those three files is modified by this PR
  (`git diff 14fc005 -- …` is empty for two of them and touches only an expected-key list in the
  third), so 55 was also the count when the row was written.

No test in this set was weakened; the numbers moved because the sets were quoted inconsistently and one
row was simply mis-added.

## 14. Remaining limitations

1. **No trusted timestamp.** `attested_at` is our clock. A third party cannot prove *when* we signed
   without an RFC 3161 timestamp or a transparency log. The signature proves authorship of the
   inventory, not the moment.
2. **No revocation.** There is no CRL/OCSP equivalent. Compromising a key means rotating it and
   telling recipients out of band; attestations signed before the compromise still verify (which is
   the honest outcome, but it means a revoked key's old signatures are not invalidated).
3. **Evidence deletion is not prevented, only detected.** An operator with database *and* object-store
   access can delete an attestation artifact; a client holding the detached JSON and the ZIP can still
   prove what they were given, but the platform cannot prove it ever issued anything if its own records
   are destroyed. Immutability here is integrity (0444 + content addressing + re-verified reads), not
   an audit log.
4. **Trust bootstrap is social.** If a recipient pins the wrong key, everything still verifies
   "correctly". The endpoint's `trust_notice` and the verifier's closing reminder are there to make
   that dependency impossible to miss — they cannot remove it.
5. **The verifier trusts Python's `zipfile`.** It rejects duplicate names, symlinks, encrypted entries,
   directory entries, unsafe paths and over-limit archives before hashing, and checks each member's
   CRC-32 in the same single streaming pass as the digest, but it does not defend against a
   decompression-bomb implementation bug in the runtime. Verification is memory-bounded (§6.6), not
   CPU-bounded: a hostile archive can still cost time proportional to its declared size, which is why
   the declared-size limits are enforced before any decompression starts.
6. **Signature-only mode is not package verification.** `--attestation` without a ZIP returns
   `verified` with `package_verified: false`, `signature_only: true` and says so in every output mode.
   Conversely, a ZIP without its embedded attestation is never verified on the strength of a detached
   copy: it fails with `attestation_member_missing` (exit 6).
7. **`supersedes_delivery_ref` is currently always `null`.** The revision link exists in the schema for
   forward compatibility; wiring it from the package's supersession field would change which bytes are
   signed after the fact, so it was left unset deliberately rather than guessed.
8. **Weak-seed detection is a heuristic.** Fewer than 8 distinct byte values is refused; a
   deliberately chosen low-entropy-but-varied seed would pass. Entropy of operator-provided secrets
   cannot be proven by a validator.
9. **No browser-side verification.** Clients verify with the Python tool. A pure-browser verifier
   (WebCrypto Ed25519) would widen reach but adds a second implementation of the canonical form — out
   of scope for this phase.

## 15. Operator configuration summary

| Variable | Default | Notes |
| --- | --- | --- |
| `TMU_CAT_DELIVERY_ATTESTATION_SIGNING_KEYS` | `""` | `"<key_id>:<seed>",…`; seeds are environment-only and never persisted. |
| `TMU_CAT_DELIVERY_ATTESTATION_ACTIVE_KEY_ID` | `""` | Required when signing keys exist. |
| `TMU_CAT_DELIVERY_ATTESTATION_PUBLIC_KEYS` | `""` | Retained public halves for rotation. |
| `TMU_CAT_DELIVERY_ATTESTATION_ISSUER` | `TMU VeritasCAT Delivery Authority` | Displayed to clients; signed. |
| `TMU_CAT_DELIVERY_ATTESTATION_POLICY` | `optional` | `required` fails closed without a key. |

Generate a seed with `openssl rand -base64 32`. Never paste a placeholder, never reuse another
platform secret, and never commit the value.

## 16. Files changed

| File | Change |
| --- | --- |
| `backend/app/domain/delivery_attestation.py` | **new** — canonical form, Ed25519 envelope, package verification, exit codes; mandatory embedded attestation, whole-document comparison, streaming verification (§6.4–§6.7). |
| `backend/app/services/delivery_attestation_service.py` | **new** — signing at assembly, self-verification, persistence, client projection, public-key document. |
| `backend/app/services/delivery_service.py` | assembly signs + embeds + persists; evidence block; two handover service functions. |
| `backend/app/api/delivery_routes.py` | two read-only handover endpoints; `settings` threaded to two existing service calls. |
| `backend/app/config.py` | keyring fields, `DeliveryAttestationKeyring`, validation hooks. |
| `backend/app/db/models.py` | `ck_artifacts_kind` extended; `DeliveryPackage.attestation_artifact_id`. |
| `backend/migrations/versions/0029_delivery_attestation.py` | **new** — migration with fail-closed downgrade. |
| `backend/app/domain/diagnostics.py` | `DELIVERY_SIGNING_FAILED`. |
| `scripts/verify_delivery_attestation.py` | **new** — standalone verifier; path-based, 1 MiB chunked, 8 MiB cap on the small JSON inputs. |
| `backend/tests/fixtures/attestation_keys.py` | **new** — ephemeral key helpers (no committed keys). |
| `backend/tests/unit/test_delivery_attestation_crypto.py` | **new** — 52 cases. |
| `backend/tests/unit/test_delivery_attestation_package_verification.py` | **new** (review correction) — 30 adversarial package-verification cases: missing embedded attestation, envelope alterations, bounds, one decompression per signed member, plus the two CLI I/O-profile cases. |
| `backend/tests/integration/test_phase16_signed_delivery_attestations.py` | **new** — 36 cases (33 + 3 review-correction cases). |
| `backend/tests/postgres/test_postgresql16_security_and_migrations.py` | head updated to 0029; new 0029 PG16 case. |
| `backend/tests/integration/test_phase14_delivery_evidence_and_handover.py` | one contract expectation extended by the new top-level member. |
| `frontend/src/types/cat.ts`, `frontend/src/api/client.ts`, `frontend/src/components/DeliveryAndHandoverViews.tsx` | attestation types, download/info actions, signed-attestation section. |
| `frontend/src/test/phase16_signed_attestation_ui.test.tsx` | **new** — 10 cases. |
| `frontend/src/test/phase14_delivery_evidence_ui.test.tsx` | fixture gains an unsigned attestation block. |
| `.env.staging.example` | Phase 16 variables documented (empty values). |
| `.github/workflows/{idml-format-verify,phase5-mt-gateway-ci}.yml`, `scripts/verify_migrations.sh`, `scripts/verify_pg16_migrations.py` | Migration head pinned to `0029_delivery_attestation`; 0029 added to the required PostgreSQL evidence. |
| `docs/implementation-roadmap.md`, `docs/testing-strategy.md` | Phase 16 entries. |
