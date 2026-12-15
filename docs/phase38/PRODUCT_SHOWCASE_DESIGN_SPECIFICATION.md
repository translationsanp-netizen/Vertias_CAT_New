# PRODUCT SHOWCASE DESIGN SPECIFICATION — Phase 38

**Deliverable 5 of 6.**

How VeritasCAT shows its software on its own website. This is a *product presentation* specification:
it governs what a screenshot is, what accompanies it, and what may never be substituted for one. It
deliberately says nothing about palette, type or cards.

---

## 1. The single rule

> **A position where a reader expects to see the product contains the product.**

No abstract artwork, no gradient placeholder, no illustrated laptop, no invented dashboard. If a
capability cannot be captured, its page ships without an image rather than with a substitute.

This one rule is the difference between the Phase 37 site and the target. Everything below follows
from it.

---

## 2. Positioning the product

### The category statement

The brief is right that "Evidence-grade translation operations" is not immediately legible. But
"Language Intelligence Platform" is unavailable to us: it is Phrase's own coinage, and it promises an
AI capability layer we cannot substantiate (MT is class 5 — providers must be supplied by an
operator).

**Resolution — lead with the product category, differentiate with the evidence:**

| Slot | Text | Why |
|---|---|---|
| **H1 (category)** | **Translation management, built for accountable delivery.** | "Translation management" is a category buyers already search for and immediately understand. The second clause is the differentiator, not the category. |
| **Sub-line** | VeritasCAT runs translation projects end to end — document intake, translation, terminology, quality, review and delivery — and records every stage so the finished package can be verified by the client who receives it. | Three concrete verbs, one unusual promise. No adjectives. |
| **Evidence line** | Followed by: 24 document formats · five report families · signed delivery attestations · MQM-based quality. | Unit-bearing, verifiable, in the capability register. |

"Evidence-grade" survives as a **pillar name inside the page**, not as the headline:

> **Achieved by three mechanisms:** every stage is *recorded*; every quality judgement is
> *adjudicated* against a published method; every delivery is *verifiable* by signature.

That way a reader who does not know the term still understands the claim, in that order.

### What must not be said

| Never | Because |
|---|---|
| "AI-powered", "AI-native", "intelligent translation" | MT is configured, not bundled (class 5) |
| "Enterprise-grade security" | No certification exists |
| "Trusted by leading organisations" | No customers to name |
| "2,000+ users" | The 2,000+ is TMU's linguist network, never platform users |
| "25 formats" / "70+ formats" | The system reports **24** |

---

## 3. The showcase components

Five components, and nothing else. Each has one job.

### 3.1 `CaptureBlock` — the workhorse

```
┌──────────────────────────────────────────────┐
│  [ 2× screenshot, framed on paper,           │
│    no device chrome, 8 px radius ]           │
├──────────────────────────────────────────────┤
│  CAPTION — what this is, in one sentence      │
│  Synthetic demonstration data · Meridian …    │
└──────────────────────────────────────────────┘
```

**Rules**
- Caption names the *mechanism*, never a benefit. "Every stage transition is recorded against the
  project" — not "Boost your efficiency".
- The qualifier is a permanent part of the component, not a footnote.
- Alt text describes the screen, not the caption.
- No drop shadows heavier than a hairline; no floating cards; no rotation, perspective or tilt.
  Skewed UI is the visual signature of a mockup, which is precisely what we are avoiding.
- One capture per claim. Never a gallery of six small screenshots where one large one would prove
  the point.

### 3.2 `RecordBlock` — motion, bounded

- Muted, ≤ 20 s, looping only when visible.
- **Pause control always present.** `prefers-reduced-motion` swaps the video for its poster frame
  plus a written description.
- No autoplay on mobile.
- Poster frame is a real frame, not a designed title card.

### 3.3 `LimitationBlock` — the signature component

Every capability page ends with an explicit statement of what the capability does **not** do:

> **What this does not do.** VeritasCAT does not bundle machine translation engines — you supply a
> provider or run without MT. Documents cannot be edited after delivery without an audited reopen.
> Format support is 24 formats, listed here; it is not exhaustive of all office or localisation
> formats.

No competitor does this. It is the most defensible thing on the site, and it converts the absence of
certifications from a weakness into evidence of discipline.

### 3.4 `ArchitectureDiagram` — one SVG

Four layers, drawn once, reused:

```
PRODUCTION          intake · segmentation · 24 formats · editor · reconstruction
MEMORY & TERMS      translation memory · termbases · concordance · leverage
QUALITY & EVIDENCE  deterministic QA · MQM evaluation · review decisions · audit
DELIVERY & IDENTITY packages · signed attestations · client handover · roles & tenancy
```

Machine translation appears **inside** Production, explicitly labelled *"bring your own provider"* —
never as a peer layer, because it is not one.

### 3.5 `CapabilityRow` — the register, on the page

A table rendered from the capability register itself, including the class column. A reader can see
which capabilities are verified and which are partial. Published from one source so it cannot drift.

---

## 4. Page-by-page: what product content each page carries

| Page | Hero | Product content | Components |
|---|---|---|---|
| **Home** | C02 (three workflow states) | C03, C08+C09, architecture diagram | 1 hero capture + 3 `CaptureBlock` + diagram |
| **/platform** | Architecture diagram | Layer walkthrough with C03, C04, C06, C08 | Diagram + 4 `CaptureBlock` |
| **/platform/translation-production** | C03 | C10, C11, C16 | 4 captures, R01 |
| **/platform/translation-memory** | C04 | Leverage view, concordance | 2 captures, R06 |
| **/platform/terminology** | C05 | Concept view, admitted variant | 2 captures |
| **/platform/quality** | C06 | Findings, export gate, review gate | 3 captures, R02, R03 |
| **/platform/workflow** | C13 | Stage timeline, escalations | 2 captures |
| **/platform/delivery** | C08 + C09 | Package, manifest, attestation, immutability | 3 captures, R04, R05 |
| **/platform/reporting** | C15 + C16 | Five families | 2 captures |
| **/platform/identity** | C17 | Roles, MFA, client boundary | 2 captures |
| **/platform/api** | C19 | Credentials, webhooks | 1 capture |
| **/solutions/lsp** | C02 | Delivery evidence | 2 captures |
| **/solutions/enterprise** | C16 | Reporting + identity | 2 captures |
| **/solutions/institutions** | C09 | Attestation as accountability | 2 captures |
| **/security** | — | Enforced controls, with the absence statement | No capture; factual table |
| **/pricing** | — | No prices; scope and tiers | No capture |

**Pages that carry no product capture, on purpose:** `/security`, `/pricing`, `/about`,
`/contact`, legal pages. They are not places a reader expects the software, so they do not get filler
imagery.

---

## 5. Composition rules

| Rule | Detail |
|---|---|
| Framing | Hairline border, 8 px radius, no browser chrome, no device frame |
| Ground | Full-bleed band behind the capture is *flat*; no gradient behind UI |
| Scale | Never below 720 px rendered width — UI text must remain legible |
| Cropping | Crop to the region under discussion; never crop mid-word or mid-row |
| Annotation | Only when pointing at one thing; a single hairline callout with a label. Never numbered nodes over a busy screen |
| Density | One large capture beats four small ones |
| Aspect | Landscape for workspaces, portrait never |
| Background | Light theme only; dark-mode captures are a Phase 39 decision |

---

## 6. Accessibility

- Every capture: descriptive `alt` naming the screen and its state.
- Every recording: pause control, no audio, poster frame, transcript for the narration-free version.
- The synthetic-data qualifier is text, not baked into the image — so it survives zoom and
  translation and can be read by assistive technology.
- The architecture diagram: `role="img"` with a full text description, plus an equivalent ordered
  list in the DOM for screen readers.

---

## 7. What replaces Phrase's evidence apparatus

Phrase carries credibility with logos, case studies, analyst reports and certifications. We have
none of these and will not fabricate them. The substitute is **mechanism + limitation**:

| Phrase's asset | VeritasCAT's honest equivalent |
|---|---|
| Logo wall | **The capability register**, published, with class letters |
| Case study with numbers | **A worked example** from the demo organisation, labelled as synthetic |
| SOC 2 / ISO 27001 | **Enforced-control table** + an explicit statement of what is not certified |
| Analyst placement | **The signed attestation**, instead of an authority's opinion |
| "99.9 % uptime" | **No uptime claim at all** |
| Customer quote | **The institution's provenance** — ANP → TMU → VeritasCAT |

This is a *different* trust design, not a weaker copy of Phrase's. It is also harder to fake, which
is the point.

---

## 8. The showcase principle, stated for the record

A reader should be able to look at any product position on the new site and answer three questions
without scrolling away:

1. **What is this screen?** — from the caption.
2. **Is it real?** — from the qualifier and the fact that it looks like software, because it is.
3. **What can't it do?** — from the limitation block on the same page.

If any of the three is missing, the page is not finished.

---

## 9. Capture reconciliation — what was actually produced, and what changed

*Added after the Phase 38 capture run. Section 4 above was written before any capture existed, using
planned identifiers. This section records what the running application actually produced, and the
corrections the captures forced on this specification. Where the two disagree, this section wins.*

### 9.1 The identifiers changed

The capture harness numbers screens by the order they were implemented, not by the pre-capture
planning order. Section 4's references are therefore re-pointed here. **Use these identifiers in
the website build.**

| Planned ID in §4 | Actual ID | Artifact |
|---|---|---|
| C02 "three workflow states" | **C03** | `capture-C03-project-workflow-states.png` |
| C03 "translation workspace" | **C05** | `capture-C05-translation-workspace.png` |
| C04 "translation memory" | **C07** | `capture-C07-translation-memories.png` |
| C05 "terminology" | **C08** | `capture-C08-terminology.png` |
| C06 "QA findings" | **C10** | `capture-C10-quality-assurance.png` |
| C07 "review workspace" | **C09** | `capture-C09-review-queue.png` |
| C08 "delivery package" | **C16** | `capture-C16-deliveries.png` |
| C09 "attestation" | **C17** | `capture-C17-delivery-attestation.png` |
| C13 "workflow instance" | **C14** | `capture-C14-workflow-templates.png` |
| C15 "reports catalogue" | **C12** | `capture-C12-reports-catalogue.png` |
| C16 "report view" | **C13** | `capture-C13-operational-report.png` |
| C17 "team administration" | **C18** | `capture-C18-user-administration.png` |
| C19 "API platform" | **C20** | `capture-C20-api-platform.png` |

The authoritative index — route, role, workflow state, capability and limitation for all twenty
stills and six recordings — is `docs/phase38/capture-results.json`, with the images and video beside
it in `docs/phase38/captures/`.

### 9.2 Two screens were replaced, for a reason

- **Planned C20 "Login".** Dropped. A sign-in form is the one screen that carries no product
  argument, and the authenticated boundary is better evidenced by the fact that every other capture
  is behind it. Nothing is lost.
- **Planned C11 "Document ingestion".** Replaced by **C11 linguistic quality**. Ingestion is real
  and the 24-format claim stands, but the upload surface in its empty state is a dropzone, and a
  dropzone proves nothing that a populated document list (C03) does not already prove. Linguistic
  quality, by contrast, demonstrates the separation between automated structural QA (C10) and
  recorded human evaluation — a distinction the specification asks for and had no evidence for.
  Ingestion stays a factual claim in the capability register, not a capture.

### 9.3 One genuine product defect was found and fixed

The reviewer workspace at `/reviews` rendered **a completely blank page**. The API returns
`status_counts` as a map of status to `{segments, words}` objects; the view typed those values as
numbers and interpolated them into JSX, which throws React error #31 and unmounts the tree.

This is exactly the class of failure the capture exercise exists to catch: the route existed, the
endpoint returned 200, and a screenshot captured the response would have been worthless. It was
found because the PNG was 5,953 bytes.

The fix normalises both shapes through `segmentsFor()` / `segmentsForAny()`
(`frontend/src/types/statusCounts.ts`), and `frontend/src/test/phase38_status_counts.test.tsx` pins
the behaviour so the object shape can never be rendered raw again. **Website implication:** C09 must
be recaptured from a build that includes this fix, or the homepage "review history" claim would rest
on a broken screen. It has been.

### 9.4 What the captures prove that the specification assumed

Four claims in §4 were asserted before evidence existed. They are now evidenced, and can carry
`CaptureBlock`s without hedging:

1. **German targets are genuinely paired to their sources.** The editor shows
   "Electricity Service Connection Agreement" → "Vereinbarung über den Netzanschluss für
   Elektrizität" against a 101% Context match. A screenshot of that is not a mockup claim; it is the
   product working.
2. **QA findings are computed from governed terminology.** C10 shows a real
   `term.missing_preferred` finding — the German used "Lieferant" where the termbase requires
   "Auftragnehmer" — alongside a number mismatch, a trailing-whitespace mismatch and a
   length-expansion warning. These are specific, checkable and slightly unflattering, which is what
   makes them credible.
3. **The attestation is signed and verified, not merely displayed.** C17 reads "Signed and
   verified", Ed25519, key `demo-key-1`, schema 1.0, with a manifest fingerprint. Verified end to
   end over the API as well: 200, 3,323 bytes, valid signature.
4. **Role separation is real.** C18 shows six users across admin, project manager, translator,
   reviewer and client; C06 shows a translator's queue scoped to that translator alone.

### 9.5 The signing story the site must tell precisely

The capture makes the conditional nature of signing concrete, and the site must not flatten it.

- **What is signed.** The package manifest and summary are hashed; an attestation document binds the
  delivery reference, revision, package id, locales, document count, manifest schema version,
  manifest SHA-256 and a per-member inventory of deliverables with their own hashes.
- **How.** Ed25519 over that canonical JSON, under a named `key_id` and an issuer string.
- **How a recipient verifies.** They fetch the attestation and the published public key for the
  `key_id`, and check the signature against the canonical payload, then check each member hash
  against the file they received.
- **What happens with no key configured.** Signing **fails closed**: the package cannot be produced
  signed and an error is raised rather than an unsigned package being emitted under a policy that
  promised a signature. Verified directly — with no keyring configured, the signing call raises
  `DELIVERY_SIGNING_FAILED` (HTTP 500) with the message "No delivery attestation signing key is
  configured, so the package cannot be signed."
- **Immutability.** Acknowledged and delivered packages refuse further edits with HTTP 409
  `DELIVERY_IMMUTABLE_STATE`.
- **Reopening.** `POST /api/v1/documents/{id}/reopen-revision` requires a reason of at least three
  characters, project-management permission for delivered/acknowledged documents, and writes a
  `document.reopened_for_revision` audit event with the prior state, the actor's id, name and role.

**Therefore:** the site says *"deliveries can be signed and independently verified"* and *"when an
organisation requires signing, delivery fails closed rather than proceeding unsigned."* It never
says every delivery is signed. The demonstration captures were produced with a demonstration key;
no production signing authority is implied anywhere.
