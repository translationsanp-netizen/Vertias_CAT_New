# UPDATED VERITASCAT WEBSITE IMPLEMENTATION PLAN — Phase 38

**Deliverable 6 of 6.** Supersedes the Phase 37 roadmap where they differ. The differences are listed
in §1, because the audit changed the plan.

---

## 1. What the Phase 38 audit changed

| Phase 37 assumed | Phase 38 found | Consequence |
|---|---|---|
| 25 document formats | **24** from the running system | Every mention corrected |
| "14 reports" | **5 report families**, 5 sections each | Describe by family |
| Attestation is a permanent capability | Issued **only when a signing key is configured** | Copy must say "when signing is configured" |
| Capturing is blocked on a seeded demo org | **Demo org is built and verified** | P1 is done; captures are now the only blocker |
| Documents stay editable | **Immutability after delivery (409)** | New capability to advertise |
| Delivery is a straightforward transition | Assembly happens **on `prepared → ready`**, and approval is a hard gate | Capture sequence must respect it |
| Client portal is a normal role | **Clients are confined to handover endpoints** | Shapes the client-facing story |
| The app builds and serves | **Verified**: build clean, 39 pages prerendered, API + SPA both live | Frontend work is not exploratory |

Two capabilities emerged from the audit that were not in any previous plan, and both are
demonstrable:

1. **Immutable delivery** — an acknowledged document refuses edits with a machine-readable error
   until an audited reopen.
2. **Fail-closed signing** — a policy of `required` refuses to create an unsigned package rather than
   silently shipping one.

---

## 2. Information architecture

Routes are the Phase 37 blueprint, with one correction: **the public site must never use the app's
route names.** The authenticated application already owns `/projects`, `/quality`, `/reports`,
`/deliveries`, `/handover`, `/dashboard`, `/my-work`, `/reviews`, `/qa`, `/workflows`, `/resources`,
`/admin`, `/settings`, `/notifications`. Public pages therefore live under `/platform/*`,
`/solutions/*`, `/services/*`.

```
/                                   Home — product first
├── /platform                       Hub — architecture
│   ├── /platform/translation-production
│   ├── /platform/translation-memory
│   ├── /platform/terminology
│   ├── /platform/quality
│   ├── /platform/workflow
│   ├── /platform/delivery           ← the differentiator
│   ├── /platform/reporting
│   ├── /platform/identity
│   └── /platform/api
├── /solutions
│   ├── /solutions/translators
│   ├── /solutions/language-service-providers
│   ├── /solutions/enterprise
│   ├── /solutions/institutions
│   └── /solutions/industries
├── /services  ·  /services/process
├── /enterprise-solutions
├── /pricing         (no prices; scope only)
├── /security        (enforced controls + absence statement)
├── /about  ·  /resources  ·  /contact
```

**Every page must earn its place.** Nine capability pages is the ceiling for this phase; the
`/solutions/industries` page is the first candidate to cut if content is thin.

**Retire:** `/commercial` (absorbed into `/pricing` and `/solutions`).
**Redirect:** all six `/features/*` → `/platform/*` (301, one hop, tested).

---

## 3. Work phases

### W0 — Decisions (**owner, blocking**)

| # | Decision | Blocks |
|---|---|---|
| D1 | Confirm H1: *"Translation management, built for accountable delivery."* | All copy |
| D2 | Conversion policy: contact-only, or add a demo-request form | W6 |
| D3 | LSP position: how openly to state that TMU competes for managed work | `/solutions/lsp` |
| D4 | Translator page: may we say "invitation only" publicly? | `/solutions/translators` |
| D5 | Approval to publish captures of the demo tenant | W2 onward |

### W1 — Demo environment ✅ **COMPLETE**

Built and verified this session. 54-step seeder, idempotent, deterministic, 73 tests.
See `DEMO_DATA_SPECIFICATION.md`.

### W2 — Captures (**now the critical path**)

Execute `PRODUCT_CAPTURE_MANIFEST.md`. Tier 1 (C01–C09) first, then Tier 2 (C10–C19), then R01–R06.

**Acceptance**
- Every capture reproducible from the seeder.
- Synthetic-data qualifier present and as text, not burned into the image.
- Alt text on every image.
- No capture of an unverified capability without a visible qualifier.
- Homepage image weight ≤ 900 KB at 1440; recordings ≤ 4 MB total.

### W3 — Components

Build the five showcase components (`PRODUCT_SHOWCASE_DESIGN_SPECIFICATION.md` §3) as reusable
public-site components. `CaptureBlock` and `LimitationBlock` carry the argument; build those first.

**Acceptance:** `CaptureBlock` renders correctly at 1440/768/390; `LimitationBlock` present on 100 %
of capability pages (enforced by test).

### W4 — Platform hub + nine capability pages

Each page: hero capture → what it does → **what it does not do** → where it sits in the record →
related → CTA.

**Acceptance**
- Capability-claim test: any claim not in the register at class 1 fails the build.
- One H1, breadcrumb, limitation block per page.
- 0 px horizontal overflow at 1920/1440/768/390/375/320.
- Contrast ≥ 4.5:1 body, ≥ 3:1 large.
- `tsc --noEmit` clean; full frontend suite green; 39+ pages prerendered.
- `/features/*` → `/platform/*` verified 200 at one hop.

### W5 — Audience pages + security

`solutions/*` (5), `/security` rebuilt around enforced controls and the absence statement, and the
capability register published as `/resources/capability-register` generated from the register
document.

**Acceptance:** the translator page promises no work volume and no self-registration; the LSP page
states the TMU competition plainly; `/security` names every absence.

### W6 — Conversion (**blocked on D2**)

Specified, not started: demo-request form on the shape of Phrase's `/demo/` (role, organisation type,
size, country, UTM, `button_id`), a server endpoint, consent language, rate limiting. **No
registration, no payment, no subscription.**

---

## 4. Sequencing

```
W0 decisions ──► W2 captures ──► W3 components ──► W4 platform pages ──► W5 audience + security
   (owner)         (blocking)                        │
                                                     └──► Homepage rebuild ──► W6 conversion
```

**Homepage comes last, not first.** The homepage is a composition of components and captures that do
not exist yet. Building it first reproduces the Phase 36 problem: a well-made page that cannot show
the product.

---

## 5. Testing strategy

| Test | Enforces |
|---|---|
| Capability-claim test | No claim outside the register at class 1 |
| Format-count test | The string "24 formats" appears; "25", "70+", "100+" fail |
| Limitation-block test | Every `/platform/*` page has one |
| Route/redirect test | `/features/*` → `/platform/*`, one hop, 200 |
| Prerender test | 39+ documents, no app preload on public routes |
| Responsive audit | 0 px overflow at six widths |
| Contrast audit | computed fg/bg, all text |
| Reduced-motion audit | 0 hidden elements with motion disabled |
| Alt-text test | Every `<img>` and `<video>` has alt/aria-label |
| Weight budget | Homepage images ≤ 900 KB @ 1440 |

---

## 6. Risks

| # | Risk | Mitigation |
|---|---|---|
| R1 | Captures go stale after a UI change and misrepresent the product | `captures.json` + a regeneration check; a stale capture fails the build |
| R2 | Copy drifts ahead of capability | Register is a build input, not a document |
| R3 | The institutional story crowds out the product again | Hard limit: ≤ 1 institutional section on the homepage |
| R4 | Nine capability pages exceed the content we can honestly fill | Cut to seven; drop `/platform/api` and `/platform/identity` first |
| R5 | A demo screenshot is mistaken for a real client's data | Qualifier is mandatory and as text |
| R6 | The client portal is described as a full customer experience | It is handover-only; copy must say so |
| R7 | Attestation described as always-on | Say "when a signing key is configured" |

---

## 7. What this plan does not do

- Does not redesign colours, type, cards or animation. The identity is settled.
- Does not activate any external customer workflow.
- Does not migrate CMS, hosting or DNS.
- Does not add a blog, unless `/resources` proves it needs one.
- Does not build 27 solution pages to imitate Phrase's SEO surface.

---

## 8. Definition of done

A procurement reader, on a phone, in ten minutes, can:

1. See the product working — **from captures and recordings of it**.
2. Understand where it sits in an architecture they could integrate.
3. Read the quality method, including its limits.
4. Verify the delivery claim against a mechanism.
5. Read what the vendor does **not** have.
6. Know the next step and who to contact.

No commercial workflow needs to be live for all six to be true.
