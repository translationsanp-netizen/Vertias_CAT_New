# 07 — Homepage content and UX blueprint

A section-by-section specification of the recommended homepage, with copy that can be shipped. Every capability
reference maps to an **A** or qualified **B** row in [`04`](04-veritascat-capability-evidence.md). Nothing here claims a
customer, a benchmark, a certification or a percentage.

**Design intent**: the page should read like a *document about a serious system*, not a landing page about a startup.
Density is a feature; whitespace is used for rhythm, not to pad.

---

## 0. The five-second test

The brief requires the first screen to answer five questions. Each must be answerable **without scrolling**:

| # | Question | Answered by |
|---|---|---|
| 1 | What is VeritasCAT? | H1 + sub-line ("language operations platform") |
| 2 | Who is it for? | Sub-line ("translation teams and LSPs") + the two-path segment router directly below the fold |
| 3 | What business problem does it solve? | H1 ("prove the translation was done to standard") |
| 4 | Why is it credible? | The evidence-chain strip in the hero (four named artefacts), not a logo wall |
| 5 | What do I do next? | One primary CTA, one secondary, both specific |

**The hero contains no customer logos, no award badges and no counters** — because VeritasCAT has none, and a hero with
an empty trust bar is worse than a hero with no trust bar. The hero instead carries **mechanism** as its credibility:
the four artefacts that constitute evidence. This is the central UX decision of the page.

---

## 1. Section-by-section specification

### S1 — Hero (above the fold)

| | |
|---|---|
| **Objective** | Establish the evidentiary problem, state the category, route by segment |
| **Audience** | LSP owner/executive; institutional translation lead |
| **Heading (H1)** | **Prove the translation was done to standard.** |
| **Supporting copy** | VeritasCAT is the language operations platform for translation teams and LSPs whose clients — and auditors — ask for evidence, not assurances. Governed MQM quality, operational SLAs measured in working time, and deliveries signed so they can be verified independently. |
| **Visual concept** | **Typographic, left-aligned.** No illustration, no 3D shapes, no gradient mesh, no stock photo. To the right: a single, real product capture of the attestation-verification state (a package, a signature, a verified result), treated as a document rather than a floating card. |
| **Capability shown** | D1–D3 (signed attestation, published key, client verification) |
| **Primary CTA** | **Request a walkthrough** |
| **Secondary CTA** | How delivery verification works → |
| **Target audience** | Both primary segments simultaneously — the promise is segment-neutral |

**Copy discipline in S1**: the words "AI", "all-in-one", "powerful", "seamless", "reimagine" and "future" appear
nowhere. Every noun is a mechanism. This is the single strongest signal of seriousness on the page.

---

### S2 — The evidence-chain strip (immediately below the hero, still visible on most laptop screens)

| | |
|---|---|
| **Objective** | Answer "why should I believe this?" without logos |
| **Heading** | (none — this is a strip, not a section) |
| **Supporting copy** | Four labelled artefacts, reading left to right as a chain: **Deterministic QA** → **MQM adjudication** → **Reviewer calibration (Cohen's κ)** → **Signed delivery attestation** |
| **Visual concept** | A single horizontal rule of four nodes with connecting lines. Monospace labels beneath. Deliberately looks like a schematic, not a feature row. |
| **Capability shown** | P5, P6, R1, D1 |
| **CTA** | Each node links to its pillar page |
| **Target audience** | Technical evaluator reading over the buyer's shoulder |

**Why this replaces a logo wall**: the strip is *falsifiable*. A visitor can click any node and read the mechanism. A
logo wall asks for belief; this asks for inspection — which is precisely what an institutional buyer prefers.

---

### S3 — Segment router

| | |
|---|---|
| **Objective** | Self-qualification in one click (the Trados tri-branch pattern, reduced to two) |
| **Heading** | **Which side of the translation are you on?** |
| **Supporting copy** | Two cards, equal weight: <br>**We deliver translations to clients** — *LSPs and agencies. Prove quality to the client who asks, win the deals that require evidence, and hand over a delivery they can verify themselves.* <br>**We translate for our own organisation** — *Institutional and enterprise translation units. Account for the process to an auditor, a regulator or a court.* |
| **Visual concept** | Two dense cards, no imagery; a short bullet list under each (3 items), then the link |
| **Capability shown** | Segment-relevant (S3's left card → LSP chain; right → institutional chain) |
| **Primary CTA** | "For LSPs →" / "For institutions →" |
| **Target audience** | Both |

---

### S4 — Pillar 1: Verifiable delivery *(the differentiator, given the largest treatment)*

| | |
|---|---|
| **Objective** | Make the unique claim unmissable and immediately checkable |
| **Audience** | Both; strongest with LSP owners and procurement |
| **Heading** | **An assurance is not evidence.** |
| **Supporting copy** | Anyone can tell a client the work was checked. VeritasCAT signs the delivery: the package members, their roles and the record behind them, hashed into an attestation. The client verifies it against a public key we publish — without having to trust us, and without an account. |
| **Visual concept** | Split: left, three verified states in sequence (signed → key published → client-verified); right, the actual artefact, redacted. |
| **Capability shown** | D1, D2, D3 |
| **Primary CTA** | See the verification procedure |
| **Secondary CTA** | Request a walkthrough |
| **Target audience** | LSP owner; procurement |

**Explicit limit, printed on the page**: *"This is a signed artefact verifiable with a published key. It is not a
qualified electronic signature, not legal non-repudiation, and not an archival guarantee."* Stating the limit raises
credibility rather than lowering it — and it pre-empts the one question a technical evaluator will ask.

---

### S5 — Pillar 2: Governed language quality

| | |
|---|---|
| **Objective** | Reframe quality from *score* to *record* |
| **Heading** | **Quality is a judgement. Ours is documented.** |
| **Supporting copy** | Every evaluation is recorded against a **versioned MQM framework** with a definition digest, so you know exactly which standard was applied. When two reviewers disagree, the conflict is **adjudicated**, not averaged away. And because reviewers drift, agreement between them is computed and reported — Cohen's κ, alongside each reviewer's calibration against a reference set. |
| **Visual concept** | Left: framework version → digest → scoring profile. Right: a real calibration screen with a κ value and its plain-language interpretation. |
| **Capability shown** | P6, R1 (`calibration` report) |
| **Primary CTA** | Read how MQM is implemented |
| **Target audience** | Quality managers; LSP owners; institutional QA |
| **Limit printed** | *"MQM is a method we implement. VeritasCAT is not 'MQM-certified', and we publish no accuracy benchmark or κ threshold."* |

---

### S6 — Pillar 3: Operational control

| | |
|---|---|
| **Objective** | Prove the platform runs an operation, not a job |
| **Heading** | **SLAs measured in working time, not wall-clock time.** |
| **Supporting copy** | Workflow templates, assignment across six enforced roles, SLA evaluation against **business calendars**, and escalation when a deadline is at risk. A Friday-evening handover is not a Saturday deadline — the platform models it the way your operation works. |
| **Visual concept** | Calendar-aware SLA example: the same nominal deadline producing two different risk states across a weekend. |
| **Capability shown** | O1, O2, **O3** (business calendars — no competitor models working time), O4 |
| **Primary CTA** | Read about operational control |
| **Target audience** | PMs, operations directors |

This is the quietest section of the page and, for an LSP operations director, possibly the most convincing. Do not
oversell it; let the weekend example do the work.

---

### S7 — Pillar 4: Enterprise-ready by default

| | |
|---|---|
| **Objective** | Clear the procurement checklist without leading with it |
| **Heading** | **Identity and integration are included, not upsold.** |
| **Supporting copy** | OIDC single sign-on, SCIM 2.0 provisioning, TOTP multi-factor and six enforced roles are part of the platform. The API is a real one: scoped credentials, idempotent writes, rate limiting, signed webhooks with a dead-letter path, and a documented contract. Tenant isolation is enforced in the database, not only in the application. |
| **Visual concept** | A dense two-column specification list — deliberately table-like, not icon cards. |
| **Capability shown** | C1–C5, I1–I5 |
| **Primary CTA** | Read the security posture |
| **Target audience** | Technical decision-maker; security/procurement |

**Wording rule discovered in research** (see `03` §5): competitors gate SSO and audit to Enterprise tiers. VeritasCAT
may say *"included, not an upsold tier"* **without naming a competitor** — a claim about its own packaging. Do not
name Lokalise or Smartcat; naming invites a defence and reads as a comparative advertisement rather than a fact.

---

### S8 — The honest limits section *(unconventional; recommended)*

| | |
|---|---|
| **Objective** | Pre-empt the evaluation blocker and convert candour into differentiation |
| **Heading** | **What VeritasCAT is not.** |
| **Supporting copy** | A plain list: *We are not a machine-translation engine — we connect the provider you choose. We do not ship a connector library or SDKs today; we ship protocols (REST, webhooks, OIDC, SCIM) and a documented contract. We do not have an AI model of our own and do not claim one. We hold no SOC 2 or ISO 27001 attestation, and we say so rather than implying otherwise.* |
| **Visual concept** | Plain text, generous leading, no cards. Looks like a disclosure. |
| **Capability shown** | X2, C5, X3 (as absences) |
| **Primary CTA** | Read the full capability register |
| **Target audience** | Evaluators who have been burned by vendor claims |

**Risk**: this section may read as weakness to a non-technical buyer. **Mitigation**: it sits *below* all four pillars,
so it answers a question the reader already has rather than raising one. It should be A/B tested (see `12`).

---

### S9 — Who it is for (evidence of fit, no testimonials)

| | |
|---|---|
| **Objective** | Let the buyer see themselves without fabricated proof |
| **Heading** | **Built for the work that has to stand up.** |
| **Supporting copy** | Two short, concrete profiles — *an LSP delivering regulated content to an enterprise client* and *an institutional unit producing official translations* — each described by their obligations, not their industry. No invented customers, no "trusted by". |
| **Visual concept** | Two paragraphs with a small set of obligation bullets. |
| **Capability shown** | Composite of pillars |
| **Primary CTA** | For LSPs → / For institutions → |
| **Target audience** | Both |

---

### S10 — Proof of mechanism, openly

| | |
|---|---|
| **Objective** | Offer the one form of proof VeritasCAT actually has |
| **Heading** | **Don't take our word for it. Read the register.** |
| **Supporting copy** | Every capability on this site is listed in a public register with its implementation status, how it is verified, and its current limitations. Where something is not yet live, the register says so. |
| **Visual concept** | A small excerpt of the actual register table (3–4 rows), rendered as a document. |
| **Capability shown** | The register itself |
| **Primary CTA** | Open the capability register |
| **Target audience** | Technical evaluators, procurement |

---

### S11 — Closing CTA

| | |
|---|---|
| **Objective** | Convert without pressure |
| **Heading** | **Walk through the evidence chain with us.** |
| **Supporting copy** | A 30-minute session with the people who built it: the editor, an MQM adjudication, and a delivery attestation verified in front of you. No slide deck. |
| **Visual concept** | Quiet, dark, single button. |
| **Primary CTA** | Request a walkthrough |
| **Secondary CTA** | Read the platform overview |
| **Target audience** | Both |

**Note on the CTA label.** "Request a walkthrough" replaces "Book a demo". Rationale: there is no self-service demo
environment (`09` §4), and a "demo" CTA implies one exists. "Walkthrough" is accurate about what will happen and sets
a lower-friction expectation than "demo".

---

### S12 — Footer

- Navigation columns (Platform / Solutions / Evidence / Company).
- Legal placeholders (unpublished).
- **Status line**: *"Independent platform. No certification claimed. Pricing on request."*
- No social icons unless the accounts are real and monitored.

---

## 2. What was removed from the current Phase 26 homepage, and why

| Current element | Decision | Reason |
|---|---|---|
| Capability-category cards leading the page | **Moved below the fold (S4–S7)** | The page must lead with the buyer's problem, not the product's architecture. |
| "25 document and resource formats" as a hero-adjacent claim | **Demoted to the production page** | Verified and honest, but a **loss** against 50–100+ (`03` §7). Leading with a losing number is a strategic error. |
| Emphasis on breadth ("everything in one place") | **Replaced with the chain** | Breadth is memoQ's and XTM's game. The chain is VeritasCAT's. |
| Neutral, category-neutral tone | **Replaced with an explicit point of view** | A neutral page cannot be differentiated; it can only be compared. |

---

## 3. Copy rules for whoever implements this

1. **No number without a source.** 25 formats — yes, exact. "70% faster" — never.
2. **No adjective that implies a comparison** ("leading", "best-in-class", "world-class", "#1"). These invite a
   comparison VeritasCAT loses on every available metric.
3. **No "AI-powered" as a lead.** State what is actually true: the platform connects the provider the customer
   chooses, and human judgement is governed.
4. **Every limitation stays with its claim.** If a sentence claims signed delivery, the corresponding limit sentence
   belongs in the same section, not in a footnote.
5. **British spelling**, consistent with the existing site (`organisation`, `recognised`, `prioritise`).
6. **No customer names, logos, testimonials or counts** until an owner-approved reference exists.
7. **Sentence case headings.** No Title Case Except For Proper Nouns, no ALL CAPS emphasis.

**Confidence**: high on the section sequence (it follows the competitor patterns that work and inverts the one pattern
VeritasCAT cannot use — the trust bar). Medium-high on S8 (honest limits) — it is the highest-variance element on the
page and should be measured.
