# 11 — Trust and credibility strategy

## 1. The problem stated precisely

`01` §3 established that trust devices rank by cost and power:

1. Certification badges (ISO 27001, SOC 2) — **unavailable**
2. Analyst/award badges — **unavailable**
3. Customer logos — **unavailable**
4. Scale counters — **unavailable**
5. Named testimonials — **unavailable**
6. **Mechanism evidence** — **the only available axis, and unoccupied by every competitor**

VeritasCAT therefore cannot run the market's trust playbook at all. This is not a temporary marketing inconvenience to
be papered over with confident copy; it is the constraint that determines the entire trust strategy.

**Two failure modes to avoid, both common in this situation:**
- **Compensating with adjectives** ("enterprise-grade", "bank-level security", "trusted by leading organisations") —
  reads as dishonest to precisely the buyer who is checking.
- **Going silent** on security and compliance because nothing can be claimed — which reads as evasive, and stalls
  procurement.

---

## 2. The strategy: replace assertion with verifiable mechanism

> **Don't tell the buyer you are trustworthy. Give them something they can check, and tell them plainly what you
> cannot show them yet.**

Three components, in order of importance:

### 2.1 Evidence, not assurance

Every trust claim on the site must be either (a) mechanically verifiable by the reader, or (b) explicitly marked as a
limitation. Examples:

| Instead of | Write | Because |
|---|---|---|
| "Auditable delivery" | "Every delivery is signed; the client verifies it against a published key" | The reader can run the procedure |
| "Enterprise-grade security" | "OIDC SSO, SCIM 2.0, TOTP MFA, six enforced roles, tenant isolation in the database" | Each item is checkable in evaluation |
| "Quality assured" | "Evaluations are recorded against a versioned MQM framework with a definition digest, adjudicated, and reported with Cohen's κ" | The artefact is inspectable |
| "Trusted by leading organisations" | *(omit entirely)* | No reference exists |
| "ISO 27001 certified" | **Never write this.** Instead: "We hold no SOC 2 or ISO 27001 attestation and do not claim one." | It is true, and it is memorable |

### 2.2 Candour as a differentiator

Publishing what you do not claim is, in this market, **the single most unusual trust move available**. Every
competitor's site is an accumulation of claims; a page that enumerates absences is instantly distinguishable and
verifiable ("they said they have no certification — and they don't").

This must be executed carefully:
- It belongs on `/evidence` and `/security`, **not** in the hero.
- It must be factual, not performative self-deprecation.
- It must be dated and maintained, because a stale absence page becomes a false claim in the other direction.

### 2.3 A published capability register

The public version of [`04`](04-veritascat-capability-evidence.md): capability, status (implemented / available on
configuration / partial), how it is verified, current limitations. **No planned or unverified capability appears.**

This is the trust asset that scales. It answers a technical evaluator faster than a sales call, it cannot be copied
without the copier publishing their own gaps, and it disciplines the company's own marketing permanently — because
any new claim must first earn a register row.

---

## 3. What can be said accurately — security and governance

Mapped to `04`. Each line is safe to publish **exactly as phrased**.

| Area | Publishable statement | Do not say |
|---|---|---|
| Authentication | "Passwords are stored hashed. Sessions are server-validated and revocable." | "bank-grade", algorithm names, iteration counts |
| MFA | "TOTP multi-factor authentication with recovery codes, enforceable per organisation." | FIDO2, WebAuthn, biometrics, "military-grade" |
| SSO | "OIDC single sign-on, configured per tenant." | Named IdPs as supported, "works with Okta out of the box" |
| Provisioning | "SCIM 2.0 provisioning with tenant-scoped bearer credentials." | "Certified SCIM implementation" |
| Authorisation | "Six fixed roles — platform admin, admin, project manager, translator, reviewer, client — enforced in the application and in the database." | "unlimited custom roles", "RBAC/ABAC engine" |
| Tenancy | "Tenant isolation is enforced at the database layer, not only in application code." | "defence-in-depth certified", "complete isolation guarantee" |
| Auditability | "Workflow transitions are recorded. Deliveries carry a signed attestation with a published verification key." | "full audit logging" (there is no general audit-log product — see `04` §5 "C") |
| API security | "Scoped API credentials, idempotent writes, rate limiting, signed webhooks with retry and a dead-letter path." | Published rate limits, uptime figures |
| Delivery integrity | "Signed and verifiable with the published key." | Non-repudiation, eIDAS/qualified signature, archival guarantee |
| Incident response | **Nothing yet.** | Any incident-response claim without a documented runbook published |
| Data location | **Nothing.** | "GDPR compliant", "EU data residency", "data stays in your region", DPA availability |

---

## 4. The compliance statement — exact recommended wording

This paragraph is the highest-risk text on the site. Recommended wording, to be used on `/security` and `/evidence`:

> **What we do not claim.** VeritasCAT holds no SOC 2, ISO 27001 or equivalent attestation, and no independent security
> certification. We do not claim GDPR certification, a specific data-residency guarantee, or a contractual uptime SLA.
> Where the platform relies on a third-party service — for example the machine-translation provider an organisation
> configures — that relationship is governed by the organisation's own agreement with that provider.
>
> What we can show you is the mechanism: authentication and authorisation, tenant isolation, the API security model,
> and a delivery attestation your client can verify independently. The capability register lists what is implemented
> and what is not.

**Why this wording works**: it states the absence once, without apology; it pre-empts the four questions procurement
always asks; it redirects to the mechanism; and it is short enough to be read.

**Why it must not be softened**: the moment it becomes "certification in progress" or "SOC 2 planned", it becomes a
claim about the future that a buyer will hold you to — and it drifts toward the invented-compliance position the brief
explicitly forbids.

---

## 5. Trust architecture by page

| Page | Trust job | Key element |
|---|---|---|
| `/home` | Establish that this vendor argues with mechanisms | The evidence-chain strip (S2) + limits section (S8) |
| `/platform/verifiable-delivery` | **Prove the differentiation** | The numbered verification procedure |
| `/platform/linguistic-quality` | Prove quality is a method, not a slogan | Framework digest, adjudication record, κ |
| `/security` | Clear procurement without overclaiming | The compliance statement (§4) |
| `/evidence` | Publish the register and the absences | Capability table + dated change log |
| `/solutions/institutional` | Survive an auditor's reading | Limits stated early, not buried |
| `/about` | Explain why the product exists | Honest build rationale; no invented history |

---

## 6. Trust assets to build, in order

| # | Asset | Effort | Impact |
|---|---|---|---|
| 1 | **Public capability register** (`/evidence`) | Content discipline | Very high |
| 2 | **Verification procedure page** | Content | Very high — it is the product's differentiator made concrete |
| 3 | **MQM methodology page** (framework, severity, adjudication, κ) | Content | High — scarce, authoritative, linkable |
| 4 | **Security questionnaire pack** (self-attested, explicitly not certified) | Weeks | High at procurement — unblocks deals |
| 5 | **Public verification tool** (paste an attestation → verdict) | Small build | Very high later; needs D1 hardened for public exposure |
| 6 | **Dated changelog for the register** | Discipline | Medium — proves the register is maintained |
| 7 | **Design-partner references** | Sales | Highest later; requires actual partners |
| 8 | **SOC 2 Type 1 → Type 2** | Months, cost | Necessary eventually; must not be promised now |

---

## 7. Honest assessment of the risk

**The trust strategy has one significant weakness, and it should be stated plainly to the owner:**

> A buyer who requires certification *before* a technical evaluation will not proceed, no matter how good the
> mechanism evidence is. That buyer is a real share of the institutional market — particularly in government and
> regulated finance — and VeritasCAT will lose those deals until an attestation exists.

The strategy does not solve that problem. It mitigates it in three ways:
1. It wins the deals where the buyer evaluates technology first and compliance second (common in LSPs).
2. It gives the *technical* evaluator something to advocate with internally, which is often what carries a deal past
   the compliance gate ("their mechanism is better documented than the incumbent's").
3. It builds the evidence culture that makes a future SOC 2 audit cheaper and faster.

**What it must never do** is imply a certification exists or is imminent. That single temptation would convert a
credibility advantage into a liability, and it is the most likely way this strategy gets ruined by a well-meaning copy
edit. The `content-to-evidence-matrix` in `frontend/docs/phase26/` exists to prevent exactly that, and should be kept
alive and extended with the `/evidence` register.

**Confidence**: high that the mechanism evidence is real and unique (verified in `04` and `03`). High that candour is
the correct response to the constraint. **Medium** on whether buyers weight mechanism evidence heavily enough to
overcome the missing certification — that is the commercial bet, and it can only be settled by conversations.
