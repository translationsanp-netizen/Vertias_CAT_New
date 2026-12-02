# 09 — Commercial conversion strategy

The brief sets a hard constraint: **no fake trial, no non-functional form, no invented logos or testimonials, no
unsupported commercial promises.** This document therefore begins with what is *not yet possible* and builds outward
from there.

---

## 1. The current conversion reality

| Requirement for a standard B2B funnel | Status at VeritasCAT |
|---|---|
| A page that converts | Yes (Phase 26 site exists) |
| A working, monitored contact channel | **No** — `/contact` has no form by design; no approved mailbox or CRM |
| A demo environment | **No** |
| A trial instance | **No** |
| Pricing or packaging | **No** (owner decision) |
| A CRM / lead routing | **Unknown** (owner input) |
| Ability to follow up within 24h | **Unknown** |
| Customer references | **None** |
| Legal pages (privacy/terms) | **Placeholders, unpublished** |

**Consequence**: VeritasCAT cannot operate any of the two market-standard funnels today (`01` §4). Any page that
implies otherwise — a "Book a demo" button wired to nothing, a form that discards submissions, a "Start free trial"
that 404s — would be worse than a site with no CTA at all: it converts a marketing problem into a credibility problem,
which for an *evidence-led* brand is fatal.

**Therefore conversion is staged, and the stage is gated on operational readiness, not on design.**

---

## 2. The conversion model recommended

**A single, honest, low-volume primary action; everything else is a research action.**

| Action | Stage | Why |
|---|---|---|
| **Request a walkthrough** (structured written request) | **Stage 2** — needs a monitored channel | One action, high intent, no promise of instant availability |
| **Read the capability register** (`/evidence`) | **Stage 1 — available immediately** | Converts an anonymous visitor into a *qualified* one by self-education; measurable via scroll and outbound clicks |
| **Read the verification procedure** | **Stage 1** | The highest-intent content on the site; someone reading a key-verification procedure is evaluating, not browsing |
| **Email us** (mailto to a monitored address) | **Stage 2** — needs the address | Lowest-friction real action that requires no form infrastructure |
| **Join a monthly live walkthrough** | **Stage 2–3** | The Smartcat pattern: near-zero marginal cost, qualifies without a 1:1 call *(recommended, see §5)* |
| **Book a demo / trial** | **Stage 3+** — needs an environment | Must not appear until an environment exists |
| **Contact sales / talk to pricing** | **Stage 3** — needs a price | Cannot sell a price that does not exist |

---

## 3. Stage gates (what must be true before each is switched on)

| Stage | Gate | Owner accountable |
|---|---|---|
| **S1 — Evidence-led, no capture** | None. Ship now. | Marketing/owner |
| **S2 — Request a walkthrough** | (a) a monitored inbox with a named owner; (b) a documented response commitment (e.g. 2 working days) that will actually be met; (c) a written intake template covering organisation, segment, volume, and the evidence requirement that brought them | Owner |
| **S3 — Live group walkthrough** | (a) a demo environment with synthetic data; (b) a repeatable 30-minute script; (c) a scheduled calendar invite mechanism | Owner + product |
| **S4 — Trial** | (a) multi-tenant onboarding that cannot leak between tenants; (b) MT provider cost control; (c) abuse protection; (d) support capacity | Engineering + owner |
| **S5 — Published pricing** | Commercial model decided; packaging validated against at least 5 real conversations | Owner |

**A stage may not be skipped.** In particular S2 cannot be faked to reach S3: a live walkthrough advertised without an
environment is a promise that breaks on the first booking.

---

## 4. Journeys by stakeholder

Each journey is specified as: entry point → what they need → what must exist → conversion event.

### 4.1 LSP owner / executive (primary)

- **Entry** Organic search ("translation management for LSPs"), or a link from an industry conversation.
- **What they need** To know whether this helps them *win and keep* clients, and whether their linguists will accept
  the editor.
- **Path** `/home` → `/solutions/lsp` → `/platform/linguistic-quality` → `/platform/verifiable-delivery` →
  `/evidence` → walkthrough request.
- **Must exist** The LSP problem framing; the client-facing deliverable story; the honest format story.
- **Conversion event** Walkthrough request, **or** (S1) verification-procedure completion + evidence-page depth.

### 4.2 Enterprise / institutional localization manager (primary)

- **Entry** Search ("translation quality evidence", "translation audit trail"), or procurement-driven referral.
- **What they need** Defensibility: can they answer an auditor?
- **Path** `/home` → `/solutions/institutional` → `/platform/verifiable-delivery` → `/security` → `/evidence`.
- **Must exist** Honest compliance posture (no certification claimed); the limits section; the MQM method.
- **Conversion event** Walkthrough request. **Highest-value, longest cycle.**

### 4.3 Project manager (secondary, but a blocker)

- **Entry** Usually internal: the manager is handed the site by the buyer.
- **What they need** Operational realism — will it survive 40 live projects?
- **Path** `/platform/operational-control` → `/platform/reporting` → `/platform/translation-production`.
- **Must exist** Workflow templates, SLA/calendar behaviour, role model, reporting families.
- **Conversion event** None directly — but a PM veto kills the deal. This journey is about *preventing* loss.

### 4.4 Professional translator (future)

- **Entry** Search ("browser CAT tool", "SDLXLIFF editor").
- **What they need** Speed, format fidelity, keyboard ergonomics, price/zero price.
- **Path** `/platform/translation-production` only.
- **Must exist** A trial or a free tier to be worth targeting (`01` §2). **Currently out of scope** — do not build a
  translator funnel without a product to put behind it.

### 4.5 Technical decision-maker (blocker)

- **Entry** Referral from the buyer or the PM.
- **What they need** To break it. API shape, auth, tenancy, webhook semantics, error handling.
- **Path** `/platform/api` → `/security` → `/evidence` → `/platform/verifiable-delivery`.
- **Must exist** A documented contract, honest limits (no SDKs/connectors), and — ideally — a verification they can run
  themselves.
- **Conversion event** Evidence-page depth; verification-procedure completion. This is the person the `/evidence` page
  exists for.

### 4.6 Procurement / security stakeholder (blocker)

- **Entry** Sent a link, often with a questionnaire already open.
- **What they need** Answers they can copy into a form: authentication, authorisation, isolation, audit, encryption,
  incident handling, data location, certifications.
- **Path** `/security` → `/evidence`.
- **Must exist** A **security questionnaire pack** (self-attested, explicitly not certified) — the T3 device in `05`
  §10. Without it, procurement stalls and the deal dies quietly.
- **Conversion event** Questionnaire completion (tracked manually, not on the website).

---

## 5. The recommended near-term motion: a monthly live walkthrough

Once S3 is reachable, adopt Smartcat's pattern with VeritasCAT's content:

> *"Live walkthrough — last Thursday of each month, 30 minutes, real product, open questions. We will show an MQM
> adjudication and verify a delivery attestation live."*

**Why it fits**: near-zero marginal cost; qualifies leads without a 1:1 sales call; demonstrates the differentiator in
a way slides cannot; and it directly rewards the positioning — a live verification is far more persuasive than a logo
wall. It also creates a public calendar event, which is a legitimate, low-commitment conversion asset.

**Precondition**: an environment with synthetic data. Without it, do not schedule it.

---

## 6. Packaging and pricing implications *(advisory — owner decision)*

No price is recommended here; the owner must decide. But the research constrains the decision:

| Constraint | Evidence |
|---|---|
| The market anchors are **£24–46/mo per seat** (Trados) and **$149–1,049/mo per team** (Lokalise) | `raw/observation-log.md` §K |
| **SSO/audit being Enterprise-only is the norm** — VeritasCAT including them is a *packaging* differentiator worth stating | `03` §5 |
| **Word/character metering is the dominant AI-era model** | Trados, Smartcat, Lokalise |
| VeritasCAT has **no metered AI cost of its own** (it proxies a customer-configured provider) | `04` X2 |
| Smartcat prices "AI coworkers" and sells **SLA per tier** | `raw` §K |
| Matecat is **free** and credible | `02` Matecat |

**Derived recommendations (not decisions):**

1. **Do not meter words.** VeritasCAT does not pay per word — the customer's MT provider does. Metering would import a
   cost structure VeritasCAT does not have and invite a comparison it cannot win.
2. **Price the platform, not the seat.** The value is governance and evidence, which is organisational, not
   per-person. A governance platform priced per seat undercharges for the client-facing value and punishes the LSP for
   having a large vendor network — which is exactly the behaviour the product encourages.
3. **Consider tiering by *evidence scope*, not by feature withholding.** E.g. client-facing attestations and
   client-safe reports as the differentiator between tiers — rather than gating SSO, which every competitor gates and
   which VeritasCAT's positioning says is included.
4. **Keep pricing off the website until it is real.** `03` §1 shows opacity is market-normal at the enterprise end.

**Confidence**: medium. This is normative commercial advice derived from market observation, not from VeritasCAT's
costs or capacity, neither of which is available to this research.

---

## 7. Acquisition channels, ranked by fit

| # | Channel | Fit | Effort | Note |
|---|---|---|---|---|
| 1 | **Direct/network outreach to LSPs** | **Highest** — the positioning is a conversation, not a billboard | High | The first 10 conversations also validate risk R1 in `05` §12 |
| 2 | **Evidence-led content** (MQM method, attestation verification, SLA calendars) | High — matches the differentiator exactly and is genuinely scarce | Medium | See `10` |
| 3 | **Industry communities** (LSP/translator forums, association events) | Medium-high | Medium | Where the buyer actually talks |
| 4 | **Search** (long-tail, intent-specific terms) | Medium — low volume, high intent | Medium | Qualitative only; no keyword data was available |
| 5 | **Partnership/referral with MT providers** | Unknown | High | Would create the "partnership" claim the site must not make until it is signed |
| 6 | **Paid acquisition** | **Low** | — | Cannot outbid Smartcat/Lokalise, and the ACV does not support it pre-pricing |
| 7 | **Education licences** | Low now | Low | Only viable with a free tier (`02` Wordfast) |

**The uncomfortable conclusion**: for the first year, this product will be sold in conversations, not converted from
search. The website's job is therefore **to make the conversation easier** — to be the thing a buyer is sent *after*
the introduction, and the thing that convinces the PM, the technical lead and procurement without the founder on the
call. That reframes the success metric from "conversion rate" to **"does this survive being read by three different
people without a salesperson present?"**

---

## 8. Measurement without a CRM

Since no analytics or CRM is confirmed, specify the minimum:

| Metric | How | Why |
|---|---|---|
| Evidence-page reach | Prerendered pages + server logs (no cookies needed) | The strongest proxy for qualified interest |
| Walkthrough requests | Counted in the monitored inbox | The only real conversion |
| Segment split (LSP vs institutional) | Which solution page precedes the request | Tells the owner which segment actually exists |
| Blocker-page reach (api/security) | Logs | A request that touched `/security` is further along |
| Search impressions | Search Console once indexing is enabled (`12` decision) | Directional only |

**Do not** install third-party analytics that would require a cookie banner before a privacy notice exists — the site
currently has no privacy notice published, and adding trackers would create a legal exposure that the trust strategy
cannot afford.

---

## 9. What is explicitly rejected

| Rejected | Why |
|---|---|
| A contact form with no backend | Fabrication; worst possible failure for this brand |
| "Book a demo" linking to a calendar that no one monitors | Same |
| A free-trial CTA without an instance | The brief forbids it; it would also generate support load with no capacity |
| Chatbot / "talk to sales now" widget | Implies staffing VeritasCAT does not have |
| Exit-intent modals, lead magnets gated behind email | Extractive; wrong tone for the audience |
| "Trusted by" strip of greyed-out logos | Would be a fabrication |
| Comparison pages naming competitors as inferior | Legally risky and unsupportable |
| Gating the capability register behind an email | Destroys the one trust asset the brand has |

**Confidence**: high on the staging logic (it follows directly from what exists). Medium on channel ranking — it is
reasoned from market structure, not from VeritasCAT's network, which this research cannot see.
