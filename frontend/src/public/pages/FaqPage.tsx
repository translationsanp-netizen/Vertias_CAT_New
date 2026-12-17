import React from "react";
import { PublicLink } from "../PublicShell";
import { P41CtaBand, P41Eyebrow, P41Faq } from "../phase41/UI";

const FAQ = [
  {
    question: "Is VeritasCAT a CAT tool or a translation management system?",
    answer: <p>It is both. The CAT editor is the place where translation happens; the surrounding records cover projects, assignment, workflow, quality, review, reporting and delivery. They are not separate products bolted together. Read the <a href="/platform">platform overview</a>.</p>,
  },
  {
    question: "Can it handle the formats our organisation receives?",
    answer: <p>The running system reports 24 document and resource formats, including DOCX, XLIFF variants, Android and Apple resources, PO, RESX, JSON, YAML, Markdown and HTML. Fidelity differs by format. The <a href="/platform/file-formats">file formats page</a> states the boundaries.</p>,
  },
  {
    question: "Does every delivery carry a signed attestation?",
    answer: <p>No. Signing is conditional on a configured signing authority. An installation without one never signs and says so on the delivery. If signing is required by policy and no key is present, the platform refuses to start rather than emit an unsigned package. See <a href="/verify">delivery verification</a>.</p>,
  },
  {
    question: "What happens if someone edits a delivered document?",
    answer: <p>An acknowledged document refuses silent edits. Reopening requires a written reason and project-management permission, returns the document to translation, and writes an audit event. The delivered revision remains on the record. The <a href="/verify">verification page</a> shows the captured refusal.</p>,
  },
  {
    question: "Can we use our own machine translation?",
    answer: <p>Machine translation is a configured provider, not a bundled engine. The platform can run with a provider supplied by the operator. This site does not claim a model count, engine list or automatic post-editing quality.</p>,
  },
  {
    question: "Do you have certifications or uptime guarantees?",
    answer: <p>No SOC 2, ISO 27001 or third-party certification is claimed, and no uptime commitment is published. The <a href="/security">security page</a> describes the controls that exist and states the absences explicitly.</p>,
  },
  {
    question: "Can we register or start a trial?",
    answer: <p>No. There is no public registration, self-service trial or online subscription. Access is granted by an organisation, and commercial scope is discussed through an approved channel. The <a href="/contact">contact page</a> explains the current status.</p>,
  },
  {
    question: "Does TMU compete with language service providers?",
    answer: <p>TMU operates managed language services, so it may bid for managed work. The software is a separate offering: an LSP operates its own projects and client relationships. The <a href="/solutions/lsp">LSP page</a> states the relationship plainly rather than promising that TMU never competes.</p>,
  },
];

export const FaqPage: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <div className="p41-page">
    <section className="p41-page-hero p41-page-hero--paper">
      <div className="p41-inner">
        <nav className="p41-crumbs" aria-label="Breadcrumb">
          <PublicLink to="/" onNavigate={onNavigate}>Home</PublicLink><span aria-hidden="true">/</span>
          <PublicLink to="/library" onNavigate={onNavigate}>Resources</PublicLink><span aria-hidden="true">/</span>
          <span aria-current="page">FAQ</span>
        </nav>
        <P41Eyebrow index="01">Questions before an evaluation</P41Eyebrow>
        <h1 className="p41-page-hero__title">The answers we can <em>defend.</em></h1>
        <p className="p41-page-hero__lede">
          Procurement questions, product boundaries and the relationship between VeritasCAT software
          and TMU-managed services. Each answer links to the page that carries the evidence.
        </p>
      </div>
    </section>
    <section className="p41-section p41-section--white">
      <div className="p41-inner">
        <P41Faq items={FAQ} title="Frequently asked questions" />
      </div>
    </section>
    <div className="p41-page__cta">
      <P41CtaBand
        title={<>Still have a question <em>we have not answered?</em></>}
        copy="The contact page routes by intent and states the current channel status. No form or live chat is active."
        primary={{ label: "Contact the team", to: "/contact" }}
        secondary={{ label: "Read the capability register", to: "/library" }}
        onNavigate={onNavigate}
      />
    </div>
  </div>
);
