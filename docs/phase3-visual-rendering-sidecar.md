# Post-v1 Phase 3 — Isolated Headless LibreOffice Visual Rendering Sidecar

This document specifies the architecture, format capability matrix, defense-in-depth security boundary, font availability telemetry, API contracts, zero-dollar hosting constraints, and operational runbook for **Tier-2 Visual Layout Preview** (`Report §5.6, §18.1–18.2, §24.1, §27.1–27.4`).

---

## 1. Architectural Separation (`tmu-cat-api` vs `tmu-render-sidecar`)

Headless LibreOffice (`soffice.bin`) is a multi-hundred-megabyte C++ native office suite that parses untrusted complex document binaries and consumes 300–900 MiB RSS under pagination/calc/slide layout workloads. In accordance with `Report §5.6` and `§24.1`:

1. **Never inside the CAT API process:** The FastAPI backend (`backend/app/`) never imports or spawns `soffice` and adds **zero** C++ rendering dependencies to `backend/pyproject.toml` `[project.dependencies]` or the root `Dockerfile`.
2. **Isolated `sidecar/` container (`tmu-render-sidecar`):** Runs in its own hardened Debian Bookworm container (`sidecar/Dockerfile`) on a Docker `internal: true` network (`render_internal`) reachable only by the `tmu-cat-api` container via constant-time HMAC/shared-secret header `X-TMU-Render-Token`.
3. **Asynchronous `ProcessingJob` + `ArtifactStore` pipeline:**
   - Enqueueing a preview creates a `ProcessingJob` (`job_type='render_preview'`) and a `VisualPreviewRender` (`visual_preview_renders`, migration `0014_visual_rendering_sidecar`).
   - `VisualPreviewRenderWorker` reconstructs a transient candidate package in memory (`reconstruct_document_package`) without mutating `SourceFileVersion` or `ExportDelivery`, dispatches over HTTP multipart to `POST /v1/render` on the sidecar, verifies returned PDF & per-page PNG SHA-256 digests, and stores them in `ArtifactStore` (`kind='preview'`).

---

## 2. Explicit Format Capability Matrix

Every format ingested by the Phase 2 multi-format CAT pipeline is explicitly classified in both `sidecar/tmu_render_sidecar/capability_matrix.py` and `backend/app/services/visual_preview_service.py` (enforced by parity tests):

| Format | Classification | Export Filter / Adapter | Honest Fidelity & Limitations |
|---|---|---|---|
| `.docx` | `supported_native` | `pdf:writer_pdf_Export` | Paginated via LibreOffice Writer (`Tier 2`). Tables, headers/footers, and RTL (`fa-AF`, `ps-AF`, `ar`) runs are rendered; line breaks may shift slightly vs Microsoft Word desktop when proprietary fonts are substituted. |
| `.xlsx` | `supported_native` | `pdf:calc_pdf_Export` | Rendered across visible worksheets via LibreOffice Calc (`Tier 2`). Wide sheets split across print pages according to workbook `pageSetup`. Formulas are never network-recalculated. |
| `.pptx` | `supported_native` | `pdf:impress_pdf_Export` | Rendered slide-by-slide via LibreOffice Impress (`Tier 2`) preserving 16:9 / 4:3 slide aspect ratios, shapes, and tables. Speaker notes remain inspectable in Tier-1 Structural Preview. |
| `.html` / `.htm` | `supported_via_adapter` | `pdf:writer_web_pdf_Export` (`html-offline-sanitized-v1`) | Sanitized offline print-layout adapter (`Tier 2`). Strips `<script>`, `<iframe>`, `<object>`, `<embed>`, `<base>`, `<link>`, `<meta http-equiv>`, `on*` attributes, external `http(s):`/`file:`/`//` URLs, and CSS `@import`/non-inline `url(...)` before conversion. Represents static print pagination, **not** an interactive Chromium/Gecko browser viewport. |
| `.xml` | `unsupported` | Rejected (`422 VISUAL_PREVIEW_FORMAT_UNSUPPORTED`) | Arbitrary XML trees lack an authoritative visual stylesheet (`XSL-FO`/CSS). Never rendered as misleading raw text; Tier-1 Structural Preview remains active. |
| `.md` / `.markdown` | `unsupported` | Rejected (`422 VISUAL_PREVIEW_FORMAT_UNSUPPORTED`) | Plain-text Markdown has no intrinsic page geometry or typography outside its target publishing theme. Tier-1 Structural Preview renders headings, lists, blockquotes, and GFM tables safely. |
| `.json` | `unsupported` | Rejected (`422 VISUAL_PREVIEW_FORMAT_UNSUPPORTED`) | Key/value localization bundles have no visual page layout. Tier-1 Structural Preview inspects RFC 6901 JSON Pointer paths and placeholders. |

---

## 3. Mandatory Security Controls (`Defense-in-Depth`)

Untrusted source documents and candidate target reconstructions pass through seven enforcement layers:

1. **Container & Network Isolation (`sidecar/Dockerfile`, `docker-compose.sidecar.yml`):**
   - Runs as non-root `tmu_renderer` (`UID=10001`, `GID=10001`).
   - Attached exclusively to `render_internal` (`internal: true` — zero external internet egress) plus belt-and-suspenders proxy blackhole env vars (`http_proxy=http://127.0.0.1:9`).
   - Read-only container root filesystem (`read_only: true`) with `noexec,nosuid,nodev` `tmpfs` scratch mount on `/tmp`, `cap_drop: [ALL]`, `security_opt: [no-new-privileges:true]`, `pids_limit: 128`, and `mem_limit: 1536m`.
2. **Pre-Conversion Input Guard & Offline Sanitizer (`security_guard.py`):**
   - Enforces `max_input_bytes` (`25 MiB`), ZIP entry count (`<= 2500`), expanded byte cap (`<= 100 MiB`), and compression ratio (`<= 100:1`).
   - Rejects encrypted Office containers (`OLE2` + `EncryptedPackage` -> `RENDER_ENCRYPTED_DOCUMENT_UNSUPPORTED`), legacy binary `.doc/.xls/.ppt` (`RENDER_LEGACY_BINARY_UNSUPPORTED`), VBA/macros (`vbaProject.bin`, `macrosheets` -> `RENDER_MACRO_DISALLOWED`), path traversal, symlinks, nested archives, and XML `<!ENTITY` / external `SYSTEM`/`PUBLIC` DTDs (`RENDER_XML_ENTITY_OR_DTD_DISALLOWED`).
   - Neutralizes external non-hyperlink OOXML relationships (`TargetMode="External"`) and dangerous Word fields (`DDE`, `DDEAUTO`, `INCLUDEPICTURE`, `INCLUDETEXT`, `IMPORT`, `LINK`, `DATABASE`) before `soffice` opens the archive.
3. **Locked-Down Per-Job LibreOffice Profile (`soffice_runner.py`):**
   - Every render creates a `0700` per-job directory (`in/`, `out/`, `profile/`, `home/`, `tmp/`) and writes `profile/user/registrymodifications.xcu` enforcing `MacroSecurityLevel=3`, `DisableMacrosExecution=true`, `BlockUntrustedRefererLinks=true`, and Writer/Calc `Update/Link=0/2` (disabled).
4. **Zero Shell Interpolation & Process-Group Resource Limits:**
   - Invokes `[soffice_path, "--headless", "--invisible", ...]` with `shell=False` and fixed filename `document.<ext>` (`0400` read-only).
   - Starts in a dedicated POSIX session/process group (`start_new_session=True`) with `RLIMIT_CORE=0`, `RLIMIT_CPU`, `RLIMIT_FSIZE`, and `RLIMIT_NOFILE`.
   - On wall-clock timeout (`conversion_timeout_seconds`, default `25s`), sends `os.killpg(proc.pid, signal.SIGKILL)` so both `soffice` and child `soffice.bin` processes terminate immediately.
5. **Bounded PDF Verification & Rasterization (`rasterizer.py`):**
   - Verifies `%PDF-` signature, `max_pdf_bytes` (`40 MiB`), `max_pages` (`60`), per-page pixel ceiling (`<= 16 MP`), and `max_total_output_bytes` (`64 MiB`) via `pypdf` + `pypdfium2`.
6. **Unconditional Scratch Cleanup & Error Redaction:**
   - `shutil.rmtree(job_dir, ignore_errors=True)` runs in `finally:` on success, error, crash, and timeout.
   - `sanitize_diagnostic_text()` strips filesystem paths (`/tmp/...`, `/app/...`, etc.) and never exposes stack traces, environment variables, or tokens.
7. **Authenticated, Tenant- & Assignment-Isolated Serving:**
   - Preview creation, state inspection, PDF download, page PNG streaming, and `/api/v1/artifacts/{id}/download` (`kind='preview'`) require a valid server-verified Bearer session, enforce `organisation_id` isolation, enforce linguist `SourceFileVersion` assignment (`404` uniform hiding when unassigned), and block `client` portal accounts (`403`).

---

## 4. Font Availability Telemetry & Dari / Pashto (`fa-AF`, `ps-AF`) RTL Support

### Bundled Open-Source Fonts in `sidecar/Dockerfile`
- **Arabic / Dari / Pashto RTL:** `Noto Naskh Arabic`, `Noto Sans Arabic`, `Amiri`, `DejaVu Sans` (verified Unicode `cmap` coverage for Persian/Dari `پ چ ژ گ ی` and Pashto `ټ ډ ړ ږ ښ ځ څ ڼ ۍ`).
- **Metric-Compatible Office Replacements:** `Carlito` (Calibri metric-compatible), `Caladea` (Cambria metric-compatible), `Liberation Sans / Serif / Mono` (Arial / Times New Roman / Courier New metric-compatible).
- **Pan-Unicode & CJK:** `Noto Sans`, `Noto Serif`, `Noto Sans CJK`.

### What Font Telemetry Reports (`font_telemetry.py`)
Each completed render inspects:
1. `requested_document_fonts`: explicit font families declared in OOXML (`word/fontTable.xml`, `w:rFonts`, `xl/styles.xml`, `ppt/slides/*.xml`) or HTML CSS `font-family`.
2. `available_document_fonts` & `missing_document_fonts`: cross-referenced against installed TrueType/OpenType family tables scanned via `fontTools`.
3. `pdf_embedded_fonts` & `inferred_fallback_fonts`: `/BaseFont` resources actually embedded by LibreOffice into the output PDF.
4. `rtl_dari_pashto_font_available` & `rtl_dari_pashto_capable_families`: verified installed fonts supporting Dari and Pashto codepoints.

### Honest Substitution-Detection Limitations
LibreOffice `--headless --convert-to pdf` does **not** emit a machine-readable per-glyph or per-run font fallback trace:
- Style/theme-inherited fonts (`+mj-lt`, `+mn-cs`) without explicit family strings in XML are resolved internally by LibreOffice.
- Even when a requested family is installed, individual missing codepoints fall back through `fontconfig` silently.
- Telemetry therefore surfaces `detection_limitations` explicitly in both the API payload and the frontend UI panel rather than claiming exact glyph-level substitution certainty.

### Adding Controlled Licensed or Custom Fonts to the Sidecar
1. Place vetted `.ttf` / `.otf` files into a host directory (never untrusted user-uploaded fonts).
2. Mount the directory read-only at `/opt/tmu-custom-fonts:ro` on the `tmu-render-sidecar` service in `docker-compose.sidecar.yml` (already included in `TMU_RENDER_FONT_DIRS=/usr/share/fonts,/usr/local/share/fonts,/opt/tmu-custom-fonts`), or copy into `/usr/local/share/fonts/tmu-custom/` in `sidecar/Dockerfile` and run `fc-cache -fv`.
3. Restart `tmu-render-sidecar` so the startup `fontTools` catalog re-indexes the added families.

---

## 5. API Endpoints & Configuration

### Backend HTTP Endpoints
- `GET /api/v1/documents/{document_id}/visual-preview?mode=target|source` — Returns format capability classification, `sidecar_configured`, `current_content_watermark_sha256`, and `latest_render` (including `is_stale`, pages, warnings, font telemetry, and environment metadata).
- `POST /api/v1/documents/{document_id}/visual-preview` — Enqueues (`202 Accepted`) or returns cached (`200 OK`) Tier-2 render (`{"mode": "target"|"source", "dpi": 144, "force_refresh": false}`). Returns `422 VISUAL_PREVIEW_FORMAT_UNSUPPORTED` for `.xml`/`.md`/`.json` and `503 VISUAL_PREVIEW_SIDECAR_UNAVAILABLE` when `TMU_CAT_RENDER_SIDECAR_URL` is unconfigured.
- `GET /api/v1/documents/{document_id}/visual-preview/renders/{render_id}/pdf` — Authenticated, SHA-256-verified PDF stream (`Cache-Control: private, no-store`).
- `GET /api/v1/documents/{document_id}/visual-preview/renders/{render_id}/pages/{page_number}.png` — Authenticated, SHA-256-verified PNG page stream.

### Key Environment Variables
| Variable | Service | Default | Purpose |
|---|---|---|---|
| `TMU_CAT_RENDER_SIDECAR_URL` | `tmu-cat-api` | `""` (disabled) | Internal URL of sidecar (e.g., `http://tmu-render-sidecar:8090`). |
| `TMU_CAT_RENDER_SIDECAR_SHARED_TOKEN` | `tmu-cat-api` | `""` | >=32-char secret sent as `X-TMU-Render-Token` (mandatory when URL is set in `staging`/`production`). |
| `TMU_CAT_RENDER_SIDECAR_TIMEOUT_SECONDS` | `tmu-cat-api` | `45.0` | HTTP client timeout waiting for sidecar response. |
| `TMU_RENDER_SHARED_TOKEN` | `tmu-render-sidecar` | `""` | Matching >=32-char secret validated via `hmac.compare_digest`. |
| `TMU_RENDER_CONVERSION_TIMEOUT_SECONDS` | `tmu-render-sidecar` | `25.0` | Hard wall-clock timeout before `os.killpg(..., SIGKILL)`. |
| `TMU_RENDER_MAX_CONCURRENT_RENDERS` | `tmu-render-sidecar` | `2` | Bounded concurrency semaphore preventing LibreOffice RAM spikes. |

---

## 6. Zero-Dollar Hosting Constraints & Hardware Sizing

- **Why Render Free Tier (`512 MiB` RAM) cannot host LibreOffice:** Render's free Web Service plan enforces a hard `512 MiB` cgroup memory limit and does not provide free private internal sidecar services. Running `uvicorn` + SQLAlchemy + headless `soffice.bin` + `PDFium` inside `512 MiB` triggers Linux OOM kills (`SIGKILL`) on multi-page `.docx`/`.pptx`/`.xlsx` files.
- **Graceful Degradation on Zero-Dollar Cloud Staging:** When `TMU_CAT_RENDER_SIDECAR_URL` is unset on the existing free Render staging API, `VisualPreviewRenderWorker` does not start (`0` extra threads, `0` background DB polling), Tier-1 Structural Preview works across all 7 formats without regression, and the Tier-2 tab honestly explains that the isolated LibreOffice sidecar is not configured in that 512 MiB runtime.
- **Recommended Hardware for Sidecar Deployment (Local Docker or Self-Hosted VM):**
  - `tmu-render-sidecar` container: **1.5 GiB – 2.0 GiB RAM**, **1–2 vCPU**, `tmpfs /tmp` (`512 MiB`).
  - `tmu-cat-api` container: **512 MiB – 1.0 GiB RAM**, **1 vCPU**.

### Local Multi-Container Runbook
`scripts/verify_sidecar_docker.sh` runs under an isolated Compose project (`tmu-sidecar-verify`) with a disposable temporary `/var/data` bind mount and tears down containers without `-v`, preserving any existing `tmu_cat_local_data` named volume:
```bash
export TMU_RENDER_SHARED_SECRET="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
./scripts/verify_sidecar_docker.sh
```
To run static service-name and cleanup safety checks without Docker:
```bash
./scripts/verify_sidecar_docker.sh --check-static
```
To keep the stack running interactively at `http://localhost:8000`:
```bash
KEEP_RUNNING=1 ./scripts/verify_sidecar_docker.sh
```
