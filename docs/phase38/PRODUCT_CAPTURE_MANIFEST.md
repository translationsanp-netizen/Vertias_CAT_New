# PRODUCT SCREENSHOT AND RECORDING MANIFEST — Phase 38

**Deliverable 4 of 6.**

Every capture below is reproducible from a seeded database. Nothing here is a mockup, an
illustration, or a composite. If a screen cannot be captured, it does not appear on the website.

---

## 0. Capture environment

| Parameter | Value | Why |
|---|---|---|
| Data source | `scripts/seed_demo.py` output | Deterministic; no real data |
| Organisation | Meridian Language Partners (demo tenant) | Never TMU or ANP |
| Accounts | The six demo roles, one password | Reproducible per role |
| Viewport (landscape) | **1440 × 900** @ 2× DPR | Standard laptop; retina-crisp |
| Viewport (close-up) | **1280 × 800** @ 2× DPR | Segment-level detail |
| Viewport (wide hero) | **1920 × 1080** @ 2× DPR | Homepage hero only |
| Theme | Light | Product default |
| Locale | `en` | UI language |
| Browser | Chromium, current | Consistent text rendering |
| Font | System stack as built | No substitution |
| Cursor | Hidden | Screenshots only |
| Devtools / overlays | Off | — |
| Synthetic-data label | **On every published capture** | Standing constraint |

### Naming convention

```
capture-<ID>-<slug>-<viewport>.png       e.g. capture-C03-cat-editor-1440.png
recording-<ID>-<slug>.mp4                e.g. recording-R01-translate-segment.mp4
```

Deliver 2× PNG for stills (downscale at use site). Do **not** deliver JPEG for UI — text edges
smear.

---

## 1. Routes available to capture

The authenticated workspace, from `frontend/src/App.tsx`:

```
/login
/dashboard
/projects                              /projects/:projectId
/projects/:projectId/workflow
/my-work
/reviews
/qa
/quality
/workflows  /workflows/templates  /workflows/calendars  /workflows/escalations
/workflows/instances/:instanceId
/resources/tm                          /resources/termbases
/reports      /reports/summary         /reports/subscriptions
/deliveries                            /handover
/notifications                         /settings  /settings/notifications
/admin        /admin/identity          /admin/api-platform
/admin/notification-delivery           /admin/operations-scheduling
```

**Route shape to note for the website:** the authenticated app uses `/projects`, `/quality`,
`/reports`, `/deliveries`. The public site must never reuse these paths — they belong to the
application. Public product pages live under `/platform/*`.

---

## 2. Tier 1 — captures required before any website work

These nine prove the product exists. Without them there is no product website.

| ID | Screen | Route | Seed state | Must show | Caption must state |
|---|---|---|---|---|---|
| **C01** | Project dashboard | `/dashboard` | PM, seeded org | 13 real KPIs, two projects, portfolio completion, open QA | "Synthetic demonstration data" |
| **C02** | Project detail — three states | `/projects/:id` (northbridge) | Seeded | The agreement at 100 %, the manual at 65 %, Schedule A at 0 % | "Three documents at three stages of the same project" |
| **C03** | **Translation workspace** | `/projects/:id` → open the agreement | Translator or PM | Segment grid: source, target, breadcrumb `Body > P1`, revision number, word count, term highlights, TM match panel, QA column | "Synthetic data — demonstration segment" |
| **C04** | Translation memory | `/resources/tm` | 57 entries | TM list, locale pair, entry count, concordance result | "Demonstration TM" |
| **C05** | Terminology | `/resources/termbases` | 6 concepts / 13 terms | Concept view, per-locale preferred/admitted status, domain | "Demonstration termbase" |
| **C06** | QA findings | `/qa` or document QA panel | 31 findings | Finding list with severity, blocking state, export-readiness indicator | "Synthetic QA run" |
| **C07** | Review workspace | `/reviews` | Reviewer, partially reviewed | Pending reviews, approve/return controls, review progress | "Synthetic review data" |
| **C08** | Delivery package | `/deliveries` | `FW-…` package delivered | Package reference, items, manifest, state timeline | "Demonstration package" |
| **C09** | Attestation | `/handover` | Acknowledged package | Signature status, key ID, verification affordance | "Signed with a demonstration key" |

## 3. Tier 2 — captures that deepen the story

| ID | Screen | Route | Shows | Priority |
|---|---|---|---|---|
| **C10** | Project creation | `/projects` → new | The real creation form with client, domain, locales, assignment defaults | High — "how a project starts" |
| **C11** | Document ingestion | project → upload | Format list (24), extraction options (headers/footers/footnotes) | High |
| **C12** | My work queue | `/my-work` | Assignment-scoped queue for a translator | High |
| **C13** | Workflow instance | `/workflows/instances/:id` | Stage timeline with real transitions | Medium |
| **C14** | SLA / escalations | `/workflows/escalations` | Due-state driven by business calendars | Medium |
| **C15** | Reports catalogue | `/reports` | Five families, five sections each | High |
| **C16** | Report view | `/reports/summary` | Executive portfolio report with real counts | High |
| **C17** | Team administration | `/admin` | Six users, six roles, MFA state | Medium |
| **C18** | Identity & access | `/admin/identity` | Role model, SSO configuration state | Medium |
| **C19** | API platform | `/admin/api-platform` | Credentials, scopes, webhook endpoints | Medium |
| **C20** | Login | `/login` | The real sign-in surface | Low — but needed for the "authenticated boundary" story |

## 4. Tier 3 — captures worth having, not blocking

`/notifications`, `/settings`, `/settings/notifications`, `/admin/notification-delivery`,
`/admin/operations-scheduling`, `/workflows/templates`, `/workflows/calendars`,
`/reports/subscriptions`, `/quality`.

---

## 5. Recordings

Ten to twenty seconds, muted, no audio track, pauseable, poster frame supplied.

| ID | Recording | What it proves | Length |
|---|---|---|---|
| **R01** | **Place a translation, apply a TM match, honour a term** | The core loop of the product | 20 s |
| **R02** | **A QA finding appearing and being resolved** | Quality is computed, not asserted | 15 s |
| **R03** | **Reviewer approves a segment; document approval unlocks delivery** | Review is a gate, not a comment | 15 s |
| **R04** | **Delivery: package → ready → delivered → attestation verified** | The differentiator | 20 s |
| **R05** | **An edit refused on an acknowledged document (409)** | Integrity, shown plainly | 10 s |
| **R06** | **Pre-translation from TM across a document** | Leverage, quantified | 15 s |

**Recording priority:** R04 first. No competitor in the Phase 37 research demonstrated a
client-verifiable delivery on a public site. It is the strongest single asset available.

### Recording rules

- No mouse jitter; script the movement or record at reduced speed and normalise.
- No scrolling faster than reading speed.
- Reduced-motion users: ship the poster frame plus a written description; never autoplay.
- Total recording weight budget for the homepage: **≤ 4 MB**.

---

## 6. The three captures that carry the argument

If only three images may be published, they are:

1. **C02** — one project, three documents, three stages. It answers "what does this do?" in one
   image, and it is impossible to fake without a working workflow engine.
2. **C08 + C09** — a delivery with a signed attestation. It answers "why should I believe you?"
   with a mechanism rather than a claim.
3. **C03** — the editor, because a CAT platform that will not show its editor is not credible.

---

## 7. What must never be captured

| Never | Reason |
|---|---|
| The developer bootstrap users (`admin@tmu.local` etc.) | Real institution's naming |
| Any real client, project, document or person | Data protection |
| Screens showing an IdP or webhook **configured** and working | Not verifiable here; would imply capability we have not shown |
| PDF/OCR or visual-preview screens | Sidecar not running; state would be misleading |
| Empty states dressed as features | Misrepresents maturity |
| Captures with the synthetic-data qualifier cropped out | Violates the standing constraint |
| Assembled composites of several screens | Reads as a mockup and is one |

---

## 8. Acceptance criteria for the capture set

A capture is publishable only when all hold:

- [ ] Reproducible from `scripts/seed_demo.py` with no manual editing.
- [ ] Contains no real personal or client data.
- [ ] Carries a visible synthetic-data qualifier.
- [ ] Reflects functionality in the capability register at **class 1**, or carries a visible
      qualifier when class 2.
- [ ] Has descriptive alt text naming what the reader is looking at.
- [ ] Is 2× DPR and legible when scaled to 720 px wide.
- [ ] Caption states the mechanism, not a benefit ("Every stage transition is recorded", not
      "Boost efficiency 40 %").

---

## 9. Tooling

The capture server is committed: `frontend/scripts/serve-demo.mjs`.

```bash
# 1. seed
cd backend && python scripts/seed_demo.py --db sqlite:////tmp/demo/demo.db --storage /tmp/demo/storage --reset

# 2. backend
TMU_CAT_DATABASE_URL=sqlite:////tmp/demo/demo.db \
TMU_CAT_STORAGE_ROOT=/tmp/demo/storage \
python -m uvicorn app.main:app --port 8000

# 3. frontend
cd frontend && npm run build && node scripts/serve-demo.mjs --port 4300 --api http://127.0.0.1:8000
```

Then open `http://127.0.0.1:4300/login` and sign in as any demo role.

**Verified in this session:** the backend serves on `:8000`, the capture server on `:4300`, the SPA
returns 200, and authentication through the proxy returns a live session token. The route inventory
above is read from `App.tsx`, not assumed.

**Not yet done:** no image has been captured. This manifest specifies the work; it does not evidence
it. Capturing requires a browser driver in an environment where Chromium can run, which this session
did not establish.
