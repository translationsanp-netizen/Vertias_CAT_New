# Phase 38.1 — Visual Review Package

**Product:** VeritasCAT (TMU CAT Studio) · **Branch:** `arena/a110f0a1-vertias-cat-new`
**Review date:** 2026-12-14 · **Status:** capture set approved for review; three defects found in review, fixed, and the affected screens recaptured.

Every image here is the running application. The dataset is the fictional Meridian tenant. Nothing is retouched.

---

## Files in this package

| File | What it is |
|---|---|
| `review/contact-sheet-all-20.png` | All twenty screenshots on one sheet, with capture ID, name and route |
| `review/VISUAL_REVIEW_INDEX.md` | This document — per-screen route, role, state, capability, grade and caution |
| `review/ASSESSMENT.md` | Visual quality, completeness and marketing suitability, judged as an enterprise buyer would |

## Full-resolution references

The request asked for full-resolution copies or direct references for **C17** and **C09**. They are
not duplicated — the originals are the reference, and they are unmodified:

| Capture | File | Size | Why it matters |
|---|---|---|---|
| **C17** | `captures/capture-C17-delivery-attestation.png` | 1440×900, 250,932 B | The differentiator: signed, verified, key id, schema, fingerprint |
| **C09** | `captures/capture-C09-review-queue.png` | 1440×900, 227,720 B | The screen that was broken and is now correct |

---

## 1. Screenshot index

Grade key — **A** leads at hero scale · **B** strong on a capability page · **C** only behind a
limitation note · **D** do not publish yet.

| # | Screen | Route | Role | Workflow state | Capability demonstrated | Grade |
|---|---|---|---|---|---|---|
| **C01** | Operations Dashboard | `/dashboard` | Project Manager (Jonas Weber) | Two active projects in different lifecycle stages; portfolio in flight | Cross-project operational dashboard: 13 computed KPIs, per-project completion, open QA counts, assignment load | **A** |
| **C02** | Project Portfolio | `/projects` | Project Manager (Jonas Weber) | Northbridge Utilities (active) and Atteridge & Vale (in review) | Project portfolio with completion bars, QA gate badges, assigned translator and reviewer per project | **A** |
| **C03** | Project Workflow States | `/projects/{projectId}` | Project Manager (Jonas Weber) | Three documents at three distinct stages of one project | Project workspace showing per-document workflow stage, SHA-256 source identity, QA gates, coverage | **A** |
| **C04** | Project Creation | `/projects` | Project Manager (Jonas Weber) | New project form open, unsubmitted | Real project creation form: client, domain, locale pair, default translator and reviewer, resource creation toggle | **B** |
| **C05** | Translation Workspace | `/projects/{projectId}/documents/{documentId}/editor` | Project Manager (Jonas Weber) | Framework Tender Notice, in review, 88.2% (77/85 words) | CAT editor: segment grid with source and target, 101% Context TM match offered and applicable, terminology panel, per-segment revision badge (r2 · REV), Confirm & Next / Approve / Lock controls | **A** |
| **C06** | Translator Work Queue | `/my-work` | Translator (Layla Haddad) | Assignment-scoped queue for one translator | My Work queue filtered to the signed-in translator's assignments only | **B** |
| **C07** | Translation Memories | `/resources/tm` | Project Manager (Jonas Weber) | Seeded EN→DE master memory, populated | Translation memory list with locale pair, entry counts and concordance access | **B** |
| **C08** | Terminology | `/resources/termbases` | Project Manager (Jonas Weber) | Approved terminology base with 6 concepts / 13 terms | Termbase with per-concept, per-locale preferred and admitted terms and domain classification | **A** |
| **C09** | Review Queue | `/reviews` | Reviewer (Priya Raman) | One document awaiting review, one in review, others in translation | Reviewer workspace: KPIs (assigned, awaiting, pending tracked changes, blocking QA), queue with per-document progress, warnings, latest decision and review-in-editor entry | **A** |
| **C10** | Quality Assurance | `/qa` | Project Manager (Jonas Weber) | QA completed with 0 blocking findings and 4 open warnings | QA findings with severity, blocking state and real rule identifiers, including a genuine terminology violation (German used 'Lieferant' where the termbase requires 'Auftragnehmer'), a number mismatch, a trailing-whitespace mismatch and a length-expansion warning | **A** |
| **C11** | Linguistic Quality | `/quality` | Project Manager (Jonas Weber) | Linguistic quality evaluation recorded against the demonstration content | Linguistic quality surface with evaluation results distinct from automated QA | **C** |
| **C12** | Reports Catalogue | `/reports` | Project Manager (Jonas Weber) | Report catalogue with five report families | Report catalogue of five families, each with sections; subscribable operational reporting | **A** |
| **C13** | Operational Report | `/reports/summary` | Project Manager (Jonas Weber) | Executive portfolio report rendered against seeded data | Rendered report view with real counts drawn from the seeded dataset | **B** |
| **C14** | Workflow Templates | `/workflows/templates` | Project Manager (Jonas Weber) | Workflow templates available for instantiation | Workflow template definitions that drive document lifecycle transitions | **D** |
| **C15** | Sla Escalations | `/workflows/escalations` | Project Manager (Jonas Weber) | Escalation state driven by business calendars | SLA escalation surface computed from due dates and business calendars | **D** |
| **C16** | Deliveries | `/deliveries` | Project Manager (Jonas Weber) | Package DLV-2026-0001 acknowledged by the client | Delivery package with contents, approved revision, per-file SHA-256, immutable delivery history (6 entries) and archive hash | **A** |
| **C17** | Delivery Attestation | `/handover` | Project Manager (Jonas Weber) via the client handover surface | Acknowledged delivery with a valid signed attestation | Signed delivery attestation: 'Signed and verified', Ed25519, key id demo-key-1, schema 1.0, manifest fingerprint, download attestation and public key | **A** |
| **C18** | User Administration | `/admin` | Administrator (Amara Okonkwo) | Six users across five roles plus a client account | User administration: 6 users across admin, project manager, translator, reviewer and client roles, MFA policy state, provisioning form | **B** |
| **C19** | Identity Access | `/admin/identity` | Administrator (Amara Okonkwo) | Identity and access configuration surface | Identity and access configuration: role model and single sign-on configuration state | **B** |
| **C20** | Api Platform | `/admin/api-platform` | Administrator (Amara Okonkwo) | API credentials and webhook configuration surface | API platform administration: credential issuance with scopes and webhook endpoint configuration | **B** |

## 2. What each capture can and cannot support

The `caution` column is the part that prevents an overclaim. Where it is not `null`, the caption on
the website must carry it.

### C01 — Operations Dashboard  ·  grade A

**Strength.** Dense, credible, unmistakably enterprise software. Thirteen computed KPIs plus two live projects. The strongest single image that says 'operations' rather than 'editor'.

**Caution.** The sidebar exposes twelve product areas, which raises expectations for areas that are thin (see C14, C15).

**Placement.** Homepage role: Secondary hero candidate · Capability page: Platform overview

### C02 — Project Portfolio  ·  grade A

**Strength.** Clean portfolio table with named owners (T: Layla Haddad, R: Priya Raman) and QA gate badges. Reads instantly as accountable delivery.

**Caution.** Only two rows, and a large empty area below. Crop to the table for marketing use.

**Placement.** Homepage role: Homepage — capability strip · Capability page: Platform overview, /solutions/lsp

### C03 — Project Workflow States  ·  grade A

**Strength.** Per-document stage, source SHA-256, QA gates and coverage in one view. Three documents at three genuine stages.

**Caution.** Small type at thumbnail scale; needs to be shown large or cropped.

**Placement.** Homepage role: — · Capability page: Platform overview, /platform/workflow

### C04 — Project Creation  ·  grade B

**Strength.** Shows the real creation form with assignment defaults, which is what makes 'accountable delivery' procedural rather than rhetorical.

**Caution.** A modal over a dimmed page. Fine as supporting evidence, not as a lead image.

**Placement.** Homepage role: — · Capability page: /platform/workflow (project setup)

**Recorded limitation.** The form is shown populated-ready but unsubmitted; no project is created during capture, so the demonstration dataset stays reproducible

### C05 — Translation Workspace  ·  grade A

**Strength.** The best image in the set. Segment grid, a 101% Context TM match offered against the exact sentence, termbase panel, r2 · REV revision badge, and German that visibly pairs with its English source.

**Caution.** None material. Crop the 'Framework...' truncated back-link if used at hero scale.

**Placement.** Homepage role: PRIMARY HERO · Capability page: /platform/translation-production

### C06 — Translator Work Queue  ·  grade B

**Strength.** Proves assignment scoping: a translator sees their own queue, not the tenant. Important for the individual-translator journey.

**Caution.** Sparser than C05. Use paired with C05, not alone.

**Placement.** Homepage role: — · Capability page: /roles/translators, /platform/workflow

### C07 — Translation Memories  ·  grade B

**Strength.** TM list with locale pair and entry counts, plus the Project TM panel with 22 entries.

**Caution.** The concordance area is empty; only claim what is on screen.

**Placement.** Homepage role: — · Capability page: /platform/translation-memory

### C08 — Terminology  ·  grade A

**Strength.** Excellent: 4 concepts, per-locale preferred/admitted terms, one flagged forbidden variant. Terminology governance, visible.

**Caution.** Small text; needs large placement or a crop of the concept rows.

**Placement.** Homepage role: Capability strip · Capability page: /platform/terminology

### C09 — Review Queue  ·  grade A

**Strength.** The screen that was broken and is now correct. Reviewer KPIs, four documents with progress and warnings, and a recorded 'approved by Priya Raman — Linguistic review complete; terminology verified' decision. This is review history as a fact, not a claim.

**Caution.** Several rows are 'Awaiting sign-off', which is honest but must not be cropped to imply a completed queue.

**Placement.** Homepage role: Homepage — 'review is a gate' · Capability page: /platform/quality

### C10 — Quality Assurance  ·  grade A

**Strength.** The most persuasive screenshot in the set for a sceptical buyer: a real term.missing_preferred finding naming 'Lieferant' against termbase 'Auftragnehmer', plus a number mismatch and a length warning. Specific, checkable, slightly unflattering.

**Caution.** Shows warnings, zero blocking. Say that; do not imply a clean run means a clean translation.

**Placement.** Homepage role: — · Capability page: /platform/quality

### C11 — Linguistic Quality  ·  grade C

**Strength.** Layout now correct after the heading-overlap fix, and the copy is unusually honest ('an empty list means nothing was evaluated — not that the translation is clean').

**Caution.** Every figure is zero. No MQM framework is configured in the demo, so it evidences the model, not the practice. Do not publish without a LimitationBlock, or seed evaluations first.

**Placement.** Homepage role: — · Capability page: /platform/quality (with limitation note)

### C12 — Reports Catalogue  ·  grade A

**Strength.** Report builder with period scope, five report tabs, portfolio health and an issue/export control. The 90.6%/57.8% figures are now correct after the completion defect was fixed.

**Caution.** This capture previously showed 110.4% and 173.0%. Anyone who saw the earlier version must be told it was a real defect, now fixed.

**Placement.** Homepage role: — · Capability page: /platform/reporting

### C13 — Operational Report  ·  grade B

**Strength.** Explainable metrics with a visible definition panel ('derived directly from active database records — zero fabricated estimates') and a real per-member activity table.

**Caution.** Two sidebar items are highlighted at once (Reports and Operational Reports). A small nav defect, visible in the image.

**Placement.** Homepage role: — · Capability page: /platform/reporting

### C14 — Workflow Templates  ·  grade D

**Strength.** Do not publish. 'No templates yet. Create one above to get started.' The page is an empty state; the only populated content is the create form.

**Caution.** Empty state presented as a capability. Publishing this would be the exact failure the five-class register exists to prevent.

**Placement.** Homepage role: — · Capability page: —

### C15 — Sla Escalations  ·  grade D

**Strength.** Do not publish as-is. All four KPIs are zero and 'Last successful run: Never'. The prose is fixed and now reads correctly, but the page still demonstrates configuration, not operation.

**Caution.** Empty state. The honest sentence 'No evaluation run recorded yet' is a fair statement of the product's scheduler model, but not marketing evidence.

**Placement.** Homepage role: — · Capability page: —

### C16 — Deliveries  ·  grade A

**Strength.** Package reference, approved revision v1·Rev r1, per-file SHA-256, client acknowledgement by named person, six-entry immutable history, and an internal-notes panel that is correctly empty.

**Caution.** 'Internal Operational Notes (Confidential)' panel draws the eye at thumbnail scale.

**Placement.** Homepage role: Secondary hero candidate · Capability page: /platform/delivery

### C17 — Delivery Attestation  ·  grade A

**Strength.** THE differentiator. 'Signed and verified', Ed25519, key id demo-key-1, schema 1.0, signing authority, manifest fingerprint SHA-256, download attestation and public key. It also discloses 'Advisory: some advisory quality findings were open when the deliverable was produced'.

**Caution.** Demonstration key only. Caption must say so, and must not imply every delivery is signed.

**Placement.** Homepage role: Homepage — delivery integrity · Capability page: /platform/delivery, /security, /solutions/institutions

**Recorded limitation.** Signed with a demonstration keyring, not a production signing authority. Signing is conditional on key configuration: when required signing is configured without a usable key the delivery fails closed rather than being silently unsigned.

### C18 — User Administration  ·  grade B

**Strength.** Six users, five roles, MFA policy panel, provisioning form. Proves role separation is real, which is what makes the review gates mean anything.

**Caution.** MFA shows a policy panel rather than enrolled devices for every user. Describe the policy, not universal enforcement.

**Placement.** Homepage role: — · Capability page: /platform/identity, /solutions/enterprise

### C19 — Identity Access  ·  grade B

**Strength.** Role model and SSO/SAML configuration state on one screen.

**Caution.** Configuration surface, not a completed federation. Do not imply an active IdP.

**Placement.** Homepage role: — · Capability page: /platform/identity

### C20 — Api Platform  ·  grade B

**Strength.** Scoped credential issuance and webhook endpoints — the 'integrable under revocable credentials' claim.

**Caution.** Credential values are absent by design; the image shows management of credentials, not a working integration.

**Placement.** Homepage role: — · Capability page: /platform/api

**Recorded limitation.** Credential values are not displayed in this capture; only the management surface is shown

---

## 3. Recording index

| # | Recording | Duration | Frames | Workflow demonstrated | Grade | Intended use |
|---|---|---|---|---|---|---|
| **R01** | Dashboard To Project Workspace | 2.7 s | 16 | Navigation from operational overview into project workspace | **B** | Supporting loop on /platform overview |
| **R02** | Translation Workspace | 7.5 s | 45 | Opening the CAT editor from the portfolio and working a segment with live TM leverage | **A** | Primary motion on the homepage and /platform/translation-production |
| **R03** | Memory And Terminology | 2.3 s | 14 | Moving between translation memory and terminology governance | **C** | Optional on /platform/translation-memory |
| **R04** | Quality Assurance Findings | 1.5 s | 9 | Reviewing computed QA findings, including a real terminology violation | **C** | Only with an explicit note |
| **R05** | Review And Approval | 1.8 s | 11 | Reviewer triage of the review queue and entry to per-document review | **C** | Only with an explicit note |
| **R06** | Signed Delivery Attestation | 3.5 s | 21 | From delivery management into the signed handover attestation | **A** | Homepage delivery section, /platform/delivery |

### Recording notes

**R01** — Portfolio to project workspace.
*Caution:* 2.7 s at 6 fps is a hint of motion, not a demonstration.

**R02** — The only recording that shows the real working loop: portfolio → workspace → editor, with a 101% match offered and the segment being placed.
*Caution:* 7.5 s. Still short of the 15–20 s the planning manifest wanted; re-record before hero use.

**R03** — Movement between TM and termbases.
*Caution:* 2.3 s, mostly two static screens. The stills C07/C08 are stronger.

**R04** — QA findings in place.
*Caution:* 1.5 s, 9 frames. Does not resolve a finding. Do not present as 'findings being resolved'.

**R05** — Reviewer triage of the queue.
*Caution:* 1.8 s and does not exercise an approval decision. Do not present as 'approval workflow'.

**R06** — Delivery record → signed attestation in one continuous motion. The strongest motion asset in the set.
*Caution:* 3.5 s. Demonstration key; caption accordingly.

---

## 4. Defects found during this review

Reviewing the captures as a customer would surfaced three genuine product defects. All three are
fixed in source, and the affected screens were recaptured so this package shows the current build.

| # | Screen(s) | Severity | Defect | Cause | Fix | Verified |
|---|---|---|---|---|---|---|
| **DEF-1** | C12 | high | Executive portfolio report computed completion as total/done instead of done/total, printing 110.4% and 173.0%. | reporting_service._pct(*words[pid]) unpacked a (total, done) tuple into a (numerator, denominator) signature. | Pass words[1], words[0] explicitly. Regression tests added to tests/unit/test_phase22_reporting_domain.py. | Live API now returns 90.59% and 57.8% against a 63.89% headline; recaptured. |
| **DEF-2** | C11, C12, C13, C19, C20 (four views) | medium | Four views used .view-header/.view-title/.view-container, none of which had any CSS. Headings rendered at browser-default size and overlapped their action buttons; pages had no padding. | The classes were introduced by views that copied a markup pattern from .page-header without the stylesheet rule. | Defined .view-container, .view-header and .view-title in app.css to match their .page-* equivalents. No markup changed. | C11 heading no longer overlaps Refresh; recaptured. |
| **DEF-3** | C15, and notification delivery | low | Scheduler disclaimers read as fragmented prose with the command floating at the far edge. | .banner is display:flex with justify-content:space-between, so an inline <code> became a second flex item. | Added .banner--prose (display:block) plus inline code styling; applied to the two affected banners. | C15 now reads as one sentence with the command inline; recaptured. |

### Not fixed — recorded instead

| Screen | Issue | Impact | Recommendation |
|---|---|---|---|
| C13 | Two sidebar items render as active at once (Reports and Operational Reports). | Cosmetic nav-state defect, visible in the capture. Does not affect data. | Fix before C13 is used at large scale on a capability page. |
| C14, C15 | Demo dataset has no workflow templates and no SLA evaluation run, so both screens are empty states. | They cannot support any marketing claim today. | Seed a published template and invoke the SLA worker once, or keep these screens off the site. Do not publish an empty state as a capability. |
| C11 | No MQM framework or scoring profile configured, so every figure is zero. | Evidences the evaluation model, not the practice. | Seed one framework and one scored evaluation, or publish only behind a LimitationBlock. |
| All | No capture of a refusal — the 409 DELIVERY_IMMUTABLE_STATE or the DELIVERY_SIGNING_FAILED path. | The strongest integrity argument (the system stops you) has no visual evidence. | Capture both in Phase 39 before the delivery page ships. |

---

## 5. Credential audit

All 20 images were decoded, their IDAT streams inflated, and the pixel data searched for the
demonstration password, API token prefixes, JWT prefixes, Bearer tokens and devtools markers:
**0 leaks.** Password fields are cleared in the page before every shutter.
