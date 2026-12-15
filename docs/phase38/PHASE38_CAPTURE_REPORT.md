# Phase 38 — Product Demonstration Foundation: Capture Report

**Branch:** `arena/a110f0a1-vertias-cat-new` (branched from `d14383ab`)
**Status:** Capture complete — 20 stills, 6 recordings, 0 failures. Nothing committed, no PR, no
deploy, per instruction.
**Report date:** 2026-12-13

Everything in this report describes artifacts that exist in the repository at
`docs/phase38/captures/`, indexed by `docs/phase38/capture-results.json`. Nothing here is projected.

---

## 1. Playwright / Chromium setup — what worked and what did not

### The blocker, precisely

Playwright's own browser download is unavailable in this environment. `npx playwright install
chromium` fails at the CDN with `ECONNRESET`. That is a network restriction on the Playwright build
host, not a misconfiguration, and it does not lift on retry.

### The solution

A Chromium build obtained as a distributable Node package, driven by `playwright-core` over the
DevTools protocol:

| Component | Version / source |
|---|---|
| Driver | `playwright-core@1.49.1` |
| Browser | `@sparticuz/chromium@131.0.1` |
| Runtime libraries | `al2023.tar.br` from the same package, unpacked with `brotli` to `/tmp/al2023` |
| Launch | `--headless=new --no-sandbox --no-zygote --single-process --disable-dev-shm-usage --disable-gpu --hide-scrollbars --force-device-scale-factor=1 --font-render-hinting=none --disable-lcd-text --autoplay-policy=no-user-gesture-required --remote-debugging-port=<port> --user-data-dir=<fresh tmpdir> about:blank`, then `chromium.connectOverCDP(...)` |
| Environment | `LD_LIBRARY_PATH=/tmp/al2023/lib:/tmp/tmu-browser/nss/lib` |

Nine shared objects ship in `al2023.tar.br`, including `libnss3.so`; with them on the library path the
build reports zero missing libraries.

### Three approaches that failed, recorded so they are not retried

1. **The Chromium command-line interface.** `--screenshot` and `--dump-dom` hang or crash in every
   argument combination tried. Only protocol attachment works.
2. **`browser.newContext()`.** Under `--single-process` the context creation closes the page
   (`TargetClosedError`). Only the default browser context is usable. This is why Playwright's
   `recordVideo` could not be used — see section 3.
3. **`--disable-features=Translate,BackForwardCache`.** Kills the browser immediately on this build.
   It is not in the working launch arguments and must not be added back.

### One session model that matters for reproducibility

Sessions are server-side and persistent; navigating to `/login` while signed in redirects away. A
role switch must go to `/`, clear `localStorage` and `sessionStorage`, clear cookies, and *then* load
`/login`. Login also has a disabled SSO button rendered first, so a loose `/sign in/` text match
selects the wrong element — the harness matches `input[type="password"]` and the exact
`Sign in to workspace` button.

**Result: the capture environment is established and repeatable.**

---

## 2. Screenshots — all twenty, with route, role, state and capability

Files: `docs/phase38/captures/capture-C01..C20-*.png`, 1440×900, device scale factor 1.
Full machine-readable records, including the limitation field for every item, are in
`docs/phase38/capture-results.json`.

| # | Screen | File | Route | Role | Workflow state | Capability shown |
|---|---|---|---|---|---|---|
| C01 | Operations dashboard | `capture-C01-operations-dashboard.png` | `/dashboard` | Project Manager | Two active projects in different stages | 13 computed KPIs, portfolio completion, open QA, assignment load |
| C02 | Project portfolio | `capture-C02-project-portfolio.png` | `/projects` | Project Manager | Northbridge active, Atteridge in review | Completion bars, QA gate badges, named translator and reviewer |
| C03 | Project workflow states | `capture-C03-project-workflow-states.png` | `/projects/{id}` | Project Manager | Three documents at three stages of one project | Per-document stage, source SHA-256, QA gates, coverage |
| C04 | Project creation | `capture-C04-project-creation.png` | `/projects` | Project Manager | Creation form open, unsubmitted | Client, domain, locale pair, default translator and reviewer |
| C05 | Translation workspace | `capture-C05-translation-workspace.png` | `/projects/{id}/documents/{id}/editor` | Project Manager | Tender notice in review, 88.2% (77/85 w) | Segment grid, 101% Context TM match, termbase panel, `r2 · REV` revision badge, Confirm/Approve/Lock |
| C06 | Translator work queue | `capture-C06-translator-work-queue.png` | `/my-work` | Translator | Assignment-scoped queue | Work scoped to the signed-in translator only |
| C07 | Translation memories | `capture-C07-translation-memories.png` | `/resources/tm` | Project Manager | Seeded EN→DE master memory | Locale pair, entry counts, concordance access |
| C08 | Terminology | `capture-C08-terminology.png` | `/resources/termbases` | Project Manager | 6 concepts / 13 terms | Per-locale preferred and admitted terms, domain |
| C09 | Review queue | `capture-C09-review-queue.png` | `/reviews` | Reviewer | One awaiting review, one in review | Reviewer KPIs, queue progress, warnings, latest decision |
| C10 | Quality assurance | `capture-C10-quality-assurance.png` | `/qa` | Project Manager | 0 blocking, 4 open warnings | Real findings: `term.missing_preferred`, `number.mismatch`, `whitespace.trailing_mismatch`, `length.expansion_exceeded` |
| C11 | Linguistic quality | `capture-C11-linguistic-quality.png` | `/quality` | Project Manager | Evaluation recorded | Human evaluation, separate from automated QA |
| C12 | Reports catalogue | `capture-C12-reports-catalogue.png` | `/reports` | Project Manager | Five families | Named report families with sections |
| C13 | Operational report | `capture-C13-operational-report.png` | `/reports/summary` | Project Manager | Portfolio report rendered | Report definitions resolving to real counts |
| C14 | Workflow templates | `capture-C14-workflow-templates.png` | `/workflows/templates` | Project Manager | Templates available | Lifecycle as a configured, validated model |
| C15 | SLA escalations | `capture-C15-sla-escalations.png` | `/workflows/escalations` | Project Manager | Escalation state from calendars | Deadlines against business calendars |
| C16 | Deliveries | `capture-C16-deliveries.png` | `/deliveries` | Project Manager | `DLV-2026-0001` acknowledged | Contents, approved revision, per-file SHA-256, 6-entry immutable history, archive hash |
| C17 | Delivery attestation | `capture-C17-delivery-attestation.png` | `/handover` | Project Manager / client | Acknowledged, valid attestation | "Signed and verified", Ed25519, `demo-key-1`, schema 1.0, manifest fingerprint, public-key access |
| C18 | User administration | `capture-C18-user-administration.png` | `/admin` | Administrator | 6 users, 5 roles + client | Role separation, MFA policy, provisioning |
| C19 | Identity and access | `capture-C19-identity-access.png` | `/admin/identity` | Administrator | Identity configuration | Role model, SSO configuration state |
| C20 | API platform | `capture-C20-api-platform.png` | `/admin/api-platform` | Administrator | Credentials and webhooks | Scoped credential issuance, webhook endpoints |

**Every one of the twenty is a populated interface.** The smallest file is 125,902 bytes. There is no
empty state presented as a feature anywhere in the set.

---

## 3. Recordings — all six, with route, role, state and capability

Files: `docs/phase38/captures/recording-R01..R06-*.mp4`, H.264, 1440×900, silent, 6 fps, total
0.91 MB. Posters are extractable from the frame sequences described below.

| # | Recording | File | Route | Role | State | Capability |
|---|---|---|---|---|---|---|
| R01 | Dashboard to project workspace | `recording-R01-dashboard-to-project-workspace.mp4` (2.7 s, 16 f) | `/dashboard → /projects → /projects/{id}` | Project Manager | Portfolio into one project | Navigation from overview into execution |
| R02 | Translation workspace | `recording-R02-translation-workspace.mp4` (7.5 s, 45 f) | `/projects → workspace → editor` | Project Manager | Tender notice, segment under a 101% match | Full path from portfolio to a working editor |
| R03 | Memory and terminology | `recording-R03-memory-and-terminology.mp4` (2.3 s, 14 f) | `/resources/tm → /resources/termbases` | Project Manager | Seeded memory, approved termbase | Moving between memory and terminology governance |
| R04 | QA findings | `recording-R04-quality-assurance-findings.mp4` (1.5 s, 9 f) | `/qa` | Project Manager | Warnings, no blocking | Inspecting computed findings with rule identity |
| R05 | Review and approval | `recording-R05-review-and-approval.mp4` (1.8 s, 11 f) | `/reviews` | Reviewer | One awaiting, one in review | Reviewer triage, role-scoped queue |
| R06 | Signed delivery attestation | `recording-R06-signed-delivery-attestation.mp4` (3.5 s, 21 f) | `/deliveries → /handover` | Project Manager | Acknowledged, valid Ed25519 | Delivery record leading to the signed attestation |

### How they were made, and the honest limitation

Playwright's `recordVideo` requires a dedicated context, which this Chromium build cannot create.
Recording therefore uses the **DevTools screencast**: frames arrive as JPEG over the protocol and are
encoded to H.264 with ffmpeg. ffmpeg was not installed on the image; a static build was obtained from
`imageio-ffmpeg` on PyPI.

The consequence, stated plainly: **these are screencast recordings, not screen-captures.** They are
real, they show real interaction, and they are silent by design — but the frame rate is 6 fps and
motion is less smooth than a native recorder would produce. For the website these are adequate as
short silent proof loops. If the site intends to show them at hero size, they should be re-recorded
in an environment where Playwright can create a context, and this report should be amended rather
than quietly upgraded.

R04 and R05 are shorter than the 15–20 s the planning manifest asked for (1.5 s and 1.8 s). The
cause is shown-frame rate: a drive sequence that takes several seconds of wall-clock interaction
yields comparatively few distinct frames. They are usable, and their paired stills (C10, C09) carry
the argument more strongly. They are listed as short rather than padded with idle footage.

---

## 4. Inaccessible screens, failed workflows and honest gaps

**No capture failed.** All twenty stills and all six recordings were produced. The following are
things the set does not show, each recorded instead of fabricated.

1. **The reviewer workspace was blank on first capture.** This was a real product defect — React
   error #31, described in section 6 — not a capture problem. It is fixed, and C09 now shows a
   populated reviewer queue. It is listed here because had it not been caught, the "review history"
   claim would have rested on a broken screen.
2. **R05 does not exercise an approval decision on camera.** The demonstration document is already
   approved; approving again on camera would mutate the seeded state and break reproducibility of
   the stills. The approval *gate* is evidenced by C09's decision column and by the delivery
   transitions, not by a click in a recording.
3. **R04 does not resolve a finding on camera.** Findings are shown with their rule identity and
   location. Resolution is a capability of the surface but is not demonstrated on video, so the
   website may claim findings are inspectable and must not claim the loop is shown.
4. **Document ingestion is not captured.** The upload surface in its empty state is a dropzone, which
   evidences nothing a populated document list (C03) does not already evidence. The 24-format claim
   stands as a capability-register fact and is not presented as a screenshot.
5. **The planned "login" capture was dropped deliberately.** A sign-in form carries no product
   argument. Every other capture sits behind that boundary, which is the stronger evidence.
6. **No failed-workflow capture exists.** The refusal cases that matter — an edit rejected on an
   acknowledged document (409 `DELIVERY_IMMUTABLE_STATE`), required signing with no key
   (`DELIVERY_SIGNING_FAILED`) — are verified over the API and documented, but a screenshot of an
   error toast is not among the twenty. They should be captured in a later pass if the site wants to
   *show* the fail-closed behaviour rather than describe it. Describing it accurately is permitted
   today; showing it is not yet done.
7. **Nothing here is a production-system capture.** This is the standalone demonstration
   environment with a demonstration signing key. No production signing authority, no real tenant,
   no live TMU operational data.

---

## 5. Confirmation: real application, fictional data

**Real application.** Every artifact was produced by driving the running VeritasCAT frontend
(`frontend/dist` served on port 4300) against the running backend (`uvicorn app.main:app` on port
8000) with Playwright over CDP. There is no mockup, no composite, no design rendering, no staged
screenshot, and no image editing of any kind. The one visual defect found — the blank reviewer page —
is reported rather than retouched.

**Fictional data only.** The entire dataset is generated by `backend/scripts/seed_demo.py` from
`backend/app/demo/scenario.py`, which is the single source of truth. It is the fictional Meridian
tenant: two organisations, eleven users, two projects (Northbridge Utilities energy EN→DE; Atteridge
& Vale legal EN→DE), four documents, 74 segments, 31 QA findings, one delivery package. No real
customer document, no personal data, and no live TMU operational data is present.

**Credentials — in the captures.** All twenty PNGs were decoded, their IDAT streams inflated, and
the pixel data searched for the demonstration password, API token prefixes, JWT prefixes, Bearer
tokens and devtools markers: **0 leaks across 20 images.** Password fields are cleared in the page
before every shutter. The earlier finding of a single `eyJ` sequence in C15 was a false positive —
base64-shaped bytes inside compressed deflate data — and was disproved by decompressing the image.
Compressed-byte scanning is not a valid leak test; decompressed-pixel scanning is, and that is what
was run.

**Credentials — in the repository. One real violation, found and fixed.** The audit was then pointed
at the source tree, and the demonstration password was found hard-coded in two places that were
intended for commit: `backend/app/demo/scenario.py` (as a module constant) and
`docs/phase38/DEMO_DATA_SPECIFICATION.md` (as a code block). Both breached the standing instruction
that the demo credential must never be published in the repository. The seeder also printed the
password to stdout at the end of every run, which is how these end up in logs.

Fixed at the root rather than by deleting two strings:

- `scenario.DEMO_PASSWORD` no longer exists. It is replaced by `DEMO_PASSWORD_ENV`
  (`TMU_CAT_DEMO_PASSWORD`) and a `demo_password()` accessor that **fails closed** with an actionable
  message when the variable is unset — it will not invent or default a credential.
- The seeder reads it from the environment and **does not echo it**; the summary line reports its
  source only.
- `test_demo_password_is_supplied_by_the_environment` now asserts the module constant is gone, so a
  future commit cannot quietly reintroduce one. Two policy tests skip (with a reason) when the
  variable is absent instead of failing, so the suite still runs for anyone without the secret.
- Verified after the change: seeding with the variable set gives `seeded 56 steps, 0 warned, 0 failed`;
  seeding without it stops with the explanatory `RuntimeError` and no database is written.
- Verified repo-wide by searching the whole tree (excluding `node_modules`, `.git` and `dist`) for
  the credential literal: **zero occurrences**. This report deliberately does not reproduce the
  value, so the search cannot be run from this document; run it against the value you supplied.

**Reproducible.** The seed is deterministic (fixed attestation seed, fixed scenario fingerprint), and
`frontend/scripts/capture/capture-all.mjs` plus `frontend/scripts/capture/record-all.mjs` regenerate
every artifact from that seed. The manifest is written per run; only a full pass produces a
trustworthy index, so the recorded index is from a full 20/20 pass.

---

## 6. Updated product showcase specification

`docs/phase38/PRODUCT_SHOWCASE_DESIGN_SPECIFICATION.md` now carries a new **section 9**, capturing
what the captures changed:

- **A full identifier reconciliation.** The specification was written before any capture existed and
  used planned numbering. Section 9.1 re-points every planned reference to the actual artifact, so
  the website build cannot cite a screen that does not exist.
- **Two substitutions, justified:** login dropped, document ingestion replaced by linguistic quality.
- **The defect record:** the reviewer workspace crash, its cause, its fix, and the test that pins it.
- **Four claims upgraded from assumed to evidenced:** German targets genuinely paired to sources; QA
  findings computed from governed terminology (including the specific "Lieferant" vs "Auftragnehmer"
  violation); the attestation genuinely signed and verified; role separation real.
- **The signing story stated precisely**, including the fail-closed behaviour verified directly:
  with no keyring configured, signing raises `DELIVERY_SIGNING_FAILED` (HTTP 500) with the message
  "No delivery attestation signing key is configured, so the package cannot be signed." The site says
  deliveries *can* be signed and independently verified, and that required signing fails closed. It
  never says every delivery is signed.

The approved H1 stands unchanged: **"Translation management, built for accountable delivery."** The
category stays immediately legible as CAT and translation management. The three offerings remain
distinct. No conversion surface was added.

---

## 7. Repository status and test results

**Branch:** `arena/a110f0a1-vertias-cat-new`, branched from `d14383ab`. Working tree carries
uncommitted Phase 38 work. **Nothing committed, no PR opened, no merge, no deployment** — per
instruction, pending your review of these captures.

**What is new or changed this phase, uncommitted:**

| Area | Path | State |
|---|---|---|
| Demo data | `backend/app/demo/scenario.py`, `docx_builder.py` | Complete — 51 authored German targets, single source of truth |
| Seeder | `backend/scripts/seed_demo.py` | Complete — deterministic attestation seed, real `in_review` transition, correct source↔target pairing |
| Frontend fix | `frontend/src/types/statusCounts.ts` (+ `cat.ts`, `ReviewerWorkspaceView.tsx`, `DeliveryAndHandoverViews.tsx`) | **New this phase** — fixes the blank reviewer workspace |
| Frontend test | `frontend/src/test/phase38_status_counts.test.tsx` | **New** — 7 tests pinning the fix |
| Capture harness | `frontend/scripts/capture/capture-all.mjs`, `record-all.mjs`, `serve-demo.mjs` | Complete — 20 stills + 6 recordings reproducible |
| Capture output | `docs/phase38/captures/` (26 files, 5.1 MB), `capture-results.json` | Complete |
| Documents | `docs/phase38/` six deliverables + this report | Complete |

**Backend tests.**

- Phase 38 suites: **91 passed** — 70 in `test_phase38_demo_scenario.py` (including the 17-test
  translation-pairing class and the new test asserting the demo credential is not a module constant)
  and 21 in `test_phase38_demo_seed.py`. Without `TMU_CAT_DEMO_PASSWORD` set, two policy tests skip
  with a stated reason and 68 pass; nothing fails.
- Full regression: **3,503 tests collected, exit code 0, zero failures.** The run excludes
  `tests/unit/test_ocr_worker_unit.py` and two integration modules
  (`test_phase3_visual_rendering_sidecar.py`, `test_phase4_tiered_pdf_and_ocr.py`) which cannot be
  collected in this environment because the `tmu_render_sidecar` and `tmu_ocr_worker` packages are
  not installed. **These are pre-existing environment gaps, not regressions from this phase.**

**Frontend.** `tsc --noEmit` exit 0. Vitest **525 passed, 3 skipped across 40 files** (up from 518,
the difference being the 7 new status-count tests). `npm run build` clean; 39 pages prerendered.

**One testing caveat worth knowing.** If `frontend/dist` exists on disk, the backend mounts a
`/assets` static route, and `tests/unit/test_phase25_openapi.py` fails two assertions about
undocumented routes. That is not a regression: it is the backend serving a built SPA bundle. With
`dist` absent all 15 tests in that module pass, and the full regression above was run that way. The
same eight-line condition explains why the suite behaved differently between runs.

**Two defects found by capturing, both fixed:**

1. **Empty reviewer queue — data, not code.** Approving segments does not make a document "awaiting
   review"; it must transition to `in_review`. The seeder now performs a real workflow transition.
   Verified over the API: `assigned_awaiting_review: 1, in_review_queue: 1`.
2. **Blank reviewer workspace — code.** The API returns `status_counts` values as
   `{segments, words}` objects; the view typed them as numbers and rendered them directly, throwing
   React error #31 and unmounting the tree. Fixed by normalising both shapes through
   `segmentsFor()` / `segmentsForAny()`, with seven tests pinning it.

Neither defect would have been found by reading code. Both were found by trying to photograph the
product, which is the argument for doing capture before writing showcase pages.

---

## The one thing to look at first

C17, `docs/phase38/captures/capture-C17-delivery-attestation.png`.

The Phase 37 research established that no competitor in scope demonstrated independently verifiable
delivery. C17 is that claim, from the running product, with a key id, a schema version and a manifest
fingerprint visible on screen — and the fail-closed behaviour behind it verified directly rather than
asserted. If a single capture decides whether this showcase is worth building, it is that one.

C09 is the second. It is the screen that was broken, and it is now the evidence that review history
is recorded rather than described.
