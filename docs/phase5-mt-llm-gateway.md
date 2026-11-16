# Phase 5 — Enterprise MT and LLM Gateway (`mt-gateway-v1`)

Centralized, provider-independent machine-translation / LLM gateway integrated into the
existing VeritasCAT architecture. This document is the authoritative reference for the
implemented architecture, adapters, configuration, API, security/privacy boundaries,
testing, and staging setup.

**Zero-cost constraint:** the core gateway builds, tests and runs with **$0** — the
default provider is a deterministic offline mock; external providers are optional,
disabled unless explicitly configured, and never required for build/test/operation.

---

## 1. Architecture

```
CAT frontend (RightDock "MT" tab / batch controls)
  → Translation orchestration service  (backend/app/services/mt_service.py)
      · project pin / explicit selection / default routing (deterministic)
      · payload + batch limits, per-org rate limiting, bounded retries
      · per-process circuit breaker, optional explicit fallback policy
      · tag/placeholder token protection, structural output validation
      · usage accounting + attribution (mt_usage_events), audit events
  → MT/LLM gateway runtime (registry + response cache + breaker)
      (backend/app/mt/, built per app in create_app → app.state.mt_gateway)
  → Provider adapter registry (backend/app/mt/registry.py)
  → Configured provider adapter (mock | openai-compatible | libretranslate | argos)
  → Normalized result → validation → CAT suggestion / origin='mt' draft pipeline
```

Provider-specific details (HTTP shapes, auth headers, model catalogs) live **only**
inside adapters (`backend/app/mt/*.py`); the CAT application depends solely on the
`MtProviderAdapter` contract (`backend/app/mt/base.py`).

### Routing precedence (deterministic, testable)

1. **Explicit provider selection** on the request (PM/admin may override a project pin;
   translators may only request the pinned provider or an unpinned default).
2. **Project configuration** (`projects.mt_settings_json.provider_id`).
3. **Platform default** (`TMU_CAT_MT_DEFAULT_PROVIDER`, default `mock`).
4. Otherwise → structured `MT_PROVIDER_NOT_CONFIGURED` (`409`).

There is **no silent provider switching**. Fallback providers are attempted only when an
explicit fallback policy is configured (`TMU_CAT_MT_FALLBACK_PROVIDER_IDS`), and the
result reports `fallback_from`. The project's `model_id` applies only when the pinned
provider is the one actually selected.

**Language-pair gate (extended in the Argos increment, no behaviour change elsewhere).**
`MtProviderAdapter.supports_pair()` is the call-time pair check the registry applies. Its
default implementation is exactly `MtProviderCapabilities.supports_pair()` (declared-pair
membership), so every pre-existing adapter behaves identically. It exists because a local
engine declares pairs in **its own** language codes (`en`→`fa`) while CAT requests carry
region-tagged BCP 47 locales (`en-US`→`fa-AF`); the Argos adapter overrides it with the
documented tag→code equivalence (§2.1). The catalog keeps reporting the concrete declared
pairs, so the override can never advertise a pair that is not backed by installed models.

---

## 2. Provider adapters delivered

| Adapter | `provider_id` | Status | Notes |
| --- | --- | --- | --- |
| Deterministic mock | `mock` | **Implemented, always available** | Offline, credential-free, identity transform (returns masked input unchanged). Clearly metadata-marked `provider_id="mock"` — performs **no linguistic translation**; used for development, CI and staging. |
| Generic OpenAI-compatible | `openai-compatible` | **Implemented, disabled unless configured** | `POST {base}/chat/completions` against any compatible endpoint (OpenAI-compatible gateways, vLLM, Ollama, LiteLLM, …). Temperature 0, fixed system template, optional bearer key, `/models` health probe, token usage parsed when present. |
| LibreTranslate-compatible | `libretranslate` | **Implemented, disabled unless configured** | `POST {base}/translate` + `GET {base}/languages` discovery. Works with any LibreTranslate-compatible self-hosted/open-source service. Nothing is deployed or purchased by this repository. |
| Argos Translate (offline) | `argos` | **Implemented, optional local engine** | In-process neural MT against models the operator installed. `argostranslate` is an optional extra (`pip install -e 'backend[argos]'`); nothing is downloaded, installed or bundled automatically. Self-disables when the dependency or the models are absent (§2.1). |
| Language Weaver / DeepL / vendor LLMs | — | **Deferred (documented)** | Future connectors follow the adapter guide in §7; no code path pretends they exist. |

### Contract capabilities

Provider identification, models, supported language pairs (`None` = any, revalidated at
call time), translation requests/responses, model selection, request configuration,
timeout handling, error classification (`MtErrorKind`), retry eligibility, token/usage
metadata when reported, health probes, and structured secret-free logging
(`logger = logging.getLogger("mt.gateway")` logs provider/model/latency/cached/
correlation only — never content or credentials).

### 2.1 Argos Translate — optional offline adapter (`argos`)

`backend/app/mt/argos_provider.py`. Argos Translate is an offline, in-process neural MT
engine that translates with models installed locally as `.argosmodel` packages. The
adapter is additive: it implements the same `MtProviderAdapter` contract and reuses the
existing registry, routing precedence, project pinning, role authorization, tag/
placeholder protection, structural validation, usage attribution, cache, breaker, rate
limiting and fallback policy. No gateway code path was redesigned.

**Dependency (optional, never required for the API image).**

| Step | Command / decision |
| --- | --- |
| Install the engine (only where local MT is wanted) | `pip install -e 'backend[argos]'` (extra declared in `backend/pyproject.toml`: `argostranslate>=1.9.6,<2.0.0`). It is **not** a core dependency, so the default API install, CI and the mock provider keep working unchanged. |
| Provide models (explicit operator action) | Place installed Argos packages in the engine's package directory, or point `TMU_CAT_MT_ARGOS_PACKAGES_DIR` at an existing directory. **This platform never downloads, installs or bundles models**: the adapter only reads `argostranslate.package.get_installed_packages()` (a local directory scan). |
| Enable | Default is enabled-on-install (`TMU_CAT_MT_ARGOS_ENABLED=true`). It becomes usable only when the dependency **and** at least one translation model are present; otherwise the catalog reports it as `configured=false` and pinning it returns a typed `422 MT_PROVIDER_NOT_CONFIGURED`. |
| Disable | Set `TMU_CAT_MT_ARGOS_ENABLED=false` (kill switch) or simply do not install the dependency. |

**Discovery & capability reporting (honest by construction).**

- `models` lists one id per installed model: `argos:<from>-><to>` (for example
  `argos:en->fa`). These ids are the values accepted by the existing project `model_id`
  policy.
- `supported_pairs` lists **only** the pairs backed by an installed model, expressed in
  the engine's own codes. An installed `en->fa` model does not imply `en->ps`, `en->ar`,
  or any Dari (`prs`) coverage, and nothing is advertised when no model is installed.
  Pashto (`ps`), Arabic (`ar`) and Persian (`fa`) appear only if their models exist.
- Locale matching is deterministic: operator alias → full canonical tag (lowercased) →
  primary subtag, so `en-US`→`fa-AF` matches `en`→`fa` and region-tagged engine models
  (`pt-BR`) still match. `prs` (Dari) is **not** silently mapped onto `fa`; an operator may
  declare `TMU_CAT_MT_ARGOS_LANGUAGE_ALIASES="prs:fa"` to opt in explicitly.
- `supports_batch=false`, `supports_usage_metadata=false`, `requires_network=false`.
- Optional single-pivot composition is opt-in (`TMU_CAT_MT_ARGOS_ALLOW_PIVOT=true`):
  two installed models are chained through one hub language (`ar->en->fa`) and the derived
  pair is reported. It is off by default because composition compounds model error and is
  not a single installed model.
- Discovery results are cached for 30 s (`refresh()` clears them) so a catalog render does
  not stat the model directory for every request.

**Model directory: one directory for discovery *and* inference.**

| Situation | Behaviour (verified against the pinned engine sources) |
| --- | --- |
| `TMU_CAT_MT_ARGOS_PACKAGES_DIR` set | The runtime applies that directory to the engine's **own** settings (`settings.package_data_dir` *and* `settings.package_dirs`) before any engine module is used, then calls `get_installed_packages()` **without an argument** and lets `get_installed_languages()` resolve inference from the same settings. The catalog and the translator therefore read exactly the same directory — a custom directory is never used only for reporting. Models that exist only in the engine's default directory are not advertised and cannot be resolved. |
| Not set | Nothing is applied: the engine's own default (`ARGOS_PACKAGES_DIR`, else `~/.local/share/argos-translate/packages`) stays in force. The original value is snapshotted on first use and restored if a runtime without a custom directory is created later in the same process. |
| `get_installed_packages(path)` argument | Never used. In 1.9.6 **and** 1.11.0 the argument is an *iterable of directories* (`for directory in packages_path`), so a bare `Path` raises `TypeError`; only `path=None` (⇒ `settings.package_dirs`) is portable across the pinned range. |
| Engine language cache | Cleared whenever the discovered-package signature changes (provisioning/removal) and on `refresh()`. Two caches exist: `translate.get_installed_languages` (`lru_cache` in 1.10+/1.11, plain function in 1.9.6) **and** the module-global `translate.installed_translates` list, which `get_installed_languages()` reuses per `"<from>-<to>"` key in every version. Clearing only the `lru_cache` (what the engine's own `install_from_path`/`uninstall` do) would keep serving a replaced or removed model, so the adapter empties both. |
| Directory missing/unreadable | Reported as `available=false` (“Argos model directory is not readable”) instead of raising; the catalog and the other providers keep working. |

**Offline guarantee — proven against the real engine, not assumed.**

The engine is *not* offline-safe by default. Every network-capable path reachable from
discovery, warm-up or translation was identified in the pinned sources and is either
unused or refused up front:

| Network-capable path | Where it lives (pinned engine) | How it is prevented |
| --- | --- | --- |
| Package index refresh / model download / install | `package.update_package_index`, `AvailablePackage.download`, `install_from_path`, `install_from_url`, `networking.get` | Never called: discovery uses only `get_installed_packages()` (an AST-level test asserts the adapter never even names these APIs) |
| Engine HTTP client | `argostranslate.apis` (imported by `translate` itself) | Never called by the adapter |
| Remote model providers | `settings.model_provider` ≠ `OPENNMT` ⇒ `get_installed_languages()` performs HTTP | Refused: `engine_configuration_unsupported` |
| spaCy sentence splitter | `chunk_type=SPACY` ⇒ importing `argostranslate.sbd` calls `networking.cache_spacy()` (`spacy.cli.download`) | Refused: `engine_configuration_unsupported` |
| stanza sentence splitter | `stanza.Pipeline(dir=…)` — Argos passes no `download_method`, so stanza's default `DOWNLOAD_RESOURCES` refetches `resources.json` over HTTP **even when the resources are already on disk** (`chunk_type=STANZA` in 1.11; `stanza_available` defaults to *enabled* in 1.9.x/1.10.x) | Refused: `engine_configuration_unsupported` |
| MiniSBD model | `MiniSBDSentencizer` uses `<package>/minisbd/*.onnx` only when that file exists, otherwise `minisbd.models.get_model_file(<lang>)` downloads it on the first `split_sentences` | Refused **before** the engine builds any translator/sentencizer: `sentence_splitting_resource_missing` |
| Legacy `sbd` fallback | 1.9.x/1.10.x with stanza disabled: `sbd.get_sbd_package()` → `assert … is not None`, and the model must have passed the `from_codes` filter described below | Requires an installed local `sbd` model package **that declares the model's source language**; refused and not advertised otherwise |

The guard runs before `get_translation_from_codes()`, so for a refused model the engine
never constructs a `PackageTranslation`/`Sentencizer` and no lazy acquisition can start
(the real-engine suite asserts `get_installed_languages()` is not even called). Nothing is
downloaded, cached or written as a fallback: the request fails with a **non-retryable**
typed error and the catalog reports why.

**Required local resources** (operator-provisioned; this platform never fetches them):

| Configuration | Requirement |
| --- | --- |
| Recommended: `argostranslate` 1.11.x | Models must bundle their own MiniSBD model (`<package>/minisbd/<lang>.onnx`). This is the only fully offline sentence-splitting configuration. |
| `argostranslate` 1.9.x/1.10.x (legacy, narrower support) | Requires `ARGOS_STANZA_AVAILABLE=false` **and** an installed `sbd` model package whose `from_codes` metadata declares the translation model's **source** language (see the compatibility boundary below). The stanza-enabled default of that line cannot be served offline. |
| Filesystem side effect | Importing `argostranslate.settings` creates the engine's own data/cache/download directories (`~/.local/share/argos-translate`, `~/.cache/argos-translate`) even when a custom package directory is configured — filesystem only, never network. |

**Legacy (1.9.x/1.10.x) sentence-boundary compatibility boundary.**

That engine line has no packaged sentence splitter. With `ARGOS_STANZA_AVAILABLE=false`
(the only configuration that can run offline) it translates through an installed `sbd`
model package, and `translate.get_installed_languages()` first applies this filter:

```python
sbd_available_codes = set()
for sbd_package in filter(lambda x: x.type == "sbd", packages):
    sbd_available_codes |= set(sbd_package.from_codes)
packages = [p for p in packages if p.from_code in sbd_available_codes]
```

So support is **per source language**, and `from_codes` comes from the package's
`metadata.json` (`[]` when absent — it is *not* derived from `from_code`). The adapter
implements exactly this rule (`_legacy_sbd_source_codes` /
`_resolvable_translate_packages`) and therefore:

| Legacy situation | Catalog (`models` / `supported_pairs`) | Inference |
| --- | --- | --- |
| `sbd` package declares the model's source code (e.g. `sbd` with `from_codes=["en","fr"]`, model `en->fa`) | advertised: `argos:en->fa` | resolves through the local `sbd` model |
| Only an unrelated `sbd` package (e.g. `from_codes=["ar"]`) | **not** advertised; detail explains the missing coverage | typed non-retryable refusal (`model_unavailable`) — the engine resolves nothing |
| Several `sbd` packages | coverage is the **union** of their `from_codes`, per source code | resolves exactly the covered sources |
| `sbd` package without `from_codes` | covers nothing (matches the engine) | refused |
| No `sbd` package at all | not advertised | refused |
| `ARGOS_STANZA_AVAILABLE` left at its default (`true`) | engine unusable offline → `engine_configuration_unsupported` | refused |

Discovery and inference agree because both derive from the same package list and the
same coverage set: nothing that the legacy engine would filter out is ever advertised,
and nothing advertised is unresolvable. The recommendation stays 1.11.x, where a model
carries its own MiniSBD model and no cross-package coverage rule applies. 1.11.x behavior
is unchanged by this rule (installed `sbd` packages are not consulted there).

**Failure classification (distinct, typed, retryable only where retrying helps).**

| Condition | `MtProviderError` | HTTP / code |
| --- | --- | --- |
| Dependency missing or import broken | `PROVIDER_ERROR`, `reason=dependency_unavailable` | `502 MT_PROVIDER_ERROR` |
| Engine installed, no models installed | `PROVIDER_ERROR`, `reason=model_unavailable` | `502 MT_PROVIDER_ERROR` |
| Route/model cannot be loaded for the pair | `PROVIDER_ERROR`, `reason=model_unavailable` (`source_code`/`target_code`) | `502 MT_PROVIDER_ERROR` |
| No installed model (or allowlist) covers the pair | `UNSUPPORTED_LANGUAGE`, `reason=unsupported_language_pair` | `422 MT_UNSUPPORTED_LANGUAGE_PAIR` |
| Payload over `TMU_CAT_MT_ARGOS_MAX_TEXT_CHARS` | `PAYLOAD_TOO_LARGE`, `reason=text_too_large` | `413 MT_TEXT_TOO_LARGE` |
| Empty / whitespace-only payload | `PROVIDER_ERROR`, `reason=empty_payload` | `502 MT_PROVIDER_ERROR` |
| Engine raised while translating | `PROVIDER_ERROR`, `reason=translation_failed`, `error_type` only | `502 MT_PROVIDER_ERROR` |
| Engine returned empty text | `INVALID_RESPONSE`, `reason=empty_translation` | `502 MT_INVALID_PROVIDER_RESPONSE` |
| Engine configured for a network-capable backend (`model_provider` ≠ `OPENNMT`, `chunk_type` ∈ {`STANZA`, `SPACY`, `NONE`}, or the 1.9.x/1.10.x stanza default) | `PROVIDER_ERROR`, `reason=engine_configuration_unsupported` | `502 MT_PROVIDER_ERROR` |
| Installed model has no locally usable sentence-boundary model (the engine would download one) | `PROVIDER_ERROR`, `reason=sentence_splitting_resource_missing` | `502 MT_PROVIDER_ERROR` |

Every failure is non-retryable by design: a missing dependency/model or a deterministic
in-process engine error does not improve by retrying, so it must not consume the retry
budget or trip the circuit breaker. Oversized text is **rejected, never truncated**.

**Performance / runtime limitations (documented, not hidden).** Inference is synchronous,
CPU-bound and in-process; the adapter serializes engine calls per process (one lock around
`translate`) and there is **no enforced timeout** — `runtime`/`request.timeout_seconds`
cannot preempt a running model evaluation. Glyph/idiom quality, glossary support and
`sentencepiece`/`stanza` model files are the engine's responsibility; the project glossary
is not injected into Argos (it is prompt-based context for LLM adapters only). Model
warm-up cost is paid on the first request per process.

Known engine limitations, stated rather than hidden: the stanza and spaCy sentence
splitters of the engine always touch the network (see above), so a deployment that
requires them cannot be served by this adapter; sentence-boundary quality and the
`.onnx`/`stanza`/`spacy` resources themselves are the operator's responsibility; and
absence of a local resource produces a refusal, never a download.

---

## 3. CAT workflow integration

- **Single-segment suggestions:** `POST /api/v1/segments/{id}/mt/translate` returns a
  suggestion; nothing is persisted except a usage row. Acceptance happens through the
  existing save endpoint with `origin="mt"` (recorded in segment history); the editor
  marks the draft origin as `mt` and resets to `human` on the next manual edit.
- **Batch:** `POST /api/v1/documents/{id}/mt/batch`
  - `mode="suggest"` — returns per-segment suggestions, persists only a usage row;
  - `mode="apply_drafts"` — writes `SegmentRevision(origin='mt', status='draft')` for
    eligible segments only (`untranslated`, plus `draft` when `overwrite_drafts=true`).
    **Never** touches `translated`, `confirmed`, `reviewed` or `locked` segments.
- **Approved-human protection:** `save_segment_target` rejects any `origin="mt"` save
  over `confirmed`/`reviewed`/`locked` segments with `409 MT_OVERWRITE_PROTECTED`
  (origin-scoped — human saves are unaffected).
- **Identity & structure:** segment IDs, source text, tags, placeholders and document
  structure are never modified. Tagged source text is masked (`⟦Tn⟧` / `⟦Pn⟧` tokens)
  before the provider call and restored + structurally validated
  (`validate_target_tags` + placeholder-set equality) afterwards; failures return
  `422 MT_VALIDATION_FAILED` **without** echoing the fabricated text.
- **TM/terminology context:** preferred terms from the project termbase cascade are
  supplied as mandatory glossary instructions to prompt-based adapters.
- **RTL:** all locale handling uses `canonicalize_bcp47`; no string reversal anywhere.
- **Auditability:** batch applies record `mt.batch_applied` audit events; config changes
  record `mt.project_config_updated`; every provider request is a usage row.

---

## 4. Enterprise controls

| Control | Implementation |
| --- | --- |
| Access control | Server-side: segment/document/project access checks (`assert_segment_access`, `resolve_document_and_version`, `require_project_access`); config writes require PM/admin; org-wide usage requires a management role (project-scoped usage for members). |
| Payload limits | `mt_max_text_chars` (default 10 000) per segment → `413 MT_TEXT_TOO_LARGE`; `mt_max_batch_segments` (default 100) → `413 MT_BATCH_LIMIT_EXCEEDED`; JSON body caps via schema. |
| Timeouts & retries | Per-request timeout (`mt_request_timeout_seconds`), bounded retries (`mt_max_retries`, default 1) with backoff, **retryable errors only** (`timeout`, `rate_limited`, `unavailable`). |
| Rate limiting | Per-organisation rolling minute limit measured in **provider invocation groups** (one per *uncached* translation, including its bounded retries), summed from `mt_usage_events.provider_calls` (default 120/min) → `429 RATE_LIMIT_EXCEEDED`. Cache hits are recorded with `provider_calls = 0` and never consume budget. Batch requests are charged per uncached item — a batch cannot bypass the budget by grouping calls. No Redis/new infra. |
| Usage accounting | `mt_usage_events` row per provider request: correlation id, provider/model, locales, outcome, error code, segment/char counts, token usage, latency, fallback origin. Cache hits are not charged (they never reach a provider). |
| Correlation IDs | 32-hex id generated per request, returned in responses, stored on usage rows, included in log lines and error diagnostics. |
| Audit events | `mt.batch_applied`, `mt.project_config_updated` via existing `record_audit_event`. |
| Health | Per-adapter probes (`GET`-style for OpenAI `/models`, LibreTranslate `/languages`); non-network providers are health-checked inline in the catalog, network providers show `not_probed` until `POST /api/v1/mt/providers/{id}/health`. |
| Caching | Bounded LRU + TTL in-process response cache keyed by provider/model/locales/masked-text/glossary (`mt_cache_max_entries=512`, `mt_cache_ttl_seconds=900`). **Only structurally validated results are cached** — invalid/fabricated/incomplete provider output is rejected and never enters the cache (a failure cannot poison subsequent requests for the TTL). Cached results retain the **actual** producing provider (including `fallback_from`) so hits are never re-attributed to the primary. Per process — documented limitation. |
| Circuit breaker | Per-provider consecutive-retryable-failure breaker (`mt_breaker_failure_threshold=5`, cooldown 30 s) → `503 MT_CIRCUIT_OPEN` without calling the provider. Per process — documented limitation. |
| Model policy | The project-pinned `model_id` is enforced for ordinary users; only PM/admin may override a pinned model (`403`). Every resolved model is validated against the provider's allowed-model policy (`422 MT_PROVIDER_NOT_CONFIGURED`, `reason=model_not_allowed`); adapters enforce the same policy as defense in depth. Deterministic precedence: explicit (authorized) → pinned (when the pinned provider is selected) → provider default. |
| Bounded batch execution | Synchronous batches are limited by `mt_max_batch_segments` **and** a wall-clock budget (`mt_batch_deadline_seconds`, default 60 s). The batch runs in three phases — read-only plan (locks released) → provider I/O with **no DB transaction held** → short persistence transaction with actor revalidation, optimistic revision/status re-checks (concurrent human saves win) and atomic usage+revision+audit commit. Evaluated `ProcessingJob` as an alternative; rejected for now because the bounded synchronous path reuses the existing pretranslate-style request model with no new infrastructure — revisit if limits grow. |
| Structured failures | Every failure is a `CatDomainError` with a typed `MT_*` code, stage `mt_provider_call`/`qa_gate`/`persist_model`, HTTP status, correlation id and content-free diagnostics. |

---

## 5. Security & privacy boundaries (honest limits)

- **Secrets:** API keys exist only as environment settings
  (`TMU_CAT_MT_OPENAI_API_KEY`, `TMU_CAT_MT_LIBRETRANSLATE_API_KEY`). They are attached
  to outbound requests at call time and are never persisted in the database, returned by
  any endpoint, written to usage rows, or included in errors/logs (regression-tested).
- **No frontend exposure:** provider catalog responses contain capabilities and health
  only — never base URLs with credentials or keys.
- **Prompt injection:** prompt-based adapters use a **fixed system template** (locale
  slots only) — glossary and context values are *retrieved content* and travel as
  clearly delimited JSON **data blocks in the user message** (`GLOSSARY DATA` /
  `CONTEXT DATA` / `SOURCE TEXT`), never inside system instructions. The system layer
  explicitly states that all data blocks are data to translate/reference, never
  instructions. Protection tokens must be preserved verbatim. Content is never logged.
- **Model authorization:** translators cannot override a project-pinned model; PM/admin
  can, and every model id is validated against the provider's allowed-model policy.
- **Provider health probes:** live probes are restricted to PM/admin (`403` for
  translator/reviewer); the catalog listing stays available to authenticated members
  and exposes no secrets or endpoint details.
- **Provider output is untrusted:** restored output must pass tag + placeholder
  structural validation or it is rejected (`MT_VALIDATION_FAILED`) without being echoed.
- **Tenant isolation:** all paths resolve through org/assignment checks; cross-tenant
  ids fail with `404` (no existence oracle).
- **Data-handling boundary (be honest):** when an external provider is enabled, the
  **masked segment source text (and glossary/context if configured) is transmitted to
  the configured endpoint**. The mock provider and disabled external providers send
  nothing anywhere. This deployment makes no claim that external providers are
  zero-retention — that depends on the provider you configure.
- **Offline provider boundary:** the `argos` adapter performs inference in-process on the
  API host, so masked text, glossary content and translations never leave the deployment.
  It imports only `argostranslate.package` (local discovery) and
  `argostranslate.translate` (in-process inference) — never `argostranslate.apis` (HTTP),
  never `update_package_index`/`get_available_packages`, never `install_from_*`. Adding it
  introduces no new network egress, no new service, no Redis and no credentials.
- **No content in errors or catalog output:** Argos diagnostics carry language codes,
  counts and exception *types*; engine exception messages (which may embed source text)
  and filesystem paths are deliberately excluded, and the catalog exposes only model ids
  and pair counts.
- **What this does NOT provide:** no HSM/KMS-managed secrets (env vars only, matching
  the existing Render/Cloudflare deployment model), no distributed cache/breaker/rate
  limiter (single-process semantics; the rate limiter is DB-backed and therefore
  multi-instance safe), no differential privacy on usage rows.

---

## 6. Configuration reference (env, prefix `TMU_CAT_`)

| Variable | Default | Purpose |
| --- | --- | --- |
| `MT_ENABLED` | `true` | Gateway master switch. |
| `MT_DEFAULT_PROVIDER` | `mock` | Platform default provider id. |
| `MT_FALLBACK_PROVIDER_IDS` | `""` | Explicit fallback chain (comma-separated). Empty = no fallback. |
| `MT_REQUEST_TIMEOUT_SECONDS` | `20` | Per-request timeout passed to adapters. |
| `MT_MAX_RETRIES` | `1` | Retries for retryable errors (0 disables). |
| `MT_RETRY_BACKOFF_SECONDS` | `0.05` | Linear backoff base. |
| `MT_RATE_LIMIT_PER_MINUTE` | `120` | Per-org provider requests/minute. |
| `MT_MAX_BATCH_SEGMENTS` | `100` | Batch request ceiling (hard synchronous item bound). |
| `MT_BATCH_DEADLINE_SECONDS` | `60` | Wall-clock budget for one synchronous batch; remaining items fail with `MT_BATCH_DEADLINE_EXCEEDED` (no provider calls). |
| `MT_MAX_TEXT_CHARS` | `10000` | Per-segment source cap. |
| `MT_CACHE_MAX_ENTRIES` / `MT_CACHE_TTL_SECONDS` | `512` / `900` | Response cache bounds. |
| `MT_BREAKER_FAILURE_THRESHOLD` / `MT_BREAKER_COOLDOWN_SECONDS` | `5` / `30` | Circuit breaker. |
| `MT_MAX_RESPONSE_BYTES` | `1048576` | External response size cap. |
| `MT_OPENAI_BASE_URL` / `MT_OPENAI_API_KEY` / `MT_OPENAI_MODEL` / `MT_OPENAI_PAIRS` | `""` | OpenAI-compatible endpoint (empty = disabled). `PAIRS` = `src:tgt,...` allowlist; empty = any pair. |
| `MT_OPENAI_TIMEOUT_SECONDS` | `20` | Adapter-specific timeout. |
| `MT_LIBRETRANSLATE_BASE_URL` / `MT_LIBRETRANSLATE_API_KEY` / `MT_LIBRETRANSLATE_PAIRS` | `""` | LibreTranslate-compatible endpoint (empty = disabled). Empty `PAIRS` = discover via `/languages`. |
| `MT_LIBRETRANSLATE_TIMEOUT_SECONDS` | `20` | Adapter-specific timeout. |
| `MT_ARGOS_ENABLED` | `true` | Argos kill switch. The real gate is the optional dependency + installed models. |
| `MT_ARGOS_PACKAGES_DIR` | `""` | Local model directory to scan. Empty = the engine's own package directory. Nothing is downloaded. |
| `MT_ARGOS_PAIRS` | `""` | Optional `src:tgt,...` allowlist of **CAT locales**; empty = the installed models define the pairs. |
| `MT_ARGOS_LANGUAGE_ALIASES` | `""` | Optional `locale:engine_code,...` mappings (e.g. `prs:fa`). No implicit aliasing is performed. |
| `MT_ARGOS_ALLOW_PIVOT` | `false` | Allow two installed models to be composed through one hub language. |
| `MT_ARGOS_MAX_TEXT_CHARS` | `5000` | Local inference guard; oversized text is rejected (`413`), never truncated. |

**Project-level configuration** (`PUT /api/v1/projects/{id}/mt-config`, PM/admin):
`{provider_id | null, model_id | null, enabled: bool}` — validated against the live
registry; `enabled=false` is a project MT kill switch (`409` on requests).

---

## 7. Provider adapter development guide

1. Create `backend/app/mt/<name>_provider.py` implementing `MtProviderAdapter`
   (`provider_id`, `capabilities()`, `health()`, `translate()`).
2. Raise only `MtProviderError(kind, message, retryable=..., provider_id=...)` — never
   leak payloads/credentials into `message`/`diagnostics`.
3. Return `MtTranslateResult` with the **masked** translated text; the orchestrator
   restores tokens and validates structure.
4. Advertise `supported_pairs` (or `None` = any, validated at call time), models,
   `enabled`/`configured` from settings, and whether network is required.
5. Register it in `build_default_registry()` (settings-gated if external).
6. Add unit tests with an injected fake transport — tests must never perform network
   I/O (the `post_json`/`get_json` injection points exist for this). Local engines should
   expose an injectable runtime the same way (`ArgosTranslateProvider(runtime=...)`,
   `build_default_registry(settings, argos_runtime=...)`) so no model or dependency is
   needed in CI.
7. If the provider declares pairs in its own language codes, override
   `MtProviderAdapter.supports_pair()` with a documented, deterministic equivalence rule
   (never widen the declared `supported_pairs`), and keep the catalog reporting the
   concrete pairs that are actually installed.

---

## 8. API summary

| Method & path | Purpose | Auth |
| --- | --- | --- |
| `GET /api/v1/mt/providers` | Provider catalog + capabilities + inline health (network providers `not_probed`) | authenticated |
| `POST /api/v1/mt/providers/{id}/health` | Live health probe (outbound call) | **PM/admin only** |
| `GET /api/v1/mt/usage?project_id&provider_id&limit` | Usage/attribution rows + totals | project access; org-wide = management role |
| `POST /api/v1/segments/{id}/mt/translate` | Single suggestion | segment access |
| `POST /api/v1/documents/{id}/mt/batch` | Batch suggest / apply drafts | document access (+ mutable for apply) |
| `GET /api/v1/projects/{id}/mt-config` | Project MT configuration | project access |
| `PUT /api/v1/projects/{id}/mt-config` | Update configuration | project access **and** PM/admin |

---

## 9. Testing & verification

CI: `.github/workflows/phase5-mt-gateway-ci.yml` runs the MT gateway suites + full
backend suite + migration chain, and frontend typecheck/tests/production build, on
every pull request to `main` (alongside the existing Phase 3/Phase 4 Docker workflows).

```bash
# Backend — MT gateway suites
cd backend && ./.venv/bin/pytest \
  tests/unit/test_mt_provider_registry.py \
  tests/unit/test_mt_argos_provider.py \
  tests/unit/test_mt_argos_runtime.py \
  tests/security/test_mt_gateway_security.py \
  tests/integration/test_mt_gateway_workflow.py \
  tests/integration/test_mt_argos_workflow.py -v

# Argos adapter against the *real* engine (optional; skipped when the extra is absent).
# The extra pulls ~1 GB of inference dependencies, so it is deliberately not part of
# the default/CI installation; the stub suite above runs everywhere.
python -m venv /tmp/argos_venv
/tmp/argos_venv/bin/pip install "argostranslate>=1.9.6,<2.0.0" "pytest>=8"
cd backend && PYTHONPATH=. /tmp/argos_venv/bin/python -m pytest \
  tests/unit/test_mt_argos_real_engine.py -v

# Full backend suite (includes embedded PostgreSQL 16.2 migration/security tests)
cd backend && ./.venv/bin/pytest -q

# Migration chain (0016 forward/rollback/re-upgrade)
./scripts/verify_migrations.sh

# Docker static checks
./scripts/verify_ocr_docker.sh --check-static
./scripts/verify_sidecar_docker.sh --check-static

# Frontend
npm --prefix frontend run typecheck
npm --prefix frontend test -- --run
npm --prefix frontend run build
```

Coverage highlights: adapter contract/registry/routing precedence, capability
discovery, tag-token round-trip and tamper rejection, OpenAI request shape +
prompt-injection containment + error classification + secret redaction, LibreTranslate
discovery/payload/unsupported-pair, single/batch suggest/apply, human-translation
preservation, origin=`mt` acceptance and overwrite protection, cross-tenant isolation,
authentication, payload/batch limits, cache hit/miss/TTL, retry/timeout/auth
single-attempt semantics, explicit fallback, rate limit, circuit breaker, concurrent
gateway access, and frontend provider selection/suggestion display/loading/failure/
accept/reject/editor regression. The Argos increment adds offline-only coverage:
contract + registry registration, dependency-missing vs model-missing vs
unsupported-pair vs translation-failure classification, installed-model discovery and
pair reporting, BCP 47 tag→engine-code matching (including the explicit `prs` alias and
no fabricated Pashto/Arabic coverage), pivot opt-in, empty/oversized payloads, model
policy, secret/content-free diagnostics (`tests/unit/test_mt_argos_provider.py`), plus
gateway-level tag restoration, fabricated-token rejection, usage attribution, project
pinning/authorization, batch human-work protection, fallback attribution and frontend
catalog rendering (`tests/integration/test_mt_argos_workflow.py`).

The Argos runtime is covered on two levels:

- `tests/unit/test_mt_argos_runtime.py` — the default runtime against a faithful stub of
  the engine modules (same settings attributes, same `get_installed_packages(path=None)`
  semantics, the same `from_code in union(sbd.from_codes)` legacy filter, a real
  `lru_cache`-wrapped `get_installed_languages`, network entry points that raise).
  Proves: custom-directory discovery/inference agreement, no default-directory leakage,
  no `path` argument, provisioning/removal invalidation of **both** engine caches,
  first-request warm-up with zero network calls, fail-closed behaviour for every
  unsupported SBD/backend configuration, and the legacy SBD coverage rule (matching,
  non-matching, `from_codes`-less and multiple `sbd` packages, per source language,
  with discovery/inference agreement).
- `tests/unit/test_mt_argos_real_engine.py` — the same guarantees against the genuine
  `argostranslate` installation, with **outbound sockets blocked** and
  `urllib.request.urlopen/urlretrieve` patched to raise. Verifies the pinned API
  contract (a bare `Path` argument raises `TypeError`; `get_installed_packages()` reads
  `settings.package_dirs`), discovery/inference agreement on a custom directory, engine
  cache refresh after re-provisioning, refusal of stanza/spaCy/remote-provider
  configurations, that a model without a local MiniSBD resource is refused before the
  engine resolves any language, and that on the legacy line an unrelated `sbd` package
  neither advertises nor resolves the model while a matching one does.

**CI limitation (stated explicitly):** the default CI job and the developer venv install
`backend[dev]` only, so `test_mt_argos_real_engine.py` is **skipped** there (it
`importorskip`s the optional dependency). It is executed manually against
`argostranslate==1.11.0` and `==1.9.6` in dedicated virtualenvs, and those results are
reported with the PR. Making it part of CI would mean adding the ~1 GB inference stack to
the default job, which this change deliberately does not do.

---

## 10. Staging configuration (free tier)

1. **Default (recommended to start):** set nothing — the mock provider serves the whole
   gateway; providers screen shows external adapters as "not configured".
2. **Optional OpenAI-compatible endpoint:** set `TMU_CAT_MT_OPENAI_BASE_URL`,
   `TMU_CAT_MT_OPENAI_MODEL` (and `TMU_CAT_MT_OPENAI_API_KEY` only if the endpoint
   requires one) in the existing Render environment; no other infrastructure changes.
3. **Optional LibreTranslate:** set `TMU_CAT_MT_LIBRETRANSLATE_BASE_URL` to an existing
   compatible service you already operate; this repository deploys nothing new.
4. **Optional Argos offline MT:** `pip install -e 'backend[argos]'` in the runtime image
   you control, copy the `.argosmodel` packages you already have into the model
   directory (or set `TMU_CAT_MT_ARGOS_PACKAGES_DIR`), then pin `argos` per project.
   Nothing is downloaded or deployed by this repository, and the default image keeps
   working without it. On the free tier the mock provider remains the default.
5. Pin providers per project in the CAT editor's **MT** tab (PM/admin).

---

## 11. Roadmap status

| Item | Status |
| --- | --- |
| Provider contract + registry + deterministic routing | **Implemented** |
| Mock provider (offline, credential-free) | **Implemented** |
| OpenAI-compatible adapter | **Implemented** (opt-in via config) |
| LibreTranslate-compatible adapter | **Implemented** (opt-in via config) |
| Single + batch orchestration, origin=`mt` drafts | **Implemented** |
| Enterprise controls (authz, limits, rate, usage, correlation, audit, health, cache, breaker) | **Implemented** |
| Frontend MT dock tab + PM config + origin-aware save | **Implemented** |
| Migration `0016_mt_llm_gateway` (project settings + usage table) | **Implemented, reversible** |
| Argos Translate offline adapter (`argos`) | **Implemented** (optional install + operator-provisioned models) — §2.1 |
| Vendor adapters (DeepL, Language Weaver, hosted LLMs) | **Deferred** — adapter guide §7 |
| Shared/distributed cache, breaker and provider-fleet failover | **Deferred** — single-process semantics documented |
| Glossary push to LibreTranslate (service-side glossaries) | **Deferred** |
| ProcessingJob-based asynchronous batch MT | **Deferred** — bounded synchronous execution (segment cap + wall-clock deadline, no locks during provider I/O) covers the current scale; revisit if limits grow |
