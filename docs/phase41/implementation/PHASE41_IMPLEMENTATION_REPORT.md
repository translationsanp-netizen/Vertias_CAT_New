# Phase 41 — Implementation Report

**Implementation branch:** `phase41/phrase-inspired-public-rebuild`  
**Research commit:** `7443259` (Phrase study + blueprint)  
**Implementation commit:** `8b21298480426682612026d64510dc85c140d9a1`  
**Draft PR:** <https://github.com/translationsanp-netizen/Vertias_CAT_New/pull/87>  
**Cloudflare preview:** <https://a94dd1a0.tmu-cat-staging-frontend.pages.dev>  
**Branch preview:** <https://phase41-phrase-inspired-publ.tmu-cat-staging-frontend.pages.dev>  
**Base:** `main` at `6ec2204` (Phase 39 merge). Phase 40 remains on its own branch/PR #86.  
**Deployment:** Cloudflare Pages preview only. No merge, no production deployment, no DNS/hosting change.

---

## 1. What was delivered

A Phrase-inspired rebuild of the VeritasCAT public site under the **Institutional Signal** visual
system:

- A floating eight-part navigation capsule with grouped mega panels.
- A light five-column footer with a legal strip.
- A new 1,320 px canvas, 92 px homepage display scale and 24–40 px bands.
- A product-led homepage with a large C05 stage, mechanism rail, five-chapter product tour,
  review/quality control band, delivery evidence, audience routes, Beyond-the-file cards, evidence
  band, RTL/institution section, three offerings, resource rail and cyan close.
- A rebuilt platform hub with a four-layer architecture map and a live capability explorer.
- A rebuilt capability template across all nine capability pages.
- Rebuilt solutions, audience, use-case and resource-library pages.
- New pages: `/platform/file-formats`, `/solutions/document-translation`,
  `/solutions/software-localization`, `/solutions/official-documents`,
  `/solutions/quality-and-review`, `/product-tour`, `/library/faq`, `/developers`.
- Phase 24 browser harness corrected to enter at `/login` while `/` remains the public homepage.
- 60 prerendered public routes.

The Phase 40 product evidence, honest copy, limitations and public/application boundary are
preserved.

---

## 2. Design system

`frontend/src/public/phase41.css` adds the Phase 41 system after the Phase 36/39/40 styles:

- Canvas `#f6f7f4`, near-black `#071018`, navy `#183852`, cyan `#06BEEF`, cool blue and capability
  fields (production, assets, control, evidence, assurance).
- Sora display / Newsreader italic emphasis / Instrument Sans / Noto Sans Arabic.
- 92 px hero clamp, 54 px section heading, 760 px reading measure, 1,360 px shell / 1,320 px content.
- Floating nav capsule, grouped mega panels, mobile full-screen accordion.
- Shared primitives in `src/public/phase41/UI.tsx`: buttons, eyebrows, section heads, evidence
  plates, FAQ, CTA band, mechanism rail.
- Architecture and capability explorer in `src/public/phase41/`.
- Transform-only entry motion, tab/panel transitions and hover states; no opacity-zero content.

---

## 3. Route inventory

60 prerendered paths. New canonical paths:

```
/platform/file-formats
/solutions/document-translation
/solutions/software-localization
/solutions/official-documents
/solutions/quality-and-review
/product-tour
/library/faq
/developers
```

Existing routes retained: `/`, `/home`, `/platform` + nine capabilities, `/solutions` + audiences,
`/roles/translators`, `/industries` + eight, `/services` + process/inquiry/six service pages,
`/enterprise-solutions`, `/pricing`, `/commercial`, `/security`, `/verify`, `/library`, `/about`,
`/contact`, `/integrations`, `/features/*`, `/legal/*`, `/home/prototype`.

No public route was added under `/resources` because that namespace belongs to the authenticated
application.

---

## 4. Verification

### Build and tests

| Gate | Result |
|---|---|
| `npx tsc --noEmit` | clean |
| `npm run build` | clean |
| Prerender | **60 pages** |
| Frontend suite | **537 passed / 3 skipped** |
| Public JS | 318.38 kB raw / 79.25 kB gzip + React vendor 141.83 kB / 45.44 kB gzip |
| CSS | 472.00 kB raw / 72.09 kB gzip |
| Indexing | still fail-closed (`noindex`, no origin) |

### GitHub checks on PR #87

All checks passed, including:

- `Frontend Typecheck, Tests & Production Build`
- `Backend MT Gateway Suites & Full Suite (incl. PostgreSQL 16.2)`
- `Phase 24 Real Chromium — SSO, cookies, same-site & real product` — **26 browser tests pass** after
  the `/login` harness correction.
- `Cloudflare Pages` — deploy successful.
- Docker IDML, LibreOffice, Tesseract OCR checks.

### Browser audit of the production build

- **60 routes × 7 widths** (1920, 1440, 1024, 768, 390, 375, 320): **0 horizontal overflow**,
  **0 console errors**, **0 broken internal links**.
- **Contrast:** 0 failures at 1440 across 16 audited routes (307 checks on `/`, 59–194 on others);
  0 failures at 390 across the same 16 routes.
- **Images:** 0 missing alt attributes on audited pages.
- **Reduced motion:** opacity 1, transform none, animation duration 0.01 ms on hero/tour.
- **RTL:** at 1440 and 390, headings align right with letter-spacing normal; no overflow; `dir=rtl`
  screenshot captured.
- **Deployed preview:** 0 `/api/` requests, 0 console errors, 0 4xx/5xx responses during capture.

---

## 5. Screenshots

Deployed-preview files: [`screens/deployed/`](screens/deployed/)

- Homepage desktop/mobile/tablet, hero and full length.
- Open and closed navigation, mobile menu.
- Platform hub, capability page, solutions, LSP, services, pricing, verification, security, library,
  developers, product tour, FAQ, document-translation use case.
- RTL language section and full-page RTL homepage.
- Side-by-side Phrase vs VeritasCAT review: [`screens/side-by-side-review.webp`](screens/side-by-side-review.webp)
  and [`SIDE_BY_SIDE_VISUAL_REVIEW.md`](SIDE_BY_SIDE_VISUAL_REVIEW.md).

---

## 6. Preserved boundaries

- `/` remains the public homepage; `/login` remains the authenticated application entry.
- No change to AuthContext, RequireAuth, login, SSO, API client, protected routes or redirects.
- No public API initialization or `/api/v1/auth/me` call on public pages.
- No registration, trial, payment, subscription, inquiry form or external workflow activated.
- No live TMU data, production database, DNS, Cloudflare settings or production deployment changed.
- No merge to `main`.

---

## 7. Known gaps

- **Pricing** is structurally honest but visually shorter than Phrase because no prices, trial or
  plan structure are approved. It explains scope and the three offerings without inventing a
  commercial model.
- **No customer logos, case studies, testimonials, certifications, uptime or analytics** — by
  design. The evidence substitutes are the capability register, product captures and verification.
- **Public UI remains English-only.** RTL layout and real Dari/Pashto specimens are supported; no
  unapproved translations were invented.
- **No contact form or demo form.** The contact page routes by intent and states the channel status.
- **No new recordings.** R04/R05 remain withheld; the product tour uses approved stills.
- **Legacy `/features/*` pages** remain for URL compatibility under the new shell; the primary
  product path is `/platform/*`.
- **Some existing Phase 33/34 content** (services, pricing, commercial, industries) keeps its
  established editorial treatment inside the new header/footer rather than receiving an entirely
  new page composition. The core product, platform, capability, solutions and trust pages are the
  fully rebuilt system.

---

## 8. Review links

- PR: <https://github.com/translationsanp-netizen/Vertias_CAT_New/pull/87>
- Code deployment preview: <https://a94dd1a0.tmu-cat-staging-frontend.pages.dev>
- Branch alias: <https://phase41-phrase-inspired-publ.tmu-cat-staging-frontend.pages.dev>
- Visual review: [`SIDE_BY_SIDE_VISUAL_REVIEW.md`](SIDE_BY_SIDE_VISUAL_REVIEW.md)

No merge is requested by this report. Await owner approval.
