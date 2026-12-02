# 05 — Market positioning strategy

**Prerequisite**: [`04-veritascat-capability-evidence.md`](04-veritascat-capability-evidence.md) (what is true) and
[`03-competitive-feature-matrix.md`](03-competitive-feature-matrix.md) (what is winnable).

---

## 1. The hypothesis under test

The brief proposed evaluating this four-part identity, explicitly as a *hypothesis*:

> **VeritasCAT — Institutional Language Operations**
> Translation production · Operational control · Linguistic governance · Enterprise connectivity

**Verdict: the hypothesis is directionally right, but it is not yet a positioning. It is a taxonomy.**

The four pillars describe *what the product contains*, and they contain it accurately — `04` confirms every one is
implemented. But an architecture is not a promise. "Institutional Language Operations" describes a category; a buyer
does not wake up needing a category. Worse, `01` §2 and `02` (Phrase) demonstrate the specific trap: **Phrase already
owns "governance", "auditable" and "traceable"** in this exact market, with real analyst badges behind the words.

So the research must answer a sharper question than "are these four pillars real?" (they are). It must answer:
**what can VeritasCAT say that Phrase cannot say back?**

---

## 2. Segment choice — who this is for, and who it is deliberately not for

Eight candidate groups were assessed. The decisive criterion is not market size (unknowable without owner data) but
**fit with verified capability** (`04`) and **the availability of a trust path** (`01` §3).

| Segment | Fit with product | Commercial pull | Competition | Verdict |
|---|---|---|---|---|
| **LSPs** (5–100 linguists, own vendor network) | **Very high** — LSP-shaped ops: workflow, SLA, business calendars, client delivery reports, 6 roles incl. `client` | High: they buy software to run their business, and they feel the quality/evidence problem daily | memoQ, XTM (+XTRF), Across, Trados | **PRIMARY** |
| **Institutional / regulated enterprise translation units** (government, legal, official documents, certification-critical) | **High** — MQM adjudication, calibration, signed delivery, SSO/SCIM, client role | Medium-high ACV, slow cycle, demands evidence over logos | Across, memoQ, Phrase, RWS | **PRIMARY (second)** |
| **Corporate localization teams** (product/content, 3–20 locales) | Medium — no connectors, no CMS/Git integration, no TMS plumbing | High volume of deals but wrong shape | Phrase, Smartling, Lokalise, Crowdin | Secondary / future |
| **Technical & specialised translation teams** (medical, legal, engineering) | High on governance, medium on format depth | Good | memoQ, Across | Secondary (overlaps institutional) |
| **Independent professional translators** | Low — no desktop tool, no offline, no per-seat pitch | Low ACV, high support | Trados, Wordfast, Matecat (free) | **Future, only with a real free tier** |
| **Translation agencies** (1–4 people, mostly reselling) | Medium — same as LSP but price-sensitive | Low ACV | memoQ, Smartcat | Future |
| **Enterprise translation departments** (in-house, 50+) | Medium-high | High ACV | RWS, Phrase, TransPerfect | Secondary |
| **Government / institutional translation units** | **High** — sovereignty, evidence, auditability, SSO/SCIM | High, slow, procurement-heavy | Across, RWS | **PRIMARY (second)** |

**Decision: two primary segments, both of which are already "translation organisations" rather than content teams.**

1. **Language service providers** who must prove quality to *their* clients.
2. **Institutional translation units** (government, legal, regulated) who must prove quality to *an auditor*.

Both share the same underlying job: **prove the work was done to standard, and be able to show it.** That shared job is
what allows one message to serve two segments — and it is precisely why a third segment (corporate content teams) is
*excluded*: they do not have that job. They have a speed-and-cost job, which is Smartcat's and Lokalise's game.

**This is the single most consequential strategic decision in the report**, and the reasoning is explicitly:

> VeritasCAT's four strongest verified capabilities — signed delivery attestation, MQM adjudication, calibration, and a
> client-safe evidence report — are only *valuable* to a buyer whose customer or regulator asks "prove it". Buyers
> without that requirement will always prefer a competitor with 80+ formats, 60 connectors and $1/word AI. Targeting
> them would mean competing with the wrong weapons.

---

## 3. Category definition

Three categories were evaluated.

| Category | Verdict | Reasoning |
|---|---|---|
| "Enterprise CAT platform" | **Rejected as the lead** | "CAT tool" is the *Trados/Wordfast/Matecat* frame — desktop fidelity, format breadth, price. All three are losses (`03` §7). It also caps the value story at the editor, discarding the governance half of the product. |
| "Enterprise TMS" | **Rejected as the lead** | Occupied densely (memoQ "translation management for your team", XTM, Phrase, Lokalise). It describes plumbing, promises nothing, and invites a feature checklist VeritasCAT loses. |
| **"Institutional language operations"** | **Accepted, with a mechanism-specific lead** | It is a real, empty category: it names *operations* (not just tooling) for *institutions* (organisations with evidentiary obligations). Across occupies the adjacent *sovereignty* part of this terrain but sells a language server, not an evidence chain. |
| "Integrated CAT/TMS + linguistic quality platform" | Rejected as the lead | Accurate and forgotten by noon. Useful as a descriptive *sub*-line, not a position. |

**Category: Institutional Language Operations.**
**Positioning lead (what makes it different from "governance"): the evidence, not the intention.**

---

## 4. Core positioning statement

> **VeritasCAT is the language operations platform for organisations that have to prove the work was done to
> standard.**
>
> Professional translators work in a real CAT editor. Projects run on governed workflows with SLAs measured in working
> time. Quality is a human judgement recorded against a versioned MQM framework, adjudicated when reviewers disagree,
> and reported with inter-rater agreement. Every delivery ships with an attestation your client can verify
> independently — against a published key, without having to trust us.
>
> Translation memory, terminology, SSO, SCIM, scoped APIs and signed webhooks are in the platform, not in an
> enterprise tier.

Why each clause is defensible, mapped to `04`:

| Clause | Evidence | Class |
|---|---|---|
| "real CAT editor" | P1 in-browser segment editing with revisions + review | A |
| "governed workflows" | O1 recorded transitions, templates, assignment | A |
| "SLAs measured in working time" | O2 + **O3 business calendars** | A |
| "versioned MQM framework" | P6 framework normalisation + digest | A |
| "adjudicated when reviewers disagree" | P6 adjudication path | A |
| "inter-rater agreement" | P6 Cohen's κ + `calibration` report | A |
| "client can verify independently" | D1–D3 signed attestation, published key | A |
| "SSO, SCIM… not an enterprise tier" | C1, C2, I2 at platform level | A/B |
| "scoped APIs, signed webhooks" | C3, C4, C5 | A |

Every clause is an **A** or a qualified **B**. Nothing rests on a **D** or an **E**. Crucially, **the
positioning statement contains no adjective that requires a customer logo, a certification, or a benchmark.**

---

## 5. Differentiation strategy — from "governance" to "verification"

The competitive problem in one line: **Phrase says "governance"; VeritasCAT must say "check it yourself".**

Three defensible layers, in ascending order of durability:

**Layer 1 — Mechanism specificity (available now, copyable in ~2 years).**
Name the artefacts: signed attestation + published key; MQM framework versioning with a definition digest;
adjudication records; Cohen's κ; the `calibration` report; business-calendar SLA. Competitors cannot copy the *copy*
without building the *thing*, because the copy makes a falsifiable promise. This is the whole of the near-term moat.

**Layer 2 — The closed chain (available now, hard to copy, genuinely architectural).**
The value is not any single feature but that they connect:

```
deterministic QA gate ──► human MQM evaluation ──► adjudication ──► calibration (κ)
        │                        │                      │               │
        └──────────────► reporting (5 families, 14 reports) ◄───────────┘
                                 │
                                 ▼
                   signed delivery attestation ──► client verifies with published key
```

A point product can add a quality score in a quarter. Re-architecting a TMS so that quality evidence flows into a
signed, client-verifiable delivery artefact touches the data model, the report engine, the handover boundary and the
key management. **That is the defensible differentiator, and it is already built.**

**Layer 3 — The evidence standard as a market norm (aspirational, 3+ years).**
If VeritasCAT publishes an open verification procedure, "can you show me the attestation?" becomes a question LSP
buyers learn to ask. That converts VeritasCAT's private feature into an industry expectation — the only mechanism by
which a small vendor can make a large vendor's roadmap move. Aspirational, and stated as such.

**What is explicitly NOT the differentiation** (each rejected with evidence in `03` §9): AI, formats, connectors,
price, speed, certification, logos, "all-in-one".

---

## 6. Messaging pillars

Four pillars, each with the *promise* (for the homepage) and the *proof* (for the product page). Note the deliberate
ordering: the evidence pillar leads, because it is the only one no competitor can mirror.

| # | Pillar | Promise (buyer-facing) | Proof (page-level) | Backing |
|---|---|---|---|---|
| **1** | **Verifiable delivery** | "Your client can verify the delivery without trusting you." | Signed attestation, published public key, client-side verification procedure | D1–D3 |
| **2** | **Governed language quality** | "Quality is a documented human judgement, not a model's opinion." | Versioned MQM frameworks, weighted scoring, adjudication, inter-rater agreement, calibration report | P6, R1 |
| **3** | **Operational control** | "Projects, assignments, SLAs and escalations are governed — including working time." | Workflow templates and recorded transitions, business calendars, SLA evaluation, escalation, notification delivery, client-safe reports | O1–O5, R3 |
| **4** | **Enterprise-ready by default** | "Identity, provisioning and integration are in the platform, not sold back as an add-on." | OIDC SSO, SCIM 2.0, TOTP MFA, six enforced roles, DB-level tenancy, scoped API credentials, signed webhooks, OpenAPI contract | C1–C5, I1–I5 |

Pillar 1 carries the differentiation. Pillars 2–4 carry the *credibility* and the evaluation checklist. **Do not lead
with pillar 4** even though it is easiest to prove: "we have SSO" is table stakes and reads as a defensive vendor.

---

## 7. Brand personality

**"The auditor's ally, not the salesman's."**

| Trait | Expressed as | Deliberately avoided |
|---|---|---|
| Precise | Exact numbers, named artefacts, no rounding up | "70+ formats", "near-human accuracy", "up to 100%" |
| Unhurried | Explains mechanism, shows the procedure | Urgency banners, countdowns, "book now" pressure |
| Institutional | Dark navy, restrained type, document-like density | Gradient AI-startup hero, floating 3D shapes, chatbot-first |
| Candid | States what is *not* claimed (no certification, no pricing, no logos) | Implying certifications or partnerships |
| Technically credible | Shows the key, the framework version, the κ | Claims without a mechanism |

**Candour is a deliberate marketing asset, not a legal necessity.** In a market where every competitor's home page
promises 100% automation, 95% accuracy and 70% savings, a vendor that publishes *"we do not claim a certification we
do not have"* becomes memorable and trustworthy by contrast. This is the brand's cheapest and strongest asset, and it is
entirely within VeritasCAT's control.

---

## 8. Elevator pitch (three lengths)

**10 words (the strapline):**
> Language operations with evidence you can verify.

**25 words (the homepage sub-line):**
> The language operations platform for organisations that must prove translation quality — governed MQM, operational
> SLAs, and deliveries your client can verify independently.

**75 words (the "what is this" paragraph):**
> VeritasCAT runs professional translation production the way an institution has to: a real CAT editor for translators,
> governed workflows and SLAs measured in working time, and linguistic quality recorded against a versioned MQM
> framework — adjudicated when reviewers disagree, and reported with reviewer agreement. Every delivery carries a
> signed attestation your client can check against a published key. Identity, provisioning and APIs are included, not
> upsold.

---

## 9. Homepage headline options (evaluated, not just offered)

The brief forbids empty slogans. Each option is assessed against: is it *specific*, is it *provable*, does it
*survive a competitor reading it*, and does it *exclude the wrong buyer*.

| # | Headline | Assessment |
|---|---|---|
| **1** | **"Prove the translation was done to standard."** | Strongest. Specific, falsifiable, states the buyer's job, and no competitor can say it without building the evidence chain. Excludes content-speed buyers — correctly. **RECOMMENDED.** |
| 2 | "Language operations with evidence you can verify." | Good strapline; slightly abstract as an H1 because "language operations" is a category the buyer may not know yet. Use as sub-line. |
| 3 | "Translation quality your client can check." | Very clear, very narrow. Excellent for the LSP landing page (`06`), too tactical for the homepage. |
| 4 | "Institutional language operations, with the evidence to match." | Accurate, differentiated, but leads with jargon. Use on the institutional solution page. |
| 5 | "Governed translation, verifiable delivery." | Clean and correct; loses because Phrase owns "governed" and the pair reads like a feature list. |
| — | "The future of translation" / "Translation, reimagined" / "AI-powered translation platform" | **Rejected**: unfalsifiable, indistinguishable, and (for the third) an immediate loss on `03` §9. |

**Recommended pair:**
- **H1: "Prove the translation was done to standard."**
- **Sub: "VeritasCAT is the language operations platform for translation teams and LSPs whose clients — and auditors —
  ask for evidence, not assurances. Governed MQM quality, operational SLAs measured in working time, and deliveries
  signed so they can be verified independently."**

Note what the sub-line does *not* say: no "AI-powered", no "all-in-one", no percentage, no customer count. Every noun
maps to an **A**-class capability in `04`.

---

## 10. Commercial proof strategy — how to build trust without logos

Ranked by cost and by how soon it can be deployed. This is the bridge between positioning and the trust document
(`11`).

| Tier | Device | Cost | Available | Notes |
|---|---|---|---|---|
| **T1 (now)** | **Verifiable mechanism**: publish the attestation verification procedure, the MQM framework model, the κ methodology | Engineering writing only | **Now** | The only trust asset that requires no third party. Do this first. |
| **T1 (now)** | **Candour page**: what we do not claim (no certification, no pricing, no logos, no benchmark) | Words | **Now** | Already partially exists in `content-to-evidence-matrix.md`; make it public. |
| **T1 (now)** | **Live system status / capability register**: the public version of `04`, with class A/B/C marks | Discipline | **Now** | Radical, memorable, and impossible to fake. |
| **T2** | **Design-partner programme** with 2–3 named-on-request partners | Sales effort | After owner decision A | Converts to logos later; must never be implied before it exists |
| **T2** | **A public verification tool**: paste an attestation, get a verdict | Small build | After D1 hardening | Would be the single most persuasive page on the site |
| **T3** | **Security questionnaire pack** (self-attested, not certified) | Weeks | Negotiable | Answers procurement without claiming certification |
| **T4** | **SOC 2 Type 1 → Type 2** | Months, $ | Only after revenue | The eventual answer to rank 1 in `01` §3. Not now, not promised |

---

## 11. Why this positioning is credible *based on the actual product*

The test the brief demands: could VeritasCAT ship this claim **today**, to a technical evaluator, and survive?

1. **Every positioning clause has an A-class artefact behind it** (§4 table). No clause requires a customer, a
   benchmark, a certification or a partnership.
2. **The differentiator is a mechanism, not an adjective.** "Your client can verify the delivery" can be demonstrated in
   a single screen: a package, a signature, a published key, a verification result.
3. **The target buyer's job matches the capability set.** An LSP being asked "how do you know the quality was
   acceptable?" has no good answer today. VeritasCAT's answer is a framework, an adjudication record, a κ figure and a
   signed delivery. That is a *complete* answer, not a feature.
4. **It declines the unwinnable fights** (`03` §9) instead of reframing them. That is what makes it survivable against a
   competitor with a bigger marketing budget: VeritasCAT is not claiming to be better at AI, formats, connectors or
   price.
5. **It is uncomfortable in the right way.** It excludes the largest buyer pool (corporate content teams) and offers no
   free trial. Those are costs the strategy accepts deliberately, and they are stated in `12` §6 as risks rather than
   hidden.

---

## 12. Positioning risks and honest counter-arguments

| # | Risk | Severity | Mitigation |
|---|---|---|---|
| R1 | **Buyers may not want evidence; they may want speed and cost.** The unoccupied position could be unoccupied because it is unwanted. | **High** | Validate with the first 10 LSP conversations before committing the homepage. The mechanism evidence is cheap to produce, so a failed test costs writing, not engineering. This is the single highest-severity risk in the report. |
| R2 | "Institutional" may read as **slow, expensive, bureaucratic** to an LSP owner who wants to grow. | Medium | Keep the promise operational ("SLAs, escalation, client reports"), not bureaucratic. Test the word; it is a label, not a slogan, and can be swapped. |
| R3 | Phrase (or RWS) launches an "attestation" feature and the moat narrows. | Medium | Layer 2 (the closed chain) is the real moat, not the attestation alone. Also: an incumbent adding it *validates* the category, which helps the smaller vendor if it already owns the message. |
| R4 | No logos and no badges will lose deals to memoQ/Smartcat at the procurement stage regardless of positioning. | **High** | Unavoidable near-term. Mitigation is the T2 security questionnaire pack and design partners. Must be stated to the owner as a genuine commercial handicap (`12` §6). |
| R5 | The candid "what we do not claim" page may read as weakness. | Low-medium | A/B test. It is unusual enough that it will either differentiate sharply or hurt; it will not be neutral. |

**Confidence**: **high** that the four pillars are implemented and that the evidence chain is unique in the research
set. **Medium** that LSP and institutional buyers prioritise evidence over speed and cost (R1) — this is the key
assumption the owner should test first, and no amount of desk research can settle it.
