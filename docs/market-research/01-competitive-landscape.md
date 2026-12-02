# 01 — Competitive landscape

**Research date 2026-10-27.** All observations read from live pages on that date; see
[`raw/observation-log.md`](raw/observation-log.md) for quotations and [`SOURCES.md`](SOURCES.md) for URLs.

---

## 1. The market is not one market

The single most consequential finding of this research: **"CAT/TMS competitor" is not a coherent category.** The
thirteen platforms examined compete for different buyers, on different economics, with different trust requirements.
Any competitive analysis that averages them produces advice that is wrong for every one of them.

Five distinct segments:

| Segment | Who they sell to | What they optimise | Platforms in this segment |
|---|---|---|---|
| **1. Enterprise localization suites** | Global enterprise localization & content teams | Coverage, governance, integrations, procurement credibility | Phrase, Smartling, TransPerfect/GlobalLink, Crowdin Enterprise, XTM |
| **2. LSP operating systems** | Language service providers | Production control + business operations (quotes, vendors, margins) | XTM (+XTRF), memoQ, Across |
| **3. CAT tool vendors** | Individual translators, small teams, LSPs' linguists | Editor productivity, TM fidelity, price | Trados, Wordfast, Matecat, memoQ (desktop) |
| **4. Developer localization platforms** | Product & engineering teams | Automation, Git/API/CLI, continuous delivery | Crowdin, Lokalise, Phrase (partly), Smartling (partly) |
| **5. AI-first content platforms** | Marketing, L&D, content ops | Cost per word, speed, automation, AI supply | Smartcat, Lokalise (AI tier), XTM IQ |

**Where VeritasCAT actually sits.** Its implemented capability set spans segments 1, 2 and 3: an in-browser CAT editor
(3), workflow/SLA/LSP-shaped operations and reporting (2), and enterprise identity, API platform and governance (1).
It has **no** developer-platform surface (no Git/CLI/CMS connectors, segment 4) and **no** AI supply or marketplace
(segment 5). That is not a weakness to hide — it is the boundary that makes the positioning credible.

---

## 2. Positioning map — where the words cluster

Every homepage in the set leads with AI. Counted from the live pages:

| Platform | Homepage H1 | AI in the first screen? | Trust device in first screen |
|---|---|---|---|
| Trados | "Localization as a trusted, high-speed operation." | Implied ("AI efficiency") | Logo strip |
| Smartcat | "One AI translation platform for content in any language" | **Yes, literally** | **ISO 27001 / SOC 2 / GDPR badges** |
| XTM | "A leading AI globalization platform" | **Yes** | Scale counters + logo wall |
| Phrase | "The world's leading Language Intelligence Platform" | Implied | Logo carousel |
| memoQ | "Centralized translation management for your team" | No | "1,000+ enterprises" + logos |
| Smartling | "Translate for every market, automatically" | **Yes** | **Analyst/award badges** |
| Crowdin | "The context layer for your translations" | Implied | **G2 review count** |
| Lokalise | "Language quality. Turnaround speed. No compromise." | Implied | Scale counters + logos |
| TransPerfect | "Transforming Global Performance" | **Yes** | None (brand-led) |
| Matecat | "The CAT tool that works for you" | Implied | "Free" |
| Wordfast | "World's #1 provider of platform-independent Translation Memory technology" | No | None |
| Across | "Die Zukunft der Übersetzungstechnologie beginnt hier" | Implied | Named testimonials + "25 Jahre" |

**Strategic consequence: "AI" is the price of entry, not a differentiator.** Twelve of twelve lead with it or imply it
in the first screen — five state it explicitly in the H1 or sub-line, five more build the positioning on it, and the two
that do not (memoQ, Wordfast) are the set's legacy outliers. A new entrant
whose primary claim is "AI-powered translation" is indistinguishable by construction. The research hypothesis in the
brief — that VeritasCAT should compete on *translation production + operational control + linguistic governance +
enterprise connectivity* rather than on AI — is therefore **supported by the evidence**: it declines a fight it cannot
win and occupies four areas where the incumbents' own pages are weakest (see §5).

---

## 3. Trust-stack hierarchy — the most important commercial finding

Read across the set, trust devices rank in a clear hierarchy of *cost to obtain* and *persuasive power*:

| Rank | Device | Who uses it | Can VeritasCAT obtain it? |
|---|---|---|---|
| 1 | **Certification badges** (ISO 27001, SOC 2 Type 2) | memoQ (explicit), Smartcat (hero) | **No** — needs an audit cycle, months and money |
| 2 | **Analyst / award badges** (Forrester Wave, G2 Grid, Gartner) | Smartling, Crowdin (review count), Smartcat (G2 4.6) | **No** — requires market presence first |
| 3 | **Customer logos** | Trados, XTM, Phrase, memoQ, Lokalise, Smartling, TransPerfect | **No** — no referenceable customers (owner question A) |
| 4 | **Scale counters** (users, brands, words) | Everyone except Wordfast/Across | **No** — no telemetry |
| 5 | **Named testimonials with role + company** | Trados, XTM, Across | **No** |
| 6 | **Mechanism evidence** (what the software provably does, verifiably) | **Nobody in this set** | **Yes** |

Every one of ranks 1–5 is unavailable to VeritasCAT today. This is the central strategic constraint of the assignment:
**VeritasCAT cannot compete on the market's standard trust axis at all.** The only available axis is rank 6, and it is
currently unoccupied — which is both the risk (unproven demand) and the opportunity (no incumbent defending it).

The proof that rank 6 is real, not theoretical: Phrase's strongest trust sentence is *"Every output remains auditable
and traceable against global regulatory standards"* — a **promise** of auditability. VeritasCAT ships a delivery
attestation signed with a key the **client can check independently**, plus MQM adjudication with computed inter-rater
agreement. That is auditability as a *mechanism* rather than a claim. See `05` §5 and `11`.

---

## 4. Conversion archetypes

Two clean patterns, and the choice correlates with buyer and price point:

| Archetype | Devices | Platforms | Price signal |
|---|---|---|---|
| **Self-serve** | Free trial (14–30 days), free tier, no-credit-card signup, product-in-hero | Trados, Lokalise, Crowdin, Smartcat, Matecat | £24–1,049/mo published |
| **Sales-gated** | "Request a demo" / "Book a demo" / "Talk to sales" only | Phrase, XTM, memoQ, Smartling, TransPerfect, Across | Not published |

Two notable hybrids:
- **Smartcat's recurring live group demo** — "Wednesdays 17:00 CET, 30 min, real product, open Q&A". A conversion
  device with near-zero marginal cost that qualifies leads without a 1:1 sales call. **Directly applicable to
  VeritasCAT** (`09` §5) because it needs no trial infrastructure.
- **Trados' tri-branch trial gate** — one CTA, three self-qualifying paths (translator / agency / business), each
  leading to a segment-specific page body. The most efficient pattern in the sample for a platform with multiple
  buyers.

**VeritasCAT's constraint**: it has neither a trial instance nor a working contact channel today. So the conversion
strategy must be staged (`09` §4), and the first stage cannot pretend to be either archetype.

---

## 5. Where the incumbents' own pages are weak (evidence-based gaps)

These are **not** claims that competitors are bad. They are observable absences on their public pages, which is a
different and defensible statement.

| # | Gap | Evidence | VeritasCAT fit |
|---|---|---|---|
| G1 | **No vendor describes signed, client-verifiable delivery evidence.** Trados: "secure and auditable". Phrase: "auditable and traceable". memoQ: "compliance". XTM, Smartling, Lokalise: silent. None publishes a verification key for a delivered package. | All homepages + product pages, 2026-10-27 | **D1/D2/D3 are implemented.** Strongest opening. |
| G2 | **Quality is sold as a *score*, never as a *calibrated human process*.** Trados "Confidence routing", XTM "TQI Routing", Phrase "Quality Estimation", Lokalise "AI Scoring" — all infer quality from AI confidence. None describes adjudication or inter-rater agreement. | Trados/XTM/Phrase/Lokalise homepages | **P6 is implemented** including Cohen's κ and a `calibration` report. |
| G3 | **SSO and audit logs are Enterprise-tier upsells**, not platform features. Lokalise gates SSO + audit logs to Enterprise; Smartcat gates SSO + 2FA to "Anticipate". | Lokalise/Smartcat pricing pages | **C1/C2/I2 are platform-level.** Honest counter-position. |
| G4 | **"Human review is optional"** is the market's default posture (Crowdin states it plainly: "Human review is optional"). | Crowdin homepage | VeritasCAT can argue the opposite for regulated content — but only if it does not sound like it is dismissing AI. |
| G5 | **Nobody models working time.** No homepage or product page in the set mentions business calendars for SLA evaluation. | All pages reviewed | **O3 implemented.** Quiet, but real, and it is exactly what an LSP PM cares about. |
| G6 | **Integrations are connector walls, not protocol statements.** ~18 logos (Smartcat), 50+ (Smartling), 60+ (Lokalise). VeritasCAT has protocols (REST, webhooks, OIDC, SCIM, OpenAPI) and no named connectors. | Smartcat/Smartling/Lokalise | **Weakness for VeritasCAT.** Do not attempt to match; describe protocols honestly and accept the loss on this criterion. |

Two gaps that are **not** opportunities:
- **AI orchestration / model routing** — Phrase and XTM do this seriously with real engineering. VeritasCAT has a
  provider gateway, which is infrastructure, not orchestration. Claiming otherwise would be false.
- **Marketplace / supply** — Smartcat ("500K+ experts") and XTM have a supply side. VeritasCAT does not.

---

## 6. What this means for VeritasCAT (summary)

**Supported by evidence:**
1. The "Institutional Language Operations" hypothesis is directionally right, but **the governance claim is already
   contested at the level of words** (Phrase owns "governance", "auditable", "traceable"). VeritasCAT must win on
   **mechanism specificity**, not vocabulary. `05` §5 resolves this.
2. VeritasCAT's genuine differentiators are all **evidence-shaped, not AI-shaped**: signed delivery attestation, MQM
   calibration, platform-level identity, a real API platform, business-calendar SLA.
3. AI must be **acknowledged and subordinated** — present as "bring your provider / human judgement is governed", not
   as the headline. Silence about AI would read as obsolete; leading with it would be invisible.

**Not supported / rejected:**
4. Competing on format count (25 vs 50–100+) — **rejected**, evidence-backed loss.
5. Competing on integration count — **rejected**, no connectors to show.
6. Competing on AI quality, language count, price-per-word, or speed — **rejected**, cannot be evidenced and would be
   an invented claim.
7. Any trust claim from ranks 1–5 of §3 — **unavailable today**.

**Confidence**: high on the segment taxonomy, the AI-commodity finding, and the trust hierarchy (all directly
observed). Medium on the "G1 is unoccupied because buyers don't want it" counter-hypothesis — absence of a competitor
message is not proof of demand, and that risk is carried explicitly into `12`.
