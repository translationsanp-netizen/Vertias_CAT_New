# 06 — Customer Segmentation and Buying Journeys

**Research date:** 2026-12-03. No prices, volumes or conversion rates are asserted. Journey stages are
**recommendations for design**, not descriptions of systems that exist.

## 1. The central distinction

The brief requires that **self-service SaaS registration** be clearly distinguished from
**managed-service quotation and project contracting**. They are different not just in process but in
kind:

| | **SaaS journey** | **Managed-service journey** |
|---|---|---|
| Buyer's question | "Can this tool run my translation operations?" | "Will you deliver my project correctly and on time?" |
| Decision unit | One practitioner, sometimes a team lead | Procurement, legal, budget holder, technical reviewer |
| Decision speed | Minutes to weeks | Weeks to months |
| What is evaluated | Features, fit, price per seat | Qualifications, references, samples, price per project |
| Risk the buyer is avoiding | Wasted subscription, migration pain | Missed deadline, poor quality, no recourse |
| Instrument | Terms of service + order | Quotation + contract/SOW |
| Delivery obligation | None beyond service availability | Completed, accepted deliverables |
| Ongoing relationship | Renewal and expansion | Project completion, then repeat or not |
| Failure mode | Churn at renewal | Payment deduction, rejection, lost relationship |

**Design consequence:** one CTA cannot serve both. The website needs two primary calls to action, each
leading to a genuinely different process — not a single "contact us" that forces the sales team to
discover which business the visitor wanted.

## 2. Segment map

| Segment | Primary line of interest | Entry disposition |
|---|---|---|
| Individual translators | **A** | Self-service, price-sensitive, evaluates alone |
| LSPs | **A** (and C for specialist overflow) | Self-service trial or demo; evaluates capability and price |
| Corporate localization departments | **A** or **C** | Wants demo, security review, DPA |
| Government institutions | **B** or **C** | Wants quotation, qualifications, references; procurement process |
| NGOs / international organizations | **B** or **C** | Wants quotation, references, language coverage |
| Enterprise internal translation teams | **C** | Wants both; long cycle |

Note the pattern: **individuals and LSPs arrive for software; institutions and NGOs arrive for services.**
That is the empirical shape of the two markets, and it is why the two CTAs must both be visible above the
fold rather than one buried in a submenu.

## 3. Journey A — Software-only customer

| Stage | What happens | Website entry | What must exist |
|---|---|---|---|
| **Need** | Cannot manage TM, terminology, workflow across projects; or replacing desktop tooling | — | — |
| **Entry** | Reads `/platform`, `/features/*`, compares to current tool | Primary CTA "Use the VeritasCAT Platform" | Capability pages that are honest about limits |
| **Evaluate** | Wants to see the product working | `/pricing` → plan comparison → **demo or trial request** | Pricing structure (`09`); a demo route |
| **Qualify (self)** | Checks price, limits, language/format support | Plan table, FAQ, honest "not yet" list | Published limits per tier |
| **Select** | Chooses individual / professional / team | Plan selection | **Plan + entitlement model** — not implemented |
| **Contract** | Accepts terms, pays | Self-service checkout | **Billing/payment** — not implemented |
| **Onboard** | Creates organization, invites users, imports TM | Onboarding flow | **Self-service tenant provisioning** — not implemented |
| **Use** | Runs projects, tracks quality | In-app | Exists (the product itself) |
| **Renew/expand** | Adds seats, upgrades tier | In-app upgrade | **Entitlement change** — not implemented |

**The hard truth in this table:** stages **Select, Contract, Onboard** and **Renew** have **no system
support whatsoever**. Today this journey terminates at "request a demo". That is the correct posture
until entitlements and provisioning exist — but it means Line A is currently a **sales-led, manually
provisioned** product, not a self-service SaaS.

**Recommended interim posture:** publish capabilities and a pricing *framework*, and route to a demo
request. Do not publish "Start free trial" or "Buy now" until the machinery behind them exists. A signup
button that leads to an unmonitored inbox is worse than no button.

## 4. Journey B — Managed translation-services customer

| Stage | What happens | Website entry | What must exist |
|---|---|---|---|
| **Need** | Has documents to translate; no internal capacity or expertise | — | — |
| **Entry** | Reads `/services`, `/industries`, checks language and domain coverage | Primary CTA "Get Professional Translation Services" | Service catalogue (`04` §2), honest coverage |
| **Inquiry** | Submits scope: languages, volume, deadline, requirements | Request-a-quotation form | **A monitored intake channel** — does not exist |
| **Scope review** | TMU assesses pair, domain, volume, deadline, feasibility | (offline) | Scoping record (not implemented) |
| **Capacity check** | Can this be staffed? | (offline) | **Capacity visibility** (not implemented) |
| **Quotation** | TMU sends scope, price basis, stages, validity | (offline, document) | **Quotation instrument** (not implemented) |
| **Contract** | Customer approves; terms agreed | (offline) | Contract/SOW instrument (not implemented) |
| **Delivery** | Translation, revision, QA per agreed stages | — | Delivery discipline; partially supported in-platform |
| **Acceptance** | Customer reviews, requests corrections, accepts | — | Acceptance record (partially, in-platform only) |
| **Repeat** | Reorders, or expands to other languages | — | Relationship, not system |

**The hard truth in this table:** stages **Inquiry through Contract** — the entire commercial front end —
are manual. TMU can deliver; it cannot yet *quote, contract and track* through any system. `04` §4
documents this in detail.

**Recommended interim posture:** a quotation-request form is legitimate **only** with a named owner and a
commitment to respond. The Phase 26/27 constraint stands: no form until a monitored channel exists.

## 5. Journey C — Integrated customer

| Stage | What happens | Website entry | What must exist |
|---|---|---|---|
| **Need** | Needs both controlled operations **and** delivery capacity | — | — |
| **Entry** | Arrives via `/enterprise` or via an existing TMU service relationship | "Discuss an integrated solution" | Enterprise page, honest about bespoke scoping |
| **Discovery** | What is internal vs outsourced? Which pairs? What governance? | Conversation | Discovery process |
| **Design** | Platform configuration + service scope | Proposal | Configuration capability (partial/manual) |
| **Contract** | One master agreement, two schedules | — | Contract instrument (not implemented) |
| **Implementation** | Tenant setup, workflow configuration, onboarding | — | Manual today; no onboarding system |
| **Operations** | Customer runs platform; TMU delivers service scope | — | Both, as separate mechanisms |
| **Review** | Periodic review of quality and service | Reporting | `client_delivery` reporting exists in-platform |

**Positioning posture:** Line C should be **relationship-led, not website-led**. The site provides one
page explaining the possibility and a route to a conversation. It must not present a packaged enterprise
offering (`05` §3).

## 6. What the three journeys share — and where they must diverge

**Shared:** a need for credible, honest claims about what exists; a single institutional identity (ANP);
a route to a human.

**Must diverge at four points:**

1. **The primary CTA.** Software visitors want to see the product; service visitors want a quotation.
2. **The qualification artefact.** Software buyers evaluate features; service buyers evaluate
   qualifications, references and samples — the Phase 29.1 evidence is unambiguous about this.
3. **The pricing presentation.** Software: published structure per tier. Services: no published price;
   per-project quotation (`09`).
4. **The contracting instrument.** Terms of service versus SOW.

**A single funnel that captures both is the most likely website failure mode for this business.** It is
the specific risk `08` is designed to prevent.

## 7. Expansion paths, honestly described

| From | To | Mechanism | Currently possible? |
|---|---|---|---|
| SaaS individual → team | Seat expansion | In-app upgrade | **No** (no entitlements) |
| SaaS team → enterprise | Negotiated licence | Sales conversation | **Manually only** |
| Service project → repeat project | Relationship | Account management | **Yes, manually** |
| Service project → integrated account | Cross-sell into Line C | TMU relationship | **Yes, manually** — and this is the strongest expansion path available today |

**The single most valuable expansion motion in the current state is service → integrated**, because it
runs on a relationship that already exists and requires no self-service machinery. That should inform
where sales effort goes before the platform's commercial layer is built.
