import React from "react";
import { PublicLink } from "../PublicShell";
import { CAPTURES, LimitationBlock } from "../product/Evidence";
import { P41Arrow, P41Button, P41Capture, P41CtaBand, P41Eyebrow } from "../phase41/UI";

type UseCase = {
  slug: string;
  field: "production" | "assets" | "control" | "evidence";
  title: React.ReactNode;
  eyebrow: string;
  lede: string;
  capture: string;
  captureNote: string;
  context: Array<{ title: string; body: string }>;
  capabilities: Array<{ label: string; to: string; copy: string }>;
  proof: string;
  proofNote: string;
  limitations: string[];
};

const CASES: Record<string, UseCase> = {
  "document-translation": {
    slug: "document-translation",
    field: "production",
    eyebrow: "Solutions · By content",
    title: <>Translate the document, <em>not a flattened copy of it.</em></>,
    lede:
      "Contracts, notices, manuals and reports arrive with structure. VeritasCAT segments the document while keeping its headings, tables, lists, footnotes and inline formatting attached to the text they belong to.",
    capture: "C03",
    captureNote: "Three documents at different stages of one project, each with its source digest and quality gate state.",
    context: [
      { title: "Structure is part of meaning", body: "A paragraph detached from its heading, or a table cell separated from its row, is a different document. The segment keeps its breadcrumb and structural context." },
      { title: "The source identity is recorded", body: "The SHA-256 of the source file is captured at ingestion, so a delivered translation can be traced to the exact source it came from." },
      { title: "Round-trip is a boundary", body: "DOCX has a lossless Tier-A round-trip implementation. Other formats have different fidelity. The file formats page states the difference rather than flattening every input." },
    ],
    capabilities: [
      { label: "Translation production", to: "/platform/translation-production", copy: "The editor and segment model." },
      { label: "File formats", to: "/platform/file-formats", copy: "24 formats and their boundaries." },
      { label: "Delivery integrity", to: "/platform/delivery", copy: "The package and its evidence." },
    ],
    proof: "C05",
    proofNote: "An English source segment paired with its German target inside the document structure, with memory and review state visible.",
    limitations: [
      "PDF/OCR and visual rendering are configuration-dependent sidecars and are not claimed here.",
      "The DOCX round-trip is the documented Tier-A workflow; other formats do not necessarily share the same fidelity.",
      "This page does not claim legal certification or acceptance by a receiving authority.",
      "No customer documents or real client names are shown.",
    ],
  },
  "software-localization": {
    slug: "software-localization",
    field: "assets",
    eyebrow: "Solutions · By content",
    title: <>Software resources are <em>structure, keys and placeholders.</em></>,
    lede:
      "Android strings, Apple resources, XLIFF, PO, RESX, JSON, YAML and related formats are not ordinary prose. VeritasCAT keeps keys, plural forms, placeholders and inline markup attached to the string they govern.",
    capture: "C05",
    captureNote: "The CAT editor shows source and target with inline tags, context and memory. The demonstration document is English into German.",
    context: [
      { title: "Keys are identity", body: "A translated string only works if it remains attached to the key or resource path the application expects." },
      { title: "Placeholders are not words", body: "Format specifiers and inline tags are protected rather than translated. The objective is a valid resource, not a plausible sentence." },
      { title: "File-based, not a repo connector", body: "The platform works with the resource files you provide. It does not claim Git, Figma or CMS connectors; the API is the integration surface." },
    ],
    capabilities: [
      { label: "Translation production", to: "/platform/translation-production", copy: "Segment context and inline tags." },
      { label: "File formats", to: "/platform/file-formats", copy: "The resource-format set." },
      { label: "Terminology", to: "/platform/terminology", copy: "Product terms by language." },
    ],
    proof: "C08",
    proofNote: "Approved terminology with per-language preferred and admitted terms. Terminology is the standard Q4 checks against.",
    limitations: [
      "No repository sync, design-tool connector or continuous-delivery integration is claimed.",
      "The platform does not compile an application or run its tests; it produces translated resource files.",
      "Arabic-script layout support exists, but the demonstration document is English into German and is not shown as evidence of UI localization.",
      "No guarantee is made about a third-party app store's review or acceptance.",
    ],
  },
  "official-documents": {
    slug: "official-documents",
    field: "evidence",
    eyebrow: "Solutions · By content",
    title: <>An official document needs <em>a record, not a receipt.</em></>,
    lede:
      "Where a translated document has to be produced, reviewed and handed over under an institutional process, the package matters as much as the words. VeritasCAT records the approval, the revision and the delivered bytes.",
    capture: "C17",
    captureNote: "A signed, acknowledged delivery with a key identifier and manifest fingerprint. Signing is conditional on configuration.",
    context: [
      { title: "Approval before packaging", body: "A document that has not been approved cannot become a finished deliverable. The approval is attached to the revision the reviewer read." },
      { title: "Delivered is final", body: "An acknowledged document refuses silent edits. Reopening requires a written reason, permission and an audit event." },
      { title: "Verification is not certification", body: "The attestation proves the package and its origin. It does not prove translation accuracy or legal sufficiency, and no certification is claimed." },
    ],
    capabilities: [
      { label: "Review and approval", to: "/platform/review", copy: "The recorded decision." },
      { label: "Delivery integrity", to: "/platform/delivery", copy: "The package and immutable state." },
      { label: "Delivery verification", to: "/verify", copy: "The recipient's check." },
    ],
    proof: "C09",
    proofNote: "A review queue with an attributed decision and a written basis. Delivery depends on that record.",
    limitations: [
      "No certification, accreditation, government approval or legal acceptance is claimed.",
      "Not every delivery is signed. An installation without a signing authority never signs and says so.",
      "The demonstration signing key is not a production authority.",
      "TMU-managed certified/official translation is a separate service, subject to jurisdiction and case-by-case confirmation.",
    ],
  },
  "quality-and-review": {
    slug: "quality-and-review",
    field: "control",
    eyebrow: "Solutions · By content",
    title: <>Quality is computed. Review <em>is a decision.</em></>,
    lede:
      "Automated checks and human review answer different questions. VeritasCAT keeps the deterministic finding and the reviewer's decision as separate records, both attached to the same document revision.",
    capture: "C10",
    captureNote: "A real quality run: a non-approved term, a numeric mismatch, a whitespace defect and an expansion warning, each located to a segment.",
    context: [
      { title: "Rules, not a score", body: "Every finding names the rule that produced it and the segment it applies to. The same document produces the same findings." },
      { title: "Blocking and advisory are different", body: "Blocking findings stop delivery; advisory findings are recorded and disclosed on the package." },
      { title: "A human evaluation is separate", body: "Linguistic quality is a governed human evaluation record. A clean automated run does not mean the translation is good, and the site says so." },
    ],
    capabilities: [
      { label: "Quality assurance", to: "/platform/quality", copy: "Deterministic findings." },
      { label: "Review and approval", to: "/platform/review", copy: "The recorded human decision." },
      { label: "Reporting", to: "/platform/reporting", copy: "The figures and definitions." },
    ],
    proof: "C09",
    proofNote: "The reviewer queue shows progress, warnings and a recorded decision before a document is opened.",
    limitations: [
      "Automated checks do not evaluate fluency, style or suitability.",
      "The demonstration workspace has no populated MQM evaluation; the site does not publish empty evaluation states as proof.",
      "No benchmark, quality score, pass rate or industry comparison is claimed.",
      "A signed delivery is not a quality certification.",
    ],
  },
};

const labelFor = (slug: string) =>
  slug.split("-").map((word, index) =>
    ["and", "or", "of", "the"].includes(word) && index > 0 ? word : `${word.charAt(0).toUpperCase()}${word.slice(1)}`
  ).join(" ");

const UseCasePage: React.FC<{ content: UseCase; onNavigate: (to: string) => void }> = ({ content, onNavigate }) => (
  <div className={`p41-usecase p41-field--${content.field}`}>
    <section className="p41-page-hero p41-usecase-hero">
      <div className="p41-inner">
        <nav className="p41-crumbs" aria-label="Breadcrumb">
          <PublicLink to="/" onNavigate={onNavigate}>Home</PublicLink><span aria-hidden="true">/</span>
          <PublicLink to="/solutions" onNavigate={onNavigate}>Solutions</PublicLink><span aria-hidden="true">/</span>
          <span aria-current="page">{labelFor(content.slug)}</span>
        </nav>
        <div className="p41-usecase-hero__grid">
          <div>
            <P41Eyebrow dark>{content.eyebrow}</P41Eyebrow>
            <h1 className="p41-page-hero__title">{content.title}</h1>
            <p className="p41-page-hero__lede">{content.lede}</p>
            <div className="p41-usecase-hero__actions">
              <P41Button to="/platform" onNavigate={onNavigate} variant="accent">Explore the platform</P41Button>
              <P41Button to="/contact" onNavigate={onNavigate} variant="ghost">Talk to TMU</P41Button>
            </div>
          </div>
          <P41Capture capture={CAPTURES[content.capture]} crop="wide" loading="eager" note={content.captureNote} darkCaption />
        </div>
      </div>
    </section>

    <section className="p41-section p41-section--white">
      <div className="p41-inner">
        <div className="p41-usecase-context__head">
          <P41Eyebrow index="01">The context</P41Eyebrow>
          <h2 className="p41-h2">What makes this <em>different.</em></h2>
        </div>
        <div className="p41-usecase-context">
          {content.context.map((item, index) => (
            <div key={item.title}><span>0{index + 1}</span><h3>{item.title}</h3><p>{item.body}</p></div>
          ))}
        </div>
      </div>
    </section>

    <section className="p41-section p41-section--paper">
      <div className="p41-inner p41-usecase-proof">
        <div>
          <P41Eyebrow index="02">What carries the claim</P41Eyebrow>
          <h2 className="p41-h2">The capabilities <em>behind the work.</em></h2>
          <div className="p41-usecase-caps">
            {content.capabilities.map((cap) => (
              <PublicLink key={cap.to} to={cap.to} onNavigate={onNavigate}><strong>{cap.label}</strong><span>{cap.copy}</span><P41Arrow /></PublicLink>
            ))}
          </div>
        </div>
        <P41Capture capture={CAPTURES[content.proof]} note={content.proofNote} />
      </div>
    </section>

    <section className="p41-section p41-section--white">
      <div className="p41-inner">
        <LimitationBlock title="What this page does not claim" items={content.limitations} />
        <div className="p41-usecase-back">
          <PublicLink to="/solutions" onNavigate={onNavigate}>All solutions <P41Arrow /></PublicLink>
        </div>
      </div>
    </section>

    <div className="p41-page__cta">
      <P41CtaBand
        title={<>Put the record <em>to work.</em></>}
        copy="Explore the capability behind this use case, or start a conversation about the material your organisation handles."
        primary={{ label: "Platform overview", to: "/platform" }}
        secondary={{ label: "Talk to TMU", to: "/contact" }}
        onNavigate={onNavigate}
      />
    </div>
  </div>
);

export const DocumentTranslationPage: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <UseCasePage content={CASES["document-translation"]} onNavigate={onNavigate} />
);
export const SoftwareLocalizationPage: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <UseCasePage content={CASES["software-localization"]} onNavigate={onNavigate} />
);
export const OfficialDocumentsPage: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <UseCasePage content={CASES["official-documents"]} onNavigate={onNavigate} />
);
export const QualityReviewPage: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <UseCasePage content={CASES["quality-and-review"]} onNavigate={onNavigate} />
);
