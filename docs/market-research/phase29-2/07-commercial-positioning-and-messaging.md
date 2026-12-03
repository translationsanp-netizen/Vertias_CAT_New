# 07 — Commercial Positioning and Messaging

**Research date:** 2026-12-03. **Nothing here is approved for publication.** Every line proposed for
public use appears in `12` with an evidence class and permitted wording.

## 1. Options evaluated

| # | Candidate positioning | Verdict |
|---|---|---|
| 1 | **"VeritasCAT — Translation Technology. Professional Expertise. Complete Solutions."** | **Recommended** (§2) |
| 2 | "The translation platform built by translators" | **Rejected.** Conscripts credibility from the services business to sell software; blurs the lines `02` requires. |
| 3 | "One partner for translation software and translation services" | **Rejected as primary, retained as a supporting line.** Accurate but unmemorable; leads with the vendor's structure rather than the buyer's outcome. |
| 4 | "Enterprise translation, end to end" | **Rejected.** "End to end" is unfalsifiable and, given Line C is not productised, misleading. |
| 5 | "Software, service, or both — your choice" | **Rejected as a headline, good as a section.** Foregrounds the buyer's decision, which is right, but is a functional statement rather than a positioning. |
| 6 | Phase 29's "Translation workflow and evidence" | **Superseded.** It described a single product and made "evidence" the centre, which `phase29-1/05` showed buyers do not request cryptographically. It also said nothing about services. |

## 2. Recommended positioning

> ### VeritasCAT — Translation Technology. Professional Expertise. Complete Solutions.

**Why it works:** three phrases, three offerings, no repetition.

- *Translation Technology* → Business Line A (the platform, licensed by subscription).
- *Professional Expertise* → Business Line B (TMU's people and delivery).
- *Complete Solutions* → Business Line C (the integrated offering).

It also carries the institutional association without making a claim the business cannot support — it
does not say "certified", "award-winning", "trusted by", or "industry-leading".

**Risk accepted:** "Complete Solutions" is the weakest of the three phrases, because it is the most
generic. It is retained because it is the only one that signals Line C exists, and because replacing it
with a more specific claim (e.g. "Enterprise Programs") would overstate a not-yet-productised offering.

## 3. Recommended supporting description

Adopt the brief's proposed text with **two corrections**:

> **Proposed (as supplied):** "VeritasCAT is an enterprise translation technology and language-services
> platform developed by the Translation Management Unit of Afghan Notary Public. It provides
> subscription-based CAT and translation-management software for translators, agencies, and
> organizations, while also connecting customers with professionally managed human translation projects
> through TMU's specialist network."

**Correction 1 — the subject is doing two things, so the sentence must not subordinate the second.**
"While also connecting customers with…" makes the services business grammatically an afterthought to the
software. That is precisely the imbalance the brief warns against. Recommended:

> "VeritasCAT is the translation technology platform developed by the Translation Management Unit (TMU)
> of Afghan Notary Public. Organizations use it as subscription software to run their own translation
> operations. Organizations that would rather have the work done engage TMU directly for professional
> human translation, revision and language services delivered by its specialist network."

**Correction 2 — "language-services platform" is ambiguous.** Calling the software a "language-services
platform" invites the reading that the software performs services. It does not. The platform is
technology; TMU provides services. Recommended replacement: "translation technology platform".

**Result:** two parallel sentences, one per business, neither subordinate. It satisfies all six
positioning requirements in the brief without overstating either line.

## 4. Message architecture by audience

| Audience | Primary message | Proof available today | Proof not available |
|---|---|---|---|
| Individual translator | "Run your projects with TM, terminology and quality control in one place" | CAT editor, TM, terminology, quality modules (**implemented** — `11`) | Published pricing; trial |
| LSP | "Manage multiple client projects with workflow, quality and client delivery reporting" | Workflow, MQM, reporting with `client_delivery` kind, tenant isolation (**implemented**) | Entitlements, billing, onboarding |
| Corporate localization | "Control terminology and quality across internal teams" | SSO/SCIM, scoped API credentials, reporting (**implemented**) | DPA/security review materials; support tiers |
| Government institution | "Qualified linguists, documented process, deliverables you can accept" | TMU delivery capability (owner-supplied); service catalogue | Capacity data; references; published quality metrics |
| NGO / international org | "Multilingual delivery with professional coordination" | Service catalogue; revision workflow | Language coverage matrix; capacity |
| Enterprise (integrated) | "One partner for the platform and the capacity" | Both, as separate mechanisms | A productised integrated offering (`05` §2) |

**Reading the table:** the software audiences have implemented proof; the services audiences have
**capability that is real but undocumented**. That asymmetry is the practical consequence of the business
having built a platform before building its evidence base — and it is what `10`'s priority ordering
addresses.

## 5. Language rules

**Required:**
- "Subscription" only for software; "quotation"/"project"/"engagement" only for services.
- "Professional network" for TMU's coordinated capacity.
- "Where legally authorised and applicable" attached to certified/notarial translation, every time.
- "Delivered by TMU / coordinated by TMU" for services; never attributed to VeritasCAT the product.

**Prohibited everywhere:**
- Any certification claim (ISO 17100, ISO 27001, SOC 2) — barred, unearned.
- Any uptime SLA, availability percentage, or "guaranteed" turnaround.
- Any customer logo, testimonial, case study, or adoption statistic.
- Any accuracy percentage or benchmark.
- Any claim that network members "use" or "are on" VeritasCAT.
- Any implication of a freelance marketplace or self-service hiring of individuals.
- Any comparison to a named competitor.
- Any price, tier price, or "from £X".

**The 2,000+ figure:** do **not** publish until `12` §4 conditions are met. If used internally, always
with the qualifier that it is owner-supplied and unverified.

## 6. What the positioning must not become

Three failure modes, each with the signal that it is happening:

| Failure | Signal | Correction |
|---|---|---|
| **Software-dominant** | Every page ends in a platform feature list; services appear only in the footer | Enforce the two-CTA rule in `08`; give `/services` equal navigation weight |
| **Agency-pretending-to-be-a-software-company** | No credible product detail; "platform" used decoratively | The platform genuinely exists and is testable — show it honestly |
| **Marketplace drift** | "Browse our linguists", "find a translator", individual profiles, ratings | Prohibited. The network is not a directory (`02` Rule 1) |

## 7. Relationship to Phase 29 positioning work

Phase 29 recommended "Translation workflow and evidence" provisionally, and Phase 29.1 found it
mis-weighted because "evidence" pointed at the capability 0/16 buyers requested.

**This phase supersedes both, for a reason that is organizational rather than analytical:** both earlier
phases positioned a single product. With two business lines, a single-product positioning cannot be
correct regardless of how well it tests. The three-phrase line replaces it by carrying one phrase per
business.

**Preserved from Phase 29.1:** the finding that buyers demand qualified named people, revision by a
different person, and their own quality evaluation — which survives intact as the substance of the
*Professional Expertise* claim, and as the justification for competence records in `10`.
