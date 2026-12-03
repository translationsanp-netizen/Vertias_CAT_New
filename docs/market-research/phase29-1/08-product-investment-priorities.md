# 08 — Product Investment Priorities

**Research date:** 2026-12-03. Recommendation only. **Nothing in this file was implemented.**

## 1. Ranking method, and an explicit anti-pattern

The brief (§13) requires ranking on nine factors and forbids auto-picking the highest tender count. That
prohibition is doing real work here, because **turnaround/SLA (15/16) would win a naive count** and it is
the wrong investment: SLA capability is a staffing and process property. A software feature cannot make a
supplier respond in 4 hours if the bench is not there.

Ranking factors, weighted by judgement (not by arithmetic — stated so the reasoning can be challenged):

| Factor | Why it matters here |
|---|---|
| Frequency in sample | Necessary, not sufficient |
| Mandatory vs scored vs optional | A mandatory requirement gates revenue; a scored one shifts ranking |
| High-value-buyer relevance | EU institutions and UN agencies buy large, long contracts (T01, T02, T04, T14) |
| Severity of the gap | Can a supplier work around it with PDFs and email? Most can — that lowers urgency |
| Capability gap (from `07`) | Total absence is cheaper to justify than partial capability |
| Feasibility | 16 tenders do not justify a large build |
| Privacy / security risk | Competence data is personal data about named individuals |
| Differentiation | Does it separate VeritasCAT from workflow competitors? |
| Evidence confidence | A/B source quality, recency, clause-level specificity |

## 2. Ranked assessment

| Rank | Candidate | Freq (strong+weak) | Max status | Gap | Feasibility | Differentiation | Verdict |
|---|---|---|---|---|---|---|---|
| 1 | **A. Competence management** | A2 7+4, A3 7+1, A4 10+1, A5 6+4 | **Mandatory** (eligibility gate: T01 20 CVs at 3:1, T04 4–8 linguists with diplomas, T10 eligibility) | Total | Medium | Medium-high | **Invest — scoped** |
| 2 | **B. Evidence-backed revision/QC records** | B1 9+4, D3 1+6, C1 5+7 | Scored + contractual | Partial (`SegmentRevision`, separation of duties) | Low-medium | Low | **Invest — narrowly** |
| 3 | **C. Client acceptance / approval evidence** | E6 0+6, E5 6+5 | Contractual (buyer-side) | Partial (`client_delivery` report) | Low | Low-medium | **Invest — as export, not workflow** |
| 4 | **D. Audit-history completeness** | D5 0+1, D7 0+1, D8 2+6 | Contractual (audit right) | Partial | Medium | Low | **Do not prioritise** |
| 5 | **E. Signed attestation enhancements** | E7 0, E8 0 | **Not stated** | Directly supported | — | High (technically) | **Do not prioritise** |
| 6 | **F. Procurement/compliance evidence export** | Cross-cutting; A2/A6/D2/E6 | — | Partial (3 formats) | Low | Medium | **Invest — cheapest win** |
| 7 | **G. Quality evaluation + reviewer calibration** | C2 3+2, C6 6+5 | Scored via QA description | Directly supported | — | Low | **Do not prioritise (already built)** |

## 3. The three immediate priorities

Brief §13 permits a maximum of three. These are they, with the reason each beat the alternative.

### Priority 1 — Competence and qualification records, scoped to what the evidence supports

**Why it ranked first.** It is the broadest *stated* demand in the sample (CVs 11 total, degree 8,
experience 11, reviser standard 10) and the gap is total (`07`: 0 hits, no person model). It is a
**mandatory eligibility gate**, not a scored nicety — T01 requires 20 CVs at a 3:1 ratio before a vendor
is even invited to the RFP; T10 requires documented client proof and an academic certification in Hindi
as eligibility.

**Scope, and this scope is the recommendation:**

Build (a) a person entity with language pairs, role (**translator** vs **reviser**, distinct, because A5
is 6+4 and T01 imposes a ratio), (b) qualification records holding document *references* with
issuer and date, (c) **accumulated volume in standard pages, by domain, with a recency window** (T04's
1,000/200/3-years; T02's 1,000-pages-per-year conversion), (d) **two-state evaluation: meets floor vs
scores advantage** (T02's minimum/scored split, T08's threshold arithmetic), (e) **tender-ready export**
in a named format — T04 mandates **Europass** specifically.

Do not build, on this evidence: certificate authenticity validation, retention scheduling,
competence-record change audit, expiry automation. `03` §3 explains why for each.

**Mandatory guardrail.** Every stored document is **provider-declared** until a buyer or accredited
certifier records otherwise. Only 2 of 16 buyers commit to verifying (A9) and none asks the supplier to
prove authenticity. A record must never be presented with language implying verification. The data model
needs `declared` and `buyer_confirmed` as distinct states from day one, or the product will drift into a
claim it cannot support.

**Risk if built wrong:** it becomes a CV database with an implied trust guarantee, which is worse than
the PDFs buyers already accept — a scan has no more authority than the paper and less provenance.

### Priority 2 — Bid- and acceptance-ready evidence export (merges candidates C and F)

**Why it ranked above revision records.** The artefact buyers actually receive and accept is a
**document**, not an API. T04 requires a signed "Experience of linguists" form in a specified format;
T02 requires diplomas and two reference letters per translator; T16's guidance asks for a quality control
plan with named approvers; E6/E5 show acceptance happens on the buyer's side, in the buyer's process.

The repository already has the raw material: 5 `REPORT_KINDS` including `client_delivery`, and 3
`EXPORT_FORMATS` (json/csv/pdf). **The gap is packaging, not capability** — generating a
tender-response pack and a per-delivery acceptance pack from data already held. Feasibility is the
highest of any item here and it makes Priority 1 *sellable* rather than merely present.

**Priority 1 without Priority 2 is a database nobody sees.** They should ship together.

### Priority 3 — Revision and QC records, narrowly defined

**Why it ranked third and not second.** Demand is mostly **weak** (D3 1 strong + 6 weak; D5 0+1), and 12
of 16 buyers would be satisfied with a described process plus a clean deliverable. The honest scope is
therefore small:

- **Per-deliverable reviser attribution** — extend the existing separation-of-duties control
  (`review_service.py:1838`) from "was this permitted?" to "**who** approved this, and were they a
  different qualified person?" That matches T16's "method of identifying all translators who
  independently approve of each translation" and T04's "person other than the translator" precisely.
- **A human-readable revision record** in the `client_delivery` export.

Do not build a queryable audit database, versioned change history, or retention policy on this evidence.
`04` §6 lists the four conditions that would change this; none holds today.

## 4. What is explicitly deferred, and why

### Signed attestation enhancements — deferred

Phase 29 called this "technically distinctive, commercially unproven." **Phase 29.1 finds E7 and E8 at
zero across 16 procurements**, including current 2025–2026 documents. That is the strongest negative
evidence in this study.

Deferring is not discarding. The capability is built, tested and rare. The recommendation is about
**selling order**: do not lead with it, do not invest further in it, and re-open the question only if a
judicial or evidentiary buyer states the requirement. `05` §6 records the specific conditions that would
justify reopening.

### MQM / reviewer calibration — deferred as a *product*, retained as a *mechanism*

Already built; 0 of 16 buyers name MQM; 3 state their own error categories. It earns its place by making
the C1 answer credible (12/16 must describe a QA process) and by improving delivered quality. It is not a
buyer-facing deliverable and should not be in the sales narrative as one.

### Audit-history completeness — deferred

D5 and D7 are the thinnest rows in the matrix. There is no buyer requirement to design against. Building
it would be designing for a hypothesis, not a customer.

### Security certification — deferred, on two independent grounds

Barred by the permanent prohibition list as unearned, and **F6 is 0 of 16**. This research adds a
commercial reason to an existing integrity reason.

## 5. Sequencing

1. **Priority 1 + Priority 2 together** — person/competence model plus export. Neither is worth much
   alone; together they convert the broadest stated demand into a bid-ready artefact.
2. **Priority 3** — attribution on top of the existing control.
3. Then stop and re-test against new procurement evidence before building further.

**Two things would change this ranking, and both are observable:**

- A **judicial or ministry-of-justice procurement** requiring integrity or credential artefacts. This
  buyer group is absent from the sample (`01` §2) — the gap that most limits this analysis.
- Buyers **rejecting suppliers for absence of records** rather than for poor quality. Not observed; `04`
  §6 states it as a falsifiable condition.

## 6. What this ranking is not

It is not a market-size estimate, a revenue forecast, or evidence of willingness to pay. Sixteen
procurement documents establish what buyers **require in writing**. They do not establish what buyers
will **pay for**, whether they would buy software to satisfy it, or that any competitor is losing deals
for the absence of these features. No competitor product was tested.
