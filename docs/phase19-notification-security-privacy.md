# Notification delivery — security & privacy (Phase 19)

This note states exactly what a notification may contain, who may see or change what, and which
guarantees are enforced in code (with the tests that pin them) rather than promised in prose.

---

## 1. Content boundary

| Allowed | Never allowed |
| --- | --- |
| Project name, stage name, workflow state, project/instance ids | Source text, target text, segment text |
| Escalation trigger, severity, level, SLA timestamps | Document content, file names of confidential documents, rendered artifacts |
| The authenticated platform link (`/workflows/instances/<id>`, `/notifications`, …) | Content in the email subject, body, Message-ID, or any DB column |
| A sanitised error class (`smtp_recipient_refused`, `smtp_sender_refused`, `smtp_temporary_failure`, `smtp_acceptance_unconfirmed`, …) | SMTP server responses, envelopes, banners, recipient addresses, credentials |

Enforcement:

* `emit_org_notification()` only ever receives copy written by the platform's own services.
* The template layer is a **strict allowlist**: `ALLOWED_CONTEXT_KEYS` names every field a renderer may
  receive (category label, bounded state names, timestamps, display name, absolute links) and anything
  else is refused with `TemplateContextRefused`. The historic key blocklist remains as an explicit,
  separately-tested refusal (`body`, `summary`, `source_text`, …), but it is no longer the guard: a
  blocklist can only reject the names somebody remembered.
* The worker **does not forward notification text at all**. `_template_context()` no longer reads
  `notifications.title` or `notifications.body`, and digest items may carry a category label only. This
  is the fix for the review finding that `notification.body` was mapped to a template `summary` and
  rendered: producer-supplied free text is precisely the route a confidential source/target string would
  take (`test_generic_email_never_carries_notification_text`,
  `test_security_email_never_carries_notification_text`,
  `test_worker_forwards_no_free_text_into_the_template_context`).
* Subjects are stripped of CR/LF, and a link that is not absolute `http(s)` is dropped rather than
  embedded (header-injection and `javascript:` defence).
* The delivery ledger stores `template_key`/`template_version`, never the message body.
* Only the **class** of an SMTP reply is retained, never its text: the `MAIL`/`RCPT`/`DATA` reply
  bodies are inspected to choose a class and are then dropped, so a server banner or an address echoed
  in a refusal cannot reach the database, the API or the logs
  (`test_smtp_failures_are_classified_without_echoing_the_server`,
  `test_temporary_mail_refusal_is_retryable_and_never_reaches_data`).

## 2. Who may do what

| Capability | Roles |
| --- | --- |
| Read own notifications and own delivery state | `translator`, `reviewer`, `pm`, `admin`, `platform_admin` |
| Change own preferences | same internal roles; **never** `client` |
| Read the organisation delivery ledger and attempt history | `admin`, `pm` |
| Re-queue a failed delivery (audited, written reason) | `admin`, `platform_admin` (not `pm`) |
| Resolve an unconfirmed (`unknown`) delivery (audited, written reason) | `admin`, `platform_admin` (not `pm`) |
| Configure SMTP | deployment operator (environment access), outside the application |

`client` accounts are refused by **every** Phase 19 service entry point with `403 AUTHORIZATION_DENIED`,
even though the client-portal path boundary already allows `/api/v1/notifications*` for the Phase 17
in-app surface. Client recipients also never get an email delivery row: `enqueue_notification_deliveries`
only creates one for `EMAIL_ELIGIBLE_ROLES`. Email can therefore never become a side channel around
handover, download, QA or delivery authorisation.

## 3. Tenant and ownership isolation

* Every query in `notification_service` filters on `actor.organisation_id`.
* A user reads only rows whose `recipient_user_id` equals their own; "another user's notification" and
  "does not exist" return the same `404`, so ids cannot be probed.
* The worker re-verifies the binding before sending: delivery, notification and user must agree on
  **both** organisation and recipient, the recipient must be active and role-eligible. A mismatch is a
  terminal failure with a sanitised class (`recipient_org_mismatch`, `notification_recipient_mismatch`,
  …), never a send.
* Because the delivery row stores a **user id** and not an address, and because the address is read from
  the user record at send time, "recipient substitution" has no representation to exploit.

## 4. Credentials and secrets

* SMTP credentials exist only in the process environment. They are never written to the database,
  never returned by an API, and never logged.
* The health endpoint reports booleans plus a fixed note (`configured`, `available`, `tls`,
  `from_address_configured`) — never the host, the username or the password.
* Transport failures log `error_class` and the *masked* recipient (`t***@domain`), never the address,
  the server banner or the credential. A unit test asserts a deliberately credential-bearing
  `SMTPAuthenticationError` does not leak any of them into the log, the result, or the exception path.
* No password reset token, MFA secret, session token or API key is ever placed in a notification.

## 5. Mandatory and urgent categories

* `security` (account, session, administrative security events) is **mandatory**: the API refuses an
  attempt to disable it and the resolver ignores any stored override, so a hand-edited row cannot
  silence it.
* `sla_warning`, `sla_overdue`, `escalation`, `escalation_update`, `security` are **urgent** and are
  never held for a digest. A user who chooses "daily digest" still gets urgent alerts immediately.
* Preferences never *create* a notification: they only decide whether a delivery of an already-written
  notification happens on a channel. Suppressing a channel cannot suppress the audit trail or the
  authoritative `notifications` row.

## 6. Auditability

| Action | Audit event | Payload |
| --- | --- | --- |
| Preference change | `notification.preferences_updated` | before/after state, optional written reason |
| Administrative re-queue | `notification.delivery_retried` | reason, previous status, previous error class |
| Escalation raised / acknowledged / resolved | Phase 18 events (unchanged) | — |

Attempt history (`notification_delivery_attempts`) is append-only: the application only inserts. A
disputed send can therefore be reconstructed — which channel, which attempt, which outcome, which
sanitised class — without storing any content.

## 7. What is deliberately *not* claimed

* **Not** that email is operational. It is configuration-dependent until an authorised operator
  configures a real provider and observes an accepted message in a completed run.
* **Not** that a scheduler exists. The platform runs no scheduler; the console says so explicitly.
* **Not** end-to-end encryption of email. Transport security is TLS to the provider; what the provider
  or the recipient's mailbox does afterwards is outside this platform's control, which is why only
  metadata and an authenticated link are ever sent.
* **Not** read receipts. `delivered` means "the mail server accepted it", nothing more.
