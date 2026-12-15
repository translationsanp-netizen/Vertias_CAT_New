# 05 — Delivery, Acceptance and Verification

**Research date:** 2026-12-03. Counts over the **16** validated tenders.

This file answers the brief's most pointed question: **is cryptographic delivery verification actually
requested by public buyers?**

## 1. The answer

**No. Not once, in 16 validated procurements.**

| Matrix row | Requirement | Count (strong + weak) |
|---|---|---|
| E7 | Cryptographic / hash-based integrity verification of delivery | **0 + 0** |
| E8 | Digital signature of deliverable or manifest | **0 + 0** |

This is a **zero with a stated search method**, not an absence of looking. Across all 16 documents —
including award notices, specifications, an ordering guide and solicitations — no document asks for a
hash, a checksum, a signed manifest, a cryptographic signature, a timestamping authority, or a
verifiable delivery receipt.

The nearest thing to a verification instrument anywhere in the sample is the **testing regime** (T14,
T04, T06) and the **buyer's own post-delivery sampling** (E5, 6 explicit). Both verify the *work*, not
the *file*.

## 2. The distinction the brief required, applied

The brief (§7, cryptographic investigation) warns against confusing four different things. The sample
contains three of them and not the fourth. Keeping them apart is the entire finding:

| Instrument | What it actually asserts | Present in sample? | Where |
|---|---|---|---|
| **Certificate of accuracy** | The provider asserts the translation is accurate | **Yes** — a contractual warranty, not an artefact | T01: "the vendor shall guarantee the accuracy of translated documents"; T02: deliverable "can be used as they stand" |
| **Named translator/reviser declaration** | A specific person did the work and stands behind it | **Yes, explicitly** | T04 Annex 3 Form 2, "signed by the proposed person"; T16 guidance: "A method of identifying all translators who independently approve of each translation" |
| **Sworn/certified translator's official stamp** | A state-authorised individual produced a legally valid translation | **Referenced, not specified** | T12 (ESAVI) notes authorised translations are occasionally required; T11's credential pathways. No tender in the sample specifies the artefact's control. |
| **Cryptographic file-integrity attestation** (hash, signature, manifest, TSA) | This exact file existed, unaltered, at this time, from this signer | **Absent. 0 of 16.** | — |

**The first two are legal and procedural devices with centuries of precedent. The fourth is a
technical mechanism for proving integrity.** Buyers in this sample want the first two. None has asked
for the fourth.

Critically, the **named-approver requirement in T16** — identifying which translators approved each
translation — is a requirement for *attribution*, which a signature also provides, but T16 does not ask
for a signature. It asks for a **record of identity**. Those are different products.

## 3. What buyers actually specify for acceptance

**E1 — deliverable usable as delivered, 5 explicit + 4 weak (9/16).**
**E2 — buyer may reject and require correction, 5 + 5 (10/16).**
**E5 — buyer-side independent inspection, 6 + 5 (11/16).**

The dominant acceptance model is: **the buyer inspects the text, and if it is bad, the supplier fixes
it or is paid less.** Verification is a *judgement about quality*, not a *proof about the file*.

**T02 Council of Europe**, the acceptance standard in its own words:
> "The translations delivered must be of such a quality that they can be used as they stand, upon
> delivery, without any further revision, review and/or correction by the Council."

**T10 IIM Nagpur**, the remedial model:
> errors are re-submitted within 24 hours **with documentary proof**.

Note what "documentary proof" means there: evidence that the correction was made and what it was —
again an attribution record, not an integrity proof.

## 4. Penalties: where the buyer's leverage actually sits

**E3 — price deduction / penalty, 4 explicit + 3 weak (7/16).** **E4 — service credits, 0 + 5.**

The penalty model is financial, applied to delivered quality. Two patterns:

- **Payment reduction by quality band.** Described for the European Parliament in a secondary source
  (X3, Sosoni 2022, class **C**): 100-point scale, above 60 acceptable, unsatisfactory triggers a 50%
  payment reduction, unacceptable translations are not paid at all. **This is quoted as a secondary
  description of EP practice; the EP notice itself was not obtained, so it is not counted in `02`.**
  It is corroborated in kind — though not in numbers — by the primary documents' use of payment
  reduction (T02, T10, T11).
- **Termination and cascade.** T14's cascade — if the top-ranked contractor refuses an assignment, it
  goes to the next — makes quality failure commercially continuous rather than episodic.

**This is the critical competitive fact for a signed-delivery product:** the buyer's remedy for bad
delivery is a **price deduction they apply themselves**, using their own evaluation. A provider-side
cryptographic manifest does not change the buyer's ability to deduct, and does not substitute for the
buyer's own judgement. The leverage already sits with the buyer.

## 5. Security language: what it does and does not imply

The brief warns specifically: **do not infer cryptographic manifests from "secure delivery."**

The sample bears this out. Security requirements exist, but they are confidentiality and data
protection, not integrity attestation:

| Row | Requirement | Strong + weak |
|---|---|---|
| F1 | Confidentiality / NDA | 4 + 7 |
| F2 | Data protection / GDPR-type | 3 + 5 |
| F3 | Secure transmission or storage | 0 + 5 |
| F4 | Data residency / hosting location | 0 + 0 |
| F6 | Security certification (ISO 27001 etc.) | 0 + 0 |

**F3 — "secure transmission" — appears 5 times, always weakly, and never with any specification of
mechanism.** No document defines what "secure" means, requires TLS, requires encryption at rest,
requires a signature, or requires an audit of the channel.

**F4 and F6 are zero.** No buyer in this sample requires data residency or a security certification.
This matters for `08`: ISO 27001 is on the permanent prohibition list for good reason (it is unearned),
and this research adds a second reason not to pursue it — *no buyer in the sample asked for it.*

### The one genuine F-level signal worth noting

T07 UNOPS requires an infrastructure specialist reviser and states that references **will be
contacted**. That is a security *of personnel* requirement, handled by background checking, not by
technology. It is the sample's clearest illustration that buyers solve trust problems with **process and
people**, not with cryptography.

## 6. Why this matters commercially, stated plainly

Phase 29 concluded that signed delivery verification was "technically distinctive, commercially
unproven." **Phase 29.1 strengthens the "unproven" half with direct procurement evidence and finds no
counter-evidence.**

Three separable conclusions:

1. **No demand signal exists in this sample for cryptographic delivery verification.** Zero of 16. A
   product cannot be sold as *responsive to a stated requirement* when no reviewed buyer states it.
2. **The adjacent requirement that does exist is attribution** — knowing which named person approved
   which deliverable (T04, T16). That is achievable without cryptography and is the honest place to
   compete.
3. **The buyer's acceptance mechanism is their own evaluation plus financial remedy**, which means the
   value of any provider-side proof is *dispute support*, not acceptance. That is a real but narrower
   use case, and this sample contains **no dispute** in which such support would have been decisive.

### Conditions that would change the conclusion

Stated so the conclusion is falsifiable rather than permanent:

- A court administration or ministry of justice requiring an integrity artefact for evidential filings.
  **Absent from this sample — the judicial gap in `01`.**
- A framework requiring machine-verifiable delivery receipts for volume reconciliation.
  **Not observed.**
- Regulation mandating eIDAS-qualified signatures on official translations. **Not observed in these
  documents.** (Note: the permanent prohibition list independently bars claiming qualified e-signature
  capability, so this would be a research question, not a licence to claim compliance.)
