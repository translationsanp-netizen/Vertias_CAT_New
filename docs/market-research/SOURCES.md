# SOURCES

**All competitor research conducted 2026-10-27.** Every URL below was fetched live on that date; nothing is cited from
memory. Quotations and observations are recorded in [`raw/observation-log.md`](raw/observation-log.md).

---

## 1. Competitor primary sources (fetched 2026-10-27)

### Core competitors

| Company | URLs fetched | Used in |
|---|---|---|
| **RWS / Trados** | https://www.trados.com/ · https://www.trados.com/pricing/ | `01`, `02`, `03`, `09` |
| **Smartcat** | https://www.smartcat.com/ · https://www.smartcat.com/pricing/ | `01`, `02`, `03`, `09` |
| **XTM** | https://xtm.ai/ | `01`, `02`, `03` |
| **Phrase** | https://phrase.com/ | `01`, `02`, `03`, `05` |
| **memoQ** | https://www.memoq.com/ | `01`, `02`, `03`, `06`, `07` |

### Additional competitors and reference platforms

| Company | URLs fetched | Used in |
|---|---|---|
| **TransPerfect / GlobalLink** | https://www.transperfect.com/ | `01`, `02` |
| **Smartling** | https://www.smartling.com/ | `01`, `02`, `03` |
| **Crowdin** | https://crowdin.com/ | `01`, `02`, `03` |
| **Lokalise** | https://lokalise.com/ · https://lokalise.com/pricing/ | `01`, `02`, `03`, `09` |
| **Wordfast** | https://www.wordfast.com/ | `01`, `02` |
| **Across Systems** | https://www.across.net/ | `01`, `02`, `03`, `05` |
| **Matecat** | https://www.matecat.com/ | `01`, `02`, `03` |

### Additional competitors identified during research

| Company | Status | Note |
|---|---|---|
| **Transifex** | Not separately researched | Acquired into the XTM group and presented as "software localization management" on `xtm.ai`. Researching it separately would duplicate the XTM entry. |
| **XTRF** | Not separately researched | Acquired into the XTM group, presented as "business management for LSPs". Same reasoning. |
| **Memsource** | Not researched | Now part of **Phrase** (Phrase = Memsource + Phrase, merged 2021). Recorded so a future researcher does not treat it as an independent competitor. |
| **Lilt, DeepL, Unbabel, Language Weaver (RWS), ModernMT, Crowdin Enterprise vs Community, Weblate, POEditor, Transifex** | Not researched | Outside the thirteen mandated platforms; the eight-segment taxonomy in `01` §1 is stable without them. **Note as a research gap.** |
| **GALA / ELIA / ATC** (industry associations) | Not researched | Would help validate buyer behaviour (risk R1 in `05` §12). |

---

## 2. VeritasCAT internal sources

Repository `translationsanp-netizen/Vertias_CAT_New`, `main` @ `90273075e8e5033cdab6935135c749ad11c67770`, read
2026-10-27.

### Code read for the capability register (`04`)

| Area | Paths |
|---|---|
| Format detection | `backend/app/filters/detector.py` (`SUPPORTED_DOCUMENT_FORMATS`, parsed via AST) |
| MQM | `backend/app/mqm/{framework,scoring,agreement}.py` |
| Quality routes / adjudication | `backend/app/api/quality_routes.py` |
| Delivery attestation | `backend/app/services/delivery_attestation_service.py` |
| TM / terminology | `backend/app/services/{tm_service,term_service}.py` |
| Workflow / SLA | `backend/app/services/{workflow_service,sla_service}.py` |
| Reporting | `backend/app/reporting/{catalogue,recipients,subscriptions,windows}.py`, `backend/app/services/reporting_service.py` |
| Identity federation | `backend/app/identity/{oidc,federation,sso_service,sso_handoff,transport}.py`, `backend/app/api/{identity_sso_routes,identity_admin_routes,scim_routes}.py`, `backend/app/identity/scim/` |
| API platform | `backend/app/api_platform/{auth,scopes,idempotency,rate_limit,secrets,endpoint_policy,webhooks,events,openapi_contract}.py` |
| MT gateway | `backend/app/mt/{registry,argos_provider,libretranslate_provider,openai_compat_provider,http_json,tag_protection}.py` |
| Workers (operational posture) | `backend/app/workers/{scheduler,sla_scheduler,notification_delivery,reporting,operational_cycle,api_platform_cleanup}.py` |
| Router registration | `backend/app/main.py` (Phase 5–25 router comments and mount points) |
| Frontend surfaces | `frontend/src/components/*.tsx` (CAT editor, quality, workflow, reporting, identity, API, SLA views) |
| Public site | `frontend/src/public/**`, `frontend/docs/phase26/content-to-evidence-matrix.md`, `frontend/docs/phase27/*` |
| Test inventory | `backend/tests/**` (2,489 test functions; 111 modules) |

### Verbatim internal quotations

- `frontend/docs/phase26/content-to-evidence-matrix.md` — the pre-existing claim/evidence/limits matrix. Used as a
  cross-check and **extended** by `04`; two of its file references were found stale and corrected (`04` §2).
- `backend/app/main.py` — router comments documenting that Phase 18/19/20/23 execution paths are run-once CLIs and that
  "nothing is registered in this lifespan that could schedule itself". This is the source for the **B** classification
  of O4/O5.

---

## 3. Methodology and its limits

**Method.** Direct page fetches of public marketing pages; source-code reading for VeritasCAT; AST-based counting where
a number was claimed; contrast ratios computed from the live CSS tokens with the WCAG relative-luminance formula.

**Limits, stated so the reader can discount appropriately:**

1. **Marketing pages only.** No competitor was evaluated in a trial, no sales call was made, no documentation portal or
   pricing negotiation was examined. Every competitor capability is therefore *"what they say"*, never *"what they do"*.
2. **One day, one geography.** Prices shown in GBP for Trados because of the fetch locale; USD for Lokalise and
   Smartcat. Regional pricing will differ.
3. **No keyword data** (`10` §0).
4. **No buyer interviews.** The central assumption in `05` §12 (R1) is untested.
5. **JS-rendered counters did not survive static fetches** (Trados "0+", XTM "0%"); recorded as unverified rather than
   guessed.
6. **Enterprise pricing is not public** for Phrase, XTM, memoQ, Smartling, TransPerfect, Crowdin Enterprise — marked
   "not published", not estimated.
7. **Competitor "absences" are absences of *message*, not of *capability*** (`03` preamble). This is the single most
   important caveat in the package.
8. **No competitor weakness is asserted beyond what their own pages show.** Where a gap is claimed, it is phrased as
   "not described on their public site".

**What would materially improve this research**: ten buyer conversations; keyword and Search Console data; a
competitor trial; G2/Capterra review mining for switching reasons; analyst reports (Forrester Wave Localization
Services, Q3 2026 is referenced by Smartling and exists).
