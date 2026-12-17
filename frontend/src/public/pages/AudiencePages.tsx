import React from "react";
import { PublicLink } from "../PublicShell";
import { CAPTURES, LimitationBlock } from "../product/Evidence";
import { P41Arrow, P41Button, P41Capture, P41CtaBand, P41Eyebrow } from "../phase41/UI";

/**
 * Phase 41 audience pages. One template, four real boundaries.
 *
 * The LSP page does not repeat Phrase's "we have no services business" claim: TMU does operate
 * managed services. The boundary is stated explicitly rather than hidden in a footnote.
 */

type Audience = {
  slug: string;
  field: "production" | "assets" | "control" | "evidence" | "assurance";
  eyebrow: string;
  title: React.ReactNode;
  lede: string;
  capture: string;
  captureNote: string;
  meta: Array<[string, string]>;
  problems: Array<{ title: string; body: string }>;
  outcomes: string[];
  proofCapture: string;
  proofNote: string;
  disclosure?: { title: string; body: string };
  limitations: string[];
  related: Array<{ label: string; to: string }>;
};

const AUDIENCES: Record<string, Audience> = {
  lsp: {
    slug: "lsp",
    field: "control",
    eyebrow: "Solutions · Language service providers",
    title: <>Run more projects without adding more coordination.</>,
    lede:
      "Language service providers are paid for throughput and judged on consistency. VeritasCAT concentrates assignment, terminology, quality and delivery in the same system that holds the work.",
    capture: "C01",
    captureNote:
      "The operations dashboard is the shared portfolio view. A project manager sees client work, completion and open quality findings; a translator sees assigned documents.",
    meta: [["Operates", "Its own client work"], ["Access", "Role-scoped"], ["Delivery", "Its own records"]],
    problems: [
      { title: "Project state scattered across inboxes", body: "Workflow stages, assignments and transitions are recorded once and read by everyone entitled to see them." },
      { title: "Terminology drift across a team", body: "Termbase concepts with per-language preferred and admitted terms keep an account consistent across linguists." },
      { title: "Quality that is hard to evidence", body: "Deterministic findings and recorded reviewer decisions produce a trail that can be shown to a client." },
      { title: "Delivery disputes after the fact", body: "Hashed packages, an immutable history and conditional attestation make the delivered bytes checkable." },
    ],
    outcomes: [
      "One operational view of projects, stages and owners",
      "Terminology and memory shared by the delivery team",
      "Review and quality recorded as evidence",
      "A handover the client can verify",
    ],
    proofCapture: "C09",
    proofNote: "A review queue with an attributed decision and a written basis. Delivery depends on that record.",
    disclosure: {
      title: "TMU also operates managed services.",
      body:
        "VeritasCAT is the software. TMU is a managed translation unit and may bid for the same client work an LSP bids for. The software and the service are separate offerings: an LSP operates its own projects, client relationships and delivery record, and does not receive TMU's client data through the platform. This page does not claim that TMU never competes for managed work.",
    },
    limitations: [
      "No promise of platform neutrality in managed bids: TMU may compete for managed work.",
      "No customer volume, revenue, turnaround or growth statistics are published.",
      "The screenshots show a fictional demonstration tenant, not an LSP client.",
      "No pre-built connectors are claimed; the API and webhooks are the integration surface.",
    ],
    related: [
      { label: "Enterprise teams", to: "/solutions/enterprise" },
      { label: "Review and approval", to: "/platform/review" },
      { label: "Delivery integrity", to: "/platform/delivery" },
    ],
  },
  enterprise: {
    slug: "enterprise",
    field: "assurance",
    eyebrow: "Solutions · Enterprise translation teams",
    title: <>Centralized multilingual production with governed access.</>,
    lede:
      "Enterprise teams are asked to move faster while explaining exactly who can see what. VeritasCAT treats access, workflow and reporting as one governed system.",
    capture: "C01",
    captureNote:
      "The operational dashboard is scoped by role and organisation. The data is a demonstration tenant, not a client environment.",
    meta: [["Access", "Role + tenant scoped"], ["Identity", "OIDC and SCIM, config-gated"], ["Reporting", "5 families"]],
    problems: [
      { title: "Who can see which content", body: "Access is scoped by organisation and role and enforced in the application and database, not hidden in the interface." },
      { title: "Identity that already exists", body: "OIDC single sign-on and SCIM provisioning can be configured per organisation; the site does not claim a named IdP works out of the box." },
      { title: "Reporting that survives a board meeting", body: "Reports resolve a period and scope and attach their metric definitions, rather than recomputing a number on refresh." },
      { title: "Systems that need to connect", body: "A credential-authenticated API with explicit scopes and signed webhooks is the integration surface." },
    ],
    outcomes: [
      "Role and tenant separation enforced below the interface",
      "Configuration-gated federated identity",
      "Reproducible reports with definitions",
      "Scoped API access and signed event delivery",
    ],
    proofCapture: "C12",
    proofNote: "Five report families computed over a stated period and scope, with their definitions shown beside the figures.",
    limitations: [
      "SSO and SCIM require an external identity provider and are configuration-gated.",
      "No SOC 2, ISO 27001, data-residency guarantee or uptime commitment is claimed.",
      "No customer logos, named deployments or benchmark figures are published.",
      "The API is documented as a platform surface; no 200+ integration catalogue is claimed.",
    ],
    related: [
      { label: "Security and access", to: "/security" },
      { label: "Reporting", to: "/platform/reporting" },
      { label: "API and developers", to: "/integrations" },
    ],
  },
  institutions: {
    slug: "institutions",
    field: "evidence",
    eyebrow: "Solutions · Institutions and public bodies",
    title: <>A delivery you can check, not one you have to trust.</>,
    lede:
      "An institution that issues, files or relies on translated documents has to establish later what was delivered, who approved it, and whether the copy in front of them is the copy that was signed.",
    capture: "C17",
    captureNote:
      "The attestation names the algorithm, key identifier, schema version and manifest fingerprint. Signing is conditional on configuration.",
    meta: [["Package", "Per-file SHA-256"], ["Approval", "Named reviewer"], ["Signature", "Conditional"]],
    problems: [
      { title: "The question a year later", body: "The package records what it contains, which revision was approved and an immutable history of the handover." },
      { title: "A signature is not a quality score", body: "Verification proves the bytes and the record. It does not prove that the translation is accurate or legally certified." },
      { title: "Edits after acknowledgement", body: "An acknowledged document refuses silent edits; reopening needs a written reason, permission and an audit event." },
      { title: "No account needed to check", body: "A recipient checks the package with the attestation and the public key. The steps are documented publicly." },
    ],
    outcomes: [
      "A package with per-file digests and an archive hash",
      "Approval recorded against the delivered revision",
      "Conditional Ed25519 attestation",
      "A documented verification procedure",
    ],
    proofCapture: "C09",
    proofNote: "The decision row records a named reviewer, the revision and the written basis for the decision.",
    limitations: [
      "No certification, accreditation, government approval or audit attestation is claimed.",
      "Not every delivery is signed. Signing requires a configured authority; otherwise the delivery is unsigned and says so.",
      "Signing proves integrity and origin of the package, not the accuracy or legal sufficiency of the translation.",
      "The demonstration signing key is not a production authority.",
    ],
    related: [
      { label: "Delivery verification", to: "/verify" },
      { label: "Delivery integrity", to: "/platform/delivery" },
      { label: "Security and access", to: "/security" },
    ],
  },
  translators: {
    slug: "translators",
    field: "assets",
    eyebrow: "Solutions · Individual translators",
    title: <>A queue of your own, not the organisation’s portfolio.</>,
    lede:
      "Individual translators work inside VeritasCAT on access granted by an organisation. There is no public self-service sign-up. What an individual gets is a scoped workspace: assigned documents and nothing else.",
    capture: "C06",
    captureNote:
      "Two documents, both assigned to the signed-in translator. The figures are that translator’s remaining words, not the project’s.",
    meta: [["Access", "Granted by an organisation"], ["Scope", "Assigned documents"], ["Account", "No public registration"]],
    problems: [
      { title: "A queue that is yours", body: "My Work lists the documents assigned to you, with words pending, review state and due date. It does not show the rest of the portfolio." },
      { title: "A revision for every edit", body: "Every edit creates a new revision; a reviewer’s decision is attached to the revision it was made against." },
      { title: "Memory you can inspect", body: "Matches show their percentage and source memory. Nothing is applied without the translator choosing to insert it." },
      { title: "The boundary of the role", body: "Approval, packaging and signing belong to the project and the organisation, not to the individual translator." },
    ],
    outcomes: [
      "Assignment-scoped work queue",
      "A revision-aware editor",
      "Explainable memory and terminology",
      "A clear organisational boundary",
    ],
    proofCapture: "C05",
    proofNote: "Source and target side by side, with a context match from the same document and a review badge on the second revision.",
    limitations: [
      "There is no public registration, self-service trial or individual subscription.",
      "No rates, minimum volumes or guaranteed work volume are stated.",
      "The demonstration organisation is fictional.",
      "Mobile applications are not claimed; the workspace is a web application.",
    ],
    related: [
      { label: "Translation production", to: "/platform/translation-production" },
      { label: "Translation memory", to: "/platform/translation-memory" },
      { label: "Review and approval", to: "/platform/review" },
    ],
  },
};

const AudiencePage: React.FC<{ audience: Audience; onNavigate: (to: string) => void }> = ({ audience, onNavigate }) => (
  <div className={`p41-audience-page p41-field--${audience.field}`}>
    <section className="p41-page-hero p41-audience-hero">
      <div className="p41-inner">
        <nav className="p41-crumbs" aria-label="Breadcrumb">
          <PublicLink to="/" onNavigate={onNavigate}>Home</PublicLink><span aria-hidden="true">/</span>
          <PublicLink to="/solutions" onNavigate={onNavigate}>Solutions</PublicLink><span aria-hidden="true">/</span>
          <span aria-current="page">{audience.eyebrow.split("·").pop()?.trim()}</span>
        </nav>
        <div className="p41-audience-hero__grid">
          <div>
            <P41Eyebrow dark>{audience.eyebrow}</P41Eyebrow>
            <h1 className="p41-page-hero__title">{audience.title}</h1>
            <p className="p41-page-hero__lede">{audience.lede}</p>
            <div className="p41-audience-hero__actions">
              <P41Button to="/platform" onNavigate={onNavigate} variant="accent">Explore the platform</P41Button>
              <P41Button to="/contact" onNavigate={onNavigate} variant="ghost">Talk to TMU</P41Button>
            </div>
          </div>
          <div className="p41-audience-hero__stage">
            <P41Capture capture={CAPTURES[audience.capture]} crop="wide" loading="eager" note={audience.captureNote} darkCaption />
            <div className="p41-audience-hero__meta">
              {audience.meta.map(([key, value]) => <div key={key}><span>{key}</span><strong>{value}</strong></div>)}
            </div>
          </div>
        </div>
      </div>
    </section>

    <section className="p41-section p41-section--white">
      <div className="p41-inner">
        <div className="p41-audience-head">
          <div>
            <P41Eyebrow index="01">Where the pressure shows up</P41Eyebrow>
            <h2 className="p41-h2">The problems worth <em>solving first.</em></h2>
          </div>
          <p>These are the operational failures that cost a language team time, and the ones the record is designed to remove.</p>
        </div>
        <div className="p41-audience-problems">
          {audience.problems.map((problem, index) => (
            <div key={problem.title}>
              <span>0{index + 1}</span>
              <h3>{problem.title}</h3>
              <p>{problem.body}</p>
            </div>
          ))}
        </div>
      </div>
    </section>

    <section className="p41-section p41-section--paper">
      <div className="p41-inner p41-audience-proof">
        <div>
          <P41Eyebrow index="02">What changes</P41Eyebrow>
          <h2 className="p41-h2">The outcome, <em>stated plainly.</em></h2>
          <ul>{audience.outcomes.map((outcome) => <li key={outcome}>{outcome}</li>)}</ul>
          {audience.disclosure ? (
            <div className="p41-audience-disclosure">
              <span>Boundary</span>
              <strong>{audience.disclosure.title}</strong>
              <p>{audience.disclosure.body}</p>
            </div>
          ) : null}
        </div>
        <P41Capture capture={CAPTURES[audience.proofCapture]} note={audience.proofNote} />
      </div>
    </section>

    <section className="p41-section p41-section--white">
      <div className="p41-inner">
        <LimitationBlock title="What this page does not claim" items={audience.limitations} />
        <div className="p41-audience-related">
          {audience.related.map((link) => (
            <PublicLink key={link.to} to={link.to} onNavigate={onNavigate}>{link.label} <P41Arrow /></PublicLink>
          ))}
        </div>
      </div>
    </section>

    <div className="p41-page__cta">
      <P41CtaBand
        title={<>Start with <em>the record.</em></>}
        copy="See the platform with the evidence that matters to this team, or have a scoping conversation with TMU."
        primary={{ label: "Explore the platform", to: "/platform" }}
        secondary={{ label: "Talk to TMU", to: "/contact" }}
        onNavigate={onNavigate}
      />
    </div>
  </div>
);

export const LspPage: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <AudiencePage audience={AUDIENCES.lsp} onNavigate={onNavigate} />
);
export const EnterprisePage: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <AudiencePage audience={AUDIENCES.enterprise} onNavigate={onNavigate} />
);
export const InstitutionsPage: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <AudiencePage audience={AUDIENCES.institutions} onNavigate={onNavigate} />
);
export const TranslatorsPage: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <AudiencePage audience={AUDIENCES.translators} onNavigate={onNavigate} />
);
