# Phase 26 — Content-to-evidence matrix

Every capability claim on the public website, with the implemented code that supports it, the status of that
verification, and the limits on how it may be worded.

**How to read this.** A claim may appear on the site only if it has a row here with status **Verified** or
**Verified (scoped)**. *Scoped* means the capability exists but the site must not generalise it — no volume, accuracy,
uptime, language-count, customer-count or certification claims are derived from it. Rows marked **Not claimed**
record deliberate absences so a future edit does not reintroduce them by accident.

Verification method was reading the referenced files on
`arena/f493b945-vertias-cat-new` and counting the registered values directly, not trusting a summary. Where a claim
was checked by a test, the test is named.

---

## 1. Platform capabilities

| # | Claim as published | Implemented feature / code area | Status | Wording limits |
|---|---|---|---|---|
| 1 | Translation of **25 document and resource formats** | `backend/app/filters/detector.py` → `SUPPORTED_DOCUMENT_FORMATS`, counted: docx, xlsx, pptx, html, xml, md, json, pdf, idml, xliff, yaml, po, pot, resx, android_resources, apple_strings, apple_stringsdict, xcstrings, sdlxliff, mqxliff, mxliff, txlf, xliff2, xliff21, xliff22 = **25** | Verified | The number is exact and countable from one tuple. Never write "70+ formats", "all formats", or "any format". Do not imply every format round-trips identically — PDF is parse-oriented. |
| 2 | CAT editing: segment-level work with tags, revisions, review | `frontend/src/features/editor/*`, `backend/app/api/segment_routes.py`, revision-aware segment writes | Verified | Describe editing as **in-browser segment editing**. Do not claim offline editing, plugin parity with a desktop CAT tool, or machine-translation quality. |
| 3 | Translation memory reuse across projects | `backend/app/services/tm_service.py`, org-scoped TM | Verified | "Reuse is measured before you pay for the words" refers to match leverage being computed and shown. It is **not** a claim about cost savings achieved, and must never be paired with a percentage saving. |
| 4 | Terminology: per-locale termbase concepts | `backend/app/services/term_service.py`, termbase concepts keyed per locale | Verified | Do not claim a specific glossary size or "standard" termbase content. |
| 5 | Linguistic quality: versioned MQM frameworks, scoring profiles, adjudication, inter-rater agreement | `backend/app/mqm/framework.py` (`definition_digest`, `normalize_framework_definition`), `mqm/scoring.py` (`normalize_scoring_definition`, `default_scoring_definition`), `mqm/agreement.py` (`AgreementResult`, `_rating_key`), `backend/app/api/quality_routes.py` (adjudication) | Verified | MQM is a **method** the platform implements, not a certification. Never claim "MQM-certified" or publish an accuracy/quality score benchmark. Agreement is computed from reviewer ratings; no inter-rater reliability threshold is claimed. |
| 6 | Workflow: templates, instances, recorded state transitions | `backend/app/services/workflow_service.py` | Verified | "Every stage transition is written down" is supported by recorded transitions. Do not claim automated routing optimisation or SLAs beyond what row 10 allows. |
| 7 | Delivery: package assembly and a **signed attestation** with a published verification key | `backend/app/services/delivery_attestation_service.py` (`public_key_url` on `/api/v1/handover/deliveries/{id}/attestation/public-key`, `trusted_keys=keyring.public_keys`) | Verified (scoped) | Say "signed" and "verifiable with the published key". Do **not** claim legal non-repudiation, eIDAS/qualified signatures, or long-term archival guarantees. |
| 8 | Reporting: reproducible report snapshots and a subscription execution ledger | `backend/app/services/reporting_service.py`, `backend/app/api_platform/*` | Verified | Do not publish sample dashboard metrics as achieved results. The only numbers on the site are synthetic, labelled illustrations. |
| 9 | Six roles: `platform_admin`, `admin`, `pm`, `translator`, `reviewer`, `client` | Role constants in the application, enforced in service and database layers | Verified | Name the roles, do not describe them as "unlimited custom roles". |
| 10 | SLA tracking and escalation | `backend/app/services/sla_service.py` | Verified (scoped) | Internal SLA tracking of work items only. This is **not** a contractual uptime SLA and must never be presented as one. |
| 11 | TOTP multi-factor authentication, recovery codes, per-organisation MFA policy | `backend/app/services/mfa_service.py` | Verified | Say "TOTP". Do not claim FIDO2/WebAuthn, biometrics, or "military-grade". |
| 12 | OIDC single sign-on and SCIM provisioning | `backend/app/api/identity_sso_routes.py`, `backend/app/api/scim_routes.py` | Verified (scoped) | The **mechanism** is implemented. No named IdP partnership is claimed (see §3). |
| 13 | API credentials with closed scopes, idempotency, rate limiting, signed webhooks with retry and dead-letter | `backend/app/api_platform/*` | Verified | Do not advertise published rate-limit numbers or an uptime figure. |
| 14 | Tenant-scoped access enforced in the database | Row-level tenancy in the persistence layer, plus application-layer scoping | Verified (scoped) | "Enforced in the database" was checked and is accurate for tenant scoping. Do not extend that sentence to every table or claim it is a complete defence-in-depth certification. |

## 2. Security wording

| Claim as published | Evidence | Status | Limits |
|---|---|---|---|
| Passwords are stored hashed | Password hashing in the identity service | Verified | Do not name the algorithm, iteration count, or cost parameter — that is operational detail, not marketing copy. |
| Session tokens are server-validated and revocable | Session store + `set_session_actor`; 401 on revocation | Verified | Do not claim "stateless", "zero-trust", "bank-grade". |
| Multi-factor authentication is available and can be required per organisation | `mfa_service.py` | Verified | — |
| Access is scoped by organisation and role, in the application and in the database | See §1 row 14 | Verified (scoped) | — |
| **No certification is claimed** | No SOC 2 / ISO 27001 / similar attestation exists in the repository or in the delivery evidence | Verified **as an absence** | The site states that no attestation is currently published and makes no certification claim. This sentence must stay. Never add a badge, logo, "in progress", or target date without written owner approval and an actual report. |
| No GDPR / data-residency claim | Data location depends on deployment, which this phase does not control | **Not claimed** | Do not write "GDPR compliant", "EU data residency", "data stays in your region", or a DPA availability statement. Requires a legal decision, not an engineering one. |

## 3. Deliberately not claimed

Recorded so the next editor does not "improve" the copy by adding them.

| Category | Why it is absent |
|---|---|
| Customer names, logos, testimonials, case studies | No approved customers exist for public attribution. The site contains none. |
| User counts, project counts, words processed, volume figures | No verified telemetry; any number would be invented. |
| Accuracy, quality-score or benchmark statistics | No published benchmark exists. The MQM feature is a method, not a measured result. |
| Uptime, availability percentage, or contractual SLA | Where the platform runs is a deployment decision. Row 10's SLA tracking is internal. |
| Pricing, plans, quotes | Commercial decision outside this phase. `/contact` explicitly states pricing is not published. |
| SOC 2, ISO 27001, HIPAA, FedRAMP, PCI, GDPR certification | No attestation exists. See §2. |
| Language-coverage counts ("supports 120 languages") | Coverage depends on configuration and MT provider, neither of which is a public fact. |
| Third-party integration partnerships, marketplace listings, or "official" connectors | No partnership is signed. `/integrations` describes **protocols implemented** (REST, webhooks, OIDC, SCIM) and labels providers as configurable, not partnered. |
| AI capability promises ("human-level", "GPT-powered accuracy") | No claim about model performance is made. MT providers are described as pluggable. |
| Company history, founding date, headcount, offices, leadership bios, credentials | No verified company facts were supplied. `/about` describes the product's design intent only and marks company detail as pending. |
| Awards, analyst recognition, "Gartner", "leader" | None exist. `Gartner` is on the automated forbidden-claims list. |

## 4. Pre-launch placeholders (not claims)

| Location | What it says | Publication requirement |
|---|---|---|
| `/contact` | Pre-launch notice; no working form, no email address invented | An approved submission backend or a monitored mailbox must be provided before launch. No form is rendered, so nothing can silently fail. |
| `/legal/privacy`, `/legal/terms` | Marked **pre-launch draft — not reviewed, not effective** | Legal review and an effective date are required. The pages deliberately avoid inventing a policy, a retention period, a jurisdiction, or a contact address. |
| Site-wide footer | Pre-launch status line (`footer-pre-launch-status`) | Removed at launch. |
| `/about` | Company detail marked as pending | Verified company facts required before adding any. |

## 5. How this is enforced

`frontend/src/test/phase26_public_website_ui.test.tsx` → *Phase 26 content honesty* fails the build if an invented
proof point appears on any route, and asserts the two honest sentences on `/security` are still present. The guard
covers: "trusted by *n*", customer/client/user/enterprise counts, SOC 2 / ISO 27001 certified-compliant-type wording,
"GDPR certified", "99.x% uptime", "award-winning", "Gartner", "trusted by <Capitalised>".

Because that guard is a keyword net, not a proof, this document remains the authority: **adding a claim means adding a
row here with a file path, or not adding the claim.**
