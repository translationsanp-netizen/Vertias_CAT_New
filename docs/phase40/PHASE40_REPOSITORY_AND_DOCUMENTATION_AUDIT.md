# Phase 40 — Repository and Documentation Audit

**Date:** 2026-12-16  
**Repository:** <https://github.com/translationsanp-netizen/Vertias_CAT_New>  
**Default branch:** `main`  
**Baseline commit:** `6ec220457fd851645108613e496ca95c0c3a56d5`  
**Implementation branch:** `phase40/product-first-rebuild`  
**Working rule:** preserve Phase 39 and every authenticated-application boundary; rebuild only the public frontend.

---

## 1. Repository access and baseline

`git ls-remote` succeeded without private GitHub authentication. The repository was cloned with all
remote branches, because the Phase 39 branch had previously been reported as missing.

**Phase 39 recovery: confirmed.** Remote branch
`arena/a110f0a1-vertias-cat-new` exists at commit `1340cfb` ("Implement Phase 39 public product
site"). It was merged into `main` by PR #85, and the merge commit is the current baseline
`6ec2204`. No Phase 39 work was lost, and no older implementation was substituted.

| Item | Value |
|---|---|
| Remote | `https://github.com/translationsanp-netizen/Vertias_CAT_New.git` |
| Default/current branch at clone | `main` |
| Baseline | `6ec2204` — merge of PR #85 |
| Phase 39 branch | `origin/arena/a110f0a1-vertias-cat-new` @ `1340cfb` |
| Working tree at baseline | clean |
| Phase 40 branch | `phase40/product-first-rebuild`, created from `6ec2204` |
| Public frontend | React 18 + Vite 5 + TypeScript, under `frontend/` |
| Public prerenderer | `frontend/scripts/prerender-public.mjs`, driven by `PAGE_METADATA` |
| Authenticated application | Same React tree, dynamically imported; not modified |

The remote contains 70+ historical `arena/*` branches. Only the Phase 39 branch and `main` were
relevant to this baseline; the rest are retained history, not candidates for substitution.

---

## 2. Documentation read

### 2.1 Phase 37 — Phrase research (all six read in full)

| Document | What it establishes | Used in Phase 40 |
|---|---|---|
| `PHRASE_COMPLETE_WEBSITE_INVENTORY.md` | 300+ pages, 6 hub types, five overlapping solution axes, screenshot discipline | IA and page-count discipline; no 27 near-duplicate pages invented |
| `PHRASE_PAGE_BY_PAGE_ANALYSIS.md` | Homepage, platform, TMS, CAT editor, pricing, demo, LSP, enterprise, security, about templates | Product-first hero, breadcrumbs, screenshot captions, limitation blocks |
| `PHRASE_PRODUCT_ECOSYSTEM_AND_DESIGN_SYSTEM.md` | Layered product model; evidence-first screenshot rules; one rank-1 CTA per screen | Four-layer architecture map; real screenshots only; one primary action per section |
| `VERITASCAT_VS_PHRASE_GAP_ANALYSIS.md` | VeritasCAT's real gaps: product evidence, architecture story, customer proof, conversion policy | Real captures became the spine; no fabricated proof was added |
| `VERITASCAT_PRODUCT_FIRST_WEBSITE_BLUEPRINT.md` | Proposed evidence-grade architecture, page templates, limitation-block signature | Page templates, architecture, audience routing, `/verify` |
| `VERITASCAT_REDESIGN_IMPLEMENTATION_ROADMAP.md` | Dependency order: seed → captures → components → pages; P8 conversion blocked | No conversion workflow activated; capture assets used, not regenerated |

**Key Phase 37 constraints retained:** real software or no image; no competitor comparisons; no
customer logos, testimonials, certifications, uptime or prices; LSP copy must acknowledge that TMU
competes for managed work; translator access is invitation-only; `/features/*` URLs must keep
working.

### 2.2 Phase 38 / 38.1 — Product evidence and visual review

| Document | What it establishes | Used in Phase 40 |
|---|---|---|
| `VERIFIED_CAPABILITY_REGISTER.md` | Class-1 evidence from a live API run; 24 formats; 5 report families; conditional signing; immutable delivery; six roles; client portal boundary | Every capability claim on the new site; "24 formats"; conditional-attestation language |
| `DEMO_DATA_SPECIFICATION.md` | Fictional Meridian tenant; deterministic narrative; no real client data | Captions say demonstration data; no real names implied |
| `PHASE38_CAPTURE_REPORT.md` | What was captured, what was empty, what was not captured | C14/C15/C11 not used as proof; C05/C09/C17 lead |
| `PRODUCT_CAPTURE_MANIFEST.md` | Routes, viewports, qualifiers, never-capture rules | Caption requirements and synthetic-data disclosure |
| `PRODUCT_SHOWCASE_DESIGN_SPECIFICATION.md` | CaptureBlock, RecordBlock, LimitationBlock, architecture diagram, page placement | Reusable evidence components and mandatory limitation blocks |
| `WEBSITE_IMPLEMENTATION_PLAN.md` | Public routes must not reuse application paths; W0 decisions; W6 blocked | `/library` rather than `/resources`; no form, registration, payment |
| `review/ASSESSMENT.md` | C05 best lead image; C17 most differentiated; C09 most improved; C10 persuasive; C14/C15 do not publish; R04/R05 incomplete | Visual hierarchy and withheld assets |
| `review/VISUAL_REVIEW_INDEX.md` | Per-capture grade, route, role, caution and placement | Reused the approved B/A captures; no C/D states |

**Assets actually inspected:** C01, C03, C05, C06, C08, C09, C10, C12, C17, E01, E02. The recording
files were not embedded in the public site because the review classifies all six as short or
incomplete; static captures carry the argument instead.

### 2.3 Phase 39 — Existing public implementation

| Document / artifact | What it establishes | Phase 40 disposition |
|---|---|---|
| `PHASE39_WEBSITE_DESIGN_PROPOSAL.md` | Control-room direction; C05 hero; `/verify`; five-product templates; shot placement | Preserved as strategic foundation; extended with product tour and architecture |
| `STAGE1_EVIDENCE_FINDINGS.md` | Signing fails before start when required without a key; E01/E02; R04/R05 limitations | `/verify` keeps the exact honest behaviour |
| Actual implementation (`HomePage`, `PlatformPage`, `CapabilityPages`, `VerifyPage`, `content.ts`, `site.css`, `product.css`) | Real Phase 39 pages, 50 public routes, 528+ tests | Read and exercised; redesigned, not discarded |

### 2.4 Phase 36 and hosting/security documents

| Document | Relevant decision |
|---|---|
| `phase36/design-system-phase36.2.md` | Token system, typography, RTL rules, cascade layers, accessibility discipline |
| `phase36/phase36.3.3-report.md` | Motion must explain; reduced-motion contract; no hidden content |
| `phase36/phase36.4-report.md` | Institutional identity; page-length and card-grid critiques; English-only UI by design |
| `phase36/phase36.5-report.md` | `/` is public; `/login` is the app; prerender and host constraints |
| `phase36/phase36.6-cloudflare-routing.md` | No catch-all; `/app` target; public paths are prerendered files |
| `frontend/docs/phase27/hosting.md` | Five static-host rules; Vercel vs Cloudflare differences |
| `frontend/docs/phase27/launch-checklist.md` | Indexing, legal, contact channel and company facts remain owner/legal blockers |
| `P0B_WP1_SESSION_AND_SECURITY_AUDIT_ARCHITECTURE.md` | Auth/session architecture is out of scope and must not be weakened |
| `phase16-signed-delivery-attestations.md` | Exact payload, conditional signing and verification model |
| Root `README.md` | Product scope, 24-format matrix, standalone architecture and test entry points |

### 2.5 Not read line-by-line

The backend OpenAPI document, every backend test, and every historical phase report were not read
in full. They were not needed to redesign the public frontend; the capability register, Phase 16
attestation report and the live route/template code were the authoritative inputs. No backend
implementation was changed.

---

## 3. Authoritative decisions

Where documents disagreed, the following order was used:

1. **The owner brief for Phase 40** — approved headline, category, three offerings and public-site mandate.
2. **Verified capability register (Phase 38)** — 24 formats, 5 report families, conditional signing, immutability.
3. **Phase 38.1 visual review** — which captures may lead, which are withheld.
4. **Phase 39 implementation** — the existing public routes, evidence components and honest copy.
5. **Phase 37 strategy** — where it does not conflict with the owner brief.

**Conflicts resolved**

| Conflict | Resolution |
|---|---|
| Phase 37 proposed "Evidence-grade translation operations / Every translation, accounted for" | The owner-approved headline is **"Translation management, built for accountable delivery."** It is used verbatim; "accountable delivery" is decomposed into four records. |
| Phase 37 cited 25 formats and 14 reports | Phase 38's live run says **24 formats** and **5 report families**. The site uses those. |
| Phase 37 proposed a `/resources` public hub | The authenticated app owns `/resources`. The public resource hub is **`/library`**, avoiding a collision. |
| Phase 37 P8 conversion form | Still blocked by owner instruction. No form, registration, payment or inquiry submission was activated. |
| Phase 38.1 withheld C11/C14/C15 | Still withheld as proof. The site does not show empty states as capabilities. |
| Phase 36.4: public UI strings English-only; RTL system support | Preserved. RTL is structural and browser-verified, with real Dari/Pashto specimens; no unapproved translation strings were invented. |
| Phase 39 navigation: Product / Who it is for / Managed services / Security / Verification / Pricing / About | Phase 40 uses the brief's product-led **Platform / Solutions / Services / Resources / Company**, with Pricing and Sign in as utilities. Every new route is real. |

---

## 4. Evidence boundaries that govern the rebuild

- Signing is **conditional**: no key means unsigned and disclosed; policy=required without a key
  refuses startup. The site never says "every delivery is signed".
- Attestation proves bytes and origin, **not** translation accuracy, legal certification or factual
  correctness.
- C11/C14/C15 are empty states and are not published as proof.
- R04/R05 do not show the completed loop and are not embedded.
- No customer logos, testimonials, awards, certifications, uptime, SLAs, prices or platform-user
  counts were added.
- The 2,000+ figure describes TMU's professional network, never platform users. The page does not
  cite it as a platform metric.

---

## 5. Baseline public inventory

Phase 39 shipped **50** public paths. Phase 40 adds two real hubs:

- `/solutions` — audience overview.
- `/library` — resource/evidence library with product demonstrations and a capability register.

The final inventory is **52** paths. All are prerendered from `PAGE_METADATA`; no application path
was added to the public namespace.
