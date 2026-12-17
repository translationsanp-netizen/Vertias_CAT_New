import React from "react";
import { PublicLink } from "../PublicShell";
import { CAPTURES } from "../product/Evidence";
import { P41Arrow, P41Button, P41Capture, P41CtaBand, P41Eyebrow } from "../phase41/UI";

const REGISTER = [
  ["Translation production", "Segment grid, document structure, revision history, memory and terminology.", "Verified · C05"],
  ["Review and approval", "Attributed, dated decisions on a document revision; delivery gated on approval.", "Verified · C09"],
  ["Quality assurance", "Deterministic findings with rule identifiers and segment-level location.", "Verified · C10"],
  ["Translation memory", "Organisation-scoped memories with scored matches and concordance.", "Implemented · C05"],
  ["Terminology", "Concept-oriented termbases with preferred, admitted and forbidden per-language terms.", "Verified · C08"],
  ["Delivery integrity", "Per-file SHA-256, archive hash, immutable state and conditional Ed25519 attestation.", "Verified · C17"],
  ["Reporting", "Five report families computed by query over a defined period and scope.", "Verified · C12"],
  ["Workflow and lifecycle", "Per-document stages, validated transitions and business-calendar due dates.", "Verified · C03"],
  ["File formats", "Twenty-four document and resource formats with documented fidelity boundaries.", "Register"],
];

const DEMOS = [
  { capture: "C05", title: "The editor", copy: "A segment grid with a context match, approved terminology and revision state.", to: "/platform/translation-production" },
  { capture: "C09", title: "The review gate", copy: "A reviewer queue with a recorded decision and a written basis.", to: "/platform/review" },
  { capture: "C17", title: "Signed handover", copy: "A hashed package with a conditional Ed25519 attestation the recipient can check.", to: "/platform/delivery" },
];

export const LibraryPage: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <div className="p41-page p41-library-page">
    <header className="p41-page-hero">
      <div className="p41-inner">
        <nav className="p41-crumbs" aria-label="Breadcrumb">
          <PublicLink to="/" onNavigate={onNavigate}>Home</PublicLink><span aria-hidden="true">/</span>
          <span aria-current="page">Resource library</span>
        </nav>
        <div className="p41-library-hero__grid">
          <div>
            <P41Eyebrow dark>Resources</P41Eyebrow>
            <h1 className="p41-page-hero__title">The evidence behind <em>the product.</em></h1>
            <p className="p41-page-hero__lede">
              What actually exists: captures of the running application, a published account of what
              each capability does and does not do, and the documentation for delivery verification.
              There is no whitepaper, customer story or certification badge here.
            </p>
            <div className="p41-library-hero__actions">
              <P41Button to="/product-tour" onNavigate={onNavigate}>Open the product tour</P41Button>
              <P41Button to="/verify" onNavigate={onNavigate} variant="ghost">Verification process</P41Button>
            </div>
          </div>
          <aside className="p41-library-index" aria-label="What is in the library">
            <span>In this library</span>
            <a href="#product-tour"><b>01</b>Product demonstrations</a>
            <a href="#capability-register"><b>02</b>Capability register</a>
            <PublicLink to="/verify" onNavigate={onNavigate}><b>03</b>Delivery verification</PublicLink>
            <PublicLink to="/security" onNavigate={onNavigate}><b>04</b>Security and boundaries</PublicLink>
            <PublicLink to="/library/faq" onNavigate={onNavigate}><b>05</b>Procurement questions</PublicLink>
          </aside>
        </div>
      </div>
    </header>

    <section className="p41-section p41-section--white" id="product-tour" aria-labelledby="p41-library-tour-title">
      <div className="p41-inner">
        <div className="p41-library-head">
          <div>
            <P41Eyebrow index="01">Product demonstrations</P41Eyebrow>
            <h2 className="p41-h2" id="p41-library-tour-title">The running application, <em>not a mock-up.</em></h2>
          </div>
          <p>Every image is from the seeded Meridian demonstration tenant. Captions state the route, the role and what the screen does not prove.</p>
        </div>
        <div className="p41-demo-grid">
          {DEMOS.map((demo) => (
            <article className="p41-demo-card" key={demo.capture}>
              <PublicLink to={demo.to} onNavigate={onNavigate} className="p41-demo-card__image">
                <img src={CAPTURES[demo.capture].src} alt={CAPTURES[demo.capture].alt} loading="lazy" decoding="async" width={1440} height={900} />
                <span>{CAPTURES[demo.capture].id}</span>
              </PublicLink>
              <div>
                <h3>{demo.title}</h3>
                <p>{demo.copy}</p>
                <PublicLink to={demo.to} onNavigate={onNavigate}>Inspect the capability <P41Arrow /></PublicLink>
              </div>
            </article>
          ))}
        </div>
        <div className="p41-library-feature">
          <P41Capture capture={CAPTURES.C17} note="The attestation names the algorithm, key identifier, schema version and manifest fingerprint. Signing is conditional." />
          <div>
            <P41Eyebrow index="A">Delivery evidence</P41Eyebrow>
            <h3>What is signed is the bytes and the record.</h3>
            <p>A valid attestation proves the package was assembled by the holder of a named key and the listed files match the inventory. It does not prove the translation is accurate or legally certified.</p>
            <P41Button to="/verify" onNavigate={onNavigate} variant="navy">Read the verification process</P41Button>
          </div>
        </div>
      </div>
    </section>

    <section className="p41-section p41-section--paper p41-library-register" id="capability-register" aria-labelledby="p41-register-title">
      <div className="p41-inner">
        <div className="p41-library-head">
          <div>
            <P41Eyebrow index="02">Capability register</P41Eyebrow>
            <h2 className="p41-h2" id="p41-register-title">What is verified. <em>What is limited.</em></h2>
          </div>
          <p>A summary of the platform evidence published on this site. The demonstration environment does not populate every administrative surface; those are described as limited rather than shown as empty features.</p>
        </div>
        <div className="p41-register">
          <div className="p41-register__head" aria-hidden="true"><span>Capability</span><span>What the record contains</span><span>Evidence</span></div>
          {REGISTER.map(([name, detail, evidence]) => (
            <div className="p41-register__row" key={name}><strong>{name}</strong><p>{detail}</p><span>{evidence}</span></div>
          ))}
        </div>
        <div className="p41-library-note">
          <span>Not claimed</span>
          <p>No certification, uptime commitment, customer reference, price, benchmark or guarantee of legal acceptance is published. Identity federation is configuration-gated. Machine translation is a configured provider, not a bundled engine.</p>
        </div>
      </div>
    </section>

    <section className="p41-section p41-section--white">
      <div className="p41-inner p41-library-links">
        <div>
          <P41Eyebrow index="03">Trust documentation</P41Eyebrow>
          <h2 className="p41-h2">Every claim has <em>a page behind it.</em></h2>
        </div>
        <div className="p41-library-links__grid">
          <PublicLink to="/verify" onNavigate={onNavigate}><span>Verification</span><strong>How a recipient checks a delivery</strong><p>Signature, key identifier, manifest fingerprint and what verification does not prove.</p><P41Arrow /></PublicLink>
          <PublicLink to="/security" onNavigate={onNavigate}><span>Security</span><strong>Controls and named absences</strong><p>Tenant isolation, roles, MFA, signed webhooks — and no certification claim.</p><P41Arrow /></PublicLink>
          <PublicLink to="/library/faq" onNavigate={onNavigate}><span>FAQ</span><strong>Procurement questions</strong><p>Eight answers, each ending in the page that carries the evidence.</p><P41Arrow /></PublicLink>
        </div>
      </div>
    </section>

    <div className="p41-page__cta">
      <P41CtaBand
        title={<>Start with the record, <em>not the brochure.</em></>}
        copy="The product tour, capability register and verification process are the three places to begin."
        primary={{ label: "Open the product tour", to: "/product-tour" }}
        secondary={{ label: "Talk to TMU", to: "/contact" }}
        onNavigate={onNavigate}
      />
    </div>
  </div>
);
