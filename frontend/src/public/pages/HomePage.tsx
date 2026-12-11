import React from "react";
import { PublicLink } from "../PublicShell";
import { setupScrollProgress } from "../progress";
import { ShowcaseStage } from "../home/ShowcaseStage";
import { OfferingsEditorial } from "../home/OfferingsEditorial";
import { ClosingStatement } from "../home/ClosingStatement";

/**
 * The VeritasCAT homepage.
 *
 * Phase 36.5 rebuilt this page around an editorial argument rather than a set of
 * modules. The 36.4 page was accurate and dense — thirteen sections, four of them
 * built from dashboard fragments — and it read as a product tour. An institution
 * selling language work to enterprises has to read as one first, so the page is
 * now seven movements, each with a different composition, a different ground and
 * a different scale:
 *
 *   1  Hero             a claim over original artwork, with one product moment
 *   2  Institution      ANP → TMU → VeritasCAT, as a ledger, not three cards
 *   3  Platform         one large, genuine workspace (the only UI on the page)
 *   4  Three offerings  three DIFFERENT shapes: software, service, both together
 *   5  Workflow         translate → review → quality → deliver, as one drawn line
 *   6  Language         script as a specification, over type specimens
 *   7  Close            a full-bleed statement and the footer
 *
 * Two rules hold throughout. Nothing is claimed that cannot be verified — no
 * customers, certifications, prices or testimonials. And the artwork is original
 * and clearly abstract: it is never a photograph of staff, offices or clients, and
 * never presented as documentary evidence of the institution's work.
 */

const Arrow = ({ size = 17 }: { size?: number }) => (
  <svg width={size} height={size} viewBox="0 0 16 16" aria-hidden="true" className="hp2-arrow">
    <path d="M2.5 8h11M9 3.5 13.5 8 9 12.5" />
  </svg>
);

const Eyebrow: React.FC<{ children: React.ReactNode; index?: string }> = ({ children, index }) => (
  <p className="hp2-eyebrow">
    {index ? <span className="hp2-eyebrow__index">{index}</span> : <span className="hp2-eyebrow__rule" aria-hidden="true" />}
    {children}
  </p>
);

const Heading: React.FC<{ children: React.ReactNode; id?: string; className?: string }> = ({
  children,
  id,
  className,
}) => (
  <h2 id={id} className={`hp2-h2${className ? ` ${className}` : ""}`}>
    {children}
  </h2>
);

/**
 * Original artwork, described for assistive technology and captionable.
 *
 * `picture` with a `srcset` keeps the 1440-wide plate off a phone. The images are
 * abstract compositions made for this site (see `public/art/`); the alt text says
 * so rather than describing a scene that is not there.
 */
const Art: React.FC<{
  name: string;
  alt: string;
  className?: string;
  width?: number;
  height?: number;
  priority?: boolean;
}> = ({ name, alt, className, width = 1408, height = 768, priority }) => (
  <picture className={className}>
    <source
      type="image/jpeg"
      media="(max-width: 720px)"
      srcSet={`/art/${name}-640.jpg 640w, /art/${name}-1000.jpg 1000w`}
      sizes="100vw"
    />
    <img
      src={`/art/${name}-1000.jpg`}
      srcSet={`/art/${name}-1000.jpg 1000w, /art/${name}.jpg 1408w`}
      sizes="(max-width: 1100px) 100vw, 60vw"
      alt={alt}
      width={width}
      height={height}
      loading={priority ? "eager" : "lazy"}
      decoding="async"
      {...(priority ? { fetchpriority: "high" } : {})}
    />
  </picture>
);

/* ══════════════════════════════════════════════════════════════════════════
   1 · HERO
   ══════════════════════════════════════════════════════════════════════════ */

const HERO_FACTS = [
  { term: "CAT and translation management", detail: "One environment, from intake to delivery." },
  { term: "Review, quality and evidence", detail: "Decisions recorded against the project." },
  { term: "Script and direction", detail: "Latin, Arabic-script and mixed-direction work." },
  { term: "Professional network", detail: "TMU's source of language expertise." },
];

const Hero: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <section className="hp2-hero" data-surface="dark" data-ambient aria-labelledby="hp2-hero-title">
    {/* The plate. It is the largest object in the hero, it is original, and it is
        decorative in the strict sense: every word of the argument is in the copy,
        so a reader who never loads it loses nothing. */}
    <div className="hp2-hero__plate">
      <Art
        name="hero-script-field"
        alt=""
        priority
        className="hp2-hero__art"
        width={1408}
        height={783}
      />
    </div>
    <div className="hp2-hero__veil" aria-hidden="true" />

    <div className="vc-container hp2-hero__inner">
      <div className="hp2-hero__claim">
        <p className="hp2-hero__inst">
          <span className="hp2-hero__inst-mark" aria-hidden="true" />
          Translation Management Unit · Afghan Notary Public
        </p>

        {/* The lines are display blocks, so the separating whitespace is written
            explicitly: a screen reader and the prerendered HTML both read the h1 as
            one sentence, not as three concatenated fragments. */}
        <h1 id="hp2-hero-title" className="hp2-hero__title">
          <span className="hp2-hero__line">Language work,</span>{" "}
          <span className="hp2-hero__line hp2-hero__line--soft">held to</span>{" "}
          <em className="hp2-hero__line hp2-hero__line--em">institutional standard.</em>
        </h1>

        <p className="hp2-hero__lede">
          VeritasCAT is the translation-management platform of the Translation Management Unit of
          Afghan Notary Public: one environment for translation, review, terminology, quality and
          delivery, backed by a professional language network.
        </p>

        <div className="hp2-hero__actions">
          <PublicLink to="/platform" onNavigate={onNavigate} className="vc-btn vc-btn--accent vc-btn--lg">
            Explore the platform <Arrow />
          </PublicLink>
          <PublicLink to="/services" onNavigate={onNavigate} className="vc-btn vc-btn--on-dark vc-btn--lg">
            Professional language services
          </PublicLink>
        </div>

        <p className="hp2-hero__aside">
          <PublicLink to="/enterprise-solutions" onNavigate={onNavigate} className="hp2-textlink hp2-textlink--on-dark">
            Or combine both as an integrated enterprise solution <Arrow size={15} />
          </PublicLink>
        </p>
      </div>

      {/* ONE product moment. It is captioned as illustrative, it is keyboard
          operable, and it is the only interface in the hero. */}
      <div className="hp2-hero__stage">
        <ShowcaseStage variant="hero" />
      </div>
    </div>

    {/* Four properties, set as a single ruled band — not four cards. */}
    <div className="vc-container">
      <dl className="hp2-hero__spec">
        {HERO_FACTS.map((item) => (
          <div key={item.term}>
            <dt>{item.term}</dt>
            <dd>{item.detail}</dd>
          </div>
        ))}
      </dl>
    </div>
  </section>
);

/* ══════════════════════════════════════════════════════════════════════════
   2 · INSTITUTIONAL IDENTITY
   ══════════════════════════════════════════════════════════════════════════ */

const CHAIN = [
  {
    index: "01",
    name: "Afghan Notary Public",
    role: "The institution",
    detail:
      "The notarial institution the language work is accountable to. Official and certified material is handled inside that institutional context, not in a marketplace queue.",
    note: "Foundation",
  },
  {
    index: "02",
    name: "Translation Management Unit",
    role: "The operating unit",
    detail:
      "TMU scopes a project, staffs it through the professional network, runs review and quality, and signs the delivery. The people who do the work are the ones accountable for it.",
    note: "Practice",
  },
  {
    index: "03",
    name: "VeritasCAT",
    role: "The platform",
    detail:
      "The CAT and translation-management software the work runs on: editing, memory, terminology, review, quality and delivery, with the record kept alongside the file.",
    note: "Technology",
  },
];

const Institution: React.FC = () => (
  <section className="hp2-inst" aria-labelledby="hp2-inst-title">
    <div className="vc-container hp2-inst__grid">
      <div className="hp2-inst__art" data-reveal>
        <Art
          name="institutional-ledger"
          alt="Original VeritasCAT artwork: an archival ledger page with ruled columns and an embossed abstract seal, standing for the institutional record."
          className="hp2-inst__image"
        />
        <p className="hp2-inst__caption">
          Original artwork · VeritasCAT. An archival ledger, not a photograph of the institution&rsquo;s
          records.
        </p>
      </div>

      <div className="hp2-inst__copy">
        <div data-reveal>
          <Eyebrow index="02">One foundation, three responsibilities</Eyebrow>
          <Heading id="hp2-inst-title">
            An institution, an operating unit and a platform — <em>in that order.</em>
          </Heading>
          <p className="hp2-lede">
            VeritasCAT is not a marketplace that happened to add quality control. It is the software
            of an institution that has done notarial and official language work, run by a unit
            accountable for it. That order is the reason the platform&rsquo;s records mean anything.
          </p>
        </div>

        <ol className="hp2-chain" data-reveal-group>
          {CHAIN.map((node) => (
            <li key={node.name} className="hp2-chain__node" data-reveal>
              <span className="hp2-chain__index" aria-hidden="true">
                {node.index}
              </span>
              <div className="hp2-chain__body">
                <p className="hp2-chain__role">
                  {node.role} <span className="hp2-chain__note">{node.note}</span>
                </p>
                <h3 className="hp2-chain__name">{node.name}</h3>
                <p className="hp2-chain__detail">{node.detail}</p>
              </div>
            </li>
          ))}
        </ol>

        <p className="hp2-inst__legal" data-reveal>
          This describes the institution&rsquo;s own three parts. It is not a third-party endorsement,
          and no accreditation, certification or customer relationship is implied.
        </p>
      </div>
    </div>
  </section>
);

/* ══════════════════════════════════════════════════════════════════════════
   3 · PLATFORM
   ══════════════════════════════════════════════════════════════════════════ */

const PLATFORM_PROOF = [
  {
    k: "Translation production",
    d: "A segment grid that keeps inline tags, revision history and status on every line.",
  },
  {
    k: "Translation memory",
    d: "Leverage is calculated before work starts, not reconstructed afterwards.",
  },
  {
    k: "Linguistic quality",
    d: "Deterministic QA findings and human MQM evaluation, kept as separate records.",
  },
  {
    k: "Workflow and delivery",
    d: "Review decisions and stage transitions stay attached to the project record.",
  },
];

const Platform: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <section id="platform-showcase" className="hp2-plat" data-surface="dark" aria-labelledby="hp2-plat-title">
    <div className="vc-container">
      <div className="hp2-plat__head">
        <div data-reveal>
          <Eyebrow index="03">The product</Eyebrow>
          <Heading id="hp2-plat-title">
            The workspace is the argument.
          </Heading>
        </div>
        <p className="hp2-plat__intro" data-reveal>
          One screen holds the work a translation project actually is: the file, its segments, the
          terminology it must respect, the findings raised against it and the quality evaluation that
          closes it out. Everything below is the shipped interface, with synthetic content.
        </p>
      </div>

      <div className="hp2-plat__stage" data-reveal>
        <ShowcaseStage variant="full" />
      </div>

      <div className="hp2-plat__proof" data-reveal-group>
        {PLATFORM_PROOF.map((item) => (
          <div key={item.k} className="hp2-plat__proof-item" data-reveal>
            <h3>{item.k}</h3>
            <p>{item.d}</p>
          </div>
        ))}
      </div>

      <div className="hp2-plat__foot" data-reveal>
        <p>
          The illustration uses synthetic data and corresponds to no customer project. Every
          capability shown is documented on the platform pages.
        </p>
        <PublicLink to="/platform" onNavigate={onNavigate} className="hp2-textlink hp2-textlink--on-dark">
          How the platform is built <Arrow size={15} />
        </PublicLink>
      </div>
    </div>
  </section>
);

/* ══════════════════════════════════════════════════════════════════════════
   4 · THREE OFFERINGS
   ══════════════════════════════════════════════════════════════════════════ */

const Offerings: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <section id="offerings" className="hp2-offers" aria-labelledby="hp2-offers-title">
    <div className="vc-container">
      <div className="hp2-sec-head" data-reveal>
        <Eyebrow index="04">Three ways to work</Eyebrow>
        <Heading id="hp2-offers-title">
          Different needs. <em>One institution.</em>
        </Heading>
        <p className="hp2-lede">
          Software, managed language services, or the two combined for one organisation. Each is a
          real route in, and each is scoped honestly: a subscription is not a project, and a project
          is not a subscription.
        </p>
      </div>
    </div>
    <OfferingsEditorial onNavigate={onNavigate} />
  </section>
);

/* ══════════════════════════════════════════════════════════════════════════
   5 · WORKFLOW
   ══════════════════════════════════════════════════════════════════════════ */

const FLOW = [
  {
    index: "01",
    name: "Translate",
    lead: "The file is parsed, segmented and measured against memory before anyone is assigned.",
    record: ["1,204 segments", "Leverage 38%, measured first", "Termbase attached"],
  },
  {
    index: "02",
    name: "Review",
    lead: "A reviewer checks the target against the source and records a decision on each finding.",
    record: ["Segments 042–043 adjudicated", "Approved term restored", "Revision recorded"],
  },
  {
    index: "03",
    name: "Quality",
    lead: "An evaluation against a versioned framework is scored, and adjudication merges both sides.",
    record: ["MQM profile v3 · 92", "Accuracy · Terminology · Style", "Two-sided adjudication"],
  },
  {
    index: "04",
    name: "Deliver",
    lead: "The package is assembled and handed to the client role, with the service window tracked.",
    record: ["Package signed", "Client handover recorded", "Escalations on file"],
  },
];

const Workflow: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => {
  const flowRef = React.useRef<HTMLElement>(null);
  React.useEffect(() => {
    const root = flowRef.current;
    if (!root) return;
    return setupScrollProgress(root);
  }, []);

  return (
    <section
      id="workflow"
      className="hp2-flow"
      data-surface="dark"
      data-progress
      ref={flowRef}
      aria-labelledby="hp2-flow-title"
    >
      <div className="hp2-flow__art" aria-hidden="true">
        <Art name="workflow-pressure" alt="" className="hp2-flow__image" />
      </div>

      <div className="vc-container hp2-flow__inner">
        <div className="hp2-flow__head" data-reveal>
          <Eyebrow index="05">Source to delivery</Eyebrow>
          <Heading id="hp2-flow-title">
            Four movements, <em>one recorded line.</em>
          </Heading>
          <p className="hp2-lede hp2-lede--on-dark">
            Translation is not a handover between four tools. The same record follows the work from
            the first parse to the signed package, which is what makes the last step defensible.
          </p>
        </div>

        <ol className="hp2-flow__track" data-reveal-group>
          {FLOW.map((step) => (
            <li key={step.name} className="hp2-flow__step" data-reveal>
              <div className="hp2-flow__marker" aria-hidden="true">
                <span className="hp2-flow__dot" />
                <span className="hp2-flow__index">{step.index}</span>
              </div>
              <div className="hp2-flow__body">
                <h3 className="hp2-flow__name">{step.name}</h3>
                <p className="hp2-flow__lead">{step.lead}</p>
                <ul className="hp2-flow__record">
                  {step.record.map((line) => (
                    <li key={line}>{line}</li>
                  ))}
                </ul>
              </div>
            </li>
          ))}
        </ol>

        <p className="hp2-flow__note" data-reveal>
          <PublicLink
            to="/services/process"
            onNavigate={onNavigate}
            className="hp2-textlink hp2-textlink--on-dark"
          >
            Read the delivery process in full <Arrow size={15} />
          </PublicLink>
        </p>
      </div>
    </section>
  );
};

/* ══════════════════════════════════════════════════════════════════════════
   6 · LANGUAGE EXPERTISE
   ══════════════════════════════════════════════════════════════════════════ */

const LANGUAGES = [
  { name: "Dari", tag: "fa-AF", dir: "rtl" as const },
  { name: "Pashto", tag: "ps", dir: "rtl" as const },
  { name: "English", tag: "en", dir: "ltr" as const },
  { name: "Arabic", tag: "ar", dir: "rtl" as const },
  { name: "French", tag: "fr", dir: "ltr" as const },
];

const SECTORS = [
  { name: "Legal and notarial", note: "Official instruments, powers of attorney, certifications." },
  { name: "Engineering and technical", note: "Manuals, specifications, safety documentation." },
  { name: "Institutional and public", note: "Policy, correspondence, records and reporting." },
  { name: "Medical and humanitarian", note: "Clinical material and programme documentation." },
];

const Language: React.FC = () => (
  <section id="language" className="hp2-lang" aria-labelledby="hp2-lang-title">
    <div className="vc-container hp2-lang__grid">
      <div className="hp2-lang__copy">
        <div data-reveal>
          <Eyebrow index="06">Language expertise</Eyebrow>
          <Heading id="hp2-lang-title">
            Script is part of <em>the specification.</em>
          </Heading>
          <p className="hp2-lede">
            Bilingual work here runs between Latin and Arabic-script languages, and the two do not lay
            out the same way. Direction, joining behaviour, line height and the treatment of
            identifiers are engineering problems — not a translation detail to fix at the end.
          </p>
        </div>

        <div className="hp2-lang__pair" data-reveal>
          <p lang="fa-AF" dir="rtl" className="hp2-lang__line hp2-lang__line--rtl">
            {"\u0633\u0646\u062f \u062a\u062d\u0648\u06cc\u0644\u200c\u0634\u062f\u0647"}
            {" \u0686\u0631\u0627\u063a "}
            <bdi dir="ltr"><span className="hp2-lang__ident">VeritasCAT</span></bdi>
            {" \u0631\u0627 \u0628\u0627 \u062e\u0648\u062f \u062f\u0627\u0631\u062f."}
          </p>
          <p lang="en" className="hp2-lang__line">
            `VeritasCAT` inside a right-to-left sentence is isolated, so its characters keep their own
            order while the sentence flows around it.
          </p>
        </div>

        <ul className="hp2-lang__notes" data-reveal>
          <li>Arabic script is never letter-spaced — tracking breaks the cursive joins.</li>
          <li>Directional icons mirror. Identifiers, file names and reference numbers do not.</li>
          <li>Line height is raised for Arabic so diacritics are not clipped.</li>
        </ul>

        <p className="hp2-lang__network" data-reveal>
          TMU draws on a professional language network for translation, review and specialist
          terminology. That network is the source of the institution&rsquo;s expertise; it is not a
          count of VeritasCAT users, and no availability or volume is guaranteed.
        </p>
      </div>

      <div className="hp2-lang__aside">
        <div className="hp2-lang__specimen" data-reveal>
          <Art
            name="language-specimen"
            alt="Original VeritasCAT artwork: a bilingual type specimen showing Arabic-script and Latin letterforms on a ruled proof sheet."
            className="hp2-lang__image"
          />
        </div>

        <div className="hp2-lang__list" data-reveal>
          <h3 className="hp2-lang__list-title">Working languages</h3>
          <ul>
            {LANGUAGES.map((l) => (
              <li key={l.tag}>
                <span className="hp2-lang__list-name" lang={l.tag} dir={l.dir}>
                  {l.name}
                </span>
                <span className="hp2-lang__list-tag">{l.tag}</span>
              </li>
            ))}
          </ul>
          <p className="hp2-lang__list-note">
            Additional pairs are scoped per project. The list is capability, not a promise of
            availability.
          </p>
        </div>
      </div>
    </div>

    <div className="vc-container">
      <ul className="hp2-sectors" data-reveal-group>
        {SECTORS.map((s, i) => (
          <li key={s.name} className="hp2-sectors__item" data-reveal>
            <span className="hp2-sectors__index" aria-hidden="true">{String(i + 1).padStart(2, "0")}</span>
            <h3>{s.name}</h3>
            <p>{s.note}</p>
          </li>
        ))}
      </ul>
    </div>
  </section>
);

/* ══════════════════════════════════════════════════════════════════════════
   7 · CLOSE
   ══════════════════════════════════════════════════════════════════════════ */

const Close: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <section className="hp2-close" data-surface="dark" data-ambient aria-labelledby="hp2-close-title">
    <div className="hp2-close__art" aria-hidden="true">
      <Art name="closing-mark" alt="" className="hp2-close__image" width={1584} height={672} />
    </div>
    <div className="vc-container hp2-close__inner">
      <div className="hp2-close__copy" data-reveal>
        <Eyebrow index="07">Start a conversation</Eyebrow>
        <Heading id="hp2-close-title">
          Bring us the document, <em>the language pair and the deadline.</em>
        </Heading>
        <p className="hp2-close__lede">
          We will tell you which route fits: the platform your team operates, a managed project with
          TMU, or an integrated solution where both are contracted together.
        </p>
        <div className="hp2-close__actions">
          <PublicLink to="/contact" onNavigate={onNavigate} className="vc-btn vc-btn--accent vc-btn--lg">
            Talk to us <Arrow />
          </PublicLink>
          <PublicLink to="/pricing" onNavigate={onNavigate} className="vc-btn vc-btn--on-dark vc-btn--lg">
            See how routes are scoped
          </PublicLink>
        </div>
        {/*
          * The site must not imply a channel that does not exist. There is no form
          * here, no submission endpoint and no quotation engine, and saying so is
          * the honest counterpart to a call to action.
          */}
        <p className="hp2-close__status">
          Service enquiries are not yet available through this website. There is no form on this page
          and no submission is accepted; the contact page explains which details are useful when an
          approved channel opens.
        </p>
      </div>
      <ClosingStatement onNavigate={onNavigate} />
    </div>
  </section>
);

/* ══════════════════════════════════════════════════════════════════════════ */

export const HomePage: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <div className="hp2">
    <Hero onNavigate={onNavigate} />
    <Institution />
    <Platform onNavigate={onNavigate} />
    <Offerings onNavigate={onNavigate} />
    <Workflow onNavigate={onNavigate} />
    <Language />
    <Close onNavigate={onNavigate} />
  </div>
);
