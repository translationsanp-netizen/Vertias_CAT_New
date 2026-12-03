# 14 — Recommendations and Implementation Roadmap

**Research date:** 2026-12-03. **Recommendations only. Nothing was implemented.**

## 1. The ten recommendations

| # | Recommendation | Confidence | Depends on |
|---|---|---|---|
| R1 | Adopt the dual business model as the definitive commercial frame: Lines A, B, C, and stop describing VeritasCAT as a single product | **High** | — |
| R2 | Adopt the positioning "Translation Technology. Professional Expertise. Complete Solutions." with the two-sentence supporting description (`07` §3) | **High** | — |
| R3 | Adopt the two-CTA website rule and the route plan in `08`, shipping the minimum viable two-business site first | **High** | — |
| R4 | Treat Phase 29.1 procurement evidence as **Line B market evidence**, and use it to justify competence records as TMU's qualification instrument (`01` §4) | **High** | — |
| R5 | Build the managed-services commercial front end (inquiry → quotation → acceptance) as Priority 1 | **High** | A1, A2 |
| R6 | Build person/competence records as Priority 2, with `declared` vs `buyer_confirmed` states and no authenticity claims | **High** | R5 not required |
| R7 | Build entitlements and tenant provisioning before publishing any SaaS price or signup flow | **High** | — |
| R8 | Publish no prices until the validation in `09` §5 is done; publish a pricing *architecture* and route to a demo | **High** | D6 |
| R9 | Do not publish the 2,000+ figure until the `12` §4 gate is satisfied; use qualitative language meanwhile | **High** | D7 |
| R10 | Offer Line C only as a bespoke engagement until Line B operating capability and platform entitlements exist | **Medium-high** | R5, R7, D3 |

## 2. Roadmap

Sequenced by dependency and by revenue proximity, not by ambition. **Durations are deliberately omitted** —
they would be invented.

### Stage 0 — Decisions (owner, before build)

- **D1** revenue-mix position (`13` §2)
- **D2** channel-conflict position (`13` §3)
- **D3** contracting entities (`13` §4)
- **D4** certified-translation authority (`13` §4)
- **D6** seat definition (`13` §5)

**Nothing in Stage 1 should start before D1 and D3 are answered**, because they determine which chain is
funded and what the website may promise.

### Stage 1 — Make the website honest about two businesses

Minimum viable two-business site: rebuild `/home`, add `/services`, `/services/quote` (contact-only until
a channel is monitored), `/pricing` (architecture, no prices), `/industries`. Two CTAs everywhere.

**Success criterion:** a visitor can identify both offerings and reach the right next step without asking
which business they are dealing with.

### Stage 2 — Services commercial capability (Priority 1)

Inquiry record → scoping record → quotation artefact → quotation acceptance. Not a CRM; a record of what
was asked, quoted and accepted.

**Success criterion:** TMU can run a managed engagement with a complete, retrievable commercial record.

### Stage 3 — Competence records (Priority 2)

Person entity with distinct translator/reviser roles, language pairs, domains, qualification document
references, volume-by-domain with recency, `declared`/`buyer_confirmed` states, and tender-ready export
(Europass-compatible, since a reviewed procurement named that format explicitly).

**Success criterion:** TMU can produce a tender qualification pack from system records rather than a
folder.

### Stage 4 — Entitlements and provisioning (Priority 3)

Plan definitions, entitlement resolution, seat counting, tenant provisioning. **Metering and payment
follow**, not before.

**Success criterion:** a customer can be given a bounded, isolated, correctly limited account, and can be
upgraded, without engineering intervention.

### Stage 5 — Line C productisation

Only once Stages 2 and 4 exist: integrated accounts spanning subscription and service scope.

### Deferred indefinitely

Signed-attestation enhancements, MQM productisation, audit-history infrastructure, usage-based pricing,
marketplace features, enterprise SLA tooling. Reasons in `10` §5.

## 3. What to do first if only one thing is done

**Build the quotation path.** It is the only gap that blocks revenue on the line with documented demand,
it is the least technically complex of the priorities, and it produces the commercial data (what was
quoted, what was accepted, at what scope) that every later pricing decision needs. It also converts TMU
from an agency running on email into a business with a record.

## 4. What must not be done

- Do not publish prices, tiers, or a signup flow.
- Do not publish the network figure.
- Do not describe Line C as a product.
- Do not market signed attestation, MQM, or separation of duties as buyer requirements — the procurement
  evidence does not support any of the three.
- Do not build a marketplace, directory, or profile browsing.
- Do not claim any certification.
- Do not merge the PR without owner authorisation.

## 5. Phase 30 planning inputs

If Phase 30 planning exists or is created, it should incorporate:

1. **Two workstreams with separate success criteria**, not one commercial epic (`10` §6).
2. **Competence records scoped exactly as in `10` §4**, including the `declared`/`buyer_confirmed`
   guardrail.
3. **The commercial front end as a first-class deliverable**, not an afterthought to the platform.
4. **No billing work before plans**, and no plans before D6.
5. **The website rework as a separate, non-engineering workstream** — it is content and information
   architecture, not application code.

**Note on the brief's instruction to update Phase 30 documents:** no Phase 30 planning document exists in
this repository (searched `docs/` for Phase 30 artefacts — none found). This section therefore provides
inputs rather than editing a document that does not exist. Recorded rather than silently skipped.

## 6. Validation this package requires before it is acted on

| Validation | Status |
|---|---|
| Owner sign-off on D1–D4, D6 | **Required** |
| Confirmation of assumptions A1, A2 (real delivery capability, mobilisable network) | **Required** |
| Legal review of contracting structure and data protection | **Required** |
| Buyer interviews or design-partner evidence | **Not done, not claimed** |
| Competitor price research | **Not done** |
| Cost-to-serve analysis for both lines | **Not available** |

## 7. What this phase changes about prior conclusions — summary

| Prior conclusion | Status now |
|---|---|
| Phase 29: "translation workflow and evidence" positioning | **Superseded** — single-product positioning cannot serve two lines (`07` §7) |
| Phase 29.1: competence records are Priority 1 | **Confirmed and strengthened** — now justified by TMU's own procurement exposure (`01` §4) |
| Phase 29.1: signed attestation is commercially unproven | **Confirmed** — 0/16; do not extend, do not lead with it |
| Phase 29.1: procurement evidence shows weak demand for evidence products | **Reinterpreted** — it shows demand for *delivered translation meeting those requirements*, which is Line B's market |
| Phase 26/27: single-funnel website | **Superseded** — two CTAs, two termini (`08`) |
| Phase 28/29: implied single-product market | **Superseded** — two markets with different buyers, processes, pricing and journeys (`06` §1) |
