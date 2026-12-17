import React from "react";
import { PublicLink } from "../PublicShell";
import { P41Arrow, P41Button, P41CtaBand, P41Eyebrow } from "../phase41/UI";

const SURFACES = [
  { key: "01 / CREDENTIALS", title: "Scoped API credentials", body: "Credentials are issued with a closed scope vocabulary and revealed once at creation. Revocation is terminal." },
  { key: "02 / WRITES", title: "Idempotent writes", body: "An idempotency key returns the original outcome on replay; a conflicting body under the same key is refused." },
  { key: "03 / EVENTS", title: "Signed webhooks", body: "Domain events are signed over the timestamp and body, retried with bounded backoff, and recorded in an append-only attempt history." },
  { key: "04 / IDENTITY", title: "Federated identity", body: "OIDC single sign-on and SCIM provisioning are available on configuration. They are not claimed as preconfigured integrations." },
];

export const DevelopersPage: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <div className="p41-dev-page">
    <section className="p41-page-hero p41-dev-hero">
      <div className="p41-inner">
        <nav className="p41-crumbs" aria-label="Breadcrumb">
          <PublicLink to="/" onNavigate={onNavigate}>Home</PublicLink><span aria-hidden="true">/</span>
          <span aria-current="page">Developers</span>
        </nav>
        <div className="p41-dev-hero__grid">
          <div>
            <P41Eyebrow dark>Developers &amp; API</P41Eyebrow>
            <h1 className="p41-page-hero__title">Build on <em>the record.</em></h1>
            <p className="p41-page-hero__lede">
              VeritasCAT exposes a credential-authenticated API with explicit scopes, idempotent writes
              and signed webhooks. The page describes the surface that exists, not a catalogue of
              pre-built connectors.
            </p>
            <div className="p41-dev-hero__actions">
              <P41Button to="/integrations" onNavigate={onNavigate} variant="accent">Read the API detail</P41Button>
              <P41Button to="/contact" onNavigate={onNavigate} variant="ghost">Talk to a technical contact</P41Button>
            </div>
          </div>
          <div className="p41-dev-console" aria-label="API surface summary">
            <div className="p41-dev-console__bar"><span>API surface</span><span>Configuration-aware</span></div>
            {SURFACES.map((surface) => (
              <div className="p41-dev-console__row" key={surface.key}>
                <span>{surface.key}</span>
                <strong>{surface.title}</strong>
                <p>{surface.body}</p>
              </div>
            ))}
          </div>
        </div>
      </div>
    </section>

    <section className="p41-section p41-section--white">
      <div className="p41-inner p41-dev-features">
        <div>
          <P41Eyebrow index="01">The surface</P41Eyebrow>
          <h2 className="p41-h2">Integration is a boundary, <em>not a promise.</em></h2>
        </div>
        <div>
          <p>If a system can make an authenticated HTTP request, it can use the API. Anything beyond that — a named CMS connector, a repository sync, a vendor marketplace — is not claimed here unless it exists.</p>
          <p>API access, webhook delivery and identity federation are separate controls. Each has its own scope and configuration; enabling one does not enable another.</p>
          <PublicLink to="/integrations" onNavigate={onNavigate}>Read the detailed API and identity page <P41Arrow /></PublicLink>
        </div>
      </div>
    </section>

    <section className="p41-section p41-section--paper">
      <div className="p41-inner">
        <div className="p41-dev-boundary">
          <div><span>What this page supports</span><strong>API, webhooks, OIDC, SCIM</strong><p>All are part of the shipped API platform or configuration surface.</p></div>
          <div><span>What it does not claim</span><strong>No prebuilt connector estate</strong><p>There is no 200+ integration catalogue, public marketplace or universal CMS sync claim.</p></div>
          <div><span>What to read next</span><strong>Security and access</strong><p>Scopes, tenant boundaries and the absence statement are documented on the security page.</p></div>
        </div>
        <div className="p41-dev-links">
          <PublicLink to="/integrations" onNavigate={onNavigate}>API, webhooks and identity <P41Arrow /></PublicLink>
          <PublicLink to="/security" onNavigate={onNavigate}>Security and access <P41Arrow /></PublicLink>
          <PublicLink to="/library/faq" onNavigate={onNavigate}>Technical FAQ <P41Arrow /></PublicLink>
        </div>
      </div>
    </section>

    <div className="p41-page__cta">
      <P41CtaBand
        title={<>Connect to <em>the record.</em></>}
        copy="Read the API surface before designing an integration. If the boundary is not documented, ask."
        primary={{ label: "API and integrations", to: "/integrations" }}
        secondary={{ label: "Talk to TMU", to: "/contact" }}
        onNavigate={onNavigate}
      />
    </div>
  </div>
);
