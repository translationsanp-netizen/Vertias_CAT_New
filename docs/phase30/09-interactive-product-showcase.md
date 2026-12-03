# 09 — Interactive Product Showcase Specification

**Date:** 2026-12-03. **Specification only.**

## 1. The governing rule

> **Every product visual on the public site must be classifiable, and its classification must be visible
> to the visitor.**

Three classes, and no fourth:

| Class | Definition | Labelling required |
|---|---|---|
| **R — Real product screen** | A genuine capture or faithful reproduction of an implemented screen with synthetic data | "Illustrative interface. Sample data." |
| **C — Existing capability, illustrative data** | Components that reproduce *implemented* functionality but are hand-built mock UI in the public bundle | "Illustrative interface. Sample data." plus a note that data is synthetic |
| **F — Future concept** | Anything not implemented | **Must not appear on the public site.** |

**Class F is barred from the website entirely** — not labelled, not greyed out, not "coming soon." A future
concept on a marketing page is a promise the product has not made.

## 2. What already exists and how it is classified

The current `ProductPreview.tsx` (342 lines) is **class C** and already does the labelling correctly:
`role="img"`, `aria-label` per frame, a visible `vc-preview__label`, and a note. Its own header comment
states the reasoning better than I can improve on:

> "Every preview carries a visible label saying the data is synthetic… a screenshot of a *demo* workspace
> still implies 'this is what you will see' in a way a clearly-labelled illustration does not."

**Phase 30's recommendation is to keep these components and extend their use — not to replace them.**

| Component | Class | Implemented capability it depicts | Evidence |
|---|---|---|---|
| `CatEditorPreview` | **C** | Segment grid, source/target, TM leverage, QA flags | Editor, TM, QA exist in `backend/app/` |
| `QualityPreview` | **C** | MQM categories, scores, adjudication state | `mqm/{framework,scoring,agreement}.py`, 8 `BASE_CATEGORIES` |
| `WorkflowPreview` | **C** | Stage progression, assignments | Phase 17 workflow orchestration |
| `IntegrationPreview` | **C** | API/webhook surface | Phase 25 API platform |

**None is class R.** There is no captured production screen, and there should not be: a real capture would
expose tenant data. Class C with honest labelling is the correct answer, and it is already implemented.

## 3. Proposed showcase structure

The homepage's §4 becomes a **four-stage tabbed showcase**. Each tab maps to one existing component:

| Tab | Component | What the visitor learns | Class |
|---|---|---|---|
| **Translation** | `CatEditorPreview` | Segments, TM leverage, terminology, QA flags | C |
| **Revision** | `WorkflowPreview` (revision view) | A second person reviews; self-review is blocked | C |
| **Quality** | `QualityPreview` | Categories, scores, adjudication | C |
| **Delivery** | Reporting surface | Delivery evidence and reporting exist | C |

### The "revision" tab is the strongest story

Phase 29.1 found independent revision demanded by 6 of 16 reviewed procurements, and Phase 29.2 found the
separation-of-duties control (`review_service.py:1838`) is **implemented and tested**. That makes the
revision tab the one place where a marketing claim, a real control, and a documented buyer requirement
coincide.

**Proposed presentation:** a two-panel split — translator panel on the left, reviser panel on the right,
same segment, with a **blocked state** shown explicitly ("Self-review blocked"). Showing the *refusal* is
more persuasive than showing the approval.

**Wording constraint:** the control enforces **permission**, not **qualification** (`phase29-1/07` §2). The
copy must say "a different user must review" — never "a qualified reviser is verified."

## 4. Building the showcase — technical approach

**Recommended: no new dependency.**

- Reuse the four existing components.
- Wrap in a `role="tablist"` with `aria-selected`, `aria-controls`, roving tabindex.
- Panel swap: mount-on-demand (`{active === 'translation' && <CatEditorPreview/>}`) — keeps the initial
  payload small; the three non-default panels load on first interaction.
- **Lazy-load** non-default panels via `React.lazy` + `Suspense` with a fixed-height skeleton to prevent
  layout shift.

**Why not an iframe of the real app:** it would require an authenticated session on a marketing page,
which the architecture explicitly prevents (`02` §3, item 1). **This is a hard architectural boundary, not
a preference.**

**Why not a screenshot carousel:** carousels auto-advance (prohibited), hide content (accessibility), and
cannot be interacted with.

## 5. What must never be shown

| Never | Why |
|---|---|
| A "live" editor the visitor can type into | Implies an accountless product; no such capability |
| A translation being generated in real time | MT gateway exists but a public demo would be an unguarded, abusable endpoint |
| Count-up scores / progress percentages | Implies computation that is not happening (`08` §7) |
| Real tenant data, real user names, real project names | Privacy; the synthetic-data rule exists for this |
| A "2,000+ linguists" counter | Unverified claim (`phase29-2/12` §4) |
| A pricing calculator | No prices are set |
| A "Sign up free" interstitial | No registration exists |

## 6. Per-page showcase allocation

| Page | Showcase | Class |
|---|---|---|
| `/home` §4 | Four-tab showcase | C |
| `/platform` | Static `CatEditorPreview` hero | C |
| `/platform/editor` | Full `CatEditorPreview`, annotated with callouts | C |
| `/platform/translation-memory` | TM/terminology panel (new component, same pattern) | C |
| `/platform/quality` | `QualityPreview` + adjudication detail | C |
| `/platform/workflow` | Animated pipeline (`08` §7) | C |
| `/platform/reporting` | Report structure diagram + format list | C |
| `/platform/integrations` | `IntegrationPreview` + honest protocol list | C |
| `/platform/security` | Tenant-boundary **diagram** (not a screenshot) | Diagram, no label needed |
| `/services/*` | **No product screens.** Process diagrams only | — |

**Deliberate asymmetry:** the services pages carry **no product UI at all**. A services buyer does not want
to see software; showing it would undercut the claim that they need not operate anything. This is the
clearest visual expression of the two-business model, and it must not be blurred for visual consistency.

## 7. Accessibility requirements for the showcase

1. Every preview: `role="img"` with a description that states *what capability it shows*, not "screenshot".
2. The synthetic-data label is **visible text**, not a `title` attribute or tooltip.
3. Tabs: full ARIA tabs pattern; arrow keys move between tabs, Home/End jump.
4. Panels: not focusable unless scrollable; if scrollable, `tabindex="0"` with an `aria-label`.
5. Colour is never the only indicator of the QA flag state — icons or text accompany it (the existing
   `vc-segment--attention` class must have a non-colour cue; **verify this, it may be a real defect**).
6. Reduced motion: instant panel swap, no cross-fade.
7. At 200% zoom the preview must remain legible; if it cannot, it should be replaced by a text description
   at that breakpoint.

## 8. Acceptance criteria

1. Every showcase element is classified R or C, and class F appears nowhere.
2. Every preview carries a visible synthetic-data label.
3. No preview implies a computation, a live session, or a real customer.
4. The four-tab showcase is keyboard-operable and screen-reader coherent.
5. Non-default panels are lazy-loaded and do not affect LCP.
6. No showcase element attributes a buyer requirement the procurement evidence does not support.
