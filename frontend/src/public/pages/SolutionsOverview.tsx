import React from "react";
import { PublicLink } from "../PublicShell";
import { CAPTURES } from "../product/Evidence";
import { ProductPlate } from "../product/ProductPlate";

const Arrow = () => (
  <svg width="15" height="15" viewBox="0 0 16 16" aria-hidden="true" className="vc-btn__arrow">
    <path d="M2.5 8h11M9 3.5 13.5 8 9 12.5" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
  </svg>
);

const AUDIENCES = [
  {
    n: "01",
    label: "Language service providers",
    title: "Run client work without rebuilding the operation for every account.",
    body:
      "Projects, assignments, terminology, review and delivery sit in one system. The client-facing handover is a controlled view of the same record, not a separately assembled package of documents.",
    proof: ["Project operations", "Assignment-scoped work", "Verifiable handover"],
    to: "/solutions/lsp",
    action: "For language service providers",
  },
  {
    n: "02",
    label: "Enterprise translation teams",
    title: "Govern who can see, change and approve multilingual content.",
    body:
      "Tenant scope, role separation, reproducible reporting and configuration-gated identity federation are part of the platform's access model, not an integration assembled afterwards.",
    proof: ["Role and tenant separation", "Reproducible reporting", "OIDC and SCIM, when configured"],
    to: "/solutions/enterprise",
    action: "For enterprise teams",
  },
  {
    n: "03",
    label: "Individual translators",
    title: "Work in a queue that contains your assignments, and nothing else.",
    body:
      "A translator sees assigned documents with their due state and revision history. Access is granted by an organisation; there is no public self-service sign-up, and this page does not imply one.",
    proof: ["Assignment-scoped queue", "Revision-aware editor", "Explainable memory matches"],
    to: "/roles/translators",
    action: "For individual translators",
  },
  {
    n: "04",
    label: "Institutions and public bodies",
    title: "Establish what was delivered without relying on recollection.",
    body:
      "A delivery records the approved revision, a digest per file, an archive hash and an immutable state history. Where a signing authority is configured, the recipient verifies an attestation against a published key.",
    proof: ["Recorded approvals", "Hashed packages", "Conditional Ed25519 attestation"],
    to: "/solutions/institutions",
    action: "For institutions",
  },
];

export const SolutionsOverview: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <div className="p40-page p40-solutions-page">
    <header className="p40-page-hero" data-surface="dark">
      <div className="vc-container">
        <nav className="p40-crumbs" aria-label="Breadcrumb">
          <PublicLink to="/" onNavigate={onNavigate}>Home</PublicLink>
          <span aria-hidden="true">/</span>
          <span aria-current="page">Solutions</span>
        </nav>
        <div className="p40-page-hero__grid">
          <div>
            <p className="p40-eyebrow"><span className="p40-eyebrow__dot" aria-hidden="true" />Solutions</p>
            <h1 className="p40-page-title">
              Built for the people who <em>answer for the words.</em>
            </h1>
            <p className="p40-page-lede">
              The platform is the same. The boundary around it changes with the organisation: a
              language service provider runs client work, an enterprise team governs its own content,
              an individual translator works a scoped queue, and an institution needs a handover it
              can verify.
            </p>
            <div className="p40-page-actions">
              <PublicLink to="/contact" onNavigate={onNavigate} className="vc-btn vc-btn--accent">
                Talk to TMU <Arrow />
              </PublicLink>
              <PublicLink to="/platform" onNavigate={onNavigate} className="vc-btn vc-btn--ghost-on-dark">
                Explore the platform
              </PublicLink>
            </div>
          </div>
          <div className="p40-page-hero__figure">
            <ProductPlate
              capture={CAPTURES.C01}
              crop="wide"
              chrome
              chromeLabel="app.veritascat.com · operations dashboard · demonstration workspace"
              note="The same operational view is scoped by role. A project manager sees the portfolio; a translator sees assigned work; a client sees handover."
            />
          </div>
        </div>
      </div>
    </header>

    <section className="p40-section p40-audiences" aria-labelledby="p40-audiences-title">
      <div className="vc-container">
        <div className="p40-section-head">
          <p className="p40-eyebrow"><span className="p40-eyebrow__index">01</span>Audience</p>
          <h2 className="p40-section-title" id="p40-audiences-title">
            Four operators. <em>One record, different boundaries.</em>
          </h2>
        </div>
        <div className="p40-audience-list">
          {AUDIENCES.map((audience) => (
            <article className="p40-audience" key={audience.n}>
              <div className="p40-audience__index">
                <span>{audience.n}</span>
                <span>{audience.label}</span>
              </div>
              <div className="p40-audience__body">
                <h3>{audience.title}</h3>
                <p>{audience.body}</p>
                <ul className="p40-audience__proof">
                  {audience.proof.map((item) => <li key={item}>{item}</li>)}
                </ul>
              </div>
              <PublicLink to={audience.to} onNavigate={onNavigate} className="p40-audience__link">
                {audience.action} <Arrow />
              </PublicLink>
            </article>
          ))}
        </div>
      </div>
    </section>

    <section className="p40-section p40-audience-cta">
      <div className="vc-container p40-audience-cta__inner">
        <div>
          <p className="p40-eyebrow"><span className="p40-eyebrow__index">02</span>Not sure which fits?</p>
          <h2 className="p40-section-title">Start with <em>the work, not the packaging.</em></h2>
        </div>
        <div>
          <p>
            The platform, TMU managed services and an integrated engagement are separate offerings.
            A scoping conversation starts with the content, languages, roles and evidence the
            organisation actually needs.
          </p>
          <div className="p40-page-actions">
            <PublicLink to="/pricing" onNavigate={onNavigate} className="vc-btn vc-btn--secondary">
              How scope is assessed
            </PublicLink>
            <PublicLink to="/contact" onNavigate={onNavigate} className="p40-text-link">
              Contact the team <Arrow />
            </PublicLink>
          </div>
        </div>
      </div>
    </section>
  </div>
);
