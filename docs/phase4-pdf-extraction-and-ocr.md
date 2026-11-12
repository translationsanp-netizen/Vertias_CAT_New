# Post-v1 Phase 4 — Tiered PDF Extraction, Isolated OCR Worker, and Reflowed Translated-DOCX Tier

## 1. Architectural Overview & Zero-Cost Isolation Boundary (`Report §10.1–10.4`)

PDF is a fixed-coordinate page-description format, not a semantic flow markup container like OOXML (`.docx`, `.xlsx`, `.pptx`) or HTML5. Phase 4 implements an honest, three-tier PDF extraction and translation pipeline integrated into the canonical `SourceFileVersion` → `DocumentModel` → `DocumentNode` → `Segment` model while strictly protecting the 512 MiB Render Web Service memory ceiling:

1. **Tier 1 — Native PDF Text & Coordinate Extraction (`backend/app/filters/pdf/parser.py`):**
   - Inspects embedded glyph coordinates, font descriptors, text-rendering modes (`Tr`), ruled line geometry, and image coverage per page via `pdfplumber` (`pdfminer.six`) + `pypdf` **without** rasterizing native digital pages.
   - Evaluates `pdfplumber` vs `pypdf`: `pypdf` provides fast structural cross-reference/encryption/object-count/stream-expansion safety checks (`pdf_guard.py`) and content-stream graphics-state (`3 Tr` invisible text) inspection, while `pdfplumber` provides exact per-character `[x0, top, x1, bottom]` bounding boxes, font/size metadata, and ruled line geometry (`vertical_strategy="lines"`, `horizontal_strategy="lines"`).
2. **Tier 2 — Isolated Non-Root OCR Worker (`ocr_worker/`, `docker-compose.ocr.yml`):**
   - Runs outside the FastAPI web container as a separate unprivileged (`10002:10002`), read-only-rootfs (`read_only: true`), zero-egress (`internal: true` network) container wrapping **Tesseract 5 CLI** behind an extensible `OcrEngineAdapter` protocol (`TesseractCliEngineAdapter`).
   - Zero OCR binaries (`tesseract`, `leptonica`, `pdftoppm`, `soffice`) are installed in the production API `Dockerfile`. When `TMU_CAT_OCR_WORKER_URL` is unconfigured, digital PDFs continue to ingest and export via Tier 1 Native extraction while `GET /api/v1/ocr/capabilities` cleanly reports `configured: false, available: false`.
3. **Tier 3 — Per-Page Hybrid Selection, Duplicate Suppression & Versioned OCR Retry:**
   - Evaluates each page independently (`native`, `ocr`, `hybrid`, or `unreadable`).
   - Detects invisible legacy OCR text layers (`3 Tr` text-rendering mode in PDF content streams) and suppresses duplicate text (`duplicate_layer_suppressed = true`) when fresh OCR runs (`mode="hybrid"` or `mode="ocr"`), or deduplicates overlapping native/OCR regions via bounding-box IoU (`>= 0.40`) and normalized substring checks.
   - Supports authorized non-destructive reprocessing via `POST /api/v1/documents/{document_id}/pdf/reprocess-ocr`, creating a new active `SourceFileVersion` (`v2`, `job_type='pdf_ocr_reprocess'`) while preserving `v1` as `superseded` and carrying over confirmed/draft translations by normalized source match.

---

## 2. Page Routing Rules (`auto` | `native` | `hybrid` | `ocr`)

| Extraction Mode | Per-Page Selection Behavior | When OCR Worker Is Unconfigured |
|---|---|---|
| `auto` (default) | Extracts embedded text via Tier 1 Native; routes only low/no-text scan pages (`native_chars == 0` or `native_chars < pdf_low_text_char_threshold` with scan image coverage) to Tier 2 OCR. | Succeeds for digital PDFs and pre-OCR'd PDFs; fails closed (`422 PDF_SCANNED_OCR_UNAVAILABLE`) if all pages are unreadable image-only scans. |
| `native` | Forces Tier 1 Native extraction only; never calls the OCR worker. | Succeeds when embedded text exists; fails closed (`422 PDF_SCANNED_OCR_UNAVAILABLE`) on image-only scans. |
| `hybrid` | Routes both image-only scan pages and pages carrying invisible `3 Tr` legacy OCR layers (`is_ocr_candidate = true`) through fresh Tier 2 OCR, suppressing duplicate invisible layers while keeping crisp digital pages native. | Succeeds if no candidate pages exist; returns `503 OCR_WORKER_UNAVAILABLE` when candidate pages require OCR. |
| `ocr` | Forces Tier 2 OCR across all pages (or explicit `pages` subset during `reprocess-ocr`), suppressing any embedded native/invisible text on OCR'd pages. | Fails closed (`503 OCR_WORKER_UNAVAILABLE`). |

---

## 3. Canonical Bounding-Box Coordinate System & Provenance Schema

### 3.1 Coordinate System (`pdf_top_left_pt`)
Every persisted page, block, line, word, and segment bounding box uses a single normalized coordinate space:
- **Identifier:** `pdf_top_left_pt`
- **Format:** `[x0, top, x1, bottom]` in **PDF points (`1 pt = 1/72 inch`)**
- **Origin:** `(0, 0)` at the **top-left** corner of the effective page box (`CropBox` falling back to `MediaBox`), normalized for page rotation (`0°`, `90°`, `180°`, `270°`), with `0 <= x0 <= x1 <= width_pt` and `0 <= top <= bottom <= height_pt`.
- **OCR Pixel-to-Point Mapping:** `TesseractCliEngineAdapter` rasterizes each candidate page at bounded DPI (`default 200`, `72..300`) via `pypdfium2`, parses TSV word/line/block boxes in pixel coordinates, and projects them back into `[x0 / scale_x, top / scale_y, x1 / scale_x, bottom / scale_y]` in `pdf_top_left_pt` so native and OCR overlays share identical SVG `viewBox="0 0 {width_pt} {height_pt}"` geometry in `DocumentPreviewView`.

### 3.2 Relational Persistence (`0015_tiered_pdf_extraction_and_ocr`)
Migration `0015` adds `pdf_document_pages` (bringing schema coverage to `45` non-alembic tables) and extends `ck_jobs_type` (`pdf_ocr_reprocess`, `export_pdf_translated_docx`) and `ck_deliveries_format` (`pdf_translated_docx`, while keeping raw `'pdf'` rejected so PDF exports are never mislabeled as native PDF round-trips):
- `pdf_document_pages` stores per-page dimensions, rotation, `extraction_method` (`native` | `ocr` | `hybrid` | `unreadable`), `native_char_count`, `ocr_char_count`, `word_count`, `image_count`, `image_coverage_ratio`, `has_invisible_text_layer`, `duplicate_layer_suppressed`, `ocr_engine`, `ocr_engine_version`, `ocr_languages_json`, `ocr_dpi`, `ocr_duration_ms`, honest `ocr_confidence_mean` / `ocr_confidence_min` (`NULL` for native pages—never fabricated as `100%`), `blocks_provenance_json` (separate `raw_text` vs `normalized_text`, font/size, line/word bboxes), `warnings_json`, and cached `preview_image_artifact_id` (`Artifact(kind='preview')`).
- `DocumentNode.locator_json` records `page_index`, `page_number`, `bbox`, `coordinate_system`, `extraction_source`, `page_extraction_method`, `ocr_confidence_mean`, `raw_text`, `normalized_text`, `block_kind`, evidenced `table_coords`, and inline `tag_registry` without changing `Segment.natural_key` computation for any existing Phase 1/2 format.

---

## 4. Tesseract Language Packs & RTL Logical Order (`fa-AF`, `ps-AF`, `ar`, `en`)

### 4.1 Traineddata Discovery & Fail-Closed Language Enforcement
`ocr_worker/Dockerfile` installs Debian Bookworm `tesseract-ocr` 5.x and four language packs:

| BCP 47 Source Locale | Tesseract Pack | Script | Engineering & Linguistic Notes |
|---|---|---|---|
| `en`, `en-US`, `en-GB` | `eng` (`tesseract-ocr-eng`) | Latin | Standard LSTM English model (`eng.traineddata`). |
| `fa-AF` (Dari), `fa-IR`, `prs`, `fa` | `fas` (`tesseract-ocr-fas`) | Arabic-Persian | Upstream Tesseract ships ISO 639-3 `fas.traineddata` (Persian/Farsi) and does **not** ship a separate `prs.traineddata`. Mapped explicitly with a provenance note; human CAT review is recommended for Afghan Dari proper nouns and Yeh/Kaf conventions. |
| `ps`, `ps-AF` (Pashto) | `pus` (`tesseract-ocr-pus`) | Pashto-Arabic | Supports Pashto-specific letters (`ښ`, `ځ`, `څ`, `ډ`, `ړ`, `ږ`, `ڼ`, `ۀ`, `ۍ`). Low-DPI or stamped scans require human review in the CAT editor. |
| `ar`, `ar-*` (Arabic) | `ara` (`tesseract-ocr-ara`) | Arabic | Standard LSTM Arabic model (`ara.traineddata`). |

**Strict Honesty Rules:**
1. `TesseractCliEngineAdapter.discover_capabilities()` runs `tesseract --list-langs` **and** verifies non-empty `{code}.traineddata` files on disk (`traineddata_bytes`).
2. Requesting an uninstalled or unmapped language pack raises `422 OCR_LANGUAGE_PACK_MISSING`—the worker **never** silently substitutes `eng` or another language model.

### 4.2 Logical Unicode RTL Extraction (Zero String Reversal)
- `pdfplumber.extract_text_lines()` sorts characters left-to-right by ascending `x0`, which reverses visually positioned RTL PDF glyph runs. Instead, `parser.py:_order_line_chars_logically` inspects raw `page.chars` stream steps (`dx`) and Unicode BiDi classes (`R`/`AL` vs `L`/`EN`):
  - Visually positioned RTL lines (`dec_steps >= inc_steps` or `\uFB50-\uFEFF` Arabic Presentation Forms) unwrap right-to-left by glyph horizontal center `-0.5 * (x0 + x1)` while keeping embedded LTR numbers/acronyms (`2026`, `AFN`, `14.5%`) ordered left-to-right (`+x0`) and normalizing presentation forms (`NFKC` → `NFC`).
  - Logical content streams (`inc_steps > dec_steps` on unshaped `\u0600-\u06FF` codepoints) preserve stream order directly.
  - Strings are **never** reversed manually (`[::-1]`), and the CAT editor renders RTL scripts via standard Unicode BiDi (`dir="rtl"`).

---

## 5. Editable Reflowed Translated-DOCX Output Tier (`export_format = 'pdf_translated_docx'`)

Uploaded source PDFs remain **100% SHA-256 immutable** (`source_pdf_immutable_verified: true`). Exporting a translated PDF via `POST /api/v1/documents/{document_id}/export` or assembling a controlled Delivery Package generates a clean WordprocessingML (`.docx`) deliverable (`backend/app/filters/pdf/exporter.py`):
- **Preserved:** Source PDF page breaks (`<w:br w:type="page"/>`) + unobtrusive muted `[Source PDF — Page N of M · Native/OCR/Hybrid]` markers, `Heading 1`–`Heading 3` hierarchy, body paragraphs, bullet lists, inline bold/italic runs (`<gN>`), protected placeholders (`<phN/>`), full Dari/Pashto/Arabic RTL properties (`<w:bidi/>`, `<w:rtl/>`, `<w:bidiVisual/>`, `w:cs` complex-script fonts, `w:lang w:bidi`), and structurally evidenced bordered tables (`vertical_strategy="lines"`, `horizontal_strategy="lines"`).
- **Explicit Limitations (Reported in UI & Export Validation Metadata):**
  - Deliverable is an **editable reflowed Word (`.docx`) document**, not a pixel-identical DTP or fixed-coordinate PDF replica.
  - Borderless multi-column layouts and whitespace-aligned tabular text without explicit PDF border lines are reflowed linearly as ordered paragraphs (`PDF_BORDERLESS_LAYOUT_REFLOWED` warning) rather than inventing unverified table grids.
  - Every generated `.docx` must pass both multi-layer OPC/ZIP/XML/relationship/`[Content_Types].xml` validation and an independent `python-docx` round-trip open check (`validate_generated_translated_docx`).

---

## 6. Security Limits & Diagnostic Taxonomy (`backend/app/security/pdf_guard.py`)

| Setting (`TMU_CAT_*`) | Default | Diagnostic Error Code | Protection Purpose |
|---|---|---|---|
| `max_upload_bytes` | `26,214,400` (25 MiB) | `UPLOAD_TOO_LARGE` (`413`) | Quarantine upload stream cap before parsing. |
| Signature check (`%PDF-`) | Mandatory | `PDF_MALFORMED` (`400`) / `EXTENSION_SIGNATURE_MISMATCH` (`400`) | Rejects corrupt headers and disguised PDFs uploaded as `.docx`/`.md`/etc. |
| Encryption check | Rejected | `PDF_ENCRYPTED_UNSUPPORTED` (`422`) | Rejects password-encrypted PDFs cleanly. |
| `max_pdf_pages` | `150` | `PDF_PAGE_LIMIT_EXCEEDED` (`422`) | Bounds ingestion CPU/DB rows per document. |
| `max_pdf_page_dimension_pt` | `14,400.0` (200 in) | `PDF_PAGE_DIMENSION_EXCEEDED` (`422`) | Blocks extreme poster/banner coordinate bombs. |
| `max_pdf_objects` | `50,000` | `PDF_OBJECT_LIMIT_EXCEEDED` (`422`) | Bounds xref/indirect-object graph traversal before page/stream decoding. |
| `max_pdf_decompressed_bytes` / `max_pdf_single_stream_bytes` / `max_pdf_stream_compression_ratio` | `100 MiB` / `32 MiB` / `150.0` | `PDF_STREAM_EXPANSION_EXCEEDED` (`422`) | Bounded incremental decoded-byte accounting across `/FlateDecode` (`/Fl`), `/LZWDecode` (`/LZW`, `EarlyChange` `0`/`1`), `/ASCII85Decode` (`/A85`), `/ASCIIHexDecode` (`/AHx`), `/RunLengthDecode` (`/RL`), TIFF/PNG predictors (`1`, `2`, `10..15`), and multi-filter chains before `pypdf` content parsing or `pdfplumber`/`pdfminer.six` extraction runs. |
| `max_pdf_filter_chain_depth` & filter allowlist | `8` stages | `PDF_UNSUPPORTED_STREAM_FILTER` (`422`) | Rejects excessive filter chains, unknown/unsupported codecs (`/Crypt`, `/BrotliDecode`, custom filters), external file streams (`/F`, `/FFilter`, `/FDecodeParms`), mismatched `/DecodeParms` arrays, and non-terminal or non-image uses of `/DCTDecode`, `/JPXDecode`, `/CCITTFaxDecode`, or `/JBIG2Decode`. |
| `max_pdf_images_total` / `max_pdf_image_pixels` | `1,000` / `36,000,000` | `PDF_IMAGE_LIMIT_EXCEEDED` (`422`) | Prevents image decompression / pixel exhaustion across XObject and inline (`BI ... ID ... EI`) images. |

### 6.1 Stream Filter Handling & Remaining Limitations
- **Incrementally Decoded Byte-Stream Filters (standalone or chained up to `max_pdf_filter_chain_depth`):** `/FlateDecode` (`/Fl`), `/LZWDecode` (`/LZW`), `/ASCII85Decode` (`/A85`), `/ASCIIHexDecode` (`/AHx`), and `/RunLengthDecode` (`/RL`), including TIFF Predictor `2` and PNG Predictors `10..15`. Corrupt compressed streams fail closed with `PDF_MALFORMED` (`400`) and are never silently counted by compressed byte length.
- **Terminal Image Filters (`/Subtype /Image` and inline images only, final stage only):** `/DCTDecode` (`/DCT`), `/JPXDecode`, `/CCITTFaxDecode` (`/CCF`), and `/JBIG2Decode`. Pixel dimensions are bounded by `max_pdf_image_pixels`; `/DCTDecode` and `/JPXDecode` bitstreams are signature-checked and rasterized only one page at a time at bounded DPI when preview/OCR is requested, rather than full-bitstream pixel-decoded in Python during pre-flight inspection.
- **Explicitly Rejected Filters:** `/Crypt` (encrypted streams), `/BrotliDecode` (PDF 2.0 optional extension unsupported by `pdfminer.six`), external file-specification streams (`/F`, `/FFilter`, `/FDecodeParms`), and chains exceeding `max_pdf_filter_chain_depth` (`8`) fail closed with `PDF_UNSUPPORTED_STREAM_FILTER` (`422`).


### 6.2 Post-merge hardening: PDF-GUARD-FU-01 / PDF-GUARD-FU-02

**Inline payloads (FU-01).** `_inspect_page_tr_modes_and_images` now uses a security-only
`_StrictInlineContentStream` instead of trusting pypdf's recovered inline payload boundaries.
Its dictionary parser requires a whitespace-delimited `ID`, rejects duplicate/ambiguous aliases,
external filter keys and indirect settings, validates the filter chain, then takes the **first**
whitespace-delimited `EI` as the sole candidate. It never searches past a failed decode for a
more convenient terminator. Byte filters use the same `_inspect_and_measure_pdf_stream` chain
and bounded decoders as indirect streams; malformed/ambiguous syntax is `400 PDF_MALFORMED`,
unsupported filters/parameters are `422 PDF_UNSUPPORTED_STREAM_FILTER`, and size/ratio failures
remain `422 PDF_STREAM_EXPANSION_EXCEEDED` (not HTTP 413). `/Length` is not used to identify an
inline payload. Dimensions are checked for geometry, never used as proof of decoded byte size.

Page content arrays are mapped back to their source stream references and byte offsets. Form
XObjects, tiling patterns and Type3 CharProcs are also inspected (including nested/unreferenced
Forms), once per content stream. All
indirect streams are measured first. The document budget then adds
`max(0, inline_peak_decoded_bytes - inline_encoded_payload_bytes)` for each distinct source
stream/payload offset. This replaces the payload representation already charged through its
parent rather than counting both encoded and decoded bytes. The peak is the maximum across
filter stages, **not their sum**, matching indirect-stream accounting. Repeated references to
shared content do not charge the same payload twice; different streams and different inline
images do. Per-stage/per-stream byte ceilings and existing image-specific ratio/tiny-stream
policy apply independently of this document-budget credit. Limits are not increased.
Guarded non-image decoding is reused in pypdf's in-memory decoded cache, avoiding a second,
more permissive decoder (and preserving aliases and LZW EarlyChange=0). The source file is
never rewritten. Partial PNG predictor rows now fail closed instead of padding from declared
columns, preventing parameter-driven allocation beyond observed payload size.

**Boundary compatibility limitation.** A valid binary byte-filter payload containing an early
whitespace-delimited `EI` is conservatively rejected if decoding that first candidate cannot
complete. ASCII85/ASCIIHex wrappers must have their EOD marker. JPEG additionally requires
agreement with pypdf's structural JPEG segment reader. Unwrapped inline JPX/CCITT/JBIG2 are
rejected with `PDF_UNSUPPORTED_STREAM_FILTER`: their opaque boundaries cannot safely be
inferred using the existing heuristic reader. Use ASCII85/ASCIIHex framing (or an indirect
image XObject); framed terminal codecs remain supported. Payloads crossing content-stream
array element boundaries are rejected rather than guessed. These are intentional fail-closed
compatibility restrictions, not claims that every valid PDF encoding is accepted.

Terminal DCT/JPX/CCITT/JBIG2 pixel bitstreams are **not fully decoded in pure Python** during
preflight. Wrapper stages and encoded bytes are bounded; geometry, signatures where available,
and existing CCITT/JBIG2 declared-raster estimates apply. The existing isolated rasterization
and `jbig2dec_binary=None` protections remain unchanged.

**Compressed termination (FU-02).** `_bounded_flate_decode` now requires `decomp.eof`; missing
checksums/trailers and incomplete deflate blocks fail closed. Both valid zlib-wrapped and raw
deflate remain intentional supported forms. A recognized zlib header is never retried as raw
deflate after checksum/termination failure. Only PDF whitespace may follow a completed stream;
concatenated members or other trailing garbage are rejected. All output comes through
`decompress(..., max_length)`; `flush(length)` is no longer used, because its length is an
initial buffer size, not an output cap. `_bounded_lzw_decode` requires code 257 and accepts
only zero residual padding bits plus optional PDF whitespace; missing EOD/incomplete codes,
invalid codes, or trailing non-whitespace fail with `PDF_MALFORMED`. Clear codes, dictionary
resets, widths 9–12 and EarlyChange 0/1 remain supported. `_bounded_run_length_decode` requires
marker 128 and rejects missing EOD, short literals, missing repeat bytes, and trailing
non-whitespace. Resource ceilings still take precedence when expansion exceeds a limit before
malformation can be established; small malformed fixtures consistently return HTTP 400.

---

## 7. Running & Verifying the Isolated OCR Stack Locally

```bash
# 1. Static Compose & non-destructive volume safety check (no Docker daemon needed)
./scripts/verify_ocr_docker.sh --check-static

# 2. Full isolated Docker Compose build + live Tesseract 5 (eng/fas/pus/ara) verification
./scripts/verify_ocr_docker.sh

# 3. Keep local API + OCR worker stack running for interactive UI testing on port 8000
KEEP_RUNNING=1 TMU_CAT_API_HOST_PORT=8000 ./scripts/verify_ocr_docker.sh
```

Key environment variables:
- **Backend API (`tmu-cat-api`):** `TMU_CAT_OCR_WORKER_URL` (`""` by default; `http://tmu-ocr-worker:8095` in `docker-compose.ocr.yml`), `TMU_CAT_OCR_WORKER_SHARED_TOKEN`, `TMU_CAT_OCR_WORKER_TIMEOUT_SECONDS` (`120`), `TMU_CAT_OCR_WORKER_DEFAULT_DPI` (`200`).
- **Isolated OCR Worker (`tmu-ocr-worker`):** `TMU_OCR_SHARED_TOKEN`, `TMU_OCR_REQUIRE_AUTH` (`true`), `TMU_OCR_ALLOWED_LANGS` (`eng,fas,pus,ara`), `TMU_OCR_MAX_INPUT_BYTES` (`26214400`), `TMU_OCR_MAX_PAGES_PER_REQUEST` (`25`), `TMU_OCR_DEFAULT_DPI` (`200`), `TMU_OCR_PER_PAGE_TIMEOUT_SECONDS` (`25`).
