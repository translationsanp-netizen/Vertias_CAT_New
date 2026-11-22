# Phase 21 — Enterprise Linguistic Quality Management, MQM Evaluation & Reviewer Calibration

**Status:** implemented on branch `arena/c18f8768-vertias-cat-new`, pull request open and **unmerged**.
**Base:** `main` @ `99da996dd76187b25a6f626523c12e7d9da56fe2` (Phase 20 merged).
**Migrations:** `0034_linguistic_quality_mqm` (ten tables; downgrade fails closed) and
`0035_quality_adjudication_pair` (review correction: canonical adjudication pair, genuine merged outcome,
merge provenance; **no new table**; downgrade fails closed while a merged outcome exists).
**Review corrections:** §1.5.1 (a real `merged` outcome), §1.7 (document-level analytics scope, revision
author attribution, assignment-checked client summary) and §5.1 (what changed after review and how it was
verified).
**Acceptance correction (editor integration):** §1.6.1 traces the exact editor data path and records the
three defects it exposed — the frontend mapper dropped the field, `open_findings` counted settled findings,
and the grouped query was not bounded by the requested window — all fixed, with the test matrix in §1.6.1 and
the summary in §5.2.
**Deployment state (stated precisely, see §1.10):** this phase was **not** deployed to staging or
production, and no hosting configuration, `render.yaml`, scheduler or infrastructure was changed. It does
**not** follow that "no deployment of any kind occurred": pushing the branch caused CI to build **automated
preview deployments** of the frontend for each commit — a Cloudflare Pages **branch preview**
(`arena-c18f8768-vertias-cat-n.tmu-cat-staging-frontend.pages.dev`, plus a per-deployment
`<hash>.tmu-cat-staging-frontend.pages.dev` URL) and a Vercel **preview** (a
`…-git-arena-c18f…vercel.app` hostname). A preview is neither the staging backend nor production; the
approved isolated staging topology — Cloudflare Pages (`tmu-cat-staging-frontend.pages.dev`), Render Free
**Docker** backend (`vertias-cat-staging-api.onrender.com`), **Neon PostgreSQL** and Cloudflare R2 Standard
(`tmu-cat-staging-artifacts`, prefix `tmu-cat-staging/`) — is used as-is and gains nothing: no scheduler is
activated, `render.yaml` is untouched, and no paid service, broker or external AI service is introduced.

---

## 1. Architecture decision record (ADR-21)

### 1.1 Context — what already exists, and why it is not the answer

The platform already has a **deterministic QA engine** (`backend/app/qa/engine.py`, surfaced as
`qa_findings`) that answers a narrow, mechanical question: *does this target text violate a rule the
software can check by inspection?* It is excellent at what it does — tag integrity, placeholder parity,
digit parity across Arabic-Indic/Persian/Pashto numerals, forbidden/preferred terminology, URL and email
preservation, repeated words, bracket balance, whitespace boundaries, terminal punctuation, target-length
expansion, document-wide inconsistency. Its severities are `error | warning | info`, and every finding is
attributable to a `rule_id`, not to a person.

That model cannot represent a **human linguistic judgement**: "the second clause omits the
qualification *subject to ministerial approval*, which is a critical omission in a legally binding
instrument" is not a rule violation and has no `rule_id`. It is one reviewer's opinion about meaning,
with an explanation, a category from a shared taxonomy, a severity on a shared scale, and an identity
behind it. Conflating that with `qa_findings` would have three consequences, every one of them bad:

1. **The severity scale would be destroyed.** `error/warning/info` is a *machine-actionability* scale
   ("blocks export" / "warn" / "informational"). MQM severities are a *translation-quality* scale
   (Critical/Major/Minor/Neutral-informational). Mapping one onto the other means `error` has to mean
   both "a placeholder is missing so export must fail closed" and "a reviewer thinks this is a serious
   mistranslation", and then neither claim is trustworthy.
2. **Deterministic and human signals could not be visually distinguished**, which Phase 21 explicitly
   requires. A translator must be able to tell "the machine blocked this" from "a colleague disagrees
   with this".
3. **The existing override mechanism would be overloaded.** `qa_findings.overridden` exists so an
   authorised user can dismiss a *rule* with a reason. A reviewer's finding has a different lifecycle
   (dispute → adjudicate → lock → reopen), and "overridden by PM" is not one of its states.

So: **a new, additive subsystem that owns human linguistic evaluation, and nothing else.** The
deterministic engine keeps its tables, its rules and its export gate. The two are joined only at the
presentation layer (a segment shows both, styled differently) and in the documented fact that a
deterministic `error` still blocks export regardless of any MQM score.

### 1.2 Decision — four immutable-versioned configuration objects and three workflow objects

New package `backend/app/mqm/`:

| Module | Responsibility |
| --- | --- |
| `framework.py` | MQM taxonomy: categories, severities, custom domain categories, definition validation, canonical JSON + SHA-256 digest. |
| `scoring.py` | Scoring profiles: category × severity weights, normalisation unit, thresholds, pass/fail, **transparent** calculation breakdown. Pure functions. |
| `agreement.py` | Reviewer agreement: pairwise exact/adjacent agreement, Cohen's κ, calibration comparison. Pure functions. |
| `__init__.py` | Re-exports; no side effects. |

Ten additive tables (migration `0034_linguistic_quality_mqm`):

| Table | Purpose |
| --- | --- |
| `quality_frameworks` | Organisation-scoped container for a taxonomy (key + name + state). |
| `quality_framework_versions` | Immutable-once-published definition: categories, severities, weights baseline, `definition_json` + `definition_sha256`. |
| `quality_scoring_profiles` | Organisation-scoped container for a scoring policy. |
| `quality_scoring_profile_versions` | Immutable-once-published scoring policy: weights, normalisation, thresholds, `definition_json` + `definition_sha256`. |
| `quality_evaluations` | **One reviewer's independent evaluation** of one document: framework version + profile version **snapshotted by FK and by denormalised digest**, computed score, outcome, state, `version` for optimistic concurrency, lock/reopen evidence. |
| `quality_findings` | One MQM finding: segment, revision, category, severity, explanation, reviewer, **evidence snapshot** (source + target text at evaluation time), resolution state, internal note. |
| `quality_evaluation_events` | Append-only evaluation lifecycle evidence (submitted / locked / reopened / adjudicated). |
| `quality_adjudications` | Disagreement / appeal / calibration adjudication: two evaluations, adjudicator, decision, reason, locked flag. |
| `quality_calibration_exercises` | A calibration round: framework version, reference evaluation (optional), participants, state. |
| `quality_calibration_submissions` | One reviewer's submission to a round, with the agreement statistics computed at submission time. |

Plus one nullable column: `projects.quality_settings_json` (client-visibility policy). Additive and
reversible; no existing row is rewritten.

### 1.3 Why versions are immutable, and why a score can never silently change

A weighted score is only meaningful relative to the weights, the normalisation unit and the threshold
that produced it. If an administrator edits a profile in place, every historical score becomes a claim
about a policy that no longer exists — silently. Phase 21 forbids that, so:

* a framework or scoring profile is **edited by publishing a new version**, never by mutating a
  published one (`WORKFLOW_VERSION_IMMUTABLE`-style guard, `QUALITY_VERSION_IMMUTABLE`);
* publishing computes `definition_sha256` over canonical JSON, and the stored `definition_json` is the
  exact bytes hashed, so the digest is verifiable rather than decorative;
* an evaluation stores `framework_version_id`, `scoring_profile_version_id`, both digests, the
  **resolved weight matrix**, the normalisation unit, the raw word/segment counts, per-severity error
  counts, the weighted point total, the normalised score, the threshold, the outcome and a
  `calculation_json` step-by-step breakdown. Recomputing from that row reproduces the number exactly;
* locking freezes it: a locked evaluation is read-only until an authorised **reopen** with a mandatory
  reason, which is audited and preserved in `quality_evaluation_events` (the previous score is *not*
  deleted — the event records both).

### 1.4 Scoring model (deliberately arithmetic, deliberately visible)

```
points        = Σ (count[category][severity] × weight[category][severity])
units         = normalisation unit (segments evaluated, or source words evaluated)
normalised    = points × (1000 / units)      # per_1000_words, per_1000_segments
              = points / units               # per_segment
              = points                       # raw
outcome       = fail if normalised > fail_above
                fail if count[severity=critical] > critical_limit
                fail if count[severity=major]    > major_limit
                pass otherwise
```

All of it is returned as `calculation` so a PM can see *why* a document scored 12.4 against a threshold
of 10.0 and, crucially, *which categories* produced the points. Weights are integers 0–1000; a weight of
`0` means "record the finding, it does not contribute points" (used for the Neutral-informational
severity, which is a note, not an error). Severities other than Neutral must have a positive weight —
a Major finding that contributes nothing is a configuration lie, and it is refused at publish time.

### 1.5 Reviewer independence, adjudication and separation of duties

* **An evaluation is one reviewer's work.** Two reviewers on the same document produce two evaluation
  rows; neither may edit the other's findings. Attempting it is `QUALITY_SEPARATION_OF_DUTIES` (403),
  not a silent merge.
* **Disagreement detection** is structural, not statistical: when a document has two or more submitted
  evaluations whose scores differ by more than the project's tolerance, or whose severity assignments
  differ on the same segment/category, the pair is surfaced as a disagreement requiring adjudication.
  Detection never mutates either evaluation.
* **Adjudication** is performed by an authorised role (`admin`, `pm`, `platform_admin`), must not be one
  of the disputing reviewers, requires a reason, and records the decision. Four decisions are accepted:
  `uphold_a`, `uphold_b`, `rejected`, and `merged`. The first two designate a winner, which is then locked
  and `final` while the other stays as superseded evidence; `rejected` closes the dispute without naming a
  winner. `merged` is described in §1.5.1 — it is a genuine combination, never "we picked A".
* **A dispute has one identity.** The pair is canonicalised to `(LEAST(id), GREATEST(id))` before insertion
  and uniqueness checking, and stored in dedicated `pair_lo_id` / `pair_hi_id` columns with a unique key on
  `(pair_lo_id, pair_hi_id, trigger)` plus `CHECK (pair_lo_id < pair_hi_id)`. Submitting `(A, B)` and
  `(B, A)` therefore addresses the same record: a retry, a double-click, or two adjudicators working in
  opposite orders cannot record two decisions for one dispute, and a decided pair cannot be overwritten.

#### 1.5.1 What `merged` actually does

The first Phase 21 head mapped `merged` onto evaluation A and superseded B: that is *selecting A*, and
describing it as a merge destroyed B's contribution while claiming to preserve it. An independent review
called this out, and it is now implemented rather than re-labelled:

* a **new** `quality_evaluations` row is created, linked back through `merged_from_a_id`,
  `merged_from_b_id` and `merged_at`;
* it receives the **union of both evaluations' findings**, every non-withdrawn finding from each side
  copied verbatim (category, severity, explanation, preserved evidence, resolution) with
  `quality_findings.source_finding_id` naming the finding it came from, so the combination is auditable
  line by line. Reviewer `internal_note` text is *not* copied: a private note written for one reviewer's
  eyes is not evidence;
* it is scored by exactly the same engine as any other evaluation, from those combined findings, and
  locked and marked `final` when `lock_final` is set;
* **both** originals are marked `superseded` and keep their own findings untouched, forever;
* a `quality_evaluation_events` row of type `merged` (a new event type, added by `0035`) plus an
  `audit_events` row record who merged what, why, and how many findings were carried from each side;
* `ck_quality_adjudication_decision` requires `merged_evaluation_id` when `decision = 'merged'`, so the old
  "elect A and call it a merge" shape is no longer representable in the database;
* a merge across two different framework or scoring-profile versions is **refused** (`409`,
  `QUALITY_ADJUDICATION_INVALID`) before anything is written: the category sets would not match, and the
  alternative — dropping or zero-scoring the unrepresentable findings — would produce an authoritative
  score that silently omits defects. Upholding one side is still allowed across versions, because it
  combines nothing.

There is still **no automatic and no AI adjudication**: the merge is a named human act with a reason.
* **Reopening** requires `admin`/`pm`, a reason of at least 8 characters, and produces both an
  `audit_events` row and a `quality_evaluation_events` row. A reviewer cannot reopen their own locked
  evaluation.
* **Calibration** rounds let several reviewers evaluate the same reference work; agreement is computed
  with the existing-honesty rule that a κ of 0 with one rater is not a number, so it is reported as
  `null` with an explicit reason rather than as a fabricated perfect agreement.

### 1.6 CAT editor integration — two signals, never one colour

A segment carries **deterministic QA** (`has_blocking_qa`, `qa_warning_count`, plus per-rule findings)
and **human linguistic quality** (open MQM findings by severity, evaluation/lock state) as *separate*
fields, rendered as separate indicators with distinct iconography and colour families:

| Signal | Source | Marker |
| --- | --- | --- |
| Blocking deterministic error | `qa_findings` severity `error` | red `QA Error` badge, existing behaviour |
| Deterministic warning | `qa_findings` severity `warning` | amber `N warn` badge, existing behaviour |
| Human MQM finding | `quality_findings` | **outlined** teal/violet `MQM` badge with severity counts, tooltip naming the category and severity |

Clicking the MQM badge opens the finding panel — a **separate MQM tab** in the editor dock, next to (not
inside) the existing `QA & Export` tab: category, severity, explanation, reviewer, resolution state, the
evaluation state and the preserved source/target evidence, plus the superseded findings kept as read-only
evidence. The internal note is shown only to internal roles, and the panel never renders an empty list as
"clean": it says no reviewer recorded a finding, which is not a certification. The deterministic findings
keep their existing panel and their existing override flow. Neither panel can edit the other's data.

Exported helpers (`linguisticQualityBadgeText`, `linguisticQualityBadgeClass`, `linguisticQualityTitle` in
`SegmentGrid.tsx`) are unit-tested against the two claims that matter: a segment nobody evaluated shows
**no** badge (rather than `MQM 0`, which would read as "a human confirmed this is clean"), and the human
badge class never reuses the filled `badge-danger` / `badge-warning` machine classes.

Performance: the segment query gains **one** grouped aggregate over `quality_findings` joined to
evaluations, **scoped to the requested window** (`segment_id IN (this page)`) — not a per-segment query, and
not a whole-document rollup either. The DTO gains a small `linguistic_quality` object. Both the
large-document performance test and the PostgreSQL 16 suite assert that the aggregation is bounded by the
page rather than by the document.

#### 1.6.1 The exact data path (traced, not assumed)

```
GET /api/v1/documents/{document_id}/segments?offset=&limit=
  → routers/documents.py::list_document_segments           (document access check)
  → segment_service.query_document_segments(…, quality_loader=_window_quality)
        1. reads the page (the existing segment query, unchanged)
        2. calls quality_loader([ids of the rows just read])
  → quality_service.open_finding_counts(org, segment_ids=window) — ONE grouped SELECT
        SELECT quality_findings.segment_id, severity, count(*)
          FROM quality_findings JOIN quality_evaluations ON …
         WHERE organisation_id = :org
           AND segment_id IN (:this_page_segment_ids)      ← bounded by the window
           AND resolution = 'open' AND quality_evaluations.state != 'superseded'
         GROUP BY quality_findings.segment_id, quality_findings.severity
  → segment_service.serialize_segment_dto(…, linguistic_quality=window_quality.get(segment.id))
  → SegmentDto.linguistic_quality {open_findings, critical, major, minor, neutral, max_severity}
```

The window is read first and the aggregation is loaded afterwards, from the ids actually returned. That
ordering is deliberate: the page is defined by filters the quality query must not duplicate (search, status,
story, QA, origin, repetition, comments, tracked changes, ordering, offset and limit), so deriving the ids
from the page is the only way to guarantee the aggregation covers exactly the rows the caller receives. A
`segment_id IN (…)` filter also uses the `quality_findings(document_id, segment_id)` index rather than
scanning every finding in the document.

`document_quality_index()` still exists and still returns a document-wide rollup (per-segment map plus the
evaluation-state summary) for callers that genuinely want one; the paginated editor no longer calls it, and
the click-through panel routes through `open_finding_counts` with a one-segment window. All three paths share
one predicate, so the number in the badge, the number in the panel and the number in a rollup cannot
disagree about what "open" means.

Association is by `quality_findings.segment_id` — the grouping key — so a finding can only ever decorate
the segment it was recorded against; the map is looked up by `segment.id` when the DTO is serialised.
Deterministic QA stays in `qa_findings` / `has_blocking_qa` / `qa_warning_count` and is never folded into
`linguistic_quality`.

Three defects were found while tracing that path, and all three are fixed here:

1. **The frontend mapper silently dropped the field.** `mapSegmentDto` in `frontend/src/api/client.ts`
   copied every other property but not `linguistic_quality`, so the badge could never appear in the running
   application even though the API served the data. It is now mapped (with `max_severity` validated against
   the closed severity set). A mapper that drops a field is indistinguishable, from the user's side, from a
   backend that never sends one — which is exactly why the frontend test asserts against a captured API
   payload rather than a hand-built object.
2. **`open_findings` counted findings that were no longer open.** The aggregate excluded only `withdrawn`
   (and superseded evaluations), so a finding a reviewer had marked **resolved**, or an adjudicator had
   **rejected**, still produced `MQM 1` on the segment — while the click-through panel, which lists the rows,
   read as settled. The predicate is now `resolution = 'open'` (an allow-list, so a future resolution is not
   silently treated as outstanding work), and the severity counts use the same predicate, so the badge, its
   tooltip and the panel cannot disagree.

Settled findings are **not** hidden or deleted: they remain readable in the panel, labelled with their
resolution and rendered muted/struck-through as evidence, and the empty state distinguishes "no reviewer
recorded anything" from "everything recorded was settled". The panel's own `quality` block is now answered by
`segment_quality_summary` — the same predicate, narrowed to the inspected segment — instead of recomputing
the whole-document index on every click.

3. **The aggregate was not window-scoped.** It filtered by `organisation_id` and `document_id`, so every
   paginated editor request aggregated the findings of the **entire document** before returning 100 rows — one
   statement (no N+1), and functionally correct, but a scan whose cost grew with the document rather than with
   the page. The query is now filtered by `segment_id IN (the ids of the rows being returned)`
   (`open_finding_counts`), still one grouped statement, with the same open-only predicate and the same
   segment-id association. The page is read first and the aggregation loaded from the ids it returned, so the
   window is exactly what the caller receives — filters, ordering, offset and limit included.
   `document_quality_index()` remains available as an explicit whole-document rollup.

Test evidence (all run on this branch):

| Claim | Test |
| --- | --- |
| A real finding lands on the correct segment and on no other | `tests/integration/test_phase21_linguistic_quality.py::test_a_real_finding_appears_on_the_correct_editor_segment_only` |
| Unevaluated segments carry a zeroed signal, not a missing field | `…::test_editor_window_reports_no_findings_without_inventing_any` |
| Resolved / accepted / rejected / withdrawn stop driving the badge, but stay readable | `…::test_settled_findings_stop_driving_the_editor_badge` |
| Withdrawn and superseded findings never reach the badge | `…::test_withdrawn_and_superseded_findings_never_reach_the_editor_badge` |
| Association holds across a 200+ segment window | `…::test_a_large_editor_window_associates_every_finding_with_its_own_segment` |
| The badge appears on the right row from a real API payload; no badge on clean rows | `src/test/phase21_quality_ui.test.tsx` → "Phase 21 editor integration with the real segment API payload" |
| Panel distinguishes "nothing recorded" from "everything settled" | same file, `distinguishes 'nothing was recorded' from 'everything was settled'` |
| One grouped statement per editor window (1,200 segments), filtered by `segment_id IN (…)` with exactly the page's ids bound and `document_id` absent | `tests/performance/test_phase21_quality_scale.py::test_1200_segment_document_serves_a_quality_laden_window_in_one_query` |
| Findings inside and outside the requested window: the SQL is window-scoped, the badges are correct, and a later page slices a different 100 segments | `tests/integration/test_phase21_linguistic_quality.py::test_the_quality_query_is_scoped_to_the_requested_window` |
| Window scope is real SQL on PostgreSQL 16, and the same rows are invisible to the window query but visible to the whole-document rollup | `tests/postgres/test_postgresql16_linguistic_quality.py::test_pg16_window_scope_aggregates_only_the_requested_segments` |
| The click-through panel scopes to the segment, not the document | `…::test_click_through_panel_scans_the_segment_not_the_document` |
| "Open only" is enforced by PostgreSQL 16, on real rows | `tests/postgres/test_postgresql16_linguistic_quality.py::test_pg16_editor_signal_counts_only_open_findings` |

### 1.7 Analytics and privacy

Aggregation levels: segment, document, project, language pair, translator, reviewer, organisation.
Metrics: weighted/normalised score trends, category recurrence, severity distribution, threshold
breaches, reviewer agreement, and improvement over time (first vs latest evaluation of the same
document). Everything is computed by grouped SQL over the same tables, scoped by organisation *and* by
the actor's **document** visibility.

**Scope is the document, not the project — this was a review finding.** The first head scoped analytics to
projects the actor was assigned to, then aggregated every evaluation *in those projects*. Two documents in
one project can be assigned to two different reviewers, so that let one reviewer read another's evaluations,
findings, trends and per-person figures. The boundary is now the document: a single `_document_scope(actor)`
subquery, built from `source_file_versions` joined to `projects` and filtered by the same
`sfv_assignment_predicate` that guards the document endpoints themselves (managers organisation-wide;
reviewers their reviewer assignments *and* documents they translated; translators only their translator
assignments; clients and any other role an empty scope). Every aggregate filters on
`quality_evaluations.document_id` / `quality_findings.document_id`, so the summary, category breakdown,
trends, improvement-over-time, per-project breakdown, reviewer rows, translator rows and the document list
can never disagree with the detail endpoints. An empty scope is the safe default: a role that is not
recognised sees nothing rather than everything.

**Translator attribution follows the judged revision.** Per-translator figures join
`quality_findings.revision_no → segment_revisions.author_id`, i.e. the author of the exact revision the
finding was raised against — never `source_file_versions.assigned_translator_id`, which answers "who holds
this document now" and would silently move one person's defects onto whoever was assigned after a routine
reassignment. A revision with no recorded author (a deleted user, an imported segment) is reported in an
explicit `unattributed` bucket with no id and no name: the count is real, the owner is unknown, and
inventing one would be a fabricated performance record.

Privacy is a rule, not a setting: named reviewer/translator rows are returned only to `admin`/`pm`
(and `platform_admin` for their own organisation). Everyone else gets aggregate counts with
`anonymised: true` and no identities. Internal reviewer notes (`quality_findings.internal_note`) are
never serialised to a client, and the client-visible summary endpoint requires an explicit
`projects.quality_settings_json.client_visible = true`; otherwise it returns a policy refusal rather
than an empty-but-successful payload that could be mistaken for "no quality issues".

**The client summary needs an assignment, not just a tenant — this was a review finding.** Reviewer access
to `GET /api/v1/quality/client-summary/{project_id}` previously required only that the reviewer belonged to
the organisation, so any reviewer could read any project's client-facing figures. A reviewer must now hold
at least one document in the requested project under the same `_document_scope` predicate, and an
unassigned reviewer receives `404` — identical to a missing project, so the endpoint does not disclose the
existence of projects they are not on either. Their payload is further limited to their own documents
(managers and clients remain project-wide by policy), so passing the assignment check cannot widen into a
whole-project read. The policy gate is checked *after* the assignment gate, so "visibility disabled" can
never be used to probe which projects a reviewer is assigned to.

### 1.8 Rejected alternatives

| Alternative | Why rejected |
| --- | --- |
| Reuse `qa_findings` with new severities | Destroys the machine-actionability scale on which the export gate depends; breaks every existing count, badge and report; cannot attribute a finding to a reviewer without polluting a rule-based table. |
| Store only the score, recompute weights on read | Historical scores would change whenever a profile is edited — explicitly forbidden. |
| A separate quality database/service | Second source of truth; the tenant, audit and assignment guarantees already exist in this database. |
| Free-text categories | Analytics on free text is fiction. Categories are a closed, versioned set with an explicit `custom` extension mechanism scoped per framework. |
| Auto-adjudication by score comparison | A disagreement is a *linguistic* dispute; picking the higher or lower score silently would be an invented decision. Adjudication is a named human act with a reason. |
| Statistical disagreement detection only | Requires a sample size that most documents do not have; structural comparison (same segment + category, different severity; score delta beyond tolerance) is explainable to a reviewer. |
| Client portal shows raw reviewer notes | Leaks internal process commentary; only an explicit project policy may expose a summary. |

### 1.9 Non-goals (honoured)

No Redis/Celery/RabbitMQ/Kafka or any broker; no background loop, no scheduler activation (Phase 20's
`provider = none` stays the default); no external AI service or paid service; no SMTP activation; no
TMU/ANP or production access; no staging infrastructure change; no weakening of existing authorisation,
audit, delivery or tenant-isolation guarantees; no change to the deterministic QA engine's behaviour.

### 1.10 Deployment reporting — an earlier claim was wrong, and is corrected here

An earlier revision of this ADR said only "deployment impact: none". That wording was read by a reviewer as
claiming **no deployment of any kind occurred**, which is false, and the claim is corrected rather than
qualified:

| Environment | What happened | Evidence |
| --- | --- | --- |
| **Cloudflare Pages branch preview** | **A preview deployment was created automatically** for commit `224255d` (and earlier commits on the branch). It is a preview of the *frontend only*. | `Cloudflare Pages` check run, conclusion `success`, output "Deploy successful! / Preview URL `https://1814e575.tmu-cat-staging-frontend.pages.dev` / Branch Preview URL `https://arena-c18f8768-vertias-cat-n.tmu-cat-staging-frontend.pages.dev`" |
| **Vercel preview** | A preview deployment was created for the same commit (`vertiascatnew-git-arena-c18f-902f42-…vercel.app`). Also frontend-only, also not production. | `Vercel` and `Vercel Preview Comments` check runs, both `success` |
| **Cloudflare Pages production** (`tmu-cat-staging-frontend.pages.dev`) | **Not** deployed by this phase. No production promotion was performed. | No production promotion step was run; only branch-preview deployments are recorded for this commit |
| **Backend staging** (Render, `vertias-cat-staging-api.onrender.com`) | **Not** deployed. `render.yaml` unchanged; no service was created, restarted or redeployed. | no Render deploy step in this work |
| **Schedulers / infrastructure** | Nothing activated; no plan, domain, DNS, environment variable or hosting setting was changed. | — |

So the accurate statement is: **automated CI preview deployments of the frontend did occur and are
acknowledged; no staging backend deploy, no production deploy, no infrastructure or hosting-configuration
change, and no manual deploy of any kind was performed.** The preview URLs are *not* evidence that this
phase is live in staging, and they are not the staging backend: the Phase 21 API surface exists only in the
branch's code until a deliberate deploy is approved.

---

## 2. Data model

### 2.1 `quality_frameworks` / `quality_framework_versions`

`quality_frameworks`: `id`, `organisation_id` (FK CASCADE), `framework_key` (≤64),
`name`, `description`, `state ∈ {active, archived}`, timestamps.
`UNIQUE (organisation_id, framework_key)` — a tenant cannot have two frameworks with one key.

`quality_framework_versions`: `framework_id` (FK CASCADE), `version_number ≥ 1`,
`status ∈ {draft, published, archived}`, `definition_json`, `definition_sha256` (64 hex),
`category_count`, `custom_categories_json`, `published_by/at`, `created_by/at`.
`UNIQUE (framework_id, version_number)`. A published version is immutable; only one version per
framework may be `published` at a time (enforced in the service with a conditional `UPDATE`, plus a
partial-unique index where the dialect supports it — SQLite and PostgreSQL 16 both do).

### 2.2 `quality_scoring_profiles` / `quality_scoring_profile_versions`

Profiles carry the weight matrix, the normalisation unit and thresholds. A version stores
`weights_json`, `normalisation ∈ {per_1000_words, per_1000_segments, per_segment, raw}`,
`fail_above` (0–10000, two decimals stored as integer ×100 to avoid float drift),
`critical_limit`, `major_limit`, `definition_json`, `definition_sha256`, `status`, timestamps.

### 2.3 `quality_evaluations`

`organisation_id`, `project_id`, `document_id`, `reviewer_id`, `framework_version_id`,
`scoring_profile_version_id`, `framework_sha256`, `profile_sha256`, `evaluation_unit
∈ {segment, document}` (what was evaluated is recorded, not inferred), `segments_evaluated`,
`words_evaluated`, `state ∈ {draft, submitted, locked, reopened, superseded}`,
`counts_json` (category × severity), `weighted_points`, `normalised_score_milli` (score ×1000 as an
integer, so comparisons are exact on both dialects), `threshold_milli`, `outcome ∈ {pass, fail, pending}`,
`calculation_json`, `version` (optimistic concurrency), `submitted_at`, `locked_at`, `locked_by`,
`reopen_count`, `reopened_at`, `reopened_by`, `reopen_reason`, `final` (bool, set by adjudication),
timestamps. `UNIQUE (document_id, reviewer_id, framework_version_id, scoring_profile_version_id)` —
one reviewer cannot create duplicate evaluations for the same configuration (a second attempt returns
the existing one or a 409, never a duplicate).

### 2.4 `quality_findings`

`organisation_id`, `project_id`, `document_id`, `segment_id`, `evaluation_id`, `reviewer_id`,
`source_finding_id` (set on a finding copied into a merged evaluation: names the finding it came from),
`revision_no`, `category`, `severity ∈ {critical, major, minor, neutral}`, `explanation`,
`evidence_source_text`, `evidence_target_text` (**the preserved source and translated text at the
moment of the finding**, so a later edit cannot rewrite the evidence), `resolution ∈ {open, accepted,
rejected, resolved, withdrawn}`, `resolved_by/at`, `resolution_note`, `internal_note`,
`segment_ordinal`, timestamps. Indexes for per-document severity, per-segment, per-evaluation.

### 2.5 `quality_evaluation_events`, `quality_adjudications`, calibration

`quality_evaluation_events`: append-only `event_type ∈ {created, submitted, locked, reopened,
adjudicated, superseded, merged}`, actor, reason, `metadata_json`.
`quality_adjudications`: `document_id`, `evaluation_a_id`, `evaluation_b_id` (the arguments exactly as
submitted, for the audit trail), `pair_lo_id` / `pair_hi_id` (**the canonical identity**: `LEAST` and
`GREATEST` of the two ids), `trigger ∈ {disagreement, appeal, calibration}`, `adjudicator_id`, `decision
∈ {uphold_a, uphold_b, merged, rejected}`, `reason`, `final_evaluation_id`, `merged_evaluation_id`,
`locked`, timestamps. `UNIQUE (pair_lo_id, pair_hi_id, trigger)` — not on the ordered pair — is what makes
"one dispute, one decision" a database guarantee, and `CHECK (pair_lo_id < pair_hi_id)` refuses a row that
bypasses the service. `ck_quality_adjudication_decision` requires `merged_evaluation_id` when the decision
is `merged`, so a merge always names the evaluation it produced.
`quality_calibration_exercises`: `framework_version_id`, `scoring_profile_version_id`, `document_id`,
`reference_evaluation_id`, `state ∈ {open, closed}`, `participants_json`, timestamps.
`quality_calibration_submissions`: `exercise_id`, `reviewer_id`, `evaluation_id`, agreement statistics
(`agreement_json`, `exact_agreement_milli`, `adjacent_agreement_milli`, `kappa_milli` nullable).
`UNIQUE (exercise_id, reviewer_id)`.

---

## 3. API surface

All under `/api/v1/quality`, literal paths registered before `{id}` segments (the Phase 19/20 rule,
with a regression test).

| Method | Path | Roles |
| --- | --- | --- |
| GET | `/quality/frameworks` | internal workspace |
| POST | `/quality/frameworks` | admin/pm |
| GET | `/quality/frameworks/{id}` | internal workspace |
| POST | `/quality/frameworks/{id}/versions` (`?publish=`) | admin/pm |
| GET | `/quality/scoring-profiles` | internal workspace |
| POST | `/quality/scoring-profiles` | admin/pm |
| POST | `/quality/scoring-profiles/{id}/versions` (`?framework_version_id=&publish=`) | admin/pm |
| GET | `/quality/documents/{document_id}/evaluations` | assigned reviewer/pm/admin |
| POST | `/quality/documents/{document_id}/evaluations` | reviewer/pm/admin |
| GET | `/quality/documents/{document_id}/disagreements` | internal workspace, scoped to the document |
| GET | `/quality/evaluations/{id}` | evaluation scope |
| PATCH | `/quality/evaluations/{id}` | **own** evaluation while editable |
| GET | `/quality/evaluations/{id}/events` | evaluation scope |
| POST | `/quality/evaluations/{id}/findings` | **own** evaluation |
| PATCH | `/quality/evaluations/{id}/findings/{finding_id}` | **own** evaluation |
| POST | `/quality/evaluations/{id}/findings/{finding_id}/resolve` | own evaluation, or adjudicator |
| POST | `/quality/evaluations/{id}/submit` | own evaluation |
| POST | `/quality/evaluations/{id}/lock` | admin/pm |
| POST | `/quality/evaluations/{id}/reopen` | admin/pm, reason required |
| POST | `/quality/adjudications` | admin/pm, not a disputant |
| GET | `/quality/adjudications` | internal workspace, scoped to the document |
| GET | `/quality/calibration-exercises` | internal workspace (identities manager-only) |
| POST | `/quality/calibration-exercises` | admin/pm |
| POST | `/quality/calibration-exercises/{id}/submit` | participant reviewer |
| POST | `/quality/calibration-exercises/submit` (`?exercise_id=`) | participant reviewer |
| GET | `/quality/analytics`, `/analytics/categories`, `/analytics/trends` | scoped by role and by **document** visibility (managers organisation-wide; reviewers/translators only their assigned documents; clients nothing) |
| GET | `/quality/segments/{segment_id}/findings` | internal workspace, scoped to the document |
| GET | `/quality/client-summary/{project_id}` | client (policy-gated) or internal |

There is deliberately **no** publish endpoint and no delete: publishing is a `publish` query flag on the
version-create call, and a published version is immutable by construction, so there is nothing to publish
afterwards and nothing that may be removed.

Pagination (`offset`/`limit`, capped), filtering (document, state, severity, category, reviewer,
outcome, threshold breach) and `limit` ceilings are enforced server-side.

---

## 4. Concurrency, locking and history

* `quality_evaluations.version` is a monotone integer. Every mutation is a conditional `UPDATE …
  WHERE id = :id AND version = :expected`, and `rowcount == 0` becomes `409 QUALITY_CONCURRENCY_CONFLICT`.
  Two concurrent finding additions to one evaluation cannot both succeed, and neither can a submit race
  with a lock.
* SQLite write paths take the existing `ensure_sqlite_immediate_write_tx` seam so the local-dev dialect
  serialises writers instead of returning `database is locked`.
* Locking is a conditional `UPDATE` on `state`, not a read-then-write; a second lock attempt is a
  documented `409`, not a silent second lock.
* Reopening increments `reopen_count` and appends an event; history is never rewritten.
* Adjudication is unique per **canonical** evaluation pair, so a double-click, a retry, or two
  adjudicators submitting `(A, B)` and `(B, A)` at the same instant create exactly one decision. The losing
  request gets `409` and the surviving record keeps the `final`/`superseded` state it already applied: the
  winner is decided by the unique index, not by a read-then-write check that two threads can both pass.

## 5. Migration and verification

`0034_linguistic_quality_mqm` creates ten tables and one nullable project column, with CHECK constraints
for every enumerated state, foreign keys with explicit `ondelete`, and the indexes the analytics and
document queries use. It performs **no backfill**: an MQM score that no reviewer produced would be an
invented number.

`0035_quality_adjudication_pair` is the review correction and adds **no table**. It adds
`quality_adjudications.pair_lo_id` / `pair_hi_id` (backfilled from existing rows with `LEAST`/`GREATEST` —
exact, not heuristic: the same expression the service writes), drops the ordered unique key and creates
`UNIQUE (pair_lo_id, pair_hi_id, trigger)` with `CHECK (pair_lo_id < pair_hi_id)`; adds
`quality_adjudications.merged_evaluation_id`; adds `quality_evaluations.merged_from_a_id`,
`merged_from_b_id`, `merged_at` with `ck_quality_evaluation_merge_pair`; adds
`quality_findings.source_finding_id` with an index; and widens `ck_quality_event_type` to admit `merged`.
The backfill touches only the two new columns on rows that already exist — no row is deleted, no score is
recomputed and no finding is rewritten. Its downgrade **fails closed** if any adjudication has used a merged
outcome or any evaluation records merge provenance, because dropping those columns would leave an
evaluation claiming to be a merge with no record of what it merged.

Downgrade **fails closed**: if any framework, framework version, profile, profile version, evaluation,
finding, event, adjudication or calibration row exists, it raises `RuntimeError` *before* dropping
anything, because those rows are the record of who judged what, with which policy, on what evidence.

Verification: `scripts/verify_migrations.sh` (base → head → base → head on SQLite, head
`0035_quality_adjudication_pair`), the PostgreSQL 16 suite (real server via `pgserver`; migration integrity
including the 0035 canonical backfill over a pre-existing decision, table count at head — **84**, unchanged
because 0035 creates none —, constraint enforcement, concurrent conditional-version updates, canonical pair
uniqueness, document-level analytics scope, cross-tenant invisibility) and the full backend/frontend suites.
`scripts/verify_pg16_migrations.py` requires every Phase 21 test case by name — including the two
review-correction cases — so a silently skipped PostgreSQL run fails the CI step instead of reporting green.

| Suite | File | Result |
| --- | --- | --- |
| Domain/unit | `backend/tests/unit/test_phase21_mqm_domain.py` | 33 passed |
| Integration | `backend/tests/integration/test_phase21_linguistic_quality.py` | 41 passed (24 original + 11 review-correction + 5 editor-integration + 1 window-scope) |
| Performance | `backend/tests/performance/test_phase21_quality_scale.py` | 2 passed — exactly **one** `quality_findings` statement per 100-segment editor window of a 1 200-segment document holding 300 findings, **filtered by `segment_id IN (…)` with only that page's ids bound** (200 findings outside the window stay unread), and one segment-scoped grouped statement for the click-through panel; both inside the budget |
| PostgreSQL 16 | `backend/tests/postgres/test_postgresql16_linguistic_quality.py` | 9 passed (5 original + 2 review-correction + 1 editor-signal + 1 window-scope); whole `tests/postgres/` directory 62 passed, 0 skipped |
| Frontend | `frontend/src/test/phase21_quality_ui.test.tsx` | 27 passed (22 + 5 editor-integration); whole frontend suite 168 passed, 3 skipped |

Whole-suite results on this head: backend unit + integration + performance + concurrency **1582 passed,
1 skipped** (the skip is the optional real-Argos engine, unrelated); `scripts/verify_migrations.sh` PASSED
at head `0035_quality_adjudication_pair`; `scripts/verify_postgres16.sh` PASSED (24 passed, embedded
PostgreSQL 16.2); `tsc --noEmit` clean; `npm run build` ✓.

### 5.1 Review corrections (after independent review)

An independent review of the first Phase 21 head found five defects. They are corrected here rather than
argued with, and each correction is paired with a test that would have caught it.

| # | Defect as reviewed | Correction | Evidence |
| --- | --- | --- | --- |
| 1 | Analytics scoped to *projects*, so a reviewer assigned to one document could read every evaluation and finding in that project (summary, categories, trends, improvement, per-project, per-reviewer and per-translator rows) | Scope is now the **document**: one `_document_scope(actor)` subquery on `sfv_assignment_predicate`, applied to `quality_evaluations.document_id` / `quality_findings.document_id` in every aggregate; unrecognised roles get an empty, fail-closed scope | `test_analytics_never_leak_across_documents_in_the_same_project`, `test_detail_endpoints_are_document_scoped_too`, `test_translator_analytics_cover_only_their_own_documents` (integration) and `test_pg16_analytics_scope_is_document_level_not_project_level` (real SQL) — all built on **two documents in one project assigned to two different people** |
| 2 | `client_summary` let any reviewer in the tenant read any project's client-visible figures | A reviewer must hold a document in the project under the same scope predicate; refusal is `404`, identical to a missing project, and the reviewer's payload is limited to their own documents. The assignment gate runs before the policy gate | `test_client_summary_requires_assignment_not_merely_membership` (unassigned → 404, assigned → past the gate, and still refused once the policy is enabled) |
| 3 | `merged` designated evaluation A, superseded B, merged nothing — "select A" described as a merge | A merge now creates a **new** final evaluation holding the union of both sides' non-withdrawn findings, each citing `source_finding_id`, scored by the same engine; both originals are superseded and keep their findings; `ck_quality_adjudication_decision` makes the old shape unrepresentable; a cross-policy merge is refused with `409` | `test_a_merge_creates_a_new_auditable_evaluation_and_preserves_both_originals`, `test_a_merge_is_refused_when_the_two_evaluations_used_different_policies`, `test_pg16_adjudication_pair_migration_is_additive_and_fails_closed` |
| 4 | `UNIQUE (evaluation_a_id, evaluation_b_id, trigger)` was order-dependent: `(A, B)` and `(B, A)` were two disputes, so a concurrent reversed pair could record two decisions and re-point `final`/`superseded` | The pair is canonicalised (`LEAST`/`GREATEST`) before insert **and** stored canonically with `UNIQUE (pair_lo_id, pair_hi_id, trigger)` and `CHECK (pair_lo_id < pair_hi_id)`; a duplicate is refused before any state is touched | `test_a_dispute_has_one_identity_regardless_of_argument_order`, `test_concurrent_reversed_adjudications_create_exactly_one_decision`, `test_a_duplicate_adjudication_cannot_overwrite_final_and_supersession_state`, plus the database-level reversed-duplicate test on PostgreSQL 16 |
| 5 | Per-translator figures credited the *currently assigned* translator, so a reassignment moved existing findings onto someone who never wrote them | Attribution joins `quality_findings.revision_no → segment_revisions.author_id`; a NULL author is reported as an explicit `unattributed` bucket rather than guessed | `test_translator_attribution_follows_the_revision_author_not_the_current_assignment`, `test_findings_without_a_recorded_author_are_reported_as_unattributed` |

No existing assertion was weakened and no test was skipped to make these pass: the pre-existing 24
integration and 5 PostgreSQL tests still pass unchanged, and the totals above are the old counts plus the new
cases. The schema half of corrections 3 and 4 is `0035_quality_adjudication_pair` (§5).

Two real product bugs were found by these suites and fixed in `app/services/quality_service.py`:

1. **A lost update on submit.** `submit_evaluation` recomputed the score in memory and then called the
   conditional `_bump_version` (a raw `UPDATE … WHERE version =`) followed by `session.refresh(row)`. The
   session factory is `autoflush=False` repo-wide, so the pending changes were discarded and the refreshed
   row carried the *draft* figures — a submitted evaluation reported `weighted_points = 0` and an empty
   `calculation_json`. `_recalculate` now flushes before the bump. The same rule applies to every service
   that mutates a row and then bumps a version: enabling autoflush globally would hide it for one caller
   and change write behaviour for all of them, so it was not done.
2. **A crashing severity ranking.** `document_quality_index` compared severities with item access
   (`SEVERITY_RANK[severity]`), so an unrecognised severity raised and took the whole editor query (and
   with it the segment window) down. It now ranks with `.get(severity, 99)`: the worst *recognised*
   severity wins and an unknown one ranks last instead of failing the read.

**API + UI.** The console lives at `/quality` (nav: Governance → Linguistic Quality) and renders frameworks,
scoring profiles with their normalisation stated in words, analytics whose scores are labelled "lower is
better", the trend series, the "is quality improving?" table that refuses a delta from a single evaluation,
and calibration rows whose κ is printed as `not computable — <reason>` rather than as a number. A reviewer
or translator sees the same console with anonymised participant rows; a client account never reaches it.

### 5.2 Acceptance correction — the editor path traced end to end

A second review asked for the editor integration to be **proved**, not asserted: trace the existing
`quality_by_segment` path, connect the grouped query to the real editor response, keep the single grouped
query per window, keep human and machine findings visually distinct, and test a real finding on the correct
segment (plus empty / resolved / withdrawn / large windows). §1.6.1 records the traced path and the
defects it exposed. A follow-up review of that work raised one more: the aggregate was one statement, but
not *bounded* by the requested window (§1.6.1, defect 3) — the 1,200-segment test proved the statement count,
not its scope. All are corrected here:

| # | Defect | Correction | Evidence |
| --- | --- | --- | --- |
| 6 | `frontend/src/api/client.ts::mapSegmentDto` copied every other segment field but **not** `linguistic_quality`, so the MQM badge could never render in the running application although the API served the data | The field is mapped (`mapSegmentLinguisticQuality`), numbers coerced and `max_severity` validated against the closed severity set; the human finding stays in its own field, never merged into `qa_findings` | `phase21_quality_ui.test.tsx` → "serves the API payload through the client and badges only the segment that has findings" (asserts against a captured API body, then asserts the badge exists on ordinal 2 only) |
| 8 | The grouped quality query was **not** window-scoped: it filtered by `document_id`, so every paginated editor request aggregated every finding in the document before returning one page | The page is read first, then `open_finding_counts(segment_ids=this page)` runs one grouped `segment_id IN (…)` statement with the same open-only predicate and segment-id association; `document_quality_index` remains the explicit whole-document rollup, and the panel uses a one-id window | `test_the_quality_query_is_scoped_to_the_requested_window`, `test_pg16_window_scope_aggregates_only_the_requested_segments`, and the strengthened 1,200-segment performance case |
| 7 | `open_findings` counted `resolved`, `accepted` and `rejected` findings — only `withdrawn` and superseded evaluations were excluded — so a settled finding still produced `MQM 1` while the panel showed it as settled: two claims about one segment | The predicate is `resolution = 'open'` (allow-list, so a future resolution cannot silently count as outstanding); severity counts use the same predicate; the panel's `quality` block comes from `segment_quality_summary` (same predicate, narrowed to the inspected segment) instead of recomputing the whole-document index per click; settled rows stay visible as evidence, rendered muted and labelled "Settled" | `test_settled_findings_stop_driving_the_editor_badge`, `test_withdrawn_and_superseded_findings_never_reach_the_editor_badge`, `test_pg16_editor_signal_counts_only_open_findings`, and the panel tests in `phase21_quality_ui.test.tsx` |

Association is proved by segment *identity*, not by position: the integration tests place findings on
non-adjacent ordinals and then check every other segment is zero, and the 200+ segment test compares each
ordinal's badge against the segment ids recorded on the findings.

## 6. Limitations, stated plainly

1. **Agreement statistics need more than one rater.** With a single reviewer, κ is reported as `null`
   with `reason: "insufficient_raters"` — never as 1.0.
2. **The scoring weights are a policy, not a truth.** The platform makes the arithmetic transparent and
   reproducible; it does not claim an industry-standard weight matrix. Defaults are labelled as defaults
   and carry an explicit warning that an organisation should ratify its own.
3. **Disagreement detection is structural.** It compares scores and severity assignments; it does not
   understand meaning. Two reviewers can agree on a score and disagree about everything that matters.
4. **No automatic adjudication and no AI adjudication.** Every decision is a named human act.
5. **Client visibility is opt-in per project and summary-only.** Internal notes are never exposed, even
   to an administrator through the client endpoint.
6. **`normalised_score_milli` is an integer.** Scores are exact to three decimals; the platform does not
   pretend to floating-point precision it cannot reproduce across dialects.
7. **No scheduler, no notification on adjudication.** Adjudication and calibration raise in-app
   notifications only where the existing Phase 19 centre already supports them; nothing is emailed
   without an operator-configured SMTP provider.
8. **The existing deterministic QA gate is unchanged.** A blocking deterministic error still blocks
   export even when an MQM evaluation passes: the machine's structural findings are not purchasable
   with a good linguistic score.
9. **A merge copies findings; it does not de-duplicate them.** Two reviewers recording the same defect on
   the same segment produce two findings in the merged evaluation, and both are counted. That is deliberate
   — they are two independent judgements, and collapsing them by matching text would silently halve the
   defect count — but it means a merged score reflects *everything both reviewers saw*, which can be
   higher than either individual score. The adjudicator sees the carried counts (`carried_from_a`,
   `carried_from_b`) in the response and the audit record before relying on the number.
10. **A merge needs one policy.** Evaluations scored under different framework or scoring-profile versions
    are refused (`409`), because their category sets and weights are not comparable. There is no
    "best effort" cross-version merge: dropping unrepresentable findings would produce an authoritative
    score that omits defects.
11. **A merged evaluation has no reviewer.** Its `reviewer_id` is NULL: the combined judgement belongs to
    the adjudicator, who is named on the `quality_adjudications` row and in the `merged` event. It is
    therefore excluded from per-reviewer rows, which count independent reviewer evaluations only.
12. **Analytics are document-scoped, so a project's headline figure is a sum of documents the actor holds.**
    A reviewer assigned to one of twenty documents in a project sees a project row covering one document,
    not the project's true quality. The manager view remains the project-wide number; the two are not
    meant to agree, and the payload states which scope produced it.
13. **The editor badge counts open findings only, so it is a work-queue signal, not a quality verdict.**
    Clearing the badge means nobody has an outstanding decision on that segment; it does not mean the
    segment is correct, and it does not mean no one ever complained. Settled findings (resolved, accepted,
    rejected, withdrawn) and findings from superseded evaluations stay in the click-through panel as
    evidence, which is why the panel says "no open finding" and deliberately does not say "clean".
14. **The badge is loaded with the segment window, not streamed.** It is correct as of the request that
    fetched the window; a finding settled in another browser does not retract a badge until the window is
    re-fetched. There is no push channel for quality events (deliberately — no broker, no background loop).
