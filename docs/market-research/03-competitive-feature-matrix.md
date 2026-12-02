# 03 — Competitive feature matrix

**Research date 2026-10-27.** Read from live pages. See [`SOURCES.md`](SOURCES.md).

## How to read this matrix — please do not skim this part

| Mark | Meaning |
|---|---|
| **Y** | The vendor states the capability on its public site, on a page reachable without a sales call. |
| **Y\*** | Stated, but **only as an Enterprise/custom tier** or only with qualification. |
| **—** | **Not found** on the public site during this research. **This does not mean it is absent from the product.** It means it is not publicly claimed, or I did not find the page. |
| **?** | Could not be determined without contacting sales. |
| *(claim)* | The vendor's own claim, not independently verified by me. |

**Two honest warnings.**

1. A dash is **not** a weakness. Much of what an enterprise TMS does is deliberately not published. Presenting dashes as
   competitive gaps would be fabricating competitor weaknesses, which this assignment forbids. Where I assert a gap in
   `01`/`02`, I say "observably absent from the public site", never "the product lacks it".
2. **VeritasCAT's column is not comparable like-for-like** with the others: it is derived from source code and tests
   (see [`04`](04-veritascat-capability-evidence.md)), whereas competitor columns are derived from marketing pages. A
   competitor may well have a capability it does not advertise. The VeritasCAT column is therefore *stricter*, not
   flattering.

---

## 1. Segment and commercial posture

| | Trados | Smartcat | XTM | Phrase | memoQ | TransPerfect | Smartling | Crowdin | Lokalise | Wordfast | Matecat | Across | **VeritasCAT** |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Primary buyer | Translator + LSP + Enterprise | Marketing/content ops | Enterprise + LSP | Enterprise | Enterprise + LSP | Enterprise (industry) | Enterprise | Developers | Product/marketing | Translators | Anyone | Enterprise/LSP (DACH) | **LSP + institutional enterprise** |
| Segment commitment | 3 explicit branches | 5 departments | 2 sides of market | Enterprise only | SMB→enterprise | Industry verticals | 3 functions | Dev + community | 2 personas | 4 segments | Flat | 3 segments | **2 (see `05`)** |
| Self-serve trial | Y (14-day) | Y (free) | — | — | — | — | Y (free) | Y (30-day ent.) | Y (14-day) | Y (downloads) | Y (free forever) | — | **— (no instance)** |
| Demo request | Y | Y | Y | Y | Y | Y | Y | Y | Y | — | — | Y | **— (no channel yet)** |
| Published pricing | **Y** | **Y** | — | — | — | — | — | — | **Y** | Y (per product) | free | — | **— (deliberate)** |
| Recurring group demo | — | **Y** (weekly) | — | — | — | — | — | — | — | — | — | — | — |

---

## 2. Product breadth

| | Trados | Smartcat | XTM | Phrase | memoQ | TransPerfect | Smartling | Crowdin | Lokalise | Wordfast | Matecat | Across | **VeritasCAT** |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| In-browser editor | Y | Y | Y | Y | Y | Y | Y | Y | Y | — (desktop/Word) | **Y** | Y | **Y** |
| Desktop editor | Y (Studio) | — | — | — | Y | — | — | — | — | **Y** | — | Y | **—** |
| In-context / WYSIWYG preview | Y ("work directly in-layout") | Y | Y | Y | Y | Y | Y | Y | Y | — | — | Y | **Y** (render sidecar) |
| Dedicated reviewer experience | Y | Y | Y | Y | Y | Y | Y" | Y | Y | — | — | Y | **Y** |
| Client portal / client-safe view | ? | Y | Y | Y | Y | Y | Y | ? | ? | — | — | Y | **Y** (client role + client delivery report) |
| Translation memory | Y | Y | Y | Y | Y | Y | Y | Y | Y | **Y** (core) | Y | Y | **Y** |
| Terminology management | Y (MultiTerm) | Y | Y | Y | Y | Y | Y | Y (glossary) | Y (glossary) | Y | Y | **Y** (core) | **Y** |
| Machine translation | Y (LW Pro + any LLM) | Y | Y | Y | Y | Y (Tower LLM) | Y | Y (BYO) | Y | Y | Y (ModernMT) | Y | **Y** (BYO provider) |
| LLM / generative features | Y (AI Bridge) | Y (agents) | Y (XTM IQ) | Y | Y | Y (agents) | Y | Y (AI agent) | Y (AI profiles) | — | — | Y (AI agent, upcoming) | **C** (provider gateway only) |
| Workflow automation | Y | Y | Y | Y | Y | Y | Y | Y | Y | — | — | Y | **Y** |
| Project management | Y | Y | Y (+XTRF business mgmt) | Y | Y | Y | Y | Y | Y | — | — | Y | **Y** |
| Reporting / analytics | Y | Y (ROI dashboard) | Y | Y | Y (analytics tab) | Y | Y | Y | Y (quality dashboard) | — | — | ? | **Y** (5 families / 14 reports) |

---

## 3. Quality — the axis this research cares about most

| | Trados | Smartcat | XTM | Phrase | memoQ | TransPerfect | Smartling | Crowdin | Lokalise | Across | **VeritasCAT** |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Rule-based QA (tags, placeholders, numbers) | Y | Y | Y | Y | Y | Y | Y | **Y** ("built-in QA checks") | Y | Y | **Y** (blocks export) |
| AI quality scoring | Y | Y | Y (TQI) | Y (Quality Estimation) | ? | Y ("every output scored") | Y ("quality scored on every job") | Y | Y (AI scoring) | Y (TM check) | **—** (no AI scoring) |
| Quality-based routing | **Y** (Confidence routing) | — | **Y** (TQI Routing) | Y (Auto Adapt) | — | Y | Y | — | Y (Smart HITL Routing) | — | **—** |
| **Linguistic quality framework (MQM)** | — | — | — | — | — | — | — | — | — | — | **Y** (versioned frameworks) |
| **Weighted scoring profiles** | — | — | — | — | — | — | — | — | — | — | **Y** |
| **Human adjudication of disagreements** | — | — | — | — | — | — | — | — | — | — | **Y** |
| **Inter-rater agreement (Cohen's κ)** | — | — | — | — | — | — | — | — | — | — | **Y** (computed, reported) |
| **Reviewer calibration vs reference** | — | — | — | — | — | — | — | — | — | — | **Y** (`calibrate_against_reference`) |
| Calibration report | — | — | — | — | — | — | — | — | — | — | **Y** (in reporting catalogue) |

**This is the heart of the finding.** Every competitor on the top three rows sells quality as an **inference** (an AI
score, producing a routing decision). No competitor describes quality as an **adjudicated human process with measured
reviewer agreement**. Those are different products for different risk appetites:

- *Inference quality* answers: "can we skip a human?"
- *Adjudicated quality* answers: "**can we prove a human did this to standard, and that the human is calibrated?**"

The second question is the one an institutional buyer (regulated industry, government, legal, certification-critical
content) has to answer to their own auditor. It is also the one nobody is answering publicly.

**Caveat I must state against my own finding**: absence of the *message* is not evidence of absence of the *feature*.
memoQ and Across may have quality modules not described on their homepages. What is defensible is narrower and still
valuable: **no vendor in this set chooses to lead with adjudicated quality**, which means the message space is open and
the buyer is currently being sold a different idea of quality.

---

## 4. Delivery integrity — the clearest unoccupied position

| | Trados | Smartcat | XTM | Phrase | memoQ | TransPerfect | Smartling | Crowdin | Lokalise | Across | **VeritasCAT** |
|---|---|---|---|---|---|---|---|---|---|---|---|
| "Auditable" asserted | **Y** | — | — | **Y** | Y | — | — | — | Y (audit logs, Enterprise\*) | Y (audit logs) | **Y** (as mechanism) |
| Delivery package assembly | ? | Y | Y | Y | Y | Y | Y | Y | Y | Y | **Y** |
| **Signed delivery artefact** | — | — | — | — | — | — | — | — | — | — | **Y** |
| **Published verification key for the client** | — | — | — | — | — | — | — | — | — | — | **Y** |
| **Client can verify without trusting vendor** | — | — | — | — | — | — | — | — | — | — | **Y** |
| Non-repudiation / qualified signature claim | — | — | — | — | — | — | — | — | — | — | **— (deliberately not claimed)** |

Phrase's exact words — *"Every output remains auditable and traceable against global regulatory standards"* — are the
market's strongest auditability claim, and they remain a **promise**. VeritasCAT's is a **procedure the client runs**.

---

## 5. Enterprise identity, security and governance

| | Trados | Smartcat | XTM | Phrase | memoQ | TransPerfect | Smartling | Crowdin | Lokalise | Across | **VeritasCAT** |
|---|---|---|---|---|---|---|---|---|---|---|---|
| SSO | Y | **Y\*** (Anticipate tier) | Y | Y | Y | Y | Y | Y | **Y\*** (Enterprise only) | Y | **Y** (platform level) |
| SCIM provisioning | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | **Y** (SCIM 2.0) |
| MFA / 2FA | ? | **Y\*** (Anticipate tier) | ? | ? | ? | ? | ? | ? | **Y\*** (Advanced+) | ? | **Y** (TOTP, platform level) |
| Role-based access | Y | Y | Y | Y | Y | Y | Y | Y | Y | Y | **Y** (6 fixed roles) |
| Audit logs | ? | ? | ? | ? | ? | ? | ? | ? | **Y\*** (Enterprise) | Y | **C** (recorded transitions; no general audit-log product) |
| Tenant isolation in DB | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | **Y** (row-level) |
| ISO 27001 | — | **Y** | — | ? | **Y** | ? | ? | ? | ? | ? | **— (not claimed)** |
| SOC 2 | — | **Y** | — | ? | **Y** (Type 2) | ? | ? | ? | ? | ? | **— (not claimed)** |
| GDPR statement | — | **Y** | — | Y | **Y** | Y | Y | Y | Y | Y | **— (deliberately not claimed)** |
| Public sub-processor / DPA | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | **—** |
| Data residency / sovereignty messaging | **Y** (nav pillar) | — | — | — | — | — | — | — | — | **Y** (pillar 1) | **—** |

**The asymmetry that matters commercially**: at Lokalise and Smartcat, **SSO and MFA are paid-tier gates**. VeritasCAT
has both at platform level, plus SCIM. That is a stateable difference in *packaging*, not in *capability*, and it should
be said that way — "included, not an enterprise add-on" — without naming anyone.

---

## 6. Integrations and API

| | Trados | Smartcat | XTM | Phrase | memoQ | Smartling | Crowdin | Lokalise | **VeritasCAT** |
|---|---|---|---|---|---|---|---|---|---|
| Named connectors | Y ("0+ connectors") | **Y** (~18 named) | Y | Y | Y | **Y** ("50+") | **Y** ("hundreds") | **Y** ("60+") | **—** (none) |
| REST API | Y | Y\* | Y | Y | Y | Y | Y | **Y** ("95 endpoints") | **Y** |
| API credentials / scopes | ? | ? | ? | ? | ? | ? | ? | ? | **Y** (closed scopes) |
| Idempotency | ? | ? | ? | ? | ? | ? | ? | ? | **Y** |
| Rate limiting (documented) | ? | ? | ? | ? | ? | ? | ? | ? | **Y** (implemented, numbers not published) |
| Webhooks | Y | Y | Y | Y | Y | Y | Y | **Y** ("33 webhooks") | **Y** (signed + retry + dead-letter) |
| CLI / SDKs | — | Y (CLI) | — | Y | — | — | Y | **Y** ("10 SDKs") | **—** |
| Public developer docs site | Y | Y | Y | **Y** (Developer Hub) | ? | Y | Y | Y | **—** (contract only) |

**VeritasCAT loses this comparison on every publicly visible measure and must not fight here.** Its genuine API
strengths (scoped credentials, idempotency, signed webhooks with dead-letter, an OpenAPI contract) are *engineering
hygiene* that buyers discover during evaluation, not headline material.

---

## 7. File formats — the comparison VeritasCAT must stop making

| Trados | Smartcat | Crowdin | Matecat | Lokalise | **VeritasCAT** |
|---|---|---|---|---|---|
| "50+ file types" | "All 80+ formats" | "100+ file formats" | **"77 file formats"** | "30+ file formats" | **25 document and resource formats** |

VeritasCAT's 25 is exact, verified and honest — and it is **the lowest number in the set except Lokalise's 30+**, which
Lokalise compensates for with developer-centric formats. Any message built on format breadth is a *loss*, which is
concrete, evidence-based justification for demoting it from the homepage (a change from the Phase 26 emphasis).

---

## 8. Website and conversion strategy comparison

| | Trados | Smartcat | XTM | Phrase | memoQ | Smartling | Crowdin | Lokalise | **VeritasCAT (Phase 26)** |
|---|---|---|---|---|---|---|---|---|---|
| Segment branch in hero | **Y** (3-way trial) | Y (5 departments) | — | — | — | Y (3 functions) | Y (2 products) | Y (2 personas) | **N** (single message) |
| Problem-first section | — | — | — | — | **Y** (Word/Excel pains) | — | — | **Y** (two failure modes) | N |
| Product mechanism explainer | — | Y (steps) | — | Y (pillars) | — | — | **Y** (6-step pipeline) | — | N |
| Trust in first screen | Logos | **Badges** | Counters | Logos | Counters+logos | **Awards** | G2 count | Counters | **None available** |
| Product screenshots | Y (illustrations) | Y | Y (GIF) | Y | Y | **Y (desktop + mobile)** | Y | Y | Y (synthetic previews) |
| Named customer stories | Y | Y | Y | **Y (many)** | Y | Y | Y | Y | **N (none)** |
| Live/demo-in-hero | — | — | — | — | — | — | — | — | N |
| Dark, institutional visual tone | Y | light/bright | light/violet | light | light | light/purple | light | light | **Y (navy/cyan — distinct)** |

**Note on visual identity, since it is a differentiator that costs nothing**: almost the entire set uses light,
high-saturation, startup-adjacent palettes (Smartcat and Lokalise bright; XTM violet; Smartling purple; Phrase, memoQ,
Crowdin light/neutral). The mature-institutional, dark-navy treatment VeritasCAT already uses is **visually
differentiated in this specific market**, and appears closer to Across (the most institutional competitor) than to the
AI-startup cohort. This supports **retaining** the existing palette — see `08` §2.

---

## 9. Summary scorecard — where VeritasCAT can and cannot compete

| Axis | Verdict | Evidence |
|---|---|---|
| AI capability | **Lose — do not compete** | 12/12 lead with or build on it; VeritasCAT has a provider gateway only |
| AI quality scoring / routing | **Lose** | Table stakes at Trados/XTM/Phrase/Lokalise |
| Format breadth | **Lose** | 25 vs 50–100+ |
| Integrations / connectors | **Lose** | 0 named vs 18–60+ |
| Pricing / cost arbitrage | **Lose** | Cannot evidence savings; Smartcat prices at $1.20/1k words |
| Certification / analyst trust | **Lose (temporarily)** | No audit, no badges |
| Logos / scale / testimonials | **Lose (temporarily)** | No referenceable customers |
| **Adjudicated linguistic quality** | **Win — unoccupied** | No competitor leads with it |
| **Client-verifiable delivery evidence** | **Win — unoccupied** | No competitor offers it |
| **Platform-level identity (SSO/SCIM/MFA)** | **Win on packaging** | Competitors gate SSO to Enterprise |
| **Operational SLA with business calendars** | **Win — quietly** | Nobody models working time |
| **Coherent governance chain, end to end** | **Win on architecture** | QA gate → MQM → calibration → reports → signed delivery |
| In-browser CAT + enterprise governance in one product | **Differentiated** | Trados splits desktop/cloud; enterprise suites lack a real CAT editor |

**Strategic conclusion.** VeritasCAT can win **four** axes, all of them evidence-shaped, and loses eight, five of them
permanently. A positioning that leads with any of the eight losses is a losing proposition regardless of execution
quality. This single conclusion drives `05`, `06`, `07` and `12`.

**Confidence**: high for the win/lose verdicts (directly observed). Medium for "unoccupied" claims, which rest on the
absence of a public message rather than the absence of a feature.
