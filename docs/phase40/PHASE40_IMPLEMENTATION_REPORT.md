# Phase 40 — Product-First Public Website

**Implementation report**  
**Date:** 2026-12-16  
**Repository:** `translationsanp-netizen/Vertias_CAT_New`  
**Starting branch:** `main` @ `6ec220457fd851645108613e496ca95c0c3a56d5` (merge of PR #85)  
**Implementation branch:** `phase40/product-first-rebuild`  
**Phase 39 status:** recovered — `arena/a110f0a1-vertias-cat-new` @ `1340cfb`, merged in PR #85.  
**Deployment:** none. No merge, no push to production, no Cloudflare/DNS/hosting change.

---

## 1. What was delivered

The public VeritasCAT site was rebuilt as a product-led enterprise software website while preserving
the authenticated application, all existing public URLs, and the Phase 37–39 evidence rules.

The homepage now leads with the approved category and headline, the real CAT editor, and an
interactive five-chapter product tour. The platform has a four-layer architecture story and nine
capability records. Solutions, managed services, verification, security and the resource library are
real pages with distinct jobs. Every screenshot is the running application on the fictional Meridian
demonstration tenant; every capability page carries a limitation block.

**Key outcomes**

- Approved headline: **“Translation management, built for accountable delivery.”**
- Category stated in the first viewport: **Enterprise CAT & translation management**.
- Real C05 editor in the hero, C09 review, C10 QA and C17 signed handover in the narrative.
- Product-first navigation: **Platform · Solutions · Services · Resources · Company**.
- Two new public hubs: `/solutions` and `/library`.
- **52 prerendered public routes**, up from 50.
- **545 tests passing**, 3 skipped; typecheck and production build clean.
- Zero horizontal overflow at 1920, 1440, 1024, 768, 390, 375 and 320 px across audited routes.
- Zero contrast failures and zero missing alt attributes in the computed browser audit.
- Real WebP captures with PNG fallback; homepage image transfer **492 KB** (under the 900 KB target).

---

## 2. Pages created or redesigned

| Route | Change |
|---|---|
| `/` | Rebuilt: dark product hero, evidence ledger, interactive product tour, architecture map, review/QA/delivery chapters, language specimen, three distinct offerings, institutional close |
| `/platform` | Rebuilt: C01 hero, four-layer architecture, nine-capability index with evidence IDs, shared-record section, delivery integrity |
| `/platform/*` (9 pages) | New shared capability template: dark record header, page metadata, sticky contents, numbered chapters, capability register, **mandatory limitation block**, related capabilities |
| `/solutions` | New audience hub: LSP, enterprise team, individual translator and institution, with the same record shown under different boundaries |
| `/solutions/lsp`, `/solutions/enterprise` | Retained content; real captures replace synthetic previews; dark page hero and shared design system |
| `/roles/translators` | Rebuilt: access-model panel, C06 queue, C05 editor, recorded-delivery boundary and honest no-registration limitation |
| `/solutions/institutions` | Rebuilt: verifiable-delivery narrative, C17 attestation, C09 approval, four-step recipient check and limitation block |
| `/library` | New resource hub: product demonstrations, eight-row capability register, verification and security documentation; no invented whitepaper, customer story or badge |
| `/verify` | Rebuilt as a documentation page: dark hero, four-step chain, sticky contents, exact signed payload, conditional signing, immutability, what verification does **not** prove |
| `/security` | Dark assurance header, absence statement, access-control ledger, integrity ledger, disclosure route |
| `/services` | New managed-service hero panel; service list and industries converted from card walls to editorial indexes; process and CTA retained |
| `/services/*` | Shared hero updated with managed-operation panel; no product screenshots in managed-service pages |
| `/pricing`, `/commercial`, `/enterprise-solutions` | Retained structure and no-price/no-form rules; aligned to the new header, type and surface system |
| `/about`, `/contact`, `/integrations` | Dark page header plus factual aside panel; contact remains form-free |
| `/features/*` | Retained as working legacy URLs; synthetic preview panels replaced with real captures |
| Header/footer | New five-part mega-navigation; Resources/Company groups; Pricing and Sign in utilities; larger footer information architecture |
| Social image | Rebuilt at 1200×630 with the approved headline and real editor; 103 KB JPEG |

---

## 3. Product evidence and honesty rules

**Assets used**

| Capture | Use |
|---|---|
| C05 translation workspace | Homepage hero, product tour, translator/editor pages, translation production |
| C09 review queue | Homepage review chapter, tour, institutions, LSP/enterprise |
| C10 quality assurance | Homepage quality chapter, tour, quality page |
| C17 signed handover | Homepage delivery chapter, tour, platform, institutions, library, delivery page |
| C01 operations dashboard | Platform hero, solutions hub, tour |
| C03 workflow states | Platform shared-record section, workflow page |
| C06 translator queue | Translator page, translation production |
| C08 terminology | Terminology page, legacy feature page |
| C12 reporting | Reporting page, enterprise solution |
| E01 no signing authority / E02 immutability refusal | `/verify` and delivery evidence |

**Withheld**

- C11 (linguistic quality) — every figure was zero; not used as proof.
- C14 (workflow templates) and C15 (SLA escalations) — empty states.
- R04/R05 recordings — the review says they do not complete the action; no recording was embedded.
- No fabricated UI, generated screenshot, customer logo, testimonial, certification, price, SLA,
  uptime, market claim or platform-user count.

Every product image carries descriptive alt text, the route and role, and the text qualifier
“Screenshot of the running application · fictional demonstration data.” WebP is served first, PNG is
the fallback.

---

## 4. Design system and implementation

**New and modified frontend files**

- New components: `home/ProductTour.tsx`, `home/ArchitectureMap.tsx`, `product/ProductPlate.tsx`.
- New pages: `pages/SolutionsOverview.tsx`, `pages/LibraryPage.tsx`.
- New stylesheet: `public/phase40.css` (loaded after the Phase 36 system and Phase 39 product CSS).
- Rebuilt pages: `HomePage`, `PlatformPage`, `CapabilityPages` template, `AudiencePages`,
  `VerifyPage`.
- Updated shell/content: `PublicShell`, `PublicSite`, `content.ts`, SEO image path, Trust/Services/
  Content page templates.
- New tests: `phase40_public_experience.test.tsx`.
- Updated tests for the new navigation labels, 52-route inventory, and HTML-vs-text heading checks.

**System decisions**

- Existing Sora / Instrument Sans / Newsreader / Noto Sans Arabic stack retained.
- Navy `#183852` family, cyan `#06BEEF`, white and cool neutral surfaces retained and extended.
- Shared spacing, typographic scale, borders, surfaces, shadows and motion curves.
- Fixed product evidence components; all new page styles are scoped under `.vc-public`.
- All directional layout uses logical properties. A real RTL browser pass was run at 1440 px with
  `dir="rtl"`; Arabic/Dari specimens keep raised leading, no letter-spacing and LTR isolation for
  Latin identifiers.
- Public UI strings remain English, consistent with the Phase 36.4 decision. No unapproved Dari or
  Pashto marketing translations were invented.

---

## 5. Interaction and motion

- **Product tour:** a real five-tab tablist (Project control → Translate → Review → Quality →
  Deliver), each tab showing the actual capture, with arrow/Home/End keyboard support and
  `aria-selected`, `aria-controls` and a focusable panel.
- Hero and evidence plates use a restrained window frame and two explanatory labels; labels describe
  visible content rather than replacing it.
- Motion is limited to a one-shot hero entrance and a 300 ms tab-panel transition. No parallax, no
  scroll-jacking, no looping animation and no auto-advancing carousel.
- `prefers-reduced-motion: reduce` reduces animation to 0.01 ms; computed check shows opacity 1,
  transform none, and no hidden content.
- No new animation dependency. `package.json` dependencies are unchanged.

---

## 6. Verification

### 6.1 Typecheck and build

| Gate | Result |
|---|---|
| `npx tsc --noEmit` | clean |
| `npm run build` | clean |
| Prerender | **52 pages**, `robots.txt`; sitemap skipped because no public origin is configured |
| Public JS | 288.80 kB raw / 71.14 kB gzip + React vendor 141.83 kB / 45.44 kB gzip |
| Public CSS | 385.80 kB raw / 60.25 kB gzip |
| Indexing | still fail-closed (`noindex, nofollow`) |

### 6.2 Tests

```
Test Files  42 passed | 1 skipped (43)
Tests       545 passed | 3 skipped (548)
```

The test suite includes public route integrity, no-API-on-public-routes, one H1 per page, metadata,
navigation keyboard operation, old `/features/*` routes, form absence, the Phase 40 tour keyboard
contract, the 52-route inventory, capability-register rows, and reduced-motion/RTL CSS guards. One
unrelated CAT-editor test is occasionally slow in a cold environment; it passes when run alone and
passed in the final full run.

### 6.3 Browser audit (Chromium, production build)

| Gate | Result |
|---|---|
| Horizontal overflow | **0** at 1920 / 1440 / 1024 / 768 / 390 / 375 / 320 across `/`, `/platform`, `/platform/review`, `/solutions`, `/library`, `/verify`, `/security`, `/services`, `/pricing` and the wider route set |
| Console errors | **0** across the audited pages |
| One H1 per public route | pass |
| Missing image alt | **0** |
| Computed text/background contrast | **0 failures** on 9 audited routes (239 checks on `/`; 41–150 checks on each other page) |
| Reduced motion | opacity 1, transform none, no hidden content; animations reduced to 0.01 ms |
| RTL | 1440 px `dir="rtl"`: no overflow, right alignment, zero letter-spacing on headings |
| Homepage image transfer | **492 KB** (six images including the brand logo); all capture payloads are WebP |
| Page heights | 11,081 px @1440 · 13,194 @768 · 15,708 @390 · 17,066 @320 |

**Screenshots**

| File | Shows |
|---|---|
| [`screens/home-hero-1440.png`](screens/home-hero-1440.png) | First viewport: category, approved headline, real editor |
| [`screens/home-full-1440.png`](screens/home-full-1440.png) | Entire desktop homepage |
| [`screens/home-hero-390.png`](screens/home-hero-390.png) | Mobile first viewport |
| [`screens/home-full-390.png`](screens/home-full-390.png) | Entire mobile homepage |
| [`screens/home-tablet-768.png`](screens/home-tablet-768.png) | Tablet recomposition |
| [`screens/platform-1440.png`](screens/platform-1440.png) | Platform hero and architecture entry |
| [`screens/capability-review-1440.png`](screens/capability-review-1440.png) | Capability template with evidence and limitations |
| [`screens/verify-1440.png`](screens/verify-1440.png) | Verification documentation page |
| [`screens/library-1440.png`](screens/library-1440.png) | Resource library |
| [`screens/solutions-1440.png`](screens/solutions-1440.png) | Audience hub |
| [`screens/services-1440.png`](screens/services-1440.png) | Managed services |
| [`screens/security-1440.png`](screens/security-1440.png) | Security and absence statement |

---

## 7. Preserved boundaries

- `/` remains public; `/login` remains the application; protected dashboard, SSO, API calls,
  authentication and authorization were not modified.
- Public routes make no API requests; `AuthProvider` is not mounted on public pages.
- `_redirects` was not changed. The new `/library` and `/solutions` routes are prerendered files, not
  application rewrites.
- No public registration, payment, subscription, quotation or inquiry form was activated.
- No production database, storage, secrets, DNS, Cloudflare or hosting configuration was touched.
- No backend code was modified in Phase 40.
- Phase 39 assets, content and test coverage were retained; existing tests were updated only where
  the navigation structure or rendered markup changed, with the same properties still asserted.

---

## 8. Known limitations

1. **No deployment or merge.** The work exists on `phase40/product-first-rebuild`; it has not been
   pushed, merged or deployed. Production verification is therefore local.
2. **Public UI is English-only.** The site is structurally RTL-capable and shows real Dari/Pashto
   content, but no approved Dari or Pashto translation of the marketing chrome exists. Unapproved
   machine or ad-hoc translation was not invented.
3. **No managed-service form/contact channel.** The owner/legal blockers in
   `frontend/docs/phase27/launch-checklist.md` remain. `/contact` and `/services/inquiry` state this
   explicitly.
4. **No recording embeds.** R04/R05 are incomplete according to the Phase 38.1 review; the static
   captures and product tour carry the demonstration instead.
5. **C11, C14 and C15 remain withheld** because the demonstration data does not populate those
   surfaces.
6. **Identity federation, SCIM and webhooks remain configuration-gated and are not demonstrated
   live**; the site describes them as available on configuration rather than as verified public
   workflows.
7. **No certification, uptime, price, customer reference or benchmark** is published.
8. **Screens are demo data.** Every capture is from the fictional Meridian tenant, not a client
   engagement.
9. **The legacy `/features/*` pages remain reachable** for URL compatibility and were de-linked from
   the primary navigation; their synthetic previews were replaced with real captures.

---

## 9. Next owner decisions

- Review the homepage and platform screenshots in `docs/phase40/screens/`.
- Decide whether to merge `phase40/product-first-rebuild` and request a preview deployment.
- Approve the contact channel, legal notices and indexing before launch.
- Decide whether to authorize Dari and Pashto public translations, or keep the public chrome
  English-only with the existing bilingual product content.
- Approve any future managed-service inquiry endpoint before a form is added.

**No merge, push, DNS, Cloudflare, hosting or production-data action was taken.**
