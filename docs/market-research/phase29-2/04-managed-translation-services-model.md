# 04 — Managed Human Translation Services (Business Line B)

**Research date:** 2026-12-03. **No prices, volumes, turnaround guarantees or network statistics are
asserted in this file.**

## 1. What Line B sells

Completed translation work. The customer contracts TMU to deliver finished, professionally produced
translation; TMU coordinates the people, the process and the quality. **The customer does not need
VeritasCAT, does not log in, and does not manage a workflow.**

This is the business the Phase 29.1 procurement evidence actually describes. That study's findings apply
here, not to the SaaS line (`01` §4).

## 2. Service catalogue, with availability honesty

The brief lists thirteen service types. Each is marked with what this phase can and cannot say about it.

| Service | Description for the website | Availability posture |
|---|---|---|
| **Human translation** | Professional translation by qualified linguists | **Core offer** |
| **Certified / official translation** | Where legally authorized and applicable | **Conditional.** Depends on jurisdiction and translator status. Must never be listed as universally available (`02` Rule 6). |
| **Legal and notarial translation** | Contracts, certificates, court and notarial documents | **Core where ANP's standing applies** — but scope limited to jurisdictions where authority is lawfully held |
| **Technical translation** | Engineering, infrastructure, procurement, safety documentation | **Core** |
| **Medical translation** | Clinical, regulatory and patient-facing material | **Requires subject-matter specialists**; never claim medical qualification beyond what individuals hold |
| **Localization** | Software, web and product content for target markets | **Core** |
| **Editing and proofreading** | Review of existing text without retranslation | **Core** |
| **Independent revision** | A second qualified linguist reviews a translation against the source | **Core** — and the service the procurement evidence most consistently demands (`01` §4) |
| **Linguistic quality assurance** | Structured quality evaluation with error classification | **Core as a service**; the platform's MQM capability supports it internally (not as a customer-facing tool — see `11`) |
| **Transcription** | Audio/video to text | **Requires network capacity**; not evidenced |
| **Interpretation** | Spoken language services | **Requires network capacity**; not evidenced. Distinct operation from translation. |
| **Subject-matter-specialist translation** | Specialist review and translation by domain experts | **Core in principle**; depends on network coverage per domain |
| **Large-scale multilingual programs** | Multi-language, multi-workstream, project-managed delivery | **Aspirational at current scale** — requires project management capacity not yet evidenced |

**Explicit non-claims:**
- No service is described as available in every language pair.
- No turnaround figure is published.
- No service is described as guaranteed.
- Interpretation and transcription are listed only if TMU can genuinely resource them; if not, they
  should be **omitted from the public catalogue rather than listed as "coming soon."** A service page
  that promises a capability the network cannot supply is the fastest route to a failed first
  engagement.

## 3. The delivery model

TMU coordinates the professional network. The network supplies:

- translators by language pair and subject domain
- revisers who are separate qualified people (the procurement evidence demands this in 6 of 16 reviewed
  tenders, and one contradicts it — so independence must be **contractually selectable**, not assumed —
  see `01` §4 and `phase29-1/04`)
- proofreaders and editors
- QA professionals applying structured evaluation
- subject-matter specialists for regulated domains

**What must not be claimed about the network** (the brief is explicit, and the acceptance criteria
require it):

> Do not claim every person is active, available, registered on VeritasCAT, individually verified, or
> currently engaged in projects.

The correct characterisation is **coordinated capacity**, not a verified roster. `12` sets the evidence
standard for the 2,000+ figure.

## 4. The eight-step customer journey

This is the operational spine of Line B. It is also the specification for what the system must eventually
support (`10` item 6) — and none of it exists today.

| # | Step | Who does it | What must exist | Current system support |
|---|---|---|---|---|
| 1 | Customer submits an inquiry or RFQ | Customer | A monitored intake channel; a structured request form | **None.** No inquiry/RFQ model, no form endpoint (0 hits) |
| 2 | TMU reviews scope: languages, subject, volume, deadline, requirements | TMU | A scoping record tied to the inquiry | **None** |
| 3 | TMU evaluates professional capacity and project feasibility | TMU | Visibility of network capacity by pair/domain/availability | **None.** No linguist records, no capacity view |
| 4 | TMU prepares a quotation and delivery proposal | TMU | A quotation artefact: scope, price basis, assumptions, validity | **None.** No quotation model |
| 5 | Customer approves the proposal and contractual terms | Customer | Acceptance record + contract instrument | **None** |
| 6 | TMU coordinates translation, revision, proofreading, QA as agreed | TMU | Project with per-stage assignment and revision attribution | **Partial** — `Project`, workflow, review, MQM exist; **no assignment to named network members** |
| 7 | Customer receives deliverables | TMU | Delivery mechanism and record | **Partial** — the platform produces deliverables and `client_delivery` reports, but only for platform users |
| 8 | TMU manages acceptance, feedback, corrections, closure | TMU | Acceptance record, correction cycle, closure | **Partial** — review/correction exists in-platform; no client-facing acceptance for non-platform customers |

**The critical gap, stated bluntly: steps 1–5 have no system support at all.** TMU can currently deliver
work only if a human runs the entire commercial front end — inquiry, scoping, quotation, contracting —
outside the platform, by email and documents. That is survivable for a small number of engagements and
does not scale, and it produces no reusable record of quotes, no pipeline, and no audit of what was
promised.

## 5. Workflow variability — a mandatory honesty requirement

The brief requires that the site not imply every request is accepted or every project gets identical
review stages. Recorded here as a **delivery rule**, not a marketing caveat:

- **Not every request is accepted.** Requests are declined when the language pair, domain, volume or
  deadline exceeds available capacity, or when requirements cannot be met.
- **Review stages vary by project.** A short internal document may take translation + revision. A
  regulated filing may take translation + independent revision + specialist review + QA. A certified
  translation follows a jurisdiction-specific procedure. The agreed scope determines the stages.
- **The quotation states which stages apply.** This is the mechanism that keeps the promise honest: the
  customer is told, in the quotation, what review their project will receive.

This also protects against the procurement finding in Phase 29.1 that buyers evaluate quality
themselves and deduct payment for failures (11/16 evaluate; 7/16 deduct). A quotation that overstates
the review stages is a commercial liability, not a sales advantage.

## 6. What the managed-services business needs to be credible

Beyond the system gaps in §4, three non-software requirements:

1. **An intake channel that is actually monitored.** The Phase 26/27 strategy already flagged that no
   form should go live until a monitored channel exists. That constraint stands and is not lifted by
   this phase.
2. **A quotation discipline** — consistent scope assumptions, stated validity period, named inclusions
   and exclusions. Without this, every quote is renegotiated.
3. **Capacity honesty** — a way for TMU to know, before quoting, whether the pair/domain/deadline can be
   staffed. This is the capability gap that makes step 3 the hardest step.

## 7. Evidence from Phase 29.1 that bears directly on Line B

Retained verbatim in intent, because it is the only empirical evidence the business has about what
institutional buyers demand:

- Named linguists and CVs: **11 of 16** reviewed procurements. Numeric experience thresholds: **11/16**.
  Separate reviser qualification standard: **10/16**.
- Independent revision required: **6/16** — and **contradicted by 1/16**, which required one person to
  do translation, revision, proofreading and editing.
- Buyers evaluate quality themselves: **11/16**; deduct payment: **7/16**; reject and require correction:
  **10/16**.
- Turnaround/SLA specified: **15/16** — the most common requirement of all.
- **Cryptographic delivery verification: 0/16.**

For Line B these are **qualification and delivery requirements TMU must meet to win and keep contracts**.
They are the reason the competence capability in `10` is a line-of-business necessity rather than a
productivity feature. They do **not** establish what TMU can charge, and they do not establish that TMU
would win any of these contracts.

**Sample limitation, carried forward:** 16 documents, skewed to international organisations, with zero
court or ministry-of-justice procurements. It is not a market-size study.
