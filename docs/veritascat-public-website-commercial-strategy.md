# VeritasCAT — public website and commercial strategy

**Executive report · research completed 2026-10-27 · status: for owner decision, not approved**

Companion documents: [`market-research/`](market-research/) (12 documents + sources). This report is the summary;
the analysis is in the package.

---

## 1. The question, and the answer

> How should VeritasCAT present itself as a credible, differentiated, enterprise-grade CAT/TMS platform that
> customers will understand, trust, and want to evaluate?

**As the language operations platform that can prove the work was done to standard.**

Lead with an **evidence chain** — signed, client-verifiable delivery; MQM quality as an adjudicated human judgement
with measured reviewer agreement; operational SLAs measured in working time — rather than with the AI, breadth and
price claims that VeritasCAT cannot win. Back every statement with a published, dated capability register that also
says what is *not* claimed.

---

## 2. What the research found

### 2.1 AI is not a differentiator; it is the price of entry
Twelve of twelve competitor homepages lead with AI or build their positioning on it. A VeritasCAT positioning built on
"AI-powered translation" would be
invisible by construction. Confirmed across every platform examined.

### 2.2 "Governance" is already taken
Phrase owns it, explicitly and well: *"At scale, ungoverned AI output is a liability. Phrase turns governance into a
competitive advantage … Every output remains auditable and traceable against global regulatory standards."*

VeritasCAT cannot win the word **governance**. It can win the level beneath it: **verification**. Phrase promises
auditability; VeritasCAT ships an artefact the client checks against a published key.

### 2.3 The incumbents' trust playbook is entirely unavailable
Trust devices rank: certification badges → analyst badges → customer logos → scale counters → named testimonials →
mechanism evidence. VeritasCAT has none of the first five. **The sixth is unoccupied by every competitor**, and it is
the only axis available.

### 2.4 Quality is sold as inference everywhere, and as evidence nowhere
Trados "Confidence routing", XTM "TQI Routing", Phrase "Quality Estimation", Lokalise "AI Scoring" — all infer quality
from a model and route work accordingly. **No platform describes quality as an adjudicated human process with measured
reviewer agreement.** These answer different questions: *"can we skip a human?"* versus *"can we prove a human did this
to standard, and that the human is calibrated?"* The second is the institutional buyer's question, and nobody is
answering it publicly.

### 2.5 VeritasCAT loses eight competitive axes and wins four
Measured against the thirteen platforms: lost on AI, AI quality scoring, format breadth (25 vs 50–100+), connectors
(0 vs 18–60+), price, speed, certification and logos. Won on adjudicated linguistic quality, client-verifiable
delivery evidence, platform-level identity (competitors gate SSO to Enterprise tiers), and SLA modelling with business
calendars — plus one architectural differentiator: the chain connecting them all.

**A positioning that leads with any of the eight losses is a losing proposition regardless of execution quality.**

### 2.6 The differentiators are content, not code
The four highest-scoring opportunities require **no new engineering**. The capability exists and is tested; it is not
described. The highest-return work in this project is writing.

---

## 3. Recommended position

**Category**: Institutional Language Operations.
**Lead**: the evidence, not the intention.

> **VeritasCAT is the language operations platform for organisations that have to prove the work was done to standard.**
>
> Professional translators work in a real CAT editor. Projects run on governed workflows with SLAs measured in working
> time. Quality is a human judgement recorded against a versioned MQM framework, adjudicated when reviewers disagree,
> and reported with inter-rater agreement. Every delivery ships with an attestation your client can verify
> independently — against a published key, without having to trust us.
>
> Translation memory, terminology, SSO, SCIM, scoped APIs and signed webhooks are in the platform, not in an enterprise
> tier.

**Every clause maps to an implemented, tested capability.** No clause requires a customer, a benchmark, a
certification or a partnership.

**Homepage headline**: *Prove the translation was done to standard.*
**Sub**: *The language operations platform for translation teams and LSPs whose clients — and auditors — ask for
evidence, not assurances.*

---

## 4. Target customers

| Priority | Segment | Why | Evidence |
|---|---|---|---|
| **Primary** | **LSPs** (5–100 linguists) who must prove quality to *their* clients | Product is LSP-shaped: workflow, SLA, business calendars, client-safe reports, six roles including `client` | `04` O1–O5, R3, I1 |
| **Primary** | **Institutional translation units** (government, legal, regulated) who must prove quality to *an auditor* | MQM adjudication, calibration, signed delivery, SSO/SCIM | `04` P6, D1–D3, C1–C4 |
| Secondary | Corporate localization teams; specialised technical/legal teams | Real but lack the evidentiary job; competitors better fit | `03` §9 |
| Future | Independent translators; small agencies | Needs a free tier or trial that does not exist | `01` §4 |
| **Deliberately excluded** | Marketing/content operations | They buy speed and cost — Smartcat's and Lokalise's game | `01` §2 |

**The reasoning for narrowing**: VeritasCAT's four strongest capabilities are only *valuable* to a buyer whose
customer or regulator asks "prove it". Buyers without that requirement will always prefer a competitor with 80+
formats, 60 connectors and $1/word AI.

---

## 5. Website structure

**Reorganisation, not expansion** — roughly the current route count.

```
Platform ▾   Solutions ▾   Evidence   About   [Request a walkthrough]
```

| Route | Role |
|---|---|
| `/home` | Evidentiary problem → evidence chain → two segments |
| `/platform` | The four pillars and the chain that connects them |
| `/platform/translation-production` | Real CAT editor, TM, terminology, QA gate, 25 formats (honest) |
| `/platform/linguistic-quality` | **MQM, adjudication, calibration** — the differentiation |
| `/platform/operational-control` | Workflow, roles, **business-calendar SLA**, escalation |
| `/platform/verifiable-delivery` | **Signed attestation + verification procedure** — no competitor equivalent |
| `/platform/reporting` | 5 families / 14 reports, client-safe boundary |
| `/platform/api` | Scoped credentials, idempotency, signed webhooks, OIDC/SCIM, honest limits |
| `/solutions/lsp` | Primary segment |
| `/solutions/institutional` | Second primary segment |
| `/evidence` | **Public capability register + "what we do not claim"** |
| `/security` | Procurement answers without overclaiming |
| `/about`, `/contact`, legal | As now |

**Nav prominence of "Evidence"** is the strategic signal: no competitor offers the vendor's own limitations in the
primary navigation.

---

## 6. Homepage blueprint (summary)

| # | Section | Job |
|---|---|---|
| S1 | Hero — *Prove the translation was done to standard.* | Problem, category, one primary + one secondary CTA. No logo wall (there are no logos). |
| S2 | **Evidence-chain strip** — QA → MQM adjudication → calibration (κ) → signed attestation | Credibility by mechanism instead of by assertion |
| S3 | Segment router — "We deliver translations" / "We translate for our organisation" | Self-qualification in one click |
| S4 | **Verifiable delivery** (largest treatment) — *An assurance is not evidence.* | The unoccupied claim, made checkable |
| S5 | **Governed quality** — *Quality is a judgement. Ours is documented.* | Score → record |
| S6 | **Operational control** — *SLAs measured in working time.* | The quiet LSP-convincing section |
| S7 | **Enterprise-ready by default** — identity and integration included, not upsold | Clears procurement without leading with it |
| S8 | **What VeritasCAT is not** | Candour as differentiation; pre-empts the evaluator's objection |
| S9 | Who it is for — obligations, not industry logos | Lets the buyer see themselves without fabricated proof |
| S10 | *Don't take our word for it. Read the register.* | The one available proof |
| S11 | *Walk through the evidence chain with us.* | 30 minutes, real product, no slide deck |
| S12 | Footer + status line: *No certification claimed. Pricing on request.* | — |

---

## 7. Visual direction

**Keep the existing palette.** Deep navy `#183852`, cyan `#06BEEF`, white and accessible neutrals is:
- **differentiated** — all twelve competitors use light surfaces; none uses a dark institutional treatment;
- **measured** — all 14 text/background pairs pass WCAG AA, most above 5:1;
- **appropriate** — institutional, document-like, and matched to the positioning.

**Three changes only:**
1. Add a **verified-state colour** (proposed verdigris — must be contrast-measured before shipping) so "verified" has
   a visual language of its own.
2. **Convert card grids to specification lists and tables.** Density signals seriousness; icon cards signal marketing.
3. **Monospace for artefacts** — keys, digests, κ values, versions. It makes the page look engineered, which is the
   point.

No redesign. No new typeface unless the current one is not a grotesque.

---

## 8. Conversion strategy

**The constraint**: there is no trial, no demo environment, no monitored contact channel, no pricing, no legal pages.
Both market-standard funnels are therefore closed. **A dead form would be worse than no form for an evidence-led
brand.**

**Staged, gated on operational readiness:**

| Stage | Action | Gate |
|---|---|---|
| **S1 — ship now** | Read the capability register; read the verification procedure | None |
| **S2** | **Request a walkthrough** (written intake) | A monitored inbox with a named owner and a response commitment that will be met |
| **S3** | **Monthly live walkthrough** (30 min, real product, verifies an attestation live) | A demo environment with synthetic data |
| **S4** | Trial | Multi-tenant onboarding, MT cost control, abuse protection, support capacity |
| **S5** | Published pricing | Commercial model validated against ≥5 real conversations |

**Recommended packaging direction** (advisory): price the platform, not the seat; **do not meter words** (VeritasCAT
has no per-word cost — the customer's MT provider does); tier by **evidence scope**, not by withholding SSO, because
"SSO is an Enterprise add-on" is what every competitor does and what VeritasCAT's positioning says it does not.

---

## 9. The ten recommendations

1. Build `/platform/verifiable-delivery` and publish the verification procedure.
2. Reposition the homepage around *Prove the translation was done to standard.*
3. Elevate MQM to a pillar page with the calibration methodology.
4. Publish `/evidence` — capability register plus a dated "what we do not claim".
5. Split solutions into LSP and Institutional; retire "enterprise" as a label.
6. Demote the 25-format claim; stop competing on breadth.
7. Foreground business-calendar SLA as a named capability.
8. Publish the compliance statement verbatim, and never soften it.
9. Stage conversion; add no form, demo CTA or trial until the channel and environment exist.
10. **Validate before building: talk to ten LSPs and ask whether clients actually demand quality evidence.**

Recommendations 1–9 are worth nothing if recommendation 10 fails. It costs ten conversations and should run in
parallel with the writing.

---

## 10. Owner decisions required

| # | Decision | Blocks |
|---|---|---|
| D1 | Is any referenceable customer, pilot or design partner available? | Trust strategy, `/solutions` |
| D2 | Is there a monitored contact channel with a named owner? | The only conversion action |
| D3 | Hosted, self-hosted, or both? | Any sovereignty claim; institutional page |
| D4 | Will a demo/trial environment exist, and when? | Self-serve vs sales-led; monthly walkthrough |
| D5 | Packaging and price model | `/pricing`; the "on request" framing |
| D6 | Is `/` ever to become the public homepage? | Carried over from Phase 27; unresolved |
| D7 | Approval to enable indexing | Any SEO benefit (`10` §0) |
| D8 | Legal review of privacy and terms | Indexing; any form |
| D9 | Approve or reject the "institutional" label and `/evidence` | Two naming choices carrying the positioning |

---

## 11. Risks, stated plainly

| Risk | Severity |
|---|---|
| **The position may be unoccupied because it is unwanted** — buyers may prefer speed and cost | **High** |
| **No certification will lose procurement-gated deals** regardless of mechanism evidence | **High** |
| "Institutional" may read as slow/bureaucratic to an LSP owner who wants to grow | Medium |
| An incumbent ships an attestation feature | Medium |
| The candour strategy may read as weakness | Medium |
| A small team sustaining a writing programme plus a product | Medium |

**The first two are carried knowingly.** They are the price of a defensible position rather than an unwinnable one.

---

## 12. What this package is, and is not

**Is**: genuine primary research (13 platforms, live pages, 2026-10-27), a capability register verified against source
code and 2,489 tests, a positioning argument, a full website architecture with page specifications, a section-by-section
homepage blueprint, a measured visual assessment, a staged conversion model, and a prioritised plan.

**Is not**: a design. No mockups were produced (that is the next phase). No frontend code was written. No competitor
was trialled. **No keyword volume data was available** — all SEO prioritisation is qualitative and labelled as such.
**No buyer was interviewed** — the central commercial assumption is untested, which is why recommendation 10 exists.

**Research gap most worth closing next**: ten conversations with LSP owners and institutional translation leads,
asking one question — *when your client questions quality, what do you actually send them?*
