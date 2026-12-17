import React from "react";
import { PublicLink } from "../PublicShell";
import { CAPTURES } from "../product/Evidence";
import { Architecture } from "../phase41/Architecture";
import { CapabilityExplorer } from "../phase41/CapabilityExplorer";
import {
  P41Arrow,
  P41Button,
  P41Capture,
  P41CtaBand,
  P41Eyebrow,
  P41Faq,
  P41SectionHead,
} from "../phase41/UI";

const PlatformHero: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <section className="p41-platform-hero" aria-labelledby="p41-platform-title">
    <span className="p41-hero__glow" aria-hidden="true" />
    <div className="p41-inner p41-platform-hero__grid">
      <div>
        <P41Eyebrow dark>Platform overview</P41Eyebrow>
        <h1 className="p41-platform-hero__title" id="p41-platform-title">
          One environment from the first segment to <em>the signed delivery.</em>
        </h1>
        <p className="p41-platform-hero__lede">
          VeritasCAT is a CAT and translation management platform. Translation, review, terminology,
          quality, delivery and reporting share one set of records, so a decision made in review is
          the same record that gates a package.
        </p>
        <div className="p41-platform-hero__actions">
          <P41Button to="/#product-tour" onNavigate={onNavigate}>See the product tour</P41Button>
          <P41Button to="/verify" onNavigate={onNavigate} variant="ghost">Delivery verification</P41Button>
        </div>
        <div className="p41-platform-hero__meta">
          <span><b>09</b> capability pages</span>
          <span><b>01</b> shared project record</span>
          <span><b>24</b> document formats</span>
        </div>
      </div>
      <div className="p41-platform-hero__stage">
        <P41Capture
          capture={CAPTURES.C01}
          crop="wide"
          loading="eager"
          annotations={[
            { label: "Computed", detail: "portfolio metrics", place: "bl" },
            { label: "Role-scoped", detail: "visibility", place: "tr" },
          ]}
          note="Thirteen computed metrics across the demonstration portfolio: completion, open quality findings, assignment load and delivery readiness."
        />
      </div>
    </div>
  </section>
);

const ArchitectureSection: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <section className="p41-section p41-section--paper p41-platform-architecture" aria-labelledby="p41-arch-title">
    <div className="p41-inner">
      <div className="p41-platform-arch__head">
        <div>
          <P41Eyebrow index="01">Architecture</P41Eyebrow>
          <h2 className="p41-h2" id="p41-arch-title">
            Four layers. <em>One shared record.</em>
          </h2>
        </div>
        <p>
          A review decision is not copied into a delivery tool, and a completion figure is not rebuilt
          from a summary. Production, control, evidence and assurance read and write the same project
          record.
        </p>
      </div>
      <Architecture onNavigate={onNavigate} />
    </div>
  </section>
);

const ExplorerSection: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <section className="p41-section p41-section--white p41-platform-caps" aria-labelledby="p41-caps-title">
    <div className="p41-inner">
      <div className="p41-platform-caps__head">
        <div>
          <P41Eyebrow index="02">Capability map</P41Eyebrow>
          <h2 className="p41-h2" id="p41-caps-title">
            The capabilities, <em>with their evidence.</em>
          </h2>
        </div>
        <p>
          Every page states what the capability does, shows the screen that demonstrates it and
          records what it does not claim. Select a capability to preview its evidence.
        </p>
      </div>
      <CapabilityExplorer onNavigate={onNavigate} />
    </div>
  </section>
);

const RecordSection: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <section className="p41-section p41-section--paper p41-platform-record" aria-labelledby="p41-record-title">
    <div className="p41-inner">
      <P41SectionHead
        eyebrow="One record"
        index="03"
        title={<>Nothing is recomputed from a summary, <em>because there is no separate summary.</em></>}
        lede="The workspace keeps each document’s stage, source digest and quality gate as separate, attributable facts."
        id="p41-record-title"
      />
      <div className="p41-platform-record__grid">
        <P41Capture
          capture={CAPTURES.C03}
          note="Three documents in one project at three stages, each with its source SHA-256 and quality gate state."
        />
        <div className="p41-platform-record__copy">
          <div><span>01</span><strong>Source identity</strong><p>The SHA-256 of the source file is recorded at ingestion.</p></div>
          <div><span>02</span><strong>Stage state</strong><p>Each document carries its own lifecycle position, not the project’s.</p></div>
          <div><span>03</span><strong>Quality gate</strong><p>Export readiness is computed from the document’s own findings.</p></div>
          <PublicLink to="/platform/workflow" onNavigate={onNavigate}>Inspect workflow and lifecycle <P41Arrow /></PublicLink>
        </div>
      </div>
    </div>
  </section>
);

const DeliverySection: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <section className="p41-section p41-section--ink p41-platform-delivery" aria-labelledby="p41-platform-delivery-title">
    <div className="p41-inner p41-platform-delivery__grid">
      <div>
        <P41Eyebrow index="04" dark>Delivery integrity</P41Eyebrow>
        <h2 className="p41-h2" id="p41-platform-delivery-title">
          The part of the platform a recipient can <em>check.</em>
        </h2>
        <p>
          A delivery is a hashed package with an immutable history. Where signing is configured, its
          contents are bound to an Ed25519 attestation the recipient verifies against a published key.
          Signing is conditional, and the delivery states when it is absent.
        </p>
        <P41Button to="/verify" onNavigate={onNavigate} variant="accent">How verification works</P41Button>
      </div>
      <div>
        <P41Capture
          capture={CAPTURES.C17}
          annotations={[{ label: "Signed & verified", detail: "Ed25519 · demo-key-1", place: "tr", tone: "green" }]}
          note="Signed and verified under Ed25519 with a named key identifier. The record also discloses that advisory quality findings were open at export."
          darkCaption
        />
      </div>
    </div>
  </section>
);

const FAQ = [
  { question: "Is VeritasCAT a CAT tool or a translation management system?", answer: <p>Both. It is a CAT and translation management platform: the editor, translation memory, terminology, review, quality, workflow, reporting and delivery are parts of one application. You can read the <a href="/platform/translation-production">translation production</a> and <a href="/platform/review">review</a> pages for the evidence.</p> },
  { question: "Does it replace our existing systems?", answer: <p>It replaces the need for separate segment editing, terminology, QA and delivery-evidence tools for the work it supports. It does not claim pre-built connectors to every TMS, CMS or repository; the API and webhooks are the integration surface. See <a href="/integrations">integrations and API</a>.</p> },
  { question: "Can we bring our own machine translation?", answer: <p>Machine translation is a configured provider, not a bundled engine. The platform can run with a provider supplied by the operator; this site does not claim a model count or MT leadership. The <a href="/library">capability register</a> records the boundary.</p> },
  { question: "Does every delivery carry a signature?", answer: <p>No. Signing is conditional on a configured signing authority. An installation without one never signs and says so on the delivery. Where signing is required by policy and no key is present, the platform refuses to start rather than emit an unsigned package. See <a href="/verify">verification</a>.</p> },
  { question: "What document formats are supported?", answer: <p>The running system reports 24 document and resource formats, including DOCX, XLIFF variants, Android and Apple resources, PO, RESX, JSON, YAML, Markdown and HTML. The <a href="/platform/file-formats">file formats</a> page lists the set and its boundaries.</p> },
  { question: "What does the platform not claim?", answer: <p>No certifications, uptime commitment, customer logos, benchmarks, pricing or platform-user counts are published. The capability register states what is verified, limited or not claimed, and every capability page carries a limitation block.</p> },
];

export const PlatformPage: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <div className="p41-platform">
    <PlatformHero onNavigate={onNavigate} />
    <ArchitectureSection onNavigate={onNavigate} />
    <ExplorerSection onNavigate={onNavigate} />
    <RecordSection onNavigate={onNavigate} />
    <DeliverySection onNavigate={onNavigate} />
    <section className="p41-section p41-section--white">
      <div className="p41-inner">
        <P41Faq items={FAQ} title="Questions about the platform" />
      </div>
    </section>
    <div className="p41-platform__cta">
      <P41CtaBand
        title={<>See the record <em>for yourself.</em></>}
        copy="Start with the product tour, then inspect the capability that matters to your team."
        primary={{ label: "See the product tour", to: "/#product-tour" }}
        secondary={{ label: "Talk to TMU", to: "/contact" }}
        onNavigate={onNavigate}
      />
      <div className="p41-inner p41-home__limits">
        <span>What this page does not claim</span>
        <p>No comparison against other platforms, no performance figures, no certification and no customer evidence. Screenshots use a fictional demonstration data set; two surfaces are documented but not pictured because the demo data does not populate them.</p>
        <PublicLink to="/library" onNavigate={onNavigate}>Read the capability register <P41Arrow /></PublicLink>
      </div>
    </div>
  </div>
);
