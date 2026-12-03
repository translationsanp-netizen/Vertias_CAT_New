# 18 — Sources and Limitations

**Date:** 2026-12-03.

## 1. Sources

### 1.1 Competitor pages examined

All fetched **2026-12-03**. All observations refer to the state of those pages on that date; competitor sites
change frequently and nothing here should be treated as current beyond that date.

| # | Organisation | URL | What was examined |
|---|---|---|---|
| C1 | RWS | `https://www.rws.com/` | Homepage: hero claim, logo wall, tri-pillar cards, case-study grid, CTA repetition |
| C2 | RWS | `https://www.rws.com/localization/language-platforms/` | Platform page: hero, logo marquee repetition, product cards, "Why RWS?", single CTA |
| C3 | Smartcat | `https://www.smartcat.com/` | Homepage: banner, compliance badges, audience tabs, metric cards, integration grid, testimonials |
| C4 | Phrase | `https://phrase.com/` | Homepage: single CTA, bold-accent H1, logo strip, five-pillar tabbed platform section |
| C5 | DeepL | `https://www.deepl.com/en/` | Homepage: tool-selector tabs, functional hero widget, logo strips, product suite rows |
| C6 | TransPerfect | `https://www.transperfect.com/` | Homepage: hero, 4 platform tiles, 8-sector industry grid, capability list |
| C7 | Welocalize | `https://www.welocalize.com/` | Homepage: video hero, contrarian H1, inline mini-dashboard, old-way/new-way comparison, risk tiers |
| C8 | Lionbridge | `https://www.lionbridge.com/` | Homepage: mega-nav breadth (100+ links), promo cards in nav, content density |

**RWS is the primary quality reference** (per the brief). C2 was examined specifically because it is the
closest analogue to `/platform`: a single product family presented as multiple products.

### 1.2 Repository sources (verified, not summarised from memory)

| Source | Used for |
|---|---|
| `frontend/src/main.tsx` | Public/app split point |
| `frontend/src/public/PublicSite.tsx` | Route switch mechanics |
| `frontend/src/public/content.ts` | 14 routes, 8 namespaces, metadata inventory |
| `frontend/src/public/seo.ts` | Fail-closed indexing gate, canonical from env |
| `frontend/src/public/public.css` | 30 tokens, 3 breakpoints, motion baseline |
| `frontend/src/public/ProductPreview.tsx` | Existing product visuals and their labelling |
| `frontend/src/public/pages/HomePage.tsx` | Current homepage section map |
| `frontend/scripts/prerender-public.mjs` | Pre-render outputs and sitemap generation |
| `frontend/src/router.tsx` | `/` → `/dashboard` rewrite |
| `frontend/src/App.tsx` | Authenticated shell; `/login`; `AuthProvider` |
| `frontend/src/test/phase26_public_website_ui.test.tsx` | 42 public-site assertions |
| `frontend/src/test/phase27_launch_readiness.test.tsx` | 29 launch-readiness assertions |
| `docs/market-research/08-visual-design-system.md` | Phase 28 prior design strategy (input, not authority) |
| `docs/market-research/phase29/`, `phase29-1/`, `phase29-2/` | Phase 29 research packages (strategic inputs, unmerged) |

### 1.3 Phase 29 branch documentation used as strategic input

| Phase | Branch | Head SHA | PR | Used for |
|---|---|---|---|---|
| 29 | `phase29-market-validation` | `bc52b8e` | #71 | Market framing, capability gaps |
| 29.1 | `phase29-1-tender-validation` | `3fab9ca` | #72 | Procurement expectations (revision, QA, CVs), service-line evidence |
| 29.2 | `phase29-2-business-model` | `0120674` | #73 | Business model, unresolved owner decisions D1–D3 |

**This set lives in PR #70**, branch `arena/647d5234-vertias-cat-new`. The session that authored it is bound
to a single branch, so the Phase 30 documentation lands on the same branch as the (now empty) Phase 29
separation commit rather than in a new PR. #71–#73 are unaffected.

**Status: all three are open and unmerged.** Their conclusions are used as *inputs*, clearly attributed, and
their branches were not modified.

## 2. Method and its limits

### 2.1 What the competitor research actually was

`fetch_page` retrieved **text content** of eight pages. That is the entire method. Consequences:

| Limitation | Effect on conclusions |
|---|---|
| **Rendered pixels were never seen** | Composition, whitespace, type size, colour, imagery quality and motion are **inferred from structure and markup, not observed**. `03` labels each as observation vs inference. |
| **No interaction testing** | No hover, scroll, menu, tab or form behaviour was exercised. Claims about interaction are **inferences from markup**, not findings. |
| **No mobile/tablet rendering** | Responsive behaviour of competitors is **unexamined**. `03` §6 records this as unavailable. |
| **No performance measurement** | Loading speed, bundle size and CWV of competitors were **not measured**. No comparative performance claim is made anywhere. |
| **No accessibility audit** | Competitor contrast, keyboard and screen-reader behaviour were **not tested**. Zero accessibility claims about competitors. |
| **Duplicate markup skews impressions** | Logo strips appear duplicated 2–6× in the text dump (lazy-loading stubs). Repetition in text is **not** evidence of repetition in layout. |
| **Time-limited** | Single snapshot, 2026-12-03. Competitor sites change. |
| **No product testing** | **No competitor product was used, trialled, or tested.** Any statement about a competitor's product capability is a restatement of their marketing page, not verification. |
| **Marketing copy is not capability evidence** | Where a competitor claims a feature, that is recorded as *their claim*, not as a fact about their product, and never as a benchmark VeritasCAT must match. |

### 2.2 What was deliberately not done

- Did not copy any layout, wording, logo, image, icon, or visual asset.
- Did not reproduce competitor pricing comparisons.
- Did not estimate market size or growth.
- Did not conduct, simulate, or imply user interviews or buyer quotes.
- Did not register for trials, demos, or gated content.
- Did not inspect competitor source code, bundles, or design tokens.

## 3. Facts that remain owner-supplied and gated

| Item | Status | Consequence |
|---|---|---|
| **"2,000+" professional network figure** | **Owner-supplied; unverified; must be confirmed before publication** | Appears in `06` §8 (gated-variant paragraph) and `07` `/professional-network` **only as a gated placeholder**. If unconfirmed, the section publishes without the figure — the design must work either way, which is why the network section is built on *roles and model*, not a count. |
| Company legal name, registration, address | Not provided | `/legal/*` publish placeholders only; no invented entity details |
| Founding date, headcount, office locations | Not provided | No /about claims; photography policy (`15` §3) prevents implying facilities |
| Anchor/ANP relationship details | Not provided | `/about-anp` requires owner-supplied wording |
| Pricing | Not provided | `/pricing` publishes architecture with **no figures** |
| Certifications (SOC 2, ISO 27001, etc.) | **Not held / not evidenced** | **Never claimed.** The prohibition is absolute. |
| Uptime SLA | Not offered | Never claimed |
| Translation accuracy or quality percentages | No reliable internal benchmark | Never claimed; no BLEU/MQM figure appears |
| Customer logos, testimonials, case studies | None with permission | Never used |
| Integration/connector counts | Not audited | Only integration *categories* described |
| Turnaround times, language counts, capacity | Not confirmed | Service pages describe process, not capacity |

## 4. Claims the documentation deliberately refuses to make

Recorded so that a future contributor does not "helpfully" add them back:

- Any certification badge or compliance logo.
- Any customer logo wall, testimonial, quote, or case study.
- Any percentage improvement, cost saving, accuracy figure, or speed claim.
- Any customer count, revenue, growth, or market-share statement.
- Any "the world's leading", "the best", "#1", or "most advanced".
- Any competitor pricing comparison.
- Any statement that VeritasCAT offers self-service signup, online payment, or instant provisioning.
- Any claim that a capability exists because a database table, API endpoint, or admin page exists.
- Any "WCAG certified", "SOC 2 compliant", "GDPR certified" phrasing (GDPR is a legal framework, not a
  certification).
- **Any class F (future concept) demo presented as an existing capability.**

## 5. Routes specified but not necessarily built

`07` contains 24 marketing routes. Several are marked conditional or launch-pending:

| Route | Status | Condition |
|---|---|---|
| `/services/legal-and-official` | Conditional | Requires real process/credential detail from operations |
| `/services/interpretation-and-transcription` | Conditional | Requires confirmation that the service is offered |
| `/pricing` | Specified | Blocked by D6 (no figures permitted) |
| `/request-quote` | Specified | Blocked on destination decision; must not go live as a dead form |
| `/professional-network` | Specified | Blocked by D7 (figure gated) — page can ship without the figure |
| `/industries` | Specified | Content depends on which sectors are genuinely served |
| `/enterprise` | Specified | Depends on D-series; may be reduced to a section of `/platform` if content is thin |

**Rule:** a route that appears in the sitemap but is not launch-ready **must not** appear in the generated
sitemap (`14` §6) and must not be linked from nav. A 404 reached from a header link is worse than a missing
page.

## 6. Known weaknesses of this design set

Stated plainly rather than hidden:

1. **The design has not been rendered.** No mockup, wireframe image, or prototype exists — this is a written
   specification with layout descriptions and ASCII structure. `06` and `07` describe composition; they do not
   show it. Someone must build Stage 1 to see whether the type scale and spacing actually read as premium.
2. **The responsive section compositions are reasoned, not tested.** `11` is derived from known layout
   mechanics, not from a browser at 320px. Expect the mobile pricing and showcase treatments to need
   adjustment.
3. **The motion system has no reference implementation.** The 900ms hero sequence and the sticky workflow
   story are specified numerically but unproven in feel. `08` should be treated as a first draft to be tuned
   in Stage 2 against real rendering — while keeping the 12 rules fixed.
4. **No content authoring has happened.** Section copy proposals in `06` are *proposals* demonstrating tone
   and length. They are not final marketing copy, have not been reviewed by the owner, and must not be
   published unedited as approved messaging.
5. **SEO is specified but not validated.** The 24-route IA is untested against real search demand; keyword
   research was not performed and no traffic estimates are implied.
6. **No visual identity artefacts were produced** — no logo refinement, no icon set, no colour exploration
   beyond the existing tokens. The identity work here is *systemic* (scale, spacing, restraint rules), not a
   rebrand.
7. **Effort estimates are relative only.** No dates, no sprints, no cost figures.

## 7. Assumptions that could invalidate parts of this work

| Assumption | If false |
|---|---|
| `/home` remains the public homepage | Routing and all CTAs change (`14` §8 D4) |
| The existing tokens are the brand palette | `04` needs a colour re-derivation, including contrast |
| React + Vite + pre-rendering stays | `14` §4 needs revision |
| Zero third-party services approved | `13` budgets and `12` privacy posture re-open |
| The 24-route IA is acceptable | `05`/`07`/`16` all shift |
| Owner supplies the 2,000+ confirmation and pricing model | Two routes stay blocked |
| Marketing content will be authored by the owner | `06` copy proposals get published unedited — a real risk |

## 8. Traceability

| Document | Primary inputs |
|---|---|
| `02` | Repository files only |
| `03` | C1–C8 |
| `04` | Existing `public.css` tokens; `docs/market-research/08-visual-design-system.md`; contrast computation |
| `05` | `content.ts` inventory; `03` nav observations |
| `06` | `03` synthesis; `09` classification; Phase 29 positioning |
| `07` | `05` IA; `09`; Phase 29.1 procurement evidence |
| `08` | `02` motion baseline; C1–C8 (motion inferences) |
| `09` | `ProductPreview.tsx`; `HomePage.tsx` |
| `10` | `07`; `09` |
| `11`, `12`, `13` | `02` baseline; WCAG 2.2; standard budget practice |
| `14` | `main.tsx`, `PublicSite.tsx`, `seo.ts`, `prerender-public.mjs` |
| `15` | `frontend/public/brand`, `og` inventory |
| `16`, `17` | All of the above |

## 9. Maintenance note

Any future change to this set must:

1. Preserve the prohibition lists (§4) — they are not stylistic preferences.
2. Update the access date if competitor pages are re-examined.
3. Keep `05`, `07`, `16`, `17` consistent on route count.
4. Keep the token names in `04` synchronised with whatever Stage 1 actually implements.
5. Record measured results in `13`, never replace them with intentions.
