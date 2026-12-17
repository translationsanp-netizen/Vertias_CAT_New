import React from "react";
import { PublicLink } from "../PublicShell";
import { CAPTURES, LimitationBlock, type CaptureRecord } from "../product/Evidence";
import { P41Arrow, P41Button, P41Capture, P41CtaBand, P41Eyebrow, P41Faq } from "../phase41/UI";

/**
 * Phase 39 — the capability pages under `/platform`.
 *
 * One template, eight pages, driven by the data below. The template exists to make the hard part
 * mandatory: every page must carry its evidence, its capability rows and a limitation block, so a
 * page cannot be written that sounds confident and shows nothing.
 *
 * Editorial rules, enforced by review rather than by types:
 *
 *   · Every claim in `body` corresponds to something visible in a capture on the same page, or to a
 *     capability-register row with a test behind it.
 *   · A page whose only evidence would be an empty state does not get an image. `/platform/workflow`
 *     is the case in point: process templates and SLA escalation exist, but the demonstration data
 *     does not populate them, so the page carries C03 and says so.
 *   · No page promises a capability the product does not have.
 */

export interface CapabilityPageContent {
  slug: string;
  eyebrow: string;
  title: string;
  lede: string;
  sections: Array<{ heading: string; paragraphs: string[]; capture?: string; note?: string }>;
  rows: Array<{ capability: string; meaning: string; evidence?: string }>;
  /** A second capture shown full-width after the rows. */
  secondary?: { capture: string; note?: string };
  limitations: React.ReactNode[];
  related: Array<{ label: string; to: string }>;
}

export const CAPABILITY_PAGES: CapabilityPageContent[] = [
  {
    slug: "translation-production",
    eyebrow: "Platform · Translation production",
    title: "Translate inside the document, not beside it.",
    lede:
      "Segments carry the document's structure, their own revision history and their review state. Translation memory offers leverage from the same file and from the project's memory, and approved terminology is checked as you work.",
    sections: [
      {
        heading: "Segment-level work with document structure intact",
        paragraphs: [
          "The editor pairs each source segment with its target and keeps the document's own structure around it — paragraph, heading, table cell, footnote. A translated sentence is never detached from where it belongs.",
          "Each segment shows its revision number and whether a reviewer has passed it. An edit creates a new revision rather than overwriting the previous one, so the history of a sentence survives.",
        ],
        capture: "C05",
        note:
          "The German target is paired against its English source. A 101% context match is offered from the same document, and the segment carries a second-revision review badge.",
      },
      {
        heading: "Leverage that is explainable",
        paragraphs: [
          "Translation memory matches are shown with their match percentage and the memory they came from, so a translator can judge a suggestion rather than accept it. Concordance search finds how a term was rendered elsewhere in the project's history.",
          "Fuzzy matches are offered, not applied. Nothing is inserted into a segment without a person choosing to insert it.",
        ],
      },
      {
        heading: "Work is scoped to the person doing it",
        paragraphs: [
          "A translator's queue contains the documents assigned to them, not the organisation's portfolio. Assignment is per project and per document, and a translator cannot write to a document they are not assigned to.",
        ],
        capture: "C06",
      },
    ],
    rows: [
      {
        capability: "Bilingual segment grid",
        meaning:
          "Source and target side by side, with the document's structural context preserved for each segment.",
        evidence: "C05",
      },
      {
        capability: "Per-segment revision history",
        meaning: "An edit produces a new revision; the previous rendering remains attributable.",
        evidence: "C05",
      },
      {
        capability: "Translation memory with match scoring",
        meaning: "Matches are offered with a percentage and their source memory, and applied only on request.",
        evidence: "C05",
      },
      {
        capability: "Terminology checking while translating",
        meaning: "Approved terms are surfaced for the active segment as the translator works.",
        evidence: "C05 · C08",
      },
      {
        capability: "Assignment-scoped work queues",
        meaning: "A translator sees and can write to only the documents assigned to them.",
        evidence: "C06",
      },
      {
        capability: "Twenty-four document formats",
        meaning:
          "DOCX, XLIFF, and a documented set of office and structured formats, with structure and inline tags retained.",
        evidence: "capability register",
      },
    ],
    secondary: { capture: "C08" },
    limitations: [
      "The editor shown is a desktop workspace. It is usable on a tablet; it is not designed for phone-sized screens, and this site does not claim it is.",
      "Machine translation is available as a configured provider, not as an always-on default. No claim is made here about automatic post-editing quality.",
      "The demonstration document is English into German. Arabic, Dari and Pashto support exists in the platform and is described on the language pages rather than evidenced here.",
    ],
    related: [
      { label: "Review and approval", to: "/platform/review" },
      { label: "Translation memory", to: "/platform/translation-memory" },
      { label: "Terminology", to: "/platform/terminology" },
    ],
  },

  {
    slug: "review",
    eyebrow: "Platform · Review and approval",
    title: "Review produces a decision, not a comment.",
    lede:
      "Reviewers work from a queue scoped to their assignments. When they decide, the decision is recorded against the document revision with the reviewer's name, the time and a written basis — and delivery depends on it.",
    sections: [
      {
        heading: "The queue shows the work before you open it",
        paragraphs: [
          "A reviewer sees progress, open quality findings, pending tracked changes and the latest decision for every document in front of them. Opening a document to discover it is not ready is a waste of a reviewer's time, so the queue is designed to make triage possible without opening anything.",
        ],
        capture: "C09",
        note:
          "The highlighted row records an approval by a named reviewer with a written rationale, including that terminology was verified.",
      },
      {
        heading: "A decision is attributed and dated",
        paragraphs: [
          "Approval and rejection are recorded against the specific document revision, with the reviewer's identity and the time. A later edit invalidates the approval rather than silently inheriting it, which is what makes an approval mean something about the text it covers.",
        ],
      },
      {
        heading: "Delivery waits for review",
        paragraphs: [
          "A document that has not been approved cannot be packaged as a finished deliverable. The delivery gate is two-stage — an approval decision, then a package that records which revision was approved — and the platform refuses to package a document whose translation is incomplete.",
        ],
      },
      {
        heading: "Tracked changes and adjudication",
        paragraphs: [
          "Changes proposed during review are tracked rather than applied directly. A pending change is visible to both the translator and the reviewer until one of them resolves it, and the resolution is recorded.",
        ],
      },
    ],
    rows: [
      {
        capability: "Reviewer queue with triage data",
        meaning:
          "Progress, open findings and pending changes are visible before a document is opened.",
        evidence: "C09",
      },
      {
        capability: "Attributed, dated decisions",
        meaning: "Approval and rejection carry the reviewer and the time, against a specific revision.",
      },
      {
        capability: "Written rationale",
        meaning: "A decision can carry the reviewer's stated basis, and the queue shows it.",
        evidence: "C09",
      },
      {
        capability: "Tracked changes",
        meaning: "Proposed edits are queued for resolution rather than applied silently.",
      },
      {
        capability: "Delivery gated on approval",
        meaning: "Packaging a finished deliverable requires an approval decision on the revision.",
      },
    ],
    limitations: [
      "The demonstration data holds no document with pending tracked changes at the moment of capture, so this page does not show an adjudication in progress. The capability exists and is covered by tests; it is not pictured.",
      "Review is per document revision. This page does not claim a single sign-off across an arbitrary batch.",
      "Reviewer assignment is a project setting. The platform does not claim automatic reviewer routing by workload.",
    ],
    related: [
      { label: "Quality assurance", to: "/platform/quality" },
      { label: "Delivery integrity", to: "/platform/delivery" },
      { label: "Translation production", to: "/platform/translation-production" },
    ],
  },

  {
    slug: "quality",
    eyebrow: "Platform · Quality assurance",
    title: "Findings are computed, located and attributable.",
    lede:
      "Quality checking runs deterministic rules against the translated content, the source file and the approved termbase. Every finding names the rule that produced it and the segment it applies to.",
    sections: [
      {
        heading: "Deterministic, not impressionistic",
        paragraphs: [
          "Each check is a rule with a stable identifier. A terminology finding compares the target rendering against the approved term for that concept, in that target language, and reports a mismatch with the segment it occurred in. Numeric checks compare numbers between source and target. Structural checks find trailing whitespace and stray inline tags.",
          "Because the rules are deterministic, the same document produces the same findings. That is what makes a run reviewable and a regression meaningful.",
        ],
        capture: "C10",
        note:
          "A real run: the German used 'Lieferant' where the approved termbase requires 'Auftragnehmer', alongside a numeric mismatch, a whitespace defect and a length-expansion warning.",
      },
      {
        heading: "Blocking and advisory are different",
        paragraphs: [
          "A finding is either blocking or advisory. Blocking findings prevent the document from being delivered. Advisory findings are recorded and disclosed on the delivery record rather than silently dropped, so a recipient can see that quality findings were open when the package was produced.",
        ],
      },
      {
        heading: "Terminology is what makes checking meaningful",
        paragraphs: [
          "The terminology check is only as good as the termbase behind it. Approved concepts carry preferred, admitted and forbidden terms per language, and that is the standard the check measures against.",
        ],
        capture: "C08",
      },
    ],
    rows: [
      {
        capability: "Rules with stable identifiers",
        meaning: "Every finding is attributable to a named rule, so a run can be reproduced.",
        evidence: "C10",
      },
      {
        capability: "Segment-level location",
        meaning: "A finding points at the segment it applies to rather than the document as a whole.",
        evidence: "C10",
      },
      {
        capability: "Blocking versus advisory severity",
        meaning:
          "Blocking findings stop delivery; advisory findings are recorded and disclosed to the recipient.",
      },
      {
        capability: "Terminology enforcement against an approved termbase",
        meaning: "Preferred, admitted and forbidden status per language drives the check.",
        evidence: "C08 · C10",
      },
      {
        capability: "Human linguistic evaluation, separate from automated QA",
        meaning:
          "A structured human evaluation with its own scoring policy, kept distinct from the deterministic checks.",
        evidence: "capability register",
      },
    ],
    limitations: [
      "Automated checks do not evaluate fluency, style or suitability. They find the specific classes of defect they are written for, and this page does not suggest otherwise.",
      "The human evaluation surface is not shown here. The demonstration workspace has no evaluation configured, so its figures would be zeros; an empty report is not evidence and is not published as one.",
      "A clean automated run is not a statement that the translation is good.",
    ],
    related: [
      { label: "Review and approval", to: "/platform/review" },
      { label: "Terminology", to: "/platform/terminology" },
      { label: "Reporting", to: "/platform/reporting" },
    ],
  },

  {
    slug: "translation-memory",
    eyebrow: "Platform · Translation memory",
    title: "Leverage you can inspect.",
    lede:
      "Translation memory is a first-class resource, shared across projects and scoped per language pair. Matches are offered with their score and their origin, so a translator can judge a suggestion instead of accepting it.",
    sections: [
      {
        heading: "Memory as a governed resource",
        paragraphs: [
          "A memory belongs to the organisation, is bound to a language pair, and can be attached to projects as a primary resource. Entries accumulate from confirmed segments rather than from every keystroke, so a memory reflects work that was accepted.",
        ],
      },
      {
        heading: "Matches are explainable",
        paragraphs: [
          "In the editor, a match shows its percentage, the memory it came from, and the source segment it was drawn from. A 101% context match means the match includes matching surrounding context or inline tags, and the panel states that rather than presenting a bare number.",
        ],
        capture: "C05",
        note: "A 101% context match offered from the project's commercial memory, with the source sentence shown beneath it.",
      },
      {
        heading: "Concordance across history",
        paragraphs: [
          "Concordance search shows how a word or phrase has been rendered in earlier work, which is how terminology decisions get made consistently rather than per document.",
        ],
      },
    ],
    rows: [
      {
        capability: "Organisation-scoped memories",
        meaning: "Memories are shared assets bound to a language pair, not per-user scratch space.",
      },
      {
        capability: "Match scoring with context",
        meaning: "Match percentage and the memory of origin are shown with the suggestion.",
        evidence: "C05",
      },
      {
        capability: "Concordance search",
        meaning: "Search across stored segments to see how something has been rendered before.",
      },
      {
        capability: "Project-level memory binding",
        meaning: "A project can designate a primary memory that its documents draw from.",
      },
    ],
    limitations: [
      "Memory does not machine-translate. A suggestion is only offered where a stored segment resembles the source.",
      "This page makes no claim about leverage percentage across an organisation, because no such measurement is published.",
    ],
    related: [
      { label: "Translation production", to: "/platform/translation-production" },
      { label: "Terminology", to: "/platform/terminology" },
    ],
  },

  {
    slug: "terminology",
    eyebrow: "Platform · Terminology",
    title: "The standard that quality is measured against.",
    lede:
      "Approved concepts carry preferred, admitted and forbidden terms per language. That termbase is what the quality checks compare against, which makes terminology management the foundation of enforceable consistency.",
    sections: [
      {
        heading: "Concepts, not word lists",
        paragraphs: [
          "A concept groups the terms that mean the same thing across languages. Each term has a status in its language: preferred, admitted, or forbidden. A forbidden term is a deliberate exclusion, not an absence, and quality checking treats it as one.",
        ],
        capture: "C08",
        note: "Approved concepts with preferred and admitted terms per language, including one flagged forbidden variant.",
      },
      {
        heading: "Terminology drives the quality gate",
        paragraphs: [
          "The terminology finding in the quality run exists because a termbase said what the correct rendering was. Without it, the check would have nothing to compare against, and a reviewer would be making the same judgement from memory on every document.",
        ],
      },
      {
        heading: "Project binding",
        paragraphs: [
          "A project can designate a primary termbase. Documents in that project are checked against it, so the standard applied to a client's work is the one agreed for that client.",
        ],
      },
    ],
    rows: [
      {
        capability: "Concept-based term model",
        meaning: "Terms are grouped by concept across languages rather than listed independently.",
        evidence: "C08",
      },
      {
        capability: "Preferred, admitted and forbidden status",
        meaning: "Each term carries its status in its own language, including deliberate exclusions.",
        evidence: "C08",
      },
      {
        capability: "Terminology enforcement in quality checks",
        meaning: "The approved term is what a terminology finding is measured against.",
        evidence: "C10",
      },
      {
        capability: "Project-level termbase binding",
        meaning: "A project designates the termbase its documents are checked against.",
      },
    ],
    limitations: [
      "The platform does not claim automatic term extraction from translated content.",
      "Term statuses are maintained by people. This page does not claim a terminology approval workflow beyond the status a term carries.",
    ],
    related: [
      { label: "Quality assurance", to: "/platform/quality" },
      { label: "Translation memory", to: "/platform/translation-memory" },
    ],
  },

  {
    slug: "delivery",
    eyebrow: "Platform · Delivery integrity",
    title: "A package the recipient can verify.",
    lede:
      "A delivery records a digest for every file, an archive hash, the source version it came from, and an immutable history. Where signing is configured, those contents are bound to an attestation the recipient checks with a published key.",
    sections: [
      {
        heading: "A delivery is a controlled package",
        paragraphs: [
          "The package contains the deliverables, a manifest and a summary, with a SHA-256 per file and an archive hash. The approved revision of each document is recorded, so what was delivered is specific rather than approximate.",
          "The delivery has a state history: prepared, ready, delivered, acknowledged. Each transition is recorded with the person who made it and any note they attached.",
        ],
        capture: "C17",
        note:
          "Signed and verified under Ed25519 with key identifier demo-key-1 and schema version 1.0, with the manifest fingerprint on the record.",
      },
      {
        heading: "Signing binds the contents to a key",
        paragraphs: [
          "Where an organisation configures a signing authority, an Ed25519 attestation covers the delivery identity, the manifest digest and a per-member inventory. A recipient verifies it independently — the full procedure, including what it does and does not prove, is documented on the verification page.",
        ],
      },
      {
        heading: "Delivered is final, and reopening is recorded",
        paragraphs: [
          "Once acknowledged, the documents in a delivery cannot be edited. Reopening for a revision requires a written reason and project-management permission, and it writes an audit event recording the prior state and the actor. Revision is additive: the delivered revision remains on the record.",
        ],
      },
    ],
    rows: [
      {
        capability: "Per-file SHA-256 and archive hash",
        meaning: "Every delivered file is individually verifiable against the manifest.",
        evidence: "C17",
      },
      {
        capability: "Immutable state history",
        meaning: "Prepared, ready, delivered and acknowledged transitions are recorded with actor and time.",
      },
      {
        capability: "Conditional Ed25519 attestation",
        meaning: "Where a signing authority is configured, contents are bound to a signature the recipient verifies.",
        evidence: "C17 · E01",
      },
      {
        capability: "Refusal of edits on acknowledged work",
        meaning: "A delivered document cannot be silently changed; reopening is permissioned and recorded.",
        evidence: "E02",
      },
      {
        capability: "Audited reopening",
        meaning:
          "A written reason, project-management permission, a return to translation and an audit event.",
        evidence: "E02",
      },
    ],
    limitations: [
      "Not every delivery is signed. Signing is conditional on a configured signing authority, and an installation without one never signs. It says so on the delivery rather than implying integrity it cannot prove.",
      "The demonstration captures were produced with a demonstration signing key. No production signing authority is implied.",
      "This page does not claim that a signature proves a translation is accurate. It proves the bytes and the record.",
    ],
    related: [
      { label: "How verification works", to: "/verify" },
      { label: "Review and approval", to: "/platform/review" },
      { label: "Reporting", to: "/platform/reporting" },
    ],
  },

  {
    slug: "reporting",
    eyebrow: "Platform · Reporting",
    title: "Figures derived from records, with their definitions attached.",
    lede:
      "Reports are defined against a period and a scope and computed by query. Every metric carries its definition, so a number on a page can be traced to what it counts.",
    sections: [
      {
        heading: "A report is a query, not a slide",
        paragraphs: [
          "Each report family resolves against live records over a stated window and scope. Completion is counted from segment state, not from an estimate. Words are counted from the segment records the platform holds.",
          "The window is half-open and resolved in a named time zone, so two consecutive periods never count the same event twice.",
        ],
        capture: "C12",
        note:
          "A defined period and scope, five report families, and a rendered portfolio report with its metric definitions visible.",
      },
      {
        heading: "Definitions shown alongside the figures",
        paragraphs: [
          "The metric definitions are part of the payload, not a footnote written later. A completion percentage states which segment states it counts and which document versions are in scope.",
        ],
      },
      {
        heading: "Issued reports carry a digest",
        paragraphs: [
          "A report can be issued as a record with a content hash, so the version someone was given can be identified later.",
        ],
      },
    ],
    rows: [
      {
        capability: "Five report families",
        meaning: "Executive portfolio, project, linguistic quality, operational execution and client delivery.",
        evidence: "C12",
      },
      {
        capability: "Metric definitions in the payload",
        meaning: "A figure and the definition of what it counts travel together.",
        evidence: "C12",
      },
      {
        capability: "Bounded windows in a named time zone",
        meaning: "Reports resolve over a half-open interval in an explicit zone rather than the server's.",
      },
      {
        capability: "Issued reports with a digest",
        meaning: "A report that was issued can be identified by its content hash.",
      },
      {
        capability: "CSV and PDF export",
        meaning: "Report data exports in formats suitable for review outside the platform.",
      },
    ],
    limitations: [
      "There is no scheduled report delivery on a timer. Reports are resolved when requested.",
      "This page does not publish benchmark data, industry averages or comparisons against other organisations.",
    ],
    related: [
      { label: "Quality assurance", to: "/platform/quality" },
      { label: "Delivery integrity", to: "/platform/delivery" },
      { label: "Workflow and SLA", to: "/platform/workflow" },
    ],
  },

  {
    slug: "workflow",
    eyebrow: "Platform · Workflow",
    title: "Lifecycle is a model, so transitions can be checked.",
    lede:
      "Documents move through defined stages. Because the lifecycle is a model rather than a convention, the platform can refuse a transition that is not allowed and record every one that happens.",
    sections: [
      {
        heading: "State is per document, not per project",
        paragraphs: [
          "Different documents in the same project sit at different stages. A project is a container for work in progress, not a single status, and the workspace shows each document's stage against its own quality gates.",
        ],
        capture: "C03",
        note:
          "Three documents in one project at three different stages, each with its source digest and quality gate state.",
      },
      {
        heading: "Transitions are validated",
        paragraphs: [
          "Only permitted transitions are accepted. Attempting an edit on a delivered or acknowledged document is refused rather than allowed and reconciled later, and the refusal names the state and the recovery path.",
        ],
      },
      {
        heading: "Business calendars",
        paragraphs: [
          "Due dates are computed against working calendars rather than elapsed wall-clock time, so a weekend is not treated as two working days.",
        ],
      },
    ],
    rows: [
      {
        capability: "Per-document lifecycle state",
        meaning: "Each document carries its own stage within a project.",
        evidence: "C03",
      },
      {
        capability: "Validated transitions",
        meaning: "Disallowed transitions are refused with a specific diagnostic.",
        evidence: "E02",
      },
      {
        capability: "Business calendars",
        meaning: "Due dates resolve against working calendars rather than calendar days.",
      },
      {
        capability: "Versioned process templates",
        meaning:
          "A published process version is immutable; changing it produces a new draft rather than altering work in flight.",
        evidence: "capability register",
      },
      {
        capability: "Deadline escalation",
        meaning:
          "Escalation notifies people; it never advances, approves, skips or completes a stage on its own.",
        evidence: "capability register",
      },
    ],
    limitations: [
      "The demonstration workspace holds no published process template and no escalation history, so this page shows the project workspace rather than a template editor or an escalation list. An empty screen would not be evidence, and is not shown as if it were.",
      "The platform does not run a scheduler. Deadline evaluation happens when an operator or an external scheduler invokes it, and the on-screen SLA state is computed on read regardless.",
      "This page does not claim autonomous workflow decisions. Escalation notifies; it does not act.",
    ],
    related: [
      { label: "Delivery integrity", to: "/platform/delivery" },
      { label: "Reporting", to: "/platform/reporting" },
      { label: "Translation production", to: "/platform/translation-production" },
    ],
  },
  {
    slug: "file-formats",
    eyebrow: "Platform · File formats",
    title: "The formats a language operation actually receives.",
    lede:
      "Documents and software resources enter the platform as files, not as an internal approximation. Structure, inline markup and package relationships are part of what is translated.",
    sections: [
      {
        heading: "A format is a contract, not a file extension",
        paragraphs: [
          "A DOCX is an OPC package of XML parts. An XLIFF is a bilingual interchange document. An Android resource file is a keyed string table with formatting rules. Treating all three as 'text' loses the structure that makes the translated file usable.",
          "The platform reports 24 document and resource formats. Some are round-trip workflows; some are interchange formats; some are extraction inputs. The page states the difference rather than implying every format has identical fidelity.",
        ],
        capture: "C03",
        note:
          "The project workspace records the source digest and workflow state for each ingested document. It does not, by itself, prove round-trip fidelity for every format.",
      },
      {
        heading: "Structure is preserved where it is supported",
        paragraphs: [
          "The DOCX pipeline is a lossless Tier-A round-trip implementation: body paragraphs, tables, lists, hyperlinks, headers and footers, footnotes, comments and inline formatting are represented in the segment model and reconstructed on export. Untouched package entries are copied byte-for-byte.",
          "The other formats have different boundaries. XLIFF variants are interchange; Android, Apple, PO, RESX, JSON, YAML, Markdown and HTML resource workflows have their own protection rules. The page lists the set; it does not claim feature parity across it.",
        ],
        capture: "C01",
        note:
          "The operations dashboard is the shared project record around ingestion, not a format-specific editor capture.",
      },
      {
        heading: "Rejected, never silently converted",
        paragraphs: [
          "Legacy binary .doc, macro-enabled .docm, and formats outside the supported set are rejected with explicit diagnostics rather than silently converted. PDF processing and visual rendering depend on optional sidecars and are not claimed as part of the base format workflow.",
        ],
      },
    ],
    rows: [
      { capability: "DOCX (OOXML) round-trip", meaning: "Document structure, inline formatting and untouched package parts are preserved on export.", evidence: "format register" },
      { capability: "XLIFF 1.2, 2.0, 2.1 and 2.2", meaning: "Bilingual interchange with inline tags and segment context.", evidence: "24-format register" },
      { capability: "Android and Apple resources", meaning: "Keyed string resources with plural, formatting and placeholder protection.", evidence: "24-format register" },
      { capability: "PO/POT, RESX, JSON, YAML, Markdown and HTML", meaning: "Software and content resource workflows with structure-aware extraction.", evidence: "24-format register" },
      { capability: "Office and design interchange", meaning: "XLSX, PPTX, IDML and related formats according to their documented boundaries.", evidence: "capability register" },
      { capability: "Explicit rejection", meaning: "Unsupported, macro-enabled or insecure inputs fail with a diagnostic rather than a lossy conversion.", evidence: "capability register" },
    ],
    limitations: [
      "Twenty-four formats is the count reported by the running system. It is not a claim that every format supports the same round-trip fidelity.",
      "PDF/OCR and visual rendering are configuration-dependent sidecars and are not claimed here.",
      "The page does not publish a capture of the ingestion form because the demonstration capture set contains no populated ingestion surface; the project and workflow evidence is shown instead.",
      "Legacy binary .doc, macro-enabled .docm and formats outside the supported set are rejected.",
    ],
    related: [
      { label: "Translation production", to: "/platform/translation-production" },
      { label: "Workflow and lifecycle", to: "/platform/workflow" },
      { label: "Platform overview", to: "/platform" },
    ],
  },
];

export const capabilityPageFor = (pathname: string): CapabilityPageContent | undefined =>
  CAPABILITY_PAGES.find((p) => pathname === `/platform/${p.slug}`);



const FIELD_BY_SLUG: Record<string, string> = {
  "translation-production": "production",
  "translation-memory": "assets",
  terminology: "assets",
  quality: "control",
  review: "control",
  workflow: "control",
  reporting: "evidence",
  delivery: "evidence",
  "file-formats": "production",
};

export const CapabilityPage: React.FC<{
  content: CapabilityPageContent;
  onNavigate: (to: string) => void;
}> = ({ content, onNavigate }) => {
  const resolve = (id: string): CaptureRecord | undefined => CAPTURES[id];
  const field = FIELD_BY_SLUG[content.slug] ?? "production";
  const capabilityName = content.eyebrow.split("·").pop()?.trim() ?? content.title;
  const heroCapture = content.sections[0]?.capture ? resolve(content.sections[0].capture) : undefined;
  const evidence = Array.from(new Set([
    ...content.sections.map((section) => section.capture).filter((id): id is string => Boolean(id)),
    content.secondary?.capture,
  ].filter((id): id is string => Boolean(id))));
  const faq = [
    {
      question: `What does ${capabilityName.toLowerCase()} not claim?`,
      answer: <p>{content.limitations[0]} The full boundary is stated below and in the <a href="/library">capability register</a>.</p>,
    },
    {
      question: "Where does this sit in the project record?",
      answer: <p>It works on the same document record as translation, review, quality and delivery. The <a href="/platform">platform overview</a> shows the four layers and how the record moves between them.</p>,
    },
    {
      question: "Can I see the running product?",
      answer: <p>The <a href="/#product-tour">product tour</a> shows five chapters from the seeded demonstration tenant, with the route, role and what each screen does not prove.</p>,
    },
  ];

  return (
    <div className={`p41-capability p41-field--${field}`}>
      <header className="p41-cap-hero">
        <span className="p41-hero__glow" aria-hidden="true" />
        <div className="p41-inner">
          <nav className="p41-crumbs" aria-label="Breadcrumb">
            <PublicLink to="/" onNavigate={onNavigate}>Home</PublicLink>
            <span aria-hidden="true">/</span>
            <PublicLink to="/platform" onNavigate={onNavigate}>Platform</PublicLink>
            <span aria-hidden="true">/</span>
            <span aria-current="page">{capabilityName}</span>
          </nav>
          <div className="p41-cap-hero__grid">
            <div>
              <P41Eyebrow dark>{content.eyebrow}</P41Eyebrow>
              <h1 className="p41-cap-hero__title">{content.title}</h1>
              <p className="p41-cap-hero__lede">{content.lede}</p>
              <div className="p41-cap-hero__actions">
                <P41Button to={`#cap-overview`} onNavigate={onNavigate} arrow={false}>Read the evidence <span aria-hidden="true">↓</span></P41Button>
                <P41Button to="/platform" onNavigate={onNavigate} variant="ghost">All capabilities</P41Button>
              </div>
              <div className="p41-cap-hero__meta">
                <span><b>{evidence.join(" · ") || "—"}</b> captures</span>
                <span><b>{content.rows.length}</b> capability rows</span>
                <span><b>{content.limitations.length}</b> stated limits</span>
              </div>
            </div>
            <div className="p41-cap-hero__stage">
              {heroCapture ? (
                <P41Capture
                  capture={heroCapture}
                  note={content.sections[0]?.note}
                  darkCaption
                  loading="eager"
                  crop="wide"
                />
              ) : (
                <div className="p41-cap-hero__empty">No capture is published for this page.</div>
              )}
            </div>
          </div>
        </div>
      </header>

      <div className="p41-inner p41-cap-layout">
        <aside className="p41-cap-toc" aria-label="On this page">
          <span>On this page</span>
          <a href="#cap-overview"><b>01</b>Overview</a>
          <a href="#cap-how"><b>02</b>How it works</a>
          <a href="#cap-covers"><b>03</b>What it covers</a>
          <a href="#cap-limits"><b>04</b>What it does not claim</a>
          <a href="#cap-related"><b>05</b>Related</a>
          <p>Every image is the running application on fictional demonstration data.</p>
        </aside>

        <div className="p41-cap-main">
          <section className="p41-cap-section" id="cap-overview" aria-labelledby="cap-overview-title">
            <P41Eyebrow index="01">Overview</P41Eyebrow>
            <h2 className="p41-cap-h2" id="cap-overview-title">{content.sections[0]?.heading}</h2>
            {content.sections[0]?.paragraphs.map((paragraph, index) => (
              <p className="p41-cap-body" key={index}>{paragraph}</p>
            ))}
            <div className="p41-cap-proof">
              {content.rows.slice(0, 3).map((row) => (
                <div key={row.capability}>
                  <span>{row.evidence ?? "record"}</span>
                  <strong>{row.capability}</strong>
                  <p>{row.meaning}</p>
                </div>
              ))}
            </div>
          </section>

          {content.sections.length > 1 ? (
            <section className="p41-cap-section" id="cap-how" aria-labelledby="cap-how-title">
              <P41Eyebrow index="02">How it works</P41Eyebrow>
              <h2 className="p41-cap-h2" id="cap-how-title">The detail behind the claim.</h2>
              <div className="p41-cap-chapters">
                {content.sections.slice(1).map((section, index) => {
                  const capture = section.capture ? resolve(section.capture) : undefined;
                  return (
                    <article className="p41-cap-chapter" key={section.heading}>
                      <div className="p41-cap-chapter__head">
                        <span>{String(index + 2).padStart(2, "0")}</span>
                        <h3>{section.heading}</h3>
                      </div>
                      {section.paragraphs.map((paragraph, paragraphIndex) => (
                        <p className="p41-cap-body" key={paragraphIndex}>{paragraph}</p>
                      ))}
                      {capture ? (
                        <div className="p41-cap-chapter__figure">
                          <P41Capture capture={capture} note={section.note} />
                        </div>
                      ) : null}
                    </article>
                  );
                })}
              </div>
            </section>
          ) : null}

          <section className="p41-cap-section" id="cap-covers" aria-labelledby="cap-covers-title">
            <P41Eyebrow index="03">Capability record</P41Eyebrow>
            <h2 className="p41-cap-h2" id="cap-covers-title">What this capability covers.</h2>
            <div className="p41-cap-rows">
              {content.rows.map((row, index) => (
                <div className="p41-cap-row" key={row.capability}>
                  <span>{String(index + 1).padStart(2, "0")}</span>
                  <strong>{row.capability}</strong>
                  <p>{row.meaning}</p>
                  <em>{row.evidence ?? "—"}</em>
                </div>
              ))}
            </div>
          </section>

          {content.secondary ? (
            <section className="p41-cap-section p41-cap-secondary">
              <P41Capture capture={resolve(content.secondary.capture)!} note={content.secondary.note} />
            </section>
          ) : null}

          <section className="p41-cap-section p41-cap-limits" id="cap-limits" aria-labelledby="cap-limits-title">
            <P41Eyebrow index="04">The boundary</P41Eyebrow>
            <h2 className="p41-cap-h2" id="cap-limits-title">What this page does not claim.</h2>
            <LimitationBlock title="Specific limits" items={content.limitations} />
          </section>

          <section className="p41-cap-section p41-cap-faq" aria-labelledby="cap-faq-title">
            <P41Eyebrow index="05">Questions</P41Eyebrow>
            <P41Faq items={faq} title="Before you rely on this capability" />
          </section>

          <section className="p41-cap-section p41-cap-related" id="cap-related" aria-labelledby="cap-related-title">
            <P41Eyebrow index="06">Next</P41Eyebrow>
            <h2 className="p41-cap-h2" id="cap-related-title">Related capabilities.</h2>
            <div className="p41-cap-related__grid">
              {content.related.map((related) => (
                <PublicLink key={related.to} to={related.to} onNavigate={onNavigate}>
                  <span>{related.label}</span><P41Arrow />
                </PublicLink>
              ))}
            </div>
            <div className="p41-cap-related__actions">
              <P41Button to="/platform" onNavigate={onNavigate} variant="navy">All platform capabilities</P41Button>
              <P41Button to="/contact" onNavigate={onNavigate} variant="outline">Talk to TMU</P41Button>
            </div>
          </section>
        </div>
      </div>

      <div className="p41-cap-cta">
        <P41CtaBand
          title={<>Put the record <em>to work.</em></>}
          copy="See this capability in the product tour, or read how the four layers share one project record."
          primary={{ label: "See the product tour", to: "/#product-tour" }}
          secondary={{ label: "Platform overview", to: "/platform" }}
          onNavigate={onNavigate}
        />
      </div>
    </div>
  );
};
