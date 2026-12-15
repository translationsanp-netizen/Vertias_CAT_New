# Phase 39 — Stage 1: Evidence Gap Closure

**Status:** evidence review completed. The reachable document-level 409 and no-authority delivery state are captured as E02 and E01; a signing-failure screen cannot exist under the current startup validation; meaningful R04/R05 re-recordings remain blocked by the approved demo data. No claim on the website may exceed what is written here.

---

## Evidence tasks and their current disposition

| Task | Result | Why |
|---|---|---|
| Capture the 409 immutability rejection | **Captured as E02 (document-level)** | The acknowledged-document edit attempt shows the HTTP 409 diagnostic and controlled-revision recovery instruction. The package-level edit path has no UI affordance. |
| Capture the signing failure with no key | **Cannot be captured as a screen — the application refuses to start** | See §1. The failure never renders; `/verify` documents this startup behaviour instead. |
| Capture the no-authority delivery state | **Captured as E01** | The client handover view states the delivery is unsigned and instructs the recipient to verify through another channel. |
| Re-record R04 (QA) | **Blocked by demo data** | No open finding can be resolved without mutating the seeded state the stills depend on. See §3. |
| Re-record R05 (review) | **Blocked by demo data** | The only document in review is already approved. See §3. |

---

## 1. The signing failure cannot be photographed, because it cannot happen

This is the most important finding in Stage 1, and it changes the `/verify` page.

The brief asks for two things: that signing **fails closed** when a key is required but absent, and
that `/verify` documents *failure behaviour accurately*. Both are true. But the shape of the failure is
not a failed delivery — **it is a refusal to start.**

There are two configuration states an operator can reach:

**(a) `policy = required`, no signing key configured.** The settings model rejects this at construction
time:

```
TMU_CAT_DELIVERY_ATTESTATION_POLICY='required' needs a configured signing key;
refusing to start in a state where every delivery would fail closed.
```

Verified directly. The process does not start, so no delivery is ever attempted and there is nothing to
photograph. This is the strongest possible form of fail-closed — it fails *before* the state in which a
delivery could go out unsigned — but it means the "signing failure screen" does not exist.

**(b) `policy = required`, a retained **public** key but no private seed.** This is the state that looks
like it should reach the runtime guard: verification material exists, signing material does not. I
tested it, and it also refuses to start, because the startup validator requires `configured`
(private signing keys), not merely a public registry.

**Consequence: the runtime `DELIVERY_SIGNING_FAILED` branch in `delivery_service` is unreachable in
practice.** It is defensive depth — a second lock behind a door that cannot open. It is correct to have;
it is not demonstrable.

### What this means for `/verify`

`/verify` must **not** show a screenshot of a failed signing, because one cannot exist. It must describe
the two real outcomes, which are:

1. **An installation with no signing authority never signs, and says so on every delivery.** Verified:
   the client-facing block returns `signature_status: "unavailable"`, `reason_code:
   "no_signing_key_configured"`, with the text *"This workspace has no delivery signing authority
   configured, so this delivery was not signed. Treat the archive as unauthenticated and verify it
   through another channel."* **This is capturable** — it is a real screen in a real configuration.
2. **An installation configured to require signing but without a key will not start at all.** Stated as
   a fact about deployment, with the exact error text.

That is a more honest and more interesting page than a screenshot of an error toast would have been.

---

## 2. The 409 immutability rejection

Two distinct guards produce `DELIVERY_IMMUTABLE_STATE` with HTTP 409:

**(a) Package-level** — editing an acknowledged package. Verified live:

```
HTTP 409
{"error_code":"DELIVERY_IMMUTABLE_STATE",
 "stage":"delivery_package",
 "message":"Package 'DLV-2026-0001' is 'acknowledged' and can no longer be edited.",
 "retryable":false,
 "recovery_hint":"...",
 "diagnostics":{}}
```

**Not capturable through the UI.** The delivery view does not render an edit control on an immutable
package at all — it hides the affordance rather than letting the user attempt it. That is defensible
product design (do not offer what cannot succeed) but it means there is no screen where a package edit
is refused.

**(b) Document-level** — editing a segment of a delivered or acknowledged document. This *is*
user-reachable: an operator can open the CAT editor on an acknowledged document and attempt an edit.
The guard raises 409 with a message naming the document, version and workflow status, plus a
`recovery_hint` pointing at `reopen-revision`, and records diagnostics `{document_id, workflow_status}`.

**Captured as E02** at `frontend/public/product/e02-immutability-refusal.png` and retained in the Phase 38 evidence set. It shows the editor, the attempted edit, the 409 refusal and the controlled-revision recovery path.

---

## 3. Why R04 and R05 cannot be re-recorded without breaking the stills

Both recordings need a *state change* to be meaningful, and the demonstration dataset is deliberately
held at a state the screenshots depend on.

**R05 (review).** C09 shows a document whose latest decision is
*"approved by Priya Raman — Linguistic review complete; terminology verified"* and others at
"Awaiting sign-off". To record a reviewer actually recording a decision, the reviewer must decide a
document that is currently awaiting one. That mutates the queue C09 depicts and invalidates the still
the homepage is going to use.

**R04 (QA).** C10 shows 4 open warnings and 0 blocking. To record a finding being resolved, a warning
must be addressed — which changes the finding list C10 depicts, and (if it is the terminology finding)
requires editing a delivered segment.

### The three ways out, and the recommendation

1. **Seed a second document dedicated to the recording.** Add a document to the scenario that exists
   only to be reviewed and only to have its findings resolved, never photographed. This preserves every
   existing still and lets both recordings show a complete loop.
   **This is the recommendation.** It is a seeder change, not a product change, and it keeps the demo
   reproducible.
2. **Re-run the seeder between the still pass and the recording pass.** Cheap, but the recording then
   does not correspond to the same dataset the stills came from, which weakens the "one dataset, every
   artifact" property the capture index currently holds.
3. **Record against a scratch copy of the database.** Same objection as (2), plus the recording would
   show documents the written manifest does not describe.

**Nothing has been recorded for R04/R05 yet. The previous versions remain in the package and are
correctly captioned as not showing a completed decision or a resolved finding.** They must not be
upgraded in description without new footage.

---

## 4. What Stage 1 has therefore produced

**Evidence gained:** the exact 409 diagnostics at both levels; E02, the document-level 409 refusal screen; E01, the no-authority client-facing state; proof that `policy=required` without a key refuses to boot; proof that a retained public key does not substitute for a private seed.

**Evidence still missing, with the precise reason:**

- A signing-failure screen: impossible because required signing without a key prevents startup.
- A meaningful R05 (blocked on a second reviewable document).
- A meaningful R04 (blocked on a second document with resolvable findings).

**Correction issued to the Phase 38 report.** That report said the signing failure was "verified
directly — with no keyring configured, the signing call raises `DELIVERY_SIGNING_FAILED`." That is true
of the function in isolation but misleading about the system: at that configuration the application
refuses to start, so the call is not reachable in a running installation. The corrected statement is in
this document and supersedes it.

---

## 5. What the website may now claim

| Claim | Allowed | Basis |
|---|---|---|
| Deliveries can be signed and independently verified | **Yes** | C17, live attestation, public-key endpoint |
| Every package records a per-file SHA-256 and an archive hash | **Yes** | C16 |
| Acknowledged deliveries refuse further edits | **Yes** | live 409 and captured document-level refusal E02 |
| An installation with no signing authority never signs, and tells the recipient | **Yes** | captured client-facing state E01 with `no_signing_key_configured` |
| Requiring signing without a key stops the platform from starting | **Yes** | verified settings rejection |
| "Every delivery is automatically signed" | **No** | signing is conditional |
| "The platform shows an error when signing fails" | **No** | it does not reach that state |
| QA findings are computed from governed terminology | **Yes** | C10 |
| A reviewer records a decision that gates delivery | **Yes** | C09 |
