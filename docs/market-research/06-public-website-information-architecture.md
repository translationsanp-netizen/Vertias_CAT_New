# 06 — Public website information architecture

Applies the positioning in [`05`](05-market-positioning-strategy.md) to a concrete route plan, evaluated against the
**existing Phase 26 site** (14 routes, live at `/home`).

---

## 1. Verdict on the Phase 26 architecture

| Current route | Keep / change | Reasoning |
|---|---|---|
| `/home` | **Rewrite** | Correct shell and technical quality, wrong hierarchy. It leads with capability categories; the new strategy leads with the buyer's evidentiary problem (`07`). |
| `/platform` | **Keep, repurpose** | Becomes the four-pillar overview (production / control / governance / connectivity) — the "how it fits together" page. |
| `/features/cat-editor` | **Keep** | Pillar 1 (production) needs one page. |
| `/features/translation-memory` | **Demote to a section** | TM alone is not a buying criterion; it is assumed. Fold into `/platform/translation-production` as a section, and keep the URL as a redirect to avoid dead links. |
| `/features/quality` | **Keep + elevate** | This is pillar 2 and the differentiation. Split conceptually: QA gate vs MQM evidence. Becomes the most important product page on the site. |
| `/features/workflow` | **Keep** | Pillar 3. |
| `/solutions/lsp` | **Keep + rewrite first** | Primary segment. Should be the second-best page on the site after the homepage. |
| `/solutions/enterprise` | **Rename to `/solutions/institutional`** + keep enterprise as a short alias | "Enterprise" is the emptiest word in this market (`01` §2). "Institutional" states the distinguishing property. |
| `/integrations` | **Keep, reframe** | Must honestly describe *protocols*, not connectors (`03` §6). Title it "API & integrations" and set expectations: no connector wall. |
| `/security` | **Keep + expand** | Becomes the trust backbone with the candid "what we do not claim" section (`11`). |
| `/about` | **Keep** | Needs an honest founder/product-origin story; no invented history. |
| `/contact` | **Keep, restructure** | Becomes the conversion terminus with staged CTA options (`09` §4). No form until a monitored channel exists. |
| `/legal/privacy`, `/legal/terms` | **Keep (placeholders)** | Unpublished until legal review — unchanged from Phase 26. |

**Missing and required by the strategy:**

| New route | Why it is necessary |
|---|---|
| `/platform/translation-production` | Consolidates editor + TM + terminology into the buyer's mental model ("production") rather than three separate tool pages. |
| `/platform/linguistic-quality` | Or reuse `/features/quality` and treat it as this. **Recommended: repurpose rather than duplicate.** |
| `/platform/operational-control` | Or reuse `/features/workflow`. Same recommendation. |
| `/platform/verifiable-delivery` | **The differentiation page.** Signed attestation, published key, client verification procedure. This is the page no competitor has an equivalent of. Must exist. |
| `/platform/reporting` | Reporting is a pillar-3 proof and currently has no page. |
| `/evidence` | **New category page.** The public capability register + "what we do not claim" + verification procedure. This is the trust asset described in `05` §10 (T1). |
| `/trust` | Alternative name for the same. **Recommend `/evidence`** — it is the differentiator, and "trust" is what every competitor says. |
| `/resources` | Placeholder for later; do **not** ship an empty blog. |

**Recommended total: 12 primary routes + 2 legal + 1 evidence page.** Roughly the current count — this is a
*reorganisation*, not an expansion. The brief asks whether every feature needs a page; **it does not**. Four product
pages carry the four pillars; nothing gets a page merely because it exists.

---

## 2. Navigation

**Top-level nav (5 items + CTA):**

```
Platform ▾   Solutions ▾   Evidence   About   [Request a walkthrough]
```

| Item | Menu contents | Why |
|---|---|---|
| **Platform** | Translation production · Linguistic quality · Operational control · Verifiable delivery · Reporting · API & integrations | Six items, one per pillar plus two proofs. Mega-menu with a one-line description each — the Phrase "pillars" pattern (`02`). |
| **Solutions** | For LSPs · For institutional translation units · For corporate localization teams (marked "later") | Two real segments; the third is honest about not being served yet. |
| **Evidence** | Capability register · Verification procedure · Security posture · What we do not claim | **The nav item no competitor has.** It signals the whole positioning before a single page is read. |
| **About** | Why VeritasCAT · Approach | No fabricated history, no team photos without consent. |
| **CTA** | "Request a walkthrough" | Not "Book a demo" (there is no demo environment yet — see `09` §4). |

**Deliberately absent from top-level nav:** Pricing (none published), Customers (none), Resources (empty), Blog
(empty). An empty nav item is worse than no nav item.

**Footer** carries: legal placeholders, contact, evidence, and an explicit status line —
*"Independent platform. No certification claimed. Pricing on request."* Candid footers are memorable.

---

## 3. Page specifications

For each page: purpose, audience, intent, message, sections, visuals, screenshot needs, CTAs, internal links, SEO
intent, conversion objective, and the evidence it may use.

---

### 3.1 `/home` — Homepage

- **Purpose** State the evidentiary problem, prove the mechanism, route to two segments.
- **Audience** LSP owners/executives; institutional translation leads.
- **Visitor intent** "What is this, who is it for, can it do what I need, can I believe it?"
- **Key message** *Prove the translation was done to standard.*
- **Sections** 12, specified fully in [`07`](07-homepage-content-and-ux-blueprint.md).
- **Visuals** Real interface captures of the governance chain (not stock photography); one diagram of the evidence
  chain; typographic hero, no illustration.
- **Screenshots required** (must be genuine product captures, synthetic data): editor with revision history; MQM
  scoring panel; calibration report with κ; signed attestation with a verified state.
- **Primary CTA** Request a walkthrough. **Secondary** See how verification works → `/platform/verifiable-delivery`.
- **Internal links** Both solution pages, all four pillar pages, `/evidence`.
- **SEO intent** Brand + category-defining ("language operations platform", "translation quality evidence").
- **Conversion objective** Segment self-selection → solution page.

---

### 3.2 `/platform` — Platform overview

- **Purpose** Answer "how do these parts fit together?" in one screen — the architecture page.
- **Audience** Technical evaluators and PMs, after the homepage.
- **Intent** "Is this one coherent product or a bundle?"
- **Message** Four pillars, one chain, and the chain is the product.
- **Sections** (1) The evidence chain diagram (the closed loop from `05` §5). (2) Four pillar cards → sub-pages.
  (3) "What it is built on": six roles, tenant isolation, API platform, OIDC/SCIM. (4) Honest limits box: no AI
  orchestration, no connector library, no marketplace — each with what VeritasCAT does instead. (5) Roles table.
  (6) CTA.
- **Visuals** The chain diagram is the hero asset; pillar cards with icons.
- **Screenshots** Enterprise shell; role-based workspace switcher.
- **Primary CTA** Request a walkthrough. **Secondary** Read the capability register → `/evidence`.
- **Links** All four pillar pages; `/evidence`; `/security`.
- **SEO** "translation management platform architecture", "CAT TMS platform".
- **Conversion** Depth of scroll → pillar page.

---

### 3.3 `/platform/translation-production` (absorbs cat-editor + translation-memory)

- **Purpose** Prove it is a real CAT tool, not a workflow shell.
- **Audience** Translators, reviewers, LSP production managers.
- **Intent** "Will my linguists accept this? Can they work in it?"
- **Message** A browser CAT editor your linguists can work in — with TM, terminology and a QA gate that blocks bad
  exports.
- **Sections** Editor anatomy (segment grid, tag protection, revisions); TM leverage shown before work starts;
  terminology per locale; the deterministic QA gate and what it blocks; **the 25 formats, stated exactly, with the
  fidelity caveat**; review mode.
- **Visuals** Editor annotated screenshot; QA-gate blocking example.
- **Primary CTA** Request a walkthrough. **Secondary** Read about linguistic quality.
- **Links** `/platform/linguistic-quality`, `/platform/operational-control`.
- **SEO** "browser CAT tool", "translation memory software", "SDLXLIFF / XLIFF / MQXLIFF editor".
- **Conversion** Evaluator qualification (translator veto kills deals — this page prevents it).
- **Evidence** P1–P5. **Must not claim** desktop parity, offline mode, or format breadth.

---

### 3.4 `/platform/linguistic-quality` (the repurposed `/features/quality`) — **the most important product page**

- **Purpose** Make the difference between *inferred* quality and *adjudicated, calibrated* quality unmissable.
- **Audience** Quality managers, LSP owners, institutional QA leads.
- **Intent** "How do I know the translation is good, and how do I show someone?"
- **Message** Quality is a documented human judgement against a versioned framework — adjudicated when reviewers
  disagree, and reported with reviewer agreement.
- **Sections** (1) Two kinds of quality — a comparison of *score* vs *evidence*, stated without naming competitors.
  (2) The MQM framework model: versioned definitions with a digest, weighted scoring profiles. (3) Adjudication: what
  happens when two reviewers disagree. (4) Calibration: Cohen's κ, what it means, what it does **not** mean. (5) The
  calibration report. (6) What VeritasCAT does *not* claim: no accuracy benchmark, no "MQM-certified", no κ threshold.
- **Visuals** Framework version → digest; a worked adjudication example; a κ figure with its interpretation.
- **Screenshots** MQM scoring panel; adjudication view; calibration report.
- **Primary CTA** Request a walkthrough. **Secondary** Verification procedure.
- **Links** `/platform/verifiable-delivery`, `/platform/reporting`, `/evidence`.
- **SEO** "MQM translation quality", "translation quality assurance process", "reviewer calibration".
- **Conversion** The single strongest reason to book a conversation. Instrument scroll depth here.
- **Evidence** P6, R1. **Must not claim** AI quality scoring (we do not have it).

---

### 3.5 `/platform/operational-control` (the repurposed `/features/workflow`)

- **Purpose** Show that this runs an operation, not just a job.
- **Audience** LSP project managers, operations leads.
- **Intent** "Can I run 40 live projects and 200 linguists in this?"
- **Message** Workflow, assignment, SLA and escalation — with SLAs measured in working time.
- **Sections** Templates and recorded transitions; assignment and the six roles; **business calendars** (nobody else
  models working time — `03` §9); SLA evaluation and escalation; notification delivery architecture; client-safe
  reporting.
- **Visuals** Workflow template diagram; SLA dashboard; calendar-aware SLA example.
- **Primary CTA** Request a walkthrough. **Secondary** Reporting.
- **Links** `/platform/reporting`, `/solutions/lsp`.
- **SEO** "translation project management workflow", "translation SLA tracking".
- **Evidence** O1–O5, R3. **Must not claim** autonomous scheduling (it is an external `--once` CLI) or a contractual
  uptime SLA.

---

### 3.6 `/platform/verifiable-delivery` — **the page with no competitor equivalent**

- **Purpose** Deliver the differentiation in one screen and one procedure.
- **Audience** LSP owners, institutional procurement, client-side QA.
- **Intent** "Can I prove what I delivered?"
- **Message** Every delivery is signed. Your client verifies it against a published key — without trusting you.
- **Sections** (1) The problem: an assurance is not evidence. (2) What is signed and what it covers (package members
  and their roles). (3) The verification procedure — numbered, reproducible. (4) The public key endpoint. (5) What this
  is *not*: not a qualified eIDAS signature, not legal non-repudiation, not archival. (6) CTA.
- **Visuals** Numbered verification procedure with real artefacts (redacted); verified/unverified state.
- **Screenshots** Attestation record; verification result.
- **Primary CTA** Request a walkthrough. **Secondary** Read the capability register.
- **Links** `/platform/linguistic-quality`, `/evidence`, `/security`.
- **SEO** "translation delivery verification", "translation audit trail", "signed delivery attestation".
- **Conversion** Highest-intent page in the site. This is where a warm buyer lands. Instrument it as a conversion
  event even before a form exists (outbound link clicks, contact intents).
- **Evidence** D1–D3. **Must not claim** non-repudiation, qualified signatures, or archival guarantees.

---

### 3.7 `/platform/reporting`

- **Purpose** Prove operational visibility, and that the client sees evidence rather than the whole operation.
- **Audience** Owners, ops leads, client-side stakeholders.
- **Intent** "What will I actually see, and what will my client see?"
- **Message** Five report families, fourteen reports, reproducible snapshots — and a client-safe delivery report.
- **Sections** Report families (executive, project, quality, operational, client delivery); the calibration report;
  reproducible snapshots; the client boundary (what a `client` role can and cannot see); scheduled distribution
  (with the external-scheduler caveat stated).
- **Visuals** Report family map; client-vs-internal boundary diagram.
- **Screenshots** Executive report; client delivery report.
- **Primary CTA** Request a walkthrough.
- **Links** `/platform/operational-control`, `/solutions/lsp`.
- **SEO** "translation reporting dashboard", "localization analytics".
- **Evidence** R1–R3, O5. **Must not present sample numbers as achieved results.**

---

### 3.8 `/platform/api` (the reframed `/integrations`)

- **Purpose** Be honest and precise about connectivity.
- **Audience** Technical decision-makers.
- **Intent** "Can I integrate this, and will the integration be safe?"
- **Message** A real API platform: scoped credentials, idempotency, rate limiting, signed webhooks with a dead-letter
  path, and a documented contract — plus OIDC and SCIM.
- **Sections** API surface; credential scopes; idempotency and rate limiting; webhook signing, retry, dead-letter;
  OIDC SSO and SCIM 2.0; **honest limits**: no connector library, no SDKs, no hosted developer portal yet.
- **Visuals** Webhook lifecycle diagram.
- **Primary CTA** Request a walkthrough. **Secondary** Security.
- **SEO** "translation API", "translation webhooks", "SCIM provisioning translation".
- **Evidence** C1–C5. **Must not imply** named integrations or partnerships.

---

### 3.9 `/solutions/lsp` — primary segment

- **Purpose** Convert the primary buyer.
- **Audience** LSP owner / operations director (5–100 linguists).
- **Intent** "Will this let me win and keep enterprise clients?"
- **Message** Win the deals that ask you to prove quality — and keep them.
- **Sections** (1) The buyer's real problem, memoQ-style pain enumeration but specific to LSPs: client asks for
  quality evidence and you send a spreadsheet; reviewer disagreement has no record; SLA breach arguments are
  anecdotal; the client portal is email. (2) How the chain answers each. (3) Client-facing deliverables: signed
  attestation + client-safe report. (4) Operating at scale: roles, SLA, calendars, escalation. (5) Format coverage,
  honest. (6) CTA.
- **Visuals** The evidence chain applied to an LSP's client relationship.
- **Primary CTA** Request a walkthrough. **Secondary** Verifiable delivery.
- **SEO** "translation management system for LSPs", "CAT tool for translation agencies".
- **Conversion** Primary revenue page. **Do not borrow Smartling-style "retire your vendor pool" language** — the
  opposite audience (`02`, caution).

---

### 3.10 `/solutions/institutional`

- **Purpose** Convert the second primary segment.
- **Audience** Government/legal/official translation units, regulated enterprises, certification-critical content.
- **Intent** "Can I defend this process to an auditor or a court?"
- **Message** Language operations built for institutions that must account for the process.
- **Sections** Evidentiary obligations; MQM + adjudication + calibration as a defensible method; signed delivery as a
  verifiable artefact; identity (OIDC/SCIM/MFA), roles and tenant isolation; **what we do not claim** (no
  certification, no data-residency guarantee, no qualified signatures) — stated plainly and early, because this buyer
  will ask.
- **Primary CTA** Request a walkthrough. **Secondary** Security posture.
- **SEO** "institutional translation management", "translation quality evidence", "government translation workflow".
- **Evidence** P6, D1–D3, C1–C4, I1–I5. **Highest care needed**: this buyer is the most likely to test every claim.

---

### 3.11 `/evidence` — the trust asset

- **Purpose** Publish the honest capability register and the verification procedure.
- **Audience** Everyone technical; procurement.
- **Intent** "Show me what is real."
- **Message** Here is what is implemented, how it is verified, and what we do not claim.
- **Sections** (1) Capability register (derived from `04`, A/B/C only, D/E excluded). (2) Verification procedure.
  (3) **What we do not claim**: no SOC 2/ISO, no customer logos, no benchmarks, no pricing, no data residency, no
  uptime SLA. (4) Change log of this page — dated.
- **Visuals** Table-driven; deliberately document-like.
- **Primary CTA** Talk to us. **Secondary** Read security.
- **SEO** "translation platform security", "translation software audit trail".
- **Why it exists** It is the positioning made literal. A competitor cannot copy it without publishing its own
  absences.

---

### 3.12 `/security`

- **Purpose** Answer procurement without overclaiming.
- **Sections** Authentication (TOTP, OIDC, session revocation); authorisation (six roles, tenant isolation in DB);
  provisioning (SCIM); API security (scoped credentials, idempotency, rate limiting, signed webhooks); auditability
  (recorded transitions, delivery attestation); **compliance status stated honestly**.
- **Links** `/evidence`, `/platform/verifiable-delivery`.
- **Evidence** I1–I5, C1–C5. **Never** a certification badge.

---

### 3.13 `/about`, `/contact`, legal

- **`/about`** Why the product exists (an honest build rationale), what it is not. No invented founding story, no
  headcount, no offices, no customers.
- **`/contact`** The conversion terminus. Must offer the staged options in `09` §4 — **no form until a monitored
  channel exists**; a form that silently discards submissions would be worse than no form.
- **`/legal/*`** Unpublished placeholders until legal review (unchanged, and an owner decision in `12`).

---

## 4. Internal linking model

Three deliberate paths, so no page is an island:

1. **Conviction path** `/home` → `/platform/linguistic-quality` → `/platform/verifiable-delivery` → `/evidence` →
   `/contact`. The buyer who is persuaded by evidence follows this and never needs a salesperson.
2. **Segment path** `/home` → `/solutions/{lsp|institutional}` → pillar page → `/contact`.
3. **Evaluation path** `/evidence` → `/security` → `/platform/api` → `/platform/reporting`. The technical evaluator's
   route; it must not require passing through marketing claims.

Every pillar page links to: its segment page, `/evidence`, and one adjacent pillar. Every segment page links to all
four pillars and both trust pages.

---

## 5. What is deliberately NOT built yet

| Deferred | Reason |
|---|---|
| `/pricing` | No commercial model approved by the owner (`12` decision). |
| `/customers`, case studies | No referenceable customers. Would require invention. |
| `/resources`, blog | Empty content damages credibility more than no content. |
| `/integrations/<vendor>` pages | No partnerships; would imply them. |
| `/demo` booking | No demo environment or calendar integration. |
| `/compare/<competitor>` | Legally and reputationally risky for a new entrant; a comparison table of *verifiable facts* is acceptable later, unsupported superiority claims never. |
| A free trial | No instance. |

---

## 6. SEO and structural notes

- **URL stability**: keep `/features/quality`, `/features/workflow`, `/integrations`, `/solutions/enterprise` live as
  routes (either repurposed or redirected) so Phase 26 indexing and internal links do not break if indexing is ever
  enabled. This is why the plan above *repurposes* rather than replaces where possible.
- **One H1 per page**, descriptive and specific; no slogan H1s on interior pages.
- **Prerendering, metadata and the `/home` root convention** stay exactly as Phase 26/27 built them — this document
  changes *what the pages say and how they are grouped*, not how they are served.
- Full keyword and content plan: [`10`](10-seo-and-content-strategy.md).

**Confidence**: high on the reorganisation (it follows directly from the positioning and from the competitor IA
patterns). Medium on the exact naming of "Institutional" and "/evidence" — both are testable labels, and neither
changes the underlying structure.
