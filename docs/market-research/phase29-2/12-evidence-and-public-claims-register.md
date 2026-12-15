# 12 — Evidence and Public-Claims Register

**Research date:** 2026-12-03.

Purpose: every claim the business might make publicly, with its evidence class and permitted wording.
**Nothing here is approved for publication.** Owner approval is required before any of it goes live.

## 1. Evidence classes used

| Class | Meaning |
|---|---|
| **V** | Verified in code or in a reviewed primary document, reproducible |
| **O** | Owner-supplied, not independently verified |
| **I** | Inferred from business logic; plausible but unproven |
| **X** | Not established; must not be claimed |

## 2. Claims that may be made (class V)

| Claim | Evidence | Permitted wording |
|---|---|---|
| VeritasCAT is translation technology used by ANP/TMU | Code + repo history | "developed by the Translation Management Unit of Afghan Notary Public" |
| The platform supports CAT editing, translation memory, terminology | `backend/app/`, models, filters | "CAT and translation-management software" |
| The platform supports workflow, review and quality evaluation | Phases 17, 21 | "workflow, review and quality evaluation" |
| The platform is multi-tenant with isolated customer data | `Organisation`, SQL scoping, isolation tests | "customer data is isolated by organisation" — **not** "enterprise-grade multi-tenancy" |
| 25+ file formats are supported | `filters/detector.py`, AST-verified | "supports XLIFF and 25 file formats" (exact count verified) |
| Reporting in 3 formats, 5 report kinds | `reporting/catalogue.py` | "reports in JSON, CSV and PDF" |
| SSO and SCIM are supported | Phase 24 code | "supports SSO and SCIM provisioning" — **not** "works with Okta out of the box" |
| The platform produces signed delivery attestations | Ed25519, 4 states, tested | **Internal use only.** Do not market: 0/16 buyers requested it |

## 3. Claims requiring qualification (class O or partial)

| Claim | Status | Required qualifier |
|---|---|---|
| "More than 2,000 linguists, specialists, proofreaders, revisers and QA professionals" | **O — owner-supplied** | See §4. **Not publishable until §4 is satisfied.** |
| "Professional network covering many language pairs" | **O** | "language coverage confirmed at quotation" — never a published count |
| "Certified / official translation available" | **O / conditional** | "where legally authorised and applicable" — **every single time** |
| "Legal and notarial translation" | **O / conditional** | Scoped to jurisdictions where authority is lawfully held |
| "Medical / technical translation" | **O** | "subject to specialist availability for the language pair" |
| "Interpretation / transcription" | **O, unverified** | **Do not publish** until capacity is confirmed |
| "Enterprise solutions available" | **I** | "discussed individually" — no package, no SLA, no tier name |
| "Subscription software" | **V for capability, X for mechanism** | "subscription-based" is defensible as a *model*; do not publish prices or a signup flow |

## 4. The 2,000+ network figure — publication gate

The brief is explicit: do not claim every person is active, available, registered on VeritasCAT,
individually verified, or currently engaged. The figure is owner-supplied.

**Conditions that must all be met before the figure appears publicly:**

1. **A written definition** of who is counted — is it a signed agreement, a completed project, a
   directory entry, a contact? A number without a definition is not a claim, it is a boast.
2. **A record supporting the count** — a list, a database, contracts, or project records. Currently no
   such record exists in the system (`11` §5: no linguist records at all).
3. **A dated snapshot** with a stated as-of date, and a cadence for keeping it current.
4. **A qualifier in the same sentence** distinguishing the total from those currently active or
   available.
5. **Owner sign-off** on the exact wording.

**Recommended interim wording, if any figure is used at all:**
> "TMU coordinates a professional network of linguists, revisers and specialists." — no number.

This is weaker but true, and it cannot be contradicted by a customer who asks for the list.

## 5. Prohibited claims (class X)

Absolute prohibitions, consistent with the standing list. Each would be a misrepresentation.

| Prohibited | Why |
|---|---|
| Any ISO certification (17100, 9001, 27001), SOC 2, or "certified" quality/accreditation status | Unearned. Barred. |
| Any uptime SLA or availability percentage | Barred; no such commitment is offered or measurable |
| "Guaranteed" accuracy, turnaround, or delivery | No guarantee exists; Phase 29.1 shows buyers deduct payment for failures |
| Any translation accuracy percentage or benchmark | No reliable evidence exists |
| Customer logos, testimonials, case studies, "trusted by" | None verified |
| Adoption statistics, user counts, project counts | None verified |
| "Used by X organizations" | Not established |
| Any claim that network members are VeritasCAT users | False by design (`02` Rule 1) |
| Any competitor comparison or "better than X" | No competitor product was tested |
| "Qualified electronic signature", legal non-repudiation, eIDAS compliance | Barred |
| FIDO2 / WebAuthn claims | Barred |
| "Out-of-the-box Okta / Microsoft Entra integration" | Unverified; barred |
| Invented SDK, marketplace, or connector counts | Barred |
| "GDPR certified" | Certification does not exist; barred |
| Any price, "from £X", or tier price | Owner decision, not yet made (`09`) |
| "Freelance marketplace" framing or ability to hire individuals | Contradicts the business model |
| Active scheduled jobs, SMTP, automated operations described as running | Not established |

## 6. Claims about the platform's evidence capability — handle with care

This is the subtlest area in the register. Three claims are technically true and commercially misleading:

| True statement | Why it must not be marketed as-is |
|---|---|
| "Produces cryptographically signed delivery attestations" | True and tested, but **0 of 16 reviewed procurements requested it**. Marketing it invites "who requires this?" and there is no answer from buyer evidence. |
| "MQM quality framework with adjudication" | True, but 0/16 buyers named MQM and buyers bring their own rubrics. Marketing it as buyer-facing overstates its market relevance. |
| "Separation of duties enforced" | True, but it enforces **permission**, not **qualification**. Do not let it imply "we verify your revisers are qualified." |

**Permitted framing for all three:** describe them as quality and governance capabilities of the
platform, without asserting that buyers require them.

## 7. Register maintenance

- Any new public claim must be added here with a class before publication.
- Class **O** claims require owner sign-off on exact wording.
- Class **X** claims must be removed on sight, wherever they appear.
- This register covers marketing copy, website text, sales decks, proposal boilerplate, and tender
  responses. It does not replace legal review of contracts.

## 8. Relationship to prior evidence registers

`phase29-1/` established the procurement evidence base (16 tenders) and the discipline of separating
what buyers stated from what was inferred. This register inherits that discipline and adds the
organizational dimension: claims about **who the business is**, not only about **what the software
does**. The two failure modes are different, and a business can be accurate about its software while
overstating its workforce.
