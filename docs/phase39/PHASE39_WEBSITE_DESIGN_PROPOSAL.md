# Phase 39 — VeritasCAT Product-First Website

## Design Proposal

**Status:** proposal for owner review. No implementation beyond what is stated in §9 has been done.
**Branch:** `arena/a110f0a1-vertias-cat-new` · no commit, no PR, no deploy.
**Inputs:** Phase 37 research (six documents), Phase 38 capability register, Phase 38.1 visual review.

**Approved headline, unchanged:** *Translation management, built for accountable delivery.*

---

## 0. The problem with the site as it stands

The current homepage opens with:

> **Language work, held to institutional standard.**
> VeritasCAT is the translation-management platform of the Translation Management Unit of Afghan Notary
> Public: one environment for translation, review, terminology, quality and delivery, backed by a
> professional language network.

That is a statement of *institutional legitimacy*, and it is the wrong opening for the audience the
product needs. A localisation manager at an enterprise does not buy an institution; they buy software
that will not embarrass them at an audit. The current page argues ancestry. The evidence in
`docs/phase38/captures/` argues capability, and none of it appears on the homepage today.

Phase 39 replaces the argument, not the visual identity. **Everything below uses the captures as the
load-bearing evidence.**

---

## 1. Visual direction

### 1.1 The governing idea

**A product page that behaves like a control room, not a brochure.**

Phrase's site is bright, gradient-heavy and confident. Smartcat's is colourful and consumer-friendly.
RWS's is corporate and dense with logos and statistics. **VeritasCAT should not look like any of
them.** Its identity is institutional: dark navy, restrained, evidence-first, closer to a regulated
infrastructure company than to a SaaS growth site.

The capture set supports exactly this. The application is dark-chromed, dense, table-driven and
information-rich. A marketing site that imitated Phrase's airy pastel grids would misrepresent the
product and would make the screenshots look like they came from a different company.

### 1.2 The palette

Keep the existing brand tokens. The site already defines them and the application already matches them.

| Role | Token | Use |
|---|---|---|
| Ground | `--navy-950` / `#0a1222` | Hero, delivery-integrity section, footer |
| Surface | white / `--bg-surface` | Product sections, so screenshots sit on white like the app does |
| Accent | `--blue-600` / `#2457d6` | Primary action, active state, the drawn workflow line |
| Ink | `--text-primary` | Body |
| Muted | `--text-secondary` | Captions, metadata |
| Evidence | a single hairline rule | Every capture gets one; it is the visual signature of "this is real" |

**One deliberate departure:** every screenshot sits inside a frame with a caption block beneath it, in
the style of a plate in a technical document — capture ID, route, role, and a one-line description of
what is being looked at. On screen the ID is small and muted. It is not decoration; it is the thing
that makes a claim checkable, and it is the visual language no competitor uses.

### 1.3 Typography

Keep the existing type stack (`src/public/fonts.css`). No new display face. The homepage already has a
strong editorial heading treatment; the change is not the type but what the headings say and what sits
under them.

### 1.4 Density

The site should be *denser than Phrase and calmer than RWS*. Sections are separated by rule and
whitespace rather than by colour blocks. Product imagery is presented at full width where the screen
can carry it (C05, C17) and cropped to a detail where it cannot (C02, C08).

### 1.5 What is explicitly rejected

- No gradient meshes, floating 3D shapes, or abstract "AI" ribbons.
- No fake dashboard illustrations. Every UI pixel on the site is a screenshot of the running product.
- No customer logos, testimonials, ratings or certifications that do not exist.
- No stock photography of people; the existing rule against fabricated staff/clients/offices stands.
- No "trusted by" strip. There is no customer evidence and inventing one would be the single fastest
  way to destroy the credibility the captures establish.

---

## 2. Navigation and information architecture

The current navigation is `Platform · Solutions · Professional Services · Industries · Resources ·
About`. It mixes a product ("Platform"), a business model ("Solutions"), a service ("Professional
Services") and an audience ("Industries") at the same level. A buyer cannot tell what is being sold.

### 2.1 The proposal

```
VeritasCAT

Product ▾
├─ Platform overview                    /platform
├─ Translation production               /platform/translation-production
├─ Review and approval                  /platform/review
├─ Quality assurance                    /platform/quality
├─ Translation memory                   /platform/translation-memory
├─ Terminology                          /platform/terminology
├─ Delivery integrity                   /platform/delivery
├─ Reporting                            /platform/reporting
└─ Workflow and SLA                     /platform/workflow

Who it is for ▾
├─ Individual translators               /roles/translators
├─ Language service providers           /solutions/lsp
├─ Enterprise organisations             /solutions/enterprise
└─ Institutions and public bodies       /solutions/institutions

Managed services ▾
├─ TMU translation services             /services
├─ How a managed project runs           /services/process
└─ Integrated enterprise solutions      /enterprise-solutions

Trust
├─ Security and integrity               /security
└─ Delivery verification                /verify            ← new, see §4.6

Pricing                                 /pricing
About                                   /about
```

**Rules the navigation must obey:**

1. **Three offerings, never merged.** Product `/platform/*`, managed services `/services*`, integrated
   `/enterprise-solutions`. The old `/commercial` hub is retired and redirected. Every page states
   which offering it belongs to in its eyebrow.
2. **No route is created without a capture or a capability-register row behind it.** C14 (templates)
   and C15 (SLA) have no publishable evidence today, so `/platform/workflow` launches with C03 and a
   written LimitationBlock instead of a thin screenshot, and C14/C15 stay off the site until seeded.
3. **`/verify` is new and is the only genuinely novel page on the site.** See §4.6.
4. **Calls to action remain non-functional-by-design:** no registration, no payment, no self-serve
   subscription, no quotation form. The primary CTA is **"Explore the platform"**; the secondary is
   **"Talk to TMU"** which routes to the existing `/contact` page with no form fields added.

### 2.2 Routing contract

`_redirects` is enforced by `_redirects.test.ts` and must not be regressed. All new public paths are
real prerendered files, so they need no rewrite rule; the existing application-path rules are
untouched. Retired paths (`/commercial`, `/features/*`) get 301s to their new homes, and the test's
known-path list is extended in the same change.

---

## 3. Homepage, section by section

**Seven sections. Four product images. One recording.** The current page has seven movements and no
product; this page has seven and shows the product four times, because the product is now the argument.

| § | Section | Ground | Content | Product evidence |
|---|---|---|---|---|
| **1** | **Hero** | navy-950 | H1 **"Translation management, built for accountable delivery."** Sub: one sentence naming CAT and translation management, so the category is immediately legible. Two actions. | **C05** at full width, cropped to the segment grid and the TM match panel. This is the first thing a visitor sees after the headline and it is a real editor with German in it. |
| **2** | **The claim, decomposed** | white | Four lines of evidence, each one sentence, each linking to the page that proves it: *every segment carries a revision*, *every review records a decision*, *every finding names its rule*, *every delivery can be verified*. | none — this is a table, deliberately |
| **3** | **Review is a gate, not a comment** | white | What the reviewer workspace does: queue, decisions, tracked changes, blocking QA, and the fact that a document cannot be delivered without an approval. | **C09**, with its recorded decision visible |
| **4** | **Quality is computed** | navy-950 | The product finds fault with its own output. The German used "Lieferant"; the termbase requires "Auftragnehmer"; QA reports it. | **C10**, cropped to the findings |
| **5** | **Delivery you can verify** | white | What is signed, what a recipient checks, and — stated plainly — that **signing is conditional and fails closed** when an organisation requires a signature and no key is configured. | **C17** at full width, plus **R06** as an inline silent loop |
| **6** | **Three ways to work** | white | Software · TMU managed services · integrated. Three distinct shapes, not three identical cards. Each states what it is and what it is not. | none |
| **7** | **Close** | navy-950 | Institutional statement — ANP foundation, TMU operating unit. The closing section is where ancestry belongs, after capability has been established. | none |

**What was removed from the homepage:** the institution-first hero, the abstract network artwork as the
primary device, and the dashboard-fragment collage. The artwork may remain as a section divider; it may
not be the first thing anyone sees.

**Asset weight:** one hero image (C05), two inline captures (C09, C10), one full-width capture (C17),
one recording (R06). Five assets, all A-grade, all captioned, none decorative.

---

## 4. Product page templates

Five templates, not fifteen bespoke pages.

### 4.1 `CapabilityPage` — the workhorse

Used by the eight `/platform/*` pages.

```
eyebrow        Platform · <capability>
h1             <capability name>
lede           one sentence: what it does, in the operator's words
── hero capture (full width, captioned) ────────────────────────
"what this screen is"      three to five short paragraphs, each tied to something
                           visible in the capture above
── capability rows ────────────────────────────────────────────
                           each row: capability · what it means · evidence ID
── second capture (cropped detail) ────────────────────────────
── LimitationBlock ────────────────────────────────────────────
                           what this page does NOT claim, always present
── related capabilities · CTA ─────────────────────────────────
```

`LimitationBlock` is mandatory on every capability page. It is the component that makes the rest
believable, and it is never styled to look like a warning; it is a quiet ruled block with a heading
like *"What this page does not claim"*.

### 4.2 `AudiencePage`

Used by `/roles/translators`, `/solutions/lsp`, `/solutions/enterprise`, `/solutions/institutions`.
Structure: the audience's problem in their own vocabulary → what the product does about it (2–3
capabilities, each with a capture) → what it does not do → how to start.

`/roles/translators` is bound by the standing restriction: **verified access, permissions and
functionality only.** It may show C06 (a translator's own queue) and C05. It may not promise work,
rates, volume or payment.

### 4.3 `ServicePage`

Used by `/services`, `/services/process`, `/enterprise-solutions`. These describe TMU as an operating
unit — 2,000+ linguists, managed projects — and **carry no product screenshots**, because TMU delivers
a service and showing CAT editor screens would blur the offering. Deliberately image-free except for
original abstract artwork.

### 4.4 `TrustPage`

Used by `/security` and `/verify`. Factual tables, no imagery, no badges. Every row is a statement that
is either true and enforced or marked as not claimed.

### 4.5 `ComparePage` — **not proposed**

Comparative pages against named competitors require claims about their products that cannot be
substantiated from here. Phase 37's gap analysis is internal evidence, not public copy. This is
recorded as a deliberate omission.

### 4.6 `/verify` — the one new page

The strongest differentiator deserves a page that is not a marketing page.

```
h1    Verify a VeritasCAT delivery
      What a recipient of a delivery can check, and how.

      1  You receive the package and the attestation document.
      2  Fetch the public key for the key id named in the attestation.
      3  Verify the Ed25519 signature over the canonical payload.
      4  Hash each delivered file and compare against the member inventory.

      ── what is signed ── (the exact field list, from the implementation)
      ── what happens when signing is required but no key is configured ──
         it fails closed: the package is not produced unsigned
      ── what this does not prove ──
         it proves the bytes and the record, not that the translation is good
```

This page has no form and accepts no upload. It is documentation of a verifiable process, and it is the
one page on the site that would be genuinely difficult for a competitor to copy without shipping the
feature.

---

## 5. Screenshot placement plan

Every placement is a claim with an ID behind it. **No screenshot appears on the site that is not listed
here.**

| Page | Primary | Supporting | Recording | Withheld, with reason |
|---|---|---|---|---|
| `/` | C05 | C09, C10, C17 | R06 | — |
| `/platform` | C01 | C03 | R01 | — |
| `/platform/translation-production` | C05 | C06 | R02 | — |
| `/platform/review` | C09 | — | R05 *(caption states it does not show a decision being recorded)* | — |
| `/platform/quality` | C10 | C11 | R04 *(caption states findings are not resolved on camera)* | — |
| `/platform/translation-memory` | C07 | — | — | — |
| `/platform/terminology` | C08 | — | — | — |
| `/platform/delivery` | C17 | C16 | R06 | — |
| `/platform/reporting` | C12 | C13 | — | — |
| `/platform/workflow` | C03 | C04 | — | **C14, C15** — empty states |
| `/solutions/lsp` | C02 | C09 | — | — |
| `/solutions/enterprise` | C13 | C18, C19 | — | — |
| `/solutions/institutions` | C17 | C16 | — | — |
| `/roles/translators` | C05 | C06 | R02 | — |
| `/security` | — | C19 | — | No product imagery; factual table |
| `/verify` | — | — | — | Text and field list only |
| `/pricing` | — | — | — | No prices; scope only |
| `/services*`, `/enterprise-solutions` | — | — | — | Deliberately image-free |

**C11** appears only inside `/platform/quality` behind a LimitationBlock, because every figure in it is
zero.

**Unused captures:** C08 could also serve `/platform/terminology` as a detail crop; C20 is used on
`/platform/api` if that page is built (it is currently folded into `/platform`). Nothing else is unused.

---

## 6. Motion and interaction plan

Motion exists to show that the product is alive, and for no other reason.

| Where | What | Duration | Notes |
|---|---|---|---|
| Hero | C05 still, with the TM-match panel subtly emphasised on first view | 400 ms, once | No parallax, no scroll-jacking |
| §5 Delivery | R06 loops inline, muted, with a pause control | 3.5 s | Poster frame supplied; `prefers-reduced-motion` → poster only |
| Capability pages | `RecordBlock` where a recording exists; stills otherwise | — | Never autoplay two videos on one page |
| Workflow section | The drawn line from translate → review → quality → deliver, animated on scroll into view | 600 ms | Already exists; keep |
| Captures | On hover, a capture may lift by 1px and its caption underline is revealed | 120 ms | This is the *entire* hover vocabulary |
| Reveal | Sections fade/translate in once, 12px, on intersection | 300 ms | Disabled entirely under `prefers-reduced-motion` |

**Explicitly rejected:** scroll-driven scrubbing, animated counters, marquees, auto-advancing
carousels, video that plays with sound, and any motion that runs while off-screen.

---

## 7. Responsive behaviour

The captures are 1440×900 and must never be shrunk below legibility.

| Breakpoint | Behaviour |
|---|---|
| ≥1280 | Captures at full width in their section; C05 and C17 at 100% of the content column |
| 1024–1279 | Captures at content width; captions wrap to two lines; nav collapses to `Product / For / Services / Trust` |
| 768–1023 | Captures become **cropped details**, not scaled-down whole screens — a detail crop of the segment grid stays readable where a 700px-wide full screenshot does not. `scroll`-free horizontal pan is not used. |
| <768 | One capture per page (the hero), presented as a tall crop; the rest are replaced by text. Recordings become posters with a play affordance that opens full-screen |
| print | Captions and LimitationBlocks always print; recordings never do |

**The rule:** a screenshot that has to be squinted at is worse than no screenshot. Below 768px the site
shows fewer images, at larger scale, cropped to the part that carries the claim.

**Accessibility:** every capture has alt text that describes what is in it, not what it means; captions
are real text, not baked into images; colour is never the only carrier of state; the existing focus
treatment is preserved; the site remains fully usable at 200% zoom.

---

## 8. Implementation sequence

Five stages. Each is independently reviewable and independently revertable.

| Stage | Work | Exit criterion |
|---|---|---|
| **1** | Capture the two missing refusal screens (409 immutability, fail-closed signing). Re-record R05 and R04 at 20–30 s. Seed a published workflow template and one MQM framework, and recapture C14, C11. | Every screen in the placement plan is A or B grade |
| **2** | Build the component set: `CaptureBlock`, `RecordBlock`, `LimitationBlock`, `CapabilityRow`, `EvidencePlate`. No page copy yet. | Components render against the real capture index and a captioned plate looks right at 1440 |
| **3** | Build the homepage (§3) and `/platform` hub. | The homepage carries four captures and one recording and no unsupported claim |
| **4** | Build the eight capability pages and the four audience pages. | Every page has its mandatory LimitationBlock |
| **5** | Build `/verify`, `/security` revision, navigation, redirects, and the `_redirects` test update. | Full suite green; redirect contract intact |

**Sequencing constraint:** Stage 1 comes first because two of the three strongest arguments (the system
refusing an edit; signing failing closed) currently have no visual evidence, and building pages around
screens that do not exist yet is how a site ends up with aspirational copy.

**Estimated shape of the work:** roughly 5 new components, 1 homepage rewrite, 12 new or rewritten
pages, 1 navigation change, 0 new dependencies, 0 backend changes. It is a large but contained frontend
effort, and none of it touches authentication, the application routes, or any deployment configuration.

---

## 9. What has already been done under this proposal

Three product defects were fixed during the review, because they blocked the captures the site depends
on. They are recorded in `docs/phase38/review/VISUAL_REVIEW_INDEX.md` §4 and summarised here:

1. **Reporting computed completion backwards** — 110.4% and 173.0% shown for two projects
   (`reporting_service._pct`, argument order). Fixed, regression-tested, recaptured.
2. **Four views had no header or container CSS** — headings rendered at browser default and overlapped
   their action buttons. Fixed in `app.css`; no markup changed; C11 recaptured.
3. **Two scheduler banners broke their own sentences** — `.banner` is a flex row, so an inline command
   became a floating flex item. Fixed with a `.banner--prose` variant; C15 recaptured.

All twenty captures were regenerated after these fixes, so the set is internally consistent.

**No website implementation has begun.** The homepage still opens with the old headline. Phase 39's
first line of code should be Stage 2, after the owner has approved the direction in §1–§8.

---

## 10. The three decisions this proposal asks for

1. **Does the homepage lead with C05?** It means opening on a CAT editor rather than an institutional
   statement. I believe it should, because the editor is the only screen that a professional can
   evaluate in one glance, and the institution is more persuasive after capability than before it.
2. **Is `/verify` worth building?** It is the only page a competitor could not copy without shipping the
   feature, and it is the honest home for the signing story. It is also a documentation page on a
   marketing site, which is a risk.
3. **Are C14, C15 and C11 withheld until seeded?** The alternative is publishing three empty states
   with explanations. I recommend withholding.
