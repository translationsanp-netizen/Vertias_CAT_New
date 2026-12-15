# VERITASCAT_PRODUCT_FIRST_WEBSITE_BLUEPRINT.md

**Deliverable 5 of 6 — Phase 37**
Proposal only. **Nothing here is approved, and nothing has been built.** Every page in this
blueprint carries its own verification gate, because the standing rule is that a page may not be
published for a capability that is not verified in `docs/market-research/04-veritascat-capability-evidence.md`.

---

## 0. The strategy in five sentences

VeritasCAT is not going to win on scale, integrations, model count or analyst recognition, and the
website must stop implying otherwise by omission. It can win on **provable delivery**: the work is
done by an accountable institution, every stage is recorded, and the client can verify the package
without trusting us. So the website leads with **the software, shown running**, and uses the
institution as the *proof of seriousness* rather than as the subject. The product gets the pixels;
the institution gets the credibility line.

**Category we can honestly claim:** not "Language Intelligence Platform". **"Evidence-grade
translation operations."** Every word is defensible from the capability register.

---

## 1. Positioning

| | |
|---|---|
| **Category** | Evidence-grade translation operations |
| **Primary line** | Every translation, accounted for. |
| **Supporting line** | VeritasCAT is the translation-management platform of the Translation Management Unit of Afghan Notary Public. Every stage is recorded, every quality judgement is traceable, and every delivery can be verified by the client. |
| **Three proof pillars** | **Recorded** — every stage transition, review decision and quality finding is kept against the project. **Adjudicated** — quality is a governed MQM method with computed reviewer agreement, not a score out of five. **Verifiable** — the delivered package is signed, and the client can check it with a published key. |
| **What we explicitly do not claim** | No certifications. No customer logos. No uptime figure. No model count. No format-count superlative. No AI leadership. |

**Why "evidence-grade" and not "premium" or "secure":** *premium* is unprovable, *secure* invites a
certification challenge we would lose, and *AI-powered* is a category we cannot lead (MT is class
B — configured, not bundled). *Evidence* is the one axis where our code is genuinely ahead and no
competitor in the Phase 36 research sells it.

---

## 2. Site architecture

Nine hub pages, seven capability pages, six audience pages, three service pages, and the trust and
company spine. Compare: Phrase has ~300 pages, but only **six hub types** — and the hub types are
what transfer.

```
/                                    Homepage — product first
│
├── /platform                        HUB — the architecture story
│   ├── /platform/translation-production     ← CAT editor
│   ├── /platform/translation-memory
│   ├── /platform/terminology
│   ├── /platform/quality                    ← QA gate + MQM
│   ├── /platform/workflow                   ← templates, instances, SLA
│   ├── /platform/delivery                   ← attestation, reports, handover
│   ├── /platform/reporting                  ← 5 families / 14 reports
│   ├── /platform/identity                   ← roles, MFA, SSO, SCIM
│   └── /platform/api                        ← API platform, webhooks, contract
│
├── /solutions                       HUB — three buyer axes, not five
│   ├── /solutions/translators               ← individuals (real: 2,000+ network)
│   ├── /solutions/language-service-providers
│   ├── /solutions/enterprise
│   ├── /solutions/institutions              ← government, notarial, regulated
│   └── /solutions/industries                ← legal, engineering, public sector, medical
│
├── /services                        HUB — TMU managed translation
│   ├── /services/process                    ← the eight-stage journey
│   └── /services/inquiry                    ← preparation checklist (no form)
│
├── /enterprise-solutions            Integrated: platform + TMU together
│
├── /pricing                         Access and scope — no published prices
├── /security                        What the software enforces + what we do not claim
├── /about                           ANP → TMU → VeritasCAT
├── /resources                       Documentation, guides, capability register
└── /contact
```

**Structural changes from today's site**

| Change | Reason |
|---|---|
| Feature pages move **out** of the nav group named "Resources" and **into** `Platform` | Today, six product pages are filed as content marketing. This is the single most damaging IA error on the site. |
| `Resources` nav group no longer holds product pages | It holds documentation and the capability register, like Phrase's. |
| Add `/platform/reporting`, `/platform/identity`, `/platform/api`, `/platform/delivery` | Four capabilities exist in code, are tested, and are advertised nowhere. |
| Add `/solutions/translators` | Phrase treats translators as a first-class audience. We have 2,000+ network linguists and no page for them. |
| Add `/solutions/institutions` | Our actual differentiator, and Phrase has no equivalent. |
| Rename `/commercial` → absorb into `/pricing` and `/solutions` | `/commercial` is an internal-sounding word buyers do not search for. |
| Keep `/features/*` as **redirects** to `/platform/*` | Existing inbound links and 39 prerendered routes must not break. |

---

## 3. Page specification

Every page states: purpose, audience, key message, structure, required visuals, CTA, and **the
verification gate** — the capabilities that must be class A in the capability register before the
page can be published.

### 3.1 Homepage

| | |
|---|---|
| **Purpose** | In 5 seconds: what this is, who it is for, why it is credible. Then route. |
| **Audience** | LSP owner, institutional translation manager, enterprise localisation lead. Secondary: individual translator. |
| **Key message** | "Every translation, accounted for. Software and a professional network, delivered under one institutional record." |
| **Structure** | 1 **Hero** — product-centric headline + one real workspace capture, one primary CTA (*See the platform*), one secondary (*Talk to TMU*). 2 **Proof strip** — three evidence claims that are mechanisms, not numbers (recorded / adjudicated / verifiable). 3 **Platform** — the architecture model, one diagram. 4 **Three ways to work** — software, managed services, integrated (existing `OfferingsEditorial`, retained). 5 **Capability rail** — 4 screenshots: editor, quality, workflow, delivery. 6 **Institutional foundation** — ANP → TMU → VeritasCAT, compressed to one band. 7 **Audience routing** — translator / LSP / institution. 8 **Closing** — honest CTA. |
| **Required visuals** | 1 hero workspace capture (real), 3–4 capability captures, 1 architecture diagram, 1 institutional photograph or plate. |
| **CTA** | *See the platform* (primary) · *Talk to TMU* (secondary) |
| **Verification gate** | All captured screens must reflect shipped functionality. No metric may appear that is not in the capability register. |

### 3.2 `/platform` — the hub

| | |
|---|---|
| **Purpose** | Answer "what am I buying?" in one scroll, and give every capability page a parent. |
| **Audience** | Evaluators and technical buyers. |
| **Key message** | "Four layers, one record: production, memory, quality, delivery." |
| **Structure** | 1 Hero + one-line architecture statement. 2 **The architecture diagram** (full width, the page's centrepiece). 3 Four layer sections, each with 2–3 capability cards linking down. 4 **What is inside each layer** — the capability table, using the register's own class letters. 5 **Identity and API** band — the enterprise story. 6 FAQ — 6 real procurement objections, each ending in a link. 7 CTA. |
| **Required visuals** | The architecture diagram (the single most valuable artefact to build), 4 layer captures. |
| **CTA** | *See it in a scoped walkthrough* |
| **Verification gate** | The diagram must not imply a layer we do not have. No AI-orchestration layer as a peer of production — MT is class B and must be shown *inside* production, labelled "bring your own provider". |

### 3.3 Capability pages (the seven that matter)

Template, derived from Phrase's `/platform/tms/cat-editor/` but adapted:

1. Breadcrumb `Platform | <capability>`
2. H1 + one-sentence claim + one-sentence limit
3. **The primary capture** — full-width, real, captioned
4. **What it does** — 3 blocks, each a capture + 2 sentences
5. **What it does not do** — a short, explicit limitations block. *This block is VeritasCAT's
   signature and appears on every capability page.*
6. **Where it sits in the record** — a mini diagram showing this capability's inputs/outputs
7. Related capabilities (2–3 links)
8. CTA

| Page | Key message | Primary capture | Verification gate |
|---|---|---|---|
| **Translation production** | "A segment grid built for professional review, not just editing." | CAT editor with segment grid, TM matches, term panel | P1 (A). Must not imply desktop/offline parity. |
| **Translation memory** | "Leverage is measured before the work is assigned, not reconstructed afterwards." | TM leverage panel + match list | P3 (A). No percentage-savings claim. |
| **Terminology** | "Approved terms surface against the segment, with the decision attached." | Termbase concept view + in-segment term hit | P4 (A). No glossary-size claim. |
| **Quality** | "Two records, not one score: a deterministic QA gate, and a governed MQM judgement." | QA findings list + MQM evaluation + agreement statistic | P5, P6 (A). Never "certified"; κ is computed and reported, no threshold claimed. |
| **Workflow** | "Every stage transition is recorded." | Workflow instance timeline with assignments and SLA | O1 (A), O2 scoped, O3 (A). SLA is work-item, never uptime. |
| **Delivery** | "The client can verify the package without trusting us." | Attestation view + public-key verification description | D1–D3 (A, scoped). No legal non-repudiation claim. |
| **Reporting** | "Fourteen reports, reproducible from the record." | Report catalogue + one report | R1–R3 (A). Every on-screen number labelled synthetic. |

**Second tier** (build when the first seven exist): `/platform/identity` (I1–I5, C1–C3),
`/platform/api` (C3–C5), `/platform/document-processing` (P2, X1).

### 3.4 Audience pages

| Page | Audience | Key message | Gate |
|---|---|---|---|
| `/solutions/translators` | Individual linguists, TMU network | "Work where your decisions are recorded and your quality is measured fairly." | Must not promise work volume or payment. This is the most legally sensitive page on the site. |
| `/solutions/language-service-providers` | LSP owners | "Run institutional-grade delivery without building it." **Must state plainly that TMU also bids for managed work**, and what that does and does not change. | No "we will not compete with you". |
| `/solutions/enterprise` | Corporate localisation teams | "One record across vendors, languages and departments." | C1/C2 are class B — "available on configuration", never "works with <IdP>". |
| `/solutions/institutions` | Government, notarial, regulated | "Accountable language work, with the record to show for it." | No certification claim. ANP standing described factually. |
| `/solutions/industries` | Legal, engineering, public, medical | Four sectors, one page, anchored in real content types (25 formats). | No sector-specific accuracy claim. |

### 3.5 Services and commercial

| Page | Gate |
|---|---|
| `/services` — TMU managed translation | Existing. Keep the "online inquiry not available" disclosure. |
| `/services/process` — eight-stage journey | Existing. Must state stages are illustrative, not contractual. |
| `/enterprise-solutions` — combined | Existing. Must not imply a packaged commercial offer is buyable today. |
| `/pricing` — access and scope | **No numbers, no tiers with prices, no form.** Structure only: how scope is assessed, what a subscription covers, what is discussed in a scoping conversation. |
| `/security` — rebuilt | What the software enforces (six roles, row-level tenancy, TOTP, revocable sessions, SSO/SCIM config-gated, scoped API keys, signed webhooks, attestation) + **a named absence statement**. Not a certification page. |
| `/resources` | Documentation entry, the **capability register published as a page**, and the design/engineering notes. |

---

## 4. Product showcase strategy

**The governing rule: real software, or nothing.** No decorative illustration may occupy a position
where a reader expects to see the product.

### 4.1 Asset types, by purpose

| Purpose | Asset | Why |
|---|---|---|
| Prove a capability exists | **Static capture**, 2× DPR, annotated caption | Cheapest, most honest, most durable |
| Prove a capability works | **Screen recording**, 10–20 s, muted, looping, pauseable | Kills the "is this a mockup?" doubt that static captures cannot |
| Let a sceptic try | **Interactive tour** (guided, read-only, seeded demo org) | Highest cost, highest conversion value. Phase 3 at the earliest. |
| Explain a system | **Workflow visualisation** (SVG diagram) | Cheap, scales, accessible, no capture staleness |
| Explain a judgement | **Annotated close-up** (crop + callout) | For MQM scoring, agreement statistics, attestation verification |

### 4.2 Capture manifest — the exact screens required

These are the screens that must be captured from the running application. Each row names the
route, what to show, and what the caption must say.

| # | Screen | Route | Must show | Caption must state |
|---|---|---|---|---|
| C1 | **Workspace overview** | `/dashboard` | Project list, status, SLA indicators | Synthetic data |
| C2 | **Project detail** | `/projects/:id` | Documents, languages, progress, assigned roles | Synthetic data |
| C3 | **CAT editor** | `/projects/:id/documents/:id/editor` | Segment grid, TM matches, term hits, QA indicators | Synthetic data |
| C4 | **Editor — review mode** | same, reviewer role | Revision marks, comments, decision controls | Synthetic data |
| C5 | **TM leverage** | project TM panel | Match types, leverage figure, pre-translation | Synthetic data |
| C6 | **Termbase** | `/resources/termbases` | Concept view, languages, approval state | Synthetic data |
| C7 | **QA findings** | QA panel | Rule findings, severities, blocking state | Synthetic data |
| C8 | **MQM evaluation** | `/quality` | Framework, weighted scoring, adjudication | Synthetic data; no quality benchmark |
| C9 | **Workflow instance** | `/workflows/instances/:id` | Stage timeline, transitions, assignments | Synthetic data |
| C10 | **SLA / calendar** | `/workflows/escalations` | Business-calendar-driven due state | Work-item SLA, not uptime |
| C11 | **Delivery handover** | `/handover` | Package contents, roles, attestation | Synthetic package |
| C12 | **Attestation verification** | attestation view | Signature state + public key reference | Verifiable with published key |
| C13 | **Reports** | `/reports` | Catalogue + one report | Synthetic numbers |
| C14 | **Identity & access** | `/admin/identity` | Roles, MFA policy, SSO state | Configuration-gated |
| C15 | **API platform** | `/admin/api-platform` | Credentials, scopes, webhook health | No rate-limit figures |

**Capture requirements:** seeded demo organisation, deterministic seed data, no real client names,
no personal data, fixed viewport (1440×900 for landscape, 1280 for close-ups), 2× DPR, light theme
primary (dark can follow), locale `en`, and **every capture must be accompanied by its seed script
so it can be regenerated.**

### 4.3 Recordings — priority order

1. **Editor** — a translation being made with a TM match applied and a term honoured. (Highest value:
   this is the product.)
2. **Quality** — a QA finding being resolved, then an MQM score being adjudicated.
3. **Delivery** — a package being signed and the client-side verification succeeding.
4. **Workflow** — a project moving through stages.

Two of these four (quality adjudication, client-verifiable delivery) have **no Phrase equivalent on
the public site** and are our strongest differentiator. Record them first.

---

## 5. Customer journeys

VeritasCAT's ladder differs from Phrase's because we cannot accept a self-serve signup.

### 5.1 The ladder (proposed; **not implemented**)

```
DISCOVER → UNDERSTAND → TRUST → EVALUATE → CONVERSATION → ACCOUNT → FIRST PROJECT → FIRST DELIVERY
   SEO      platform     security   captures    contact        invitation   onboarding      record
            hub          register   + tour      (no form      (admin)                      + attest
                                                yet) ← BLOCKED
```

**Currently blocked at CONVERSATION**, by owner instruction: no form, no registration, no payment.
Everything to the left of that step can be built now. Everything to the right requires approval.

### 5.2 Per-audience journeys

| Audience | Entry | Understand | Trust | Evaluate | Convert |
|---|---|---|---|---|---|
| **Individual translator** | `/solutions/translators` via search | Editor + quality pages | Institutional backing; "your quality is measured with a published method" | Recordings | **No self-signup.** Invitation from an LSP or TMU only. The page must say so. |
| **Freelance professional** | same | same | same | same | Same — invitation only. |
| **LSP** | `/solutions/language-service-providers` | Platform hub + delivery/attestation | Attestation is the differentiator | Walkthrough request | Contact → scoping conversation → org provisioning |
| **Translation agency** | same as LSP | same | same | same | same |
| **Corporate localisation** | `/solutions/enterprise` | Identity, API, reporting | What we enforce + what we do not claim | Walkthrough | Contact → security review pack (we have no certs — say so early) |
| **Government / institutional** | `/solutions/institutions` | Delivery, attestation, reporting | ANP provenance | Walkthrough + attestation demo | Contact → procurement → pilot |
| **Managed-services buyer** | `/services` | Process page | TMU accountability | Scoping conversation | Contact → **inquiry not yet available**; page must say so |

### 5.3 The one journey that must not exist

**No path may imply a translator can create an account today.** `/solutions/translators` must state
that access is by invitation. Anything else produces support tickets from people who cannot be
served, and a promise the product does not keep.

---

## 6. Content system

**Reusable components** (reusing what Phase 36.5 already built where possible):

1. **Capture block** — image + caption + "what you are looking at" line + link
2. **Limitation block** — "What this does not do" (VeritasCAT signature)
3. **Evidence claim** — mechanism + how it can be checked (never a bare number)
4. **Architecture diagram** — the layer model, one SVG
5. **Capability table** — from the register, including class letters
6. **Sector card** — for industries, anchored to content types
7. **Route card** — software / services / integrated

**Retained from the current site** (do not discard): the `hp2-*` editorial type system, the warm
paper/navy palette, the `.vc-synthetic-note` contract, the tablist keyboard behaviour, the reduced-
motion discipline, the closing statement's honesty paragraph.

**Retired:** the six abstract artwork plates as *product* illustration. They stay for institutional
and editorial moments only.

---

## 7. What must be built before the website can be rebuilt

In strict dependency order. This is the part that makes the blueprint realistic.

| # | Dependency | Why the website cannot proceed without it | Owner |
|---|---|---|---|
| 1 | **Seeded demo organisation + deterministic data** | Every capture depends on it | Engineering |
| 2 | **15 captures (C1–C15)** | The entire showcase strategy | Engineering + design |
| 3 | **Architecture diagram** | The `/platform` hub is built around it | Product + design |
| 4 | **4 recordings** | The "is it real?" objection | Engineering |
| 5 | **Capability register published as a page** | Our trust substitute; also the copy gate | Product |
| 6 | **Owner decision: category and headline** | Every page inherits it | Owner |
| 7 | **Owner decision: conversion policy** | Blocks everything right of EVALUATE | Owner |
| 8 | **Approved language-access position** | `/solutions/lsp` cannot be written without it | Owner + legal |

---

## 8. Explicit non-goals

- Do not build 27 solution pages to imitate Phrase's search strategy without a search programme.
- Do not publish competitor comparisons.
- Do not activate registration, payment, trial or inquiry forms.
- Do not adopt Phrase's visual identity. The institutional editorial direction is a better fit and
  is already built.
- Do not add cinematic motion. Add captures and recordings instead.
- Do not claim any capability that is class B, C, D or E in the register.
