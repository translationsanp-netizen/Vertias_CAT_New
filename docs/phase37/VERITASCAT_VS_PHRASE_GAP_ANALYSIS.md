# VERITASCAT_VS_PHRASE_GAP_ANALYSIS.md

**Deliverable 4 of 6 — Phase 37**

Two evidence bases, both verified for this document:

- **Phrase** — 12 pages read on 27 Oct 2026 (see `PHRASE_COMPLETE_WEBSITE_INVENTORY.md`).
- **VeritasCAT** — this repository at `d14383a`, plus `docs/market-research/04-veritascat-capability-evidence.md`
  (the capability register, verified against code and 2,489 backend test functions), plus the live
  route inventory in `frontend/src/public/content.ts`.

**Rule applied throughout:** a capability is credited to VeritasCAT only where the repository
proves it. Marketing copy and code comments are not evidence. Where Phrase's own claim cannot be
verified from outside, it is marked as a claim.

---

## 1. The comparison table

| Dimension | Phrase | VeritasCAT (today) | Required improvement | Size |
|---|---|---|---|---|
| **Homepage proposition** | "The world's leading **Language Intelligence Platform**" — a category Phrase defined and owns. Sub-line names three verbs: automate, manage, deliver. | "**Language work, held to institutional standard.**" — accurate, distinctive, but **institutional rather than product**. A visitor cannot tell what software they would buy. | Keep the institutional line as a *secondary* claim; lead with a product category. **Biggest single copy decision in the rebuild.** | **Critical** |
| **Product showcase** | 1 whole section on the homepage, then a screenshot in almost every block of `/platform/`, `/platform/tms/`, `/cat-editor/`, `/roles/*`, `/solutions/*`. Screenshots carry descriptive captions. | **One** product illustration (`ShowcaseStage`), a hand-built HTML/CSS reconstruction of the workspace with explicit `Synthetic data · illustration` labels. Appears twice (hero crop + platform). Nowhere else. | Real captures of the actual application, one per capability page, captioned. The current figure is honest but reads as *mockup*, which undercuts the product. | **Critical** |
| **Product demonstrations** | Screenshots + an Orchestrator visual builder capture + MCP public repo + Atlas UI. No video on marketing pages that I could observe. | None. The prototype route (`/home/prototype`) contains an animated workspace sequence, but it is unlinked and explicitly a review artefact. | Short screen recordings (10–20 s, muted, reduced-motion aware) for editor, TM, workflow, delivery. Plus a "try the interface" demo path. | **Large** |
| **Navigation** | Mega-menu, 6 top-level hubs, up to 27 children in Solutions. Breadcrumbs three deep. Persistent demo CTA. | 6 top-level items, **2 mega-menus with 8 children each**, flat otherwise. No breadcrumbs on the homepage-level pages. | Restructure to Platform / Solutions / Industries / Resources / Company, with product children under Platform. Breadcrumbs on every sub-page. | **Large** |
| **Product architecture** | Three-layer model + four-stage "compounding" model, each product positioned inside one. | **No model at all.** Seven movements of the homepage describe the platform as "one environment for translation, review, terminology, quality and delivery" — a list, not an architecture. | Publish a VeritasCAT architecture diagram: production / memory & terminology / quality & evidence / delivery & identity. Every capability page slots into it. | **Critical** |
| **Feature pages** | 2 dedicated feature pages (`cat-editor`, `strings-editor`) + capability pages for AI, Orchestrator, Analytics, MCP, Atlas, QPS, Custom AI. Template: claim → screenshot → 3 benefits → numbers → icon cards → trust → CTA. | **6 feature pages** (`cat-editor`, `translation-memory`, `terminology`, `quality`, `workflow`, `delivery-reporting`) — *more than Phrase*, on the same route depth. But: no screenshots, no numbers, no numbers band, and they sit under a nav group labelled **"Resources"**, which misfiles product documentation as content marketing. | Rebuild the 6 existing feature pages on the screenshot template. Rename the nav group to **Platform**. Add pages for the capabilities we have and do not advertise: reports, delivery attestation, API platform, identity. | **Large** |
| **Solutions pages** | 27 pages on **five axes** (outcome, content type, format, buyer, mechanism), plus 12 role pages and 6 industry pages. | 4 solution-ish pages: `/solutions/lsp`, `/solutions/enterprise`, `/enterprise-solutions`, `/industries`. **No role pages at all.** | Add role pages — especially **translator** and **LSP** — and outcome pages (speed, cost, risk/compliance). Do not build 27; build the 8 that match our real segments. | **Medium** |
| **Customer evidence** | Logo wall (15 logos, 7 clickable), 100+ case studies, 5-quote carousel, G2/Nimdzi/TrustRadius badges, Forrester Wave, TEI study. | **None, and cannot be fabricated.** No customers, no logos, no testimonials, no analyst recognition, no certifications. Currently handled by *not* claiming any — which is correct but leaves the trust section empty. | Replace peer proof with **institutional proof**: ANP's notarial standing, TMU's 2,000+ linguist professional network (as a network, never as platform users), the signed delivery attestation (verifiable by the client), and a published capability register that states what we do *not* do. | **Critical** |
| **Pricing presentation** | 3 plan tiers × 3 segment tabs, 1 visible price, 4 currencies, **6 comparison tables (~60 rows)**, every CTA "Get in touch". 14-day trial. | 39 public routes including `/pricing`, which describes *how subscription scope is assessed* — deliberately no numbers, no tiers, no forms. Correct given no commercial approval. | Keep no-published-price until approved, but add the **structure**: named tiers, what each includes, the comparison table format, and an honest "pricing is discussed in a scoping conversation". | **Medium** |
| **Trust and security** | 17-section security statement, ISO 27001 + SOC 2 Type II + GDPR + PCI, Trust Center behind NDA, RTO/RPO, monthly pen tests, sub-processor list. Repeated as a component on 8+ pages. | `/security` page exists and truthfully states the absences. Product enforces: 6 roles, DB-level tenant scoping, TOTP MFA, revocable sessions, OIDC SSO (config-gated), SCIM 2.0, scoped API keys, signed webhooks, **signed delivery attestations**. **No certifications of any kind.** | Rebuild `/security` around **what the software actually enforces** + a named, honest absence statement. Do not imitate a certification page. The attestation capability is a genuine, unusual, verifiable trust claim — lead with it. | **Large** |
| **Conversion experience** | One verb ("demo") in 5 positions; form captures role, company size, country, UTM, button_id; scheduling promised inline. | `/contact` + `/login`. No demo request, no trial, no form — by owner instruction (do not activate commercial workflows). | Define the conversion ladder **without activating it**: what the flow will be, what the form will capture, what is measured. Implement only after explicit approval. | **Blocked** |
| **Visual identity** | Dark navy/violet gradient brand, huge two-tone H1s, alternating full-bleed bands, photography for people, 3D abstraction for strategy, screenshots for product. | Warm paper + navy ink, editorial serif/sans pairing, custom abstract artwork plates (`/art/*`, 6 originals), restrained rules and ledgers. **Genuinely distinctive** and better suited to an institution than a gradient SaaS look. | Keep the identity. **Replace the artwork in product sections with product.** The artwork should carry institutional/editorial moments, not the platform argument. | **Medium** |
| **Animation and interactions** | Tabs, carousels, accordion FAQ. Functional, not cinematic. | Hero veil, scroll-linked workflow line, tablist with arrow-key support, reduced-motion honoured, reveal-on-scroll — visually verified in Phase 36.5. | Roughly at parity, and ahead on reduced-motion discipline. Do not add cinematic motion; add **screen recordings**. | **Small** |
| **Mobile experience** | Not verifiable (no browser). Structure implies stacked blocks. | Verified: 0 px horizontal overflow at 1920/1440/768/390/375/320, 0 console errors, 0 contrast failures at 1440 and 390. Heights 9,601 → 15,833 px. | Maintain. Mobile is currently a **strength**, not a gap. | **None** |

---

## 2. Where VeritasCAT is genuinely ahead

Stated because a gap analysis that only lists deficits is not honest.

1. **Mobile and accessibility discipline.** Phase 36.5 measured zero overflow at six widths, zero
   console errors, zero contrast failures, correct tablist keyboard behaviour, and zero hidden
   content under reduced motion. Phrase's equivalent could not be verified at all.
2. **Honesty architecture.** Every synthetic object on the site is labelled (`Synthetic data ·
   illustration`), the interface figure is `role="img"` with an aria-label, `/2,000+/` never
   appears, and no certification is implied. Phrase's site makes claims (99.9% uptime, 200K+
   translators, "highest-ranked translation management system on the market\*") that a reader
   cannot verify on the page. Ours can be audited.
3. **A real institutional foundation.** ANP's notarial standing and TMU's accountable operating unit
   is a *stronger* provenance story than "founded 2010, acquired 2021". Phrase's `/about/` has to
   work hard to make an acquisition history sound like a mission. Ours does not.
4. **Capability honesty as a feature.** The capability register distinguishes A/B/C/D/E classes and
   forbids advertising D and E. This is a genuine differentiator in a market where competitors
   claim 100+ formats and 30+ engines without publication.
5. **Signed, client-verifiable delivery attestation.** Present in code (`delivery_attestation_service.py`),
   with a public key endpoint. **No competitor in the Phase 36 market research described this.**
   It is currently presented nowhere on the website.

---

## 3. Where the gap is structural, not cosmetic

Five gaps cannot be closed by better copy or better CSS.

### G1 — We cannot demonstrate the product, because we have never captured it

Phrase's entire marketing system depends on one asset type we do not have: **real screenshots of the
running application**. Our substitute is a hand-built HTML reconstruction. It is well made, honest,
and it still reads as a mockup — because it *is* one.

Closing this requires work in the product, not the website: a seeded demo organisation, deterministic
synthetic project data, and a capture session at fixed viewports. Nothing about the marketing
decision can proceed until those captures exist.

### G2 — We have no architecture story

Phrase can say "three layers, four stages" because its suite is genuinely layered. VeritasCAT has
a real architecture — production, memory/terminology, quality/evidence, delivery/identity — but it
has never been drawn or named. Without it, our seven homepage movements read as seven topics.

### G3 — Our services business blocks Phrase's best LSP argument

Phrase's most effective LSP paragraph is that they have **no competing services business**. TMU
*is* a services business. We cannot promise LSPs that we will not compete with them, and any copy
implying otherwise would be false.

This is not a copy problem to be worked around. It is a positioning constraint that must be
answered honestly — most plausibly by selling the *institutional* LSP the opposite proposition:
"we run the reference implementation of the work you are being asked to certify", and by being
explicit that TMU competes for managed work while the platform is vendor-neutral in operation.

### G4 — No customer evidence exists, and inventing it is not an option

Trust on Phrase is carried by logos, case studies, analyst reports and certifications. We have none
of those and may not manufacture them. The trust section must be rebuilt from three honest sources:
institutional provenance, verifiable technical mechanisms (attestation, tenancy, MFA), and a
published statement of what we do not claim. That is a *different* trust design, not a weaker copy
of Phrase's.

### G5 — Commercial conversion is blocked by decision, not by capability

There is no demo form, no trial, no price. That is correct per the standing instructions. But it
means the entire conversion analysis in Part 2 of this phase is **design without implementation**:
we can specify the ladder, we cannot build its endpoints.

---

## 4. What is *not* a gap (do not copy it)

| Phrase does this | VeritasCAT must not |
|---|---|
| Grades nine named competitors in a public table | Publish competitor comparisons. A small institutional vendor grading RWS is not credible and invites retaliation. A **self-audit** table (claims / limitations) is safe. |
| Publishes 200K+ users, 99.9% uptime, 24-7 support | Publish any operational metric we cannot substantiate from monitoring. |
| Shows "Case Study" links from a logo wall of Uber, AWS, Puma, Zendesk | Imply institutional or client relationships. ANP is our institution, not our customer. |
| Runs a self-serve trial and a `?button_id=` instrumented CTA on every block | Activate registration, payments or inquiry forms before owner approval. |
| Uses generic stock photography of offices and people | Depict TMU staff, offices or clients in stock imagery. Established constraint from Phase 36.5. |
| Names a category ("Language Intelligence Platform") that implies AI capability we have at class **B** | Claim AI leadership. Our MT gateway is implemented but *providers are configured, not bundled* (X2, class B). |
| 27 overlapping solution pages for SEO | Build 27 near-duplicate pages without the search programme to support them. Eight real ones first. |

---

## 5. The one-sentence verdict

**VeritasCAT has a better-designed site than it can currently earn** — the craft (responsive,
accessible, honest, typographically distinctive) is at a higher standard than Phrase's on the axes
that can be measured, while the *product evidence* Phrase relies on — captured software, an
architecture model, peer proof, and a conversion path — is almost entirely absent, and cannot be
fabricated.

The rebuild therefore has one job: **make the software visible, and make the institutional
difference the reason it is credible — without borrowing a single claim we cannot defend.**
