import React from "react";
import { PublicLink } from "../PublicShell";
import { CAPTURES, LimitationBlock } from "../product/Evidence";
import { ProductPlate } from "../product/ProductPlate";
import { ArchitectureMap } from "../home/ArchitectureMap";
import { CAPABILITY_PAGES } from "./CapabilityPages";

/**
 * `/platform` — the product hub.
 *
 * A buyer should be able to answer three questions here: what is the product as a whole, where does
 * each capability sit, and what evidence stands behind it. The architecture map does the first two;
 * the capability index routes to the third. Every screenshot is the running application.
 */

const Arrow = () => (
  <svg width={14} height={14} viewBox="0 0 16 16" aria-hidden="true" className="vc-btn__arrow">
    <path d="M2.5 8h11M9 3.5 13.5 8 9 12.5" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
  </svg>
);

const SUMMARY: Record<string, string> = {
  "translation-production": "Segment-level editing with document structure, revision history and memory leverage.",
  review: "A queue with attributed, dated decisions that delivery depends on.",
  quality: "Deterministic findings, each naming its rule and its segment.",
  "translation-memory": "Organisation memories with explainable match scoring and concordance.",
  terminology: "Approved concepts with preferred, admitted and forbidden terms per language.",
  delivery: "Hashed packages, conditional Ed25519 attestation, immutable delivered state.",
  reporting: "Report families computed by query, with metric definitions attached.",
  workflow: "Per-document lifecycle with validated transitions and business calendars.",
};

const EVIDENCE: Record<string, string> = {
  "translation-production": "C05 · C06",
  review: "C09",
  quality: "C10",
  "translation-memory": "C05",
  terminology: "C08",
  delivery: "C17 · E01 · E02",
  reporting: "C12",
  workflow: "C03",
};

export const PlatformPage: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <div className="vc-product-page p40-platform">
    <header className="p40-platform-hero">
      <div className="vc-container">
        <nav className="p40-crumbs" aria-label="Breadcrumb">
          <PublicLink to="/" onNavigate={onNavigate}>Home</PublicLink>
          <span aria-hidden="true">/</span>
          <span aria-current="page">Platform</span>
        </nav>
        <div className="p40-platform-hero__grid">
          <div>
            <p className="p40-eyebrow"><span className="p40-eyebrow__dot" aria-hidden="true" />Platform overview</p>
            <h1 className="vc-product-h1 p40-platform-title">
              One environment from the first segment to the <em>signed delivery.</em>
            </h1>
            <p className="vc-product-lede p40-platform-lede">
              VeritasCAT is a CAT and translation management platform. Translation, review,
              terminology, quality, delivery and reporting share one set of records, so a decision
              made in review is the same record that gates a package, and a figure in a report
              resolves to the segments it counts.
            </p>
            <div className="p40-page-actions">
              <a href="#capability-map" className="vc-btn vc-btn--accent">Explore the capabilities <Arrow /></a>
              <PublicLink to="/verify" onNavigate={onNavigate} className="vc-btn vc-btn--ghost-on-dark">
                Delivery verification
              </PublicLink>
            </div>
            <div className="p40-platform-hero__meta">
              <span><strong>09</strong> capability pages</span>
              <span><strong>01</strong> shared project record</span>
              <span><strong>24</strong> document formats</span>
            </div>
          </div>
          <div className="p40-platform-hero__figure">
            <ProductPlate
              capture={CAPTURES.C01}
              crop="hero"
              chrome
              chromeLabel="app.veritascat.com · operations dashboard · demonstration workspace"
              annotations={[
                { label: "Computed", detail: "portfolio metrics", place: "bl" },
                { label: "Role-scoped", detail: "assignment visibility", place: "tr" },
              ]}
              note="Thirteen computed metrics across the demonstration portfolio: completion, open quality findings, assignment load and delivery readiness."
            />
          </div>
        </div>
      </div>
    </header>

    <section className="p40-section p40-platform-architecture" aria-labelledby="p40-platform-arch-title">
      <div className="vc-container">
        <div className="p40-arch-section__intro">
          <div className="p40-section-head">
            <p className="p40-eyebrow"><span className="p40-eyebrow__index">01</span>Architecture</p>
            <h2 className="p40-section-title" id="p40-platform-arch-title">
              Production, control, evidence and assurance — <em>one record.</em>
            </h2>
          </div>
          <div className="p40-arch-section__copy">
            <p>
              The platform is not a bundle of tools exchanging copies of the truth. Segment state
              feeds completion, quality findings are the findings in the report, and the approval on
              a revision is what the delivery gate checks.
            </p>
            <p>
              Machine translation, where configured, sits inside production as a provider. It is not
              drawn as a peer capability because it is not a bundled engine.
            </p>
          </div>
        </div>
        <ArchitectureMap onNavigate={onNavigate} />
      </div>
    </section>

    <section className="p40-section p40-platform-caps" id="capability-map" aria-labelledby="platform-caps">
      <div className="vc-container">
        <div className="p40-section-head p40-section-head--split">
          <div>
            <p className="p40-eyebrow"><span className="p40-eyebrow__index">02</span>Capability map</p>
            <h2 className="p40-section-title" id="platform-caps">
              The nine capabilities, <em>with their evidence.</em>
            </h2>
          </div>
          <p>
            Every page states what the capability does, shows the screen that demonstrates it and
            records what it does not claim. Where the demonstration data does not populate a surface,
            the page says so instead of publishing an empty state as proof.
          </p>
        </div>

        <div className="vc-caps-index p40-caps-index">
          {CAPABILITY_PAGES.map((capability, index) => (
            <PublicLink
              key={capability.slug}
              to={`/platform/${capability.slug}`}
              onNavigate={onNavigate}
              className="vc-caps-index__row p40-caps-row"
            >
              <span className="vc-caps-index__num p40-caps-row__num">{String(index + 1).padStart(2, "0")}</span>
              <span className="vc-caps-index__name p40-caps-row__name">
                {capability.title.replace(/\.$/, "")}
              </span>
              <span className="vc-caps-index__desc p40-caps-row__desc">{SUMMARY[capability.slug]}</span>
              <span className="p40-caps-row__evidence">{EVIDENCE[capability.slug]}</span>
              <span className="vc-caps-index__go p40-caps-row__go">
                <Arrow />
              </span>
            </PublicLink>
          ))}
        </div>
        <p className="p40-platform-caps__note">
          "Evidence" names the capture IDs used on each page. A capability is described, not
          certified. The register distinguishes what is verified from what is implemented but not
          pictured.
        </p>
      </div>
    </section>

    <section className="p40-section p40-platform-record" aria-labelledby="p40-record-title">
      <div className="vc-container">
        <div className="p40-section-head">
          <p className="p40-eyebrow"><span className="p40-eyebrow__index">03</span>One record</p>
          <h2 className="p40-section-title" id="p40-record-title">
            Nothing is recomputed from a summary, <em>because there is no separate summary.</em>
          </h2>
        </div>
        <div className="p40-platform-record__grid">
          <div className="p40-platform-record__figure">
            <ProductPlate
              capture={CAPTURES.C03}
              crop="wide"
              chrome
              chromeLabel="app.veritascat.com · project workflow states · demonstration workspace"
              note="Three documents in one project at three stages, each with its source SHA-256 and quality gate state."
            />
          </div>
          <div className="p40-platform-record__copy">
            <p>
              A project marked complete is not enough to explain why it was ready. The workspace
              keeps each document&rsquo;s stage, its source digest and its quality gate as separate,
              attributable facts.
            </p>
            <div className="p40-platform-record__facts">
              <div><span>01</span><strong>Source identity</strong><p>The SHA-256 of the source file is recorded at ingestion.</p></div>
              <div><span>02</span><strong>Stage state</strong><p>Each document carries its own lifecycle position, not the project&rsquo;s.</p></div>
              <div><span>03</span><strong>Quality gate</strong><p>Export readiness is computed from the document&rsquo;s own findings.</p></div>
            </div>
            <PublicLink to="/platform/workflow" onNavigate={onNavigate} className="p40-text-link">
              Workflow and lifecycle <Arrow />
            </PublicLink>
          </div>
        </div>
      </div>
    </section>

    <section className="p40-section p40-platform-delivery" aria-labelledby="p40-platform-delivery-title">
      <div className="vc-container">
        <div className="p40-platform-delivery__grid">
          <div>
            <p className="p40-eyebrow"><span className="p40-eyebrow__index">04</span>Delivery integrity</p>
            <h2 className="p40-section-title" id="p40-platform-delivery-title">
              The part of the platform a recipient can <em>check.</em>
            </h2>
            <p>
              A delivery is a hashed package with an immutable history. Where signing is configured,
              its contents are bound to an Ed25519 attestation the recipient verifies against a
              published key. Signing is conditional, and the delivery states when it is absent.
            </p>
            <PublicLink to="/verify" onNavigate={onNavigate} className="vc-btn vc-btn--accent">
              How verification works <Arrow />
            </PublicLink>
          </div>
          <ProductPlate
            capture={CAPTURES.C17}
            crop="wide"
            chrome
            chromeLabel="app.veritascat.com · client handover · delivery attestation"
            annotations={[{ label: "Signed & verified", detail: "Ed25519 · demo-key-1", place: "tr", tone: "green" }]}
            note="Signed and verified under Ed25519 with a named key identifier. The record also discloses that advisory quality findings were open at export."
          />
        </div>
      </div>
    </section>

    <section className="p40-section p40-platform-close">
      <div className="vc-container">
        <LimitationBlock
          items={[
            "No comparison against other platforms. Comparative claims need evidence this site does not have.",
            "No performance or throughput figures. None are published, so none are quoted.",
            "The screenshots show a fictional demonstration data set produced by this project's own seeder.",
            "Two platform surfaces — human linguistic evaluation and escalation history — are documented as capabilities but not pictured, because the demonstration data does not populate them.",
          ]}
        />
      </div>
    </section>
  </div>
);
