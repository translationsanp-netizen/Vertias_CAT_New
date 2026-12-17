import React from "react";
import { PublicLink } from "../PublicShell";
import { CAPTURES } from "../product/Evidence";
import { ProductTour } from "../home/ProductTour";
import {
  P41Arrow,
  P41Button,
  P41Capture,
  P41CtaBand,
  P41Eyebrow,
  P41MechanismRail,
  P41SectionHead,
} from "../phase41/UI";

/**
 * Phase 41 homepage — "Institutional Signal".
 *
 * The page borrows Phrase's scale and confidence, not its assets or claims. The reader sees the
 * category, the approved claim and the running editor in the first viewport; the rest of the page
 * alternates a wide reading canvas with large product proof and a small number of saturated bands.
 */

const Arrow = () => (
  <svg width="14" height="14" viewBox="0 0 16 16" aria-hidden="true">
    <path d="M2.5 8h11M9 3.5 13.5 8 9 12.5" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
  </svg>
);

const Hero: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <section className="hp3-hero p41-hero" aria-labelledby="p41-hero-title">
    <span className="p41-hero__glow" aria-hidden="true" />
    <div className="p41-hero__inner">
      <div className="p41-hero__copy">
        <P41Eyebrow dark>Enterprise CAT &amp; translation management</P41Eyebrow>
        <h1 className="p41-hero__title" id="p41-hero-title">
          Translation management, built for <em>accountable delivery.</em>
        </h1>
        <p className="p41-hero__lede">
          VeritasCAT is the CAT and translation management platform from the Translation Management
          Unit of Afghan Notary Public. One controlled record for translation, review, terminology,
          quality and delivery.
        </p>
        <div className="p41-hero__actions">
          <P41Button to="/platform" onNavigate={onNavigate}>Explore the platform</P41Button>
          <a href="#product-tour" className="p41-btn p41-btn--ghost">
            See the product tour <span aria-hidden="true">↓</span>
          </a>
        </div>
        <div className="p41-hero__meta">
          <span><b>Built by</b> TMU · Afghan Notary Public</span>
          <span><b>24</b> document formats</span>
          <span><b>5</b> report families</span>
          <span><b>6</b> roles</span>
        </div>
        <div className="p41-hero__utility">
          <PublicLink to="/verify" onNavigate={onNavigate}>How a delivery is verified <P41Arrow size={12} /></PublicLink>
          <PublicLink to="/services" onNavigate={onNavigate}>TMU managed services <P41Arrow size={12} /></PublicLink>
        </div>
      </div>
      <div className="p41-hero__stage">
        <P41Capture
          capture={CAPTURES.C05}
          crop="hero"
          loading="eager"
          annotations={[
            { label: "101% context match", detail: "offered, not applied", place: "tr" },
            { label: "r2 · REV", detail: "reviewed revision", place: "bl", tone: "green" },
          ]}
          note="German is paired against its English source segment by segment. The memory offers a context match from the same document, and the segment carries a second-revision review badge."
        />
      </div>
    </div>
  </section>
);

const PlatformIntro: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <section className="p41-section p41-section--white" aria-labelledby="p41-platform-intro-title">
    <div className="p41-inner p41-intro-split">
      <div>
        <P41Eyebrow index="01">The platform</P41Eyebrow>
        <h2 className="p41-h2" id="p41-platform-intro-title">
          One environment from the first segment to <em>the signed delivery.</em>
        </h2>
      </div>
      <div className="p41-intro-split__copy">
        <p>
          Most localisation tooling is assembled from parts that each keep their own copy of the
          truth. A review tool records an approval; a delivery tool records a file transfer; a report
          recomputes completion from whatever it can reach. Here, those are the same records.
        </p>
        <p>
          Segment state drives completion. The quality findings on a document are the findings in the
          report. The approval on a revision is what the delivery gate checks. Nothing is recomputed
          from a summary, because there is no separate summary.
        </p>
        <div style={{ display: "flex", flexWrap: "wrap", gap: 10, marginTop: 18 }}>
          <P41Button to="/platform" onNavigate={onNavigate} variant="navy">Platform overview</P41Button>
          <P41Button to="/library" onNavigate={onNavigate} variant="outline">Resource library</P41Button>
        </div>
      </div>
    </div>
  </section>
);

const TourSection: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <section className="p41-section p41-section--blue p41-tour-section" id="product-tour" aria-labelledby="p41-tour-title">
    <div className="p41-inner">
      <div className="p41-tour-section__head">
        <div>
          <P41Eyebrow index="02">Product tour · one record, five moments</P41Eyebrow>
          <h2 className="p41-h2" id="p41-tour-title">
            Follow the work from <em>intake to attestation.</em>
          </h2>
        </div>
        <p>
          Five chapters from the running application. The data is a seeded demonstration tenant; the
          state transitions, findings, decisions and attestation are the product’s own.
        </p>
      </div>
      <div className="p41-tour"><ProductTour onNavigate={onNavigate} /></div>
    </div>
  </section>
);

const ReviewQuality: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <section className="hp3-section--dark p41-section p41-section--ink p41-control" aria-labelledby="hp3-quality-title">
    <div className="p41-inner">
      <div className="p41-control__head">
        <div>
          <P41Eyebrow index="03" dark>Control · review and quality</P41Eyebrow>
          <h2 className="p41-h2" id="hp3-quality-title">
            The work is checked before <em>it can be delivered.</em>
          </h2>
        </div>
        <p>
          Review is a queue of decisions, not a comment thread. Quality is a set of deterministic
          findings, not a score. Both are records against the same document, and both can stop a
          package.
        </p>
      </div>
      <div className="p41-control__grid">
        <article className="p41-control__card">
          <div className="p41-control__top">
            <span>Review / C09</span>
            <PublicLink to="/platform/review" onNavigate={onNavigate}>Review and approval <Arrow /></PublicLink>
          </div>
          <P41Capture
            capture={CAPTURES.C09}
            note="The highlighted row records an approval by a named reviewer with a written basis; other rows remain awaiting sign-off."
            darkCaption
          />
          <p className="p41-control__copy">
            A reviewer sees progress, open findings and pending changes before opening a document.
            The decision is recorded against the revision with the reviewer and their written basis.
          </p>
        </article>
        <article className="p41-control__card">
          <div className="p41-control__top">
            <span>Quality / C10</span>
            <PublicLink to="/platform/quality" onNavigate={onNavigate}>Quality assurance <Arrow /></PublicLink>
          </div>
          <P41Capture
            capture={CAPTURES.C10}
            note="A real run: a non-approved term, a numeric mismatch, a whitespace defect and an expansion warning."
            darkCaption
          />
          <p className="p41-control__copy">
            Every finding names its rule, severity and the segment it applies to. Linguistic quality
            is a separate human evaluation record. A clean automated run means the rules that were run
            found nothing; it is not a claim that the translation is good.
          </p>
        </article>
      </div>
    </div>
  </section>
);

const Delivery: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <section className="p41-section p41-section--paper p41-delivery" aria-labelledby="p41-delivery-title">
    <div className="p41-inner">
      <div className="p41-delivery__head">
        <div>
          <P41Eyebrow index="04">Delivery integrity</P41Eyebrow>
          <h2 className="p41-h2" id="p41-delivery-title">
            A signature the recipient can <em>check for themselves.</em>
          </h2>
        </div>
        <div className="p41-delivery__copy">
          <p>
            A delivery is a package, not an email attachment. It records a SHA-256 for every file, an
            archive hash, the exact source version it came from, and an immutable history of who did
            what to it.
          </p>
          <p>
            Where signing is configured, the contents are bound to an Ed25519 attestation under a
            named key identifier. The recipient fetches the published public key, verifies the
            signature and compares each file’s hash.
          </p>
        </div>
      </div>
      <P41Capture
        capture={CAPTURES.C17}
        crop="wide"
        annotations={[
          { label: "Signed & verified", detail: "Ed25519 · demo-key-1", place: "tr", tone: "green" },
          { label: "Manifest SHA-256", detail: "fingerprint on the record", place: "bl" },
        ]}
        note="Signed and verified under Ed25519 with key identifier demo-key-1. The record also discloses that advisory quality findings were open when the package was produced."
      />
      <div className="p41-delivery__chain">
        <div><span>01</span><strong>Receive</strong><p>Package, manifest and attestation.</p></div>
        <div><span>02</span><strong>Fetch key</strong><p>Public key for the key identifier.</p></div>
        <div><span>03</span><strong>Verify</strong><p>Ed25519 over the canonical payload.</p></div>
        <div><span>04</span><strong>Compare</strong><p>Each file against its digest.</p></div>
      </div>
      <div className="p41-delivery__actions">
        <P41Button to="/verify" onNavigate={onNavigate} variant="navy">Read the verification process</P41Button>
        <span>Signing is conditional. An installation without a key never signs, and says so.</span>
      </div>
    </div>
  </section>
);

const AUDIENCES = [
  { label: "Language service providers", to: "/solutions/lsp", copy: "Run client work across projects, linguists, terminology and delivery." },
  { label: "Enterprise teams", to: "/solutions/enterprise", copy: "Govern production, access, reporting and the content your teams own." },
  { label: "Institutions", to: "/solutions/institutions", copy: "Establish what was delivered with a package a recipient can check." },
  { label: "Individual translators", to: "/roles/translators", copy: "Work in a queue scoped to your assignments, with revisions and memory." },
];

const Audiences: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <section className="p41-section p41-section--white p41-audiences" aria-labelledby="p41-audience-title">
    <div className="p41-inner">
      <P41SectionHead
        eyebrow="Who it is for"
        index="05"
        title={<>Built for the people <em>accountable for the words.</em></>}
        lede="The platform is the same. The boundary changes with the organisation."
        id="p41-audience-title"
      />
      <div className="p41-audiences__grid">
        {AUDIENCES.map((audience, index) => (
          <PublicLink key={audience.to} to={audience.to} onNavigate={onNavigate} className="p41-audience-card">
            <span className="p41-audience-card__index">0{index + 1}</span>
            <h3>{audience.label}</h3>
            <p>{audience.copy}</p>
            <span>Explore <P41Arrow size={12} /></span>
          </PublicLink>
        ))}
      </div>
    </div>
  </section>
);

const BEYOND = [
  { title: "Recorded production", copy: "Every segment carries a revision. Every document keeps its source identity and lifecycle state.", to: "/platform/translation-production" },
  { title: "Governed terminology", copy: "Approved concepts carry preferred, admitted and forbidden terms by language. Quality checks measure against them.", to: "/platform/terminology" },
  { title: "Computed control", copy: "Review decisions and deterministic findings are separate records, both attached to the revision they concern.", to: "/platform/review" },
  { title: "Verifiable delivery", copy: "A package records what it contains and, when signing is configured, an attestation the recipient checks.", to: "/platform/delivery" },
];

const Beyond: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <section className="p41-section p41-section--paper p41-beyond" aria-labelledby="p41-beyond-title">
    <div className="p41-inner">
      <P41SectionHead
        eyebrow="Beyond the file"
        index="06"
        title={<>A translation is not <em>the whole record.</em></>}
        lede="The product keeps the decisions that make the file defensible: who changed it, what rule it met, who approved it and what was delivered."
        id="p41-beyond-title"
      />
      <div className="p41-beyond__grid">
        {BEYOND.map((item, index) => (
          <div className="p41-beyond__card" key={item.title}>
            <span>0{index + 1} / RECORD</span>
            <h3>{item.title}</h3>
            <p>{item.copy}</p>
            <PublicLink to={item.to} onNavigate={onNavigate}>Inspect the capability <Arrow /></PublicLink>
          </div>
        ))}
      </div>
    </div>
  </section>
);

const EvidenceBand: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <section className="p41-evidence-band" aria-labelledby="p41-evidence-title">
    <div className="p41-inner p41-evidence-band__inner">
      <div>
        <h2 id="p41-evidence-title">The record is <em>the proof.</em></h2>
        <p>
          No customer logos or certification badges are published here. What can be checked is the
          product, the package and the limits of both.
        </p>
      </div>
      <div className="p41-evidence-links">
        <PublicLink to="/library" onNavigate={onNavigate}><strong>Capability register</strong><span>What is verified, limited or not claimed.</span></PublicLink>
        <PublicLink to="/verify" onNavigate={onNavigate}><strong>Delivery verification</strong><span>What a recipient checks, and what it proves.</span></PublicLink>
        <PublicLink to="/security" onNavigate={onNavigate}><strong>Security and access</strong><span>Enforced controls and named absences.</span></PublicLink>
        <PublicLink to="/library/faq" onNavigate={onNavigate}><strong>Procurement questions</strong><span>The answers we can defend, with links.</span></PublicLink>
      </div>
    </div>
  </section>
);

const LanguageAndInstitution: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <section className="p41-section p41-institution" id="language" aria-labelledby="p41-institution-title">
    <div className="p41-inner p41-institution__grid">
      <div>
        <P41Eyebrow index="07">Language &amp; institution</P41Eyebrow>
        <h2 id="p41-institution-title" className="p41-institution__title">
          Script is part of <em>the specification.</em>
        </h2>
        <div className="p41-rtl-card">
          <p lang="fa-AF" dir="rtl" className="hp2-lang__line hp2-lang__line--rtl p41-rtl-line">
            {"سند تحویل‌شده"}
            {" چراغ "}
            <bdi dir="ltr"><span>VeritasCAT</span></bdi>
            {" را با خود دارد."}
          </p>
          <p>
            Direction, joining behaviour, line height and identifier isolation are engineering
            concerns. The Latin product name is isolated inside the right-to-left sentence, so it
            keeps its own order.
          </p>
          <ul>
            <li>Arabic script is never letter-spaced.</li>
            <li>Directional icons mirror; identifiers do not.</li>
            <li>Line height is raised so diacritics are not clipped.</li>
          </ul>
        </div>
      </div>
      <div className="p41-institution__copy">
        <h2 className="p41-institution__subtitle">Built by an institution, <em>not a marketing department.</em></h2>
        <p>
          VeritasCAT was developed by the Translation Management Unit of Afghan Notary Public. The
          institutional context shaped a platform focused on revision history, recorded review and
          delivery evidence rather than file transfer alone.
        </p>
        <p>
          TMU’s professional network is the source of the institution’s language expertise. It is not
          a count of VeritasCAT users, and the platform’s access model is separate from the managed
          service.
        </p>
        <div className="p41-institution__chain">
          <div><span>01</span><div><strong>Afghan Notary Public</strong><p>The institutional foundation.</p></div></div>
          <div><span>02</span><div><strong>Translation Management Unit</strong><p>The operating unit for language work and product development.</p></div></div>
          <div><span>03</span><div><strong>VeritasCAT</strong><p>The software, available as a platform separate from managed services.</p></div></div>
        </div>
        <div style={{ marginTop: 22 }}>
          <P41Button to="/services" onNavigate={onNavigate} variant="outline">TMU managed language services</P41Button>
        </div>
      </div>
    </div>
  </section>
);

const Offerings: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <section className="p41-section p41-section--paper p41-offerings" aria-labelledby="hp3-offerings-title">
    <div className="p41-inner">
      <P41SectionHead
        eyebrow="Three ways to work"
        index="08"
        title={<>Software, managed translation, <em>or both.</em></>}
        lede="These are different offerings with different buyers and different scope. They are not three plans for the same product."
        id="hp3-offerings-title"
      />
      <div className="hp3-offerings p41-offerings__grid">
        <article className="hp3-offering p41-offering p41-offering--software">
          <div><span>01 / SOFTWARE</span><strong>VeritasCAT</strong></div>
          <h3>The platform you operate.</h3>
          <p>Language service providers and enterprise teams run their own projects, linguists and terminology inside it.</p>
          <ul><li>Your projects and delivery records</li><li>Your roles and assignments</li><li>Your terminology and memories</li></ul>
          <PublicLink to="/platform" onNavigate={onNavigate}>Explore the platform <Arrow /></PublicLink>
        </article>
        <article className="hp3-offering p41-offering">
          <div><span>02 / Managed services</span><strong>TMU</strong></div>
          <h3>The language work, delivered.</h3>
          <p>Human translation and project delivery, coordinated by the Translation Management Unit with its professional network.</p>
          <ul><li>Scoped per project</li><li>Named translators and reviewers</li><li>No software licence involved</li></ul>
          <PublicLink to="/services" onNavigate={onNavigate}>TMU translation services <Arrow /></PublicLink>
        </article>
        <article className="hp3-offering p41-offering">
          <div><span>03 / Integrated</span><strong>Enterprise engagement</strong></div>
          <h3>Technology and expertise together.</h3>
          <p>A possible engagement for organisations exploring both. Scope, responsibilities and terms are confirmed in writing.</p>
          <ul><li>Platform access and managed work stay distinct</li><li>No bundled plan is implied</li><li>Commercial terms are agreed separately</li></ul>
          <PublicLink to="/enterprise-solutions" onNavigate={onNavigate}>Integrated solutions <Arrow /></PublicLink>
        </article>
      </div>
    </div>
  </section>
);

const Resources: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <section className="p41-section p41-section--white p41-resources-rail" aria-labelledby="p41-resources-title">
    <div className="p41-inner">
      <P41SectionHead
        eyebrow="From the resource library"
        index="09"
        title={<>What can be checked, <em>and what cannot.</em></>}
        lede="The evidence library is intentionally small. Every item is a real artefact, not a placeholder for a future blog."
        id="p41-resources-title"
      />
      <div className="p41-resources-rail__grid">
        <PublicLink to="/product-tour" onNavigate={onNavigate} className="p41-resource-card"><span>01 / Product</span><strong>Five chapters from the running app</strong><p>A keyboard-operable tour from project control to signed handover.</p><b>Open the tour <Arrow /></b></PublicLink>
        <PublicLink to="/library" onNavigate={onNavigate} className="p41-resource-card"><span>02 / Evidence</span><strong>Capability register</strong><p>What is verified, what is limited, and what is explicitly not claimed.</p><b>Read the register <Arrow /></b></PublicLink>
        <PublicLink to="/verify" onNavigate={onNavigate} className="p41-resource-card"><span>03 / Trust</span><strong>Delivery verification</strong><p>The package, the attestation and the steps a recipient can perform.</p><b>Verify a delivery <Arrow /></b></PublicLink>
        <PublicLink to="/security" onNavigate={onNavigate} className="p41-resource-card"><span>04 / Security</span><strong>Controls and absences</strong><p>Access, tenancy and signing boundaries, with the absence statement.</p><b>Read security <Arrow /></b></PublicLink>
      </div>
    </div>
  </section>
);

const Close: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <section className="p41-home__cta">
    <P41CtaBand
      title={<>See the record <em>for yourself.</em></>}
      copy="Explore the platform, or talk to TMU about the work you need to make accountable."
      primary={{ label: "Explore the platform", to: "/platform" }}
      secondary={{ label: "Talk to TMU", to: "/contact" }}
      onNavigate={onNavigate}
    />
    <div className="p41-inner p41-home__limits">
      <span>What this page does not claim</span>
      <p>No customer names, logos, testimonials, certifications, uptime, prices or platform-user counts. Screenshots are the running application on fictional demonstration data. Signing is conditional on configuration.</p>
      <PublicLink to="/library" onNavigate={onNavigate}>Read the full capability register <Arrow /></PublicLink>
    </div>
  </section>
);

export const HomePage: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <div className="p41-home">
    <Hero onNavigate={onNavigate} />
    <P41MechanismRail />
    <PlatformIntro onNavigate={onNavigate} />
    <TourSection onNavigate={onNavigate} />
    <ReviewQuality onNavigate={onNavigate} />
    <Delivery onNavigate={onNavigate} />
    <Audiences onNavigate={onNavigate} />
    <Beyond onNavigate={onNavigate} />
    <EvidenceBand onNavigate={onNavigate} />
    <LanguageAndInstitution onNavigate={onNavigate} />
    <Offerings onNavigate={onNavigate} />
    <Resources onNavigate={onNavigate} />
    <Close onNavigate={onNavigate} />
  </div>
);
