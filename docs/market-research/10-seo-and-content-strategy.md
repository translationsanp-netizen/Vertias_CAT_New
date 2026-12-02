# 10 — SEO and content strategy

## 0. A necessary disclosure before any keyword claim

**This research had no access to keyword volume, difficulty or CPC data.** No Ahrefs, Semrush, Google Keyword Planner
or Search Console data was available, and no such figures appear anywhere in this document.

Every "priority" below is a **qualitative judgement** based on:

- observed **search intent** (what a page would have to answer);
- observed **competitive content coverage** (whether incumbents publish on the topic — read from live sites);
- **fit with verified capability** (`04`), because a page ranking for a capability VeritasCAT cannot deliver is a
  liability, not an asset.

**If the owner wants volume-based prioritisation, that is a follow-up task requiring a keyword tool. Do not
retrofit invented numbers onto this document.**

Also note: **indexing is currently disabled** (Phase 26/27, fail-closed). Nothing in this document has any effect
until the indexing decision in `12` is taken.

---

## 1. The SEO situation, honestly

| Factor | Assessment |
|---|---|
| Domain authority | New/near-zero. Cannot compete on head terms for years. |
| Content existing | 14 pages, no blog, no resources. |
| Competitive content | Phrase, memoQ, Crowdin and Lokalise all run substantial blogs and comparison content. |
| Realistic strategy | **Long-tail, high-intent, mechanism-specific.** Not head terms. |
| Realistic timeframe | 12–24 months for meaningful organic contribution, if content is consistent. |
| Better near-term use of the site | Being **sent to people** after an introduction (§7 below). |

**The strategic conclusion that matters**: SEO should be treated as a **slow, compounding asset** for this product, not
a channel. The head terms ("translation management system", "CAT tool") are owned by vendors with 20 years of domain
history and thousands of backlinks. Attempting them now is spending effort to lose.

---

## 2. Topic clusters — judged by intent, not volume

### Cluster A — High-intent, mechanism-specific *(highest priority: low competition, exact capability match)*

These are searched by people who already know the problem and are looking for a specific mechanism. Competition is
low because no incumbent markets on these mechanisms.

| Topic | Intent | VeritasCAT page | Why it fits |
|---|---|---|---|
| **translation delivery verification** | Transactional-evaluative | `/platform/verifiable-delivery` | D1–D3 implemented; nobody else markets on it |
| **signed delivery attestation** | Same | `/platform/verifiable-delivery` | Same |
| **translation audit trail** | Evaluative | `/platform/verifiable-delivery`, `/security` | Real, honest |
| **MQM translation quality framework** | Informational→evaluative | `/platform/linguistic-quality` | P6 implemented |
| **MQM scoring / weighted error categories** | Informational | Article + page | Genuine expertise available |
| **inter-rater agreement / Cohen's kappa in translation QA** | Informational, expert | Article | Almost no commercial content exists; strong authority play |
| **reviewer calibration translation** | Informational | Article + page | P6 `calibrate_against_reference` |
| **translation SLA tracking / business calendars** | Transactional | `/platform/operational-control` | O2/O3 implemented |
| **SCIM provisioning translation platform** | Transactional-technical | `/platform/api` | C2 implemented |
| **translation webhooks** | Technical | `/platform/api` | C4 implemented |

### Cluster B — Category and product terms *(medium competition, necessary for credibility)*

| Topic | Reality check |
|---|---|
| enterprise CAT tool | Contested by Trados/RWS with huge authority. Target the long tail, not the head. |
| translation management system | Extremely contested. |
| translation management software for LSPs | **More winnable** — narrower, matches the primary segment. |
| CAT tool with quality management | Winnable combination; matches the differentiator. |
| translation memory software | Contested and *low-intent* (often free-tool seekers — Matecat wins it). |
| terminology management software | Medium; matches capability but is not differentiating. |
| translation project management | Contested. |
| institutional translation management | **Near-vacant**. Matches positioning exactly. |
| government translation workflow | Low volume, high value, near-vacant. |

### Cluster C — Educational *(authority building; 12–24 month payoff)*

| Topic | Note |
|---|---|
| What is MQM? | The canonical explainer; incumbent content is thin |
| How to prove translation quality to a client | Directly matches the buyer's job |
| Error categories and severity in translation QA | Genuine expertise |
| How to run a reviewer calibration session | Very scarce; strong link magnet |
| Why "AI quality scores" are not evidence | Opinionated, defensible, and on-brand — must be argued without naming competitors |
| Translation SLA modelling with working calendars | Unique; matches O3 |

### Cluster D — Comparison *(high intent, high risk)*

| Topic | Decision |
|---|---|
| "Trados alternative", "memoQ alternative" | **Do not build now.** No customer base, no review presence; these pages compete on brand trust VeritasCAT lacks, and thin comparison pages read as spam. |
| "MQM tools compared" | Acceptable later, factual only. |
| Named-competitor superiority claims | **Never** (`05` §12, `09` §9). |

---

## 3. Page-to-keyword mapping (primary routes only)

| Page | Primary intent targeted | Supporting terms |
|---|---|---|
| `/home` | Brand + category definition | language operations platform, translation quality evidence |
| `/platform` | "what is a translation management platform" | CAT TMS platform architecture |
| `/platform/translation-production` | "browser CAT tool", "XLIFF editor" | SDLXLIFF editor, MQXLIFF editor, tag protection |
| `/platform/linguistic-quality` | "MQM translation quality" | MQM scoring, adjudication, reviewer calibration, kappa |
| `/platform/operational-control` | "translation SLA", "translation workflow management" | business calendars, escalation, assignment |
| `/platform/verifiable-delivery` | "translation delivery verification" | signed attestation, audit trail, public key |
| `/platform/reporting` | "translation reporting dashboard" | localization analytics, client reporting |
| `/platform/api` | "translation API", "translation webhooks" | SCIM, API scopes, idempotency |
| `/solutions/lsp` | "translation management for LSPs" | agency CAT tool, LSP software |
| `/solutions/institutional` | "institutional translation management" | government translation workflow, legal translation QA |
| `/evidence` | brand-defining, not ranked | capability register, security posture |
| `/security` | "translation platform security" | SSO, SCIM, tenant isolation, audit |

---

## 4. Content plan — first six articles (ordered by authority-per-effort)

Each is chosen because it can only be written by someone who has built the thing — which is VeritasCAT's only genuine
content advantage.

| # | Title | Why it earns links | Effort |
|---|---|---|---|
| 1 | **"How to prove a translation was done to standard"** | Answers the buyer's exact question; no competitor answers it | M |
| 2 | **"MQM in practice: frameworks, severity, and adjudication"** | Canonical explainer; the market's content is thin | M |
| 3 | **"Reviewer calibration: measuring agreement with Cohen's κ"** | Almost no commercial content exists anywhere | M |
| 4 | **"Why an AI quality score is not evidence"** | Opinionated, quotable, on-brand | S |
| 5 | **"Modelling translation SLAs in working time"** | Unique; only possible with O3 built | S |
| 6 | **"Verifying a signed delivery: a step-by-step procedure"** | The differentiation made concrete and reproducible | S |

**Publication rule**: no article may promise a capability the register marks C/D/E. Article 4 in particular must
criticise the *idea* of score-only quality, never a named vendor.

---

## 5. Internal linking structure

```
/home
 ├── /platform ──── pillars ──── /platform/{production, quality, control, delivery, reporting, api}
 │                     │                    └── cross-links to adjacent pillar + /evidence
 ├── /solutions ──── /solutions/{lsp, institutional} ── all four pillars + trust pages
 ├── /evidence ──── /security ── /platform/delivery ── /platform/api
 └── /about ──── /contact
```

Rules:
1. Every pillar page links to **one** adjacent pillar (forming a reading chain), its segment page, and `/evidence`.
2. Every segment page links to **all four** pillars and **both** trust pages.
3. `/evidence` links to every pillar — it is the hub.
4. No orphan pages; no page reachable only from the footer.
5. Anchor text is descriptive and specific ("how delivery verification works"), never "learn more".

---

## 6. Technical SEO requirements

Already satisfied by Phase 26/27 and must not regress:

| Requirement | Status |
|---|---|
| Prerendered HTML for all public routes (no JS required to read content) | Done (14 pages) |
| One `<title>`, one description, one robots directive, one canonical per page | Done and tested |
| Real 404 (`404.html`, HTTP 404) | Done |
| `sitemap.xml` generated from the route inventory | Done (when an origin is configured) |
| Fail-closed indexing (`VITE_PUBLIC_SITE_ORIGIN` + `ALLOW_INDEXING`) | Done |
| 404 never indexable, even when indexing is on | Done |
| Semantic headings, landmarks, skip link | Done |
| Mobile performance (231 kB public JS after Phase 27) | Done |

**New requirements for the redesigned pages:**

| Requirement | Note |
|---|---|
| Structured data (`Organization`, `SoftwareApplication`) | Only once the organisation facts are owner-approved; **do not invent `sameAs`, addresses or founding dates** |
| Descriptive URLs | The IA in `06` uses readable paths; keep them stable |
| No keyword-stuffed headings | Institutional tone forbids it anyway |
| Article schema on content | Only for real published articles |

**Explicitly not recommended**: programmatic SEO ("X vs Y" pages at scale), location pages, or AI-generated filler.
They would rank briefly, damage the credibility positioning, and are contrary to the brand.

---

## 7. What the site is actually for, given all of the above

Restating the conclusion from `09` §7 because it governs this document:

> For the first 12 months, the primary job of the public site is **not** to rank. It is to be the artefact a prospective
> buyer is sent to after an introduction, and to survive being read by the buyer, the PM, the technical lead and
> procurement **without a salesperson present**.

SEO is therefore a **second-order** investment: worth doing properly (technical hygiene is done), worth compounding
slowly (articles 1–6), and not worth optimising the business around until there is a referenceable customer.

**Confidence**: high on the technical requirements and on the *shape* of the clusters (they follow from verified
capability). **Low on predicted traffic for any topic** — no data. Any prioritisation must be revisited with real
keyword and Search Console data after indexing is enabled.
