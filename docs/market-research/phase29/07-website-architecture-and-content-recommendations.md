# 07 — Website Architecture and Content Recommendations

**Phase 29 · research date 2026-10-27 · for the design agent, not the implementation agent**

**Downstream handoff.** This document is a specification for the **design agent** (mockups) and a constraint set for the **implementation agent** (a separate PR). It does not authorise implementation. Phase 29's mandate is documentation-only and no application source was modified.

**What changed from Phase 28.** Phase 28 proposed a nav of `Platform ▾ / Solutions ▾ / Evidence / About / CTA` and three new pages around the attestation thesis. Phase 29 **withdraws the CTA**, **changes the primary message** (`05` §3.3), **reorders the information architecture** around the two A-strength buying triggers rather than around capabilities, and adds a page that no competitor in the register has: an honest page about what an audit actually samples.

---

## 1. Design system constraints (non-negotiable)

Read from `frontend/src/public/public.css` — this is the **existing** public design system, scoped under `.vc-public` so it cannot reach the authenticated application. Phase 29 requires that scope to be preserved.

### 1.1 Palette — verified tokens, unchanged

| Token | Value | Role |
|---|---|---|
| `--vc-navy` | `#183852` | Primary brand; dark sections |
| `--vc-navy-deep` / `--vc-navy-ink` | `#10293d` / `#0c1f2e` | Depth variants |
| `--vc-cyan` | `#06beef` | Accent (used sparingly; it is a highlight, not a text colour on white) |
| `--vc-cyan-deep` | `#02719a` | Accessible accent for links/focus on light surfaces |
| `--vc-white` / `--vc-surface` | `#ffffff` | Base surface |
| `--vc-surface-subtle` / `-tint` | `#f5f8fa` / `#eef4f8` | Section alternation |
| `--vc-border` / `-strong` | `#d8e2ea` / `#b9c9d6` | Dividers |
| `--vc-text` | `#10293d` | Body |
| `--vc-text-secondary` / `-muted` | `#4a6176` / `#596e83` | Supporting copy |
| `--vc-text-on-dark` / `-secondary` | `#f2f7fa` / `#b7cbd9` | Text on navy |

**Phase 28's contrast audit result stands**: 14 token pairs tested, all pass WCAG AA, minimum 4.75:1. Type, radii (`4/8/14px`), shadows, `1180px` max width, `24px` gutter and the Inter/JetBrains Mono stacks are already set.

**Prohibitions for the design agent:**
- Do **not** introduce a new brand colour. `#06BEEF` on white fails contrast for body text — it is an accent and a dark-surface highlight only.
- Do **not** use `--vc-cyan` for text on `--vc-surface`.
- Do **not** restyle the authenticated application. `/` and the SSO entry point stay untouched; the homepage remains `/home` (Phase 27 constraints, still in force).
- Do **not** add dark-institutional styling: Phase 28 established all twelve competitors use light surfaces; a dark theme would be a differentiation decision with no evidence behind it.

### 1.2 Two-layer architecture, mandated by `06` §1.1

The reader is either a **practitioner testing comprehension** or a **procurement function testing compliance**. Do not make one page serve both.

- **Layer 1 — narrative.** Plain language, one idea per screen, no jargon beyond "translation memory", "revision", "reviewer".
- **Layer 2 — apparatus.** Tables, the capability register, the limitations page, verification instructions. Written for someone who will screenshot it into a bid.

**The discipline that keeps them honest:** every claim in Layer 1 must be traceable to a row in Layer 2. If a Layer 1 sentence has no supporting row in the capability register (`04` §12), it must be deleted, not softened.

---

## 2. Navigation

Phase 28: `Platform ▾ / Solutions ▾ / Evidence / About / CTA`.
Phase 29 proposal: **`Platform ▾ · Who it's for ▾ · Evidence · How it works · About`** — and **no CTA item**.

| Change | Reason |
|---|---|
| `Solutions` → **`Who it's for`** | "Solutions" is vendor-speak and implies breadth we lack. "Who it's for" answers the buyer's first question and lets us *exclude* Segment C honestly (`02` §5). |
| **`Evidence` promoted to a top-level single link** (not under a dropdown) | It is the differentiating idea (`05` §3.3). Burying it is the single most common way this position would be lost. |
| **`How it works` added** | The verification story and the audit-records story need a place that is demonstrably *mechanism*, not marketing. This is where `03`'s technical-detail features live with dignity instead of being smuggled into the headline. |
| **CTA removed from nav** | No CTA until the five preconditions in `06` §6.1 exist. A nav button that leads to an unmonitored form is a liability. |

**Keep the nav to five items.** A sixth invites `Pricing` (no), `Contact` (no monitored channel), or `Blog` (no content programme). Each is a promise the business cannot keep today.

---

## 3. Page inventory

Ordered by the buying trigger they serve (`06` §2), not by capability. **Build order is specified in `10`, not here.**

| # | Route | Purpose | Serves trigger | Priority |
|:--:|---|---|---|:--:|
| 1 | `/home` | Primary message, one sentence of proof, orientation | All | P0 |
| 2 | `/evidence` | The differentiating idea: records that travel with the delivery | Audit, tender | P0 |
| 3 | `/how-it-works/*` | Mechanism: QC gates, MQM/adjudication, attestation, reporting | Practitioner evaluation | P0 |
| 4 | `/who-its-for/lsps` | Segment A, including the A′ bid trigger | Tender | P1 |
| 5 | `/who-its-for/institutional` | Segment B, including the audit trigger | Audit | P1 |
| 6 | `/platform` | The capability register, honest and complete | Practitioner / bid | P1 |
| 7 | `/limitations` | What VeritasCAT does **not** do or claim | Procurement, technical | **P1 — see §5** |
| 8 | `/how-verification-works` | Attestation, with its gaps disclosed | Technical evaluation | P2 |
| 9 | `/about` | Who this is — **blocked**, see §6 | — | P3 |

**Withdrawn from Phase 28:** `/platform/verifiable-delivery` as a headline page (the thesis it served failed the demand test — `03` §4); `/solutions/enterprise` (a promise to a buyer we cannot serve — `05` §3.2); `/platform/reporting` as a standalone (reporting is table stakes — `03` §2.7).

---

## 4. Page-level content specifications

### 4.1 `/home`

**Structure, in order:**

1. **H1 — the primary message.** *Translation workflow and evidence.* Then one sentence: *VeritasCAT is a translation management system for LSPs and institutional translation units that keeps a record of who did what — so a delivered job can be explained afterwards.*
2. **Three claims, each one sentence, each traceable to `04`:**
   - *The translator cannot approve their own work.* (Confirmed, `04` §5.1)
   - *Disagreements between reviewers are recorded, with who resolved them.* (Confirmed, `04` §3.3)
   - *Any delivered package can be signed, and checked by anyone holding the public key.* (Confirmed, `04` §2)
3. **The honesty line, above the fold or immediately below it.**
   > *VeritasCAT is in active development. It is not certified to ISO 17100, ISO 27001 or SOC 2, and it has no production customers yet.*

   This is not a legal disclaimer — it is the strongest available credibility move (`06` §3, objections 1–2). It also pre-empts the single most damaging discovery a buyer could make.
4. **What it is not.** Three short negatives: not an AI translation engine; not a marketplace; not a connector hub. This is defensive positioning against the three assumptions the category creates.
5. **Layer-2 link, not a CTA.** *Read the capability register →* and *How verification works →*.

**Explicitly not on this page:** a CTA button, customer logos, an accuracy percentage, "trusted by", "enterprise-grade", "AI-powered", a pricing teaser, a newsletter form.

### 4.2 `/evidence` — the differentiating page

The page must make one argument and stop.

**Argument:** a translation job generates claims ("we revised it", "the reviewer disagreed", "we delivered it") that currently live in email, spreadsheets and a PM's memory. After the job ships, those claims cannot be checked, and the party who would want to check them is not the party holding the record.

**Then:** here are the four records VeritasCAT produces, each with what it proves and what it does not.

| Record | Proves | Does **not** prove |
|---|---|---|
| Revision record | A named person other than the translator approved the work | That either person was qualified (`04` §5.2 — no competence records exist) |
| Adjudication record | Who disputed what, and who resolved it | That the resolution was linguistically correct |
| QA gate result | Structural faults were checked and export was blocked if found | Anything about meaning, style or accuracy |
| Delivery attestation | The package received is byte-identical to the package signed | **When** it was signed (no external trusted time, `04` §2.2) |

**That table is the most important artefact in the whole website.** It is the only structure Phase 29 found that converts a technical capability into a buyer-legible claim *without* overclaiming, because the third column does the work that marketing usually does in the first.

### 4.3 `/how-it-works/*`

Three mechanism pages, each answering "what does the software actually do", written for a practitioner:

1. **Quality measurement** — MQM framework, severity weights (25/5/1/0), why a score is *a claim about a policy* (quote `04` §3.1), Cohen's κ and why it is reported with an explicit "undefined" reason rather than a fake number, adjudication constraints. **This is where reviewer calibration gets its dignity** as technical depth, per `03` §2.4.
2. **Quality gates** — the rule set, the two non-disableable structural blocks, and the override log. Do not claim "export is impossible" (`04` §4).
3. **Reporting** — five kinds, twelve sections, JSON/CSV/PDF, the single client-allowed kind, and revocation. State "snapshot-consistent", never "tamper-proof" (`04` §7).

### 4.4 `/who-its-for/lsps` and `/who-its-for/institutional`

Written around the trigger, not the features.

- **LSPs:** lead with the A′ bid scenario — *"when a tender asks how you control revision, what do you send?"* Then the three records. Then honest limits (no ISO 17100 certification, no reference customers).
- **Institutional:** lead with the surveillance-audit scenario — *"when an auditor samples five projects, can you produce the revision record for each?"* Note carefully what ISO 17100 actually asks for (S6, S7, S9, S43) and **state plainly that competence records are not yet in the product** (`04` §5.2). This is the page where `10`'s roadmap item matters most.

**Both pages must exclude Segment C explicitly** rather than implying a fit. A corporate localization lead who arrives, reads, and leaves is a better outcome than one who books a call and discovers the mismatch.

### 4.5 `/platform`

The capability register from `04` §12, published almost verbatim — including the state column and the prohibition list. Publishing one's own "not present" rows is unusual, and that is precisely why it is credible for a vendor with nothing else to show.

---

## 5. `/limitations` — the page Phase 29 insists on

No competitor in the register has a limitations page, and Phase 29 recommends one without reservation. Reasons:

1. **It converts the largest objection into a controlled disclosure.** The certification gap, the absence of references and the trusted-time gap will all be discovered. Controlled disclosure costs a little credibility once; discovery costs all of it.
2. **It is the only page that can survive a hostile reader.** A procurement reviewer who finds an unqualified claim becomes an adversary. One who finds a limitation stated first becomes an evaluator.
3. **It differentiates on candour**, which is a position no incumbent with a marketing department can copy quickly.
4. **It is the honest form of the "evidence" position.** A site that sells verifiable records while hiding its own gaps would be self-refuting.

**Required content** (each item traceable to `04` or `09`):

| Limitation | Precise wording constraint |
|---|---|
| Not certified | No ISO 17100, ISO 27001, SOC 2, GDPR certification. State that ISO 17100 certification belongs to an organisation and is issued by an accredited body; VeritasCAT holds none. |
| No production customers, no references | Do not imply otherwise anywhere on the site. |
| No legal non-repudiation | The attestation proves integrity, not authorship in any legal sense; it is not a qualified electronic signature. |
| No external trusted time | Timestamps come from the server clock and are not anchored to an external source (`04` §2.2). |
| No competence records | Qualification/credential data is not recorded (`04` §5.2). |
| No uptime SLA, no contractual SLA | Internal SLA tracking only. |
| No accuracy claims | No MQM score, accuracy percentage, κ value or benchmark has been produced on real work. |
| Nothing scheduled | All workers are `--once`; nothing runs automatically; no SMTP delivery (`04` §10). |
| SSO off by default | Available, disabled by default; never enabled against a real IdP. |
| No integrations catalogue | API, signed webhooks and an OpenAPI contract exist; a connector library does not. |

**Design note for the mockups:** this page must not look like a legal page — no small grey type in a narrow column. It should be as legible and as confident as the homepage. If it reads as an apology, it fails its purpose.

---

## 6. `/about` is blocked

An About page requires a legal entity, a location, a contact method and, in most jurisdictions, an imprint. **Every one of those would have to be invented, which is prohibited** (standing constraint: no invented legal/company/contact details).

**Therefore:** `/about` is specified but **cannot be built** until the owner supplies verifiable facts. Until then, the footer carries no company name beyond what already exists in the repository, no address, no phone number and no registration number.

This is a business blocker, not a design one, and it is logged in `10` as an owner action rather than a development task.

---

## 7. Copy rules for the implementation agent

These are not style preferences. Each corresponds to a prohibition or a `04` finding.

| Rule | Applies to | Because |
|---|---|---|
| **Present-descriptive tense only** — "records", "computes", "blocks"; never "runs nightly", "delivers reports", "automates" | All copy | Nothing is operational; all workers are `--once` (`04` §10) |
| **Never "certified", "compliant", "ISO 17100 compliant"** | All copy | No certification exists (`04` §12) |
| **Never "verifiable", "assurance", "proof" without the integrity qualifier** | Evidence pages | Adjacent to non-repudiation, which is prohibited (`04` §2.2) |
| **Never "complete audit trail"** | All copy | No competence records (`04` §5.2) |
| **Never a number that is a benchmark** — no accuracy %, no MQM score, no κ value, no throughput | All copy | None exists; producing one would be a prohibited performance claim |
| **"25 formats", never "25+"** | Platform page | AST-verified exactly 25; competitors advertise 50–100+ (`04` §8) |
| **"Five report kinds, twelve sections", never "14 reports"** | Reporting page | `04` §7.2 — Phase 28's 14 is unreproducible |
| **"Blocks export on structural faults", not "prevents bad export"** | How-it-works/gates | `04` §4 |
| **"Snapshot-consistent", not "tamper-proof"**, for reports | Reporting page | Reproducibility ≠ tamper-evidence; different features |
| **Attestation copy must name its two gaps** near the claim, not in a footnote | Verification page | Trusted time and HSM absence (`04` §2.2) |
| **No competitor named critically** | All copy | Comparative claims are unsupported; `01` prohibits treating absence from marketing as absence of capability |
| **No invented case studies, pilots or quotes** | All copy | None exist; fabrication is the central research prohibition |

**Accessibility.** AA is already met by the token set; the copy rules add two obligations: every table in §4.2 needs proper header semantics, and the limitations page must not rely on colour to signal severity.

---

## 8. What the design agent should produce

In scope for mockups:

1. `/home` — desktop and mobile, with the honesty line above the fold.
2. `/evidence` — including the four-record table (§4.2) rendered with equal weight to the prose.
3. `/limitations` — full page, demonstrating that disclosure can look confident rather than apologetic.
4. One `/how-it-works` page (quality measurement) as the pattern for the other two.
5. `/who-its-for/institutional` — the audit-trigger page.
6. **Nav and footer** — five items, no CTA, no invented company details in the footer.

Out of scope for mockups: pricing, blog, customer stories, a contact form, any page requiring business facts that do not exist (§6).

**One design question Phase 29 cannot answer and hands to the design agent:** how to present a *four-column* claim table (Record / Proves / Does not prove) without it reading as a legal disclaimer. The third column is the most valuable content on the site, and it is the hardest to make feel confident rather than defensive. That is a genuine design problem and it should be solved before implementation, not during it.
