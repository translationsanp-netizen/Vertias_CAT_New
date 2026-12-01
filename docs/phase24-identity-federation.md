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

### 2.6 Decision 6 — the authorization is bound to the browser that started it

A one-time `state` proves an authorization was **issued**. It does not prove the browser presenting it is the
browser that asked for it, because `state` travels through the identity provider and can be captured. Two real
attacks work against a state-only flow:

* **login CSRF** — an attacker starts a flow with their own account and makes a victim's browser follow the
  resulting callback. The victim is silently signed in as the attacker, and everything they then do lands in
  the attacker's account.
* **session confusion** — an attacker captures a victim's callback URL and completes it in their own browser,
  obtaining the victim's session.

Both are closed by a **browser transaction secret**: `start` mints 32 random bytes, stores only its SHA-256 on
the `identity_auth_states` row (`browser_binding_hash`), and sets the raw value as an `HttpOnly`, `Secure`
cookie scoped to `/api/v1/auth/sso`, with a 300-second life — the authorization's own lifetime, because a longer
cookie would outlive the only thing it can authorise. Its `SameSite` value is derived from the deployment, not
assumed: see Decision 14. The secret is deliberately **not** the
`state`: it never goes to the provider, so it never passes through a third party or a proxy.

The callback must present it. A missing cookie is `browser_binding_missing`; a wrong one is
`browser_binding_mismatch`; both are recorded on the security ledger (an operator can tell "a link was pasted
into another browser" from "something is rewriting our cookies") and neither is disclosed to the browser. The
check runs **before** the row is consumed, so an attacker's attempt does not burn a state the legitimate browser
is still about to present, and the cookie is deleted on the way out.

`HttpOnly` matters here for a second reason: no JavaScript, including this platform's own bundle, can read the
value. Only the browser can replay it.

### 2.7 Decision 7 — single-use state is only single-use if consumption commits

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

### 2.8 Decision 8 — SCIM is a bearer credential with a closed role vocabulary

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

### 2.9 Decision 9 — a diagnosis, not a boolean

`GET /providers/{id}/check` answers one question — *which* precondition is not satisfied — in dependency
order: client secret decryptable, discovery reachable and issuer-matching, code flow with PKCE S256 and an
accepted signing algorithm, JWKS with a usable key, callback URL derivable. It never mutates the provider.

Enabling is gated on a **live** check (`validate_metadata_for_enable`), so a saved configuration that has
since broken cannot be switched on. Disabling is never gated: an operator must always be able to turn a
provider off, including during an incident.

### 2.10 Decision 10 — the protocol is pure, the transport is injected

`app/identity/oidc.py` contains no network call, no settings read and no database access: it parses, verifies
and validates. `app/identity/transport.py` is the seam, and a sender that raises a non-`OidcTransportError`
is normalised into `OidcTransportError("provider_unreachable")` so that `/check` classifies an unreachable
provider as unreachable rather than as an internal error. That normalisation is a defect the integration
suite found.

Signature verification is hand-rolled on `cryptography` — there is no JWT dependency in this project, and
adding one for six optional claims was not justified. The verifier checks the algorithm against an allow-list
(never `alg: none`, never the token's own header as authority), the key against the cached JWKS, and the
claims (`iss`, `aud`, `exp`, `nbf`, `iat`, `nonce`, `azp` where present) against what this platform asked for.

### 2.11 Decision 11 — "same origin" means scheme, host **and effective port**

Both the discovery validator and the transport refuse an endpoint outside the provider's origin, because the
alternative is sending a client secret and an authorization code wherever a document points. The first
implementation compared **hostnames**, which is not an origin comparison: an issuer of `https://idp.example.com`
would authorise `https://idp.example.com:8443` — a different listener, usually a different certificate, and
frequently a different application. It also silently treated `https://host` and `https://host:443` as different,
so the check was both too permissive in one direction and too strict in the other.

`oidc.full_origin()` normalises to `(scheme, hostname, effective_port)` with the scheme default made explicit
(443 for https, 80 for http), and both call sites compare that tuple. The scheme is compared too, so a downgrade
to `http` at the same host and port is refused. The transport validates the issuer at construction and re-checks
every URL it is asked to fetch, so even a document that somehow reached it cannot redirect it.

### 2.12 Decision 12 — the callback answers with a navigation, and a navigation carries no credential

The callback is reached by a **top-level browser navigation**, so answering it with JSON leaves the user
looking at a JSON document. The obvious shortcut — redirect with the session token in the URL — is rejected for
three independent reasons: a bearer credential in a query string lands in browser history, in the `Referer`
header of every subsequent request to a third party, and in any proxy or access log; it moves the token into the
application layer, which must then be trusted to strip it before rendering; and it makes the redirect, rather
than the API, the authority on who is signed in.

**The near-miss, and why it was still wrong.** The first implementation minted a one-shot *handoff* and put
**that** in the redirect query string: `Location: /login?sso_handoff=…`. It was better — the value was
single-use, 60 seconds, hash-only and tenant-scoped — but it was the same class of mistake. A handoff is a
bearer capability: whoever holds it collects the session. Written into a `Location`, it is written into browser
history, into the `Referer` of any third-party request the login page makes, and into every access log between
the API and the browser. Single-use bounds the window; it does not stop the exposure. **No credential of any
kind appears in a redirect from this phase.**

So `redirect=1` carries a *marker* and nothing else:

* **success** → `https://<frontend>/login?sso=complete` (plus the sanitised `return_path`), and a
  `Set-Cookie: tmu_sso_handoff=…` on the same response. The handoff is `HttpOnly` (no script — ours included —
  can read it), `Secure`, `Path=/api/v1/auth/sso` (a browser never sends it to `/login`, so the application page
  cannot echo it), `Max-Age=60`, and `SameSite` as Decision 14 derives — on the required same-site deployment
  that is `Lax`, which is enough because the redemption is same-site even though it is cross-origin.
* **redemption** → `POST /api/v1/auth/sso/handoff` with **no path parameter, no query and no body**. The route
  reads two cookies: the handoff and the `tmu_sso_binding` secret set when the flow *started*. The published
  OpenAPI schema has no `parameters` and no `requestBody` for it, and a test asserts exactly that — a secret in
  a request line is the thing every proxy logs.
* **an MFA challenge** travels the same way: the handoff carries the challenge, and the application completes it
  through the existing `POST /api/v1/auth/login/mfa`. A challenge token in a URL would be a second factor's
  ticket in browser history.
* **every refusal** → `https://<frontend>/login?sso_error=sso_failed` — a fixed code, never the internal reason
  (that is on the ledger) and never provider-controlled text — and both cookies are cleared on the way out.

**What makes the handoff non-transferable.** A cookie is a capability, so a cookie alone would be a stolen
sign-in waiting to be planted. Redemption requires the binding cookie as well, compared with
`hmac.compare_digest` against the digest stored beside the handoff **before** anything is consumed:

| Attack | Result |
| --- | --- |
| Handoff cookie copied into another browser | Refused (410); recorded as `handoff_binding_missing`. The legitimate browser can still redeem — a refusal does not burn it. |
| Handoff copied *with* another flow's binding cookie | Refused; recorded as `handoff_binding_mismatch`. The victim's sign-in survives. |
| Eight concurrent redemptions of one handoff | Exactly one `200` and seven `410`: the entry is removed inside the same critical section that validates it. |
| Replay after a successful redemption | Refused (410) and recorded as `identity.sso.handoff_refused`. |
| Redemption after 60 seconds | Refused; the clock is advanced in the test rather than slept through. |
| Probe from a different organisation | Refused, and the entry is *dropped*: a cross-tenant probe is not a free lookup. |
| Absent / unknown / expired / already used | One identical answer, so a caller cannot tell which. |

A handoff is **not** an authorization. By the time one is minted the state has been consumed and browser-checked,
the code exchanged, the `id_token` verified and the MFA gate evaluated — a handoff only *collects* a result that
has already been decided.

**Deployment note, stated plainly.** The handoff store is process-local: in a multi-worker deployment the
redemption must reach the worker that minted the handoff, so `redirect=1` requires sticky routing or a single
API process. The JSON mode (the default) has no such requirement. That is a deliberate trade — a 60-second
artefact with no evidentiary value does not justify an eighth table — and it is the reason both modes exist.

The frontend half is real, not implied: the sign-in page carries a workspace-slug field and an SSO button that
navigates to the provider; `/login` redeems once on mount (guarded by a ref, because React 18 double-invokes
effects), sends `credentials: "include"` so the two cookies are presented across origins, and routes the
challenge into the ordinary second-factor form; `sso_error` is mapped to words a person can act on. The password
form stays visible on the same page, because `admin` and `platform_admin` are break-glass and the sentence
saying so is part of the form.

### 2.13 Decision 13 — the application and the API are two origins, and neither is derived from the other

The approved deployment serves the application from **Cloudflare Pages** and this API from **Render**. They are
different hosts, and they have different jobs: the application renders, the API holds the authorization state,
the PKCE verifier, the client secret and the session. One setting cannot describe both, and the earlier code
tried to: `TMU_CAT_PUBLIC_APP_BASE_URL` was used to build the OIDC callback URL *and* to compose email deep
links *and* to decide where a callback redirected. In a split deployment that single value produces a
sign-in that authenticates successfully and then fails, with the user's code and state delivered to a static
host.

Two settings now exist, each independently validated:

| Setting | Means | Used for |
| --- | --- | --- |
| `TMU_CAT_PUBLIC_FRONTEND_ORIGIN` | where the browser application is served (Pages) | callback **outcome** redirects, email deep links, and the CORS origin that must be allowed |
| `TMU_CAT_PUBLIC_BACKEND_ORIGIN` | where this API is served (Render) | the **OIDC callback URL** given to the provider, and the origin the provider redirects to |
| `TMU_CAT_PUBLIC_APP_BASE_URL` | a single-origin deployment (unchanged) | fallback for both, so every pre-Phase-24 deployment keeps working without a new variable |

Four properties are enforced at startup, in `validate_public_origin_configuration`, rather than discovered by a
user at the moment they try to sign in:

1. each origin is a bare `scheme://host[:port]` — no path, query, fragment, credentials or wildcard, because none
   of those can compose a callback URL without inventing a meaning for the extra parts;
2. in a hardened environment every configured origin is **https** — the authorization code, the client secret
   and the session token all cross it;
3. a configured frontend origin is also listed in `TMU_CAT_CORS_ORIGINS`. Without that, every `fetch` from the
   application is refused by the browser, and the symptom — a blank page and a network error — looks like an
   outage rather than a mistake in one environment variable;
4. the two origins are on the same **site**, or the cross-site cookie dependency is explicitly accepted —
   Decision 14. Two different origins were never the whole requirement; the cookies decide on sites.

`api_origin()` **never** falls back to the frontend origin. A callback URL composed from the frontend host names
a service with no state row, no verifier and no secret: the user would authenticate and land on a 404, with
nothing in the ledger to explain it. If neither setting is present, `build_redirect_uri` refuses with a 503 and
names the variable — it never derives the callback from the request's `Host` header, which is the classic way to
get an arbitrary callback URL without ever accepting one as a parameter.

The SSO handoff cookie makes one more thing necessary: redeeming it is a credentialed cross-origin request, so
`allow_credentials` is enabled **only** when a frontend origin is configured and it is an explicit
(non-wildcard) CORS entry. A same-origin deployment keeps `allow_credentials=False`, and a test asserts both
halves of that. Whether that "cross-origin" is also *cross-site* — the question that decides whether the cookies
can work at all — is Decision 14.

### 2.14 Decision 14 — the application and the API must share a *site*, not merely be trusted origins

Review round 3 found that the two decisions above were correct about *origins* and silent about *sites*, and the
difference is what actually decides whether the deployed sign-in works. `cat.pages.dev` and
`cat-api.onrender.com` are two origins — which Decision 13 handles — but they are also two **sites**:
`pages.dev` and `onrender.com` are public suffixes, so nothing is shared between them but the browser. Every
cookie this flow depends on is therefore third-party, and that has three consequences a server-side test cannot
see:

1. **`SameSite=Lax` is not a weaker version of the protection; it is a refusal to store the cookie.** Chromium
   drops a `Lax` `Set-Cookie` sent by a cross-site response *before it reaches the cookie jar*. The
   `/start` call therefore established no binding, the callback had nothing to match, and the flow failed at
   the first hop — `startSso()` had also omitted `credentials: "include"`, which hid the same failure behind a
   second one.
2. **`SameSite=None; Secure` works only in a browser that still permits third-party cookies**, which Safari
   does not, Firefox partitions, and Chrome is phasing out. Choosing it makes the product's availability
   depend on a setting the product does not control.
3. Third-party-cookie *partitioning* would break the binding silently rather than loudly: the cookie would be
   stored under the top-level site that set it, so the callback navigation and the redemption `fetch` would be
   in different partitions and the comparison would fail for reasons no log would explain.

**The decision: the frontend and the API are two origins on one registrable domain** — `app.<domain>` on
Cloudflare Pages and `api.<domain>` on Render, with custom domains, not `*.pages.dev` and `*.onrender.com`.
Cookies are then first-party: `SameSite=Lax` is sufficient, `credentials: "include"` is all the frontend needs,
and there is no third-party-cookie dependency to reason about, to test, or to watch a browser vendor deprecate.
This is a hosting configuration, not a code change, and it is documented in §7 — nothing was deployed.

Three things are now enforced in code, so the rejected layout cannot be entered by accident:

* **`Settings.sso_is_single_origin()`, `sso_cross_site_cookies_required()` and `sso_cookie_samesite()`** compute
  the relationship from `TMU_CAT_PUBLIC_FRONTEND_ORIGIN` and `TMU_CAT_PUBLIC_BACKEND_ORIGIN` using the same
  public-suffix rule a browser uses (`app.example.com` + `api.example.com` → same site; `a.pages.dev` +
  `b.onrender.com` → different sites; two IP literals → the host *is* the site, ports do not matter), **and it is
  schemeful**: both origins must be `https`, because every cookie in this flow is `Secure` and a browser will
  neither store nor send one on a plaintext origin. Decision 16.
* **`validate_public_origin_configuration` refuses to start** when the two are different sites and the opt-in is
  absent, naming the remedy rather than the symptom: the message says the two values are on different *sites*
  and points at `app.example.com` / `api.example.com`. A configuration whose cookies cannot work is not a
  configuration that starts up and fails later for the user.
* **`TMU_CAT_ALLOW_CROSS_SITE_SSO_COOKIES`** (default `false`) is the only way to accept the rejected layout, and
  it is deliberately louder than a boolean: setting it makes `sso_cookie_samesite()` return `"none"`, which is
  what both cookie writes use, and it is documented as accepting a dependency on third-party cookies. There is no
  path in which the application silently picks `None` for itself.

`SameSite=None` is therefore never the default and never a fix on its own: a cross-site deployment still has to
survive browsers that block third-party cookies, and the opt-in is a statement that it will not.

Nothing about the security properties changed: the handoff is still a cookie rather than a value in a URL, still
bound to the browser that started the flow, still single-use, still expiring, still one 410 for every failure,
and the CORS policy is still an explicit origin with credentials rather than a wildcard. Only the cookie's
`SameSite` attribute is now *derived* from a validated deployment relationship instead of being hard-coded.

### 2.15 Decision 15 — the same-site rule is the Public Suffix List, and the browser tests drive the product

Two findings in review round 4, and both were about evidence rather than intent: the rule was *meant* to match a
browser and did not, and the browser tests proved the arrangement rather than the implementation.

**The suffix rule is now the real list.** Decision 14 decides cookie scope from the registrable domain, and the
first implementation approximated it with a hand-maintained set of suffixes. It listed `uk` but not `co.uk`, so
`app.alpha.co.uk` and `api.beta.co.uk` — whose registrable domains are `alpha.co.uk` and `beta.co.uk` — were
attributed to one site `co.uk` and accepted. Two hosts that a browser would never share a cookie between would
have been given `SameSite=Lax` and failed in production.

`app/site_scope.py` now reads the **Public Suffix List** through `publicsuffixlist`, which republishes the upstream
Mozilla data with a calendar-stamped release per revision and ships the `.dat` inside the wheel — so there is no
runtime network access and no second table in this repository. Both sections are used, which is what makes the
approved hosting behave correctly: `pages.dev`, `onrender.com` and `vercel.app` are *private* entries, so
`a.pages.dev` and `b.pages.dev` are different sites only because the private section says so.

*The update strategy is an exact pin plus a reviewed bump.* `backend/pyproject.toml` declares
`publicsuffixlist==1.1.2.20261124` — **an exact pin, not a range**, because a range would let two installs of this
same commit make different cookie-scope decisions, and that decision gates a security property. The release and the
SHA-256 of the data file it ships are asserted by `tests/unit/test_phase24_public_suffix.py`
(`PINNED_PSL_VERSION`, `PINNED_PSL_SHA256`, `PINNED_PSL_RULES` = 10 472 rules, both sections present), and the
declaration itself is parsed out of `pyproject.toml` so a re-widened range fails a test rather than shipping. The
revision in use is logged at startup (`identity.site_scope: public_suffix_list=… same_site=… samesite=…`), so an
incident can be traced to the data it was decided with.

Updating it is one reviewed change: bump the pin, re-run that suite, update the digest/rule-count constants and the
revision recorded here. There is no fallback heuristic: if the package is missing the application refuses to import
rather than silently reverting to the approximation. An unknown TLD is the one tolerance — treated as a suffix,
which can only make two hosts *different* sites, never accidentally same-site.

The refusal message now names the evidence: for each host, the suffix found, whether it came from the ICANN or the
private section, and the resulting site. `alpha.co.uk vs beta.co.uk` plus *"app.alpha.co.uk is under the icann
suffix 'co.uk', so its site is 'alpha.co.uk'"* tells an operator exactly why their deployment was refused.

**The browser tests now drive the shipped application.** Round 3's Chromium suite put a real browser in front of
two servers written for the test. That proved the cookie arrangement works in a browser; it could not prove the
product implements it, and the review was right to say so. `tests/browser/test_phase24_real_product_browser.py`
runs the real stack: `create_app()` with the phase's settings, the real migrations, a synthetic database seeded by
the phase's helper, the phase's protocol-level `FakeIdentityProvider` injected through the production transport
seam, and **the production frontend bundle built with `VITE_API_BASE_URL` pointing at the real API**. The browser
clicks the real sign-in button and the assertions are made on the API's own record of what arrived.

Two properties of that rig are what make it evidence rather than decoration:

* the API socket **discards the test client's cookie jar for every request**, so the only cookie store is
  Chromium's. A cookie the browser refused to keep cannot be replayed from Python and quietly pass.
* a **mutation test** serves the same bundle with `credentials: "include"` rewritten to the browser default, and
  asserts the journey *fails* — the binding cookie never reaches the callback — failing loudly if the mutation did
  not reach the browser. That is finding 6(a) as an executable statement about the shipped artefact.

**The rig found two more real defects on its first runs**, neither reachable from a test that drove the API
directly:

1. **The sign-in page's own route could never work.** The shipped page does not name a provider; it posts to
   `/api/v1/auth/sso/default/start` and relies on the API resolving the tenant's sole active provider from the
   slug. The route passed the literal `default` down as a provider key, so every unqualified sign-in failed with
   `IDENTITY_PROVIDER_NOT_FOUND` — immediately after `/availability` had told the page that SSO was available.
   The placeholder is now the documented "resolve it for me" value, and `default` is not a legal provider key.
2. **The callback URL registered with every provider was the JSON form.** `build_redirect_uri` produced no
   `redirect=1`, so a real sign-in ended with the browser rendering a JSON body that contained a session token,
   and the frontend's redemption code — the entire round-2 design — could never run. The registered callback is
   now the browser form, `…/callback?redirect=1`, which is what the redirect-mode service was always emitting.

Both now have integration regressions (`test_the_unqualified_start_route_…`, `test_the_callback_url_registered_…`)
*and* browser regressions, because the pattern that let them through was "the tests always drove the API the way
the API's own authors expected".

### 2.16 Decision 16 — same-site is *schemeful*, in every environment

Review round 5 pointed out that `registrable_site()` drops the scheme, so a split deployment configured with
`http://app.example.com` and `https://api.example.com` was judged same-site: the hostnames matched, the pair was
granted `SameSite=Lax`, and startup accepted it. It could never have worked — every cookie in the transaction is
`Secure`, and a browser refuses to store a `Secure` cookie from a plaintext origin at all, and will not send one to
one. Hardened environments already refused `http` by configuration, but only *those* environments: a staging-like or
development configuration with mixed schemes was accepted, and the failure surfaced for the first person who tried
to sign in.

The rule now answers the browser's *schemeful* question, from the rule rather than from the environment's name — a
browser does not know what an environment is called:

* `site_scope.is_same_site(frontend, backend)` is true only when both origins are `https` (or `wss`) **and** they
  share a registrable domain. An empty or unparseable origin is never same-site: "we cannot tell" must not read as
  "it is fine".
* `Settings.sso_cross_site_cookies_required()` uses it, so a mixed-scheme pair is *not* granted `Lax`.
* `Settings.sso_secure_transport_required_but_missing()` names the second failure separately, and
  `validate_public_origin_configuration` refuses it with **its own message and its own remedy** — a certificate and
  an `https` origin, not a custom domain. The two refusals are ordered and worded so that neither can claim the
  wrong cause: the site refusal now asserts the sites really differ before it says "different *sites*".
* In a hardened environment the pre-existing https check still fires first, because "production requires https" is
  the narrower diagnosis there. The schemeful rule is the backstop everywhere else.

Nothing about the cookie policy changed: a same-registrable-domain `https` pair still gets `SameSite=Lax` and no
third-party-cookie dependency, the cross-site opt-in still exists for a deployment that has consciously accepted
that dependency, and `TMU_CAT_ALLOW_CROSS_SITE_SSO_COOKIES` still cannot rescue a plaintext origin — no `SameSite`
value can.

Regressions: `tests/unit/test_phase24_public_suffix.py` covers the schemeful matrix (mixed schemes, ports, empty
origins, loopback, `.co.uk` pairs), both refusal messages and the hardened-environment precedence; the integration
suite covers the refusal in a **non-hardened** environment and asserts a same-site `https` pair is still accepted
and still uses `Lax`; and the browser suite observes *why* the rule is needed — a real Chromium is served the same
cookie contract over plaintext and refuses to store the `Secure` binding, though the API did send it.

---

## 3. The schema

Seven additive tables in `0038_identity_federation`:

| Table | Purpose |
| --- | --- |
| `identity_providers` | One OIDC provider per `(organisation, issuer)`; `uq_identity_provider_org_issuer` and `uq_identity_provider_org_key`; status/secret/PKCE columns are closed vocabularies or length-checked. |
| `identity_links` | The `(organisation, issuer, subject) → user` binding, `uq_identity_link_org_issuer_subject`. Revocation is a timestamp plus a reason, never a delete. |
| `identity_auth_states` | One row per sign-in attempt: state hash, **browser-binding hash**, nonce, PKCE verifier, `consumed_at`, expiry. |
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
| `POST /api/v1/auth/sso/{provider_key}/start` | Begin the authorization; returns the URL and state, and **sets the browser-binding cookie**. |
| `GET /api/v1/auth/sso/{provider_key}/callback` | Exchange the code; issues a session **or** an MFA challenge, never both. Requires the binding cookie. |
| `POST /api/v1/auth/sso/handoff` | Redeem the one-shot handoff **cookie** for the already-decided result. No path parameter, no query, no body; requires the browser-binding cookie; single use, 60 seconds, `no-store`. |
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
| `tests/unit/test_phase24_oidc_protocol.py` | **99 passed** |
| `tests/unit/test_phase24_account_linking.py` | **53 passed** |
| `tests/unit/test_phase24_scim.py` | **85 passed** |
| `tests/integration/test_phase24_sso_scim.py` | **132 passed** |
| `tests/postgres/test_postgresql16_identity_federation.py` | **14 passed** on live PostgreSQL 16 |
| `frontend` `phase24_identity_federation_ui.test.tsx` | **20 passed** |
| `frontend` `phase24_sso_login_ui.test.tsx` | **11 passed** |
| `tests/browser/test_phase24_sso_browser_flow.py` | **19 passed** in real Chromium, now in CI too (§5.1, §5.0b) |
| `tests/browser/test_phase24_real_product_browser.py` | **7 passed** — shipped frontend + real API, now in CI too (§5.2, §5.0b) |
| `tests/unit/test_phase24_public_suffix.py` | **55 passed** — the site rule, the pin, and schemeful same-site |

Whole-suite results at this head: backend `tests/unit` + `tests/integration` **2243 passed, 1 skipped** (815 s);
`tests/browser` **17 passed** in real Chromium 158; `tests/postgres` **93 passed** on live PostgreSQL 16;
frontend `tsc --noEmit` clean, `vitest run` **236 passed / 3 skipped** across 26 files, `vite build` ✓.

`scripts/verify_migrations.sh` PASSED forward → rollback → re-upgrade at head `0038_identity_federation` (95
tables excluding `alembic_version`). `scripts/verify_pg16_migrations.py` has all fourteen Phase 24 tests
registered alongside the Phase 20–23 names.

### 5.0a A regression test for the deferred-email fix

The head carried a one-line frontend fix (inherited from the Phase 23 surface) making the subscriptions screen
report `deferred` whenever `email_configured` is false, instead of echoing whatever `email_channel_state` said. A
revert check showed the existing suite passed **with and without** that line, so the fix had no regression test.

`phase23_subscriptions_ui.test.tsx` now covers it: the health fixture is given the *contradictory* pair
(`email_configured: false`, `email_channel_state: "pending"`) that the backend's own invariant
(`pending if email_configured else deferred`) says cannot occur, and the screen must still say "Deferred".
Verified in both directions — the test **fails** against the pre-fix component ("Email channel: Queued — no
transport is configured") and **passes** with it. Frontend totals move to **236 passed / 3 skipped**.

### 5.0 GitHub Actions evidence — the first genuine CI run on a Phase 24 head

Every Phase 24 head before `eb18462` was blocked pre-execution by an account billing restriction, so the table
above was local evidence only. That block has lifted, and on **`eb184629fce24fa2e9afd0e92398fc0e0b49fb55`** all
seven checks executed and **passed**:

| Workflow / check | Run | Result | Evidence |
| --- | --- | --- | --- |
| Phase 5 — Backend MT Gateway Suites & Full Suite (incl. PostgreSQL 16.2) | `46577377737` | **success** | 11 steps; "Full backend suite" success; "PostgreSQL 16 migration chain (0001 -> current head)" success; "Verify reversible migration chain (current head)" success |
| Phase 5 — Frontend Typecheck, Tests & Production Build | `46577377737` | **success** | 11 steps, 04:40:11 → 04:42:06 |
| Phase 3 — Docker & LibreOffice Sidecar | `46577377782` | **success** | 7 steps |
| Phase 4 — Docker & Tesseract 5 OCR | `46577377878` | **success** | 8 steps |
| IDML Format Verification | `46577377703` | **success** | 10 steps incl. "Verify reversible migration chain (current head)" |
| Vercel | — | **success** | "Deployment has completed" |
| Cloudflare Pages | — | **success** | build only |

The runs execute real steps (`steps=11`, not the `steps=0` signature of a billing-blocked job), and the only
annotation on the backend job is a Node.js 20 deprecation **warning**, not a failure.

**The stale migration-head pin was a real CI failure, and the fix is proven by CI.** Before round 6, the
reversible-migration step pinned `EXPECTED_HEAD: "0037_report_subscriptions"` while the head is
`0038_identity_federation`; `verify_migrations.sh` asserts the revision after every stage, so that step would have
failed on the first runner to execute it. It now reads "current head" and **passed in both** workflows that run it.

### 5.0b The browser gap is closed — all 26 browser tests execute in CI

CI used to report **26 skipped** for the browser suite: `ubuntu-latest` provisions no browser, so the phase's
central security claims were verified only on a developer machine. That gap is now closed by
`.github/workflows/phase24-browser-verify.yml`:

**The evidence head is named, not "the latest".** These counts were produced by run `46615969646` on
`b1b5407cd2d13060632ca6381f6cb930a63990d0` — the head on which the exact driver pin below was itself exercised, and
the head against which every other check in §5.0 was verified. Naming a head rather than saying "final" is
deliberate: a commit that edits only this document still moves the branch, and a document that claims to cite
"the final head" is therefore stale the moment it is committed. The browser workflow re-runs on every push, so the
authoritative result for whatever head the reader is looking at is the `Phase 24 Real Chromium` check run attached
to it — whose counts are readable from its notice. The runs listed below are earlier still, and are recorded only
so the sequence is auditable.

| Item | Value |
| --- | --- |
| **Evidence head** | **`b1b5407cd2d13060632ca6381f6cb930a63990d0`** |
| **Evidence run** | **`46615969646`** — `Phase 24 Real-Browser Verification` |
| **Result** | **passed=26, skipped=0, failed=0** |
| Job | `Phase 24 Real Chromium — SSO, cookies, same-site & real product` |
| Test command | `./.venv/bin/python -m pytest tests/browser -v -o addopts="" -p no:cacheprovider -rs` |
| Browser | Playwright's CI Chromium, installed with `playwright-core@1.65.1 install --with-deps chromium` |
| Driver | `playwright-core@1.65.1` — **exactly pinned**, resolved by the suite through `TMU_CAT_TEST_CHROMIUM` / `TMU_CAT_TEST_PLAYWRIGHT_CORE` |
| System libraries | resolved by `install --with-deps` (libnss3, libnspr4, libatk*, libgbm, fonts, …) |
| Counts provenance | emitted as a check-run notice, so the counts are API-auditable, not only visible in a log |

The driver is pinned to an exact version rather than a range because `playwright-core` decides which Chromium build
`install` fetches: a patch bump changes what is under test. `@1.65` resolved to `1.65.1` (only `1.65.0` and `1.65.1`
exist), but npm would have picked up `1.65.2` the moment it was published, so two runs of the same commit could have
tested different browsers. `1.65.1` is what the 26/26 evidence was produced with, and the job now asserts the
installed version equals it exactly.

**Earlier runs (recorded for audit; each is superseded by the evidence head above):**

| Head | Run | What it established |
| --- | --- | --- |
| `8ddf774` | `46599515762` | **Failed** — "No usable Chromium found after installation": the distribution `chromium` package is a snap shim that cannot start on a runner. The guard reported this instead of letting 26 tests skip. |
| `584e0db` | `46600074977` | First suite to execute and pass 26/26, using Playwright's Chromium. Counts were log-only. |
| `8a015ee` | `46600754321` | Added the API-readable notice. Superseded by `25f0a5a` (docs), then by `b1b5407`. |
| `25f0a5a` | `46602023096` | 26/26 with a `playwright-core@1.65` **range**. Superseded by `b1b5407`, which pins `1.65.1` exactly. |
| `b8ae32d` | `46620331285` | 26/26 on the documentation-only commit that first cited `b1b5407`, confirming a docs change does not alter the result. |

Two guards make the final result evidence rather than a claim:

1. **Before** the suite, a step imports the harness's own `BROWSER_AVAILABLE` and fails the job if the browser is
   unusable. A missing browser cannot be reported as a passing suite.
2. **After** the suite, a step parses the pytest log and fails unless exactly `26 passed`, `0 failed`, `0 skipped`.
   A partially provisioned runner cannot silently turn 26 real tests into 26 skips.

The distribution `chromium` package does **not** work here: on `ubuntu-latest` it is a snap transitional shim that
installs but cannot start, which is exactly how the first attempt at this job failed ("No usable Chromium found
after installation"). Playwright's installer is used instead so the browser and driver are a matched pair.

`scripts/build_chromium_nss.sh` was also repaired. Its NSPR step `cd`-ed into `nspr-4.36/nspr` and its NSS step
into `nss-3.101/nss`, and it fetched NSS from `nss-dev/nss`. The tarballs actually extract to
`nspr-NSPR_4_36_RTM` and `nss-NSS_3_101_RTM` with sources at the root, and NSS lives at `mozilla/nss` — so the
script could never have succeeded for anyone who ran it. Both trees are now resolved by their build entry point
(`configure`, `build.sh`) rather than a hardcoded name. CI needs none of it, because it uses the packaged browser.

Nothing in the suite contacts a live system: `FakeIdentityProvider` mints its own keys and enforces PKCE locally,
and every server it starts binds `127.0.0.1`.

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

### Review round 1 — three findings, all closed

An independent review of the first head raised three issues and two documentation inconsistencies. Each is
recorded here with what changed, because a review finding is evidence about where the design was thin:

1. **SSO was not connected to the login experience.** The backend existed; the console did not. Closed by
   Decision 12 — a sign-in-page SSO option, callback handling in `AuthContext`, the one-shot handoff, and an MFA
   challenge routed into the existing second-factor form — plus ten frontend tests that drive the journey.
2. **The authorization was not bound to the initiating browser.** Closed by Decision 6:
   `browser_binding_hash` on the state row, an `HttpOnly`/`Secure`/`SameSite=Lax` cookie, the check ordered
   *before* consumption, and tests proving a callback from a second browser is refused while the legitimate
   browser can still complete the flow.
3. **The origin check ignored ports.** Closed by Decision 11: `full_origin()` compares scheme, host and effective
   port, in both the validator and the transport, with regressions for a different port, a different scheme, the
   explicit default port, and a transport bound to a non-default port.
4. **The migration docstring said "four tables"** while the upgrade creates seven. Corrected, and the three SCIM
   tables it omitted are now described.
5. **The Phase 23 roadmap entry still said "unmerged".** PR #63 merged as `ebb8cb5`, which is this branch's base;
   the historical status now says so.

### Review round 2 — two findings, both closed

A second review of `a4fab09` raised two issues, and both were right. Each is recorded here with the attack it
represented and the property that now prevents it, because a finding that is only "fixed" is a finding that will
be made again.

**Finding 4 — the handoff was a bearer credential in a URL.** Round 1 removed the *session token* from the
redirect but left the *handoff* in the query string (`/login?sso_handoff=…`). That is the same class of
exposure: the value was single-use and 60 seconds old, but it still appeared in browser history, in `Referer`
headers and in every access log, and anything that can read a URL could collect a session with it. Closed by
Decision 12:

* the redirect now carries only the marker `sso=complete` and the sanitised `return_path`;
* the handoff is delivered as a `Set-Cookie` (`HttpOnly`, `Secure`, `Path=/api/v1/auth/sso`, `Max-Age=60`, with
  the `SameSite` value Decision 14 derives) and read by `POST /api/v1/auth/sso/handoff`, which has **no path
  parameter, no query and no body** — the published OpenAPI document for that operation has neither `parameters` nor `requestBody`, and a
  test asserts it;
* redemption requires the `tmu_sso_binding` cookie from the start of the flow, compared before consumption, so a
  copied handoff is not transferable — and a wrong-browser attempt does not burn the right browser's sign-in;
* adversarial tests cover cross-browser redemption (missing and mismatched binding), eight concurrent
  redemptions (exactly one wins), replay after success, expiry, and organisation isolation;
* a refused redemption is recorded as `identity.sso.handoff_refused` with a reason, and the route commits that
  evidence before raising — the same defect class round 1 found in the callback, applied one layer out;
* the frontend no longer parses any handoff value: it reacts to the marker, redeems with
  `credentials: "include"`, and a legacy `?sso_handoff=` URL is deliberately inert.

**Finding 5 — one setting cannot describe a two-origin deployment.** `TMU_CAT_PUBLIC_APP_BASE_URL` was the API
origin for the OIDC callback, the frontend origin for an outcome redirect, and the base of email deep links. In
the approved deployment — Cloudflare Pages for the application, Render for the API — those are three different
answers. Closed by Decision 13:

* `TMU_CAT_PUBLIC_BACKEND_ORIGIN` and `TMU_CAT_PUBLIC_FRONTEND_ORIGIN` are separate settings, independently
  validated (bare origin, https in a hardened environment, present in `TMU_CAT_CORS_ORIGINS`);
* `build_redirect_uri` uses `api_origin()` and **never** falls back to the frontend origin; outcome redirects
  use `sso_outcome_origin()` and never the API origin;
* `TMU_CAT_PUBLIC_APP_BASE_URL` remains as the single-origin fallback, so no existing deployment needs a new
  variable;
* run against `https://cat.pages.dev` (frontend) and `https://cat-api.onrender.com` (API), the split-origin
  suite asserts the callback URL, the success redirect, the refusal redirect, the provider-error redirect, the
  unchanged JSON mode, and the credentialed CORS the handoff cookie needs — plus six rejected configurations.

Strict same-origin return-path validation is unchanged by either finding: `sanitize_return_path` is applied on
the way in and again on the way out, and the only value a redirect carries besides the marker is that sanitised
path.

### Review round 3 — one finding, closed by a change of architecture rather than of code

Round 3 reported two symptoms of one cause and was right about both: `startSso()` called `requestJson()` without
`credentials: "include"`, and both SSO cookies were `SameSite=Lax` while redemption is a cross-site `fetch` POST
from `*.pages.dev` to `*.onrender.com`. The first is a one-word fix; the second is not, because no value of
`SameSite` makes a cross-site cookie safe to depend on. Both are closed:

* `startSso()` and `redeemSsoHandoff()` send `credentials: "include"` through a named constant
  (`SSO_CREDENTIALS`), and **a real-browser test proves the difference**: with it the browser stores the binding,
  without it nothing is stored — so removing it again fails a test rather than shipping.
* the cookies' `SameSite` is now derived from the deployment's *site* relationship (§2.14) instead of being
  hard-coded, the rejected pair is refused at startup, and the cross-site case requires a named opt-in.

The evidence for the second half is not an argument about browser behaviour; it is the behaviour, observed in a
real Chromium against two real HTTPS origins. §5.1 records what was measured and how to reproduce it.

### 5.1 The real-browser evidence, and how it was obtained

`TestClient` has a cookie jar and no browser in it, so it cannot answer any question this finding asks: it stores
whatever it is given, sends cookies by URL match alone, and has no notion of a site, a partition or a blocked
third-party cookie. A passing `TestClient` test therefore said nothing about the deployment. The suite in
`backend/tests/browser/` drives a real Chromium through Playwright instead, over real TLS, against two
temporary HTTPS servers that implement the *product's* cookie contract (names, `HttpOnly`, `Secure`, `Path`,
`Max-Age`, single use, binding check) — and a test asserts those constants against
`app/api/identity_sso_routes.py` so the harness cannot drift from the product.

**What was measured** (Chromium 158, headless, `--host-resolver-rules` mapping the test hostnames to loopback):

| Layout | `SameSite` | Binding stored? | Received on the cross-origin redemption `fetch`? | Journey |
| --- | --- | --- | --- | --- |
| same-site `cat.example.test` ↔ `api.cat.example.test` | `Lax` | **yes** | **yes** | start → callback → redeem **200** |
| same-site | `Strict` | yes | yes | works |
| same-site | `None` | yes | yes | works |
| cross-site `cat.example.test` ↔ `cat-api.example.net` | `Lax` | **no** — the browser drops the `Set-Cookie` | no | fails at the first hop |
| cross-site | `None; Secure` | yes | yes | works *only* where third-party cookies are permitted |

The seventeen browser tests assert, in the browser's own terms:

1. `start` establishes the binding, with `HttpOnly`, `Secure`, `SameSite=Lax` and `Path=/api/v1/auth/sso` — and
   the secret is absent from the response body;
2. the same call **without** `credentials: "include"` stores nothing (the round-3 defect, as a regression test);
3. the top-level callback navigation to the API carries the binding the browser stored, and the provider's query
   string reaches the API;
4. the callback answers with a navigation to the application carrying only `sso=complete` and a sanitised
   `return_path` — no handoff, no token, no code, no state — and sets the handoff cookie with `Max-Age=60`;
5. the redemption `fetch` from the application origin receives **both** cookies and returns 200 with the session
   token in the body; both cookies are then gone from the browser;
6. a second browser context, holding neither cookie, is refused with 410 and no token;
7. a replayed redemption has no cookie left to send, and the server's store holds nothing;
8. six independent contexts redeeming one handoff concurrently yield exactly **one** 200 and five 410s;
9. a same-site deployment needs no third-party cookie tolerance at all, because the binding is first-party;
10. a cross-site deployment with `Lax` cannot even store the binding, which is the finding, reproduced;
11. a cross-site deployment with `None` does work — and is still refused by the product without an opt-in
    (tested against `Settings` directly, including the message that names the remedy);
12. an expired/unknown handoff is refused with 410 by the browser journey;
13. a callback with no binding cookie lands the browser on the application's own login page with the fixed
    `sso_error=sso_failed`, and no handoff cookie;
14. no URL the browser navigates to, and no `Referer` the API receives, contains a handoff, token, code or state;
15. the harness's cookie contract still matches the product's constants, and the browser it ran is really there.

**Reproducing it.** The suite is skipped — with a message naming the missing piece — on a machine with no
browser, so the normal backend run is unaffected. Any Chromium works:

```bash
backend/.venv/bin/pip install -e "backend[dev]"            # pytest, etc.
cd backend && TMU_CAT_TEST_CHROMIUM=/usr/bin/chromium \
             TMU_CAT_TEST_PLAYWRIGHT_CORE=$(npm root -g) \
             python -m pytest tests/browser -v -o addopts=""
```

On a machine with neither (as in the sandbox this round was verified in), `scripts/verify_sso_browser_flow.sh
provision` fetches `playwright-core` and a headless Chromium from npm — no browser CDN — and
`scripts/build_chromium_nss.sh` builds NSS/NSPR from source, which that Chromium needs for HTTPS: without
`libsoftokn3.so` it starts, navigates to plain HTTP happily, and fails every HTTPS navigation with
`nss_error=-5925`, which looks like a Playwright crash rather than a missing library. The harness probes the
browser (`--version`) before running, so a broken environment is a **skip with the loader's own message**, never
fourteen assertion failures that read like product defects.

**Honest limit.** The third-party-cookie-blocked case is not claimed as observed: this Chromium ignores the
`--block-third-party-cookies` / `--test-third-party-cookie-phaseout` flags, so a "blocked" run would have measured
nothing. That is precisely why Decision 14 does not depend on third-party cookies at all — the same-site layout is
asserted structurally (one registrable domain for both origins) rather than by trusting a browser flag.

### Review round 4 — two evidence failures, both closed

Round 4 did not dispute the architecture; it disputed whether the code and the tests said what the prose said.

1. **The public-suffix calculation was incomplete.** The hand-maintained set listed `uk` but not `co.uk`, so
   `app.alpha.co.uk` and `api.beta.co.uk` were accepted as one site when a browser sees two. Closed by Decision 15:
   the real Public Suffix List through a pinned dependency, both sections used, no fallback heuristic, the data
   revision logged at startup, and 30 regression cases covering `co.uk`, `com.au`, `co.nz`, private hosting
   suffixes, IP literals (IPv4 and IPv6) and ordinary `.com` domains.
2. **The browser tests proved mechanics, not the product.** They drove servers written for the test, and selected
   `credentials: 'include'` themselves. Closed by §5.2: the real FastAPI app, a synthetic database, the phase's
   fake provider through the production transport seam, and the production bundle in Chromium — with a mutation
   test that removes `credentials: "include"` from the built artefact and requires the journey to break.

The second closed more than a gap in evidence. Driving the shipped path found **two product defects** that no
existing test could reach (§2.15): the `default` start route the sign-in page uses always failed, and the callback
URL registered with every provider was the JSON form, so the browser journey could never complete outside a test
that added `redirect=1` itself. Both are fixed and both now have integration and browser regressions.

### Review round 5 — one pin, one scheme, three corrections

Round 5 accepted the round-4 direction and asked for three focused corrections, all applied without expanding scope:

1. **The dependency was not reproducibly pinned.** `publicsuffixlist>=1.0.2,<2.0.0` became
   `publicsuffixlist==1.1.2.20261124`, the release the evidence was produced with, and the data file is now
   asserted by SHA-256 and rule count so a silently different list fails a test. The declared requirement is parsed
   out of `pyproject.toml` and checked for exactness, so a re-widened range cannot ship. The documented strategy
   (exact pin + reviewed bump + recorded digest and revision) is what the code and tests now do.
2. **Same-site was not schemeful.** Decision 16.
3. **Regressions for both**, and none weakened: the PSL, private-suffix, browser and mutation tests are unchanged
   and still pass; the schemeful matrix, both refusal messages, the non-hardened-environment refusal and the
   plaintext browser observation are additions.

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
* **No multi-process handoff store.** The `redirect=1` browser journey keeps its 60-second handoff in
  process-local memory (see Decision 12), so it needs sticky routing or a single API process. The JSON mode does
  not. Making the handoff shared is a deployment change, not a schema one, and it is deliberately not done
  speculatively. The handoff is now a cookie rather than a URL value, which does not change this property: the
  cookie is issued by, and redeemed at, the same API.
* **No new infrastructure for the split deployment.** `render.yaml` and `vercel.json` are untouched; the two new
  settings are documented here and validated in code, but no host, bucket, database or secret was created,
  renamed or reconfigured.

---

## 7. Deployment state

Nothing was deployed. No staging or production backend deploy, no identity provider was contacted, no tenant
directory was connected, no Cloudflare/Neon/R2/Render configuration change, `render.yaml` and `vercel.json`
untouched. No customer credential, secret, token or real address exists in this repository or in any test —
the integration suite's `FakeIdentityProvider` mints its own keys and enforces PKCE locally.

### 7.1 The hosting and DNS a split deployment requires (documented, not applied)

Decision 14 makes the site relationship a deployment requirement, so the required configuration is spelled out
here rather than left to be discovered. **None of it was applied**: no DNS record was created, no custom domain
was added, no environment variable was set on any host.

| Piece | Required | Why |
| --- | --- | --- |
| Registrable domain | one domain the organisation controls, e.g. `cat.example.org` | cookies are shared within a *site*, and a site is a registrable domain |
| Application host | `app.cat.example.org` → Cloudflare Pages, as a **custom domain** | first-party cookie context for the redemption `fetch` |
| API host | `api.cat.example.org` → Render, as a **custom domain** | first-party cookie context for `/start`, the callback and the handoff |
| DNS | `app` → Pages (`CNAME`), `api` → Render (`CNAME`), both proxied per each host's instructions | the two hostnames must resolve to the two services |
| TLS | a certificate on each host that covers its name | every cookie is `Secure`; an insecure origin stores nothing |
| `TMU_CAT_PUBLIC_FRONTEND_ORIGIN` | `https://app.cat.example.org` | outcome redirects, email deep links, and the allowed CORS origin |
| `TMU_CAT_PUBLIC_BACKEND_ORIGIN` | `https://api.cat.example.org` | the OIDC callback URL registered with the identity provider |
| `TMU_CAT_CORS_ORIGINS` | must contain `https://app.cat.example.org` | otherwise the browser refuses every credentialed `fetch` |
| `TMU_CAT_ALLOW_CROSS_SITE_SSO_COOKIES` | **leave unset** | setting it accepts the third-party-cookie dependency Decision 14 rejects |
| Sticky routing | one instance, or session affinity, on Render | the handoff store is process-local; a redemption on another instance finds nothing |

The two values that must **not** be used as the deployed pair are `*.pages.dev` and `*.onrender.com`: they are
different sites, so the application refuses to start with that pair and a test asserts it. If a deployment is
already reachable at those hostnames, that is a preview URL, not the approved deployment.

**Configuration a split deployment must set (documented, not applied).** `TMU_CAT_PUBLIC_FRONTEND_ORIGIN` (the
Pages origin), `TMU_CAT_PUBLIC_BACKEND_ORIGIN` (the Render origin) and that frontend origin in
`TMU_CAT_CORS_ORIGINS`. A single-origin deployment keeps `TMU_CAT_PUBLIC_APP_BASE_URL` alone and behaves exactly
as it did before Phase 24.

`0038` is additive and performs no backfill; there is no existing endpoint whose behaviour changes, and no
existing route guard widens. The frontend adds one route and one navigation entry, both narrower than the
administration area they sit in.
