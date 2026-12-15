# 10 — Limitations and Unvalidated Hypotheses

**Research date:** 2026-12-03.

This file exists so that a reader can see the boundaries of the study before acting on it. Everything
below is a reason to **lower confidence**, and none of it is mitigated elsewhere in the package.

## 1. The sample is 16, not 20

Stated first because it affects every number.

- **Validated: 16.** **Target: 20.** Shortfall: 4.
- Three candidates were eliminated on inspection (European Schools OSGES — secondary source only;
  UK MoJ court interpreting — specifications not public; European Parliament 126176-2024 — trade-press
  only). Two more were rejected as out of scope (EMA — research services; WHO — software procurement).
- **The shortfall was not closed by padding.** Adding four C-class summaries would have reached 20 and
  made every percentage look better-founded while being worse-founded.

**Consequence:** all percentages in this package are over 16. None should be quoted as "of public
buyers" — only as "of these 16 reviewed documents."

## 2. The judicial/legal gap is the most serious limitation

**Zero court administrations, zero ministries of justice, zero court-service procurement with a
retrievable specification.** One legal-*domain* translation contract (T13, ECB) is present, which is not
the same thing.

Why this matters more than the raw shortfall:

- Judicial buyers are the **most likely** to require sworn-translator credentialing, named-translator
  declarations, and evidentiary integrity. The study's two most product-relevant questions —
  competence records and cryptographic verification — are precisely the ones where judicial evidence
  would be decisive, and it is absent.
- The richest buyer-side QA material found (UK MoJ) is **not public**. That is a transparency failure,
  not evidence of indifference, and it means the absence of judicial tenders in this sample says nothing
  about judicial requirements.
- **No conclusion in `08` or `09` may be extended to judicial buyers.**

## 3. Sample skew toward international organisations

**8 of 16** are international organisations, against a brief target of 4. This is a sourcing artefact:
UN-system entities publish solicitations openly; national agencies often do not.

The skew has directional consequences: multilateral practice over-represents **CV-list qualification
stages** (T01, T06, T07, T08) and **long LTAs**, and under-represents national market dynamics. The
competence finding (Priority 1 in `08`) is therefore partly a finding about **UN procurement**, not about
public procurement generally. That weakens, but does not erase, the recommendation — EU institutions
(T02, T04, T14) show the same pattern by different means.

## 4. Five of sixteen documents are outdated

T03 (2017), T04 (2017), T05 (2021), T06 (2021), T07 (2022). Each is flagged at first citation.

- They are retained because each contains clause-level detail unavailable in the current documents
  (T04's Europass and 1,000/200/3-year rules; T02's categories; T06's 700-point grid).
- **No current-practice claim rests on them alone.**
- A reader wanting current-practice-only figures should re-derive counts over the 11 documents from
  2023 onward. `02` §3 explains how. Where the difference would change a ranking, `08` says so; where it
  does not, only the 16-denominator figure is given.

**Note on T04 specifically:** the PDF is hosted under a 2025 upload path but the document text refers to
commission minutes of **07/03/2017** and identifies the procedure as RBR 2017/7. It is treated as a 2017
document. Anyone citing it should not describe it as a 2025 procurement on the basis of the URL.

## 5. Access limitations

Six tenders were reviewed without their full instruments (see `01` §5): T01 (EOI, not the RFP), T07 and
T09 (UNGM-gated annexes), T12 (subject-matter annex not obtained), T13 and T17 (specifications deferred
to procurement documents), T14 (specifications PDF not obtained).

**Consequence:** no claim in this package depends on a clause from those documents that was not actually
retrieved. Where the award notice says "consult the procurement documents," this study records that and
stops.

## 6. Methodological limitations

1. **The matrix `n` counts are judgements about whether a requirement is explicit (●) or weak (○).**
   They were computed mechanically from the cells and verified by script, but the **cell assignments are
   my coding decisions**. A different analyst would move some cells between ● and ○. The strong/weak
   split is reported separately precisely so that a reader who disagrees with the ○ codings can work from
   the ● column, which is more defensible.
2. **Absence is recorded as "not specified in the reviewed documents," never as "buyers do not care."**
   A requirement missing from a document may be in an annex that was not obtained.
3. **A single reviewer coded all 16.** There was no second coder and no inter-rater check. This is a
   real weakness in a study that reports frequency counts.
4. **No statistical claim is possible.** 16 documents, non-randomly selected, skewed by group and era,
   cannot support inference about a population. No confidence intervals are given because they would be
   meaningless.
5. **Search coverage is bounded.** Documents were located by search, not by exhaustive enumeration of
   TED, UNGM, Contracts Finder or national portals. **A requirement not found here may exist in
   abundance elsewhere.** This is the single largest threat to the negative findings in
   `05` (cryptographic verification 0/16) and `06` (security certification 0/16).

## 7. Unvalidated hypotheses

Explicitly labelled as unvalidated, so they are not mistaken for findings.

| # | Hypothesis | Status | What would test it |
|---|---|---|---|
| H1 | Buyers would pay for competence management software | **Unvalidated.** No document prices it; T05 preferred a short summary over full CVs | Buyer interviews — **not conducted, not claimed** |
| H2 | Signed delivery verification would win contracts | **Contradicted by available evidence** (E7/E8 = 0). Only a judicial/evidentiary requirement could revive it | Judicial procurement requiring an integrity artefact |
| H3 | LSPs lose bids for record-keeping failures | **Unvalidated.** No award notice in the sample gives reasons for rejection | Award-notice rejection reasons; LSP interviews |
| H4 | Institutions buy translation software | **Not supported.** 0 of 16 procures software; the one tooling procurement found was rejected as out of scope | Institutional software procurement data |
| H5 | Compliance/evidence export is a differentiator | **Unvalidated.** Export is cheap to build; no evidence competitors lack it. No competitor product was tested | Competitor analysis — **not performed** |
| H6 | The competence gap is a genuine product gap, not a service gap | **Partly contradicted.** PDFs and email currently satisfy T05, and possibly others | Win/loss data from LSPs |

## 8. Things this research did not do

- **No interviews, no buyer conversations, no supplier conversations.** None are claimed anywhere.
- **No competitor product testing.** Phase 29 analysed competitor *published documentation*; this phase
  did not evaluate any product.
- **No pricing research.** No document in the sample establishes willingness to pay.
- **No market sizing.** Any figure would be unsupported.
- **No implementation.** Brief §17 and the standing constraints forbid it; `08` recommends scope only.
- **No claim of regulatory compliance** of any kind, on any party's behalf.

## 9. How confident should a reader be?

| Finding | Confidence | Why |
|---|---|---|
| Buyers require revision before delivery | **High** | 13/16, multiple current class-A sources, verbatim clauses |
| Buyers require named linguists and CVs | **High** | 11/16, includes 2025 class-A sources (T01, T04, T08, T10) |
| Independent reviser required | **Moderate** | 6 strong, but T10 explicitly contradicts; not universal |
| No cryptographic verification required | **Moderate-high** | 0/16 across current and older documents — but bounded by search coverage (§6.5) |
| No security certification required | **Moderate** | 0/16, same bound; absence may reflect that specs were not obtained for T13/T14/T17 |
| Records must exist and be producible | **Moderate** | 8/16 have some production right, but mostly implied |
| Competence management is the top priority | **Moderate, conditional** | Depends heavily on the international-organisation skew (§3) and on H6 being false |
| Audit history / retention matter | **Low** | 0 strong, 1 weak; effectively no evidence |
| Positioning should be "qualified people, fast delivery, paperwork" | **Provisional** | §14 of the brief; requires owner decision and, ideally, buyer validation |

**The honest summary:** the positive findings (revision, named linguists, CVs, qualification thresholds,
turnaround) are robust enough to act on. The negative findings (no cryptographic verification, no
security certification) are strong within this sample but bounded by search coverage and by six
partially-accessed documents. The **prioritisation** in `08` is the weakest part of the package — it
depends on judgement about weighting, not on the counts alone.
