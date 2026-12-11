import React from "react";
import { PublicLink } from "../PublicShell";

/**
 * Three offerings, three shapes.
 *
 * Phase 36.4 established that these are three different KINDS of thing, not three
 * tiers of one, and rendered them differently. Phase 36.5 keeps that principle and
 * changes the treatment from "three panels" to three editorial spreads, because a
 * reader scrolling a homepage should be able to tell them apart from the shape of
 * the page alone, before reading a word:
 *
 *   A · Platform     navy, full width. A subscription your team operates.
 *                    The image is the product's own typography, not a screenshot.
 *   B · Services     paper, asymmetric. A project TMU runs for you.
 *                    The object is a specification sheet — a document, not software.
 *   C · Integrated   split, high contrast. Both contracted together for one
 *                    organisation. The only spread whose figure has two halves.
 *
 * The distinction the copy must never blur: the professional network is TMU's
 * source of expertise, not a pool of platform users, and no availability, volume
 * or turnaround is guaranteed.
 */

const Arrow = ({ size = 16 }: { size?: number }) => (
  <svg width={size} height={size} viewBox="0 0 16 16" aria-hidden="true" className="hp2-arrow">
    <path d="M2.5 8h11M9 3.5 13.5 8 9 12.5" />
  </svg>
);

const Mark: React.FC<{ children: React.ReactNode }> = ({ children }) => (
  <span className="hp2-offer__mark" aria-hidden="true">{children}</span>
);

/* ── A · Platform ─────────────────────────────────────────────────────────── */

const PLATFORM_ITEMS = [
  { k: "Editor and segment grid", d: "Inline tags, revisions and status on every segment." },
  { k: "Translation memory", d: "Leverage measured before the work is assigned." },
  { k: "Terminology", d: "Approved terms surface against the segment with the decision attached." },
  { k: "Quality and delivery", d: "Findings, MQM evaluation and handover on one record." },
];

const OfferPlatform: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <section className="hp2-offer hp2-offer--platform" data-surface="dark" aria-labelledby="hp2-offer-platform">
    <div className="vc-container hp2-offer__grid">
      <div className="hp2-offer__copy">
        <Eyebrowish>A · Software</Eyebrowish>
        <h3 id="hp2-offer-platform" className="hp2-offer__title">
          The VeritasCAT platform
        </h3>
        <p className="hp2-offer__lead">
          A translation-management environment your own team operates. You bring translators,
          reviewers and subject specialists; the platform holds the memory, the terminology, the
          review decisions and the quality record.
        </p>
        <ul className="hp2-offer__items">
          {PLATFORM_ITEMS.map((item) => (
            <li key={item.k}>
              <span className="hp2-offer__item-key">{item.k}</span>
              <span className="hp2-offer__item-detail">{item.d}</span>
            </li>
          ))}
        </ul>
        <PublicLink to="/platform" onNavigate={onNavigate} className="hp2-textlink hp2-textlink--on-dark">
          Explore the platform <Arrow />
        </PublicLink>
      </div>

      {/* The object is the product's own idea, set as type rather than chrome: a
          segment pair with its match band and terminology decision. It is not a
          screenshot, so the page still has only ONE interface (movement 3). */}
      <div className="hp2-offer__object hp2-segment" aria-hidden="true">
        <div className="hp2-segment__bar">
          <span>EN → FR</span>
          <span className="hp2-segment__state">Confirmed</span>
          <span className="hp2-segment__match">101%</span>
        </div>
        <p className="hp2-segment__source">
          Replace the filter housing if the seal is compressed.
        </p>
        <p className="hp2-segment__target">
          Remplacez le boîtier du filtre si le joint est comprimé.
        </p>
        <div className="hp2-segment__terms">
          <span className="hp2-segment__term">seal → joint</span>
          <span className="hp2-segment__term">housing → boîtier</span>
        </div>
        <p className="hp2-segment__caption vc-synthetic-note">Illustrative segment · synthetic data</p>
      </div>
    </div>
  </section>
);

/* ── B · Managed services ─────────────────────────────────────────────────── */

const SERVICE_LINES = [
  { k: "Translation", d: "Source-to-target work by translators in the project's language pair." },
  { k: "Review", d: "A second professional checks the target and records each decision." },
  { k: "Quality", d: "Evaluation against a versioned framework, with adjudication recorded." },
  { k: "Certification", d: "Official and notarial handling within the institution's own process." },
];

const OfferServices: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <section className="hp2-offer hp2-offer--services" aria-labelledby="hp2-offer-services">
    <div className="vc-container hp2-offer__grid hp2-offer__grid--reverse">
      <div className="hp2-offer__copy">
        <Eyebrowish>B · Service</Eyebrowish>
        <h3 id="hp2-offer-services" className="hp2-offer__title">
          Professional language services
        </h3>
        <p className="hp2-offer__lead">
          Managed by TMU. We scope the material, staff it through the professional network, run
          review and quality, and hand over a signed package. You do not operate the software; you
          receive the record it produced.
        </p>
        <ul className="hp2-offer__items hp2-offer__items--ruled">
          {SERVICE_LINES.map((item) => (
            <li key={item.k}>
              <span className="hp2-offer__item-key">{item.k}</span>
              <span className="hp2-offer__item-detail">{item.d}</span>
            </li>
          ))}
        </ul>
        <PublicLink to="/services" onNavigate={onNavigate} className="hp2-textlink">
          Professional language services <Arrow />
        </PublicLink>
      </div>

      {/* A specification sheet, not software chrome: this is what a managed
          project actually hands over. Deliberately austere — no buttons, no
          status pills, no interface furniture. */}
      <div className="hp2-offer__object hp2-spec" aria-hidden="true">
        <p className="hp2-spec__kicker">Project scope</p>
        <dl className="hp2-spec__rows">
          <div><dt>Language pair</dt><dd>English → Dari</dd></div>
          <div><dt>Material</dt><dd>Official · notarial</dd></div>
          <div><dt>Roles</dt><dd>Translator · reviewer · PM</dd></div>
          <div><dt>Quality</dt><dd>Framework v3 · adjudicated</dd></div>
          <div><dt>Handover</dt><dd>Signed package</dd></div>
        </dl>
        <p className="hp2-spec__caption vc-synthetic-note">Illustrative scope · synthetic data</p>
      </div>
    </div>
  </section>
);

/* ── C · Integrated enterprise ────────────────────────────────────────────── */

const OfferIntegrated: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <section className="hp2-offer hp2-offer--integrated" data-surface="dark" aria-labelledby="hp2-offer-integrated">
    <div className="vc-container">
      <div className="hp2-offer__split">
        <div className="hp2-offer__copy">
          <Eyebrowish>C · Both</Eyebrowish>
          <h3 id="hp2-offer-integrated" className="hp2-offer__title">
            Integrated enterprise solutions
          </h3>
          <p className="hp2-offer__lead">
            For an organisation that needs the platform and the professional work contracted together:
            the software deployed for your team, with TMU accountable for the language service on top
            of it. One agreement, one record, one escalation path.
          </p>
          <PublicLink
            to="/enterprise-solutions"
            onNavigate={onNavigate}
            className="hp2-textlink hp2-textlink--on-dark"
          >
            How integrated engagements are scoped <Arrow />
          </PublicLink>
        </div>

        <div className="hp2-offer__object hp2-split" aria-hidden="true">
          <div className="hp2-split__half hp2-split__half--platform">
            <p className="hp2-split__label">Platform</p>
            <p className="hp2-split__line">Workspace, memory and terminology</p>
            <p className="hp2-split__line">Review and quality records</p>
            <p className="hp2-split__line">Delivery handover</p>
          </div>
          <div className="hp2-split__seam" />
          <div className="hp2-split__half hp2-split__half--service">
            <p className="hp2-split__label">Professional service</p>
            <p className="hp2-split__line">Scoping and scheduling</p>
            <p className="hp2-split__line">Translation and review by TMU</p>
            <p className="hp2-split__line">Quality and certification</p>
          </div>
        </div>
      </div>
    </div>
  </section>
);

/* ── the small shared label ───────────────────────────────────────────────── */

const Eyebrowish: React.FC<{ children: React.ReactNode }> = ({ children }) => (
  <p className="hp2-offer__eyebrow">
    <Mark>◆</Mark>
    {children}
  </p>
);

export const OfferingsEditorial: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <div className="hp2-offers__list">
    <OfferPlatform onNavigate={onNavigate} />
    <OfferServices onNavigate={onNavigate} />
    <OfferIntegrated onNavigate={onNavigate} />
  </div>
);
