# 07 — VeritasCAT Capability Gap Analysis

**Research date:** 2026-12-03. Every capability claim below was checked against the code in this
repository; none is taken from a document, a roadmap, or a prior phase's statement.

## 1. Classification scheme

Each requirement area is classified **twice**, because they answer different questions and conflating
them is how products get built for requirements nobody has:

- **Capability state** — does VeritasCAT support this today, verified in code?
  `Directly supported` · `Partially supported` · `Not supported` ·
  `Operationally inactive / configuration-dependent` · `Unverified`
- **Demand state** — do buyers in the 16-tender sample ask for it?
  `Stated` (explicit in a document) · `Weak/implied` · `Not stated` · `Not asked in sample`

A row can be **Directly supported + Not stated**. Those are the dangerous rows: they describe capability
the team can build and demo, that no reviewed buyer has asked for.

## 2. Two corrections to premises carried from Phase 29

Both were found by grepping rather than trusting the summary, per the standing rule that no capability
is promoted because a migration, schema or UI page exists.

### Correction 1 — "competence/qualification: 0 hits in `backend/app/`" is only half right

Phase 29 recorded **0** hits for `competence|qualification|credential`. Re-checked:

| Term | Files | Occurrences |
|---|---|---|
| `competence` | 0 | 0 |
| `competency` | 0 | 0 |
| `qualification` | 0 | 0 |
| `reviser` | 0 | 0 |
| `linguist` | 23 | 56 |
| `credential` | 39 | 391 |

**The original conclusion stands for competence and qualification — genuinely absent.** But
`credential` has 391 occurrences, and the reason matters: they are **API credentials**
(`ApiCredential`, `credential_id`, `API_CREDENTIAL_SCOPES`, `resolve_api_credential`), not linguist
credentials. A naive grep for "credential" would have suggested a credentialing capability exists. It
does not. **The right conclusion is stronger than the original: there is no linguist-credential model,
and the only "credential" concept in the codebase is machine authentication.**

Also note `linguist` appears 56 times but no `Linguist` table exists in `db/models.py` — the term is used
in prose and in "linguistic quality" naming. **There is no person-entity model for the people who do the
translation.**

### Correction 2 — the separation-of-duties control is real, and narrower than "revision evidence"

`enforce_separation_of_duties` exists at `backend/app/services/review_service.py:1838` and is tested at
`backend/tests/integration/test_phase17_workflow_orchestration.py:1155`
(`test_separation_of_duties_blocks_self_review_and_admin_override_is_audited`) and at
`test_release2_increment2_review.py:418`.

This is a genuine, tested control that **blocks self-review**. What it is not:

- It is not a **reviser qualification** model — `reviser` has zero occurrences; the domain calls the role
  "review".
- It is not a **per-deliverable independence artefact** that a buyer could be handed. It is an
  in-application authorisation check on an action.
- It does not distinguish *qualification to revise in this language pair* from *permission to review this
  item*. T01's 3:1 ratio and T04's "person other than the translator" are statements about **who is
  eligible**, which the code enforces as **who is permitted**.

That gap — eligibility versus permission — is the precise shape of the missing competence capability.

## 3. The mapping

| # | Requirement area (brief §12) | Capability state | Code anchor | Demand state (n of 16) |
|---|---|---|---|---|
| 1 | **Competence records** | **Not supported** | 0 hits for `competence`/`qualification`/`competency`; no `Linguist` model in `backend/app/db/models.py` | **Stated** — A2 CVs 7+4, A3 degree 7+1, A4 experience 10+1 |
| 2 | **Translator/reviser identity & workflow evidence** | **Partially supported** | `review_service.py:1838` separation of duties, tested (2 modules); no per-deliverable identity record; `reviser` absent | **Stated** — A5 reviser standard 6+4, B2 distinct reviser 6+3 |
| 3 | **Revision / QC records** | **Partially supported** | `SegmentRevision` model in `db/models.py`; review service persists state | **Weak/implied** — D3 1+6; D5 change history 0+1 |
| 4 | **MQM + adjudication** | **Directly supported** | `backend/app/mqm/{framework,scoring,agreement}.py`, 8 `BASE_CATEGORIES`; adjudication persisted with constraints; `api/quality_routes.py` (Phase 21) | **Not stated** — 0 of 16 name MQM; 3 name their own error categories |
| 5 | **Quality reporting & client acceptance** | **Partially supported** | `reporting/catalogue.py`: 5 `REPORT_KINDS` (incl. `client_delivery`), 3 `EXPORT_FORMATS` (json/csv/pdf) | **Weak/implied** — E6 acceptance artefact 0+6; buyers accept in their own systems |
| 6 | **Signed delivery verification** | **Directly supported but operationally inactive** | `delivery_attestation_service.py` (503 lines), 4 states (`verified`/`failed`/`untrusted_key`/`unavailable`); Ed25519 in `domain/delivery_attestation.py`, schema `"1.0"`; 59 test functions across 2 unit modules + integration | **Not asked** — E7 0, E8 0 |
| 7 | **Contract / SLA reporting** | **Partially supported, unverified fit** | `operational` report kind exists | **Stated** — G1 6+9, G4 vendor monitoring 4+7 |
| 8 | **Security & identity** | **Directly supported** | `backend/app/identity/` (SSO, SCIM, federation); `api_platform` scopes/credentials | **Weak** — F1 confidentiality 4+7; F4 residency 0; F6 certification 0 |
| 9 | *Terminology compliance* (added — strongest technology-adjacent demand found) | **Partially supported** | `TranslationMemory` model; no evidence of mandated external termbase import (UNTERM/ESTER) | **Stated, named** — B6 2+5; T01 UNTERM mandatory, T16 government glossary |

**59** = 37 test functions in `test_delivery_attestation_crypto.py` + 22 in
`test_delivery_attestation_package_verification.py`, plus `test_phase16_signed_delivery_attestations.py`
(integration).

## 4. The uncomfortable core of this analysis

Read the table by the **demand** column instead of the capability column:

**Areas where demand is stated and capability is absent or partial: 1, 2, 3, 7, 9.**
**Areas where capability is directly supported and demand is absent: 4, 6.**
**Area both supported and demanded: 8 (weakly).**

The two most mature pieces of engineering capability in this repository — the MQM/adjudication
subsystem and the Ed25519 signed-delivery attestation — are precisely the two that **no buyer in 16
procurements asked for**. And the requirement buyers state most often and most concretely —
"show me your people's qualifications, and let me check them" — has **no data model at all**.

This is not an argument to delete the attestation capability. It is distinctive, tested, and Phase 29
established it is rare among competitors. It is an argument about **sequencing and framing**:

- Do not lead with signed delivery. Lead with what buyers asked for.
- Do not present MQM as a buyer-facing deliverable. Present it as the internal mechanism that makes the
  QA-process description in a bid credible (C1, 12/16) and improves the text the buyer scores.
- Build the missing person-and-competence model, because the demand is the broadest in the sample and
  the gap is total.

## 5. Where the capability would be *easy to mistake for* meeting the requirement

Recorded because these are the specific traps that produce a product that demos well and satisfies
nobody.

| Tempting claim | Why it fails the evidence |
|---|---|
| "Separation of duties is enforced, so we support independent revision" | It enforces *permission*, in-app. T01/T04 require *eligibility* — a qualified different person — and T16 requires *attribution* — identifying who approved. Neither is a permission check. |
| "We produce revision records, so we support revision evidence" | `SegmentRevision` is workflow state. D5 (change history) is 0 strong / 1 weak and D7 (retention) 0 / 1 — buyers do not specify form, and none asks for a machine-readable revision log. |
| "We export a signed manifest, so we support delivery acceptance" | E7/E8 are 0 of 16. Acceptance is the buyer's own evaluation (E5, 11/16) plus financial remedy (E3, 7/16). A manifest answers a question no reviewed buyer asked. |
| "We have MQM with adjudication, so we support quality evaluation" | Buyers evaluate with their own rubrics (C6 11/16) and their own error categories (C2 3/16). MQM helps the supplier's QA, not the buyer's acceptance. |
| "We have SSO/SCIM and scoped API credentials, so we support security compliance" | F6 (security certification) is 0 of 16 and F4 (residency) is 0. Buyer security demand is a confidentiality *clause* (F1, 11/16), which SSO does not satisfy and does not need to. |
| "Credential management already exists" | The 391 `credential` hits are API keys. There is no linguist credential entity. |

## 6. What is genuinely differentiated

For balance, and because the investment ranking in `08` should not read as though nothing is built:

- **Signed delivery attestation** — Ed25519, versioned schema, four explicit status states including
  `untrusted_key` and `unavailable`, 59 tests. Phase 29 found only 2 of 12 competitors at a comparable
  state. The engineering is real; the *market* does not yet ask for it.
- **Separation-of-duties enforcement with audited admin override** — a tested control, and the correct
  primitive to build per-deliverable reviser attribution on top of.
- **MQM with persisted adjudication** — deeper than most, and directly useful as the mechanism behind a
  credible C1 answer.
- **Reporting with a `client_delivery` kind and three formats** — a plausible foundation for the
  bid-and-acceptance package buyers actually receive, which in this sample is a PDF, not an API.

**The pattern:** the engineering is strong at *proving things the provider did*, and absent at
*describing who the provider's people are*. Buyers in this sample ask for the second, and mostly solve
the first themselves.
