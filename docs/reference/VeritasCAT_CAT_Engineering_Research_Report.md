# The Real-World Engineering of Professional CAT Tools

## Evidence-based architecture, document-processing, translation-memory, editor, and platform research for VeritasCAT / TMU

**Report date:** 25 October 2026  
**Research posture:** independent engineering investigation; not a vendor marketing review and not a validation of a predetermined stack.  
**Primary rule used throughout:** a feature visible in a product does **not** prove the internal library, database, algorithm, or architecture used to implement it. Where a commercial vendor does not publish internals, this report says **unknown** rather than filling the gap with a plausible guess.

---

## How to read this report

This report separates four kinds of statement:

| Label | Meaning | Example treatment |
|---|---|---|
| **L1 — Direct implementation evidence** | Source code, manifests, lockfiles, build files, schemas, tests, SDK contracts inspected directly. | “OmegaT’s Gradle catalog declares Apache PDFBox and Lucene” is L1 for dependency declaration, not proof that every PDF path uses only PDFBox. |
| **L2 — Official technical evidence** | Vendor developer docs, API references, official help, standards, release notes. | “Phrase MXLIFF is based on XLIFF 1.2 with an added `m:` namespace” is L2 from Phrase developer documentation. |
| **L3 — Independent technical evidence** | Maintainer discussions, conference material, credible technical investigations. | Used sparingly and marked. |
| **L4 — Engineering inference / proposal** | A design recommendation derived from constraints and evidence. | Always written as “proposed”, “should”, or “recommended”, never as a discovered vendor fact. |

Confidence is expressed as **High**, **Medium**, or **Low**. “High” means the claim is directly supported by L1/L2 evidence. “Unknown” is a valid research result.

### Repositories and documentation sets inspected or used as primary evidence

| System | Evidence actually inspected | Date basis | Notes |
|---|---|---|---|
| OmegaT | Canonical git clone from SourceForge (`git.code.sf.net/p/omegat/code`), branch `master`, commit `3b45d68` dated 2026-10-09; `build.gradle`, `gradle/libs.versions.toml`, filter, matching, segmentation, tag-validation and GUI source trees. | 25 Oct 2026 | The historical GitHub organisation `omegat-org` was unreachable/flagged during research; maintainers’ public discussion says the canonical repository is SourceForge git with mirrors used for CI. This report therefore cites SourceForge/repo file paths rather than pretending the GitHub organisation was inspected. |
| Okapi Framework | GitLab main archive (`Okapi-main`), root POM version `1.49.0-SNAPSHOT`; `okapi/core`, `okapi/filters/*`, `okapi/libraries/*`, `okapi/tm/pensieve`. | 25 Oct 2026 | Public distributions also list 1.48.0 as a released line; the inspected tree is the development main line, so code claims are tied to file paths in that tree. |
| MateCat | Git clone, branch `develop`, commit `af519cb` dated 2026-10-23; `composer.json`, `package.json`, `lib/Model/Conversion`, `lib/Utils/TaskRunner`, `nodejs/`, React segment components. | 25 Oct 2026 | Strong L1 evidence for the open-source web application. Hosted MateCat services may differ. |
| translate-toolkit | Git clone, branch `master`, commit `d7b7b4c` dated 2026-10-25; `pyproject.toml`, `translate/storage`, `translate/search`, `translate/filters`, `translate/convert`. | 25 Oct 2026 | A library/toolchain, not a complete collaborative CAT platform. |
| translate5 | Git clone, branch `master`, commit `37a4951` dated 2026-10-15; README and `docs/CHANGELOG.md`. | 25 Oct 2026 | Important limitation: the README states that in summer 2026 translate5 stopped publishing source code freely on GitHub. The current public repository therefore does **not** support full source-code claims about the present editor internals. Changelog entries are used only as L2 product evidence. |
| Trados Studio / RWS | Official RWS developer documentation and Trados Studio help: Studio Integration API, File Type Support Framework, supported file types, Language Weaver developer portal. | 25 Oct 2026 | Establishes SDK surface and documented behaviour; it does not disclose Trados’ proprietary core implementation. |
| memoQ | Official memoQ API documentation: Web Service API technology page, Resources API help, API functionality pages. | 25 Oct 2026 | Establishes WCF/SOAP and REST/JSON API surfaces; internal TM/editor implementation remains undisclosed. |
| Phrase TMS / Strings | Official Phrase support and developer documentation: TMS API, MXLIFF guide, supported formats, TM overview. | 25 Oct 2026 | Establishes public API and MXLIFF facts; cloud internals undisclosed. |
| Smartcat | Official Smartcat developer API and help pages. | 25 Oct 2026 | Establishes API resources and TMX/XLIFF support; internal engine undisclosed. |
| Wordfast | Official Wordfast product/help/wiki pages. | 25 Oct 2026 | Establishes documented formats and TM interchange; internal engine undisclosed. |
| Across Language Server | Official Across SDK/API help: crossConnect, crossTank API, Across XLIFF. | 25 Oct 2026 | Establishes OData API and XLIFF extension evidence; core internals undisclosed. |
| Argos Translate / LibreTranslate ecosystem | Project repository/PyPI metadata. | 25 Oct 2026 | Treated as open-source MT infrastructure, not as a CAT engine. |
| Apertium | Project repositories/wiki. | 25 Oct 2026 | Treated as rule-based MT and pipeline interoperability context, not as a document CAT engine. |

---

## Table of contents

1. Executive summary  
2. Research methodology and evidence grading  
3. CAT-tool industry architecture overview  
4. Product-by-product engineering investigation  
5. Open-source repository analysis  
6. Programming language and framework inventory  
7. Package and dependency catalog  
8. Document ingestion architecture  
9. DOCX and OOXML engineering  
10. PDF extraction, OCR, and reconstruction  
11. Excel, PowerPoint, HTML, XML, IDML, and localization formats  
12. Internal document representation  
13. Skeletons, segments, and inline tags  
14. Translation-memory engineering  
15. Segmentation algorithms and SRX  
16. XLIFF, TMX, TBX, SRX, Unicode, and BCP 47  
17. Translation editor engineering  
18. Preview and rendering fidelity  
19. QA and terminology engines  
20. Collaborative workflow architecture  
21. Database, object storage, search, and artifact lifecycle  
22. Import/export and round-trip testing  
23. Machine translation and AI integration  
24. Security, reliability, performance, and operations  
25. Open-source reuse and licensing  
26. Comparative technology matrix  
27. Recommended VeritasCAT architecture  
28. Proposed database model and diagrams  
29. Code-level demonstrations  
30. Phased implementation roadmap  
31. Mandatory research-question answers  
32. Risks, unknowns, and unresolved engineering questions  
33. Complete annotated references  

---

# 1. Executive summary

A professional CAT tool is not primarily a translation form, a bilingual table, or an LLM endpoint. It is a **document compiler and decompiler with a linguistic memory system attached**. The hard centre of the product is the reliable transformation:

```text
original file/package
  → validated ingestion job
  → format-specific parse
  → structural extraction
  → segmentation with inline-tag protection
  → persistent segment/document model
  → TM / terminology / MT assistance
  → human editing with tag integrity
  → QA
  → reinsertion into the preserved original structure
  → reconstructed deliverable
  → package and semantic validation
```

If that loop is weak, later features — dashboards, AI, collaboration, analytics — amplify the weakness. If that loop is strong, MT and AI can be added safely because they operate on protected segments rather than on raw documents.

The evidence supports five major conclusions.

## 1.1 The industry has two durable architectural families

**Desktop/native-family systems** — exemplified publicly by OmegaT (Java/Swing) and by Trados Studio’s .NET plug-in surface — keep the document model close to a local application, use file-based or local/server TM resources, and expose extension APIs. They are strong for offline work, local file control, and deterministic processing, but collaboration and central governance must be layered on deliberately.

**Browser/TMS-family systems** — exemplified by MateCat’s open-source PHP/React application, Phrase’s API-centred TMS, Smartcat’s API platform, memoQ’s server APIs, and translate5’s task/workflow model — split the system into a browser editor, application APIs, background workers, relational storage, cache/queue infrastructure, object/file storage, and separate conversion/filter services. The browser should not parse large OOXML/PDF files or own the authoritative document model.

The important design lesson is not “desktop bad, cloud good” or the reverse. It is that **document processing is a specialised backend/worker concern in both families**. A UI technology choice does not solve OOXML run mapping, PDF reading order, or TM fuzzy retrieval.

## 1.2 The winning internal pattern is skeleton + segments + provenance

Across inspectable systems, the robust pattern is:

1. Preserve the original file/package as an immutable artifact.
2. Parse it with a format filter.
3. Extract translatable units into an intermediate representation.
4. Represent formatting and non-text structure as inline codes/placeholders.
5. Keep a skeleton or equivalent structural mapping that can rebuild the native file.
6. Store translations separately from the skeleton.
7. On export, reinsert target text into the preserved structure and validate the package.

Okapi makes this explicit in code through `IFilter`, `IFilterWriter`, `ISkeletonWriter`, `TextUnit`, and skeleton writers such as the OpenXML filter’s markup/zip skeleton classes. OmegaT’s filters similarly convert native formats into internal entries while retaining the ability to write target files. Trados documents the same conceptual split at SDK level: file-type plug-ins extract translatable text and convert it into SDLXLIFF, an XLIFF 1.2-based bilingual format with SDL extensions. Phrase documents MXLIFF as XLIFF 1.2 plus a Phrase `m:` namespace. These are not identical implementations, but they converge on the same engineering necessity: **do not throw the native structure away**.

## 1.3 DOCX fidelity is an OOXML package-preservation problem

A DOCX file is a ZIP package of XML parts, relationships, styles, numbering, media, headers, footers, footnotes, comments, fields, and settings. The translatable text lives mainly in text nodes inside runs inside paragraphs, but a sentence may span multiple runs with different properties. A professional filter must therefore map segments to **part + structural path + paragraph + run/text-node spans**, preserve untouched parts byte-for-byte where possible, and rewrite only the text nodes or run structures it intentionally changes.

OmegaT’s current OpenXML filter is instructive because it works close to the XML event stream: it selects translatable package parts such as `document.xml`, `comments.xml`, `footnotes.xml`, `endnotes.xml`, `header*.xml`, `footer*.xml`, `sharedStrings.xml`, `slide*.xml`, and related parts; it buffers paragraphs/runs; it converts run structure into compact tags such as `<g0>...</g0>` and standalone tags; and it explicitly treats field instruction text (`instrText`) as not translatable. Okapi’s OpenXML filter is far more elaborate, with hundreds of classes for blocks, runs, run properties, styles, relationships, shared strings, charts, drawings, worksheets, slides, and skeleton writing. That scale is itself evidence: high-fidelity OOXML handling is not a weekend wrapper around a text extractor.

High-level libraries are useful, but they are not interchangeable:

- **Open XML SDK (.NET)** is the natural choice in a .NET/Trados-like ecosystem and gives low-level access to OOXML parts.
- **Apache POI (Java)** is a broad Office library; useful, but CAT filters still need run/tag/skeleton logic.
- **docx4j (Java)** is OOXML/JAXB-centred and powerful for WordprocessingML manipulation.
- **python-docx** is excellent for many document automation tasks but intentionally exposes a simplified object model; it is not, by itself, a lossless CAT filter for every header, footnote, field, text box, revision, and relationship case.
- For a new Python document service, the safest DOCX approach is usually **direct ZIP + XML processing with `lxml`** for translatable parts, preserving all other parts, plus targeted helpers where a library is demonstrably safe.

## 1.4 PDF must be sold and engineered as a different promise

DOCX has an editable logical structure. PDF has page geometry, glyphs, fonts, encoding maps, and drawing operations; text extraction is inference, and reconstruction is layout synthesis. A professional CAT platform should therefore separate:

- **PDF text extraction for translation**;
- **OCR for scanned pages**;
- **translated DOCX or structured export from extracted content**;
- **best-effort translated PDF generation**; and
- **true layout-preserving PDF editing**, which is a different product class.

PyMuPDF, PDFBox, Poppler, and PDF.js are extraction/rendering tools with different strengths. Tesseract and OCRmyPDF address scanned content. None of them turns a PDF into the original Word file. The correct product promise is tiered fidelity, not “PDF in, identical PDF out”.

## 1.5 TM quality is retrieval + reranking + governance, not a single fuzzy percentage

Real systems separate candidate retrieval from similarity scoring. OmegaT code shows token-based Levenshtein similarity for fuzzy matching. Okapi Pensieve uses Lucene as a file-based TM index and then adjusts hit type/score for whitespace, codes, and casing. translate-toolkit’s matcher uses a Levenshtein comparer with RapidFuzz when available and falls back to built-in slower matching. Those are three inspectable points on the same design spectrum:

```text
normalise → hash/index lookup for exact + context
          → candidate retrieval (trigram / token index / Lucene / full-text)
          → tag-aware, token-aware reranking
          → penalties, metadata filters, and thresholding
          → translator-visible match band
```

The number shown to a translator is a calibrated product score, not a universal mathematical truth. A new system must define its own scoring, test it on real segment pairs, and never claim that its 87% equals another vendor’s 87%.

## 1.6 The editor is a constrained linguistic editor, not a generic rich-text editor

A CAT editor must protect inline tags, preserve segment identity, support keyboard-first work, show TM/term/MT suggestions, expose QA state, handle RTL and complex scripts, and remain responsive on very large jobs. Generic rich-text frameworks can help with text editing primitives, but the segment model, tag model, undo model, and save model must be CAT-specific. MateCat’s React code is useful evidence here: it has dedicated segment components, tag entities, glossary components, segment actions/stores, and API modules for contributions, glossary checks, issues, and segment versions. That is a specialised editor architecture, not a textarea in a CRUD app.

For VeritasCAT, the pragmatic recommendation is a **segment-grid editor with atomic tag chips and a constrained text editor**, plus a separate preview pane. Do not begin with a full WYSIWYG Word clone.

## 1.7 VeritasCAT recommendation in one paragraph

Keep the React/TypeScript user experience if it is already productive, but move the CAT core into explicit backend modules: a modular-monolith application API, an asynchronous document-processing worker, a TM/terminology/QA domain layer, Postgres as the system of record, S3-compatible object storage for immutable artifacts, and a queue/job model with idempotency and dead-letter handling. Use Python for the first document-processing service because the practical library ecosystem for OOXML/XML/PDF/OCR and test tooling is strong; use Okapi (Java, Apache-2.0) as a reference and, where licensing and operations allow, as a sidecar or design source for filters, SRX, XLIFF/TMX handling, and QA concepts. Keep Supabase for identity, Postgres, storage, and possibly realtime only if its limits are respected; do not run heavy document conversion in browser code or short-lived edge functions. Build DOCX round-trip fidelity, DOCX/XLSX/PPTX/XML/HTML/TXT/Markdown/JSON and XLIFF/TMX interoperability first; treat PDF as extraction/OCR plus clearly-labelled output tiers; add AI after tag-safe MT contracts are proven.

---

# 2. Research methodology and evidence grading

## 2.1 Questions the research had to answer

The investigation was organised around engineering decisions, not feature lists:

1. What can be proven about real CAT products from source, manifests, SDKs, and official docs?
2. Which parts are proprietary and therefore unknowable from public evidence?
3. What document model survives contact with DOCX, XLSX, PPTX, HTML/XML, IDML, PDF, and localization formats?
4. How are segments mapped back to native structures after translation?
5. How do TM retrieval, fuzzy scoring, terminology recognition, segmentation, and QA actually work in inspectable code?
6. Which components should VeritasCAT build, reuse, or defer?

## 2.2 Method

For open-source systems, the research privileged manifests and source trees over descriptive articles:

- Gradle/Maven/Composer/npm/Python manifests and lock or version catalogues;
- source directory structure;
- filter/converter modules;
- segment, tag, TM, search, QA, and editor classes;
- issue/changelog evidence only where source was unavailable or incomplete.

For commercial systems, the research privileged official developer surfaces:

- SDK/API documentation;
- public file-format and interoperability documentation;
- official help pages describing import/export behaviour;
- documented API resources.

Where a vendor documents a feature but not an implementation, the report records the feature as L2 and the implementation as **unknown**.

## 2.3 Evidence-claim discipline

Every important claim in the product and repository sections follows the pattern:

```text
Claim → Product/repository → Source → Evidence level → What it establishes → What it does not establish → Confidence
```

The full annotated reference list is in Section 33. In the body, citations such as [R4] refer to that list. Repository citations name the file or module because a repository homepage cannot prove a dependency, class, or algorithm.

## 2.4 Known evidence gaps

The following are **not** publicly knowable from the evidence available and are marked unknown wherever they appear:

- Trados Studio’s proprietary core TM scoring formula, internal database schema for SDLTM beyond public SDK behaviour, and the exact internal DOCX parser implementation.
- memoQ’s internal TM index structures, editor rendering internals, and proprietary fuzzy scoring details.
- Phrase’s cloud service topology, internal TM retrieval implementation, and proprietary editor internals beyond public API/MXLIFF documentation.
- Smartcat’s internal conversion services, TM index implementation, and editor internals beyond public API/help behaviour.
- Wordfast’s internal TM storage/retrieval implementation beyond documented TMX/TXLF behaviour and public product specifications.
- Across’ internal document model and TM engine beyond SDK/API/XLIFF documentation.
- Language Weaver’s model architecture, training data, and internal inference stack.
- translate5’s current full source architecture, because the public repository states that free source publication stopped in summer 2026.

A comparison matrix with many “unknown” cells is therefore more truthful than a complete-looking matrix built from guesses.

---

# 3. CAT-tool industry architecture overview

## 3.1 The canonical CAT platform, decomposed

A professional CAT platform can be decomposed into eight cooperating subsystems. Real products combine them differently, but removing any one of them creates a visible product weakness.

| Subsystem | Responsibility | Typical failure if naïve |
|---|---|---|
| Identity, tenancy, and workflow | Users, roles, organisations, projects, assignments, audit. | Data leakage, unowned segments, no review trail. |
| Artifact store | Immutable originals, converted files, skeletons, previews, exports. | “Preview unavailable”, stale files, overwritten originals. |
| Ingestion and filters | Detect, validate, parse, extract, segment, protect tags. | Broken DOCX/PDF, lost formatting, unsafe uploads. |
| Document/segment store | Segments, tags, locations, revisions, states, comments, locks. | Cannot reconstruct; concurrent edits overwrite each other. |
| Language resources | TM, termbases, MT/AI connectors, concordance. | Poor reuse, inconsistent terminology, unsafe AI output. |
| Editor | Segment grid, tag-safe editing, suggestions, QA feedback, preview. | Slow UI, corrupted tags, translator workarounds. |
| QA and validation | Segment checks, tag checks, terminology checks, export validation. | Errors discovered by the client after delivery. |
| Export/reconstruction | Reinsertion, package validation, deliverable generation. | Corrupt files, changed formatting, missing parts. |

## 3.2 Desktop architecture patterns

### Native / JVM / .NET desktop

OmegaT is the clearest inspectable example. Its build is Gradle-based Java; the GUI source uses `javax.swing`, styled documents, docking support, and FlatLaf-era theming. Dependencies declared in the Gradle catalogue include Apache PDFBox, Lucene, ICU4J, LanguageTool, JGit, SVNKit, Jackson, Guava, Caffeine, and Morfologik. That combination is exactly what a mature desktop CAT needs: document filters, tokenizers, search/matching, spell/grammar support, team-project version control integration, and local caching.

Desktop strengths:

- direct access to local files and large TMs;
- offline work;
- mature native file dialogs, printing, and OS integration;
- deterministic local processing for some filters;
- plug-in ecosystems where the vendor publishes SDKs.

Desktop weaknesses:

- installation/update friction;
- OS-specific packaging and signing;
- collaboration must be added through file sync, server projects, or VCS-like models;
- local user machines become part of the reliability surface.

OmegaT’s team-project design is architecturally interesting because it uses Git/SVN-style repository synchronisation rather than pretending a shared folder is a collaboration protocol. That is a legitimate model for some workflows, but it is not equivalent to fine-grained server-side segment locking and audit.

### .NET desktop and SDK-led extensibility

Trados Studio is documented by RWS as a Microsoft .NET Framework application for plug-in purposes: plug-ins are built with the Studio SDK, reference `Sdl.Core.PluginFramework`, and are packaged as `.sdlplugin` files. The public API namespaces expose desktop integration, file-type support, project automation, translation memory, verification, and terminology surfaces. The File Type Support Framework documentation states that file-type plug-ins extract translatable text and convert it into SDLXLIFF, which is based on OASIS XLIFF 1.2 with SDL extensions.

That evidence establishes the **extension architecture** and the **bilingual interchange model**. It does not establish the proprietary implementation of SDLTM storage, the exact fuzzy formula, or the internal Word filter.

### Browser-based CAT architecture

Browser systems separate concerns more aggressively:

```text
Browser editor
  ├─ segment grid / virtualised list
  ├─ tag-safe segment editor
  ├─ suggestions, glossary, QA, comments
  └─ preview pane
          │ HTTPS / WebSocket or SSE
Application API
  ├─ projects, jobs, assignments, permissions
  ├─ segment read/write, revisions, locks
  ├─ TM/term/MT orchestration
  └─ import/export job creation
          │
Workers and services
  ├─ ingestion/conversion/filter service
  ├─ TM analysis / pretranslation
  ├─ QA batch jobs
  ├─ export/reconstruction
  └─ preview rendering / OCR
          │
Data plane
  ├─ relational DB (system of record)
  ├─ object storage (artifacts)
  ├─ cache / queue
  └─ search index (only when justified)
```

MateCat’s open-source code maps closely to this pattern: PHP application code with PDO/MySQL-style data access, React frontend, a Node socket server using Socket.IO/Redis/STOMP-related components, ActiveMQ/STOMP task infrastructure, Redis coordination, Elasticsearch client dependency, S3-related libraries, and an external “Filters” conversion service reached through endpoints such as `/api/v2/original2xliff` and `/api/v2/xliff2translated`. This is L1 evidence for the open-source application’s architecture. It should not be assumed that every hosted CAT vendor uses the same components.

Phrase gives a different but important L2 signal: it documents that the CAT editor is built on top of public APIs. That is an architectural claim about API completeness, not about Phrase’s internal services. Smartcat similarly exposes project/document/TM APIs and XLIFF/TMX operations, proving an API-led integration surface while leaving internals closed.

## 3.3 Monolith, modular monolith, services, and microservices

CAT complexity does not automatically justify microservices. The domain has strong transactional invariants:

- a segment revision, its QA state, its lock, and its audit event belong together;
- an ingestion job, extracted segments, skeleton artifact, and source-file version belong together;
- an export must read a consistent snapshot of translations.

A **modular monolith** with explicit module boundaries and asynchronous workers is usually the correct first enterprise architecture. Split a service only when there is a measured reason:

| Split candidate | Good reason to split | Bad reason |
|---|---|---|
| Document processing | CPU/memory isolation, unsafe files, Java/Python library needs, LibreOffice/OCR sandboxing. | “Microservices are modern.” |
| TM retrieval | Very large TMs, specialised index, independent scaling. | A few thousand segments. |
| Preview rendering | Heavy converters, font/rendering isolation. | A static HTML preview would suffice. |
| Realtime collaboration | Many concurrent editors, presence, operational scaling. | Two reviewers on a project. |
| MT/AI gateway | Provider keys, rate limits, cost controls, privacy routing. | One provider and low volume. |

The recommended VeritasCAT starting point is therefore: **one application API + one document-processing worker/service boundary + one job system**, with module boundaries that allow later extraction.

## 3.4 Technology inventory: evidence before preference

| Product/system | Component | Language/runtime | Framework/library evidence | Evidence | Confidence |
|---|---|---|---|---|---|
| OmegaT | Desktop application | Java | Gradle build; Swing GUI; FlatLaf/VLDocking-era UI libraries; PDFBox; Lucene; ICU4J; LanguageTool; JGit/SVNKit | `build.gradle`, `gradle/libs.versions.toml`, `src/main/java/org/omegat/...` | High for declared stack; Medium for “every feature path uses only these libraries” |
| OmegaT | OpenXML filter | Java | StAX-style XML event processing in `filters4/xml/openxml`; package-part selection in `MsOfficeFileFilter` | Repository source | High |
| Okapi | Framework/filters | Java | Maven multi-module build; `IFilter`, `IFilterWriter`, `ISkeletonWriter`; Woodstox; ICU4J; PDFBox in PDF filter | GitLab source and POMs | High |
| Okapi | TM (Pensieve) | Java | Lucene index/seeker/writer; custom scoring adjustments | `okapi/tm/pensieve` source | High |
| MateCat OSS | Web application | PHP ≥8.3, React 18, Node socket service | Composer/npm manifests; PDO data access; Redis; ActiveMQ/STOMP; Elasticsearch client; Socket.IO; Vite | `composer.json`, `package.json`, `nodejs/package.json`, `lib/...` | High for OSS code; Medium for hosted service equivalence |
| MateCat OSS | Conversion | External Filters service | HTTP endpoints `/api/v2/original2xliff`, `/api/v2/xliff2translated`; extraction-parameter DTOs for Word/Excel/PowerPoint/XML/JSON/YAML/DITA | `lib/Model/Conversion/Filters.php`, `lib/Model/Filters/...` | High that OSS delegates conversion; internals of remote Filters service not proven by this repo alone |
| translate-toolkit | Library/toolchain | Python ≥3.11 | `lxml`, `unicode-segmentation-rs`; optional RapidFuzz, mistletoe, ruamel.yaml, fluent.syntax, aeidon, etc. | `pyproject.toml`, `translate/...` | High |
| translate5 | Product | Not source-verified for current release | Public repo now contains README/changelog rather than full source; changelog references Okapi integration, TermTagger, editor behaviour | README, `docs/CHANGELOG.md` | High for the publication limitation; Low for current internal stack claims |
| Trados Studio | Desktop + SDK | C#/.NET Framework for plug-ins | `Sdl.Core.PluginFramework`, File Type Support Framework, SDLXLIFF based on XLIFF 1.2 + SDL extensions | RWS developer docs and SDK samples | High for SDK surface; core internals unknown |
| memoQ | Server APIs | .NET evidence at API layer | WS API implemented using WCF, SOAP 1.1/WSDL 1.1; Resources API is HTTP/JSON | memoQ API docs | High for API technology; product internals unknown |
| Phrase TMS | Cloud CAT/TMS | Unknown internally | Public APIs; CAT editor built on public APIs; MXLIFF = XLIFF 1.2 + `m:` namespace | Phrase docs | High for API/format claims; internals unknown |
| Smartcat | Cloud platform | Unknown internally | Public API resources for projects/documents/TMs; TMX import; XLIFF document translation | Smartcat developer/help docs | High for API behaviour; internals unknown |
| Wordfast | Desktop/cloud family | Unknown internally | Documented TMX 1.4b, TXLF/XLIFF/SDLXLIFF support | Wordfast official pages/help | Medium–High for formats; internals unknown |
| Across | Enterprise server | Unknown internally | crossTank/crossTerm APIs use OData; Across XLIFF extensions; crossConnect | Across SDK help | High for API/format surface; internals unknown |
| Language Weaver | MT service | Unknown internally | Cloud and Edge APIs; REST API documentation and SDKs | RWS Language Weaver developer portal | High for API surface; model internals unknown |


---

# 4. Product-by-product engineering investigation

## 4.1 Trados Studio and the Trados ecosystem (RWS)

**Product model.** Desktop CAT application plus cloud/project ecosystem and a mature third-party plug-in market.  
**Public source availability.** Closed core; public SDK, API documentation, samples, and community plug-ins.

### What is verified

- **Plug-in runtime:** RWS documentation states that Trados Studio is a Microsoft .NET Framework application and that third-party plug-ins should be developed using .NET Framework; current developer guidance references .NET Framework 4.8 and the `Sdl.Core.PluginFramework` NuGet package. SDK samples reference assemblies such as `Sdl.LanguagePlatform.TranslationMemory`, `Sdl.FileTypeSupport.Framework.BilingualApi`, `Sdl.ProjectAutomation.FileBased`, and `Sdl.DesktopEditor.EditorApi`. Evidence level: L2/L1 for SDK samples. Confidence: **High** for the plug-in surface.
- **File-type architecture:** RWS’ File Type Support Framework overview states that file-type plug-ins extract translatable text from formats such as Word, HTML, XML, and text, and convert source/target content into SDLXLIFF. SDLXLIFF is described as fully based on and compliant with OASIS XLIFF 1.2, using standard constructs where possible and XLIFF extension points for additional bilingual content-model metadata. Confidence: **High**.
- **Supported formats:** Trados Studio 2024 documentation lists SDLXLIFF, XLIFF, XLIFF 2.0, memoQ XLIFF variants, Word/PowerPoint/Excel legacy and OOXML formats, Visio, RTF, HTML/XHTML and many others. Confidence: **High** for documented support; it does not identify the internal parser library for each format.
- **TM data:** Studio documentation describes SDLTM translation memories and import from SDLTM/SDLXLIFF and alignment files. Confidence: **High** for documented behaviour.
- **Language Weaver:** RWS’ developer portal documents cloud and on-premise/Edge APIs for secure real-time neural MT, with REST API documentation and SDKs. Confidence: **High** for API surface.

### What remains unknown

- SDLTM physical schema and indexing internals.
- Exact fuzzy-match formula and context-match scoring.
- Internal DOCX/PDF filter implementation and libraries.
- Cloud service topology for Trados cloud components.
- Editor rendering internals beyond public editor APIs.

### Engineering lesson

Trados proves the value of a stable bilingual content model and a serious file-type plug-in framework. A new platform should copy the **architectural idea** — format filters feeding a bilingual segment model — without claiming to replicate SDLXLIFF or SDLTM internals.

## 4.2 memoQ and memoQ TMS

**Product model.** Desktop translator application plus server/TMS deployment.  
**Public source availability.** Closed core; public API documentation.

### What is verified

- **Web Service API technology:** memoQ’s official WS API documentation states that the API is based on WS-I Basic Profile 1.1, SOAP 1.1, and WSDL 1.1, and is implemented using Windows Communication Foundation (WCF). The services are exposed by the memoQ Server component running as a Windows Service. Confidence: **High** for the API implementation surface.
- **API families:** The WS API exposes translation-memory management, term-base management, LiveDocs, light resources, security, server projects, file upload/download, licences, and asynchronous tasks. The Resources API is an HTTP/JSON REST-style interface for translator-related TM/TB operations such as lookup, concordance, and adding entries. Confidence: **High**.
- **Operational warning in the vendor’s own docs:** memoQ warns that most WS API access acts as a super user with unlimited privileges, while a small set of TM operations require user-level authentication and are deprecated in favour of the Resources API. Confidence: **High**. This is an important security-design lesson: integration APIs must not become an unauthenticated back door.
- **TM interchange:** WS API documentation includes TMX import/export for translation memories. Confidence: **High** for documented behaviour.

### What remains unknown

- Internal TM storage/index and fuzzy scoring.
- Native document filter implementations.
- Editor rendering and preview pipeline.
- Current cloud microservice topology, if any.
- Whether specific internal components use particular .NET libraries beyond the documented API layer.

### Engineering lesson

memoQ demonstrates enterprise integration maturity: project automation, resources, asynchronous tasks, and security are first-class API concerns. It also demonstrates a legacy risk: SOAP/WCF integration surfaces are powerful but operationally heavy, and super-user APIs require strict network and credential controls.

## 4.3 Phrase TMS, Phrase Strings, and MXLIFF

**Product model.** Cloud TMS (Phrase TMS, formerly Memsource) plus software-localization platform (Phrase Strings).  
**Public source availability.** Closed platform; public APIs and format documentation.

### What is verified

- **API-centred editor claim:** Phrase support documentation states that a set of API calls allows integration with third-party software, development of a translator’s workbench, and that “the CAT editor is built on top of public APIs.” Confidence: **High** for the documented claim.
- **MXLIFF:** Phrase’s developer guide states that MXLIFF (Memsource XLIFF) is Phrase’s bilingual file format, based on XLIFF 1.2 with an added `m:` namespace carrying Phrase-specific segment and job metadata such as TM/MT matches, confirmation and lock state, tag metadata, and custom fields. Confidence: **High**.
- **Formats and TM exchange:** Phrase TMS documentation lists supported file formats and file-format enum values including `mqxliff`, `sdlxliff`, `tmx`, `wpxliff`, `xlf`, and `xlf2`. Phrase documents TMX export/import paths between TMS and Strings. Confidence: **High** for documented behaviour.
- **Terminology/TM APIs:** Public API documentation and integration examples expose TM search/create/import TMX/export/update from XLIFF/insert segment and project term-base operations. Confidence: **Medium–High**, depending on the specific endpoint documentation used.

### What remains unknown

- Internal services, databases, search indexes, and editor code.
- Proprietary fuzzy scoring and MT-quality estimation internals.
- Native document conversion libraries.
- Exact preview rendering pipeline.

### Engineering lesson

Phrase’s most important public architectural signal is API completeness: if the vendor’s own editor can be built on public APIs, integrations are less likely to become second-class citizens. VeritasCAT should adopt that principle internally even if the first editor is not literally built by a third party.

## 4.4 Smartcat

**Product model.** Cloud translation platform with CAT editor, project automation, marketplace/agency workflows, and APIs.  
**Public source availability.** Closed platform; public API and help documentation.

### What is verified

- **Developer API:** Smartcat’s API documentation exposes resources for documents, projects, segment-confirmation statistics, SmartTranslation, templates, and translation memories. The TranslationMemories surface includes fetching TM information, importing TMX files into a TM, deleting a TM, listing TMs, and creating an empty TM. Confidence: **High** for documented API resources.
- **TM behaviour:** Smartcat help describes TM as a database of confirmed source/target segment pairs, with TMX recommended for import and XLSX/bilingual-document import options. Confidence: **High** for product behaviour; internal storage remains unknown.
- **Interchange:** Help pages document export as TMX, XLIFF, and bilingual DOCX for review, with the caveat that edited bilingual DOCX cannot be imported back into Smartcat. Confidence: **High**.
- **Formats:** Smartcat help lists broad support across Office, text, HTML/XML/JSON, localization, DTP, and subtitle formats. Confidence: **Medium–High** for marketing/help-level format support; exact fidelity per format is not proven by a list.

### What remains unknown

- Internal conversion/filter services and libraries.
- TM index and fuzzy algorithm.
- Editor implementation.
- Preview generation pipeline.
- Cloud data stores and queue topology.

### Engineering lesson

Smartcat shows the commercial importance of API-led project/document/TM operations and of being explicit about round-trip limits — for example, that a bilingual review DOCX is an export artifact, not an import contract.

## 4.5 Wordfast

**Product model.** Wordfast family spanning desktop (Wordfast Pro/Classic heritage), server, and anywhere/cloud offerings.  
**Public source availability.** Closed core; public product/help/wiki documentation.

### What is verified

- **Formats:** Official Wordfast pages list support for Word, Excel, PowerPoint, RTF, TXT, PDF (with platform caveats in some materials), HTML/XML, FrameMaker, InDesign-related formats, Visio, ASP/JSP/JSON/Java resources, TTX, XLIFF, TXLF, SDLXLIFF, SDLPPX in some current product materials, and MQXLIFF. Confidence: **Medium–High**; format lists vary by version and must be checked against the exact edition.
- **TM interchange:** Wordfast documentation states that TMs can read/write TMX 1.4b and that Wordfast has its own TM text format heritage. Product specifications have claimed large TM capacities and fast retrieval; those are vendor claims, not independently verified benchmarks. Confidence: **High** for TMX support; **Low** for treating marketing performance numbers as engineering evidence.
- **XLIFF variants:** Wordfast help/wiki documents translating XLIFF files with extensions including XLF, SDLXLIFF, and MQXLIFF, and XLIFF 2.0 filters. Confidence: **High** for documented behaviour.
- **TXLF (native pivot format):** Wordfast states that its native format is TXLF, "an XML-based pivot format": source files are converted to TXLF, "Edit Source" keeps the original source inside the file, and Clean Up converts a bilingual TXLF back to the target format. Confidence: **High** for the workflow description. TXLF is XLIFF 1.2 **plus the gs4tr extension namespace** `http://www.gs4tr.org/schema/xliff-ext` (inherited from GlobalSight), verified from genuine vendor-generated documents and from an independent implementation's documentation. Confidence: **High** for the namespace and for the element/attribute inventory observed in genuine files; **no public Wordfast TXLF schema exists**, so per-attribute semantics outside that inventory are **unsupported**, not inferred. TXLF carriage of segments, states, notes and inline codes is therefore modelled per attribute against observed evidence only (`docs/txlf-wordfast-workflow.md` §0).

### What remains unknown

- Current internal TM database/index implementation.
- Native filter libraries.
- Fuzzy scoring formula.
- Editor internals.
- TXLF per-attribute semantics beyond the observed gs4tr inventory (no public schema); the meaning of `gs4tr:md5checksum`/`gs4tr:system-attributes` and the algorithms behind the file counters are unverified and are preserved rather than recomputed.

### Engineering lesson

Wordfast is a reminder that interoperability is not “XLIFF support” in the abstract. Real projects move between SDLXLIFF, TXLF, MQXLIFF, MXLIFF, and generic XLIFF; each dialect carries different metadata and tag semantics.

## 4.6 Across Language Server

**Product model.** Enterprise translation management server for organisations and language-service providers.  
**Public source availability.** Closed core; public SDK/API help.

### What is verified

- **API technology:** Across SDK help states that the crossTank and crossTerm APIs use the Open Data Protocol (OData). It documents crossConnect for content systems and external editing, Across XLIFF format/extensions, paragraph states/flags, and display-text packages. Confidence: **High** for API/format surface.
- **XLIFF extensions:** Across documents Across-specific extensions to XLIFF elements and attributes, including `<trans-unit>` extensions, paragraph states, and `<bpt>`, `<ph>`, and `<x>` attributes. Confidence: **High**.
- **Enterprise orientation:** Across positions the Language Server as an enterprise/LSP TMS with document settings templates and controlled check-in processing. Confidence: **Medium–High** for product positioning; internals remain closed.

### What remains unknown

- Core document model implementation.
- TM retrieval/scoring internals.
- Rendering/preview internals.
- Database schema and service topology.

### Engineering lesson

Across illustrates the enterprise end of the spectrum: controlled deployment, terminology/TM APIs, connector governance, and explicit XLIFF dialect management matter as much as translator ergonomics.

## 4.7 RWS Language Weaver

**Product model.** Machine-translation platform (cloud and Edge/on-premise), integrated with Trados workflows and usable independently through APIs.  
**Public source availability.** Closed MT platform; public developer portal.

### What is verified

- Language Weaver APIs allow external applications to integrate secure real-time neural MT; cloud and Edge deployments expose documented endpoints; RWS provides REST API documentation and SDKs. Confidence: **High**.
- Language Weaver documentation describes enterprise MT capabilities such as language detection, OCR-related features, document summarisation, and quality estimation at product level. Confidence: **Medium–High** for documented product capabilities; model internals are not disclosed.

### What remains unknown

- Model architectures, training data, tokenisation, inference stack, and quality-estimation algorithms.
- Exact document-format handling internals for MT document translation.

### Engineering lesson for VeritasCAT

Treat MT/LLM systems as **replaceable suggestion providers behind a contract**, never as the owner of segments, tags, terminology decisions, or document reconstruction.

## 4.8 Apertium and Argos Translate in the CAT ecosystem

Apertium and Argos Translate are not CAT engines. They matter because CAT platforms need MT connectors, offline MT options, and language-technology components.

- **Apertium** is an open-source rule-based machine-translation platform with language-pair data, dictionaries, and transfer components. It is relevant where rule-based MT, morphological analysis, or less-resourced language tooling is strategically important. It does not provide DOCX skeleton reconstruction, TM management, or a translator workbench.
- **Argos Translate** is an open-source offline neural MT library in Python based on OpenNMT/CTranslate2, with installable `.argosmodel` packages and a Python/CLI/GUI surface; LibreTranslate builds an API/web application on top of it. It is relevant as a self-hosted MT provider candidate, subject to language-pair quality and licensing/model checks. It must sit behind the same tag-protection and QA contract as any cloud MT provider.

**Confidence:** High for project identity and broad architecture from project materials; Low for any claim that either system is suitable for a given language pair without evaluation.

---

# 5. Open-source repository analysis

## 5.1 OmegaT — Java desktop CAT with mature filters and local TM behaviour

**Repository evidence:** `build.gradle`, `gradle/libs.versions.toml`, `src/main/java/org/omegat/filters2`, `filters3`, `filters4`, `core/matching`, `core/segmentation`, `core/tagvalidation`, `gui/editor`.

### Established facts

- **Language/build:** Java, Gradle. Version catalogue includes PDFBox 3.0.8, Lucene 9.12.3, ICU4J 78.3, LanguageTool (OmegaT-published artefacts), JGit 7.7.1, SVNKit, Jackson, Guava, Caffeine, Morfologik, jsoup, Juniversalchardet, Groovy, Nashorn, picocli, and FlatLaf. Confidence: **High** for declarations.
- **GUI:** Swing-based editor and dialogs; `EditorTextArea3 extends JEditorPane`, `Document3 extends DefaultStyledDocument`, docking/theme code references VLDocking and FlatLaf. Confidence: **High**.
- **Filter generations:** The tree contains `filters2` (older filter API and many format filters), `filters3` (XML/tag model), and `filters4` (newer ZIP/XML filters). This is evidence of long-lived architectural evolution rather than a single clean rewrite. Confidence: **High**.
- **OpenXML handling:** `MsOfficeFileFilter` selects translatable OOXML parts by options (comments, footnotes, endnotes, headers, footers, Excel comments, slide masters/layouts/notes, diagrams, charts, drawings, sheet names). `OpenXmlFilter` buffers paragraph/run XML events, creates compact editor tags, preserves run substructures in maps, and explicitly avoids translating `instrText`. Confidence: **High**.
- **TMX/project model:** Core data classes include `ProjectTMX`, `RealProject`, `EntryKey`, `SourceTextEntry`, `TMXEntry`, and protected-part handling. `EntryKey` combines file, source text, id, previous/next context, and path — concrete evidence that context is part of entry identity, not an afterthought. Confidence: **High**.
- **Fuzzy matching:** `FuzzyMatcher.calcSimilarity` computes token-array similarity from an `ISimilarityCalculator`; `LevenshteinDistance` implements token-level edit distance with reusable cost arrays. Confidence: **High** for OmegaT’s baseline algorithm.
- **Segmentation:** `SRX`, `SRXManager`, and `Segmenter` are core classes; the bundled `defaultRules.srx` is an SRX 2.0 document in the LISA namespace with thousands of rule elements and language rules. Confidence: **High**.
- **Tag validation:** `TagValidation` inspects OmegaT tags, printf variables, Java MessageFormat variables, whitespace, and remove-patterns; `TagRepair` can fix missing/extraneous/malformed tags. Confidence: **High**.

### Architectural interpretation (L4)

OmegaT is a strong reference for desktop CAT ergonomics, filter breadth, SRX segmentation, tag validation, and local/project TM behaviour. It is not a blueprint for multi-tenant SaaS. Its GPLv3+ licence is decisive: learning from it is safe; copying code into a proprietary product is a legal decision, not a technical shortcut.

## 5.2 Okapi Framework — the most instructive open document-processing architecture

**Repository evidence:** root `pom.xml` (1.49.0-SNAPSHOT in the inspected main tree), `okapi/core`, `okapi/filters`, `okapi/libraries`, `okapi/tm/pensieve`, `applications`, `integration-tests`.

### Established facts

- **Language/build:** Java, Maven multi-module. Top-level modules include `superpom`, `okapi`, SWT UI, shared changes, applications, and integration tests. Confidence: **High**.
- **Core abstractions:** `IFilter extends AutoCloseable, Iterator<Event>`; `IFilterWriter`; `ISkeletonWriter`; resources include `TextUnit`. The event/resource/skeleton split is explicit in code. Confidence: **High**.
- **Filter breadth:** Filter modules include abstractmarkup, archive, DOCX/OOXML (`openxml`), HTML, ICML, IDML, JSON, Markdown, MIF, OpenOffice, PDF, PO, properties, RTF, subtitles, table, TMX, TTX, TXLF-like/Wordfast-related packages (`txml`, `sdlpackage`, `wsxzpackage`), XLIFF, XLIFF 2, XML stream, YAML, and more. Confidence: **High** for module existence; production quality varies by filter and must be tested per format.
- **OpenXML depth:** The OpenXML filter contains specialised classes for blocks, runs, run properties, styles, relationships, shared strings, worksheets, slides, charts, drawings, numbering, revisions/fragments, markup skeletons, and zip skeletons. Its POM depends on `okapi-core`, abstractmarkup filter support, Woodstox, common IO, JAXB artefacts for tests/bindings, and test libraries. Confidence: **High**.
- **PDF filter:** The PDF filter module depends on PDFBox/PDFBox-IO and ICU4J. Confidence: **High** for dependency declaration; it does not prove layout-perfect PDF reconstruction.
- **Segmentation:** `lib-segmentation` provides `SRXDocument`, `SRXSegmenter`, compiled rules, and language maps; test resources include Trados and LanguageTool-derived SRX examples. Confidence: **High**.
- **Verification:** `lib-verification` includes checkers for blacklisted terms, characters, general issues, inline codes, length, localisable content, patterns, quality-check sessions/reports, and a LanguageTool connector. Confidence: **High**.
- **Terminology:** `lib-terminology` includes concept/lang/term entries, TBX support packages, CSV/TSV/simple-TB readers, and term access interfaces. Confidence: **High**.
- **TM:** Pensieve is a Lucene-backed TM writer/seeker. `PensieveWriter` configures Lucene with `BooleanSimilarity`; `PensieveSeeker` uses `IndexSearcher`, retrieves hits, and adjusts fuzzy hit type/score based on whitespace, codes, and casing differences. Confidence: **High**.
- **Licence:** Apache License 2.0. Confidence: **High**.

### Architectural interpretation (L4)

Okapi is the closest open analogue to the “filter + event + skeleton” core that VeritasCAT needs. Its Apache-2.0 licence makes reuse legally plausible, subject to dependency and patent/notice review. The main risk is operational: introducing a Java service into a TypeScript/Python team must be justified by measured filter coverage and round-trip tests, not by reputation alone.

## 5.3 MateCat — inspectable web CAT product architecture

**Repository evidence:** branch `develop`, `composer.json`, `package.json`, `lib/Model/Conversion/Filters.php`, `lib/Model/Conversion/ConversionHandler.php`, `lib/Utils/TaskRunner`, `nodejs/package.json`, `public/js/components/segments`.

### Established facts

- **Backend:** PHP ≥8.3. Composer requires include DeepL PHP, Elasticsearch PHP client 8.*, Google API client, Gemini client, MateCat Klein routing, Simple-S3, Subfiltering, Whole-Text-Finder, XLIFF Parser, ICU-Intl, Monolog, OpenAI client, PHPMailer, PhpSpreadsheet, PHPTAL, Predis, Symfony Cache/Console, Stomp PHP, OAuth libraries, and PHP extensions including PDO MySQL, ZIP, XML, intl, mbstring, GD, Redis. Confidence: **High** for declared dependencies.
- **Frontend:** React 18, Draft.js, Flux-era stores/actions, react-virtual, Socket.IO client, Vite, Jest/Testing Library, Radix UI components, and many MateCat-specific segment components. Confidence: **High**.
- **Realtime/socket service:** `nodejs/package.json` defines `matecat-socket-server` using Socket.IO, Redis adapter, sticky sessions/cluster adapter, STOMP client, JWT, Winston. Confidence: **High**.
- **Background work:** PHP code uses ActiveMQ/STOMP handlers, Redis task coordination, daemons/workers for project creation, TM analysis, propagation, jobs, and bulk segment status changes. Confidence: **High**.
- **Conversion boundary:** `Filters.php` defines source-to-XLIFF and XLIFF-to-target endpoints (`/api/v2/original2xliff`, `/api/v2/xliff2translated`) and reads a `Filters-Instance` response header. `ConversionHandler` computes a cache hash from file SHA-1, segmentation rule, extraction parameters, and source language; it stores original + converted XLIFF cache packages. Confidence: **High** for the OSS boundary.
- **Editor:** Public JS includes segment components, tag entities, glossary components, Lexiqa highlighting, segment footer tabs, contribution/TM APIs, issue/version APIs, and segment filtering. Confidence: **High**.
- **Licence:** Repository `LICENSE.md` is GNU LGPL v3 text. Confidence: **High** for the repository licence file; product/service terms for hosted offerings may differ.

### Architectural interpretation (L4)

MateCat is proof that a serious web CAT is a distributed system even when the user sees one editor: conversion, analysis, propagation, realtime, search/logging, storage, and MT/TM integrations all have separate failure modes. Its most reusable lesson for VeritasCAT is the explicit conversion-service boundary and cache key discipline. Its PHP/ActiveMQ/MySQL choices should not be copied unless the team already has that operational competence.

## 5.4 translate-toolkit — format conversion and linguistic QA library, not a TMS

**Repository evidence:** `pyproject.toml`, `translate/storage`, `translate/convert`, `translate/search`, `translate/filters`, `translate/tools`.

### Established facts

- **Language/runtime:** Python ≥3.11. Core dependencies are `lxml` and `unicode-segmentation-rs`; optional dependencies include RapidFuzz (Levenshtein), charset-normalizer, fluent.syntax, vobject, iniparse, mistletoe for Markdown, phply, pyparsing, pyenchant, aeidon for subtitles, tomlkit, and ruamel.yaml. Confidence: **High**.
- **Storage model:** `translate/storage/base.py` defines `TranslationUnit` and `TranslationStore`; storage modules cover PO, XLIFF, XLIFF 2, TMX, TBX, RESX, JSON, YAML, TOML, properties, HTML, IDML, ODF-related formats, subtitles, TS, RC, CSV, and many legacy formats. Confidence: **High**.
- **Placeables:** `translate/storage/placeables` implements XLIFF-inspired placeable types (`Bpt`, `Bx`, `Ept`, `Ex`, `G`, `It`, `Ph`, `Sub`, `X`) and string-element parsing. The module documentation explicitly frames placeables as substitutions, hidden inline formatting, and protected variables. Confidence: **High**.
- **Matching:** `translate/search/match.py` implements a TM matcher and terminology matcher; `lshtein.py` uses RapidFuzz Levenshtein when available, with a slower built-in fallback. Confidence: **High**.
- **Checks:** `translate/filters/checks` contains checker infrastructure and profiles (standard, LibreOffice/OpenOffice, Mozilla, KDE, GNOME, Drupal, iOS, minimal, etc.), with tag and terminology check modules. Confidence: **High**.
- **Conversion tools:** Command-line converters include html2po/po2html, idml2po/po2idml, md2po/po2md, odf2po/po2odf, oo2po/po2oo, xliff2po/po2xliff, resx, subtitles, YAML/JSON/TOML, and many others. Confidence: **High**.
- **Licence:** GPL-3.0-or-later. Confidence: **High**.

### Architectural interpretation (L4)

translate-toolkit is extremely valuable as a reference for format coverage, placeables, checks, and conversion semantics. Its GPL licence and PO-centred heritage mean VeritasCAT should generally **learn and test against it**, or use it in a GPL-compatible deployment, rather than embedding it blindly into a proprietary service.

## 5.5 translate5 — important product, limited current source evidence

The current public repository states that translate5 stopped publishing source code freely on GitHub in summer 2026 while continuing customer collaboration and support. The repository therefore supports:

- product existence, GPLv3 licence statement, changelog evidence;
- changelog references to Okapi integration version updates, TermTagger/stanza work, editor behaviour fixes, SDLXLIFF export track-change fixes, OpenID Connect fixes, and task/segment-grid issues.

It does **not** support confident claims in this report about the current editor’s framework, database schema, or internal filter wiring. Any architecture attributed to translate5 beyond public documentation/changelog would be speculation.

### Engineering lesson

This is a live example of evidence decay: a project can be historically open, currently supported, and still not fully source-inspectable today. Procurement and architecture decisions must record **which version and which artefact** was inspected.

## 5.6 LibreOffice as a conversion/rendering component

LibreOffice is relevant in three distinct ways:

1. **Headless conversion:** `soffice --headless --convert-to` can convert between Office/OpenDocument and other formats and can produce PDF. This is useful for previews and some interchange tasks.
2. **Rendering approximation:** LibreOffice can render DOCX/XLSX/PPTX to PDF/images for visual preview, but its layout engine is not Microsoft Word’s. Pagination, fonts, and text metrics can differ.
3. **Filter knowledge:** LibreOffice’s import/export filters are a major open-source reference for Office/OpenDocument interoperability.

LibreOffice should not be used silently as the authoritative DOCX round-trip engine for a CAT tool unless tests prove that the conversion preserves the structures the product promises. Converting DOCX → ODT → DOCX, or DOCX → HTML → DOCX, is a fidelity risk. The safer CAT pattern is to keep the original OOXML package as the skeleton and use LibreOffice only for **preview rendering** or explicitly lossy conversions.

## 5.7 Repository comparison

| Project | Best use as reference | Reuse potential | Main caution |
|---|---|---|---|
| OmegaT | Desktop CAT behaviour, SRX, tag validation, filter breadth, local TM. | Learn; plug-in concepts; test corpus behaviour. | GPLv3+; Java/Swing architecture not a SaaS template. |
| Okapi | Filters, events, skeletons, SRX, XLIFF/TMX, QA, terminology. | Highest for document-processing reuse; Apache-2.0. | Java operational cost; per-filter quality must be proven. |
| MateCat OSS | Web CAT product architecture, conversion boundary, jobs, editor behaviours. | Learn; possible LGPL component analysis. | PHP/ActiveMQ/MySQL stack; hosted product may differ. |
| translate-toolkit | Format conversion semantics, placeables, checks, PO/XLIFF/TMX/TBX handling. | Learn; GPL-compatible tooling; test oracle. | GPL-3.0-or-later; PO-centred model not a document skeleton engine by itself. |
| translate5 | Enterprise task/workflow concepts; changelog evidence. | Evaluate commercially/with vendor collaboration. | Current full source not public in the inspected repo. |
| LibreOffice | Preview rendering and conversion fallback. | Sidecar worker only. | Not Word-identical; heavyweight process; conversion can be lossy. |
| Argos Translate | Offline MT provider. | Behind MT connector. | Language-pair quality varies; not a CAT engine. |
| Apertium | Rule-based MT/morphology for specific language strategies. | Connector/component where justified. | Pair-specific data quality; not document processing. |

---

# 6. Programming language and framework inventory

## 6.1 Languages demonstrably used in real CAT ecosystems

| Language | Demonstrated CAT use | Strengths for CAT | Limitations / risks |
|---|---|---|---|
| Java | OmegaT, Okapi, many filters, Lucene ecosystem. | Mature XML/ZIP handling, Lucene, PDFBox, POI/docx4j, strong concurrency, cross-platform desktop/server. | Verbose; JVM operations; Swing is legacy for new web UX; team must manage Maven/Gradle and JVM memory. |
| C# / .NET | Trados Studio plug-ins and SDK; memoQ WS API implemented with WCF at the API layer. | Open XML SDK, strong Windows/Office ecosystem, excellent tooling, good enterprise integration. | Windows/desktop heritage; .NET Framework plug-in constraints differ from modern .NET; cross-platform document services need care. |
| TypeScript/JavaScript | MateCat React frontend; Phrase/Smartcat-class web editors generally; Node socket services. | Best browser editor ecosystem, fast product iteration, shared types with APIs, virtualised grids. | Weak for heavy document parsing; CPU-bound work blocks event loop; package churn; must isolate workers. |
| Python | translate-toolkit, Argos Translate, document/AI ecosystems. | `lxml`, zipfile, PDF/OCR, NLP, test tooling, rapid filter prototyping, strong data libraries. | Performance for very large TM reranking needs design; type discipline must be enforced; some Office libraries are simplified. |
| PHP | MateCat open-source application. | Productive web TMS backends, mature hosting, PhpSpreadsheet/PHPTAL ecosystem in MateCat’s case. | New teams rarely choose it for greenfield CAT unless already invested; long-running workers need careful process management. |
| C/C++ | Poppler, many PDF/font/text engines, native libraries under higher-level tools. | Performance, PDF rendering, font/layout internals. | Memory safety, build complexity, slower product development; usually consumed as libraries/services. |
| Rust | `unicode-segmentation-rs` in translate-toolkit; modern text/search components. | Unicode segmentation, performance, memory safety, WASM possibilities. | Smaller CAT-specific library ecosystem; hiring/team cost; integration boundaries must be designed. |
| SQL | Every serious TM/TMS data model. | Constraints, transactions, joins, audit, reporting, pg_trgm/full-text in Postgres. | Poor schema design becomes permanent; JSON abuse destroys queryability. |
| Kotlin | JVM-adjacent possibilities; not established as a primary inspected CAT core here. | Concise JVM development, Java interop. | No need to introduce without team advantage. |

## 6.2 Language choice by component (proposed for VeritasCAT)

| Component | Recommended first choice | Why | Acceptable alternative |
|---|---|---|---|
| Web editor | TypeScript + React | Existing investment; component ecosystem; virtualised lists; strong typing for segment/tag models. | Vue/Svelte if team is stronger there. |
| Application API | TypeScript (modular monolith) or Python FastAPI | Keep domain logic testable and close to product team. If Supabase is central, still put invariants in a backend service. | .NET if the organisation is Microsoft-centred. |
| Document processing | Python first; Java/Okapi sidecar where proven | Python has the fastest path to OOXML/XML/PDF/OCR prototypes and tests; Okapi gives filter depth. | .NET Open XML SDK service if the team is .NET-strong. |
| TM retrieval | SQL + Python/TypeScript service logic | Postgres can carry early scale; scoring must be explicit and testable. | Java/Lucene if adopting Okapi Pensieve-like design. |
| Preview rendering | LibreOffice headless worker; PDF renderer | Isolation and fidelity tiering. | Commercial rendering SDK where justified. |
| MT/AI gateway | TypeScript or Python service | Provider SDKs, rate limiting, cost logging, prompt/tag protection. | Keep inside API monolith until volume justifies split. |

The evidence does **not** support rewriting everything in one fashionable language. CAT systems are naturally polyglot at the edges because document, PDF, MT, and browser ecosystems do not share one best runtime.


---

# 7. Package and dependency catalog

The table distinguishes three states:

- **Found:** declared or used in an inspected CAT repository.
- **Documented:** official library/tool documentation supports the capability; not claimed to be used by a named CAT vendor unless stated.
- **Proposed:** recommended for evaluation in VeritasCAT.

A package being listed as “found” proves a manifest or code relationship. It does not prove that the package powers every related feature in production.

| Category | Real packages/tools | Found / Documented / Proposed | Engineering assessment |
|---|---|---|---|
| DOCX / OOXML processing | Open XML SDK (.NET); Apache POI; docx4j; python-docx; direct `zipfile` + `lxml`; Okapi OpenXML filter; OmegaT OpenXML filter | Found: Okapi/OmegaT custom filters. Documented: SDK/POI/docx4j/python-docx. Proposed: direct OOXML for VeritasCAT DOCX core. | For CAT, the decisive capability is not “open a document”; it is stable mapping from segments to parts/runs/text nodes and back. Direct OOXML gives control; high-level libraries can hide or normalise structures. |
| PDF text extraction/rendering | Apache PDFBox; PyMuPDF (`fitz`); Poppler (`pdftotext`, `pdftoppm`); PDF.js | Found: PDFBox in OmegaT/Okapi manifests. Documented/Proposed: PyMuPDF/Poppler/PDF.js. | Extraction quality depends on encoding maps, glyph order, and layout inference. Rendering to image/PDF is a separate capability from extracting reading order. |
| OCR / layout | Tesseract OCR; OCRmyPDF; PaddleOCR; commercial document AI | Proposed. | OCR output must carry page/block/line geometry and confidence. Never mix OCR text into the same fidelity promise as native digital text. |
| HTML parsing | jsoup (Java); `lxml.html`; parse5 / htmlparser2 (Node); BeautifulSoup | Found: jsoup in OmegaT ecosystem context; lxml in translate-toolkit. Proposed: parser per runtime. | Use a real HTML parser, not regex. Preserve entities, attribute translation rules, script/style exclusion, and template syntax. |
| XML processing | Woodstox/StAX (Java); `lxml` (Python); XML DOM/SAX/StAX; Jackson XML where appropriate | Found: Woodstox in Okapi OpenXML POM; lxml in translate-toolkit. | For large files prefer streaming/event parsing with explicit buffering around paragraphs/units. Disable DTD external entities by default. |
| Markdown parsing | mistletoe (Python); markdown-it (TS); CommonMark parsers | Found: mistletoe optional in translate-toolkit. Proposed: markdown-it or mistletoe. | Translate text spans, not raw Markdown blindly. Protect code fences, link targets, images’ URLs, tables, and inline HTML. |
| IDML processing | Okapi IDML filter; translate-toolkit `idml2po/po2idml`; Adobe IDML specification | Found: Okapi and translate-toolkit. | IDML is a ZIP package of XML stories/designmaps/spreads. It needs package-aware handling; a DOCX library is irrelevant. Layout overflow remains a desktop-publishing risk. |
| XLIFF parsing/writing | Okapi XLIFF/XLIFF2 filters and `lib-xliff2`; translate-toolkit `xliff.py`, `xliff2.py`, `poxliff.py`; MateCat `matecat/xliff-parser`; RWS File Type Support Framework | Found across repos. | Validate against schemas where possible, but also handle vendor dialects: SDLXLIFF, MXLIFF, MQXLIFF/MQXLIFF, TXLF, Across XLIFF. |
| TMX parsing/writing | Okapi TMX filter/Pensieve TMX support; translate-toolkit `tmx.py`; OmegaT TMX project handling | Found. | TMX import must handle inline codes, properties, multiple `<tuv>` elements, segmentation status, and legacy encodings. |
| TBX terminology | Okapi `lib-terminology` TBX packages; translate-toolkit `tbx.py`; ISO 30042 TBX | Found/Documented. | TBX is concept-oriented. Do not flatten it into a two-column glossary without losing synonyms, forbidden status, POS, gender, domain, and notes. |
| SRX segmentation | Okapi `SRXDocument/SRXSegmenter`; OmegaT `SRX/Segmenter`; ICU4J rules as a companion | Found. | SRX is regex-rule based and language-specific. Rules must be versioned with the project because changing them changes segment identity and TM leverage. |
| Unicode normalisation | ICU4J; Python `unicodedata`; `unicode-segmentation` (Rust/JS ecosystems) | Found: ICU4J in Okapi/OmegaT; unicode-segmentation-rs in translate-toolkit. | Normalisation for matching must be separate from stored display text. Over-normalisation creates false exact matches. |
| Language identification | ICU, Juniversalchardet (encoding), lingua/CLD-style libraries, fastText langid where justified | Found: encoding detection in OmegaT dependencies. Proposed: explicit language ID only as assistance. | Never let automatic language ID override project language assignment without user-visible provenance. Critical for Pashto/Dari/Arabic-script workflows. |
| Sentence segmentation/tokenisation | ICU4J BreakIterator; Lucene analysers; Morfologik; `unicode-segmentation-rs`; Stanza/spaCy where justified | Found across repos. | Sentence segmentation (SRX/ICU) and tokenisation for TM scoring are related but different operations. |
| TM similarity search | Lucene (Okapi Pensieve; OmegaT tokenizers/search ecosystem); RapidFuzz (translate-toolkit optional); custom Postgres reranking | Found. Proposed: Postgres candidate retrieval + reranker first. | Candidate retrieval controls recall; reranking controls precision. Measure both. |
| Fuzzy matching | Levenshtein/Damerau–Levenshtein; token edit distance; character n-grams; Jaro/Jaccard as auxiliary signals | Found: OmegaT and translate-toolkit Levenshtein approaches. | A production score should be tag-aware and number/placeholder-aware. Publish the scoring definition internally and test calibration. |
| Full-text/multilingual search | Postgres FTS + `pg_trgm`; Lucene; Elasticsearch/OpenSearch | Found: Lucene/Elasticsearch client in MateCat manifest. Proposed: Postgres first. | Search for concordance is not the same workload as fuzzy TM candidate retrieval. Split only when metrics demand. |
| Database access/migrations | PDO (MateCat); JPA/JDBC (Java); SQLAlchemy/Alembic (Python); Prisma/Drizzle/Kysely (TS); Supabase Postgres | Found/Proposed. | Migrations must be versioned and reversible where practical. Domain invariants belong in services + constraints, not only UI code. |
| Editor grids/virtualisation | React + `@tanstack/react-virtual` (successor ecosystem to react-virtual); MateCat used react-virtual; AG Grid as commercial option | Found: react-virtual in MateCat. Proposed: TanStack Virtual. | CAT grids need variable row heights, keyboard navigation, filters, and segment status rendering. Generic data grids need heavy customisation for the segment editor cell. |
| Rich-text editing | Draft.js (MateCat legacy), Slate, ProseMirror, TipTap, Lexical, CodeMirror/Monaco for code-like formats | Found: Draft.js in MateCat manifest. Proposed: constrained custom editor or ProseMirror/Slate only with a CAT tag schema. | Do not let a generic rich-text model invent formatting. Tags should be atomic, non-editable nodes with IDs. |
| Inline tags/protected content | XLIFF inline codes (`<g>`, `<x>`, `<bx>`, `<ex>`, `<bpt>`, `<ept>`, `<ph>`, `<it>`); OmegaT compact tags; Okapi `Code` model; translate-toolkit placeables | Found. | The internal tag model is more important than the editor widget. Store tag ID, kind, pairing, native data reference, display label, and whether it can move/split. |
| Diff/change tracking | diff-match-patch (MateCat dependency); Java diff libraries in OmegaT ecosystem (`gnudiff4j`); Git-style diff for review | Found. | Segment revision diffs should be word/token aware and tag aware; character diff alone is noisy for translators. |
| Document conversion | LibreOffice headless; Okapi filters; MateCat Filters service; commercial SDKs (Aspose/GroupDocs class) | Found/Documented/Proposed. | Conversion for interoperability is not the same as skeleton-preserving CAT ingestion. Label lossy paths. |
| Spreadsheet processing | openpyxl; Apache POI; Open XML SDK; PhpSpreadsheet (MateCat dependency) | Found/Documented. | Preserve formulas, shared strings, styles, sheet visibility, comments, drawings, and number formats. Translate only selected cell/string content. |
| PowerPoint processing | python-pptx; Apache POI HSLF/XSLF; Open XML SDK; Okapi OpenXML | Documented/Found. | Text lives in shapes, placeholders, tables, notes, masters/layouts, charts, SmartArt. Geometry and overflow must be checked after translation. |
| Background jobs/queues | ActiveMQ/STOMP + Redis (MateCat); Java executors; Celery/RQ/Arq (Python); BullMQ (Node); Postgres job table/`pg-boss` class | Found/Proposed. | Jobs need idempotency keys, attempt counts, dead-letter state, progress, and artifact references. A queue is not a workflow database. |
| Realtime collaboration | Socket.IO + Redis adapter (MateCat Node service); WebSockets; Server-Sent Events; Supabase Realtime | Found/Proposed. | Realtime presence is easy; conflict semantics are the hard part. Use segment ownership/leases + revision checks. |
| Authentication/RBAC | Supabase Auth/Postgres RLS; OAuth2/OIDC; memoQ-style resource APIs as design warning | Proposed. | Authorisation must be enforced server-side per organisation/project/resource. Integration tokens need scopes and expiry. |
| Testing/QA | JUnit, AssertJ, Mockito, XMLUnit (Java); pytest (Python); Jest/Testing Library (MateCat); Playwright for browser flows | Found. | Document round-trip tests and tag-integrity tests are more valuable than snapshot tests alone. |
| File storage/streaming | S3-compatible storage; Supabase Storage; local filesystem cache packages (MateCat); ZIP streaming | Found/Proposed. | Store hashes, sizes, media type, scan status, and lifecycle state. Never trust a client-supplied path or filename. |
| Performance monitoring | Monolog/Elasticsearch handler (MateCat); OpenTelemetry; structured logging; Sentry-class error tracking | Found/Proposed. | Ingestion/export jobs need per-stage timings and failure taxonomies, not only HTTP logs. |
| MT/AI integration | DeepL PHP, Google/Gemini/OpenAI/Lara clients in MateCat manifest; Language Weaver APIs; Argos Translate | Found/Documented. | Provider connectors must protect tags/placeholders, log cost/latency, respect confidentiality, and support human review. |

## 7.1 Licensing snapshot for major reusable components

| Component | Licence signal from inspected evidence | Practical consequence |
|---|---|---|
| Okapi Framework | Apache-2.0 | Reuse is plausible in commercial systems with notices and dependency review. |
| OmegaT | GPLv3+ | Do not copy into proprietary code without legal advice; use as behavioural reference. |
| translate-toolkit | GPL-3.0-or-later | Same caution; valuable as oracle/test reference or GPL-compatible tooling. |
| MateCat repository | LGPLv3 text in `LICENSE.md` | Component-level reuse requires careful boundary analysis; hosted-service terms may differ. |
| translate5 | GPLv3 statement in README | Current source availability is limited; engage vendor/community rather than assuming code access. |
| LibreOffice | MPL/LGPL family (project licence) | Usually deploy as separate process; still requires licence/notice compliance and security patching. |
| Apache PDFBox/POI/Lucene/ICU4J | Apache-2.0 / Unicode licence family | Generally integration-friendly; verify each artefact and transitive dependency. |
| python-docx/openpyxl/python-pptx/PyMuPDF | MIT/BSD-style for several Python libs; PyMuPDF has AGPL/commercial dual licensing historically — verify current version before use | Licence checks must be per version and per distribution model, especially for PyMuPDF and OCR/AI services. |

No licence conclusion here replaces legal review. The engineering rule is simpler: **record every dependency, its version, licence, source, and whether it is linked, called as a process, or accessed over a network.**

---

# 8. Document ingestion architecture

## 8.1 End-to-end pipeline

A production ingestion pipeline should be explicit enough that a failure can be localised to one stage and one artifact.

```mermaid
flowchart TD
  A[Upload request] --> B[Create ingestion job + idempotency key]
  B --> C[Stream to quarantined object storage]
  C --> D[Hash, size, media-type and malware checks]
  D --> E{Signature and extension agree?}
  E -- No --> X[Reject or quarantine with reason]
  E -- Yes --> F[Format detector]
  F --> G[Format filter / parser in sandbox]
  G --> H[Structural extraction]
  H --> I[Segmentation + inline-tag protection]
  I --> J[Persist source-file version, document model, segments]
  J --> K[TM pre-analysis / terminology tagging]
  K --> L[Preview artifact generation]
  L --> M[Job state: READY or FAILED with stage + code]
  X --> M
```

### Stage-by-stage requirements

1. **Upload and validation:** stream large files; do not load whole ZIP/PDF into memory by default. Record original filename separately from storage key.
2. **File-type detection:** combine extension, MIME sniffing, magic bytes, and package inspection. A `.docx` is a ZIP; a ZIP is not necessarily a DOCX.
3. **MIME/extension/signature checks:** reject mismatches or route to manual review. Never execute macros or scripts from uploaded packages.
4. **Archive inspection:** enforce entry count, total uncompressed size, compression ratio, path traversal rules, nested-archive policy, and symlink rejection.
5. **Format-specific parsing:** run in a worker with CPU/memory/time limits. Parsers must be configured against XXE, billion-laughs, and decompression bombs.
6. **Structural extraction:** produce document nodes with stable locators: file part, path, paragraph/unit index, run spans, table cell coordinates, slide/shape IDs, sheet/cell references, HTML XPath-like locators, JSON pointers, subtitle cue IDs.
7. **Text-node identification:** apply format rules and user extraction parameters: comments on/off, footnotes on/off, headers/footers, hidden sheets, masters/layouts, alt text, fields, tracked changes policy.
8. **Segmentation:** segment extracted text units with SRX/ICU rules appropriate to the source language. Preserve the unsplit unit and the segment boundaries.
9. **Inline markup extraction:** convert formatting/structure inside a segment into tag objects. Keep native references so export can restore exact run properties.
10. **Protected content:** numbers, URLs, emails, variables, ICU/MessageFormat placeholders, product names, and do-not-translate spans are marked according to project rules.
11. **Segment IDs:** generate stable IDs from source-file version + document node locator + segment ordinal + segmentation-rules version. Do not use only array position in a mutable list.
12. **Translation-unit creation:** store source segment, tag map, context (previous/next, structural path), word count, and TM match candidates.
13. **Persistence transaction:** segments become visible only when the document model, skeleton reference, and job state are consistent.
14. **Editor rendering:** the editor reads segment DTOs, not native files.
15. **Export:** read a consistent translation snapshot, reinsert targets, validate package, then publish the deliverable artifact.

## 8.2 Which stages are shared and which are format-specific?

| Shared services | Format-specific modules |
|---|---|
| Upload, hashing, malware scan, job orchestration, artifact registry, segmentation orchestration, TM matching, terminology tagging, QA, export job management, audit. | ZIP/package readers, OOXML run mapping, XLSX shared-string logic, PPTX shape traversal, HTML DOM rules, IDML story traversal, PDF page/block/line extraction, subtitle cue parsing, JSON/YAML key rules. |

The most common architectural mistake is to build a “universal text extractor” that returns plain strings. That destroys the locators and tag references needed for reconstruction. The correct shared abstraction is a **document model with format-specific locators**, not a bag of strings.

## 8.3 “Skeleton Preview Unavailable”: diagnostic model

A preview failure after ingestion usually means one artifact in a chain is missing or inconsistent. Treat the message as a symptom, not a diagnosis.

| Possible cause | Evidence to check | Distinguishing test |
|---|---|---|
| Source object missing | Artifact registry row vs object-storage HEAD; checksum; storage key version. | Recompute SHA-256 from stored object; compare with `source_files.sha256`. |
| Wrong storage key / environment prefix | Job log, bucket name, key template version, tenant ID in key. | List objects under project prefix; look for orphaned upload with same hash. |
| Ingestion job failed before skeleton creation | Job stage, worker exception, parser exit code, dead-letter record. | Re-run parser on quarantined copy in sandbox with same filter version. |
| Skeleton generated but not committed | DB transaction log; document row state; artifact state transitions. | Check whether segments exist while `skeleton_artifact_id` is null. |
| Preview renderer failed | Renderer logs, LibreOffice/converter exit status, font errors, timeout. | Render the skeleton/original with the same worker image; test a known-good DOCX. |
| Broken relationships/assets | OOXML relationship validation; missing media/fonts; IDML links. | Run package validation: every `r:id` resolves; every relationship target exists or is external. |
| Unsupported feature | Parser warnings, filter capability matrix, file feature inventory. | Minimise the file: remove charts/SmartArt/fields/objects until preview succeeds. |
| Version mismatch | Filter version, segmentation version, preview generator version stored on job. | Reprocess with pinned versions; compare artifact metadata. |
| Async race | Editor requested preview before job reached READY; stale CDN/object cache. | Check job state timeline and artifact `created_at` vs request time. |
| Tenant/permission error disguised as missing preview | Authorisation logs; signed URL expiry; RLS denial. | Access the object with service credentials; then test user-scoped access. |

Required diagnostic sequence: **job state → artifact registry → object existence/hash → parser log → skeleton completeness → preview renderer log → relationship validation → permission check**. Do not start by re-uploading the file; that destroys evidence.

---

# 9. DOCX and OOXML engineering

## 9.1 The DOCX package is the document

A DOCX file is an Open Packaging Conventions ZIP package. The parts most relevant to CAT are:

| Part | Role in translation engineering |
|---|---|
| `[Content_Types].xml` | Maps extensions/part names to content types. Export must keep it consistent if parts are added/removed. |
| `_rels/.rels` | Package-level relationships, including the main document part. |
| `word/document.xml` | Main story: paragraphs, tables, sections, fields, bookmarks, revisions, drawings. |
| `word/styles.xml` | Style definitions; may itself need language updates in some workflows, but style names/definitions are usually not translated as body text. |
| `word/numbering.xml` | List numbering definitions; numbering text can be generated and is not simply paragraph text. |
| `word/settings.xml` | Document settings, language/compatibility/track-changes related settings. |
| `word/fontTable.xml`, `word/theme/theme1.xml` | Font and theme metadata; relevant to rendering and language/font fallback. |
| `word/header*.xml`, `word/footer*.xml` | Headers/footers, page numbers/fields, logos. Often translatable. |
| `word/footnotes.xml`, `word/endnotes.xml` | Footnotes/endnotes stories. Often translatable. |
| `word/comments.xml` | Comments. Translatability is a project option. |
| `word/_rels/document.xml.rels` | Relationships from document to headers, footers, images, hyperlinks, styles, numbering, embeddings. Broken IDs corrupt the file. |
| `word/media/*`, embeddings, charts, drawings | Images, embedded objects, chart XML, drawing text. Some contain translatable text outside `document.xml`. |

The professional rule is: **translate selected stories; preserve the package**. Do not rebuild a DOCX from extracted paragraphs unless the product explicitly accepts a lossy conversion.

## 9.2 Paragraphs, runs, and text nodes

In WordprocessingML, a paragraph (`<w:p>`) contains runs (`<w:r>`), hyperlinks, fields, bookmarks, and other elements. A run contains run properties (`<w:rPr>`) and content such as text (`<w:t>`), breaks (`<w:br>`), tabs (`<w:tab>`), drawings, and symbols.

A sentence may be split across runs because of spelling/grammar markers, formatting changes, authoring history, fields, or application behaviour. Example (simplified):

```xml
<w:p>
  <w:r><w:rPr><w:b/></w:rPr><w:t>Payment is due</w:t></w:r>
  <w:r><w:t xml:space="preserve"> within </w:t></w:r>
  <w:hyperlink r:id="rId7"><w:r><w:t>30 days</w:t></w:r></w:hyperlink>
  <w:r><w:t>.</w:t></w:r>
</w:p>
```

A CAT filter must present one translatable segment while remembering that the segment spans four structural children with different properties and a relationship ID. Blindly concatenating all `<w:t>` values gives the right visible sentence but loses export mapping. Blindly creating one new run for the translation preserves the sentence but can destroy bold, hyperlink, language, and revision semantics.

### Safe preservation rules

- Preserve untouched package parts byte-for-byte where possible.
- Preserve paragraph properties (`<w:pPr>`) unless a documented target-language operation changes them.
- Map every segment to part + paragraph locator + ordered run/text spans.
- When the target has the same tag structure, reinsert text into corresponding runs.
- When the target legitimately changes tag order or count, validate pairing and apply a deterministic run-reconstruction policy; record that export used reconstruction rather than direct text replacement.
- Preserve `xml:space="preserve"` semantics for leading/trailing spaces.
- Treat `<w:instrText>` field instructions as protected/non-translatable; translate field result text only under explicit rules.
- Treat bookmarks, comment ranges, proofing markup, and revision elements as structural anchors, not decorative XML.
- Update `w:lang` where the product promises target-language metadata; do not silently rewrite style definitions.

## 9.3 Formatting features: what is easy, what is dangerous

| Feature | Engineering treatment | Risk |
|---|---|---|
| Bold/italic/underline/strike, colour, size, font, character style | Represent as paired inline tags tied to run properties. | Run splitting/merging can change emphasis boundaries. |
| Superscript/subscript, small caps, highlight, shading | Same tag model with property payload/reference. | Editors often hide these; export tests must assert them. |
| Hyperlinks | Paired tag + relationship ID; link target usually protected, display text translated. | Creating a new relationship or losing `r:id` breaks links. |
| Fields (TOC, PAGE, DATE, REF, MERGEFIELD) | Protect instruction; handle result according to rules; consider field update on open. | Translating field codes corrupts generated content. |
| Bookmarks/comment ranges | Preserve anchors and ranges; comments may be separate stories. | Segment splitting can orphan range starts/ends. |
| Revisions (`w:ins`, `w:del`, move ranges) | Policy decision: accept/reject/preserve before translation; never improvise. | Export can produce invalid or misleading revision histories. |
| Footnotes/endnotes | Separate stories with reference anchors in document. | Translating note text without preserving reference IDs disconnects notes. |
| Tables | Preserve grid, spans, cell properties; translate cell paragraphs recursively. | Text expansion changes row height/pagination; nested tables complicate locators. |
| Text boxes / shapes / drawings | Traverse drawing/textbox content; keep geometry and relationships. | Many simple DOCX extractors miss this text entirely. |
| Charts/SmartArt | Chart XML and diagram parts may contain text. | Requires part-specific extraction; pretending body paragraphs cover all text is false. |
| Equations (OMML) | Usually protected or specialist-handled. | Text extraction can corrupt mathematical structure. |
| Content controls | Translate text inside controls while preserving control properties/bindings. | Data-bound controls can be overwritten by document data sources. |

## 9.4 Tables, sections, and pagination

Preserving logical structure is not the same as preserving pagination. Translation changes text length, line breaking, hyphenation, font metrics, and sometimes script direction. Even a perfect OOXML round trip can repaginate because:

- target text is longer or shorter;
- Word substitutes a missing font;
- line-breaking rules differ by language;
- tables allow rows to break across pages or keep with next;
- headers/footers and section breaks interact with page count;
- fields such as TOC and PAGE update when Word opens the file.

Therefore VeritasCAT should promise **structural and formatting-metadata fidelity** for DOCX, with **rendered-preview approximation** unless the exact Word rendering engine is used. Acceptance tests should compare XML/package semantics, not demand identical page count for every translation.

## 9.5 DOCX filter design proposed for VeritasCAT

```text
DOCX package reader
  ├─ validate ZIP + content types + relationships
  ├─ inventory parts and stories
  ├─ select translatable parts by project options
  ├─ StAX/stream parse each part
  │    ├─ buffer one paragraph/story unit
  │    ├─ classify runs, hyperlinks, fields, breaks, drawings
  │    ├─ emit text + tag objects + locator map
  │    └─ write skeleton events/placeholders
  ├─ segment paragraph text without crossing unsafe boundaries
  └─ persist: original artifact + skeleton artifact + segment map

DOCX exporter
  ├─ load original package from immutable storage
  ├─ apply target segments by locator
  ├─ direct text-node replacement when tag structure matches
  ├─ deterministic run reconstruction when it does not
  ├─ update language metadata by policy
  ├─ write new package without touching unrelated parts
  └─ validate ZIP, XML, relationships, content types, and text inventory
```

High-fidelity DOCX work should be tested against a corpus containing: multi-run sentences, mixed formatting, hyperlinks, fields, footnotes, comments, headers/footers, nested tables, merged cells, text boxes, images with alt text, charts, lists, sections, RTL text, CJK text, tracked changes, and content controls.

---

# 10. PDF extraction, OCR, and reconstruction

## 10.1 Why PDF is fundamentally different

A DOCX paragraph says, in effect, “these runs form this paragraph with these properties.” A PDF page says, in effect, “draw these glyphs at these coordinates with these fonts.” Reading order, paragraph boundaries, columns, tables, and even spaces may have to be inferred. Font encoding can make extracted text wrong even when the page looks correct.

| PDF type | Extraction reality | CAT promise that is defensible |
|---|---|---|
| Digitally generated, well-encoded | Text and coordinates can often be extracted with PyMuPDF/PDFBox/Poppler. | Segment translation + translated DOCX/structured output; best-effort PDF regeneration. |
| Tagged PDF | Structure tree helps reading order and accessibility. | Better extraction; still validate. |
| Scanned image-only | No text layer; OCR required. | OCR translation workflow with confidence and human review. |
| Mixed text + scans | Per-page strategy required. | Page-level provenance: native text vs OCR. |
| Complex vector/infographic | Text may be paths, fragmented glyphs, rotated, or clipped. | Extraction may be partial; do not promise completeness without inventory. |
| Forms/interactive | Field values and appearances are separate concerns. | Specialist workflow; validate field/AP streams. |

## 10.2 Extraction pipeline

```mermaid
flowchart TD
  A[PDF artifact] --> B[Page inventory: text? image? rotation?]
  B --> C{Native text sufficient?}
  C -- Yes --> D[Extract blocks/lines/spans + coordinates + fonts]
  C -- No --> E[Render page image]
  E --> F[OCR + layout analysis + confidence]
  D --> G[Reading-order inference]
  F --> G
  G --> H[Segmentation with page/block provenance]
  H --> I[Editor: text + page image context]
  I --> J{Chosen output}
  J --> K[Translated DOCX / XLIFF / structured text]
  J --> L[Best-effort laid-out PDF]
  J --> M[Overlay/redraw PDF with explicit limitations]
```

Required metadata per extracted unit: page number, block/line IDs, bounding boxes, font/size where available, extraction method (`native` or `ocr`), OCR confidence, rotation, and reading-order rank. Without this metadata, translators cannot judge context and the system cannot warn that a page was OCR-derived.

## 10.3 Tools and limits

- **Apache PDFBox (Java):** mature extraction and manipulation; OmegaT and Okapi declare it. Good server-side choice in a Java stack.
- **PyMuPDF (Python):** fast extraction of text, spans, images, and page rendering; excellent for Python document services. Verify current licence terms for the exact version/distribution model before commercial deployment.
- **Poppler:** strong rendering/extraction utilities; useful as a worker tool, especially for page images and text dumps.
- **PDF.js:** browser rendering for preview; not a server-side information-extraction guarantee.
- **Tesseract OCR:** open OCR engine; quality depends on image preprocessing, language data, DPI, and layout segmentation.
- **OCRmyPDF:** adds a text layer to scanned PDFs using OCR; useful for searchable output, not a substitute for translation layout design.
- **PaddleOCR / commercial document AI:** can improve layout/OCR for some scripts and forms; must be evaluated per language, especially Pashto/Dari/Arabic-script material, and governed for confidentiality.

## 10.4 Reconstruction options, honestly tiered

| Output | Method | Fidelity statement |
|---|---|---|
| Translated DOCX from PDF | Build a new DOCX from extracted blocks, headings, lists, tables where detected. | Clean editable deliverable; not a replica of the PDF layout. Often the best professional choice. |
| Text replacement in copied PDF | Remove/cover original text and draw target text in boxes. | Fragile: fonts, justification, hyphenation, and overflow are hard; use only for constrained forms/labels. |
| Rebuilt PDF from structured model | Lay out translated blocks with a PDF engine. | Controlled new document; similarity depends on template and fonts. |
| Original-layout PDF translation | Requires source design files or advanced PDF editing. | Do not promise from PDF alone. Ask for DOCX/IDML/source files. |

VeritasCAT should make the user choose the PDF output tier at project creation and should display extraction provenance in the editor. That honesty is a competitive advantage.

---

# 11. Excel, PowerPoint, HTML, XML, IDML, and localization formats

## 11.1 XLSX

XLSX is also an OOXML ZIP package. Translation usually concerns:

- `xl/sharedStrings.xml` shared strings (with rich-text runs inside a string item);
- inline strings in worksheets;
- worksheet names (optional);
- comments;
- text in drawings/charts/shapes;
- defined names or validation messages in specialist cases.

Do **not** translate formulas. A formula cell’s cached value, number format, and style must be preserved. Shared strings create a special hazard: one shared string can be referenced by many cells, so translating it changes every referencing cell. That may be desirable, but the segment model must record all cell references. Rich-text shared strings need run-level tags similar to DOCX.

Libraries: Open XML SDK, Apache POI, openpyxl, PhpSpreadsheet. For CAT, direct package handling or a filter that understands shared strings is safer than loading a workbook into a simplified grid and saving it back.

## 11.2 PPTX

PPTX text lives in slide XML (`a:t` text bodies), placeholders, shapes, tables, notes slides, masters/layouts (optional), charts, SmartArt, and embedded objects. Geometry matters: a translated string can overflow a fixed text box even when XML is perfect.

Rules:

- traverse slides in presentation order using relationships, not filename order alone;
- record slide ID, shape ID/name, placeholder type, paragraph, run spans;
- preserve shape position/size, text-frame autosize settings, theme/style inheritance;
- warn on overflow risk using target length and, where possible, rendered preview;
- treat speaker notes and masters/layouts as explicit project options.

Libraries: Open XML SDK, Apache POI XSLF, python-pptx for automation, Okapi OpenXML for CAT filtering. python-pptx is useful but does not cover every SmartArt/chart/master case as a lossless CAT filter.

## 11.3 HTML and XML

HTML/XML translation is rule-driven:

- decide translatable elements and attributes (`title`, `alt`, `aria-label`, meta description, placeholder) by allowlist;
- protect script/style/code, URLs, IDs/classes, template expressions (`{{ }}`, `${}`, `%s`), and entities;
- preserve attribute order where feasible, namespaces, CDATA, comments policy, and whitespace significance;
- represent inline elements (`<b>`, `<i>`, `<a>`, `<span>`) as paired tags;
- never use regex as the parser.

XML formats need dialect configuration: which elements are translatable, which are structural, which split segments, which attributes are translated, and which content is CDATA/code. Okapi’s abstractmarkup/XML filters and translate5/MateCat-style extraction-parameter DTOs all point to the same product requirement: **filter configuration is data**, versioned and testable.

## 11.4 IDML and desktop publishing

IDML is a ZIP package representing an InDesign document: design map, stories, spreads, styles, links, and resources. Translating IDML requires package/story traversal and style-reference preservation. The dominant risk after translation is layout: frame overflow, missing fonts, linked-image context, hyphenation, and paragraph/composer differences in InDesign.

Okapi has a dedicated IDML filter; translate-toolkit provides IDML↔PO conversion. Neither fact means a generic Office library can process IDML. VeritasCAT should treat IDML as an advanced format: ingest → translate → export IDML → require InDesign-side preflight for final layout approval.

## 11.5 Localization and text formats

| Format | Preserve | Translate | Protect / special handling |
|---|---|---|---|
| TXT | Encoding, line endings, paragraph breaks. | Plain paragraphs/lines per segmentation setting. | BOM/encoding detection; no formatting promise. |
| CSV | Delimiter, quoting, column mapping, row IDs. | Selected columns. | Formula injection on export to spreadsheet (`=`, `+`, `-`, `@` prefixes); embedded newlines. |
| Markdown | Headings, lists, tables, code fences, link structure. | Text spans, link text, image alt. | Code, URLs, reference definitions, inline HTML, front matter keys. |
| JSON | Key order where feasible, nesting, arrays, string escapes. | Selected string values by key rules. | Keys, placeholders, ICU/plural structures, HTML inside strings. |
| YAML | Anchors, comments where parser allows, scalar styles. | Selected scalar values. | Keys, tags, multi-line scalar style, placeholders. Use a round-trip parser such as ruamel.yaml where comments matter. |
| PO/Gettext | msgid/msgid_plural, context, references, flags, header. | msgstr entries. | Plural forms, #, fuzzy flags, accelerator markers, printf placeholders. |
| RESX | XML resource schema, names, comments, data types. | String values. | Non-string resources, binary data, placeholders. |
| XLIFF | File/unit/segment structure, state, notes, inline codes. | Source→target units. | Dialect extensions (SDL/Phrase/memoQ/Wordfast/Across), segmentation status, locked states. |
| TMX | Header, TU/TUV, properties, inline elements. | TM import/export, not document translation. | Language codes, creation/change metadata, multiple targets, legacy encodings. |
| TBX | Concept/lang/term hierarchy. | Terminology import/export/review. | Forbidden/preferred status, POS/gender/domain, definitions. |
| SRT/VTT | Cue timing, numbering, settings. | Cue text. | Timecodes, position tags, line-length/CPS warnings, speaker labels. |
| SVG | XML structure, text elements, transforms. | `<text>`/`<tspan>` content. | Coordinates, font availability, text length, linked assets. |


---

# 12. Internal document representation

## 12.1 What the internal model must preserve

A professional internal document representation (IDR) is not merely `{source: string, target: string}`. It must preserve enough information to edit, match, validate, and reconstruct.

Minimum entities:

```text
SourceFileVersion
  id, project_id, artifact_id, sha256, media_type, size, original_name
  filter_id + filter_version + extraction_options
  source_locale, target_locales[]
  ingestion_job_id, segmentation_profile_version

DocumentModel
  id, source_file_version_id
  skeleton_artifact_id
  format, part_inventory, warnings[]

DocumentNode
  id, document_id, parent_id, node_type
  locator (part, path, slide/shape, sheet/cell, json_pointer, cue_id...)
  order_index, translatable?, structural metadata

Segment
  id (stable), document_id, node_id, ordinal_in_node
  source_text (display form with tag tokens)
  source_plain_text (tags removed for matching/search)
  tag_map_id
  context_prev_id, context_next_id
  word_count, char_count
  state, lock_owner, current_revision_id

TagMap / InlineTag
  segment_id, tag_id, kind (open/close/standalone/placeholder)
  pair_id, native_ref, display_label, attributes
  can_reorder?, can_split?, protected_payload_ref

SegmentRevision
  segment_id, revision_no, target_text, tag_map_snapshot
  author_id, origin (human/TM/MT/import), status
  created_at, based_on_revision_no
```

## 12.2 Design principles

1. **Separate display text, plain text, and native structure.** Editors need display text with tags; TM matching needs normalised plain text plus tag signatures; export needs native references.
2. **Store locators as structured data.** A string such as `word/document.xml#tbl2/r3/c1/p4/run2-5` is better than “paragraph 812”, but a JSON locator with typed fields is better still.
3. **Version the interpretation.** Filter version, extraction options, segmentation profile, and normalisation version are part of provenance. Reprocessing with a new filter must create a new source-file version or a new document model, not mutate history silently.
4. **Keep the original immutable.** Every export derives from the original artifact plus a translation snapshot.
5. **Make uncertainty explicit.** OCR confidence, parser warnings, unsupported elements, and lossy conversions belong in the model, not in a log file nobody sees.

## 12.3 Worked inline-tag example

Source sentence in DOCX (visible text):

> Payment is due within **30 days** of the invoice date.

Simplified native structure:

```xml
<w:p>
  <w:r><w:t>Payment is due within </w:t></w:r>
  <w:r><w:rPr><w:b/></w:rPr><w:t>30 days</w:t></w:r>
  <w:r><w:t xml:space="preserve"> of the invoice date.</w:t></w:r>
</w:p>
```

Internal segment representation (proposed, not claimed as any vendor’s format):

```json
{
  "segmentId": "seg_01J...",
  "locator": {"part": "word/document.xml", "paragraphPath": "body/p[14]"},
  "source": "Payment is due within <g1>30 days</g1> of the invoice date.",
  "plain": "Payment is due within 30 days of the invoice date.",
  "tags": [
    {"id": "g1", "kind": "pair", "nativeRef": "run[2]/rPr", "label": "bold"}
  ]
}
```

Editor display: `Payment is due within ⟦1⟧30 days⟦/1⟧ of the invoice date.` where the tag markers are atomic chips, not typed characters.

Valid target: `La factura vence a los <g1>30 días</g1> de la fecha de emisión.`

Invalid target: `La factura vence a los 30 días de la fecha de emisión.` (missing `<g1>` pair → QA error; export either blocks or reconstructs without bold under an explicit policy).

Reconstruction: the exporter writes the text before `<g1>` into the first mapped run span, the text inside into a run carrying the preserved bold run properties, and the remainder into the following span. If the translator moves the bold span, the exporter must still produce well-formed runs and record a reconstruction note.

---

# 13. Skeletons, segments, and inline tags

## 13.1 Skeleton-and-segment model

The skeleton is the native document with translatable content replaced by placeholders or held in a sidecar map. Implementations vary:

- Okapi explicitly separates filters, events/resources, and skeleton writers.
- MateCat’s OSS boundary converts original → XLIFF and XLIFF → target through a Filters service; the XLIFF becomes the bilingual working artifact.
- Trados file-type plug-ins convert native content to SDLXLIFF for editing.
- OmegaT filters read native files into internal entries and write target files when generating translated documents.

The shared invariant is not the file format of the intermediate. It is the existence of a **recoverable mapping** from segment → native location.

## 13.2 Tag taxonomy

| Tag kind | Meaning | Examples | Editor rule |
|---|---|---|---|
| Paired formatting tag | Opens/closes a formatted span. | bold run, hyperlink, `<b>`, `<a>` | Must remain paired; can move as a span. |
| Standalone tag | A non-text object/break. | line break, tab, image, footnote reference | Atomic; cannot be typed or split. |
| Placeholder | Protected variable/content. | `{amount}`, `%s`, ICU argument, URL | Atomic; content not editable unless specialist mode. |
| Structure tag | Marks a boundary that affects reconstruction. | footnote anchor, bookmark start/end, comment range | Often locked or expert-only. |
| Sub-flow reference | Points to another translatable unit. | footnote text, text box, comment | Editor should navigate to the linked unit. |

## 13.3 Tag validation rules

Validation must check more than counts:

1. Every opening tag has its closing pair (unless the model explicitly allows orphaned tags from segmentation).
2. Tag IDs in target exist in source or are explicitly permitted additions.
3. Pair nesting does not cross illegally (`<g1><g2></g1></g2>` is invalid where nesting is required).
4. Standalone tags are present the required number of times.
5. Protected placeholders match by type and argument name/index.
6. Tags are not placed inside words where the native format would corrupt text (format-specific rules).
7. Whitespace around tags is preserved or normalised by documented rules.

OmegaT’s `TagValidation`/`TagRepair` and Okapi’s inline-code verification are concrete evidence that mature systems treat this as a core correctness domain, including repair suggestions rather than only error messages.

## 13.4 Segmentation boundaries and orphaned tags

If a paragraph is split into two segments inside a bold span, the first segment may contain an opening tag without its pair and the second a closing tag without its opener. A serious model must represent this explicitly:

- allow segment-local orphan tags with a link to the paragraph-level pair;
- show them as locked boundary tags in the editor;
- validate at paragraph/document level before export, not only at segment level.

Ignoring orphan tags is a common prototype bug that appears only after real documents arrive.

---

# 14. Translation-memory engineering

## 14.1 Physical TM model

A TM entry is not just two strings. Minimum useful fields:

```text
tm_entry
  id, tm_id, organisation_id
  source_locale, target_locale
  source_text, target_text
  source_plain_normalised
  source_hash (exact), context_hash
  tag_signature
  domain/subject, client, project provenance
  created_by/at, modified_by/at
  status (approved/unapproved), usage_count, last_used_at
  origin (human/import/MT-postedit/alignment)
  revision lineage
```

Project TMs, organisation TMs, and master/reference TMs should be separate resources with read/write permissions and penalties. A translator confirming a segment should write to the project/writeable TM according to workflow rules; silently writing every draft into the master TM destroys trust.

## 14.2 Exact and context matching

Exact matching should be layered:

| Match type | Definition | Implementation |
|---|---|---|
| Repetition | Same segment appears again in the same project/file set. | Project segment index; propagate with lock rules. |
| Exact match | Normalised source equals TM source for the language pair. | Hash lookup on normalised plain text + tag signature policy. |
| Context match (“101%” in some tools) | Exact source plus same previous/next or structural context. | Context hash from prev/next segment IDs or text hashes + document path. |
| Exact with different tags | Same words, different inline tags. | Return as high fuzzy or exact-with-tag-warning; do not silently call it perfect. |

Normalisation pipeline for matching (store the original separately):

```text
Unicode NFC (for comparison copy)
→ collapse whitespace runs
→ normalise non-breaking spaces
→ optionally unify punctuation/dashes for scoring only
→ remove or abstract tags into a tag signature
→ case handling by language and project setting
```

Aggressive normalisation risk: “Payment due 30 days” and “Payment due 30 Days” may be equivalent; “US” and “us” may not be. In legal/medical text, number and unit differences must lower the score even when words match.

## 14.3 Fuzzy matching algorithms

### Token Levenshtein similarity (baseline)

Used in inspectable code by OmegaT and translate-toolkit-style matchers.

```text
tokensA = tokenise(segmentA)
tokensB = tokenise(segmentB)
distance = Levenshtein(tokensA, tokensB)   // insert/delete/substitute token
similarity = 100 × (1 − distance / max(|tokensA|, |tokensB|))
```

Worked example:

- A: `Payment is due within 30 days`
- B: `Payment is due within 45 days`
- Tokens differ by one substitution (`30` → `45`) out of 6 → raw similarity ≈ 83%.
- A CAT product should penalise the number change more strongly for invoice/legal content. Final displayed score might be lower than 83 after number-aware adjustment. The adjustment rule must be documented and tested.

### Other signals

- Character n-gram overlap: robust for morphology and word-order changes.
- Word overlap/Jaccard: fast candidate signal, weak alone.
- SequenceMatcher/difflib-style ratio: useful for UI diffs, not sufficient as TM score.
- Weighted edit distance: substitutions involving numbers, tags, placeholders, named entities cost more.
- Embedding/semantic retrieval: useful for concordance inspiration, dangerous as a silent replacement for deterministic TM. Keep it labelled separately.

### Proposed production scoring (L4)

```text
candidates = retrieve by hash + trigram/token index (top N)
for each candidate:
  base = token_edit_similarity
  tag_score = compare tag signatures (missing protected tag => hard penalty)
  number_score = compare numbers/dates/units exactly
  case_punct_score = small adjustment
  metadata = apply TM penalty, status, domain, recency rules
  final = calibrated combination, clamped 0..100
return top matches with explanation fields
```

The explanation fields matter: translators trust a match more when the UI can show “number differs”, “tag differs”, or “context matches”.

## 14.4 TM search architecture

Start with Postgres if the data model is relational:

- exact/context: B-tree unique/index on `(tm_id, source_locale, target_locale, source_hash)`;
- concordance/substring: `pg_trgm` GIN index on normalised source/target;
- candidate retrieval: trigram similarity + token overlap prefilter;
- rerank in application code for the top 50–200 candidates;
- cache hot TM lookups by `(tm set, locale pair, source_hash)`.

Move to Lucene/OpenSearch/Elasticsearch when at least one is measurably true:

- TM size and query volume make Postgres p95 latency unacceptable despite indexing;
- concordance requires advanced analysers across many languages;
- TM retrieval must scale independently;
- ranking needs mature text-search features that would be reimplemented poorly in SQL.

Okapi Pensieve demonstrates the Lucene design: index TM units, search with `IndexSearcher`, then adjust score/type for codes/whitespace/casing. That two-stage idea — retrieval engine plus CAT-aware adjustment — matters more than the brand of search engine.

## 14.5 Concordance and duplicate governance

Concordance search (“find this phrase anywhere”) is a translator research tool and should search source and target with locale-aware tokenisation. Duplicate handling must define:

- same source + same target + same context: true duplicate;
- same source + different target: conflict requiring governance, not silent overwrite;
- same source + same target + different tags: near-duplicate with tag warning;
- imported TMX duplicates: import report with counts and chosen policy (`keep first`, `keep newest`, `keep approved`, `quarantine conflicts`).

---

# 15. Segmentation algorithms and SRX

## 15.1 What segmentation controls

Segmentation determines TM leverage, translator cognitive load, QA granularity, and reconstruction risk. Over-segmentation creates fragments and orphan tags. Under-segmentation creates huge segments that are hard to reuse and review.

Segment boundaries commonly come from:

- paragraph/story-unit boundaries (hard boundaries);
- sentence rules inside a paragraph (SRX/ICU);
- list items, headings, table cells, captions, subtitle cues;
- format-specific rules (e.g., Excel cell, PPTX paragraph, HTML block element).

## 15.2 SRX in practice

SRX (Segmentation Rules eXchange) expresses break/non-break rules with regular expressions applied by language. OmegaT bundles a large SRX 2.0 default rule set; Okapi provides `SRXDocument` and `SRXSegmenter` with compiled rules and language maps. Mature use requires:

- language-rule selection by BCP 47 tag with fallback (`ps-AF` → `ps` → default);
- abbreviation exceptions (`Dr.`, `Mr.`, `e.g.`, `i.e.`, `U.S.A.`);
- decimal/date protection (`3.14`, `25.10.2026`, `1,000.50` by locale);
- URL/email protection;
- ellipsis and quotation rules;
- CJK sentence-final punctuation without spaces;
- Arabic-script punctuation (`۔`, `؟`, `؛`) and RTL context;
- Pashto/Dari-specific abbreviations and honorifics tested with real text, not assumed from Arabic or Persian rules.

## 15.3 Segmentation errors and consequences

| Error | Example | Consequence |
|---|---|---|
| Split after abbreviation | `Dr. Smith arrived.` → `Dr.` + `Smith arrived.` | Bad TM units; awkward translation; possible tag orphaning. |
| Split inside decimal | `3.14` → `3.` + `14` | Number QA failures; corrupted meaning. |
| No split in CJK | Long Japanese sentence remains one segment. | Poor reuse; translator overload. |
| Split across hyperlink | Link text divided between segments. | Reconstruction and link-display risk. |
| Rule change after project creation | Same file reimported with different segments. | Existing translations no longer align; must create new version and run alignment/leverage report. |

Segmentation profiles must be versioned and stored on the project/source-file version. A “re-segment” operation is a migration with a diff report, not an invisible improvement.

---

# 16. XLIFF, TMX, TBX, SRX, Unicode, and BCP 47

## 16.1 Roles of the standards

| Standard | Role | CAT engineering notes |
|---|---|---|
| XLIFF 1.2 / 2.x | Bilingual document interchange and editor exchange. | 1.2 dialects dominate real workflows (SDLXLIFF, MXLIFF, MQXLIFF, TXLF, Across). 2.x has a cleaner core/modules model but dialect reality remains. Validate core + preserve unknown extensions. |
| TMX | Translation-memory exchange. | Handle header metadata, `<tu>/<tuv>`, properties, inline elements, segmentation status, and legacy files that claim TMX but bend it. |
| TBX (ISO 30042) | Concept-oriented terminology exchange. | Preserve concept/lang/term hierarchy and administrative metadata. A CSV glossary is not TBX-equivalent. |
| SRX | Segmentation rules exchange. | Version rules; test per language; cascading/fallback behaviour matters. |
| Unicode | Character model, normalisation, bidirectional algorithm, segmentation annexes (UAX #29). | Store text as Unicode; define NFC/NFD policy; test combining marks, ZWJ/ZWNJ, RTL embedding, and grapheme vs code-unit behaviour. |
| BCP 47 | Language tags. | Use `ps`, `ps-AF`, `fa-AF`/`prs` distinctions deliberately; do not collapse Dari/Pashto locale decisions into display names. |
| ITS (W3C) | Internationalisation metadata. | Useful for translate rules, locale filter, terminology, provenance concepts in XML workflows. |

## 16.2 Interoperability rules for VeritasCAT

1. Import XLIFF by dialect detection, not only extension.
2. Preserve unknown vendor extensions on round trip where the format allows; report when they are dropped.
3. Export both a native deliverable and, where useful, an XLIFF/TMX package for audit.
4. Treat TMX import as data governance: encoding detection, language mapping, duplicate/conflict report, provenance.
5. Treat TBX import as terminology governance: concept merging must be reviewed; forbidden terms must remain forbidden.

---

# 17. Translation editor engineering

## 17.1 Editor model

The editor should be built around a **segment document model**, not around HTML contenteditable output.

Each segment cell needs:

- source view with tag chips and protected spans;
- target editor where text is editable but tags are atomic objects;
- status (untranslated, draft, translated, confirmed, reviewed, locked, QA-error);
- TM matches with score, origin, and diff highlighting;
- term recognition highlights and glossary insertion;
- MT suggestion with provider provenance;
- comments/issues and revision history;
- keyboard commands: confirm + next, insert tag, copy source, accept match/term, navigate QA, lock/unlock.

## 17.2 Implementation choices

| Approach | Verdict for VeritasCAT |
|---|---|
| Plain textarea per segment | Acceptable only for prototype plain-text formats; fails tags/RTL/protected content quickly. |
| Contenteditable with custom tag chips | Viable if the team controls serialisation completely and tests browser edge cases relentlessly. |
| Slate/ProseMirror/Lexical with CAT schema | Viable and recommended where rich inline behaviour is needed; schema must make tags atomic and formatting constrained. |
| Draft.js | Present in MateCat’s manifest, but legacy status makes it a poor default for a new build unless already invested. |
| Monaco/CodeMirror | Excellent for code/resource formats; wrong default for document CAT segments. |
| Full WYSIWYG document editor | Defer. It multiplies fidelity promises and editing complexity. Start with segment grid + preview. |

## 17.3 Large-project performance

For tens/hundreds of thousands of segments:

- virtualise rows (TanStack Virtual class); render only visible segments plus overscan;
- paginate or window server queries by job/file/filter, never fetch a whole project to the browser;
- use cursor pagination and stable sort keys;
- debounce autosave; save by segment revision with idempotency keys;
- keep TM/term suggestions in per-segment caches keyed by source hash;
- use background prefetch for next segments;
- compress tag-heavy payloads; avoid sending full document history with every segment;
- measure with a 100k-segment fixture, slow network simulation, and low-end laptop profile.

Accessibility and language support are not polish: focus order, screen-reader labels for tags, visible focus, keyboard-only completion, RTL direction per segment, font fallback for Arabic script/CJK, and text-expansion tolerant layouts are acceptance criteria.

---

# 18. Preview and rendering fidelity

## 18.1 Fidelity tiers

| Tier | Name | What is shown | Honest promise |
|---|---|---|---|
| 0 | Segment context | Source/target segments with structural breadcrumbs. | Linguistic accuracy aid; no layout promise. |
| 1 | Structural preview | HTML generated from document model: headings, paragraphs, tables, lists, images placeholders. | Shows order and structure; not pagination. |
| 2 | Approximate rendered preview | LibreOffice/PDF renderer output from original or export candidate. | Looks close for many files; fonts/pagination may differ. |
| 3 | High-fidelity rendered preview | Vendor-grade rendering engine or commercial SDK with controlled fonts. | Closer visual QA; still test against the native application. |
| 4 | Native-application fidelity | Open in Word/InDesign/PowerPoint or use the vendor engine. | Only tier where “same pagination” can be discussed seriously. |

## 18.2 Preview generation choices

- **Original-file preview:** render the source artifact to PDF/images. Good for context; does not show target layout until export candidate exists.
- **Live target preview:** regenerate from current translations. Expensive; run on demand or debounce for the current file, not on every keystroke.
- **Structural HTML preview:** fast and safe; synchronise scroll/selection with segment IDs.
- **Side-by-side page image + segment highlight:** best translator context for PDF/DOCX where geometry exists; requires page/block coordinates.

Fonts are a hidden dependency. A preview worker without the document’s fonts will produce misleading line breaks. Record font availability in preview metadata and label the tier accordingly.

---

# 19. QA and terminology engines

## 19.1 QA rule architecture

QA checks should be pure, testable functions over segment/document context:

```ts
interface QaRule {
  id: string;
  severity: 'error' | 'warning' | 'info';
  scope: 'segment' | 'document' | 'project' | 'export';
  run(ctx: QaContext): QaFinding[];
}
```

| Check family | Implementation sketch | False-positive control |
|---|---|---|
| Empty/missing target | Status + trimmed target length; distinguish intentionally empty (e.g., blank source). | Allowlist for symbols/numbers-only segments. |
| Untranslated source copy | Normalised source/target equality + language detection heuristic. | Proper nouns, codes, brand names. |
| Numbers/dates/currency | Extract number tokens with locale parsing; compare multisets and formats. | Allow number reformatting by locale; flag value changes harder than format changes. |
| Punctuation/whitespace | Compare terminal punctuation, repeated spaces, leading/trailing spaces. | Language-specific punctuation rules (French spacing, Arabic punctuation). |
| Repeated words | Token sequence scan in target. | Legitimate repetitions in legal/poetic text; warning not error. |
| Terminology required/forbidden | Termbase matcher over source/target. | Morphology, case, multiword terms, approved variants. |
| Inconsistent translation | Same source hash with multiple confirmed targets in scope. | Context-sensitive exceptions; report grouped. |
| Inline tags/placeholders | Tag signature comparison and nesting validation. | Orphan-tag handling at paragraph scope. |
| URLs/emails/variables | Protected-token extraction comparison. | Allow localised URLs only by project rule. |
| Length expansion | Target/source character or estimated width ratio by format. | PPTX/textbox stricter; DOCX paragraph looser. |
| Export/package validity | ZIP/XML/rels/content-types checks after reconstruction. | Must be error, not warning, for corrupt packages. |

QA should run in three places: inline in the editor (fast rules), on confirm (segment + terminology + tags), and as a batch/export gate (document/project/export rules). Findings need stable rule IDs so suppressions can be audited.

## 19.2 Terminology engine

Terminology is concept-oriented even when the UI looks like a word list.

Data model essentials:

```text
termbase → concept → language section → term
term attributes: preferred/admitted/forbidden, POS, gender, domain,
definition, context example, approval status, provenance
```

Recognition pipeline:

```text
source segment plain text
→ tokenise/normalise by language
→ candidate matching (Aho-Corasick/trie over term lemmas + surface forms)
→ multiword longest-match preference
→ morphology/case adjustment by language capability
→ return spans + concept IDs + preferred target terms
```

Deterministic terminology enforcement must remain available for legal, medical, aviation, and government content. Semantic/AI term suggestion can propose candidates, but it must not silently override forbidden-term errors.

Pashto/Dari/Arabic-script terminology needs explicit testing for: ZWNJ, Arabic vs Persian character variants (ک/ك, ی/ي), diacritics, clitics, and tokenisation. A Latin-space tokeniser is not a terminology engine for these languages.

---

# 20. Collaborative workflow architecture

## 20.1 Roles and states

Minimum enterprise workflow:

```text
Project created → Files ingested → Analysis/pretranslation
→ Assigned (translator) → In translation → Translated/confirmed
→ Review → QA → Approved → Exported → Delivered/closed
```

Segment-level state must be separate from file/project state. A file can be “in review” while containing locked, confirmed, and disputed segments.

## 20.2 Concurrency strategy (proposed)

Use **segment ownership/lease + optimistic revision check**:

1. Opening a segment for edit acquires or renews a soft lease (user, segment, expiry, heartbeat).
2. Saving sends `based_on_revision_no` and an idempotency key.
3. If the current revision differs, the server rejects with a conflict payload; the UI shows a three-way view (base, mine, theirs) rather than overwriting.
4. Reviewers work on revisions and decisions; they do not silently edit translator text without an audit event — or, if they do edit, the system creates a new revision with reviewer authorship.
5. Locks are advisory for presence, but revision checks are mandatory for correctness. Presence can fail; data integrity must not.

This is preferable to whole-file pessimistic locking (blocks collaboration) and to last-writer-wins (destroys work). CRDTs are usually unnecessary for segment-based CAT because the segment is a natural concurrency boundary; comments and issues can use simpler append models.

## 20.3 Audit and permissions

Every consequential action writes an audit event: upload, download, segment edit, confirm, review decision, QA suppression, TM write, term approval, export, permission change, API-token use. Tenant isolation must be enforced in the database and API, not only by hiding buttons.


---

# 21. Database, object storage, search, and artifact lifecycle

## 21.1 What belongs where

| Data | System of record | Why |
|---|---|---|
| Organisations, users, roles, projects, assignments | Relational DB (Postgres recommended) | Constraints, transactions, audit, reporting. |
| Segments, revisions, tags, QA findings, comments | Relational DB | Concurrent editing, filtering, state machines, joins to workflow. |
| TM entries and termbase concepts | Relational DB first; search index derived | Governance and transactions matter; indexes can be rebuilt. |
| Original files, skeletons, previews, exports | Object storage (S3-compatible) | Large immutable artifacts, versioning, lifecycle policies. |
| Search indexes (concordance/TM candidates) | Postgres FTS/trigram first; OpenSearch/Lucene when justified | Derived data; must be rebuildable from DB/artifacts. |
| Cache, presence, rate limits, job coordination | Redis where already operationally justified | Ephemeral data only; never the only copy of translations. |
| Audit logs | Relational DB + append-only export to object storage | Tamper evidence and retention. |

## 21.2 Artifact lifecycle

```mermaid
stateDiagram-v2
  [*] --> UploadedQuarantine
  UploadedQuarantine --> Rejected: validation/scan failure
  UploadedQuarantine --> SourceStored: hash + scan pass
  SourceStored --> Parsing: ingestion job claimed
  Parsing --> FailedRetryable: worker crash/timeout
  Parsing --> FailedFinal: unsupported/corrupt after policy
  Parsing --> SkeletonReady: document model committed
  SkeletonReady --> PreviewReady: preview generated
  PreviewReady --> Ready: segments visible
  Ready --> Exporting: export job
  Exporting --> ExportReady: package validated
  ExportReady --> Archived: retention policy
  FailedRetryable --> Parsing: retry with backoff
```

Artifact registry invariants:

- every DB reference to an object includes bucket, key, SHA-256, size, media type, and artifact kind;
- an ingestion job can reach READY only if source, skeleton, segment set, and job version agree;
- orphan sweeps compare registry ↔ storage both ways;
- exports are immutable once published; regenerating creates a new artifact;
- deletion is a lifecycle state with legal hold checks, not an immediate hard delete for enterprise records.

Large uploads should use multipart/resumable upload where the platform supports it, with server-side checksum verification. Deduplication by hash is safe only within tenant/security boundaries; cross-tenant hash disclosure can leak information.

## 21.3 Search and indexing decision

Postgres is sufficient for the first serious VeritasCAT scale if designed deliberately:

- exact TM: hash indexes;
- concordance: `pg_trgm` and/or FTS with language configurations;
- segment filters: B-tree/partial indexes on `(job_id, status)`, `(document_id, ordinal)`, `(source_hash)`;
- QA queues: partial indexes on open findings.

Introduce OpenSearch/Elasticsearch or Lucene when concordance/TM workloads prove the need. A search index must be treated as a **rebuildable projection**. If the index and DB disagree, the DB wins.

---

# 22. Import/export and round-trip testing

## 22.1 Export procedure

```text
1. Freeze export snapshot (project/file revision watermark).
2. Load original package from immutable storage; verify hash.
3. Load segment targets + tag maps at snapshot.
4. Validate tags at segment and paragraph/document scope.
5. Apply replacements by locator.
6. Run format-specific post-processing (language metadata, field policy).
7. Write deliverable to staging key.
8. Validate package: ZIP, XML, relationships, content types, text inventory.
9. Optionally render preview and run visual/structural diff checks.
10. Publish artifact + export report; audit the download.
```

## 22.2 Round-trip tests that actually detect corruption

Binary equality is the wrong test for a translated file: text is supposed to change. Use layered assertions:

| Layer | Test |
|---|---|
| Package | ZIP opens; entry count/names match expectation; no path traversal; compression sane. |
| XML | Every XML part is well-formed; namespaces intact; no XXE/DTD surprises. |
| Relationships | Every internal relationship target exists; no orphan required parts; external links remain external. |
| Unchanged parts | Parts that should not change are byte-identical (media, styles where policy says untouched, settings where untouched). |
| Changed parts | Only whitelisted parts changed (e.g., `document.xml`, headers, footnotes). |
| Text inventory | Extract text from original and export with an independent extractor; assert expected segment mapping and no missing/extra text beyond whitelist. |
| Formatting semantics | Bold/hyperlink/table/header/footnote assertions on representative paragraphs. |
| Application open test | Open in LibreOffice headless and, for gold corpus files, Microsoft Word/InDesign/PowerPoint where available. |
| Render comparison | Rasterise original vs export; compare page count and image diff with tolerance; treat differences as review signals, not automatic failure for translated length changes. |
| Security regression | Export contains no macros/scripts introduced by translation; no external entity or relationship injection. |

A gold corpus should include expected extracted segments, expected tag maps, expected export text inventory, and a list of known unsupported features per file. “Looks fine” is not an acceptance test.

---

# 23. Machine translation and AI integration

## 23.1 Correct position of MT/AI in the architecture

```text
Segment (source + tags + context)
  → TM lookup (exact/context/fuzzy)
  → Terminology constraints
  → MT/LLM provider gateway (only if no sufficient TM or user requests)
       - replace tags/placeholders with protected tokens
       - send plain text + constraints, not native XML
       - validate returned tokens/tags
       - restore tags; if validation fails, reject or repair under policy
  → Suggestion stored with provider, model, timestamp, cost, origin
  → Human translator edits/confirms
  → QA + TM write rules
```

## 23.2 Provider gateway requirements

- Provider abstraction: DeepL/Google/Azure/Amazon/Language Weaver/local Argos/custom LLM behind one internal interface.
- Tag protection: never send raw DOCX XML or HTML to an LLM and hope. Send a tokenised segment contract and validate the response.
- Terminology injection: provider glossaries where supported; otherwise pre/post validation. A prompt instruction is not terminology enforcement.
- Privacy routing: project-level provider policy (cloud allowed, on-prem only, no MT), data-retention terms, region, and redaction for secrets detected in text.
- Reliability: timeouts, retries with backoff, circuit breakers, rate-limit queues, cost caps, and per-provider health.
- Quality estimation: label as an estimate; calibrate per language pair/domain; never auto-confirm solely from an opaque score for high-stakes content.
- Prompt injection: uploaded documents are untrusted data. Instructions inside documents must not alter system behaviour, tool use, or export rules.

## 23.3 MTPE and adaptive workflows

Machine-translation post-editing should measure edit distance/time at segment level, feed confirmed corrections into TM only under governance, and distinguish:

- raw MT suggestion;
- human post-edited segment;
- reviewed/approved segment;
- TM entry eligible for future exact reuse.

Adaptive/LLM personalisation must not train silently on confidential client text. Any learning loop needs explicit tenant consent, retention rules, and deletion semantics.

---

# 24. Security, reliability, performance, and operations

## 24.1 Document-processing threat model

Uploaded documents are hostile until proven otherwise.

| Threat | Controls |
|---|---|
| ZIP bomb / decompression exhaustion | Entry count, expanded-size, ratio limits; streaming; worker memory/time caps; nested-archive policy. |
| Path traversal (`../`, absolute paths, symlinks) | Normalise and reject; extract to sandbox dirs; never trust entry names as filesystem paths. |
| XXE / malicious XML | Disable DTDs/external entities; use hardened parser settings; limit entity expansion. |
| Malicious HTML | Parse + sanitise preview HTML; CSP; no script execution in previews. |
| Macros/OLE/embe-dded objects | Do not execute; inventory and warn; AV/malware scan; policy for macro-enabled formats. |
| Formula injection | Escape leading `=`, `+`, `-`, `@` in CSV/Excel exports where appropriate. |
| Resource exhaustion (PDF/OCR) | Page/time/DPI limits; queue isolation; per-tenant quotas. |
| Unsafe converters | Run LibreOffice/OCR in sandboxed workers with no network and minimal credentials. |
| Tenant leakage | Server-side authorisation, signed URLs with short expiry, tenant-scoped keys, audit downloads. |
| TM confidentiality | TM-level permissions, export controls, API scopes, redaction in logs. |
| AI prompt/data leakage | Provider policy, no-training terms where required, secret scanning, tag-token contracts. |

## 24.2 Reliability patterns

- Jobs are state machines in the DB; queues deliver work, they do not define truth.
- Every job has: idempotency key, input artifact hash, stage, attempt, heartbeat, error code, user-visible message, and internal diagnostic reference.
- Retries: exponential backoff for transient failures; no retry for deterministic parse errors without a changed input/filter.
- Dead-letter queue with operator replay after fix; replay must reuse the original input hash and record the new filter version.
- Structured logs with `organisation_id`, `project_id`, `source_file_version_id`, `job_id`, `segment_id` where relevant; never log full confidential segment text by default.
- Metrics: ingestion duration by format/stage, parse failure taxonomy, TM lookup p50/p95, editor save latency, export validation failures, preview failure causes.
- Backups: DB point-in-time recovery + object versioning; test restores. A backup that has never been restored is a hope, not a control.
- Migrations: expand/migrate/contract pattern for segment/TM schema changes; never couple a deploy to an irreversible data rewrite without a rollback path.

## 24.3 Performance bottlenecks and mitigations

| Bottleneck | Mitigation |
|---|---|
| OOXML parsing of huge files | Streaming parsers, paragraph buffering, worker memory caps, part selection, progress reporting. |
| ZIP export | Stream package writing; avoid loading all parts into memory; reuse untouched part bytes. |
| Fuzzy TM over large memories | Candidate retrieval first; rerank top-N; cache; index maintenance; measure recall@N. |
| Editor rendering | Virtualisation, cursor pagination, DTO shaping, suggestion caching, debounced saves. |
| PDF/OCR | Page-parallel workers with quotas; cache page renders/OCR by hash; DPI policy. |
| Preview rendering | Async generation, artifact caching by translation snapshot hash, font inventory. |
| Concurrent saves | Revision checks, short transactions, indexes on segment/job/status; avoid whole-project locks. |

No benchmark numbers are claimed in this report for products whose methodology is not public. VeritasCAT must set its own targets — for example, editor interaction budgets and TM p95 latency budgets — and measure them on its own corpus. Targets are design goals, not discovered facts.

---

# 25. Open-source reuse and licensing

## 25.1 Reuse decision table

| Candidate | Reuse as | Risk | Recommendation |
|---|---|---|---|
| Okapi filters/libraries | Java sidecar or embedded library | Operational Java cost; per-filter quality variance | Highest-value reuse candidate. Pilot DOCX/XLIFF/TMX/SRX/IDML against the gold corpus. Apache-2.0. |
| OmegaT | Behavioural reference; test oracle | GPLv3+ copying risk | Learn aggressively; do not copy code into proprietary core without legal decision. |
| translate-toolkit | Conversion/check reference; possible GPL tool service | GPL-3.0-or-later; PO-centred model | Use for format semantics and cross-checks; isolate legally/operationally if used. |
| MateCat OSS | Product architecture reference | LGPL boundary analysis; PHP stack mismatch | Study conversion boundary, jobs, editor features. Do not adopt the whole stack by default. |
| LibreOffice | Preview/conversion worker | Fidelity and process weight | Use for Tier-2 preview and explicit conversions; never silent authoritative DOCX rewrite. |
| PDFBox/PyMuPDF/Poppler/Tesseract | PDF/OCR components | Licence/version and quality variance | Pilot per language/script; record extraction provenance. |
| Argos Translate | Offline MT provider | Quality by pair; model licences | Optional provider behind gateway; evaluate per TMU language pair. |
| LanguageTool | Grammar/style checking adjunct | Language coverage/rules variance | Useful QA adjunct, not a CAT QA replacement. |
| ICU4J / Unicode libraries | Segmentation, collation, normalisation | Version differences change behaviour | Pin versions; store segmentation/normalisation version with projects. |

## 25.2 Build vs reuse rule

Build the parts that define VeritasCAT’s trust: document model, segment/tag integrity, TM governance, QA rules, workflow, audit, and export validation. Reuse commodity parsers/renderers where tests prove them. Never outsource the definition of correctness to a library’s default behaviour.

---

# 26. Comparative technology matrix

Legend: **Verified** = L1/L2 evidence supports the cell. **Documented** = vendor documents behaviour, implementation unknown. **Unknown** = not publicly established. This matrix intentionally contains unknowns.

| Dimension | Trados Studio | memoQ | Phrase TMS/Strings | Smartcat | Wordfast | Across | OmegaT | Okapi | MateCat OSS | translate-toolkit | translate5 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Application model | Desktop + ecosystem/cloud | Desktop + server/TMS | Browser cloud | Browser cloud | Desktop/server/cloud family | Enterprise server | Desktop | Framework/apps | Browser web app | Library/CLI | Browser TMS |
| Public source | SDK/samples only | Closed | Closed | Closed | Closed | Closed | GPLv3+ source | Apache-2.0 source | LGPL repo | GPL source | Current full source not public in inspected repo |
| Languages/frameworks verified | C#/.NET plug-ins; SDLXLIFF model | WCF/SOAP + REST API layer | Unknown internally; public APIs | Unknown internally; public APIs | Unknown internally | OData APIs; internals unknown | Java/Gradle/Swing | Java/Maven | PHP/React/Node | Python | Not source-verified currently |
| Document processing | Documented broad file types; filter framework → SDLXLIFF | Documented product capability; internals unknown | Documented formats; MXLIFF workflow | Documented broad formats; internals unknown | Documented formats | Documented check-in/DST concepts; internals unknown | Source-inspected filters2/3/4 | Source-inspected filters | External Filters service boundary | Source-inspected storage/convert | Changelog/docs only here |
| Internal representation | SDLXLIFF bilingual model documented | Unknown | MXLIFF documented | Unknown | TXLF/XLIFF documented | Across XLIFF extensions documented | Internal entries + TMX project model | Events/TextUnit/skeleton verified | XLIFF working artifact at boundary | TranslationUnit/placeables verified | Unknown from current repo |
| TM | SDLTM documented; scoring unknown | API/TMX documented; scoring unknown | TM APIs/TMX documented; scoring unknown | TM API/TMX documented; scoring unknown | TMX/TXLF documented; scoring unknown | crossTank API; scoring unknown | Source-inspected matching | Pensieve Lucene TM | MyMemory/TMS integrations in product context; OSS boundaries visible | Matcher library | Product feature; internals not verified here |
| Segmentation | Documented configurable behaviour; rules internals unknown | Documented; internals unknown | Documented; internals unknown | Documented; internals unknown | Documented; internals unknown | XLIFF import/export segmentation docs | SRX source + bundled rules | SRXDocument/Segmente-r verified | Segmentation rule at conversion boundary | Unicode segmentation dependency; POSegment tools | Changelog/editor docs only |
| Inline tags | File-type/SDLXLIFF model documented | Documented editor behaviour; internals unknown | MXLIFF tag metadata documented | Documented editor behaviour; internals unknown | Documented XLIFF handling | bpt/ph/x extensions documented | TagValidation/Repair source | Code model + verification | Tag entities/subfiltering | Placeables verified | Not source-verified |
| Terminology | MultiTerm ecosystem documented | Termbase APIs documented | Termbase APIs documented | Glossary/TM help documented | Glossary formats documented | crossTerm OData API | Glossary/dictionary support in source | lib-terminology verified | Glossary components/APIs | Terminology matcher/checks | TermTagger changelog signals |
| QA | Verification APIs/features documented | Documented QA; internals unknown | Documented QA; internals unknown | Documented QA; internals unknown | Documented QA; internals unknown | QA/review use cases in SDK docs | Tag validation + LanguageTool ecosystem | lib-verification verified | QA/LQA modules, Lexiqa highlight | Checks framework verified | Manual QA/editor changelog signals |
| Interoperability | XLIFF/SDLXLIFF/TMX/TBX documented | TMX + APIs documented | MXLIFF/TMX/XLIFF documented | TMX/XLIFF documented | TMX/TXLF/SDLXLIFF documented | Across XLIFF + OData | TMX/XLIFF/filters | XLIFF/TMX/TBX/SRX strong | XLIFF/TMX workflows | PO/XLIFF/TMX/TBX strong | SDLXLIFF signals in changelog |
| Preview | Documented editor/preview behaviour varies | Documented; pipeline unknown | Documented; pipeline unknown | Documented; pipeline unknown | Documented; pipeline unknown | Display-text concepts documented | Desktop editor, not Word renderer | No full CAT preview product | Web editor + preview behaviours in code | None | Product UI; not source-verified |
| APIs/extensibility | Strong SDK: file types, TM, project automation, verification | WS API + Resources API | Public APIs emphasised | Public APIs | Product APIs vary | crossConnect/crossTank/crossTerm | Plug-in system in source | Framework APIs | REST APIs + plugins folders | Python API/CLI | Open API positioning; source limited |
| Collaboration | Server/cloud workflows by edition | Server projects documented | Cloud workflow | Cloud workflow | Server/anywhere by product | Enterprise workflow | Team projects via Git/SVN model | Not a TMS | Multiuser web app; sockets/workers | None | Task workflow product |
| Architecture evidence | Official SDK/docs | Official API docs | Official docs | Official API/help | Official product/help | Official SDK help | Direct source | Direct source | Direct source | Direct source | README/changelog |
| Biggest unknown | Core TM/filter internals | TM/editor internals | Cloud internals | Conversion/TM internals | TM internals | Core internals | Hosted collaboration N/A | Product UX must be built | Hosted Filters internals | No workflow/editor | Current source architecture |

---

# 27. Recommended VeritasCAT architecture

## 27.1 Option A — Minimum viable professional CAT engine

**Team shape:** small team; limited format promise; correctness over breadth.

| Layer | Choice |
|---|---|
| Frontend | React + TypeScript; virtualised segment grid; constrained segment editor with atomic tags; structural preview. |
| Backend | Modular monolith API (TypeScript or Python); Postgres; object storage; DB-backed job table + worker process. |
| Document service | Same repo, separate worker: Python OOXML/XML/HTML/TXT/Markdown/JSON filters; direct DOCX package preservation. |
| TM | Postgres exact/context + trigram candidates + token-Levenshtein rerank. |
| Terminology | Postgres termbases; Aho-Corasick/trie recognition for Latin/Arabic-script surface forms; manual morphology exceptions. |
| QA | Rule engine with tag, number, terminology, empty/copy, punctuation, and export gates. |
| Formats v1 | DOCX, XLSX, PPTX (bounded), HTML/XML, TXT, Markdown, JSON, PO/XLIFF/TMX/TBX interchange; PDF extraction-only tier. |
| Preview | Structural HTML + source-artifact download; optional LibreOffice rendered preview. |
| Auth | Supabase Auth or OIDC; server-side RBAC; tenant-scoped storage keys. |
| Deployment | One platform deploy + one worker deploy + managed Postgres/object storage. |

**Defer:** IDML perfection, full WYSIWYG, semantic TM, adaptive MT, realtime multi-cursor editing, OpenSearch.

**Never shortcut:** original immutability, tag validation, export package validation, job idempotency, audit.

## 27.2 Option B — Enterprise-grade CAT platform (recommended target for TMU)

| Layer | Choice |
|---|---|
| Frontend | React + TypeScript; role-based workspaces; virtualised editor; preview pane; offline-tolerant save queue for unstable connections. |
| Backend | Modular monolith with modules: Identity/Tenancy, Projects, Ingestion, Documents, Segments, TM, Terminology, QA, Workflow, Export, MT Gateway, Audit. |
| Document processing | Dedicated worker fleet: Python filters + Okapi Java sidecar where piloted; LibreOffice preview worker; OCR worker. Sandboxed, no direct DB write except through job result contracts. |
| Data | Postgres (system of record), S3-compatible object storage, Redis only for cache/presence/rate limits if needed, DB job/outbox pattern first. |
| Search | Postgres FTS/trigram initially; OpenSearch projection for concordance/TM when measured. |
| Collaboration | Segment leases + revision checks; comments/issues; review decisions; notifications; full audit. |
| MT/AI | Provider gateway with tag-safe contracts, terminology enforcement, cost/privacy routing (cloud/on-prem/no-MT per project). |
| Operations | Structured logs, metrics, traces, dead-letter console, artifact orphan sweeper, backup/restore drills, SBOM and dependency scanning. |

**Why modular monolith first:** TMU needs transactional correctness and audit more than independent deployability. Extract services only when load, security, or runtime evidence demands.

## 27.3 Option C — Advanced document-fidelity platform

Use Option B plus:

- .NET Open XML SDK or Java/Okapi deep OOXML service chosen by corpus bake-off;
- font-managed preview rendering farm with LibreOffice and, where licensed/justified, commercial rendering/Office automation;
- PDF layout-analysis/OCR pipeline with page geometry, table detection, and human correction UI;
- IDML specialist workflow with InDesign preflight integration;
- visual regression corpus, application-open tests (Word/PowerPoint/InDesign where available);
- per-format fidelity certificates in the export report: parts changed, unsupported elements, warnings, render comparison.

**Cost/risk warning:** Option C is a research programme as much as a product. It should be funded only after Option B proves DOCX/XLSX/PPTX round-trip reliability on TMU’s real corpus.

## 27.4 Assessment of React + TypeScript + Supabase + hosted builder

| Existing element | Keep? | Assessment |
|---|---|---|
| React + TypeScript UI | **Keep** | Appropriate for editor/product UI. Invest in segment/tag model and virtualisation rather than replacing frameworks. |
| Hosted application builder | **Keep for product shell, not for CAT core invariants** | Useful for CRUD/admin velocity. Document processing, TM scoring, QA, and export must live in testable backend code with migrations and CI. Avoid builder-only logic that cannot be unit-tested or exported. |
| Supabase Postgres | **Keep initially** | Strong fit: relational CAT data, RLS tenancy, SQL TM indexes. Use migrations, constraints, and service-role discipline. |
| Supabase Auth | **Keep initially** | OIDC/JWT patterns are adequate; add organisation/project RBAC in domain tables. |
| Supabase Storage | **Keep initially if limits fit** | Use immutable keys, checksums, signed URLs, lifecycle states. Confirm large-file/multipart and bandwidth economics. |
| Supabase Realtime | **Optional** | Good for presence/notifications. Do not use it as the segment conflict protocol; revision checks remain authoritative. |
| Supabase Edge Functions for conversion | **Do not use for heavy document processing** | Wrong runtime for Java/Okapi, LibreOffice, OCR, large ZIP/PDF, long jobs. Use a dedicated worker with queue semantics. |
| Client-side document parsing | **Reject for authoritative ingestion** | Browser parsing can power a quick preview/demo, but cannot be the secure, reproducible, versioned ingestion path. |

**Is a dedicated document-processing service necessary?** Yes — as a logical boundary immediately, and as a separately deployed worker as soon as DOCX/PDF jobs exceed trivial size. It does not need to be a microservice empire; one worker service with format modules is enough.

**Is another language justified?** Yes. Python is justified for document/PDF/OCR velocity. Java is justified if Okapi reuse wins the bake-off. .NET is justified only if the team’s centre of gravity is Microsoft/Open XML SDK. Rust is not required for v1.


---

# 28. Proposed database model and diagrams

## 28.1 Identifier discipline

| Identifier | Stability rule |
|---|---|
| `organisation_id` | Tenant boundary; present on every tenant-owned row and storage key. |
| `source_file_version_id` | Immutable interpretation of one uploaded file: hash + filter version + options + segmentation profile. A re-upload or reprocess creates a new version. |
| `document_id` | The extracted document model derived from one source-file version. |
| `segment_id` | Stable within a document model; generated from document + locator hash + ordinal, stored as UUID with a uniqueness constraint on the natural key. |
| `segment_revision_id` | Each edit is a new revision; `segments.current_revision_id` points to the accepted working head. |
| `artifact_id` | One stored object (source/skeleton/preview/export) with hash and lifecycle state. |
| `job_id` | One ingestion/export/analysis job attempt chain; retries share a job group and idempotency key. |

Reimporting a revised source file must create a new source-file version and document model, then run a leverage/alignment report against the old model: unchanged segments carry translations, changed segments become fuzzy tasks, deleted segments are archived, new segments are untranslated. Never overwrite the old model in place.

## 28.2 Conceptual ER diagram

```mermaid
erDiagram
  ORGANISATION ||--o{ USER_MEMBERSHIP : has
  USER ||--o{ USER_MEMBERSHIP : joins
  ORGANISATION ||--o{ PROJECT : owns
  PROJECT ||--o{ PROJECT_MEMBER : has
  PROJECT ||--o{ SOURCE_FILE : contains
  SOURCE_FILE ||--o{ SOURCE_FILE_VERSION : versions
  SOURCE_FILE_VERSION ||--o{ DOCUMENT_MODEL : derives
  DOCUMENT_MODEL ||--o{ DOCUMENT_NODE : contains
  DOCUMENT_NODE ||--o{ SEGMENT : contains
  SEGMENT ||--o{ SEGMENT_REVISION : revised_by
  SEGMENT ||--o{ INLINE_TAG : has
  SEGMENT ||--o{ QA_FINDING : flagged_by
  SEGMENT ||--o{ COMMENT : discussed_by
  PROJECT ||--o{ JOB : runs
  JOB ||--o{ ARTIFACT : produces
  SOURCE_FILE_VERSION }o--o{ ARTIFACT : stored_as
  ORGANISATION ||--o{ TRANSLATION_MEMORY : owns
  TRANSLATION_MEMORY ||--o{ TM_ENTRY : contains
  TM_ENTRY ||--o{ TM_ENTRY_REVISION : revised_by
  ORGANISATION ||--o{ TERMBASE : owns
  TERMBASE ||--o{ TERM_CONCEPT : contains
  TERM_CONCEPT ||--o{ TERM : has
  PROJECT ||--o{ EXPORT_JOB : requests
  EXPORT_JOB ||--o{ ARTIFACT : delivers
```

## 28.3 Core SQL schema (PostgreSQL, abbreviated but implementable)

```sql
create extension if not exists pg_trgm;
create extension if not exists pgcrypto;

create table organisations (
  id uuid primary key default gen_random_uuid(),
  name text not null,
  created_at timestamptz not null default now()
);

create table users (
  id uuid primary key, -- mirrors auth identity where Supabase Auth is used
  email citext,
  display_name text,
  created_at timestamptz not null default now()
);

create table projects (
  id uuid primary key default gen_random_uuid(),
  organisation_id uuid not null references organisations(id),
  name text not null,
  source_locale text not null, -- BCP 47
  status text not null check (status in ('draft','active','in_review','qa','completed','archived')),
  mt_policy text not null default 'project_default',
  created_by uuid references users(id),
  created_at timestamptz not null default now()
);
create index projects_org_idx on projects(organisation_id, status);

create table artifacts (
  id uuid primary key default gen_random_uuid(),
  organisation_id uuid not null references organisations(id),
  kind text not null check (kind in ('source','skeleton','preview','export','report','tm_import','term_import')),
  bucket text not null,
  object_key text not null,
  sha256 char(64) not null,
  size_bytes bigint not null check (size_bytes >= 0),
  media_type text,
  lifecycle text not null default 'stored',
  created_at timestamptz not null default now(),
  unique (organisation_id, bucket, object_key)
);
create index artifacts_hash_idx on artifacts(organisation_id, sha256);

create table source_file_versions (
  id uuid primary key default gen_random_uuid(),
  organisation_id uuid not null references organisations(id),
  project_id uuid not null references projects(id),
  source_artifact_id uuid not null references artifacts(id),
  original_name text not null,
  detected_format text not null,
  filter_id text not null,
  filter_version text not null,
  extraction_options jsonb not null default '{}',
  segmentation_profile_version text not null,
  source_locale text not null,
  state text not null check (state in ('uploaded','parsing','ready','failed','superseded')),
  created_at timestamptz not null default now(),
  unique (project_id, source_artifact_id, filter_version, segmentation_profile_version)
);

create table document_models (
  id uuid primary key default gen_random_uuid(),
  source_file_version_id uuid not null unique references source_file_versions(id),
  skeleton_artifact_id uuid references artifacts(id),
  format text not null,
  part_inventory jsonb not null default '[]',
  warnings jsonb not null default '[]',
  created_at timestamptz not null default now()
);

create table document_nodes (
  id uuid primary key default gen_random_uuid(),
  document_id uuid not null references document_models(id),
  parent_id uuid references document_nodes(id),
  node_type text not null,
  locator jsonb not null,
  order_index int not null,
  translatable boolean not null default true,
  unique (document_id, order_index)
);

create table segments (
  id uuid primary key default gen_random_uuid(),
  organisation_id uuid not null references organisations(id),
  document_id uuid not null references document_models(id),
  node_id uuid not null references document_nodes(id),
  natural_key text not null, -- locator hash + ordinal + segmentation version
  ordinal int not null,
  source_text text not null,          -- display form with tag tokens
  source_plain text not null,         -- tags removed
  source_norm text not null,          -- matching normalisation
  source_hash char(64) not null,
  context_hash char(64),
  status text not null default 'untranslated',
  current_revision_id uuid,
  lock_user_id uuid references users(id),
  lock_expires_at timestamptz,
  unique (document_id, natural_key)
);
create index segments_doc_ord_idx on segments(document_id, ordinal);
create index segments_hash_idx on segments(organisation_id, source_hash);
create index segments_plain_trgm_idx on segments using gin (source_plain gin_trgm_ops);

create table inline_tags (
  id uuid primary key default gen_random_uuid(),
  segment_id uuid not null references segments(id) on delete cascade,
  tag_code text not null,       -- g1, x1, ph1...
  kind text not null check (kind in ('open','close','standalone','placeholder','structure')),
  pair_code text,
  native_ref jsonb not null,
  display_label text,
  protected_payload jsonb,
  unique (segment_id, tag_code, kind)
);

create table segment_revisions (
  id uuid primary key default gen_random_uuid(),
  segment_id uuid not null references segments(id),
  revision_no int not null,
  target_text text not null default '',
  target_plain text not null default '',
  tag_snapshot jsonb not null default '[]',
  origin text not null check (origin in ('human','tm','mt','import','alignment','review_edit')),
  status text not null default 'draft',
  author_id uuid references users(id),
  based_on_revision_no int,
  idempotency_key text,
  created_at timestamptz not null default now(),
  unique (segment_id, revision_no),
  unique (segment_id, idempotency_key)
);

create table translation_memories (
  id uuid primary key default gen_random_uuid(),
  organisation_id uuid not null references organisations(id),
  name text not null,
  is_writable boolean not null default true,
  created_at timestamptz not null default now()
);

create table tm_entries (
  id uuid primary key default gen_random_uuid(),
  tm_id uuid not null references translation_memories(id),
  organisation_id uuid not null references organisations(id),
  source_locale text not null,
  target_locale text not null,
  source_text text not null,
  target_text text not null,
  source_norm text not null,
  source_hash char(64) not null,
  context_hash char(64),
  tag_signature text not null default '',
  status text not null default 'approved',
  origin text not null default 'human',
  usage_count int not null default 0,
  updated_at timestamptz not null default now()
);
create index tm_exact_idx on tm_entries(tm_id, source_locale, target_locale, source_hash);
create index tm_context_idx on tm_entries(tm_id, source_locale, target_locale, context_hash);
create index tm_source_trgm_idx on tm_entries using gin (source_norm gin_trgm_ops);
```

Store large tag payloads and extraction options in JSONB, but keep query-critical fields (`source_hash`, locales, status, document/order, TM IDs) as columns. JSONB is for format-specific locators and metadata, not a substitute for the relational model.

## 28.4 Required architecture diagrams

### Overall CAT platform architecture

```mermaid
flowchart LR
  UI[React editor + admin] --> API[Modular application API]
  API --> DB[(PostgreSQL)]
  API --> OBJ[(Object storage)]
  API --> JOB[Job/outbox]
  JOB --> DOC[Document-processing workers]
  JOB --> PREV[Preview/OCR workers]
  DOC --> OBJ
  PREV --> OBJ
  API --> TM[TM / Terminology / QA modules]
  TM --> DB
  API --> MTGW[MT/AI gateway]
  MTGW --> EXT[MT/LLM providers]
  API --> RT[Realtime presence/notifications]
```

### DOCX extraction and reconstruction

```mermaid
flowchart TD
  A[DOCX artifact] --> B[ZIP/content-types/rels validation]
  B --> C[Part inventory + story selection]
  C --> D[Stream XML per part]
  D --> E[Paragraph buffer: runs, links, fields]
  E --> F[Segments + tag map + locator]
  F --> G[(Segments DB + skeleton artifact)]
  G --> H[Target revisions]
  H --> I[Reinsert by locator]
  I --> J[New DOCX package]
  J --> K[Package + text inventory validation]
```

### TM retrieval pipeline

```mermaid
flowchart LR
  S[Source segment] --> N[Normalise + hash + tag signature]
  N --> E{Exact/context hit?}
  E -- Yes --> R[Return with match class]
  E -- No --> C[Trigram/token candidate retrieval]
  C --> F[Tag/number-aware rerank top N]
  F --> P[Penalties: TM, status, domain]
  P --> R
```

### Segmentation and tag processing

```mermaid
flowchart TD
  U[ extracted text unit] --> P[Protect placeholders/fields]
  P --> SRX[SRX/ICU segmentation by locale]
  SRX --> B[Boundary adjustment around tags]
  B --> O[Orphan-tag linking at paragraph scope]
  O --> SEG[Segments + plain/norm/tag signature]
```

### Editor data flow

```mermaid
sequenceDiagram
  participant T as Translator browser
  participant A as API
  participant D as Postgres
  participant M as TM/Term service
  T->>A: GET segments?job&cursor
  A->>D: windowed segment query
  A-->>T: segment DTOs
  T->>A: GET suggestions(segment hash)
  A->>M: TM + terms + MT policy
  M-->>A: ranked suggestions
  A-->>T: suggestions
  T->>A: PUT revision (baseRevision, idempotencyKey)
  A->>D: revision check + insert + audit
  A-->>T: new revision or conflict
```

### Concurrent segment editing

```mermaid
flowchart TD
  A[User opens segment] --> B[Acquire soft lease + load revision N]
  B --> C[Edit locally; autosave draft]
  C --> D[Save with basedOn=N]
  D --> E{Current revision still N?}
  E -- Yes --> F[Create revision N+1; audit; broadcast presence]
  E -- No --> G[Return conflict: base/mine/theirs]
  G --> H[User merges; save based on latest]
```

### Background job orchestration and recovery

```mermaid
flowchart TD
  A[API creates job + outbox row in TX] --> B[Dispatcher claims job]
  B --> C[Worker executes stage; heartbeat]
  C --> D{Stage result}
  D -- Success --> E[Commit artifacts + advance state]
  D -- Transient failure --> F[Retry with backoff]
  D -- Deterministic failure --> G[Failed final + user reason]
  D -- Worker lost --> H[Lease expires; requeue safely]
  F --> B
  H --> B
  G --> I[Dead-letter console; replay after fix]
```

### Error handling and recovery pipeline

```mermaid
flowchart LR
  E[Exception/timeout] --> C[Classify: input, filter, storage, DB, renderer, permission]
  C --> L[Structured log + job error code]
  L --> U[User-safe message + next action]
  L --> O[Operator diagnostic bundle]
  O --> R{Recoverable?}
  R -- Retry --> Q[Requeue same input hash]
  R -- Fix filter --> N[New filter version; reprocess as new version]
  R -- Reject --> X[Quarantine artifact; audit]
```

---

# 29. Code-level demonstrations

All examples below are **simplified educational/proposed implementations** unless a repository is named. They show contracts and edge cases; none is a complete production parser.

## 29.1 Secure file-type validation (Python, proposed)

```python
import hashlib, zipfile
from pathlib import PurePosixPath

MAX_ENTRIES = 5_000
MAX_EXPANDED = 2_000_000_000  # policy value; tune by tenant

def validate_upload(name: str, stream, expected_ext: str) -> dict:
    sha = hashlib.sha256()
    size = 0
    # stream in chunks in real code; compute sha and size while writing to quarantine
    # magic checks: DOCX/XLSX/PPTX/IDML are ZIP; PDF starts %PDF-; JSON/XML need sniffing
    return {"sha256": sha.hexdigest(), "size": size, "expected_ext": expected_ext}

def inspect_zip_safety(path: str) -> None:
    with zipfile.ZipFile(path) as z:
        infos = z.infolist()
        if len(infos) > MAX_ENTRIES:
            raise ValueError("too many package entries")
        total = sum(i.file_size for i in infos)
        if total > MAX_EXPANDED:
            raise ValueError("expanded package too large")
        for i in infos:
            p = PurePosixPath(i.filename)
            if p.is_absolute() or ".." in p.parts or i.is_symlink():
                raise ValueError(f"unsafe package entry: {i.filename}")
```

Production code must also verify magic bytes, scan for malware, limit compression ratio per entry, and run parsers in a sandbox.

## 29.2 DOCX package inspection (Python, proposed)

```python
import zipfile

REQUIRED = {"[Content_Types].xml", "_rels/.rels", "word/document.xml"}

def inventory_docx(path: str) -> dict:
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        missing = REQUIRED - names
        stories = sorted(n for n in names if n.startswith("word/") and n.endswith(".xml"))
        return {"missing": sorted(missing), "stories": stories,
                "has_footnotes": "word/footnotes.xml" in names,
                "media": sorted(n for n in names if n.startswith("word/media/"))}
```

## 29.3 Extracting paragraphs/runs to tags (Python + lxml, proposed)

```python
from lxml import etree
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

def paragraph_to_segment(p):
    text_parts, tags, run_no = [], [], 0
    for r in p.iter(W + "r"):
        run_no += 1
        txt = "".join(t.text or "" for t in r.iter(W + "t"))
        if not txt:
            continue
        rpr = r.find(W + "rPr")
        if rpr is not None and rpr.find(W + "b") is not None:
            code = f"g{run_no}"
            text_parts.append(f"<{code}>{txt}</{code}>")
            tags.append({"code": code, "kind": "pair", "nativeRef": {"run": run_no, "property": "bold"}})
        else:
            text_parts.append(txt)
    return "".join(text_parts), tags
```

Real code must handle hyperlinks, fields, breaks, tabs, drawings, bookmarks, revisions, `xml:space`, and run splitting across segment boundaries.

## 29.4 Generic internal document model (TypeScript, proposed)

```ts
export type TagKind = 'open' | 'close' | 'standalone' | 'placeholder' | 'structure';

export interface InlineTag {
  code: string;              // g1, x1, ph1
  kind: TagKind;
  pairCode?: string;
  nativeRef: unknown;        // format-specific locator payload
  label: string;             // bold, link, footnote-ref...
  protectedText?: string;
}

export interface SegmentDto {
  id: string;
  documentId: string;
  ordinal: number;
  locator: Record<string, unknown>;
  source: string;            // with tag tokens
  sourcePlain: string;
  tags: InlineTag[];
  status: 'untranslated' | 'draft' | 'translated' | 'confirmed' | 'reviewed' | 'locked';
  currentRevisionNo: number;
}
```

## 29.5 Segment and tag validation (TypeScript, proposed)

```ts
export function validateTags(source: InlineTag[], target: InlineTag[]) {
  const errors: string[] = [];
  const count = (xs: InlineTag[]) => xs.reduce((m, t) => m.set(t.code, (m.get(t.code) ?? 0) + 1), new Map());
  const s = count(source), t = count(target);
  for (const [code, n] of s) if ((t.get(code) ?? 0) !== n) errors.push(`tag ${code} count differs`);
  for (const code of t.keys()) if (!s.has(code)) errors.push(`unexpected tag ${code}`);
  // production: also validate pairing order/nesting and orphan policy at paragraph scope
  return errors;
}
```

## 29.6 SRX-compatible segmentation (simplified demonstration)

```python
import re
# Educational only: production should use Okapi SRXSegmenter/ICU with tested language rules.
ABBREV = {"mr.", "mrs.", "dr.", "e.g.", "i.e.", "u.s.a."}

def segment_en(text: str) -> list[str]:
    protected = re.sub(r"\b\d+\.\d+\b", lambda m: m.group(0).replace(".", "<DOT>"), text)
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"'])", protected)
    out = []
    for p in parts:
        p = p.replace("<DOT>", ".")
        if out and out[-1].lower().split()[-1:] and out[-1].rstrip().lower().endswith(tuple(ABBREV)):
            out[-1] += " " + p
        else:
            out.append(p)
    return [p for p in out if p.strip()]
```

## 29.7 TM exact matching (SQL, proposed)

```sql
-- source_hash = sha256(tm_id-independent normalised source + locale pair + tag policy version)
select id, source_text, target_text, status, usage_count
from tm_entries
where tm_id = $1
  and source_locale = $2
  and target_locale = $3
  and source_hash = $4
order by (status = 'approved') desc, updated_at desc
limit 5;
```

## 29.8 Baseline fuzzy match (Python, proposed)

```python
def token_levenshtein(a: list[str], b: list[str]) -> int:
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i]
        for j, y in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j-1] + 1, prev[j-1] + (x != y)))
        prev = cur
    return prev[-1]

def similarity(a: str, b: str, numbers_a: set[str], numbers_b: set[str]) -> float:
    ta, tb = a.lower().split(), b.lower().split()
    if not ta and not tb: return 0.0
    base = 100 * (1 - token_levenshtein(ta, tb) / max(len(ta), len(tb)))
    if numbers_a != numbers_b: base -= 15  # number mismatch penalty; calibrate, do not copy blindly
    return max(0.0, min(100.0, base))
```

## 29.9 Terminology recognition (Python sketch, proposed)

```python
# Build an Aho-Corasick automaton over normalised surface forms + approved variants.
# Return longest, non-overlapping matches with concept IDs.
def recognise(text_norm: str, automaton) -> list[dict]:
    hits = []
    for end, (concept_id, surface) in automaton.iter_matches(text_norm):
        start = end - len(surface) + 1
        hits.append({"start": start, "end": end + 1, "conceptId": concept_id, "surface": surface})
    return prefer_longest_non_overlapping(hits)
```

Morphology must be layered per language. For Pashto/Dari, surface-form generation and ZWNJ handling need native-language test data.

## 29.10 Configurable QA rule: missing inline tag (TypeScript, proposed)

```ts
export const missingTagRule: QaRule = {
  id: 'tag.missing',
  severity: 'error',
  scope: 'segment',
  run(ctx) {
    const missing = ctx.sourceTags.filter(st =>
      !ctx.targetTags.some(tt => tt.code === st.code && tt.kind === st.kind));
    return missing.map(t => ({
      ruleId: 'tag.missing', severity: 'error' as const,
      message: `Missing tag ${t.code} (${t.label})`, tagCode: t.code,
    }));
  },
};
```

## 29.11 Safe target reinsertion (Python OOXML sketch, proposed)

```python
# Policy: direct text-node replacement only when source/target tag signatures match.
# Otherwise call reconstruct_runs(...) and record an export note.
def apply_target(paragraph, target_segment, tag_map):
    if tag_signature(target_segment) != tag_signature(paragraph.source_segment):
        return reconstruct_runs(paragraph, target_segment, tag_map)  # deterministic, tested separately
    spans = paragraph.mapped_text_spans()  # ordered [(run, text_node, codes)]
    for span, chunk in split_target_by_tags(target_segment, spans):
        span.text_node.text = chunk.plain_text
        preserve_space_attribute(span.text_node, chunk)
    return "direct"
```

Never set `paragraph.text = translation` in a CAT exporter; that deletes run structure, hyperlinks, fields, bookmarks, and drawings.

## 29.12 Export validation (Python, proposed)

```python
import zipfile
from lxml import etree

def validate_docx_export(path: str, allowed_changed: set[str], before: dict[str, bytes]) -> list[str]:
    errors = []
    with zipfile.ZipFile(path) as z:
        bad = z.testzip()
        if bad: errors.append(f"corrupt zip entry: {bad}")
        names = set(z.namelist())
        for name in names:
            if name.endswith((".xml", ".rels")):
                try: etree.fromstring(z.read(name))
                except Exception as e: errors.append(f"XML parse failed {name}: {e}")
            if name in before and name not in allowed_changed and z.read(name) != before[name]:
                errors.append(f"unexpected part change: {name}")
        # production: resolve every relationship target and validate content types
    return errors
```

## 29.13 Background ingestion job (Python pseudo-service, proposed)

```python
def run_ingestion(job_id: str):
    job = jobs.claim(job_id)                 # lease + heartbeat in DB
    try:
        src = artifacts.get(job.source_artifact_id)
        verify_sha256(src)                   # never trust registry alone
        detected = detect_format(src)        # signature + package inspection
        result = filters.parse(detected, src, job.filter_version, job.options)
        with db.transaction():
            doc = documents.create(result.document_model)
            segments.insert_many(result.segments)
            jobs.mark_ready(job_id, document_id=doc.id, skeleton_id=result.skeleton_id)
        previews.enqueue(document_id=doc.id)
    except DeterministicParseError as e:
        jobs.fail_final(job_id, code=e.code, user_message=e.user_message)
    except TransientError:
        jobs.retry_with_backoff(job_id)
```

Idempotency rule: claiming or replaying the same job must not duplicate segments. The natural-key unique constraint in `segments` is the last line of defence.

## 29.14 Round-trip preservation test (pytest, proposed)

```python
def test_bold_and_hyperlink_survive_round_trip(tmp_path):
    src = "corpus/docx/bold_hyperlink.docx"
    out = export_with_translation(src, {"seg-001": "Payment is <g1>due</g1> via <g2>portal</g2>."}, tmp_path)
    assert validate_docx_export(out, allowed_changed={"word/document.xml"}, before=read_parts(src)) == []
    doc = read_docx_text_runs(out)
    assert doc.bold_spans_contain("due")
    assert doc.hyperlink_targets() == ["https://example.invalid/pay"]  # fixture URL
    assert doc.part_bytes("word/styles.xml") == read_parts(src)["word/styles.xml"]
```

## 29.15 What production code needs beyond the demonstrations

- streaming ZIP/XML with limits and cancellation;
- full OOXML story traversal (headers, footnotes, comments, text boxes, charts);
- paragraph-scope orphan-tag validation;
- deterministic run reconstruction with formatting tests;
- locale-specific segmentation rule packs with regression fixtures;
- TM candidate recall metrics;
- signed artifact access and audit;
- worker sandboxing and dead-letter operations.


---

# 30. Phased implementation roadmap for VeritasCAT / TMU

## 30.1 What separates a professional CAT engine from a basic translation app

| Level | System | Defining capability | Why it is not enough |
|---|---|---|---|
| 0 | Translation form | Sends text to MT/LLM, returns text. | No document mapping, memory governance, tags, QA, or reconstruction. |
| 1 | Bilingual spreadsheet editor | Source/target rows, statuses. | Rows are not document locators; formatting and package structure are already lost. |
| 2 | Basic TM app | Stores pairs, exact/fuzzy search. | Without filters/skeletons, it cannot deliver translated DOCX/PPTX/IDML files reliably. |
| 3 | Format-aware CAT tool | Ingests formats, protects tags, edits segments, exports files. | May still lack enterprise workflow, audit, terminology governance, and scale. |
| 4 | Professional CAT engine | Skeleton + segments + TM + terminology + QA + round-trip validation + interoperability. | The minimum defensible professional claim. |
| 5 | Enterprise localization platform | Multi-role workflow, tenancy, APIs, audit, reporting, integrations, operations. | TMU’s target operating model. |

Individually insufficient components:

- **Segment table:** no native locators ⇒ no faithful export.
- **LLM API:** generates text; does not preserve OOXML relationships or enforce terminology.
- **Translation database:** storage is not retrieval, scoring, governance, or reconstruction.
- **DOCX text extractor:** extraction without reinsertion is a one-way demo.
- **Document preview:** a picture of a document is not an editable document model.
- **Fuzzy search:** candidate text similarity is not context match, tag safety, or TM governance.

## 30.2 Roadmap

### Phase 1 — Architecture assessment and test corpus (Weeks 1–4 indicative)

**Deliverables:** corpus inventory from real TMU work (de-identified where required); format/fidelity matrix; architecture decision records; repository/module boundaries; threat model; gold corpus v1 with expected segments/tags/exports.  
**Risks:** choosing formats by anecdote; confidential corpus handling.  
**Validation:** every priority format has at least 5 real-world files and 2 adversarial files; sign-off on fidelity tiers.  
**Acceptance:** DOCX corpus covers runs, tables, headers/footers, footnotes, hyperlinks, fields, images, RTL and Pashto/Dari/Arabic-script samples where available.

### Phase 2 — Ingestion and document model (Weeks 5–10)

**Deliverables:** artifact registry; secure upload; job state machine; DOCX/XML/HTML/TXT/Markdown/JSON filters v1; skeleton + segment persistence; parser warnings; failed-job diagnostics.  
**Dependencies:** Phase 1 corpus; object storage; worker runtime.  
**Risks:** underestimating OOXML stories (headers/footnotes/text boxes).  
**Validation:** package inventory tests; segment locator tests; orphan artifact sweeps = 0 in test.  
**Acceptance:** for gold DOCX files, extracted segment inventory matches expected inventory exactly; untouched parts remain byte-identical on no-op round trip.

### Phase 3 — Segment editor and tag integrity (Weeks 11–16)

**Deliverables:** virtualised grid; atomic tag editor; statuses; autosave with revisions/conflicts; structural preview; keyboard workflow; RTL rendering.  
**Risks:** browser editing edge cases; tag orphaning; performance with large jobs.  
**Validation:** 100k-segment fixture; tag fuzz tests (delete/move/duplicate attempts); keyboard-only task script.  
**Acceptance:** no save path can persist an unpaired critical tag without an error or explicit audited override.

### Phase 4 — TM and terminology (Weeks 17–22)

**Deliverables:** TM CRUD/import TMX with conflict report; exact/context/fuzzy pipeline; concordance; termbases/TBX import; recognition + forbidden-term checks; TM write governance.  
**Risks:** false exact matches from over-normalisation; terminology morphology for Pashto/Dari.  
**Validation:** labelled match-pair test set; recall@50 for candidates; terminology precision/recall on annotated segments.  
**Acceptance:** exact/context behaviour is deterministic and explainable; imported TMX duplicates produce a report, never silent overwrites.

### Phase 5 — QA and export (Weeks 23–28)

**Deliverables:** QA rule engine; editor/confirm/batch/export gates; DOCX/XLSX/PPTX exporters; package validation; export reports.  
**Risks:** false-positive QA fatigue; run reconstruction edge cases.  
**Validation:** round-trip suite per format; application-open tests; changed-parts whitelist.  
**Acceptance:** corrupt-package export rate = 0 on corpus; every export carries a validation report.

### Phase 6 — Visual preview and fidelity improvements (Weeks 29–36)

**Deliverables:** LibreOffice rendered preview; page/segment linking where geometry exists; PDF extraction/OCR tiers; overflow warnings for PPTX/text boxes.  
**Risks:** font substitution; OCR quality by script; renderer operations.  
**Validation:** preview tier labelling; font inventory; OCR character-error sampling by language.  
**Acceptance:** UI never labels Tier-2 preview as Word-identical; PDF provenance (native vs OCR) is visible per page/unit.

### Phase 7 — Collaboration and enterprise workflow (Weeks 37–46)

**Deliverables:** assignments, review/QA roles, segment leases/conflict UI, comments/issues, notifications, audit exports, API tokens with scopes, reporting.  
**Risks:** permission leakage; conflict UX; audit completeness.  
**Validation:** multi-user concurrency tests; tenant-isolation penetration tests; audit reconstruction exercise.  
**Acceptance:** simultaneous edit to one segment cannot lose work silently; cross-tenant artifact access is denied and logged.

### Phase 8 — Advanced formats, AI, and scale (Week 47+)

**Deliverables:** IDML specialist workflow; additional filters by demand; MT/LLM gateway expansion; Okapi sidecar decision from bake-off; OpenSearch only if metrics justify; performance hardening.  
**Risks:** AI confidentiality; format long tail; infrastructure sprawl.  
**Validation:** per-language MT quality evaluation; provider data-retention review; load tests.  
**Acceptance:** AI suggestions are tag-validated before display as insertable text; new formats enter only with corpus + round-trip tests.

## 30.3 Development priority rule

Reliable ingestion → editable segments → structure preservation → faithful reconstruction must be proven before advanced AI or elaborate dashboards. AI on top of a broken document pipeline produces fluent text in corrupt files. Dashboards on top of unreliable jobs produce confident reports about failed work.

---

# 31. Mandatory research-question answers

**1. What programming languages are demonstrably used by real CAT tools?**  
Java (OmegaT, Okapi), C#/.NET at least at Trados plug-in and memoQ API layers, PHP + TypeScript/JavaScript + Node (MateCat OSS), Python (translate-toolkit, Argos), and SQL everywhere. C/C++ and Rust appear mainly inside/under document, PDF, Unicode, and performance components rather than as whole-CAT product languages in the inspected evidence.

**2. Which languages are best suited to different components, and why?**  
TypeScript/React for the browser editor; Python for rapid, testable document/PDF/OCR processing; Java where Okapi/Lucene/POI/PDFBox depth is decisive; .NET where Open XML SDK/Windows enterprise integration is decisive; SQL/Postgres for transactional domain data. Suitability follows libraries and team competence, not fashion.

**3. Which document-processing libraries are actually used in inspectable CAT projects?**  
Okapi uses its own filter framework with Woodstox, ICU4J, PDFBox in the PDF filter, JAXB-related artefacts in OpenXML tests/bindings, and Lucene in Pensieve. OmegaT declares PDFBox, Lucene, ICU4J, LanguageTool, JGit/SVNKit, Jackson, jsoup-ecosystem components and custom filters. MateCat OSS declares PhpSpreadsheet and an XLIFF parser but delegates native conversion to a Filters service. translate-toolkit centres on `lxml` plus format modules.

**4. Which libraries are suitable for a new production implementation?**  
Direct ZIP+`lxml` OOXML handling and/or Okapi for CAT filters; Open XML SDK in a .NET service; PDFBox or PyMuPDF for PDF extraction (with licence checks); openpyxl/POI-class tools only inside CAT-aware XLSX logic; LibreOffice for preview/conversion tiers; ICU/SRX for segmentation. Every candidate must pass the gold corpus, not a demo file.

**5. How do professional systems preserve formatting without treating documents as plain text?**  
They preserve the native package/skeleton, map segments to structural locators, convert run/inline formatting into tag objects with native references, store translations separately, and reinsert targets into preserved structures.

**6. What is the role of a skeleton or intermediate representation?**  
It is the reconstruction contract: everything not translated remains recoverable, and every translated segment knows where it belongs. SDLXLIFF/MXLIFF/XLIFF working files, Okapi skeletons, and MateCat’s original→XLIFF→target boundary are variations of this idea.

**7. How are source segments mapped back to original locations?**  
By typed locators: package part, structural path, paragraph/unit, run/text spans, slide/shape, sheet/cell, JSON pointer, HTML path, cue ID — plus segment ordinal and filter/segmentation versions.

**8. How are inline tags represented, protected, and validated?**  
As atomic tag objects with ID, kind, pairing, native reference, label, and movement rules. Editors render them as chips; validators check count, pairing, nesting, placeholders, and paragraph-scope orphans; exporters restore native structures from the tag map.

**9. How are tables, headers, footers, images, hyperlinks, and relationships preserved?**  
By not rebuilding the package from text: preserve parts and relationships, translate header/footer/footnote stories as selected, keep table grid/properties, keep media parts, and keep hyperlink relationship IDs attached to display-text spans.

**10. Why can a correctly formatted DOCX change pagination after translation?**  
Pagination is computed by the rendering application from translated length, fonts, line breaking, table behaviour, section/header interactions, and field updates. Structural fidelity does not freeze layout.

**11. What makes PDF fundamentally different from DOCX?**  
DOCX stores editable logical structure; PDF stores page drawing operations. PDF translation requires extraction inference and a separate layout/reconstruction decision.

**12. Which formats can be handled reliably with open-source tools?**  
DOCX/XLSX/PPTX (with CAT-aware OOXML work), HTML/XML, TXT, Markdown, JSON/YAML, PO/RESX and XLIFF/TMX/TBX are realistic. IDML is realistic as a specialist workflow. PDF is reliable for extraction/OCR workflows, not for identical-layout reconstruction. Legacy binary Office/FrameMaker/Quark-class formats need conversion or commercial/native tooling and explicit fidelity limits.

**13. Where are commercial SDKs or native applications potentially necessary?**  
Exact Office/InDesign rendering, legacy binary formats, complex PDF layout editing, some OCR/document-AI quality tiers, and enterprise MT quality/support. The decision should be driven by corpus failures, not by fear.

**14. How are translation memories indexed and searched?**  
Exact/context by normalised hashes; fuzzy by candidate retrieval (trigram/token/Lucene/full-text) followed by CAT-aware reranking; concordance by inverted/full-text indexes. Governance metadata filters apply before results reach translators.

**15. Which fuzzy-match algorithms can be implemented independently?**  
Token/character Levenshtein and Damerau–Levenshtein, n-gram overlap, Jaccard/token overlap, sequence matching, and weighted/tag-aware composites. All are implementable; calibration on real pairs is the work.

**16. How do terminology engines recognise terms and validate translations?**  
They match source spans against concept-oriented termbases using tokenisation, multiword longest-match, case/morphology handling, and term status; then they check that preferred target terms are used and forbidden terms are absent, with language-specific precision controls.

**17. How are segmentation rules applied and versioned?**  
Rules are selected by BCP 47 locale with fallback, applied inside extracted units after placeholder protection, adjusted around tags, and stored as a named profile version on the source-file version. Re-segmentation creates a new version plus an alignment report.

**18. How do CAT tools support XLIFF, TMX, TBX, and SRX interoperability?**  
XLIFF carries bilingual working documents (with vendor dialects), TMX exchanges memories, TBX exchanges concept-oriented terminology, and SRX exchanges segmentation rules. Support means parsing, preserving metadata/extensions where possible, validating, and reporting losses — not merely accepting a file extension.

**19. How are large projects rendered without degrading editor performance?**  
Virtualised rows, cursor/windowed queries, DTO shaping, suggestion caching/prefetch, debounced revision saves, and background pretranslation. The browser never owns the whole project dataset.

**20. How should concurrent translation and review be implemented?**  
Segment leases for presence plus optimistic revision checks for correctness; reviewer decisions/edits as new audited revisions; conflict UI with base/mine/theirs; no last-writer-wins on segments.

**21. How should the system recover from failed ingestion/export jobs?**  
Classify failures (input, filter, storage, DB, renderer, permission), preserve the original artifact and diagnostics, retry transient failures with backoff under idempotency, dead-letter deterministic failures, and reprocess under a new filter version after fixes.

**22. How should originals, intermediate artifacts, and deliverables be stored?**  
Originals immutable in object storage with hash/size/media type; skeletons/previews/exports as separate versioned artifacts; DB as registry and system of record; lifecycle states, orphan sweeps, retention/legal-hold rules.

**23. How should round-trip fidelity be measured?**  
By layered tests: package integrity, XML well-formedness, relationship resolution, unchanged-part byte equality, changed-part whitelists, independent text-inventory comparison, formatting semantic assertions, application-open tests, and tolerant render comparison.

**24. Which open-source components can realistically accelerate development?**  
Okapi (filters/SRX/XLIFF/TMX/QA/terminology concepts), ICU, PDFBox/PyMuPDF/Poppler/Tesseract for PDF/OCR, LibreOffice for preview, LanguageTool as QA adjunct, Argos as optional MT provider, and translate-toolkit/OmegaT as behavioural references and test oracles within licence limits.

**25. Which architectural decisions create the greatest long-term technical risk?**  
Storing only plain source/target strings; client-side or builder-only document logic; unversioned filters/segmentation; last-writer-wins editing; treating preview as fidelity; coupling TM governance to an opaque AI service; and adopting microservices/search infrastructure before measurements require them.

**26. What should a new CAT team build itself, and what should it reuse?**  
Build: document/segment/tag model, TM governance and scoring calibration, QA rules, workflow/audit, export validation, editor tag behaviour. Reuse: parsers, renderers, OCR, segmentation libraries, MT providers, and commodity auth/storage — behind contracts and corpus tests.

**27. What are the most common misconceptions about CAT engineering?**  
“DOCX is text in a ZIP”; “PDF is like DOCX”; “a fuzzy percentage is universal”; “XLIFF support means dialect-free interoperability”; “the preview proves the export”; “AI replaces TM/terminology/QA”; “more microservices means more enterprise”.

**28. What are the largest unresolved engineering challenges?**  
High-fidelity reconstruction for complex Office/InDesign/PDF artefacts; segmentation and terminology quality for Pashto/Dari and other less-resourced or complex-script languages; calibrated fuzzy scoring across domains; tag-safe generative AI; faithful preview without native applications; and terminology morphology that remains deterministic enough for regulated work.

---

# 32. Risks, unknowns, and unresolved engineering questions

## 32.1 Highest risks for VeritasCAT

| Risk | Early warning signal | Mitigation |
|---|---|---|
| DOCX corpus is harder than demos (fields, text boxes, revisions) | No-op round trip changes parts; missing text inventory | Gold corpus first; part/story inventory; changed-part whitelist. |
| Segmentation harms Pashto/Dari quality | Translators report fragments; abbreviation splits | Native-speaker rule review; SRX regression fixtures per locale. |
| TM false matches erode trust | Translators reject “exact” matches | Conservative normalisation; match explanations; conflict governance. |
| QA false positives cause alert fatigue | High suppression rate | Severity tiers; per-rule metrics; tune on real projects. |
| Preview is mistaken for Word proof | Users approve pagination from Tier-2 preview | Tier labels; font inventory; export-render checks. |
| Supabase/builder lock-in hides core logic | Rules cannot be unit-tested or migrated | Backend modules, migrations, ADRs, exportable data model. |
| AI confidentiality incident | Provider receives restricted text | MT policy per project; provider allowlist; secret scanning; audit. |
| Search/queue over-engineering | Infrastructure cost before usage | Postgres-first; measure p95 and recall before OpenSearch/extra services. |

## 32.2 Unknowns that must remain unknown until tested

- Whether Okapi, a Python custom DOCX filter, or a .NET Open XML SDK service gives TMU the best DOCX round-trip results — this requires a bake-off on TMU files.
- Whether PyMuPDF licensing and performance fit VeritasCAT’s distribution model at the chosen version — verify before commitment.
- Pashto/Dari segmentation, terminology morphology, OCR, and MT quality — all require language-specific evaluation with TMU linguists.
- Whether Phrase/Smartcat/memoQ-style hosted workflows outperform a self-hosted build for TMU once data-residency, cost, offline, and customisation needs are priced — a procurement question, not answered by feature lists.
- Commercial vendors’ internal TM scoring and document parsers — not publicly knowable and not needed to design VeritasCAT correctly.

## 32.3 Final engineering position

Build VeritasCAT as a **document-faithful, evidence-graded CAT platform**: boring where boring is safe (Postgres, immutable artifacts, explicit jobs), specialised where specialisation is unavoidable (OOXML/PDF filters, tag model, segmentation, TM scoring), and ambitious only after the round-trip core is proven. The product’s credibility will come from files that open correctly, tags that survive, matches that can be explained, and failures that can be diagnosed — not from claiming that every format, preview, and AI feature is equivalent.

---

# 33. Complete annotated references

Access/evidence basis is stated per reference. Repository file paths are given where a homepage cannot prove the claim.

**[R1] OmegaT source repository (SourceForge git, canonical).** Clone: `https://git.code.sf.net/p/omegat/code`. Inspected branch `master`, commit `3b45d68` (2026-10-09). Key files: `build.gradle`; `gradle/libs.versions.toml`; `src/main/java/org/omegat/filters4/xml/openxml/MsOfficeFileFilter.java`; `OpenXmlFilter.java`; `src/main/java/org/omegat/core/matching/FuzzyMatcher.java`; `LevenshteinDistance.java`; `src/main/java/org/omegat/core/segmentation/SRX.java`; `Segmenter.java`; `src/main/resources/org/omegat/core/segmentation/defaultRules.srx`; `src/main/java/org/omegat/core/tagvalidation/TagValidation.java`; `TagRepair.java`; `src/main/java/org/omegat/core/data/EntryKey.java`; `src/main/java/org/omegat/gui/editor/EditorTextArea3.java`; `Document3.java`. Establishes L1 dependency, filter, matching, segmentation, tag-validation, and Swing-editor facts. Historical GitHub organisation: `https://github.com/omegat-org/omegat` (not relied on because it was unreachable/flagged during research).

**[R2] Okapi Framework (GitLab).** Repository: `https://gitlab.com/okapiframework/Okapi`. Inspected main archive; root `pom.xml` version `1.49.0-SNAPSHOT`. Key files: `okapi/core/src/main/java/net/sf/okapi/common/filters/IFilter.java`; `common/filterwriter/IFilterWriter.java`; `common/skeleton/ISkeletonWriter.java`; `common/resource/TextUnit.java`; `okapi/filters/openxml/src/main/java/net/sf/okapi/filters/openxml/OpenXMLFilter.java` and neighbouring block/run/skeleton classes; `okapi/filters/openxml/pom.xml`; `okapi/filters/pdf/pom.xml`; `okapi/libraries/lib-segmentation/src/main/java/net/sf/okapi/lib/segmentation/SRXDocument.java`; `SRXSegmenter.java`; `okapi/libraries/lib-verification/...`; `okapi/libraries/lib-terminology/...`; `okapi/tm/pensieve/src/main/java/net/sf/okapi/tm/pensieve/seeker/PensieveSeeker.java`; `writer/PensieveWriter.java`. Licence file: Apache License 2.0. Establishes L1 framework/filter/TM facts.

**[R3] MateCat open-source repository (GitHub).** `https://github.com/matecat/MateCat`. Inspected branch `develop`, commit `af519cb` (2026-10-23). Key files: `composer.json`; `package.json`; `nodejs/package.json`; `lib/Model/Conversion/Filters.php` (endpoints `/api/v2/original2xliff`, `/api/v2/xliff2translated`); `lib/Model/Conversion/ConversionHandler.php`; `lib/Model/Filters/FiltersConfigTemplateStruct.php` and DTOs; `lib/Utils/TaskRunner/*`; `public/js/components/segments/*`. Licence file `LICENSE.md` is LGPLv3 text. Establishes L1 OSS architecture; hosted-service equivalence is not assumed.

**[R4] translate-toolkit (GitHub).** `https://github.com/translate/translate`. Inspected branch `master`, commit `d7b7b4c` (2026-10-25). Key files: `pyproject.toml` (Python ≥3.11; `lxml`, `unicode-segmentation-rs`; optional RapidFuzz and others; licence GPL-3.0-or-later); `translate/storage/base.py`; `translate/storage/placeables/__init__.py`; `translate/storage/xliff.py`; `xliff2.py`; `tmx.py`; `tbx.py`; `translate/search/match.py`; `lshtein.py`; `translate/filters/checks/*`; `translate/convert/*`. Establishes L1 library facts.

**[R5] translate5 public repository (GitHub).** `https://github.com/translate5/translate5`. Inspected branch `master`, commit `37a4951` (2026-10-15). README states that in summer 2026 translate5 stopped publishing source code freely on GitHub and describes continued customer collaboration/support; licence stated as GPLv3. `docs/CHANGELOG.md` used only for product/changelog signals (Okapi integration updates, TermTagger/stanza work, editor and SDLXLIFF fixes). Does **not** establish current internal source architecture.

**[R6] RWS Trados Studio developer documentation — Building a plug-in.** `https://developers.rws.com/studio-api-docs/articles/gettingstarted/building_a_plugin.html`. States Trados Studio is a Microsoft .NET Framework application; plug-ins use .NET Framework 4.8 guidance, `Sdl.Core.PluginFramework`, and `.sdlplugin` packaging. Establishes L2 SDK/runtime surface, not core internals.

**[R7] RWS File Type Support Framework overview.** `https://developers.rws.com/studio-api-docs/apiconcepts/filetypesupport/file_type_support_overview.html`. States file-type plug-ins extract translatable text and convert content into SDLXLIFF; SDLXLIFF is based on/compliant with OASIS XLIFF 1.2 with SDL extensions via valid extension points. Establishes L2 bilingual-model architecture.

**[R8] Trados Studio supported file types (RWS docs).** `https://docs.rws.com/en-US/trados-studio-2024-1145319/supported-file-types-334056`. Lists SDLXLIFF, XLIFF, XLIFF 2.0, memoQ XLIFF, Word/PowerPoint/Excel, Visio, RTF, HTML/XHTML and more. Establishes documented format support only.

**[R9] RWS Language Weaver developer portal.** `https://developers.languageweaver.com/` and `https://developers.languageweaver.com/api/index.html`. Documents cloud and Edge APIs for secure real-time neural MT with REST documentation/SDKs. Establishes API surface; model internals undisclosed.

**[R10] memoQ Web Service API — Introduction and technology.** `https://docs.memoq.com/current/api-docs/wsapi/`; `https://docs.memoq.com/current/api-docs/wsapi/memoqservices/technology.html`. States WS-I Basic Profile 1.1, SOAP 1.1/WSDL 1.1, WCF implementation, memoQ Server Windows Service exposure; distinguishes super-user WS API from user-authenticated Resources API. Establishes L2 API technology and security warning.

**[R11] memoQ Server Resources API documentation.** `https://docs.memoq.com/current/api-docs/resapi/APIHelp.html`. Describes REST-style HTTP/JSON interface for TM/TB operations such as lookup, concordance, and adding entries. Establishes L2 resource-API behaviour.

**[R12] Phrase TMS API support page.** `https://support.phrase.com/hc/en-us/articles/5709706916124-API-TMS`. States API calls allow third-party integration, development of a translator’s workbench, and that the CAT editor is built on top of public APIs. Establishes L2 API-centred claim.

**[R13] Phrase Developer Hub — Work with MXLIFF files.** `https://phrase.mintlify.app/en/guides/mxliff/overview`. States MXLIFF is based on XLIFF 1.2 with an added `m:` namespace carrying TM/MT matches, confirmation/lock state, tag metadata, and custom fields. Establishes L2 format facts.

**[R14] Phrase TMS supported formats and file-type list.** `https://support.phrase.com/hc/en-us/articles/5709621471516-Supported-File-Formats-TMS`; `https://support.phrase.com/hc/en-us/articles/5709698419868-File-Type-List-TMS`. Lists supported formats and enum values including `mqxliff`, `sdlxliff`, `tmx`, `xlf`, `xlf2`. Establishes documented support/enums only.

**[R15] Smartcat API and help.** Developer API: `https://developers.smartcat.com/api/`. TM help: `https://help.smartcat.com/importing-files-tm/`. Export help: `https://help.smartcat.com/exporting-files/`. Establishes L2 API resources (documents/projects/TMs), TMX import recommendation, and TMX/XLIFF/bilingual-DOCX export behaviour. Internals undisclosed.

**[R16] Wordfast official product/help/wiki pages.** Product: `https://www.wordfast.com/products/wordfast_pro`. Help: `https://www.wordfast.com/WFP/10.2/Wordfast_Pro_Help_Content.htm`. Wiki TMX/XLIFF pages: `https://www.wordfast.net/wiki/TMX`; `https://wordfast.net/wiki/Translating_XLF_Files_in_Wordfast_Pro_5`. Establishes documented formats/TMX 1.4b/TXLF/SDLXLIFF behaviour. Vendor capacity/performance claims were not treated as benchmarks.

**[R17] Across SDK/API help.** APIs technology: `https://www.across.net/en/online-help/sdk/apis/apis-technology`. Help centre: `https://help.across.net/en/`. States crossTank/crossTerm APIs use OData and documents crossConnect, Across XLIFF extensions, paragraph states/flags, and display-text packages. Establishes L2 API/format surface.

**[R18] Argos Translate.** Repository: `https://github.com/argosopentech/argos-translate`; PyPI: `https://pypi.org/project/argostranslate/`. Project materials describe an open-source offline Python MT library based on OpenNMT/CTranslate2 with `.argosmodel` packages; LibreTranslate builds on it. Establishes MT-infrastructure relevance only.

**[R19] Apertium.** Project site/wiki and repositories: `https://www.apertium.org/`; `https://github.com/apertium`. Rule-based MT platform relevance for dictionaries/morphology/transfer and less-resourced language strategies. Not evidence of CAT document processing.

**[R20] Standards and specifications.** OASIS XLIFF 1.2: `http://docs.oasis-open.org/xliff/v1.2/os/xliff-core-1.2-transitional.htm`; OASIS XLIFF 2.x via `https://www.oasis-open.org/committees/xliff/`; TMX via GALA/LISA historical specification references; TBX ISO 30042:2019 via `https://www.iso.org/standard/62510.html`; SRX via Okapi/OmegaT implementations and LISA SRX 2.0 artefacts in repositories; Unicode UAX #29: `https://www.unicode.org/reports/tr29/`; BCP 47 / RFC 5646: `https://www.rfc-editor.org/rfc/rfc5646.html`; W3C ITS: `https://www.w3.org/TR/its20/`. Used for roles and constraints, not vendor internals.

**[R21] Document/PDF library documentation (capability references).** Microsoft Open XML SDK: `https://learn.microsoft.com/en-us/office/open-xml/open-xml-sdk`; Apache POI: `https://poi.apache.org/`; docx4j: `https://www.docx4java.org/`; python-docx: `https://python-docx.readthedocs.io/`; openpyxl: `https://openpyxl.readthedocs.io/`; python-pptx: `https://python-pptx.readthedocs.io/`; Apache PDFBox: `https://pdfbox.apache.org/`; PyMuPDF: `https://pymupdf.readthedocs.io/` (verify current licence before use); Poppler: `https://poppler.freedesktop.org/`; PDF.js: `https://mozilla.github.io/pdf.js/`; Tesseract: `https://tesseract.projectnaptha.com/`; OCRmyPDF: `https://ocrmypdf.readthedocs.io/`; LibreOffice headless conversion documentation: `https://help.libreoffice.org/latest/en-US/text/shared/guide/start_parameters.html`. These establish library purposes/limits; they are not claims that a named CAT vendor uses them unless a manifest above says so.

**[R22] OmegaT GitHub-organisation disruption evidence.** OmegaT localisation/development mailing-list discussion (September–October 2026) reports the `omegat-org` GitHub organisation being flagged/unreachable, an Azure Repos mirror for CI, and the canonical SourceForge git repository. Used only to justify citing SourceForge and to warn that repository locations change. Product site: `https://omegat.org/`; download/source guidance: `https://omegat.org/download`.

---

## Appendix A — Minimum acceptance checklist before calling VeritasCAT “professional”

- [ ] Original artifacts immutable; every export verifies source hash.  
- [ ] DOCX no-op round trip changes only whitelisted parts (ideally none).  
- [ ] Segment inventory matches gold expectations for every supported format.  
- [ ] Tag deletion/move/duplicate attacks cannot silently corrupt export.  
- [ ] Exact/context/fuzzy matches are explainable and regression-tested.  
- [ ] TMX import produces duplicate/conflict reports.  
- [ ] Forbidden terminology can fail a segment/export gate.  
- [ ] Failed ingestion yields a stage-specific diagnostic, never only “preview unavailable”.  
- [ ] Simultaneous segment edits cannot lose work silently.  
- [ ] Export package validation runs before download is enabled.  
- [ ] Pashto/Dari/RTL test pack reviewed by linguists, not only developers.  
- [ ] SBOM, licence register, backup-restore drill, and dead-letter replay have been exercised.

## Appendix B — Glossary

- **CAT:** Computer-assisted translation; human translation supported by TM, terminology, QA, and document filters.  
- **Skeleton:** Preserved native structure used to rebuild a translated file.  
- **Segment:** The smallest routinely editable translation unit inside an extracted text unit.  
- **Placeable / inline code:** Protected representation of formatting, variables, links, breaks, or embedded objects inside a segment.  
- **TM:** Translation memory; governed store of approved source/target pairs.  
- **Termbase:** Concept-oriented terminology resource (TBX is its exchange standard).  
- **MTPE:** Machine-translation post-editing.  
- **IDR:** Internal document representation.  
- **Dead-letter:** Job state/queue for failures needing operator action after automated retries.

*End of report.*
