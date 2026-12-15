# VERITASCAT_REDESIGN_IMPLEMENTATION_ROADMAP.md

**Deliverable 6 of 6 — Phase 37**
Nothing here is started. This roadmap exists so the owner can approve, reorder or reject phases
before any code is written. Every phase has an explicit **gate**, and a phase cannot begin until the
gate above it is met.

---

## 0. The dependency chain, in one picture

```
P0  Decisions (owner)                      ← blocks everything
 │
P1  Demo environment + seed data           ← blocks every capture
 │
P2  Capture 15 screens + 4 recordings      ← blocks every product page
 │
 ├─ P3  Architecture diagram + category copy ← blocks /platform hub
 │
 ├─ P4  Rebuild /platform + 7 capability pages
 │
 ├─ P5  Audience pages (translator, LSP, institution)
 │
 ├─ P6  Homepage rebuild (product-first)
 │
 ├─ P7  /security + capability register page
 │
 └─ P8  Conversion instrumentation           ← blocked on commercial approval
```

**P0 and P1 are the critical path.** No amount of design work substitutes for them: without seeded
demo data there are no screenshots, and without screenshots the entire blueprint is a redesign of
typography.

---

## P0 — Owner decisions (no engineering)

**Why first:** every downstream document inherits these answers, and rewriting after the fact is
the most expensive possible mistake.

| # | Decision | Options | Blocks |
|---|---|---|---|
| D1 | **Category and headline** | A) "Evidence-grade translation operations — every translation, accounted for." B) Keep the current institutional line as primary. C) Something else | All copy |
| D2 | **Conversion policy** | A) Contact-only (current). B) Contact + demo-request form. C) + trial later | P8 entirely; the journeys in Deliverable 5 §5 |
| D3 | **LSP position** | How openly do we state that TMU competes for managed work? | `/solutions/language-service-providers` |
| D4 | **Translator promise** | May we state "invitation only" publicly? May we describe the professional network (2,000+, never as users)? | `/solutions/translators` |
| D5 | **Capture consent** | Approval to seed and screenshot the real application, including admin screens | P1, P2 |
| D6 | **Institution in pixels** | Photography of ANP/TMU people, or keep artwork only? | Homepage §6 band, `/about` |

**Gate:** six written answers. Until then, nothing downstream starts.

---

## P1 — Demo environment and deterministic seed

**Why:** a capture is only publishable if it contains no real client data and can be regenerated
after a UI change. Without a seed script, every screenshot decays silently.

**Work**
1. A seed script that creates: 1 organisation, 4 users (pm / translator / reviewer / client),
   1 project, 3 documents, 1 termbase, 1 TM with history, 1 MQM framework with an evaluation and
   adjudication, 1 workflow instance mid-flight, 1 delivered package with an attestation.
2. Fixed, obviously-synthetic content (the existing `manual_pump_v4` fixtures are a good base).
3. A documented capture procedure: viewport, DPR, theme, locale, scroll position, browser.
4. A `captures.json` manifest mapping each capture ID → route → seed state → file.

**Acceptance criteria**
- `npm run seed:demo` produces the identical dataset twice (idempotent, hash-stable).
- No real names, emails, client names or personal data appear anywhere in the seed.
- Every screen in the capture manifest (Deliverable 5 §4.2, C1–C15) is reachable from the seed.
- Captures regenerate after a UI change with no manual editing.

**Gate:** seeded environment reproducible by anyone who clones the repo.

---

## P2 — Captures and recordings

**Work**
1. Capture C1–C15 at 2× DPR, light theme, 1440×900 (close-ups at 1280 wide).
2. Record R1–R4 (editor, quality, delivery, workflow), 10–20 s, muted, no autoplay without a
   control, `prefers-reduced-motion` respected, poster frame for each.
3. Write a caption for each — one sentence, naming what the reader is looking at, ending with the
   synthetic-data qualifier.
4. Optimise: AVIF/WebP with JPEG fallback, responsive sizes (480/960/1440/1920), lazy by default,
   eager only for the hero.

**Acceptance criteria**
- Every image has descriptive alt text and a visible synthetic-data qualifier where applicable.
- Total added weight for the homepage ≤ 900 KB on first load at 1440.
- Recordings have a visible pause control, do not autoplay under reduced motion, and carry no audio.
- No capture shows a capability that is class B/C/D/E without a visible qualifier.
- A reviewer can point at each capture and say which capability register row it proves.

**Gate:** a capture set that would survive a procurement review.

---

## P3 — Architecture diagram and category copy

**Work**
1. Draw the VeritasCAT architecture as one SVG: **Production · Memory & terminology · Quality &
   evidence · Delivery & identity**, with MT shown *inside* production as "bring your own provider".
2. Write the category line, the three proof pillars, and the "what we do not claim" statement.
3. Have the diagram reviewed by whoever can veto a technical claim.

**Acceptance criteria**
- Every element of the diagram maps to a capability register row.
- MT is not presented as a peer layer (it is class B).
- The diagram is legible at 390 px (either responsive or a mobile-specific variant).
- Screen-reader users get an equivalent text description.

**Gate:** engineering sign-off that the diagram is true.

---

## P4 — Platform hub and seven capability pages

**Work**
1. `/platform` rebuilt on the hub template.
2. Seven capability pages on the template in Deliverable 5 §3.3, each with the **limitation block**.
3. `/features/*` → 301 redirects to the new `/platform/*` paths; all 39 prerendered routes preserved.
4. Nav group renamed from "Resources" to "Platform"; product pages removed from the Resources menu.
5. Tests updated for the new route inventory.

**Acceptance criteria**
- Every capability claim traces to a class-A register row, checked by an automated test that reads
  the register and fails on an unlisted claim.
- Every page has exactly one H1, a breadcrumb, and a limitation block.
- Zero horizontal overflow at 1920/1440/768/390/375/320.
- Contrast ≥ 4.5:1 for all body text, ≥ 3:1 for large text.
- `tsc --noEmit` clean; full suite green; production build clean; 39+ pages prerendered.
- Redirects verified: every old `/features/*` URL resolves 200 at its new path in one hop.

**Gate:** the platform section is publishable without a single unverified claim.

---

## P5 — Audience pages

**Work:** `/solutions/translators`, `/solutions/language-service-providers`,
`/solutions/enterprise`, `/solutions/institutions`, `/solutions/industries`.

**Dependencies:** D3 (LSP position), D4 (translator promise).

**Acceptance criteria**
- `/solutions/translators` contains no promise of work volume, payment or self-registration.
- `/solutions/lsp` states plainly that TMU also bids for managed work.
- `/solutions/institutions` makes no certification claim.
- No page implies a named IdP works out of the box (C1/C2 are class B).

**Gate:** legal/owner review of the translator and LSP pages specifically.

---

## P6 — Homepage rebuild

**Work:** the eight-section structure in Deliverable 5 §3.1, retaining the `hp2-*` editorial system,
the palette and the accessibility behaviour already verified in Phase 36.5.

**Acceptance criteria**
- One real product capture above the fold.
- Three evidence claims, each a mechanism with a way to check it — no bare metrics.
- Reduced-motion parity: all content visible with animation disabled.
- Mobile: 0 px overflow at all six widths; no capture larger than the viewport without a zoom affordance.
- LCP under 2.5 s on a simulated 4G connection (the hero capture is the LCP candidate).
- Before/after screenshots at 1440 and 390.

**Gate:** owner review of the new homepage in a preview, before merge.

---

## P7 — Security page and published capability register

**Work**
1. `/security` rebuilt around what the software enforces, with a **named absence statement**.
2. The capability register published as `/resources/capability-register`, rendered from
   `docs/market-research/04-veritascat-capability-evidence.md` so it cannot drift.

**Acceptance criteria**
- Every enforced control names its implementation and its test evidence.
- The absence statement is present and unmissable: no certification, no SOC 2, no ISO 27001, no
  data-residency guarantee.
- The register page and the repository document are generated from one source.

**Gate:** the page must survive a hostile procurement reader.

---

## P8 — Conversion instrumentation (**blocked on D2**)

**Not to be started without explicit approval.** Specified so the decision is informed.

**Work if approved**
1. A demo-request form capturing role, organisation type, size, country, and interest — with UTM
   fields, on the shape of Phrase's `/demo/`.
2. A server-side endpoint (this touches the backend — **explicitly out of scope today**).
3. `button_id` on every CTA for placement attribution.
4. A thank-you state and a written response-time expectation.

**Acceptance criteria (if built)**
- No form submits anywhere until the endpoint exists and is tested.
- Consent language present; no analytics cookies before consent.
- The form is keyboard-only operable and screen-reader labelled.
- Rate limiting and spam protection on the endpoint.
- **No registration, no payment, no subscription.**

**Gate:** owner approval. Until then the ladder in Deliverable 5 §5 is design-only.

---

## Testing strategy across all phases

| Test | Applies to | Standard |
|---|---|---|
| Route inventory test | P4, P5, P6 | Reads `content.ts` and `App.tsx`; fails on an unreachable or unredirected route |
| Capability-claim test | P3–P7 | Fails if copy asserts a capability not in the register at class A |
| Prerender test | all | 39+ pages, each with its own document and no app preload on public routes |
| Responsive audit | all | 0 px overflow at 1920/1440/768/390/375/320 |
| Contrast audit | all | computed fg/bg for every heading, paragraph and label |
| Keyboard audit | all | every control reachable, visible focus ring, tablist arrow keys |
| Reduced-motion audit | all | 0 elements hidden at rest |
| Redirect audit | P4 | every legacy `/features/*` URL → 200 in one hop |
| Weight budget | P2, P6 | homepage first load ≤ 900 KB images at 1440 |
| Link integrity | all | no 404s, no links to pages that do not exist |

---

## Risks

| # | Risk | Likelihood | Mitigation |
|---|---|---|---|
| **R1** | Captures become stale after a UI change and silently misrepresent the product | **High** | `captures.json` + a CI check that regenerates and diffs; a stale capture is a failing build |
| **R2** | Copy drifts ahead of capability during a long rebuild | **High** | The capability-claim test; the register is a build input, not a document |
| **R3** | Seed data leaks a real client name or personal data | Medium | Seed fixtures reviewed separately; no production data in the demo org |
| **R4** | Phrase's tab-heavy pattern breaks at 375 px | Medium | Verify in a browser before adopting; prefer stacked accordions on mobile |
| **R5** | The institutional story crowds out the product again | **High** | Hard limit: institutional content ≤ 1 section on the homepage, ≤ 1 page in the top nav |
| **R6** | Owner rejects the category line after P4 is built | Medium | Make P0 a hard gate |
| **R7** | Recording assets become an accessibility failure (autoplay, no pause) | Medium | Pause control + poster frame + reduced-motion all are acceptance criteria |
| **R8** | Redirects for `/features/*` are forgotten and 39 prerendered URLs break | Medium | Automated redirect audit in P4 |
| **R9** | Screenshots of admin screens expose configuration that implies security we do not have | Low | Every admin capture reviewed for implied claims before publication |
| **R10** | The rebuild ships the homepage first (highest visibility, lowest dependency satisfaction) | Medium | Enforce the dependency chain: P1 → P2 → P3 before P6 |

---

## Proposed sequence and relative effort

| Phase | Depends on | Relative effort | Owner decision needed |
|---|---|---|---|
| P0 Decisions | — | **None** | **Yes — six answers** |
| P1 Seed | D5 | Medium | Approval to seed |
| P2 Captures | P1 | **Large** | Approval to publish captures |
| P3 Architecture | P0 (D1) | Small | Sign-off on truth |
| P4 Platform + 7 pages | P2, P3 | **Large** | — |
| P5 Audience pages | P2, D3, D4 | Medium | LSP + translator position |
| P6 Homepage | P2, P3, P4 | **Large** | Preview approval |
| P7 Security + register | P4 | Medium | — |
| P8 Conversion | D2 | Unknown | **Blocked** |

**Ordering rationale.** P1 and P2 look like "asset production" and will be tempting to defer in
favour of visible design work. They are the critical path. Building the platform pages (P4) before
the captures exist would produce a second, more sophisticated version of the exact problem
Deliverable 4 identifies: a beautifully composed website that cannot show its own software.

---

## What "done" means

The rebuild is complete when a procurement reader can, on a phone, in ten minutes:

1. Understand what the product does — from **captures of it working**.
2. See where it sits in an architecture they could integrate.
3. Check the quality method, including its limits.
4. Verify the delivery claim against a mechanism.
5. Read an honest list of what the vendor does **not** have.
6. Know exactly what the next step is and who to speak to.

No commercial workflow needs to be live for all six to be true.
