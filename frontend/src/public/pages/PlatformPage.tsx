import React from "react";
import { PublicLink } from "../PublicShell";
import { CAPTURES, CaptureBlock, LimitationBlock } from "../product/Evidence";
import { CAPABILITY_PAGES } from "./CapabilityPages";

/**
 * `/platform` — the hub.
 *
 * This page has one job: explain what the platform is as a whole, and route to the eight
 * capabilities without becoming a grid of eight identical cards. The capabilities are listed as a
 * dense table with the evidence each page carries, which is both more useful and more honest than a
 * card wall that pretends all eight are equally deep.
 */

const Arrow = () => (
  <svg width="13" height="13" viewBox="0 0 16 16" aria-hidden="true" className="vc-btn__arrow">
    <path d="M2.5 8h11M9 3.5 13.5 8 9 12.5" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
  </svg>
);

/** One line per capability: what it is and what evidence the page carries. */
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

export const PlatformPage: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <div className="vc-product-page">
    <div className="vc-container">
      <div className="vc-product-head">
        <p className="vc-product-eyebrow">Product · Platform overview</p>
        <h1 className="vc-product-h1">
          One environment from the first segment to the signed delivery.
        </h1>
        <p className="vc-product-lede">
          VeritasCAT is a CAT and translation management platform. Translation, review, terminology,
          quality, delivery and reporting share one set of records, so a decision made in review is
          the same record that gates a package, and a figure in a report resolves to the segments it
          counts.
        </p>
      </div>

      <section className="vc-product-section">
        <h2 className="vc-product-h2">What the shared record buys you</h2>
        <p className="vc-product-body">
          Most localisation tooling is assembled from parts that each keep their own copy of the truth.
          A review tool records an approval; a delivery tool records a file transfer; a reporting tool
          recomputes completion from whatever it can reach. The three rarely agree, and reconciling
          them is someone&rsquo;s job.
        </p>
        <p className="vc-product-body">
          Here they are the same records. Segment state drives completion. The quality findings on a
          document are the findings in the report. The approval on a revision is what the delivery gate
          checks. <strong>Nothing is recomputed from a summary, because there is no separate summary.</strong>
        </p>
        <div className="vc-product-figure">
          <CaptureBlock
            capture={CAPTURES.C01}
            note="Thirteen computed metrics across the portfolio: completion, open quality findings, assignment load and delivery readiness."
          />
        </div>
      </section>

      <section className="vc-product-section" aria-labelledby="platform-caps">
        <h2 className="vc-product-h2" id="platform-caps">
          The eight capabilities
        </h2>
        <p className="vc-product-body">
          Each page states what the capability does, shows the screen that demonstrates it and records
          what it does not claim. Where the demonstration data does not populate a surface, the page
          says so rather than showing an empty screen.
        </p>

        <div className="vc-caps-index">
          {CAPABILITY_PAGES.map((c, i) => (
            <PublicLink
              key={c.slug}
              to={`/platform/${c.slug}`}
              onNavigate={onNavigate}
              className="vc-caps-index__row"
            >
              <span className="vc-caps-index__num">{String(i + 1).padStart(2, "0")}</span>
              <span className="vc-caps-index__name">
                {c.title.replace(/\.$/, "")}
              </span>
              <span className="vc-caps-index__desc">{SUMMARY[c.slug]}</span>
              <span className="vc-caps-index__go">
                <Arrow />
              </span>
            </PublicLink>
          ))}
        </div>
      </section>

      <section className="vc-product-section">
        <h2 className="vc-product-h2">Who operates it</h2>
        <p className="vc-product-body">
          VeritasCAT is software an organisation runs. Language service providers use it to manage
          client work across many projects and their own linguist pool. Enterprise translation teams
          use it for their own content. Individual translators use it with granted access, scoped to
          their assignments.
        </p>
        <p className="vc-product-body">
          TMU&rsquo;s managed translation service is a separate offering: TMU operates the language
          work, and the client receives translated documents. The platform is also the tool that
          service runs on, which is why the two are described together without being the same thing.
        </p>
        <div className="vc-related">
          <PublicLink to="/solutions/lsp" onNavigate={onNavigate} className="vc-related__link">
            For language service providers <Arrow />
          </PublicLink>
          <PublicLink to="/solutions/enterprise" onNavigate={onNavigate} className="vc-related__link">
            For enterprise teams <Arrow />
          </PublicLink>
          <PublicLink to="/roles/translators" onNavigate={onNavigate} className="vc-related__link">
            For individual translators <Arrow />
          </PublicLink>
        </div>
      </section>

      <section className="vc-product-section">
        <h2 className="vc-product-h2">Delivery integrity</h2>
        <p className="vc-product-body">
          The part of the platform that most distinguishes it is what happens at the end. A delivery is
          a hashed package with an immutable history; where signing is configured, its contents are
          bound to an attestation the recipient verifies independently.
        </p>
        <div className="vc-product-figure">
          <CaptureBlock
            capture={CAPTURES.C17}
            note="Signed and verified under Ed25519 with a named key identifier. The record also discloses that advisory findings were open at export."
          />
        </div>
        <p style={{ marginTop: 24 }}>
          <PublicLink to="/verify" onNavigate={onNavigate} className="vc-btn vc-btn--accent">
            How a recipient verifies a delivery <Arrow />
          </PublicLink>
        </p>
      </section>

      <LimitationBlock
        items={[
          "No comparison against other platforms. Comparative claims need evidence this site does not have.",
          "No performance or throughput figures. None are published, so none are quoted.",
          "The screenshots show a fictional demonstration data set produced by this project's own seeder.",
          "Two platform surfaces — human linguistic evaluation and escalation history — are documented as capabilities but not pictured, because the demonstration data does not populate them.",
        ]}
      />
    </div>
  </div>
);
