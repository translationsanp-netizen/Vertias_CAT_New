# Phase 24 — Identity Federation: Single Sign-On, Account Linking & Directory Provisioning

**Status:** implemented on branch `arena/e7eca60b-vertias-cat-new`, branched from `main` @
`ebb8cb5fdd0081678f5fc6ca84f8e8943e9d06e4`. Pull request open and **unmerged** for independent review.
**Migration:** `0038_identity_federation` — **seven additive tables**, no existing column, index or row
modified, no backfill, downgrade fails closed while a live link or an active provider exists.
**Deployment state (stated precisely, see §7):** nothing was deployed. No staging or production backend
deploy, no identity provider was contacted, no real tenant directory was connected, no Cloudflare/Neon/R2/
Render configuration change, `render.yaml` untouched, and no customer credential of any kind exists in this
repository or in any test.

---

## 1. The problem this phase actually solves

Until this phase, every account on this platform was created by an administrator and authenticated with a
password stored here. That is correct for a small deployment and untenable for an enterprise buyer, who
already has an identity provider, already de-provisions people when they leave, and — reasonably — refuses to
run a second set of credentials alongside it.

The naive implementation of "add SSO" is where identity systems rot, and each failure mode has a name:

* **the callback URL taken from the query string** — an open redirect that hands an authorization code to
  whoever asked (`?next=https://evil`), or worse, a code-exchange against an attacker-controlled endpoint;
* **the e-mail address treated as the identity** — a provider that lets a user set an unverified address turns
  SSO into an account-takeover primitive against an existing local account;
* **"link by e-mail if one exists, otherwise create one"** as a silent default — an unreviewable combination of
  two policies that nobody chose;
* **the secret stored in plaintext in a `client_secret` column**, and echoed back in the admin API because it
  was "convenient for the UI";
* **MFA quietly skipped** because the provider said it did MFA — an assertion this platform never verifies;
* **enabling a broken provider** and locking the tenant out of its own platform, with no way back in;
* **a single-use authorization state that is not single-use**, because consumption happens inside a
  transaction that a later refusal rolls back;
* **SCIM implemented as "trust the directory"**, so a group push silently grants `platform_admin`.

Phase 24 is built to be the *identity* layer instead: a provider is configuration the platform verifies before
it trusts it, sign-in is an ordinary platform session issued after the existing MFA gate, and provisioning is
a bearer credential with a closed role vocabulary. Everything else in this document follows from that.

---

## 2. Architecture decision record (ADR-24)

### 2.1 Decision 1 — the callback URL is derived, never accepted

`build_redirect_uri` composes the callback from the platform's own configured base URL and the provider key:
`{public_base_url}/api/v1/auth/sso/{provider_key}/callback`. Nothing a caller sends contributes to it. The
same value is reported by the connection check so an operator can paste the exact string into the provider's
registration form; it is displayed, not accepted.

A `return_path` **is** accepted — it is what lets a person who was deep-linked land where they intended — but
it goes through `sanitize_return_path`, which reduces `//host`, `/\host`, absolute URLs, `javascript:` URIs,
CR/LF, NUL bytes and anything longer than 512 characters to `/`. The path is only ever used after a successful
authentication, and only as a same-origin navigation.

### 2.2 Decision 2 — the subject is the identity; the e-mail is a hint used once, under policy

An `IdentityLink` row is `(organisation_id, provider_id, issuer, subject)`. That tuple is unique — enforced by
`uq_identity_link_org_issuer_subject` — and it, not the address, is what a subsequent sign-in matches.

The linking policy is explicit and has four values, no combination of which is inferred:

| `link_policy` | What happens to a person who arrives with a valid token |
| --- | --- |
| `disabled` | Refused. The provider can be configured and checked without being able to link anyone. |
| `existing_only` | Linked only if a local account already exists **and** the e-mail is verified. A first-time user is refused. |
| `verified_email` | Linked to the existing account whose e-mail matches, **only if** the provider asserts `email_verified`. |
| `auto_provision` | A new account is created from the claims on first sign-in. This is the only policy that creates anything. |

`require_verified_email` (default on) gates the first three against an unverified assertion. A revoked link is
never silently re-created: the same subject arriving after an unlink is refused, because an unlink is a
decision, not a gap.

Cross-tenant matching is impossible by construction: every query is scoped by `organisation_id`, and a subject
that exists in tenant A is invisible to tenant B (the PostgreSQL suite proves this in SQL, not in Python).

### 2.3 Decision 3 — MFA can be tightened by federation, never loosened by it

`enforce_sso_only_login` runs **after** the credentials are verified and **before** the MFA gate and the
session are created. It refuses a password sign-in for a tenant whose active provider does not permit local
fallback, with `403 IDENTITY_LOCAL_LOGIN_DISALLOWED`.

A federated sign-in then goes through the *same* `evaluate_login_mfa_gate_in_tx` as a password sign-in:

* a provider's `mfa_requirement = "require"` tightens the outcome;
* `"inherit"` uses the organisation policy unchanged;
* `"off"` removes the *extra* platform step but is re-checked against the organisation policy, which still
  wins — an administrator cannot use a provider row to switch off MFA the organisation requires;
* when the gate does require a step, the callback returns `status: "mfa_required"` with a challenge token and
  **no `access_token`**. The client completes it at the existing `POST /api/v1/auth/login/mfa`.

The integration suite asserts the negative directly: no `access_token` key is present on a challenge response.

### 2.4 Decision 4 — `admin` and `platform_admin` are break-glass, and that is stated

An SSO-only tenant whose provider is unreachable must still be repairable by a human. The exemption is
`frozenset({"platform_admin", "admin"})` in `sso_required_for_user`.

This is a deliberate widening from "platform admin only", and it is *not* a privilege escalation: `admin`
already owns `allow_local_fallback` on the provider row, so an admin who wanted local sign-in for themselves
could already grant it. The exemption removes the ability to lock the tenant out by mistake during
configuration. It applies to no other role: `pm`, `reviewer`, `translator` and `client` are all subject to the
policy exactly as written. The console states this on the page rather than leaving it to documentation.

### 2.5 Decision 5 — the client secret is write-only, encrypted, and bound to its row

`client_secret` exists on the request model and nowhere else. The provider DTO has no secret field at all —
only `has_client_secret`, `client_secret_key_version` and `secret_needs_rotation` — so the "status without
exposing secrets" requirement is satisfied by the *absence* of a field rather than by remembering to redact
one.

At rest the secret is AES-256-GCM with associated data binding it to
`(organisation_id, provider_id)`. A ciphertext copied onto another provider row fails to decrypt with
`MfaSecretIntegrityError`; the PostgreSQL suite does exactly that copy and asserts both the failure and the
absence of the plaintext from the stored bytes. The keyring is the existing MFA keyring
(`resolve_mfa_encryption_keyring`), so key rotation is one already-tested operation rather than a second one.

### 2.6 Decision 6 — single-use state is only single-use if consumption commits

`IdentityAuthState` is consumed with `UPDATE … WHERE consumed_at IS NULL` and `rowcount != 1` treated as a
replay (`state_replayed`). That is correct at the SQL level and insufficient on its own: if the request later
raised, the transaction rolled back, the row's `consumed_at` went back to `NULL`, and a captured callback
became replayable.

`_audit_failure` therefore **commits**. Two properties follow, and both are tested:

1. a refusal leaves security evidence behind instead of vanishing with the rollback;
2. a consumed state stays consumed, so a replayed callback gets `state_replayed` even after the first attempt
   failed downstream.

A burned state is the intended behaviour: a person whose exchange failed retries by starting the sign-in
again, which is one click.

The PostgreSQL suite races two concurrent callbacks against one state and asserts exactly one `consumed` and
one `state_replayed`.

### 2.7 Decision 7 — SCIM is a bearer credential with a closed role vocabulary

A provisioning token is `tmucat_scim_` plus 20 characters of entropy, stored **only** as a SHA-256 hash plus a
display prefix. The raw value is returned exactly once, in the 201 that created it; there is no read-back and
no list field for it. Revocation is terminal (`409` on a second revoke) and produces the same `401` as an
unknown token to a caller, so a directory cannot distinguish "wrong" from "revoked".

A directory group grants a role only when an administrator maps one onto it, and the mapping is checked
against SQL: `ck_scim_group_role_mapping` admits `admin`, `pm`, `reviewer`, `translator` and `NULL`. It
refuses `platform_admin` (a platform-level role, which a tenant's directory is not entitled to grant) and
`client` (the client-portal boundary), and the PostgreSQL suite asserts the refusal for those two, an empty
string and a case variant.

Tenant scoping is structural: every SCIM query carries `organisation_id` from the token, never from the body.
`ScimExternalId` is unique per tenant and per user, so four concurrent creates of the same `externalId`
produce one user, one external id and no errors — proven under concurrency on PostgreSQL.

### 2.8 Decision 8 — a diagnosis, not a boolean

`GET /providers/{id}/check` answers one question — *which* precondition is not satisfied — in dependency
order: client secret decryptable, discovery reachable and issuer-matching, code flow with PKCE S256 and an
accepted signing algorithm, JWKS with a usable key, callback URL derivable. It never mutates the provider.

Enabling is gated on a **live** check (`validate_metadata_for_enable`), so a saved configuration that has
since broken cannot be switched on. Disabling is never gated: an operator must always be able to turn a
provider off, including during an incident.

### 2.9 Decision 9 — the protocol is pure, the transport is injected

`app/identity/oidc.py` contains no network call, no settings read and no database access: it parses, verifies
and validates. `app/identity/transport.py` is the seam, and a sender that raises a non-`OidcTransportError`
is normalised into `OidcTransportError("provider_unreachable")` so that `/check` classifies an unreachable
provider as unreachable rather than as an internal error. That normalisation is a defect the integration
suite found.

Signature verification is hand-rolled on `cryptography` — there is no JWT dependency in this project, and
adding one for six optional claims was not justified. The verifier checks the algorithm against an allow-list
(never `alg: none`, never the token's own header as authority), the key against the cached JWKS, and the
claims (`iss`, `aud`, `exp`, `nbf`, `iat`, `nonce`, `azp` where present) against what this platform asked for.

---

## 3. The schema

Seven additive tables in `0038_identity_federation`:

| Table | Purpose |
| --- | --- |
| `identity_providers` | One OIDC provider per `(organisation, issuer)`; `uq_identity_provider_org_issuer` and `uq_identity_provider_org_key`; status/secret/PKCE columns are closed vocabularies or length-checked. |
| `identity_links` | The `(organisation, issuer, subject) → user` binding, `uq_identity_link_org_issuer_subject`. Revocation is a timestamp plus a reason, never a delete. |
| `identity_auth_states` | One row per sign-in attempt: state hash, nonce, PKCE verifier, `consumed_at`, expiry. |
| `scim_provisioning_tokens` | Token hash + display prefix, status, expiry, last use, revocation evidence. |
| `scim_external_ids` | The directory's id for a user, unique per tenant and per user. |
| `scim_groups` | A provisioned group and the one role it may grant. |
| `scim_group_members` | Membership, unique per `(group, user)`. |

`TABLES_AT_BASE = 88` → `TABLES_AT_HEAD = 95`, asserted per-file by the PostgreSQL suite; `users` gains no
column and the base schema is byte-identical after a downgrade that is permitted to run.

The downgrade is **fail-closed**: it refuses while any link is active ("active identity link") and while any
provider is active ("active"/"provider"). Revoking both and downgrading restores the base schema exactly, and
re-upgrading restores the head schema.

### Two defects that only PostgreSQL exposed

Both are worth stating because they are the argument for the PG16 suite existing at all:

1. **`scim_provisioning_tokens.token_prefix` was `VARCHAR(16)`** while the generated prefix is 20 characters.
   On SQLite this is silently stored; on PostgreSQL every SCIM token insert raised
   `StringDataRightTruncation`. Widened to `VARCHAR(32)` in the migration and the model.
2. **`ck_identity_provider_disabled_at` was an implication** (`status != 'disabled' OR disabled_at IS NOT
   NULL`), which permitted an `active` provider that also carried a `disabled_at`. It is now a biconditional
   between the status and the timestamp.

---

## 4. Interfaces

| Route | Purpose |
| --- | --- |
| `GET /api/v1/auth/sso/availability?organisation=<slug>` | Whether SSO can be used, disclosing only a display name. |
| `POST /api/v1/auth/sso/{provider_key}/start` | Begin the authorization; returns the URL and state. |
| `GET /api/v1/auth/sso/{provider_key}/callback` | Exchange the code; issues a session **or** an MFA challenge, never both. |
| `GET/POST /api/v1/identity/providers`, `GET/PUT /{id}` | Provider administration; `PUT` is conditional on `If-Match`. |
| `POST /api/v1/identity/providers/{id}/status` | Enable (gated on a live check) or disable (never gated). |
| `POST /api/v1/identity/providers/{id}/check` | The diagnosis. A read that is audited. |
| `GET /api/v1/identity/links`, `POST /{id}/unlink` | Linked identities and their revocation, with session revocation. |
| `GET/POST /api/v1/identity/scim/tokens`, `POST /{id}/revoke` | Provisioning credentials. |
| `GET /api/v1/identity/scim/groups`, `POST /{id}/role-mapping` | The only place a directory group can move privilege. |
| `/api/v1/scim/v2/{Users,Groups,ServiceProviderConfig,ResourceTypes,Schemas,Bulk,Me,.search}` | The RFC 7643/7644 subset, bearer-authenticated, tenant-scoped by token. |

The admin routes are gated on `IDENTITY_ADMIN_ROLES = {"admin"}`; `require_roles` admits `platform_admin` for
`admin`, which is the platform's existing notion of tenant administrator and nothing new. The frontend route
`/admin/identity` uses the *same* set — narrower than `/admin`'s (`admin` + `pm`), because deciding how a
tenant authenticates is not a project manager's decision.

---

## 5. Verification

| Suite | Result |
| --- | --- |
| `tests/unit/test_phase24_oidc_protocol.py` | **88 passed** |
| `tests/unit/test_phase24_account_linking.py` | **53 passed** |
| `tests/unit/test_phase24_scim.py` | **85 passed** |
| `tests/integration/test_phase24_sso_scim.py` | **67 passed** |
| `tests/postgres/test_postgresql16_identity_federation.py` | **12 passed** on live PostgreSQL 16 |
| `frontend` `phase24_identity_federation_ui.test.tsx` | **20 passed** |

`scripts/verify_migrations.sh` PASSED forward → rollback → re-upgrade at head `0038_identity_federation` (95
tables excluding `alembic_version`). `scripts/verify_pg16_migrations.py` has all twelve Phase 24 tests
registered alongside the Phase 20–23 names.

### Four defects the tests found, and what each one was

These are listed because each is a class of bug, not an incident:

1. **Refusal evidence was rolled back.** Federation refusals are audited inside the request transaction, so a
   hostile callback stream left no trace at all. Fixed by committing in `_audit_failure`.
2. **A failed callback was replayable.** The same rollback un-consumed the authorization state, so
   "single-use" held only for successful exchanges. Fixed by the same commit — a burned state is by design.
3. **Enabling SSO locked out the admin who enabled it.** With no break-glass, an IdP outage was
   unrecoverable *by configuration*. Fixed by the two-role exemption in §2.4.
4. **A network error was classified as an internal error.** The injected transport's generic exception was
   not an `OidcTransportError`, so `/check` reported "unreachable" as an unknown failure. Fixed by
   normalisation in the transport seam.

### What the PostgreSQL suite proves that SQLite cannot

* the migration is additive (88 → 95 tables, `users` untouched) and the downgrade is fail-closed;
* `(org, issuer, subject)` uniqueness, one issuer per tenant, one active provider key, per-tenant and per-user
  external ids — all in the database, not in a service;
* two concurrent callbacks consume one state exactly once (one `consumed`, one `state_replayed`);
* four concurrent SCIM creates of one `externalId` yield one user, one external id, no errors;
* the role vocabulary refuses `platform_admin`, `client`, `''` and `ADMIN`;
* the provider and token state machines are closed vocabularies — including the 20-character prefix that only
  overflows on a server;
* tenant scoping is structural, and a cross-tenant join returns nothing;
* unlinking revokes sessions (`identity_link_revoked`);
* a client-secret ciphertext copied onto another provider row cannot be decrypted, and the plaintext appears
  in no column.

---

## 6. What this phase does **not** do

* **No SAML.** OIDC only. SAML's assertion-signature surface is a separate decision, not a flag.
* **No SCIM write-back to the directory.** Provisioning is inbound. A de-activated user here is not disabled
  in the directory.
* **No just-in-time group→role sync on sign-in.** A group's role applies through membership; the sign-in path
  reads the current mapping, but a role change takes effect on the next request that re-evaluates it, not by
  rewriting live sessions.
* **No per-project or per-client-account provider scoping.** A provider is tenant-wide; a client portal user
  is never a federation subject.
* **No identity-provider-initiated (IdP-initiated) sign-in.** Every flow starts here, which is what makes the
  state and nonce checks meaningful.
* **No password migration or "link on first password login".** An existing local account is linked by policy
  (`existing_only` / `verified_email`) or not at all.

---

## 7. Deployment state

Nothing was deployed. No staging or production backend deploy, no identity provider was contacted, no tenant
directory was connected, no Cloudflare/Neon/R2/Render configuration change, `render.yaml` and `vercel.json`
untouched. No customer credential, secret, token or real address exists in this repository or in any test —
the integration suite's `FakeIdentityProvider` mints its own keys and enforces PKCE locally.

`0038` is additive and performs no backfill; there is no existing endpoint whose behaviour changes, and no
existing route guard widens. The frontend adds one route and one navigation entry, both narrower than the
administration area they sit in.
