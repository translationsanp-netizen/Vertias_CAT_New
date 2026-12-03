# 15 — Sources and Research Limitations

**Research date:** 2026-12-03.

## 1. Source categories for this phase

This phase is **primarily organizational and internal**. Unlike Phase 28 (12 competitor sites) and
Phase 29.1 (16 public procurements), it rests mainly on owner-supplied business context and on
verification of this repository's own code.

| Category | Sources | Evidence class |
|---|---|---|
| **Owner-supplied business model** | The Phase 29.2 brief itself: two business lines, three offerings, four assets, six segments, thirteen services, nine Line C components | **O** — authoritative as intent, unverified as fact |
| **Repository code and tests** | `backend/app/db/models.py`, `services/`, `mqm/`, `reporting/`, `identity/`, `api_platform/`, `filters/`; 111 test modules | **V** — reproducible |
| **Repository documents** | `docs/market-research/` Phases 28/29/29.1; `docs/veritascat-public-website-commercial-strategy.md`; Phase 26 site route list | **V** as documents, **O** as claims |
| **Live public site structure** | `frontend/src/public/content.ts` — 14 routes | **V** |
| **Procurement evidence** | 16 validated tenders, `docs/market-research/phase29-1/` | **V** within that study's limits |

**No new external research was commissioned for this phase.** No web searches were run, no competitor
products were tested, no buyers were contacted.

## 2. Code verification performed

Every capability classification in `10` and `11` was checked by grep or AST inspection. The specific
findings that shaped the analysis:

| Check | Files | Occurrences | Reading |
|---|---|---|---|
| `Organisation` model | — | — | Exists; `User.organisation_id` FK; 6-role constraint |
| Tenant isolation tests | — | — | 5+ test functions incl. `test_tenant_and_client_isolation` |
| `competence` / `competency` / `qualification` / `reviser` | **0** | **0** | Genuinely absent |
| `credential` | 39 | **391** | **All API credentials** — no linguist credential entity |
| `linguist` | 23 | 56 | Prose and "linguistic quality" naming; **no `Linguist` model** |
| `language_pair` | 8 | 26 | **All MT provider checks**; no person profiles |
| `attribution` | 7 | 11 | **All MT provider attribution**; not person attribution |
| `availability` | 9 | 15 | **All SSO endpoints**; not workforce availability |
| `subscription` | 17 | **737** | **Report subscriptions** and endpoint subscriptions; not commercial plans |
| `inquiry` / `quotation` / `rfq` / `proposal` / `service_request` | **0** | **0** | No commercial front end |
| `billing` / `invoice` / `payment` / `seat` / `licensing` | 1 / 1 / 0 / 0 / 0 | 1 / 2 / 0 / 0 / 0 | No billing subsystem |
| `capacity` / `onboarding` / `training` | **0** | **0** | Absent |
| `separation_of_duties` | — | — | `review_service.py:1838`; tested in 3 modules |
| `REPORT_KINDS` | — | 5 | Includes `client_delivery` |
| `EXPORT_FORMATS` | — | 3 | json, csv, pdf |
| `BASE_CATEGORIES` | — | 8 | MQM categories |
| Public site routes | — | 14 | `frontend/src/public/content.ts` |

**Counting method (needed to reproduce these figures):** `grep -rEil TERM backend/app --include=*.py`
for the **files** column and `grep -rEio TERM backend/app --include=*.py` for the **occurrences** column.
The two differ by an order of magnitude for several terms — `subscription` appears in 17 files but 737
times — so a figure quoted without its method is not reproducible. **Occurrence counts are the ones cited
in `10` and `11`.** `competence`/`qualification`/`reviser`/`competency` combined are **0 files and 0
occurrences**, which is the strongest absence finding in the package.

**The recurring methodological point:** several greps produce *plausible-looking* hits that are entirely
unrelated to the concept searched for — `credential` (API keys), `subscription` (report schedules),
`attribution` (MT providers), `availability` (SSO). Any capability assessment based on keyword counts
without reading the context would have produced a materially false picture of what exists. This is
carried forward as a caution from Phase 29.1, which found the same pattern.

## 3. Limitations of this phase

1. **The business model is taken as given.** This phase evaluates and structures what the owner stated; it
   does not independently verify that TMU currently delivers at scale (assumption A1) or that the network
   is mobilisable (A2). If either is false, Line B's priority ordering changes (`13` §6).
2. **No buyer or customer contact.** No interviews, no design-partner conversations, no surveys. None are
   claimed anywhere in this package.
3. **No competitor research.** Phase 28 examined competitor *published documentation*, not products. This
   phase did not extend that work, and no price comparison is possible.
4. **No financial data.** No revenue, cost, margin, CAC, LTV or market-size figure is presented, because
   none was supplied and none can be derived from this repository.
5. **No pricing.** By explicit constraint and by evidentiary necessity (`09` §1).
6. **No legal review.** The contracting-entity question (`02` §4, `13` §4) and the certified-translation
   authority question (D4) require legal advice, not research.
7. **The procurement evidence sample remains 16, not 20, and is skewed.** It over-represents international
   organisations (8 of 16), contains no court or ministry-of-justice procurement, and five of its
   documents are outdated. See `phase29-1/10`.
8. **Website recommendations are design proposals, not tested information architecture.** No usability
   testing was conducted; no analytics exist to show what visitors currently do.

## 4. How this phase relates to Phase 28, 29 and 29.1

**Preserved unchanged:** all Phase 28, 29 and 29.1 documents remain in the repository as the record of
what was concluded before the organizational context was known. Nothing was edited or deleted.

**Changed interpretations:** `14` §7 tabulates them. The most important:

> Phase 29.1 asked whether buyers want evidence software and found, correctly, that they do not request
> cryptographic verification and that most requirements concern **people and delivered quality**. It
> concluded the product was building the wrong things. With the services business known, that evidence is
> not a verdict against the platform — it is a **description of Line B's market**, and the reason the
> competence capability matters (`01` §4).

**Not changed:** the procurement findings themselves. The counts, the zero for cryptographic verification,
the revisions required, the buyer-side evaluation dominance, and the absence of willingness-to-pay
evidence all stand exactly as recorded.

**Why the reinterpretation is legitimate rather than revisionist:** the evidence did not change; the
question it answers did. Phase 29.1 lacked the fact that a managed-services business exists and sells into
those exact procurements. That is a change in context, disclosed explicitly, not a post-hoc rescue of an
inconvenient result.

## 5. What would materially improve this package

| Improvement | Method |
|---|---|
| Validate Line B demand | Real quotation requests, win/loss records, or customer interviews |
| Validate Line A demand | Design-partner commitments or trial cohort |
| Price both lines | Cost-to-serve analysis from actual operations + competitor price research |
| Test the website architecture | Usability sessions with one LSP and one institutional buyer |
| Verify the network | Records supporting the count, coverage by pair and domain |
| Confirm delivery capability | Project history: volumes, pairs, outcomes, correction rates |

**None of these were performed in this phase.** Each is listed so that the gaps are visible rather than
assumed away.

## 6. Document control

- **Phase:** 29.2
- **Location:** `docs/market-research/phase29-2/`
- **Type:** documentation and strategy only
- **Code changed:** none
- **Migrations:** none
- **Deployments:** none
- **Website changes:** none
- **PR status:** open, unmerged, pending owner review
