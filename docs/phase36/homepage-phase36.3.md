# Phase 36.3 — Homepage Redesign

**Branch:** `arena/cb5b4ffa-vertias-cat-new` · **Base:** `8269926` (main, includes Phase 36.2)
**Commit:** `2bdbf94213db859557495e9570b39cc4e52ae721` — homepage code landed in `799f46a`; later commits only add this report and its screenshots
**Status:** complete — homepage rebuilt and reviewed. No other route was redesigned, and nothing was merged or
deployed to production.

**Cloudflare Pages preview** — use the **branch alias**, which always serves the latest build of this branch:
`https://arena-cb5b4ffa-vertias-cat-n.tmu-cat-staging-frontend.pages.dev`
(a per-commit URL also exists and changes on every push; the alias is the one to bookmark)

The preview is *checked*, not *opened*: Cloudflare reported the deployment successful for every commit on this branch, and every
result in §7 comes from the identical local production build. The sandbox cannot reach `*.pages.dev`, so the
deployed URL has not been rendered or measured by me. Please spot-check the hero, the RTL layout and the phone
layout on that URL.

Approved direction: **A — Institutional Ledger**, carrying **B — Evidence-document storytelling** from Phase 36.1,
built on the Phase 36.2 design system and motion architecture.

---

## 1. What changed

| | Before (Phase 31 composition) | After (Phase 36.3) |
|---|---|---|
| Sections | 8, each roughly "eyebrow → h2 → 3-up cards" | **10 distinct beats**, no two sharing a shape |
| Hero | Text left, one product screenshot right | **Two-row editorial hero**: full-measure headline, then a staircase of copy → delivery record → workspace |
| Offerings | 3 equal cards | **A ruled ledger** of three rows; the integrated route is the one inverted row |
| Product | One showcase band | **Dark product stage** with a 6-cell capability grid and an offset hairline plate |
| Process | None (a 5-step strip in services) | **Process ledger**: every stage with the artefact it leaves |
| Quality | A preview beside copy | **Paper-ground spread**: document + findings card + stage chain + an explicit non-certification caveat |
| Script/RTL | Not on the homepage | **Direction specimen panel**: EN / Dari / Pashto / mixed-script, with real bidi handling |
| Services | Two paragraphs + a 5-step journey | **Editorial spread**: who does the work (role matrix) × how an engagement runs (numbered track) |
| Industries | 3-up cards | **Index list** of 8 + an enterprise aside carrying the webhook illustration |
| Foundation | 2-column text | **Institutional chain** (ANP → TMU → VeritasCAT) + two-column statement |
| Closing | Bordered box | **Full-bleed band** |
| Homepage CSS | 124 `p31-*` rules reused from the page module | **215 new rules, all `hp-`-namespaced** in one documented block |
| Tests | 448 pass / 3 skip | **471 pass / 3 skip** (+23 new homepage contract cases) |
| stylesheet | 102,587 B / 20.3 KB gzip | 143,167 B / **25.4 KB gzip** (+5.1 KB for the whole homepage) |

The stylesheet grew by 5.1 KB gzipped. That is the entire visual cost of the redesign, and it replaces the page's
dependence on the Phase 31 `<div>`-stack layout rather than adding a second one.

---

## 1a. Before / after

`docs/phase36/screens/phase363-before-after-1440.png` — both builds, same pipeline, full page at 1440.

![Before and after](screens/phase363-before-after-1440.png)

Side by side, the change is structural rather than cosmetic:

| | Before | After |
|---|---|---|
| Sections | 8 | 10 |
| `<h2>` on the page | 7 | 10 |
| Prerendered text | 7,079 characters | **12,725 characters** |
| Distinct section shapes | ~2 (text+preview, 3-up cards) | 10 |
| Hero objects | 1 screenshot | 2 layered objects + a spec strip |
| Illustrations | 3 | 4 preview frames + 2 evidence panels |
| Synthetic-data labels | 3 | 6 |
| Internal links | 88 | 106 |

The before page is competent and legible — that was never the problem. Its problem is that after the hero, every
band is the same band: eyebrow, heading, and either a three-up card grid or a preview beside two paragraphs. The
after page answers each section with a different form: a ledger, a stage, a paper spread, a specimen, a matrix, an
index, a chain, a full-bleed close.

---

## 2. The narrative, as built

The page makes one argument in ten beats: *a translation is a controlled process, and a controlled process leaves a
record.*

```
1  hero            ledger ground + headline + copy → delivery record → workspace
2  offerings       ruled rows, the integrated route inverted
3  product stage   the one dark band; the largest object on the site
4  process         ledger rows with the artefact each stage leaves
5  quality         paper ground: document, findings, stage chain, caveat
6  script          direction specimen: EN · Dari · Pashto · mixed
7  services        role matrix × engagement track
8  industries      index list + enterprise aside (webhook illustration)
9  foundation      ANP → TMU → VeritasCAT chain
10 closing         full-bleed band
```

**Composition varies deliberately.** Six of the ten beats are full-width rules or ledgers, two are asymmetric
splits, one is a single dominant object, one is a full-bleed band. The "three identical cards" pattern the Phase 36.1
audit named as the template tell does not appear on the page.

### Hero, specifically

The requirement was an *asymmetric* composition that immediately says "enterprise translation technology plus
professional language expertise". Two earlier attempts failed and are recorded here because both are easy to
reproduce by accident:

1. **Text-left / product-right columns.** Reproduces the Phase 31 hero with better type. Rejected: it is the
   convention the redesign exists to replace, and a 700 px-tall editor left a 500 px void under the copy.
2. **Headline across both columns, stage below.** Left the headline 1440 px wide with nothing to its right.

What shipped is a **two-row** hero: the headline occupies the full measure (its measure is capped at 17ch, so it
breaks as three lines and leaves the right third deliberately empty), then a rule, then the copy column *under the
headline's leading edge* and the stage stepping from it. The stage is two objects, not one screenshot — the delivery
record a project leaves, and the workspace that produces it. The record laps the workspace's upper edge by 10 px:
enough to read as one stack, small enough that the workspace's own title bar stays legible.

---

## 3. Product accuracy

Every product sentence on the page maps to an entry in `PLATFORM_CAPABILITIES` (`content.ts`), which is itself
traceable to merged code. Nothing new was asserted.

| What the page shows | Where it comes from |
|---|---|
| Segment statuses, revision numbers, stale-write rejection | `cat` capability, points 1–2 |
| TM leverage reported per document before translation | `tm` capability, point 1 |
| Termbase concepts with per-locale terms | `tm` capability, point 3 |
| Versioned MQM-style frameworks, scoring profiles, adjudication | `quality` capability, points 1–3 |
| Workflow templates/instances, stage transitions, assignments, SLA escalation | `workflow` capability, points 1–3 |
| Stored report snapshots, scheduled subscriptions | `reporting` capability, points 1–2 |
| Roles, OIDC SSO, SCIM, TOTP MFA, org MFA policy | `identity` capability, points 1–3 |
| Bearer credentials with closed scope vocabulary, idempotency keys, signed webhooks with retry and dead-lettering | `api` capability, points 1–3 |
| Ingestion formats, round-trip reconstruction | `production` capability, points 1–3 |

**Every illustration is labelled.** Six synthetic-data notes on the page; three of them belong to `PreviewFrame`
panels that carry a visible `ILLUSTRATION` badge, `role="img"`, a descriptive `aria-label` and `data-surface="light"`.
The QA findings card and the document excerpt carry the same `SYNTHETIC_NOTE` string as the reusable evidence
components.

**No claim of certification, verification or proof.** The quality section says, in the page itself: *"An evaluation
record is evidence of the process behind a translation. It is not a certification, and nothing on this page is an
independent verification."* The `RecordMark` component is not used on the homepage at all.

**Not on the page:** the owner-supplied "more than 2,000" network figure (the page instead states that the network
"is not a count of VeritasCAT users, and no figure for it is published on this page"), any customer, logo, case study,
testimonial, percentage saving, certification, SLA figure, price, trial, plan limit or response time.

---

## 4. Motion

The page **composes** the Phase 36.2 primitives and adds **no keyframes of its own** (asserted by a test).

| Beat | Primitive | Effect |
|---|---|---|
| Hero atmosphere | `data-ambient` + `.vc-ambient-glow` | 22 s hairline-grid drift, 18 s cyan breath; both off below 640 px |
| Delivery record | `data-settle` | 700 ms drop-and-settle on first view — weight, not spin |
| Workspace | `data-sweep` | One 900 ms editorial band crossing the panel, reading as a QA pass |
| Headline / copy | (load) | No animation: the first thing a visitor reads is never in flight |
| Product stage | `data-reveal` on the stage | Single rise |
| Process ledger | `data-reveal-group` | Four-item capped stagger |
| Quality objects | `data-reveal` each | Document and findings arrive independently |
| Foundation chain | `data-meet` | Left and right nodes converge by 18 px and settle |
| Links, buttons, rows | CSS transitions | 90–220 ms, colour and a 1 px lift; hover gated on `(hover: hover)` |
| Menus | Existing Phase 31 keyframe | Unchanged |

**Verified in the browser, not assumed** (see §7): 32 of 32 reveal targets fire and un-reveal none; `vc-settle` and
`vc-rise` are actually scheduled; the ambient layer animates; a real pointer hover produces
`matrix(1,0,0,1,0,-1)`. Under `prefers-reduced-motion: reduce`, **zero** elements are transparent and **zero**
animations run, and the IntersectionObserver is never attached. With JavaScript disabled the page renders 11,960
characters of text, all ten sections, six synthetic notes and 43 navigation links, with **0** elements hidden.

Nothing hijacks scroll: reveals come from the single observer in `motion.ts`, and a test asserts the page adds no
`scroll` listener.

---

## 5. Multilingual and RTL

Three defects were found by inspecting an actual RTL render, and all three are fixed:

1. **Reordered English on an RTL page.** With `dir="rtl"`, a trailing period moved to the visual start:
   `.Translation technology`. Fixed with `unicode-bidi: plaintext` on the text blocks whose language is not known
   when the stylesheet is written — each block now derives its direction from its own first strong character, while
   layout direction still comes from the document.
2. **Mixed-script reordering.** A Latin product name inside a Persian sentence took the sentence's punctuation with
   it. The specimen uses `<bdi dir="ltr">VeritasCAT</bdi>`, and `unicode-bidi: isolate` is applied to the links and
   labels that carry a name beside a number.
3. **A 10,000 px document.** The skip link was parked at `left: -9999px` — real scrollable overflow. Focusing it (the
   first thing a keyboard user does) widened the page to `scrollWidth - clientWidth = 9999` on **every** route. It is
   now hidden by clipping and revealed on focus; the RTL document measures **0** overflow.

Arabic-script text is never letter-spaced (it breaks the cursive joins) and gets 1.95 line height (diacritics clip at
Latin leading). Those rules are asserted for both `:lang(fa)` and `:lang(ps)`.

**Not done, and not claimed:** the page is not *translated*. There is no Dari or Pashto copy, no locale switcher and
no `hreflang`. What was verified is that the layout, direction, bidi order and typography hold for Arabic-script
content and for mixed-script runs — which is what the brief asked to test. A full translation pass is a separate
piece of work with its own content decisions.

---

## 6. Responsive behaviour

Recomposition, not shrinking. Verified at 375, 390, 768, 1024, 1366, 1440 and 1920.

| Width | What changes |
|---|---|
| 1920 | Content capped at the 1180 px measure; the hero's ambient light and ledger rules stay inside it |
| 1440 / 1366 | Full two-row hero; three-column offering ledger; three-column capability grid |
| 1024 | Hero stage drops below the copy; capability grid → 2 columns; quality → one column with the document first |
| 768 | Offering ledger collapses to index + body; process rows fold the state chip; chain becomes a vertical list |
| 390 / 375 | Hero actions full-width; spec strip becomes four ruled facts in one column; roles in one column; capability grid one column; webhook payload wraps instead of clipping |

Zero horizontal overflow at all seven widths, and no element crossing the viewport edge (the earlier ambient-glow
and skip-link overflows were both found here and fixed).

---

## 7. Verification

All browser checks ran against the **local production build** (`frontend/dist`, served on `127.0.0.1:4191`) in
headless Chromium 158. The Cloudflare preview URL was **not** exercised locally — the sandbox cannot reach
`*.pages.dev` — so this section is a local-build result, not a live-deployment test.

### Gates

| Gate | Result |
|---|---|
| `tsc --noEmit` | clean |
| `vitest run` (full suite) | **471 passed / 3 skipped** (37 files, 1 skipped) |
| Phase 36.3 contract suite | **23 passed** |
| `npm run build` | 37 pages prerendered · robots written · sitemap skipped (no origin) · **indexing DISABLED** |

### Browser audit

| Check | Result |
|---|---|
| Horizontal overflow (7 widths) | **0 px** at every width |
| Elements crossing the viewport edge | **0** |
| Console errors / page errors | **0** at every width |
| axe-core (`wcag2a, wcag2aa, wcag21a, wcag21aa, wcag22aa, best-practice`) | **0 violations** at 1440 and 390 |
| Text contrast (computed, composited background) | **0 failures** — every run meets 4.5:1, or 3:1 where ≥24 px / ≥18.66 px bold |
| Route regression (24 public routes) | 24/24 HTTP 200, exactly one `<h1>` each, **0** console errors |
| RTL document | `scrollWidth − clientWidth = 0`; `direction: rtl`; `text-align: right`; 0 elements outside the edge |
| Reduced motion | 0 transparent elements, 0 animations |
| Keyboard | 14/14 tab stops show a visible focus indicator |
| Weavefonts | Sora, Instrument Sans, Newsreader (roman + italic), Noto Sans Arabic all `status: loaded`, all HTTP 200, `document.fonts.check` true for all three families |
| No-JS render | 11,960 characters, 10 sections, 6 synthetic notes, 43 nav links, 0 hidden |

**Axe is not WCAG conformance.** Zero axe violations means no *automatically detectable* violation of the rules that
tool implements. It does not establish conformance with WCAG 2.2 AA, and no such claim is made. The page has not been
tested with a screen reader or with users with disabilities.

### Defects found by review and fixed

| # | Defect | Where it was found |
|---|---|---|
| 1 | Headline rendered grey, not white | Screenshot — the merged `[data-surface="dark"] span` rule (0,5,1) outranked the class |
| 2 | Compact hero workspace rendered as invisible pale text on white | Screenshot — `.vc-preview` never declared its own text colour |
| 3 | 500 px void under the hero copy | Screenshot — full-height editor beside short copy |
| 4 | Mobile hero collapsed into ~150 px columns | Screenshot — the responsive rule still targeted `.hp-hero__inner` after the grid moved to `.hp-hero__row` |
| 5 | `<h3>` directly under the page `<h1>` | axe `heading-order` |
| 6 | 10,000 px document width from the skip link | Measured `scrollWidth` under RTL |
| 7 | Ambient glow crossed the trailing edge at all 7 widths | Overflow probe |
| 8 | English punctuation reordered on an RTL page | RTL screenshot |
| 9 | Offer link 500 px from its heading in RTL | RTL screenshot |
| 10 | Quality stage chain orphaned "Quality"/"Delivery" onto a second row | Screenshot |
| 11 | Capability-grid arrows floated mid-cell | Screenshot |
| 12 | Offset hairline plate invisible behind the opaque interface | Screenshot |
| 13 | Webhook payload clipped at the card edge on a phone | Screenshot |

Each was re-checked after the fix; items 3, 4, 8 and 10 are visible in the before/after screenshots in
`docs/phase36/screens/`.

---

## 8. Files

| File | Change |
|---|---|
| `src/public/pages/HomePage.tsx` | Rewritten (112 → ~620 lines) |
| `src/public/site.template.css` | +49 KB `PHASE 36.3` block, 215 rules, all `hp-`-namespaced, 0 new colour literals, 0 new keyframes |
| `src/public/site.css` | Regenerated by `scripts/consolidate-css.py` (reproducible byte-for-byte) |
| `src/public/Evidence.tsx` | `DeliveryRecord` gains an optional `titleLevel`, default unchanged |
| `src/test/phase36_3_homepage.test.tsx` | New — 23 contract cases |
| `src/test/phase26_public_website_ui.test.tsx` | One guard strengthened: every preview *and* every note must be labelled, and a note may not read as a certification |
| `docs/phase36/screens/phase363-*.png` | 9 screenshots, 2.9 MB total (palette-compressed): desktop 1440 full page, tablet 768, mobile 390, hero close-up, RTL 1440, reduced-motion hero, before/after strip, and the two Phase 31 "before" captures for comparison |

---

## 9. Known limitations

1. **The Cloudflare preview was not opened from the sandbox.** Outbound access is limited to GitHub, npm and PyPI;
   `*.pages.dev` returns `ERR_CONNECTION_CLOSED`. The deployment is confirmed successful by Cloudflare's own check
   run, but the *deployed* URL has not been rendered or measured. All browser results in §7 are from the local
   production build of the same commit.
2. **No screen-reader or assistive-technology testing.** Axe covers a subset of automated checks only.
3. **The page is not translated.** See §5 — RTL and bidi behaviour is verified; Dari and Pashto *copy* does not exist.
4. **Illustrations are hand-built, not screenshots.** That is deliberate (a real tenant screenshot would expose
   tenant data), but it means the page shows a representation of the interface, not the interface itself.
5. **The `hp-` block is large** (49 KB raw, ~4 KB gzipped). It is one page's stylesheet living in the shared file
   because `site.css` remains a single generated stylesheet; a per-route split is a later architectural change.
6. **Only the homepage was redesigned.** The other 36 public routes still use their Phase 26–35 compositions, so
   the site is now visibly inconsistent between the homepage and everything it links to. That is the ordered plan
   (36.3 sets the benchmark), not an oversight.
7. **Legacy `p31-*` rules remain in the stylesheet.** They are still used by `/platform`, `/services`, `/commercial`
   and others; removing them is only safe after those routes are redesigned.

---

## 10. What this phase did not do

No backend, API, database, migration or dependency change. No change to `/`, `/login`, SSO or authenticated routing.
No registration, payment, inquiry or contact form — the page has no `<form>`, `<input>` or `<textarea>`. No analytics,
CRM, CMS, SMTP, upload or visitor-data storage; the page makes no API call. No Cloudflare setting, domain, DNS, build
configuration or indexing change — `robots.txt` still disallows everything and the `robots` meta is `noindex,
nofollow`. Nothing was merged, and nothing was deployed to production.
