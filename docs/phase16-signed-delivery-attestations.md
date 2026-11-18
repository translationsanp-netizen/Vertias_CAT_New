# Phase 16 — Cryptographically Signed Delivery Evidence & Independent Client Verification

**Status:** implemented on branch `arena/92401d76-vertias-cat-new`, PR open for review — **not
merged, not deployed**.
**Migration:** `0029_delivery_attestation` (one artifact kind + one nullable FK).
**Dependencies:** none added — Ed25519 comes from the already-pinned `cryptography` package.
**Contract changes:** the handover evidence response gains one additive top-level member
(`attestation`); two read-only handover endpoints are added. Manifest schema (`1.1`), evidence
schema (`1.1`) and the Phase 14 projection are untouched.

This document is the Phase 16 engineering report: what was audited, the architecture and threat
model, the exact schema and canonicalization contract, key provisioning and rotation, the verifier
and its trust model, the API contract, the frontend states, the database change, backward
compatibility, executed test results (with the commands), and the remaining limitations.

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
5. Archive safety: open, member count, per-member and total size limits, directory/symlink/encrypted
   entries, unsafe paths, duplicate names, CRC scan → `malformed_package`.
6. Missing members → `missing_member`; unexpected members → `unexpected_member`.
7. Per-member size and SHA-256 → `member_mismatch`; manifest role → `manifest_mismatch`.
8. Embedded attestation member equals the verified attestation (when present).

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
  that archive contents were **not** verified.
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
| 6 | `missing_member` | A signed member is absent. |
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
52 passed

$ PYTHONPATH=backend:sidecar:ocr_worker backend/.venv/bin/python -m pytest \
    backend/tests/integration/test_phase16_signed_delivery_attestations.py -o addopts="" -q
33 passed, 2 warnings
```

Coverage in those 85 cases: canonical form (determinism, float/surrogate rejection), valid/invalid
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

```
$ python scripts/verify_delivery_attestation.py delivery.zip \
      --attestation attestation.json --trusted-key authority.pub
Result: VERIFIED
  - Signature is authentic (Ed25519, key_id 'demo-authority-2026', issuer 'TMU VeritasCAT Delivery Authority').
  - All 3 signed members are present with matching SHA-256 and size.
  - No unexpected, duplicate, unsafe or corrupt archive members.
  - The attestation embedded in the archive matches the verified attestation.
Details:
  issuer: TMU VeritasCAT Delivery Authority
  key_id: demo-authority-2026
  attested_at: 2026-11-18T17:27:05Z
  attestation_schema_version: 1.0
  algorithm: Ed25519
  delivery_ref: DLV-2026-0001
  revision_number: 1
  manifest_sha256: bc76f067abbbe90b8d3626e6e107a7408b54ce5a77922c9199b6443192316ab2
  expected_member_count: 3
  verified_member_count: 3
[exit 0]

$ python scripts/verify_delivery_attestation.py delivery.zip --trusted-key other.json
Result: UNTRUSTED KEY
  - Trusted key material is unusable: UNTRUSTED_KEY: key_id 'demo-authority-2026' is not present in the trusted key set.
[exit 3]

$ python scripts/verify_delivery_attestation.py missing.zip \
      --attestation attestation.json --trusted-key authority.pub
Result: MISSING MEMBER
  - Signed inventory lists 1 member(s) that are absent from the archive: deliverables/charter_fa-AF.docx
[exit 6]

$ python scripts/verify_delivery_attestation.py corrupt.zip \
      --attestation attestation.json --trusted-key authority.pub
Result: MALFORMED PACKAGE
  - Delivery archive cannot be opened: File is not a zip file
[exit 9]
```

These are real runs against a package assembled by the application, not fixtures.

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
1834 passed, 1 skipped, 2 warnings in 441.98s (0:07:21)
```

Baseline on `main` was 1748 passed, 1 skipped. The +86 are exactly 52 unit + 33 integration + 1
PostgreSQL case.

### 13.5 Frontend

```
$ npx tsc --noEmit        # clean
$ npx vitest run
Test Files  16 passed | 1 skipped (17)
     Tests  82 passed | 3 skipped (85)
$ npm run build           # ✓ built in 3.15s (pre-existing >500 kB chunk warning)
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
   directory entries, unsafe paths and over-limit archives before hashing, and runs a CRC scan, but it
   does not defend against a decompression-bomb implementation bug in the runtime.
6. **Signature-only mode is not package verification.** `--attestation` without a ZIP returns
   `verified` with `package_verified: false` and says so in every output mode.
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
| `backend/app/domain/delivery_attestation.py` | **new** — canonical form, Ed25519 envelope, package verification, exit codes. |
| `backend/app/services/delivery_attestation_service.py` | **new** — signing at assembly, self-verification, persistence, client projection, public-key document. |
| `backend/app/services/delivery_service.py` | assembly signs + embeds + persists; evidence block; two handover service functions. |
| `backend/app/api/delivery_routes.py` | two read-only handover endpoints; `settings` threaded to two existing service calls. |
| `backend/app/config.py` | keyring fields, `DeliveryAttestationKeyring`, validation hooks. |
| `backend/app/db/models.py` | `ck_artifacts_kind` extended; `DeliveryPackage.attestation_artifact_id`. |
| `backend/migrations/versions/0029_delivery_attestation.py` | **new** — migration with fail-closed downgrade. |
| `backend/app/domain/diagnostics.py` | `DELIVERY_SIGNING_FAILED`. |
| `scripts/verify_delivery_attestation.py` | **new** — standalone verifier. |
| `backend/tests/fixtures/attestation_keys.py` | **new** — ephemeral key helpers (no committed keys). |
| `backend/tests/unit/test_delivery_attestation_crypto.py` | **new** — 52 cases. |
| `backend/tests/integration/test_phase16_signed_delivery_attestations.py` | **new** — 33 cases. |
| `backend/tests/postgres/test_postgresql16_security_and_migrations.py` | head updated to 0029; new 0029 PG16 case. |
| `backend/tests/integration/test_phase14_delivery_evidence_and_handover.py` | one contract expectation extended by the new top-level member. |
| `frontend/src/types/cat.ts`, `frontend/src/api/client.ts`, `frontend/src/components/DeliveryAndHandoverViews.tsx` | attestation types, download/info actions, signed-attestation section. |
| `frontend/src/test/phase16_signed_attestation_ui.test.tsx` | **new** — 10 cases. |
| `frontend/src/test/phase14_delivery_evidence_ui.test.tsx` | fixture gains an unsigned attestation block. |
| `.env.staging.example` | Phase 16 variables documented (empty values). |
| `.github/workflows/{idml-format-verify,phase5-mt-gateway-ci}.yml`, `scripts/verify_migrations.sh`, `scripts/verify_pg16_migrations.py` | Migration head pinned to `0029_delivery_attestation`; 0029 added to the required PostgreSQL evidence. |
| `docs/implementation-roadmap.md`, `docs/testing-strategy.md` | Phase 16 entries. |
