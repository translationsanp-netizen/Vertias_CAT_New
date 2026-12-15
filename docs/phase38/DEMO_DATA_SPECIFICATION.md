# DEMONSTRATION ORGANISATION — DATA SPECIFICATION

**Deliverable 2 of 6.** Companion to `VERIFIED_CAPABILITY_REGISTER.md`.
Implementation: `backend/app/demo/scenario.py` (data), `backend/app/demo/docx_builder.py`
(fixtures), `backend/scripts/seed_demo.py` (seeder).
Fingerprint of the current dataset: `920567614fd0eae1…` (full SHA-256 in `scenario_fingerprint()`).

---

## 1. Why this dataset, and not a generic one

A demonstration dataset has one job beyond filling screens: **it must make the product's argument
visible without anyone having to explain it.** A lorem-ipsum project shows that text boxes work. It
does not show that a translation memory reduces work, that a termbase constrains a translator, that a
QA gate blocks an approval, or that a delivered package is immutable.

So the dataset is built around **one narrative**: a regulated utility client sends a contract pack for
German translation; a project manager splits it across two linguists; one document is finished,
reviewed and delivered; one is half-translated with open QA findings; one has not been started.

Every screen in the capture plan then has something true to show.

---

## 2. Organisation

| Field | Value |
|---|---|
| Name | **Meridian Language Partners** |
| Slug | `meridian-language-partners` |
| Kind | An independent language services company using VeritasCAT |
| Relationship to VeritasCAT | A *demonstration tenant*. It is not TMU, not ANP, and not a client of either. |

**Why not use TMU as the demo organisation?** Because the demo will be published as screenshots.
Using the real institution's name in fabricated projects would imply that these are real TMU
operations. The demonstration tenant exists to be unmistakably a demonstration.

---

## 3. Identities

Six accounts, one per role, all sharing one demonstration password.

* **The password is deliberately not recorded here, or anywhere else in this repository.** It is
  supplied out of band to whoever runs the seeder and the capture harness: the seeder reads
  `TMU_CAT_DEMO_PASSWORD`, and the capture driver reads `DEMO_PASSWORD`. See `docs/phase38/capture-results.json` for the artifact index and
  `frontend/scripts/capture/capture-all.mjs` for how it is consumed.
* It is generated from unrelated words so it satisfies the platform's own policy, which rejects
  passwords derived from the account, name or organisation (see §8 — this rule was actually enforced
  during build).
* It is a demonstration credential for a throwaway local dataset. It grants nothing anywhere else,
  and it must not be reused for any real account.
* **Deliberately not** the platform's `DEFAULT_DEV_DEMO_PASSWORD`. A demo dataset must not depend on
  a credential a deployment can rotate or refuse at boot.

| Key | Name | Role | Job title | What it exists to show |
|---|---|---|---|---|
| `admin` | Amara Okonkwo | admin | Operations Director | Workspace and role administration, audit surfaces |
| `pm` | Jonas Weber | pm | Localization Project Manager | The account used for most tours; owns both projects |
| `translator` | Layla Haddad | translator | Senior Legal & Technical Translator | The translation workspace in a working state |
| `translator2` | Sebastian Vogel | translator | Technical Translator | A second linguist, so assignment views show real division of work |
| `reviewer` | Priya Raman | reviewer | Lead Linguistic Reviewer | Review actions, approval, adjudication |
| `client` | Helen Marsh | client | Procurement Lead, Northbridge Utilities | The client portal boundary and delivery acknowledgement |

All addresses use `*.example` / `*.example` domains reserved by RFC 2606 and can never resolve to a
real mailbox. Names are drawn from several regions so the dataset does not read as a single national
case study, and none corresponds to a real person.

---

## 4. Projects

| Key | Name | Client | Domain | Pair | Due | Purpose |
|---|---|---|---|---|---|---|
| `northbridge` | Northbridge Utilities — Regulatory Documentation 2026 | Northbridge Utilities plc | energy | en → de | +12 d | The primary demonstrator: three workflow states in one project |
| `atteridge` | Atteridge & Vale — Framework Tender Pack | Atteridge & Vale LLP | legal | en → de | +3 d | A second, late-stage project showing a different translator assignment |

`northbridge` is the project every screenshot uses. `atteridge` exists so that the project list, the
PM dashboard and the "my work" queue are not single-row tables.

---

## 5. Documents

Four `.docx` files, generated as spec-valid OOXML with headings, a header, and a footer containing a
protected `PAGE` field — because the importer's handling of those is part of what the demo shows.

| File | Project | Segments | Words | Translation | Review | Workflow state |
|---|---|---|---|---|---|---|
| `Northbridge_Connection_Agreement_v3.docx` | northbridge | 25 | 184 | **100 %** | **100 %** | Reviewed, approved |
| `Metering_Device_Installation_Manual_extract.docx` | northbridge | 17 | 106 | **65 %** | **35 %** | In progress, open QA |
| `Schedule_A_Services_and_Deliverables.docx` | northbridge | 15 | 82 | **0 %** | 0 % | Untouched |
| `Framework_Tender_Notice_2026.docx` | atteridge | 17 | 85 | **100 %** | 90 % | Delivered and acknowledged |

**Totals: 4 documents, 74 segments, 457 words.**

This distribution is the whole design. On a single project screen a viewer sees:

- a document at 100 % with a completed review;
- a document mid-flight with a partially approved target;
- a document at 0 % that visibly needs the pre-translation feature;
- and, in the other project, a document that has already been delivered and locked.

### 5.1 Content

Real commercial and technical prose, written for this dataset:

- **Connection agreement** — parties, scope, service connection point, scheduled interruption, term
  and termination, confidentiality, governing law. The clauses are deliberately ordinary so that the
  terminology below has something genuine to constrain.
- **Installation manual** — pre-installation checks, wiring, torque values, safety notice,
  commissioning. Technical register, different from the legal register.
- **Schedule A** — deliverables, milestones, acceptance. Short-clause structure.
- **Tender notice** — contracting authority, scope, submission, award.

### 5.2 Target text

German renderings are generated mechanically from a fixed list of eight sentences, with the source
truncated into a bracketed suffix. **This is deliberate and must be disclosed:**

> The target column exists so the workspace has content. It is not an example of translation
> quality, it is not reviewed prose, and no screenshot may be captioned in a way that implies a
> quality result.

---

## 6. Translation memory and terminology

### Translation memory

**"Meridian EN→DE Master (Commercial)"** — en → de, writable, **57 approved entries**.

Contents are ordinary contract sentences in both languages, plus one deliberate near-match pair:

| Source | Target |
|---|---|
| The Supplier shall notify the Client without undue delay. | Der Lieferant unterrichtet den Kunden unverzüglich. |
| The Supplier shall notify the Client without undue delay of any defect. | Der Lieferant unterrichtet den Kunden unverzüglich über jeden Mangel. |

The near-match exists so a fuzzy candidate can be shown legitimately, rather than a screenshot
captioned "fuzzy match" over an exact one.

### Terminology

**"Northbridge Utilities — Approved Terminology"** — 6 concepts, 13 terms.

| Concept (en) | German | Status | Domain |
|---|---|---|---|
| service connection point | Hausanschlusspunkt | preferred | energy |
| scheduled interruption | geplante Unterbrechung | preferred | energy |
| Client | Auftraggeber | preferred | legal |
| Supplier | Auftragnehmer | preferred | legal |
| metering device | Messeinrichtung | preferred | metrology |
| amendment agreement | Änderungsvereinbarung / **Nachtragsvereinbarung** | preferred / **admitted** | legal |

The last row carries a second, admitted variant — so the termbase shows that terminology
management can record a permitted alternative, not only a single approved string. Every term pair
below is one a translator would genuinely need to fix before starting, which is what makes the
in-editor term display meaningful.

---

## 7. Activity generated by seeding

The seeder creates activity by *performing* it, not by writing rows:

| Artefact | Count | How it arises |
|---|---|---|
| Segments | 74 | DOCX ingestion |
| Segment revisions | ~99 | One per target write |
| QA findings | 31 | A real `qa/run` per document |
| Segment comments | 1 | A reviewer comment |
| Review decisions | 1 | The formal approval required before delivery |
| Delivery packages | 1 | Assembled, ready, delivered |
| Artifacts | 9 | Source, export, manifest, package, attestation |
| Audit events | 88 | Emitted by the platform as the seeder works |

---

## 8. Safety properties, and how each is enforced

| Property | Mechanism |
|---|---|
| **Never touches staging or production** | The seeder calls `settings.is_hardened_environment()` and **refuses to run** if the environment is `staging` or `production`. |
| **Never writes to a shared database by accident** | Non-SQLite targets require an explicit `--allow-non-sqlite` flag. |
| **Never reads TMU operational data** | The seeder only *writes*; it reads nothing from any pre-existing database. Its one direct table read is a lookup for idempotency. |
| **No real customer data** | Every name, company and reference is invented in `scenario.py`. There is no import path from operational data. |
| **No personal information** | Reserved example domains; invented names; no phone numbers, addresses or identifiers. |
| **Deterministic** | No `random`, no clock-dependent data in the scenario module. `scenario_fingerprint()` is asserted stable by test. |
| **Idempotent** | A second run reuses the organisation, users, projects, documents, TM, termbase and package, and reports **0 failures**. Verified three consecutive times. |
| **Reproducible** | Two independent fresh seeds produced **identical row counts** (11 users / 2 projects / 4 documents / 74 segments / 57 TM entries / 6 concepts / 31 QA findings / 1 package). |
| **Signing key is disposable** | A fresh Ed25519 seed is generated per run. It is explicitly not a real signing authority; the issuer string says "Demonstration Delivery Authority". |

### Direct database writes — full disclosure

The seeder performs **exactly one** direct database operation: creating the demonstration
*organisation* row and its first *admin* user. This is unavoidable — the public API has no
"create organisation" endpoint, by design, because tenancy is provisioned rather than self-served.

Every other object — the five remaining users, both projects, all four documents, all 57 TM entries,
all 6 concepts, all 74 segment translations, every QA run, the review decisions, the delivery
package, its signature and the acknowledgement — is created through **real HTTP requests against the
public API**. The consequence is that the demonstration dataset cannot contain a state the
application could not otherwise produce.

---

## 9. What the dataset does *not* contain, on purpose

- **No fabricated quality score.** No MQM evaluation is seeded, because inventing a score would be a
  fabricated product result.
- **No fabricated performance metrics.** No uptime, no throughput figures.
- **No customer logos or testimonials.**
- **No real client names** — "Northbridge Utilities" and "Atteridge & Vale" are invented.
- **No claims of certification** anywhere in the data.

---

## 10. Reproducing it

```bash
cd backend

# Throwaway database in /tmp, signed attestations enabled automatically
export TMU_CAT_DEMO_PASSWORD='<generated passphrase, at least 15 characters>'
python scripts/seed_demo.py --db sqlite:////tmp/demo/demo.db --storage /tmp/demo/storage

# Clean rebuild
python scripts/seed_demo.py --db sqlite:////tmp/demo/demo.db --storage /tmp/demo/storage --reset

# Machine-readable summary (ids + accounts)
python scripts/seed_demo.py --json
```

Expected output: **54 steps, 0 warned, 0 failed**.

Accounts are printed at the end of every run. **The password is not printed** — it comes from
`TMU_CAT_DEMO_PASSWORD`, and echoing it would put a working credential into terminal scrollback and
CI logs.

---

## 11. Tests protecting this specification

| Test file | Tests | What it locks down |
|---|---|---|
| `backend/tests/unit/test_phase38_demo_scenario.py` | 70 | Fingerprint stability, reserved domains, role coverage, password policy compliance, project/document integrity, coverage semantics, terminology well-formedness |
| `backend/tests/integration/test_phase38_demo_seed.py` | 21 | That the *seeded result* is usable: every role signs in, all three workflow states co-exist, the translator's queue is non-empty, QA findings exist, the attestation is issued, signed and byte-stable, and the client boundary holds |

**73 tests, all passing.**
