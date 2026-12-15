"""Phase 38 — deterministic demonstration organisation scenario.

This module is the **single source of truth** for the demonstrator dataset that
appears in product screenshots, recordings and tours. It deliberately contains
*only* data: no database access, no FastAPI imports and no side effects, so it
can be asserted against in unit tests without booting the application.

Design rules (see ``docs/phase38/DEMO_DATA_SPECIFICATION.md``):

1. **Fictional and non-attributable.** Every organisation, person, address and
   reference number here is invented. None corresponds to a real TMU client,
   employee or counterparty. Names are drawn from several regions so the dataset
   does not read as a single national case study.
2. **Deterministic.** No ``random``, no clock reads, no UUID generation at import
   time. Identifiers that the platform generates are recorded after the fact by
   the seeder; identifiers that this module controls are literal strings.
3. **Realistic.** Domain is cross-border commercial and administrative
   translation, the platform's actual workload, not a generic lorem-ipsum demo.
4. **Translateable.** Source strings are ordinary English business prose with
   terminology that a termbase record can genuinely constrain, so the demo shows
   term enforcement doing real work rather than showing a static picture.
"""

from __future__ import annotations

from dataclasses import dataclass, field

# ---------------------------------------------------------------------------
# Organisation and identities
# ---------------------------------------------------------------------------

DEMO_ORG_SLUG = "meridian-language-partners"
DEMO_ORG_NAME = "Meridian Language Partners"

#: Environment variable that supplies the shared password for every demonstrator account.
#:
#: The value is deliberately **never** stored in the repository. A demonstration tenant is
#: seeded on a developer machine and torn down; publishing its credential would put a working
#: login for the seeded accounts into version control forever, which is exactly the habit that
#: leaks real ones later. Operators supply it out of band:
#:
#:     export TMU_CAT_DEMO_PASSWORD='<generated passphrase>'
#:
#: Deliberately not the platform's own dev-bootstrap password either: the demo dataset must
#: never rely on a credential that a deployment might rotate or reject.
DEMO_PASSWORD_ENV = "TMU_CAT_DEMO_PASSWORD"


def demo_password() -> str:
    """Return the shared demonstration password, or fail loudly.

    Fails closed rather than falling back to a default. A guessed default would seed a tenant
    with a credential the operator does not know, and would reintroduce the committed secret
    this function exists to prevent.
    """
    import os

    value = (os.environ.get(DEMO_PASSWORD_ENV) or "").strip()
    if not value:
        raise RuntimeError(
            f"{DEMO_PASSWORD_ENV} is not set. The demonstration seeder needs a shared password "
            "for its fictional accounts and will not invent one. Generate a passphrase of at "
            "least 15 characters that is unrelated to any account name, display name or "
            f"organisation, export it as {DEMO_PASSWORD_ENV}, and re-run."
        )
    return value


@dataclass(frozen=True)
class DemoUser:
    key: str
    email: str
    display_name: str
    role: str
    job_title: str
    purpose: str


DEMO_USERS: tuple[DemoUser, ...] = (
    DemoUser(
        key="admin",
        email="amara.okonkwo@meridian-demo.example",
        display_name="Amara Okonkwo",
        role="admin",
        job_title="Operations Director",
        purpose="Shows workspace administration, role policy and audit surfaces.",
    ),
    DemoUser(
        key="pm",
        email="jonas.weber@meridian-demo.example",
        display_name="Jonas Weber",
        role="pm",
        job_title="Localization Project Manager",
        purpose="Owns the demonstrator projects; the account used for most tours.",
    ),
    DemoUser(
        key="translator",
        email="layla.haddad@meridian-demo.example",
        display_name="Layla Haddad",
        role="translator",
        job_title="Senior Legal & Technical Translator",
        purpose="Shows the translation workspace in a working state.",
    ),
    DemoUser(
        key="translator2",
        email="sebastian.vogel@meridian-demo.example",
        display_name="Sebastian Vogel",
        role="translator",
        job_title="Technical Translator",
        purpose="Second linguist, so assignment views show a real division of work.",
    ),
    DemoUser(
        key="reviewer",
        email="priya.raman@meridian-demo.example",
        display_name="Priya Raman",
        role="reviewer",
        job_title="Lead Linguistic Reviewer",
        purpose="Shows review actions, adjudication and approval.",
    ),
    DemoUser(
        key="client",
        email="client.contact@northbridge-demo.example",
        display_name="Helen Marsh",
        role="client",
        job_title="Procurement Lead, Northbridge Utilities",
        purpose="Shows the client portal boundary and delivery acknowledgement.",
    ),
)


# ---------------------------------------------------------------------------
# Translation memories and terminology
# ---------------------------------------------------------------------------

DEMO_TM = {
    "name": "Meridian EN→DE Master (Commercial)",
    "description": "Approved commercial register, English to German.",
    "source_locale": "en",
    "target_locale": "de",
}

DEMO_TM_ENTRIES: tuple[tuple[str, str], ...] = (
    ("This Agreement shall enter into force on the date of signature.", "Diese Vereinbarung tritt am Tag der Unterzeichnung in Kraft."),
    ("The Supplier shall notify the Client without undue delay.", "Der Lieferant unterrichtet den Kunden unverzüglich."),
    ("Confidential Information", "Vertrauliche Informationen"),
    ("Force Majeure", "Höhere Gewalt"),
    ("Governing Law", "Anwendbares Recht"),
    ("The parties agree as follows:", "Die Parteien vereinbaren Folgendes:"),
    ("Delivery shall take place within thirty (30) calendar days.", "Die Lieferung erfolgt innerhalb von dreißig (30) Kalendertagen."),
    ("Place of Performance", "Erfüllungsort"),
    ("Written form", "Schriftform"),
    ("Termination for cause", "Kündigung aus wichtigem Grund"),
    # A near-match pair so the workspace can legitimately show a fuzzy candidate.
    ("The Supplier shall notify the Client without undue delay of any defect.", "Der Lieferant unterrichtet den Kunden unverzüglich über jeden Mangel."),
)

DEMO_TERMBASE = {
    "name": "Northbridge Utilities — Approved Terminology",
    "description": "Client-approved terms, English to German. Enforced in the editor.",
}

DEMO_TERM_CONCEPTS: tuple[dict, ...] = (
    {
        "domain": "energy",
        "definition": "The physical connection point through which a customer receives electricity.",
        "terms": (
            ("en", "service connection point", "preferred"),
            ("de", "Hausanschlusspunkt", "preferred"),
        ),
    },
    {
        "domain": "energy",
        "definition": "A planned interruption of supply agreed with the customer in advance.",
        "terms": (
            ("en", "scheduled interruption", "preferred"),
            ("de", "geplante Unterbrechung", "preferred"),
        ),
    },
    {
        "domain": "legal",
        "definition": "The party commissioning the work under the agreement.",
        "terms": (
            ("en", "Client", "preferred"),
            ("de", "Auftraggeber", "preferred"),
        ),
    },
    {
        "domain": "legal",
        "definition": "The party performing the work under the agreement.",
        "terms": (
            ("en", "Supplier", "preferred"),
            ("de", "Auftragnehmer", "preferred"),
        ),
    },
    {
        "domain": "metrology",
        "definition": "A device that records consumption for billing purposes.",
        "terms": (
            ("en", "metering device", "preferred"),
            ("de", "Messeinrichtung", "preferred"),
        ),
    },
    {
        "domain": "legal",
        "definition": "The document that records agreed changes to a contract.",
        "terms": (
            ("en", "amendment agreement", "preferred"),
            ("de", "Änderungsvereinbarung", "preferred"),
            ("de", "Nachtragsvereinbarung", "admitted"),
        ),
    },
)


# ---------------------------------------------------------------------------
# Documents
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class DemoParagraph:
    style: str  # "title" | "heading1" | "heading2" | "body" | "numbered"
    text: str
    #: German rendering of ``text``. Present so the workspace shows a target that
    #: actually corresponds to its source. These are written for the demonstration and
    #: are not presented anywhere as an example of translation quality.
    target: str = ""


@dataclass(frozen=True)
class DemoDocument:
    filename: str
    project_key: str
    paragraphs: tuple[DemoParagraph, ...]
    #: Fraction of segments the seeder leaves translated (0.0–1.0). Drives the
    #: progress bars so different documents show different workflow stages.
    translation_coverage: float
    #: Fraction of translated segments that receive a reviewer approval.
    review_coverage: float
    notes: str = ""


DEMO_DOC_UTILITY_AGREEMENT = DemoDocument(
    filename="Northbridge_Connection_Agreement_v3.docx",
    project_key="northbridge",
    translation_coverage=1.0,
    review_coverage=1.0,
    paragraphs=(
        DemoParagraph("title", "Electricity Service Connection Agreement",
                      "Vereinbarung über den Netzanschluss für Elektrizität"),
        DemoParagraph("heading1", "1. Parties", "1. Vertragsparteien"),
        DemoParagraph(
            "body",
            "This Agreement is concluded between Northbridge Utilities plc, a public utility "
            "registered in the United Kingdom (the Client), and Meridian Language Partners "
            "(the Supplier).",
            "Diese Vereinbarung wird zwischen der Northbridge Utilities plc, einem im "
            "Vereinigten Königreich eingetragenen Versorgungsunternehmen (der Auftraggeber), "
            "und Meridian Language Partners (der Auftragnehmer) geschlossen.",
        ),
        DemoParagraph("heading1", "2. Scope of Services", "2. Leistungsumfang"),
        DemoParagraph(
            "body",
            "The Supplier shall provide translation, terminology management and linguistic "
            "review services for the documents listed in Schedule A.",
            "Der Auftragnehmer erbringt Übersetzungs-, Terminologieverwaltungs- und "
            "linguistische Prüfleistungen für die in Anlage A aufgeführten Dokumente.",
        ),
        DemoParagraph(
            "body",
            "The Supplier shall notify the Client without undue delay of any defect discovered "
            "in a delivered document.",
            "Der Auftragnehmer unterrichtet den Auftraggeber unverzüglich über jeden Mangel, "
            "der in einem gelieferten Dokument festgestellt wird.",
        ),
        DemoParagraph("heading2", "2.1 Service connection point", "2.1 Hausanschlusspunkt"),
        DemoParagraph(
            "body",
            "The service connection point is the physical location at which electricity is "
            "supplied to the premises.",
            "Der Hausanschlusspunkt ist die physische Stelle, an der das Grundstück mit "
            "Elektrizität versorgt wird.",
        ),
        DemoParagraph("heading2", "2.2 Scheduled interruption", "2.2 Geplante Unterbrechung"),
        DemoParagraph(
            "body",
            "A scheduled interruption must be announced to the affected customer at least "
            "ten working days in advance.",
            "Eine geplante Unterbrechung ist dem betroffenen Kunden mindestens zehn "
            "Werktage im Voraus anzukündigen.",
        ),
        DemoParagraph("heading1", "3. Term and Termination", "3. Laufzeit und Kündigung"),
        DemoParagraph("body", "This Agreement shall enter into force on the date of signature.",
                      "Diese Vereinbarung tritt am Tag der Unterzeichnung in Kraft."),
        DemoParagraph("body", "Termination for cause remains unaffected by the notice period.",
                      "Die Kündigung aus wichtigem Grund bleibt von der Kündigungsfrist unberührt."),
        DemoParagraph("heading1", "4. Confidentiality", "4. Vertraulichkeit"),
        DemoParagraph(
            "body",
            "Confidential Information disclosed under this Agreement must be protected for a "
            "period of five years after termination.",
            "Vertrauliche Informationen, die nach dieser Vereinbarung offengelegt werden, sind "
            "für einen Zeitraum von fünf Jahren nach der Beendigung zu schützen.",
        ),
        DemoParagraph("heading1", "5. Governing Law", "5. Anwendbares Recht"),
        DemoParagraph("body", "Governing Law is the law of England and Wales.",
                      "Anwendbares Recht ist das Recht von England und Wales."),
        DemoParagraph("body", "Place of Performance is the registered office of the Client.",
                      "Erfüllungsort ist der Sitz des Auftraggebers."),
    ),
)


DEMO_DOC_METERING_MANUAL = DemoDocument(
    filename="Metering_Device_Installation_Manual_extract.docx",
    project_key="northbridge",
    translation_coverage=0.65,
    review_coverage=0.35,
    notes="Mid-flight document: translator in progress, partial review.",
    paragraphs=(
        DemoParagraph("title", "Metering Device Installation Manual",
                      "Montageanleitung für Messeinrichtungen"),
        DemoParagraph("heading1", "1. Before Installation", "1. Vor der Montage"),
        DemoParagraph(
            "body",
            "Verify that the metering device matches the specification stated on the delivery note.",
            "Prüfen Sie, ob die Messeinrichtung der im Lieferschein angegebenen Spezifikation entspricht.",
        ),
        DemoParagraph(
            "body",
            "Isolate the service connection point before opening the terminal cover.",
            "Trennen Sie den Hausanschlusspunkt, bevor Sie die Klemmenabdeckung öffnen.",
        ),
        DemoParagraph("heading1", "2. Wiring", "2. Verdrahtung"),
        DemoParagraph("body", "The Supplier shall use only approved cable glands for outdoor installations.",
                      "Für Außeninstallationen sind ausschließlich zugelassene Kabelverschraubungen zu verwenden."),
        DemoParagraph(
            "body",
            "Torque the terminal screws to the value printed inside the housing lid.",
            "Ziehen Sie die Klemmschrauben mit dem auf der Innenseite des Gehäusedeckels angegebenen Drehmoment an.",
        ),
        DemoParagraph("heading2", "2.1 Safety notice", "2.1 Sicherheitshinweis"),
        DemoParagraph(
            "body",
            "Work on live conductors is permitted only by authorised personnel wearing "
            "protective equipment.",
            "Arbeiten an spannungsführenden Leitern sind nur autorisiertem Personal in "
            "Schutzausrüstung gestattet.",
        ),
        DemoParagraph("heading1", "3. Commissioning", "3. Inbetriebnahme"),
        DemoParagraph("body", "Record the meter reading and the installation date in the commissioning log.",
                      "Tragen Sie den Zählerstand und das Montagedatum in das Inbetriebnahmeprotokoll ein."),
        DemoParagraph(
            "body",
            "Any deviation from this manual must be documented in an amendment agreement.",
            "Jede Abweichung von dieser Anleitung ist in einer Änderungsvereinbarung zu dokumentieren.",
        ),
    ),
)


DEMO_DOC_SCHEDULE = DemoDocument(
    filename="Schedule_A_Services_and_Deliverables.docx",
    project_key="northbridge",
    translation_coverage=0.0,
    review_coverage=0.0,
    notes="Untouched document: shows the untranslated state and the pre-translation offer.",
    paragraphs=(
        DemoParagraph("title", "Schedule A — Services and Deliverables",
                      "Anlage A — Leistungen und Liefergegenstände"),
        DemoParagraph("heading1", "1. Deliverables", "1. Liefergegenstände"),
        DemoParagraph("body", "The Supplier shall deliver translated documents in the agreed target formats.",
                      "Der Auftragnehmer liefert die übersetzten Dokumente in den vereinbarten Zielformaten."),
        DemoParagraph("body", "Delivery shall take place within thirty (30) calendar days of receipt.",
                      "Die Lieferung erfolgt innerhalb von dreißig (30) Kalendertagen nach Eingang."),
        DemoParagraph("heading1", "2. Milestones", "2. Meilensteine"),
        DemoParagraph("body", "Milestone one covers the translation of all customer-facing notices.",
                      "Meilenstein eins umfasst die Übersetzung aller kundenorientierten Mitteilungen."),
        DemoParagraph("body", "Milestone two covers the technical documentation set.",
                      "Meilenstein zwei umfasst die technische Dokumentation."),
        DemoParagraph("heading1", "3. Acceptance", "3. Abnahme"),
        DemoParagraph(
            "body",
            "The Client shall confirm acceptance in writing within ten working days of delivery.",
            "Der Auftraggeber bestätigt die Abnahme innerhalb von zehn Werktagen nach der "
            "Lieferung schriftlich.",
        ),
        DemoParagraph("body", "Written form is required for any amendment to this Schedule.",
                      "Änderungen dieser Anlage bedürfen der Schriftform."),
    ),
)


DEMO_DOC_TENDER = DemoDocument(
    filename="Framework_Tender_Notice_2026.docx",
    project_key="atteridge",
    translation_coverage=1.0,
    review_coverage=0.9,
    notes="Second project: a delivered package that has already been acknowledged.",
    paragraphs=(
        DemoParagraph("title", "Framework Tender Notice 2026",
                      "Bekanntmachung des Rahmenvertrags 2026"),
        DemoParagraph("heading1", "1. Contracting Authority", "1. Öffentlicher Auftraggeber"),
        DemoParagraph(
            "body",
            "The contracting authority invites tenders for the provision of language services.",
            "Der öffentliche Auftraggeber lädt zur Angebotsabgabe für die Erbringung von "
            "Sprachdienstleistungen ein.",
        ),
        DemoParagraph("heading1", "2. Scope", "2. Umfang"),
        DemoParagraph("body", "The framework covers translation and review of administrative documents.",
                      "Der Rahmenvertrag umfasst Übersetzung und Prüfung von Verwaltungsdokumenten."),
        DemoParagraph("body", "The Supplier shall comply with the terms set out in this notice.",
                      "Der Auftragnehmer hat die in dieser Bekanntmachung festgelegten Bedingungen einzuhalten."),
        DemoParagraph("heading1", "3. Submission", "3. Einreichung"),
        DemoParagraph("body", "Tenders must be submitted in writing before the stated deadline.",
                      "Angebote sind schriftlich vor der genannten Frist einzureichen."),
        DemoParagraph("body", "Force Majeure provisions apply as set out in the standard conditions.",
                      "Die Regelungen zur höheren Gewalt gelten gemäß den Standardbedingungen."),
        DemoParagraph("heading1", "4. Award", "4. Zuschlag"),
        DemoParagraph("body", "The contracting authority reserves the right not to award the framework.",
                      "Der öffentliche Auftraggeber behält sich das Recht vor, den Rahmenvertrag nicht zu erteilen."),
    ),
)


DEMO_DOCUMENTS: tuple[DemoDocument, ...] = (
    DEMO_DOC_UTILITY_AGREEMENT,
    DEMO_DOC_METERING_MANUAL,
    DEMO_DOC_SCHEDULE,
    DEMO_DOC_TENDER,
)


# ---------------------------------------------------------------------------
# Projects
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class DemoProject:
    key: str
    name: str
    description: str
    client_name: str
    domain: str
    source_locale: str
    target_locale: str
    pm: str
    translator: str
    reviewer: str
    due_in_days: int
    purpose: str


DEMO_PROJECTS: tuple[DemoProject, ...] = (
    DemoProject(
        key="northbridge",
        name="Northbridge Utilities — Regulatory Documentation 2026",
        description=(
            "Translation of connection agreements, installation manuals and service schedules "
            "for a regulated utility."
        ),
        client_name="Northbridge Utilities plc",
        domain="energy",
        source_locale="en",
        target_locale="de",
        pm="pm",
        translator="translator",
        reviewer="reviewer",
        due_in_days=12,
        purpose=(
            "The primary demonstrator project: one completed document, one in progress, "
            "one untouched, so a single screen shows three workflow states."
        ),
    ),
    DemoProject(
        key="atteridge",
        name="Atteridge & Vale — Framework Tender Pack",
        description="Tender documentation and award notices for a public procurement framework.",
        client_name="Atteridge & Vale LLP",
        domain="legal",
        source_locale="en",
        target_locale="de",
        pm="pm",
        translator="translator2",
        reviewer="reviewer",
        due_in_days=3,
        purpose="A second project in a late stage, showing assignment of a different translator.",
    ),
)


# ---------------------------------------------------------------------------
# Derived helpers — used by the seeder and asserted by tests
# ---------------------------------------------------------------------------


def documents_for(project_key: str) -> tuple[DemoDocument, ...]:
    return tuple(d for d in DEMO_DOCUMENTS if d.project_key == project_key)


def user_by_key(key: str) -> DemoUser:
    for user in DEMO_USERS:
        if user.key == key:
            return user
    raise KeyError(f"Unknown demo user key: {key}")


def project_by_key(key: str) -> DemoProject:
    for project in DEMO_PROJECTS:
        if project.key == key:
            return project
    raise KeyError(f"Unknown demo project key: {key}")


def scenario_fingerprint() -> str:
    """Stable hash of the scenario content, so tests detect unreviewed edits."""
    import hashlib
    import json

    payload = {
        "org": [DEMO_ORG_SLUG, DEMO_ORG_NAME],
        "users": [
            [u.key, u.email, u.display_name, u.role, u.job_title] for u in DEMO_USERS
        ],
        "tm": [DEMO_TM["name"], DEMO_TM["source_locale"], DEMO_TM["target_locale"]],
        "tm_entries": [list(e) for e in DEMO_TM_ENTRIES],
        "termbase": DEMO_TERMBASE["name"],
        "concepts": [
            {"domain": c["domain"], "terms": [list(t) for t in c["terms"]]}
            for c in DEMO_TERM_CONCEPTS
        ],
        "projects": [
            [
                p.key, p.name, p.client_name, p.domain, p.source_locale,
                p.target_locale, p.pm, p.translator, p.reviewer, p.due_in_days,
            ]
            for p in DEMO_PROJECTS
        ],
        "documents": [
            [
                d.filename, d.project_key, d.translation_coverage, d.review_coverage,
                [[p.style, p.text] for p in d.paragraphs],
            ]
            for d in DEMO_DOCUMENTS
        ],
    }
    blob = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()
