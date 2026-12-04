# Phase 34 — commercial pages, pricing architecture and conversion journeys

**Status:** implemented on a feature branch; review PR open and unmerged.
**Base:** merged Phase 33 commit `6710f4a59ab445ae1d30dba37866f2506b2507c9` on `main`.
**Attribution:** owner-approved AI-assisted implementation, using the repository owner's configured Git identity.

## 1. Business model presented

The site keeps three organisational roles distinct, as confirmed by the owner and documented in Phase 29.2:

- **Afghan Notary Public (ANP)** — the institutional foundation.
- **Translation Management Unit (TMU)** — the operating language-services business, which also develops and uses VeritasCAT.
- **VeritasCAT** — the CAT/TMS platform, used internally by TMU and offered to external organisations as subscription software.

Three commercial instruments are described, never merged into one product:

| Line | What the customer obtains | Commercial character |
|---|---|---|
| A — VeritasCAT software | Subscription access; the customer runs its own translation work | Recurring software subscription |
| B — TMU managed services | Completed translation or language projects delivered by TMU's professional network | Project quotation for defined work |
| C — Integrated enterprise | Platform scope plus contracted managed capacity | Both, defined in writing per organisation |

The owner-supplied professional network figure ("more than 2,000") remains qualified on the Phase 33 services page as independently unverified and is not presented as a platform-user count. Phase 34 adds no new numeric claims.

## 2. Pages and routes

New routes (both added to `PAGE_METADATA`, therefore prerendered, sitemap-eligible once an origin is configured, and served by the existing public router):

| Route | Purpose |
|---|---|
| `/commercial` | Commercial overview: the three offerings side by side, their customers, deliverables, engagement sequences, a structured comparison table, and per-offering detail sections. |
| `/pricing` | SaaS pricing *approach*: subscription framing, three customer levels as pricing considerations, six proposal factors, an explicit list of unpublished commercial details, and the software/services separation. |

Substantially extended existing page:

| Route | Change |
|---|---|
| `/services/process` | Added the commercial sequence (requirements → scope → quotation → agreement → execution → QA and delivery), the seven quotation factors, and links to `/pricing`. The existing eight-stage delivery journey remains. |
| `/enterprise-solutions` | Added the six integrated components, a six-step enterprise sequence, the "separate economics, one relationship" section and information-only next steps. Retains the Phase 33 three-offering overview and inquiry disclaimer. |

Modified for coherence:

- `/home` — the integrated card's dead `home#integrated` link now points to `/commercial`; the secondary hero link is a genuine same-page fragment (`#integrated`) rather than a cross-page anchor; the offerings intro links to the commercial overview; the managed-services section links to `/pricing`.
- `/services` — the "three distinct offerings" list now names the software subscription and links to `/pricing`, and links to `/commercial` for comparison.
- `/contact` — adds informational links to `/commercial` and `/services/inquiry`; no mailbox, form, response time or channel is invented.
- Header, footer, mobile menu and the no-JavaScript navigation — the Solutions disclosure becomes the commercial path (`/commercial`, `/pricing`, `/services`, `/services/process`, `/industries`, `/enterprise-solutions`, `/solutions/lsp`, `/solutions/enterprise`); the header utility link is now `Pricing → /pricing`; the footer's Solutions column adds the commercial overview, software pricing and inquiry-preparation pages.

Public route inventory grew from **35 to 37**. No application route, authentication contract or backend file changed.

## 3. SaaS pricing presentation

The page explains that VeritasCAT is commercially available through a subscription model and that the commercial proposal follows the requirement. It presents three customer levels — individual practice, team or agency, organisation — explicitly labelled "pricing considerations, not approved plan names". It lists six factors that shape a proposal (users and roles, operating model, identity and access, integration and API, quality and reporting, onboarding and support) and states that enterprise requirements are quoted, not listed.

Not published, and named as such on the page:

- subscription prices, plan names and entitlements;
- project rates, minimum charges and quotation validity periods;
- discounts, trials and promotional terms;
- the balance between software and managed-services revenue (D1);
- the contracting entity or entities (D3);
- TMU's channel position for LSP customers bidding for institutional work (D2);
- service-level commitments and response times;
- an approved public inquiry or sales channel.

No monthly or annual figure, per-seat/per-word rate, currency amount, discount, trial, plan limit, payment method, or online purchase/subscription action appears. Automated tests assert the absence of currency amounts and per-unit price phrasing on all commercial pages.

D5 (final packaging and pricing model) remains unresolved and is presented as unresolved, not as an approved structure.

## 4. Managed-services quotation journey

`/services/process` now carries the commercial sequence separately from the delivery workflow:

1. Project requirements → 2. Scope assessment → 3. Quotation → 4. Agreement → 5. Project execution → 6. QA and delivery.

Seven quotation factors are explained with the reason each matters and a short qualification: language pair, subject matter and complexity, volume and workload, service type, review and specialist requirements, delivery schedule, and file formats and project requirements. The page states that volume may be counted on a basis agreed for the project, and that no rate, minimum charge or turnaround is published in advance.

The certified/official caveat is preserved on the same page and on `/services/certified-official`: scope, authority, individual status and receiving-body acceptance are jurisdiction-specific and must be confirmed case by case. No accreditation or guaranteed acceptance is claimed.

## 5. Integrated enterprise journey

`/enterprise-solutions` explains six combinable components — VeritasCAT software, project management, human translation capacity, specialist review and QA, workflow and delivery coordination, and platform configuration — and a six-step enterprise sequence ending in delivery and review. The platform-configuration component carries an explicit qualifier that configuration scope and deployment arrangements are confirmed per engagement and that not every deployment or integration model is currently offered. A dedicated section separates subscription economics from managed-project economics and states that the contracting entity, revenue balance and LSP channel position remain owner decisions.

No custom deployment, integration, connector or enterprise service is described as already commercially available beyond what the repository's public capability pages support.

## 6. Conversion behaviour

Every commercial page operates on an informational conversion model:

- Primary actions lead to further information (`/commercial`, `/pricing`, `/platform`, `/services`, `/services/process`, `/enterprise-solutions`).
- Managed-service pages link to the existing disconnected `/services/inquiry` checklist, which was reviewed and retained: it is clear, explicitly states that no online inquiry is connected, and accepts no files, contact details or messages.
- The commercial pages state plainly that online inquiry, subscription and payment are not connected, and that no response time or availability commitment is implied.
- No form, input field, submit button, mailto address, phone number, booking link, external contact provider or API call exists on any commercial page. Tests assert the absence of form controls and network calls and check every internal link against the real route inventory.

## 7. Remaining owner decisions

| Decision | Status on the site |
|---|---|
| D1 — revenue priority between SaaS and managed services | Named as unpublished; no priority implied. |
| D2 — TMU channel position with LSP customers | Named as unpublished; LSP and managed-services pages do not resolve the conflict. |
| D3 — contracting entity or entities | Named as unpublished; integrated page says the structure is set in writing per organisation. |
| D5 — packaging and pricing model | Presented as a pricing approach only; no plans, tiers, prices or entitlements. |
| Approved monitored inquiry channel | Not available; `/services/inquiry` remains informational. |
| Legal pages (privacy, terms) | Still unpublished placeholders; Phase 34 adds no data collection that would change the privacy position. |

Network-figure approval covers the owner-supplied positioning already published on `/services`; Phase 34 did not add new numeric claims.

## 8. Verification evidence

Commands run in `frontend/` on the feature branch:

| Command | Result |
|---|---|
| `npm run typecheck` | Passed (no output beyond the command banner). |
| `npm test -- --run` | **418 passed, 3 skipped** (32 files passed, 1 skipped; the skipped tests require a live backend). Existing jsdom `window.scrollTo` warnings remain non-failing. |
| `npm run build` | Passed. Prerendered **37 public pages**, wrote `robots.txt`, skipped `sitemap.xml` (no origin), indexing disabled. Public entry JS 167.03 kB / 41.55 kB gzip; CSS 88.74 kB / 16.67 kB gzip. |
| `node scripts/prerender-public.mjs` | Covered by the build; `/commercial/index.html` and `/pricing/index.html` contain the prerendered markup and headings. |

New tests (`src/test/phase34_commercial.test.tsx`, 16 cases) cover: route/metadata/prerender for both new pages; metadata uniqueness and length limits; internal-link validity; three-offering structure and institutional relationship; absence of currency and per-unit price phrasing; pricing transparency statements; the six-step commercial sequence and seven quotation factors; integrated components and conditional qualifiers; absence of forms/inputs/fetch; navigation and keyboard reachability of `/commercial`; table semantics; public 404; app boundary (`/`, `/login` remain application routes); and responsive/reduced-motion CSS rules. Two Phase 26 expectations were updated for the new route count (37) and the reworked Solutions disclosure.

Local browser verification used the production build served through intercepted local files in Chromium — **not** a hosted deployment:

- `/commercial` at **375, 390, 768, 1024, 1440 and 1920 px**: no document-level horizontal overflow, no console errors, no `/api/` requests.
- Route sweep at 390 px across `/commercial`, `/pricing`, `/services/process`, `/enterprise-solutions`, `/services`, `/services/inquiry`, `/contact`, `/platform`, `/home`, `/services/certified-official`, `/industries`: all render with one H1, no overflow, no forms or fields.
- Header measured at 1080, 1100, 1180, 1280, 1361, 1366, 1380, 1400, 1440 and 1600 px: nav collapses below 1360 px as designed; no overflow at any width.
- Keyboard: Solutions disclosure opens with Enter, the commercial link receives a visible 3 px focus outline, and Enter navigates to `/commercial`. Mobile menu opens by keyboard, exposes the commercial link, closes on Escape and restores focus to the toggle.
- Reduced motion: `(prefers-reduced-motion: reduce)` matched, transition duration `0s`, content visible.
- JavaScript disabled: `/commercial` and `/pricing` render their headings, body content and links, with the no-JS navigation visible.
- `/commercial/unknown` returns the prerendered public 404 with its not-found copy; `/` still serves the application document (`id="root"`).
- Axe (WCAG 2.0/2.1/2.2 A and AA tags) reported **no violations** on `/commercial`, `/pricing`, `/services/process`, `/enterprise-solutions`, `/services`, `/services/inquiry` and `/contact` at 1440 px.
- A 6 px overflow found at 375/390 px on the comparison table's negative margin was traced and fixed; the table now scrolls inside a focusable, labelled region.

Limitations: this is not a full WCAG 2.2 AA conformance audit, assistive-technology test, production-host routing test, or live backend test. The application's existing `/login` SSO and authenticated routes were regression-covered by the suites only; no live sign-in was performed in Phase 34.

## 9. Security and integration boundaries

- No backend, API route, migration, dependency or lockfile change.
- No form submission, file upload, email, CRM, payment, billing, subscription activation, quotation generation, contract acceptance or account creation.
- No visitor data is collected or stored; no analytics or third-party embed was added.
- No authentication change: `/` still belongs to the application, `/login` and SSO are untouched, and no commercial page requires sign-in.
- No external service dependency; no production deployment, DNS or Cloudflare setting was changed. Feature-branch previews remain public as the owner approved.
- Indexing remains disabled: `robots.txt` disallows `/` and every page emits `noindex, nofollow` in this build.

## 10. Known limitations and Phase 35 recommendations

1. **Pricing remains a structure, not a price.** Publishing actual packaging requires D5 and a validated cost model. Phase 35 should not publish figures without that decision.
2. **No conversion channel exists.** Until an owner-approved monitored channel and privacy basis exist, all journeys terminate in information. A future phase must define channel ownership, response commitment and data handling before connecting any request path.
3. **Legal pages are still placeholders.** A privacy notice covering any future inquiry channel, and the terms for SaaS and services, are prerequisites for launch.
4. **D1/D2/D3 are visible gaps.** The site is honest about them, but sales conversations will need written positions, particularly the LSP channel-conflict answer.
5. **Deployment model language is deliberately narrow.** Self-hosted, private deployment and custom integration options should only be described once product and commercial decisions exist.
6. **Further verification:** a full assistive-technology and WCAG 2.2 AA audit, live-host rewrite checks on the connected Cloudflare project, and legal review of certification and jurisdiction wording remain outstanding.
