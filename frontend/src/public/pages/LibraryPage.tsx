import React from "react";
import { PublicLink } from "../PublicShell";
import { CAPTURES } from "../product/Evidence";
import { ProductPlate } from "../product/ProductPlate";

const Arrow = ({ size = 15 }: { size?: number }) => (
  <svg width={size} height={size} viewBox="0 0 16 16" aria-hidden="true" className="vc-btn__arrow">
    <path d="M2.5 8h11M9 3.5 13.5 8 9 12.5" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
  </svg>
);

const REGISTER = [
  ["Translation production", "Segment grid, document structure, revision history, translation memory and terminology.", "Verified · C05"],
  ["Review and approval", "Attributed, dated decisions recorded against a document revision; delivery gated on approval.", "Verified · C09"],
  ["Quality assurance", "Deterministic findings with stable rule identifiers and segment-level location.", "Verified · C10"],
  ["Translation memory", "Organisation-scoped memories with scored matches and concordance search.", "Implemented · C05"],
  ["Terminology", "Concept-oriented termbases with preferred, admitted and forbidden per-language terms.", "Verified · C08"],
  ["Delivery integrity", "Per-file SHA-256, archive hash, immutable state history and conditional Ed25519 attestation.", "Verified · C17"],
  ["Reporting", "Five report families computed by query over a defined period and scope.", "Verified · C12"],
  ["Workflow and lifecycle", "Per-document stages, validated transitions and business-calendar due dates.", "Verified · C03"],
];

const DEMOS = [
  { capture: "C05", title: "The editor", copy: "A segment grid with a 101% context match, approved terminology and revision state.", to: "/platform/translation-production" },
  { capture: "C09", title: "The review gate", copy: "A reviewer queue with a recorded decision and a written basis.", to: "/platform/review" },
  { capture: "C17", title: "Signed handover", copy: "A hashed package with a conditional Ed25519 attestation the recipient can check.", to: "/platform/delivery" },
];

export const LibraryPage: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <div className="p40-page p40-library-page">
    <header className="p40-page-hero">
      <div className="vc-container">
        <nav className="p40-crumbs" aria-label="Breadcrumb">
          <PublicLink to="/" onNavigate={onNavigate}>Home</PublicLink>
          <span aria-hidden="true">/</span>
          <span aria-current="page">Resource library</span>
        </nav>
        <div className="p40-page-hero__grid p40-page-hero__grid--library">
          <div>
            <p className="p40-eyebrow"><span className="p40-eyebrow__dot" aria-hidden="true" />Resources</p>
            <h1 className="p40-page-title">The evidence behind <em>the product.</em></h1>
            <p className="p40-page-lede">
              This library contains what actually exists: captures of the running application, a
              published account of what each capability does and does not do, and the documentation
              for delivery verification. There is no whitepaper, customer story or certification
              badge here, because none has been approved or issued.
            </p>
            <div className="p40-page-actions">
              <a href="#product-tour" className="vc-btn vc-btn--accent">Open the product tour <Arrow /></a>
              <PublicLink to="/verify" onNavigate={onNavigate} className="vc-btn vc-btn--ghost-on-dark">
                Verification process
              </PublicLink>
            </div>
          </div>
          <aside className="p40-library-index" aria-label="What is in the library">
            <span className="p40-library-index__label">In this library</span>
            <a href="#product-tour"><span>01</span>Product demonstrations</a>
            <a href="#capability-register"><span>02</span>Capability register</a>
            <PublicLink to="/verify" onNavigate={onNavigate}><span>03</span>Delivery verification</PublicLink>
            <PublicLink to="/security" onNavigate={onNavigate}><span>04</span>Security and boundaries</PublicLink>
          </aside>
        </div>
      </div>
    </header>

    <section className="p40-section" id="product-tour" aria-labelledby="p40-library-tour-title">
      <div className="vc-container">
        <div className="p40-section-head p40-section-head--split">
          <div>
            <p className="p40-eyebrow"><span className="p40-eyebrow__index">01</span>Product demonstrations</p>
            <h2 className="p40-section-title" id="p40-library-tour-title">
              The running application, <em>not a mock-up.</em>
            </h2>
          </div>
          <p>
            Every image below is a screenshot from the seeded Meridian demonstration tenant. Captions
            state the route, the role and what the screen does not prove.
          </p>
        </div>
        <div className="p40-demo-grid">
          {DEMOS.map((demo) => (
            <article className="p40-demo" key={demo.capture}>
              <PublicLink to={demo.to} onNavigate={onNavigate} className="p40-demo__image">
                <picture>
                  <source srcSet={CAPTURES[demo.capture].src.replace(/\.png$/, ".webp")} type="image/webp" />
                  <img src={CAPTURES[demo.capture].src} alt={CAPTURES[demo.capture].alt} loading="lazy" decoding="async" width={1440} height={900} />
                </picture>
                <span>{CAPTURES[demo.capture].id}</span>
              </PublicLink>
              <div>
                <h3>{demo.title}</h3>
                <p>{demo.copy}</p>
                <PublicLink to={demo.to} onNavigate={onNavigate} className="p40-text-link">
                  Inspect the capability <Arrow size={13} />
                </PublicLink>
              </div>
            </article>
          ))}
        </div>
        <div className="p40-library-feature">
          <ProductPlate
            capture={CAPTURES.C17}
            crop="wide"
            chrome
            chromeLabel="app.veritascat.com · client handover · signed delivery"
            note="The attestation names the algorithm, key identifier, schema version and manifest fingerprint. Signing is conditional; an installation without a key never signs and says so."
          />
          <div>
            <p className="p40-eyebrow"><span className="p40-eyebrow__index">A</span>Delivery evidence</p>
            <h3>What is signed is the bytes and the record.</h3>
            <p>
              A valid attestation proves the package was assembled by the holder of a named key and
              that the listed files match the signed inventory. It does not prove the translation is
              accurate or legally certified.
            </p>
            <PublicLink to="/verify" onNavigate={onNavigate} className="vc-btn vc-btn--secondary">
              Read the verification process <Arrow />
            </PublicLink>
          </div>
        </div>
      </div>
    </section>

    <section className="p40-section p40-library-register" id="capability-register" aria-labelledby="p40-register-title">
      <div className="vc-container">
        <div className="p40-section-head p40-section-head--split">
          <div>
            <p className="p40-eyebrow"><span className="p40-eyebrow__index">02</span>Capability register</p>
            <h2 className="p40-section-title" id="p40-register-title">
              What is verified. <em>What is limited.</em>
            </h2>
          </div>
          <p>
            A summary of the platform evidence published on this site. The demonstration environment
            does not populate every administrative surface; those surfaces are described as limited
            rather than shown as empty features.
          </p>
        </div>
        <div className="p40-register">
          <div className="p40-register__head" aria-hidden="true">
            <span>Capability</span><span>What the record contains</span><span>Evidence</span>
          </div>
          {REGISTER.map(([name, detail, evidence]) => (
            <div className="p40-register__row" key={name}>
              <strong>{name}</strong>
              <p>{detail}</p>
              <span>{evidence}</span>
            </div>
          ))}
        </div>
        <div className="p40-library-note">
          <span>Not claimed</span>
          <p>
            No certification, uptime commitment, customer reference, price, benchmark or guarantee of
            legal acceptance is published. Identity federation is configuration-gated. Machine
            translation is a configured provider, not a bundled engine.
          </p>
        </div>
      </div>
    </section>

    <section className="p40-section p40-library-links">
      <div className="vc-container">
        <div>
          <p className="p40-eyebrow"><span className="p40-eyebrow__index">03</span>Trust documentation</p>
          <h2 className="p40-section-title">Every claim has <em>a page behind it.</em></h2>
        </div>
        <div className="p40-library-links__grid">
          <PublicLink to="/verify" onNavigate={onNavigate}>
            <span>Verification</span>
            <strong>How a recipient checks a delivery</strong>
            <p>Signature, key identifier, manifest fingerprint and what verification does not prove.</p>
            <Arrow />
          </PublicLink>
          <PublicLink to="/security" onNavigate={onNavigate}>
            <span>Security</span>
            <strong>Controls and named absences</strong>
            <p>Tenant isolation, roles, MFA, signed webhooks — and no certification claim.</p>
            <Arrow />
          </PublicLink>
          <PublicLink to="/platform" onNavigate={onNavigate}>
            <span>Platform</span>
            <strong>The full capability map</strong>
            <p>Nine capability pages, each with a mandatory limitation block.</p>
            <Arrow />
          </PublicLink>
        </div>
      </div>
    </section>
  </div>
);
